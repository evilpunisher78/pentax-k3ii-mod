#!/usr/bin/env python3
"""
build_stage_c5p2.py — Stufe 2.30, Teil "Schalter auf C5 Seite 2" (notes/stage_c5p2.md, Autor 2026-11-22):
  C5C5/C5DAT5/HC5K1..4   C5-Blob = tools/c5/c5_menu3.c mit -DC5_LENS -DC5_PAGE2 (Seite 2 "6": LICHTERMESSUNG, ZEITWARNUNG
                         LV, AUTO ISO ZEIT, PROFILNAME LV, FOKUSWERT LV; Bitmaske Setting 0x2AD, tools/mod/mod_sw.h)
  MAISO2 / MALBL2        Auto-ISO (2.02) / AUTO-ISO-Dialog (2.06) mit -DMOD_SW: an/aus ueber 0x2AD Bit 2 statt AISO = 0
Der LV-Teil (MLVN + Hooks, Versionen, Image) steht in build_stage_lvsw.py; dieser Builder liefert nur seine Eintraege
und prueft sie. 2.04/2.02/2.06 bleiben bytegleich nachbaubar (gleiche Quellen ohne die Schalter).

  PYTHONPATH=build/pytools:build/pylib python3 tools/cave/build_stage_c5p2.py [--quick|--entries|--check]
"""
import argparse, random, struct, sys, tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT / "tools/cave"))
sys.path.insert(0, str(ROOT / "tools"))
import build_stage_eye2 as e2                   # noqa: E402
import build_stage_hpdiag as H                  # noqa: E402
import build_stage_c5 as C5                     # noqa: E402
import build_stage_c5c as Cc                    # noqa: E402
import build_stage_lens as LN                   # noqa: E402
import build_stage_aiso as AI                   # noqa: E402
import build_stage_aisolbl as AL                # noqa: E402

ROM = C5.ROM
P2_ID, P2_PAGE, P2_SW, P2_INV = 0x2AD, 0x80, 5, 0x04
P2_SKIP = 0                                      # 2.56 (build_stage_mlens.py): Bits ohne Zeile, rechts ohne Wirkung
P2_OFF = 0x14 + 0x1C0 + (P2_ID - 0x180)          # FUN_02701ef4 -> FUN_026fdfac (global, wie 0x2AC in build_stage_lens)
MSW_LICHT, MSW_WARN, MSW_AISO, MSW_PROF, MSW_FOCUS = 1, 2, 4, 8, 16
P2_TEXT = (("LICHTERMESSUNG: AN", "LICHTERMESSUNG: AUS"), ("ZEITWARNUNG LV: AN", "ZEITWARNUNG LV: AUS"),
           ("AUTO ISO ZEIT: AN", "AUTO ISO ZEIT: AUS"), ("PROFILNAME LV: AN", "PROFILNAME LV: AUS"),
           ("FOKUSWERT LV: AN", "FOKUSWERT LV: AUS"))
FLAGS_C5 = ["-DC5_LENS=1", "-DC5_PAGE2=1"]
REN_C5 = {"C5DAT4": "C5DAT5", "C5C4": "C5C5", **{f"HC5L{n}": f"HC5K{n}" for n in "1234"}}
REN_AI = {"MAISO": "MAISO2", "MALBL": "MALBL2"}
NEW = tuple(REN_C5.values()) + tuple(REN_AI.values())


class _Flags:
    """e2.CFLAGS um Schalter erweitern (wie build_stage_lens._LensC5)"""
    def __init__(self, flags):
        self.flags = flags

    def __enter__(self):
        self.saved = e2.CFLAGS
        e2.CFLAGS = list(e2.CFLAGS) + list(self.flags)
        return self

    def __exit__(self, *a):
        e2.CFLAGS = self.saved


# ===========================================================================
# Bau
# ===========================================================================
def build_c5():
    with _Flags(["-DC5_PAGE2=1"]):                          # -DC5_LENS setzt build(lens=True)
        code, sym = LN.build(lens=True)
    return code, sym


def build_maiso():
    return AI.build(defs=("-DMOD_SW=1",))


