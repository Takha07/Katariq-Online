'use strict';
/* Катарик онлайн — телефон. Сервер решает всё; здесь только показ и выбор карт. */

const $ = (id) => document.getElementById(id);
const STORE = 'katariq.session';
const NICK = 'katariq.nick';
const THEME = 'katariq.theme';
const VERSION = new URL(document.currentScript.src).searchParams.get('v');   // версия этой страницы
const COLORS = ['#e0753a', '#3a8fe0', '#b45ad6', '#2fae7a', '#d6485a', '#c9a227'];

let ws = null;
let state = null;
let session = load();          // {code, token}
let selected = new Set();
let hinted = new Set();
let reconnectDelay = 500;
let lastSeq = -1;
let lastTurn = null;
let pendingAction = null;      // что отправить, когда подключимся

function load() { try { return JSON.parse(localStorage.getItem(STORE)) || null; } catch (e) { return null; } }
function save(s) { session = s; if (s) localStorage.setItem(STORE, JSON.stringify(s)); else localStorage.removeItem(STORE); }

// ------------------------------------------------------------------ связь

function wsUrl() {
  return (location.protocol === 'https:' ? 'wss://' : 'ws://') + location.host + '/ws';
}

function connect() {
  if (ws && (ws.readyState === 0 || ws.readyState === 1)) return;
  const sock = ws = new WebSocket(wsUrl());
  lastHeard = Date.now();
  sock.onopen = () => {
    reconnectDelay = 500;
    lastHeard = Date.now();
    $('conn').classList.add('hidden');
    const todo = pendingAction;
    pendingAction = null;
    // ход, нажатый без связи, не отправляем: за это время на столе всё могло измениться
    if (todo && (todo.type === 'create' || todo.type === 'join')) send(todo);
    else if (session) send({ type: 'rejoin', code: session.code, token: session.token });
  };
  sock.onmessage = (e) => { lastHeard = Date.now(); onMessage(JSON.parse(e.data)); };
  sock.onclose = () => { if (ws === sock) lostLink(reconnectDelay); };
}

let lastHeard = 0;             // когда сервер последний раз ответил
let retryTimer = null;

function lostLink(delay) {
  const sock = ws;
  ws = null;
  if (sock) sock.close();
  if (session || pendingAction) $('conn').classList.remove('hidden');
  clearTimeout(retryTimer);
  retryTimer = setTimeout(() => { if (session || pendingAction) connect(); }, delay);
  reconnectDelay = Math.min(reconnectDelay * 1.7, 5000);
}

function send(obj) {
  if (ws && ws.readyState === 1) ws.send(JSON.stringify(obj));
  else { pendingAction = obj; if (session) $('conn').classList.remove('hidden'); connect(); }
}

// Проверка связи: спросили — и за 5 секунд тишина, значит соединение мёртвое
// (так бывает при смене Wi-Fi на мобильный интернет). Подключаемся заново.
function checkLink() {
  if (!ws) { if (session) connect(); return; }
  if (ws.readyState !== 1) return;
  const sock = ws, asked = Date.now();
  sock.send('{"type":"ping"}');
  setTimeout(() => { if (ws === sock && lastHeard < asked) lostLink(0); }, 5000);
}
setInterval(() => { if (ws) checkLink(); }, 15000);
document.addEventListener('visibilitychange', () => { if (document.visibilityState === 'visible') checkLink(); });
window.addEventListener('online', checkLink);

function onMessage(m) {
  switch (m.type) {
    case 'joined':
      save({ code: m.code, token: m.token });
      history.replaceState(null, '', '?room=' + encodeURIComponent(m.code));
      // сайт обновился, а страница старая — перезагружаем (один раз на версию, чтобы не зациклиться)
      if (m.version && m.version !== VERSION && sessionStorage.getItem('katariq.version') !== m.version) {
        sessionStorage.setItem('katariq.version', m.version);
        location.reload();
      }
      break;
    case 'state':
      onState(m);
      break;
    case 'error':
      toast(m.text);
      break;
    case 'hint':
      selected = new Set(m.cards);
      hinted = new Set(m.cards);
      if (!m.cards.length) toast('Побить нечем — жми «Пас»', true);
      renderHand();
      setTimeout(() => { hinted.clear(); }, 2100);
      break;
    case 'gone':
      save(null); state = null;
      history.replaceState(null, '', location.pathname);
      show('home');
      toast('Комната закрылась. Создай новую или войди по коду.', true);
      break;
    case 'kicked':
      save(null); state = null;
      show('home'); toast(m.text, true);
      break;
    case 'left':
      save(null); state = null;
      history.replaceState(null, '', location.pathname);
      show('home');
      break;
  }
}

// ------------------------------------------------------------------ экраны

function show(name) {
  for (const id of ['home', 'lobby', 'game']) $(id).classList.toggle('hidden', id !== name);
  closeSheets();
}

