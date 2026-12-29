// Settings: the theme, and the list of shortcuts.
import { t, el } from "./util.js";
import { choice } from "./form.js";

const still = (node) => () => ({ node, title: () => "", actions: () => [], dirty: () => false, back() {}, failed() {}, async load() {} });
export function lookPage({ themes }) {
  const { now, options, pick } = themes();
  return still(el("div", { class: "form" }, el("div", { class: "f" }, el("b", { "aria-hidden": "true" }, t("set.theme")), choice(t("set.theme"), options, now, pick)),
    el("div", { class: "f" }, el("b", {}, t("set.old")), el("p", { class: "mute" }, t("set.oldNote")), el("p", {}, el("a", { class: "link", href: "/old" }, t("set.oldOpen"))))))();
}
export const keysPage = ({ keyRows }) => still(el("ul", { class: "page" }, ...keyRows().map(([label, combo]) => el("li", { class: "li slim ink" }, el("span", { class: "grow" }, label), el("kbd", {}, combo)))))();
