// What the page uses of CodeMirror. build.js turns it into one file.
import { StreamLanguage } from "@codemirror/language";
import { cpp } from "@codemirror/lang-cpp";
import { css } from "@codemirror/lang-css";
import { go } from "@codemirror/lang-go";
import { html } from "@codemirror/lang-html";
import { java } from "@codemirror/lang-java";
import { javascript } from "@codemirror/lang-javascript";
import { json } from "@codemirror/lang-json";
import { markdown } from "@codemirror/lang-markdown";
import { php } from "@codemirror/lang-php";
import { python } from "@codemirror/lang-python";
import { rust } from "@codemirror/lang-rust";
import { sql } from "@codemirror/lang-sql";
import { xml } from "@codemirror/lang-xml";
import { yaml } from "@codemirror/lang-yaml";
import { csharp, kotlin } from "@codemirror/legacy-modes/mode/clike";
import { dockerFile } from "@codemirror/legacy-modes/mode/dockerfile";
import { powerShell } from "@codemirror/legacy-modes/mode/powershell";
import { properties } from "@codemirror/legacy-modes/mode/properties";
import { ruby } from "@codemirror/legacy-modes/mode/ruby";
import { shell } from "@codemirror/legacy-modes/mode/shell";
import { swift } from "@codemirror/legacy-modes/mode/swift";
import { toml } from "@codemirror/legacy-modes/mode/toml";

export { closeBrackets, closeBracketsKeymap } from "@codemirror/autocomplete";
export { defaultKeymap, history, historyKeymap, indentWithTab } from "@codemirror/commands";
export { HighlightStyle, bracketMatching, indentOnInput, syntaxHighlighting } from "@codemirror/language";
export { Chunk, unifiedMergeView } from "@codemirror/merge";
export { highlightSelectionMatches, search, searchKeymap } from "@codemirror/search";
export { Compartment, EditorSelection, EditorState, StateEffect, StateField, Transaction } from "@codemirror/state";
export { Decoration, EditorView, highlightSpecialChars, keymap, lineNumbers } from "@codemirror/view";
export { tags } from "@lezer/highlight";

const old = (mode) => () => StreamLanguage.define(mode);
const LANGUAGES = [
  ["js mjs cjs jsx", () => javascript({ jsx: true })], ["ts mts cts", () => javascript({ typescript: true })], ["tsx", () => javascript({ jsx: true, typescript: true })],
  ["json jsonl map", json], ["html htm vue svelte", html], ["css scss less", css], ["md mdc markdown", () => markdown()], ["py pyi", python], ["yaml yml", yaml],
  ["xml svg xsl csproj", xml], ["sql", () => sql()], ["rs", rust], ["go", go], ["java", java], ["c h cc cpp hpp ino", cpp], ["php", php],
  ["cs", old(csharp)], ["kt kts", old(kotlin)], ["swift", old(swift)], ["rb", old(ruby)], ["sh bash zsh", old(shell)], ["ps1 psm1", old(powerShell)],
  ["toml lock", old(toml)], ["ini cfg conf env properties editorconfig", old(properties)], ["dockerfile", old(dockerFile)],
];
// The language of a file, by its name. Null when it is plain text.
export function languageOf(name) {
  const ending = name.toLowerCase().split(".").at(-1);
  return LANGUAGES.find(([endings]) => endings.split(" ").includes(ending))?.[1]() || null;
}
