// The work side: up to two panes with tabs. Each chat has its own arrangement.
import { t, el, icon, iconButton, setText, setAttr, arrange, agentName, load, save } from "./util.js";
import { openMenu } from "./menu.js";
import { layoutOf, setLayout } from "./views.js";
import { crewView } from "./crew.js";
import { runView } from "./run-view.js";
import { toast } from "./toast.js";

const kindOf = (tab) => tab.split(":")[0], restOf = (tab) => tab.slice(kindOf(tab).length + 1);
const infoOf = (tab) => kindOf(tab) === "run" ? { icon: "scroll-text", label: agentName(restOf(tab)) } : { icon: "activity", label: t("top.crew") };

// A line that resizes what is beside it: dragged, or moved with the arrow keys.
export function grip({ vertical, label, key, normal, limits, apply }) {
  let wanted = load(key) || normal;
  const node = el("div", { class: `grip ${vertical ? "v" : "h"}`, role: "separator", tabindex: 0, "aria-label": label, title: label, "aria-orientation": vertical ? "vertical" : "horizontal" });
  function place() {
    const [least, most] = limits(), now = Math.round(Math.max(least, Math.min(wanted, most)));
    apply(now);
    for (const [name, value] of [["now", now], ["min", least], ["max", Math.round(Math.max(least, most))]]) setAttr(node, "aria-value" + name, value);
    return now;
  }
  const move = (value) => { wanted = value; wanted = place(); };
  node.addEventListener("pointerdown", (e) => {
    if (e.button) return;
    e.preventDefault();
    node.focus();
    node.setPointerCapture(e.pointerId);
    const start = vertical ? e.clientX : e.clientY, size = place();
    const drag = (m) => move(size + ((vertical ? m.clientX : m.clientY) - start) * (vertical ? 1 : -1));
    const end = () => { node.removeEventListener("pointermove", drag); save(key, wanted); };
    node.addEventListener("pointermove", drag);
    node.addEventListener("lostpointercapture", end, { once: true });
  });
  node.addEventListener("keydown", (e) => {
    const step = (vertical ? { ArrowLeft: -20, ArrowRight: 20 } : { ArrowUp: 20, ArrowDown: -20 })[e.key];
    if (!step) return;
    e.preventDefault();
    move(place() + step);
    save(key, wanted);
  });
  return { node, place };
}

