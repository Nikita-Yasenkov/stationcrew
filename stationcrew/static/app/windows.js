// Tabs and chats in windows of their own. Such a window is this same page with an address of its own, and holds the tabs that were moved to it.
// This browser keeps the list, so every window sees the same one: a window that isn't in the list any more closes, and one that was closed gives its tabs back.
import { load, save } from "./util.js";
import { tell, hear, hearStorage } from "./link.js";
import { layoutOf, setLayout, tellLayout } from "./views.js";
import { join } from "./paths.js";
import { LOW, grid, tiled, put, leaveOut, placeNow, comeBack } from "./tiles.js";

export const windowId = location.hash.match(/^#\/window\/([\w-]+)$/)?.[1] || "";   // "" in the main window
// id -> {chat, root, kind, layout, home, at}. kind: "tabs", or "chat" for a chat. home: where each tab was. at: where the window is on the screen.
let all = load("windows") || {};
const handles = new Map(), misses = new Map(), heard = new Map(), me = Math.random().toString(36).slice(2);
let changed = () => {}, replaced = () => {};
export const watchWindows = (run, instead) => { changed = run; replaced = instead; };
hearStorage("windows", () => { all = load("windows") || {}; changed(); });

function edit(run) {
  all = load("windows") || {};
  run(all);
  save("windows", all);
}
export const windows = () => Object.entries(all).map(([id, item]) => ({ id, ...item }));
export const windowOf = (id = windowId) => all[id];
export const setWindow = (id, more) => edit((list) => { if (list[id]) Object.assign(list[id], more); });
export const dropWindow = (id) => { edit((list) => { delete list[id]; }); changed(); };
export const tabsOf = (item) => item.layout.panes.flatMap((pane) => pane.tabs);

// One window at a time types in a terminal, drives the browser, or edits a file. The rest can be looked at in several.
const single = (tab) => /^(?:web$|web:|term:|file:.)/.test(tab);
export const holder = (chat, tab) => single(tab) ? windows().find((item) => item.id !== windowId && item.chat === chat && tabsOf(item).includes(tab))?.id || "" : "";

/* ---------- opening ---------- */
// Also brings a window to the front that is open already. False when the browser didn't allow it.
export function showWindow(id) {
  const { w, h, x, y } = all[id].at;
  const made = window.open(`/#/window/${id}`, `stationcrew-${id}`, `popup,width=${Math.round(w)},height=${Math.round(h)},left=${Math.round(x)},top=${Math.round(y)}`);
  if (!made) return false;
  handles.set(id, made);
  misses.set(id, 0);
  made.focus();
  return true;
}
// Returns "" when it worked, or why it didn't: "blocked" or "storage".
export function newWindow(item) {
  const id = Date.now().toString(36) + me.slice(0, 4);
  edit((list) => { list[id] = item; });
  const kept = !!load("windows")?.[id];
  if (kept && showWindow(id)) { changed(); return ""; }
  edit((list) => { delete list[id]; });
  return kept ? "blocked" : "storage";
}

/* ---------- putting back ---------- */
function without(layout, tab) {
  const panes = leaveOut(layout.panes.map((pane) => { const now = pane.tabs[pane.on], tabs = pane.tabs.filter((item) => item !== tab); return { ...pane, tabs, on: Math.max(0, Math.min(tabs.includes(now) ? tabs.indexOf(now) : pane.on, tabs.length - 1)) }; }), (pane) => !pane.tabs.length);
  return { ...layout, panes, wide: layout.wide && panes.length > 0 };
}
export const placeIn = (layout, tab) => {
  const pane = layout.panes.findIndex((item) => item.tabs.includes(tab)), its = layout.panes[pane], alone = its?.tabs.length === 1;
  return pane < 0 ? null : { pane, at: its.tabs.indexOf(tab), alone, wide: layout.wide, box: its.box, was: alone && layout.panes.length > 1 ? placeNow(layout.panes, its) : undefined };
};
// A window opened something the main window had: it moves over.
export function takeOver(chat, tab) {
  const layout = layoutOf(chat), home = single(tab) && placeIn(layout, tab);
  if (!home) return;
  setLayout(chat, without(layout, tab));
  setWindow(windowId, { home: { ...windowOf().home, [tab]: home } });
}
// The tabs go back to where they were, and the window closes when it notices.
export function putBack(id) {
  const item = all[id];
  if (!item) return;
  edit((list) => { delete list[id]; });
  const before = layoutOf(item.chat), panes = structuredClone(before.free ? before.panes : tiled(before.panes)), empty = !panes.length;
  // The project's main folder changed meanwhile: a full path still names the same file.
  const name = (tab) => !empty && before.root !== undefined && before.root !== item.root && /^file:./.test(tab) ? `file:${join(item.root, tab.slice(5))}` : tab;
  let wide = before.wide;
  const shown = item.layout.panes.map((pane) => pane.tabs[pane.on]);
  for (const old of tabsOf(item)) {
    const tab = name(old), home = item.home?.[old] || {}, term = tab.startsWith("term:");
    if (panes.some((pane) => pane.tabs.includes(tab))) continue;
    const made = { tabs: [], on: 0 }, isTerm = (other) => other.startsWith("term:");
    if (before.free && home.box) made.box = home.box;   // a floating pane gets its place back
    if (!panes.length) { if (!before.free) [made.tile] = grid(1, 1); panes.push(made); wide = !!home.wide; }
    else if (before.free) { if (home.alone && made.box) panes.push(made); }
    else if (home.was) { comeBack(panes, made, home.was); panes.splice(home.pane, 0, made); }
    else if (panes.length === 1 && home.pane === undefined && term && !panes[0].tabs.some(isTerm)) { made.tile = {}; put([panes[0].tile], made.tile, panes[0].tile, "below", LOW); panes.push(made); }
    const pane = panes.includes(made) ? made : panes[Math.min(home.pane ?? (term ? 1 : 0), panes.length - 1)], now = pane.tabs[pane.on];
    pane.tabs.splice(home.at ?? pane.tabs.length, 0, tab);
    pane.on = shown.includes(old) ? pane.tabs.indexOf(tab) : Math.max(0, pane.tabs.indexOf(now));
  }
  if (tabsOf(item).length) setLayout(item.chat, { ...before, wide, panes, root: empty ? item.root : before.root });
  changed();
}

/* ---------- which windows are open ---------- */
// A window says hello when it starts and goodbye when it closes. Reloading does both.
if (windowId) {
  tell("here", { id: windowId, me, first: true });
  hear("who", () => tell("here", { id: windowId, me }));
  hear("here", (got) => { if (got.id === windowId && got.first && got.me !== me) replaced(); });   // opened once more: the newer one has the tabs now
  addEventListener("pagehide", () => tell("bye", { id: windowId }));
} else {
  hear("here", ({ id, first }) => { if (first && all[id]) tellLayout(all[id].chat); heard.set(id, Date.now()); const was = isLost(id); misses.set(id, 0); if (was) changed(); });
  hear("bye", ({ id }) => {
    const since = Date.now(), back = () => { if ((heard.get(id) || 0) < since) putBack(id); };
    // The whole browser may be closing. Then this never runs, and the window can be opened again next time.
    setTimeout(() => { if (handles.get(id)?.closed) back(); else setTimeout(back, 1500); }, 600);
  });
}
const isLost = (id) => !(handles.get(id) && !handles.get(id).closed) && (misses.get(id) || 0) >= 3;
// Asked again and again: a window can crash without a goodbye.
export function callRoll() {
  if (windowId || !windows().length) return;
  for (const { id } of windows()) misses.set(id, (misses.get(id) || 0) + 1);
  tell("who");
}
export const lostWindows = () => windowId ? [] : windows().filter((item) => isLost(item.id));
// Where a window on another screen is may only be chosen with the user's permission, and only some browsers can.
export async function mayPlace(items) {
  const here = ({ at }) => at.x >= screen.availLeft && at.x < screen.availLeft + screen.availWidth;
  if (!window.getScreenDetails || items.every(here)) return;
  try { if ((await navigator.permissions.query({ name: "window-management" })).state === "prompt") await window.getScreenDetails(); } catch { /* it opens on this screen */ }
}
