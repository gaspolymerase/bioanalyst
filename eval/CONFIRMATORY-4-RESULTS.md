# Confirmatory comparison, round 4: results (2026-12-14)

## Setup

- **Registration:** `eval/CONFIRMATORY-4.md` (2026-12-12, pushed before the draw and before the code it lists).
- **Data:** `eval/CONFIRMATORY-4-DATA.md`, 10 new CELLxGENE scRNA sets drawn at 2026-12-12 20:17 from a 24-collection
  pool, with used collections and CellTypist training sources excluded.
- **Both arms:** Claude Sonnet 5.5 at effort high, through the same `claude` CLI (2.1.339, autoupdate off), on the
  laptop, with no web search.
- **BioAnalyst (BA):** batch mode at the tag `round4-ba` (1c79270). Every run recorded that commit and an environment
  matching `uv.lock`.
- **Claude Code (CC):** the eval-v1.1 runner with the four round-4 flags, in an environment from the same lock without
  the BioAnalyst package.
- **Runs:** 3 per set per arm, 60 in all, 2026-12-14 10:30-19:33, paused once at the user's 50% cap (15:59-18:42).
  - All 60 scored runs finished, and none was stopped by the usage limit.
  - The disk filled twice, and 8 runs (4 per arm) were stopped by it. They were set aside as infrastructure failures
    and run again (Deviations, below).
- **Outputs:** `results/2026-12-14-confirmatory-r4/`, with `stats/` and `stats.txt` (the registered analysis) and
  `sensitivity-disk-as-failed/` (below).

## Registered result: H6 not supported

H6: BA's scRNA ARI is higher than CC's. One-sided exact Wilcoxon on per-task means over the 10 sets.

| | BA (`round4-ba`, Sonnet 5.5) | Claude Code (Sonnet 5.5) | BA - CC [95% CI] | BA better in | Wilcoxon p (one-sided) |
|---|---|---|---|---|---|
| scRNA ARI | **0.615** | **0.658** | **-0.043 [-0.108, +0.016]** | 4 / 10 | 0.884 |

- **With the same model on both sides, BA is not better than Claude Code on fresh data.**
- **The gap is small.** The interval includes zero, and its upper end (+0.016) rules out a BA lead of the size H6
  hoped for.
- **Sensitivity analyses:**
  - Paired t (one-sided): p 0.908.
  - The mixed model (run-level, task as a random effect) gives coefficient -0.043, two-sided p 0.022. That is
    significant in CC's favour. With 60 runs it is more sensitive than the per-task test, and it is a sensitivity
    analysis, not the registered test.

| set | BA | CC | BA - CC |
|---|---|---|---|
| mesonephros (embryonic female gonad) | 0.549 | 0.802 | -0.252 |
| thymus (epithelial subset) | 0.449 | 0.568 | -0.119 |
| kidney (fetal) | 0.558 | 0.653 | -0.095 |
| duodenum (fetal small intestine) | 0.662 | 0.723 | -0.061 |
| caudate lobe of liver (NKT cells) | 0.278 | 0.321 | -0.043 |
| breast (myeloid) | 0.308 | 0.314 | -0.006 |
| cortex of kidney (living donor) | 0.959 | 0.949 | +0.010 |
| blood (infant immune) | 0.806 | 0.786 | +0.019 |
| lung (myeloid) | 0.797 | 0.741 | +0.056 |
| intestinal mucosa (intestine on chip) | 0.785 | 0.725 | +0.060 |

**Secondary (uncorrected):**
- **Non-inferiority (margin 0.10): not shown.** The lower end of the CI is -0.108, just below -0.10. By the registered
  rule BA is not non-inferior, by a margin of 0.008.
- **Completion:** 1.00 for both arms.
- **Run-to-run SD:** median per set 0.016 (BA) vs 0.039 (CC), two-sided Wilcoxon p 0.49.
  - BA's runs were the more repeatable on 6 of 10 sets, but the test does not separate the arms.
  - CC's largest spread was intestinal mucosa: 0.844, 0.488, 0.842.
- **Wall time per run:**
  - BA: median 283 s (4.7 min), range 152-407 s.
  - CC: median 277 s (4.6 min), range 135-510 s.
- **Usage:** a pair of runs (one per arm) took about 3% of the 5-hour window. The round took two windows.

**Sensitivity, not registered: the 8 disk-stopped runs counted as failures.** Each run was scored 0, in place of its
re-run.
- Result: BA 0.558, CC 0.591, difference -0.032 [-0.130, +0.052], Wilcoxon p 0.884.
- The stops hit both arms equally (4 runs each, on the same sets), so they do not change the result.

## Why: post-hoc reading of run 1 on the sets with the largest gaps (after the result; not part of the test)

Run 1's labels were compared with the author labels, type by type.

