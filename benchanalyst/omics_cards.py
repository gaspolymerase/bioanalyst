"""Results-stage finding cards for bulk RNA-seq and proteomics (finding_cards.build calls omics_cards): one card per
tested contrast, every number a citation of a stored result (n_sig, n_up, n_down, the top hit's log2 FC, CI, FDR),
the volcano panel as its figure, and the design and data-quality notes as its checks."""

import re

from .artifacts import clean_id_part
from .finding_cards import _cap, _checks_common, _ok

ASSAYS = (("bulk", "genes", "were differentially expressed", "bulkrna"),
          ("prot", "proteins", "differed in abundance", "proteomics"))


def omics_cards(ctx):
    store = ctx.store
    out = []
    for prefix, plural, verb, assay in ASSAYS:
        keys = [m.group(1) for a in store.items.values()
                for m in [re.match(rf"^{prefix}/de/([^/]+)/n_sig$", a.id)] if m and _ok(a)]
        for key in keys:
            B = f"{prefix}/de/{key}"
            tab = store.get(f"{B}/table")
            prov = (tab.provenance if tab is not None else {}) or {}
            b, _, a_ = (prov.get("contrast") or key.replace("_vs_", " vs ")).partition(" vs ")
            n_sig = store.get(f"{B}/n_sig").value
            sent = ctx.line()
            sent.c(f"{B}/n_sig", "int").t(f" {plural} {verb} in ").name(b).t(" compared with ").name(a_)
            thr = f"{B}/fdr_threshold" if _ok(store.get(f"{B}/fdr_threshold")) else None
            if _ok(store.get(f"{B}/n_up")) and _ok(store.get(f"{B}/n_down")):
                sent.t(" (").c(f"{B}/n_up", "int").t(" higher, ").c(f"{B}/n_down", "int").t(" lower")
                (sent.t("; FDR < ").c(thr, "bare").t(").") if thr else sent.t(")."))
            elif thr:
                sent.t(" (FDR < ").c(thr, "bare").t(").")
            else:
                sent.t(".")
            meth = {"voom": "limma-voom moderated t", "trend": "limma-trend moderated t",
                    "edger_ql": "edgeR quasi-likelihood F-test",
                    "nb_glm": "negative-binomial GLM, Wald test"}.get(prov.get("method"), "limma-trend moderated t"
                                                                       if prefix == "prot" else "moderated t")
            stats = ctx.line().t(meth + ", BH FDR")
            nb, na = store.get(f"{B}/n_samples_{clean_id_part(b)}"), store.get(f"{B}/n_samples_{clean_id_part(a_)}")
            if _ok(nb) and _ok(na):
                stats.t(" · n = ").c(nb.id, "int").t(" vs ").c(na.id, "int")
            if _ok(store.get(f"{B}/n_tested")):
                stats.t(f" · {plural} tested ").c(f"{B}/n_tested", "int")
            details, top = [], []
            for aid, art in store.items.items():
                m = re.match(rf"^{re.escape(B)}/([^/]+)/log2fc$", aid)
                if m and _ok(art) and _ok(store.get(f"{B}/{m.group(1)}/fdr")):
                    top.append((store.get(f"{B}/{m.group(1)}/p").value if _ok(store.get(f"{B}/{m.group(1)}/p"))
                                else 1.0, m.group(1)))
            for _, g in sorted(top)[:5]:
                G = f"{B}/{g}"
                line = ctx.line().t("log2 FC ").c(f"{G}/log2fc", "bare")
                if _ok(store.get(f"{G}/ci_low")) and _ok(store.get(f"{G}/ci_high")):
                    line.t(" (95% CI ").c(f"{G}/ci_low", "bare").t(" to ").c(f"{G}/ci_high", "bare").t(")")
                line.t(" · FDR ").c(f"{G}/fdr", "bare")
                details.append({"label": g, "parts": line.parts})
            if sorted(top):
                g0 = sorted(top)[0][1]
                stats.t(" · top: ").name(g0).t(" log2 FC ").c(f"{B}/{g0}/log2fc", "bare")
            imp = store.get(f"{B}/n_imputation_dependent")
            checks = [[{"t": f"Design {prov.get('design')}." if prov.get("design") else "Design from the sample sheet."}]]
            if _ok(imp):
                checks.append(ctx.line().c(imp.id, "int").t(" hits are significant only with imputed values "
                                                             "(sensitivity rerun without imputation).").parts)
            _checks_common(ctx, checks, [key])
            pid = f"{prefix}_volcano_{clean_id_part(key)}"
            out.append({
                "id": B, "kind": "comparison", "significant": n_sig > 0, "p": None, "assay": assay,
                "primary": True, "value_id": None, "groups": [a_, b], "sentence": _cap(sent.parts), "raw": sent.raw,
                "stats": stats.parts, "checks": checks, "details": details, "figure": ctx.figure(pid),
                "samples": [], "keywords": [b, a_, plural, "differential", "de", key], "covers": [],
            })
    return out
