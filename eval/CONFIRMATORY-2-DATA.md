# Confirmatory round 2: the drawn data (2026-12-02)

Drawn and built on 2026-12-02 (01:25-02:05 ET) by the rule in `eval/CONFIRMATORY-2.md` (section "Tasks"), committed
before the draw (830c5c2a). Only metadata (index entries, donor IDs, which layer rows exist, bucket listings) was read.
No expression value, cell-type label, image or HALO value was looked at. The builders write the truth files without
printing them; those files were checked for existence and row count only.

The draw was made before the v1.6 development check, in parallel with the v1.6 work, while `CONFIRMATORY-2.md` lists
it after the check. This changes only the order of the steps (`PROTOCOL.md`, 2026-12-02).

Data live outside the repository (`D` = `~/Code/cs2680-scratch/benchanalyst-data`).

## Script

`eval/draw_confirmatory.py` takes `--round 2`; round 1 stays the default and is unchanged (its seed, excluded
collections and starting donors are now one entry of `ROUNDS`). Round 2 differs only in:
- scRNA: the excluded collections are the 12 used before round 1 (`USED_COLLECTIONS`: the 2026-11-04, development, v1.2
  and v1.3 sets) plus round 1's 10 (`ROUND1_COLLECTIONS`, looked up in the index by round 1's dataset version ids; all
  10 are still there at the same versions); seed `numpy.random.default_rng(20261202)`.
- SEA-AD: the v1.2 order is continued after round 1's donors (`ROUND1_DONORS`) instead of after the v1.3 six.

Before drawing round 2, round 1 was re-run on the same day's index (`scrna` and `seaad` with no `--round`). It gave
round 1's sets exactly: 24 datasets passing, 21 after one per collection, the same 10 in the same order, and the same 12
donors with the same 9 skips. So the round-2 pool is round 1's pool without round 1's collections.

```
python eval/draw_confirmatory.py scrna --round 2
python eval/draw_confirmatory.py seaad $D/raw_seaad/quant.xlsx --round 2
```

## scRNA: 10 CELLxGENE datasets

