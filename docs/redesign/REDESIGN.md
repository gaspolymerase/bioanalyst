# BenchAnalyst redesign — brief for Claude Code

You are redesigning the desktop app currently called **BenchAnalyst** (a CS 2680 course project). It analyzes wet-lab data (flow cytometry, ELISA, qPCR, western blot, viability…) with an AI agent and produces figures. The analysis engine works; the problem is the product: the UI exposes agent internals, the information is hard for a bench scientist to follow, and the look is cheap. This brief is the result of a design review. Follow it; where it conflicts with the code, stop and ask.

Reference mockups are in `mockups/` next to this file (see §9).

---

## 0. How to work

1. **Read the codebase first.** Then write a short plan (in chat, not a file) that maps current screens and components to the new ones in this brief, lists anything here that conflicts with the code, and asks your questions. Wait for my answers before Phase 1.
2. Work in the **three phases in §8**. At the end of each phase the app must run. Take screenshots of every stage, compare them with the mockups, and list the gaps you know about. Commit once per phase.
3. Add tests for anything that touches data: the project model and its migration, versioning and undo, and the "charts only from stored results" rule.
4. Do not add features beyond this brief. Out of scope: BioManager integration, dark mode, and writing results back anywhere.
5. Ask before any migration that rewrites or deletes existing analyses on disk.

---

## 1. Name

**Keep the name BenchAnalyst.** Do not rename anything: not the UI strings, env vars, data folders, CLI commands, bundle or log ids, or packages. A rename may come later, so keep the app name in one constant where the UI shows it.

---

## 2. Information architecture

### 2.1 Sidebar: projects

- New data model: `Project { id, name, created_at, sort_order }`, and `Analysis.project_id` (nullable). An analysis with no project lives in **Inbox**.
- Migrate existing analyses into Inbox. Never delete them.
- The sidebar shows a collapsible tree. Each project row has a chevron, a folder icon, its name and a count. Under it, the analyses appear as rows with an assay icon, the name, and a relative time ("now", "1h", "2d").
- Analyses can be dragged between projects. There is a "+" for a new project, a search, and a primary "New analysis" button.
- Bottom of the sidebar: Workflows, Lab chat, Conflicts (with its count), Settings.
- The sidebar can collapse to a 64 px icon rail.

### 2.2 Analysis page: five stages

The page is organized as five stages: **Raw data → Labeling → Analysis → Results → Figures**.

- They are shown as tabs under the title, each with its own icon and a status mark. Status is shown with symbols, never colour:
  - ✓ done
  - **!** needs attention (for example "no groups labeled")
  - underline: the current stage
  - plain: not reached yet
- A new analysis walks through the stages in order. After it has run, every stage can be opened freely.
- Editing an earlier stage marks the later ones "needs re-run" until they are re-run.

### 2.3 What happens to today's tabs and metadata

| Today | New home |
|---|---|
| turns, tool calls, model name, Steps log, citations | a **Run details** drawer, closed by default |
| Files | Raw data |
| Diagnostic plots | next to the Analysis step they belong to |
| Methods | Results, as a collapsible "Methods text" block with Copy |
| Report / Findings | merged into Results |
| Chat | the composer and History (§4) |
| Final figures | Figures (§3.5) |

### 2.4 Layout: three panes (mockup `E-ThreePane.html`)

- **Left:** the sidebar (§2.1).
- **Middle:** the stage content in a centered reading column, max width about 700 px, with the composer at the bottom.
- **Right:** the **figure panel**, about 400 px wide.
  - It is shown on Analysis, Results and Figures, and collapsed on Raw data and Labeling.
  - A header button toggles it; once the user toggles it manually, remember that choice for the analysis.

---

## 3. The five stages

### 3.1 Raw data

- A list of the uploaded files and the assay type, detected automatically.
- A preview that fits the assay: the channel list and event counts for .fcs, a plate map for plate assays, a Ct table for qPCR.
- **Data checks**: missing wells, saturation, too few events, and so on. Any problem puts a **!** on the stage tab and lists the issue.

### 3.2 Labeling (checkpoint 1)

- A sample table with these columns: sample name, group/condition, replicate type (biological or technical), control role (none, unstained, FMO, isotype, blank, standard), and units.
- For plate assays, also a visual plate map. The user drags across wells to "paint" a group onto them.
- The agent **pre-fills** the table; the user confirms it. Analysis does not run on unconfirmed labels.
- No BioManager import.

### 3.3 Analysis (checkpoint 2)

- Each assay type has a default pipeline, shown as **step cards** in order. Each card has:
  - a small diagnostic thumbnail (the gate on its plot, the threshold line, the standard curve);
  - the step name;
  - its key parameter (for example "CD4-FITC > 2.8"), which can be edited in place.
