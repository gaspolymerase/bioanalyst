# Confirmatory round 4: the drawn data (2026-12-12)

Drawn by `eval/draw_confirmatory.py --round 4` at 2026-12-12 20:17 ET, after the registration (33879dd), the tag
`round4-ba` (1c79270, `PROTOCOL.md` 19:05) and the exclusion lists, committed at 0badf6b. Index of 2026-12-12: 2,306
datasets; 157 passing datasets in 72 collections; 30 after the used collections (round 3's 10 included); 25 after the
CellTypist training-source DOIs; 24 after the author-year match; 10 drawn with `default_rng(20261212)`. Metadata
only: no expression value or label was looked at. The exclusion lists' entries are the same as round 3's (49 DOIs; 7
studies without a DOI, one matching collection: Voigt 2019). Built with the frozen eval-v1.1 builder
(`eval/build_round4.sh`), as rounds 2 and 3.

| task | dataset id | version id | collection | cells | author types | donors | tissue | assay |
|---|---|---|---|---|---|---|---|---|
| r4_01_thymus | 63b0a978-5820-4c3a-96a8-af098c1b0166 | ad4813c6-33ce-48e6-8505-8bbaca5408c5 | fc19ae6c-d7c1-4dce-b703-62c5d52061b4 | 25,726 | 9 | 18 | thymus | 10x 3' v2, 10x 3' v3, 10x 5' v1, 10x 5' v2 |
| r4_02_caudate_lobe_of_liver | 43560d7c-acd6-4ede-830d-c9ffc6cd0862 | 2188e7ff-cc0b-451b-8e3a-dbd337338134 | 0c8a364b-97b5-4cc8-a593-23c38c6f0ac5 | 16,665 | 9 | 24 | caudate lobe of liver | 10x 3' v2, 10x 5' v1 |
| r4_03_lung | 0ba16f4b-cb87-4fa3-9363-19fc51eec6e7 | fa84b510-9b8b-4875-ad94-a7ef0f815b67 | 2d2e2acd-dade-489f-a2da-6c11aa654028 | 6,947 | 19 | 13 | lung | 10x 5' v1 |
| r4_04_kidney | a51c6ece-5731-4128-8c1e-5060e80c69e4 | 60d82083-39be-4830-8019-b03c87f3e16a | 13d1c580-4b17-4b2e-85c4-75b36917413f | 27,197 | 23 | 6 | kidney | 10x 3' v2 |
| r4_05_breast | a6388a6f-6076-401b-9b30-7d4306a20035 | 275526cc-c493-4392-b3f6-2b4e4aa82e7d | 4195ab4c-20bd-4cd3-8b3d-65601277e731 | 30,789 | 11 | 126 | breast | 10x 3' v2, 10x 3' v3 |
| r4_06_mesonephros | 7178ec0a-b0e2-45b1-beb0-879bb69d81e9 | 485304df-2065-48a6-8c16-3ff536e21eee | 222e800b-c9cb-4572-831d-48f8c2ef66b9 | 21,049 | 11 | 11 | mesonephros, ovary | 10x 3' v2, 10x 3' v3 |
| r4_07_cortex_of_kidney | 0bae7ebf-eb54-46a6-be9a-3461cecefa4c | a305d1c6-2e04-42af-8643-ff300cfafacf | dc3a5256-5c39-4a21-ac0c-4ede3e7b2323 | 27,675 | 18 | 19 | cortex of kidney | 10x 3' v3 |
| r4_08_duodenum | 6f30673d-0464-4d3c-9568-96a266a9b6f6 | e23ce9e7-4dfc-4541-9f22-5abcc0565078 | f11cb29c-b546-4738-9bd8-66ea621a7bd5 | 23,362 | 12 | 17 | duodenum, ileum, intestine | 10x 3' v2, 10x 5' v2 |
| r4_09_intestinal_mucosa | 51d9716c-50bb-4fd8-8d1e-7d9329969cb7 | c4bfcccf-6009-4590-a06d-c1443372c6c7 | f30e0bf7-7b03-44b0-b312-cda799ef0240 | 11,177 | 8 | 3 | intestinal mucosa | 10x 3' v3 |
| r4_10_blood | 738942eb-ac72-44ff-a64b-8943b5ecd8d9 | 7fa2c044-4581-4a36-9373-8e7e563ad6d6 | 10ec9198-584e-4a7e-8a24-4a332915a4ef | 36,313 | 15 | 18 | blood | 10x 3' v3 |

Titles, in the same order: thymus scRNA-seq atlas - thymic epithelial cell subset; Natural killer T cells from human
healthy donor liver samples; Myeloid; fetal; scRNA-seq data - myeloid cells; Human embryonic female gonadal tissue;
Living donor kidney; Healthy - Small Intestine (second trimester); intestine_on_chip_IFN; Normal immune cells landscape
of infant KMT2Ar B-ALL.

Task names are fixed by rule before the draw (`eval/run_round4.py names`: draw position and first tissue).

Downloaded 20:20-20:21 by version id from datasets.cellxgene.cziscience.com (2.36 GB; every file the size the server
reported) and built at 20:23 (`~/Code/bioanalyst-data/round4/build.log`; no builder warnings) with the `round4-ba`
worktree's Python, run isolated (`-I`). Each task copy keeps raw integer counts and the seven donor-level obs columns
only (no uns, obsm, obsp or layers). Cells, genes after the builder (symbols, duplicates dropped) and author types per
task: r4_01_thymus 25,726 / 35,468 / 9; r4_02_caudate_lobe_of_liver 16,665 / 32,580 / 9; r4_03_lung 6,947 / 19,781 /
19; r4_04_kidney 27,197 / 31,991 / 23; r4_05_breast 30,789 / 32,367 / 11; r4_06_mesonephros 21,049 / 27,891 / 11;
r4_07_cortex_of_kidney 27,675 / 26,783 / 18; r4_08_duodenum 23,362 / 35,452 / 12; r4_09_intestinal_mucosa 11,177 /
32,345 / 8; r4_10_blood 36,313 / 19,806 / 15.
