# SEA-AD NeuN density: where the error came from, and what changed (2026-11-27)

Task: NeuN+ cells/mm² per cortical layer from 20x DAB tiles; truth is the Allen Institute's HALO quantification.
Metric: `eval/score_seaad_neun.py` (per donor, median relative error over layers; pooled Pearson r over donor-layers).
Development used H20.33.001 and the 12 eval-v1.1 donors only; the 6 v1.2 donors were run once at the end. No other
donor was opened. Measurements are model-free: `eval/seaad_scripted.py` makes the calls a sensible model makes
(load with the sheet's pixel size, QC and exclude failures, segment on hematoxylin, `ihc_positive_cells(DAB,
auto_batch, name=neun_pos)`, re-run with the recommended threshold if it differs, record layers, summarize by layer,
write `layer,neun_pos_per_mm2`, pooled column if offered). Runs, recipes, findings, what the model would see of each
result, and scores: `eval/results/2026-11-27-seaad-scripted/`.

## Diagnosis (old tools, 13 development donors)

1. **Segmentation, not the threshold, was the main error.** NeuN fills the soma (10-20 µm) and DAB masks the
   counterstain, while the hematoxylin is faint and the neuropil carries granular DAB. Hematoxylin "nuclei" ran from
   860 to 41,000 per mm² (median 3,100; e.g. 27,000/mm² in H20.33.032 layer 1, 41,000 in H21.33.030 layer 2): neuropil
   texture became nuclei and somata split. On H20.33.001 only 44% of the stained cells contain exactly one segmented
   nucleus (789 of 1,911 none, 286 several). Positives were 2.3x the truth-implied count (IQR 1.4-3.8x). No single
   threshold rescues these objects: the best absolute OD (0.25, objects >= 20 µm²) still gave a median error of 0.35.
2. **Positivity threshold.** `auto_batch` (isodata on per-nucleus mean DAB) ranged 0.13-0.64 OD across slides, i.e.
   it followed slide intensity but split junk objects. Per-image `auto` is worse (splits every tile).
3. **Denominator (tissue area).** The mask was smoothed OD > 0.04 above "glass" = the brightest 0.5% of pixels.
   (a) Camera noise biased that glass level 6-8 grey levels high; (b) tiles lying wholly inside tissue took their own
   palest tissue as glass (up to 0.035 OD low on dense tiles); (c) pale neuropil of weakly stained slides sits
   0.015-0.04 OD above glass and was counted as glass: H20.33.005 layer 1 tissue 42-48% (truly ~93%), H21.33.009
   (earlier Ornith v1.2 run) 0.5-21% per tile, so layer densities were up to 36x the truth; glass-only tiles (H21.33.030 layer 1) gave 0.
   Fixing the denominator alone moves the development median only 1.03 -> 0.96 (those slides are mostly well
   stained); it matters on pale slides.
4. **Layer 1** has few neurons (truth 2-135/mm²) in the densest granular neuropil (strongest at the pia); the
   per-nucleus path overcounted it up to 50x (H20.33.002: 2,734 vs 118; H20.33.032: 2,721 vs 54). It stays the
   noisiest layer after the change (0.2-6x), but one layer moves a 5-layer median little.
5. **QC.** The absolute sharpness floor (2.0) flagged a pale slide's tiles as out of focus (4 of 17 H21.33.009 tiles
   at 75-89% of their batch median; found on the v1.2 check), and a model that excludes QC failures drops them.
6. **Claude Code** (21-24% median) detected DAB somata directly (hysteresis at ~0.17/0.24 OD, opening 2.5 µm,
   >= 30 µm², solidity, contrast to a surrounding ring) and called glass "bright and unsaturated" — the right
   approach — but with fixed absolute thresholds, so it read the weak slide H20.33.005 at ~1.8x and failed H21.33.030.
7. **Truth caveats.** HALO values track stain intensity (H20.33.005 layer 1 2/mm²; H20.33.028 2-18/mm² in every
   layer), consistent with one fixed OD threshold for the cohort. A threshold that adapts to the slide reads such
   slides like the others, so H20.33.028 stays ~7x off; the tools now flag them (`ihc.marker_weak_stain` fires on
   exactly H20.33.005, H20.33.028, H20.33.015, H21.33.009). H21.33.030's tiles hold almost no NeuN+ somata where
   the truth is 465-908/mm² (patchy stain or misplaced layer polygons): not recoverable from the tiles.

Rule comparison on DAB-detected candidates (prototype, development donors, median of per-donor medians): a fixed
mean OD of 0.30 -> 0.19-0.24 but H20.33.005 reads 0 (error 1.0); per-slide isodata on mean OD 0.37; isodata on log
mean OD 0.17-0.20; **isodata on log peak OD 0.13-0.17**; adding "peak >= 4x the tissue level around the cell" lowers
the mean error 0.224 -> 0.207 (r 0.79 -> 0.83); the unbiased counting frame 0.129 vs 0.166 counting every edge-cut
cell. Several variants were compared on these 13 donors, so the development numbers are optimistic; the v1.2 check
is the honest estimate.

## Changes (general; no donor rules, no HALO values in the tools)

- `ihc_positive_cells(objects='auto'|'nuclei'|'marker')` (`assays/ihc_marker.py`): 'marker' detects stained cells in
  the DAB plane (DAB >= 0.04 OD above the local tissue level, opening 1.5 µm, watershed split 4 µm, >= 25 µm²) and
  calls a cell positive when its peak OD is above one batch threshold (isodata on log peak OD of all candidates,
  capped at 8x the median tissue level, floor 0.10) and >= 4x the tissue level around it; cells touching the
  bottom/right edge are not counted (unbiased counting frame). 'auto' uses it for brightfield DAB unless a
  ring/max/median is asked, there is no pixel size, or >= 70% of stained cells hold exactly one segmented nucleus
  (the synthetic nuclear-stain sets stay per-nucleus, 94%); nuclei segmented on 'od'/DAB always switch to it (a
  per-nucleus call on marker-segmented objects is circular). Results give `objects_why`, `recommended_threshold` with
  its evidence (n candidates, Ashman's D on log OD, quantiles), the batch's pooled density, compact per-tile rows;
  stored as ihc/<image>/<name>/count|pct_of_nuclei|density_per_mm2|threshold|objects. Findings
  `ihc.marker_weak_stain` (batch threshold < 0.35 OD) and `ihc.weak_positive_split`.
- Tissue area: glass level from the smoothed brightest region (unbiased); a tile without glass uses the batch's glass;
  pale tissue (0.015-0.04 OD) counts when tinted (RGB OD spread > 0.006) or textured (SD > 2 grey levels), which
  glass, even vignetted, is not.
- `ihc_summarize(group_by=...)`: per group `<pop>_density_per_mm2_pooled` (all positives / all tissue of the group's
  images, cited as ihc/group/<field>/<value>/<pop>/density_per_mm2_pooled) and `_pct_of_nuclei_pooled`; groups are
  listed first with a note. The output check suggests the `_pooled` column when the sheet asks to pool.
- QC: the absolute out-of-focus floor applies only below 70% of the batch median (or without a batch).
- System prompt, tool descriptions and methods text describe the above.

## Results (scripted pipeline, `eval/results/2026-11-27-seaad-scripted/`)

| development donor | before | after |   | v1.2 donor (checked once, at the end) | before | after |
|---|---|---|---|---|---|---|
| H20.33.001 | 0.334 | 0.109 | | H20.33.031 | 0.766 | 0.135 |
| H20.33.002 | 1.757 | 0.111 | | H21.33.022 | 0.828 | 0.148 |
| H20.33.005 | 2.820 | 0.351 | | H21.33.009 | 7.619 (4 layers missing) | 0.306 |
| H20.33.011 | 2.471 | 0.144 | | H20.33.028 | 97.42 | 6.96 |
| H20.33.020 | 0.978 | 0.235 | | H21.33.041 | 1.665 | 0.092 |
| H20.33.029 | 1.047 | 0.048 | | H20.33.015 | 0.742 | 0.242 |
| H20.33.032 | 3.187 | 0.426 | | **median / mean** | **1.25 / 18.2** | **0.195 / 1.31** |
| H21.33.001 | 1.027 | 0.087 | | **pooled r** | **-0.16** | **0.83** |
| H21.33.010 | 0.401 | 0.173 | | | | |
| H21.33.017 | 0.852 | 0.223 | | | | |
| H21.33.026 | 3.453 | 0.145 | | | | |
| H21.33.030 | 0.679 | 0.796 (worse; see 7) | | | | |
| H21.33.040 | 0.610 | 0.106 | | | | |
| **median / mean** | **1.03 / 1.51** | **0.145 / 0.227** | | | | |
| **pooled r** | **0.43** | **0.83** | | | | |

Model choices the old tools were sensitive to (development donors, median / mean of per-donor medians, pooled r;
mean-of-tiles column, no pooling): default `threshold='auto'` 1.57 / 1.95 / 0.25 before -> 0.144 / 0.225 / 0.83
after; segmenting on 'od' 0.53 / 5.0 / -0.08 -> 0.144 / 0.225 / 0.83; a guessed `threshold=0.3` kept against the
recommendation 1.82 / 1.84 / 0.58 -> 0.53 / 0.43 / 0.79 (the one choice that still costs accuracy).

v1.2 "after" includes the QC fix found on that check; before it, H21.33.009 lost its only layer-2 tile and the v1.2
median was 0.195 as well (H21.33.009 0.284 on 4 layers). The model-free "before" is worse than the Ornith runs (20-40%):
the model sets nucleus sizes and sometimes thresholds; the new defaults remove that dependence.
