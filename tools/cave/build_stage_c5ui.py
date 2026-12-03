#!/usr/bin/env python3
"""
build_stage_c5ui.py - Stufe 2.92 "c5ui" (notes/stage_c5ui.md): 2.91 mit neu gestalteten Menueseiten C5/C6 nach dem
UI-Review notes/ui_review_c5.md (Quelle tools/c5/c5_menu4.c, c5_menu3.c bleibt fuer 1.92..2.91 unveraendert).

  C5UI     0x02B5D000  C-Blob c5_menu4.c inkl. GUI-Gruppe 0x1410 und Texte (statt C5CE @0x02AF0800 + C5GRP3 @0x02AF1C00;
                       beide Slots bleiben 0xFF)
  C5DATC   0x02AF0000  wie C5DATB, vtable-Kopie mit c5_build/c5_init/c5_focus/c5_focus_in/c5_event aus C5UI
  C5F2     0x02AF0380  Factory-Stub wie C5F, Objekt 0xE8 + Seitenerweiterung (EXT_SIZE) statt 0xE8
  HC5U1..4             'bl c5_tab5' in den Aufbaufunktionen von C1..C4 (statt HC5D1..4)
  MLVW     0x02B32000  wie MLVV, 'b fw_lvf_stub' auf lvf_stub in C5UI
  VN292A/B, V292A/B    Version 2.92

  PYTHONPATH=build/pytools:build/pylib python3 tools/cave/build_stage_c5ui.py [--entries|--check|--quick]
"""
import argparse, re, struct, sys, tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT / "tools/cave"))
sys.path.insert(0, str(ROOT / "tools"))
import build_stage12 as s12                     # noqa: E402
import build_stage_eye2 as e2                   # noqa: E402
import build_stage_hpdiag as H                  # noqa: E402
import build_stage_c5 as C5                     # noqa: E402
import build_stage_c5b as B                     # noqa: E402
import build_stage_c5c as Cc                    # noqa: E402
import build_stage_public287 as P7              # noqa: E402

ROM = 0x02000000
C5_DIR = ROOT / "tools/c5"
SRC, LDS = C5_DIR / "c5_menu4.c", C5_DIR / "c5_menu4.ld"
UI_ADDR, UI_SLOT = 0x02B5D000, 0x3000
OLD_C5C, OLD_C5C_END = 0x02AF0800, 0x02AF1800                # Slot C5CE (2.91), bleibt leer
OLD_GRP, OLD_GRP_END = 0x02AF1C00, 0x02AF2200                # Slot C5GRP3, bleibt leer
EXT_SIZE = 0x40                                               # c5_menu4.c EXT_SIZE
OBJ_SIZE = C5.TEST_OBJ_SIZE + EXT_SIZE
VT_SLOT_INIT, VT_SLOT_FOCUS_IN = 0x98, 0xC0
FLAGS = ["-Os", "-g", "-I", str(ROOT / "tools/mod")]
NEW_VER = 292
# Firmware-Kodierung der Latein-Spalten (notes/stage_c5ui.md 2): ASCII 0x20..0x7e -> c - 0x1e, Umlaute aus deutschen
# Firmware-Texten ("L{6d}schen", "w{6e}hlen", "pr{6f}fen", "Gro{70}", "{71}berbel.", "{72}ffnet", "{73}ndert")
LATIN = {0xE4: 0x6E, 0xF6: 0x6D, 0xFC: 0x6F, 0xDF: 0x70, 0xDC: 0x71, 0xD6: 0x72, 0xC4: 0x73}

DESC = {
    "C5UI": ("C-Blob 2.92 (zig, tools/c5/c5_menu4.c): Menueseiten C5/C6 neu (UI-Review): Zeilentabelle fuer beide Seiten, "
             "Firmware-Ressourcentext (Typ 3) mit Nummer 27..39 und Wertspalte, deutsch bei Kamerasprache Deutsch, rechts = "
             "an / links = aus / OK = umschalten, Objektivzeile mit Bearbeitungsmodus, Seite nach Eintrittsrichtung, "
             "Reiter 5+6 mit Unterstrich; GUI-Gruppe 0x1410 im Blob; lvf_stub/lvf_text wie 2.91"),
    "C5DATC": "Daten Menueseite C5 (2.92): wie C5DATB, vtable-Kopie mit c5_build/c5_init/c5_focus/c5_focus_in/c5_event aus C5UI",
    "C5F2": ("Factory-Stub Screen 0x68 (2.92): wie C5F, aber Objekt 0x%X statt 0xE8 (TEST-MODE-Objekt + Seitenerweiterung "
             "fuer Bearbeitungsmodus/Objektivtext von C5UI)" % OBJ_SIZE),
    "MLVW": "C-Blob 2.92 (zig, tools/mod/mod_lvmeter.c -DMOD_SW -DMOD_EN): wie MLVV, 'b fw_lvf_stub' auf lvf_stub in C5UI",
}


# ===========================================================================
# Bau
# ===========================================================================
def encode_txt(code, sym, base=UI_ADDR):
    """.c5txt (Latin-1) -> Firmware-Kodierung; liefert (code, [(adresse, text)])"""
    a, e = sym["__c5txt_start"] - base, sym["__c5txt_end"] - base
    out, texts, cur, start = bytearray(code), [], [], a
    for i in range(a, e):
        b = code[i]
        if b == 0:
            texts.append((base + start, bytes(cur).decode("latin-1")))
            cur, start = [], i + 1
            continue
        if 0x20 <= b < 0x7F:
            out[i] = b - 0x1E
        elif b in LATIN:
            out[i] = LATIN[b]
        else:
            raise AssertionError(f"Zeichen {b:#x} in .c5txt @{base + i:#x} nicht kodierbar")
        cur.append(b)
    assert not cur, "Text ohne Abschluss"
    return bytes(out), texts


def build(defs=()):
    elf = Path(tempfile.mkdtemp()) / "c5ui.elf"
    e2.zig("cc", *e2.CFLAGS, *FLAGS, *defs, str(SRC), "-o", str(elf), "-T", str(LDS), "-Wl,--gc-sections",
           "-Wl,--entry=c5_build", *[f"-Wl,-u,{f}" for f in ("c5_tab5", "c5_event", "c5_focus", "c5_init", "c5_focus_in",
                                                              "lvf_stub", "lvf_text", "c5_group")], capture=True)
    code, sym = H._text(elf.read_bytes(), UI_ADDR)
    code += b"\xff" * (-len(code) % 4)
    assert sym["c5_build"] == UI_ADDR and len(code) <= UI_SLOT, (hex(sym["c5_build"]), len(code))
    for f in ("c5_event", "c5_focus", "c5_init", "c5_focus_in", "c5_tab5", "lvf_stub", "lvf_text", "c5_group"):
        assert UI_ADDR <= sym[f] < UI_ADDR + len(code) and sym[f] % 4 == 0, f
    code, texts = encode_txt(code, sym)
    return code, sym, texts


