// One menu or small panel at a time, attached to the button that opened it.
import { el, icon } from "./util.js";

let close = null;
export const menuOpen = () => !!close;
export function closeMenu(refocus = true) { close?.(refocus); }

// at: [x, y] opens it at the pointer instead of below the button. Returns false if this press closed it.
export function openPanel(button, panel, at) {
  const folds = button.getAttribute("role") === "treeitem";   // there, expanded means the folder
  const again = !at && !folds && button.getAttribute("aria-expanded") === "true";
  closeMenu(false);
  if (again) { button.focus(); return false; }
  const width = innerWidth, space = 8;
  const outside = (e) => { if (!panel.contains(e.target) && !button.contains(e.target)) close(false); };
  const resized = () => { if (innerWidth !== width) close(false); };   // a phone's keyboard changes only the height
  close = (refocus) => {
    close = null;
    document.removeEventListener("pointerdown", outside, true);
    removeEventListener("resize", resized);
    if (!folds) button.setAttribute("aria-expanded", "false");
    panel.remove();
    if (refocus) button.focus();
  };
  document.getElementById("layer").append(panel);
  if (!folds) button.setAttribute("aria-expanded", "true");
  const box = button.getBoundingClientRect(), [left, below, above] = at ? [at[0], at[1], at[1]] : [box.left, box.bottom + 4, box.top - 4];
  // The page leaves out the edges of a phone, and what its keyboard covers.
  const page = document.body.getBoundingClientRect(), { paddingLeft, paddingRight } = getComputedStyle(document.body);
  panel.style.left = Math.max(space + parseFloat(paddingLeft), Math.min(left, innerWidth - parseFloat(paddingRight) - panel.offsetWidth - space)) + "px";
  panel.style.top = Math.max(space + page.top, below + panel.offsetHeight > page.bottom - space ? above - panel.offsetHeight : below) + "px";
  document.addEventListener("pointerdown", outside, true);
  addEventListener("resize", resized);
  return true;
}

// Each item is {icon, label, run, checked, off, bad}, {head} for a heading, or "-" for a line.
export function openMenu(button, items, label, at) {
  const menu = el("div", { class: "pop menu", role: "menu", "aria-label": label });
  for (const item of items) {
    if (item === "-") { menu.append(el("hr")); continue; }
    if (item.head) { menu.append(el("p", { class: "mute head-line", role: "presentation" }, item.head)); continue; }
    const radio = item.checked !== undefined;
    menu.append(el("button", {
      type: "button", role: radio ? "menuitemradio" : "menuitem", tabindex: -1, title: item.title, disabled: item.off, class: item.bad ? "bad" : null,
      "aria-checked": radio ? String(item.checked) : null,
      onclick: () => { closeMenu(); item.run(); },
    }, item.icon ? icon(item.icon) : el("span", { class: "no-icon" }), el("span", { class: "el grow" }, item.label), item.checked ? icon("check") : null));
  }
  menu.addEventListener("keydown", (e) => {
    if (e.key === "Tab") { closeMenu(); return; }   // focus goes back to the button, and Tab moves on from there
    const step = { ArrowDown: 1, ArrowUp: -1, Home: 0, End: 0 }[e.key];
    if (step === undefined) return;
    e.preventDefault();
    const all = [...menu.querySelectorAll("button:not(:disabled)")], now = all.indexOf(document.activeElement);
    all[e.key === "Home" ? 0 : e.key === "End" ? all.length - 1 : (now + step + all.length) % all.length]?.focus();
  });
  if (openPanel(button, menu, at)) (menu.querySelector("[aria-checked=true]:not(:disabled)") || menu.querySelector("button:not(:disabled)"))?.focus();
}
