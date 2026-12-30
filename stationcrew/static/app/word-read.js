// Makes a Word file ready for docx-preview, which leaves out some text without saying so. Only the copy that is shown is changed.
import { JSZip } from "./lib/docx.js";

export const MOST = 20e6;   // characters of the document's own text and formatting. More would block the page for minutes.
const DATA = "http://schemas.openxmlformats.org/package/2006/relationships";
const all = (from, name) => [...from.getElementsByTagNameNS("*", name)];
const within = (node, name) => { for (let up = node.parentNode; up; up = up.parentNode) if (up.localName === name) return true; return false; };
const parse = (text) => {
  const xml = new DOMParser().parseFromString(text, "application/xml");
  if (xml.getElementsByTagName("parsererror").length) throw new Error("broken");
  return xml;
};
const unwrap = (node) => { for (const child of [...node.childNodes]) if (!/Pr$/.test(child.localName)) node.before(child); node.remove(); };
function rename(node, name) {
  const made = node.ownerDocument.createElementNS(node.namespaceURI, `${node.prefix ? `${node.prefix}:` : ""}${name}`);
  for (const { namespaceURI, name: key, value } of [...node.attributes]) made.setAttributeNS(namespaceURI, key, value);
  made.append(...node.childNodes);
  node.replaceWith(made);
  return made;
}

// The library shows a bookmark as an empty place with this name, so every paragraph can be found again by its number in the file.
export const MARK = "stationcrew-p-";
function number(xml) {
  all(xml, "p").filter((node) => /wordprocessingml/.test(node.namespaceURI)).forEach((node, n) => {
    if (within(node, "txbxContent")) return;
    const mark = xml.createElementNS(node.namespaceURI, `${node.prefix ? `${node.prefix}:` : ""}bookmarkStart`), first = [...node.children].find((child) => child.localName === "pPr");
    mark.setAttributeNS(node.namespaceURI, `${node.prefix || "w"}:name`, MARK + n);
    if (first) first.after(mark); else node.prepend(mark);
  });
}

// Moved text is shown as removed there and added here, and what the library doesn't know is opened up. True when something changed.
function prepare(xml, missing) {
  let changed = false;
  const each = (name, work) => { for (const node of all(xml, name)) { work(node); changed = true; } };
  each("moveTo", (node) => rename(node, "ins"));
  each("moveFrom", (node) => { for (const text of all(rename(node, "del"), "t")) rename(text, "delText"); });
  for (const name of ["customXml", "fldSimple", "dir", "bdo"]) each(name, unwrap);
  // A text box is written twice, for new programs and old ones. The library reads only the second.
  each("txbxContent", (box) => {
    if (within(box, "Fallback") || !within(box, "Choice")) return;
    let both = box;
    while (both.localName !== "AlternateContent") both = both.parentNode;
    if (!all(both, "Fallback").some((old) => all(old, "txbxContent").length && all(old, "shape").concat(all(old, "rect")).some((shape) => /width:/.test(shape.getAttribute("style"))))) missing.add("boxes");
  });
  for (const { attributes } of all(xml, "graphicData")) {
    const uri = attributes.uri?.value || "";
    if (/chart/i.test(uri)) missing.add("charts"); else if (/diagram/i.test(uri)) missing.add("diagrams");
  }
  if (all(xml, "altChunk").length) missing.add("pages");
  if (all(xml, "object").length) missing.add("objects");
  return changed;
}

// Returns {data, missing, texts, changes}: the file to show, what the library can't draw, every piece of text in it, and whether it has tracked changes.
export async function readWord(bytes) {
  const head = new Uint8Array(bytes, 0, Math.min(4, bytes.byteLength));
  if (head[0] === 0xd0 && head[1] === 0xcf) throw new Error("password");   // Word puts a locked file in the envelope of the old format
  if (head[0] !== 0x50 || head[1] !== 0x4b) throw new Error("broken");
  const zip = await JSZip.loadAsync(bytes).catch(() => { throw new Error("broken"); });
  const read = async (path) => { try { return await zip.file(path).async("string"); } catch { throw new Error("broken"); } };
  const links = parse(await read("_rels/.rels")), main = [...links.getElementsByTagNameNS(DATA, "Relationship")].find((item) => /\/officeDocument$/.test(item.getAttribute("Type")));
  const path = (main?.getAttribute("Target") || "word/document.xml").replace(/^\//, ""), folder = path.replace(/[^/]*$/, "");
  if (!zip.file(path)) throw new Error("broken");
  const missing = new Set(), parts = [path, ...zip.file(/\.xml$/).map((file) => file.name).filter((name) => name.startsWith(folder) && /^(header|footer|footnotes|endnotes)\d*\.xml$/.test(name.slice(folder.length)))];
  let changes = false, texts = [];
  for (const name of parts) {
    const text = await read(name);
    if (text.length > MOST) throw new Error("large");
    const xml = parse(text);
    if (name === path) number(xml);
    if (prepare(xml, missing) || name === path) zip.file(name, new XMLSerializer().serializeToString(xml));
    if (name === path) texts = [...all(xml, "t"), ...all(xml, "delText")].filter((node) => !within(node, "oMath")).map((node) => node.textContent).filter((words) => words.trim());
    changes ||= all(xml, "ins").length + all(xml, "del").length > 0;
  }
  return { data: await zip.generateAsync({ type: "arraybuffer", compression: "STORE" }), missing, texts, changes };
}
