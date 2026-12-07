"""The panel grid of a multi-panel example figure (research §6.1: "panel grid, panel-letter position"): rows of
panels and their relative widths, read with whitespace gutters (projection profiles) and connected components; no
OCR. Only the arrangement is kept, never the content (no data, text or image enters the app).

    detect(rgb array 0-1) -> {"rows": [{"y": 0-1, "h": 0-1, "panels": [{"x": 0-1, "w": 0-1, "letter": "A"}]}],
                              "counts": [3, 2, 2], "widths": [[.2, .42, .38], ...], "letters": "found" | "partly" |
                              "none", "text": "3 rows (3 · 2 · 2 panels)"} or None (one panel, or nothing found)

How: an app's toolbar above a horizontal rule across the image is left out; the panel letters are bold glyphs larger
than the figure's text, standing alone with white space to their left and above (their x starts a panel, their y a
row); a row whose letters are not readable (cut off by the screenshot) is split at its widest whitespace gutters,
running through the whole row. Letters are named A, B, C ... in reading order (what they say is not read).
"""

import numpy as np

MAX_SIDE = 1600


def _small(a):
    """At most MAX_SIDE pixels on a side, by block means (a 1-px rule survives as a fainter line)."""
    H, W = a.shape[:2]
    k = max(1, int(np.ceil(max(H, W) / MAX_SIDE)))
    if k == 1:
        return a
    h, w = H // k, W // k
    return a[:h * k, :w * k].reshape(h, k, w, k, -1).mean((1, 3))


def _background(a):
    """The page colour: the commonest colour of the image (a screenshot's border is often the app's grey)."""
    q = np.round(a[::2, ::2].reshape(-1, 3) * 40) / 40
    vals, counts = np.unique(q, axis=0, return_counts=True)
    return vals[np.argmax(counts)]


def _runs(mask):
    """[(start, end)] of the runs of True in a 1-D mask (end inclusive)."""
    out, s = [], None
    for i, v in enumerate(mask):
        if v and s is None:
            s = i
        elif not v and s is not None:
            out.append((s, i - 1))
            s = None
    if s is not None:
        out.append((s, len(mask) - 1))
    return out


def _rules(faint):
    """Rows that hold a thin line across (nearly) the whole image: an app's toolbar edge or a page rule (faint: any
    pixel visibly off the background)."""
    full = faint.mean(1) >= 0.85
    return [r for r in _runs(full) if r[1] - r[0] <= 4]


def _span(ink, y0, y1):
    """(left, right) of a row's content, leaving out slivers at its ends (a scroll bar, a screen corner): a narrow
    bit of ink far from the rest."""
    W = ink.shape[1]
    col = ink[y0:y1 + 1].any(0)
    runs = _runs(col)
    if not runs:
        return None
    groups = [[runs[0][0], runs[0][1]]]
    for s, e in runs[1:]:
        if s - groups[-1][1] <= 0.03 * W:
            groups[-1][1] = e
        else:
            groups.append([s, e])
    while len(groups) > 1 and groups[-1][1] - groups[-1][0] < 0.03 * W and groups[-1][0] - groups[-2][1] > 0.04 * W:
        groups.pop()
    while len(groups) > 1 and groups[0][1] - groups[0][0] < 0.03 * W and groups[1][0] - groups[0][1] > 0.04 * W:
        groups.pop(0)
    return groups[0][0], groups[-1][1]


def _letters(ink, dark, top, bottom):
    """Panel-letter candidates: [(x0, y0, x1, y1)] in [top, bottom)."""
    from skimage.measure import label, regionprops
    sub = dark[top:bottom]
    H, W = sub.shape
    props = [p for p in regionprops(label(sub, connectivity=2)) if p.area >= 6]
    hs = [p.bbox[2] - p.bbox[0] for p in props if 4 <= p.bbox[2] - p.bbox[0] <= 0.03 * H + 4]
    if len(hs) < 10:
        return []
    text_h = float(np.median(hs))
    cands = []
    for p in props:
        y0, x0, y1, x1 = p.bbox
        h, w = y1 - y0, x1 - x0
        clipped = y0 <= 1                             # cut by the top of the figure (a screenshot's toolbar)
        if not clipped and (not (max(8, 1.3 * text_h) <= h <= 4.5 * text_h) or not 0.4 <= w / h <= 1.3):
            continue
        if clipped and not (4 <= h and w >= 4):
            continue
        if not 0.25 <= p.area / (h * w) <= 0.88:
            continue
        stroke = 2 * p.area / max(p.perimeter, 1)
        if stroke < 0.11 * (h if not clipped else max(h, w)):      # panel letters are bold
            continue
        gy0, gx0 = top + y0, x0
        left = ink[max(0, gy0 - int(0.6 * h)):top + y1, max(0, gx0 - int(1.0 * h)):max(0, gx0 - 1)]
        above = ink[max(0, gy0 - int(0.5 * h)):max(0, gy0 - 1), max(0, gx0 - int(0.3 * h)):min(W, x1 + int(0.3 * h))]
        if left.size and left.mean() > 0.01 or above.size and above.mean() > 0.03:
            continue
        # a capital starting a word (a bold title) has a tall neighbour right next to it
        right = sub[y0:y1, x1:min(W, x1 + int(0.28 * h) + 1)]
        nxt = sub[y0:y1, min(W, x1 + 1):min(W, x1 + int(1.2 * h))]
        if right.size and right[:, 1:].any() and nxt.size and _tall(nxt) >= 0.8 * h:
            continue
        cands.append((gx0, gy0, x1, top + y1, clipped))
    whole = [c for c in cands if not c[4]]
    if len(whole) < 2:
        return []
    keep = _pick(whole)
    ref = float(np.median([c[3] - c[1] for c in keep]))
    # a letter cut off at the top keeps its width: the width of the whole letters, at least 40% of their height
    wref = float(np.median([c[2] - c[0] for c in keep])) if keep else ref
    keep += [c for c in cands if c[4] and 0.6 * wref <= c[2] - c[0] <= 1.5 * wref and c[3] - c[1] >= 0.4 * ref]
    return [c[:4] for c in keep]


