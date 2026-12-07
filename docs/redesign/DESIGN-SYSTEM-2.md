# BenchAnalyst design system 2 (2026-12-03)

Why: the user's review of the running app ("a disaster, like an unpolished one").
- Raw data showed only file names.
- A separate "Assistant" box sat on Labeling and on the flow board, beside the chat.
- The chat composer floated over the content.
- Section labels were all in capitals.
- Analysis steps were identical rounded cards, each with one monospace parameter chip.
- A generic flask stood in for the logo.
- There was no drag-to-group labeling (option B was never built).
- Adjusting an analysis was separate from seeing its result.

This file is the contract for the rebuild. Every UI change follows it.

## Subject, audience, job

- **Subject:** BenchAnalyst, an analysis bench for wet-lab biology. Raw instrument files go through labelled samples and analysis steps to checked results and figures, with a local model doing the work through vetted tools.
- **Audience:** bench scientists (graduate students, postdocs, PIs) who know their assay, not code.
- **Primary job:** turn raw data into numbers and figures they can trust and trace, while staying in control of every decision.

## Colour (from the app icon: navy enzyme, sky-to-cerulean ground, pale DNA strands)

| Token | Light | Dark | Use |
|---|---|---|---|
| `--paper` | `#FBFCFE` | `#0B1726` | page background (cool white, never cream) |
| `--surface` | `#FFFFFF` | `#12233A` | panes, previews, the composer |
| `--wash` | `#EEF5FC` | `#1A3150` | selected rows, drop targets, hover |
| `--rule` | `#DCE4EE` | `#28405F` | hairlines between panes and rows |
| `--ink` | `#102A4C` | `#E6F0FA` | text |
| `--ink-2` | `#4A5D78` | `#A9BCD3` | secondary text, icons |
| `--action` | `#173A6B` | `#8CC4F5` | primary buttons, links, focus ring (the enzyme navy) |
| `--strand` | `#3E8FD6` | `#5AA9EC` | the active stage, the selected step, data selections, progress |
| `--strand-soft` | `#CFE7FA` | `#24476E` | the strand motif's second chain, subtle fills |
| `--sig-block` | `#B42318` | `#F97066` | blocking findings only |
| `--sig-warn` | `#A15C07` | `#FDB022` | warnings only |
| `--sig-ok` | `#2F7D4F` | `#6CE9A6` | passed checks only |

- **Data colours** stay Okabe-Ito (colour-blind safe). They are for data marks only: never chrome, never buttons.
- Colour always means something:
  - navy: you can act;
  - cerulean: this is selected or active;
  - data colours: data;
  - red and amber: findings.

  Nothing is coloured for decoration.

## Type

