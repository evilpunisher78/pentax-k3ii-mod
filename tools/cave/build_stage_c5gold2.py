#!/usr/bin/env python3
"""
build_stage_c5gold2.py - Stufe 2.91 "c5order" (notes/stage_golden.md 9): 2.90 mit neuer Reihenfolge auf C5 Seite 5:
Zeile 5 GOLDEN HOUR (Setting 0x151 Bit 7, gesetzt = AN), Zeile 6 Objektivprofil/SR-Brennweite wieder ganz unten,
Zeile 7 leer. Nur der C5-Teil aendert sich (c5_menu3.c -DC5_GOLD2 statt -DC5_GOLD). Kein Rollback (Rueckweg 1.12).

  C5CE     0x02AF0800  statt C5CD
  C5DATB, HC5D1..4     statt C5DATA, HC5E1..4 (Einspruenge aus C5CE)
  MLVV     0x02B32000  statt MLVU, nur falls lvf_stub wandert
  VN291A/B, V291A/B    Version 2.91

  PYTHONPATH=build/pytools:build/pylib python3 tools/cave/build_stage_c5gold2.py [--entries|--check]
"""
import argparse, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT / "tools/cave"))
sys.path.insert(0, str(ROOT / "tools"))
import build_stage_public287 as P7              # noqa: E402
import build_stage_c5 as C5                     # noqa: E402
import build_stage_c5c as Cc                    # noqa: E402
import build_stage_lens as LN                   # noqa: E402
import build_stage_c5p2 as CP                   # noqa: E402

FLAGS_C5 = P7.FLAGS_C5 + ["-DC5_GOLD2=1"]
VERSION = (291, "2.90 mit C5 Seite 5: Zeile 5 GOLDEN HOUR, Objektivzeile wieder ganz unten (Zeile 6)")
DESC = {
    "C5CE": ("C-Blob 2.91 (zig, tools/c5/c5_menu3.c wie C5CC + -DC5_GOLD2): Seite 1 = BW LEVER, FX LOOKS, HALF PRESS ZOOM, "
             "EYE DETECTION, GOLDEN HOUR (0x151 Bit 7, gesetzt = AN), Objektivzeile (Zeile 6), Zeile 7 leer; Einspruenge "
             "verschoben -> C5DATB/HC5D1..4"),
    "C5DATB": "Daten Menueseite C5 (2.91): vtable-Kopie mit c5_build/c5_focus/c5_event aus C5CE",
    "MLVV": "C-Blob 2.91 (zig, tools/mod/mod_lvmeter.c -DMOD_SW -DMOD_EN): wie MLVU, 'b fw_lvf_stub' auf lvf_stub in C5CE",
}


def build():
    from apply_patch import PATCHES
    with CP._Flags(FLAGS_C5):
        code, sym = LN.build(lens=True)
    assert Cc.C5C_ADDR + len(code) <= P7.C5_END, len(code)
    out = {"C5CE": (code, sym)}
    mlv = P7.build_mlv(sym["lvf_stub"])
    if mlv[0] != PATCHES["MLVU"][2]:
        out["MLVV"] = mlv
    return out


def repl(blobs):
    r = {"C5CD": "C5CE", "C5DATA": "C5DATB", **{f"HC5E{n}": f"HC5D{n}" for n in "1234"}}
    if "MLVV" in blobs:
        r["MLVU"] = "MLVV"
    return r


def versions():
    n, d = VERSION
    mj, mn = divmod(n, 100)
    asc = f"{mj}.{mn:02d}".encode()
    return {f"VN{n}A": (0x0200011C, b"\x0c\x01", bytes([mn, mj]), f"Binaeres Versionsfeld KopieA: {asc.decode()} ({d})"),
            f"VN{n}B": (0x0202001C, b"\x0c\x01", bytes([mn, mj]), f"Binaeres Versionsfeld KopieB: {asc.decode()}"),
            f"V{n}A": (0x02000164, b"1.12", asc, f"ASCII KopieA: Menue 'Ver:{asc.decode()}'"),
            f"V{n}B": (0x02020064, b"1.12", asc, f"ASCII KopieB: {asc.decode()}")}


def entries(blobs):
    from apply_patch import PATCHES
    code, sym = blobs["C5CE"]
    e = {"C5CE": (Cc.C5C_ADDR, b"\xff" * len(code), code, DESC["C5CE"]),
         "C5DATB": (PATCHES["C5DAT5"][0], PATCHES["C5DAT5"][1], Cc.B.data_blob(sym), DESC["C5DATB"])}
    for (name, gid, hook), n in zip(Cc.CPAGES, "1234"):
        e[f"HC5D{n}"] = (hook, PATCHES[f"HC5K{n}"][1], C5.bl_insn(hook, sym["c5_tab5"]),
                         f"Aufbau {name} (Gruppe {gid:#x}): wie HC5E{n}, Ziel c5_tab5 aus C5CE")
    if "MLVV" in blobs:
        e["MLVV"] = (P7.MLV_ADDR, b"\xff" * len(blobs["MLVV"][0]), blobs["MLVV"][0], DESC["MLVV"])
    e.update(versions())
    return e


def patch_list(blobs):
    import build_all
    r = repl(blobs)
    base = build_all.STAGES["290"][2].replace(build_all.ver(290), build_all.ver(291)).split(",")
    return [r.get(k, k) for k in base]


def selftest(blobs):
    from apply_patch import PATCHES, check_groups
    out = []
    # unveraenderte Vorgaenger: C5CC (2.87) und C5CD (2.89/2.90) aus denselben Quellen bytegleich
    with CP._Flags(P7.FLAGS_C5):
        cc = LN.build(lens=True)[0]
    with CP._Flags(P7.FLAGS_C5 + ["-DC5_GOLD=1"]):
        cd = LN.build(lens=True)[0]
    assert cc == PATCHES["C5CC"][2] and cd == PATCHES["C5CD"][2], "C5CC/C5CD weichen vom Neubau ab"
    out.append("C5CC (2.87) und C5CD (2.89/2.90) bytegleich zum Neubau")
    code = blobs["C5CE"][0]
    for s in (b"GOLDEN HOUR: ON\0", b"GOLDEN HOUR: OFF\0", b"EYE DETECTION: ON\0", b"BW LEVER: OFF\0",
              b"FX LOOKS: ON\0", b"HALF PRESS ZOOM: OFF\0"):
        assert code.count(s) == 1, s
    out.append(f"C5CE {len(code)} B (Slot bis {P7.C5_END:#x}, frei {P7.C5_END - Cc.C5C_ADDR - len(code)} B), Texte ok, "
               f"{'MLVV neu' if 'MLVV' in blobs else 'MLVU bleibt (lvf_stub unveraendert)'}")
    err = check_groups(patch_list(blobs))
    assert not err, err
    out.append(f"check_groups: Patchliste 2.91 ({len(patch_list(blobs))} Patches) ok")
    return "\n".join(out)


def main():
    ap = argparse.ArgumentParser()
    for o in ("--entries", "--check"):
        ap.add_argument(o, action="store_true")
    a = ap.parse_args()
    blobs = build()
    res = entries(blobs)
    if a.entries:
        for k, (addr, orig, new, desc) in res.items():
            print(f'    "{k}": (0x{addr:08X}, {orig!r}, {new!r},\n             "{desc}"),')
        print("# repl:", repl(blobs))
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
    print(selftest(blobs))
    print("Selbsttests 2.91 OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
