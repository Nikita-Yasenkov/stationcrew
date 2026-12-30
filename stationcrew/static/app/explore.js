// What can be done with a file or folder of the project: the menu of a row in the tree, and its keys.
// An item is {base, inner, full, dir}: the folder of the project, the path in it, and both together. inner is "" for the folder itself.
import { t, api, copy, leaf } from "./util.js";
import { fileKey, join } from "./paths.js";
import { toast } from "./toast.js";
import { ask } from "./dialog.js";
import { unsavedIn } from "./docs.js";

let machine = { system: "", documents: [], macros: [], pages: [] };   // what the computer that runs stationcrew can do
let held = null;   // what was cut or copied: an item, and move
let asked = null;
export const askMachine = () => { if (!machine.system) asked ||= api("files/machine").then((got) => { machine = got; }, () => { asked = null; }); };
export const isCut = (full) => !!held?.move && fileKey(held.full) === fileKey(full);

const upOf = (inner) => inner.split("/").slice(0, -1).join("/");
const has = (list, path) => list.some((end) => path.toLowerCase().endsWith(end));
const at = ({ base, inner }) => ({ root: base, path: inner });
const word = (key) => t(`explore.${key}${{ windows: "Windows", mac: "Mac" }[machine.system] || "Linux"}`);
const failed = (problem) => toast(problem instanceof TypeError ? t("app.error") : problem.message);
const tryIt = (work) => async (...values) => { try { return await work(...values); } catch (problem) { failed(problem); return null; } };

const outside = tryIt(async (to, item) => { await api(`files/${to}`, at(item)); toast(t("toast.launched")); });
const launch = async (item) => {
  if (has(machine.macros, item.full) && await ask({ title: t("file.macros", { file: leaf(item.full) }), body: t("file.macrosBody"), yes: t("file.openIt") }) === null) return;
  outside("launch", item);
};
const copyText = async (text) => toast(t(await copy(text) ? "toast.copied" : "toast.noCopy"));

// The part of the menu that only looks at the item. The menu of an open file has it too.
export function lookItems(item, { launches = true } = {}) {
  return !machine.system ? [] : [
    ...(!item.dir && has(machine.pages, item.full) ? [{ icon: "globe", label: t("explore.browser"), run: () => outside("browse", item) }] : []),
    ...(launches && !item.dir && has(machine.documents, item.full) ? [{ icon: "laptop", label: t("file.launch"), run: () => launch(item) }] : []),
    { icon: "folder-open", label: word("reveal"), run: () => outside("reveal", item) },
  ];
}
export const pathItems = (item) => [
  { icon: "copy", label: t("file.copyPath"), run: () => copyText(item.full) },
  ...(item.inner ? [{ icon: "copy", label: t("explore.relative"), run: () => copyText(item.inner) }] : []),
];

