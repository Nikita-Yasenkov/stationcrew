// The flow of one request: who got what, what came back, and who sent it back, from the user's message to the answer.
import { t, el, icon, setText, setAttr, arrange, clock, agentName, plain } from "./util.js";
import { itemsOf } from "./conversation.js";
import { markdown } from "./markdown.js";
import { showStatus } from "./status.js";
import { NAMES } from "./models.js";

// The last line for the master, such as STATUS: passed, says nothing new to the user.
const reportOf = (text) => (text || "").replace(/^\s*\**STATUS:.*$/gim, "").trim() || text || "";
const lineOf = (text) => plain((text || "").split("\n").find((line) => plain(line)));

// The requests of a chat, oldest first: {key, text, at, until, end, rows, steps}. A row is {type, key, ...}:
// "step" is one agent's run, "side" holds the runs of agents that worked at the same time, and "said" is the user or stationcrew.
export function requestsOf(events, chat) {
  const requests = [];
  let now = null, over = true;
  const add = (row) => now.rows.push(row);
  const end = (kind, at) => { now.end = kind; now.until = at; over = true; };
  for (const item of itemsOf(events, chat)) {
    if (item.type === "user") {
      // What was stopped or failed can go on. Then it is still the same request.
      if (over && !(item.again && now)) { requests.push(now = { key: item.key, text: item.text, at: item.at, until: null, end: "", rows: [], steps: 0 }); over = false; continue; }
      over = false;
      Object.assign(now, { end: "", until: null });
      add({ type: "said", key: item.key, who: "you", text: item.text, answer: !!item.told });
      continue;
    }
    if (!now) continue;   // imported or older chats can begin in the middle
    if (item.type === "runs") {
      let side = null, left = 0;
      for (const run of item.runs) {
        const row = { type: "step", ...run, key: run.key };
        if (run.key !== "live-run") now.steps++;
        if (run.batch && !left) { add(side = { type: "side", key: `side-${run.key}`, runs: [] }); left = run.batch; }
        if (left) { side.runs.push(row); left--; } else add(row);
      }
    } else if (item.type === "answer") add({ type: "said", key: item.key, who: "you", text: item.text, answer: true });
    else if (item.type === "note" && item.key !== "queued") add({ type: "said", key: item.key, who: "", text: item.text });
    else if (item.type === "ask" && item.who === "master") add({ type: "step", key: item.key, who: "master", end: item.waiting ? "ask" : "ok", asked: true, report: item.text });
    else if (item.type === "reply") { add({ type: "step", key: item.key, who: "master", end: "ok", report: item.text }); end("ok", item.at); }
    else if (item.type === "stopped") { add({ type: "step", key: item.key, who: "", end: item.end, report: item.text }); end(item.end, item.at); }
  }
  return requests;
}