function onState(st) {
  const prev = state;
  state = st;
  turnEnds = st.limit == null ? null : Date.now() + st.limit * 1000;
  if (st.phase === 'lobby') { show('lobby'); renderLobby(); return; }
  if ($('game').classList.contains('hidden')) show('game');
  // карты, которых больше нет в руке, снимаем с выбора
  const ids = new Set(st.hand.map((c) => c.id));
  for (const id of [...selected]) if (!ids.has(id)) selected.delete(id);
  if (prev && prev.phase !== 'play' && st.phase === 'play') selected.clear();
  renderGame(st.seq !== lastSeq ? st.event : null);
  if (st.turn === st.you && lastTurn !== st.you && (st.phase === 'play' || st.phase === 'exchange')) {
    if (navigator.vibrate) navigator.vibrate(40);
  }
  const e = st.event;
  if (prev && st.seq !== lastSeq && e && e.kind === 'swap' && [e.who, e.to].includes(st.you)) {
    toast(st.log[st.log.length - 1].t, true);   // личная запись: какую карту отдали за 4♠
  }
  lastTurn = st.turn;
  lastSeq = st.seq;
}

// Последние 20 секунд на ход: предупреждаем, что скоро сходит бот.
let turnEnds = null;
setInterval(() => {
  if (!state || turnEnds == null || state.turn !== state.you) return;
  const left = Math.ceil((turnEnds - Date.now()) / 1000);
  if (left > 20 || left < 0) return;
  if (left === 20 && navigator.vibrate) navigator.vibrate([60, 60, 60]);
  $('meInfo').textContent = `Ходи! Осталось ${left} с`;
}, 1000);

function avatar(name, i) {
  const a = document.createElement('div');
  a.className = 'avatar';
  a.style.background = COLORS[i % COLORS.length];
  a.textContent = (name || '?').trim().charAt(0).toUpperCase();
  return a;
}

function el(tag, cls, text) {
  const e = document.createElement(tag);
  if (cls) e.className = cls;
  if (text != null) e.textContent = text;
  return e;
}

function renderLobby() {
  const st = state;
  $('lobbyCode').textContent = st.code;
  const ul = $('seats');
  ul.innerHTML = '';
  for (let i = 0; i < 3; i++) {
    const p = st.players[i];
    const li = el('li', p ? '' : 'empty');
    if (p) {
      li.append(avatar(p.name, i));
      const who = el('div', 'who', p.name);
      const sub = [];
      if (i === st.you) sub.push('это ты');
      if (p.host) sub.push('создал комнату');
      if (!p.online) sub.push('не в сети');
      if (sub.length) who.append(el('small', null, sub.join(' · ')));
      li.append(who);
    } else {
      const a = el('div', 'avatar', '🤖'); a.style.background = 'rgba(255,255,255,.12)';
      li.append(a);
      const who = el('div', 'who', 'Свободно');
      who.append(el('small', null, 'если никто не зайдёт — сядет бот'));
      li.append(who);
    }
    ul.append(li);
  }
  const me = st.players[st.you];
  const host = st.players.find((p) => p.host);
  const canStart = me.host || (host && !host.online);
  $('btnStart').classList.toggle('hidden', !canStart);
  const free = 3 - st.players.length;
  $('btnStart').textContent = free ? `Начать (ботов: ${free})` : 'Начать игру';
  $('lobbyHint').textContent = canStart
    ? (free ? 'Отправь друзьям код или ссылку. Свободные места займут боты.' : 'Все в сборе!')
    : `Ждём, когда ${host ? host.name : 'хозяин'} начнёт игру`;
}

// --- правила (только чтобы подсказать, сработает ли выбор; решает сервер)
const typeNames = { single: 'одиночная', pair: 'пара', triple: 'тройка', bomb: 'бомба',
  katarik: 'катарик', pair_sequence: 'цепочка пар' };
const label = (r) => ({ 11: 'J', 12: 'Q', 13: 'K', 14: 'A', 15: '2', 16: '3' }[r] || String(r));

function comboOf(cards) {
  const n = cards.length;
  if (!n) return null;
  if (n === 1) return { type: 'single', strength: cards[0].joker ? 1000 : cards[0].r, n, cards };
  // два джокера — самая старшая пара; с другими картами джокер не сочетается
  if (cards.some((c) => c.joker)) return n === 2 && cards.every((c) => c.joker) ? { type: 'pair', strength: 1000, n, cards } : null;
  const ranks = cards.map((c) => c.r).sort((a, b) => a - b);
  const distinct = [...new Set(ranks)];
  if (distinct.length === 1) {
    const t = { 2: 'pair', 3: 'triple', 4: 'bomb' }[n];
    return t ? { type: t, strength: ranks[0], n, cards } : null;
  }
  for (let i = 1; i < distinct.length; i++) if (distinct[i] !== distinct[i - 1] + 1) return null;
  const top = ranks[ranks.length - 1];
  if (n >= 4 && distinct.length === n) return { type: 'katarik', strength: top, n, cards };
  const cnt = {};
  ranks.forEach((r) => { cnt[r] = (cnt[r] || 0) + 1; });
  if (distinct.length >= 3 && distinct.every((r) => cnt[r] === 2)) return { type: 'pair_sequence', strength: top, n, cards };
  return null;
}

