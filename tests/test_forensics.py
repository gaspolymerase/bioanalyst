"""Checks on the uploaded data itself (forensics.py): quiet on clean synthetic data, and each screen fires on a planted
copy, an impossible mean, substituted non-detects, a digit preference or a copied image region."""

import csv
import shutil

import numpy as np
import pytest
import tifffile

from benchanalyst import forensics, verifier
from benchanalyst import tools as T
from benchanalyst.findings import DATA_QUALITY


def _rows(p):
    return list(csv.reader(open(p)))


def _write(p, rows):
    csv.writer(open(p, "w", newline="")).writerows(rows)


def _codes(d, **kw):
    return {f.code: f for f in forensics.scan(d, **kw)}


@pytest.fixture(scope="module")
def clean(tmp_path_factory):
    from benchanalyst import synth_elisa, synth_ihc, synth_multiplex, synth_qpcr, synth_westernblot
    base = tmp_path_factory.mktemp("clean")
    synth_elisa.make_plate(base / "elisa", seed=1)
    synth_qpcr.make_run(base / "qpcr", seed=1)
    synth_multiplex.make_plate(base / "mplex", seed=1, fmt="long", plant=())
    synth_multiplex.make_plate(base / "xponent", seed=1, fmt="xponent", plant=())
    synth_ihc.make_images(base / "ihc", seed=1, n_images=4)
    synth_westernblot.make_blot(base / "wb", seed=1)
    return base


def _copy(clean, name, tmp_path):
    d = tmp_path / name
    shutil.copytree(clean / name, d)
    return d


@pytest.mark.parametrize("name", ["elisa", "qpcr", "mplex", "xponent", "ihc", "wb"])
def test_quiet_on_clean_synthetic_data(clean, name):
    assert forensics.scan(clean / name) == []


def test_plate_block_copied(clean, tmp_path):
    d = _copy(clean, "elisa", tmp_path)
    rows = _rows(d / "plate.csv")
    top = next(i for i, r in enumerate(rows) if r and r[0] == "A")
    for k in range(2):
        for c in (4, 5, 6):
            rows[top + 4 + k][c] = rows[top + 2 + k][c]
    _write(d / "plate.csv", rows)
    f = _codes(d)["forensics.plate_block_copied"]
    assert f.severity == "warn" and "C4:D6" in f.message and "E4:F6" in f.message


def test_copied_run_of_values(clean, tmp_path):
    d = _copy(clean, "qpcr", tmp_path)
    rows = _rows(d / "results.csv")
    h = next(i for i, r in enumerate(rows) if r and r[0] == "Well")
    ct = rows[h].index("CT")
    for k in range(10):
        rows[h + 60 + k][ct] = rows[h + 20 + k][ct]
    _write(d / "results.csv", rows)
    f = _codes(d)["forensics.copied_block"]
    assert "column 'CT'" in f.message and "(10 values)" in f.message


def test_identical_replicates(clean, tmp_path):
    d = _copy(clean, "qpcr", tmp_path)
    rows = _rows(d / "results.csv")
    h = next(i for i, r in enumerate(rows) if r and r[0] == "Well")
    ct = rows[h].index("CT")
    body = rows[h + 1:]
    key = (body[0][2], body[0][3])
    idx = [i for i, r in enumerate(body) if (r[2], r[3]) == key]
    assert len(idx) >= 3
    for i in idx[1:]:
        body[i][ct] = body[idx[0]][ct]
    _write(d / "results.csv", rows)
    f = _codes(d)["forensics.replicates_too_similar"]
    assert f.severity in ("info", "warn") and body[idx[0]][ct] in f.message


def test_duplicate_record_with_other_label(clean, tmp_path):
    d = _copy(clean, "xponent", tmp_path)
    p = next(d.glob("*_xponent.csv"))
    rows = _rows(p)
    src = next(r for r in rows if len(r) > 2 and r[1] == "S01")
    dst = next(r for r in rows if len(r) > 2 and r[1] == "S05")
    dst[2:-1] = src[2:-1]                     # the analytes copied, the bead count left alone
    _write(p, rows)
    f = _codes(d)["forensics.duplicate_rows"]
    assert "S01" in f.message and "S05" in f.message


