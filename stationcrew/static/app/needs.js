// The button that counts the chats waiting for the user, and the list it opens. Questions can be answered there.
import { t, el, icon, setText, setAttr, arrange, keys } from "./util.js";
import { openPanel, closeMenu } from "./menu.js";
import { questionCard, failureCard, jobCard, silentCard } from "./cards.js";
import { asking, held, needsYou, silent } from "./status.js";

export function needsButton({ onAnswer, onDone, onAct, onGive }) {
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
  function cardFor(chat) {
    const [quiet] = silent(chat);
    if (quiet) {
      const id = `${chat.id} ${chat.title} ${quiet.who} ${quiet.doing}`;
      if (!cards.has(id)) cards.set(id, silentCard({ ...quiet, chat, onAct: deal(chat), onGive: (who, button) => onGive(who, button, false, chat) }));
      cards.get(id).draw(quiet);
      return cards.get(id);
    }
    const ask = asking(chat), text = ask ? chat.question?.text || chat.last_text : chat.last_text;
    const key = `${chat.id} ${chat.count} ${chat.title} ${chat.jobs?.length || 0}`;
    if (!cards.has(key)) cards.set(key, ask
      ? questionCard({ who: chat.last_who, text, options: chat.question?.options, chat, onAnswer: async (answer) => {
        if (!await onAnswer(chat, answer)) return false;
        const next = panel?.isConnected && panel.querySelector(".card button:not(:disabled), .card a.tb");
        if (next) next.focus(); else { closeMenu(false); onDone(); }
        return true;
      } })
      : held(chat) ? jobCard({ ...chat.jobs[0], text: "", chat, onAct: deal(chat), onGive: (who, button) => onGive(who, button, false, chat) })
      : failureCard({ text, chat }));
    return cards.get(key);
  }
  const fill = () => arrange(panel, waiting.length ? waiting.map(cardFor) : [none]);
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
