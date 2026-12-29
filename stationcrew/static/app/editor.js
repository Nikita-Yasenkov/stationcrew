// The code editor: CodeMirror with the page's colors and keys. It is loaded when the first file is opened.
let cm = null, loading = null;
export const loadEditor = () => loading ||= import("./lib/codemirror.js").then((found) => { cm = found; prepare(); return true; }, (error) => { loading = null; throw error; });

let setMarks, marks, looks, locks;
function prepare() {
  const { StateEffect, StateField, Decoration, EditorView, HighlightStyle, Compartment, syntaxHighlighting, tags } = cm;
  const line = (name) => Decoration.line({ class: name }), changed = line("cm-new"), at = line("cm-at");
  // Where the marked lines are now, after the edits since.
  const linesOf = (set, doc) => { const found = []; set.between(0, doc.length, (from, _, { spec }) => { if (spec.class === "cm-new") found.push(doc.lineAt(from).number); }); return found; };
  setMarks = StateEffect.define();
  marks = StateField.define({
    create: () => ({ at: 0, set: Decoration.none }),
    update(now, tr) {
      let next = tr.docChanged ? { ...now, set: now.set.map(tr.changes) } : now;
      for (const effect of tr.effects) if (effect.is(setMarks)) {
        const { doc } = tr.state, { lines = linesOf(next.set, doc), at: goal = next.at } = effect.value;
        const rows = [...lines.map((n) => [n, changed]), ...(goal ? [[goal, at]] : [])].filter(([n]) => n <= doc.lines).sort((a, b) => a[0] - b[0]);
        next = { at: goal, set: Decoration.set(rows.map(([n, look]) => look.range(doc.line(n).from))) };
      }
      return next;
    },
    provide: (field) => EditorView.decorations.from(field, (value) => value.set),
  });
  locks = new Compartment();
  const color = (tag, value, more) => ({ tag, color: `var(--${value})`, ...more });
  looks = [
    EditorView.theme({
      "&": { height: "100%", color: "var(--ink)", backgroundColor: "var(--bg)", fontSize: "13px" },
      "&.cm-focused": { outline: "0" },   // the frame is around .code, where the line numbers can't cover it
      ".cm-scroller": { fontFamily: "var(--mono)", lineHeight: "23px", overscrollBehavior: "contain" },
      ".cm-content": { caretColor: "var(--ink)", padding: "8px 0" },
      ".cm-line": { padding: "0 16px 0 4px" },
      ".cm-gutters": { backgroundColor: "var(--bg)", color: "var(--mute)", border: "0" },
      ".cm-lineNumbers .cm-gutterElement": { minWidth: "44px", padding: "0 12px 0 8px" },
      ".cm-new": { backgroundColor: "var(--mark)", boxShadow: "inset 3px 0 var(--run)" },
      ".cm-at": { backgroundColor: "var(--mark)" },
      ".cm-selectionMatch": { backgroundColor: "var(--on)" },
      ".cm-searchMatch": { backgroundColor: "var(--mark)", outline: "1px solid var(--run)" },
      ".cm-searchMatch.cm-searchMatch-selected": { backgroundColor: "var(--on)", outline: "2px solid var(--run)" },
      "&.cm-focused .cm-matchingBracket, .cm-matchingBracket": { backgroundColor: "var(--on)", outline: "1px solid var(--edge)" },
      ".cm-panels": { backgroundColor: "var(--chrome)", color: "var(--ink)", borderColor: "var(--line)", fontFamily: "inherit" },
      ".cm-panel.cm-search": { padding: "8px 34px 8px 12px", fontSize: "14px" },
      ".cm-textfield": { font: "inherit", height: "30px", padding: "0 8px", border: "1px solid var(--edge)", borderRadius: "6px", backgroundColor: "var(--raise)", color: "inherit" },
      ".cm-button": { font: "inherit", height: "30px", padding: "0 10px", border: "1px solid var(--edge)", borderRadius: "6px", background: "var(--raise)", color: "inherit" },
      ".cm-button:hover": { background: "var(--hover)" },
      ".cm-panel.cm-search [name=close]": { width: "30px", height: "30px", fontSize: "20px", color: "var(--icon)", cursor: "pointer" },
      ".cm-specialChar": { color: "var(--bad)" },
      // Comparing: what goes is marked with a minus, what comes with a plus, so it doesn't depend on color.
      ".cm-deletedChunk": { backgroundColor: "var(--del)", padding: "0" },
      ".cm-deletedChunk .cm-deletedLine": { padding: "0 16px 0 4px" },
      ".cm-deletedChunk .cm-deletedText, .cm-deletedLine del": { textDecoration: "none", background: "none" },
      "&.cm-merge-b .cm-changedLine, .cm-changedLine, .cm-insertedLine": { backgroundColor: "var(--mark)" },
      "&.cm-merge-b .cm-changedText, .cm-changedText": { background: "none" },
      "&.cm-merge-b .cm-changedLineGutter": { background: "var(--run)" },
      ".cm-deletedLineGutter": { background: "var(--bad)" },
      "&.diff .cm-line::before, &.diff .cm-deletedLine::before": { content: "' '", display: "inline-block", width: "2ch", whiteSpace: "pre" },
      "&.diff .cm-changedLine::before": { content: "'+'" },
      "&.diff .cm-deletedLine::before": { content: "'−'" },
      ".cm-collapsedLines": { background: "var(--chrome)", color: "var(--icon)", padding: "4px 16px" },
    }),
    syntaxHighlighting(HighlightStyle.define([
      color([tags.keyword, tags.modifier, tags.operatorKeyword, tags.bool, tags.null, tags.atom, tags.number, tags.tagName], "run"),
      color([tags.string, tags.special(tags.string), tags.regexp, tags.attributeValue], "ask"),
      color([tags.comment, tags.meta], "mute"),
      { tag: [tags.heading, tags.strong], fontWeight: "600" }, { tag: tags.emphasis, fontStyle: "italic" }, { tag: [tags.link, tags.url], textDecoration: "underline" },
      { tag: [tags.definition(tags.variableName), tags.function(tags.variableName), tags.className, tags.typeName], fontWeight: "500" },
    ])),
  ];
}
const plain = (name) => [cm.lineNumbers(), cm.highlightSpecialChars(), cm.search({ top: true }), cm.languageOf(name) || [], looks];

