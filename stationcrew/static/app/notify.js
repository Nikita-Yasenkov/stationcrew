// Notifications on the user's other devices. The server wakes the device, and sw.js asks what happened and shows it.
import { t, el, icon, api, AWAY, setText } from "./util.js";
import { toast } from "./toast.js";

const able = () => "PushManager" in window && "Notification" in window && "serviceWorker" in navigator;
const apple = () => /iPhone|iPad|iPod/.test(navigator.userAgent) || (/Mac/.test(navigator.platform) && navigator.maxTouchPoints > 1);
const said = (error) => error instanceof TypeError ? t("down.title") : error.message;
const bytes = (key) => Uint8Array.from(atob(key.replace(/-/g, "+").replace(/_/g, "/")), (c) => c.charCodeAt(0));
let on = false, key = "";

const mine = async () => (await navigator.serviceWorker.ready).pushManager.getSubscription();
const keep = async (found) => { ({ on } = await api("push", { endpoint: found.endpoint })); };
async function turnOn() {
  // An iPhone only asks right after a press, so nothing slow comes before this.
  if (await Notification.requestPermission() !== "granted") throw new Error(t("push.denied"));
  const { pushManager } = await navigator.serviceWorker.ready;
  await keep(await pushManager.getSubscription() || await pushManager.subscribe({ userVisibleOnly: true, applicationServerKey: bytes(key) }));
}
async function turnOff() {
  ({ on } = await api("push/off", {}));
  await (await mine())?.unsubscribe();
}

export function bell() {
  const text = el("span", { class: "el" }), button = el("button", { type: "button", class: "tb bell", onclick: open }, icon("bell"), text);
  const draw = () => { setText(text, t(on ? "push.on" : "push.off")); button.classList.toggle("off", !on); };
  async function look() {
    ({ on, key } = await api("push"));
    // The browser still has it, and the server lost it, for example with its settings.
    if (!on && able() && Notification.permission === "granted") { const found = await mine(); if (found) await keep(found); }
    draw();
  }
  function open() {
    const problem = el("p", { class: "bad", role: "alert" }), body = el("div", { class: "flat" }), ways = el("div", { class: "row end" }), close = el("button", { class: "tb" }, t("pane.close"));
    const act = (label, work, main) => el("button", { type: "button", class: `tb ${main ? "pri" : ""}`, onclick: async (e) => {
      const pressed = e.currentTarget;
      pressed.disabled = true;
      setText(problem, "");
      try { await work(); } catch (error) { setText(problem, said(error)); }
      pressed.disabled = false;
      draw();
      show();
    } }, t(label));
    function show() {
      body.replaceChildren(...(
        !able() ? (apple() ? [el("p", {}, t("push.home")), el("ol", { class: "ways" }, ...["push.home1", "push.home2", "push.home3", "push.home4"].map((text) => el("li", {}, t(text))))] : [el("p", {}, t("push.unable"))])
        : on ? [el("p", {}, t("push.onText"))]
        : Notification.permission === "denied" ? [el("p", {}, t("push.denied"))]
        : [el("p", {}, t("push.text")), el("p", { class: "mute" }, t("push.private"))]), problem);
      // All buttons are in one row.
      const focused = ways.contains(document.activeElement);
      ways.replaceChildren(...(!able() || (!on && Notification.permission === "denied") ? [close]
        : on ? [act("push.turnOff", turnOff), el("span", { class: "grow" }), act("push.try", async () => { await api("push/test", {}); toast(t("push.sent")); }), close]
        : [close, act("push.turnOn", turnOn, true)]));
      if (focused) close.focus();
    }
    show();
    const box = el("dialog", { class: "dlg", "aria-labelledby": "dialog-title", onclose: () => { box.remove(); button.focus(); } },
      el("form", { method: "dialog" }, el("h2", { id: "dialog-title", tabindex: -1, autofocus: true }, t("push.title")), body, ways));
    document.body.append(box);
    box.showModal();
  }
  draw();
  look().catch(() => { /* asked again with the next start */ });
  navigator.serviceWorker?.addEventListener("message", ({ data }) => { if (data?.open) location.hash = `#/chat/${data.open}`; });
  return button;
}
