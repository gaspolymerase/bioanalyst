"""The brand assets of design system 2, from the chosen icon's source files (blue ground, navy enzyme).

    python desktop/dev/brand_marks.py            # the SVGs in desktop/ui/brand/
    python desktop/dev/brand_marks.py --tauri    # and the Tauri icons in desktop/src-tauri/icons/

Writes, in desktop/ui/brand/:
  benchanalyst-icon.svg, benchanalyst-icon-dark.svg   the flat icon, light and dark (from benchanalyst-navy-flat.svg and
                                                      the dark layers of BenchAnalyst-blue-navy.icon)
  benchanalyst-mark.svg, benchanalyst-mark-dark.svg   the simplified small mark for 16-32 px (the sidebar at 28 px, the
                                                      favicon): only the enzyme and the two chains parting at it, with
                                                      strokes thick enough to survive 16 px
With --tauri: 32x32.png, 128x128.png, 128x128@2x.png and icon.png (512) and icon.ico from the flat icon (rsvg-convert),
and icon.icns through iconutil, from Apple's ictool rendering of the .icon document when Xcode's Icon Composer is
installed (the real macOS rendition), else from the flat icon.
"""

import argparse
import math
import shutil
import struct
import subprocess
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BRAND = ROOT / "ui" / "brand"
SRC = BRAND / "source"
ICONS = ROOT / "src-tauri" / "icons"
ICTOOL = Path("/Applications/Xcode.app/Contents/Applications/Icon Composer.app/Contents/Executables/ictool")

# the icon's colours (light) and their dark-appearance layers (BenchAnalyst-blue-navy.icon/Assets/*-dark.svg)
LIGHT = {"ground": ("#86CBF5", "#3E8FD6"), "behind": "#CFE7FA", "front": "#FFFFFF", "enzyme": "#173A6B", "edge": "#D2D2D7"}
DARK = {"ground": ("#1B3557", "#0B1726"), "behind": "#8FC4EE", "front": "#E6F3FF", "enzyme": "#8CC4F5", "edge": "#28405F"}


def flat_icon(dark=False):
    """The flat icon, light or dark: the source SVG with the dark layers' colours swapped in."""
    s = (SRC / "benchanalyst-navy-flat.svg").read_text()
    s = s.replace(' width="1024" height="1024"', "")
    if dark:
        for k in ("behind", "front", "enzyme", "edge"):
            s = s.replace(LIGHT[k], DARK[k])
        s = s.replace(LIGHT["ground"][0], DARK["ground"][0]).replace(LIGHT["ground"][1], DARK["ground"][1])
    return s


def blob(cx, cy, r, lobes=7, amp=0.085, n=96):
    """The enzyme as a soft lobed blob (the protein in the icon, simplified)."""
    pts = []
    for i in range(n):
        t = 2 * math.pi * i / n
        rr = r * (1 + amp * math.cos(lobes * t + 0.5) + 0.035 * math.cos(3 * t + 1.2))
        pts.append(f"{cx + rr * math.cos(t):.2f} {cy + rr * math.sin(t):.2f}")
    return "M" + " L".join(pts) + "Z"


# the small mark's own colours: the ground a shade deeper at the top than the icon's, so the pale chain still shows at
# 16 px; the chains a touch lighter
SMALL = {False: {"ground": ("#74BDF0", "#3A88D0"), "behind": "#DCEFFC", "front": "#FFFFFF", "enzyme": "#173A6B"},
         True: {"ground": ("#1B3557", "#0B1726"), "behind": "#8FC4EE", "front": "#E6F3FF", "enzyme": "#8CC4F5"}}


