// The project's files: the folder tree, and one file in the editor, as formatted Markdown or as a picture.
import { openMenu } from "./menu.js";
import { t, el, icon, iconButton, setText, setAttr, arrange, api, size, keys, leaf } from "./util.js";
import { fileKey, join, placeIn, tabPath } from "./paths.js";
import { markdown } from "./markdown.js";
import { toast } from "./toast.js";
import { ask } from "./dialog.js";
import { actions, lookItems, pathItems, askMachine, isCut } from "./explore.js";
import { pdfView } from "./pdf-view.js";
import { wordView } from "./word-view.js";
import { sheetView } from "./sheet-view.js";
import { say } from "./say.js";
import { compareView, goLine, selectedLines } from "./editor.js";
import { docOf, readDoc, openDoc, scrollBack, closeDoc, saveDoc, discard, accept, keepMine, useTheirs, undoChange, textOf, changeText, conflictText, theirsText, fileMarks } from "./docs.js";

const AGAIN = 3000;   // milliseconds between looks at the disk
const query = (values) => new URLSearchParams(values).toString();
const isTable = (name) => /\.(csv|tsv)$/i.test(name);
const isMarkdown = (name) => /\.(md|mdc|markdown)$/i.test(name);
const unfolded = new Map();   // folder of a project -> its open folders, the same in every tree. "" is the folder itself.

// Finds files in every folder of a project. Matches in the file name come first.
export async function searchAll(folders, text) {
  const words = text.toLowerCase().replaceAll("\\", "/").split(/\s+/).filter(Boolean), named = (path) => words.every((word) => leaf(path).toLowerCase().includes(word));
  const here = folders.filter((folder) => folder.exists), got = await Promise.allSettled(here.map((folder) => api(`files/search?${query({ root: folder.path, q: text })}`)));
  if (got.length && got.every((one) => one.status === "rejected")) throw got[0].reason;
  const files = got.flatMap((one, i) => (one.value?.files || []).map((inner) => ({ folder: here[i], inner, full: join(here[i].path, inner), label: folders.length > 1 ? `${here[i].name}/${inner}` : inner, named: named(inner) })));
  return { files: files.sort((a, b) => b.named - a.named || a.inner.length - b.inner.length), more: got.some((one) => one.value?.more) };
}

