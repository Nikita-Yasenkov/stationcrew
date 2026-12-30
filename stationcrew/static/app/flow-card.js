// In a chat, below what the user asked for: the flow an agent wrote or changed, as a picture, with what can be done with it.
import { t, el, icon, setText, AWAY } from "./util.js";
import { flowById, loadFlows, changeFlow, onFlows as watch } from "./flow-book.js";
import { flowPicture } from "./flow-steps.js";
import { needsText, sentence } from "./flow-plan.js";
import { toast } from "./toast.js";
import { say } from "./say.js";

// plan: the flow as it was saved then. onFlow({id, name}) puts it into the message box, and onFlows() shows all of them.
export function flowCard({ plan, onFlow, onFlows }) {
  const about = el("p", { class: "mute" }), now = el("p", { class: "mute", role: "status" });
  const start = el("button", { type: "button", class: "tb pri", onclick: () => onFlow({ id: plan.id, name: flowById(plan.id)?.name || plan.name }) }, icon("arrow-right"), t("flow.go"));
  const change = el("button", { type: "button", class: "tb", onclick: () => onFlow({ make: plan.id, name: flowById(plan.id)?.name || plan.name }) }, icon("pencil"), t("flow.edit"));
  const undo = el("button", { type: "button", class: "tb", onclick: takeBack }, t("toast.undo")), all = el("button", { type: "button", class: "tb", onclick: onFlows }, t("flow.all"));
  const node = el("section", { class: "card made", "aria-label": plan.name }, el("h3", {}, icon("split"), plan.name), about, flowPicture(plan), now, el("div", { class: "row wrap" }, start, change, undo, AWAY ? null : all));
  async function takeBack() {
    undo.disabled = true;
    try { await changeFlow(plan.id, "undo", { version: plan.version }); say(t("flow.undone")); start.focus(); } catch (error) { toast(error instanceof TypeError ? t("down.title") : error.message); } finally { undo.disabled = false; }
  }
  function draw() {
    if (node.parentNode && !node.isConnected) { stop(); return; }   // the chat was closed
    const flow = flowById(plan.id), same = flow?.version === plan.version;
    setText(about, [sentence(plan.about), same && needsText(flow)].filter(Boolean).join(" "));
    about.hidden = !about.textContent;
    start.hidden = change.hidden = !flow;
    undo.hidden = !same;
    setText(now, !loaded || same ? "" : flow ? t("flow.newer") : t("flow.noMore"));
    now.hidden = !now.textContent;
  }
  let loaded = false;
  const stop = watch(draw), seen = () => { loaded = true; draw(); };
  draw();
  loadFlows().then(seen).catch(() => {});
  return node;
}
