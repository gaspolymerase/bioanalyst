"""Flow cytometry: load FCS files, describe channels, gate, count, export.

The agent proposes the gating hierarchy from the panel; this module does every
computation. A gate is a named population defined inside a parent population
by one or more threshold rules on single channels (ANDed). Thresholds are
either numbers the agent chose after reading the channel summary, or "auto":
the deepest density valley inside a search range, found separately in each
sample. Every operation is recorded, so the whole analysis can be replayed
from recipe.json on new files without the model.

Values are on the scale stored in the file unless a transform was set for the
channel (asinh with a cofactor, or log10), in which case every value the
module reports or accepts for that channel is on the transformed scale.

Compensation (compensate) replaces the fluorescence values by the stored values times the inverse of the
spillover matrix (read from the file's $SPILLOVER / SPILL / $COMP keyword, or given), before any gate.
Besides threshold gates there are 2-D gates (gate_2d): a polygon, rectangle or ellipse on two channels,
on their current (transformed) scale, the same shape for every sample or one per sample.
"""

import hashlib
import json
import re
from collections import OrderedDict
from pathlib import Path

import flowio
import numpy as np
import pandas as pd
from sklearn.mixture import GaussianMixture

from ..artifacts import ArtifactStore, clean_id_part
from ..findings import Finding
from . import density

ROOT = "root"
OPS = {">": ">", "+": ">", "pos": ">", ">=": ">", "<": "<=", "<=": "<=", "-": "<=", "neg": "<="}


class FlowError(ValueError):
    """A request the module cannot carry out; the message says why."""


class FlowSample:
    def __init__(self, path):
        self.path = Path(path)
        self.name = self.path.stem
        f = flowio.FlowData(str(self.path))
        self.pnn = list(f.pnn_labels)
        self.pns = [s or "" for s in f.pns_labels]
        self.pnr = list(f.pnr_values) if f.pnr_values else [None] * len(self.pnn)
        self.events = np.reshape(np.asarray(f.events, dtype=np.float64), (-1, f.channel_count))
        self.text = dict(f.text)
        self.sha = hashlib.sha256(np.ascontiguousarray(self.events).tobytes()).hexdigest()
        self.file_sha = hashlib.sha256(self.path.read_bytes()).hexdigest()
        self.raw_events = self.events          # as stored; compensate() replaces .events with a compensated copy
        self.spillover = parse_spillover(self.text)

    @property
    def n(self):
        return len(self.events)