function canBeat(nw, cur) {
  if (!nw) return false;
  if (!cur) return true;
  if (nw.type === 'bomb') return cur.type !== 'bomb' || nw.strength > cur.strength;
  if (cur.type === 'bomb') return false;
  if (nw.type === 'triple') return cur.type === 'triple' ? nw.strength > cur.strength : true;
  if (nw.type !== cur.type) return false;
  if ((nw.type === 'katarik' || nw.type === 'pair_sequence') && nw.n !== cur.n) return false;
  return nw.strength > cur.strength;
}

function describe(c) {
  if (c.type === 'single') return c.cards[0].joker ? 'джокер' : 'одиночная ' + label(c.cards[0].r);
  if (c.type === 'pair' && c.cards[0].joker) return 'пара джокеров';
  const rs = c.cards.map((x) => x.r).sort((a, b) => a - b);
  if (['pair', 'triple', 'bomb'].includes(c.type)) return typeNames[c.type] + ' ' + label(rs[0]);
  return typeNames[c.type] + ' ' + label(rs[0]) + '–' + label(rs[rs.length - 1]);
}

// --- карты (рисунки — в pixel.js, подставляются через CSS)
const SUIT_CLASS = { '♠': 'spade', '♥': 'heart', '♦': 'diamond', '♣': 'club' };

// Редкость — только оформление: чем старше номинал, тем она выше (15 — двойка, 16 — тройка).
function rarity(c) {
  if (c.joker || c.r === 16) return 'epic';       // эпохальный: 3 и джокер
  if (c.r >= 14) return 'mythic';                 // мифический: A, 2
  if (c.r >= 11) return 'rare';                   // редкий: J, Q, K
  if (c.r >= 8) return 'uncommon';                // необычный: 8, 9, 10
  return 'common';                                // обычный: 4–7
}

function cardEl(c) {
  const d = el('div', 'card rar-' + rarity(c));
  d.dataset.id = c.id;
  const corner = el('div', 'corner');
  if (c.joker) {
    d.classList.add('joker', c.color === 'black' ? 'black' : 'red');
    corner.append(el('span', 'r', 'JOKER'));
    d.append(corner, el('div', 'art'));
  } else {
    if (c.red) d.classList.add('red');
    d.classList.add(SUIT_CLASS[c.suit]);
    corner.append(el('span', 'r', c.rank), el('span', 's'));
    const face = ['J', 'Q', 'K'].includes(c.rank);
    if (face) d.classList.add('face', 'face-' + c.rank);
    d.append(corner, el('div', face ? 'art' : 'pip'));
  }
  return d;
}

function sizes() {
  const W = $('hand').clientWidth || Math.min(window.innerWidth, 760) - 16;
  const H = window.innerHeight;
  const cw = Math.max(46, Math.min(96, W / 5.6, H / 10.5));
  return { W, cw: Math.round(cw), ch: Math.round(cw * 1.42) };
}

function renderHand() {
  const st = state;
  const box = $('hand');
  const { W, cw, ch } = sizes();
  box.style.setProperty('--cw', cw + 'px');
  box.style.setProperty('--ch', ch + 'px');
  box.innerHTML = '';
  const cards = st.hand;
  const n = cards.length;
  // в один ряд, если помещается красиво; иначе в два
  const oneRowStep = n > 1 ? (W - cw) / (n - 1) : 0;
  const rows = n > 1 && oneRowStep < cw * 0.42 ? 2 : 1;
  const perRow = Math.ceil(n / rows);
  const lift = ch * 0.26;
  const rowGap = ch * 0.58;
  box.style.height = (lift + ch + (rows - 1) * rowGap + 4) + 'px';
  cards.forEach((c, i) => {
    const row = rows === 2 && i >= perRow ? 1 : 0;
    const k = row ? i - perRow : i;
    const inRow = row ? n - perRow : perRow;
    const step = inRow > 1 ? Math.min(cw * 0.74, (W - cw) / (inRow - 1)) : 0;
    const total = cw + step * (inRow - 1);
    const x = (W - total) / 2 + k * step;
    const y = lift + row * rowGap;
    const d = cardEl(c);
    d.style.left = x + 'px';
    d.style.top = y + 'px';
    d.style.zIndex = 10 + i;
    if (selected.has(c.id)) d.classList.add('sel');
    if (row === 1) d.classList.add('low');
    if (hinted.has(c.id)) d.classList.add('hint');
    d.addEventListener('click', () => toggle(c.id));
    box.append(d);
  });
  const offering = st.phase === 'exchange' && st.exchange.stage === 'answer' && st.turn === st.you;
  box.classList.toggle('dim', !(st.phase === 'play' && st.turn === st.you) && !offering);
  renderSelection();
}

function toggle(id) {
  if (selected.has(id)) selected.delete(id); else selected.add(id);
  const d = $('hand').querySelector(`[data-id="${id}"]`);
  if (d) d.classList.toggle('sel', selected.has(id));
  renderSelection();
}

function tableCombo() {
  const t = state.table;
  return t ? comboOf(t.cards) : null;
}

