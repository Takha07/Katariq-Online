# -*- coding: utf-8 -*-
"""Правила записаны дважды: в katariq_rules.py (решает) и в app.js (подсказывает на телефоне).
Здесь проверяется, что обе записи отвечают одинаково. Нужен Node.js; без него проверка пропускается."""
import json
import os
import random
import shutil
import subprocess
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import katariq_rules as R  # noqa: E402

JS = '''
const fs = require('fs');
const src = fs.readFileSync(process.argv[1], 'utf8');
const from = src.indexOf('const typeNames'), to = src.indexOf('// --- карты (рисунки');
if (from < 0 || to < 0) throw new Error('правила в app.js не найдены');
const f = new Function(src.slice(from, to) + '; return { comboOf, canBeat, describe };')();
const sets = JSON.parse(fs.readFileSync(0, 'utf8')).map(f.comboOf);
console.log(JSON.stringify({ kinds: sets.map((c) => c && [c.type, f.describe(c)]),
  beats: sets.map((a) => sets.map((b) => (f.canBeat(a, b) ? 1 : 0)).join('')) }));
'''


@unittest.skipUnless(shutil.which('node'), 'нет Node.js')
class SameRules(unittest.TestCase):
    def test_phone_and_server_agree(self):
        rng = random.Random(4)
        deck = R.make_deck()
        jokers = [c for c in deck if c.is_joker]
        sets = [jokers, jokers + deck[:1], [jokers[0], deck[0]]]
        for _ in range(12):  # всё, что можно собрать из руки, и случайные наборы
            sets += [c.cards for c in R.all_combos(rng.sample(deck, 18))]
            sets += [rng.sample(deck, rng.randint(1, 6)) for _ in range(10)]
        data = [[{'joker': True} if c.is_joker else {'r': c.rank} for c in s] for s in sets]
        out = json.loads(subprocess.run(['node', '-e', JS, os.path.join(ROOT, 'static', 'app.js')],
                                        input=json.dumps(data).encode(), capture_output=True, check=True).stdout)
        combos = [R.make_combo(s) for s in sets]
        self.assertGreater(len({c.type for c in combos if c}), 4)
        for s, c, kind in zip(sets, combos, out['kinds']):
            self.assertEqual([c.type, c.describe()] if c else None, kind, s)
        for a, row in zip(combos, out['beats']):
            for b, js in zip(combos, row):
                # пустой стол телефон обозначает так же, как «нет комбинации»
                self.assertEqual(R.can_beat(a, b), js == '1', (a, b))


if __name__ == '__main__':
    unittest.main()