class FlowSession:
    def __init__(self, store: ArtifactStore):
        self.store = store
        self.samples: "OrderedDict[str, FlowSample]" = OrderedDict()
        self.panel: dict[str, str] = {}          # PnN -> stain, as declared by the experiment sheet
        self.transforms: dict[str, dict] = {}    # PnN -> {"kind", "cofactor"}
        self.pops: dict[str, dict[str, np.ndarray]] = {}
        self.gates: "OrderedDict[str, dict]" = OrderedDict()
        self.metrics: "OrderedDict[str, dict]" = OrderedDict()
        self.ops: list[dict] = []
        self.compensation: dict[str, dict] = {}  # sample -> {"channels", "values", "source"} once compensated

    # ------------------------------------------------------------------ io
    def load(self, paths):
        for p in sorted(map(Path, paths)):
            s = FlowSample(p)
            if s.name in self.samples:
                raise FlowError(f"two files are named {s.name}")
            self.samples[s.name] = s
            self.pops[s.name] = {ROOT: np.ones(s.n, dtype=bool)}
        if not self.samples:
            raise FlowError("no FCS files")
        self._record("load", files=[str(p) for p in paths])
        return self.describe_files()

    def _record(self, op, **kw):
        if op != "load":
            self.ops.append({"op": op, **kw})

    @property
    def channels(self):
        first = next(iter(self.samples.values()))
        return first.pnn

    def describe_files(self):
        rows = []
        for s in self.samples.values():
            rows.append({"sample": s.name, "file": s.path.name, "events": s.n,
                         "channels": [f"{n} ({st})" if st else n for n, st in zip(s.pnn, s.pns)],
                         "cytometer": s.text.get("cyt", "")})
            if s.spillover:
                rows[-1]["spillover"] = (f"{s.spillover['keyword']} matrix over {', '.join(s.spillover['channels'])}"
                                         + (" (applied)" if s.name in self.compensation else
                                            " (not applied yet: flow_compensate)"))
        return rows

    def channel_index(self, name) -> int:
        """Resolve a channel by detector name, stain name or a unique part of either."""
        chans = self.channels
        key = str(name).strip().lower()
        # the tools print channels as 'FL3-H (PI)'; accept that form back
        m = re.match(r"^(\S+)\s*\(.*\)$", key)
        if m and any(n.lower() == m.group(1) for n in self.channels):
            key = m.group(1)
        for i, n in enumerate(chans):
            if n.lower() == key:
                return i
        for pnn, stain in self.panel.items():
            if stain.lower() == key and pnn in chans:
                return chans.index(pnn)
        first = next(iter(self.samples.values()))
        hits = {i for i, (n, st) in enumerate(zip(first.pnn, first.pns))
                if key in n.lower() or (st and key in st.lower())}
        hits |= {chans.index(p) for p, st in self.panel.items() if key in st.lower() and p in chans}
        if len(hits) == 1:
            return hits.pop()
        if not hits:
            raise FlowError(f"no channel matches {name!r}; channels are {self.channel_labels()}")
        raise FlowError(f"{name!r} matches several channels: {[chans[i] for i in sorted(hits)]}")

    def channel_labels(self):
        return [f"{p} ({self.panel.get(p, '')})" if self.panel.get(p) else p for p in self.channels]

    def _values(self, sample, idx, pop=ROOT):
        s = self.samples[sample]
        x = s.events[self.pops[sample][pop], idx]
        t = self.transforms.get(s.pnn[idx])
        if t:
            if t["kind"] == "asinh":
                x = np.arcsinh(x / t["cofactor"])
            elif t["kind"] == "log10":
                x = np.log10(np.clip(x, 1, None))
        return x

    def _samples(self, samples):
        if not samples:
            return list(self.samples)
        bad = [s for s in samples if s not in self.samples]
        if bad:
            raise FlowError(f"unknown samples {bad}; samples are {list(self.samples)}")
        return list(samples)

    def _where_defined(self, pops, samples):
        """Samples to operate on: the ones asked for (all must have the populations), or, when
        none were named, every sample where all the populations exist (samples gated
        separately or left out on purpose are skipped and reported, not an error)."""
        if samples:
            samples = self._samples(samples)
            for p in pops:
                self._need_pop(p, samples)
            return samples, []
        ok = [s for s in self.samples if all(p in self.pops[s] for p in pops)]
        if not ok:
            for p in pops:
                self._need_pop(p, list(self.samples))
        return ok, [s for s in self.samples if s not in ok]

    def _need_pop(self, pop, samples):
        missing = [s for s in samples if pop not in self.pops[s]]
        if missing:
            known = sorted(set().union(*[set(p) for p in self.pops.values()]))
            raise FlowError(f"population {pop!r} is not defined in {missing}; defined: {known}")

    # --------------------------------------------------------------- panel
    def declare_panel(self, panel: dict):
        """Record which stain the experiment sheet says is on each detector, and
        compare it with the stain names written in each file."""
        clean = {}
        for ch, stain in panel.items():
            first = next(iter(self.samples.values()))
            if ch not in first.pnn:
                raise FlowError(f"panel key {ch!r} is not a detector name; detectors are {first.pnn}")
            clean[ch] = str(stain)
        self.panel = clean
        self._record("declare_panel", panel=clean)
        return self.panel_check()

    def panel_check(self):
        """Findings for files whose stain names contradict the declared panel. A detector where every file (2 or more)
        carries the same name and only the sheet calls it otherwise ('GZB-SA' for 'Granzyme B') is a naming difference
        between the sheet and the acquisition template, not a file problem: one info finding (flow.panel_naming), not a
        warning per file to acknowledge (the planted set's clean task 2 got four)."""
        out = []
        comparable = self._comparable()
        naming = []
        for pnn, stain in self.panel.items():
            if len(comparable) < 2 or pnn not in self.channels:
                continue
            i = self.channels.index(pnn)
            toks = {_stain_tokens(self.samples[n].pns[i]) for n in comparable}
            common = self.samples[comparable[0]].pns[i]
            if len(toks) == 1 and common and _stain_tokens(common) and _norm(common) != _norm(stain) and not (
                    _norm(stain) in _norm(common) or _norm(common) in _norm(stain)):
                naming.append({"detector": pnn, "sheet": stain, "files": common})
        if naming:
            out.append(Finding(
                "flow.panel_naming", "info",
                "every file names " + "; ".join(f"{d['detector']} '{d['files']}' where the sheet says '{d['sheet']}'"
                                                for d in naming)
                + ". The files agree with each other, so this is how the acquisition template names the stain; gate by "
                "detector as the sheet's panel says.", [], {"differences": naming}))
        skip = {d["detector"] for d in naming}
        for s in self.samples.values():
            diffs = []
            for pnn, stain in self.panel.items():
                if pnn in skip:
                    continue
                i = s.pnn.index(pnn)
                file_stain = s.pns[i]
                if file_stain and _norm(file_stain) != _norm(stain) and not (
                        _norm(stain) in _norm(file_stain) or _norm(file_stain) in _norm(stain)):
                    diffs.append({"detector": pnn, "sheet": stain, "file": file_stain})
            if diffs:
                out.append(Finding(
                    "flow.panel_mismatch", "warn",
                    f"{s.name}: the stain names in the file disagree with the experiment sheet "
                    f"on {len(diffs)} detector(s). Gate this file by detector exactly like the other files, as "
                    "the sheet's panel says, and say so in the report; re-map its detectors only if the scientist "
                    "confirms its staining differed (ask_user), or exclude it. Do not swap detectors for one file "
                    "on the strength of its metadata alone.",
                    [s.name], {"differences": diffs}))
        return out

    def set_transform(self, channel, kind="asinh", cofactor=150.0):
        i = self.channel_index(channel)
        pnn = self.channels[i]
        if kind in (None, "none", "linear"):
            self.transforms.pop(pnn, None)
        elif kind in ("asinh", "log10"):
            self.transforms[pnn] = {"kind": kind, "cofactor": float(cofactor)}
        else:
            raise FlowError("transform kind must be none, asinh or log10")
        self._record("set_transform", channel=pnn, kind=kind, cofactor=cofactor)
        return {"channel": pnn, "transform": self.transforms.get(pnn, {"kind": "none"})}

    # -------------------------------------------------------- compensation
    def _matrix_channel(self, smp, name):
        """Detector index of a spillover-matrix channel name (PnN, else the stain name, else channel_index)."""
        key = str(name).strip()
        for i, n in enumerate(smp.pnn):
            if n == key:
                return i
        for i, n in enumerate(smp.pnn):
            if n.lower() == key.lower() or (smp.pns[i] and smp.pns[i].lower() == key.lower()):
                return i
        return self.channel_index(key)

    def compensate(self, matrix="file", samples=None):
        """Apply the inverse of a spillover matrix to the fluorescence channels (scatter untouched).

        matrix: "file" (each file's own $SPILLOVER / SPILL / $COMP keyword) or
        {"channels": [...], "values": [[...], ...]} with values[i][j] = fraction of channel i's dye
        detected in channel j (rows = dye, columns = detector; diagonal 1). Compensated = stored @ inv(S).
        Always starts from the stored values, so calling it again replaces the previous compensation.
        """
        if any(n != ROOT for n in self.gates):
            raise FlowError("compensate before gating: populations already gated would keep their uncompensated "
                            f"events ({list(self.gates)}). Remove them (flow_remove), compensate, then gate again.")
        samples = self._samples(samples)
        if matrix in (None, "", "file"):
            given = None
        elif isinstance(matrix, dict) and "channels" in matrix and "values" in matrix:
            given = {"channels": [str(c) for c in matrix["channels"]], "values": matrix["values"], "keyword": None}
        else:
            raise FlowError('matrix must be "file" or {"channels": [...], "values": [[...], ...]}')
        staged, missing = {}, []
        for s in samples:
            smp = self.samples[s]
            m = given or smp.spillover
            if m is None:
                missing.append(s)
                continue
            S = np.asarray(m["values"], dtype=float)
            k = len(m["channels"])
            if S.shape != (k, k):
                raise FlowError(f"{s}: the spillover matrix has {k} channels but its values are {S.shape}")
            if np.allclose(np.diag(S), 100, atol=1):       # written in percent
                S = S / 100.0
            if not np.allclose(np.diag(S), 1, atol=0.05):
                raise FlowError(f"{s}: the spillover matrix diagonal should be 1 (or 100%), got {np.diag(S).round(3).tolist()}")
            idx = [self._matrix_channel(smp, c) for c in m["channels"]]
            if len(set(idx)) != len(idx):
                raise FlowError(f"{s}: two matrix channels name the same detector: {m['channels']}")
            scat = [smp.pnn[i] for i in idx if _is_scatter(smp.pnn[i])]
            if scat:
                raise FlowError(f"{s}: the spillover matrix includes scatter/time channels {scat}; only fluorescence "
                                "channels are compensated")
            if np.linalg.cond(S) > 1e8:
                raise FlowError(f"{s}: the spillover matrix is singular and cannot be inverted")
            ev = smp.raw_events.copy()
            ev[:, idx] = smp.raw_events[:, idx] @ np.linalg.inv(S)
            staged[s] = (ev, {"channels": [smp.pnn[i] for i in idx], "values": S.round(6).tolist(),
                              "source": "given" if given else f"file keyword {m.get('keyword') or 'spillover'}"})
        if missing:
            raise FlowError(f"no spillover matrix in the FCS keywords of {missing}. Give the matrix explicitly "
                            "({\"channels\": [...], \"values\": [[...]]}, from the experiment sheet or the "
                            "acquisition software), or compensate only the samples that carry one (samples=[...]).")
        out = {}
        for s, (ev, rec) in staged.items():
            self.samples[s].events = ev
            self.compensation[s] = rec
            df = pd.DataFrame(rec["values"], index=rec["channels"], columns=rec["channels"])
            df.index.name = "dye_in"
            aid = self.store.table(f"flow/compensation/{clean_id_part(s)}", df.reset_index(),
                                   f"spillover matrix applied to {s} ({rec['source']}; rows: dye, columns: detector)",
                                   {"tool": "compensate", "source": rec["source"]})
            out[s] = {"channels": rec["channels"], "source": rec["source"], "matrix_id": aid}
        self._record("compensate", matrix=matrix if given else "file", samples=samples)
        return {"compensated": out,
                "note": "fluorescence values are now compensated; scatter channels are unchanged. Set transforms "
                        "and gate after this."}

    def _gated_channels(self):
        chans = set()
        for g in self.gates.values():
            chans |= {r["channel"] for r in g.get("rules", [])}
            if g.get("kind") == "2d":
                chans |= {g["x"], g["y"]}
        return chans

    def _uncompensated(self, samples, channels):
        """Samples (of `samples`) whose file has a spillover matrix covering one of `channels` but were not
        compensated."""
        out = []
        for s in samples:
            m = self.samples[s].spillover
            if m is None or s in self.compensation or len(m["channels"]) < 2:
                continue
            if set(m["channels"]) & set(channels):
                out.append(s)
        return out

    def _compensation_note(self, samples, channels):
        unc = self._uncompensated(samples, channels)
        if not unc:
            return None
        return (f"{len(unc)} file(s) carry a spillover matrix but were not compensated ({', '.join(unc[:6])}"
                + ("..." if len(unc) > 6 else "") + "). Gates on uncompensated multi-colour data mix dyes; "
                "call flow_compensate (matrix \"file\") before gating, then redo this gate.")

    def compensation_findings(self):
        """Findings about spillover: a matrix in the files but gating on uncompensated data (warn), files whose
        matrices differ (warn), no matrix anywhere although the panel has spectrally overlapping dyes (info)."""
        out = []
        mats = {s: smp.spillover for s, smp in self.samples.items()}
        have = {s: m for s, m in mats.items() if m}
        if have:
            groups: dict = {}
            for s, m in mats.items():
                sig = None if m is None else (tuple(m["channels"]), tuple(np.round(np.asarray(m["values"], float), 4).ravel()))
                groups.setdefault(sig, []).append(s)
            if len(groups) > 1:
                out.append(Finding(
                    "flow.spillover_differs", "warn",
                    f"the files carry {len(groups)} different spillover matrices"
                    + (" (some files have none)" if None in groups else "") + ". Each file was acquired with its "
                    "own compensation settings, so the same gate may not mean the same thing in every file; check "
                    "that the matrices are meant to differ (e.g. different days), or compensate all files with one "
                    "matrix from the controls.", sorted(have),
                    {"groups": [sorted(v) for v in groups.values()]}))
            unc = self._uncompensated(list(self.samples), self._gated_channels())
            if unc:
                out.append(Finding(
                    "flow.uncompensated_gating", "warn",
                    f"{len(unc)} file(s) carry a spillover matrix but were gated without compensation, so spillover "
                    "between dyes (e.g. FITC into PE) shifts single-positive cells into the neighbouring channel. "
                    "Call flow_compensate (matrix \"file\") before gating and redo the gates, or state why the "
                    "data are already compensated.", unc, {"channels": sorted(self._gated_channels())}))
        elif not self.compensation:
            pairs = self._overlapping_dyes()
            if pairs:
                out.append(Finding(
                    "flow.no_spillover_matrix", "info",
                    "the panel has dyes whose emission spectra overlap (" + "; ".join(f"{a} / {b}" for a, b in pairs[:4])
                    + ") but no file carries a spillover matrix. If the files were not compensated on the "
                    "instrument, single-stained controls are needed to compensate them; say in the report which "
                    "it was.", [], {"pairs": pairs}))
        return out

    def _overlapping_dyes(self):
        first = next(iter(self.samples.values()))
        stains = {p: st for p, st in self.panel.items()} if self.panel else \
            {p: st for p, st in zip(first.pnn, first.pns) if st and not _is_scatter(p)}
        dyes = [(p, d, nm) for p, st in stains.items() for d, nm in [_dye(st)] if d]
        pairs = []
        for i in range(len(dyes)):
            for j in range(i + 1, len(dyes)):
                if dyes[i][0] != dyes[j][0] and abs(dyes[i][2] - dyes[j][2]) <= 70:
                    pairs.append((dyes[i][1], dyes[j][1]))
        return pairs

    # ------------------------------------------------------------------ qc
    def file_qc(self):
        """Findings about the files themselves, before any gating. Deterministic (no model choice involved): run at
        load, by the harness before the model's first step (verifier.preflight) and again at every verify."""
        out = []
        by_sha: dict[str, list[str]] = {}
        for s in self.samples.values():
            by_sha.setdefault(s.sha, []).append(s.name)
        for names in by_sha.values():
            if len(names) > 1:
                same_bytes = len({self.samples[n].file_sha for n in names}) == 1
                out.append(Finding(
                    "flow.duplicate_file", "block",
                    f"{', '.join(names)} contain exactly the same events"
                    + (" (the files are byte-identical: same checksum)" if same_bytes else "")
                    + ". They are one acquisition under two names (a file mix-up), so they cannot count as separate "
                    "samples.",
                    names, {"identical_event_hash": True, "identical_file_checksum": same_bytes,
                            "sha256": self.samples[names[0]].file_sha if same_bytes else None}))
        chans = self.channels
        dead = set()
        for s in self.samples.values():
            if s.pnn != chans:
                out.append(Finding("flow.channel_set_differs", "block",
                                   f"{s.name} has channels {s.pnn}, other files have {chans}.",
                                   [s.name], {}))
            if s.n < 1000:
                out.append(Finding("flow.few_events", "warn",
                                   f"{s.name} has only {s.n} events; percentages of small "
                                   "populations will be imprecise.", [s.name], {"events": s.n}))
            for i, pnn in enumerate(s.pnn):
                x = s.events[:, i]
                lo_frac = float((x <= x.min()).mean())
                if np.ptp(x) == 0 or lo_frac > 0.95:
                    dead.add((s.name, pnn))
                    out.append(Finding(
                        "flow.dead_channel", "block",
                        f"{s.name}: {pnn} ({s.pns[i] or 'no stain name'}) carries no signal "
                        + ("(the same value in every event)" if np.ptp(x) == 0 else
                           f"({100 * lo_frac:.0f}% of events at the minimum value)")
                        + ". Any gate on this channel would be meaningless for this file.",
                        [s.name], {"channel": pnn, "pct_at_min": round(100 * lo_frac, 1),
                                   "constant": bool(np.ptp(x) == 0)}))
                hi_frac = float((x >= x.max()).mean()) if np.ptp(x) else 0.0
                if hi_frac > 0.05:
                    out.append(Finding(
                        "flow.saturated_channel", "warn",
                        f"{s.name}: {100 * hi_frac:.1f}% of events sit at the top of {pnn}; "
                        "bright events are clipped.", [s.name],
                        {"channel": pnn, "pct_at_max": round(100 * hi_frac, 1)}))
        out.extend(self._outlier_files())
        out.extend(self._scale_check())
        q = self._quantile_table()
        out.extend(self._background_check(q, dead))
        out.extend(self._swap_check(q, dead))
        out.extend(self._label_check())
        out.extend(self._keyword_check())
        return out

    # cross-file checks: one file against the others (files with the common channel set only)
    QS = (0.1, 0.25, 0.5, 0.75, 0.9)

    def _comparable(self):
        chans = self.channels
        return [n for n, s in self.samples.items() if s.pnn == chans]

    def _quantile_table(self):
        """{sample: array[channel, QS]} of the stored values, for the files with the common channel set."""
        return {n: np.quantile(self.samples[n].events, self.QS, axis=0).T for n in self._comparable()}

    def _fluor_idx(self):
        return [i for i, p in enumerate(self.channels) if not _is_scatter(p)]

    def _background_check(self, q, dead):
        """A fluorescence channel that, in one file, holds only background noise centred on zero while every other
        file has signal there (a failed stain or detector that is not all zeros, so flow.dead_channel misses it): the
        whole file sits below the bulk of each other file, its median is within noise of zero, and the other files'
        median is far above its spread. Needs 3+ comparable files."""
        names = list(q)
        if len(names) < 3:
            return []
        out = []
        first = self.samples[names[0]]
        for i in self._fluor_idx():
            pnn = self.channels[i]
            for n in names:
                if (n, pnn) in dead:
                    continue
                p10, p25, p50, p75, p90 = q[n][i]
                others = np.array([q[m][i] for m in names if m != n])
                iqr = max(p75 - p25, 1e-9)
                ref = np.median(others, axis=0)
                if (p90 < others[:, 1].min() and abs(p50) <= 0.5 * iqr and ref[1] > 0
                        and ref[2] > 3 * iqr):
                    stain = self.samples[n].pns[i] or first.pns[i] or "no stain name"
                    out.append(Finding(
                        "flow.background_only", "warn",
                        f"{n}: {pnn} ({stain}) carries only background noise centred on zero (quartiles "
                        f"{[_sig(v) for v in (p25, p50, p75)]}) where the other files have signal (median quartiles "
                        f"{[_sig(v) for v in ref[1:4]]}): a failed stain or detector. A gate on this channel does "
                        "not work for this file (e.g. dead cells cannot be removed on a failed viability dye): exclude "
                        "the file from results that depend on the channel, or report them with that caveat.",
                        [n], {"channel": pnn, "quartiles": [_sig(v) for v in (p25, p50, p75)],
                              "others_median_quartiles": [_sig(v) for v in ref[1:4]]}))
        return out

    def _swap_check(self, q, dead):
        """Two fluorescence channels whose data look exchanged in one file: on each, the file is an outlier among the
        files (quartiles more than 4x the spread between the other files away, as flow.unusual_file) but matches the
        other files' partner channel (within 2x that spread, and at least 4x closer than without the swap). Names stay
        as stored, so only the data reveal it (a mis-wired detector or a mixed-up export). Measured against the spread
        between files, so populations whose size differs between samples (biology) are not taken for a swap. Needs 3+
        comparable files."""
        names = list(q)
        if len(names) < 3:
            return []
        fl = self._fluor_idx()
        out = []
        for n in names:
            others = {i: np.array([q[m][i][1:4] for m in names if m != n]) for i in fl}
            ref = {i: np.median(o, axis=0) for i, o in others.items()}
            scale = {i: max(float(np.ptp(o, axis=0).max()), 0.05 * float(np.median(o[:, 2] - o[:, 0])), 1e-9)
                     for i, o in others.items()}

            def d(i, j):          # file channel i against the other files' channel j, in units of j's between-file spread
                return float(np.max(np.abs(q[n][i][1:4] - ref[j]))) / scale[j]
            off = [i for i in fl if (n, self.channels[i]) not in dead and d(i, i) > 4]
            used = set()
            for a in off:
                for b in off:
                    if b <= a or a in used or b in used:
                        continue
                    swapped, kept = d(a, b) + d(b, a), d(a, a) + d(b, b)
                    if d(a, b) <= 2 and d(b, a) <= 2 and swapped < 0.25 * kept:
                        used |= {a, b}
                        pa, pb = self.channels[a], self.channels[b]
                        sa = self.samples[n].pns[a] or pa
                        sb = self.samples[n].pns[b] or pb
                        out.append(Finding(
                            "flow.channels_swapped", "warn",
                            f"{n}: the data on {pa} ({sa}) and {pb} ({sb}) look exchanged: in this file {pa} is "
                            f"distributed like {pb} in the other files and {pb} like {pa} (median {_sig(q[n][a][2])} "
                            f"vs {_sig(ref[a][1])} on {pa} elsewhere, {_sig(q[n][b][2])} vs {_sig(ref[b][1])} on {pb}). "
                            "A mis-wired detector or a mixed-up export: gate this file with the two channels swapped "
                            "and say so, or exclude it; never gate it like the others without a caveat.",
                            [n], {"channels": [pa, pb], "stains": [sa, sb],
                                  "median_here": [_sig(q[n][a][2]), _sig(q[n][b][2])],
                                  "median_elsewhere": [_sig(ref[a][1]), _sig(ref[b][1])]}))
        return out

    def _label_check(self):
        """Stain names ($PnS) that differ between files on the same detector, with no sheet needed: the files
        outside the majority name (every file when there is no majority) get a flow.panel_mismatch finding, the
        same code (and key) as a disagreement with the declared panel, so one acknowledgment covers both. Detectors
        in a declared panel are left to panel_check (the sheet is the reference there)."""
        names = self._comparable()
        if len(names) < 2:
            return []
        diffs: dict[str, list] = {}
        majority_name = {}
        for i, pnn in enumerate(self.channels):
            if pnn in self.panel:
                continue
            groups: list[list] = []          # [[token set, display name, members]]
            for n in names:
                st = self.samples[n].pns[i]
                tok = _stain_tokens(st) if st else frozenset()
                if not tok:
                    continue
                g = next((g for g in groups if tok <= g[0] or g[0] <= tok), None)
                if g is None:
                    groups.append([tok, st, [n]])
                else:
                    g[2].append(n)
            if len(groups) < 2:
                continue
            groups.sort(key=lambda g: -len(g[2]))
            top = groups[0] if len(groups[0][2]) > len(groups[1][2]) else None
            if top is not None:
                majority_name[pnn] = top[1]
            for g in groups:
                if g is top:
                    continue
                ref = top[1] if top is not None else " / ".join(sorted({h[1] for h in groups if h is not g}))
                for n in g[2]:
                    diffs.setdefault(n, []).append({"detector": pnn, "file": g[1], "other_files": ref})
        out = []
        for n, ds in diffs.items():
            swaps = []
            for a in ds:
                for b in ds:
                    if a["detector"] < b["detector"] and a["file"] == majority_name.get(b["detector"]) \
                            and b["file"] == majority_name.get(a["detector"]):
                        swaps.append([a["detector"], b["detector"]])
            desc = "; ".join(f"{x['detector']}: '{x['file']}' here vs '{x['other_files']}' in the other files"
                             for x in ds[:4])
            out.append(Finding(
                "flow.panel_mismatch", "warn",
                f"{n}: the stain names stored in this file disagree with the other files on {len(ds)} detector(s) "
                f"({desc}"
                + ("; ...)" if len(ds) > 4 else ")")
                + ("; the names on " + ", ".join(f"{a} and {b}" for a, b in swaps) + " look swapped" if swaps else "")
                + ". Gate this file by detector exactly like the other files, as the sheet's panel says, and say so "
                "in the report; re-map its detectors only if the scientist confirms its staining differed "
                "(ask_user), or exclude it. Do not swap detectors for one file on the strength of its metadata alone.",
                [n], {"differences": ds, "swapped": swaps, "source": "file keywords (other files)"}))
        return out

    def _keyword_check(self):
        """Acquisition keywords that differ between files: detector voltage ($PnV) or gain ($PnG), and the cytometer
        ($CYT). The same gate does not mean the same thing on files acquired with different settings."""
        names = self._comparable()
        if len(names) < 2:
            return []
        diffs = {}
        for i, pnn in enumerate(self.channels):
            for kw, what in (("v", "voltage"), ("g", "gain")):
                vals = {}
                for n in names:
                    v = self.samples[n].text.get(f"p{i + 1}{kw}")
                    try:
                        vals[n] = float(v)
                    except (TypeError, ValueError):
                        continue
                if len(vals) >= 2:
                    lo, hi = min(vals.values()), max(vals.values())
                    if hi - lo > 0.01 * max(abs(hi), abs(lo), 1e-9):
                        diffs[f"{pnn} {what}"] = vals
        cyt = {n: str(self.samples[n].text.get("cyt", "")).strip() for n in names}
        cyt = {n: v for n, v in cyt.items() if v}
        if len({_norm(v) for v in cyt.values()}) > 1:
            diffs["cytometer"] = cyt
        if not diffs:
            return []
        odd = set()
        for vals in diffs.values():
            counts: dict = {}
            for n, v in vals.items():
                counts.setdefault(v if not isinstance(v, str) else _norm(v), []).append(n)
            groups = sorted(counts.values(), key=len, reverse=True)
            odd |= {n for g in groups[1:] for n in g} if len(groups[0]) > len(groups[1]) else set(vals)
        desc = "; ".join(f"{k}: " + ", ".join(f"{n} {v}" for n, v in vals.items()) for k, vals in list(diffs.items())[:4])
        return [Finding(
            "flow.acquisition_differs", "warn",
            f"the files were acquired with different settings ({desc}"
            + ("; ...)" if len(diffs) > 4 else ")")
            + ". Intensities are not comparable between them, so one threshold for all files may not mean the same "
            "thing: check each file's channel summary before sharing a gate, and say in the report which files "
            "differ.", sorted(odd), {"differences": {k: {n: v for n, v in vals.items()} for k, vals in diffs.items()}})]

    def _scale_check(self):
        """Fluorescence channels stored on a linear scale (digital cytometers: values up to
        ~262144, negatives after compensation). Density valleys and thresholds are only meaningful
        after an asinh/logicle-type transform, so say so before any gating."""
        linear = []
        for i, pnn in enumerate(self.channels):
            if pnn in self.transforms or any(k in pnn.upper() for k in ("FSC", "SSC", "TIME")):
                continue
            x = np.concatenate([s.events[:, i] for s in self.samples.values()])
            hi, lo = np.quantile(x, 0.999), np.quantile(x, 0.001)
            if hi > 5000 and lo < 0:
                linear.append(pnn)
        if not linear:
            return []
        return [Finding("flow.linear_scale", "warn",
                        f"{len(linear)} fluorescence channel(s) are on a linear scale (compensated values "
                        "with negatives and a long bright tail). Set an asinh transform on them "
                        "(flow_set_transform, kind asinh, cofactor about 150 for flow cytometry) before "
                        "reading densities or choosing thresholds; on the linear scale positive and "
                        "negative populations are not separated.", [],
                        {"channels": linear})]

    def _outlier_files(self):
        """Files whose per-channel distribution is unlike the others' (robust z of medians)."""
        if len(self.samples) < 3:
            return []
        out = []
        names = list(self.samples)
        for i, pnn in enumerate(self.channels):
            q = np.array([[np.quantile(self.samples[n].events[:, i], p) for p in (0.25, 0.5, 0.75)]
                          for n in names])
            for k, n in enumerate(names):
                others = np.delete(q, k, axis=0)
                spread = np.ptp(others, axis=0).max() + 1e-9
                gap = np.abs(q[k] - np.median(others, axis=0)).max()
                scale = max(spread, 0.05 * (np.quantile(q, 0.99) - np.quantile(q, 0.01) + 1e-9))
                if gap > 4 * scale and gap > 0.15 * (np.max(q) - np.min(q) + 1e-9):
                    out.append(Finding(
                        "flow.unusual_file", "info",
                        f"{n}: {pnn} is distributed unlike the other files (quartiles "
                        f"{np.round(q[k], 1).tolist()} vs median of others "
                        f"{np.round(np.median(others, axis=0), 1).tolist()}). This can be biology; "
                        "it can also mean a swapped channel or a different stain.",
                        [n], {"channel": pnn}))
        return out

    # ------------------------------------------------------------ describe
    def channel_summary(self, channel, parent=ROOT, samples=None, plot=True):
        i = self.channel_index(channel)
        samples = self._samples(samples)
        self._need_pop(parent, samples)
        pnn = self.channels[i]
        res = {"channel": self.channel_labels()[i], "parent": parent,
               "scale": self.transforms.get(pnn, {"kind": "as stored"}), "samples": {}}
        for s in samples:
            res["samples"][s] = density.describe(self._values(s, i, parent))
        if plot:
            res["figure"] = self._hist_figure(i, parent, samples)
        return res

    def _hist_figure(self, i, parent, samples):
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
        fig, ax = plt.subplots(figsize=(6, 3))
        for s in samples:
            v = self._values(s, i, parent)
            if len(v):
                ax.hist(v, bins=128, histtype="step", density=True, label=s)
        g = self.gates
        for name, rec in g.items():
            for r in rec["rules"]:
                if r["channel"] == self.channels[i]:
                    for s in samples:
                        th = rec["thresholds"].get(s, {}).get(r["channel"])
                        if th is not None:
                            ax.axvline(th, lw=0.6, ls=":", color="grey")
        ax.set_xlabel(self.channel_labels()[i])
        ax.set_title(f"{self.channel_labels()[i]} in {parent}")
        ax.legend(fontsize=6)
        fid = self.store.figure(f"flow/fig/hist/{clean_id_part(self.channels[i])}/{clean_id_part(parent)}",
                                fig, label=f"{self.channel_labels()[i]} histogram in {parent}")
        plt.close(fig)
        return fid

    def scatter_figure(self, x, y, parent=ROOT, samples=None):
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
        ix, iy = self.channel_index(x), self.channel_index(y)
        samples = self._samples(samples)
        fig, axes = plt.subplots(1, len(samples), figsize=(3 * len(samples), 3), squeeze=False)
        for ax, s in zip(axes[0], samples):
            ax.hexbin(self._values(s, ix, parent), self._values(s, iy, parent), gridsize=60,
                      bins="log", mincnt=1)
            ax.set_title(s, fontsize=8)
            ax.set_xlabel(self.channel_labels()[ix], fontsize=7)
            ax.set_ylabel(self.channel_labels()[iy], fontsize=7)
        fid = self.store.figure(
            f"flow/fig/scatter/{clean_id_part(self.channels[ix])}_vs_{clean_id_part(self.channels[iy])}/"
            f"{clean_id_part(parent)}", fig, label=f"{x} vs {y} in {parent}")
        plt.close(fig)
        return fid

    # --------------------------------------------------------------- gates
    def gate(self, name, parent, rules, samples=None, if_no_valley="skip"):
        """Define population `name` inside `parent` by ANDed threshold rules.

        rules: [{"channel": "CD45.1", "op": ">", "threshold": 400}] where threshold is
        a number, a {sample: number} map, "auto" (optionally with "range": [lo, hi]), or "control": one cut-off
        from a control tube applied to every sample, {"threshold": "control", "control": "FMO APC", "k": 3}
        (mean + k SD of the control's events in control_parent, default the gate's parent) or with
        "percentile": 99.5 instead of k.
        if_no_valley: "skip" (an 'auto' rule with no valley in a sample leaves the population undefined there and
        reports it) or "error" (no gate at all).
        """
        if if_no_valley not in ("skip", "error"):
            raise FlowError("if_no_valley is skip or error")
        name = str(name)
        if name == ROOT or not name:
            raise FlowError("choose another population name")
        if name in self.gates and self.gates[name]["parent"] != parent:
            raise FlowError(f"population {name!r} already exists with parent "
                            f"{self.gates[name]['parent']!r}; use a new name or redo that gate")
        if not rules:
            raise FlowError("a gate needs at least one rule")
        samples, undefined = self._where_defined([parent], samples)   # unnamed: the tubes where parent exists
        norm_rules = []
        for r in rules:
            if "channel" not in r:
                raise FlowError(f"rule {r} has no channel")
            raw_op = str(r.get("op", ">")).strip()
            op = OPS.get(raw_op) or OPS.get(raw_op[:2]) or OPS.get(raw_op[:1])   # '>>' and '> ' read as '>'
            if op is None:
                raise FlowError(f"rule op must be '>' or '<', got {r.get('op')!r}")
            i = self.channel_index(r["channel"])
            th = r.get("threshold", "auto")
            nr = {"channel": self.channels[i], "idx": i, "op": op, "threshold": th, "range": r.get("range")}
            ctrl = self._control_spec(r, parent)
            if ctrl:
                nr["control_cut"] = self._control_cut(i, ctrl)
                nr["threshold"] = nr["control_cut"]["value"]
            norm_rules.append(nr)

        thresholds, cut_density, problems, skipped = {}, {}, [], {}
        new_masks = {}
        for s in samples:
            parent_mask = self.pops[s][parent]
            mask = parent_mask.copy()
            thresholds[s], cut_density[s] = {}, {}
            for r in norm_rules:
                v_parent = self._values(s, r["idx"], parent)
                th = r["threshold"]
                if isinstance(th, dict):
                    if s not in th:
                        raise FlowError(f"threshold map for {r['channel']} has no value for {s}")
                    th = th[s]
                if th == "auto":
                    lo, hi = (r["range"] or [None, None])
                    best = density.best_valley(v_parent, lo, hi)
                    if best is None:
                        msg = (f"no density valley on {r['channel']} in {parent}"
                               + (f" within {r['range']}" if r["range"] else ""))
                        if if_no_valley == "skip":
                            skipped.setdefault(s, []).append(msg)
                        else:
                            problems.append(f"{s}: {msg}")
                        continue
                    th = best["at"]
                th = float(th)
                full = self._values(s, r["idx"], ROOT)
                lo_v, hi_v = float(np.min(full)), float(np.max(full))
                if th > hi_v or th < lo_v:
                    t = self.transforms.get(r["channel"])
                    scale = f"{t['kind']} scale" if t else "the stored scale"
                    problems.append(
                        f"{s}: threshold {th:g} on {r['channel']} is outside its range on {scale} "
                        f"({lo_v:.3g} to {hi_v:.3g}); was it read from a different scale?")
                    continue
                mask &= (full > th) if r["op"] == ">" else (full <= th)
                thresholds[s][r["channel"]] = round(th, 2)
                cut_density[s][r["channel"]] = round(density.density_at(v_parent, th) or 0.0, 3)
            new_masks[s] = mask
        if skipped and len(skipped) == len(samples) and not problems:
            problems = [f"{s}: {'; '.join(m)}" for s, m in skipped.items()]
        if problems:
            raise FlowError("gate not created: " + "; ".join(problems) +
                            ". Thresholds must be on the channel's current scale (channel_summary "
                            "shows it); for 'auto', give a number instead (see the right-tail "
                            "fall-off points) or widen the range.")
        asked = samples
        samples = [s for s in samples if s not in skipped]
        for s in samples:
            self.pops[s][name] = new_masks[s]
        for s in skipped:                 # a re-gate must not leave an old mask behind in a tube it now skips
            self.pops[s].pop(name, None)
            thresholds.pop(s, None)
            cut_density.pop(s, None)
        copied = self._copied_cuts(name, parent, norm_rules, samples)
        old = self.gates.get(name, {})
        self.gates[name] = {"parent": parent,
                            "rules": [{k: v for k, v in r.items() if k != "idx"} for r in norm_rules],
                            "thresholds": {**{k: v for k, v in old.get("thresholds", {}).items() if k not in skipped},
                                           **thresholds},
                            "cut_density": {**{k: v for k, v in old.get("cut_density", {}).items()
                                               if k not in skipped}, **cut_density},
                            **({"copied_cut": copied} if copied else {}),
                            **({"skipped": {s: m for s, m in skipped.items()}} if skipped else {})}
        self._record("gate", name=name, parent=parent, rules=rules, samples=asked,
                     **({"if_no_valley": if_no_valley} if if_no_valley != "skip" else {}))
        rep = self._gate_report(name, samples)
        if undefined:
            rep["parent_not_defined_in"] = undefined
        if skipped:
            rep["skipped_samples"] = {s: "; ".join(m) for s, m in skipped.items()}
            rep["skipped_note"] = (f"{name} is not defined in {len(skipped)} tube(s) without a density valley "
                                   f"({', '.join(list(skipped)[:6])}{'…' if len(skipped) > 6 else ''}): gate them "
                                   "with a number ({sample: number} threshold) or a control cut-off, or leave them "
                                   "out and say so; later steps skip them.")
        ctl = [r["control_cut"] for r in norm_rules if r.get("control_cut")]
        if ctl:
            rep["control_cut"] = ctl
            for c in ctl:
                self.store.number(f"flow/gate/{clean_id_part(name)}/{clean_id_part(c['channel'])}/control_cut",
                                  c["value"], "", f"{name} cut-off on {c['channel']} from {c['control']} "
                                  f"({c['rule']})", {"tool": "gate", **{k: v for k, v in c.items() if k != 'value'}})
        if copied:
            rep["copied_cut"] = [c["text"] for c in copied]
        notes = self._panel_notes(samples, [r["channel"] for r in norm_rules])
        if notes:
            rep["panel_notes"] = notes
        comp = self._compensation_note(samples, [r["channel"] for r in norm_rules])
        if comp:
            rep["compensation_warning"] = comp
        return rep

    def _control_spec(self, r, parent):
        """The control-tube cut-off a rule asks for, or None: {"threshold": "control", "control": tube, "k": 3 |
        "percentile": p, "control_parent": population} or "threshold": {"control": tube, ...}."""
        th = r.get("threshold")
        keys = {"control", "k", "sd", "percentile", "control_parent", "population"}
        if isinstance(th, dict) and isinstance(th.get("control"), str) and set(th) <= keys:
            src = th
        elif th == "control":
            src = r
        else:
            return None
        tube = src.get("control")
        if not tube:
            raise FlowError("a control cut-off needs the control tube: {\"threshold\": \"control\", \"control\": "
                            "\"<FMO or unstained sample>\", \"k\": 3}")
        pct = src.get("percentile")
        k = src.get("k", src.get("sd"))
        if pct is not None and k is not None:
            raise FlowError("give k (mean + k SD) or percentile for a control cut-off, not both")
        return {"control": self._sample_named(tube), "percentile": None if pct is None else float(pct),
                "k": None if pct is not None else float(3 if k is None else k),
                "population": src.get("control_parent") or src.get("population") or parent}

    def _sample_named(self, name):
        if name in self.samples:
            return name
        key = _norm(name)
        hits = [s for s in self.samples if key and key in _norm(s)]
        if len(hits) == 1:
            return hits[0]
        raise FlowError(f"no single sample matches the control {name!r}" + (f" (matches {hits})" if hits else "")
                        + f"; samples are {list(self.samples)}")

    def _control_cut(self, idx, spec):
        """mean + k SD (population SD, as numpy and FlowCal) or a percentile of channel idx in the control tube's
        population, on the channel's current scale."""
        ctrl, pop = spec["control"], spec["population"]
        if pop not in self.pops[ctrl]:
            raise FlowError(f"population {pop!r} is not defined in the control {ctrl!r}: gate the control like the "
                            "samples first (or give control_parent)")
        v = self._values(ctrl, idx, pop)
        v = v[np.isfinite(v)]
        if len(v) < 20:
            raise FlowError(f"the control {ctrl!r} has {len(v)} events in {pop}: too few for a cut-off")
        mean, sd = float(np.mean(v)), float(np.std(v))
        if spec["percentile"] is not None:
            value, rule = float(np.percentile(v, spec["percentile"])), f"{spec['percentile']:g}th percentile"
        else:
            value, rule = mean + spec["k"] * sd, f"mean + {spec['k']:g} SD"
        t = self.transforms.get(self.channels[idx])
        return {"channel": self.channels[idx], "control": ctrl, "population": pop, "rule": rule,
                "k": spec["k"], "percentile": spec["percentile"], "mean": _sig(mean, 6), "sd": _sig(sd, 6),
                "n": int(len(v)), "value": float(value),
                "scale": f"{t['kind']} (cofactor {t['cofactor']:g})" if t else "as stored"}

    def _copied_cuts(self, name, parent, norm_rules, samples):
        """A typed cut that equals another gate's cut on the same channel inside a different parent (a cut set on
        donor cells reused on host cells), where this parent's distribution has one peak in some samples: the
        events past the cut are that peak's tail, not a positive population (the HSCT benchmark's host Mac1+
        3% instead of ~0%). Each parent needs its own split; the verifier raises flow.cut_copied_across_parents."""
        out = []
        for r in norm_rules:
            th = r["threshold"]
            if isinstance(th, bool) or not isinstance(th, (int, float)):
                continue
            for other, g in self.gates.items():
                if other == name or g.get("parent") == parent:
                    continue
                if not any(r2.get("channel") == r["channel"] and r2.get("op") == r["op"]
                           and isinstance(r2.get("threshold"), (int, float)) and not isinstance(r2.get("threshold"), bool)
                           and abs(float(r2["threshold"]) - float(th)) <= 1e-9 * max(1.0, abs(float(th)))
                           for r2 in g.get("rules") or []):
                    continue
                one_peak = [s for s in samples
                            if not density.describe(self._values(s, r["idx"], parent)).get("valleys")]
                if one_peak:
                    out.append({"channel": r["channel"], "threshold": float(th), "from_gate": other,
                                "from_parent": g.get("parent"), "one_peak": one_peak,
                                "text": (f"The cut {float(th):g} on {r['channel']} is the one the {other} gate uses "
                                         f"inside {g.get('parent')}. Inside {parent} the channel has one peak in "
                                         f"{len(one_peak)} of {len(samples)} samples ({', '.join(one_peak[:6])}"
                                         f"{'…' if len(one_peak) > 6 else ''}): events past the cut are that "
                                         "peak's tail, not a positive population. Give this parent its own split "
                                         "(threshold 'auto', or a value from channel_summary inside it), or report "
                                         "the population as absent here.")})
                break
        return out

    # ------------------------------------------------------------ 2-D gates
    def gate_2d(self, name, parent, x, y, polygon=None, rectangle=None, ellipse=None, samples=None, density=None):
        """Define population `name` inside `parent` as the events inside a shape on channels x (horizontal) and
        y (vertical), on their current (transformed) scale.

        polygon: [[x, y], ...] (3+ vertices) or {sample: [[x, y], ...]} ("*" = every sample not listed)
        rectangle: [[x0, y0], [x1, y1]] (two opposite corners) or {sample: ...}
        ellipse: {"center": [x, y], "axes": [a, b] (half-lengths), "angle": degrees counter-clockwise} or {sample: ...}
        density: the densest fraction of each sample's parent events (FlowCal density2d), e.g. 0.97 or
            {"fraction": 0.97, "bins": 1024, "sigma": 10, "scale": "logicle" | "linear" | "current"}
        """
        name = str(name)
        if name == ROOT or not name:
            raise FlowError("choose another population name")
        if name in self.gates and self.gates[name]["parent"] != parent:
            raise FlowError(f"population {name!r} already exists with parent "
                            f"{self.gates[name]['parent']!r}; use a new name or redo that gate")
        given = [(k, v) for k, v in (("polygon", polygon), ("rectangle", rectangle), ("ellipse", ellipse),
                                     ("density", density)) if v is not None]
        if len(given) != 1:
            raise FlowError("give exactly one shape: polygon, rectangle, ellipse or density")
        kind, value = given[0]
        samples, undefined = self._where_defined([parent], samples)
        ix, iy = self.channel_index(x), self.channel_index(y)
        if ix == iy:
            raise FlowError("x and y must be two different channels")
        px, py = self.channels[ix], self.channels[iy]
        if kind == "density":
            rep = self._gate_density(name, parent, ix, iy, normalize_density(value), samples, value)
            if undefined:
                rep["parent_not_defined_in"] = undefined
            return rep
        per = shape_map(kind, value, samples)
        problems, masks, verts, meds = [], {}, {}, {}
        for s in samples:
            spec = per[s]
            fx, fy = self._values(s, ix, ROOT), self._values(s, iy, ROOT)
            poly = np.asarray(shape_polygon(kind, spec))
            for ax_name, col, full in ((px, 0, fx), (py, 1, fy)):
                lo, hi = float(np.min(full)), float(np.max(full))
                if poly[:, col].max() < lo or poly[:, col].min() > hi:
                    t = self.transforms.get(ax_name)
                    scale = f"{t['kind']} scale" if t else "the stored scale"
                    problems.append(f"{s}: the {kind} spans {poly[:, col].min():.3g} to {poly[:, col].max():.3g} on "
                                    f"{ax_name}, outside its range on {scale} ({lo:.3g} to {hi:.3g})")
            inside = shape_inside(kind, spec, fx, fy)
            masks[s] = self.pops[s][parent] & inside
            verts[s] = [[_sig(a), _sig(b)] for a, b in poly]
            g = masks[s]
            meds[s] = {px: _sig(float(np.median(fx[g]))), py: _sig(float(np.median(fy[g])))} if g.any() else {}
        if problems:
            raise FlowError("gate not created: " + "; ".join(problems) + ". Shapes must be on the channels' current "
                            "scale (flow_scatter_summary shows it).")
        for s, m in masks.items():
            self.pops[s][name] = m
        prev = self.gates.get(name, {})
        keep = prev.get("kind") == "2d" and prev.get("x") == px and prev.get("y") == py and prev.get("shape") == kind
        self.gates[name] = {"kind": "2d", "parent": parent, "x": px, "y": py, "shape": kind,
                            "geometry": {**(prev.get("geometry", {}) if keep else {}), **per},
                            "polygons": {**(prev.get("polygons", {}) if keep else {}), **verts},
                            "rules": [], "thresholds": {}, "cut_density": {}}
        self._record("gate_2d", name=name, parent=parent, x=px, y=py, **{kind: value}, samples=samples)
        rep = self._gate_report(name, samples)
        rep.update({"x": self.channel_labels()[ix], "y": self.channel_labels()[iy], "shape": kind})
        if undefined:
            rep["parent_not_defined_in"] = undefined
        for s in samples:
            aid = self.store.table(f"flow/{clean_id_part(s)}/{clean_id_part(name)}/polygon",
                                   pd.DataFrame(verts[s], columns=[px, py]),
                                   f"{name} gate {kind} on {px} vs {py} in {s} (vertices, gating scale)",
                                   {"tool": "gate_2d", "shape": kind, "spec": per[s]})
            rep["samples"][s]["polygon"] = verts[s] if kind == "polygon" or len(verts[s]) <= 8 else \
                f"{kind} {per[s]} ({len(verts[s])} outline points stored)"
            rep["samples"][s]["medians_inside"] = meds[s]
            rep["samples"][s]["ids"]["polygon"] = aid
        notes = self._panel_notes(samples, [px, py])
        if notes:
            rep["panel_notes"] = notes
        comp = self._compensation_note(samples, [px, py])
        if comp:
            rep["compensation_warning"] = comp
        return rep

    def _gate_density(self, name, parent, ix, iy, spec, samples, given):
        """gate_2d with density=: per sample, the densest spec['fraction'] of the parent's events on x and y."""
        px, py = self.channels[ix], self.channels[iy]
        masks, verts, meds, infos = {}, {}, {}, {}
        for s in samples:
            smp = self.samples[s]
            vx, vy = self._values(s, ix, parent), self._values(s, iy, parent)
            if len(vx) < 10:
                raise FlowError(f"gate not created: {s} has {len(vx)} events in {parent}, too few for a density gate")
            rng, scales = [], []
            for i, v in ((ix, vx), (iy, vy)):
                transformed = smp.pnn[i] in self.transforms
                if spec["scale"] == "current" or transformed:
                    rng.append((float(np.min(v)), float(np.max(v))))
                    scales.append("linear")
                else:
                    try:
                        top = float(smp.pnr[i]) if smp.pnr[i] not in (None, "") else float(np.max(v))
                    except (TypeError, ValueError):
                        top = float(np.max(v))
                    rng.append((min(0.0, float(np.min(v))), max(top, float(np.max(v)))))
                    scales.append(spec["scale"])
            m, outline, info = density_gate(vx, vy, spec["fraction"], spec["bins"], spec["sigma"], rng[0], rng[1],
                                            scales[0], scales[1])
            full = np.zeros(smp.n, dtype=bool)
            full[np.nonzero(self.pops[s][parent])[0][m]] = True
            masks[s] = full
            verts[s] = outline
            infos[s] = info
            meds[s] = {px: _sig(float(np.median(vx[m]))), py: _sig(float(np.median(vy[m])))} if m.any() else {}
        for s, m in masks.items():
            self.pops[s][name] = m
        prev = self.gates.get(name, {})
        keep = prev.get("kind") == "2d" and prev.get("x") == px and prev.get("y") == py and prev.get("shape") == "density"
        self.gates[name] = {"kind": "2d", "parent": parent, "x": px, "y": py, "shape": "density",
                            "geometry": {**(prev.get("geometry", {}) if keep else {}), **{s: spec for s in samples}},
                            "polygons": {**(prev.get("polygons", {}) if keep else {}), **verts},
                            "rules": [], "thresholds": {}, "cut_density": {}}
        self._record("gate_2d", name=name, parent=parent, x=px, y=py, density=given, samples=samples)
        rep = self._gate_report(name, samples)
        rep.update({"x": self.channel_labels()[ix], "y": self.channel_labels()[iy], "shape": "density",
                    "density": spec})
        for s in samples:
            aid = self.store.table(f"flow/{clean_id_part(s)}/{clean_id_part(name)}/polygon",
                                   pd.DataFrame(verts[s], columns=[px, py]),
                                   f"{name} density gate outline on {px} vs {py} in {s} (largest region)",
                                   {"tool": "gate_2d", "shape": "density", "spec": spec})
            rep["samples"][s]["density"] = infos[s]
            rep["samples"][s]["medians_inside"] = meds[s]
            rep["samples"][s]["ids"]["polygon"] = aid
        comp = self._compensation_note(samples, [px, py])
        if comp:
            rep["compensation_warning"] = comp
        return rep

    def scatter_summary(self, x, y, parent=ROOT, samples=None, grid=8, plot=True):
        """Two channels inside a population, per sample: a coarse grid of % of events and the density peaks
        (centre and half-maximum extent), on the current scale, for placing 2-D gates."""
        ix, iy = self.channel_index(x), self.channel_index(y)
        samples = self._samples(samples)
        self._need_pop(parent, samples)
        grid = int(min(max(grid, 4), 16))
        vals = {s: (self._values(s, ix, parent), self._values(s, iy, parent)) for s in samples}
        allx = np.concatenate([v[0] for v in vals.values()])
        ally = np.concatenate([v[1] for v in vals.values()])
        if len(allx) < 10:
            raise FlowError(f"too few events in {parent} to describe")
        (x0, x1), (y0, y1) = np.percentile(allx, [0.5, 99.5]), np.percentile(ally, [0.5, 99.5])
        xe, ye = np.linspace(x0, x1, grid + 1), np.linspace(y0, y1, grid + 1)
        res = {"x": self.channel_labels()[ix], "y": self.channel_labels()[iy], "parent": parent,
               "scale": {self.channels[ix]: self.transforms.get(self.channels[ix], {"kind": "as stored"}),
                         self.channels[iy]: self.transforms.get(self.channels[iy], {"kind": "as stored"})},
               "x_edges": [_sig(v) for v in xe], "y_edges": [_sig(v) for v in ye],
               "grid_help": "grid_pct[i][j] = % of the sample's events with y in y bin i and x in x bin j "
                            "(bins low to high; events outside the edges are not in the grid)",
               "samples": {}}
        for s, (vx, vy) in vals.items():
            h, _, _ = np.histogram2d(vy, vx, bins=[ye, xe])
            n = max(len(vx), 1)
            res["samples"][s] = {"events": int(len(vx)),
                                 "grid_pct": np.round(100 * h / n, 1).tolist(),
                                 "peaks": _peaks_2d(vx, vy, (x0, x1), (y0, y1))}
        if plot:
            res["figure"] = self.scatter_figure(self.channels[ix], self.channels[iy], parent, samples)
        return res

    def _panel_notes(self, samples, detectors):
        """Notes for gates on files whose own stain names disagree with the sheet on the gated detectors."""
        if not self.panel:
            return []
        out = []
        for sname in samples:
            smp = self.samples[sname]
            for d in detectors:
                if d not in self.panel or d not in smp.pnn:
                    continue
                file_stain = smp.pns[smp.pnn.index(d)]
                sheet = self.panel[d]
                if file_stain and _norm(file_stain) != _norm(sheet) and not (
                        _norm(sheet) in _norm(file_stain) or _norm(file_stain) in _norm(sheet)):
                    out.append(f"{sname}: its file calls {d} '{file_stain}' but the sheet says '{sheet}'. This gate "
                               f"used detector {d}, as for every other file (the sheet's panel). Keep it that way "
                               "unless the scientist confirms this file was stained differently.")
        return out

    def _gate_report(self, name, samples):
        rec = self.gates[name]
        rows = {}
        for s in samples:
            n_par = int(self.pops[s][rec["parent"]].sum())
            n = int(self.pops[s][name].sum())
            pct = 100 * n / n_par if n_par else float("nan")
            base = f"flow/{clean_id_part(s)}/{clean_id_part(name)}"
            self.store.number(base + "/count", n, "events", f"{name} events in {s}",
                              {"tool": "gate", "parent": rec["parent"]})
            self.store.number(base + "/pct_of_parent", pct, "%",
                              f"{name} as % of {rec['parent']} in {s}", {"tool": "gate"})
            self.store.number(base + "/pct_of_total", 100 * n / self.samples[s].n, "%",
                              f"{name} as % of all events in {s}", {"tool": "gate"})
            for ch, th in rec["thresholds"].get(s, {}).items():
                self.store.number(f"flow/{clean_id_part(s)}/gate/{clean_id_part(name)}/{clean_id_part(ch)}",
                                  th, "", f"{name} threshold on {ch} in {s}", {"tool": "gate"})
            rows[s] = {"events": n, "pct_of_parent": round(pct, 2),
                       "thresholds": rec["thresholds"].get(s, {}),
                       "density_at_cut": rec["cut_density"].get(s, {}),
                       "ids": {"count": base + "/count", "pct_of_parent": base + "/pct_of_parent"}}
        return {"population": name, "parent": rec["parent"], "samples": rows}

    def cluster(self, parent, channels, k, prefix=None, samples=None, seed=0):
        """Gaussian-mixture clusters inside `parent`, named <prefix>c0..c<k-1>.

        Clusters are ordered by their median on the first channel so the same
        index tends to mean the same population across samples; the agent
        should still name them from the medians before using them.
        """
        idx = [self.channel_index(c) for c in channels]
        samples = self._samples(samples)
        self._need_pop(parent, samples)
        prefix = prefix or f"{parent}.c"
        out = {}
        for s in samples:
            pm = self.pops[s][parent]
            x = np.column_stack([self._values(s, i, parent) for i in idx])
            if len(x) < 10 * k:
                raise FlowError(f"{s}: {len(x)} events in {parent} are too few for {k} clusters")
            mu, sd = x.mean(0), x.std(0) + 1e-9
            lab = GaussianMixture(k, random_state=seed, n_init=2).fit_predict((x - mu) / sd)
            order = np.argsort([np.median(x[lab == j, 0]) if (lab == j).any() else np.inf for j in range(k)])
            rank = np.empty(k, dtype=int)
            rank[order] = np.arange(k)
            lab = rank[lab]
            out[s] = []
            for j in range(k):
                name = f"{prefix}{j}"
                full = np.zeros(self.samples[s].n, dtype=bool)
                full[np.nonzero(pm)[0][lab == j]] = True
                self.pops[s][name] = full
                self.gates[name] = {"parent": parent, "rules": [], "cluster": {"channels": channels, "k": k},
                                    "thresholds": {}, "cut_density": {}}
                med = np.median(x[lab == j], axis=0) if (lab == j).any() else [np.nan] * len(idx)
                out[s].append({"population": name, "events": int((lab == j).sum()),
                               "pct_of_parent": round(100 * (lab == j).mean(), 2),
                               "medians": {self.channels[i]: round(float(m), 1) for i, m in zip(idx, med)}})
                self._gate_report(name, [s])
        self._record("cluster", parent=parent, channels=channels, k=k, prefix=prefix, samples=samples, seed=seed)
        return {"parent": parent, "clusters": out}

    def combine(self, name, include, exclude=None, samples=None):
        """Population = union of `include` minus union of `exclude` (e.g. live = root minus dead)."""
        samples, skipped = self._where_defined(list(include) + list(exclude or []), samples)
        parents = {self.gates[p]["parent"] if p in self.gates else None for p in include}
        parent = parents.pop() if len(parents) == 1 and None not in parents else ROOT
        if include == [ROOT]:
            parent = ROOT
        for s in samples:
            m = np.zeros(self.samples[s].n, dtype=bool)
            for p in include:
                m |= self.pops[s][p]
            for p in exclude or []:
                m &= ~self.pops[s][p]
            self.pops[s][name] = m
        self.gates[name] = {"parent": parent, "rules": [], "combine": {"include": include, "exclude": exclude or []},
                            "thresholds": {}, "cut_density": {}}
        self._record("combine", name=name, include=include, exclude=exclude or [], samples=samples)
        rep = self._gate_report(name, samples)
        if skipped:
            rep["skipped_samples"] = skipped
        return rep

    def remove(self, name):
        if name not in self.gates:
            raise FlowError(f"no population {name!r}")
        children = [c for c, g in self.gates.items() if g["parent"] == name]
        if children:
            raise FlowError(f"remove the children of {name!r} first: {children}")
        del self.gates[name]
        for p in self.pops.values():
            p.pop(name, None)
        self._record("remove", name=name)
        return {"removed": name}

    # ------------------------------------------------------------- outputs
    def population_table(self):
        rows = []
        for s in self.samples:
            for name, rec in self.gates.items():
                if name not in self.pops[s]:
                    continue
                n = int(self.pops[s][name].sum())
                n_par = int(self.pops[s][rec["parent"]].sum())
                rows.append({"sample": s, "population": name, "parent": rec["parent"], "events": n,
                             "pct_of_parent": round(100 * n / n_par, 3) if n_par else None,
                             "pct_of_total": round(100 * n / self.samples[s].n, 3)})
        df = pd.DataFrame(rows)
        self.store.table("flow/populations", df, "event counts per population and sample")
        return df

    def tree(self):
        kids = {}
        for n, g in self.gates.items():
            kids.setdefault(g["parent"], []).append(n)
        lines = []

        def walk(p, depth):
            for c in kids.get(p, []):
                g = self.gates[c]
                if g.get("kind") == "2d":
                    per = len({json.dumps(v, sort_keys=True) for v in g.get("geometry", {}).values()}) > 1
                    lines.append("  " * depth + f"- {c}: {g['shape']} on {g['x']} vs {g['y']}"
                                 + (" (per sample)" if per else ""))
                    walk(c, depth + 1)
                    continue
                desc = " AND ".join(f"{r['channel']} {r['op']} {r['threshold']}" for r in g["rules"]) \
                    or ("cluster" if "cluster" in g else
                        f"{'+'.join(g['combine']['include'])}" +
                        (f" minus {'+'.join(g['combine']['exclude'])}" if g['combine']['exclude'] else "")
                        if "combine" in g else "")
                lines.append("  " * depth + f"- {c}: {desc}")
                walk(c, depth + 1)
        walk(ROOT, 0)
        return "\n".join(lines) or "(no gates yet)"

    def metric(self, name, numerator, denominator, samples=None):
        """Percentage numerator/denominator per sample, stored as flow/metric/<name>/<sample>."""
        samples, skipped = self._where_defined([numerator, denominator], samples)
        out = {}
        for s in samples:
            num = self.pops[s][numerator]
            den = self.pops[s][denominator]
            not_inside = int((num & ~den).sum())
            n_den = int(den.sum())
            n_num = int((num & den).sum())
            pct = 100 * n_num / n_den if n_den else float("nan")
            aid = self.store.number(f"flow/metric/{clean_id_part(name)}/{clean_id_part(s)}", pct, "%",
                                    f"{name} ({numerator} as % of {denominator}) in {s}",
                                    {"tool": "metric", "numerator": numerator, "denominator": denominator,
                                     "n_numerator": n_num, "n_denominator": n_den})
            out[s] = {"value": round(pct, 2), "numerator_events": n_num, "denominator_events": n_den,
                      "id": aid}
            if not_inside:
                out[s]["warning"] = f"{not_inside} {numerator} events are outside {denominator} and were not counted"
        self.metrics[name] = {"numerator": numerator, "denominator": denominator}
        self._record("metric", name=name, numerator=numerator, denominator=denominator, samples=samples)
        res = {"metric": name, "unit": "%", "samples": out}
        if skipped:
            res["skipped_samples"] = skipped
        return res

    def assignments(self, populations, unassigned="ungated", not_gated="not_gated"):
        """One label per event: the first listed population that contains it.

        Overlapping populations are reported, since a final assignment is
        meant to use mutually exclusive leaves. Samples where the populations
        were not gated (left out on purpose) get `not_gated` for every event.
        """
        known = set().union(*[set(p) for p in self.pops.values()])
        missing = [p for p in populations if p not in known]
        if missing:
            raise FlowError(f"no population {missing} in any sample; defined: {sorted(known - {ROOT})}")
        use = {s: [p for p in populations if p in self.pops[s]] for s in self.samples}
        gated = [s for s in self.samples if use[s]]
        skipped = [s for s in self.samples if not use[s]]
        frames, overlap = [], {}
        for s in self.samples:
            lab = np.full(self.samples[s].n, unassigned if s in gated else not_gated, dtype=object)
            hits = np.zeros(self.samples[s].n, dtype=int)
            for p in reversed(use[s]):
                m = self.pops[s][p]
                lab[m] = p
                hits += m
            overlap[s] = int((hits > 1).sum())
            frames.append(pd.DataFrame({"subject": s, "event_index": np.arange(self.samples[s].n),
                                        "population": lab}))
        df = pd.concat(frames, ignore_index=True)
        counts = df.groupby(["subject", "population"]).size().unstack(fill_value=0)
        self.store.table("flow/assignment_counts", counts.reset_index(), "events per final population")
        info = {"overlapping_events": overlap,
                "unassigned_events": {s: int((df[df.subject == s].population == unassigned).sum())
                                      for s in gated}}
        if skipped:
            info["not_gated_samples"] = skipped
        return df, info

    def recipe(self):
        return {"version": 1, "ops": self.ops}


