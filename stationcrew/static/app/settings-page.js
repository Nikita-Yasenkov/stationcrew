// Settings: the theme, how agents run, and the list of shortcuts.
import { t, el, api, setAttr } from "./util.js";
import { choice, flipField } from "./form.js";
import { toast } from "./toast.js";
import { installField } from "./install.js";

const still = (node) => () => ({ node, title: () => "", actions: () => [], dirty: () => false, back() {}, failed() {}, async load() {} });
export function lookPage({ themes }) {
  const { now, options, pick } = themes();
  return still(el("div", { class: "form" }, el("div", { class: "f" }, el("b", { "aria-hidden": "true" }, t("set.theme")), choice(t("set.theme"), options, now, pick)),
    installField(),
    el("div", { class: "f" }, el("b", {}, t("set.old")), el("p", { class: "mute" }, t("set.oldNote")), el("p", {}, el("a", { class: "link", href: "/old" }, t("set.oldOpen"))))))();
}
export function workPage() {
  const box = el("div", { class: "form" });
  let saving = 0;
  const show = (on) => {
    if (box.firstChild) { if (!saving) setAttr(box.querySelector(".sw"), "aria-checked", String(on)); return; }
    box.replaceChildren(flipField(t("set.revive"), t("set.reviveNote"), on, async (value) => {
      saving += 1;
      let now = !value;
      try { now = (await api("settings/restart_silent", { value })).restart_silent; } catch (error) { toast(error.message); }
      saving -= 1;
      show(now);
    }));
  };
  return { ...still(box)(), failed(message) { if (!box.querySelector(".sw")) box.replaceChildren(); toast(message); }, async load() { show((await api("settings")).restart_silent); } };
}
export const keysPage = ({ keyRows }) => still(el("ul", { class: "page" }, ...keyRows().map(([label, combo]) => el("li", { class: "li slim ink" }, el("span", { class: "grow" }, label), el("kbd", {}, combo)))))();