function renderSelection() {
  const st = state;
  const info = $('selInfo');
  if (st.phase === 'exchange') { renderExchangeButtons(); return; }
  $('btnPass').textContent = 'Пас';
  const myTurn = st.phase === 'play' && st.turn === st.you;
  const cards = st.hand.filter((c) => selected.has(c.id));
  info.className = 'sel-info';
  if (!cards.length) {
    info.textContent = myTurn ? (st.mustPass ? 'Побить нечем' : 'Выбери карты') : '';
  } else {
    const combo = comboOf(cards);
    if (!combo) { info.textContent = 'Такой комбинации нет'; info.classList.add('bad'); }
    else if (!canBeat(combo, tableCombo())) { info.textContent = describe(combo) + ' — не бьёт'; info.classList.add('bad'); }
    else { info.textContent = describe(combo) + ' ✓'; info.classList.add('ok'); }
  }
  $('btnPlay').disabled = !myTurn || !cards.length;
  $('btnPlay').textContent = cards.length ? `Сходить (${cards.length})` : 'Сходить';
  $('btnPass').disabled = !myTurn || !st.canPass;
  $('btnHint').disabled = !myTurn || st.mustPass;
}

// ---------- обмен четвёркой пик (начало каждого турнира)

function renderExchangeButtons() {
  const st = state;
  const ex = st.exchange;
  const info = $('selInfo');
  const offering = ex.stage === 'answer' && st.turn === st.you;
  const cards = st.hand.filter((c) => selected.has(c.id));
  info.className = 'sel-info';
  if (offering) {
    if (cards.length === 1) { info.textContent = 'Отдашь ' + cardName(cards[0]) + ' ✓'; info.classList.add('ok'); }
    else if (cards.length > 1) { info.textContent = 'Выбери одну карту'; info.classList.add('bad'); }
    else info.textContent = 'Выбери карту для обмена';
  } else info.textContent = '';
  $('btnPlay').disabled = !offering || cards.length !== 1;
  $('btnPlay').textContent = 'Обменять';
  $('btnPass').disabled = !offering;
  $('btnPass').textContent = 'Отказаться';
  $('btnHint').disabled = true;
}

function cardName(c) {
  if (c.joker) return 'джокер';
  return c.rank + c.suit;
}

function renderExchangeMsg(msg) {
  const st = state;
  const ex = st.exchange;
  const holder = st.players[ex.holder].name;
  const who = st.players[st.turn].name;
  msg.append(document.createTextNode('Обмен 4♠'));
  if (ex.stage === 'answer') {
    if (st.turn === st.you) {
      msg.append(el('small', null, `${holder} предлагает тебе 4♠. Выбери карту взамен и пойдёшь первым. Или откажись. Увидит её только ${holder}, после обмена.`));
    } else if (ex.holder === st.you) {
      msg.append(el('small', null, `Ты предлагаешь 4♠ игроку ${who}. Ждём ответ…`));
    } else {
      msg.append(el('small', null, `${holder} предлагает 4♠ игроку ${who}`));
    }
    return;
  }
  if (ex.holder !== st.you) {
    msg.append(el('small', null, `${holder} решает, предложить ли 4♠ на обмен…`));
    return;
  }
  msg.append(el('small', null, 'Кому предложишь? Какую карту дадут, узнаешь после обмена. У кого 4♠, тот ходит первым.'));
  const box = el('div', 'offers');
  for (const i of ex.candidates) {
    const b = el('button', 'btn primary', st.players[i].name);
    b.addEventListener('click', () => send({ type: 'choose', to: i }));
    box.append(b);
  }
  const keep = el('button', 'btn secondary', 'Оставить 4♠ себе');
  keep.addEventListener('click', () => send({ type: 'choose', to: null }));
  box.append(keep);
  msg.append(box);
}

function renderOpp(box, i) {
  const st = state;
  const p = st.players[i];
  box.innerHTML = '';
  box.className = 'opp' + ((st.phase === 'play' || st.phase === 'exchange') && st.turn === i ? ' turn' : '');
  const top = el('div', 'top');
  top.append(avatar(p.name, i));
  const txt = el('div');
  txt.style.minWidth = '0';
  const nm = el('div', 'name', p.name);
  const sub = el('div', 'sub');
  if (p.out) sub.append(el('span', 'badge off', 'выбыл'));
  else if (p.place) sub.append(el('span', 'badge gold', st.round === 1 ? 'в финале' : p.place === 1 ? 'победа' : '2 место'));
  else if (st.phase === 'play' && st.turn === i) { const s = el('span', 'dots', 'ходит'); sub.append(s); }
  else if (st.phase === 'exchange' && st.turn === i) { const s = el('span', 'dots', 'решает'); sub.append(s); }
  else if (st.phase === 'exchange' && st.exchange.holder === i) sub.append(el('span', 'badge gold', '4♠'));
  else if (p.passed) sub.append(el('span', 'badge pass', 'пас'));
  else sub.append(document.createTextNode(p.bot ? 'бот' : ''));
  if (!p.bot && !p.online) sub.append(el('span', 'badge off', p.left ? 'вышел' : 'не в сети'));
  txt.append(nm, sub);
  top.append(txt);
  box.append(top);
  const backs = el('div', 'backs');
  const n = p.cards || 0;
  const shown = Math.min(n, 12);
  const w = box.clientWidth || 150;
  const step = shown > 1 ? Math.max(2, Math.min(10, (w - 24 - 24 - 56) / (shown - 1))) : 0;
  for (let k = 0; k < shown; k++) {
    const b = el('div', 'b');
    b.style.left = (k * step) + 'px';
    backs.append(b);
  }
  box.append(backs);
  if (!p.out) box.append(el('div', 'count', String(n)));
}