def replay(recipe, fcs_paths, store: ArtifactStore) -> FlowSession:
    """Re-run a recorded analysis on files, without the model."""
    if isinstance(recipe, (str, Path)):
        recipe = json.loads(Path(recipe).read_text())
    fs = FlowSession(store)
    fs.load(fcs_paths)
    for op in recipe["ops"]:
        kw = {k: v for k, v in op.items() if k != "op"}
        if "samples" in kw:
            kw["samples"] = [s for s in kw["samples"] if s in fs.samples] or None
        getattr(fs, op["op"])(**kw)
    return fs


def _norm(s):
    return "".join(ch for ch in str(s).lower() if ch.isalnum())


def _stain_tokens(s):
    """The words of a stain name, dots kept inside markers ('CD45.1 FITC' -> {'cd45.1', 'fitc'}): two names are the
    same stain when one's words are all in the other ('CD45.1' and 'CD45.1 FITC'), but 'CD4' is not 'CD45.1'."""
    return frozenset(re.findall(r"[a-z0-9]+(?:\.[a-z0-9]+)*", str(s).lower()))


# ------------------------------------------------------------- compensation helpers
SPILL_KEYS = ("spillover", "spill", "comp")      # flowio lower-cases keywords and drops the leading $


def parse_spillover(text):
    """The spillover matrix in an FCS TEXT segment ("n,name1,...,namen,v11,v12,...", row-major), or None."""
    for k in SPILL_KEYS:
        v = text.get(k)
        if not v:
            continue
        parts = [p.strip() for p in re.split(r"[,\n]", str(v)) if p.strip()]
        try:
            n = int(float(parts[0]))
            names = parts[1:1 + n]
            vals = [float(x) for x in parts[1 + n:1 + n + n * n]]
        except (ValueError, IndexError):
            continue
        if n < 1 or len(names) != n or len(vals) != n * n or any(_is_number(x) for x in names):
            continue
        return {"channels": names, "values": np.reshape(vals, (n, n)).tolist(), "keyword": "$" + k.upper()}
    return None


