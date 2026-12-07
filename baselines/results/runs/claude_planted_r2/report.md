I've written `predictions.csv` (all 38,982 events) and `summary.csv`. Before using the numbers, note two data problems: **subject_05 and subject_06 are the same file**, and **subject_09 has no usable PI (dead-cell) signal**.

## Results (`summary.csv`)

| subject | % donor of live | % Mac1+ of live donor | % Mac1+ of live host |
|---|---|---|---|
| subject_05 | 80.88 | 7.32 | 3.04 |
| subject_06 | 80.88 | 7.32 | 3.04 ⚠ same file as 05 |
| subject_09 | 19.26 | 57.97 | 44.87 ⚠ no dead-cell gate |
| subject_12 | 13.52 | 40.28 | 48.76 |

Moving any gate by ±60 channels changes each percentage by at most about 1.5 percentage points (subject_05 % Mac1+ of donor varies most, 6.6–8.0%), so the numbers are not sensitive to exactly where I put the gates.

## Gating strategy

The data are on a 0–1023 log-channel scale, and the panel has no FSC/SSC, so I couldn't gate on cell size or remove doublets. I used the same gates for every file, placed at the density dips between negative and positive peaks:

1. **Dead cells:** PI (FL3) above 500 → `dead_PI+`. PI doesn't split cleanly into two peaks, but the events above this cut are mostly ones that have lost CD45 staining, which fits dead cells. Live CD45+ cells sit well below it.
2. **Donor vs host** (live cells only):
   - CD45.1 above 430 and CD45.2 at or below 490 → donor.
   - CD45.2 above 490 and CD45.1 at or below 430 → host.
   - Positive for both → `CD45.1+CD45.2+` (probably doublets).
   - Negative for both → `CD45.1-CD45.2-` (not leukocytes, or debris).
3. **Myeloid:** Ly65/Mac1 (FL2) above 455 splits donor and host into `_Mac1+` and `_Mac1-`. There are seven labels in total.
4. **Summary denominators:** "live cells" means live donor plus live host. Double-positive and double-negative events are left out of the denominators; they are only 1–2% of events.

## Data-quality concerns

1. **subject_05 and subject_06 are byte-identical files** (same checksum). At most one of them is that mouse's real data, and nothing in the files says which. I gated and reported both because each file was asked for, but don't count them as two mice in any statistics. Check the original acquisition files for these two mice.
2. **subject_09's PI channel is zero for every event**, so dead cells can't be removed. Its "live" percentages include dead cells. In subject_12, skipping the PI gate moves the results by less than 0.6 percentage points, so the bias is probably small, but it can't be measured for subject_09.
3. **Mac1 staining in subject_05/06 looks weak or failed.** In subjects 09 and 12 there is a clear Mac1-bright peak (around channel 760) and 40–58% of cells are Mac1+. subject_05/06 has no such peak and only 3–7% Mac1+, which is implausibly low for bone marrow. Treat its Mac1 percentages as unreliable; its very different engraftment (81% donor against 13–19%) is also worth confirming.
4. **Minor points:**
   - The file headers give a range of 262,144 per channel, but the data only go up to 1023, so the files look like they were converted from another format.
   - No time channel was recorded, but marker frequencies stay steady across the acquisition order, so there's no sign of clogs or drift.
   - Many events read exactly 0 (values below the detection threshold); the gates handle these.

Files are in the working directory:
- `predictions.csv`
- `summary.csv`
- `gating.py` (reproduces both outputs)
