#!/usr/bin/env python3
"""
build_stage_mono.py — Stufe 2.88 "monoicon" (notes/feas_mono_icon.md, notes/stage_monoicon.md).
Basis 2.87 (oeffentlich). Kein Rollback-Image (Rueckweg = Original 1.12).

  HMONO   0x026F5214 Tail-Call in FUN_026f51f8 (Icon-Ton fuer LV-Overlay + Statusbild): b 0x026f5188 -> b CAVEMI
  CAVEMI  0x02AA41A0 (20 B, Luecke hinter CAVEBWB2): ruft FUN_026f5188, Rueckgabe 6 (Reversal-Slot = Deep Tone) -> 10
          (Monochrome-Icon). Bildpipeline, Menue und EXIF unberuehrt (FUN_026f51f8 hat nur die zwei Icon-Aufrufer).

  PYTHONPATH=build/pytools:build/pylib python3 tools/cave/build_stage_mono.py [--entries|--check]
"""
import argparse, struct, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT / "tools/cave"))
sys.path.insert(0, str(ROOT / "tools"))
import build_stage_lvdiag as L                  # noqa: E402
from armemu import Cpu                          # noqa: E402

ROM = 0x02000000
DEC = L.DEC
S287_PATH = ROOT / "build/fwdc230b_dec_s287.bin"
FUNC, SITE, TARGET, CAVE = 0x026F51F8, 0x026F5214, 0x026F5188, 0x02AA41A0
CAVE_LIM = 0x02AA4200                           # CAVEGLA
VERSIONS = {288: "2.87 + Monochrome-Icon fuer Deep Tone (B&W-Hebel), Bild bleibt Deep Tone"}
ASM = f"""
    push  {{r4, lr}}
    bl    {TARGET:#x}
    cmp   r0, #6
    moveq r0, #10
    pop   {{r4, pc}}
"""


def b_word(src, dst, link=False):
    off = (dst - (src + 8)) >> 2
    assert -(1 << 23) <= off < (1 << 23)
    return struct.pack("<I", (0xEB if link else 0xEA) << 24 | (off & 0xFFFFFF))


def cave_blob():
    from keystone import Ks, KS_ARCH_ARM, KS_MODE_ARM
    enc, _ = Ks(KS_ARCH_ARM, KS_MODE_ARM).asm(ASM, CAVE)
    blob = bytes(enc)
    assert blob == bytes.fromhex("10402de9f743f1eb060050e30a00a0031080bde8"), blob.hex()   # = feas_mono_icon.md
    return blob


def versions():
    out = {}
    for n, d in VERSIONS.items():
        mj, mn = divmod(n, 100)
        asc = f"{mj}.{mn:02d}".encode()
        out[f"VN{n}A"] = (0x0200011C, b"\x0c\x01", bytes([mn, mj]), f"Binaeres Versionsfeld KopieA: {asc.decode()} ({d})")
        out[f"VN{n}B"] = (0x0202001C, b"\x0c\x01", bytes([mn, mj]), f"Binaeres Versionsfeld KopieB: {asc.decode()}")
        out[f"V{n}A"] = (0x02000164, b"1.12", asc, f"ASCII KopieA: Menue 'Ver:{asc.decode()}'")
        out[f"V{n}B"] = (0x02020064, b"1.12", asc, f"ASCII KopieB: {asc.decode()}")
    return out


def entries():
    blob = cave_blob()
    e = {"HMONO": (SITE, b_word(SITE, TARGET), b_word(SITE, CAVE),
                   "FUN_026f51f8 (Icon-Ton, Aufrufer nur LV-Overlay FUN_023147d8 + Statusbild FUN_0236a24c): Tail-Call "
                   "b FUN_026f5188 -> b CAVEMI (notes/feas_mono_icon.md)"),
         "CAVEMI": (CAVE, b"\xff" * len(blob), blob,
                    "Cave Monochrome-Icon: FUN_026f5188 rufen, Ton 6 (Reversal-Slot = Deep Tone) -> 10 (Monochrome)")}
    e.update(versions())
    return e


def branches_to(target, img=DEC):
    """alle b/bl (ARM, cond != 0xF) im Code-Bereich mit Ziel target -> [(Adresse, 'b'|'bl')]"""
    out = []
    for off in range(0x100000, 0xA80000, 4):
        w = struct.unpack_from("<I", img, off)[0]
        if (w >> 25) & 7 != 0b101 or (w >> 28) == 0xF:
            continue
        a = ROM + off
        if (a + 8 + ((((w & 0xFFFFFF) ^ 0x800000) - 0x800000) << 2)) & 0xFFFFFFFF == target:
            out.append((a, "bl" if (w >> 24) & 1 else "b"))
    return out


