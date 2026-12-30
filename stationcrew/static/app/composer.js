// The message box: drafts per chat, the lists at / and @, model choice, stop and send. It is built once and never redrawn.
import { t, el, icon, iconButton, api, keys } from "./util.js";
import { draftOf, setDraft, tagsOf, setTags } from "./views.js";
import { suggest } from "./suggest.js";
import { tagging, sending as toSend } from "./tags.js";
import { modelButton, anyReady } from "./models.js";

export function composer({ onSend, onStop, getModel, setModel, getTeam, place }) {
  let key = "", busy = false, sending = false, skills = [], skillsFor = "", looked = "";
  const box = el("textarea", { rows: 1, "aria-label": t("chat.box"), placeholder: t("chat.box"), autocomplete: "off" });
  const tags = tagging({ field: box, place, whose: () => key, get: (id = key) => tagsOf(id), set: (next, id = key) => setTags(id, next), redraw: () => list.draw() });
  const list = suggest({ field: box, id: "slash", label: t("tag.suggest"), onUse: changed, sources: [{
    sign: "/",
    find: /(?:^|\s)\/([^\s/]*)$/,
    items: (query) => skills.filter((skill) => skill.name.toLowerCase().includes(query.toLowerCase())).map((skill) => ({ text: "/" + skill.name, title: skill.description, parts: () => [el("b", {}, "/" + skill.name), el("span", { class: "mute el" }, skill.description || "")] })),
  }, tags.source] });
  const send = el("button", { type: "submit", class: "ib go", "aria-label": `${t("chat.send")} (Enter)`, title: `${t("chat.send")} (Enter)` }, icon("arrow-up"));
  const stop = iconButton("circle-stop", `${t("chat.stop")} (${keys(".", true)})`, () => { onStop(); box.focus(); }, { class: "ib box", hidden: true });
  const slash = iconButton("square-slash", t("chat.commands"), () => list.toggle("/"), { class: "ib opt" });
  const tag = el("button", { type: "button", class: "ib opt at", "aria-label": t("tag.add"), title: `${t("tag.add")} (@)`, onclick: () => list.toggle("@") }, "@");
  const model = modelButton(getModel, async (who, choice) => { await setModel(who, choice); loadSkills(); }, getTeam);
  const form = el("form", { onsubmit: (e) => { e.preventDefault(); submit(); } }, tags.node, box, el("div", { class: "row tools" }, tags.clip, tags.input, slash, tag, model.button, el("span", { class: "grow" }), stop, send));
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
  function ready() { send.disabled = sending || !box.value.trim() || box.disabled; }

  /* the / list: skills the master's provider has */
  async function loadSkills() {
    const runtime = model.runtime();
    if (runtime === skillsFor) return;
    skillsFor = runtime;
    try { const found = (await api(`skills?runtime=${runtime}`)).skills; if (runtime === skillsFor) { skills = found; list.draw(); } } catch { skillsFor = ""; }
  }
  function changed() { setDraft(key, box.value); grow(); ready(); }

  async function submit() {
    const text = box.value.trim(), from = key;
    if (!text || sending || box.disabled) return;
    sending = true;
    ready();
    let files = [], sent = false;
    if (await tags.ready() && from === key) { files = tagsOf(from); sent = await onSend(text, toSend(files)); }
    sending = false;
    if (sent) {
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
    if (list.key(e)) return;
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
      box.value = draftOf(name);
      grow(); ready(); list.hide(); tags.draw(); model.draw();
    },
    // Another window went on with the same message.
    follow() {
      if (box.value !== draftOf(key)) { box.value = draftOf(key); grow(); ready(); }
      tags.draw();
    },
    tag(item) { tags.add(item); },
    seed(text) { box.value = text; box.focus(); changed(); },
    draw(working) {
      if (!measured && box.offsetParent) grow();
      const none = anyReady() === false;
      if (busy !== working) { busy = working; stop.hidden = !working; }
      if (box.disabled !== none) { box.disabled = none; box.placeholder = t(none ? "chat.boxOff" : "chat.box"); ready(); }
      model.draw();
      loadSkills();
      const { root, group } = place(), where = JSON.stringify([key, root, group]);
      tag.hidden = !root;
      // A file can be gone since the draft was written, or the chat was moved to another project.
      if (where !== looked) { looked = where; tags.look(); }
    },
  };
}