def _is_number(s):
    try:
        float(s)
        return True
    except ValueError:
        return False


def _is_scatter(pnn):
    return any(k in str(pnn).upper() for k in ("FSC", "SSC", "TIME"))


# emission maxima (nm) of common dyes; two dyes within ~70 nm spill into each other's detectors
DYES = [("pe-cy7", 785), ("apc-cy7", 785), ("apc-h7", 785), ("percp-cy5.5", 695), ("percp-efluor-710", 710),
        ("pe-cy5.5", 695), ("pe-cy5", 667), ("pe-texas-red", 615), ("pe-cf594", 612), ("pe-dazzle", 610),
        ("percp", 678), ("ecd", 615), ("7-aad", 647), ("alexa-fluor-488", 519), ("alexa-fluor-647", 668),
        ("alexa-fluor-700", 719), ("af488", 519), ("af647", 668), ("af700", 719), ("bv421", 421), ("bv510", 510),
        ("bv605", 605), ("bv650", 650), ("bv711", 711), ("bv785", 785), ("pacific-blue", 455), ("dapi", 461),
        ("fitc", 520), ("gfp", 510), ("cfse", 517), ("mcherry", 610), ("tdtomato", 581), ("apc", 660),
        ("pe", 578), ("pi", 617)]


def _dye(stain):
    """(display name, emission maximum) of the dye named in a stain label, or (None, None)."""
    s = re.sub(r"[\s_/]+", "-", str(stain).lower())
    for d, nm in DYES:
        if re.search(r"(?<![a-z0-9])" + re.escape(d) + r"(?![a-z0-9])", s):
            return d.upper(), nm
    return None, None


