// The full run of one agent in a chat: what it was told, said and did, growing while it works.
import { t, el, icon, setText, api, agentName } from "./util.js";
import { markdown } from "./markdown.js";
import { showStatus } from "./status.js";
import { showTimer } from "./crew.js";

function draw(step, who) {
  const at = step.at || null, line = (name, kind, text) => el("p", { class: `did ${kind}`, title: at }, icon(name), el("span", {}, text));
  if (step.kind === "task") return el("section", { class: "told", title: at }, el("h3", {}, t(who === "master" ? "run.message" : "chat.task")), markdown(step.text));
  if (step.kind === "say") return el("div", { title: at }, markdown(step.text));
  if (step.kind === "tool") return line("terminal", "", step.text);
  if (step.kind === "error") return line("triangle-alert", "bad", step.text);
  if (step.kind === "done") return line("circle-check", "end", t("st.ok"));
  if (step.kind === "stopped") return line("circle-stop", "end", t("st.stop"));
  return el("p", { class: "did", title: at }, el("span", {}, step.text));
}

export function runView(who) {
  const status = el("span", { class: "st", role: "img" }), task = el("span", { class: "el grow mute" }), time = el("span", { class: "num" });
  const log = el("div", { class: "steps", tabindex: 0, role: "log", "aria-live": "off", "aria-label": agentName(who) });
  const node = el("div", { class: "fill" }, el("div", { class: "note" }, status, el("b", {}, agentName(who)), task, time), log);
  let next = 0, last = null, seen = "", busy = false, atEnd = true, wanted = 0, any = false;
  const toEnd = () => { log.scrollTop = log.scrollHeight; };
  log.addEventListener("scroll", () => { atEnd = log.scrollHeight - log.scrollTop - log.clientHeight < 60; });
  new ResizeObserver(() => { if (atEnd) toEnd(); }).observe(log);

  function add(step) {
    if (step.kind === "more") {
      if (!last) return;
      last.step.text += "\n" + step.text;
      const again = draw(last.step, who);
      last.node.replaceWith(again);
      last.node = again;
      return;
    }
    last = { step, node: draw(step, who) };
    log.append(last.node);
  }
  function goTo() {
    if (!wanted || !any) return;
    const told = log.querySelectorAll(".told");
    // The newest one is best read from its end, where the work is.
    if (wanted > 1 && told.length >= wanted) { told[told.length - wanted].scrollIntoView({ block: "start" }); atEnd = false; } else { atEnd = true; toEnd(); }
    wanted = 0;
  }
  async function read(chat, runs) {
    if (busy) return;
    busy = true;
    try {
      const got = await api(`chats/${chat.id}/runs/${encodeURIComponent(who)}?after=${next}`);
      const stay = atEnd;
      if (next && got.next < next) { log.replaceChildren(); last = null; }   // the log was started again
      if (got.next && !next) log.replaceChildren();
      got.steps.forEach(add);
      // Chats from older versions have no log here. Their messages still tell what happened.
      if (!got.next) {
        log.replaceChildren();
        for (const run of runs) { add({ kind: "task", text: run.task }); if (run.report) add({ kind: "say", text: run.report }); }
        if (!runs.length) log.append(el("p", { class: "mute" }, t("list.empty")));
      }
      next = got.next;
      any = true;
      if (stay) toEnd();
      goTo();
    } catch { seen = ""; } finally { busy = false; }   // tried again at the next check
  }
  return {
    node,
    // back: 1 is the agent's latest task, 2 the one before.
    show(back) { wanted = back; goTo(); },
    draw({ chat, crew }) {
      const agent = crew.find((item) => item.who === who) || { kind: "idle", text: "", runs: [] };
      showStatus(status, agent.kind);
      setText(task, agent.text || agent.role || "");
      showTimer(time, agent);
      const now = `${chat.count} ${agent.kind}`;
      if (agent.kind !== "run" && now === seen) return;
      if (!busy) { seen = now; read(chat, agent.runs); }
    },
  };
}
