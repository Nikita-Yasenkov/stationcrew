// Settings: the theme, how agents run, dictation, and the list of shortcuts.
import { t, el, api, setAttr, setText, keys } from "./util.js";
import { choice, flipField, field, select } from "./form.js";
import { toast } from "./toast.js";
import { installField } from "./install.js";
import { computerPart } from "./computer.js";
import { ask } from "./dialog.js";
import { voice, onVoice, look, install, cancel, remove, turn, problemText, share, mb } from "./voice.js";
import { way, setWay, voices, voiceNow, setVoice, onVoices, read, hush } from "./aloud.js";

const still = (node) => () => ({ node, title: () => "", actions: () => [], dirty: () => false, back() {}, failed() {}, async load() {} });
export function lookPage({ themes }) {
  const { now, options, pick } = themes();
  return still(el("div", { class: "form" }, el("div", { class: "f" }, el("b", { "aria-hidden": "true" }, t("set.theme")), choice(t("set.theme"), options, now, pick)),
    installField()))();
}
export function workPage() {
  const box = el("div", { class: "form" }), about = el("p", { class: "mute", role: "status" });
  const workers = computerPart();
  let saving = 0;
  // Whether the computer may fall asleep.
  const pick = select([["never", t("awake.never")], ["work", t("awake.work")], ["devices", t("awake.devices")]], "", { onchange: async () => {
    try { drawAwake(await api("awake", { mode: pick.value })); } catch (error) { toast(error.message); pick.value = kept; }
  } });
  let kept = "never";
  function drawAwake({ mode, held, problem }) {
    if (document.activeElement !== pick || kept !== mode) pick.value = mode;
    kept = mode;
    setText(about, problem ? t(`awake.${problem}`) : held ? t("awake.now") : "");
    about.classList.toggle("bad", !!problem);
  }
  const show = (on) => {
    if (box.firstChild) { if (!saving) setAttr(box.querySelector(".sw"), "aria-checked", String(on)); return; }
    box.replaceChildren(flipField(t("set.revive"), t("set.reviveNote"), on, async (value) => {
      saving += 1;
      let now = !value;
      try { now = (await api("settings/restart_silent", { value })).restart_silent; } catch (error) { toast(error.message); }
      saving -= 1;
      show(now);
    }), el("div", { class: "f" }, field(t("awake.title"), pick, t("awake.note")), about), el("h2", { class: "part" }, t("computer.workers")), workers.node);
  };
  return { ...still(box)(), failed(message) { if (!box.querySelector(".sw")) box.replaceChildren(); toast(message); }, async load() { const [now, awake] = await Promise.all([api("settings"), api("awake"), workers.load()]); show(now.restart_silent); drawAwake(awake); } };
}
export function voicePage() {
  const box = el("div", { class: "form" }), part = el("div", { class: "f", role: "group", "aria-label": t("voice.download") }), sw = el("div");
  const status = el("p", { class: "mute", role: "status" }), problem = el("p", { class: "bad", role: "alert" }), bar = el("progress", { max: 100, "aria-label": t("voice.download") }), buttons = el("div", { class: "row wrap" });
  part.append(el("b", {}, t("voice.download")), status, bar, problem, buttons);
  const button = (label, run, main) => el("button", { type: "button", class: `tb ${main ? "pri" : ""}`, "data-key": label, onclick: async (e) => { e.currentTarget.disabled = true; await run(); draw(true); } }, t(label));
  let shown = "";
  function draw(again) {
    const now = voice();
    if (!now) return;
    if (!sw.firstChild) sw.append(flipField(t("voice.on"), t("voice.onNote", { keys: keys("Space", true) }), now.on, turn)); else setAttr(sw.querySelector(".sw"), "aria-checked", String(now.on));
    const { state, step } = now, part = share(now);
    setText(status, { unsupported: "", off: t("voice.offNote", { size: mb(now.size) }), loading: t(step === "unpack" ? "voice.unpacking" : "voice.loadingNote", { got: mb(now.got), size: mb(now.size), part }), ready: t("voice.readyNote", { size: mb(now.used) }) }[state]);
    status.hidden = state === "unsupported";
    bar.hidden = state !== "loading";
    if (step === "unpack") bar.removeAttribute("value"); else bar.value = part;
    setText(problem, problemText(now));
    problem.hidden = !problem.textContent;
    const wanted = state + !!now.used;
    if (!again && wanted === shown) return;
    const inside = buttons.contains(document.activeElement);
    shown = wanted;
    const drop = button("voice.remove", async () => { if (await ask({ title: t("voice.removeTitle"), body: t("voice.removeBody", { size: mb(now.used) }), yes: t("voice.remove"), bad: true }) !== null) await remove(); });
    buttons.replaceChildren(...{ unsupported: now.used ? [drop] : [], off: [button("voice.get", install, true), ...(now.used ? [drop] : [])], loading: [button("app.cancel", cancel)], ready: [drop] }[state]);
    if (inside) buttons.firstElementChild?.focus();
  }
  // Reading aloud, which needs no download.
  const reading = el("div", { class: "f" });
  function drawReading() {
    const all = voices(), pick = select(all.map((one) => [one.name, one.name]), voiceNow()?.name, { onchange: () => { setVoice(pick.value); hush(); read(t("aloud.sample")); } });
    reading.replaceChildren(el("b", { "aria-hidden": "true" }, t("aloud.title")), el("p", { class: "mute" }, t(all.length ? "aloud.note" : "aloud.none")), ...(all.length ? [
      choice(t("aloud.title"), [["never", "volume-x", t("aloud.never")], ["spoken", "mic", t("aloud.spoken")], ["always", "volume-2", t("aloud.always")]], way(), setWay),
      field(t("aloud.voice"), pick), el("div", {}, el("button", { type: "button", class: "tb", onclick: () => read(t("aloud.sample")) }, t("aloud.try")))] : []));
  }
  let count = voices().length;
  onVoices(() => { if (voices().length !== count) { count = voices().length; drawReading(); } });
  drawReading();
  const off = onVoice(() => { if (box.isConnected || !shown) draw(); else off(); });
  box.append(sw, part, el("p", { class: "mute" }, t("voice.private")), reading, el("p", { class: "mute" }, t("voice.credit")));
  return { ...still(box)(), async load() { await look(); draw(); } };
}
export const keysPage = ({ keyRows }) => still(el("ul", { class: "page" }, ...keyRows().map(([label, combo]) => el("li", { class: "li slim ink" }, el("span", { class: "grow" }, label), el("kbd", {}, combo)))))();
