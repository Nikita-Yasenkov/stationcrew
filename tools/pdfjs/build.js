import { cpSync, mkdirSync, readFileSync, readdirSync, rmSync, writeFileSync } from "node:fs";

const FROM = "node_modules/pdfjs-dist/", TO = "../../stationcrew/static/app/lib/pdfjs/";
rmSync(TO, { recursive: true, force: true });
mkdirSync(TO + "images", { recursive: true });
const copy = (path, to = path) => cpSync(FROM + path, TO + to, { recursive: true });
copy("LICENSE");
// "legacy" also runs in browsers that are a year or two old. The other one needs this year's.
for (const name of ["pdf.min.mjs", "pdf.worker.min.mjs"]) copy("legacy/build/" + name, name);
copy("legacy/web/pdf_viewer.mjs", "pdf_viewer.mjs");
for (const folder of ["cmaps", "standard_fonts", "iccs"]) copy(folder);
// quickjs runs the scripts inside a PDF. It stays out, so that nothing can turn them on.
for (const name of readdirSync(FROM + "wasm")) if (!/quickjs/i.test(name)) copy("wasm/" + name);
for (const name of readdirSync(FROM + "web/images")) if (name.startsWith("annotation-")) copy("web/images/" + name, "images/" + name);

// Of the styles, only those for showing pages. The rest is for editing and for the viewer's own buttons.
const css = readFileSync(FROM + "web/pdf_viewer.css", "utf8"), rules = [];
for (let depth = 0, start = 0, i = 0; i < css.length; i++) {
  if (css.startsWith("/*", i)) { i = css.indexOf("*/", i) + 1; if (!depth) start = i + 1; }
  else if (css[i] === "{") depth++;
  else if (css[i] === "}" && !--depth) { rules.push(css.slice(start, i + 1).trim()); start = i + 1; }
}
const seen = new Set();
const wanted = rules.filter((rule) => {
  const name = rule.slice(0, rule.indexOf("{")).trim();
  if (name === ":root") return rule.includes("--page-margin");
  if (/loadingIcon|singlePage|scroll|spread|removePageBorders|disabled/.test(name)) return false;
  if ([".textLayer", ".annotationLayer"].includes(name)) return !seen.has(name) && seen.add(name);   // the later ones are for editing
  return name.startsWith(".pdfViewer") || name.startsWith("[data-main-rotation");
});
// Its settings are for the pages only, and the pages stay white in dark mode.
const settle = (rule) => rule.replace(/^:root/, ".pdfViewer").replace("color-scheme: light dark;", "color-scheme: light;").replace(/\s*--viewer-container-height: 0;/, "");
writeFileSync(TO + "pdf_viewer.css", "/* Taken from pdf_viewer.css of PDF.js by tools/pdfjs. License: LICENSE */\n" + wanted.map(settle).join("\n") + "\n");
console.log(wanted.length, "rules");
