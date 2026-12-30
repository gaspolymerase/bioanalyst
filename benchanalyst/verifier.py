"""The verifier: QC rules run over the whole analysis before a report is allowed.

It does not trust the agent's account of what it did; it re-reads the
session state (files, gates, metrics, plates) and raises findings:

- everything intake and the assay modules found (duplicate files, dead or
  saturated channels, stain names that contradict the sheet, poor curves,
  samples outside the standard range, high replicate CVs);
- gates whose threshold sits inside a dense part of the distribution, which
  splits one population in two instead of separating two (how the mid-tier
  model invented a CD45.1+CD45.2+ population in the Oct 28 baseline);
- gates on a channel that carries no signal in some file;
- metrics that could not be computed, populations empty in some samples
  only, and final event assignments with overlapping populations.

Findings at `warn` or `block` must be acknowledged (the agent states how the
report handles each one) before `finish` is accepted. Samples hit by a
`block` finding must be excluded or the finding explicitly overridden with a
reason; the report lists every finding either way.
"""

import re
from pathlib import Path

from .findings import Finding, FindingLog

CUT_DENSITY_WARN = 0.25
VERIFY_HOOKS = []   # callables(ws) -> [Finding], registered by other modules (stats, critic)


def verify(ws) -> FindingLog:
    log = ws.findings
    fs = ws.flow
    if fs is not None and fs.samples:
        current = fs.file_qc() + (fs.panel_check() if fs.panel else [])
        log.extend(current)
        # a linear-scale warning is resolved once every flagged channel has a transform
        for f in list(log.items):
            if f.code == "flow.linear_scale" and all(c in fs.transforms for c in f.evidence.get("channels", [])):
                log.items.remove(f)
        # stain names: a mismatch found from the file keywords (before a panel was declared) that neither the
        # files nor the declared panel show any more is resolved (e.g. the sheet's panel agrees with that file)
        now = {log.key(f) for f in current if f.code == "flow.panel_mismatch"}
        for f in list(log.items):
            if f.code == "flow.panel_mismatch" and log.key(f) not in now:
                log.items.remove(f)
                log.acknowledged.pop(log.key(f), None)
        # the gates' own checks (drawn singlet gate vs density gate, viability cut above the negative peak, typed
        # cut from another scale); a re-gate that no longer trips a check resolves its finding
        gate_now = fs.gate_findings() if hasattr(fs, "gate_findings") else []
        codes = {"flow.scatter_gate_differs", "flow.cells_gate_adds_debris", "flow.live_cut_includes_dim",
                 "flow.live_cut_inside_peak",
                 "flow.per_sample_thresholds", "flow.threshold_scale_suspect"}
        keys_now = {log.key(f) for f in gate_now}
        for f in list(log.items):
            if f.code in codes and log.key(f) not in keys_now:
                log.items.remove(f)
                log.acknowledged.pop(log.key(f), None)
        log.extend(gate_now)
        dead = {(f.samples[0], f.evidence.get("channel")) for f in log.items if f.code == "flow.dead_channel"}
        for name, g in fs.gates.items():
            for s, cuts in g.get("cut_density", {}).items():
                for ch, dens in cuts.items():
                    if dens is not None and dens > CUT_DENSITY_WARN:
                        th = g["thresholds"].get(s, {}).get(ch)
                        log.add(Finding(
                            "flow.threshold_in_dense_region", "warn",
                            f"{s}: the {name} gate cuts {ch} at {th}, where the density of "
                            f"{g['parent']} is {100 * dens:.0f}% of its peak. A threshold there splits "
                            "a population rather than separating two; check channel_summary for a valley.",
                            [s], {"population": name, "channel": ch, "threshold": th,
                                  "relative_density": dens}))
            for c in g.get("copied_cut") or []:
                log.add(Finding(
                    "flow.cut_copied_across_parents", "warn", f"{name}: {c['text']}", list(c["one_peak"]),
                    {"population": name, "channel": c["channel"], "threshold": c["threshold"],
                     "from_gate": c["from_gate"]}))
            for r in g.get("rules", []):
                for s in g.get("thresholds", {}):
                    if (s, r["channel"]) in dead:
                        log.add(Finding(
                            "flow.gate_on_dead_channel", "block",
                            f"{s}: the {name} gate uses {r['channel']}, which has no signal in this "
                            f"file, so {name} and everything computed from it is invalid for {s}.",
                            [s], {"population": name, "channel": r["channel"]}))
        sizes = {}
        for name in fs.gates:
            sizes[name] = {s: int(fs.pops[s][name].sum()) for s in fs.samples if name in fs.pops[s]}
        for name, per in sizes.items():
            empty = [s for s, n in per.items() if n == 0]
            if empty and len(empty) < len(per):
                log.add(Finding("flow.population_empty_in_some", "info",
                                f"{name} has no events in {empty} but is present in the other samples.",
                                empty, {"population": name}))
        for mname, m in ws.metric_results.items():
            bad = [s for s, v in m["samples"].items() if v["value"] is None or v["value"] != v["value"]]
            if bad:
                log.add(Finding("flow.metric_undefined", "warn",
                                f"metric {mname} could not be computed for {bad} (empty denominator).",
                                bad, {"metric": mname}))
        if ws.assignment_info:
            ov = {s: n for s, n in ws.assignment_info["overlapping_events"].items() if n}
            if ov:
                log.add(Finding("flow.overlapping_assignment", "warn",
                                f"final populations overlap ({ov} events in more than one); each such "
                                "event was given the first listed population.", list(ov), {"events": ov}))
    for plate in ws.plates.values():
        log.extend(plate.findings)
    for sess in ws.assays.values():
        if hasattr(sess, "verify"):
            log.extend(sess.verify(ws))
    for hook in VERIFY_HOOKS:
        log.extend(hook(ws))
    _merge_duplicate_findings(log)
    return log


