#!/usr/bin/env python3
"""
bioid.py — BioID Face Database (1521 PGM 384x286, Augenmitten in .eye) laden + Gesichtsboxen.

Daten: build/datasets/bioid/img/BioID_NNNN.{pgm,eye} (untrusted, nur gelesen). .eye: "LX LY RX RY" mit
L = linkes Auge der Person = rechts im Bild. Wir fuehren Augen in BILD-Reihenfolge: e0 = links im Bild.

Gesichtsboxen (unabhaengig von der Augenwahrheit): PICO facefinder (pico_ref.py), staerkste Detektion,
Box = Mitte +- s/2. Cache build/fd3/bioid_faces.csv (name,x,y,w,h,q; leer = nicht gefunden).
  PYTHONPATH=build/pytools python3 tools/fd3/bioid.py --faces      # Cache bauen (32 Prozesse, ~1 min)

Split (fest, fuer Tuning/Training): dev = Index < 760, test = Index >= 760 (BioID ist grob nach Sitzung/
Person sortiert -> Personen ueberlappen teilweise; ehrlich vermerkt).
"""
import argparse, csv, sys
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent
DATA = ROOT / "build" / "datasets" / "bioid" / "img"
CACHE = ROOT / "build" / "fd3" / "bioid_faces.csv"
N = 1521
SPLIT = 760


def load_img(i):
    from PIL import Image
    return np.array(Image.open(DATA / f"BioID_{i:04d}.pgm").convert("L"))


def load_eyes(i):
    """((x0,y0),(x1,y1)) in kontinuierlichen Pixelkoordinaten (Pixelmitte = i+0.5), Bild-Reihenfolge."""
    t = (DATA / f"BioID_{i:04d}.eye").read_text().split("\n")[1].split()
    lx, ly, rx, ry = map(float, t)
    a, b = (rx + 0.5, ry + 0.5), (lx + 0.5, ly + 0.5)
    return (a, b) if a[0] <= b[0] else (b, a)


def _face(i):
    sys.path.insert(0, str(HERE))
    import pico_ref
    ff = _face.ff = getattr(_face, "ff", None) or pico_ref.FaceFinder()
    d = ff.detect(load_img(i), minsize=60, maxsize=286)
    if not d:
        return i, None
    r, c, s, q = max(d, key=lambda x: x[3])
    return i, (c - s / 2, r - s / 2, s, s, q)


def faces():
    out = {}
    if CACHE.exists():
        for row in csv.reader(CACHE.open()):
            if row[0] == "name":
                continue
            i = int(row[0][6:10])
            out[i] = tuple(map(float, row[1:6])) if row[1] else None
    return out


def build_faces():
    from multiprocessing import Pool
    CACHE.parent.mkdir(parents=True, exist_ok=True)
    with Pool(32) as p:
        res = sorted(p.map(_face, range(N)))
    with CACHE.open("w") as f:
        f.write("name,x,y,w,h,q\n")
        for i, b in res:
            f.write(f"BioID_{i:04d}," + (",".join(f"{v:.2f}" for v in b) if b else ",,,,") + "\n")
    print(f"{sum(b is not None for _, b in res)}/{N} Gesichter -> {CACHE}")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--faces", action="store_true")
    a = ap.parse_args()
    if a.faces:
        build_faces()
