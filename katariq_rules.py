# -*- coding: utf-8 -*-
"""
Правила Катарика (в настольной версии katariq.txt — старые правила).
Здесь нет ни графики, ни сети: только карты, комбинации, ход партии и бот.
Комбинации записаны ещё и в static/app.js (подсказка на телефоне) — меняй в обоих файлах.

* 54 карты: от 2 до туза в четырёх мастях и 2 джокера. Раздаются все, по 18.
* Старшинство: 4 < 5 < … < 10 < J < Q < K < A < 2 < 3, джокер — самая старшая одиночная.
  Катарик и цепочка пар идут по этому же порядку: …Q-K-A-2-3 можно, а «через край» 3-4 нельзя.
* Ходы: одиночная, пара, тройка, бомба (4 одинаковые), катарик (4+ карты подряд),
  цепочка пар (3+ пары подряд). Джокер ходит одиночной картой, а два джокера — самая старшая
  пара. С другими картами джокер не сочетается.
* Бить нужно той же комбинацией, но старше; катарик и цепочку пар — той же длины.
  Тройка бьёт одиночную, пару, катарик и цепочку пар. Бомба бьёт всё,
  а её саму — только старшая бомба.
* Начинаешь круг — обязан сходить. Отвечать на чужую комбинацию не обязательно:
  можно спасовать, даже если есть чем побить. Все спасовали — новый круг, ходит тот,
  кто сыграл последним (если он уже вышел — следующий за ним).
* Обмен четвёркой пик (в начале каждого турнира, перед первым раундом):
  у кого 4♠, тот сам решает, кому её предложить, или оставляет себе. Выбранный игрок
  отдаёт за неё одну свою карту или отказывается; после отказа можно предложить второму.
  Какую карту отдали, хозяин 4♠ узнаёт только после обмена, а третий игрок не узнаёт вовсе.
  Первым ходит тот, у кого 4♠ после обмена.
* Турнир — два раунда. Кто остался с картами в первом раунде, выбывает. Во втором колоду
  снова раздают на три руки, но рука выбывшего закрыта: ею никто не играет.
"""

import random
from collections import Counter

# ===========================================================================
#                                ПРАВИЛА
# ===========================================================================

# Ранг карты — её сила: 4..10, J=11, Q=12, K=13, A=14, двойка=15, тройка=16 (самые старшие).
TWO, THREE = 15, 16
RANK_NAMES = {11: 'J', 12: 'Q', 13: 'K', 14: 'A', TWO: '2', THREE: '3'}
SUITS = ['♠', '♥', '♦', '♣']
RED_SUITS = {'♥', '♦'}
JOKER_STRENGTH = 1000
JOKER_KEY = 'JOKER'

TYPE_NAMES = {
    'single': 'одиночная',
    'pair': 'пара',
    'triple': 'тройка',
    'bomb': 'бомба',
    'katarik': 'катарик',
    'pair_sequence': 'цепочка пар',
}


def rank_label(rank):
    return RANK_NAMES.get(rank, str(rank))


class Card:
    __slots__ = ('suit', 'rank', 'is_joker', 'uid', 'joker_color')

    def __init__(self, suit, rank, is_joker=False, uid=0, joker_color='red'):
        self.suit = suit
        self.rank = rank
        self.is_joker = is_joker
        self.uid = uid
        self.joker_color = joker_color

    @property
    def key(self):
        """Ключ для сравнения «по номиналу»: ранг или JOKER."""
        return JOKER_KEY if self.is_joker else self.rank

    @property
    def is_red(self):
        if self.is_joker:
            return self.joker_color == 'red'
        return self.suit in RED_SUITS

    def sort_key(self):
        if self.is_joker:
            return (JOKER_STRENGTH, 0 if self.joker_color == 'red' else 1)
        return (self.rank, SUITS.index(self.suit))

    def __str__(self):
        if self.is_joker:
            return 'Джокер'
        return f"{rank_label(self.rank)}{self.suit}"

    __repr__ = __str__


def make_deck(rng=None):
    deck = []
    uid = 0
    for suit in SUITS:
        for rank in range(4, THREE + 1):  # от четвёрки до тройки
            deck.append(Card(suit, rank, uid=uid))
            uid += 1
    deck.append(Card(None, None, True, uid=uid, joker_color='red'))
    deck.append(Card(None, None, True, uid=uid + 1, joker_color='black'))
    (rng or random).shuffle(deck)
    return deck


