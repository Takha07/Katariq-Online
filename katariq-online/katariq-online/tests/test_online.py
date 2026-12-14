# -*- coding: utf-8 -*-
"""Проверка сервера: три «телефона» подключаются по сети и играют партии до конца.
Запуск из папки katariq-online:  python -m unittest discover tests
"""
import asyncio
import json
import os
import random
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import server  # noqa: E402
from aiohttp.test_utils import TestServer, TestClient  # noqa: E402

server.BOT_DELAY = 0.01
server.AWAY_GRACE = 0.3


class Phone:
    """Один игрок: своё соединение, последнее состояние, ошибки."""

    def __init__(self, client, nick):
        self.client, self.nick = client, nick
        self.ws = None
        self.state = None
        self.errors = []
        self.hints = asyncio.Queue()
        self.token = self.code = None
        self.reader = None
        self.changed = asyncio.Event()
        self.gone = False

    async def connect(self):
        self.ws = await self.client.ws_connect('/ws')
        self.reader = asyncio.create_task(self._read())

    async def _read(self):
        async for m in self.ws:
            msg = json.loads(m.data)
            t = msg['type']
            if t == 'state':
                self.state = msg
            elif t == 'joined':
                self.token, self.code = msg['token'], msg['code']
            elif t == 'error':
                self.errors.append(msg['text'])
            elif t == 'gone':
                self.gone = True
            elif t == 'hint':
                await self.hints.put(msg['cards'])
            self.changed.set()

    async def send(self, **msg):
        await self.ws.send_str(json.dumps(msg, ensure_ascii=False))

    async def wait(self, cond, timeout=5.0):
        async def loop():
            while not cond():
                self.changed.clear()
                await self.changed.wait()
        await asyncio.wait_for(loop(), timeout)

    async def close(self):
        await self.ws.close()
        if self.reader:
            await asyncio.wait_for(self.reader, 2)


class OnlineTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        server.rooms.clear()
        self.client = TestClient(TestServer(server.make_app()))
        await self.client.start_server()

    async def asyncTearDown(self):
        await self.client.close()

    async def make_room(self, nicks):
        phones = [Phone(self.client, n) for n in nicks]
        for p in phones:
            await p.connect()
        await phones[0].send(type='create', nick=nicks[0])
        await phones[0].wait(lambda: phones[0].code)
        for p in phones[1:]:
            # код набирают маленькими латинскими буквами — сервер поймёт
            await p.send(type='join', nick=p.nick, code=phones[0].code.lower())
            await p.wait(lambda p=p: p.code)
        return phones

    async def play_out(self, phones, sloppy=False, max_moves=3000):
        """Каждый телефон ходит, когда его очередь: по подсказке или пасует."""
        rng = random.Random(7)
        for _ in range(max_moves):
            st = phones[0].state
            if st['phase'] == 'over':
                return st
            turn = st['turn']
            who = next((p for p in phones if p.state['you'] == turn), None)
            if who is None:  # ходит бот — ждём
                await phones[0].wait(lambda: phones[0].state['turn'] != turn
                                     or phones[0].state['phase'] == 'over')
                continue
            before = st['seq']
            if sloppy and rng.random() < 0.15:
                # неправильный ход: две случайные карты разного ранга
                hand = who.state['hand']
                if len(hand) >= 2:
                    nerr = len(who.errors)
                    await who.send(type='play', cards=[hand[0]['id'], hand[-1]['id']])
                    await who.wait(lambda: len(who.errors) > nerr or who.state['turn'] != turn)
            if who.state['canPass']:
                await who.send(type='pass')
            else:
                await who.send(type='hint')
                ids = await asyncio.wait_for(who.hints.get(), 5)
                self.assertTrue(ids, 'подсказка пустая, хотя пасовать нельзя')
                await who.send(type='play', cards=ids)
            await phones[0].wait(lambda: phones[0].state['seq'] > before
                                 or phones[0].state['phase'] == 'over')
        self.fail('партия не закончилась')

    async def test_three_phones_full_games(self):
        phones = await self.make_room(['Таир', 'Даня', 'Ержан'])
        st = phones[0].state
        self.assertEqual([pl['name'] for pl in st['players']], ['Таир', 'Даня', 'Ержан'])
        # не хозяин начать не может
        await phones[1].send(type='start')
        await phones[1].wait(lambda: phones[1].errors)
        await phones[0].send(type='start')
        for p in phones:
            await p.wait(lambda p=p: p.state['phase'] == 'play')
            self.assertEqual(len(p.state['hand']), 18)
        # все 54 карты разные
        ids = {c['id'] for p in phones for c in p.state['hand']}
        self.assertEqual(len(ids), 54)
        # каждый видит только свои карты, у соперников — только количество
        self.assertNotIn('hand', phones[1].state['players'][0])
        # ход не в свою очередь
        not_turn = next(p for p in phones if p.state['you'] != p.state['turn'])
        n = len(not_turn.errors)
        await not_turn.send(type='play', cards=[not_turn.state['hand'][0]['id']])
        await not_turn.wait(lambda: len(not_turn.errors) > n)
        self.assertIn('не твой ход', not_turn.errors[-1])
        # чужие карты
        me = next(p for p in phones if p.state['you'] == p.state['turn'])
        other = next(p for p in phones if p is not me)
        n = len(me.errors)
        await me.send(type='play', cards=[other.state['hand'][0]['id']])
        await me.wait(lambda: len(me.errors) > n)
        self.assertEqual(me.errors[-1], 'Этих карт нет в руке')

        final = await self.play_out(phones, sloppy=True)
        self.assertEqual(len(final['finished']), 3)
        self.assertEqual(sum(pl['losses'] for pl in final['players']), 1)
        for p in phones:  # у всех одинаковый итог
            await p.wait(lambda p=p: p.state['phase'] == 'over')
            self.assertEqual(p.state['finished'], final['finished'])

        # ещё две партии подряд; начинает следующий по кругу
        for game_no in (2, 3):
            await phones[0].send(type='start')
            await phones[0].wait(lambda: phones[0].state['phase'] == 'play')
            self.assertEqual(phones[0].state['turn'], (game_no - 1) % 3)
            final = await self.play_out(phones)
        self.assertEqual(final['gamesPlayed'], 3)
        self.assertEqual(sum(pl['losses'] for pl in final['players']), 3)
        for p in phones:
            await p.close()

    async def test_one_phone_two_bots(self):
        phones = await self.make_room(['Таир'])
        await phones[0].send(type='start')
        await phones[0].wait(lambda: phones[0].state['phase'] == 'play')
        self.assertEqual(sum(pl['bot'] for pl in phones[0].state['players']), 2)
        final = await self.play_out(phones)
        self.assertEqual(len(final['finished']), 3)
        await phones[0].close()

    async def test_reconnect_and_away_player(self):
        phones = await self.make_room(['Таир', 'Даня', 'Ержан'])
        await phones[0].send(type='start')
        await phones[0].wait(lambda: phones[0].state['phase'] == 'play')
        # Даня теряет связь (экран погас)
        dania = phones[1]
        token, code = dania.token, dania.code
        hand_before = [c['id'] for c in dania.state['hand']]
        await dania.close()
        await phones[0].wait(lambda: not phones[0].state['players'][1]['online'])
        # пока его нет, партия не стоит: за него ходит бот (после паузы)
        final = await self.play_out([phones[0], phones[2]])
        self.assertEqual(final['phase'], 'over')
        # возвращается по токену — на своё место
        back = Phone(self.client, 'Даня')
        await back.connect()
        await back.send(type='rejoin', code=code, token=token)
        await back.wait(lambda: back.state is not None)
        self.assertEqual(back.state['you'], 1)
        await phones[0].wait(lambda: phones[0].state['players'][1]['online'])
        self.assertTrue(hand_before)
        # чужой токен не пускает
        stranger = Phone(self.client, 'X')
        await stranger.connect()
        await stranger.send(type='rejoin', code=code, token='чужой')
        await stranger.wait(lambda: stranger.gone)
        self.assertIsNone(stranger.state)
        await stranger.close()
        for p in (phones[0], phones[2], back):
            await p.close()

    async def test_join_errors_and_lobby_leave(self):
        a = Phone(self.client, 'А')
        await a.connect()
        await a.send(type='join', nick='А', code='ЖЖЖЖ')
        await a.wait(lambda: a.errors)
        self.assertIn('нет', a.errors[-1])
        await a.send(type='create', nick='   ')
        await a.wait(lambda: len(a.errors) > 1)
        phones = await self.make_room(['Хозяин', 'Гость', 'Третий'])
        fourth = Phone(self.client, 'Четвёртый')
        await fourth.connect()
        await fourth.send(type='join', nick='Четвёртый', code=phones[0].code)
        await fourth.wait(lambda: fourth.errors)
        self.assertEqual(fourth.errors[-1], 'Комната полная')
        # хозяин уходит из лобби — хозяином становится следующий, места сдвигаются
        await phones[0].send(type='leave')
        await phones[1].wait(lambda: len(phones[1].state['players']) == 2)
        self.assertEqual(phones[1].state['you'], 0)
        self.assertTrue(phones[1].state['players'][0]['host'])
        self.assertEqual(phones[2].state['you'], 1)
        await phones[1].send(type='start')
        await phones[2].wait(lambda: phones[2].state['phase'] == 'play')
        final = await self.play_out(phones[1:])
        self.assertEqual(len(final['finished']), 3)
        # после партии четвёртый садится на место бота
        await fourth.send(type='join', nick='Четвёртый', code=phones[1].code)
        await fourth.wait(lambda: fourth.state is not None)
        self.assertEqual(fourth.state['you'], 2)
        self.assertFalse(fourth.state['players'][2]['bot'])
        for p in (a, fourth, *phones):
            await p.close()


if __name__ == '__main__':
    unittest.main()
