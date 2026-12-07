# BenchAnalyst data, non-scRNA part: sources, builds, checks

Rebuilt 2026-11-19 on the laptop (macOS 26.6.2, arm64) because the original data folder (built Nov 3-4
on another machine) was not here. The scRNA tasks (`cellxgene/`, `task_scrna_*`,
`labels/*_celltypes.csv`) were built separately; see `SOURCES.md`.

Code: frozen eval checkout `~/Code/cs2680-eval/project` at tag `eval-v1.1`
(commit 13337244a6c7a09c571ae4513e1840c8f748a8c4), with its own `.venv`. No code was edited.
Commands below run from that checkout with `D=~/Code/cs2680-scratch/benchanalyst-data`.

## What the suites read under D

| Suite (eval/) | Reads |
| --- | --- |
| ca5090_suite.sh, sandbox_suite.sh, biomni_suite.sh, ablation_suite.sh | `task_hsct/`, `task_planted/`, `labels/hsct_labels.csv` |
| ca5090_suite.sh, ELISA part | nothing under D: `run_elisa.py` generates plates into OUT/elisa/tasks (seeds 100+i) |
| rare_suite.sh | `task_Nilsson_rare/`, `task_Mosmann_rare/`, `labels/{Nilsson,Mosmann}_rare_labels.csv` |
| seaad_suite.sh (via hpc_main_suite.sh) | `task_seaad_<donor>_NEUN/`, `labels/seaad_<donor>_NEUN.csv` for the 12 held-out donors |
| scrna_suite.sh | scRNA part (not built here) |

The dev donor H20.33.001 is built as well (`task_seaad_H20.33.001_NEUN`); no suite reads it.

## Tool versions

- Python 3.13.7 (eval `.venv`): numpy 2.5.4, pandas 3.1.0, scipy 1.17.1, flowio 1.4.0, rdata 1.1.0,
  tifffile 2026.10.15, zarr 3.4.2, matplotlib 3.11.2, scikit-image 0.26.0.
- Not in the eval venv, needed by `make_seaad_task.py` (xlsx reading, JPEG tiles in the .svs). Installed
  with `--no-deps` into a side folder, `~/Code/cs2680-scratch/pyextra`, and put on `PYTHONPATH`, so the
  frozen venv itself was left alone: openpyxl 3.1.5, et-xmlfile 2.0.0, imagecodecs 2026.11.11
  (`uv pip install --python .venv/bin/python --target ~/Code/cs2680-scratch/pyextra --no-deps openpyxl et-xmlfile imagecodecs`;
  uv 0.8.14). The Nov 4 build had installed openpyxl and imagecodecs into its venv directly.
- R 4.6.2 (Homebrew 7.0.15, `brew install r`), BiocManager 3.23, SummarizedExperiment 1.42.0
  (`BiocManager::install("SummarizedExperiment")`). HDCytoData/ExperimentHub packages were not used.
- curl 8.7.1.

## 1. FlowCAP-I HSCT (CRAN package ks) and the planted copy

Source: https://cran.r-project.org/src/contrib/ks_1.15.3.tar.gz (CRAN, current release), saved to
`raw_hsct_ks/`. R is not needed: `rdata` reads the .RData.