def data_blob(sym):
    d = bytearray(B.data_blob(sym))
    vt = C5.VT_COPY - C5.CAVE + 8
    for slot, f, orig in ((VT_SLOT_INIT, "c5_init", 0x024AC32C), (VT_SLOT_FOCUS_IN, "c5_focus_in", 0x024ACC98)):
        assert struct.unpack_from("<I", d, vt + slot)[0] == orig
        struct.pack_into("<I", d, vt + slot, sym[f])
    return bytes(d)


def src_factory():
    return C5.src_factory().replace(f"mov   r0, #{C5.TEST_OBJ_SIZE:#x}", f"mov   r0, #{OBJ_SIZE:#x}")


def build_all():
    code, sym, texts = build()
    blobs = {"C5UI": (code, sym), "MLVW": P7.build_mlv(sym["lvf_stub"])}
    return blobs, texts


def versions():
    mj, mn = divmod(NEW_VER, 100)
    asc = f"{mj}.{mn:02d}".encode()
    d = "2.91 mit neu gestalteten Menueseiten C5/C6 (UI-Review: Tabelle, Wertspalte, Sprache, Bedienung)"
    return {f"VN{NEW_VER}A": (0x0200011C, b"\x0c\x01", bytes([mn, mj]), f"Binaeres Versionsfeld KopieA: {asc.decode()} ({d})"),
            f"VN{NEW_VER}B": (0x0202001C, b"\x0c\x01", bytes([mn, mj]), f"Binaeres Versionsfeld KopieB: {asc.decode()}"),
            f"V{NEW_VER}A": (0x02000164, b"1.12", asc, f"ASCII KopieA: Menue 'Ver:{asc.decode()}'"),
            f"V{NEW_VER}B": (0x02020064, b"1.12", asc, f"ASCII KopieB: {asc.decode()}")}


def entries(blobs):
    from apply_patch import PATCHES
    code, sym = blobs["C5UI"]
    fac = s12.asm(src_factory(), C5.C5F_ADDR)
    assert len(fac) == len(PATCHES["C5F"][2])
    e = {"C5UI": (UI_ADDR, b"\xff" * len(code), code, DESC["C5UI"]),
         "C5DATC": (PATCHES["C5DATB"][0], PATCHES["C5DATB"][1], data_blob(sym), DESC["C5DATC"]),
         "C5F2": (C5.C5F_ADDR, PATCHES["C5F"][1], fac, DESC["C5F2"]),
         "MLVW": (P7.MLV_ADDR, b"\xff" * len(blobs["MLVW"][0]), blobs["MLVW"][0], DESC["MLVW"])}
    for (name, gid, hook), n in zip(Cc.CPAGES, "1234"):
        e[f"HC5U{n}"] = (hook, PATCHES[f"HC5D{n}"][1], C5.bl_insn(hook, sym["c5_tab5"]),
                         f"Aufbau {name} (Gruppe {gid:#x}): wie HC5D{n}, Ziel c5_tab5 aus C5UI (Reiter 5 und 6)")
    e.update(versions())
    return e


REPL = {"C5CE": "C5UI", "C5DATB": "C5DATC", "C5F": "C5F2", "MLVV": "MLVW", **{f"HC5D{n}": f"HC5U{n}" for n in "1234"}}
DROP = ("C5GRP3",)


def patch_list():
    import build_all
    base = build_all.STAGES["291"][2].replace(build_all.ver(291), build_all.ver(NEW_VER)).split(",")
    return [REPL.get(k, k) for k in base if k not in DROP]


S291_PATH = ROOT / "build/fwdc230b_dec_s291.bin"


def image292(res):
    """s291 -> 2.92 ohne Ausgleichswort (Probe/Selbsttest): ersetzte Patches auf ihre Originalbytes, neue darauf"""
    from apply_patch import PATCHES
    d = bytearray(S291_PATH.read_bytes())
    for old in list(REPL) + list(DROP):
        a, o, n, _ = PATCHES[old]
        assert bytes(d[a - ROM:a - ROM + len(n)]) == n, f"s291: {old} fehlt"
        d[a - ROM:a - ROM + len(n)] = o
    for k, (a, o, n, _) in res.items():
        cur = bytes(d[a - ROM:a - ROM + len(o)])
        if k.startswith("V"):
            assert cur in (bytes([91, 2]), b"2.91"), k
        else:
            assert cur == o, f"s291: {k} belegt"
        d[a - ROM:a - ROM + len(n)] = n
    return bytes(d)


# ===========================================================================
# Selbsttests
# ===========================================================================
RES = 0x01410000
R_ROOT, R_TAB, R_TAB5, R_TAB6, R_ULINE = RES, RES + 2, RES + 0x1A, RES + 0x1B, RES + 0x1C
R_ROWC = lambda i: RES + 3 + i
R_FRAME = lambda i: RES + 0x1D + i
R_NAME, R_VAL, R_BAR, R_RARR, R_LARR = (lambda i, k=k: RES + 0x30 + 8 * i + k for k in range(5))
TAB5_X, TAB6_X = 464, 512
SW1, SW2 = 0x151, 0x2AD
# Spezifikation der Zeilen (Review 6b; Bits wie c5_menu3.c / mod_sw.h / c5_gates.py):
# (Name-Zeile, Setting, Bit, Bit gesetzt = AUS, braucht INI, Lichter/Normal) bzw. "lens" / None
ROWS = [
    [("r_lens", "lens"), ("r_mapv", SW2, 6, 0, 0, 0), ("r_aiso", SW2, 2, 1, 1, 0), ("r_cw", SW2, 0, 0, 1, 1),
     ("r_eye", SW1, 5, 1, 0, 0), ("r_hp", SW1, 2, 1, 0, 0), ("r_rvz", SW2, 5, 0, 0, 0)],
    [("r_warn", SW2, 1, 0, 1, 0), ("r_foc", SW2, 4, 0, 1, 0), ("r_prof", SW2, 3, 0, 1, 0), ("r_gold", SW1, 7, 0, 0, 0),
     ("r_mono", SW1, 0, 1, 0, 0), ("r_fx", SW1, 1, 1, 0, 0), ("r_blank", None)],
]
TEXTS = {   # Name-Zeile -> (EN, DE)
    "r_lens": ("27.Lens", "27.Objektiv"), "r_mapv": ("28.M Lens Aperture", "28.M-Objektiv Blende"),
    "r_aiso": ("29.Auto ISO Shutter", "29.Auto-ISO Zeit"), "r_cw": ("30.CW Meter", "30.Mittenbetont"),
    "r_eye": ("31.Eye Detection", "31.Augenerkennung"), "r_hp": ("32.Half Press Zoom", "32.Halbdruck-Lupe"),
    "r_rvz": ("33.Zoom to AF Point", "33.Zoom auf AF-Punkt"), "r_warn": ("34.LV Shutter Warn", "34.LV Zeitwarnung"),
    "r_foc": ("35.LV Focus Meter", "35.LV Sch\xe4rfewert"), "r_prof": ("36.LV Lens Name", "36.LV Objektivname"),
    "r_gold": ("37.LV Golden Hour", "37.LV Goldene Stunde"), "r_mono": ("38.Mono Lever", "38.Mono-Hebel"),
    "r_fx": ("39.Fx Looks", "39.Fx Looks"), "r_on": ("On", "Ein"), "r_off": ("Off", "Aus"),
    "r_noini": ("On, no INI", "Ein o. INI"), "r_hl": ("Highlight", "Lichter"), "r_hlni": ("No INI", "INI fehlt"),
    "r_norm": ("Normal", "Normal"), "r_blank": (" ", " "), "r_5": ("5", "5"), "r_6": ("6", "6"),
}
EV_MENU, EV_OK, EV_UP, EV_DOWN, EV_LEFT, EV_RIGHT = 0x0F, 0x1D, 0x1E, 0x1F, 0x20, 0x21
EV_FP, EV_FM, EV_RP, EV_RM = 0x2A, 0x2B, 0x2C, 0x2D
FWA = dict(cur_get=0x026F1A50, init_orig=0x024AC32C, focus_in_orig=0x024B15BC, lang=0x02874138, txt_row=0x02873B08,
           txt_mode=0x02708224, row0=0x0270822C, row1=0x02708238, dirty=0x0270AA64, color=0x0270813C, grey=0x0270AAE0,
           lens_type=0x026F5038, ml_next=0x02AF5800, ml_label=0x02AF5804, mru_get=0x02700E7C, mru_put=0x02700E50,
           cur_put=0x026F1A38, scr_mgr=0x026D6364, scr_rec=0x026DA26C, tree_mode=0x026FF2C4, tree_bg=0x026FF300,
           tree_f8=0x026FF324)