FILE_RE = re.compile(r"[\w.\-]+\.(?:fcs|csv|tsv|h5ad|h5|mtx|tif|tiff|png|jpe?g|xlsx|txt)\b", re.I)


def intake_check(ws):
    """Files the experiment sheet names that are not in the data directory (an FMO control,
    a plate map): the analysis would silently go ahead without them."""
    have = {Path(f).name.lower() for f in ws.file_names()}
    text = ws.sheet_text or ""
    # '*.ome.tif' or '.ome.tif' describes a file type, not a file
    named = {m.group(0) for m in FILE_RE.finditer(text)
             if not m.group(0).startswith(".") and text[max(0, m.start() - 1):m.start()] not in ("*", "{")}
    outputs = {o.lower() for o in ws.outputs}
    missing = sorted(n for n in named if n.lower() not in have and n.lower() not in outputs
                     and not _looks_like_output(n, ws.sheet_text))
    if not missing:
        return []
    return [Finding("intake.missing_file", "warn",
                    f"The experiment sheet names {missing}, which are not among the uploaded files. If "
                    "they are controls or plate maps the analysis needs, ask for them; otherwise say in "
                    "the report what was done without them.", [], {"files": missing})]


def _looks_like_output(name, sheet):
    """'Write `summary.csv` with columns ...': a file the sheet asks for, not one it provides."""
    words = ("write", "save", "output", "return", "produce", "report", "with columns", "export")
    for sentence in re.split(r"(?<=[.!?])\s+|\n\s*\n", sheet):
        if name in sentence and any(w in sentence.lower() for w in words):
            return True
    return False


VERIFY_HOOKS.append(intake_check)

# files whose assay loader runs its own duplicate check on the data (flow: events; images: pixels), so the byte check
# below leaves them to it
ASSAY_CHECKED_SUFFIXES = {".fcs"}
TEXT_DOC_SUFFIXES = {".md", ".txt", ".yaml", ".yml"}


def duplicate_files(ws):
    """Byte-identical data files under different names (same size and sha256), for every file type: a copy saved under
    a second name counts twice as a sample, plate or image. FCS files are left to flow's own event check
    (flow.duplicate_file), and the experiment sheet and other text documents are not data."""
    import hashlib
    by_size: dict[int, list[Path]] = {}
    for name in ws.file_names():
        p = ws.data_dir / name
        if p.suffix.lower() in ASSAY_CHECKED_SUFFIXES | TEXT_DOC_SUFFIXES:
            continue
        try:
            by_size.setdefault(p.stat().st_size, []).append(p)
        except OSError:
            continue
    groups: dict[str, list[str]] = {}
    cache = ws.__dict__.setdefault("_sha_cache", {})      # verify runs this often: hash each file once
    for size, ps in by_size.items():
        if len(ps) < 2 or size == 0:
            continue
        for p in ps:
            st = p.stat()
            key = (str(p), st.st_size, st.st_mtime_ns)
            if key not in cache:
                h = hashlib.sha256()
                with open(p, "rb") as fh:
                    for chunk in iter(lambda: fh.read(1 << 20), b""):
                        h.update(chunk)
                cache[key] = h.hexdigest()
            groups.setdefault(cache[key], []).append(str(p.relative_to(ws.data_dir)))
    return [Finding("intake.duplicate_file", "warn",
                    f"{', '.join(names)} are byte-identical (same checksum): one file saved under {len(names)} names, "
                    "so they cannot count as separate samples, plates or images. Use one of them (exclude the "
                    "others) and say so in the report.", names, {"sha256": sha})
            for sha, names in groups.items() if len(names) > 1]