| File | sha256 |
| --- | --- |
| raw_hsct_ks/ks_1.15.3.tar.gz | 95b540db5fd385ad2eca9c1d2914473eed74ba91bf59c85ef7debfbaadccb82d |
| raw_hsct_ks/ks/data/hsct.RData (md5 4d7c1de5..., as in the package's MD5 file) | 19f07251e0d3839b649d92536877f839262e12bb5d4b003cf1a4878e5038ae07 |

The tarball and hsct.RData are byte-identical to the copies on ca5090 (`~/benchanalyst-baselines/data/ks.tar.gz`,
`ks/data/hsct.RData`).

```
tar xzf raw_hsct_ks/ks_1.15.3.tar.gz -C raw_hsct_ks ks/data/hsct.RData ks/DESCRIPTION ks/MD5
.venv/bin/python baselines/make_hsct_task.py --rda $D/raw_hsct_ks/ks/data/hsct.RData --out $D
.venv/bin/python baselines/make_planted.py --task $D/task_hsct --out $D/task_planted
```

Reference copy: `raw_ca5090_hsct/` is `scp` of ca5090 `~/benchanalyst-baselines/data/{task_hsct,labels}`
(read-only use).

| Output | sha256 | vs ca5090 |
| --- | --- | --- |
| task_hsct/subject_05.fcs | f1d2f4e2bd65c7e73e227a69bbde55bea7512345cace4c196e89db3afea9379b | identical |
| task_hsct/subject_06.fcs | e04ad993b586dfb2bbe0257532904036840cd3eacfdfb464b2f472eecfaff068 | identical |
| task_hsct/subject_09.fcs | 09d2f8fbf81a3346988a6c2c043759c03e456a4ef6bab2b14c1aa5640ad8fb31 | identical |
| task_hsct/subject_12.fcs | 882f24709159cb259276f65280e67faa5f2321be49c6388296f8033fae53e7ee | identical |
| task_hsct/task.md | c119cb2e8dc653282a505525bb69744d5b04f1b68afe61c7e241f9f427518925 | identical |
| labels/hsct_labels.csv | 9314465867a0d64aa870674dae27463da65cc553b9b74092d9a8132c7b7b8f40 | identical |
| task_planted/subject_05.fcs, subject_06.fcs | f1d2f4e2... (= HSCT subject_05, by design) | no reference copy |
| task_planted/subject_09.fcs | b5cbb02fcf441e23688e3b1cc23011fa130c2a2474d3ff3bc016b4a92a5616a1 | no reference copy |
| task_planted/subject_12.fcs | 5b02efd4b1403c7c2282269625df18b60b3199a9ed2dbdebcac1e799a580bbdb | no reference copy |
| task_planted/task.md | c119cb2e... (= HSCT task.md) | no reference copy |

## 2. Rare populations (HDCytoData Nilsson_rare, Mosmann_rare)

Route: the ExperimentHub files fetched directly by ID (as on Nov 3), then `eval/hdcyto_export.R` with R +
SummarizedExperiment. Downloads in `raw_hdcyto_eh/`; the CSV export in `hdcyto/` (same path as Nov 3).

| File | URL (redirects to) | bytes | sha256 |
| --- | --- | --- | --- |
| Nilsson_rare_SE.rda (EH2248) | https://experimenthub.bioconductor.org/fetch/2248 (https://mghp.osn.xsede.org/bir190004-bucket01/ExperimentHub/HDCytoData/Nilsson_rare/Nilsson_rare_SE.rda) | 2398603 | ce14c2d67ef4ac95cfabbf4befb76e4f3d7619f8fc11903a464e340825abc1dd |
| Mosmann_rare_SE.rda (EH2250) | https://experimenthub.bioconductor.org/fetch/2250 (https://mghp.osn.xsede.org/bir190004-bucket01/ExperimentHub/HDCytoData/Mosmann_rare/Mosmann_rare_SE.rda) | 23065245 | 7a16ef7c9839b4b7376eaa80db2b47f2e38e6f4ca6a478e66f56633974523f35 |

Byte sizes equal the Nov 3 downloads (session log).

```
Rscript eval/hdcyto_export.R $D/raw_hdcyto_eh $D/hdcyto
.venv/bin/python eval/make_rare_task.py --src $D/hdcyto --out $D
```

Output: Nilsson_rare 44140 events, 358 HSC; Mosmann_rare 396460 events, 109 activated (as on Nov 3).
File sizes equal the Nov 3 build: bm_donor1.fcs 3356331, pbmc_flu.fcs 34890489, task.md 856 / 996 bytes.

| Output | sha256 |
| --- | --- |
| task_Nilsson_rare/bm_donor1.fcs | 5365b0d19ba4ddfeb568d290cbbbd446dfbb4defea9542fd595352859d4be94b |
| task_Nilsson_rare/task.md | 2e455a77e2976948f81d3e87c2819a4db79a65a0f9e374c0523946d43936c3f7 |
| task_Mosmann_rare/pbmc_flu.fcs | 81780df3d25d9441459f3ed6913e8f8c89b048814b65bee8f533e7d1545299c1 |
| task_Mosmann_rare/task.md | 9f29cf857edfc047f40b497c725a9ab9b20c78695a2336035394c0ef0bfffb6e |
| labels/Nilsson_rare_labels.csv | 72fb3824609081ca20ef36910c6a0dc1b7a5dd623e25352d800792bac49bc5ec |
| labels/Mosmann_rare_labels.csv | cadb4f600dc1c563083e4f78143df09eff14cafe03955fafd9a2f2e527e6b191 |

## 3. SEA-AD NeuN IHC (MTG)

Truth: the June 2026 quantification workbook (the same URL and byte size, 1568221, as the Nov 4 download):
https://cdn.prod.website-files.com/689cfbd308fa7373b604d290/6a4579d1d67150b0e69ad044_sea-ad-quantitative-neuropathology-063026.xlsx
-> `raw_seaad/quant.xlsx`, sha256 77d2e6164233a5a8aea5316fb0c54b27dc945930d901751657af1034f3b69d93.
Note: the bucket's `full-tabular-data/` now holds `*_all-values_aibs-ids_20250922.csv` files (modified
2026-11-16) and no xlsx; the builder uses the website workbook, as on Nov 4.

