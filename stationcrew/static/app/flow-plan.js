// A saved flow as a picture: every step from the start, how far it is, and for a list such as tickets, the steps of the chosen one.
import { t, el, icon, setText, setAttr, arrange, plain, agentName } from "./util.js";

const many = (n, thing) => t(n === 1 ? "flow.one" : "flow.many", { n, thing });
const flat = (plan) => plan.steps.flatMap((step) => step.each ? step.steps : [step]);

// Puts what happened in a request to the steps of its flow. Returns the step it is at, and rows(item) for the picture:
// "step", "part" with the steps of one item, or what the user or stationcrew said.
export function planned(request, plan) {
  const steps = flat(plan), last = steps.at(-1), slots = new Map(), more = [], order = new Map();
  const slot = (id, item) => { const key = item ? `${id}:${item}` : id; if (!slots.has(key)) slots.set(key, { runs: [], said: [] }); return slots.get(key); };
  const part = plan.steps.find((step) => step.each), inner = new Set(part?.steps.map((step) => step.id));
  let now = slot(steps[0].id), free = false;
  request.rows.forEach((row, i) => {
    order.set(row, i);
    if (row.step) {
      now = slot(row.step, row.item);
      now[row.type === "step" ? "runs" : "said"].push(row);
    } else if (row.type === "step" && ((plan.done && row === request.rows.at(-1)) || (row.key === "live-run" && plan.at === last.id && !free))) slot(last.id).runs.push(row);
    else {
      // At its end the master can still hand something on, as in any request.
      if (row.type === "side" || (row.type === "step" && row.who && row.who !== "master")) free = true;
      (free ? more : now.said).push(row);
    }
  });
  const at = plan.active ? inner.has(plan.at) && plan.items.length ? `${plan.at}:${plan.item + 1}` : plan.at : "";

  function step(one, item) {
    const { runs, said } = slot(one.id, item), run = runs.at(-1), left = (item ? plan.items[item - 1]?.left : plan.left)?.includes(one.name);
    const place = part?.steps.indexOf(one) ?? -1, when = run ? order.get(run) : -1;
    // Something before it was done again, so it comes again too.
    const redo = run && place > 0 && part.steps.slice(0, place).some((other) => order.get(slot(other.id, item).runs.at(-1)) > when);
    // Going on after a stop or a question is the same round.
    const rounds = [];
    for (const one of runs) if (one.again && rounds.length && (rounds.at(-1).end !== "ok" || rounds.at(-1).asked)) rounds[rounds.length - 1] = one; else rounds.push(one);
    return [{
      ...(run || { who: one.agent }), type: "step", key: `plan-${one.id}-${item || 0}`, title: one.name, does: one.does, browser: one.browser !== false && one.agent !== "master",
      end: run ? redo ? "redo" : run.end : "todo", rounds, here: at === (item ? `${one.id}:${item}` : one.id),
      hint: left ? t("flow.left") : run ? "" : one.wait ? t("flow.waits") : "",
      line: run?.end === "ok" && one.list && plan.items.length ? many(plan.items.length, one.list) : "",
      sendsTo: part?.steps.find((other) => other.id === one.back)?.name,
      sends: one.back ? { to: part.steps.findIndex((other) => other.id === one.back), n: slot(one.back, item).runs.filter((other) => other.returned && other.by === one.name).length } : null,
    }, ...said];
  }
  return { at, rows: (chosen) => {
    const out = [];
    for (const one of plan.steps) {
      if (one === last) out.push(...more);
      if (!one.each) { out.push(...step(one)); continue; }
      const current = inner.has(plan.at) ? plan.item + 1 : plan.items.length, item = Math.min(chosen || current, plan.items.length);
      out.push({ type: "part", key: `part-${one.id}`, thing: one.each, items: plan.items, item, current: inner.has(plan.at) && plan.active ? current : 0, rows: one.steps.flatMap((inner) => step(inner, item)) });
    }
    return out;
  } };
}

