# How journals draw schematics: the study behind the layouts

The schematic layouts in `benchanalyst/schematics/` follow rules taken from published figures, not from taste.
This page explains how those figures were collected, lists the rules, and says where each rule lives in the code.
No figure image is reproduced here or kept in the repository; each rule cites the paper it came from by PMCID,
or the Claude Conjectures figure it came from by conjecture id.

## The corpus

- **Source.** The PubMed Central Open Access subset, through its public mirror on AWS
  (`pmc-oa-opendata.s3.amazonaws.com`). We thank the U.S. National Library of Medicine for PubMed Central and for
  the open-access mirror.
- **Selection.**
  - Research papers from Cell, Nature and Science and their sister journals, 2024–2025.
  - Figures were picked from their captions: experiment designs, gene, protein and construct maps, working models,
    graphical abstracts and study overviews.
- **Size.** 119 figures from 95 papers in 19 journals. 55 were read at full size and 64 on contact sheets.

| Journal | Figures | Journal | Figures |
|---|---|---|---|
| Nature Communications | 23 | Nature Neuroscience | 3 |
| Cell Genomics | 15 | Cell Discovery | 3 |
| Science Advances | 13 | Nature Aging | 2 |
| Cell Reports | 13 | Nature Cancer | 2 |
| Nature | 12 | Nature Medicine | 2 |
| Nature Biotechnology | 10 | Cell | 2 |
| Nature Chemical Biology | 7 | Neuron | 2 |
| Nature Microbiology | 3 | Current Biology | 2 |
| Cell Research | 3 | Immunity, Nature Protocols | 1 each |

**A limit worth stating.** The flagship journals (Cell, Nature and Science themselves) are under-represented. Few of
their papers are in the open-access subset, and Science has none in this sample. What we drew on is the house
style of the families: Nature's research journals and Cell Press's. The rules below hold across both families. A
rule seen in only one or two papers is marked as such.

**A second corpus, for graphical abstracts.** To close that gap for the figure Cell puts on a paper's first page, 78
graphical abstracts from Cell itself (the main journal, 2021–2025) were collected and studied on their own. That
study has its own section below.

## Rules that hold for every kind

1. **Connectors run straight or at right angles, with small rounded corners.** Curves are used only for cycles and
   feedback. A split is a spine with branches (a bus or a bracket), never a fan of S-curves.
   - Flowcharts: Nat Protoc PMC11702153.
   - Signalling: Immunity PMC12302006.
   - Cohort splits: Nat Med PMC12003088.
   - Brackets: Cell PMC12204802.
   - Code: `layouts/common.py`: `poly_path`, `elbow`, `bus`, `bracket`, `ortho_route`.
2. **One icon size for every icon in a row.** Captions go under the icons, centred.
   - Nature PMC11602711.
   - Code: `common.fit_glyph`.
3. **Colour encodes a role, and a group keeps its colour in every panel.** Colour is never decoration.
   - Nature PMC11602716; Immunity PMC12302006.
4. **Activation and inhibition are told apart the same way throughout.** Activation is an arrowhead; inhibition is a
   T-bar (or a ball).
   - Immunity PMC12302006; Cell Rep PMC12204606.

## Gene, protein and construct maps (`layouts/sequence.py`)

**Labels**

| Rule | Seen in | Implemented as |
|---|---|---|
| A label is centred in its box on both axes. On a coding sequence it is centred on the body, not on the body plus its head. | Nat Chem Biol PMC12202187, Nat Commun PMC12402077, Nat Commun PMC12402067 | `_construct`, `_fusion`, `_protein`; `glyphs.cds_head` |
| A box is at least as wide as its label plus padding. Otherwise the label goes above it, on one shared line, with a second line only where two would touch. | PMC12202187, Nat Biotechnol PMC12000389 | `_construct` (slot widths, `_stagger`) |

**Parts and drawing**

| Rule | Seen in | Implemented as |
|---|---|---|
| Every part in a row is one height, and the DNA baseline runs through the boxes' middle. UTRs are thinner. | PMC12000389, Nat Neurosci PMC11802453 | `glyphs.BASE`, `glyphs.BOX`, every SBOL part |
| Flat fills with a thin darker outline (or none): no gradients, shine or shadow on a map. | Nat Protoc PMC11702153, PMC12402077 | `Doc.flat`; `Pen.shine` and `glyphs.draw` honour it |
| An expression construct is drawn as abutting boxes, each as wide as its name and coloured by kind: tags, protease sites, the protein and fluorescent proteins. One construct per row, rows left-aligned. | PMC12202187, PMC12402077 | the `fusion` track |

**Genes, sites and regions**

| Rule | Seen in | Implemented as |
|---|---|---|
| Introns are a plain line (no chevrons); the TSS arrow shows the strand. Exons are numbered in their boxes; a deleted exon is drawn dashed. | Nat Commun PMC12000442, Nat Commun PMC11802743, Nat Aging PMC12003152 | `_gene` |
| loxP and FRT sites are small triangles on the line. | PMC12000389, PMC12003152 | `_on_line` |
| A mutation is a small red mark above the line, with its label over it. | PMC12000442, Nat Commun PMC11802738 | `_marks` |

**Proteins**

| Rule | Seen in | Implemented as |
|---|---|---|
| The protein is a thin pale bar with taller domain boxes. Boundary numbers are small and centred under each boundary, with the two ends always kept. Named regions are bracketed above. | PMC12402067, Nat Commun PMC12102207, Nat Microbiol PMC11602707 | `_protein`, `_regions` |
| A domain whose name does not fit gets the name below, with a leader. | Nat Commun PMC12000517, PMC11802738 | `_protein` |

## Experiment designs (`layouts/experiment.py`)

