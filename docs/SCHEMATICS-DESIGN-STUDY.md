# How journals draw schematics: the study behind the layouts

The schematic layouts in `benchanalyst/schematics/` follow rules taken from published figures, not from taste.
This page explains how those figures were collected, lists the rules, and says where each rule lives in the code.
No figure image is reproduced here or kept in the repository; each rule cites the paper it came from by PMCID.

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

## What was dropped

**Journal covers.** The cover generator is gone. Covers are commissioned art: generic motifs scattered at
different depths could not reach that bar, and they are not figures a paper needs.
