// Tells screen readers what happened, without moving the focus.
import { el } from "./util.js";

function region(role, wait) {
  const node = el("div", { class: "sr", role, "aria-live": role === "alert" ? "assertive" : "polite", "aria-atomic": "true" });
  let waiting = [], timer = 0;
  document.body.append(node);
  return (text) => {
    if (!waiting.includes(text)) waiting.push(text);
    // Things that happen close together are said as one sentence.
    timer ||= setTimeout(() => {
      node.textContent = "";
      const all = waiting.map((part) => /[.!?…]$/.test(part) ? part : part + ".").join(" ");
      waiting = [];
      timer = 0;
      setTimeout(() => { node.textContent = all; }, 50);   // the same words twice are still a change
    }, wait);
  };
}
export const say = region("status", 2000);      // replies and finished work
export const sayNow = region("alert", 100);     // questions and failures
