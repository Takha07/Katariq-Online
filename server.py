# -*- coding: utf-8 -*-
"""
Катарик онлайн — сервер.

Друзья открывают сайт с телефона, вводят ник, один создаёт комнату,
остальные входят по коду из 4 букв. Пустые места занимают боты.
Никаких аккаунтов и личных данных: только ник, и тот живёт, пока жива комната.

Запуск на своём компьютере:
    pip install -r requirements.txt
    python server.py
и открыть http://localhost:8080 (с телефона в той же Wi-Fi сети — http://IP-компьютера:8080).

На хостинге порт берётся из переменной окружения PORT.
"""

import asyncio
import hashlib
import json
import os
import random
import secrets
import time

from aiohttp import web, WSMsgType

import katariq_rules as R
from store import Store

HERE = os.path.dirname(os.path.abspath(__file__))
STATIC = os.path.join(HERE, 'static')

SEATS = 3
BOT_DELAY = 1.1            # пауза перед ходом бота, сек.
AWAY_GRACE = 45            # сколько ждём отключившегося игрока, потом за него ходит бот
TURN_LIMIT = 90            # сколько ждём того, кто на связи, но не ходит (если ждут другие люди)
ROOM_TTL = 3 * 3600        # пустую комнату удаляем через 3 часа
CODE_LETTERS = 'АБВГДЕЖИКЛМНПРСТУФХЦЧШЭЮЯ'  # без похожих на цифры и друг на друга
BOT_NAMES = ['Арман', 'Дана', 'Ерлан', 'Айгерим', 'Тимур', 'Мира', 'Санжар', 'Алия']
MAX_NICK = 16
MAX_LOG = 40


def static_version():
    """Отпечаток файлов сайта: изменился любой файл — телефоны загрузят новую версию."""
    h = hashlib.sha256()
    for name in sorted(os.listdir(STATIC)):
        path = os.path.join(STATIC, name)
        if os.path.isfile(path):
            with open(path, 'rb') as f:
                h.update(name.encode() + f.read())
    return h.hexdigest()[:10]


VERSION = static_version()

rooms = {}
store = None                # куда сохраняются комнаты (None — только в памяти)
load_lock = asyncio.Lock()


def clean_nick(text):
    text = ' '.join(str(text or '').split())[:MAX_NICK]
    return ''.join(ch for ch in text if ch.isprintable())


def card_json(card):
    if card.is_joker:
        return {'id': card.uid, 'joker': True, 'color': card.joker_color}
    return {'id': card.uid, 'r': card.rank, 'rank': R.rank_label(card.rank), 'suit': card.suit,
            'red': card.is_red}


class Seat:
    def __init__(self, name, is_bot, token=None):
        self.name = name
        self.is_bot = is_bot
        self.token = token
        self.conn = None           # открытое соединение (у ботов — нет)
        self.away_since = None     # когда отключился
        self.left = False          # сам вышел из идущей партии — за него ходит бот

    @property
    def ws(self):
        return self.conn.ws if self.conn is not None else None

    @property
    def online(self):
        return self.is_bot or self.ws is not None


