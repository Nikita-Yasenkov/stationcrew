// The message box: drafts per chat, the lists at / and @, model choice, stop and send. It is built once and never redrawn.
import { t, el, icon, iconButton, api, keys, AWAY } from "./util.js";
import { draftOf, setDraft, tagsOf, setTags, setFlow } from "./views.js";
import { suggest } from "./suggest.js";
import { tagging, sending as toSend } from "./tags.js";
import { modelButton, anyReady } from "./models.js";
import { focusButton } from "./focus.js";
import { dictation } from "./dictate.js";
import { flowPick } from "./flow-pick.js";

export function composer({ onSend, onStop, onFlows, getModel, setModel, getTeam, getFocus, setFocus, place }) {
  const said = new Set();   // the messages that were at least partly spoken
  let key = "", busy = false, sending = false, skills = [], skillsFor = "", skillsAsked = 0, skillsLoading = false, skillsAgain = false, looked = "";
  const box = el("textarea", { rows: 1, "aria-label": t("chat.box"), placeholder: t("chat.box"), autocomplete: "off" });
  const tags = tagging({ field: box, place, whose: () => key, get: (id = key) => tagsOf(id), set: (next, id = key) => setTags(id, next), redraw: () => list.draw() });
  const list = suggest({ field: box, id: "slash", label: t("tag.suggest"), onUse: changed, sources: [{
    sign: "/",
    opened: () => loadSkills(true),   // a skill can have been added on disk since
    find: /(?:^|\s)\/([^\s/]*)$/,
    items: (query) => skills.filter((skill) => skill.name.toLowerCase().includes(query.toLowerCase())).map((skill) => ({ text: "/" + skill.name, title: skill.description, parts: () => [el("b", {}, "/" + skill.name), el("span", { class: "mute el" }, skill.description || "")] })),
  }, tags.source] });
  const mic = dictation({ field: box, whose: () => key, late: (id, words) => { const text = draftOf(id); setDraft(id, text + (/\S$/.test(text) ? " " : "") + words); }, spoken: (id) => said.add(id) });
  const flow = flowPick({ field: box, whose: () => key, place, changed: () => { names(); grow(); ready(); }, onAll: onFlows });
  const send = el("button", { type: "submit", class: "ib go", "aria-label": `${t("chat.send")} (Enter)`, title: `${t("chat.send")} (Enter)` }, icon("arrow-up"));
  const stop = iconButton("circle-stop", `${t("chat.stop")} (${keys(".", true)})`, () => { onStop(); box.focus(); }, { class: "ib box", hidden: true });
  const slash = iconButton("square-slash", t("chat.commands"), () => list.toggle("/"), { class: "ib opt" });
  const tag = el("button", { type: "button", class: "ib opt at", "aria-label": t("tag.add"), title: `${t("tag.add")} (@)`, onclick: () => list.toggle("@") }, "@");
  const model = modelButton(getModel, async (who, choice) => { await setModel(who, choice); loadSkills(); }, getTeam), focus = focusButton(getFocus, setFocus);
  const form = el("form", { onsubmit: (e) => { e.preventDefault(); submit(); } }, flow.node, tags.node, box, mic.line, el("div", { class: "row tools" }, tags.clip, tags.input, slash, tag, flow.button, model.button, focus.button, el("span", { class: "grow" }), mic.button, stop, send));
  const node = el("div", { class: "comp" }, list.list, form);
  tags.dropOn(form);

  let measured = true;
  function grow() {
    measured = !!box.offsetParent;   // hidden, it has no height yet
    box.style.height = "auto";
    if (!measured) return;
    box.style.height = Math.min(160, box.scrollHeight) + "px";
    box.style.overflowY = box.scrollHeight > 160 ? "auto" : "hidden";
  }
  function names() { box.placeholder = box.disabled ? t("chat.boxOff") : flow.asks() || t("chat.box"); }
  function ready() { send.disabled = sending || box.disabled || !(box.value.trim() || flow.bare()); }

  /* the / list: skills the master's provider has, with those in every folder of the chat's project */
  // fresh asks again for the same provider and project. While that answer is on its way, it asks once more after it:
  // the folders may have been read before the skill was added.
  async function loadSkills(fresh = false) {
    const { root, group } = place(), wanted = new URLSearchParams({ runtime: model.runtime(), project: root, group }).toString();
    if (AWAY) return;   // the list at / is not there
    if (wanted === skillsFor && !fresh) return;
    if (wanted === skillsFor && skillsLoading) { skillsAgain = true; return; }
    skillsFor = wanted;
    skillsAgain = false;
    const asked = ++skillsAsked;
    skillsLoading = true;
    try {
      const found = (await api(`skills?${wanted}`)).skills;
      if (asked === skillsAsked) { skills = found; list.draw(); }   // an older answer is stale
    } catch { if (asked === skillsAsked) skillsFor = ""; }
    finally { if (asked === skillsAsked) { skillsLoading = false; if (skillsAgain) loadSkills(true); } }
  }
  // Skills installed from a terminal show up once the user is back.
  addEventListener("focus", () => loadSkills(true));
  document.addEventListener("visibilitychange", () => { if (document.visibilityState === "visible") loadSkills(true); });
  function changed() { if (!box.value.trim()) said.delete(key); setDraft(key, box.value); grow(); ready(); }

  async function submit() {
    if (mic.on()) { mic.finish(); return; }   // the last words are still coming, and nothing is sent unseen
    const text = box.value.trim(), from = key;
    if (!(text || flow.bare()) || sending || box.disabled || !flow.ready()) return;
    sending = true;
    ready();
    let files = [], sent = false;
    if (await tags.ready() && from === key) { files = tagsOf(from); sent = await onSend(text, toSend(files), said.has(from), files, flow.sending()); }
    sending = false;
    if (sent) {
      said.delete(from);
      setFlow(from, null);
      flow.draw();
      names();
      // Keep anything typed while it was being sent.
      const now = from === key ? box.value : draftOf(from), rest = now.trim() === text ? "" : now;
      setDraft(from, rest);
      setTags(from, tagsOf(from).filter((file) => !files.includes(file)));
      tags.draw();
      if (from === key) { box.value = rest; grow(); }
    }
    ready();
  }
  box.addEventListener("input", changed);
  box.addEventListener("keydown", (e) => {
    if (e.isComposing) return;
    if (list.key(e) || mic.key(e)) return;
    if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); submit(); }
  });

  return {
    node,
    // On a phone this opens the keyboard, so there only when the user asked for it. Away from the computer, they tap it.
    focus(asked) { if ((asked && !AWAY) || matchMedia("(hover: hover)").matches) box.focus(); },
    // A new chat keeps its draft under "new".
    open(name) {
      if (name === key) return;
      mic.finish();   // what is still coming goes to the message it was meant for
      key = name;
      box.value = draftOf(name);
      grow(); ready(); list.hide(); tags.draw(); model.draw(); focus.draw(); flow.draw(); names();
    },
    // Another window went on with the same message.
    follow() {
      if (box.value !== draftOf(key)) { box.value = draftOf(key); grow(); ready(); }
      tags.draw();
      flow.draw();
      names();
    },
    tag(item) { tags.add(item); },
    // {id, name} to start this flow with the message, or {make, name} to write or change one.
    flow(choice) { flow.pick(choice.make ? choice : { ...choice, instead: {} }); },
    // A skill was moved or copied.
    skills() { skillsFor = ""; loadSkills(); },
    dictate() { if (box.offsetParent) mic.toggle(); },
    seed(text) { box.value = text; box.focus(); changed(); },
    draw(working) {
      if (!measured && box.offsetParent) grow();
      const none = anyReady() === false;
      if (busy !== working) { busy = working; stop.hidden = !working; }
      if (box.disabled !== none) { box.disabled = none; names(); ready(); }
      flow.button.disabled = none || working;   // one at a time
      flow.draw();
      mic.draw();
      model.draw();
      focus.draw();
      loadSkills();
      const { root, group } = place(), where = JSON.stringify([key, root, group]);
      tag.hidden = !root;
      // A file can be gone since the draft was written, or the chat was moved to another project.
      if (where !== looked) { looked = where; tags.look(); }
    },
  };
}
