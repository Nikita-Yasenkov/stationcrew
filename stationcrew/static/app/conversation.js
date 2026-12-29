// The messages of one chat. Every message and agent run keeps its element; only what changed is touched.
import { t, el, icon, setText, setAttr, arrange, clock, agentName, plain } from "./util.js";
import { markdown } from "./markdown.js";
import { questionCard, failureCard } from "./cards.js";
import { showStatus, endOf, asking } from "./status.js";

// Turns the saved events into what is shown: messages, and one group of runs for agents that worked together.
export function itemsOf(events, chat) {
  const items = [];
  let group = null, open = [], request = null, begun = false, before = null;
  const endAll = (end, at) => { for (const run of open) Object.assign(run, { end, until: at }); open = []; };
  for (const e of events) {
    if (e.kind === "user") { request = e.text; begun = false; } else if (e.kind === "handoff" || e.kind === "result") begun = true;
    if (e.kind === "handoff") {
      if (!group) items.push(group = { key: `runs-${e.n}`, type: "runs", runs: [] });
      const run = { key: `run-${e.n}`, who: e.who, task: e.text, at: e.at, end: "run" };
      group.runs.push(run);
      open.push(run);
      continue;
    }
    if (e.kind === "result") {
      const run = open.find((item) => item.who === e.who);
      if (run) {
        Object.assign(run, { end: endOf("result", e.outcome, e.text), until: e.at, report: e.text });
        open.splice(open.indexOf(run), 1);
        continue;
      }
    }
    group = null;
    const item = { key: `event-${e.n}`, type: e.kind, who: e.who, text: e.text };
    if (e.kind === "ask") Object.assign(item, { question: e.question, options: e.options });
    if (e.kind === "user" && before?.kind === "ask") item.told = before.who;
    if (e.kind !== "note") before = e;
    if (e.kind === "stopped") endAll(item.end = endOf("stopped", e.outcome, e.text), e.at);
    if (e.kind === "reply" || e.kind === "ask") endAll("ok", e.at);
    items.push(item);
  }
  if (!chat.working) endAll("stop", null);
  const last = items.findLast((item) => item.type !== "note");
  if (last?.type === "ask" && asking(chat)) last.waiting = true;
  // Work that had begun goes on from where it was. Otherwise the request itself is sent again.
  if (last?.end === "fail" && !chat.working && request) last.retry = begun ? t("fail.retry") : request;
  // The master works between runs, and has no saved event until it answers.
  if (chat.working && !open.length) items.push({ key: "live", type: "runs", runs: [{ key: "live-run", who: "master", task: "", at: chat.working.since, end: "run" }] });
  if (chat.working?.queued) items.push({ key: "queued", type: "note", text: t("chat.queued") });
  return items;
}

function makeRun(key) {
  const status = el("span", { class: "st", role: "img" }), name = el("b"), task = el("span", { class: "mute grow el" }), time = el("span", { class: "num" });
  const more = el("div", { class: "report", id: `${key}-more`, hidden: true });
  let run = null, drawn = "";
  const button = el("button", { type: "button", class: "job", "aria-expanded": "false", "aria-controls": more.id, onclick: () => { more.hidden = !more.hidden; setAttr(button, "aria-expanded", !more.hidden); fill(); } }, status, name, task, time);
  const row = el("li", {}, button, more);
  function fill() {
    if (more.hidden || drawn === (run.report ?? "")+run.task) return;
    drawn = (run.report ?? "") + run.task;
    more.replaceChildren(
      ...(run.task ? [el("h3", {}, t("chat.task")), markdown(run.task)] : []),
      ...(run.report ? [el("h3", {}, t("chat.report", { agent: agentName(run.who) })), markdown(run.report)] : []));
  }
  return Object.assign(row, { draw(next) {
    run = next;
    showStatus(status, run.end);
    setText(name, agentName(run.who));
    setText(task, plain((run.task || "").split("\n")[0]) || t("st." + run.end));
    if (run.end === "run" && run.at) time.dataset.since = run.at; else delete time.dataset.since;
    setText(time, run.at && (run.until || run.end === "run") ? clock(run.at, run.until) : "");
    button.disabled = !run.task && !run.report;
    fill();
  } });
}
function makeRuns() {
  const rows = new Map(), list = el("ul", { class: "runs" });
  return Object.assign(list, { draw(item) {
    arrange(list, item.runs.map((run) => {
      if (!rows.has(run.key)) rows.set(run.key, makeRun(run.key));
      rows.get(run.key).draw(run);
      return rows.get(run.key);
    }));
  } });
}
function makeMessage(item, { onAnswer }) {
  const who = (name) => el("span", { class: "sr" }, name + ": ");
  if (item.type === "user" && item.told) return el("p", { class: "said" }, icon("corner-down-right"), el("span", {}, t("ask.done", { agent: agentName(item.told), answer: item.text })));
  if (item.type === "user") return el("div", { class: "me" }, who(t("chat.you")), item.text);
  if (item.type === "note") return el("p", { class: "mute" }, item.text);
  if (item.type === "stopped") {
    if (item.end !== "fail") return el("p", { class: "said" }, icon("circle-stop"), el("span", {}, item.text));
    return failureCard({ text: item.text, onRetry: item.retry && (() => onAnswer(item.retry)) });
  }
  if (item.waiting) return questionCard({ who: item.who, text: item.question || item.text, options: item.options, onAnswer });
  return el("div", { class: "ai" }, item.who === "master" ? who(agentName(item.who)) : el("b", {}, agentName(item.who)), markdown(item.text));
}

export function conversation(actions) {
  const node = el("div", { class: "log", tabindex: 0, role: "log", "aria-live": "off", "aria-label": t("chat.messages") });
  let nodes = new Map(), shown = "", atEnd = true;
  const nearEnd = () => node.scrollHeight - node.scrollTop - node.clientHeight < 60;
  const toEnd = () => { node.scrollTop = node.scrollHeight; atEnd = true; };
  node.addEventListener("scroll", () => { atEnd = nearEnd(); });
  // A growing message box or a resized window makes this smaller; stay at the newest message.
  new ResizeObserver(() => { if (atEnd) toEnd(); }).observe(node);
  return {
    node,
    toEnd,
    // The card that waits for the user, if there is one.
    focusCard() { const button = [...node.querySelectorAll(".card button")].at(0); button?.focus(); return !!button; },
    draw(chat, events) {
      if (shown !== chat.id) { nodes = new Map(); node.replaceChildren(); shown = chat.id; atEnd = true; }
      const stay = atEnd, next = new Map();
      for (const item of events ? itemsOf(events, chat) : []) {
        const same = item.type === "runs" ? "runs" : JSON.stringify(item);
        let part = nodes.get(item.key);
        if (!part || part.same !== same) { part = item.type === "runs" ? makeRuns() : makeMessage(item, actions); part.same = same; }
        if (item.type === "runs") part.draw(item);
        next.set(item.key, part);
      }
      nodes = next;
      arrange(node, [...nodes.values()]);
      if (stay) toEnd();
    },
  };
}
