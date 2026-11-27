#!/usr/bin/env python3
"""
build_stage_en.py — Stufe 2.46 "en" (Autor 2026-11-26): 2.30 mit englischen Texten fuer die oeffentliche Fassung. Rueckweg 2.47.
Gleiche Funktionen, gleiche Einsprungadressen; nur Strings und ein INI-Schluessel.

  C5C8    0x02AF0800  C5-Blob tools/c5/c5_menu3.c -DC5_LENS -DC5_PAGE2 -DC5_EN: Menuetexte C5 Seite 1/2 und "SR FOCAL: "
                      englisch (ON/OFF); Code wie C5C5, ersetzt C5C5 (C5DAT5/HC5K1..4/HLVF7 bleiben)
  MLENS2  0x02AF5800  tools/mod/mod_lens.c -DMOD_EN: Objektivzeile "LENS <NAME>" statt "OBJ: <NAME>" (Praefix weiter 5 Zeichen)
  MLVP    0x02B32000  tools/mod/mod_lvmeter.c -DMOD_SW -DMOD_EN: INI HIGHLIGHT_MAX/HIGHLIGHT_RES, ohne sie wie bisher
                      LICHTER_MAX/LICHTER_RES; ersetzt MLVN (Einsprungtabelle +0..+0x10 gleich, Hooks HLVF7/HPER6/HETA6/HETB6/HFWI4 bleiben)

  PYTHONPATH=build/pytools:build/pylib python3 tools/cave/build_stage_en.py [--quick|--entries|--check]
"""
import argparse, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT / "tools/cave"))
sys.path.insert(0, str(ROOT / "tools"))
import build_stage_eye2 as e2                   # noqa: E402
import build_stage_c5c as Cc                    # noqa: E402
import build_stage_lens as LN                   # noqa: E402
import build_stage_c5p2 as CP                   # noqa: E402
import build_stage_lvsw as LS                   # noqa: E402
import build_stage_lvdiag as L                  # noqa: E402

ROM = 0x02000000
S230_PATH = ROOT / "build/fwdc230b_dec_s230.bin"
C5_SYMS = ("c5_build", "c5_event", "c5_focus", "c5_tab5", "lvf_stub", "lvf_text")
P2_TEXT_EN = (("HIGHLIGHT METER: ON", "HIGHLIGHT METER: OFF"), ("SHUTTER WARN LV: ON", "SHUTTER WARN LV: OFF"),
              ("AUTO ISO SHUTTER: ON", "AUTO ISO SHUTTER: OFF"), ("PROFILE NAME LV: ON", "PROFILE NAME LV: OFF"),
              ("FOCUS VALUE LV: ON", "FOCUS VALUE LV: OFF"))
P1_TEXT_EN = ("BW LEVER", "FX LOOKS", "HALF PRESS ZOOM", "ZOOM TO EYE", "CAF TO EYE", "EYE FRAME", "PENTAX EYE DETECT")
GERMAN = (b"AUGE", b"HEBEL", b"LUPE", b"LICHTER", b"ZEIT", b"BRENNW", b": AN\0", b": AUS\0", b"OBJ")
VERSIONS = {246: "2.30 mit englischen Texten (C5C8/MLENS2/MLVP statt C5C5/MLENS/MLVN; INI HIGHLIGHT_MAX/RES, LICHTER_* gilt weiter)",
            247: "Rollback 13r nach Stufe 2.46"}
DESC = {
    "C5C8": ("C-Blob 2.46 (zig, tools/c5/c5_menu3.c -DC5_LENS -DC5_PAGE2 -DC5_EN): wie C5C5, Menuetexte C5 Seite 1/2 und "
             "'SR FOCAL: ' englisch; Code und Einsprungadressen wie C5C5"),
    "MLENS2": ("C-Blob 2.46 (zig, tools/mod/mod_lens.c -DMOD_EN): wie MLENS, Objektivzeile 'LENS <NAME>' statt 'OBJ: <NAME>'"),
    "MLVP": ("C-Blob 2.46 (zig, tools/mod/mod_lvmeter.c -DMOD_SW -DMOD_EN): wie MLVN, Lichtermessung liest HIGHLIGHT_MAX/"
             "HIGHLIGHT_RES (fehlen sie: LICHTER_MAX/LICHTER_RES); Einsprungtabelle wie MLVN"),
}
REPL = {"C5C5": "C5C8", "MLENS": "MLENS2", "MLVN": "MLVP"}


