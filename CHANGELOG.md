# Changelog

## Unreleased

Schematics: experiment designs, gene and protein maps, working models, concept figures, graphical abstracts and
claim-and-evidence figures, drawn from their logic and from how the journals draw them.

- **A figure is a spec, not a drawing.** You (or any model) say what is in it and how the parts relate. Layout engines
  place everything, so the figure restyles in one click and every element stays a named, editable SVG group with real
  text. Drags, relabels and recolours are kept across relayouts. The exported SVG carries its spec and opens again
  fully editable. See `docs/SCHEMATICS.md`.
- **Seven styles** (conjecture, nature, cell, science, line art, soft 3-D, dark), plus lab styles measured from a
  figure you drop in.
- **About 330 parametric elements**, including SBOL Visual genetic parts. Openly licensed SVG icons can be imported;
  they are sanitized and credited automatically.
- **Journal checks** on every render: text size, line weight, colours, deuteranopia, contrast, label overlap and page
  height.
- **Describe it.** The model writes or changes the spec from a sentence. Its reply is repaired and checked, and sent
  back once with the problems listed, so small local models work.
- **Drawn by the journals' rules.** The layouts follow a study of 119 schematic figures from 95 Cell, Nature,
  Science-family papers (`docs/SCHEMATICS-DESIGN-STUDY.md`, each rule cited by PMCID):
  - connectors run straight or at right angles; splits run along a spine; curves are kept for feedback, or on
    request;
  - construct labels are centred in their boxes, every part is one height on one baseline, and maps are flat;
  - fusion constructs are drawn as abutting boxes;
  - gene maps carry numbered exons, loxP/FRT triangles, mutations and region brackets;
  - protein maps carry boundary numbers;
  - receptors, GPCRs, G proteins, channels and transporters are redrawn domain by domain; a target gene sits on
    its DNA line;
  - experiment timelines have periods in lanes, axis breaks, sampling-dot rows and bracketed readouts.
- **Three journal styles, each measured from 50 papers of that journal**: `cell`, `nature` and `science` (new).
  They differ in manner, not only in colour: Cell holds things in tinted cards with coloured titles, Science in
  white boxes with a thin keyline, Nature in nothing at all. Figures in the `nature` style look different from
  before. Each style was then tested by re-drawing ten published figures of its journal and comparing
  (`docs/SCHEMATICS-DESIGN-STUDY.md`).
- **Layouts those journals use, found by that comparison:**
  - experiment: sources that converge, arms that branch and rejoin, brackets over steps, icons sized from the
    page; timelines with free ticks, boxed events above and below, a lane per group, dose marks, a phase band;
  - sequence: flat domains that touch, site labels fanned on leaders, deletions and insertions, a genome track
    with a ruler, two maps on one line, one map as the zoom of another;
  - model: one closed cell with transporters on its wall, a series of states, rings, coloured and dashed
    relations;
  - concept: stages on a ring, people as data, a number set large;
  - abstract: scenes (cells in a vessel, a tissue in two zones, a cell in two states, rooms of named people, with
    arrows between the kinds inside), a grid of drawings and scores, a mechanism strip, tracks under a timeline.
