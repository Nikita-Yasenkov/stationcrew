// The crew: every agent of the open chat, what it is doing, and the ones that are free.
import { t, el, icon, iconButton, setText, setAttr, arrange, clock, agentName, plain } from "./util.js";
import { showStatus, questions, chatStatus, held, signs } from "./status.js";
import { itemsOf } from "./conversation.js";

const ORDER = ["ask", "sign", "fail", "run", "stop", "ok", "idle"];

// One entry per agent: {who, role, kind, text, since, until, now, runs}.
export function crewOf(chat, talk, presets) {
  const last = new Map();
  for (const item of itemsOf(talk.events, chat)) if (item.type === "runs") for (const run of item.runs) if (run.who !== "master") last.set(run.who, [...(last.get(run.who) || []), run]);
  const notes = new Map((chat.working?.all || []).map((agent) => [agent.who, agent]));
  const roles = new Map([...presets.filter((agent) => !agent.master).map((agent) => [agent.name, agent.role]), ...talk.members.map((member) => [member.alias, member.role])]);
  const jobs = new Map((chat.jobs || []).map((job) => [job.who, job]));
  const state = held(chat) ? "idle" : chat.working ? "run" : chatStatus(chat), working = notes.get("master");
  const master = {
    who: "master", role: roles.get("master") || "", runs: [], fresh: !talk.events.length, text: plain(chat.jobs?.length || working ? "" : questions(chat)[0]?.text || chat.last_text),
    silent: working?.silent, kind: signs(chat).some((sign) => sign.who.includes("master")) ? "sign" : working ? working.silent ? "ask" : "run" : ["ask", "fail", "stop"].includes(state) ? state : !chat.working && chat.last_who === "master" ? "ok" : "idle", since: working?.since,
  };
  const others = [...new Set([...last.keys(), ...roles.keys()])].filter((who) => who !== "master").map((who) => {
    const runs = last.get(who) || [], run = runs.at(-1), { note = "", silent } = notes.get(who) || {};
    if (!run) return { who, role: roles.get(who) || "", kind: "idle", text: "", runs };
    return { who, role: roles.get(who) || "", kind: run.end === "run" && silent ? "ask" : run.end, silent, runs, since: run.at, until: run.until, text: plain((run.end === "ask" ? jobs.get(who)?.text || "" : run.end === "fail" && run.report ? run.report : run.task || "").split("\n")[0]), now: plain(note.trim().split("\n").at(-1)), job: jobs.get(who) };
  });
  return [master, ...others].sort((a, b) => ORDER.indexOf(a.kind) - ORDER.indexOf(b.kind));
}

export function showTimer(node, agent) {
  const works = agent.kind === "run" || agent.silent;
  if (works && agent.since) node.dataset.since = agent.since; else delete node.dataset.since;
  setText(node, agent.since && (agent.until || works) ? clock(agent.since, agent.until) : "");
}

function makeRow(who, { onOpen, onStop, onAct, onGive, onQuestion }) {
  const status = el("span", { class: "st", role: "img" }), name = el("b"), text = el("span", { class: "el" }), now = el("span", { class: "saying el" }), time = el("span", { class: "num" });
  const open = el("button", { type: "button", class: "open", onclick: () => onOpen(who) }, name, text);
  const stop = iconButton("circle-stop", t("crew.stop", { agent: agentName(who) }), () => who === "master" ? onStop() : onAct(who, "stop"));
  const resume = el("button", { type: "button", class: "tb small", onclick: () => resume.act === "answer" ? onQuestion(who) : onAct(who, resume.act) });
  const more = iconButton("ellipsis", t("crew.more", { agent: agentName(who) }), () => onGive(who, more, true), { "aria-haspopup": "menu", "aria-expanded": "false" });
  return Object.assign(el("li", { class: "li" }, status, open, now, time, stop, resume, more), { draw(agent) {
    const idle = agent.kind === "idle";
    showStatus(status, agent.kind);
    setAttr(this, "class", `li ${idle ? "slim" : ""}`);
    open.disabled = idle && (who !== "master" || agent.fresh);
    setText(name, agentName(who));
    setText(text, idle ? agent.role : agent.kind === "sign" ? t("st.sign") : agent.silent ? t("job.silentFor", { n: Math.floor(agent.silent / 60) }) : agent.text || t("st." + agent.kind));
    setAttr(text, "class", `el ${["ask", "sign"].includes(agent.kind) ? "asked" : ""}`);
    setText(now, agent.now || "");
    now.hidden = !agent.now;
    stop.hidden = agent.kind !== "run" && !agent.silent;
    resume.hidden = more.hidden = !agent.job && !agent.silent;
    if (agent.kind === "sign") resume.hidden = true;   // it goes on by itself
    resume.act = agent.silent ? "restart" : agent.job?.state === "asking" ? "answer" : "resume";
    setText(resume, t(agent.silent ? "job.restart" : agent.job?.state === "asking" ? "job.answer" : agent.job?.state === "failed" ? "fail.retry" : "toast.resume"));
    setAttr(resume, "aria-label", `${resume.textContent}: ${agentName(who)}`);
    showTimer(time, agent);
  } });
}

export function crewView({ onOpen, onStop, onAct, onGive, onQuestion }) {
  const rows = new Map(), chips = new Map();
  let filter = "", crew = [];
  const find = el("input", { class: "in seek", type: "search", "aria-label": t("crew.find"), placeholder: t("crew.find"), oninput: draw });
  const stop = el("button", { type: "button", class: "tb small", onclick: onStop }, t("crew.stopAll"));
  const group = el("div", { class: "row wrap tight", role: "group", "aria-label": t("top.crew") });
  const list = el("ul", { class: "list" }), none = el("p", { class: "mute pad", role: "status" });
  const node = el("div", { class: "fill" }, el("div", { class: "filt" }, group, find, stop), list, none);

  function chip(kind) {
    if (!chips.has(kind)) {
      const count = el("span");
      const mark = kind ? el("span", { "aria-hidden": "true" }) : icon("users");
      if (kind) { showStatus(mark, kind); mark.removeAttribute("aria-label"); }
      chips.set(kind, Object.assign(el("button", { type: "button", class: "fc", onclick: () => { filter = kind; draw(); } }, mark, count), { count }));
    }
    const button = chips.get(kind), n = kind ? crew.filter((agent) => agent.kind === kind).length : crew.length, label = kind ? t("st." + kind) : t("crew.all");
    setText(button.count, String(n));
    setAttr(button, "aria-label", `${label}: ${n}`);
    setAttr(button, "title", label);
    setAttr(button, "aria-pressed", filter === kind);
    return button;
  }
  function draw() {
    const kinds = ORDER.filter((kind) => crew.some((agent) => agent.kind === kind)), words = find.value.trim().toLowerCase();
    if (filter && !kinds.includes(filter)) filter = "";
    arrange(group, ["", ...kinds].map(chip));
    const shown = crew.filter((agent) => (!filter || agent.kind === filter) && `${agent.who} ${agent.role}`.toLowerCase().includes(words));
    arrange(list, shown.map((agent) => {
      if (!rows.has(agent.who)) rows.set(agent.who, makeRow(agent.who, { onOpen, onStop, onAct, onGive, onQuestion }));
      rows.get(agent.who).draw(agent);
      return rows.get(agent.who);
    }));
    setText(none, shown.length ? "" : t("crew.none"));
  }
  return { node, draw(context) { crew = context.crew; stop.hidden = !context.chat.working && !held(context.chat); draw(); } };
}
