import { Chessground } from './vendor/chessground.min.js';
import { Chess } from './vendor/chess.js';

// ---------------------------------------------------------------- storage
const KEY = 'tt.v1';
const START_RATING = 1800;
// attempt = [timestamp ms, position id, result 0/1, classification correct 0/1, time ms, rating after]
function load() {
  try {
    const s = JSON.parse(localStorage.getItem(KEY));
    if (s && s.v === 1 && Array.isArray(s.attempts)) return s;
  } catch { /* corrupted or missing: start fresh */ }
  return { v: 1, rating: START_RATING, attempts: [], cur: null };
}
let state = load();
const save = () => localStorage.setItem(KEY, JSON.stringify(state));

// ---------------------------------------------------------------- helpers
const $ = (sel, root = document) => root.querySelector(sel);
const view = $('#view');
const pad = n => String(n).padStart(2, '0');
const dayKey = d => `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;
const fromKey = k => { const [y, m, d] = k.split('-').map(Number); return new Date(y, m - 1, d); };
const addDays = (d, n) => new Date(d.getFullYear(), d.getMonth(), d.getDate() + n);
const pct = (a, b) => (b ? Math.round((100 * a) / b) + '%' : '–');
const fmtDay = k => fromKey(k).toLocaleDateString('pl-PL', { day: 'numeric', month: 'short' });
const signed = n => (n > 0 ? '+' : n < 0 ? '−' : '±') + Math.abs(n);

function byDay() {
  const days = new Map();
  for (const [t, id, ok, cls, ms, r] of state.attempts) {
    const k = dayKey(new Date(t));
    let d = days.get(k);
    if (!d) days.set(k, (d = { n: 0, ok: 0, cls: 0, ms: 0, rating: r }));
    d.n++; d.ok += ok; d.cls += cls; d.ms += ms; d.rating = r;
  }
  return days;
}

let positions = null;
let renderToken = 0;          // invalidates timers of a view that was left

// ---------------------------------------------------------------- training
const tr = { pos: null, game: null, cg: null, phase: null, step: 0, t0: 0, practice: false };

function pickNext() {
  const lastSeen = new Map();
  for (const a of state.attempts) lastSeen.set(a[1], a[0]);
  const type = Math.random() < 0.5 ? 'p' : 'e';
  const pool = positions.filter(p => p.t === type);
  const unseen = pool.filter(p => !lastSeen.has(p.id));
  if (unseen.length) return unseen[Math.floor(Math.random() * unseen.length)];
  // everything seen: the least recently seen of a random handful
  let best = null;
  for (let i = 0; i < 20; i++) {
    const p = pool[Math.floor(Math.random() * pool.length)];
    if (!best || lastSeen.get(p.id) < lastSeen.get(best.id)) best = p;
  }
  return best;
}

function legalDests(game) {
  const dests = new Map();
  for (const m of game.moves({ verbose: true })) {
    if (!dests.has(m.from)) dests.set(m.from, []);
    dests.get(m.from).push(m.to);
  }
  return dests;
}
const colorOf = game => (game.turn() === 'w' ? 'white' : 'black');

function syncBoard(lastMove, movable) {
  const { game, cg } = tr;
  const color = colorOf(game);
  cg.set({
    fen: game.fen(),
    turnColor: color,
    lastMove,
    check: game.isCheck() ? color : false,
    movable: { color: movable ? color : undefined, dests: movable ? legalDests(game) : new Map() },
  });
}

function renderTraining() {
  view.className = 'training';
  view.innerHTML = `
    <div class="topbar"><span>Ranking <b id="rating"></b></span><span>Dziś <b id="today"></b></span></div>
    <div class="board-box"><div id="board"></div></div>
    <div class="panel" id="panel"></div>`;
  updateTopbar();
  let pos = state.cur && positions.find(p => p.id === state.cur);
  if (!pos) pos = pickNext();
  startPosition(pos);
}

function updateTopbar() {
  $('#rating').textContent = Math.round(state.rating);
  const d = byDay().get(dayKey(new Date()));
  $('#today').textContent = d ? d.n : 0;
}

function startPosition(pos) {
  renderToken++;
  state.cur = pos.id;
  save();
  const game = new Chess(pos.fen);
  Object.assign(tr, { pos, game, phase: 'classify', step: 0, t0: performance.now(), practice: false });
  const color = colorOf(game);
  const boardEl = $('#board');
  $('.promo')?.remove();
  tr.cg?.destroy();
  tr.cg = Chessground(boardEl, {
    fen: pos.fen,
    orientation: color,
    turnColor: color,
    lastMove: pos.last ? [pos.last.slice(0, 2), pos.last.slice(2, 4)] : undefined,
    check: game.isCheck() ? color : false,
    coordinates: true,
    animation: { enabled: true, duration: 220 },
    highlight: { lastMove: true, check: true },
    movable: { free: false, color: undefined, dests: new Map(), showDests: true, events: { after: onUserMove } },
    premovable: { enabled: false },
    drawable: { enabled: false },
  });
  const who = color === 'white' ? 'białych' : 'czarnych';
  setPanel(`
    <div class="prompt"><span class="side-dot ${color}"></span>Ruch ${who}. Czy jest tu taktyka?</div>
    <div class="btn-row">
      <button class="btn" data-act="tactic">Jest taktyka</button>
      <button class="btn" data-act="equal">Pozycja równa</button>
    </div>`);
}

function setPanel(html) {
  const panel = $('#panel');
  panel.innerHTML = html;
  panel.onclick = e => {
    const act = e.target.closest('[data-act]')?.dataset.act;
    if (act) actions[act]();
  };
}

const actions = {
  tactic() {
    if (tr.phase !== 'classify') return;
    if (tr.pos.t === 'e') return finish(false, false);
    tr.phase = 'solve';
    syncBoard(tr.pos.last ? [tr.pos.last.slice(0, 2), tr.pos.last.slice(2, 4)] : undefined, true);
    const color = colorOf(tr.game);
    setPanel(`<div class="prompt"><span class="side-dot ${color}"></span>Tak, jest taktyka. Znajdź ją.</div>
      <div class="note">Wykonaj ruch na szachownicy.</div>`);
  },
  equal() {
    if (tr.phase !== 'classify') return;
    if (tr.pos.t === 'e') return finish(true, true);
    // missed tactic: it counts as a failure now, then it is solved as practice
    const delta = record(false, false);
    tr.phase = 'solve';
    tr.practice = true;
    syncBoard(tr.pos.last ? [tr.pos.last.slice(0, 2), tr.pos.last.slice(2, 4)] : undefined, true);
    setPanel(`
      <div class="verdict bad"><span class="icon">✕</span>Błąd: tu była taktyka
        <span class="delta">ranking ${signed(delta)}</span></div>
      <div class="note">Znajdź ją teraz na szachownicy, już bez wpływu na ranking.</div>
      <div class="btn-row"><button class="btn small" data-act="solution">Pokaż rozwiązanie</button>
        <button class="btn small" data-act="next">Pomiń</button></div>`);
  },
  next() { startPosition(pickNext()); updateTopbar(); },
  solution() { playSolution(); },
};

function onUserMove(orig, dest) {
  if (tr.phase !== 'solve') return;
  const options = tr.game.moves({ verbose: true }).filter(m => m.from === orig && m.to === dest);
  if (!options.length) return syncBoard(undefined, true);
  if (options.some(m => m.promotion)) return askPromotion(orig, dest);
  applyUserMove(orig, dest);
}

function askPromotion(orig, dest) {
  const color = colorOf(tr.game);
  const box = document.createElement('div');
  box.className = 'promo cg-wrap';
  box.innerHTML = `<div class="choices" role="dialog" aria-label="Wybierz figurę">${
    [['q', 'queen', 'hetman'], ['r', 'rook', 'wieża'], ['b', 'bishop', 'goniec'], ['n', 'knight', 'skoczek']]
      .map(([p, cls, name]) => `<button data-p="${p}" aria-label="${name}"><piece class="${cls} ${color}"></piece></button>`)
      .join('')}</div>`;
  box.onclick = e => {
    const p = e.target.closest('[data-p]')?.dataset.p;
    box.remove();
    if (p) applyUserMove(orig, dest, p);
    else syncBoard(undefined, true);   // tapped outside: take the move back
  };
  $('.board-box').appendChild(box);
}

function applyUserMove(orig, dest, promotion) {
  const { game, pos } = tr;
  game.move({ from: orig, to: dest, promotion });
  const uci = orig + dest + (promotion || '');
  // any mate ends the puzzle successfully, as on lichess
  const correct = uci === pos.sol[tr.step] || game.isCheckmate();
  syncBoard([orig, dest], false);
  if (!correct) return finish(false, true);
  tr.step++;
  if (tr.step >= pos.sol.length || game.isCheckmate()) return finish(true, true);
  const token = renderToken;
  setTimeout(() => {
    if (token !== renderToken) return;
    const reply = pos.sol[tr.step++];
    game.move({ from: reply.slice(0, 2), to: reply.slice(2, 4), promotion: reply[4] });
    syncBoard([reply.slice(0, 2), reply.slice(2, 4)], true);
  }, 400);
}

// Stores the attempt and updates the rating; returns the rating change.
function record(ok, clsOk) {
  const { pos } = tr;
  const before = state.rating;
  const expected = 1 / (1 + 10 ** ((pos.r - before) / 400));
  const k = state.attempts.length < 30 ? 40 : 20;
  state.rating = before + k * ((ok ? 1 : 0) - expected);
  const ms = Math.round(performance.now() - tr.t0);
  state.attempts.push([Date.now(), pos.id, ok ? 1 : 0, clsOk ? 1 : 0, ms, Math.round(state.rating)]);
  state.cur = null;
  save();
  updateTopbar();
  return Math.round(state.rating) - Math.round(before);
}

function finish(ok, clsOk) {
  const { pos } = tr;
  const practice = tr.practice;
  tr.phase = 'done';
  const delta = practice ? null : record(ok, clsOk);
  tr.cg.set({ movable: { color: undefined, dests: new Map() } });

  let title, detail = '', extra = '';
  const fenUrl = pos.fen.replace(/ /g, '_');
  const side = pos.fen.split(' ')[1] === 'w' ? 'white' : 'black';
  let link = `<a href="https://lichess.org/analysis/standard/${fenUrl}?color=${side}" target="_blank" rel="noopener">Analiza na lichess</a>`;
  if (pos.t === 'e') {
    title = ok ? 'Dobrze, pozycja jest równa' : 'Błąd: tu nie ma taktyki';
    const ev = (pos.cp >= 0 ? '+' : '−') + (Math.abs(pos.cp) / 100).toFixed(2);
    detail = `Ocena <b>${ev}</b>. Dobre ruchy: <b>${pos.ok.join(', ')}</b>.` +
      (pos.bait.length ? ` Kuszące, ale złe: <b>${pos.bait.slice(0, 4).join(', ')}</b>.` : '');
  } else {
    title = ok ? 'Rozwiązane' : 'Zły ruch';
    link = `<a href="https://lichess.org/training/${pos.id.slice(2)}" target="_blank" rel="noopener">Zadanie na lichess</a>`;
    detail = `Trudność zadania: <b>${pos.r}</b>.`;
    if (!ok) extra = `<button class="btn small" data-act="solution">Pokaż rozwiązanie</button>`;
  }
  setPanel(`
    <div class="verdict ${ok ? 'good' : 'bad'}"><span class="icon">${ok ? '✓' : '✕'}</span>${title}
      <span class="delta">${practice ? 'bez wpływu na ranking' : 'ranking ' + signed(delta)}</span></div>
    <div class="note">${detail} ${link}</div>
    <div class="btn-row">${extra}<button class="btn primary" data-act="next">Następna</button></div>`);
}

function playSolution() {
  const { pos } = tr;
  const token = ++renderToken;
  if (tr.phase !== 'done') {      // giving up during practice
    tr.phase = 'done';
    setPanel(`<div class="note">Rozwiązanie zadania (trudność <b>${pos.r}</b>).</div>
      <div class="btn-row"><button class="btn small" data-act="solution">Pokaż ponownie</button>
        <button class="btn primary" data-act="next">Następna</button></div>`);
  }
  tr.game = new Chess(pos.fen);
  syncBoard(pos.last ? [pos.last.slice(0, 2), pos.last.slice(2, 4)] : undefined, false);
  let i = 0;
  const stepOnce = () => {
    if (token !== renderToken || i >= pos.sol.length) return;
    const m = pos.sol[i++];
    tr.game.move({ from: m.slice(0, 2), to: m.slice(2, 4), promotion: m[4] });
    syncBoard([m.slice(0, 2), m.slice(2, 4)], false);
    setTimeout(stepOnce, 900);
  };
  setTimeout(stepOnce, 500);
}

// ---------------------------------------------------------------- progress
let calMonth = null;      // first day of the month on screen
let calSel = null;

function streaks(days) {
  const keys = [...days.keys()].sort();
  if (!keys.length) return { cur: 0, best: 0 };
  let best = 1, run = 1;
  for (let i = 1; i < keys.length; i++) {
    run = dayKey(addDays(fromKey(keys[i - 1]), 1)) === keys[i] ? run + 1 : 1;
    best = Math.max(best, run);
  }
  let cur = 0;
  let d = new Date();
  if (!days.has(dayKey(d))) d = addDays(d, -1);   // today not trained yet: streak still alive
  while (days.has(dayKey(d))) { cur++; d = addDays(d, -1); }
  return { cur, best };
}

const level = n => (n >= 50 ? 4 : n >= 25 ? 3 : n >= 10 ? 2 : 1);

function renderProgress() {
  view.className = '';
  const days = byDay();
  const today = new Date();
  const todayKey = dayKey(today);
  const firstKey = [...days.keys()].sort()[0];
  const { cur, best } = streaks(days);
  let span = 0, missed = 0;
  if (firstKey) {
    for (let d = fromKey(firstKey); dayKey(d) <= todayKey; d = addDays(d, 1)) {
      span++;
      if (!days.has(dayKey(d)) && dayKey(d) !== todayKey) missed++;
    }
  }
  if (!calMonth) calMonth = new Date(today.getFullYear(), today.getMonth(), 1);
  const seen = new Set(state.attempts.map(a => a[1]));
  const total = { p: 0, e: 0 }, done = { p: 0, e: 0 };
  for (const p of positions) { total[p.t]++; if (seen.has(p.id)) done[p.t]++; }

  view.innerHTML = `
    <h1>Postęp</h1>
    <div class="tiles">
      <div class="tile"><div class="label">Dziś</div><div class="value">${days.get(todayKey)?.n || 0}</div><div class="sub">pozycji</div></div>
      <div class="tile"><div class="label">Seria</div><div class="value">${cur}</div><div class="sub">dni z rzędu · rekord ${best}</div></div>
      <div class="tile"><div class="label">Dni z treningiem</div><div class="value">${days.size}</div><div class="sub">z ${span} od startu</div></div>
      <div class="tile"><div class="label">Dni opuszczone</div><div class="value">${missed}</div><div class="sub">${firstKey ? 'od ' + fmtDay(firstKey) : 'brak danych'}</div></div>
    </div>
    <h2>Kalendarz</h2>
    <div class="card">
      <div class="cal-head">
        <button id="prev" aria-label="Poprzedni miesiąc">‹</button>
        <span class="month" id="month"></span>
        <button id="nextm" aria-label="Następny miesiąc">›</button>
      </div>
      <div class="cal" id="cal"></div>
      <div class="legend">
        <span>Pozycji:</span>
        <span><i style="background:var(--seq-1)"></i>1–9</span>
        <span><i style="background:var(--seq-2)"></i>10–24</span>
        <span><i style="background:var(--seq-3)"></i>25–49</span>
        <span><i style="background:var(--seq-4)"></i>50+</span>
        <span>✕ opuszczony</span>
      </div>
      <div class="day-detail note" id="detail"></div>
    </div>
    <h2>Przerobiony materiał</h2>
    <div class="card">
      <div class="meter-row"><span>Zadania taktyczne</span><span>${done.p} / ${total.p}</span></div>
      <div class="meter"><i style="width:${(100 * done.p) / (total.p || 1)}%"></i></div>
      <div class="meter-row" style="margin-top:10px"><span>Pozycje równe</span><span>${done.e} / ${total.e}</span></div>
      <div class="meter"><i style="width:${(100 * done.e) / (total.e || 1)}%"></i></div>
    </div>`;

  const drawCal = () => {
    const y = calMonth.getFullYear(), m = calMonth.getMonth();
    $('#month').textContent = calMonth.toLocaleDateString('pl-PL', { month: 'long', year: 'numeric' });
    $('#nextm').disabled = y === today.getFullYear() && m === today.getMonth();
    let html = ['pn', 'wt', 'śr', 'cz', 'pt', 'sb', 'nd'].map(d => `<div class="dow">${d}</div>`).join('');
    const lead = (new Date(y, m, 1).getDay() + 6) % 7;
    html += '<div></div>'.repeat(lead);
    const n = new Date(y, m + 1, 0).getDate();
    for (let d = 1; d <= n; d++) {
      const k = `${y}-${pad(m + 1)}-${pad(d)}`;
      const info = days.get(k);
      const inRange = firstKey && k >= firstKey && k <= todayKey;
      let mark = '<span class="mark"></span>', label = `${d}`;
      if (info) { mark = `<span class="mark l${level(info.n)}"></span>`; label += `, ${info.n} pozycji`; }
      else if (inRange && k !== todayKey) { mark = '<span class="mark">✕</span>'; label += ', opuszczony'; }
      const cls = ['day', k > todayKey || !inRange && !info ? 'out' : '', k === todayKey ? 'today' : '', k === calSel ? 'sel' : ''];
      html += `<button class="${cls.join(' ')}" data-k="${k}" aria-label="${label}">${d}${mark}</button>`;
    }
    $('#cal').innerHTML = html;
    drawDetail();
  };
  const drawDetail = () => {
    const el = $('#detail');
    if (!calSel) { el.textContent = 'Dotknij dnia, aby zobaczyć szczegóły.'; return; }
    const info = days.get(calSel);
    if (info) {
      el.innerHTML = `<b>${fmtDay(calSel)}</b>: ${info.n} pozycji, trafność ${pct(info.ok, info.n)}, ` +
        `rozpoznanie ${pct(info.cls, info.n)}, ranking na koniec dnia ${info.rating}.`;
    } else if (firstKey && calSel > firstKey && calSel < todayKey) {
      el.innerHTML = `<b>${fmtDay(calSel)}</b>: dzień opuszczony.`;
    } else {
      el.innerHTML = `<b>${fmtDay(calSel)}</b>: brak treningu.`;
    }
  };
  $('#prev').onclick = () => { calMonth = new Date(calMonth.getFullYear(), calMonth.getMonth() - 1, 1); drawCal(); };
  $('#nextm').onclick = () => { calMonth = new Date(calMonth.getFullYear(), calMonth.getMonth() + 1, 1); drawCal(); };
  $('#cal').onclick = e => {
    const k = e.target.closest('[data-k]')?.dataset.k;
    if (!k || k > todayKey) return;
    calSel = k;
    drawCal();
  };
  drawCal();
}

// ---------------------------------------------------------------- stats
function ratingChart(el) {
  const pts = [START_RATING, ...state.attempts.map(a => a[5])];
  if (pts.length < 3) { el.innerHTML = '<div class="empty">Wykres pojawi się po kilku pozycjach.</div>'; return; }
  const W = el.clientWidth || 340, H = 190, L = 40, R = 12, T = 12, B = 22;
  const lo = Math.floor((Math.min(...pts) - 10) / 50) * 50;
  const hi = Math.ceil((Math.max(...pts) + 10) / 50) * 50;
  const step = (hi - lo) / 50 > 6 ? 100 : 50;
  const x = i => L + ((W - L - R) * i) / (pts.length - 1);
  const y = v => T + ((H - T - B) * (hi - v)) / (hi - lo);
  let grid = '';
  for (let v = Math.ceil(lo / step) * step; v <= hi; v += step) {
    grid += `<line class="grid" x1="${L}" x2="${W - R}" y1="${y(v)}" y2="${y(v)}"/>` +
      `<text class="axis" x="${L - 6}" y="${y(v) + 4}" text-anchor="end">${v}</text>`;
  }
  const path = pts.map((v, i) => `${i ? 'L' : 'M'}${x(i).toFixed(1)},${y(v).toFixed(1)}`).join('');
  el.innerHTML = `
    <svg viewBox="0 0 ${W} ${H}" role="img" aria-label="Ranking po kolejnych pozycjach">
      ${grid}
      <text class="axis" x="${L}" y="${H - 4}">start</text>
      <text class="axis" x="${W - R}" y="${H - 4}" text-anchor="end">${pts.length - 1} pozycji</text>
      <path class="line" d="${path}"/>
      <line class="cross" y1="${T}" y2="${H - B}" visibility="hidden"/>
      <circle class="dot" r="5" visibility="hidden"/>
    </svg>
    <div class="tip" hidden></div>`;
  const cross = $('.cross', el), dot = $('.dot', el), tip = $('.tip', el);
  const show = e => {
    const rect = el.getBoundingClientRect();
    const px = ((e.clientX - rect.left) * W) / rect.width;
    const i = Math.max(0, Math.min(pts.length - 1, Math.round(((px - L) / (W - L - R)) * (pts.length - 1))));
    cross.setAttribute('x1', x(i)); cross.setAttribute('x2', x(i)); cross.setAttribute('visibility', 'visible');
    dot.setAttribute('cx', x(i)); dot.setAttribute('cy', y(pts[i])); dot.setAttribute('visibility', 'visible');
    const when = i ? fmtDay(dayKey(new Date(state.attempts[i - 1][0]))) + ` · pozycja ${i}` : 'start';
    tip.innerHTML = `<b>${pts[i]}</b><br>${when}`;
    tip.hidden = false;
    const tx = (x(i) * rect.width) / W;
    tip.style.left = Math.max(50, Math.min(rect.width - 50, tx)) + 'px';
  };
  const hide = () => { cross.setAttribute('visibility', 'hidden'); dot.setAttribute('visibility', 'hidden'); tip.hidden = true; };
  el.onpointerdown = el.onpointermove = show;
  el.onpointerleave = hide;
}

function renderStats() {
  view.className = '';
  const A = state.attempts;
  const kind = new Map(positions.map(p => [p.id, p.t]));
  const s = { p: { n: 0, cls: 0, ok: 0 }, e: { n: 0, cls: 0 } };
  let ms = 0;
  for (const [, id, ok, cls, t] of A) {
    const k = kind.get(id) || (id.startsWith('p_') ? 'p' : 'e');
    s[k].n++; s[k].cls += cls; if (k === 'p') s.p.ok += ok;
    ms += t;
  }
  const okAll = A.reduce((n, a) => n + a[2], 0);
  const peak = Math.max(START_RATING, ...A.map(a => a[5]));
  const weekAgo = Date.now() - 7 * 864e5;
  const before = [...A].reverse().find(a => a[0] < weekAgo);
  const weekDelta = A.length ? Math.round(state.rating) - (before ? before[5] : START_RATING) : 0;
  const days = [...byDay().entries()].sort((a, b) => (a[0] < b[0] ? 1 : -1)).slice(0, 14);

  view.innerHTML = `
    <h1>Statystyki</h1>
    <div class="tiles">
      <div class="tile hero"><div class="label">Ranking</div><div class="value">${Math.round(state.rating)}</div>
        <div class="sub">najwyższy ${peak} · ostatnie 7 dni ${signed(weekDelta)}</div></div>
      <div class="tile"><div class="label">Pozycje</div><div class="value">${A.length}</div><div class="sub">trafność ${pct(okAll, A.length)}</div></div>
      <div class="tile"><div class="label">Średni czas</div><div class="value">${A.length ? Math.round(ms / A.length / 1000) + ' s' : '–'}</div><div class="sub">na pozycję</div></div>
    </div>
    <h2>Ranking po kolejnych pozycjach</h2>
    <div class="card"><div class="chart" id="chart"></div></div>
    <h2>Rozpoznawanie</h2>
    <div class="card"><table>
      <tr><th></th><th>Liczba</th><th>Udział</th></tr>
      <tr><td>Taktyka: rozpoznana</td><td>${s.p.cls}</td><td>${pct(s.p.cls, s.p.n)}</td></tr>
      <tr><td>Taktyka: przeoczona</td><td>${s.p.n - s.p.cls}</td><td>${pct(s.p.n - s.p.cls, s.p.n)}</td></tr>
      <tr><td>Taktyka: rozwiązana po rozpoznaniu</td><td>${s.p.ok}</td><td>${pct(s.p.ok, s.p.cls)}</td></tr>
      <tr><td>Równa: oceniona poprawnie</td><td>${s.e.cls}</td><td>${pct(s.e.cls, s.e.n)}</td></tr>
      <tr><td>Równa: fałszywy alarm</td><td>${s.e.n - s.e.cls}</td><td>${pct(s.e.n - s.e.cls, s.e.n)}</td></tr>
    </table></div>
    <h2>Ostatnie dni</h2>
    <div class="card">${days.length ? `<table>
      <tr><th>Dzień</th><th>Pozycje</th><th>Trafność</th><th>Ranking</th></tr>
      ${days.map(([k, d]) => `<tr><td>${fmtDay(k)}</td><td>${d.n}</td><td>${pct(d.ok, d.n)}</td><td>${d.rating}</td></tr>`).join('')}
    </table>` : '<div class="empty">Brak danych.</div>'}</div>
    <h2>Dane</h2>
    <div class="data-actions">
      <button class="btn small" id="export">Eksport</button>
      <button class="btn small" id="import">Import</button>
      <button class="btn small danger" id="reset">Wyzeruj</button>
      <input type="file" id="file" accept="application/json" hidden>
    </div>
    <p class="foot">Postęp jest zapisywany tylko w tej przeglądarce. Eksport tworzy plik kopii zapasowej, który można wczytać na innym urządzeniu.
      Szachownica: chessground (GPL-3.0), reguły: chess.js, pozycje: baza lichess.org (CC0).</p>`;
  ratingChart($('#chart'));

  $('#export').onclick = () => {
    const a = document.createElement('a');
    a.href = URL.createObjectURL(new Blob([JSON.stringify(state)], { type: 'application/json' }));
    a.download = `trening-taktyczny-${dayKey(new Date())}.json`;
    a.click();
    URL.revokeObjectURL(a.href);
  };
  $('#import').onclick = () => $('#file').click();
  $('#file').onchange = async e => {
    const file = e.target.files[0];
    if (!file) return;
    try {
      const s = JSON.parse(await file.text());
      if (s.v !== 1 || !Array.isArray(s.attempts) || typeof s.rating !== 'number') throw new Error('format');
      if (!confirm(`Zastąpić obecny postęp danymi z pliku (${s.attempts.length} pozycji)?`)) return;
      state = s; save(); renderStats();
    } catch { alert('Nie udało się wczytać pliku: to nie jest kopia zapasowa tej aplikacji.'); }
  };
  $('#reset').onclick = () => {
    if (!confirm('Usunąć cały postęp i ranking? Tej operacji nie da się cofnąć.')) return;
    state = { v: 1, rating: START_RATING, attempts: [], cur: null }; save(); renderStats();
  };
}

// ---------------------------------------------------------------- router
const routes = { trening: renderTraining, postep: renderProgress, statystyki: renderStats };
function route() {
  renderToken++;
  const name = location.hash.replace('#/', '') in routes ? location.hash.replace('#/', '') : 'trening';
  for (const a of document.querySelectorAll('.tabs a')) a.classList.toggle('active', a.dataset.tab === name);
  if (name !== 'trening') { tr.cg?.destroy(); tr.cg = null; }
  routes[name]();
  view.scrollTop = 0;
}

async function boot() {
  view.innerHTML = '<div class="empty">Wczytywanie pozycji…</div>';
  try {
    const res = await fetch('data/positions.json');
    if (!res.ok) throw new Error(res.status);
    positions = (await res.json()).positions;
  } catch (err) {
    view.innerHTML = `<div class="empty">Nie udało się wczytać pozycji (${err.message}). Odśwież stronę.</div>`;
    return;
  }
  window.addEventListener('hashchange', route);
  window.addEventListener('resize', () => tr.cg?.redrawAll());
  route();
}
boot();
