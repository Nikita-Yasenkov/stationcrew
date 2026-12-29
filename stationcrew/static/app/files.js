// The project's files: the folder tree, and one file in the editor, as formatted Markdown or as a picture.
import { t, el, icon, iconButton, setText, setAttr, arrange, api, size, copy, keys } from "./util.js";
import { markdown } from "./markdown.js";
import { toast } from "./toast.js";
import { say } from "./say.js";
import { compareView, goLine } from "./editor.js";
import { docOf, readDoc, openDoc, scrollBack, closeDoc, saveDoc, discard, accept, keepMine, useTheirs, undoChange, textOf, changeText, conflictText, theirsText, fileMarks } from "./docs.js";

const AGAIN = 3000;   // milliseconds between looks at the disk
const query = (values) => new URLSearchParams(values).toString();
const isMarkdown = (name) => /\.(md|mdc|markdown)$/i.test(name);
const unfolded = new Map();   // project -> its open folders, the same in every tree

export function fileTree({ onOpen }) {
  const find = el("input", { class: "in", type: "search", "aria-label": t("file.find"), placeholder: t("file.find"), autocomplete: "off", spellcheck: "false" });
  const list = el("div", { class: "rows", role: "tree", "aria-label": t("top.files") }), none = el("p", { class: "mute pad", role: "status" });
  const node = el("div", { class: "tree" }, find, list, none), rows = new Map();
  let root = "", folders = new Map(), hits = null, error = "", readAt = 0, at = "", timer = 0, showing = "";

  const open = () => { if (!unfolded.has(root)) unfolded.set(root, new Set()); return unfolded.get(root); };
  async function load() {
    const asked = root, dirs = ["", ...open()];
    readAt = Date.now();
    let failed = "";
    const got = await Promise.all(dirs.map((path) => api(`files?${query({ root, path })}`).then((data) => data.entries, (problem) => { if (!path) failed = problem instanceof TypeError ? "" : problem.message; return null; })));
    if (asked !== root) return;
    error = failed;
    dirs.forEach((path, i) => { if (got[i]) folders.set(path, got[i]); else if (path) { folders.delete(path); } else if (failed) folders.clear(); });
    show();
  }
  function fold(path, wanted) {
    if (wanted) open().add(path); else open().delete(path);
    show();
    if (wanted) load();
  }
  function makeRow(path, dir) {
    const name = el("span", { class: "el grow" }), marks = el("span", { class: "marks" });
    const row = el("button", { type: "button", role: "treeitem", title: path, onclick: () => { at = path; if (dir) fold(path, !open().has(path)); else onOpen(path); } }, ...(dir ? [icon("chevron-down"), icon("folder")] : [icon("file-code")]), name, marks);
    return Object.assign(row, { path, folder: dir, draw(label, depth) {
      setText(name, label);
      if (!dir) fileMarks(marks, root, path);
      setAttr(row, "aria-level", depth + 1);
      row.style.paddingLeft = `${(dir ? 6 : 27) + depth * 16}px`;
      if (dir) setAttr(row, "aria-expanded", open().has(path));
    } });
  }
  function show() {
    const wanted = [], add = (path, dir, label, depth) => {
      const key = (dir ? "d:" : "f:") + path;
      if (!rows.has(key)) rows.set(key, makeRow(path, dir));
      rows.get(key).draw(label, depth);
      wanted.push(rows.get(key));
    };
    const branch = (folder, depth) => {
      for (const entry of folders.get(folder) || []) {
        const path = folder ? `${folder}/${entry.name}` : entry.name;
        add(path, entry.dir, entry.name, depth);
        if (entry.dir && open().has(path)) branch(path, depth + 1);
      }
    };
    if (hits) for (const path of hits.files) add(path, false, path, 0); else branch("", 0);
    arrange(list, wanted);
    if (!wanted.some((row) => row.path === at)) at = wanted[0]?.path || "";
    for (const row of wanted) setAttr(row, "tabindex", row.path === at ? 0 : -1);
    setText(none, !root ? t("file.noProject") : hits ? (hits.more ? t("file.more") : hits.files.length ? "" : t("file.none")) : error || (folders.has("") && !folders.get("").length ? t("file.empty") : ""));
    find.hidden = !root;
    if (showing) { const row = rows.get("d:" + showing); if (row?.isConnected) { showing = ""; at = row.path; row.scrollIntoView({ block: "center" }); row.focus({ preventScroll: true }); } }
  }
  find.addEventListener("input", () => {
    clearTimeout(timer);
    const text = find.value.trim();
    if (!text) { hits = null; show(); return; }
    timer = setTimeout(async () => {
      const got = await api(`files/search?${query({ root, q: text })}`).catch(() => null);
      if (got && find.value.trim() === text) { hits = got; show(); }
    }, 150);
  });
  const go = (row) => { if (row) { at = row.path; for (const other of list.children) setAttr(other, "tabindex", other === row ? 0 : -1); row.focus(); } };
  find.addEventListener("keydown", (e) => {
    if (e.key === "ArrowDown") { e.preventDefault(); go(list.firstElementChild); }
    else if (e.key === "Enter" && hits?.files.length) onOpen(hits.files[0]);
    else if (e.key === "Escape" && find.value) { e.stopPropagation(); e.preventDefault(); find.value = ""; hits = null; show(); }
  });
  list.addEventListener("keydown", (e) => {
    const row = e.target.closest("[role=treeitem]");
    if (!row || e.ctrlKey || e.metaKey || e.altKey) return;
    const unfoldedNow = row.getAttribute("aria-expanded") === "true";
    if (e.key === "ArrowDown") go(row.nextElementSibling);
    else if (e.key === "ArrowUp") { if (row.previousElementSibling) go(row.previousElementSibling); else find.focus(); }
    else if (e.key === "Home") go(list.firstElementChild);
    else if (e.key === "End") go(list.lastElementChild);
    else if (e.key === "ArrowRight" && row.folder) { if (unfoldedNow) go(row.nextElementSibling); else fold(row.path, true); }
    else if (e.key === "ArrowLeft") { if (row.folder && unfoldedNow) fold(row.path, false); else if (!hits) go(rows.get("d:" + row.path.split("/").slice(0, -1).join("/"))); }
    else return;
    e.preventDefault();
  });
  return {
    node,
    focus: () => (list.querySelector("[tabindex='0']") || find).focus(),
    // Opens the folders on the way to this one and goes to it.
    reveal(path) {
      path.split("/").filter(Boolean).forEach((_, i, all) => open().add(all.slice(0, i + 1).join("/")));
      hits = null;
      find.value = "";
      showing = path;
      load();
    },
    draw(project) {
      if ((project || "") !== root || !readAt) { root = project || ""; folders = new Map(); hits = null; error = ""; readAt = 1; show(); }
      if (root && Date.now() - readAt > AGAIN) load();
    },
  };
}

