// A question in the middle of the page. Resolves to null when cancelled, otherwise to the text typed (or ""), and to false for the second choice, no.
import { t, el, icon, setText } from "./util.js";

export const dialogOpen = () => !!document.querySelector("dialog[open]");
// A window with something to read.
export function sheet(title, body) {
  const box = el("dialog", { class: "dlg", "aria-labelledby": "dialog-title", onclose: () => box.remove() },
    el("form", { method: "dialog" }, el("h2", { id: "dialog-title" }, title), body, el("div", { class: "row end" }, el("button", { class: "tb", autofocus: true }, t("pane.close")))));
  document.body.append(box);
  box.showModal();
}
// A window with a form of its own. Resolves to true when it is accepted. save(): what has to work first. If it fails, the window
// says why and stays, with everything the user typed.
export function form({ title, body, yes, off, save }) {
  return new Promise((resolve) => {
    let done = false;
    const problem = el("p", { class: "bad", role: "alert" }), ok = el("button", { type: "submit", class: "tb pri", disabled: off }, yes);
    async function submit(e) {
      e.preventDefault();
      if (ok.disabled) return;
      ok.disabled = true;
      setText(problem, "");
      try { await save?.(); done = true; box.close(); } catch (error) { setText(problem, error instanceof TypeError ? t("down.title") : error.message); }
      ok.disabled = false;
    }
    const box = el("dialog", { class: "dlg", "aria-labelledby": "dialog-title", onclose: () => { box.remove(); resolve(done); } },
      el("form", { onsubmit: submit }, el("h2", { id: "dialog-title" }, title), ...body, save ? problem : null,
        el("div", { class: "row end" }, el("button", { type: "button", class: "tb", autofocus: true, onclick: () => box.close() }, t("app.cancel")), ok)));
    document.body.append(box);
    box.showModal();
  });
}
// One of several: items are {icon, label, title, off}. Resolves to the picked one, or to null.
export function choose({ title, body, items }) {
  return new Promise((resolve) => {
    let picked = null;
    const box = el("dialog", { class: "dlg", "aria-labelledby": "dialog-title", onclose: () => { box.remove(); resolve(picked); } },
      el("form", { method: "dialog" }, el("h2", { id: "dialog-title" }, title), body ? el("p", { class: "mute" }, body) : null,
        el("ul", { class: "rows choice" }, ...items.map((item) => el("li", {}, el("button", { type: "button", title: item.title, disabled: item.off, onclick: () => { picked = item; box.close(); } }, icon(item.icon), el("span", { class: "el grow" }, item.label))))),
        el("div", { class: "row end" }, el("button", { class: "tb" }, t("app.cancel")))));
    document.body.append(box);
    box.showModal();
    box.querySelector(".rows button:enabled")?.focus();
  });
}
export function ask({ title, body, yes, no, bad, label, value, stem, max = 120 }) {
  return new Promise((resolve) => {
    let answer = null;
    const field = label && el("input", { class: "in", type: "text", id: "dialog-field", value, required: true, maxlength: max, autocomplete: "off" });
    const form = el("form", { onsubmit: (e) => {
      e.preventDefault();
      if (field && !field.value.trim()) return;
      answer = field ? field.value.trim() : "";
      box.close();
    } },
    el("h2", { id: "dialog-title" }, title),
    body ? el("p", {}, body) : null,
    field ? el("div", { class: "f" }, el("label", { for: "dialog-field" }, label), field) : null,
    el("div", { class: "row end" },
      el("button", { type: "button", class: "tb", autofocus: !field, onclick: () => box.close() }, t("app.cancel")),
      no ? el("button", { type: "button", class: "tb", onclick: () => { answer = false; box.close(); } }, no) : null,
      el("button", { type: "submit", class: `tb ${bad ? "bad" : "pri"}` }, yes)));
    const box = el("dialog", { class: "dlg", "aria-labelledby": "dialog-title", onclose: () => { box.remove(); resolve(answer); } }, form);
    document.body.append(box);
    box.showModal();
    if (field) { field.focus(); field.setSelectionRange(0, stem > 0 ? stem : field.value.length); }   // stem: the length of a file name without its ending
  });
}