class Combo:
    def __init__(self, type_, cards):
        self.type = type_
        self.cards = sorted(cards, key=Card.sort_key)
        self.strength = self._strength()

    def _strength(self):
        top = self.cards[-1]
        if top.is_joker:
            return JOKER_STRENGTH
        if self.type in ('triple', 'bomb', 'pair'):
            return self.cards[0].rank
        return top.rank  # single, katarik, pair_sequence — по старшей карте

    @property
    def has_joker(self):
        return any(c.is_joker for c in self.cards)

    @property
    def low(self):
        return self.cards[0].rank if not self.cards[0].is_joker else JOKER_STRENGTH

    def describe(self):
        t = self.type
        if t == 'single':
            if self.cards[0].is_joker:
                return 'джокер'
            return f"одиночная {rank_label(self.cards[0].rank)}"
        if t == 'pair' and self.has_joker:
            return 'пара джокеров'
        if t in ('pair', 'triple', 'bomb'):
            return f"{TYPE_NAMES[t]} {rank_label(self.cards[0].rank)}"
        lo, hi = rank_label(self.cards[0].rank), rank_label(self.cards[-1].rank)
        return f"{TYPE_NAMES[t]} {lo}–{hi}"

    def keys(self):
        return Counter(c.key for c in self.cards)

    def __repr__(self):
        return f"Combo({self.type}, {self.cards})"


def determine_type(cards):
    """Тип комбинации по набору карт. Порядок выбора не важен."""
    if not cards:
        return 'invalid'
    n = len(cards)
    if n == 1:
        return 'single'
    if any(c.is_joker for c in cards):
        # два джокера — пара; с другими картами джокер не сочетается
        return 'pair' if n == 2 and all(c.is_joker for c in cards) else 'invalid'
    ranks = sorted(c.rank for c in cards)
    distinct = sorted(set(ranks))
    if len(distinct) == 1:  # одинаковые: бомбу проверяем раньше цепочки пар
        return {2: 'pair', 3: 'triple', 4: 'bomb'}.get(n, 'invalid')
    consecutive = all(b == a + 1 for a, b in zip(distinct, distinct[1:]))
    if not consecutive:
        return 'invalid'
    if n >= 4 and len(distinct) == n:
        return 'katarik'
    counts = Counter(ranks)
    if len(distinct) >= 3 and all(counts[r] == 2 for r in distinct):
        return 'pair_sequence'
    return 'invalid'


def make_combo(cards):
    t = determine_type(cards)
    return None if t == 'invalid' else Combo(t, list(cards))


def can_beat(new, curr):
    """Можно ли сыграть комбинацию new поверх curr (curr=None — свой круг)."""
    if new is None:
        return False
    if curr is None:
        return True
    if new.type == 'bomb':
        return curr.type != 'bomb' or new.strength > curr.strength
    if curr.type == 'bomb':
        return False
    if new.type == 'triple':
        if curr.type == 'triple':
            return new.strength > curr.strength
        return True  # тройка бьёт одиночную, пару, катарик и цепочку пар
    if new.type != curr.type:
        return False
    if new.type in ('katarik', 'pair_sequence') and len(new.cards) != len(curr.cards):
        return False
    return new.strength > curr.strength


def _runs(ranks, min_len):
    """Все отрезки подряд идущих рангов длины >= min_len."""
    ranks = sorted(set(ranks))
    out = []
    for i in range(len(ranks)):
        seq = [ranks[i]]
        for j in range(i + 1, len(ranks)):
            if ranks[j] != seq[-1] + 1:
                break
            seq.append(ranks[j])
            if len(seq) >= min_len:
                out.append(list(seq))
    return out


def all_combos(hand):
    """Все комбинации, которые можно собрать из руки (по одной на каждый вариант номиналов)."""
    by_rank = {}
    jokers = []
    for c in sorted(hand, key=Card.sort_key):
        if c.is_joker:
            jokers.append(c)
        else:
            by_rank.setdefault(c.rank, []).append(c)
    combos = []
    for rank in sorted(by_rank):
        cards = by_rank[rank]
        combos.append(Combo('single', cards[:1]))
        if len(cards) >= 2:
            combos.append(Combo('pair', cards[:2]))
        if len(cards) >= 3:
            combos.append(Combo('triple', cards[:3]))
        if len(cards) >= 4:
            combos.append(Combo('bomb', cards[:4]))
    if jokers:
        combos.append(Combo('single', jokers[:1]))
    if len(jokers) == 2:
        combos.append(Combo('pair', jokers))
    for seq in _runs(by_rank.keys(), 4):
        combos.append(Combo('katarik', [by_rank[r][0] for r in seq]))
    pair_ranks = [r for r, cs in by_rank.items() if len(cs) >= 2]
    for seq in _runs(pair_ranks, 3):
        cards = []
        for r in seq:
            cards.extend(by_rank[r][:2])
        combos.append(Combo('pair_sequence', cards))
    return combos


