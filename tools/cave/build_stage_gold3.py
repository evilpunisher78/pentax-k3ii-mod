#!/usr/bin/env python3
"""
build_stage_gold3.py - Stufe 2.92.4 (notes/stage_golden.md 10): 2.92.3 mit GOLD3 statt GOLD2.
Body 2.92.3 (Fotos + Video 240 fps): der Golden-Kasten blinkt im 0,5-s-Takt; dabei verschwinden genau die
deckenden Pixel (Schrift, Leiste, Striche, Alpha 0xFF), der halbtransparente Hintergrund (Alpha 0x8C) und die
Kantenglaettung bleiben. Ebene und Zeichnen selbst laufen unauffaellig (kein Takt im eigenen Code). Die Augenrahmen auf
derselben Ebene nutzen Alpha 0xFE (C_FACE) und blinken nicht; Anzeige-Register 0x404 = 0x001EFFFF (0x1E = 30 Bilder).
  GOLD3    0x02B5A000  statt GOLD2: mod_golden.c + golden_core.c -DGC_AFE (deckend = Alpha 0xFE statt 0xFF)
  VD4A/B               statt VD3A/VD3B (".4")
2.89/2.90/2.92.x bleiben bytegleich (GOLD2 ohne Flag).

  PYTHONPATH=build/pytools:build/pylib python3 tools/cave/build_stage_gold3.py [--entries|--check]
"""
import argparse, struct, subprocess, sys, tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT / "tools/cave"))
sys.path.insert(0, str(ROOT / "tools"))
import build_stage12                            # noqa: E402,F401
import build_stage_golden as GD                 # noqa: E402
import build_stage_public276 as P6              # noqa: E402
import build_stage_devver as DV                 # noqa: E402

ROM = 0x02000000
BASE, NEW = "292.3", "292.4"
DESC = ("C-Blob 2.92.4 (zig, tools/mod/mod_golden.c + golden_core.c -DGC_AFE): wie GOLD2, deckende Pixel des Kastens mit "
        "Alpha 0xFE statt 0xFF (0xFF blinkt am Body auf Ebene 1 im 0,5-s-Takt, wie die Augenrahmen C_FACE)")


def build():
    code, sym = P6.cc("mod_golden.c", "mod_golden.ld", "gold_entry", GD.GOLD_ADDR, ("-DGC_AFE=1",))
    assert len(code) <= GD.GOLD_SLOT, len(code)
    return code, sym


def cave_data_words(code, sym):
    """wie build_stage_golden.selftest_cave_data: Woerter hinter dem Code-Ende, die wie B/BL in den Cave aussehen"""
    from apply_patch import CAVE_LO, CAVE_HI
    end, out = sym["__gold_code_end"], set()
    for k in range(0, len(code) - 3, 4):
        w = struct.unpack_from("<I", code, k)[0]
        if (w >> 25) & 7 == 0b101 and (w >> 28) != 0xF:
            t = (GD.GOLD_ADDR + k + 8 + ((((w & 0xFFFFFF) ^ 0x800000) - 0x800000) << 2)) & 0xFFFFFFFF
            if CAVE_LO <= t < CAVE_HI and not GD.GOLD_ADDR <= t < GD.GOLD_ADDR + len(code):
                out.add(GD.GOLD_ADDR + k)
    return sorted(a for a in out if a >= end)           # Code-Spruenge in den Cave (fw_c5bits) wie bei GOLD2 erlaubt


def entries(code):
    e = {"GOLD3": (GD.GOLD_ADDR, b"\xff" * len(code), code, DESC)}
    return e


def patch_list():
    import build_all
    r = {"GOLD2": "GOLD3", "VD3A": "VD4A", "VD3B": "VD4B"}
    return [r.get(k, k) for k in build_all.STAGES[BASE][2].split(",")]


HOST_MAIN = r"""
#include <stdio.h>
#include <stdlib.h>
#include "golden_core.h"
int main(int argc, char **argv) {
    static uint32_t buf[64 * 160];
    long lat, lon; unsigned long t;
    while (scanf("%ld %ld %lu", &lat, &lon, &t) == 3) {
        for (int i = 0; i < 64 * 160; i++) buf[i] = 0;
        gc_canvas c = {buf, 160, 8, 4, 122, 44};
        int r = gc_draw(&c, (int32_t)lat, (int32_t)lon, (uint32_t)t);
        fwrite(&r, 4, 1, stdout);
        fwrite(buf, 4, 64 * 160, stdout);
    }
    return 0;
}
"""


