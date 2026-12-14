# -*- coding: utf-8 -*-
"""
Правила Катарика — точная копия части ПРАВИЛА из katariq.py (настольная версия).
Здесь нет ни графики, ни сети: только карты, комбинации, ход партии и бот.
Если меняешь правила — меняй в обоих файлах одинаково.

* 54 карты: от 2 до туза в четырёх мастях и 2 джокера. Раздаются все, по 18.
* Старшинство: 4 < 5 < … < 10 < J < Q < K < A < 2 < 3, джокер — самая старшая одиночная.
  Катарик и цепочка пар идут по этому же порядку: …Q-K-A-2-3 можно, а «через край» 3-4 нельзя.
* Ходы: одиночная, пара, тройка, бомба (4 одинаковые), катарик (4+ карты подряд),
  цепочка пар (3+ пары подряд). Джокер ходит только одиночной картой.
* Бить нужно той же комбинацией, но старше; катарик и цепочку пар — той же длины.
  Тройка бьёт одиночную, пару, катарик и цепочку пар. Бомба бьёт всё,
  а её саму — только старшая бомба.
* Можешь побить — обязан ходить. Все спасовали — новый круг, ходит тот, кто сыграл
  последним (если он уже вышел — следующий за ним).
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
        return 'invalid'  # джокер ходит только одиночной картой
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
    ('over', порядок_выхода)."""

    def __init__(self, names, bots, rng=None, first=0):
        self.rng = rng or random.Random()
        self.players = [Player(n, b) for n, b in zip(names, bots)]
        deck = make_deck(self.rng)
        for i, card in enumerate(deck):
            self.players[i % len(self.players)].hand.append(card)
        for p in self.players:
            p.hand.sort(key=Card.sort_key)
        self.turn = first
        self.current = None       # комбинация на столе
        self.owner = None         # кто её сыграл
        self.passed = set()       # кто спасовал после последнего хода
        self.finished = []        # порядок выхода (последний — проигравший)
        self.over = False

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
        i = self.turn if i is None else i
        return self.current is not None and not self.legal(i)

    def opponent_min_cards(self, i):
        others = [len(p.hand) for j, p in enumerate(self.players) if j != i and p.hand]
        return min(others) if others else 99

    def bot_move(self, i=None):
        i = self.turn if i is None else i
        return choose_move(self.players[i].hand, self.current, self.opponent_min_cards(i))

    # --- действия
    def play(self, i, cards):
        if self.over:
            raise GameError('Партия уже окончена')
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
        if self.current is None:
            raise GameError('Ты начинаешь круг — пасовать нельзя')
        if self.legal(i):
            raise GameError('Есть чем побить — пасовать нельзя')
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


def simulate(seed=None, names=('Игрок', 'Бот 1', 'Бот 2'), max_steps=2000):
    """Партия, где за всех ходят боты. Возвращает (игра, список событий). Нужна для проверок."""
    game = Game(list(names), [True] * len(names), rng=random.Random(seed))
    log = []
    for _ in range(max_steps):
        if game.over:
            return game, log
        move = game.bot_move()
        if move is None:
            log += game.pass_turn(game.turn)
        else:
            log += game.play(game.turn, move.cards)
    raise RuntimeError('Партия не закончилась — зависание')