def build_malbl():
    with _Flags(["-DMOD_SW=1"]):
        return AL.build()


def c5_entries(code, sym):
    """C5DAT5 (vtable-Kopie mit den neuen Adressen), C5C5, HC5K1..4 (c5_tab5); C5GRP3/C5G/C5F bleiben"""
    from apply_patch import PATCHES
    dat = C5.data_blob(sym) if False else Cc.B.data_blob(sym)
    o4 = PATCHES["C5DAT4"]
    assert len(dat) == len(o4[2])
    e = {"C5DAT5": (o4[0], o4[1], dat, "Daten Menueseite C5 (2.30): wie C5DAT4, vtable-Kopie mit c5_build/c5_focus/"
                                       "c5_event aus C5C5"),
         "C5C5": (Cc.C5C_ADDR, b"\xff" * len(code), code,
                  "C-Blob 2.30 (zig, tools/c5/c5_menu3.c -DC5_LENS -DC5_PAGE2): wie C5C4 + Seite 2 ('6' im Blaetterring "
                  "hinter C5): LICHTERMESSUNG / ZEITWARNUNG LV / AUTO ISO ZEIT / PROFILNAME LV / FOKUSWERT LV = Setting "
                  "0x2AD Bit 0..4 (gesetzt = an), Bit 7 = angezeigte Seite; lvf_stub/lvf_text wie C5C4")}
    for (name, gid, hook), n in zip(Cc.CPAGES, "1234"):
        e[f"HC5K{n}"] = (hook, PATCHES[f"HC5L{n}"][1], C5.bl_insn(hook, sym["c5_tab5"]),
                         f"Aufbau {name} (Gruppe {gid:#x}): wie HC5L{n}, Ziel c5_tab5 aus C5C5")
    return e


def ai_entries(mcode, lcode):
    from apply_patch import PATCHES
    m, l_ = PATCHES["MAISO"], PATCHES["MALBL"]
    return {"MAISO2": (m[0], b"\xff" * len(mcode), mcode,
                       "C-Blob 2.30 (zig, tools/mod/mod_aiso.c -DMOD_SW): wie MAISO 2.02, an/aus ueber C5 Seite 2 "
                       "(Setting 0x2AD Bit 2 'AUTO ISO ZEIT', gesetzt = an) statt AISO = 0; Regeln weiter aus MODCFG.INI"),
            "MALBL2": (l_[0], b"\xff" * len(lcode), lcode,
                       "C-Blob 2.30 (zig, tools/mod/mod_aisolbl.c -DMOD_SW): wie MALBL 2.06, eigener Text nur mit "
                       "0x2AD Bit 2 (AUTO ISO ZEIT an)")}


def all_entries():
    c5code, c5sym = build_c5()
    mcode, _ = build_maiso()
    lcode, _ = build_malbl()
    e = c5_entries(c5code, c5sym)
    e.update(ai_entries(mcode, lcode))
    return e, c5code, c5sym, mcode, lcode


# ===========================================================================
# C5 Seite 2 (Emulator wie build_stage_c5c, mit -DC5_LENS: MLENS echt, keine INI)
# ===========================================================================
def c5_patches(e):
    from apply_patch import PATCHES
    return [(e["C5DAT5"][0], e["C5DAT5"][2]), (PATCHES["C5GRP3"][0], PATCHES["C5GRP3"][2]),
            (e["C5C5"][0], e["C5C5"][2]), (PATCHES["C5F"][0], PATCHES["C5F"][2]), (LN.ML_ADDR, LN.MLCODE[0])]