// The arrows back, beside the steps. Each is as tall as the steps it spans, whatever is opened there.
function arrows(rows) {
  const steps = rows.filter((row) => row.type === "step"), back = steps.filter((row) => row.sends && row.sends.to >= 0);
  return back.map((row, i) => {
    const from = rows.indexOf(steps[row.sends.to]) + 1, to = rows.indexOf(row) + 1;
    return el("i", { class: `goback ${row.sends.n ? "went" : ""}`, "aria-hidden": "true", style: `grid-row: ${from} / ${to}; grid-column: 2 / ${i + 3}; margin-top: ${14 + (back.length - 1 - i) * 13}px` }, row.sends.n ? el("b", {}, `${row.sends.n}×`) : null);
  });
}

export function makePart({ makeRow, choose }) {
  const title = el("b"), count = el("span"), chips = el("div", { class: "things", role: "group" }), list = el("ol", { class: "flow" }), lanes = el("div", { class: "lanes" }, list);
  let rows = new Map(), shown = null, drawn = "";
  const buttons = [];
  return Object.assign(el("li", { class: "atonce each" }, el("p", {}, icon("refresh-cw"), title, count), chips, lanes), { draw({ thing, items, item, current, rows: next }) {
    const done = items.filter((one) => one.state !== "open").length;
    setText(title, t("flow.each", { thing }));
    setText(count, items.length ? t("flow.doneOf", { n: done, of: items.length }) : "");
    setAttr(chips, "aria-label", t("flow.each", { thing }));
    chips.hidden = !items.length;
    while (buttons.length > items.length) buttons.pop().remove();
    items.forEach((one, i) => {
      if (!buttons[i]) chips.append(buttons[i] = el("button", { type: "button", class: "thing", onclick: () => choose(i + 1) }, el("span", { class: "did-tick" }), el("span", { class: "el" }), el("span", { class: "sr" })));
      const button = buttons[i], state = i + 1 === current ? "run" : one.state, [sign, name, words] = button.children;
      setAttr(button, "class", `thing ${state} ${one.accepted || one.left.length ? "less" : ""}`);
      setAttr(button, "aria-pressed", i + 1 === item);
      setText(name, `${i + 1} ${one.title}`);
      setAttr(button, "title", [one.title, one.accepted && t("flow.accepted"), one.left.length && t("flow.without", { steps: one.left.join(", ") })].filter(Boolean).join("\n"));
      setText(words, `, ${t({ run: "st.run", done: "st.ok", skipped: "flow.left", open: "st.todo" }[state])}`);
      const wanted = { run: "loader-circle", done: "check", skipped: "x" }[state] || "";
      if (sign.told !== wanted) { sign.told = wanted; sign.replaceChildren(...(wanted ? [icon(wanted)] : [])); }
    });
    if (shown !== item) {
      rows = new Map();
      shown = item;
      const button = buttons[item - 1], top = button?.offsetTop - chips.offsetTop;
      if (button && (top < chips.scrollTop || top + button.offsetHeight > chips.scrollTop + chips.clientHeight)) chips.scrollTop = top - 4;   // a long list
    }
    arrange(list, next.map((row, i) => {
      if (!rows.has(row.key)) rows.set(row.key, makeRow(row));
      const node = rows.get(row.key);
      node.draw(row);
      node.style.gridRow = i + 1;
      return node;
    }));
    const now = JSON.stringify(next.map((row) => [row.key, row.sends]));
    if (now === drawn) return;
    drawn = now;
    for (const old of lanes.querySelectorAll(".goback")) old.remove();
    lanes.append(...arrows(next));
  } });
}

// What a screen reader gets instead of the arrows.
export const backText = ({ sends }, titleOf) => !sends ? "" : sends.n ? t(sends.n === 1 ? "flow.sent.one" : "flow.sent.many", { n: sends.n, step: titleOf }) : t("flow.canSend", { step: titleOf });
export const whoText = (step, provider) => [agentName(step.who), provider].filter(Boolean).join(" · ");
export const headText = (plan) => {
  const part = plan.steps.find((step) => step.each), inside = part?.steps.some((step) => step.id === plan.at) && plan.items.length;
  return [plan.name, inside && t("flow.nth", { thing: part.each, n: plan.item + 1, of: plan.items.length })].filter(Boolean).map(plain).join(" · ");
};
