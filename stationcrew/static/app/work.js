// The work side: panes with tabs. They fill it by themselves, or stand on a canvas where the user put them. Each chat has its own arrangement.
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
import { isFree, front, visible, pointOn, usual, landAt, freeSpot, makeRoom, moveTo, resizeBy, reveal, outside, follow, GAP } from "./canvas.js";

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
const large = matchMedia("(min-width: 600px)");   // a phone has no room for a canvas
let tabCount = 0;
// A window of its own has its own arrangement.
const layoutOf = (id) => windowId ? windowOf()?.layout || { wide: false, panes: [] } : savedLayout(id);
const setLayout = (id, layout) => { if (windowId) setWindow(windowId, { layout }); else saveLayout(id, layout); };

// A line that resizes what is beside it: dragged, or moved with the arrow keys.
export function grip({ vertical, label, key, normal, limits, apply }) {
  let wanted = load(key) || normal;
  const node = el("div", { class: `grip ${vertical ? "v" : "h"}`, role: "separator", tabindex: 0, "aria-label": label, title: label, "aria-orientation": vertical ? "vertical" : "horizontal" });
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
    const start = vertical ? e.clientX : e.clientY, size = place();
    const drag = (m) => move(size + ((vertical ? m.clientX : m.clientY) - start) * (vertical ? 1 : -1));
    const end = () => { node.removeEventListener("pointermove", drag); save(key, wanted); };
    node.addEventListener("pointermove", drag);
    node.addEventListener("lostpointercapture", end, { once: true });
  });
  node.addEventListener("keydown", (e) => {
    const step = (vertical ? { ArrowLeft: -20, ArrowRight: 20 } : { ArrowUp: 20, ArrowDown: -20 })[e.key];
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
  const scrolled = new Map();   // how far each chat's canvas is scrolled
  let backTo = null;
  const lower = grip({ vertical: false, label: t("pane.lower"), key: "paneHeight", normal: 270, limits: () => [120, Math.max(120, node.clientHeight - 200)], apply: (size) => node.style.setProperty("--lower", size + "px") });
  const landing = el("div", { class: "landing", hidden: true, "aria-hidden": "true" });   // where the dragged tab will be
  const room = el("i", { class: "room", "aria-hidden": "true" });
  node.append(lower.node, landing, room);

  /* changing the arrangement */
  function change(next, focus) {
    const kept = next.panes.filter((pane) => pane.tabs.length).map((pane) => ({ ...pane, on: Math.max(0, Math.min(pane.on, pane.tabs.length - 1)) }));
    layout = { wide: kept.length > 0 && next.wide, panes: allPlaced(kept), root: project, others: layout.others };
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
  const isOpen = () => large.matches && isFree(layout.panes);
  const boxesBut = (panes, but) => panes.filter((pane) => pane !== but && pane.box).map((pane) => pane.box);
  // Once one pane has a place, all have. The one put down last is in front.
  function allPlaced(panes) {
    if (!isFree(panes)) return panes;
    const done = panes.map((pane) => ({ ...pane }));
    for (const pane of done) pane.box ||= { ...freeSpot(boxesBut(done, pane), visible(node)).box, z: front(done) + 1 };
    [...done].sort((a, b) => a.box.z - b.box.z).forEach((pane, i) => { pane.box = { ...pane.box, z: i + 1 }; });
    return done;
  }
  // Panes that fill the work side get the place they have on screen, so that one of them can move.
  function settle(next) {
    if (isFree(next.panes)) return;
    const at = node.getBoundingClientRect(), half = GAP / 2;
    next.panes.forEach((pane, i) => {
      const box = shown[i].node.getBoundingClientRect(), x = Math.max(GAP, Math.round(box.left - at.left) + half), y = Math.max(GAP, Math.round(box.top - at.top) + half);
      pane.box = { x, y, w: Math.min(node.clientWidth - GAP, Math.round(box.right - at.left) - half) - x, h: Math.min(node.clientHeight - GAP, Math.round(box.bottom - at.top) - half) - y, z: 1 };
    });
  }
  function raise(i) {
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
  // A pane that fills everything gets smaller when it is moved, or it could only go off the screen. at: the pointer, which keeps hold of it.
  function loosen(i, at) {
    const next = edit(), alone = !isFree(next.panes) && next.panes.length === 1;
    settle(next);
    const { box } = next.panes[i];
    if (alone) {
      const size = usual(visible(node));
      next.panes[i].box = { ...box, ...size, x: at ? Math.max(GAP, Math.round(at.x - (at.x - box.x) * size.w / box.w)) : box.x };
    }
    change(next);
    raise(i);
  }
  const scroller = () => isOpen() && node;
  // While a pane is moved or resized it is only drawn there. The place is kept when the pointer lets go.
  function dragPane(pane, e, held, { least, start, to }) {
    const at = pointOn(node, e);
    let from = null, filled = false;
    follow(e, held, {
      scroller, least,
      start() { filled = !isOpen(); start?.(at); from = layout.panes[pane.index].box; keepRoom(true); node.classList.add("busy"); },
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
        if (kept && box) place(pane.index, box); else if (filled) fill(); else pane.stand();
      },
    });
  }
  const movePane = (pane, e, held) => dragPane(pane, e, held, { least: 4, start: (at) => { if (!isOpen()) loosen(pane.index, at); }, to: (box, by, others, view) => moveTo({ ...box, x: box.x + by.x, y: box.y + by.y }, others, view) });
  const sizePane = (pane, e, sides) => dragPane(pane, e, e.currentTarget, { least: 1, to: (box, by, others, view) => resizeBy(box, sides, by, others, view) });
  function place(i, { x, y, w, h }) {
    const next = edit();
    Object.assign(next.panes[i].box, { x, y, w, h });
    change(next);
  }
  // The arrow keys move a pane, and with Shift they change its size.
  function keyPane(i, e) {
    const by = { ArrowLeft: [-20, 0], ArrowRight: [20, 0], ArrowUp: [0, -20], ArrowDown: [0, 20] }[e.key];
    if (!by || e.ctrlKey || e.altKey || e.metaKey) return;
    e.preventDefault();
    if (!isOpen()) loosen(i);
    const { box } = layout.panes[i], view = { x: -1e6, y: -1e6, w: 0, h: 0 };   // no edges to stop at
    place(i, e.shiftKey ? resizeBy(box, "se", { x: by[0], y: by[1] }, [], view) : moveTo({ ...box, x: box.x + by[0], y: box.y + by[1] }, [], view));
    reveal(node, layout.panes[i].box);
    say(t("canvas.now", layout.panes[i].box));
  }
  // A tab of its own, at this place on the canvas.
  function putTab(tab, box) {
    const next = edit(), [i, j] = placeOf(tab), filled = !isFree(next.panes);
    settle(next);
    let pane = next.panes[i];
    if (pane.tabs.length > 1) { takeOut(pane, j); pane = { tabs: [tab], on: 0 }; next.panes.push(pane); }
    // Nobody chose where the others are yet, so they make room.
    if (filled) for (const other of next.panes) if (other !== pane) other.box = { ...makeRoom(other.box, box), z: 1 };
    pane.box = { ...box, z: front(next.panes) + 1 };
    change(next, { pane: next.panes.indexOf(pane) });
  }
  // Into the tabs of a pane, or to another place among its own.
  function joinTab(tab, k, at) {
    const next = edit(), [i, j] = placeOf(tab), to = next.panes[k];
    if (i === k && (at === j || at === j + 1)) return;
    takeOut(next.panes[i], j);
    to.tabs.splice(i === k && at > j ? at - 1 : at, 0, tab);
    to.on = to.tabs.indexOf(tab);
    change(next, { pane: next.panes.filter((pane) => pane.tabs.length).indexOf(to) });
  }
  function ownPane(i) {
    const next = edit();
    settle(next);
    const pane = next.panes[i], tab = pane.tabs[pane.on];
    putTab(tab, freeSpot(boxesBut(next.panes), visible(node)).box);
  }
  // Without places, the panes fill the work side again.
  function fill(focus) {
    const next = edit();
    for (const pane of next.panes) delete pane.box;
    change(next, focus);
  }
  function tidy() {
    const before = layout, chat = id;
    fill({ pane: 0 });
    toast(t("canvas.tidied"), () => { if (id === chat) change(before); else setLayout(chat, before); });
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
  // Terminals open in the lower pane and everything else above, once there is both and room for it.
  // On the canvas, a tab joins others of its kind, or gets a pane where there is room.
  function paneFor(next, tab) {
    if (isFree(next.panes) || next.panes.length > 2) {
      const alike = next.panes.filter((pane) => pane.tabs.some((item) => kindOf(item) === kindOf(tab))), byFront = (panes) => [...panes].sort((a, b) => (b.box?.z || 0) - (a.box?.z || 0))[0];
      if (alike.length) return next.panes.indexOf(byFront(alike));
      const spot = isOpen() && freeSpot(boxesBut(next.panes), visible(node));
      if (spot && spot.covers < .25) return next.panes.push({ tabs: [], on: 0, box: { ...spot.box, z: front(next.panes) + 1 } }) - 1;
      return next.panes.indexOf(byFront(next.panes));
    }
    const term = kindOf(tab) === "term", { panes: all } = next, one = all.length === 1 && !narrow();
    if (!all.length) all.push({ tabs: [], on: 0 });
    else if (one && term && all[0].tabs.some((item) => kindOf(item) !== "term")) all.push({ tabs: [], on: 0 });
    else if (one && !term && all[0].tabs.every((item) => kindOf(item) === "term")) all.unshift({ tabs: [], on: 0 });
    return term ? all.length - 1 : 0;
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
    const panes = others[project] || layout.panes.map((pane) => { const tabs = pane.tabs.filter(shared); return { ...pane, tabs, on: Math.max(0, tabs.indexOf(pane.tabs[pane.on])) }; }).filter((pane) => pane.tabs.length);
    delete others[project];
    if (layout.panes.length) others[from] = layout.panes;
    for (const tab of [...views.keys()]) drop(tab);
    for (const kind of KINDS) away.delete(`${id} ${kind}`);
    layout = { wide: layout.wide && panes.length > 0, panes, root: project, others };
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
    layout = layoutOf(id);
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
  function split(i) {
    const next = edit(), pane = next.panes[i], [tab] = pane.tabs.splice(pane.on, 1);
    next.panes.push({ tabs: [tab], on: 0 });
    change(next, { pane: 1 });
  }
  // All tabs in one pane, which fills the work side again.
  function joinPanes() {
    const next = edit(), last = next.panes.at(-1), tabs = next.panes.flatMap((pane) => pane.tabs);
    change({ ...next, panes: [{ tabs, on: tabs.indexOf(last.tabs[last.on]) }] }, { pane: 0 });
  }
  // A tool button puts its tabs away, and the next press brings them back.
  function putAway(kind) {
    const next = edit(), key = `${id} ${kind}`, tabs = new Set(away.get(key)?.tabs), seen = next.panes.map((pane) => pane.tabs[pane.on]);
    const box = next.panes.find((pane) => pane.box && pane.tabs.every((tab) => kindOf(tab) === kind))?.box;   // it comes back to the same place
    for (const [i, pane] of next.panes.entries()) {
      for (const tab of pane.tabs) if (kindOf(tab) === kind) tabs.add(tab);
      pane.tabs = pane.tabs.filter((tab) => kindOf(tab) !== kind);
      pane.on = pane.tabs.includes(seen[i]) ? pane.tabs.indexOf(seen[i]) : 0;
    }
    away.set(key, { root: project, tabs: [...tabs], on: seen.find((tab) => tab && kindOf(tab) === kind), box });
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
    away.delete(key);
    if (movable(old.root)) Object.assign(old, { tabs: old.tabs.map((tab) => moveTab(tab, old.root)), on: old.on && moveTab(old.on, old.root) });
    const next = edit();
    const own = old.box && (isFree(next.panes) || !next.panes.length), i = own ? next.panes.push({ tabs: [], on: 0, box: { ...old.box, z: front(next.panes) + 1 } }) - 1 : paneFor(next, old.tabs[0]);
    next.panes[i].tabs.push(...old.tabs);
    next.panes[i].on = next.panes[i].tabs.indexOf(old.on);
    change(next, { pane: i });
  }
  // Leaves out tabs without showing it as a change the user made.
  function keepOnly(exists) {
    if (!layout.panes.some((pane) => pane.tabs.some((tab) => !exists(tab)))) return false;
    layout = { ...layout, panes: layout.panes.map((pane) => { const now = pane.tabs[pane.on], tabs = pane.tabs.filter(exists); return { ...pane, tabs, on: Math.max(0, tabs.indexOf(now)) }; }).filter((pane) => pane.tabs.length) };
    setLayout(id, layout);
    return true;
  }
  function closePane(i) {
    const before = layout, chat = id, next = edit();
    next.panes.splice(i, 1);
    change(next, { pane: 0 });
    toast(t("toast.pane"), () => { if (id === chat) change(before, { pane: i }); else setLayout(chat, before); });
  }
  function paneMenu(i, button, at) {
    const pane = layout.panes[i], tab = pane.tabs[pane.on];
    const own = viewOf(tab).menu?.() || [];
    openMenu(button, [
      ...own, ...(own.length ? ["-"] : []),
      { icon: "x", label: t("pane.closeTab"), run: () => close(i, tab) },
      ...(layout.panes.length < 2 && pane.tabs.length > 1 && !isOpen() ? [{ icon: "rows-2", label: t("pane.split"), run: () => split(i) }] : []),
      ...(large.matches && pane.tabs.length > 1 && (isOpen() || layout.panes.length > 1) ? [{ icon: "rows-2", label: t("canvas.own"), run: () => ownPane(i) }] : []),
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
  // Dragging a tab with the mouse: to any place on the canvas, to the tabs of another pane, or out of the window. Touch scrolls the tabs instead, and the menu does the same.
  function draggable(part, tab) {
    part.addEventListener("pointerdown", (e) => {
      if (e.button || e.pointerType === "touch" || e.target.closest(".tx") || !(large.matches || movesOut())) return;
      const info = infoOf(tab), hint = el("span", { class: "mute" }), ghost = el("div", { class: "pop ghost", "aria-hidden": "true" }, icon(info.icon), el("b", {}, info.label), hint);
      let to = null;
      function look(m) {
        if (outside(m)) return movesOut() ? { kind: "out" } : null;
        const under = large.matches && document.elementFromPoint(m.clientX, m.clientY);
        if (!under || !node.contains(under)) return null;
        const k = shown.findIndex((pane) => pane.bar.contains(under));
        if (k >= 0) return { kind: "join", k, ...shown[k].gap(m.clientX) };
        const [i] = placeOf(tab), mine = layout.panes[i], view = visible(node), point = pointOn(node, m);
        const box = mine.box && mine.tabs.length === 1 ? { ...mine.box, x: point.x - 40, y: point.y - 19, z: 0 } : landAt(point, view);
        return { kind: "place", box: moveTo(box, boxesBut(layout.panes, mine.tabs.length === 1 ? mine : null), view) };
      }
      follow(e, part, {
        scroller,
        start() { document.getElementById("layer").append(ghost); part.classList.add("dragged"); node.classList.add("busy"); },
        move(m) {
          to = placeOf(tab) && look(m);   // it may have been closed meanwhile
          setText(hint, t(to ? `drag.${to.kind}` : large.matches ? movesOut() ? "drag.none" : "drag.noneHere" : "win.drag"));
          landing.hidden = to?.kind !== "place";
          if (!landing.hidden) standAt(landing, to.box);
          shown.forEach((pane, k) => pane.mark(to?.kind === "join" && to.k === k ? to.left : null));
          ghost.style.left = Math.max(8, Math.min(m.clientX + 12, innerWidth - ghost.offsetWidth - 8)) + "px";
          ghost.style.top = Math.max(8, Math.min(m.clientY + 16, innerHeight - ghost.offsetHeight - 8)) + "px";
        },
        end() {
          ghost.remove();
          landing.hidden = true;
          for (const pane of shown) pane.mark(null);
          part.classList.remove("dragged");
          node.classList.remove("busy");
        },
        drop(m) {
          if (!to || !placeOf(tab)) return;
          if (to.kind === "out") detach(tab, [m.screenX, m.screenY]); else if (to.kind === "join") joinTab(tab, to.k, to.at); else putTab(tab, to.box);
        },
      });
    });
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
    const splitButton = iconButton("rows-2", t("pane.split"), () => split(self.index));
    const wideButton = iconButton("maximize-2", "", () => { change({ ...edit(), wide: !layout.wide }); wideButton.focus(); });
    const more = iconButton("ellipsis", t("pane.more"), () => paneMenu(self.index, more), { "aria-haspopup": "menu", "aria-expanded": "false" });
    const own = el("div", { class: "row own" }), panel = el("div", { class: "panel", role: "tabpanel" });
    const mover = iconButton("grip-vertical", t("canvas.move"), () => {}, { class: "ib mover", title: t("canvas.moveHow"), onkeydown: (e) => keyPane(self.index, e) });
    const slot = el("i", { class: "slot", hidden: true }), bar = el("div", { class: "tabs" }, mover, list, el("div", { class: "acts" }, own, splitButton, wideButton, more), slot);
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
      stand() { const box = self.live || layout.panes[self.index]?.box; if (box && isOpen()) standAt(pane, box); else pane.removeAttribute("style"); pane.classList.toggle("front", isOpen() && box.z === front(layout.panes)); },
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
        const i = self.index, state = layout.panes[i];
        pane.classList.toggle("two", i === 1 && node.dataset.form === "stack");
        self.stand();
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
        splitButton.hidden = layout.panes.length > 1 || state.tabs.length < 2 || isOpen();
        wideButton.hidden = i > 0 || narrow() || isOpen();   // on the canvas, any pane can be first: the menu has it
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
      if (!windowId) for (const item of windows()) if (item.chat === next && item.root !== project) { putBack(item.id); if (next === id) layout = layoutOf(id); }
      const other = next !== id;
      if (other) { scrolled.set(id, [node.scrollLeft, node.scrollTop]); for (const tab of [...views.keys()]) drop(tab); id = next; layout = layoutOf(id); backTo = scrolled.get(id) || [0, 0]; }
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
      setLayout(next, { wide: mine && from.wide, panes, root });
      if (mine) for (const item of windows()) if (item.chat === NEW) setWindow(item.id, { chat: next });
      setLayout(NEW, mine ? { wide: false, panes: [], root, others } : { ...from, others });
      for (const kind of mine ? KINDS : []) if (away.has(`${NEW} ${kind}`)) { away.set(`${next} ${kind}`, away.get(`${NEW} ${kind}`)); away.delete(`${NEW} ${kind}`); }
      if (mine && id === NEW) { id = next; layout = layoutOf(next); }   // its panes stay as they are on screen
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
    addTerminal, addPage,
    // The tab that shows what the agents do.
    showBrowser() { open("web"); },
    wide: () => layout.wide,
    showing: (kind) => layout.panes.some((pane) => kindOf(pane.tabs[pane.on]) === kind),
    areas: () => shown.filter((pane) => pane.node.offsetParent),
    draw(next) {
      context = next;
      for (const tab of [...views.keys()]) if (!placeOf(tab)) drop(tab);
      labels = apart(folders, layout.panes.flatMap((pane) => pane.tabs).filter(isFile).map(restOf));
      if (isFree(layout.panes) && !layout.panes.every((pane) => pane.box)) layout = { ...layout, panes: allPlaced(layout.panes) };
      const count = layout.panes.length;
      node.dataset.form = isOpen() ? "free" : count < 3 ? "stack" : large.matches ? "tiled" : "column";
      const columns = Math.ceil(Math.sqrt(count)) || 1;
      node.style.setProperty("--columns", columns);
      node.style.setProperty("--rest", columns - (count - 1) % columns);
      matchPanes();
      // The line between two panes comes first, so that a pane never moves in the page and starts again. The style sheet puts it between them.
      arrange(node, [lower.node, landing, room, ...shown.map((pane) => pane.node)]);
      for (const pane of shown) pane.draw();
      if (backTo) { room.hidden = true; node.scrollTo(...backTo); backTo = null; }
      keepRoom();
      lower.node.hidden = node.dataset.form !== "stack" || count < 2;
      if (!lower.node.hidden) lower.place();
    },
  };
}