def legal_moves(hand, curr):
    return [c for c in all_combos(hand) if can_beat(c, curr)]


def choose_move(hand, curr, opponent_min_cards=99):
    """Ход бота (и подсказка для игрока). None — пас (только если побить нечем)."""
    legal = legal_moves(hand, curr)
    if not legal:
        return None
    for c in legal:  # можно выйти одним ходом — выходим
        if len(c.cards) == len(hand):
            return c
    counts = Counter(c.key for c in hand)
    weights = {2: 1, 3: 2, 4: 4}

    def breaks(c):
        """Насколько ход разбивает пары, тройки и бомбы в руке."""
        used = c.keys()
        return sum(weights.get(counts[k], 0) for k, n in used.items()
                   if k != JOKER_KEY and n < counts[k])

    danger = opponent_min_cards <= 2  # соперник почти вышел — играем жёстче
    if curr is None:
        def key(c):
            return (c.has_joker, c.type == 'bomb',
                    danger and len(c.cards) <= opponent_min_cards,
                    c.low + 3 * breaks(c), -len(c.cards))
    else:
        def key(c):
            beater = c.type != curr.type  # тройка или бомба вместо такой же комбинации
            if danger:
                return (c.type == 'bomb', c.has_joker and c.type != curr.type, breaks(c) >= 4,
                        -c.strength if not beater else 0, len(c.cards))
            return (c.has_joker, c.type == 'bomb', beater, breaks(c), c.strength, len(c.cards))
    return min(legal, key=key)


# После обмена первым ходит тот, у кого теперь 4♠ (False — ходит тот, у кого она была в начале).
FIRST_MOVE_WITH_FOUR = True


def is_four_spades(card):
    return not card.is_joker and card.rank == 4 and card.suit == '♠'


class GameError(Exception):
    pass


class Player:
    def __init__(self, name, is_bot):
        self.name = name
        self.is_bot = is_bot
        self.hand = []


