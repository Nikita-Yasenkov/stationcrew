// stationcrew as an app of its own: installing it, opening it without the server, and the number on its icon.
import { t, el, MAC } from "./util.js";

const standalone = matchMedia("(display-mode: standalone)");
let offer = null, changed = () => {};   // the browser's own offer to install, which only some browsers make
addEventListener("beforeinstallprompt", (e) => { e.preventDefault(); offer = e; changed(); });
addEventListener("appinstalled", () => { offer = null; changed(); });
// Without it everything works, only not while stationcrew is stopped.
export const keepPage = () => { navigator.serviceWorker?.register("/sw.js").catch((error) => console.warn("The page can't be kept for later.", error)); };

let shown = 0;
export function badge(count) {
  if (count === shown || !navigator.setAppBadge) return;
  shown = count;
  (count ? navigator.setAppBadge(count) : navigator.clearAppBadge()).catch(() => { /* not every system has them */ });
}

// The part of Settings about it.
export function installField() {
  const box = el("div", { class: "f" });
  async function install() {
    const asked = offer;
    offer = null;   // it can be used once
    await asked.prompt();
    await asked.userChoice;
    draw();
  }
  function draw() {
    const agent = navigator.userAgent, how = /Firefox/.test(agent) ? "app.firefox" : /Chrome|Edg/.test(agent) ? "app.chrome" : MAC ? "app.safari" : "app.other";
    box.replaceChildren(el("b", {}, t("app.install")), ...(standalone.matches || navigator.standalone ? [el("p", { class: "mute" }, t("app.isApp"))] : [
      el("p", { class: "mute" }, t("app.installNote")),
      offer ? el("div", {}, el("button", { type: "button", class: "tb", onclick: install }, t("app.installIt"))) : el("p", { class: "mute" }, t(how)),
    ]));
  }
  changed = draw;
  draw();
  return box;
}
