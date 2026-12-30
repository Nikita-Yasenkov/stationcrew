// The flow of one request: who got what, what came back, and who sent it back, from the user's message to the answer.
import { t, el, icon, setText, setAttr, arrange, clock, agentName, plain } from "./util.js";
import { itemsOf } from "./conversation.js";
import { markdown } from "./markdown.js";
import { showStatus } from "./status.js";
import { NAMES } from "./models.js";
import { planned, makePart, backText, whoText, headText } from "./flow-plan.js";

// The last line for the master, such as STATUS: passed, says nothing new to the user. The lines of a list read better without their marks.
const reportOf = (text) => (text || "").replace(/^[\s*_`]*STATUS[*_`]*:.*$/gim, "").replace(/^[\s*_`>-]*ITEM[*_`]*:[*_`]*\s*(.+)$/gm, (all, line) => `- ${line.replace(" | ", ": ")}`).trim() || text || "";
// Its first line. After a heading, also the line below it.
function lineOf(text) {
  const [first = "", next = ""] = (text || "").split("\n").filter((line) => plain(line));
  return /^\s*(#|\*\*[^*]+\*\*\s*$)/.test(first) && next ? `${plain(first)}: ${plain(next)}` : plain(first);
}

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
      if ((over && !(item.again && now)) || item.flow) { requests.push(now = { key: item.key, text: item.text, at: item.at, until: null, end: "", rows: [], steps: 0 }); over = false; continue; }
      over = false;
      Object.assign(now, { end: "", until: null });
      add({ type: "said", key: item.key, who: "you", text: item.text, answer: !!item.told });
      continue;
    }
    if (!now) continue;   // imported or older chats can begin in the middle
    if (item.goesOn) {
      // The user wrote something after a stop, and the master went on with the flow: that belongs to its request.
      const own = now, first = requests.find((one) => one.key === `event-${item.goesOn}`);
      if (first && first !== own) {
        requests.splice(0, requests.length, ...requests.filter((one) => one !== own && one !== first), first);
        first.rows.push({ type: "said", key: own.key, who: "you", text: own.text }, ...own.rows);
        now = Object.assign(first, { end: "", until: null, steps: first.steps + own.steps });
        continue;
      }
    }
    if (item.type === "runs") {
      let side = null, left = 0;
      for (const run of item.runs) {
        const row = { type: "step", ...run, key: run.key };
        if (run.key !== "live-run") now.steps++;
        if (run.batch && !left) { add(side = { type: "side", key: `side-${run.key}`, runs: [] }); left = run.batch; }
        if (left) { side.runs.push(row); left--; } else add(row);
      }
    } else if (item.type === "answer") add({ type: "said", key: item.key, who: "you", text: item.text, answer: true, ok: item.ok, step: item.step, item: item.item });
    else if (item.type === "note" && item.key !== "queued") add({ type: "said", key: item.key, who: "", text: item.text, step: item.step, item: item.item });
    else if (item.type === "ask" && item.who === "master") add({ type: "step", key: item.key, who: "master", end: item.waiting ? "ask" : "ok", asked: true, report: item.text });
    else if (item.type === "reply" && item.going) add({ type: "said", key: item.key, who: "master", text: item.text });
    else if (item.type === "reply") { add({ type: "step", key: item.key, who: "master", end: "ok", report: item.text }); end("ok", item.at); }
    else if (item.type === "stopped") { add({ type: "step", key: item.key, who: "", end: item.end, report: item.text }); end(item.end, item.at); }
  }
  return requests;
}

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
    setAttr(this, "class", `step ${step.end}${step.title ? " named" : ""}`);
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
  if (row.type === "part") return makePart({ makeRow: (inner) => makeRow(inner, actions), choose: actions.choose });
  const text = el("span");
  return Object.assign(el("li", {}, el("p", { class: "passed" }, icon(row.who === "master" ? "crown" : row.who ? "user" : "corner-down-right"), text)), { draw(next) {
    const words = plain(next.text);
    setText(text, next.ok ? t("flow.ok") : next.who === "master" ? `${agentName("master")}: ${words}` : next.who ? t(next.answer ? "flow.answered" : "flow.said", { text: words }) : words);
  } });
}

export function flowView({ onOpen }) {
  let rows = new Map(), shown = "", chosen = "", requests = [], context = null, atEnd = true, drawnAt = "", item = 0, plan = null;   // item: which one of a list the user looks at. 0 is the current one
  const pick = el("select", { class: "in", "aria-label": t("flow.request"), onchange: () => { chosen = pick.value === requests.at(-1).key ? "" : pick.value; draw(); } });
  const about = el("p", { class: "about" }), count = el("span", { class: "mute" }), status = el("span", { class: "st", role: "img" }), time = el("span", { class: "num" });
  const head = el("div", { class: "note" }, status, count, el("span", { class: "grow" }), time);
  const list = el("ol", { class: "flow", "aria-label": t("top.flow") }), none = el("p", { class: "mute pad" }), body = el("div", { class: "flowing", tabindex: 0, role: "region", "aria-label": t("top.flow") }, pick, about, list);
  const node = el("div", { class: "fill" }, head, none, body);
  const toEnd = () => { body.scrollTop = body.scrollHeight; };
  // A saved flow shows what is still to come, so there the step it is at stays in view.
  const hereNow = () => body.querySelector("[data-here]"), inView = (node) => { const a = node.getBoundingClientRect(), b = body.getBoundingClientRect(); return a.bottom > b.top && a.top < b.bottom; };
  function toHere() { const node = hereNow(); if (node) body.scrollTop += node.getBoundingClientRect().top - body.getBoundingClientRect().top - Math.max(0, (body.clientHeight - node.offsetHeight) / 2); }
  body.addEventListener("scroll", () => { atEnd = body.scrollHeight - body.scrollTop - body.clientHeight < 60; });
  new ResizeObserver(() => { if (atEnd && !plan) toEnd(); }).observe(body);
  const actions = { onOpen, choose: (n) => { item = n; draw(); } };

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
    const fresh = shown !== key, before = fresh ? null : hereNow(), follow = fresh || !before || inView(before);
    if (fresh) { rows = new Map(); shown = key; item = 0; drawnAt = ""; }
    plan = talk.flows?.find((one) => `event-${one.n}` === request.key) || null;
    pick.hidden = requests.length < 2;
    const options = JSON.stringify(requests.map((item) => [item.key, item.text]));
    if (pick.options.length !== requests.length || pick.told !== options) {
      pick.told = options;
      pick.replaceChildren(...requests.map((item, i) => el("option", { value: item.key }, `${i + 1}. ${plain(item.text).slice(0, 80)}`)).reverse());
    }
    pick.value = request.key;
    const last = request === all.at(-1), kind = request.end || (chat.working ? "run" : request.rows.findLast((row) => row.end)?.end || "idle");
    showStatus(status, last ? kind : request.end || "ok");
    setText(count, plan ? headText(plan) : t(request.steps === 1 ? "flow.steps.one" : "flow.steps.many", { n: request.steps }));
    const live = last && !!chat.working;
    if (live) time.dataset.since = request.at; else delete time.dataset.since;
    setText(time, request.until || live ? clock(request.at, request.until) : "");
    setText(about, plain(request.text));
    const picture = plan && planned(request, plan);
    if (picture && plan.item + 1 === item && plan.active) item = 0;   // the current one, so go on with it
    arrange(list, (picture ? picture.rows(item) : request.rows).map((row) => {
      if (!rows.has(row.key)) rows.set(row.key, makeRow(row, actions));
      rows.get(row.key).draw(row);
      return rows.get(row.key);
    }));
    if (picture) {
      const at = picture.at || (plan.done ? "done" : "");
      if (follow && at !== drawnAt && !item) picture.at ? toHere() : toEnd();
      drawnAt = at;
    } else if (stay && last) toEnd();
  }
  return { node, draw(next) { context = next; draw(); } };
}
