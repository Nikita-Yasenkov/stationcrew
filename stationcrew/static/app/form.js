// The parts that the Team, Connections and Settings pages are made of.
import { t, el, icon, iconButton, setText } from "./util.js";
import { openMenu } from "./menu.js";

let count = 0;
// A label with its control below it.
export function field(label, control, note) {
  control.id ||= `field-${++count}`;
  const help = note && el("p", { class: "mute", id: `${control.id}-note` }, note);
  if (help) control.setAttribute("aria-describedby", help.id);
  return el("div", { class: "f" }, el("label", { for: control.id }, label), control, help);
}
export const input = (props) => el("input", { class: "in", type: "text", autocomplete: "off", ...props });
export const area = (value, props) => Object.assign(el("textarea", { class: "in", ...props }), { value });
// options: [[value, text], …]
export const select = (options, value, props) => el("select", { class: "in", ...props }, ...options.map(([key, text]) => el("option", { value: key, selected: key === value }, text)));

export function flip(label, on, onflip, props = {}) {
  const button = el("button", { type: "button", class: "sw", role: "switch", "aria-label": label, "aria-checked": String(!!on), onclick: () => { const now = button.getAttribute("aria-checked") !== "true"; button.setAttribute("aria-checked", String(now)); onflip(now); }, ...props }, el("i"));
  return button;
}
export const flipField = (label, note, on, onflip) => el("div", { class: "row" }, el("div", { class: "grow" }, el("b", {}, label), note ? el("p", { class: "mute" }, note) : null), flip(label, on, onflip));
export function choice(label, options, value, onpick) {
  const group = el("div", { class: "seg", role: "group", "aria-label": label }, ...options.map(([key, name, text]) => el("button", { type: "button", "aria-pressed": String(key === value), onclick: (e) => {
    for (const button of group.children) button.setAttribute("aria-pressed", String(button === e.currentTarget));
    onpick(key);
  } }, icon(name), text)));
  return group;
}
// A button with an icon and a text. On a phone only the icon shows.
export const action = (name, label, onclick, main) => el("button", { type: "button", class: `tb ${main ? "pri" : ""} short`, "aria-label": label, title: label, onclick }, icon(name), el("span", {}, label));

// One line of a list. Pressing it opens it; the rest are extra parts at its end.
export function line({ mark, name, about, open, extra = [], menu, id }) {
  const text = [el("b", {}, name), el("span", { class: "el" }, about || "")];
  const more = menu && iconButton("ellipsis", t("crew.more", { agent: name }), () => openMenu(more, menu(), t("crew.more", { agent: name })), { "aria-haspopup": "menu", "aria-expanded": "false", "data-key": `${id} more` });
  return el("li", { class: "li", oncontextmenu: menu && ((e) => { e.preventDefault(); openMenu(more, menu(), t("crew.more", { agent: name }), e.clientX || e.clientY ? [e.clientX, e.clientY] : undefined); }) },
    mark || null, open ? el("button", { type: "button", class: "open", onclick: open, "data-key": id }, ...text) : el("div", { class: "open" }, ...text), ...extra, more || null);
}
// Replaces a list only when it changed, and keeps the keyboard where it was.
export function lister(node) {
  let shown = null;
  return (key, make) => {
    if (key === shown) return;
    const focused = node.contains(document.activeElement) && document.activeElement.dataset.key, top = node.scrollTop;
    shown = key;
    node.replaceChildren(...make().filter(Boolean));
    node.scrollTop = top;
    if (focused) [...node.querySelectorAll("[data-key]")].find((part) => part.dataset.key === focused)?.focus({ preventScroll: true });
  };
}
export const group = (label, n) => el("h2", { class: "part" }, label, n === undefined ? null : el("span", { class: "num" }, String(n)));
export const nothing = (text) => el("p", { class: "mute pad" }, text);

// A form with a save button in the page's header. It knows whether it holds unsaved changes.
export function editor(parts, { values, save, isNew }) {
  const problem = el("p", { class: "bad", role: "alert" }), node = el("form", { class: "form" }, ...parts.filter(Boolean), problem);
  let saved = JSON.stringify(values()), busy = false;
  const button = el("button", { type: "button", class: "tb pri", onclick: () => submit() }, t("file.save"));
  const dirty = () => JSON.stringify(values()) !== saved;
  const draw = () => { button.disabled = busy || (!isNew && !dirty()); };
  async function submit() {
    if (button.disabled || !node.reportValidity()) return;
    busy = true;
    draw();
    setText(problem, "");
    try { const now = JSON.stringify(values()); await save(); saved = now; } catch (error) { setText(problem, error instanceof TypeError ? t("down.title") : error.message); problem.scrollIntoView({ block: "nearest" }); }
    busy = false;
    draw();
  }
  node.addEventListener("submit", (e) => { e.preventDefault(); submit(); });
  for (const kind of ["input", "change", "click"]) node.addEventListener(kind, () => setTimeout(draw));
  draw();
  return { node, button, dirty };
}
