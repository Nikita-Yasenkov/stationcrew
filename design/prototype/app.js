'use strict';
// ---------- helpers
const $ = (q, r = document) => r.querySelector(q), $$ = (q, r = document) => [...r.querySelectorAll(q)];
const esc = (t) => String(t).replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const ic = (n) => `<svg viewBox="0 0 24 24" aria-hidden="true"><use href="#i-${n}"/></svg>`;
const MAC = /Mac|iP/.test(navigator.platform), K = (k) => (MAC ? '⌘' : 'Ctrl+') + k;
const at = (a, v) => `data-a="${a}"${v == null ? '' : ` data-v="${esc(v)}"`}`;
const ib = (i, label, a, v, c = '', x = '') => `<button type="button" class="ib ${c}" aria-label="${esc(label)}" title="${esc(label)}" ${at(a, v)} ${x}>${ic(i)}</button>`;
const tb = (t, a, v, c = '', x = '') => `<button type="button" class="tb ${c}" ${at(a, v)} ${x}>${t}</button>`;
const ST = { run: ['loader-circle', 'Working'], ask: ['message-circle-question-mark', 'Needs you'], sign: ['log-in', 'Sign-in needed'], fail: ['triangle-alert', 'Failed'], ok: ['circle-check', 'Finished'], idle: ['moon', 'Idle'], stop: ['circle-stop', 'Stopped'] };
const st = (k, l) => `<span class="st ${k}" role="img" aria-label="${l || ST[k][1]}" title="${l || ST[k][1]}">${ic(ST[k][0])}</span>`;
const clock = (s) => `${Math.floor(s / 60)}:${String(Math.floor(s % 60)).padStart(2, '0')}`;
const timer = (a) => `<span class="num" data-t="${a.id}">${clock(a.t)}</span>`;
const store = { get(k) { try { return JSON.parse(localStorage.getItem('stationcrew.' + k)); } catch { return null; } }, set(k, v) { try { localStorage.setItem('stationcrew.' + k, JSON.stringify(v)); } catch { /* not available */ } } };

// ---------- state
let S, gen = 0, uid = 0, UI = Object.assign({ theme: '', size: 'fit', cw: 440, sh: 270, list: true }, store.get('ui'));
const A = {};
const ag = (n, k, task, t, more) => ({ id: 'a' + ++uid, n, st: k, task, t, log: [...(LOG[n] || ['Read package.json'])], ...more });
const chat = (id, n, msgs, agents, panes) => ({ id, n, msgs, agents, panes: panes || [], draft: '', stash: {}, prov: 'cc', model: 'Opus', effort: 'High' });
const GOAL = 'Add a CSV export to the orders page. Keep the current filters.';
const qRefund = () => ({ text: 'Should the export include refunded orders?', opts: ['Include them', 'Leave them out'], t: 48 });

function load(sit) {
  gen++;
  const c1 = (() => {
    const me = { k: 'me', t: GOAL }, reuse = { k: 'ai', t: 'The page already builds a filtered query, so the export can reuse it.' };
    const make = (msgs, agents, panes) => chat('csv', 'CSV export', msgs, agents, panes);
    if (sit === 'four' || sit === 'fifteen') {
      const a = [ag('Implementer', 'ask', 'Export route and button', 175, { q: qRefund() }), ag('Researcher', 'run', 'Reading how refunds are stored', 82), ag('Tester', 'run', 'Writing tests for the filters', 39), ag('Docs writer', 'run', 'Drafting the export guide', 18)];
      if (sit === 'fifteen') { ['Planner', ...EXTRA_AGENTS, 'Data checker'].forEach((n) => a.push(ag(n, 'idle', '', 0, { log: [] }))); }
      else a.push(ag('Planner', 'idle', '', 0));
      const msgs = [me, { k: 'ai', t: 'Four parts can run side by side.' }, { k: 'runs', ids: a.slice(0, 4).map((x) => x.id) }, { k: 'ask', id: a[0].id }];
      if (sit === 'fifteen') for (let i = 12; i > 0; i--) msgs.unshift({ k: 'me', t: `Earlier request ${i}: tidy the orders page` }, { k: 'ai', t: 'Done. Tests pass.' });
      return make(msgs, a, [{ tabs: ['crew', 'file:src/export.ts'], on: 0 }]);
    }
    if (sit === 'work' || sit === 'conflict') {
      const a = [ag('Planner', 'ok', '3 steps', 41), ag('Implementer', 'run', 'Editing export.ts', 127), ag('Tester', 'run', 'Running export tests', 39)];
      return make([me, reuse, { k: 'runs', ids: a.map((x) => x.id) }], a, [{ tabs: ['file:src/export.ts', 'file:src/orders.tsx'], on: sit === 'work' ? 0 : 1 }, { tabs: ['term:tests', 'term:dev'], on: 0 }]);
    }
    if (sit === 'failed') {
      const a = [ag('Implementer', 'ok', 'export.ts, orders.tsx', 252), ag('Tester', 'fail', 'Could not start the test database', 14, { err: 'Port 5432 is already in use, so the test database did not start. No files were changed.', log: ['$ npm test -- export', 'Error: listen EADDRINUSE :::5432'] })];
      return make([me, reuse, { k: 'runs', ids: a.map((x) => x.id) }, { k: 'fail', id: a[1].id }], a);
    }
    if (sit === 'signin') {
      const a = [ag('Implementer', 'ok', 'export.ts, orders.tsx', 252), ag('Tester', 'sign', 'Paused: Codex is signed out', 21)];
      return make([me, reuse, { k: 'runs', ids: a.map((x) => x.id) }, { k: 'sign', id: a[1].id }], a);
    }
    const a = [ag('Implementer', 'ok', 'export.ts, orders.tsx', 252), ag('Tester', 'ok', '12 tests pass', 96)];
    return make([me, { k: 'ai', t: reuse.t + ' I added a download button and a route that streams rows.' }, { k: 'runs', ids: a.map((x) => x.id) }, { k: 'ai', t: 'Try it: open Orders, filter by “Paid”, then press Download.' }, { k: 'me', t: 'Does it cope with 50,000 rows?' }, { k: 'ai', t: 'Yes. Rows are streamed in batches of 500, so memory use stays flat.' }], a);
  })();
  const p = ag('Planner', sit === 'four' ? 'run' : 'ask', sit === 'four' ? 'Tracing the session cookie' : 'Session plan', 72, sit === 'four' ? {} : { q: { text: 'Sign everyone out when the fix ships?', opts: ['Sign out', 'Keep sessions'], t: 72 } });
  const login = chat('login', 'Login bug', [{ k: 'me', t: 'People get logged out after a password change on another device.' }, { k: 'ai', t: 'The session cookie is not refreshed. There are two ways to fix it.' }, { k: 'runs', ids: [p.id] }, ...(p.q ? [{ k: 'ask', id: p.id }] : [])], [p]);
  const ps = [ag('Researcher', 'run', 'Comparing supplier feeds', 400), ag('Implementer', 'run', 'Writing the importer', 212, { log: ['Created src/feeds.ts'] }), ag('Tester', 'run', 'Checking 40 sample prices', 95, { log: ['Read fixtures/prices.json'] })];
  const price = chat('price', 'Price sync', [{ k: 'me', t: 'Import supplier prices every night.' }, { k: 'ai', t: 'Three agents are on it.' }, { k: 'runs', ids: ps.map((x) => x.id) }], ps);
  const dw = ag('Docs writer', 'ok', '2 files changed', 143);
  const docs = chat('docs', 'Docs', [{ k: 'me', t: 'Update the docs for order filters.' }, { k: 'runs', ids: [dw.id] }, { k: 'ai', t: 'Both pages now describe the date filter.' }], [dw]);
  let chats = [c1, login, price, docs];
  if (sit === 'fifteen') ['Checkout copy', 'Search speed', 'Invoice PDF', 'Dark mode', 'Upgrade deps', 'Audit log', 'Flaky tests'].forEach((n, i) => chats.push(chat('x' + i, n, [{ k: 'me', t: n }, { k: 'ai', t: 'Done.' }], [])));
  if (['first', 'noprov', 'empty'].includes(sit)) chats = [chat('new', 'New chat', [], [])];
  const prov = PROVIDERS();
  if (sit === 'noprov') prov.forEach((x) => { x.st = 'none'; });
  if (sit !== 'signin' && !['first', 'noprov'].includes(sit)) prov[1].st = sit === 'empty' ? 'sign' : 'ok', prov[1].st === 'ok' && (prov[1].sub = 'Signed in');
  const files = makeFiles();
  if (sit === 'conflict') files['src/orders.tsx'].theirs = PAGE_THEIRS;
  if (sit === 'empty' || sit === 'first') Object.keys(files).forEach((f) => delete files[f]);
  const defs = AGENTS();
  if (sit === 'fifteen') EXTRA_AGENTS.forEach((n, i) => defs.push(agent('e' + i, n, 'Created by Master', 'cc', 'Sonnet', 'Medium', true, 'Report findings with file and line.')));
  S = { sit, chats, cur: chats[0].id, prov, files, defs, vars: VARS(), lists: LISTS(), view: 'chat', wide: false, manage: null, project: sit === 'first' ? null : 'orderdesk', filter: '', find: '', down: sit === 'down', retry: 5, os: MAC ? 'macOS' : /Win/.test(navigator.platform) ? 'Windows' : 'Linux',
    terms: { tests: { n: 'tests', by: 'Tester', lines: ['$ npm test -- export', ' PASS  tests/export.test.ts', '   keeps the current filters (18 ms)', '   streams 50,000 rows (412 ms)', ' RUNS  tests/orders.test.tsx'] }, dev: { n: 'dev server', by: null, lines: ['$ npm run dev', '  ready in 312 ms', '  http://localhost:5173/'] } },
    web: { by: ['work', 'four', 'fifteen', 'conflict'].includes(sit) ? 'Tester' : null, f: 'All', note: '' } };
  if (S.chats[0].panes.length) S.view = 'chat';
}
const C = () => S.chats.find((c) => c.id === S.cur);
const allAgents = () => S.chats.flatMap((c) => c.agents);
const findA = (id) => allAgents().find((a) => a.id === id);
const chatOf = (id) => S.chats.find((c) => c.agents.some((a) => a.id === id));
const cst = (c) => { const h = (k) => c.agents.filter((a) => a.st === k).length; for (const k of ['ask', 'sign', 'fail', 'run']) if (h(k)) return [k, h(k)]; return [c.agents.length || c.msgs.length ? (c.id === S.cur ? 'idle' : 'ok') : 'idle', 0]; };
const dirty = (f) => f && f.saved != null && f.text !== f.saved;
const provOf = (id) => S.prov.find((p) => p.id === id);
const say = (t) => { const l = $('#live'); l.textContent = ''; setTimeout(() => { l.textContent = t; }, 60); };
const later = (ms, fn) => { const g = gen; setTimeout(() => { if (g === gen) { fn(); draw(); } }, ms); };

// ---------- layout
let size = 'wide', frame = { w: 1440, h: 900, k: 1 };
function fit() {
  const s = $('#stage').getBoundingClientRect(), p = { fit: [s.width, s.height], 1440: [1440, 900], 1024: [1024, 768], 390: [390, 844] }[UI.size];
  const k = UI.size === 'fit' ? 1 : Math.min(1, s.width / p[0], s.height / p[1]);
  frame = { w: p[0], h: p[1], k };
  const a = $('#app');
  Object.assign(a.style, { width: p[0] + 'px', height: p[1] + 'px', transform: `translate(${Math.max(0, (s.width - p[0] * k) / 2)}px,0) scale(${k})` });
  size = p[0] >= 1000 ? 'wide' : p[0] >= 600 ? 'mid' : 'phone';
}
const hasWork = () => S.manage || C().panes.length;
const narrow = () => size !== 'wide';
const showWork = () => hasWork() && (!narrow() || S.view === 'work');
const LIST = 256, floats = () => narrow() || (showWork() && frame.w < LIST + 905), listOpen = () => (floats() ? !!S.drawer : UI.list);
const maxChat = () => frame.w - (UI.list && !floats() ? LIST : 0) - 505;
const docked = () => showWork() && (S.wide || narrow());