def small_mark(dark=False):
    """The simplified mark on a 32-unit grid: the two chains run zipped (side by side) up from the lower left to the
    enzyme and part there, one up to the top right and one out to the right. Strokes of 3 units stay 1.5 px wide at
    16 px, where the zipped pair reads as one stem."""
    c = SMALL[dark]
    g0, g1 = c["ground"]
    gid = "bam-g-dark" if dark else "bam-g"
    return f"""<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 32 32" width="32" height="32">
<defs><linearGradient id="{gid}" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="{g0}"/><stop offset="1" stop-color="{g1}"/></linearGradient></defs>
<rect width="32" height="32" rx="7.5" fill="url(#{gid})"/>
<g fill="none" stroke-linecap="round" stroke-linejoin="round" stroke-width="3">
<path stroke="{c['behind']}" d="M4.8 26.4 L 13.2 18 C 15.6 15.4, 19.6 9.4, 23.2 5"/>
<path stroke="{c['front']}" d="M7.2 28.8 L 15.4 20.6 C 18.4 17.6, 23.2 15, 27.6 14.4"/>
</g>
<path fill="{c['enzyme']}" d="{blob(15.2, 17.4, 5.3)}"/>
</svg>
"""


def write_svgs():
    (BRAND / "benchanalyst-icon.svg").write_text(flat_icon())
    (BRAND / "benchanalyst-icon-dark.svg").write_text(flat_icon(dark=True))
    (BRAND / "benchanalyst-mark.svg").write_text(small_mark())
    (BRAND / "benchanalyst-mark-dark.svg").write_text(small_mark(dark=True))
    print("wrote", ", ".join(p.name for p in sorted(BRAND.glob("*.svg"))))


def render(svg, size, out):
    subprocess.run(["rsvg-convert", "-w", str(size), "-h", str(size), str(svg), "-o", str(out)], check=True)


def ico(pngs, out):
    """A Windows .ico holding PNG images (Vista and later read PNG entries)."""
    data = [p.read_bytes() for p in pngs]
    sizes = [int(p.stem.split("-")[-1]) for p in pngs]
    head = struct.pack("<HHH", 0, 1, len(data))
    off = 6 + 16 * len(data)
    dirs, blobs = b"", b""
    for sz, d in zip(sizes, data):
        dirs += struct.pack("<BBBBHHII", sz % 256, sz % 256, 0, 0, 1, 32, len(d), off + len(blobs))
        blobs += d
    out.write_bytes(head + dirs + blobs)


def write_tauri():
    flat = BRAND / "benchanalyst-icon.svg"
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        for size, name in ((32, "32x32.png"), (128, "128x128.png"), (256, "128x128@2x.png"), (512, "icon.png")):
            render(flat, size, ICONS / name)
        parts = []
        for sz in (16, 24, 32, 48, 64, 128, 256):
            p = tmp / f"ico-{sz}.png"
            render(BRAND / "benchanalyst-mark.svg" if sz <= 32 else flat, sz, p)
            parts.append(p)
        ico(parts, ICONS / "icon.ico")
        iconset = tmp / "icon.iconset"
        iconset.mkdir()
        doc = SRC / "BenchAnalyst-blue-navy.icon"
        use_ictool = ICTOOL.exists()
        for base in (16, 32, 128, 256, 512):
            for scale in (1, 2):
                name = f"icon_{base}x{base}{'@2x' if scale == 2 else ''}.png"
                out = iconset / name
                if use_ictool:
                    subprocess.run([str(ICTOOL), str(doc), "--export-image", "--output-file", str(out), "--platform", "macOS",
                                    "--rendition", "Default", "--width", str(base), "--height", str(base), "--scale", str(scale)],
                                   check=True, capture_output=True)
                else:
                    render(BRAND / "benchanalyst-mark.svg" if base * scale <= 32 else flat, base * scale, out)
        subprocess.run(["iconutil", "-c", "icns", str(iconset), "-o", str(ICONS / "icon.icns")], check=True)
        print("wrote the Tauri icons", "(icns rendered by ictool)" if use_ictool else "(icns from the flat icon)")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--tauri", action="store_true", help="also regenerate desktop/src-tauri/icons")
    args = ap.parse_args()
    write_svgs()
    if args.tauri:
        if not shutil.which("rsvg-convert"):
            raise SystemExit("rsvg-convert is needed (brew install librsvg)")
        write_tauri()


if __name__ == "__main__":
    main()
