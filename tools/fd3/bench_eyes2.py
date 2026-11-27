#!/usr/bin/env python3
"""
bench_eyes2.py — eye_locate (C, Host-Build) auf dem neuen Validierungs-/Testsplit (build/fd3/eyedata, prep_eyedata.py),
mehrere Modelle nebeneinander, Aufschluesselung nach Brille / Yaw / Neigung / Quelle, Fehlalarme auf Boxen ohne
Gesicht und Bestaetigungskurve ueber conf_thr (notes/fd3_model_training.md).

  PYTHONPATH=build/pytools python3 -P tools/fd3/bench_eyes2.py --split test \
        --models A=build/fd3/eye_model_A.h,N=tools/fd3/eye_model_N.h [--conds 0,1,2] [--thr 64] [--curve]

Fall: Ausschnitt (Ebene 0, IOD <= 72) -> Bedingung (Ziel-IOD, Zusatzneigung, Unschaerfe) -> Gesichtsbox in
AHFD-Konvention aus der Wahrheit (Box w = 2 IOD/cos(yaw), Mitte 0,5 IOD0 unter der Augenlinie im Gesichtsrahmen,
Kopfmitte 0,3 IOD0 sin(yaw) gegen die Nasenrichtung) + Streuung wie AHFD auf BioID gemessen (sigma 0,06 IOD,
Skala sigma 0,05) bzw. Boxfehler-Bedingung. eye_locate mit ex/ey/uq_q8 = 123/65/64, np 15, conf_thr 0 (Rohwert),
Bestaetigung = beide conf >= thr (Python) -> Kurve ohne Neulauf.
Fehler e_max / IOD. "fb" = Fehlbestaetigung = bestaetigt und e_max > 0,10. FA = bestaetigtes Paar auf Nicht-Gesicht.
"""
import argparse, math, sys
from multiprocessing import Pool
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(ROOT / "tools" / "eye2"))
DATA = ROOT / "build" / "fd3" / "eyedata"
CONV = dict(ex_q8=123, ey_q8=65, uq_q8=64)

CONDS = [
    ("nativ (IOD<=72), AHFD-artige Box", dict()),
    ("FD IOD 14", dict(iod=14)),
    ("Hauptframe IOD 100", dict(iod=100)),
    ("Box +-20 % / x0,8-1,2", dict(box=0.2)),
    ("Zusatzneigung +-30", dict(roll=30)),
    ("Unschaerfe 0,04 IOD", dict(blur=0.04)),
    ("FD 20 + Neig. 30 + Box 20", dict(iod=20, roll=30, box=0.2)),
    ("Rauschen sigma 5 (FD IOD 20)", dict(iod=20, noise=5)),
]
_G = {}


def _init(models, extra):
    import fd3_host
    _G["libs"] = {k: fd3_host.Lib(model=v) for k, v in models.items()}
    m = np.load(DATA / "meta.npz")
    _G["m"] = {k: m[k] for k in m.files}
    _G["flat"] = np.load(DATA / "store.npy", mmap_mode="r")
    _G["extra"] = extra