def build_all_blobs():
    with CP._Flags(["-DMOD_EN=1"]):
        ml, mlsym = LN.build_ml()
        lv, lvsym = LS.build()
    LN.MLCODE[:] = [ml, mlsym]
    with CP._Flags(["-DC5_PAGE2=1", "-DC5_EN=1"]):
        c5, c5sym = LN.build(lens=True)
    return (c5, c5sym), (ml, mlsym), (lv, lvsym)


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


def entries(c5, ml, lv):
    from apply_patch import PATCHES
    e = {}
    for new, code in (("C5C8", c5), ("MLENS2", ml), ("MLVP", lv)):
        old = next(k for k, v in REPL.items() if v == new)
        e[new] = (PATCHES[old][0], b"\xff" * len(code), code, DESC[new])
    e.update(versions())
    return e


def image246(e):
    from apply_patch import PATCHES
    assert S230_PATH.exists(), "build/fwdc230b_dec_s230.bin fehlt: python3 tools/build_all.py --only 230"
    d = bytearray(S230_PATH.read_bytes())
    for old, new in REPL.items():
        a, o, n, _ = PATCHES[old]
        assert bytes(d[a - ROM:a - ROM + len(n)]) == n, f"s230: {old} fehlt"
        d[a - ROM:a - ROM + len(n)] = o
        a, o, n, _ = e[new]
        assert bytes(d[a - ROM:a - ROM + len(o)]) == o, f"s230: Slot {new} belegt"
        d[a - ROM:a - ROM + len(n)] = n
    for k in ("VN246A", "VN246B", "V246A", "V246B"):
        a, o, n, _ = e[k]
        assert bytes(d[a - ROM:a - ROM + len(n)]) in (bytes([30, 2]), b"2.30"), f"s230: {k}"
        d[a - ROM:a - ROM + len(n)] = n
    return bytes(d)


# ===========================================================================
# Selbsttests
# ===========================================================================
def selftest_audit(c5, ml, lv):
    """Deutsche Blobs bytegleich nachbaubar; englische: gleiche Einsprungadressen, gleiche Laenge des Codes vor dem
    String-Pool, keine deutschen Texte mehr"""
    from apply_patch import PATCHES
    (c5c, c5s), (mlc, mls), (lvc, lvs) = c5, ml, lv
    with CP._Flags(["-DC5_PAGE2=1"]):
        c5o, c5os = LN.build(lens=True)
    mlo, mlos = LN.build_ml()
    lvo, lvos = LS.build()
    assert c5o == PATCHES["C5C5"][2] and mlo == PATCHES["MLENS"][2] and lvo == PATCHES["MLVN"][2], \
        "deutsche Blobs nicht mehr bytegleich"
    out = ["C5C5/MLENS/MLVN ohne -D*_EN bytegleich zu apply_patch"]
    for s in C5_SYMS:
        assert c5s[s] == c5os[s], (s, hex(c5s[s]), hex(c5os[s]))
    assert Cc.B.data_blob(c5s) == PATCHES["C5DAT5"][2], "C5DAT5 passt nicht zu C5C8"
    assert len(c5c) <= Cc.C5C_SLOT
    # MLENS: Einsprungtabelle gleich; MLVN: Einsprungtabelle (+0..+0x14) gleich
    assert mlc[:0x20] == mlo[:0x20] and mls["mlens_entry"] == mlos["mlens_entry"], "MLENS2-Einsprungtabelle"
    assert len(mlc) <= LN.ML_SLOT
    assert lvc[:0x14] == lvo[:0x14] and lvs["lvd_entry"] == lvos["lvd_entry"], "MLVP-Einsprungtabelle"
    assert len(lvc) <= LS.LV_SLOT
    for name, blob in (("C5C8", c5c), ("MLENS2", mlc)):
        for g in GERMAN:
            assert g not in blob, (name, g)
    for t in P1_TEXT_EN:
        for suf in (b": ON\0", b": OFF\0"):
            assert t.encode() + suf in c5c, t
    for on, off in P2_TEXT_EN:
        assert on.encode() + b"\0" in c5c and off.encode() + b"\0" in c5c, on
    assert b"SR FOCAL: \0" in c5c
    assert b"HIGHLIGHT_MAX\0" in lvc and b"HIGHLIGHT_RES\0" in lvc and b"LICHTER_MAX\0" in lvc
    out.append(f"C5C8 {len(c5c)} B (C5C5 {len(c5o)} B), MLENS2 {len(mlc)} B, MLVP {len(lvc)} B (MLVN {len(lvo)} B); "
               f"Einsprungadressen gleich, C5DAT5 passt, keine deutschen Menuetexte")
    return "\n".join(out)


