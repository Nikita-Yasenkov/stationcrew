// The work side: up to two panes with tabs. Each chat has its own arrangement.
import { t, el, icon, iconButton, setText, setAttr, arrange, agentName, leaf, load, save } from "./util.js";
import { openMenu } from "./menu.js";
import { layoutOf as savedLayout, setLayout as saveLayout, NEW } from "./views.js";
import { windowId, windows, windowOf, setWindow, holder, showWindow, newWindow, takeOver, putBack, tabsOf, placeIn as homeOf } from "./windows.js";
import { tell, hear } from "./link.js";
import { crewView } from "./crew.js";
import { flowView } from "./flow.js";
import { runView } from "./run-view.js";
import { filesView, fileView } from "./files.js";
import { webView } from "./web.js";
import { terminalView, terminalName, terminalRoot, terminalsOf, loadTerminals, newTerminal, closeTerminal, keepTerminal } from "./terminal.js";
import { toast } from "./toast.js";
import { ask, choose } from "./dialog.js";
import { docOf, readDoc, saveDoc, discard, unsaved, fileMarks, flushDocs } from "./docs.js";
import { apart, fileKey, join, placeIn, same, tabPath } from "./paths.js";

const kindOf = (tab) => tab.split(":")[0], restOf = (tab) => tab.slice(kindOf(tab).length + 1);
// A tab is its kind and what it shows: "crew", "flow", "web", "run:tester", "file:src/export.ts", "file:/work/api/main.go" for a file outside the main folder, or "file:" for the folder tree.
function infoOf(tab) {
  const rest = restOf(tab), chat = t("app.thisChat");
  if (kindOf(tab) === "run") return { icon: "scroll-text", label: agentName(rest), scope: chat };
  if (kindOf(tab) === "file") return { icon: rest ? "file-code" : "files", label: rest ? leaf(rest) : t("top.files"), scope: t("app.project") };
  if (kindOf(tab) === "term") return { icon: "terminal", label: terminalName(rest), scope: t("app.project") };
  if (kindOf(tab) === "flow") return { icon: "split", label: t("top.flow"), scope: chat };
  return kindOf(tab) === "web" ? { icon: "globe", label: t("top.browser"), scope: chat } : { icon: "activity", label: t("top.crew"), scope: chat };
}
const FIRST = { crew: "crew", flow: "flow", web: "web", file: "file:" };   // what a tool button opens
const KINDS = ["file", "web", "term", "crew", "flow"];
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
  const panes = [makePane(0), makePane(1)];
  const lower = grip({ vertical: false, label: t("pane.lower"), key: "paneHeight", normal: 270, limits: () => [120, Math.max(120, node.clientHeight - 200)], apply: (size) => node.style.setProperty("--lower", size + "px") });
  node.append(panes[0].node, lower.node, panes[1].node);

  /* changing the arrangement */
  function change(next, focus) {
    const kept = next.panes.filter((pane) => pane.tabs.length).map((pane) => ({ tabs: pane.tabs, on: Math.max(0, Math.min(pane.on, pane.tabs.length - 1)) }));
    layout = { wide: kept.length > 0 && next.wide, panes: kept, root: project, others: layout.others };
    setLayout(id, layout);
    onChange();
    if (!kept.length) onEmpty(); else if (focus) panes[Math.min(focus.pane, kept.length - 1)].focus();
  }
  const edit = () => structuredClone(layout);
  const placeOf = (tab) => { for (const [i, pane] of layout.panes.entries()) if (pane.tabs.includes(tab)) return [i, pane.tabs.indexOf(tab)]; return null; };
  // Terminals open in the lower pane and everything else above, once there is both and room for it.
  function paneFor(next, tab) {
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
    const panes = others[project] || layout.panes.map((pane) => { const tabs = pane.tabs.filter(shared); return { tabs, on: Math.max(0, tabs.indexOf(pane.tabs[pane.on])) }; }).filter((pane) => pane.tabs.length);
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
    const next = edit(), pane = next.panes[i], j = pane.tabs.indexOf(tab);
    if (j < 0) return;
    pane.tabs.splice(j, 1);
    if (j < pane.on || pane.on === pane.tabs.length) pane.on -= 1;
    const last = next.panes.every((item) => !item.tabs.length);
    change(next, { pane: i });
    if (kindOf(tab) === "term" && !(windowId && last)) {
      const where = folderOf(tab);
      try {
        const { name, undo } = await closeTerminal(restOf(tab));
        toast(t("toast.term", { name: where ? `${name} ${where}` : name }), async () => { try { await undo(); if (id === chat) showTerminal(tab); } catch (error) { toast(error.message); } });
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
  hear("gone", ({ full }) => { if (keepOnly((tab) => under(tab, full) === null)) onChange(); });

  /* a window of its own */
  // at: where the tab was dropped on the screen.
  function detach(tab, at) {
    const [i, j] = placeOf(tab), home = windowOf()?.home?.[tab] || homeOf(layout, tab), box = panes[i].node.getBoundingClientRect();
    flushDocs();
    const size = { w: Math.max(480, box.width), h: Math.max(320, box.height + 46) };
    const place = at ? { x: at[0] - 80, y: at[1] - 20 } : { x: screenX + Math.max(40, box.left - 40), y: screenY + 80 };
    const why = newWindow({ chat: id, root: project, kind: "tabs", layout: { wide: false, panes: [{ tabs: [tab], on: 0 }], root: project }, home: { [tab]: home }, at: { ...size, ...place } });
    if (why) { const chat = id; toast(t(`win.${why}`), why === "blocked" ? () => { if (id === chat && placeOf(tab)) detach(tab, at); } : undefined, "win.openIt"); return; }
    const next = edit(), pane = next.panes[i];
    pane.tabs.splice(j, 1);
    if (j < pane.on || pane.on === pane.tabs.length) pane.on -= 1;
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
  function joinPanes() {
    const next = edit(), tab = next.panes[1].tabs[next.panes[1].on];
    next.panes[0].tabs.push(...next.panes.pop().tabs);
    next.panes[0].on = next.panes[0].tabs.indexOf(tab);
    change(next, { pane: 0 });
  }
  // A tool button puts its tabs away, and the next press brings them back.
  function putAway(kind) {
    const next = edit(), key = `${id} ${kind}`, tabs = new Set(away.get(key)?.tabs), shown = next.panes.map((pane) => pane.tabs[pane.on]);
    for (const [i, pane] of next.panes.entries()) {
      for (const tab of pane.tabs) if (kindOf(tab) === kind) tabs.add(tab);
      pane.tabs = pane.tabs.filter((tab) => kindOf(tab) !== kind);
      pane.on = pane.tabs.includes(shown[i]) ? pane.tabs.indexOf(shown[i]) : 0;
    }
    away.set(key, { root: project, tabs: [...tabs], on: shown.find((tab) => tab && kindOf(tab) === kind) });
    change(next);
  }
  function bring(kind) {
    if (kind === "term") { bringTerminals(); return; }
    const key = `${id} ${kind}`, old = away.get(key), here = layout.panes.flatMap((pane) => pane.tabs).filter((tab) => kindOf(tab) === kind);
    if (here.length || !old) { open(here.at(-1) || FIRST[kind]); return; }
    away.delete(key);
    if (movable(old.root)) Object.assign(old, { tabs: old.tabs.map((tab) => moveTab(tab, old.root)), on: old.on && moveTab(old.on, old.root) });
    const next = edit();
    const i = paneFor(next, old.tabs[0]);
    next.panes[i].tabs.push(...old.tabs);
    next.panes[i].on = next.panes[i].tabs.indexOf(old.on);
    change(next, { pane: i });
  }
  // Leaves out tabs without showing it as a change the user made.
  function keepOnly(exists) {
    if (!layout.panes.some((pane) => pane.tabs.some((tab) => !exists(tab)))) return false;
    layout = { ...layout, panes: layout.panes.map((pane) => { const now = pane.tabs[pane.on], tabs = pane.tabs.filter(exists); return { tabs, on: Math.max(0, tabs.indexOf(now)) }; }).filter((pane) => pane.tabs.length) };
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
      ...(layout.panes.length < 2 && pane.tabs.length > 1 ? [{ icon: "rows-2", label: t("pane.split"), run: () => split(i) }] : []),
      ...(layout.panes.length > 1 ? [{ icon: "square", label: t("pane.join"), run: joinPanes }] : []),
      ...(movesOut() ? [{ icon: "monitor", label: t("win.open"), run: () => detach(tab) }] : []),
      ...(windowId ? [{ icon: "minimize-2", label: t("win.back"), run: onBack }] : []),
      "-",
      { icon: "x", label: t("pane.closePane"), run: () => closePane(i) },
    ], t("pane.more"), at);
  }

  // The only tab of a window has one already.
  const movesOut = () => !windowId || layout.panes.length > 1 || layout.panes[0].tabs.length > 1;
  // Dragging a tab out of the window with the mouse. Touch scrolls the tabs instead, and the menu does the same.
  function draggable(node, tab) {
    node.addEventListener("pointerdown", (e) => {
      if (e.button || e.pointerType === "touch" || e.target.closest(".tx") || !movesOut()) return;
      const from = [e.clientX, e.clientY], label = infoOf(tab).label;
      let ghost = null;
      const outside = (m) => m.clientX < 0 || m.clientY < 0 || m.clientX > innerWidth || m.clientY > innerHeight;
      function move(m) {
        if (!ghost) {
          if (Math.hypot(m.clientX - from[0], m.clientY - from[1]) < 8) return;
          node.setPointerCapture(e.pointerId);
          ghost = el("div", { class: "pop ghost", "aria-hidden": "true" }, icon(infoOf(tab).icon), el("b", {}, label), el("span", { class: "mute" }, t("win.drag")));
          document.getElementById("layer").append(ghost);
          node.classList.add("dragged");
        }
        ghost.style.left = Math.max(8, Math.min(m.clientX + 12, innerWidth - ghost.offsetWidth - 8)) + "px";
        ghost.style.top = Math.max(8, Math.min(m.clientY + 16, innerHeight - ghost.offsetHeight - 8)) + "px";
      }
      function end() {
        for (const [name, run] of all) removeEventListener(name, run);
        removeEventListener("keydown", stop, true);
        ghost?.remove();
        node.classList.remove("dragged");
      }
      function up(m) {
        const out = ghost && outside(m);
        if (ghost) addEventListener("click", (c) => { c.preventDefault(); c.stopPropagation(); }, { capture: true, once: true, signal: AbortSignal.timeout(50) });   // dragging isn't pressing
        end();
        if (out && placeOf(tab)) detach(tab, [m.screenX, m.screenY]);
      }
      const all = [["pointermove", move], ["pointerup", up], ["pointercancel", end]];
      const stop = (k) => { if (ghost && k.key === "Escape") { k.preventDefault(); k.stopPropagation(); end(); } };
      for (const [name, run] of all) addEventListener(name, run);
      addEventListener("keydown", stop, true);
    });
  }

  /* drawing */
  function viewOf(tab) {
    const kind = kindOf(tab), rest = restOf(tab);
    if (!views.has(tab)) views.set(tab, kind === "run" ? runView(rest) : kind === "web" ? webView() : kind === "term" ? terminalView(rest, { onNew: addTerminal, onGone: loadTerminals }) : kind === "file" ? (rest ? fileView(rest, { ...explore, onOpen: onFile }) : filesView({ ...explore, onOpen: onFile })) : kind === "flow" ? flowView({ onOpen: (who, back) => { open(`run:${who}`); viewOf(`run:${who}`).show(back || 1); } }) : crewView({ onOpen: (who) => open(`run:${who}`), onStop, onAct, onGive, onQuestion }));
    return views.get(tab);
  }
  function drop(tab) { views.get(tab)?.end?.(); views.delete(tab); }
  function makePane(i) {
    const tabs = new Map(), list = el("div", { class: "tabl", role: "tablist", "aria-label": t("app.tabs") });
    const splitButton = iconButton("rows-2", t("pane.split"), () => split(i));
    const wideButton = iconButton("maximize-2", "", () => { change({ ...edit(), wide: !layout.wide }); wideButton.focus(); });
    const more = iconButton("ellipsis", t("pane.more"), () => paneMenu(i, more), { "aria-haspopup": "menu", "aria-expanded": "false" });
    const own = el("div", { class: "row own" }), panel = el("div", { class: "panel", role: "tabpanel" });
    const pane = el("div", { class: `pane ${i ? "two" : ""}` }, el("div", { class: "tabs" }, list, el("div", { class: "acts" }, own, splitButton, wideButton, more)), panel);
    const select = (tab) => { const next = edit(); next.panes[i].on = next.panes[i].tabs.indexOf(tab); change(next, { pane: i }); };
    function makeTab(tab) {
      const info = infoOf(tab), marks = el("span", { class: "marks" }), where = el("span", { class: "where" }), button = el("button", { type: "button", class: "tab", role: "tab", id: `tab-${++tabCount}`, title: `${info.label} · ${info.scope}`, onclick: () => select(tab) }, icon(info.icon), info.label, where, marks);
      // Delete does the same from the keyboard, so Tab goes straight to the content.
      const shut = iconButton("x", `${t("pane.close")} ${info.label}`, () => close(i, tab), { class: "ib tx", tabindex: -1 });
      const whole = Object.assign(el("span", { class: "tw", role: "presentation", oncontextmenu: (e) => {
        e.preventDefault();
        select(tab);
        paneMenu(i, more, e.pointerType || e.clientX || e.clientY ? [e.clientX, e.clientY] : undefined);
      }, onauxclick: (e) => { if (e.button === 1) close(i, tab); } }, button, shut), { button, marks, nameTerminal() {
        const name = folderOf(tab);
        setText(where, name);
        setAttr(button, "title", `${info.label} · ${name ? terminalRoot(restOf(tab)) : info.scope}`);
        for (const key of ["aria-label", "title"]) setAttr(shut, key, `${t("pane.close")} ${info.label}${name && ` ${name}`}`);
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
      const { tabs: all, on } = layout.panes[i], step = { ArrowLeft: -1, ArrowRight: 1 }[e.key];
      if (e.key === "Delete") { e.preventDefault(); close(i, all[on]); }
      else if (step || e.key === "Home" || e.key === "End") { e.preventDefault(); select(all[e.key === "Home" ? 0 : e.key === "End" ? all.length - 1 : (on + step + all.length) % all.length]); }
    });
    return {
      node: pane,
      focus: () => list.querySelector("[aria-selected=true]")?.focus(),
      // Coming from another area goes straight into a terminal.
      enter() { const pane = layout.panes[i], view = viewOf(pane.tabs[pane.on]); if (kindOf(pane.tabs[pane.on]) === "term") view.focus(); else this.focus(); },
      draw() {
        const state = layout.panes[i];
        pane.hidden = !state;
        if (!state) return;
        for (const tab of tabs.keys()) if (!state.tabs.includes(tab)) tabs.delete(tab);
        arrange(list, state.tabs.map((tab, j) => {
          if (!tabs.has(tab)) tabs.set(tab, makeTab(tab));
          const part = tabs.get(tab), on = j === state.on;
          if (isFile(tab)) part.nameFile(); else if (kindOf(tab) === "term") part.nameTerminal();
          part.classList.toggle("on", on);
          if (part.button.getAttribute("aria-selected") !== String(on)) { setAttr(part.button, "aria-selected", on); if (on) requestAnimationFrame(() => part.scrollIntoView({ block: "nearest", inline: "nearest" })); }
          setAttr(part.button, "tabindex", on ? 0 : -1);
          return part;
        }));
        splitButton.hidden = layout.panes.length > 1 || state.tabs.length < 2;
        wideButton.hidden = i > 0 || narrow();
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
    };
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
      const shown = layout.panes.map((pane) => pane.tabs[pane.on]), here = panes.findIndex((pane) => pane.node.contains(document.activeElement));
      const tab = [shown[here], ...shown].find((item) => item && kindOf(item) === "file" && restOf(item));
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
      if (other) { for (const tab of [...views.keys()]) drop(tab); id = next; layout = layoutOf(id); }
      const moved = id === NEW && changeProject();
      followMain();
      keepOnly(exists);
      return other || moved;
    },
    // The new chat was sent and has an id now. It keeps what was open, and the next new chat starts empty.
    adopt(next, root) {
      const from = layoutOf(NEW), mine = (from.root ?? root) === root, others = { ...from.others };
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
    addTerminal,
    wide: () => layout.wide,
    showing: (kind) => layout.panes.some((pane) => kindOf(pane.tabs[pane.on]) === kind),
    areas: () => panes.filter((pane) => !pane.node.hidden && pane.node.offsetParent),
    draw(next) {
      context = next;
      for (const tab of [...views.keys()]) if (!placeOf(tab)) drop(tab);
      labels = apart(folders, layout.panes.flatMap((pane) => pane.tabs).filter(isFile).map(restOf));
      for (const pane of panes) pane.draw();
      lower.node.hidden = layout.panes.length < 2;
      if (layout.panes.length > 1) lower.place();
    },
  };
}