- **Closer to the page, from two more rounds of that comparison:**
  - `size.scale` draws type and elements larger on the same page, as the journals do in a panel with few
    elements; `letter` sets the panel letter;
  - parts of an element can be named on leader lines (`callouts`), in an abstract, a model or a scene;
  - scenes name each member or one, shade members one by one, set two cells in contact, and keep every label
    clear of cells, arrows and the frame;
  - abstract items can be a meter on a scale, a box of words, or a complex as its named parts docked together; a
    panel can hold a sequence map under its drawings;
  - sequence maps hold up in a 57 mm column, and a fusion can stand on end through a membrane;
  - an experiment can be a workflow that feeds a timeline, or several timelines stacked (two studies), with
    step headings on bars, named outputs and line-art icons; in a lane timeline the early times spread over
    the lanes' words;
  - a model writes a transporter's side reactions on the transporter, lets a relation end on another relation,
    gathers sources with a brace, numbers steps, and docks a binder under its receptor;
  - a receptor's loop can be posed, with labelled sites and a ligand in the pocket, so a state series can carry
    its result in the part that moves; an entity takes a `size`;
  - any element takes a `pose` (embryo stages coloured by lineage, a mobile element with its target site and
    cuts, genes switched on or off on one line);
  - scene members can be placed, a contact carries its label, and an abstract item takes a `size`, so one
    animal or cell can carry a panel; panels can be drawn with no cards (`panel_style: "none"`); one map can
    run under all the panels (`under`);
  - labels are no longer hyphenated; enlarging with `size.scale` never re-arranges a figure, and a scale the
    page cannot hold is stepped down with a note; a cycle in a narrow column grows taller until its arrows
    have room;
  - a workflow of up to seven steps stays one row; timeline events take a side and a size, and a device is
    drawn over its span of the axis; brackets nest; the title can be drawn; parts take their own letter;
  - relation labels in a model place themselves clear of everything else, and a closed cell is laid out in
    the order it is declared, with a flagellum and a crossed-circle mark;
  - names are fitted inside narrow sequence domains before they leave them, domains take a keyline, and an
    enveloped virus can draw its four proteins apart;
  - a saved schematic is read and drawn the same when it is opened again (a words-only item or step, a
    content's zone, a scene's links, row colours, a gathered arrow, a declined ruler were read differently the
    second time);
  - a cycle leans its stages to the sides and keeps long drawings large; a follicular dendritic cell is a
    branched cell with antigen at its tips; emitted dots are a close cloud round their member.
- **Round five of that comparison:**
  - about thirty elements new or redrawn, each with poses: a receptor from the side as a helix bundle, a mouse
    cut open on one organ, a ruffled macrophage, a strip of epithelium, a shaded virion, shaped protein
    subunits, capped and tilted flasks, a plain plasmid ring, round tubes, a cut bone, micrograph tiles, RNA
    folds; a pose reaches the drawing in every kind;
  - an experiment draws an apparatus as a plan (chambers, channels, measured spans), clusters a dose series on
    stacked timelines, and lets staged icons grow along the axis;
  - a sequence map stands motifs on the bar as boxes under a dotted bracket, prints both residues at a
    boundary, tiles overlapping fragments, and hangs a promoter under its gene;
  - a model fills a closed cell from wall to wall, draws molecules inside one cell as a cartoon of groups and
    complexes, and names a ligand on its own leader;
  - an abstract's zoom can hold a free diagram with an inset network and its key; a scene takes any element
    as its frame; Cell's plainer panels, statistic and chart items.
- **Round six, worked from what each figure still lacked:**
  - elements in the journals' own manner: actin as a rod, a thin-walled blastocyst, a cut piece of bone, a
    side-view sorter, a gel with a ladder, open RNA folds, confluent micrographs, named receptors on a cell,
    a shaded virion with its proteins, shaped subunits with a halo; and small editorial pictures (people in a
    park, at home, at play), pictogram signs, a hand;
  - an experiment step holds two drawings or a row of its own, names stand under their icons in bold, dose
    marks pack edge to edge, a timeline takes a set share beside a workflow;
  - sequence maps seat motif boxes at measured sizes, hang a second zoom row, set a drawing beside its region;
    a cycle writes a stage's name inside its drawing, in clear ground between its lines;
  - a model honours its subject's size, draws a gene on its locus, and gives a closed cell a double wall,
    heavier arrows and pinned places; a pinned cell keeps one arrangement at any scale, with routed and bent
    arrows.
  - a graphical abstract's panel can be composed freely: drawings at any size and angle, piles of cells,
    curved and right-angled arrows, arrows that land on arrows, tinted regions, links across panels; scenes
    tint the two halves behind one cell, cells in contact show their receptors meeting, a gauge stands in
    its own box, bands run flat across the page, and a square page stays square.