def host_render(cases, defs):
    tmp = Path(tempfile.mkdtemp())
    (tmp / "m.c").write_text(HOST_MAIN)
    exe = tmp / "m"
    subprocess.run(["gcc", "-O1", *defs, "-I", str(ROOT / "tools/mod"), str(tmp / "m.c"), str(ROOT / "tools/mod/golden_core.c"),
                    "-o", str(exe)], check=True)
    inp = "".join(f"{a} {b} {c}\n" for a, b, c in cases)
    out = subprocess.run([str(exe)], input=inp.encode(), capture_output=True, check=True).stdout
    n = 4 + 4 * 64 * 160
    assert len(out) == n * len(cases)
    return [(struct.unpack_from("<i", out, i * n)[0], struct.unpack_from(f"<{64 * 160}I", out, i * n + 4))
            for i in range(len(cases))]


def selftest(code, sym):
    import random
    from apply_patch import PATCHES, check_groups
    out = []
    g2 = P6.cc("mod_golden.c", "mod_golden.ld", "gold_entry", GD.GOLD_ADDR)[0]
    assert g2 == PATCHES["GOLD2"][2], "GOLD2 (2.90) weicht vom Neubau ohne -DGC_AFE ab"
    out.append(f"GOLD2 bytegleich zum Neubau ohne -DGC_AFE; GOLD3 {len(code)} B (GOLD2 {len(g2)} B, Slot {GD.GOLD_SLOT:#x})")
    # Kasten auf dem Host: GOLD3 == GOLD2 bis auf Alpha 0xFF -> 0xFE, kein Pixel mit Alpha 0xFF mehr
    rnd = random.Random(2924)
    t0 = 818000000                                      # ~2025-12
    cases = []
    while len(cases) < 400:
        lat, lon, t = rnd.randrange(-60000000, 65000000), rnd.randrange(-180000000, 180000000), t0 + rnd.randrange(0, 40000000)
        cases.append((lat, lon, t))
    cases += [(51000000, 10000000, t0 + i * 600) for i in range(300)]      # Mitteleuropa, 50 h in 10-min-Schritten
    a, b = host_render(cases, []), host_render(cases, ["-DGC_AFE=1"])
    drawn = nff = 0
    for (ra, pa), (rb, pb) in zip(a, b):
        assert ra == rb
        drawn += ra
        for x, y in zip(pa, pb):
            ax, ay = x >> 24, y >> 24
            assert x & 0xFFFFFF == y & 0xFFFFFF, (hex(x), hex(y))
            # deckend 0xFF -> 0xFE; Kantenglaettung (blend: f * a / 15) hoechstens 1 tiefer, Kasten 0x8C/leer gleich
            assert ay == 0xFE if ax == 0xFF else (ax - 1 <= ay <= ax), (hex(x), hex(y))
            assert ay != 0xFF
            nff += ax == 0xFF
    out.append(f"Host gc_draw {len(cases)} Faelle ({drawn} mit Kasten): Farben gleich, {nff} Pixel Alpha 0xFF -> 0xFE, "
               f"Kantenglaettung hoechstens 1 tiefer, kein 0xFF mehr")
    words = cave_data_words(code, sym)
    out.append(f"Cave-Datenwoerter GOLD3 (hinter dem Code-Ende): {[hex(w) for w in words]}")
    plist = patch_list()
    err = check_groups(plist)
    assert not err, err
    out.append(f"check_groups: Patchliste 2.92.4 ({len(plist)} Patches) ok")
    return "\n".join(out)


def main():
    ap = argparse.ArgumentParser()
    for o in ("--entries", "--check"):
        ap.add_argument(o, action="store_true")
    a = ap.parse_args()
    code, sym = build()
    res = entries(code)
    if a.entries:
        for k, (addr, orig, new, desc) in res.items():
            print(f'    "{k}": (0x{addr:08X}, b"\\xff"*{len(new)}, bytes.fromhex("{new.hex()}"),\n             "{desc}"),')
        print("# CAVE_DATA_WORDS:", [hex(w) for w in cave_data_words(code, sym)])
        return 0
    if a.check:
        from apply_patch import PATCHES
        bad = 0
        for k, v in res.items():
            p = PATCHES.get(k)
            ok = p is not None and tuple(p[:3]) == tuple(v[:3])
            print(f"{k:8} {'OK' if ok else 'MISMATCH'}")
            bad += not ok
        return 1 if bad else 0
    print(selftest(code, sym))
    print("Selbsttests 2.92.4 OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
