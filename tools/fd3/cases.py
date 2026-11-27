#!/usr/bin/env python3
"""
cases.py — Testfaelle fuer den Augen-Lokalisierer aus BioID (echte Bilder, echte Augenwahrheit).

Ein Fall = (img u8, Gesichtsbox (x,y,w,h), Wahrheit ((x0,y0),(x1,y1)) in Bild-Reihenfolge, Meta).
Bedingungen (alles aus dem Originalbild erzeugt, Wahrheit mittransformiert):
  iod   : Ziel-Augenabstand in px (Skalierung des ganzen Bildes; <= nativ: Flaechenmittel, > nativ: bikubisch)
          FD-Groesse ~ 12..30 px, nativ BioID ~ 37..90 (Median 51), "Hauptframe" ~ 100 (2x hochskaliert,
          enthaelt KEINE zusaetzlichen Details -> wirkt wie leichte Unschaerfe)
  blur  : Gauss-sigma relativ zum Augenabstand (0.03 IOD ~ 0.3 Irisradien)
  roll  : Kopfneigung in Grad (Bild um die Gesichtsmitte gedreht; Box = gedrehte Mitte, gleiche Groesse)
  boff  : max. Boxversatz je Achse (Anteil w), gleichverteilt;  bscl : max. Skalenfehler (Faktor 1 +- bscl)
  box   : 'ff' = PICO-facefinder-Box (unabhaengig), 'ahfd' = build/fd3/ahfd_baseline.csv falls vorhanden
Negativfaelle: Box gleicher Groesse an Stellen ohne Gesicht (Hintergrund desselben Bildes).
AHFD-Vergleich: load_ahfd()/ahfd_frame() (gleiche FD-Rahmen wie die Herstellerbibliothek im Emulator).
"""
import csv, math, sys
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(ROOT / "tools" / "eye2"))
import bioid                                  # noqa: E402
from synth_eye import gauss_blur              # noqa: E402

AHFD_CSV = ROOT / "build" / "fd3" / "ahfd_baseline.csv"


def load_ahfd():
    """Ergebnisse der Herstellerbibliothek (paralleler Agent, tools/fd3/eval_bioid.py, AHFD im Emulator):
    build/fd3/ahfd_baseline.csv, eine Zeile je Frame. BioID-Bild in 320x178-FD-Rahmen eingebettet
    (bioid_frame.embed: Augenabstand iod_fd, Augenmitte (cx_fd + shift_x, cy_fd), Rauschen sigma 'noise').
    Rueckgabe: Liste dict(img, iod, cx, cy, noise, face (x,y,w,h) | None, eyes ((x,y),(x,y)) | None, truth)."""
    if not AHFD_CSV.exists():
        return []
    out = []
    f = lambda r, k: float(r[k]) if r.get(k) not in ("", None) else None
    for r in csv.DictReader(AHFD_CSV.open()):
        try:
            face = None
            if r.get("face_w") and float(r["face_w"]) > 0:
                face = (f(r, "face_x"), f(r, "face_y"), f(r, "face_w"), f(r, "face_h"))
            eyes = None
            if r.get("eye1_w") and r.get("eye2_w") and float(r["eye1_w"]) > 0 and float(r["eye2_w"]) > 0:
                e1 = (f(r, "eye1_x") + f(r, "eye1_w") / 2, f(r, "eye1_y") + f(r, "eye1_h") / 2)
                e2 = (f(r, "eye2_x") + f(r, "eye2_w") / 2, f(r, "eye2_y") + f(r, "eye2_h") / 2)
                eyes = (e1, e2)
            out.append(dict(img=int(r["img"]), iod=float(r["iod_fd"]), cx=float(r["cx_fd"]) + float(r["shift_x"]),
                            cy=float(r["cy_fd"]), noise=float(r["noise"]), frame=int(r["frame"]), phase=r["phase"],
                            face=face, eyes=eyes,
                            truth=_truth(r, f)))
        except (KeyError, ValueError, TypeError):
            continue
    return out


def _truth(r, f):
    """Wahrheit in Bild-Reihenfolge; Spaltennamen je nach Stand der Datei (true_eyeL_* = true_imgleft_*)."""
    if "true_imgleft_x" in r:
        return ((f(r, "true_imgleft_x"), f(r, "true_imgleft_y")), (f(r, "true_imgright_x"), f(r, "true_imgright_y")))
    return ((f(r, "true_eyeL_x"), f(r, "true_eyeL_y")), (f(r, "true_eyeR_x"), f(r, "true_eyeR_y")))


def ahfd_frame(rec):
    """FD-Rahmen eines AHFD-Datensatzes nachbauen (gleiche Geometrie; Rauschen neu gezogen)."""
    sys.path.insert(0, str(HERE))
    from bioid_frame import load, embed          # vom parallelen Agenten, nur gelesen
    im, eL, eR = load(rec["img"])
    y, pL, pR = embed(im, eL, eR, rec["iod"], rec["cx"], rec["cy"], 320, 178, noise=rec["noise"],
                      rng=np.random.default_rng(rec["img"] * 100 + rec["frame"]))
    return y, (pL, pR)


