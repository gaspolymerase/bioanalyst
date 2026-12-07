I gated all four files and wrote both CSVs, but three data problems mean only two mice's numbers can be used as-is.

## Results (`summary.csv`)

| subject | % donor of live | % Mac1+ of donor | % Mac1+ of host |
|---|---|---|---|
| subject_05 | 79.34 | 6.90 | 2.58 |
| subject_06 | 79.34 | 6.90 | 2.58 (copy of subject_05, see problem 1) |
| subject_09 | 18.93 | 57.64 | 44.61 (dead cells not removed) |
| subject_12 | 13.26 | 40.16 | 48.73 (stain labels swapped in the file) |

`predictions.csv` has one row for each of the 38,982 events.

## Gating strategy
- **One set of gates for every file**, since all four come from the same machine and run. Each cut-off sits in the dip between the negative and positive peaks when the files are pooled:
  - dead: PI (FL3) > 500
  - CD45.1 (FL1) > 450
  - CD45.2 (FL4) > 500
  - Mac1 (FL2) > 500
- **Order:** dead cells are removed first. Live cells are then:
  - **donor:** CD45.1+ and CD45.2−
  - **host:** CD45.2+ and CD45.1−
  - **double-positive:** both markers on; probably two cells stuck together
  - **CD45-negative:** neither marker on; likely debris or red-cell precursors
  
  Donor and host cells are each then split into Mac1+ and Mac1−.
- **PI has no clean dead-cell peak.** The PI signal tails off gradually rather than forming a separate bright group, so the 500 cut-off is a judgement call. Moving it to 400, 600 or 700, or dropping the PI gate entirely, changes each result by at most 0.5 percentage points. Moving the CD45 and Mac1 cut-offs by ±50 channels changes each result by at most 2 points.
- **Denominator:** "% donor of live" counts every live event, including the small CD45-negative group. Using only donor + host instead changes it by less than 2 points.

## Data-quality problems
1. **subject_05.fcs and subject_06.fcs are the same file, byte for byte.** One mouse's data is missing, and the file can't tell us which mouse the data belongs to. Don't count them as two mice; recover the right file from the acquisition computer or the lab notebook.
2. **subject_09 has no PI signal.** The PI channel reads 0 for every event, so dead cells couldn't be removed and its "live" figures include all events. In subject_05 and subject_12, leaving out the PI gate moved the results by at most 0.5 points, so the error is probably small, but it isn't confirmed.
3. **subject_12's file labels FL1 as "CD45.2 APC" and FL4 as "CD45.1 FITC"**, the reverse of the panel. I treated this as a labelling error and kept FL1 = CD45.1, FL4 = CD45.2:
   - On this machine (FACSCalibur), FL1 is the FITC detector and FL4 the APC detector, so APC can't be read in FL1.
   - Subject_12's signal peaks sit where subject_09's do in each channel. If the data columns had really been swapped, the peaks would be swapped too.
   
   **Decision for you:** if the labels turn out to be right, subject_12 flips to 84.9% donor, 48.7% Mac1+ of donor and 40.2% Mac1+ of host. Please check the acquisition template.
4. **Minor points:**
   - About 20–26% of events read exactly 0 on the Mac1 channel, which looks like cut-off at the bottom of the scale; I counted them as negative.
   - With no size or granularity signal (FSC/SSC), debris and stuck-together cells can only be roughly excluded.
   - Subject_05's Mac1+ cells form a broad smear rather than the tight peak seen in subject_09 and subject_12. That could be real biology or a staining difference.

Files are in the working directory:
- `predictions.csv`
- `summary.csv`
- `gating_notes.md`
- `gating_plots.png`
- `analysis_scripts/`
