// Files and folders tagged in a message, and files attached to it. A tag is {path: the full path, name: its folder and the path there, dir}.
// One for some lines also has lines: [first, last] and text, what they say.
// An attached file is a copy. It has size, and attached: its id until the message is sent, then true.
import { t, el, icon, iconButton, api, leaf, setText, AWAY } from "./util.js";
import { docOf, readDoc, saveDoc, unsaved } from "./docs.js";
import { placeIn, same } from "./paths.js";
import { ask } from "./dialog.js";
import { toast } from "./toast.js";

const above = (name) => name.slice(0, name.length - leaf(name).length).replace(/\/$/, "");
const range = ({ lines }) => !lines ? "" : lines[0] === lines[1] ? `:${lines[0]}` : `:${lines.join("-")}`;
// Two tags for the same file, or for the same lines of it.
const equal = (a, b) => same(a.path, b.path) && range(a) === range(b);
// How a tag is sent: only its path, or the lines with their text.
export const sending = (tags) => tags.map(({ path, lines, text, attached }) => attached ? { attached } : lines ? { path, lines, text } : path);
// The tag for a file or folder in one of these folders, or null.
export function tagOf(folders, path, more = {}) {
  const { folder, inner, full } = placeIn(folders, path);
  return folder && { path: full, name: [folders.length > 1 || !inner ? folder.name : "", inner].filter(Boolean).join("/"), dir: false, ...more };
}
const nameParts = (tag) => [icon(tag.dir ? "folder" : "file-code"), el("b", { class: "el" }, leaf(tag.name)), tag.lines ? el("span", { class: "num" }, range(tag)) : null, above(tag.name) ? el("span", { class: "mute el" }, above(tag.name)) : null];
const link = (tag, gone) => el("a", { "data-path": tag.path + range(tag), role: "link", tabindex: 0, title: gone ? t("tag.isGone", { file: tag.path }) : tag.path + range(tag) + (tag.lines ? `\n\n${tag.text}` : "") }, ...nameParts(tag), gone ? el("span", { class: "sr" }, ` ${t("tag.missing")}`) : null);

// An attached file opens in a tab of its own, or, once it is in the project, in Files: see followPath in main.js.
const PICTURE = /\.(png|jpe?g|gif|webp|avif|bmp|ico|svg)$/i, LARGE = 25 * 1024 * 1024;
function attachedLink(tag, address, props = {}, gone = false) {
  const sign = PICTURE.test(tag.name) && !gone ? el("img", { src: address, alt: "", loading: "lazy" }) : icon("paperclip");
  return el("a", { href: address, target: "_blank", rel: "noopener", title: gone ? t("attach.isGone", { file: tag.name }) : tag.name, ...props }, sign, el("b", { class: "el" }, tag.name), gone ? el("span", { class: "sr" }, ` ${t("attach.missing")}`) : null);
}

// The tags of a message that was sent. A click opens the file.
export const sentTags = (files, chat) => files?.length ? el("ul", { class: "refs", "aria-label": t("tag.list") }, ...files.map((tag) => el("li", { class: "ref" },
  tag.attached ? attachedLink(tag, `/api/chats/${encodeURIComponent(chat)}/attachments?name=${encodeURIComponent(tag.name)}`, { "data-attached": tag.name }) : link(tag)))) : null;

/* files dragged over the page */
const hasFiles = (e) => !!e.dataTransfer?.types.includes("Files");
let dragging = 0;
const dragEnd = () => { clearTimeout(dragging); delete document.body.dataset.drag; };
// Shows where to drop. Anywhere else the browser would leave the page and open the file.
addEventListener("dragover", (e) => {
  if (!hasFiles(e)) return;
  document.body.dataset.drag = "";
  clearTimeout(dragging);
  dragging = setTimeout(dragEnd, 600);   // it comes again and again while the files are over the page
  if (!e.defaultPrevented) { e.preventDefault(); e.dataTransfer.dropEffect = "none"; }
});
addEventListener("drop", (e) => { if (hasFiles(e)) { e.preventDefault(); dragEnd(); } });

// Browsers call every pasted picture image.png.
function nameOf(file, pasted) {
  if (!pasted || !/^image\.\w+$/.test(file.name)) return file.name;
  const now = new Date(), two = (n) => String(n).padStart(2, "0");
  return `screenshot ${now.getFullYear()}-${two(now.getMonth() + 1)}-${two(now.getDate())} ${two(now.getHours())}.${two(now.getMinutes())}.${two(now.getSeconds())}${file.name.slice(5)}`;
}