- Advanced mode (off by default) lets the user add, remove and reorder steps.
- Steps can also be changed in natural language through the composer (§4).
- The user confirms the plan before compute runs.
- "Save as workflow" lets the whole lab reuse the plan.
- **Statistics**: the test is chosen from the labeled design:
  - two groups: Welch's t-test;
  - more than two groups: one-way ANOVA with Tukey;
  - pairing labeled: the paired version of the test.

  The choice is explained in one plain sentence, and the user can override it.

### 3.4 Results (mockups `E-ThreePane.html`, `J-History.html`)

From top to bottom:

1. **Key finding**: one sentence written from the stored numbers, for example "CD4⁺ T cells were 30–50% of lymphocytes across the 3 samples."
2. **Per-sample stat cards**. Each card has the sample's colour dot (the same colour as in every figure), the sample name, and a large number with its unit.
3. **Statistics**: the test, the plain-language reason for it, and the p-values.
4. **Callouts** for anything that blocks the results being interpreted, each with an action. Example: "No groups labeled, so no statistical test was run → Label groups".
5. **How it was analyzed**: a horizontal strip of step cards with thumbnails, and an "Edit steps" link.
6. **Methods text**: collapsible, with Copy.
7. The **composer** at the bottom.

### 3.5 Figures (mockup `H-Figures.html`) — Phase 3

The Figures stage is a **Figma-like editor for the whole figure**. The figure is a page, sized to the journal, and the user arranges and annotates it freely.

**Two kinds of objects on the page:**

- **Data panels**: charts linked to stored results. They can be moved and resized freely. Their contents (marks, axes, legend) are styled in the inspector, not drawn by hand, and they redraw automatically whenever the results change. The user cannot drag a bar to a different value.
- **Free objects**: text, arrows, lines, rectangles and ellipses, significance brackets, and images (microscopy, blots, schematics). The user draws, moves and styles them by hand.

**Anchoring**: an annotation can be attached to a data element, such as a bracket between two groups, an arrow to a point, or a label to a bar. Anchored annotations follow that element when the data redraws. Unattached annotations stay where they are put. If a re-run removes the element an annotation is attached to, the annotation is flagged in the figure check; it is never deleted silently.

**Canvas behaviour:**
- pan and zoom;
- rulers in mm, and a grid;
- snapping to the grid and to other objects, with smart alignment guides that show spacing;
- align and distribute;
- multi-select, group/ungroup, lock, hide, and z-order;
- copy, paste and duplicate, and copy/paste style;
- undo and redo;
- keyboard tools: V select, T text, A arrow, L line, R rectangle, O ellipse; Shift constrains angles and proportions;
- **panel letters** are placed automatically (a, b, c…) but can be dragged, and they renumber when panels are reordered.

Text is set in **pt** at print size and uses the journal preset's font. The figure check covers free text and annotations as well as the charts.

The composer can also lay things out: "put c under b and align their left edges", "add a bracket between WT and KO with the p-value".

**Implementation**: keep the whole figure as one JSON scene (pages, objects, positions in mm, anchors, styles). Data panels reference stored result keys, not copied numbers. Render the scene as SVG so that export stays vector with editable text. Choose a canvas library or build on SVG yourself; justify the choice in your plan and check its licence.

The Figures stage has three panes:

- **Layers** (left): one row per object, with data panels shown as thumbnails labelled a, b, c… and free objects nested under the panel they sit on. Rows can be reordered, hidden and locked. Also here: "Add panel" (a chart from stored results), image import, and a hint that panels can be added from the composer.
- **Page canvas** (middle): the figure page at real journal size on a grey backdrop, with a size chip such as "183 mm · double column", and a small floating toolbar for the tools above. Clicking any element (a panel, an axis, the legend, a bar group, a text box, an arrow) selects it and opens the matching inspector section.
- **Inspector** (right). For a free object it shows position and size in mm, stroke, fill, text, and the anchor. For a data panel it shows these sections:
  - **Journal style** presets.
    - Nature: 89 mm single column / 183 mm double column; Helvetica or Arial; text 5–7 pt; panel labels 8 pt, bold, lowercase.
    - Cell and Science: check the current specs against each journal's author guide before encoding them. Do not guess.
    - Lab: a custom style the lab saves.
  - **Colours.**
    - Default: Okabe–Ito (`#0072B2 #E69F00 #009E73 #CC79A7 #56B4E9 #D55E00 #F0E442 #000000`).
    - Also: Tol bright, Viridis (continuous data and heat maps only), and grayscale.
    - **Each sample or group keeps one colour in every panel**, and the Results cards use the same colours.
  - **Show the data as**: bar + dots, dots + mean, box, or violin.
    - When n < 10 per group, recommend dots + mean.
    - Always draw the individual points.
  - **Error bars**: none, SD, SEM or 95% CI. Whichever is chosen is always written into the legend. With n = 1, error bars are disabled and the reason is shown.
  - **Axes**: min, max, tick step, title, log scale, axis break.
  - **Legend and text**: position, on/off, font, sizes.
