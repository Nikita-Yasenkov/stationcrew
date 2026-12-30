// Scheduled workers: which there are and what comes next, one worker with its past shifts, and switching it on.
import { t, el, icon, api, setAttr, setText, load as kept, save as keep, AWAY } from "./util.js";
import { action, line, lister, group, nothing, field, area } from "./form.js";
import { workersNow, removedWorkers, rotaNow, loadWorkers, changeWorker, changeNote, workerDetail, startShift, onWorkers } from "./worker-book.js";
import { loadFlows } from "./flow-book.js";
import { act, offText, cardOf, changeWaits, facts, flowSteps, warnings, signs, changeParts, newerLine } from "./worker-card.js";
import { workerForm, placesOf } from "./worker-form.js";
import { checkAll, poll, watch } from "./providers.js";
import { computerPart } from "./computer.js";
import { showStatus } from "./status.js";
import { form as formDialog } from "./dialog.js";
import { toast } from "./toast.js";

const SOME = 20;   // shifts shown at first
const NOTE = 4000;   // characters of a note, as in shifts.py
const KINDS = { works: "run", waits: "ask", done: "ok", failed: "fail", stopped: "stop", cut: "stop", skipped: "skip" };
const marked = (kind) => { const mark = el("span", { role: "img" }); showStatus(mark, kind); return mark; };
// How a shift went, in words.
function wentText(shift) {
  if (shift.state === "skipped") return t({ day: "worker.missed", later: "worker.madeUp", busy: "worker.busy" }[shift.why]);
  if (shift.quiet) return t("worker.quiet");
  return t({ works: "st.run", waits: "st.ask", done: "st.ok", failed: "st.fail", stopped: "st.stop", cut: "worker.cut" }[shift.state]) + (shift.state === "failed" && shift.why ? `: ${shift.why}` : "");
}
const offShort = (one) => !one.fresh && { failed: t("worker.rowFailed"), flow: t("worker.rowFlow") }[one.off] || offText(one);
const needs = (one) => one.waits || one.off === "failed" || changeWaits(one);

