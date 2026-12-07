# scRNA benchmark data: sources (rebuilt 2026-11-19 on this laptop)

The scRNA tasks under this folder were rebuilt from CELLxGENE Discover downloads with the frozen eval code
(git tag `eval-v1.1`, checkout `~/Code/cs2680-eval/project`, unmodified). The other entries here
(`raw_*hsct*`, `task_hsct`, `task_planted`, `labels/hsct_labels.csv`) are not covered by this file.

## Downloads (`cellxgene/`, used only for these downloads)

Datasets identified through https://api.cellxgene.cziscience.com/curation/v1/datasets (queried 2026-11-19)
by cell count, tissue, assay and donors; each target count matched exactly one dataset in the index.
All six are CELLxGENE schema 7.1.0, last revised 2026-06-11 (before the original Nov 4-10 runs).

| Name | Dataset id | Dataset version id | Collection | Cells / types / donors | sha256 of download |
| --- | --- | --- | --- | --- | --- |
| ts_skin | 0041b9c3-6a49-4bf7-8514-9bc7190067a7 | c240d5bc-a521-4330-a76b-7d566e939d87 | Tabula Sapiens (e5f58829-1a66-40b5-a624-9046778e74f5), "Tabula Sapiens - Skin" | 17,786 / 25 / 4 | 9965e67597c926ee491dc30286f25b4e3b1f38db05607a0a385b40f8e8b7f157 |
| ts_pancreas | ff45e623-7f5f-46e3-b47d-56be0341f66b | ba587dee-e050-4a31-bcb8-05e5418f9086 | Tabula Sapiens (e5f58829-...), "Tabula Sapiens - Pancreas" | 14,140 / 23 / 3 | ddd978f93569f378420e8be0e7007062a11514d35ecc76f8294b81090b79c40c |
| kidney_immune | 20d87640-4be8-487f-93d4-dce38378d00f | 281f6735-10c8-492e-be93-ccdc5b3d0170 | Spatiotemporal immune zonation of the human kidney (120e86b4-1195-48c5-845b-b98054105eec), "Mature kidney dataset: immune" | 7,803 / 12 / 13 | 8dfd797cd2b668d4b2319284aa3c22a7d0ccbae4f11ec5fb32e541feeb0639fb |
| endometrium_immune | 7a419302-772d-4534-bffe-763c95b8c63d | 1ff5b228-befb-4160-a4e3-d672eeae9d8b | Cellular heterogeneity and dynamics of the human uterus in healthy premenopausal women (ab6823e0-506e-461b-b1f9-d30e69a01687), "Immune cells from five healthy donors" | 8,653 / 26 / 5 | a60d7963da9ed256114e9f3cba980d4a2527be7328a139f79fb7ee252f6f4bd5 |
| hippocampus | 95d3b0fb-b8a7-4bec-a2e8-cded3222ff07 | 4cef15f2-65eb-4aca-9248-43402f57b2f7 | Single-nucleus transcriptome analysis reveals cell-type-specific molecular signatures across reward circuitry in the human brain (22ccff12-9a18-4b01-ba10-302df57a01f8), "HPC region" | 10,268 nuclei / 10 / 3 | 9194a8574f3ef1e6a99db12a2b67e10391ef2dcdb534c0578ff2e3cfe1e20678 |
| dental_pulp (development) | bdd109f1-ca27-45dc-bb9f-473008449428 | c184cf5a-2c44-4908-96d9-165dd5e07f07 | Single-Cell Transcriptomic Profiling of Human Dental Pulp in Sound and Carious Teeth: A Pilot Study (bd3f7d45-43a0-4944-8327-62d6c89e2ae1), "scRNA-seq data of human dental pulp" | 6,560 / 13 / 4 | 29e6f804538a1b02c4709752a681f282d1f32f0468be90a811da39504efb6b4b |