def test_duplicate_column(tmp_path):
    rng = np.random.default_rng(0)
    vals = rng.lognormal(3, 1, size=(40, 4)).round(3)
    rows = [["sample", "a", "b", "c", "d"]] + [[f"s{i}"] + [str(v) for v in r] for i, r in enumerate(vals)]
    for r in rows[1:]:
        r[4] = r[2]
    _write(tmp_path / "t.csv", rows)
    f = _codes(tmp_path)["forensics.duplicate_columns"]
    assert "'b'" in f.message and "'d'" in f.message


def test_terminal_digit_preference(clean, tmp_path):
    d = _copy(clean, "mplex", tmp_path)
    p = next(d.glob("*_long.csv"))
    rows = _rows(p)
    j = rows[0].index("MFI")
    rng = np.random.default_rng(1)
    probs = np.array([4, 1, 1, 6, 1, 3, 1, 6, 1, 1], float)
    for r in rows[1:]:
        if "." in r[j] and len(r[j].replace(".", "").lstrip("0")) >= 3:
            r[j] = r[j][:-1] + str(rng.choice(10, p=probs / probs.sum()))
    _write(p, rows)
    f = _codes(d)["forensics.terminal_digits"]
    assert "MFI" in f.message


def test_terminal_digits_quiet_on_stripped_trailing_zeros(tmp_path):
    """10.4 printed for 10.40: 0 is never a last digit; the test then uses 1-9 only."""
    rng = np.random.default_rng(2)
    vals = rng.uniform(10, 99, 2000).round(2)
    rows = [["id", "value"]] + [[f"x{i}", repr(float(v))] for i, v in enumerate(vals)]
    _write(tmp_path / "t.csv", rows)
    assert "forensics.terminal_digits" not in _codes(tmp_path)


def test_constant_substitution(clean, tmp_path):
    d = _copy(clean, "mplex", tmp_path)
    p = next(d.glob("*_long.csv"))
    rows = _rows(p)
    j = rows[0].index("MFI")
    low = sorted(range(1, len(rows)), key=lambda i: float(rows[i][j]))[:80]
    for i in low:
        rows[i][j] = "2.5"
    _write(p, rows)
    f = _codes(d)["forensics.constant_substitution"]
    assert f.severity == "warn" and "2.5" in f.message
    # the sheet names the value (LLOQ 5, substituted LLOQ/2): still reported, as info
    assert _codes(d, sheet_text="Values below the LLOQ of 5 pg/mL were set to LLOQ/2.")[
        "forensics.constant_substitution"].severity == "info"


def test_grim(tmp_path):
    _write(tmp_path / "summary.csv", [["group", "measure", "mean", "sd", "n"],
                                      ["control", "colony count", "23.43", "4.1", "7"],
                                      ["drug", "colony count", "17.47", "3.2", "7"],
                                      ["drug2", "colony count", "12.86", "2.0", "7"]])
    f = _codes(tmp_path)["forensics.grim_inconsistent"]
    assert "17.47" in f.message and "23.43" not in f.message
    assert forensics._grim_ok(23.43, 7, 2) and not forensics._grim_ok(17.47, 7, 2)


def test_near_duplicate_image(clean, tmp_path):
    from PIL import Image
    d = _copy(clean, "ihc", tmp_path)
    tifs = sorted(d.glob("*.tif"))
    a = tifffile.imread(tifs[0]).astype(float)
    Image.fromarray(np.clip(np.fliplr(a) * 0.9 + 12, 0, 255).astype(np.uint8)).save(d / (tifs[-1].stem + ".png"))
    tifs[-1].unlink()
    f = _codes(d)["forensics.near_duplicate_image"]
    assert "flipped left-right" in f.message and tifs[0].name in f.samples