function draw() {
  const f = document.activeElement, key = f && f !== document.body && $('#app').contains(f) ? (f.id ? '#' + CSS.escape(f.id) : f.dataset.a ? `[data-a="${f.dataset.a}"]${f.dataset.v != null ? `[data-v="${CSS.escape(f.dataset.v)}"]` : ''}` : null) : null;
  const nth = key ? $$(key).indexOf(f) : 0, sel = f && f.setSelectionRange && /textarea|text|search/.test(f.type) ? [f.selectionStart, f.selectionEnd] : null;
  const sc = {}; $$('#app [data-s]').forEach((e) => { sc[e.dataset.s] = [e.scrollTop, e.scrollLeft, e.scrollTop + e.clientHeight >= e.scrollHeight - 30]; });
  document.documentElement.dataset.theme = UI.theme || ''; if (!UI.theme) delete document.documentElement.dataset.theme;
  const root = $('#app'), dk = docked(), solo = !showWork();
  root.className = [size, dk ? 'docked' : '', solo ? 'solo' : ''].join(' ');
  const cw = Math.max(400, Math.min(UI.cw, maxChat()));
  root.style.setProperty('--cw', cw + 'px'); root.style.setProperty('--sh', UI.sh + 'px');
  $('#ui').innerHTML = S.down ? down() : S.project ? topBar() + `<div class="main">${list()}<div class="body">${chatCol()}${showWork() ? (dk ? '' : grip('v', 'Chat width', cw)) + work() : ''}</div></div>` : first();
  $('#layer').innerHTML = layer();
  $$('#app [data-s]').forEach((e) => { const p = sc[e.dataset.s]; if (e.dataset.end != null && (!p || p[2])) e.scrollTop = e.scrollHeight; else if (p) { e.scrollTop = p[0]; e.scrollLeft = p[1]; } });
  $$('.sub,.tabl').forEach((e) => { const x = $('[aria-selected=true]', e), r = x && x.parentElement.classList.contains('tw') ? x.parentElement : x; if (r) { if (r.offsetLeft < e.scrollLeft + e.offsetLeft) e.scrollLeft = r.offsetLeft - e.offsetLeft; else if (r.offsetLeft + r.offsetWidth > e.offsetLeft + e.scrollLeft + e.clientWidth) e.scrollLeft = r.offsetLeft + r.offsetWidth - e.offsetLeft - e.clientWidth + 12; } });
  grow(); place();
  const auto = $('#layer [data-af]');
  if (auto && !($('#layer').contains(f)) && S.fresh) { S.fresh = false; auto.focus(); if (auto.select) auto.select(); }
  else if (key) { const n = $$(key)[nth] || $(key); if (n) { n.focus({ preventScroll: true }); if (sel && n.setSelectionRange) try { n.setSelectionRange(...sel); } catch { /* select */ } } }
  proto(); save();
}
function save() { store.set('ui', UI); store.set('last', { sit: S.sit, cur: S.cur, wide: S.wide, chats: S.chats.map((c) => ({ id: c.id, panes: c.panes, draft: c.draft })) }); }
const grip = (d, l, v) => `<div class="grip ${d}" role="separator" tabindex="0" aria-label="${l}" aria-orientation="${d === 'v' ? 'vertical' : 'horizontal'}" aria-valuenow="${Math.round(v)}" aria-valuemin="${d === 'v' ? 400 : 120}" aria-valuemax="${d === 'v' ? 900 : 600}" title="${l}: drag, or use arrow keys" id="grip-${d}" data-drag="${d}"></div>`;

const kindOf = (t) => t.split(':')[0];
const visible = (k) => !S.manage && showWork() && C().panes.some((p) => kindOf(p.tabs[p.on]) === k);
const TOOLS = [['file', 'files', 'Files', K('Shift+E')], ['web', 'globe', 'Browser', ''], ['term', 'terminal', 'Terminal', K('J')], ['crew', 'activity', 'Crew', '']];
function topBar() {
  const c = C(), asks = S.chats.filter((x) => ['ask', 'sign', 'fail'].includes(cst(x)[0])).length, blank = !c.msgs.length;
  const t = TOOLS.filter(([k]) => k !== 'crew' || c.agents.some((a) => ['run', 'ask', 'sign'].includes(a.st)) || visible('crew'));
  const chatBtn = narrow() ? ib('message-square', 'Chat', 'toChat', null, '', `aria-pressed="${!showWork()}"`) : '';
  return `<header class="top">${ib('panel-left', `Chat list (${K('B')})`, 'drawer', null, '', `aria-expanded="${listOpen()}"`)}${size === 'phone' ? '' : `<button type="button" class="pick" aria-haspopup="menu" aria-label="Project: ${S.project}" ${at('projMenu')}>${ic('folder')}${S.project}${ic('chevron-down')}</button><span class="mute" aria-hidden="true">/</span>`}
  <button type="button" class="pick" aria-haspopup="menu" aria-label="Chat: ${esc(c.n)}" ${at('chatMenu', c.id)}>${ic('message-square')}<span class="el">${esc(c.n)}</span>${ic('chevron-down')}</button>
  <span class="grow"></span>
  ${blank ? '' : `<button type="button" class="att ${asks ? 'ask' : ''}" aria-expanded="${!!(S.pop && S.pop.k === 'att')}" aria-label="${asks ? asks + (asks > 1 ? ' chats need you' : ' chat needs you') : 'All chats'}" title="${asks ? 'Needs you' : 'All chats'} (${K('.')})" ${at('att')}>${ic(asks ? ST.ask[0] : 'bell')}${asks || ''}</button>`}
  ${ib('search', `Search and commands (${K('K')})`, 'palette')}${listOpen() || size === 'phone' ? '' : mgBtns()}<span class="bar"></span>
  <div class="tools" role="group" aria-label="Tools">${chatBtn}${t.map(([k, i, l, s]) => ib(i, l + (s ? ` (${s})` : ''), 'tool', k, '', `aria-pressed="${visible(k)}"`)).join('')}</div></header>`;
}
const mgBtns = () => [['team', 'users', 'Team'], ['conn', 'plug', 'Connections'], ['set', 'settings', 'Settings']].map(([p, i, l]) => ib(i, l, 'manage', p, S.manage && S.manage.p === p ? 'on' : '')).join('');
function list() {
  if (!listOpen()) return '';
  const now = (c) => { const [k, n] = cst(c), a = c.agents.find((x) => x.st === k); if (a && a.q) return `${a.n}: ${a.q.text}`; if (k === 'run') return n > 1 ? `${n} agents working` : `${a.n}: ${a.task}`; if (a && (k === 'fail' || k === 'sign')) return `${a.n}: ${a.task}`; return c.msgs.length ? [...c.msgs].reverse().find((m) => m.t).t : 'No messages yet'; };
  const cs = S.chats.filter((c) => c.n.toLowerCase().includes((S.cf || '').toLowerCase()));
  return `${floats() ? `<div class="veil" ${at('closeLayer')}></div>` : ''}<nav class="chats ${floats() ? 'over' : ''}" aria-label="Chats"><div class="row" style="padding:10px 10px 8px;gap:4px"><input class="in" style="height:var(--h)" type="search" id="cf" aria-label="Find a chat" placeholder="Find a chat" value="${esc(S.cf || '')}">${ib('plus', 'New chat', 'newChat')}</div>
  <ul data-s="chats">${cs.map((c) => { const [k] = cst(c), a = c.agents.find((x) => x.st === k); return `<li class="cr" data-ctx="chat:${c.id}"><button type="button" class="ch" aria-current="${c.id === S.cur}" ${at('goChat', c.id)}>${st(k)}<span class="grow"><span class="row"><b class="el grow">${esc(c.n)}</b>${a && ['run', 'ask', 'sign'].includes(k) ? timer(a) : ''}</span><span class="el now2 ${k}">${esc(now(c))}</span></span></button>${ib('ellipsis', 'More for ' + c.n, 'chatMenu', c.id, 'cm', 'aria-haspopup="menu"')}</li>`; }).join('') || '<li class="mute" style="padding:8px 12px">No chat matches</li>'}</ul>
  <div class="row lf" style="gap:2px">${mgBtns()}</div></nav>`;
}

// ---------- chat
function askCard(a) {
  return `<section class="card" aria-label="Question from ${a.n}"><h3>${ic(ST.ask[0])}<span class="grow">${a.n} asks</span><span class="num" style="color:inherit" data-tq="${a.id}">${clock(a.q.t)}</span></h3><p>${esc(a.q.text)}</p>${S.reply === a.id
    ? `<form class="row" data-sub="reply" data-v="${a.id}"><input class="in" id="reply" type="text" aria-label="Your answer" placeholder="Your answer">${ib('arrow-up', 'Send answer', 'replyGo', a.id, 'go')}${ib('x', 'Cancel', 'reply', '')}</form>`
    : `<div class="row wrap">${a.q.opts.map((o, i) => tb(esc(o), 'answer', a.id + '|' + o, i ? '' : 'pri')).join('')}${ib('pencil', 'Write an answer', 'reply', a.id, 'box')}</div>`}</section>`;
}
const failCard = (a) => `<section class="card fail" aria-label="${a.n} failed"><h3>${ic(ST.fail[0])}${a.n} failed</h3><p>${esc(a.err)}</p><div class="row wrap">${tb('Try again', 'retry', a.id, 'pri')}${tb('Give to another agent', 'handover', a.id)}${ib('scroll-text', 'Open full run', 'openRun', a.id, 'box')}</div></section>`;
const signCard = (a) => `<section class="card" aria-label="Codex needs sign-in"><h3>${ic('log-in')}Codex is signed out</h3><p>${a.n} is paused and will go on from the same point.</p><div class="row wrap">${tb(provOf('cx').st === 'wait' ? 'Waiting for your browser' : 'Sign in', 'signin', 'cx', 'pri', provOf('cx').st === 'wait' ? 'disabled' : '')}${tb('Use Claude Code instead', 'swap', a.id)}</div></section>`;
function msg(m, i) {
  const a = m.id && findA(m.id);
  if (m.k === 'me') return `<div class="me" data-ctx="msg:${i}"><span class="sr">You: </span>${esc(m.t)}</div>`;
  if (m.k === 'ai') return `<div data-ctx="msg:${i}"><span class="sr">Master: </span>${esc(m.t)}</div>`;
  if (m.k === 'runs') return `<ul class="runs">${m.ids.map((id) => { const x = findA(id); return `<li><button type="button" class="run" data-ctx="agent:${id}" ${at('openRun', id)}>${st(x.st)}<b>${x.n}</b><span class="mute grow el">${esc(x.st === 'ask' ? 'Waiting for you' : x.task)}</span>${timer(x)}</button></li>`; }).join('')}</ul>`;
  if (m.k === 'ask') return a.q ? askCard(a) : `<div class="said">${ic('corner-down-right')}<span>You told ${a.n}: ${esc(a.said || '')}</span></div>`;
  if (m.k === 'fail') return a.st === 'fail' ? failCard(a) : '';
  if (m.k === 'sign') return a.st === 'sign' ? signCard(a) : '';
  return '';
}
function composer() {
  const c = C(), busy = c.agents.some((a) => ['run', 'ask', 'sign'].includes(a.st)), p = provOf(c.prov), ok = S.prov.some((x) => x.st === 'ok');
  return `<div class="comp">${S.slash ? `<div class="pop menu" role="listbox" aria-label="Commands" style="bottom:calc(100% + 6px);left:0">${S.lists.commands.map((x) => `<button type="button" ${at('slash', x.n)}><b class="b">${x.n}</b><span class="mute">${x.s}</span></button>`).join('')}</div>` : ''}
  <form data-sub="send"><textarea id="composer" rows="1" aria-label="Message the team" placeholder="${ok ? 'Message the team' : 'Connect a provider to start'}" ${ok ? '' : 'disabled'}>${esc(c.draft)}</textarea>
  <div class="row" style="gap:4px"><span class="opt row" style="gap:4px">${ib('paperclip', 'Attach files', 'attach')}${ib('square-slash', 'Commands', 'slashOpen')}
  <button type="button" class="chip" aria-expanded="${!!(S.pop && S.pop.k === 'model')}" aria-label="Provider ${p.n}, model ${c.model}, effort ${c.effort}" title="Provider, model and effort" ${at('model')}>${ic('cpu')}<span class="el">${showWork() || size === 'phone' ? c.model : p.n + ' ' + c.model}</span>${ic('gauge')}${c.effort}${ic('chevron-down')}</button></span><span class="grow"></span>
  ${busy ? ib('circle-stop', `Stop this chat (${K('Shift+.')})`, 'stopChat', null, 'box') : ''}<button type="submit" class="ib go" aria-label="Send (Enter)" title="Send (Enter)" ${ok ? '' : 'disabled'}>${ic('arrow-up')}</button></div></form></div>`;
}
function chatCol() {
  const c = C(), q = c.agents.find((a) => a.q);
  if (docked()) {
    const last = [...c.msgs].reverse().find((m) => m.k === 'ai'), run = c.agents.filter((a) => a.st === 'run');
    return `<section class="chat" aria-label="Chat">${q ? askCard(q) : `<button type="button" class="last" title="Open chat" ${at('toChat')}>${st(cst(c)[0])}<span class="el grow">${esc(run.length ? run.map((a) => a.n).join(', ') + (run.length > 1 ? ' are working' : ' is working') : last ? last.t : 'New chat')}</span>${ic('chevron-up')}</button>`}${composer()}</section>`;
  }
  let inner;
  if (c.msgs.length) inner = c.msgs.map(msg).join('');
  else if (!S.prov.some((p) => p.st === 'ok')) inner = `<div class="start"><h1>Connect a provider to start</h1>${provRows(S.prov.slice(0, 4))}<div class="row">${tb(ic('refresh-cw') + 'Check again', 'recheck')}${tb('All providers', 'manageTab', 'conn|prov')}</div></div>`;
  else inner = `<div class="start"><h1>What should the team build in ${esc(S.project)}?</h1><div class="row wrap">${(S.sit === 'empty' ? ['Set up a web app', 'Set up a command-line tool', 'Clone a repository'] : ['Explain this project', 'Find a bug', 'Add a feature']).map((x) => tb(x, 'seed', x)).join('')}</div></div>`;
  return `<section class="chat" aria-label="Chat"><div class="log" data-s="log-${c.id}" data-end tabindex="0" role="log" aria-live="off" aria-label="Messages">${inner}</div>${composer()}</section>`;
}

