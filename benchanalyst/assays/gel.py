"""DNA gels (agarose, PAGE): lanes, bands, a ladder fit, band sizes in bp, genotype calls, digest checks.

The model decides what to run; this module computes every number. A gel image is described to the model as numbers
(size, bit depth, polarity, lanes, band rows, sizes), never as pixels. Most of the image handling is the western blot
module's (assays/westernblot.py): reading (TIFF 8/16-bit, PNG, JPG), polarity detection and inversion (dark bands on
a light background are inverted against the bit-depth ceiling so more DNA = larger value), the lane grid fitted to the
column profile (`find_lane_grid`), lane profiles and the display image used by the review card.

Reading. 8-bit and JPEG images are flagged as non-quantitative (gel.non_quantitative): sizes are unaffected, band
intensities (relative amounts, het allele ratios) are approximate.

Lanes. Detected on a regular grid from the column profile (n_lanes from the sheet keeps empty lanes, e.g. a clean
no-template control, in place) or given as boundaries. A lane count that does not fit the profile, or lane labels
from the sheet that do not match the lanes found, is a finding (gel.lane_count_mismatch). Lanes whose centre drifts
sideways between the top and the bottom of the gel are tilted (gel.tilted_lanes; boxes are axis-aligned). Strips
at the image sides that are no lane are left out of the lane search first (`find_edge_borders`): the tray or cassette
edge (brighter than the gel in 90% of the rows, a sharp inner edge, no band structure) and the dark area outside the
gel (gel.lanes_border_excluded, info, with the columns; borders='keep' turns it off). Given lane boundaries that lie
mostly on such a strip are a finding (gel.lane_on_border).

Bands. Each lane's row profile (mean over the central LANE_WIDTH_FRAC of the lane) has a rolling-ball baseline
removed (a morphological opening); bands are peaks with a prominence of at least SNR_MIN times the profile noise
(median absolute second difference) and MIN_REL_PROM of the gel's strongest sample band; the row is refined to
sub-pixel by a parabola through the top three points. A peak much broader than the typical band (DOUBLET_FWHM_RATIO)
is tested as a doublet: two Gaussians of a shared width are fitted and kept when they are at least one sigma apart,
both carry at least 15% of the pair, and they explain the peak clearly better than one Gaussian (doublets otherwise
stay one band, flagged 'broad'). Intensity = background-subtracted area of the band (rows within one FWHM of the
peak, summed over the lane's columns; a resolved doublet's from its fitted Gaussians), in raw units; each band's
share of its lane's band signal is reported for relative amounts. Wells (a peak at the same row near the top in
most lanes, above the ladder) are not bands. Bands with more than SATURATED_PCT of their pixels at the bit-depth
ceiling (or the image maximum) are saturated: sized, but no intensity (gel.saturated_band).

Ladder. Ladders are data (gel_ladders.json: vendor-published band lists with their source URLs; a few entered from
the vendor's list without re-reading its page say so). A ladder named in the sheet ('1 kb Plus DNA Ladder (NEB)',
'GeneRuler 100 bp Plus', 'DL2000', a catalog number) is resolved to one of them; a name without a vendor uses the
default for that kind and says so (gel.ladder_assumed); custom sizes are accepted. A ladder not named at all: every
ladder in the table is matched and the best fit is named (gel.ladder_assumed, with the ranking); another that fits about
as well but sizes the lane differently makes it gel.ladder_ambiguous. Sourcing: from the tools, a ladder (name, sizes_bp
or top_band_bp) must be recorded in the data folder's text (sheet, notes, metadata, file names) or come with a
ladder_source (gel.ladder_unsourced otherwise), and an unnamed ladder is not sized from its best fit alone, however
clear the margin (gel.ladder_assumed blocks); either way sizes are withheld as for an ambiguous ladder (one size per
candidate reading). ladder='best_fit' opts into the best fit on purpose (a module or API caller).
Observed ladder peaks are matched to the expected sizes by an order-preserving alignment that tolerates missing
bands (run off the top or bottom of the gel, too faint) and extra peaks (wells, smudges): candidate alignments from
pairs of anchors are refined by a quadratic fit of row against log10(bp) and a monotone one-to-one matching. The score:
bands matched, less strong peaks left unexplained inside the run and ladder bands skipped, less a penalty for a kinked
curve (only when the spacing per log unit also fails to rise and fall like a sigmoid's: the ends of a ladder bend
naturally), plus up to 0.75 per vendor reference band (brighter by design) on a peak brighter than its neighbours and
minus as much for one on a fainter peak. This keeps a short run, whose top bands ran off, from being read with the top
visible band as the ladder's largest. Another alignment that names the peaks differently and scores within 0.5 (within
1 when the lead does not rest on the reference bands), or a reference band on a faint peak, is gel.ladder_ambiguous;
top_band_bp (the size of the top band seen) settles it. Sizes closer than 4% (e.g. NEB's 500/517 bp) co-migrate and
count as one band. A ladder with fewer than LADDER_MIN_MATCH of its bands in range matched is not recognised (block: no
sizes).

Fit. log10(bp) against migration, locally: 'pchip' (default; a monotone cubic spline, Fritsch-Carlson, through the
ladder points), 'southern' (Elder and Southern's local reciprocal method: (L - L0)(m - m0) = c through the three
nearest ladder bands, averaged over the two bracketing triplets), or 'piecewise_loglinear' (straight lines in log
size between neighbouring ladder bands). A global log-linear fit is computed as a check (R^2, residuals). Residuals
are leave-one-out: each interior ladder band is sized from the fit without it (%); their RMS above LADDER_RMS_PCT is a
poor fit (gel.ladder_poor_fit). Two or more ladder lanes give lane-dependent correction: the row of each size is
interpolated linearly across the gel between the ladder lanes, so a tilt or smile between them is followed; ladder
rows that differ across the gel by more than SMILE_MIN_PX (or half a band width) are a finding (gel.smile). With one
ladder every lane uses it. A smile left after correction (the same product sized differently from lane to lane in a
smooth curve) is also reported.

Sizing. Each band's size comes from its lane's fit, with an uncertainty from the fit: half the RMS of the
leave-one-out errors of the two bracketing ladder bands (at least 1%), combined with half a pixel of peak position
through the local slope, in log size. Bands above the largest or below the smallest matched ladder band are reported
as '>max bp' / '<min bp' and never extrapolated.

Genotypes. The sheet gives the expected band sizes per allele (WT 300 bp, KO 450 bp); a call is the set of alleles
whose bands are all present within the matching tolerance (default TOL_PCT %, a setting): WT, het (both), KO,
'no amplification' (no band apart from primer dimers) or 'unexpected' (a band matching no allele, or alleles in a
combination the sheet does not name). Bands below primer_dimer_max_bp are primer dimers and never count. Controls:
a no-template control with any band is contamination (gel.ntc_band, block: every call on the gel is unreliable); a
positive control whose call differs from its expected genotype likewise (gel.positive_control_wrong, block). A sample
lane with no amplification or much weaker than the others is a failed PCR (gel.faint_lane). Het lanes report the
molar allele ratio (intensity / size); beyond UNEQUAL_HET x it is noted (gel.unequal_het). Expected alleles closer
than twice the tolerance, or outside the ladder, are findings.

Digests. Expected fragments per lane are matched to the bands; expected fragments outside the ladder are not checked;
an extra band the size of two adjacent fragments (or of the whole plasmid) is a partial digest (gel.partial_digest),
another extra band is unexpected, an expected fragment with no band is missing (gel.digest_missing_fragment).

Review. `review_payload()` gives the browser the gel with lanes, bands and sizes and each lane's call; the scientist
accepts or corrects calls and excludes lanes (CHANGE_KINDS gel_calls, gel_exclude). Corrections are recorded as review
decisions and applied by rewriting the recorded operations (`rewrite_ops`, `apply_changes_to_call`) and replaying.

Every operation is recorded, so the analysis replays from recipe.json via `replay(recipe, images, store)`;
`methods_text(recipe)` writes the methods paragraph.
"""

import json
import re
from collections import OrderedDict
from functools import lru_cache
from pathlib import Path

import numpy as np
import pandas as pd
from scipy import ndimage as ndi
from scipy.interpolate import PchipInterpolator
from scipy.optimize import curve_fit
from scipy.signal import find_peaks

from ..artifacts import Artifact, ArtifactStore, clean_id_part
from ..findings import Finding
from . import westernblot as wbm
from .westernblot import Blot, _detect_inverted, _noise, _r, find_lane_grid, read_blot

IMAGE_SUFFIXES = wbm.IMAGE_SUFFIXES
LADDERS_FILE = Path(__file__).with_name("gel_ladders.json")
LANE_WIDTH_FRAC = 0.7        # the central 70% of each lane's pitch makes its profile (a smile bends lane edges most)
SNR_MIN = 5.0                # band prominence / profile noise
MIN_REL_PROM = 0.05          # ... and at least 5% of the typical lane's strongest band (median over lanes)
MAX_REL_FWHM = 3.0           # a bump broader than this x the typical band (at its row) is a smear, not a band
DOUBLET_FWHM_RATIO = 1.5     # a band this much broader than the typical band is tested as a doublet ...
BROAD_MAX = 2.0              # ... and, when it is not two bands, kept as one (flagged broad) only up to this
TOL_PCT = 10.0               # genotype / digest matching tolerance (% of the expected size)
MAX_ALT_READINGS = 3         # an ambiguous ladder: at most this many other readings are reported besides the best
PRIMER_DIMER_BP = 100        # bands below this are primer dimers (genotype calls ignore them)
FAINT_FRAC = 0.15            # a sample lane with less band signal than this x the median lane is faint
SATURATED_PCT = 1.0          # % of a band's pixels clipped: saturated
MIN_FLAT_PX = 5
SMILE_MIN_PX = 3.0           # ladder rows differing across the gel by more than this (or half a FWHM) = smile/tilt
SMILE_MIN_PCT = 4.0          # a product sized this % differently across lanes, in a smooth curve = smile left over
BORDER_MAX_FRAC = 0.2         # a bright strip at the image side wider than this x the width is not a tray border
BORDER_DARK_MAX_FRAC = 0.35   # ... a dark one (outside the gel) wider than this is not a margin
BORDER_FLOOR_Q = 10           # a border is brighter (darker) than the gel's floor in 100 - this % of the rows
BORDER_MIN_REL = 0.08         # ... by at least this x the band brightness (bright strips)
TILT_FRAC = 0.25             # lane centres drifting this x the pitch from the top to the bottom = tilted lanes
UNEQUAL_HET = 3.0            # het molar allele ratio beyond 1/3..3
KINK_TOL = 0.06             # spacing-per-log-unit deviation from a rise-then-fall curve tolerated (noise)
COMIGRATE_LOG = np.log10(1.04)   # expected ladder sizes closer than 4% run as one band
LADDER_MIN_MATCH = 0.5       # at least this fraction of the ladder's bands (and 4) must be matched
LADDER_RMS_PCT = 5.0         # leave-one-out RMS above this: poor fit
UNC_FLOOR_PCT = 1.0
FIT_METHODS = ("pchip", "southern", "piecewise_loglinear")
DISPLAY_MAX_PX = 1600
NTC_RE = re.compile(r"\b(ntc|no[- ]?template|non[- ]?template|water|h2o|ddh2o|blank|neg(?:ative)?[ _-]?(?:ctrl|control)|"
                    r"no dna)\b", re.I)
LADDER_LABEL_RE = re.compile(r"\b(ladder|marker|mw|1 ?kb|100 ?bp|50 ?bp|generuler|lmw)\b", re.I)
# words of a DNA gel sheet (and not of a protein blot or histology); 'pcr' alone is left out (qPCR sheets)
GEL_WORDS = re.compile(r"\b(agarose|genotyp\w*|dna ladders?|bp ladders?|kb ladders?|1 ?kb plus|generuler|colony pcr|"
                       r"pcr products?|amplicons?|restriction (?:digests?|enzymes?|maps?)|digest(?:ed|ion|s)?|ethidium|"
                       r"sybr ?(?:safe|gold)|gelred|gelgreen|tae|tbe|alleles?|floxed|heterozygous|homozygous|"
                       r"no[- ]template|primer dimers?|gel electrophoresis|dna gel|wild[- ]type band|ko band|"
                       r"plasmid|miniprep|insert)\b", re.I)
BP_RE = re.compile(r"\b\d[\d,.]*\s*(?:bp|kb|kbp)\b", re.I)
KDA_RE = re.compile(r"\bkda\b", re.I)
FILE_GEL_RE = re.compile(r"(gel|agarose|genotyp|geno|pcr|colony|digest|amplicon|tail|ear[_-]?punch)", re.I)
FILE_BLOT_RE = re.compile(r"(blot|western|\bwb\b|wb[_-]|ecl|gapdh|actin|tubulin|ponceau|revert|_tp\b)", re.I)
SHEET_NAMES = ("experiment.md", "experiment.yaml", "experiment.yml", "sheet.md", "task.md", "readme.md", "README.md")


class GelError(ValueError):
    """A request the gel module cannot carry out; the message says what to do instead."""


# ------------------------------------------------------------------ ladders
@lru_cache(maxsize=1)
def _ladder_db():
    return json.loads(LADDERS_FILE.read_text())


def ladders():
    """The ladder definitions: {id: {vendor, product, catalog, kind, sizes_bp, reference_bp, source_url, ...}}."""
    return {lad["id"]: lad for lad in _ladder_db()["ladders"]}


def _norm(s):
    s = str(s or "").lower().replace("kbp", "kb").replace("+", " plus ")
    s = re.sub(r"(\d)\s*(kb|bp)", r"\1 \2", s)
    return re.sub(r"[^a-z0-9. ]+", " ", s)


def _kind_of(text):
    t = _norm(text)
    m = re.search(r"\bdl ?-? ?(2|5) ?,? ?000\b", t)
    if m:
        return f"dl{m.group(1)}000"
    if re.search(r"\b(low molecular weight|lmw)\b", t):
        return "lmw"
    if re.search(r"\b1 kb plus\b|\b1 kb extend|\b1kb plus\b", t):
        return "1kb_plus"
    if re.search(r"\b100 bp plus\b", t):
        return "100bp_plus"
    if re.search(r"\b1 kb\b", t):
        return "1kb"
    if re.search(r"\b100 bp\b", t):
        return "100bp"
    if re.search(r"\b50 bp\b", t):
        return "50bp"
    return None


def _vendor_of(text):
    t = _norm(text)
    for vendor, pat in (("NEB", r"\b(neb|new england)\b"), ("Thermo", r"\b(thermo|generuler|fermentas)\b"),
                        ("Invitrogen", r"\b(invitrogen|life technologies|gibco)\b"), ("Promega", r"\bpromega\b"),
                        ("Takara", r"\b(takara|clontech)\b")):
        if re.search(pat, t):
            return vendor
    return None


def resolve_ladder(name=None, sizes_bp=None):
    """(ladder dict, how it was resolved, assumed?) for a ladder named in the sheet, or custom sizes. A ladder known
    by name whose sizes could not be verified from its vendor is refused with what to give instead."""
    lad, how, assumed = _resolve_ladder(name, sizes_bp)
    if not lad.get("sizes_bp"):
        raise GelError(f"{lad['vendor']} {lad['product']} ({lad.get('catalog')}) is known by name, but its band sizes are "
                       "not in BioAnalyst's ladder table (they could not be verified from the vendor's own page); "
                       "give them as sizes_bp from the product's datasheet (or the sheet)")
    if not lad.get("verified", True):
        how += " (band sizes from the vendor's published list, not re-read from its page: check the datasheet)"
    return lad, how, assumed


def _resolve_ladder(name=None, sizes_bp=None):
    if sizes_bp:
        sizes = sorted({float(s) for s in sizes_bp}, reverse=True)
        if len(sizes) < 3:
            raise GelError("a custom ladder needs at least 3 band sizes (sizes_bp)")
        return ({"id": "custom", "vendor": None, "product": str(name or "custom ladder"), "catalog": None,
                 "kind": "custom", "sizes_bp": sizes, "reference_bp": [], "source_url": None},
                "band sizes given with the call", False)
    if not name:
        raise GelError("name the ladder (as the sheet does, e.g. '1 kb Plus DNA Ladder (NEB)') or give sizes_bp")
    db = ladders()
    t = _norm(name)
    if str(name) in db:
        return db[str(name)], f"ladder id {name}", False
    for lad in db.values():                       # a catalog number names one product
        for cat in [lad.get("catalog") or ""] + list(lad.get("catalogs") or []):
            if cat and re.search(r"\b" + re.escape(cat.lower()) + r"\b", t):
                return lad, f"catalog number {cat}", False
    for lad in db.values():
        for al in lad.get("aliases") or []:
            if _norm(al).strip() and re.search(r"\b" + re.escape(_norm(al).strip()) + r"\b", t):
                return lad, f"name '{al}'", False
    kind, vendor = _kind_of(name), _vendor_of(name)
    if kind is None:
        known = sorted({lad["product"] + (f" ({lad['vendor']})" if lad.get("vendor") else "") for lad in db.values()})
        raise GelError(f"ladder {name!r} is not one BioAnalyst knows; give its band sizes (sizes_bp, from the "
                       f"vendor's sheet) or one of: {known}")
    same = [lad for lad in db.values() if lad.get("kind") == kind]
    if vendor:
        got = [lad for lad in same if lad.get("vendor") == vendor]
        if got:
            return got[0], f"{vendor} {kind.replace('_', ' ')}", False
    default = (_ladder_db().get("defaults") or {}).get(kind)
    if default and default in db:
        return db[default], f"no vendor named: {db[default]['vendor']} {db[default]['product']} assumed", True
    if same:
        return same[0], f"no vendor named: {same[0]['vendor']} {same[0]['product']} assumed", True
    raise GelError(f"no ladder of kind {kind} in the ladder table; give sizes_bp")


def find_ladder_in_text(text):
    """A ladder named in an experiment sheet, or None: (ladder, how, assumed)."""
    t = str(text or "")
    for m in re.finditer(r"[^\n.;]*\b(ladder|marker)\b[^\n.;]*", t, re.I):
        try:
            return resolve_ladder(m.group(0))
        except GelError:
            continue
    return None


# ------------------------------------------------------------------ is the ladder recorded in the data?
BEST_FIT = ("best fit", "best_fit", "bestfit")
_LADDER_LINE_RE = re.compile(r"[^\n.;]*\b(ladder|marker|size standard)s?\b[^\n.;]*", re.I)
_BP_NUM_RE = re.compile(r"(?<![\w.])(\d{1,3}(?:,\d{3})+|\d+(?:\.\d+)?)\s*(kbp|kb|bp)?(?![\w])", re.I)


def is_best_fit(ladder):
    """ladder='best_fit': the caller opts into sizing from the best-fitting ladder of the table."""
    return isinstance(ladder, str) and ladder.strip().lower() in BEST_FIT


def _bp_numbers(text):
    """Sizes in bp the text mentions: a number with bp/kb, or any number on a line about a ladder/marker."""
    out = set()
    for line in str(text or "").splitlines():
        on_ladder = bool(_LADDER_LINE_RE.search(line))
        for m in _BP_NUM_RE.finditer(line):
            unit = (m.group(2) or "").lower()
            if not unit and not on_ladder:
                continue
            try:
                v = float(m.group(1).replace(",", ""))
            except ValueError:
                continue
            out.add(v * 1000 if unit.startswith("kb") else v)
    return out


def _in_bp(v, nums):
    return any(abs(float(v) / n - 1) <= 0.005 for n in nums if n > 0)


def ladder_named_in_text(name, text):
    """Does the text (sheet, notes, metadata, file names) name the ladder `name` resolves to? Its catalog number, one
    of its aliases, or a line about a ladder that resolves to it (or to its kind, with no vendor named)."""
    t = _norm(text)
    if not t.strip() or not name:
        return False
    try:
        lad, _, _ = _resolve_ladder(name)
    except GelError:
        lad = None
    if lad is None or lad.get("id") == "custom":
        n = _norm(name).strip()
        return bool(n) and re.search(r"\b" + re.escape(n) + r"\b", t) is not None
    for cat in [lad.get("catalog") or ""] + list(lad.get("catalogs") or []):
        if cat and re.search(r"\b" + re.escape(cat.lower()) + r"\b", t):
            return True
    for al in lad.get("aliases") or []:
        a = _norm(al).strip()
        if a and re.search(r"\b" + re.escape(a) + r"(?! plus)\b", t):
            return True
    for m in _LADDER_LINE_RE.finditer(str(text)):
        line = m.group(0)
        try:
            got, _, _ = _resolve_ladder(line)
        except GelError:
            continue
        if got.get("id") == lad.get("id"):
            return True
        if _kind_of(line) and _kind_of(line) == lad.get("kind") and _vendor_of(line) is None:
            return True
    return False


def ladder_sourcing(text, ladder=None, sizes_bp=None, top_band_bp=None, ladder_source=None):
    """(sourced?, [what is not recorded]) for a ladder call. text None: the session is used directly (module, API),
    whose caller is the source of what it names. A ladder_source (where the analyst got it) makes it sourced."""
    src = bool(ladder_source and str(ladder_source).strip())
    if is_best_fit(ladder):           # an explicit opt-in: free for a module or API caller, a reason from an agent
        return (text is None or src), ([] if (text is None or src) else ["ladder='best_fit' without a ladder_source"])
    given = bool(ladder) or bool(sizes_bp) or bool(top_band_bp)
    if not given:
        return False, []
    if text is None or src:
        return True, []
    missing = []
    if ladder and not sizes_bp and not ladder_named_in_text(ladder, text):
        missing.append(f"the ladder {ladder!r}")
    if sizes_bp:
        nums = _bp_numbers(text)
        found = sum(1 for s in sizes_bp if _in_bp(s, nums))
        if found < max(3, int(np.ceil(0.6 * len(sizes_bp)))) and not (ladder and ladder_named_in_text(ladder, text)):
            missing.append(f"the ladder sizes {list(sizes_bp)[:8]}")
    if top_band_bp and not _in_bp(top_band_bp, _bp_numbers(text)):
        missing.append(f"top_band_bp {float(top_band_bp):g}")
    return not missing, missing


def _merge_comigrating(sizes):
    """Expected sizes (descending) with those closer than 4% merged into one band (geometric mean), with labels."""
    out = []
    for s in sorted(sizes, reverse=True):
        if out and np.log10(out[-1][-1]) - np.log10(s) < COMIGRATE_LOG:
            out[-1].append(s)
        else:
            out.append([s])
    return [(float(g[0]) if len(g) == 1 else float(np.exp(np.mean(np.log(g)))), "/".join(f"{x:g}" for x in sorted(g)))
            for g in out]


