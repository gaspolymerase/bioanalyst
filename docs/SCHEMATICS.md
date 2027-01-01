# Schematics

Schematics draws six kinds of scientific figure from their logic:

- **Experiment designs**: subjects, groups, a timeline or numbered steps, and readouts.
- **Gene, protein and construct maps**: SBOL Visual parts on one baseline, fusion constructs as abutting boxes,
  numbered exons with loxP/FRT sites, guides and mutations, protein domains with boundary numbers and region
  brackets, and residues.
- **Working models**: compartments with membrane proteins drawn domain by domain, genes on a DNA line, typed
  relations at right angles; or a plain flow.
- **Concept figures**: a claim or a study overview as stage cards (header, icon, caption) joined by labelled
  arrows, with splits along a spine, phases in dashed frames and a take-home line.
- **Graphical abstracts**: the square working model Cell prints on a paper's first page. Panels of icons are laid
  out in one of Cell's arrangements:
  - `bands`: conditions stacked, each a chain left to right;
  - `compare`: two conditions side by side with a table of outcomes;
  - `flow`: numbered panels joined by block arrows;
  - `zoom`: an organism or organ on top, its detail enlarged below, which can be a whole working model;
  - `timeline`: stages over a darkening time arrow;
  - `hub`: one subject with data layers in round badges around it.
- **Claim and evidence** (`argument`): one argument in three steps, as the figures of Anthropic's Claude Conjectures
  catalog make it. Panel a draws the claim: the known case first and the new case beside it, with the same shapes
  in the same order, so the one difference shows. Panels b and c each give one piece of evidence as a small bar
  chart.
  - Cases stand side by side (`columns`) or stacked (`rows`); the steps they share are named once, at the edge.
  - An item can be seen, proposed (dashed and pale), absent (an empty box with a cross) or unknown (a "?").
  - Panel a can instead hold a whole model, map or concept (`claim.figure`).
  - A bar carries its name, its sample size and "control" in grey, a range, and its value when it is too short
    to see. What chance would give is a dashed bar.
  - Colour is a role in the argument (`subject`, `reference`, `control`, `third`), not a kind of molecule.
  - The checks ask that the claim says "may", that evidence titles state what was seen, and that every chart has
    a control and sample sizes.

  Any arrangement can add a headline (a bold line, a banner, or a causal chain of terms with up and down marks), numbered steps, blocked steps, rows of pictograms for counts, a key
  and a take-home band.

Every rule the layouts follow comes from a study of 119 figures in 95 papers from Cell, Nature and Science and
their sister journals, and of Cell's own graphical abstracts (main journal only);
[SCHEMATICS-DESIGN-STUDY.md](SCHEMATICS-DESIGN-STUDY.md) lists each rule with the papers it
came from. Journal covers were dropped: generated scatter art could not reach the bar of a commissioned cover.

Open it from the sidebar (**Schematics**), or use it from Python:

```python
from benchanalyst.schematics import render
r = render({"kind": "model", "entities": [...], "relations": [...]}, style="cell")
open("model.svg", "w").write(r["svg"])
```

## How it is built

**A figure is a spec, not a drawing.** The spec is a small JSON object that says what is in the figure and how the
parts relate. It holds no coordinates. Deterministic layout engines place everything: compartment bands, a layered
graph with right-angled routing, a timeline that is linear or "not to scale", tracks with a scale bar, and stage
cards in columns. So:

- **One click restyles everything.** A style is a set of tokens: font, sizes, line weights, fills, outline, shadow,
  arrowheads and curvature, plus a palette keyed by biological role (receptor, kinase, nucleus …).
- **Every element stays editable.** In the SVG, each element is `<g id="…" class="sc-el" data-kind="…">` with real
  `<text>`, grouped in named Inkscape layers. Illustrator, Inkscape and Figma open it as separate pieces.
- **Hand edits survive.** Dragging, relabelling, recolouring or hiding an element writes `overrides[id]`. These are
  re-applied after every relayout and restyle.
- **The file reopens editable.** The exported SVG carries its spec in `<metadata id="bioanalyst-schematic">`. "Open
  an exported SVG" restores it, including lab styles, whose tokens travel inside the file.

**Checks against journal rules** run on every render:

