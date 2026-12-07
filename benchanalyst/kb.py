"""The lab knowledge base: every finished analysis, as numbers with conditions and provenance.

One SQLite file per lab. Ingesting a run stores
- the experiment (title, assay, date, the sheet, the report, the model),
- each sample's conditions (genotype, treatment, timepoint, subject, ...),
- every computed number as a result row: value, unit, sample, conditions,
  the measure (percent_of_parent, concentration, difference, p, ...), the
  entities it is about matched to standard IDs (ontology.py), a phenotype
  for flow populations rebuilt from the recorded gates, and the artifact's
  provenance,
- every data-quality finding and how the report handled it.

Results are cited as [[kb:<experiment_id>/<artifact_id>]]. `conflicts()`
looks for results that disagree across experiments: the same contrast on the
same entity going opposite ways, or the same subject measured twice with
very different values.
"""

import hashlib
import json
import re
import sqlite3
import time
from pathlib import Path

from .ontology import Ontology

SCHEMA = """
CREATE TABLE IF NOT EXISTS experiments (
  id TEXT PRIMARY KEY, title TEXT, assays TEXT, created REAL, run_dir TEXT, data_dir TEXT,
  model TEXT, sheet TEXT, report TEXT, n_results INTEGER, n_findings INTEGER);
CREATE TABLE IF NOT EXISTS samples (
  exp_id TEXT, sample TEXT, conditions TEXT, excluded TEXT, PRIMARY KEY (exp_id, sample));
CREATE TABLE IF NOT EXISTS results (
  cite TEXT PRIMARY KEY, exp_id TEXT, artifact_id TEXT, assay TEXT, sample TEXT, value REAL, unit TEXT,
  label TEXT, measure TEXT, target_id TEXT, target_label TEXT, entities TEXT, phenotype TEXT,
  conditions TEXT, contrast TEXT, provenance TEXT, excluded INTEGER);
CREATE INDEX IF NOT EXISTS results_target ON results(target_id);
CREATE INDEX IF NOT EXISTS results_exp ON results(exp_id);
CREATE TABLE IF NOT EXISTS findings (
  exp_id TEXT, code TEXT, severity TEXT, message TEXT, samples TEXT, handling TEXT);
"""

SUBJECT_FIELDS = ("subject", "animal", "mouse", "donor", "patient", "individual")


def cite_id(exp_id, artifact_id):
    return f"kb:{exp_id}/{artifact_id}"


