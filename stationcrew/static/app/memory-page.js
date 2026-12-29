// What every agent in a project reads before each turn.
import { t, el, api, setText, leaf } from "./util.js";
import { field, area, select, nothing, editor } from "./form.js";
import { toast } from "./toast.js";

const LIMIT = 4000;   // agents get this many characters
export function memoryPage({ changed, leave, project, reload }) {
  const node = el("div", { class: "fill" });
  let folder = project() || "", before = "", box = null, folders = null;
  const ask = () => api("memory" + (folder ? `?project=${encodeURIComponent(folder)}` : ""));
  function show(data) {
    before = data.text;
    const text = area(before, { rows: 16, class: "in tall" }), count = el("p", { class: "mute" });
    const pick = select(folders.map((path) => [path, `${leaf(path)} · ${path}`]), folder, { onchange: async () => { const next = pick.value; pick.value = folder; if (await leave()) { folder = next; box = null; reload(); } } });
    const tell = () => { const n = text.value.length; setText(count, t(n > LIMIT ? "memory.over" : "memory.count", { n: n.toLocaleString(), most: LIMIT.toLocaleString() })); count.classList.toggle("asked", n > LIMIT); };
    text.addEventListener("input", tell);
    box = editor([folders.length ? field(t("app.project"), pick) : null, field(t("team.memory"), text, t("memory.note")), count, el("p", { class: "mute path" }, data.path)], { values: () => text.value.trim(), save: async () => {
      const got = await api("memory", { text: text.value, before, project: folder || null });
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
        folders = (await api("folders")).folders.filter((item) => item.exists).map((item) => item.path);
        if (!folders.includes(folder)) folder = folders[0] || "";
      }
      const asked = folder, data = await ask();
      // Text being edited is never replaced. Saving says so if an agent changed it meanwhile.
      if (asked === folder && (!box || (!box.dirty() && data.text !== before && !node.contains(document.activeElement)))) show(data);
    },
  };
}
