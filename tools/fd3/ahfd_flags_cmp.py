#!/usr/bin/env python3
"""ahfd_flags_cmp.py — 1.82 (notes/stage_fd3.md 25): AHFD mit Flags 9 (Original) gegen Flags 1 (Patch AFL1) im Emulator.
Prueft: Patchstelle im Image, AHIP-Konfiguration (cfg0/cfg1/Tabelle), Gesichter (Box/Yaw/Konfidenz/ID) ueber Frontal- und
Yaw-Klassen inkl. Tracking ohne HW-Kandidat. Erwartet: nur cfg0+4 Bit 3, Augen und Roll unterscheiden sich.
  PYTHONPATH=build/pytools:build/pylib python3 tools/fd3/ahfd_flags_cmp.py     (aus dem Repo-Wurzelverzeichnis, ~2 min)"""
import struct, sys
sys.path.insert(0, "tools/fd3")
import numpy as np
from ahfd_emu import AHFD, IMG, ROM, u32
from bioid_frame import load, embed

img = open(IMG, "rb").read()
# Patchstelle: mov r1,#9 ; naechster bl -> FUN_028339f0 (Flags-Setter der FDS-Konfiguration)
assert img[0x027522AC - ROM:0x027522B0 - ROM] == bytes.fromhex("0910a0e3"), "Originalbytes AFL1"
nx = [u32(img, 0x027522AC - ROM + 4 * k) for k in range(1, 4)]
bl = next(w for w in nx if w >> 24 == 0xEB)
k = nx.index(bl) + 1
tgt = 0x027522AC + 4 * k + 8 + (((bl & 0xFFFFFF) ^ 0x800000) - 0x800000) * 4
assert tgt == 0x028339F0, hex(tgt)
assert all((w >> 12) & 0xF != 1 or w >> 24 == 0xEB for w in nx[:k - 1]), "r1 zwischen mov und bl ueberschrieben"

A9, A1 = AHFD(flags=9), AHFD(flags=1)
def iface(A):
    w = struct.unpack("<3I", A.rd(A.iface, 12))
    return A.rd(w[0], 0x6C), A.rd(w[1], 0x7C), A.rd(w[2], 0x400)
(c09, c19, t9), (c01, c11, t1) = iface(A9), iface(A1)
d0 = [(o, u32(c09, o), u32(c01, o)) for o in range(0, 0x6C, 4) if c09[o:o + 4] != c01[o:o + 4]]
assert d0 == [(4, 0x19, 0x11)], d0
assert c19 == c11 and t9 == t1 and A9.scales == A1.scales and A9.win == A1.win
print("AHIP-Konfiguration: nur cfg0+4 0x19 -> 0x11 (Bit 3 = 2x-Ebene) OK")

rng = np.random.default_rng(3)
n = both = eyes9 = eyes1 = rolld = 0
i9 = i1 = 0
key = lambda f: tuple((g["x"], g["y"], g["w"], g["h"], g["yaw"], g["conf"], g["id"]) for g in f)
for idx in range(0, 40):
    im, eL, eR = load(idx)
    for iod, cls in ((20, 0), (34, 0), (56, 0), (18, 20), (18, 52)):
        A9.reset(); A1.reset()
        dx, dy = rng.integers(-3, 4, 2)
        for fr in range(6):
            y, _, _ = embed(im, eL, eR, iod, 160 + dx * fr, 80 + dy)
            si = A9.scale_index_for(2.1 * iod)
            c = [] if fr == 4 else [A9.make_cand(160 + dx * fr, 80 + dy + 0.45 * iod, si + k, cls=cls) for k in (0, -1, 1)]
            r9, f9, s9 = A9.detect(y, c); r1, f1, s1 = A1.detect(y, c)
            assert r9 == r1 and key(f9) == key(f1), (idx, iod, cls, fr)
            n += 1; i9 += s9["insn"]; i1 += s1["insn"]
            if f9:
                both += 1; eyes9 += f9[0]["eye1"][2] > 0; eyes1 += any(v for g in f1 for v in g["eye1"] + g["eye2"])
                rolld += f9[0]["roll"] != f1[0]["roll"]
assert eyes1 == 0 and eyes9 > both // 2
print(f"{n} Detect-Laeufe, {both} mit Gesicht: Box/Yaw/Konfidenz/ID identisch; Augen Flags 9 {eyes9}, Flags 1 {eyes1}; "
      f"Roll abweichend {rolld} (Flags 1: Roll der Kandidatenklasse); Insn je Lauf {i9 // n} -> {i1 // n}")
print("ahfd_flags_cmp OK")
