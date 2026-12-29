// The message box: drafts per chat, the / list, model choice, stop and send. It is built once and never redrawn.
import { t, el, icon, iconButton, api, load, save, keys, setAttr } from "./util.js";
import { modelButton, anyReady } from "./models.js";

export function composer({ onSend, onStop, getModel, setModel }) {
  let key = "", busy = false, sending = false, skills = [], skillsFor = "", at = 0, hidden = false;
  const box = el("textarea", { rows: 1, "aria-label": t("chat.box"), placeholder: t("chat.box"), "aria-autocomplete": "list", "aria-controls": "slash", autocomplete: "off" });
  const list = el("div", { class: "pop menu slash", id: "slash", role: "listbox", "aria-label": t("chat.commands"), hidden: true });
  const send = el("button", { type: "submit", class: "ib go", "aria-label": `${t("chat.send")} (Enter)`, title: `${t("chat.send")} (Enter)` }, icon("arrow-up"));
  const stop = iconButton("circle-stop", `${t("chat.stop")} (${keys(".", true)})`, () => { onStop(); box.focus(); }, { class: "ib box", hidden: true });
  const slash = iconButton("square-slash", t("chat.commands"), () => {
    if (!list.hidden) { hidden = true; drawList(); return box.focus(); }
    hidden = false;
    if (!word()) box.setRangeText(/(^|\s)$/.test(box.value.slice(0, box.selectionStart)) ? "/" : " /", box.selectionStart, box.selectionEnd, "end");
    box.focus();
    changed();
  });
  const model = modelButton(getModel, async (choice) => { await setModel(choice); loadSkills(); });
  const form = el("form", { onsubmit: (e) => { e.preventDefault(); submit(); } }, box, el("div", { class: "row tools" }, slash, model.button, el("span", { class: "grow" }), stop, send));
  const node = el("div", { class: "comp" }, list, form);

  const drafts = () => load("drafts") || {};
  function keep(name, text) { const all = drafts(); if (text) all[name] = text; else delete all[name]; save("drafts", all); }
  function grow() { box.style.height = "auto"; box.style.height = Math.min(160, box.scrollHeight) + "px"; box.style.overflowY = box.scrollHeight > 160 ? "auto" : "hidden"; }
  function ready() { send.disabled = sending || !box.value.trim() || box.disabled; }

  /* the / list: skills the master's provider has */
  async function loadSkills() {
    const runtime = model.runtime();
    if (runtime === skillsFor) return;
    skillsFor = runtime;
    try { const found = (await api(`skills?runtime=${runtime}`)).skills; if (runtime === skillsFor) { skills = found; drawList(); } } catch { skillsFor = ""; }
  }
  const word = () => box.value.slice(0, box.selectionStart).match(/(^|\s)\/([^\s/]*)$/);
  const matches = () => { const found = word(); return found && !hidden ? skills.filter((skill) => skill.name.toLowerCase().includes(found[2].toLowerCase())) : []; };
  function drawList() {
    const found = document.activeElement === box ? matches() : [];
    at = found.length ? (at + found.length) % found.length : 0;
    list.hidden = !found.length;
    list.replaceChildren(...found.map((skill, i) => el("div", { role: "option", id: `slash-${i}`, "aria-selected": String(i === at), title: skill.description, onpointerdown: (e) => { e.preventDefault(); use(skill.name); } },
      el("b", {}, "/" + skill.name), el("span", { class: "mute el" }, skill.description || ""))));
    if (found.length) { setAttr(box, "aria-activedescendant", `slash-${at}`); list.children[at].scrollIntoView({ block: "nearest" }); } else box.removeAttribute("aria-activedescendant");
  }
  function use(name) {
    const found = word(), end = box.selectionStart;
    box.setRangeText(`/${name} `, end - found[2].length - 1, end, "end");
    changed();
  }
  function changed() { keep(key, box.value); grow(); ready(); drawList(); }

  async function submit() {
    const text = box.value.trim(), from = key;
    if (!text || sending || box.disabled) return;
    sending = true;
    ready();
    const sent = await onSend(text);
    sending = false;
    if (sent) {
      // Keep anything typed while it was being sent.
      const now = from === key ? box.value : drafts()[from] || "", rest = now.trim() === text ? "" : now;
      keep(from, rest);
      if (from === key) { box.value = rest; grow(); }
    }
    ready();
  }
  box.addEventListener("input", () => { hidden = false; at = 0; changed(); });
  box.addEventListener("blur", drawList);
  box.addEventListener("click", drawList);
  box.addEventListener("keydown", (e) => {
    if (e.isComposing) return;
    if (!list.hidden) {
      if (e.key === "ArrowDown" || e.key === "ArrowUp") { e.preventDefault(); at += e.key === "ArrowDown" ? 1 : -1; return drawList(); }
      if (e.key === "Enter" || e.key === "Tab") { e.preventDefault(); return use(matches()[at].name); }
      if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); hidden = true; return drawList(); }
    }
    if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); submit(); }
  });

  return {
    node,
    // On a phone this opens the keyboard, so there only when the user asked for it.
    focus(asked) { if (asked || matchMedia("(hover: hover)").matches) box.focus(); },
    // A new chat keeps its draft under "new".
    open(name) {
      if (name === key) return;
      key = name;
      box.value = drafts()[name] || "";
      hidden = true;
      grow(); ready(); drawList(); model.draw();
    },
    seed(text) { box.value = text; box.focus(); changed(); },
    forget(name) { keep(name, ""); },
    draw(working) {
      const none = anyReady() === false;
      if (busy !== working) { busy = working; stop.hidden = !working; }
      if (box.disabled !== none) { box.disabled = none; box.placeholder = t(none ? "chat.boxOff" : "chat.box"); ready(); }
      model.draw();
      loadSkills();
    },
  };
}