def _resize(img, f):
    from PIL import Image
    H, W = img.shape
    nw, nh = max(8, int(round(W * f))), max(8, int(round(H * f)))
    im = Image.fromarray(img)
    im = im.resize((nw, nh), Image.BOX if f <= 1 else Image.BICUBIC)
    return np.array(im), nw / W, nh / H


def _rotate(img, ang, cx, cy):
    """Bild um (cx,cy) um ang Grad drehen (positiv = gegen Uhrzeigersinn im Bild). Rueckgabe img, Punkt-Abb."""
    from PIL import Image
    a = math.radians(ang)
    ca, sa = math.cos(a), math.sin(a)
    # Ausgabepunkt p -> Eingabepunkt q = R^-1 (p - c) + c ; R = [[ca, sa], [-sa, ca]] (y nach unten)
    A = (ca, -sa, cx - ca * cx + sa * cy, sa, ca, cy - sa * cx - ca * cy)
    out = Image.fromarray(img).transform(img.shape[::-1], Image.AFFINE, A, resample=Image.BILINEAR,
                                         fillcolor=int(np.median(img)))

    def fwd(x, y):
        dx, dy = x - cx, y - cy
        return cx + ca * dx + sa * dy, cy - sa * dx + ca * dy
    return np.array(out), fwd


def make_case(i, face, iod=None, blur=0.0, roll=0.0, boff=0.0, bscl=0.0, rng=None, neg=False, eyes=None):
    rng = rng or np.random.default_rng(i)
    img = bioid.load_img(i)
    e0, e1 = eyes or bioid.load_eyes(i)
    x, y, w, h = face[:4]
    if roll:
        cx, cy = x + w / 2, y + h / 2
        img, fwd = _rotate(img, roll, cx, cy)
        e0, e1 = fwd(*e0), fwd(*e1)
        if e0[0] > e1[0]:
            e0, e1 = e1, e0
    iod0 = math.hypot(e1[0] - e0[0], e1[1] - e0[1])
    if iod:
        f = iod / iod0
        img, fx, fy = _resize(img, f)
        e0, e1 = (e0[0] * fx, e0[1] * fy), (e1[0] * fx, e1[1] * fy)
        x, y, w, h = x * fx, y * fy, w * fx, h * fy
    iodn = math.hypot(e1[0] - e0[0], e1[1] - e0[1])
    if blur:
        img = np.clip(np.round(gauss_blur(img.astype(np.float64), blur * iodn)), 0, 255).astype(np.uint8)
    if bscl:
        s = 1 + rng.uniform(-bscl, bscl)
        x, y, w, h = x + w / 2 * (1 - s), y + h / 2 * (1 - s), w * s, h * s
    if boff:
        x += rng.uniform(-boff, boff) * w
        y += rng.uniform(-boff, boff) * h
    if neg:
        H, W = img.shape
        fx0, fy0, fw, fh = x, y, w, h
        for _ in range(50):
            nx, ny = rng.uniform(0, max(1, W - w)), rng.uniform(0, max(1, H - h))
            if nx + w < fx0 or nx > fx0 + fw or ny + h < fy0 or ny > fy0 + fh or \
                    (abs(nx - fx0) > 0.8 * fw or abs(ny - fy0) > 0.8 * fh):
                x, y = nx, ny
                break
        else:
            return None
    box = (int(round(x)), int(round(y)), max(1, int(round(w))), max(1, int(round(h))))
    return dict(img=np.ascontiguousarray(img), box=box, eyes=(e0, e1), iod=iodn, idx=i)


def eval_pair(pred, eyes):
    """pred: ((x0,y0),(x1,y1)) oder None. Rueckgabe dict e_max/e_mean (rel. IOD) oder None."""
    if pred is None:
        return None
    (a, b), (t0, t1) = pred, eyes
    if a[0] > b[0]:
        a, b = b, a
    iod = math.hypot(t1[0] - t0[0], t1[1] - t0[1])
    d0 = math.hypot(a[0] - t0[0], a[1] - t0[1]) / iod
    d1 = math.hypot(b[0] - t1[0], b[1] - t1[1]) / iod
    return dict(emax=max(d0, d1), emean=(d0 + d1) / 2, d=(d0, d1))


def summarize(errs, n_total):
    """errs: Liste e_max der gefundenen Paare; Fehlende zaehlen als Fehler in den Anteilen."""
    e = np.array(errs) if errs else np.array([np.inf])
    allv = np.concatenate([e, np.full(n_total - len(errs), np.inf)]) if n_total > len(errs) else e
    return dict(n=n_total, found=len(errs) / max(1, n_total),
                med=float(np.median(allv)), p90=float(np.percentile(allv, 90)),
                a05=float(np.mean(allv < 0.05)), a10=float(np.mean(allv < 0.10)), a25=float(np.mean(allv < 0.25)))
