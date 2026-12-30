// Shown over everything while stationcrew can't be reached. The page behind it stays as it was, unsaved edits included.
import { t, el, icon, iconButton, copy, logo, setText, MAC, AWAY } from "./util.js";
import { waiting } from "./outbox.js";

const AGAIN = 5;   // seconds between tries
const WINDOWS = /Win/.test(navigator.platform);

export function downScreen({ onTry }) {
  const command = el("code"), copied = el("span", { class: "mute", role: "status" });
  const next = el("span", { class: "mute num" });   // not a live region: a countdown is not read out
  const again = el("button", { type: "button", class: "tb pri", autofocus: true, onclick: () => go() }, t("down.try"));
  const since = el("p"), held = el("p");   // on another device
  const box = el("dialog", { class: "down", "aria-labelledby": "down-title", closedby: "none", oncancel: (e) => e.preventDefault(), onkeydown: (e) => { if (e.key === "Escape") e.preventDefault(); } },
    el("div", {}, logo("combined", "stationcrew"), icon("unplug"), el("h1", { id: "down-title" }, t("down.title")),
      AWAY ? el("div", { class: "f" }, since, el("p", { class: "mute" }, t("away.check")), held) : el("div", { class: "f" }, el("b", {}, t("down.how")),
        el("div", { class: "cmd" }, command, copied, iconButton("copy", t("down.copy"), async () => { setText(copied, t(await copy(command.textContent) ? "toast.copied" : "toast.noCopy")); })),
        el("p", { class: "mute" }, t(WINDOWS ? "down.win" : MAC ? "down.mac" : "down.linux"))),
      el("div", { class: "row" }, again, next),
      AWAY ? null : el("p", { class: "mute" }, t("down.note"))));
  let left = 0, trying = false, timer = 0;
  function draw() {
    again.setAttribute("aria-disabled", String(trying));   // stays focusable
    setText(next, trying ? t("down.connecting") : t("down.again", { n: left }));
  }
  async function go() {
    if (trying) return;
    trying = true;
    draw();
    await onTry();
    trying = false;
    left = AGAIN;
    draw();
  }
  return {
    shown: () => box.open,
    // text: the command that starts it. On another device: when it was last reached.
    show(text) {
      if (box.open) return;
      setText(command, text);
      setText(since, text ? t("away.last", { at: text }) : "");
      setText(held, waiting() ? t(waiting() === 1 ? "out.one" : "out.many", { n: waiting() }) : "");
      setText(copied, "");
      left = AGAIN;
      draw();
      document.body.append(box);
      box.showModal();
      timer = setInterval(() => { if (trying) return; left -= 1; if (left > 0) draw(); else go(); }, 1000);
    },
    // The browser gives the focus back to where it was.
    hide() { if (box.open) { clearInterval(timer); box.close(); box.remove(); } },
  };
}