def _pick(cands):
    """The panel letters among bold candidates: the group of one size whose members line up best (letters share
    rows across a figure and columns down it); larger glyphs win a tie."""
    groups = []
    for c in sorted(cands, key=lambda c: c[3] - c[1]):
        h = c[3] - c[1]
        if groups and h <= 1.22 * (groups[-1][0][3] - groups[-1][0][1]):
            groups[-1].append(c)
        else:
            groups.append([c])

    def score(g):
        n = 0
        for c in g:
            h = c[3] - c[1]
            n += any(o is not c and abs(o[1] - c[1]) <= 0.5 * h for o in g)
            n += any(o is not c and abs(o[0] - c[0]) <= 1.0 * h for o in g)
        return n, float(np.median([c[3] - c[1] for c in g]))
    return max(groups, key=score)


def _tall(win):
    rows = np.where(win.any(1))[0]
    return int(rows[-1] - rows[0] + 1) if len(rows) else 0


def _cluster(vals, tol):
    """Groups of values within tol of the group's first, in order."""
    out = []
    for v in sorted(vals):
        if out and v - out[-1][0] <= tol:
            out[-1].append(v)
        else:
            out.append([v])
    return out


def _gutter_split(ink, y0, y1, x0, x1):
    """Panel starts in a row without readable letters: the widest whitespace gutters running through the whole row
    (at least half as wide as the widest, and wider than 2.5% of the image)."""
    block = ink[y0:y1, x0:x1 + 1]
    col = block.any(0)
    gaps = [g for g in _runs(~col) if g[0] > 0 and g[1] < len(col) - 1]
    if not gaps:
        return [x0]
    widest = max(g[1] - g[0] + 1 for g in gaps)
    keep = [g for g in gaps if g[1] - g[0] + 1 >= max(0.5 * widest, 0.025 * ink.shape[1])]
    starts = [x0] + [x0 + (g[0] + g[1]) // 2 for g in keep]
    # a piece narrower than 15% of the row or than a third of its height, or holding under 12% of its ink (an axis
    # title, a colour key), belongs to its neighbour
    span, per_col = x1 - x0 + 1, block.sum(0)
    need = max(0.15 * span, 0.35 * (y1 - y0))
    total = float(per_col.sum()) or 1.0
    while len(starts) > 1:
        ends = starts[1:] + [x1 + 1]
        widths = [e - s_ for s_, e in zip(starts, ends)]
        share = [per_col[s_ - x0:e - x0].sum() / total for s_, e in zip(starts, ends)]
        k = min(range(len(starts)), key=lambda i: min(widths[i] / need, share[i] / 0.12))
        if widths[k] >= need and share[k] >= 0.12:
            break
        starts.pop(k if k > 0 else 1)
    return starts


def detect(a):
    """The panel grid of an example figure (see the module docstring), or None."""
    a = _small(np.asarray(a, float))
    H, W = a.shape[:2]
    if H < 120 or W < 120:
        return None
    bg = _background(a)
    diff = np.abs(a - bg).max(-1)
    ink = diff > 0.12
    lum = a.mean(-1)
    chroma = a.max(-1) - a.min(-1)
    dark = (lum < 0.35) & (chroma < 0.18)
    top = 0
    for r0, r1 in _rules(diff > 0.04):                # an app's toolbar above a full-width rule is not the figure
        ink[r0:r1 + 1] = False
        dark[r0:r1 + 1] = False
        if r1 < 0.2 * H:
            top = r1 + 1
    rows_ink = ink[top:].sum(1) > max(2, 0.002 * W)
    bands = [(top + s, top + e) for s, e in _runs(rows_ink) if e - s >= 2]
    if not bands:
        return None
    fig_bottom = _last_bottom(bands, top, H)          # a caption under the figure is not part of it
    bands = [b for b in bands if b[0] <= fig_bottom]
    letters = [c for c in _letters(ink, dark, top, fig_bottom + 1)    # a panel letter stands at the top of its content
               if any(b[0] - 2 <= c[1] <= b[0] + 0.5 * (c[3] - c[1]) for b in bands)]
    if len(letters) < 2:
        letters = []
    # rows: each group of letters at one height starts a row
    rows = []
    if letters:
        hs = float(np.median([c[3] - c[1] for c in letters]))
        for grp in _cluster([c[1] for c in letters], 0.6 * hs):
            ls = sorted([c for c in letters if c[1] in grp], key=lambda c: c[0])
            rows.append({"y0": min(c[1] for c in ls), "letters": ls})
    # content before the first lettered row (letters cut off at the top of a screenshot) is a row of its own
    pre = [b for b in bands if rows and b[1] < rows[0]["y0"] - 2]
    if pre and (pre[-1][1] - pre[0][0]) > 0.08 * (H - top):
        rows.insert(0, {"y0": pre[0][0], "letters": []})
    if not rows:                                      # no letters: rows at the wide gaps between bands
        merged = [list(bands[0])]
        for b in bands[1:]:
            if b[0] - merged[-1][1] < 0.025 * (H - top):
                merged[-1][1] = b[1]
            else:
                merged.append(list(b))
        rows = [{"y0": b[0], "letters": []} for b in merged if b[1] - b[0] > 0.08 * (H - top)]
    if not rows:
        return None
    # each row ends where the next begins; the last at the end of its content, before a caption's lines of text
    for i, r in enumerate(rows):
        r["y1"] = rows[i + 1]["y0"] - 1 if i + 1 < len(rows) else _last_bottom(bands, r["y0"], H)
    out_rows = []
    for r in rows:
        y0, y1 = r["y0"], max(r["y0"] + 1, r["y1"])
        span = _span(ink, y0, y1)
        if span is None:
            continue
        cx0, cx1 = int(span[0]), int(span[1])
        starts = [c[0] for c in r["letters"]] if len(r["letters"]) >= 1 else _gutter_split(ink, y0, y1 + 1, cx0, cx1)
        if r["letters"]:
            cx0 = min(cx0, starts[0])
        ends = starts[1:] + [cx1 + 1]
        panels = [{"x0": s, "x1": e} for s, e in zip(starts, ends) if e - s > 0.04 * W]
        if panels:
            out_rows.append({"y0": y0, "y1": y1, "panels": panels, "lettered": bool(r["letters"])})
    n = sum(len(r["panels"]) for r in out_rows)
    if n < 2:
        return None
    fx0 = min(r["panels"][0]["x0"] for r in out_rows)
    fx1 = max(r["panels"][-1]["x1"] for r in out_rows)
    fy0, fy1 = out_rows[0]["y0"], out_rows[-1]["y1"]
    fw, fh = max(1, fx1 - fx0), max(1, fy1 - fy0)
    k = 0
    res = []
    for r in out_rows:
        tot = sum(p["x1"] - p["x0"] for p in r["panels"])
        ps = []
        for p in r["panels"]:
            ps.append({"x": round((p["x0"] - fx0) / fw, 3), "w": round((p["x1"] - p["x0"]) / fw, 3),
                       "share": round((p["x1"] - p["x0"]) / tot, 3), "letter": chr(65 + k) if k < 26 else str(k + 1)})
            k += 1
        res.append({"y": round((r["y0"] - fy0) / fh, 3), "h": round((r["y1"] - r["y0"]) / fh, 3), "panels": ps,
                    "lettered": r["lettered"]})
    lettered = sum(1 for r in res if r["lettered"])
    counts = [len(r["panels"]) for r in res]
    return {"rows": res, "counts": counts, "widths": [[p["share"] for p in r["panels"]] for r in res],
            "letters": "found" if lettered == len(res) else ("partly" if lettered else "none"),
            "aspect": round(fh / fw, 3),
            "text": f"{len(res)} row{'s' if len(res) != 1 else ''} ({' · '.join(str(c) for c in counts)} panels)"}


def _last_bottom(bands, y0, H):
    """Where the last row ends: its bands, stopping before two or more thin, evenly spaced bands (a caption's lines
    of text) after a gap wider than the gaps within the row."""
    mine = [b for b in bands if b[1] >= y0]
    if not mine:
        return H - 1
    end = mine[0][1]
    for i in range(1, len(mine)):
        gap = mine[i][0] - mine[i - 1][1]
        rest = mine[i:]
        inner = [rest[j][0] - rest[j - 1][1] for j in range(1, len(rest))]
        if (len(rest) >= 2 and all(b[1] - b[0] <= 0.035 * H for b in rest)
                and gap > 2 * float(np.median(inner))):
            break                                    # a caption: lines of text after a wider gap
        end = mine[i][1]
    return end
