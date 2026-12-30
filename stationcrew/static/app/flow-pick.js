// The flow a message starts: the button in the message box, and what is shown above the text once one is chosen.
import { t, el, icon, iconButton, api, setText, agentName } from "./util.js";
import { openMenu, closeMenu, menuOpen } from "./menu.js";
import { flowOf, setFlow } from "./views.js";
import { presets } from "./models.js";
import { say } from "./say.js";

let offered = null, asked = null;   // what the server offers, kept for all chats
const loadFlows = () => asked ||= api("flows").then((got) => { offered = got.flows; }).finally(() => { asked = null; });

// whose() names the message being written, and place() the project it is for. changed() runs when a flow was chosen or left out.
export function flowPick({ field, whose, place, changed }) {
  const button = el("button", { type: "button", class: "ib", "aria-label": t("flow.start"), title: t("flow.start"), "aria-haspopup": "menu", "aria-expanded": "false", onclick: open }, icon("split"));
  const name = el("b", { class: "el grow" }), needs = el("p", { class: "mute" }), joins = el("p", { class: "mute" }), swaps = el("div", { class: "swaps" }), wrong = el("p", { class: "wrong", role: "alert" });
  const node = el("section", { class: "starts", "aria-label": t("flow.start"), hidden: true }, el("div", { class: "row" }, icon("split"), name, iconButton("x", t("flow.leave"), () => { setFlow(whose(), null); draw(); changed(); field.focus(); })), needs, joins, swaps);
  let drawn = "";
  // Until the server has answered, only the name is known.
  const now = () => { const saved = flowOf(whose()); return saved ? { flow: offered?.find((item) => item.id === saved.id) || { id: saved.id, name: saved.name, about: "", new: [], removed: [] }, instead: saved.instead || {} } : null; };

  async function open() {
    if (menuOpen()) { closeMenu(); return; }
    try { await loadFlows(); } catch { say(t("app.error")); return; }
    if (!button.isConnected) return;
    const chosen = flowOf(whose())?.id;
    openMenu(button, [
      { head: t("flow.start") },
      ...offered.map((flow) => ({ label: flow.name, title: flow.project && !place().root ? t("flow.noProject") : flow.about, checked: flow.id === chosen, off: flow.project && !place().root, run: () => { setFlow(whose(), { id: flow.id, name: flow.name, instead: {} }); draw(); changed(); field.focus(); } })),
    ], t("flow.start"));
  }
  function swap({ agent, steps }, instead) {
    const team = presets().filter((item) => !item.master).map((item) => item.name), id = `swap-${agent}`;
    const box = el("select", { class: "in", id, onchange: () => { setFlow(whose(), { ...flowOf(whose()), instead: { ...instead, [agent]: box.value } }); draw(); } },
      el("option", { value: "" }, t("flow.choose")), ...team.map((who) => el("option", { value: who, selected: who === instead[agent] }, agentName(who))));
    return el("div", { class: "row wrap" }, el("label", { for: id }, t("flow.gone", { agent: agentName(agent), steps: steps.join(", ") })), box);
  }
  function draw() {
    if (flowOf(whose()) && !offered && !asked) loadFlows().then(() => { draw(); changed(); }).catch(() => {});
    const at = now(), told = JSON.stringify([whose(), at, presets().map((item) => item.name)]);
    if (told === drawn) return;
    drawn = told;
    node.hidden = !at;
    button.classList.toggle("on", !!at);
    wrong.remove();
    if (!at) { swaps.replaceChildren(); return; }
    const { flow, instead } = at, focused = document.activeElement?.id;
    setText(name, flow.name);
    needs.hidden = !flow.about;
    if (flow.about) setText(needs, `${flow.about}. ${t(flow.each ? "flow.needsEach" : "flow.needs", { n: flow.runs, each: flow.each, thing: flow.thing })}`);
    setText(joins, flow.new.length ? t("flow.joins", { agents: flow.new.map(agentName).join(", ") }) : "");
    joins.hidden = !joins.textContent;
    swaps.replaceChildren(...flow.removed.map((gone) => swap(gone, instead)));
    if (focused && swaps.querySelector(`#${CSS.escape(focused)}`)) swaps.querySelector(`#${CSS.escape(focused)}`).focus();
  }
  return {
    node, button, draw,
    name: () => now()?.flow.name || "",
    // Whether the message can be sent: somebody has to do every step.
    ready() {
      const at = now(), open = at?.flow.removed.find((gone) => !at.instead[gone.agent]);
      if (!open) return true;
      setText(wrong, t("flow.chooseFirst", { agent: agentName(open.agent) }));
      node.append(wrong);
      swaps.querySelector(`#${CSS.escape(`swap-${open.agent}`)}`)?.focus();
      return false;
    },
    sending: () => { const saved = flowOf(whose()); return saved ? { flow: saved.id, instead: saved.instead } : {}; },
  };
}