- **Figure check**: a live checklist with ✓ or !. It checks that:
  - all text is within the preset's size range at print size;
  - the palette is colour-blind safe and colours are consistent across panels;
  - bars start at zero;
  - every point is shown;
  - error bars are defined in the legend;
  - there is no pie or 3D chart without a warning (offer "Try a stacked bar" as a suggestion, never a block).
- **Export**: PDF and SVG as vector with editable text, and PNG at 300 or 600 dpi. Panel letters are added automatically. Legends are generated from the stored numbers, with "Copy legends".
- The design follows *Ten Simple Rules for Better Figures* (Rougier et al., 2014): one message per panel, don't trust the defaults, use colour on purpose, don't mislead, no chartjunk.

---

## 4. The assistant (composer, models, live edits, history)

### 4.1 Composer

- The composer is **centered at the bottom of the middle column**, on every stage.
- Bottom-left: an attach "+", a context chip ("On: Results"), and **History · n**.
- Bottom-right: the **model picker** and Send.
- A message is either a question (it gets an answer and changes nothing) or a change request (it produces a versioned edit, §4.4).

### 4.2 Model picker (mockup `F-SideChat.html`: use only its open model menu, not its right-hand chat layout)

The menu lists three providers, each with a status:

- **Claude Code**: detect the `claude` CLI on the machine and whether it is logged in. Run it headless.
- **Codex**: detect the `codex` CLI and its login state. "Sign in" launches the CLI's own login flow.
- **Local model**: the OpenAI-compatible endpoint (SGLang, vLLM, Ollama) from Settings. Keep the existing validation: this machine or the lab network only, no public addresses, port 30000 refused. Show the model name and the port.

The status for each is one of Ready, Not signed in, or Unreachable. **The app never stores API keys.** The menu ends with "Add a local endpoint…", which opens Settings.

### 4.3 While an edit runs (mockup `I-LiveEdit.html`)

- A **status card** grows above the composer, attached to it. It shows:
  - a spinner and the user's instruction;
  - the elapsed time;
  - a **Stop** button;
  - a step checklist (✓ done, ● running, ○ waiting), for example "Read stored results · 3 values → Drawing panel c → Write the legend → Run the figure check".
- **The element being changed is marked in place**:
  - a 2 px dashed ink outline with a label such as "Drawing panel c…";
  - a preview that fills in as the edit progresses;
  - the rest of the page dimmed slightly but still usable.
- The stage tab that holds the change shows a pulsing dot, so the user knows where the change is happening from any stage.
- The composer stays usable; messages typed now **queue** and run after the current edit.

### 4.4 After an edit (mockup `J-History.html`)

- **Every change request creates a version**, with a snapshot of labels, pipeline, results and figure spec. Every version can be undone and restored.
- Changed elements keep a solid outline and a "New · just now" badge until the user views them or sends the next message. The stage tab shows "1 new".
- The figure panel has a **Before / After** toggle for the latest change.
- **History drawer**: "History · n" in the composer opens a sheet upward from the composer. Each turn shows:
  - the time;
  - the user's words, in quotes;
  - a one-line summary;
  - **change chips** ("+ Figures · panel c", "Analysis · step 3 threshold");
  - Undo and Show.

  Turns that only answered a question say "Answer only · nothing changed". The newest turn is highlighted.
- **Full-page History**: an "Open full history" button opens a full-page view for the analysis. It shows every turn and version, can filter by stage or by "changes only", and gives per-version before/after and restore.

### 4.5 Rules the agent must follow

- **Charts and numbers created from chat may only use stored results.** If a request needs numbers that have not been computed, the agent proposes an Analysis step, the user confirms, the step runs, and only then is the chart drawn. Enforce this in code (figure specs can only reference stored result keys) and add a test for it.
- The agent may suggest a better chart type (a pie becomes a stacked bar, a bar of n < 10 becomes dots + mean) as one sentence plus a button. It always does what the user asked.

---

## 5. Visual system: black-and-white app, colour figures

The **app chrome is monochrome**. Colour appears **only in the data** (figures, sample dots). Token names follow the user's other app, BioManager, so a theme can be swapped in later.

### 5.1 Colour tokens

