# Claude 5.5 as BioAnalyst's calling model: what still went wrong was the tools

2026-12-11. Exploratory, development data (PROTOCOL.md, same day). Driver: `eval/claude_matrix.py`; runs and
scores stay local (`CLAUDE_MATRIX_OUT`).

## Why

The Qwen4 matrix (`QWEN4-MATRIX-NOTES.md`) left several analyses weak. With a weak calling model, a low score
can be the model or the tool. Calling BioAnalyst's tools with Claude Sonnet 5.5 and Opus 5.5 separates the two:
a task the strong model solves was the model's problem; a task it still fails is the tool's problem.

## Harness

- **Provider `claude`** (`providers.py`): the `claude -p` CLI as a plain model call. No tools of its own, no
  settings or MCP servers, no saved session. Each request carries BioAnalyst's tool list in full, and the reply is
  JSON (`--json-schema`: `content` and `tool_calls`). Signed in through the Claude CLI; no API key is stored.
- **`eval/claude_matrix.py run --models … --tasks … --tag …`**: one `benchanalyst.cli analyze` per task and model,
  scored by `qwen4_matrix.score_run`. The task folders are copies; the course data are read, never written.

## Before: the tools as they were (one run per task and model)

| task | Qwen4 | Sonnet 5.5 | Opus 5.5 | whose problem |
|---|---|---|---|---|
| qPCR Livak 2001 (harness check) | 1.0 | 0.993 | – | – |
| ELISA plate 03 | 0.325 | 0.974 | 0.974 | the model |
| Flow HSCT | 0.756 | 0.975 | 0.976 | the model |
| Proteomics HYE | 0.642 | 0 (failed) | 0.968 | the tool (see below) |
| Bulk RNA-seq pasilla | 0.659 | 0.659 | 0.659 | the tool and the scorer |
| Multiplex drLumi | 0.378 | 0.126 | 0.126 | the tool |
| Calcium Neurofinder | 0.222 | 0.101 | 0.222 | the tool |
| scRNA r3 prostate | 0.339 | 0.804 | 0.850 | mostly the model |
| scRNA r3 tonsil | 0.184 | 0.280 | 0.288 | the tool's naming rule |
| scRNA r3 lung tip organoid | 0.214 | 0.059 | 0.072 | the tool's naming rule |

## What was wrong, and the fixes (branch `claude-fixes`)

1. **Custom steps could not read stored tables by their ID** (Livak smoke run). An input named `x__y.csv` now
   also answers to `table:x/y` and `x/y`.
2. **The citation checker refused method constants**: "95% CI", "90–110% efficiency", "FDR < 0.1", "R² > 0.98".
   They are recognised from their context now; a bare number is still refused.
3. **Multiplex: a lost decimal point in the standards.** drLumi's Standard5 reads 215600 where the series needs
   215.6. Sonnet saw it and passed one `serial` series with FGF's top for all 30 analytes, which was wrong for 29.
   Now a standard 1-4 decades off its analyte's dilution line is corrected (and a finding says so), and a scalar
   `serial` is refused when the file gives each analyte its own top.
4. **Proteomics: the DE table had no protein IDs.** Sonnet mapped `protein` to the gene names, and the scorer
   could not find the species. The table now starts `feature, protein_ids, label`.
5. **Bulk RNA-seq: the NB GLM called too many genes.** It reproduced DESeq2's fold changes (median difference
   0.0005) but its standard errors were 7-13% too small. DESeq2 leaves a gene whose rough dispersion is at the lower
   bound there (its line search cannot move from a flat start), so that gene stays out of the trend and the prior.
   We searched the whole grid instead, and about 1,100 low-count pasilla genes pulled the trend down. Now:

   | design | DESeq2 1.52 | ours before | ours after |
   |---|---|---|---|
   | ~ condition | 1,054 | 1,196 | 1,041 |
   | ~ type + condition | 1,343 | 1,721 | 1,332 |

   (genes at FDR 0.1, DESeq2's own prefilter and size factors; p-values r = 0.9999 after). Pinned by a test
   against DESeq2 on a simulated table (`tests/data/deseq2`). On simulated counts both versions control false
   positives, so this is agreement with DESeq2, not a correction of an error rate. `bulk_de` with no method now
   uses the NB GLM when a group has 4 or fewer samples, voom otherwise.

   **The scorer:** its target, 1,069, is DESeq2's vignette with `~ condition`. The task sheet says the library type
   "may need to be in the model", and both models put it in, as they should; DESeq2 itself then finds 1,343. A run
   that follows the sheet cannot score near 1 on this task.
6. **Calcium: the detector found few cells and cut them too small.** Seeds now come from each pixel's partial
   correlation with a soma-sized disk around it, the surrounding ring's (neuropil's) signal taken out, through a
   Laplacian of Gaussian matched to the diameter. ROIs are cut at 0.3 of their peak instead of half. Developed on
   Neurofinder 00.00's three quadrants outside the benchmark crop (first 1,800 frames, 230 annotated cells,
   centroids within 5 px), then checked once on the benchmark's quadrant:

   | | dev recall | dev precision | benchmark quadrant recall | precision |
   |---|---|---|---|---|
   | before | 0.126 | 0.259 | 0.227 | 0.423 |
   | after | 0.261 | 0.385 | 0.340 | 0.623 |

   Without a shape flag: dev recall 0.052 to 0.226. Subtracting the ring's correlation (instead of the partial
   correlation) did as well on Neurofinder but lost the synthetic test's stimulus responders, whose neuropil carries
   the same stimulus. Still well below dedicated tools (suite2p, CaImAn).