// The Files tab before a file is picked.
export function filesView({ onOpen }) {
  const tree = fileTree({ onOpen });
  let root = null, wanted = "";
  return {
    node: el("div", { class: "fill" }, tree.node),
    reveal(path) { wanted = path; if (root !== null) { tree.reveal(wanted); wanted = ""; } },
    draw({ chat }) {
      root = chat.project;
      tree.draw(root);
      if (wanted) { tree.reveal(wanted); wanted = ""; }
    },
  };
}

export function fileView(path, { onOpen }) {
  const bars = el("div", { class: "bars" }), body = el("div", { class: "file", tabindex: 0, role: "region", "aria-label": path });
  const code = el("div", { class: "code" }), compared = el("div", { class: "code" });
  const tree = fileTree({ onOpen: (picked) => { showTree(false); onOpen(picked); } });
  const treeButton = iconButton("folder-tree", t("file.show"), () => showTree(tree.node.hidden), { "aria-expanded": "false" });
  const editButton = iconButton("pencil", t("file.edit"), () => setSource(!source));
  const main = el("div", { class: "fill" }, bars, body, code, compared), node = el("div", { class: "fill over" }, main, tree.node);
  let root = "", doc = null, source = false, line = 0, readAt = 0, error = "", drawn = "", drawnBars = "", comparing = null, wanted = false, told = "", place = null;
  tree.node.classList.add("beside");
  tree.node.hidden = true;

  function showTree(open) {
    tree.node.hidden = !open;
    setAttr(treeButton, "aria-expanded", open);
    if (open) { tree.draw(root); tree.focus(); }
  }
  tree.node.addEventListener("keydown", (e) => { if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); showTree(false); treeButton.focus(); } });
  main.addEventListener("pointerdown", () => showTree(false));

  const formatted = () => isMarkdown(path) && !source;
  const focus = () => { if (doc?.view && !code.hidden) doc.view.focus(); else if (comparing && !compared.hidden) comparing.view.focus(); else body.focus(); };
  function setSource(on) { source = on; show(); focus(); }
  const act = (work, text) => { const back = work(doc); show(); if (text) toast(text, back); focus(); };

  /* ---------- the lines on top: what happened to the file, and what the user can do about it ---------- */
  const button = (label, onclick, more = {}) => el("button", { type: "button", class: `tb small ${more.pri ? "pri" : ""}`, title: more.title, onclick }, label);
  function compare(on) { wanted = on; show(); bars.querySelector("button")?.focus(); }
  function listBars() {
    if (!doc?.state) return [];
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

  /* ---------- the file ---------- */
  function show() {
    if (!doc) return;
    const got = doc.info, text = !!doc.state, asDoc = text && formatted();
    if (wanted && !doc.theirs) wanted = false;
    if (comparing && (!wanted || comparing.theirs !== doc.theirs || comparing.mine !== doc.state.doc)) { comparing.view.destroy(); comparing = null; }
    if (wanted && !comparing) comparing = { theirs: doc.theirs, mine: doc.state.doc, view: compareView({ mine: textOf(doc), theirs: doc.theirs.text, name: doc.name, label: `${t("file.compare")}: ${path}`, parent: compared }) };
    compared.hidden = !comparing;
    code.hidden = !text || asDoc || !!comparing;
    body.hidden = !!comparing || (text && !asDoc);
    if (!code.hidden) {
      if (!doc.view) openDoc(doc, code); else if (place !== node.parentNode) scrollBack(doc);
      place = node.parentNode;
      if (line) { doc.view.dispatch(goLine(doc.view.state, line)); line = 0; }
    }
    if (!body.hidden) showOther(got, asDoc);
    editButton.hidden = !text || !isMarkdown(path);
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
    else if (got?.kind === "image") shown = [el("img", { alt: got.name, src: `/api/files/image?${query({ root: got.inside ? root : got.root, path: got.path, v: got.modified })}` }), note(size(got.size))];
    else if (got) shown = [note(t("file.binary", { size: size(got.size || 0) }))];
    body.replaceChildren(...shown);
    body.scrollTop = kept;
  }
  async function read() {
    const mine = doc;
    readAt = Date.now();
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
    if (doc) closeDoc(doc);
    doc = null;
  }
  return {
    node, save,
    buttons: [editButton, treeButton],
    menu: () => [
      ...(doc?.state && isMarkdown(path) ? [{ icon: source ? "file" : "pencil", label: t(source ? "file.formatted" : "file.edit"), run: () => setSource(!source) }] : []),
      ...(doc?.state && (doc.dirty || doc.gone) && !doc.theirs ? [{ icon: "save", label: t("file.save"), run: save }] : []),
      ...(doc?.info?.full ? [{ icon: "copy", label: t("file.copyPath"), run: async () => toast(t(await copy(doc.info.full) ? "toast.copied" : "toast.noCopy")) }] : []),
    ],
    // Goes to a line, shown as source.
    goTo(next) {
      line = next;
      if (line) { source = true; show(); }
    },
    end: leave,
    draw({ chat }) {
      if (!doc || root !== (chat.project || "")) { leave(); root = chat.project || ""; doc = docOf(root, path); readAt = 0; error = drawn = ""; }
      if (!tree.node.hidden) tree.draw(root);
      show();
      if (Date.now() - readAt > AGAIN) read();
    },
  };
}
