// Agents write Markdown, and may repeat text from web pages. Only plain formatting reaches the page.
import { Marked } from "./lib/marked.js";
import DOMPurify from "./lib/dompurify.js";
import { esc } from "./util.js";

const marked = new Marked({ gfm: true, breaks: true, renderer: {
  // Typed tags are shown as text, so "use <Button>" doesn't lose a word.
  html: ({ text }) => esc(text),
  // Loading a picture would tell its website that the reply was read.
  image: ({ href, text }) => `<a href="${esc(href)}">${esc(text || href)}</a>`,
  checkbox: ({ checked }) => (checked ? "☑ " : "☐ "),
} });
const ALLOWED = {
  ALLOWED_TAGS: ["p", "br", "hr", "h1", "h2", "h3", "h4", "h5", "h6", "strong", "em", "del", "code", "pre", "blockquote", "ul", "ol", "li", "table", "thead", "tbody", "tr", "th", "td", "a"],
  ALLOWED_ATTR: ["href", "start", "align"],
  ALLOWED_URI_REGEXP: /^(?:https?|mailto):/i,
  ALLOW_DATA_ATTR: false, ALLOW_ARIA_ATTR: false,
  RETURN_DOM_FRAGMENT: true,
};
export function markdown(text) {
  const box = document.createElement("div");
  box.className = "md";
  box.append(DOMPurify.sanitize(marked.parse(text || ""), ALLOWED));
  for (const link of box.querySelectorAll("a[href]")) { link.target = "_blank"; link.rel = "noopener noreferrer"; }
  for (const wide of box.querySelectorAll("pre, table")) {
    const scroll = document.createElement("div");
    scroll.className = "wide";
    scroll.tabIndex = 0;   // so the keyboard can scroll it
    wide.replaceWith(scroll);
    scroll.append(wide);
  }
  return box;
}
