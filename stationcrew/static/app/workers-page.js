// Scheduled workers: which there are and what comes next, one worker with its past shifts, and switching it on.
import { t, el, icon, api, setAttr, setText, agentName, AWAY } from "./util.js";
import { action, line, lister, group, nothing } from "./form.js";
import { workersNow, removedWorkers, rotaNow, loadWorkers, changeWorker, workerDetail, saveWorker, startShift, onWorkers, written } from "./worker-book.js";
import { loadFlows, flowById } from "./flow-book.js";
import { flowPicture } from "./flow-steps.js";
import { joinsText } from "./flow-plan.js";
import { workerForm, placesOf } from "./worker-form.js";
import { known, checkAll, poll, watch, signInTo, waits } from "./providers.js";
import { form as formDialog } from "./dialog.js";
import { showStatus } from "./status.js";
import { toast } from "./toast.js";

const SOME = 20;   // shifts shown at first
const KINDS = { works: "run", waits: "ask", done: "ok", failed: "fail", stopped: "stop", cut: "stop", skipped: "skip" };
const marked = (kind) => { const mark = el("span", { role: "img" }); showStatus(mark, kind); return mark; };
// How a shift went, in words.
function wentText(shift) {
  if (shift.state === "skipped") return t({ day: "worker.missed", later: "worker.madeUp", busy: "worker.busy" }[shift.why]);
  return t({ works: "st.run", waits: "st.ask", done: "st.ok", failed: "st.fail", stopped: "st.stop", cut: "worker.cut" }[shift.state]) + (shift.state === "failed" && shift.why ? `: ${shift.why}` : "");
}
const offText = (one) => one.fresh ? t("worker.neverOn") : { failed: t("worker.offFailed"), over: t("worker.offOver"), flow: t("worker.offFlow") }[one.off] || t("worker.isOff");
const offShort = (one) => !one.fresh && { failed: t("worker.rowFailed"), flow: t("worker.rowFlow") }[one.off] || offText(one);
const needs = (one) => one.waits || one.off === "failed" || (one.changed && one.on);

