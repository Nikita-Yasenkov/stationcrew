// Which folder of its project a chat works in: a button in the message box, and a line on the page of a new chat.
// Both use get() for {folders, path, busy}, with an empty path for all folders, and set(path). A single folder leaves nothing to choose.
import { t, el, icon, setText, setAttr } from "./util.js";
import { openMenu } from "./menu.js";

const nameOf = ({ folders, path }) => folders.find((item) => item.path === path)?.name || t("focus.all");

export function focusButton(get, set) {
  const name = el("span", { class: "el" });
  const button = el("button", { type: "button", class: "chip opt where-to", "aria-haspopup": "menu", "aria-expanded": "false", title: t("focus.title"), hidden: true, onclick: open }, icon("folder"), name, icon("chevron-down"));
  function open() {
    const { folders, path, busy } = get();
    openMenu(button, [
      { head: t(busy ? "focus.busy" : "focus.title") },
      { icon: "layers", label: t("focus.all"), checked: !path, off: busy, run: () => set("") },
      ...folders.map((item) => ({ icon: "folder", label: item.name, title: item.exists ? item.path : t("folders.gone", { path: item.path }), checked: item.path === path, off: busy || !item.exists, run: () => set(item.path) })),
    ], t("focus.title"));
  }
  return { button, draw() {
    const now = get(), text = nameOf(now);
    button.hidden = now.folders.length < 2;
    setText(name, text);
    setAttr(button, "aria-label", `${t("focus.title")}: ${text}`);
  } };
}

export function focusLine(get, set) {
  const row = el("div", { class: "row", role: "group", "aria-label": t("focus.title") }), note = el("p", { class: "mute" }), node = el("div", { class: "focus" }, row, note);
  let buttons = [], shown = "";
  return { node, draw(wanted) {
    const now = get(), key = JSON.stringify(now.folders);
    node.hidden = !wanted || now.folders.length < 2;
    if (node.hidden) return;
    if (key !== shown) {
      shown = key;
      buttons = [{ path: "", name: t("focus.all"), exists: true }, ...now.folders].map((item) => Object.assign(el("button", { type: "button", class: "tb", title: !item.path ? null : item.exists ? item.path : t("folders.gone", { path: item.path }), disabled: !item.exists, onclick: () => set(item.path) }, icon(item.path ? "folder" : "layers"), el("span", { class: "el" }, item.name)), { path: item.path }));
      row.replaceChildren(el("span", { class: "mute" }, t("focus.in")), ...buttons);
    }
    for (const button of buttons) setAttr(button, "aria-pressed", button.path === now.path);
    setText(note, now.path ? t("focus.oneNote", { folder: nameOf(now) }) : t("focus.allNote", { folder: now.folders[0].name }));
  } };
}
