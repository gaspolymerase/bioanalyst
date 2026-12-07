# Engine A on the user's real example figures

"Match an example figure" (engine A, `benchanalyst/figmatch.py`, research §6) was built and tuned on 36 figures the
tests draw with matplotlib (`tests/match_examples.py`), where it scored 100% on palette and 97% on chart type. This
note runs it on real figures: the user's own examples, 15 crops from two figure pages of a published paper (kept
outside the repository at `~/Code/cs2680-scratch/style-examples/`, never copied in; only the style tokens and numbers
below are kept). It records what engine A found before and after the changes made for the built-in styles, the
accuracy per attribute, and the panel-grid detection on the two full pages.

"Before" is the engine at `4a11dd94` (main when this work started); "after" is this branch. The table comes from a
script that runs both versions on every crop. `tests/test_figure_styles_examples.py::test_engine_a_on_the_real_example_crops`
and `tests/test_figure_layout_match.py::test_layout_of_the_real_example_pages` repeat the checks whenever the folder
is present (they skip otherwise).

## The crops and what was expected

Truth was read off each crop by eye. Every single-plot crop has left and bottom axis lines only (L), no gridlines and
a white background, except the stacked histograms (a framed box) and the flow contour plots (framed plots inside an
L of arrows). Every violin and bar crop draws open circles (white fill, group-coloured edge).

| Kind (from `examples.json`) | Crops | Chart type expected |
|---|---|---|
| violin_open_dots | r_B, r_C, r_D, r_E, i_B, i_C (time series), i_D (two panels), i_F | violin |
| bar_paired | r_F, r_G | bar |
| histogram_stack | r_G_histograms | histogram (a type engine A did not have) |
| flow_contour | r_C_flow_contour | none of engine A's types |
| umap_feature | i_E_umap_features | none (no axes); a colour scale |
| multi_panel | r_layout_full, i_layout_full | a layout: rows [A, B, C], [D, E], [F, G] |

## Per crop, before and after