# ---------------------------------------------------------------- 2-D shape helpers
def _sig(v, digits=3):
    """A number rounded to `digits` significant digits (as a float)."""
    v = float(v)
    return float(f"{v:.{digits}g}") if np.isfinite(v) else v


def _is_shape(kind, v):
    if kind == "ellipse":
        return isinstance(v, dict) and "center" in v
    return isinstance(v, (list, tuple))


def shape_map(kind, value, samples):
    """{sample: normalized shape} from one shape or a {sample: shape} map ("*" = every sample not listed)."""
    if _is_shape(kind, value):
        spec = normalize_shape(kind, value)
        return {s: spec for s in samples}
    if not isinstance(value, dict):
        raise FlowError(f"{kind} must be a shape or a {{sample: shape}} map")
    out, missing = {}, []
    for s in samples:
        v = value.get(s, value.get("*"))
        if v is None:
            missing.append(s)
            continue
        out[s] = normalize_shape(kind, v)
    if missing:
        raise FlowError(f"the {kind} map has no shape for {missing} (add them, or a \"*\" entry for the rest)")
    return out


def normalize_shape(kind, v):
    try:
        if kind == "polygon":
            pts = [[float(a), float(b)] for a, b in v]
            if len(pts) >= 4 and pts[0] == pts[-1]:
                pts = pts[:-1]
            if len(pts) < 3:
                raise FlowError("a polygon needs at least 3 vertices [[x, y], ...]")
            if _area(pts) == 0:
                raise FlowError("the polygon has no area")
            out = pts
            flat = [z for p in pts for z in p]
        elif kind == "rectangle":
            (a, b), (c, d) = v
            a, b, c, d = float(a), float(b), float(c), float(d)
            out = [[min(a, c), min(b, d)], [max(a, c), max(b, d)]]
            if a == c or b == d:
                raise FlowError("the rectangle has no area")
            flat = [a, b, c, d]
        elif kind == "ellipse":
            cx, cy = (float(z) for z in v["center"])
            a, b = (abs(float(z)) for z in (v.get("axes") or v.get("radii")))
            if a == 0 or b == 0:
                raise FlowError("the ellipse axes must be > 0")
            out = {"center": [cx, cy], "axes": [a, b], "angle": float(v.get("angle", 0) or 0)}
            flat = [cx, cy, a, b, out["angle"]]
        else:
            raise FlowError(f"unknown shape {kind!r}")
    except FlowError:
        raise
    except (TypeError, ValueError, KeyError) as e:
        raise FlowError(f"bad {kind}: {v!r} ({e})") from None
    if not all(np.isfinite(flat)):
        raise FlowError(f"the {kind} has non-finite coordinates")
    return out


