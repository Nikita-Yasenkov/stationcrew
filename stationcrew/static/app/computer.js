// What this computer does so that scheduled workers start on time: stationcrew starts at login, and it stays awake.
import { t, el, iconButton, api, copy, setAttr, setText, MAC } from "./util.js";
import { field, flip, select } from "./form.js";
import { toast } from "./toast.js";

const SYSTEM = /Win/.test(navigator.platform) ? "Win" : MAC ? "Mac" : "Linux";
let count = 0;

export function computerPart() {
  const id = `computer-${++count}`;
  const about = el("p", { class: "mute", id }), blocked = el("p", { class: "bad", role: "status" }), problem = el("p", { class: "bad", role: "status" });
  const command = el("code"), copied = el("span", { class: "mute", role: "status" });
  const byHand = el("div", { class: "cmd" }, command, copied, iconButton("copy", t("down.copy"), async () => { setText(copied, t(await copy(command.textContent) ? "toast.copied" : "toast.noCopy")); }, { "data-key": "copy command" }));
  const sw = flip(t("computer.login"), false, async (on) => {
    saving += 1;
    let now = null;
    try { now = await api("at-login", { on }); } catch (error) { toast(error instanceof TypeError ? t("down.title") : error.message); setAttr(sw, "aria-checked", String(!on)); }
    saving -= 1;
    if (now) drawLogin(now);
  }, { "data-key": "at login", "aria-describedby": id });
  const pick = select([["never", t("computer.asleep")], ["before", t("computer.before")], ["always", t("computer.always")]], "", { "data-key": "awake for workers", onchange: async () => {
    try { drawAwake(await api("awake", { shifts: pick.value })); } catch (error) { toast(error instanceof TypeError ? t("down.title") : error.message); pick.value = kept; }
  } });
  let saving = 0, kept = "never";
  function drawLogin(now) {
    if (saving) return;   // the last press counts
    setAttr(sw, "aria-checked", String(now.on));
    sw.hidden = byHand.hidden = false;
    (now.possible ? byHand : sw).hidden = true;
    setText(about, t(now.possible ? `computer.login${SYSTEM}` : "computer.byHand"));
    setText(command, now.command);
    setText(blocked, now.blocked ? t(SYSTEM === "Win" ? "computer.blockedWin" : "computer.blocked") : "");
    blocked.hidden = !now.blocked;
  }
  function drawAwake(now) {
    if (document.activeElement !== pick || kept !== now.shifts) pick.value = now.shifts;
    kept = now.shifts;
    setText(problem, now.problem && kept !== "never" ? t(`awake.${now.problem}`) : "");
    problem.hidden = !problem.textContent;
  }
  const node = el("div", { class: "computer" },
    el("div", { class: "f" }, el("div", { class: "row" }, el("div", { class: "grow" }, el("b", { "aria-hidden": "true" }, t("computer.login")), about), sw), byHand, blocked),
    el("div", { class: "f" }, field(t("computer.awake"), pick, t("computer.awakeNote")), problem));
  node.hidden = true;
  return { node, async load() {
    const [login, awake] = await Promise.all([api("at-login"), api("awake")]);
    drawLogin(login);
    drawAwake(awake);
    node.hidden = false;
  } };
}