function renderPile(ev) {
  const st = state;
  const pile = $('pile');
  const { cw } = sizes();
  const pcw = Math.round(Math.min(cw * 0.92, 74));
  const pch = Math.round(pcw * 1.42);
  pile.style.setProperty('--cw', pcw + 'px');
  pile.style.setProperty('--ch', pch + 'px');
  pile.innerHTML = '';
  pile.className = 'pile';
  const t = st.table;
  const msg = $('tableMsg');
  msg.innerHTML = '';
  if (t) {
    const W = pile.clientWidth || 300;
    const n = t.cards.length;
    const step = n > 1 ? Math.min(pcw * 0.62, (W - 20 - pcw) / (n - 1)) : 0;
    const total = pcw + step * (n - 1);
    t.cards.forEach((c, k) => {
      const d = cardEl(c);
      d.style.left = ((W - total) / 2 + k * step) + 'px';
      d.style.top = '0px';
      d.style.animationDelay = (k * 35) + 'ms';
      pile.append(d);
    });
    $('pileLabel').textContent = `${st.players[t.owner].name}: ${t.text}`;
    if (ev && ev.kind === 'play') {
      const rel = (ev.who - st.you + 3) % 3;
      pile.classList.add(rel === 0 ? 'fly-me' : rel === 1 ? 'fly-left' : 'fly-right');
      if (ev.type === 'bomb') boom();
    }
  } else {
    $('pileLabel').textContent = '';
    pile.style.height = '0px';
    if (st.phase === 'exchange') renderExchangeMsg(msg);
    else if (st.phase === 'play') {
      if (st.turn === st.you) {
        msg.append(document.createTextNode('Новый круг'));
        msg.append(el('small', null, 'ходи чем хочешь'));
      } else {
        msg.append(document.createTextNode('Новый круг'));
        msg.append(el('small', null, 'начинает ' + st.players[st.turn].name));
      }
    }
  }
  if (t) pile.style.height = '';
}

// Бита: мелкие карты по кругу вдоль края стола, по порядку ходов, начиная слева сверху.
let inDiscard = null;   // что лежало в бите в прошлый раз
function renderDiscard() {
  const st = state;
  const box = $('discard');
  box.innerHTML = '';
  const cards = st.discard || [];
  const before = inDiscard;
  inDiscard = new Set(cards.map((c) => c.id));
  const felt = box.parentElement;
  const W = felt.clientWidth, H = felt.clientHeight;
  if (!cards.length || W < 60 || H < 60) return;
  const mw = 19, mh = 26, m = 5;
  const a = W / 2 - mw / 2 - m, b = H / 2 - mh / 2 - m;
  const n = cards.length;
  // путь вдоль края стола (суперэллипс), карты на равном расстоянии, начиная слева сверху
  const pow = 2 / 4, pts = [], len = [0];
  for (let k = 0; k <= 360; k++) {
    const t = -Math.PI * 0.8 + (2 * Math.PI * k) / 360;
    const co = Math.cos(t), si = Math.sin(t);
    pts.push([W / 2 + a * Math.sign(co) * Math.pow(Math.abs(co), pow),
              H / 2 + b * Math.sign(si) * Math.pow(Math.abs(si), pow)]);
    if (k) len.push(len[k - 1] + Math.hypot(pts[k][0] - pts[k - 1][0], pts[k][1] - pts[k - 1][1]));
  }
  const step = len[360] / Math.max(n, 40);
  let j = 0;
  cards.forEach((c, k) => {
    const want = k * step;
    while (j < 359 && len[j + 1] < want) j++;
    const seg = len[j + 1] - len[j], f = seg > 0 ? Math.min(1, (want - len[j]) / seg) : 0;
    const x = pts[j][0] + (pts[j + 1][0] - pts[j][0]) * f - mw / 2;
    const y = pts[j][1] + (pts[j + 1][1] - pts[j][1]) * f - mh / 2;
    const d = el('div', 'mini rar-' + rarity(c));
    if (c.joker) { d.classList.add('joker'); d.append(el('span', 'r', '★')); }
    else {
      if (c.red) d.classList.add('red');
      d.classList.add(SUIT_CLASS[c.suit]);
      d.append(el('span', 'r', c.rank), el('span', 's'));
    }
    d.style.left = Math.round(x) + 'px';
    d.style.top = Math.round(y) + 'px';
    box.append(d);
    // только что ушедшие со стола карты перелетают на своё место
    if (before && !before.has(c.id)) {
      play(d, [{ transform: `translate(${W / 2 - x - mw / 2}px, ${H / 2 - y - mh / 2}px) scale(2.4)`, opacity: 0.2 }, { transform: 'none', opacity: 0.9 }],
        { duration: 420, easing: 'ease-out' });
    }
  });
}

