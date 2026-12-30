"""Command line.

    benchanalyst analyze DATA_DIR --out RUN_DIR [--base-url URL --model NAME --max-turns N]
    benchanalyst fixed-flow DATA_DIR --out RUN_DIR
    benchanalyst replay RUN_DIR DATA_DIR --out NEW_RUN_DIR [--allow-env-change]
    benchanalyst env [--json] [--check RUN_DIR]
    benchanalyst audit RUN_DIR [--data DIR] [--replay] [--json]   (exit 0 PASS, 1 REVIEW, 2 FAIL)
    benchanalyst seal-export [--add PATH | --remove PATH | --list] [--home DIR]
    benchanalyst synth-elisa --out DIR [--seed N --plant swap_standards,bad_replicate,saturate]
    benchanalyst check-endpoint [--base-url URL]
    benchanalyst web [--home DIR --port N --base-url URL --model NAME]
"""

import argparse
import json
import os
import subprocess
import sys
import time
from pathlib import Path

from . import agent, pipelines


def main(argv=None):
    ap = argparse.ArgumentParser(prog="bioanalyst", description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="cmd", required=True)

    a = sub.add_parser("analyze", help="run the agent on a data directory")
    a.add_argument("data")
    a.add_argument("--out", required=True)
    a.add_argument("--base-url")
    a.add_argument("--model")
    a.add_argument("--provider", choices=("local", "claude", "codex"),
                   help="the model's provider (providers.py): local endpoint, or the claude / codex CLI on this computer "
                        "(lab data leaves it); with claude, --model names it, e.g. claude-opus-5-5 or claude-sonnet-5-5")
    a.add_argument("--max-turns", type=int)
    a.add_argument("--web-search", action="store_true",
                   help="with --provider claude: the model may search the web for published knowledge (off by default)")
    a.add_argument("--allow-remote", action="store_true",
                   help="permit a model endpoint outside this machine/network")
    a.add_argument("--home", default="~/.bioanalyst",
                   help="the app's data folder: the run's uv.lock is kept once under HOME/environments/")

    f = sub.add_parser("fixed-flow", help="no-model flow pipeline (valley thresholds on every channel)")
    f.add_argument("data")
    f.add_argument("--out", required=True)

    r = sub.add_parser("replay", help="re-run a finished analysis's recorded steps without the model")
    r.add_argument("run")
    r.add_argument("data")
    r.add_argument("--out", required=True)
    r.add_argument("--allow-env-change", action="store_true",
                   help="replay even when packages the analysis used, its clustering backend or its CellTypist model "
                        "differ here (both environments are recorded)")

    au = sub.add_parser("audit", help="check a finished run independently: inputs, stored results, output files, "
                                      "every output value and report number traced (exit 0 PASS, 1 REVIEW, 2 FAIL)")
    au.add_argument("run")
    au.add_argument("--data", help="the data folder (default: the one the run recorded)")
    au.add_argument("--replay", action="store_true",
                    help="also re-run the recorded steps without the model and compare every stored result")
    au.add_argument("--timeout", type=int, default=1800, help="seconds the replay may take")
    au.add_argument("--json", action="store_true", help="print JSON")
    au.add_argument("--home", help="the BioAnalyst folder with the anchors log and signing key (default ~/.bioanalyst)")
    au.add_argument("--anchor", metavar="FILE", help="also check the run against an anchor record kept elsewhere, or an "
                                                     "exported seal log (.jsonl, or its folder / git repository)")
    au.add_argument("--export-anchor", action="store_true",
                    help="print the run's signed anchor record (to keep outside this computer) and exit")

    se = sub.add_parser("seal-export", help="where the signed record of every finished run is copied at finish "
                                            "(a folder, or a git repository: committed locally, never pushed)")
    se.add_argument("--add", metavar="PATH", help="add a folder or a git repository (its top folder)")
    se.add_argument("--remove", metavar="PATH", help="stop copying to this destination")
    se.add_argument("--list", action="store_true", help="list the destinations (the default)")
    se.add_argument("--home", help="the BioAnalyst folder whose settings hold the list (default ~/.bioanalyst)")

    e = sub.add_parser("env", help="this environment's fingerprint (uv.lock, installed set, backends), or the check "
                                   "against a run's")
    e.add_argument("--check", metavar="RUN_DIR", help="compare with the environment RUN_DIR ran in")
    e.add_argument("--json", action="store_true", help="print JSON")

    s = sub.add_parser("synth-elisa", help="write a synthetic ELISA plate with known concentrations")
    s.add_argument("--out", required=True)
    s.add_argument("--seed", type=int, default=0)
    s.add_argument("--plant", default="")

    w = sub.add_parser("web", help="local web UI: upload, report, chat (binds 127.0.0.1)")
    w.add_argument("--home", default="~/.bioanalyst")
    w.add_argument("--port", type=int, default=8765)
    w.add_argument("--base-url")
    w.add_argument("--model")
    w.add_argument("--cors-origin", action="append", default=[],
                   help="an origin allowed to call the API (the desktop app's webview); repeatable")
    w.add_argument("--parent-pid", type=int,
                   help="exit when this process exits (the desktop app), so the server is never orphaned")
    w.add_argument("--ui-dir", help="serve this desktop interface folder at /app/ (default: desktop/ui)")

    k = sub.add_parser("kb", help="the lab knowledge base: ingest finished runs, list, conflicts")
    k.add_argument("action", choices=["ingest", "list", "conflicts"])
    k.add_argument("runs", nargs="*")
    k.add_argument("--home", default="~/.bioanalyst")

    c = sub.add_parser("check-endpoint", help="check the local model server answers")
    c.add_argument("--base-url")
    c.add_argument("--model")

    db = sub.add_parser("db", help="public databases: search, show a record, fetch its files (connectors/)")
    db.add_argument("action", choices=["list", "search", "show", "fetch", "resolve"])
    db.add_argument("args", nargs="*", help="search: QUERY; show/fetch: DB ACCESSION; resolve: TEXT")
    db.add_argument("--db", help="comma-separated databases to search (default: all that search)")
    db.add_argument("--n", type=int, default=5)
    db.add_argument("--to", default="~/.bioanalyst/public-data", help="fetch: the folder to put the dataset in")
    db.add_argument("--files", nargs="*", help="fetch: only these files (names, or CELLxGENE dataset ids)")
    db.add_argument("--max-gb", type=float, default=8.0)

    rp = sub.add_parser("reproduce", help="reproduce a paper's analysis on its public data (reproduce.py)")
    rp.add_argument("paper", help="DOI, PMID, PMCID or URL")
    rp.add_argument("--dataset", help="DB:ACCESSION to use (default: only list what the paper points to)")
    rp.add_argument("--files", nargs="*", help="files (or CELLxGENE dataset ids) of that dataset")
    rp.add_argument("--set", nargs="*", default=[], help="override a parameter: key=value (e.g. resolution=0.8)")
    rp.add_argument("--to", default="~/.bioanalyst/public-data")
    rp.add_argument("--out", help="run folder (default: <to>/<dataset>/runs/<time>)")
    rp.add_argument("--max-gb", type=float, default=8.0)

    args = ap.parse_args(argv)
    if args.cmd == "analyze":
        cfg = agent.AgentConfig()
        if args.base_url:
            cfg.base_url = args.base_url
        if args.model:
            cfg.model = args.model
        if args.max_turns:
            cfg.max_turns = args.max_turns
        if args.provider:
            cfg.provider = args.provider
        cfg.web_search = bool(args.web_search)
        cfg.allow_remote = args.allow_remote
        from . import anchor as anchor_mod      # the run is anchored in HOME/anchors.jsonl at finish
        anchor_mod.set_home(args.home)
        meta = agent.analyze(args.data, args.out, cfg)
        from . import environment as env_mod
        env_mod.attach_home(args.out, Path(args.home).expanduser())
        print(json.dumps(meta, indent=1, default=str))
        return 0 if meta["finished"] else 1
    if args.cmd == "fixed-flow":
        pipelines.flow_fixed_thresholds(args.data, args.out)
        print(f"wrote {Path(args.out) / 'predictions.csv'}")
        return 0
    if args.cmd == "replay":
        run = Path(args.run)
        return subprocess.call([sys.executable, str(run / "reproduce.py"), args.data, args.out,
                                *(["--allow-env-change"] if args.allow_env_change else [])])
    if args.cmd == "audit":
        from . import audit as audit_mod
        return audit_mod.main(args.run, args.data, replay=args.replay, timeout=args.timeout, as_json=args.json,
                              home=args.home, anchor_file=args.anchor, export_anchor=args.export_anchor)
    if args.cmd == "seal-export":
        from . import anchor as anchor_mod
        home = args.home                     # None: BIOANALYST_HOME, else ~/.bioanalyst (anchor.home_dir)
        try:
            if args.add:
                anchor_mod.add_destination(args.add, home)
            if args.remove:
                anchor_mod.remove_destination(args.remove, home)
        except ValueError as e:
            print(str(e))
            return 2
        dests = anchor_mod.export_destinations(home)
        if not dests:
            print("No seal export: each run's signed record is kept on this computer only.")
        for d in dests:
            print(f"{d}  ({anchor_mod.dest_kind(d)}{'' if Path(d).is_dir() else ', not reachable now'})")
        return 0
    if args.cmd == "env":
        from . import environment as env_mod
        if args.check:
            chk = env_mod.replay_check(args.check)
            print(json.dumps(chk, indent=1, default=str) if args.json else env_mod.check_text(chk))
            return {"same": 0, "info": 0, "unknown": 0, "warn": 3, "refuse": 4}[chk["level"]]
        fp = env_mod.fingerprint()
        print(json.dumps(fp, indent=1, default=str) if args.json else env_mod.text(fp))
        return 0
    if args.cmd == "synth-elisa":
        from .synth_elisa import make_plate
        print(make_plate(args.out, args.seed, plant=[p for p in args.plant.split(",") if p]))
        return 0
    if args.cmd == "web":
        import uvicorn
        from .web import create_app
        cfg = agent.AgentConfig()
        cfg.base_url = args.base_url or cfg.base_url
        cfg.model = args.model or cfg.model
        agent.check_local(cfg.base_url)
        if args.parent_pid:
            _exit_with_parent(args.parent_pid)
        # the desktop app passes a per-launch token in the environment (not argv, which ps shows)
        app = create_app(args.home, cfg, cors_origins=args.cors_origin,
                         token=os.environ.get("BENCHANALYST_WEB_TOKEN") or None,
                         allowed_hosts={"127.0.0.1", "localhost"}, ui_dir=args.ui_dir)
        print(f"BioAnalyst web on http://127.0.0.1:{args.port}  (home {args.home}, model {cfg.model} at "
              f"{cfg.base_url})", flush=True)
        uvicorn.run(app, host="127.0.0.1", port=args.port)
        return 0
    if args.cmd == "kb":
        from .kb import KB
        kb = KB(Path(args.home).expanduser() / "lab.db")
        if args.action == "ingest":
            for r in args.runs:
                print(kb.ingest_run(r))
        elif args.action == "list":
            for e in kb.experiments():
                print(f"{e['id']}\t{e['assays']}\t{e['n_results']} results\t{e['title']}")
        else:
            print(json.dumps(kb.conflicts(), indent=1))
        return 0
    if args.cmd == "db":
        return _db(args)
    if args.cmd == "reproduce":
        return _reproduce(args)
    if args.cmd == "check-endpoint":
        cfg = agent.AgentConfig()
        cfg.base_url = args.base_url or cfg.base_url
        cfg.model = args.model or cfg.model
        agent.check_local(cfg.base_url)
        from openai import OpenAI
        cl = OpenAI(base_url=cfg.base_url, api_key=cfg.api_key, timeout=60)
        r = cl.chat.completions.create(model=cfg.model, messages=[{"role": "user", "content": "Say OK."}],
                                       max_tokens=2000)
        print(cfg.base_url, cfg.model, "->", repr(r.choices[0].message.content))
        return 0
    return 2