// ---------- work panes
const tinfo = (t) => { const [k, v] = [kindOf(t), t.slice(kindOf(t).length + 1)]; if (k === 'file') { const f = S.files[v]; return ['file-code', v ? v.split('/').pop() : 'Files', (f && f.by ? `<span class="bot" role="img" aria-label="Changed by ${f.by}" title="Changed by ${f.by}">${ic('bot')}</span>` : '') + (dirty(f) ? '<span class="dot" role="img" aria-label="Unsaved" title="Unsaved"></span>' : ''), 'Project']; } if (k === 'term') { const x = S.terms[v]; return ['terminal', x.n, x.by ? `<span class="bot" role="img" aria-label="${x.by} is typing" title="${x.by} is typing">${ic('bot')}</span>` : '', x.by ? 'This chat' : 'Project']; } if (k === 'web') return ['globe', 'Orders', S.web.by ? `<span class="bot" role="img" aria-label="${S.web.by} is using this page" title="${S.web.by} is using this page">${ic('bot')}</span>` : '', 'This chat']; if (k === 'run') { const a = findA(v); return ['scroll-text', a.n, '', 'This chat']; } return ['activity', 'Crew', '', 'This chat']; };
function work() {
  if (S.manage) return `<section class="work" aria-label="${MG[S.manage.p].n}">${manage()}</section>`;
  const ps = C().panes;
  return `<section class="work" aria-label="Work">${ps.map((p, i) => (i ? grip('h', 'Lower pane height', UI.sh) : '') + pane(p, i, ps.length)).join('')}</section>`;
}
function pane(p, i, n) {
  const t = p.tabs[p.on], k = kindOf(t), v = t.slice(k.length + 1);
  const acts = (k === 'file' ? ib('folder-tree', 'Show files', 'tree', i, '', `aria-expanded="${S.tree === i}"`) : '') + (k === 'term' ? ib('plus', 'New terminal', 'newTerm', i) : '') + (n < 2 && p.tabs.length > 1 ? ib('rows-2', 'Move tab to a lower pane', 'split', i) : '') + (i === 0 && !narrow() ? ib(S.wide ? 'minimize-2' : 'maximize-2', S.wide ? 'Chat beside the work' : 'Full width, chat below', 'wide') : '') + ib('ellipsis', 'More', 'paneMenu', i, '', 'aria-haspopup="menu"');
  return `<div class="pane ${i ? 'two' : ''}" data-pane="${i}"><div class="tabs"><div class="tabl" role="tablist" aria-label="Tabs">${p.tabs.map((x, j) => { const [ico, l, ex, sc] = tinfo(x); return `<span class="tw ${j === p.on ? 'on' : ''}"><button type="button" class="tab" role="tab" aria-selected="${j === p.on}" tabindex="${j === p.on ? 0 : -1}" title="${esc(l)} · ${sc}" data-ctx="tab:${i}:${j}" ${at('tab', i + ':' + j)}>${ic(ico)}${esc(l)}${ex}</button><button type="button" class="ib tx" aria-label="Close ${esc(l)}" title="Close" ${at('closeTab', i + ':' + j)}>${ic('x')}</button></span>`; }).join('')}</div><div class="acts">${acts}</div></div>
  ${S.tree === i ? tree('') : ''}${{ file: () => editor(v), term: () => terminal(v), web: browser, crew, run: () => runView(v) }[k]()}</div>`;
}
function tree(c) {
  const fs = Object.keys(S.files), dirs = [...new Set(fs.map((f) => (f.includes('/') ? f.split('/')[0] : '')))].sort((a, b) => (a ? 0 : 1) - (b ? 0 : 1));
  const row = (f) => { const x = S.files[f]; return `<button type="button" class="${f.includes('/') ? 'd1' : ''}" data-ctx="file:${f}" ${at('openFile', f)}>${ic('file-code')}<span class="el grow">${f.split('/').pop()}</span>${x.by ? `<span class="bot" role="img" aria-label="Changed by ${x.by}" title="Changed by ${x.by}">${ic('bot')}</span>` : ''}${dirty(x) ? '<span class="dot" role="img" aria-label="Unsaved" title="Unsaved"></span>' : ''}</button>`; };
  return `<nav class="tree ${c}" aria-label="Files">${fs.length ? dirs.map((d) => (d ? `<div class="row b" style="height:30px;padding:0 8px">${ic('folder')}${d}</div>` : '') + fs.filter((f) => (f.includes('/') ? f.split('/')[0] : '') === d).map(row).join('')).join('') : `<p class="mute" style="padding:12px">This folder is empty. New files appear here as the team writes them.</p>`}</nav>`;
}
function marks(f) { if (!f.by || f.base == null) return []; const b = f.base.split('\n').map((x) => x.trim()); return f.text.split('\n').map((l, i) => (l.trim() && !b.includes(l.trim()) ? i : -1)).filter((i) => i >= 0); }
function editor(v) {
  const f = S.files[v]; if (!f) return tree('full');
  const m = marks(f), ls = f.text.split('\n'), wide = Math.max(...ls.map((x) => x.length));
  let note = '';
  if (f.theirs) note = `<div class="note ask" role="group" aria-label="File conflict">${ic('triangle-alert')}<span class="grow">Implementer changed this file while you were editing</span>${tb(S.cmp ? 'Back to my version' : 'Compare', 'cmp', null, 'sm')}${tb('Keep mine', 'mine', v, 'sm')}${tb('Use Implementer’s', 'theirs', v, 'sm')}</div>`;
  else if (f.by && m.length) note = `<div class="note"><span class="bot">${ic('bot')}</span><span class="grow el">${f.by} changed ${m.length} line${m.length > 1 ? 's' : ''}</span>${tb('Undo change', 'undoCh', v, 'sm')}${ib('check', 'Accept change', 'accept', v, 'box')}</div>`;
  if (dirty(f) && !f.theirs) note += `<div class="note"><span class="dot"></span><span class="grow">Unsaved changes</span>${tb('Discard', 'discard', v, 'sm')}${ib('save', `Save (${K('S')})`, 'saveFile', v, 'box')}</div>`;
  if (f.theirs && S.cmp) { const a = f.text.split('\n'), b = f.theirs.split('\n'); let i = 0, j = 0, o = ''; while (i < a.length || j < b.length) { if (a[i] === b[j]) { o += `<div>  ${esc(a[i])}</div>`; i++; j++; } else if (i < a.length && !b.includes(a[i], j)) o += `<div class="d"><span class="sr">Yours: </span>- ${esc(a[i++])}</div>`; else o += `<div class="a"><span class="sr">Implementer: </span>+ ${esc(b[j++])}</div>`; } return note + `<div class="diff" tabindex="0" aria-label="Your version compared with Implementer’s">${o}</div>`; }
  return note + `<div class="code" data-s="code-${v}"><div class="gut" aria-hidden="true">${ls.map((_, i) => `<div><span>${m.includes(i) ? '+' : ''}</span><b>${i + 1}</b></div>`).join('')}</div><div class="src" style="height:${ls.length * 23}px;min-width:${wide + 2}ch">${m.map((i) => `<div style="top:${i * 23}px"></div>`).join('')}<textarea id="ed-${v}" data-ed="${v}" spellcheck="false" autocapitalize="off" aria-label="${v}${m.length ? `, ${m.length} lines changed by ${f.by}` : ''}">${esc(f.text)}</textarea></div></div>`;
}
function terminal(v) {
  const t = S.terms[v];
  return `<div class="term" data-s="term-${v}" data-end tabindex="0" role="log" aria-live="off" aria-label="Terminal ${t.n}">${t.lines.map(esc).join('\n')}${t.by ? '' : `<label><span>$</span><span class="sr">Command</span><input id="tin-${v}" data-tin="${v}" type="text" autocomplete="off" spellcheck="false"></label>`}</div>
  <div class="note foot">${t.by ? `<span class="bot">${ic('bot')}</span><span class="grow">${t.by} is typing</span>${tb('Take over', 'takeTerm', v, 'sm')}` : `${ic('user')}<span class="grow">You are typing</span>${t.was ? tb(`Hand back to ${t.was}`, 'backTerm', v, 'sm') : ''}`}</div>`;
}
function browser() {
  const w = S.web, rows = ORDERS.filter((o) => w.f === 'All' || o[4] === w.f);
  return `<div class="addr">${ib('arrow-left', 'Back', 'webNo')}${ib('arrow-right', 'Forward', 'webNo', null, '', 'disabled')}${ib('refresh-cw', 'Refresh', 'webRe')}<input class="in" id="addr" type="text" aria-label="Address" value="localhost:5173/orders"></div>
  <div class="web" data-s="web" ${w.by ? 'inert' : ''} aria-label="Page: Orders"><h2>Orders</h2><div class="row" style="margin-top:14px"><label class="sr" for="wf">Status</label><select id="wf">${['All', 'Paid', 'Pending', 'Refunded'].map((x) => `<option ${x === w.f ? 'selected' : ''}>${x}</option>`).join('')}</select>${tb('Download', 'webDl')}<span role="status">${w.note}</span></div>
  <table><thead><tr>${['Order', 'Date', 'Customer', 'Total', 'Status'].map((h) => `<th scope="col">${h}</th>`).join('')}</tr></thead><tbody>${rows.map((r) => `<tr>${r.map((x) => `<td>${x}</td>`).join('')}</tr>`).join('')}</tbody></table></div>
  <div class="note foot">${w.by ? `<span class="bot">${ic('bot')}</span><span class="grow">${w.by} is using this page</span>${tb('Take over', 'takeWeb', null, 'sm')}` : `${ic('user')}<span class="grow">You are using this page</span>${tb('Hand to Tester', 'backWeb', null, 'sm')}`}</div>`;
}
function crew() {
  const as = C().agents, n = (k) => as.filter((a) => a.st === k).length, order = ['ask', 'sign', 'fail', 'run', 'stop', 'ok', 'idle'];
  const list = as.filter((a) => (!S.filter || a.st === S.filter) && a.n.toLowerCase().includes(S.find.toLowerCase())).sort((a, b) => order.indexOf(a.st) - order.indexOf(b.st));
  const chip = (k, l, i, c) => `<button type="button" class="fc" aria-pressed="${S.filter === k}" aria-label="${l}: ${c}" title="${l}" ${at('filter', k)}>${i}${c}</button>`;
  return `<div class="filt">${chip('', 'All agents', ic('users'), as.length)}${order.filter(n).map((k) => chip(k, ST[k][1], st(k), n(k))).join('')}<input class="in find" type="search" id="find" aria-label="Find an agent" placeholder="Find an agent" value="${esc(S.find)}">${as.some((a) => a.st === 'run') ? tb('Stop all', 'stopChat', null, 'sm') : ''}</div>
  <ul class="list" data-s="crew">${list.map((a) => (['idle'].includes(a.st) ? `<li class="li slim" data-ctx="agent:${a.id}">${st(a.st)}<span class="grow">${a.n}</span>${ib('ellipsis', 'More for ' + a.n, 'agentMenu', a.id, '', 'aria-haspopup="menu"')}</li>`
    : `<li class="li" data-ctx="agent:${a.id}">${st(a.st)}<button type="button" class="open" ${at('openRun', a.id)}><b>${a.n}</b><span class="el ${a.q ? 'askt' : ''}">${esc(a.q ? a.q.text : a.task)}</span></button><span class="now el">${esc(a.log[a.log.length - 1] || '')}</span>${timer(a)}${a.st === 'run' || a.st === 'ask' ? ib('circle-stop', 'Stop ' + a.n, 'stopA', a.id) : ''}${ib('ellipsis', 'More for ' + a.n, 'agentMenu', a.id, '', 'aria-haspopup="menu"')}</li>`)).join('') || `<li class="li mute">No agent matches</li>`}</ul>`;
}
function runView(id) {
  const a = findA(id);
  return `<div class="note">${st(a.st)}<span class="grow el"><b class="b">${a.n}</b> ${esc(a.task)}</span>${timer(a)}${a.st === 'run' ? ib('circle-stop', 'Stop ' + a.n, 'stopA', id) : ''}</div>${a.q ? `<div style="padding:14px 16px 0">${askCard(a)}</div>` : ''}<div class="term" tabindex="0" data-s="run-${id}">${a.log.map(esc).join('\n')}</div>`;
}

