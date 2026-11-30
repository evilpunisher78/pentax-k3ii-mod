#!/usr/bin/env python3
"""
build_stage_public276.py — Stufe 2.76 "public" (oeffentliche Fassung, notes/stage_public276.md): 2.46 "en" plus die am
Body bestaetigten Funktionen der privaten Linie, ohne Mess-/Diagnoseteile. Kein Rollback-Image (Rueckweg 1.12).

Basis 2.50 (= 2.46 + Halbdruck-Fix HPDC3). Dazu:
  FDSO    0x02B4A000  tools/mod/mod_fdspeed.c -DFDS_SOLO: GUI-Present billiger (CLUT nur geaenderte Bloecke) wie 2.52,
                      aber eigenstaendig: Anker 0x40409480 (32 B) + Merker 0x40409534, LV-Kriterium = LV-Iterations-
                      zaehler *(0x4041DB28+0x44); Hooks HCLUT/HPGATE wie 2.52
  C5C9/C5DAT6/HC5J1..4/MLVQ/HLXV2   wie 2.56 (C5 Seite 2 Zeile 7 "M LENS APERTURE" = 0x2AD Bit 6, englisch)
  MLENS3  0x02AF5800  wie 2.75 Teil B (mod_lens.c -DMOD_EN -DML_DLY: LENSn mit optionalem 4. Feld ms)
  MLAP2   0x02B4C000  wie 2.75 Teil B (mod_mlens.c -DML_DLY) + Hooks HMLR/HMLG1..3/HMAV/HMAM/HMVAL/HMLV/HMST/HLXF (2.56)
  MLAVP   0x02B4D000  mod_mlav.c -DMLAV_CAMITEM -DMLAV_SHOT -DMLAV_LV -DML_DLY -DMLAV_LATCH: Av mit M-Objektiv wie
                      2.73/2.75 (HAVT/HAVL/HAVP/HSHOT), ohne Diagnose/Aufzeichnung; Saetze S/U in MODC2 res[5..7]
  SLAPP   0x02B52000  mod_slap.c -DSLAP_LV -DSLAP_PROF -DSLAP_MIN: langsame Blende je Objektivprofil wie 2.75 Teil B,
                      Satz nur 0x10 B (Kmd-1-Zaehler) bei 0x40409470; Hook HSLAP wie 2.71
  VN276A/B, V276A/B   Version 2.76

  PYTHONPATH=build/pytools:build/pylib python3 tools/cave/build_stage_public276.py [--quick|--entries|--check]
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
import build_stage_c5p2 as CP                   # noqa: E402

ROM, M32 = 0x02000000, 0xFFFFFFFF
MOD_DIR = ROOT / "tools/mod"
DEC_PATH = ROOT / "build/fwdc230b_dec.bin"
S250_PATH = ROOT / "build/fwdc230b_dec_s250.bin"
S276_PATH = ROOT / "build/fwdc230b_dec_s276.bin"

# --- Adressen
FDS_ADDR, FDS_SLOT = 0x02B4A000, 0x2000
MLAP_ADDR, MLAP_SLOT = 0x02B4C000, 0x1000
MLAV_ADDR, MLAV_SLOT = 0x02B4D000, 0x2000
SLAP_ADDR, SLAP_SLOT = 0x02B52000, 0x1000
LV_ADDR = 0x02B32000
# RAM (statisch frei, Selbsttest): Merker = letztes Byte der alten RAM-Tab-Liste 2 (.data-Init 0x44, tot mit TABP/TABPD),
# Anker FDSO und Satz SLAPP am Ende der NOINIT-Luecke 0x403094B0..0x404094AF (kein Verweis im Code)
MARK, ANC, ANC_SIZE = 0x40409534, 0x40409480, 0x20
SLAP_REC, SLAP_REC_SIZE = 0x40409470, 0x10
GAP_LO, GAP_HI = 0x403094B0, 0x404094B0
DB28 = 0x4041DB28                                  # LV-Debugstruktur, +0x44 LV-Iterationszaehler
K_OTM = 0x403081E0

MLAV_DEFS = ("-DMLAV_CAMITEM", "-DMLAV_SHOT", "-DMLAV_LV", "-DML_DLY=1", "-DMLAV_LATCH")
SLAP_DEFS = (f"-DSLAP_REC={SLAP_REC:#x}u", "-DSLAP_LV", "-DSLAP_PROF", "-DSLAP_MIN")

# Hook-Stellen: Name -> (Adresse, Originalbytes, Ziel-Blob, Offset in dessen Sprungtabelle, bl?)
SITES = {
    "HCLUT": (0x025954B0, bytes.fromhex("a1feffeb"), FDS_ADDR, 0x0, True),
    "HPGATE": (0x026FFAC8, bytes.fromhex("003e00eb"), FDS_ADDR, 0x4, True),
    "HMLR": (0x025131EC, bytes.fromhex("01b0a0e3"), MLAP_ADDR, 0x00, False),
    "HMLG1": (0x026F89F0, bytes.fromhex("f0412de9"), MLAP_ADDR, 0x04, False),
    "HMLG2": (0x026F88A4, bytes.fromhex("f0412de9"), MLAP_ADDR, 0x08, False),
    "HMLG3": (0x026F8AFC, bytes.fromhex("0100a0e3"), MLAP_ADDR, 0x0C, False),
    "HMAV": (0x02532578, bytes.fromhex("6cffffea"), MLAP_ADDR, 0x10, False),
    "HMAM": (0x02532590, bytes.fromhex("e4ffffea"), MLAP_ADDR, 0x14, False),
    "HMVAL": (0x026F97EC, bytes.fromhex("70402de9"), MLAP_ADDR, 0x18, False),
    "HMLV": (0x02313930, bytes.fromhex("000056e3"), MLAP_ADDR, 0x1C, True),
    "HMST": (0x02369BCC, bytes.fromhex("0010a0e3"), MLAP_ADDR, 0x20, False),
    "HLXV2": (0x027E9458, bytes.fromhex("70402de9"), MLAP_ADDR, 0x24, False),
    "HLXF": (0x025C7E54, bytes.fromhex("06fcffeb"), MLAP_ADDR, 0x28, True),
    "HAVT": (0x025028E0, bytes.fromhex("010056e3"), MLAV_ADDR, 0x00, True),
    "HAVL": (0x024E9308, bytes.fromhex("f9ffff1a"), MLAV_ADDR, 0x04, False),
    "HAVP": (0x02636790, bytes.fromhex("67d4faeb"), MLAV_ADDR, 0x08, True),
    "HSHOT": (0x02638594, bytes.fromhex("535efdeb"), MLAV_ADDR, 0x10, True),
    "HSLAP": (0x02638598, bytes.fromhex("6c009de5"), SLAP_ADDR, 0x00, False),
}
# Ersetzungen gegenueber 2.50 (alt -> neu) und neue Eintraege
REPL = {"C5C8": "C5C9", "C5DAT5": "C5DAT6", **{f"HC5K{n}": f"HC5J{n}" for n in "1234"}, "MLVP": "MLVQ",
        "HLXV": "HLXV2", "MLENS2": "MLENS3"}
NEW = ("FDSO", "HCLUT", "HPGATE", "MLAP2", "HMLR", "HMLG1", "HMLG2", "HMLG3", "HMAV", "HMAM", "HMVAL", "HMLV", "HMST",
       "HLXF", "MLAVP", "HAVT", "HAVL", "HAVP", "HSHOT", "SLAPP", "HSLAP")
VERSION = (276, "oeffentliche Fassung: 2.50 + Present-Optimierung (FDSO) + M-Objektiv (Blende per Rad, Mehrfeld, Anzeige, "
                "EXIF, Av richtig auch im LV) + langsame Blende je Objektivprofil; ohne Mess-/Diagnoseteile")
# extern erlaubte Ziele (b/bl) je neuem Blob
EXT = {
    "FDSO": {0x0270C56C, 0x0270DE4C, 0x0270F2D0, 0x02594F3C},
    "MLAVP": {0x026F1708, 0x026F1A50, 0x024F1748, 0x0272D844, 0x02AF240C, 0x024E92E8, 0x024E92F4, 0x024EB934,
              0x026EC280, 0x02704458, 0x02754BA4, 0x02706B30, 0x024E9200, 0x0258FEE8},
    "SLAPP": {0x026F1708, 0x026F1A50, 0x02AF240C, 0x0270BF34, 0x0263859C},
}
DESC = {
    "FDSO": ("C-Blob 2.76 (zig, tools/mod/mod_fdspeed.c -DFDS_SOLO): CLUT-Wandlung FUN_02594F3C bitidentisch billiger "
             "(Schattenkopie der Leinwand dm+0xB4, je Zielpuffer nur geaenderte 32-px-Bloecke) nur im Live View "
             "(LV-Iterationszaehler 0x4041DB28+0x44 innerhalb 200 ms geaendert), sonst Original; Anker 0x40409480 "
             "(32 B) + Merker 0x40409534, Zustand einmal malloc im GUI-Task"),
    "MLAVP": ("C-Blob 2.76 (zig, tools/mod/mod_mlav.c -DMLAV_CAMITEM -DMLAV_SHOT -DMLAV_LV -DML_DLY -DMLAV_LATCH): Av mit "
              "Objektiv ohne A-Kontakte (HAVT/HAVL/HAVP/HSHOT wie 2.73/2.75, auch im LV), Saetze S/U in MODC2 res[5..7], "
              "ohne Diagnose/Aufzeichnung; Sprungtabelle +0x0C Platzhalter, +0x10 shot_stub"),
    "SLAPP": ("C-Blob 2.76 (zig, tools/mod/mod_slap.c -DSLAP_LV -DSLAP_PROF -DSLAP_MIN): langsame Blende je Objektivprofil "
              "(4. Feld LENSn, nur Rad-Blende > Profil-Offenblende, Schalter 0x2AD Bit 6) wie 2.75 Teil B; Satz nur "
              "0x10 B (Kmd-1-Zaehler) bei 0x40409470"),
}


# ===========================================================================
# Bau
# ===========================================================================
def _check_zig():
    v = e2.zig("version", capture=True).stdout.strip()
    assert v == e2.ZIG_VERSION, f"zig {v} != {e2.ZIG_VERSION}"


def cc(src, ld, entry, base, defs=(), opt=("-Os", "-g"), ld_text=None):
    tmp = Path(tempfile.mkdtemp())
    ldp = MOD_DIR / ld
    if ld_text is not None:
        ldp = tmp / ld
        ldp.write_text(ld_text)
    elf = tmp / (entry + ".elf")
    e2.zig("cc", *e2.CFLAGS, *opt, *defs, "-I", str(MOD_DIR), str(MOD_DIR / src), "-o", str(elf), "-T", str(ldp),
           "-Wl,--gc-sections", f"-Wl,--entry={entry}", capture=True)
    code, sym = H._text(elf.read_bytes(), base)
    code += b"\xff" * (-len(code) % 4)
    assert sym[entry] == base, (entry, hex(sym[entry]))
    return code, sym


def b_insn(at, to, link=False):
    return struct.pack("<I", (0xEB if link else 0xEA) << 24 | (((to - at - 8) >> 2) & 0xFFFFFF))


def build_blobs():
    """-> {Name: (code, sym)}"""
    _check_zig()
    out = {}
    with CP._Flags(["-DC5_PAGE2=1", "-DC5_EN=1", "-DC5_MLENS=1"]):
        out["C5C9"] = LN.build(lens=True)
    ld = (MOD_DIR / "mod_lvsw.ld").read_text()
    old = "fw_lvf_stub  = 0x02AF10AC;"
    assert ld.count(old) == 1
    out["MLVQ"] = cc("mod_lvmeter.c", "mod_lvsw_ml.ld", "lvd_entry", LV_ADDR, ("-DMOD_SW=1", "-DMOD_EN=1"),
                     ld_text=ld.replace(old, f"fw_lvf_stub  = 0x{out['C5C9'][1]['lvf_stub']:08X};"))
    with CP._Flags(["-DML_DLY=1"]):
        with CP._Flags(["-DMOD_EN=1"]):
            out["MLENS3"] = LN.build_ml()
        out["MLAP2"] = cc("mod_mlens.c", "mod_mlens.ld", "mlap_entry", MLAP_ADDR)
    out["FDSO"] = cc("mod_fdspeed.c", "mod_fdspeed.ld", "fds_entry", FDS_ADDR, ("-DFDS_SOLO=1",), opt=())
    out["MLAVP"] = cc("mod_mlav.c", "mod_mlav.ld", "mlav_entry", MLAV_ADDR, MLAV_DEFS)
    out["SLAPP"] = cc("mod_slap.c", "mod_slap.ld", "slap_entry", SLAP_ADDR, SLAP_DEFS)
    for k, slot in (("FDSO", FDS_SLOT), ("MLAP2", MLAP_SLOT), ("MLAVP", MLAV_SLOT), ("SLAPP", SLAP_SLOT),
                    ("MLENS3", LN.ML_SLOT), ("C5C9", Cc.C5C_SLOT)):
        assert len(out[k][0]) <= slot, (k, len(out[k][0]), slot)
    return out


def versions():
    n, d = VERSION
    mj, mn = divmod(n, 100)
    asc = f"{mj}.{mn:02d}".encode()
    return {f"VN{n}A": (0x0200011C, b"\x0c\x01", bytes([mn, mj]), f"Binaeres Versionsfeld KopieA: {asc.decode()} ({d})"),
            f"VN{n}B": (0x0202001C, b"\x0c\x01", bytes([mn, mj]), f"Binaeres Versionsfeld KopieB: {asc.decode()}"),
            f"V{n}A": (0x02000164, b"1.12", asc, f"ASCII KopieA: Menue 'Ver:{asc.decode()}'"),
            f"V{n}B": (0x02020064, b"1.12", asc, f"ASCII KopieB: {asc.decode()}")}


def entries(blobs):
    """nur die Eintraege, deren Bytes dieser Builder erzeugt (FDSO/MLAVP/SLAPP + Versionen); die uebrigen 2.76-Eintraege
    werden in selftest_entries gegen den Neubau geprueft"""
    e = {}
    for k, a in (("FDSO", FDS_ADDR), ("MLAVP", MLAV_ADDR), ("SLAPP", SLAP_ADDR)):
        code = blobs[k][0]
        e[k] = (a, b"\xff" * len(code), code, DESC[k])
    e.update(versions())
    return e


def expected(blobs):
    """alle 2.76-spezifischen Eintraege (Adresse, Original, neu) aus dem Neubau"""
    from apply_patch import PATCHES
    x = {k: v[:3] for k, v in entries(blobs).items()}
    for k, a in (("C5C9", Cc.C5C_ADDR), ("MLVQ", LV_ADDR), ("MLENS3", LN.ML_ADDR), ("MLAP2", MLAP_ADDR)):
        x[k] = (a, b"\xff" * len(blobs[k][0]), blobs[k][0])
    c5sym = blobs["C5C9"][1]
    x["C5DAT6"] = (PATCHES["C5DAT5"][0], PATCHES["C5DAT5"][1], Cc.B.data_blob(c5sym))
    for (name, gid, hook), n in zip(Cc.CPAGES, "1234"):
        x[f"HC5J{n}"] = (hook, PATCHES[f"HC5K{n}"][1], C5.bl_insn(hook, c5sym["c5_tab5"]))
    for k, (at, orig, blob, off, link) in SITES.items():
        x[k] = (at, orig, b_insn(at, blob + off, link))
    return x


def patch_list():
    """Patchliste 2.76 = 2.50 mit REPL, + NEW, Version 2.76"""
    import build_all
    base = build_all.STAGES["250"][2].replace(build_all.ver(250), build_all.ver(276)).split(",")
    out = [REPL.get(k, k) for k in base]
    return out + list(NEW)


def image276(x):
    """s250 -> 2.76 (ohne Ausgleichswort)"""
    from apply_patch import PATCHES
    assert S250_PATH.exists(), "build/fwdc230b_dec_s250.bin fehlt: python3 tools/build_all.py --only 250"
    d = bytearray(S250_PATH.read_bytes())
    for old, new in REPL.items():
        a, o, n, _ = PATCHES[old]
        assert bytes(d[a - ROM:a - ROM + len(n)]) == n, f"s250: {old} fehlt"
        d[a - ROM:a - ROM + len(n)] = o
    for k in tuple(REPL.values()) + NEW:
        a, o, n = x[k]
        assert bytes(d[a - ROM:a - ROM + len(o)]) == o, f"s250: {k} belegt"
        d[a - ROM:a - ROM + len(n)] = n
    for k in ("VN276A", "VN276B", "V276A", "V276B"):
        a, o, n = x[k]
        assert bytes(d[a - ROM:a - ROM + len(n)]) in (bytes([50, 2]), b"2.50"), f"s250: {k}"
        d[a - ROM:a - ROM + len(n)] = n
    return bytes(d)


# ===========================================================================
# Selbsttests
# ===========================================================================
def u32(img, a):
    return struct.unpack_from("<I", img, a - ROM)[0]


def gap_refs(dec):
    """pc-relative Literale und movw/movt-Paare im Boot- und A9-/Kernel-Code mit Wert in [lo, hi)"""
    out = []
    for lo, hi in ((0x02000000, 0x02020000), (0x02100000, 0x02A80000)):
        for o in range(lo - ROM, hi - ROM, 4):
            w = struct.unpack_from("<I", dec, o)[0]
            if w >> 28 == 0xF:
                continue
            if (w & 0x0F7F0000) == 0x051F0000:
                la = ROM + o + 8 + ((w & 0xFFF) if w >> 23 & 1 else -(w & 0xFFF))
                if la & 3 == 0 and ROM <= la < ROM + len(dec) - 3:
                    v = struct.unpack_from("<I", dec, la - ROM)[0]
                    if GAP_LO <= v < GAP_HI:
                        out.append((ROM + o, v))
            elif (w & 0x0FF00000) == 0x03400000 and 0x4030 <= (((w >> 4) & 0xF000) | (w & 0xFFF)) <= 0x4040:
                rd = (w >> 12) & 15
                for k in range(1, 12):
                    w2 = struct.unpack_from("<I", dec, o - 4 * k)[0]
                    if (w2 & 0x0FF00000) == 0x03000000 and (w2 >> 12) & 15 == rd:
                        v = ((((w >> 4) & 0xF000) | (w & 0xFFF)) << 16) | ((w2 >> 4) & 0xF000) | (w2 & 0xFFF)
                        if GAP_LO <= v < GAP_HI:
                            out.append((ROM + o, v))
                        break
    return out


def selftest_fw(dec, img, plist):
    """Firmware-Fakten fuer die RAM-Stellen und Hook-Stellen"""
    from apply_patch import PATCHES
    out = []
    # Hook-Stellen: Originalbytes in 1.12
    for k, (at, orig, _b, _o, _l) in SITES.items():
        assert dec[at - ROM:at - ROM + 4] == orig, f"{k}: Originalbytes"
    # Merker 0x40409534: .data-Init 0x44 (.data ab 0x404094B0 <- ROM 0x02A84504), nur ueber die von TABP/TABPD ersetzten
    # Literale erreichbar; TABP/TABPD im Image
    assert dec[0x02A84504 - ROM + (MARK - 0x404094B0)] == 0x44, ".data-Init des Merkers"
    lits = [ROM + o for o in range(0, len(dec) - 3, 4) if 0x40409518 <= struct.unpack_from("<I", dec, o)[0] <= MARK]
    assert lits == [0x024AF9A8, 0x024AF9AC], [hex(x) for x in lits]
    for k in ("TABP", "TABPD"):
        a, _, n, _ = PATCHES[k]
        assert k in plist and img[a - ROM:a - ROM + len(n)] == n, f"{k} fehlt (Merker waere lebendig)"
    # NOINIT-Luecke: einziger Treffer ist die Float-Konstante 3.0 bei 0x029701A8
    g = gap_refs(dec)
    assert g == [(0x029701A8, 0x40400000)], [(hex(a), hex(v)) for a, v in g[:5]]
    # MOD2-Anker (28 B 0x40409518..0x40409533) endet vor dem Merker
    assert 0x40409518 + 28 == MARK
    # LV-Iterationszaehler: 0x026739BC ldr r0,[pc,#-0xdcc]; ldr r1,[r0,#0x44]; add r1,r1,#1; str r1,[r0,#0x44]
    assert dec[0x026739BC - ROM:0x026739CC - ROM] == bytes.fromhex("cc0d1fe5441090e5011081e2441080e5"), "LV-Zaehler"
    assert u32(dec, 0x026739C4 - 0xDCC) == DB28
    # Kmd-1-Stelle: 0x02638594 bl FUN_0258fee8, danach ldr r0,[sp,#0x6c] (HSHOT/HSLAP)
    assert dec[0x02638594 - ROM:0x0263859C - ROM] == bytes.fromhex("535efdeb6c009de5")
    # Cave-Slots in 1.12 frei, kein anderer Patch der Liste in den neuen Slots
    for k, a, slot in (("FDSO", FDS_ADDR, FDS_SLOT), ("MLAP2", MLAP_ADDR, MLAP_SLOT), ("MLAVP", MLAV_ADDR, MLAV_SLOT),
                       ("SLAPP", SLAP_ADDR, SLAP_SLOT)):
        assert set(dec[a - ROM:a - ROM + slot]) == {0xFF}, f"{k}: Slot in 1.12 belegt"
    out.append(f"Firmware: {len(SITES)} Hook-Stellen Original, Merker 0x40409534 (.data 0x44, nur TABP/TABPD-Literale), "
               f"NOINIT-Luecke ohne Verweis (ausser Float 3.0), LV-Zaehler 0x026739BC, "
               f"Kmd-1-Stelle, 4 Slots frei")
    return "\n".join(out)


def _disasm_ext(name, code, sym, base, end_sym):
    from capstone import Cs, CS_ARCH_ARM, CS_MODE_ARM
    md = Cs(CS_ARCH_ARM, CS_MODE_ARM)
    cend = sym[end_sym]
    ext, a, n = set(), base, 0
    bad = ("udiv", "sdiv", "svc", "ldrex", "strex", "cps", "cpsid", "cpsie", "bkpt", "smc", "wfi", "wfe", "msr", "blx",
           "ldc", "stc", "mcr", "mcrr", "mrrc", "swp", "swpb", "setend")
    for i in md.disasm(code[:cend - base], base):
        a = i.address + i.size
        n += 1
        m, op = i.mnemonic, i.op_str
        assert not (m in bad or m.startswith("v")), f"{name}: verboten {i.address:#x} {m}"
        if m == "mrc":
            parts = [x.strip() for x in op.split(",")]
            assert parts[0] == "p15" and ", ".join(parts[3:6]) in ("c13, c0, #4", "c9, c13, #0"), (name, op)
        if m in ("b", "bl") or (m.startswith("b") and len(m) <= 4 and op.startswith("#")):
            t = int(op[1:], 16)
            if not base <= t < cend:
                ext.add(t)
    assert a == cend, f"{name}: Disassembly bricht ab bei {a:#x}"
    return ext, n


def blob_consts(code):
    """32-bit-Konstanten eines Blobs: alle ausgerichteten Woerter (Literale) und movw/movt-Paare (gleiches Register)"""
    ws = {struct.unpack_from("<I", code, o)[0] for o in range(0, len(code) - 3, 4)}
    for o in range(0, len(code) - 3, 4):
        w = struct.unpack_from("<I", code, o)[0]
        if (w & 0x0FF00000) == 0x03400000 and w >> 28 != 0xF:              # movt rd
            rd = (w >> 12) & 15
            for k in range(1, 16):
                if o - 4 * k < 0:
                    break
                w2 = struct.unpack_from("<I", code, o - 4 * k)[0]
                if (w2 & 0x0FF00000) == 0x03000000 and (w2 >> 12) & 15 == rd:   # movw rd
                    ws.add(((((w >> 4) & 0xF000) | (w & 0xFFF)) << 16) | ((w2 >> 4) & 0xF000) | (w2 & 0xFFF))
                    break
    return ws


def selftest_audit(blobs):
    out = []
    for k, end in (("FDSO", "__fds_code_end"), ("MLAVP", "__mlav_code_end"), ("SLAPP", "__slap_code_end")):
        code, sym = blobs[k]
        base = {"FDSO": FDS_ADDR, "MLAVP": MLAV_ADDR, "SLAPP": SLAP_ADDR}[k]
        ext, n = _disasm_ext(k, code, sym, base, end)
        assert ext <= EXT[k], (k, [hex(x) for x in sorted(ext - EXT[k])])
        out.append(f"{k} {n} Befehle, extern {len(ext)}")
    # RAM-Konstanten im Bereich 0x40400000..0x4040FFFF (.data-Ende/NOINIT-Luecke): nur MOD2-Anker, Merker, FDSO-Anker,
    # SLAPP-Satz; FDSO adressiert seinen Anker relativ zum Merker
    allowed = {"FDSO": {MARK, ANC}, "MLAVP": {0x40409518}, "SLAPP": {0x40409518, SLAP_REC}}
    for k in allowed:                                    # die uebrigen Blobs sind bytegleich zu getesteten Stufen
        ws = {w for w in blob_consts(blobs[k][0]) if 0x40400000 <= w < 0x40410000}
        assert ws <= allowed[k], (k, [hex(w) for w in sorted(ws)])
        assert (MARK in ws) == (k == "FDSO") and (SLAP_REC in ws) == (k == "SLAPP"), k
    # MLAVP: Sprungtabelle +0x0C Platzhalter bx lr, +0x10 -> shot_stub
    code, sym = blobs["MLAVP"]
    assert code[0x0C:0x10] == bytes.fromhex("1eff2fe1"), "MLAVP +0x0C"
    assert code[0x10:0x14] == b_insn(MLAV_ADDR + 0x10, sym["shot_stub"]), "MLAVP +0x10"
    assert "fds_gate_on" in blobs["FDSO"][1] and "fds_clut" in blobs["FDSO"][1]
    out.append("RAM 0x40400000..0x4040FFFF nur MOD2-Anker/Merker/FDSO-Anker/SLAPP-Satz, MLAVP-Tabelle ok")
    return "Audit: " + "; ".join(out)


def selftest_entries(blobs, plist):
    """alle 2.76-Eintraege aus apply_patch == Neubau; uebernommene Blobs bytegleich zu ihren Quellen-Flags"""
    from apply_patch import PATCHES, check_groups
    x = expected(blobs)
    bad = [k for k, v in x.items() if k not in PATCHES or tuple(PATCHES[k][:3]) != v]
    assert not bad, f"apply_patch weicht vom Neubau ab: {bad}"
    err = check_groups(plist)
    assert not err, err
    assert len(plist) == len(set(plist))
    # Bereiche disjunkt
    rng = sorted((PATCHES[k][0], PATCHES[k][0] + len(PATCHES[k][2]), k) for k in plist)
    for (a0, e0, k0), (a1, e1, k1) in zip(rng, rng[1:]):
        if k0.startswith("V") and k1.startswith("V"):
            continue
        assert e0 <= a1, f"Ueberlappung {k0}/{k1}"
    return f"Eintraege: {len(x)} 2.76-Eintraege == Neubau, check_groups ok, {len(plist)} Patches disjunkt"


# --- kleiner Emulator fuer FDSO: Anker/LV-Kriterium/malloc (die A'-Wandlung selbst ist der 2.52-Code)
class FEmu:
    STK, MAL, MAL2 = 0x41000000, 0x48000000, 0x48100000

    def __init__(self, img):
        from unicorn import Uc, UC_ARCH_ARM, UC_MODE_ARM, UC_HOOK_CODE, UC_HOOK_MEM_WRITE
        self.uc = Uc(UC_ARCH_ARM, UC_MODE_ARM)
        self.uc.mem_map(ROM, 0x01100000)
        self.uc.mem_write(ROM, img[:0x01100000])
        self.uc.mem_map(0x40000000, 0x02000000)
        self.uc.mem_map(0x48000000, 0x00200000)
        self.malloc = [self.MAL]
        self.mallocs, self.writes = [], []
        self.uc.hook_add(UC_HOOK_CODE, self._code, begin=ROM, end=ROM + 0x01100000)
        self.uc.hook_add(UC_HOOK_MEM_WRITE, lambda uc, acc, a, sz, v, ud: self.writes.append((a, sz)))
        self.uc.mem_write(MARK, b"\x44")
        self.uc.mem_write(ANC, bytes(range(0x20)))           # NOINIT: Reste aus dem vorigen Einschalten
        self.w32(K_OTM, 5000)
        self.w32(DB28 + 0x44, 100)
        self.w32(0x40100000, 0x40200000)                     # percpu -> TCB

    def w32(self, a, v):
        self.uc.mem_write(a, struct.pack("<I", v & M32))

    def r32(self, a):
        return struct.unpack("<I", self.uc.mem_read(a, 4))[0]

    def _code(self, uc, a, size, _):
        from unicorn.arm_const import UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_PC, UC_ARM_REG_LR
        if a == 0x0270C56C:
            assert uc.reg_read(UC_ARM_REG_R1) == 0x5A480
            r = self.malloc[min(len(self.mallocs), len(self.malloc) - 1)]
            self.mallocs.append(r)
            uc.reg_write(UC_ARM_REG_R0, r)
            uc.reg_write(UC_ARM_REG_PC, uc.reg_read(UC_ARM_REG_LR))
        elif a == 0x0270DE4C:
            uc.reg_write(UC_ARM_REG_R0, 0x40300000)
            uc.reg_write(UC_ARM_REG_PC, uc.reg_read(UC_ARM_REG_LR))
        elif a == 0xDEAD0000:
            uc.emu_stop()
        elif not FDS_ADDR <= a < FDS_ADDR + FDS_SLOT:
            raise AssertionError(f"FDSO: unerwartet {a:#x}")
        if a in self.sp_ins:
            kind, reg = self.sp_ins[a]
            import unicorn.arm_const as A
            v = {"mode": 0x13, "percpu": 0x40100000, "ccnt": 0x1234}[kind]
            uc.reg_write(getattr(A, "UC_ARM_REG_" + reg.upper()), v)
            uc.reg_write(UC_ARM_REG_PC, a + 4)
        _ = UC_ARM_REG_R1

    def nonstack(self):
        return [w for w in self.writes if not self.STK - 0x400 <= w[0] < self.STK]

    def call(self, fn, *args):
        import unicorn.arm_const as A
        for i, v in enumerate(args[:4]):
            self.uc.reg_write(getattr(A, f"UC_ARM_REG_R{i}"), v & M32)
        sp = self.STK - 8
        for i, v in enumerate(args[4:]):
            self.w32(sp + 4 * i, v)
        self.uc.reg_write(A.UC_ARM_REG_SP, sp)
        self.uc.reg_write(A.UC_ARM_REG_LR, 0xDEAD0000)
        self.uc.reg_write(A.UC_ARM_REG_CPSR, 0x13)
        self.writes = []
        self.uc.emu_start(fn, 0xDEAD0000, count=200000)
        for a, sz in self.writes:
            ok = self.STK - 0x400 <= a < self.STK or ANC <= a < ANC + ANC_SIZE or a == MARK or \
                any(m <= a < m + 0x5A480 for m in self.mallocs if m)
            assert ok, f"FDSO: Schreibzugriff {a:#x}"
        return self.uc.reg_read(A.UC_ARM_REG_R0)


def _special(code, base):
    from capstone import Cs, CS_ARCH_ARM, CS_MODE_ARM
    md = Cs(CS_ARCH_ARM, CS_MODE_ARM)
    sp = {}
    for i in md.disasm(code, base):
        if i.mnemonic == "mrs":
            sp[i.address] = ("mode", i.op_str.split(",")[0].strip())
        elif i.mnemonic == "mrc":
            parts = [x.strip() for x in i.op_str.split(",")]
            sp[i.address] = ({"c13, c0, #4": "percpu", "c9, c13, #0": "ccnt"}[", ".join(parts[3:6])], parts[2])
    return sp


def selftest_fdso(img, blobs):
    """Anker je Einschalten, LV-Kriterium (Zaehler innerhalb 200 ms geaendert), malloc nur im LV, Fehlversuche, nie
    Schreiben ausserhalb Anker/Merker/Zustand/Stapel; fds_clut liest ohne Zustand nur"""
    code, sym = blobs["FDSO"]
    em = FEmu(img)
    em.sp_ins = _special(code[:sym["__fds_code_end"] - FDS_ADDR], FDS_ADDR)
    on, off, clut = sym["fds_gate_on"], sym["fds_gate_off"], sym["fds_clut"]
    t = 5000
    n = 0

    def tick(ms, frames):
        nonlocal t
        t += ms
        em.w32(K_OTM, t)
        em.w32(DB28 + 0x44, em.r32(DB28 + 0x44) + frames)

    # 1. Start: fds_clut vor dem ersten Gate liest nur (Merker 0x44) -> Original
    assert em.call(clut, 0, 0x48180000, 0x48190000, 16, 2) == 0 and not em.nonstack()
    # 2. erstes Gate ohne LV: Anker angelegt, Merker 0xA0, kein malloc
    assert em.call(on, em.STK - 0x200) == 0
    assert em.uc.mem_read(MARK, 1)[0] == 0xA0 and em.r32(ANC) == 0x41534446 and em.r32(ANC + 4) == 0
    assert em.r32(ANC + 0x10) == 100 and em.r32(ANC + 0x14) == t and not em.mallocs
    n += 2
    # 3. ohne LV-Bilder vergeht Zeit: nie aktiv, kein malloc
    for _ in range(5):
        tick(100, 0)
        assert em.call(on, em.STK - 0x200) == 0 and not em.mallocs
        assert em.call(clut, 0, 0x48180000, 0x48190000, 16, 2) == 0
    n += 10
    # 4. Zaehler aendert sich nach langer Pause (letzte Probe 100 ms alt -> sofort aktiv)
    tick(100, 3)
    st = em.call(on, em.STK - 0x200)
    assert st == em.MAL and em.mallocs == [em.MAL] and em.uc.mem_read(MARK, 1)[0] == 0xA5
    assert em.r32(ANC + 4) == em.MAL and em.r32(ANC + 8) == ~em.MAL & M32 and em.r32(em.MAL) == 0x31534446
    em.call(off, st)
    n += 1
    # 5. LV laeuft weiter: Gate liefert den Zustand, kein zweites malloc; Probe nach > 200 ms Pause -> inaktiv
    for _ in range(4):
        tick(60, 2)
        assert em.call(on, em.STK - 0x200) == em.MAL
    tick(60, 0)
    assert em.call(on, em.STK - 0x200) == em.MAL                     # Zaehler 60 ms unveraendert: noch aktiv
    tick(150, 0)
    assert em.call(on, em.STK - 0x200) == 0                          # 210 ms ohne Aenderung: LV aus
    tick(300, 5)
    assert em.call(on, em.STK - 0x200) == 0                          # Aenderung nach 300 ms ohne Probe: noch unbekannt
    tick(50, 1)
    assert em.call(on, em.STK - 0x200) == em.MAL                     # naechste Probe 50 ms spaeter: aktiv
    assert len(em.mallocs) == 1
    n += 8
    # 6. neues Einschalten: Merker wieder 0x44, alter Anker wird nicht benutzt; malloc-Fehlversuche (0, dann unbrauchbar)
    em.uc.mem_write(MARK, b"\x44")
    em.malloc = [0, 0, 0x40001002]
    em.mallocs = []
    tick(100, 0)
    assert em.call(on, em.STK - 0x200) == 0 and em.uc.mem_read(MARK, 1)[0] == 0xA0 and em.r32(ANC + 4) == 0
    tick(50, 2)
    assert em.call(on, em.STK - 0x200) == 0 and em.uc.mem_read(MARK, 1)[0] == 0xE1 and em.mallocs == [0]
    def run_ms(total):
        for _ in range(total // 50):                                 # LV laeuft (Probe je 50 ms, Zaehler aendert sich)
            tick(50, 2)
            assert em.call(on, em.STK - 0x200) == 0
    run_ms(950)
    assert em.mallocs == [0] and em.uc.mem_read(MARK, 1)[0] == 0xE1  # < 1 s: kein neuer Versuch
    run_ms(50)
    assert em.uc.mem_read(MARK, 1)[0] == 0xE2 and len(em.mallocs) == 2
    run_ms(1000)
    assert em.uc.mem_read(MARK, 1)[0] == 0xEF and len(em.mallocs) == 3   # unbrauchbarer Zeiger: aufgegeben
    run_ms(2000)
    assert len(em.mallocs) == 3                                      # nie wieder
    n += 6
    # 7. Merker mit fremdem Wert (TABP fehlt o. ae.): nichts
    em.uc.mem_write(MARK, b"\x13")
    tick(50, 2)
    assert em.call(on, em.STK - 0x200) == 0 and not em.nonstack()
    assert em.call(clut, 0, 0x48180000, 0x48190000, 16, 2) == 0
    n += 2
    # 8. Zufall: Gate-Ergebnis == Referenz des LV-Kriteriums
    em.uc.mem_write(MARK, b"\x44")
    em.malloc, em.mallocs = [em.MAL2], []
    rnd = random.Random(276)
    lvc = lvs = lvt = None
    for i in range(400):
        ms, fr = rnd.choice((10, 33, 60, 120, 199, 200, 201, 250, 600)), rnd.choice((0, 0, 1, 2))
        tick(ms, fr)
        c = em.r32(DB28 + 0x44)
        if lvc is None:
            lvc, lvs, lvt = c, t, t - 201
        else:
            if c != lvc:
                if (t - lvs) & M32 <= 200:
                    lvt = t
                lvc = c
            lvs = t
        act = (t - lvt) & M32 <= 200
        r = em.call(on, em.STK - 0x200)
        assert (r != 0) == act, (i, ms, fr, r, act)
        if r:
            em.call(off, r)
        n += 1
    return f"FDSO-Emulator: {n} Lagen (Anker je Einschalten, LV-Zaehler-Kriterium, malloc nur im LV, Fehlversuche/" \
           f"aufgegeben, fremder Merker, Zufall gegen Referenz; Schreibzugriffe nur Anker/Merker/Zustand/Stapel)"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--quick", action="store_true")
    ap.add_argument("--entries", action="store_true")
    ap.add_argument("--check", action="store_true")
    a = ap.parse_args()
    blobs = build_blobs()
    if a.entries:
        for k, (addr, orig, new, desc) in entries(blobs).items():
            o = f'b"\\xff"*{len(orig)}' if orig == b"\xff" * len(orig) and len(orig) > 1 else \
                (f'bytes.fromhex("{orig.hex()}")' if len(orig) > 4 else repr(orig))
            nb = f'bytes.fromhex("{new.hex()}")' if len(new) > 4 else repr(new)
            print(f'    "{k}": (0x{addr:08X}, {o}, {nb},\n             "{desc}"),')
        return 0
    if a.check:
        from apply_patch import PATCHES
        bad = 0
        for k, v in expected(blobs).items():
            p = PATCHES.get(k)
            ok = p is not None and tuple(p[:3]) == tuple(v)
            print(f"{k:8} {'OK' if ok else 'MISMATCH'}")
            bad += not ok
        return 1 if bad else 0
    dec = DEC_PATH.read_bytes()
    plist = patch_list()
    x = expected(blobs)
    img = image276(x)
    if S276_PATH.exists():
        bd = S276_PATH.read_bytes()
        diff = [i for i in range(0, 0x01000000, 4) if bd[i:i + 4] != img[i:i + 4]]
        assert [ROM + i for i in diff] in ([], [0x020001F0]), [hex(ROM + i) for i in diff[:8]]
        print("Image: s250 + 2.76-Eintraege == build/fwdc230b_dec_s276.bin (ausser Ausgleichswort 0x020001F0)")
    print(selftest_entries(blobs, plist))
    print(selftest_fw(dec, img, plist))
    print(selftest_audit(blobs))
    print(selftest_fdso(img, blobs))
    print("Selbsttests 2.76 OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
