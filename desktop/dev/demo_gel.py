"""DNA gel demo analyses (scripted, no model): a PCR genotyping gel with a smile, primer dimers, a faint lane and a het
with unequal bands. `seed` writes a finished analysis (its review card opens with "Adjust"); `waiting_script` is the
script for an interactive analysis of a second gel that stops at review_gel for the scientist (demo_server.py)."""

import json

from benchanalyst.synth_gel import LADDER_NAMES, make_gel

KEY = "PCR genotyping: Ifng knockout colony"          # the sheet's title (DemoClient picks the script by it)
ALLELES = {"WT": [300], "KO": [450]}


def make_data(d, seed=1, plant=("smile", "primer_dimer", "faint_lane", "unequal_het")):
    return make_gel(d, seed=seed, plant=plant)


def _controls(t):
    out = {}
    for k, ln in enumerate(t["lanes"], 1):
        if ln["role"] == "ntc":
            out[str(k)] = "NTC"
        elif ln["role"] == "control":
            out[str(k)] = ln["expected"]
    return out


def _ack(messages):
    try:
        res = json.loads(messages[-1]["content"])
    except (json.JSONDecodeError, TypeError):
        res = {}
    return [("acknowledge", {"key": f["key"], "handling": "reported with a caveat in the report"})
            for f in res.get("open_findings", [])] or [("list_artifacts", {"prefix": "gel/"})]


def steps(t, review=False):
    n = len(t["lanes"])
    k = next(i for i, ln in enumerate(t["lanes"], 1) if ln["role"] == "sample" and not ln["planted"])
    report = (f"## Genotypes\n\nBands were sized against the {LADDER_NAMES[t['ladder']]} in lanes 1 and {n} (sizes "
              f"corrected lane by lane for the smile). WT pups: [[gel/gel1/count/WT]]; het: [[gel/gel1/count/het]]; KO: "
              f"[[gel/gel1/count/KO]]. Lane {k} ({t['lanes'][k - 1]['label']}) is [[gel/gel1/lane{k}/genotype]] (band "
              f"[[gel/gel1/lane{k}/band1/size]]).\n\n## Controls and problems\n\nThe no-template control shows only a "
              "primer dimer (excluded from the calls). One pup's PCR was faint (a failed PCR: repeat it), and the gel "
              "ran with a smile, flagged and corrected with the two ladders. The ladder's leave-one-out error was "
              "[[gel/gel1/ladder/lane1/rms_pct]]%.\n\n[[gel/gel1/fig/annotated]]")
    return [
        [("read_file", {"name": "experiment.md"})],
        "Loading the gel; the sheet names the GeneRuler 1 kb Plus ladder in the first and last lanes.",
        [("gel_load", {})],
        [("gel_detect_lanes", {"gel": "gel1", "n_lanes": n, "lane_labels": [ln["label"] for ln in t["lanes"]]})],
        [("gel_ladder", {"gel": "gel1", "lanes": [1, n], "ladder": LADDER_NAMES[t["ladder"]]})],
        [("gel_detect_bands", {"gel": "gel1"})],
        [("gel_genotype", {"gel": "gel1", "alleles": ALLELES, "controls": _controls(t)})],
        *([[("review_gel", {"note": "One pup's lane is faint; please check its call and the het with unequal bands."})]]
          if review else []),
        [("gel_write_table", {"filename": "genotypes.csv", "what": "genotypes",
                              "columns": {"lane": "lane", "sample": "sample", "genotype": "genotype"}})],
        [("verify", {})], _ack, _ack,
        [("finish", {"report": report})],
    ]


def seed(home, data):
    """Write the finished gel analysis. Returns {title: (run id, finished)}."""
    from demo_assays import _finished
    d = data / "genotyping-gel"
    t = make_data(d, seed=1)
    rid, meta = _finished(home, d, "Ifng KO genotyping gel", steps(t))
    return {"Ifng KO genotyping gel": (rid, bool(meta.get("finished")))}


def waiting_data(data):
    """A second gel (other pups) and the interactive script that stops at review_gel."""
    d = data / "genotyping-gel-2"
    t = make_data(d, seed=6, plant=("primer_dimer", "faint_lane"))
    return d, steps(t, review=True)
