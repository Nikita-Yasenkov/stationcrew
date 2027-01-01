// The workspace: top bar, chat list and the open chat.
import { t, el, icon, iconButton, api, load, save, keys, MAC, leaf, agentName, plain, loadTexts, loadLogos, logo, setText, setAttr, clock, moment, AWAY } from "./util.js";
import { openMenu, closeMenu, menuOpen } from "./menu.js";
import { chatList } from "./chat-list.js";
import { conversation } from "./conversation.js";
import { composer } from "./composer.js";
import { micAt } from "./dictate.js";
import { reads, read, sent as heardFrom } from "./aloud.js";
import { startView } from "./start.js";
import { downScreen } from "./down.js";
import { keepPage, badge } from "./install.js";
import { bell } from "./notify.js";
import { post, sendWaiting, watchOutbox, outbox } from "./outbox.js";
import { fitKeyboard } from "./keyboard.js";
import { loadModels, presets, NAMES } from "./models.js";
import { crewOf } from "./crew.js";
import { dock } from "./dock.js";
import { loadViews, sendViews, forgetView, watchViews, draftOf, setDraft, tagsOf, setTags, flowOf, setFlow, NEW } from "./views.js";
import { windowId, windows, windowOf, setWindow, dropWindow, newWindow, showWindow, putBack, tabsOf, watchWindows, callRoll, lostWindows, mayPlace } from "./windows.js";
import { tell, hear, hearStorage } from "./link.js";
import { loadTerminals, terminalsOf, watchTerminals, appKey } from "./terminal.js";
import { workArea, grip } from "./work.js";
import { manageArea, PAGES } from "./manage.js";
import { ask, choose, sheet, dialogOpen } from "./dialog.js";
import { needsButton } from "./needs.js";
import { openPalette } from "./palette.js";
import { toast, toastFocus } from "./toast.js";
import { loadEdits, sendEdits, watchDocs, unsaved, flushDocs } from "./docs.js";
import { searchAll } from "./files.js";
import { tagOf } from "./tags.js";
import { isFull, join, placeIn, same } from "./paths.js";
import { say, sayNow } from "./say.js";
import { poll as pollSignIns } from "./providers.js";
import { lookFor } from "./web.js";
import { foldersDialog } from "./folders.js";
import { questions, held, needsYou, pastShifts, endOf, silent, signs, signText, pagesOf, pageText } from "./status.js";

const $ = (id) => document.getElementById(id), root = document.documentElement;
const wide = matchMedia("(min-width: 1000px)");
// On the user's phone the chat list is the first page.
const listFirst = () => AWAY && !location.hash && matchMedia("(max-width: 599.98px)").matches;
let chats = [], projects = [], failed = null, folder = null, group = "", loaded = false, floating = false;
let bar, list, view, log, box, outs, needs, work, manage, docked, chatSize, wantCard = "", side = "chat";   // side: what a narrow window shows
let terminalsLoaded = false;
let talk = null, newModels = {}, newFocus = { group: "", path: "" };   // the open chat with its events; the models and the folder picked for the next new chat
let down, startCommand = load("command") || "stationcrew", places = { folders: [], nearby: [], projects: [] };

// A window of its own shows its tabs, or a chat. In one with tabs, the chat is only shown when an agent asks something.
const forTabs = !!windowId && windowOf()?.kind === "tabs";
const roomy = () => wide.matches && !forTabs;
if (windowId) { root.dataset.window = forTabs ? "tabs" : "chat"; if (forTabs) side = "work"; }