| Rule | Seen in |
|---|---|
| One time axis. Ticks and numbers sit below it; events come from above, as an icon with a drop arrow. | Nature PMC11602712, Cell Res PMC11701132, Nat Commun PMC12402333 |
| Treatment periods are bars parallel to the axis, in lanes, never on it. | PMC11602712, Nature PMC11602713 |
| Long gaps are broken with "//" and the axis turns ordinal. | Nat Commun PMC12102147 |
| Groups are stacked pills of one width, joined to the subject by a bus and to the axis by a fan-in. | Cell Rep PMC12002411, Nat Med PMC12003088 |
| Repeated sampling is a row of dots under the axis, one row per measurement. | Nat Microbiol PMC11602727, Neuron PMC11802321 |
| A workflow is a row of uniform icons with captions. Straight arrows join the steps; a carriage return joins the rows. | Nat Neurosci PMC11802458, Cell Discov PMC12603066 |
| Readouts are a bracketed list. | Cell PMC12204802 |

## Working models (`layouts/model.py`, membrane and nucleic glyphs)

| Rule | Seen in | Implemented as |
|---|---|---|
| A receptor is a perpendicular stack of domains crossing the membrane in a single TM segment: Ig beads or FNIII rectangles outside, kinase lobes or a bound JAK inside. | Cell Rep PMC12302909 | `receptor`, `receptor_dimer`, `cytokine_receptor`; all membrane glyphs share the TM band `glyphs.TM` |
| A channel is paired half-pills round a pore. A GPCR is seven rounded cylinders, with the heterotrimeric G protein as three lobes. | Neuron PMC11602199, Nat Chem Biol PMC12202187 | `channel`, `gpcr`, `g_protein` |
| The membrane is a band, or a bilayer of lipid heads. | Sci Adv PMC12204174, PMC11602199 | `membrane` |
| A gene in the nucleus is a line with a box and a bent TSS arrow, not a free-floating helix. | Cell Rep PMC12003058, Cell Rep PMC12302258 | the `gene` glyph; `model._genes_on_dna` |
| Connectors take elbows: straight when two nodes share a column, else the route that crosses the fewest other elements and lines already drawn. Curves only by request. | Immunity PMC12302006 | `common.ortho_route`; `"routing": "curved"` to opt out |
| Feedback in a chain loops under the row at right angles. | Immunity PMC12302006 | `common.u_route` |
| Phosphorylation is a small "P" badge at the upper right. | Nat Commun PMC11802746 | `badge_row` |

## Concept figures (`layouts/concept.py`)

| Rule | Seen in |
|---|---|
| A chain is a row of stages. Each stage is a card with a coloured header tab holding a short title, an icon and a caption of one or two lines. | Cell Genom PMC11701258, PMC11701259; Nature PMC11602711 |
| Connectors between stages are straight horizontal arrows that carry a boxed step label. | Nature PMC11602711 |
| One stage into several is a spine with branches, and several into one a fan-in. | PMC11602711 |
| Stage bands are dashed frames with a header tab. | Nat Commun PMC11701134, Cell Discov PMC12603066 |
| Long chains wrap into stacked rows joined by a carriage return, never by diagonals. | PMC11701134, Cell Genom PMC11701255 |
| One take-home line goes under the figure. | Cell Rep PMC11701262 |

## Graphical abstracts: Cell, the main journal (`layouts/abstract.py`)

Cell prints a square working model on a paper's first page: the graphical abstract. It is a figure of its own kind,
so it was studied on its own, and only in Cell itself (not the Cell Press family).

**The corpus.**
- 78 graphical abstracts: every Cell research paper in the PMC open-access subset whose XML carries an
  `<abstract abstract-type="graphical">` image, found by scanning PMC8500000 to PMC12800000.
- By year: 16 from 2021, 60 from 2022, one each from 2023 and 2025.
- All 78 were read on contact sheets and classified by hand (one arrangement each, plus features). The list is kept
  with the study tools, not in the repository.
- Colour and white space were measured on the pixels of all 78.
- **Limits.**
  - Author manuscripts in PMC carry no images. Cell papers are open access mostly when funders require it, and
    2021–22 is heavy with SARS-CoV-2 papers, so the corpus leans to those years and topics. The arrangements and the
    look are the journal's house style, whatever the topic.
  - Nature and Science print no graphical abstract.

**Arrangements** (each abstract counted once, by its main structure):

| Arrangement | Abstracts | Share | Examples | In the code |
|---|---|---|---|---|
| Panels read in order (flow, or a grid joined by arrows) | 19 + 4 grids | 29% | PMC8603072, PMC8784649, PMC9240327, PMC8810349 | `flow` |
| Two (to four) conditions side by side | 16 | 21% | PMC8825346, PMC8808747, PMC9432429, PMC9596383 | `compare` |
| Conditions or stages stacked as bands | 15 | 19% | PMC8525514, PMC8971115, PMC9428596, PMC9439720 | `bands` |
| Mostly data (a structure, plots, a tree) | 10 | 13% | PMC8723827, PMC9531661 | a `plot` item in any arrangement |
| A context with its detail enlarged | 5 | 6% | PMC8896887, PMC9042795, PMC11913777 | `zoom` |
| One subject with what was measured around it | 3 | 4% | PMC8786632, PMC8740935 | `hub` |
| Free arrows, no panels | 3 | 4% | PMC8926910 | (not offered: it is what the layouts avoid) |
| Over time, along an arrow | 2 (and 4 more with a time arrow inside another arrangement) | 3% | PMC8639396, PMC8695126 | `timeline` |
| One organism with numbered steps | 1 | 1% | PMC8598942 | numbered `step`s |

**Measured on the pixels:**
- **Shape.** All 78 are exactly square.
- **White space.** About half of the page is left white (median 56% white pixels; quartiles 14–71%).
- **Tinted panels.** Pale tinted panels fill much of the rest in about a quarter of them (tinted pixels: median 4%;
  upper quartile 29%).
- **Saturated colour is rare.** It covers a median 2% of the page (quartiles 1–4%), in a median of 3 hues.
  - Hues of the saturated pixels: red to orange 43%, cyan to blue 24%, pink 12%, purple 8%, yellow 7%, green 5%.
  - Red against blue is the commonest contrast.