// ------------------------------------------------------------------ анимации
// Если в телефоне включено «уменьшить движение», ничего не двигаем.
const calm = window.matchMedia('(prefers-reduced-motion: reduce)');

function play(node, frames, opts) {
  return calm.matches ? null : node.animate(frames, { fill: 'backwards', ...opts });
}

// где на экране сидит игрок i
function seatBox(i) {
  const rel = (i - state.you + 3) % 3;
  return $(rel === 0 ? 'hand' : rel === 1 ? 'oppL' : 'oppR').getBoundingClientRect();
}

function animate(ev) {
  if (ev.kind === 'deal') dealCards();
  else if (ev.kind === 'pass') say(ev.who, 'Пас');
  else if (ev.kind === 'reset' && ev.passed != null) say(ev.passed, 'Пас');
  else if (ev.kind === 'ask') say(ev.who, 'Меняю 4♠!');
  else if (ev.kind === 'refuse') say(ev.who, 'Не хочу');
  else if (ev.kind === 'keep') say(ev.who, 'Оставлю себе');
  else if (ev.kind === 'swap') { flyBack(ev.who, ev.to); flyBack(ev.to, ev.who); }
}

// раздача: карты по одной слетают из центра стола в руку
function dealCards() {
  const t = document.querySelector('.felt').getBoundingClientRect();
  [...$('hand').children].forEach((d, k) => {
    const r = d.getBoundingClientRect();
    play(d, [{ transform: `translate(${t.left + t.width / 2 - r.left - r.width / 2}px, ${t.top + t.height / 2 - r.top - r.height / 2}px) scale(.5)`, opacity: 0 },
      { opacity: 1, offset: 0.3 }, { transform: 'none', opacity: 1 }],
    { duration: 300, delay: k * 28, easing: 'cubic-bezier(.2,.8,.3,1)' });
  });
}

// обмен: карта рубашкой вверх летит от игрока к игроку — какая она, не видно никому
function flyBack(from, to) {
  if (calm.matches) return;
  const a = seatBox(from), b = seatBox(to);
  const d = el('div', 'fly-back');
  const at = (r) => `translate(${r.left + r.width / 2 - 24}px, ${r.top + r.height / 2 - 34}px)`;
  document.body.append(d);
  play(d, [{ transform: at(a) + ' scale(.6)', opacity: 0 }, { transform: at(a) + ' scale(1.1)', opacity: 1, offset: 0.2 },
    { transform: at(b) + ' scale(1.1)', opacity: 1, offset: 0.8 }, { transform: at(b) + ' scale(.6)', opacity: 0 }],
  { duration: 1000, easing: 'ease-in-out' }).onfinish = () => d.remove();
}

// облачко со словом над игроком
function say(who, text) {
  const r = seatBox(who);
  const b = el('div', 'bubble', text);
  b.style.left = (r.left + r.width / 2) + 'px';
  b.style.top = (who === state.you ? r.top - 14 : r.top + r.height / 2) + 'px';
  document.body.append(b);
  setTimeout(() => b.remove(), 1100);
}

// победа в турнире: сыплются квадратики
function confetti(box) {
  if (calm.matches) return;
  for (let k = 0; k < 44; k++) {
    const p = el('i', 'confetti');
    p.style.left = Math.random() * 100 + '%';
    p.style.background = ['#f1c75b', '#5bdc62', '#55aaff', '#cf8bff', '#ff9d2e', '#fff'][k % 6];
    p.style.animationDelay = (Math.random() * 1.2).toFixed(2) + 's';
    box.append(p);
  }
}

function boom() {
  const felt = document.querySelector('.felt');
  felt.classList.remove('boom'); void felt.offsetWidth; felt.classList.add('boom');
  const b = el('div', 'boom-text', 'БОМБА!');
  felt.append(b);
  setTimeout(() => b.remove(), 1000);
  if (navigator.vibrate) navigator.vibrate([60, 40, 90]);
}

function renderGame(ev) {
  const st = state;
  $('gameCode').textContent = st.code;
  $('gameRound').textContent = st.round === 2 ? ' · финал' : ' · раунд 1';
  renderOpp($('oppL'), (st.you + 1) % 3);
  renderOpp($('oppR'), (st.you + 2) % 3);
  renderPile(ev);
  renderDiscard();
  const me = st.players[st.you];
  const info = $('meInfo');
  info.className = 'me-info';
  if (st.phase === 'over') info.textContent = 'Раунд окончен';
  else if (me.out) info.textContent = `Ты выбыл. Ходит ${st.players[st.turn].name}`;
  else if (me.place) info.textContent = 'Ты в финале 🎉';
  else if (st.phase === 'exchange') {
    info.textContent = st.turn === st.you ? 'Твоё решение' : 'Обмен четвёркой пик';
    if (st.turn === st.you) info.classList.add('turn');
  }
  else if (st.turn === st.you) {
    info.textContent = st.mustPass ? 'Твой ход — бить нечем' : st.canPass ? 'Твой ход — бей или пасуй' : 'Твой ход';
    info.classList.add('turn');
  }
  else { info.textContent = `Ходит ${st.players[st.turn].name}`; }
  const lg = st.log;
  const last = lg.length ? lg[lg.length - 1] : null;
  $('ticker').textContent = last && last.k !== 'play' ? last.t : '';
  renderLog();
  renderHand();
  renderOverlay(ev);
  if (ev) animate(ev);
}

