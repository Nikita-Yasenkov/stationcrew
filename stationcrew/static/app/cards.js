// The cards for things that wait for the user: an agent's question, and work that failed.
import { t, el, icon, iconButton, setText, agentName } from "./util.js";
import { suggest } from "./suggest.js";
import { tagging, sending as toSend } from "./tags.js";
import { dictation, choosing } from "./dictate.js";
import { markdown } from "./markdown.js";
import { silentText, signText, pageText } from "./status.js";
import { NAMES, offerOf } from "./models.js";
import { signInTo, waits } from "./providers.js";

// onAnswer(text, question) returns true once the answer is sent.
export function questionCard({ who, text, options = [], asked, chat, onAnswer, place }) {
  const agent = agentName(who), row = el("div", { class: "row wrap" });
  const card = el("section", { class: "card", "data-who": who, "aria-label": t("ask.title", { agent }) + (chat ? `: ${chat.title}` : "") },
    el("h3", {}, icon("message-circle-question-mark"), el("span", { class: "grow" }, t("ask.title", { agent }))),
    chat ? el("a", { class: "where", href: `#/chat/${encodeURIComponent(chat.id)}` }, chat.title) : null, markdown(text), row);
  let sending = false, spoken = false;
  async function answer(value, files = []) {
    if (sending || !value.trim()) return;
    sending = true;
    const lock = (off) => { for (const part of row.querySelectorAll("button, input")) part.disabled = off; };
    lock(true);
    if (await onAnswer(value.trim(), { who, asked, spoken }, files)) return;
    sending = false;
    lock(false);
  }
  function choices(focus) {
    const write = iconButton("pencil", t("ask.write"), writing, { class: "ib box" });
    const buttons = options.map((option, i) => el("button", { type: "button", class: `tb long ${i ? "" : "pri"}`, onclick: () => answer(option) }, option.replace(/`|\*\*/g, "")));
    let picked = -1;
    const mic = options.length ? choosing({ options, node: row, send: () => answer(options[picked]), pick(i) {
      picked = i;
      spoken = i >= 0;
      buttons.forEach((button, at) => { button.classList.toggle("pri", i < 0 ? !at : at === i); if (at === i) button.setAttribute("aria-current", "true"); else button.removeAttribute("aria-current"); });
    } }) : null;
    row.onkeydown = (e) => { mic?.key(e); };   // without the braces, its false would cancel every key
    row.replaceChildren(...(options.length
      ? [...buttons, mic.button, write, mic.line]
      : [el("button", { type: "button", class: "tb pri", onclick: writing }, icon("pencil"), t("ask.write"))]));
    if (focus) row.querySelector("button:last-of-type").focus();
  }
  function writing() {
    let files = [];
    spoken = false;
    row.onkeydown = null;
    const field = el("input", { class: "in", type: "text", "aria-label": t("ask.box"), placeholder: t("ask.box"), autocomplete: "off" });
    const tags = tagging({ field, place, get: () => files, set: (next) => { files = next; }, redraw: () => list.draw() });
    const list = suggest({ field, label: t("tag.suggest"), sources: [tags.source], onUse() {} });
    const mic = dictation({ field, spoken: () => { spoken = true; } });
    field.addEventListener("keydown", (e) => { if (!e.isComposing && !list.key(e)) mic.key(e); });
    const form = el("form", { class: "reply", onsubmit: async (e) => { e.preventDefault(); if (mic.on()) mic.finish(); else if (field.value.trim() && !sending && await tags.ready()) answer(field.value, toSend(files)); }, onkeydown: (e) => {
      if (e.defaultPrevented) return;
      if (e.key !== "Escape" || e.isComposing) return;
      e.preventDefault();
      e.stopPropagation();   // closes only the answer, not the list around it
      close();
    } }, tags.node, el("div", { class: "row" }, tags.clip, field, mic.button, el("button", { type: "submit", class: "ib go", "aria-label": t("ask.send"), title: t("ask.send") }, icon("arrow-up")), iconButton("x", t("app.cancel"), () => close()), tags.input), mic.line, list.list);
    const close = () => { mic.drop(); spoken = false; tags.drop(); choices(true); };
    tags.dropOn(form);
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

// A provider that is signed out, and the agents it pauses. They go on by themselves once the user has signed in.
export function signCard({ provider, who, chat, onSwap, onOpen }) {
  const names = who.map(agentName), note = el("p", { class: "mute", role: "status" });
  const others = Object.keys(NAMES).filter((id) => id !== provider).map((id) => [id, el("button", { type: "button", class: "tb", onclick: () => press(row, () => onSwap(who, id)) }, t("sign.swap", { provider: NAMES[id] }))]);
  const row = el("div", { class: "row wrap" },
    el("button", { type: "button", class: "tb pri", onclick: () => press(row, async () => { await signInTo(provider); card.draw(); return false; }) }, t("sign.in")),
    ...others.map(([, button]) => button),
    onOpen ? iconButton("scroll-text", t("fail.open"), onOpen, { class: "ib box" }) : null);
  const title = signText({ provider });
  const card = el("section", { class: "card", "aria-label": title + (chat ? `: ${chat.title}` : "") },
    el("h3", {}, icon("log-in"), title),
    chat ? el("a", { class: "where", href: `#/chat/${encodeURIComponent(chat.id)}` }, chat.title) : null,
    el("p", {}, names.length > 1 ? t("sign.many", { agents: names.join(", ") }) : t("sign.body", { agent: names[0] })), note, row);
  card.draw = () => { setText(note, waits(provider) ? t("sign.wait") : ""); note.hidden = !waits(provider); for (const [id, button] of others) button.hidden = !offerOf(id)?.available; };
  card.draw();
  return card;
}

// An agent that needs a page the user took over. The page is in the Browser pane, which is closed or shows another one.
export function pageCard({ who, chat, onHand, onShow }) {
  const row = el("div", { class: "row wrap" },
    el("button", { type: "button", class: "tb pri", onclick: () => onShow(who, chat) }, t("web.show")),
    el("button", { type: "button", class: "tb", onclick: () => press(row, () => onHand(who, chat)) }, t("web.hand", { agent: agentName(who) })));
  return el("section", { class: "card", "aria-label": pageText(who) + (chat ? `: ${chat.title}` : "") },
    el("h3", {}, icon("globe"), pageText(who)),
    chat ? el("a", { class: "where", href: `#/chat/${encodeURIComponent(chat.id)}` }, chat.title) : null, row);
}

// An agent that stopped or failed while its request is still open. The user decides what happens with its task.
export function jobCard({ who, state, restarted, flow, text, files, task, chat, onAct, onGive, onOpen }) {
  const agent = agentName(who), failed = state === "failed";
  const title = t(failed ? "fail.title" : restarted ? "job.restarted" : "job.stopped", { agent });
  const act = (action) => () => press(row, () => onAct(who, action));
  const give = el("button", { type: "button", class: "tb", "aria-haspopup": "menu", "aria-expanded": "false", onclick: () => onGive(who, give) }, t("fail.give"));
  const row = el("div", { class: "row wrap" },
    el("button", { type: "button", class: "tb pri", onclick: act("resume") }, t(failed ? "fail.retry" : "toast.resume")), give,
    failed && !flow ? null : el("button", { type: "button", class: "tb", onclick: act("skip") }, t("job.skip")),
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