class Game:
    """Состояние партии без всякой графики. Каждое действие возвращает список событий:
    ('play', i, combo), ('pass', i), ('out', i, место), ('reset', ведущий, combo, владелец),
    ('over', порядок_выхода).
    С exchange=True партия начинается с обмена 4♠: ('ask', хозяин, j), ('refuse', j), затем
    ('swap', хозяин, j, карта) или ('keep', хозяин). Пока идёт обмен, turn — тот, кто
    сейчас решает. Карту из 'swap' можно показывать только этим двоим.
    out — место выбывшего: рука ему сдаётся, но лежит закрытой в dead, и он не играет."""

    def __init__(self, names, bots, rng=None, first=0, exchange=False, out=None):
        self.rng = rng or random.Random()
        self.players = [Player(n, b) for n, b in zip(names, bots)]
        deck = make_deck(self.rng)
        for i, card in enumerate(deck):
            self.players[i % len(self.players)].hand.append(card)
        for p in self.players:
            p.hand.sort(key=Card.sort_key)
        self.dead = []            # закрытая рука выбывшего
        if out is not None:
            self.dead, self.players[out].hand = self.players[out].hand, []
        self.turn = first
        self.current = None       # комбинация на столе
        self.owner = None         # кто её сыграл
        self.passed = set()       # кто спасовал после последнего хода
        self.finished = []        # порядок выхода (последний — проигравший)
        self.over = False
        self.exchange = None      # идёт обмен 4♠: {'holder', 'target', 'refused'}
        holder = next((i for i, p in enumerate(self.players)
                       if any(is_four_spades(c) for c in p.hand)), None)
        if exchange and holder is not None:
            # target — кому сейчас предложена 4♠ (None — решает хозяин)
            self.exchange = {'holder': holder, 'target': None, 'refused': []}
            self.turn = holder

    # --- вспомогательное
    def active(self):
        return [i for i, p in enumerate(self.players) if p.hand]

    def next_active(self, i):
        """Следующий игрок, у которого ещё есть карты (игроков без карт пропускаем)."""
        n = len(self.players)
        for step in range(1, n + 1):
            j = (i + step) % n
            if self.players[j].hand:
                return j
        return i

    def legal(self, i=None):
        i = self.turn if i is None else i
        return legal_moves(self.players[i].hand, self.current)

    def can_pass(self, i=None):
        """Пасовать можно всегда, когда отвечаешь на чужую комбинацию."""
        return self.exchange is None and self.current is not None

    def must_pass(self, i=None):
        """Побить нечем — остаётся только пас."""
        i = self.turn if i is None else i
        return self.can_pass(i) and not self.legal(i)

    def opponent_min_cards(self, i):
        others = [len(p.hand) for j, p in enumerate(self.players) if j != i and p.hand]
        return min(others) if others else 99

    def hint(self, i=None):
        """Подсказка игроку: лучший ход, если есть чем побить (None — побить нечем)."""
        i = self.turn if i is None else i
        return choose_move(self.players[i].hand, self.current, self.opponent_min_cards(i))

    def bot_move(self, i=None):
        """Ход бота. None — пас: когда побить нечем или жалко тратить сильные карты."""
        i = self.turn if i is None else i
        move = self.hint(i)
        if move is not None and self.current is not None and self._bot_holds_back(i, move):
            return None
        return move

    def _bot_holds_back(self, i, move):
        """Бот бережёт джокеры, двойки-тройки и бомбы, пока никто не близок к выходу."""
        hand = self.players[i].hand
        if len(move.cards) == len(hand) or len(hand) <= 5:
            return False
        if self.opponent_min_cards(i) <= 3:
            return False
        bomb_on_small = move.type == 'bomb' and self.current.type != 'bomb'
        return move.has_joker or bomb_on_small or move.low >= TWO

    # --- обмен четвёркой пик (в начале каждого турнира)
    def exchange_candidates(self):
        """Кому хозяин 4♠ ещё может её предложить."""
        ex = self.exchange
        return [j for j in self.active() if j != ex['holder'] and j not in ex['refused']]

    def _exchange_check(self, i, holder):
        if self.exchange is None:
            raise GameError('Обмена сейчас нет')
        if i != self.turn:
            raise GameError('Сейчас решает другой игрок')
        if holder != (i == self.exchange['holder']):
            raise GameError('Сейчас не этот шаг обмена')
        return self.exchange

    def exchange_choose(self, i, j):
        """Хозяин 4♠ предлагает её игроку j (None — оставляет себе)."""
        ex = self._exchange_check(i, holder=True)
        if j is None:
            return self._keep_four()
        if j not in self.exchange_candidates():
            raise GameError('Этому игроку нельзя предложить обмен')
        ex['target'] = j
        self.turn = j
        return [('ask', i, j)]

    def exchange_answer(self, i, card):
        """Игрок i отдаёт карту за 4♠ (card=None — отказ). Согласие сразу завершает обмен."""
        ex = self._exchange_check(i, holder=False)
        h = ex['holder']
        if card is None:
            ex['refused'].append(i)
            ex['target'] = None
            self.turn = h
            events = [('refuse', i)]
            return events if self.exchange_candidates() else events + self._keep_four()
        if id(card) not in {id(c) for c in self.players[i].hand}:
            raise GameError('Этой карты нет в руке')
        four = next(c for c in self.players[h].hand if is_four_spades(c))
        self.players[h].hand = [c for c in self.players[h].hand if c is not four] + [card]
        self.players[i].hand = [c for c in self.players[i].hand if c is not card] + [four]
        for k in (h, i):
            self.players[k].hand.sort(key=Card.sort_key)
        self.exchange = None
        self.turn = i if FIRST_MOVE_WITH_FOUR else h
        return [('swap', h, i, card)]

    def _keep_four(self):
        h = self.exchange['holder']
        self.exchange = None
        self.turn = h
        return [('keep', h)]

    def bot_exchange_choose(self):
        """Бот всегда хочет избавиться от 4♠ — самой слабой карты, взамен подойдёт любая.
        Откажет один — предложит второму."""
        return self.rng.choice(self.exchange_candidates())

    def bot_exchange_answer(self, i):
        """Бот платит за право ходить первым одиночной картой, чтобы не ломать пары:
        младшей от 9 до туза, а если таких нет — старшей из мелких. Нет одиночных — отказ."""
        hand = self.players[i].hand
        counts = Counter(c.key for c in hand)
        singles = sorted((c for c in hand if not c.is_joker and counts[c.key] == 1 and c.rank < TWO),
                         key=Card.sort_key)
        return next((c for c in singles if c.rank >= 9), singles[-1] if singles else None)

    def bot_exchange(self, i=None):
        """Сделать шаг обмена за бота (или за отключившегося игрока)."""
        i = self.turn if i is None else i
        if i == self.exchange['holder']:
            return self.exchange_choose(i, self.bot_exchange_choose())
        return self.exchange_answer(i, self.bot_exchange_answer(i))

    # --- действия
    def play(self, i, cards):
        if self.over:
            raise GameError('Партия уже окончена')
        if self.exchange is not None:
            raise GameError('Сначала обмен четвёркой пик')
        if i != self.turn:
            raise GameError('Сейчас не твой ход')
        hand = self.players[i].hand
        ids = {id(c) for c in cards}
        if not cards or len(ids) != len(cards) or not ids <= {id(c) for c in hand}:
            raise GameError('Этих карт нет в руке')
        combo = make_combo(cards)
        if combo is None:
            raise GameError('Такой комбинации нет')
        if not can_beat(combo, self.current):
            raise GameError(f'Это не бьёт: {self.current.describe()}')
        self.players[i].hand = [c for c in hand if id(c) not in ids]
        self.current, self.owner, self.passed = combo, i, set()
        events = [('play', i, combo)]
        if not self.players[i].hand:
            self.finished.append(i)
            events.append(('out', i, len(self.finished)))
        return events + self._advance(i)

    def pass_turn(self, i):
        if self.over:
            raise GameError('Партия уже окончена')
        if i != self.turn:
            raise GameError('Сейчас не твой ход')
        if self.exchange is not None:
            raise GameError('Сначала обмен четвёркой пик')
        if self.current is None:
            raise GameError('Ты начинаешь круг — пасовать нельзя')
        self.passed.add(i)
        return [('pass', i)] + self._advance(i)

    def _advance(self, i):
        active = self.active()
        if len(active) <= 1:
            self.finished.extend(active)
            self.over = True
            return [('over', list(self.finished))]
        responders = [p for p in active if p != self.owner]
        if self.current is not None and all(p in self.passed for p in responders):
            leader = self.owner if self.players[self.owner].hand else self.next_active(self.owner)
            event = ('reset', leader, self.current, self.owner)
            self.current, self.passed, self.turn = None, set(), leader
            return [event]
        self.turn = self.next_active(i)
        return []