def _area(pts):
    p = np.asarray(pts, float)
    return 0.5 * abs(float(np.dot(p[:, 0], np.roll(p[:, 1], -1)) - np.dot(p[:, 1], np.roll(p[:, 0], -1))))


def shape_polygon(kind, spec, n=48):
    """Vertices of a normalized shape (an ellipse is approximated by n points)."""
    if kind == "polygon":
        return [list(p) for p in spec]
    if kind == "rectangle":
        (x0, y0), (x1, y1) = spec
        return [[x0, y0], [x1, y0], [x1, y1], [x0, y1]]
    (cx, cy), (a, b), th = spec["center"], spec["axes"], np.deg2rad(spec["angle"])
    t = np.linspace(0, 2 * np.pi, n, endpoint=False)
    u, v = a * np.cos(t), b * np.sin(t)
    return np.column_stack([cx + u * np.cos(th) - v * np.sin(th), cy + u * np.sin(th) + v * np.cos(th)]).tolist()


def shape_inside(kind, spec, x, y):
    """Boolean mask of the points (x, y) inside a normalized shape."""
    x, y = np.asarray(x, float), np.asarray(y, float)
    if kind == "rectangle":
        (x0, y0), (x1, y1) = spec
        return (x >= x0) & (x <= x1) & (y >= y0) & (y <= y1)
    if kind == "ellipse":
        (cx, cy), (a, b), th = spec["center"], spec["axes"], np.deg2rad(spec["angle"])
        dx, dy = x - cx, y - cy
        u = dx * np.cos(th) + dy * np.sin(th)
        v = -dx * np.sin(th) + dy * np.cos(th)
        return (u / a) ** 2 + (v / b) ** 2 <= 1
    if not len(x):
        return np.zeros(0, dtype=bool)
    from matplotlib.path import Path as MPath
    return MPath(np.asarray(spec, float)).contains_points(np.column_stack([x, y]))