function makeStep({ onOpen }) {
  let step = null, open = false, drawn = "";
  const status = el("span", { class: "st", role: "img" }), name = el("b"), by = el("span", { class: "mute" }), where = el("span", { class: "where" }), time = el("span", { class: "num" });
  const task = el("span", { class: "el mute" }), result = el("span", { class: "el" }), more = el("div", { class: "in-out" });
  const button = el("button", { type: "button", class: "did-head", "aria-expanded": "false", onclick: () => { open = !open; show(); } },
    el("span", { class: "row" }, name, by, where, el("span", { class: "grow" }), time, icon("chevron-down")), task, result);
  const part = (label, text) => text ? el("section", {}, el("h3", {}, label), markdown(text)) : null;
  function show() {
    setAttr(button, "aria-expanded", String(open));
    more.hidden = !open;
    if (!open) return;
    const now = JSON.stringify([step.task, step.report, step.end, step.files]);
    if (now === drawn) return;
    drawn = now;
    more.replaceChildren(...[
      part(t("chat.task"), step.task),
      part(t(step.asked ? "flow.question" : "flow.result"), reportOf(step.report)),
      step.files?.length ? el("section", {}, el("h3", {}, t("flow.files")), el("ul", { class: "files" }, ...step.files.map((path) => el("li", {}, path)))) : null,
      step.who ? el("button", { type: "button", class: "tb small", onclick: () => onOpen(step.who, step.back) }, icon("scroll-text"), t("fail.open")) : null,
    ].filter(Boolean));
  }
  return Object.assign(el("div", { class: "step" }, status, el("div", { class: "did-box" }, button, more)), { draw(next) {
    step = next;
    const live = step.end === "run", did = lineOf(step.task), got = lineOf(reportOf(step.report));
    setAttr(this, "class", `step ${step.end}`);
    showStatus(status, step.end);
    setText(name, step.who ? agentName(step.who) : "stationcrew");
    setText(by, NAMES[step.runtime] || "");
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
      link.hidden = !next.returned;
      setText(link.lastChild, next.returned ? t("flow.returned", { agent: agentName(next.by) }) : "");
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
  const text = el("span");
  return Object.assign(el("li", {}, el("p", { class: "passed" }, icon(row.who ? "user" : "corner-down-right"), text)), { draw(next) {
    setText(text, next.who ? t(next.answer ? "flow.answered" : "flow.said", { text: plain(next.text) }) : plain(next.text));
  } });
}

export function flowView({ onOpen }) {
  let rows = new Map(), shown = "", chosen = "", requests = [], context = null, atEnd = true;
  const pick = el("select", { class: "in", "aria-label": t("flow.request"), onchange: () => { chosen = pick.value === requests.at(-1).key ? "" : pick.value; draw(); } });
  const about = el("p", { class: "about" }), count = el("span", { class: "mute" }), status = el("span", { class: "st", role: "img" }), time = el("span", { class: "num" });
  const head = el("div", { class: "note" }, status, count, el("span", { class: "grow" }), time);
  const list = el("ol", { class: "flow", "aria-label": t("top.flow") }), none = el("p", { class: "mute pad" }), body = el("div", { class: "flowing", tabindex: 0, role: "region", "aria-label": t("top.flow") }, pick, about, list);
  const node = el("div", { class: "fill" }, head, none, body);
  const toEnd = () => { body.scrollTop = body.scrollHeight; };
  body.addEventListener("scroll", () => { atEnd = body.scrollHeight - body.scrollTop - body.clientHeight < 60; });
  new ResizeObserver(() => { if (atEnd) toEnd(); }).observe(body);

  function draw() {
    const { chat, talk } = context, all = requestsOf(talk.events, chat);
    // Short questions that the master answered alone have no picture worth choosing.
    requests = all.filter((item, i) => item.steps || i === all.length - 1);
    const request = requests.find((item) => item.key === chosen) || requests.at(-1);
    head.hidden = body.hidden = !request;
    none.hidden = !!request;
    setText(none, request ? "" : t("flow.none"));
    if (!request) return;
    const key = `${chat.id} ${request.key}`, stay = atEnd || shown !== key;
    if (shown !== key) { rows = new Map(); shown = key; }
    pick.hidden = requests.length < 2;
    const options = JSON.stringify(requests.map((item) => [item.key, item.text]));
    if (pick.options.length !== requests.length || pick.told !== options) {
      pick.told = options;
      pick.replaceChildren(...requests.map((item, i) => el("option", { value: item.key }, `${i + 1}. ${plain(item.text).slice(0, 80)}`)).reverse());
    }
    pick.value = request.key;
    const last = request === all.at(-1), kind = request.end || (chat.working ? "run" : request.rows.findLast((row) => row.end)?.end || "idle");
    showStatus(status, last ? kind : request.end || "ok");
    setText(count, t(request.steps === 1 ? "flow.steps.one" : "flow.steps.many", { n: request.steps }));
    const live = last && !!chat.working;
    if (live) time.dataset.since = request.at; else delete time.dataset.since;
    setText(time, request.until || live ? clock(request.at, request.until) : "");
    setText(about, plain(request.text));
    arrange(list, request.rows.map((row) => {
      if (!rows.has(row.key)) rows.set(row.key, makeRow(row, { onOpen }));
      rows.get(row.key).draw(row);
      return rows.get(row.key);
    }));
    if (stay && last) toEnd();
  }
  return { node, draw(next) { context = next; draw(); } };
}