def selftest_c5_regress(e, sym, quick):
    """Seite 1 (Bit 7 = 0): die 1.92/2.04-Selbsttests ausser c5_event (dort springt 'vor' jetzt auf Seite 2)"""
    from apply_patch import PATCHES
    out = []
    ent = {"C5DAT3": e["C5DAT5"], "C5C3": e["C5C5"], "C5GRP3": PATCHES["C5GRP3"],
           "HLVF": (Cc.HLVF_ADDR, Cc.cond_b(Cc.HLVF_ADDR, Cc.LV_TAIL, 0), Cc.cond_b(Cc.HLVF_ADDR, sym["lvf_stub"], 0), "")}
    for n in "1234":
        ent[f"HC5M{n}"] = e[f"HC5K{n}"]
    _, gent = Cc.group_entries()
    with LN._LensC5(), _Flags(["-DC5_PAGE2=1"]):
        al = Cc.alias(ent)
        B = Cc.B
        old = (B.GROUP, B.CAVE_END, getattr(B, "GROUP_OLD", None))
        B.GROUP_OLD = B.GROUP
        B.GROUP, B.CAVE_END = Cc.GROUP, Cc.CAVE_END
        try:
            out.append(Cc.selftest_build(ent, sym, gent))
            out.append(Cc.selftest_real_setter(ent, sym))
            out.append(B.selftest_factory(al))
            out.append(B.selftest_focus(al, sym))
            out.append(B.selftest_tab5(al, sym))
            out.append(Cc.selftest_reg(ent, sym))
            out.append(Cc.selftest_lvf(ent, sym))
        finally:
            B.GROUP, B.CAVE_END = old[0], old[1]
            if old[2] is None:
                del B.GROUP_OLD
            else:
                B.GROUP_OLD = old[2]
    return "\n".join("  (1.92/2.04, Seite 1) " + x for x in out)


def _mk(focus, nxt, store_val=0, p2=0, log=None, idx=12, mru=None):
    fo = Cc.foc_off()
    FW = C5.FW
    STORE, CAMOBJ, PAGE, TABCTX = C5.STORE, C5.CAMOBJ, C5.PAGE, C5.TABCTX

    def pre(uc, st):
        uc.mem_write(PAGE + 0xD4, struct.pack("<I", focus))
        uc.mem_write(PAGE + 0xB4, struct.pack("<I", CAMOBJ))
        uc.mem_write(PAGE + 200, struct.pack("<I", TABCTX))
        uc.mem_write(PAGE + 0xC4, struct.pack("<I", 0x40270000))
        uc.mem_write(CAMOBJ + 0xC, struct.pack("<I", STORE))
        uc.mem_write(STORE + C5.SET_OFF, bytes([store_val]))
        uc.mem_write(STORE + P2_OFF, bytes([p2]))
        uc.mem_write(STORE + 0x23C8, bytes([3]))
        uc.mem_write(STORE + fo, bytes([idx]))
        uc.mem_write(STORE + Cc.MRU_OFF, bytes(mru or [idx] + [0] * 8))

    def put(r, s, st):
        off = {C5.SET_ID: C5.SET_OFF, P2_ID: P2_OFF, Cc.FOC_ID: fo}.get(r[1])
        assert off is not None, hex(r[1])
        log.append(("put", r[0], r[1], r[2], r[3]))
        st["uc"].mem_write(STORE + off, bytes([r[2] & 0xFF]))
        return 0
    ret = {FW["tab_next"]: lambda r, s, st: st["calls"].append((FW["tab_next"], r[0], r[1], r[2], r[3], s[0], s[1], s[2])) or nxt,
           FW["goto"]: lambda r, s, st: st["calls"].append((FW["goto"], r[0], r[1], r[2], r[3], s[0], s[1])) or 0,
           FW["debug"]: lambda r, s, st: st["calls"].append((FW["debug"],)) or 0x77,
           FW["dial_group"]: lambda r, s, st: st["calls"].append((FW["dial_group"], r[0], r[1])) or 0x55,
           FW["page_back"]: lambda r, s, st: st["calls"].append((FW["page_back"], r[0], r[1])) or 1,
           FW["cam"]: lambda r, s, st: CAMOBJ,
           FW["find"]: lambda r, s, st: (log.append(("find", r[0], r[1])), st["newobj"]())[1],
           FW["set_text"]: lambda r, s, st: log.append(("text", Cc.text_at(st["uc"], r[1]))) or 0,
           FW["set_put"]: put,
           0x02700E7C: lambda r, s, st: st["uc"].mem_read(STORE + Cc.MRU_OFF + r[1], 1)[0],
           0x02700E50: lambda r, s, st: (log.append(("mru", r[0], r[1], r[2])),
                                         st["uc"].mem_write(STORE + Cc.MRU_OFF + r[2], bytes([r[1] & 0xFF])))[0] or 0}
    return pre, ret