def merge_polygon(op, new):
    """The polygon argument of a recorded gate_2d after a scientist's polygon change `new` (one polygon, or
    {sample: polygon} for some samples; the other samples keep their current shape, as polygons)."""
    if not isinstance(new, dict):
        return new
    kind = next((k for k in ("polygon", "rectangle", "ellipse") if op.get(k) is not None), None)
    if kind is None:
        return dict(new)
    old = op[kind]
    if _is_shape(kind, old):
        base = {"*": shape_polygon(kind, normalize_shape(kind, old))}
    else:
        base = {s: shape_polygon(kind, normalize_shape(kind, v)) for s, v in old.items()}
    return {**base, **new}


DENSITY_DEFAULTS = {"fraction": 0.65, "bins": 1024, "sigma": 10.0, "scale": "logicle"}   # FlowCal density2d's
LOGICLE_DECADES = 4.5


def normalize_density(v):
    """{fraction, bins, sigma, scale} of a density gate from a number (the fraction) or a dict; FlowCal's defaults
    (bins 1024, sigma 10 bins, logicle scale) for the rest."""
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        v = {"fraction": v}
    if not isinstance(v, dict):
        raise FlowError('density must be the fraction of events to keep (e.g. 0.97) or {"fraction": .., "bins": .., '
                        '"sigma": .., "scale": "logicle" | "linear" | "current"}')
    out = {**DENSITY_DEFAULTS, **{k: v[k] for k in DENSITY_DEFAULTS if v.get(k) is not None}}
    try:
        out["fraction"], out["bins"], out["sigma"] = float(out["fraction"]), int(out["bins"]), float(out["sigma"])
    except (TypeError, ValueError):
        raise FlowError(f"bad density gate {v!r}") from None
    if out["fraction"] > 1 and out["fraction"] <= 100:     # 97 (%) read as 0.97
        out["fraction"] /= 100
    if not 0 < out["fraction"] <= 1:
        raise FlowError("density fraction must be in (0, 1], e.g. 0.97 to keep the densest 97% of events")
    if not 8 <= out["bins"] <= 4096 or out["sigma"] < 0:
        raise FlowError("density bins must be 8-4096 and sigma >= 0")
    if out["scale"] not in ("logicle", "linear", "current"):
        raise FlowError("density scale is logicle, linear or current")
    return out


