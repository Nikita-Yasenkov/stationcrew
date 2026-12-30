// The messages of one chat. Every message and agent run keeps its element; only what changed is touched.
import { t, el, icon, iconButton, setText, setAttr, arrange, clock, agentName, plain } from "./util.js";
import { markdown } from "./markdown.js";
import { questionCard, failureCard, jobCard, silentCard, signCard, pageCard } from "./cards.js";
import { showStatus, endOf, questions, silent, signs, pagesOf } from "./status.js";
import { sentTags } from "./tags.js";
import { turnsOf, worthShowing, timeBar } from "./times.js";
import { flowCard } from "./flow-card.js";
import { workerCard } from "./worker-card.js";

// Turns the saved events into what is shown: messages, and one group of runs for agents that worked together.
export function itemsOf(events, chat) {
  const items = [], cards = [], unanswered = new Map(questions(chat).filter((question) => question.asked).map((question) => [question.asked, question]));
  let group = null, open = [], request = null, begun = false, failed = "", before = null;
  const workers = new Map(events.filter((e) => e.worker).map((e) => [e.worker.id, e.n]));   // Only the last card of each worker can be used.
  const endAll = (end, at) => { for (const run of open) Object.assign(run, { end, until: at }); open = []; };
  for (const e of events) {
    if (e.kind === "user") { request = e.text; begun = false; failed = ""; } else if (e.kind === "handoff" || e.kind === "result") begun = true;
    if (e.kind === "handoff") {
      if (!group) items.push(group = { key: `runs-${e.n}`, type: "runs", runs: [] });
      const run = { key: `run-${e.n}`, who: e.who, task: e.text, folder: e.folder || "", runtime: e.runtime, by: e.by, returned: e.returned, batch: e.batch, step: e.step, item: e.item, again: e.again, at: e.at, end: "run" };
      group.runs.push(run);
      open.push(run);
      continue;
    }
    if (e.kind === "result") {
      const run = open.find((item) => item.who === e.who);
      if (run) {
        Object.assign(run, { end: endOf("result", e.outcome, e.text), until: e.at, report: e.text, files: e.files });
        open.splice(open.indexOf(run), 1);
        if (run.end === "fail") failed = run.who;
        continue;
      }
    }
    if (e.kind === "ask" && e.who !== "master") {
      const run = open.find((item) => item.who === e.who);
      if (run) { Object.assign(run, { end: "ask", asked: !e.decide, until: e.at, report: e.decide ? e.text.slice(e.text.indexOf("\n\n") + 2) : e.text }); open.splice(open.indexOf(run), 1); }
      // Open questions stay at the end, where they are seen, until they are answered.
      if (unanswered.has(e.n)) { cards.push({ key: `ask-${e.n}`, type: "ask", waiting: true, ...unanswered.get(e.n) }); continue; }
      group = null;
      items.push({ key: `event-${e.n}`, type: "ask", who: e.who, text: e.text });
      continue;
    }
    group = null;
    if (e.kind === "answer") {
      const run = items.flatMap((item) => item.runs || []).findLast((item) => item.who === e.to && item.end === "ask");
      if (run) run.end = "ok";
    }
    const item = { key: `event-${e.n}`, type: e.kind, who: e.who, text: e.text, at: e.at, again: e.again, step: e.step, item: e.item, going: e.going, ok: e.ok, flow: e.flow, goesOn: e.goes_on, task: e.task, plan: e.plan, makes: e.makes, left: e.left };
    if (e.worker && workers.get(e.worker.id) === e.n) item.worker = e.worker;
    if (e.kind === "user" || e.kind === "answer") item.tags = e.files;
    if (e.kind === "ask") Object.assign(item, { question: e.question, options: e.options });
    if (e.kind === "user" && before?.kind === "ask" && !e.flow) item.told = before.who;
    if (e.kind === "answer") item.told = e.to;
    if (e.kind !== "note") before = e;
    if (e.kind === "stopped") endAll(item.end = endOf("stopped", e.outcome, e.text), e.at);
    if (e.kind === "reply" || e.kind === "ask") endAll("ok", e.at);
    items.push(item);
  }
  if (!chat.working) endAll("stop", null);
  const last = items.findLast((item) => item.type !== "note");
  if (last?.type === "ask" && !cards.length && questions(chat).length) last.waiting = true;
  // Work that had begun goes on from where it was. Otherwise the request itself is sent again.
  if (last?.end === "stop" && last.type === "stopped" && !chat.working && request) last.resume = true;
  if (last?.end === "fail" && !chat.working && request) Object.assign(last, { retry: begun ? t("fail.retry") : request, failed });
  // Agents that stopped or failed, while the request still waits for them or for the others.
  const runs = items.flatMap((item) => item.runs || []);
  // Asked, but the request went on without an answer.
  for (const run of runs) if (run.end === "ask" && !cards.some((card) => card.who === run.who)) run.end = "stop";
  for (const job of (chat.jobs || []).filter((item) => !["asking", "sign"].includes(item.state))) {
    const run = runs.findLast((item) => item.who === job.who);
    if (run && run.end !== "run") items.push({ key: `job-${run.key}`, type: "job", ...job, text: run.report, files: run.files, task: plain(run.task.split("\n")[0]) });
  }
  // The master works between runs, and has no saved event until it answers.
  if (chat.working && !open.length) items.push({ key: "live", type: "runs", runs: [{ key: "live-run", who: "master", task: "", at: chat.working.since, end: "run" }] });
  for (const agent of silent(chat)) items.push({ key: `silent-${agent.who}`, type: "silent", ...agent });
  for (const who of pagesOf(chat)) items.push({ key: `page-${who}`, type: "page", who });
  for (const sign of signs(chat)) {
    for (const who of sign.who) { const run = runs.findLast((item) => item.who === who); if (run && run.end === "stop") run.end = "sign"; }
    items.push({ key: `sign-${sign.provider}`, type: "sign", ...sign });
  }
  items.push(...cards);
  // How many tasks ago each run was, to find it in the agent's log.
  const tasks = {};
  for (const item of [...items].reverse()) if (item.type === "runs") for (const run of [...item.runs].reverse()) run.back = tasks[run.who] = (tasks[run.who] || 0) + 1;
  if (chat.working?.queued) items.push({ key: "queued", type: "note", text: t("chat.queued") });
  return items;
}

