// Environment variables for agents and terminals. A value only travels to the server, never back.
import { t, el, icon, api, copy, leaf, setText } from "./util.js";
import { field, input, area, select, action, line, lister, nothing, editor } from "./form.js";
import { NAMES } from "./models.js";
import { ask, form } from "./dialog.js";
import { toast } from "./toast.js";

// The provider itself never gets these, or it would use them instead of the subscription. The server knows the same ones.
const OWN = { ANTHROPIC_: "claude", CLAUDE_: "claude", CODEX_: "codex", CURSOR_: "cursor" };
function ownNote(name) {
  const provider = OWN[Object.keys(OWN).find((start) => name.trim().toUpperCase().startsWith(start))];
  return provider ? t(provider === "claude" ? "var.ownCommands" : "var.ownNone", { provider: NAMES[provider] }) : "";
}

// Hides what is typed. A one-line field would drop the line breaks of a pasted key file, so such a text gets a box of its own.
function secret(label) {
  let now = input({ type: "password", required: true, maxlength: 20000, autocomplete: "new-password", spellcheck: "false", class: "in mono" });
  const node = field(label, now, t("var.help")), told = el("p", { class: "mute", role: "status" });
  node.append(told);
  now.addEventListener("paste", (e) => {
    const text = e.clipboardData.getData("text/plain").replace(/\r\n/g, "\n");
    if (!text.trim().includes("\n")) return;
    e.preventDefault();
    const box = area(text, { rows: 4, required: true, maxlength: 20000, autocomplete: "off", spellcheck: "false", class: "in mono hidden-text", id: now.id, "aria-describedby": now.getAttribute("aria-describedby") });
    now.replaceWith(box);
    now = box;
    const tell = () => setText(told, t("var.lines", { n: box.value.trimEnd().split("\n").length }));
    box.addEventListener("input", tell);
    tell();
    box.focus();
    box.dispatchEvent(new Event("input", { bubbles: true }));
  });
  return { node, value: () => now.value };
}

