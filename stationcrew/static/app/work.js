// The work side: panes with tabs. They are side by side and fill it, or float on a canvas if the user wants that. Each chat has its own arrangement.
import { t, el, icon, iconButton, setText, setAttr, arrange, agentName, leaf, load, save } from "./util.js";
import { openMenu } from "./menu.js";
import { layoutOf as savedLayout, setLayout as saveLayout, NEW } from "./views.js";
import { windowId, windows, windowOf, setWindow, holder, showWindow, newWindow, takeOver, putBack, tabsOf, placeIn as homeOf } from "./windows.js";
import { tell, hear } from "./link.js";
import { crewView } from "./crew.js";
import { flowView } from "./flow.js";
import { runView } from "./run-view.js";
import { filesView, fileView } from "./files.js";
import { webView, newPage, pageName, pagesOf, movePages, closePage, keepPage } from "./web.js";
import { terminalView, terminalName, terminalRoot, terminalsOf, loadTerminals, newTerminal, closeTerminal, keepTerminal } from "./terminal.js";
import { toast } from "./toast.js";
import { ask, choose } from "./dialog.js";
import { docOf, readDoc, saveDoc, discard, unsaved, fileMarks, flushDocs } from "./docs.js";
import { apart, fileKey, join, placeIn, same, tabPath } from "./paths.js";
import { say } from "./say.js";
import { front, visible, pointOn, usual, landAt, freeSpot, moveTo, resizeBy, reveal, outside, follow, GAP } from "./canvas.js";
import { FULL, LOW, grid, inOrder, tiled, put, leaveOut, moveBeside, placeNow, comeBack, nextTo, fillsSide, lines, limits, moveLine } from "./tiles.js";

const kindOf = (tab) => tab.split(":")[0], restOf = (tab) => tab.slice(kindOf(tab).length + 1);
// A tab is its kind and what it shows: "crew", "flow", "web", "web:m1k2" for a browser tab the user opened, "run:tester", "file:src/export.ts", "file:/work/api/main.go" for a file outside the main folder, or "file:" for the folder tree.
function infoOf(tab) {
  const rest = restOf(tab), chat = t("app.thisChat");
  if (kindOf(tab) === "run") return { icon: "scroll-text", label: agentName(rest), scope: chat };
  if (kindOf(tab) === "file") return { icon: rest ? "file-code" : "files", label: rest ? leaf(rest) : t("top.files"), scope: t("app.project") };
  if (kindOf(tab) === "term") return { icon: "terminal", label: terminalName(rest), scope: t("app.project") };
  if (kindOf(tab) === "flow") return { icon: "split", label: t("top.flow"), scope: chat };
  return kindOf(tab) === "web" ? { icon: "globe", label: rest ? pageName(rest) : t("top.browser"), scope: chat } : { icon: "activity", label: t("top.crew"), scope: chat };
}
const FIRST = { crew: "crew", flow: "flow", web: "web", file: "file:" };   // what a tool button opens
const KINDS = ["file", "web", "term", "crew", "flow"];
const SIDES = ["n", "s", "w", "e", "nw", "ne", "sw", "se"];
// Ready-made arrangements: icon, name, columns, and how many panes at most.
const GRIDS = [["columns-2", "tile.beside", 2, 2], ["rows-2", "tile.below", 1, 2], ["columns-3", "tile.three", 3, 3], ["grid-2x2", "tile.four", 2, 4], ["grid-3x2", "tile.six", 3, 6]];
const WAYS = { ArrowLeft: "left", ArrowRight: "right", ArrowUp: "above", ArrowDown: "below" };
const LEAST = { x: 160, y: 100 }, EDGE = 24, SNAP = 8;   // in pixels: the smallest tile, how close to the edge of the work side counts as all of it, and how close a line jumps to another
const large = matchMedia("(min-width: 600px)");   // on a phone, panes are only below each other
let tabCount = 0;
// A window of its own has its own arrangement.
const layoutOf = (id) => windowId ? windowOf()?.layout || { wide: false, panes: [] } : savedLayout(id);
const setLayout = (id, layout) => { if (windowId) setWindow(windowId, { layout }); else saveLayout(id, layout); };

// The line beside the chat, which resizes it: dragged, or moved with the arrow keys.
export function grip({ label, key, normal, limits, apply }) {
  let wanted = load(key) || normal;
  const node = el("div", { class: "grip v", role: "separator", tabindex: 0, "aria-label": label, title: label, "aria-orientation": "vertical" });
  function place() {
    const [least, most] = limits(), now = Math.round(Math.max(least, Math.min(wanted, most)));
    apply(now);
    for (const [name, value] of [["now", now], ["min", least], ["max", Math.round(Math.max(least, most))]]) setAttr(node, "aria-value" + name, value);
    return now;
  }
  const move = (value) => { wanted = value; wanted = place(); };
  node.addEventListener("pointerdown", (e) => {
    if (e.button) return;
    e.preventDefault();
    node.focus();
    node.setPointerCapture(e.pointerId);
    const start = e.clientX, size = place();
    const drag = (m) => move(size + m.clientX - start);
    const end = () => { node.removeEventListener("pointermove", drag); save(key, wanted); };
    node.addEventListener("pointermove", drag);
    node.addEventListener("lostpointercapture", end, { once: true });
  });
  node.addEventListener("keydown", (e) => {
    const step = { ArrowLeft: -20, ArrowRight: 20 }[e.key];
    if (!step) return;
    e.preventDefault();
    move(place() + step);
    save(key, wanted);
  });
  return { node, place };
}