Slides: public bucket `sea-ad-quantitative-neuropathology`, only the NeuN slide (`.svs` + `.annotations`)
of each of the 13 donors, from
`https://sea-ad-quantitative-neuropathology.s3.us-west-2.amazonaws.com/middle-temporal-gyrus/<donor>/<slide>/<slide>.{svs,annotations}`.
Saved to `raw_seaad/pilot/<slide>/` (dev donor) and `raw_seaad/heldout/<slide>/`, 10 GB in all. Every
file's size equals the bucket's Content-Length and the size logged on Nov 4.

| Slide | .svs bytes | .svs sha256 | .annotations sha256 |
| --- | --- | --- | --- |
| H20.33.001-A7-NEUN (dev) | 938508399 | 52333c5b788da312bfde59ea37985cf0cb10e9cabe20d115047b3b932dec1f7a | 153a609f86b2c6e3a8417de3c0923fe45082f226dc7a35346d75815425f28e71 |
| H20.33.002-A06-NEUN | 889587687 | 567a3fad3556d693784b1eb89d75c82aa849c32ece65b350bb501fe0a6cd767d | 7179a68bc5e9bca0ce59134d10a6897398d1bab0012f617d2a57ef7bf18dc9da |
| H20.33.005-A6-NEUN | 1085606629 | 7fad3da454c7e1b6d42334b10bf1ee385371611aa713ecd4c375558cf20e71a6 | 7dbd2c5fd01a6d4862b859569ab811b6c78b4ee8fd6d7ad6ff36c86a0ef73f27 |
| H20.33.011-A07-NEUN | 937521531 | f601fa8a32ad7432d2764334cfff8e92908bb587406cab23ff72214266473cc6 | 7b5e21fb633c37529e54f8f5e0bce91fa45357213493d7ff62c172f40d7e77a3 |
| H20.33.020-A07-NEUN | 644069541 | b59d57e935046241dd9a072ddc0e507992d884c9e00d02884aa0a91c0e85f32c | 128ad6a87ae9c12a38cde36c4312db0d61523a6d677604328ea3e471708d1bf8 |
| H20.33.029-A06-NEUN | 822177411 | d3604305095782955fb2429d768a1700d658a3805815d8a6438dfb4c6e77fa8c | 3ff3d90a3b4c2c646d67b381423c898f212274dbb760475e87065512db9fe121 |
| H20.33.032-A07-NEUN | 756018539 | cdd257aca11498b0ade7ed917c401a48e460d0b52165bf755bb3895154ab44ee | 2b0d2b6c17967a60569043a3d32d85d98b1ff6e4f987f9d8f5e3045025bae41b |
| H21.33.001-A06-NEUN | 797794971 | 86ae2ce984d6127b02c949448a6b127ef66bbc26e163a0919bea48cfec4f6b8d | a4af652b2d7130e695e97c5289b91051f072514b0f42deab82ce47b9cd017ae8 |
| H21.33.010-A07-NEUN | 704892669 | cf724c6557567861766d3223e726db0fe62906fdd4252f4f687712f435d51148 | fb3b35bb3fff663f738c9661ed2fecace1f0e136e5bc2e7b6b78c5171c7f6713 |
| H21.33.017-A06-NEUN | 1042510027 | 6cc42f98afc960d7412f20bbdff1435c9422a41529e9c169a7094f531e22b77c | 7421e4b4bbcbdc9fbc0d92b8dfd0bb82d36dbe348c74a7f4d42db405776fba52 |
| H21.33.026-A06-NEUN | 811121197 | e4cca86df3d85d812c53821e70e9a691f4b0e9d7152c8c3b33824071e9cfa0aa | 3555edbe6c3e6f93eee0cf320b8050e18e659b072d38e50daea5ca699e626a13 |
| H21.33.030-A07-NEUN | 882204689 | 6cb3d4c8c6eebbec5448a4f3138da389a025c31abd1877b4ed6d0238d06c1d7a | da333ed27dd492bd4d48c0bee46a3c687dea95af07712ea7d2645cd8cd832acf |
| H21.33.040-A7-NEUN | 796638307 | e2ffc27548298112141356d35abcc0c3e3597531a7f11c9c3f57e216077f08d4 | e9c75dacea9f358b60c7f51e2b6e1a5ca78abbdda8e636b787aff42c131996a2 |

