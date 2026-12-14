# -*- coding: utf-8 -*-
"""Проверки правил Катарика. Запуск: python -m unittest test_katariq  (из папки katariq-online: python -m unittest discover tests)."""
import itertools
import os
import random
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import katariq_rules as K  # noqa: E402

_uid = itertools.count(1000)


def c(rank, suit='♠'):
    return K.Card(suit, rank, uid=next(_uid))


def joker(color='red'):
    return K.Card(None, None, True, uid=next(_uid), joker_color=color)


def cards(*ranks):
    """Несколько карт, у одинаковых рангов разные масти."""
    seen = {}
    out = []
    for r in ranks:
        k = seen.get(r, 0)
        seen[r] = k + 1
        out.append(c(r, K.SUITS[k]))
    return out


class Bug1BombNotPairSequence(unittest.TestCase):
    def test_four_of_a_kind_is_bomb(self):
        self.assertEqual(K.determine_type(cards(9, 9, 9, 9)), 'bomb')

    def test_bomb_beats_pair_sequence(self):
        seq = K.make_combo(cards(5, 5, 6, 6, 7, 7))
        bomb = K.make_combo(cards(3, 3, 3, 3))
        self.assertTrue(K.can_beat(bomb, seq))
        self.assertFalse(K.can_beat(seq, bomb))


class Bug2SelectionOrder(unittest.TestCase):
    def test_any_order_same_type(self):
        base = [5, 6, 7, 8]
        for perm in itertools.permutations(base):
            self.assertEqual(K.determine_type(cards(*perm)), 'katarik', perm)
        for perm in itertools.permutations([5, 5, 6, 6, 7, 7]):
            self.assertEqual(K.determine_type(cards(*perm)), 'pair_sequence', perm)

    def test_strength_independent_of_order(self):
        a = K.make_combo(cards(8, 6, 7, 5))
        b = K.make_combo(cards(5, 6, 7, 8))
        self.assertEqual(a.strength, b.strength)


class Bug3PairSequenceConsecutive(unittest.TestCase):
    def test_gap_is_invalid(self):
        self.assertEqual(K.determine_type(cards(5, 5, 9, 9, 10, 10)), 'invalid')
        self.assertEqual(K.determine_type(cards(5, 5, 6, 6, 8, 8)), 'invalid')

    def test_consecutive_is_valid(self):
        self.assertEqual(K.determine_type(cards(12, 12, 13, 13, 14, 14)), 'pair_sequence')

    def test_two_pairs_is_not_a_sequence(self):
        self.assertEqual(K.determine_type(cards(5, 5, 6, 6)), 'invalid')

    def test_katarik_gap_invalid(self):
        self.assertEqual(K.determine_type(cards(5, 6, 8, 9)), 'invalid')


class Bug4JokerInPair(unittest.TestCase):
    def test_joker_pair_is_invalid_not_crash(self):
        self.assertEqual(K.determine_type([joker(), c(7)]), 'invalid')
        self.assertEqual(K.determine_type([joker('red'), joker('black')]), 'invalid')
        self.assertIsNone(K.make_combo([joker(), c(7)]))

    def test_game_rejects_joker_pair(self):
        g = K.Game(['A', 'B', 'C'], [False, True, True], rng=random.Random(1))
        g.players[0].hand = [joker(), c(7), c(9)]
        with self.assertRaises(K.GameError):
            g.play(0, g.players[0].hand[:2])
        self.assertEqual(len(g.players[0].hand), 3)

    def test_joker_single_is_strongest(self):
        j = K.make_combo([joker()])
        ace = K.make_combo([c(14)])
        self.assertTrue(K.can_beat(j, ace))
        self.assertFalse(K.can_beat(ace, j))
        self.assertFalse(K.can_beat(K.make_combo([joker('black')]), j))


