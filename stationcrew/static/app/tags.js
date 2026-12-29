// Files and folders tagged with @. A tag is {path: the full path, name: its folder and the path there, dir}.
import { t, el, icon, iconButton, api, leaf, setText } from "./util.js";
import { docOf, readDoc, saveDoc, unsaved } from "./docs.js";
import { fileKey, same } from "./paths.js";
import { ask } from "./dialog.js";
import { toast } from "./toast.js";

const above = (name) => name.slice(0, name.length - leaf(name).length).replace(/\/$/, "");
const nameParts = (tag) => [icon(tag.dir ? "folder" : "file-code"), el("b", { class: "el" }, leaf(tag.name)), above(tag.name) ? el("span", { class: "mute el" }, above(tag.name)) : null];
const link = (tag, gone) => el("a", { "data-path": tag.path, role: "link", tabindex: 0, title: gone ? t("tag.isGone", { file: tag.path }) : tag.path }, ...nameParts(tag), gone ? el("span", { class: "sr" }, ` ${t("tag.missing")}`) : null);

// The tags of a message that was sent. A click opens the file.
export const sentTags = (files) => files?.length ? el("ul", { class: "refs", "aria-label": t("tag.list") }, ...files.map((tag) => el("li", { class: "ref" }, link(tag)))) : null;

// Tags for a text field: the list at @, and the labels with an x. place() gives {root, group}, the project to look in.
export function tagging({ field, place, get, set, redraw }) {
  const list = el("ul", { class: "refs", "aria-label": t("tag.list") }), problem = el("p", { class: "wrong", role: "alert" });
  const node = el("div", { class: "tagged", hidden: true }, list, problem);
  let gone = new Set(), got = null, wanted = "", timer = 0;

  const add = (tag) => { if (!get().some((other) => same(other.path, tag.path))) { set([...get(), tag]); draw(); } };
  function remove(tag) { set(get().filter((other) => other !== tag)); draw(); field.focus(); }
  function draw() {
    const tags = get();
    node.hidden = !tags.length;
    setText(problem, tags.some((tag) => gone.has(tag.path)) ? t("tag.gone") : "");
    list.replaceChildren(...tags.map((tag) => el("li", { class: `ref ${gone.has(tag.path) ? "gone" : ""}` }, link(tag, gone.has(tag.path)), iconButton("x", t("tag.remove", { file: leaf(tag.name) }), () => remove(tag)))));
  }

  /* the list at @ */
  const keyOf = (query) => { const { root, group } = place(); return JSON.stringify([root, group, query]); };
  async function load(key) {
    const [root, group, query] = JSON.parse(key);
    let items = [];
    try { ({ items } = await api(`tags?${new URLSearchParams({ root, group, q: query })}`)); } catch { /* no list, and the text can still be sent */ }
    if (key !== wanted) return;
    got = { key, items };
    redraw();
  }
  const source = {
    sign: "@",
    find: /(?:^|[\s(])@([^\s@]*)$/,
    items(query) {
      if (!place().root) return [];
      const key = keyOf(query);
      if (key !== wanted) { wanted = key; clearTimeout(timer); timer = setTimeout(load, got ? 120 : 0, key); }
      // Until the answer is here, what still fits stays.
      const known = !got ? [] : got.key === key ? got.items : got.items.filter((tag) => tag.name.toLowerCase().includes(query.toLowerCase()));
      return known.map((tag) => ({ title: tag.path, text: leaf(tag.name) + (tag.dir ? "/" : ""), parts: () => nameParts(tag).filter(Boolean), run: () => add(tag) }));
    },
    waiting: (query) => !!place().root && got?.key !== keyOf(query),
    rest() { clearTimeout(timer); got = null; wanted = ""; },
  };

  // Marks the tags whose file is gone, or that belong to another project. True when there are none.
  async function look() {
    const tags = get(), { root, group } = place(), paths = tags.map((tag) => tag.path);
    const missing = !tags.length ? [] : root ? (await api("tags/missing", { root, group, paths })).missing : paths;
    if (tags !== get()) return look();
    gone = new Set(missing);
    draw();
    return !gone.size;
  }
  // Agents read what is on the disk. Resolves to false when the message should wait.
  async function saved() {
    const { root } = place(), open = get().filter((tag) => !tag.dir && unsaved(root, tag.path));
    if (!open.length) return true;
    const answer = await ask({ title: t("tag.saveTitle"), body: t("tag.saveText", { files: open.map((tag) => tag.name).join(", ") }), yes: t("tag.save"), no: t("tag.dont") });
    if (answer === false) return true;
    if (answer === null) return false;
    for (const tag of open) {
      try {
        const doc = docOf(root, tag.path);
        if (!doc.state) await readDoc(doc);   // unsaved from an earlier visit, and not looked at yet
        if (!await saveDoc(doc)) { toast(t("tag.notSaved", { file: tag.name })); return false; }
      } catch (error) { toast(error instanceof TypeError ? t("file.notSaved") : error.message); return false; }
    }
    return true;
  }
  return {
    node, source, draw,
    look: () => look().catch(() => true),   // the server looks again before it sends anything
    async ready() {
      if (!get().length) return true;
      return await look().catch(() => true) && saved();
    },
  };
}
