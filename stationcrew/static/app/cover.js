// What a document's viewer shows over its pages: a message, or a question. And the line above them.
import { el, icon, setText } from "./util.js";

export function cover(focus) {
  const over = el("div", { class: "doc-over" }), line = el("div", { class: "note", role: "status" }, icon("triangle-alert"), el("span", { class: "grow" }));
  let shown = "";
  over.hidden = line.hidden = true;
  function show(key, ...content) {
    if (shown === key) return;
    const inside = over.contains(document.activeElement);
    shown = key;
    over.hidden = !key;
    over.replaceChildren(...content);
    if (inside) (over.querySelector("input") || { focus }).focus();
  }
  return {
    over, line, show,
    hide: () => show(""),
    message: (text) => show(text, el("p", { class: "mute pad", role: "status" }, text)),
    warn(text) { line.hidden = !text; setText(line.lastElementChild, text); },
  };
}