- **Round seven, one thing a figure** (what a reader of the journal would stop at):
  - drawings of their own kind: mitochondria with cristae and damaged, a flat two-tone rodent, viruses with
    faces, fuller plants, a capped proteasome, culture devices, a columnar epithelium, a node-and-edge
    network, an open-ring virion, a speckled fluorescence field, an ensemble of faint loops under a receptor;
  - subjects at their size: staged embryos taller than a day is wide, plants that grow into their band,
    larger receptor-bearing cells;
  - arrangement: headings in one row along the top, sources that share an arrow, a ring laid on a rectangle
    with arcs alike, numbers kept on one level, wall names clear of their neighbours, arrows from one entity
    to the columns of a grid, a strip that is a free diagram.
- **Round eight, the whole list and the page's proportion** (Science's shallow strips first):
  - pages no deeper than the original's: a workflow that starts at the letter's line, event names at the axis
    on hooked arrows, a zoomed row beside a site name, a key beside its subject with the map lifted under it,
    a tissue strip that runs off its cell on a graded wash;
  - statistics as entities with a small unit sign, scenes that place themselves, a headline with a figure in
    the line, tinted number discs, a compact block of repeated stages;
  - shaded protein parts and larger complexes, a long locus loop, loose ensemble strands, relations that keep
    clear of names; docked assembly parts, a ruled panel, names never broken inside a word;
  - elements: a filament network that fills its cell, upright and turned embryos, a flat rod, a hunched
    rodent, a flat figure with arms out, short pills, a hairpin in a virion, key marks, a dose mark.
- **Round nine, defects the comparisons showed**: an arrow in a cartoon row keeps a least length; scene
  members without a place are drawn beside placed ones; a small chart takes tick values; timeline lanes barely
  taller than their marks; a chain step left blank; in a columnar epithelium the rods end above a senescent
  cell and its name stands below-right of it.
- **Text is measured the same everywhere**: Helvetica's widths are kept in the code, so a figure is laid out
  the same where matplotlib is not installed (before, a flat average was used there).
- **Sub- and superscripts** in any label (`T_{FH}`, `Ca^{2+}`), and wrapping that never cuts a name.
- **New elements**, among them plant stages, a plain round cell, a culture tube, a building, a hospital
  and a train.
- **Concept figures** replace the plain concept flow: stage cards with header, icon and caption, boxed labels on
  the arrows, phases in dashed frames and a take-home line.
- **Graphical abstracts**, a fifth kind: Cell's square first-page working model, laid out from a study of 78
  graphical abstracts from Cell itself (2021–2025, PMC open access; each rule cited in the study doc).
  - Six arrangements chosen from the content: bands, compare, flow, zoom, timeline and hub.
  - Conditions side by side line their elements up, with a table of outcomes (up, down, doubled arrows, crosses,
    "+++", or bars) between them.
  - Panels read in order are joined by broad block arrows. A zoom draws a callout into a detail panel, which can
    hold a whole working model.
  - Also: counts as rows of pictograms, numbered steps, no-entry signs on blocked steps, small plots, and a key.
  - A headline can be a bold line, a banner, or a causal chain with up and down marks.
  - Panel tints are measured from Cell's own abstracts. Text is checked against abstract sizes (8–14 pt), not
    figure sizes.
- **Claim and evidence**, a sixth kind (`argument`), built from a study of all 270 figures of Anthropic's Claude
  Conjectures catalog (`docs/SCHEMATICS-DESIGN-STUDY.md`).
  - Panel a draws the claim as cases side by side or stacked; panels b and c are small bar charts of evidence.
  - Items can be seen, proposed (dashed and pale), absent (a crossed box) or unknown ("?").
  - Bars carry their sample size, "control", a range, and what chance would give as a dashed bar.
  - New checks: the claim says "may", the evidence is stated flat, and every chart has a control.
  - Three templates. Panel a can also hold a whole working model, map or concept.
- **The `conjecture` style is now measured from those figures**: white ground, orange, blue, warm greys and yellow,
  one dark-grey outline, Inter, flat fills, nothing bold but a panel letter. Figures in this style look different
  from before.
- **In every style, what is proposed is drawn differently from what was seen.** A hypothesised entity, stage or step
  gets a dashed, heavier outline round a pale fill, and models and concepts that propose something carry a small
  "seen / proposed" key (`"key": false` leaves it out). Every style also names a subject, a reference, a control and
  a third colour.