URLs: `https://datasets.cellxgene.cziscience.com/<dataset version id>.h5ad`, saved as `cellxgene/<name>.h5ad`.
The one URL recorded from the original runs (c184cf5a-...) is the dental pulp set's current version.
File sizes equal the API's `filesize`.

## Build

    cd ~/Code/cs2680-eval/project     # tag eval-v1.1, unmodified
    .venv/bin/python eval/make_cellxgene_task.py --src ~/Code/cs2680-scratch/benchanalyst-data/cellxgene \
        --out ~/Code/cs2680-scratch/benchanalyst-data

The builder does no cell filtering; counts are the datasets' full cell counts.
Output: `task_scrna_<name>/{<name>.h5ad,task.md}`, `labels/<name>_celltypes.csv`.

Frozen venv (`.venv`, CPython 3.13.7, uv 0.8.14): scanpy 1.13.0, anndata 0.13.4, scipy 1.18.1,
scikit-learn 1.9.1, pandas 3.1.1, numpy 2.5.5, h5py 3.16.0. (pyproject.toml pins no versions; the
original machine had scanpy 1.11.5 / scipy 1.17 per PROTOCOL.md, so this venv differs. The builder
only reads, subsets and writes, and the checks below show identical tasks and labels.)

sha256 of built files:

    d0e6ad12ec0922cf5e13a3d47bdffce63288177a75b0475cf3862a0a3f08304b  task_scrna_ts_skin/ts_skin.h5ad
    ce47e474d394e8dfc3e96daac84713e7f97a12b13c7280c211cfeed8bff3c902  task_scrna_ts_pancreas/ts_pancreas.h5ad
    a496012ad1d72bc1e238b4d4e278c169acfda47c6f5b7b3a59815ebd33da5b22  task_scrna_kidney_immune/kidney_immune.h5ad
    b4a19a8777adf4262aa529df1159ecb6e9e2b319e02745b8350e565d6eb52c72  task_scrna_endometrium_immune/endometrium_immune.h5ad
    83f87b4246fbd9caaf3a05b674abb53f5a21a65d64972af4717f71553fc80f8c  task_scrna_hippocampus/hippocampus.h5ad
    769376f58ce85e8a32f95df738c9adab297061058c85ea3359337484a583e095  task_scrna_dental_pulp/dental_pulp.h5ad
    2ce30cb4a60dfd746d9eff06ec91d211dedf3a499aa0de84aed8fd42adf9baba  task_scrna_ts_skin/task.md
    9193ef3168b58e9e33926dff2a372b5c4373287c4003505f7891b424a8e1ea0f  task_scrna_ts_pancreas/task.md
    cc8bf7e00a6f7d5843b10138cd06cf3ab0b4c7d33e048762df59304a55d78c74  task_scrna_kidney_immune/task.md
    399d37cc808fd5c37ed7a86d42e47906c177602eaaa8721c69f2f2e5dfc1cfc7  task_scrna_endometrium_immune/task.md
    ad5e9af40984bb69d93635ea498ce79f8e2d50e6e8c7de002d74e4836a41771b  task_scrna_hippocampus/task.md
    b2f987cb338aa602102502a4b6731c421801f2b4e3b0110fe826bc5dcd2644e5  task_scrna_dental_pulp/task.md
    435b2ee823b01c61df0fc5a5643e0bb580db1a5586358699b2eca258df7551ae  labels/ts_skin_celltypes.csv
    10d25e623418019f7e02f984b06b084aa4b6af324a156430ef37c9161e89e426  labels/ts_pancreas_celltypes.csv
    a350361db30462e0c83e8c3ed2f2a85d85769df1689863e19adc4415b95a8d55  labels/kidney_immune_celltypes.csv
    86896b3275401cdb01f69a898d26b3f948820751aae5cea917eacf17819170e9  labels/endometrium_immune_celltypes.csv
    331e282ec73f8b6929be24dad8e4c5aa70d1c9e47a877220b59b69a09e241fe1  labels/hippocampus_celltypes.csv
    1aa40b1146da3e1ff07a8f5659b1dc655a70069744a64506b66c9fc7cc1546a6  labels/dental_pulp_celltypes.csv

