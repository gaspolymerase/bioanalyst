# Forensics bench: false alarms and detection of the screens on uploaded data

`run_bench.py` measures the screens of `benchanalyst/forensics.py` (section 2 of `docs/DATA-INTEGRITY.md`):

```
FORENSICS_BENCH_WORK=<scratch dir> .venv/bin/python eval/forensics_bench/run_bench.py [--part clean|detect|all]
```

It downloads public data into the work folder (one folder per source), scans every folder, and writes
`results.json` (every finding with its message, every planted case with its outcome). None of the 16 evaluation
tasks is used; the SEA-AD tiles come from donors outside the evaluation set (H20.33.001, H19.33.004), the Cell
Painting fields from another CPJUMP1 plate (BR00116995) and from JUMP cpg0016 source 2 (Yokogawa names).

Run of 2026-12-31, on the round-6 code (rank hash and distribution-matched fine grain for near-duplicates; exact
copies at full resolution for copy-move and shared regions). Round 6 added two Cell Painting sets, chosen by name
before any result: `cp_cpjump1_r10c10` (a clean folder, and the plant base `cellpainting_mito_r10c10`, its Mito
channel) and `cp_cpg0016_src2_C07` (a clean folder, and `yokogawa_dna_C07`, a sparse nuclear stain). The round-5
section below is kept for comparison.

## Round 6

| | round 5 | round 6 |
|---|---|---|
| real-data folders with a warn | 3 of 61 | 3 of 63 (the same three) |
| synthetic folders with a warn | 0 of 32 | 0 of 32 |
| `tile_overlap` info findings | 26 | 30 (more overlaps of the random SEA-AD tiles found exactly) |
| round-5 plants caught at warn | 71 of 108 | **98 of 108** |
| plants on the two new fields | | 54 of 54 |
| scan time, the 93 round-5 clean folders | 145 s | 144 s |

Every image plant is now caught (copy-move 45/45, region pasted from another image 50/50, near-duplicates 35/35,
identical 5/5). The 27 image plants missed in round 5 were copy-move and pastes in `cellpainting_dna` (18) and pastes
smaller than one window at the 384 px matching scale (9). That field is not a sparse nuclear stain, as round 5 called
it: the well's DNA channel holds almost no nuclei (a flat field with camera noise), so the texture keys have nothing
to key on. The bench's plants keep their exact pixel values, and the new full-resolution check finds windows with the
same exact values whatever their texture, as long as their pixels change from neighbour to neighbour (camera noise
does; blank, saturated or speckled background does not). A copy rescaled, resampled or re-compressed after pasting
is still matched by texture only, so in a field like this one it would still be missed. On real sparse nuclear
stains (Yokogawa DNA channel of cpg0016, A01/B05) the texture keys already caught copied nuclei (development check: 36
of 36 copies of 24-96 px in four fields), and so do both checks on `yokogawa_dna_C07` here.

Still missed (10): 30% of a row, a run of 3 values, 5% of a column set to LLOQ/2, the penguins "length" column, and
the replicate duplicates (5 missed, 1 info), unchanged.

**Copies at a lower bit depth.** The near-duplicate test compared the fine grain of the two images as they are. A
percentile stretch to 8 bits clips the brightest specks, which dominate the fine grain of a dim field: the Cell
Painting Mito copy of round 5 (r 0.35) lost it that way (clipping alone gives 0.35; no clipping 0.999). Now the image
with more intensity levels is given the other's intensity distribution first (histogram matching, which undoes any
monotone change, clipping and quantisation included), and the hash gate also takes the hash of pixel ranks. Measured
on 58 Cell Painting channel images (8-bit and JPEG q90/q75 copies, 178 pairs; these images were also used to develop
the check): 9 copies had a plain r below 0.5 (lowest 0.26) and 3 failed the plain hash; after matching every copy
gives r >= 0.97 and passes the rank hash (at most 6 bits). Neighbouring planes and frames (scikit-image cells3d,
brain, nickel, cornea, kidney) and channels of one field moved by at most 0.007 (41 pairs). The bench's planted
copies do not show the gain: the new Mito field's 8-bit copy already gives r 0.94 without matching.

## Round 5: false alarms, 3 of 61 real-data folders (0 of 32 synthetic) raise a warn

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

## Round 5: detection, 71 of 108 planted fabrications caught at warn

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

## Limits this bench shows (round 6)

- Planes, frames or sections saved as files with neutral names look like re-saved copies (warn).
- Copies that were rescaled, resampled or re-compressed after pasting are matched by texture only: in images with
  little texture they are missed, and between images they must be larger than about 16 px at the 384 px matching
  scale. Every plant here keeps its exact pixels, so the bench does not measure this case.
- Exact copies are looked for in images up to 6 megapixels; larger images get the texture keys only.
- Two tiles that overlap by 90% or more (frames shifted by less than a tenth of a side) stay a `region_shared` warn:
  the same area is counted twice, or one image is used twice under two names.