export function variablesPage({ changed, reload }) {
  const list = el("div", { class: "page" }), node = el("div", { class: "fill" }, list), show = lister(list);
  let all = null, projects = [], open = null;
  const placeName = (place) => projects.find(([key]) => key === place)?.[1] || leaf(place);
  const placesOf = (item) => item.everywhere ? t("var.everywhere") : item.places.map(placeName).join(", ") || t("var.noPlace");
  const usesOf = (item) => item.uses.map((use) => t(use === "agents" ? "var.agents" : "var.terminals")).join(", ") || t("var.nobody");
  const act = async (work) => { try { await work(); } catch (error) { toast(error instanceof TypeError ? t("down.title") : error.message); } await reload(); };
  const tick = (value, label, checked, title) => el("label", { class: "row", title }, el("input", { type: "checkbox", value, checked }), el("span", { class: "el" }, label));
  const ticked = (box) => [...box.querySelectorAll("input:checked")].map((one) => one.value);

  // item: the variable to change. Without one, a new variable.
  function edit(item) {
    const name = input({ required: true, maxlength: 100, pattern: "[A-Za-z_][A-Za-z0-9_]*", title: t("var.nameRule"), spellcheck: "false", autocapitalize: "off", class: "in mono" });
    const value = item ? null : secret(t("var.value"));
    const where = select([["all", t("var.everywhere")], ["some", t("var.chosen")]], !item || item.everywhere ? "all" : "some", { onchange: draw });
    // A project that is gone stays in the list while the variable still names it.
    const rows = [...projects, ...(item?.places || []).filter((place) => !projects.some(([key]) => key === place)).map((place) => [place, leaf(place), place])];
    const places = el("div", { class: "f ticks", role: "group", "aria-label": t("var.projects") }, ...rows.map(([key, label, title]) => tick(key, label, item?.places.includes(key), title)), rows.length ? null : el("p", { class: "mute" }, t("var.noProjects")));
    const who = el("div", { class: "row wrap ticks-row" }, tick("agents", t("var.agents"), !item || item.uses.includes("agents")), tick("terminals", t("var.terminals"), !item || item.uses.includes("terminals")));
    const hide = tick("hide", t("var.hide"), item?.hide ?? true), own = el("p", { class: "mute", role: "status" }, ownNote(item?.name || ""));
    name.addEventListener("input", () => setText(own, ownNote(name.value)));
    const values = () => ({ everywhere: where.value === "all", places: where.value === "all" ? [] : ticked(places), uses: ticked(who), hide: hide.firstChild.checked });
    function draw() { places.hidden = where.value === "all"; }
    draw();
    const box = editor([
      item ? null : field(t("agent.name"), name), own, value?.node, field(t("var.where"), where, t("var.wins")), places,
      el("div", { class: "f", role: "group", "aria-label": t("var.who") }, el("b", { "aria-hidden": "true" }, t("var.who")), who, el("p", { class: "mute" }, t("var.nobodyNote"))),
      el("div", { class: "f" }, hide, el("p", { class: "mute" }, t("var.hideNote", { n: all.shortest }))),
      el("p", { class: "mute" }, t("var.advice")),
    ], { isNew: !item, values: () => [name.value, value?.value(), values()], save: async () => {
      const now = values(), called = item?.name || name.value.trim();
      if (!now.everywhere && !now.places.length) throw new Error(t("var.pickPlace"));
      await api(item ? `variables/${item.id}` : "variables", item ? now : { ...now, name: called, value: value.value() });
      toast(t("toast.varSaved"));
      close();
      reload();
    } });
    open = { title: item?.name || t("var.add"), ...box };
    node.replaceChildren(open.node);
    changed();
    (item ? where : name).focus();
  }
  // Brings in names from a project's .env file. Nothing is read before the user picks a file, and no value comes here.
  function bring() {
    let names = [], asked = 0, touched = false;
    const place = select([["", t("env.pickProject")], ...projects.map(([key, label]) => [key, label])], "", { required: true, onchange: () => findFiles() });
    const file = select([["", t("env.pickFile")]], "", { required: true, disabled: true, onchange: () => look() });
    const told = el("p", { class: "mute", role: "status" }), list = el("div", { class: "f ticks", role: "group", "aria-label": t("env.names") });
    const every = tick("", t("env.all"), true), who = el("div", { class: "row wrap ticks-row" }, tick("agents", t("var.agents"), true), tick("terminals", t("var.terminals"), true));
    const boxes = () => [...list.querySelectorAll("input:not(:disabled)")], rest = el("div", { class: "brought", hidden: true });
    const drawAll = () => { const on = boxes().filter((one) => one.checked).length; every.firstChild.checked = on > 0 && on === boxes().length; every.firstChild.indeterminate = on > 0 && on < boxes().length; every.hidden = boxes().length < 2; };
    every.addEventListener("change", () => { touched = true; for (const one of boxes()) one.checked = every.firstChild.checked; });
    list.addEventListener("change", () => { touched = true; drawAll(); });
    const about = (item) => item.state === "refused" ? item.why : item.state === "empty" ? t("env.empty") : [item.state === "saved" ? t("env.saved") : "", ownNote(item.name), item.hide ? "" : t("env.shown"), item.refers ? t("env.refers") : ""].filter(Boolean).join(" ");
    function row(item, n) {
      const fits = ["new", "saved"].includes(item.state), note = about(item);
      const help = note && el("span", { class: "mute", id: `env-note-${n}` }, note);
      return el("label", { class: "tick" }, el("input", { type: "checkbox", value: item.name, checked: item.state === "new", disabled: !fits, "aria-describedby": help ? help.id : null }), el("span", {}, el("b", { class: "mono path" }, item.name), help));
    }
    function drawNames(wrong) {
      list.replaceChildren(...names.map(row));
      rest.hidden = !names.length;
      setText(told, [names.length ? "" : t("env.noNames"), wrong.length ? t("env.wrong", { lines: wrong.slice(0, 20).join(", ") + (wrong.length > 20 ? " …" : "") }) : ""].filter(Boolean).join(" "));
      drawAll();
    }
    // Each answer belongs to one choice. A late one for an earlier choice is dropped.
    async function request(work) {
      const mine = ++asked;
      names = [];
      touched = false;
      drawNames([]);
      setText(told, "");
      try { const got = await work(); return mine === asked ? got : null; } catch (error) { if (mine === asked) setText(told, error instanceof TypeError ? t("down.title") : error.message); return null; }
    }
    async function findFiles() {
      file.replaceChildren(el("option", { value: "" }, t("env.pickFile")));
      file.disabled = true;
      const got = await request(async () => place.value ? api(`variables/env?place=${encodeURIComponent(place.value)}`) : null);
      if (!got) return;
      file.append(...got.files.map((one) => el("option", { value: one.path }, one.name)));
      file.disabled = !got.files.length;
      if (!got.files.length) setText(told, t("env.none"));
    }
    async function look() {
      const got = await request(async () => file.value ? api("variables/env", { place: place.value, path: file.value }) : null);
      if (got) { names = got.names; drawNames(got.wrong); }
    }
    rest.append(every, list, el("div", { class: "f", role: "group", "aria-label": t("var.who") }, el("b", { "aria-hidden": "true" }, t("var.who")), who), el("p", { class: "mute" }, t("env.stays")), el("p", { class: "mute" }, t("var.advice")));
    const box = editor([field(t("env.project"), place), field(t("env.file"), file), told, rest], { isNew: true, values: () => touched, save: async () => {
      const chosen = ticked(list);
      if (!chosen.length) throw new Error(t("env.pickName"));
      const { saved, failed } = await api("variables/env/save", { place: place.value, path: file.value, names: chosen, uses: ticked(who) });
      reload();
      if (failed.length) { await look(); throw new Error([saved.length ? t("env.some", { names: saved.join(", ") }) : "", ...failed.map((one) => `${one.name}: ${one.why}`)].filter(Boolean).join(" ")); }
      toast(saved.length === 1 ? t("toast.varSaved") : t("toast.varsSaved", { n: saved.length }));
      close();
    } });
    open = { title: t("env.title"), ...box };
    node.replaceChildren(open.node);
    changed();
    if (projects.length === 1) { place.value = projects[0][0]; findFiles(); }
    place.focus();
  }
  function close() { open = null; node.replaceChildren(list); changed(); }
  async function replace(item) {
    const value = secret(t("var.new"));
    const done = form({ title: t("var.replaceTitle", { name: item.name }), body: [value.node], yes: t("file.save") });
    value.node.querySelector("input").focus();
    if (await done) act(async () => { await api(`variables/${item.id}/value`, { value: value.value() }); toast(t("toast.replaced", { name: item.name })); });
  }
  async function remove(item) {
    if (await ask({ title: t("var.deleteTitle", { name: item.name }), body: t("var.deleteText", { places: placesOf(item) }), yes: t("var.delete"), bad: true }) !== null) act(async () => { await api(`variables/${item.id}`, {}, { method: "DELETE" }); toast(t("toast.deleted", { name: item.name })); });
  }
  async function useFile() {
    if (await ask({ title: t("var.useFileTitle"), body: t("var.useFileBody", { path: all.path }), yes: t("var.useFile") }) !== null) act(() => api("variables/file", {}));
  }
  const row = (item) => line({ id: item.id, mark: icon("key-round"), name: item.name, about: [placesOf(item), usesOf(item), item.file ? t("var.inFile") : "", item.missing ? t("var.missing") : ""].filter(Boolean).join(" · "), open: () => edit(item),
    extra: [el("span", { class: "mute mono used", role: "img", "aria-label": t("var.hidden") }, "••••••••")],
    menu: () => [
      { icon: "refresh-ccw-dot", label: t("var.replace"), run: () => replace(item) },
      { icon: "folder", label: t("var.edit"), run: () => edit(item) },
      { icon: "copy", label: t("var.copy"), run: async () => toast(t(await copy(item.name) ? "toast.copied" : "toast.noCopy")) },
      { icon: "trash-2", label: t("var.delete"), bad: true, run: () => remove(item) },
    ] });
  const plus = action("plus", t("var.add"), () => edit(), true), fromFile = action("file", t("env.title"), bring);
  const ready = () => all && (all.store || all.file);
  return {
    node, title: () => open?.title || "", actions: () => open ? [open.button] : ready() ? projects.length ? [fromFile, plus] : [plus] : [], dirty: () => !!open?.dirty(), back: close,
    failed: (text) => { if (!all) list.replaceChildren(nothing(text)); },
    async load() {
      const [got, places] = await Promise.all([api("variables"), api("folders")]);
      all = got;
      projects = [...places.projects.map((item) => [`project:${item.id}`, item.name, item.folders.map((part) => part.path).join("\n")]), ...places.folders.filter((item) => item.exists).map((item) => [item.path, leaf(item.path), item.path])];
      // Two folders can have the same name. Then the whole path tells them apart.
      for (const one of projects) if (projects.some((other) => other !== one && other[1] === one[1]) && one[0] === one[2]) one[1] = one[2];
      show(JSON.stringify([all, projects]), () => [
        ready() && el("p", { class: "mute pad path" }, all.store ? t("var.about", { store: all.store }) : t("var.aboutFile", { path: all.path })), ready() && el("p", { class: "mute pad" }, t("var.when")),
        ready() ? null : el("div", { class: "pad" }, el("b", {}, t("var.noStore")), el("p", { class: "mute" }, t("var.noStoreText")), el("button", { type: "button", class: "tb", onclick: useFile, "data-key": "file" }, t("var.useFile"))),
        all.variables.length ? el("ul", {}, ...all.variables.map(row)) : ready() ? nothing(t("var.none")) : null,
      ]);
    },
  };
}
