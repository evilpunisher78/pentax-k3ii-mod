#!/usr/bin/env python3
"""
synth_eye.py — synthetische Augenausschnitte (numpy) fuer das eye2-Testbett.

Masseinheit E = Augenbox-Kante (AHFD: Augenabstand/2). Anatomie (Mittelwerte Erwachsener):
Augenabstand ~63 mm -> E ~31,5 mm; Irisdurchmesser ~11,7 mm -> Irisradius R ~0,186 E;
Lidspalte ~30 x 10 mm -> Halbbreite 0,48 E, Oeffnung ~0,32 E; Braue ~0,5..0,8 E ueber der Pupille.
Das Bild wird mit SS-fachem Supersampling gerendert, dann flaechengemittelt, dann Gauss-unscharf
(3x Box), Rauschen, auf 0..255 gerundet.
"""
import math
import numpy as np


def _boxblur1(a, r, axis):
    if r <= 0:
        return a
    pad = [(0, 0), (0, 0)]
    pad[axis] = (r + 1, r)
    b = np.pad(a, pad, mode="edge")
    cs = np.cumsum(b, axis=axis)
    n = a.shape[axis]
    if axis == 0:
        return (cs[2 * r + 1:2 * r + 1 + n] - cs[:n]) / (2 * r + 1)
    return (cs[:, 2 * r + 1:2 * r + 1 + n] - cs[:, :n]) / (2 * r + 1)


def gauss_blur(a, sigma):
    """Gauss ~ 3 Boxfilter (Wells); sigma in Pixeln."""
    if sigma < 0.3:
        return a
    r = max(1, int(round(math.sqrt(sigma * sigma + 0.25) - 0.5)))   # 3 Paesse: var = r*(r+1)
    for _ in range(3):
        a = _boxblur1(a, r, 0)
        a = _boxblur1(a, r, 1)
    return a


def rand_params(rnd, kind="open"):
    """Zufaellige Szene. kind: open | closed | none."""
    skin = rnd.choice([rnd.uniform(140, 210), rnd.uniform(140, 210), rnd.uniform(60, 110)])
    dark_skin = skin < 120
    P = dict(
        kind=kind,
        skin=skin,
        shade=rnd.uniform(-0.25, 0.25),          # linearer Helligkeitsverlauf ueber E (relativ)
        socket=rnd.uniform(0.0, 0.25),           # Augenhoehlenschatten (relativ)
        sclera=min(245, max(skin * rnd.uniform(0.95, 1.3), rnd.uniform(150, 235) if not dark_skin else rnd.uniform(140, 210))),
        iris=rnd.choice([rnd.uniform(25, 70), rnd.uniform(25, 70), rnd.uniform(70, 130)]),  # braun / hell
        pupil=rnd.uniform(5, 25),
        R=0.186 * rnd.uniform(0.9, 1.1),
        pup=rnd.uniform(0.3, 0.6),
        gx=rnd.uniform(-0.45, 0.45), gy=rnd.uniform(-0.25, 0.15),   # Blickrichtung (Anteil Spielraum)
        open=rnd.uniform(0.55, 1.15) if kind == "open" else 0.0,
        halfw=0.48 * rnd.uniform(0.9, 1.1),
        lash=rnd.uniform(15, 70), lashw=rnd.uniform(0.02, 0.06),
        glint=rnd.random() < 0.8, glint_r=rnd.uniform(0.08, 0.22), glint_lv=rnd.uniform(200, 255),
        glint_dx=rnd.uniform(-0.5, 0.5), glint_dy=rnd.uniform(-0.5, 0.2),
        brow=rnd.random() < 0.85, brow_y=-rnd.uniform(0.5, 0.8), brow_x=rnd.uniform(-0.15, 0.2),
        brow_hw=rnd.uniform(0.5, 0.75), brow_hh=rnd.uniform(0.06, 0.15), brow_lv=rnd.uniform(20, 110),
        glasses=rnd.random() < 0.3, gl_t=rnd.uniform(0.03, 0.12), gl_lv=rnd.uniform(10, 70),
        gl_hw=rnd.uniform(0.75, 0.95), gl_hh=rnd.uniform(0.45, 0.6), gl_dy=rnd.uniform(-0.05, 0.1),
        hair=rnd.random() < 0.2, hair_side=rnd.choice([-1, 1]), hair_x=rnd.uniform(0.7, 1.1), hair_lv=rnd.uniform(10, 50),
        roll=rnd.uniform(-0.35, 0.35) if rnd.random() < 0.5 else 0.0,
        side=rnd.choice([-1, 1]),                 # Nasenseite (Augenwinkel, Schatten)
    )
    if kind == "none":
        P["brow"] = rnd.random() < 0.5
    return P