The curation index (https://api.cellxgene.cziscience.com/curation/v1/datasets) had 2,301 datasets on 2026-12-02 (2,299
on 2026-11-27; round 1's filters still pass 24, as then). 12 datasets pass the round-1 filters outside the 22 excluded
collections, 11 after one per collection, and 10 are drawn. The one not drawn is the iPSC-derived intestine-on-chip
collection (f30e0bf7-7b03-44b0-b312-cda799ef0240, two passing datasets with 8 types each).

In draw order:

| Name | Dataset version | Collection | Title | Cells / types / donors | Tissue | Assay |
|---|---|---|---|---|---|---|
| r2_crc_epithelial | 4a986263-f888-4084-83ea-fd3328071269 | Progressive plasticity during colorectal cancer metastasis | progressive_plasticity_during_crc_metastasis_untreated_epithelial | 13,843 / 9 / 9 | caecum, hepatic flexure of colon, liver | 10x 3' v3 |
| r2_retina_adult | 6c032332-4b89-49cb-a0b7-70564dbccf19 | A single-cell transcriptome atlas of the adult human retina | Retina | 19,694 / 9 / 3 | retina | 10x 3' v2 |
| r2_muscle_vascular | 1c8b4d5e-2645-4b25-bc70-06143d9e6942 | Human skeletal muscle ageing atlas | Endothelium and SMC | 19,317 / 9 / 12 | intercostal muscle | 10x 3' v2, 10x 3' v3 |
| r2_medulla_sensory | b79f4d5c-4443-4002-95f1-c553ae72d433 | Human Brain Cell Atlas v1.0 | Dissection: Myelencephalon (medulla oblongata) (Mo) - sensory relay nuclei in medulla oblongata - MoSR | 13,623 / 26 / 3 | nucleus of medulla oblongata | 10x 3' v3 (nuclei) |
| r2_forebrain_organoid | 402d7faf-aeb2-49b6-8593-285839365098 | Neuroectodermal cells of dorsal forebrain organoids | Dorsal forebrain organoids derived from KOLF2.1J, BIONi010-C and HMGU1 iPSCs | 14,189 / 8 / 3 | forebrain | 10x 3' v3 |
| r2_heart_infarct | 77b1bc1e-175f-48bf-8d95-1d97ad4429dc | Spatial multi-omic map of human myocardial infarction | Ischemia-snRNA-Spatial multi-omic map of human myocardial infarction | 19,722 / 9 / 3 | heart left ventricle | 10x 3' v3 (nuclei) |
| r2_tendon_hamstring | 9fbe9e66-2649-4bc7-b729-f89e37423552 | Single nucleus and spatial transcriptomic profiling of human healthy hamstring tendon | Single nucleus transcriptomic profiling of human healthy hamstring tendon | 10,533 / 11 / 4 | tendon of semitendinosus | 10x 3' v3 (nuclei) |
| r2_eye_nonneuronal | 8886566a-d9ac-4a0e-b944-ac7741049d40 | Integration of eQTL and a Single-Cell Atlas in the Human Eye Identifies Causal Genes for Age-Related Macular Degeneration | Non-neuronal cells of human eye | 8,193 / 11 / 4 | retina | 10x 3' v3 (nuclei) |
| r2_airway | edeeadb2-1264-4fea-a0f5-38e3a092a18d | SARS-CoV-2 receptor ACE2 and TMPRSS2 are primarily expressed in bronchial transient secretory cells | Airway | 17,451 / 8 / 4 | respiratory airway | 10x 3' v2 |
| r2_kidney_normal | 7230d258-d920-4b9c-82ce-792736b5cc01 | Single-cell analyses of renal cell cancers reveal insights into tumor microenvironment, cell of origin, and therapy response | normal - Single-cell analyses of renal cell cancers reveal insights into tumor microenvironment, cell of origin, and therapy response | 6,044 / 21 / 5 | cortex of kidney, kidney, renal medulla | 10x 3' v2 |

Identifiers and the downloaded files:

| Name | Dataset id | Collection id | Download bytes | sha256 of the downloaded h5ad |
|---|---|---|---|---|
| r2_crc_epithelial | 4b5afdf9-9299-4655-9218-c9f67b3776e7 | 1cbfb478-2c7f-4d15-b522-9f74e9fe52a8 | 224,092,538 | cb550f7682bb7b8dd5dd173bd53377a48da944f3c8f48130af6939616bf1ab54 |
| r2_retina_adult | d5c67a4e-a8d9-456d-a273-fa01adb1b308 | 3472f32d-4a33-48e2-aad5-666d4631bf4c | 187,547,891 | 285709bd6c0471fc066a8b4d8a76538655fe3a6d4e05e00278edfa090acd1dfa |
| r2_muscle_vascular | f854421b-d231-4231-9b23-fc3be7fbee45 | 2d40e6a7-f2fd-49ba-9db9-6b97e4c6dad5 | 168,748,055 | 2604bb9a93ce2c6a4e7742abc26cc94447b16b869119edac719068e7e10cb498 |
| r2_medulla_sensory | 0ee5ae70-c3f5-473f-bd1c-287f4690ffc5 | 283d65eb-dd53-496d-adb7-7570c7caa443 | 73,036,082 | 4be9a40eb308ca2e263cadf4fbeff211d4b6ac8d088841909a81dd1957c624ca |
| r2_forebrain_organoid | 5f73ada0-d484-42ac-9495-3e237c9796ac | 10d0c48e-0a15-406f-9d5e-40a2dda6e705 | 248,563,179 | 6b169ef24344584e0476595a2a7d800ffc47164e31e6c4c3c13fea084720355a |
| r2_heart_infarct | f15e263b-6544-46cb-a46e-e33ab7ce8347 | 8191c283-0816-424b-9b61-c3e1d6258a77 | 160,063,392 | 2937c1d3e09799e66938c60f81281ae8d3f820ec3afeb93fe7518345a2c34d15 |
| r2_tendon_hamstring | 06ef6b36-6c9b-4e10-8a94-d0baf274276e | d2684035-a36e-458e-96af-8e37930bfdf6 | 89,867,908 | 8f5cbb8834879e5be12d533e314581f54a6f8ad5e48770c629aa3a39f7ff5232 |
| r2_eye_nonneuronal | ab5b2256-b209-48b5-a801-c5d9a8c0de56 | 939769a8-d8d2-4d01-abfc-55699893fd49 | 86,319,263 | c6f17e3ae412bf483bab199199f2786c0ff0dc8493f8b2448913290fd06c2600 |
| r2_airway | 8fcf0ccc-67b2-43a3-90be-075f85169bef | 6ff3401b-d72c-4940-a00c-3f0792397082 | 135,919,222 | 720e17e51d70c7464e80020e2a128f8095747030e3d53c1204790cb9e5155735 |
| r2_kidney_normal | f801b7a9-80a6-4d09-9161-71474deb58ae | 1df8c90d-d299-4b2e-a54d-a5a80f36e780 | 58,231,439 | 2569ee2e2ff2652ed26ec7aa272a42365466f492d42d675a5304eb81266a2d9e |

Notes, from metadata only. None of them changes the draw, since the registered rule has no such filter:
- r2_forebrain_organoid is an in-vitro set (iPSC-derived dorsal forebrain organoids), not tissue. The rule filters on
  organism, assay, size, donors, types and collection only.
- Two sets are from retina (r2_retina_adult, r2_eye_nonneuronal, different collections), and several tissues were in
  earlier sets (retina in v1.2, kidney, airway/lung and colon in 2026-11-04 or round 1, tendon in v1.3). The rule
  excludes collections, not tissues.
- r2_crc_epithelial, r2_muscle_vascular and r2_eye_nonneuronal are `is_primary_data = False` in CELLxGENE (their cells
  also appear in another CELLxGENE dataset).
- `disease` (kept in the task copy, as for every set): colorectal cancer and normal (r2_crc_epithelial), cataract and
  normal (r2_retina_adult), myocardial infarction (r2_heart_infarct), normal for the rest.
- Genes after the builder (symbols, duplicates dropped): 25,339 / 36,009 / 32,359 / 57,029 / 25,742 / 20,398 / 22,894 /
  55,517 / 20,889 / 32,078 in the table's order.

## SEA-AD NeuN IHC: 12 donors

The v1.2 order (`default_rng(1)` permutation of the 71 donors left after the development donor and the 2026-11-04
twelve), continued after H21.33.031 (round 1's last donor in that order). The workbook is unchanged
(`raw_seaad/quant.xlsx`, sha256 77d2e616...3d93, as recorded on 2026-11-04). No donor was skipped for incomplete
layers. 14 were skipped because the bucket has no NeuN slide (`.svs` and `.annotations`) for them: H20.33.046,
H20.33.038, H21.33.045, H20.33.033, H20.33.013, H20.33.036, H21.33.008, H20.33.045, H21.33.047, H21.33.034,
H20.33.014, H20.33.041, H21.33.043, H21.33.046. None of the 12 donors below was used before (development, 2026-11-04,
v1.2, v1.3, round 1, or the knowledge-base stand-in lab).

In draw order:

| Donor | Slide | .svs bytes | Tiles L1/L2/L3/L4/L5-6 |
|---|---|---|---|
| H19.33.004 | H19.33.004-A06-NEUN | 783,938,563 | 4/4/4/4/4 (20) |
| H20.33.016 | H20.33.016-A06-NEUN | 1,121,280,109 | 4/4/4/4/4 (20) |
| H20.33.026 | H20.33.026-A07-NEUN | 921,293,647 | 4/4/4/3/4 (19) |
| H21.33.036 | H21.33.036-A06-NEUN | 864,285,047 | 4/2/4/4/4 (18) |
| H20.33.004 | H20.33.004-A06-NEUN | 865,763,179 | 4/4/4/4/4 (20) |
| H20.33.024 | H20.33.024-A07-NEUN | 761,807,751 | 4/4/4/4/4 (20) |
| H20.33.025 | H20.33.025-A07-NEUN | 893,771,383 | 3/4/4/4/4 (19) |
| H21.33.012 | H21.33.012-A06-NEUN | 663,768,177 | 4/4/4/3/4 (19) |
| H20.33.019 | H20.33.019-A07-NEUN | 617,825,725 | 4/4/4/4/4 (20) |
| H20.33.017 | H20.33.017-A06-NEUN | 970,699,431 | 4/4/4/1/4 (17) |
| H21.33.028 | H21.33.028-A07-NEUN | 891,592,653 | 4/4/4/2/4 (18) |
| H21.33.023 | H21.33.023-A07-NEUN | 950,834,725 | 4/4/4/4/4 (20) |

230 tiles in all. Every `.svs` and `.annotations` file matches the size in the bucket listing. Same stain, truth
workbook, download route and builder defaults (4 tiles per layer, 1024 px with fallback to 512/256 for thin layers,
seed 0) as round 1.

H20.33.004 is named in one existing knowledge-base chat question (`eval/kb/questions.jsonl`, 2026-11-19): an
"unanswerable" question about a donor the stand-in lab never analysed. The question holds no data about the donor, and
no value for it is stored in the repository.

Fewer than 4 tiles means the builder's 5,000 tries per tile size found fewer positions fully inside a thin layer (as in
the earlier sets). Every truth file has the five layers (row count checked; values not looked at).

## Exact commands

Run on the laptop, 2026-12-02. The builders run from the frozen eval-v1.1 checkout `~/Code/cs2680-eval/project`
(`make_cellxgene_task.py` and `make_seaad_task.py` byte-identical to this repository's) with its own `.venv`, as in
round 1 and `HELDOUT-v1.2.md`. The SEA-AD builder needs `PYTHONPATH=~/Code/cs2680-scratch/pyextra` (openpyxl,
imagecodecs).

```
D=~/Code/cs2680-scratch/benchanalyst-data
# scRNA: download (Discover, by dataset version id) and build
mkdir -p $D/cellxgene_conf2
for p in r2_crc_epithelial:4a986263-f888-4084-83ea-fd3328071269 r2_retina_adult:6c032332-4b89-49cb-a0b7-70564dbccf19 \
         r2_muscle_vascular:1c8b4d5e-2645-4b25-bc70-06143d9e6942 r2_medulla_sensory:b79f4d5c-4443-4002-95f1-c553ae72d433 \
         r2_forebrain_organoid:402d7faf-aeb2-49b6-8593-285839365098 r2_heart_infarct:77b1bc1e-175f-48bf-8d95-1d97ad4429dc \
         r2_tendon_hamstring:9fbe9e66-2649-4bc7-b729-f89e37423552 r2_eye_nonneuronal:8886566a-d9ac-4a0e-b944-ac7741049d40 \
         r2_airway:edeeadb2-1264-4fea-a0f5-38e3a092a18d r2_kidney_normal:7230d258-d920-4b9c-82ce-792736b5cc01; do
  curl -sS --fail -C - -o $D/cellxgene_conf2/${p%%:*}.h5ad https://datasets.cellxgene.cziscience.com/${p#*:}.h5ad
done
cd ~/Code/cs2680-eval/project
.venv/bin/python eval/make_cellxgene_task.py --src $D/cellxgene_conf2 --out $D

# SEA-AD: download (4 slides at a time) and build
B=https://sea-ad-quantitative-neuropathology.s3.us-west-2.amazonaws.com/middle-temporal-gyrus
for s in H19.33.004-A06-NEUN H20.33.016-A06-NEUN H20.33.026-A07-NEUN H21.33.036-A06-NEUN H20.33.004-A06-NEUN \
         H20.33.024-A07-NEUN H20.33.025-A07-NEUN H21.33.012-A06-NEUN H20.33.019-A07-NEUN H20.33.017-A06-NEUN \
         H21.33.028-A07-NEUN H21.33.023-A07-NEUN; do
  mkdir -p $D/raw_seaad/confirmatory2/$s
  for ext in annotations svs; do curl -sS --fail -C - -o $D/raw_seaad/confirmatory2/$s/$s.$ext $B/${s%%-*}/$s/$s.$ext; done
done
export PYTHONPATH=~/Code/cs2680-scratch/pyextra
for s in $D/raw_seaad/confirmatory2/*-NEUN; do
  .venv/bin/python eval/make_seaad_task.py --slide $s --quant $D/raw_seaad/quant.xlsx --out $D 2>&1 | sed 's/ \[.*//'
done
```

(The SEA-AD builder's last printed field is the truth per layer; it was cut off so that no HALO value was seen. The
scRNA builder prints only counts.)

Checks, without opening any truth or label file: every `task_scrna_r2_*` folder holds its `.h5ad` and `task.md`, and
`labels/<name>_celltypes.csv` has one row per cell plus the header (`wc -l`); every `task_seaad_<donor>_NEUN` folder
holds its tiles and `task.md`, and `labels/seaad_<donor>_NEUN.csv` has 5 rows plus the header.

## For the suite scripts

`eval/heldout_v12_suite.sh`, `eval/biomni_suite_full.sh` and `eval/claude_code_suite.sh` read the task as
`$D/task_scrna_$name` and the labels as `$D/labels/${name}_celltypes.csv`, so the names carry the `r2_` prefix:

```
SCRNA="r2_crc_epithelial r2_retina_adult r2_muscle_vascular r2_medulla_sensory r2_forebrain_organoid r2_heart_infarct r2_tendon_hamstring r2_eye_nonneuronal r2_airway r2_kidney_normal"
DONORS="H19.33.004 H20.33.016 H20.33.026 H21.33.036 H20.33.004 H20.33.024 H20.33.025 H21.33.012 H20.33.019 H20.33.017 H21.33.028 H21.33.023"
```

For `eval/confirmatory_stats.py`, the same lists comma-separated (`--scrna r2_crc_epithelial,... --donors H19.33.004,...`).

## Disk

About 12 GB under `D`: the downloads, kept as round 1 kept its own (`cellxgene_conf2/` 1.4 GB,
`raw_seaad/confirmatory2/` 9.7 GB), the tasks (`task_scrna_r2_*` 693 MB, the 12 `task_seaad_<donor>_NEUN` 509 MB) and
the labels (9 MB). Nothing else was left behind.
