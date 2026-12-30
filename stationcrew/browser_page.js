// Runs beside a web page in its own isolated world: it sees the page's elements, but the page can't see or change it.
// DOC is replaced with a number that differs for every document, so a ref from an earlier page never matches.
(() => {
  const refs = new Map(), known = new WeakMap(), DOC = "__DOC__";
  const ROLES = ["button", "link", "checkbox", "radio", "switch", "tab", "menuitem", "menuitemcheckbox", "menuitemradio", "option", "combobox", "textbox", "searchbox", "slider", "spinbutton", "treeitem"];
  const SKIP = new Set(["SCRIPT", "STYLE", "NOSCRIPT", "TEMPLATE", "HEAD", "SVG", "META", "LINK"]);
  const tag = (el) => el.tagName.toUpperCase();
  const clean = (s, max = 160) => { s = String(s ?? "").replace(/\s+/g, " ").trim(); return s.length > max ? s.slice(0, max) + "…" : s; };
  const style = (el) => el.ownerDocument.defaultView.getComputedStyle(el);
  const seen = (el) => !el.checkVisibility || el.checkVisibility({ visibilityProperty: true });
  const parentOf = (el) => el.parentElement || el.getRootNode().host || null;

  function kind(el) {
    const role = el.getAttribute("role");
    if (ROLES.includes(role)) return role;
    switch (tag(el)) {
      case "A": return el.hasAttribute("href") ? "link" : "";
      case "BUTTON": case "SUMMARY": return "button";
      case "SELECT": return "select";
      case "TEXTAREA": return "textbox";
      case "INPUT": {
        const t = el.type;
        if (t === "hidden") return "";
        return ["submit", "button", "reset", "image"].includes(t) ? "button" : ["checkbox", "radio", "file", "range", "color"].includes(t) ? t : "textbox";
      }
    }
    if (el.isContentEditable && !parentOf(el)?.isContentEditable) return "textbox";
    if (el.hasAttribute("onclick")) return "clickable";
    // Frameworks attach handlers from script. A pointer cursor that starts here gives them away.
    const up = parentOf(el);
    return tag(el) !== "LABEL" && style(el).cursor === "pointer" && up && style(up).cursor !== "pointer" ? "clickable" : "";
  }
  function label(el, what) {
    const by = (el.getAttribute("aria-labelledby") || "").split(/\s+/).map((id) => id && el.getRootNode().getElementById?.(id)?.textContent).filter(Boolean).join(" ");
    const field = ["INPUT", "TEXTAREA", "SELECT"].includes(tag(el));
    return clean(by || el.getAttribute("aria-label") || (field && [...(el.labels || [])].map((l) => l.innerText).join(" "))
      || (what === "button" && field && (el.value || el.alt)) || (!field && what !== "textbox" && el.innerText) || el.getAttribute("placeholder")
      || el.getAttribute("title") || el.querySelector?.("img[alt]")?.alt || el.querySelector?.("svg title")?.textContent || el.name);
  }
  function ref(el) {
    if (!known.has(el)) { const id = `${DOC}-${refs.size + 1}`; known.set(el, id); refs.set(id, el); }
    return known.get(el);
  }
  function describe(el, what) {
    let out = `[${ref(el)} ${what} ${JSON.stringify(label(el, what))}`;
    if (what === "link") { const to = el.getAttribute("href"); if (to && !to.startsWith("javascript:")) out += ` -> ${clean(to, 120)}`; }
    if (tag(el) === "SELECT") out += ` value=${JSON.stringify(clean([...el.selectedOptions].map((o) => o.text).join(", ")))} options=${JSON.stringify([...el.options].slice(0, 30).map((o) => clean(o.text, 60)))}`;
    else if (what === "textbox" || what === "range" || what === "color") {
      const value = el.type === "password" ? (el.value ? "(hidden)" : "") : clean(el.value ?? el.innerText);
      if (value) out += ` value=${JSON.stringify(value)}`;
      if (el.type === "password") out += " password";
    }
    if (el.checked || el.getAttribute("aria-checked") === "true") out += " checked";
    if (el.getAttribute("aria-selected") === "true") out += " selected";
    if (el.hasAttribute("aria-expanded")) out += el.getAttribute("aria-expanded") === "true" ? " expanded" : " collapsed";
    if (el.disabled || el.getAttribute("aria-disabled") === "true") out += " disabled";
    return out + "]";
  }
  const childrenOf = (el) => tag(el) === "SLOT" && el.assignedNodes().length ? el.assignedNodes() : (el.shadowRoot || el).childNodes;
  function hasControls(el) {
    for (const child of childrenOf(el)) if (child.nodeType === 1 && !SKIP.has(tag(child)) && ((kind(child) && seen(child)) || hasControls(child))) return true;
    return false;
  }

  function snapshot() {
    const lines = []; let line = "";
    const flush = () => { const text = line.replace(/\s+/g, " ").trim(); if (text && text !== "-" && !/^#+$/.test(text)) lines.push(text); line = ""; };
    const walk = (node) => {
      if (node.nodeType === 3) { line += node.data; return; }
      if (node.nodeType !== 1 || SKIP.has(tag(node))) return;
      const shown = seen(node), name = tag(node);
      if (!shown && style(node).display !== "contents" && style(node).visibility === "visible") return;
      const what = shown && kind(node);
      if (what) {
        line += ` ${describe(node, what)} `;
        if (["SELECT", "TEXTAREA", "INPUT"].includes(name) || what === "textbox" || !hasControls(node)) return;
      }
      const block = !/^(inline|contents)/.test(style(node).display) || name === "BR";
      if (block) flush();
      if (/^H[1-6]$/.test(name)) line += "#".repeat(+name[1]) + " ";
      if (name === "LI") line += "- ";
      if (name === "TD" || name === "TH") line += "| ";
      if (name === "IMG" && node.alt) line += ` (image: ${clean(node.alt)}) `;
      if (name === "CANVAS" || name === "VIDEO") line += ` (${name.toLowerCase()}: use browser_screenshot to see it) `;
      if (name === "IFRAME") {
        let inner = null; try { inner = node.contentDocument?.body; } catch { /* another site */ }
        flush();
        if (inner) walk(inner);
        else if (node.getBoundingClientRect().width > 30) lines.push(`(embedded page ${clean(node.title || node.src, 100)}: use browser_screenshot, then browser_click with x and y)`);
      } else for (const child of childrenOf(node)) walk(child);
      if (block) flush();
    };
    if (document.body) walk(document.body);
    flush();
    return { url: location.href, title: document.title, text: lines.join("\n"), scroll: Math.round(scrollY), height: document.documentElement.scrollHeight };
  }

  function find(id) {
    const el = refs.get(String(id).replace(/[[\]]/g, "").trim());
    if (!el || !el.isConnected) throw new Error(`${id} is not on the page any more. Call browser_snapshot for current refs.`);
    return el;
  }
  // Where to click, in the main page's coordinates. still: measure where it is now, without scrolling it into view.
  function point(id, still) {
    const el = find(id);
    if (el.disabled) throw new Error(`${id} is disabled.`);
    if (!still) el.scrollIntoView({ block: "center", inline: "center", behavior: "instant" });
    const box = [...el.getClientRects()].find((r) => r.width > 0 && r.height > 0);
    if (!box) throw new Error(`${id} has no visible area to click.`);
    let x = box.left + box.width / 2, y = box.top + box.height / 2;
    let hit = el.ownerDocument.elementFromPoint(x, y);
    while (hit?.shadowRoot) { const inner = hit.shadowRoot.elementFromPoint(x, y); if (!inner || inner === hit) break; hit = inner; }
    let over = hit; while (over && over !== el) over = parentOf(over);
    const covered = hit && !over && !el.contains(hit) && ![...(el.labels || [])].some((l) => l.contains(hit));
    for (let win = el.ownerDocument.defaultView; win.frameElement; win = win.parent) { const r = win.frameElement.getBoundingClientRect(); x += r.left + win.frameElement.clientLeft; y += r.top + win.frameElement.clientTop; }
    return { x, y, name: label(el, kind(el)), covered: covered ? clean(`${hit.tagName.toLowerCase()} ${hit.innerText || hit.id || ""}`, 80) : "" };
  }
  const changed = (el) => { for (const type of ["input", "change"]) el.dispatchEvent(new Event(type, { bubbles: true })); };
  // Select what a field holds, so typing replaces it. Pickers have no text to type into and are set directly.
  function ready(id, text) {
    const el = find(id), name = label(el, kind(el));
    if (el.disabled || el.readOnly) throw new Error(`${id} can't be edited.`);
    el.scrollIntoView({ block: "center", behavior: "instant" }); el.focus();
    if (tag(el) === "INPUT" && ["date", "time", "datetime-local", "month", "week", "color", "range"].includes(el.type)) {
      Object.getOwnPropertyDescriptor(el.ownerDocument.defaultView.HTMLInputElement.prototype, "value").set.call(el, text); changed(el);
      if (el.value !== text) throw new Error(`${id} is a ${el.type} field and did not accept ${JSON.stringify(text)}. It now holds ${JSON.stringify(el.value)}.`);
      return { name, done: true };
    }
    if (["INPUT", "TEXTAREA"].includes(tag(el))) {
      if (["checkbox", "radio", "file", "submit", "button"].includes(el.type)) throw new Error(`${id} is not a text field.`);
      el.select(); return { name, done: false };
    }
    if (!el.isContentEditable) throw new Error(`${id} is not a text field. Click it first, then use the field that appears.`);
    el.ownerDocument.defaultView.getSelection().selectAllChildren(el);
    return { name, done: false };
  }
  function choose(id, wanted) {
    const el = find(id);
    if (tag(el) !== "SELECT") throw new Error(`${id} is not a select. Click it, then click the option.`);
    const option = [...el.options].find((o) => o.text.trim() === wanted) || [...el.options].find((o) => o.value === wanted);
    if (!option || option.disabled) throw new Error(`No option ${JSON.stringify(wanted)}. Options: ${[...el.options].map((o) => o.text.trim()).slice(0, 60).join(", ")}`);
    if (el.multiple) option.selected = true; else el.value = option.value, option.selected = true;
    changed(el);
    return { name: label(el, "select") };
  }
  // File fields are often hidden behind a button. Without a ref, the page's only one is meant.
  const isFile = (el) => el && tag(el) === "INPUT" && el.type === "file";
  function allFileInputs(root = document, out = []) {
    for (const el of root.querySelectorAll("*")) {
      if (isFile(el)) out.push(el);
      if (el.shadowRoot) allFileInputs(el.shadowRoot, out);
      if (tag(el) === "IFRAME") { let inner = null; try { inner = el.contentDocument; } catch { /* another site */ } if (inner) allFileInputs(inner, out); }
    }
    return out;
  }
  function fileInput(id) {
    if (!id) {
      const found = allFileInputs();
      if (found.length === 1) return found[0];
      throw new Error(found.length ? `This page has ${found.length} file fields. Give the ref of the one to use, or of the button that opens it.` : "This page has no file field. Give the ref of the button that opens the file picker.");
    }
    const el = find(id);
    if (isFile(el)) return el;
    return tag(el) === "LABEL" && isFile(el.control) ? el.control : null;
  }
  function fileField(id) {
    const el = fileInput(id);
    if (el?.disabled) throw new Error(`${id || "The file field"} is disabled.`);
    const named = el || find(id);
    return { input: !!el, multiple: el ? el.multiple : true, name: label(id ? find(id) : named, kind(named) || "file") };
  }
  globalThis.crew = { snapshot, point, ready, choose, fileInput, fileField, has: (text) => !!document.body?.innerText.includes(text) };
})()