class Room:
    def __init__(self, code):
        self.code = code
        self.seats = []            # Seat; индекс места = номер игрока в партии
        self.host = 0
        self.game = None
        self.log = []
        self.wins = []             # сколько турниров выиграло каждое место
        self.games_played = 0      # сколько турниров сыграно
        self.round = 0             # раунд турнира: 1 — втроём, 2 — финал вдвоём
        self.eliminated = None     # место выбывшего в первом раунде
        self.standings = None      # итог турнира: [победитель, второй, выбывший]
        self.task = None           # отложенный ход бота / за отключившегося
        self.turn_since = time.time()   # с какого момента ждём текущий ход
        self.turn_seq = None       # к какому действию относится turn_since
        self.touched = time.time()
        self.last_event = None     # последнее действие — для анимации на телефоне
        self.seq = 0               # номер последнего действия
        self.played = []           # все сыгранные в партии карты (бита + то, что сейчас на столе)

    # ---------- рассылка

    def state_for(self, idx):
        g = self.game
        players = []
        for i, s in enumerate(self.seats):
            p = {'name': s.name, 'bot': s.is_bot, 'online': s.online, 'left': s.left,
                 'host': i == self.host, 'wins': self.wins[i] if i < len(self.wins) else 0,
                 'out': i == self.eliminated}
            if g:
                gp = g.players[i]
                p['cards'] = len(gp.hand)
                p['passed'] = i in g.passed
                p['place'] = g.finished.index(i) + 1 if i in g.finished else None
            players.append(p)
        st = {'type': 'state', 'code': self.code, 'you': idx, 'players': players,
              'phase': 'lobby' if g is None else ('over' if g.over else
                                                   'exchange' if g.exchange else 'play'),
              'gamesPlayed': self.games_played, 'round': self.round, 'standings': self.standings,
              'log': [{'t': e['t'], 'k': e['k']} for e in self.log
                      if e['only'] is None or idx in e['only']],
              'event': self.last_event, 'seq': self.seq}
        if g:
            st['hand'] = [card_json(c) for c in g.players[idx].hand]
            st['turn'] = None if g.over else g.turn
            st['limit'] = self.turn_left()   # сколько секунд осталось на ход (None — не торопим)
            st['table'] = None
            if g.current is not None:
                st['table'] = {'cards': [card_json(c) for c in g.current.cards],
                               'owner': g.owner, 'text': g.current.describe()}
            mine = not g.over and g.turn == idx
            st['canPass'] = mine and g.can_pass(idx)
            st['mustPass'] = mine and g.must_pass(idx)      # побить нечем
            st['finished'] = list(g.finished)
            # бита видна всем: все сыгранные карты, кроме комбинации, что сейчас лежит на столе
            on_table = {id(c) for c in g.current.cards} if g.current is not None else set()
            # в том порядке, в каком ходили
            st['discard'] = [card_json(c) for c in self.played if id(c) not in on_table]
            ex = g.exchange
            if ex:
                st['exchange'] = {
                    'holder': ex['holder'], 'target': ex['target'],
                    'stage': 'choose' if ex['target'] is None else 'answer',
                    'candidates': g.exchange_candidates(),
                }
        return st

    async def broadcast(self):
        self.touched = time.time()
        for i, s in enumerate(self.seats):
            if s.ws is not None:
                await send(s.ws, self.state_for(i))
        if store is not None and rooms.get(self.code) is self:
            store.save_soon(self)

    # ---------- сохранение

    FIELDS = ('code', 'host', 'log', 'wins', 'games_played', 'round', 'eliminated', 'standings',
              'touched', 'last_event', 'seq')

    def dump(self):
        d = {k: getattr(self, k) for k in self.FIELDS}
        d['seats'] = [[s.name, s.is_bot, s.token, s.left] for s in self.seats]
        d['played'] = [c.uid for c in self.played]
        d['game'] = None if self.game is None else R.dump_game(self.game)
        return d

    @classmethod
    def load(cls, d):
        room = cls(d['code'])
        for k in cls.FIELDS:
            if k in d:  # комнату могла сохранить прошлая версия, где такого поля ещё не было
                setattr(room, k, d[k])
        for name, is_bot, token, left in d['seats']:
            seat = Seat(name, is_bot, token)
            seat.left = left
            seat.away_since = None if is_bot else time.time()
            room.seats.append(seat)
        deck = {c.uid: c for c in R.make_deck()}
        room.played = [deck[i] for i in d['played']]
        room.game = None if d['game'] is None else R.load_game(d['game'], deck)
        return room

    def add_log(self, text, kind='info', only=None):
        """only — места, которым видна запись (None — всем)."""
        self.log.append({'t': text, 'k': kind, 'only': only})
        del self.log[:-MAX_LOG]

    # ---------- партия

    def finalists_are_bots(self):
        """После первого раунда людей не осталось — финал можно не смотреть."""
        return (self.round == 1 and self.eliminated is not None
                and all(s.is_bot or s.left for i, s in enumerate(self.seats) if i != self.eliminated))

    def start_game(self, new_tournament=False):
        """Следующий раунд турнира, а если турнир окончен (или new_tournament) — новый турнир."""
        for i, s in enumerate(self.seats):
            if s.left:  # ушедших заменяем ботами
                self.seats[i] = Seat(s.name + ' (бот)', True)
        while len(self.seats) < SEATS:
            used = {s.name for s in self.seats}
            name = next((n for n in random.sample(BOT_NAMES, len(BOT_NAMES)) if n not in used), 'Бот')
            self.seats.append(Seat(name, True))
        while len(self.wins) < SEATS:
            self.wins.append(0)
        if self.seats[self.host].is_bot:  # хозяин ушёл — начинать игру должен кто-то из людей
            self.host = next((i for i, s in enumerate(self.seats) if not s.is_bot), self.host)
        names, bots = [s.name for s in self.seats], [s.is_bot for s in self.seats]
        self.log = []
        self.played = []
        self.seq += 1
        self.last_event = {'kind': 'deal'}
        if self.round == 1 and not new_tournament:
            # Финал: колода снова на три руки, рука выбывшего закрыта. Обмена 4♠ нет,
            # начинает тот, кто первым вышел в прошлом раунде.
            self.round = 2
            self.game = R.Game(names, bots, first=self.game.finished[0], out=self.eliminated)
            self.add_log(f'Раунд 2, финал. {self.seats[self.eliminated].name} не играет, третья рука закрыта. '
                         f'Начинает {self.seats[self.game.turn].name}.', 'sys')
            return
        self.round, self.eliminated, self.standings = 1, None, None
        # Каждый турнир начинается с обмена 4♠: в первом раунде она всегда у кого-то из троих.
        self.game = R.Game(names, bots, exchange=True)
        holder = self.seats[self.game.exchange['holder']].name
        self.add_log(f'Новый турнир. У {holder} 4♠ — может предложить её на обмен. '
                     f'Первым ходит тот, у кого окажется 4♠.', 'sys')

    def apply_events(self, events):
        g = self.game
        self.seq += 1
        passed = next((ev[1] for ev in events if ev[0] == 'pass'), None)
        for ev in events:
            kind = ev[0]
            if kind == 'play':
                _, i, combo = ev
                self.played.extend(combo.cards)
                self.add_log(f'{self.seats[i].name}: {combo.describe()}', 'play')
                self.last_event = {'kind': 'play', 'who': i, 'type': combo.type}
            elif kind == 'pass':
                self.add_log(f'{self.seats[ev[1]].name}: пас', 'pass')
                self.last_event = {'kind': 'pass', 'who': ev[1]}
            elif kind == 'out':
                i = ev[1]
                self.add_log(f'{self.seats[i].name} без карт — ' + ('проходит в финал!' if self.round == 1
                                                                   else 'победа!'), 'out')
            elif kind == 'reset':
                _, leader, combo, owner = ev
                self.add_log(f'Все спасовали. Новый круг начинает {self.seats[leader].name}.', 'sys')
                self.last_event = {'kind': 'reset', 'who': leader, 'passed': passed}
            elif kind == 'ask':
                _, h, j = ev
                self.add_log(f'{self.seats[h].name} предлагает 4♠ игроку {self.seats[j].name}.', 'sys')
                self.last_event = {'kind': 'ask', 'who': h, 'to': j}
            elif kind == 'refuse':
                self.add_log(f'{self.seats[ev[1]].name}: отказ от обмена', 'sys')
                self.last_event = {'kind': 'refuse', 'who': ev[1]}
            elif kind == 'swap':
                # какая карта ушла за 4♠, знают только эти двое
                _, h, j, card = ev
                a, b = self.seats[h].name, self.seats[j].name
                self.add_log(f'{a} и {b} обменялись. Первым ходит {self.seats[g.turn].name}.', 'sys')
                self.add_log(f'Обмен: {b} отдаёт тебе {card} за 4♠.', 'sys', only=(h,))
                self.add_log(f'Обмен: ты отдаёшь {card} и получаешь 4♠ от {a}.', 'sys', only=(j,))
                self.last_event = {'kind': 'swap', 'who': h, 'to': j}
            elif kind == 'keep':
                h = ev[1]
                self.add_log(f'{self.seats[h].name} оставил 4♠ себе и ходит первым.', 'sys')
                self.last_event = {'kind': 'keep', 'who': h}
            elif kind == 'over':
                order = ev[1]
                loser = order[-1]
                if self.round == 1:
                    self.eliminated = loser
                    self.add_log(f'Раунд 1 окончен. Выбывает {self.seats[loser].name}.', 'over')
                else:
                    self.standings = [order[0], loser, self.eliminated]
                    self.wins[order[0]] += 1
                    self.games_played += 1
                    self.add_log(f'Турнир окончен. Победитель — {self.seats[order[0]].name}!', 'over')
                self.last_event = {'kind': 'over', 'loser': loser}
        return g

    def has_people(self):
        return any(s.ws is not None for s in self.seats)

    def turn_left(self):
        """Сколько секунд осталось тому, кто на связи и должен ходить. None — его никто не ждёт."""
        g = self.game
        if g is None or g.over or self.seats[g.turn].ws is None:
            return None
        if not any(s.ws is not None for i, s in enumerate(self.seats) if i != g.turn):
            return None  # остальные — боты или не в сети
        return max(0, TURN_LIMIT - (time.time() - self.turn_since))

    def schedule(self):
        """За бота, отключившегося или слишком долго думающего игрока ходим чуть позже."""
        if self.turn_seq != self.seq:
            self.turn_seq, self.turn_since = self.seq, time.time()
        if self.task is not None and not self.task.done():
            self.task.cancel()
        self.task = None
        g = self.game
        if g is None or g.over or not self.has_people():
            return  # никого нет на связи — партия ждёт
        seat = self.seats[g.turn]
        if seat.is_bot or seat.left:
            delay = BOT_DELAY
        elif seat.ws is None:
            waited = time.time() - (seat.away_since or time.time())
            delay = max(1.5, AWAY_GRACE - waited)
        else:
            delay = self.turn_left()
            if delay is None:
                return
        self.task = asyncio.get_running_loop().create_task(self._auto_move(g.turn, delay, seat.ws))

    async def _auto_move(self, idx, delay, ws):
        try:
            await asyncio.sleep(delay)
        except asyncio.CancelledError:
            return
        g = self.game
        if g is None or g.over or g.turn != idx:
            return
        seat = self.seats[idx]
        if seat.ws is not ws:
            return  # вернулся — пусть ходит сам
        if g.exchange is not None:
            events = g.bot_exchange(idx)
        else:
            move = g.bot_move(idx)
            events = g.pass_turn(idx) if move is None else g.play(idx, move.cards)
        if not seat.is_bot:
            self.add_log(f'{seat.name} ' + ('не в сети' if ws is None else 'долго не ходит')
                         + ' — за него сходил бот.', 'sys')
        self.apply_events(events)
        self.task = None
        self.schedule()
        await self.broadcast()