def test_copy_move_and_shared_region(clean, tmp_path):
    d = _copy(clean, "ihc", tmp_path)
    tifs = sorted(d.glob("*.tif"))
    a = tifffile.imread(tifs[0]).copy()
    a[300:364, 300:364] = a[40:104, 60:124]
    tifffile.imwrite(tifs[0], a)
    b = tifffile.imread(tifs[1]).copy()
    b[200:296, 100:196] = tifffile.imread(tifs[2])[120:216, 260:356]
    tifffile.imwrite(tifs[1], b)
    found = forensics.scan(d)
    cm = next(f for f in found if f.code == "forensics.copy_move")
    assert cm.samples == [tifs[0].name]
    bx, by = cm.evidence["box_a"][:2], cm.evidence["box_b"][:2]
    assert {tuple(bx), tuple(by)} == {(60, 40), (300, 300)}
    sh = next(f for f in found if f.code == "forensics.region_shared")
    assert set(sh.samples) == {tifs[1].name, tifs[2].name}


def test_copy_move_not_aligned_to_the_reduction_grid(tmp_path):
    """A large image is reduced before matching; a copy at an odd offset still matches in some pair of phases."""
    from scipy.ndimage import gaussian_filter
    rng = np.random.default_rng(0)
    a = gaussian_filter(rng.random((1400, 1400)), 6) * 3000 + rng.normal(0, 30, (1400, 1400)) + 500
    a[901:1061, 701:861] = a[200:360, 150:310]
    tifffile.imwrite(tmp_path / "big.tif", a.astype(np.uint16))
    f = _codes(tmp_path)["forensics.copy_move"]
    assert f.evidence["box_b"][:2] == [701, 901] or f.evidence["box_a"][:2] == [701, 901]


def test_western_blot_bands_are_not_copies(clean):
    """Bands drawn with the same shape in several lanes (each with its own noise) are not a copied region."""
    assert not [f for f in forensics.scan(clean / "wb") if f.code == "forensics.copy_move"]


def test_preflight_and_verify(clean, tmp_path):
    d = _copy(clean, "elisa", tmp_path)
    rows = _rows(d / "plate.csv")
    top = next(i for i, r in enumerate(rows) if r and r[0] == "A")
    for c in range(1, 6):
        rows[top + 6][c] = rows[top][c]
    _write(d / "plate.csv", rows)
    ws = T.Workspace(d, tmp_path / "out")
    found = verifier.preflight(ws)
    assert any(f.code == "forensics.plate_block_copied" for f in found)
    assert forensics.verify_hook in verifier.VERIFY_HOOKS
    keys = {ws.findings.key(f) for f in ws.findings.items}
    verifier.verify(ws)
    assert {ws.findings.key(f) for f in ws.findings.items if f.code.startswith("forensics.")} <= keys
    f = next(f for f in ws.findings.items if f.code == "forensics.plate_block_copied")
    assert f.code in DATA_QUALITY and f.severity == "warn"
    assert "wells" in f.message and "check whether" in f.message.lower()


def test_assay_duplicate_supersedes_pixel_duplicate(clean, tmp_path):
    from benchanalyst.findings import Finding
    d = _copy(clean, "ihc", tmp_path)
    tifs = sorted(d.glob("*.tif"))
    a = tifffile.imread(tifs[0])
    tifffile.imwrite(tifs[1], a, description="re-saved")     # same pixels, other bytes
    ws = T.Workspace(d, tmp_path / "out")
    verifier.preflight(ws)
    dup = next(f for f in ws.findings.items if f.code == "forensics.duplicate_image")
    ws.findings.acknowledged[ws.findings.key(dup)] = "excluded the copy"
    ws.findings.add(Finding("ihc.duplicate_image", "block", "identical pixels", [tifs[0].stem, tifs[1].stem]))
    verifier.verify(ws)
    assert not [f for f in ws.findings.items if f.code == "forensics.duplicate_image"]
    assert "excluded the copy" in ws.findings.acknowledged.values()


def test_omics_duplicate_sample_supersedes_duplicate_column(tmp_path):
    from benchanalyst import synth_bulkrna
    from benchanalyst.findings import Finding
    d = tmp_path / "bulk"
    synth_bulkrna.make_counts(d, plant=("duplicate",))
    ws = T.Workspace(d, tmp_path / "out")
    verifier.preflight(ws)
    col = next(f for f in ws.findings.items if f.code == "forensics.duplicate_columns")
    ws.findings.acknowledged[ws.findings.key(col)] = "dropped the copy"
    ws.findings.add(Finding("bulkrna.duplicate_samples", "block", "identical", ["cont1", "cont1b"]))
    verifier.verify(ws)
    assert not [f for f in ws.findings.items if f.code == "forensics.duplicate_columns"]
    assert ws.findings.acknowledged.get("bulkrna.duplicate_samples:cont1,cont1b") == "dropped the copy"


