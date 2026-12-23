'use strict';
// Пиксельные рисунки: масти, валет, дама, король, джокер.
// Каждая буква — один «пиксель», цвета в PALETTE. Рисунки превращаются в картинки
// и попадают в CSS-переменные --px-…, поэтому отдельных файлов-картинок нет.

(function () {
  const PALETTE = {
    k: '#2a1a14', n: '#1d1512', g: '#d9a02c', y: '#f7d774', r: '#c9242e', b: '#2f6db3',
    s: '#f3c096', S: '#cf8d5f', l: '#a81c2c', h: '#5b3320', a: '#8a5a2b', w: '#ffffff',
  };
  const BLACK_SUIT = { r: '#2b4a8c', b: '#b3262f' };       // у пик и треф наряд другого цвета
  const BLACK_JOKER = { r: '#30343f', b: '#7b8494', g: '#b9bfca', l: '#1d1512' };

  const SUITS = {
    heart: ['.##...##.', '####.####', '#########', '#########', '.#######.', '..#####..', '...###...', '....#....', '.........'],
    spade: ['....#....', '...###...', '..#####..', '.#######.', '#########', '#########', '###.#.###', '....#....', '...###...'],
    diamond: ['....#....', '...###...', '..#####..', '.#######.', '#########', '.#######.', '..#####..', '...###...', '....#....'],
    club: ['...###...', '..#####..', '..#####..', '.#.###.#.', '#########', '#########', '.##.#.##.', '....#....', '...###...'],
  };

  // Верхняя половина фигуры; нижняя — она же, повёрнутая на 180°.
  const FACES = {
    J: ['..............w.....', '....rrrrrrrrrww.....', '...rrrrrrrrrrrrw....', '...gggggggggggggg...',
      '....yyssssssssyy....', '....yysnssssnsyy....', '....yysssSSsssyy....', '....yysssllsssyy....',
      '....yyyssssssyyy....', '.....ywwwwwwwwy.....', '..bbbrrwwwwwwrrbbb..', '.bbgbrrgrrrrgrrbgbb.',
      'bbgbbrgyrrrrygrbbgbb', 'bbbbrrrgrbbrgrrrbbbb'],
    Q: ['.....g..g..g..g.....', '.....ggggrrgggg.....', '....rgyygyygyygr....', '...rrhhhhhhhhhhrr...',
      '...rhhsssssssshhr...', '...rhhsnssssnshhr...', '...rhhsssSSssshhr...', '...rhhsssllssshhr...',
      '..rrhhhsssssshhhrr..', '.rrrrhhgggggghhrrrr.', '.bbrrrgyrggrygrrrbb.', 'bbybrrkgyrrygkrrbybb',
      'bybbrkggkrrkggkrbbyb', 'bbrrkgygkbbkgygkrrbb'],
    K: ['.....g...gg...g.....', '.....gg.gyyg.gg.....', '.....ggggyygggg.....', '.....gbgrggrgbg.....',
      '....aasssssssaaa....', '....aasnssssnsaa....', '....aasssSSsssaa....', '....aasaaaaaasaa....',
      '....aaaaallaaaaa....', '..bbbaaaaaaaaaabbb..', '.bbgbbaaaaaaaabbgbb.', 'bbgygbraaaaaarbgygbb',
      'bbbgbbrrgyygrrbbgbbb', 'yybbbrrgrrrrgrrbbbyy'],
  };
  FACES.K[4] = '....aassssssssaa....';

  const JOKER = ['.g.....g.....g.', 'rrr...rrb...bbb', 'rrrr.rrrbb.bbbb', '.rrrrrrrbbbbbb.', '..rrrrrrbbbbb..',
    '..ggggggggggg..', '..sssssssssss..', '..ssnsssssnss..', '..ssnsssssnss..', '..sslssssslss..',
    '...sslllllss...', '....sssssss....', '..r.bgrgbgr.b..', '.rrrbbrrrbbrrr.'];

  // Рисуем крупно (8 точек на пиксель): при уменьшении квадратики остаются ровными.
  function image(rows, colors) {
    const k = 8;
    const cv = document.createElement('canvas');
    cv.width = rows[0].length * k;
    cv.height = rows.length * k;
    const ctx = cv.getContext('2d');
    rows.forEach((row, y) => [...row].forEach((ch, x) => {
      if (ch === '.') return;
      ctx.fillStyle = colors[ch];
      ctx.fillRect(x * k, y * k, k, k);
    }));
    return `url(${cv.toDataURL()})`;
  }

  const root = document.documentElement.style;
  const RED = '#c9242e', BLACK = '#23262f';
  for (const [name, rows] of Object.entries(SUITS)) {
    root.setProperty('--px-' + name, image(rows, { '#': name === 'heart' || name === 'diamond' ? RED : BLACK }));
  }
  for (const [name, half] of Object.entries(FACES)) {
    const rows = half.concat([...half].reverse().map((r) => [...r].reverse().join('')));
    root.setProperty(`--px-${name}-red`, image(rows, PALETTE));
    root.setProperty(`--px-${name}-black`, image(rows, { ...PALETTE, ...BLACK_SUIT }));
  }
  root.setProperty('--px-joker-red', image(JOKER, PALETTE));
  root.setProperty('--px-joker-black', image(JOKER, { ...PALETTE, ...BLACK_JOKER }));
})();