class KB:
    def __init__(self, path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(str(self.path), check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        self.db.executescript(SCHEMA)
        self.onto = Ontology(self.path.parent / "synonyms.yaml")

    # ----------------------------------------------------------------- ingest
    def ingest_run(self, run_dir, title=None) -> str:
        run = Path(run_dir).resolve()
        arts = json.loads((run / "artifacts.json").read_text())
        recipe = json.loads((run / "recipe.json").read_text()) if (run / "recipe.json").exists() else {}
        findings = json.loads((run / "findings.json").read_text()) if (run / "findings.json").exists() else []
        meta = json.loads((run / "meta.json").read_text()) if (run / "meta.json").exists() else {}
        sheet = (run / "sheet.md").read_text() if (run / "sheet.md").exists() else ""
        report = (run / "report.md").read_text() if (run / "report.md").exists() else ""
        exp_id = re.sub(r"[^A-Za-z0-9_.-]", "_", run.name) + "-" + hashlib.sha1(str(run).encode()).hexdigest()[:6]
        title = title or _title(sheet) or run.name
        conditions = recipe.get("conditions") or {}
        excluded = recipe.get("excluded") or {}
        flow_pheno = _flow_phenotypes(recipe.get("flow"), self.onto)
        plates = recipe.get("plates") or {}
        samples = set(conditions)
        rows = []
        for a in arts:
            if a["kind"] != "number" or a.get("value") is None:
                continue
            r = self._result_row(exp_id, a, conditions, excluded, flow_pheno, plates, sheet)
            rows.append(r)
            if r["sample"]:
                samples.add(r["sample"])
        assays = sorted({r["assay"] for r in rows})
        cur = self.db.cursor()
        for t in ("experiments", "samples", "results", "findings"):
            cur.execute(f"DELETE FROM {t} WHERE {'id' if t == 'experiments' else 'exp_id'}=?", (exp_id,))
        cur.execute("INSERT INTO experiments VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                    (exp_id, title, ",".join(assays), time.time(), str(run), meta.get("data_dir", ""),
                     meta.get("model", ""), sheet, report, len(rows), len(findings)))
        for s in sorted(samples):
            cur.execute("INSERT INTO samples VALUES (?,?,?,?)",
                        (exp_id, s, json.dumps(conditions.get(s, {})), excluded.get(s)))
        cur.executemany("INSERT INTO results VALUES (:cite,:exp_id,:artifact_id,:assay,:sample,:value,:unit,"
                        ":label,:measure,:target_id,:target_label,:entities,:phenotype,:conditions,:contrast,"
                        ":provenance,:excluded)", rows)
        for f in findings:
            cur.execute("INSERT INTO findings VALUES (?,?,?,?,?,?)",
                        (exp_id, f["code"], f["severity"], f["message"], json.dumps(f.get("samples", [])),
                         f.get("acknowledged")))
        self.db.commit()
        return exp_id

    def _result_row(self, exp_id, a, conditions, excluded, flow_pheno, plates, sheet):
        aid = a["id"]
        parts = aid.split("/")
        assay = parts[0]
        prov = a.get("provenance") or {}
        sample = _sample_of(parts, conditions, prov)
        measure = parts[-1]
        target, entities, phenotype, contrast = None, [], "", None
        if assay == "flow" and len(parts) >= 3 and parts[1] == "metric":
            num = prov.get("numerator")
            den = prov.get("denominator")
            ph = flow_pheno.get(num, {})
            phenotype = ph.get("phenotype", num or "") + (f" as % of {flow_pheno.get(den, {}).get('phenotype', den)}"
                                                          if den else "")
            target, entities, measure = ph.get("target"), ph.get("entities", []), "percent_of_parent"
        elif assay == "flow" and len(parts) >= 4 and parts[-1] in ("pct_of_parent", "pct_of_total", "count"):
            ph = flow_pheno.get(parts[2], {})
            phenotype, target, entities = ph.get("phenotype", parts[2]), ph.get("target"), ph.get("entities", [])
            measure = {"pct_of_parent": "percent_of_parent", "pct_of_total": "percent_of_total"}.get(parts[-1], "count")
        elif assay == "elisa" and len(parts) >= 4 and parts[-1] in ("conc", "od_mean", "cv_pct"):
            analyte = (plates.get(parts[1]) or {}).get("analyte") or _analyte_from_sheet(sheet, self.onto)
            m = self.onto.match(analyte) if analyte else None
            target = m
            entities = [m] if m else []
            measure = {"conc": "concentration"}.get(parts[-1], parts[-1])
            phenotype = analyte or ""
        elif assay == "stats":
            vid = prov.get("value_id", "")
            inner = vid.split("/")
            if inner and inner[0] == "flow" and len(inner) > 2 and inner[1] == "metric":
                # the metric's numerator population is in the per-sample metric rows; resolve by name
                ph = next((p for p in flow_pheno.values() if p.get("metric") == inner[2]), None)
                if ph:
                    target, entities, phenotype = ph.get("target"), ph.get("entities", []), ph.get("phenotype", "")
            elif inner and inner[0] == "elisa":
                analyte = (plates.get(inner[1]) or {}).get("analyte") or _analyte_from_sheet(sheet, self.onto)
                target = self.onto.match(analyte) if analyte else None
                entities = [target] if target else []
                phenotype = analyte or ""
            if target is None:
                ents = self.onto.match_all(" ".join(inner[1:3] + parts[1:2]))
                target, entities = (ents[0] if ents else None), ents
            contrast = json.dumps({"group_field": prov.get("group_field"), "design": prov.get("design"),
                                   "label": a.get("label", ""), "value_id": vid})
        else:
            ents = self.onto.match_all(" ".join(parts[1:]) + " " + a.get("label", ""))
            target, entities = (ents[0] if ents else None), ents
        conds = conditions.get(sample, {}) if sample else {}
        return {"cite": cite_id(exp_id, aid), "exp_id": exp_id, "artifact_id": aid, "assay": assay,
                "sample": sample, "value": float(a["value"]), "unit": a.get("unit", ""), "label": a.get("label", ""),
                "measure": measure, "target_id": target["id"] if target else None,
                "target_label": target["label"] if target else None, "entities": json.dumps(entities),
                "phenotype": phenotype, "conditions": json.dumps(conds), "contrast": contrast,
                "provenance": json.dumps(prov, default=str), "excluded": int(bool(sample and sample in excluded))}

    # ------------------------------------------------------------------ query
    def overview(self):
        exps = [dict(r) for r in self.db.execute(
            "SELECT id, title, assays, created, n_results, n_findings FROM experiments ORDER BY created")]
        ents = [dict(r) for r in self.db.execute(
            "SELECT target_id, target_label, COUNT(*) n, COUNT(DISTINCT exp_id) n_experiments, "
            "GROUP_CONCAT(DISTINCT measure) measures FROM results WHERE target_id IS NOT NULL "
            "GROUP BY target_id ORDER BY n_experiments DESC, n DESC")]
        fields = {}
        for r in self.db.execute("SELECT conditions FROM samples"):
            for k, v in json.loads(r["conditions"]).items():
                fields.setdefault(k, set()).add(v)
        return {"experiments": exps, "entities": ents,
                "condition_fields": {k: sorted(v) for k, v in fields.items()}}

    def search(self, entity=None, measure=None, conditions=None, assay=None, text=None, exp_id=None,
               include_excluded=False, limit=100):
        q, args = "SELECT * FROM results WHERE 1=1", []
        if entity:
            m = self.onto.match(entity)
            ms = [m] if m else self.onto.match_all(entity)
            if ms:
                q += " AND (" + " OR ".join(["target_id=? OR entities LIKE ?"] * len(ms)) + ")"
                for m in ms:
                    args += [m["id"], f'%"{m["id"]}"%']
            else:
                q += " AND (phenotype LIKE ? OR label LIKE ? OR artifact_id LIKE ?)"
                args += [f"%{entity}%"] * 3
        if measure:
            q += " AND measure=?"
            args.append(measure)
        if assay:
            q += " AND assay=?"
            args.append(assay)
        if exp_id:
            q += " AND exp_id=?"
            args.append(exp_id)
        if text:
            q += " AND (label LIKE ? OR phenotype LIKE ? OR artifact_id LIKE ?)"
            args += [f"%{text}%"] * 3
        if not include_excluded:
            q += " AND excluded=0"
        rows = [self._row(r) for r in self.db.execute(q + " ORDER BY exp_id, artifact_id", args)]
        for k, v in (conditions or {}).items():
            rows = [r for r in rows if str(r["conditions"].get(k, "")).lower() == str(v).lower()]
        return rows[:limit]

    def get(self, cite):
        r = self.db.execute("SELECT * FROM results WHERE cite=?", (cite,)).fetchone()
        return self._row(r) if r else None

    def experiment(self, exp_id):
        e = self.db.execute("SELECT * FROM experiments WHERE id=?", (exp_id,)).fetchone()
        if not e:
            return None
        e = dict(e)
        e["samples"] = [{"sample": r["sample"], "conditions": json.loads(r["conditions"]), "excluded": r["excluded"]}
                        for r in self.db.execute("SELECT * FROM samples WHERE exp_id=?", (exp_id,))]
        e["findings"] = [dict(r) for r in self.db.execute("SELECT * FROM findings WHERE exp_id=?", (exp_id,))]
        return e

    def compare(self, entity, measure=None, by=None):
        """Values of one entity across experiments, grouped by a condition field."""
        rows = [r for r in self.search(entity=entity, measure=measure, limit=100000) if r["sample"]]
        groups = {}
        for r in rows:
            key = (r["exp_id"], r["measure"], r["phenotype"], r["conditions"].get(by, "") if by else "")
            groups.setdefault(key, []).append(r)
        out = []
        for (exp, meas, ph, g), rs in sorted(groups.items()):
            vals = [r["value"] for r in rs]
            out.append({"experiment": exp, "measure": meas, "phenotype": ph, by or "group": g, "n": len(vals),
                        "mean": sum(vals) / len(vals), "min": min(vals), "max": max(vals),
                        "cites": [r["cite"] for r in rs]})
        return out

    def conflicts(self, pp_threshold=10.0, rel_threshold=0.5):
        out = []
        # (a) the same contrast on the same entity, opposite directions
        st = [r for r in self.search(assay="stats", limit=100000) if r["measure"] == "difference" and r["target_id"]]
        pvals = {(r["exp_id"], r["artifact_id"].rsplit("/", 1)[0]): r for r in self.search(assay="stats", limit=100000)
                 if r["measure"] == "p"}
        for i in range(len(st)):
            for j in range(i + 1, len(st)):
                a, b = st[i], st[j]
                if a["exp_id"] == b["exp_id"] or a["target_id"] != b["target_id"]:
                    continue
                ca, cb = json.loads(a["contrast"] or "{}"), json.loads(b["contrast"] or "{}")
                if ca.get("group_field") != cb.get("group_field") or _contrast_label(ca) != _contrast_label(cb):
                    continue
                pa = pvals.get((a["exp_id"], a["artifact_id"].rsplit("/", 1)[0]))
                pb = pvals.get((b["exp_id"], b["artifact_id"].rsplit("/", 1)[0]))
                sig_a = pa is not None and pa["value"] < 0.05
                sig_b = pb is not None and pb["value"] < 0.05
                if a["value"] * b["value"] < 0 and (sig_a or sig_b):
                    out.append({"kind": "opposite_effects", "entity": a["target_label"],
                                "contrast": _contrast_label(ca),
                                "message": f"{a['target_label']}: {_contrast_label(ca)} goes in opposite directions "
                                           f"in {a['exp_id']} and {b['exp_id']}"
                                           + (" (both significant)" if sig_a and sig_b else " (one significant)"),
                                "cites": [a["cite"], b["cite"]] + [p["cite"] for p in (pa, pb) if p]})
        # (b) the same subject and entity measured in two experiments with very different values
        rows = [r for r in self.search(limit=100000)
                if r["target_id"] and r["measure"] in ("percent_of_parent", "concentration", "pct_of_nuclei", "pct_of_cells",
                                                       "pct_positive", "area_pct")]
        by = {}
        for r in rows:
            subj = next((r["conditions"][f] for f in SUBJECT_FIELDS if f in r["conditions"]), None)
            if subj:
                by.setdefault((r["target_id"], r["measure"], subj), []).append(r)
        for (tid, meas, subj), rs in by.items():
            exps = {}
            for r in rs:
                exps.setdefault(r["exp_id"], r)
            if len(exps) < 2:
                continue
            vals = list(exps.values())
            for i in range(len(vals)):
                for j in range(i + 1, len(vals)):
                    a, b = vals[i], vals[j]
                    diff = abs(a["value"] - b["value"])
                    rel = diff / max(abs(a["value"]), abs(b["value"]), 1e-9)
                    big = (diff > pp_threshold and rel > rel_threshold) if meas.startswith("percent") or \
                        meas.endswith("pct") or meas.startswith("pct") else rel > rel_threshold
                    if big:
                        out.append({"kind": "same_subject_disagrees", "entity": a["target_label"], "subject": subj,
                                    "message": f"{a['target_label']} ({meas}) for {subj}: {a['value']:.3g} in "
                                               f"{a['exp_id']} vs {b['value']:.3g} in {b['exp_id']}",
                                    "cites": [a["cite"], b["cite"]]})
        return out

    def experiments(self):
        return [dict(r) for r in self.db.execute(
            "SELECT id, title, assays, created, run_dir, n_results, n_findings FROM experiments ORDER BY created DESC")]

    @staticmethod
    def _row(r):
        d = dict(r)
        for k in ("entities", "conditions", "provenance"):
            d[k] = json.loads(d[k]) if d.get(k) else ({} if k != "entities" else [])
        return d


class KBStoreView:
    """Lets report.check/render verify [[kb:...]] citations against the knowledge base."""

    def __init__(self, kb: KB, cited_rows=()):
        self.kb = kb
        self.rows = {r["cite"]: r for r in cited_rows}

    def get(self, aid):
        r = self.rows.get(aid) or self.kb.get(aid)
        if r is None:
            return None
        self.rows[aid] = r
        from .artifacts import Artifact
        return Artifact(r["cite"], "number", r["value"], r["unit"] or "", r["label"] or "")

    def numbers(self):
        from .artifacts import Artifact
        return [Artifact(c, "number", r["value"], r["unit"] or "", r["label"] or "") for c, r in self.rows.items()]


# ------------------------------------------------------------------ helpers
def _title(sheet):
    for line in sheet.splitlines():
        if line.startswith("#"):
            return line.lstrip("# ").strip()
    return None


def _analyte_from_sheet(sheet, onto):
    if not sheet:
        return None
    for m in onto.match_all(sheet[:600]):
        if m["type"] in ("gene", "gene_product"):
            return m["label"]
    return None


def _sample_of(parts, conditions, prov):
    known = set(conditions)
    for p in parts[1:]:
        if p in known:
            return p
    if parts[0] == "flow" and len(parts) >= 3:
        if parts[1] == "metric":
            return parts[3] if len(parts) > 3 else None
        return parts[1] if parts[1] not in ("fig",) else None
    if parts[0] == "elisa" and len(parts) >= 4:
        return parts[2]
    return None


def _contrast_label(c):
    lab = c.get("label", "")
    m = re.search(r"\(([^()]+ - [^()]+)\)", lab)
    return m.group(1) if m else lab


def _flow_phenotypes(flow_recipe, onto):
    """population -> {phenotype, target, entities, metric} from the recorded gating ops."""
    if not flow_recipe:
        return {}
    panel, gates, metrics = {}, {}, {}
    for op in flow_recipe.get("ops", []):
        if op["op"] == "declare_panel":
            panel = op["panel"]
        elif op["op"] == "gate":
            gates[op["name"]] = {"parent": op["parent"], "rules": op["rules"]}
        elif op["op"] == "combine":
            gates[op["name"]] = {"parent": "root", "combine": op}
        elif op["op"] == "metric":
            metrics[op["numerator"]] = op["name"]

    def stain(ch):
        if ch in panel:
            return panel[ch]
        for det, s in panel.items():
            if str(ch).lower() in s.lower():
                return s
        return ch

    def marks(pop, depth=0):
        g = gates.get(pop)
        if not g or depth > 20:
            return []
        if "combine" in g:
            c = g["combine"]
            if c["include"] == ["root"] and c["exclude"]:
                return [("not " + "/".join(c["exclude"]), None)]
            return []
        own = []
        for r in g["rules"]:
            op = str(r.get("op", ">"))
            sign = "+" if op in (">", "+", "pos", ">=") else "-"
            own.append((stain(r["channel"]), sign))
        return marks(g["parent"], depth + 1) + own

    out = {}
    for pop in gates:
        ms = marks(pop)
        ph = " ".join(f"{_short(s)}{sign}" if sign else s for s, sign in ms) or pop
        own = gates[pop].get("rules") or []
        target = None
        ents = []
        for s, sign in ms:
            if sign:
                m = onto.match(s)
                if m:
                    ents.append({**m, "sign": sign})
        for r in own:
            if str(r.get("op", ">")) in (">", "+", "pos", ">="):
                target = onto.match(stain(r["channel"]))
                if target:
                    break
        out[pop] = {"phenotype": ph, "target": target, "entities": ents, "metric": metrics.get(pop)}
    return out


def _short(stain):
    words = [w for w in re.split(r"\s+", stain) if w.lower() not in ("fitc", "pe", "apc", "percp", "pi")]
    return " ".join(words) or stain