def selftest_c5(e, c5sym):
    from apply_patch import PATCHES
    row_en = [(f"{t}: ON", f"{t}: OFF") for t in P1_TEXT_EN]
    saved = (CP.P2_TEXT, Cc.ROW_TEXT, Cc.B.ROW_TEXT, Cc.foc_text)
    CP.P2_TEXT, Cc.ROW_TEXT, Cc.B.ROW_TEXT = P2_TEXT_EN, row_en, row_en
    Cc.foc_text = lambda idx: "SR FOCAL: " + (f"{Cc.FOC_MM_ALL[idx]}MM" if idx < Cc.FOC_N else "-")
    try:
        ent = {"C5C5": e["C5C8"], "C5DAT5": PATCHES["C5DAT5"], **{f"HC5K{n}": PATCHES[f"HC5K{n}"] for n in "1234"}}
        r = [CP.selftest_c5_build_p2(ent, c5sym), CP.selftest_c5_event(ent, c5sym)]
    finally:
        CP.P2_TEXT, Cc.ROW_TEXT, Cc.B.ROW_TEXT, Cc.foc_text = saved
    return "\n".join("  (2.46 englisch) " + x for x in r)


def selftest_lv(img, lvsym, quick):
    """Alle LV-Tests von 2.30 gegen das 2.46-Image (MLVP), dazu die neuen Schluessel"""
    s210 = L.S210_PATH.read_bytes()
    # Die 2.30-Tests erwarten "2.30" in der DIAG-Kopfzeile: nur die ASCII-Version zurueckdrehen
    d = bytearray(img)
    for a in (0x02000164, 0x02020064):
        assert d[a - ROM:a - ROM + 4] == b"2.46"
        d[a - ROM:a - ROM + 4] = b"2.30"
    img = bytes(d)
    LS.offsets()
    L.Emu.sym = lvsym
    r = [LS.selftest_reuse(img, s210, quick), LS.selftest_off(img, s210), LS.selftest_contract(img),
         LS.selftest_lines(img), LS.selftest_focusline(img), LS.selftest_extreme(img), LS.selftest_sw(img, s210),
         LS.selftest_lichter(img, quick), LS.selftest_stack(img)]
    r.append(selftest_keys(img))
    return "\n".join(r)