| Crop | Kind (truth) | Before: chart · palette (raw colours) · spines/grid | After: chart · points · palette (raw colours) · spines/grid | After: suggested style · layout · colour scale |
|---|---|---|---|---|
| r_B_violin_ns | violin_open_dots (violin; open) | dots · tol_high_contrast (ΔE 3.7, matched) (#5886BF 100%) · None/no grid | violin · open · ex_grey_blue (ΔE 2.1, matched) (#5886BF 100%, #D4D4D4 (grey) 15%) · open/no grid | Violin, open dots · grey vs blue · – · – |
| r_C_violin_stars | violin_open_dots (violin; open) | violin · tol_high_contrast (ΔE 4.7, matched) (#5383BE 100%) · open/no grid | violin · open · ex_grey_blue (ΔE 0.9, matched) (#5383BE 100%, #D4D4D4 (grey) 29%) · open/no grid | Violin, open dots · grey vs blue · – · – |
| r_C_flow_contour | flow_contour (n/a; box) | line · grayscale (ΔE 0.0, matched) (none) · box/grid | line · open · grayscale (ΔE 0.0, matched) (none) · open/grid | – · – · – |
| r_D_violin | violin_open_dots (violin; open) | violin · tol_high_contrast (ΔE 3.5, matched) (#5887C0 100%) · open/no grid | violin · open · ex_grey_blue (ΔE 2.3, matched) (#5887C0 100%, #D4D4D4 (grey) 12%) · open/no grid | Violin, open dots · grey vs blue · – · – |
| r_E_violin_green | violin_open_dots (violin; open) | bar · grayscale (ΔE 0.0, matched) (none) · open/no grid | violin · open · ex_greens_violin (ΔE 2.2, matched) (#62C99D 63%, #3392A3 30%, #2B26FF 4%) · open/no grid | Violin · greens · – · – |
| r_F_bar_paired | bar_paired (bar; open) | bar · colorblind (ΔE 9.0) (#0CBD79 93%, #098692 7%) · open/no grid | bar · – · ex_greens_bar (ΔE 0.5, matched) (#0CBD79 93%, #098692 7%) · open/no grid | Bars + paired lines · greens · – · – |
| r_G_bar_paired | bar_paired (bar; open) | bar · tol_bright (ΔE 8.8) (#0EBD78 94%, #088592 6%) · open/no grid | bar · open · ex_greens_bar (ΔE 0.5, matched) (#0EBD78 94%, #088592 6%) · open/no grid | Bars + paired lines · greens · – · – |
| r_G_histograms | histogram_stack (histogram; box) | violin · colorblind (ΔE 6.6, matched) (#3FBC80 76%, #F5CEA0 20%, #EF6C3A 4%) · box/grid | histogram · solid · ex_hist (ΔE 2.6, matched) (#3EBC80 76%, #F6CFA0 20%, #EF6E3B 4%, #A6A6A6 (grey) 9%) · box/no grid | Stacked histograms · filled · – · – |
| r_layout_full | multi_panel (n/a; no axes) | dots · muted (ΔE 4.6, matched) (#72BD90 66%, #7680BA 34%) · None/no grid | dots · – · muted (ΔE 5.4, matched) (#72BD90 66%, #7680BA 34%) · None/no grid | – · 3 rows (3 · 2 · 2 panels) · – |
| i_B_violin | violin_open_dots (violin; open) | violin · tol_high_contrast (ΔE 3.6, matched) (#5887BF 100%) · open/no grid | violin · open · ex_grey_blue (ΔE 2.5, matched) (#5887BF 100%) · open/no grid | Violin, open dots · grey vs blue · – · – |
| i_C_timeseries | violin_open_dots (violin; open) | violin · tol_high_contrast (ΔE 4.0, matched) (#5187C1 100%) · open/no grid | violin · open · ex_grey_blue (ΔE 2.8, matched) (#5987C0 100%) · open/no grid | Violin, open dots · grey vs blue · – · – |
| i_D_violin_pair | violin_open_dots (violin; open) | dots · tol_high_contrast (ΔE 3.6, matched) (#5887BF 100%) · None/no grid | violin · open · ex_grey_blue (ΔE 1.9, matched) (#5786BF 100%, #D4D4D4 (grey) 14%) · open/no grid | Violin, open dots · grey vs blue · – · – |
| i_F_violin | violin_open_dots (violin; open) | violin · tol_high_contrast (ΔE 3.6, matched) (#5887BF 100%) · open/no grid | violin · open · ex_grey_blue (ΔE 2.5, matched) (#5887BF 100%) · open/no grid | Violin, open dots · grey vs blue · – · – |
| i_E_umap_features | umap_feature (n/a; no axes) | dots · tol_vibrant (ΔE 3.7, matched) (#EE8F79 78%, #488DC9 22%) · None/no grid | dots · – · tol_vibrant (ΔE 4.5, matched) (#EE8F79 78%, #488DC9 22%) · None/no grid | Feature plot · white to red · 2 rows (2 · 2 panels) · White → red |
| i_layout_full | multi_panel (n/a; no axes) | dots · tol_high_contrast (ΔE 8.1) (#17349D 51%, #7BAECE 33%, #F0907C 16%) · None/no grid | dots · – · muted (ΔE 8.3) (#17349D 51%, #7BAECE 33%, #F0907C 16%) · None/no grid | – · 3 rows (3 · 2 · 2 panels) · – |

"Raw colours" are the k-means clusters in CIELAB with their pixel share (fill and edge of one hue merged); greys are the
grey-filled areas the new engine also reports. `ex_*` are the example palettes added with the built-in styles.

## Accuracy per attribute

| Attribute | Crops | Before | After |
|---|---|---|---|
| chart type (violin, bar, histogram crops) | 11 | 7/11 (64%) | 11/11 (100%) |
| open circles | 10 | 0/10 (0%; not measured) | 9/10 (90%) |
| spines (L or box as drawn) | 13 | 11/13 (85%) | 12/13 (92%) |
| no gridlines (and axes found) | 13 | 9/13 (69%) | 12/13 (92%) |
| background white | 15 | 15/15 (100%) | 15/15 (100%) |
| group colours found (every group's colour family among the found colours) | 12 | 6/12 (50%) | 12/12 (100%) |
| built-in style suggested (S1 for the grey vs blue violins, S2, S3, S4, S5) | 12 | 0/12 (no such step) | 12/12 (100%) |
| layout rows of the multi-panel crops | 2 | 0/2 (no such step) | 2/2 (100%) |

The synthetic set is unchanged at its thresholds and above: palette 36/36, spines 36/36, gridlines 36/36, chart type
36/36 (was 35/36), background 36/36, aspect 36/36 (`tests/test_figure_system.py::test_match_accuracy_on_the_generated_set`).

## What failed on the real figures, and the fixes

1. **The axes were lost when points sat on the x axis** (r_B, i_D: no axes, so no chart type; r_E: a bracket line read
   as the x axis, aspect 0.06). Open circles at y = 0 cover the axis line with their white fill, so no unbroken
   horizontal run was found. Now the x axis is the line at the foot of the y axis (the left spine's lowest point),
   bridging gaps of up to 6% of the width; a lower line (an axis arrow, a caption rule) is not taken for it; the plot
   area reaches as far as the coloured data when the axis line is drawn shorter than the data (as GraphPad Prism
   does); a top line counts as a box only if it runs from the left spine to the right one.
2. **Grey groups were invisible.** The palette step ignored every achromatic pixel, so a control drawn as a light grey
   violin with black edges vanished and only the blue treatment colour was found. Light-to-mid grey filled areas
   (opened 3×3 so gridlines and anti-aliasing drop out) are now reported, with the dark edge around them, and weigh
   in on palette snapping against each palette's greys.
3. **Violin vs dots vs bar.** Engine A filled nothing in, so a white-filled violin (i_B, i_F controls) was just an
   outline, a violin reaching the axis (values of 0) was neither a bar nor a violin, and bars with paired lines and
   circles on top lost their rectangle. Shapes are now hole-filled before shape analysis, grey fills count, and each
   shape's width profile decides: a bar stands on the axis with straight sides in its lower half; a violin has a
   smooth outline whose width changes along it (row-to-row width changes under 11% of its mean width), which also
   separates it from a cluster of dots and a mean line (the two synthetic errors). A histogram type was added: wide
   shapes standing on a baseline with a peak on top, stacked rows counted.
4. **Open circles** were not measured at all. They are the small round holes the drawing encloses (a ring's white
   middle); overlapping rings still leave most middles. Solid points are small round filled marks standing alone.
   r_F has only two enclosed middles (three circles overlap each other and the bar), so it says nothing there.
5. **Palettes the examples use were not known.** The nearest known palette was Tol high-contrast for every grey vs blue
   figure and Okabe–Ito or Tol bright (ΔE 9, "not matched") for the green bars. The five built-in styles add their
   sampled palettes (with their fill colours as snapping targets), and a palette is penalised only when the figure
   shows more colours than the palette has colours and fills. A blend over white costs ΔE 0.8 more than a palette's
   own colour, so an exact match wins over a transparent look-alike.
6. **No known palette close.** The card now offers the found colours, left to right as the groups stand (a grey control
   first), with "Use these colours, one per group" selected and the nearest palette shown as a hint.
7. **A feature plot's colour scale** read as two categorical colours (tol_vibrant). A one-hue ramp spread over many
   lightness levels is now detected and snapped to the continuous maps (white → red, ΔE 2.1, on i_E); with no axes,
   "Show data as" is left alone.
8. **Multi-panel crops** gave a meaningless chart type and palette. They now give their rows of panels (below); with no
   axes on the whole page, the palette is only applied if the user picks one.

Matching r_B or i_F now gives S1-like edits: violin, open circles, a tint fill under the edge, and the grey vs blue
palette (`ex_grey_blue`), with "Violin, open dots · grey vs blue" offered as the closest built-in style.

## Panel-grid detection on the two full pages

`benchanalyst/figgrid.py`: whitespace-gutter projection profiles and connected components, no OCR (pytesseract is not
installed and was not added). The full pages are iPad screenshots of Zotero: a status bar and toolbar above, the
caption below, a scroll bar at the right edge; on the recruitment page the toolbar cuts the top of the letters A, B, C.

| Image | Rows found | Relative widths found | Reference (by hand) | Largest difference |
|---|---|---|---|---|
| fig_trm_recruitment_full (2752 × 2064) | [A, B, C], [D, E], [F, G] | [0.207, 0.420, 0.373], [0.525, 0.475], [0.480, 0.520] | [0.206, 0.420, 0.374], [0.525, 0.475], [0.482, 0.518] | 0.002 |
| r_layout_full (its crop) | [A, B, C], [D, E], [F, G] | [0.207, 0.420, 0.373], [0.525, 0.475], [0.480, 0.520] | as above | 0.002 |
| fig_trm_inhibition_full (2752 × 2064) | [A, B, C], [D, E], [F, G] | [0.136, 0.446, 0.418], [0.478, 0.522], [0.587, 0.413] | [0.135, 0.446, 0.418], [0.479, 0.521], [0.588, 0.412] | 0.001 |
| i_layout_full (its crop) | [A, B, C], [D, E], [F, G] | [0.136, 0.446, 0.418], [0.478, 0.522], [0.587, 0.413] | as above | 0.001 |

The reference is each panel letter's x position read off the page, to the next letter (the last panel to the row's
content edge). The result is the same at 900, 1200, 1400 and 1600 px on the long side. None of the 11 single-plot crops
is reported as a layout; i_D (two violins side by side) is one row of two, and i_E (eight small feature plots) two rows
of two (its columns are not separated by gutters wide enough).

How: a full-width rule near the top (the toolbar's edge) ends the app chrome; the caption under the figure is lines of
text after a gap more than twice the gaps between them; slivers at the row ends (a scroll bar, the screen's corner)
are left out. Panel letters are bold glyphs at least 1.3 times the figure's median text height, standing alone with
white space to their left and above, at the top of a band of content; of the candidate sizes, the group whose members
line up best in rows and columns wins (bold titles and tick labels lose). A letter cut off at the top keeps its width.
A row without readable letters is split at the widest gutters that run through the whole row (at least 2.5% of the
width); a piece narrower than 15% of the row or a third of its height, or holding under 12% of its ink (an axis title,
a colour key), joins its neighbour. Letters are named A, B, C in reading order; what they say is not read.

The layout is then put on the analysis (`figlayouts.from_grid`): a layout template of this analysis with the same rows
is used if there is one, else a custom page with the example's rows and relative widths, filled with this analysis's
panels in order (35 mm minimum width kept), shown as a preview to confirm.

## Sampled colours of the built-in styles

| Style | Series (edge, points) | Fills | Other |
|---|---|---|---|
| S1 Violin, open dots · grey vs blue | #000000, #4E80BC | #D4D4D4, #8BABD3 | median dashed, quartiles dotted, in the edge colour |
| S2 Violin · greens | #077E97, #0000FF | #64CB9D, #64CB9D | edges #077E97 |
| S3 Bars + paired lines · greens | #078195, #22B573 | #05BE78, #B0E1B7 | points and pair lines #006837 |
| S4 Stacked histograms · filled | #9A9A9A, #22B573, #006837, #F05A24 | #F5F5F5, #B0E1B7, #A7E1C7, #FBD4A5 | row lines #A6A6A6; the last row highlighted |
| S5 Feature plot · white to red | – | – | map #FFF6F1, #FFCDBB, #FF9F84, #FD7459, #D7312B, #8B0F15 |

## Limits

- Flow contour plots are not one of engine A's chart types: r_C_flow_contour reads as a line chart, its framed plots
  inside an L of arrows as open axes with gridlines, and contour rings as open circles.
- Open circles need at least three enclosed middles; heavily overlapping circles on bars (r_F) say nothing.
- A whole page's colours mix every panel (images, schematics), so a multi-panel paste suggests no palette.
- The layout keeps rows and relative widths only: row heights follow each panel's own drawing, and panels narrower
  than 35 mm (the inhibition page's panel A, 14% of the width) are kept at 35 mm so their text stays readable.
- Panel letters must be bold and larger than the figure's text; a figure with letters the size of its labels falls
  back to gutters.
- Font family and absolute text size are still never claimed.
