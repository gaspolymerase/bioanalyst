"""API routes of the 3-D viewer, the marks and the movies (viewer3d.py, assays/marks.py, movie.py). Registered from
web.create_app with register(app, ...).

A source is a z-stack file in the run's data folder (?file=REL, the Raw data stage) or a stack of the run's 3-D
session (?stack=NAME, the bench); labels come from the run (?labels=run, labels3d/<stack>.npz) or from a whole-stack
run of the marks that has not been saved yet (?labels=scratch:<id>).

    GET  /api/runs/{id}/v3d/sources              the run's stacks and the data folder's z-stack files
    GET  /api/runs/{id}/v3d/volume               the downsampled volume (uint8 per channel, at most ?max= per axis)
    GET  /api/runs/{id}/v3d/slice                one full-resolution plane per channel (?axis=z|y|x&index=)
    GET  /api/runs/{id}/v3d/labels               the label plane and the probability plane (?axis=&index=&labels=)
    GET  /api/runs/{id}/v3d/mesh                 the objects' surfaces and measurements (?labels=)
    POST /api/runs/{id}/marks/preview            {source, marks, settings, planes} -> P(object) on the visible planes
    POST /api/runs/{id}/marks/run                {source, marks, settings} -> a whole-stack run (job), nothing saved
    GET  /api/runs/{id}/marks/run/{job}          its progress, then {count, labels: 'scratch:<job>', ...}
    POST /api/runs/{id}/marks/save               {source, marks, settings} -> a new version with the step (regate)
    GET  /api/runs/{id}/marks/suggest            where marks would help, from the automatic segmentation
    GET  /api/runs/{id}/movie/encoder            whether the server writes MP4
    POST /api/runs/{id}/movie/render             {source, settings} -> a render job (scratch: nothing saved)
    GET  /api/runs/{id}/movie/render/{job}       its progress, then the files
    GET  /api/runs/{id}/movie/files/{job}/{name} a rendered file (MP4, frames zip, poster, one frame ?frame=N)
    POST /api/runs/{id}/movie/save               {source, settings} -> a new version with the movie step (regate)
    GET  /api/runs/{id}/movies                   the movies recorded in this version, with their step
"""

import hashlib
import json
import re
import threading
import time
import uuid
import zipfile
from collections import OrderedDict
from pathlib import Path
from types import SimpleNamespace

import numpy as np
from fastapi import HTTPException
from fastapi.responses import FileResponse, Response
from pydantic import BaseModel

from . import viewer3d as V
from .assays import marks as M

_JOBS: "OrderedDict[str, dict]" = OrderedDict()
_PCS: "OrderedDict[tuple, M.PixelClassifier]" = OrderedDict()
_LOCK = threading.RLock()
DOWNSTREAM = {"ihc3d_measure", "ihc3d_positive", "ihc3d_count_spots", "ihc3d_summarize", "ihc3d_write_table",
              "compare_groups", "write_values_csv", "render_movie"}
DOWNSTREAM_2D = {"ihc_positive_cells", "ihc_cell_intensities", "ihc_positive_combinations", "ihc_translocation",
                 "ihc_colocalization", "ihc_summarize", "ihc_write_table", "ihc_dose_response", "ihc_zprime",
                 "compare_groups", "write_values_csv"}
BIN = "application/octet-stream"


class MarksBody(BaseModel):
    file: str | None = None
    stack: str | None = None
    marks: list[dict] = []
    settings: dict = {}
    planes: dict | None = None
    title: str | None = None
    allow_env_change: bool = False


class MovieBody(BaseModel):
    file: str | None = None
    stack: str | None = None
    settings: dict = {}
    title: str | None = None
    allow_env_change: bool = False


def _job(kind):
    jid = uuid.uuid4().hex[:12]
    job = {"id": jid, "kind": kind, "progress": {"done": 0, "total": 0, "step": ""}, "done": False, "error": None,
           "result": None, "t0": time.time()}
    with _LOCK:
        _JOBS[jid] = job
        while len(_JOBS) > 40:
            _JOBS.popitem(last=False)
    return job


def _poll(jid, kind):
    job = _JOBS.get(jid)
    if job is None or job["kind"] != kind:
        raise HTTPException(404, "this job is no longer kept; run it again")
    if not job["done"]:
        return {"pending": jid, "progress": job["progress"]}
    if job["error"]:
        raise HTTPException(409, job["error"])
    return job["result"]


