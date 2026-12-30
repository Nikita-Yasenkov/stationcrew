// The flow of one request: who got what, what came back, and who sent it back, from the user's message to the answer.
import { t, el, setText, clock, plain } from "./util.js";
import { itemsOf } from "./conversation.js";
import { showStatus } from "./status.js";
import { planned, partAt, headText } from "./flow-plan.js";
import { makeLanes } from "./flow-steps.js";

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
    // The master started a flow because the user asked for it: from here on, that is what goes on.
    if (item.type === "note" && item.flow) { requests.push(now = { key: item.key, text: item.task || item.text, at: item.at, until: null, end: "", rows: [], steps: 0 }); over = false; continue; }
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

export function flowView({ onOpen }) {
  let shown = "", chosen = "", requests = [], context = null, atEnd = true, drawnAt = "", things = {}, plan = null;   // things: which one of a list the user looks at, by the part of the flow. Without one it is the current one
  const pick = el("select", { class: "in", "aria-label": t("flow.request"), onchange: () => { chosen = pick.value === requests.at(-1).key ? "" : pick.value; draw(); } });
  const about = el("p", { class: "about" }), count = el("span", { class: "mute" }), status = el("span", { class: "st", role: "img" }), time = el("span", { class: "num" });
  const head = el("div", { class: "note" }, status, count, el("span", { class: "grow" }), time);
  const steps = makeLanes({ onOpen, choose: (part, n) => { things[part] = n; draw(); } }, { "aria-label": t("top.flow") }), none = el("p", { class: "mute pad" }), body = el("div", { class: "flowing", tabindex: 0, role: "region", "aria-label": t("top.flow") }, pick, about, steps.node);
  const node = el("div", { class: "fill" }, head, none, body);
  const toEnd = () => { body.scrollTop = body.scrollHeight; };
  // A saved flow shows what is still to come, so there the step it is at stays in view.
  const hereNow = () => body.querySelector("[data-here]"), inView = (node) => { const a = node.getBoundingClientRect(), b = body.getBoundingClientRect(); return a.bottom > b.top && a.top < b.bottom; };
  function toHere() { const node = hereNow(); if (node) body.scrollTop += node.getBoundingClientRect().top - body.getBoundingClientRect().top - Math.max(0, (body.clientHeight - node.offsetHeight) / 2); }
  body.addEventListener("scroll", () => { atEnd = body.scrollHeight - body.scrollTop - body.clientHeight < 60; });
  new ResizeObserver(() => { if (atEnd && !plan) toEnd(); }).observe(body);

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
    if (fresh) { steps.clear(); shown = key; things = {}; drawnAt = ""; }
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
    about.hidden = !about.textContent;   // a flow can start without a word
    const picture = plan && planned(request, plan), part = plan && partAt(plan);
    if (part && plan.active && things[part.id] === plan.item + 1) delete things[part.id];   // the current one, so go on with it
    steps.draw(picture ? picture.rows(things) : request.rows);
    if (picture) {
      const at = picture.at || (plan.done ? "done" : "");
      if (follow && at !== drawnAt && !(part && things[part.id])) picture.at ? toHere() : toEnd();
      drawnAt = at;
    } else if (stay && last) toEnd();
  }
  return { node, draw(next) { context = next; draw(); } };
}