function renderLog() {
  const ol = $('logList');
  ol.innerHTML = '';
  for (const it of state.log) ol.append(el('li', it.k, it.t));
}

function renderOverlay(ev) {
  const st = state;
  const ov = $('overlay');
  if (st.phase !== 'over') { ov.classList.add('hidden'); ov.innerHTML = ''; ov.dataset.key = ''; return; }
  const key = JSON.stringify([st.gamesPlayed, st.round, st.players.map((p) => [p.name, p.bot, p.host, p.online, p.wins])]);
  if (!ov.classList.contains('hidden') && ov.dataset.key === key) return;
  ov.dataset.key = key;
  ov.classList.remove('hidden');
  ov.innerHTML = '';
  const box = el('div', 'result');
  const final = st.round === 2;
  const order = final ? st.standings : st.finished;
  const myPlace = order.indexOf(st.you) + 1;
  const title = final
    ? (myPlace === 1 ? 'Победа! 🏆' : `Победитель — ${st.players[order[0]].name}`)
    : (myPlace === 3 ? 'Ты выбываешь 😅' : 'Ты в финале! 👍');
  box.append(el('h2', null, title));
  box.append(el('div', 'muted', final ? `Турниров сыграно: ${st.gamesPlayed}`
    : `Раунд 1 окончен. Финал начнёт ${st.players[order[0]].name}`));
  const ul = el('ul', 'places');
  const medals = final ? ['🥇', '🥈', '🥉'] : ['✅', '✅', '🃏'];
  order.forEach((idx, k) => {
    const p = st.players[idx];
    const li = el('li', k === 2 ? 'loser' : '');
    li.append(el('span', 'medal', medals[k]));
    li.append(el('span', 'nm', p.name + (idx === st.you ? ' (ты)' : '')));
    li.append(el('span', 'ls', final ? `побед: ${p.wins}` : k === 2 ? 'выбывает' : 'в финале'));
    ul.append(li);
  });
  box.append(ul);
  const me = st.players[st.you];
  const host = st.players.find((p) => p.host);
  const canStart = me.host || (host && !host.online);
  if (canStart) {
    // в финале остались одни боты — его можно пропустить
    const onlyBots = !final && order.slice(0, 2).every((i) => st.players[i].bot || st.players[i].left);
    const b = el('button', 'btn primary big', final ? 'Новый турнир' : onlyBots ? 'Смотреть финал' : 'Начать финал');
    b.addEventListener('click', () => send({ type: 'start' }));
    box.append(b);
    if (onlyBots) {
      const n = el('button', 'btn secondary', 'Новый турнир');
      n.addEventListener('click', () => send({ type: 'start', new: true }));
      box.append(n);
    }
  } else {
    box.append(el('p', 'muted', `Ждём, когда ${host ? host.name : 'хозяин'} начнёт ${final ? 'новый турнир' : 'финал'}`));
  }
  const share = el('button', 'btn secondary', 'Позвать друзей');
  share.addEventListener('click', shareRoom);
  const leave = el('button', 'btn ghost', 'Выйти');
  leave.addEventListener('click', leaveRoom);
  box.append(share, leave);
  ov.append(box);
  if (final && ev && ev.kind === 'over') confetti(ov);
}

// ------------------------------------------------------------------ всплывающее

let toastTimer = null;
function toast(text, info) {
  const t = $('toast');
  t.textContent = text;
  t.classList.toggle('info', !!info);
  t.classList.add('show');
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => t.classList.remove('show'), 2600);
}

function openSheet(id) {
  closeSheets();
  $('sheetBg').classList.remove('hidden');
  $(id).classList.remove('hidden');
}
function closeSheets() {
  $('sheetBg').classList.add('hidden');
  for (const id of ['menu', 'log', 'rules']) $(id).classList.add('hidden');
}

function roomLink() {
  return location.origin + location.pathname + '?room=' + encodeURIComponent(state ? state.code : '');
}

async function shareRoom() {
  const link = roomLink();
  const text = `Го в Катарик! Код комнаты: ${state.code}`;
  if (navigator.share) {
    try { await navigator.share({ title: 'Катарик', text, url: link }); return; } catch (e) { if (e.name === 'AbortError') return; }
  }
  copy(`${text}\n${link}`, 'Ссылка скопирована — отправь друзьям');
}

