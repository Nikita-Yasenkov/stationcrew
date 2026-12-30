// Every skill the providers can find: read it, edit your own, and move or copy it to another project.
import { t, el, icon, iconButton, api } from "./util.js";
import { area, input, select, line, lister, group, nothing, editor } from "./form.js";
import { NAMES } from "./models.js";
import { markdown } from "./markdown.js";
import { toast } from "./toast.js";
import { choose } from "./dialog.js";
import { openMenu } from "./menu.js";

const rank = (name) => name === "Yours" ? 0 : /^(Project|Controller|Shared)/.test(name) ? 1 : /^(Comes with stationcrew|Synced)/.test(name) ? 2 : name.startsWith("Plugin") ? 3 : 4;
// The providers that use a skill. One that comes with stationcrew has none until it is copied, and then it is for all.
const users = (item, all) => (all && !item.runtimes.length ? Object.keys(NAMES) : item.runtimes).map((id) => NAMES[id]).join(", ");
export function skillsPage({ changed, onSkills }) {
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
      el("p", {}, skill.description), el("p", { class: "mute path" }, [skill.group, users(skill)].filter(Boolean).join(" · ")), el("p", { class: "mute path" }, skill.path),
      skill.locked ? el("p", { class: "mute" }, t("skill.locked", { why: skill.locked })) : skill.stays ? el("p", { class: "mute path" }, t("skill.stays", { why: skill.stays })) : null, el("hr"),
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
  // Moves or copies a skill, and stays on the page that shows it.
  async function send(item, keep) {
    const way = (id, what) => `catalog/${encodeURIComponent(id)}/${what}`, shown = async (from, id) => {
      if (skill?.id === from && !box) await open(id);
      await load();
      onSkills();
      if (!skill && document.activeElement === document.body) [...list.querySelectorAll("[data-key]")].find((row) => row.dataset.key === id)?.focus({ preventScroll: true });   // its row has moved too
    };
    const label = (place) => place.path ? place.name : t("skill.everywhere");
    try {
      const { places } = await api(way(item.id, "places"));
      const picked = await choose({ title: t(keep ? "skill.copyTitle" : "skill.moveTitle", { skill: item.name }), body: t("skill.finds", { providers: users(item, true) }),
        items: places.map((place) => ({ icon: place.path ? "folder" : "laptop", label: place.taken ? t("skill.has", { folder: label(place) }) : label(place), title: place.path, off: place.taken, place })) });
      if (!picked) return;
      const { id } = await api(way(item.id, "place"), { to: picked.place.path, keep });
      await shown(item.id, keep ? item.id : id);
      toast(t(keep ? "skill.copied" : "toast.moved", { file: item.name, folder: label(picked.place) }), async () => {
        try { const { id: old } = await api(way(id, "back"), {}); await shown(id, old); toast(t("toast.undone")); } catch (error) { toast(error.message); }
      });
    } catch (error) { toast(error instanceof TypeError ? t("down.title") : error.message); }
  }
  const menu = (item) => [
    item.locked ? null : { icon: "folder", label: t("skill.move"), title: item.stays, off: !!item.stays, run: () => send(item, false) },
    { icon: "copy", label: t("skill.copy"), run: () => send(item, true) },
  ].filter(Boolean);
  const more = iconButton("ellipsis", t("skill.more"), () => openMenu(more, menu(skill), t("skill.more")), { "aria-haspopup": "menu", "aria-expanded": "false" });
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
    show(JSON.stringify(parts), () => parts.length ? parts.flatMap(([name, items]) => [group(name, items.length), el("ul", {}, ...items.map((item) => line({ id: item.id, mark: icon("sparkles"), name: item.name, about: item.description, open: () => open(item.id), menu: () => menu(item) })))]) : [nothing(t("skill.none"))]);
  }
  async function load() { skills = (await api("catalog")).skills; loaded = true; draw(); }
  return {
    node, title: () => file ? file.name : skill ? skill.name : "", actions: () => box ? [box.button] : skill && !file ? [skill.locked ? null : editButton, more].filter(Boolean) : [], dirty: () => !!box?.dirty(),
    back() { if (file || box) { file = box = null; read(); } else { skill = null; node.replaceChildren(front); } },
    failed: (text) => { if (!loaded) list.replaceChildren(nothing(text)); },
    load,
  };
}
