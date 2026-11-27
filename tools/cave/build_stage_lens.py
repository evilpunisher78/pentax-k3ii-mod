#!/usr/bin/env python3
"""
build_stage_lens.py — Stufe 2.04 Objektivprofile (Basis 2.02, Rueckweg 2.05). Notiz: notes/stage_lens.md.

Image 2.04 = s202 mit C5C4/C5DAT4/HLVF2/HC5L1..4 statt C5C3/C5DAT3/HLVF/HC5M1..4 (C5-Blob mit -DC5_LENS ueber den
1.92-Builder build_stage_c5c, dessen Selbsttests mit MLENS und "keine INI" als Regression laufen) + MLENS + EXIF-Hooks
HLXV (Verteiler), HLXJ/HLXD/HLXP (push_back JPEG A/DNG/PEF), HLXM (MakerNote 0x1d) + Version.

Teil 1 (dieser Stand): C5-Zeile "OBJEKTIV" = tools/c5/c5_menu3.c mit -DC5_LENS (Blob wie C5C3 an 0x02AF0800).
  Zeile 8 blaettert links/rechts durch [Profile LENS1..LENS9 aus MODCFG.INI, SR-Brennweiten 0..37] im Kreis.
  Profil waehlen: Setting 0x2AC = k, Setting 0x94 = naechster Tabellenwert (mit Verlauf wie bisher).
  Brennweite waehlen: 0x2AC = 0. Anzeige "OBJ: <NAME>" bzw. "SR BRENNW: nnMM".
  Ohne -DC5_LENS bleibt C5C3 bytegleich (build_stage_c5c.py --check).
Teil 2 (EXIF: LensModel 0xa434, FocalLength, MaxAperture) folgt nach notes/feas_lensprofiles.md Abschnitt 7.

  PYTHONPATH=build/pytools:build/pylib python3 tools/cave/build_stage_lens.py [--quick|--entries|--check]
"""
import argparse, random, re, struct, sys, tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT / "tools/cave"))
sys.path.insert(0, str(ROOT / "tools"))
import build_stage12 as s12                     # noqa: E402
import build_stage_eye2 as e2                   # noqa: E402
import build_stage_hpdiag as H                  # noqa: E402
import build_stage_c5 as C5                     # noqa: E402
import build_stage_c5c as Cc                    # noqa: E402

PAGE, STORE, CAMOBJ = Cc.PAGE, Cc.STORE, Cc.CAMOBJ
C5C_ADDR, C5C_SLOT = Cc.C5C_ADDR, Cc.C5C_SLOT
RES_C5, ROWC, ROWT = Cc.RES_C5, Cc.ROWC, Cc.ROWT
ROW_FOC, FOC_ID, FOC_N, FOC_MM = Cc.ROW_FOC, Cc.FOC_ID, Cc.FOC_N, Cc.FOC_MM
SET_ID, SET_OFF, MRU_OFF = Cc.SET_ID, Cc.SET_OFF, Cc.MRU_OFF
FW = Cc.FW
CFG = 0x02AF240C
ML_ID = 0x2AC
ML_OFF = 0x14 + 0x1C0 + (ML_ID - 0x180)          # FUN_02701ef4 -> FUN_026fdfac: store + 0x14 + 0x1c0 + (id - 0x180)
RAW_GGET = (0x026FDFAC, 0x026FDFB8)
ML_ADDR, ML_SLOT = 0x02AF5800, 0x1000
MOD_DIR = ROOT / "tools/mod"


def build_ml():
    elf = Path(tempfile.mkdtemp()) / "mlens.elf"
    e2.zig("cc", *e2.CFLAGS, "-Os", "-g", "-I", str(MOD_DIR), str(MOD_DIR / "mod_lens.c"), "-o", str(elf), "-T",
           str(MOD_DIR / "mod_lens.ld"), "-Wl,--gc-sections", "-Wl,--entry=mlens_entry", capture=True)
    code, sym = H._text(elf.read_bytes(), ML_ADDR)
    assert sym["mlens_entry"] == ML_ADDR and len(code) <= ML_SLOT and len(code) % 4 == 0, len(code)
    return code, sym


def build(lens=True):
    elf = Path(tempfile.mkdtemp()) / "c5l.elf"
    e2.zig("cc", *e2.CFLAGS, "-Os", "-g", *(["-DC5_LENS=1"] if lens else []), str(C5.C5_DIR / "c5_menu3.c"), "-o",
           str(elf), "-T", str(C5.C5_DIR / "c5_menu3.ld"), "-Wl,--gc-sections", "-Wl,--entry=c5_build", "-Wl,-u,c5_tab5",
           "-Wl,-u,c5_event", "-Wl,-u,c5_focus", "-Wl,-u,lvf_stub", "-Wl,-u,lvf_text", capture=True)
    code, sym = H._text(elf.read_bytes(), C5C_ADDR)
    assert sym["c5_build"] == C5C_ADDR and len(code) <= C5C_SLOT, (hex(sym["c5_build"]), len(code), C5C_SLOT)
    return code, sym


# ===========================================================================
# Referenz
# ===========================================================================
def ref_parse(v):
    """mod_lens.h ml_parse: 'Name, mm[, f]' -> (name, mm, f10) oder None"""
    if v is None or not 0 < len(v) < 32:
        return None
    v = re.split(r"[#;]", v, maxsplit=1)[0]                # Kommentar hinter dem Wert (ml_get)
    parts = v.split(",")
    if not 2 <= len(parts) <= 3:
        return None
    name = parts[0].strip(" \t")
    if not 1 <= len(name) <= 31:
        return None

    def num(s, frac):
        s = s.strip(" \t")
        m = re.fullmatch(r"(\d+)(?:\.(\d))?" if frac else r"(\d+)", s)
        if not m:
            return None
        ip = m.group(1)
        v = 0
        for c in ip:                                     # wie ml_num: Abbruch > 100000
            v = v * 10 + int(c)
            if v > 100000:
                return None
        return v * 10 + int(m.group(2) or 0) if frac else v
    mm = num(parts[1], False)
    if mm is None or not 1 <= mm <= 2000:
        return None
    f10 = 0
    if len(parts) == 3:
        f10 = num(parts[2], True)
        if f10 is None or not 7 <= f10 <= 640:
            return None
    return name, mm, f10