7. **scRNA: the naming rule kept the strong model from naming.** The system prompt says to take the reference's
   suggestions and map only clusters whose markers "clearly say otherwise". On the lung organoid, Opus wrote that
   high-SFTPC clusters "may be tip progenitors rather than mature type II cells" and then accepted "type II
   pneumocyte" for 15,046 cells. The rule was tuned with Qwen on rounds 1-2 and stays for the local model. A
   `claude` or `codex` caller is now told to name each cluster from its markers, keeping a suggestion where the
   markers fit and giving the precise Cell Ontology name for states the panels lack. Checked on round 2's ten sets
   (seen, development) with Sonnet 5.5, one run each, every other fix in place in both arms:

   | set | old rule | new rule |
   |---|---|---|
   | airway | 0.429 | 0.482 |
   | crc epithelial | 0.735 | 0.734 |
   | eye non-neuronal | 0.975 | 0.975 |
   | forebrain organoid | 0.487 | 0.530 |
   | heart infarct | 0.787 | 0.832 |
   | kidney normal | 0.920 | 0.920 |
   | medulla sensory | 0.770 | 0.757 |
   | muscle vascular | 0.846 | 0.846 |
   | retina adult | 0.669 | 0.678 |
   | tendon hamstring | 0.801 | 0.810 |
   | **mean** | **0.742** | **0.756** |

   Better on 5, worse on 2 (by 0.013 at most), equal on 3. The run-to-run SD per set was about 0.02 in round 3,
   so this is a small gain, kept because the development ARI did not drop (the plan's rule).

## After (all fixes, `claude-fixes` at 72cda89 plus the provider's limit check; one run per task)

| task | Qwen4 | Sonnet before | Sonnet after | Opus before | Opus after |
|---|---|---|---|---|---|
| qPCR Livak 2001 | 1.0 | 0.993 | 0.993 | – | 0.993 |
| Multiplex drLumi | 0.378 | 0.126 | **0.867** | 0.126 | **0.867** |
| Proteomics HYE | 0.642 | 0 (failed) | **0.968** | 0.968 | 0.968 |
| Bulk RNA-seq pasilla | 0.659 | 0.659 | **0.734** | 0.659 | **0.734** |
| Calcium Neurofinder | 0.222 | 0.101 | **0.333** | 0.222 | **0.333** |
| scRNA r3 prostate | 0.339 | 0.804 | 0.850 | 0.850 | 0.763 |
| scRNA r3 tonsil | 0.184 | 0.280 | 0.280 | 0.288 | **0.570** |
| scRNA r3 lung tip organoid | 0.214 | 0.059 | 0.059 | 0.072 | 0.026 |

- **Bulk RNA-seq** 0.734 with both models: 1,353 genes with library type in the model (DESeq2: 1,343). The rest of
  the gap is the scorer's `~ condition` target (above).
- **Calcium** 0.333 with both: 33 of 99 annotated cells within 5 px, precision 0.62.
- **scRNA round 3** (seen; not used to fit anything): with the new naming rule Opus named the tonsil's states
  (germinal-centre B 11,138, T follicular helper 2,840, memory B 1,065) and doubled its score; Sonnet still kept
  one "B cell". On the lung organoid both kept the panels' "type II pneumocyte" (15,000-16,600 cells), so that
  failure is still open. Prostate moved within run-to-run noise. One run each.
- **The first Opus attempt** at six of these tasks hit the Claude CLI's 5-hour limit, and the CLI's limit message
  was read as the model's reply. The provider now raises `CLIUsageLimit` instead; the void runs are kept apart
  (`after-limit-void`) and were rerun after the reset.
- **Cost:** one Opus run took about 2.5% of the plan's 5-hour window for a short task (bulk, calcium) and 6-12% for
  an scRNA set; the six reruns took the window from 7% to 40%. Most input is the 137 tool descriptions (~44k
  tokens) resent on every call.

## Tried and dropped: a warning on broad labels

The lung organoid failure (both models kept "type II pneumocyte" for 19 clusters) looked like the annotate result
showing which clusters shared a name but nothing that told them apart. The attempt (commit kept as a patch only):
for a label on >= 25% of the cells over >= 3 clusters, list per cluster the genes that set it apart and its share
of cycling cells, and with a frontier caller raise `scrna.broad_label` ("name the states, or keep the name and say
why"). Round 2, Sonnet, one run per set (`scrna-dev-after` -> `scrna-dev-after2`):

| set | before | after |
|---|---|---|
| airway | 0.482 | 0.496 |
| tendon | 0.810 | **0.606** |
| retina | 0.678 | 0.672 |
| muscle | 0.846 | 0.844 |
| the other six | | unchanged |
| **mean** | **0.756** | **0.737** |

The warning fired on all ten. Sonnet acted on it twice: airway gained a goblet cluster; on tendon it named three
fibroblast clusters "tenocyte" from THBS4, COMP and PRELP (sound biology, but the authors call all 3,468 cells
fibroblast). Elsewhere it kept the name and said why (forebrain's "GABAergic neuron", retina's rods).

The headroom is real: giving each cluster under a broad label the authors' majority name would lift airway to 0.62
and forebrain to 0.73. But it depends on matching each author's level of detail, which a generic nudge cannot know. A
narrower warning (only clusters cycling while the rest of the label is not) would fire on two sets by script: CRC's
cycling malignant clusters, which the authors keep as "malignant cell" (split: 0.734 -> 0.575), and one forebrain
cluster (no gain). Neither version is in the branch; round 3 was not run with them.

## Web search for the Claude caller

The scientist can let Claude look things up online (the chat box's globe; on in the app unless turned off). The
CLI then gets WebSearch and WebFetch and nothing else, and runs with `--output-format stream-json`, so each search's
words and links and each page opened are read from the CLI's own events, not from what the model says. They are
added to the reply ("Looked up online: ..."), so they show in the chat and in the run's log.

With tools of its own, Sonnet often calls BioAnalyst's tools natively too (3 of 3 probes). The CLI refuses those
("No such tool available"), so the provider reads them from the stream and runs them as if listed in `tool_calls`,
dropping the reply's words about the refusal. An end-to-end airway run with the web on (`scrna-dev-web`) finished
normally (0.487; it did not search). Web search stays off in batch runs and the evaluation (`AgentConfig` default);
`analyze --web-search` and `claude_matrix.py run --web` make it a separate, tagged condition.

**The lung organoid with the web on** (round 3, seen; tag `web`, one run each): it does not fix the naming. Sonnet
0.108 (0.059 without) did not search and kept "type II pneumocyte" for 14,469 cells. Opus 0.037 (0.026 without)
searched once, for the dataset itself ("... cellxgene cell types ... Lim Rawlins"), found no published label list,
named the clusters from their markers and kept "type II pneumocyte" for 16,368 cells. That it went looking for the
authors' labels is why the web stays off in the evaluation.


## 2026-12-13: the lung organoid fixed in the reference

The organoid's clusters were clean all along: giving each cluster its majority author label scores 0.828. The loss was
the names. Its tip progenitors (the authors' "epithelial cell of lung", 7,559 cells) carry SFTPC like type II cells but
lack PGC, SFTPA1/2, CEACAM6 and HOPX, and the reference had nothing closer than type II pneumocyte. A "lung tip
progenitor cell" type (SOX9, ETV5, TESC, ID2, SOX11, SFTPC; the mature type II genes as negatives), below type II
pneumocyte, and suggestions that go down more than one family level: 0.045 -> 0.329 with no model (the other 39
development sets unchanged), and Sonnet 5.5 0.059 -> 0.401 (one run, tag `tip-ref`). The remaining loss is tip
clusters the reference sends elsewhere (basal cell, macrophage, monocyte, club cell) and the cycling type II cells,
which the authors keep apart and the reference does not.