// onEdit(state) runs after every change of the text.
export function newState({ text, name, label, locked, onEdit }) {
  const { EditorState, EditorView, keymap } = cm;
  return EditorState.create({ doc: text, extensions: [
    plain(name), cm.history(), cm.bracketMatching(), cm.closeBrackets(), cm.indentOnInput(), cm.highlightSelectionMatches(), marks,
    // Ctrl+/ shows the shortcuts everywhere in the page. Esc and then Tab leaves the editor; CodeMirror takes care of that.
    keymap.of([...cm.closeBracketsKeymap, ...cm.defaultKeymap.filter((item) => item.key !== "Mod-/"), ...cm.searchKeymap, ...cm.historyKeymap, cm.indentWithTab]),
    locks.of(EditorState.readOnly.of(locked)), EditorView.contentAttributes.of({ "aria-label": label }),
    EditorView.updateListener.of((update) => { if (update.docChanged) onEdit(update.state); }),
  ] });
}
export const newView = (state, parent, scrollTo) => new cm.EditorView({ state, parent, scrollTo });
export function compareView({ mine, theirs, name, label, parent }) {
  const { EditorState, EditorView } = cm;
  const view = new EditorView({ parent, state: EditorState.create({ doc: theirs, extensions: [
    plain(name), cm.keymap.of([...cm.searchKeymap, ...cm.defaultKeymap.filter((item) => item.key !== "Mod-/")]), EditorState.readOnly.of(true), EditorView.contentAttributes.of({ "aria-label": label }),
    EditorView.editorAttributes.of({ class: "diff" }), cm.unifiedMergeView({ original: mine, mergeControls: false, highlightChanges: false, collapseUnchanged: {} }),
  ] }) });
  return view;
}

// The smallest single replacement that turns one text into another, so the cursor and the scroll position stay.
export function changeTo(state, text, extra = {}) {
  const old = state.doc.toString();
  if (old === text) return null;
  let from = 0, end = 0;
  const most = Math.min(old.length, text.length);
  while (from < most && old[from] === text[from]) from += 1;
  while (end < most - from && old[old.length - 1 - end] === text[text.length - 1 - end]) end += 1;
  return { changes: { from, to: old.length - end, insert: text.slice(from, text.length - end) }, ...extra };
}
export const quiet = () => [cm.Transaction.addToHistory.of(false)];   // for changes that aren't the user's
export const showMarks = (values) => ({ effects: setMarks.of(values) });
export const lock = (locked) => ({ effects: locks.reconfigure(cm.EditorState.readOnly.of(locked)) });
export const goLine = (state, n) => {
  const at = state.doc.line(Math.max(1, Math.min(n, state.doc.lines))).from;
  return { selection: { anchor: at }, effects: [setMarks.of({ at: n <= state.doc.lines ? n : 0 }), cm.EditorView.scrollIntoView(at, { y: "center" })] };
};
// The selected lines as whole lines, or null. A selection that ends at the start of a line doesn't mean that line.
export function selectedLines(state) {
  const { from, to } = state.selection.main;
  if (from === to) return null;
  const first = state.doc.lineAt(from), end = state.doc.lineAt(to), last = end.from === to && end.number > first.number ? state.doc.line(end.number - 1) : end;
  return { lines: [first.number, last.number], text: state.doc.sliceString(first.from, last.to) };
}
// The lines of now that differ from before, and how many lines changed in all.
export function changedLines(before, state) {
  const lines = [], count = (doc, from, to) => to > from ? doc.lineAt(Math.min(to - 1, doc.length)).number - doc.lineAt(from).number + 1 : 0;
  const old = state.toText(before);
  let n = 0;
  for (const chunk of cm.Chunk.build(old, state.doc)) {
    const added = count(state.doc, chunk.fromB, chunk.toB), first = added && state.doc.lineAt(chunk.fromB).number;
    for (let i = 0; i < added; i += 1) lines.push(first + i);
    n += Math.max(added, count(old, chunk.fromA, chunk.toA));
  }
  return { lines, n };
}
