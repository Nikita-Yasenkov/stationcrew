// The window for a project: its name and its folders. A folder that has no project yet becomes one, with its chats.
import { t, el, icon, iconButton, setText, api, leaf } from "./util.js";

// Only Windows paths are compared without case here: on Linux, Web and web are two folders. The server checks again.
const plain = (path) => (/^([a-z]:|\\\\)/i.test(path) ? path.replaceAll("\\", "/").toLowerCase() : path);
const same = (a, b) => plain(a) === plain(b);

// project: {id, name, folders: [{path, note, exists}]}, with an empty id for a new project or a single folder. Resolves to the saved one, to {removed: true}, or to null.
export function foldersDialog(project) {
  return new Promise((resolve) => {
    let folders = project.folders.map((item) => ({ ...item })), saved = null, busy = false;
    const isNew = !project.id && !project.folders.length;
    const name = el("input", { class: "in", type: "text", id: "project-name", value: project.name, maxlength: 80, autocomplete: "off" });
    const nameField = el("div", { class: "f" }, el("label", { for: "project-name" }, t("folders.name")), name);
    const rows = el("ul", { class: "parts", "aria-label": t("folders.title") }), note = el("p", { class: "mute" }), problem = el("p", { class: "bad", role: "alert" }), waits = el("p", { class: "mute", role: "status" });
    const add = el("button", { type: "button", class: "tb", onclick: pick }, icon("plus"), t("folders.add"));
    const yes = el("button", { type: "submit", class: "tb pri" }, t(isNew ? "folders.create" : "file.save"));
    const forget = project.id ? el("button", { type: "button", class: "tb bad", onclick: () => { saved = { removed: true }; box.close(); } }, t("folders.forget")) : "";

    // Each folder keeps its row, so what is typed in it stays.
    function rowOf(item) {
      const label = leaf(item.path), what = el("input", { class: "in", type: "text", value: item.note, maxlength: 200, autocomplete: "off", placeholder: t("folders.what"), "aria-label": t("folders.whatOf", { folder: label }), oninput: () => { item.note = what.value; } });
      const main = el("span", { class: "mute" }, t("folders.main"));
      const make = el("button", { type: "button", class: "tb small", "aria-label": t("folders.makeOf", { folder: label }), onclick: () => { folders = [item, ...folders.filter((other) => other !== item)]; draw(); what.focus(); } }, t("folders.make"));
      const drop = iconButton("x", t("folders.remove", { folder: label }), () => { const at = folders.indexOf(item); folders.splice(at, 1); draw(); const next = (folders[at] || folders[at - 1])?.drop; if (next && !next.hidden) next.focus(); else add.focus(); });
      return Object.assign(item, { main, make, drop, row: el("li", {}, el("div", { class: "row" }, icon("folder"), el("div", { class: "grow" }, el("b", {}, label), el("p", { class: `el ${item.exists === false ? "bad" : "mute"}`, title: item.path }, item.exists === false ? t("folders.gone", { path: item.path }) : item.path)), main, make, drop), what) });
    }
    function draw() {
      const many = folders.length > 1;
      rows.replaceChildren(...folders.map((item, n) => {
        if (!item.row) rowOf(item);
        item.main.hidden = !many || n > 0;
        item.make.hidden = !many || n === 0 || item.exists === false;
        item.drop.hidden = !many && !isNew;
        return item.row;
      }));
      rows.hidden = !folders.length;
      setText(note, t(many ? "folders.access" : folders.length ? "folders.start" : "folders.none"));
      yes.disabled = busy || !folders.length;
      add.disabled = busy;
    }
    async function pick() {
      busy = true;
      setText(problem, "");
      setText(waits, t("project.choosing"));
      draw();
      try {
        const { path } = await api("folders/pick", {});
        if (path && folders.some((item) => same(item.path, path))) setText(problem, t("folders.twice", { folder: leaf(path) }));
        else if (path) folders.push({ path, note: "", exists: true });
      } catch (error) { setText(problem, error instanceof TypeError ? t("down.title") : error.message); }
      busy = false;
      setText(waits, "");
      const added = folders.at(-1), fresh = added && !added.row;
      draw();
      if (fresh) added.row.querySelector("input").focus(); else add.focus();
    }
    async function save(e) {
      e.preventDefault();
      if (busy) return;
      busy = true;
      setText(problem, "");
      draw();
      try {
        saved = (await api("projects", { id: project.id, name: name.value, folders: folders.map(({ path, note: text }) => ({ path, note: text })), start: project.id || isNew ? "" : project.folders[0].path })).project;
        box.close();
      } catch (error) { setText(problem, error instanceof TypeError ? t("down.title") : error.message); }
      busy = false;
      draw();
    }
    const box = el("dialog", { class: "dlg wide", "aria-labelledby": "dialog-title", onclose: () => { box.remove(); resolve(saved); } },
      el("form", { onsubmit: save }, el("h2", { id: "dialog-title" }, t(isNew ? "folders.new" : project.id ? "folders.title" : "folders.make1")), nameField, rows, el("div", {}, add), waits, note, problem,
        el("div", { class: "row end" }, forget, el("span", { class: "grow" }), el("button", { type: "button", class: "tb", onclick: () => box.close() }, t("app.cancel")), yes)));
    draw();
    document.body.append(box);
    box.showModal();
    (isNew ? name : add).focus();
  });
}
