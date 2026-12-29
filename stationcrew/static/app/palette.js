// Search and commands. Typing filters; the focus stays in the field while the arrows move the selection.
import { t, el, icon, setAttr } from "./util.js";

// Each item is {icon, label, hint, keys, run}. more(text) finds further ones, such as files.
export function openPalette(items, more) {
  let found = [], extra = [], at = 0, chosen = null, timer = 0;
  const back = document.activeElement;
  const field = el("input", { type: "text", role: "combobox", "aria-expanded": "true", "aria-controls": "palette-list", "aria-autocomplete": "list", "aria-label": t("top.search"), placeholder: t("pal.box"), autocomplete: "off", spellcheck: "false" });
  const list = el("ul", { id: "palette-list", role: "listbox", "aria-label": t("top.search") }), none = el("p", { class: "mute", role: "status" });
  const box = el("dialog", { class: "dlg pal", "aria-label": t("top.search"), onclose: () => { box.remove(); if (back?.isConnected) back.focus(); chosen?.run(); } }, field, list, none);
  const pick = (item) => { chosen = item; box.close(); };
  function select(next) {
    at = found.length ? (next + found.length) % found.length : 0;
    [...list.children].forEach((row, i) => setAttr(row, "aria-selected", i === at));
    if (found.length) { setAttr(field, "aria-activedescendant", `palette-${at}`); list.children[at].scrollIntoView({ block: "nearest" }); } else field.removeAttribute("aria-activedescendant");
  }
  function look() {
    const text = field.value.trim();
    clearTimeout(timer);
    extra = [];
    fill();
    if (more && text.length > 1) timer = setTimeout(async () => {
      const got = await more(text).catch(() => []);
      if (text === field.value.trim() && box.open) { extra = got; fill(at); }
    }, 150);
  }
  function fill(chosenRow = 0) {
    const words = field.value.toLowerCase().split(/\s+/).filter(Boolean);
    found = items.filter((item) => { const text = `${item.label} ${item.hint || ""}`.toLowerCase(); return words.every((word) => text.includes(word)); }).concat(extra);
    list.replaceChildren(...found.map((item, i) => el("li", { role: "option", id: `palette-${i}`, onclick: () => pick(item) },
      icon(item.icon), el("span", { class: "el" }, item.label), item.hint ? el("span", { class: "mute el" }, item.hint) : null, item.keys ? el("kbd", {}, item.keys) : null)));
    list.hidden = !found.length;
    none.textContent = found.length ? "" : t("pal.none");
    select(chosenRow);
  }
  field.addEventListener("input", look);
  box.addEventListener("keydown", (e) => {
    if (e.isComposing) return;
    if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k") { e.preventDefault(); box.close(); }
    else if (e.key === "ArrowDown" || e.key === "ArrowUp") { e.preventDefault(); select(at + (e.key === "ArrowDown" ? 1 : -1)); }
    else if (e.key === "Enter") { e.preventDefault(); if (found[at]) pick(found[at]); }
    else if (e.key === "Tab") e.preventDefault();
  });
  box.addEventListener("pointerdown", (e) => { if (e.target === box) box.close(); });
  document.body.append(box);
  fill();
  box.showModal();
  field.focus();
}