- **The pale tints** (k-means on the pale pixels): #E8ECF7, #DBE5F2 (blue-grey), #F2DFDC, #EBDAD6 (pink),
  #EFF3E3, #DEECD1 (green), #EEF0CD (yellow), #E7D1E2 (mauve). Each spreads its RGB channels by no more than about
  30 of 255.
- **The accents:** #4C81D5, #C94238, #D7BA44, #D0535E.
- **The greys** of header bars and text: #676868, #4F4F4F, #353435.

**Features** (share of the 78 that use each):

| Feature | Share | Examples |
|---|---|---|
| Pale tinted panels | 47% | PMC8525514, PMC8733787, PMC9596383 |
| A data panel (plot, micrograph, structure) | 44% | PMC9097017, PMC9135677 |
| A key | 18% | PMC8639396, PMC9240327, PMC9439721 |
| Up and down arrows for a change | 17% | PMC8577993, PMC9432429, PMC9042943 (doubled for a larger change) |
| Header bars over panels or columns (dark grey or the panel's colour, white bold text) | 17% | PMC8810349, PMC8733787, PMC9490236 |
| A thin frame round the whole | 15% | PMC9684001, PMC11913777 |
| Counts as rows of pictograms, some in colour | 12% | PMC8733787, PMC8810349, PMC9439720 |
| Crosses and checks for outcomes | 10% | PMC8825346, PMC9432429 |
| Broad block arrows between panels (filled grey, or hollow with a dark edge) | 10% | PMC8603072, PMC8947944, PMC9630439 |
| Numbered steps (a number in a circle) | 10% | PMC8598942, PMC9240327, PMC9567273 |
| A table of outcomes: the measure in the middle, a value per condition | 9% | PMC8808747, PMC8825346, PMC9432429 |
| Dashed rules between panels instead of boxes | 9% | PMC8971115, PMC9097488, PMC8702401 |
| A headline above everything | 10% (5 plain bold lines, 3 banners) | PMC9240327, PMC9630439; PMC8896887, PMC9432429 |
| A blocked step crossed by a no-entry sign | 1% | PMC8525514 |
| A take-home band | 1% | PMC8825346 |

**Rules the layout follows:**

| Rule | Seen in | Code |
|---|---|---|
| The page is square; the panels share its height in proportion to what they hold, so the square is filled. | all 78 | `abstract.layout`, `_share` |
| Text is set far larger than in a figure: labels about a fortieth of the width, headers a thirtieth (8.5 and 10.5 pt on the 140 mm square). The 5–7 pt journal rule does not apply; under 6.5 pt is flagged. | PMC8733787, PMC8598942, PMC9432429 | `_K`; `lint.py` |
| Panel tints are the role colour, slightly greyed, lightened to the measured lightness and no more chromatic than Cell's. | pixel study | `tint` |
| Few accents: panels take blue, red, green, yellow and mauve tints in turn; saturated colour is kept for marks and highlights. | pixel study | `PANEL_ROLES` |
| Conditions side by side line their items up by element, so like faces like across the columns. | PMC8733787, PMC8577993, PMC9432429 | `_compare` |
| Outcomes go in a table under or between the conditions: the measure in a pill in the middle, an up, down, cross, check or "+++" at each side; numbers become bars. | PMC8808747, PMC8825346, PMC9097017, PMC9432429 | `_table` |
| A larger change is a doubled arrow. | PMC9042943 | marks `up2`, `down2` |
| Counts are rows of pictograms in full rows (5 + 5), the affected ones in colour or faded. | PMC8733787, PMC8810349, PMC9439720 | `_pictograms` |
| Steps are numbered in filled red circles with white numbers. | PMC8598942, PMC9240327 | `_step` |
| Panels read in order are joined by broad block arrows in the gaps, laid out as a snake so the next panel is always beside the last. | PMC8784649, PMC8603072, PMC8947944, PMC9439721 | `_flow`, `_block` |
| A zoom is a callout: a dashed ring on the part, two lines to the detail panel's top corners, the wedge between them tinted. The detail can be a whole working model. | PMC8896887, PMC9042795, PMC11913777 | `_zoom`, `_callout`, `_embed` |
| Time runs along an arrow that darkens toward its head, with its start and end named under it. | PMC8639396, PMC8808699, PMC9166250 | `_bar` |
| A blocked step carries a red no-entry sign on its arrow. | PMC8525514 | glyph `blocked` |
| A headline, when there is one, is a plain bold line (a banner only if asked). A take-home band is offered but kept out of the templates, as Cell rarely uses one. | PMC9240327, PMC9630439; PMC8896887, PMC9432429; PMC8825346 | `headline_style`, `takeaway` |
| Panels can be boxes in tints (the default), grey cards, outlines, or no boxes at all with dashed rules between them. | PMC8525514; PMC9240327, PMC9630439; PMC9684001; PMC8971115 | `panel_style` |
| A headline can itself be the causal chain: terms in bold, an up or down arrow before each that changes, thin arrows between. | PMC9596383 | `_headline_chain` |
| A key sits in a rounded strip at the bottom. | PMC8639396, PMC9240327, PMC9439721 | `_legend` |

## Cell, Nature and Science, each studied on its own (`styles.py`: `cell`, `nature`, `science`)

The corpus above is mostly the sister journals. To give each flagship a style of its own, 50 papers with a
well-drawn schematic were chosen from each of Cell, Nature and Science (the main journals only), studied apart, and
measured. Selection was by looking: every candidate figure in the open-access subset was put on contact sheets
(698 candidates for Nature, 175 for Science, the 78 graphical abstracts plus in-paper model figures for Cell), the
promising ones were viewed at full size, and 50 per journal were kept. Counts below are over those 50 unless a
smaller number is given; "by eye" counts can be off by two or three.

A caution about Science: its open-access papers of 2020 to 2022 are mostly SARS-CoV-2 work, so the Science sample
leans on virology and structural biology more than the journal does.

### What differs

| | Cell | Nature | Science |
|---|---|---|---|
| Where the schematic lives | the graphical abstract: one square, unlettered block (44 of 50); in-paper model panels are lettered | a panel or a whole figure; 10 of 50 are Extended Data | one panel, usually A, of a composite that is otherwise data |
| Ground | one flat tint in about 30 of 44 abstracts, pale blue-grey most often (`#EDF3F9`) | white in 46 | white in 49 |
| How regions are held | flat tinted bands and rounded sub-panels with a faint keyline | a tint with no outline; frames only for a zoom, a legend, a condition | nothing, or a thin keyline; pale washes in the few editorial figures |
| Hues in one figure | 5 to 8, each bound to a legend | median 3; 28 of 50 use three or fewer | about 4 or 5; restrained ones 2 or 3 |
| Fills | flat or softly shaded; mid-to-pale (median saturation 0.34) | fully flat in 31; small things saturated, large areas pale | flat in most; pastel in about half, saturated primaries in the other half |
| Outlines | none, or a darker tone of the fill | black hairline in about 22, darker tone in 11, none in 17 | thin black keyline or none; a darker tone is uncommon |
| Outline weight | thin, with one heavy register for transitions | one hairline for outlines, arrows and leaders, equal to the text stem (0.15 to 0.3% of the width) | light and even |
| Labels | sentence case; bold for titles and key nouns; capitals for emphasis | regular weight, sentence case, one size (x-height about 1.0% of the width); label text in its object's colour in about 22 | regular; bold titles over panel groups are common |
| Panel letters | bold capitals (in-paper panels only) | bold lower case (38 of 38 lettered) | bold capitals (all lettered figures in the second 26) |
| Arrows between steps | thin black, plus a block arrow for the big transitions (navy, or white with a keyline) | thin black with small filled heads; curves inside cells and cycles | thin black with filled heads; a grey block arrow carrying a time in about 10 of 50 |
| Step numbers | red or maroon discs with a white numeral | none in most; "(1)" or small discs in about 10 | none in most; small circled numbers in a few |
| Reversible steps | rare | a pair of half-headed arrows (6 figures) | rare |

### What each style takes from this

- **`cell`**: a tinted ground, gradient fills with a darker-tone outline, tinted cards with coloured titles, badge
  numbers, block arrows between panels, capital panel letters. The layout it was built for is the graphical
  abstract (the section above).
- **`nature`**: the palette is the set of flat colours that recur across the 50 (cyan-blue `#27AAE1` in 8 figures,
  blue `#1C75BC`, orange `#F7931E` in 5, red `#BE1E2D`, magenta `#EC008C`, teal `#00A99D`, green `#39B54A`,
  yellow `#FFDB0F`; neutral fills `#E7E7E7` and `#B1B1B1`; pale grounds `#E1F3FF`, `#CFD5ED`). Flat fills, a black
  hairline of one weight for outlines and arrows, 7 pt regular labels, lower-case panel letters, no cards, no step
  numbers, plain titles. Things are held by nothing at all (`card: "plain"`).
- **`science`**: pastel fills with one saturated accent, a darker-tone outline, 6.5 pt labels, capital panel
  letters, white boxes with a thin keyline where a box is wanted (`card: "outline"`), thin arrows and no step
  numbers by default. Grey block arrows and circled numbers were the default after the first 24 papers; the
  second 26 showed neither (0 of 26), so they are now something a spec asks for.

### Layouts the three journals use that the engine did not have

Found while re-drawing ten figures per journal (the test loop below) and from the "could not express" lists of the
three studies:

- **A state series** (Nature, 12 of 50: PMC9385479, PMC9556331, PMC10033409): the same object redrawn in
  successive states on one baseline, only the changed part moving or changing colour. Now `model` with
  `layout: "states"`.
- **A cycle** (Nature, 4; Cell, about 4): stages on a ring. Now `concept` with `arrangement: "cycle"`.
- **A grid of drawings and scores** (Cell, about 6: PMC8733787, PMC8769922; Nature PMC7095142): conditions by
  readouts, cells holding a pictogram, "+++" or a mark. Now `abstract` with `arrangement: "grid"`.
- **Lanes on one time axis** (Science, 5 of the second 26; PMC11022498): one ticked axis shared by several group
  rows, each carrying dose marks. Events with `groups` and a `marker` now draw in their rows, and
  `timeline.lanes` gives each group a lane.
- **A scene** (Cell: the reused motif, such as a vessel in every panel, PMC9240327): a frame with kinds of cells
  scattered in it. Now an `abstract` item with `scene`.
- **People as data** (Science: PMC9835930, PMC7164555, PMC7857410): a block of figures coloured by state, and a
  number set large (PMC9799368). Now `pictogram` and `stat` on a `concept` stage.
- **Reversible steps** (Nature, 6): two half-headed arrows. Now the relation type `reversible`.
- **Domain bars that butt against each other** with numbers above (Nature PMC9581776; Cell PMC9135795), and site
  call-outs on angled leaders. Now the way every sequence map is drawn.
- **One closed cell** with transporters on its wall, a pathway inside and a host tissue beside it (Nature PMC8636270). Now
  `model` with `layout: "closed"`.
- **Sources that converge and arms that branch** in a workflow, and brackets that name a group of steps (Nature PMC9402440,
  PMC11922769; Science PMC10026561). Now `sources`, `branches`, `from` and `brackets` in `experiment`.
- **A map and its enlargement** joined by two lines, and two loci side by side (Nature PMC9581776). Now `zoom_of` and `row`
  on sequence tracks.
- **One drawing with its steps inside** (Nature PMC12058521: a germinal centre in two zones with numbered dashed arrows
  between its cells). Now `links` between the contents of a `scene`.
- **Rooms of named people** (Science PMC7164555: who met whom, place by place, day by day). Now a `scene` of kind
  `room` with `names` on its contents.

- **A part that moves** (Nature PMC10033409: a receptor's loop, with a dye pair, in a different place in each
  state). Now `pose` on any element; the receptor reads `loop`, `probes` and `ligand`.

Still out of reach: interlocking custom protein shapes with chemistry inside (PMC9492545), a cartoon registered
over its own micrograph, kinetic schemes with equations as part of the drawing (PMC9021019), an apparatus drawn
as a plan (chambers joined by channels, PMC10069481), and editorial illustration (PMC9799368).

### The test loop

Ten figures per journal were picked from the 50 studied, across the kinds each journal draws. For each one a spec
was written from the original, drawn in that journal's style, and set beside the original. Each pair was scored
from 1 (a different figure) to 5 (would pass for the journal's own) on layout, elements, type and style, and the
differences were written down as a gap list tagged LAYOUT, ELEMENT, STYLE, TYPE, SPEC or BUG. The engine was then
changed and the same ten were drawn again. Each round drew with a frozen copy of the engine. The originals are not
kept in this repository; the figures are cited by PMCID.

| Journal | Figures (PMCID) | Round 1 | Round 2 | Round 3 | Round 4 | Round 5 | Round 6 | Round 7 | Round 8 | Round 9 |
|---|---|---|---|---|---|---|---|---|---|---|
| Cell | 8598942, 9097017, 9596383, 9240327, 8525514, 7103762, 9042943, 9135795, 9439721, 10069481 | 3.2 | 3.4 | 3.9 | 4.1 | 4.2 | 4.4 | 4.7 | 4.9 | 4.9 |
| Nature | 8636270, 9477739, 12058521, 10033409, 9402440, 8967714, 11922769, 9581776, 8791832, 8612924 | 2.3 | 2.9 | 3.3 | 3.7 | 4.0 | 4.2 | 4.5 | 4.9 | 5.0 |
| Science | 8607935, 8809056, 9005165, 7164555, 11022498, 10026561, 10028731, 7164392, 9799368, 9007107 | 3.1 | 3.6 | 3.7 | 3.9 | 4.0 | 4.1 | 4.1 | 4.5 | 4.8 |

The numbers are means of ten on one strict scale. Round 1 was re-scored on that scale after round 2. The round-2
scorers gave Cell and Science 3.9; read again against the round-3 standard they are about 3.4 and 3.6, which is
what the table shows. The round-4 numbers are the scorers' own; a second reading of the same thirty pairs, by
one reader across all three journals, puts them at about 4.0, 3.5 and 3.5 (the difference is in the figures that
are one drawn object: a redrawing that carries every part but not the drawing was given 4 by the scorer and 3 on
the second reading). Scores are a reader's judgement of a pair of images, so a difference of 0.2 means little;
the gap lists are the result that was used. Round 5: the scorers' 4.2, 4.0 and 4.0 read about 4.0, 3.8 and 3.7
on the second reading. In round 5 every figure but one was closer than in round 4, yet only five of the thirty
moved up a whole score: twenty-eight of the thirty now stand at 4 (right structure and manner, visibly not the
original) and two at 5. Round 6: the scorers' 4.4, 4.2 and 4.1 read about 4.3, 4.2 and 4.0 on the second
reading. All thirty were closer than in round 5 and seven stand at 5 (four in Cell, two in Nature, one in
Science); for each of the other twenty-three the scorer named the one thing a reader of the journal would stop
at.
Round 7: the scorers' 4.7, 4.5 and 4.1 read about 4.6, 4.4 to 4.5 and 4.1 on the second reading (one new 5 in
Cell and two in Nature are close calls). Thirteen figures stand at 5: seven in Cell, five in Nature, one in
Science. In Science nine of the ten were closer than in round 6 and none moved: the one thing named for each
in round 6 was built, and the reader now stops at the next thing on the list.
Round 8: the scorers' 4.9, 4.9 and 4.5 read about 4.7, 4.6 to 4.7 and 4.4 to 4.5 on the second reading.
Twenty-three figures stand at 5 (nine in Cell, nine in Nature, five in Science). The second reading keeps
PMC8636270 and PMC12058521 at 4 (their arrows and cells are visibly another drawing) and counts PMC8607935 and
two Cell figures as close calls. Three Nature figures at 5 are still placed by coordinates read off the
original, so those three scores are of pictures placed by eye, not of what the layout does by itself.
Round 9, a short round: the scorers' 4.9, 5.0 and 4.8 read about 4.7, 4.6 and 4.6 to 4.7 on the second reading.
Twenty-seven figures stand at 5 by the scorers; the three at 4 are PMC9439721, PMC7164555 and PMC10028731. The
second reading keeps PMC8636270 and PMC12058521 at 4, gives PMC8791832 a 4 for a page almost half as deep again
as the original's, and counts PMC10033409, PMC11022498 and PMC10026561 as close calls. The Cell figures at 5 were
drawn byte for byte as in round 8. PMC8607935 fell to 4 in this round on an unchanged spec (a change that moved
the rods above the senescent cell left the arriving rod cut by its cell and pushed a name to the cell's top) and
was scored again four times as the element was corrected; its 5 is the score of the last drawing. Two of those
drawings were made where matplotlib was missing, which showed that text was then measured by a flat average;
the widths are now kept in the code and all thirty round-9 drawings were reproduced byte for byte.

What each round changed, from its gap list:

- **After round 1**: how each style holds things (tinted cards, outlined boxes, nothing), sub- and
  superscripts, scenes and grids in an abstract, a closed cell and a state series in a model, cycles, branching
  workflows and lane timelines, flat touching domains with numbered sites and zooms in a sequence map.
- **After round 2**: `size.scale` and panel letters, call-outs to named parts, members named and shaded one by
  one, meters, assemblies, a workflow that feeds a timeline, side reactions on a transporter, a relation that
  ends on a relation, sequence maps at one column.
- **After round 3**: no hyphenation, poses, placed scene members, an item `size`, unframed panels, a shared map
  under the panels, enlarging that never re-arranges a figure; then gene states, dots a scene member emits, a
  virion with its four proteins, a workflow that stays on one row, devices over spans of a timeline, nested
  brackets, relation labels that find clear ground, a closed cell in the declared order, domain names that turn
  or step outside a narrow domain.
- **After round 4**: a saved spec is read and drawn the same again (the scorers met a words-only item that turned
  into a cell when the scale was stepped down; fourteen of the fifty-two specs on hand were read differently the
  second time), a cycle that leans its stages to the sides and keeps long drawings large, a follicular dendritic
  cell that is a branched cell, emitted dots as a close cloud round their member, a docked binder's name set
  under the receptor's posed loop. Then, for round 5: about thirty elements new or redrawn with poses (a
  receptor as a helix bundle, a cut-away rodent, a ruffled macrophage, an epithelium strip, lab ware in the
  journals' manner); an apparatus drawn as a plan; clustered doses on stacked timelines; motif boxes under a
  dotted bracket, number pairs and tiled fragments on sequence maps; a closed cell filled wall to wall; an
  in-cell molecular cartoon; a free diagram with an inset network inside a zoom; scene frames of any element.
- **After round 5**, worked from each figure's "for a 5" list: elements in the journals' own manner (about 310
  now) and small editorial pictures; a panel of an abstract composed freely (drawings at any size and angle,
  curved and right-angled arrows, tinted regions, links across panels); scenes with tinted halves, receptors
  that meet at a contact and a gauge in its own box; an experiment step that holds a row of its own; motif
  boxes at measured sizes and a second zoom row on a sequence map; a closed cell pinned entity by entity, the
  same at any scale.
- **After round 6**, worked from the one thing a reader would stop at in each figure: a flat rodent silhouette,
  mitochondria with cristae, staged plants, a columnar epithelium, a node-and-edge network, an ensemble of loops
  under a receptor, shaped protein parts; headings in one row, clustered cells on an arm and staged drawings
  taller than a day on a timeline; a ring with boxed or round stages; wall proteins as boxes, discs or
  lozenges and relations that turn or loop; arrows from one entity to the columns of a grid, regions fitted
  round entities, drug names on a receptor, scattered clouds, panels with a coloured subtitle.
- **After round 7**, worked from each figure's whole list with the page's proportion first: a workflow that
  starts at the letter's line, event names at a time axis on hooked arrows, lanes whose words wrap, a compact
  block of repeated stages; a zoomed row beside a site name and a boxed site; a key beside its subject with
  the map lifted under it; statistics as entities and scenes that place themselves; a grid item that runs off
  its cell on a graded wash; docked assembly parts and a ruled panel; shaded protein parts, a long locus loop
  and loose ensemble strands; a filament network that fills its cell, two late embryo stages, a flat figure
  with arms out.
- **After round 8**, a short round on what the scorers reported as defects and on depth: an arrow in a
  cartoon row keeps a least length (one had been dropped without a note); scene members without a place are
  drawn beside placed ones and a zoom frame is never empty; every dividing pair is marked; a scene's foot stands
  clear above a long statistic arrow; a small chart takes tick values and a ticked key; lanes of a timeline
  barely taller than their marks, with doses at 5 pt; a chain step left blank so that an arrow runs through;
  a ligand's name above a helix bundle, left of its lid. In a columnar epithelium the rods end above a
  senescent cell and what the cell gives off lies beside and above it, so that its name stands below-right.

What decides the remaining gap is the same in all three journals: a figure whose subject is one **drawn object**
(a cut-away animal, a molecular complex with shaped subunits, an apparatus) is redrawn here from stock elements
and arrows, and reads as a diagram of the original, not as the original. Figures that are diagrams to begin with
(workflows, timelines, domain maps, grids, cycles) score 4 or 5.

Left open after round 4, in the order the gap lists give them: receptors and division arrows on scene members;
the name of a ligand on a receptor's pose; a zoomed detail as a disc with its reactions
round it and a key inside the panel; a closed cell filled wall to wall with exchange labels at the label size; a
type floor for stacked timelines; lab icons in each journal's own manner (a capped flask, a cut bone, a paired
antibody fragment); and the drawn objects named above.

Left open after round 5. What keeps a figure at 4 is now seldom its structure. It is (a) the manner of single
elements (actin as a rod, not beads; a cut piece of bone, not a whole one; an RNA fold with open arms; a
confluent micrograph), (b) where a label stands and how heavy it is (under a ring in bold; grey, between a
strand and its loop), (c) the size of the figure's subject (a receptor twice the height of its bilayer), and
(d) free composition: the illustrated abstracts set their labels and small drawings freely round one subject
with curved arrows, where the layouts here make rows. An editorial illustration behind a set of numbers
(PMC9799368) is not attempted.

Left open after round 6. The editorial illustration is now drawn (small vignettes behind the numbers). What a
reader stops at is one thing a figure: a drawing that is the stock one where the original has its own (a flat
rodent silhouette, mitochondria with cristae, a columnar epithelium, a node-and-edge network, an ensemble of
faint loops under a receptor), a subject smaller than the original's (late embryos on a timeline, plants in a
band, B cells in a scene), or one piece of arrangement (headings in one row along the top, arcs of a ring that
are not alike, a name against its neighbour on a cell wall, arrows that fan out from one entity to the columns
of a grid). Two figures (PMC8636270, PMC9477739) are placed by coordinates read off the original, so their
scores say nothing about a figure nobody has placed by hand.

