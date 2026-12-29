// Every skill the providers can find: read it, and edit your own.
import { t, el, icon, api } from "./util.js";
import { area, input, select, line, lister, group, nothing, editor } from "./form.js";
import { NAMES } from "./models.js";
import { markdown } from "./markdown.js";
import { toast } from "./toast.js";

const rank = (name) => name === "Yours" ? 0 : /^(Project|Controller|Shared)/.test(name) ? 1 : name.startsWith("Synced") ? 2 : name.startsWith("Plugin") ? 3 : 4;
export function skillsPage({ changed }) {
  const list = el("div", { class: "page" }), show = lister(list);
  const find = input({ type: "search", "aria-label": t("skill.find"), placeholder: t("skill.find"), oninput: () => draw() });
  const kind = select([["all", t("skill.all")], ["mine", t("skill.mine")], ...Object.entries(NAMES).map(([id, name]) => [id, t("skill.usedBy", { provider: name })])], "all", { "aria-label": t("skill.kind"), onchange: () => draw() });
  const front = el("div", { class: "fill" }, el("div", { class: "filt plain" }, find, kind), list), node = el("div", { class: "fill" }, front);
  let skills = [], skill = null, file = null, box = null, loaded = false;   // file: another file of the open skill

  async function open(id) {
    try { skill = await api(`catalog/${encodeURIComponent(id)}`); file = box = null; read(); } catch (error) { toast(error.message); }
  }
  async function openFile(name) {
    try { file = await api(`catalog/${encodeURIComponent(skill.id)}/file?name=${encodeURIComponent(name)}`); read(); } catch (error) { toast(error.message); }
  }
  // Links between a skill's own files open here. Other paths in it are only examples.
  function formatted(text) {
    const doc = markdown(text);
    for (const link of doc.querySelectorAll("a[data-path]")) {
      const name = link.dataset.path.replace(/^\.\//, "").replace(/:\d+$/, "");
      if (!skill.files.includes(name)) { link.replaceWith(...link.childNodes); continue; }
      const press = (e) => { if (e.type === "click" || e.key === "Enter") { e.preventDefault(); e.stopPropagation(); openFile(name); } };
      link.addEventListener("click", press);
      link.addEventListener("keydown", press);
    }
    return doc;
  }
  function read() {
    const doc = el("div", { class: "file", tabindex: 0, role: "region", "aria-label": file?.name || skill.name });
    if (file) doc.append(el("div", { class: "doc" }, /\.md$/i.test(file.name) ? formatted(file.text) : el("pre", { class: "raw" }, file.text)));
    else doc.append(el("div", { class: "doc" },
      el("p", {}, skill.description), el("p", { class: "mute path" }, `${skill.group} · ${skill.runtimes.map((id) => NAMES[id]).join(", ")}`), el("p", { class: "mute path" }, skill.path),
      skill.locked ? el("p", { class: "mute" }, t("skill.locked", { why: skill.locked })) : null, el("hr"),
      formatted(skill.text.replace(/^---\n[\s\S]*?\n---[^\n]*\n?/, "")),
      skill.files.length ? el("details", { class: "others" }, el("summary", {}, t("skill.files", { n: skill.files.length })), ...skill.files.map((name) => el("button", { type: "button", onclick: () => openFile(name) }, icon("file-code"), name))) : null));
    node.replaceChildren(doc);
    changed();
    doc.focus({ preventScroll: true });
  }
  async function store(now, text, undo) {
    const old = now.text, next = await api(`catalog/${encodeURIComponent(now.id)}`, { text, version: now.version });
    if (skill?.id === now.id) { skill = next; file = box = null; read(); }
    toast(t(undo ? "toast.undone" : "toast.saved"), undo ? undefined : () => store(next, old, true).catch((error) => toast(error.message)));
  }
  function edit() {
    const text = area(skill.text, { class: "in code-box", spellcheck: "false", "aria-label": "SKILL.md" });
    box = editor([text], { values: () => text.value, save: () => store(skill, text.value) });
    box.node.classList.add("whole");
    node.replaceChildren(box.node);
    changed();
    text.focus();
    text.setSelectionRange(0, 0);
  }
  const editButton = el("button", { type: "button", class: "tb", onclick: edit }, icon("pencil"), t("agent.edit"));
  function draw() {
    if (!loaded) return;
    const words = find.value.trim().toLowerCase().split(/\s+/), groups = new Map();
    for (const item of skills) {
      const text = `${item.name} ${item.description}`.toLowerCase();
      if (!words.every((word) => text.includes(word)) || (kind.value === "mine" ? item.locked : kind.value !== "all" && !item.runtimes.includes(kind.value))) continue;
      groups.set(item.group, [...(groups.get(item.group) || []), item]);
    }
    const parts = [...groups].sort((a, b) => rank(a[0]) - rank(b[0]) || a[0].localeCompare(b[0]));
    show(JSON.stringify(parts), () => parts.length ? parts.flatMap(([name, items]) => [group(name, items.length), el("ul", {}, ...items.map((item) => line({ id: item.id, mark: icon("sparkles"), name: item.name, about: item.description, open: () => open(item.id) })))]) : [nothing(t("skill.none"))]);
  }
  return {
    node, title: () => file ? file.name : skill ? skill.name : "", actions: () => box ? [box.button] : skill && !file && !skill.locked ? [editButton] : [], dirty: () => !!box?.dirty(),
    back() { if (file || box) { file = box = null; read(); } else { skill = null; node.replaceChildren(front); } },
    failed: (text) => { if (!loaded) list.replaceChildren(nothing(text)); },
    async load() { skills = (await api("catalog")).skills; loaded = true; draw(); },
  };
}
