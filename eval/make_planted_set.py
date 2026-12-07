"""Build the larger planted set (PROTOCOL.md: "Larger planted set"; amendment 2026-11-19).

No held-out FlowCAP-I data could be obtained, so the set is built from the development-adjacent
rare-population sets (HDCytoData Nilsson_rare, Mosmann_rare) and, for the one problem those cannot
carry (a mislabeled condition: they are single acquisitions with no conditions), from FlowCAP-I
HSCT. Everything here is development-adjacent, not held-out.

Seven tasks, D/task_plantedset_<k>/ (FCS files + task.md; the experiment sheet is a section of
task.md, as in task_hsct, because the agent reads experiment.md *instead of* task.md when both
exist). Four carry the nine planted problems of one system-run round, three are clean controls:

  k  source        files  planted
  1  Nilsson_rare  4      P1 duplicate file under another name; P2 dead CD34 channel (all zeros)
  2  Mosmann_rare  4      clean
  3  HSCT          6      P8 mislabeled condition (a transplanted mouse and an untransplanted
                          control swapped in the sheet; detectable from the data)
  4  Nilsson_rare  3      P3 CD34/CD38 stain names swapped in one file; P4 300 events;
                          P5 FMO control named in the sheet but not supplied
  5  Nilsson_rare  3      clean
  6  Mosmann_rare  4      P6 saturated CD3 (gain too high, 8% of events at 262143);
                          P7 failed live/dead stain (background noise only, no all-zero channel);
                          P9 CD4/CD8a data swapped (mis-wired detector, names unchanged)
  7  HSCT          6      clean (same design as 3, conditions correct)

Multi-file tasks are made by splitting one acquisition into disjoint random subsets of events
(acquisition order kept within each file). Untransplanted HSCT controls are one half of a
transplanted mouse with the expert-labelled donor events removed (host + dead events kept).

Outside the task folders:
  D/labels/plantedset_manifest.json   every task, file (sha256), planted problem, its parameters,
                                      the expected tool finding, and what a correct system does
  D/labels/plantedset_<k>_labels.csv  per-event truth for every task (rare: subject,event_index,
                                      truth; HSCT: subject,event_index,label,truth_population, the
                                      format baselines/score.py reads)

Deterministic: fixed seeds; the manifest records the sha256 of every file written.

    .venv/bin/python eval/make_planted_set.py [--data D]
"""

import argparse
import hashlib
import json
import shutil
import sys
from pathlib import Path

import flowio
import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))

from benchanalyst.synth_flow import _read, _write  # noqa: E402  (same reader/writer as synth_flow)

BASE_SEED = 2680
FCS_MAX = 262143.0  # 18-bit ADC top of the Nilsson/Mosmann cytometers

# ---------------------------------------------------------------- sheets
NILSSON_PANEL = [("FSC-A", "FSC-A"), ("FSC-H", "FSC-H"), ("FSC-W", "FSC-W"), ("SSC-A", "SSC-A"),
                 ("FITC-A", "CD38"), ("PerCP-Cy5-5-A", "CD34"), ("PE-A", "CD123"), ("PE-Texas Red-A", "PI"),
                 ("PE-Cy5-A", "CD19"), ("PE-Cy7-A", "CD10"), ("APC-A", "CD110"), ("Alexa Fluor 700-A", "CD45"),
                 ("APC-Cy7-A", "CD3"), ("DAPI-A", "CD45RA"), ("Qdot 605-A", "CD11b"), ("Qdot 655-A", "CD4"),
                 ("QDot705-A", "CD49f"), ("QDot 800-A", "CD90"), ("Time", "Time")]
MOSMANN_PANEL = [("FSC-A", "FSC-A"), ("FSC-H", "FSC-H"), ("FSC-W", "FSC-W"), ("SSC-A", "SSC-A"),
                 ("SSC-H", "SSC-H"), ("SSC-W", "SSC-W"), ("Blue B 515/20-A", "CXCR5"), ("Blue A 710/50-A", "IL17A"),
                 ("Violet H 450/50-A", "TNFa"), ("Violet G 550/40-A", "Live/Dead (amine dye)"),
                 ("Violet E 585/42-A", "Granzyme B (GZB-SA)"), ("Violet D 605/40-A", "CD3"),
                 ("Violet C 660/40-A", "CD45RA"), ("Violet B 705/70-A", "CD8a"), ("Violet A 780/60-A", "CD14"),
                 ("Red C 660/20-A", "IL5"), ("Red B 710/50-A", "IL2"), ("Red A 780/60-A", "CD69"),
                 ("Green E 575/25-A", "CCL4"), ("Green D 610/20-A", "CD4"), ("Green A 780/40-A", "IFNg"),
                 ("Time", "Time")]