Left open after round 7. In Cell and Nature what is left is single drawings (a long flat bacterium, docked
protein shapes, two late embryo stages, a filament network that fills its cell, loops as irregular strands).
In Science it is depth, spacing and placement: the originals are shallow strips, and the layouts here leave an
empty band under a panel letter, set event names a line above a time axis, hang a zoomed row far below its
segment, float a tissue strip inside its panel where the original runs it off the edges, and give a key and a
title a depth of their own. A third figure (PMC12058521) has members placed by coordinates.

Left open after round 8. Seven figures stand at 4: a staged workflow whose arms should converge on the first
drawing and whose device should be wider than its day (PMC9439721); a ligand's name that finds no clear place
on a receptor (PMC10033409); a small heat chart without tick values (PMC7164555); dose marks that are legible
only at a size that makes the page a quarter deeper (PMC11022498); a block of stages a third deeper than the
original (PMC10026561); a cartoon row whose arrows have no room (PMC10028731); a long arrow that runs under a
small scene (PMC9799368). Placement without coordinates for a pinned cell and for scene members is not solved.

Left open after round 9. A room in a free diagram does not grow to hold what is put in it (PMC7164555); a long
locus loop gives way when a cartoon row is full, and a proposed step has no least length (PMC10028731); a
staged workflow's device is no wider than its day (PMC9439721). Pages are still deeper than some originals
(PMC8791832 by almost half, PMC8967714 and PMC10033409 by a fifth). Six figures are placed wholly or partly by
coordinates read off the original (Nature PMC8636270, PMC9477739, PMC12058521; Science PMC9005165, PMC7164555,
PMC10028731); what the layouts do for those figures unaided is not measured by these scores.

