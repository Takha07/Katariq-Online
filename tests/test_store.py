# -*- coding: utf-8 -*-
"""Комнаты переживают перезапуск сервера. Redis для этих проверок не нужен — вместо него словарь."""
import asyncio
import json
import os
import random
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import katariq_rules as R  # noqa: E402
import server  # noqa: E402
import store as st  # noqa: E402
from aiohttp.test_utils import TestClient, TestServer  # noqa: E402
from test_online import Phone  # noqa: E402


class FakeDb:
    def __init__(self):
        self.data, self.down = {}, False

    def check(self):
        if self.down:
            raise ConnectionError('нет связи')

    async def get(self, k):
        self.check()
        return self.data.get(k)

    async def set(self, k, v, ex=None):
        self.check()
        self.data[k] = v

    async def exists(self, k):
        self.check()
        return k in self.data

    async def delete(self, *keys):
        self.check()
        for k in keys:
            self.data.pop(k, None)

    def pipeline(self):
        db = self

        class Pipe:
            async def __aenter__(self):
                self.ops = []
                return self

            async def __aexit__(self, *a):
                pass

            def set(self, k, v, ex=None):
                self.ops.append((k, v))

            async def execute(self):
                db.check()
                db.data.update(self.ops)
        return Pipe()

    async def aclose(self):
        pass


def make_store(db):
    s = st.Store('redis://localhost', 100)
    s.db, s.on_lost = db, server.lose_room
    return s


class SaveGame(unittest.TestCase):
    def test_game_survives_saving_at_every_step(self):
        deck = {c.uid: c for c in R.make_deck()}
        for seed in range(25):
            out = seed % 3 if seed % 2 else None
            g = R.Game(['A', 'B', 'C'], [True] * 3, rng=random.Random(seed), exchange=out is None,
                       out=out, first=((out or 0) + 1) % 3)
            while not g.over:
                saved = json.dumps(R.dump_game(g))
                g = R.load_game(json.loads(saved), deck)
                self.assertEqual(json.dumps(R.dump_game(g)), saved)
                if g.exchange is not None:
                    g.bot_exchange()
                else:
                    move = g.bot_move()
                    g.pass_turn(g.turn) if move is None else g.play(g.turn, move.cards)
            self.assertEqual(len(g.finished), 3 if out is None else 2)


class RestartTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        server.rooms.clear()
        server.BOT_DELAY, server.AWAY_GRACE = 0.01, 30
        self.db = FakeDb()
        self.client = TestClient(TestServer(server.make_app()))
        await self.client.start_server()
        server.store = make_store(self.db)
        self.phones = []

    async def asyncTearDown(self):
        for p in self.phones:
            await p.ws.close()
        await self.client.close()
        server.store = None
        server.AWAY_GRACE = 0.3

    async def phone(self, nick):
        p = Phone(self.client, nick)
        await p.connect()
        self.phones.append(p)
        return p

    async def start(self):
        a, b = await self.phone('Таир'), await self.phone('Даня')
        await a.send(type='create', nick='Таир')
        await a.wait(lambda: a.code)
        await b.send(type='join', nick='Даня', code=a.code)
        await b.wait(lambda: b.code)
        await a.send(type='start')
        await a.wait(lambda: a.state['phase'] != 'lobby')
        # доходим до решения человека, чтобы партия стояла на месте
        await a.wait(lambda: a.state['turn'] in (0, 1))
        await asyncio.sleep(0.05)
        return a, b

    async def test_room_survives_restart(self):
        a, b = await self.start()
        before = dict(a.state)
        room = server.rooms.pop(a.code)      # «перезапуск»: память пуста, хранилище цело
        if room.task:
            room.task.cancel()
        server.store = make_store(self.db)
        a2, b2 = await self.phone('Таир'), await self.phone('Даня')
        await asyncio.gather(a2.send(type='rejoin', code=a.code, token=a.token),
                             b2.send(type='rejoin', code=a.code, token=b.token))
        await a2.wait(lambda: a2.state and a2.state['players'][1]['online'])
        for k in ('hand', 'turn', 'phase', 'round', 'log', 'discard', 'table', 'you'):
            self.assertEqual(a2.state[k], before[k], k)
        self.assertEqual(b2.state['you'], 1)
        self.assertEqual(len(server.rooms), 1)

    async def test_new_server_takes_room_over(self):
        a, b = await self.start()
        other = make_store(self.db)          # второй сервер забрал комнату
        self.assertIsNotNone(await other.load(a.code))
        saved = self.db.data['katariq:room:' + a.code]
        await server.rooms[a.code].broadcast()
        await asyncio.wait_for(a.reader, 3)  # старый сервер отпустил телефоны
        await asyncio.wait_for(b.reader, 3)
        self.assertNotIn(a.code, server.rooms)
        self.assertEqual(self.db.data['katariq:room:' + a.code], saved)  # и ничего не затёр

    async def test_store_down(self):
        self.db.down = True
        a, b = await self.start()            # играть можно и без хранилища
        server.rooms.clear()
        c = await self.phone('Таир')
        await c.send(type='rejoin', code=a.code, token=a.token)
        await asyncio.wait_for(c.reader, 3)  # соединение закрыто — телефон попробует ещё раз
        self.assertFalse(c.gone)             # а не «комната закрылась»

    async def test_game_waits_when_everyone_is_away(self):
        a, b = await self.start()
        server.AWAY_GRACE = 0.05
        room = server.rooms[a.code]
        await a.close()
        await b.close()
        await asyncio.sleep(0.1)
        seq = room.seq
        await asyncio.sleep(1.8)
        self.assertEqual(room.seq, seq)


if __name__ == '__main__':
    unittest.main()