// showChat(id) opens a chat, and project() and group() say where the user is now.
export function workersPage({ changed, leave, reload, showChat, project, group: groupNow }) {
  const list = el("div", { class: "page workers" }), about = el("div", { class: "page pad worker", tabindex: -1 }), node = el("div", { class: "fill" }, list), show = lister(list), showOne = lister(about);
  const computer = AWAY ? null : computerPart(), offer = AWAY ? null : computerPart();   // below the list, and once on the page of a worker that is on
  const unfolded = new Set();   // the pictures of flows that the user opened, "now" or "change"
  let open = "", detail = null, form = null, all = false;   // open: the id of the worker on screen. all: show every past shift

  /* ---------- what can be done ---------- */
  // After it, the page on screen is read again, because only its list came back. Also if it was refused, because the worker has changed.
  const press = (one, what, then) => act(async () => { try { await changeWorker(one.id, what, one.mark); } finally { await refresh(); } then?.(); });
  const switchOn = (one) => press(one, "on", () => toast(t("worker.isOn", { name: one.name })));
  // Back on, a change that waits would count too, and nobody looked at it. So then there is no undo.
  const switchOff = (one) => press(one, "off", () => toast(t("worker.nowOff", { name: one.name }), AWAY || one.changed || !one.on ? undefined : () => switchOn(one)));
  const start = (one, draft) => act(async () => { try { showChat(await startShift(one.id, draft, one.mark)); } catch (error) { refresh().catch(() => {}); throw error; } });
  const remove = (one) => act(async () => { await changeWorker(one.id, "remove"); if (open === one.id) close(); toast(t("toast.deleted", { name: one.name }), () => restore(one)); });
  const restore = (one) => act(() => changeWorker(one.id, "restore"));
  // flowId: for a new one, the flow it is for.
  async function edit(id = "", flowId = "") {
    const got = await act(() => Promise.all([api("folders"), id ? workerDetail(id) : null, loadFlows(), workersNow() ? null : loadWorkers()]));
    if (!got) return;
    const [folders, worker] = got;
    form = workerForm({ old: worker && (worker.draft || worker.live), id, on: worker?.on, waiting: !!worker && changeWaits(worker), flowId, places: placesOf(folders), here: { project: project(), group: groupNow() }, onSaved: (saved) => {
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
  // A change that somebody else made to a worker that is on, such as the master.
  function changeCard(one) {
    const button = (label, run, main) => el("button", { type: "button", class: `tb ${main ? "pri" : ""}`, "data-key": `change ${label}`, onclick: run }, t(label));
    return el("section", { class: "card", "aria-label": t("worker.change") }, el("h3", {}, icon("message-circle-question-mark"), t("worker.change")), ...changeParts(one, unfolded).filter(Boolean),
      AWAY ? null : el("div", { class: "row wrap" }, button("worker.take", () => switchOn(one), true), button("worker.try", () => start(one, true)), button("worker.drop", () => press(one, "drop"))));
  }
  // Offered when the first worker is on and nothing else about it needs the user. Afterwards both are below the list, and in the settings.
  const OFFERED = "workersOffer", offered = (one) => !!offer && one.on && !changeWaits(one) && !kept(OFFERED);
  const offerCard = () => { offer.load().catch(() => {}); return el("section", { class: "card made", "aria-label": t("computer.offer") }, el("h3", {}, icon("calendar-clock"), t("computer.offer")), offer.node,
    el("div", { class: "row" }, el("button", { type: "button", class: "tb", "data-key": "offered", onclick: () => { keep(OFFERED, true); drawOne(); about.focus(); } }, t("computer.done")))); };
  /* ---------- the note for its next shift ---------- */
  function noted(worker) { if (open !== worker.id) return; detail = worker; draw(); }
  // The button that was pressed is gone when the page was drawn again. Then the keyboard goes to the one that took its place.
  const backToNote = () => { if (document.activeElement === document.body) about.querySelector("[data-key^='worker.note']")?.focus(); };
  async function writeNote(one) {
    const { text } = one.note, box = area(text, { rows: 10, maxlength: NOTE, autofocus: true });
    const saved = await formDialog({ title: t("worker.note"), body: [field(t("worker.noteText"), box, t("worker.noteHelp"))], yes: t("file.save"), save: async () => noted(await changeNote(one.id, box.value, text)) });
    backToNote();
    if (saved) toast(t("toast.saved"));
  }
  const clearNote = (one) => act(async () => {
    const { text } = one.note;
    try { noted(await changeNote(one.id, "", text)); } catch (error) { refresh().catch(() => {}); throw error; }
    backToNote();
    toast(t("worker.noteCleared"), () => act(async () => noted(await changeNote(one.id, text, ""))));
  });
  function noteParts(one) {
    const { text, from } = one.note, button = (label, run) => el("button", { type: "button", class: "tb", "data-key": label, onclick: run }, t(label));
    if (AWAY && !text) return [];
    return [
      group(t("worker.note")),
      text ? el("div", { class: "left-note", tabindex: 0, role: "region", "aria-label": t("worker.note") }, text) : null,
      el("p", { class: "mute" }, !text ? t("worker.noNote") : from ? t("worker.noteFrom", { at: from }) : t("worker.noteYours")),
      AWAY ? null : one.shifts.some((shift) => !shift.over) ? el("p", { class: "mute" }, t("worker.noteLater"))
        : el("div", { class: "row wrap" }, button(text ? "worker.noteChange" : "worker.noteWrite", () => writeNote(one)), text ? button("worker.noteClear", () => clearNote(one)) : null),
    ];
  }

  function shiftRow(shift) {
    return line({ id: `${shift.slot} ${shift.at}`, mark: marked(KINDS[shift.state]), name: shift.text, about: [shift.hand ? t("worker.byHand") : "", wentText(shift)].filter(Boolean).join(" · "), open: shift.chat ? () => act(() => showChat(shift.chat)) : null });
  }
  function drawOne() {
    const one = detail, card = cardOf(one), shifts = all ? one.shifts : one.shifts.slice(0, SOME);
    showOne(JSON.stringify([one, all, rotaText(), signs(one), offered(one)]), () => [
      rotaLine(),
      el("p", { class: "row state" }, one.on ? icon("calendar-clock") : icon("power"), el("b", {}, one.on ? t("worker.on") : offText(one)), one.off === "failed" ? el("button", { type: "button", class: "tb small", "data-key": "leave off", onclick: () => press(one, "off") }, t("worker.leaveOff")) : null),
      offered(one) ? offerCard() : null,
      changeWaits(one) ? changeCard(one) : null,
      warnings(card), facts(one, card),
      newerLine(one, (saved) => { if (open !== saved.id) return; detail = saved; draw(); }),
      card.flow ? flowSteps("now", card.flow, unfolded) : null,
      ...noteParts(one),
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
      ...(workers.length && computer ? [group(t("computer.title")), computer.node] : []),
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
    node, title: () => form?.title || (open && (detail?.name || workersNow()?.find((one) => one.id === open)?.name)) || "", actions: buttons, dirty: () => !!form?.dirty(),
    // item: the id of a worker to look at, or {edit: id}, or {flow: id} for a new one with this flow.
    show(item) { if (typeof item === "string") look(item); else edit(item.edit, item.flow); },
    back() { if (form) { form = null; draw(); changed(); } else close(); },
    failed: (text) => { if (!workersNow()) list.replaceChildren(nothing(text)); },
    async load() {
      if (form) return;
      await Promise.all([loadWorkers(), open ? refresh().catch((error) => { if (error instanceof TypeError) throw error; close(); }) : null, open && !AWAY ? loadFlows() : null, open && !AWAY ? poll() : null, (open ? offer : computer)?.load()]);
      draw();
    },
  };
}