def selftest_keys(img):
    """HIGHLIGHT_* vor LICHTER_*, jeweils einzeln; fehlt der neue Schluessel, gilt der alte, fehlen beide: 3/3"""
    e = LS.Emu(img)
    n = 0
    for hm, hr, lm, lr in [(None, None, None, None), (5, None, None, None), (None, 7, None, None), (None, None, 6, 2),
                           (1, 8, 6, 2), (9, None, 0, 4), (None, 0, 9, 9), (0, 0, 9, 9), (-3, 12, 1, 1), (2, 3, None, None)]:
        cfg = {"LICHTER": 1}
        for k, v in (("HIGHLIGHT_MAX", hm), ("HIGHLIGHT_RES", hr), ("LICHTER_MAX", lm), ("LICHTER_RES", lr)):
            if v is not None:
                cfg[k] = v
        mx = hm if hm is not None else (lm if lm is not None else 3)
        rs = hr if hr is not None else (lr if lr is not None else 3)
        e.reset(cfg=cfg)
        LS.lvset(e)
        e.per()
        emx, ewh = LS.ref_lc_cfg(mx, rs)
        got = (LS.sget(e, "lc_on"), LS.sget(e, "lc_cfg"), LS.sget(e, "lc_max"), LS.sget(e, "lc_white"))
        assert got == (1, 1, emx, ewh), (cfg, got, emx, ewh)
        n += 1
    return f"Schluessel HIGHLIGHT_MAX/RES vor LICHTER_MAX/RES: {n} Kombinationen == Referenz"


def selftest_lens(c5c, c5sym):
    """Objektivzeile C5 mit echtem MLENS2 + C5C8 gegen das Modell von 2.04, Texte 'LENS ' / 'SR FOCAL: '"""
    foc_en = lambda idx: "SR FOCAL: " + (f"{Cc.FOC_MM_ALL[idx]}MM" if idx < Cc.FOC_N else "-")

    def label_en(cfg, k, idx):
        p = LN.ref_parse(cfg.get(f"LENS{k}")) if 1 <= k <= 9 else None
        if p and idx < LN.FOC_N and LN.nearest(p[1]) == idx:
            return "LENS " + "".join(LN.glyph(c) for c in p[0][:17])
        return foc_en(idx)
    saved = (LN.label, Cc.foc_text, dict(LN.SYM))
    LN.label, Cc.foc_text = label_en, foc_en
    LN.SYM.clear()
    LN.SYM.update(c5sym)
    try:
        r = [LN.selftest_walk(c5c, True), LN.selftest_parse(c5c, True)]
    finally:
        LN.label, Cc.foc_text = saved[0], saved[1]
        LN.SYM.clear()
        LN.SYM.update(saved[2])
    return "\n".join("  (2.04, C5C8 + MLENS2) " + x for x in r)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--quick", action="store_true")
    ap.add_argument("--entries", action="store_true")
    ap.add_argument("--check", action="store_true")
    a = ap.parse_args()
    c5, ml, lv = build_all_blobs()
    res = entries(c5[0], ml[0], lv[0])
    if a.entries:
        for k, (addr, orig, new, desc) in res.items():
            o = f'b"\\xff"*{len(orig)}' if orig == b"\xff" * len(orig) and len(orig) > 1 else \
                (f'bytes.fromhex("{orig.hex()}")' if len(orig) > 4 else repr(orig))
            nb = f'bytes.fromhex("{new.hex()}")' if len(new) > 4 else repr(new)
            dq = desc.replace("\\", "\\\\")
            print(f'    "{k}": (0x{addr:08X}, {o}, {nb},\n             "{dq}"),')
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
    img = image246(res)
    built = ROOT / "build/fwdc230b_dec_s246.bin"
    if built.exists():
        bd = built.read_bytes()
        diff = [i for i in range(0, 0x01000000, 4) if bd[i:i + 4] != img[i:i + 4]]
        assert [ROM + i for i in diff] in ([], [0x020001F0]), [hex(ROM + i) for i in diff[:8]]
        print("Image: Emulator-Image == build/fwdc230b_dec_s246.bin (ausser Ausgleichswort 0x020001F0)")
    print(selftest_audit(c5, ml, lv))
    print(selftest_c5(res, c5[1]))
    print(selftest_lens(c5[0], c5[1]))
    print(selftest_lv(img, lv[1], a.quick))
    print("Selbsttests 2.46 OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
