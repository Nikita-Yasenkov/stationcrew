// How the steps of a request or of a flow look: one below the other, with arrows for work that goes back, and a part for each list.
import { t, el, icon, setText, setAttr, arrange, clock, agentName, plain } from "./util.js";
import { markdown } from "./markdown.js";
import { showStatus } from "./status.js";
import { NAMES } from "./models.js";
import { planned } from "./flow-plan.js";

// The last line for stationcrew, such as STATUS: passed, says nothing new to the user. The lines of a list read better without their marks.
const reportOf = (text) => (text || "").replace(/^[\s*_`]*(STATUS|CHOICE)[*_`]*:.*$/gim, "").replace(/^[\s*_`>-]*ITEM[*_`]*:[*_`]*\s*(.+)$/gm, (all, line) => `- ${line.replace(" | ", ": ")}`).trim() || text || "";
// Its first line. After a heading, also the line below it.
function lineOf(text) {
  const [first = "", next = ""] = (text || "").split("\n").filter((line) => plain(line));
  return /^\s*(#|\*\*[^*]+\*\*\s*$)/.test(first) && next ? `${plain(first)}: ${plain(next)}` : plain(first);
}

// What a screen reader gets instead of the arrows.
const backText = ({ sends }, titleOf) => !sends ? "" : sends.n ? t(sends.n === 1 ? "flow.sent.one" : "flow.sent.many", { n: sends.n, step: titleOf }) : t("flow.canSend", { step: titleOf });
const whoText = (step, provider) => [agentName(step.who), provider].filter(Boolean).join(" · ");

function makeStep({ onOpen }) {
  let step = null, open = false, drawn = "";
  const status = el("span", { class: "st", role: "img" }), name = el("b"), by = el("span", { class: "mute by" }), where = el("span", { class: "where" }), round = el("span", { class: "where" }), time = el("span", { class: "num" });
  const web = Object.assign(icon("globe"), { hidden: true }), hears = el("span", { class: "sr" });
  const task = el("span", { class: "el mute" }), result = el("span", { class: "el" }), more = el("div", { class: "in-out" });
  const button = el("button", { type: "button", class: "did-head", "aria-expanded": "false", onclick: () => { open = !open; show(); } },
    el("span", { class: "row" }, name, by, where, round, web, hears, el("span", { class: "grow" }), time, icon("chevron-down")), task, result);
  const part = (label, text) => text ? el("section", {}, el("h3", {}, label), markdown(text)) : null;
  function show() {
    setAttr(button, "aria-expanded", String(open));
    more.hidden = !open;
    if (!open) return;
    const now = JSON.stringify([step.task, step.report, step.end, step.files, step.rounds?.length]);
    if (now === drawn) return;
    drawn = now;
    more.replaceChildren(...[
      part(t("chat.task"), step.does || step.task),
      part(t(step.asked ? "flow.question" : "flow.result"), reportOf(step.report)),
      ...(step.rounds || []).slice(0, -1).map((one, i) => el("details", {}, el("summary", {}, t("flow.round", { n: i + 1 })), markdown(reportOf(one.report)))).reverse(),
      step.files?.length ? el("section", {}, el("h3", {}, t("flow.files")), el("ul", { class: "files" }, ...step.files.map((path) => el("li", {}, path)))) : null,
      step.who && step.at ? el("button", { type: "button", class: "tb small", onclick: () => onOpen(step.who, step.back) }, icon("scroll-text"), t("fail.open")) : null,
    ].filter(Boolean));
  }
  return Object.assign(el("div", { class: "step" }, status, el("div", { class: "did-box" }, button, more)), { draw(next) {
    step = next;
    const live = step.end === "run", did = step.title ? step.hint : lineOf(step.task), got = step.line || lineOf(reportOf(step.report));
    setAttr(this, "class", `step ${step.end}${step.title ? " named" : ""}${step.off ? " off" : ""}`);
    if (step.here) this.dataset.here = ""; else delete this.dataset.here;
    showStatus(status, step.end);
    setText(name, step.title || (step.who ? agentName(step.who) : "stationcrew"));
    setText(by, step.title ? whoText(step, NAMES[step.runtime]) : NAMES[step.runtime] || "");
    round.hidden = !(step.rounds?.length > 1);
    setText(round, round.hidden ? "" : t("flow.round", { n: step.rounds.length }));
    web.toggleAttribute("hidden", !step.browser);
    setText(hears, [step.browser && t("flow.browser"), step.title && backText(step, step.sendsTo)].filter(Boolean).map((text) => `, ${text}`).join(""));
    where.hidden = !step.folder;
    setText(where, step.folder || "");
    if (live && step.at) time.dataset.since = step.at; else delete time.dataset.since;
    setText(time, step.at && (step.until || live) ? clock(step.at, step.until) : "");
    setText(task, did || (live && step.who === "master" ? t("flow.master") : ""));
    task.hidden = !task.textContent;
    setText(result, live ? "" : got);
    result.hidden = !result.textContent;
    show();
  } });
}

function makeRow(row, actions) {
  if (row.type === "step") {
    const link = el("p", { class: "passed sent" }, icon("reply"), el("span")), step = makeStep(actions);
    return Object.assign(el("li", {}, link, step), { draw(next) {
      const back = next.returned && !next.title;   // a saved flow has arrows for that
      link.hidden = !back;
      setText(link.lastChild, back ? t("flow.returned", { agent: agentName(next.by) }) : "");
      step.draw(next);
    } });
  }
  if (row.type === "side") {
    const steps = new Map(), list = el("ul", {});
    return Object.assign(el("li", { class: "atonce" }, el("p", { class: "mute" }, icon("rows-2"), t("flow.side")), list), { draw(next) {
      arrange(list, next.runs.map((run) => {
        if (!steps.has(run.key)) steps.set(run.key, Object.assign(el("li"), { step: makeStep(actions) }));
        const item = steps.get(run.key);
        if (!item.firstChild) item.append(item.step);
        item.step.draw(run);
        return item;
      }));
    } });
  }
  if (row.type === "part") return makePart(actions);
  const text = el("span");
  return Object.assign(el("li", {}, el("p", { class: "passed" }, icon(row.who === "master" ? "crown" : row.who ? "user" : "corner-down-right"), text)), { draw(next) {
    const words = plain(next.text);
    setText(text, next.ok ? t("flow.ok") : next.who === "master" ? `${agentName("master")}: ${words}` : next.who ? t(next.answer ? "flow.answered" : "flow.said", { text: words }) : words);
  } });
}

// The arrows back, beside the steps. Each is as tall as the steps it spans, whatever is opened there.
function arrows(rows) {
  const back = rows.filter((row) => row.type === "step" && row.sends);
  return back.map((row, i) => {
    const from = rows.findIndex((other) => other.key === row.sends.to) + 1, to = rows.indexOf(row) + 1;
    return el("i", { class: `goback ${row.sends.n ? "went" : ""}`, "aria-hidden": "true", style: `grid-row: ${from} / ${to}; grid-column: 2 / ${i + 3}; margin-top: ${14 + (back.length - 1 - i) * 13}px` }, row.sends.n ? el("b", {}, `${row.sends.n}×`) : null);
  });
}

function makePart(actions) {
  const title = el("b"), count = el("span"), chips = el("div", { class: "things", role: "group" }), hint = el("p", { class: "mute" });
  let steps = makeLanes(actions), shown = null, id = "";
  const buttons = [];
  return Object.assign(el("li", { class: "atonce each" }, el("p", {}, icon("refresh-cw"), title, count), hint, chips, steps.node), { draw({ id: part, thing, items, item, current, hint: says, rows: next }) {
    id = part;
    setText(hint, says);
    hint.hidden = !says;
    const done = items.filter((one) => one.state !== "open").length;
    setText(title, t("flow.each", { thing }));
    setText(count, items.length ? t("flow.doneOf", { n: done, of: items.length }) : "");
    setAttr(chips, "aria-label", t("flow.each", { thing }));
    chips.hidden = !items.length;
    while (buttons.length > items.length) buttons.pop().remove();
    items.forEach((one, i) => {
      if (!buttons[i]) chips.append(buttons[i] = el("button", { type: "button", class: "thing", onclick: () => actions.choose?.(id, i + 1) }, el("span", { class: "did-tick" }), el("span", { class: "el" }), el("span", { class: "sr" })));
      const button = buttons[i], state = i + 1 === current ? "run" : one.state, [sign, name, words] = button.children;
      setAttr(button, "class", `thing ${state} ${one.accepted.length || one.left.length ? "less" : ""}`);
      setAttr(button, "aria-pressed", i + 1 === item);
      setText(name, `${i + 1} ${one.title}`);
      setAttr(button, "title", [one.title, one.accepted.length && t("flow.accepted"), one.left.length && t("flow.without", { steps: one.left.join(", ") })].filter(Boolean).join("\n"));
      setText(words, `, ${t({ run: "st.run", done: "st.ok", skipped: "flow.left", open: "st.todo" }[state])}`);
      const wanted = { run: "loader-circle", done: "check", skipped: "x" }[state] || "";
      if (sign.told !== wanted) { sign.told = wanted; sign.replaceChildren(...(wanted ? [icon(wanted)] : [])); }
    });
    if (shown !== item) {
      const fresh = makeLanes(actions);
      steps.node.replaceWith(fresh.node);
      steps = fresh;
      shown = item;
      const button = buttons[item - 1], top = button?.offsetTop - chips.offsetTop;
      if (button && (top < chips.scrollTop || top + button.offsetHeight > chips.scrollTop + chips.clientHeight)) chips.scrollTop = top - 4;   // a long list
    }
    steps.draw(next);
  } });
}

// Steps one below the other. Rows keep their element, so what the user opened stays open.
export function makeLanes(actions, props = {}) {
  const list = el("ol", { class: "flow", ...props }), node = el("div", { class: "lanes" }, list);
  let rows = new Map(), drawn = "";
  return { node, clear() { rows = new Map(); }, draw(next) {
    arrange(list, next.map((row, i) => {
      if (!rows.has(row.key)) rows.set(row.key, makeRow(row, actions));
      const item = rows.get(row.key);
      item.draw(row);
      item.style.gridRow = i + 1;
      return item;
    }));
    const now = JSON.stringify(next.map((row) => [row.key, row.sends]));
    if (now === drawn) return;
    drawn = now;
    for (const old of node.querySelectorAll(":scope > .goback")) old.remove();
    node.append(...arrows(next));
  } };
}

// A flow that nobody works on: every step, and what it does when it is opened.
export function flowPicture(flow) {
  const lanes = makeLanes({}, { "aria-label": flow.name });
  lanes.draw(planned({ rows: [] }, { ...flow, active: false, at: "", item: 0 }).rows());
  return el("div", { class: "pictured" }, lanes.node);
}