# ------------------------------------------------------------------ profiles and peaks
def _baseline(prof, size):
    sm = ndi.gaussian_filter1d(prof, 1.0)
    bg = ndi.grey_opening(sm, size=max(5, int(size)))
    return np.minimum(ndi.uniform_filter1d(bg, max(3, int(size) // 4)), sm)


def _subpixel(d, p):
    if 0 < p < len(d) - 1:
        a, b, c = d[p - 1], d[p], d[p + 1]
        den = a - 2 * b + c
        if den < 0:
            return float(p + 0.5 * (a - c) / den)
    return float(p)


def _fwhm(d, p):
    half = d[p] / 2
    lft, rgt = p, p
    while lft > 0 and d[lft] > half:
        lft -= 1
    while rgt < len(d) - 1 and d[rgt] > half:
        rgt += 1
    return max(1.0, float(rgt - lft))


def _peaks(d, noise, min_prom, r0=0, distance=3):
    """Peaks of a baseline-subtracted profile segment d (rows r0...): [{row, height, prom, fwhm, snr, p}]."""
    if len(d) < 5 or d.max() <= 0:
        return []
    pk, props = find_peaks(d, prominence=max(min_prom, 1e-12), distance=distance)
    out = []
    for p, prom in zip(pk, props["prominences"]):
        out.append({"p": int(p), "row": r0 + _subpixel(d, p), "height": float(d[p]), "prom": float(prom),
                    "fwhm": _fwhm(d, p), "snr": float(prom / max(noise, 1e-12))})
    return out


def _g1(y, a, c, s, b0, b1):
    return a * np.exp(-0.5 * ((y - c) / s) ** 2) + b0 + b1 * (y - c)


def _g2(y, a1, c1, a2, c2, s, b0, b1):
    return (a1 * np.exp(-0.5 * ((y - c1) / s) ** 2) + a2 * np.exp(-0.5 * ((y - c2) / s) ** 2)
            + b0 + b1 * (y - (c1 + c2) / 2))


def _split_doublet(d, pk, typical_fwhm):
    """Two bands in one broad peak? Returns [(row, area_per_col, fwhm), (row, area, fwhm)] or None."""
    p, w = pk["p"], pk["fwhm"]
    lo, hi = max(0, int(p - 1.6 * w)), min(len(d), int(p + 1.6 * w) + 1)
    y = np.arange(lo, hi, dtype=float)
    v = d[lo:hi]
    if len(y) < 8:
        return None
    s0 = max(0.8, typical_fwhm / 2.355)
    try:
        p1, _ = curve_fit(_g1, y, v, p0=[v.max(), p, w / 2.355, 0, 0], maxfev=4000)
        r1 = float(np.sum((v - _g1(y, *p1)) ** 2))
        sep = w / 3
        p2, _ = curve_fit(_g2, y, v, p0=[v.max() * 0.8, p - sep, v.max() * 0.8, p + sep, s0, 0, 0],
                          bounds=([0, lo, 0, lo, 0.5, -np.inf, -np.inf], [np.inf, hi, np.inf, hi, w, np.inf, np.inf]),
                          maxfev=8000)
        r2 = float(np.sum((v - _g2(y, *p2)) ** 2))
    except (RuntimeError, ValueError):
        return None
    a1, c1, a2, c2, s = p2[0], p2[1], p2[2], p2[3], abs(p2[4])
    if c1 > c2:
        a1, c1, a2, c2 = a2, c2, a1, c1
    big = max(a1, a2)
    if abs(c2 - c1) < 1.0 * s or min(a1, a2) < 0.15 * big or r2 > 0.6 * r1 or s > 0.9 * w / 2.355:
        return None
    if not 0.6 * s0 <= s <= 1.4 * s0:      # each part must be as sharp as a band here, not half a background swell
        return None
    k = s * np.sqrt(2 * np.pi)
    return [(float(c1), float(a1 * k), 2.355 * s), (float(c2), float(a2 * k), 2.355 * s)]


# ------------------------------------------------------------------ ladder matching
def _monotone_match(pred, rows, tol):
    """Order-preserving one-to-one matching of expected rows `pred` (increasing) to observed `rows` (increasing):
    pairs (expected j, observed i) with |pred_j - rows_i| <= tol_j, as many as possible, then the smallest total
    residual. Returns [(j, i)]."""
    cand = [(j, i, abs(pred[j] - rows[i])) for j in range(len(pred)) for i in range(len(rows))
            if abs(pred[j] - rows[i]) <= tol[j]]
    if not cand:
        return []
    cand.sort()
    best = []   # best chain ending at each candidate: (count, -resid, prev index)
    for a, (j, i, r) in enumerate(cand):
        b_count, b_res, b_prev = 1, -r, -1
        for b in range(a):
            jb, ib, _ = cand[b]
            if jb < j and ib < i:
                c, rr, _ = best[b]
                if (c + 1, rr - r) > (b_count, b_res):
                    b_count, b_res, b_prev = c + 1, rr - r, b
        best.append((b_count, b_res, b_prev))
    a = max(range(len(cand)), key=lambda k: (best[k][0], best[k][1]))
    out = []
    while a >= 0:
        out.append((cand[a][0], cand[a][1]))
        a = best[a][2]
    return out[::-1]


def _tolerances(pred):
    gaps = np.diff(pred)
    left = np.r_[np.inf, gaps]
    right = np.r_[gaps, np.inf]
    return np.maximum(1.5, 0.4 * np.minimum(left, right))


def _refine(rows, x, pairs):
    """Iterate: fit row ~ log10(bp) (quadratic from 5 pairs), predict every expected size, re-match."""
    for _ in range(8):
        if len(pairs) < 2:
            return pairs, np.inf
        j = np.array([p[0] for p in pairs])
        i = np.array([p[1] for p in pairs])
        deg = 2 if len(pairs) >= 5 else 1
        coef = np.polyfit(x[j], rows[i], deg)
        pred = np.polyval(coef, x)
        if np.any(np.diff(pred) <= 0):        # the fit must keep big fragments above small ones over the ladder
            coef = np.polyfit(x[j], rows[i], 1)
            pred = np.polyval(coef, x)
            if np.any(np.diff(pred) <= 0):
                return pairs, np.inf
        new = _monotone_match(pred, rows, _tolerances(pred))
        if new == pairs:
            break
        pairs = new
    if len(pairs) < 2:
        return pairs, np.inf
    j = np.array([p[0] for p in pairs])
    i = np.array([p[1] for p in pairs])
    deg = 2 if len(pairs) >= 5 else 1
    res = rows[i] - np.polyval(np.polyfit(x[j], rows[i], deg), x[j])
    dof = max(1, len(pairs) - deg - 1)
    return pairs, float(np.sqrt(np.sum(res ** 2) / dof))


def _extend(rows, x, pairs, heights=None):
    """Add expected sizes the global fit missed (mostly the ladder's ends, where migration bends away from a
    quadratic): a size between two matched ones is predicted by interpolation in log size and takes the nearest free
    peak between them within 35% of the spacing; beyond an end, the next size (or the one after) is extrapolated from
    the local curve and may take only the next peak beyond the end (or the one after it, when the next is much weaker
    than the matched bands), so the run never jumps over a band. Repeats until nothing is added."""
    pairs = sorted(pairs)
    hts = np.asarray(heights, float) if heights is not None else np.ones(len(rows))
    while len(pairs) >= 2:
        mj = [a for a, _ in pairs]
        mi = [b for _, b in pairs]
        used = set(mi)
        best = None
        weak = 0.35 * float(np.median(hts[mi]))
        free_up = [i for i in range(mi[0] - 1, -1, -1) if i not in used]          # peaks above the run, nearest first
        free_dn = [i for i in range(mi[-1] + 1, len(rows)) if i not in used]      # peaks below the run
        nxt_up = free_up[:2] if len(free_up) > 1 and hts[free_up[0]] < weak else free_up[:1]
        nxt_dn = free_dn[:2] if len(free_dn) > 1 and hts[free_dn[0]] < weak else free_dn[:1]
        for j in range(len(x)):
            if j in mj:
                continue
            if (j < mj[0] and j < mj[0] - 2) or (j > mj[-1] and j > mj[-1] + 2):
                continue                    # beyond an end, only the next size or the one after
            lo = max((k for k in range(len(mj)) if mj[k] < j), default=None)
            hi = min((k for k in range(len(mj)) if mj[k] > j), default=None)
            if lo is not None and hi is not None:
                a, b = lo, hi
                bounds = (rows[mi[lo]], rows[mi[hi]])
            elif lo is None:
                a, b = 0, 1
                bounds = (-np.inf, rows[mi[0]])
            else:
                a, b = len(mj) - 2, len(mj) - 1
                bounds = (rows[mi[-1]], np.inf)
            ra, rb = rows[mi[a]], rows[mi[b]]
            pred = ra + (x[j] - x[mj[a]]) / (x[mj[b]] - x[mj[a]]) * (rb - ra)
            near = [rows[mi[k]] for k in (lo, hi) if k is not None]
            gap = min(abs(pred - r) for r in near)
            tol = max(1.5, 0.35 * gap)
            if lo is None or hi is None:
                # beyond an end of the matched run: the spacing changes along the gel (compressed towards both ends,
                # widening towards the middle), so extrapolate the local curve: a quadratic through the three nearest
                # matched bands, falling back to the straight line when it would turn back
                # (the mean of the two, with a window from the larger predicted step: the quadratic can overshoot)
                nb = near[0]
                lin = pred
                three = [0, 1, 2] if lo is None else [len(mj) - 3, len(mj) - 2, len(mj) - 1]
                if len(mj) >= 3:
                    q = np.polyfit([x[mj[t]] for t in three], [rows[mi[t]] for t in three], 2)
                    pq = float(np.polyval(q, x[j]))
                    if (pq - nb) * (lin - nb) > 0:
                        pred = 0.5 * (pq + lin)
                gap = max(abs(pred - nb), abs(lin - nb))
                tol = max(1.5, 0.45 * gap)
                allowed = set(nxt_up if lo is None else nxt_dn)
            else:
                allowed = None
            for i in range(len(rows)):
                if i in used or not bounds[0] < rows[i] < bounds[1] or (allowed is not None and i not in allowed):
                    continue
                dd = abs(rows[i] - pred)
                if dd <= tol and (best is None or dd < best[0]):
                    best = (dd, j, i)
        if best is None:
            break
        pairs = sorted(pairs + [(best[1], best[2])])
        # keep the matching order-preserving
        if any(b2 <= b1 for (_, b1), (_, b2) in zip(pairs, pairs[1:])):
            pairs.remove((best[1], best[2]))
            break
    return pairs


def _local_rms(rows, x, pairs):
    """How smoothly the matched rows follow log size: each interior match predicted by straight-line interpolation
    between its neighbours (px), RMS. A wrong assignment bends the curve and raises it."""
    if len(pairs) < 3:
        return np.inf
    j = np.array([a for a, _ in pairs], float)
    r = np.array([rows[b] for _, b in pairs])
    xx = x[j.astype(int)]
    pred = r[:-2] + (xx[1:-1] - xx[:-2]) / (xx[2:] - xx[:-2]) * (r[2:] - r[:-2])
    return float(np.sqrt(np.mean((r[1:-1] - pred) ** 2)))


def _isotonic(y, w):
    """Weighted least-squares non-decreasing fit (pool adjacent violators)."""
    blocks = []                                  # [mean, weight, count]
    for v, wt in zip(y, w):
        blocks.append([float(v), float(wt), 1])
        while len(blocks) > 1 and blocks[-2][0] > blocks[-1][0]:
            m2, w2, c2 = blocks.pop()
            m1, w1, c1 = blocks.pop()
            blocks.append([(m1 * w1 + m2 * w2) / (w1 + w2), w1 + w2, c1 + c2])
    return np.concatenate([[m] * c for m, _, c in blocks]) if blocks else np.array([])


def _slope_kink(rows, x, pairs):
    """How far the matched bands are from a migration curve: migration against log size is a sigmoid, so the
    spacing per log unit (px per decade between neighbouring matched bands) rises and then falls along the gel
    (compressed near the wells and near the front, a single smooth bend in between). The RMS distance of the
    spacings from the best rise-then-fall sequence, relative to their median: 0 for any sigmoid, large when an
    alignment slipped by a band somewhere (a spacing too wide next to one too narrow)."""
    if len(pairs) < 4:
        return 0.0
    r = np.array([rows[b] for _, b in pairs])
    xx = np.array([x[a] for a, _ in pairs])
    sl = np.diff(r) / np.maximum(-np.diff(xx), 1e-9)
    w = -np.diff(xx)
    best = np.inf
    for k in range(len(sl) + 1):
        up = _isotonic(sl[:k], w[:k])
        dn = -_isotonic(-sl[k:], w[k:])
        fit = np.concatenate([up, dn])
        best = min(best, float(np.sum(w * (sl - fit) ** 2) / np.sum(w)))
    return float(np.sqrt(best) / max(float(np.median(sl)), 1e-9))


def _reference_term(pairs, heights, ref_rows):
    """+0.75 per reference band on a peak twice as bright as its matched neighbours (two on each side, other
    reference bands left out), -0.75 per reference band on a peak half as bright, in log2 steps between."""
    if not ref_rows:
        return 0.0
    order = [b for _, b in pairs]
    out = 0.0
    for b in ref_rows:
        k = order.index(b)
        nb = [heights[order[t]] for t in range(max(0, k - 2), min(len(order), k + 3))
              if t != k and order[t] not in ref_rows]
        if not nb or np.median(nb) <= 0:
            continue
        out += 0.75 * float(np.clip(np.log2(max(heights[b], 1e-12) / np.median(nb)), -1, 1))
    return out


def match_ladder(rows, heights, sizes, ref_bp=(), top_band_bp=None):
    """Align observed ladder peaks (rows, heights) with the expected band sizes. Returns a dict with the matched
    pairs [(size, row, label)], unmatched expected sizes, extra peaks, the candidate count and an ambiguity note, or
    None when nothing aligns."""
    order = np.argsort(rows)
    rows = np.asarray(rows, float)[order]
    heights = np.asarray(heights, float)[order]
    merged = _merge_comigrating(sizes)
    if top_band_bp:
        merged = [m for m in merged if m[0] <= float(top_band_bp) * 1.04]
    sz = np.array([m[0] for m in merged])
    x = np.log10(sz)
    n, m = len(rows), len(sz)
    if n < 3 or m < 3:
        return None
    # anchors: two observed peaks matched to two expected sizes define a straight line row = a + b log10(bp)
    oi = [(i, k) for i in range(n) for k in range(i + 1, n)]
    ej = [(j, l) for j in range(m) for l in range(j + 1, m)]
    if top_band_bp:
        ej = [(j, l) for j, l in ej if j == 0]
        oi = [(i, k) for i, k in oi if i == 0]
    I = np.array([a for a, _ in oi]); K = np.array([b for _, b in oi])
    J = np.array([a for a, _ in ej]); L = np.array([b for _, b in ej])
    beta = (rows[K][:, None] - rows[I][:, None]) / (x[L][None, :] - x[J][None, :])
    alpha = rows[I][:, None] - beta * x[J][None, :]
    pred = alpha[..., None] + beta[..., None] * x[None, None, :]           # (P, Q, m)
    gap = max(2.0, 0.3 * float(np.median(np.diff(rows)))) if n > 1 else 3.0
    pos = np.clip(np.searchsorted(rows, pred), 1, n - 1)
    dist = np.minimum(np.abs(pred - rows[pos - 1]), np.abs(pred - rows[pos]))
    hits = (dist <= gap).sum(axis=2)
    flat = np.argsort(-hits, axis=None, kind="stable")[:600]
    strong = heights >= 0.3 * np.median(np.sort(heights)[-max(3, min(n, m)):])
    ref = set(float(r) for r in ref_bp or ())
    seen, inits, cands = set(), set(), []
    # path A: two anchors give a straight line; a global polynomial refines it; local extension adds the ends
    for f in flat:
        p, q = np.unravel_index(f, hits.shape)
        if hits[p, q] < 2:
            continue
        pr = pred[p, q]
        init = _monotone_match(pr, rows, np.full(m, gap))
        if tuple(init) in inits:
            continue
        inits.add(tuple(init))
        pairs, rms = _refine(rows, x, init)
        if np.isfinite(rms):
            cands.append(_extend(rows, x, pairs, heights))
    # path B: two neighbouring peaks matched to two neighbouring sizes, grown band by band from local slopes (follows
    # the bend of migration at the ends of the ladder, which a global polynomial can misplace by one band)
    span = (rows[-1] - rows[0]) / max(x[0] - x[-1], 1e-9)
    for i in range(n - 1):
        for j in range(m - 1):
            if top_band_bp and j != 0 and i != 0:
                continue
            sl = (rows[i + 1] - rows[i]) / (x[j] - x[j + 1])
            if 0.25 * span <= sl <= 4 * span:
                cands.append(_extend(rows, x, [(j, i), (j + 1, i + 1)], heights))
    results = []
    for pairs in cands:
        key = tuple(pairs)
        if key in seen or len(pairs) < 3:
            continue
        if top_band_bp and pairs[0][0] != 0:
            continue
        seen.add(key)
        rms = _local_rms(rows, x, pairs)
        js = [a for a, _ in pairs]
        is_ = [b for _, b in pairs]
        lo, hi = min(is_), max(is_)
        unexplained = sum(1 for i in range(lo, hi + 1) if strong[i] and i not in is_)
        # the vendor's brighter reference bands should land on bright peaks (a tie-breaker), and land on peaks
        # brighter than their matched neighbours (a score term: an alignment slipped by a band or two, e.g. the top
        # visible band taken for the ladder's largest on a short run, puts them on ordinary bands)
        rb = [b for a, b in pairs if any(abs(np.log10(r) - x[a]) < COMIGRATE_LOG for r in ref)]
        rank = np.argsort(np.argsort(heights)) / max(1, n - 1)
        refscore = float(np.mean(rank[rb])) if rb else 0.0
        refterm = _reference_term(pairs, heights, rb)
        # bands matched, less strong peaks left unexplained inside the matched span, less a penalty for a curve that
        # bends (local residual beyond 4% of the band spacing: an alignment slipped by a band absorbs a smudge or a
        # well but kinks the curve)
        spacing = float(np.median(np.diff(sorted(rows[b] for b in is_)))) or 1.0
        # (a sigmoid's smooth bend at the ends of the ladder is not a kink: no penalty when the spacings per log unit
        # rise and fall like a migration curve's)
        kink = _slope_kink(rows, x, pairs)
        pen = 15.0 * max(0.0, min(rms / spacing - 0.04, kink - KINK_TOL))
        skipped = (max(js) - min(js) + 1) - len(js)     # ladder bands inside the matched run with no peak
        score = (round(len(pairs) - unexplained - skipped - pen + refterm, 1), -round(rms * 2) / 2, refscore)
        results.append((score, pairs, rms, unexplained, js, skipped, rb, refterm))
    if not results:
        return None
    results.sort(key=lambda r: r[0], reverse=True)
    best = results[0]
    amb = None
    # (a local residual within an eighth of the band spacing is not a worse fit: the smooth bend of migration at the
    # ends of the ladder leaves that much against a local quadratic, and the score above forgives it too)
    rms_tol = max(0.3, 0.125 * float(np.median(np.diff(sorted(rows[b] for _, b in best[1])))))
    alt_res = None              # the alternative alignment behind an ambiguity (its sizes are reported as a candidate)
    for other in results[1:]:
        diff = len(set(best[1]) ^ set(other[1]))
        # another alignment that names the same peaks differently (a shift along the ladder) and scores nearly as well
        renamed = len({b for _, b in best[1]} & {b for _, b in other[1]}) - len(set(best[1]) & set(other[1]))
        # (within 0.5, or within 1 when the best's lead does not rest on its reference bands being clearly brighter)
        close = other[0][0] >= best[0][0] - 0.5 or (other[0][0] >= best[0][0] - 1.0 and best[7] - other[7] < 0.5)
        if diff >= 4 and renamed >= 3 and close and other[2] <= 1.25 * best[2] + rms_tol \
                and (other[0][2] >= best[0][2] or other[0][0] >= best[0][0] - 0.25 or best[7] - other[7] < 0.5):
            if alt_res is None:
                alt = {merged[a][1]: round(float(rows[b]), 1) for a, b in other[1][:3]}
                amb = (f"another alignment fits about as well (e.g. {alt}); give top_band_bp (the size of the top band "
                       "seen)")
                alt_res = []
            if not any(set(o[1]) == set(other[1]) for o in alt_res):
                alt_res.append(other)
            if len(alt_res) >= MAX_ALT_READINGS:
                break
    pairs = best[1]
    # a reference band (brighter by design) on a peak fainter than its matched neighbours: the alignment may be slipped
    faint = [merged[a][1] for a, b in pairs if b in best[6] and _reference_term(pairs, heights, [b]) < -0.75 * 0.5]
    if faint and amb is None:
        amb = (f"the vendor's brighter reference band(s) {faint} fall on peaks fainter than their neighbours, so the "
               "alignment may be shifted by a band or more; give top_band_bp (the size of the top band seen)")
        # the best-scoring alignment shifted along the ladder is the alternative
        alt_res = [o for o in results[1:] if len(set(best[1]) ^ set(o[1])) >= 4
                   and len({b for _, b in best[1]} & {b for _, b in o[1]}) - len(set(best[1]) & set(o[1])) >= 3][:1]
    used_rows = {b for _, b in pairs}
    alternatives = []
    if amb:
        alternatives = [{"pairs": [(float(sz[a]), float(rows[b]), merged[a][1], float(heights[b])) for a, b in o[1]],
                         "score": float(o[0][0]), "rms_px": o[2]} for o in (alt_res or [])]
    return {"pairs": [(float(sz[a]), float(rows[b]), merged[a][1], float(heights[b])) for a, b in pairs],
            "unmatched_bp": [merged[j][1] for j in range(m) if j not in {a for a, _ in pairs}],
            "extra_rows": [round(float(rows[i]), 1) for i in range(n) if i not in used_rows],
            "extra_peaks": [(round(float(rows[i]), 1), float(heights[i])) for i in range(n) if i not in used_rows],
            "rms_px": best[2], "unexplained_strong": best[3], "skipped": best[5], "ambiguous": amb, "n_expected": m,
            "score": float(best[0][0]), "alternatives": alternatives}


# ------------------------------------------------------------------ the fit
def _southern_triplet(m3, L3):
    """(L0, m0, c) of (L - L0)(m - m0) = c through three points, or None."""
    A = np.column_stack([L3, m3, np.ones(3)])
    rhs = L3 * m3
    try:
        m0, L0, K = np.linalg.solve(A, rhs)
    except np.linalg.LinAlgError:
        return None
    c = K + L0 * m0
    return L0, m0, c


class LaneFit:
    """log10(bp) against row for one lane, from ladder points (rows increasing, sizes decreasing)."""

    def __init__(self, rows, sizes, method="pchip", loo_pct=None):
        if method not in FIT_METHODS:
            raise GelError(f"method is one of {FIT_METHODS}")
        o = np.argsort(rows)
        self.rows = np.asarray(rows, float)[o]
        self.sizes = np.asarray(sizes, float)[o]
        keep = np.r_[True, (np.diff(self.rows) > 0.2) & (np.diff(self.sizes) < 0)]
        self.rows, self.sizes = self.rows[keep], self.sizes[keep]
        if len(self.rows) < 3:
            raise GelError("fewer than 3 ladder bands to fit")
        self.logs = np.log10(self.sizes)
        self.method = method
        self.loo_pct = np.asarray(loo_pct, float)[o][keep] if loo_pct is not None else None
        self._p = PchipInterpolator(self.rows, self.logs, extrapolate=False)

    def log_size(self, row):
        row = float(row)
        if self.method == "pchip":
            return float(self._p(row))
        if self.method == "piecewise_loglinear":
            return float(np.interp(row, self.rows, self.logs))
        # southern: local reciprocal through the three nearest ladder bands, averaged over the bracketing triplets
        i = int(np.clip(np.searchsorted(self.rows, row) - 1, 0, len(self.rows) - 2))
        ests = []
        for start in (i - 1, i):
            if start < 0 or start + 3 > len(self.rows):
                continue
            sol = _southern_triplet(self.rows[start:start + 3], self.sizes[start:start + 3])
            if sol is None:
                continue
            L0, m0, c = sol
            if abs(row - m0) < 1e-9:
                continue
            L = L0 + c / (row - m0)
            if L > 0:
                ests.append(np.log10(L))
        if not ests:
            return float(np.interp(row, self.rows, self.logs))
        return float(np.mean(ests))

    def size(self, row):
        """(size bp or None, uncertainty bp or None, status 'ok' | '>max' | '<min')."""
        if row < self.rows[0] - 0.5:
            return None, None, ">max"
        if row > self.rows[-1] + 0.5:
            return None, None, "<min"
        r = float(np.clip(row, self.rows[0], self.rows[-1]))
        ls = self.log_size(r)
        # uncertainty in log size: the fit's (half the RMS of the bracketing ladder bands' leave-one-out errors,
        # at least UNC_FLOOR_PCT) and the band position's (half a pixel through the local slope)
        i = int(np.clip(np.searchsorted(self.rows, r) - 1, 0, len(self.rows) - 2))
        if self.loo_pct is not None:
            e = [v for v in (self.loo_pct[i], self.loo_pct[i + 1]) if np.isfinite(v)]
            fit_pct = 0.5 * float(np.sqrt(np.mean(np.square(e)))) if e else UNC_FLOOR_PCT
        else:
            fit_pct = UNC_FLOOR_PCT
        fit_pct = max(fit_pct, UNC_FLOOR_PCT)
        slope = abs((self.logs[i + 1] - self.logs[i]) / max(self.rows[i + 1] - self.rows[i], 1e-9))
        u = np.hypot(np.log10(1 + fit_pct / 100), 0.5 * slope)
        s = 10 ** ls
        return float(s), float(s * (10 ** u - 1)), "ok"


def loo_errors(rows, sizes, method):
    """Leave-one-out % error of each ladder band (interior bands only; NaN at the ends)."""
    rows, sizes = np.asarray(rows, float), np.asarray(sizes, float)
    out = np.full(len(rows), np.nan)
    for k in range(1, len(rows) - 1):
        keep = np.arange(len(rows)) != k
        if keep.sum() < 3:
            continue
        try:
            f = LaneFit(rows[keep], sizes[keep], method)
        except GelError:
            continue
        s, _, st = f.size(rows[k])
        if st == "ok" and s:
            out[k] = 100 * (s / sizes[k] - 1)
    return out


def loglinear(rows, sizes):
    """Global log-linear fit: (slope, intercept, R^2, % residual per band)."""
    y = np.log10(np.asarray(sizes, float))
    x = np.asarray(rows, float)
    b, a = np.polyfit(x, y, 1)
    pred = a + b * x
    ss = np.sum((y - y.mean()) ** 2)
    r2 = 1 - np.sum((y - pred) ** 2) / ss if ss > 0 else 0.0
    return float(b), float(a), float(r2), 100 * (10 ** (pred - y) - 1)


# ------------------------------------------------------------------ helpers
def _lane_role_from_label(label):
    if label is None:
        return None
    if NTC_RE.search(str(label)):
        return "ntc"
    if LADDER_LABEL_RE.search(str(label)):
        return "ladder"
    return None


def _as_list(v):
    if v is None:
        return []
    if isinstance(v, (list, tuple)):
        return list(v)
    return [v]


def _size_text(b):
    if b.get("status") == ">max":
        return f">{b['range'][1]:g} bp"
    if b.get("status") == "<min":
        return f"<{b['range'][0]:g} bp"
    if b.get("size_bp") is None:
        return "not sized"
    return f"{b['size_bp']:.0f} bp"


def _match(size, expected, tol):
    """Index of the expected size nearest to `size` within tolerance, else None."""
    if size is None or not expected:
        return None
    rel = [abs(size / e - 1) for e in expected]
    k = int(np.argmin(rel))
    return k if rel[k] <= tol else None



def find_edge_borders(signal):
    """Strips at the image sides that are no lane: the gel tray or cassette edge, or the dark area outside the gel.
    A border is a run of columns that starts at the image side (within max(4 px, 2% of the width): a frame line may
    come first) where 90% of the rows are brighter than the gel's own background floor (bright: the 10th percentile
    of the column, over the full height, above the floor of the central half of the gel by at least twice what the
    lanes' own floors rise there and by 8% of the band brightness) or darker than it (dark: the 90th percentile below
    the floor); it ends in a sharp inner edge (the level falls from 90% to 10% of its step over the gel beside it
    within max(4 px, 3% of the width); the strip ends at the 50% point) and, when bright, its mean row profile has no
    band structure (fewer than two peaks standing 30% of the strip's level out of its slow trend). A lane has bands,
    a floor at the background, or looks like the lanes beside it; a background gradient has no sharp edge. Bright
    strips wider than BORDER_MAX_FRAC of the width and dark ones wider than BORDER_DARK_MAX_FRAC are not borders.
    After a border, the next strip inward is tested too (the dark margin, then the tray edge). Returns [{side, kind,
    x0, x1 (exclusive), level_rel (the strip's level over the band brightness, negative when dark), width_px}]."""
    sig = np.asarray(signal, float)
    h, w = sig.shape
    if w < 20 or h < 20:
        return []
    r0, r1 = int(0.03 * h), int(np.ceil(0.97 * h))
    s = ndi.uniform_filter1d(sig[r0:r1], 3, axis=1)
    q10, q90 = np.percentile(s, [BORDER_FLOOR_Q, 100 - BORDER_FLOOR_Q], axis=0)
    a = int(0.25 * w)
    inner = slice(a, max(a + 1, int(np.ceil(0.75 * w))))
    floor = float(np.median(q10[inner]))
    bright = float(np.percentile(s[:, inner], 99.5)) - floor
    px_noise = max(_noise(s[:, inner].mean(axis=1)) * np.sqrt(s[:, inner].shape[1]), 1e-12)
    rise = float(np.percentile(q10[inner], 90)) - floor
    t_bright = max(2.0 * rise, BORDER_MIN_REL * bright, 6 * px_noise / np.sqrt(3))
    t_dark = max(0.05 * bright, 6 * px_noise / np.sqrt(3))
    gap0, sharp = max(4, int(0.02 * w)), max(4, int(0.03 * w))
    out = []
    for side in ("left", "right"):
        order = np.arange(w) if side == "left" else np.arange(w)[::-1]
        pos, tried = 0, set()
        while len(tried) < 2:
            found = None
            for kind in ("bright", "dark"):
                if kind in tried:
                    continue
                lvl = (q10 - floor) if kind == "bright" else (floor - q90)
                ok = lvl[order] > (t_bright if kind == "bright" else t_dark)
                start = next((i for i in range(pos, min(pos + gap0 + 1, w)) if ok[i]), None)
                if start is None:
                    continue
                end = start
                while end + 1 < w and ok[end + 1]:
                    end += 1
                if end - start < 1 or end + 1 > (BORDER_MAX_FRAC if kind == "bright" else BORDER_DARK_MAX_FRAC) * w:
                    continue
                core = order[start:end + 1]
                edge = float(np.median(lvl[order[max(start, end - 2 * sharp):end + 1]]))  # the level by the edge
                beyond = lvl[order[end + 1:min(w, end + 1 + 3 * sharp)]]                   # ... and past it
                # (the gel's own background there: lanes push a bright strip's level up, a dark one's down)
                out_lvl = float(np.percentile(beyond, 25 if kind == "bright" else 75)) if len(beyond) else 0.0
                if edge - out_lvl < (t_bright if kind == "bright" else t_dark):
                    continue
                i90 = end
                while i90 > start and lvl[order[i90]] < out_lvl + 0.9 * (edge - out_lvl):
                    i90 -= 1
                i10 = end
                while i10 + 1 < w and lvl[order[i10 + 1]] > out_lvl + 0.1 * (edge - out_lvl):
                    i10 += 1
                if i10 - i90 > sharp:
                    continue
                level = float(np.median(lvl[core]))
                if kind == "bright":
                    prof = sig[r0:r1, core].mean(axis=1)
                    hp = prof - ndi.median_filter(prof, size=max(9, (r1 - r0) // 8), mode="nearest")
                    pk, _ = find_peaks(hp, prominence=max(0.3 * level, 5 * max(_noise(prof), 1e-12)), distance=3)
                    if len(pk) >= 2:
                        continue
                i50 = i90                       # the strip ends where its step over the gel is half gone
                while i50 + 1 < w and lvl[order[i50 + 1]] > out_lvl + 0.5 * (edge - out_lvl):
                    i50 += 1
                stop = min(i50 + 1, w)
                x_in = int(order[stop - 1])
                x0, x1 = (0, x_in + 1) if side == "left" else (x_in, w)
                found = {"side": side, "kind": kind, "x0": x0, "x1": x1, "width_px": x1 - x0,
                         "level_rel": _r((level if kind == "bright" else -level) / max(bright, 1e-12), 3)}
                tried.add(kind)
                pos = stop
                break
            if found is None:
                break
            out.append(found)
    return out

# ------------------------------------------------------------------ session
class GelSession:
    def __init__(self, store: ArtifactStore):
        self.store = store
        self.gels: "OrderedDict[str, Blot]" = OrderedDict()
        self.ladders: dict[str, dict] = {}        # gel -> ladder fit
        self.bands: dict[str, dict] = {}          # gel -> {params, lanes: {k: {bands, ...}}}
        self.calls: dict[str, dict] = {}          # gel -> genotype calls
        self.digests: dict[str, dict] = {}        # gel -> digest checks
        self.roles: dict[str, dict] = {}          # gel -> {lane: role} (ladder, sample, ntc, control)
        self.wells: dict[str, list] = {}
        self.findings: list[Finding] = []
        self.ops: list[dict] = []
        self.figures = True
        # the data folder's text (sheet, notes, metadata, file names), set by the tool layer: a ladder, its sizes or a
        # top band named in a call must be found there (or come with a ladder_source). None: the session is used
        # directly (a module or the API), whose caller is the source of the ladder it names.
        self.source_text: str | None = None

    # ------------------------------------------------------------ helpers
    def _record(self, op, **kw):
        self.ops.append({"op": op, **kw})

    def _add(self, f: Finding):
        key = (f.code, tuple(sorted(map(str, f.samples))))
        self.findings = [g for g in self.findings if (g.code, tuple(sorted(map(str, g.samples)))) != key]
        self.findings.append(f)
        return f

    def _drop(self, code, sample=None):
        self.findings = [g for g in self.findings
                         if not (g.code == code and (sample is None or sample in g.samples))]

    def _drop_gel(self, code, gel):
        self.findings = [g for g in self.findings
                         if not (g.code == code and any(str(s) == gel or str(s).startswith(gel + "/")
                                                        for s in g.samples))]

    def gel(self, name) -> Blot:
        if not self.gels:
            raise GelError("no gel images loaded; call gel_load first")
        key = str(name)
        if key not in self.gels:
            key = clean_id_part(Path(key).stem)
        if key not in self.gels:
            if len(self.gels) == 1 and name in (None, ""):
                return next(iter(self.gels.values()))
            raise GelError(f"unknown gel {name!r}; gels are {list(self.gels)}")
        return self.gels[key]

    def _role(self, g, k):
        return self.roles.get(g.name, {}).get(int(k), "sample")

    # --------------------------------------------------------------- load
    def load(self, paths, names=None, inverted="auto", channel=None):
        names = {str(k): str(v) for k, v in (names or {}).items()}
        seen, resolved = {}, {}
        for p in paths:
            p = Path(p)
            name = clean_id_part(names.get(p.name) or names.get(p.stem) or p.stem)
            try:
                raw, dt, ceil, csrc, note = read_blot(p, channel)
            except Exception as e:  # noqa: BLE001 - one bad file must not stop the rest
                self._add(Finding("gel.unreadable_file", "warn", f"{p.name} could not be read as an image: {e}",
                                  [p.name], {}))
                continue
            if inverted == "auto":
                inv = _detect_inverted(raw)
                isrc = "auto (" + ("dark bands on a light background" if inv else "bright bands on a dark background") + ")"
            else:
                if isinstance(inverted, str):
                    inverted = inverted.strip().lower() in ("true", "yes", "1")
                inv, isrc = bool(inverted), "given"
            g = Blot(name, p, raw, dt, ceil, csrc, inv, isrc, note)
            if g.sha in seen:
                self._add(Finding("gel.duplicate_image", "warn",
                                  f"{name} has exactly the same pixels as {seen[g.sha]}: one file saved twice, so it is "
                                  "not an independent gel.", sorted([name, seen[g.sha]]), {}))
            seen.setdefault(g.sha, name)
            lossy = p.suffix.lower() in (".jpg", ".jpeg")
            if dt == "uint8" or lossy:
                why = ("a JPEG (lossy compression changes pixel values)" if lossy else "") + \
                      (" and " if lossy and dt == "uint8" else "") + ("8-bit (256 grey levels)" if dt == "uint8" else "")
                self._add(Finding("gel.non_quantitative", "info",
                                  f"{name} is {why}: band sizes are unaffected, but band intensities (relative amounts, "
                                  "het allele ratios) are approximate. Use the imager's 16-bit TIFF for amounts.",
                                  [name], {"dtype": dt, "jpeg": lossy}))
            g.quantitative = not (dt == "uint8" or lossy)
            self.gels[name] = g
            self.roles.setdefault(name, {})
            resolved[name] = {"inverted": inv, "ceiling": ceil, "quantitative": g.quantitative}
            self._display_image(g)
        if not self.gels:
            raise GelError("no readable gel images")
        self._record("load", files=[Path(p).name for p in paths], names=names or None, inverted=inverted,
                     channel=channel, _resolved=resolved)
        return self.describe()

    def _display_image(self, g):
        """Grey 8-bit PNG of the gel (bands dark), stored as gel/<gel>/image for the review card and figures."""
        if not self.figures:
            return
        from skimage.io import imsave
        from skimage.transform import resize
        h, w = g.shape
        lo, hi = (float(v) for v in np.percentile(g.signal, [0.5, 99.8]))
        img = 1 - np.clip((g.signal - lo) / max(hi - lo, 1e-12), 0, 1)
        scale = min(1.0, DISPLAY_MAX_PX / max(h, w))
        if scale < 1:
            img = resize(img, (max(1, round(h * scale)), max(1, round(w * scale))), anti_aliasing=True)
        aid = f"gel/{g.name}/image"
        path = self.store.dir / (aid.replace("/", "__") + ".png")
        imsave(path, np.round(255 * img).astype(np.uint8), check_contrast=False)
        self.store._put(Artifact(aid, "figure", None, "", f"{g.name}: gel image (display copy, bands dark)",
                                 str(path.relative_to(self.store.run_dir)),
                                 {"tool": "gel_load", "scale": scale, "width_px": w, "height_px": h,
                                  "display_width_px": int(img.shape[1]), "display_height_px": int(img.shape[0]),
                                  "contrast": [lo, hi], "inverted": g.inverted}))

    def describe(self):
        out = []
        for g in self.gels.values():
            out.append({"gel": g.name, "file": g.path.name, "height_px": g.shape[0], "width_px": g.shape[1],
                        "dtype": g.dtype, "bit_depth_ceiling": g.ceiling, "inverted": g.inverted,
                        "inverted_source": g.inverted_source, "quantitative": g.quantitative,
                        "pct_pixels_at_ceiling": _r(100 * np.mean(g.signal >= g.ceiling), 3),
                        "band_rows": wbm._row_peaks(g.signal), "note": g.note or None, "lanes": len(g.lanes)})
        return {"gels": out}

    # -------------------------------------------------------------- lanes
    def detect_lanes(self, gel, n_lanes=None, lane_boundaries=None, lane_labels=None, rows=None,
                     width_frac=LANE_WIDTH_FRAC, exclude_lanes=None, exclude_reason=None, borders="auto"):
        g = self.gel(gel)
        h, w = g.shape
        labels = [str(x) for x in lane_labels] if lane_labels else None
        self._drop("gel.lane_count_mismatch", g.name)
        self._drop("gel.lanes_border_excluded", g.name)
        self._drop("gel.lane_on_border", g.name)
        if borders not in ("auto", "keep"):
            raise GelError(f"borders must be 'auto' or 'keep', not {borders!r}")
        edge = find_edge_borders(g.signal) if borders == "auto" else []
        xa = max([b["x1"] for b in edge if b["side"] == "left"], default=0)
        xb = min([b["x0"] for b in edge if b["side"] == "right"], default=w)
        if xb - xa < 0.5 * w:                       # never leave less than half the gel
            edge, xa, xb = [], 0, w
        if lane_boundaries:
            lanes = []
            for k, bd in enumerate(lane_boundaries, 1):
                x0, x1 = int(round(bd[0])), int(round(bd[1]))
                if not 0 <= x0 < x1 <= w:
                    raise GelError(f"lane {k} boundaries {bd} are outside the image width {w}")
                lanes.append({"lane": k, "x0": x0, "x1": x1, "center": (x0 + x1) / 2, "role": "sample"})
            pitch = float(np.median(np.diff([ln["center"] for ln in lanes]))) if len(lanes) > 1 else float(w)
            how = "given boundaries"
            on = [(ln["lane"], b) for ln in lanes for b in edge if b["kind"] == "bright" and
                  min(ln["x1"], b["x1"]) - max(ln["x0"], b["x0"]) > 0.5 * (ln["x1"] - ln["x0"])]
            if on:
                self._add(Finding("gel.lane_on_border", "warn",
                                  f"{g.name}: lane(s) {', '.join(str(k) for k, _ in on)} lie mostly on a strip at the "
                                  "image side that is bright over the full height with no bands (the tray or cassette "
                                  f"edge, columns {on[0][1]['x0']}-{on[0][1]['x1']}). Check the lane boundaries.",
                                  [g.name], {"lanes": [k for k, _ in on], "borders": [b for _, b in on]}))
            edge = []
            if labels and len(labels) != len(lanes):
                raise GelError(f"{len(labels)} lane labels for {len(lanes)} lane boundaries")
        else:
            want = int(n_lanes) if n_lanes else None
            grid = self._lane_grid(g.signal, want, rows, width_frac, xa, xb)
            if want is None and labels and len(grid["lanes"]) != len(labels):
                found = len(grid["lanes"])
                grid = self._lane_grid(g.signal, len(labels), rows, width_frac, xa, xb)
                self._add(Finding("gel.lane_count_mismatch", "warn",
                                  f"{g.name}: the column profile shows {found} lanes but the sheet names "
                                  f"{len(labels)}; the lane grid was fitted to the sheet's {len(labels)} lanes. Check "
                                  "the lane overlay (empty or merged lanes, a missing lane on the sheet).", [g.name],
                                  {"lanes_in_profile": found, "lanes_on_sheet": len(labels)}))
            elif want and grid["off_grid"]:
                self._add(Finding("gel.lane_count_mismatch", "warn",
                                  f"{g.name}: {grid['off_grid']} clear lane peak(s) in the column profile fall between "
                                  f"the {want} lanes of the fitted grid: the lane count on the sheet may be wrong or "
                                  "the lanes unevenly spaced. Check the count; give lane_boundaries if the grid is off.",
                                  [g.name], {"n_lanes": want, "peaks_off_grid": grid["off_grid"],
                                             "peaks_found": grid["n_peaks"]}))
            elif want and labels and len(labels) != want:
                self._add(Finding("gel.lane_count_mismatch", "warn",
                                  f"{g.name}: n_lanes={want} but {len(labels)} lane labels were given; labels were not "
                                  "assigned. Use the sheet's lane list for both.", [g.name],
                                  {"n_lanes": want, "labels": len(labels)}))
                labels = None
            lanes, pitch = grid["lanes"], grid["pitch"]
            how = "column-profile peaks on a fitted lane grid"
            if edge:
                how += f" (tray border(s) at the image side left out: lanes looked for in columns {xa}-{xb})"
                self._add(Finding("gel.lanes_border_excluded", "info",
                                  f"{g.name}: " + "; ".join(
                                      f"columns {b['x0']}-{b['x1']} at the {b['side']} side are "
                                      + ("a strip brighter than the gel over the full height with no bands (the tray "
                                         "or cassette edge)" if b["kind"] == "bright" else
                                         "darker than the gel over the full height (outside the gel)")
                                      for b in edge)
                                  + f"; lanes were looked for in columns {xa}-{xb}. If a lane is there, give "
                                  "borders='keep' or lane_boundaries.", [g.name], {"borders": edge,
                                                                                    "lane_columns": [xa, xb]}))
            if any(ln.get("clipped") for ln in lanes):
                self._add(Finding("gel.lane_count_mismatch", "warn",
                                  f"{g.name}: the fitted lane grid runs past the image edge; the lane count or the "
                                  "crop may be wrong.", [g.name], {"n_lanes": want}))
        g.lanes, g.pitch = lanes, pitch
        g.labels = {ln["lane"]: lab for ln, lab in zip(lanes, labels)} if labels and len(labels) == len(lanes) else {}
        g.excluded = {}
        nums = {ln["lane"] for ln in lanes}
        for k in exclude_lanes or []:
            if int(k) not in nums:
                raise GelError(f"{g.name}: no lane {k} to exclude; lanes are {sorted(nums)}")
            g.excluded[int(k)] = str(exclude_reason or "excluded")
        # a new lane grid: the ladder fit, bands and calls of the old grid (and the roles it gave lane numbers) are gone
        stale = any(g.name in d for d in (self.ladders, self.bands, self.calls, self.digests))
        for d in (self.ladders, self.bands, self.calls, self.digests, self.wells):
            d.pop(g.name, None)
        if stale:
            mine = lambda f: any(str(x) == g.name or str(x).startswith(g.name + "/") for x in f.samples)
            for f in [f for f in self.findings if mine(f) and f.code not in
                      ("gel.non_quantitative", "gel.duplicate_image", "gel.unreadable_file", "gel.lane_count_mismatch",
                       "gel.tilted_lanes", "gel.lanes_border_excluded", "gel.lane_on_border")]:
                self.findings.remove(f)
        roles = self.roles[g.name] = {}
        for ln in lanes:
            guess = _lane_role_from_label(g.labels.get(ln["lane"]))
            if guess == "ntc":
                roles[ln["lane"]] = "ntc"
            if ln["lane"] in g.excluded:
                ln["role"] = "excluded"
        self._tilt_check(g)
        colsig = [float(g.signal[:, ln["x0"]:ln["x1"]].mean()) for ln in lanes]
        bg = float(np.percentile(g.signal, 10))
        med = float(np.median([c - bg for c in colsig])) or 1e-12
        self.store.number(f"gel/{g.name}/n_lanes", len(lanes), "", f"{g.name}: lanes", {"tool": "gel_detect_lanes",
                                                                                         "how": how})
        self._lanes_table(g)
        self._record("detect_lanes", gel=g.name, n_lanes=n_lanes, lane_boundaries=lane_boundaries,
                     lane_labels=lane_labels, rows=rows, width_frac=width_frac,
                     exclude_lanes=[int(k) for k in exclude_lanes] if exclude_lanes else None,
                     exclude_reason=exclude_reason, **({"borders": borders} if borders != "auto" else {}))
        self._overlay(g)
        return {"gel": g.name, "method": how, "pitch_px": _r(pitch, 2), "width_frac": width_frac,
                **({"borders_left_out": [{k: b[k] for k in ("side", "kind", "x0", "x1")} for b in edge]} if edge else {}),
                "lanes": [{"lane": ln["lane"], "label": g.labels.get(ln["lane"]), "x0": ln["x0"], "x1": ln["x1"],
                           "column_signal_rel": _r((c - bg) / med, 2)}
                          | ({"excluded": g.excluded[ln["lane"]]} if ln["lane"] in g.excluded else {})
                          | ({"role": "no-template control (from its label)"} if roles.get(ln["lane"]) == "ntc" else {})
                          for ln, c in zip(lanes, colsig)]}

    @staticmethod
    def _lane_grid(signal, n_lanes, rows, width_frac, xa, xb):
        """find_lane_grid with the tray borders (columns before xa and from xb on) replaced, row by row, by the gel
        beside them (the 10th percentile of the next max(3, 2% of the width) columns): no step is left at the border
        for the column profile to take for a lane edge, and a lane next to the border keeps its own profile."""
        h, w = signal.shape
        if xa == 0 and xb == w:
            return find_lane_grid(signal, n_lanes, rows, width_frac)
        sig = np.array(signal, float)
        k = max(3, w // 50)
        if xa > 0:
            sig[:, :xa] = np.percentile(sig[:, xa:min(w, xa + k)], 10, axis=1)[:, None]
        if xb < w:
            sig[:, xb:] = np.percentile(sig[:, max(0, xb - k):xb], 10, axis=1)[:, None]
        return find_lane_grid(sig, n_lanes, rows, width_frac)

    def _tilt_check(self, g):
        """Lane centres drifting sideways between the top and the bottom third of the gel: tilted lanes."""
        self._drop("gel.tilted_lanes", g.name)
        if len(g.lanes) < 3 or not g.pitch:
            return
        h, w = g.shape
        cols = g.signal[h // 6:5 * h // 6].mean(axis=0)
        contrast = float(cols.max() - cols.min()) or 1e-12
        shifts = []
        for ln in g.lanes:
            a = int(max(0, ln["center"] - 0.6 * g.pitch))
            z = int(min(w, ln["center"] + 0.6 * g.pitch))
            if z - a < 5:
                continue
            cs = []
            for r0, r1 in ((h // 6, h // 2), (h // 2, 5 * h // 6)):
                prof = g.signal[r0:r1, a:z].mean(axis=0)
                prof = prof - prof.min()
                if prof.sum() <= 0 or prof.max() < 0.15 * contrast:
                    cs.append(None)                 # too little signal in this half of the lane to place it
                    continue
                cs.append(float(np.sum(np.arange(a, z) * prof) / prof.sum()))
            if None not in cs:
                shifts.append(cs[1] - cs[0])
        if len(shifts) < 3:
            return
        # the two halves' centres are a third of the image apart: drift over the gel's height is 3x their shift
        med = 3.0 * float(np.median(shifts))
        if abs(med) > TILT_FRAC * g.pitch:
            self._add(Finding("gel.tilted_lanes", "warn",
                              f"{g.name}: lanes drift {med:+.1f} px sideways from the top to the bottom of the gel "
                              f"({abs(med) / g.pitch:.0%} of the lane spacing): the image is rotated or the lanes ran "
                              "crooked. Lane boxes are vertical, so bands at the edges may be clipped; straighten the "
                              "image (rotate it) and load it again.", [g.name],
                              {"shift_px": _r(med, 2), "pitch_px": _r(g.pitch, 2)}))

    def _lanes_table(self, g):
        df = pd.DataFrame([{"lane": ln["lane"], "label": g.labels.get(ln["lane"]), "x0": ln["x0"], "x1": ln["x1"],
                            "center": ln["center"], "role": self._role(g, ln["lane"]) if ln["role"] != "excluded"
                            else "excluded", "excluded": g.excluded.get(ln["lane"])} for ln in g.lanes])
        self.store.table(f"gel/{g.name}/lanes", df, f"{g.name}: lane positions (image px; x1 exclusive)",
                         {"tool": "gel_detect_lanes", "width_px": g.shape[1], "height_px": g.shape[0]})

    def _profile(self, g, ln):
        return g.signal[:, ln["x0"]:ln["x1"]].mean(axis=1)

    # ------------------------------------------------------------- ladder
    def ladder(self, gel, lanes, ladder=None, sizes_bp=None, top_band_bp=None, method="pchip", rows=None,
               ladder_source=None, sourced=None):
        """Fit the ladder. A ladder (name, sizes_bp or top_band_bp) that the data folder's text does not record and
        that comes without a ladder_source, or no ladder at all, is not used for sizes: each band gets one size per
        candidate reading (as for an ambiguous ladder) and the finding blocks. ladder='best_fit' opts into the best
        fit of the table on purpose (free when the session is used directly; with a ladder_source from the tools).
        sourced: the verdict recorded by an earlier run (replay); None decides it here."""
        g = self.gel(gel)
        if not g.lanes:
            raise GelError(f"detect lanes on {g.name} first (gel_detect_lanes)")
        if method not in FIT_METHODS:
            raise GelError(f"method is one of {FIT_METHODS}")
        lane_ids = [int(k) for k in _as_list(lanes)]
        if not lane_ids:
            raise GelError("give the ladder lane(s), e.g. lanes=[1] or [1, 15] for a ladder at each side")
        for k in lane_ids:
            if not any(x["lane"] == k for x in g.lanes):
                raise GelError(f"{g.name}: no lane {k}; lanes are {[x['lane'] for x in g.lanes]}")
        h = g.shape[0]
        r0, r1 = (int(rows[0]), int(rows[1])) if rows else (0, h)
        for code in ("gel.ladder_not_recognised", "gel.ladder_poor_fit", "gel.ladder_ambiguous", "gel.smile",
                     "gel.ladder_assumed", "gel.ladder_lanes_disagree", "gel.ladder_unsourced"):
            self._drop_gel(code, g.name)
        best_fit = is_best_fit(ladder)
        if sourced is None:
            sourced, missing = ladder_sourcing(self.source_text, ladder, sizes_bp, top_band_bp, ladder_source)
        else:
            missing = [] if sourced else ["the ladder (recorded as not sourced)"]
        sourced = bool(sourced)
        named = None if best_fit else ladder
        chosen = None
        if named or sizes_bp:
            lad, how, assumed = resolve_ladder(named, sizes_bp)
        else:                                        # not named: every ladder in the table is tried
            chosen = self._choose_ladder(g, lane_ids, r0, r1, top_band_bp)
            lad, how, assumed = chosen["ladder"], chosen["how"], True
            if sourced:
                self._add(Finding("gel.ladder_assumed", "warn",
                                  f"{g.name}: the ladder is not named; {how}. Sizes depend on this choice: name the "
                                  "product (or give sizes_bp, or top_band_bp) if it is not the one loaded.", [g.name],
                                  {"ladder": lad["id"], "candidates": chosen["ranking"], "best_fit": best_fit}))
            elif not missing:
                self._add(Finding("gel.ladder_assumed", "block",
                                  f"{g.name}: the ladder is not named in the data folder (sheet, notes, metadata, file "
                                  f"names) or the call; {how}. A best fit alone does not identify a ladder (ladders "
                                  "share most sizes and a short run shows only some bands), so no size is reported: "
                                  "each band keeps one size per candidate ladder (size_bp_candidate_<id>); band order "
                                  "and calls on which every candidate agrees stand. To size the gel give the ladder "
                                  "product as recorded, its sizes_bp, or top_band_bp, each with ladder_source (where "
                                  "it comes from: the lab notebook, the paper's methods) if the data folder does not "
                                  "say it.", [g.name],
                                  {"ladder": lad["id"], "candidates": chosen["ranking"], "sizes_withheld": True}))
            if chosen["ambiguous"]:
                self._add(Finding("gel.ladder_ambiguous", "warn",
                                  f"{g.name}: the ladder is not named and {chosen['ambiguous']}; name the ladder (or give "
                                  "top_band_bp, the size of the top ladder band seen).", [g.name],
                                  {"candidates": chosen["ranking"][:3]}))
        if assumed and chosen is None:
            self._add(Finding("gel.ladder_assumed", "warn",
                              f"{g.name}: the sheet names the ladder as {ladder!r} without a vendor; {how}. Ladders of "
                              "the same name differ between vendors (band sizes and number); name the product (or give "
                              "sizes_bp) if this is not it.", [g.name], {"ladder": lad["id"]}))
        per = OrderedDict()
        for k in lane_ids:
            ln = next(x for x in g.lanes if x["lane"] == k)
            pk = self._ladder_peaks(g, ln, r0, r1)
            m, ok, _ = self._match_lane(pk, lad, top_band_bp, r0, r1)
            entry = {"lane": k, "peaks": len(pk), "ok": ok, "match": m, "_pk": pk, "center": ln["center"],
                     "fwhm": float(np.median([p["fwhm"] for p in pk])) if pk else None}
            if ok:
                self._ladder_entry(entry, method)
            per[k] = entry
            self.roles.setdefault(g.name, {})[k] = "ladder"
            ln["role"] = "ladder" if ln["role"] != "excluded" else ln["role"]
        good = [e for e in per.values() if e["ok"]]
        if len(good) >= 2:
            self._align_ladder_lanes(good, lad, method)
            # a ladder lane whose bands sit far from the best lane's (more than a smile can move them: 6% of the
            # ladder's span, median over the shared sizes) is not the same ladder run alongside: it is left out
            ref = max(good, key=lambda e: (len(e["rows"]), -(e["rms_pct"] if e["rms_pct"] is not None else 99)))
            span = max(ref["rows"]) - min(ref["rows"])
            for e in good:
                if e is ref:
                    continue
                common = [s for s in e["sizes"] if s in ref["sizes"]]
                dif = [abs(e["rows"][e["sizes"].index(s)] - ref["rows"][ref["sizes"].index(s)]) for s in common]
                if len(common) < 3 or np.median(dif) > 0.06 * span:
                    e["ok"], e["disagrees"] = False, True
                    self._add(Finding("gel.ladder_lanes_disagree", "warn",
                                      f"{g.name}: ladder lane {e['lane']} does not line up with ladder lane "
                                      f"{ref['lane']} (its bands sit a median {np.median(dif) if dif else float('nan'):.0f}"
                                      f" px away, more than a smile moves them; {len(common)} sizes shared): it is not used "
                                      "for sizing. Check that it is a ladder lane and the same ladder.", [g.name],
                                      {"lane": e["lane"], "reference_lane": ref["lane"],
                                       "median_row_difference_px": _r(np.median(dif), 1) if dif else None}))
            good = [e for e in per.values() if e["ok"]]
        cands = None if top_band_bp else self._ladder_candidates(g, lad, per, good, chosen, r0, r1, method)
        ambiguous = bool(cands)
        if not sourced and good and not cands:        # a ladder not recorded: its reading (and others') as candidates
            cands = self._withheld_candidates(g, lad, good, chosen, r0, r1, method)
        if missing:
            self._add(Finding("gel.ladder_unsourced", "block",
                              f"{g.name}: {', '.join(missing)} given with the call appear(s) nowhere in the data "
                              "folder (sheet, notes, metadata, file names) and no ladder_source says where it comes "
                              "from. A ladder that is not recorded is a guess, so no size is reported: each band keeps "
                              "one size per candidate reading (size_bp_candidate_<id>); band order and calls on which "
                              "every candidate agrees stand. Give ladder_source (where the ladder comes from: the lab "
                              "notebook, the paper's methods, the scientist) with the call, or the ladder as the data "
                              "folder records it.", [g.name],
                              {"missing": missing, "ladder": lad["id"], "sizes_withheld": True}))
        for e in per.values():
            e.pop("_pk", None)
        for c in cands or []:
            for e in c["lanes"].values():
                e.pop("_pk", None)
        fit = {"ladder": {k: lad.get(k) for k in ("id", "vendor", "product", "catalog", "sizes_bp", "source_url")},
               "how": how, "assumed": assumed, "method": method, "lanes": per, "top_band_bp": top_band_bp,
               "smile": None, "ok": bool(good), **({"candidates": cands} if cands else {}),
               "sourced": sourced, "ladder_source": ladder_source,
               "withheld": None if sourced else ("unsourced" if missing else "not named"), "ambiguous": ambiguous}
        bad = [e["lane"] for e in per.values() if not e["ok"] and not e.get("disagrees")]
        if bad:
            e0 = per[bad[0]]
            got = len(e0["match"]["pairs"]) if e0["match"] else 0
            self._add(Finding("gel.ladder_not_recognised", "block" if not good else "warn",
                              f"{g.name}: the ladder in lane(s) {bad} does not match {lad['product']} "
                              f"({len(lad['sizes_bp'])} bands): {got} of its bands could be aligned with the "
                              f"{e0['peaks']} peaks in the lane. " + ("No band can be sized from it. " if not good else
                                                                      "The other ladder lane is used. ")
                              + "Check the ladder lane and the product named in the sheet, or give sizes_bp / "
                              "top_band_bp.", [g.name], {"lanes": bad, "matched": got, "peaks": e0["peaks"],
                                                         "ladder": lad["id"]}))
        for e in good:
            # strong peaks the named ladder cannot explain (outside the well zone at the top): another product loaded
            # than the one named, whose shared sizes alone happened to align
            m = e["match"]
            hts = [p[3] for p in m["pairs"]]
            mh = float(np.median(hts)) if hts else 0.0
            wz = r0 + 0.12 * (r1 - r0)
            extra = [r for r, hgt in m["extra_peaks"] if r > wz and hgt >= 0.3 * mh]
            if len(extra) >= 3 and len(extra) >= 0.25 * len(m["pairs"]):
                self._add(Finding("gel.ladder_not_recognised", "warn",
                                  f"{g.name}: ladder lane {e['lane']} has {len(extra)} strong bands that "
                                  f"{lad['product']} does not have (rows {extra[:6]}); only the sizes the two share were "
                                  "aligned. The lane probably holds another ladder: check the product in the sheet, or "
                                  "give sizes_bp.", [g.name], {"lanes": [e["lane"]], "extra_rows": extra,
                                                               "matched": len(m["pairs"]), "ladder": lad["id"]}))
            if e["match"].get("ambiguous") and not ambiguous:
                self._add(Finding("gel.ladder_ambiguous", "warn",
                                  f"{g.name}: ladder lane {e['lane']}: {e['match']['ambiguous']}.", [g.name],
                                  {"lane": e["lane"]}))
            poor = (e["rms_pct"] is not None and e["rms_pct"] > LADDER_RMS_PCT) or e["loglinear"]["r2"] < 0.95
            if poor:
                self._add(Finding("gel.ladder_poor_fit", "warn",
                                  f"{g.name}: ladder lane {e['lane']} fits poorly: leave-one-out size error RMS "
                                  f"{e['rms_pct']:.1f}% (max {e['max_abs_pct']:.1f}%), global log-linear R^2 "
                                  f"{e['loglinear']['r2']:.3f}. Sizes from it carry that error; check that the "
                                  "ladder named is the one loaded and that its bands are resolved.", [g.name],
                                  {"lane": e["lane"], "rms_pct": _r(e["rms_pct"], 2), "r2": _r(e["loglinear"]["r2"], 4)}))
        if ambiguous:
            self._drop_gel("gel.ladder_ambiguous", g.name)
            why = (chosen or {}).get("ambiguous") or next((e["match"]["ambiguous"] for e in good
                                                           if e["match"].get("ambiguous")), "")
            self._add(Finding("gel.ladder_ambiguous", "block",
                              f"{g.name}: the ladder can be read in {len(cands)} ways that fit about equally well ("
                              + "; ".join(f"{c['id']}: {c['label']}" for c in cands) + f"). {why.split(';')[0]}. "
                              "No single size is reported: each band gets one size per candidate, and a genotype is "
                              "called only where every candidate gives the same call. Settle it with top_band_bp (the "
                              "size of the top ladder band seen)" + (" or the ladder's name" if chosen else "")
                              + ", or exclude the gel.", [g.name],
                              {"candidates": [{"id": c["id"], "label": c["label"], "top_band_bp": c["top_band_bp"],
                                               "ladder": c["ladder"]} for c in cands]}))
        if len(good) >= 2:
            fit["smile"] = self._ladder_smile(g, good)
        self.ladders[g.name] = fit
        self._store_ladder(g, fit)
        self._lanes_table(g)
        self._record("ladder", gel=g.name, lanes=lane_ids, ladder=ladder, sizes_bp=list(sizes_bp) if sizes_bp else None,
                     top_band_bp=top_band_bp, method=method, rows=rows, ladder_source=ladder_source, sourced=sourced,
                     _resolved={"id": lad["id"], "product": lad["product"], "vendor": lad.get("vendor"),
                                "catalog": lad.get("catalog"), "source_url": lad.get("source_url"), "how": how,
                                "matched": {str(e["lane"]): len(e["rows"]) for e in good},
                                "rms_pct": {str(e["lane"]): _r(e["rms_pct"], 2) for e in good},
                                **({"readings": [f"{c['id']}: {c['label']}" for c in cands]} if cands else {}),
                                **({"withheld": fit["withheld"]} if fit["withheld"] else {}),
                                **({"ladder_source": ladder_source} if ladder_source else {})})
        if g.name in self.bands:            # bands searched before: ladder lanes leave them, the rest are sized again
            for k in lane_ids:
                self.bands[g.name]["lanes"].pop(k, None)
            self._size_all(g)
        self._overlay(g)
        self._ladder_figure(g)
        return self._ladder_result(g)

    def _ladder_candidates(self, g, lad, per, good, chosen, r0, r1, method):
        """The readings of an ambiguous ladder that no top_band_bp settles: [{id, label, ladder, top_band_bp, lanes}],
        the chosen reading first. An unnamed ladder that another ladder in the table fits about as well: that ladder's
        alignment of each ladder lane; otherwise each lane's alternative alignment (the same ladder shifted along the
        peaks), lanes without one unchanged. None when there is no second reading to report."""
        if not good:
            return None
        alt_lanes = OrderedDict()
        other_lad = (chosen or {}).get("ambiguous_with")
        if other_lad is not None:
            for e in good:
                ln = next(x for x in g.lanes if x["lane"] == e["lane"])
                pk = self._ladder_peaks(g, ln, r0, r1)
                m, ok, _ = self._match_lane(pk, other_lad, None, r0, r1)
                if ok:
                    ne = {"lane": e["lane"], "peaks": len(pk), "ok": True, "match": m, "_pk": pk,
                          "center": e["center"], "fwhm": e["fwhm"]}
                    self._ladder_entry(ne, method)
                    alt_lanes[e["lane"]] = ne
        readings = [(lad, OrderedDict((e["lane"], e) for e in good))]
        if other_lad is not None:
            if alt_lanes:
                readings.append((other_lad, alt_lanes))
        else:
            other_lad = lad
            for i in range(MAX_ALT_READINGS):
                alt_lanes = OrderedDict()
                for e in good:
                    alts = (e["match"] or {}).get("alternatives") or [] if (e["match"] or {}).get("ambiguous") else []
                    if i < len(alts) and len(alts[i]["pairs"]) >= 3:
                        ne = {"lane": e["lane"], "peaks": e["peaks"], "ok": True, "center": e["center"],
                              "fwhm": e["fwhm"], "_pk": e.get("_pk") or [],
                              "match": dict(e["match"], pairs=alts[i]["pairs"], ambiguous=None, alternatives=[])}
                        self._ladder_entry(ne, method)
                        alt_lanes[e["lane"]] = ne
                if not alt_lanes:
                    break
                for e in good:
                    alt_lanes.setdefault(e["lane"], e)
                readings.append((lad, alt_lanes))
        if len(readings) < 2:
            return None
        out = []
        for cid, (lname, lanes) in zip("ABCDEFGH", readings):
            e0 = next(iter(lanes.values()))
            top = min(zip(e0["rows"], e0["sizes"]))          # the highest matched band (smallest row)
            label = (f"{lname.get('vendor', '')} {lname['product']}".strip() if other_lad is not lad else lname["product"])
            out.append({"id": cid, "ladder": lname["id"], "top_band_bp": float(top[1]), "lanes": lanes,
                        "label": f"{label}, the band at row {top[0]:.0f} in ladder lane {e0['lane']} read as "
                                 f"{top[1]:g} bp"})
        return out

    def _withheld_candidates(self, g, lad, good, chosen, r0, r1, method):
        """The readings of a ladder that is not recorded: the one used (named, or the best fit), then, for an unnamed
        ladder, up to two other recognised ladders of the table that size the lane differently."""
        readings = [(lad, OrderedDict((e["lane"], e) for e in good))]
        for other in (chosen or {}).get("others") or []:
            lanes = OrderedDict()
            for e in good:
                ln = next(x for x in g.lanes if x["lane"] == e["lane"])
                pk = self._ladder_peaks(g, ln, r0, r1)
                m, ok, _ = self._match_lane(pk, other, None, r0, r1)
                if ok:
                    ne = {"lane": e["lane"], "peaks": len(pk), "ok": True, "match": m, "_pk": pk,
                          "center": e["center"], "fwhm": e["fwhm"]}
                    self._ladder_entry(ne, method)
                    lanes[e["lane"]] = ne
            if lanes:
                for e in good:
                    lanes.setdefault(e["lane"], e)
                readings.append((other, lanes))
        out = []
        for cid, (lname, lanes) in zip("ABCDEFGH", readings):
            e0 = next(iter(lanes.values()))
            top = min(zip(e0["rows"], e0["sizes"]))
            label = f"{lname.get('vendor') or ''} {lname['product']}".strip()
            out.append({"id": cid, "ladder": lname["id"], "top_band_bp": float(top[1]), "lanes": lanes,
                        "label": f"{label}, the band at row {top[0]:.0f} in ladder lane {e0['lane']} read as "
                                 f"{top[1]:g} bp"})
        return out

    def _ladder_peaks(self, g, ln, r0, r1):
        seg = self._profile(g, ln)[r0:r1]
        d = ndi.gaussian_filter1d(seg, 1.0) - _baseline(seg, max(15, (r1 - r0) // 12))
        noise = _noise(seg) or 1e-12
        return _peaks(d, noise, max(4 * noise, 0.03 * max(d.max(), 1e-12)), r0)

    @staticmethod
    def _match_lane(pk, lad, top_band_bp, r0, r1):
        """(match, recognised?, strong peaks below the well zone the ladder leaves unexplained) for one lane."""
        m = match_ladder([p["row"] for p in pk], [p["height"] for p in pk], lad["sizes_bp"],
                         lad.get("reference_bp") or (), top_band_bp)
        in_range = len(_merge_comigrating(lad["sizes_bp"]))
        need = max(5, int(np.ceil(LADDER_MIN_MATCH * min(in_range, max(len(pk), 1)))))
        need = min(need, max(4, in_range - 1))      # a short ladder (6 bands) can still be recognised
        # recognised: enough bands matched, few of the ladder's bands missing inside the matched run (any few
        # peaks can be aligned with a subset of a long ladder if bands may be skipped freely), and fewer strong
        # peaks left over (below the well zone) than bands matched
        ok = m is not None and len(m["pairs"]) >= need and m["skipped"] <= max(2, 0.3 * len(m["pairs"]))
        left = []
        if m is not None:
            mh = float(np.median([p[3] for p in m["pairs"]]))
            left = [r for r, hgt in m["extra_peaks"] if r > r0 + 0.12 * (r1 - r0) and hgt >= 0.3 * mh]
            ok = ok and len(left) < len(m["pairs"])
        return m, ok, left

    def _choose_ladder(self, g, lane_ids, r0, r1, top_band_bp):
        """The ladder is not named: match every ladder in the table (with band sizes) to the ladder lane(s) and keep
        the best: bands matched, less ladder bands skipped inside the run, less every strong peak (below the well zone)
        it leaves unexplained, less the bend penalty, plus the reference-band brightness term (match_ladder's score
        less the strong peaks left outside the matched run). Two ladders that fit about as well (within 1) and size
        the matched rows differently (median > 5%) make the choice ambiguous."""
        pks = {k: self._ladder_peaks(g, next(x for x in g.lanes if x["lane"] == k), r0, r1) for k in lane_ids}
        scored = []
        for lad in ladders().values():
            if not lad.get("sizes_bp"):
                continue
            tot, matched, oks, fits = 0.0, 0, 0, []
            for pk in pks.values():
                m, ok, left = self._match_lane(pk, lad, top_band_bp, r0, r1)
                if m is None:
                    tot -= 99
                    continue
                inside = m["unexplained_strong"]
                tot += m["score"] + inside - len(left)      # every strong unexplained peak counts once
                matched += len(m["pairs"])
                oks += bool(ok)
                fits.append(m["pairs"])
            frac = matched / max(1, len(pks) * len(_merge_comigrating(lad["sizes_bp"])))
            scored.append({"ladder": lad, "score": tot, "matched": matched, "ok": oks, "fits": fits, "frac": frac})
        if not scored:
            raise GelError("no ladder in the table has band sizes; name the ladder or give sizes_bp")
        # ties: the ladder with more of its bands seen (a long ladder can lay a subset of its bands on a short run)
        scored.sort(key=lambda c: (c["ok"] > 0, round(c["score"], 1), round(c["frac"], 2), c["matched"]), reverse=True)
        best = scored[0]
        if not best["ok"]:
            raise GelError(f"{g.name}: the ladder is not named and none of the {len(scored)} ladders in BioAnalyst's "
                           "table matches the ladder lane; name it (or give sizes_bp from its datasheet)")

        def name(c):
            return f"{c['ladder']['vendor']} {c['ladder']['product']}"

        def sizes_at(fit, rws):
            pr = sorted((r, np.log10(sz)) for sz, r, _, _ in fit)
            rr, ll = np.array([p[0] for p in pr]), np.array([p[1] for p in pr])
            return [10 ** float(np.interp(r, rr, ll)) if rr[0] <= r <= rr[-1] else None for r in rws]

        amb, amb_with, others = None, None, []
        b_rows = [r for _, r, _, _ in best["fits"][0]] if best["fits"] else []
        for other in scored[1:]:
            if not other["ok"] or not other["fits"]:
                continue
            sa, sb = sizes_at(best["fits"][0], b_rows), sizes_at(other["fits"][0], b_rows)
            dif = [(r, a, b) for r, a, b in zip(b_rows, sa, sb) if a and b]
            if len(dif) >= 3:
                rel = [abs(np.log(b / a)) for _, a, b in dif]
                if np.median(rel) > np.log(1.05):
                    # recognised ladders that size the lane differently: the other readings of a ladder not recorded
                    if len(others) < 2:
                        others.append(other["ladder"])
                    if amb is None and other["score"] >= best["score"] - 1.0:
                        r, a, b = dif[int(np.argmax(rel))]
                        amb = (f"{name(best)} and {name(other)} fit about equally well but size the ladder lane "
                               f"differently (row {r:.0f}: {a:.0f} vs {b:.0f} bp)")
                        amb_with = other["ladder"]
        ranking = [{"ladder": c["ladder"]["id"], "score": _r(c["score"], 1), "matched": c["matched"],
                    "recognised": bool(c["ok"])} for c in scored[:5]]
        nxt = next((c for c in scored[1:] if c["ok"]), None)
        how = (f"of the {len(scored)} ladders in BioAnalyst's table, {name(best)} fits best ({best['matched']} bands "
               f"matched, score {best['score']:.1f}" + (f"; next {name(nxt)}, score {nxt['score']:.1f}" if nxt else "")
               + ")")
        if not best["ladder"].get("verified", True):
            how += " (its band sizes are the vendor's published list, not re-read from its page)"
        return {"ladder": best["ladder"], "how": how, "ranking": ranking, "ambiguous": amb, "ambiguous_with": amb_with,
                "others": others}

    @staticmethod
    def _ladder_entry(entry, method):
        """Fill a ladder lane's fit fields from its matched pairs."""
        m, pk = entry["match"], entry["_pk"]
        rws = [p[1] for p in m["pairs"]]
        szs = [p[0] for p in m["pairs"]]
        fw = {round(p["row"], 4): p["fwhm"] for p in pk}
        loo = loo_errors(rws, szs, method)
        b, a, r2, ll_res = loglinear(rws, szs)
        entry.update(rows=rws, sizes=szs, labels=[p[2] for p in m["pairs"]], loo_pct=loo.tolist(),
                     fwhm_px=[fw.get(round(r, 4)) for r in rws],
                     rms_pct=float(np.sqrt(np.nanmean(loo ** 2))) if np.isfinite(loo).any() else None,
                     max_abs_pct=float(np.nanmax(np.abs(loo))) if np.isfinite(loo).any() else None,
                     loglinear={"slope": b, "intercept": a, "r2": r2, "resid_pct": ll_res.tolist()})

    def _align_ladder_lanes(self, good, lad, method):
        """Read the ladder lanes against each other, as a person does: lanes run nearly parallel, so the lane matched
        best (most bands, smallest residual) gives the others their band identities. Its rows, moved by the median
        offset to the other lane's nearest peaks, are matched to that lane's peaks (order-preserving, within 40% of
        the local spacing) and the run is extended; the transferred alignment replaces the lane's own when it explains
        at least as many bands and differs (a lane slipped by a band on its own)."""
        ref = max(good, key=lambda e: (len(e["rows"]), -(e["rms_pct"] if e["rms_pct"] is not None else 99)))
        merged = _merge_comigrating(lad["sizes_bp"])
        x = np.log10([s for s, _ in merged])
        idx = {round(s, 6): j for j, (s, _) in enumerate(merged)}
        for e in good:
            if e is ref or not e["_pk"]:
                continue
            prow = np.array(sorted(p["row"] for p in e["_pk"]))
            hts = np.array([p["height"] for p in sorted(e["_pk"], key=lambda p: p["row"])])
            offs = [prow[int(np.argmin(np.abs(prow - r)))] - r for r in ref["rows"]]
            off = float(np.median(offs))
            js = [idx[round(s, 6)] for s in ref["sizes"]]
            pred = np.array(ref["rows"]) + off
            pairs = _monotone_match(pred, prow, _tolerances(pred))
            pairs = [(js[a], b) for a, b in pairs]
            if len(pairs) < 3:
                continue
            pairs = _extend(prow, x, pairs, hts)
            own = {(round(s, 6), round(r, 3)) for s, r in zip(e["sizes"], e["rows"])}
            new = {(round(float(merged[a][0]), 6), round(float(prow[b]), 3)) for a, b in pairs}
            if len(pairs) >= len(e["rows"]) and new != own:
                e["match"] = dict(e["match"], pairs=[(float(merged[a][0]), float(prow[b]), merged[a][1], float(hts[b]))
                                                     for a, b in pairs],
                                  unmatched_bp=[merged[j][1] for j in range(len(merged)) if j not in {a for a, _ in pairs}],
                                  transferred_from=ref["lane"])
                used = {b for _, b in pairs}
                e["match"]["extra_rows"] = [round(float(prow[i]), 1) for i in range(len(prow)) if i not in used]
                e["match"]["extra_peaks"] = [(round(float(prow[i]), 1), float(hts[i])) for i in range(len(prow))
                                             if i not in used]
                self._ladder_entry(e, method)

    def _typical_fwhm(self, g):
        """Typical band FWHM as a function of row, from the matched ladder bands (None without a ladder)."""
        fit = self.ladders.get(g.name)
        pts = sorted((r, w) for e in (fit or {}).get("lanes", {}).values() if e.get("ok")
                     for r, w in zip(e["rows"], e.get("fwhm_px") or []) if w)
        if len(pts) < 3:
            return None
        rr = np.array([p[0] for p in pts])
        ww = ndi.median_filter(np.array([p[1] for p in pts]), size=3, mode="nearest")
        return lambda row: float(np.interp(row, rr, ww))

    def _ladder_smile(self, g, good):
        """Rows of the same ladder bands in different ladder lanes: the spread across the gel (tilt or smile)."""
        common = set(good[0]["sizes"])
        for e in good[1:]:
            common &= set(e["sizes"])
        if len(common) < 3:
            return None
        diffs = {}
        for s in sorted(common, reverse=True):
            rws = [e["rows"][e["sizes"].index(s)] for e in good]
            diffs[s] = max(rws) - min(rws)
        spread = max(diffs.values())
        fwhm = float(np.median([e["fwhm"] for e in good if e["fwhm"]])) if any(e["fwhm"] for e in good) else 4.0
        out = {"common_sizes": len(common), "max_row_difference_px": spread,
               "per_size_px": {f"{k:g}": _r(v, 2) for k, v in diffs.items()}}
        if spread > max(SMILE_MIN_PX, 0.5 * fwhm):
            # what the difference would do to a size if it were not corrected
            e0 = good[0]
            f0 = LaneFit(e0["rows"], e0["sizes"], "pchip")
            s_worst = max(diffs, key=diffs.get)
            r = e0["rows"][e0["sizes"].index(s_worst)]
            a, _, st = f0.size(r + diffs[s_worst])
            err = abs(a / s_worst - 1) * 100 if a else None
            out["uncorrected_error_pct"] = err
            lanes = [e["lane"] for e in good]
            self._add(Finding("gel.smile", "warn",
                              f"{g.name}: the ladder bands sit at different rows in ladder lanes {lanes} (up to "
                              f"{spread:.1f} px, at {s_worst:g} bp" + (f": ~{err:.0f}% in size if uncorrected" if err else "")
                              + "): the gel ran with a smile or tilt. Sizes were corrected lane by lane by interpolating "
                              "the ladder rows across the gel; lanes far from a ladder still carry part of it.",
                              [g.name], {"max_row_difference_px": _r(spread, 2), "lanes": lanes,
                                         "uncorrected_error_pct": _r(err, 1)}))
        return out

    def _store_ladder(self, g, fit):
        rows = []
        for e in fit["lanes"].values():
            if not e["ok"]:
                continue
            k = e["lane"]
            for j, (r, s, lab) in enumerate(zip(e["rows"], e["sizes"], e["labels"])):
                rows.append({"lane": k, "band": lab, "size_bp": s, "row": r, "loo_error_pct": e["loo_pct"][j],
                             "loglinear_error_pct": e["loglinear"]["resid_pct"][j]})
            prov = {"tool": "gel_ladder", "ladder": fit["ladder"]["id"], "method": fit["method"], "lane": k}
            pre = f"gel/{g.name}/ladder/lane{k}"
            self.store.number(f"{pre}/n_matched", len(e["rows"]), "", f"{g.name}: ladder bands matched in lane {k}",
                              prov)
            self.store.number(f"{pre}/n_expected", e["match"]["n_expected"], "",
                              f"{g.name}: ladder bands expected ({fit['ladder']['product']})", prov)
            if e["rms_pct"] is not None:
                self.store.number(f"{pre}/rms_pct", e["rms_pct"], "%",
                                  f"{g.name}: ladder lane {k} leave-one-out size error, RMS", prov)
                self.store.number(f"{pre}/max_abs_pct", e["max_abs_pct"], "%",
                                  f"{g.name}: ladder lane {k} leave-one-out size error, largest", prov)
            self.store.number(f"{pre}/loglinear_r2", e["loglinear"]["r2"], "",
                              f"{g.name}: ladder lane {k} global log-linear fit R^2", prov)
        if rows:
            self.store.table(f"gel/{g.name}/ladder", pd.DataFrame(rows),
                             f"{g.name}: ladder bands (row, size, leave-one-out and log-linear errors)",
                             {"tool": "gel_ladder", "ladder": fit["ladder"]["id"], "method": fit["method"]})
        if fit.get("smile"):
            self.store.number(f"gel/{g.name}/ladder/smile_px", fit["smile"]["max_row_difference_px"], "px",
                              f"{g.name}: largest row difference of one ladder band between ladder lanes",
                              {"tool": "gel_ladder"})

    def _ladder_result(self, g):
        fit = self.ladders[g.name]
        out = {"gel": g.name, "ladder": fit["ladder"]["product"], "vendor": fit["ladder"]["vendor"],
               "resolved_as": fit["how"], "method": fit["method"], "lanes": []}
        for e in fit["lanes"].values():
            m = e["match"] or {}
            row = {"lane": e["lane"], "recognised": e["ok"], "peaks_in_lane": e["peaks"],
                   "matched": len(m.get("pairs") or []), "expected": m.get("n_expected"),
                   "not_seen_bp": m.get("unmatched_bp"), "extra_peaks_rows": m.get("extra_rows")}
            if e["ok"]:
                row.update(loo_rms_pct=_r(e["rms_pct"], 2), loo_max_pct=_r(e["max_abs_pct"], 2),
                           loglinear_r2=_r(e["loglinear"]["r2"], 4),
                           range_bp=[min(e["sizes"]), max(e["sizes"])],
                           bands=[{"bp": lab, "row": _r(r, 1), "loo_pct": _r(lo, 2)}
                                  for lab, r, lo in zip(e["labels"], e["rows"], e["loo_pct"])],
                           ids={"rms_pct": f"gel/{g.name}/ladder/lane{e['lane']}/rms_pct",
                                "n_matched": f"gel/{g.name}/ladder/lane{e['lane']}/n_matched"})
            out["lanes"].append(row)
        if fit.get("smile"):
            out["smile"] = {k: v for k, v in fit["smile"].items() if k != "per_size_px"}
        if fit.get("candidates"):
            cand = [{"id": c["id"], "label": c["label"], "top_band_bp": c["top_band_bp"], "ladder": c["ladder"],
                     "bands": {str(k): [{"bp": lab, "row": _r(r, 1)} for lab, r in zip(e["labels"], e["rows"])]
                               for k, e in c["lanes"].items()}} for c in fit["candidates"]]
            if fit.get("ambiguous", True):
                out["ambiguous"] = {
                    "note": "no single size: bands are sized under each reading and genotypes called only where all "
                            "agree; settle it with top_band_bp or the ladder's name",
                    "candidates": cand}
            if fit.get("withheld"):
                out["unsourced"] = {
                    "note": "no single size: the ladder is not recorded in the data folder"
                            + (" and is not named" if fit["withheld"] == "not named" else "")
                            + "; bands are sized under each candidate reading (size_bp_candidate_<id>) and genotypes "
                              "called only where all agree. Give the ladder as recorded, or with ladder_source.",
                    "candidates": cand}
        if fit.get("withheld"):
            out["sizes_withheld"] = fit["withheld"]
        return out

    def lane_fit(self, g, ln, lanes=None):
        """The fit for one lane: its own ladder, the interpolation between ladder lanes, or the nearest ladder.
        lanes: the ladder lanes of one candidate reading of an ambiguous ladder (default the fit's own)."""
        fit = self.ladders.get(g.name)
        if fit is None or not fit["ok"]:
            return None, None
        good = sorted([e for e in (lanes or fit["lanes"]).values() if e["ok"]], key=lambda e: e["center"])
        x = ln["center"]
        own = next((e for e in good if e["lane"] == ln["lane"]), None)
        if own is not None:
            return LaneFit(own["rows"], own["sizes"], fit["method"], own["loo_pct"]), f"ladder lane {own['lane']}"
        if len(good) >= 2:
            common = set(good[0]["sizes"])
            for e in good[1:]:
                common &= set(e["sizes"])
            if len(common) >= 4:
                left = [e for e in good if e["center"] <= x]
                right = [e for e in good if e["center"] > x]
                if left and right:
                    a, b = left[-1], right[0]
                    t = (x - a["center"]) / max(b["center"] - a["center"], 1e-9)
                    how = f"interpolated between ladder lanes {a['lane']} and {b['lane']}"
                else:
                    a = b = (left[-1] if left else right[0])
                    t = 0.0
                    how = f"nearest ladder lane {a['lane']} (outside the ladder lanes)"
                sizes = sorted(common, reverse=True)
                rws = [(1 - t) * a["rows"][a["sizes"].index(s)] + t * b["rows"][b["sizes"].index(s)] for s in sizes]
                loo = [np.nanmean([a["loo_pct"][a["sizes"].index(s)], b["loo_pct"][b["sizes"].index(s)]])
                       if np.isfinite([a["loo_pct"][a["sizes"].index(s)], b["loo_pct"][b["sizes"].index(s)]]).any()
                       else np.nan for s in sizes]
                return LaneFit(rws, sizes, fit["method"], loo), how
        e = min(good, key=lambda e: abs(e["center"] - x))
        return LaneFit(e["rows"], e["sizes"], fit["method"], e["loo_pct"]), f"ladder lane {e['lane']}"

    # -------------------------------------------------------------- bands
    def detect_bands(self, gel, lanes=None, min_snr=SNR_MIN, rows=None, primer_dimer_max_bp=PRIMER_DIMER_BP):
        g = self.gel(gel)
        if not g.lanes:
            raise GelError(f"detect lanes on {g.name} first (gel_detect_lanes)")
        h = g.shape[0]
        r0, r1 = (int(rows[0]), int(rows[1])) if rows else (0, h)
        r0, r1 = max(0, r0), min(h, r1)
        roles = self.roles.get(g.name, {})
        want = {int(k) for k in lanes} if lanes else None
        use = [ln for ln in g.lanes if roles.get(ln["lane"]) != "ladder" and ln["lane"] not in g.excluded
               and (want is None or ln["lane"] in want)]
        if not use:
            raise GelError(f"{g.name}: no sample lanes to search (all are ladders or excluded)")
        min_snr = float(min_snr or SNR_MIN)
        # the typical band width at each row: from the ladder bands when a ladder is fitted (bands broaden down the
        # gel), else from a first pass over the lanes; the baseline's opening is 5 band widths, so background swells
        # broader than that go into the baseline
        tw = self._typical_fwhm(g)
        if tw is None:
            first = []
            for ln in use:
                seg = self._profile(g, ln)[r0:r1]
                d = ndi.gaussian_filter1d(seg, 1.0) - _baseline(seg, max(15, (r1 - r0) // 10))
                noise = _noise(seg) or 1e-12
                first += _peaks(d, noise, min_snr * noise, r0)
            if first:
                strong = sorted(first, key=lambda p: -p["prom"])[:max(3, len(first) // 3)]
                w0 = float(np.median([p["fwhm"] for p in strong]))
            else:
                w0 = 6.0
            tw = (lambda row, w0=w0: w0)
        typical = float(np.median([tw(r) for r in np.linspace(r0, r1 - 1, 9)]))
        base_size = max(15, int(round(5 * typical)))
        raw = OrderedDict()
        for ln in use:
            seg = self._profile(g, ln)[r0:r1]
            base = _baseline(seg, base_size)
            d = ndi.gaussian_filter1d(seg, 1.0) - base
            # pixel noise from second differences, or the baseline-subtracted profile's own spread (half its MAD)
            # when that is larger: JPEG block edges and background ripple are smooth over rows, so second
            # differences miss them
            mad = 1.4826 * float(np.median(np.abs(d - np.median(d))))
            noise = max(_noise(seg), 0.5 * mad) or 1e-12
            raw[ln["lane"]] = {"d": d, "noise": noise, "pk": _peaks(d, noise, min_snr * noise, r0), "base": base}
        allp = [p for v in raw.values() for p in v["pk"]]
        # wells: a peak at the same row near the top in most lanes, above the ladder's top band
        fit = self.ladders.get(g.name)
        lad_top = min((min(e["rows"]) for e in (fit or {}).get("lanes", {}).values() if e["ok"]), default=None)
        limit = lad_top - 2 if lad_top is not None else r0 + 0.2 * (r1 - r0)
        tops = [p["row"] for v in raw.values() for p in v["pk"] if p["row"] < limit]
        wells = []
        if tops:
            tops = np.sort(tops)
            for t in tops:
                n_l = sum(1 for v in raw.values() if any(abs(p["row"] - t) <= 3 for p in v["pk"]))
                if n_l >= max(2, 0.6 * len(raw)) and not any(abs(t - w_) <= 3 for w_ in wells):
                    wells.append(float(t))
        self.wells[g.name] = wells
        # the reference for 'too weak to be a band': the typical lane's strongest band (the median over lanes of each
        # lane's strongest peak that is not a well, so one saturated or overloaded band does not hide faint lanes)
        per_lane = [max((p["prom"] for p in v["pk"] if not any(abs(p["row"] - w_) <= 3 for w_ in wells)), default=0.0)
                    for v in raw.values()]
        per_lane = [x for x in per_lane if x > 0]
        top = float(np.median(per_lane)) if per_lane else 0.0
        res = OrderedDict()
        for k, v in raw.items():
            ln = g.lane(k)
            ncol = ln["x1"] - ln["x0"]
            d = v["d"]
            bands = []
            for p in v["pk"]:
                if p["prom"] < MIN_REL_PROM * top:
                    continue
                if any(abs(p["row"] - w_) <= 3 for w_ in wells):
                    continue
                t_here = tw(p["row"])
                ratio = p["fwhm"] / max(t_here, 1e-9)
                if ratio > MAX_REL_FWHM:
                    continue                        # a smear or a background swell, not a band
                parts = _split_doublet(d, p, t_here) if ratio > DOUBLET_FWHM_RATIO else None
                if parts:
                    for row, area, fw in parts:
                        bands.append({"row": r0 + row, "fwhm": fw, "area": area * ncol, "snr": p["snr"],
                                      "height": p["height"], "flags": ["doublet"]})
                elif ratio > BROAD_MAX and not (p["prom"] >= 0.5 * top and p["snr"] >= 4 * min_snr):
                    continue                        # too broad for one band and not two: a swell (a strong product
                                                    # broadened by overloading stays, flagged broad)
                elif ratio > DOUBLET_FWHM_RATIO and (p["prom"] < 2 * MIN_REL_PROM * top or p["snr"] < 2 * min_snr):
                    continue                        # a broad bump must be clearly stronger to count (swells, JPEG)
                else:
                    hw = max(1, int(np.ceil(p["fwhm"])))
                    a, z = max(0, p["p"] - hw), min(len(d), p["p"] + hw + 1)
                    area = float(np.clip(d[a:z], 0, None).sum() * ncol)
                    fl = ["broad"] if ratio > DOUBLET_FWHM_RATIO else []
                    bands.append({"row": p["row"], "fwhm": p["fwhm"], "area": area, "snr": p["snr"],
                                  "height": p["height"], "flags": fl})
            for b in bands:
                hw = max(1, int(np.ceil(b["fwhm"] / 2)))
                rr = int(round(b["row"]))
                box = g.signal[max(0, rr - hw):min(h, rr + hw + 1), ln["x0"]:ln["x1"]]
                n_ceil = int(np.sum(box >= g.ceiling))
                n_max = int(np.sum(box >= g.max_signal))
                clipped = max(n_ceil, n_max if n_max >= MIN_FLAT_PX else 0)
                b["saturated_pct"] = 100.0 * clipped / max(box.size, 1)
                if b["saturated_pct"] > SATURATED_PCT:
                    b["flags"].append("saturated")
            bands.sort(key=lambda b: b["row"])
            for j, b in enumerate(bands, 1):
                b["band"] = j
            res[k] = {"lane": k, "bands": bands, "noise": v["noise"], "x0": ln["x0"], "x1": ln["x1"]}
        self.bands[g.name] = {"params": {"min_snr": min_snr, "rows": [r0, r1], "lanes": sorted(want) if want else None,
                                         "primer_dimer_max_bp": primer_dimer_max_bp, "typical_fwhm": typical,
                                         "wells": wells},
                              "lanes": res, "profiles": {k: v["d"] for k, v in raw.items()}}
        self._size_all(g)
        self._store_profiles(g, use, r0, r1)
        self._record("detect_bands", gel=g.name, lanes=[int(k) for k in lanes] if lanes else None, min_snr=min_snr,
                     rows=rows, primer_dimer_max_bp=primer_dimer_max_bp, _wells=wells, _typical_fwhm=typical)
        self._overlay(g)
        return self._bands_result(g)

    def _size_all(self, g):
        """Size every band of a gel from its lane's fit; flag primer dimers, out-of-range bands, saturation, faint
        lanes and a smile left after correction; store the numbers."""
        bs = self.bands.get(g.name)
        if not bs:
            return
        pd_max = bs["params"].get("primer_dimer_max_bp")
        pd_max = float(pd_max) if pd_max else 0.0
        fitted = self.ladders.get(g.name, {}).get("ok")
        for code in ("gel.saturated_band", "gel.out_of_range_band", "gel.primer_dimer_excluded"):
            self._drop_gel(code, g.name)
        for aid in [a for a in self.store.items if a.startswith(f"gel/{g.name}/lane")
                    and "/band" in a]:
            self.store.items.pop(aid)
        pd_lanes, oor, sat = [], [], []
        cands = self.ladders.get(g.name, {}).get("candidates") if fitted else None
        why = ("ladder_ambiguous", "ladder ambiguous") if self.ladders.get(g.name, {}).get("ambiguous", True) \
            else ("ladder_unsourced", "ladder not recorded")
        for k, lv in bs["lanes"].items():
            ln = g.lane(k)
            f, how = self.lane_fit(g, ln) if fitted else (None, None)
            lv["fit"] = how
            cfits = [(c["id"], self.lane_fit(g, ln, c["lanes"])[0]) for c in cands] if cands else None
            for b in lv["bands"]:
                b["flags"] = [x for x in b["flags"] if x in ("doublet", "broad", "saturated")]
                b.pop("size_candidates", None)
                if cfits:          # an ambiguous ladder: one size per candidate reading, no single size
                    sc = []
                    for cid, cf in cfits:
                        cs, cu, cst = cf.size(b["row"]) if cf is not None else (None, None, "not sized")
                        rng = [float(cf.sizes.min()), float(cf.sizes.max())] if cf is not None else None
                        sc.append({"candidate": cid, "size_bp": cs, "size_unc_bp": cu, "status": cst, "range": rng})
                    b.update(size_bp=None, size_unc_bp=None, status="ambiguous", range=None, size_candidates=sc)
                    b["flags"].append(why[0])
                    if all((c["status"] == "ok" and c["size_bp"] < pd_max)
                           or (c["status"] == "<min" and c["range"] and c["range"][0] <= pd_max * 1.001) for c in sc):
                        b["flags"].append("primer_dimer")
                    b["size_text"] = " or ".join(f"{_size_text(c)} ({c['candidate']})" for c in sc) \
                        + f" ({why[1]})"
                    if "primer_dimer" in b["flags"]:
                        pd_lanes.append(k)
                    if "saturated" in b["flags"]:
                        sat.append(f"{g.name}/lane{k}/band{b['band']}")
                    continue
                if f is None:
                    b.update(size_bp=None, size_unc_bp=None, status="not sized", range=None)
                else:
                    s, u, st = f.size(b["row"])
                    b.update(size_bp=s, size_unc_bp=u, status=st, range=[float(f.sizes.min()), float(f.sizes.max())])
                    if st != "ok":
                        b["flags"].append("out_of_range")
                    lo = float(f.sizes.min())
                    if (st == "ok" and s < pd_max) or (st == "<min" and lo <= pd_max * 1.001):
                        b["flags"].append("primer_dimer")
                b["size_text"] = _size_text(b)
                if "primer_dimer" in b["flags"]:
                    pd_lanes.append(k)
                elif "out_of_range" in b["flags"]:
                    oor.append(f"lane{k}: {b['size_text']}")
                if "saturated" in b["flags"]:
                    sat.append(f"{g.name}/lane{k}/band{b['band']}")
            tot = sum(b["area"] for b in lv["bands"] if "primer_dimer" not in b["flags"] and b["area"] > 0)
            for b in lv["bands"]:
                b["fraction"] = (b["area"] / tot if tot > 0 and "primer_dimer" not in b["flags"] else None)
            lv["signal"] = tot
        self._rel_signal(g)
        for s in sat:
            self._add(Finding("gel.saturated_band", "warn",
                              f"{s}: more than {SATURATED_PCT:g}% of the band's pixels are at the bit-depth ceiling: it is "
                              "sized, but its intensity (relative amount, het ratio) is a lower bound and is not "
                              "reported. Image with a shorter exposure for amounts.", [s], {}))
        if pd_lanes:
            self._add(Finding("gel.primer_dimer_excluded", "info",
                              f"{g.name}: bands below {pd_max:g} bp in lane(s) {sorted(set(pd_lanes))} were taken as "
                              "primer dimers and left out of the calls (set primer_dimer_max_bp if a real product is "
                              "that small).", [g.name], {"lanes": sorted(set(pd_lanes)), "max_bp": pd_max}))
        if oor:
            self._add(Finding("gel.out_of_range_band", "info",
                              f"{g.name}: bands outside the ladder's range are reported as >max / <min, not sized "
                              f"(extrapolation is unreliable): {', '.join(oor[:12])}.", [g.name], {"bands": oor}))
        self._residual_smile(g)
        self._store_bands(g)

    def _rel_signal(self, g):
        """Each lane's band signal relative to the median lane (no-template controls and empty lanes left out)."""
        bs = self.bands[g.name]
        sigs = [lv["signal"] for k, lv in bs["lanes"].items() if self._role(g, k) != "ntc" and lv["signal"] > 0]
        med = float(np.median(sigs)) if sigs else 0.0
        for lv in bs["lanes"].values():
            lv["signal_rel"] = lv["signal"] / med if med > 0 else None

    def _residual_smile(self, g):
        """The same product sized differently across the lanes in a smooth curve: a smile the ladder(s) did not
        correct (the ladder lanes sit at the edges, the middle lanes ran faster or slower)."""
        fit = self.ladders.get(g.name)
        if not fit or not fit["ok"]:
            return
        self._drop_gel("gel.smile_in_bands", g.name)
        pts = []
        for k, lv in self.bands[g.name]["lanes"].items():
            for b in lv["bands"]:
                if b["status"] == "ok" and "primer_dimer" not in b["flags"]:
                    pts.append((g.lane(k)["center"], np.log10(b["size_bp"]), k))
        if len(pts) < 4:
            return
        pts.sort(key=lambda t: t[1])
        fams, cur = [], [pts[0]]
        for p in pts[1:]:
            if p[1] - cur[-1][1] < np.log10(1.06):
                cur.append(p)
            else:
                fams.append(cur)
                cur = [p]
        fams.append(cur)
        worst = None
        for fam in fams:
            lanes = {p[2] for p in fam}
            if len(lanes) < 5 or len(lanes) < len(fam):
                continue
            x = np.array([p[0] for p in fam])
            y = np.array([p[1] for p in fam])
            q = np.polyfit(x, y, 2)
            fitv = np.polyval(q, x)
            ss = np.sum((y - y.mean()) ** 2)
            r2 = 1 - np.sum((y - fitv) ** 2) / ss if ss > 0 else 0
            amp = 100 * (10 ** (fitv.max() - fitv.min()) - 1)
            if amp > SMILE_MIN_PCT and r2 > 0.6 and (worst is None or amp > worst[0]):
                worst = (amp, 10 ** float(np.mean(y)), sorted(lanes), r2)
        if worst:
            self._add(Finding("gel.smile_in_bands", "warn",
                              f"{g.name}: one product (~{worst[1]:.0f} bp) is sized {worst[0]:.0f}% differently across "
                              f"lanes {worst[2]} in a smooth curve: a smile the ladder lane(s) did not correct. Sizes in "
                              "lanes far from a ladder carry up to that error; a ladder in the middle of the gel (or one "
                              "at each side) corrects it.", [g.name],
                              {"source": "bands", "amplitude_pct": _r(worst[0], 1), "size_bp": _r(worst[1], 0),
                               "lanes": worst[2], "r2": _r(worst[3], 3)}))

    def _store_bands(self, g):
        bs = self.bands[g.name]
        rows = []
        for k, lv in bs["lanes"].items():
            sid = f"gel/{g.name}/lane{k}"
            nb = 0
            for b in lv["bands"]:
                pid = f"{sid}/band{b['band']}"
                prov = {"tool": "gel_detect_bands", "row": _r(b["row"], 2), "fit": lv.get("fit")}
                if b["size_bp"] is not None:
                    self.store.number(f"{pid}/size_bp", b["size_bp"], "bp", f"{g.name} lane {k} band {b['band']}: size",
                                      prov)
                    self.store.number(f"{pid}/size_unc_bp", b["size_unc_bp"], "bp",
                                      f"{g.name} lane {k} band {b['band']}: size uncertainty (from the ladder fit)", prov)
                for c in b.get("size_candidates") or []:
                    if c["size_bp"] is not None and c["status"] == "ok":
                        self.store.number(f"{pid}/size_bp_candidate_{c['candidate']}", c["size_bp"], "bp",
                                          f"{g.name} lane {k} band {b['band']}: size if the ladder is read as "
                                          f"candidate {c['candidate']} (the ladder is ambiguous)",
                                          {**prov, "candidate": c["candidate"]})
                self.store.text(f"{pid}/size", b["size_text"], f"{g.name} lane {k} band {b['band']}: size", prov)
                if "saturated" not in b["flags"]:
                    self.store.number(f"{pid}/intensity", b["area"], "a.u.",
                                      f"{g.name} lane {k} band {b['band']}: background-subtracted intensity", prov)
                    if b.get("fraction") is not None:
                        self.store.number(f"{pid}/fraction", b["fraction"], "",
                                          f"{g.name} lane {k} band {b['band']}: share of the lane's band signal", prov)
                if "primer_dimer" not in b["flags"]:
                    nb += 1
                rows.append({"gel": g.name, "lane": k, "label": g.labels.get(k), "band": b["band"],
                             "row": _r(b["row"], 2), "size_bp": _r(b["size_bp"], 1), "size_unc_bp": _r(b["size_unc_bp"], 1),
                             "size": b["size_text"], "intensity": None if "saturated" in b["flags"] else _r(b["area"], 1),
                             "fraction": _r(b.get("fraction"), 4), "snr": _r(b["snr"], 1),
                             "saturated_pct": _r(b["saturated_pct"], 2), "flags": ",".join(b["flags"]),
                             **{f"size_bp_{c['candidate']}": _r(c["size_bp"], 1) if c["status"] == "ok" else None
                                for c in b.get("size_candidates") or []}})
            self.store.number(f"{sid}/n_bands", nb, "", f"{g.name} lane {k}: bands (primer dimers left out)",
                              {"tool": "gel_detect_bands"})
            if lv.get("signal_rel") is not None:
                self.store.number(f"{sid}/signal_rel", lv["signal_rel"], "",
                                  f"{g.name} lane {k}: band signal relative to the median lane", {"tool": "gel_detect_bands"})
        extra = sorted({c for r in rows for c in r if c.startswith("size_bp_")})
        df = pd.DataFrame(rows, columns=["gel", "lane", "label", "band", "row", "size_bp", "size_unc_bp", "size",
                                         "intensity", "fraction", "snr", "saturated_pct", "flags"] + extra)
        self.store.table(f"gel/{g.name}/bands", df, f"{g.name}: bands (rows, sizes, intensities)",
                         {"tool": "gel_detect_bands"})

    def _store_profiles(self, g, use, r0, r1):
        prof = {"row": np.arange(r0, r1)}
        for ln in g.lanes:
            prof[f"lane{ln['lane']}"] = self._profile(g, ln)[r0:r1]
        self.store.table(f"gel/{g.name}/profiles", pd.DataFrame(prof),
                         f"{g.name}: lane row profiles (mean over each lane's columns; raw signal)", {"tool": "gel_detect_bands"})

    def _bands_result(self, g):
        bs = self.bands[g.name]
        return {"gel": g.name, "sized": bool(self.ladders.get(g.name, {}).get("ok")),
                "wells_rows": [_r(w, 1) for w in bs["params"]["wells"]],
                "lanes": [{"lane": k, "label": g.labels.get(k), "fit": lv.get("fit"),
                           "signal_rel": _r(lv.get("signal_rel"), 3),
                           "bands": [{"band": b["band"], "size": b["size_text"],
                                      "size_unc_bp": _r(b["size_unc_bp"], 0), "row": _r(b["row"], 1),
                                      "fraction": _r(b.get("fraction"), 3), "snr": _r(b["snr"], 1),
                                      **({"flags": b["flags"]} if b["flags"] else {})} for b in lv["bands"]],
                           "ids": f"gel/{g.name}/lane{k}/band<j>/size_bp"} for k, lv in bs["lanes"].items()]}

    # ------------------------------------------------------------ genotype
    def genotype(self, gel, alleles, calls=None, tolerance_pct=TOL_PCT, controls=None, lanes=None,
                 overrides=None, primer_set=None):
        g = self.gel(gel)
        if g.name not in self.bands:
            raise GelError(f"detect bands on {g.name} first (gel_detect_bands)")
        if not self.ladders.get(g.name, {}).get("ok"):
            raise GelError(f"{g.name} has no recognised ladder: bands are not sized, so no genotype can be called "
                           "(gel_ladder with the ladder lane and product first)")
        lw = "ladder ambiguous" if self.ladders[g.name].get("ambiguous", True) else "ladder not recorded"
        al = OrderedDict()
        for name, sizes in (alleles or {}).items():
            vals = [float(s) for s in _as_list(sizes)]
            if not vals:
                raise GelError(f"allele {name!r} has no expected band size")
            al[str(name)] = vals
        if not al:
            raise GelError("give the expected band sizes per allele, e.g. alleles={\"WT\": [300], \"KO\": [450]}")
        tol = float(tolerance_pct if tolerance_pct is not None else TOL_PCT) / 100
        names = list(al)
        if calls:
            callmap = OrderedDict((str(c), frozenset(str(a) for a in _as_list(v))) for c, v in calls.items())
            bad = [a for v in callmap.values() for a in v if a not in al]
            if bad:
                raise GelError(f"calls name alleles {bad} that are not in alleles {names}")
        elif len(names) == 1:
            callmap = OrderedDict([(names[0], frozenset(names))])
        elif len(names) == 2:
            callmap = OrderedDict([(names[0], frozenset([names[0]])), ("het", frozenset(names)),
                                   (names[1], frozenset([names[1]]))])
        else:
            callmap = OrderedDict((n, frozenset([n])) for n in names)
            for i, a in enumerate(names):
                for b in names[i + 1:]:
                    callmap[f"{a}/{b}"] = frozenset([a, b])
        ctrl = self._controls(g, controls, callmap)
        self._rel_signal(g)                 # the controls are known now: no-template lanes leave the median
        tag = clean_id_part(primer_set) if primer_set else None
        for code in ("gel.ntc_band", "gel.positive_control_wrong", "gel.unexpected_band", "gel.faint_lane",
                     "gel.unequal_het", "gel.alleles_too_close", "gel.allele_outside_ladder", "gel.no_internal_control"):
            self._drop_gel(code, g.name)
        flat = [(a, s) for a, ss in al.items() for s in ss]
        close = [(a1, s1, a2, s2) for i, (a1, s1) in enumerate(flat) for a2, s2 in flat[i + 1:]
                 if a1 != a2 and abs(s1 / s2 - 1) <= 2 * tol]
        if close:
            a1, s1, a2, s2 = close[0]
            self._add(Finding("gel.alleles_too_close", "warn",
                              f"{g.name}: the expected bands of {a1} ({s1:g} bp) and {a2} ({s2:g} bp) are within twice "
                              f"the {100 * tol:g}% matching tolerance of each other: a band between them cannot be told "
                              "apart reliably. Use a narrower tolerance, a better-resolving gel, or primers with more "
                              "different products.", [g.name], {"pairs": [list(c) for c in close]}))
        fit = self.ladders[g.name]
        lo = min(min(e["sizes"]) for e in fit["lanes"].values() if e["ok"])
        hi = max(max(e["sizes"]) for e in fit["lanes"].values() if e["ok"])
        outside = [(a, s) for a, s in flat if not lo <= s <= hi]
        if outside:
            self._add(Finding("gel.allele_outside_ladder", "warn",
                              f"{g.name}: expected band(s) {', '.join(f'{a} {s:g} bp' for a, s in outside)} lie outside "
                              f"the ladder's range ({lo:g}-{hi:g} bp): they cannot be sized, so those alleles cannot be "
                              "called by size. Use a ladder that covers them.", [g.name], {"bands": outside}))
        if any(len(v) == 0 for v in callmap.values()):
            self._add(Finding("gel.no_internal_control", "info",
                              f"{g.name}: a call is defined by the absence of bands, so a failed PCR looks like that "
                              "call; an internal control band would tell them apart.", [g.name], {}))
        overrides = {int(k): str(v) for k, v in (overrides or {}).items()}
        bs = self.bands[g.name]
        want = {int(k) for k in lanes} if lanes else None
        out = OrderedDict()
        for ln in g.lanes:
            k = ln["lane"]
            role = self._role(g, k)
            if role == "ladder" or (want is not None and k not in want):
                continue
            if k in g.excluded:
                out[k] = {"lane": k, "call": None, "auto_call": None, "status": f"excluded: {g.excluded[k]}",
                          "bands": [], "alleles": [], "unexpected": [], "role": role, "flags": [], "het_molar_ratio": None,
                          "signal_rel": None}
                continue
            lv = bs["lanes"].get(k)
            if lv is None:
                continue
            usable = [b for b in lv["bands"] if "primer_dimer" not in b["flags"]]
            cand_ids = [c["candidate"] for c in (usable[0].get("size_candidates") or [])] if usable else []
            if cand_ids:
                # an ambiguous ladder: a call under each candidate reading; one call only if they all agree
                per = {}
                for i, cid in enumerate(cand_ids):
                    view = [{**b, "size_bp": b["size_candidates"][i]["size_bp"],
                             "status": b["size_candidates"][i]["status"],
                             "size_text": _size_text(b["size_candidates"][i])} for b in usable]
                    per[cid] = self._lane_call(view, al, callmap, tol)
                calls_c = {cid: v[0] for cid, v in per.items()}
                call, matched, unexpected, present = per[cand_ids[0]]
                unexpected = [b for b in usable if b["band"] in {u["band"] for u in unexpected}]   # every reading's sizes
                agree = len(set(calls_c.values())) == 1
                if not agree:
                    call, matched, present = f"withheld ({lw})", {}, frozenset()
            else:
                calls_c, agree = None, True
                call, matched, unexpected, present = self._lane_call(usable, al, callmap, tol)
            info = {"lane": k, "role": role, "auto_call": call, "call": call, "status": "ok",
                    "bands": [b["size_text"] for b in usable], "alleles": sorted(present),
                    "unexpected": [b["size_text"] for b in unexpected] if agree else [],
                    "signal_rel": lv.get("signal_rel"), "het_molar_ratio": None, "flags": []}
            if calls_c:
                info["candidate_calls"] = calls_c
                info["flags"].append(f"{lw}: " + ("same call under every reading" if agree else
                                                             "the readings give different calls"))
                if not agree:
                    info["status"] = (("withheld: the ladder is ambiguous" if lw == "ladder ambiguous" else
                                       "withheld: the ladder is not recorded") + " and its readings give different calls ("
                                      + ", ".join(f"{c}: {v}" for c, v in calls_c.items()) + ")")
            # het: the molar ratio of the two alleles' bands (intensity / size)
            if len(present) == 2 and not calls_c:
                a1, a2 = [a for a in names if a in present][:2]
                q = []
                for a in (a1, a2):
                    bb = [b for _, b in matched[a]]
                    if any("saturated" in b["flags"] for b in bb):
                        q = None
                        break
                    q.append(sum(b["area"] / b["size_bp"] for b in bb))
                if q and q[1] > 0:
                    info["het_molar_ratio"] = q[0] / q[1]
                    info["het_ratio_of"] = f"{a1}/{a2}"
            out[k] = info
        # faint and empty sample lanes (failed PCR); no-template controls are meant to be empty
        sig = [v["signal_rel"] for v in out.values() if v.get("signal_rel") and v["role"] not in ("ntc",)]
        for k, v in out.items():
            if v["call"] is None or v["role"] == "ntc":
                continue
            if not v["bands"]:
                v["flags"].append("no amplification")
            elif v.get("signal_rel") is not None and v["signal_rel"] < FAINT_FRAC and len(sig) >= 3:
                v["flags"].append("faint")
        # controls
        ntc_bad, pos_bad = [], []
        for k, exp in ctrl.items():
            v = out.get(k)
            if v is None or v["call"] is None:
                continue
            if exp == "NTC":
                v["role"] = "ntc"
                if v["bands"]:
                    ntc_bad.append((k, v["bands"]))
                    v["flags"].append("contaminated")
            else:
                v["role"] = "positive control"
                v["expected"] = exp
                if v["call"] != exp and not v["status"].startswith("withheld"):
                    pos_bad.append((k, exp, v["call"]))
                    v["flags"].append("wrong genotype")
        for k, v in out.items():
            if v["call"] is not None and v["role"] == "ntc" and k not in ctrl:
                if v["bands"]:
                    ntc_bad.append((k, v["bands"]))
                    v["flags"].append("contaminated")
        unreliable = []
        if ntc_bad:
            unreliable.append("band in the no-template control")
            self._add(Finding("gel.ntc_band", "block",
                              f"{g.name}: the no-template control has a band ("
                              + "; ".join(f"lane {k}: {', '.join(bb)}" for k, bb in ntc_bad)
                              + "): the PCR was contaminated, so every genotype call on this gel is unreliable. Do not "
                              "report these genotypes; repeat the PCR with fresh reagents.",
                              [g.name] + [f"{g.name}/lane{k}" for k, _ in ntc_bad],
                              {"lanes": [k for k, _ in ntc_bad], "bands": {str(k): bb for k, bb in ntc_bad}}))
        if pos_bad:
            unreliable.append("positive control with the wrong genotype")
            self._add(Finding("gel.positive_control_wrong", "block",
                              f"{g.name}: positive control(s) "
                              + "; ".join(f"lane {k} expected {e}, called {c}" for k, e, c in pos_bad)
                              + ": the PCR or the lane order is wrong, so the calls on this gel are unreliable. Check "
                              "the loading order and repeat.", [g.name] + [f"{g.name}/lane{k}" for k, _, _ in pos_bad],
                              {"controls": [{"lane": k, "expected": e, "called": c} for k, e, c in pos_bad]}))
        faint = [k for k, v in out.items() if "faint" in v["flags"] or "no amplification" in v["flags"]]
        if faint:
            self._add(Finding("gel.faint_lane", "warn",
                              f"{g.name}: lane(s) {faint} have no amplification or much weaker bands than the others "
                              f"(< {FAINT_FRAC:.0%} of the median lane): failed or weak PCR. No genotype from "
                              "an empty lane; a call from a faint lane is low confidence. Repeat those samples.",
                              [f"{g.name}/lane{k}" for k in faint],
                              {"lanes": faint, "signal_rel": {str(k): _r(out[k].get("signal_rel"), 3) for k in faint}}))
        unexp = [(k, v["unexpected"]) for k, v in out.items() if v["unexpected"] and v["role"] != "ntc"]
        if unexp:
            self._add(Finding("gel.unexpected_band", "warn",
                              f"{g.name}: band(s) matching no expected allele (tolerance {100 * tol:g}%): "
                              + "; ".join(f"lane {k}: {', '.join(u)}" for k, u in unexp)
                              + ". Those lanes are called 'unexpected' (non-specific product, a different allele, or a "
                              "mix-up); check the expected sizes and the primers.",
                              [f"{g.name}/lane{k}" for k, _ in unexp],
                              {"lanes": [k for k, _ in unexp], "expected": {a: s for a, s in al.items()}}))
        uneq = [(k, v["het_molar_ratio"]) for k, v in out.items() if v.get("het_molar_ratio") is not None
                and not 1 / UNEQUAL_HET <= v["het_molar_ratio"] <= UNEQUAL_HET]
        if uneq:
            self._add(Finding("gel.unequal_het", "info",
                              f"{g.name}: het lane(s) with very unequal allele bands (molar ratio "
                              + ", ".join(f"lane {k}: {r:.2f}" for k, r in uneq)
                              + "): preferential amplification of the shorter product, a mosaic or a mixed sample. The "
                              "call stands; note it" + ("" if g.quantitative else " (8-bit/JPEG: the ratio is approximate)")
                              + ".", [f"{g.name}/lane{k}" for k, _ in uneq], {"ratios": {str(k): _r(r, 3) for k, r in uneq}}))
        for k, v in out.items():
            if v["call"] is None:
                continue
            if unreliable and v["role"] not in ("ntc", "positive control"):
                v["status"] = "unreliable: " + " and ".join(unreliable)
            elif v["status"].startswith("withheld"):
                pass
            elif "faint" in v["flags"]:
                v["status"] = "low confidence: faint lane"
            elif "no amplification" in v["flags"]:
                v["status"] = "failed PCR: no amplification"
            if k in overrides:
                v["call"] = overrides[k]
                v["status"] = f"corrected in review (automated call: {v['auto_call']})"
        self.calls[g.name] = {"alleles": {a: s for a, s in al.items()}, "calls": {c: sorted(v) for c, v in callmap.items()},
                              "tolerance_pct": 100 * tol, "controls": {str(k): v for k, v in ctrl.items()},
                              "lanes": out, "unreliable": unreliable, "primer_set": tag}
        self._store_calls(g)
        self._record("genotype", gel=g.name, alleles={a: s for a, s in al.items()},
                     calls={c: sorted(v) for c, v in callmap.items()} if calls else None,
                     tolerance_pct=100 * tol, controls=controls, lanes=[int(k) for k in lanes] if lanes else None,
                     overrides={str(k): v for k, v in overrides.items()} or None, primer_set=primer_set)
        self._overlay(g)
        self._genotype_figure(g)
        return self._calls_result(g)

    @staticmethod
    def _lane_call(usable, al, callmap, tol):
        """(call, matched {allele: [(expected, band)]}, unexpected bands, alleles present) for one lane's bands."""
        matched, unexpected = {}, []
        for b in usable:
            hit = None
            if b["status"] == "ok":
                best = None
                for a, ss in al.items():
                    j = _match(b["size_bp"], ss, tol)
                    if j is not None:
                        rel = abs(b["size_bp"] / ss[j] - 1)
                        if best is None or rel < best[0]:
                            best = (rel, a, ss[j])
                hit = best
            if hit is None:
                unexpected.append(b)
            else:
                matched.setdefault(hit[1], []).append((hit[2], b))
        present = frozenset(a for a, ss in al.items()
                            if all(any(abs(s / e - 1) < 1e-9 for e, _ in matched.get(a, [])) for s in ss))
        if not usable:
            empty = next((c for c, v in callmap.items() if len(v) == 0), None)
            call = empty or "no amplification"
        elif unexpected:
            call = "unexpected"
        else:
            call = next((c for c, v in callmap.items() if v == present), "unexpected")
        return call, matched, unexpected, present

    def _controls(self, g, controls, callmap):
        """{lane: 'NTC' or the expected call} from {lane: expected} or {expected: [lanes]}."""
        out = {}
        for key, val in (controls or {}).items():
            if str(key).strip().lstrip("lane").isdigit() and not isinstance(val, (list, tuple)):
                k = int(str(key).strip().lstrip("lane"))
                out[k] = str(val)
            else:
                for k in _as_list(val):
                    out[int(str(k).lstrip("lane"))] = str(key)
        clean = {}
        nums = {ln["lane"] for ln in g.lanes}
        for k, v in out.items():
            if k not in nums:
                raise GelError(f"control lane {k} is not a lane of {g.name} ({sorted(nums)})")
            if NTC_RE.search(v) or v.upper() == "NTC":
                clean[k] = "NTC"
                self.roles.setdefault(g.name, {})[k] = "ntc"
            else:
                if v not in callmap:
                    raise GelError(f"control lane {k}: {v!r} is not one of the calls {list(callmap)} (or 'NTC')")
                clean[k] = v
                self.roles.setdefault(g.name, {})[k] = "control"
        return clean

    def _store_calls(self, g):
        c = self.calls[g.name]
        rows = []
        counts = {}
        label_calls = {}
        for k, v in c["lanes"].items():
            sid = f"gel/{g.name}/lane{k}"
            prov = {"tool": "gel_genotype", "tolerance_pct": c["tolerance_pct"], "alleles": c["alleles"]}
            if v["call"] is not None:
                self.store.text(f"{sid}/genotype", v["call"], f"{g.name} lane {k}: genotype call", prov)
                self.store.text(f"{sid}/genotype_status", v["status"], f"{g.name} lane {k}: call status", prov)
                if v["role"] == "sample" and (v["status"] == "ok" or v["status"].startswith("corrected")):
                    counts[v["call"]] = counts.get(v["call"], 0) + 1
                lab = g.labels.get(k)
                if lab and v["role"] == "sample":
                    label_calls.setdefault(lab, []).append(v)
            if v.get("het_molar_ratio") is not None:
                self.store.number(f"{sid}/het_molar_ratio", v["het_molar_ratio"], "",
                                  f"{g.name} lane {k}: het allele molar ratio ({v.get('het_ratio_of')})", prov)
            rows.append({"gel": g.name, "lane": k, "label": g.labels.get(k), "role": v["role"],
                         "genotype": v["call"], "auto_call": v["auto_call"], "status": v["status"],
                         "bands": "; ".join(v["bands"]), "alleles": "+".join(v["alleles"]),
                         "unexpected": "; ".join(v["unexpected"]), "het_molar_ratio": _r(v.get("het_molar_ratio"), 3),
                         "signal_rel": _r(v.get("signal_rel"), 3), "expected": v.get("expected"),
                         "flags": ",".join(v.get("flags") or [])})
        for lab, vs in label_calls.items():
            if len(vs) == 1:
                self.store.text(f"gel/sample/{clean_id_part(lab)}/genotype", vs[0]["call"],
                                f"{lab}: genotype ({g.name} lane {vs[0]['lane']})", {"tool": "gel_genotype", "gel": g.name})
        for call in c["calls"]:
            self.store.number(f"gel/{g.name}/count/{clean_id_part(call)}", counts.get(call, 0), "",
                              f"{g.name}: sample lanes called {call} (reliable calls only)", {"tool": "gel_genotype"})
        self.store.table(f"gel/{g.name}/genotypes", pd.DataFrame(rows), f"{g.name}: genotype calls per lane",
                         {"tool": "gel_genotype", "tolerance_pct": c["tolerance_pct"]})

    def _calls_result(self, g):
        c = self.calls[g.name]
        return {"gel": g.name, "tolerance_pct": c["tolerance_pct"], "calls_defined": c["calls"],
                "unreliable": c["unreliable"] or None,
                "lanes": [{"lane": k, "label": g.labels.get(k), "role": v["role"], "call": v["call"], "status": v["status"],
                           "bands": v["bands"], **({"unexpected": v["unexpected"]} if v["unexpected"] else {}),
                           **({"het_molar_ratio": _r(v["het_molar_ratio"], 3)} if v.get("het_molar_ratio") else {}),
                           **({"flags": v["flags"]} if v.get("flags") else {}),
                           "id": f"gel/{g.name}/lane{k}/genotype"} for k, v in c["lanes"].items()],
                "counts": {call: f"gel/{g.name}/count/{clean_id_part(call)}" for call in c["calls"]}}

    # -------------------------------------------------------------- digest
    def digest(self, gel, expected, tolerance_pct=TOL_PCT, uncut_bp=None, lanes=None):
        g = self.gel(gel)
        if g.name not in self.bands:
            raise GelError(f"detect bands on {g.name} first (gel_detect_bands)")
        if not self.ladders.get(g.name, {}).get("ok"):
            raise GelError(f"{g.name} has no recognised ladder: call gel_ladder first")
        cands = self.ladders[g.name].get("candidates")
        if cands and not self.ladders[g.name].get("ambiguous", True):
            raise GelError(f"{g.name}: the ladder is not recorded in the data folder (candidates: "
                           + "; ".join(f"{c['id']}: {c['label']}" for c in cands) + "), so no fragment is sized: give "
                           "gel_ladder the ladder as recorded, or with ladder_source (where it comes from)")
        if cands:
            raise GelError(f"{g.name}: the ladder is ambiguous (" + "; ".join(f"{c['id']}: {c['label']}" for c in cands)
                           + "), so no fragment can be sized: give gel_ladder top_band_bp (the size of the top ladder "
                           "band seen) or the ladder's name first")
        tol = float(tolerance_pct if tolerance_pct is not None else TOL_PCT) / 100
        sample = [ln["lane"] for ln in g.lanes if self._role(g, ln["lane"]) != "ladder"]
        exp = {}
        for key, sizes in (expected or {}).items():
            vals = sorted((float(s) for s in _as_list(sizes)), reverse=True)
            if str(key) in ("*", "all"):
                for k in sample:
                    exp.setdefault(k, vals)
            else:
                exp[int(str(key).lstrip("lane"))] = vals
        if not exp:
            raise GelError("give the expected fragments per lane, e.g. expected={\"2\": [2686], \"3\": [1800, 886]}")
        if lanes:
            exp = {k: v for k, v in exp.items() if k in {int(x) for x in lanes}}
        unc = {}
        if isinstance(uncut_bp, dict):
            unc = {int(str(k).lstrip("lane")): float(v) for k, v in uncut_bp.items()}
        elif uncut_bp:
            unc = {k: float(uncut_bp) for k in exp}
        for code in ("gel.partial_digest", "gel.digest_missing_fragment"):
            self._drop_gel(code, g.name)
        self.findings = [f for f in self.findings if not (f.code == "gel.unexpected_band" and
                                                          f.evidence.get("source") == "digest" and
                                                          any(str(s).startswith(g.name) for s in f.samples))]
        out = OrderedDict()
        bs = self.bands[g.name]
        for k, sizes in exp.items():
            if k in g.excluded:
                out[k] = {"lane": k, "verdict": f"excluded: {g.excluded[k]}", "expected": sizes, "matched": [],
                          "missing": [], "extra": [], "partial": [], "not_checked": []}
                continue
            lv = bs["lanes"].get(k)
            if lv is None:
                raise GelError(f"{g.name}: lane {k} has no bands searched (a ladder or not in gel_detect_bands' lanes)")
            fit = self.lane_fit(g, g.lane(k))[0]
            lo, hi = float(fit.sizes.min()), float(fit.sizes.max())
            obs = [b for b in lv["bands"]]
            total = unc.get(k) or sum(sizes)
            matched, missing, not_checked = [], [], []
            used = set()
            for s in sizes:
                if not lo <= s <= hi:
                    not_checked.append(s)
                    continue
                cands = [(abs(b["size_bp"] / s - 1), i) for i, b in enumerate(obs) if b["status"] == "ok"
                         and abs(b["size_bp"] / s - 1) <= tol]
                if cands:
                    _, i = min(cands)
                    matched.append((s, obs[i]["size_text"], i in used))
                    used.add(i)
                else:
                    missing.append(s)
            extra, partial = [], []
            for i, b in enumerate(obs):
                if i in used:
                    continue
                txt = b["size_text"]
                if b["status"] == "ok":
                    sums = [(sizes[a] + sizes[a + 1], f"{sizes[a]:g}+{sizes[a + 1]:g}") for a in range(len(sizes) - 1)]
                    pairs = [(sizes[a] + sizes[c], f"{sizes[a]:g}+{sizes[c]:g}") for a in range(len(sizes))
                             for c in range(a + 1, len(sizes))]
                    hit = next((lab for v, lab in sums + pairs if abs(b["size_bp"] / v - 1) <= tol), None)
                    if hit is None and len(sizes) > 1 and abs(b["size_bp"] / total - 1) <= tol:
                        hit = f"uncut/linear {total:g}"
                    if hit:
                        partial.append(f"{txt} (= {hit})")
                        continue
                if b["status"] == ">max" and len(sizes) > 1 and total > hi:
                    partial.append(f"{txt} (uncut or partly cut: {total:g} bp is above the ladder)")
                    continue
                extra.append(txt)
            if not obs:
                verdict = "no bands"
            elif partial and not missing:
                verdict = "partial digest"
            elif missing:
                verdict = "missing fragment(s)" + (" and partial digest" if partial else "")
            elif extra:
                verdict = "unexpected band(s)"
            else:
                verdict = "as expected"
            out[k] = {"lane": k, "verdict": verdict, "expected": sizes, "matched": matched, "missing": missing,
                      "extra": extra, "partial": partial, "not_checked": not_checked, "co_migrating":
                      [m[0] for m in matched if m[2]]}
        part = [(k, v["partial"]) for k, v in out.items() if v["partial"]]
        if part:
            self._add(Finding("gel.partial_digest", "warn",
                              f"{g.name}: extra bands the size of uncut or partly cut DNA: "
                              + "; ".join(f"lane {k}: {', '.join(p)}" for k, p in part)
                              + ". Incomplete digestion: digest longer or with more enzyme before judging the clone.",
                              [f"{g.name}/lane{k}" for k, _ in part], {"lanes": [k for k, _ in part]}))
        miss = [(k, v["missing"]) for k, v in out.items() if v["missing"]]
        if miss:
            self._add(Finding("gel.digest_missing_fragment", "warn",
                              f"{g.name}: expected fragment(s) with no band: "
                              + "; ".join(f"lane {k}: {', '.join(f'{s:g} bp' for s in m)}" for k, m in miss)
                              + ". A wrong clone, a missing site, or a fragment too faint to see.",
                              [f"{g.name}/lane{k}" for k, _ in miss], {"lanes": [k for k, _ in miss]}))
        ex = [(k, v["extra"]) for k, v in out.items() if v["extra"]]
        if ex:
            self._add(Finding("gel.unexpected_band", "warn",
                              f"{g.name}: band(s) matching no expected fragment (tolerance {100 * tol:g}%): "
                              + "; ".join(f"lane {k}: {', '.join(e)}" for k, e in ex) + ".",
                              [f"{g.name}/lane{k}" for k, _ in ex], {"lanes": [k for k, _ in ex], "source": "digest"}))
        self.digests[g.name] = {"tolerance_pct": 100 * tol, "lanes": out}
        rows = []
        for k, v in out.items():
            self.store.text(f"gel/{g.name}/lane{k}/digest", v["verdict"], f"{g.name} lane {k}: digest check",
                            {"tool": "gel_digest", "expected_bp": v["expected"], "tolerance_pct": 100 * tol})
            rows.append({"gel": g.name, "lane": k, "label": g.labels.get(k), "verdict": v["verdict"],
                         "expected_bp": "; ".join(f"{s:g}" for s in v["expected"]),
                         "matched": "; ".join(f"{s:g}->{t}" for s, t, _ in v["matched"]),
                         "missing_bp": "; ".join(f"{s:g}" for s in v["missing"]),
                         "partial": "; ".join(v["partial"]), "extra": "; ".join(v["extra"]),
                         "not_checked_bp": "; ".join(f"{s:g}" for s in v["not_checked"])})
        self.store.table(f"gel/{g.name}/digest", pd.DataFrame(rows), f"{g.name}: digest checks per lane",
                         {"tool": "gel_digest"})
        self._record("digest", gel=g.name, expected={str(k): v for k, v in (expected or {}).items()},
                     tolerance_pct=100 * tol, uncut_bp=uncut_bp, lanes=[int(k) for k in lanes] if lanes else None)
        self._overlay(g)
        return {"gel": g.name, "tolerance_pct": 100 * tol,
                "lanes": [{"lane": k, "label": g.labels.get(k), "verdict": v["verdict"],
                           "matched": [f"{s:g} -> {t}" for s, t, _ in v["matched"]],
                           **({"missing_bp": v["missing"]} if v["missing"] else {}),
                           **({"partial": v["partial"]} if v["partial"] else {}),
                           **({"extra": v["extra"]} if v["extra"] else {}),
                           **({"not_checked_bp": v["not_checked"]} if v["not_checked"] else {}),
                           "id": f"gel/{g.name}/lane{k}/digest"} for k, v in out.items()]}

    # -------------------------------------------------------------- tables
    def genotypes_table(self, excluded=None):
        rows = []
        for gname, c in self.calls.items():
            g = self.gels[gname]
            for k, v in c["lanes"].items():
                lab = g.labels.get(k)
                ex = None
                for key in (lab, f"lane{k}", f"{gname}/lane{k}"):
                    if key and excluded and key in excluded:
                        ex = excluded[key]
                rows.append({"gel": gname, "lane": k, "sample": lab, "role": v["role"],
                             "genotype": None if ex else v["call"], "auto_call": v["auto_call"],
                             "status": f"excluded: {ex}" if ex else v["status"], "bands": "; ".join(v["bands"]),
                             "unexpected": "; ".join(v["unexpected"]),
                             "het_molar_ratio": _r(v.get("het_molar_ratio"), 3)})
        if not rows:
            raise GelError("no genotype calls yet; call gel_genotype first")
        return pd.DataFrame(rows)

    def bands_table(self):
        frames = []
        for gname in self.bands:
            a = self.store.get(f"gel/{gname}/bands")
            if a is not None:
                frames.append(pd.read_csv(self.store.run_dir / a.path))
        if not frames:
            raise GelError("no bands yet; call gel_detect_bands first")
        return pd.concat(frames, ignore_index=True)

    def digest_table(self):
        frames = []
        for gname in self.digests:
            a = self.store.get(f"gel/{gname}/digest")
            if a is not None:
                frames.append(pd.read_csv(self.store.run_dir / a.path))
        if not frames:
            raise GelError("no digest checks yet; call gel_digest first")
        return pd.concat(frames, ignore_index=True)

    def ladder_table(self):
        frames = []
        for gname in self.ladders:
            a = self.store.get(f"gel/{gname}/ladder")
            if a is not None:
                frames.append(pd.read_csv(self.store.run_dir / a.path).assign(gel=gname))
        if not frames:
            raise GelError("no ladder fitted yet; call gel_ladder first")
        return pd.concat(frames, ignore_index=True)

    # ------------------------------------------------------------- figures
    CALL_COLORS = ("#0072B2", "#E69F00", "#009E73", "#CC79A7", "#56B4E9", "#D55E00")

    def _call_color(self, g, call):
        c = self.calls.get(g.name)
        names = list(c["calls"]) if c else []
        if call in names:
            return self.CALL_COLORS[names.index(call) % len(self.CALL_COLORS)]
        return "#777777"

    def _overlay(self, g):
        """The annotated gel: lanes labelled, called sizes beside the bands, genotypes under the lanes."""
        if not self.figures:
            return
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
        from matplotlib.patches import Rectangle
        lo, hi = np.percentile(g.signal, [1, 99.8])
        h, w = g.shape
        fig, ax = plt.subplots(figsize=(min(11, 2.5 + w / 70), min(8, 1.8 + h / 80)))
        ax.imshow(g.signal, cmap="gray_r", vmin=lo, vmax=hi, aspect="auto")
        fit = self.ladders.get(g.name)
        bs = self.bands.get(g.name, {}).get("lanes", {})
        calls = self.calls.get(g.name, {}).get("lanes", {})
        dig = self.digests.get(g.name, {}).get("lanes", {})
        for ln in g.lanes:
            k = ln["lane"]
            role = self._role(g, k)
            ex = k in g.excluded
            col = "#2e7d32" if role == "ladder" else ("#888888" if ex else "#1f77b4")
            ax.add_patch(Rectangle((ln["x0"], 0), ln["x1"] - ln["x0"], h - 1, fill=False, ec=col, lw=0.5,
                                   ls="--" if ex else "-"))
            lab = g.labels.get(k)
            ax.text(ln["center"], -2, f"{k}" + (f"\n{lab}" if lab else ""), color=col, fontsize=5.5, ha="center",
                    va="bottom", rotation=0)
            if role == "ladder" and fit:
                e = fit["lanes"].get(k)
                if e and e["ok"]:
                    for r, labb in zip(e["rows"], e["labels"]):
                        ax.text(ln["x0"] - 1, r, labb, color="#2e7d32", fontsize=4.2, ha="right", va="center")
            for b in (bs.get(k) or {}).get("bands", []):
                fl = b["flags"]
                c2 = "#d62728" if "saturated" in fl else ("#999999" if "primer_dimer" in fl else "#ff7f0e")
                ax.plot([ln["x0"], ln["x1"]], [b["row"], b["row"]], color=c2, lw=0.6, alpha=0.9)
                ax.text(ln["x1"] + 0.5, b["row"], b["size_text"].replace(" bp", ""), color=c2, fontsize=4.2,
                        ha="left", va="center")
            v = calls.get(k)
            if v and v.get("call"):
                cc = self._call_color(g, v["call"])
                txt = {"no amplification": "none", "unexpected": "?"}.get(v["call"], v["call"]) \
                    + ("*" if v["status"] != "ok" else "")
                ax.text(ln["center"], h + 2, txt, color=cc, fontsize=6, ha="center", va="top", fontweight="bold")
            dv = dig.get(k)
            if dv:
                ax.text(ln["center"], h + 2, dv["verdict"].split(" ")[0], color="#444444", fontsize=5, ha="center",
                        va="top")
        title = f"{g.name}"
        if fit and fit["ok"]:
            title += f": {fit['ladder']['product']} ({fit['method']})"
        if self.calls.get(g.name, {}).get("unreliable"):
            title += " - CALLS UNRELIABLE: " + "; ".join(self.calls[g.name]["unreliable"])
        ax.set_title(title, fontsize=7, pad=14)
        ax.set_xlim(-0.5, w - 0.5 + 12)
        ax.set_ylim(h + 12, -12)
        ax.set_xticks([])
        ax.set_yticks([])
        if calls:
            ax.text(0, h + 10, "* status not ok (see the genotype table); none = no amplification; ? = unexpected band", fontsize=4.5, color="#555555", va="top")
        self.store.figure(f"gel/{g.name}/fig/annotated", fig, f"{g.name}: annotated gel (lanes, band sizes, calls)",
                          {"tool": "gel"})
        plt.close(fig)

    def _ladder_figure(self, g):
        if not self.figures:
            return
        fit = self.ladders.get(g.name)
        if not fit or not fit["ok"]:
            return
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
        fig, (ax, ax2) = plt.subplots(1, 2, figsize=(7.2, 3.0), gridspec_kw={"width_ratios": [1.5, 1]})
        for i, e in enumerate(v for v in fit["lanes"].values() if v["ok"]):
            col = self.CALL_COLORS[i % len(self.CALL_COLORS)]
            rr = np.array(e["rows"])
            ss = np.array(e["sizes"])
            ax.scatter(rr, ss, s=12, color=col, label=f"lane {e['lane']}", zorder=3)
            lf = LaneFit(rr, ss, fit["method"])
            xs = np.linspace(rr.min(), rr.max(), 200)
            ax.plot(xs, [10 ** lf.log_size(x) for x in xs], color=col, lw=1)
            ll = e["loglinear"]
            ax.plot(xs, 10 ** (ll["intercept"] + ll["slope"] * xs), color=col, lw=0.7, ls="--", alpha=0.7)
            ax2.plot(ss, e["loo_pct"], "o-", color=col, ms=3, lw=0.8, label=f"lane {e['lane']}")
        ax.set_yscale("log")
        ax.set_xlabel("migration (row, px)", fontsize=7)
        ax.set_ylabel("size (bp)", fontsize=7)
        ax.set_title(f"{fit['ladder']['product']}: {fit['method']} (solid), global log-linear (dashed)", fontsize=6.5)
        ax.legend(fontsize=6, frameon=False)
        ax.tick_params(labelsize=6)
        ax2.axhline(0, color="#999999", lw=0.6)
        ax2.axhspan(-LADDER_RMS_PCT, LADDER_RMS_PCT, color="#eeeeee", zorder=0)
        ax2.set_xscale("log")
        ax2.set_xlabel("ladder band (bp)", fontsize=7)
        ax2.set_ylabel("leave-one-out error (%)", fontsize=7)
        ax2.tick_params(labelsize=6)
        ax2.set_title("fit residuals (interior bands)", fontsize=6.5)
        fig.tight_layout()
        self.store.figure(f"gel/{g.name}/fig/ladder_fit", fig, f"{g.name}: ladder fit and its residuals",
                          {"tool": "gel_ladder"})
        plt.close(fig)

    def _genotype_figure(self, g):
        if not self.figures:
            return
        c = self.calls.get(g.name)
        if not c:
            return
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
        rows = [[str(k), str(g.labels.get(k) or ""), v["role"], "; ".join(v["bands"]) or "-", str(v["call"] or "-"),
                 v["status"]] for k, v in c["lanes"].items()]
        fig, ax = plt.subplots(figsize=(7.2, 0.4 + 0.22 * (len(rows) + 1)))
        ax.axis("off")
        tb = ax.table(cellText=rows, colLabels=["lane", "sample", "role", "bands", "genotype", "status"],
                      loc="center", cellLoc="left", colLoc="left")
        tb.auto_set_font_size(False)
        tb.set_fontsize(6.5)
        tb.scale(1, 1.15)
        for i, (k, v) in enumerate(c["lanes"].items(), 1):
            if v["call"]:
                tb[i, 4].get_text().set_color(self._call_color(g, v["call"]))
            if v["status"] != "ok":
                tb[i, 5].get_text().set_color("#b00020")
        ax.set_title(f"{g.name}: genotypes (tolerance {c['tolerance_pct']:g}%)", fontsize=7)
        self.store.figure(f"gel/{g.name}/fig/genotype_table", fig, f"{g.name}: genotype table", {"tool": "gel_genotype"})
        plt.close(fig)

    # ------------------------------------------------------------- review
    def review_payload(self, gels=None):
        codes = {}
        for f in self.findings:
            for smp in f.samples:
                codes.setdefault(str(smp), set()).add(f.code)
        out = []
        for g in self.gels.values():
            if gels and g.name not in gels:
                continue
            img = self.store.get(f"gel/{g.name}/image")
            prov = img.provenance if img is not None else {}
            fit = self.ladders.get(g.name)
            c = self.calls.get(g.name)
            bs = self.bands.get(g.name, {}).get("lanes", {})
            dig = self.digests.get(g.name, {}).get("lanes", {})
            entry = {"gel": g.name, "file": g.path.name, "width_px": g.shape[1], "height_px": g.shape[0],
                     "image": ({"path": img.path, "scale": prov.get("scale"),
                                "display_width_px": prov.get("display_width_px"),
                                "display_height_px": prov.get("display_height_px")} if img is not None else None),
                     "quantitative": g.quantitative,
                     "lanes": [{"lane": ln["lane"], "label": g.labels.get(ln["lane"]), "x0": ln["x0"], "x1": ln["x1"],
                                "role": self._role(g, ln["lane"]), "excluded": g.excluded.get(ln["lane"])}
                               for ln in g.lanes],
                     "ladder": None, "bands": {}, "calls": {}, "digest": {},
                     "call_options": (list(c["calls"]) + ["no amplification", "unexpected"]) if c else [],
                     "tolerance_pct": c["tolerance_pct"] if c else None,
                     "unreliable": (c or {}).get("unreliable") or [],
                     "flags": sorted(codes.get(g.name, set()))}
            if fit and fit["ok"]:
                entry["ladder"] = {"product": fit["ladder"]["product"], "method": fit["method"],
                                   "lanes": {str(e["lane"]): {"rms_pct": _r(e["rms_pct"], 2),
                                                              "bands": [{"row": _r(r, 1), "bp": lab}
                                                                        for r, lab in zip(e["rows"], e["labels"])]}
                                             for e in fit["lanes"].values() if e["ok"]}}
            for k, lv in bs.items():
                entry["bands"][str(k)] = [{"row": _r(b["row"], 1), "size": b["size_text"], "flags": b["flags"]}
                                          for b in lv["bands"]]
            if c:
                for k, v in c["lanes"].items():
                    entry["calls"][str(k)] = {"call": v["call"], "auto_call": v["auto_call"], "status": v["status"],
                                              "bands": v["bands"], "role": v["role"], "flags": v.get("flags") or [],
                                              "id": f"gel/{g.name}/lane{k}/genotype"}
            for k, v in dig.items():
                entry["digest"][str(k)] = {"verdict": v["verdict"], "expected": v["expected"]}
            out.append(entry)
        return out

    # ------------------------------------------------------------- verify
    def verify(self, ws=None) -> list[Finding]:
        out = list(self.findings)
        for gname, g in self.gels.items():
            if g.lanes and gname not in self.ladders:
                out.append(Finding("gel.no_ladder", "warn", f"{gname}: no ladder was fitted, so no band was sized; "
                                   "call gel_ladder with the ladder lane and product from the sheet.", [gname], {}))
        return out

    def recipe(self):
        return {"version": 1, "ops": self.ops}


# ------------------------------------------------------------------ review changes
CHANGE_KINDS = ("gel_calls", "gel_exclude")


def change_key(c):
    return c.get("key") or f"{c['kind']}:{c.get('gel') or ''}"


def changes_from_response(response):
    """A review_gel answer as change dicts:
    {"kind": "gel_calls", "gel", "calls": {lane: call}}
    {"kind": "gel_exclude", "gel", "lanes": [k, ...], "reason"}"""
    out = []
    for gname, per in (response.get("calls") or {}).items():
        per = {str(int(str(k).lstrip("lane"))): str(v) for k, v in (per or {}).items() if v not in (None, "")}
        if per:
            out.append({"kind": "gel_calls", "gel": gname, "calls": per, "key": f"gel_calls:{gname}"})
    for gname, lanes in (response.get("exclude_lanes") or {}).items():
        if lanes:
            out.append({"kind": "gel_exclude", "gel": gname, "lanes": [int(k) for k in lanes],
                        "reason": (response.get("comment") or "excluded in review").strip()[:200],
                        "key": f"gel_exclude:{gname}"})
    return out


def _same_gel(a, b):
    if a is None or b is None:
        return False
    if str(b) == "*":
        return True
    return bool({clean_id_part(str(a)), clean_id_part(Path(str(a)).stem)} &
                {clean_id_part(str(b)), clean_id_part(Path(str(b)).stem)})


def apply_changes_to_call(name, args, changes):
    """A recorded gel tool call ('gel_genotype' ...) or session op ('genotype' ...) with the review's changes put in.
    Returns (new args, keys of the changes applied) or None."""
    op = name[4:] if name.startswith("gel_") else name
    args = dict(args or {})
    keys = set()
    gel = args.get("gel")
    for c in changes or ():
        if c.get("kind") not in CHANGE_KINDS or not _same_gel(gel, c.get("gel")):
            continue
        if c["kind"] == "gel_calls" and op == "genotype":
            ov = {str(k): v for k, v in (args.get("overrides") or {}).items()}
            ov.update({str(k): v for k, v in c["calls"].items()})
            args["overrides"] = ov
            keys.add(change_key(c))
        elif c["kind"] == "gel_exclude" and op == "detect_lanes":
            args["exclude_lanes"] = sorted({int(k) for k in (args.get("exclude_lanes") or [])} | {int(k) for k in c["lanes"]})
            args["exclude_reason"] = c.get("reason") or args.get("exclude_reason") or "excluded in review"
            keys.add(change_key(c))
    return (args, keys) if keys else None


def rewrite_ops(ops, changes):
    out, applied = [], set()
    for op in ops:
        kw = {k: v for k, v in op.items() if k != "op" and not k.startswith("_")}
        got = apply_changes_to_call(op["op"], kw, changes)
        if got is not None:
            kw, keys = got
            applied |= keys
        out.append({"op": op["op"], **kw})
    return out, applied


def change_text(c):
    if c.get("kind") == "gel_calls":
        return f"{c.get('gel')}: genotype calls corrected in review (" + ", ".join(
            f"lane {k} -> {v}" for k, v in sorted(c.get("calls", {}).items(), key=lambda t: int(t[0]))) + ")"
    if c.get("kind") == "gel_exclude":
        return (f"{c.get('gel')}: lane(s) {', '.join(map(str, c.get('lanes') or []))} excluded"
                + (f" ({c['reason']})" if c.get("reason") else ""))
    return f"{c.get('kind')}: {c}"


# ------------------------------------------------------------------ replay, methods
def find_images(data_dir):
    from ..datafiles import data_files
    return data_files(data_dir, IMAGE_SUFFIXES)


def replay(recipe, images, store: ArtifactStore, figures=False) -> GelSession:
    """Re-run a recorded gel analysis on the image files (a list of paths or a folder)."""
    if isinstance(recipe, (str, Path)):
        recipe = json.loads(Path(recipe).read_text())
    if "ops" not in recipe and "assays" in recipe:
        recipe = recipe["assays"]["gel"]
    paths = find_images(images) if isinstance(images, (str, Path)) else [Path(p) for p in images]
    sess = GelSession(store)
    sess.figures = figures
    for op in recipe["ops"]:
        kw = {k: v for k, v in op.items() if k != "op" and not k.startswith("_")}
        if op["op"] == "load":
            want = list(kw.pop("files", []) or [])
            by = {p.name: p for p in paths}
            use = [by[n] for n in want if n in by] or paths
            sess.load(use, **kw)
            continue
        getattr(sess, op["op"])(**kw)
    return sess


METHOD_WORDS = {"pchip": "a monotone cubic spline (PCHIP; Fritsch and Carlson) of log10(size) against migration "
                         "through the ladder bands",
                "southern": "the local reciprocal method of Elder and Southern ((L - L0)(m - m0) = c through the three "
                            "nearest ladder bands, averaged over the two bracketing triplets)",
                "piecewise_loglinear": "straight lines in log10(size) between neighbouring ladder bands"}


def methods_text(recipe) -> str:
    if "ops" not in recipe and "assays" in recipe:
        recipe = recipe["assays"].get("gel") or {"ops": []}
    ops = recipe.get("ops", [])
    s = []
    load = next((o for o in ops if o["op"] == "load"), None)
    if load:
        res = load.get("_resolved") or {}
        inv = sorted(n for n, r in res.items() if r.get("inverted"))
        nq = sorted(n for n, r in res.items() if not r.get("quantitative", True))
        s.append(f"{len(load.get('files', []))} DNA gel image(s) were analyzed in BioAnalyst."
                 + (f" Images with dark bands on a light background ({', '.join(inv)}) were inverted against their "
                    "bit-depth ceiling." if inv else "")
                 + (f" {', '.join(nq)} {'is an 8-bit or JPEG image' if len(nq) == 1 else 'are 8-bit or JPEG images'}: "
                    "band intensities from it are approximate (sizes are unaffected)." if nq else ""))
    for o in ops:
        if o["op"] != "detect_lanes":
            continue
        if o.get("lane_boundaries"):
            s.append(f"Lanes of {o['gel']} were set by hand ({len(o['lane_boundaries'])} lanes).")
        else:
            s.append(f"Lanes of {o['gel']} were located from the column intensity profile"
                     + (f" ({o['n_lanes']} lanes on a regular grid)" if o.get("n_lanes") else " (a regular lane grid)")
                     + f"; each lane's row profile was the mean over the central "
                     f"{100 * float(o.get('width_frac') or LANE_WIDTH_FRAC):.0f}% of the lane spacing.")
        if o.get("exclude_lanes"):
            s.append(f"Lane(s) {', '.join(map(str, o['exclude_lanes']))} of {o['gel']} were excluded"
                     + (f" ({o['exclude_reason']})" if o.get("exclude_reason") else "") + ".")
    for o in ops:
        if o["op"] != "ladder":
            continue
        r = o.get("_resolved") or {}
        prod = r.get("product") or o.get("ladder") or "a custom ladder"
        ven = f" ({r['vendor']}{' ' + r['catalog'] if r.get('catalog') else ''})" if r.get("vendor") else ""
        rms = r.get("rms_pct") or {}
        s.append(f"Band sizes on {o['gel']} were estimated from the {prod}{ven} in lane(s) "
                 f"{', '.join(map(str, o['lanes']))}, its bands matched to the vendor's sizes by an order-preserving "
                 f"alignment, with {METHOD_WORDS.get(o.get('method') or 'pchip')}; a global log-linear fit was computed "
                 "as a check"
                 + (f". Leave-one-out size errors of the ladder bands had an RMS of "
                    + ", ".join(f"{v:g}% (lane {k})" for k, v in rms.items() if v is not None) if rms else "")
                 + "."
                 + (" Each lane's rows were interpolated between the two ladder lanes to correct for a smile or tilt."
                    if len(o["lanes"]) >= 2 else "")
                 + " Bands outside the ladder's range were reported as larger or smaller than its largest or smallest "
                 "band and not extrapolated."
                 + (f" The ladder was not recorded with the data, so no single band size was reported: each band "
                    f"was sized under each candidate ladder ({'; '.join(r.get('readings') or [])}), and a genotype was "
                    "called only where all candidates gave the same call."
                    if r.get("withheld") else
                    f" The ladder could be read in {len(r['readings'])} ways that fitted about equally well ("
                    + "; ".join(r["readings"]) + "), so no single band size was reported: each band was sized under "
                    "every reading, and a genotype was called only where all readings gave the same call."
                    if r.get("readings") else "")
                 + (f" The ladder's identity came from {r['ladder_source']}." if r.get("ladder_source") else ""))
    for o in ops:
        if o["op"] != "detect_bands":
            continue
        s.append(f"Bands were peaks of each lane's background-subtracted profile (rolling-ball baseline) with a "
                 f"prominence of at least {float(o.get('min_snr') or SNR_MIN):g} times the profile noise; broad peaks were "
                 "tested as doublets by a two-Gaussian fit; band intensity was the background-subtracted area"
                 + (f"; bands below {float(o['primer_dimer_max_bp']):g} bp were treated as primer dimers"
                    if o.get("primer_dimer_max_bp") else "") + ".")
    for o in ops:
        if o["op"] == "genotype":
            al = "; ".join(f"{a} {', '.join(f'{x:g}' for x in v)} bp" for a, v in (o.get("alleles") or {}).items())
            ctl = o.get("controls") or {}
            s.append(f"Genotypes on {o['gel']} were called from the expected band sizes ({al}), a band matching an "
                     f"allele when within {float(o.get('tolerance_pct') or TOL_PCT):g}% of its expected size; lanes with "
                     "no amplification or with bands matching no allele were not genotyped"
                     + (f"; control lanes ({', '.join(f'{k}: {v}' for k, v in ctl.items())}) were checked, and a band in "
                        "the no-template control or a wrong positive control would make every call unreliable" if ctl else "")
                     + "." + (f" Calls in lane(s) {', '.join(sorted(o['overrides'], key=int))} were corrected by the "
                              "investigator on review." if o.get("overrides") else ""))
        elif o["op"] == "digest":
            s.append(f"Restriction fragments on {o['gel']} were compared with the expected sizes (tolerance "
                     f"{float(o.get('tolerance_pct') or TOL_PCT):g}%); extra bands the size of uncut or partly cut DNA "
                     "were reported as partial digestion.")
    return " ".join(s)


# ------------------------------------------------------------------ folder detection
def _sheet_text(folder):
    f = Path(folder)
    for name in SHEET_NAMES:
        p = f / name
        if p.exists():
            return p.read_text(errors="ignore")
    return ""


def gel_evidence(sheet_text, file_names=()):
    """Is this a DNA gel folder rather than a western blot (or histology)? From the sheet's words, a DNA ladder named
    in it, sizes in bp, and the file names. Returns {"is_gel", "confidence", "score", "blot_score", "evidence"}."""
    t = str(sheet_text or "")
    words = {m.group(0).lower() for m in GEL_WORDS.finditer(t)}
    bps = BP_RE.findall(t)
    blot_words = {m.group(0).lower() for m in wbm.BLOT_RE.finditer(t)}
    kda = bool(KDA_RE.search(t))
    lad = find_ladder_in_text(t)
    names = [str(n) for n in file_names]
    f_gel = sum(1 for n in names if FILE_GEL_RE.search(n))
    f_blot = sum(1 for n in names if FILE_BLOT_RE.search(n))
    score = min(len(words), 5) + (2 if bps else 0) + (3 if lad else 0) + min(f_gel, 2)
    blot = min(len(blot_words), 5) + (2 if kda else 0) + min(f_blot, 2)
    ev = []
    if words:
        ev.append(f"DNA gel words in the sheet: {', '.join(sorted(words)[:6])}")
    if bps:
        ev.append(f"sizes in bp ({len(bps)})")
    if lad:
        ev.append(f"a DNA ladder named in the sheet: {lad[0]['product']}" + (f" ({lad[0]['vendor']})" if lad[0].get("vendor") else ""))
    if f_gel:
        ev.append(f"{f_gel} file name(s) say gel/PCR/genotyping")
    is_gel = score >= 3 and score > blot
    conf = "high" if is_gel and (lad or (bps and len(words) >= 2)) and blot == 0 else ("medium" if is_gel else "low")
    if not t.strip() and f_gel and not f_blot:
        is_gel, conf = True, "low"
        ev.append("no sheet; only the file names point to a gel")
    return {"is_gel": bool(is_gel), "confidence": conf, "score": score, "blot_score": blot, "evidence": ev}


def folder_is_gel(folder):
    """True when a folder of images is a DNA gel experiment (gel_evidence on its sheet and file names)."""
    f = Path(folder)
    try:
        imgs = [p.name for p in find_images(f)]
    except Exception:  # noqa: BLE001
        imgs = []
    if not imgs:
        return False
    return gel_evidence(_sheet_text(f), imgs)["is_gel"]