function copy(text, done) {
  const ok = () => toast(done, true);
  if (navigator.clipboard && window.isSecureContext) {
    navigator.clipboard.writeText(text).then(ok, () => fallbackCopy(text, ok));
  } else fallbackCopy(text, ok);
}
function fallbackCopy(text, ok) {
  const ta = document.createElement('textarea');
  ta.value = text; ta.style.position = 'fixed'; ta.style.opacity = '0';
  document.body.append(ta); ta.select();
  try { document.execCommand('copy'); ok(); } catch (e) { toast('Код комнаты: ' + state.code, true); }
  ta.remove();
}

function leaveRoom() {
  const playing = state && ['play', 'exchange'].includes(state.phase) && !state.players[state.you].out;
  if (playing && !confirm('Выйти из партии? Дальше за тебя сыграет бот.')) return;
  send({ type: 'leave' });
  save(null); state = null;
  history.replaceState(null, '', location.pathname);
  show('home');
}

// ------------------------------------------------------------------ кнопки

function nick() {
  const v = $('nick').value.trim();
  if (!v) { toast('Сначала напиши ник'); $('nick').focus(); return null; }
  localStorage.setItem(NICK, v);
  return v;
}

$('btnCreate').addEventListener('click', () => {
  const n = nick(); if (!n) return;
  send({ type: 'create', nick: n });
});
$('btnBots').addEventListener('click', () => {
  const n = nick(); if (!n) return;
  send({ type: 'create', nick: n, bots: true });
});
function join() {
  const n = nick(); if (!n) return;
  const code = $('code').value.trim();
  if (code.length < 4) { toast('Код — 4 буквы'); $('code').focus(); return; }
  send({ type: 'join', nick: n, code, token: session && session.token });
}
$('btnJoin').addEventListener('click', join);
$('code').addEventListener('keydown', (e) => { if (e.key === 'Enter') join(); });
$('code').addEventListener('input', (e) => { e.target.value = e.target.value.toUpperCase(); });

$('btnStart').addEventListener('click', () => send({ type: 'start' }));
$('btnShare').addEventListener('click', shareRoom);
$('btnShare2').addEventListener('click', () => { closeSheets(); shareRoom(); });
$('lobbyCode').addEventListener('click', () => copy(state.code, 'Код скопирован'));
$('btnLeaveLobby').addEventListener('click', leaveRoom);
$('btnLeave').addEventListener('click', () => { closeSheets(); leaveRoom(); });
$('btnMenu').addEventListener('click', () => openSheet('menu'));
$('btnLog').addEventListener('click', () => { openSheet('log'); const l = $('log'); l.scrollTop = l.scrollHeight; });
$('sheetBg').addEventListener('click', closeSheets);
document.querySelectorAll('[data-open]').forEach((b) => b.addEventListener('click', () => openSheet(b.dataset.open)));
document.querySelectorAll('[data-close]').forEach((b) => b.addEventListener('click', closeSheets));

$('btnPlay').addEventListener('click', () => {
  const ids = state.hand.filter((c) => selected.has(c.id)).map((c) => c.id);
  if (!ids.length) return;
  if (state.phase === 'exchange') { if (ids.length === 1) send({ type: 'offer', card: ids[0] }); return; }
  send({ type: 'play', cards: ids });
});
$('btnPass').addEventListener('click', () => {
  selected.clear();
  send(state && state.phase === 'exchange' ? { type: 'offer', card: null } : { type: 'pass' });
});
$('btnHint').addEventListener('click', () => send({ type: 'hint' }));

// ---------- тема оформления: у каждого своя, хранится в телефоне
const THEMES = { pixel: '#12382c', classic: '#0b3b2b' };   // цвет шапки браузера

function markTheme(name) {
  document.querySelector('meta[name="theme-color"]').content = THEMES[name];
  document.querySelectorAll('[data-theme-pick]').forEach((b) => b.setAttribute('aria-pressed', b.dataset.themePick === name));
}
function setTheme(name) {
  localStorage.setItem(THEME, name);
  const css = $('themeCss');
  css.onload = () => { if (state && state.phase !== 'lobby') renderGame(null); };   // размеры в темах разные
  css.href = css.href.replace(/\w+\.css/, name + '.css');
  markTheme(name);
}
document.querySelectorAll('[data-theme-pick]').forEach((b) => b.addEventListener('click', () => setTheme(b.dataset.themePick)));
markTheme(localStorage.getItem(THEME) === 'classic' ? 'classic' : 'pixel');

let resizeTimer = null;
window.addEventListener('resize', () => {
  clearTimeout(resizeTimer);
  resizeTimer = setTimeout(() => { if (state && state.phase !== 'lobby') renderGame(null); }, 120);
});

// ------------------------------------------------------------------ старт

(function init() {
  $('nick').value = localStorage.getItem(NICK) || '';
  const q = new URLSearchParams(location.search).get('room');
  if (q) $('code').value = q.toUpperCase();
  if (session && (!q || q.toUpperCase() === String(session.code).toUpperCase())) {
    connect();               // вернёмся в свою комнату
  } else {
    if (session && q) save(null);
    show('home');
    if (q) { (localStorage.getItem(NICK) ? $('btnJoin') : $('nick')).focus(); }
  }
})();