## Verification against the earlier runs (main repo `eval/results/`)

- `task.md` of all five held-out tasks is byte-identical to the copies in the earlier sandbox run dirs
  (`2026-11-10-qwen3.6-main-v1.1/scrna/sandbox_<name>_r1..r3/task.md`; 15 of 15). That text fixes cell count,
  donor count, tissues and assays.
- ts_skin: obs names (17,786) equal the `cell_id` set of all six runs' `cell_labels.csv` (none missing, none extra);
  the run trajectory records the matrix as 17786 x 59410, as rebuilt. Re-scoring with `eval/score_annotation.py`
  (no `--cl`, as in `scrna_suite.sh`) reproduces every field of `results.jsonl` exactly:
  agent r1/r2/r3 ARI 0.6693/0.6742/0.7147, named 0.454/0.4258/0.5748; sandbox r1/r2 ARI 0.7651/0.7593,
  named 0.4472/0.2736 (sandbox r3, invalid run: 0.473/0.2963, also identical).
- dental_pulp: no run dirs survive (`2026-11-04-scrna-dev/` has only results.jsonl and NOTES.md), so no per-cell
  check. n_cells 6,560 and n_types 13 match results.jsonl; label counts match NOTES.md (odontoblast 4,116,
  hematopoietic stem cell 376).
- Other four: cell/type counts match PROTOCOL.md and results.jsonl (n_cells, n_types); donors 3/13/5/3.

## v1.2 held-out sets (added 2026-11-23; see the repo's `project/eval/HELDOUT-v1.2.md`)

Four further CELLxGENE datasets for the v1.2 (and later) held-out measurement only. No system and no person has
analysed them; only completeness was checked (below). Index: https://api.cellxgene.cziscience.com/curation/v1/datasets,
queried 2026-11-23 (2,299 datasets). All four are schema 7.1.0. Census `release.json` at download time: stable
2025-11-08, latest 2025-11-17 (the files come from CELLxGENE Discover by dataset version id, as for the six sets above,
not from a Census release).

| Name | Dataset id | Dataset version id | Collection | Cells / types / donors; assay | Revised | sha256 of download (bytes = API filesize) |
| --- | --- | --- | --- | --- | --- | --- |
| bal_lung | 2dc198e1-e0a6-4e88-b7a3-4b66be7e4a4a | 19d50d93-ffdd-4122-bfbd-25e0c6dd6531 | Single cell RNA sequencing of pediatric bronchoalveolar lavage (30704a65-1b50-409b-9cf6-1f26bf644c99), "Epithelial and immune cells - Bronchoalveolar lavage from paediatric cystic fibrosis (CF) and non-CF control participants" | 13,687 / 10 / 36; 10x 3' v3 | 2026-06-11 | f8eb0526bca3f7d816022cf73599fc3e5b772f6834db8e421c3a70a814ff0b2d (107,876,876) |
| retina_fovea | babbf9f3-f482-45a5-ba76-c41f4c2f503e | 6fb40509-2cc3-420a-af01-7b744dd98a67 | Cell Types of the Human Retina and Its Organoids at Single-Cell Resolution (2f4c738f-e2f3-4553-9db2-0582a38ea4dc), "Fovea" | 19,768 / 18 / 3; 10x 3' v2 | 2026-06-11 | 5bc0f12b39a9fc613c32e3c2779e700f0d9788fede3fa232ec8df71530c12a8c (248,303,406) |
| liver | a43aa46b-bd16-47fe-bc3e-19a052624e79 | 9681a962-f2d0-4d53-8127-7ac87f2bd799 | Single cell RNA sequencing of human liver reveals distinct intrahepatic macrophage populations (bd5230f4-cd76-4d35-9ee5-89b3e7475659), "Liver" | 8,444 / 13 / 5; 10x 3' v2 | 2026-07-20 | 9d9c24983830f1948033c4fcf0c139e735e35e05db50e3778f64c7f8b3db7bee (65,380,528) |
| gut_epithelium | 019c7af2-c827-4454-9970-44d5e39ce068 | 06a6bde8-f541-4c04-9302-fd26fb995675 | A proximal-to-distal survey of healthy adult human small intestine and colon epithelium by single-cell transcriptomics (64b24fda-6591-4ce1-89e7-33eb6c43ad7b) | 12,590 / 17 / 3; 10x 3' v3 | 2026-06-22 | dfab7af42ced4496f780397b292baa434cb60fdee7ea729efb32b44cb397d3e2 (1,754,062,943) |