def labels(p2, store_val, idx, cfg=None):
    """erwartete Zeilentexte einer Seite (find/text-Paare)"""
    R = C5.RES_C5
    out = []
    for i in range(Cc.N_ROWS):
        out.append(("find", C5.PAGE, R + Cc.ROWT(i)))
        if p2 & P2_PAGE:
            out.append(("text", P2_TEXT[i][(((p2 ^ P2_INV) >> i) & 1) ^ 1] if i < P2_SW else " "))
        elif i < Cc.N_SW:
            out.append(("text", Cc.ROW_TEXT[i][((store_val ^ Cc.INV) >> i) & 1]))
        else:
            out.append(("text", LN.label(cfg or {}, 0, idx)))
    return out


def selftest_c5_event(e, sym):
    """c5_event mit Seite 2: Seite 1 'zurueck' und alle sonstigen Ereignisse == FUN_024acc9c; Seite 1 'vor' -> Seite 2
    ohne Seitenwechsel der Firmware; Seite 2 'vor' == FUN_024acc9c, 'zurueck' -> Seite 1; Schalter je Zeile."""
    R, PAGE, STORE = C5.RES_C5, C5.PAGE, C5.STORE
    run = C5.run
    lo, hi = Cc.C5C_ADDR, Cc.C5C_ADDR + Cc.C5C_SLOT
    args = (0x1234, 0x5678)
    rawev = [(C5.ORIG_EVENT, C5.ORIG_EVENT_END), C5.RAW_GET, C5.RAW_RD, C5.RAW_BANK, LN.RAW_GGET]
    pt = c5_patches(e)
    n = flips = sw = 0
    with LN._LensC5():
        for p2 in (0x00, P2_PAGE, P2_PAGE | 0x15, 0x1F, P2_PAGE | 0x7F):
            for ev in range(0x41):
                for nxt in (0, 0x3D):
                    for fo_, fc in ((C5.RES_TEST + 2, R + 2), (C5.RES_TEST + 3, R + Cc.ROWC(0)),
                                    (C5.RES_TEST + 8, R + Cc.ROWC(6)), (C5.RES_TEST + 8, R + Cc.ROWC(Cc.ROW_FOC))):
                        tabrow = fc == R + 2
                        page2 = bool(p2 & P2_PAGE)
                        if ev in (0x20, 0x21) and not tabrow:
                            continue                                    # Zeilen: eigene Tests unten
                        fwd = (ev == 0x21 and tabrow) or ev == 0x2C
                        back = (ev == 0x20 and tabrow) or ev == 0x2D
                        log = []
                        pre, ret = _mk(fc, nxt, 0, p2, log)
                        b = run(sym["c5_event"], lo, hi, pt, args=(PAGE, ev) + args, pre=pre, ret=ret, raw=rawev)
                        if (fwd and not page2) or (back and page2):     # Seitenwechsel innerhalb C5
                            calls = [c for c in b["calls"] if c[0] != C5.FW["dial_group"] and
                                     not LN.ML_ADDR <= c[0] < LN.ML_ADDR + LN.ML_SLOT]      # MLENS: Objektivzeile S. 1
                            assert calls == [], (hex(ev), hex(p2), calls)
                            np2 = p2 ^ P2_PAGE
                            exp = [("put", STORE, P2_ID, np2, 0)] + labels(np2, 0, 12) + \
                                  [("find", PAGE, R + Cc.R_FIVE), ("text", "6" if np2 & P2_PAGE else "5")]
                            assert log == exp, (hex(ev), hex(p2), log, exp)
                            assert b["uc"].mem_read(STORE + P2_OFF, 1)[0] == np2
                            flips += 1
                        else:
                            pre0, ret0 = _mk(fo_, nxt, 0, p2, [])
                            a = run(C5.ORIG_EVENT, C5.ORIG_EVENT, C5.ORIG_EVENT_END, args=(PAGE, ev) + args, pre=pre0, ret=ret0)
                            assert C5.norm_event(a["calls"], 0x46) == C5.norm_event(b["calls"], C5.SCREEN), (hex(ev), hex(fc), hex(p2))
                            assert log == [], (hex(ev), hex(fc), hex(p2), log)
                        n += 1
            # Zeilen: rechts schaltet (Seite 1: 0x151, Seite 2: 0x2AD Bit 0..4), links nichts (ausser Brennweite S. 1)
            for i in range(Cc.N_ROWS):
                for ev in (0x20, 0x21):
                    for val in (0, 0x2A):
                        log = []
                        pre, ret = _mk(R + Cc.ROWC(i), 0x3D, val, p2, log)
                        st = run(sym["c5_event"], lo, hi, pt, args=(PAGE, ev) + args, pre=pre, ret=ret, raw=rawev)
                        uc = st["uc"]
                        calls = [c for c in st["calls"] if not LN.ML_ADDR <= c[0] < LN.ML_ADDR + LN.ML_SLOT]
                        assert calls == [], st["calls"]                       # MLENS nur auf Seite 1, Objektivzeile
                        assert len(calls) == len(st["calls"]) or (not p2 & P2_PAGE and i == Cc.ROW_FOC), st["calls"]
                        if p2 & P2_PAGE:
                            if ev == 0x21 and i < P2_SW and not (P2_SKIP >> i) & 1:
                                np2 = p2 ^ (1 << i)
                                assert log == [("put", STORE, P2_ID, np2, 0), ("find", PAGE, R + Cc.ROWT(i)),
                                               ("text", P2_TEXT[i][(((np2 ^ P2_INV) >> i) & 1) ^ 1])], (i, hex(p2), log)
                                sw += 1
                            else:
                                assert log == [], (i, ev, hex(p2), log)       # leere Zeilen / Brennweite S. 2: nichts
                            assert uc.mem_read(STORE + C5.SET_OFF, 1)[0] == val      # Seite-1-Schalter unberuehrt
                            assert uc.mem_read(STORE + Cc.foc_off(), 1)[0] == 12     # Brennweite unberuehrt
                        else:
                            if i == Cc.ROW_FOC:
                                assert log and log[0][0] == "put" and log[0][2] == Cc.FOC_ID, log
                            elif ev == 0x21:
                                assert log[0] == ("put", STORE, C5.SET_ID, val ^ (1 << i), 0), log
                            else:
                                assert log == [], log
                            assert uc.mem_read(STORE + P2_OFF, 1)[0] == p2           # 0x2AD unberuehrt
                        n += 1
        # Store-Zeiger 0: kein Seitenwechsel, Navigation wie Original
        for ev in (0x21, 0x2C, 0x20, 0x2D):
            log = []
            pre, ret = _mk(R + 2, 0x3D, 0, 0, log)
            pre2 = lambda uc, st, pre=pre: (pre(uc, st), uc.mem_write(C5.CAMOBJ + 0xC, bytes(4)))
            b = run(sym["c5_event"], lo, hi, pt, args=(PAGE, ev) + args, pre=pre2, ret=ret, raw=rawev)
            assert log == [] and any(c[0] == C5.FW["tab_next"] for c in b["calls"]), (hex(ev), b["calls"], log)
            n += 1
    return f"c5_event Seite 1/2: {n} Faelle ({flips} Seitenwechsel ohne Firmware-Navigation, sonst aufrufgleich mit " \
           f"FUN_024acc9c; {sw} Schalter Seite 2, leere Zeilen/Brennweite auf Seite 2 ohne Wirkung, Store 0 -> Original)"