## Claude Conjectures: how 270 figures make one argument each

Anthropic's Claude Conjectures catalog (Catalog I, published 2026-12-17) gives each of its 270 conjectures one figure.
All 270 were read here: every SVG was measured by script, every figure was looked at as a thumbnail, and six
(22, 38, 42, 54, 152, 273) were read at full size. The figures are © Anthropic PBC and none is kept in this
repository; they are cited below by conjecture id. The `argument` kind (`layouts/argument.py`) and the
`conjecture` style are built from this section; its last table says where each rule lives.

**The figure is an argument in three steps.** Panel a draws the claim, and panels b and c each give one piece of
evidence for it. 268 of the 270 figures have exactly the panels a, b and c.

| What | Measured over the 270 figures |
|---|---|
| Canvas | 800 × 640 units in 259; the other 11 are 800 wide and 616 to 816 tall. No background shape. |
| Panel a | The top two thirds: the letter "b" sits at y = 431 (median; 394 to 465 for nine figures in ten). |
| Panels b, c | Side by side in the bottom third; "c" starts at x = 418 (median; 366 to 466). |
| Margins | 20 units: every panel letter in the left column sits at x = 20, its title at about x = 43. |
| Words | 105 a figure (median; 75 to 182): 46 in panel a, 59 in panels b and c. |