def render(P, E, W, H, ex, ey, sigma=0.0, noise=0.0, rnd=None, ss=2):
    """Rendert Bild W x H (uint8) mit Augenmitte (Lidspalte) bei (ex, ey) Pixel.
    Rueckgabe (img uint8 HxW, iris_center (x,y) in Pixel (kontinuierlich, Pixel i = [i,i+1)), R_px)."""
    ys, xs = np.mgrid[0:H * ss, 0:W * ss].astype(np.float64)
    xs = (xs + 0.5) / ss
    ys = (ys + 0.5) / ss
    cr, sr = math.cos(P["roll"]), math.sin(P["roll"])
    X = ((xs - ex) * cr + (ys - ey) * sr) / E       # augenfeste Koordinaten in E
    Y = (-(xs - ex) * sr + (ys - ey) * cr) / E
    img = np.full(X.shape, float(P["skin"]))
    img *= 1 + P["shade"] * X
    img *= 1 - P["socket"] * np.exp(-((X / 0.7) ** 2 + (Y / 0.45) ** 2))
    # Haare (Rand) - in Bildkoordinaten (nicht gedreht)
    if P["hair"]:
        hx = (xs - ex) / E * P["hair_side"]
        img = np.where(hx > P["hair_x"], P["hair_lv"], img)
    # Braue
    if P["brow"]:
        bx = (X - P["brow_x"]) / P["brow_hw"]
        by = (Y - P["brow_y"] - 0.12 * bx * bx) / P["brow_hh"]
        m = bx * bx + by * by
        a = np.clip((1.2 - m) / 0.4, 0, 1)            # weiche Kante
        img = img * (1 - a) + P["brow_lv"] * a
    hw = P["halfw"]
    t = np.clip(1 - (X / hw) ** 2, 0, None)
    up = -0.20 * P["open"] * t * 1.0                   # oberes Lid (negativ = oben)
    lo = 0.13 * P["open"] * t
    R = P["R"]
    # Irismitte im Spielraum der Lidspalte
    icx = P["gx"] * (hw - R)
    icy = P["gy"] * 0.1 + 0.02
    inside = (Y > up) & (Y < lo) & (np.abs(X) < hw)
    if P["kind"] == "open":
        eye = np.full(X.shape, float(P["sclera"]))
        eye *= 1 - 0.25 * np.exp(-(((X + P["side"] * hw) / 0.15) ** 2))     # Augenwinkel dunkler
        d = np.hypot(X - icx, Y - icy)
        eye = np.where(d < R, P["iris"] * (0.85 + 0.3 * np.clip(d / R, 0, 1)), eye)  # Limbus dunkler Rand-Effekt umgekehrt
        eye = np.where(d < R * P["pup"], P["pupil"], eye)
        if P["glint"]:
            gd = np.hypot(X - icx - P["glint_dx"] * R * 0.5, Y - icy - P["glint_dy"] * R * 0.5)
            eye = np.where(gd < P["glint_r"] * R, P["glint_lv"], eye)
        # Schatten des Oberlids auf dem Auge
        eye *= 1 - 0.3 * np.clip(1 - (Y - up) / 0.06, 0, 1)
        img = np.where(inside, eye, img)
    # Wimpernlinie / geschlossenes Lid (auch bei "open": oberer Lidrand)
    if P["kind"] in ("open", "closed"):
        lw = P["lashw"]
        lid = up if P["kind"] == "open" else 0.03 * t
        ext = np.abs(X) < hw * 1.08
        ld = np.abs(Y - lid + lw * 0.5)
        a = np.clip(1 - ld / lw, 0, 1) * ext
        img = img * (1 - a) + P["lash"] * a
        if P["kind"] == "open":
            ld2 = np.abs(Y - lo)
            a2 = np.clip(1 - ld2 / (lw * 0.4), 0, 1) * (np.abs(X) < hw) * 0.5
            img = img * (1 - a2) + P["lash"] * 1.5 * a2
    # Brille (abgerundetes Rechteck, Rahmenstaerke gl_t)
    if P["glasses"]:
        qx = np.abs(X) / P["gl_hw"]
        qy = np.abs(Y - P["gl_dy"]) / P["gl_hh"]
        rr = (qx ** 4 + qy ** 4) ** 0.25
        band = np.abs(rr - 1) * min(P["gl_hw"], P["gl_hh"]) < P["gl_t"] * 0.5
        img = np.where(band, P["gl_lv"], img)
    img = img.reshape(H, ss, W, ss).mean(axis=(1, 3))
    img = gauss_blur(img, sigma)
    if noise > 0:
        img = img + np.asarray(rnd.normal(0, noise, img.shape) if hasattr(rnd, "normal") else
                               np.random.default_rng(int(rnd.random() * 2**31)).normal(0, noise, img.shape))
    img = np.clip(np.rint(img), 0, 255).astype(np.uint8)
    # Irismitte zurueck in Bildkoordinaten
    icxp = ex + (icx * cr - icy * sr) * E
    icyp = ey + (icx * sr + icy * cr) * E
    return img, (icxp, icyp), R * E
