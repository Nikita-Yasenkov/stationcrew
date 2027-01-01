// The chat list: every chat, grouped by project. Rows are kept and updated in place.
import { t, el, icon, iconButton, setText, setAttr, arrange, clock, leaf, parts, agentName, plain, load, save, AWAY } from "./util.js";
import { showStatus, chatStatus, needsYou, pastShifts, questions, questionText, held, silent, silentText, signs, signText, pagesOf, pageText } from "./status.js";
import { hearStorage } from "./link.js";

// How many of its latest chats a project shows until the user asks for the rest.
const LATEST = 3;
// Chats that are always in sight: they ask something, failed or work.
const URGENT = ["ask", "sign", "fail", "run"];

const newsText = (n) => n ? t("list.unread", { n }) : "";
const pathKey = (path) => (/^([a-z]:|\\\\)/i.test(path) ? path.toLowerCase() : path).replaceAll("\\", "/");

function nowText(chat) {
  const team = chat.working?.all || [], [quiet] = silent(chat), [question] = questions(chat);
  if (question) return questionText(question);
  if (quiet) return silentText(quiet);
  if (pagesOf(chat).length) return pageText(pagesOf(chat)[0]);
  if (signs(chat).length) return signText(signs(chat)[0]);
  if (team.length > 1) return t("list.working", { n: team.length });
  if (chat.working) return t("dock.one", { agent: agentName(chat.working.who) });
  if (held(chat)) return t("job.stopped", { agent: chat.jobs.map((job) => agentName(job.who)).join(", ") });
  return plain(chat.last_text) || t("list.empty");
}

function makeRow(id, onMenu) {
  const status = el("span", { class: "st", role: "img" });
  const title = el("b", { class: "el grow" }), timer = el("span", { class: "num" }), now = el("span", { class: "el now grow" }), news = el("span", { class: "news" });
  const link = el("a", { class: "ch", href: `#/chat/${encodeURIComponent(id)}` }, status,
    el("span", { class: "grow" }, el("span", { class: "row" }, title, timer), el("span", { class: "row" }, now, news)));
  const more = iconButton("ellipsis", "", () => onMenu(id, more), { class: "ib cm", "aria-haspopup": "menu", "aria-expanded": "false" });
  const row = el("li", { class: "cr", oncontextmenu: (e) => {
    e.preventDefault();
    // Shift+F10 and the menu key have no pointer position.
    onMenu(id, more, e.pointerType || e.clientX || e.clientY ? [e.clientX, e.clientY] : undefined);
  } }, link, more);
  return Object.assign(row, { draw(chat, current) {
    const kind = chatStatus(chat), label = t("list.more", { chat: chat.title });
    showStatus(status, kind);
    setAttr(now, "class", `el now grow ${kind}`);
    for (const name of ["aria-label", "title"]) setAttr(more, name, label);
    setText(title, chat.title);
    setAttr(link, "title", chat.title);
    setText(now, nowText(chat));
    setText(news, newsText(chat.unread));
    row.since = chat.working?.since || null;
    row.tick();
    if (current) setAttr(link, "aria-current", "page"); else link.removeAttribute("aria-current");
  }, tick() { setText(timer, row.since ? clock(row.since) : ""); } });
}