// ---------- management
const MG = {
  team: { n: 'Team', i: 'users', tabs: [['agents', 'bot', 'Agents', 'New agent'], ['skills', 'sparkles', 'Skills', 'Add skill'], ['commands', 'square-slash', 'Commands', 'New command'], ['memory', 'brain', 'Memory', 'Add fact']] },
  conn: { n: 'Connections', i: 'plug', tabs: [['prov', 'cpu', 'Providers', ''], ['integrations', 'blocks', 'Integrations', 'Add'], ['mcp', 'server', 'MCP servers', 'Add server'], ['vars', 'key-round', 'Variables', 'Add variable']] },
  set: { n: 'Settings', i: 'settings', tabs: [['look', 'sun-moon', 'Appearance', ''], ['alerts', 'bell', 'Alerts', ''], ['keys', 'keyboard', 'Shortcuts', '']] },
};
const scopeTag = (s) => `<span class="tag" title="${s === 'app' ? 'Every project on this computer' : 'Only ' + S.project}">${ic(s === 'app' ? 'laptop' : 'folder')}<span class="sr">${s === 'app' ? 'Whole app' : 'This project'}</span></span>`;
function manage() {
  const { p, t, id } = S.manage, g = MG[p], tab = g.tabs.find((x) => x[0] === t), d = id && S.defs.find((x) => x.id === id);
  const add = tab[3] && !id ? size === 'phone' ? ib('plus', tab[3], 'add', t, 'go') : tb(ic('plus') + tab[3], 'add', t, 'pri') : '';
  const scope = ['skills', 'commands', 'memory', 'integrations', 'mcp', 'vars'].includes(t) ? `<div class="seg" role="group" aria-label="Show">${[['', 'layers', 'All'], ['app', 'laptop', 'Whole app'], ['project', 'folder', S.project + ' only']].map(([v, i, l]) => `<button type="button" aria-label="${l}" title="${l}" aria-pressed="${(S.manage.scope || '') === v}" ${at('scope', v)}>${ic(i)}</button>`).join('')}</div>` : '';
  if (d) return `<header class="head">${ib('arrow-left', 'Back to agents', 'agentBack')}<h1>${esc(d.n)}</h1>${tb('Save', 'agentSave', id, 'pri', S.edit ? '' : 'disabled')}${ib('ellipsis', 'More', 'defMenu', id, '', 'aria-haspopup="menu"')}${ib('x', 'Close', 'manage', p)}</header><div class="list" data-s="mg-form">${agentForm(d)}</div>`;
  const body = { agents: agentList, prov: provList, vars: varList, look, alerts, keys }[t];
  return `<header class="head"><h1>${ic(g.i)}${g.n}</h1>${scope}${add}${ib('x', 'Close', 'manage', p)}</header><div class="sub" role="tablist" aria-label="${g.n}">${g.tabs.map(([k, i, l]) => `<button type="button" role="tab" aria-selected="${k === t}" tabindex="${k === t ? 0 : -1}" ${at('manageTab', p + '|' + k)}>${ic(i)}${l}</button>`).join('')}</div><div class="list" role="tabpanel" data-s="mg-${t}">${body ? body() : listOf(t)}</div>`;
}
const agentList = () => `<ul>${S.defs.map((d) => { const p = provOf(d.prov); return `<li class="li" data-ctx="def:${d.id}">${ic(d.id === 'ma' ? 'crown' : 'bot')}<button type="button" class="open" ${at('def', d.id)}><b>${esc(d.n)}</b><span class="el">${esc(d.role)}</span></button>${p.st !== 'ok' ? st(p.st === 'sign' ? 'sign' : 'fail', p.n + (p.st === 'sign' ? ': sign-in needed' : ': not ready')) : ''}<span class="tag used">${ic('cpu')}${p.n} ${d.model}</span><span class="tag used" title="Effort">${ic('gauge')}${d.effort}</span><span class="tag" style="width:16px" title="${d.par ? 'Can run in parallel' : 'One at a time'}">${d.par ? ic('git-fork') + '<span class="sr">Can run in parallel</span>' : '<span class="sr">One at a time</span>'}</span>${ib('ellipsis', 'More for ' + d.n, 'defMenu', d.id, '', 'aria-haspopup="menu"')}</li>`; }).join('')}</ul>`;
function agentForm(d) {
  const e = S.edit || d, p = provOf(e.prov), seg = (k, xs) => `<div class="seg" role="group" aria-label="${k}">${xs.map((x) => `<button type="button" aria-pressed="${e.effort === x}" ${at('eff', x)}>${x}</button>`).join('')}</div>`;
  return `<div class="form"><div class="two2"><div class="f"><label for="f-n">Name</label><input class="in" type="text" id="f-n" data-ef="n" value="${esc(e.n)}" ${d.id === 'ma' ? 'disabled' : ''}></div><div class="f"><label for="f-role">Role</label><input class="in" type="text" id="f-role" data-ef="role" value="${esc(e.role)}"></div>
  <div class="f"><label for="f-prov">Provider</label><select class="in" id="f-prov" data-ef="prov">${S.prov.filter((x) => x.st !== 'none' || x.id === e.prov).map((x) => `<option value="${x.id}" ${x.id === e.prov ? 'selected' : ''}>${x.n}${x.st === 'ok' ? '' : x.st === 'sign' ? ' (sign-in needed)' : ' (not running)'}</option>`).join('')}</select></div>
  <div class="f"><label for="f-model">Model</label><select class="in" id="f-model" data-ef="model">${p.models.map((x) => `<option ${x === e.model ? 'selected' : ''}>${x}</option>`).join('')}</select></div></div>
  ${p.st === 'sign' ? `<div class="row" style="color:var(--ask)">${ic('log-in')}<span class="grow">${p.n} is signed out</span>${tb('Sign in', 'signin', p.id, 'sm')}</div>` : ''}
  <div class="f"><span class="lb">Effort</span>${seg('Effort', ['Low', 'Medium', 'High'])}</div>
  <div class="row"><span class="b grow" id="l-par">Can run in parallel</span><button type="button" class="sw" role="switch" aria-labelledby="l-par" aria-checked="${e.par}" ${at('par')}><i></i></button></div>
  <div class="f"><label for="f-text">Instructions</label><textarea class="in" id="f-text" data-ef="text" rows="6">${esc(e.text)}</textarea></div></div>`;
}
const PS = { ok: ['ok', 'Ready'], sign: ['sign', 'Sign-in needed'], wait: ['run', 'Waiting for your browser'], off: ['stop', 'Not running'], boot: ['run', 'Starting'], none: ['idle', 'Not found'] };
const provRows = (ps) => `<ul>${ps.map((p) => `<li class="li">${p.st === 'none' ? `<span class="mute">${ic(p.local ? 'laptop' : 'cpu')}</span>` : st(PS[p.st][0], PS[p.st][1])}<div class="open"><b>${p.n}</b><span class="el">${p.st === 'ok' ? p.sub || 'Ready' : PS[p.st][1]}</span></div>${p.st === 'sign' ? tb('Sign in', 'signin', p.id) : p.st === 'off' ? tb('Start', 'startP', p.id) : p.st === 'none' ? tb('Install', 'install', p.id) : p.st === 'ok' ? ib('refresh-cw', 'Check ' + p.n + ' again', 'recheck', p.id) : ''}</li>`).join('')}</ul>`;
function provList() {
  const g = (l, f) => { const x = S.prov.filter((p) => f(p) && p.n.toLowerCase().includes((S.pf || '').toLowerCase())); return x.length ? `<h2 class="grp">${l}<span class="num">${x.length}</span></h2>${provRows(x)}` : ''; };
  return `<div class="filt" style="border:0;padding-bottom:0"><input class="in find" style="margin:0;flex:1" type="search" id="pf" aria-label="Find a provider" placeholder="Find a provider" value="${esc(S.pf || '')}">${ib('refresh-cw', 'Check all again', 'recheck', null, 'box')}</div>` + (g('Needs you', (p) => ['sign', 'wait', 'off', 'boot'].includes(p.st)) + g('Ready', (p) => p.st === 'ok') + g('Not found on this computer', (p) => p.st === 'none') || '<p class="mute" style="padding:16px">No provider matches</p>');
}
const inScope = (x) => !S.manage.scope || x.scope === S.manage.scope;
const varList = () => `<ul>${S.vars.filter(inScope).map((v) => `<li class="li" data-ctx="var:${v.n}">${ic('key-round')}<div class="open"><b class="mono">${v.n}</b><span class="el">${v.used.length ? 'Used by ' + v.used.join(', ') : 'Not used'}</span></div><span class="mute mono used" aria-label="Value hidden">••••••••</span>${scopeTag(v.scope)}${ib('ellipsis', 'More for ' + v.n, 'varMenu', v.n, '', 'aria-haspopup="menu"')}</li>`).join('') || '<li class="li mute">No variables here</li>'}</ul>`;
const listOf = (t) => `<ul>${S.lists[t].map((x, i) => [x, i]).filter(([x]) => inScope(x)).map(([x, i]) => `<li class="li">${x.st ? st(x.st, x.st === 'ok' ? 'Connected' : ST[x.st][1]) : ic(Object.values(MG).flatMap((g) => g.tabs).find((y) => y[0] === t)[1])}<div class="open"><b>${esc(x.n)}</b><span class="el">${esc(x.s)}</span></div>${x.st === 'sign' ? tb('Sign in', 'signItem', t + '|' + i) : x.st === 'fail' ? ib('refresh-cw', 'Try again', 'signItem', t + '|' + i, 'box') : ''}${scopeTag(x.scope)}${x.on != null ? `<button type="button" class="sw" role="switch" aria-label="${esc(x.n)}" aria-checked="${x.on}" ${at('flip', t + '|' + i)}><i></i></button>` : ''}${ib('ellipsis', 'More for ' + x.n, 'itemMenu', t + '|' + i, '', 'aria-haspopup="menu"')}</li>`).join('') || '<li class="li mute">Nothing here</li>'}</ul>`;
const look = () => `<div class="form" style="padding-top:18px"><div class="f"><span class="lb">Theme</span><div class="seg" role="group" aria-label="Theme">${[['', 'sun-moon', 'System'], ['light', 'sun', 'Light'], ['dark', 'moon', 'Dark']].map(([v, i, l]) => `<button type="button" aria-pressed="${UI.theme === v}" ${at('theme', v)}>${ic(i)}${l}</button>`).join('')}</div></div></div>`;
const AL = [['An agent needs an answer', true], ['An agent fails', true], ['A chat finishes', false]];
const alerts = () => `<ul>${AL.map((x, i) => `<li class="li"><span class="grow" id="al${i}">${x[0]}</span><button type="button" class="sw" role="switch" aria-labelledby="al${i}" aria-checked="${x[1]}" ${at('alert', i)}><i></i></button></li>`).join('')}</ul>`;
const KEYS = [['Search and commands', K('K')], ['Next chat that needs you', K('.')], ['Chat list', K('B')], ['Files', K('Shift+E')], ['Terminal', K('J')], ['Save file', K('S')], ['Move between chat and panes', 'F6'], ['Stop this chat', K('Shift+.')], ['Send', 'Enter'], ['New line', 'Shift+Enter'], ['Menu for the focused item', 'Shift+F10'], ['Shortcuts', K('/')]];
const keys = () => `<ul>${KEYS.map(([l, k]) => `<li class="li" style="min-height:44px"><span class="grow">${l}</span><kbd>${k}</kbd></li>`).join('')}</ul>`;