LANG_OBJ, OBJ0, VT_OWN, HV = 0x40400000, 0x50090000, 0x500C0000, 0x60009000
P2_OFF = 0x14 + 0x1C0 + (SW2 - 0x180)
ANCHOR = 0x40409518
PARAM = 0x40700000                                      # Eintrittsparameter (c5_init r1)
MGR, REC68 = 0x40500000, 0x40510000                     # V2: Screen-Verwaltung, Satz von 0x68


def texts_ok(code, sym, texts):
    """jede Textzeile {EN, EN, DE} zeigt auf die erwarteten kodierten Texte"""
    t = dict(texts)
    for name, (en, de) in TEXTS.items():
        a = sym[name]
        p = struct.unpack_from("<3I", code, a - UI_ADDR)
        assert p[0] == p[1] and t.get(p[0]) == en and t.get(p[2]) == de, (name, [t.get(x) for x in p])
    used = {struct.unpack_from("<I", code, sym[n] - UI_ADDR + 4 * k)[0] for n in TEXTS for k in range(3)}
    assert used == set(t), "unbenutzte oder fehlende Texte"
    for a, s in texts:
        for ch in s:
            assert 0x20 <= ord(ch) < 0x7F or ord(ch) in LATIN, (s, ch)
    return len(texts)


def group_parse(code, sym):
    g, out = sym["c5_group"] - UI_ADDR, {}
    while True:
        rid, typ, data, w3, w4 = struct.unpack_from("<5I", code, g)
        g += 20
        if rid == 0:
            break
        assert rid >> 12 == 0x1410 and rid not in out, hex(rid)
        assert typ in (1, 3, 0xA, 0xB, 0x16), (hex(rid), typ)
        assert w3 & 0xFF == (0 if typ == 0x16 else 3), hex(rid)
        if typ == 3:
            assert (UI_ADDR <= data < UI_ADDR + len(code) and data in {sym[n] for n in TEXTS}) or data == 0x02E39630, hex(rid)
        out[rid] = (typ, data, w3 >> 16, w4 & 0xFFFF)
    return out


