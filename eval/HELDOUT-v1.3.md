# Held-out data for v1.3 (drawn 2026-11-27)

New data for eval-v1.3, drawn by the v1.2 rules before any run on it (`PROTOCOL.md`, amendment of 2026-11-27), so that
the v1.3 fixes (made after seeing the v1.2 held-out results) are measured on data no system or developer has seen.
Only metadata and completeness were looked at; no expression value or HALO truth.

## scRNA: 4 CELLxGENE datasets (`eval/draw_cellxgene_v13.py`)

Rule on the CELLxGENE curation index (2,299 datasets, queried 2026-11-27): Homo sapiens; every assay 10x 3';
5,000-20,000 cells; >= 3 donors; 8-30 cell types (`cell_type`, the builder's truth); not in a collection used by any
of the ten sets so far; tissue not used by them (skin, pancreas, kidney, uterus, brain, dental pulp, lung/airway,
intestine/colon, liver, retina). The 4 tissues whose best dataset has the most cell types (ties: more donors), and in
each the dataset with the most types. 9 datasets pass.

| Name | Dataset version | Collection title | Cells / types / donors | Assay |
| --- | --- | --- | --- | --- |
| tendon_quadriceps | 2df978a2-4a88-4880-8a7c-cf495bf250d9 | snRNA-seq of the human quadriceps tendon | 12,808 / 22 / 6 | 10x 3' v3 (nuclei) |
| palate | 23e6da1c-c3ef-483b-b962-98b4702cbedf | Palate Atlas | 9,263 / 18 / 3 | 10x 3' v3 |
| parotid | 3fcc801b-6728-4535-8a14-838c8468f4b9 | Major Salivary Gland Atlas | 18,772 / 16 / 6 | 10x 3' v3 |
| prostate | e2921723-50a9-4b84-a8b5-96cf178c6f1e | Single cell analysis of mouse and human prostate | 19,037 / 15 / 9 | 10x 3' v2 + v3 |

One correction while drawing: the first run of the script ranked a medulla oblongata set first because its tissue
filter listed hippocampus/brain/cortex but no brainstem terms. Brain is a used tissue, so the filter was completed
(medulla oblongata, myelencephalon, brainstem, pons, cerebellum, thalamus, spinal cord) and the draw re-run; no other
change. The palate and parotid sets come from two oral atlases (v1.2 skipped them by judgment when it had to choose;
here the rule picks them). They turned out to be in one collection (065ad318-59fd-4f8c-b4b1-66caa7665409); the v1.3
rule did not require one dataset per collection (the confirmatory rule does). tendon_quadriceps includes injured donors and prostate benign prostatic hyperplasia (the
`disease` column is kept, as for every set).

Built with the frozen eval-v1.1 builder:

```
D=~/Code/cs2680-scratch/benchanalyst-data; mkdir -p $D/cellxgene_v13
for p in tendon_quadriceps:2df978a2-4a88-4880-8a7c-cf495bf250d9 palate:23e6da1c-c3ef-483b-b962-98b4702cbedf \
         parotid:3fcc801b-6728-4535-8a14-838c8468f4b9 prostate:e2921723-50a9-4b84-a8b5-96cf178c6f1e; do
  curl -sS --fail -o $D/cellxgene_v13/${p%%:*}.h5ad https://datasets.cellxgene.cziscience.com/${p#*:}.h5ad
done
cd ~/Code/cs2680-eval/project && .venv/bin/python eval/make_cellxgene_task.py --src $D/cellxgene_v13 --out $D
```

## SEA-AD NeuN IHC: 6 donors

The v1.2 order (`eval/draw_seaad_v12_donors.py`, `default_rng(1)` permutation of the 71 remaining donors), continued
after the v1.2 six: the next donors with all five layers having a NeuN value and a NeuN slide (`.svs` and
`.annotations`) on the public bucket. H21.33.042 (ASYN slide only), H21.33.020 (AT only) and H21.33.038 (LFB only) have
no NeuN slide and were skipped.

| Donor | Slide |
| --- | --- |
| H21.33.027 | H21.33.027-A07-NEUN |
| H21.33.033 | H21.33.033-A06-NEUN |
| H20.33.030 | H20.33.030-A07-NEUN |
| H20.33.035 | H20.33.035-A06-NEUN |
| H21.33.037 | H21.33.037-A07-NEUN |
| H21.33.018 | H21.33.018-A07-NEUN |

Built with the frozen builder as in `HELDOUT-v1.2.md` (slides under `$D/raw_seaad/heldout_v13/`), its last printed field
(the truth per layer) cut off unseen. Tiles per layer (the builder takes up to 4 tiles that fit inside each layer's
polygon): 4 in every layer except H20.33.030 Layer1 (1), H20.33.035 Layer2 (3) and Layer4 (1), H21.33.027 Layer1 (3);
a layer with one tile gives a noisier density.

## Measurement

BenchAnalyst eval-v1.3 and eval-v1.2 (reference), Ornith-1.5-35B-A3B on the course cluster, 3 runs per task, after the
v1.3 development check passes (`eval/results/2026-11-27-v1.3-devcheck-ornith/gate.json`).

Caveat (2026-11-27): the eval-v1.3.1 environment lacks igraph/leidenalg (they were bare folders in eval-v1.2's,
missed by the package freeze), so the v1.3.1 arm clusters with Louvain and the v1.2 reference arm with Leiden;
`PROTOCOL.md` has the details.

## Results (2026-12-01)

Ornith-1.5-35B-A3B, 3 runs per task; analysed with `eval/confirmatory_stats.py` (per-task means, one-sided exact
Wilcoxon, Holm over the two assays; `eval/results/2026-11-27-heldout-v1.3/stats/`). The v1.2 reference arm needed
re-runs after a VPN expiry and a tunnel drop (infrastructure failures, `PROTOCOL.md` 2026-11-28 and 2026-11-30).

| | v1.3.1 | v1.2 (reference) | v1.3.1 - v1.2 [95% CI] | v1.3.1 better in | p (Holm) |
|---|---|---|---|---|---|
| scRNA ARI | 0.557 | 0.546 | +0.012 [-0.118, +0.171] | 1 / 4 | 0.69 |
| SEA-AD error (NeuN, capped at 2.0) | 0.436 | 0.695 | -0.259 [-0.650, +0.112] | 4 / 6 | 0.22 |

Neither difference is significant on 4 sets and 6 donors. Per task: scRNA palate 0.626 / 0.649, parotid 0.577 / 0.393,
prostate 0.489 / 0.497, tendon 0.539 / 0.643; SEA-AD H20.33.030 1.073 / 0.936, H20.33.035 0.586 / 0.658,
H21.33.018 0.335 / 0.963, H21.33.027 0.262 / 0.644, H21.33.033 0.178 / 0.163, H21.33.037 0.183 / 0.807.

Completion (finished with the outputs the sheet asks for): v1.3.1 0.83 (scRNA) and 1.00 (SEA-AD); v1.2 0 on both,
although 28 of its 30 runs finished: v1.2 cannot write the scRNA sheets' `donor_id` column (the gap v1.3.1 fixed) and
writes a wider SEA-AD table than the sheet's two columns. Run-to-run spread on SEA-AD: median per-donor SD 0.055
(v1.3.1) vs 0.753 (v1.2). The Louvain caveat above applies to the scRNA comparison.