- **The animals were redrawn.** Mouse, rat, zebrafish, fruit fly, *C. elegans*, the human figure and the mouse cage
  are now clean illustrations in each animal's own proportions, with soft shading and natural accents (pink ears
  and tail, blue stripes, red eyes), in every style. New: rabbit, pig, macaque, frog, zebrafish larva, mouse embryo
  and a female figure. An animal given its own colour takes it whole, so one mouse can be white, another brown or
  black. Anatomy was checked against openly licensed icon sets (Servier Medical Art, DBCLS TogoTV); nothing was
  copied or traced.
- **Journal covers were removed.** Generated motif art was not good enough to use.
- **Reading an example's content with a vision model (Qwen4) is built but switched off** until its server is set up
  (`BIOANALYST_SCHEMATIC_VISION=1`).

## 0.2.2

BioAnalyst in its own blue.

- **Blue, as its icon.** The app's colour is BioAnalyst's blue (the icon's `#3E8FD6`) instead of BioManager's teal:
  links, the primary buttons, the selected step, data selections and progress, in light and dark. Links and buttons
  keep at least 4.5:1 contrast. The sidebar and the window's tab show the blue BioAnalyst tile.
- **The notebook's UMAP cell leaves room for each panel's legend**, so cell-type names no longer run into the next
  panel.

## 0.2.1

BioManager's experiment pages open their experiment here, and BioAnalyst is a public download.

- **Analyse in BioAnalyst, from BioManager.** BioManager's experiment page (3.6 and later) opens the experiment here
  with a `bioanalyst://experiment/<id>?server=…` link: its page, with **Analyse here**. Before BioAnalyst is connected
  to that BioManager, the link shows the connect form with the address filled in, and the experiment opens once you
  connect; connected to another BioManager, it says which.
- **A public download.** The repository is public, and the disk image has one name for every version,
  `BioAnalyst-macOS-AppleSilicon.dmg`, so `releases/latest/download/` (linked from README and biomanager.org/bioanalyst)
  always gets the newest.

## 0.2.0

The desktop app gets an installer, and analyses link to BioManager's records both ways.

- **An installer for the desktop app.** `desktop/package.sh` builds `BioAnalyst.app` and a `.dmg` (about 27 MB)
  that hold no Python: they carry uv, the project and its `uv.lock`, and on the first start the app downloads Python
  3.13.7 and exactly the locked packages into `~/.bioanalyst/venv` (about 1 GB, a few minutes), showing each step and
  uv's latest line. A later start whose kit is unchanged skips this; a new version re-syncs only what changed and
  removes the old project copy. Without the internet it says so in one sentence, with Try again; what was already
  downloaded is kept. An environment the scientist chose (Settings, `BENCHANALYST_VENV`, a project `.venv`) is used
  as before, and developer builds behave as before.
- **Links to BioManager's records, both ways** (BioManager 3.4.1 and later; an older one works as before, unlinked).
  - Fetching an experiment keeps where each animal, its cage or tank and each step are in BioManager. An analysis made
    from it lists them, each linked (**In BioManager** under the run's BioManager card), and its report links each animal
    it names (#40, "mouse 40", a table's animal column) to that animal's row there.
  - The page sent back links each animal the same way and starts with **Open in BioAnalyst**, a `bioanalyst://` link:
    the app registers the scheme, and the link opens that analysis (on another computer, the experiment's folder there,
    or the experiment in BioManager's list). BioManager shows it on the experiment's page and in its project's folder.
  - A report sent back is kept with the run (`biomanager_sent.json`), so the card still says so after a restart, and it
    asks BioManager what became of it: waiting, sent back (with the reason), or approved, with a link to the notebook
    page it became.
  - In the app, a link to a web page (BioManager's) opens in the default browser; before, those links did nothing.
- **Installed copies record their commit.** The kit carries `BUILD_COMMIT.json`, so analyses made with the installed
  app record the commit (and whether the build had uncommitted changes), as a git checkout does.
- Still to do: Apple's signing and notarization (the app is signed ad hoc, so macOS asks before the first open), an
  Intel build, and Cellpose (calcium ROIs) as a choice in the app (it is installed separately, as before).

## 0.1.3

No change to the analysis code: this version adds round 4's results to the record.

- **Round 4, registered: BioAnalyst with Claude against Claude Code, on cell types**
  (`eval/CONFIRMATORY-4-RESULTS.md`).
  - **Setup:** both arms ran Claude Sonnet 5.5 at effort high, without web search, 3 runs each on 10 fresh CELLxGENE
    scRNA sets.
  - **Result: H6 not supported.** BioAnalyst 0.615, Claude Code 0.658, difference −0.043 [−0.108, +0.016],
    one-sided Wilcoxon p 0.884, BioAnalyst better on 4 of 10 sets. Non-inferiority (margin 0.10) was not shown,
    by 0.008.
  - **The narrowest gap of the four rounds.** Round 3, with the local model, was −0.154 on other sets.
  - **Where it lost most** (embryonic gonad, thymic epithelium): BioAnalyst gave one generic name to cell types the
    authors kept apart.
  - **Deviations:** the disk filled twice during the runs, so 8 runs (4 per arm) were re-run as infrastructure
    failures. Counting them as failures gives the same result.

### Known limitations (changed)

- **Single-cell naming** trails Claude Code even with the same Claude model (round 4: ARI 0.615 vs 0.658; round 3,
  with the local model: 0.477 vs 0.631). It is weakest on developmental and specialised epithelia, where it falls
  back to generic parent types.

## 0.1.2

- **Calcium imaging finds cells by their shape:** a new ROI method, `cellpose` (Cellpose-SAM, cellpose 4, on the mean
  and correlation images at the stated cell size), and the default `auto` uses it when cellpose and its model are on
  the computer (otherwise `correlation`, and a note says so). On the Neurofinder benchmark crop: 59 of 99 annotated
  cells found at precision 0.81 (F1 0.69), against 35 of 99 (F1 0.44); over the whole public movie F1 0.64 against
  0.37. It finds silent cells as well as active ones. Cellpose is installed outside the lock
  (`uv pip install "cellpose>=4"`); its model (about 1.2 GB) downloads once on first use, and the GPU is used when there
  is one (a 256 x 256 field in under a second; about two minutes on the CPU).
- **"Active" means more than background:** an ROI is active when its largest event exceeds what 95% of soma-sized
  background sites in the same movie reach. Before, any event counted, and neuropil alone gave most empty sites one.
  Frames with residual motion, no signal or a dimmed field no longer set the baseline or produce events.
- **Updating from 0.1.1:** run `uv sync --frozen --all-extras` again (the version changed), then, for the calcium
  change, `uv pip install "cellpose>=4"` into the same environment (it is not part of the lock; without it calcium uses
  the correlation detector as before, and says so).

## 0.1.1

- **Fetal lung cell types:** a new reference type, *lung tip progenitor cell*, for distal tip progenitors that carry
  SFTPC like type II cells but not the mature type II genes. On round 3's lung tip organoid (development data) the
  annotation went from 0.045 to 0.329 ARI with no model, and from 0.059 to 0.401 with Sonnet 5.5 calling the tools
  (one run); the other 39 development sets are unchanged.
- **Calcium imaging:** weaker cells are kept when their own trace shows a transient, and touching cells split more
  often: 35 of 99 annotated cells found on the Neurofinder benchmark crop (was 33), F1 0.311 -> 0.335 on the
  development quadrants. Still well below dedicated tools; a suite2p-style detector was tried and did not do better.
- **Updating from 0.1.0:** run `uv sync --frozen --all-extras` again (the package's version changed; until then
  Settings › About › Environment shows the difference) and rebuild the app.
- **Multiplex** is unchanged from 0.1.0 (0.867 on drLumi with Claude calling the tools, from 0.126 before the
  lost-decimal fix).

## 0.1.0 (first version)

BioAnalyst's first version: BenchAnalyst (CS 2680, fall 2026) forked into the BioManager family on 2026-12-09, with
the hands-on tools, the model choice and the fixes below.

### What it does

- **15 assays, from the raw file to the figure:** flow cytometry, ELISA, plate reader, qPCR, western blot, DNA gels,
  immunofluorescence, brightfield IHC, 3-D imaging, calcium imaging, scRNA-seq, bulk RNA-seq, proteomics, multiplex
  immunoassays, and survival or tumour-growth studies. Every reported number is computed and stored by a tested tool
  and cited by its ID; a verifier flags data problems and the scientist handles each finding.
- **With BioManager:** reads a lab's experiments through its API with a `bmt_` token, and sends a report back as a
  proposal that its owner approves in BioManager. Projects and folders mirror BioManager's.
- **Who runs the analysis:** the local model (default; this machine or the lab network only), or Claude Code or
  Codex with their own sign-in, chosen in Settings (the app says that lab data then leave the computer). With Claude,
  the chat box has model (Sonnet 5.5, Opus 5.5) and effort pickers, and a Web toggle for published knowledge.
- **By hand, without the AI** (or correcting what it drafted): the gate workbench (every sample beside the gate,
  other views, new gates of any shape), the qPCR well table, the single-cell notebook (code cells you edit and run,
  labels sent back to the analysis), and custom steps written in the code editor and tried in the sandbox first.
  Each edit is a recorded step, so a redo and `reproduce.py` carry it.
- **Replay:** every analysis is a version with its steps, methods text and package lock; `reproduce.py` replays it
  without the model.
- **Desktop app** for macOS (`desktop/`), or `bioanalyst web` in a browser.

### Fixed or added before the release (2026-12-12)

Found by trying the release by hand on public data (GDSC2 drug screen, DEL plate 2956):

- **Write a stored table:** a new step that saves any stored table, a custom step's for one, as the file the sheet
  asks for. Before, a custom step's results could only be written one typed cell reference at a time.
- **The by-hand report** states each custom step's values (marked † and explained in "Custom steps (not
  validated)"), its tables and figures, and the files written; its citations link to the stored values.
- **No model running:** the stop says what to do, and the stopped analysis offers Continue by hand.
- **Analyses stay with their experiment:** a by-hand analysis reopened after a restart, and a version continued by
  hand or taken over, went to the Inbox.
- **The output check** no longer reads file-name patterns in a sheet (`_reads.csv`, `*_map.csv`) as required outputs.
- **Updates show at once:** the interface's files are revalidated on every load (an updated server ran with the
  browser's old scripts).
- **The name people read is BioAnalyst** everywhere, including the methods text that goes into a paper ("analyzed
  in BioAnalyst"), findings and messages. Folder names (`BenchAnalyst/` inside each experiment), the Python package
  and the workflow format are unchanged, so earlier analyses and workflow packages still open.

### Install and update

- `uv sync --frozen --all-extras` in the repository makes the environment (`.venv`); the app finds it there.
- `cargo tauri build` in `desktop/src-tauri` makes `BioAnalyst.app` (unsigned: macOS asks before its first open).
- **After updating the repository, rebuild the app:** its interface is built into the `.app`, while the analysis
  server runs from the repository's environment, so an old app would show the old interface over the new server.

### Known limitations

- **Single-cell naming** trails Claude Code with a frontier model (round 3: ARI 0.477 vs 0.631). A registered round
  4 (`eval/CONFIRMATORY-4.md`) compares BioAnalyst with Claude as its model against Claude Code; its results are not
  in yet.
- **Lung organoid cell types** (round 3's lung tip organoid) stay wrong with every model tried (ARI 0.03-0.11):
  both Claude models keep "type II pneumocyte" for fetal progenitors.
- **Calcium imaging ROIs** are below dedicated tools (Neurofinder 00.00: F1 0.35; suite2p/CaImAn not run).
- **Flow cytometry from public databases:** no source works yet (FlowRepository's certificate had expired; ImmPort
  needs a login). Local FCS files are unaffected.
- **With Claude Code or Codex as the model,** each request carries every tool's description (about 44k tokens),
  which uses more of a plan's limits than the analysis needs.
- **The desktop app** is macOS only, unsigned and not notarized, and does not bundle Python.
- Gaps carried over from BenchAnalyst are in [`TODO.md`](TODO.md).
