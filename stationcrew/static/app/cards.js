// The cards for things that wait for the user: an agent's question, and work that failed.
import { t, el, icon, iconButton, setText, agentName } from "./util.js";
import { markdown } from "./markdown.js";
import { silentText } from "./status.js";

// onAnswer(text, question) returns true once the answer is sent.
export function questionCard({ who, text, options = [], asked, chat, onAnswer }) {
  const agent = agentName(who), row = el("div", { class: "row wrap" });
  const card = el("section", { class: "card", "data-who": who, "aria-label": t("ask.title", { agent }) + (chat ? `: ${chat.title}` : "") },
    el("h3", {}, icon("message-circle-question-mark"), el("span", { class: "grow" }, t("ask.title", { agent }))),
    chat ? el("a", { class: "where", href: `#/chat/${encodeURIComponent(chat.id)}` }, chat.title) : null, markdown(text), row);
  let sending = false;
  async function answer(value) {
    if (sending || !value.trim()) return;
    sending = true;
    for (const part of row.querySelectorAll("button, input")) part.disabled = true;
    if (await onAnswer(value.trim(), { who, asked })) return;
    sending = false;
    for (const part of row.querySelectorAll("button, input")) part.disabled = false;
  }
  function choices(focus) {
    const write = iconButton("pencil", t("ask.write"), writing, { class: "ib box" });
    row.replaceChildren(...(options.length
      ? [...options.map((option, i) => el("button", { type: "button", class: `tb long ${i ? "" : "pri"}`, onclick: () => answer(option) }, option)), write]
      : [el("button", { type: "button", class: "tb pri", onclick: writing }, icon("pencil"), t("ask.write"))]));
    if (focus) row.lastElementChild.focus();
  }
  function writing() {
    const field = el("input", { class: "in", type: "text", "aria-label": t("ask.box"), placeholder: t("ask.box"), autocomplete: "off" });
    const form = el("form", { class: "row grow", onsubmit: (e) => { e.preventDefault(); answer(field.value); }, onkeydown: (e) => {
      if (e.key !== "Escape" || e.isComposing) return;
      e.preventDefault();
      e.stopPropagation();   // closes only the answer, not the list around it
      choices(true);
    } }, field, el("button", { type: "submit", class: "ib go", "aria-label": t("ask.send"), title: t("ask.send") }, icon("arrow-up")), iconButton("x", t("app.cancel"), () => choices(true)));
    row.replaceChildren(form);
    field.focus();
  }
  choices(false);
  return card;
}

async function press(row, send) {
  const buttons = [...row.querySelectorAll("button")];
  for (const button of buttons) button.disabled = true;
  if (!await send()) for (const button of buttons) button.disabled = false;
}

// An agent that works but has shown no sign of life for a long time. draw() keeps the minutes right.
export function silentCard({ who, doing, chat, onAct, onGive, onOpen, ...agent }) {
  const title = el("span");
  const act = (action) => () => press(row, () => onAct(who, action));
  const give = el("button", { type: "button", class: "tb", "aria-haspopup": "menu", "aria-expanded": "false", onclick: () => onGive(who, give) }, t("fail.give"));
  const row = el("div", { class: "row wrap" },
    el("button", { type: "button", class: "tb pri", onclick: act("wait") }, t("job.wait")), el("button", { type: "button", class: "tb", onclick: act("restart") }, t("job.restart")),
    who === "master" ? null : give,   // nobody else can do the master's work
    onOpen ? iconButton("scroll-text", t("fail.open"), onOpen, { class: "ib box" }) : null);
  const card = el("section", { class: "card quiet", "aria-label": t("job.silentCard", { agent: agentName(who) }) + (chat ? `: ${chat.title}` : "") },
    el("h3", {}, icon("message-circle-question-mark"), title),
    chat ? el("a", { class: "where", href: `#/chat/${encodeURIComponent(chat.id)}` }, chat.title) : null,
    el("p", { class: "mute" }, t("job.silentNote"), doing ? el("span", {}, ` ${t("job.lastStep")} `, el("code", {}, doing)) : null), row);
  card.draw = (next) => setText(title, silentText({ who, ...next }));
  card.draw(agent);
  return card;
}

// An agent that stopped or failed while its request is still open. The user decides what happens with its task.
export function jobCard({ who, state, restarted, text, files, task, chat, onAct, onGive, onOpen }) {
  const agent = agentName(who), failed = state === "failed";
  const title = t(failed ? "fail.title" : restarted ? "job.restarted" : "job.stopped", { agent });
  const act = (action) => () => press(row, () => onAct(who, action));
  const give = el("button", { type: "button", class: "tb", "aria-haspopup": "menu", "aria-expanded": "false", onclick: () => onGive(who, give) }, t("fail.give"));
  const row = el("div", { class: "row wrap" },
    el("button", { type: "button", class: "tb pri", onclick: act("resume") }, t(failed ? "fail.retry" : "toast.resume")), give,
    failed ? null : el("button", { type: "button", class: "tb", onclick: act("skip") }, t("job.skip")),
    onOpen ? iconButton("scroll-text", t("fail.open"), onOpen, { class: "ib box" }) : null);
  return el("section", { class: `card ${failed ? "fail" : "halt"}`, "aria-label": title + (chat ? `: ${chat.title}` : "") },
    el("h3", {}, icon(failed ? "triangle-alert" : "circle-stop"), title),
    chat ? el("a", { class: "where", href: `#/chat/${encodeURIComponent(chat.id)}` }, chat.title) : null,
    failed ? markdown(text.replace(/^[a-z][a-z0-9_-]* failed: /, "")) : task ? el("p", { class: "mute" }, task) : null,
    files ? el("p", { class: "mute" }, files.length ? t("job.files", { files: files.join(", ") }) : t("job.noFiles")) : null, row);
}

export function failureCard({ text, chat, onRetry, onOpen }) {
  return el("section", { class: "card fail", "aria-label": t("chat.failed") + (chat ? `: ${chat.title}` : "") },
    el("h3", {}, icon("triangle-alert"), t("chat.failed")),
    chat ? el("b", {}, chat.title) : null,
    markdown(text),
    onRetry ? el("div", { class: "row wrap" }, el("button", { type: "button", class: "tb pri", onclick: async (e) => { const button = e.currentTarget; button.disabled = true; if (!await onRetry()) button.disabled = false; } }, t("fail.retry")), iconButton("scroll-text", t("fail.open"), onOpen, { class: "ib box" })) : null,
    chat ? el("div", { class: "row wrap" }, el("a", { class: "tb", href: `#/chat/${encodeURIComponent(chat.id)}` }, t("dock.open"))) : null);
}
