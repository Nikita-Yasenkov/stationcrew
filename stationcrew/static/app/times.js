// The bar below a reply: which agents worked on it, one after another or side by side, and for how long.
import { t, el, clock, agentName } from "./util.js";

const seconds = (from, to) => Math.max(0, (new Date(to) - new Date(from)) / 1000);

// Splits a chat into turns, from the user's message to the reply. Map: the number of the event that ended the turn
// (or "live") -> its parts, each {who, from, to} or {lanes, from, to} for agents that worked at the same time.
export function turnsOf(events, working) {
  const turns = new Map();
  let parts = null, who = "", at = "", group = null;
  // While an agent waits for the user, the time is nobody's.
  const held = new Set(), after = () => held.size ? "" : "master";
  const go = (e) => { if (!held.size && !group && !who) { who = "master"; at = e.at; } };
  const close = (to) => { if (who && !group && seconds(at, to) >= 1) parts.push({ who, from: at, to }); at = to; };
  const endGroup = (to, lost) => { for (const lane of group.lanes) if (!lane.to) Object.assign(lane, { to, lost }); group.to = to; group = null; };
  for (const event of events) {
    const asks = event.kind === "ask" && event.who !== "master", e = asks ? { ...event, kind: "result" } : event;
    if (asks || ["stopped", "interrupted", "paused"].includes(e.outcome) && e.kind === "result") held.add(e.who);
    if (e.kind === "handoff") held.delete(e.who);
    if (e.kind === "user") held.clear();
    if (e.left) held.delete(e.left);
    // A message sent while agents work doesn't start a new turn.
    if (e.kind === "user") { if (!parts) { parts = []; who = "master"; at = e.at; group = null; } else go(e); }
    else if (!parts || e.kind === "answer") continue;
    else if (e.kind === "note") { if (e.left) go(e); }
    else if (e.going) continue;   // the master answered in between, and the flow goes on
    else if (e.kind === "handoff" && e.again && group) { group.size++; group.lanes.push({ who: e.who, from: e.at, to: null }); }
    else if (e.kind === "handoff" && e.batch) {
      if (!group) { close(e.at); parts.push(group = { lanes: [], size: e.batch, from: e.at, to: null }); }
      group.lanes.push({ who: e.who, from: e.at, to: null });
    } else if (e.kind === "handoff" && e.again && who && who !== "master") {
      // A second agent goes on while the first one still works.
      parts.push(group = { lanes: [{ who, from: at, to: null }, { who: e.who, from: e.at, to: null }], size: 2, from: at, to: null });
    } else if (e.kind === "result" && group) {
      const lane = group.lanes.find((item) => item.who === e.who && !item.to);
      if (lane) Object.assign(lane, { to: e.at, lost: e.outcome === "interrupted" });
      if (group.lanes.length === group.size && group.lanes.every((item) => item.to)) { endGroup(e.at, false); who = after(); at = e.at; }
    } else if (e.kind === "handoff") { close(e.at); who = e.who; }
    else if (e.kind === "result") { close(e.at); if (e.outcome === "interrupted" && parts.length) parts.at(-1).lost = true; who = after(); }
    else {
      // When stationcrew was closed in the middle of a turn, nobody knows when the work really ended.
      const lost = e.kind === "stopped" && /controller restarted/i.test(e.text);
      if (group) endGroup(e.at, lost); else { close(e.at); if (lost && parts.length) parts.at(-1).lost = true; }
      turns.set(e.n, parts);
      parts = group = null;
    }
  }
  if (parts && working) turns.set("live", group ? parts : [...parts, { who: working.who, from: working.since || at, to: null }]);
  return turns;
}
// One agent alone needs no bar: its time is in the line above.
export const worthShowing = (parts) => parts.length > 1 || !!parts[0]?.lanes;

export function timeBar(parts) {
  const growing = [];
  const grow = (node, item) => { const set = () => { node.style.flexGrow = item.lost ? 1 : Math.max(1, seconds(item.from, item.to || Date.now())); }; set(); if (!item.to) growing.push(set); return node; };
  const time = (item) => item.lost ? t("time.lost") : clock(item.from, item.to);
  function part(item) {
    const text = el("span", { class: "num", "data-since": item.to ? null : item.from }, time(item));
    return grow(el("div", { class: `tp ${item.to ? "" : "now"}` }, el("b", { class: "el" }, agentName(item.who)), text), item);
  }
  // After an agent that finished early comes the time it waited for the others.
  function lane(item, group) {
    const rest = item.to && !item.lost && (!group.to || seconds(item.to, group.to) >= 1) ? grow(el("i"), { from: item.to, to: group.to }) : null;
    // An agent that went on after a stop, or took over a task, began later than the others.
    const before = seconds(group.from, item.from) >= 1 ? grow(el("i"), { from: group.from, to: item.from }) : null;
    return el("div", { class: "tl" }, before, part(item), rest);
  }
  const all = parts.flatMap((item) => item.lanes || [item]);
  const node = el("div", { class: "times", role: "img", "aria-label": `${t("time.bar")}: ${all.map((item) => `${agentName(item.who)} ${item.to ? time(item) : t("st.run")}`).join(", ")}` },
    ...parts.map((item) => item.lanes ? grow(el("div", { class: "tg" }, ...item.lanes.map((one) => lane(one, item))), item) : part(item)));
  return Object.assign(node, { draw() { for (const set of growing) set(); } });
}