// ---------- whole-screen states
const CMD = 'stationcrew start';
const cmdBox = (c) => `<div class="cmd"><code>${esc(c)}</code>${ib('copy', 'Copy command', 'copy', c)}</div>`;
const down = () => `<main class="down"><div>${ic('unplug').replace('<svg', '<svg style="width:32px;height:32px"')}<h1>stationcrew isn’t running on this computer</h1><div class="f"><div class="row"><span class="b grow">Start it in a terminal</span><div class="seg" role="group" aria-label="Your system">${['Windows', 'macOS', 'Linux'].map((o) => `<button type="button" aria-pressed="${S.os === o}" ${at('os', o)}>${o}</button>`).join('')}</div></div>${cmdBox(CMD)}<p class="mute">${{ Windows: 'Press Win, type “terminal”, then press Enter.', macOS: 'Press ⌘ Space, type “terminal”, then press Return.', Linux: 'Open your terminal app.' }[S.os]}</p></div><div class="row">${tb('Try now', 'tryNow', null, 'pri', S.trying ? 'disabled' : '')}<span class="mute" id="retry">${S.trying ? 'Connecting' : `Trying again in ${S.retry}s`}</span></div><p class="mute">Agents stopped with it. Your chats are saved, and unsaved edits are kept in this window.</p></div></main>`;
const first = () => `<main class="down"><div><h1>Pick a project folder</h1><div class="row wrap">${tb(ic('folder-open') + 'Choose folder', 'folder', 'orderdesk', 'pri')}${tb(ic('git-branch') + 'Clone a repository', 'folder', 'orderdesk')}</div><div><h2 class="grp" style="padding-left:0">Providers on this computer</h2>${provRows(S.prov.slice(0, 4))}</div></div></main>`;

// ---------- menus, popovers, dialogs
const mi = (i, l, a, v, o = {}) => ({ i, l, a, v, ...o });
function openMenu(items, el, xy) { S.pop = null; const r = $('#app').getBoundingClientRect(), b = el && el.getBoundingClientRect(); S.menu = { items, x: ((xy ? xy[0] : b.left) - r.left) / frame.k, y: ((xy ? xy[1] : b.bottom + 4) - r.top) / frame.k }; S.fresh = true; S.back = keyOf(el); }
const keyOf = (el) => (el && el.dataset && el.dataset.a ? `[data-a="${el.dataset.a}"]${el.dataset.v != null ? `[data-v="${CSS.escape(el.dataset.v)}"]` : ''}` : el && el.id ? '#' + CSS.escape(el.id) : '#composer');
function pop(k, el) { S.menu = null; S.pop = S.pop && S.pop.k === k ? null : { k, el: keyOf(el) }; S.fresh = !!S.pop; S.back = keyOf(el); }
const ask = (t, p, yes, a, v, x = '') => { S.menu = S.pop = null; S.dlg = { t, p, yes, a, v, x }; S.fresh = true; };
function palItems() {
  const c = [];
  S.chats.forEach((x) => c.push([ST[cst(x)[0]][0], x.n, 'goChat', x.id, '', 'Chat']));
  c.push(['plus', 'New chat', 'newChat'], ['panel-left', 'Show or hide the chat list', 'drawer', null, K('B')], ['files', 'Files', 'tool', 'file', K('Shift+E')], ['globe', 'Browser', 'tool', 'web'], ['terminal', 'Terminal', 'tool', 'term', K('J')], ['activity', 'Crew', 'tool', 'crew'], ['message-circle-question-mark', 'Next chat that needs you', 'next', null, K('.')], ['circle-stop', 'Stop this chat', 'stopChat', null, K('Shift+.')], ['maximize-2', 'Work full width or beside chat', 'wide']);
  Object.entries(MG).forEach(([p, g]) => g.tabs.forEach(([t, i, l]) => c.push([i, l, 'manageTab', p + '|' + t, '', g.n])));
  Object.keys(S.files).forEach((f) => c.push(['file-code', f, 'openFile', f, '', 'File']));
  return c.filter((x) => (x[1] + ' ' + (x[5] || '')).toLowerCase().includes((S.pal.q || '').toLowerCase()));
}
function layer() {
  let h = '';
  if (S.pop) {
    const c = C();
    h += `<div class="veil clear" ${at('closeLayer')}></div>`;
    if (S.pop.k === 'att') {
      const o = ['ask', 'sign', 'fail', 'run', 'ok', 'idle'], cs = [...S.chats].sort((a, b) => o.indexOf(cst(a)[0]) - o.indexOf(cst(b)[0]));
      h += `<div class="pop" role="dialog" aria-label="All chats" style="width:460px;max-height:70%" data-pop>${cs.map((x, i) => { const [k, n] = cst(x), a = x.agents.find((y) => y.st === k), q = x.agents.find((y) => y.q); return `<div style="padding:12px 14px;display:flex;flex-direction:column;gap:10px;${i ? 'border-top:1px solid var(--line)' : ''}"><div class="row">${st(k)}<b class="b" style="flex:none">${esc(x.n)}</b><span class="mute el grow">${q ? q.n + ' asks' : k === 'run' ? (n > 1 ? n + ' agents working' : esc(a.task)) : k === 'fail' || k === 'sign' ? esc(a.task) : ST[k][1]}</span>${a && k !== 'ok' && k !== 'idle' ? timer(a) : ''}${x.id === S.cur ? '<span class="mute">Open</span>' : ib('arrow-right', 'Open ' + x.n, 'goChat', x.id, '', i ? '' : 'data-af')}</div>${q ? `<div style="padding-left:25px;display:flex;flex-direction:column;gap:10px"><p>${esc(q.q.text)}</p><div class="row wrap">${q.q.opts.map((y, j) => tb(esc(y), 'answer', q.id + '|' + y, j ? '' : 'pri', !i && !j ? 'data-af' : '')).join('')}</div></div>` : ''}</div>`; }).join('')}</div>`;
    } else h += `<div class="pop" role="dialog" aria-label="Provider, model and effort" style="width:330px;padding:14px;display:flex;flex-direction:column;gap:14px" data-pop><div class="f"><label for="m-p">Provider</label><select class="in" id="m-p" data-af data-cm="prov">${S.prov.filter((p) => p.st !== 'none').map((p) => `<option value="${p.id}" ${p.id === c.prov ? 'selected' : ''} ${p.st === 'ok' ? '' : 'disabled'}>${p.n}${p.st === 'ok' ? '' : p.st === 'sign' ? ' (sign-in needed)' : ' (not running)'}</option>`).join('')}</select></div><div class="f"><label for="m-m">Model</label><select class="in" id="m-m" data-cm="model">${provOf(c.prov).models.map((m) => `<option ${m === c.model ? 'selected' : ''}>${m}</option>`).join('')}</select></div><div class="f"><span class="lb">Effort</span><div class="seg" role="group" aria-label="Effort">${['Low', 'Medium', 'High'].map((x) => `<button type="button" aria-pressed="${c.effort === x}" ${at('ceff', x)}>${x}</button>`).join('')}</div></div><p class="mute row">${ic('message-square')}For Master in this chat only</p></div>`;
  }
  if (S.menu) h += `<div class="veil clear" ${at('closeLayer')}></div><div class="pop menu" role="menu" data-menu>${S.menu.items.map((m, i) => (m === '-' ? '<hr>' : `<button type="button" role="menuitem" class="${m.bad ? 'bad' : ''}" ${i ? '' : 'data-af'} ${m.off ? 'disabled style="opacity:.45"' : ''} ${at(m.a, m.v)}>${ic(m.i)}${esc(m.l)}${m.k ? `<kbd>${m.k}</kbd>` : ''}</button>`)).join('')}</div>`;
  if (S.dlg) { const d = S.dlg; h += `<div class="veil" ${at('closeLayer')}></div><form class="dlg" role="dialog" aria-modal="true" aria-labelledby="dt" data-sub="dlg"><h2 id="dt">${esc(d.t)}</h2>${d.p ? `<p>${esc(d.p)}</p>` : ''}${d.x}<div class="row"><button type="button" class="tb" ${at('closeLayer')} ${d.x.includes('data-af') ? '' : 'data-af'}>${d.no || 'Cancel'}</button>${d.alt ? tb(d.alt[0], d.alt[1], d.v) : ''}${d.yes ? `<button type="submit" class="tb ${d.bad ? 'bad' : 'pri'}">${d.yes}</button>` : ''}</div></form>`; }
  if (S.pal) { const it = palItems(); S.pal.i = Math.max(0, Math.min(S.pal.i, it.length - 1)); h += `<div class="veil" ${at('closeLayer')}></div><div class="dlg pal" role="dialog" aria-modal="true" aria-label="Search and commands"><input id="palq" type="text" data-af role="combobox" aria-expanded="true" aria-controls="pall" aria-activedescendant="pi-${S.pal.i}" aria-label="Search and commands" placeholder="Go to a chat, file, tool or setting" autocomplete="off" value="${esc(S.pal.q)}"><ul id="pall" role="listbox" aria-label="Results">${it.map((x, i) => `<li role="option" id="pi-${i}" aria-selected="${i === S.pal.i}" ${at('palGo', i)}>${ic(x[0])}<span class="el">${esc(x[1])}</span>${x[5] ? `<span class="mute">${x[5]}</span>` : ''}${x[4] ? `<kbd>${x[4]}</kbd>` : ''}</li>`).join('') || '<li class="mute">Nothing matches</li>'}</ul></div>`; }
  return h;
}
function place() {
  const m = $('[data-menu]'), p = $('[data-pop]'), clamp = (e, x, y, up) => { const w = e.offsetWidth, h = e.offsetHeight; if (y + h > frame.h - 8) y = up != null ? up - h - 4 : frame.h - h - 8; e.style.left = Math.max(8, Math.min(x, frame.w - w - 8)) + 'px'; e.style.top = Math.max(8, y) + 'px'; };
  if (m) clamp(m, S.menu.x, S.menu.y);
  if (p) { const el = $('#ui').querySelector(S.pop.el); if (el) { const r = $('#app').getBoundingClientRect(), b = el.getBoundingClientRect(), k = frame.k; clamp(p, S.pop.k === 'att' ? (b.right - r.left) / k - p.offsetWidth : (b.left - r.left) / k, (b.bottom - r.top) / k + 6, (b.top - r.top) / k); } }
  const s = $('.pal [aria-selected=true]'); if (s) s.scrollIntoView({ block: 'nearest' });
}
function closeLayer() { const had = S.menu || S.pop || S.dlg || S.pal || S.drawer || S.slash; S.menu = S.pop = S.dlg = S.pal = null; S.drawer = S.slash = false; return had; }
const refocus = () => { const e = S.back && $(S.back); if (e) e.focus(); };
function toast(t, undo, label = 'Undo') {
  const e = document.createElement('div'); e.className = 'toast'; e.setAttribute('role', 'status'); e.innerHTML = `<span>${esc(t)}</span>${undo ? `<button type="button" class="tb">${label}</button>` : ''}<button type="button" class="ib" aria-label="Dismiss" title="Dismiss">${ic('x')}</button>`;
  let left = 8, h = 0; const tick = setInterval(() => { if (!h && !e.contains(document.activeElement) && --left <= 0) end(); }, 1000), end = () => { clearInterval(tick); e.remove(); };
  e.onmouseenter = () => { h = 1; }; e.onmouseleave = () => { h = 0; };
  $$('button', e).forEach((b, i, all) => { b.onclick = (ev) => { ev.stopPropagation(); if (undo && i === 0 && all.length > 1) { undo(); draw(); } end(); }; });
  $('#toasts').append(e); while ($('#toasts').children.length > 3) $('#toasts').firstChild.remove();
}

