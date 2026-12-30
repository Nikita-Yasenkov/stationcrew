// Puts what happened in a request to the steps of its flow, so that the whole way can be drawn from the start.
// A flow has steps, and parts whose steps are repeated for each thing of a list. This draws nothing itself.
import { t, plain, agentName } from "./util.js";

export const partAt = (plan) => plan.steps.find((step) => step.each && step.items?.length && step.steps.some((inner) => inner.id === plan.at)) || null;
const howMany = (n, step) => t("flow.many", { n, things: n === 1 ? step.list : step.many });

// Returns the step it is at, and rows(chosen) for the picture: "step", "part" with the steps of one thing, or what the user or stationcrew said.
// chosen: which thing of a part to show, by the part's id. Without one, it is the current one.
export function planned(request, plan) {
  const parts = plan.steps.filter((step) => step.each), partOf = new Map(parts.flatMap((part) => part.steps.map((step) => [step.id, part])));
  const order = plan.steps.flatMap((step) => step.each ? step.steps : [step]), last = order.at(-1);
  const slots = new Map(), more = [], placed = new Map();
  const keyOf = (id, item) => item ? `${id}:${item}` : id;
  const slot = (id, item) => { const key = keyOf(id, item); if (!slots.has(key)) slots.set(key, { runs: [], said: [] }); return slots.get(key); };
  let now = slot(order[0].id), free = false;
  request.rows.forEach((row, i) => {
    placed.set(row, i);
    if (row.step) {
      // A step before a list is done again: then the list is another one.
      if (row.type === "step" && !partOf.has(row.step)) {
        const after = parts.filter((part) => plan.steps.indexOf(part) > plan.steps.findIndex((step) => step.id === row.step));
        for (const key of [...slots.keys()]) if (after.some((part) => part.steps.some((step) => key.startsWith(`${step.id}:`)))) slots.delete(key);
      }
      now = slot(row.step, row.item);
      now[row.type === "step" ? "runs" : "said"].push(row);
    } else if (row.type === "step" && ((plan.done && row === request.rows.at(-1)) || (row.key === "live-run" && plan.at === last.id && !free))) slot(last.id).runs.push(row);
    else {
      // At its end the master can still hand something on, as in any request.
      if (row.type === "side" || (row.type === "step" && row.who && row.who !== "master")) free = true;
      (free ? more : now.said).push(row);
    }
  });
  const inside = partAt(plan), at = plan.active ? keyOf(plan.at, inside ? plan.item + 1 : 0) : "";
  const latest = (id, item) => placed.get(slots.get(keyOf(id, item))?.runs.at(-1)) ?? -1;

  function step(one, item) {
    const part = partOf.get(one.id), beside = part ? part.steps : plan.steps.filter((other) => !other.each), kept = (item ? part.items[item - 1] : plan) || {};
    const { runs, said } = slot(one.id, item), run = runs.at(-1), left = kept.left?.includes(one.name), off = kept.off?.includes(one.id) || (part && plan.off?.includes(part.id));
    // Something before it was done again, so it comes again too.
    const redo = run && order.slice(0, order.indexOf(one)).some((other) => latest(other.id, partOf.get(other.id) === part ? item : 0) > placed.get(run));
    // Going on after a stop or a question is the same round.
    const rounds = [];
    for (const one of runs) if (one.again && rounds.length && (rounds.at(-1).end !== "ok" || rounds.at(-1).asked)) rounds[rounds.length - 1] = one; else rounds.push(one);
    const list = one.list && parts.find((other) => other.each === one.list && plan.steps.indexOf(other) > plan.steps.indexOf(one))?.items, chose = kept.choices?.[one.id];
    const ahead = [one.when && t("flow.if", { choices: one.when.join(", ") }), one.choices && t("flow.chooses", { choices: one.choices.join(", ") }), one.list && t("flow.lists", { things: one.many }), one.wait && t("flow.waits")];
    return [{
      ...(run || { who: one.agent }), type: "step", key: `plan-${one.id}-${item || 0}`, title: one.name, does: one.does, browser: one.browser !== false && one.agent !== "master",
      end: run ? redo ? "redo" : run.end : "todo", off: !!off && !run, rounds, here: at === keyOf(one.id, item),
      hint: left ? t("flow.left") : kept.accepted?.includes(one.name) ? t("flow.accepted") : run ? "" : off ? t("flow.off") : ahead.filter(Boolean).join(" · "),
      line: run?.end !== "ok" ? "" : list ? howMany(list.length, one) : chose ? t("flow.chose", { choice: chose }) : "",
      sendsTo: beside.find((other) => other.id === one.back)?.name,
      sends: one.back ? { to: `plan-${one.back}-${item || 0}`, n: beside.flatMap((other) => slots.get(keyOf(other.id, item))?.runs || []).filter((other) => other.returned && other.by === one.name).length } : null,
    }, ...said];
  }
  return { at, rows: (chosen = {}) => {
    const out = [];
    for (const one of plan.steps) {
      if (one === last) out.push(...more);
      if (!one.each) { out.push(...step(one, 0)); continue; }
      const items = one.items || [], open = items.findIndex((item) => item.state === "open"), current = one === inside ? plan.item + 1 : open < 0 ? items.length : open + 1;
      const item = Math.min(chosen[one.id] || current, items.length);
      out.push({
        type: "part", key: `part-${one.id}`, id: one.id, thing: one.each, items, item, current: one === inside && plan.active ? current : 0,
        hint: plan.off?.includes(one.id) ? t("flow.off") : one.when && !items.length ? t("flow.if", { choices: one.when.join(", ") }) : "",
        rows: one.steps.flatMap((inner) => step(inner, item)),
      });
    }
    return out;
  } };
}

export const headText = (plan) => {
  const part = partAt(plan);
  return [plan.name, part && t("flow.nth", { thing: part.each, n: plan.item + 1, of: part.items.length })].filter(Boolean).map(plain).join(" · ");
};
export const sentence = (text) => text && !/[.!?…]$/.test(text) ? `${text}.` : text || "";
// What a flow needs, at least: some steps are only done if they are needed.
export const needsText = (flow) => t("flow.needs", { n: flow.runs }) + flow.parts.map((part) => t("flow.needsMore", { n: part.n, thing: part.each })).join("") + ".";
export const joinsText = (flow) => flow.new.length ? t("flow.joins", { agents: flow.new.map(agentName).join(", ") }) : "";
