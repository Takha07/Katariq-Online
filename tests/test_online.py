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

    async def exchange_step(self, who, rng):
        """Шаг обмена 4♠ за телефон: предложить карту / отказаться или выбрать предложение."""
        ex = who.state['exchange']
        if ex['stage'] == 'answer':
            card = rng.choice(who.state['hand'])['id'] if rng.random() < 0.6 else None
            await who.send(type='offer', card=card)
        else:
            to = rng.choice(ex['candidates']) if rng.random() < 0.7 else None
            await who.send(type='choose', to=to)

    async def play_tournament(self, phones, **kw):
        """Оба раунда: после первого хозяин (phones[0]) запускает финал."""
        first = await self.play_out(phones, **kw)
        self.assertEqual(first['round'], 1)
        self.assertEqual(len(first['finished']), 3)
        await phones[0].send(type='start')
        await phones[0].wait(lambda: phones[0].state['round'] == 2)
        final = await self.play_out(phones, **kw)
        self.assertEqual(len(final['finished']), 2)
        self.assertEqual(final['standings'], final['finished'] + [first['finished'][-1]])
        return final

    async def play_out(self, phones, sloppy=False, max_moves=3000, seed=7):
        """Каждый телефон ходит, когда его очередь: по подсказке, иногда пасует по желанию."""
        rng = random.Random(seed)
        for _ in range(max_moves):
            st = phones[0].state
            if st['phase'] == 'over':
                return st
            turn = st['turn']
            who = next((p for p in phones if p.state['you'] == turn), None)
            if who is None:  # ходит бот — ждём
                await phones[0].wait(lambda: phones[0].state['seq'] != st['seq']
                                     or phones[0].state['phase'] == 'over')
                continue
            before = st['seq']
            if st['phase'] == 'exchange':
                await self.exchange_step(who, rng)
                await phones[0].wait(lambda: phones[0].state['seq'] > before)
                continue
            if sloppy and rng.random() < 0.15:
                # неправильный ход: две случайные карты разного ранга
                hand = who.state['hand']
                if len(hand) >= 2:
                    nerr = len(who.errors)
                    await who.send(type='play', cards=[hand[0]['id'], hand[-1]['id']])
                    await who.wait(lambda: len(who.errors) > nerr or who.state['turn'] != turn)
            if who.state['mustPass'] or (who.state['canPass'] and rng.random() < 0.2):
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
            await p.wait(lambda p=p: p.state['phase'] == 'exchange')
            self.assertEqual(len(p.state['hand']), 18)
        # серия начинается с обмена: хозяин 4♠ сам выбирает, кому её предложить
        ex = phones[0].state['exchange']
        h = ex['holder']
        self.assertEqual((ex['stage'], phones[0].state['turn']), ('choose', h))
        self.assertTrue(any(c.get('rank') == '4' and c.get('suit') == '♠' for c in phones[h].state['hand']))
        holder, partner, third = phones[h], phones[(h + 2) % 3], phones[(h + 1) % 3]
        await holder.send(type='choose', to=partner.state['you'])
        await partner.wait(lambda: partner.state['turn'] == partner.state['you'])
        n = len(third.errors)
        await third.send(type='offer', card=None)  # предлагали не ему
        await third.wait(lambda: len(third.errors) > n)
        give = partner.state['hand'][-1]
        third_hand = third.state['hand']
        await partner.send(type='offer', card=give['id'])
        for p in phones:
            await p.wait(lambda p=p: p.state['phase'] == 'play')
        self.assertEqual(phones[0].state['turn'], partner.state['you'])  # ходит новый хозяин 4♠
        self.assertIn(give, holder.state['hand'])
        self.assertTrue(any(c.get('rank') == '4' and c.get('suit') == '♠' for c in partner.state['hand']))
        # двое знают карту, третьему сервер не прислал о ней ничего
        name = 'Джокер' if give.get('joker') else give['rank'] + give['suit']
        for p in (holder, partner):
            self.assertIn(name, p.state['log'][-1]['t'])
        self.assertEqual(third.state['hand'], third_hand)
        hidden = json.dumps({k: v for k, v in third.state.items() if k != 'hand'}, ensure_ascii=False)
        self.assertNotIn(name, hidden)
        self.assertIn('обменялись', third.state['log'][-1]['t'])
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

        # бита видна всем: сыгранные карты + стол + руки = 54, у всех одинаковая
        for _ in range(12):
            st = phones[0].state
            turn = st['turn']
            who = next(p for p in phones if p.state['you'] == turn)
            if st['table'] and who.state['canPass']:
                await who.send(type='pass')
            else:
                await who.send(type='hint')
                await who.send(type='play', cards=await asyncio.wait_for(who.hints.get(), 5))
            await phones[0].wait(lambda: phones[0].state['seq'] > st['seq'])
        await asyncio.sleep(0.05)
        st = phones[0].state
        table = len(st['table']['cards']) if st['table'] else 0
        self.assertTrue(st['discard'])
        self.assertEqual(len(st['discard']) + table + sum(pl['cards'] for pl in st['players']), 54)
        self.assertEqual([c['id'] for c in phones[1].state['discard']], [c['id'] for c in st['discard']])
        # бита лежит по порядку ходов
        room = server.rooms[phones[0].code]
        self.assertEqual([c['id'] for c in st['discard']], [c.uid for c in room.played][:len(st['discard'])])

        first = await self.play_out(phones, sloppy=True)
        loser = first['finished'][-1]
        self.assertEqual(sum(pl['wins'] for pl in first['players']), 0)
        self.assertTrue(first['players'][loser]['out'])
        # финал: раздали на троих, но рука выбывшего закрыта и никому не видна
        await phones[0].send(type='start', new=True)  # пропустить финал нельзя: в нём люди
        for p in phones:
            await p.wait(lambda p=p: p.state['round'] == 2)
        self.assertEqual([len(p.state['hand']) for p in phones], [0 if i == loser else 18 for i in range(3)])
        self.assertEqual(phones[0].state['turn'], first['finished'][0])
        self.assertNotIn('exchange', phones[0].state)
        n = len(phones[loser].errors)
        await phones[loser].send(type='pass')
        await phones[loser].wait(lambda: len(phones[loser].errors) > n)
        final = await self.play_out(phones, sloppy=True)
        self.assertEqual(final['standings'], final['finished'] + [loser])
        self.assertEqual([pl['wins'] for pl in final['players']],
                         [int(i == final['finished'][0]) for i in range(3)])
        for p in phones:  # у всех одинаковый итог
            await p.wait(lambda p=p: p.state['phase'] == 'over')
            self.assertEqual(p.state['standings'], final['standings'])

        # ещё два турнира подряд; начинает следующий по кругу
        for game_no in (2, 3):
            await phones[0].send(type='start')
            # состав тот же — серия продолжается: без обмена
            await phones[0].wait(lambda: phones[0].state['phase'] == 'play')
            self.assertEqual(phones[0].state['round'], 1)
            self.assertNotIn('exchange', phones[0].state)
            self.assertEqual(phones[0].state['turn'], (game_no - 1) % 3)
            final = await self.play_tournament(phones)
        self.assertEqual(final['gamesPlayed'], 3)
        self.assertEqual(sum(pl['wins'] for pl in final['players']), 3)
        for p in phones:
            await p.close()

    async def test_one_phone_two_bots(self):
        phones = await self.make_room(['Таир'])
        await phones[0].send(type='start')
        await phones[0].wait(lambda: phones[0].state['phase'] in ('play', 'exchange'))
        self.assertEqual(sum(pl['bot'] for pl in phones[0].state['players']), 2)
        await self.play_tournament(phones)
        await phones[0].close()

    async def test_quick_game_with_bots(self):
        """Кнопка «Играть с ботами»: одна кнопка — и сразу партия против двух ботов."""
        me = Phone(self.client, 'Таир')
        await me.connect()
        await me.send(type='create', nick='Таир', bots=True)
        await me.wait(lambda: me.state and me.state['phase'] in ('play', 'exchange'))
        st = me.state
        self.assertEqual(st['you'], 0)
        self.assertEqual([pl['bot'] for pl in st['players']], [False, True, True])
        self.assertEqual(len(st['hand']), 18)
        # посреди партии новый человек не садится
        friend = Phone(self.client, 'Даня')
        await friend.connect()
        await friend.send(type='join', nick='Даня', code=me.code)
        await friend.wait(lambda: friend.errors)
        self.assertIn('Партия уже идёт', friend.errors[-1])
        await self.play_tournament([me])
        # после партии друг по коду садится на место бота
        await friend.send(type='join', nick='Даня', code=me.code)
        await friend.wait(lambda: friend.state is not None)
        self.assertEqual(friend.state['you'], 1)
        self.assertEqual([pl['bot'] for pl in friend.state['players']], [False, False, True])
        # вторая партия: двое людей и один бот
        await me.send(type='start')
        await me.wait(lambda: me.state['phase'] in ('play', 'exchange'))
        # состав сменился — это новая серия, снова обмен 4♠
        self.assertTrue(me.state['log'][0]['t'].startswith('Новая серия'))
        final = await self.play_tournament([me, friend])
        self.assertEqual(final['gamesPlayed'], 2)
        for p in (me, friend):
            await p.close()

    async def test_bot_waits_before_move(self):
        """Бот ходит не мгновенно, а после короткой паузы — видно, что он сделал."""
        old = server.BOT_DELAY
        server.BOT_DELAY = 0.25
        try:
            me = Phone(self.client, 'Таир')
            await me.connect()
            await me.send(type='create', nick='Таир', bots=True)
            await me.wait(lambda: me.state and me.state['phase'] in ('play', 'exchange'))
            loop = asyncio.get_running_loop()
            checked = 0
            for _ in range(200):
                st = me.state
                if st['phase'] == 'over' or checked >= 3:
                    break
                turn, seq = st['turn'], st['seq']
                if turn == 0:
                    if st['phase'] == 'exchange':
                        await self.exchange_step(me, random.Random(1))
                    elif st['canPass']:
                        await me.send(type='pass')
                    else:
                        await me.send(type='hint')
                        await me.send(type='play', cards=await asyncio.wait_for(me.hints.get(), 5))
                    await me.wait(lambda: me.state['seq'] > seq or me.state['phase'] == 'over')
                    continue
                t0 = loop.time()
                await me.wait(lambda: me.state['seq'] > seq or me.state['phase'] == 'over')
                self.assertGreaterEqual(loop.time() - t0, 0.2)
                checked += 1
            self.assertGreater(checked, 0)
            await me.close()
        finally:
            server.BOT_DELAY = old

    async def test_leave_mid_game_bot_takes_seat(self):
        """Игрок ушёл посреди партии: за него сразу ходит бот, в следующем раунде место — боту."""
        phones = await self.make_room(['Таир', 'Даня', 'Ержан'])
        await phones[0].send(type='start')
        await phones[0].wait(lambda: phones[0].state['phase'] in ('play', 'exchange'))
        dania = phones[1]
        await dania.send(type='leave')
        await phones[0].wait(lambda: phones[0].state['players'][1]['left'])
        await dania.close()
        final = await self.play_out([phones[0], phones[2]])
        self.assertEqual(len(final['finished']), 3)
        await phones[0].send(type='start')
        await phones[0].wait(lambda: phones[0].state['phase'] in ('play', 'exchange')
                             and phones[0].state['players'][1]['bot'])
        seat = phones[0].state['players'][1]
        self.assertIn('бот', seat['name'])
        final = await self.play_out([phones[0], phones[2]])
        self.assertEqual(final['gamesPlayed'], 1)
        for p in (phones[0], phones[2]):
            await p.close()

    async def test_skip_final_of_bots_and_host_leaves(self):
        """Финал одних ботов можно пропустить; ушёл хозяин — игру начинает другой человек."""
        phones = await self.make_room(['Таир', 'Даня'])
        await phones[0].send(type='start')
        await phones[0].wait(lambda: phones[0].state['phase'] in ('play', 'exchange'))
        room = server.rooms[phones[0].code]
        await self.play_out(phones)
        room.eliminated = 1  # пусть выбыл Даня, а Таир потом вышел: в финале одни боты
        room.game.finished = [0, 2, 1]
        await phones[0].send(type='leave')
        await phones[1].wait(lambda: phones[1].state['players'][0]['left'])
        await phones[1].send(type='start', new=True)
        await phones[1].wait(lambda: phones[1].state['phase'] != 'over')
        self.assertEqual(phones[1].state['round'], 1)
        self.assertFalse(any(pl['out'] for pl in phones[1].state['players']))
        self.assertTrue(phones[1].state['players'][1]['host'])
        await self.play_out([phones[1]])
        await phones[1].send(type='start')
        await phones[1].wait(lambda: phones[1].state['round'] == 2)
        for p in phones:
            await p.close()

    async def test_reconnect_and_away_player(self):
        phones = await self.make_room(['Таир', 'Даня', 'Ержан'])
        await phones[0].send(type='start')
        await phones[0].wait(lambda: phones[0].state['phase'] in ('play', 'exchange'))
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
        await phones[2].wait(lambda: phones[2].state['phase'] in ('play', 'exchange'))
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