def selftest_c5_build_p2(e, sym):
    """c5_build auf Seite 2: Widgets wie Seite 1, Zeilentexte Seite 2, Reiterziffer '6'"""
    R, PAGE, STORE = C5.RES_C5, C5.PAGE, C5.STORE
    pt = c5_patches(e)
    n = 0
    with LN._LensC5():
        for p2 in (P2_PAGE, P2_PAGE | 0x1F, P2_PAGE | 0x0A, 0x00, 0x1F):
            log = []
            pre, ret = _mk(R + 2, 0, 0x55, p2, log)
            st = C5.run(sym["c5_build"], Cc.C5C_ADDR, Cc.C5C_ADDR + Cc.C5C_SLOT, pt, pre=pre, ret=ret,
                        raw=[C5.RAW_GET, C5.RAW_RD, C5.RAW_BANK, LN.RAW_GGET])
            exp = labels(p2, 0x55, 12) + ([("find", PAGE, R + Cc.R_FIVE), ("text", "6")] if p2 & P2_PAGE else [])
            assert log == exp, (hex(p2), log, exp)
            n += 1
    for t in [x for ab in P2_TEXT for x in ab]:
        assert len(t) < 24 and all(c == " " or c == ":" or c.isdigit() or "A" <= c <= "Z" for c in t), t
    return f"c5_build Seite 2: {n} Zustaende (Texte Seite 2 + '6', Seite 1 unveraendert), Glyphen nur A-Z/0-9/' '/':'"