function makeRun({ onOpenRun, onAct }) {
  const status = el("span", { class: "st", role: "img" }), name = el("b"), where = el("span", { class: "where" }), task = el("span", { class: "mute grow el" }), time = el("span", { class: "num" });
  let run = null;
  const button = el("button", { type: "button", class: "job", title: t("fail.open"), onclick: () => onOpenRun(run.who, run.back) }, status, name, where, task, time);
  const stop = iconButton("circle-stop", "", () => onAct(run.who, "stop"));
  return Object.assign(el("li", {}, button, stop), { draw(next) {
    run = next;
    stop.hidden = run.end !== "run";
    for (const name of ["aria-label", "title"]) setAttr(stop, name, t("crew.stop", { agent: agentName(run.who) }));
    showStatus(status, run.end);
    setText(name, agentName(run.who));
    where.hidden = !run.folder;
    setText(where, run.folder || "");
    setText(task, plain((run.task || "").split("\n")[0]) || t("st." + run.end));
    if (run.end === "run" && run.at) time.dataset.since = run.at; else delete time.dataset.since;
    setText(time, run.at && (run.until || run.end === "run") ? clock(run.at, run.until) : "");
  } });
}
function makeRuns(actions) {
  const rows = new Map(), list = el("ul", { class: "runs" });
  return Object.assign(list, { draw(item) {
    arrange(list, item.runs.map((run) => {
      if (!rows.has(run.key)) rows.set(run.key, makeRun(actions));
      rows.get(run.key).draw(run);
      return rows.get(run.key);
    }));
  } });
}
function makeMessage(item, { onAnswer, onOpenRun, onAct, onGive, onSwap, onHand, onShow, onFlow, onFlows, onWorker, onEditWorker, showChat, grown, place }) {
  const who = (name) => el("span", { class: "sr" }, name + ": ");
  if (item.told) return el("p", { class: "said" }, icon("corner-down-right"), el("span", {}, t("ask.done", { agent: agentName(item.told), answer: item.text })), sentTags(item.tags, place().chat));
  if (item.type === "user") return el("div", { class: "me" }, who(t("chat.you")), item.text, item.flow || item.makes !== undefined ? el("p", { class: "with" }, icon("split"), item.flow || (item.makes ? t("flow.change", { name: item.makes }) : t("flow.new"))) : null, sentTags(item.tags, place().chat));
  if (item.type === "job") return jobCard({ ...item, onAct, onGive, onOpen: () => onOpenRun(item.who) });
  if (item.type === "silent") return silentCard({ ...item, onAct, onGive, onOpen: () => onOpenRun(item.who) });
  if (item.type === "sign") return signCard({ ...item, onSwap, onOpen: () => onOpenRun(item.who[0]) });
  if (item.type === "page") return pageCard({ who: item.who, onHand, onShow });
  if (item.plan) return flowCard({ plan: item.plan, onFlow, onFlows });
  if (item.worker) return workerCard({ ...item.worker, onWorker, onEdit: onEditWorker, showChat, grown });
  if (item.type === "note") return el("p", { class: "mute" }, item.text);
  if (item.type === "stopped") {
    if (item.end !== "fail") return el("p", { class: "said" }, icon("circle-stop"), el("span", {}, item.text), item.resume ? el("button", { type: "button", class: "tb small", onclick: () => onAnswer(t("job.goOn"), {}, [], true) }, t("toast.resume")) : null);
    return failureCard({ text: item.text, onRetry: item.retry && (() => onAnswer(item.retry, {}, [], true)), onOpen: () => onOpenRun(item.failed || "master") });
  }
  if (item.waiting) return questionCard({ who: item.who, text: item.question || item.text, options: item.options, asked: item.asked, onAnswer, place });
  return el("div", { class: "ai" }, item.who === "master" ? who(agentName(item.who)) : el("b", {}, agentName(item.who)), markdown(item.text),
    item.left ? el("details", { class: "left", ontoggle: () => grown() }, el("summary", {}, t("worker.note")), el("div", { class: "left-note" }, item.left)) : null);
}