**The titles carry the argument.** A reader who reads only the three titles has the whole case.

- The title of panel a is the conjecture itself, as a sentence with "may" in it (268 of 270): "Some phages may
  read CGGN as a four-nucleotide codon" (42).
- The titles of b and c are findings, stated flat (515 of 540 have no hedge word): "Reads carry the extra
  nucleotide" (42). A panel title is 7 words at the median.
- So doubt is spoken once, in the claim, and the evidence is reported as what was seen.

**Seen and proposed are drawn differently, and the key says so in every figure.** The key (a solid box "seen", a
dashed box "proposed") is at the top right of all 270.

| Drawn as | Means |
|---|---|
| Solid outline (1 unit), full-strength fill | It was observed. |
| Dashed outline (dash 4 3, 1.5 units, usually dark brown `#7B3C20` or orange), pale fill or none | It is proposed. |
| An empty dashed outline with "?" in it | It should exist but nobody knows what it is (42, 152). |
| A dashed arrow with a small lower-case note ("may cut", "possible cause") | A step that is proposed. |
| A cross on the object or an empty box | It is missing or lost (273). |
| In a chart: a dashed or pale bar | What chance or the other explanation would give. |

Dashing is used sparingly: 11% of the outlined shapes in a figure are dashed (median; quartiles 7% and 15%), so the
proposal stands out against a mostly solid drawing.