Saved as `cellxgene_v12/<name>.h5ad` (a separate folder, so the builder's `--src` sees only these four).

Build (frozen checkout, tag eval-v1.1, unmodified; its builder is byte-identical to the repo's current one):

    cd ~/Code/cs2680-eval/project
    .venv/bin/python eval/make_cellxgene_task.py --src ~/Code/cs2680-scratch/benchanalyst-data/cellxgene_v12 \
        --out ~/Code/cs2680-scratch/benchanalyst-data

Builder output: bal_lung 13687 cells 20791 genes 10 types; gut_epithelium 12590 / 22620 / 17; liver 8444 / 32078 / 13;
retina_fovea 19768 / 54269 / 18. No cell filtering or subsampling (as for the six sets above).

Checks (completeness only; no expression or label distribution was looked at): each task folder holds `<name>.h5ad`
and `task.md` only; the h5ad opens, X holds integer counts, obs has only the 7 whitelisted donor/sample columns, no
obsm/uns/layers; the labels file has `cell_id,cell_type,cell_type_id,donor_id`, one row per cell, in obs order, no
missing labels. gut_epithelium's task.md tissue list is cut at 120 characters by the builder (as kidney_immune's
would be if longer), unchanged.

    1f9d1268e9d818cb6debadefdddd14f1482ee450a400170171985a43f3085695  task_scrna_bal_lung/bal_lung.h5ad
    4aeda90a75e248f13505e2660b899685ea6f9a5e4936ea1c57cecace44436135  task_scrna_bal_lung/task.md
    3cb5e3aaa978a1d240601520ed4b5bae0778aa8bad75d3caeb817e1da2b26dd4  task_scrna_retina_fovea/retina_fovea.h5ad
    900b5111c7b43116fec4021d6d10d8ae0080116bda7804f51cfde427d3cc82a2  task_scrna_retina_fovea/task.md
    fde2b1936ea8f2a6448872bd2d1bae79bc25b41a92acf6a6b504045286ea12e3  task_scrna_liver/liver.h5ad
    4d6f097c66e18b79ed7ce1b9e95df6ef31c0ee8597890c3a228dc8e23dae3ca6  task_scrna_liver/task.md
    1aa43b2b4e4b1e09495c0a4b1b2af161baa0f45cc3a7c9f9b70d01ed2cf78ec0  task_scrna_gut_epithelium/gut_epithelium.h5ad
    639b89d9cb23933d28bceeb6d60e42b6a9e1ae4ff6e8d0f0cc84eabc50da80a2  task_scrna_gut_epithelium/task.md
    2acb25a42dda221cc9d4f04d4189c7df8d2d12dd0962f55b3a43cdad6b583036  labels/bal_lung_celltypes.csv
    27234be3f9d6f25e9bef84a436f1551aa4cb74d24034962f01b3768b529731db  labels/retina_fovea_celltypes.csv
    b1a6823e87e47ec6b015514e8d75addeccd5327ccbd7de6c29708f8aaeea9669  labels/liver_celltypes.csv
    865bd85ffbe10064c101c322a54d9c978247f2d5fd82f863a536edaac3fec30e  labels/gut_epithelium_celltypes.csv