def dump_game(g):
    """Партия в виде простых данных (для сохранения). Карта — это её номер uid."""
    ids = lambda cards: [c.uid for c in cards]
    return {'names': [p.name for p in g.players], 'bots': [p.is_bot for p in g.players],
            'hands': [ids(p.hand) for p in g.players], 'dead': ids(g.dead), 'turn': g.turn,
            'current': None if g.current is None else ids(g.current.cards), 'owner': g.owner,
            'passed': sorted(g.passed), 'finished': g.finished, 'over': g.over, 'exchange': g.exchange}


def load_game(d, deck):
    """Обратно из dump_game. deck — все карты по номерам: {uid: Card}."""
    cards = lambda ids: [deck[i] for i in ids]
    g = Game(d['names'], d['bots'])
    for p, hand in zip(g.players, d['hands']):
        p.hand = cards(hand)
    g.dead, g.turn, g.owner = cards(d['dead']), d['turn'], d['owner']
    g.current = None if d['current'] is None else make_combo(cards(d['current']))
    g.passed, g.finished, g.over, g.exchange = set(d['passed']), d['finished'], d['over'], d['exchange']
    return g


def simulate(seed=None, names=('Игрок', 'Бот 1', 'Бот 2'), max_steps=2000, exchange=False,
             first=0, out=None):
    """Партия, где за всех ходят боты. Возвращает (игра, список событий). Нужна для проверок."""
    game = Game(list(names), [True] * len(names), rng=random.Random(seed), exchange=exchange,
                first=first, out=out)
    log = []
    for _ in range(max_steps):
        if game.over:
            return game, log
        if game.exchange is not None:
            log += game.bot_exchange()
            continue
        move = game.bot_move()
        if move is None:
            log += game.pass_turn(game.turn)
        else:
            log += game.play(game.turn, move.cards)
    raise RuntimeError('Партия не закончилась — зависание')