All fonts are bundled locally (the app's CSP forbids remote fonts), OFL-licensed, with their licence files in `desktop/ui/fonts/`.

- **Instrument Sans** (variable): the whole interface.
  - Sizes 12, 13, 14 (body), 16, 20, 28 px; weights 400, 500, 600.
  - Tabular numerals (`font-feature-settings: "tnum"`) wherever numbers line up: tables, parameter values, results.
- **Source Serif 4** (variable): reports, methods paragraphs and other long reading.
  - 15-16 px, line-height 1.6, measure at most 72 characters.
- **Geist Mono** (already bundled): only for code (custom-step code), file paths and IDs.
  - Never for labels, parameter names or values.

**Rules:**
- No all-caps section labels: sentence-case headings, 13-14 px, semibold, ink.
- No "A · B · C" meta strings: separate small fields, or plain commas.
- No "→" on buttons; buttons say exactly what they do ("Apply as new version").
- Parameter names appear as words ("Neuropil correction"), with the code name only in a tooltip or the Steps detail.

## Layout

```
+ rail 240 -------+ workspace ---------------------------------------------------+
| logo  BenchAn.  | Title of the analysis                    Version 3 v  Share   |
| + New analysis  | (stage strand) Raw data -- Labels -- Analysis -- Results -- Figures |
| Projects        |----------------------------------------------------------------|
|  Inbox          |                                                                |
|   analysis ...  |   stage content, using the full width                         |
|                 |                                                                |
| Workflows       |----------------------------------------------------------------|
| Public data ... | [ attachments ] [ On: Analysis, Find the cells ] [ text ... ] [+] [send] |
+-----------------+----------------------------------------------------------------+
```

- **The composer floats over the bottom of the workspace** (the user's call, 2026-12-05; it was a docked last row before). It is a raised card centred over the stage (not over the figure pane), at most 780 px wide, radius 14 px (`--radius-float`), with a soft shadow (`--shadow-float`), the content visible around and behind it. Every stage keeps room for it at its end: the card's live height is `--cmp-space` (composer.js measures it with a ResizeObserver) and is the bottom padding of every scrolling stage pane, so the last line always scrolls clear of the card, also when the thread above it is open. It's the only chat surface: no assistant boxes anywhere.
- **The stage strand is the one memorable element.**
  - The five stages are a real sequence, so they are numbered and connected.
  - It's drawn as two thin chains, `--strand` and `--strand-soft`, that are zipped for stages not yet done and part as stages complete. A small navy mark sits on the current stage, echoing the enzyme in the icon.
  - It's thin and quiet otherwise. Each stage shows its state (done, needs attention, running) in words on hover and for screen readers.
- **Everything else is quiet:** hairline rules between panes, cards only where the content is visual (file previews, figures), one corner radius for controls (6 px) and one for panes (10 px).

### Raw data

- A grid of file previews, not a list of names. Each kind of file gets a real preview:
  - images: a thumbnail;
  - movies / z-stacks: the mean image plus a frame or plane scrubber;
  - tables / plate files: the first rows, or the plate as a heat map;
  - FCS: a two-channel density plot and the channel list;
  - h5ad / 10x: cell and gene counts, obs columns, sample column;
  - count tables / protein tables: dimensions and the first rows;
  - gels / blots: a thumbnail;
  - Markdown / PDF sheets: rendered text.
- Selecting a file opens a large preview on the right, with its metadata (dimensions, channels, pixel size, frame rate) and the data checks that concern that file.

### Labels (stage 2)

- **Board (default) and Table views.**
- **Board:** one column per value of the comparison field (e.g. WT, KO, and "Not assigned").
  - Sample chips are dragged between columns. Shift/Cmd selects several, dragged together.
  - Columns can be added, renamed and removed. Chips carry the sample name and a small preview, and a menu for role (control, unstained, standard...) and pairing.
- **Plate assays** also get the plate map: pick a group, then drag across wells to paint it.
- **One toolbar row:**
  - "Compare" (field) and "Then by" (optional second field), as quiet selects;
  - "Add field";
  - a "Roles and pairs" switch;
  - on the right, only when they exist: "2 suggestions from the model", with "Accept all" and "Review".

  Model suggestions are chips with a dashed outline until accepted.
- **Corrections in words go through the composer.** "m3 and m4 are WT" previews the change on the board (chips highlighted where they would move). Accept or Discard sits in the board's header, and nothing changes until accepted.

### Analysis (stage 3): the bench

```
+ Steps 280 ----------+ Result of the selected step ------------+ Adjust 320 ---------------+
| 1 Load the movie  ok |                                          | Neuropil correction       |
| 2 Correct motion  ok |   the step's figure or table, large,     |  0.7  [-----o---]         |
| 3 Find the cells  *  |   re-drawn on every change (dry run,     | Baseline window  60 s     |
| 4 Measure traces     |   nothing saved)                         |                           |
| 5 Detect events      |   Before / After                         | Effect                    |
| ...                  |                                          |  19 -> 17 cells kept      |
|                      |                                          |  event rate 15.1 -> 14.2  |
|                      |                                          | [Apply as new version]    |
+----------------------+------------------------------------------+---------------------------+
```

- **Steps:**
  - plain-language names ("Find the cells", not "Detect rois");
  - one line of what the step did, with its key result ("19 cells, 3 flagged as not cell-like");
  - its status.
  - A repeated step (e.g. two "Summarize" calls) is shown once with how many times it ran, or each with what differed.
- **Result:** the selected step's own figure or table at full size. It updates live as parameters change (a dry run: nothing is saved until Apply).
- **Adjust:** the step's parameters with plain names, units, valid ranges, the default, and one sentence on what each changes. The effect on key numbers is shown as before -> after. "Apply as new version" saves.
- **Model suggestions:** when the scientist doesn't know what to change, they say what they want in the composer ("the cells near the edge look missed", "I want fewer false events").
  - The model proposes which step and parameters to change and why, as a suggestion in the Adjust pane, already previewed in the Result pane.
  - It can also apply directly when asked ("change it for me"). Every suggestion is validated against the parameters' ranges.

### Figures: style controls (2026-12-05 review)

- **Format** holds the journal format (size rules: one segmented row of six, the rules folded under it) and the
  **chart type** of the selection. The types a panel's stored data suit are compact chips (a small drawing and the
  name); the others are listed under them with the reason, never drawn. Chart types are figure edits (`show_as`,
  `figcharts.py`): a new version, Undo takes it back, the figure check runs.
- **Palettes are strips** (`desktop/ui/palettestrip.js`): one bar of contiguous blocks with the name under it, hex on
  hover or keyboard focus, one selected ring (`--strand`). The same component in the Figures inspector, the match card
  and Settings. Groups are tabs: 2–4 groups, categorical, your examples; sequential and diverging maps appear only where
  a shown panel draws one. Every categorical palette is checked with the dataviz validator's rules (`palettes.py`) and
  carries a label for each check it fails; "Not colour-blind safe" is the only badge on a strip.
- **One colour picker** (`desktop/ui/colorpicker.js`): a swatch button the shape of a strip block opens a popover with a
  hex field, OKLCH tints and shades, analogous and complementary hues, the palette lighter and darker, and recent
  colours. Never the native `<input type=color>`.
- **Copy** sits beside every figure (`desktop/ui/figcopy.js`): a 300 dpi PNG plus the SVG where the clipboard takes it;
  "Copy data" puts the panel's stored values on the clipboard as tab-separated text.

### Composer and attachments

- **Floating** (see Layout), with a context chip naming the stage and the selection ("On: Analysis, Find the cells"), the input, an attach button, History, the model menu and send, in that order. On the experiment page and under the start sheet it is the same card: it answers about a folder before any analysis exists.
- **Every message is routed first** (a small fast model call, thinking off; simple rules when no model answers): a question, a change, a command (run, stop, open a stage), a mix, or the answer to the agent's question.
  - A question is answered by the model from what the stage shows (the sheet, the assay, the files and their previews, the labels, the run's steps, findings, stored values, report and methods, the selected step or file), never with "Not changed". Every number is a cited stored value (the report's clickable citations) or one the model was given; an answer that breaks this is sent back once, and a number still unsupported is left out and marked "not verified".
  - When the answer needs a computation not done yet, it says so and offers it as one button through an existing path (a labels proposal, a bench suggestion, a steering message, a change request, the start sheet's question).
  - A change goes to the stage's own proposal flow, as before; a change the stage cannot read is answered as a question instead.
- **The thread** floats with the composer, directly above it, as a matching card: one conversation, one place to answer.
  - Answers: the model's reasoning streams in quiet secondary text, then the answer; when done the reasoning collapses to "Thought for 6 s" (opens on click).
  - The agent's work while it runs: one line per phase ("Worked through 12 steps · 2 min"), the current one with a one-line ticker of the live reasoning. The steps and their reasoning open on click, or when the thread is stretched past 300 px by the drag handle on its top edge (the height is remembered).
  - Every moment the agent needs the scientist is a message in the thread: its question, with the options as quick replies (the composer becomes the answer box, "Answering: ...", and the question stays pinned at the top until answered); a review checkpoint or a decision, with a compact preview and a button to its card in the stage (what is decided there is echoed back); findings not handled in the report; the run finishing, stopping or failing; a hand-over or take-over. There is no separate question box.
  - The scientist's messages to the running agent appear in the same thread.
  - Quiet and collapsible: a single line when collapsed, about a third of the window at most when open (unless stretched), its own scroll, the line is a button (Escape collapses it), the handle moves with the arrow keys, and no motion with reduced motion.
- **Attachments:**
  - files are picked or dropped onto the composer and appear as chips above the input (name, size, kind);
  - kinds: data files (added to the analysis as a new version of its data), papers and methods (PDF, DOCX, MD), example figures (images), tables;
  - the stage handler decides what to do with them, and the default is "as context for the model".

## Principles

1. The data is the hero. Previews, figures and plots are large; chrome is quiet.
2. Every change shows its consequence next to the control before it is saved.
3. One place to talk: the docked composer, aware of the stage and the selection.
4. Bench words, not code words.
5. Colour carries meaning, never decoration.

## Shared contracts for the builders

- **`desktop/ui/composer.js`** (built by the shell build):
  - `registerStageHandler(stage, { placeholder, contextLabel(ctx), onSubmit(text, attachments, ctx) })`;
  - `setContext(partial)` (e.g. `{ step: 3, op: 'calcium_detect_rois', label: 'Find the cells' }`);
  - `onAttachmentsChange(cb)`.

  Unhandled stages use the existing chat and revise flow. Every message is routed first (ask.js, `POST /api/ask/stream`): `onSubmit` only gets changes (and the change part of a mixed message), with `ctx.routed`; it returns `{ refused, message }` when the stage cannot read it as a change, and the router answers it as a question instead.
- **`desktop/ui/ask.js`**: the router (`routeMessage`), the thread (`syncStrip`, `followRun`), served by `web_ask.py` (`POST /api/ask/stream`, `GET /api/runs/{id}/live`, `POST /api/runs/{id}/stop`).
- **Attachments API:** `POST /api/runs/{id}/attachments` (multipart) returns `{ id, name, size, kind, path }`; files are stored under the run's `attachments/`. `GET` lists them.
- **Tokens:** only the CSS variables above, defined once in `app.css` by the shell build (plus `--radius-float` and `--shadow-float` for the floating composer and its thread). Other builds use the variables and keep their own CSS files.
- **Brand assets:** in `desktop/ui/brand/`:
  - the flat icon SVG, light and dark;
  - the sidebar mark at 28 px;
  - a simplified small mark (the enzyme and the two parted chains) for 16-32 px;
  - the favicon;
  - the Tauri icons regenerated from the same source (`desktop/src-tauri/icons/`).