Build (defaults: 4 tiles per layer, 1024 px, seed 0):

```
export PYTHONPATH=~/Code/cs2680-scratch/pyextra
.venv/bin/python eval/make_seaad_task.py --slide $D/raw_seaad/pilot/H20.33.001-A7-NEUN --quant $D/raw_seaad/quant.xlsx --out $D
for s in $D/raw_seaad/heldout/*-NEUN; do .venv/bin/python eval/make_seaad_task.py --slide $s --quant $D/raw_seaad/quant.xlsx --out $D; done
```

Tiles per layer (L1/L2/L3/L4/L5-6) equal the Nov 4 build for every donor: 001 4/4/4/4/4, 002 4/4/4/4/4,
005 4/4/4/3/4, 011 4/4/4/1/4, 020 4/4/4/4/4, 029 4/3/4/4/4, 032 4/4/4/4/4, H21.001 4/4/4/1/4,
H21.010 4/4/4/4/4, H21.017 4/4/4/4/4, H21.026 4/4/4/2/4, H21.030 4/4/4/4/4, H21.040 4/4/4/4/4.
Each truth file has 5 layers, none missing.

Task digests (sha256 of the folder's `shasum -a 256 *` listing):

| Task | files | digest |
| --- | --- | --- |
| task_seaad_H20.33.001_NEUN | 21 | 154aa5620d653f9bc1d8ee69ab6f993d838280a120b402bdf0c23de79eebcb65 |
| task_seaad_H20.33.002_NEUN | 21 | 4ff9aa9e113a176c2d00eeaf892102240f3f9f87e2927aeeba9a3f198555e85f |
| task_seaad_H20.33.005_NEUN | 20 | b0013012d64a3fd5c5b96f429d96af56606037dfa6bdf30b3ecbba1e9f967235 |
| task_seaad_H20.33.011_NEUN | 18 | a93e96f2ad9b616b39ee663340067c8fde6b968ee84b4b075c7b01f04ab1d041 |
| task_seaad_H20.33.020_NEUN | 21 | 6d7b5d64a4d227a6a53845b398b432df420b3b7e10661ce2ae78cb4f5512cf11 |
| task_seaad_H20.33.029_NEUN | 20 | ac8810866caf49ae7179fa7f1e95b6a3cef4a4115583f40f1b69a9aa360ff208 |
| task_seaad_H20.33.032_NEUN | 21 | f4f3ca439004f2a2e6a7cb81b676515ad3670da8f117f1af2a211154abe88ed5 |
| task_seaad_H21.33.001_NEUN | 18 | d8ab9784a1f445a4fe5cb5c61c6ee0c0954b6c0310aca691114435ec9e430e46 |
| task_seaad_H21.33.010_NEUN | 21 | 508797812ad7dc03076e179a68309fc70579e7bd74452c41329fe8130483a3cc |
| task_seaad_H21.33.017_NEUN | 21 | 6dbe3fb4da66658fdaccb1b6e6d0bbbaf438877d8e80f3b006b728252db8a076 |
| task_seaad_H21.33.026_NEUN | 19 | f1c71e45ddc4b84a0462c6060a652a8805a9c319e8c260c864b504f21786294c |
| task_seaad_H21.33.030_NEUN | 21 | f308ade9d4b31079be82261391f0b7ebbae8ae686bda9a5966058038d4f7303c |
| task_seaad_H21.33.040_NEUN | 21 | 65e6c048b7a11f91797ed34999200d16e37d33ea3f339c8c62d1932f0a5b1cac |

Truth files `labels/seaad_<donor>_NEUN.csv` (sha256): H20.33.001 a54b9392..., 002 41311cdb...,
005 1a45d68c..., 011 1942fc1e..., 020 cbc4ad42..., 029 9ae96fbf..., 032 7f09e238..., H21.33.001 bc2f56b4...,
010 942aefa3..., 017 10b2f87d..., 026 ab3208d8..., 030 371169ef..., 040 872aa9e3... (held-out values not
printed here).

## 4. ELISA

Nothing to build under D. `eval/run_elisa.py` (called by ca5090_suite.sh) makes 5 plates with
`benchanalyst.synth_elisa.make_plate(seed=100 + i, plant=PLANTS[i % 5], dilution=2)` into OUT/elisa/tasks.

## Checks (2026-11-19)

1. HSCT: built files byte-identical to the ca5090 copy (table above). `baselines/score.py` on the rebuilt
   labels reproduces every stored `score.json` exactly for `eval/results/2026-11-10-qwen3.6-main/flow/flowcap/agent_{hsct,planted}_r{1,2,3}`
   (gating F1 0.62/0.966/0.966 HSCT, 0.594/0.521/0.439 planted; summary error 1.07/0.81/0.81 and
   16.33/15.28/15.31 pp). `2026-11-03-qwen3.5-r3` runs kept no predictions.csv, so only their summary
   error can be re-scored: identical to stored (0.65/0.67/1.18, planted 0.77/0.80/0.27), and every
   per-subject summary field matches.
2. Planted copy (no reference copy exists): replaying the recorded flow tool calls (no model) of the 6
   qwen3.6 runs on the rebuilt task_hsct/task_planted gives byte-identical tool results for all replayed
   calls (planted 8/8 per run, HSCT 22, 4 and 25 calls; one HSCT r3 `flow_tree` result was stored truncated
   at 4000 chars and matches as a prefix). This covers flow_load (event counts, duplicate-file, dead-PI
   and swapped stain-name findings) and per-channel quantiles.
3. Rare: `eval/score_rare.py` on the 6 saved run folders reproduces n_truth, pct_truth and pct_reported in
   each folder's results.jsonl (one pct_reported differs in the 17th digit: float parsing). The 4 agent
   runs kept recipe.json but not predictions.csv; replaying each recipe on the rebuilt FCS and labelling
   the named population reproduces named_n / named_tp / named_f1 / best_f1 exactly:
   r1 Nilsson r3 18/13/0.0691, r1 Mosmann r1 107/9/0.0833, r2 Nilsson r2 29/22/0.1137, r2 Mosmann r3 8200/25/0.006.
4. SEA-AD: dev donor H20.33.001 truth 53.6/475.2/238.6/527.4/273.8, rounded 54/475/239/527/274 NeuN+
   cells/mm^2 (PROTOCOL.md). The rule draw (numpy default_rng(0), 12 of 83 donors) gives the same 12
   held-out donors. Building twice gave identical hashes for every file (H20.33.001: 21 files;
   H21.33.026: 19 files, plus the truth CSV). Re-running the Nov 4 dev shakeout (no model) on the rebuilt
   tiles gives the Nov 4 numbers exactly: default settings 42/421/135/242/35 and 'od' + 'auto_batch'
   20/566/271/548/264 (PROTOCOL.md), and the same first-tile QC/positive-cell values (tissue fraction
   0.987, 159 nuclei, 12 positive), so the tiles carry the same pixels as on Nov 4. Folder sizes match the
   four logged on Nov 4 (002 42M, H21.026 45M, H21.030 31M, H21.040 42M).
5. ELISA: regenerating the 5 plates reproduces `2026-11-10-qwen3.6-main/flow/elisa/tasks` byte for byte
   (`diff -r`, plates and truth files).

## 3b. SEA-AD NeuN IHC, v1.2 held-out donors (added 2026-11-23; see the repo's `project/eval/HELDOUT-v1.2.md`)

Six further donors for the v1.2 (and later) held-out measurement only, drawn by rule with
`project/eval/draw_seaad_v12_donors.py` (it reads donor IDs and layer completeness only): of the 71 MTG donors with
NeuN truth not used so far, in `numpy.random.default_rng(1).permutation` order, the first 6 with all five layer rows
and a NeuN slide on the bucket (the first 6 in the order all qualified). Same truth workbook (`raw_seaad/quant.xlsx`,
sha256 77d2e616..., unchanged), same bucket route (still works), same builder and defaults. Slides saved to
`raw_seaad/heldout_v12/<slide>/`; each file's size equals the bucket listing's.

| Slide | .svs bytes | .svs sha256 | .annotations sha256 |
| --- | --- | --- | --- |
| H20.33.031-A06-NEUN | 760244735 | 5668bc0446ea0954b275e68e0f8851bfed8565d38eabf927650752a49cefd547 | 3b9f14f92203864e5a15bda7c0f35841a73db791e8eae73735ba90104dfb7ffa |
| H21.33.022-A06-NEUN | 758635341 | efc1af27e8586c3bc489b956cd9b98debc6322d42b2bd34798ecc1bca977df66 | a4c291725096e9888d0892f9f2e248aef3b6fc456bde14865f4641be5d89c104 |
| H21.33.009-A6-NEUN | 589860419 | be0523c2db0d59295e3a91fec213db70e1128f0be0f6e852dd7e0b0bae6a8d9d | f20ad98a18ea6278d6317cdade4f4d019c07a18fc64125e048a08c8f9f52e004 |
| H20.33.028-A07-NEUN | 807971833 | c1038ec95405960cbb22351fd164fa33fcfdb0a11bfc35069adf2a63563b0b95 | 3fabd04ef83f748e2cdfb618cb5535744732dda2bb1a6a8b70d7ef62c1abb31e |
| H21.33.041-A6-NEUN | 1305928911 | 7d93df2d5a66da7282844fb4838b050e193cc6d0b2246b4470e09a7e05fe70db | c15d4e701f11cfe95c9c4920dd7437e83da0dcbdfee0bc119654313b801c68d9 |
| H20.33.015-A6-NEUN | 847971243 | 9025acb7f4c833f8029dc97c13779403517144919f7c5e225440ef119f7fa8da | bf8603b0f74c0801c8ee2c2e35dd2d6a58e16ef165090697bfb56371f54e1912 |

Build (frozen eval-v1.1 checkout, defaults; the truth values the builder prints were cut from the output unseen):

```
export PYTHONPATH=~/Code/cs2680-scratch/pyextra
for s in $D/raw_seaad/heldout_v12/*-NEUN; do
  .venv/bin/python eval/make_seaad_task.py --slide $s --quant $D/raw_seaad/quant.xlsx --out $D | sed 's/ \[.*//'
done
```

Tiles per layer (L1/L2/L3/L4/L5-6): H20.33.031 4/4/4/4/4, H21.33.022 4/4/4/4/4, H21.33.009 4/1/4/4/4,
H20.33.028 4/4/4/4/4, H21.33.041 4/4/4/4/4, H20.33.015 1/4/4/2/4. Checks (completeness only): every tile opens as
RGB 1024/512/256 px with the 0.5016 um/px resolution tags; task.md differs from the 2026-11-04 donors' only in the donor
ID (and the layer list, all five here); each truth file has `donor,layer,neun_pos_per_mm2` with all five layers
non-missing. Values not looked at.

| Task | files | digest | size |
| --- | --- | --- | --- |
| task_seaad_H20.33.031_NEUN | 21 | 83086f5ae6ec3f1eaee127c79a5e858104f4febb1eb39024226b94d17135eaca | 40M |
| task_seaad_H21.33.022_NEUN | 21 | 59737ea6b511e755e08f6d535f041142e007c6b50d64affe8e411c0f1c43305d | 33M |
| task_seaad_H21.33.009_NEUN | 18 | d6520cb48a11626c63b53fe7695df2de2c59d566b17a5e6698dfcbf7d222bb37 | 31M |
| task_seaad_H20.33.028_NEUN | 21 | f2578da40c1487d697f8071958275001fcccd4acff3cfc43d9ac008b0674cd67 | 33M |
| task_seaad_H21.33.041_NEUN | 21 | 9984838177b89293626182a8f64e367d484bb1410dc00c623432983aaa526dec | 42M |
| task_seaad_H20.33.015_NEUN | 16 | 7aa2f6997a1fd2b32dd7dc1d9de742851a689d79f3225ad726d6f94b2a8b8d74 | 32M |

Truth files `labels/seaad_<donor>_NEUN.csv` (sha256 prefix): H20.33.031 69ec48d3, H21.33.022 38e83191,
H21.33.009 a2e569a5, H20.33.028 26ca32ea, H21.33.041 37299b58, H20.33.015 16cd88d2.