def nearest(mm):
    return min(range(FOC_N), key=lambda i: (abs(FOC_MM[i] - mm), i))


def glyph(c):
    if "a" <= c <= "z":
        return c.upper()
    if "A" <= c <= "Z" or "0" <= c <= "9" or c in " :.-":
        return c
    return "-" if c == "/" else " "


def label(cfg, k, idx):
    p = ref_parse(cfg.get(f"LENS{k}")) if 1 <= k <= 9 else None
    if p and idx < FOC_N and nearest(p[1]) == idx:
        return "OBJ: " + "".join(glyph(c) for c in p[0][:17])
    return Cc.foc_text(idx)


def cur(cfg, k, idx):
    p = ref_parse(cfg.get(f"LENS{k}")) if 1 <= k <= 9 else None
    return k if p and idx < FOC_N and nearest(p[1]) == idx else 0


def move(cfg, k, idx, right):
    """-> (neues k, neuer idx) nach Python-Modell des Kreises [P1..P9 gueltig, F0..F37]"""
    valid = [j for j in range(1, 10) if ref_parse(cfg.get(f"LENS{j}"))]
    c = cur(cfg, k, idx)
    if c:
        nxt = [j for j in valid if (j > c if right else j < c)]
        if nxt:
            nk = nxt[0] if right else nxt[-1]
            return nk, nearest(ref_parse(cfg[f"LENS{nk}"])[1])
        return 0, 0 if right else FOC_N - 1
    if idx >= FOC_N:
        return 0, 0
    if (idx + 1 < FOC_N) if right else (idx > 0):
        return 0, idx + 1 if right else idx - 1
    if valid:
        nk = valid[0] if right else valid[-1]
        return nk, nearest(ref_parse(cfg[f"LENS{nk}"])[1])
    return 0, 0 if right else FOC_N - 1


# ===========================================================================
# Emulator
# ===========================================================================
def cfg_stub(cfg, log):
    def f(r, s, st):
        uc = st["uc"]
        key = bytes(uc.mem_read(r[0], 16)).split(b"\0")[0].decode()
        log.append(("cfg", key))
        v = cfg.get(key)
        if v is None:
            return 0xFFFFFFFF
        b = v.encode("latin-1")[:r[2] - 1]
        uc.mem_write(r[1], b + b"\0")
        return len(b)
    return f


def run_event(code, ev, cfg, k, idx, mru=None, focus=None):
    fo = Cc.foc_off()
    log = []

    def pre(uc, st):
        uc.mem_write(PAGE + 0xD4, struct.pack("<I", RES_C5 + ROWC(ROW_FOC) if focus is None else focus))
        uc.mem_write(PAGE + 0xB4, struct.pack("<I", CAMOBJ))
        uc.mem_write(PAGE + 200, struct.pack("<I", Cc.TABCTX))
        uc.mem_write(CAMOBJ + 0xC, struct.pack("<I", STORE))
        uc.mem_write(STORE + SET_OFF, bytes([0x15]))
        uc.mem_write(STORE + 0x23C8, bytes([3]))
        uc.mem_write(STORE + fo, bytes([idx]))
        uc.mem_write(STORE + ML_OFF, bytes([k]))
        uc.mem_write(STORE + MRU_OFF, bytes(mru or [idx] + [0] * 8))

    def put(r, s, st):
        log.append(("put", r[1], r[2] & 0xFF, r[3]))
        off = {SET_ID: SET_OFF, FOC_ID: fo, ML_ID: ML_OFF}[r[1]]
        st["uc"].mem_write(STORE + off, bytes([r[2] & 0xFF]))
        return 0
    ret = {FW["cam"]: lambda r, s, st: CAMOBJ,
           FW["find"]: lambda r, s, st: st["newobj"](),
           FW["set_text"]: lambda r, s, st: log.append(("text", Cc.text_at(st["uc"], r[1]))) or 0,
           FW["set_put"]: put,
           CFG: cfg_stub(cfg, []),
           0x02700E7C: lambda r, s, st: st["uc"].mem_read(STORE + MRU_OFF + r[1], 1)[0],
           0x02700E50: lambda r, s, st: (log.append(("mru", r[1], r[2])),
                                         st["uc"].mem_write(STORE + MRU_OFF + r[2], bytes([r[1] & 0xFF])))[0] or 0}
    patches = [(C5C_ADDR, code), (ML_ADDR, MLCODE[0])]
    st = C5.run(SYM["c5_event"], C5C_ADDR, C5C_ADDR + C5C_SLOT, patches, args=(PAGE, ev, 0x1234, 0x5678), pre=pre,
                ret=ret, raw=[C5.RAW_GET, C5.RAW_RD, C5.RAW_BANK, RAW_GGET, (ML_ADDR, ML_ADDR + ML_SLOT)])
    uc = st["uc"]
    return dict(k=uc.mem_read(STORE + ML_OFF, 1)[0], idx=uc.mem_read(STORE + fo, 1)[0],
                mru=list(uc.mem_read(STORE + MRU_OFF, 9)), sw=uc.mem_read(STORE + SET_OFF, 1)[0], log=log,
                calls=st["calls"])


SYM = {}
MLCODE = []

