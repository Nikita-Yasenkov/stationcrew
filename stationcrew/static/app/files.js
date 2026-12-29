// The project's files, read-only: the folder tree, and one file as text, formatted Markdown or a picture.
import { t, el, icon, iconButton, setText, setAttr, arrange, api, size, copy } from "./util.js";
import { markdown } from "./markdown.js";
import { toast } from "./toast.js";

const AGAIN = 3000, LINE = 20;   // milliseconds between looks at the disk; pixels per line of code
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
    const name = el("span", { class: "el grow" });
    const row = el("button", { type: "button", role: "treeitem", title: path, onclick: () => { at = path; if (dir) fold(path, !open().has(path)); else onOpen(path); } }, ...(dir ? [icon("chevron-down"), icon("folder")] : [icon("file-code")]), name);
    return Object.assign(row, { path, folder: dir, draw(label, depth) {
      setText(name, label);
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

function codeOf(file, line) {
  const lines = file.text.replace(/\n$/, "").split("\n").length, marked = line > 0 && line <= lines;
  return el("div", { class: "code" }, el("pre", { class: "gut", "aria-hidden": "true" }, Array.from({ length: lines }, (_, i) => i + 1).join("\n")),
    el("div", { class: "src" }, marked ? el("div", { class: "mark", style: `top:${(line - 1) * LINE}px` }) : null, el("pre", {}, file.text)));
}

export function fileView(path, { onOpen }) {
  const body = el("div", { class: "file", tabindex: 0, role: "region", "aria-label": path });
  const tree = fileTree({ onOpen: (picked) => { showTree(false); onOpen(picked); } });
  const treeButton = iconButton("folder-tree", t("file.show"), () => showTree(tree.node.hidden), { "aria-expanded": "false" });
  const node = el("div", { class: "fill over" }, body, tree.node);
  let root = "", file = null, line = 0, source = false, readAt = 0, busy = false;
  tree.node.classList.add("beside");
  tree.node.hidden = true;

  function showTree(open) {
    tree.node.hidden = !open;
    setAttr(treeButton, "aria-expanded", open);
    if (open) { tree.draw(root); tree.focus(); }
  }
  tree.node.addEventListener("keydown", (e) => { if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); showTree(false); treeButton.focus(); } });
  body.addEventListener("pointerdown", () => showTree(false));

  function show() {
    const kept = body.scrollTop, note = (text) => el("p", { class: "mute pad" }, text), cut = file.cut ? note(t("file.cut", { size: size(file.size) })) : null;
    let shown;
    delete body.dataset.dir;
    if (file.kind === "image") shown = [el("img", { alt: file.name, src: `/api/files/image?${query({ root: file.inside ? root : file.root, path: file.path, v: file.modified })}` }), note(size(file.size))];
    else if (file.kind === "binary") shown = [note(t("file.binary", { size: size(file.size) }))];
    else if (!file.text) shown = [note(t("file.blank"))];
    else if (isMarkdown(file.name) && !source) {
      shown = [cut, el("div", { class: "doc" }, markdown(file.text.replace(/^---\n[\s\S]*?\n---\n/, "")))];
      // Its links start from its own folder.
      body.dataset.dir = file.full.slice(0, file.full.length - file.name.length);
    } else shown = [cut, codeOf(file, line)];
    body.replaceChildren(...shown.filter(Boolean));
    body.scrollTop = kept;
  }
  function toLine() { body.scrollTop = Math.max(0, (line - 5) * LINE); }
  async function read() {
    if (busy) return;
    busy = true;
    readAt = Date.now();
    try {
      const got = await api(`files/open?${query({ root, path, seen: file?.modified || 0 })}`);
      if (got.same) return;
      const first = !file;
      file = got;
      show();
      if (first && line) toLine();
    } catch (error) {
      // While the server is away, keep what is there. A file that is gone may come back.
      if (error instanceof TypeError) return;
      file = null;
      body.replaceChildren(el("p", { class: "mute pad", role: "status" }, error.message));
    } finally { busy = false; }
  }
  return {
    node,
    buttons: [treeButton],
    menu: () => [
      ...(file?.kind === "text" && isMarkdown(file.name) ? [{ icon: "file-code", label: t(source ? "file.formatted" : "file.source"), run: () => { source = !source; show(); body.focus(); } }] : []),
      ...(file ? [{ icon: "copy", label: t("file.copyPath"), run: async () => toast(t(await copy(file.full) ? "toast.copied" : "toast.noCopy")) }] : []),
    ],
    // Goes to a line, shown as source.
    goTo(next) {
      line = next;
      if (line) source = true;
      if (file && line) { show(); toLine(); }
    },
    draw({ chat }) {
      root = chat.project || "";
      if (!tree.node.hidden) tree.draw(root);
      if (!readAt || Date.now() - readAt > AGAIN) read();
    },
  };
}