**Panel a teaches by contrast.** The new thing is almost never drawn alone.

- About 170 of the 270 name the ordinary case in the drawing ("Typical", "Usual", "Most animals", "Ordinary tRNA").
  It comes first, on the left or on top, solid, in blue or grey.
- The new case is drawn beside it with the same shapes in the same order, in orange, with its proposed parts dashed.
  The reader's eye finds the one difference (42: three tRNAs side by side; 152: paternal against maternal DNA).
- Where the cases share stages, the stages are rows named once at the left edge ("DNA", "mRNA", "Protein"): 98
  figures have two or more such row labels. Cases get a centred heading above them (two headings at the median).
- A flat silhouette of the organism beside a heading says who the case is about. Thin grey rules, not boxes,
  separate the cases.

**Colour is a role, not a decoration.** Almost everything is drawn with four hues on white.

| Colour | Role |
|---|---|
| Orange `#E08057` | The subject of the conjecture: the new gene, the unusual lineage, the bar that carries the finding. |
| Blue `#557795` | The known thing it is compared with. |
| Warm greys `#DEDCD1`, `#D1CFC5`, `#87867F` | Context and controls. |
| Yellow `#F0D174` | A third thing worth marking: a site, a motif, a second category. |
| Pale versions (`#FADFCE`, `#CBD9E5`, `#F8F0C9`) | The same roles when proposed, or as a region behind a group. |
| Ink `#1F1E1D` and grey `#5E5D59` | All text. Text is never coloured. |

Fills are flat. One figure in 270 uses any transparency, and none uses a gradient, a shadow or an image. Nearly
every shape has a 1-unit outline in dark grey `#4D4C48`.

**Type has one job per size.** The font is Inter throughout.

| Size (canvas units) | Used for |
|---|---|
| 21, bold | The panel letter. It is the only bold text in the figures. |
| 19 | The panel title. |
| 17 | Headings of cases inside panel a, centred. |
| 16 and 15 | Labels, set inside the shape or right beside it. |
| 14, grey | Secondary facts: n, "control", axis ticks, small notes. |

Everything is in sentence case. Species and gene names are in italics.

**Panels b and c are small charts built to be read in one look.** These counts come from the markup; the bar counts
are approximate.

