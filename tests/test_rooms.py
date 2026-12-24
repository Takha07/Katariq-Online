# -*- coding: utf-8 -*-
"""Возвращение в комнату, ограничение времени на ход, версия страницы."""
import asyncio
import json
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import server  # noqa: E402
from aiohttp.test_utils import TestClient, TestServer  # noqa: E402
from test_online import Phone  # noqa: E402
from test_store import FakeDb, make_store  # noqa: E402


class RoomsTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.saved = server.BOT_DELAY, server.AWAY_GRACE, server.TURN_LIMIT
        server.BOT_DELAY, server.AWAY_GRACE = 0.01, 30
        server.rooms.clear()
        self.client = TestClient(TestServer(server.make_app()))
        await self.client.start_server()
        self.phones = []

    async def asyncTearDown(self):
        for p in self.phones:
            await p.ws.close()
        await self.client.close()
        server.store = None
        server.BOT_DELAY, server.AWAY_GRACE, server.TURN_LIMIT = self.saved

    async def phone(self, nick):
        p = Phone(self.client, nick)
        await p.connect()
        self.phones.append(p)
        return p

    async def two(self, start=True):
        a, b = await self.phone('Таир'), await self.phone('Даня')
        await a.send(type='create', nick='Таир')
        await a.wait(lambda: a.code)
        await b.send(type='join', nick='Даня', code=a.code)
        await b.wait(lambda: b.code)
        if start:
            await a.send(type='start')
            await b.wait(lambda: b.state['phase'] != 'lobby')
        return a, b, server.rooms[a.code]

    async def test_same_nick_returns_from_other_browser(self):
        a, b, room = await self.two()
        # пока игрок в сети, его место занять нельзя
        c = await self.phone('Даня')
        await c.send(type='join', nick='даня', code=a.code)
        await c.wait(lambda: c.errors)
        old = b.token
        await b.close()
        await a.wait(lambda: not a.state['players'][1]['online'])
        await c.send(type='join', nick='даня', code=a.code)
        await c.wait(lambda: c.state)
        self.assertEqual(c.state['you'], 1)
        self.assertEqual([x['id'] for x in c.state['hand']], [x.uid for x in room.game.players[1].hand])
        # старый браузер это место больше не откроет
        self.assertNotEqual(c.token, old)
        d = await self.phone('Даня')
        await d.send(type='rejoin', code=a.code, token=old)
        await d.wait(lambda: d.gone)

    async def test_left_player_returns_between_rounds(self):
        a, b, room = await self.two()
        room.wins[1] = 2
        await b.send(type='leave')
        await a.wait(lambda: a.state['players'][1]['left'])
        c = await self.phone('Даня')
        await c.send(type='join', nick='Даня', code=a.code)
        await c.wait(lambda: c.errors)       # посреди партии — нельзя
        room.game.over, room.game.exchange, room.game.finished, room.eliminated = True, None, [1, 0, 2], 2
        await c.send(type='join', nick='Даня', code=a.code)
        await c.wait(lambda: c.state)
        me = c.state['players'][1]
        self.assertEqual((c.state['you'], me['name'], me['left'], me['wins']), (1, 'Даня', False, 2))

    async def test_silent_player_does_not_block_others(self):
        a, b, room = await self.two()
        await a.wait(lambda: a.state['turn'] in (0, 1))
        self.assertGreater((a if a.state['turn'] == 0 else b).state['limit'], 80)
        server.TURN_LIMIT = 0.05
        room.schedule()
        seq = room.seq
        await a.wait(lambda: a.state['seq'] >= seq + 3)
        self.assertTrue(any('долго не ходит' in e['t'] for e in room.log))

    async def test_alone_with_bots_nobody_hurries(self):
        server.TURN_LIMIT = 0.05
        a = await self.phone('Таир')
        await a.send(type='create', nick='Таир', bots=True)
        await a.wait(lambda: a.state and a.state['turn'] == 0)
        seq = a.state['seq']
        await asyncio.sleep(0.4)
        self.assertEqual((server.rooms[a.code].seq, a.state['limit']), (seq, None))

    async def test_room_saved_by_other_version(self):
        a, b, _ = await self.two(start=False)
        server.store = make_store(FakeDb())
        await server.rooms[a.code].broadcast()
        await asyncio.sleep(0.05)
        key = 'katariq:room:' + a.code
        saved = json.loads(server.store.db.data[key])
        del saved['round']                   # прошлая версия этого поля не знала
        for data, ok in ((saved, True), ({'code': a.code}, False)):
            server.rooms.clear()
            server.store.db.data[key] = json.dumps(data)
            c = await self.phone('Таир')
            await c.send(type='rejoin', code=a.code, token=a.token)
            await c.wait(lambda: c.state or c.gone)
            self.assertEqual(not c.gone, ok)  # не прочитать — «комната закрылась», а не вечное «нет связи»

    async def test_bad_moves_get_an_answer(self):
        a, b, room = await self.two()
        for msg in ({'type': 'play', 'cards': 5}, {'type': 'play', 'cards': [999]}, {'type': 'play', 'cards': ['x']},
                    {'type': 'offer', 'card': 'x'}, {'type': 'choose', 'to': 'x'}, {'type': 'play'}):
            n = len(a.errors)
            await a.send(**msg)
            await a.wait(lambda: len(a.errors) > n)

    async def test_page_version(self):
        html = await (await self.client.get('/')).text()
        self.assertNotIn('{{', html)
        self.assertEqual(html.count('?v=' + server.VERSION), html.count('?v='))


if __name__ == '__main__':
    unittest.main()