// onTag(path, more) adds a file or folder to the message; more says {dir}, or {lines, text}. explore.js says what the others do.
export function fileTree({ onOpen, onTag, onTerminal, onMoved, onGone }) {
  const find = el("input", { class: "in", type: "search", "aria-label": t("file.find"), placeholder: t("file.find"), autocomplete: "off", spellcheck: "false" });
  const list = el("div", { class: "rows", role: "tree", "aria-label": t("top.files") }), none = el("p", { class: "mute pad", role: "status" });
  const more = iconButton("ellipsis", t("explore.more"), () => openMenu(more, act.menu(top()), t("explore.more")), { "aria-haspopup": "menu", "aria-expanded": "false" });
  const node = el("div", { class: "tree" }, el("div", { class: "row tight" }, find, more), list, none), rows = new Map();
  // bases are the project's folders. With several, each is a row on top. Rows and entries go by their full path.
  let bases = [], known = "", entries = new Map(), hits = null, error = "", readAt = 0, at = "", timer = 0, showing = "";

  const top = () => ({ base: bases[0].path, inner: "", full: bases[0].path, dir: true });   // of a project with one folder, which has no row
  const act = actions({ onTag, onTerminal, onMoved, onGone, onOpen: (full) => onOpen(tabPath(bases, full)), redraw: () => show(), pick, gone(item) {
    const row = rows.get((item.dir ? "d:" : "f:") + item.full), next = row?.nextElementSibling || row?.previousElementSibling;
    if (hits) hits.files = hits.files.filter((file) => file.full !== item.full);
    for (const [folder, list] of entries) entries.set(folder, list.filter((entry) => join(folder, entry.name) !== item.full));
    show();
    if (next?.isConnected) go(next); else find.focus();
    load();
  } });
  // The space below the rows stands for the folder itself.
  node.addEventListener("contextmenu", (e) => {
    if (e.defaultPrevented || e.target === find || more.hidden) return;
    e.preventDefault();
    openMenu(more, act.menu(top()), t("explore.more"), [e.clientX, e.clientY]);
  });

  const several = () => bases.length > 1;
  const open = (base) => { const key = fileKey(base); if (!unfolded.has(key)) unfolded.set(key, new Set()); return unfolded.get(key); };
  async function load() {
    const asked = known, dirs = bases.flatMap(({ path: base, exists }) => (several() && !(exists && open(base).has("")) ? [] : ["", ...[...open(base)].filter(Boolean)].map((inner) => ({ base, inner, full: join(base, inner) }))));
    readAt = Date.now();
    askMachine();
    let failed = "";
    const got = await Promise.all(dirs.map(({ base, inner }) => api(`files?${query({ root: base, path: inner })}`).then((data) => data.entries, (problem) => { if (problem instanceof TypeError) return undefined; if (!inner) failed ||= problem.message; return null; })));
    if (asked !== known) return;
    error = failed;
    dirs.forEach(({ full }, i) => { if (got[i]) entries.set(full, got[i]); else if (got[i] === null) entries.delete(full); });
    show();
  }
  function fold({ base, inner }, wanted) {
    if (wanted) open(base).add(inner); else open(base).delete(inner);
    show();
    if (wanted) load();
  }
  function makeRow(base, inner, full, dir) {
    const name = el("span", { class: "el grow" }), marks = el("span", { class: "marks" });
    // The mouse has a button in the row. Shift+F10 opens the menu, as everywhere.
    const add = el("span", { class: "add", title: t("tag.message"), "aria-hidden": "true" }, icon("plus"));
    const menu = (e) => {
      e.preventDefault();
      if (row.gone) return;
      at = full;
      openMenu(row, act.menu({ base, inner, full, dir }), t("crew.more", { agent: leaf(full) }), e.pointerType || e.clientX || e.clientY ? [e.clientX, e.clientY] : undefined);
    };
    const row = el("button", { type: "button", role: "treeitem", oncontextmenu: menu, onclick: (e) => { at = full; if (add.contains(e.target)) onTag(full, { dir }); else if (dir) fold(row, !open(base).has(inner)); else onOpen(tabPath(bases, full)); } }, ...(dir ? [icon("chevron-down"), icon("folder")] : [icon("file-code")]), name, marks, add);
    return Object.assign(row, { base, inner, full, folder: dir, draw(label, depth, lost) {
      setText(name, label);
      setAttr(row, "title", lost ? t("folders.gone", { path: full }) : several() ? full : inner);
      row.classList.toggle("bad", !!lost);
      row.gone = !!lost;
      row.classList.toggle("cut", isCut(full));
      add.hidden = !!lost;
      if (!dir) fileMarks(marks, base, inner);
      setAttr(row, "aria-level", depth + 1);
      row.style.paddingLeft = `${(dir ? 6 : 27) + depth * 16}px`;
      if (dir) setAttr(row, "aria-expanded", !lost && open(base).has(inner));
    } });
  }
  function show() {
    const wanted = [], add = (base, inner, dir, label, depth, lost) => {
      const full = join(base, inner), key = (dir ? "d:" : "f:") + full;
      if (!rows.has(key)) rows.set(key, makeRow(base, inner, full, dir));
      rows.get(key).draw(label, depth, lost);
      wanted.push(rows.get(key));
    };
    const branch = (base, folder, depth) => {
      for (const entry of entries.get(join(base, folder)) || []) {
        const inner = folder ? `${folder}/${entry.name}` : entry.name;
        add(base, inner, entry.dir, entry.name, depth);
        if (entry.dir && open(base).has(inner)) branch(base, inner, depth + 1);
      }
    };
    if (hits) for (const { folder, inner, label } of hits.files) add(folder.path, inner, false, label, 0);
    else if (!several()) { if (bases.length) branch(bases[0].path, "", 0); }
    else for (const { path, name, exists } of bases) { add(path, "", true, name, 0, !exists); if (exists && open(path).has("")) branch(path, "", 1); }
    arrange(list, wanted);
    if (!wanted.some((row) => row.full === at)) at = wanted[0]?.full || "";
    for (const row of wanted) setAttr(row, "tabindex", row.full === at ? 0 : -1);
    const only = bases.length === 1 && entries.get(bases[0].path);
    setText(none, !bases.length ? t("file.noProject") : hits ? (hits.more ? t("file.more") : hits.files.length ? "" : t("file.none")) : error || (only && !only.length ? t("file.empty") : ""));
    find.hidden = !bases.length;
    more.hidden = bases.length !== 1 || !bases[0].exists || !!error;
    if (showing) { const row = rows.get("d:" + showing) || rows.get("f:" + showing); if (row?.isConnected) { showing = ""; at = row.full; row.scrollIntoView({ block: "center" }); row.focus({ preventScroll: true }); } }
  }
  find.addEventListener("input", () => {
    clearTimeout(timer);
    const text = find.value.trim();
    if (!text) { hits = null; show(); return; }
    timer = setTimeout(async () => {
      const asked = known, got = await searchAll(bases, text).catch(() => null);
      if (got && asked === known && find.value.trim() === text) { hits = got; show(); }
    }, 150);
  });
  const go = (row) => { if (row) { at = row.full; for (const other of list.children) setAttr(other, "tabindex", other === row ? 0 : -1); row.focus(); } };
  find.addEventListener("keydown", (e) => {
    if (e.key === "ArrowDown") { e.preventDefault(); go(list.firstElementChild); }
    else if (e.key === "Enter" && hits?.files.length) onOpen(tabPath(bases, hits.files[0].full));
    else if (e.key === "Escape" && find.value) { e.stopPropagation(); e.preventDefault(); find.value = ""; hits = null; show(); }
  });
  list.addEventListener("keydown", (e) => {
    const row = e.target.closest("[role=treeitem]");
    if (row && !row.gone && act.key(e, { base: row.base, inner: row.inner, full: row.full, dir: row.folder })) { e.preventDefault(); return; }
    if (!row || e.ctrlKey || e.metaKey || e.altKey) return;
    const unfoldedNow = row.getAttribute("aria-expanded") === "true";
    if (e.key === "ArrowDown") go(row.nextElementSibling);
    else if (e.key === "ArrowUp") { if (row.previousElementSibling) go(row.previousElementSibling); else find.focus(); }
    else if (e.key === "Home") go(list.firstElementChild);
    else if (e.key === "End") go(list.lastElementChild);
    else if (e.key === "ArrowRight" && row.folder) { if (unfoldedNow) go(row.nextElementSibling); else fold(row, true); }
    else if (e.key === "ArrowLeft") { if (row.folder && unfoldedNow) fold(row, false); else if (!hits && row.inner) { const up = rows.get("d:" + join(row.base, row.inner.split("/").slice(0, -1).join("/"))); if (up?.isConnected) go(up); } }
    else return;
    e.preventDefault();
  });
  // Goes to an item, after opening the folders on the way to it. from is where it was before.
  function pick({ base, inner, full, dir }, from) {
    const folds = open(base).add("");
    if (from?.dir) for (const old of [...open(from.base)]) if (old === from.inner || old.startsWith(from.inner + "/")) { open(from.base).delete(old); folds.add(inner + old.slice(from.inner.length)); }
    inner.split("/").slice(0, -1).forEach((_, i, all) => folds.add(all.slice(0, i + 1).join("/")));
    rows.delete((dir ? "d:" : "f:") + full);   // only its case may have changed
    hits = null;
    find.value = "";
    showing = full;
    load();
  }
  return {
    node,
    focus: () => (list.querySelector("[tabindex='0']") || find).focus(),
    // Opens the folders on the way to this one and goes to it.
    reveal(path) {
      const { folder, inner } = placeIn(bases, path);
      if (!folder) return;
      open(folder.path).add("");
      inner.split("/").filter(Boolean).forEach((_, i, all) => open(folder.path).add(all.slice(0, i + 1).join("/")));
      hits = null;
      find.value = "";
      showing = inner || several() ? join(folder.path, inner) : "";
      load();
    },
    draw(folders) {
      const next = folders.map((item) => `${item.path} ${item.exists} ${item.name}`).join("\n");
      if (next !== known || !readAt) { bases = folders; known = next; entries = new Map(); hits = null; find.value = ""; error = ""; readAt = 1; show(); }
      if (bases.length && Date.now() - readAt > AGAIN) load();
    },
  };
}