const openId = () => windowId ? windowOf()?.chat.replace(/^new$/, "") || "" : decodeURIComponent(location.hash.match(/^#\/chat\/([^/]+)$/)?.[1] || "");
const openChat = () => chats.find((chat) => chat.id === openId());
// The chat on screen. A new one isn't saved before its first message, but it has a project and its tools already.
const chatHere = () => openChat() || { id: NEW, title: t("list.new"), project: folder || "", group, count: 0, jobs: [], last_text: "" };
const isHere = (chat) => (openId() || NEW) === chat.id;
const talkHere = () => openChat() ? talk : { chat: chatHere(), events: [], members: [] };
const project = () => { const chat = openChat(); return chat ? chat.project : folder; };
// A project someone made has a name and an id. Any other is just its folder.
const several = (id) => projects.find((item) => item.id === id);
const nameOf = (id, path) => several(id)?.name || leaf(path) || t("list.noProject");
const groupNow = () => { const chat = openChat(), id = chat ? chat.group : group; return several(id) ? id : ""; };

// Where a message looks for files to tag.
const placeOf = (chat = openChat()) => chat ? { chat: chat.id, root: chat.project || "", group: several(chat.group) ? chat.group : "" } : { root: folder || "", group: groupNow() };
// The folders of a chat, the main one first.
function foldersOf(chat) {
  const all = several(chat.group)?.folders || [];
  return !chat.project ? [] : all.length && same(all[0].path, chat.project) ? all : [{ path: chat.project, name: leaf(chat.project), exists: true }];
}
// The folder of its project that a chat works in. Nothing means all of them.
function focusNow() {
  const chat = openChat(), path = chat ? chat.focus : newFocus.group === groupNow() && newFocus.path;
  return path && foldersOf(chatHere()).find((item) => same(item.path, path))?.path || "";
}

/* ---------- notices: one line under the top bar ---------- */
let lost = "", problem = "", version = "", updated = false;
function drawNotice() {
  const away = lost || problem ? [] : lostWindows();
  const text = lost || problem || (away.length ? t(away.length === 1 ? "win.lostOne" : "win.lost", { n: away.length }) : updated ? t("notice.updated") : ""), box = $("notice");
  if (box.dataset.text === text) return;
  box.dataset.text = text;
  box.hidden = !text;
  box.replaceChildren(...(text ? [icon(lost || problem ? "triangle-alert" : "refresh-cw"), el("span", { class: "grow" }, text)] : []));
  if (away.length) {
    box.append(el("button", { type: "button", class: "tb small", onclick: reopen }, t("win.again")), el("button", { type: "button", class: "tb small", onclick: () => { for (const { id } of lostWindows()) putBack(id); drawNotice(); } }, t("win.back")));
    return;
  }
  // Never by itself: something may be half typed. Drafts and unsaved files are kept, and unsaved forms ask first.
  if (text && !lost && !problem) box.append(el("button", { type: "button", class: "tb small", onclick: () => location.reload() }, t("notice.reload")));
  if (text && !lost) box.append(iconButton("x", t("toast.dismiss"), () => { if (problem) problem = ""; else updated = false; drawNotice(); }));
}
async function run(work) {
  problem = "";
  let done = false;
  try { await work(); done = true; } catch (error) { problem = error instanceof TypeError ? t("down.title") : error.message; }
  drawNotice();
  if (done) tell("changed");   // the other windows needn't wait for their next look
  return done;
}

/* ---------- windows of their own ---------- */
// The browser may allow only one for each press. Then the rest waits for the next.
async function reopen() {
  const away = lostWindows();
  await mayPlace(away);
  for (const { id } of away) if (!showWindow(id)) { toast(t("win.more")); break; }
  drawNotice();
}
let leaving = false;
// Closes this window. Its tabs go back to the main one, unless they already have.
async function leave() {
  if (leaving) return;
  leaving = true;
  await flushDocs();
  const kind = windowOf()?.kind, chat = openId();
  putBack(windowId);
  if (kind === "chat" && chat) tell("go", { hash: `#/chat/${chat}` });
  await sendViews(true);
  shut();
}
function shut() {
  leaving = true;
  const to = openId();
  window.close();
  // Only a window that stationcrew opened can close itself. This one goes on as the main one.
  setTimeout(() => { history.replaceState(null, "", to ? `/#/chat/${to}` : "/#/new"); location.reload(); }, 700);
}
// Everything else belongs in the main window.
let went = false;
hear("went", () => { went = true; });
function toMain(hash) {
  try {
    if (window.opener && !opener.closed && !opener.location.hash.startsWith("#/window/")) { opener.location.hash = hash; opener.focus(); return; }
  } catch { /* it shows another website now */ }
  went = false;
  tell("go", { hash });
  setTimeout(() => { if (!went) window.open(`/${hash}`, "_blank"); }, 300);
}
function chatWindow(chat) {
  const had = windows().find((item) => item.kind === "chat" && item.chat === chat.id);
  if (had && showWindow(had.id)) return;
  const why = had ? "blocked" : newWindow({ chat: chat.id, root: foldersOf(chat)[0]?.path || "", kind: "chat", layout: { wide: false, panes: [] }, home: {}, at: { w: 560, h: Math.min(820, innerHeight), x: screenX + 120, y: screenY + 60 } });
  if (why) toast(t(`win.${why}`), why === "blocked" ? () => chatWindow(chat) : undefined, "win.openIt");
}
const windowName = (item) => { const chat = chats.find((one) => one.id === item.chat)?.title || t("list.new"); return item.kind === "chat" && !tabsOf(item).length ? chat : `${work.nameOf(tabsOf(item)[0])} – ${chat}`; };
const windowItems = () => windows().map((item) => ({ icon: item.kind === "chat" ? "message-square" : "monitor", label: windowName(item), run: () => { if (!showWindow(item.id)) toast(t("win.blocked")); } }));
const windowMenu = () => openMenu(bar.windows, [...windowItems(), "-", { icon: "minimize-2", label: t(windows().length > 1 ? "win.allBack" : "win.back"), run: () => { for (const { id } of windows()) putBack(id); } }], t("win.list"));
// Remembers where it is, and closes when its tabs are somewhere else.
let missing = 0;
function keepWindow() {
  const item = windowOf(), chat = openId();
  if (leaving) return;
  if (!item) { leaving = true; flushDocs().then(shut); return; }
  missing = chat && !openChat() ? missing + 1 : 0;
  if (missing > 1) { dropWindow(windowId); shut(); return; }   // the chat was deleted
  const at = { w: innerWidth, h: innerHeight, x: screenX, y: screenY };
  if (!document.hidden && at.x > -20000 && JSON.stringify(at) !== JSON.stringify(item.at)) setWindow(windowId, { at });
}

/* ---------- folding the chat list ---------- */
const listFloats = () => root.dataset.float === "true";
const listShown = () => windowId ? false : !listFloats() ? root.dataset.list === "open" : floating;
function drawList() {
  root.dataset.over = String(floating);
  $("veil").hidden = !floating;
  $("body").inert = floating;
  setAttr(bar.fold, "aria-expanded", listShown());
}
function foldList(show, focus = true) {
  const inside = $("chats").contains(document.activeElement);
  if (!listFloats()) { root.dataset.list = show ? "open" : "closed"; save("list", show); }
  else floating = show;
  drawList();
  if (show && listFloats() && focus && matchMedia("(hover: hover)").matches) list.find.focus();   // on a phone this opens the keyboard
  else if (!show && inside && focus) bar.fold.focus();
}

/* ---------- chat and work, side by side or one at a time ---------- */
const talkReady = () => openChat() ? talk?.chat.id === openId() : loaded && !openId();
// Team, Connections and Settings take the place of the work, with or without an open chat.
const hasWork = () => !!manage.area() || (talkReady() && work.has());
const workShown = () => hasWork() && (roomy() || side === "work");
const isDocked = () => workShown() && (!roomy() || (!manage.area() && work.wide()));
function place() {
  const shown = workShown(), float = String(!wide.matches || (shown && innerWidth < 1161));
  if (root.dataset.float !== float) { root.dataset.float = float; floating = false; }
  root.dataset.work = String(shown);
  root.dataset.docked = String(isDocked());
  chatSize.node.hidden = !shown || isDocked();
  if (!chatSize.node.hidden) chatSize.place();
  drawList();
}
async function openRun(who, back) { if (await manage.close()) { side = "work"; work.openRun(who, back); } }
const TOOLS = { ...(AWAY ? {} : { file: ["files", "top.files"], web: ["globe", "top.browser"], term: ["terminal", "top.terminal"] }), crew: ["activity", "top.crew"], flow: ["split", "top.flow"] };
async function openTool(kind, seek = "") {
  if (!TOOLS[kind]) { toast(t("away.only")); return; }
  if (!talkReady() || !await manage.close()) return;
  side = "work";
  // The browser may be in another window, which then has to look for the page.
  const other = kind === "web" && work.where("web");
  if (other) tell("seek", { id: other, who: seek });
  if (seek) work.showBrowser(); else work.bring(kind);
  dropGone(chatHere());
}
function toggleTool(kind) {
  if (windowId || !workShown() || manage.area() || !work.showing(kind)) { openTool(kind); return; }
  work.putAway(kind);
  if (work.has()) box.focus();
}
// Files deleted since they were opened lose their tab when the chat is opened again.
// Those with unsaved text stay.
async function dropGone(chat) {
  await edits;
  if (!isHere(chat)) return;
  const paths = work.files().filter((path) => !unsaved(chat.project, path));
  if (!paths.length || !chat.project) return;
  try { work.dropFiles(chat.id, (await api("files/missing", { root: chat.project, paths })).missing); } catch { /* the tab says what is wrong */ }
}
// Opens a path as an agent wrote it, such as src/export.ts:12 or only export.ts. near is the folder of the page it was in.
let openedBefore = Promise.resolve();
// web: for a web page from a message, "pane" opens it in the Browser pane and "own" in a tab of the user's own browser.
async function openPath(text, near = "", web = "") {
  // Two links pressed quickly are answered in any order. They still open in the order they were pressed.
  const before = openedBefore;
  let done;
  openedBefore = new Promise((resolve) => { done = resolve; });
  try { await openPressed(text, near, before, web); } finally { before.then(done); }   // also after a file that isn’t there
}
async function openPressed(text, near, before, web) {
  if (AWAY) { toast(t("away.only")); return; }
  const chat = chatHere(), [, path, line] = text.match(/^(.*?)(?::(\d+)(?:-\d+)?)?$/s);
  if (!talkReady()) return;
  if (!chat.project) { toast(t("file.noProject")); return; }
  const read = (wanted) => api(`files/open?${new URLSearchParams({ root: chat.project, path: wanted, group: several(chat.group) ? chat.group : "" })}`);
  let got = null;
  try {
    if (near && !isFull(path)) got = await read(near + path).catch(() => null);
    // Agents write paths from the folder they work in.
    if (!got && chat.focus && !isFull(path)) got = await read(join(chat.focus, path)).catch(() => null);
    got ||= await read(path);
    await before;
    if (got.kind === "choose") {
      const { files, more } = got;
      if (!isHere(chat) || dialogOpen()) return;
      const picked = await choose({ title: t("file.which", { file: leaf(path) }), body: more ? t("file.whichMore", { n: files.length }) : "", items: files.map((file) => ({ icon: file.dir ? "folder" : "file-code", label: foldersOf(chat).length > 1 ? `${file.folder}/${file.path}` : file.path, title: file.full, full: file.full })) });
      if (!picked) return;
      got = await read(picked.full);
    }
  } catch (error) { toast(error instanceof TypeError ? t("down.title") : error.message); return; }
  if (!isHere(chat)) return;
  const place = got.inside ? got.path : got.full;
  if (got.kind === "dir" && !placeIn(foldersOf(chat), place).folder) { toast(t("file.outside")); return; }
  if (web && got.kind !== "dir" && isWebPage(got.name)) {
    let url;
    try { ({ url } = await api(`files/page?${new URLSearchParams({ root: got.root, path: got.path })}`)); } catch (error) { toast(error instanceof TypeError ? t("down.title") : error.message); return; }
    if (web === "pane" && paneWorks()) await openWeb(url); else ownTab(url, web === "pane");
    return;
  }
  if (!await manage.close()) return;
  side = "work";
  if (got.kind === "dir") work.openFolder(place); else work.openFile(place, Number(line || 0));
}
// From the Files pane or an open file. The label appears above the message, and the keyboard stays where it is.
function addTag(path, more) {
  const tag = tagOf(foldersOf(chatHere()), path, more);
  if (!tag) { toast(t("tag.outside", { file: leaf(path) })); return; }
  box.tag(tag);
  say(t("tag.added", { file: leaf(tag.name) }));
}
async function findFiles(text) {
  const chat = chatHere();
  if (!chat.project) return [];
  const { files } = await searchAll(foldersOf(chat), text);
  return files.slice(0, 20).map((file) => ({ icon: "file-code", label: leaf(file.inner), hint: file.label, run: () => openPath(file.full) }));
}
function toChat() {
  side = "chat";
  if (roomy() && !manage.area() && work.wide()) work.toggleWide(); else draw();
  box.focus(true);
}
let chosen = null;   // the project picked on another device
const TOOL_KEYS = { file: () => keys("E", true), term: () => keys("J") };
const tabExists = (tab) => tab.startsWith("term:") ? (terminalsOf(foldersOf(chatHere())).includes(tab.slice(5)) || !terminalsLoaded) : ["crew", "flow", "web"].includes(tab) || tab.startsWith("web:") || tab.startsWith("file:") || (tab.startsWith("run:") && !!openChat() && (tab === "run:master" || talk.members.some((member) => "run:" + member.alias === tab) || talk.events.some((e) => "run:" + e.who === tab)));

/* ---------- menus ---------- */
let sideBefore = "chat";   // where a narrow window goes back to
async function openManage(area, tab, item) {
  if (!PAGES[area]) { toast(t("away.only")); return; }
  if (!manage.area()) sideBefore = side;
  if (!await manage.open(area, tab, item)) return;
  if (floating) foldList(false, false);
  side = "work";
  draw();
  manage.focus();
}
async function toggleManage(area) { if (manage.area() === area && workShown()) { if (await manage.close()) box.focus(); } else openManage(area); }
const themeButton = () => { const button = iconButton("sun-moon", t("set.theme"), () => { const { now, pick, options } = themes(); openMenu(button, options.map(([value, name, label]) => ({ icon: name, label, checked: value === now, run: () => pick(value) })), t("set.theme")); }, { "aria-haspopup": "menu", "aria-expanded": "false" }); return button; };
const showWorker = (id) => openManage("team", "workers", id);
// A link to a worker, such as from a notification. The chat behind it stays.
function followWorker(before) {
  const id = location.hash.match(/^#\/worker\/([^/]+)$/)?.[1];
  if (!id) return false;
  history.replaceState(null, "", before);
  showWorker(decodeURIComponent(id));
  return true;
}
// Opens a chat that this page may not know yet.
async function showChat(id) {
  await tick(true);
  if (openId() !== id) location.hash = `#/chat/${encodeURIComponent(id)}`; else if (await manage.close()) toChat();
}
const manageButtons = () => AWAY ? [bell(), el("span", { class: "grow" }), ...pageButtons(), themeButton()] : pageButtons();
const pageButtons = () => Object.entries(PAGES).map(([area, page]) => Object.assign(iconButton(page.icon, t(page.label), () => toggleManage(area), { "aria-pressed": "false", class: "ib mg" }), { area }));
// The frame of an installed app has the colour of the top bar.
const applyTheme = (value) => { if (value) root.dataset.theme = value; else delete root.dataset.theme; colorWindow(); };
const colorWindow = () => document.querySelector("meta[name=theme-color]").setAttribute("content", getComputedStyle($("top")).backgroundColor);
matchMedia("(prefers-color-scheme: dark)").addEventListener("change", colorWindow);
function themes() {
  const pick = (value) => { save("theme", value); applyTheme(value); };
  return { now: root.dataset.theme || "", pick, options: [["", "sun-moon", t("set.system")], ["light", "sun", t("set.light")], ["dark", "moon", t("set.dark")]] };
}
function keyRows() {
  return [
    ["top.search", keys("K")], ["pal.next", keys(".")], ["top.list", keys("B")], ["top.files", keys("E", true)], ["top.terminal", keys("J")], ["key.save", keys("S")], ["chat.stop", keys(".", true)], ["voice.talk", keys("Space", true)], ["set.keys", keys("/")],
    ["key.areas", "F6"], ["key.areasBack", MAC ? "⇧F6" : "Shift+F6"], ["chat.send", MAC ? "Return" : "Enter"], ["key.line", MAC ? "⇧Return" : "Shift+Enter"],
    ["chat.commands", "/"], ["tag.add", "@"], ["key.menu", MAC ? t("key.more") : "Shift+F10"], ["key.close", "Esc"], ["key.leaveEditor", "Esc, Tab"], ["key.leave", MAC ? "⇧Esc" : "Shift+Esc"],
  ].map(([label, combo]) => [t(label), combo]);
}
function showKeys() {
  sheet(t("set.keys"), el("dl", { class: "keys" }, ...keyRows().flatMap(([label, combo]) => [el("dt", {}, label), el("dd", {}, el("kbd", {}, combo))])));
}
function palette() {
  if (!loaded) return;
  const folders = [...new Set([group ? null : folder, ...places.folders.filter((item) => item.exists && !item.part).map((item) => item.path), ...chats.filter((chat) => !several(chat.group)).map((chat) => chat.project), ...places.nearby].filter(Boolean))];
  loadPlaces();   // for the next time
  const chat = openChat(), go = (id) => () => { if (openId() === id) box.focus(); else location.hash = `#/chat/${id}`; };
  const looks = themes().options.map(([value, name, label]) => ({ icon: name, label: t("app.theme", { theme: label }), run: () => themes().pick(value) }));
  if (AWAY) {
    openPalette([
      { icon: "plus", label: t("list.new"), run: newChat },
      { icon: "message-circle-question-mark", label: t("pal.next"), run: nextNeed },
      { icon: "calendar-clock", label: t("worker.tab"), run: () => openManage("team") },
      ...(chat && busy(chat) ? [{ icon: "circle-stop", label: t("chat.stop"), run: () => stop(chat) }] : []),
      ...chats.map((item) => ({ icon: item.archived ? "box" : "message-square", label: item.title, hint: item.project ? nameOf(item.group, item.project) : "", run: go(item.id) })),
      ...looks,
    ], async () => []);
    return;
  }
  if (windowId) {
    openPalette([
      { icon: "minimize-2", label: t("win.back"), run: leave },
      ...(work.showing("file") ? [{ icon: "save", label: t("key.save"), keys: keys("S"), run: () => work.saveFile() }] : []),
      ...Object.entries(TOOLS).map(([kind, [name, label]]) => ({ icon: name, label: t(label), keys: TOOL_KEYS[kind]?.() || "", run: () => openTool(kind) })),
      { icon: "message-circle-question-mark", label: t("pal.next"), keys: keys("."), run: nextNeed },
      ...chats.map((item) => ({ icon: "message-square", label: item.title, hint: item.project ? nameOf(item.group, item.project) : "", run: () => toMain(`#/chat/${item.id}`) })),
      ...looks,
      { icon: "keyboard", label: t("set.keys"), keys: keys("/"), run: showKeys },
    ], findFiles);
    return;
  }
  openPalette([
    { icon: "plus", label: t("list.new"), run: newChat },
    ...windowItems().map((item) => ({ ...item, hint: t("win.list") })),
    ...(chat ? [{ icon: "monitor", label: t("win.openChat"), run: () => chatWindow(chat) }] : []),
    { icon: "message-circle-question-mark", label: t("pal.next"), keys: keys("."), run: nextNeed },
    ...(chat && busy(chat) ? [{ icon: "circle-stop", label: t("chat.stop"), keys: keys(".", true), run: () => stop(chat) }] : []),
    { icon: "panel-left", label: t("pal.list"), keys: keys("B"), run: () => foldList(!listShown()) },
    ...(chat ? Object.entries(TOOLS).map(([kind, [name, label]]) => ({ icon: name, label: t(label), keys: TOOL_KEYS[kind]?.() || "", run: () => openTool(kind) })) : []),
    ...(chat ? [{ icon: "plus", label: t("term.new"), run: async () => { if (talkReady() && await manage.close()) { side = "work"; work.addTerminal(); } } }] : []),
    ...(chat && !AWAY ? [{ icon: "plus", label: t("web.add"), run: async () => { if (talkReady() && await manage.close()) { side = "work"; work.addPage(); } } }] : []),
    ...(chat && workShown() && !manage.area() && work.showing("file") ? [{ icon: "save", label: t("key.save"), keys: keys("S"), run: () => work.saveFile() }] : []),
    ...(chat && work.has() && wide.matches && !manage.area() ? [{ icon: "maximize-2", label: t("pal.wide"), run: () => work.toggleWide() }] : []),
    ...chats.map((item) => ({ icon: item.archived ? "box" : "message-square", label: item.title, hint: item.project ? nameOf(item.group, item.project) : "", run: go(item.id) })),
    ...projects.map((item) => ({ icon: "layers", label: t("app.newIn", { project: item.name }), hint: item.folders.map((part) => leaf(part.path)).join(", "), run: () => run(() => useFolder(item.folders[0].path, item.id)) })),
    ...folders.map((path) => ({ icon: "folder", label: t("app.newIn", { project: leaf(path) }), hint: path, run: () => run(() => useFolder(path)) })),
    { icon: "folder-open", label: t("project.open"), run: pickFolder },
    { icon: "plus", label: t("folders.new"), run: () => newProject() },
    ...(project() ? [{ icon: "layers", label: t(groupNow() ? "folders.menu" : "folders.addTo", { project: nameOf(groupNow(), project()) }), run: () => editFolders() }] : []),
    ...Object.entries(PAGES).flatMap(([area, page]) => Object.entries(page.tabs).map(([tab, [name, label]]) => ({ icon: name, label: t(label), hint: t(page.label), run: () => openManage(area, tab) }))),
    ...looks,
    { icon: "keyboard", label: t("set.keys"), keys: keys("/"), run: showKeys },
  ], findFiles);
}
// Goes to the next chat that needs the user, and to its first button.
function nextNeed() {
  const waiting = chats.filter(needsYou);
  if (!waiting.length && failed?.length) { showWorker(failed[0].id); return; }
  if (!waiting.length) { toast(t("say.none")); return; }
  const next = waiting[(waiting.findIndex((chat) => chat.id === openId()) + 1) % waiting.length];
  wantCard = next.id;
  if (next.id === openId()) { if (forTabs) side = "chat"; draw(); } else location.hash = `#/chat/${next.id}`;
}
async function useFolder(path, id = "") {
  // On another device the choice counts for this page only.
  if (AWAY) chosen = { folder: path, group: id };
  ({ folder, group } = chosen || await api("folders/default", { path, group: id }));
  newChat();
  draw();
}
async function pickFolder() {
  problem = t("project.choosing");
  drawNotice();
  await run(async () => {
    const { path } = await api("folders/pick", {});
    if (path) await useFolder(path);
  });
}
const loadPlaces = async () => { try { places = await api("folders"); } catch { /* the last list is good enough */ } };
// The projects with several folders as menu items, then the folders, pinned ones first.
function folderItems(here, id, use) {
  const items = (pinned) => places.folders.filter((item) => !item.part && !!item.pinned === pinned && (item.exists || !pinned)).map((item) => ({ icon: "folder", label: leaf(item.path), title: item.path, checked: !id && item.path === here, off: !item.exists, run: () => use(item.path) }));
  const [first, rest] = [items(true), items(false)];
  const named = (places.projects || []).map((item) => ({ icon: "layers", label: item.name, title: item.folders.map((part) => part.exists ? part.path : t("folders.gone", { path: part.path })).join("\n"), checked: item.id === id, off: !item.folders[0].exists && item.id !== id, run: () => use(item.folders[0].path, item.id) }));
  return [...(named.length ? [{ head: t("folders.several") }, ...named] : []), ...(first.length ? [{ head: t("project.pinned") }, ...first] : []), ...((first.length || named.length) && rest.length ? [{ head: t("project.others") }] : []), ...rest, ...(named.length || first.length || rest.length ? ["-"] : [])];
}
const pin = (path, pinned) => run(async () => {
  places = await api("folders/pin", { path, pinned });
  toast(t(pinned ? "project.isPinned" : "project.isUnpinned", { project: leaf(path) }), pinned || places.folders.some((item) => item.path === path && item.exists) ? () => pin(path, !pinned) : undefined);
});
async function projectMenu(button = bar.project) {
  await run(async () => {
    places = await api("folders");
    const here = project(), id = groupNow(), now = id ? null : places.folders.find((item) => item.path === here), lost = places.folders.filter((item) => item.pinned && !item.exists);
    if (AWAY) { openMenu(button, folderItems(here, id, (path, other) => run(() => useFolder(path, other))).filter((item, n, all) => item !== "-" || n < all.length - 1), t("top.project", { project: nameOf(id, here) })); return; }
    openMenu(button, [
      { icon: "plus", label: t("folders.new"), run: () => newProject(button) },
      ...(here ? [{ icon: "layers", label: t(id ? "folders.menu" : "folders.addTo", { project: nameOf(id, here) }), run: () => editFolders(here, id, button) }] : []),
      "-",
      ...folderItems(here, id, (path, other) => run(() => useFolder(path, other))),
      { icon: "folder-open", label: t("project.open"), run: pickFolder },
      ...(here && !id && now?.exists !== false ? [{ icon: now?.pinned ? "x" : "arrow-up", label: t(now?.pinned ? "project.unpin" : "project.pin", { project: leaf(here) }), run: () => pin(here, !now?.pinned) }] : []),
      ...lost.map((item) => ({ icon: "x", label: t("project.unpinLost", { project: leaf(item.path) }), title: item.path, run: () => pin(item.path, false) })),
    ], t("top.project", { project: nameOf(id, here) }));
  });
}
const newProject = (button = bar.project) => run(async () => {
  const saved = await foldersDialog({ id: "", name: "", folders: [] });
  button.focus();
  if (!saved) return;
  await tick(true);   // the page has to know the project before it can show its name
  await useFolder(saved.folders[0].path, saved.id);
  loadPlaces();
  toast(t("folders.ready", { project: saved.name }));
});
// The folders of a project, the one on screen unless another is given. Its chats come along when it becomes one with several.
const editFolders = (here = project(), id = groupNow(), button = bar.project) => run(async () => {
  places = await api("folders");
  const before = nameOf(id, here), was = places.projects.find((item) => item.id === id);
  const saved = await foldersDialog(was || { id: "", name: leaf(here), folders: [{ path: here, note: "", exists: places.folders.find((item) => item.path === here)?.exists !== false }] });
  button.focus();
  if (!saved) return;
  if (saved.removed) {
    const own = (await api("variables")).variables.filter((item) => item.places.length === 1 && item.places[0] === `project:${id}`).map((item) => item.name).join(", ");
    const folder = leaf(was.folders[0].path), body = t("folders.forgetText", { folder });
    const said = await ask({ title: t("folders.forgetTitle", { project: before }), body: own ? `${body} ${t("var.forget", { names: own, folder })}` : body, yes: t(own ? "var.forgetAll" : "folders.forget"), no: own ? t("var.forgetKeep") : "", bad: true });
    if (said === null) return;
    await api(`projects/${id}${own && said !== false ? "?variables_too=true" : ""}`, {}, { method: "DELETE" });
  }
  await tick(true);
  loadPlaces();
  toast(saved.removed ? t("folders.forgotten", { project: before }) : t("folders.saved", { project: saved.name }));
});
// Moves an existing chat to another folder. Its agents start over there and read the chat first.
async function moveChat(chat, path, id = "", focus = "") {
  const from = chat.project, old = several(chat.group) ? chat.group : "", was = chat.focus;
  if (!path || (path === from && id === old)) return;
  const moved = await run(async () => { await api(`chats/${chat.id}/folder`, { path, group: id }); if (focus) await api(`chats/${chat.id}/focus`, { path: focus }); await tick(true); });
  if (!moved) return;
  toast(t("project.moved", { chat: chat.title, project: nameOf(id, path) }), from ? () => moveChat({ ...chat, project: path, group: id, focus }, from, old, was) : undefined);
  if (openId() === chat.id) dropGone(openChat());
}
const moveMenu = (chat, button, at) => run(async () => {
  places = await api("folders");
  const other = async () => {
    problem = t("project.choosing");
    drawNotice();
    let path = null;
    if (await run(async () => { ({ path } = await api("folders/pick", {})); })) await moveChat(chat, path);
  };
  openMenu(button, [...folderItems(chat.project, several(chat.group) ? chat.group : "", (path, id) => moveChat(chat, path, id)), { icon: "folder-open", label: t("project.open"), run: other }], t("project.move"), at);
});

function chatMenu(chat, button, at) {
  if (!chat) return;
  const act = (path, body) => () => run(async () => { await api(`chats/${chat.id}/${path}`, body); await tick(true); });
  const worker = chat.worker && !windowId ? [{ icon: "calendar-clock", label: t("worker.look"), run: () => showWorker(chat.worker) }] : [];
  if (AWAY) { if (busy(chat) || worker.length) openMenu(button, [...(busy(chat) ? [{ icon: "circle-stop", label: t("list.stop"), run: () => stop(chat) }] : []), ...worker], t("list.more", { chat: chat.title }), at); return; }
  openMenu(button, [
    { icon: "pencil", label: t("list.rename"), run: async () => {
      const title = await ask({ title: t("list.renameTitle"), label: t("list.name"), value: chat.title, yes: t("list.rename") });
      if (title && title !== chat.title && await act("title", { title })()) toast(t("toast.renamed", { name: title }), act("title", { title: chat.title }));
    } },
    { icon: "folder", label: t("project.move"), off: busy(chat), run: () => moveMenu(chat, button, at) },
    ...worker,
    ...(windowId ? [] : [{ icon: "monitor", label: t("win.open"), run: () => chatWindow(chat) }]),
    { icon: "circle-stop", label: t("list.stop"), off: !busy(chat), run: () => stop(chat) },
    { icon: "box", label: t(chat.archived ? "list.unarchive" : "list.archive"), run: async () => {
      const was = chat.archived;
      if (await act("archive", { value: !was })()) toast(t(was ? "toast.unarchived" : "toast.archived", { name: chat.title }), act("archive", { value: was }));
    } },
    "-",
    { icon: "trash-2", label: t("list.delete"), bad: true, run: async () => {
      const yes = await ask({ title: t("var.deleteTitle", { name: chat.title }), body: t("list.deleteBody"), yes: t("list.delete"), bad: true });
      if (yes !== null && await act("delete", {})()) { forgetView(chat.id); for (const item of windows()) if (item.chat === chat.id) dropWindow(item.id); toast(t("toast.deleted", { name: chat.title })); }
    } },
  ], t("list.more", { chat: chat.title }), at);
}

/* ---------- sending ---------- */
// From another device, a message can wait until the computer answers again. Then {waits: true, over} comes back.
async function deliver(chat, path, body, more) {
  if (!AWAY) return { got: await api(path, body) };
  const how = await post(chat, path, body, more);
  if (how.error) throw how.error;
  return how;
}
// tagged: the files as the message box shows them, to put them back there.
// start: {flow, instead} for a message that starts a flow.
async function send(text, files, spoken, tagged, start = {}) {
  const chat = openChat(), more = { text, tagged, start: flowOf(chat?.id || NEW) };
  // The picture is what a flow is about, so it opens where there is room.
  const show = () => { if (start.flow && roomy() && !work.showing("flow")) openTool("flow"); };
  return run(async () => {
    if (chat) {
      const { waits } = await deliver(chat.id, `chats/${chat.id}/send`, { message: text, files, ...start }, more);
      heardFrom(chat.id, spoken);
      if (waits) return;
      if (chat.id === openId()) show();
    } else {
      const from = foldersOf(chatHere())[0]?.path || "", { got, waits } = await deliver(NEW, "chats", { message: text, files, project: folder, group: groupNow(), focus: focusNow(), models: newModels, ...start }, more), made = got?.chat;
      newModels = {};
      newFocus = { group: "", path: "" };
      if (waits) return;
      heardFrom(made.id, spoken);
      await tick(true);
      const first = await api(`chats/${made.id}`).catch(() => null);
      work.adopt(made.id, from);   // what was open beside the new chat stays open
      if (!openId()) { talk = first; location.hash = `#/chat/${made.id}`; show(); }
    }
    await tick(true);
    log.toEnd();
  });
}
// Returns true once it is sent, from the open chat or from the list of chats that need the user.
// question.asked is set for an agent's question. Everything else is a message to the master.
// again: the message goes on with the last request, with everything that was tagged for it.
async function answer(chat, question, text, files = [], again = false) {
  const agent = agentName(question.who || chat.last_who), here = chat.id === openId();
  let later = null;
  const sent = await run(async () => {
    try {
      const how = await deliver(chat.id, ...(question.asked ? [`chats/${chat.id}/agents/${encodeURIComponent(question.who)}/answer`, { text, files, asked: question.asked }] : [`chats/${chat.id}/send`, { message: text, files, again }]), { text });
      if (how.waits) later = how.over;
    } finally { if (!later) await tick(true); }
  });
  if (later) return !!(await later).got;   // the card stays locked until then
  if (sent && "spoken" in question) heardFrom(chat.id, question.spoken);
  if (sent && here) { say(t("say.sent", { agent })); log.toEnd(); }
  else if (sent) toast(t("toast.answered", { agent, chat: chat.title }));
  return sent;
}
async function answerHere(text, question = {}, files = [], again = false) {
  const sent = await answer(openChat(), question, text, files, again);
  if (sent) box.focus(true);
  return sent;
}
// Messages that waited for the computer: they arrived, or go back to the message box.
watchOutbox({
  changed: () => draw(),
  async arrived(item, { chat }) {
    await tick(true);
    if (item.chat !== NEW) return;
    if (!openId() && !listShown()) location.hash = `#/chat/${chat.id}`; else toast(t("out.sent", { chat: chat.title }));
  },
  // The card of a question still has the words. After a reload, nobody else has them.
  refused({ chat, text, tagged, start }, error, live) {
    if (tagged || !live) {
      setDraft(chat, [text, draftOf(chat)].filter(Boolean).join("\n\n"));
      setTags(chat, [...(tagged || []), ...tagsOf(chat)]);
      if (start) setFlow(chat, start);
      box.follow();
    }
    if (error) { problem = error.message; drawNotice(); }
  },
});
// A request also counts as running while it waits for the user to decide about a stopped agent.
const busy = (chat) => !!chat.working || held(chat);
async function stop(chat) {
  if (!chat || !busy(chat)) return;
  const team = chat.working?.all || chat.jobs;
  // Here a message to the master is what makes the team go on.
  const resume = async () => { if (await run(async () => { await api(`chats/${chat.id}/send`, { message: t("job.goOn"), again: true }); await tick(true); }) && chat.id === openId()) log.toEnd(); };
  if (await run(async () => { await api(`chats/${chat.id}/stop`, {}); await tick(true); }))
    toast(team.length > 1 ? t("toast.stoppedMany", { n: team.length }) : t("toast.stopped", { agent: agentName(team[0].who) }), resume, "toast.resume");
}
/* ---------- one agent of a request ---------- */
async function act(who, action, chat = openChat(), body = {}) {
  let got = null;
  const done = await run(async () => {
    try { got = await api(`chats/${chat.id}/agents/${encodeURIComponent(who)}/${action}`, body); } finally { await tick(true); }
  });
  if (done && action === "stop") toast(t("toast.stopped", { agent: agentName(who) }), () => act(who, "resume", chat), "toast.resume");
  if (done && action === "give") say(t("job.given", { agent: agentName(who), other: agentName(got.to) }));
  // The button that was pressed is gone now.
  if (done && document.activeElement === document.body) box.focus(true);
  return done;
}
async function giveMenu(who, button, all = false, chat = openChat()) {
  let members = membersNow();
  if (chat.id !== openId()) try { ({ members } = await api(`chats/${chat.id}`)); } catch { members = []; }
  const job = chat.jobs?.find((item) => item.who === who), copies = new Set(members.filter((member) => member.copy_of).map((member) => member.alias));
  const own = members.find((member) => member.alias === who)?.copy_of || who;
  const team = [...new Set([...presets().filter((agent) => !agent.master).map((agent) => agent.name), ...members.map((member) => member.alias)])].filter((name) => !["master", who, own].includes(name) && !copies.has(name));
  const working = chat.working?.all?.find((item) => item.who === who);
  const others = chat.working?.all?.some((item) => item.who !== who) || chat.jobs?.some((item) => item.who !== who && ["stopped", "asking", "sign"].includes(item.state));
  const alone = new Set(others ? presets().filter((agent) => agent.parallel === false).map((agent) => agent.name) : []);
  openMenu(button, [
    ...(all ? [...(working?.silent ? [{ icon: "activity", label: t("job.wait"), run: () => act(who, "wait", chat) }] : []), ...(["stopped", "asking", "sign"].includes(job?.state) ? [{ icon: "arrow-right", label: t("job.skip"), run: () => act(who, "skip", chat) }] : []), { icon: "scroll-text", label: t("fail.open"), run: () => openRun(who) }] : []),
    ...(who === "master" ? [] : [...(all ? ["-"] : []), { head: t("fail.give") }, ...(team.length ? team.map((name) => ({ icon: "bot", label: agentName(name), off: alone.has(name), title: alone.has(name) ? t("job.alone") : null, run: () => act(who, "give", chat, { to: name }) })) : [{ icon: "bot", label: t("crew.none"), off: true, run() {} }])]),
  ], t(all ? "crew.more" : "fail.give", { agent: agentName(who) }));
}
// Every agent the signed-out provider pauses goes on with another one.
async function swap(team, provider, chat = openChat()) {
  for (const who of team) {
    if (!await act(who, "swap", chat, { to: provider })) return false;
    toast(t("toast.swap", { agent: agentName(who), provider: NAMES[provider] }));
  }
  return true;
}
// A page the user took over in the Browser pane, which an agent waits for.
const handPage = (who, chat = openChat()) => run(async () => { await api(`chats/${chat.id}/pages/hand`, { who }); await tick(); return true; });
async function showPage(who, chat = openChat()) {
  if (chat.id !== openId()) {
    const there = new Promise((done) => addEventListener("hashchange", done, { once: true }));
    location.hash = `#/chat/${encodeURIComponent(chat.id)}`;
    await there;
  }
  lookFor(who);
  await openTool("web", who);
  draw();
}
const membersNow = () => talkReady() ? talkHere().members : [];
function getModel(who) {
  const chat = openChat(), saved = (chat ? chat.models : newModels)?.[who];
  return { choice: typeof saved === "string" ? { model: saved } : saved, own: membersNow().find((member) => member.alias === who) };
}
// Everyone but the master: the team's agents, and those that joined this chat.
const getTeam = () => [...new Set([...presets().filter((agent) => !agent.master).map((agent) => agent.name), ...membersNow().map((member) => member.alias)])].filter((who) => who !== "master");
const setModel = (who, choice) => {
  const chat = openChat();
  if (!chat) { newModels[who] = choice; return; }
  return run(async () => {
    const { models } = await api(`chats/${chat.id}/model`, { agent: who, ...choice }), now = chats.find((item) => item.id === chat.id);   // the list may have been read again meanwhile
    if (now) now.models = models;
  });
};

const getFocus = () => { const chat = chatHere(); return { folders: foldersOf(chat), path: focusNow(), busy: busy(chat) }; };
function setFocus(path) {
  const chat = openChat();
  if (!chat) { newFocus = { group: groupNow(), path }; draw(); return; }
  run(async () => { await api(`chats/${chat.id}/focus`, { path }); await tick(true); });
}

/* ---------- drawing ---------- */
function build() {
  const fold = iconButton("panel-left", `${t("top.list")} (${keys("B")})`, () => foldList(!listShown()), { "aria-controls": "chats" });
  const projectName = el("span", { class: "el" }), chatName = el("span", { class: "el" });
  const projectButton = el("button", { type: "button", class: "pick project", "aria-haspopup": "menu", "aria-expanded": "false", onclick: () => menuOpen() ? closeMenu() : projectMenu() }, icon("folder"), projectName, icon("chevron-down"));
  const settings = el("span", { class: "row settings", role: "group", "aria-label": t("app.manage") }, ...(AWAY ? [] : manageButtons()));
  const chatButton = el("button", { type: "button", class: "pick", "aria-haspopup": "menu", "aria-expanded": "false", onclick: () => chatMenu(openChat(), chatButton) }, icon("message-square"), chatName, icon("chevron-down"));
  needs = needsButton({ onAnswer: answer, onDone: () => box.focus(true), onAct: act, onGive: giveMenu, onSwap: swap, onHand: handPage, onShow: showPage, onWorker: showWorker, place: placeOf });
  const search = iconButton("search", `${t("top.search")} (${keys("K")})`, palette, { class: "ib search" });
  const back = iconButton("message-square", t("top.back"), () => { if (forTabs && side === "chat") { side = "work"; draw(); work.areas()[0]?.enter(); } else toChat(); }, { "aria-pressed": "false" });
  const toolButtons = Object.entries(TOOLS).map(([kind, [name, label]]) => Object.assign(iconButton(name, t(label), () => toggleTool(kind), { "aria-pressed": "false" }), { kind }));
  for (const button of toolButtons) if (TOOL_KEYS[button.kind]) button.title += ` (${TOOL_KEYS[button.kind]()})`;
  const tools = el("div", { class: "row tooling", role: "group", "aria-label": t("app.tools") }, back, ...toolButtons);
  const ownWindows = iconButton("monitor", t("win.list"), () => windowMenu(), { "aria-haspopup": "menu", "aria-expanded": "false", hidden: true });
  const door = iconButton("smartphone", t("dev.isOn"), () => openManage("set", "devices"), { hidden: true, class: "ib door" });
  bar = { door, back, toolButtons, tools, chat: chatButton, fold, project: projectButton, projectName, chatName, windows: ownWindows };
  if (windowId) {
    $("top").append(chatButton, el("span", { class: "grow" }), back, el("button", { type: "button", class: "tb small", title: t("win.backNote"), onclick: leave }, icon("minimize-2"), t("win.back")));
  } else $("top").append(...[logo("symbol")].filter(Boolean), fold, projectButton, el("span", { class: "mute slashed", "aria-hidden": "true" }, "/"), chatButton, el("span", { class: "grow" }), needs.button, door, ownWindows, search, settings, tools);
  list = chatList($("chats"), { onNew: newChat, manageButtons, onMenu: chatMenu, onFolders: editFolders, onProject: newProject, onNewIn: (item) => run(() => useFolder(item.folders[0].path, item.id)) });
  const start = startView({ onChoose: pickFolder, onProject: newProject, onPick: (button) => menuOpen() ? closeMenu() : projectMenu(button), onSeed: (text) => box.seed(text), onProviders: () => openManage("conn", "prov"), getFocus, setFocus }), name = el("h1", { class: "sr" });
  view = { start, name };
  down = downScreen({ onTry: () => tick(true) });
  log = conversation({ onAnswer: answerHere, onOpenRun: openRun, onAct: act, onGive: giveMenu, onSwap: swap, onHand: handPage, onShow: showPage, onFlow: toFlow, onFlows: () => openManage("team", "flows"), onWorker: windowId ? (id) => toMain(`#/worker/${encodeURIComponent(id)}`) : showWorker, onEditWorker: windowId || AWAY ? null : (id) => openManage("team", "workers", { edit: id }), showChat, place: () => placeOf() });
  docked = dock({ onAnswer: answerHere, onOpen: toChat, place: () => placeOf() });
  work = workArea({ group: groupNow, narrow: () => !roomy(), onBack: leave, onChange: draw, onEmpty: () => { if (forTabs) { leave(); return; } side = "chat"; draw(); box.focus(); }, onStop: () => stop(openChat()), onAct: act, onGive: giveMenu, onQuestion: (who) => { if (isDocked() || !roomy()) toChat(); log.focusCard(who); }, onFile: (path) => work.openFile(path), onTag: addTag });
  manage = manageArea({ onChange: () => {
    const left = !manage.area() && manage.node.contains(document.activeElement);
    if (!manage.area()) side = work.has() ? sideBefore : "chat";
    draw();
    if (left) box.focus();
  }, tools: { project, group: groupNow, themes, keyRows, toFlow, showChat, onSkills: () => box.skills() } });
  const body = $("body"), chatPart = el("section", { class: "chat", "aria-label": t("top.back") });
  // The work side keeps at least 500 pixels.
  chatSize = grip({ label: t("pane.chatWidth"), key: "chatWidth", normal: 440, limits: () => [400, Math.max(400, body.clientWidth - 505)], apply: (size) => root.style.setProperty("--chat", size + "px") });
  toastFocus(() => { if (forTabs && side === "work") work.areas()[0]?.enter(); else box.focus(true); });
  box = composer({ onSend: send, onStop: () => stop(openChat()), onFlows: () => openManage("team", "flows"), getModel, setModel, getTeam, getFocus, setFocus, place: () => placeOf() });
  outs = outbox();
  chatPart.append(start.node, name, log.node, docked.node, outs.node, box.node);
  body.append(chatPart, chatSize.node, work.node, manage.node);
  $("veil").addEventListener("click", () => foldList(false));
}
function draw() {
  if (!loaded) return;
  const chat = openChat(), where = project(), parts = several(groupNow())?.folders, name = nameOf(groupNow(), where);
  setText(bar.projectName, name);
  bar.project.querySelector("use").setAttribute("href", `/static/app/icons.svg#i-${several(groupNow()) ? "layers" : "folder"}`);
  setAttr(bar.project, "aria-label", t("top.project", { project: name }));
  setAttr(bar.project, "title", parts ? parts.map((item) => item.path).join("\n") : where || name);
  setText(bar.chatName, chat ? chat.title : t("list.new"));
  setAttr(bar.chat, "aria-label", t("top.chat", { chat: chat ? chat.title : t("list.new") }));
  bar.chat.disabled = !chat || (AWAY && !busy(chat) && !chat.worker);   // nothing else in its menu works there
  const ready = talkReady(), here = chatHere();
  // The chat moved to another project, or the last tab is gone.
  if (windowId && ready && windowOf() && !leaving && (windowOf().root !== (foldersOf(here)[0]?.path || "") || (forTabs && !tabsOf(windowOf()).length))) { leave(); return; }
  if (ready && work.use(here.id, tabExists, foldersOf(here))) dropGone(here);
  const dockIt = isDocked();
  view.start.draw(!chat && !dockIt, where, name);
  work.node.hidden = !workShown() || !!manage.area();
  manage.node.hidden = !workShown() || !manage.area();
  for (const button of document.querySelectorAll(".mg")) setAttr(button, "aria-pressed", workShown() && manage.area() === button.area);
  bar.back.hidden = roomy() || !hasWork();
  bar.windows.hidden = !windows().length;
  setAttr(bar.back, "aria-pressed", side === "chat");
  for (const button of bar.toolButtons) setAttr(button, "aria-pressed", workShown() && !manage.area() && work.showing(button.kind));
  view.name.hidden = !chat;
  log.node.hidden = !chat || dockIt;
  setText(view.name, chat ? chat.title : "");
  // Until its messages arrive, a chat is empty: never show another chat's messages under its name.
  if (chat) log.draw(chat, ready ? talk.events : null);
  docked.draw(chat, dockIt);
  place();
  if (workShown() && !manage.area()) work.draw({ chat: here, talk: talkHere(), folders: foldersOf(here), crew: crewOf(here, talkHere(), presets()) }); else work.rest();
  outs.draw(here.id);
  box.open(here.id);
  box.draw(!!chat && busy(chat));
  const past = pastShifts(chats), unread = chats.reduce((sum, item) => sum + (item.archived || past.has(item.id) ? 0 : item.unread), 0);
  if (forTabs) document.title = `${work.title()} – ${chat ? chat.title : t("list.new")} – stationcrew`;
  else document.title = `${unread ? `(${unread}) ` : ""}${chat ? chat.title : t("list.new")} – stationcrew`;
  list.update(chats, chat?.id || "", projects);
  needs.draw(chats, failed || []);
  if (!windowId) badge(chats.filter(needsYou).length + (failed?.length || 0));
  if (chat && wantCard === chat.id && talk?.chat.id === chat.id) { wantCard = ""; if (!(dockIt ? docked : log).focusCard()) box.focus(); }
}

/* ---------- saying what happened ---------- */
let known = null;   // chat -> how far it was when last looked at
const asked = (agent, text, options = []) => [`${t("ask.title", { agent })}:`, text, ...(options.length ? [t("ask.options"), ...options.map((option, i) => `${i + 1}: ${option}`)] : [])].join("\n\n");
// The open chat is read after the list, so it can already show more than the list has counted.
const howFar = (chat) => talk?.chat.id === chat.id ? talk.chat.count : chat.count;
function announce() {
  const before = known;
  known = new Map(chats.map((chat) => [chat.id, { count: howFar(chat), updated: chat.updated, silent: silent(chat).map((agent) => agent.who), signs: signs(chat).map((sign) => sign.provider), pages: pagesOf(chat) }]));
  if (!before) return;
  const quiet = windowId && !document.hasFocus();   // the main window says it already
  for (const chat of chats) {
    const old = before.get(chat.id) || { count: 0, updated: "" }, here = talk?.chat.id === chat.id, aloud = reads(chat.id, !windowId);
    if (quiet && !aloud) continue;
    const from = here ? "" : `${t("aloud.from", { chat: plain(chat.title) })}\n\n`;
    // For a screen reader, and aloud: the words of the message instead of the whole line where there are some.
    const tellNow = (line, words = "") => { if (!quiet) sayNow(line); if (aloud) read(words ? from + words : line); };
    for (const agent of silent(chat)) if (!old.silent?.includes(agent.who)) tellNow(t("say.silent", { agent: agentName(agent.who), chat: chat.title }));
    for (const sign of signs(chat)) if (!old.signs?.includes(sign.provider)) tellNow(`${signText(sign)}: ${chat.title}`);
    for (const who of pagesOf(chat)) if (!old.pages?.includes(who)) tellNow(`${pageText(who)} ${chat.title}`);
    if (howFar(chat) <= old.count) continue;
    // The list has every open question, and only the latest message.
    const asks = here ? [] : questions(chat).filter((question) => question.asked > old.count);
    for (const question of asks) tellNow(t("say.ask", { agent: agentName(question.who), chat: chat.title, question: plain(question.text) }), asked(agentName(question.who), question.text, question.options));
    // The open chat has every event. For the others, the list has the latest one.
    const news = here ? talk.events.filter((e) => e.n > old.count) : chat.updated === old.updated ? []
      : [{ kind: chat.last_kind, who: chat.last_who, text: chat.last_text, outcome: chat.last_outcome }];
    for (const e of news) {
      if (e.kind === "ask" && asks.some((question) => question.who === e.who)) continue;
      const agent = agentName(e.who), values = { agent, chat: chat.title };
      const failed = (e.kind === "result" || e.kind === "stopped") && endOf(e.kind, e.outcome, e.text) === "fail";
      if (failed) tellNow(t("say.fail", { ...values, reason: plain(e.text) }), e.text);
      else if (e.kind === "ask") tellNow(t("say.ask", { ...values, question: plain(e.question || e.text) }), asked(agent, e.question || e.text, e.options));
      else if (e.kind === "result" && endOf(e.kind, e.outcome, e.text) === "ok") { if (!quiet) say(t("say.finished", values)); }
      else if (e.kind === "reply") {
        if (!quiet) say(t("say.reply", values) + (here ? `: ${plain(e.text)}` : ""));
        if (aloud && e.who === "master") read(from + e.text);
      }
    }
  }
}
// Puts a flow into the message box, to start or change it. While the team is at work in this chat, into a new one.
async function toFlow(choice) {
  if (!await manage.close()) return;
  const chat = openChat();
  if (chat && (chat.working || chat.jobs?.length)) { setFlow(NEW, choice.make ? choice : { ...choice, instead: {} }); newChat(); } else box.flow(choice);
  toChat();
}
function newChat() {
  if (location.hash === "#/new") opened(); else location.hash = "#/new";
}
function opened() {
  closeMenu(false);
  if (floating !== listFirst()) foldList(!floating, false);
  if (manage.area() && !manage.dirty()) manage.close(true);   // unsaved changes stay open beside the chat
  view.start.again();
  side = "chat";
  if (wantCard !== openId()) wantCard = "";
  if (!wantCard) box.focus();
  draw();
  tick(true);
}

/* ---------- keeping up with the server ---------- */
let current = null, failures = 0, reached = load("reached") || 0, noted = 0;
// One check at a time. After an action, wait for the running check and then look again.
async function tick(again = false) {
  if (current) { if (!again) return current; await current; if (current) return current; }
  current = check().finally(() => { current = null; });
  return current;
}
async function loadTalk() {
  const chat = openChat();
  if (!chat) { talk = null; return; }
  if (talk?.chat.id !== chat.id || talk.chat.count !== chat.count) talk = await api(`chats/${chat.id}`);
  if (chat.unread && !document.hidden && (AWAY || document.hasFocus()) && !(forTabs && side === "work")) {
    await api(`chats/${chat.id}/read`, { upto: talk.chat.count });
    chat.unread = 0;
  }
}
async function check() {
  try {
    const data = await api("chats");
    await loadViews();
    if (!loaded) box.follow();   // a draft from another browser
    chats = data.chats;
    ({ folder, group, projects } = data);
    const before = failed;
    failed = data.workers;
    if (before && !windowId) for (const one of failed) if (!before.some((other) => other.id === one.id)) toast(t("worker.wasOff", { name: one.name }), () => showWorker(one.id), "worker.show");
    if (AWAY && chosen) ({ folder, group } = chosen);
    bar.door.hidden = !data.outside || AWAY;
    if (version && data.version !== version) updated = true;
    version = data.version;
    loaded = true;
    failures = 0;
    lost = "";
    reached = Date.now();
    if (AWAY && reached - noted > 30000) save("reached", noted = reached);
    if (down.shown() && AWAY) { loadModels(draw); loadPlaces(); }   // they could not be asked before
    down.hide();
    if (windowId) keepWindow(); else if (openId() && !openChat()) location.replace("#/new");
    for (const item of windows()) if (!windowId && item.chat !== NEW && !chats.some((chat) => chat.id === item.chat)) dropWindow(item.id);
    callRoll();
    await loadTalk();
    announce();
    if (chats.some((chat) => signs(chat).length)) pollSignIns();
    draw();
    sendViews();
    sendEdits();
    sendWaiting();
  } catch (error) {
    failures += 1;
    if (error.status === 401) lost = t("app.signedOut");
    else if (error instanceof TypeError) {
      // On another device, what is there can still be read. That happens a lot there: the VPN is off, or the computer sleeps.
      if (AWAY && loaded) { if (failures > 1) lost = t("away.lost", { at: moment(reached) }); }
      else if (failures > 1 || AWAY) { problem = ""; down.show(AWAY ? reached && moment(reached) : startCommand); }
    }
    else { console.error(error); lost = error.message; }
    if (!(error instanceof TypeError)) down.hide();   // it answers again, if only to say no
  }
  drawNotice();
}

// F6 walks through the areas that are on screen.
function moveArea(step) {
  const areas = floating ? [] : [...(forTabs && side === "work" ? [] : [[$("body").querySelector(".chat"), () => box.focus(true)]]), ...(manage.area() ? (workShown() ? [[manage.node, manage.focus]] : []) : work.areas().map((pane) => [pane.node, () => pane.enter()]))];
  if (listShown()) areas.push([$("chats"), () => ($("chats").querySelector("[aria-current]") || list.find).focus()]);
  const now = areas.findIndex(([node]) => node.contains(document.activeElement));
  areas[now < 0 ? 0 : (now + step + areas.length) % areas.length][1]();
}

await Promise.all([loadTexts(), loadLogos()]);
const edits = loadEdits();
watchDocs(() => draw());
watchTerminals(() => { terminalsLoaded = true; draw(); });
// Links to a chat on the old page.
if (/^#chat\//.test(location.hash)) history.replaceState(null, "", location.hash.replace("#", "#/"));
const wanted = /^#\/worker\//.test(location.hash) && location.hash;
if (wanted) history.replaceState(null, "", "#/new");
build();
box.open(openId() || NEW);   // before the chats are here, so that what the user writes until then is kept
watchViews((id) => { if (id) work.reload(id); else box.follow(); });
watchWindows(() => { if (windowId && !windowOf()) keepWindow(); else if (loaded) { work.reload(openId() || NEW); drawNotice(); } }, () => { flushDocs().then(shut); });
hearStorage("theme", () => applyTheme(load("theme")));
hear("changed", () => tick());
if (windowId) hear("seek", ({ id, who }) => { if (id === windowId) { lookFor(who); work.showBrowser(); } });
else hear("go", ({ hash }) => { location.hash = hash; tell("went"); window.focus(); });
colorWindow();
drawList();
wide.addEventListener("change", () => { closeMenu(false); floating = false; });
addEventListener("resize", draw);
addEventListener("hashchange", (e) => {
  if (!windowId) { if (!followWorker(new URL(e.oldURL).hash || "#/new")) opened(); return; }
  const to = location.hash;
  if (to.startsWith("#/window/")) return;
  history.replaceState(null, "", `#/window/${windowId}`);   // this window stays with its chat
  toMain(to);
});
// Links to websites and web pages in messages and full runs open in the Browser pane.
const inMessage = (link) => link?.closest("[role=log] .md") ? link : null;
const plainClick = (e) => e.type !== "click" || (e.button === 0 && !e.ctrlKey && !e.metaKey && !e.shiftKey && !e.altKey);
const isWebPage = (path) => /\.html?$/i.test(path);
const pageLink = (link) => inMessage(link) && isWebPage(link.dataset.path.replace(/:\d+(?:-\d+)?$/, "")) ? link : null;
// Asked once at the start, because the user's own browser only opens a tab while the click is still being handled.
let paneReady = null;
const paneWorks = () => !AWAY && !!TOOLS.web && paneReady !== false;
async function openWeb(url) {
  if (!talkReady() || !await manage.close()) return;
  side = "work";
  work.openAddress(url);
}
function ownTab(url, instead) {
  window.open(url, "_blank", "noopener");
  if (instead) toast(t("web.noPane"));
}
// File paths in messages, full runs and formatted files.
function followPath(e) {
  const attached = e.type === "click" && !e.ctrlKey && !e.metaKey && !e.shiftKey && e.target.closest?.("a[data-attached]"), chat = attached && openChat();
  // The chat knows where its files are now. Without a project there is no Files pane, and the link opens a tab.
  if (chat?.project && chat.attachments && !AWAY) { e.preventDefault(); openPath(join(chat.attachments, attached.dataset.attached)); return; }
  const site = e.type === "click" && inMessage(e.target.closest?.("a[href]"));
  if (site && /^https?:/i.test(site.href)) {
    if (!plainClick(e)) return;   // the user's own browser, as the link says
    if (paneWorks()) { e.preventDefault(); openWeb(site.href); } else toast(t("web.noPane"));
    return;
  }
  const link = e.target.closest?.("a[data-path]");
  if (!link || (e.type === "keydown" && e.key !== "Enter")) return;
  e.preventDefault();
  openPath(link.dataset.path, link.closest("[data-dir]")?.dataset.dir, pageLink(link) ? (plainClick(e) ? "pane" : "own") : "");
}
addEventListener("click", followPath);
// The middle button opens a web page from a message in the user's own browser, as it does a link to a website.
addEventListener("auxclick", (e) => {
  const link = e.button === 1 && pageLink(e.target.closest?.("a[data-path]"));
  if (!link) return;
  e.preventDefault();
  openPath(link.dataset.path, link.closest("[data-dir]")?.dataset.dir, "own");
});
addEventListener("keydown", (e) => {
  if (e.target.closest?.(".screen") && !appKey(e)) return;   // the shell's own keys
  const mod = MAC ? e.metaKey : e.ctrlKey, saving = mod && !e.shiftKey && !e.altKey && e.key.toLowerCase() === "s";
  if (saving) e.preventDefault();   // never the browser's own window for saving the page
  if (dialogOpen()) return;
  followPath(e);
  if (saving && workShown() && !manage.area()) work.saveFile();
  if (e.key === "Escape") {
    if (menuOpen()) { e.preventDefault(); closeMenu(); } else if (floating) { e.preventDefault(); foldList(false); }
  } else if (mod && e.shiftKey && !e.altKey && e.code === "Period") {
    e.preventDefault();
    stop(openChat());
  } else if (mod && e.shiftKey && !e.altKey && e.code === "Space") {
    e.preventDefault();
    if (e.repeat) return;
    closeMenu(false);
    const mic = micAt(document.activeElement);
    if (mic) mic.toggle(); else box.dictate();
  } else if (mod && e.shiftKey && !e.altKey && e.code === "KeyE") {
    e.preventDefault();
    closeMenu(false);
    toggleTool("file");
  } else if (mod && !e.shiftKey && !e.altKey && ["k", ".", "/"].includes(e.key.toLowerCase())) {
    e.preventDefault();
    closeMenu();
    ({ k: palette, ".": nextNeed, "/": showKeys })[e.key.toLowerCase()]();
  } else if (mod && !e.shiftKey && !e.altKey && e.key.toLowerCase() === "j") {
    e.preventDefault();
    closeMenu(false);
    toggleTool("term");
  } else if (e.key === "F6" && !mod && !e.altKey) {
    e.preventDefault();
    closeMenu(false);
    moveArea(e.shiftKey ? -1 : 1);
  } else if (mod && !e.shiftKey && !e.altKey && e.key.toLowerCase() === "b") {
    e.preventDefault();
    closeMenu(false);
    if (!windowId) foldList(!listShown());
  }
});
keepPage();
fitKeyboard();
if (listFirst()) foldList(true, false);
if (!AWAY) await loadTerminals();
await tick();
if (forTabs) work.areas()[0]?.enter(); else box.focus();
if (wanted && !windowId) { history.replaceState(null, "", wanted); followWorker("#/new"); }
// Which windows are still open? Three quick questions, so the notice about the others comes soon.
if (windows().length) for (const wait of [300, 600, 900]) setTimeout(() => { callRoll(); drawNotice(); }, wait);
loadModels(draw);
loadPlaces();
if (!AWAY) api("browser").then(({ ok }) => { paneReady = ok; }).catch(() => {});
if (!AWAY) api("start").then(({ command }) => { startCommand = command; save("command", command); }).catch(() => {});
else document.addEventListener("visibilitychange", () => { if (!document.hidden) tick(true); });
// While stationcrew can't be reached, that screen does the trying.
setInterval(() => { if (down.shown() || (AWAY && document.hidden)) return; tick(); if (!document.hidden) manage.tick(); }, 1500);
setInterval(() => { for (const node of document.querySelectorAll("[data-since]")) setText(node, clock(node.dataset.since)); }, 1000);
