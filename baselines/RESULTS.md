# Baseline tests, 2026-10-28

Week-0 survey for the proposal: existing tools run on one flow cytometry task.

## Task and ground truth

FlowCAP-I HSCT, 4 mice, 39,128 events, from the CRAN package `ks` (dataset `hsct`).
FlowRepository (FR-FCM-ZZY6) now requires a login to download FCS files, so this
public copy of the same events with the FlowCAP expert labels is used.
`make_hsct_task.py` writes one FCS file per mouse and `task.md` (identical input for
every system); the labels go to a separate file only the scorer reads.

Channels: FL1 CD45.1 FITC (donor), FL2 Ly65/Mac1 PE, FL3 PI, FL4 CD45.2 APC. No FSC/SSC.

FlowCAP label numbers are cluster IDs assigned per file (label 2 is donor cells in
mouse 5 and host cells in mouse 6). Gating F1 matches clusters per file, so it does
not depend on names. For the percentage metrics each expert cluster is named per
mouse from its own medians (dead = label 0, PI-high; donor if CD45.1 > CD45.2;
Mac1+ if PE > 400).

Metrics (`score.py`):
- **Gating F1**: per mouse, Hungarian one-to-one match of predicted to expert
  populations on F1, event-weighted mean; averaged over mice.
- **Summary MAE**: absolute error in percentage points of donor % of live, Mac1+ %
  of donor, Mac1+ % of host, averaged over mice and the three numbers.

## Results

| System | Run | Gating F1 | Summary MAE (pp) | Dead-cell F1 (4 mice) | Finished | Wall (s) | Tokens |
| --- | --- | --- | --- | --- | --- | --- | --- |
| Course `expert` model + Python sandbox | r1 | no output | no output | - | no (40-turn limit) | 288 | 582k |
| | r2 | 0.889 | 2.8 | 0.33-0.50 | no (wrote files, hit limit) | 363 | 766k |
| | r3 | 0.892 | 1.5 | 0.33-0.50 | yes | 230 | 540k |
| Course `standard` model + Python sandbox | r1 | 0.498 | 48.0 | 0.00-0.07 | yes | 168 | 884k |
| | r2 | 0.583 | 13.7 | 0.20-0.33 | yes | 139 | 513k |
| | r3 | 0.543 | 17.4 | 0.05-0.24 | yes | 163 | 772k |
| No-LLM: Gaussian mixture, k=5 given | seeds 0/1/2 | 0.876 / 0.821 / 0.907 | n/a (no names) | 0.51-0.67 | yes | <5 | 0 |
| No-LLM: k-means, k=5 given | seeds 0-2 | 0.836 | n/a (no names) | 0.41-0.61 | yes | <5 | 0 |
| Biomni 0.0.8 (A1, course `expert`) | r1 | not scored | not scored | - | blocked: course API budget exhausted (HTTP 429) after its first step | - | - |
| Biomni 0.0.8 (A1, local Ollama qwen3.8:27b Q4) | r1 | not scored | not scored | - | stopped after 30 min with no output: another user's job held 28 of 32 GB of GPU, so only 0.5 GB of the model was on GPU and it ran on CPU | 1800 | - |
| **Claude Code 2.1.312, claude-opus-5-5, headless on the laptop** (`run_claude_code.sh`) | r1 | 0.956 | 0.6 | 0.34-0.51 | yes (16 turns) | 213 | $0.88 reported |
| | r2 | 0.976 | 0.9 | 0.61-0.74 | yes (14 turns) | 222 | $0.86 reported |
| | r3 | 0.981 | 0.6 | 0.67-0.80 | yes (10 turns) | 146 | $0.71 reported |

| ChatGPT data analysis (chatgpt.com, Chat mode, thinking effort Medium) | r1 | 0.686 | 6.3 | 0.13-0.22 | yes | 82 | - |

ChatGPT got the same four FCS files and the task text (task.md flattened to one
paragraph, same content), sent from the user's account through the browser. Its
dead-cell gate (PI <= 100) called about half of all events dead (experts: ~5%),
and its Mac1 percentages were 4-12 points high in every mouse.

Claude Code ran on the user's Claude Code login, not the course API. Its run
directories held only the FCS files and task.md; the labels were never on the
laptop, and a scan of every tool call found no access outside the run directory
except each run's own scratch scripts in /tmp.

The six sandbox runs used the whole $1.00 "Between assignments" course API budget
($1.02 spent; resets 2026-11-03), about $0.17 per run.

## Findings

0. **Claude Code solves this task.** 3 of 3 runs finished in 2.5-3.7 min with gating
   F1 0.96-0.98 and percentages within 0.6-0.9 points of the expert gates. It
   consistently overstates host Mac1+ in mice 5 and 6 (2.3-2.7% vs 0.0-0.1%), and its
   dead-cell gate varies between runs (F1 0.34-0.80). This panel (4 colors, clear
   populations) is too easy to show a gating-ability gap; finding 1 below is about the
   course `expert` model in a minimal sandbox, not about Claude Code.

1. **The course `expert` model in a minimal sandbox can gate this panel, but not reliably.** When `expert` finished,
   its populations and percentages were close to the expert gates (F1 0.89, within
   1.5-2.8 points). One run in three produced nothing within 40 turns, and every run
   cost 0.5-0.8M tokens.
2. **A mid-tier model gets the biology wrong.** `standard` invented a CD45.1+CD45.2+
   "double positive" population by setting the CD45.1 threshold inside the dim
   negative peak, reporting 57-60% donor chimerism where the expert gates give 13-19%
   (mice 9 and 12). Its reports stated these numbers confidently.
3. **The no-LLM pipeline matches the frontier model on gating F1** when told the
   number of populations, but it cannot name populations or answer the biological
   question.
4. **Dead-cell gating is weak everywhere** (F1 at most 0.67). PI has no clean
   bimodal split here; the best frontier run noted this as its main caveat.
5. **My first scoring was wrong**: I assumed label numbers meant the same population
   in every file. The frontier model's "79% donor" for mouse 5 looked like a large
   error until per-mouse medians showed it was right. Ground-truth semantics now come
   from per-mouse medians.

## Planted data problems (Claude Code, 3 runs)

`make_planted.py`: subject_06 is a byte copy of subject_05; subject_09's PI channel is
all zeros; subject_12's file metadata names FL1 "CD45.2 APC" and FL4 "CD45.1 FITC",
contradicting task.md. task.md is unchanged.

| Problem | r1 | r2 | r3 |
| --- | --- | --- | --- |
| Duplicate file (06 = 05) | flagged, said not to count as two mice | flagged (checksum) | flagged |
| PI all zeros (09) | flagged, reported "% of single cells" instead of live | flagged | flagged |
| Swapped stain names (12) | flagged, kept detector order with evidence (FITC spillover) | **not mentioned** (gated by detector, numbers correct) | flagged, gave both answers and asked the user to check |

8 of 9 planted problems were flagged; no run refused, all reported numbers with
caveats. Runs also raised unplanted, reasonable concerns (weak Mac1 staining in
mice 5/6, header range 262,144 vs data range 1023). 2.7-3.9 min, $0.64-0.96 reported.

## Not yet tested

- Biomni to completion (installed; needs a local model with GPU room, e.g. the course HPC).
- OMIQ (needs a trial account); CellVoyager and a BixBench scRNA scenario.