- Bars run sideways in most panels (about 2,000 wide bars against about 180 tall ones), about three to a panel, so
  each bar's name is a full phrase to its left.
- The bar that carries the finding is orange. The control is grey and is called "control" in grey text under its
  name: 250 figures name a control.
- The sample size sits under the name ("n = 75"): 245 figures. 108 name the null model in words ("by chance",
  "shuffled", "expected").
- There is one axis with a few ticks and a title with its unit; 205 figures have a percent axis. There are no grid
  lines, no significance stars and (bar one figure) no p values.
- A bar too short to see has its value written beside it ("0", "0.2%").
- A small copy of the object from panel a often stands beside the bar's name, which ties the evidence back to the
  drawing (seen by eye, not counted).

**A small set of shapes is reused everywhere** (seen by eye): a pointed box for a gene, a ladder or two lines for
DNA, a line or wave for RNA, a rounded blob for a protein, a cloverleaf for tRNA, lettered squares for bases, a
rounded outline for a cell or virus particle, scissors for a cut. Arrows are thin with small solid heads and run
straight or at right angles.

**Where each rule lives in the code.**

| Rule | Code |
|---|---|
| A claim panel over evidence panels, each with a bold letter and a sentence for a title | `layouts/argument.py`: `_Argument.draw`, `_panel_title` |
| The known case first, the new one beside it, in the same shapes and order; stages named once at the edge | `_columns`, `_rows`; `spec._Norm.argument` gives the first case the role `reference` |
| Seen is solid; proposed is dashed (heavier) round a pale flat fill, in every style | `svg.Doc.paint` with `doc.proposed`; `glyphs.draw(..., proposed=True)`; style tokens `dash`, `proposed_tint`, `proposed_stroke` |
| The seen / proposed key | `layouts/common.seen_key`; `render._seen_key` adds it under models and concepts that propose something |
| Absent is an empty box with a cross; unknown is a dashed outline with "?" | `_Argument._item` |
| A dashed frame round what a case proposes as one thing | `_Argument._frame` |
| Colour is a role: subject, reference, control, third | `styles.ARGUMENT_ROLES` and each palette |
| One job per type size (1.4, 1.27, 1.13, 1 and 0.93 of the label size); only the letter is bold | `layouts/argument._K` |
| Bars sideways, the name at the left with n and "control" in grey under it, one axis with its unit, the value beside a bar too short to see, chance as a dashed bar | `_Argument._chart` |
| The claim says "may"; evidence titles do not; every chart has a control and sample sizes | `lint._argument` |
| Four hues on white, one dark-grey outline, Inter, flat fills | `styles.STYLES["conjecture"]` |

## Statistical charts: how the three journals draw data (`figstyle.py`)

Alongside the schematics, 171 distinct data figures from the main journals were read panel by panel (bar, dot,
box and violin plots, line and survival curves, heat maps, volcano and embedding plots), about a third from each
journal. Only the manner was kept; no data, figure or drawing was copied.

### What the best of them share

- **An open frame.** Left and bottom axes only, ticks pointing out, the axis line as heavy as the data lines,
  four or five y ticks, no grid. Tick labels small and sans serif; axis titles in sentence case with the unit in
  parentheses.
- **A grey or black control against one accent.** Red is the most common accent, then blue, magenta and green.
  A figure uses a median of three hues, and a condition keeps its colour in every panel of the figure.
- **The samples shown.** Bars are solid and start at zero, with the points drawn over them and a capped error
  bar; dot plots show every sample with a mean and its error in black. Box plots are white or pale, with the
  points on top.
- **Statistics.** Nature and Science mostly print the exact P over a plain bracket. Cell is mixed, often stars
  over a bracket with ticked ends. When brackets stack, they are kept as few as the claim needs.
- **Panel letters.** Nature uses bold lower case; Cell and Science use bold upper case.
- **Shape.** Small panels, a little taller than wide for two or three groups (aspect about 0.9).

### Faults seen even in these journals

Rainbow palettes and jet colour maps, a tower of stacked brackets, tick labels too small to read at print
size, bars drawn on a log axis, and one condition changing colour from panel to panel.

### What the chart system takes from this

- **The default palette** (`journal`) follows them: a mid grey for the control (the first group), then brick red, blue, ochre, violet, teal and wine at the chroma the kept schematics use, with lightness steps chosen so that any two stay apart for colour-blind readers. It replaced Okabe-Ito as the default, whose black first colour drew the control as a heavy black block; Okabe-Ito stays one click away.
- **Palettes "As the journals draw it"** (`j_grey_red`, `j_black_magenta`, `j_grey_green`, `j_blue_red`): a
  grey or black control and one accent, each checked for colour-blind safety like every categorical palette.
- **Palettes "Schematic themes"** (`theme_<key>`): each schematic colour theme (`schematics/themes.py`) as a
  chart palette, a grey control, then the subject, reference, third and fourth hues at lightness steps chosen
  so that neighbours stay apart for colour-blind readers (`CHART_L`, `chart_colors`), with pale fills of the
  same hues. A figure and its schematic can then share one set of colours.
- **Three built-in looks** that say where they come from (`provenance`): dots with a grey control, exact P and
  plain brackets; solid bars with open points, stars and ticked brackets; and white box plots in blue and red
  with exact P.
- **Text you can read.** Labels drawn in a group's colour (tick labels, the numbers at risk, a legend) are
  darkened in their own hue until they reach 3:1 on white, so a pale grey control or a sky blue stays legible;
  the marks keep the palette's colour (`figures._readable_text`).

The frame, ticks, fonts and line weights were already drawn this way by the journal styles, so they did not
change. One difference is left open: panels are drawn at a fixed width, so a two-group chart comes out wider
than the journals draw it. An aspect that follows the number of groups would fix this, but it would change
every existing figure, so it has not been made.

## What was dropped

**Journal covers.** The cover generator is gone. Covers are commissioned art: generic motifs scattered at
different depths could not reach that bar, and they are not figures a paper needs.