export function workArea({ narrow, onChange, onEmpty, onStop, onFile, onTag, onAct, onGive, onQuestion, onBack, group }) {
  let id = "", project = "", folders = [], labels = new Map(), layout = { wide: false, panes: [] }, context = null, views = new Map();
  const away = new Map();   // the tabs a tool button put away, for each chat and tool
  const node = el("section", { class: "work", "aria-label": t("app.work") });
  let shown = [];   // the panes on screen, in the order of the arrangement
  let recent = null;   // the one that was used last
  const scrolled = new Map();   // how far each chat's canvas is scrolled
  let backTo = null;
  const landing = el("div", { class: "landing", hidden: true, "aria-hidden": "true" });   // where the dragged tab will be
  const room = el("i", { class: "room", "aria-hidden": "true" });
  node.append(landing, room);

  /* changing the arrangement */
  const isEmpty = (pane) => !pane.tabs.length;
  // Every arrangement goes through here before it is used: panes that float all have a place, and the others cover everything.
  const arranged = (next) => ({ ...next, panes: next.free ? allPlaced(next.panes) : tiled(next.panes) });
  function change(next, focus) {
    const kept = leaveOut(next.panes, isEmpty).map((pane) => ({ ...pane, on: Math.max(0, Math.min(pane.on, pane.tabs.length - 1)) }));
    layout = arranged({ wide: kept.length > 0 && next.wide, free: next.free, panes: kept, root: project, others: layout.others });
    setLayout(id, layout);
    onChange();
    if (!kept.length) onEmpty(); else if (focus) show(Math.min(focus.pane, kept.length - 1));
  }
  function show(i) {
    shown[i]?.focus();
    if (isOpen()) reveal(node, layout.panes[i].box);
  }
  // Takes one tab out of a pane. The next one takes its turn.
  function takeOut(pane, j) {
    const [tab] = pane.tabs.splice(j, 1);
    if (j < pane.on || pane.on === pane.tabs.length) pane.on -= 1;
    return tab;
  }

  /* the canvas */
  // The canvas never gets smaller than what is on screen, or everything on it would jump when a pane leaves its far end.
  // all: for as long as a pane is dragged, nothing of it goes.
  function keepRoom(all = false) {
    room.hidden = !isOpen();
    if (room.hidden || (!all && node.classList.contains("busy"))) return;
    room.style.left = `${Math.floor(all ? node.scrollWidth : node.scrollLeft + node.clientWidth) - 1}px`;
    room.style.top = `${Math.floor(all ? node.scrollHeight : node.scrollTop + node.clientHeight) - 1}px`;
  }
  node.addEventListener("scroll", () => keepRoom());
  new ResizeObserver(() => keepRoom()).observe(node);
  const isOpen = () => large.matches && !!layout.free;
  const boxesBut = (panes, but) => panes.filter((pane) => pane !== but && pane.box).map((pane) => pane.box);
  // The one put down last is in front.
  function allPlaced(panes) {
    const done = panes.map((pane) => ({ ...pane }));
    for (const pane of done) pane.box ||= { ...freeSpot(boxesBut(done, pane), visible(node)).box, z: front(done) + 1 };
    [...done].sort((a, b) => a.box.z - b.box.z).forEach((pane, i) => { pane.box = { ...pane.box, z: i + 1 }; });
    return done;
  }
  // The other way to arrange panes: they float, overlap, and can be anywhere. They start where they are.
  function float() {
    const next = edit(), at = node.getBoundingClientRect(), half = GAP / 2;
    next.free = true;
    next.panes.forEach((pane, i) => {
      const box = shown[i].node.getBoundingClientRect(), x = Math.max(GAP, Math.round(box.left - at.left) + half), y = Math.max(GAP, Math.round(box.top - at.top) + half);
      pane.box = { x, y, w: Math.min(node.clientWidth - GAP, Math.round(box.right - at.left) - half) - x, h: Math.min(node.clientHeight - GAP, Math.round(box.bottom - at.top) - half) - y, z: 1 };
      delete pane.tile;
    });
    if (next.panes.length === 1) Object.assign(next.panes[0].box, usual(visible(node)));   // or it would look as before
    change(next, { pane: 0 });
  }
  function raise(i) {
    recent = shown[i];
    const box = isOpen() && layout.panes[i]?.box;
    if (!box || layout.panes.every((pane, j) => j === i || pane.box.z < box.z)) return;
    const next = edit();
    next.panes[i].box.z = front(next.panes) + 1;
    layout = next;
    setLayout(id, layout);
    for (const pane of shown) pane.stand();
  }
  // A press inside a frame, such as a Word document, only shows as the focus going there.
  addEventListener("blur", () => setTimeout(() => { const i = shown.findIndex((pane) => pane.node.contains(document.activeElement)); if (i >= 0 && document.activeElement.localName === "iframe") raise(i); }));
  const scroller = () => isOpen() && node;
  // While a pane is moved or resized it is only drawn there. The place is kept when the pointer lets go.
  function dragPane(pane, e, held, least, to) {
    const at = pointOn(node, e);
    let from = null;
    follow(e, held, {
      scroller, least,
      start() { from = layout.panes[pane.index].box; keepRoom(true); node.classList.add("busy"); },
      move(m) {
        if (!shown.includes(pane) || !isOpen()) return;   // its last tab was closed meanwhile
        const now = pointOn(node, m);
        pane.live = to(from, { x: now.x - at.x, y: now.y - at.y }, boxesBut(layout.panes, layout.panes[pane.index]), visible(node));
        pane.stand();
      },
      end(kept) {
        const box = pane.live;
        pane.live = null;
        node.classList.remove("busy");
        keepRoom();
        if (!shown.includes(pane) || !isOpen()) return;
        if (kept && box) place(pane.index, box); else pane.stand();
      },
    });
  }
  function movePane(pane, e, held) {
    if (isOpen()) dragPane(pane, e, held, 4, (box, by, others, view) => moveTo({ ...box, x: box.x + by.x, y: box.y + by.y }, others, view));
    else if (layout.panes.length > 1) carry(e, held, () => shown.indexOf(pane));
  }
  const sizePane = (pane, e, sides) => dragPane(pane, e, e.currentTarget, 1, (box, by, others, view) => resizeBy(box, sides, by, others, view));
  function place(i, { x, y, w, h }) {
    const next = edit();
    Object.assign(next.panes[i].box, { x, y, w, h });
    change(next);
  }
  // The arrow keys move a pane, and with Shift they change its size.
  function keyPane(i, e) {
    const side = WAYS[e.key], way = side === "left" || side === "above" ? -1 : 1, by = side === "left" || side === "right" ? { x: way * 20, y: 0 } : { x: 0, y: way * 20 };
    if (!side || e.ctrlKey || e.altKey || e.metaKey) return;
    e.preventDefault();
    if (isOpen()) {
      const { box } = layout.panes[i], view = { x: -1e6, y: -1e6, w: 0, h: 0 };   // no edges to stop at
      place(i, e.shiftKey ? resizeBy(box, "se", by, [], view) : moveTo({ ...box, x: box.x + by.x, y: box.y + by.y }, [], view));
      reveal(node, layout.panes[i].box);
      say(t("canvas.now", layout.panes[i].box));
      return;
    }
    const at = by.x ? "x" : "y", all = lines(tilesNow()).filter((line) => line.at === at), line = all.find((one) => one.before.includes(i)) || all.find((one) => one.after.includes(i)), k = nextTo(tilesNow(), i, side);
    if (e.shiftKey) { if (line) setTiles(slide(tilesNow(), line, by[at])); }
    else if (k >= 0) swap(i, k);
    else if (!fillsSide(layout.panes[i].tile, side)) change(beside(i, "", -1, side).next);
    const { x, y, w, h } = Object.fromEntries(Object.entries(layout.panes[i].tile).map(([key, value]) => [key, Math.round(value * 100 / FULL)]));
    say(t("tile.now", { x, y, w, h }));
  }
  // A floating tab of its own, at this place on the canvas.
  function putTab(tab, box) {
    const next = edit(), [i, j] = placeOf(tab);
    let pane = next.panes[i];
    if (pane.tabs.length > 1) { takeOut(pane, j); pane = { tabs: [tab], on: 0 }; next.panes.push(pane); }
    pane.box = { ...box, z: front(next.panes) + 1 };
    change(next, { pane: next.panes.indexOf(pane) });
  }
  // Into the tabs of a pane, or to another place among its own. Without a tab, all of pane i goes there.
  function joinTabs(i, tab, k, at) {
    const next = edit(), from = next.panes[i], to = next.panes[k], top = tab || from.tabs[from.on], j = from.tabs.indexOf(tab);
    if (i === k && (at === j || at === j + 1)) return;
    const tabs = tab ? [takeOut(from, j)] : from.tabs.splice(0);
    to.tabs.splice(i === k && at > j ? at - 1 : at, 0, ...tabs);
    to.on = to.tabs.indexOf(top);
    change(next, { pane: next.panes.filter((pane) => pane.tabs.length).indexOf(to) });
  }
  const ownPane = (i) => putTab(layout.panes[i].tabs[layout.panes[i].on], freeSpot(boxesBut(layout.panes), visible(node)).box);
  // Panes that float fill the work side again, about where they are.
  function tidy() {
    const before = layout, chat = id;
    change({ ...edit(), free: undefined }, { pane: 0 });
    toast(t("canvas.tidied"), () => { if (id === chat) change(before); else setLayout(chat, before); });
  }

  /* side by side */
  const tilesNow = () => layout.panes.map((pane) => pane.tile);
  function setTiles(tiles) { const next = edit(); next.panes.forEach((pane, i) => { pane.tile = tiles[i]; }); change(next); }
  function swap(i, k) { const tiles = tilesNow(); [tiles[i], tiles[k]] = [tiles[k], tiles[i]]; setTiles(tiles); }
  // The arrangement after a tab of pane i, or all of it, went to this side of pane k, or of everything when k is -1.
  function beside(i, tab, k, side) {
    const next = edit(), from = next.panes[i], target = next.panes[k];
    if (!tab || from.tabs.length === 1) { moveBeside(next.panes, from, target, side); return { next, pane: i }; }
    const made = { tabs: [takeOut(from, from.tabs.indexOf(tab))], on: 0, tile: {} };
    put(next.panes.map((pane) => pane.tile), made.tile, target?.tile, side);
    return { next, pane: next.panes.push(made) - 1 };
  }
  // What happens when a tab of pane i, or all of it, is let go here: near a side of a pane it goes beside it, and in the middle it joins its tabs or trades places.
  function aim(m, i, tab) {
    const { panes } = layout, own = !tab || panes[i].tabs.length === 1, at = node.getBoundingClientRect(), under = document.elementFromPoint(m.clientX, m.clientY);
    const nearest = (off) => Object.keys(off).reduce((a, b) => off[b] < off[a] ? b : a);
    function place(k, side) {
      const got = { kind: "place", ...beside(i, tab, k, side) }, { w, h } = got.tile = got.next.panes[got.pane].tile;
      return w * at.width >= LEAST.x * FULL && h * at.height >= LEAST.y * FULL ? got : null;   // or it would be too small to use
    }
    // At the edge of the work side it gets all of that side. Above, only a little of that is over the tabs.
    const off = { left: m.clientX - at.left, right: at.right - m.clientX, above: m.clientY - at.top, below: at.bottom - m.clientY }, edge = nearest({ ...off, above: off.above + EDGE - 5 });
    if (panes.length > (own ? 2 : 1) && Math.min(...Object.values(off)) > -EDGE && off[edge] < (edge === "above" ? 5 : EDGE) && !(own && fillsSide(panes[i].tile, edge))) {
      const got = place(-1, edge);
      if (got) return got;
    }
    const k = under ? shown.findIndex((pane) => pane.node.contains(under)) : -1;
    if (k < 0 || (own && k === i && !(tab && shown[k].bar.contains(under)))) return null;
    if (shown[k].bar.contains(under)) return { kind: "join", k, ...shown[k].gap(m.clientX) };
    const box = shown[k].node.getBoundingClientRect(), x = (m.clientX - box.left) / box.width, y = (m.clientY - box.top) / box.height, far = { left: x, right: 1 - x, above: y, below: 1 - y }, side = nearest(far);
    const got = far[side] < .3 && place(k, side);
    if (got || k === i) return got || null;
    return { kind: tab ? "join" : "swap", k, at: panes[k].tabs.length, tile: panes[k].tile };
  }
  // A ready-made arrangement. Tabs get panes of their own until it is full, and what is too much joins the last pane.
  function arrangeIn(columns, most) {
    const next = edit(), order = inOrder(next.panes), count = Math.min(most, next.panes.flatMap((pane) => pane.tabs).length);
    while (order.length > count) order.at(-2).tabs.push(...order.pop().tabs.splice(0));
    while (order.length < count) {
      const from = order.reduce((a, b) => b.tabs.length > a.tabs.length ? b : a), made = { tabs: [takeOut(from, from.tabs.length - 1)], on: 0 };
      order.splice(order.indexOf(from) + 1, 0, made);
      next.panes.push(made);
    }
    next.panes = next.panes.filter((pane) => pane.tabs.length);
    grid(columns, count).forEach((tile, i) => { order[i].tile = tile; });
    change(next, { pane: next.panes.indexOf(order[0]) });
  }
  function arrangeMenu(button) {
    const many = layout.panes.flatMap((pane) => pane.tabs).length;
    openMenu(button, [...GRIDS.map(([name, label, columns, most]) => {
      const least = most > columns ? most - columns + 1 : most;   // the last row may have fewer, which are wider
      return { icon: name, label: many < least ? t("tile.needs", { what: t(label), n: least }) : t(label), off: many < least, run: () => arrangeIn(columns, most) };
    }), "-", { icon: "layers", label: t("tile.float"), run: float }], t("tile.arrange"));
  }

  /* the lines between them */
  let seams = [], sliding = false;
  // The tiles after a line moved by so many pixels. It stops at the smallest size, and jumps to a half, a third or another line when it is close.
  function slide(tiles, line, by, snap = 0) {
    const { at } = line, long = Math.max(1, at === "x" ? node.clientWidth : node.clientHeight), [low, high] = limits(tiles, line, LEAST[at] * FULL / long), wanted = line.place + by * FULL / long;
    const near = [FULL / 3, FULL / 2, FULL * 2 / 3, ...tiles.filter((_, i) => !line.after.includes(i)).map((tile) => tile[at])].filter((place) => Math.abs(place - wanted) <= snap * FULL / long).sort((a, b) => Math.abs(a - wanted) - Math.abs(b - wanted));
    return moveLine(tiles, line, Math.round(Math.max(low, Math.min(near[0] ?? wanted, high))));
  }
  function makeSeam() {
    const self = { node: el("div", { class: "seam", role: "separator", tabindex: 0, "aria-label": t("tile.edge"), title: t("tile.edgeHow") }), line: null };
    self.show = (line) => {
      self.line = line;
      const stands = line.at === "x", part = (value) => `${value * 100 / FULL}%`, [low, high] = limits(tilesNow(), line, 0);
      self.node.classList.toggle("x", stands);
      Object.assign(self.node.style, { left: part(stands ? line.place : line.from), top: part(stands ? line.from : line.place), width: stands ? "" : part(line.to - line.from), height: stands ? part(line.to - line.from) : "" });
      for (const [name, value] of [["orientation", stands ? "vertical" : "horizontal"], ["valuenow", Math.round(line.place * 100 / FULL)], ["valuemin", Math.round(low * 100 / FULL)], ["valuemax", Math.round(high * 100 / FULL)]]) setAttr(self.node, `aria-${name}`, value);
    };
    self.node.addEventListener("pointerdown", (e) => {
      if (e.button) return;
      e.preventDefault();
      self.node.focus();
      const before = layout, tiles = tilesNow(), { at, place } = self.line, start = pointOn(node, e), along = at === "x" ? start.y * FULL / node.clientHeight : start.x * FULL / node.clientWidth;
      const line = (e.shiftKey && lines(tiles, true).find((one) => one.at === at && one.place === place && along >= one.from && along <= one.to)) || self.line;
      let now = null;
      follow(e, self.node, {
        least: 1,
        start() { sliding = true; node.classList.add("busy"); },
        move(m) {
          if (layout !== before) return;   // something was opened or closed meanwhile
          now = slide(tiles, line, pointOn(node, m)[at] - start[at], SNAP);
          shown.forEach((pane, i) => { pane.live = now[i]; pane.stand(); });
          const [i] = line.after;
          self.show({ ...line, place: now[i][at] });
        },
        end(kept) {
          sliding = false;
          node.classList.remove("busy");
          for (const pane of shown) pane.live = null;
          if (kept && now && layout === before) setTiles(now); else onChange();
        },
      });
    });
    self.node.addEventListener("keydown", (e) => {
      const by = (self.line.at === "x" ? { ArrowLeft: -20, ArrowRight: 20 } : { ArrowUp: -20, ArrowDown: 20 })[e.key];
      if (!by) return;
      e.preventDefault();
      setTiles(slide(tilesNow(), self.line, by));
    });
    return self;
  }
  function drawSeams() {
    if (sliding) return;
    const all = node.dataset.form === "tiled" ? lines(tilesNow()) : [];
    seams = all.map((line, i) => { const seam = seams[i] || makeSeam(); seam.show(line); return seam; });
  }

  // The empty canvas is dragged to look at another part of it.
  node.addEventListener("pointerdown", (e) => {
    const at = node.getBoundingClientRect();
    if (e.target !== node || !isOpen() || e.button > 1 || e.pointerType === "touch" || e.clientX - at.left >= node.clientWidth || e.clientY - at.top >= node.clientHeight) return;   // the last two: a scroll bar
    e.preventDefault();
    const from = [node.scrollLeft, node.scrollTop];
    follow(e, node, { move: (m) => node.scrollTo(from[0] + e.clientX - m.clientX, from[1] + e.clientY - m.clientY), end: () => node.classList.remove("held"), start: () => node.classList.add("held") });
  });
  const edit = () => structuredClone(layout);
  const placeOf = (tab) => { for (const [i, pane] of layout.panes.entries()) if (pane.tabs.includes(tab)) return [i, pane.tabs.indexOf(tab)]; return null; };
  // A tab joins others of its kind, or comes back to the place it had. Terminals open below everything else, once there is both and room for it.
  // On the canvas, a new pane goes where there is room.
  function paneFor(next, tab) {
    const { panes: all } = next, isTerm = (item) => kindOf(item) === "term", term = isTerm(tab), used = shown.includes(recent) ? all[recent.index] : null;
    const alike = all.filter((pane) => pane.tabs.some((item) => kindOf(item) === kindOf(tab)));
    if (next.free) {
      const byFront = (panes) => [...panes].sort((a, b) => (b.box?.z || 0) - (a.box?.z || 0))[0];
      if (alike.length) return all.indexOf(byFront(alike));
      const spot = isOpen() && freeSpot(boxesBut(all), visible(node));
      if (!all.length || (spot && spot.covers < .25)) return all.push({ tabs: [], on: 0, box: spot ? { ...spot.box, z: front(all) + 1 } : undefined }) - 1;
      return all.indexOf(byFront(all));
    }
    const made = { tabs: [], on: 0, tile: {} }, old = away.get(`${id} ${kindOf(tab)}`);
    if (!all.length) return all.push(made) - 1;
    if (alike.length) return all.indexOf(alike.includes(used) ? used : alike[0]);
    if (old?.was && !narrow()) { comeBack(all, made, old.was); old.was = null; return all.push(made) - 1; }
    if (all.length === 1 && !narrow() && term !== all[0].tabs.every(isTerm)) {
      put([all[0].tile], made.tile, all[0].tile, term ? "below" : "above", term ? LOW : 1 - LOW);
      if (term) all.push(made); else all.unshift(made);
      return all.indexOf(made);
    }
    const fit = all.filter((pane) => term || !pane.tabs.every(isTerm));
    return all.indexOf(fit.includes(used) ? used : term ? all.at(-1) : fit[0] || all[0]);
  }
  function open(tab) {
    if (!placeOf(tab)) {
      const other = holder(id, tab);
      if (other) { if (showWindow(other)) return; putBack(other); reload(); if (placeOf(tab)) { open(tab); return; } }
      if (windowId) takeOver(id, tab);
    }
    const next = edit(), empty = kindOf(tab) === "file" && !placeOf(tab) && placeOf("file:"), at = empty || placeOf(tab);
    if (empty) next.panes[at[0]].tabs[at[1]] = tab;   // the picked file takes the place of the tree
    if (at) next.panes[at[0]].on = at[1];
    const i = at ? at[0] : paneFor(next, tab);
    if (!at) next.panes[i].on = next.panes[i].tabs.push(tab) - 1;
    change(next, { pane: i });
  }
  const root = () => project;
  const isFile = (tab) => kindOf(tab) === "file" && !!restOf(tab);
  // The project's main folder can change. Tabs name their files from it, so they are written anew.
  const movable = (from) => from && !same(from, project) && folders.some((folder) => same(folder.path, from));
  const moveTab = (tab, from) => isFile(tab) ? `file:${tabPath(folders, join(from, restOf(tab)))}` : tab;
  function followMain() {
    if (!project || layout.root === project || !layout.panes.length) return;
    const from = layout.root;
    if (movable(from)) for (const tab of [...views.keys()]) if (isFile(tab)) drop(tab);   // the same name now means another file
    layout = { ...layout, root: project, panes: movable(from) ? layout.panes.map((pane) => ({ ...pane, tabs: pane.tabs.map((tab) => moveTab(tab, from)) })) : layout.panes };
    setLayout(id, layout);
  }
  // The chat that isn't sent yet can still change its project. Each project keeps its own files and terminals there.
  function changeProject() {
    const from = layout.root ?? project;
    if (from === project || movable(from)) return false;
    const others = { ...layout.others }, shared = (tab) => !isFile(tab) && kindOf(tab) !== "term";
    const panes = others[project] || leaveOut(layout.panes.map((pane) => { const tabs = pane.tabs.filter(shared); return { ...pane, tabs, on: Math.max(0, tabs.indexOf(pane.tabs[pane.on])) }; }), isEmpty);
    delete others[project];
    if (layout.panes.length) others[from] = layout.panes;
    for (const tab of [...views.keys()]) drop(tab);
    for (const kind of KINDS) away.delete(`${id} ${kind}`);
    layout = arranged({ wide: layout.wide && panes.length > 0, free: layout.free, panes, root: project, others });
    setLayout(id, layout);
    return true;
  }
  // A file with unsaved text asks first. Resolves to false when it stays open.
  async function mayClose(tab) {
    const path = restOf(tab);
    if (kindOf(tab) !== "file" || !path || !unsaved(root(), path)) return true;
    const doc = docOf(root(), path), answer = await ask({ title: t("file.closeTitle", { file: leaf(path) }), body: t("file.closeBody"), yes: t("file.save"), no: t("file.dont") });
    if (answer === null) return false;
    try {
      if (!doc.state) await readDoc(doc);   // unsaved from an earlier visit, and not looked at yet
      if (answer === false) { if (doc.state) discard(doc); return true; }
      return await saveDoc(doc);
    } catch (error) { toast(error instanceof TypeError ? t("file.notSaved") : error.message); return false; }
  }
  async function close(i, tab) {
    const chat = id, may = await mayClose(tab);
    if (id !== chat || !placeOf(tab)) return;
    [i] = placeOf(tab);
    if (!may) { const next = edit(); next.panes[i].on = next.panes[i].tabs.indexOf(tab); change(next, { pane: i }); return; }
    // With its last tab the window closes, so the main one offers the way back.
    if (windowId && kindOf(tab) === "term" && !movesOut()) {
      try { const { name } = await closeTerminal(restOf(tab)); tell("terminal", { chat, tab, name }); } catch (error) { toast(error instanceof TypeError ? t("down.title") : error.message); return; }
    }
    if (windowId && isPage(tab) && !movesOut()) {
      try { const { name, was } = await closePage(chat, restOf(tab)); if (was) tell("page", { chat, tab, name, was }); } catch (error) { toast(error instanceof TypeError ? t("down.title") : error.message); return; }
    }
    const next = edit(), pane = next.panes[i], j = pane.tabs.indexOf(tab);
    if (j < 0) return;
    takeOut(pane, j);
    const last = next.panes.every((item) => !item.tabs.length);
    change(next, { pane: i });
    if (kindOf(tab) === "term" && !(windowId && last)) {
      const where = folderOf(tab);
      try {
        const { name, undo } = await closeTerminal(restOf(tab));
        toast(t("toast.term", { name: where ? `${name} ${where}` : name }), async () => { try { await undo(); if (id === chat) showTerminal(tab); } catch (error) { toast(error.message); } });
      } catch (error) { toast(error instanceof TypeError ? t("down.title") : error.message); }
    }
    if (isPage(tab) && !(windowId && last)) {
      try {
        const { name, was } = await closePage(chat, restOf(tab));
        if (was) toast(t("toast.term", { name }), () => bringBack(chat, tab, was));
      } catch (error) { toast(error instanceof TypeError ? t("down.title") : error.message); }
    }
  }
  function showTerminal(tab) { open(tab); viewOf(tab).focus(); }
  const folderOf = (tab) => (folders.length > 1 && folders.find((folder) => same(folder.path, terminalRoot(restOf(tab))))?.name) || "";
  async function addTerminal() {
    const chat = id, here = folders.filter((folder) => folder.exists);
    let root = project;
    if (folders.length > 1 && here.length) {
      const picked = here.length === 1 ? here[0] : await choose({ title: t("term.where"), items: here.map(({ path, name }) => ({ icon: "folder", label: name, title: path, path })) });
      if (!picked || id !== chat) return;
      root = picked.path;
    }
    try { const made = await newTerminal(root, "", group()); if (id === chat) showTerminal(`term:${made}`); } catch (error) { toast(error instanceof TypeError ? t("down.title") : error.message); }
  }
  // A browser tab of the user's own, beside the one they are in.
  const isPage = (tab) => kindOf(tab) === "web" && !!restOf(tab);
  function addPage(beside = "") {
    const tab = `web:${newPage()}`, at = placeOf(beside);
    if (at) { const next = edit(), pane = next.panes[at[0]]; pane.on = pane.tabs.push(tab) - 1; change(next, { pane: at[0] }); } else open(tab);
    viewOf(tab).focus();
  }
  // A link from a message: a new tab of the user's, beside the browser tabs on screen, that opens at this address.
  function openAddress(url) {
    const page = newPage(), beside = layout.panes.flatMap((pane) => pane.tabs).find((tab) => kindOf(tab) === "web") || "";
    keepPage(page, { chat: id, url, title: "" });
    const tab = `web:${page}`, at = placeOf(beside);
    if (at) { const next = edit(), pane = next.panes[at[0]]; pane.on = pane.tabs.push(tab) - 1; change(next, { pane: at[0] }); } else open(tab);
  }
  // Without the chat on screen it waits there, like the others the user opened.
  function bringBack(chat, tab, was) { keepPage(restOf(tab), was); if (id === chat) open(tab); }
  // A new terminal in a folder of the project.
  async function terminalAt(root, path) {
    const chat = id;
    try { const made = await newTerminal(root, path, group()); if (id === chat) showTerminal(`term:${made}`); } catch (error) { toast(error instanceof TypeError ? t("down.title") : error.message); }
  }
  // A file or folder was renamed or moved. Its tabs go along, also those that are put away.
  const under = (tab, full) => { if (!isFile(tab)) return null; const path = join(project, restOf(tab)), key = fileKey(path), top = fileKey(full); return key === top || key.startsWith(top + "/") ? path.slice(full.length) : null; };
  function moved({ full: from }, { full: to }) {
    const follow = (tab) => { const rest = under(tab, from); return rest === null ? tab : `file:${tabPath(folders, to + rest)}`; };
    for (const [key, old] of away) if (key.startsWith(`${id} `)) Object.assign(old, { tabs: old.tabs.map(follow), on: old.on && follow(old.on) });
    if (!layout.panes.some((pane) => pane.tabs.some((tab) => under(tab, from) !== null))) return;
    const next = edit();
    for (const pane of next.panes) pane.tabs = pane.tabs.map(follow);
    change(next);
  }
  function gone(full) { if (keepOnly((tab) => under(tab, full) === null)) { if (layout.panes.length) onChange(); else open("file:"); } }   // the user was in the tree, so it stays
  const explore = { onTag, onTerminal: terminalAt, onMoved: (from, to) => { moved(from, to); tell("moved", { from: { full: from.full }, to: { full: to.full } }); }, onGone: (full) => { gone(full); tell("gone", { full }); } };
  // The same in another window. There nobody is in the tree here.
  hear("moved", ({ from, to }) => moved(from, to));
  hear("terminal", ({ chat, tab, name }) => { if (!windowId) toast(t("toast.term", { name }), async () => { try { await keepTerminal(restOf(tab)); if (id === chat) showTerminal(tab); } catch (error) { toast(error.message); } }); });
  hear("page", ({ chat, tab, name, was }) => { if (!windowId) toast(t("toast.term", { name }), () => bringBack(chat, tab, was)); });
  hear("gone", ({ full }) => { if (keepOnly((tab) => under(tab, full) === null)) onChange(); });

  /* a window of its own */
  // at: where the tab was dropped on the screen.
  function detach(tab, at) {
    const [i, j] = placeOf(tab), home = windowOf()?.home?.[tab] || homeOf(layout, tab), box = shown[i].node.getBoundingClientRect();
    flushDocs();
    const size = { w: Math.max(480, box.width), h: Math.max(320, box.height + 46) };
    const place = at ? { x: at[0] - 80, y: at[1] - 20 } : { x: screenX + Math.max(40, box.left - 40), y: screenY + 80 };
    const why = newWindow({ chat: id, root: project, kind: "tabs", layout: { wide: false, panes: [{ tabs: [tab], on: 0 }], root: project }, home: { [tab]: home }, at: { ...size, ...place } });
    if (why) { const chat = id; toast(t(`win.${why}`), why === "blocked" ? () => { if (id === chat && placeOf(tab)) detach(tab, at); } : undefined, "win.openIt"); return; }
    const next = edit();
    takeOut(next.panes[i], j);
    drop(tab);   // the new window has it now, and two never type in one terminal
    change(next);
  }
  // Something else changed the arrangement, such as a window that closed.
  function reload() {
    layout = arranged(layoutOf(id));
    for (const tab of [...views.keys()]) if (!placeOf(tab)) drop(tab);
    onChange();
  }
  // The project's terminals, or a first one.
  async function bringTerminals() {
    const chat = id, here = () => layout.panes.flatMap((pane) => pane.tabs).filter((tab) => kindOf(tab) === "term");
    const last = here().at(-1) || away.get(`${id} term`)?.on;
    await loadTerminals();
    if (id !== chat) return;
    // Those in another window stay there.
    const all = terminalsOf(folders).map((item) => `term:${item}`), there = all.find((tab) => holder(id, tab));
    const tabs = all.filter((tab) => placeOf(tab) || !(holder(id, tab) || (windowId && homeOf(savedLayout(id), tab))));
    if (!tabs.length && there && !windowId) { open(there); return; }
    if (!tabs.length) { await addTerminal(); return; }
    for (const tab of tabs) if (!placeOf(tab)) open(tab);
    showTerminal(tabs.includes(last) ? last : tabs.at(-1));
  }
  function split(i, side) {
    const { next, pane } = beside(i, layout.panes[i].tabs[layout.panes[i].on], i, side);
    change(next, { pane });
  }
  // All tabs in one pane.
  function joinPanes() {
    const next = edit(), last = next.panes.at(-1), tabs = next.panes.flatMap((pane) => pane.tabs);
    change({ ...next, panes: [{ tabs, on: tabs.indexOf(last.tabs[last.on]), box: last.box }] }, { pane: 0 });
  }
  // A tool button puts its tabs away, and the next press brings them back.
  function putAway(kind) {
    const next = edit(), key = `${id} ${kind}`, tabs = new Set(away.get(key)?.tabs), seen = next.panes.map((pane) => pane.tabs[pane.on]);
    const own = next.panes.find((pane) => pane.tabs.every((tab) => kindOf(tab) === kind)), was = placeNow(next.panes, own);   // it comes back to the same place
    for (const [i, pane] of next.panes.entries()) {
      for (const tab of pane.tabs) if (kindOf(tab) === kind) tabs.add(tab);
      pane.tabs = pane.tabs.filter((tab) => kindOf(tab) !== kind);
      pane.on = pane.tabs.includes(seen[i]) ? pane.tabs.indexOf(seen[i]) : 0;
    }
    away.set(key, { root: project, tabs: [...tabs], on: seen.find((tab) => tab && kindOf(tab) === kind), box: own?.box, was });
    change(next);
  }
  function bring(kind) {
    if (kind === "term") { bringTerminals(); return; }
    const key = `${id} ${kind}`, here = layout.panes.flatMap((pane) => pane.tabs).filter((tab) => kindOf(tab) === kind);
    // The browser tabs the user opened come back too, until they close them.
    const pages = kind === "web" ? pagesOf(id).map((page) => `web:${page}`).filter((tab) => !placeOf(tab) && !holder(id, tab) && !(windowId && homeOf(savedLayout(id), tab))) : [];
    const old = away.get(key) || (pages.length && { root: project, tabs: holder(id, FIRST[kind]) ? [] : [FIRST[kind]], on: FIRST[kind] });
    if (old) old.tabs.push(...pages.filter((tab) => !old.tabs.includes(tab)));
    if (here.length || !old) { open(here.at(-1) || FIRST[kind]); return; }
    if (movable(old.root)) Object.assign(old, { tabs: old.tabs.map((tab) => moveTab(tab, old.root)), on: old.on && moveTab(old.on, old.root) });
    const next = edit();
    const i = next.free && old.box ? next.panes.push({ tabs: [], on: 0, box: { ...old.box, z: front(next.panes) + 1 } }) - 1 : paneFor(next, old.tabs[0]);
    away.delete(key);
    next.panes[i].tabs.push(...old.tabs);
    next.panes[i].on = next.panes[i].tabs.indexOf(old.on);
    change(next, { pane: i });
  }
  // Leaves out tabs without showing it as a change the user made.
  function keepOnly(exists) {
    if (!layout.panes.some((pane) => pane.tabs.some((tab) => !exists(tab)))) return false;
    layout = arranged({ ...layout, panes: leaveOut(layout.panes.map((pane) => { const now = pane.tabs[pane.on], tabs = pane.tabs.filter(exists); return { ...pane, tabs, on: Math.max(0, tabs.indexOf(now)) }; }), isEmpty) });
    setLayout(id, layout);
    return true;
  }
  function closePane(i) {
    const before = layout, chat = id, next = edit();
    next.panes[i].tabs = [];
    change(next, { pane: 0 });
    toast(t("toast.pane"), () => { if (id === chat) change(before, { pane: i }); else setLayout(chat, before); });
  }
  function paneMenu(i, button, at) {
    const pane = layout.panes[i], tab = pane.tabs[pane.on];
    const own = viewOf(tab).menu?.() || [];
    openMenu(button, [
      ...own, ...(own.length ? ["-"] : []),
      { icon: "x", label: t("pane.closeTab"), run: () => close(i, tab) },
      ...(pane.tabs.length > 1 && large.matches && !isOpen() ? [{ icon: "columns-2", label: t("tile.right"), run: () => split(i, "right") }] : []),
      ...(pane.tabs.length > 1 && !isOpen() && (large.matches || layout.panes.length < 2) ? [{ icon: "rows-2", label: t("pane.split"), run: () => split(i, "below") }] : []),
      ...(pane.tabs.length > 1 && isOpen() ? [{ icon: "rows-2", label: t("canvas.own"), run: () => ownPane(i) }] : []),
      ...(isOpen() ? [{ icon: "layout-grid", label: t("canvas.tidy"), run: tidy }] : []),
      ...(isOpen() && !narrow() ? [{ icon: layout.wide ? "minimize-2" : "maximize-2", label: t(layout.wide ? "pane.beside" : "pane.wide"), run: () => change({ ...edit(), wide: !layout.wide }) }] : []),
      ...(layout.panes.length > 1 ? [{ icon: "square", label: t("pane.join"), run: joinPanes }] : []),
      ...(movesOut() ? [{ icon: "monitor", label: t("win.open"), run: () => detach(tab) }] : []),
      ...(windowId ? [{ icon: "minimize-2", label: t("win.back"), run: onBack }] : []),
      "-",
      { icon: "x", label: t("pane.closePane"), run: () => closePane(i) },
    ], t("pane.more"), at);
  }

  // The only tab of a window has one already.
  const movesOut = () => !windowId || layout.panes.length > 1 || layout.panes[0].tabs.length > 1;
  // Dragging a tab, or a whole pane when there is no tab: beside another pane, into its tabs, or, for a tab, out of the window. where() is the number of the pane it is in now.
  function carry(e, held, where, tab = "") {
    const state = layout.panes[where()], info = infoOf(tab || state.tabs[state.on]), more = tab ? 0 : state.tabs.length - 1, hint = el("span", { class: "mute" });
    const ghost = el("div", { class: "pop ghost", "aria-hidden": "true" }, icon(info.icon), el("b", {}, more ? `${info.label} +${more}` : info.label), hint);
    let to = null;
    function look(m) {
      const i = where();
      if (i < 0) return null;   // it was closed meanwhile
      if (outside(m)) return tab && movesOut() ? { kind: "out" } : null;
      if (!large.matches) return null;
      if (!isOpen()) return aim(m, i, tab);
      const under = document.elementFromPoint(m.clientX, m.clientY);
      if (!tab || !under || !node.contains(under)) return null;
      const k = shown.findIndex((pane) => pane.bar.contains(under));
      if (k >= 0) return { kind: "join", k, ...shown[k].gap(m.clientX) };
      const mine = layout.panes[i], view = visible(node), point = pointOn(node, m);
      const box = mine.tabs.length === 1 ? { ...mine.box, x: point.x - 40, y: point.y - 19, z: 0 } : landAt(point, view);
      return { kind: "place", box: moveTo(box, boxesBut(layout.panes, mine.tabs.length === 1 ? mine : null), view) };
    }
    follow(e, held, {
      scroller,
      start() { document.getElementById("layer").append(ghost); held.classList.add("dragged"); node.classList.add("busy"); },
      move(m) {
        to = look(m);
        setText(hint, t(to ? `drag.${to.kind}` : !large.matches ? "win.drag" : tab && movesOut() ? "drag.none" : "drag.noneHere"));
        landing.hidden = !to?.tile && !to?.box;
        if (to?.tile) lay(landing, to.tile); else if (to?.box) standAt(landing, to.box);
        shown.forEach((pane, k) => pane.mark(to?.kind === "join" && !to.tile && to.k === k ? to.left : null));
        ghost.style.left = Math.max(8, Math.min(m.clientX + 12, innerWidth - ghost.offsetWidth - 8)) + "px";
        ghost.style.top = Math.max(8, Math.min(m.clientY + 16, innerHeight - ghost.offsetHeight - 8)) + "px";
      },
      end() {
        ghost.remove();
        landing.hidden = true;
        for (const pane of shown) pane.mark(null);
        held.classList.remove("dragged");
        node.classList.remove("busy");
      },
      drop(m) {
        to = look(m);   // the panes can be others than at the last move
        if (!to) return;
        if (to.kind === "out") detach(tab, [m.screenX, m.screenY]);
        else if (to.kind === "join") joinTabs(where(), tab, to.k, to.at);
        else if (to.kind === "swap") swap(where(), to.k);
        else if (to.box) putTab(tab, to.box);
        else change(to.next, { pane: to.pane });
      },
    });
  }
  // Touch scrolls the tabs instead, and the menu does the same.
  function draggable(part, tab) {
    part.addEventListener("pointerdown", (e) => {
      if (e.button || e.pointerType === "touch" || e.target.closest(".tx") || !(large.matches || movesOut())) return;
      carry(e, part, () => placeOf(tab)?.[0] ?? -1, tab);
    });
  }
  function lay(part, tile) {
    for (const [name, value] of [["left", tile.x], ["top", tile.y], ["width", tile.w], ["height", tile.h]]) part.style[name] = `${value * 100 / FULL}%`;
    part.style.zIndex = "";
  }
  function standAt(part, box) {
    for (const [name, value] of [["left", box.x], ["top", box.y], ["width", box.w], ["height", box.h]]) part.style[name] = `${value}px`;
    if (box.z) part.style.zIndex = box.z;
  }

  /* drawing */
  function viewOf(tab) {
    const kind = kindOf(tab), rest = restOf(tab);
    if (!views.has(tab)) views.set(tab, kind === "run" ? runView(rest) : kind === "web" ? webView(rest, { onNew: () => addPage(tab), onName: () => { for (const pane of shown) pane.name(tab); } }) : kind === "term" ? terminalView(rest, { onNew: addTerminal, onGone: loadTerminals }) : kind === "file" ? (rest ? fileView(rest, { ...explore, onOpen: onFile }) : filesView({ ...explore, onOpen: onFile })) : kind === "flow" ? flowView({ onOpen: (who, back) => { open(`run:${who}`); viewOf(`run:${who}`).show(back || 1); } }) : crewView({ onOpen: (who) => open(`run:${who}`), onStop, onAct, onGive, onQuestion }));
    return views.get(tab);
  }
  function drop(tab) { views.get(tab)?.end?.(); views.delete(tab); }
  // Each pane keeps its element while it shows one of its tabs, so nothing in it starts again when others come and go.
  function matchPanes() {
    const left = new Set(shown), take = (pane) => { if (pane) left.delete(pane); return pane; };
    const found = layout.panes.map((state) => take([...left].find((pane) => pane.has(state.tabs[state.on]))));
    layout.panes.forEach((state, i) => { found[i] ||= take([...left].find((pane) => state.tabs.some(pane.has))); });
    shown = found.map((pane) => pane || makePane());
    shown.forEach((pane, i) => { pane.index = i; });
  }
  function makePane() {
    const self = { index: 0, live: null }, tabs = new Map(), list = el("div", { class: "tabl", role: "tablist", "aria-label": t("app.tabs") });
    const arrangeButton = iconButton("layout-grid", t("tile.arrange"), () => arrangeMenu(arrangeButton), { "aria-haspopup": "menu", "aria-expanded": "false" });
    const wideButton = iconButton("maximize-2", "", () => { change({ ...edit(), wide: !layout.wide }); wideButton.focus(); });
    const more = iconButton("ellipsis", t("pane.more"), () => paneMenu(self.index, more), { "aria-haspopup": "menu", "aria-expanded": "false" });
    const own = el("div", { class: "row own" }), panel = el("div", { class: "panel", role: "tabpanel" });
    const mover = iconButton("grip-vertical", t("canvas.move"), () => {}, { class: "ib mover", onkeydown: (e) => keyPane(self.index, e) });
    const slot = el("i", { class: "slot", hidden: true }), bar = el("div", { class: "tabs" }, mover, list, el("div", { class: "acts" }, own, arrangeButton, wideButton, more), slot);
    // The empty part of the bar moves the pane too.
    bar.addEventListener("pointerdown", (e) => {
      if (e.button || !large.matches || !(mover.contains(e.target) || (e.pointerType !== "touch" && [bar, own, own.parentNode].includes(e.target)))) return;
      movePane(self, e, mover);
    });
    const pane = el("div", { class: "pane", onpointerdown: () => raise(self.index), onfocusin: () => raise(self.index) }, bar, panel,
      ...SIDES.map((sides) => el("div", { class: "size", "data-side": sides, "aria-hidden": "true", onpointerdown: (e) => { if (!e.button) { e.preventDefault(); sizePane(self, e, sides); } } })));
    const select = (tab) => { const i = self.index, next = edit(); next.panes[i].on = next.panes[i].tabs.indexOf(tab); change(next, { pane: i }); };
    function makeTab(tab) {
      const info = infoOf(tab), marks = el("span", { class: "marks" }), where = el("span", { class: "where" }), words = el("span", { class: isPage(tab) ? "words" : null }, info.label), button = el("button", { type: "button", class: "tab", role: "tab", id: `tab-${++tabCount}`, title: `${info.label} · ${info.scope}`, onclick: () => select(tab) }, icon(info.icon), words, where, marks);
      // Delete does the same from the keyboard, so Tab goes straight to the content.
      const shut = iconButton("x", `${t("pane.close")} ${info.label}`, () => close(self.index, tab), { class: "ib tx", tabindex: -1 });
      const whole = Object.assign(el("span", { class: "tw", role: "presentation", oncontextmenu: (e) => {
        e.preventDefault();
        select(tab);
        paneMenu(self.index, more, e.pointerType || e.clientX || e.clientY ? [e.clientX, e.clientY] : undefined);
      }, onauxclick: (e) => { if (e.button === 1) close(self.index, tab); } }, button, shut), { button, marks, nameTerminal() {
        const name = folderOf(tab);
        setText(where, name);
        setAttr(button, "title", `${info.label} · ${name ? terminalRoot(restOf(tab)) : info.scope}`);
        for (const key of ["aria-label", "title"]) setAttr(shut, key, `${t("pane.close")} ${info.label}${name && ` ${name}`}`);
      }, namePage() {
        const { label, scope } = infoOf(tab);
        if (words.textContent !== label) { words.textContent = label; if (button.getAttribute("aria-selected") === "true") whole.scrollIntoView({ block: "nearest", inline: "nearest" }); }
        setAttr(button, "title", `${label} · ${scope}`);
        for (const name of ["aria-label", "title"]) setAttr(shut, name, `${t("pane.close")} ${label}`);
      }, nameFile() {
        const { folder, inner, full } = placeIn(folders, restOf(tab)), apartBy = labels.get(restOf(tab)) || "";
        setText(where, apartBy);
        setAttr(button, "title", `${!folder ? full : folders.length > 1 ? `${folder.name}/${inner}` : inner} · ${info.scope}`);
        for (const name of ["aria-label", "title"]) setAttr(shut, name, `${t("pane.close")} ${info.label}${apartBy && ` ${apartBy}`}`);
        fileMarks(marks, root(), restOf(tab));
      } });
      draggable(whole, tab);
      return whole;
    }
    list.addEventListener("keydown", (e) => {
      const { tabs: all, on } = layout.panes[self.index], step = { ArrowLeft: -1, ArrowRight: 1 }[e.key];
      if (e.key === "Delete") { e.preventDefault(); close(self.index, all[on]); }
      else if (step || e.key === "Home" || e.key === "End") { e.preventDefault(); select(all[e.key === "Home" ? 0 : e.key === "End" ? all.length - 1 : (on + step + all.length) % all.length]); }
    });
    return Object.assign(self, {
      node: pane, bar,
      has: (tab) => tabs.has(tab),
      // live: its place while it is dragged.
      stand() {
        const state = layout.panes[self.index], open = isOpen(), tile = !open && large.matches && (self.live || state.tile);
        if (open) standAt(pane, self.live || state.box); else if (tile) lay(pane, tile); else pane.removeAttribute("style");
        pane.classList.toggle("front", open && state.box.z === front(layout.panes));
        pane.classList.toggle("low", !!tile && tile.y > 0);
        pane.classList.toggle("next", !!tile && tile.x > 0);
      },
      // Between which tabs something is let go at x.
      gap(x) {
        const all = [...list.children].map((part) => part.getBoundingClientRect()), after = all.findIndex((box) => x < box.left + box.width / 2), at = after < 0 ? all.length : after, start = bar.getBoundingClientRect().left;
        return { at, left: Math.max(0, Math.min((after < 0 ? all.at(-1).right : all[at].left) - start - 1, list.getBoundingClientRect().right - start - 2)) };
      },
      mark(left) { slot.hidden = left === null; if (left !== null) slot.style.left = `${left}px`; },
      name(tab) { tabs.get(tab)?.namePage(); },
      focus: () => list.querySelector("[aria-selected=true]")?.focus(),
      // Coming from another area goes straight into a terminal.
      enter() { const pane = layout.panes[self.index], view = viewOf(pane.tabs[pane.on]); if (kindOf(pane.tabs[pane.on]) === "term") view.focus(); else this.focus(); },
      draw() {
        const state = layout.panes[self.index], form = node.dataset.form, corner = form === "tiled" && !state.tile.y && state.tile.x + state.tile.w === FULL;   // at the top right
        self.stand();
        setAttr(mover, "title", t(form === "free" ? "canvas.moveHow" : "tile.moveHow"));
        for (const tab of tabs.keys()) if (!state.tabs.includes(tab)) tabs.delete(tab);
        arrange(list, state.tabs.map((tab, j) => {
          if (!tabs.has(tab)) tabs.set(tab, makeTab(tab));
          const part = tabs.get(tab), on = j === state.on;
          if (isFile(tab)) part.nameFile(); else if (kindOf(tab) === "term") part.nameTerminal(); else if (isPage(tab)) part.namePage();
          part.classList.toggle("on", on);
          if (part.button.getAttribute("aria-selected") !== String(on)) { setAttr(part.button, "aria-selected", on); if (on) requestAnimationFrame(() => part.scrollIntoView({ block: "nearest", inline: "nearest" })); }
          setAttr(part.button, "tabindex", on ? 0 : -1);
          return part;
        }));
        arrangeButton.hidden = !corner || layout.panes.flatMap((one) => one.tabs).length < 2;
        wideButton.hidden = !corner || narrow();   // on the canvas no pane has a fixed place: the menu has it
        const label = t(layout.wide ? "pane.beside" : "pane.wide");
        for (const name of ["aria-label", "title"]) setAttr(wideButton, name, label);
        if (wideButton.wide !== layout.wide) { wideButton.wide = layout.wide; wideButton.replaceChildren(icon(layout.wide ? "minimize-2" : "maximize-2")); }
        // Views stay in the page while hidden, so they keep their scroll position.
        const parts = state.tabs.map((tab) => viewOf(tab).node), now = viewOf(state.tabs[state.on]);
        parts.forEach((part, j) => { part.hidden = j !== state.on; if (j !== state.on) viewOf(state.tabs[j]).rest?.(); });
        arrange(panel, parts);
        arrange(own, now.buttons || []);
        setAttr(panel, "aria-labelledby", tabs.get(state.tabs[state.on]).button.id);
        now.draw(context);
      },
    });
  }

  return {
    node, open, putAway, bring,
    openFile(path, line = 0) {
      const key = fileKey(project, path), had = layout.panes.flatMap((pane) => pane.tabs).find((tab) => isFile(tab) && fileKey(project, restOf(tab)) === key);
      const tab = had || `file:${tabPath(folders, path)}`;
      open(tab);
      viewOf(tab).goTo(line);
    },
    // Shows a folder in the tree.
    openFolder(path) { open("file:"); viewOf("file:").reveal(path); },
    openRun(who, back = 1) { open(`run:${who}`); viewOf(`run:${who}`).show(back); },
    // Saves the file in the pane with the focus, or else the first one on screen.
    saveFile() {
      const tabs = layout.panes.map((pane) => pane.tabs[pane.on]), here = shown.findIndex((pane) => pane.node.contains(document.activeElement));
      const tab = [tabs[here], ...tabs].find((item) => item && kindOf(item) === "file" && restOf(item));
      if (tab) viewOf(tab).save();
    },
    toggleWide() { if (layout.panes.length) change({ ...edit(), wide: !layout.wide }, { pane: 0 }); },
    // Loads the arrangement of a chat, without the tabs of things that no longer exist.
    use(next, exists, all) {
      folders = all;
      project = folders[0]?.path || "";
      // The files of a window belong to the project the chat had. When that changes, they come back first.
      if (!windowId) for (const item of windows()) if (item.chat === next && item.root !== project) { putBack(item.id); if (next === id) layout = arranged(layoutOf(id)); }
      const other = next !== id;
      if (other) { scrolled.set(id, [node.scrollLeft, node.scrollTop]); for (const tab of [...views.keys()]) drop(tab); id = next; layout = arranged(layoutOf(id)); backTo = scrolled.get(id) || [0, 0]; }
      const moved = id === NEW && changeProject();
      followMain();
      keepOnly(exists);
      return other || moved;
    },
    // The new chat was sent and has an id now. It keeps what was open, and the next new chat starts empty.
    adopt(next, root) {
      const from = layoutOf(NEW), mine = (from.root ?? root) === root, others = { ...from.others };
      if (mine) movePages(NEW, next);
      const panes = mine ? from.panes : others[root] || [];
      if (!mine) delete others[root];
      setLayout(next, { wide: mine && from.wide, free: from.free, panes, root });
      if (mine) for (const item of windows()) if (item.chat === NEW) setWindow(item.id, { chat: next });
      setLayout(NEW, mine ? { wide: false, panes: [], root, others } : { ...from, others });
      for (const kind of mine ? KINDS : []) if (away.has(`${NEW} ${kind}`)) { away.set(`${next} ${kind}`, away.get(`${NEW} ${kind}`)); away.delete(`${NEW} ${kind}`); }
      if (mine && id === NEW) { id = next; layout = arranged(layoutOf(next)); }   // its panes stay as they are on screen
    },
    files: () => layout.panes.flatMap((pane) => pane.tabs).filter(isFile).map(restOf),
    dropFiles(chat, gone) { if (chat === id && keepOnly((tab) => kindOf(tab) !== "file" || !gone.includes(restOf(tab)))) onChange(); },
    // While the work side is hidden, nothing needs to keep up.
    rest() { for (const view of views.values()) view.rest?.(); },
    has: () => layout.panes.length > 0,
    reload(chat) { if (chat === id) reload(); },
    title: () => { const pane = layout.panes[0]; return pane ? infoOf(pane.tabs[pane.on]).label : ""; },
    nameOf: (tab) => infoOf(tab).label,
    // The user asked for a page an agent waits at, and the browser may be in another window.
    where: (tab) => holder(id, tab),
    addTerminal, addPage, openAddress,
    // The tab that shows what the agents do.
    showBrowser() { open("web"); },
    wide: () => layout.wide,
    showing: (kind) => layout.panes.some((pane) => kindOf(pane.tabs[pane.on]) === kind),
    areas: () => (node.dataset.form === "tiled" ? inOrder(layout.panes).map((pane) => shown[layout.panes.indexOf(pane)]) : shown).filter((pane) => pane.node.offsetParent),
    draw(next) {
      context = next;
      for (const tab of [...views.keys()]) if (!placeOf(tab)) drop(tab);
      labels = apart(folders, layout.panes.flatMap((pane) => pane.tabs).filter(isFile).map(restOf));
      const count = layout.panes.length;
      node.dataset.form = isOpen() ? "free" : large.matches ? "tiled" : "column";
      node.classList.toggle("solo", !isOpen() && count < 2);
      node.style.setProperty("--part", count < 3 ? `${100 / Math.max(1, count)}%` : "70%");
      matchPanes();
      drawSeams();
      // The lines come first, so that a pane never moves in the page and starts again.
      arrange(node, [landing, room, ...seams.map((seam) => seam.node), ...shown.map((pane) => pane.node)]);
      for (const pane of shown) pane.draw();
      if (backTo) { room.hidden = true; node.scrollTo(...backTo); backTo = null; }
      keepRoom();
    },
  };
}
