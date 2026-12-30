// What a scheduled worker does, and what the user should know before they switch it on: for its own page, and as a card in the
// chat where the master prepared it.
import { t, el, icon, agentName, AWAY } from "./util.js";
import { lister } from "./form.js";
import { changeWorker, workerDetail, saveWorker, startShift, onWorkers, written } from "./worker-book.js";
import { loadFlows, flowById } from "./flow-book.js";
import { flowPicture } from "./flow-steps.js";
import { joinsText } from "./flow-plan.js";
import { known, checkAll, poll, watch, signInTo, waits } from "./providers.js";
import { form as formDialog } from "./dialog.js";
import { toast } from "./toast.js";
import { say } from "./say.js";

const TICK = 5000, AGAIN = 6;   // it is read again at every sixth tick
export const act = async (work) => { try { return await work(); } catch (error) { toast(error instanceof TypeError ? t("down.title") : error.message); return null; } };
export const offText = (one) => one.fresh ? t("worker.neverOn") : { failed: t("worker.offFailed"), over: t("worker.offOver"), flow: t("worker.offFlow") }[one.off] || t("worker.isOff");
export const changeWaits = (one) => one.on && one.changed;
// The worker as it is on screen: what counts now, or what would be switched on.
export const cardOf = (one) => one.on ? one.live : one.draft || one.live;

/* ---------- what it does ---------- */
const fact = (label, value, before) => value ? [el("dt", {}, label), el("dd", {}, value, before ? el("span", { class: "mute" }, t("worker.before", { text: before })) : null)] : [];
function runsText(card) {
  const more = (card.flow?.parts || []).map((part) => t("flow.needsMore", { n: part.n, thing: part.each })).join("");
  return t(card.date ? card.runs === 1 ? "worker.runOnce" : "worker.runsOnce" : card.runs === 1 ? "worker.run" : "worker.runs", { n: card.runs }) + more + ".";
}
const jobText = (card) => card.flow ? t("worker.flow", { name: card.flow.name }) : card.task;
// before: what counts until now. Then only what a change makes different is shown, with both.
export function facts(one, card, before) {
  const row = (label, text) => {
    const now = text(card), old = before && text(before);
    return before && now === old ? [] : fact(t(label), now || (old ? t("worker.nothing") : ""), old);
  };
  return el("dl", { class: "facts" },
    ...(before ? row("agent.name", (card) => card.name) : []), ...row("worker.job", jobText), ...row("worker.told", (card) => card.flow ? card.task : ""),
    ...row("worker.place", (card) => card.place || t("list.noProject")), ...row("worker.when", (card) => card.schedule),
    ...fact(t(before ? "worker.with" : one.on ? "worker.next" : "worker.would"), card.next.join(" · ")),
    ...row("worker.waitsFor", (card) => card.waits.length ? t("worker.waitsAfter", { steps: card.waits.join(", ") }) : t("worker.waitsNot")),
    ...row("worker.tells", (card) => t(card.tell === "news" ? "worker.tellsNews" : "worker.tellsAll")),
    ...row("worker.needs", (card) => [runsText(card), card.flow ? joinsText(card.flow) : ""].filter(Boolean).join(" ")));
}
// The steps of its flow, folded. open: the keys of those that the user has unfolded.
export const flowSteps = (key, flow, open) => el("details", { open: open.has(key), ontoggle: (e) => { if (e.currentTarget.open) open.add(key); else open.delete(key); } }, el("summary", { "data-key": `steps ${key}` }, t("worker.itsFlow")), flowPicture(flow));

/* ---------- what is missing, and what the user should know before they switch it on ---------- */
const note = (text, mark = "triangle-alert", ...more) => el("li", { class: mark === "triangle-alert" ? "bad" : null }, icon(mark), el("span", { class: "grow" }, text), ...more);
const signedOut = (card) => AWAY || !card ? [] : (known() || []).filter((item) => card.providers.includes(item.id) && item.state !== "ready");
// Changes when warnings() would show something else about its providers.
export const signs = (one) => [one.live, one.draft].map((card) => signedOut(card).map((item) => [item.id, item.state, waits(item.id)]));
export function warnings(card) {
  const notes = [
    card.gone ? note(t("worker.noFolder", { name: card.place })) : null,
    ...(card.flow?.removed || []).map((gone) => note(t("worker.noAgent", { agent: agentName(gone.agent), steps: gone.steps.join(", ") }))),
    ...signedOut(card).map((item) => note(t(item.state === "sign" ? "worker.signedOut" : "worker.noProvider", { provider: item.name }), "triangle-alert", waits(item.id) ? el("span", { class: "mute" }, t("sign.wait")) : el("button", { type: "button", class: "tb small", "data-key": `sign ${item.id}`, onclick: () => signInTo(item.id) }, t(item.state === "sign" ? "sign.in" : "prov.install")))),
    card.beside.length ? note(t("worker.beside", { names: card.beside.join(", ") }), "users") : null,
    card.full ? note(t("worker.full"), "settings") : null,
  ].filter(Boolean);
  return notes.length ? el("ul", { class: "notes", "aria-label": t("worker.notes") }, ...notes) : null;
}

