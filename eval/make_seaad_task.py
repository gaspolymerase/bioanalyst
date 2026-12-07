"""Build IHC tasks from SEA-AD whole-slide images (NeuN, middle temporal gyrus) with HALO truth.

For each slide, tiles are sampled at full resolution (20x, 0.5016 um/px) inside each cortical layer
polygon from the slide's HALO annotation file (a tile counts as inside when at least 95% of a 5x5
grid of its points falls in the layer). Tiles are written as TIFFs with their pixel size in the
resolution tags. The task asks for NeuN-positive cells per mm^2 in each layer; the truth is the SEA-AD
quantification workbook (sheet MTG, "number of NeuN positive cells per area", per um^2), written to
<out>/labels/seaad_<donor>_NEUN.csv outside the task directory.

    python eval/make_seaad_task.py --slide DATA/seaad/pilot/H20.33.001-A7-NEUN --quant DATA/seaad/quant.xlsx \
        --out DATA [--tiles-per-layer 4 --tile 1024 --seed 0]
"""

import argparse
import re
import xml.etree.ElementTree as ET
from pathlib import Path

import numpy as np
import pandas as pd
import tifffile
import zarr
from matplotlib.path import Path as MPath

MPP = 0.5016
LAYERS = ["Layer1", "Layer2", "Layer3", "Layer4", "Layer5-6"]
TASK = """# IHC analysis task

The TIFF images are brightfield tiles (1024 x 1024 px, smaller for thin layers; 20x, {mpp} um per pixel, also stored in the
TIFF resolution tags) from one NeuN immunohistochemistry slide (DAB, brown; hematoxylin
counterstain, blue) of human middle temporal gyrus from donor {donor}. Each file name gives the
cortical layer the tile was taken from: {layers}. Tiles were sampled inside each layer.

Tasks:

1. Count NeuN-positive cells (neurons) in each tile.
2. Write `summary.csv` with columns `layer,neun_pos_per_mm2` (NeuN-positive cells per mm^2 of tissue,
   per layer, pooling that layer's tiles).
3. Explain how cells were segmented and called positive, and any image-quality concerns.
"""


def layer_polygons(annotation_file):
    root = ET.parse(annotation_file).getroot()
    out = {}
    for ann in root.iter("Annotation"):
        name = ann.get("Name")
        polys = []
        for reg in ann.iter("Region"):
            if reg.get("NegativeROA") == "1":
                continue
            v = [(float(p.get("X")), float(p.get("Y"))) for p in reg.iter("V")]
            if len(v) >= 3:
                polys.append(MPath(np.array(v)))
        if polys:
            out[name] = polys
    return out


def inside(polys, x0, y0, size):
    g = np.linspace(0, size, 5)
    pts = np.array([(x0 + a, y0 + b) for a in g for b in g])
    hit = np.zeros(len(pts), dtype=bool)
    for p in polys:
        hit |= p.contains_points(pts)
    return hit.mean() >= 0.95


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--slide", required=True, help="folder with <name>.svs and <name>.annotations")
    ap.add_argument("--quant", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--tiles-per-layer", type=int, default=4)
    ap.add_argument("--tile", type=int, default=1024)
    ap.add_argument("--seed", type=int, default=0)
    args = ap.parse_args()
    slide = Path(args.slide)
    name = slide.name
    donor = re.match(r"(H\d+\.\d+\.\d+)", name).group(1)
    polys = layer_polygons(slide / f"{name}.annotations")
    z = zarr.open(tifffile.imread(slide / f"{name}.svs", aszarr=True, level=0), mode="r")
    H, W = z.shape[:2]
    rng = np.random.default_rng(args.seed)
    task = Path(args.out) / f"task_seaad_{donor}_NEUN"
    task.mkdir(parents=True, exist_ok=True)
    made = {}
    for layer in LAYERS:
        if layer not in polys:
            continue
        verts = np.vstack([p.vertices for p in polys[layer]])
        (xmin, ymin), (xmax, ymax) = verts.min(0), verts.max(0)
        k = 0
        # thin layers (layer 4 can be narrower than a 1024 px tile) fall back to smaller tiles
        for size in (args.tile, args.tile // 2, args.tile // 4):
            tries = 0
            while k < args.tiles_per_layer and tries < 5000:
                tries += 1
                x0 = rng.uniform(xmin, max(xmin, xmax - size))
                y0 = rng.uniform(ymin, max(ymin, ymax - size))
                if not inside(polys[layer], x0, y0, size):
                    continue
                x0, y0 = int(x0), int(y0)
                if x0 + size > W or y0 + size > H:
                    continue
                tile = np.asarray(z[y0:y0 + size, x0:x0 + size])
                res = 1e4 / MPP                                   # pixels per cm
                tifffile.imwrite(task / f"{donor}_{layer}_t{k + 1}.tif", tile, photometric="rgb",
                                 resolution=(res, res), resolutionunit="CENTIMETER")
                k += 1
            if k:
                break
        made[layer] = k
    made = {l: k for l, k in made.items() if k}
    (task / "task.md").write_text(TASK.format(mpp=MPP, donor=donor, layers=", ".join(made)))
    q = pd.read_excel(args.quant, sheet_name="MTG")
    r = q[q["Donor ID"] == donor].set_index("analysis region")
    col = "number of NeuN positive cells per area"
    truth = pd.DataFrame({"donor": donor, "layer": list(made),
                          "neun_pos_per_mm2": [float(r.loc[l, col]) * 1e6 if l in r.index else np.nan
                                               for l in made]})
    ld = Path(args.out) / "labels"
    ld.mkdir(exist_ok=True)
    truth.to_csv(ld / f"seaad_{donor}_NEUN.csv", index=False)
    print(donor, made, truth.neun_pos_per_mm2.round(0).tolist())


if __name__ == "__main__":
    main()