def _db(args):
    from . import connectors as C
    if args.action == "list":
        for d in C.databases():
            print(f"{d['name']:15} {d['label']:40} {'search' if d['can_search'] else 'lookup only':12} {', '.join(d['assays'])}")
        return 0
    if args.action == "search":
        res = C.search(" ".join(args.args), [x for x in (args.db or "").split(",") if x] or None, args.n)
        for name, r in res.items():
            if r.get("error"):
                print(f"[{name}] error: {r['error']}")
                continue
            print(f"[{name}] {r.get('total')} found")
            for h in r["hits"]:
                print(f"  {h['accession']:>14}  {(h['title'] or '')[:90]}  {h.get('journal') or ''} {str(h.get('date') or '')[:10]}")
        return 0
    if args.action == "resolve":
        for d, a in C.resolve(" ".join(args.args)):
            print(d, a)
        return 0
    db, acc = args.args[0], args.args[1]
    if args.action == "show":
        r = C.get(db, acc)
        print(json.dumps({k: v for k, v in r.items() if k != "extra"}, indent=1))
        for f in C.files(db, acc)[:200]:
            print(f"  {f['name'][:90]:90} {f['size'] or '?':>14} {f['assay'] or ''}")
        return 0
    got = C.fetch(db, acc, Path(args.to).expanduser(), names=args.files, max_bytes=int(args.max_gb * 1024 ** 3),
                  progress=lambda p: print(f"\r{p['file'][:50]:50} {p['bytes'] / 1e6:,.0f} MB", end="", flush=True))
    print(f"\n{got['folder']}  ({len(got['files'])} files: {', '.join(got['assays'])})")
    return 0


