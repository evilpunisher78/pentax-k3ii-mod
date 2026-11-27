#!/usr/bin/env python3
"""
eval_bioid.py — AHFD-Basislinie auf BioID (eingebettet in 320x178-FD-Rahmen).

AHIP-Hardware-Kandidaten werden SIMULIERT ("HW-Orakel"): pro Frame ein Kandidat (Klasse 0 =
frontal/aufrecht) an Augenmitte + 0.45*IOD nach unten, Skala naechste zu 2.1*IOD, Positions-
Jitter gleichverteilt +-JIT*Groesse. Gemessen wird damit die SOFTWARE-Stufe (Verifikation,
Merge, Tracking, Augensuche) — nicht die Trefferquote des HW-Scans.

Sequenz je (Bild, Groesse): Frames 0..NDET-1 mit Kandidat und frischem Rauschen (sigma NOISE),
danach NTRK Frames ohne Kandidat, Bild je Frame um +1 px nach rechts verschoben (Tracking-Pfad).
Zusaetzlich FP-Test: NFP Kandidaten an gesichtsfernen Zufallsorten (frischer Detektor je Kandidat).

Ausgabe: build/fd3/ahfd_baseline.csv (eine Zeile pro Frame), build/fd3/ahfd_fp.csv,
         Zusammenfassung auf stdout.
Reproduktion: PYTHONPATH=build/pytools:build/pylib python3 tools/fd3/eval_bioid.py [--n N]
"""
import argparse, csv, os, sys, time
import numpy as np
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from ahfd_emu import AHFD
from bioid_frame import load, embed

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..")
OUT = os.path.join(ROOT, "build", "fd3")
W, H = 320, 178
IODS = [8, 12, 16, 24, 36]
NDET, NTRK, NOISE, JIT, NFP = 5, 3, 2.0, 0.08, 2
CY_K, SZ_K = 0.45, 2.1


def eye_c(b):
    return (b[0] + b[2] / 2, b[1] + b[3] / 2) if b[2] > 0 else None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--n", type=int, default=1521)
    ap.add_argument("--step", type=int, default=1)
    a = ap.parse_args()
    os.makedirs(OUT, exist_ok=True)
    fcsv = open(os.path.join(OUT, "ahfd_baseline.csv"), "w", newline="")
    wr = csv.writer(fcsv)
    wr.writerow(["img", "iod_fd", "cx_fd", "cy_fd", "noise", "seed", "frame", "phase", "shift_x",
                 "cand_cx", "cand_cy", "cand_size", "rc", "nfaces",
                 "face_x", "face_y", "face_w", "face_h", "conf", "roll", "yaw", "track_id",
                 "eye1_x", "eye1_y", "eye1_w", "eye1_h", "eye2_x", "eye2_y", "eye2_w", "eye2_h",
                 "true_eyeL_x", "true_eyeL_y", "true_eyeR_x", "true_eyeR_y", "insn", "mem_insn"])
    fp = open(os.path.join(OUT, "ahfd_fp.csv"), "w", newline="")
    fpw = csv.writer(fp)
    fpw.writerow(["img", "cand_cx", "cand_cy", "cand_size", "rc", "nfaces", "insn"])
    t0 = time.time()
    ref = AHFD()
    for idx in range(0, a.n, a.step):
        im, eL, eR = load(idx)       # eL = bildlinks, eR = bildrechts
        rng = np.random.default_rng(idx)
        for iod in IODS:
            size_t = SZ_K * iod
            si = ref.scale_index_for(size_t)
            s = ref.size_of(si)
            half = s / 2 + 2
            cx = rng.uniform(half + 0.5 * iod, W - half - 0.5 * iod - NTRK)
            cy = rng.uniform(half, H - half - CY_K * iod) if H - half - CY_K * iod > half else H / 2
            A = AHFD()
            seed = int(rng.integers(1 << 30))
            nrng = np.random.default_rng(seed)
            for fr in range(NDET + NTRK):
                shift = 0 if fr < NDET else fr - NDET + 1
                y, pL, pR = embed(im, eL, eR, iod, cx + shift, cy, W, H, noise=NOISE, rng=nrng)
                if fr < NDET:
                    jx, jy = nrng.uniform(-JIT, JIT, 2) * s
                    ccx, ccy = int(round(cx + jx)), int(round(cy + CY_K * iod + jy))
                    cands = [A.make_cand(ccx, ccy, si)]
                    phase = "det"
                else:
                    ccx = ccy = -1
                    cands = []
                    phase = "trk"
                rc, faces, st = A.detect(y, cands)
                # Gesicht, das der Wahrheit am naechsten ist
                f = None
                if faces:
                    mx, my = (pL[0] + pR[0]) / 2, (pL[1] + pR[1]) / 2
                    f = min(faces, key=lambda q: (q["x"] + q["w"] / 2 - mx) ** 2 + (q["y"] + q["h"] / 2 - my) ** 2)
                row = [idx, iod, round(cx, 2), round(cy, 2), NOISE, seed, fr, phase, shift,
                       ccx, ccy, s if cands else -1, rc, len(faces)]
                if f:
                    row += [round(f[k], 3) for k in ("x", "y", "w", "h")] + [f["conf"], f["roll"], f["yaw"], f["id"]]
                    row += [round(v, 3) for v in f["eye1"]] + [round(v, 3) for v in f["eye2"]]
                else:
                    row += [""] * 16
                row += [round(pL[0], 3), round(pL[1], 3), round(pR[0], 3), round(pR[1], 3), st["insn"], st["mem"]]
                wr.writerow(row)
        # FP-Test: Kandidaten fern vom Gesicht (iod 24, Gesicht mittig)
        iod = 24
        y, pL, pR = embed(im, eL, eR, iod, W / 2, H / 2 - 10, W, H, noise=NOISE, rng=rng)
        mx, my = W / 2, H / 2 - 10 + CY_K * iod
        k = 0
        while k < NFP:
            si = int(rng.integers(0, len(ref.scales)))
            s = ref.size_of(si)
            if s >= H:
                continue
            ccx = rng.uniform(s / 2, W - s / 2)
            ccy = rng.uniform(s / 2, H - s / 2)
            if abs(ccx - mx) < (s + 2.1 * iod) / 2 + 4 and abs(ccy - my) < (s + 2.1 * iod) / 2 + 4:
                continue
            A = AHFD()
            rc, faces, st = A.detect(y, [A.make_cand(int(ccx), int(ccy), si)])
            fpw.writerow([idx, int(ccx), int(ccy), s, rc, len(faces), st["insn"]])
            k += 1
        if idx % 50 == 0:
            print(f"{idx} {time.time() - t0:.0f}s", flush=True)
            fcsv.flush(); fp.flush()
    fcsv.close(); fp.close()


if __name__ == "__main__":
    main()
