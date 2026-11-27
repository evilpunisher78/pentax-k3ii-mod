#!/usr/bin/env python3
"""
pico_ref.py — Host-Referenz (numpy, float) fuer PICO facefinder und puploc (Markus et al., MIT,
Modelle aus github.com/nenadmarkus/pico bzw. esimov/pigo, liegen als untrusted Daten unter
build/datasets/pico/). Nur Host: liefert unabhaengige Gesichtsboxen fuer BioID und die puploc-Vergleichszahl.

Formate (nachgebaut nach pigo, nur gelesen, nichts ausgefuehrt):
  facefinder: 8 B Kopf, u32 Tiefe, u32 Baumzahl, je Baum (2^d-1)*4 B Tests (int8 r1,c1,r2,c2),
              2^d f32 Blattwerte, f32 Schwelle.
  puploc:     u32 Stufen, f32 Skalenfaktor, u32 Baeume/Stufe, u32 Tiefe, je Baum (2^d-1)*4 B Tests,
              2^d * 2 f32 (dr, dc).
"""
import struct
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
PICO_DIR = ROOT / "build" / "datasets" / "pico"


class FaceFinder:
    def __init__(self, path=PICO_DIR / "facefinder"):
        d = Path(path).read_bytes()
        self.depth, self.ntrees = struct.unpack_from("<II", d, 8)
        pos = 16
        nt = 1 << self.depth
        codes, preds, thr = [], [], []
        for _ in range(self.ntrees):
            c = np.frombuffer(d, np.int8, (nt - 1) * 4, pos).reshape(nt - 1, 4)
            pos += (nt - 1) * 4
            codes.append(np.vstack([np.zeros((1, 4), np.int8), c]))
            preds.append(np.frombuffer(d, "<f4", nt, pos)); pos += 4 * nt
            thr.append(struct.unpack_from("<f", d, pos)[0]); pos += 4
        self.codes = np.stack(codes).astype(np.int64)       # (T, nt, 4)
        self.preds = np.stack(preds).astype(np.float64)     # (T, nt)
        self.thr = np.array(thr)

    def classify(self, img, r, c, s):
        """r, c, s: int-Arrays (Mitte Zeile/Spalte, Groesse). Rueckgabe q je Fenster (-inf = verworfen)."""
        H, W = img.shape
        flat = img.ravel()
        res = np.full(len(r), -np.inf)
        ids = np.arange(len(r))
        r = r.astype(np.int64) * 256; c = c.astype(np.int64) * 256; s = s.astype(np.int64)
        out = np.zeros(len(r))
        nt = 1 << self.depth
        for t in range(self.ntrees):
            idx = np.ones(len(r), np.int64)
            cd = self.codes[t]
            for _ in range(self.depth):
                k = cd[idx]
                r1 = np.clip((r + k[:, 0] * s) >> 8, 0, H - 1); c1 = np.clip((c + k[:, 1] * s) >> 8, 0, W - 1)
                r2 = np.clip((r + k[:, 2] * s) >> 8, 0, H - 1); c2 = np.clip((c + k[:, 3] * s) >> 8, 0, W - 1)
                idx = 2 * idx + (flat[r1 * W + c1] <= flat[r2 * W + c2])
            out += self.preds[t][idx - nt]
            alive = out > self.thr[t]
            if not alive.all():
                r, c, s, out, ids = r[alive], c[alive], s[alive], out[alive], ids[alive]
                if len(ids) == 0:
                    return res
        res[ids] = out - self.thr[-1]
        return res

    def detect(self, img, minsize=60, maxsize=400, scalefactor=1.1, shiftfactor=0.1, qthr=3.0):
        H, W = img.shape
        dets = []
        s = minsize
        while s <= min(maxsize, H, W):
            st = max(1, int(shiftfactor * s))
            rr, cc = np.meshgrid(np.arange(s // 2 + 1, H - s // 2, st), np.arange(s // 2 + 1, W - s // 2, st), indexing="ij")
            rr, cc = rr.ravel(), cc.ravel()
            q = self.classify(img, rr, cc, np.full(len(rr), s))
            for i in np.nonzero(q > 0)[0]:
                dets.append((rr[i], cc[i], s, q[i]))
            s = int(s * scalefactor) if int(s * scalefactor) > s else s + 1
        # Clustern (IoU > 0.2), q summieren (wie pico)
        dets.sort(key=lambda d: -d[3])
        used = [False] * len(dets)
        out = []
        for i, a in enumerate(dets):
            if used[i]:
                continue
            grp = []
            for j, b in enumerate(dets):
                if not used[j] and iou(a, b) > 0.2:
                    used[j] = True
                    grp.append(b)
            n = len(grp)
            out.append((sum(g[0] for g in grp) / n, sum(g[1] for g in grp) / n, sum(g[2] for g in grp) / n,
                        sum(g[3] for g in grp)))
        return [o for o in out if o[3] >= qthr]


def iou(a, b):
    r1, c1, s1 = a[:3]; r2, c2, s2 = b[:3]
    ov = max(0, min(r1 + s1 / 2, r2 + s2 / 2) - max(r1 - s1 / 2, r2 - s2 / 2)) * \
        max(0, min(c1 + s1 / 2, c2 + s2 / 2) - max(c1 - s1 / 2, c2 - s2 / 2))
    return ov / (s1 * s1 + s2 * s2 - ov)


class Puploc:
    def __init__(self, path=PICO_DIR / "puploc"):
        d = Path(path).read_bytes()
        self.stages, = struct.unpack_from("<I", d, 0)
        self.scale, = struct.unpack_from("<f", d, 4)
        self.trees, self.depth = struct.unpack_from("<II", d, 8)
        pos = 16
        nt = 1 << self.depth
        codes, preds = [], []
        for _ in range(self.stages * self.trees):
            codes.append(np.frombuffer(d, np.int8, (nt - 1) * 4, pos).reshape(nt - 1, 4)); pos += (nt - 1) * 4
            preds.append(np.frombuffer(d, "<f4", 2 * nt, pos).reshape(nt, 2)); pos += 8 * nt
        assert pos == len(d)
        self.codes = np.stack(codes).astype(np.int64)    # (S*T, nt-1, 4)
        self.preds = np.stack(preds).astype(np.float64)  # (S*T, nt, 2)

    def localize(self, img, r, c, s, nperturb=31, rng=None, flip=False):
        """r, c = Startpunkt (Zeile, Spalte), s = Startskala (pigo: 0,25*Gesichtsgroesse). Median der Perturbationen."""
        rng = rng or np.random.default_rng(0)
        H, W = img.shape
        flat = img.ravel()
        st = s * (0.925 + 0.15 * rng.random(nperturb))
        rt = r + s * 0.15 * (0.5 - rng.random(nperturb))
        ct = c + s * 0.15 * (0.5 - rng.random(nperturb))
        nt = 1 << self.depth
        sg = -1 if flip else 1
        for i in range(self.stages):
            dr = np.zeros(nperturb); dc = np.zeros(nperturb)
            si = np.round(st).astype(np.int64)
            ri = rt.astype(np.int64); ci = ct.astype(np.int64)
            for j in range(self.trees):
                t = i * self.trees + j
                idx = np.zeros(nperturb, np.int64)
                cd = self.codes[t]
                for _ in range(self.depth):
                    k = cd[idx]
                    r1 = np.clip((256 * ri + k[:, 0] * si) >> 8, 0, H - 1)
                    c1 = np.clip((256 * ci + sg * k[:, 1] * si) >> 8, 0, W - 1)
                    r2 = np.clip((256 * ri + k[:, 2] * si) >> 8, 0, H - 1)
                    c2 = np.clip((256 * ci + sg * k[:, 3] * si) >> 8, 0, W - 1)
                    idx = 2 * idx + 1 + (flat[r1 * W + c1] > flat[r2 * W + c2])
                p = self.preds[t][idx - (nt - 1)]
                dr += p[:, 0]; dc += sg * p[:, 1]
            rt = rt + dr * st
            ct = ct + dc * st
            st = st * self.scale
        return float(np.median(rt)), float(np.median(ct)), float(np.median(st)), \
            float(np.median(np.hypot(rt - np.median(rt), ct - np.median(ct))))