def _bin_scale(scale, top):
    """(forward, inverse) of the scale the density histogram is binned on. 'logicle' is approximated by asinh with a
    linear region near 0 and LOGICLE_DECADES decades up to the channel's range `top` (FlowCal's logicle default for
    data without negative values behaves the same above the linear region)."""
    if scale != "logicle":
        return (lambda z: z), (lambda z: z)
    c = max(2.0 * float(top) / 10 ** LOGICLE_DECADES, 1e-9)
    return (lambda z: np.arcsinh(np.asarray(z, float) / c)), (lambda z: c * np.sinh(np.asarray(z, float)))


def density_gate(x, y, fraction, bins=1024, sigma=10.0, xrange=None, yrange=None, xscale="logicle",
                 yscale="logicle"):
    """The densest `fraction` of the events (x, y), as FlowCal.gate.density2d: a bins x bins histogram over the
    channel ranges on the given scale, smoothed by a Gaussian of sigma bins, bins taken from the densest down until
    they hold fraction of all events. Returns (mask, outline [[x, y], ...] of the largest accepted region on the
    input scale, info)."""
    from scipy import ndimage
    x, y = np.asarray(x, float), np.asarray(y, float)
    n = len(x)
    mask = np.zeros(n, dtype=bool)
    if n == 0:
        return mask, [], {"events": 0}
    ok = np.isfinite(x) & np.isfinite(y)
    (x0, x1) = xrange or (float(np.min(x[ok])), float(np.max(x[ok])))
    (y0, y1) = yrange or (float(np.min(y[ok])), float(np.max(y[ok])))
    fx, ix_ = _bin_scale(xscale, x1)
    fy, iy_ = _bin_scale(yscale, y1)
    xe = np.linspace(float(fx(x0)), float(fx(x1)), bins + 1)
    ye = np.linspace(float(fy(y0)), float(fy(y1)), bins + 1)
    tx, ty = fx(x), fy(y)
    H, _, _ = np.histogram2d(tx[ok], ty[ok], bins=[xe, ye])
    bx = np.clip(np.searchsorted(xe, tx, side="right") - 1, 0, bins - 1)
    by = np.clip(np.searchsorted(ye, ty, side="right") - 1, 0, bins - 1)
    inside = ok & (tx >= xe[0]) & (tx <= xe[-1]) & (ty >= ye[0]) & (ty <= ye[-1])
    sH = ndimage.gaussian_filter(H, sigma=sigma, order=0, mode="constant", cval=0.0, truncate=6.0) if sigma > 0 else H
    D = sH / sH.sum() if sH.sum() > 0 else sH
    order = np.argsort(D.ravel(), kind="stable")[::-1]
    csum = np.cumsum(H.ravel()[order])
    k = int(np.searchsorted(csum, fraction * n, side="left"))
    k = min(k, len(order) - 1)
    keep = np.zeros(H.size, dtype=bool)
    keep[order[:k + 1]] = True
    keep = keep.reshape(H.shape)
    mask[inside] = keep[bx[inside], by[inside]]
    outline = []
    try:
        from skimage import measure
        cs = measure.find_contours(np.pad(keep.astype(float), 1), 0.5)
        if cs:
            c = max(cs, key=len) - 1                    # bin index coordinates (row = x bin, col = y bin)
            step = max(1, len(c) // 200)
            c = c[::step]
            xc = np.interp(c[:, 0] + 0.5, np.arange(bins + 1), xe)
            yc = np.interp(c[:, 1] + 0.5, np.arange(bins + 1), ye)
            outline = [[_sig(float(a)), _sig(float(b))] for a, b in zip(ix_(xc), iy_(yc))]
    except ImportError:   # the outline is for drawing only
        outline = []
    info = {"events": n, "kept": int(mask.sum()), "kept_pct": round(100 * float(mask.mean()), 2),
            "density_cut": float(D.ravel()[order[k]])}
    return mask, outline, info


def _peaks_2d(vx, vy, xr, yr, bins=48, max_peaks=6):
    """Local maxima of the smoothed 2-D density: centre, height relative to the highest, and the
    half-maximum extent along x and y (a box around the peak)."""
    if len(vx) < 10:
        return []
    from scipy import ndimage
    h, xe, ye = np.histogram2d(vx, vy, bins=bins, range=[list(xr), list(yr)])
    h = ndimage.gaussian_filter(h, 1.5)
    top = h.max()
    if top <= 0:
        return []
    loc = (h == ndimage.maximum_filter(h, size=5)) & (h >= 0.05 * top)
    xc, yc = (xe[:-1] + xe[1:]) / 2, (ye[:-1] + ye[1:]) / 2
    out = []
    for i, j in sorted(zip(*np.nonzero(loc)), key=lambda ij: -h[ij]):
        half = h[i, j] / 2
        lo_i, hi_i, lo_j, hi_j = i, i, j, j
        while lo_i > 0 and h[lo_i - 1, j] >= half:
            lo_i -= 1
        while hi_i < bins - 1 and h[hi_i + 1, j] >= half:
            hi_i += 1
        while lo_j > 0 and h[i, lo_j - 1] >= half:
            lo_j -= 1
        while hi_j < bins - 1 and h[i, hi_j + 1] >= half:
            hi_j += 1
        out.append({"center": [_sig(xc[i]), _sig(yc[j])], "relative_height": round(float(h[i, j] / top), 2),
                    "half_max_x": [_sig(xe[lo_i]), _sig(xe[hi_i + 1])],
                    "half_max_y": [_sig(ye[lo_j]), _sig(ye[hi_j + 1])]})
        if len(out) >= max_peaks:
            break
    return out