| Token | Value | Use |
|---|---|---|
| `--color-surface` | `#FFFFFF` | content, controls |
| `--color-sidebar` | `#F7F7F8` | sidebar, rail |
| `--color-recess` | `#F5F5F7` | callouts, stat tiles |
| `--color-fill` | `#F2F2F7` | segmented controls, chips |
| `--color-sand-200` | `#E5E5EA` | light dividers, card borders |
| `--color-hairline` | `#D2D2D7` | field and composer borders |
| `--color-muted` | `#66666B` | secondary text (4.5:1 on all greys above) |
| `--color-ink-soft` | `#48484A` | tertiary labels, icons |
| `--color-ink` | `#1D1D1F` | text, primary buttons, outlines, status marks |

- There is no accent colour. Primary buttons are ink with white text.
- Status is shown with symbols (✓ ! ●) and outlines, never with colour.
- Light mode only for now, but every colour must go through a token.

### 5.2 Type, shape, icons

- **Fonts**: Geist for the UI; Geist Mono for numbers, file names and parameters. Figures use Arial or Helvetica (from the journal preset).
- **Type scale**:

  | Element | Size |
  |---|---|
  | Body | 14 px |
  | Secondary | 13 px |
  | Section labels | 12 px, semibold, uppercase |
  | Analysis title | 24 px / 600 |
  | Key-finding sentence | 22 px / 500 |
  | Stat numbers | 28–30 px / 600 |

- **Radius**: 8 px controls, 12–16 px cards, 18 px composer, 26 px floating sheets.
- **Shadows**: `xs 0 0 0 .5px rgb(0 0 0/.06), 0 1px 1px rgb(0 0 0/.04)`; `md 0 0 0 .5px rgb(0 0 0/.07), 0 4px 12px rgb(0 0 0/.08)`; `pop 0 0 0 .5px rgb(0 0 0/.1), 0 16px 48px rgb(0 0 0/.22)`.
- **Icons**: one stroke icon set (Lucide or equivalent), 16–18 px, stroke 1.75–1.9. Every stage and every assay type gets its own icon. No emoji.
- **Accessibility**: hit targets at least 36 px (44 px for primary actions), text contrast at least 4.5:1, real `<button>` and `<label>` elements, `aria-label` on icon-only buttons.
- **Copy**: use the language of the bench — samples, conditions, controls, gates, plates. Avoid engineering terms (runs, tool calls, backend) outside Run details and Settings.

---

## 6. Settings

- **Model**: the three providers from §4.2, with their status and sign-in.
- **Local endpoint**: keep the current fields and validation.
- **Analysis engine**: the current status, address, process, data folder, Python venv and log, plus Restart and Open log. Keep all of it, under an "Advanced" heading.
- **Figure defaults**: the default journal style and palette.

---

## 7. Data and code notes

- Versions (§4.4) need storage. Propose a scheme, for example snapshot rows or files in the analysis folder with a parent pointer, and describe it in your plan.
- The figure spec must be data that references stored results, not code, so panels can be redrawn after any change.
- Keep the analysis engine's API stable where possible, and put the new UI on top of it.

---

## 8. Phases

**Phase 1 — Shell and visual system**
- Tokens, fonts and icons.
- The app name in one constant (§1).
- Project model, migration and sidebar tree.
- Three-pane layout with the collapsible figure panel.
- Stage tabs with status marks.
- Run details drawer.
- Settings reorganized.

**Phase 2 — Stages and assistant**
- Raw data, Labeling, Analysis and Results content (§3.1–3.4), including both checkpoints and the statistics choice.
- Composer, model picker and provider detection.
- Live-edit status card and in-place marks.
- Versions, undo, history drawer and full-page history.
- The stored-results rule, with its test.

**Phase 3 — Figures** (the largest phase; split it into 3a and 3b)
- **3a:** the scene model, the page canvas with free move/resize of panels, snapping and guides, layers, the inspector for data panels (journal presets, palettes, data display), panel letters, and export.
- **3b:** free objects (text, arrows, lines, shapes, brackets, images), anchoring, grouping and locking, keyboard tools, the figure check covering annotations, and layout and annotation commands from chat.

---

## 9. Reference mockups (`mockups/`)

These are HTML mockups from a design tool. Open them in a browser, or read the inline styles. The `<x-dc>` wrapper and `support.js` belong to the design tool; ignore them. Treat the mockups as references for **layout, hierarchy, sizes and copy**, not pixel-exact specs. All sample numbers in them are demo data.

| File | Shows |
|---|---|
| `E-ThreePane.html` | the overall three-pane layout and the Results stage |
| `I-LiveEdit.html` | an edit in progress: status card, in-place outline, pulsing tab |
| `J-History.html` | after an edit: history drawer, change chips, Undo, Before/After |
| `H-Figures.html` | the Figures stage: panels list, page canvas, inspector, figure check. It predates the Figma-like decision, so its left list becomes Layers and the canvas gains the tools in §3.5 |
| `F-SideChat.html` | **only** the open model menu (Claude Code / Codex / Local); its chat-on-the-right layout was rejected |
