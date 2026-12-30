// The form for a scheduled worker: what it does, where, and when.
import { t, el, icon, iconButton, setText, leaf } from "./util.js";
import { field, input, area, select, choice, flipField, editor } from "./form.js";
import { flowsNow } from "./flow-book.js";
import { saveWorker, workersNow, written } from "./worker-book.js";

const DAYS = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"], MOST = 24;   // times a day, as in worker_book.py
const dayName = (n, weekday) => new Date(2024, 0, 1 + n).toLocaleDateString("en", { weekday });   // the 1st was a Monday
const two = (n) => String(n).padStart(2, "0");
const today = () => { const now = new Date(); return `${now.getFullYear()}-${two(now.getMonth() + 1)}-${two(now.getDate())}`; };

// The projects as [value, name, {project, group}]. Two folders with the same name show their whole path.
export function placesOf({ projects, folders }) {
  const all = [...projects.map((item) => [`project:${item.id}`, item.name, { project: item.folders[0].path, group: item.id }]), ...folders.filter((item) => item.exists && !item.part).map((item) => [item.path, leaf(item.path), { project: item.path, group: "" }])];
  return all.map(([key, name, place]) => [key, !place.group && all.some((other) => other[0] !== key && other[1] === name) ? place.project : name, place]);
}

// The times of a day, each in a field of its own.
function timesField(times) {
  const list = el("div", { class: "row wrap hours" }), node = el("div", { class: "f", role: "group", "aria-label": t("worker.at") }, el("b", { "aria-hidden": "true" }, t("worker.at")), list);
  const more = el("button", { type: "button", class: "tb", onclick: () => { const last = add("").querySelector("input"); draw(); last.focus(); } }, icon("plus"), t("worker.addTime"));
  function add(value) {
    const one = el("div", { class: "row hour" }, input({ type: "time", required: true, value }), iconButton("x", t("worker.dropTime"), () => {
      const next = (one.nextElementSibling || one.previousElementSibling).querySelector("input");
      one.remove();
      draw();
      next.focus();
    }));
    list.insertBefore(one, more);
    return one;
  }
  function draw() {
    const all = [...list.querySelectorAll(".hour")];
    all.forEach((one, i) => { one.firstChild.setAttribute("aria-label", t("worker.nth", { n: i + 1 })); one.lastChild.hidden = all.length < 2; });
    more.hidden = all.length >= MOST;
  }
  list.append(more);
  times.forEach(add);
  draw();
  return { node, get: () => [...new Set([...list.querySelectorAll("input")].map((one) => one.value).filter(Boolean))].sort() };
}

// A name that no worker has yet.
function freeName(name) {
  const taken = new Set((workersNow() || []).map((one) => one.name.toLowerCase()));
  let free = name;
  for (let n = 2; taken.has(free.toLowerCase()); n += 1) free = `${name.slice(0, 54)} (${n})`;
  return free;
}

// old: the worker's card, see _card in shifts.py. Without one, a new worker, for the flow with the id flowId if there is one. on: it is
// on, and waiting: with a change that the user hasn't accepted. onSaved(worker) gets it as it is now.
export function workerForm({ old, id = "", on = false, waiting = false, flowId = "", places, here, onSaved }) {
  const first = flowsNow().find((one) => one.id === flowId), name = input({ value: old?.name || (first ? freeName(first.name) : ""), required: true, maxlength: 60 });
  // A flow that was deleted since is still there for this worker, because it has a copy.
  const flows = flowsNow().map((flow) => [flow.id, flow.name]), lost = old?.flow && !flows.some(([key]) => key === old.flow.id);
  const flow = select([["", t("worker.noFlow")], ...flows, ...(lost ? [[old.flow.id, t("worker.lostFlow", { name: old.flow.name })]] : [])], old?.flow?.id || first?.id || "", { onchange: draw });
  const chosen = () => flowsNow().find((one) => one.id === flow.value) || (old?.flow?.id === flow.value ? old.flow : null);
  const task = area(old?.task || "", { rows: 5, maxlength: 20000, placeholder: t("worker.taskBox") }), told = field("", task, " "), [label, , note] = told.children;
  // A project that is gone stays in the list while the worker still names it.
  const now = old ? { project: old.project, group: old.group } : here, key = now.group ? `project:${now.group}` : now.project || "";
  const rows = key && !places.some(([one]) => one === key) ? old ? [...places, [key, old.place, now]] : places : places;
  const place = select([["", t("list.noProject")], ...rows.map(([one, text]) => [one, text])], rows.some(([one]) => one === key) ? key : "");
  let once = !!old?.date;
  const days = el("div", { class: "f", role: "group", "aria-label": t("worker.days") }, el("b", { "aria-hidden": "true" }, t("worker.days")), el("div", { class: "row wrap ticks-row" },
    ...DAYS.map((day, n) => el("label", { class: "row", title: dayName(n, "long") }, el("input", { type: "checkbox", value: day, checked: old?.days.length ? old.days.includes(day) : n < 5, "aria-label": dayName(n, "long") }), dayName(n, "short")))));
  const date = input({ type: "date", min: today(), value: old?.date || today() }), day = field(t("worker.date"), date);
  const often = choice(t("worker.often"), [["", "refresh-cw", t("worker.weekly")], ["once", "calendar-clock", t("worker.once")]], once ? "once" : "", (pick) => { once = !!pick; draw(); });
  const times = timesField(old?.times || ["08:00"]);
  let tell = old?.tell || "always";
  function draw() {
    const one = chosen();
    task.required = !one || !!one.ask;
    setText(label, t(one ? "worker.told" : "worker.task"));
    setText(note, !one ? t("worker.taskNote") : one.ask ? t("worker.askNote", { ask: one.ask }) : t("worker.toldNote"));
    task.placeholder = one ? "" : t("worker.taskBox");
    days.hidden = once;
    day.hidden = date.disabled = !once;
  }
  draw();
  const values = () => ({
    name: name.value.trim(), flow: chosen(), task: task.value.trim(), times: times.get(), date: once ? date.value : "",
    days: once ? [] : [...days.querySelectorAll("input:checked")].map((one) => one.value), tell,
  });
  return { title: old?.name || t("worker.new"), first: name, ...editor([
    on ? el("p", { class: "mute" }, [t("worker.counts"), waiting ? t("worker.withChange") : ""].filter(Boolean).join(" ")) : null, field(t("agent.name"), name), field(t("worker.does"), flow), told, field(t("worker.place"), place, t("worker.placeNote")),
    el("div", { class: "f" }, el("b", { "aria-hidden": "true" }, t("worker.often")), often), days, day, times.node,
    flipField(t("worker.onlyNews"), t("worker.onlyNewsNote"), tell === "news", (on) => { tell = on ? "news" : "always"; }),
  ], { isNew: !old, values: () => [written(values()), place.value], save: async () => {
    const all = values();
    if (!once && !all.days.length) throw new Error(t("worker.pickDay"));
    if (all.flow?.project && !place.value) throw new Error(t("flow.noProject") + ".");
    if (once && new Date(`${all.date}T${all.times.at(-1)}`) <= new Date()) throw new Error(t("worker.past"));
    onSaved(await saveWorker(written(all), rows.find(([one]) => one === place.value)?.[2] || {}, { id, seen: old?.mark }));
  } }) };
}