// A project that can be folded. Folded, it still shows when a chat inside needs you, failed or works.
function makeGroup(onFold, sign, onFolders, onNew) {
  const name = el("span", { class: "el grow" }), list = el("ul"), first = el("span"), empty = el("li", {}, el("button", { type: "button", class: "ch", onclick: onNew }, icon("plus"), first)), status = el("span", { class: "st", role: "img" }), news = el("span", { class: "news" });
  const head = el("button", { type: "button", class: "fold", onclick: onFold }, icon("chevron-down"), icon(sign), name, news, status);
  // A plus and a folder, because a plus alone means a new chat here.
  // Not for chats without a project, whose folder can be "" as well as null.
  const add = onFolders ? iconButton("plus", "", () => onFolders(add), { class: "ib addf" }) : null;
  add?.append(icon("folder"));
  // The folders of a named project, always in sight. Pressing them opens the window where they can be changed.
  const has = el("button", { type: "button", class: "has", onclick: () => onFolders(has) });
  let had = "", onMore = null;
  // Below the latest chats: the others, or fewer again.
  const more = el("button", { type: "button", class: "shown", hidden: true, onclick: () => onMore?.() });
  const box = el("section", {}, el("div", { class: "row grp" }, el("h2", { class: "grow" }, head), add || ""), has, list, more);
  // chats: all of the project's, for its marks. seen: those in the list. rest: how many the short list leaves out; none without a limit.
  return Object.assign(box, { draw(label, path, chats, open, rowFor, folders, { seen = chats, rest = 0, expanded = false, onMore: toggle = null } = {}) {
    if (add) for (const name of ["aria-label", "title"]) setAttr(add, name, t(sign === "layers" ? "folders.menu" : "folders.addTo", { project: label }));
    const key = JSON.stringify([label, folders]);
    has.hidden = !folders || !open;
    if (folders && key !== had) {
      had = key;
      setAttr(has, "aria-label", t("folders.has", { project: label, folders: folders.map((item) => leaf(item.path)).join(", ") }));
      has.replaceChildren(...folders.map((item) => el("span", { class: item.exists ? null : "bad", title: item.exists ? item.path : t("folders.gone", { path: item.path }) }, icon("folder"), leaf(item.path))));
    }
    setText(name, label);
    setAttr(head, "title", path || label);
    setAttr(head, "aria-expanded", open);
    setAttr(list, "aria-label", label);
    const kinds = chats.map(chatStatus), urgent = URGENT.find((kind) => kinds.includes(kind));
    status.hidden = open || !urgent;
    setText(news, open ? "" : newsText(chats.reduce((sum, chat) => sum + chat.unread, 0)));
    if (urgent) showStatus(status, urgent);
    list.hidden = !open;
    setText(first, t("folders.newChat", { project: label }));
    arrange(list, !open ? [] : seen.length ? seen.map(rowFor) : [empty]);
    onMore = toggle;
    more.hidden = !open || !rest;
    setText(more, expanded ? t("list.showLess") : t("list.showMore", { n: rest }));
    setAttr(more, "aria-label", t(expanded ? "list.showLessIn" : "list.showMoreIn", { n: rest, project: label }));
    setAttr(more, "aria-expanded", expanded);
  } });
}

