// The button that counts the chats waiting for the user, and the list it opens. Questions can be answered there.
import { t, el, icon, setText, setAttr, arrange, keys } from "./util.js";
import { openPanel, closeMenu } from "./menu.js";
import { questionCard, failureCard, jobCard, silentCard, signCard, pageCard } from "./cards.js";
import { questions, held, needsYou, silent, signs, pagesOf } from "./status.js";

export function needsButton({ onAnswer, onDone, onAct, onGive, onSwap, onHand, onShow, place }) {
  const count = el("span"), quiet = icon("bell"), loud = icon("message-circle-question-mark");
  const button = el("button", { type: "button", class: "att", "aria-haspopup": "dialog", "aria-expanded": "false", onclick: open }, quiet, count);
  const none = el("p", { class: "mute" }, t("say.none"));
  let panel = null, waiting = [], cards = new Map();

  // Closes the list once its last card is dealt with.
  const deal = (chat) => async (who, action) => {
    if (!await onAct(who, action, chat)) return false;
    if (panel?.isConnected && !waiting.length) { closeMenu(false); onDone(); }
    return true;
  };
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
  const fill = () => arrange(panel, waiting.length ? waiting.flatMap(cardsFor) : [none]);
  function open() {
    cards = new Map();
    panel = el("div", { class: "pop needs", role: "dialog", "aria-label": button.getAttribute("aria-label"), tabindex: -1 });
    fill();
    if (openPanel(button, panel)) (panel.querySelector(".card button, .card a.tb") || panel).focus();
  }
  return {
    button,
    draw(chats) {
      waiting = chats.filter(needsYou);
      const n = waiting.length, label = !n ? t("say.none") : n === 1 ? t("top.need.one") : t("top.need.many", { n });
      if (button.classList.toggle("ask", !!n) !== (button.firstChild === loud)) button.firstChild.replaceWith(n ? loud : quiet);
      setText(count, n ? String(n) : "");
      setAttr(button, "aria-label", label);
      setAttr(button, "title", `${label} (${keys(".")})`);
      if (panel?.isConnected) fill();
    },
  };
}