PROFS = {"LENS1": "Takumar 50/1.4, 50, 1.4", "LENS2": "kaputt", "LENS3": "Jupiter-9, 85, 2",
         "LENS5": "Tele 400, 400", "LENS9": "zoom 28mm, 28, 3.5", "LENS4": "Doppelt 50, 50, 1.7",
         "LENS7": "Noct 58, 58, 1.2"}


def selftest_regress():
    code, _ = build(lens=False)
    from apply_patch import PATCHES
    assert code == PATCHES["C5C3"][2], "ohne C5_LENS != C5C3"
    return f"Regression: ohne -DC5_LENS bytegleich C5C3 ({len(code)} B)"


def selftest_walk(code, quick):
    """Kreis rechts/links ueber alle Positionen mit mehreren INI-Varianten gegen das Python-Modell."""
    n = 0
    cfgs = [PROFS, {}, {"LENS9": "Nur einer, 135, 2.8"}, {"LENS1": "A, 8", "LENS2": "B, 2000, 64"},
            {"LENS3": "X, 0", "LENS4": "Y, 2001", "LENS5": ",50"}]
    for cfg in cfgs:
        for right in (True, False):
            ev = 0x21 if right else 0x20
            k, idx = 0, 12
            seen = set()
            steps = 60 if quick else 120
            for _ in range(steps):
                ek, eidx = move(cfg, k, idx, right)
                r = run_event(code, ev, cfg, k, idx)
                assert (r["k"], r["idx"]) == (ek, eidx), (cfg, right, k, idx, r["k"], r["idx"], ek, eidx)
                assert r["sw"] == 0x15 and r["mru"][0] == eidx and r["calls"] == [], r
                txt = [x for x in r["log"] if x[0] == "text"]
                assert txt == [("text", label(cfg, ek, eidx))], (txt, label(cfg, ek, eidx))
                puts = [x for x in r["log"] if x[0] == "put"]
                assert ("put", FOC_ID, eidx, 0xFF) in puts and all(p[1] in (FOC_ID, ML_ID) for p in puts)
                assert (("put", ML_ID, ek, 0) in puts) == (k != ek), (k, ek, puts)
                seen.add((ek, eidx))
                k, idx = ek, eidx
                n += 1
            valid = [j for j in range(1, 10) if ref_parse(cfg.get(f"LENS{j}"))]
            if steps >= FOC_N + len(valid):
                assert len(seen) == FOC_N + len(valid), (len(seen), valid)
    # Startzustaende: Profil passt nicht mehr zur Brennweite (Pentax-Dialog), ungueltiger Index, ungueltiges k
    for k, idx in ((1, 18), (1, 12), (3, 17), (2, 12), (10, 5), (0xFF, 37), (5, 0xFF), (9, 7), (9, 37), (1, 0)):
        for right in (True, False):
            r = run_event(code, 0x21 if right else 0x20, PROFS, k, idx)
            assert (r["k"], r["idx"]) == move(PROFS, k, idx, right), (k, idx, right, r["k"], r["idx"])
            n += 1
    return f"Zeile OBJEKTIV: {n} Tastendruecke gegen Modell (Kreis Profile -> 8..2000 mm, ungueltige/fehlende Profile " \
           f"uebersprungen, Profil passt nicht mehr zu SR -> Brennweitenmodus), Schalter-Byte und Verlauf korrekt"


def selftest_parse(code, quick):
    """Ein Profil LENS1 = s, Start bei 2000 mm, rechts: gewaehlt genau dann, wenn ref_parse gueltig; Anzeige korrekt."""
    rng = random.Random(1102)
    cases = ["Takumar 50/1.4, 50, 1.4", "a,1", " a , 1 , 0.7", "a,1,0.6", "a,1,64", "a,1,64.1", "a,1,1.45", "a,1,1.",
             "a,1,.5", "a,1,", "a,,1", ",1", "a,1,2,3", "a", "a,2000", "a,2001", "a,0", "a,01", "a, 50mm", "a,5 0",
             "x" * 31, "x" * 29 + ",8", "ä,50", "Ä/ß:é., 50, 2", "\tTab\t,\t35\t", "a,1,640", "a,1,640.0", "a,1,6400",
             "a,99999999999999,2", "M42 135/2.8, 135, 2.8", "lower case name, 100, 4",
             "Helios, 58 # Kommentar", "Helios, 58, 2;x", "Helios # x, 58", "#Helios, 58", "Hel;ios, 58", "a,5#0"]
    alphabet = "abcXYZ019 ,./-:\t#;" + "é"
    for _ in range(80 if quick else 600):
        cases.append("".join(rng.choice(alphabet) for _ in range(rng.randint(1, 31))))
    n = 0
    for s in cases:
        if len(s.encode("latin-1", "replace")) >= 32:
            continue
        cfg = {"LENS1": s}
        r = run_event(code, 0x21, cfg, 0, FOC_N - 1)
        p = ref_parse(s)
        exp = (1, nearest(p[1])) if p else (0, 0)
        assert (r["k"], r["idx"]) == exp, (s, r["k"], r["idx"], exp, p)
        txt = [x for x in r["log"] if x[0] == "text"]
        assert txt == [("text", label(cfg, *exp))], (s, txt)
        n += 1
    return f"Parser 'Name, mm[, f]': {n} INI-Werte (Grenzfaelle + Zufall) == Referenz, Anzeige nur sichere Glyphen"


def bl_targets(code):
    """Ziele aller bl in [C5C_ADDR, Ende) ausserhalb des Blobs (skipdata: Texte zwischen dem Code)."""
    from capstone import Cs, CS_ARCH_ARM, CS_MODE_ARM
    md = Cs(CS_ARCH_ARM, CS_MODE_ARM)
    md.skipdata = True
    out = set()
    for i in md.disasm(code, C5C_ADDR):
        if i.mnemonic == "bl" and i.op_str.startswith("#"):
            t = int(i.op_str[1:], 16)
            if not C5C_ADDR <= t < C5C_ADDR + len(code):
                out.add(t)
    return out


