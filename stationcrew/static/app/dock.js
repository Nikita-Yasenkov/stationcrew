// While work has the full width, the chat is one line above the message box: the open question, or what is going on.
import { t, el, icon, setText, agentName, plain } from "./util.js";
import { questionCard } from "./cards.js";
import { showStatus, chatStatus, asking, held, silent, silentText } from "./status.js";

export function dock({ onAnswer, onOpen }) {
  const status = el("span", { class: "st", role: "img" }), text = el("span", { class: "el grow" });
  const line = el("button", { type: "button", class: "last", title: t("dock.open"), onclick: onOpen }, status, text, el("span", { class: "sr" }, t("dock.open")), icon("chevron-up"));
  const node = el("div", { class: "docked", hidden: true }, line);
  let card = null, key = "";
  return {
    node,
    focusCard() { const button = card?.querySelector("button"); button?.focus(); return !!button; },
    draw(chat, shown) {
      node.hidden = !shown;
      if (!shown) return;
      line.hidden = !chat;   // a new chat has nothing to say yet
      if (!chat) { key = ""; card = null; node.replaceChildren(line); return; }
      const next = asking(chat) ? `${chat.id} ${chat.count}` : "";
      if (next !== key) {
        key = next;
        card = next ? questionCard({ who: chat.last_who, text: chat.question?.text || chat.last_text, options: chat.question?.options, onAnswer }) : null;
        node.replaceChildren(card || line);
      }
      showStatus(status, chatStatus(chat));
      const team = (chat.working?.all || []).map((agent) => agentName(agent.who)), [quiet] = silent(chat);
      setText(text, quiet ? silentText(quiet) : team.length > 1 ? t("dock.many", { agents: team.join(", ") }) : team.length ? t("dock.one", { agent: team[0] }) : held(chat) ? t("job.stopped", { agent: chat.jobs.map((job) => agentName(job.who)).join(", ") }) : plain(chat.last_text) || t("list.empty"));
    },
  };
}
