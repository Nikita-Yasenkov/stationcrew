// The button that counts the chats waiting for the user, and the list it opens. Questions can be answered there.
import { t, el, icon, setText, setAttr, arrange, keys, api } from "./util.js";
import { openPanel, closeMenu } from "./menu.js";
import { questionCard, failureCard, jobCard, silentCard, signCard, pageCard } from "./cards.js";
import { toast } from "./toast.js";
import { questions, held, needsYou, silent, signs, pagesOf } from "./status.js";

export function needsButton({ onAnswer, onDone, onAct, onGive, onSwap, onHand, onShow, onWorker, place }) {
  const count = el("span"), quiet = icon("bell"), loud = icon("message-circle-question-mark");
  const button = el("button", { type: "button", class: "att", "aria-haspopup": "dialog", "aria-expanded": "false", onclick: open }, quiet, count);
  const none = el("p", { class: "mute" }, t("say.none"));
  let panel = null, waiting = [], workers = [], cards = new Map();

  // Closes the list once its last card is dealt with.
  const deal = (chat) => async (who, action) => {
    if (!await onAct(who, action, chat)) return false;
    if (panel?.isConnected && !waiting.length) { closeMenu(false); onDone(); }
    return true;
  };
  // A scheduled worker that was switched off, because its shifts failed.
  function workerCard({ id, name }) {
    const key = `worker ${id} ${name}`;
    if (!cards.has(key)) cards.set(key, el("section", { class: "card fail", "aria-label": t("worker.wasOff", { name }) }, el("h3", {}, icon("triangle-alert"), t("worker.wasOff", { name })), el("p", {}, t("worker.offFailed")),
      el("div", { class: "row wrap" }, el("button", { type: "button", class: "tb pri", onclick: () => { closeMenu(false); onWorker(id); } }, t("worker.look")), el("button", { type: "button", class: "tb", onclick: async (e) => {
        const button = e.currentTarget;
        button.disabled = true;
        try { await api(`workers/${encodeURIComponent(id)}/off`, {}); closeMenu(false); onDone(); } catch (error) { toast(error instanceof TypeError ? t("down.title") : error.message); button.disabled = false; }
      } }, t("worker.leaveOff")))));
    return cards.get(key);
  }
  // One card for each question and each agent that waits. A failed chat has one card.
  function cardsFor(chat) {
    const kept = (key, make) => { const id = `${chat.id} ${chat.title} ${key}`; if (!cards.has(id)) cards.set(id, make()); return cards.get(id); };
    const give = (who, button) => onGive(who, button, false, chat);
    const found = [
      ...questions(chat).map((question) => kept(`ask ${question.asked || chat.count}`, () => questionCard({ ...question, chat, place: () => place(chat), onAnswer: async (answer, { spoken }, files) => {
        if (!await onAnswer(chat, { ...question, spoken }, answer, files)) return false;
        const next = panel?.isConnected && panel.querySelector(".card button:not(:disabled), .card a.tb");
        if (next) next.focus(); else { closeMenu(false); onDone(); }
        return true;
      } }))),
      ...silent(chat).map((agent) => { const card = kept(`silent ${agent.who} ${agent.doing}`, () => silentCard({ ...agent, chat, onAct: deal(chat), onGive: give })); card.draw(agent); return card; }),
      ...pagesOf(chat).map((who) => kept(`page ${who}`, () => pageCard({ who, chat, onShow: (agent, at) => { closeMenu(false); onShow(agent, at); }, onHand: async (agent, at) => {
        if (!await onHand(agent, at)) return false;
        if (panel?.isConnected && !waiting.length) { closeMenu(false); onDone(); }
        return true;
      } }))),
      ...signs(chat).map((sign) => { const card = kept(`sign ${sign.provider} ${sign.who}`, () => signCard({ ...sign, chat, onSwap: (who, id) => onSwap(who, id, chat) })); card.draw(); return card; }),
      ...(held(chat) ? chat.jobs.filter((job) => job.restarted) : []).map((job) => kept(`job ${job.who} ${chat.count}`, () => jobCard({ ...job, text: "", chat, onAct: deal(chat), onGive: give }))),
    ];
    return found.length ? found : [kept(`fail ${chat.count}`, () => failureCard({ text: chat.last_text, chat }))];
  }
  const fill = () => arrange(panel, waiting.length || workers.length ? [...waiting.flatMap(cardsFor), ...workers.map(workerCard)] : [none]);
  function open() {
    cards = new Map();
    panel = el("div", { class: "pop needs", role: "dialog", "aria-label": button.getAttribute("aria-label"), tabindex: -1 });
    fill();
    if (openPanel(button, panel)) (panel.querySelector(".card button, .card a.tb") || panel).focus();
  }
  return {
    button,
    // failed: the workers that were switched off, as {id, name}.
    draw(chats, failed) {
      waiting = chats.filter(needsYou);
      workers = failed;
      const n = waiting.length + workers.length, label = workers.length ? n === 1 ? t("worker.wasOff", workers[0]) : t("worker.need", { n }) : !n ? t("say.none") : n === 1 ? t("top.need.one") : t("top.need.many", { n });
      if (button.classList.toggle("ask", !!n) !== (button.firstChild === loud)) button.firstChild.replaceWith(n ? loud : quiet);
      setText(count, n ? String(n) : "");
      setAttr(button, "aria-label", label);
      setAttr(button, "title", `${label} (${keys(".")})`);
      if (panel?.isConnected) fill();
    },
  };
}