// showChat(id) opens a chat, and project() and group() say where the user is now.
export function workersPage({ changed, leave, reload, showChat, project, group: groupNow }) {
  const list = el("div", { class: "page workers" }), about = el("div", { class: "page pad worker" }), node = el("div", { class: "fill" }, list), show = lister(list), showOne = lister(about);
  const unfolded = new Set();   // the pictures of flows that the user opened, "now" or "change"
  let open = "", detail = null, form = null, all = false;   // open: the id of the worker on screen. all: show every past shift
  const act = async (work) => { try { return await work(); } catch (error) { toast(error instanceof TypeError ? t("down.title") : error.message); return null; } };

  /* ---------- what can be done ---------- */
  // After it, the page on screen is read again, because only its list came back.
  const press = (one, what, then) => act(async () => { await changeWorker(one.id, what); await refresh(); then?.(); });
  const switchOn = (one) => press(one, "on", () => toast(t("worker.isOn", { name: one.name })));
  // Back on, a change that waits would count too, and nobody looked at it. So then there is no undo.
  const switchOff = (one) => press(one, "off", () => toast(t("worker.nowOff", { name: one.name }), AWAY || one.changed || !one.on ? undefined : () => switchOn(one)));
  const start = (one, draft) => act(async () => showChat(await startShift(one.id, draft)));
  const remove = (one) => act(async () => { await changeWorker(one.id, "remove"); if (open === one.id) close(); toast(t("toast.deleted", { name: one.name }), () => restore(one)); });
  const restore = (one) => act(() => changeWorker(one.id, "restore"));
  // The user sees the flow before it runs without them.
  async function takeNew(card) {
    const flow = flowById(card.flow.id);
    if (!flow || !await formDialog({ title: t("worker.newerTitle", { name: flow.name }), body: [el("p", { class: "mute" }, t("worker.newerBody")), el("div", { class: "seen", tabindex: 0, role: "region", "aria-label": flow.name }, flowPicture(flow))], yes: t("worker.takeNew") })) return;
    act(async () => { detail = await saveWorker(written(card), card, open, true); draw(); toast(t("toast.saved")); });
  }
  async function edit(id = "") {
    const got = await act(() => Promise.all([api("folders"), id ? workerDetail(id) : null, loadFlows()]));
    if (!got) return;
    const [folders, worker] = got;
    form = workerForm({ old: worker && (worker.draft || worker.live), id, on: worker?.on, places: placesOf(folders), here: { project: project(), group: groupNow() }, onSaved: (saved) => {
      form = null;
      look(saved.id, saved);
      toast(t("toast.saved"));
      loadWorkers().catch(() => {});
    } });
    node.replaceChildren(form.node);
    changed();
    form.first.focus();
  }
  function look(id, found = null) {
    [open, detail, all] = [id, found, false];
    unfolded.clear();
    if (!AWAY) checkAll();
    draw();
    changed();
    if (!found) refresh().catch((error) => { if (open !== id || detail) return; close(); toast(error instanceof TypeError ? t("down.title") : error.message); });
  }
  function close() { open = ""; detail = null; draw(); changed(); }
  async function refresh() {
    const id = open;
    if (!id) return;
    const got = await workerDetail(id);
    if (id !== open) return;
    detail = got;
    draw();
    changed();
  }

  /* ---------- one worker ---------- */
  const fact = (label, value, before) => value ? [el("dt", {}, label), el("dd", {}, value, before ? el("span", { class: "mute" }, t("worker.before", { text: before })) : null)] : [];
  function runsText(card) {
    const more = (card.flow?.parts || []).map((part) => t("flow.needsMore", { n: part.n, thing: part.each })).join("");
    return t(card.date ? card.runs === 1 ? "worker.runOnce" : "worker.runsOnce" : card.runs === 1 ? "worker.run" : "worker.runs", { n: card.runs }) + more + ".";
  }
  const jobText = (card) => card.flow ? t("worker.flow", { name: card.flow.name }) : card.task;
  // before: what counts until now. Then only what a change makes different is shown, with both.
  function facts(one, card, before) {
    const row = (label, text) => {
      const now = text(card), old = before && text(before);
      return before && now === old ? [] : fact(t(label), now || (old ? t("worker.nothing") : ""), old);
    };
    return el("dl", { class: "facts" },
      ...(before ? row("agent.name", (card) => card.name) : []), ...row("worker.job", jobText), ...row("worker.told", (card) => card.flow ? card.task : ""),
      ...row("worker.place", (card) => card.place || t("list.noProject")), ...row("worker.when", (card) => card.schedule),
      ...fact(t(before ? "worker.with" : one.on ? "worker.next" : "worker.would"), card.next.join(" · ")),
      ...row("worker.waitsFor", (card) => card.waits.length ? t("worker.waitsAfter", { steps: card.waits.join(", ") }) : t("worker.waitsNot")),
      ...row("worker.needs", (card) => [runsText(card), card.flow ? joinsText(card.flow) : ""].filter(Boolean).join(" ")));
  }
  const note = (text, mark = "triangle-alert", ...more) => el("li", { class: mark === "triangle-alert" ? "bad" : null }, icon(mark), el("span", { class: "grow" }, text), ...more);
  const signedOut = (card) => AWAY || !card ? [] : (known() || []).filter((item) => card.providers.includes(item.id) && item.state !== "ready");
  // What is missing, and what the user should know before they switch it on.
  function warnings(card) {
    const signed = signedOut(card);
    const notes = [
      card.gone ? note(t("worker.noFolder", { name: card.place })) : null,
      ...(card.flow?.removed || []).map((gone) => note(t("worker.noAgent", { agent: agentName(gone.agent), steps: gone.steps.join(", ") }))),
      ...signed.map((item) => note(t(item.state === "sign" ? "worker.signedOut" : "worker.noProvider", { provider: item.name }), "triangle-alert", waits(item.id) ? el("span", { class: "mute" }, t("sign.wait")) : el("button", { type: "button", class: "tb small", "data-key": `sign ${item.id}`, onclick: () => signInTo(item.id) }, t(item.state === "sign" ? "sign.in" : "prov.install")))),
      card.beside.length ? note(t("worker.beside", { names: card.beside.join(", ") }), "users") : null,
      card.full ? note(t("worker.full"), "settings") : null,
    ].filter(Boolean);
    return notes.length ? el("ul", { class: "notes", "aria-label": t("worker.notes") }, ...notes) : null;
  }
  const steps = (key, flow) => el("details", { open: unfolded.has(key), ontoggle: (e) => { if (e.currentTarget.open) unfolded.add(key); else unfolded.delete(key); } }, el("summary", { "data-key": `steps ${key}` }, t("worker.itsFlow")), flowPicture(flow));
  // A change that somebody else made to a worker that is on, such as the master.
  function changeCard(one) {
    const button = (label, run, main) => el("button", { type: "button", class: `tb ${main ? "pri" : ""}`, "data-key": `change ${label}`, onclick: run }, t(label));
    const newFlow = one.draft.flow && (one.draft.flow.id !== one.live.flow?.id || one.draft.flow.version !== one.live.flow.version);
    return el("section", { class: "card", "aria-label": t("worker.change") }, el("h3", {}, icon("message-circle-question-mark"), t("worker.change")), el("p", {}, t(AWAY ? "worker.changeAway" : "worker.changeBody")),
      facts(one, one.draft, one.live), warnings(one.draft), newFlow ? steps("change", one.draft.flow) : null,
      AWAY ? null : el("div", { class: "row wrap" }, button("worker.take", () => switchOn(one), true), button("worker.try", () => start(one, true)), button("worker.drop", () => press(one, "drop"))));
  }
  function shiftRow(shift) {
    return line({ id: `${shift.slot} ${shift.at}`, mark: marked(KINDS[shift.state]), name: shift.text, about: [shift.hand ? t("worker.byHand") : "", wentText(shift)].filter(Boolean).join(" · "), open: shift.chat ? () => act(() => showChat(shift.chat)) : null });
  }
  function drawOne() {
    const one = detail, card = one.on ? one.live : one.draft || one.live, shifts = all ? one.shifts : one.shifts.slice(0, SOME);
    showOne(JSON.stringify([one, all, rotaText(), [one.live, one.draft].map((form) => signedOut(form).map((item) => [item.id, item.state, waits(item.id)]))]), () => [
      rotaLine(),
      el("p", { class: "row state" }, one.on ? icon("calendar-clock") : icon("power"), el("b", {}, one.on ? t("worker.on") : offText(one)), one.off === "failed" ? el("button", { type: "button", class: "tb small", "data-key": "leave off", onclick: () => press(one, "off") }, t("worker.leaveOff")) : null),
      one.on && one.changed ? changeCard(one) : null,
      warnings(card), facts(one, card),
      one.newer && !AWAY ? el("p", { class: "row wrap newer" }, el("span", {}, t("worker.newer", { name: card.flow.name })), el("button", { type: "button", class: "tb small", "data-key": "newer", onclick: () => takeNew(card) }, t("worker.seeNew"))) : null,
      card.flow ? steps("now", card.flow) : null,
      group(t("worker.shifts"), one.shifts.length || undefined),
      one.shifts.length ? el("ul", { class: "shifts" }, ...shifts.map(shiftRow)) : el("p", { class: "mute" }, t("worker.noShifts")),
      one.shifts.length > shifts.length ? el("button", { type: "button", class: "tb", "data-key": "all", onclick: () => { all = true; drawOne(); } }, t("worker.allShifts", { n: one.shifts.length })) : null,
    ]);
  }

  /* ---------- all workers ---------- */
  function rotaText() {
    const { here, late } = rotaNow();
    return !here ? t("worker.elsewhere") : late ? t("worker.late") : "";
  }
  const rotaLine = () => rotaText() ? el("p", { class: "row rota" }, icon("triangle-alert"), rotaText()) : null;
  function menu(one) {
    return [
      { icon: "arrow-right", label: t(one.fresh ? "worker.try" : "worker.start"), off: AWAY && one.fresh, run: () => start(one, one.fresh) },
      ...(AWAY ? [] : [{ icon: "pencil", label: t("worker.edit"), run: () => edit(one.id) }]),
      ...(one.on ? [{ icon: "power", label: t("worker.turnOff"), run: () => switchOff(one) }] : []),
      ...(AWAY ? [] : ["-", { icon: "trash-2", label: t("worker.delete"), bad: true, run: () => remove(one) }]),
    ];
  }
  function row(one) {
    const { last } = one, state = one.waits ? t("worker.waiting") : !one.on ? offShort(one) : one.changed ? t("worker.change") : { works: t("worker.atWork"), failed: t("worker.lastFailed"), skipped: t("worker.lastSkipped") }[last?.state];
    const mark = one.waits || (one.on && one.changed) ? marked("ask") : one.off === "failed" ? marked("fail") : one.on && last?.state === "works" ? marked("run") : icon("calendar-clock");
    return line({ id: one.id, mark, name: one.name, about: [state, one.on ? t("worker.nextAt", { at: one.next[0] }) : "", one.schedule, one.place].filter(Boolean).join(" · "), open: () => look(one.id), menu: () => menu(one) });
  }
  function drawList() {
    const workers = workersNow(), gone = AWAY ? [] : removedWorkers();
    if (!workers) return;
    const asks = workers.filter(needs), next = workers.filter((one) => one.on && !needs(one)).sort((a, b) => a.due - b.due), off = workers.filter((one) => !one.on && !needs(one));
    const part = (label, some, make = row) => some.length ? [group(t(label), some.length), el("ul", {}, ...some.map(make))] : [];
    show(JSON.stringify([workers, gone, rotaText()]), () => [
      el("p", { class: "mute pad" }, t("worker.page")), workers.length ? rotaLine() : null, workers.length || !AWAY ? null : nothing(t("worker.noneAway")),
      ...part("st.ask", asks), ...part("worker.dueNext", next), ...part("worker.isOff", off),
      ...part("worker.removed", gone, (one) => line({ id: one.id, mark: icon("calendar-clock"), name: one.name, extra: [el("button", { type: "button", class: "tb small", "data-key": `${one.id} back`, onclick: () => restore(one) }, t("agent.restore"))] })),
    ]);
  }
  function draw() {
    if (form) return;
    const now = open && detail ? about : list;
    if (node.firstChild !== now) node.replaceChildren(now);
    if (open && detail) drawOne(); else drawList();
  }
  const stop = onWorkers(() => { if (!node.isConnected && workersNow()) { stop(); return; } draw(); changed(); });
  watch("worker", () => { if (open && detail && !form && node.isConnected) drawOne(); });

  const add = action("plus", t("worker.new"), () => edit(), true), change = action("pencil", t("worker.edit"), () => edit(open)), go = action("arrow-right", t("worker.start"), () => start(detail, !detail.on && !!detail.draft));
  // One button, so that the keyboard stays on it when the worker is on.
  const turn = action("power", t("worker.turnOn"), () => detail.on ? switchOff(detail) : switchOn(detail));
  const named = (button, label) => { setText(button.lastChild, label); setAttr(button, "aria-label", label); setAttr(button, "title", label); };
  function buttons() {
    if (form) return [form.button];
    if (!open) return AWAY ? [] : [add];
    if (!detail) return [];
    named(go, t(detail.on ? "worker.start" : "worker.try"));
    named(turn, t(detail.on ? "worker.turnOff" : "worker.turnOn"));
    turn.classList.toggle("pri", !detail.on);
    if (AWAY) return [...(detail.on || (detail.live && !detail.draft) ? [go] : []), ...(detail.on ? [turn] : [])];
    return [change, go, turn];
  }
  return {
    node, title: () => form?.title || (open && (detail?.name || workersNow()?.find((one) => one.id === open)?.name)) || "", actions: buttons, dirty: () => !!form?.dirty(), show: look,
    back() { if (form) { form = null; draw(); changed(); } else close(); },
    failed: (text) => { if (!workersNow()) list.replaceChildren(nothing(text)); },
    async load() {
      if (form) return;
      await Promise.all([loadWorkers(), open ? refresh().catch((error) => { if (error instanceof TypeError) throw error; close(); }) : null, open && !AWAY ? loadFlows() : null, open && !AWAY ? poll() : null]);
      draw();
    },
  };
}