def make_case(i, cd, seed):
    from PIL import Image
    import cases
    from synth_eye import gauss_blur
    m, flat = _G["m"], _G["flat"]
    rng = np.random.default_rng(seed)
    n = m["size"][i, 0]
    img = np.asarray(flat[m["base"][i, 0]:m["base"][i, 0] + n * n]).reshape(n, n)
    e = m["eyes"][i]
    e0, e1 = (e[0], e[1]), (e[2], e[3])
    if cd.get("roll"):
        ang = cd["roll"] * (1 if rng.random() < 0.5 else -1)
        img, fwd = cases._rotate(img, ang, n / 2, n / 2)
        e0, e1 = fwd(*e0), fwd(*e1)
        if e0[0] > e1[0]:
            e0, e1 = e1, e0
    iod = math.hypot(e1[0] - e0[0], e1[1] - e0[1])
    if cd.get("iod"):
        f = cd["iod"] / iod
        img, fx, fy = cases._resize(img, f)
        e0, e1 = (e0[0] * fx, e0[1] * fy), (e1[0] * fx, e1[1] * fy)
        iod = math.hypot(e1[0] - e0[0], e1[1] - e0[1])
    if cd.get("blur"):
        img = np.clip(np.round(gauss_blur(img.astype(np.float64), cd["blur"] * iod)), 0, 255).astype(np.uint8)
    if cd.get("noise"):
        img = np.clip(np.round(img + rng.normal(0, cd["noise"], img.shape)), 0, 255).astype(np.uint8)
    yaw = float(np.nan_to_num(m["yaw"][i]))
    iod0 = iod / max(0.6, math.cos(math.radians(yaw)))
    ue = np.array([e1[0] - e0[0], e1[1] - e0[1]]) / iod
    nrm = np.array([-ue[1], ue[0]])
    mid = np.array([(e0[0] + e1[0]) / 2, (e0[1] + e1[1]) / 2])
    bc = mid + ue * (-0.3 * math.sin(math.radians(yaw)) * iod0) + nrm * 0.5 * iod0
    bw = 2 * iod0
    if cd.get("box"):
        b = cd["box"]
        bc = bc + rng.uniform(-b, b, 2) * bw
        bw *= 1 + rng.uniform(-b, b)
    else:
        bc = bc + rng.normal(0, 0.06, 2) * iod
        bw *= 1 + rng.normal(0, 0.05)
    box = (int(round(bc[0] - bw / 2)), int(round(bc[1] - bw / 2)), max(8, int(round(bw))), max(8, int(round(bw))))
    return np.ascontiguousarray(img), box, (e0, e1)


def job(a):
    ci, i, seed = a
    import cases
    img, box, eyes = make_case(i, CONDS[ci][1], seed)
    out = {}
    for k, L in _G["libs"].items():
        st, e = L.locate(img, box, dict(CONV, conf_thr=0, **_G["extra"]))
        ev = cases.eval_pair(((e[0][0], e[0][1]), (e[1][0], e[1][1])), eyes)
        out[k] = (ev["emax"], min(e[0][3], e[1][3]), max(e[0][3], e[1][3]))
    return ci, i, out


def neg_job(a):
    path, x, y, w = a
    from PIL import Image
    img = np.ascontiguousarray(np.asarray(Image.open(path).convert("L")))
    out = {}
    for k, L in _G["libs"].items():
        st, e = L.locate(img, (int(x), int(y), int(w), int(w)), dict(CONV, conf_thr=0, **_G["extra"]))
        out[k] = (min(e[0][3], e[1][3]), max(e[0][3], e[1][3]))
    return out


def groups(m, ids):
    yaw = np.abs(np.nan_to_num(m["yaw"][ids])); roll = np.abs(m["roll"][ids])
    src = list(m["srcnames"])
    G = [("alle", np.ones(len(ids), bool))]
    G += [("Brille (CelebA)", m["glasses"][ids] == 1), ("ohne Brille (CelebA)", (m["glasses"][ids] == 0))]
    G += [("|yaw|<15", yaw < 15), ("yaw 15-30", (yaw >= 15) & (yaw < 30)), ("yaw 30-45", (yaw >= 30) & (yaw < 45)),
          ("|yaw|>=45", yaw >= 45)]
    G += [("|roll|<15", roll < 15), ("roll 15-30", (roll >= 15) & (roll < 30)), ("|roll|>=30", roll >= 30)]
    G += [("verdeckt (COFW/WFLW)", m["occl"][ids] == 1), ("unscharf (WFLW/CelebA)", m["blur"][ids] == 1)]
    G += [(f"Quelle {s}", m["src"][ids] == j) for j, s in enumerate(src)]
    return G


