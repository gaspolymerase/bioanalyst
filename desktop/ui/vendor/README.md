# Vendored code

`codemirror.js` is CodeMirror 6 (MIT, https://codemirror.net), bundled into one ES module with esbuild so the app,
which has no bundler, can load it as a plain file. It exports `codeEditor(parent, options)`, the Python editor of
custom steps and the notebook (`codemirror-entry.js` is its source), and `EditorView`, `EditorState`.

| Package | Version |
|---|---|
| codemirror | 6.0.2 |
| @codemirror/view | 6.44.3 |
| @codemirror/state | 6.7.6 |
| @codemirror/commands | 6.11.2 |
| @codemirror/language | 6.13.1 |
| @codemirror/autocomplete | 6.20.4 |
| @codemirror/search | 6.7.3 |
| @codemirror/lang-python | 6.2.1 |
| @lezer/python | 1.1.21 |
| @lezer/highlight | 1.2.5 |
| style-mod | 4.1.5 |
| esbuild (build only) | 0.28.2 |

Their licence texts are in `codemirror-LICENSES.txt`. To rebuild: `sh desktop/ui/vendor/build-codemirror.sh`.

CodeMirror writes its styles into a `<style>` element, which the app's CSP (`style-src 'self'`) refuses; the entry
replaces style-mod's `StyleModule.mount` so the same rules go into one constructed style sheet the document adopts
(allowed). The colours come from `editor.css` through the app's CSS variables.