// The messages, with a time bar below each reply that several agents worked on.
function withTimes(events, chat) {
  const items = itemsOf(events, chat), turns = turnsOf(events, chat.working), out = [];
  const bar = (n) => { const parts = turns.get(n); if (parts && worthShowing(parts)) out.push({ key: `time-${n}`, type: "time", parts }); };
  for (const item of items) { out.push(item); if (item.key.startsWith("event-")) bar(Number(item.key.slice(6))); }
  bar("live");
  return out;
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
    focusCard(who) { const button = node.querySelector(who ? `.card[data-who="${CSS.escape(who)}"] button` : ".card button"); button?.focus(); return !!button; },
    draw(chat, events) {
      if (shown !== chat.id) { nodes = new Map(); node.replaceChildren(); shown = chat.id; atEnd = true; }
      const stay = atEnd, next = new Map();
      for (const item of events ? withTimes(events, chat) : []) {
        const same = item.type === "runs" ? "runs" : item.type === "silent" ? `${item.doing}` : JSON.stringify(item);
        let part = nodes.get(item.key);
        if (!part || part.same !== same) { part = item.type === "runs" ? makeRuns(actions) : item.type === "time" ? timeBar(item.parts) : makeMessage(item, { ...actions, grown: () => { if (atEnd) toEnd(); } }); part.same = same; }
        part.draw?.(item);
        next.set(item.key, part);
      }
      nodes = next;
      arrange(node, [...nodes.values()]);
      if (stay) toEnd();
    },
  };
}