VERIFY_HOOKS.append(duplicate_files)

ASSAY_DUPLICATE_CODES = ("duplicate_file", "duplicate_image", "duplicate_stack", "duplicate_sample")


def _merge_duplicate_findings(log):
    """An assay's own duplicate finding (pixels, events, counts) on the same files supersedes the byte check's:
    one finding per problem, so one acknowledgment (carried over when the byte check's was acknowledged)."""
    assay = [f for f in log.items if not f.code.startswith("intake.") and f.code.split(".")[-1] in ASSAY_DUPLICATE_CODES]
    for f in [g for g in log.items if g.code == "intake.duplicate_file"]:
        stems = {Path(s).stem for s in f.samples}
        cover = next((a for a in assay if stems <= {Path(str(s)).stem for s in a.samples}), None)
        if cover is not None:
            how = log.acknowledged.pop(log.key(f), None)
            if how and log.key(cover) not in log.acknowledged:
                log.acknowledged[log.key(cover)] = how
            log.items.remove(f)


def preflight(ws):
    """The data checks the harness runs before the model's first step, so finding a data problem does not depend on
    the model remembering to look: byte-identical data files, files the sheet names that are missing, and for FCS files
    the flow file QC (duplicate events, dead or background-only channels, stain names, channel data or acquisition
    settings that differ between files, too few events, saturation). The findings go into ws.findings (the same keys
    as when the tools raise them later, so one acknowledgment covers both); returns them."""
    found = []
    try:
        found += duplicate_files(ws)
    except Exception:  # noqa: BLE001 - a check that cannot read a file must not stop the analysis
        pass
    found += intake_check(ws)
    fcs = [n for n in ws.file_names() if n.lower().endswith(".fcs")]
    if fcs:
        from .assays.flow import FlowSession
        try:
            fs = FlowSession(ws.store)
            fs.load([ws.data_dir / n for n in fcs])
            found += fs.file_qc()
        except Exception:  # noqa: BLE001 - unreadable files are reported by flow_load when the model loads them
            pass
    try:        # copied rows, columns, wells or image regions, impossible means, substituted non-detects (forensics.py)
        from .forensics import scan_ws
        found += scan_ws(ws)
    except Exception:  # noqa: BLE001 - a screen that fails must not stop the analysis
        pass
    ws.findings.extend(found)
    _merge_duplicate_findings(ws.findings)
    return [f for f in found if f in ws.findings.items]


# info-level findings that must still be acknowledged before finish (custom_step.py: results of custom code)
MUST_ACKNOWLEDGE = {"custom.not_validated"}


def readiness(ws):
    """What still blocks `finish`: open findings that need acknowledging."""
    log = ws.findings
    open_items = log.open_items("warn")
    open_items += [f for f in log.items if f.code in MUST_ACKNOWLEDGE and f.severity == "info"
                   and log.key(f) not in log.acknowledged]
    reruns = getattr(ws, "reruns", None) or {}

    def item(f):
        d = {"key": log.key(f), "severity": f.severity, "message": f.message}
        r = reruns.get(d["key"])
        if r and not r["done"] and r.get("optional"):     # removes data on a heuristic: suggested, never forced
            d["action"] = (f"suggested after checking the flagged items: {r['tool']}("
                           f"{', '.join(f'{k}={v!r}' for k, v in r['suggested'].items())}); or acknowledge with the "
                           "reason they are kept")
        elif r and not r["done"]:          # a concrete fix: do it rather than acknowledge (tools._track_reruns)
            d["action"] = (f"re-run {r['tool']} with {r['rerun_args']} instead of acknowledging: "
                           f"{r['tool']}({', '.join(f'{k}={v!r}' for k, v in r['suggested'].items())})")
        return d
    return {
        "ready": not open_items,
        "open_findings": [item(f) for f in open_items],
        "acknowledged": log.acknowledged,
        "excluded_samples": ws.excluded,
    }