- text 5–7 pt at print size; graphical abstracts, which are read on a screen at a few centimetres, at least
  6.5 pt on the 140 mm square (Cell's run 8–14 pt), and a check that the abstract stayed square;
- lines at least 0.25 pt;
- the number of colours;
- colours kept apart under a deuteranopia simulation (Machado 2009, ΔE in CIELAB);
- text contrast;
- overlapping labels;
- height within a page (247 mm).

Page sizes follow journal column widths: Nature 89/120/183 mm, Cell Press 85/174 mm, Science 57/121 mm. The
graphical-abstract size is marked "(confirm)" until checked against the journal's current author guidelines.

## What a spec can say, kind by kind

The full list is what a model is given: `spec.guide(kind)`. The parts added from the three-journal study:

- **Any label** takes `_{sub}` and `^{sup}` ("T_{FH} cell", "Ca^{2+}"). Words wrap whole and are not hyphenated,
  as in the journals' figures: a word up to a third wider than its line stays in one piece and its block is set a
  little smaller; only a word that could never fit is cut, and a name or symbol never.
- **Any kind.** `size.scale` (0.6 to 2) draws type and elements that much larger on the same page: a panel with
  few elements is drawn large in the journals, and a label there is about 1.0 to 1.3% of the figure's width.
  Pick the preset for the printed width first, then the scale. Enlarging does not re-arrange a figure. A scale
  the page cannot hold (a drawing would be crushed under its own label) is stepped down to the largest that
  fits, and a note says so. `letter: "a"` sets the panel letter, bold at the top left; the drawing moves down
  only when that corner is taken.
- **Any element** takes a `pose`: plain values its drawing understands. A receptor's `loop`, `probes` and
  `ligand`; an embryo stage's `inner`, `epi` and `pre` colours; a mobile element's `site`, `cuts` and
  `lower_copy`; `gene_states` with `genes: ["on", "off"]` (each gene on one DNA line glows green or red),
  `strong` and `lesion`; an enveloped virus with `detail` (its S, M, E and N proteins as distinct shapes) or
  `empty` (a particle with no genome). An element that knows none of the values draws as before. More of them:
  a receptor seen from the side as a helix bundle (`view: "bundle"`, probe colours, a named ligand); a mouse or
  rat cut open on one `organ`; a virion `shaded`; an `irregular` embryo; `receptors` on a cell's surface; a
  plant's `stage`; a flask's `cap`, `medium` and `tilt`; a plasmid's one `arc`; a tube's `liquid`, `level` and
  `beads`; a column's `resin`; a cut bone's `marrow`; a micrograph tile's `colors`, `density` and `label`; an
  RNA fold's `stems`. The guide's first block lists every pose, and a pose reaches the drawing in every kind
  (experiment steps, readouts and events, sequence drawings and construct parts included). A pose can carry
  a list of records: a cell's named receptors (`receptors: [{"name", "color", "angle", "shape"}]`), each of which
  a call-out can then name.
- **Experiment.** Workflow icons are sized from the page, with short equal arrows.
  - `sources` converge on the first step; a step's `branches` are parallel arms that rejoin; any step can name its
    inputs with `from`. `brackets` group steps under a name.
  - `arrows: "block"|"line"` and `numbering: "circle"|"badge"|"plain"|"none"` override the style.
  - A timeline takes free `ticks`, `boxes: true` (events as boxes above or below the axis), `lanes: true` (a lane
    per group), `phases` (a chevron band), and events drawn in their groups' rows with a dose `marker`. A period
    is a box from its start tick to its end tick; `breaks` puts an axis break where the scale jumps.
  - A workflow and a timeline can share one figure (the workflow's last step arrives at the start of the axis),
    and `timelines` stacks several, each with its own title, axis and group lanes (two studies of one paper).
  - `headings: "bar"` writes each step's name on a grey bar above its drawing; a step can name its `outputs`;
    `icons: "line"` draws every icon as black line art; the subject can be a chain of named `parts` through a
    membrane.
  - A chain of up to seven steps stays one row: arrows shorten, icons shrink, then the type goes down to 0.72 of
    the label size before the chain wraps, and a note says when it does.
  - Without `boxes` a timeline event still obeys `side`. An event with a glyph takes a `size`, so a series of
    stages can grow along the axis. A period (`t`, `t_end`) with a glyph draws that device, its name and a
    bracket over its span of the axis. A phase label that does not fit its chevron shrinks, then goes over it.
  - `show_title: true` draws the title as a heading on the panel letter's line. Two `brackets` on one side over
    overlapping steps nest. A timeline (and each of `timelines`) takes its own `letter`.
  - An apparatus is drawn as a plan: `chambers` (boxes or rounds, with what they `contain` scattered inside),
    `channels` between them (a tube, a doorway, an open end, a fork of two into one, each with a label and an
    arrow in or out) and `spans` (a measured stretch under the plan). An olfactometer, a T-maze, a two-chamber
    box and a flow cell come out of the same three fields.
  - On stacked timelines a dose series is clustered on the axis, and a group-row event takes a number `inside`
    its mark. `grow: true` lets staged icons grow along the axis; `axis: {"weight": "bold"}` sets a heavy axis;
    a boxed event's `color` is used as given.
  - Steps, sources, readouts and events take `pose`; steps, sources and readouts take `size` (an image pair as
    a large last step). The n in "(n = 38)" is set italic. Type is never under 5 pt in print: at a scale under
    1 the page grows instead.
  - A step can hold two drawings (`glyphs`) or a small row of its own (`chain`: a numbered stage; its branches
    stack as stages). A step or source sets its name `label_side: "below"`, `weight: "bold"` or `italic`, and
    words alone take a `shape` (circle, box, pill). `arrow_labels: "label"` sets arrow words at the label size;
    `heading_style`, `title_weight` and `title_align` set the headings and the title.
  - A subject's part can be a pair, an oval, an element with a pose, or outline only (`fill: false`). On a
    timeline: `label_size`, a device beside its box (`icon_side`, `size`), dose marks packed edge to edge
    (`pack`), lanes as thin rules (`lane_style`), day names inside chevrons (`axis: {"style": "chevrons"}`), and
    the share of the width a timeline takes beside a workflow (`timeline_share`). What a chamber contains takes
    a `size` and a place.
  - Bar headings beside a column of sources run as one row along the top (`heading_row`); sources with the same
    `gather` word share one arrow; a step takes a `count` (a small cluster); a chained sub-step's `size` reaches
    its drawing. Block arrows take `arrow_tone: "dark"` and `arrow_label_side: "above"`. A timeline event's
    `size` goes to 5 and `tall` lets a staged drawing stand taller than a day is wide; boxed events that would
    touch wrap their own words and keep a gap; `marks: "tall"` and `align: "middle"`; a bracket can span the
    arrows' words (`span: "arrows"`).
  - A one-row workflow starts at the panel letter's line and a label stands close under its drawing. A timeline
    can name its events in bold at the axis on hooked arrows (`event_style: "hook"`), with `minor_ticks`,
    bold lanes (`lane_style`), a `mark_size`, and lane words that wrap. Stages can be numbered in tinted discs
    (`numbering: "tint"`), set some words in bold (`emphasis`) and repeat the branch circles in a compact
    block (`repeat_heads`). Devices and staged drawings may be wider than their span where there is room.
    Timeline lanes are barely taller than their marks, a mark carries its number at 5 pt, and `axis_share`
    (or a break's `start`) pins where a stretch of a broken axis begins; a chain can hold a `blank` place.
- **Sequence.** Domains and parts are flat squares that touch (`segments: "spaced"` brings the gaps back).
  - Sites fan out on angled leaders, above or below, with a `marker` and a `group` bracket; a deletion is a dashed
    gap, an insertion opens to its `cassette`.
  - A `genome` track with a `ruler`; protein `numbers` above or below and `termini`; brackets on constructs
    (`regions` from part to part).
  - Tracks can share a line (`row`) and one track can be the zoom of part of another (`zoom_of`); a `drawing` track
    places one element (a stem loop under its gene).
  - Narrow maps hold up (a 57 mm Science column): crowded boundary numbers turn to read upward
    (`number_angle`), a name that does not fit its segment goes outside on a short leader (`names: "below"` puts
    them all outside), `height` sets the bar, `compact` tightens the whole map.
  - A fusion can stand on end through a membrane (`orientation: "vertical"`, `membrane: {"at": part}`), each part
    named at its right: a chimeric receptor as its domain chain. A part can be a mobile element's `end`, a
    `crispr_array` with named repeats, or any part made `length: "short"`.
  - A name that does not fit its segment is shrunk, then turned inside the bar when the bar is tall enough, and
    only then set outside. `outline: true` draws a keyline round every domain. A repeat array names each repeat
    when there is room, else once over a bracket. A track takes its own `letter`. A boundary number that has no
    room is named in the notes.
  - A site can stand on the bar as a coloured box (`shape: "box"`, a motif) or be a bent arrow (`marker:
    "arrow"`); its label takes `weight: "bold"` and a second line. A bracket takes `line: "dotted"` and `drop`
    (its ends come down to the bar, its name sits in the line). `numbers: "both"` prints both residues at a
    shared boundary (365 and 366), and `numbers_color: "ink"` sets them dark. `stagger: true` tiles a track's
    pieces on two levels (overlapping fragments). A promoter with `side: "below"` hangs under its gene. A dense
    fan of site labels stands on two staggered rows before it is pushed sideways.
  - A site box takes `w` and `h` in bar heights and straddles the bar's edge; a domain takes `w`, `h`, `dy` and
    `label_side`; a track takes `termini: "stub"`, a `tail` ("AAAAA"), `numbers: "ends"`, a `thousands` mark and
    `site_labels: "straight"` (up to three level lines). A second zoom row hangs `under` the first. A drawing
    or a fusion is set beside its region with `place`. Promoter arrows are no taller than the genes in the
    plain and outlined manners.
  - The genes of a locus scale by one factor (a gene of `length: 5` is five times a gene of length 1); a track
    takes `names_inside` (names kept in their segments, smaller) and a construct track a `height`.
  - Touching numbers stay on one level (nudged, or a little smaller) before a second level is used; a drawing
    track takes a `size`, any track a `gap`, and a construct part `over` (drawn over the part before it).
  - A zoomed row stands close under its segment, beside a neighbouring site name where the two do not meet; a
    site's name can be `boxed`, a box site can span a junction (`at`, `end`) and stand on the bar, and a
    track's name can follow its right end (`name_side: "right"`).
- **Model.** Relations take a `color` and `dashed`; an entity can be a bare word (`glyph: "text"`).
  - `layout: "closed"` draws one cell as a closed outline with transporters on its wall and a region beside it.
    What is linked to a wall protein sits next to that wall; an entity with `outside: true` lies outside it.
  - A membrane protein's side reactions are written on it, not as entities: `exchange` (ADP to ATP on its inner
    face) and `pumps` (an ion through the wall).
  - A relation can end on another relation (`to: {"relation": [from, to]}`: a regulator of that step), several
    sources can be gathered by a brace into one arrow (`from: [a, b]`), and a relation takes a `step` number.
  - Relation labels place themselves clear of entities, names, lines and each other: on the line, then wrapped,
    then outside on a short leader. The `label_clear` check reports any that still lie on something.
  - In a closed cell the first chain of relations declared runs along the top from its wall, a ring gets its own
    block, and the rest goes where arrows are short and do not cross. `at: "wall"` puts any entity on the wall;
    `glyph: "flagellum"` stands in the wall with its filament outside; a relation takes `mark: "cross"` (a
    crossed circle on the line).
  - `layout: "states"` draws the same scene once per state, with what changes in each and the result under it.
    `membrane: "short"` draws only a short piece of bilayer round the membrane proteins; what binds a membrane
    protein from inside is drawn docked under it; where the receptor's loop is posed, the binder's name is set
    under the loop, not across it.
  - An entity takes `size` (the thing the figure is about, drawn larger), `marks` (a sign at an end of a
    filament) and `pose`: on a `gpcr`, the long inner loop swung out, folded close or swung left, with a
    labelled site on the core and one at the loop's tip, the other poses faint behind, and a ligand in the
    pocket. A state can change the pose, so the part that moves carries the result.
  - A compartment `{"type": "cell", "envelope": "none", "color": ...}` is a tinted region with no outline (a
    condensate, a domain).
  - `cycles` put entities on a ring; a flow can sit in a `container`.
  - A closed cell's inside runs from wall to wall; the names of an exchange on the wall are set at the label
    size; a wall entity takes a corner (`side: "bottom right"`: a flagellum at the cell's corner). A closed cell
    is also laid out on a single column.
  - `layout: "cartoon"` draws molecules inside one cell outline as a row of groups (what binds, what is cut,
    what is released). An entity can be a `complex` of up to six parts docked together, carry `with: ["cut"]`,
    be `released`, and take a `caption`.
  - In a state series the ligand's name is its own text on a leader, and a state can set the ligand
    (`pose: {"ligand": {"color", "label", "side"}}`). A word outside that `binds` a membrane protein sits at its
    pocket. A row or a chain too wide for the page is drawn at a smaller scale, with a note.
  - Call-out labels on an entity spread apart and keep clear of each other.
  - An entity's `size` goes to 5 and is honoured until the row is full (then a note says what was drawn);
    `stretch` makes it taller at the same width; `shape: "rod"` with an `angle` is a plain cylinder; `angle`
    turns any element. In a cartoon an entity takes `glow` (a halo: activation) and a `step` number, and a gene
    can lie on a drawn `locus` with other entities on its DNA.
  - A closed cell takes `wall: "double"` (two outlines, wall proteins as lozenges across both), `weight` for
    its arrows (1 pt by default in the plain manner), and inside entities pinned by `at: [x, y]`.
  - `arrange: "pinned"` (or `at` on every inside entity) lays a closed cell out with no packing: each inside
    entity's `at` is its centre as a fraction of the inside, a wall entity takes `along` (0 to 1 along its
    wall), an outside entity `at` within its strip, a cycle its own `at` and `radius`, the cell an `aspect`,
    and a region beside it a `width`. Relations take `route: "hv"|"vh"` and `bend`. The arrangement is the same
    at any scale from 0.8 to 1.5.
  - A wall entity takes a `shape` (box, disc, lozenge), a `face` (a lozenge lying on the inner wall), a `width`
    and stacked exchanges; its name keeps clear of its neighbours. A relation takes `sweep` (a curved turn),
    `route: "loop"`, a `label_side`, and `at` where it ends on another relation; a brace that gathers has no
    arrowhead of its own. A complex's parts dock at set places (`at`, `angle`, `behind`); a state series takes
    `transition_length`.
  - `shaded` gives protein parts a highlight and a core shadow, and complexes are drawn at about half the cell's
    height; a locus can be a long loop with an array on it (`locus: "long"`, `array`); a product can `branch` up
    or down from a cut; a proposed step carries a plain "?" in the plain and outline styles (`proposed_mark`).
    A relation's line keeps clear of the names it passes, and one that ends on another merges without a head.
    In a state series a receptor keeps its size beside an ensemble of loose strands.
    Arrows between the groups of a cartoon row keep a least length, and a relation that cannot be drawn is named
    in a note, never left out silently; over a helix bundle a ligand's name stands above the helices beside the
    lid.
- **Concept.** `arrangement: "cycle"` (stages on a ring round a centre; `ring: "box"` lays them on a rectangle with arcs of like length); a stage can carry a `pictogram` (people
  as data, coloured by part) and a `stat` (a number set large); links take `dashed`. In a cycle a long drawing
  (a strand, a fork) is sized by area, and the words in the middle get their own room. In a narrow column the
  ring grows taller, then its drawings smaller, until every arrow has room. Before either, the stages lean
  along the ring towards its two sides (a round of five becomes two columns under the top stage), and long
  drawings are tried at one and a half times their size and kept there while the ring stays compact. Arc
  labels wrap in a narrow column and may be set inside the ring. A stage's name can stand inside its drawing's
  clear ground in grey (`label_side: "inside"`, `label_color`); links take a `label_size`; `arrow_weight` sets
  the arcs.
- **Abstract.**
  - An item can be a `scene`: a vessel, tissue, dish, circle, cell or room with kinds of cells (or people)
    scattered in it, a lining, two zones, a cell split into two states, letters beside individuals (`names`), and
    arrows between the kinds inside (`links`). The scatter is seeded by the item's id, so it never moves between
    renders, and every cell in it is its own element.
  - `arrangement: "grid"` (conditions by readouts, cells holding a drawing, "+++" or a mark); `strip` (a
    mechanism across the top); `tracks` (long coloured arrows in lanes under a timeline); `per_row` for a flow.
  - Links: a loop from an item to itself, a pair of opposite links, `blocked` inside compare panels; compare rows
    with numbers draw as bars.
  - In `nature` and `science` an abstract takes the height its content needs and its panels are joined by thin
    arrows; a zoom is a small square, two hairlines and a thin frame.
  - Inside a scene: a kind is named `once`, on `each` member or not at all (`named`); `colors` gives each member
    its own shade (a ramp); `callouts` name a part of one member on a short leader; a link with `touching` draws
    the two in contact. Kinds joined by a link take neighbouring places, and every label is placed clear of the
    cells, the arrows, the other labels and the frame.
  - An item can also be a `meter` (a marker on a low-to-high scale), a box of words (`box`), plain words
    (`glyph: "text"`), an element with its parts named on leaders (`callouts`: `{"spike": "S"}` for the parts an
    element knows, or `[{"at": [x, y], "label"}]`), or an `assembly`: a complex as its named parts docked together.
  - A grid row can carry a wash (`{"label", "color"}`; a pale colour is used as given); a track can reach its
    lane gradually (`rise_to`); a panel can hold a `sequence` map under its items (a virion with its parts
    named, over its genome bar), and `under` sets one map across the full width under all the panels.
  - Scene members can be placed (`at: [x, y]`, 0 to 1 in the frame; a list places several). The rest scatter
    round them. A link with `touching` carries its label beside the point of contact. A label with no clear
    place goes where it covers least. A scene that is a panel's only drawing, or has only a key beside it, takes
    the room it needs.
  - An item takes a `size` (`2`, or "hero") and is drawn that much larger than its neighbours: one animal or
    cell can carry a panel. A label beside a neighbour without one may run over that neighbour's slot.
  - A scene member takes `emits` (small dots in a close cloud that follows its outline: what it secretes or
    sheds, with the name just under the cloud) and a `pose`. In a divided scene a member's `zone` is one of
    the two zone names, "first" / "second", or "center" for across the divide.
  - `panel_style: "none"` draws the panels with no cards and no rules (Science sets many objects free on the
    page). A link takes a `step` (a numbered badge on the arrow); a counted group and a words item take `mark`
    and `step` like a single drawing.
  - A zoom's detail panel can hold a free `diagram`: entities placed by `at` on a tinted `region` (a disc or a
    box), relations between them (one may end on another), an `inset` mini-network in a corner and a `key`;
    `legend_place: "inside"` sets the figure's key in that panel.
  - A scene's `frame` can be any element (`{"glyph": "macrophage_ruffled", "pose": ...}`); it takes a `badge`
    (a small device on its edge) and a link of type `divides` (the paired arrows of a dividing cell). An item
    with a `corner` is tucked on the panel's scene (a gradient wedge beside a circle).
  - Cell's plainer manner: `panel_color: "grey"`, `strip_style: "ellipse"|"none"`, `measure_style: "word"`.
    A square page that holds scenes or enlarged items grows a little taller, not smaller in type.
  - An item can be a statistic with its arrow (`{"text": "86%", "size": 1.6, "arrow": true}`) or a small `chart`
    (line, bars or heat, with axis names); a grid cell can hold a drawing with its `meter` beside it.
  - Any panel, in any arrangement, can be a free `diagram`. An entity takes `size`, `flip`, `angle`, a `count`
    with `cluster` (a pile), `colors`, `names`, a `label_side` (a side or `[dx, dy]`), `label_size`, `weight`,
    `italic`, a `step` badge or a `chart`; words can sit in a dashed box. A relation can end on an entity, the
    panel's edge (`"@right"`), a point, another relation or a region; it takes `bend`, `dashed`, `weight`,
    `type: "block"|"wedge"|"line"`, a right-angled `route` (`"hv"`, `"vh"`, `"hvh"`, `"vhv"`) with
    `corner: "round"`, and `mark: "cross"`. `regions` tint a disc, box, ellipse, half or whole of the panel
    behind the entities, each with a label, icon or badge; `axis` draws a named axis pair. Top-level `links` join
    entities of two panels.
  - Scenes and grids, nearer to the journals: a member takes `label_side`, `label_at`, `bold`, `italic`,
    `angle`, `receptors`, and `on: "lining"`; a glyph frame with two zones tints the two halves of the panel
    behind one cell; a `touching` link draws the receptors of two cells meeting. An item can sit `over` another
    (a pool over a gene) and a meter can stand in its own white box (`meter_style: "inset"`). A page takes
    `head_style`, turned `row_labels`, a `side_arrow` (time down the side), flat full-width bands
    (`band_style: "wash"`) and a key at the right; a column takes an `outcome`. A page that would run long
    tightens its margins and gaps before it grows.
  - A strip can be a diagram alone; a top-level link can end on a grid column; a region is fitted `around` its
    entities; block arrows bow (`bend`) and `fade`; a diagram takes its own height (`h_mm`); an entity or its
    label may leave the panel (`outside`); a large number is a `stat`, not held to the type range; a zoom frame
    sits on one member (`on`, `size`).
  - A receptor's `drug` takes a name; a flow can go without block arrows (`links: "none"`); a panel takes a
    coloured `subtitle`; an item's name a `label_color`; an enlarged item grows into its band, not the page;
    emitted dots are a scattered cloud with short dashed arrows `to` named members; `compact` halves the
    page's margins and gaps.
  - A grid item can fill its cell and be clipped by it (`bleed`), a page takes a graded `wash`, graded column
    heads and an underlined title; a band never breaks a name inside a word, a link's caption lengthens its own
    arrow, an assembly's parts take shapes or glyphs that dock into the next, and a name takes colours part by
    part (`label_colors`); a split scene's centre member takes a `length`, a headline word a small drawing
    under it, a panel a ruled frame (`frame: "rule"`); scattered members keep clear of a round outline and
    take mixed sizes (`sizes`, `vary`).
  - A statistic is its own entity (`stat` with `range`, `caption`, `heading`; the unit sign at half size);
    scenes and statistics without places arrange themselves; a relation takes a `head` size; a diagram can
    space a row (`rows`); a headline can be set left with a small figure in the line (`headline_figure`); a
    shallow strip page sets its key beside the subject and lifts the map under it (`lift`).
  - A scene's foot stands clear above a long statistic arrow that passes under it; an entity with `at` in a
    self-arranged diagram keeps its place while the rest arrange themselves; a chart takes `ticks` for both
    axes and for a ticked colour key. Scene members without a place are always drawn, in the ground the placed
    ones leave free; a zoom frame is never empty; every dividing pair is marked.

## Styles

| key | for | look |
|---|---|---|
| `conjecture` | default | white, flat fills in four hues (orange, blue, warm grey, yellow), one dark-grey outline, Inter, nothing bold but a panel letter: measured from the Claude Conjectures figures |
| `nature` | Nature figures | white, flat colours, one black hairline for outlines and arrows, regular 7 pt labels, lower-case panel letters; things are held by nothing (no cards, no step numbers) |
| `cell` | Cell graphical abstracts | a tinted ground, tinted cards with coloured titles, fills in two flat tones (a shadow band) with a darker-tone outline, badge numbers, block arrows between panels |
| `science` | Science figures | white, pastel fills with one saturated accent, white boxes with a thin keyline and bold black titles, thin arrows, no step numbers unless asked, capital panel letters |
| `line` | line art | ink outlines only: for a journal that prints in black and white, or as a base to colour by hand |
| `soft3d` | slides, posters | volumes in two flat tones, no outline |
| `dark` | talks | near-black ground, soft colours in two flat tones |

`nature`, `cell` and `science` are each measured from 50 papers of that journal (see "Cell, Nature and Science,
each studied on its own" in `SCHEMATICS-DESIGN-STUDY.md`). They differ in manner, not only in colour: a style's
`card` token says how things are held (`tint` for Cell, `outline` for Science, `plain` for Nature), and the layouts
follow it.

The `conjecture` style is measured from the 270 figures of the Claude Conjectures catalog (see "Claude Conjectures"
in `SCHEMATICS-DESIGN-STUDY.md`). Its sizes are the figures' own at half scale: their 15-unit labels are 7.5 pt here.

Three things those figures do are now done by every style:

- **Proposed is drawn differently from seen.** Anything marked `"hypothesis": true` (or `"proposed"` in a claim) gets
  a dashed, heavier outline round a pale flat fill, and a small "seen / proposed" key is added. `"key": false`
  leaves the key out.
- **Colour can be a role.** Every style names a `subject`, a `reference`, a `control` and a `third` colour.
- **Data marks are flat.** Bars in a claim-and-evidence figure have no gradient or shadow in any style.

Lab styles are saved under `<home>/schematic_styles/` and appear next to the built-in ones.

### Colour themes

A style says how a figure is drawn; a theme says only which colours it uses, so any theme goes with any style:
`"theme": "sage"` in a spec, `{"base": "nature", "theme": "violet"}` as a style, or the "Colour theme" row in the
editor's Style tab. A `palette` given beside a theme still wins for the roles it names.

Over the 150 kept sister-journal figures, 2-3 hue families per figure is the rule (blue with red the commonest
pair, then blue with yellow, green with red, blue with orange, green with pink). Ten more were set aside on looks
when the set was reviewed by eye: against the kept ones they were more saturated (the most saturated colour in a
figure, median OKLCH chroma 0.147 against 0.118), a little darker, and used more hue families. Taken one by one, they
were glossy or gradient-shaded, neon and many-hued, ribbon drawings or tiny type, or dull grey. So a theme's colours
are capped at chroma 0.125 (`themes.C_MAX`), and lint warns on the same looks in a drawing: `gloss` (more than three
gradients, unless the style is drawn in gradients), `neon` (two or more bright fills above chroma 0.17; a reporter's
own colour is exempt) and `hues` (more than six hue families). Type under 5 pt was already a lint check.

Every style is drawn soft by default (`styles.soften`): a colour of its palette above chroma 0.125 keeps its hue and
drops to 0.125 (one at or under 0.142, the deepest tone of a soft palette, is left), and a loud one (above 0.15) also moves to the lightness tier nearest its own, so Nature's #BE1E2D is
drawn #C05F5C and its magenta RNA a mauve. Palettes already soft (conjecture, flat) are left nearly as they were;
colours a spec names itself (`"color": "#BE1E2D"`, a reporter like GFP) are never changed. `"theme": "classic"`
draws a style in its measured, saturated colours (`styles.CLASSIC`).

A few roles are then tuned by eye (`styles.SOFT_TUNE`): Cell's navy (#393987) is lifted to a muted indigo #5564A2
and its red (#9E3432) to #AB4D48, so the pair no longer weighs on soft fills; on the dark style the second cell
colour, a muddy brown, becomes a rose terracotta (#8B5148), and cells and nuclei rise to L .47 so they read on the
near-black ground. `"theme": "classic"` keeps the measured colours.

Chroma alone is unfair across hues: a teal or a yellow runs out of chroma long before a red, so Nature's teal
#00A99D, at chroma 0.116, is as pure as a teal can be shown and reads as loud as the red. So a colour is also
softened when it sits above 0.88 of the most chroma its hue can show at its lightness (`styles.purity`), and brought
back to 0.78 of it (#00A99D is drawn #45A59B). The same rule covers a colour name in a spec ("green", "red": a name
asks for a hue, not a value; reporters such as GFP and mCherry keep theirs) and an element's own natural colours (a
fly's red eye, a flower's yellow); `"theme": "classic"` leaves all of these as they were.

A theme is four hues named by their job (subject, reference, third, fourth) and a neutral of its own temperature.
Every role's colour comes from a rule taken from the palettes of the figures kept after screening: each hue is used
at a few fixed lightness tiers (pale grounds L .93, light cells .865, mid organelles .775, deep molecules .60, ink
.30; yellow hues sit higher), never a new hue for a new thing. On a dark ground the tiers turn over.

| key | family it was read from |
|---|---|
| `coral` | the commonest: a coral subject against a blue reference, sand and lilac for the rest |
| `sage` | greens and straw with a terracotta subject |
| `violet` | a purple subject with mint and orange |
| `teal` | teal grounds, a rose subject, gold |
| `sun` | pale yellow and green grounds, a deep blue subject: bright, for talks |
| `bloom` | leaf green against a pink subject, violet beside them |
| `mist` | blue-grey almost everywhere and one warm accent: for dense figures |
| `earth` | clay and slate at low chroma |

## Do we need a BioRender-style asset library?

No hand-drawn library. Elements are **parametric**: about 330 glyphs drawn in code. They cover:

- molecules; membrane proteins drawn as the journals draw them (a receptor as Ig domains, one TM helix and kinase
  lobes; a cytokine receptor with its JAK; a GPCR as seven cylinders; a G protein as three lobes; a channel as
  half-pills round a pore; a transporter with its cavity), all sharing one transmembrane band; DNA, a gene on its
  DNA line, a nucleosome, RNA, modifications;
- cells, organelles, microbes, organs;
- model organisms, drawn the way illustration libraries for biology draw them: mouse, rat, rabbit, pig, macaque,
  zebrafish (adult and larva), frog, fruit fly, *C. elegans*, a mouse embryo, and a man and a woman. Each is a clean
  side or top view in its own proportions, with natural accents (pink ears and tail, blue stripes, red eyes). Give
  one a colour of its own and the whole animal takes it: a white, brown or black mouse is `"color": "#F3F1EC"`,
  `"#8A6A4E"` or `"#3B3836"`;
- lab equipment and readouts;
- small editorial pictures: people in a park, at home or at play (`vignette`), figures, pictogram signs, a hand;
- SBOL Visual genetic parts and symbols.

Because they are code, they:

- take any style's colours, outline and shading;
- keep a constant line weight at any size, since there are no scaling transforms;
- never carry a licence.

A drawn library would need thousands of images, each in seven styles, under licences that usually forbid export into a
paper.

For what code draws poorly (a specific organ, a sequencer model), **import** SVGs under a known licence:
CC0, public domain, CC-BY 3.0/4.0, CC-BY-SA 4.0, MIT, CC-BY-NC 4.0 (its credit line warns that it may not suit a
journal's licence), or your own drawing. Sources include Bioicons, Reactome icons, Servier Medical Art
(CC-BY 4.0), NIAID BioArt and SciDraw.

- The import is sanitized: scripts, `on*` handlers, external links and `foreignObject` are removed.
- It is stored under `<home>/schematic_assets/` with its licence, author and URL.
- Its credit line appears in the Checks tab whenever a figure uses it.

## The element pool

Every element is drawn in one language, and `poolcheck.audit()` checks it element by element:

- **Fill and outline come from the style.** Each shape goes through `Doc.paint`, so a style's manner reaches every
  element. No style draws glossy gradients or white highlight patches any more: `cell`, `soft3d` and `dark` use the
  `cel` fill, two flat tones of the same hue with a hard edge between them (a shadow band across the lower right, the
  light from the upper left), the way the 3D toon elements are shaded. `flat` and the journal styles stay one tone.
- **An element's own colours are soft.** A colour an element carries itself goes through `Pen.nat`, so the soft rule
  reaches it; the reporters (GFP, mCherry...) keep theirs.
- **Parts take their own colour.** A general element (cells, organelles, microbes, organisms, organs, molecules,
  equipment) names its parts: `"pose": {"colors": {"membrane": "#E8B4B8", "nucleus": "#6A7FB5"}}` recolours only
  those. `glyphs.parts(name)` lists them (declared in the glyph's `extra["parts"]`, otherwise found by drawing it),
  the catalogue carries them, and the editor shows a colour well for each.
- **Large is drawn in more detail.** `Pen.rich` is true when an element is drawn at 40 pt or more (or the pose says
  `"detail": "rich"`; `"detail": "simple"` keeps the icon); a cell then shows organelles, a bacterium its pili, and so
  on. At icon size the same element stays a few clean shapes.

- **Natural colours come from one table.** `naturals.py` holds the colours things have of themselves (flesh,
  blood, vein, fat, bone, bile, leaf, fur, chitin, soil, glass, steel, lilac, melanin), each a soft family at five
  tiers (pale, light, mid, deep, dark). An element's own colour, softened, snaps to the nearest entry when one is
  close, so about 130 hand-written hexes became about 40 shared ones, and the same flesh is the same pink in every
  element. A spec can name them: `"color": "blood"`, `"flesh light"`, `"leaf deep"`. `"theme": "classic"` keeps
  the hexes as written.

`poolcheck` reports `own_gradient`, `gloss`, `black_line` (a near-black outline in a style whose outlines are tones),
`loud` (a fill above the soft rule), `busy` (more than 9 fills at icon size), `bare` (4 shapes or fewer when drawn
large), `no_parts` and `hairline` (a line under 0.18 pt at icon size). A test holds the counts: they may only fall.

**One element, not several.** An element that its parent already draws with a pose the guide names (a mitochondrion
with `{"cristae": true}`, a plant at a `"stage"`) is a *form* of the parent (`tiers.FORM`): it still draws by its old
name, but only the parent is offered. A near-duplicate is a variant of its parent, and the parent draws it by a pose
(`tiers.POSED`: `{"form": "capped"}` on `erlenmeyer` is the shake flask, `{"stage": "late"}` on `blastocyst` the late
blastocyst). `tiers.py` lists each merge and why. `gapart.py` adds what the pool lacked: `nuclear_envelope` (pores,
a cargo passing), `clathrin_pit` (pit, budding, vesicle), `alveolus`, the six forms of `epithelium` (`"form":
"squamous"` ... `"transitional"`), `junction` (tight, gap, adherens with catenins and actin, or a desmosome with
its plaques and keratin) and `synapse`; each form has a name of its own (`columnar_epithelium`, `tight_junction`,
`desmosome`, `coated_vesicle`) so the words a figure maker writes reach it.

## Any model can write the spec

The model never draws; it writes the spec, which keeps the job small enough for a local model.

- `spec.guide(kind)` is the whole prompt, under 20,000 characters a kind (about 5k tokens): kinds, fields, element names, relation types and one
  example per kind.
- `spec.normalize(raw)` accepts what models actually write:
  - code fences, `<think>` blocks and trailing commas;
  - synonyms ("pathway", nodes and edges, "binding");
  - the nearest element name for a misspelt one;
  - relations to unknown ids dropped.

  It says what it changed. Its own output is read as itself (`normalize(normalize(x)) == normalize(x)`), so the
  spec the editor stores is drawn the same when it is opened again; a test holds every template to this.
- `spec.validate(spec)` returns what is still wrong as `{path, message, fix}`.
- `draft.draft(client, model, description)` sends the guide, and if problems remain, sends them back once. A spec
  that validates is then drawn, and what the drawing shows to be wrong (labels on each other, a name on an
  element, an arrow through a name) goes back to the model once more with what to change. It keeps the best
  attempt; drawing faults that remain become notes, not problems.

**Smaller models.** Two smaller models (one fast, one mid-sized) and the model used to build this wrote specs from
the guide alone for eight briefs (a dosing timeline, a viral construct, a signalling cascade, a feedback loop, a
graphical abstract, a pooled screen, a two-state channel, a three-panel abstract). All 24 parsed, normalized and
drew with no problems. A separate reader scored the drawings blind (1-5):

| writer | faithful | clear | craft | overall |
|---|---|---|---|---|
| the model used to build this | 4.1 | 3.6 | 3.3 | 3.4 |
| smaller, mid-sized | 3.6 | 3.3 | 3.1 | 3.0 |
| smaller, fast | 3.3 | 3.4 | 3.3 | 3.1 |

So the drawing is not tied to one model: the gap is mostly in what the spec says (a step left out, a state not
shown), not in how it is drawn. What all three shared were engine faults, since fixed: a compartment's name drawn
across a membrane protein (names now take the first clear place along their band), labels and lines through names
that no check saw (`name_clear` and `line_clear` now do, and the drafting loop sends them back), two states squeezed
into one 89 mm column (a state series now takes the next width of the same journal), and a few icons left as specks
on a wide timeline (up to six icons are drawn at 4-5 % of the width).

The **Describe** tab edits the current figure the same way: the model gets the current spec and returns it changed,
with the same ids, so hand moves are kept.

## From an example

Drop, paste or choose a figure on **From an example** (list page) or in the **Example** tab (editor).

**Engine A: reading the look (on).** This runs without a model. It measures:

- the background (the most common border colour);
- ink and palette (k-means in CIELAB);
- outline weight, shading and gradients;
- density, aspect and panel grid.

From these it guesses the kind and the closest style. The measured colours are mapped onto roles; colours too close to
the background are left out. Save the result as a lab style, start a figure in it, or apply it to the open figure.
Only these numbers are kept, never the image.

**Engine B: reading the content (held).** This reads elements, labels and arrows with the vision model, Qwen4, and
writes a spec from the picture. It is built and tested, but **switched off** until the vision server is set up. To turn
it on:

1. Serve Qwen4 **with** its vision tower. The command in `QWEN4-SERVING.md` passes `--language-model-only`, which turns
   image input off: drop that flag for this server.
2. Set `BIOANALYST_SCHEMATIC_VISION=1` in the environment of `bioanalyst web`, or set `schematic_vision = True` on
   the config. `vision_model` names a separate model if it is not the main one.

The image goes only to a model on this machine or local network, unless `allow_remote` is set.

## API

| | |
|---|---|
| `GET /api/schematics/system` | styles, lab styles, glyphs, categories, relations, sizes, templates, whether vision is on |
| `GET /api/schematics/glyph/{name}.svg?style=&w=` | one element, for the library |
| `POST /api/schematics/render` `{spec, style?}` | svg, normalized spec, notes, problems, checks, boxes, size |
| `GET /api/schematics/template-spec/{id}` | a template's spec |
| `GET` / `POST /api/schematics` `{spec \| template}` | the saved schematics / a new one |
| `GET` / `PUT` / `DELETE /api/schematics/{slug}`, `POST …/undo`, `GET …/export.svg` | one schematic (50 steps of undo) |
| `POST /api/schematics/open-svg` `{svg}` | the spec inside an exported SVG |
| `POST /api/schematics/draft` `{description, kind?, current?}` | the model writes or changes a spec |
| `POST /api/schematics/example` (image body) | the look of an example figure |
| `POST /api/schematics/example/vision` (image body) | its content as a spec (409 while vision is held) |
| `GET` / `POST /api/schematics/styles`, `DELETE …/{key}` | lab styles |
| `GET` / `POST /api/schematics/assets`, `DELETE …/{name}` | imported, licensed icons |

## Files

`benchanalyst/schematics/`:

- `styles.py`: tokens, roles, colour helpers.
- `themes.py`: colour themes (four hues and the lightness tiers), usable with any style.
- `toon.py`: toon rendering: a 3D model drawn as flat vector regions (a fill, a shadow band in the same hue and an outline), with fold lines where the surface turns inward, so what is in front reads against what is behind. It takes a structure file (atoms, one sphere per residue, or softer blobs, coloured by entity, chain or kind) or a body built from ellipsoids and round cones, and can add thin 3D strokes (whiskers, a patch cord) and flat scene faces (a floor, walls) seen with the same camera. A new view is a new rotation; rings and trimers stand on their symmetry axis. Light and shade come in four modes: `ink` (lines between regions and down each fold), and three without inner lines, where each part is outlined in a deep tone of its own colour and the inside is flat tones: `soft` (fill and shadow band), `occlusion` (also a deeper tone where the surface is tucked in: a crevice, a fold, the strip of a part just behind another's edge, found from the depth map by asking whether the surface on both sides stands in front) and `bands` (also a lit tone). A fifth, `lit`, adds a key light's cast shadow to `occlusion`: the spheres are drawn a second time as seen from the light, so one part's shadow falls on the part behind it. The elements use `occlusion` unless their pose names another `shade`; a `structure` drawn 120 pt or larger is the figure's subject and is drawn with every atom and `lit`. A pattern can be painted on a surface (`patterns`, see `paint()`): each pixel of a part is taken back to its point on the 3D model, and a rule on that point (a zebrafish's stripes by height on the flank, say) gives it a part of its own, which is then traced and coloured like any other. It needs scipy and scikit-image; without them the elements below are drawn flat and a note says why.
- `toonart.py`: the elements drawn with toon.py. `structure` draws a protein or complex from its PDB entry (`{"pdb": "4HHB"}`, fetched once into `~/.benchanalyst/structures` or the folder in `BENCHANALYST_STRUCTURES`; set `toonart.FETCH["allowed"] = False` to stay offline) or from a local file; with no file it falls back to the generic protein and notes it. `mouse_3d` is a mouse built in 3D: poses walk, rear (up on the haunches, forepaws at the chest), groom, curl, swim, grip; views side, 3/4, top, front, back; scenes open_field, cage, plus_maze (on a floor, with a soft shadow under the body), rotarod (the feet gathered on the rod's curve, the tail hanging, the far flange behind), water_maze (the water is a thin slab in the 3D body, so only the head and back show; ripples round the mouse and the hidden platform under the surface) and head_fixed (a head plate and its bar on uprights, a lick spout, a wheel on a stand); procedures, where props hold the mouse (a gloved hand, a frame, a restrainer, a bar): stereotaxic (ear bars, nose cone, a tool on the arm above the skull), tail_vein (restrainer tube), ip_injection (scruffed belly up), sc_injection (the skin over the shoulders pinched into a tent, the needle into its base), im_injection (belly up, a hind leg drawn out, the needle into the back of the thigh), retro_orbital (anaesthetised on a warming pad, the needle in at the inner corner of the eye), intranasal (held upright, a pipette's drop on the nostrils), gavage, tail_suspension and running_wheel; the flat `mouse_injection` element draws the procedure for its `route` (ip, sc, iv, oral, im, ro, in) when drawn large; a scene sets its own pose and view unless they are given; a head implant (fiber, electrode or headplate). On a dark ground (the dark style) the props step back (`toonart.DARK_PROPS`): floors, benches, walls, frames, sleeves, water and dishes in deep cool slate a little lighter than the page, the glove, syringe and pipette in middle tones, liquids and marks a little brighter, while the animal keeps its light colours; a colour given in `colors` still wins. `rat_3d` is the same rig with a rat's build (longer, heavier body, longer blunter head, smaller ears and eyes, thicker tail), white with red eyes by default. `zebrafish_3d` is an adult zebrafish: a laterally flattened body of a few blended ellipsoids, big eyes with a silver iris, forked tail and thin fins, the stripes (body, tail and anal fin), a pale belly and a darker back painted on the surface; poses swim and turn (the tail swept aside), and a tank scene.
- `toonzoo.py`: more elements built in 3D on toon.py, found by name, alias and the catalogue (not listed in the guides). `zebrafish_larva_3d` is a 3-5 dpf larva (pale see-through body, big eyes, yolk, fin fold; the melanophore stripes, swim bladder, ears and notochord painted where they show through the body in the view drawn; `dpf`, pose bend, a dish scene). `fly_3d` is an adult Drosophila (red eyes, bristles, banded abdomen, clear veined wings through which the body shows, six legs; poses stand and fly). `worm_3d` is an adult C. elegans (a tapered tube crawling in waves, pharynx bulbs, gut and eggs showing through; poses crawl, straight, coil). `organoid_3d` is an intestinal organoid with budding crypts, cell borders and Paneth cells, or with pose spheroid a ball of cells round a necrotic core; `"cut": true` carves a wedge out toward the viewer to show the lumen and the wall in section. `cell_cutaway_3d` is a cell cut open (quarter or octant) showing the nucleus and nucleolus, mitochondria with cristae, ER, Golgi and vesicles. The cuts are toon.py's carved parts: a part with `sub=True` is removed from the parts before it and owns the face it leaves, and `toon.half` is the wedge region.
- `svg.py`: the SVG writer, text metrics (Helvetica's widths, kept in the module), metadata.
- `glyphs.py`: the parametric elements.
- `spec.py`: schema, normalize, validate, guide.
- `layouts/`: one engine per kind.
- `render.py`, `lint.py` (checks), `templates.py`.
- `example.py`: engines A and B.
- `draft.py`, `assets.py`, `store.py`.

Elsewhere:

- `benchanalyst/web_schematics.py`: the endpoints.
- `desktop/ui/schematics.js` and `schematics.css`: the page and the editor.
- `tests/test_schematics.py`: the tests.
