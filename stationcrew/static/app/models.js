// Which provider, model and effort the master uses in a chat.
import { t, el, icon, api, setText, setAttr } from "./util.js";
import { openPanel } from "./menu.js";

export const NAMES = { claude: "Claude Code", codex: "Codex", cursor: "Cursor" };
const EFFORTS = { low: "agent.low", medium: "agent.medium", high: "agent.high", xhigh: "effort.xhigh", max: "effort.max" };
export const effortName = (level) => EFFORTS[level] ? t(EFFORTS[level]) : level[0].toUpperCase() + level.slice(1);
const offers = {};   // provider -> what the server says it offers
let agents = [], master = null;
export const presets = () => agents;
export const offerOf = (id) => offers[id];
export function setPresets(data) { agents = data.presets; master = agents.find((agent) => agent.master) || null; }

// null until every provider has answered. A provider that couldn't be checked may still work.
export const anyReady = () => Object.keys(NAMES).every((id) => offers[id]) ? Object.values(offers).some((offer) => offer.available) : null;
export async function loadModels(changed) {
  await Promise.all([
    api("presets").then(setPresets).catch(() => {}),
    ...Object.keys(NAMES).map((id) => api(`models/${id}`).then((offer) => { offers[id] = offer; changed(); }).catch(() => {})),
  ]);
  changed();
}

export const labelOf = (runtime, id) => offers[runtime]?.models.find((model) => model.id === id)?.label || id;
export const effortsOf = (runtime, model) => offers[runtime]?.models.find((item) => item.id === model)?.efforts || offers[runtime]?.efforts || [];
// choice: what this chat picked. own: the master's usual settings, which only fit its own provider.
function resolve(choice, own) {
  const runtime = choice?.runtime || own?.runtime || "claude", usual = own && runtime === own.runtime ? own : {};
  const standard = offers[runtime]?.default;
  const base = usual.model || (standard && standard !== "default" ? standard : "");
  return { runtime, model: choice?.model || "", effort: choice?.effort || "", baseModel: base ? labelOf(runtime, base) : "", baseEffort: usual.effort || "", active: choice?.model || usual.model || "" };
}

// get() returns {choice, own}; set(choice) saves it.
export function modelButton(get, set) {
  const name = el("span", { class: "el" }), effort = el("span"), gauge = icon("gauge");
  const button = el("button", { type: "button", class: "chip opt", "aria-haspopup": "dialog", "aria-expanded": "false", title: t("chat.model"), onclick: open }, icon("cpu"), name, gauge, effort, icon("chevron-down"));
  const now = () => { const { choice, own } = get(); return resolve(choice, own || master); };

  function draw() {
    const at = now(), model = at.model ? labelOf(at.runtime, at.model) : at.baseModel, level = at.effort || at.baseEffort;
    const text = `${NAMES[at.runtime] || at.runtime} ${model || t("chat.default")}`;
    setText(name, text);
    setText(effort, level ? effortName(level) : "");
    gauge.style.display = level ? "" : "none";
    setAttr(button, "aria-label", `${t("chat.model")}: ${text}${level ? ", " + effortName(level) : ""}`);
  }
  function open() {
    const panel = el("div", { class: "pop form", role: "dialog", "aria-label": t("chat.model") });
    const pick = async (next, field) => { await set(next); draw(); if (panel.isConnected) { fill(); panel.querySelector(`#model-${field}`)?.focus(); } };
    const select = (id, label, value, options, onpick) => {
      const box = el("select", { class: "in", id: `model-${id}`, onchange: () => onpick(box.value) }, ...options.map(([key, text]) => el("option", { value: key, selected: key === value }, text)));
      return el("div", { class: "f" }, el("label", { for: `model-${id}` }, label), box);
    };
    const standard = (value) => value ? t("chat.defaultIs", { value }) : t("chat.default");
    function fill() {
      const at = now(), models = offers[at.runtime]?.models || [];
      const providers = Object.keys(NAMES).filter((id) => id === at.runtime || offers[id]?.available);
      const known = at.model && !models.some((model) => model.id === at.model) ? [...models, { id: at.model, label: at.model }] : models;
      const levels = effortsOf(at.runtime, at.active);
      const setModel = (model) => pick({ runtime: at.runtime, model, effort: effortsOf(at.runtime, model).includes(at.effort) ? at.effort : "" }, "model");
      panel.replaceChildren(
        select("provider", t("agent.provider"), at.runtime, providers.map((id) => [id, NAMES[id]]), (runtime) => pick({ runtime, model: "", effort: "" }, "provider")),
        select("model", t("agent.modelLabel"), at.model, [["", standard(at.baseModel)], ...known.map((model) => [model.id, model.label])], setModel),
        ...(levels.length ? [select("effort", t("agent.effort"), at.effort, [["", standard(at.baseEffort && effortName(at.baseEffort))], ...levels.map((level) => [level, effortName(level)])], (level) => pick({ runtime: at.runtime, model: at.model, effort: level }, "effort"))] : []),
        el("p", { class: "mute row" }, icon("message-square"), t("chat.modelNote")),
      );
    }
    fill();
    if (openPanel(button, panel)) panel.querySelector("select").focus();
  }
  return { button, draw, runtime: () => now().runtime };
}