// ---------- actions
function openTab(t, pi) {
  const c = C(), k = kindOf(t); S.manage = null; S.view = 'work'; S.tree = null;
  for (const p of c.panes) { const j = p.tabs.indexOf(t); if (j >= 0) { p.on = j; return; } }
  const low = k === 'term', home = c.panes.find((p) => p.tabs.some((x) => (kindOf(x) === 'term') === low));
  if (pi != null && c.panes[pi]) { c.panes[pi].tabs.push(t); c.panes[pi].on = c.panes[pi].tabs.length - 1; }
  else if (home) { home.tabs.push(t); home.on = home.tabs.length - 1; }
  else if (c.panes.length < 2) c.panes[low ? 'push' : 'unshift']({ tabs: [t], on: 0 });
  else { c.panes[0].tabs.push(t); c.panes[0].on = c.panes[0].tabs.length - 1; }
}
function closeTab(i, j) { const c = C(), p = c.panes[i]; p.tabs.splice(j, 1); if (p.on >= j && p.on > 0) p.on--; if (!p.tabs.length) c.panes.splice(i, 1); if (!c.panes.length) { S.view = 'chat'; S.wide = false; } S.tree = null; }
A.tool = (k) => {
  const c = C();
  if (visible(k)) { for (let i = c.panes.length - 1; i >= 0; i--) { const p = c.panes[i]; if (kindOf(p.tabs[p.on]) === k) { c.stash[k] = p.tabs.filter((t) => kindOf(t) === k); p.tabs = p.tabs.filter((t) => kindOf(t) !== k); p.on = 0; if (!p.tabs.length) c.panes.splice(i, 1); } } if (!c.panes.length) { S.view = 'chat'; S.wide = false; } return; }
  const has = c.panes.flatMap((p) => p.tabs).find((t) => kindOf(t) === k), names = Object.keys(S.files);
  if (has) return openTab(has);
  const st0 = c.stash[k]; delete c.stash[k];
  const d = { file: ['file:' + (names[0] || '')], web: ['web:orders'], term: ['term:dev'], crew: ['crew'] }[k];
  (st0 && st0.length ? [...st0].reverse() : d).forEach((t) => openTab(t));
};
A.toChat = () => { S.view = 'chat'; if (!narrow()) S.wide = false; };
A.wide = () => { S.wide = !S.wide; };
A.goChat = (id) => { closeLayer(); S.cur = id; S.manage = null; S.view = 'chat'; S.filter = S.find = ''; S.back = '#composer'; };
A.newChat = () => { closeLayer(); let c = S.chats.find((x) => !x.msgs.length); if (!c) { c = chat('n' + ++uid, 'New chat', [], []); S.chats.unshift(c); } A.goChat(c.id); S.want = '#composer'; };
A.next = () => { closeLayer(); const need = S.chats.filter((c) => ['ask', 'sign', 'fail'].includes(cst(c)[0])); if (!need.length) return say('No chat needs you'); const i = need.findIndex((c) => c.id === S.cur); A.goChat(need[(i + 1) % need.length].id); S.want = '.card .tb'; };
A.drawer = () => { if (floats()) S.drawer = !S.drawer; else { UI.list = !UI.list; S.drawer = false; } };
A.att = (v, el) => pop('att', el); A.model = (v, el) => pop('model', el);
A.closeLayer = () => { closeLayer(); refocus(); };
A.palette = (v, el) => { closeLayer(); S.pal = { q: '', i: 0 }; S.fresh = true; S.back = keyOf(el); };
A.palGo = (i) => { const x = palItems()[i]; if (!x) return; closeLayer(); A[x[2]](x[3], document.body); };
A.filter = (v) => { S.filter = v; };
A.answer = (v) => { const i = v.indexOf('|'); reply(v.slice(0, i), v.slice(i + 1)); };
function reply(id, text) {
  const a = findA(id), q = a.q, c = chatOf(id); a.q = null; a.said = text; a.st = 'run'; a.log.push('You answered: ' + text); S.reply = null; closeLayer(); S.want = '#composer'; say(`Answer sent to ${a.n}`);
  if (c.id !== S.cur) toast(`Answer sent to ${a.n} in ${c.n}`, () => { a.q = q; a.st = 'ask'; });
  later(7000, () => { if (a.st !== 'run') return; a.st = 'ok'; a.task = 'Finished'; c.msgs.push({ k: 'ai', t: `${a.n} finished. Your choice was applied: ${text}.` }); say(`${a.n} finished in ${c.n}`); });
}
A.reply = (id) => { S.reply = id || null; S.want = id ? '#reply' : '.card .tb'; };
A.replyGo = (id) => { const v = $('#reply').value.trim(); if (v) reply(id, v); };
A.retry = (id) => { const a = findA(id); a.st = 'run'; a.task = 'Running on port 5433'; a.t = 0; S.want = '#composer'; later(6000, () => { if (a.st !== 'run') return; a.st = 'ok'; a.task = '12 tests pass'; chatOf(id).msgs.push({ k: 'ai', t: 'Tester used port 5433 instead. All 12 tests pass.' }); say('Tester finished'); }); };
A.handover = (id, el) => openMenu(S.defs.filter((d) => d.id !== 'ma' && d.n !== findA(id).n).slice(0, 5).map((d) => mi('bot', d.n, 'handTo', id + '|' + d.n)), el);
A.handTo = (v) => { const [id, n] = v.split('|'), a = findA(id); closeLayer(); a.n = n; a.st = 'run'; a.t = 0; a.task = 'Picking up the tests'; };
A.swap = (id) => { const a = findA(id); a.st = 'run'; a.task = 'Going on with Claude Code'; toast('Tester uses Claude Code in this chat', () => { a.st = 'sign'; a.task = 'Paused: Codex is signed out'; }); };
A.signin = (id) => { const p = provOf(id); p.st = 'wait'; say('Finish signing in in your browser'); later(2500, () => { p.st = 'ok'; p.sub = 'Signed in'; allAgents().filter((a) => a.st === 'sign').forEach((a) => { a.st = 'run'; a.task = 'Running the tests'; }); say(p.n + ' is ready'); toast(p.n + ' is ready'); }); };
A.startP = (id) => { const p = provOf(id); p.st = 'boot'; later(2000, () => { p.st = 'ok'; p.sub = 'Running on this computer'; say(p.n + ' is running'); }); };
A.install = (id) => { const p = provOf(id); S.dlg = { t: `Install ${p.n}`, p: '', yes: 'Check again', a: 'recheckGo', v: id, no: 'Close', x: p.cmd ? `<p>Run this in a terminal:</p>${cmdBox(p.cmd)}` : `<p>Follow the steps on the ${esc(p.n)} website, then check again.</p>` }; S.fresh = true; };
A.recheckGo = (id) => { const p = provOf(id); closeLayer(); p.st = 'boot'; later(1200, () => { p.st = S.sit === 'noprov' ? 'ok' : 'none'; p.sub = 'Signed in'; toast(p.st === 'ok' ? `${p.n} found` : `${p.n} not found yet`); }); };
A.recheck = () => { say('Checking providers'); later(700, () => toast('Providers checked')); };
A.stopChat = () => { closeLayer(); const as = C().agents.filter((a) => ['run', 'ask'].includes(a.st)); if (!as.length) return; const was = as.map((a) => [a, a.st, a.task, a.q]); as.forEach((a) => { a.st = 'stop'; a.task = 'Stopped by you'; a.q = null; }); toast(`Stopped ${as.length} agent${as.length > 1 ? 's' : ''}`, () => was.forEach(([a, s, t, q]) => { a.st = s; a.task = t; a.q = q; }), 'Resume'); S.want = '#composer'; };
A.stopA = (id) => { closeLayer(); const a = findA(id), w = [a.st, a.task, a.q]; a.st = 'stop'; a.task = 'Stopped by you'; a.q = null; toast(`Stopped ${a.n}`, () => { [a.st, a.task, a.q] = w; }, 'Resume'); };
A.openRun = (id) => { closeLayer(); const c = chatOf(id); if (c.id !== S.cur) A.goChat(c.id); openTab('run:' + id); };
A.openFile = (f) => { closeLayer(); const c = C(), p = c.panes.find((x) => x.tabs.includes('file:')); if (p) p.tabs.splice(p.tabs.indexOf('file:'), 1, 'file:' + f); openTab('file:' + f); };
A.tab = (v) => { const [i, j] = v.split(':').map(Number); C().panes[i].on = j; S.tree = null; };
A.closeTab = (v) => { closeLayer(); const [i, j] = v.split(':').map(Number), t = C().panes[i].tabs[j], f = S.files[t.slice(5)]; if (kindOf(t) === 'file' && dirty(f)) { S.dlg = { t: `Save ${t.split('/').pop()}?`, p: 'Your changes will be lost if you don’t save them.', yes: 'Save', a: 'saveClose', v, alt: ['Don’t save', 'dropClose'], x: '' }; S.fresh = true; S.back = '#composer'; return; } closeTab(i, j); };
A.saveClose = (v) => { const [i, j] = v.split(':').map(Number), f = S.files[C().panes[i].tabs[j].slice(5)]; f.saved = f.text; closeLayer(); closeTab(i, j); };
A.dropClose = (v) => { const [i, j] = v.split(':').map(Number), f = S.files[C().panes[i].tabs[j].slice(5)], was = f.text; f.text = f.saved; closeLayer(); closeTab(i, j); toast('Changes discarded', () => { f.text = was; }); };
A.split = (i) => { closeLayer(); const c = C(), p = c.panes[i], t = p.tabs.splice(p.on, 1)[0]; p.on = 0; c.panes.push({ tabs: [t], on: 0 }); };
A.join = () => { closeLayer(); const c = C(), b = c.panes.pop(); c.panes[0].tabs.push(...b.tabs); };
A.closePane = (i) => { closeLayer(); const c = C(), p = c.panes.splice(i, 1)[0]; if (!c.panes.length) { S.view = 'chat'; S.wide = false; } toast('Pane closed', () => { c.panes.splice(i, 0, p); S.view = 'work'; }); };
A.paneMenu = (i, el) => { const n = C().panes.length, p = C().panes[i]; openMenu([mi('rows-2', 'Move tab to a lower pane', 'split', i, { off: n > 1 || p.tabs.length < 2 }), mi('square', 'Join panes', 'join', null, { off: n < 2 }), mi('x', 'Close pane', 'closePane', i)], el); };
A.tree = (i) => { S.tree = S.tree === +i ? null : +i; };
A.newTerm = (i) => { const id = 't' + ++uid; S.terms[id] = { n: 'terminal ' + (Object.keys(S.terms).length + 1), by: null, lines: [] }; openTab('term:' + id, +i); S.want = `#tin-${id}`; };
A.takeTerm = (v) => { const t = S.terms[v]; t.was = t.by; t.by = null; t.lines.push('^C'); S.want = `#tin-${v}`; say('You are typing. ' + t.was + ' is waiting.'); };
A.backTerm = (v) => { const t = S.terms[v]; t.by = t.was; t.was = null; };
A.takeWeb = () => { S.web.by = null; say('You are using the page. Tester is waiting.'); }; A.backWeb = () => { S.web.by = 'Tester'; };
A.webDl = () => { const n = ORDERS.filter((o) => S.web.f === 'All' || o[4] === S.web.f).length; S.web.note = `orders.csv ready, ${n} row${n > 1 ? 's' : ''}`; };
A.webRe = () => { S.web.note = ''; S.web.f = 'All'; }; A.webNo = () => {};
A.undoCh = (v) => { const f = S.files[v], w = { ...f }; f.text = f.saved = f.base; f.by = null; toast('Change undone', () => Object.assign(f, w)); };
A.accept = (v) => { const f = S.files[v], by = f.by; f.by = null; toast('Change accepted', () => { f.by = by; }); };
A.discard = (v) => { const f = S.files[v], w = f.text; f.text = f.saved; toast('Changes discarded', () => { f.text = w; }); };
A.saveFile = (v) => { const f = S.files[v]; f.saved = f.text; say('Saved'); };
A.cmp = () => { S.cmp = !S.cmp; };
A.mine = (v) => { const f = S.files[v], w = { ...f }; f.saved = f.theirs; delete f.theirs; S.cmp = 0; toast('Kept your version', () => Object.assign(f, w)); };
A.theirs = (v) => { const f = S.files[v], w = { ...f }; f.base = f.saved; f.text = f.saved = f.theirs; f.by = 'Implementer'; delete f.theirs; S.cmp = 0; toast('Using Implementer’s version', () => { Object.assign(f, w); f.by = w.by; }); };
A.seed = (t) => { C().draft = t; S.want = '#composer'; };
A.attach = () => toast('File picker opens here');
A.slashOpen = () => { S.slash = !S.slash; }; A.slash = (n) => { C().draft = n + ' '; S.slash = false; S.want = '#composer'; };
A.ceff = (x) => { C().effort = x; };
A.manage = (p) => { closeLayer(); const same = S.manage && S.manage.p === p; if (same) { S.manage = null; if (!C().panes.length) S.view = 'chat'; } else { S.manage = { p, t: MG[p].tabs[0][0] }; S.view = 'work'; } S.edit = null; };
A.manageTab = (v) => { closeLayer(); const [p, t] = v.split('|'); S.manage = { p, t }; S.view = 'work'; S.edit = null; S.pf = ''; };
A.scope = (v) => { S.manage.scope = v; };
A.def = (id) => { closeLayer(); S.manage = { p: 'team', t: 'agents', id }; S.edit = null; S.view = 'work'; };
A.agentBack = () => { if (S.edit) { ask('Leave without saving?', 'Your changes to this agent will be lost.', 'Leave', 'agentLeave'); S.back = '#f-n'; } else S.manage.id = null; };
A.agentLeave = () => { closeLayer(); S.edit = null; S.manage.id = null; };
const editing = () => S.edit || (S.edit = { ...S.defs.find((d) => d.id === S.manage.id) });
A.eff = (x) => { editing().effort = x; }; A.par = () => { const e = editing(); e.par = !e.par; };
A.agentSave = (id) => { const d = S.defs.find((x) => x.id === id), w = { ...d }; Object.assign(d, S.edit); S.edit = null; toast('Saved', () => Object.assign(d, w)); };
A.defMenu = (id, el) => openMenu([mi('pencil', 'Edit', 'def', id), mi('copy', 'Duplicate', 'defCopy', id), '-', mi('trash-2', 'Delete agent', 'defDel', id, { bad: 1, off: id === 'ma' })], el);
A.defCopy = (id) => { closeLayer(); const d = S.defs.find((x) => x.id === id), n = { ...d, id: 'd' + ++uid, n: d.n + ' copy' }; S.defs.push(n); S.manage = { p: 'team', t: 'agents', id: n.id }; };
A.defDel = (id) => { closeLayer(); const i = S.defs.findIndex((x) => x.id === id), d = S.defs.splice(i, 1)[0]; S.manage.id = null; S.edit = null; toast(`Deleted ${d.n}`, () => S.defs.splice(i, 0, d)); };
A.add = (t) => {
  if (t === 'agents') { const d = agent('d' + ++uid, 'New agent', '', 'cc', 'Sonnet', 'Medium', true, ''); S.defs.push(d); S.manage.id = d.id; S.want = '#f-n'; return; }
  if (t === 'vars') return varDlg();
  const l = { skills: 'Skill folder or link', commands: 'Command', memory: 'What should the team remember?', integrations: 'Service', mcp: 'Command or address' }[t];
  S.dlg = { t: MG[S.manage.p].tabs.find((x) => x[0] === t)[3], yes: 'Add', a: 'addGo', v: t, x: `<div class="f"><label for="d-n">${l}</label><input class="in" type="text" id="d-n" data-af required></div>` }; S.fresh = true; S.back = `[data-a="add"]`;
};
A.addGo = (t) => { const n = $('#d-n').value.trim(); if (!n) return; closeLayer(); S.lists[t].unshift({ n, s: 'Added by you', scope: 'project', ...(t === 'mcp' ? { st: 'ok', on: true } : t === 'integrations' ? { st: 'sign', s: 'Signed out' } : {}) }); };
A.flip = (v) => { const [t, i] = v.split('|'), x = S.lists[t][i]; x.on = !x.on; };
A.signItem = (v) => { const [t, i] = v.split('|'), x = S.lists[t][i]; later(1200, () => { x.st = 'ok'; x.s = t === 'mcp' ? '9 tools, all agents' : 'Signed in as demo-user'; say(x.n + ' connected'); }); say('Connecting'); };
A.itemMenu = (v, el) => { const [t, i] = v.split('|'), x = S.lists[t][i]; openMenu([mi(x.scope === 'app' ? 'folder' : 'laptop', x.scope === 'app' ? 'Use only in ' + S.project : 'Use in the whole app', 'itemScope', v), '-', mi('trash-2', t === 'integrations' || t === 'mcp' ? 'Remove' : 'Delete', 'itemDel', v, { bad: 1 })], el); };
A.itemScope = (v) => { closeLayer(); const [t, i] = v.split('|'), x = S.lists[t][i]; x.scope = x.scope === 'app' ? 'project' : 'app'; };
A.itemDel = (v) => { closeLayer(); const [t, i] = v.split('|'), x = S.lists[t].splice(i, 1)[0]; toast(`Deleted ${x.n}`, () => S.lists[t].splice(i, 0, x)); };
function varDlg(n) {
  S.menu = null; S.dlg = { t: n ? `Replace ${n}` : 'Add variable', yes: 'Save', a: 'varGo', v: n || '', x: `${n ? '' : '<div class="f"><label for="v-n">Name</label><input class="in mono" type="text" id="v-n" data-af required pattern="[A-Za-z_][A-Za-z0-9_]*" autocomplete="off" spellcheck="false" title="Letters, numbers and _"></div>'}<div class="f"><label for="v-v">${n ? 'New value' : 'Value'}</label><input class="in mono" type="password" id="v-v" ${n ? 'data-af' : ''} required autocomplete="new-password" aria-describedby="v-h"><p class="mute" id="v-h">You can’t view it after saving, only replace it.</p></div>${n ? '' : `<div class="f"><label for="v-s">Available in</label><select class="in" id="v-s"><option value="project">${S.project}</option><option value="app">Whole app</option></select></div>`}` };
  S.fresh = true; S.back = n ? `[data-a="varMenu"][data-v="${n}"]` : '[data-a="add"]';
}
A.varGo = (n) => { if (!n) { const name = $('#v-n').value.trim(); if (S.vars.some((v) => v.n === name)) { $('#v-n').setCustomValidity('This name already exists'); $('#v-n').reportValidity(); $('#v-n').oninput = (e) => e.target.setCustomValidity(''); return 'keep'; } S.vars.unshift({ n: name, scope: $('#v-s').value, used: [] }); } closeLayer(); toast(n ? `Replaced ${n}` : 'Variable saved'); };
A.varMenu = (n, el) => openMenu([mi('refresh-ccw-dot', 'Replace value', 'varRep', n), mi('copy', 'Copy name', 'copy', n), '-', mi('trash-2', 'Delete variable', 'varDel', n, { bad: 1 })], el);
A.varRep = (n) => varDlg(n);
A.varDel = (n) => { const v = S.vars.find((x) => x.n === n); ask(`Delete ${n}?`, (v.used.length ? `Used by ${v.used.join(' and ')}. ${v.used.length > 1 ? 'They' : 'It'} will stop getting this value. ` : '') + 'The value can’t be recovered.', 'Delete variable', 'varDelGo', n); S.dlg.bad = 1; };
A.varDelGo = (n) => { closeLayer(); S.vars = S.vars.filter((x) => x.n !== n); say(n + ' deleted'); };
A.copy = (t) => { const was = S.menu; if (was) closeLayer(); (navigator.clipboard ? navigator.clipboard.writeText(t) : Promise.reject()).then(() => toast('Copied'), () => toast('Select the text to copy it')); };
A.projMenu = (v, el) => openMenu([mi('folder', S.project, 'closeLayer'), mi('folder-open', 'Open another folder', 'projOpen')], el);
A.projOpen = () => { closeLayer(); toast('Folder picker opens here'); };
A.chatMenu = (id, el, e) => openMenu([mi('pencil', 'Rename', 'ren', id), mi('circle-stop', 'Stop', 'stopChat', null, { off: id !== S.cur || cst(S.chats.find((c) => c.id === id))[0] !== 'run', k: K('Shift+.') }), '-', mi('trash-2', 'Delete chat', 'chatDel', id, { bad: 1 })], el, e);
A.ren = (id) => { S.menu = null; S.dlg = { t: 'Rename chat', yes: 'Rename', a: 'renGo', v: id, x: `<div class="f"><label for="d-n">Name</label><input class="in" type="text" id="d-n" data-af required value="${esc(S.chats.find((c) => c.id === id).n)}"></div>` }; S.fresh = true; };
A.renGo = (id) => { S.chats.find((c) => c.id === id).n = $('#d-n').value.trim(); closeLayer(); };
A.chatDel = (id) => { closeLayer(); const i = S.chats.findIndex((c) => c.id === id), c = S.chats.splice(i, 1)[0]; if (!S.chats.length) S.chats.push(chat('n' + ++uid, 'New chat', [], [])); if (S.cur === id) A.goChat(S.chats[0].id); toast(`Deleted ${c.n}`, () => { S.chats.splice(i, 0, c); S.cur = id; }); };
A.agentMenu = (id, el, e) => { const a = findA(id); openMenu([mi('scroll-text', 'Open full run', 'openRun', id), mi('pencil', 'Edit agent', 'defByName', a.n), mi('circle-stop', 'Stop', 'stopA', id, { off: !['run', 'ask'].includes(a.st) })], el, e); };
A.defByName = (n) => { const d = S.defs.find((x) => x.n === n) || S.defs[0]; A.def(d.id); };
A.alert = (i) => { AL[i][1] = !AL[i][1]; }; A.theme = (v) => { UI.theme = v; };
A.os = (o) => { S.os = o; }; A.folder = () => { S.project = 'orderdesk'; S.want = '#composer'; };
A.tryNow = () => { S.trying = 1; later(1400, () => { load('one'); say('Connected'); toast('stationcrew is running'); }); };
A.sit = (v) => { load(v); fit(); }; A.size = (v) => { UI.size = v; fit(); };

