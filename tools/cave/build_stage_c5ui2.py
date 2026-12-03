#!/usr/bin/env python3
"""
build_stage_c5ui2.py - Stufe 2.92.2 (notes/stage_c5ui.md Abschnitt 11): 2.92.1 mit c5_menu4.c -DC5UI_V2:
  - MENU fuehrt wie bei den Firmware-Reitern zur zuletzt gezeigten Stelle in C5/C6 zurueck (Satz von Screen 0x68 als
    Menuereiter, Settings 0xdd/0xde wie C1..C4, nur mit C4-23 "Menueposition speichern" = 2)
  - Reiterziffern 5/6 in der fetten Ziffernschrift (Textmodus 2) mit den Farben der Reiter-Icons
  - Menuehintergrund (Rastermuster) wie C4 statt grauem Panel
2.92 / 2.92.1 bleiben bytegleich (C5UI/C5DATC/HC5U1..4/MLVW unveraendert, neue Namen fuer 2.92.2):

  C5UJ     0x02B5D000  statt C5UI (c5_menu4.c -DC5UI_V2)
  C5DATD   0x02AF0000  statt C5DATC (vtable-Kopie mit den Einspruengen aus C5UJ)
  HC5V1..4             statt HC5U1..4 (bl c5_tab5 aus C5UJ)
  MLVX     0x02B32000  statt MLVW, nur falls lvf_stub wandert
  VD2A/VD2B            statt VD1A/VD1B (Versionstext ".2")

  PYTHONPATH=build/pytools:build/pylib python3 tools/cave/build_stage_c5ui2.py [--entries|--check|--quick|--write-apply]
"""
import argparse, struct, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT / "tools/cave"))
sys.path.insert(0, str(ROOT / "tools"))
import build_stage12 as s12                     # noqa: E402,F401
import build_stage_c5 as C5                     # noqa: E402
import build_stage_c5c as Cc                    # noqa: E402
import build_stage_public287 as P7              # noqa: E402
import build_stage_c5ui as U                    # noqa: E402

ROM = 0x02000000
DEFS = ("-DC5UI_V2=1",)
BASE, NEW = "292.1", "292.2"
S_BASE = ROOT / "build/fwdc230b_dec_s292.1.bin"
DESC = {
    "C5UJ": ("C-Blob 2.92.2 (zig, tools/c5/c5_menu4.c -DC5UI_V2): wie C5UI, dazu Menueposition (Satz Screen 0x68 Art 0, "
             "0xdd = 0x68, Zeile 0xde wie C4, Startfokus aus 0xde bei 0x158), Reiterziffern 5/6 fett (Textmodus 2, Farben "
             "0x27/0x3d der Reiter-Icons), Menuehintergrund wie C4 (TEST-MODE-Init nachgebaut mit FUN_026ff300(Baum, 1)), "
             "ohne Panel-Rechteck"),
    "C5DATD": "Daten Menueseite C5 (2.92.2): wie C5DATC, vtable-Kopie mit den Einspruengen aus C5UJ",
    "MLVX": "C-Blob 2.92.2 (zig, tools/mod/mod_lvmeter.c -DMOD_SW -DMOD_EN): wie MLVW, 'b fw_lvf_stub' auf lvf_stub in C5UJ",
}


def build():
    code, sym, texts = U.build(defs=DEFS)
    blobs = {"C5UJ": (code, sym)}
    from apply_patch import PATCHES
    mlv = P7.build_mlv(sym["lvf_stub"])
    if mlv[0] != PATCHES["MLVW"][2]:
        blobs["MLVX"] = mlv
    return blobs, texts


def repl(blobs):
    from apply_patch import PATCHES
    code, sym = blobs["C5UJ"]
    r = {"C5UI": "C5UJ", "C5DATC": "C5DATD", "VD1A": "VD2A", "VD1B": "VD2B"}
    if C5.bl_insn(Cc.CPAGES[0][2], sym["c5_tab5"]) != PATCHES["HC5U1"][2]:
        r.update({f"HC5U{n}": f"HC5V{n}" for n in "1234"})
    if "MLVX" in blobs:
        r["MLVW"] = "MLVX"
    return r


def entries(blobs):
    from apply_patch import PATCHES
    code, sym = blobs["C5UJ"]
    r = repl(blobs)
    e = {"C5UJ": (U.UI_ADDR, b"\xff" * len(code), code, DESC["C5UJ"]),
         "C5DATD": (PATCHES["C5DATC"][0], PATCHES["C5DATC"][1], U.data_blob(sym), DESC["C5DATD"])}
    if "HC5U1" in r:
        for (name, gid, hook), n in zip(Cc.CPAGES, "1234"):
            e[f"HC5V{n}"] = (hook, PATCHES[f"HC5U{n}"][1], C5.bl_insn(hook, sym["c5_tab5"]),
                             f"Aufbau {name} (Gruppe {gid:#x}): wie HC5U{n}, Ziel c5_tab5 aus C5UJ")
    if "MLVX" in blobs:
        e["MLVX"] = (P7.MLV_ADDR, b"\xff" * len(blobs["MLVX"][0]), blobs["MLVX"][0], DESC["MLVX"])
    return e