# ===========================================================================
# MAISO2 / MALBL2: Selbsttests von 2.02/2.06 mit 'AISO = 0' <=> Bit 2 von 0x2AD aus
# ===========================================================================
def sw_bits(cfg, rnd=None):
    off = AI.trim(cfg.get("AISO")) == "0"
    noise = rnd.choice((0, 0xFB, 0x13, 0x80, 0xFF)) & ~MSW_AISO if rnd else 0
    return noise | (MSW_AISO if off else 0)          # 2.30: Bit 2 gesetzt = AUS (review_c5p2 M3)


class EmuAI(AI.Emu):
    """FUN_026f1a50(cam, 0x2AD) liefert die Bits aus cfg (AISO = 0 -> Bit 2 aus); im Protokoll wie der alte
    INI-Zugriff ('cfg', 'AISO'), damit die Ablaufpruefungen von 2.02 unveraendert gelten"""
    rnd = random.Random(230)

    def _fw(self, uc, a, size, _):
        if self.fw_at.get(a) == "set" and self.r("r1") == P2_ID:
            assert self.r("r0") == self.CAM
            self.calls.append(("cfg", "AISO"))
            self.p2_reads = getattr(self, "p2_reads", 0) + 1
            self.w("r0", sw_bits(self.cfg, self.rnd))
            self.w("pc", self.r("lr"))
            return
        return super()._fw(uc, a, size, _)


class EmuAL(AL.Emu):
    rnd = random.Random(231)

    def _stub(self, uc, a, size, _):
        if self.stubs[a] == "set" and self.r("r1") == P2_ID:
            assert self.r("r0") == self.cam
            if self.calls and self.calls[-1] == ("cam",):
                self.calls.pop()                           # fw_cam aus aiso_off: frueher kein Aufruf
            self.calls.append(("cfg",))
            self.p2_reads = getattr(self, "p2_reads", 0) + 1
            self.w("r0", sw_bits(self.cfg, self.rnd))
            self.w("pc", self.r("lr"))
            return
        return super()._stub(uc, a, size, _)


def selftest_maiso(mcode, quick):
    e = EmuAI(mcode)
    out = [AI.selftest_dispatch(e), AI.selftest_manual(e), AI.selftest_fixed(e, quick), AI.selftest_factor(e, quick)]
    assert e.p2_reads > 100
    # Bit 2 direkt: an/aus unabhaengig von den anderen Bits und von AISO in der INI
    n = 0
    for bits in range(256):
        for cfg in ({"AISO_STD": "1/500"}, {"AISO": "0", "AISO_STD": "1/500"}):
            e.reset(cfg=cfg)
            e.cfg = dict(cfg)
            EmuAI.rnd = None
            saved = sw_bits

            def fixed(c, r=None, b=bits):
                return b
            globals()["sw_bits"] = fixed
            try:
                got = e.run()
            finally:
                globals()["sw_bits"] = saved
                EmuAI.rnd = random.Random(230)
            assert got == (EmuAI.ORIG_RET if bits & MSW_AISO else 68 + AI.r8(500)), (bits, cfg, got)
            n += 1
    for cam in (0, 0x40500202, 0x02000000):                 # Kamera unplausibel -> aus, kein Getter
        e.reset(cam=cam, cfg={"AISO_STD": "1/500"})
        assert e.run() == EmuAI.ORIG_RET and ("cfg", "AISO") not in e.calls
        n += 1
    return "\n".join("  (2.02 mit Bit) " + x for x in out) + \
        f"\n  MAISO2: Bit 2 von 0x2AD allein entscheidet ({n} Faelle, AISO in der INI ohne Wirkung), Stack {e.depth} B"