/* ---------- a change that waits, and a flow that was changed since ---------- */
// A change that somebody else made to a worker that is on, such as the master.
export function changeParts(one, open) {
  const newFlow = one.draft.flow && (one.draft.flow.id !== one.live.flow?.id || one.draft.flow.version !== one.live.flow.version);
  return [el("p", {}, t(AWAY ? "worker.changeAway" : "worker.changeBody")), facts(one, one.draft, one.live), warnings(one.draft), newFlow ? flowSteps("change", one.draft.flow, open) : null];
}
// While a change waits, that comes first. done(worker) gets it as it is with the flow as it is now.
export function newerLine(one, done) {
  const card = cardOf(one);
  if (!one.newer || AWAY || changeWaits(one)) return null;
  // The user sees the flow before it runs without them.
  const take = () => act(async () => {
    await loadFlows();
    const flow = flowById(card.flow.id);
    if (!flow || !await formDialog({ title: t("worker.newerTitle", { name: flow.name }), body: [el("p", { class: "mute" }, t("worker.newerBody")), el("div", { class: "seen", tabindex: 0, role: "region", "aria-label": flow.name }, flowPicture(flow))], yes: t("worker.takeNew") })) return;
    done(await saveWorker(written(card), card, { id: one.id, seen: one.mark, version: flow.version }));
    toast(t("toast.saved"));
  });
  return el("p", { class: "row wrap newer" }, el("span", {}, t("worker.newer", { name: card.flow.name })), el("button", { type: "button", class: "tb small", "data-key": "newer", onclick: take }, t("worker.seeNew")));
}

/* ---------- the card in a chat ---------- */
// It shows the worker as it is now, not as the master wrote it then. onWorker(id) shows its page, onEdit(id) its form, if there is
// one here, and showChat(id) a shift. grown() runs after the card has changed its size.
export function workerCard({ id, name, onWorker, onEdit, showChat, grown }) {
  const node = el("section", { class: "card made worker-card", "aria-label": name }), show = lister(node), open = new Set();
  let one = null, gone = "", asked = null;
  const read = () => asked ||= workerDetail(id).then((got) => { one = got; gone = ""; }, (error) => { if (!(error instanceof TypeError)) { one = null; gone = error.message; } }).finally(() => { asked = null; draw(); });
  // The button that was pressed is often gone after it, so the keyboard goes to the last one.
  const press = (what, done) => act(async () => {
    const here = node.contains(document.activeElement);
    try { await changeWorker(id, what, one.mark); } finally { await read(); }
    done();
    if (here && !node.contains(document.activeElement)) [...node.querySelectorAll("button")].at(-1)?.focus();
  });
  const button = (label, run, main) => el("button", { type: "button", class: `tb ${main ? "pri" : ""}`, "data-key": label, onclick: run }, t(label));
  const turnOn = () => press("on", () => toast(t("worker.isOn", { name: one.name })));
  const start = () => act(async () => { try { showChat(await startShift(id, true, one.mark)); } catch (error) { read(); throw error; } });
  function buttons() {
    const look = button("worker.look", () => onWorker(id));
    if (AWAY || (one.on && !one.changed)) return [look];
    if (one.on) return [button("worker.take", turnOn, true), button("worker.try", start), button("worker.drop", () => press("drop", () => say(t("worker.dropped")))), look];
    return [button("worker.turnOn", turnOn, true), button("worker.try", start), onEdit ? button("worker.edit", () => onEdit(id)) : null, look].filter(Boolean);
  }
  function draw() {
    if (node.parentNode && !node.isConnected) { stop(); return; }   // the chat was closed
    const waiting = one && changeWaits(one), card = one && cardOf(one);
    show(JSON.stringify(one ? [one.name, one.mark, one.on, one.off, one.newer, one.live, one.draft, signs(one)] : gone), () => [
      el("h3", {}, icon("calendar-clock"), one?.name || name),
      ...(!one ? [gone ? el("p", { class: "mute" }, gone) : null] : [
        el("p", {}, el("b", {}, waiting ? t("worker.change") : one.on ? t("worker.on") : offText(one)), !one.on && AWAY ? ` · ${t("worker.onAway")}` : null),
        ...(waiting ? changeParts(one, open) : [one.on ? null : warnings(card), facts(one, card), newerLine(one, (saved) => { one = saved; draw(); }), card.flow ? flowSteps("now", card.flow, open) : null]),
        el("div", { class: "row wrap" }, ...buttons()),
      ]),
    ]);
    if (one) node.setAttribute("aria-label", one.name);
    grown();
  }
  let ticks = 0;
  const ends = [onWorkers(read), watch(`worker card ${id}`, draw)], timer = setInterval(() => {
    if (!node.isConnected) { stop(); return; }
    if (document.hidden) return;
    if (one && signs(one).flat().some(([, , waiting]) => waiting)) poll();
    if (++ticks % AGAIN === 0) read();
  }, TICK);
  function stop() { clearInterval(timer); for (const end of ends) end(); }
  draw();
  read().then(() => { if (one && !AWAY && (!one.on || one.changed)) checkAll(); });
  return node;
}