// Tags for a text field: the list at @, attached files, and the labels with an x. place() gives {root, group}, the project to look in.
// whose() names the message being written. It can be another one by the time a file has arrived, so get and set take it.
export function tagging({ field, place, get, set, redraw, whose = () => "" }) {
  const list = el("ul", { class: "refs", "aria-label": t("tag.list") }), problem = el("p", { class: "wrong", role: "alert" }), note = el("p", { class: "mute copies" });
  const node = el("div", { class: "tagged", hidden: true }, list, problem, note);
  let uploads = [], last = Promise.resolve();
  let gone = new Set(), got = null, wanted = "", timer = 0;

  const add = (tag) => { const tags = get(), at = tags.findIndex((other) => equal(other, tag)); set(at < 0 ? [...tags, tag] : tags.with(at, tag)); draw(); };
  function remove(tag) { set(get().filter((other) => other !== tag)); discard(tag); draw(); field.focus(); }
  const discard = ({ attached }) => { if (attached) api(`attachments/${attached}/discard`, {}).catch(() => {}); };   // a copy left behind is deleted later
  function draw() {
    const tags = get(), coming = uploads.filter((job) => job.owner === whose()), lost = tags.filter((tag) => gone.has(tag.path));
    const large = tags.filter((tag) => tag.attached && tag.size >= LARGE).map((tag) => tag.name);
    node.hidden = !tags.length && !coming.length;
    setText(problem, [lost.some((tag) => !tag.attached) && t("tag.gone"), lost.some((tag) => tag.attached) && t("attach.gone")].filter(Boolean).join(" "));
    setText(note, [coming.length || tags.some((tag) => tag.attached) ? t("attach.note") : "", large.length ? t("attach.large", { files: large.join(", ") }) : ""].filter(Boolean).join(" "));
    note.hidden = !note.textContent;
    list.replaceChildren(...tags.map((tag) => el("li", { class: `ref ${gone.has(tag.path) ? "gone" : ""}` },
      tag.attached ? attachedLink(tag, `/api/attachments/${tag.attached}`, {}, gone.has(tag.path)) : link(tag, gone.has(tag.path)),
      iconButton("x", t("tag.remove", { file: leaf(tag.name) + range(tag) }), () => remove(tag)))),
    ...coming.map((job) => el("li", { class: "ref coming" }, el("span", { title: job.name }, icon("loader-circle"), el("b", { class: "el" }, job.name), el("span", { class: "sr" }, ` ${t("attach.coming")}`)),
      iconButton("x", t("tag.remove", { file: job.name }), () => { job.stop.abort(); uploads = uploads.filter((other) => other !== job); draw(); field.focus(); }))));
  }

  /* attached files */
  function attach(files, pasted = false) {
    if (!files.length) return;
    const jobs = files.map((file) => ({ file, name: nameOf(file, pasted), owner: whose(), stop: new AbortController() }));
    uploads.push(...jobs);
    // One after the other, so that large ones leave the browser room for everything else.
    for (const job of jobs) job.done = last = last.then(() => upload(job));
    draw();
  }
  async function upload(job) {
    const { file, name, owner, stop } = job;
    try {
      if (stop.signal.aborted) return true;
      const { file: tag } = await api(`attachments?${new URLSearchParams({ name })}`, null, { body: file, headers: {}, signal: stop.signal });
      if (stop.signal.aborted) discard(tag); else set([...get(owner), tag], owner);
      return true;
    } catch (error) {
      if (stop.signal.aborted) return true;
      toast(error.status ? error.message : t("attach.failed", { file: name }));
      return false;
    } finally {
      uploads = uploads.filter((other) => other !== job);
      draw();
    }
  }
  const input = el("input", { type: "file", multiple: true, hidden: true, onchange: () => { attach([...input.files]); input.value = ""; field.focus(); } });
  const clip = iconButton("paperclip", t("chat.attach"), () => input.click(), { title: `${t("chat.attach")}. ${t("attach.note")}` });
  field.addEventListener("paste", (e) => {
    const files = [...e.clipboardData.files], text = e.clipboardData.getData("text/plain").trim();
    // Word and Excel put a picture of the text beside it, and there the text is meant. Files can bring their names along.
    if (!files.length || (text && !text.split(/\r?\n/).every((line) => files.some((file) => line.endsWith(file.name))))) return;
    e.preventDefault();
    attach(files, true);
  });
  // Files can be dropped anywhere on this part of the page.
  function dropOn(zone) {
    zone.append(el("p", { class: "drop", "aria-hidden": "true" }, icon("paperclip"), t("attach.drop")));
    zone.addEventListener("dragover", (e) => { if (hasFiles(e)) { e.preventDefault(); e.dataTransfer.dropEffect = "copy"; } });
    zone.addEventListener("drop", (e) => {
      if (!hasFiles(e)) return;
      e.preventDefault();
      const items = [...e.dataTransfer.items].filter((item) => item.kind === "file"), whole = items.filter((item) => item.webkitGetAsEntry?.()?.isDirectory);
      if (whole.length) toast(t("attach.folder"));
      attach(items.filter((item) => !whole.includes(item)).map((item) => item.getAsFile()).filter(Boolean));
      field.focus();
    });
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
    if (AWAY) return true;   // only attached files here
    const tags = get(), { root, group } = place(), paths = tags.map((tag) => tag.path);
    const missing = tags.length ? (await api("tags/missing", { root, group, paths })).missing : [];
    if (tags !== get()) return look();
    gone = new Set(missing);
    draw();
    return !gone.size;
  }
  // Agents read what is on the disk. Resolves to false when the message should wait.
  async function saved() {
    const { root } = place(), open = get().filter((tag) => !tag.dir && !tag.attached && unsaved(root, tag.path));
    if (!open.length) return true;
    const answer = await ask({ title: t("tag.saveTitle"), body: t("tag.saveText", { files: [...new Set(open.map((tag) => tag.name))].join(", ") }), yes: t("tag.save"), no: t("tag.dont") });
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
    node, source, draw, add, attach, dropOn, clip, input,
    // For an answer that is given up.
    drop() { for (const job of uploads) job.stop.abort(); for (const tag of get()) discard(tag); },
    look: () => look().catch(() => true),   // the server looks again before it sends anything
    async ready() {
      const coming = await Promise.all(uploads.filter((job) => job.owner === whose()).map((job) => job.done));
      if (coming.includes(false)) return false;
      if (!get().length) return true;
      return await look().catch(() => true) && saved();
    },
  };
}