// ---------- prototype bar
function proto() {
  $('#proto').innerHTML = `<label for="sit">Prototype</label><select id="sit">${SITS.map(([k, l]) => `<option value="${k}" ${k === S.sit ? 'selected' : ''}>${l}</option>`).join('')}</select>${[['fit', 'maximize', 'Fit window'], ['1440', 'monitor', '1440'], ['1024', 'tablet', '1024'], ['390', 'smartphone', '390']].map(([v, i, l]) => `<button type="button" aria-label="${l}" title="${l}" aria-pressed="${UI.size === v}" ${at('size', v)}>${ic(i)}${v === 'fit' ? '' : l}</button>`).join('')}<button type="button" aria-label="Light or dark" title="Light or dark" ${at('themeFlip')}>${ic('sun-moon')}</button>`;
}
A.themeFlip = () => { const d = getComputedStyle(document.documentElement).colorScheme; const dark = UI.theme ? UI.theme === 'dark' : matchMedia('(prefers-color-scheme:dark)').matches && d !== 'light'; UI.theme = dark ? 'light' : 'dark'; };

// ---------- events
function act(a, v, el, e) { S.want = null; const r = A[a](v, el, e); if (r === 'keep') return; draw(); if (S.want) { const n = $(S.want); if (n) { n.focus(); if (n.id === 'composer') n.setSelectionRange(n.value.length, n.value.length); } S.want = null; } }
function grow() { const t = $('#composer'); if (t) { t.style.height = 'auto'; t.style.height = Math.min(160, t.scrollHeight) + 'px'; } }
document.addEventListener('click', (e) => { const b = e.target.closest('[data-a]'); if (b && !b.disabled) act(b.dataset.a, b.dataset.v, b); });
document.addEventListener('submit', (e) => {
  e.preventDefault(); const k = e.target.dataset.sub;
  if (k === 'send') return send(); if (k === 'reply') return act('replyGo', e.target.dataset.v);
  if (k === 'dlg') return act(S.dlg.a, S.dlg.v);
});
function send() {
  const c = C(), t = c.draft.trim(); if (!t) return; c.draft = ''; S.slash = false; if (c.n === 'New chat') c.n = t.slice(0, 28);
  c.msgs.push({ k: 'me', t }); const a = ag('Researcher', 'run', 'Reading the project', 0); c.agents.unshift(a); c.msgs.push({ k: 'runs', ids: [a.id] }); draw(); $('#composer').focus();
  const l = $('.log'); if (l) l.scrollTop = l.scrollHeight;
  later(3500, () => { if (a.st !== 'run') return; a.st = 'ok'; a.task = 'Done'; c.msgs.push({ k: 'ai', t: 'This is a prototype, so no agent read that. In the app, Master’s reply appears here.' }); say('New reply in ' + c.n); });
}
document.addEventListener('input', (e) => {
  const t = e.target, d = t.dataset;
  if (t.id === 'composer') { C().draft = t.value; const s = t.value === '/'; if (s !== !!S.slash) { S.slash = s; draw(); } grow(); save(); }
  else if (d.ed) { S.files[d.ed].text = t.value; draw(); }
  else if (t.id === 'find') { S.find = t.value; draw(); } else if (t.id === 'cf') { S.cf = t.value; draw(); } else if (t.id === 'pf') { S.pf = t.value; draw(); }
  else if (t.id === 'palq') { S.pal.q = t.value; S.pal.i = 0; draw(); }
  else if (d.ef && t.tagName !== 'SELECT') { const was = !!S.edit; editing()[d.ef] = t.value; if (!was) draw(); }
});
document.addEventListener('change', (e) => {
  const t = e.target, d = t.dataset;
  if (t.id === 'sit') act('sit', t.value); else if (t.id === 'wf') { S.web.f = t.value; S.web.note = ''; draw(); }
  else if (d.ef && t.tagName === 'SELECT') { const x = editing(); x[d.ef] = t.value; if (d.ef === 'prov') x.model = provOf(t.value).models[0]; draw(); }
  else if (d.cm) { const c = C(); c[d.cm] = t.value; if (d.cm === 'prov') c.model = provOf(t.value).models[0]; draw(); }
});
document.addEventListener('contextmenu', (e) => {
  const b = e.target.closest('[data-ctx]'); if (!b) return; e.preventDefault();
  const [k, ...r] = b.dataset.ctx.split(':'), v = r.join(':'), bb = b.getBoundingClientRect(), xy = e.clientX || e.clientY ? [e.clientX, e.clientY] : [bb.left + 20, bb.top + 20], el = b.dataset.a ? b : $('[data-a]', b) || b;
  if (k === 'chat') A.chatMenu(v, el, xy); else if (k === 'agent') A.agentMenu(v, el, xy);
  else if (k === 'def') { A.defMenu(v, el); } else if (k === 'var') A.varMenu(v, el);
  else if (k === 'msg') openMenu([mi('copy', 'Copy message', 'copy', C().msgs[v].t)], el, xy);
  else if (k === 'file') openMenu([mi('file-code', 'Open', 'openFile', v), mi('copy', 'Copy path', 'copy', v)], el, xy);
  else if (k === 'tab') { const [i, j] = r; C().panes[i].on = +j; openMenu([mi('rows-2', 'Move to a lower pane', 'split', i, { off: C().panes.length > 1 || C().panes[i].tabs.length < 2 }), mi('x', 'Close tab', 'closeTab', v)], el, xy); }
  draw();
});
document.addEventListener('keydown', (e) => {
  const mod = MAC ? e.metaKey : e.ctrlKey, t = e.target, go = (a, v) => { e.preventDefault(); act(a, v, document.activeElement); };
  if (e.key === 'Escape') { if (S.menu || S.pop || S.dlg || S.pal || S.drawer || S.slash) return go('closeLayer'); if (S.tree != null) { S.tree = null; return draw(); } return; }
  if (S.down || !S.project) return;
  if (S.pal) { const n = palItems().length; if (e.key === 'ArrowDown' || e.key === 'ArrowUp') { e.preventDefault(); S.pal.i = (S.pal.i + (e.key === 'ArrowDown' ? 1 : -1) + n) % n; return draw(); } if (e.key === 'Enter') return go('palGo', S.pal.i); if (e.key === 'Tab') return e.preventDefault(); }
  if (e.key === 'Tab' && (S.dlg || S.pop || S.menu)) { const f = $$('#layer .pop button:not(:disabled),#layer .pop select,#layer .dlg button:not(:disabled),#layer .dlg input,#layer .dlg select'); if (f.length) { const i = f.indexOf(document.activeElement), n = i + (e.shiftKey ? -1 : 1); if (n < 0 || n >= f.length || i < 0) { e.preventDefault(); f[(n + f.length) % f.length].focus(); } } return; }
  if (S.menu && ['ArrowDown', 'ArrowUp', 'Home', 'End'].includes(e.key)) { e.preventDefault(); const f = $$('[data-menu] button:not(:disabled)'), i = f.indexOf(document.activeElement); return f[e.key === 'Home' ? 0 : e.key === 'End' ? f.length - 1 : (i + (e.key === 'ArrowDown' ? 1 : -1) + f.length) % f.length].focus(); }
  if (mod && !S.dlg && !(t.dataset && t.dataset.tin && !MAC && !e.shiftKey)) { // a focused terminal keeps Ctrl+key for the shell
    const k = e.key.toLowerCase();
    if (k === 'k') return go('palette'); if (k === 'b') return go('drawer'); if (k === 'e' && e.shiftKey) return go('tool', 'file'); if (k === 'j') return go('tool', 'term'); if (k === '/') return go('manageTab', 'set|keys');
    if (e.code === 'Period') return go(e.shiftKey ? 'stopChat' : 'next');
    if (k === 's') { e.preventDefault(); const id = t.dataset.ed || (C().panes.map((p) => p.tabs[p.on]).find((x) => kindOf(x) === 'file') || '').slice(5); if (S.files[id] && !S.files[id].theirs) act('saveFile', id); return; }
  }
  if (e.key === 'F6') { e.preventDefault(); const z = ['#composer', ...(showWork() ? (S.manage ? ['.work [role=tab][aria-selected=true]'] : C().panes.map((_, i) => `[data-pane="${i}"] [aria-selected=true]`)) : []), '.chats [aria-current=true]'].map((q) => $(q)).filter((x) => x && x.offsetParent); const i = z.findIndex((x) => x === t || (x.closest('.pane,.chat,.chats,.work') || x).contains(t)); return z[(i + (e.shiftKey ? -1 : 1) + z.length) % z.length].focus(); }
  if (t.role === 'tab' || (t.getAttribute && t.getAttribute('role') === 'tab')) { if (e.key === 'ArrowRight' || e.key === 'ArrowLeft') { const f = $$('[role=tab]', t.closest('[role=tablist]')), n = f[(f.indexOf(t) + (e.key === 'ArrowRight' ? 1 : -1) + f.length) % f.length]; e.preventDefault(); const v = n.dataset.v; act(n.dataset.a, v); const m = $(`[role=tab][data-v="${CSS.escape(v)}"]`); if (m) m.focus(); } else if (e.key === 'Delete' && t.dataset.a === 'tab') go('closeTab', t.dataset.v); return; }
  if (t.id === 'composer' && e.key === 'Enter' && !e.shiftKey && !e.isComposing) { e.preventDefault(); return send(); }
  if (t.dataset && t.dataset.tin && e.key === 'Enter') { const x = S.terms[t.dataset.tin], c = t.value.trim(); x.lines.push('$ ' + c); if (c === 'clear') x.lines = []; else if (c === 'ls') x.lines.push('docs  package.json  src  tests'); else if (/^npm (run )?test/.test(c)) x.lines.push(' PASS  12 tests'); else if (c) x.lines.push(`${c.split(' ')[0]}: this prototype runs only ls, npm test and clear`); draw(); const n = $('#' + CSS.escape(t.id)); if (n) { n.value = ''; n.focus(); } return; }
  if (t.dataset && t.dataset.drag) { const v = t.dataset.drag === 'v', d = { ArrowLeft: v ? -20 : 0, ArrowRight: v ? 20 : 0, ArrowUp: v ? 0 : 20, ArrowDown: v ? 0 : -20 }[e.key]; if (d) { e.preventDefault(); resize(v ? 'cw' : 'sh', UI[v ? 'cw' : 'sh'] + d); draw(); } }
});
function resize(k, v) { UI[k] = Math.round(k === 'cw' ? Math.max(400, Math.min(v, maxChat())) : Math.max(120, Math.min(v, frame.h - 260))); $('#app').style.setProperty(k === 'cw' ? '--cw' : '--sh', UI[k] + 'px'); }
document.addEventListener('pointerdown', (e) => {
  const g = e.target.closest('[data-drag]'); if (!g) return; e.preventDefault(); g.setPointerCapture(e.pointerId); const v = g.dataset.drag === 'v', k = v ? 'cw' : 'sh', s = v ? e.clientX : e.clientY, w = v ? parseFloat(getComputedStyle($('#app')).getPropertyValue('--cw')) : UI.sh;
  g.onpointermove = (m) => resize(k, w + ((v ? m.clientX : m.clientY) - s) / frame.k * (v ? 1 : -1)); g.onpointerup = g.onpointercancel = () => { g.onpointermove = null; draw(); };
});
setInterval(() => {
  allAgents().forEach((a) => { if (a.st === 'run' || a.st === 'ask') { a.t++; $$(`[data-t="${a.id}"]`).forEach((e) => { e.textContent = clock(a.t); }); if (a.q) { a.q.t++; $$(`[data-tq="${a.id}"]`).forEach((e) => { e.textContent = clock(a.q.t); }); } } });
  if (S.down && !S.trying) { S.retry = S.retry > 1 ? S.retry - 1 : 5; const e = $('#retry'); if (e) e.textContent = `Trying again in ${S.retry}s`; }
}, 1000);

// ---------- start: put back what was open last time
{
  const last = store.get('last');
  load(last && SITS.some((s) => s[0] === last.sit) ? last.sit : 'four');
  if (last && last.sit === S.sit) { for (const o of last.chats || []) { const c = S.chats.find((x) => x.id === o.id); if (!c) continue; c.draft = o.draft || ''; const ok = (t) => typeof t === 'string' && (t === 'crew' || kindOf(t) === 'web' || (kindOf(t) === 'file' && (t === 'file:' || S.files[t.slice(5)])) || (kindOf(t) === 'term' && S.terms[t.slice(5)]) || (kindOf(t) === 'run' && findA(t.slice(4)))); c.panes = (o.panes || []).map((p) => ({ tabs: p.tabs.filter(ok), on: 0, w: p.on })).filter((p) => p.tabs.length).map((p) => ({ tabs: p.tabs, on: Math.min(p.w || 0, p.tabs.length - 1) })); } if (S.chats.some((c) => c.id === last.cur)) S.cur = last.cur; S.wide = !!last.wide; }
  fit(); draw();
  const ro = new ResizeObserver(() => { const w = size; fit(); if (w !== size || UI.size === 'fit') draw(); }); ro.observe($('#stage'));
}
