# Confirmatory round 3: the drawn data (2026-12-04)

Drawn by `eval/draw_confirmatory.py --round 3` at 2026-12-04 08:34:58 ET, after the BenchAnalyst version was chosen
(eval-v1.8-rc1, `PROTOCOL.md` 08:35) and after the exclusion lists were committed (3b8a412d). Index of 2026-12-04:
2,302 datasets; 157 passing datasets in 72 collections; 40 after the used collections; 35 after the CellTypist
training-source DOIs; 34 after the author-year match; 10 drawn with `default_rng(20261204)`. Metadata only: no
expression value or label was looked at. Built with the frozen eval-v1.1 builder (`eval/build_round3.sh`), as round 2.

| task | dataset id | version id | collection | cells | author types | donors | tissue | assay |
|---|---|---|---|---|---|---|---|---|
| r3_lung_tip_organoid | 43a1506b-aa9e-46a3-b288-d210f4595ddf | 8dfa9273-352e-4b67-aea0-67a108f39a0f | 2d42fb2f-e635-466e-a2f4-9ea34f2e0feb | 20,475 | 8 | 15 | lung epithelium | 10x 5' v1 |
| r3_small_intestine_fetal | 3f32121d-126b-4e8d-9f69-d86502d2a1b1 | fe96972c-7199-4146-9e03-af518d8916cc | 7651ac1a-f947-463a-9223-a9e408a41989 | 36,359 | 10 | 6 | small intestine | 10x 3' v2, 10x 3' v3 |
| r3_skin_psoriasis | b796f27e-e191-4f2d-b40c-e6ac58163b4e | 75eae05f-4f07-4518-a434-ea0a0d7ac616 | b1fd6a09-eb76-44ca-822d-68318548094c | 24,126 | 21 | 6 | skin of body | 10x 3' v3 |
| r3_liver_immune | 0bbf93aa-2d3a-420f-95a1-26fe384024cb | 8e0fcb64-735c-4fcb-a74b-12a3518683d1 | 9a71db9e-687f-41f0-b88e-544eb1314ef6 | 32,900 | 13 | 6 | liver | 10x 3' v3 |
| r3_tonsil | 44882825-0da1-4547-b721-2c6105d4a9d1 | dcbec15c-73aa-4976-bea1-552dda21ecaa | 3a2af25b-2338-4266-aad3-aa8d07473f50 | 32,607 | 22 | 7 | tonsil | 10x 3' v2, 10x 5' v1 |
| r3_kidney_cortex | 9df60c57-fdf3-4e93-828e-fe9303f20438 | 6dbfae45-1638-4842-8e84-462acc8366a1 | 9b02383a-9358-4f0f-9795-a891ec523bcc | 19,985 | 13 | 5 | cortex of kidney | 10x 5' v1 |
| r3_prostate | c3fe3c1e-5bf8-4678-b74a-79899243ad41 | 13907b46-3c3c-4092-bb6d-7b3cdb0cf7a6 | e2a4a67f-6a18-431a-ab9c-6e77dd31cc80 | 28,702 | 9 | 3 | peripheral zone of prostate, transition zone of prostate | 10x 3' v2 |
| r3_ovary | 1f1c5c14-5949-4c81-b28e-b272e271b672 | e9f382d7-074c-4e10-97ba-47cf838cdf94 | 2902f08c-f83c-470e-a541-e463e25e5058 | 20,676 | 9 | 5 | ovary | 10x 3' v2 |
| r3_breast_immune | 24ec2dc5-3573-4d66-a9e1-25b7dcf43e27 | ef77cde8-9a2a-4362-ab08-510d2ec80f60 | 48259aa8-f168-4bf5-b797-af8e88da6637 | 25,382 | 15 | 55 | breast | 10x 3' v3 |
| r3_ofc_nuclei | 2f05ab20-a092-4bab-9276-3e0eb24e3fee | c4ee3adc-893f-449a-988c-b3b4d51ceba9 | 59c9ecfe-c47d-4a6a-bab0-895cc0c1942b | 38,217 | 13 | 16 | medial orbital frontal cortex | 10x 3' v3 |

Titles, in the same order: Late tip organoid; fetal and neonatal human small intestine cells; adult human skin cells of health and psoriasis vulgaris; Human liver cells (enriched for immune cells); Human tonsil complete integrated cell set scRNA; Single cell transcriptional and chromatin accessibility profiling redefine cellular hetero; A Cellular Anatomy of the Normal Adult Human Prostate and Prostatic Urethra - All Human Ce; Single-cell reconstruction of follicular remodeling in the human adult ovary; HBCA - immune; A total of 38,217 droplet-based single-nucleus transcriptomes profiled across 14 cell type.

Only CellTypist models in `benchanalyst/assays/celltypist_models.json` can be loaded (`scrna_celltypist.model_info`
refuses any other), so the exclusion lists cover every model BenchAnalyst can use; CellTypist's own tonsil model is
not among them.

Built at 08:39 (`eval/results/2026-12-04-confirmatory-r3/build.log`; no builder warnings). Cells, genes after the builder
(symbols, duplicates dropped) and author types per task: r3_breast_immune 25,382 / 33,596 / 15; r3_kidney_cortex 19,985 / 32,367 / 13; r3_liver_immune 32,900 / 35,467 / 13; r3_lung_tip_organoid 20,475 / 19,862 / 8; r3_ofc_nuclei 38,217 / 35,460 / 13; r3_ovary 20,676 / 32,078 / 9; r3_prostate 28,702 / 22,487 / 9; r3_skin_psoriasis 24,126 / 28,080 / 21; r3_small_intestine_fetal 36,359 / 32,367 / 10; r3_tonsil 32,607 / 19,516 / 22.