export function chatList(nav, { onNew, manageButtons, onMenu, onFolders, onProject, onNewIn }) {
  const rows = new Map(), groups = new Map();
  const folded = new Set(load("folded") || []);
  // Projects that show all their chats, not only the latest. Other tabs follow along.
  let expanded = new Set(load("expanded") || []);
  hearStorage("expanded", () => { expanded = new Set(load("expanded") || []); draw(); });
  let projects = [], chats = [], current = "", showOld = false;
  const find = el("input", { class: "in", type: "search", "aria-label": t("list.find"), placeholder: t("list.find"), oninput: draw });
  const none = el("p", { class: "mute none", role: "status" });
  const live = el("div");
  const oldText = el("span"), oldList = el("ul");
  const oldButton = el("button", { type: "button", class: "fold old", "aria-expanded": "false", onclick: () => { showOld = !showOld; draw(); } }, icon("chevron-down"), oldText);
  const old = el("section", {}, oldButton, oldList);
  const project = el("button", { type: "button", class: "newp", onclick: () => onProject(project) }, icon("layers"), t("folders.new"));
  nav.setAttribute("aria-label", t("app.chats"));
  nav.append(
    el("div", { class: "row find" }, find, iconButton("plus", t("list.new"), onNew)),
    project,
    el("div", { class: "scroll" }, live, none, old),
    el("div", { class: "row foot" }, ...manageButtons()),
  );

  function rowFor(chat) {
    if (!rows.has(chat.id)) rows.set(chat.id, makeRow(chat.id, (id, button, at) => onMenu(chats.find((c) => c.id === id), button, at)));
    const row = rows.get(chat.id);
    row.draw(chat, chat.id === current);
    return row;
  }
  // A project's latest chats, newest first as they come, and those that stay in sight: the open one, and any that asks, failed or works.
  function shortList(key, all) {
    const short = all.filter((chat, i) => i < LATEST || chat.id === current || URGENT.includes(chatStatus(chat)));
    const rest = all.length - short.length, open = rest > 0 && expanded.has(key);
    const onMore = () => { if (!expanded.delete(key)) expanded.add(key); save("expanded", [...expanded]); draw(); };
    return { seen: open ? all : short, rest, expanded: open, onMore };
  }
  function draw() {
    const words = find.value.trim().toLowerCase();
    const projectOf = (chat) => projects.find((item) => item.id === chat.group);
    const hit = (chat) => !words || `${chat.title} ${projectOf(chat)?.name || leaf(chat.project)} ${chat.last_text}`.toLowerCase().includes(words);
    const past = words ? new Set() : pastShifts(chats), shown = chats.filter((chat) => hit(chat) && (!past.has(chat.id) || chat.id === current)), byProject = new Map();
    // A project without chats is listed too, or a new one could not be found again.
    for (const item of projects) if (!chats.some((chat) => chat.group === item.id && !chat.archived && !past.has(chat.id)) && item.name.toLowerCase().includes(words)) byProject.set(`project ${item.id}`, { several: item, path: item.folders[0].path, chats: [] });
    // Away from the computer, those that wait for the user come first.
    const urgent = AWAY ? shown.filter(needsYou) : [];
    if (urgent.length) byProject.set("needs", { path: null, chats: urgent, needs: true });
    for (const chat of shown.filter((c) => !c.archived && !urgent.includes(c))) {
      const several = projectOf(chat), key = several ? `project ${several.id}` : chat.project ? pathKey(chat.project) : "";
      if (!byProject.has(key)) byProject.set(key, { several, path: chat.project, chats: [] });
      byProject.get(key).chats.push(chat);
    }
    // Two projects can have the same folder name. Then the folder above tells them apart.
    const names = new Map();
    for (const key of new Set(chats.filter((c) => !projectOf(c)).map((c) => c.project ? pathKey(c.project) : ""))) { const n = leaf(key).toLowerCase(); names.set(n, (names.get(n) || 0) + 1); }
    arrange(live, [...byProject].map(([key, group]) => {
      if (!groups.has(key)) groups.set(key, makeGroup(() => { if (!folded.delete(key)) folded.add(key); save("folded", [...folded]); draw(); }, group.needs ? "message-circle-question-mark" : group.several ? "layers" : "folder", group.path ? ((button) => onFolders(group.path, group.several?.id || "", button)) : null, () => onNewIn(projects.find((item) => item.id === group.several.id))));
      const twin = names.get(leaf(key).toLowerCase()) > 1;
      const label = group.needs ? t("st.ask") : group.several ? group.several.name : !group.path ? t("list.noProject") : twin ? parts(group.path).slice(-2).join("/") : leaf(group.path);
      groups.get(key).draw(label, group.several ? group.several.folders.map((item) => item.path).join("\n") : group.path, group.chats, !!words || group.needs || !folded.has(key), rowFor, group.several?.folders, words || group.needs ? {} : shortList(key, group.chats));
      return groups.get(key);
    }));
    const archived = shown.filter((c) => c.archived), open = showOld || !!words;
    old.hidden = !archived.length;
    setText(oldText, t("list.archived", { n: archived.length }));
    setAttr(oldButton, "aria-expanded", open);
    oldList.hidden = !open;
    arrange(oldList, open ? archived.map(rowFor) : []);
    setText(none, words && !shown.length && !byProject.size ? t("list.none") : "");
  }
  setInterval(() => { for (const row of rows.values()) if (row.since) row.tick(); }, 1000);
  return {
    find,
    update(next, id, all) {
      chats = next;
      projects = all;
      current = id;
      const ids = new Set(chats.map((c) => c.id));
      for (const id of rows.keys()) if (!ids.has(id)) rows.delete(id);
      draw();
    },
  };
}
