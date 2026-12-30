# Forensics bench: false alarms and detection of the screens on uploaded data

`run_bench.py` measures the screens of `benchanalyst/forensics.py` (section 2 of `docs/DATA-INTEGRITY.md`):

```
FORENSICS_BENCH_WORK=<scratch dir> .venv/bin/python eval/forensics_bench/run_bench.py [--part clean|detect|all]
```

It downloads public data into the work folder (one folder per source), scans every folder, and writes
`results.json` (every finding with its message, every planted case with its outcome). None of the 16 evaluation
tasks is used; the SEA-AD tiles come from donors outside the evaluation set (H20.33.001, H19.33.004), the Cell
Painting fields from another CPJUMP1 plate (BR00116995) and from JUMP cpg0016 source 2 (Yokogawa names).

Run of 2026-12-30, on the code of this round.

## False alarms: 3 of 61 real-data folders (0 of 32 synthetic) raise a warn

93 clean folders, one dataset each:

| source | folders | with a warn |
|---|---|---|
| Rdatasets tables (GitHub) | 26 | 0 |
| seaborn-data tables (GitHub) | 8 | 1 |
| scikit-learn bundled tables | 5 | 0 |
| repo test data (`tests/data`) | 2 | 0 |
| scikit-image images (2-D, channels, z-planes, frames) | 8 | 2 |
| Cell Painting fields, 5-8 channels (cellpainting-gallery S3) | 3 | 0 |
| SEA-AD tiles, disjoint and randomly placed (S3, non-task donors) | 9 | 0 |
| synthetic generators (16 generators x 2 seeds) | 32 | 0 |

Every warn, with its cause:
- `seaborn_mpg`, `forensics.terminal_digits`: 258 of 397 fuel-economy values end in 0 and 43 in 5. The values were
  recorded to the whole or half mile per gallon and written with one decimal. Real heaping, which is what the screen
  looks for; the message names rounding as one explanation.
- `skimage_brain_slices` (3 pairs) and `skimage_nickel_frames` (15 pairs), `forensics.near_duplicate_image`:
  neighbouring MRI slices and neighbouring frames of a time series saved as separate files with names that carry
  no plane or frame token (`brain_1.tif`, `nickel0003.tif`). Their fine grain correlates like a re-saved copy's
  (see below). The same kind of series with a token in the name (`cornea_t001.tif`, `cells3d_nuclei_z20.tif`,
  `kidney_z03_ch1.tif`) is quiet.

Info findings: 26 `forensics.tile_overlap` on the randomly placed SEA-AD tiles (each an overlap of tiles cut from one
slide) and one `terminal_digits` at info.

Before this round the same folders gave 58 warns in 11 folders: 24 between channels of one Cell Painting or
fluorescence field, 10 between frames that now carry a frame token, 4 tile overlaps (`region_shared`), and one
terminal-digit warn on the breast-cancer table. That warn came from a format effect: areas of 1000 or more are
printed to 4 significant digits plus ".0", so every one of them ends in 0.

### Should the "same image" correlation floor be higher? No.

The near-duplicate screen compares the fine grain (image minus a 1.5 px Gaussian blur) of two 256 px thumbnails
after a perceptual-hash gate. Measured fine-grain r:

| pair | r |
|---|---|
| re-saved copy: gamma, linear rescale, 16-bit kept | 0.98-1.00 |
| re-saved copy: half size | 0.71-1.00 |
| re-saved copy: 8-bit or JPEG (q50-95), 12 of 13 test images | 0.80-1.00 |
| re-saved copy: 8-bit or JPEG of a dim 16-bit fluorescence field (Cell Painting Mito) | 0.35 (missed) |
| two channels of one Cell Painting field (128 pairs) | -0.21 to 0.97 |
| neighbouring planes or frames of one stack (median per set: nuclei 0.41, membrane 0.78, MRI 0.86, nickel 0.95, kidney 0.96, cornea 0.98) | up to 0.99 |

The two groups overlap completely, so no floor separates a re-saved copy from a neighbouring plane or another
channel. The floor stays at 0.5. Such pairs are told apart by their file names instead: images whose names differ
only in a channel token (`ch1`, `_c0`, `_w1`, `C=1`, a dye name, Cell Painting names, Yokogawa `A01Z01C01`) or a
plane/frame token (`_z03`, Opera `p02`, `_t001`, `frame12`) are compared for identical pixels only.

## Detection: 71 of 108 planted fabrications caught at warn

Plants go into clean real data: the breast-cancer table (569 tumours), penguins, Puromycin, DNase, InsectSprays, a
96-well plate of real values, a Cell Painting DNA-channel field (1080 px, 16-bit), a SEA-AD brightfield tile
(944 px, RGB) and scikit-image's human mitosis image (512 px). Image patches are taken where the image has
cells and pasted at offsets not aligned to any reduction grid, 3 places per size.

| fabrication | caught | missed, and why |
|---|---|---|
| duplicate row (another record's values) | 2/3 | copying 30% of the row: below the screen's half-of-the-row rule |
| duplicate column | 2/3 | penguins `bill_length_mm`: a header with "length" is treated as a design column |
| copied run of values in a column | 3/4 | a run of 3 values (12 significant digits; the screen needs 15) |
| copied block of plate wells (2x2 to 3x4) | 3/3 | |
| digit preference (20-70% of values end in 0/5) | 3/3 | |
| non-detects replaced by LLOQ/2 | 2/3 | 5% of the column (the screen needs 10%) |
| GRIM-impossible means | 2/2 | |
| replicate duplicates made identical | 0/6 (1 info) | DNase duplicates with 2-3 significant digits: identical pairs happen by chance, so 1-6 identical pairs are not evidence; 10 give an info |
| identical image under a new name | 3/3 | |
| re-saved copy (8-bit, JPEG q90/q75, flip, rotation, rescale, half size) | 21/21 | |
| copy-move inside an image (24-96 px) | 18/27 | all 9 on the sparse DNA-stain field: 99% of its windows are below the texture floor |
| region pasted from another image (24-96 px) | 9/27 | DNA field 0/9 (same cause); 24-48 px patches in the 944 px brightfield tile and 24 px in the 512 px image: smaller than one 16 px window at the 384 px matching scale |
| the same field shifted by 3% under a new name | 3/3 | |

Before this round, regions shared between images were matched only when the copy was aligned to the reduction grid.
Now the first image of each pair is keyed at every reduction phase (up to 96 keysets per scan). This is what finds
the randomly placed tile overlaps and the non-aligned pastes above. On the same 108 cases, the code before this round
caught 63: 4 of the 30 shared regions against 12 now, and the same result on every other kind.

## Limits this bench shows

- Planes, frames or sections saved as files with neutral names look like re-saved copies (warn).
- An 8-bit or JPEG copy of a dim 16-bit fluorescence image loses the background noise the fine-grain test relies on
  (r 0.35 on a Mito field, below the 0.5 floor): such a copy is missed. The copies of the brighter DNA field in the
  detection table were caught.
- Sparse, smooth nuclear stains: copied or pasted nuclei are not found (too few textured windows).
- Pasted regions between images must be larger than about 16 px at the 384 px matching scale (about 40 px in a
  1000 px image).
- Two tiles that overlap by 90% or more (frames shifted by less than a tenth of a side) stay a `region_shared` warn:
  the same area is counted twice, or one image is used twice under two names.