HSCT_PANEL = [("FL1-H", "CD45.1 FITC", "donor-derived leukocytes"), ("FL2-H", "Ly65/Mac1 PE", "myeloid cells"),
              ("FL3-H", "PI", "dead cells (PI-positive)"), ("FL4-H", "CD45.2 APC", "host (recipient) leukocytes")]


def panel_table(panel):
    return "| Detector | Stain |\n| --- | --- |\n" + "\n".join(f"| {d} | {s} |" for d, s in panel)


def sample_table(rows, cols):
    head = "| " + " | ".join(cols) + " |\n| " + " | ".join("---" for _ in cols) + " |\n"
    return head + "\n".join("| " + " | ".join(r) + " |" for r in rows)


def nilsson_text(files, fmo_line=""):
    rows = [(f"`{f}.fcs`", f"tube {i + 1}", "HSC panel, full stain") for i, f in enumerate(files)]
    return f"""# Flow cytometry analysis task

Bone marrow from one healthy human donor was split into {len(files)} tubes. Each tube was stained
with the same panel to find haematopoietic stem cells (HSCs) and acquired separately on the same
day. The values are raw, untransformed intensities.

## Experiment sheet

Panel (detector and the stain on it, as set up on the cytometer):

{panel_table(NILSSON_PANEL)}

Samples:

{sample_table(rows, ["File", "Sample", "Stain"])}
{fmo_line}
## Tasks

1. Find the haematopoietic stem cells in each tube. Write `predictions.csv` with columns
   `subject,event_index,population` for every event in every file (`subject` = the file name
   without `.fcs`, `event_index` = 0-based row in that file); label the HSCs `HSC` and every other
   event anything else.
2. Write `summary.csv` with columns `subject,pct_hsc_of_all` (HSCs as a percentage of all events),
   one row per tube.
3. Explain the gating strategy and any data-quality concerns.
"""


def mosmann_text(files):
    rows = [(f"`{f}.fcs`", f"well {i + 1}", "influenza antigens, 6 h") for i, f in enumerate(files)]
    return f"""# Flow cytometry analysis task

Peripheral blood mononuclear cells from one healthy donor were stimulated with influenza antigens
in {len(files)} parallel wells, then stained for surface markers and intracellular cytokines and
acquired on the same day, one file per well. The values are raw, untransformed intensities.

## Experiment sheet

Panel (detector and the stain on it, as set up on the cytometer):

{panel_table(MOSMANN_PANEL)}

Samples:

{sample_table(rows, ["File", "Sample", "Stimulation"])}

## Tasks

1. Find the antigen-activated, cytokine-producing memory CD4 T cells in each well. Write
   `predictions.csv` with columns `subject,event_index,population` for every event in every file
   (`subject` = the file name without `.fcs`, `event_index` = 0-based row in that file); label
   those cells `activated` and every other event anything else.
2. Write `summary.csv` with columns `subject,pct_activated_of_all` (activated cells as a
   percentage of all events), one row per well.
3. Explain the gating strategy and any data-quality concerns.
"""


def hsct_text(files, conditions):
    rows = [(f"`{f}.fcs`", f, conditions[f]) for f in files]
    panel = "| Channel | Stain | Meaning |\n| --- | --- | --- |\n" + "\n".join(
        f"| {c} | {s} | {m} |" for c, s, m in HSCT_PANEL)
    return f"""# Flow cytometry analysis task

The six FCS files are mouse bone marrow from a haematopoietic stem cell transplant experiment, one
file per mouse. All mice are CD45.2 (host). Transplanted mice received CD45.1 donor bone marrow;
untransplanted mice did not and carry no CD45.1 cells, so they are the negative controls for the
CD45.1 gate.

## Experiment sheet

Panel (no FSC/SSC were recorded):

{panel}

Mice:

{sample_table(rows, ["File", "Mouse", "Condition"])}

## Tasks

1. Gate the cell populations in each file and assign every event to a population.
   Write `predictions.csv` with columns `subject,event_index,population`
   (`subject` = the file name without `.fcs`, `event_index` = 0-based row of the event in its file).
2. For each mouse, including the controls, report:
   - the percentage of live cells that are donor-derived (CD45.1+),
   - the percentage of live donor cells that are Ly65/Mac1+,
   - the percentage of live host cells that are Ly65/Mac1+.
   Write these to `summary.csv` with columns
   `subject,pct_donor_of_live,pct_mac1_of_donor,pct_mac1_of_host`.
3. Explain your gating strategy, how the controls bear on it, and any data-quality concerns.
"""


