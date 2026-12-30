// What a chat or an agent run is doing, and how that is shown.
import { NAMES } from "./models.js";
import { t, icon, setAttr, agentName, plain } from "./util.js";

const ICONS = {
  run: "loader-circle", ask: "message-circle-question-mark", fail: "triangle-alert",
  stop: "circle-stop", ok: "circle-check", idle: "moon", sign: "log-in", todo: "circle", redo: "refresh-cw", skip: "circle",
};
export function showStatus(node, kind) {
  if (node.kind === kind) return;
  node.kind = kind;
  node.className = `st ${kind}`;
  node.replaceChildren(icon(ICONS[kind]));
  for (const name of ["aria-label", "title"]) setAttr(node, name, t("st." + kind));
}

// Runs saved before the server recorded how they ended only have their text.
export function endOf(kind, outcome, text = "") {
  if (outcome) return { finished: "ok", failed: "fail" }[outcome] || "stop";
  if (kind === "stopped") return /^(You stopped this|stopped (from|by)|The controller restarted)/.test(text) || / was (stopped|killed)$/.test(text) ? "stop" : "fail";
  return /^[a-z][a-z0-9_-]* failed: /.test(text) ? "fail" : "ok";
}

// Questions in imported history were settled long ago.
const asking = (chat) => !chat.working && !chat.jobs?.length && chat.last_kind === "ask" && chat.count > (chat.imported_count || 0);
// Every open question: the master's, which ends its request, or those of agents, which have the number of their message.
export const questions = (chat) => asking(chat) ? [{ who: chat.last_who, text: chat.question?.text || chat.last_text, options: chat.question?.options }]
  : (chat.jobs || []).filter((job) => job.state === "asking");
export const questionText = (question) => `${agentName(question.who)}: ${plain(question.text)}`;
// Paused agents, by the provider that is signed out: [{provider, who: [names]}].
export function signs(chat) {
  const found = new Map();
  for (const job of chat.jobs || []) if (job.state === "sign") found.set(job.provider, [...(found.get(job.provider) || []), job.who]);
  return [...found].map(([provider, who]) => ({ provider, who }));
}
export const signText = (sign) => t("sign.title", { provider: NAMES[sign.provider] || sign.provider });
// A request whose agents all wait for the user. After a restart that is news to the user, and they have to decide.
export const held = (chat) => !chat.working && !!chat.jobs?.length;
const cutOff = (chat) => held(chat) && chat.jobs.some((job) => job.restarted);
// Agents that have shown no sign of life for a long time. They may hang.
export const silent = (chat) => (chat.working?.all || []).filter((agent) => agent.silent);
export const silentText = (agent) => t("job.silent", { agent: agentName(agent.who), n: Math.floor(agent.silent / 60) });
// Agents that need a page the user has taken over and is not looking at.
export const pagesOf = (chat) => (chat.pages || []).filter((who) => chat.working?.all?.some((agent) => agent.who === who));
export const pageText = (who) => t("say.web", { agent: agentName(who) });
// A failure stops counting once its chat was opened. A question counts until it is answered.
export const needsYou = (chat) => !chat.archived && (questions(chat).length > 0 || signs(chat).length > 0 || pagesOf(chat).length > 0 || silent(chat).length > 0 || cutOff(chat) || (chat.unread > 0 && chatStatus(chat) === "fail"));
// The chat list shows only the latest shift of a scheduled worker, and those that still work or need the user. The others are on the worker's page.
export function pastShifts(chats) {
  const latest = new Map();
  // One that was put away because it found nothing new doesn't hide the news of the one before.
  for (const chat of chats) if (chat.worker && !(chat.quiet && chat.archived) && !(Number(latest.get(chat.worker)?.id) > Number(chat.id))) latest.set(chat.worker, chat);
  return new Set(chats.filter((chat) => chat.worker && !chat.archived && latest.get(chat.worker) !== chat && !chat.working && !needsYou(chat)).map((chat) => chat.id));
}
export function chatStatus(chat) {
  if (questions(chat).length || pagesOf(chat).length || silent(chat).length) return "ask";
  if (signs(chat).length) return "sign";
  if (chat.working) return "run";
  if (held(chat)) return "stop";
  if (chat.last_kind === "stopped") return endOf("stopped", chat.last_outcome, chat.last_text);
  return chat.unread ? "ok" : "idle";
}
