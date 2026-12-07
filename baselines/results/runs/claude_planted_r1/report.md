The gates are done and the numbers barely move when I shift the cutoffs. I'm writing up the results now.

All three outputs are written: `predictions.csv` (38,982 events, every event in every file), `summary.csv`, and an extra `qc_flags.csv`. Three of the four files have data problems that affect how far the numbers can be trusted.

## Results (`summary.csv`)

| subject | % donor of live | % Mac1+ of donor | % Mac1+ of host | Caveat |
|---|---|---|---|---|
| subject_05 | 80.98 | 7.16 | 2.40 | Same file as subject_06 |
| subject_06 | 80.98 | 7.16 | 2.40 | Same file as subject_05 |
| subject_09 | 19.26 | 57.97 | 44.97 | No dead-cell gate possible |
| subject_12 | 13.53 | 39.72 | 48.32 | Labels for CD45.1 and CD45.2 swapped in file |

## Gating strategy
No FSC/SSC were recorded, so I couldn't gate on cell size or remove doublets by scatter. The values are on a log scale from 0 to 1023. Each cutoff is set separately for each file, at the lowest point between the two peaks of the smoothed distribution.

1. **Empty events:** all four channels at zero → `debris` (10 events, all in subject_09).
2. **Dead cells:** PI (FL3) at or above the low point before the bright PI peak (cutoff 862 in subject_05, 944 in subject_12) → `dead`. These dead cells are mostly negative for both CD45 stains.
3. **Donor vs host,** among live cells, using CD45.1 (FL1) against CD45.2 (FL4):
   - positive for both → `doublet` (a donor and a host cell stuck together, 18–30 per file);
   - negative for both → `cd45neg`;
   - CD45.1 only → donor; CD45.2 only → host.
4. **Myeloid cells:** Mac1 (FL2) above the low point (cutoff 427–541) → `donor_mac1pos`, `donor_mac1neg`, `host_mac1pos` or `host_mac1neg`.

"% donor of live" means donor ÷ (donor + host) among live single cells. If you divide by every live event instead (counting the CD45-negative ones), the figures drop by about 1 point: 79.8, 19.0 and 13.2.

**Robustness:** moving every cutoff by ±50 units, or the PI cutoff down by up to 250, changes each percentage by less than 0.5 points.

## Data-quality concerns
1. **subject_05 and subject_06 are the same file, byte for byte.** One mouse's data is missing or the file was copied under the wrong name, and I can't tell which mouse these events belong to. `predictions.csv` covers both files as required, and `summary.csv` gives both rows the same numbers. Don't count them as two mice in any statistics; ask whoever exported the files for the real subject_06 file.
2. **subject_09 has no PI signal:** the PI channel is 0 for every event, so it was probably not recorded or not exported. Dead cells can't be removed, so its percentages are of all single cells positive for one CD45 stain, not of live cells. In the other files dead cells are only about 0.3–0.7% of events, so the bias is probably small.
3. **subject_12's file says CD45.2 APC is on FL1 and CD45.1 FITC is on FL4.** On a FACSCalibur, APC can't be detected in FL1. The data also show that FL1 holds the FITC stain: cells bright in FL1 have higher baseline signal in the Mac1 and PI channels than other cells (median Mac1 signal 114 vs 44). That spillover is typical of FITC, and subject_05 shows the same pattern. So only the labels are swapped and the data are in the normal order; I gated by detector as in your panel. If I had trusted the file's labels, subject_12 would have come out at about 86% donor instead of 13.5%.
4. **subject_05/06 look biologically odd:** only 2–7% of cells are Mac1+, against 40–58% in the other two mice, and those Mac1+ cells are about half a log brighter. It may be real, but it is worth checking that this sample really is bone marrow stained with the same panel and settings.
5. **Other checks:** I found no change in composition over the course of each run and no duplicated events within any file. A handful of events hit the top of the scale.

The gating code is `../_scripts_r1/gate.py`, kept outside the data folder; run it from the data folder with `python3 -I ../_scripts_r1/gate.py .` to regenerate all three CSVs.
