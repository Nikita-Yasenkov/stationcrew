// The flow a message starts, makes or changes: the button in the message box, and what is shown above the text once one is chosen.
import { t, el, icon, iconButton, setText, agentName, AWAY } from "./util.js";
import { openMenu, closeMenu, menuOpen } from "./menu.js";
import { flowOf, setFlow } from "./views.js";
import { flowsNow, flowById, loadFlows, onFlows } from "./flow-book.js";
import { needsText, joinsText, sentence } from "./flow-plan.js";
import { presets } from "./models.js";
import { say } from "./say.js";

// What is chosen is kept with the message: {id, name, instead} to start a flow, or {make, name}, with "new" or the id of the flow to change.
// whose() names the message being written, and place() the project it is for. changed() runs when a flow was chosen or left out.
export function flowPick({ field, whose, place, changed, onAll }) {
  const button = el("button", { type: "button", class: "ib", "aria-label": t("flow.start"), title: t("flow.start"), "aria-haspopup": "menu", "aria-expanded": "false", onclick: open }, icon("split"));
  const name = el("b", { class: "el grow" }), needs = el("p", { class: "mute" }), joins = el("p", { class: "mute" }), swaps = el("div", { class: "swaps" }), wrong = el("p", { class: "wrong", role: "alert" });
  const node = el("section", { class: "starts", "aria-label": t("flow.start"), hidden: true }, el("div", { class: "row" }, icon("split"), name, iconButton("x", t("flow.leave"), () => pick(null))), needs, joins, swaps);
  let drawn = "", failed = false;
  const pick = (choice) => { setFlow(whose(), choice); draw(); changed(); field.focus(); };
  // Until the server has answered, only the name is known.
  function now() {
    const saved = flowOf(whose());
    if (!saved) return null;
    return saved.make ? { make: saved.make, title: saved.make === "new" ? t("flow.new") : t("flow.change", { name: flowById(saved.make)?.name || saved.name }) }
      : { title: flowById(saved.id)?.name || saved.name, flow: flowById(saved.id), instead: saved.instead || {} };
  }

  async function open() {
    if (menuOpen()) { closeMenu(); return; }
    try { await loadFlows(); } catch { say(t("app.error")); return; }
    if (!button.isConnected) return;
    const chosen = flowOf(whose()), root = place().root;
    openMenu(button, [
      { head: t("flow.start") },
      ...flowsNow().map((flow) => ({ label: flow.name, title: flow.project && !root ? t("flow.noProject") : flow.about, checked: flow.id === chosen?.id, off: flow.project && !root, run: () => pick({ id: flow.id, name: flow.name, instead: {} }) })),
      "-", { icon: "plus", label: t("flow.newMenu"), run: () => pick({ make: "new", name: "" }) }, ...(AWAY ? [] : [{ icon: "split", label: t("flow.all"), run: onAll }]),
    ], t("flow.start"));
  }
  function swap({ agent, steps }, instead) {
    const team = presets().filter((item) => !item.master).map((item) => item.name), id = `swap-${agent}`;
    const box = el("select", { class: "in", id, onchange: () => { setFlow(whose(), { ...flowOf(whose()), instead: { ...instead, [agent]: box.value } }); draw(); } },
      el("option", { value: "" }, t("flow.choose")), ...team.map((who) => el("option", { value: who, selected: who === instead[agent] }, agentName(who))));
    return el("div", { class: "row wrap" }, el("label", { for: id }, t("flow.gone", { agent: agentName(agent), steps: steps.join(", ") })), box);
  }
  function draw() {
    if (flowOf(whose()) && !flowsNow() && !failed) loadFlows().catch(() => { failed = true; });
    const at = now(), told = JSON.stringify([whose(), at, presets().map((item) => item.name)]);
    if (told === drawn) return;
    drawn = told;
    node.hidden = !at;
    button.classList.toggle("on", !!at);
    wrong.remove();
    if (!at) { swaps.replaceChildren(); return; }
    const { flow, instead } = at, focused = document.activeElement?.id;
    setText(name, at.title);
    setText(needs, at.make ? t(at.make === "new" ? "flow.newNote" : "flow.changeNote") : flow ? [sentence(flow.about), needsText(flow)].filter(Boolean).join(" ") : flowsNow() ? t("flow.noMore") : "");
    needs.hidden = !needs.textContent;
    setText(joins, flow ? joinsText(flow) : "");
    joins.hidden = !joins.textContent;
    swaps.replaceChildren(...(flow?.removed || []).map((gone) => swap(gone, instead)));
    if (focused && swaps.querySelector(`#${CSS.escape(focused)}`)) swaps.querySelector(`#${CSS.escape(focused)}`).focus();
  }
  onFlows(() => { draw(); changed(); });
  return {
    node, button, draw, pick,
    // What the message box asks for, if a flow is chosen.
    asks() { const at = now(); return !at ? "" : at.make ? t(at.make === "new" ? "flow.newBox" : "flow.changeBox") : at.flow?.ask || t("flow.addBox"); },
    // A flow that asks for nothing can start without a word.
    bare: () => { const flow = now()?.flow; return !!flow && !flow.ask; },
    // Whether the message can be sent: somebody has to do every step.
    ready() {
      const at = now(), open = at?.flow?.removed.find((gone) => !at.instead[gone.agent]);
      if (!open) return true;
      setText(wrong, t("flow.chooseFirst", { agent: agentName(open.agent) }));
      node.append(wrong);
      swaps.querySelector(`#${CSS.escape(`swap-${open.agent}`)}`)?.focus();
      return false;
    },
    sending: () => { const saved = flowOf(whose()); return !saved ? {} : saved.make ? { make: saved.make } : { flow: saved.id, instead: saved.instead }; },
  };
}
