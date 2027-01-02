// Agents write Markdown, and may repeat text from web pages. Only plain formatting reaches the page.
import { Marked } from "./lib/marked.js";
import DOMPurify from "./lib/dompurify.js";
import { esc, t, el, iconButton, copy } from "./util.js";
import { toast } from "./toast.js";

const TYPES = "md|mdc|txt|py|js|mjs|cjs|jsx|ts|tsx|json|jsonl|html|css|scss|toml|yaml|yml|ini|cfg|conf|log|sql|sh|ps1|cmd|bat|csv|tsv|xml|rst|go|rs|java|kt|swift|cs|cpp|c|h|php|rb|vue|svelte|lock|env|png|jpe?g|gif|webp|avif|svg|ico|pdf";
const PATH = new RegExp(`^(?:(?:[A-Za-z]:[\\\\/])?[\\w.@()\\[\\] \\\\/+-]*[\\w\\])]\\.(?:${TYPES})(?::\\d+(?:-\\d+)?)?|[A-Za-z]:[\\\\/][\\w.@ \\\\/+-]+|[\\w.@-]+(?:[\\\\/][\\w.@-]+)*[\\\\/])$`, "i");
// Commands such as "python manage.py" stay plain.
const isPath = (text) => PATH.test(text) && (!/\s/.test(text) || /^[A-Za-z]:/.test(text));

// A link to a file instead of a website: "src/a.ts#L4" and "src/a.ts:4" become "src/a.ts:4".
function fileIn(href) {
  const plain = href.replace(/^file:\/\/\/?(?=[A-Za-z]:)/i, "").replace(/^file:\/\/(?=\/)/i, "");
  const found = plain.match(/^([^#?]+?)(?::(\d+)(?:[:-]\d+)?)?(?:#(?:L(\d+))?.*)?$/);
  if (!found || /^(?:[a-z][a-z0-9+.-]+:|[\\/]{2}|www\.)/i.test(found[1])) return "";
  let path = found[1];
  try { path = decodeURIComponent(path); } catch { /* a name with a plain % */ }
  const line = found[2] || found[3];
  return line ? `${path}:${line}` : path;
}

const marked = new Marked({ gfm: true, breaks: true, renderer: {
  // Typed tags are shown as text, so "use <Button>" doesn't lose a word.
  html: ({ text }) => esc(text),
  // Loading a picture would tell its website that the reply was read.
  image: ({ href, text }) => `<a href="${esc(href)}">${esc(text || href)}</a>`,
  link({ href, tokens }) {
    const path = fileIn(href);
    return path ? `<a data-path="${esc(path)}">${this.parser.parseInline(tokens)}</a>` : false;
  },
  checkbox: ({ checked }) => (checked ? "☑ " : "☐ "),
} });
const ALLOWED = {
  ALLOWED_TAGS: ["p", "br", "hr", "h1", "h2", "h3", "h4", "h5", "h6", "strong", "em", "del", "code", "pre", "blockquote", "ul", "ol", "li", "table", "thead", "tbody", "tr", "th", "td", "a"],
  ALLOWED_ATTR: ["href", "start", "align", "data-path"],
  ADD_URI_SAFE_ATTR: ["data-path"],
  ALLOWED_URI_REGEXP: /^(?:https?|mailto):/i,
  ALLOW_DATA_ATTR: false, ALLOW_ARIA_ATTR: false,
  RETURN_DOM_FRAGMENT: true,
};
export function markdown(text) {
  const box = document.createElement("div");
  box.className = "md";
  box.append(DOMPurify.sanitize(marked.parse(text || ""), ALLOWED));
  for (const link of box.querySelectorAll("a[href]")) { link.target = "_blank"; link.rel = "noopener noreferrer"; }
  for (const code of box.querySelectorAll("code")) {
    if (code.closest("pre, a") || !isPath(code.textContent)) continue;
    const link = document.createElement("a");
    link.dataset.path = code.textContent;
    code.replaceWith(link);
    link.append(code);
  }
  // main.js opens these.
  for (const link of box.querySelectorAll("a[data-path]")) { link.setAttribute("role", "link"); link.tabIndex = 0; link.title = link.dataset.path; }
  for (const wide of box.querySelectorAll("pre, table")) {
    const scroll = document.createElement("div");
    scroll.className = "wide";
    scroll.tabIndex = 0;   // so the keyboard can scroll it
    wide.replaceWith(scroll);
    scroll.append(wide);
    if (wide.nodeName !== "PRE") continue;
    // The button sits outside the part that scrolls, so it stays in the corner.
    const block = el("div", { class: "code" });
    scroll.replaceWith(block);
    block.append(scroll, iconButton("copy", t("code.copy"), async () => toast(t(await copy(wide.textContent) ? "toast.copied" : "toast.noCopy"))));
  }
  return box;
}