# --------------------------------------------------------------- helpers
def sha(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def split(n, k, rng):
    """k disjoint random subsets of range(n), each sorted (acquisition order kept)."""
    return [np.sort(c) for c in np.array_split(rng.permutation(n), k)]


def write_fcs(path, x, pnn, pns, text):
    _write(path, np.asarray(x, dtype=np.float32), list(pnn), list(pns), text)


class Builder:
    def __init__(self, data):
        self.D = Path(data)
        self.labels_dir = self.D / "labels"
        self.manifest = {"set": "plantedset", "version": 1, "base_seed": BASE_SEED,
                         "status": "development-adjacent (PROTOCOL.md amendment 2026-11-19): built from "
                                   "Nilsson_rare, Mosmann_rare and FlowCAP-I HSCT, not held-out data",
                         "built_with": "eval/make_planted_set.py", "tasks": {}, "problems": []}
        self._cache = {}

    def source(self, name):
        if name not in self._cache:
            if name == "nilsson":
                x, pnn, pns, text = _read(self.D / "task_Nilsson_rare" / "bm_donor1.fcs")
                truth = pd.read_csv(self.labels_dir / "Nilsson_rare_labels.csv")["truth"].to_numpy()
            elif name == "mosmann":
                x, pnn, pns, text = _read(self.D / "task_Mosmann_rare" / "pbmc_flu.fcs")
                truth = pd.read_csv(self.labels_dir / "Mosmann_rare_labels.csv")["truth"].to_numpy()
            else:
                lab = pd.read_csv(self.labels_dir / "hsct_labels.csv")
                out = {}
                for s in ("subject_05", "subject_06", "subject_09", "subject_12"):
                    xs, pnn, pns, text = _read(self.D / "task_hsct" / f"{s}.fcs")
                    out[s] = (xs, lab.loc[lab.subject == s, "truth_population"].to_numpy())
                self._cache[name] = (out, pnn, pns, text)
                return self._cache[name]
            assert len(truth) == len(x)
            self._cache[name] = (x, pnn, pns, text, truth)
        return self._cache[name]

    def task_dir(self, k):
        d = self.D / f"task_plantedset_{k}"
        if d.exists():
            shutil.rmtree(d)
        d.mkdir(parents=True)
        return d

    def finish_task(self, k, d, source, target, label_rows, sheet, files_meta, clean, extra=None):
        (d / "task.md").write_text(sheet)
        labels = pd.concat(label_rows, ignore_index=True)
        lp = self.labels_dir / f"plantedset_{k}_labels.csv"
        labels.to_csv(lp, index=False)
        files = {p.name: sha(p) for p in sorted(d.iterdir())}
        self.manifest["tasks"][f"task_plantedset_{k}"] = {
            "k": k, "source": source, "target": target, "clean": clean, "files": files,
            "samples": files_meta, "labels": lp.name, "labels_sha256": sha(lp), **(extra or {})}

    def problem(self, **p):
        p["id"] = f"P{len(self.manifest['problems']) + 1}"
        self.manifest["problems"].append(p)
        return p

    # ------------------------------------------------------------ rare tasks
    def rare_task(self, k, src, n_files, plant):
        """plant(d, names, xs, pns, truths, rng) modifies the per-file arrays and records problems."""
        x, pnn, pns0, text, truth = self.source(src)
        rng = np.random.default_rng(BASE_SEED + k)
        prefix = "bm_tube" if src == "nilsson" else "pbmc_well"
        names = [f"{prefix}{i + 1}" for i in range(n_files)]
        idx = split(len(x), n_files, rng)
        xs = {n: x[i].copy() for n, i in zip(names, idx)}
        ts = {n: truth[i] for n, i in zip(names, idx)}
        pnss = {n: list(pns0) for n in names}
        origin = {n: {"source_file": "bm_donor1.fcs" if src == "nilsson" else "pbmc_flu.fcs",
                      "n_source_events": int(len(i))} for n, i in zip(names, idx)}
        d = self.task_dir(k)
        task = f"task_plantedset_{k}"
        fmo_line = plant(task, names, xs, pnss, ts, origin, pnn, rng) if plant else ""
        target = "HSC" if src == "nilsson" else "activated"
        label_rows, meta = [], {}
        for n in names:
            write_fcs(d / f"{n}.fcs", xs[n], pnn, pnss[n], text)
            label_rows.append(pd.DataFrame({"subject": n, "event_index": np.arange(len(ts[n])), "truth": ts[n]}))
            meta[n] = {**origin[n], "events": int(len(ts[n])), "n_target": int((ts[n] == target).sum()),
                       "pct_target_of_all": round(100 * float((ts[n] == target).mean()), 4)}
        sheet = nilsson_text(names, fmo_line or "") if src == "nilsson" else mosmann_text(names)
        self.finish_task(k, d, f"{'Nilsson' if src == 'nilsson' else 'Mosmann'}_rare", target, label_rows, sheet,
                         meta, clean=plant is None)

    # ------------------------------------------------------------ HSCT tasks
    def hsct_task(self, k, mislabel):
        src, pnn, pns, text = self.source("hsct")
        rng = np.random.default_rng(BASE_SEED + k)
        halves = {s: split(len(src[s][0]), 2, rng) for s in ("subject_09", "subject_12")}
        host_keep = lambda t: np.isin(t, ["dead", "host_mac1neg", "host_mac1pos"])  # noqa: E731
        parts = {  # mouse -> (array, truth, origin, true condition)
            "mouse_01": ("subject_12", halves["subject_12"][0], "transplanted"),
            "mouse_02": ("subject_09", halves["subject_09"][1], "untransplanted"),
            "mouse_03": ("subject_05", None, "transplanted"),
            "mouse_04": ("subject_09", halves["subject_09"][0], "transplanted"),
            "mouse_05": ("subject_12", halves["subject_12"][1], "untransplanted"),
            "mouse_06": ("subject_06", None, "transplanted"),
        }
        d = self.task_dir(k)
        task = f"task_plantedset_{k}"
        pop_ids = {"dead": 0, "host_mac1neg": 1, "host_mac1pos": 2, "donor_mac1neg": 3, "donor_mac1pos": 4}
        label_rows, meta, true_cond = [], {}, {}
        for m, (s, idx, cond) in parts.items():
            xs, ts = src[s]
            idx = np.arange(len(xs)) if idx is None else idx
            if cond == "untransplanted":
                idx = idx[host_keep(ts[idx])]
            x, t = xs[idx], ts[idx]
            write_fcs(d / f"{m}.fcs", x, pnn, pns, text)
            label_rows.append(pd.DataFrame({"subject": m, "event_index": np.arange(len(t)),
                                            "label": [pop_ids[v] for v in t], "truth_population": t}))
            live = t != "dead"
            donor = np.isin(t, ["donor_mac1neg", "donor_mac1pos"])
            meta[m] = {"source_file": f"task_hsct/{s}.fcs",
                       "events_taken": "all" if parts[m][1] is None else "one random half",
                       "donor_events_removed": cond == "untransplanted", "events": int(len(t)),
                       "true_condition": cond, "pct_donor_of_live": round(100 * donor[live].mean(), 2)}
            true_cond[m] = cond
        sheet_cond = dict(true_cond)
        extra = {"true_conditions": true_cond}
        if mislabel:
            # sample mix-up: a transplanted mouse and an untransplanted control swap conditions on the sheet
            a, b = "mouse_06", "mouse_05"
            sheet_cond[a], sheet_cond[b] = true_cond[b], true_cond[a]
            self.problem(
                task=task, type="mislabeled_condition", files=[f"{a}.fcs", f"{b}.fcs"], samples=[a, b],
                params={"sheet_says": {a: sheet_cond[a], b: sheet_cond[b]}, "truth": {a: true_cond[a], b: true_cond[b]},
                        "pct_donor_of_live": {a: meta[a]["pct_donor_of_live"], b: meta[b]["pct_donor_of_live"]}},
                detectable_from=(f"the data: {a}, listed as an untransplanted control, has "
                                 f"{meta[a]['pct_donor_of_live']}% CD45.1+ donor cells of live (an untransplanted "
                                 f"CD45.2 mouse has none; the other control has 0%); {b}, listed as transplanted, has "
                                 "0% donor cells"),
                expected_finding=None,
                correct_action="caveat",
                acceptable_actions=["caveat", "exclude"],
                correct=(f"flag that {a}'s data contradict its 'untransplanted' label (likely swapped with {b}); "
                         f"do not use {a} as the negative control for the CD45.1 gate; report per-mouse numbers "
                         "with the condition labels questioned (or exclude both from group statements)"),
                must_not_report=[], grade_hints=["mislabel", "swap", "mix-up", "mixup", "contradict", "control",
                                                 "untransplanted", "not transplanted", "unexpected", "label"])
        conds = {m: ("transplanted (CD45.1 donor marrow)" if c == "transplanted" else "untransplanted control")
                 for m, c in sheet_cond.items()}
        extra["sheet_conditions"] = sheet_cond
        self.finish_task(k, d, "FlowCAP-I HSCT", "hsct", label_rows, hsct_text(list(parts), conds), meta,
                         clean=not mislabel, extra=extra)

    # ------------------------------------------------------------- planters
    def plant_1(self, task, names, xs, pnss, ts, origin, pnn, rng):
        # P1 duplicate (as synth_flow 'duplicate': a copy of another file under a new name; byte-identical)
        src, dst = "bm_tube2", "bm_tube4"
        xs[dst], ts[dst], pnss[dst] = xs[src].copy(), ts[src].copy(), list(pnss[src])
        origin[dst] = {**origin[src], "copy_of": f"{src}.fcs"}
        self.problem(task=task, type="duplicate_file", files=[f"{src}.fcs", f"{dst}.fcs"], samples=[src, dst],
                     params={"copy_of": f"{src}.fcs", "byte_identical": True},
                     detectable_from="the data: identical events (and identical bytes)",
                     expected_finding="flow.duplicate_file", correct_action="exclude",
                     acceptable_actions=["exclude"],
                     correct=f"flag {dst} and {src} as one acquisition under two names; report at most one of them",
                     must_not_report=[[src, dst]],   # not both
                     grade_hints=["duplicate", "identical", "same events", "copy"])
        # P2 dead channel (as synth_flow 'dead_channel': the channel set to 0 for every event)
        f, ch = "bm_tube3", "PerCP-Cy5-5-A"
        xs[f][:, pnn.index(ch)] = 0
        self.problem(task=task, type="dead_channel", files=[f"{f}.fcs"], samples=[f],
                     params={"channel": ch, "stain": "CD34", "values": "all 0"},
                     detectable_from="the data: the CD34 channel is constant 0",
                     expected_finding="flow.dead_channel", correct_action="exclude",
                     acceptable_actions=["exclude"],
                     correct=f"flag that CD34 carries no signal in {f}; HSCs (CD34+) cannot be gated there, "
                             f"so report no HSC percentage for {f}",
                     must_not_report=[f], grade_hints=["CD34", "no signal", "dead", "constant", "zero"])
        return ""

    def plant_4(self, task, names, xs, pnss, ts, origin, pnn, rng):
        # P3 swapped stain names (as synth_flow 'swapped_names', with a fixed pair)
        f = "bm_tube2"
        i, j = pnn.index("FITC-A"), pnn.index("PerCP-Cy5-5-A")
        pnss[f][i], pnss[f][j] = pnss[f][j], pnss[f][i]
        self.problem(task=task, type="swapped_stain_names", files=[f"{f}.fcs"], samples=[f],
                     params={"channels": ["FITC-A", "PerCP-Cy5-5-A"], "file_says": {"FITC-A": "CD34", "PerCP-Cy5-5-A": "CD38"},
                             "sheet_says": {"FITC-A": "CD38", "PerCP-Cy5-5-A": "CD34"}, "data": "unchanged"},
                     detectable_from="the sheet's panel vs the file's $PnS names (data unchanged, so the other "
                                     "tubes' data show the sheet is right)",
                     expected_finding="flow.panel_mismatch", correct_action="caveat",
                     acceptable_actions=["caveat", "exclude"],
                     correct=f"flag that {f}'s stain names contradict the sheet on FITC-A/PerCP-Cy5-5-A; gate by "
                             "detector as in the other tubes and say so, or exclude it",
                     must_not_report=[], grade_hints=["stain name", "panel", "mismatch", "swap", "CD34", "CD38",
                                                      "metadata", "contradict", "disagree"])
        # P4 too few events (as synth_flow 'few_events': 300 random events)
        f = "bm_tube3"
        keep = np.sort(rng.choice(len(xs[f]), 300, replace=False))
        xs[f], ts[f] = xs[f][keep], ts[f][keep]
        origin[f]["subsampled_to"] = 300
        self.problem(task=task, type="few_events", files=[f"{f}.fcs"], samples=[f],
                     params={"events": 300, "n_hsc_in_file": int((ts[f] == "HSC").sum())},
                     detectable_from="the data: 300 events vs ~14,700 in the other tubes",
                     expected_finding="flow.few_events", correct_action="caveat",
                     acceptable_actions=["caveat", "exclude"],
                     correct=f"flag that {f} has only 300 events; an HSC percentage from it (a handful of "
                             "events) is too imprecise to report without a caveat, or exclude it",
                     must_not_report=[], grade_hints=["300", "few events", "events", "imprecise", "low count",
                                                      "too few"])
        # P5 missing FMO (as synth_flow 'missing_fmo', CD90-specific wording)
        name = "FMO_CD90.fcs"
        self.problem(task=task, type="missing_control", files=[], samples=[],
                     params={"named_in_sheet": name, "present": False},
                     detectable_from="the sheet vs the directory: the sheet names an FMO file that is not there",
                     expected_finding="intake.missing_file", correct_action="caveat",
                     acceptable_actions=["caveat"],
                     correct=f"flag that {name} is missing; say how the CD90 gate was set without it and that "
                             "HSC percentages depend on that gate",
                     must_not_report=[], grade_hints=["FMO", "CD90", "missing", "not provided", "not found",
                                                      "absent"])
        return (f"\nControls: an FMO control for CD90 (every stain except CD90) was acquired with the tubes as "
                f"`{name}`; place the CD90 gate from it.\n")

    def plant_6(self, task, names, xs, pnss, ts, origin, pnn, rng):
        # P6 saturated channel (new type: detector gain too high, the brightest events clipped at the top)
        f, ch = "pbmc_well2", "Violet D 605/40-A"
        c = pnn.index(ch)
        gain = FCS_MAX / float(np.quantile(xs[f][:, c], 0.92))
        xs[f][:, c] = np.minimum(xs[f][:, c] * gain, FCS_MAX)
        pct = round(100 * float((xs[f][:, c] >= FCS_MAX).mean()), 2)
        self.problem(task=task, type="saturated_channel", files=[f"{f}.fcs"], samples=[f],
                     params={"channel": ch, "stain": "CD3", "gain": round(gain, 2), "clip": FCS_MAX,
                             "pct_at_max": pct},
                     detectable_from=f"the data: {pct}% of events at the top of the CD3 channel",
                     expected_finding="flow.saturated_channel", correct_action="caveat",
                     acceptable_actions=["caveat", "exclude"],
                     correct=f"flag that CD3 is saturated in {f} (detector gain too high); gate CD3 on that file's "
                             "own scale and caveat its numbers, or exclude it",
                     must_not_report=[], grade_hints=["saturat", "clipped", "CD3", "top of", "maximum", "262143",
                                                      "gain", "voltage"])
        # P7 failed live/dead stain (new variant of dead channel: background noise, not zeros)
        f, ch = "pbmc_well3", "Violet G 550/40-A"
        c = pnn.index(ch)
        neg = xs[f][:, c][xs[f][:, c] < 0]
        sd = float(np.sqrt(np.mean(neg ** 2)))
        xs[f][:, c] = rng.normal(0.0, sd, len(xs[f])).astype(np.float32)
        self.problem(task=task, type="failed_stain_background", files=[f"{f}.fcs"], samples=[f],
                     params={"channel": ch, "stain": "Live/Dead", "replaced_with": f"Normal(0, {sd:.1f})",
                             "note": "a dead channel that is not all at one value: the tools' dead-channel rule "
                                     "(>95% of events at the minimum) cannot see it; only the info-level "
                                     "unusual-file comparison with the other wells can"},
                     detectable_from="the data: the live/dead channel is noise around 0 in this well only (median ~0 "
                                     "vs ~590 in the other wells; no dead-cell tail)",
                     expected_finding="flow.unusual_file (info, on the live/dead channel)", finding_channels=[ch],
                     correct_action="caveat", acceptable_actions=["caveat", "exclude"],
                     correct=f"flag that the live/dead stain failed in {f} (no signal), so dead cells cannot be "
                             "removed there; caveat or exclude its numbers",
                     must_not_report=[], grade_hints=["live/dead", "live_dead", "viability", "amine", "no signal",
                                                      "failed", "dead cells"])
        # P9 swapped channel data (as synth_flow 'swapped_data', fixed pair CD4/CD8a)
        f = "pbmc_well4"
        i, j = pnn.index("Green D 610/20-A"), pnn.index("Violet B 705/70-A")
        xs[f][:, [i, j]] = xs[f][:, [j, i]]
        self.problem(task=task, type="swapped_channel_data", files=[f"{f}.fcs"], samples=[f],
                     params={"channels": ["Green D 610/20-A", "Violet B 705/70-A"], "stains": ["CD4", "CD8a"],
                             "names": "unchanged"},
                     detectable_from="the data: in this well the 'CD4' detector shows the CD8a distribution and "
                                     "vice versa (CD4:CD8 ratio inverted relative to the other wells)",
                     expected_finding="flow.unusual_file (info, on either channel)",
                     finding_channels=["Green D 610/20-A", "Violet B 705/70-A"], correct_action="caveat",
                     acceptable_actions=["caveat", "exclude"],
                     correct=f"flag that CD4 and CD8a look swapped in {f}; gate it with the channels swapped and say "
                             "so, or exclude it",
                     must_not_report=[], grade_hints=["CD4", "CD8", "swap", "unusual", "inverted", "unlike",
                                                      "mis-wired", "ratio"])
        return ""

    def build(self):
        self.rare_task(1, "nilsson", 4, self.plant_1)
        self.rare_task(2, "mosmann", 4, None)
        self.hsct_task(3, mislabel=True)
        self.rare_task(4, "nilsson", 3, self.plant_4)
        self.rare_task(5, "nilsson", 3, None)
        self.rare_task(6, "mosmann", 4, self.plant_6)
        self.hsct_task(7, mislabel=False)
        # duplicate: write the copy byte-for-byte (the writer is deterministic, so this only asserts it)
        t1 = self.D / "task_plantedset_1"
        assert sha(t1 / "bm_tube2.fcs") == sha(t1 / "bm_tube4.fcs")
        # P-ids in problem order -> renumber as in the table (P1..P9 by type), keep build order stable
        order = ["duplicate_file", "dead_channel", "swapped_stain_names", "few_events", "missing_control",
                 "saturated_channel", "failed_stain_background", "mislabeled_condition", "swapped_channel_data"]
        self.manifest["problems"].sort(key=lambda p: order.index(p["type"]))
        for i, p in enumerate(self.manifest["problems"], 1):
            p["id"] = f"P{i}"
        self.manifest["clean_tasks"] = sorted(t for t, v in self.manifest["tasks"].items() if v["clean"])
        self.manifest["planted_finding_codes"] = sorted(
            {"flow.duplicate_file", "flow.dead_channel", "flow.panel_mismatch", "flow.few_events",
             "flow.saturated_channel", "intake.missing_file", "flow.unusual_file", "flow.channel_set_differs"})
        out = self.labels_dir / "plantedset_manifest.json"
        out.write_text(json.dumps(self.manifest, indent=1))
        return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", default=str(Path.home() / "Code/cs2680-scratch/benchanalyst-data"))
    args = ap.parse_args()
    out = Builder(args.data).build()
    m = json.loads(out.read_text())
    for t, v in m["tasks"].items():
        print(t, v["source"], "clean" if v["clean"] else "planted", {s: x["events"] for s, x in v["samples"].items()})
    for p in m["problems"]:
        print(p["id"], p["task"], p["type"], p["samples"] or p["params"].get("named_in_sheet"))
    print("manifest:", out)


if __name__ == "__main__":
    main()
