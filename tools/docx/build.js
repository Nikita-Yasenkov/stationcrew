import { readFileSync, readdirSync, writeFileSync } from "node:fs";
import { build } from "esbuild";

const LIB = "../../stationcrew/static/app/lib/";
const { metafile } = await build({ entryPoints: ["entry.js"], bundle: true, minify: true, format: "esm", target: "es2022", charset: "utf8", legalComments: "none", metafile: true, outfile: LIB + "docx.js", banner: { js: "// docx-preview and JSZip, combined by tools/docx. Licenses: docx.LICENSE.txt" } });
// The licenses of every package that ended up in the file. JSZip comes as one file that already has the last four inside.
const names = [...new Set(["pako", "lie", "immediate", "setimmediate", ...Object.keys(metafile.inputs).map((path) => path.match(/^node_modules\/((?:@[^/]+\/)?[^/]+)/)?.[1]).filter(Boolean)])].sort();
const texts = new Map();
for (const name of names) {
  const folder = `node_modules/${name}/`, { version } = JSON.parse(readFileSync(folder + "package.json", "utf8"));
  const file = readdirSync(folder).find((item) => /^licen[cs]e/i.test(item));
  if (!file) throw new Error(`${name} has no license file`);
  const text = readFileSync(folder + file, "utf8").trim().replaceAll("\r\n", "\n");
  texts.set(text, [...(texts.get(text) || []), `${name} ${version}`]);
}
writeFileSync(LIB + "docx.LICENSE.txt", [...texts].map(([text, users]) => `${users.join(", ")}\n\n${text}\n`).join("\n----\n\n"));
console.log(names.length, "packages");