// The Files tab before a file is picked.
export function filesView(does) {
  const tree = fileTree(does);
  let drawn = false, wanted = "";
  return {
    node: el("div", { class: "fill" }, tree.node),
    reveal(path) { wanted = path; if (drawn) { tree.reveal(wanted); wanted = ""; } },
    draw({ folders }) {
      drawn = true;
      tree.draw(folders);
      if (wanted) { tree.reveal(wanted); wanted = ""; }
    },
  };
}

export function fileView(path, { onOpen, onTag, ...does }) {
  const bars = el("div", { class: "bars" }), body = el("div", { class: "file", tabindex: 0, role: "region", "aria-label": path });
  const code = el("div", { class: "code" }), compared = el("div", { class: "code" });
  const tree = fileTree({ onOpen: (picked) => { showTree(false); onOpen(picked); }, onTag, ...does });
  const treeButton = iconButton("folder-tree", t("file.show"), () => showTree(tree.node.hidden), { "aria-expanded": "false" });
  const editButton = iconButton("pencil", t("file.edit"), () => setSource(!source));
  const tagButton = iconButton("plus", t("tag.message"), () => tag());
  const main = el("div", { class: "fill" }, bars, body, code, compared), node = el("div", { class: "fill over" }, main, tree.node);
  let root = "", folders = [], doc = null, source = false, line = 0, readAt = 0, error = "", drawn = "", drawnBars = "", comparing = null, wanted = false, told = "", place = null, paper = null, texts = 0;
  tree.node.classList.add("beside");
  tree.node.hidden = true;

  function showTree(open) {
    tree.node.hidden = !open;
    setAttr(treeButton, "aria-expanded", open);
    if (open) { tree.draw(folders); tree.focus(); }
  }
  tree.node.addEventListener("keydown", (e) => { if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); showTree(false); treeButton.focus(); } });
  main.addEventListener("pointerdown", () => showTree(false));

  const twoWays = isMarkdown(path) || isTable(path), formatted = () => twoWays && !source;
  const focus = () => { if (paper && !paper.node.hidden) paper.focus(); else if (doc?.view && !code.hidden) doc.view.focus(); else if (comparing && !compared.hidden) comparing.view.focus(); else body.focus(); };
  function setSource(on) { source = on; show(); focus(); }
  const act = (work, text) => { const back = work(doc); show(); if (text) toast(text, back); focus(); };

  /* ---------- the lines on top: what happened to the file, and what the user can do about it ---------- */
  const button = (label, onclick, more = {}) => el("button", { type: "button", class: `tb small ${more.pri ? "pri" : ""}`, title: more.title, onclick }, label);
  function compare(on) { wanted = on; show(); bars.querySelector("button")?.focus(); }
  function listBars() {
    if (!doc?.state) return doc?.info?.original && !doc.gone && !error ? [{ key: `original ${doc.info.original}`, icon: "pencil", text: t("file.original", { at: new Date(doc.info.original).toLocaleString([], { dateStyle: "medium", timeStyle: "short" }) }), buttons: () => [button(t("file.toOriginal"), () => back("first"))] }] : [];
    const { theirs, by } = doc;
    if (theirs) return [{ key: `both ${comparing ? 1 : 0} ${conflictText(theirs.by)}`, icon: "triangle-alert", text: conflictText(theirs.by), buttons: () => [
      button(t(comparing ? "file.back" : "file.compare"), () => compare(!comparing)),
      button(t("file.mine"), () => act(keepMine, t("toast.mine"))),
      button(theirsText(theirs.by, "file"), () => act(useTheirs, theirsText(theirs.by, "toast"))),
    ] }];
    const unsaved = { key: `dirty ${doc.gone}`, icon: doc.gone ? "triangle-alert" : "pencil", text: t(doc.gone ? "file.gone" : "file.dirty"), buttons: () => [
      ...(doc.gone ? [] : [button(t("file.discard"), () => act(discard, t("toast.discarded")))]),
      button(t(doc.gone ? "file.again" : "file.save"), save, { pri: true, title: `${t("file.save")} (${keys("S")})` }),
    ] };
    return [
      ...(doc.before && !doc.gone ? [{ key: `by ${changeText(by, doc.lines)} ${doc.dirty}`, icon: by?.agent ? "bot" : "file-code", text: changeText(by, doc.lines), buttons: () => [
        ...(doc.dirty || doc.locked ? [] : [button(t("file.undo"), undo)]),
        button(t("file.accept"), () => act(accept, t("toast.accepted"))),
      ] }] : []),
      ...(doc.dirty || doc.gone ? [unsaved] : []),
      ...(doc.locked ? [{ key: "locked", icon: "file-code", text: doc.info.cut ? t("file.cut", { size: size(doc.info.size) }) : t("file.locked"), buttons: () => [] }] : []),
    ];
  }
  const here = () => { const { folder, inner, full } = placeIn(folders, doc.info.full); return folder ? { base: folder.path, inner, full, dir: false } : { base: root, inner: full, full, dir: false }; };
  // The lines that are selected, as they are on the screen.
  const selected = () => doc?.view && !code.hidden ? selectedLines(doc.view.state) : null;
  const tag = () => onTag(join(root, path), selected() || {});
  const tagLabel = () => { const lines = selected()?.lines; return !lines ? t("tag.message") : lines[0] === lines[1] ? t("tag.line", { n: lines[0] }) : t("tag.lines", { from: lines[0], to: lines[1] }); };
  const nameTag = () => { for (const name of ["aria-label", "title"]) setAttr(tagButton, name, tagLabel()); };
  for (const event of ["pointerenter", "focus"]) tagButton.addEventListener(event, nameTag);
  async function undo() {
    try {
      const back = await undoChange(doc);
      if (back) toast(t("toast.undone"), () => back().catch(failed));
    } catch (problem) { failed(problem); }
    show();
    focus();
  }
  const failed = (problem) => toast(problem instanceof TypeError ? t("file.notSaved") : problem.message);
  async function save() {
    if (!doc?.state) return;
    const inBars = bars.contains(document.activeElement);
    try { await saveDoc(doc); } catch (problem) { failed(problem); }
    show();
    if (doc.theirs) bars.querySelector("button")?.focus(); else if (inBars) focus();
  }

  /* ---------- documents ---------- */
  const at = (got) => ({ root: got.inside ? root : got.root, path: got.path });
  async function launch() {
    const got = doc?.info;
    if (!got?.program || (got.program === "macros" && await ask({ title: t("file.macros", { file: got.name }), body: t("file.macrosBody"), yes: t("file.openIt") }) === null)) return;
    try { await api("files/launch", at(got)); toast(t("toast.launched")); } catch (problem) { toast(problem instanceof TypeError ? t("app.error") : problem.message); }
  }
  const launchButton = (small) => el("button", { type: "button", class: `tb ${small || ""}`, onclick: launch }, t("file.launch"));
  // Changes to a document are saved right away. The version it was made from goes along, so nobody's newer one is lost.
  async function sendChange(to, body, from = doc) {
    const got = await api(`files/${to}`, { ...at(from.info), v: from.info.modified, ...body });
    Object.assign(from.info, got);   // the next change starts from this version, even before it is read again
    if (doc === from) read();
    return got.modified;
  }
  async function change(cell) {
    const from = doc;
    await sendChange("cell", cell);
    toast(t("sheet.saved", { cell: cell.cell }), () => back("last", from));
  }
  async function rewrite(paragraph) {
    const from = doc, version = await sendChange("paragraph", paragraph);
    toast(t("word.saved"), () => back("last", from));
    return version;
  }
  // The filled in form becomes the file. make can take a moment, and this tab may be closed by then.
  async function fill(make, v) {
    const from = doc, to = query({ ...at(from.info), v });
    const got = await api(`files/form?${to}`, null, { headers: { "Content-Type": "application/pdf" }, body: await make() });
    Object.assign(from.info, got);
    if (doc === from) read();
    toast(t("pdf.saved"), () => back("last", from));
    return got.modified;
  }
  // Also works from the message about a change when the tab was closed by it.
  async function back(which, from = doc) {
    try { await sendChange("back", { which }, from); } catch (problem) { failed(problem); return; }
    toast(t(which === "first" ? "toast.original" : "toast.undone"), () => back("last", from));
    if (doc === from) focus();
  }
  // A PDF, a Word file or a table, in a viewer of its own. A table shows text that isn't saved yet too.
  function showPaper(got) {
    const kind = { pdf: pdfView, word: wordView }[got.kind] || sheetView, words = got.kind === "word";
    if (paper?.kind !== kind) { dropPaper(); paper = { kind, ...kind({ label: path, extra: launchButton("small"), save: words ? rewrite : got.kind === "pdf" ? fill : change, read: (n, v) => api(`files/paragraph?${query({ ...at(doc.info), v, n })}`), undo: () => back("last") }) }; main.append(paper.node); }
    paper.node.hidden = false;
    if (doc.dirty && doc.state.doc !== paper.typed) { paper.typed = doc.state.doc; texts += 1; }
    paper.show(doc.dirty ? { text: textOf(doc), key: `text ${texts}`, table: true } : { url: `/api/files/document?${query({ ...at(got), v: got.modified })}`, key: `${got.full} ${got.modified}`, v: got.modified, size: got.size, table: isTable(path), old: /\.xls$/i.test(path), signed: got.signed, edit: words || got.kind === "sheet" && /\.xls[xm]$/i.test(got.name) });
    if (place !== node.parentNode) { paper.scrollBack(); place = node.parentNode; }
  }
  function dropPaper() { paper?.end(); paper?.node.remove(); paper = null; }

  /* ---------- the file ---------- */
  function show() {
    if (!doc) return;
    const got = doc.info, text = !!doc.state, asDoc = text && formatted(), asPaper = !comparing && !error && !doc.gone && (text ? asDoc && isTable(path) : ["pdf", "sheet", "word"].includes(got?.kind));
    if (wanted && !doc.theirs) wanted = false;
    if (comparing && (!wanted || comparing.theirs !== doc.theirs || comparing.mine !== doc.state.doc)) { comparing.view.destroy(); comparing = null; }
    if (wanted && !comparing) comparing = { theirs: doc.theirs, mine: doc.state.doc, view: compareView({ mine: textOf(doc), theirs: doc.theirs.text, name: doc.name, label: `${t("file.compare")}: ${path}`, parent: compared }) };
    compared.hidden = !comparing;
    code.hidden = !text || asDoc || !!comparing;
    body.hidden = !!comparing || (text && !asDoc) || asPaper;
    if (asPaper) showPaper(got); else if (paper) paper.node.hidden = true;
    if (!code.hidden) {
      if (!doc.view) openDoc(doc, code); else if (place !== node.parentNode) scrollBack(doc);
      place = node.parentNode;
      if (line) { doc.view.dispatch(goLine(doc.view.state, line)); line = 0; }
    }
    if (!body.hidden) showOther(got, asDoc);
    tagButton.hidden = !doc.info || !!doc.gone || !!error;
    editButton.hidden = !text || !twoWays;
    setAttr(editButton, "aria-pressed", source);
    const now = listBars(), key = now.map((item) => item.key).join("|");
    if (key !== drawnBars) {
      const inside = bars.contains(document.activeElement);
      drawnBars = key;
      bars.replaceChildren(...now.map((item) => el("div", { class: "note" }, icon(item.icon), el("span", { class: "grow" }, item.text), el("div", { class: "row tight" }, ...item.buttons()))));
      if (inside) (bars.querySelector("button") || { focus }).focus();
    }
    const news = doc.theirs || doc.gone || doc.before ? now[0]?.text || "" : "";
    if (news && news !== told) say(`${doc.name}: ${news}`);
    told = news;
  }
  function showOther(got, asDoc) {
    const key = asDoc ? doc.state.doc : error || (got ? `${got.kind} ${got.modified}` : "");
    if (drawn === key) return;
    drawn = key;
    const kept = body.scrollTop, note = (text) => el("p", { class: "mute pad", role: "status" }, text);
    let shown = [];
    delete body.dataset.dir;
    if (asDoc) {
      shown = [el("div", { class: "doc" }, markdown(textOf(doc).replace(/^---\n[\s\S]*?\n---\n/, "")))];
      // Its links start from its own folder.
      if (got.full) body.dataset.dir = got.full.slice(0, got.full.length - doc.name.length);
    } else if (error) shown = [note(error)];
    else if (got?.kind === "gone") shown = [note(t("file.gone"))];
    else if (got?.kind === "image") shown = [el("img", { alt: got.name, src: `/api/files/image?${query({ ...at(got), v: got.modified })}` }), note(size(got.size))];
    else if (got?.program) shown = [note(t("file.document", { size: size(got.size || 0) })), el("div", { class: "pad" }, launchButton())];
    else if (got) shown = [note(t("file.binary", { size: size(got.size || 0) }))];
    body.replaceChildren(...shown);
    body.scrollTop = kept;
  }
  async function read() {
    const mine = doc;
    readAt = Date.now();
    askMachine();
    try { await readDoc(mine); error = ""; } catch (problem) {
      // While the server is away, keep what is there. A file that is gone may come back.
      if (problem instanceof TypeError) return;
      error = problem.message;
    }
    if (doc === mine) show();
  }
  function leave() {
    comparing?.view.destroy();
    comparing = null;
    dropPaper();
    if (doc) closeDoc(doc);
    doc = null;
  }
  return {
    node, save,
    buttons: [tagButton, editButton, treeButton],
    menu: () => [
      ...(tagButton.hidden ? [] : [{ icon: "plus", label: tagLabel(), run: tag }]),
      ...(doc?.state && twoWays ? [{ icon: source ? "file" : "pencil", label: t(!source ? "file.edit" : isTable(path) ? "file.table" : "file.formatted"), run: () => setSource(!source) }] : []),
      ...(doc?.state && (doc.dirty || doc.gone) && !doc.theirs ? [{ icon: "save", label: t("file.save"), run: save }] : []),
      ...(doc?.info?.program && !doc.gone && !error ? [{ icon: "laptop", label: t("file.launch"), run: launch }] : []),
      ...(doc?.info?.full && !doc.gone && !error ? [...lookItems(here(), { launches: false }), "-", ...pathItems(here())] : []),
    ],
    // Goes to a line, shown as source.
    goTo(next) {
      line = next;
      if (line) { source = true; show(); }
    },
    end: leave,
    draw({ chat, folders: now }) {
      folders = now;
      if (!doc || root !== (chat.project || "")) { leave(); root = chat.project || ""; doc = docOf(root, path); readAt = 0; error = drawn = ""; }
      if (!tree.node.hidden) tree.draw(folders);
      show();
      if (Date.now() - readAt > AGAIN) read();
    },
  };
}