async def send(ws, data):
    try:
        await ws.send_str(json.dumps(data, ensure_ascii=False))
    except Exception:
        pass


class StoreDown(Exception):
    """Хранилище не ответило: комната, возможно, есть, но прочитать её не вышло."""


async def find_room(code):
    """Комната из памяти, а после перезапуска сервера — из хранилища."""
    code = norm_code(code)
    if code in rooms or store is None or not code:
        return rooms.get(code)
    async with load_lock:
        if code not in rooms:
            try:
                data = await store.load(code)
            except Exception as e:
                raise StoreDown from e
            if data is not None:
                try:
                    rooms[code] = Room.load(data)
                except Exception as e:  # не прочитать — значит, такой комнаты больше нет
                    print(f'Комната не читается: {type(e).__name__}: {e}', flush=True)
        return rooms.get(code)


async def lose_room(room):
    """Комнату забрал новый сервер: отпускаем игроков, они сами подключатся к нему."""
    if rooms.get(room.code) is room:
        del rooms[room.code]
    if room.task is not None:
        room.task.cancel()
    for s in room.seats:
        if s.conn is not None:
            conn, s.conn = s.conn, None
            conn.room = conn.idx = None
            close_soon(conn.ws)


closing = set()


def close_soon(ws):
    """Закрыть соединение, не дожидаясь ответа: на том конце телефона уже может не быть."""
    t = asyncio.get_running_loop().create_task(ws.close())
    closing.add(t)
    t.add_done_callback(closing.discard)