class Emu:
    """c5_menu4.c-Funktionen im Emulator (build_stage_c5.run): Settings 0x151/0x2AD/0x94 im Store (Getter echt),
    eigene Widgets mit protokollierter vtable (vt+0x1c Sichtbarkeit, vt+0x2c Lage)"""
    def __init__(self, code, sym):
        self.code, self.sym = code, sym
        self.fo = Cc.foc_off()

    def run(self, fn, args, focus=R_TAB, v151=0, v2ad=0, idx=12, lang=2, ini=False, meter=1, ltype=5, edit=None,
            prev=0x44, magic=True, msave=1, mrow=0xFF, mscr=0x44, rkind=1):
        sym, log, objs = self.sym, [], {}
        S, PG, CAM, TC = C5.STORE, C5.PAGE, C5.CAMOBJ, C5.TABCTX
        fo = self.fo

        def obj(res):
            if res not in objs:
                a = OBJ0 + 0x100 * len(objs)
                objs[res] = a
            return objs[res]

        def pre(uc, st):
            uc.mem_write(PG + 0xD4, struct.pack("<I", focus))
            uc.mem_write(PG + 0xB4, struct.pack("<I", CAM))
            uc.mem_write(PG + 200, struct.pack("<I", TC))
            uc.mem_write(PG + 0xE6, bytes([0x5A]))                          # veraltet: c5_init muss param+8 lesen
            uc.mem_write(PARAM + 8, bytes([prev]))                           # Eintrittsparameter +8 = Vorgaenger
            uc.mem_write(PG + 0xE8, struct.pack("<IBB", 0x31553543 if magic else 0, edit or 0, lang == 2))
            uc.mem_write(CAM + 0xC, struct.pack("<I", S))
            uc.mem_write(S + C5.SET_OFF, bytes([v151]))
            uc.mem_write(S + P2_OFF, bytes([v2ad]))
            uc.mem_write(S + 0x23C8, bytes([3]))
            uc.mem_write(S + fo, bytes([idx]))
            uc.mem_write(S + Cc.MRU_OFF, bytes([idx] + [0] * 8))
            uc.mem_write(LANG_OBJ + 8, bytes([lang]))
            uc.mem_write(PG, struct.pack("<I", VT_OWN))                      # V2: Seite vt+0x78 (zeichnen)
            uc.mem_write(PG + 0xC, struct.pack("<I", VT_OWN))                # V2: Baum page+0xc vt+0x10/0x14
            uc.mem_write(REC68, bytes([0x68, rkind]))                        # V2: Satz des Screens 0x68
            for k in range(0, 0x100, 4):
                uc.mem_write(VT_OWN + k, struct.pack("<I", HV + k))
            for i in range(64):
                uc.mem_write(OBJ0 + 0x100 * i, struct.pack("<II", VT_OWN, 0x500D0000 + 0x100 * i))   # vptr, Textobjekt
            if ini:
                blk = 0x40600000
                uc.mem_write(ANCHOR, struct.pack("<I", 0x32444F4D))
                uc.mem_write(ANCHOR + 0x18, struct.pack("<I", blk))
                uc.mem_write(blk, struct.pack("<4I", 0x4746434D, blk, 0x1234, 2))
            else:
                uc.mem_write(ANCHOR, bytes(0x20))

        rev = lambda a: next((r for r, o in objs.items() if o == a), a)

        def put(r, sk, st):
            off = {SW1: C5.SET_OFF, SW2: P2_OFF, Cc.FOC_ID: fo, 0x2AC: None}[r[1]]
            log.append(("put", r[1], r[2] & 0xFF, r[3]))
            if off is not None:
                st["uc"].mem_write(S + off, bytes([r[2] & 0xFF]))
            return 0
        F = C5.FW
        ret = {
            F["find"]: lambda r, sk, st: obj(r[1]),
            F["set_put"]: put,
            F["cam"]: lambda r, sk, st: CAM,
            F["goto"]: lambda r, sk, st: log.append(("goto", r[1], r[2])) or 0,
            F["tab_next"]: lambda r, sk, st: log.append(("tab_next", r[1], r[2], r[3], sk[0], sk[1], sk[2])) or 0x3D,
            F["debug"]: lambda r, sk, st: 0x77,
            F["event_orig"]: lambda r, sk, st: log.append(("orig", r[1], r[2], r[3])) or 0,
            FWA["cur_get"]: lambda r, sk, st: {0x55: meter, 0x158: msave, 0xDE: mrow, 0xDD: mscr}[r[1]],
            FWA["cur_put"]: lambda r, sk, st: log.append(("cur_put", r[1], r[2])) or 0,
            FWA["scr_mgr"]: lambda r, sk, st: MGR,
            FWA["scr_rec"]: lambda r, sk, st: (REC68 if (r[0], r[1]) == (MGR, 0x68) else 0),
            FWA["tree_mode"]: lambda r, sk, st: log.append(("tree_mode", r[0], r[1], r[2])) or 0,
            FWA["tree_bg"]: lambda r, sk, st: log.append(("tree_bg", r[0], r[1])) or 0,
            FWA["tree_f8"]: lambda r, sk, st: log.append(("tree_f8", r[0], r[1], r[2])) or 0,
            HV + 0x10: lambda r, sk, st: log.append(("tree10", r[0], r[1])) or 0,
            HV + 0x14: lambda r, sk, st: log.append(("tree14", r[0])) or 0,
            HV + 0x78: lambda r, sk, st: log.append(("draw", r[0], r[1])) or 0,
            FWA["init_orig"]: lambda r, sk, st: log.append(("init_orig", r[0], r[1])) or 0,
            FWA["focus_in_orig"]: lambda r, sk, st: log.append(("focus_in_orig", r[1])) or 0,
            FWA["lang"]: lambda r, sk, st: LANG_OBJ,
            FWA["row0"]: lambda r, sk, st: log.append(("row", rev(r[0]), r[1])) or 0,
            FWA["row1"]: lambda r, sk, st: log.append(("row1", rev(r[0]), r[1])) or 0,
            FWA["txt_mode"]: lambda r, sk, st: log.append(("mode", rev(r[0]), r[1], r[2])) or 0,
            FWA["dirty"]: lambda r, sk, st: 0,
            FWA["txt_row"]: lambda r, sk, st: 0,
            FWA["grey"]: lambda r, sk, st: log.append(("grey", rev(r[0]), r[1])) or 0,
            FWA["color"]: lambda r, sk, st: log.append(("color", rev(r[0]), r[1])) or 0,
            FWA["lens_type"]: lambda r, sk, st: ltype,
            FWA["ml_next"]: lambda r, sk, st: log.append(("ml_next", r[0], r[1], r[2])) or
            ((r[1] + (1 if r[2] else -1)) % Cc.FOC_N),
            FWA["ml_label"]: lambda r, sk, st: 0,
            FWA["mru_get"]: lambda r, sk, st: st["uc"].mem_read(S + Cc.MRU_OFF + r[1], 1)[0],
            FWA["mru_put"]: lambda r, sk, st: st["uc"].mem_write(S + Cc.MRU_OFF + r[2], bytes([r[1] & 0xFF])) or 0,
            HV + 0x1C: lambda r, sk, st: log.append(("vis", rev(r[0]), r[1])) or 0,
            HV + 0x2C: lambda r, sk, st: log.append(("pos", rev(r[0]),) + struct.unpack("<ii", bytes(st["uc"].mem_read(r[1], 8)))) or 0,
        }
        st = C5.run(sym[fn], UI_ADDR, UI_ADDR + len(self.code), [(UI_ADDR, self.code)], args=args, pre=pre, ret=ret,
                    raw=[C5.RAW_GET, C5.RAW_RD, C5.RAW_BANK, (0x026FDFAC, 0x026FDFB8)])
        uc = st["uc"]
        st["v151"] = uc.mem_read(S + C5.SET_OFF, 1)[0]
        st["v2ad"] = uc.mem_read(S + P2_OFF, 1)[0]
        st["idx"] = uc.mem_read(S + fo, 1)[0]
        st["edit"] = uc.mem_read(PG + 0xE8 + 4, 1)[0]
        st["rkind"] = uc.mem_read(REC68 + 1, 1)[0]
        st["prev"] = uc.mem_read(PG + 0xE6, 1)[0]
        st["log"] = log
        st["other"] = [c for c in st["calls"] if c[0] != "vcall"]
        return st


def model_label(sym, pg, i, v151, v2ad, ini, meter, ltype, edit):
    """erwartete (Name-Zeile, Wert-Zeile oder 'lens', grau, linker Pfeil, rechter Pfeil)"""
    r = ROWS[pg][i]
    if r[1] is None:
        return sym[r[0]], sym["r_blank"], 0, 0, 0
    if r[1] == "lens":
        return sym[r[0]], "lens", 0, edit, 1
    _, sid, bit, setoff, need_ini, cw = r
    on = ((v151 if sid == SW1 else v2ad) >> bit & 1) ^ setoff
    if not on:
        return sym[r[0]], sym["r_norm" if cw else "r_off"], 0, 1, 1
    if need_ini and not ini:
        return sym[r[0]], sym["r_hlni" if cw else "r_noini"], 1, 1, 1
    if cw:
        return sym[r[0]], sym["r_hl"], int(meter == 2 or (meter == 0 and ltype > 2)), 1, 1
    return sym[r[0]], sym["r_on"], 0, 1, 1


