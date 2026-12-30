// Team, Connections and Settings. They cover the work side; closing them shows the panes as they were.
import { t, el, icon, iconButton, setText, setAttr, arrange, AWAY } from "./util.js";
import { ask } from "./dialog.js";
import { agentsPage } from "./agents-page.js";
import { skillsPage } from "./skills-page.js";
import { flowsPage } from "./flows-page.js";
import { workersPage } from "./workers-page.js";
import { commandsPage } from "./commands-page.js";
import { memoryPage } from "./memory-page.js";
import { providersPage } from "./providers-page.js";
import { mcpPage } from "./mcp-page.js";
import { variablesPage } from "./variables-page.js";
import { devicesPage } from "./devices-page.js";
import { lookPage, workPage, voicePage, keysPage } from "./settings-page.js";

const WORKERS = ["calendar-clock", "worker.tab", workersPage];
// Integrations and alerts join when they work. On another device there are only the workers, see outside.py.
export const PAGES = AWAY ? { team: { icon: "calendar-clock", label: "worker.tab", tabs: { workers: WORKERS } } } : {
  team: { icon: "users", label: "top.team", tabs: { agents: ["bot", "team.agents", agentsPage], flows: ["split", "flow.tab", flowsPage], workers: WORKERS, skills: ["sparkles", "team.skills", skillsPage], commands: ["square-slash", "chat.commands", commandsPage], memory: ["brain", "team.memory", memoryPage] } },
  conn: { icon: "plug", label: "top.connections", tabs: { prov: ["cpu", "prov.tab", providersPage], mcp: ["server", "mcp.tab", mcpPage], vars: ["key-round", "var.tab", variablesPage] } },
  set: { icon: "settings", label: "top.settings", tabs: { look: ["sun-moon", "set.look", lookPage], work: ["bot", "set.work", workPage], voice: ["mic", "set.voice", voicePage], devices: ["smartphone", "dev.tab", devicesPage], keys: ["keyboard", "set.keys", keysPage] } },
};
const AGAIN = 5000;

// tools: what the pages need from the rest of the app: project(), keyRows(), themes(), and onSkills() after one was moved.
export function manageArea({ onChange, tools }) {
  let area = "", tab = "", page = null, readAt = 0, reading = false, again = false;
  const title = el("h1", { tabindex: -1 }), mark = el("span", { class: "row" }), actions = el("div", { class: "row own" }), tabs = el("div", { class: "sub", role: "tablist" });
  const back = iconButton("arrow-left", t("web.back"), async () => { if (await leave()) { page.back(); draw(); focus(); } });
  const body = el("div", { class: "fill", role: "tabpanel" });
  const node = el("section", { class: "work manage", hidden: true }, el("header", { class: "head" }, back, mark, title, actions, iconButton("x", t("pane.close"), () => close())), tabs, body);

  // Asks before unsaved changes are lost. True when it is fine to go on.
  async function leave() { return !page?.dirty() || await ask({ title: t("agent.leave"), body: t("manage.leaveBody"), yes: t("agent.leaveYes"), bad: true }) !== null; }
  async function read() {
    if (!page) return;
    if (reading) { again = true; return; }
    reading = true;
    readAt = Date.now();
    const now = page;
    try { await now.load(); } catch (error) { if (now === page && !(error instanceof TypeError)) now.failed(error.message); } finally { reading = false; }
    if (now === page) draw();
    if (again || now !== page) { again = false; await read(); }
  }
  // item: what the page should show, see show() in workers-page.js.
  async function open(nextArea, nextTab = Object.keys(PAGES[nextArea].tabs)[0], item = "") {
    if (nextArea === area && nextTab === tab && !page.title()) { if (item) page.show(item); return true; }
    if (!await leave()) return false;
    if (area !== nextArea) tabs.replaceChildren(...Object.entries(PAGES[nextArea].tabs).map(([key, [name, label]]) => el("button", { type: "button", role: "tab", id: `manage-${key}`, onclick: async () => { if (await open(nextArea, key)) focus(); } }, icon(name), t(label))));
    [area, tab] = [nextArea, nextTab];
    page = PAGES[area].tabs[tab][2]({ ...tools, changed: draw, leave, reload: read, go: (tab, item) => open(area, tab, item) });
    body.replaceChildren(page.node);
    if (item) page.show(item);
    onChange();
    draw();
    read();
    return true;
  }
  async function close(force = false) {
    if (!area) return true;
    if (!force && !await leave()) return false;
    area = tab = "";
    page = null;
    body.replaceChildren();
    onChange();
    return true;
  }
  function draw() {
    if (!area) return;
    const detail = page.title(), name = t(PAGES[area].label);
    const closed = !detail && !back.hidden;   // a form or a skill was on screen until now
    setAttr(node, "aria-label", name);
    setText(title, detail || name);
    back.hidden = !detail;
    mark.hidden = !!detail;
    if (mark.area !== area) { mark.area = area; mark.replaceChildren(icon(PAGES[area].icon)); }
    arrange(actions, page.actions());
    tabs.hidden = !!detail || tabs.children.length < 2;
    setAttr(tabs, "aria-label", name);
    for (const button of tabs.children) {
      const on = button.id === `manage-${tab}`;
      setAttr(button, "aria-selected", on);
      setAttr(button, "tabindex", on ? 0 : -1);
    }
    if (detail) { body.removeAttribute("aria-labelledby"); setAttr(body, "aria-label", detail); } else { body.removeAttribute("aria-label"); setAttr(body, "aria-labelledby", `manage-${tab}`); }
    if (closed && document.activeElement === document.body) focus();
  }
  function focus() { if (!area) return; if (tabs.hidden) title.focus(); else { const on = tabs.querySelector("[aria-selected=true]"); on.focus(); on.scrollIntoView({ block: "nearest", inline: "nearest" }); } }
  tabs.addEventListener("keydown", async (e) => {
    const all = Object.keys(PAGES[area].tabs), at = all.indexOf(tab), next = { ArrowLeft: at - 1, ArrowRight: at + 1, Home: 0, End: all.length - 1 }[e.key];
    if (next === undefined) return;
    e.preventDefault();
    if (await open(area, all[(next + all.length) % all.length])) focus();
  });
  addEventListener("beforeunload", (e) => { if (page?.dirty()) e.preventDefault(); });
  return { node, open, close, focus, area: () => area, dirty: () => !!page?.dirty(), tick() { if (area && Date.now() - readAt > AGAIN) read(); } };
}
