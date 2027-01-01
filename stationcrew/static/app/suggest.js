// The list that opens above a text field while a word starts with a sign, such as / or @.
import { el, setAttr } from "./util.js";

let count = 0;
// sources: {sign, find: finds the word before the cursor, items(query): [{text, title, parts, run}], waiting(query), rest(), opened()}.
// opened runs each time the list starts showing that source, before its items are asked for.
// text takes the place of the word. onUse runs after that.
export function suggest({ field, label, sources, onUse, id = `suggest-${++count}` }) {
  let at = 0, hidden = true, eager = false, items = [], showing = null;
  const list = el("div", { class: "pop menu slash", id, role: "listbox", "aria-label": label, hidden: true });
  for (const [name, value] of Object.entries({ "aria-autocomplete": "list", "aria-controls": id })) field.setAttribute(name, value);

  function now() {
    const before = field.value.slice(0, field.selectionStart);
    for (const source of sources) { const found = before.match(source.find); if (found) return { source, query: found[1] }; }
    return null;
  }
  function draw() {
    const found = document.activeElement === field && !hidden ? now() : null;
    for (const source of sources) if (source !== found?.source) source.rest?.();
    const opened = found && found.source !== showing;
    showing = found?.source || null;
    if (opened) found.source.opened?.();
    items = found ? found.source.items(found.query) : [];
    if (!found) eager = false;
    else if (eager && !found.source.waiting?.(found.query)) { eager = false; if (items.length) return use(items[0]); }
    at = items.length ? (at + items.length) % items.length : 0;
    list.hidden = !items.length;
    list.replaceChildren(...items.map((item, i) => el("div", { role: "option", id: `${id}-${i}`, "aria-selected": String(i === at), title: item.title, onpointerdown: (e) => { e.preventDefault(); use(item); } }, ...item.parts())));
    if (items.length) { setAttr(field, "aria-activedescendant", `${id}-${at}`); list.scrollIntoView({ block: "nearest" }); list.children[at].scrollIntoView({ block: "nearest" }); } else field.removeAttribute("aria-activedescendant");
  }
  function use(item) {
    const found = now(), end = field.selectionStart;
    if (!found) return;
    field.setRangeText(item.text + " ", end - found.query.length - 1, end, "end");
    item.run?.();
    onUse();
    draw();
  }
  field.addEventListener("input", () => { hidden = false; eager = false; at = 0; draw(); });
  field.addEventListener("blur", draw);
  field.addEventListener("click", draw);
  return {
    list,
    draw,
    hide() { hidden = true; draw(); },
    // For a button: writes the sign, or closes the list.
    toggle(sign) {
      const found = now();
      if (!list.hidden && found?.source.sign === sign) { hidden = true; field.focus(); return draw(); }
      if (found?.source.sign !== sign) field.setRangeText(/(^|\s)$/.test(field.value.slice(0, field.selectionStart)) ? sign : " " + sign, field.selectionStart, field.selectionEnd, "end");
      hidden = false;
      at = 0;
      field.focus();
      onUse();
      draw();
    },
    // True when the key was for the list.
    key(e) {
      if (list.hidden) {
        // The list is still on its way. Enter means its first entry, not to send half a name.
        const found = e.key === "Enter" && !e.shiftKey && !hidden && now();
        if (!found || !found.source.waiting?.(found.query)) return false;
        eager = true;
      } else if (e.key === "ArrowDown" || e.key === "ArrowUp") { at += e.key === "ArrowDown" ? 1 : -1; draw(); }
      else if (e.key === "Enter" || e.key === "Tab") use(items[at]);
      else if (e.key === "Escape") { e.stopPropagation(); hidden = true; draw(); }
      else return false;
      e.preventDefault();
      return true;
    },
  };
}
