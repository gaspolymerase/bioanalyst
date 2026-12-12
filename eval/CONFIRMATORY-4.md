# Confirmatory comparison, round 4: BioAnalyst with Claude as its model vs Claude Code on scRNA annotation (registered 2026-12-12, before any round-4 data are drawn)

Registered by committing and pushing this file to gaspolymerase/bioanalyst on 2026-12-12, before any round-4 data are
drawn and before any of the code below is written.

## Why

- **Round 3** (`eval/CONFIRMATORY-3-RESULTS.md`): BenchAnalyst on the local Qwen3.6-35B model scored ARI 0.477
  against Claude Code's (CC) 0.631, and CC has led on scRNA in every round.
  - On the worst sets the clusters were fine and the names were wrong. The local model and the curated panels
    lack states that a frontier model knows.
  - `PROTOCOL.md` (2026-12-05 07:01) therefore proposed no scRNA round 4 with the local model.
- **Since then** (`eval/CLAUDE-CALLER-NOTES.md`, 2026-12-11), BioAnalyst can call Claude as its model
  (`--provider claude`). On round 2's 10 sets (development data, one run each):
  - BioAnalyst with Claude Sonnet 5.5 scored a mean ARI of 0.756.
  - CC scored 0.746 on the same sets in round 2, with Claude Opus 5.5 and 3 runs each.
- **The question:** those are different models on seen data, so they support no claim. This round asks whether,
  with the same Claude model on both sides, BioAnalyst does better on fresh data than Claude Code alone.
- **Expectation, stated now:** a tie is the likeliest result. On the three round-3 sets CC won most clearly,
  BioAnalyst with Claude still trailed on two (seen data, one run each):

  | set | BioAnalyst + Sonnet 5.5 | BioAnalyst + Opus 5.5 | CC + Opus 5.5 |
  |---|---|---|---|
  | tonsil | 0.280 | 0.570 | 0.688 |
  | lung tip organoid | 0.059 | 0.026 | 0.587 |
  | prostate | 0.850 | 0.763 | 0.837 |

  The non-inferiority secondary below is therefore registered with a decision rule.

## What changes from round 3

| | Round 3 | Round 4 |
|---|---|---|
| BA's model | Qwen3.6-35B-A3B on a cluster GPU | Claude Sonnet 5.5 through the Claude CLI, on the laptop |
| CC's model | the CLI's default at the time (Claude Opus 5.5, CLI 2.1.331) | Claude Sonnet 5.5, set with `--model` |
| CC's settings | the user's own (a SessionStart hook ran in every run) | none (`--setting-sources ""`), as in BA's provider |
| Web search | none in either arm | none in either arm (below) |
| Code | BenchAnalyst eval-v1.8-rc1 | BioAnalyst at the tag `round4-ba` |
| Where data and runs live | `~/Code/cs2680-scratch` | `~/Code/bioanalyst-data/round4/`, a new folder; the course data are not written |

Round 3 has been development data since 2026-12-05: the v1.9 check ran on it. The Claude-caller changes fitted no
panel or threshold to it (`PROTOCOL.md`, 2026-12-11).

## Arms

| Arm | What | Model | Code |
|---|---|---|---|
| BA | BioAnalyst, batch mode | Claude Sonnet 5.5 | the tag `round4-ba` |
| CC | Claude Code, headless, plain sandbox | Claude Sonnet 5.5 | `baselines/run_claude_code.sh` at the tag `round4-ba` |

**Both arms:**
- **Model and effort:** `claude-sonnet-5-5` with `--effort high` (BA through `BENCHANALYST_EFFORT=high`), on the
  user's Claude subscription through the same `claude` CLI.
- **CLI version:** `DISABLE_AUTOUPDATER=1` for the whole round, so the version doesn't change mid-round.
  `claude --version` is written into every run folder.
- **No web search:**
  - BA's batch mode leaves it off (`web_search` is false unless `--web-search` is given).
  - CC's runner denies WebSearch and WebFetch.
  - Why: with search on, Opus 5.5 looked up the dataset's own CELLxGENE labels (`CLAUDE-CALLER-NOTES.md`), and
    the answer key is online.
- **Time limit:** an outer limit of 60 minutes per run.
  - BA also stops itself at 45 minutes (`max_wall_s`).
  - CC keeps its 60-turn cap. Round 3's CC runs took 278-585 s.

**BA, the run:**
`python -m benchanalyst.cli analyze TASK --out RUN --provider claude --model claude-sonnet-5-5 --home HOME`.
- A fresh `HOME` for each run.
- The environment is BioAnalyst's own, from its `uv.lock` (`uv sync --frozen --all-extras`).

**CC, the run:** the eval-v1.1 runner, with four additions:
- `--model claude-sonnet-5-5`;
- `--effort high`;
- `--setting-sources ""`, so none of the user's settings, hooks, plugins, MCP servers or instructions load;
- `--disallowedTools "WebSearch WebFetch"`.

The prompt is `task.md` as before. The run's Python environment is built from the same `uv.lock` without the
BioAnalyst package (`uv sync --frozen --all-extras --no-install-project`). CC therefore has the same scientific
libraries as BA, but not BA's code.

**The usage limit:**
- A run stopped by the subscription's usage limit is an infrastructure failure. It is re-run, and the stopped run
  is kept under `infra_failed_limit/`, as in round 3.
- BA's provider reports the limit as `CLIUsageLimit`. CC's is found by the suite's `limited` check.
- **The user's cap:** no run starts once the 5-hour window is past 50%. Runs already started finish; the rest
  wait for the next window.