def check_labels(em, st, pg, v151, v2ad, ini, meter, ltype, edit, lang, v2=False):
    sym = em.sym
    rows = {}
    for e in st["log"]:
        if e[0] in ("row", "grey", "vis"):
            rows.setdefault((e[0], e[1]), []).append(e[2])
    for i in range(7):
        nm, val, grey, la, ra = model_label(sym, pg, i, v151, v2ad, ini, meter, ltype, edit)
        assert rows[("row", R_NAME(i))][-1] == nm, (pg, i)
        got = rows[("row", R_VAL(i))][-1]
        if val == "lens":
            assert got == C5.PAGE + 0xE8 + 8, hex(got)                   # x->lrow in der Seitenerweiterung
        else:
            assert got == val, (pg, i, hex(v151), hex(v2ad), ini, meter, ltype, hex(got), hex(val))
        assert rows[("grey", R_VAL(i))][-1] == grey, (pg, i, hex(v151), hex(v2ad), ini, meter)
        assert rows[("vis", R_LARR(i))][-1] == la and rows[("vis", R_RARR(i))][-1] == ra, (pg, i)
    pos = {e[1]: e[2:] for e in st["log"] if e[0] == "pos"}
    for i in range(7):
        vx = 280 if ROWS[pg][i][1] == "lens" else 486                        # LENS_X / VAL_X
        assert pos[R_VAL(i)] == (vx, 64 + 48 * i + 4) and pos[R_LARR(i)] == (vx - 20, 64 + 48 * i), (pg, i, pos)
    modes = {e[1]: e[2:] for e in st["log"] if e[0] == "mode"}
    tabs = (R_TAB5, R_TAB6)
    assert {v[0] for k, v in modes.items() if k not in tabs or not v2} == {0 if lang == 2 else 1}, modes   # 0 = Spalte 2
    act, inact = (R_TAB5, R_TAB6) if pg == 0 else (R_TAB6, R_TAB5)
    col = {e[1]: e[2] for e in st["log"] if e[0] == "color"}
    gr = {e[1]: e[2] for e in st["log"] if e[0] == "grey"}
    if v2:      # 2.92.2: Modus 2 (fette Ziffernschrift) bei Latein-Sprachen, sonst 1; Farben der Reiter-Icons, kein Grau
        latin = lang <= 7 or 14 <= lang <= 19
        assert modes[R_TAB5] == modes[R_TAB6] == (1, int(latin)), modes
        assert col[act] == 0x3D and col[inact] == 0x27 and gr[act] == gr[inact] == 0
    else:
        assert col[act] == 0x3D and col[inact] == 4 and gr[act] == 0 and gr[inact] == 1
    pos = {e[1]: e[2:] for e in st["log"] if e[0] == "pos"}
    x0 = TAB6_X if pg else TAB5_X
    assert pos[R_ULINE] == (x0, 44) and [pos[R_FRAME(k)] for k in range(4)] == \
        [(x0, 0), (x0, 44), (x0, 4), (x0 + 44, 4)], pos


