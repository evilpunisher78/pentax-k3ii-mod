#!/usr/bin/env python3
"""
build_stage_c5ui3.py - Stufe 2.92.3 (notes/stage_c5ui.md Abschnitt 12): 2.92.2 mit c5_menu4.c -DC5UI_V2 -DC5UI_V3.
Ziel: nach Aus/Ein beginnt MENU wie in der Original-Firmware mit Aufnahme 1; die C5/C6-Position gilt nur, solange die
Kamera an ist.
  - C5/C6 schreibt die gemerkte Zeile 0xde mit Kennbit 0x80 (0x80..0x86). Alle 14 Startfokus-Leser der Firmware werten
    Werte >= 7..9 wie 0xff (Reiterzeile) -> nach Aus/Ein oeffnet das erste MENU Aufnahme 1 auf der Reiterzeile statt auf
    der C5/C6-Zeilennummer. C5/C6 selbst liest die Zeile ohne Kennbit (Menueposition innerhalb eines Einschaltzyklus
    wie 2.92.2).
2.92/2.92.1/2.92.2 bleiben bytegleich (neue Namen fuer 2.92.3):

  C5UK     0x02B5D000  statt C5UJ (c5_menu4.c -DC5UI_V2 -DC5UI_V3)
  C5DATE   0x02AF0000  statt C5DATD (vtable-Kopie mit den Einspruengen aus C5UK), nur falls sie wandern
  HC5W1..4             statt HC5V1..4 (bl c5_tab5 aus C5UK), nur falls c5_tab5 wandert
  MLVY     0x02B32000  statt MLVX, nur falls lvf_stub wandert
  VD3A/VD3B            statt VD2A/VD2B (Versionstext ".3")

  PYTHONPATH=build/pytools:build/pylib python3 tools/cave/build_stage_c5ui3.py [--entries|--check|--quick|--write-apply]
"""
import argparse, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT / "tools/cave"))
sys.path.insert(0, str(ROOT / "tools"))
import build_stage12 as s12                     # noqa: E402,F401
import build_stage_c5 as C5                     # noqa: E402
import build_stage_c5c as Cc                    # noqa: E402
import build_stage_public287 as P7              # noqa: E402
import build_stage_c5ui as U                    # noqa: E402
import build_stage_devver as DV                 # noqa: E402

ROM = 0x02000000
DEFS = ("-DC5UI_V2=1", "-DC5UI_V3=1")
BASE, NEW = "292.2", "292.3"
S_BASE = ROOT / "build/fwdc230b_dec_s292.2.bin"
DESC = {
    "C5UK": ("C-Blob 2.92.3 (zig, tools/c5/c5_menu4.c -DC5UI_V2 -DC5UI_V3): wie C5UJ, gemerkte Zeile 0xde aus C5/C6 mit "
             "Kennbit 0x80 (Firmware-Reiter lesen das wie 0xff = Reiterzeile; nach Aus/Ein oeffnet MENU Aufnahme 1 "
             "ohne geerbte C5-Zeilennummer)"),
    "C5DATE": "Daten Menueseite C5 (2.92.3): wie C5DATD, vtable-Kopie mit den Einspruengen aus C5UK",
    "MLVY": "C-Blob 2.92.3 (zig, tools/mod/mod_lvmeter.c -DMOD_SW -DMOD_EN): wie MLVX, 'b fw_lvf_stub' auf lvf_stub in C5UK",
}


def build():
    code, sym, texts = U.build(defs=DEFS)
    blobs = {"C5UK": (code, sym)}
    from apply_patch import PATCHES
    mlv = P7.build_mlv(sym["lvf_stub"])
    if mlv[0] != PATCHES["MLVX"][2]:
        blobs["MLVY"] = mlv
    return blobs, texts


def repl(blobs):
    from apply_patch import PATCHES
    code, sym = blobs["C5UK"]
    r = {"C5UJ": "C5UK", "VD2A": "VD3A", "VD2B": "VD3B"}
    if U.data_blob(sym) != PATCHES["C5DATD"][2]:
        r["C5DATD"] = "C5DATE"
    if C5.bl_insn(Cc.CPAGES[0][2], sym["c5_tab5"]) != PATCHES["HC5V1"][2]:
        r.update({f"HC5V{n}": f"HC5W{n}" for n in "1234"})
    if "MLVY" in blobs:
        r["MLVX"] = "MLVY"
    return r


def entries(blobs):
    from apply_patch import PATCHES
    code, sym = blobs["C5UK"]
    r = repl(blobs)
    e = {"C5UK": (U.UI_ADDR, b"\xff" * len(code), code, DESC["C5UK"])}
    if "C5DATD" in r:
        e["C5DATE"] = (PATCHES["C5DATD"][0], PATCHES["C5DATD"][1], U.data_blob(sym), DESC["C5DATE"])
    if "HC5V1" in r:
        for (name, gid, hook), n in zip(Cc.CPAGES, "1234"):
            e[f"HC5W{n}"] = (hook, PATCHES[f"HC5V{n}"][1], C5.bl_insn(hook, sym["c5_tab5"]),
                             f"Aufbau {name} (Gruppe {gid:#x}): wie HC5V{n}, Ziel c5_tab5 aus C5UK")
    if "MLVY" in blobs:
        e["MLVY"] = (P7.MLV_ADDR, b"\xff" * len(blobs["MLVY"][0]), blobs["MLVY"][0], DESC["MLVY"])
    return e