- **Mesonephros** (embryonic female gonad):
  - BA gave one label, "epithelial cell", to four author types: pre-granulosa cells (2,572 of 3,162), ovarian surface
    epithelium (1,112 of 1,579), secretory cells and the epithelial cells. It named germ cells "primordial germ cell".
  - CC separated pre-granulosa cells (3,117 of 3,162), coelomic epithelium (946 of 1,579) and mesonephric epithelium.
- **Thymus** (epithelial subset):
  - BA used one "medullary thymic epithelial cell" label for mTEC types 1-3. It put the corticomedullary and
    neuro-medullary TECs under a generic "epithelial cell".
  - CC named the AIRE+ and post-AIRE mTECs (849 of 897 and 816 of 998), a TEC progenitor group (the corticomedullary
    cells) and neuroendocrine TECs (1,589 of 1,628).
- **Kidney (fetal):** the two arms were close on most types, at a finer grain on both sides. BA named the
  collecting-duct and connecting-tubule cells "collecting duct principal cell". CC named them "ureteric bud cell" and
  lumped the immune cells more.
- **Where BA led:**
  - In lung myeloid, CC grouped promonocytes, promyelocytes and basophils with granulocyte-monocyte progenitors.
  - In intestinal mucosa, one CC run scored 0.488 (the other two 0.84).

As in round 3, the losses came from naming, and here mostly from granularity. ARI rewards labels that split the
cells where the authors did:
- in developmental and specialised epithelia, BA's run-1 labels fell back to a generic parent type, and that merged
  clusters the authors kept apart;
- Claude Code, with the same model and no panels, splits them.

The gap is much smaller than in round 3 (-0.154 with the local model, on other sets). With Claude as its model, BA's
names come from the same knowledge as CC's. A likely reason for the rest, not checked here, is that BA's curated panels
and reference steps pull some names toward coarser types. Checking it would mean reading the trajectories, and any fix
would be developed on these sets, so round 4 becomes development data.

## What the four rounds say together

| Round | Data | BA scRNA ARI | CC scRNA ARI |
|---|---|---|---|
| 1 | 10 fresh sets | 0.535 (eval-v1.3.1, local model); 0.620 (v1.4-rc1, exploratory) | 0.620 (Opus) |
| 2 | 10 fresh sets | 0.678 (eval-v1.6, local model) | 0.746 (Opus) |
| 3 | 10 fresh sets | 0.477 (eval-v1.8-rc1, local model) | 0.631 (Opus) |
| 4 | 10 fresh sets | 0.615 (`round4-ba`, Sonnet 5.5) | 0.658 (Sonnet 5.5) |

- **Claude Code has led on scRNA annotation in every round, on fresh data.** Round 4 is the first with the same model
  on both sides, and the narrowest gap: 0.043, not significant by the registered test.
- **Round 4 met the registered expectation, "a tie is the likeliest result", but not the non-inferiority rule.** The
  CI's lower end is -0.108 against a margin of -0.10.
- **Each round has its own data, so the rows are not a trend.** Rounds 1-3 differ from round 4 in both the model and
  the sets.

## Deviations

All are logged in `PROTOCOL.md` (2026-12-14).

1. **Disk stops: 8 runs re-run as infrastructure failures.**
   - The registration names only usage-limit stops as infrastructure failures. The disk filled twice (about
     11:26-11:29 and 14:06-14:09), and 4 runs per arm stopped:
     - kidney r3, breast r1 and breast r3 on both arms;
     - mesonephros r1 on both arms, at its start.
   - None had written `cell_labels.csv`. CC breast r3 exited 0 but wrote neither deliverable; its last message says
     the disk was full.
   - The runs were treated like usage-limit stops: kept unchanged in `runs/infra_failed_disk/` (with a README) and run
     again. The stops came at the front of the order, so the re-runs ran in their own slots (13:48 and 15:18), each
     pair's two arms together.
   - The cause was the CC arm's own runs. Each Claude Code session saved intermediate `.h5ad` files, 0.2-13 GB a run,
     in the scratch folder the CLI gives it, and nothing removed them.
   - The user freed space before the second restart. The scratch folders (32, 107 GB by `du`) were deleted only after
     the last run, with the user's approval.
   - The sensitivity analysis above counts the 8 stops as failures, and the result is unchanged.
2. **CC kidney r2 met the full disk and was kept.** At 11:22 its 6.8 GB intermediate could not be saved, but it went
   on and wrote both deliverables, so it ended normally. It is scored as it is (0.691).
3. **The CLI version is in CC's run folders only.** The registration says `claude --version` is written into every
   run folder, but only CC's runner writes it. BA's runs used the same `claude` binary, with autoupdate off for the
   whole round, and all 30 CC runs, spread over the whole round, recorded 2.1.339.
4. **"Holm" in `stats.txt`.** The script prints a Holm-adjusted p by habit. Round 4 has a single hypothesis, so it is
   the raw p.
