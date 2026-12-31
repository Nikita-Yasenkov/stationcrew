// What a new chat shows before its first message: pick a project, connect a provider, or say what to build.
import { t, el, icon, api, logo, setText, setAttr, AWAY } from "./util.js";
import { lister, nothing } from "./form.js";
import { anyReady } from "./models.js";
import { known, problem, watch, stamp, checkAll, poll, row } from "./providers.js";
import { focusLine } from "./focus.js";

const IDEAS = ["chat.start1", "chat.start2", "chat.start3"], EMPTY = ["chat.new1", "chat.new2"];
const ORDER = ["sign", "ready", "none"];

export function startView({ onChoose, onProject, onPick, onSeed, onProviders, getFocus, setFocus }) {
  const title = el("h1");
  const choose = el("button", { type: "button", class: "tb pri", onclick: onChoose }, icon("folder-open"), t("first.choose"));
  const make = el("button", { type: "button", class: "tb", onclick: () => onProject(make) }, icon("layers"), t("folders.new"));
  // On a narrow screen the top bar has no room for the project.
  const here = el("span", { class: "el" }), pick = el("button", { type: "button", class: "tb which", "aria-haspopup": "menu", "aria-expanded": "false", onclick: () => onPick(pick) }, icon("folder"), here, icon("chevron-down"));
  const places = el("div", { class: "row" }, choose, make), focus = focusLine(getFocus, setFocus);
  const seeds = (keys) => el("div", { class: "row" }, ...keys.map((key) => el("button", { type: "button", class: "tb", onclick: () => onSeed(t(key)) }, t(key))));
  const ideas = seeds(IDEAS), fresh = seeds(EMPTY);
  const heading = el("h2", { class: "part" }, t("first.prov")), rows = el("ul", { "aria-label": t("first.prov") }), show = lister(rows);
  const again = el("div", { class: "row" }, el("button", { type: "button", class: "tb", onclick: checkAll }, icon("refresh-cw"), t("prov.again")), el("button", { type: "button", class: "tb", onclick: onProviders }, t("prov.all")));
  const providers = el("div", { class: "provs" }, heading, rows, again);
  const node = el("section", { class: "start" }, logo("combined", "stationcrew"), title, pick, focus.node, places, ideas, fresh, providers);
  let where = "", name = "", looked = "", emptyIn = "", asked = false;

  async function look(path) {
    looked = path;
    if (AWAY) return;
    // Hidden files, such as git's own, don't make it a project yet.
    const got = await api(`files?${new URLSearchParams({ root: path })}`).catch(() => null);
    if (looked !== path) return;
    emptyIn = got && got.entries.every((entry) => entry.name.startsWith(".")) ? path : "";
    draw();
  }
  function draw() {
    if (node.hidden) return;
    const list = known(), none = list ? list.every((item) => item.state !== "ready") : anyReady() === false;
    const help = !where || none;
    setText(title, !where ? t("first.title") : none ? t("noprov.title") : t("chat.start", { project: name }));
    places.hidden = !!where || AWAY;
    focus.draw(!help);
    setText(here, name);
    setAttr(pick, "aria-label", t("top.project", { project: name }));
    ideas.hidden = help || emptyIn === where;
    fresh.hidden = help || emptyIn !== where;
    providers.hidden = !help || AWAY;
    heading.hidden = !!where;
    if (help) show(list ? stamp() : problem(), () => list ? [...list].sort((a, b) => ORDER.indexOf(a.state) - ORDER.indexOf(b.state)).map(row) : [el("li", {}, nothing(problem() || t("prov.checking")))]);
  }
  watch("start", draw);
  return {
    node,
    again() { looked = ""; },   // a new chat looks at the folder again
    draw(shown, path, label) {
      node.hidden = !shown;
      if (!shown) return;
      where = path || "";
      name = label;
      if (!asked) { asked = true; checkAll(); } else poll();
      if (where && looked !== where) look(where);
      draw();
    },
  };
}