def patch_list(blobs):
    import build_all
    r = repl(blobs)
    return [r.get(k, k) for k in build_all.STAGES[BASE][2].split(",")]


def image(res, blobs):
    """s292.2 -> 2.92.3 ohne Ausgleichswort"""
    from apply_patch import PATCHES
    d = bytearray(S_BASE.read_bytes())
    r = repl(blobs)
    for old in r:
        a, o, n, _ = PATCHES[old]
        assert bytes(d[a - ROM:a - ROM + len(n)]) == n, f"s292.2: {old} fehlt"
        d[a - ROM:a - ROM + len(n)] = o
    vd = DV.dev_entries(3)
    for k in list(res) + ["VD3A", "VD3B"]:
        a, o, n = (res[k] if k in res else PATCHES[k] if k in PATCHES else vd[k])[:3]
        assert bytes(d[a - ROM:a - ROM + len(o)]) == o, f"s292.2: {k} belegt"
        d[a - ROM:a - ROM + len(n)] = n
    return bytes(d)


def selftest(blobs, texts, res, quick):
    from apply_patch import PATCHES, check_groups
    code, sym = blobs["C5UK"]
    out = []
    # Vorgaenger bytegleich: 2.92.2-Blob aus derselben Quelle ohne -DC5UI_V3
    c2, s2, _ = U.build(defs=("-DC5UI_V2=1",))
    assert c2 == PATCHES["C5UJ"][2] and U.data_blob(s2) == PATCHES["C5DATD"][2], "C5UJ/C5DATD (2.92.2) weichen ab"
    c0, s0, _ = U.build()
    assert c0 == PATCHES["C5UI"][2] and U.data_blob(s0) == PATCHES["C5DATC"][2], "C5UI/C5DATC (2.92) weichen ab"
    out.append("C5UI/C5DATC (2.92, 2.92.1) und C5UJ/C5DATD (2.92.2) bytegleich zum Neubau ohne -DC5UI_V3")
    assert len(code) <= U.UI_SLOT
    out.append(f"C5UK {len(code)} B (C5UJ {len(c2)} B, Slot {U.UI_SLOT:#x}); Ersatz {repl(blobs)}")
    plist = patch_list(blobs)
    err = check_groups(plist)
    assert not err, err
    assert "VD3A" in plist and "VD2A" not in plist and "C5UJ" not in plist and "C5UK" in plist
    img = image(res, blobs)
    s = ROOT / "build/fwdc230b_dec_s292.3.bin"
    if s.exists():
        b = s.read_bytes()
        diff = [ROM + i for i in range(0, 0x01000000, 4) if b[i:i + 4] != img[i:i + 4]]
        assert diff in ([], [0x020001F0]), [hex(x) for x in diff[:8]]
        out.append("Abbild: s292.2 + 2.92.3-Eintraege == build/fwdc230b_dec_s292.3.bin (ausser Ausgleichswort)")
    out.append(f"check_groups: Patchliste 2.92.3 ({len(plist)} Patches) ok")
    out.append(f"Texte: {U.texts_ok(code, sym, texts)} kodiert == Spezifikation")
    print("\n".join(out))
    print(U.selftest_audit(code, sym).replace("C5UI", "C5UK"))
    print(U.selftest_build(code, sym))
    if not quick:
        print(U.selftest_emu(code, sym, v2=True, v3=True))
    print("Selbsttests 2.92.3 OK")


APPLY_BEGIN = '# Zeile 0xde mit Kennbit 0x80. Neue Namen, 2.92..2.92.2 bleiben bytegleich.\nPATCHES.update({\n'
APPLY_END = '})\n# --- Ende Stufe 2.92.3 Eintraege ---'


def main():
    ap = argparse.ArgumentParser()
    for o in ("--entries", "--check", "--quick", "--write-apply"):
        ap.add_argument(o, action="store_true")
    a = ap.parse_args()
    blobs, texts = build()
    res = entries(blobs)
    if a.entries or a.write_apply:
        txt = "".join(U.entry_lines(res))
        if a.entries:
            print(txt, end="")
            print("# repl:", repl(blobs))
            return 0
        p = ROOT / "tools/apply_patch.py"
        t = p.read_text()
        i0 = t.index(APPLY_BEGIN) + len(APPLY_BEGIN)
        i1 = t.index(APPLY_END, i0)
        p.write_text(t[:i0] + txt + t[i1:])
        for f in (ROOT / "tools/__pycache__").glob("apply_patch*.pyc"):
            f.unlink()
        print("apply_patch.py: Stufe-2.92.3-Eintraege neu geschrieben; repl", repl(blobs))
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
    selftest(blobs, texts, res, a.quick)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