def test_audit_screens_the_input_data(clean, tmp_path):
    """bioanalyst audit runs the same screens on the data folder: a copied block of wells is a REVIEW item, clean data
    adds nothing."""
    from benchanalyst import audit
    d = _copy(clean, "elisa", tmp_path)
    run = tmp_path / "run"
    run.mkdir()
    R = audit._Reasons()
    assert audit.check_input_data(run, d, "", R) == [] and not R.items
    rows = _rows(d / "plate.csv")
    top = next(i for i, r in enumerate(rows) if r and r[0] == "A")
    for k in range(2):
        for c in (4, 5, 6):
            rows[top + 4 + k][c] = rows[top + 2 + k][c]
    _write(d / "plate.csv", rows)
    R = audit._Reasons()
    found = audit.check_input_data(run, d, "", R)
    assert [f["code"] for f in found] == ["forensics.plate_block_copied"]
    assert R.items[0]["level"] == "REVIEW" and "not acknowledged in the run" in R.items[0]["text"]


def _sectioned_export(vals, sections):
    """A multi-section instrument export (xPONENT style): a "DataType:" marker row, a header, the wells, a blank."""
    rows = [["Program", "xPONENT"], []]
    for name, block in zip(sections, vals):
        rows += [["DataType:", name], ["Location", "Sample", "IL6", "TNF", "Total Events"]]
        rows += [[f"{i + 1}(1,A{i + 1})", f"S{i}"] + [str(v) for v in r] for i, r in enumerate(block)]
        rows.append([])
    return rows


def test_repeats_between_sections_of_one_export_are_the_format(tmp_path):
    rng = np.random.default_rng(3)
    med = rng.lognormal(5, 1, size=(30, 2)).round(1)
    events = rng.integers(300, 900, size=(30, 1))
    blocks = [np.hstack([med, events]), np.hstack([(med * 1.07).round(1), events]), np.hstack([med, events])]
    _write(tmp_path / "x.csv", _sectioned_export(blocks, ["Median", "Mean", "Trimmed Median"]))
    codes = _codes(tmp_path)
    assert not {"forensics.duplicate_columns", "forensics.copied_block"} & set(codes)
    # a copy inside one section is still reported
    blocks[1][:, 1] = blocks[1][:, 0]
    _write(tmp_path / "x.csv", _sectioned_export(blocks, ["Median", "Mean", "Trimmed Median"]))
    assert "forensics.duplicate_columns" in _codes(tmp_path)


# ------------------------------------------------------------------ channels of one field, tiles of one scan
def _texture(seed, shape=(1400, 1400), sigma=2.0):
    from scipy.ndimage import gaussian_filter
    rng = np.random.default_rng(seed)
    s = gaussian_filter(rng.random(shape), sigma)
    return (s - s.min()) / (s.max() - s.min()), rng


def test_channel_tokens_in_file_names():
    key = forensics._channel_key
    assert key("r02c03f01p01-ch1sk1fk1fl1.tiff")[0] == key("r02c03f01p01-ch5sk1fk1fl1.tiff")[0]
    assert key("r02c03f01p01-ch1sk1fk1fl1.tiff")[0] != key("r02c09f01p01-ch1sk1fk1fl1.tiff")[0]   # c03/c09: column
    assert key("P1_A01_T0001F001L01A02Z01C02.tif")[0] == key("P1_A01_T0001F001L01A03Z02C03.tif")[0]  # Yokogawa
    pairs = forensics._channel_pairs(["s1_w1.tif", "s1_w2.tif", "s2_w1.tif", "DAPI/f1.tif", "GFP/f1.tif",
                                      "x_c0.tif", "x_c1.tif", "img C=0.tif", "img C=1.tif", "f1_OrigDNA.tif",
                                      "f1_OrigER.tif", "H20_Layer1_t1.tif", "H20_Layer1_t2.tif"])
    assert pairs == {("s1_w1.tif", "s1_w2.tif"), ("DAPI/f1.tif", "GFP/f1.tif"), ("x_c0.tif", "x_c1.tif"),
                     ("img C=0.tif", "img C=1.tif"), ("f1_OrigDNA.tif", "f1_OrigER.tif")}
    assert key("H20_Layer1_t1.tif") is None and key("Batch1_plate.tif") is None
    # planes of a stack and frames of a series saved as files: their fine grain correlates like a re-save's
    assert forensics._channel_pairs(["stack_z01.tif", "stack_z02.tif", "r01c01f01p01-ch1sk1fk1fl1.tiff",
                                     "r01c01f01p02-ch1sk1fk1fl1.tiff", "mov_t001.tif", "mov_t002.tif"]) == {
        ("stack_z01.tif", "stack_z02.tif"), ("mov_t001.tif", "mov_t002.tif"),
        ("r01c01f01p01-ch1sk1fk1fl1.tiff", "r01c01f01p02-ch1sk1fk1fl1.tiff")}