// tree: {onTag, onTerminal(base, folder), onOpen(full), onMoved(from, to), onGone(full), pick(item), gone(item)}. The last two show the change in the tree.
export function actions(tree) {
  const blocked = (item) => { const name = unsavedIn(item.full); if (name) toast(t("explore.unsaved", { file: name })); return !!name; };
  const made = (item, inner) => ({ ...item, inner, full: join(item.base, inner) });
  const folderOf = (item) => item.dir ? item : { ...made(item, upOf(item.inner)), dir: true };

  const create = tryIt(async (item, folder) => {
    const name = await ask({ title: t(folder ? "explore.folderIn" : "explore.fileIn", { folder: leaf(item.full) }), label: t("explore.name"), yes: t("explore.create"), max: 255 });
    if (!name) return;
    const next = { ...made(item, (await api("files/new", { ...at(item), name, folder })).path), dir: folder };
    tree.pick(next);
    if (!folder) tree.onOpen(next.full);
  });
  function show(from, to) { tree.onMoved(from, to); tree.pick(to, from); }
  const rename = tryIt(async (item) => {
    if (!item.inner || blocked(item)) return;
    const old = leaf(item.full), name = await ask({ title: t("explore.renameTitle", { file: old }), label: t("explore.name"), value: old, stem: item.dir ? 0 : old.lastIndexOf("."), yes: t("explore.renameIt"), max: 255 });
    if (!name || name === old || blocked(item)) return;
    const next = made(item, (await api("files/rename", { ...at(item), name })).path);
    show(item, next);
    toast(t("toast.renamed", { name: leaf(next.full) }), tryIt(async () => { await api("files/rename", { ...at(next), name: old }); show(next, item); }));
  });
  const remove = tryIt(async (item) => {
    if (!item.inner || blocked(item)) return;
    const file = leaf(item.full);
    if (await ask({ title: t("explore.deleteTitle", { file }), body: word(item.dir ? "deleteAll" : "deleteOne"), yes: t("explore.delete"), bad: true }) === null || blocked(item)) return;
    await api("files/delete", at(item));
    if (held && fileKey(held.full) === fileKey(item.full)) held = null;
    tree.onGone(item.full);
    tree.gone(item);
    toast(t("toast.trashed", { file }));
  });
  const move = async (item, folder) => made({ ...item, base: folder.base }, (await api("files/paste", { ...at(folder), from_root: item.base, from_path: item.inner, move: true })).path);
  const paste = tryIt(async (item) => {
    const from = held, folder = folderOf(item);
    if (!from) return;
    if (!from.move) {
      const next = { ...made(folder, (await api("files/paste", { ...at(folder), from_root: from.base, from_path: from.inner })).path), dir: from.dir };
      tree.pick(next);
      toast(t("toast.pasted", { file: leaf(next.full) }));
      return;
    }
    if (blocked(from)) return;
    const next = await move(from, folder);
    held = null;
    if (fileKey(next.full) === fileKey(from.full)) { tree.pick(from); return; }
    show(from, next);
    toast(t("toast.moved", { file: leaf(next.full), folder: leaf(folder.full) }), tryIt(async () => { show(next, await move(next, folderOf({ ...from, dir: false }))); }));
  });
  const hold = (item, moving) => { if (!item.inner) return; held = { ...item, move: moving }; tree.redraw(); };

  return {
    menu: (item) => [
      ...(item.dir ? [{ icon: "file", label: t("explore.newFile"), run: () => create(item, false) }, { icon: "folder", label: t("explore.newFolder"), run: () => create(item, true) }, "-"] : []),
      ...lookItems(item),
      { icon: "terminal", label: t("explore.terminal"), run: () => tree.onTerminal(item.base, folderOf(item).inner) },
      "-",
      { icon: "plus", label: t("tag.message"), run: () => tree.onTag(item.full, { dir: item.dir }) },
      "-",
      ...(item.inner ? [{ label: t("explore.cut"), run: () => hold(item, true) }, { icon: "files", label: t("explore.copy"), run: () => hold(item, false) }] : []),
      ...(item.dir ? [{ label: t("explore.paste"), off: !held, run: () => paste(item) }] : []),
      "-",
      ...pathItems(item),
      ...(item.inner ? ["-", { icon: "pencil", label: t("explore.rename"), run: () => rename(item) }, { icon: "trash-2", label: t("explore.delete"), bad: true, run: () => remove(item) }] : []),
    ],
    // Returns whether the key means something here.
    key(e, item) {
      const ctrl = (e.ctrlKey || e.metaKey) && !e.altKey && !e.shiftKey, plain = !e.ctrlKey && !e.metaKey && !e.altKey && !e.shiftKey;
      const run = plain ? { F2: () => rename(item), Delete: () => remove(item) }[e.key] : ctrl ? { c: () => hold(item, false), x: () => hold(item, true), v: () => paste(item) }[e.key.toLowerCase()] : null;
      if (!run || e.key.toLowerCase() === "v" && !held) return false;
      run();
      return true;
    },
  };
}