def selftest_emu(code, sym, v2=False, v3=False):
    import random
    rnd = random.Random(292)
    em = Emu(code, sym)
    n = {"init": 0, "switch": 0, "lens": 0, "nav": 0}
    # 1. c5_init: Seite nach Herkunft, alle Zeilen beschriftet (Tabelle == Spezifikation), Init des Originals zuerst
    vals = [0, 0xFF, 0x80, 0x7F, 0x24, 0x5A] + [rnd.randrange(256) for _ in range(20)]
    for v151 in vals:
        for v2ad in vals[::3]:
            for prev, want in ((0x44, 0), (0x37, 1), (0x68, None), (0x46, None), (0, None)):
                for ini, meter, ltype, lang in ((0, 1, 5, 2), (1, 1, 5, 0), (1, 2, 5, 2), (1, 0, 5, 2), (1, 0, 1, 2),
                                                (1, 1, 5, 9)):
                    if lang == 9 and not v2:
                        continue
                    mscr = (0x44, 0x68)[v151 & 1]
                    st = em.run("c5_init", (C5.PAGE, PARAM), v151=v151, v2ad=v2ad, prev=prev, ini=ini,
                                meter=meter, ltype=ltype, lang=lang, mscr=mscr)
                    if v2:
                        # 2.92.2: Satz 0x68 Art 0, 0xdd = 0x68 (wie FUN_022f9828), TEST-MODE-Init nachgebaut mit
                        # Menuehintergrund (Flag 0x4000 = 1), zeichnen zuletzt; page+0xe6 = param+8
                        T = C5.PAGE + 0xC
                        tail = [("tree10", T, C5.PAGE), ("tree_mode", T, 3, 0), ("tree14", T), ("tree_bg", T, 1),
                                ("tree_f8", T, 1, 2), ("draw", C5.PAGE, 1)]
                        assert st["log"][-6:] == tail, st["log"][-7:]
                        assert not [e for e in st["log"][:-6] if e[0] in ("tree10", "tree14", "tree_bg", "draw")]
                        assert st["rkind"] == 0 and st["prev"] == prev
                        assert [e for e in st["log"] if e[0] == "cur_put"] == \
                            ([] if mscr == 0x68 else [("cur_put", 0xDD, 0x68)]), st["log"]
                        assert not [e for e in st["log"] if e[0] == "init_orig"]
                    else:
                        # Original-Init (zeichnet den Baum) erst NACH Seitenwahl und Beschriftung (2.92 Abschnitt 9)
                        assert st["log"][-1] == ("init_orig", C5.PAGE, PARAM), st["log"][-2:]
                        assert [e for e in st["log"] if e[0] == "init_orig"] == [st["log"][-1]]
                    pg = (v2ad >> 7) if want is None else want
                    assert st["v2ad"] == (v2ad & 0x7F) | pg << 7 and st["v151"] == v151
                    assert [e for e in st["log"] if e[0] == "put"] == ([] if pg == v2ad >> 7 else
                                                                         [("put", SW2, (v2ad & 0x7F) | pg << 7, 0)])
                    check_labels(em, st, pg, v151, v2ad, ini, meter, ltype, 0, lang, v2)
                    n["init"] += 1
    # 2. Schalterzeilen: rechts = an, links = aus (idempotent), OK = umschalten; nur das eine Bit, sonst nichts
    for pg in (0, 1):
        for i in range(7):
            r = ROWS[pg][i]
            for ev in (EV_LEFT, EV_RIGHT, EV_OK):
                for v in vals[:12]:
                    v2 = (v & 0x7F) | pg << 7
                    st = em.run("c5_event", (C5.PAGE, ev, 0x1234, 0x5678), focus=R_ROWC(i), v151=v, v2ad=v2, idx=12)
                    if r[1] is None:
                        assert st["v151"] == v and st["v2ad"] == v2 and not st["log"] and not st["other"], (pg, i, ev)
                        continue
                    if r[1] == "lens":
                        assert st["v151"] == v and st["v2ad"] == v2 and st["idx"] == 12
                        assert st["edit"] == (ev != EV_LEFT), (ev, st["edit"])
                        continue
                    _, sid, bit, setoff, _, _ = r
                    old = v if sid == SW1 else v2
                    m = 1 << bit
                    new = old ^ m if ev == EV_OK else (old & ~m) | ((m if ev == EV_RIGHT else 0) ^ (m if setoff else 0))
                    got = st["v151"] if sid == SW1 else st["v2ad"]
                    assert got == new, (pg, i, hex(ev), hex(old), hex(got), hex(new))
                    assert (st["v2ad"] if sid == SW1 else st["v151"]) == (v2 if sid == SW1 else v)
                    puts = [e for e in st["log"] if e[0] == "put"]
                    assert puts == ([] if new == old else [("put", sid, new, 0)]), puts
                    assert not [e for e in st["log"] if e[0] in ("orig", "goto", "tab_next")]
                    n["switch"] += 1
    # 3. Objektivzeile im Bearbeitungsmodus
    for idx in (0, 12, 37):
        for ev, p3, exp_idx, exp_edit, orig in ((EV_LEFT, 0, (idx - 1) % 38, 1, 0), (EV_RIGHT, 0, (idx + 1) % 38, 1, 0),
                                                 (EV_RP, 2, (idx + 2) % 38, 1, 0), (EV_RM, 9, (idx - 6) % 38, 1, 0),
                                                 (EV_OK, 0, idx, 0, 0), (EV_MENU, 0, idx, 0, 0), (EV_UP, 0, idx, 0, 1)):
            st = em.run("c5_event", (C5.PAGE, ev, p3, 0x5678), focus=R_ROWC(0), v2ad=0x41, idx=idx, edit=1)
            assert st["idx"] == exp_idx and st["edit"] == exp_edit, (idx, hex(ev), st["idx"], st["edit"])
            assert bool([e for e in st["log"] if e[0] == "orig"]) == bool(orig), (hex(ev), st["log"])
            assert st["v2ad"] == 0x41 and st["v151"] == 0
            n["lens"] += 1
    # Bearbeitungsmodus endet, wenn der Fokus die Objektivzeile verlaesst (vt+0xc0)
    for res, keep in ((R_ROWC(0), 1), (R_ROWC(1), 0), (R_TAB, 0), (R_ROWC(6), 0)):
        for mrow in (0xFF, 1):
            st = em.run("c5_focus_in", (C5.PAGE, res), edit=1, mrow=mrow)
            assert st["log"][0] == ("focus_in_orig", res) and st["edit"] == keep
            assert [e[2] for e in st["log"] if e[0] == "vis" and e[1] == R_FRAME(0)] == [int(res == R_TAB)]
            want = 0xFF if res == R_TAB else (res - R_ROWC(0)) | (0x80 if v3 else 0)   # 2.92.3: Kennbit 0x80
            assert [e for e in st["log"] if e[0] == "cur_put"] == \
                ([("cur_put", 0xDE, want)] if v2 and want != mrow else []), st["log"]
    # 4. Reiterzeile / Raeder / Rest: Seitenwechsel per Neueintritt, sonst Reiterwechsel wie C4, Rest an das Original
    for pg in (0, 1):
        for focus in (R_TAB, R_ROWC(2)):
            for ev in range(0x41):
                p3 = 3
                st = em.run("c5_event", (C5.PAGE, ev, p3, 0x5678), focus=focus, v2ad=pg << 7 | 0x15, v151=0x20, mrow=3)
                lg = [e for e in st["log"] if e[0] in ("orig", "goto", "tab_next", "put")]
                cp = [e for e in st["log"] if e[0] == "cur_put"]
                if focus != R_TAB and ev in (EV_LEFT, EV_RIGHT, EV_OK):
                    continue                                                    # Schalter, oben geprueft
                fwd = ev in (EV_RIGHT, EV_RP, EV_FP)
                if ev in (EV_LEFT, EV_RIGHT) and focus != R_TAB:
                    exp = []
                elif ev in (EV_LEFT, EV_RIGHT, EV_RP, EV_RM) and fwd != bool(pg):
                    exp = [("put", SW2, (pg ^ 1) << 7 | 0x15, 0), ("goto", 0x68, ev)]
                elif ev in (EV_LEFT, EV_RIGHT, EV_RP, EV_RM, EV_FP, EV_FM):
                    step = 1 if ev in (EV_LEFT, EV_RIGHT) else p3
                    exp = [("tab_next", 0x68, int(fwd), step, 0, 0x77, int(ev in (EV_FP, EV_FM))), ("goto", 0x3D, ev)]
                elif v2 and ev in (3, 0x10, 0x34, 6, 0x0B, 0x2E):       # 2.92.2: wie C4 FUN_024a9c0c
                    exp = [("goto", 0xC1 if ev in (3, 0x10, 0x34) else 0xC2 if ev == 6 else 0xC3, ev)]
                else:
                    exp = [("orig", ev, p3, 0x5678)]
                assert lg == exp, (pg, hex(focus), hex(ev), lg, exp)
                # 2.92.2: vor jedem Reiter-/Seitenwechsel gemerkte Zeile 0xde = 0xff (wie C4), sonst nie
                tabchg = ev in (EV_LEFT, EV_RIGHT, EV_RP, EV_RM, EV_FP, EV_FM) and any(e[0] == "goto" for e in exp)
                assert cp == ([("cur_put", 0xDE, 0xFF)] if v2 and tabchg else []), (hex(ev), cp)
                n["nav"] += 1
    # 5. Startfokus und Reiter 5/6 auf C1..C4
    nf = 0
    for msave in (0, 1):
        for mrow in (0xFF, 0, 3, 5, 6, 7, 0x20) + ((0x80, 0x83, 0x85, 0x86, 0x87, 0xA0, 0xFE) if v3 else ()):
            for pg in (0, 1):
                st = em.run("c5_focus", (C5.PAGE, R_ROOT), msave=msave, mrow=mrow, v2ad=pg << 7)
                last = 5 if pg else 6
                r = mrow & 0x7F if v3 and mrow != 0xFF else mrow
                row = v2 and msave and r <= last
                assert st["r0"] == (R_ROWC(r) if row else R_TAB), (msave, mrow, pg, hex(st["r0"]))
                assert [e for e in st["log"] if e[0] == "vis"] == [("vis", R_FRAME(k), int(not row)) for k in range(4)]
                nf += 1
    st = em.run("c5_focus", (C5.PAGE, R_ROWC(3)))
    assert st["r0"] == R_ROWC(3) and not st["log"]
    return f"Emulator: c5_init {n['init']} Zustaende (Seite nach Herkunft, 7 Zeilen x Name/Wert/grau/Pfeile == " \
           f"Spezifikation, Reiter), {n['switch']} Schalterfaelle (rechts an/links aus/OK um, nur ein Bit), " \
           f"{n['lens']} Objektivfaelle (Bearbeitungsmodus), {n['nav']} Navigationsfaelle (Seitenwechsel per Neueintritt, " \
           f"Reiterwechsel wie C4, vorderes Rad Kategorie, Rest == Original), Startfokus {nf} Faelle" + \
           (" (2.92.2: gemerkte Zeile 0xde nur mit 0x158, 0xff vor jedem Wechsel, Satz 0x68 Art 0, 0xdd = 0x68, "
            "Init mit Menuehintergrund, Ziffern Modus 2/Farben)" if v2 else " (Reiterzeile)") + \
           (" (2.92.3: Zeile 0xde mit Kennbit 0x80, Startfokus ohne Kennbit)" if v3 else "")