class Bug5EmptyHandsSkipped(unittest.TestCase):
    def make(self):
        g = K.Game(['A', 'B', 'C'], [True, True, True], rng=random.Random(2))
        return g

    def test_turn_skips_player_who_went_out(self):
        g = self.make()
        g.players[0].hand = [c(5)]
        g.players[1].hand = []           # уже вышел
        g.finished = [1]
        g.players[2].hand = cards(9, 10)
        events = g.play(0, g.players[0].hand)
        # игрок 0 вышел, остался один игрок -> партия окончена
        self.assertTrue(g.over)
        self.assertEqual(g.finished, [1, 0, 2])
        self.assertEqual(events[-1][0], 'over')

    def test_turn_never_goes_to_empty_hand(self):
        g = self.make()
        g.players[0].hand = cards(5, 6)
        g.players[1].hand = []
        g.finished = [1]
        g.players[2].hand = cards(9, 10)
        g.play(0, [g.players[0].hand[0]])
        self.assertEqual(g.turn, 2)

    def test_lead_passes_on_when_owner_went_out(self):
        g = self.make()
        g.players[0].hand = [c(14)]
        g.players[1].hand = cards(3, 4)
        g.players[2].hand = cards(5, 6)
        g.play(0, g.players[0].hand)          # игрок 0 вышел тузом
        self.assertEqual(g.turn, 1)
        g.pass_turn(1)
        events = g.pass_turn(2)
        self.assertEqual(events[-1][0], 'reset')
        self.assertEqual(g.turn, 1)           # круг начинает следующий за вышедшим
        self.assertIsNone(g.current)


class OtherRules(unittest.TestCase):
    def test_deck(self):
        deck = K.make_deck(random.Random(0))
        self.assertEqual(len(deck), 54)
        self.assertEqual(sum(1 for x in deck if x.is_joker), 2)

    def test_deal_18_each(self):
        g = K.Game(['A', 'B', 'C'], [False, True, True], rng=random.Random(3))
        self.assertEqual([len(p.hand) for p in g.players], [18, 18, 18])

    def test_two_is_lowest(self):
        self.assertTrue(K.can_beat(K.make_combo([c(3)]), K.make_combo([c(2)])))
        self.assertFalse(K.can_beat(K.make_combo([c(2)]), K.make_combo([c(3)])))

    def test_triple_beats(self):
        t = K.make_combo(cards(4, 4, 4))
        for other in (cards(14), cards(13, 13), cards(10, 11, 12, 13, 14), cards(8, 8, 9, 9, 10, 10)):
            self.assertTrue(K.can_beat(t, K.make_combo(other)))
        self.assertTrue(K.can_beat(t, K.make_combo([joker()])))
        self.assertFalse(K.can_beat(t, K.make_combo(cards(5, 5, 5))))
        self.assertFalse(K.can_beat(t, K.make_combo(cards(2, 2, 2, 2))))

    def test_same_length_required(self):
        a = K.make_combo(cards(3, 4, 5, 6))
        b = K.make_combo(cards(7, 8, 9, 10, 11))
        self.assertFalse(K.can_beat(b, a))

    def test_cannot_pass_when_can_beat(self):
        g = K.Game(['A', 'B', 'C'], [False, True, True], rng=random.Random(4))
        g.players[0].hand = cards(5, 6)
        g.players[1].hand = cards(9, 2)
        g.players[2].hand = cards(3, 4)
        g.play(0, [g.players[0].hand[0]])
        with self.assertRaises(K.GameError):
            g.pass_turn(1)

    def test_cannot_pass_on_own_lead(self):
        g = K.Game(['A', 'B', 'C'], [False, True, True], rng=random.Random(5))
        with self.assertRaises(K.GameError):
            g.pass_turn(0)


class FullGames(unittest.TestCase):
    def test_many_simulated_games_finish(self):
        for seed in range(300):
            game, log = K.simulate(seed)
            self.assertTrue(game.over)
            self.assertEqual(sorted(game.finished), [0, 1, 2])
            self.assertEqual(sum(1 for p in game.players if p.hand), 1)
            # никто без карт не ходил и не пасовал после выхода
            out = set()
            for ev in log:
                if ev[0] in ('play', 'pass'):
                    self.assertNotIn(ev[1], out, f'seed {seed}: ход игрока без карт')
                if ev[0] == 'out':
                    out.add(ev[1])
            # все сыгранные карты + оставшиеся = 54 разные карты
            played = [x for ev in log if ev[0] == 'play' for x in ev[2].cards]
            left = [x for p in game.players for x in p.hand]
            self.assertEqual(len({id(x) for x in played + left}), 54)


if __name__ == '__main__':
    unittest.main()