def test_channels_of_one_field_are_not_near_duplicates(tmp_path):
    """Two stains of the same cells share their fine grain (r ~ 1 here, up to 0.97 on Cell Painting fields): under
    neutral names they are reported as one image, as channels of one field they are not, unless pixel-identical."""
    from scipy.ndimage import gaussian_filter
    s, rng = _texture(4, (600, 600))
    c1 = (s * 3000 + rng.normal(0, 20, s.shape) + 300).astype(np.uint16)
    c2 = ((0.6 * s + 1.2 * gaussian_filter(rng.random(s.shape), 8)) * 2500 + rng.normal(0, 20, s.shape)
          + 200).astype(np.uint16)
    tifffile.imwrite(tmp_path / "a.tif", c1)
    tifffile.imwrite(tmp_path / "b.tif", c2)
    assert "forensics.near_duplicate_image" in _codes(tmp_path)
    for p in tmp_path.iterdir():
        p.unlink()
    tifffile.imwrite(tmp_path / "well1_ch1.tif", c1)
    tifffile.imwrite(tmp_path / "well1_ch2.tif", c2)
    info = {}
    assert forensics.scan(tmp_path, report=info) == [] and info["same_field_pairs_not_compared"] == 1
    tifffile.imwrite(tmp_path / "well1_ch2.tif", c1, description="saved again")
    f = _codes(tmp_path)["forensics.duplicate_image"]
    assert f.severity == "warn" and "two channels or planes of one field" in f.message


def _scene():
    s, rng = _texture(8)
    return (s * 3000 + rng.normal(0, 30, s.shape) + 500).astype(np.uint16)


def test_overlapping_tiles_are_info_not_a_copy(tmp_path):
    """Neighbouring tiles cut from one scan share the strip at their facing borders (offset not aligned to the
    reduction grid): forensics.tile_overlap (info), no warn."""
    a = _scene()
    tifffile.imwrite(tmp_path / "slide_t1.tif", a[0:700, 0:700])
    tifffile.imwrite(tmp_path / "slide_t2.tif", a[9:709, 521:1221])
    found = forensics.scan(tmp_path)
    assert [f.code for f in found] == ["forensics.tile_overlap"]
    f = found[0]
    assert f.severity == "info" and "neighbouring tiles" in f.message
    assert f.evidence["box_a"][0] in range(505, 537) and f.evidence["offset_px"] == [-521, -9]


def test_region_pasted_between_tiles_or_same_field_stays_a_warn(tmp_path):
    a = _scene()
    t1, t2 = a[0:700, 0:700].copy(), a[700:1400, 700:1400]
    t1[301:397, 255:351] = t2[120:216, 433:529]       # pasted away from the borders, odd offset
    tifffile.imwrite(tmp_path / "slide_t1.tif", t1)
    tifffile.imwrite(tmp_path / "slide_t2.tif", t2)
    assert _codes(tmp_path)["forensics.region_shared"].severity == "warn"
    for p in tmp_path.iterdir():
        p.unlink()
    tifffile.imwrite(tmp_path / "field_A.tif", a[0:700, 0:700])
    tifffile.imwrite(tmp_path / "field_B.tif", a[0:700, 21:721])     # the same field shifted by 3% of the side
    f = _codes(tmp_path)["forensics.region_shared"]
    assert f.severity == "warn" and "almost the same field" in f.message