def selftest_build(code, sym):
    """c5_build im Emulator: jede erzeugte Ressource steht in der Gruppe, Lagen im Bild, Zeilen ueber der Fusslinie"""
    grp = group_parse(code, sym)
    st = C5.run(sym["c5_build"], UI_ADDR, UI_ADDR + len(code), [(UI_ADDR, code)],
                ret={0x02874138: lambda r, sk, st: LANG_OBJ, 0x026F1A50: lambda r, sk, st: 1},
                raw=[C5.RAW_GET, C5.RAW_RD, C5.RAW_BANK, (0x026FDFAC, 0x026FDFB8)],
                pre=lambda uc, st: uc.mem_write(C5.CAMOBJ + 0xC, struct.pack("<I", C5.STORE)))
    w = [(c[1], c[2], c[3]) for c in st["calls"] if c[0] == C5.FW["widget"]]
    regs = [c for c in st["calls"] if c[0] == C5.FW["builder_group"]]
    assert regs and regs[0][2] == sym["c5_group"]
    assert all(r in grp for r, _, _ in w) and len(w) == len({r for r, _, _ in w}) == len(grp), \
        sorted(set(grp) - {r for r, _, _ in w})                               # jede Ressource genau einmal
    for r, x, y in w:
        typ, data, ww, hh = grp[r]
        assert 0 <= x and x + ww <= 720 and 0 <= y and y + max(hh, 0) <= 480, (hex(r), x, y, ww, hh)
    for i in range(7):
        bar = [(x, y) for r, x, y in w if r == R_BAR(i)][0]
        assert bar == (0, 64 + 48 * i) and bar[1] + grp[R_BAR(i)][3] <= 428, bar
    return f"c5_build: {len(w)} Widgets, alle aus der Gruppe 0x1410 ({len(grp)} Eintraege), Zeilen 64 + 48 i, letzte endet " \
           f"bei {64 + 48 * 7} <= 428, Breite 720"


def selftest_audit(code, sym):
    from capstone import Cs, CS_ARCH_ARM, CS_MODE_ARM
    md = Cs(CS_ARCH_ARM, CS_MODE_ARM)
    cend = sym["__c5_code_end"]
    allowed = set(P7.ld_syms_path(LDS).values()) if hasattr(P7, "ld_syms_path") else \
        {int(m.group(2), 16) for m in re.finditer(r"^(\w+)\s*=\s*(0x[0-9A-Fa-f]+);", LDS.read_text(), re.M)}
    bad = ("udiv", "sdiv", "svc", "ldrex", "strex", "cps", "cpsid", "cpsie", "bkpt", "smc", "wfi", "wfe", "ldc", "stc",
           "mcr", "mcrr", "mrrc", "swp", "swpb", "setend", "mrc", "msr", "mrs")
    ext, a, nins, nblx = set(), UI_ADDR, 0, 0
    for i in md.disasm(code[:cend - UI_ADDR], UI_ADDR):
        a = i.address + i.size
        nins += 1
        m, op = i.mnemonic, i.op_str
        assert not (m in bad or m.startswith("v")), f"verboten {i.address:#x} {m}"
        if m.startswith("blx"):
            assert op.startswith("r"), (hex(i.address), op)                  # nur vtable-Aufrufe (Register)
            nblx += 1
        elif m in ("b", "bl") or (m.startswith("b") and len(m) <= 4 and op.startswith("#")):
            t = int(op[1:], 16)
            if not UI_ADDR <= t < cend:
                ext.add(t)
    assert a == cend, f"Disassembly bricht ab bei {a:#x}"
    assert ext <= allowed, sorted(hex(x) for x in ext - allowed)
    # Datenworte: RAM nur der MODC2-Anker, keine Zeiger in die alten Slots
    t0, t1 = sym["__c5txt_start"] - UI_ADDR, sym["__c5txt_end"] - UI_ADDR      # kodierte Texte ausgenommen
    words = {struct.unpack_from("<I", code, k)[0] for k in range(0, len(code) - 3, 4) if k + 4 <= t0 or k >= t1}
    ram = {x for x in words if 0x40000000 <= x < 0x48000000}
    assert ram <= {0x40409518}, sorted(hex(x) for x in ram)
    assert not [x for x in words if OLD_C5C <= x < OLD_C5C_END or OLD_GRP <= x < OLD_GRP_END]
    return f"Audit C5UI: {nins} Befehle, {nblx} blx (vtable), externe Ziele {len(ext)} (alle aus c5_menu4.ld), RAM nur " \
           f"MODC2-Anker, kein Verweis in die alten Slots"