**Note on the model choice:**
- Sonnet 5.5 is BioAnalyst's default caller, and the cheaper of the two. A BA scRNA run with Sonnet took about 2%
  of the 5-hour window (2026-12-11); with Opus it took 6-12%.
- An Opus round would need three to five times the usage.

## Tasks (drawn after this file and the tag)

**scRNA, 10 new CELLxGENE datasets, by round 3's rule unchanged:**
- Homo sapiens.
- Every assay is 10x 3' or 10x 5'.
- 3,000 to 40,000 cells.
- At least 3 donors.
- 8 to 30 author `cell_type`s.
- At most one dataset per collection: the one with the most types, then more donors, then the lower dataset id.

**Excluded:**
- every collection used so far, round 3's 10 included;
- every dataset whose collection's publication DOI is a training source of a CellTypist model BioAnalyst may load
  (`benchanalyst/assays/celltypist_models.json` at `round4-ba`);
- every dataset whose publication matches a training study without a resolved DOI, by first author and year.

Both lists are written by `eval/draw_confirmatory.py --round 4 --write-exclusions` and committed before the draw.

**The draw:** `eval/draw_confirmatory.py --round 4` draws 10 datasets with `numpy.random.default_rng(20261212)`,
without replacement, from the passing list sorted by dataset id.
- **Pool:** after round 3's exclusions 34 collections passed, and round 3 drew 10. So about 24 remain, plus any
  datasets added to CELLxGENE since.
- **If fewer than 10 pass,** all of them are used. With fewer than 6 the round is not run, and that is reported.

**Building:** with `eval/make_cellxgene_task.py` in BioAnalyst's environment, into `~/Code/bioanalyst-data/round4/`.
- The builder is byte-identical to the frozen eval-v1.1 builder (checked on 2026-12-12 against the `eval-v1.1` tag).
- Truth is the author `cell_type`, kept in `labels/` outside the task folders and never looked at before scoring.

**Runs:** 3 per task per arm, 30 per arm, 60 in all.
- Per set, in the drawn order, the runs alternate BA r1, CC r1, BA r2, CC r2, BA r3, CC r3.
- At most one BA run and one CC run run at once.
- So both arms meet the same model service over the same hours.

## Hypothesis and analysis

**H6:** BA's scRNA ARI is higher than CC's.

- **Test:** one-sided exact Wilcoxon signed-rank on per-task mean ARI over the sets, alpha 0.05, a single
  hypothesis.
- **Estimate:** the difference with a hierarchical bootstrap 95% CI.
- **Sensitivity analyses:** paired t, and a mixed model with task as a random effect.
- **Script:** `eval/confirmatory_stats.py`, as in round 3, with CC passed as the comparison arm:
  `--arm BA=<runs>/ba:agent --arm SB=<runs>/cc:claude`.
  - Its only change is a data-folder option, so it can read round 4's labels. The scoring is unchanged, and
    `--selftest` passes before the draw.
- **ARI:** as scored by `eval/score_annotation.py` (cells the run kept). It is byte-identical to eval-v1.1's scorer.

**Secondary, uncorrected:**
- **Non-inferiority with a margin of 0.10,** as in round 2. BA is non-inferior if the lower end of the 95% CI of
  BA - CC is above -0.10.
- Completion.
- Run-to-run SD.
- Wall time per run.

## Code before the draw (all committed before the tag)

1. `baselines/run_claude_code.sh`: the four CC flags above, and `claude --version` written into the run folder.
2. `eval/draw_confirmatory.py`: round 4. Seed 20261212; round 3's rule; round 3's collections added to the
   excluded ones; its own two exclusion lists.
3. `eval/build_round4.sh`: download and build into `~/Code/bioanalyst-data/round4/`.
4. `eval/run_round4.py`: both arms, in the order and layout above (`ba/scrna/agent_<task>_r<n>`,
   `cc/scrna/claude_<task>_r<n>`), with the limits and the usage pause.
5. `eval/confirmatory_stats.py`: the data-folder option.

**Runner check (development data, before the tag):** CC with the new runner, one run on each of round 2's 10 sets.
- **What it checks:**
  - each run's init event shows `claude-sonnet-5-5`, with no hook, plugin or MCP server;
  - the CLI accepts `--effort high`;
  - no web tool is called;
  - the deliverables are written;
  - the usage per run is measured.
- **What it doesn't do:** it is reported beside BA's 0.756 on the same sets (made at the CLI's default effort, not
  `high`), and it changes nothing registered here.
  If it shows a runner fault, the fault is fixed and logged before the tag.

**BA's code:** BioAnalyst `main` at the tag `round4-ba`. Any change to scored behaviour between this file and the tag
is checked on development data only, and logged in `PROTOCOL.md`:
- rounds 1-3;
- the development sets;
- the public tasks.

**No code change after the draw.**

## Order

1. This file committed and pushed: the registration.
2. The code above, and the runner check.
3. The tag `round4-ba`, logged in `PROTOCOL.md`.
4. The exclusion lists committed; the draw; the build.
5. The runs, on the laptop, paced by the 50% cap.
6. Analysis with the script. The results go in `eval/CONFIRMATORY-4-RESULTS.md` whatever they show, with every
   deviation in `PROTOCOL.md`.

**Usage, estimated:** 60 runs at about 2% of the 5-hour window each, about 120%, plus about 20% for the runner check.
At the 50% cap that is about three windows. CC's usage with Sonnet is not measured yet; the runner check measures it.