def selftest_malbl(lcode, quick):
    import build_stage_cfg as CFG
    AL.BLK_SIZE = CFG.BLK_SIZE                              # wie AL.main
    img = AL.image206(AL.entries(lcode))
    e = EmuAL(img)
    out = [AL.selftest_contract(e), AL.selftest_positions(e), AL.selftest_restore(e), AL.selftest_lens(e),
           AL.selftest_pointers(e), AL.selftest_format(e, quick)]
    assert e.p2_reads > 50
    return "\n".join("  (2.06 mit Bit) " + x for x in out) + f"\n  MALBL2: Stack {e.depth} B"


def selftest_audit(c5code, c5sym, mcode, lcode):
    from apply_patch import PATCHES
    out = []
    # Seite-1-Teil und lvf bleiben: C5C5 waechst nur um Seite 2, lvf_stub weiter im Blob
    assert len(c5code) <= Cc.C5C_SLOT and c5sym["c5_build"] == Cc.C5C_ADDR
    assert Cc.C5C_ADDR + len(c5code) <= PATCHES["C5G"][0] if "C5G" in PATCHES else True
    out.append(f"C5C5 {len(c5code)} B (C5C4 {len(PATCHES['C5C4'][2])} B, Slot {Cc.C5C_SLOT:#x}), lvf_stub @{c5sym['lvf_stub']:#x}")
    am = H.audit(mcode, AI.MA_ADDR, None, set(AI.FW.values()), name="MAISO2") if False else None
    assert len(mcode) <= AI.MA_SLOT and len(lcode) <= AL.LB_SLOT
    out.append(f"MAISO2 {len(mcode)} B (2.02: {len(PATCHES['MAISO'][2])} B), MALBL2 {len(lcode)} B "
               f"(2.06: {len(PATCHES['MALBL'][2])} B)")
    # 2.04/2.02/2.06 aus denselben Quellen ohne Schalter bytegleich
    c4, _ = LN.build(lens=True)
    assert c4 == PATCHES["C5C4"][2], "C5C4 ohne C5_PAGE2 nicht mehr bytegleich"
    assert AI.build()[0] == PATCHES["MAISO"][2], "MAISO ohne MOD_SW nicht mehr bytegleich"
    assert AL.build()[0] == PATCHES["MALBL"][2], "MALBL ohne MOD_SW nicht mehr bytegleich"
    out.append("C5C4/MAISO/MALBL ohne Schalter bytegleich zu apply_patch")
    return "Audit: " + "; ".join(out)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--quick", action="store_true")
    ap.add_argument("--entries", action="store_true")
    ap.add_argument("--check", action="store_true")
    a = ap.parse_args()
    LN.MLCODE.extend(LN.build_ml())
    res, c5code, c5sym, mcode, lcode = all_entries()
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
    print(selftest_audit(c5code, c5sym, mcode, lcode))
    print(selftest_c5_build_p2(res, c5sym))
    print(selftest_c5_event(res, c5sym))
    print(selftest_c5_regress(res, c5sym, a.quick))
    print(selftest_maiso(mcode, a.quick))
    print(selftest_malbl(lcode, a.quick))
    print(f"C5C5 {len(c5code)} B, MAISO2 {len(mcode)} B, MALBL2 {len(lcode)} B; Selbsttests 2.30 (C5 Seite 2/Auto-ISO) OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