def selftest_audit(code, sym):
    from apply_patch import PATCHES
    base = bl_targets(PATCHES["C5C3"][2])
    ext = bl_targets(code)
    assert ext - base == {ML_ADDR, ML_ADDR + 4}, sorted(hex(x) for x in ext ^ base)
    mc, ms = MLCODE
    ld = (ROOT / "tools/mod/mod_lens.ld").read_text()
    allowed = {int(m.group(2), 16) for m in re.finditer(r"^(\w+)\s*=\s*(0x[0-9A-Fa-f]+);", ld, re.M)
               if m.group(1) not in ("fw_focal_mm", "fw_snap_get")} | {EX["snap"]}
    a = H.audit(mc, ML_ADDR, ms["__mlens_code_end"], allowed, name="MLENS")
    assert mc[:28] == s12.asm(f"b {ms['mlens_next']:#x}\nb {ms['mlens_label']:#x}\nb {ms['mlens_exif']:#x}\n"
                              f"b {ms['mlens_push']:#x}\nb {ms['mlens_mn']:#x}\npush {{r4, r5, r6, lr}}\n"
                              f"b {EX['cont']:#x}", ML_ADDR), "Sprungtabelle/Trampolin"
    return (f"Audit: C5 gegenueber C5C3 nur neue Aufrufe MLENS +0/+4, Blob {len(code)} B von "
            f"{C5C_SLOT}; MLENS {a['insn']} Befehle, {len(mc)} B, max sub sp {a['maxsub']}, extern = {len(allowed)} Firmware-Funktionen + Trampolin")


# ===========================================================================
# EXIF-Teil
# ===========================================================================
EX = dict(cont=0x027E945C, mn=0x025C6464, push=0x026AD7B0, alloc=0x026C657C, ascii=0x027626D4, delete=0x027626F4,
          word=0x026C612C, half=0x026C6114, copy=0x026C6140, info=0x0281D26C, src=0x0281D84C, shot=0x0282D8A8,
          snap=0x026EF450, cfg=CFG)
SI_VT = 0x02A6B89C
HOOKS = {"EXIF": (0x027E9458, "70402de9"), "MNFL": (0x025C7EB4, "6af9ffeb"),
         "PUSHJ": (0x027CB1D8, "7489fbeb"), "PUSHD": (0x027ECC5C, "d302fbeb"), "PUSHP": (0x027F15C8, "78f0faeb")}


def selftest_exif_fw():
    d = C5.DEC
    r = lambda a, n: d[a - C5.ROM:a - C5.ROM + n]
    dis = lambda a, n: [f"{i.mnemonic} {i.op_str}" for i in s12.dis(r(a, n), a)]
    for k, (a, b) in HOOKS.items():
        assert r(a, 4).hex() == b, (k, r(a, 4).hex())
    for a in (0x027CB1D8, 0x027ECC5C, 0x027F15C8, 0x027CFCD8, 0x027CC8D4):
        assert s12.branch_target(r(a, 4), a)[0] == EX["push"], hex(a)
    assert s12.branch_target(r(0x025C7EB4, 4), 0x025C7EB4)[0] == EX["mn"]
    assert dis(0x027E9458, 8) == ["push {r4, r5, r6, lr}", "mov r6, r0"], "Eintritt Exif-Verteiler"
    assert struct.unpack_from("<I", d, 0x02A711D4 - C5.ROM)[0] == 0x027E9458, "vtable-Wort Basis-Provider"
    assert dis(0x027E8998, 0x24)[1:6] == ["ldr r0, [r0, #4]", "bl #0x281d26c", "bl #0x281d84c", "cmp r0, #2",
                                          "cmpne r0, #3"], "Quelle 2/3 ueber Container *(prov+4)"
    assert dis(0x027E8528, 0x1C)[2:6] == ["ldr r0, [r0, #4]", "bl #0x282d8a8", "str r0, [r4, #8]", "bl #0x26efe04"]
    assert dis(0x026EFE04, 12) == ["movw r1, #0x1160", "add r0, r0, r1", "bx lr"], "Snapshot shot+0x1160"
    assert dis(EX["snap"], 12) == ["add r0, r0, r1", "ldrb r0, [r0, #0xec]", "bx lr"]
    assert r(EX["word"], 20).hex() == "103090e5000053e30c308002012183e71eff2fe1", "Setter Wort"
    assert r(EX["half"], 20).hex() == "103090e5000053e30c308002810083e0b020c0e1", "Setter Halbwort"
    assert r(EX["copy"], 12).hex() == "70402de90040a0e1100090e5", "Setter memcpy"
    assert r(EX["alloc"], 12).hex() == "10402de90040a0e1a7a500eb", "Allokator Pool 2"
    assert r(EX["ascii"], 12).hex() == "08402de908c09de500c08de5", "ASCII-Ctor"
    assert struct.unpack_from("<2I", d, 0x02A5F5B8 - C5.ROM) == (0x027626F0, EX["delete"]), "vtable ASCII-Tag"
    assert struct.unpack_from("<I", d, 0x02762804 - C5.ROM)[0] == 0x02A5F5B8
    assert dis(0x027BC340, 28) == ["mov r0, #0x18", "bl #0x26c657c", "mov r3, #0x21", "mov r2, #2", "mov r1, r4",
                                   "str r5, [sp]", "bl #0x27626d4"], "Vorlage Artist"
    assert struct.unpack_from("<I", d, 0x025A5D40 - C5.ROM)[0] == SI_VT, "StoreImage-vtable"
    assert dis(0x025A8AEC, 8) == ["add r0, r4, #0x420", "bl #0x282d868"], "StoreImage-Container SI+0x420"
    assert dis(0x025C64AC, 8) == ["pop {r4, r5, r6, lr}", "b #0x26c612c"], "MakerNote 0x1d schreibt per Setter"
    return "EXIF-Fakten: Hookstellen/Bytes (Verteiler, MakerNote 0x1d, push_back JPEG A/DNG/PEF), Container/Quelle/Shot/" \
           "Snapshot, Setter, Allokator/ASCII-Ctor/vtable, Vorlage Artist, StoreImage-vtable + Container SI+0x420"


