// Short messages at the bottom, some with an undo. They leave after 8 seconds, but never while pointed at or focused.
import { t, el, iconButton } from "./util.js";
import { say } from "./say.js";

const TIME = 8000, MOST = 3;
const box = el("div", { class: "toasts" });
document.body.append(box);
let after = () => {};
// Where the focus goes when a message with the focus leaves.
export const toastFocus = (move) => { after = move; };

export function toast(text, undo, label = "toast.undo") {
  let left = TIME, since = 0, timer = 0;
  const end = () => { clearTimeout(timer); const inside = node.contains(document.activeElement); node.remove(); if (inside) after(); };
  const stop = () => { if (timer) { clearTimeout(timer); timer = 0; left -= Date.now() - since; } };
  const go = () => { if (!timer && node.isConnected && !node.matches(":hover, :focus-within")) { since = Date.now(); timer = setTimeout(end, Math.max(left, 1000)); } };
  const node = el("div", { class: "toast", onpointerenter: stop, onpointerleave: go, onfocusin: stop, onfocusout: () => setTimeout(go) },
    el("span", { class: "grow" }, text),
    undo ? el("button", { type: "button", class: "tb", onclick: () => { end(); undo(); } }, t(label)) : null,
    iconButton("x", t("toast.dismiss"), end));
  node.end = end;
  box.append(node);
  while (box.children.length > MOST) box.firstElementChild.end();
  go();
  say(text);
}