def patch_list(blobs):
    import build_all
    r = repl(blobs)
    return [r.get(k, k) for k in build_all.STAGES[BASE][2].split(",")]


def image(res, blobs):
    """s292.1 -> 2.92.2 ohne Ausgleichswort"""
    from apply_patch import PATCHES
    d = bytearray(S_BASE.read_bytes())
    r = repl(blobs)
    for old in r:
        a, o, n, _ = PATCHES[old]
        assert bytes(d[a - ROM:a - ROM + len(n)]) == n, f"s292.1: {old} fehlt"
        d[a - ROM:a - ROM + len(n)] = o
    for k in list(res) + ["VD2A", "VD2B"]:
        a, o, n = (res[k] if k in res else PATCHES[k])[:3]
        assert bytes(d[a - ROM:a - ROM + len(o)]) == o, f"s292.1: {k} belegt"
        d[a - ROM:a - ROM + len(n)] = n
    return bytes(d)


def selftest(blobs, texts, res, quick):
    from apply_patch import PATCHES, check_groups
    code, sym = blobs["C5UJ"]
    out = []
    # Vorgaenger bytegleich: 2.92/2.92.1-Blobs aus derselben Quelle ohne -DC5UI_V2
    c0, s0, _ = U.build()
    assert c0 == PATCHES["C5UI"][2] and U.data_blob(s0) == PATCHES["C5DATC"][2], "C5UI/C5DATC (2.92) weichen ab"
    assert P7.build_mlv(s0["lvf_stub"])[0] == PATCHES["MLVW"][2]
    out.append("C5UI/C5DATC/MLVW (2.92, 2.92.1) bytegleich zum Neubau ohne -DC5UI_V2")
    assert len(code) <= U.UI_SLOT
    dat, old = res["C5DATD"][2], PATCHES["C5DATC"][2]
    dif = [i for i in range(0, len(dat), 4) if dat[i:i + 4] != old[i:i + 4]]
    vt = C5.VT_COPY - C5.CAVE + 8
    assert set(dif) <= {vt + s for s in (C5.VT_SLOT_BUILD, U.VT_SLOT_INIT, C5.VT_SLOT_FOCUS, U.VT_SLOT_FOCUS_IN,
                                         C5.VT_SLOT_EVENT)}, [hex(x) for x in dif]
    out.append(f"C5UJ {len(code)} B (Slot {U.UI_SLOT:#x}); C5DATD == C5DATC bis auf {len(dif)} vtable-Eintraege")
    plist = patch_list(blobs)
    err = check_groups(plist)
    assert not err, err
    assert "VD2A" in plist and "VD1A" not in plist and "C5UI" not in plist and "C5UJ" in plist
    img = image(res, blobs)
    s = ROOT / "build/fwdc230b_dec_s292.2.bin"
    if s.exists():
        b = s.read_bytes()
        diff = [ROM + i for i in range(0, 0x01000000, 4) if b[i:i + 4] != img[i:i + 4]]
        assert diff in ([], [0x020001F0]), [hex(x) for x in diff[:8]]
        out.append("Abbild: s292.1 + 2.92.2-Eintraege == build/fwdc230b_dec_s292.2.bin (ausser Ausgleichswort)")
    out.append(f"check_groups: Patchliste 2.92.2 ({len(plist)} Patches) ok, Ersatz {repl(blobs)}")
    out.append(f"Texte: {U.texts_ok(code, sym, texts)} kodiert == Spezifikation")
    grp = U.group_parse(code, sym)
    assert U.R_PANEL_ID not in grp if hasattr(U, "R_PANEL_ID") else 0x0141000B not in grp
    out.append(f"Gruppe 0x1410: {len(grp)} Eintraege (ohne Panel-Rechteck 0x00b)")
    print("\n".join(out))
    print(U.selftest_audit(code, sym).replace("C5UI", "C5UJ"))
    print(U.selftest_build(code, sym))
    if not quick:
        print(U.selftest_emu(code, sym, v2=True))
    print("Selbsttests 2.92.2 OK")


APPLY_BEGIN = '# Satz 0x68 Art 0) / Reiterziffern / Menuehintergrund. Neue Namen, 2.92/2.92.1 bleiben bytegleich.\nPATCHES.update({\n'
APPLY_END = '})\nDATA_PATCHES |= {"C5DATD"}'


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
        print("apply_patch.py: Stufe-2.92.2-Eintraege neu geschrieben; repl", repl(blobs))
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