async def new_code():
    for _ in range(1000):
        code = ''.join(random.choice(CODE_LETTERS) for _ in range(4))
        if code not in rooms and not (store is not None and await store.exists(code)):
            return code
    raise RuntimeError('нет свободных кодов')


def norm_code(code):
    code = str(code or '').strip().upper().replace('Ё', 'Е')
    # если набрали латиницей похожие буквы — переводим
    lat = {'A': 'А', 'B': 'В', 'E': 'Е', 'K': 'К', 'M': 'М', 'H': 'Н', 'P': 'Р', 'C': 'С', 'T': 'Т',
           'X': 'Х', 'Y': 'У'}
    return ''.join(lat.get(ch, ch) for ch in code)[:8]


def cleanup_rooms():
    now = time.time()
    for code in list(rooms):
        r = rooms[code]
        if all(s.ws is None for s in r.seats) and now - r.touched > ROOM_TTL:
            if r.task:
                r.task.cancel()
            del rooms[code]


# ---------- соединение с телефоном

class Conn:
    def __init__(self, ws):
        self.ws = ws
        self.room = None
        self.idx = None

    async def error(self, text):
        await send(self.ws, {'type': 'error', 'text': text})

    def seat(self):
        return self.room.seats[self.idx]

    async def attach(self, room, idx):
        seat = room.seats[idx]
        if seat.conn is not None and seat.conn is not self:
            old = seat.conn
            seat.conn = None
            old.room = old.idx = None
            await send(old.ws, {'type': 'kicked', 'text': 'Ты зашёл в эту комнату с другого окна.'})
            close_soon(old.ws)
        if self.room is not None and (self.room is not room or self.idx != idx):
            await self.detach(leaving=True)
        if not room.has_people():  # все были отключены — даём остальным время вернуться
            for s in room.seats:
                if s.away_since is not None:
                    s.away_since = time.time()
        room.turn_since = time.time()  # кто-то вернулся — отсчёт времени на ход заново
        self.room, self.idx = room, idx
        seat.conn = self
        seat.away_since = None
        await send(self.ws, {'type': 'joined', 'code': room.code, 'token': seat.token, 'you': idx,
                             'version': VERSION})
        room.schedule()
        await room.broadcast()

    async def handle(self, msg):
        t = msg.get('type')
        if t == 'create':
            nick = clean_nick(msg.get('nick'))
            if not nick:
                return await self.error('Напиши ник')
            cleanup_rooms()
            room = Room(await new_code())
            rooms[room.code] = room
            room.seats.append(Seat(nick, False, secrets.token_urlsafe(12)))
            room.add_log(f'{nick} создал комнату.', 'sys')
            await self.attach(room, 0)
            if msg.get('bots'):  # «Играть с ботами»: сразу партия, пустые места займут боты
                room.start_game()
                room.schedule()
                await room.broadcast()
            return

        if t == 'join':
            nick = clean_nick(msg.get('nick'))
            room = await find_room(msg.get('code'))
            if not nick:
                return await self.error('Напиши ник')
            if room is None:
                return await self.error('Комнаты с таким кодом нет')
            token = msg.get('token')
            for i, s in enumerate(room.seats):  # уже сидел здесь — возвращаем на место
                if token and s.token == token:
                    return await self.attach(room, i)
            same = [i for i, s in enumerate(room.seats) if s.name.lower() == nick.lower() and not s.is_bot]
            for i in same:  # тот же ник из другого браузера, а сам игрок не в сети — это он
                s = room.seats[i]
                if s.ws is None and not s.left:
                    s.token = secrets.token_urlsafe(12)
                    return await self.attach(room, i)
            if room.game is None:
                if len(room.seats) >= SEATS:
                    return await self.error('Комната полная')
                where = len(room.seats)
            else:
                if not room.game.over:
                    return await self.error('Партия уже идёт — зайди, когда она закончится')
                # между партиями можно сесть на место бота или вышедшего:
                # лучше на своё прежнее, потом — на место того, кто ещё не выбыл
                free = [i for i, s in enumerate(room.seats) if s.is_bot or s.left]
                if not free:
                    return await self.error('Комната полная')
                where = min(free, key=lambda i: (i not in same, i == room.eliminated and room.round == 1))
            if any(i != where for i in same):
                nick = (nick[:MAX_NICK - 2] + ' 2')
            room.seats[where:where + 1] = [Seat(nick, False, secrets.token_urlsafe(12))]
            room.add_log(f'{nick} зашёл в комнату.', 'sys')
            return await self.attach(room, where)

        if t == 'rejoin':
            room = await find_room(msg.get('code'))
            token = msg.get('token')
            if room:
                for i, s in enumerate(room.seats):
                    if token and s.token == token:
                        return await self.attach(room, i)
            return await send(self.ws, {'type': 'gone'})

        if self.room is None:
            return await self.error('Сначала зайди в комнату')
        room, idx = self.room, self.idx

        if t == 'leave':
            await self.detach(leaving=True)
            return await send(self.ws, {'type': 'left'})

        if t == 'start':
            if idx != room.host and room.seats[room.host].online:
                return await self.error('Начать может только тот, кто создал комнату')
            if room.game is not None and not room.game.over:
                return await self.error('Партия уже идёт')
            room.start_game(new_tournament=bool(msg.get('new')) and room.finalists_are_bots())
            room.schedule()
            return await room.broadcast()

        g = room.game
        if g is None:
            return await self.error('Партия ещё не началась')

        if t in ('play', 'pass', 'offer', 'choose'):
            try:
                events = self.act(g, idx, t, msg)
            except R.GameError as e:
                return await self.error(str(e))
            room.apply_events(events)
            room.schedule()
            return await room.broadcast()

        if t == 'hint':
            if g.over or g.turn != idx or g.exchange is not None:
                return await self.error('Сейчас не твой ход')
            move = g.hint(idx)
            ids = [] if move is None else [c.uid for c in move.cards]
            return await send(self.ws, {'type': 'hint', 'cards': ids})

        return await self.error('Неизвестная команда')

    @staticmethod
    def act(g, idx, t, msg):
        """Ход, пас или шаг обмена. Возвращает события, при ошибке — GameError."""
        hand = {c.uid: c for c in g.players[idx].hand}
        try:
            if t == 'pass':
                return g.pass_turn(idx)
            if t == 'choose':
                j = msg.get('to')
                return g.exchange_choose(idx, None if j is None else int(j))
            if t == 'offer':
                card = msg.get('card')
                return g.exchange_answer(idx, None if card is None else hand[int(card)])
            return g.play(idx, [hand[int(x)] for x in msg.get('cards') or []])
        except KeyError:
            raise R.GameError('Этих карт нет в руке')
        except (ValueError, TypeError):
            raise R.GameError('Не понял ход')

    async def detach(self, leaving=False):
        room = self.room
        if room is None:
            return
        idx = self.idx
        seat = room.seats[idx]
        if seat.conn is self:
            seat.conn = None
            seat.away_since = time.time()
        self.room = self.idx = None
        if leaving and room.game is None:
            # в лобби просто освобождаем место
            room.seats.pop(idx)
            room.add_log(f'{seat.name} вышел из комнаты.', 'sys')
            if not any(not s.is_bot for s in room.seats):
                del rooms[room.code]
                if store is not None:
                    await store.delete(room.code)
                return
            if room.host == idx or room.host >= len(room.seats):
                room.host = 0
            elif room.host > idx:
                room.host -= 1
            for i, s in enumerate(room.seats):
                if s.conn is not None:
                    s.conn.idx = i
                    await send(s.ws, {'type': 'joined', 'code': room.code, 'token': s.token, 'you': i})
        elif leaving:
            seat.left, seat.token = True, None
            room.add_log(f'{seat.name} вышел.' + ('' if idx == room.eliminated
                                                  else ' Дальше за него играет бот.'), 'sys')
        room.schedule()
        await room.broadcast()


