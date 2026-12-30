// Messages from another device of the user. Without a connection they wait here and are sent once the computer answers.
// Each has a key, so the server takes it once, however often it arrives.
import { t, el, api, load, save, arrange } from "./util.js";
import { say } from "./say.js";

const SOON = 4000;   // after this, a message on its way is shown as waiting
let items = (load("outbox") || []).map((item) => ({ ...item, waits: true })), going = null, to = { changed() {}, arrived() {}, refused() {} };
const over = new Map(), late = new Map();   // key -> tells whoever sent it: how it ended, and that it takes longer
export const watchOutbox = (handlers) => { to = handlers; };
export const waiting = () => items.filter((item) => item.waits).length;

function keep() { save("outbox", items); to.changed(); }
// how: {got}, {error} or {back: true}. live: somebody still waits for it, such as the card of a question.
function end(item, how) {
  if (!items.includes(item)) return;
  items = items.filter((other) => other !== item);
  const live = over.has(item.key);
  over.get(item.key)?.(how);
  over.delete(item.key);
  late.delete(item.key);
  keep();
  if (item.waits && how.got) to.arrived(item, how.got);
  if (item.waits && !how.got) to.refused(item, how.error, live);
}
function wait(item) {
  if (item.waits || !items.includes(item)) return;
  item.waits = true;
  late.get(item.key)?.();
  late.delete(item.key);
  keep();
  say(t("out.waits"));
}
// One after the other, in the order they were written.
async function work() {
  for (let item; (item = items[0]);) {
    let how;
    try { how = { got: await api(item.path, { ...item.body, key: item.key }) }; } catch (error) {
      if (error instanceof TypeError || error.status === 401) { items.forEach(wait); return; }   // later
      how = { error };
    }
    end(item, how);
  }
}
export const sendWaiting = () => going ||= work().finally(() => { going = null; });

// Resolves to {got} or {error}, or to {waits: true, over} if it takes longer. over then resolves to how it ended.
// more is kept with it, to give the message back if it is not sent.
export function post(chat, path, body, more) {
  const item = { key: crypto.randomUUID(), chat, path, body, ...more };
  const done = new Promise((resolve) => over.set(item.key, resolve)), slow = new Promise((resolve) => late.set(item.key, () => resolve({ waits: true, over: done })));
  items.push(item);
  keep();
  setTimeout(() => wait(item), SOON);
  sendWaiting();
  return Promise.race([done, slow]);
}

// Those of the open chat, right above the message box.
export function outbox() {
  const node = el("ul", { class: "outs", "aria-label": t("out.title") }), rows = new Map();
  const row = (item) => el("li", {}, el("div", { class: "me" }, item.text || item.start?.name || ""), el("p", { class: "mute" }, t("out.waits"), " ", el("button", { type: "button", class: "take", onclick: () => end(item, { back: true }) }, t("out.back"))));
  return { node, draw(chat) {
    const mine = items.filter((item) => item.waits && item.chat === chat);
    for (const key of rows.keys()) if (!mine.some((item) => item.key === key)) rows.delete(key);
    for (const item of mine) if (!rows.has(item.key)) rows.set(item.key, row(item));
    node.hidden = !mine.length;
    arrange(node, mine.map((item) => rows.get(item.key)));
  } };
}