def register(app, *, job_or_404, start_job, new_version_target, library=None):

    def scratch():
        from .bench import scratch_root
        return scratch_root()

    def ctx(jid):
        j = job_or_404(jid)
        from .web_preview import _data_dir
        return j, Path(j.out_dir), _data_dir(j)

    def source(jid, file=None, stack=None):
        """(view, stack name, labels path in the run or None, data-relative file or None)"""
        j, rd, data = ctx(jid)
        try:
            if stack:
                view = V.open_run_stack(rd, stack)
                return view, stack, rd / "labels3d" / f"{stack}.npz", None
            if not file:
                raise HTTPException(400, "give file= (a z-stack in the data folder) or stack= (a stack of this analysis)")
            if data is None:
                raise HTTPException(404, "the data folder is not available")
            from .web_preview import safe_path
            p = safe_path(data, file, exclude=library.nested(data) if library is not None else ())
            view = V.open_file(p)
            return view, view.name, rd / "labels3d" / f"{view.name}.npz", file
        except V.ViewerError as e:
            raise HTTPException(409, str(e)) from None

    def labels_path(jid, name, which):
        j, rd, _ = ctx(jid)
        if not which or which == "run":
            return rd / "labels3d" / f"{name}.npz"
        m = re.fullmatch(r"scratch:([0-9a-f]{12})", which)
        if not m:
            raise HTTPException(400, "labels is 'run' or 'scratch:<id>'")
        job = _JOBS.get(m.group(1))
        if job is None or not job.get("result"):
            raise HTTPException(404, "that run of the marks is no longer kept; run it again")
        return Path(job["result"]["dir"]) / "labels3d" / f"{name}.npz"

    def binary(b):
        return Response(b, media_type=BIN, headers={"Cache-Control": "private, max-age=600"})

    # ------------------------------------------------------------------ the viewer
    @app.get("/api/runs/{jid}/v3d/sources")
    def v3d_sources(jid: str):
        j, rd, data = ctx(jid)
        stacks, err = [], None
        try:
            stacks = V.run_stacks(rd)
        except Exception as e:  # noqa: BLE001 - the data may be offline: the files list still works
            err = str(e)
        files = []
        if data is not None:
            from .assays.ihc3d import find_stacks, zstack_hint
            for p in find_stacks(data)[:400]:
                if zstack_hint(p) == "stack":
                    files.append(str(p.relative_to(data)))
        return {"stacks": stacks, "files": files, "error": err, "encoder": _encoder(), "segment": _segment_args(rd)}

    @app.get("/api/runs/{jid}/v3d/volume")
    def v3d_volume(jid: str, file: str | None = None, stack: str | None = None, max: int = V.MAX_SIDE):
        view, name, lp, _ = source(jid, file, stack)
        b = V.volume_payload(view, max)
        h = json.loads(b[4:4 + int.from_bytes(b[:4], "little")])
        h["labels"] = {"run": lp.exists()}
        hb = json.dumps(h, default=V._json).encode()
        return binary(len(hb).to_bytes(4, "little") + hb + b[4 + int.from_bytes(b[:4], "little"):])

    @app.get("/api/runs/{jid}/v3d/slice")
    def v3d_slice(jid: str, axis: str = "z", index: int = 0, file: str | None = None, stack: str | None = None):
        view, *_ = source(jid, file, stack)
        try:
            return binary(V.slice_payload(view, axis, index))
        except V.ViewerError as e:
            raise HTTPException(400, str(e)) from None

    @app.get("/api/runs/{jid}/v3d/labels")
    def v3d_labels(jid: str, axis: str = "z", index: int = 0, file: str | None = None, stack: str | None = None,
                   labels: str = "run"):
        view, name, *_ = source(jid, file, stack)
        lp = labels_path(jid, name, labels)
        if not lp.exists():
            raise HTTPException(404, "no segmentation for this stack yet")
        try:
            return binary(V.labels_slice_payload(V.load_labels(lp), axis, index))
        except V.ViewerError as e:
            raise HTTPException(400, str(e)) from None

    @app.get("/api/runs/{jid}/v3d/mesh")
    def v3d_mesh(jid: str, file: str | None = None, stack: str | None = None, labels: str = "run"):
        view, name, *_ = source(jid, file, stack)
        lp = labels_path(jid, name, labels)
        if not lp.exists():
            raise HTTPException(404, "no segmentation for this stack yet")
        j, rd, _ = ctx(jid)
        cache = (lp.parent / ".mesh") if labels.startswith("scratch") else (rd / ".viewer")
        st = lp.stat()
        key = hashlib.sha1(f"{lp.resolve()}|{st.st_mtime_ns}|{(rd / 'artifacts.json').stat().st_mtime_ns if (rd / 'artifacts.json').exists() else 0}".encode()).hexdigest()[:20]
        cf = cache / f"mesh-{key}.bin"
        if cf.exists():
            return binary(cf.read_bytes())
        rec = V.load_labels(lp)
        objs = V.objects_measurements(rd if labels == "run" else lp.parent.parent, name)
        b = V.mesh_payload(rec["labels"], rec["spacing"] or view.spacing, objs)
        cache.mkdir(parents=True, exist_ok=True)
        cf.write_bytes(b)
        return binary(b)

    # ------------------------------------------------------------------ marks
    def diameter_for(rd, view, settings):
        d = settings.get("nucleus_diameter_um")
        if d:
            return float(d)
        seg = _segment_args(rd)
        if seg.get("nucleus_diameter_um"):
            return float(seg["nucleus_diameter_um"])
        from .assays.ihc3d import Ihc3dSession, Stack
        from .artifacts import ArtifactStore
        st = Stack(view.name, [view.source], view.arr, view.channels, dict(zip("zyx", view.spacing or ())),
                   {}, "ZYXC", "viewer")
        ch = settings.get("channel")
        sess = Ihc3dSession(ArtifactStore(scratch() / "est"))
        sp = view.spacing or (1.0, 1.0, 1.0)
        try:
            return float(sess._estimate_diameter(st, sess._channel(st, ch), sp))
        except Exception:  # noqa: BLE001 - say so; the scientist gives the diameter
            raise HTTPException(409, "the nucleus size could not be estimated from the stack: give the nucleus "
                                     "diameter in µm") from None

    def channel_index(view, ch):
        from .assays import ihc_fluor as fl
        names = [str(c).lower() for c in view.channels]
        if ch:
            key = str(ch).lower()
            if key in names:
                return names.index(key)
            nk = fl.norm_channel(key)
            for i, c in enumerate(names):
                if fl.norm_channel(c) == nk:
                    return i
            raise HTTPException(400, f"no channel {ch!r}; channels are {view.channels}")
        return next((i for i, c in enumerate(names) if fl.is_nuclear(c)), 0)

    def classifier(jid, view, settings, d):
        ci = channel_index(view, settings.get("channel"))
        scales, which = M._check_settings(settings.get("scales"), settings.get("features"))
        key = (jid, view.source, view.name, ci, round(d, 4), scales, which, view.shape)
        with _LOCK:
            pc = _PCS.get(key)
            if pc is not None:
                _PCS.move_to_end(key)
                return pc
        vol = view.arr[..., ci].astype(np.float32) / float(view.vmax if view.vmax else 1.0)
        pc = M.PixelClassifier(vol, view.spacing or (1.0, 1.0, 1.0), d, scales, which)
        with _LOCK:
            _PCS[key] = pc
            while len(_PCS) > 2:
                _PCS.popitem(last=False)
        return pc

    @app.post("/api/runs/{jid}/marks/preview")
    def marks_preview(jid: str, body: MarksBody):
        """The classifier trained on the marks of this stack, P(object) on the visible planes (live, nothing saved)."""
        j, rd, _ = ctx(jid)
        view, name, lp, _ = source(jid, body.file, body.stack)
        t0 = time.time()
        try:
            mk = [m for m in M.parse_marks(body.marks, 3) if m.get("stack") in (None, name)]
            if not mk:
                raise M.MarksError("paint + on a few objects and − on background first")
            d = diameter_for(rd, view, body.settings)
            pc = classifier(jid, view, body.settings, d)
            auto = None
            if body.settings.get("start_from") == "automatic":
                if not lp.exists():
                    raise M.MarksError("there is no automatic segmentation of this stack to start from")
                auto = V.load_labels(lp)["labels"]
            full = M.rasterize(mk, view.shape, view.spacing or (1.0, 1.0, 1.0))
            fit_key = (M.marks_digest(mk), body.settings.get("start_from"), body.settings.get("n_trees"))
            with _LOCK:
                if getattr(pc, "fit_key", None) != fit_key:     # the same marks: the forest is already trained
                    pc.fit(full, auto, n_trees=int(body.settings.get("n_trees") or M.N_TREES))
                    pc.fit_key = fit_key
                planes = {}
                for ax, idx in (body.planes or {"z": view.shape[0] // 2}).items():
                    plane = {"z": "xy", "y": "xz", "x": "yz"}.get(ax)
                    if plane is None:
                        continue
                    p = pc.plane_probability(plane, int(idx))
                    planes[ax] = (int(idx), np.round(p * 255).astype(np.uint8))
                info = dict(pc.info)
        except M.MarksError as e:
            raise HTTPException(409, str(e)) from None
        import base64
        return {"planes": {ax: {"index": i, "shape": list(a.shape),
                                "probability": base64.b64encode(np.ascontiguousarray(a).tobytes()).decode()}
                           for ax, (i, a) in planes.items()},
                "classifier": info, "diameter_um": round(d, 3),
                "threshold": float(body.settings.get("probability_threshold") or 0.5),
                "elapsed_s": round(time.time() - t0, 2),
                "note": "P(object) x 255 per plane (uint8, base64, C order); a preview from this stack's marks"}

    def scratch_session(jid, rd, view, name, file, settings):
        """A 3-D session holding this stack (the run's own stacks with its load arguments, or the one file), with the
        automatic labels when the marks start from them; its store is a scratch folder."""
        from .assays.ihc3d import Ihc3dSession
        from .artifacts import ArtifactStore
        out = scratch() / "marks" / uuid.uuid4().hex[:12]
        store = ArtifactStore(out)
        sess = Ihc3dSession(store)
        sess.figures = False
        load = V.run_load_args(rd)
        data = V.run_data_dir(rd)
        if file is None and load and data is not None:
            from .assays.ihc3d import find_stacks
            paths = find_stacks(data)
            want = set(load.get("files") or [])
            kw = {k: v for k, v in load.items() if k not in ("op", "files")}
            sess.load([p for p in paths if p.name in want] if want else paths, **kw)
        else:
            vs = settings.get("voxel_size_um")
            sess.load([Path(view.source)], **({"voxel_size_um": vs} if vs else {}))
        if name not in sess.stacks:
            raise HTTPException(409, f"stack {name!r} is not in this analysis")
        if settings.get("start_from") == "automatic":
            lp = rd / "labels3d" / f"{name}.npz"
            if not lp.exists():
                raise HTTPException(409, "there is no automatic segmentation of this stack to start from")
            rec = V.load_labels(lp)
            seg = _segment_args(rd)
            sess.seg[name] = {"labels": rec["labels"], "diameter_um": seg.get("nucleus_diameter_um")
                              or settings.get("nucleus_diameter_um")}
        return sess, out

    def step_args(name, marks, settings, d):
        keep = ("channel", "probability_threshold", "start_from", "edges", "scales", "features", "n_trees",
                "min_volume_um3", "max_volume_um3")
        args = {"marks": [{**m, "stack": m.get("stack") or name} for m in M.parse_marks(marks, 3)],
                "nucleus_diameter_um": round(float(d), 4)}
        args.update({k: settings[k] for k in keep if settings.get(k) not in (None, "")})
        return args

    @app.post("/api/runs/{jid}/marks/run")
    def marks_run(jid: str, body: MarksBody):
        """The whole stack segmented from the marks exactly as the recorded step would (nothing saved)."""
        j, rd, _ = ctx(jid)
        view, name, _, file = source(jid, body.file, body.stack)
        d = diameter_for(rd, view, body.settings)
        job = _job("marks")

        def work():
            try:
                job["progress"] = {"done": 0, "total": 3, "step": "Reading the stack"}
                sess, out = scratch_session(jid, rd, view, name, file, body.settings)
                args = step_args(name, body.marks, body.settings, d)
                job["progress"] = {"done": 1, "total": 3, "step": "Training on your marks and segmenting"}
                res = sess.segment_marked(args.pop("marks"), images=[name], **args)
                r = res["stacks"][0]
                job["result"] = {"count": r["count"], "count_complete": r.get("count_complete"),
                                 "classifier": res["classifier"], "labels": f"scratch:{job['id']}", "dir": str(out),
                                 "stack": name, "findings": [f.to_dict() for f in sess.findings
                                                             if f.code.startswith("ihc3d.marks")
                                                             or f.code == "ihc3d.segmentation_failed"],
                                 "elapsed_s": round(time.time() - job["t0"], 1)}
            except HTTPException as e:
                job["error"] = e.detail
            except M.MarksError as e:
                job["error"] = str(e)
            except Exception as e:  # noqa: BLE001 - the scientist reads the reason
                job["error"] = f"{type(e).__name__}: {e}"
            job["done"] = True
        threading.Thread(target=work, daemon=True).start()
        time.sleep(0.05)
        out = _poll(job["id"], "marks")
        return {k: v for k, v in out.items() if k != "dir"} if isinstance(out, dict) else out

    @app.get("/api/runs/{jid}/marks/run/{rid}")
    def marks_run_poll(jid: str, rid: str):
        job_or_404(jid)
        out = _poll(rid, "marks")
        return {k: v for k, v in out.items() if k != "dir"} if isinstance(out, dict) and "dir" in out else out

    def recorded_calls(rd):
        from . import revise
        try:
            return revise._calls(rd)
        except (OSError, ValueError):
            return []

    def new_version(jid, j, rd, changes, title, allow):
        meta0 = json.loads((rd / "meta.json").read_text())
        exp, target = new_version_target(j)
        job = start_job(Path(meta0["data_dir"]), title or j.title, out_dir=target, experiment=exp,
                        settings=meta0.get("settings") or {}, parent=jid, mode="regate", regate=(rd, changes),
                        allow_env_change=allow)
        return job

    def finished(jid):
        j, rd, data = ctx(jid)
        if not (rd / "trajectory.jsonl").exists() or not (rd / "meta.json").exists():
            raise HTTPException(409, "this analysis has not finished: save the step once it has")
        return j, rd, data

    @app.post("/api/runs/{jid}/marks/save")
    def marks_save(jid: str, body: MarksBody):
        """A new version of the analysis with the marked segmentation as a recorded step (and the steps that used the
        automatic labels run again on the new ones), made from the recorded steps without the model."""
        j, rd, data = finished(jid)
        view, name, _, file = source(jid, body.file, body.stack)
        d = diameter_for(rd, view, body.settings)
        try:
            args = step_args(name, body.marks, body.settings, d)
        except M.MarksError as e:
            raise HTTPException(409, str(e)) from None
        calls = recorded_calls(rd)
        load = V.run_load_args(rd)
        add = []
        in_session = load is not None and name in [s["name"] for s in V.run_stacks(rd)]
        if not in_session:
            if file is None:
                raise HTTPException(409, f"stack {name!r} is not in this analysis")
            add.append({"tool": "ihc3d_load", "args": {"files": [Path(file).name]}, "title": "Load the z-stack"})
            args["images"] = [name]
        add.append({"tool": "ihc3d_segment_marked", "args": args, "title": "Find the nuclei from your marks"})
        moved = []
        last = max((i for i, (n, _) in enumerate(calls) if n in ("ihc3d_segment", "ihc3d_segment_marked")), default=None)
        if in_session and last is not None:
            from . import step_meta as sm
            for i, (n, a) in enumerate(calls[last + 1:], start=last + 1):
                if n in DOWNSTREAM and n != "render_movie":
                    # the steps that used the automatic labels run once more, after the marked segmentation, and are
                    # left out where they were (tools_marks.marks_moved_hook)
                    moved.append(i)
                    add.append({"tool": n, "args": a, "title": f"{sm.plain_name(sm.meta_for(n), a)} on the new objects"})
        changes = [{"kind": "add_calls", "key": "add_calls:marks", "calls": add, "moved": moved}]
        job = new_version(jid, j, rd, changes, body.title or f"{j.title.split(' (')[0]} (from your marks)",
                          body.allow_env_change)
        return {"id": job.id, "calls": [c["tool"] for c in add]}

    @app.get("/api/runs/{jid}/marks/suggest")
    def marks_suggest(jid: str, stack: str):
        """Where the scientist's marks would help, from the automatic segmentation's objects and its size filter (the
        model and the checks suggest; nothing is painted)."""
        j, rd, _ = ctx(jid)
        from .artifacts import ArtifactStore
        import pandas as pd
        if not (rd / "artifacts.json").exists():
            return {"suggestions": []}
        store = ArtifactStore.load(rd)
        a = store.get(f"ihc3d/{stack}/objects")
        if a is None or not a.path or not (rd / a.path).exists():
            return {"suggestions": []}
        df = pd.read_csv(rd / a.path)
        seg = _segment_args(rd)
        d = seg.get("nucleus_diameter_um")
        out = M.suggest_marks(df, d, seg.get("min_volume_um3"), seg.get("max_volume_um3"))
        findings = []
        fp = rd / "findings.json"
        if fp.exists():
            for f in json.loads(fp.read_text()):
                if stack in (f.get("samples") or []) and str(f.get("code", "")).startswith("ihc3d.") \
                        and f.get("severity") in ("warn", "block"):
                    findings.append({"code": f["code"], "message": f.get("message")})
        return {"suggestions": out, "findings": findings,
                "note": "Suggested from the automatic segmentation (object sizes and the checks); you decide and paint."}

    # ------------------------------------------------------------------ movies
    def movie_ws(jid, rd, data, view, name, file, stack):
        s3 = None
        if stack:
            lp = rd / "labels3d" / f"{name}.npz"
            st = SimpleNamespace(arr=view.arr, channels=[c.lower() for c in view.channels], file_channels=view.channels,
                                 spacing=lambda: view.spacing, vmax=view.vmax, path=Path(view.source))
            seg = {}
            if lp.exists():
                seg[name] = {"labels": V.load_labels(lp)["labels"]}
            s3 = SimpleNamespace(stacks={name: st}, seg=seg)

        def data_path(rel):
            from .web_preview import safe_path
            return safe_path(data, rel, exclude=library.nested(data) if library is not None else ())
        return SimpleNamespace(assays={"ihc3d": s3} if s3 else {}, data_path=data_path, out_dir=rd)

    @app.get("/api/runs/{jid}/movie/encoder")
    def movie_encoder(jid: str):
        job_or_404(jid)
        return _encoder()

    @app.post("/api/runs/{jid}/movie/render")
    def movie_render(jid: str, body: MovieBody):
        """Render the movie into a scratch folder (nothing saved to the analysis), for download and preview."""
        j, rd, data = ctx(jid)
        if body.stack:
            view, name, _, file = source(jid, None, body.stack)
            src = body.stack
        else:
            view, name, _, file = source(jid, body.file, None)
            src = file
        ws = movie_ws(jid, rd, data, view, name, file, body.stack)
        job = _job("movie")

        def work():
            from .tools import ToolError
            from .tools_marks import make_movie
            out = scratch() / "movies" / job["id"]
            try:
                def prog(k, n):
                    job["progress"] = {"done": k, "total": n, "step": "Rendering frames"}
                rec = make_movie(ws, src, body.settings, out, None, prog)
                job["result"] = {**rec, "job": job["id"], "dir": str(out),
                                 "urls": {k: f"/api/runs/{jid}/movie/files/{job['id']}/{v}"
                                          for k, v in rec["files"].items()},
                                 "elapsed_s": round(time.time() - job["t0"], 1)}
            except ToolError as e:
                job["error"] = str(e)
            except Exception as e:  # noqa: BLE001
                job["error"] = f"{type(e).__name__}: {e}"
            job["done"] = True
        threading.Thread(target=work, daemon=True).start()
        time.sleep(0.05)
        out = _poll(job["id"], "movie")
        return {k: v for k, v in out.items() if k != "dir"} if isinstance(out, dict) else out

    @app.get("/api/runs/{jid}/movie/render/{rid}")
    def movie_render_poll(jid: str, rid: str):
        job_or_404(jid)
        out = _poll(rid, "movie")
        return {k: v for k, v in out.items() if k != "dir"} if isinstance(out, dict) else out

    @app.get("/api/runs/{jid}/movie/files/{rid}/{fname}")
    def movie_file(jid: str, rid: str, fname: str, frame: int | None = None):
        job_or_404(jid)
        job = _JOBS.get(rid)
        if job is None or not job.get("result") or job["kind"] != "movie":
            raise HTTPException(404, "this render is no longer kept; render it again")
        d = Path(job["result"]["dir"]).resolve()
        p = (d / fname).resolve()
        if d not in p.parents or not p.is_file():
            raise HTTPException(404)
        if frame is not None and p.suffix == ".zip":
            with zipfile.ZipFile(p) as z:
                try:
                    return Response(z.read(f"frames/frame_{int(frame):04d}.png"), media_type="image/png")
                except KeyError:
                    raise HTTPException(404, "no such frame") from None
        return FileResponse(p, filename=p.name)

    @app.post("/api/runs/{jid}/movie/save")
    def movie_save(jid: str, body: MovieBody):
        """A new version with the movie as a recorded step (render_movie), listed in Figures with its provenance."""
        j, rd, data = finished(jid)
        src = body.stack or body.file
        if not src:
            raise HTTPException(400, "give the stack or the file the movie is of")
        if body.stack and body.stack not in [s["name"] for s in V.run_stacks(rd)]:
            raise HTTPException(409, f"stack {body.stack!r} is not in this analysis")
        if body.file:
            source(jid, body.file, None)                 # checks the path
        allowed = {"mode", "width", "height", "fps", "seconds", "path", "z_range", "t_range", "step", "there_and_back",
                   "channels", "overlay", "scale_bar_um", "labels", "stamp", "title", "quality", "background", "name"}
        args = {"source": src, **{k: v for k, v in (body.settings or {}).items() if k in allowed and v is not None}}
        if isinstance(args.get("scale_bar_um"), (int, float)):
            args["scale_bar_um"] = str(args["scale_bar_um"])
        changes = [{"kind": "add_calls", "key": "add_calls:movie",
                    "calls": [{"tool": "render_movie", "args": args, "title": "Make a movie"}]}]
        job = new_version(jid, j, rd, changes, body.title or f"{j.title.split(' (')[0]} (movie)", body.allow_env_change)
        return {"id": job.id}

    @app.get("/api/runs/{jid}/movies")
    def movies(jid: str):
        """The movies this version recorded (render_movie steps), with their settings and files, for Figures."""
        j, rd, _ = ctx(jid)
        d = rd / "movies"
        out = []
        steps = {}
        try:
            from . import bench
            doc = bench.steps(rd)
            for s in doc["steps"]:
                if s["op"] == "render_movie":
                    steps.setdefault(json.dumps(s["args"], sort_keys=True, default=str), s)
        except Exception:  # noqa: BLE001 - an unfinished run: the files are still listed
            doc = None
        calls = [(n, a) for n, a in recorded_calls(rd) if n == "render_movie"]
        for f in sorted(d.glob("*.json")) if d.is_dir() else []:
            try:
                rec = json.loads(f.read_text())
            except ValueError:
                continue
            call = next((a for n, a in calls if (a.get("name") or "") in ("", rec.get("name"))
                         and a.get("source") == rec.get("source")), None)
            st = None
            if doc is not None:
                st = next((s for s in doc["steps"] if s["op"] == "render_movie"
                           and s["args"].get("source") == rec.get("source")
                           and (s["args"].get("mode") or "rotate") == rec["settings"]["mode"]), None)
            out.append({**rec, "urls": {k: f"/runs/{jid}/files/movies/{v}" for k, v in rec.get("files", {}).items()},
                        "step": {"id": st["id"], "n": st["n"], "name": st["name"]} if st else None,
                        "args": call})
        return {"movies": out, "encoder": _encoder()}


def _encoder():
    from .movie import encoder_info
    return encoder_info()


def _segment_args(rd):
    """The automatic 3-D segmentation's recorded arguments (the last ihc3d segment op), or {}."""
    try:
        rec = json.loads((Path(rd) / "recipe.json").read_text())
    except (OSError, ValueError):
        return {}
    ops = ((rec.get("assays") or {}).get("ihc3d") or {}).get("ops") or []
    seg = next((o for o in reversed(ops) if o.get("op") == "segment"), None)
    return {k: v for k, v in (seg or {}).items() if k != "op"}
