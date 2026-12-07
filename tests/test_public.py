"""Connectors to public databases (offline): only allowed public hosts are reached and nothing when switched off;
accessions, DOIs and database URLs are found in text (controlled access named, not fetched); JATS full text is cut
into sections with the methods and data availability; fetch writes the files with SOURCE.json and a sheet, checks
sizes and checksums, and unpacks tar archives safely. Methods parameters are read with their sentences."""

import hashlib
import io
import json
import tarfile

import pytest

from benchanalyst import connectors as C
from benchanalyst import paper_methods as PM
from benchanalyst.connectors import base, http
from benchanalyst.connectors.literature import parse_jats


def test_only_public_hosts_and_an_off_switch(monkeypatch, tmp_path):
    monkeypatch.setenv("BENCHANALYST_HOME", str(tmp_path))
    monkeypatch.setattr(http, "_home", [None])   # an earlier test (the web app) may have set the home override
    for url in ("https://evil.example.com/x", "https://127.0.0.1:31800/v1", "file:///etc/passwd",
                "https://ebi.ac.uk.attacker.net/x"):
        with pytest.raises(http.NetError, match="refused"):
            http.get(url)
    http._check("https://www.ebi.ac.uk/europepmc/webservices/rest/search")
    http._check("https://datasets.cellxgene.cziscience.com/x.h5ad")
    with pytest.raises(http.NetError, match="refused"):
        http._check("https://bucket.s3.amazonaws.com/x")                       # only as a redirect target
    http._check("https://bucket.s3.amazonaws.com/x", redirect=True)
    monkeypatch.setenv("BENCHANALYST_OFFLINE", "1")
    with pytest.raises(http.NetError, match="switched off"):
        http.get("https://www.ebi.ac.uk/europepmc/webservices/rest/search")
    monkeypatch.delenv("BENCHANALYST_OFFLINE")
    (tmp_path / "config.json").write_text(json.dumps({"public_data": {"enabled": False}}))
    assert not http.enabled()


DATA_AVAIL = ("Processed data are at cellxgene https://cellxgene.cziscience.com/collections/8191c283-0816-424b-9b61-"
              "c3e1d6258a77 and Zenodo (https://zenodo.org/record/6578047); raw reads in GEO (GSE96583) and "
              "ArrayExpress E-MTAB-7407, ENA PRJNA437866; proteomics PXD012345; images S-BIAD634 and idr0021; flow "
              "FR-FCM-ZZPH; controlled-access genotypes at EGAS00001004321 and dbGaP phs000123.v1.p1. "
              "See also doi:10.6084/m9.figshare.11981034 and the paper 10.1038/s41586-022-05060-x.")


def test_resolve_finds_every_database_and_controlled_access():
    got = C.resolve(DATA_AVAIL)
    for want in [("cellxgene", "8191c283-0816-424b-9b61-c3e1d6258a77"), ("zenodo", "6578047"), ("geo", "GSE96583"),
                 ("arrayexpress", "E-MTAB-7407"), ("ena", "PRJNA437866"), ("pride", "PXD012345"),
                 ("bioimage", "S-BIAD634"), ("idr", "idr0021"), ("flowrepository", "FR-FCM-ZZPH"),
                 ("figshare", "11981034"), ("controlled", "EGAS00001004321"), ("controlled", "phs000123.v1.p1")]:
        assert want in got, want
    assert C.controlled_note("EGAS00001004321").startswith("EGA")
    assert base.assay_of("a/b/matrix.mtx.gz") == "scrna" and base.assay_of("x.FCS") == "flow"
    assert base.assay_of("plate.ome.tiff") == "images"


JATS = b"""<article><front><article-meta><title-group><article-title>A test atlas</article-title></title-group>
<abstract><p>We profiled 12,345 cells from 4 donors.</p></abstract></article-meta></front>
<body><sec sec-type="results"><title>Results</title><p>Clustering found 14 clusters and 9 cell types.</p></sec>
<sec sec-type="methods"><title>Methods</title><sec><title>scRNA-seq analysis</title>
<p>Reads were processed with Cell Ranger v6.1. Cells were removed if they had fewer than 200 genes or more than 6,000
genes, or more than 10% mitochondrial reads.</p><list><list-item><p>Doublets were removed with Scrublet.</p></list-item></list>
<p>The top 2,000 highly variable genes were used for PCA, the first 30 PCs for a kNN graph with 15 neighbours, and
Leiden clustering at a resolution of 0.8. Batches were integrated with Harmony.</p></sec></sec></body>
<back><sec sec-type="data-availability"><title>Data availability</title><p>Data are in GEO under GSE96583.</p></sec></back></article>"""


