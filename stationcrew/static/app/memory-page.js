// What agents read before each turn: the memory of their project, then that of the folder they work in.
import { t, el, api, setText, leaf } from "./util.js";
import { field, area, select, nothing, editor } from "./form.js";
import { toast } from "./toast.js";

const LIMIT = 4000;   // agents get this many characters
export function memoryPage({ changed, leave, project, group, reload }) {
  const node = el("div", { class: "fill" });
  // Which memory: "project:" and an id, or a folder.
  let folder = group() ? `project:${group()}` : project() || "", parts = [], before = "", box = null, folders = null;
  const named = () => folder.startsWith("project:") ? folder.slice(8) : "";
  const where = () => named() ? { group: named() } : folder ? { project: folder } : {};
  const ask = () => api(`memory?${new URLSearchParams(where())}`);
  function show(data) {
    before = data.text;
    const text = area(before, { rows: 16, class: "in tall" }), count = el("p", { class: "mute" });
    const pick = select(folders, folder, { onchange: async () => { const next = pick.value; pick.value = folder; if (await leave()) { folder = next; box = null; reload(); } } });
    const tell = () => { const n = text.value.length; setText(count, t(n > LIMIT ? "memory.over" : "memory.count", { n: n.toLocaleString(), most: LIMIT.toLocaleString() })); count.classList.toggle("asked", n > LIMIT); };
    text.addEventListener("input", tell);
    box = editor([folders.length ? field(t("memory.whose"), pick) : null, field(t("team.memory"), text, t(!named() && parts.includes(folder) ? "memory.noteFolder" : "memory.note")), count, el("p", { class: "mute path" }, data.path)], { values: () => text.value.trim(), save: async () => {
      const got = await api("memory", { text: text.value, before, ...where() });
      before = got.text;
      toast(t("toast.saved"));
    } });
    tell();
    node.replaceChildren(box.node);
    changed();
  }
  return {
    node, title: () => "", actions: () => box ? [box.button] : [], dirty: () => !!box?.dirty(), back() {},
    failed: (text) => { if (!box) node.replaceChildren(nothing(text)); },
    async load() {
      if (!folders) {
        const all = await api("folders");
        parts = all.projects.flatMap((item) => item.folders.map((part) => part.path));
        folders = [...all.projects.map((item) => [`project:${item.id}`, t("memory.project", { project: item.name })]), ...all.folders.filter((item) => item.exists).map((item) => [item.path, `${leaf(item.path)} · ${item.path}`])];
        if (!folders.some(([key]) => key === folder)) folder = folders[0]?.[0] || "";
      }
      const asked = folder, data = await ask();
      // Text being edited is never replaced. Saving says so if an agent changed it meanwhile.
      if (asked === folder && (!box || (!box.dirty() && data.text !== before && !node.contains(document.activeElement)))) show(data);
    },
  };
}