def _reproduce(args):
    from . import reproduce as R
    d = R.dossier(args.paper)
    p = d["paper"]
    print(f"{p['title']}\n{p.get('journal')} {str(p.get('date'))[:4]} doi:{p.get('doi')}  full text: {d['full_text']}")
    for n in d["notes"]:
        print("note:", n)
    print("\nParameters from the methods:")
    for q in d["parameters"]:
        print(f"  {q['label']:32} {q['value']!s:8}  \u201c{q['quote'][:110]}\u201d")
    for m in d["methods"]:
        if m.get("supported") is False:
            print(f"  differs: {m['value']} ({m['note']})")
    print("\nData the paper points to:")
    for x in d["datasets"]:
        print(f"  {x['db']}:{x['accession']}  {(x.get('title') or x.get('error') or '')[:80]}  files: {x.get('n_files')}")
    if not args.dataset:
        return 0
    db, acc = args.dataset.split(":", 1)
    params = {}
    for kv in args.set:
        k, v = kv.split("=", 1)
        params[k] = None if v.lower() in ("none", "") else (True if v.lower() == "true" else False if v.lower() == "false"
                                                            else float(v) if "." in v else int(v))
    prep = R.prepare(d, db, acc, Path(args.to).expanduser(), files=args.files, params=params,
                     max_bytes=int(args.max_gb * 1024 ** 3))
    out = Path(args.out) if args.out else Path(prep["folder"]) / "BenchAnalyst" / "runs" / time.strftime("%Y%m%d-%H%M%S")
    out.mkdir(parents=True, exist_ok=True)
    meta = R.run_pipeline(prep["folder"], out)
    print(f"\nrun: {out} ({'finished' if meta.get('finished') else meta.get('reason')})")
    rep = out / "REPRODUCTION.md"
    if rep.exists():
        print(rep.read_text())
    return 0


def _exit_with_parent(pid, every_s=1.0):
    """Exit as soon as process `pid` is gone (checked once a second in a daemon thread)."""
    import threading
    import time

    def watch():
        while True:
            try:
                os.kill(pid, 0)
            except ProcessLookupError:
                os._exit(0)
            except PermissionError:   # exists, owned by someone else
                pass
            if os.getppid() == 1:      # reparented: the parent died
                os._exit(0)
            time.sleep(every_s)
    threading.Thread(target=watch, daemon=True, name="exit-with-parent").start()


if __name__ == "__main__":
    sys.exit(main())
