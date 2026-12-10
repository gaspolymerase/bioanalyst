// BioAnalyst's one CodeMirror 6 bundle (desktop/ui/vendor/codemirror.js), built by desktop/ui/vendor/build-codemirror.sh.
// codeEditor() is all the app uses: a Python editor with line numbers, undo, brackets, indent, search and
// completion of the words in the text, styled by the app's CSS variables.
import { EditorView, keymap, lineNumbers, highlightActiveLine, highlightActiveLineGutter, drawSelection,
  dropCursor, rectangularSelection, crosshairCursor, highlightSpecialChars, placeholder as placeholderExt } from '@codemirror/view';
import { EditorState, Compartment } from '@codemirror/state';
import { defaultKeymap, history, historyKeymap, indentWithTab } from '@codemirror/commands';
import { indentOnInput, bracketMatching, syntaxHighlighting, HighlightStyle, indentUnit } from '@codemirror/language';
import { closeBrackets, closeBracketsKeymap, autocompletion, completionKeymap } from '@codemirror/autocomplete';
import { searchKeymap, highlightSelectionMatches } from '@codemirror/search';
import { python } from '@codemirror/lang-python';
import { tags as t } from '@lezer/highlight';
import { StyleModule } from 'style-mod';

// CodeMirror writes its styles into a <style> element, which the app's CSP (style-src 'self') refuses. They go into
// one constructed style sheet adopted by the document instead (allowed), in the order style-mod keeps them (its
// StyleSet.mount, MIT, reimplemented on that sheet).
const SET = { sheet: null, modules: [], count: new Map() };   // count: rules of each module the sheet took
StyleModule.mount = function mount(root, modules) {
  const doc = root.ownerDocument || root;
  const win = doc.defaultView;
  if (!doc.adoptedStyleSheets || !win || !win.CSSStyleSheet) return;
  if (!SET.sheet) { SET.sheet = new win.CSSStyleSheet(); doc.adoptedStyleSheets = [...doc.adoptedStyleSheets, SET.sheet]; }
  const sheet = SET.sheet;
  let pos = 0, j = 0;
  for (const mod of Array.isArray(modules) ? modules : [modules]) {
    let index = SET.modules.indexOf(mod);
    if (index < j && index > -1) { SET.modules.splice(index, 1); j--; index = -1; }
    if (index === -1) {
      SET.modules.splice(j++, 0, mod);
      let n = 0;
      for (const rule of mod.rules) { try { sheet.insertRule(rule, pos); pos++; n++; } catch { /* a rule this browser does not parse */ } }
      SET.count.set(mod, n);
    } else {
      while (j < index) pos += SET.count.get(SET.modules[j++]) || 0;
      pos += SET.count.get(mod) || 0; j++;
    }
  }
};

const highlight = HighlightStyle.define([
  { tag: [t.keyword, t.controlKeyword, t.definitionKeyword, t.moduleKeyword, t.operatorKeyword], class: 'cmt-kw' },
  { tag: [t.string, t.special(t.string)], class: 'cmt-str' },
  { tag: [t.number, t.bool, t.null], class: 'cmt-num' },
  { tag: [t.comment, t.lineComment], class: 'cmt-com' },
  { tag: [t.function(t.variableName), t.function(t.propertyName)], class: 'cmt-fn' },
  { tag: [t.definition(t.variableName), t.definition(t.function(t.variableName))], class: 'cmt-def' },
  { tag: [t.className, t.definition(t.className)], class: 'cmt-cls' },
  { tag: [t.propertyName], class: 'cmt-prop' },
  { tag: [t.self, t.special(t.variableName)], class: 'cmt-self' },
  { tag: [t.operator, t.punctuation, t.bracket], class: 'cmt-op' },
]);

export function codeEditor(parent, o = {}) {
  const editable = new Compartment();
  const keys = [];
  if (o.onRun) keys.push({ key: 'Shift-Enter', run: () => { o.onRun(); return true; } },
    { key: 'Mod-Enter', run: () => { o.onRun(); return true; } });
  const exts = [
    o.lineNumbers === false ? [] : [lineNumbers(), highlightActiveLineGutter()],
    highlightSpecialChars(), history(), drawSelection(), dropCursor(), EditorState.allowMultipleSelections.of(true),
    indentOnInput(), indentUnit.of('    '), bracketMatching(), closeBrackets(), autocompletion(),
    rectangularSelection(), crosshairCursor(), highlightActiveLine(), highlightSelectionMatches(),
    syntaxHighlighting(highlight), python(),
    keymap.of([...keys, ...closeBracketsKeymap, ...defaultKeymap, ...searchKeymap, ...historyKeymap,
      ...completionKeymap, indentWithTab]),
    editable.of([EditorView.editable.of(!o.readOnly), EditorState.readOnly.of(!!o.readOnly)]),
    EditorView.lineWrapping,
    o.placeholder ? placeholderExt(o.placeholder) : [],
    EditorView.contentAttributes.of({ 'aria-label': o.label || 'Code' }),
    EditorView.updateListener.of((u) => { if (u.docChanged && o.onChange) o.onChange(u.state.doc.toString()); }),
  ];
  const view = new EditorView({ parent, state: EditorState.create({ doc: o.doc || '', extensions: exts }) });
  return {
    view,
    get value() { return view.state.doc.toString(); },
    set value(s) { view.dispatch({ changes: { from: 0, to: view.state.doc.length, insert: String(s ?? '') } }); },
    setReadOnly(ro) { view.dispatch({ effects: editable.reconfigure([EditorView.editable.of(!ro), EditorState.readOnly.of(!!ro)]) }); },
    focus() { view.focus(); },
    destroy() { view.destroy(); },
  };
}
export { EditorView, EditorState };