class Ex:
    SP0, RET = 0x40F0F000, 0x02FFFFF0
    PROV, CTR, INFO, SHOT, TAG, LIST, OBJ, BUF = (0x40500000, 0x40600420, 0x40510000, 0x40520000, 0x40530000,
                                                 0x40540000, 0x40550000, 0x40560000)

    def __init__(self):
        from unicorn import Uc, UC_ARCH_ARM, UC_MODE_ARM, UC_HOOK_CODE
        from unicorn import arm_const as A
        self.A = A
        uc = self.uc = Uc(UC_ARCH_ARM, UC_MODE_ARM)
        uc.mem_map(C5.ROM, 0x01100000)
        uc.mem_write(C5.ROM, C5.DEC)
        uc.mem_write(ML_ADDR, MLCODE[0])
        uc.mem_map(0x40400000, 0x400000)
        uc.mem_map(0x40F00000, 0x10000)
        uc.mem_write(self.RET, bytes.fromhex("feffffea"))
        at = {v: k for k, v in EX.items() if k != "snap"}
        for a in at:
            uc.mem_write(a, bytes.fromhex("1eff2fe1"))
        for a in at:
            uc.hook_add(UC_HOOK_CODE, self._fw, begin=a, end=a)
        self.at = at

    def setup(self, cfg, k=1, idx=12, typ=0, src=0, si=True, tagid=0xA434, buf=True, orig=0, info_ok=True,
              shot_ok=True, alloc=True, ascii_buf=True):
        uc = self.uc
        self.cfg, self.orig, self.src = cfg, orig, src
        self.alloc_ok, self.ascii_buf = alloc, ascii_buf
        self.info_ret = self.INFO if info_ok else 0x02000000
        self.shot_ret = self.SHOT if shot_ok else 0
        self.calls = []
        uc.mem_write(self.PROV, struct.pack("<II", 0, self.CTR))
        uc.mem_write(self.CTR - 0x420, struct.pack("<I", SI_VT if si else 0x02A6B8A0))
        uc.mem_write(self.SHOT + 0x61, bytes([0xA0 | typ]))
        snap = self.SHOT + 0x1160 + 0xEC
        uc.mem_write(snap + ML_ID, bytes([k]))
        uc.mem_write(snap + FOC_ID, bytes([idx]))
        uc.mem_write(self.TAG, struct.pack("<IHHIIII", 0x02A5F5B8, tagid, 2, 0x21, 0, self.BUF if buf else 0, 1))
        uc.mem_write(self.BUF, b"\xEE" * 40)

    def r(self, n):
        return self.uc.reg_read(getattr(self.A, f"UC_ARM_REG_{n.upper()}"))

    def w(self, n, v):
        self.uc.reg_write(getattr(self.A, f"UC_ARM_REG_{n.upper()}"), v & 0xFFFFFFFF)

    def _fw(self, uc, a, size, _):
        k = self.at[a]
        r0, r1, r2, r3 = (self.r(f"r{i}") for i in range(4))
        sp = self.r("sp")
        assert sp % 8 == 0 or k == "cont", f"sp nicht 8-aligned bei {k}"
        ret = 0
        if k == "cont":                                   # Rest des Originals: Wert liefern, pop {r4,r5,r6,pc}
            assert r1 == self.TAG
            self.calls.append(("orig",))
            w = struct.unpack("<4I", bytes(uc.mem_read(sp, 16)))
            self.w("r4", w[0]); self.w("r5", w[1]); self.w("r6", w[2])
            self.w("sp", sp + 16)
            self.w("r0", self.orig)
            self.w("pc", w[3])
            return
        if k == "cfg":
            key = bytes(uc.mem_read(r0, 16)).split(b"\0")[0].decode()
            v = self.cfg.get(key)
            if v is None:
                ret = 0xFFFFFFFF
            else:
                b = v.encode("latin-1")[:r2 - 1]
                uc.mem_write(r1, b + b"\0")
                ret = len(b)
        elif k == "info":
            assert r0 == self.CTR
            ret = self.info_ret
        elif k == "src":
            assert r0 == self.INFO
            ret = self.src
        elif k == "shot":
            assert r0 == self.CTR
            ret = self.shot_ret
        elif k == "mn":
            assert (r0, r1) == (self.PROV, self.TAG)
            self.calls.append(("mnorig",))
            ret = 0x77
        elif k == "word":
            self.calls.append(("word", r0, r1, r2))
        elif k == "half":
            self.calls.append(("half", r0, r1, r2))
        elif k == "copy":
            self.calls.append(("copy", r0, bytes(uc.mem_read(r1, r2)), r2))
        elif k == "push":
            self.calls.append(("push", r0, r1))
        elif k == "alloc":
            assert r0 == 0x18
            ret = self.OBJ if self.alloc_ok else 0
        elif k == "ascii":
            init = struct.unpack("<I", bytes(uc.mem_read(sp, 4)))[0]
            self.calls.append(("ascii", r0, r1, r2, r3, init))
            uc.mem_write(r0, struct.pack("<IHHIIII", 0x02A5F5B8, r1, r2, r3, 0, self.BUF if self.ascii_buf else 0, 1))
        elif k == "delete":
            self.calls.append(("delete", r0))
        self.w("r0", ret)
        self.w("pc", self.r("lr"))

    def call(self, entry, a0, a1):
        saved = {n: 0x11110000 + i for i, n in enumerate(("r4", "r5", "r6", "r7", "r8", "r9", "r10", "r11"))}
        for n, v in saved.items():
            self.w(n, v)
        self.w("r0", a0); self.w("r1", a1)
        self.w("sp", self.SP0); self.w("lr", self.RET)
        self.uc.emu_start(entry, self.RET, count=500_000)
        assert self.r("pc") == self.RET and self.r("sp") == self.SP0, "Ruecksprung/sp"
        for n, v in saved.items():
            assert self.r(n) == v, f"{n} zerstoert"
        v = self.r("r0")
        return v - (1 << 32) if v & 0x80000000 else v