export function workArea({ narrow, onChange, onEmpty, onStop }) {
  let id = "", layout = { wide: false, panes: [] }, context = null, views = new Map();
  const node = el("section", { class: "work", "aria-label": t("app.work") });
  const panes = [makePane(0), makePane(1)];
  const lower = grip({ vertical: false, label: t("pane.lower"), key: "paneHeight", normal: 270, limits: () => [120, Math.max(120, node.clientHeight - 200)], apply: (size) => node.style.setProperty("--lower", size + "px") });
  node.append(panes[0].node, lower.node, panes[1].node);

  /* changing the arrangement */
  function change(next, focus) {
    const kept = next.panes.filter((pane) => pane.tabs.length).map((pane) => ({ tabs: pane.tabs, on: Math.max(0, Math.min(pane.on, pane.tabs.length - 1)) }));
    layout = { wide: kept.length > 0 && next.wide, panes: kept };
    setLayout(id, layout);
    onChange();
    if (!kept.length) onEmpty(); else if (focus) panes[Math.min(focus.pane, kept.length - 1)].focus();
  }
  const edit = () => structuredClone(layout);
  const placeOf = (tab) => { for (const [i, pane] of layout.panes.entries()) if (pane.tabs.includes(tab)) return [i, pane.tabs.indexOf(tab)]; return null; };
  function open(tab) {
    const next = edit(), at = placeOf(tab);
    if (at) next.panes[at[0]].on = at[1];
    else { if (!next.panes.length) next.panes.push({ tabs: [], on: 0 }); next.panes[0].on = next.panes[0].tabs.push(tab) - 1; }
    change(next, { pane: at ? at[0] : 0 });
  }
  function close(i, tab) {
    const next = edit(), pane = next.panes[i], j = pane.tabs.indexOf(tab);
    pane.tabs.splice(j, 1);
    if (j < pane.on || pane.on === pane.tabs.length) pane.on -= 1;
    change(next, { pane: i });
  }
  function split(i) {
    const next = edit(), pane = next.panes[i], [tab] = pane.tabs.splice(pane.on, 1);
    next.panes.push({ tabs: [tab], on: 0 });
    change(next, { pane: 1 });
  }
  function join() {
    const next = edit(), tab = next.panes[1].tabs[next.panes[1].on];
    next.panes[0].tabs.push(...next.panes.pop().tabs);
    next.panes[0].on = next.panes[0].tabs.indexOf(tab);
    change(next, { pane: 0 });
  }
  function closePane(i) {
    const before = layout, chat = id, next = edit();
    next.panes.splice(i, 1);
    change(next, { pane: 0 });
    toast(t("toast.pane"), () => { if (id === chat) change(before, { pane: i }); else setLayout(chat, before); });
  }
  function paneMenu(i, button, at) {
    const pane = layout.panes[i], tab = pane.tabs[pane.on];
    openMenu(button, [
      { icon: "x", label: t("pane.closeTab"), run: () => close(i, tab) },
      ...(layout.panes.length < 2 && pane.tabs.length > 1 ? [{ icon: "rows-2", label: t("pane.split"), run: () => split(i) }] : []),
      ...(layout.panes.length > 1 ? [{ icon: "square", label: t("pane.join"), run: join }] : []),
      "-",
      { icon: "x", label: t("pane.closePane"), run: () => closePane(i) },
    ], t("pane.more"), at);
  }

  /* drawing */
  function viewOf(tab) {
    if (!views.has(tab)) views.set(tab, kindOf(tab) === "run" ? runView(restOf(tab)) : crewView({ onOpen: (who) => open(`run:${who}`), onStop }));
    return views.get(tab);
  }
  function makePane(i) {
    const tabs = new Map(), list = el("div", { class: "tabl", role: "tablist", "aria-label": t("app.tabs") });
    const splitButton = iconButton("rows-2", t("pane.split"), () => split(i));
    const wideButton = iconButton("maximize-2", "", () => { change({ ...edit(), wide: !layout.wide }); wideButton.focus(); });
    const more = iconButton("ellipsis", t("pane.more"), () => paneMenu(i, more), { "aria-haspopup": "menu", "aria-expanded": "false" });
    const panel = el("div", { class: "panel", role: "tabpanel" });
    const pane = el("div", { class: `pane ${i ? "two" : ""}` }, el("div", { class: "tabs" }, list, el("div", { class: "acts" }, splitButton, wideButton, more)), panel);
    const select = (tab) => { const next = edit(); next.panes[i].on = next.panes[i].tabs.indexOf(tab); change(next, { pane: i }); };
    function makeTab(tab) {
      const info = infoOf(tab), button = el("button", { type: "button", class: "tab", role: "tab", id: `tab-${i}-${tab}`, title: `${info.label} · ${t("app.thisChat")}`, onclick: () => select(tab) }, icon(info.icon), info.label);
      // Delete does the same from the keyboard, so Tab goes straight to the content.
      const shut = iconButton("x", `${t("pane.close")} ${info.label}`, () => close(i, tab), { class: "ib tx", tabindex: -1 });
      return Object.assign(el("span", { class: "tw", role: "presentation", oncontextmenu: (e) => {
        e.preventDefault();
        select(tab);
        paneMenu(i, more, e.pointerType || e.clientX || e.clientY ? [e.clientX, e.clientY] : undefined);
      }, onauxclick: (e) => { if (e.button === 1) close(i, tab); } }, button, shut), { button });
    }
    list.addEventListener("keydown", (e) => {
      const { tabs: all, on } = layout.panes[i], step = { ArrowLeft: -1, ArrowRight: 1 }[e.key];
      if (e.key === "Delete") { e.preventDefault(); close(i, all[on]); }
      else if (step || e.key === "Home" || e.key === "End") { e.preventDefault(); select(all[e.key === "Home" ? 0 : e.key === "End" ? all.length - 1 : (on + step + all.length) % all.length]); }
    });
    return {
      node: pane,
      focus: () => list.querySelector("[aria-selected=true]")?.focus(),
      draw() {
        const state = layout.panes[i];
        pane.hidden = !state;
        if (!state) return;
        for (const tab of tabs.keys()) if (!state.tabs.includes(tab)) tabs.delete(tab);
        arrange(list, state.tabs.map((tab, j) => {
          if (!tabs.has(tab)) tabs.set(tab, makeTab(tab));
          const part = tabs.get(tab), on = j === state.on;
          part.classList.toggle("on", on);
          if (part.button.getAttribute("aria-selected") !== String(on)) { setAttr(part.button, "aria-selected", on); if (on) requestAnimationFrame(() => part.scrollIntoView({ block: "nearest", inline: "nearest" })); }
          setAttr(part.button, "tabindex", on ? 0 : -1);
          return part;
        }));
        splitButton.hidden = layout.panes.length > 1 || state.tabs.length < 2;
        wideButton.hidden = i > 0 || narrow();
        const label = t(layout.wide ? "pane.beside" : "pane.wide");
        for (const name of ["aria-label", "title"]) setAttr(wideButton, name, label);
        if (wideButton.wide !== layout.wide) { wideButton.wide = layout.wide; wideButton.replaceChildren(icon(layout.wide ? "minimize-2" : "maximize-2")); }
        // Views stay in the page while hidden, so they keep their scroll position.
        const parts = state.tabs.map((tab) => viewOf(tab).node);
        parts.forEach((part, j) => { part.hidden = j !== state.on; });
        arrange(panel, parts);
        setAttr(panel, "aria-labelledby", `tab-${i}-${state.tabs[state.on]}`);
        viewOf(state.tabs[state.on]).draw(context);
      },
    };
  }

  return {
    node, open,
    openRun(who, back = 1) { open(`run:${who}`); viewOf(`run:${who}`).show(back); },
    close(tab) { const at = placeOf(tab); if (at) close(at[0], tab); },
    toggleWide() { if (layout.panes.length) change({ ...edit(), wide: !layout.wide }, { pane: 0 }); },
    // Loads the arrangement of a chat, without the tabs of things that no longer exist.
    use(next, exists) {
      if (next !== id) { id = next; views = new Map(); layout = layoutOf(id); }
      if (!layout.panes.some((pane) => pane.tabs.some((tab) => !exists(tab)))) return;
      layout = { ...layout, panes: layout.panes.map((pane) => { const now = pane.tabs[pane.on], tabs = pane.tabs.filter(exists); return { tabs, on: Math.max(0, tabs.indexOf(now)) }; }).filter((pane) => pane.tabs.length) };
      setLayout(id, layout);
    },
    has: () => layout.panes.length > 0,
    wide: () => layout.wide,
    showing: (kind) => layout.panes.some((pane) => kindOf(pane.tabs[pane.on]) === kind),
    areas: () => panes.filter((pane) => !pane.node.hidden && pane.node.offsetParent),
    draw(next) {
      context = next;
      for (const tab of views.keys()) if (!placeOf(tab)) views.delete(tab);
      for (const pane of panes) pane.draw();
      lower.node.hidden = layout.panes.length < 2;
      if (layout.panes.length > 1) lower.place();
    },
  };
}