def row(name, e, c, thr, nfa=None):
    if len(e) == 0:
        return None
    g = c >= thr
    fb = np.mean(g & (e > 0.10))
    s = f"{name:26s} {len(e):5d} {np.median(e):6.3f} {np.percentile(e, 90):6.3f} {np.mean(e < .05):5.2f} {np.mean(e < .10):5.2f} " \
        f"{np.mean(e < .25):5.2f} | {np.mean(g):5.2f} {np.median(e[g]) if g.any() else float('nan'):6.3f} " \
        f"{np.mean(e[g] < .10) if g.any() else float('nan'):6.2f} {fb:5.3f}"
    return s


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--split", default="test")
    ap.add_argument("--models", required=True)
    ap.add_argument("--conds", default="0")
    ap.add_argument("--thr", type=int, default=64)
    ap.add_argument("--max", type=int, default=0, help="max. Gesichter (0 = alle)")
    ap.add_argument("--curve", action="store_true")
    ap.add_argument("--groups", default="0", help="Bedingungen mit Aufschluesselung")
    ap.add_argument("--set", action="append", default=[])
    a = ap.parse_args()
    models = dict(s.split("=", 1) for s in a.models.split(","))
    extra = {k: int(v) for k, v in (s.split("=") for s in a.set)}
    m = np.load(DATA / "meta.npz")
    m = {k: m[k] for k in m.files}
    ids = np.nonzero(m["split"] == {"val": 1, "test": 2}[a.split])[0]
    ids = ids[m["src"][ids] != list(m["srcnames"]).index("muct")] if a.split == "test" else ids
    if a.max:
        ids = np.random.default_rng(0).choice(ids, min(a.max, len(ids)), replace=False)
        ids.sort()
    conds = [int(v) for v in a.conds.split(",")]
    jobs = [(ci, int(i), 1000003 * ci + int(i)) for ci in conds for i in ids]
    negs = []
    nf = DATA / f"neg_{a.split}.npy"
    if nf.exists():
        nb = np.load(nf); paths = (DATA / f"neg_{a.split}.txt").read_text().split()
        negs = [(p, x, y, w) for p, (_, x, y, w) in zip(paths, nb)]
    with Pool(32, initializer=_init, initargs=(models, extra)) as p:
        res = p.map(job, jobs, chunksize=8)
        nres = p.map(neg_job, negs, chunksize=8) if negs else []
    print(f"Split {a.split}: {len(ids)} Gesichter, Modelle {models}, Schwelle conf_thr {a.thr}, Zusatz {extra}")
    hdr = f"{'Gruppe':26s} {'n':>5s} {'med':>6s} {'p90':>6s} {'<.05':>5s} {'<.10':>5s} {'<.25':>5s} | {'gef.':>5s} {'e|g':>6s} {'<.1|g':>6s} {'fb':>5s}"
    gsel = [int(v) for v in a.groups.split(",")] if a.groups else []
    for ci in conds:
        R = {i: o for c, i, o in res if c == ci}
        order = np.array([i for i in ids])
        print(f"\n== {CONDS[ci][0]}")
        for k in models:
            e = np.array([R[i][k][0] for i in order]); c = np.array([R[i][k][1] for i in order])
            fa = np.mean([o[k][0] >= a.thr for o in nres]) if nres else float("nan")
            print(f"-- Modell {k}  (FA Nicht-Gesicht {fa:.3f}, n={len(nres)})" if ci == conds[0] else f"-- Modell {k}")
            print(hdr)
            for gname, gm in (groups(m, order) if ci in gsel else [("alle", np.ones(len(order), bool))]):
                r = row(gname, e[gm], c[gm], a.thr)
                if r:
                    print(r)
    if a.curve:
        ci = conds[0]
        R = {i: o for c, i, o in res if c == ci}
        print(f"\nBestaetigungskurve ({CONDS[ci][0]}): thr -> gef. / Fehlbestaetigung (Anteil aller) / fb|g / FA")
        for k in models:
            e = np.array([R[i][k][0] for i in ids]); c = np.array([R[i][k][1] for i in ids])
            nc = np.array([o[k][0] for o in nres]) if nres else np.zeros(0)
            print(f"-- Modell {k}")
            for thr in (1, 16, 32, 48, 64, 80, 96, 112, 128, 144, 160, 176, 192, 208):
                g = c >= thr
                print(f"  thr {thr:3d}: gef. {np.mean(g):5.3f}  fb {np.mean(g & (e > .1)):5.3f}  fb|g "
                      f"{(np.mean(e[g] > .1) if g.any() else 0):5.3f}  FA {(np.mean(nc >= thr) if len(nc) else float('nan')):5.3f}")


if __name__ == "__main__":
    main()
