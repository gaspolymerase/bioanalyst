"""API routes for the redesigned Results page (finding cards) and Settings page (grouped lists).

    GET  /api/runs/{jid}/findings         the run's finding cards (finding_cards.build), with any accepted rewording
    POST /api/runs/{jid}/findings/reword  ask the configured model to reword the sentences; numbers stay citations
    GET  /api/settings/layout             where each lab setting sits on the Settings page (settings_layout)

Registered from web.create_app with `register(app, ...)`. No route here changes a stored result.
"""

import json
from pathlib import Path

from fastapi import HTTPException

from . import finding_cards as fc
from . import settings_layout

WORDING = "finding_wording.json"        # accepted rewording of the sentences, {card id: raw sentence with [[ids]]}


def _read(p, default=None):
    try:
        return json.loads(Path(p).read_text())
    except (OSError, json.JSONDecodeError, ValueError):
        return default


def register(app, *, job_or_404, final_figures, client, cfg):
    """job_or_404(jid) -> job with out_dir; final_figures(jid) -> panels.json meta (drawn when missing or stale);
    client() -> an OpenAI-compatible client or None (then one is made for cfg.base_url)."""

    def cards_for(jid):
        out = job_or_404(jid).out_dir
        if not (out / "artifacts.json").exists():
            return out, {"ready": False, "findings": [], "notes": [], "question": None}
        try:
            panels = final_figures(jid)
        except HTTPException:
            panels = None
        except Exception:  # noqa: BLE001 - the cards still show without their figures
            panels = None
        res = fc.build(out, panels=panels)
        saved = _read(out / WORDING, {}) or {}
        if saved and res["findings"]:
            store = fc.load_store(out)
            for c in res["findings"]:
                raw = saved.get(c["id"])
                if raw and fc.check_reworded(raw, c, store)[0]:      # dropped when the numbers behind it changed
                    c["computed_sentence"] = c["sentence"]
                    c["sentence"] = fc.parts_from_raw(raw, c["sentence"])
                    c["raw"], c["reworded"] = raw, True
        return out, res

    @app.get("/api/runs/{jid}/findings")
    def run_findings(jid: str):
        """Results stage: one card per conclusion, every number a citation of a stored value."""
        return cards_for(jid)[1]

    @app.post("/api/runs/{jid}/findings/reword")
    def reword_findings(jid: str):
        """The model rewords the sentences; a new wording is kept only if it cites exactly the same stored values and
        writes no other number (report.check). Without a model, or for a bad answer, the computed wording stays."""
        out, res = cards_for(jid)
        if not res.get("findings"):
            return {**res, "kept": {}}
        for c in res["findings"]:                     # reword from the computed sentence, not an earlier rewording
            if c.get("computed_sentence"):
                c["sentence"] = c.pop("computed_sentence")
                c["raw"] = fc.raw_of(c["sentence"])
                c.pop("reworded", None)
        cl = client()
        if cl is None:
            from . import agent as agent_mod
            try:
                agent_mod.check_local(cfg.base_url)
            except agent_mod.RemoteEndpointRefused as e:
                raise HTTPException(400, str(e)) from None
            from openai import OpenAI
            cl = OpenAI(base_url=cfg.base_url, api_key=cfg.api_key, timeout=120, max_retries=0)

        def complete(prompt):
            r = cl.chat.completions.create(model=cfg.model, messages=[{"role": "user", "content": prompt}],
                                           temperature=0)
            return r.choices[0].message.content
        store = fc.load_store(out)
        res, kept = fc.reword(res, store, complete)
        accepted = {c["id"]: c["raw"] for c in res["findings"] if c.get("reworded")}
        (out / WORDING).write_text(json.dumps(accepted, indent=1))
        return {**res, "kept": kept}

    @app.get("/api/settings/layout")
    def settings_page_layout():
        return settings_layout.layout()