def test_jats_sections_and_methods_parameters():
    ft = parse_jats(JATS)
    kinds = {s["kind"] for s in ft["sections"]}
    assert {"abstract", "results", "methods", "data"} <= kinds and ft["title"] == "A test atlas"
    assert "GSE96583" in ft["data_availability"]
    assert any("Scrublet" in s["text"] for s in ft["sections"] if s["kind"] == "methods")    # <list> kept
    p = {x["key"]: x for x in PM.scrna_parameters(ft["sections"])}
    assert p["min_genes"]["value"] == 200 and p["max_genes"]["value"] == 6000 and p["max_pct_mito"]["value"] == 10
    assert p["n_hvg"]["value"] == 2000 and p["n_pcs"]["value"] == 30 and p["n_neighbors"]["value"] == 15
    assert p["resolution"]["value"] == 0.8 and p["remove_doublets"]["value"] is True
    assert "fewer than 200 genes" in p["min_genes"]["quote"] and p["min_genes"]["setting"] == "scrna.min_genes"
    m = {x["value"]: x for x in PM.scrna_methods(ft["sections"])}
    assert m["Harmony"]["supported"] is False and m["Scrublet"]["supported"] is True and m["Leiden"]["supported"]
    cl = {(c["what"], c["value"]) for c in PM.claims(ft["sections"])}
    assert {("cells", 12345), ("donors", 4), ("clusters", 14), ("cell types", 9)} <= cl


@pytest.mark.parametrize("sent,want", [
    ("We discarded nuclei with less than 300 genes and less than 500 UMIs, and with more than 5% of mitochondrial reads.",
     {"min_genes": 300, "min_counts": 500, "max_pct_mito": 5}),
    ("We retained cells with at least 500 UMIs and between 200 and 6000 genes.", {"min_counts": 500, "min_genes": 200, "max_genes": 6000}),
    ("Cells were filtered with subset(nFeature_RNA > 200 & nFeature_RNA < 2500 & percent.mt < 5).",
     {"min_genes": 200, "max_genes": 2500, "max_pct_mito": 5}),
    ("Only cells expressing more than 1,000 genes were kept.", {"min_genes": 1000}),
    ("Cells that had fewer than 1,000 UMIs or greater than 15,000 UMIs, as well as cells that contained greater than 20% "
     "of reads from mitochondrial genes, were removed. Cells that expressed more than 75 genes per 100 UMIs were also "
     "filtered out.", {"min_counts": 1000, "max_counts": 15000, "max_pct_mito": 20, "max_genes": None}),
    ("sc.pp.filter_cells(adata, min_genes=250); clustering with sc.tl.leiden(resolution=1.2) on n_pcs=40.",
     {"min_genes": 250, "resolution": 1.2, "n_pcs": 40}),
])
def test_threshold_sentences(sent, want):
    got = {x["key"]: x["value"] for x in PM.scrna_parameters([{"title": "Methods", "kind": "methods", "text": "single-cell analysis. " + sent}])}
    for k, v in want.items():
        assert got.get(k) == v, (k, got)


class _Fake(base.Connector):
    name, label = "fakedb", "Fake database"

    def __init__(self, files):
        self._files = files

    def get(self, accession):
        return base.record("fakedb", accession, title="Fake dataset", doi="10.1/xyz", license="CC BY 4.0")

    def files(self, accession):
        return self._files


def _tar(entries):
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w") as tf:
        for name, data in entries:
            ti = tarfile.TarInfo(name)
            ti.size = len(data)
            tf.addfile(ti, io.BytesIO(data))
    return buf.getvalue()


def test_fetch_writes_provenance_checks_and_unpacks_safely(monkeypatch, tmp_path):
    payloads = {"https://zenodo.org/a.fcs": b"FCS3.0 fake", "https://zenodo.org/b.tar":
                _tar([("ok/matrix.mtx", b"%%MatrixMarket"), ("../escape.txt", b"no")])}
    files = [base.file("a.fcs", "https://zenodo.org/a.fcs", len(payloads["https://zenodo.org/a.fcs"]),
                       md5=hashlib.md5(payloads["https://zenodo.org/a.fcs"]).hexdigest()),
             base.file("b.tar", "https://zenodo.org/b.tar", len(payloads["https://zenodo.org/b.tar"]))]

    def fake_download(url, dest, size=None, md5=None, sha256=None, progress=None, max_bytes=None, timeout=120):
        data = payloads[url]
        if md5 and hashlib.md5(data).hexdigest() != md5:
            raise http.NetError("md5 differs")
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(data)
        return {"path": str(dest), "size": len(data), "md5": hashlib.md5(data).hexdigest(),
                "sha256": hashlib.sha256(data).hexdigest()}
    monkeypatch.setattr(http, "download", fake_download)
    monkeypatch.setitem(base.REGISTRY, "fakedb", _Fake(files))
    got = C.fetch("fakedb", "X1", tmp_path)
    folder = tmp_path / "fakedb_X1"
    src = json.loads((folder / "SOURCE.json").read_text())
    assert src["doi"] == "10.1/xyz" and {f["name"] for f in src["files"]} == {"a.fcs", "b.tar"}
    assert all(f["sha256"] for f in src["files"]) and "flow" in got["assays"]
    assert (folder / "b" / "ok" / "matrix.mtx").exists() and not (tmp_path / "escape.txt").exists()
    assert "Fake dataset" in (folder / "experiment.md").read_text()
    with pytest.raises(http.NetError, match="more than"):
        C.fetch("fakedb", "X1", tmp_path / "small", max_bytes=10)
    with pytest.raises(http.NetError, match="no file"):
        C.fetch("fakedb", "X1", tmp_path, names=["nope.fcs"])


def test_registry_lists_the_databases():
    names = {d["name"] for d in C.databases()}
    assert {"europepmc", "pubmed", "crossref", "biorxiv", "geo", "cellxgene", "arrayexpress", "bioimage", "ena", "pride",
            "scea", "zenodo", "figshare", "idr", "hca", "immport", "flowrepository"} <= names