def selftest_static(blobs, texts, res):
    from apply_patch import PATCHES, check_groups
    import build_stage_c5gold2 as G2
    out = []
    code, sym = blobs["C5UI"]
    # Vorgaenger bytegleich (2.87/2.89/2.91 ueber build_stage_c5gold2, 2.91-MLVV)
    g2 = G2.build()
    assert g2["C5CE"][0] == PATCHES["C5CE"][2], "C5CE (2.91) weicht vom Neubau ab"
    assert P7.build_mlv(g2["C5CE"][1]["lvf_stub"])[0] == PATCHES["MLVV"][2]
    out.append(G2.selftest(g2).replace("\n", "; "))
    out.append("C5CE/MLVV (2.91) bytegleich zum Neubau aus c5_menu3.c")
    lvv, lvw = PATCHES["MLVV"][2], blobs["MLVW"][0]
    d = [i for i in range(0, len(lvv), 4) if lvv[i:i + 4] != lvw[i:i + 4]]
    assert len(lvv) == len(lvw) and len(d) == 1 and \
        P7.btarget(struct.unpack_from("<I", lvv, d[0])[0], P7.MLV_ADDR + d[0]) == g2["C5CE"][1]["lvf_stub"] and \
        P7.btarget(struct.unpack_from("<I", lvw, d[0])[0], P7.MLV_ADDR + d[0]) == sym["lvf_stub"], d
    a1 = sym["lvf_stub"]
    out.append(f"MLVW == MLVV bis auf 'b lvf_stub' @0x{P7.MLV_ADDR + d[0]:08X} (-> 0x{a1:08X})")
    # Slots: neuer Slot in 1.12 und 2.91 frei, kein anderer Patch ueberlappt; alte Slots in 2.92 leer
    dec = C5.DEC
    s291 = S291_PATH.read_bytes()
    img = image292(res)
    assert dec[UI_ADDR - ROM:UI_ADDR - ROM + UI_SLOT] == b"\xff" * UI_SLOT == s291[UI_ADDR - ROM:UI_ADDR - ROM + UI_SLOT]
    over = sorted(k for k, v in PATCHES.items() if k != "C5UI" and v[0] < UI_ADDR + UI_SLOT and v[0] + len(v[2]) > UI_ADDR)
    assert not over, over
    for lo, hi in ((OLD_C5C, OLD_C5C_END), (OLD_GRP, OLD_GRP_END)):
        assert img[lo - ROM:hi - ROM] == b"\xff" * (hi - lo), hex(lo)
    # kein Sprung/Zeiger irgendeines 2.92-Patches in die alten Slots
    plist = patch_list()
    hits = []
    for k in plist:
        a, _, n, _ = PATCHES[k]
        for i in range((-a) % 4, len(n) - 3, 4):
            w = struct.unpack_from("<I", n, i)[0]
            t = P7.btarget(w, a + i)
            for v in (w, t):
                if v is not None and (OLD_C5C <= v < OLD_C5C_END or OLD_GRP <= v < OLD_GRP_END):
                    hits.append((k, hex(a + i), hex(v)))
    assert not hits, hits
    err = check_groups(plist)
    assert not err, err
    s292 = ROOT / "build/fwdc230b_dec_s292.bin"
    if s292.exists():
        b = s292.read_bytes()
        diff = [ROM + i for i in range(0, 0x01000000, 4) if b[i:i + 4] != img[i:i + 4]]
        assert diff in ([], [0x020001F0]), [hex(x) for x in diff[:8]]
        out.append("Abbild: s291 + 2.92-Eintraege == build/fwdc230b_dec_s292.bin (ausser Ausgleichswort)")
    out.append(f"Slot {UI_ADDR:#x}+{UI_SLOT:#x} frei (1.12, 2.91, alle Patches), C5UI {len(code)} B; alte Slots C5CE/C5GRP3 "
               f"in 2.92 0xFF und ohne Verweis aus {len(plist)} Patches; check_groups ok")
    out.append(f"Texte: {texts_ok(code, sym, texts)} kodiert, Zeilen {{EN, EN, DE}} == Spezifikation")
    grp = group_parse(code, sym)
    out.append(f"Gruppe 0x1410: {len(grp)} Eintraege, IDs eindeutig, Typen 1/3/0xA/0xB/0x16, Textzeilen im Blob")
    # Seitenerweiterung: c5_ext passt (Pruefung im C-Code), C5F2 alloziert 0xE8 + EXT_SIZE
    fac = res["C5F2"][2]
    assert fac[4:] == PATCHES["C5F"][2][4:] and s12.asm(f"mov r0, #{OBJ_SIZE:#x}", C5.C5F_ADDR) == fac[:4]
    out.append(f"C5F2 == C5F bis auf 'mov r0,#{OBJ_SIZE:#x}' (Objekt + Seitenerweiterung)")
    dat = res["C5DATC"][2]
    old = PATCHES["C5DATB"][2]
    dif = [i for i in range(0, len(dat), 4) if dat[i:i + 4] != old[i:i + 4]]
    vt = C5.VT_COPY - C5.CAVE + 8
    assert sorted(dif) == sorted(vt + s for s in (C5.VT_SLOT_BUILD, VT_SLOT_INIT, C5.VT_SLOT_FOCUS, VT_SLOT_FOCUS_IN,
                                                  C5.VT_SLOT_EVENT)), [hex(x) for x in dif]
    out.append("C5DATC == C5DATB bis auf 5 vtable-Eintraege (+0x8c/+0x98/+0xbc/+0xc0/+0xd4)")
    return "\n".join(out)


def selftest(blobs, texts, res, quick=False):
    code, sym = blobs["C5UI"]
    print(selftest_static(blobs, texts, res))
    print(selftest_audit(code, sym))
    print(selftest_build(code, sym))
    if not quick:
        print(selftest_emu(code, sym))
    print("Selbsttests 2.92 OK")


APPLY_BEGIN = '# C5CE / C5DATB / C5F / HC5D1..4 / MLVV; C5GRP3 entfaellt (Slots 0x02AF0800.. und 0x02AF1C00.. bleiben 0xFF).\nPATCHES.update({\n'
APPLY_END = '})\nDATA_PATCHES |= {"C5DATC"}'


def entry_lines(res):
    out = []
    for k, (addr, orig, new, desc) in res.items():
        o = f'b"\\xff"*{len(orig)}' if orig == b"\xff" * len(orig) and len(orig) > 1 else \
            (f'bytes.fromhex("{orig.hex()}")' if len(orig) > 4 else repr(orig))
        nb = f'bytes.fromhex("{new.hex()}")' if len(new) > 4 else repr(new)
        out.append(f'    "{k}": (0x{addr:08X}, {o}, {nb},\n             "{desc}"),\n')
    return out


def main():
    ap = argparse.ArgumentParser()
    for o in ("--entries", "--check", "--quick"):
        ap.add_argument(o, action="store_true")
    ap.add_argument("--write-apply", action="store_true", help="2.92-Eintraege in tools/apply_patch.py ersetzen")
    ap.add_argument("--image", help="Probe-Abbild (s291 + 2.92-Eintraege, ohne Ausgleichswort) schreiben")
    ap.add_argument("--define", action="append", default=[], help="zusaetzliche -D fuer c5_menu4.c (nur --image)")
    a = ap.parse_args()
    if a.define:
        global FLAGS
        FLAGS = FLAGS + [f"-D{x}" for x in a.define]
    blobs, texts = build_all()
    res = entries(blobs)
    if a.image:
        Path(a.image).write_bytes(image292(res))
        print("Abbild", a.image, len(blobs["C5UI"][0]), "B")
        return 0
    if a.write_apply:
        txt = "".join(entry_lines(res))
        ap_path = ROOT / "tools/apply_patch.py"
        t = ap_path.read_text()
        i0 = t.index(APPLY_BEGIN) + len(APPLY_BEGIN)
        i1 = t.index(APPLY_END, i0)
        ap_path.write_text(t[:i0] + txt + t[i1:])
        for f in (ROOT / "tools/__pycache__").glob("apply_patch*.pyc"):
            f.unlink()
        print("apply_patch.py: Stufe-2.92-Eintraege neu geschrieben")
        return 0
    if a.entries:
        print("".join(entry_lines(res)), end="")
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
    code, sym = blobs["C5UI"]
    print(f"C5UI {len(code)} B (Slot {UI_SLOT:#x}), Code bis {sym['__c5_code_end']:#x}, Texte {len(texts)}")
    selftest(blobs, texts, res, a.quick)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