def selftest_fw(s287):
    from apply_patch import PATCHES
    dis = L.dis
    f = dis(FUNC, SITE + 4 - FUNC)
    assert f == ["push {r4, lr}", "mov r4, r0", "bl #0x26f5154", "mov r2, r0", "mov r0, r4", "pop {r4, lr}",
                 "mov r1, #0", f"b #{TARGET:#x}"], f
    assert DEC[SITE - ROM:SITE - ROM + 4] == b_word(SITE, TARGET) == s287[SITE - ROM:SITE - ROM + 4]
    assert s287[CAVE - ROM:CAVE_LIM - ROM] == b"\xff" * (CAVE_LIM - CAVE), "Cave-Luecke in s287 nicht frei"
    assert s287[CAVE - 8 - ROM:CAVE - ROM] == bytes.fromhex("7e90bde8ffffffff"), "Ende CAVEBWB2 (0x02AA4100+156) erwartet"
    blob = cave_blob()
    for n, (a, _, nb, _) in PATCHES.items():
        if n in ("HMONO", "CAVEMI"):
            continue
        for lo, ln in ((SITE, 4), (CAVE, len(blob))):
            assert not (a < lo + ln and lo < a + len(nb)), f"Bereich {lo:#x} auch von {n} belegt"
    # Aufrufer von FUN_026f51f8: genau die zwei Icon-Funktionen (alle B/BL im Code-Bereich 0x02100000..0x02A80000)
    callers = sorted(a for a, _ in branches_to(FUNC))
    assert callers == [0x02314868, 0x0236A310], [hex(a) for a in callers]
    return f"Firmware: FUN_026f51f8 endet in b {TARGET:#x}, Aufrufer {[hex(a) for a in callers]}, Cave frei"


def selftest_emu():
    blob = cave_blob()
    rows = []
    for ret in list(range(0, 13)) + [0xFF, 0x106]:
        seen = {}

        def stub(c, ret=ret):
            seen["args"] = (c.r[0], c.r[1], c.r[2])
            c.r[0] = ret
            c.r[1], c.r[2], c.r[3], c.r[12] = 0x11111111, 0x22222222, 0x33333333, 0x44444444
        cpu = Cpu({CAVE: blob}, hooks={TARGET: stub})
        sp0, lr0 = 0x40001000, 0x02314870
        cpu.r[0], cpu.r[1], cpu.r[2], cpu.r[4], cpu.r[13], cpu.r[14] = 0x40480000, 0, 6, 0xCAFE0004, sp0, lr0
        for i in range(5, 12):
            cpu.r[i] = 0xA0000000 + i
        cpu.run(CAVE, {lr0})
        want = 10 if ret == 6 else ret
        assert cpu.r[0] == want, (ret, cpu.r[0])
        assert cpu.r[13] == sp0 and cpu.r[4] == 0xCAFE0004, "Stack/r4"
        assert all(cpu.r[i] == 0xA0000000 + i for i in range(5, 12)), "r5..r11"
        assert seen["args"] == (0x40480000, 0, 6), seen
        rows.append(f"{ret}->{cpu.r[0]}")
    return "Emulator: " + ", ".join(rows) + "; Stack ausgeglichen, r4..r11 erhalten, Argumente unveraendert durchgereicht"


def main():
    ap = argparse.ArgumentParser()
    for o in ("--entries", "--check"):
        ap.add_argument(o, action="store_true")
    a = ap.parse_args()
    res = entries()
    if a.entries:
        for k, (addr, orig, new, desc) in res.items():
            print(f'    "{k}": (0x{addr:08X}, {orig!r}, {new!r},\n             "{desc}"),')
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
    assert S287_PATH.exists(), "build/fwdc230b_dec_s287.bin fehlt: python3 tools/build_all.py --only 287"
    s287 = S287_PATH.read_bytes()
    print(selftest_fw(s287))
    print(selftest_emu())
    built = ROOT / "build/fwdc230b_dec_s288.bin"
    if built.exists():
        bd = built.read_bytes()
        d = sorted({ROM + (i & ~3) for i in range(0, len(bd)) if bd[i] != s287[i]})
        exp = [0x0200011C, 0x02000164, 0x020001F0, 0x0202001C, 0x02020064, SITE] + \
              list(range(CAVE, CAVE + len(cave_blob()), 4))
        assert d == exp, [hex(x) for x in d]
        print("Image s288 = s287 + HMONO + CAVEMI + Version + Ausgleichswort (Byte-Diff geprueft)")
    print("Selbsttests 2.88 OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