def exp_active(cfg, k, idx, typ, src, si, info_ok, shot_ok):
    if not (si and info_ok and src not in (2, 3) and shot_ok and typ <= 2):
        return None
    c = cur(cfg, k, idx)
    return ref_parse(cfg[f"LENS{c}"]) if c else None


def selftest_exif():
    e = Ex()
    n = 0
    cfgs = [PROFS, {}, {"LENS2": "Helios 44-2, 58, 2"}, {"LENS1": "H\xf6he\x7f\x01~ 50, 50"}]
    for cfg in cfgs:
        for k, idx in ((1, 12), (1, 13), (3, 17), (4, 12), (2, 13), (0, 12), (2, 12), (9, 7)):
            for typ in (0, 1, 2, 3, 5, 8, 15):
                for src, si, info_ok, shot_ok in ((0, True, True, True), (1, True, True, True), (2, True, True, True),
                                                  (3, True, True, True), (0, False, True, True),
                                                  (0, True, False, True), (0, True, True, False)):
                    act = exp_active(cfg, k, idx, typ, src, si, info_ok, shot_ok)
                    for tagid, orig in ((0xA434, 0), (0x920A, 1), (0xA405, 1), (0x829D, 1), (0x9205, 0)):
                        e.setup(cfg, k, idx, typ, src, si, tagid, True, orig, info_ok, shot_ok)
                        got = e.call(ML_ADDR + 8, Ex.PROV, Ex.TAG)
                        c = [x for x in e.calls if x[0] != "orig"]
                        assert e.calls[:1] == [("orig",)], e.calls
                        if tagid == 0xA434:
                            name = bytes(c if 0x20 <= c <= 0x7E else 0x5F for c in act[0].encode("latin-1")) if act else b""
                            assert got == 1 and c == [("copy", Ex.TAG, name + bytes(0x21 - len(name)), 0x21)], (c, act)
                        elif tagid == 0x920A and act:
                            assert got == orig and c == [("word", Ex.TAG, 0, act[1]), ("word", Ex.TAG, 1, 1)], c
                        elif tagid == 0xA405 and act:
                            assert got == orig and c == [("half", Ex.TAG, 0, act[1] * 3 // 2)], c
                        else:
                            assert got == orig and c == [], (hex(tagid), c)
                        n += 1
                    e.setup(cfg, k, idx, typ, src, si, 0x1D, True, 0, info_ok, shot_ok)       # MakerNote 0x1d
                    got = e.call(ML_ADDR + 0x10, Ex.PROV, Ex.TAG)
                    c = [x for x in e.calls if x[0] != "mnorig"]
                    assert e.calls[:1] == [("mnorig",)] and got == 0x77
                    assert c == ([("word", Ex.TAG, 0, act[1] * 100)] if act else []), c
                    n += 1
    e.setup(PROFS, 1, 12, 0, 0, True, 0xA434, buf=False)        # Tag ohne Puffer -> kein Kopieren
    assert e.call(ML_ADDR + 8, Ex.PROV, Ex.TAG) == 1 and [x for x in e.calls if x[0] == "copy"] == []
    for prov in (0, 0x40500002, 0x02000000):                    # Provider unplausibel -> nur Original
        e.setup(PROFS, 1, 12, 0)
        assert e.call(ML_ADDR + 8, prov if prov else 0, Ex.TAG) in (0, 1)
    n += 4
    # push_back-Stub: Original + eigenes Tag; Allokator/Puffer scheitern
    for alloc, abuf in ((True, True), (False, True), (True, False)):
        e.setup({}, alloc=alloc, ascii_buf=abuf)
        e.call(ML_ADDR + 0xC, Ex.LIST, 0x40570000)
        exp = [("push", Ex.LIST, 0x40570000)]
        if alloc:
            exp.append(("ascii", Ex.OBJ, 0xA434, 2, 0x21, 0))
            exp.append(("push", Ex.LIST, Ex.OBJ) if abuf else ("delete", Ex.OBJ))
        assert e.calls == exp, (alloc, abuf, e.calls)
        n += 1
    return f"EXIF: {n} Faelle (Aufnahme/Quelle 1-3/fremder Container/Info/Shot, Objektivtyp 0..15, Profil passend/" \
           f"unpassend/ungueltig, Tags 0xa434/0x920a/0xa405/fremd, MakerNote 0x1d, push_back mit Allokator-/Pufferfehler)"


# ===========================================================================
# Stufe 2.04
# ===========================================================================
ROM = C5.ROM
S202_PATH = ROOT / "build/fwdc230b_dec_s202.bin"
VERSIONS = {204: "2.02 + Objektivprofile LENS1..9 aus MODCFG.INI: C5-Zeile OBJEKTIV, EXIF LensModel/FocalLength/"
                 "FocalLengthIn35mm/MakerNote 0x1d (MLENS, C5C4, HLX*)",
            205: "Rollback 13r nach Stufe 2.04"}
EXHOOK = {"HLXV": ("EXIF", "b", 8, "Exif-Verteiler FUN_027e9458 Eintritt: push {r4,r5,r6,lr} -> b MLENS+8 (mlens_exif: "
                   "Original ueber Trampolin, dann 0x920a/0xa405/0xa434 bei Aufnahme + Profil + Objektiv ohne Daten)"),
          "HLXJ": ("PUSHJ", "bl", 0xC, "JPEG A Exif-Liste nach 0xa40c: bl push_back -> bl MLENS+0xC (haengt Tag 0xa434 "
                   "LensModel ASCII 0x21 an, Allokator/Ctor der Firmware)"),
          "HLXD": ("PUSHD", "bl", 0xC, "DNG Exif-Liste nach 0xa40c: bl push_back -> bl MLENS+0xC (Tag 0xa434)"),
          "HLXP": ("PUSHP", "bl", 0xC, "PEF Exif-Liste nach 0xa40c: bl push_back -> bl MLENS+0xC (Tag 0xa434)"),
          "HLXM": ("MNFL", "bl", 0x10, "MakerNote 0x1d FocalLength: bl 0x025C6464 -> bl MLENS+0x10 (mm*100 bei Profil)")}
C5REN = {"C5DAT3": "C5DAT4", "C5C3": "C5C4", "HLVF": "HLVF2", **{f"HC5M{n}": f"HC5L{n}" for n in "1234"}}


def version_entries():
    out = {}
    for n, d in VERSIONS.items():
        mj, mn = divmod(n, 100)
        asc = f"{mj}.{mn:02d}".encode()
        out[f"VN{n}A"] = (0x0200011C, b"\x0c\x01", bytes([mn, mj]), f"Binaeres Versionsfeld KopieA: {asc.decode()} ({d})")
        out[f"VN{n}B"] = (0x0202001C, b"\x0c\x01", bytes([mn, mj]), f"Binaeres Versionsfeld KopieB: {asc.decode()}")
        out[f"V{n}A"] = (0x02000164, b"1.12", asc, f"ASCII KopieA: Menue 'Ver:{asc.decode()}'")
        out[f"V{n}B"] = (0x02020064, b"1.12", asc, f"ASCII KopieB: {asc.decode()}")
    return out


class _LensC5:
    """build_stage_c5c mit -DC5_LENS: C5-Laeufe bekommen MLENS (echt ausgefuehrt) und mod_cfg_str = -1 (keine INI)."""
    def __enter__(self):
        self.saved = (e2.CFLAGS, Cc.run, Cc.B.run)
        e2.CFLAGS = list(e2.CFLAGS) + ["-DC5_LENS=1"]
        run0 = C5.run

        def run(entry, lo, hi, patches=(), args=(PAGE,), stack=(), pre=None, ret=None, raw=()):
            ret = dict(ret or {})
            ret.setdefault(CFG, lambda r, sk, st: 0xFFFFFFFF)
            return run0(entry, lo, hi, list(patches) + [(ML_ADDR, MLCODE[0])], args, stack, pre, ret,
                        list(raw) + [(ML_ADDR, ML_ADDR + ML_SLOT)] + ([RAW_GGET] if raw else []))
        Cc.run = Cc.B.run = run
        return self

    def __exit__(self, *a):
        e2.CFLAGS, Cc.run, Cc.B.run = self.saved


def c5_variant(quick):
    """-> (Eintraege C5DAT4/C5C4/HLVF2/HC5L1..4, code, sym, Testzeilen)"""
    from apply_patch import PATCHES
    out = []
    with _LensC5():
        e, code, sym, ent = Cc.build_all()
        assert e["C5GRP3"][2] == PATCHES["C5GRP3"][2], "C5GRP3 muss unveraendert bleiben"
        al = Cc.alias(e)
        B = Cc.B
        old = (B.GROUP, B.CAVE_END, getattr(B, "GROUP_OLD", None))
        B.GROUP_OLD = B.GROUP
        B.GROUP, B.CAVE_END = Cc.GROUP, Cc.CAVE_END
        try:
            out.append(Cc.selftest_fw(e))
            out.append(Cc.selftest_build(e, sym, ent))
            out.append(Cc.selftest_event(e, sym))
            out.append(Cc.selftest_real_setter(e, sym))
            out.append(B.selftest_factory(al))
            out.append(B.selftest_focus(al, sym))
            out.append(B.selftest_tabs(al))
            out.append(B.selftest_tab5(al, sym))
            out.append(Cc.selftest_reg(e, sym))
            out.append(Cc.selftest_lvf(e, sym))
        finally:
            B.GROUP, B.CAVE_END = old[0], old[1]
            if old[2] is None:
                del B.GROUP_OLD
            else:
                B.GROUP_OLD = old[2]
    res = {}
    for k, new in C5REN.items():
        a, o, n, d = e[k]
        o = PATCHES[k][1]                                   # Original der Firmware (bzw. leere Cave)
        if o == b"\xff" * len(o):                           # Cave: volle Laenge pruefen (review_lens N1, C5C4 > C5C3)
            o = b"\xff" * len(n)
        res[new] = (a, o, n, d.replace("1.92", "2.04").replace("C5C3", "C5C4") + " [mit -DC5_LENS: Zeile 8 OBJEKTIV]")
    return res, code, sym, out


def entries(c5e):
    from apply_patch import PATCHES
    e = {"MLENS": (ML_ADDR, b"\xff" * len(MLCODE[0]), MLCODE[0],
                   "C-Blob 2.04 (zig, tools/mod/mod_lens.c): Sprungtabelle +0 mlens_next / +4 mlens_label (C5-Zeile "
                   "OBJEKTIV, Profile LENS1..9 ueber MODC2 +0xC), +8 mlens_exif, +0xC mlens_push, +0x10 mlens_mn, "
                   "Trampolin Exif-Verteiler")}
    e.update(c5e)
    for k, (hk, kind, off, desc) in EXHOOK.items():
        a, ob = HOOKS[hk]
        ob = bytes.fromhex(ob)
        new = s12.asm(f"b {ML_ADDR + off:#x}", a) if kind == "b" else C5.bl_insn(a, ML_ADDR + off)
        e[k] = (a, ob, new, desc)
    e.update(version_entries())
    return e


def image204(e):
    from apply_patch import PATCHES
    assert S202_PATH.exists(), "build/fwdc230b_dec_s202.bin fehlt: python3 tools/build_all.py --only 202"
    d = bytearray(S202_PATH.read_bytes())
    for old, new in C5REN.items():                          # Vorgaenger aus 2.02 entfernen
        a, o, n, _ = PATCHES[old]
        assert bytes(d[a - ROM:a - ROM + len(n)]) == n, f"s202: {old}"
        d[a - ROM:a - ROM + len(n)] = o
    for k, (a, o, n, _) in e.items():
        if k.startswith("V"):
            continue
        assert bytes(d[a - ROM:a - ROM + len(o)]) == o, f"s202: {k} belegt"
        d[a - ROM:a - ROM + len(n)] = n
    for k in ("VN204A", "VN204B", "V204A", "V204B"):
        a, o, n, _ = e[k]
        assert bytes(d[a - ROM:a - ROM + len(n)]) in (bytes([2, 2]), b"2.02"), k
        d[a - ROM:a - ROM + len(n)] = n
    return bytes(d)


def selftest_integration(img):
    """MLENS im Image 2.04 mit echtem MODC2 (INI per mod_boot_load): mlens_next/mlens_label == Referenz."""
    import build_stage_cfg as CFG2
    n = 0
    inis = [PROFS, {}, {"LENS1": "Helios 44-2, 58, 2 # Kommentar", "LENS3": "Tair; 300, 300", "LENS9": "x,8"},
            {f"LENS{i}": f"P{i}, {FOC_MM[i * 4]}" for i in range(1, 10)}]
    for cfg in inis:
        sy = CFG2.Sys(img)
        if cfg:
            sy.files["D:\\MODCFG.INI"] = bytearray("".join(f"{k} = {v}\n" for k, v in cfg.items()).encode("latin-1"))
            assert sy.load() == "O"
        else:
            assert sy.load() == "N"
        got = {k: sy.gs(k.encode())[1].decode("latin-1") for k in cfg}
        assert all(got[k] == v[:31] for k, v in cfg.items()), got
        for k in range(0, 11):
            for idx in (0, 12, 13, 20, 30, 37, 38):
                for right in (0, 1):
                    r = sy.call(ML_ADDR, [k, idx, right])
                    assert (r >> 8, r & 0xFF) == move(cfg, k, idx, right), (cfg, k, idx, right, hex(r))
                    n += 1
                sy.uc.mem_write(0x40F0C000, b"\x55" * 32)
                on = sy.call(ML_ADDR + 4, [k, idx, 0x40F0C000])
                txt = sy.cstr(0x40F0C000, 32).decode("latin-1")
                exp = label(cfg, k, idx)
                assert (on == 1 and txt == exp) or (on == 0 and exp == Cc.foc_text(idx)), (cfg, k, idx, on, txt, exp)
                n += 1
    sy = CFG2.Sys(img)                                       # mitgelieferte Beispiel-INI laedt fehlerfrei
    sy.files["D:\\MODCFG.INI"] = bytearray((ROOT / "sdcard/MODCFG.INI").read_bytes())
    assert sy.load() == "O", "sdcard/MODCFG.INI laedt nicht fehlerfrei (Zeile > 127 Zeichen? Wert > 31?)"
    assert all(len(v) for k, v, _ in sy.ents())
    return f"Integration: {n} Aufrufe mlens_next/mlens_label im Image 2.04 mit echtem MODC2-Getter (4 INIs, auch ohne INI); " \
           f"sdcard/MODCFG.INI laedt fehlerfrei ({len(sy.ents())} Eintraege)"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--quick", action="store_true")
    ap.add_argument("--entries", action="store_true")
    ap.add_argument("--check", action="store_true")
    a = ap.parse_args()
    code, sym = build()
    SYM.update(sym)
    MLCODE.extend(build_ml())
    c5e, c5code, c5sym, c5out = c5_variant(a.quick)
    assert c5code == code and c5sym["c5_event"] == sym["c5_event"], "C5C4 == build(lens=True)"
    res = entries(c5e)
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
    img = image204(res)
    built = ROOT / "build/fwdc230b_dec_s204.bin"
    if built.exists():
        bd = built.read_bytes()
        diff = [i for i in range(0, 0x01000000, 4) if bd[i:i + 4] != img[i:i + 4]]
        assert [ROM + i for i in diff] in ([], [0x020001F0]), [hex(ROM + i) for i in diff[:8]]
        print("Image: Emulator-Image == build/fwdc230b_dec_s204.bin (ausser Ausgleichswort 0x020001F0)")
    print("C5-Regression (1.92-Selbsttests mit C5C4, MLENS echt, keine INI):")
    for line in c5out:
        print("  " + line)
    print(selftest_integration(img))
    print(selftest_regress())
    print(selftest_audit(code, sym))
    print(selftest_walk(code, a.quick))
    print(selftest_parse(code, a.quick))
    print(selftest_exif_fw())
    print(selftest_exif())
    print(f"MLENS: {len(MLCODE[0])} B @0x{ML_ADDR:08X}; C5C4: {len(code)} B @0x{C5C_ADDR:08X} (Slot {C5C_SLOT:#x}), "
          f"c5_focus @0x{sym['c5_focus']:08X}, c5_tab5 @0x{sym['c5_tab5']:08X}, lvf_stub @0x{sym['lvf_stub']:08X}; "
          f"Selbsttests 2.04 OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