async def ws_handler(request):
    ws = web.WebSocketResponse(heartbeat=25, max_msg_size=8192)
    await ws.prepare(request)
    conn = Conn(ws)
    request.app[SOCKETS].add(ws)
    try:
        async for m in ws:
            if m.type != WSMsgType.TEXT:
                continue
            try:
                msg = json.loads(m.data)
                if not isinstance(msg, dict):
                    raise ValueError
            except ValueError:
                continue
            if msg.get('type') == 'ping':
                await send(ws, {'type': 'pong'})
                continue
            await conn.handle(msg)
    except StoreDown:
        await ws.close()   # телефон сам попробует ещё раз
    finally:
        request.app[SOCKETS].discard(ws)
        await conn.detach()
    return ws


async def index(request):
    with open(os.path.join(STATIC, 'index.html'), encoding='utf-8') as f:
        html = f.read().replace('{{version}}', VERSION)
    return web.Response(text=html, content_type='text/html', headers={'Cache-Control': 'no-cache'})


async def health(request):
    return web.Response(text='ok')


SOCKETS = web.AppKey('sockets', set)     # открытые соединения


async def open_store(app):
    global store, load_lock
    url = os.environ.get('REDIS_URL')
    store, load_lock = (Store(url, ROOM_TTL) if url else None), asyncio.Lock()
    if store is not None:
        store.on_lost = lose_room


async def shut_down(app):
    """Сервер останавливают: сохраняем комнаты и отпускаем телефоны — они подключатся к новому."""
    if store is not None:
        for room in list(rooms.values()):
            store.save_soon(room)
    await asyncio.gather(*(ws.close(code=1001) for ws in list(app[SOCKETS])), return_exceptions=True)
    if store is not None:
        await store.close()


def make_app():
    app = web.Application()
    app[SOCKETS] = set()
    app.on_startup.append(open_store)
    app.on_shutdown.append(shut_down)
    app.router.add_get('/', index)
    app.router.add_get('/ws', ws_handler)
    app.router.add_get('/health', health)
    app.router.add_static('/static/', STATIC)
    return app


if __name__ == '__main__':
    port = int(os.environ.get('PORT', 8080))
    print(f'Катарик онлайн: http://localhost:{port}')
    web.run_app(make_app(), host='0.0.0.0', port=port, print=None)
