#!/usr/bin/env python3
"""
build_stage_public287.py — Stufe 2.87 "public" (oeffentliche Fassung, notes/stage_public287.md): 2.76 plus die am Body
bestaetigten Funktionen der Linie 2.80..2.86, ohne Mess-/Diagnoseteile. Kein Rollback-Image (Rueckweg 1.12).

Basis 2.76 (alles bleibt). Dazu:
  RVZ3/HSNAP/HRVZ            0x02B58000  Sofortrueckschau-Zoom auf die Fokusstelle (mod_rvz.c -DRVZ_WRITE=2, wie 2.83..2.86),
                                         Schalter C5 Seite 2 Zeile 6 "REVIEW ZOOM AF" (0x2AD Bit 5)
  RVZP4/HPZE/HPZN/HMNB/HMNT  0x02B59000  PLAY-Zoom auf die Fokusstelle (mod_rvzc.c, Cache 15 Saetze, wie 2.86)
  LYESP                      0x02B56000  mod_eyesw.c -DEYS_FD_DIRECT: Augenerkennung + Gesichts-/Augenrahmen auf OSD-Ebene 1
                                         (wie 2.85/2.86), fd_stub geht direkt nach fd3_pre (FD3CL-Tabelle +0, wie 2.76)
  LYVB8/LYVB0/HEOSL/HEYEG    Einhakstellen wie 2.85/2.86; HLYFD = FD3CL-Tabelle +0 -> fd_stub (danach fd3_pre)
  GAFL1                      Pentax-Augensuche fest aus (wie 2.85/2.86)
  GLUP5/GCAF5                C5G-Stubs Lupe/CAF aufs Auge: nur noch Bit 5 (EYE DETECTION) zaehlt, Bits 3/4 wirkungslos
  C5CC/C5DAT9/HC5G1..4/MLVT  C5 (c5_menu3.c ... -DC5_EYESW -DC5_EYE1): Seite 1 = BW LEVER, FX LOOKS, HALF PRESS ZOOM,
                                         EYE DETECTION + Objektivzeile; Seite 2 wie 2.86 (Zeile 6 REVIEW ZOOM AF, 7 M LENS APERTURE)
  VN287A/B, V287A/B          Version 2.87

  PYTHONPATH=build/pytools:build/pylib python3 tools/cave/build_stage_public287.py [--entries|--check]
"""
import argparse, random, re, struct, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT / "tools/cave"))
sys.path.insert(0, str(ROOT / "tools"))
import build_stage_public276 as P6              # noqa: E402
import build_stage_c5 as C5                     # noqa: E402
import build_stage_c5c as Cc                    # noqa: E402
import build_stage_lens as LN                   # noqa: E402
import build_stage_c5p2 as CP                   # noqa: E402
import build_stage_en as EN                     # noqa: E402

ROM, M32 = 0x02000000, 0xFFFFFFFF
MOD_DIR = ROOT / "tools/mod"
DEC_PATH = ROOT / "build/fwdc230b_dec.bin"
S276_PATH = ROOT / "build/fwdc230b_dec_s276.bin"
S287_PATH = ROOT / "build/fwdc230b_dec_s287.bin"

# --- Adressen
LF_ADDR, LF_SLOT = 0x02B56000, 0x2000           # LYESP
RVZ_ADDR, RVZP_ADDR, RVZ_SLOT = 0x02B58000, 0x02B59000, 0x1000
MLV_ADDR = 0x02B32000
C5_END = 0x02AF1800                             # Slot C5Cx 0x02AF0800..0x02AF17FF, danach C5G
FDTAB, FD3_PRE = 0x02AAD000, 0x02AAEFA4         # FD3CL-Sprungtabelle +0 'b fd3_pre'
CAVE4E, EYE_RET = 0x02AAC000, 0x02664088
C5BITS, GHEOS, HEOS_RET, CAVE9B = 0x02AF1800, 0x02AF19C4, 0x02311158, 0x02AA1000
CAM_GUARD, CAM_PTR = 0x4041D890, 0x40483F7C     # C5G 'bits': Guard & 1, *(0x40483F7C + 0xC) = Store, Byte +0x6ED
SW_OFF = 0x20                                   # Setting 0x151 Bit 5 gesetzt = Augenerkennung AUS
# RAM-Saetze (NOINIT-Luecke 0x403094B0..0x404094AF), dazu aus 2.76: SLAPP 0x40409470..7F, FDSO 0x40409480..9F
LF_BASE, LF_SIZE = 0x40408100, 0x120
RVZ_REC, RVZ_REC_END = 0x40409400, 0x40409470
RVZP_REC, RVZP_END, RVZC_HDR, RVZC_END = 0x40408000, 0x40408050, 0x40408400, 0x40408800
MOD2_ANCHOR = 0x40409518

FLAGS_C5 = ["-DC5_PAGE2=1", "-DC5_EN=1", "-DC5_MLENS=1", "-DC5_RVZ=1", "-DC5_EYESW=1", "-DC5_EYE1=1"]
P1_TEXT = ("BW LEVER", "FX LOOKS", "HALF PRESS ZOOM", "EYE DETECTION")
ROW_BIT = (0, 1, 2, 5)
N_ROWS, N_SW, ROW_FOC = 7, 4, 4
GONE = (b"ZOOM TO EYE", b"CAF TO EYE", b"PENTAX EYE DETECT", b"EYE FRAME")
P2_TEXT = EN.P2_TEXT_EN + (("REVIEW ZOOM AF: ON", "REVIEW ZOOM AF: OFF"), ("M LENS APERTURE: ON", "M LENS APERTURE: OFF"))
HC5_SITES = (0x024A2308, 0x024A4768, 0x024A6BE4, 0x024A8DCC)

# Hook-Stellen in der Firmware: Name -> (Adresse, Originalbytes 1.12, Ziel, Art) - Art 'bl', 'b' oder 'w' (Datenwort)
SITES = {
    "HSNAP": (0x026396A4, bytes.fromhex("deddffeb"), RVZ_ADDR + 0x0, "bl"),
    "HRVZ": (0x023338A0, bytes.fromhex("0400a0e3"), RVZ_ADDR + 0x4, "bl"),
    "HPZE": (0x0288EDEC, bytes.fromhex("64f6ffeb"), RVZP_ADDR + 0x0, "bl"),
    "HPZN": (0x0288BEE4, bytes.fromhex("6605f9eb"), RVZP_ADDR + 0x4, "bl"),
    "HMNB": (0x02A76F18, struct.pack("<I", 0x027BE8CC), RVZP_ADDR + 0x8, "w"),
    "HMNT": (0x02A76F1C, struct.pack("<I", 0x027C15BC), RVZP_ADDR + 0xC, "w"),
    "LYVB8": (0x02A5A8FC, struct.pack("<I", 0x0231857C), LF_ADDR + 0x0, "w"),
    "LYVB0": (0x02A5A8F4, struct.pack("<I", 0x0231834C), LF_ADDR + 0x4, "w"),
}
# Ueberlagerungen von Woertern der 2.76-Basis: Name -> (Adresse, Basis-Patch, neu); orig = Bytes der Basis
OVER = {
    "HLYFD": (FDTAB, "FD3CL", "b", LF_ADDR + 0x10),
    "HEOSL": (0x02311154, "GHEOS", "b", LF_ADDR + 0x14),
    "HEYEG": (0x02663DF0, "HEYED", "b", LF_ADDR + 0x18),
    "GAFL1": (0x027522AC, "GAFL", "raw", bytes.fromhex("0110a0e3")),           # mov r1,#1 (wie AFL1 1.82)
    "GLUP5": (0x02AF1978, "C5G", "raw", bytes.fromhex("200010e3")),            # tst r0,#0x20 (statt #8)
    "GCAF5": (0x02AF19A4, "C5G", "raw", bytes.fromhex("200010e3")),            # tst r0,#0x20 (statt #0x10)
}
# C5G-Stubs Lupe/CAF: (Name, Stub, tst-Adresse, altes Bit, Cave, Original-Ziel)
GTST = [("GLUP5", 0x02AF196C, 0x02AF1978, 0x08, 0x02AA0600, 0x02316C34),
        ("GCAF5", 0x02AF1998, 0x02AF19A4, 0x10, 0x02AA0420, 0x028330EC)]

REPL = {"C5C9": "C5CC", "C5DAT6": "C5DAT9", **{f"HC5J{n}": f"HC5G{n}" for n in "1234"}, "MLVQ": "MLVT"}
NEW = ("RVZ3", "HSNAP", "HRVZ", "RVZP4", "HPZE", "HPZN", "HMNB", "HMNT", "LYESP", "LYVB8", "LYVB0", "HLYFD", "HEOSL",
       "HEYEG", "GAFL1", "GLUP5", "GCAF5")
OWN = ("LYESP", "HLYFD", "GLUP5", "GCAF5", "C5CC", "C5DAT9", "HC5G1", "HC5G2", "HC5G3", "HC5G4", "MLVT")
VERSION = (287, "oeffentliche Fassung: 2.76 + Augenerkennung mit schnellem Rahmen (OSD-Ebene 1) und einem Schalter "
                "EYE DETECTION + Rueckschau-/PLAY-Zoom auf die Fokusstelle; ohne Mess-/Diagnoseteile")
DESC = {
    "LYESP": ("C-Blob 2.87 (zig, tools/mod/mod_eyesw.c -DEYS_FD_DIRECT): Augenerkennung + Gesichts-/Augenrahmen auf OSD-Ebene "
              "1 im FDS (wie 2.85/2.86), Schalter C5 'EYE DETECTION' (0x151 Bit 5); fd_stub -> fd3_pre (FD3CL-Tabelle +0); "
              "Sprungtabelle +0 per, +4 deact, +0x10 fd, +0x14 heos, +0x18 eye; Zustand 0x40408100 'EYS1'"),
    "HLYFD": "FD3CL-Sprungtabelle +0 (0x02AAD000): 'b fd3_pre' -> 'b LYESP+0x10' (fd_stub: lyf_fd(ctx), Register/Flags zurueck, b fd3_pre)",
    "GLUP5": ("C5G-Stub GHLUP 0x02AF1978: 'tst r0,#8' -> 'tst r0,#0x20' (Lupe aufs Auge nur nach EYE DETECTION = Bit 5; "
              "Bit 3 wirkungslos)"),
    "GCAF5": ("C5G-Stub GHCAF 0x02AF19A4: 'tst r0,#0x10' -> 'tst r0,#0x20' (CAF aufs Auge nur nach EYE DETECTION = Bit 5; "
              "Bit 4 wirkungslos)"),
    "C5CC": ("C-Blob 2.87 (zig, tools/c5/c5_menu3.c -DC5_LENS -DC5_PAGE2 -DC5_EN -DC5_MLENS -DC5_RVZ -DC5_EYESW -DC5_EYE1): "
             "Seite 1 = BW LEVER, FX LOOKS, HALF PRESS ZOOM, EYE DETECTION (Bit 5) + Objektivzeile, Zeilen 6/7 leer; Seite 2 "
             "wie 2.86 (Zeile 6 REVIEW ZOOM AF, Zeile 7 M LENS APERTURE); Einsprungadressen verschoben -> C5DAT9/HC5G1..4/MLVT"),
    "C5DAT9": "Daten Menueseite C5 (2.87): vtable-Kopie mit c5_build/c5_focus/c5_event aus C5CC",
    "MLVT": ("C-Blob 2.87 (zig, tools/mod/mod_lvmeter.c -DMOD_SW -DMOD_EN): wie MLVQ, 'b fw_lvf_stub' auf lvf_stub in C5CC "
             "(einziges geaendertes Wort)"),
}


# ===========================================================================
# Bau
# ===========================================================================
def ld_syms(ld):
    return {m.group(1): int(m.group(2), 16)
            for m in re.finditer(r"^(\w+)\s*=\s*(0x[0-9A-Fa-f]+);", (MOD_DIR / ld).read_text(), re.M)}


def build_c5():
    with CP._Flags(FLAGS_C5):
        return LN.build(lens=True)


def build_mlv(lvf_stub):
    ld = (MOD_DIR / "mod_lvsw.ld").read_text()
    old = "fw_lvf_stub  = 0x02AF10AC;"
    assert ld.count(old) == 1
    return P6.cc("mod_lvmeter.c", "mod_lvsw_ml.ld", "lvd_entry", MLV_ADDR, ("-DMOD_SW=1", "-DMOD_EN=1"),
                 ld_text=ld.replace(old, f"fw_lvf_stub  = 0x{lvf_stub:08X};"))


def build_blobs():
    """-> {Name: (code, sym)}: die 2.76-Blobs (P6) und die neuen"""
    out = P6.build_blobs()
    out["C5CC"] = build_c5()
    out["MLVT"] = build_mlv(out["C5CC"][1]["lvf_stub"])
    out["LYESP"] = P6.cc("mod_eyesw.c", "mod_eyesw.ld", "lyf_entry", LF_ADDR, ("-DEYS_FD_DIRECT=1",))
    out["RVZ3"] = P6.cc("mod_rvz.c", "mod_rvz.ld", "rvz_entry", RVZ_ADDR, ("-DRVZ_WRITE=2",))
    out["RVZP4"] = P6.cc("mod_rvzc.c", "mod_rvzc.ld", "rvzp_entry", RVZP_ADDR)
    for k, a, slot in (("LYESP", LF_ADDR, LF_SLOT), ("RVZ3", RVZ_ADDR, RVZ_SLOT), ("RVZP4", RVZP_ADDR, RVZ_SLOT),
                       ("C5CC", Cc.C5C_ADDR, C5_END - Cc.C5C_ADDR)):
        assert len(out[k][0]) <= slot, (k, len(out[k][0]))
    return out


def b_insn(at, to, link=False):
    return P6.b_insn(at, to, link)


def versions():
    n, d = VERSION
    mj, mn = divmod(n, 100)
    asc = f"{mj}.{mn:02d}".encode()
    return {f"VN{n}A": (0x0200011C, b"\x0c\x01", bytes([mn, mj]), f"Binaeres Versionsfeld KopieA: {asc.decode()} ({d})"),
            f"VN{n}B": (0x0202001C, b"\x0c\x01", bytes([mn, mj]), f"Binaeres Versionsfeld KopieB: {asc.decode()}"),
            f"V{n}A": (0x02000164, b"1.12", asc, f"ASCII KopieA: Menue 'Ver:{asc.decode()}'"),
            f"V{n}B": (0x02020064, b"1.12", asc, f"ASCII KopieB: {asc.decode()}")}


def entries(blobs):
    """Eintraege, die nur 2.87 hat (LYESP, HLYFD, GLUP5/GCAF5, C5-Teil, Versionen); die uebrigen 2.87-Eintraege sind
    bytegleich aus 2.83..2.86 uebernommen und werden in selftest_entries gegen den Neubau geprueft"""
    x = expected(blobs)
    e = {k: x[k] + (DESC[k],) for k in OWN if not k.startswith("HC5G")}
    for (name, gid, hook), n in zip(Cc.CPAGES, "1234"):
        e[f"HC5G{n}"] = x[f"HC5G{n}"] + (f"Aufbau {name} (Gruppe {gid:#x}): wie HC5J{n}, Ziel c5_tab5 aus C5CC",)
    e.update(versions())
    return e


def expected(blobs):
    """alle 2.87-spezifischen Eintraege (Adresse, Original, neu) aus dem Neubau"""
    from apply_patch import PATCHES
    x = {}
    for k, a in (("LYESP", LF_ADDR), ("RVZ3", RVZ_ADDR), ("RVZP4", RVZP_ADDR), ("C5CC", Cc.C5C_ADDR), ("MLVT", MLV_ADDR)):
        x[k] = (a, b"\xff" * len(blobs[k][0]), blobs[k][0])
    c5sym = blobs["C5CC"][1]
    x["C5DAT9"] = (PATCHES["C5DAT5"][0], PATCHES["C5DAT5"][1], Cc.B.data_blob(c5sym))
    for (name, gid, hook), n in zip(Cc.CPAGES, "1234"):
        x[f"HC5G{n}"] = (hook, PATCHES[f"HC5K{n}"][1], C5.bl_insn(hook, c5sym["c5_tab5"]))
    for k, (at, orig, to, kind) in SITES.items():
        x[k] = (at, orig, struct.pack("<I", to) if kind == "w" else b_insn(at, to, kind == "bl"))
    for k, (at, base, kind, new) in OVER.items():
        ba, _, bn, _ = PATCHES[base]
        orig = bn[at - ba:at - ba + 4]
        x[k] = (at, orig, b_insn(at, new) if kind == "b" else new)
    for k, v in versions().items():
        x[k] = v[:3]
    return x


def patch_list():
    """Patchliste 2.87 = 2.76 mit REPL, Version 2.87, + NEW (Ueberlagerungen hinter ihren Basis-Patches)"""
    import build_all
    base = build_all.STAGES["276"][2].replace(build_all.ver(276), build_all.ver(287)).split(",")
    return [REPL.get(k, k) for k in base] + list(NEW)


def image287(x):
    """s276 -> 2.87 (ohne Ausgleichswort)"""
    from apply_patch import PATCHES
    assert S276_PATH.exists(), "build/fwdc230b_dec_s276.bin fehlt: python3 tools/build_all.py --only 276"
    d = bytearray(S276_PATH.read_bytes())
    for old in REPL:
        a, o, n, _ = PATCHES[old]
        assert bytes(d[a - ROM:a - ROM + len(n)]) == n, f"s276: {old} fehlt"
        d[a - ROM:a - ROM + len(n)] = o
    for k in tuple(REPL.values()) + NEW:
        a, o, n = x[k]
        assert bytes(d[a - ROM:a - ROM + len(o)]) == o, f"s276: {k} belegt"
        d[a - ROM:a - ROM + len(n)] = n
    for k in ("VN287A", "VN287B", "V287A", "V287B"):
        a, o, n = x[k]
        assert bytes(d[a - ROM:a - ROM + len(n)]) in (bytes([76, 2]), b"2.76"), f"s276: {k}"
        d[a - ROM:a - ROM + len(n)] = n
    return bytes(d)


# ===========================================================================
# Selbsttests: Eintraege, Firmware-Fakten, Audit, RAM
# ===========================================================================
def u32(img, a):
    return struct.unpack_from("<I", img, a - ROM)[0]


def btarget(w, at):
    if (w >> 25) & 7 == 5 and w >> 28 != 0xF:
        return at + 8 + ((((w & 0xFFFFFF) ^ 0x800000) - 0x800000) << 2)
    return None


OVERLAY_OK = {("HLYFD", "FD3CL"), ("HEOSL", "GHEOS"), ("HEYEG", "HEYED"), ("GAFL1", "GAFL"), ("GLUP5", "C5G"),
              ("GCAF5", "C5G")}


def selftest_entries(blobs, plist):
    """alle 2.87-Eintraege aus apply_patch == Neubau; Patches disjunkt ausser den gewollten Ueberlagerungen (Ueberlagerer
    in der Liste hinter dem Basis-Patch)"""
    from apply_patch import PATCHES, check_groups
    x = expected(blobs)
    bad = [k for k, v in x.items() if k not in PATCHES or tuple(PATCHES[k][:3]) != v]
    assert not bad, f"apply_patch weicht vom Neubau ab: {bad}"
    x6 = P6.expected(blobs)
    bad = [k for k, v in x6.items() if k in plist and tuple(PATCHES[k][:3]) != v]
    assert not bad, f"2.76-Eintraege weichen vom Neubau ab: {bad}"
    err = check_groups(plist)
    assert not err, err
    assert len(plist) == len(set(plist))
    rng = sorted((PATCHES[k][0], PATCHES[k][0] + len(PATCHES[k][2]), k) for k in plist)
    over = 0
    for i, (a0, e0, k0) in enumerate(rng):
        for a1, e1, k1 in rng[i + 1:]:
            if a1 >= e0:
                break
            if k0.startswith("V") and k1.startswith("V"):
                continue
            pair = (k1, k0) if (k1, k0) in OVERLAY_OK else (k0, k1)
            assert pair in OVERLAY_OK, f"Ueberlappung {k0}/{k1}"
            assert plist.index(pair[0]) > plist.index(pair[1]), f"{pair[0]} muss nach {pair[1]} kommen"
            over += 1
    assert over == len(OVERLAY_OK), over
    return f"Eintraege: {len(x)} 2.87-Eintraege + {len([k for k in x6 if k in plist])} 2.76-Eintraege == Neubau, " \
           f"check_groups ok, {len(plist)} Patches disjunkt ausser {over} gewollten Ueberlagerungen"


def selftest_fw(dec, s276, img, blobs):
    from apply_patch import PATCHES
    out = []
    for k, (at, orig, _t, _k) in SITES.items():
        assert dec[at - ROM:at - ROM + 4] == orig and s276[at - ROM:at - ROM + 4] == orig, f"{k}: Originalbytes"
    # vtable-Worte: einzige Verweise auf die LV-Screen-Methoden (Dispatcher nur fuer den aktuellen Screen)
    for k in ("LYVB8", "LYVB0"):
        at, orig = SITES[k][:2]
        hits = [ROM + o for o in range(0, len(dec) - 3, 4) if dec[o:o + 4] == orig]
        assert hits == [at], (k, [hex(h) for h in hits])
    # Ueberlagerungen: Basis im 2.76-Image vorhanden, Bytes wie erwartet
    for k, (at, base, kind, new) in OVER.items():
        assert s276[at - ROM:at - ROM + 4] == PATCHES[k][1], f"{k}: Basis {base} im 2.76-Image"
    assert btarget(u32(s276, FDTAB), FDTAB) == FD3_PRE, "FD3CL-Tabelle +0 != b fd3_pre"
    assert btarget(u32(s276, 0x02311154), 0x02311154) == GHEOS and btarget(u32(s276, 0x02663DF0), 0x02663DF0) == CAVE4E
    assert u32(dec, 0x02663DF0) == 0xEA0000A4 and btarget(u32(dec, 0x02663DF0), 0x02663DF0) == EYE_RET
    # FD3CL-Tabelle +0 wird im 2.76-Image nur aus CAVE4E angesprungen (fd_stub nur je FD-Ergebnis mit Hauptgesicht)
    srcs = [ROM + o for o in range(0, len(s276) - 3, 4) if btarget(struct.unpack_from("<I", s276, o)[0], ROM + o) == FDTAB]
    c4 = PATCHES["CAVE4E"]
    assert srcs and all(c4[0] <= s < c4[0] + len(c4[2]) for s in srcs), [hex(s) for s in srcs]
    # einziger Sprung nach CAVE4E ist HEYED (0x02663DF0)
    srcs = [ROM + o for o in range(0, len(s276) - 3, 4) if btarget(struct.unpack_from("<I", s276, o)[0], ROM + o) == CAVE4E]
    assert srcs == [0x02663DF0], [hex(s) for s in srcs]
    # Slots in 1.12 und 2.76 frei
    for k, a, slot in (("LYESP", LF_ADDR, LF_SLOT), ("RVZ3", RVZ_ADDR, RVZ_SLOT), ("RVZP4", RVZP_ADDR, RVZ_SLOT)):
        assert set(dec[a - ROM:a - ROM + slot]) == {0xFF} and set(s276[a - ROM:a - ROM + slot]) == {0xFF}, k
    # C5G-Stubs: Form wie c5_gates.py, nur das tst-Immediate geaendert
    from capstone import Cs, CS_ARCH_ARM, CS_MODE_ARM
    md = Cs(CS_ARCH_ARM, CS_MODE_ARM)
    for name, stub, at, bit, cave, orig in GTST:
        for im, b in ((s276, bit), (img, SW_OFF)):
            txt = [f"{i.mnemonic} {i.op_str}" for i in md.disasm(im[stub - ROM:stub - ROM + 0x30], stub)]
            assert txt[:9] == ["push {r0, r1, lr}", "mrs r1, apsr", f"bl #{C5BITS:#x}", f"tst r0, #{b if b < 10 else hex(b)}",
                               f"bne #{stub + 0x20:#x}", "msr apsr_nzcvq, r1", "pop {r0, r1, lr}", f"b #{cave:#x}",
                               "msr apsr_nzcvq, r1"] and txt[10] == f"b #{orig:#x}", (name, txt)
    # LYESP: fd_stub endet mit 'b fd3_pre'; kein Sprung in die Slots 0x02B50000..0x02B55FFF (in 2.87 nicht belegt)
    code, sym = blobs["LYESP"]
    fd = sym["fd_stub"]
    w = [struct.unpack_from("<I", code, fd - LF_ADDR + 4 * i)[0] for i in range(10)]
    tails = [i for i, x in enumerate(w) if btarget(x, fd + 4 * i) == FD3_PRE]
    assert len(tails) == 1, [hex(x) for x in w]
    assert code[8:16] == struct.pack("<II", 0x31535945, 1)
    for i in range(0, len(code) - 3, 4):
        t = btarget(struct.unpack_from("<I", code, i)[0], LF_ADDR + i)
        assert t is None or not 0x02B50000 <= t < 0x02B56000, hex(LF_ADDR + i)
    out.append(f"Firmware: {len(SITES)} Hook-Stellen original (1.12 = 2.76), vtable-Worte einzige Verweise, "
               f"{len(OVER)} Ueberlagerungen auf 2.76-Basis, FD3CL+0 = b fd3_pre nur aus CAVE4E, CAVE4E nur aus "
               f"0x02663DF0, 3 Slots frei, GHLUP/GHCAF-Form, LYESP fd_stub -> fd3_pre (1 Sprung)")
    return "\n".join(out)


def _audit(name, code, sym, base, end_sym, allowed_ext):
    from capstone import Cs, CS_ARCH_ARM, CS_MODE_ARM
    md = Cs(CS_ARCH_ARM, CS_MODE_ARM)
    cend = sym[end_sym]
    ext, a, n = set(), base, 0
    bad = ("udiv", "sdiv", "svc", "ldrex", "strex", "cps", "cpsid", "cpsie", "bkpt", "smc", "wfi", "wfe", "blx",
           "ldc", "stc", "mcr", "mcrr", "mrrc", "swp", "swpb", "setend")
    for i in md.disasm(code[:cend - base], base):
        a = i.address + i.size
        n += 1
        m, op = i.mnemonic, i.op_str
        assert not (m in bad or m.startswith("v")), f"{name}: verboten {i.address:#x} {m}"
        if m == "msr":
            assert op == "apsr_nzcvq, r1", (name, hex(i.address), op)
        if m == "mrc":
            raise AssertionError(f"{name}: mrc {i.address:#x}")
        if m in ("b", "bl") or (m.startswith("b") and len(m) <= 4 and op.startswith("#")):
            t = int(op[1:], 16)
            if not base <= t < cend:
                ext.add(t)
    assert a == cend, f"{name}: Disassembly bricht ab bei {a:#x}"
    assert ext <= set(allowed_ext), (name, [hex(x) for x in sorted(ext - set(allowed_ext))])
    return n, ext


def selftest_audit(blobs):
    out = []
    ly_ext = set(ld_syms("mod_eyesw.ld").values())
    for k, ld, base, end in (("LYESP", None, LF_ADDR, "__lyf_code_end"), ("RVZ3", "mod_rvz.ld", RVZ_ADDR, "__rvz_code_end"),
                             ("RVZP4", "mod_rvzc.ld", RVZP_ADDR, "__rvzp_code_end")):
        code, sym = blobs[k]
        allowed = ly_ext if ld is None else set(ld_syms(ld).values())
        n, ext = _audit(k, code, sym, base, end, allowed)
        if k == "LYESP":
            assert FD3_PRE in ext
        out.append(f"{k} {n} Befehle, extern {len(ext)}")
    # RAM-Konstanten 0x40400000..0x4040FFFF je Blob: nur eigener Satz (+ MOD2-Anker fuer den Boot-Fingerabdruck)
    rng = {"LYESP": [(LF_BASE, LF_BASE + LF_SIZE)], "RVZ3": [(RVZ_REC, RVZ_REC_END)],
           "RVZP4": [(RVZP_REC, RVZP_END), (RVZC_HDR, RVZC_END)]}
    for k, rs in rng.items():
        ws = {w for w in P6.blob_consts(blobs[k][0]) if 0x40400000 <= w < 0x40410000}
        stray = [hex(w) for w in ws if w != MOD2_ANCHOR and not any(lo <= w <= hi for lo, hi in rs)]
        assert not stray, (k, stray)
        out.append(f"{k} RAM {sorted(hex(w) for w in ws)}")
    # Saetze untereinander und gegen die 2.76-Belegung disjunkt
    used = [("EYS1", LF_BASE, LF_BASE + LF_SIZE), ("RVZ", RVZ_REC, RVZ_REC_END), ("RVZP", RVZP_REC, RVZP_END),
            ("RVZC", RVZC_HDR, RVZC_END), ("SLAPP", P6.SLAP_REC, P6.SLAP_REC + P6.SLAP_REC_SIZE),
            ("FDSO", P6.ANC, P6.ANC + P6.ANC_SIZE), ("MOD2", MOD2_ANCHOR, MOD2_ANCHOR + 28), ("Merker", P6.MARK, P6.MARK + 1)]
    for i, (n0, a0, e0) in enumerate(used):
        for n1, a1, e1 in used[i + 1:]:
            assert e0 <= a1 or e1 <= a0, f"RAM {n0}/{n1}"
    for n0, a0, e0 in used[:6]:
        assert P6.GAP_LO <= a0 and e0 <= P6.GAP_HI, n0
    return "Audit: " + "; ".join(out) + "; RAM-Saetze disjunkt (EYS1/RVZ/RVZP/RVZC/SLAPP/FDSO/MOD2/Merker), alle in der NOINIT-Luecke"


def selftest_gap(dec, img):
    """keine pc-Literale/movw-movt auf die neuen Saetze im Boot-/A9-Code (1.12) und in den Blobs der 2.76-Basis"""
    g = P6.gap_refs(dec)
    assert g == [(0x029701A8, 0x40400000)], [(hex(a), hex(v)) for a, v in g[:5]]
    return "NOINIT-Luecke: einziger Firmware-Treffer Float 3.0 (wie 2.76)"


def selftest_c5_static(blobs):
    from apply_patch import PATCHES
    code, sym = blobs["C5CC"]
    for t in P1_TEXT:
        for suf in (": ON", ": OFF"):
            s = t + suf
            assert code.count(s.encode() + b"\0") == 1, s
    for g in GONE + tuple(EN.GERMAN):
        assert g not in code, g
    for on, off in P2_TEXT:
        assert on.encode() + b"\0" in code and off.encode() + b"\0" in code, on
    # MLVT == MLVQ bis auf das eine Wort 'b lvf_stub'
    lvq, lvt = blobs["MLVQ"][0], blobs["MLVT"][0]
    osym = blobs["C5C9"][1]
    assert len(lvq) == len(lvt)
    d = [i for i in range(0, len(lvq), 4) if lvq[i:i + 4] != lvt[i:i + 4]]
    assert len(d) == 1 and btarget(struct.unpack_from("<I", lvq, d[0])[0], MLV_ADDR + d[0]) == osym["lvf_stub"] \
        and btarget(struct.unpack_from("<I", lvt, d[0])[0], MLV_ADDR + d[0]) == sym["lvf_stub"], d
    assert sym["c5_build"] == Cc.C5C_ADDR and Cc.C5C_ADDR + len(code) <= C5_END
    return (f"C5 statisch: C5CC {len(code)} B, Texte Seite 1 {'/'.join(P1_TEXT)} (+ ON/OFF), ohne ZOOM/CAF TO EYE, "
            f"Seite 2 inkl. REVIEW ZOOM AF / M LENS APERTURE, englisch; MLVT == MLVQ ausser 1 Wort @0x{MLV_ADDR + d[0]:08X}")


# ===========================================================================
# C5-Emulator: Seite 1 mit 4 Schaltern + Objektivzeile, Seite 2 wie 2.86
# ===========================================================================
def _foc_text(idx):
    return "SR FOCAL: " + (f"{Cc.FOC_MM_ALL[idx]}MM" if idx < Cc.FOC_N else "-")


def labels(p2, val, idx):
    R = C5.RES_C5
    out = []
    for i in range(N_ROWS):
        out.append(("find", C5.PAGE, R + Cc.ROWT(i)))
        if p2 & CP.P2_PAGE:
            out.append(("text", P2_TEXT[i][(((p2 ^ CP.P2_INV) >> i) & 1) ^ 1]))
        elif i < N_SW:
            out.append(("text", f"{P1_TEXT[i]}: {'OFF' if (val >> ROW_BIT[i]) & 1 else 'ON'}"))
        elif i == ROW_FOC:
            out.append(("text", _foc_text(idx)))
        else:
            out.append(("text", " "))
    return out


def chain_finds():
    """p2_flip (C5_EYE1) sucht vor dem Beschriften Tab-Zeile, Objektivzeile, Zeile 5 und letzte Zeile"""
    R = C5.RES_C5
    return [("find", C5.PAGE, R + x) for x in (2, Cc.ROWC(ROW_FOC), Cc.ROWC(ROW_FOC + 1), Cc.ROWC(N_ROWS - 1))]


# --- Modell der Verweislisten (fw_link FUN_02707b80 / Auswahl FUN_02707fb8): Vektor +0x28 (begin [+0x2C], end [+0x30]),
#     Eintrag {Ziel, Richtung}; die Firmware nimmt je Richtung den ersten Eintrag
OBJ_LO, VEC_LO, ENT_LO = 0x50000000, 0x50080000, 0x500E0000
UP, DOWN = 0x1E, 0x1F


class LinkModel:
    def __init__(self):
        self.n_ent = 0

    def link(self, uc, frm, to, d):
        vec = VEC_LO + ((frm - OBJ_LO) // 0x100) * 0x80
        assert OBJ_LO <= frm < 0x50060000 and vec + 0x80 <= ENT_LO
        b, e = struct.unpack("<II", bytes(uc.mem_read(frm + 0x2C, 8)))
        if b == 0:
            b = e = vec
        assert e - b < 0x80
        ent = ENT_LO + 8 * self.n_ent
        self.n_ent += 1
        uc.mem_write(ent, struct.pack("<II", to, d))
        uc.mem_write(e, struct.pack("<I", ent))
        uc.mem_write(frm + 0x2C, struct.pack("<II", b, e + 4))

    @staticmethod
    def nav(uc, frm, d):
        b, e = struct.unpack("<II", bytes(uc.mem_read(frm + 0x2C, 8)))
        for p in range(b, e, 4):
            ent = struct.unpack("<I", bytes(uc.mem_read(p, 4)))[0]
            to, dd = struct.unpack("<II", bytes(uc.mem_read(ent, 8)))
            if dd == d:
                return to
        return None


def walk(uc, tab, d, n=12):
    out, w = [], tab
    for _ in range(n):
        w = LinkModel.nav(uc, w, d)
        out.append(w)
        if w == tab:
            break
    return out


def selftest_c5_chain(blobs):
    """N60: Fokuskette je Seite - Seite 1 nur Zeilen 0..4 (Objektivzeile <-> Tab-Zeile), Seite 2 alle 7 Zeilen; nach
    c5_build und nach jedem Seitenwechsel (p2_flip) im Modell der Firmware-Verweislisten"""
    from apply_patch import PATCHES
    code, sym = blobs["C5CC"]
    x = expected(blobs)
    pt = [(x["C5DAT9"][0], x["C5DAT9"][2]), (PATCHES["C5GRP3"][0], PATCHES["C5GRP3"][2]), (Cc.C5C_ADDR, code),
          (PATCHES["C5F"][0], PATCHES["C5F"][2])]
    R, PAGE = C5.RES_C5, C5.PAGE
    lo, hi = Cc.C5C_ADDR, C5_END
    raw = [C5.RAW_GET, C5.RAW_RD, C5.RAW_BANK, LN.RAW_GGET]
    rawev = [(C5.ORIG_EVENT, C5.ORIG_EVENT_END)] + raw
    n = 0
    rows_of = lambda page2: list(range(N_ROWS)) if page2 else list(range(ROW_FOC + 1))
    with _C5Ctx(blobs):
        # 1. c5_build auf Seite 1 / Seite 2
        for p2 in (0x00, CP.P2_PAGE, 0x1F, CP.P2_PAGE | 0x7F):
            log, lm = [], LinkModel()
            pre, ret = CP._mk(R + 2, 0, 0x20, p2, log)
            ret[C5.FW["link"]] = lambda r, sk, st, lm=lm: lm.link(st["uc"], r[0], r[1], r[2]) or 0
            st = C5.run(sym["c5_build"], lo, hi, pt, pre=pre, ret=ret, raw=raw)
            res = {c[4]: c[1] for c in st["calls"] if c[0] == C5.FW["widget"]}
            obj = {v: k for k, v in res.items()}
            tab = obj[R + 2]
            rows = [obj[R + Cc.ROWC(i)] for i in range(N_ROWS)]
            want = [rows[i] for i in rows_of(p2 & CP.P2_PAGE)]
            assert walk(st["uc"], tab, DOWN) == want + [tab], (hex(p2), [res.get(w) for w in walk(st["uc"], tab, DOWN)])
            assert walk(st["uc"], tab, UP) == want[::-1] + [tab], (hex(p2), [res.get(w) for w in walk(st["uc"], tab, UP)])
            assert lm.n_ent == 2 * (N_ROWS + 1), lm.n_ent                      # keine zusaetzlichen Eintraege
            n += 1
        # 2. Seitenwechsel (Rad vor/zurueck, Tab-Zeile links/rechts) mit vorbereiteter Kette der Ausgangsseite
        for p2 in (0x00, CP.P2_PAGE, CP.P2_PAGE | 0x15, 0x1F):
            for ev, fc in ((0x2C, R + 2), (0x2D, R + 2), (0x21, R + 2), (0x20, R + 2), (0x2C, R + Cc.ROWC(1))):
                page2 = bool(p2 & CP.P2_PAGE)
                fwd = ev in (0x2C, 0x21)
                if fwd == page2:
                    continue                                                  # kein Seitenwechsel
                log, lm = [], LinkModel()
                pre0, ret = CP._mk(fc, 0x3D, 0, p2, log)
                objs = {R + 2: 0x50040000, **{R + Cc.ROWC(i): 0x50040100 + 0x100 * i for i in range(N_ROWS)}}

                def pre(uc, st, pre0=pre0, lm=lm, objs=objs, page2=page2):
                    pre0(uc, st)
                    tab = objs[R + 2]
                    rows = [objs[R + Cc.ROWC(i)] for i in range(N_ROWS)]
                    for i in range(N_ROWS):                                   # Reihenfolge wie c5_build: erst HOCH
                        lm.link(uc, rows[i], rows[i - 1] if i else tab, UP)
                        lm.link(uc, rows[i], rows[i + 1] if i + 1 < N_ROWS else tab, DOWN)
                    lm.link(uc, tab, rows[-1], UP)
                    lm.link(uc, tab, rows[0], DOWN)
                    if not page2:                                             # Zustand nach c5_build auf Seite 1
                        for p in (rows[ROW_FOC], tab):
                            b, e = struct.unpack("<II", bytes(uc.mem_read(p + 0x2C, 8)))
                            for q in range(b, e, 4):
                                ent = struct.unpack("<I", bytes(uc.mem_read(q, 4)))[0]
                                d = struct.unpack("<I", bytes(uc.mem_read(ent + 4, 4)))[0]
                                if p == tab and d == UP:
                                    uc.mem_write(ent, struct.pack("<I", rows[ROW_FOC]))
                                if p != tab and d == DOWN:
                                    uc.mem_write(ent, struct.pack("<I", tab))
                find0 = ret[C5.FW["find"]]
                ret[C5.FW["find"]] = lambda r, sk, st, objs=objs, find0=find0: \
                    (log.append(("find", r[0], r[1])), objs[r[1]])[1] if r[1] in objs else find0(r, sk, st)
                st = C5.run(sym["c5_event"], lo, hi, pt, args=(PAGE, ev, 0x1234, 0x5678), pre=pre, ret=ret, raw=rawev)
                uc = st["uc"]
                np2 = p2 ^ CP.P2_PAGE
                assert uc.mem_read(C5.STORE + CP.P2_OFF, 1)[0] == np2, (hex(p2), ev)
                tab = objs[R + 2]
                rows = [objs[R + Cc.ROWC(i)] for i in range(N_ROWS)]
                want = [rows[i] for i in rows_of(np2 & CP.P2_PAGE)]
                assert walk(uc, tab, DOWN) == want + [tab] and walk(uc, tab, UP) == want[::-1] + [tab], (hex(p2), ev)
                assert lm.n_ent == 2 * (N_ROWS + 1)
                n += 1
    return f"C5-Fokuskette (N60): {n} Laeufe - nach c5_build und nach jedem Seitenwechsel Seite 1 nur Tab <-> Zeilen 0..4 " \
           f"(HOCH von der Tab-Zeile -> Objektivzeile, RUNTER von der Objektivzeile -> Tab-Zeile), Seite 2 alle 7 Zeilen; " \
           f"nur vorhandene Eintraege umgehaengt (kein neuer Eintrag)"


class _C5Ctx:
    def __init__(self, blobs):
        self.blobs = blobs

    def __enter__(self):
        self.saved = list(LN.MLCODE)
        with CP._Flags(["-DMOD_EN=1"]):
            LN.MLCODE[:] = list(LN.build_ml())
        self.lens = LN._LensC5().__enter__()
        return self

    def __exit__(self, *a):
        self.lens.__exit__(*a)
        LN.MLCODE[:] = self.saved


def selftest_c5_emu(blobs):
    from apply_patch import PATCHES
    code, sym = blobs["C5CC"]
    x = expected(blobs)
    pt = [(x["C5DAT9"][0], x["C5DAT9"][2]), (PATCHES["C5GRP3"][0], PATCHES["C5GRP3"][2]), (Cc.C5C_ADDR, code),
          (PATCHES["C5F"][0], PATCHES["C5F"][2])]
    R, PAGE, STORE = C5.RES_C5, C5.PAGE, C5.STORE
    lo, hi = Cc.C5C_ADDR, C5_END
    raw = [C5.RAW_GET, C5.RAW_RD, C5.RAW_BANK, LN.RAW_GGET]
    rawev = [(C5.ORIG_EVENT, C5.ORIG_EVENT_END)] + raw
    args = (0x1234, 0x5678)
    n = nb = ns = flips = 0
    with _C5Ctx(blobs):
        # c5_build: alle 256 Werte von 0x151 auf Seite 1, einige Seite-2-Zustaende
        for val in range(256):
            for p2 in ((0x00, 0x1F) if val % 37 == 0 else (0x00,)) + ((CP.P2_PAGE | (val & 0x7F),) if val % 16 == 0 else ()):
                log = []
                pre, ret = CP._mk(R + 2, 0, val, p2, log)
                C5.run(sym["c5_build"], lo, hi, pt, pre=pre, ret=ret, raw=raw)
                exp = labels(p2, val, 12) + ([("find", PAGE, R + Cc.R_FIVE), ("text", "6")] if p2 & CP.P2_PAGE else [])
                assert log == exp, (hex(val), hex(p2), log, exp)
                nb += 1
        # c5_event: Nicht-Zeilen-Ereignisse == FUN_024acc9c bzw. Seitenwechsel innerhalb C5
        for p2 in (0x00, CP.P2_PAGE, CP.P2_PAGE | 0x15, 0x1F, CP.P2_PAGE | 0x7F):
            for ev in range(0x41):
                for nxt in (0, 0x3D):
                    for fo_, fc in ((C5.RES_TEST + 2, R + 2), (C5.RES_TEST + 3, R + Cc.ROWC(0)),
                                    (C5.RES_TEST + 8, R + Cc.ROWC(6)), (C5.RES_TEST + 8, R + Cc.ROWC(ROW_FOC))):
                        tabrow = fc == R + 2
                        page2 = bool(p2 & CP.P2_PAGE)
                        if ev in (0x20, 0x21) and not tabrow:
                            continue
                        fwd = (ev == 0x21 and tabrow) or ev == 0x2C
                        back = (ev == 0x20 and tabrow) or ev == 0x2D
                        log = []
                        pre, ret = CP._mk(fc, nxt, 0, p2, log)
                        b = C5.run(sym["c5_event"], lo, hi, pt, args=(PAGE, ev) + args, pre=pre, ret=ret, raw=rawev)
                        if (fwd and not page2) or (back and page2):
                            calls = [c for c in b["calls"] if c[0] != C5.FW["dial_group"] and
                                     not LN.ML_ADDR <= c[0] < LN.ML_ADDR + LN.ML_SLOT]
                            assert calls == [], (hex(ev), hex(p2), calls)
                            np2 = p2 ^ CP.P2_PAGE
                            exp = [("put", STORE, CP.P2_ID, np2, 0)] + chain_finds() + labels(np2, 0, 12) + \
                                  [("find", PAGE, R + Cc.R_FIVE), ("text", "6" if np2 & CP.P2_PAGE else "5")]
                            assert log == exp, (hex(ev), hex(p2), log, exp)
                            flips += 1
                        else:
                            pre0, ret0 = CP._mk(fo_, nxt, 0, p2, [])
                            a = C5.run(C5.ORIG_EVENT, C5.ORIG_EVENT, C5.ORIG_EVENT_END, args=(PAGE, ev) + args, pre=pre0,
                                       ret=ret0)
                            assert C5.norm_event(a["calls"], 0x46) == C5.norm_event(b["calls"], C5.SCREEN), \
                                (hex(ev), hex(fc), hex(p2))
                            assert log == [], (hex(ev), hex(fc), hex(p2), log)
                        n += 1
            # Zeilen: rechts schaltet (Seite 1: Zeile 0..3 -> Bit 0,1,2,5 von 0x151; Seite 2: 0x2AD Bit i), links nichts
            # (ausser Objektivzeile Seite 1); leere Zeilen 5/6 auf Seite 1 ohne Wirkung; Altwerte in Bit 3/4 bleiben stehen
            for i in range(N_ROWS):
                for ev in (0x20, 0x21):
                    for val in (0, 0x2A, 0x18, 0xFF, 0x38):
                        log = []
                        pre, ret = CP._mk(R + Cc.ROWC(i), 0x3D, val, p2, log)
                        st = C5.run(sym["c5_event"], lo, hi, pt, args=(PAGE, ev) + args, pre=pre, ret=ret, raw=rawev)
                        uc = st["uc"]
                        calls = [c for c in st["calls"] if not LN.ML_ADDR <= c[0] < LN.ML_ADDR + LN.ML_SLOT]
                        assert calls == [], st["calls"]
                        if p2 & CP.P2_PAGE:
                            if ev == 0x21 and i < len(P2_TEXT):
                                np2 = p2 ^ (1 << i)
                                assert log == [("put", STORE, CP.P2_ID, np2, 0), ("find", PAGE, R + Cc.ROWT(i)),
                                               ("text", P2_TEXT[i][(((np2 ^ CP.P2_INV) >> i) & 1) ^ 1])], (i, hex(p2), log)
                                ns += 1
                            else:
                                assert log == [], (i, ev, hex(p2), log)
                            assert uc.mem_read(STORE + C5.SET_OFF, 1)[0] == val
                        else:
                            if i == ROW_FOC:
                                assert log and log[0][0] == "put" and log[0][2] == Cc.FOC_ID, log
                                assert uc.mem_read(STORE + C5.SET_OFF, 1)[0] == val
                            elif ev == 0x21 and i < N_SW:
                                nv = val ^ (1 << ROW_BIT[i])
                                assert log == [("put", STORE, C5.SET_ID, nv, 0), ("find", PAGE, R + Cc.ROWT(i)),
                                               ("text", f"{P1_TEXT[i]}: {'OFF' if (nv >> ROW_BIT[i]) & 1 else 'ON'}")], \
                                    (i, hex(val), log)
                                assert uc.mem_read(STORE + C5.SET_OFF, 1)[0] == nv
                                assert (nv ^ val) & 0x18 == 0                      # Bits 3/4 nie veraendert
                                ns += 1
                            else:
                                assert log == [], (i, ev, hex(val), log)
                                assert uc.mem_read(STORE + C5.SET_OFF, 1)[0] == val
                            assert uc.mem_read(STORE + CP.P2_OFF, 1)[0] == p2
                        n += 1
        # Store-Zeiger 0: kein Seitenwechsel, Navigation wie Original
        for ev in (0x21, 0x2C, 0x20, 0x2D):
            log = []
            pre, ret = CP._mk(R + 2, 0x3D, 0, 0, log)
            pre2 = lambda uc, st, pre=pre: (pre(uc, st), uc.mem_write(C5.CAMOBJ + 0xC, bytes(4)))
            b = C5.run(sym["c5_event"], lo, hi, pt, args=(PAGE, ev) + args, pre=pre2, ret=ret, raw=rawev)
            assert log == [] and any(c[0] == C5.FW["tab_next"] for c in b["calls"]), (hex(ev), b["calls"], log)
            n += 1
    # Objektivzeile (Zeile 4) mit echtem MLENS gegen das Modell von 2.04 (wie 2.46/2.85)
    saved = (LN.ROW_FOC, Cc.ROW_FOC)
    LN.ROW_FOC = Cc.ROW_FOC = ROW_FOC
    try:
        if not LN.MLCODE:
            with CP._Flags(["-DMOD_EN=1"]):
                LN.MLCODE.extend(LN.build_ml())
        lens = EN.selftest_lens(code, sym)
    finally:
        LN.ROW_FOC, Cc.ROW_FOC = saved
    return (f"C5-Emulator: c5_build {nb} Zustaende (Seite 1: 4 Schalter + Objektiv + 2 leere Zeilen, alle 256 Werte, "
            f"Bits 3/4/6/7 ohne Anzeige; Seite 2 unveraendert); c5_event {n} Faelle ({flips} Seitenwechsel, {ns} "
            f"Schalter, Zeile 3 -> Bit 5, Bits 3/4 nie veraendert, leere Zeilen ohne Wirkung, sonst aufrufgleich mit "
            f"FUN_024acc9c)\n" + lens.replace("C5C8", "C5CC").replace("(2.04, C5CC + MLENS2)", "(Objektivzeile 4)"))


# ===========================================================================
# Stub-Emulator (echtes 2.87-Image): C5G-Gates, eye_stub, fd_stub, heos_stub
# ===========================================================================
class SEmu:
    SP, LVS, STORE, CAM = 0x41000000, 0x48000000, 0x48200000, 0x48300000

    def __init__(self, img):
        from unicorn import Uc, UC_ARCH_ARM, UC_MODE_ARM, UC_HOOK_MEM_WRITE
        self.uc = Uc(UC_ARCH_ARM, UC_MODE_ARM)
        self.uc.mem_map(ROM, 0x01100000)
        self.uc.mem_write(ROM, img[:0x01100000])
        self.uc.mem_map(0x40000000, 0x01100000)
        self.uc.mem_map(0x48000000, 0x00400000)
        self.writes = []
        self.uc.hook_add(UC_HOOK_MEM_WRITE, lambda uc, acc, a, sz, v, ud: self.writes.append((a, sz)))
        self.w32(CAM_PTR + 0xC, self.STORE)            # C5G 'bits': Store = *(0x40483F7C + 0xC), Byte +0x6ED

    def w32(self, a, v):
        self.uc.mem_write(a, struct.pack("<I", v & M32))

    def r32(self, a):
        return struct.unpack("<I", self.uc.mem_read(a, 4))[0]

    def setting(self, v):
        """v = Byte 0x151 Bank 0, None = kein Kamera-Singleton"""
        self.w32(CAM_GUARD, 0 if v is None else 1)
        self.uc.mem_write(self.STORE + 0x6ED, bytes([v or 0]))

    def run(self, entry, stops, rnd, fix=None):
        import unicorn.arm_const as A
        regs = {f"r{i}": rnd.getrandbits(32) for i in range(0, 13)}
        regs["lr"] = rnd.getrandbits(30) << 2 | 0x40000000
        regs.update(fix or {})
        for k, v in regs.items():
            self.uc.reg_write(getattr(A, f"UC_ARM_REG_{k.upper()}"), v)
        self.uc.reg_write(A.UC_ARM_REG_SP, self.SP)
        fl = rnd.getrandbits(5) << 27
        self.uc.reg_write(A.UC_ARM_REG_CPSR, 0x13 | fl)
        self.writes = []
        self.stops = set(stops)
        from unicorn import UC_HOOK_CODE
        h = self.uc.hook_add(UC_HOOK_CODE, self._code)
        try:
            self.uc.emu_start(entry, 0xFFFFFFF0, count=2_000_000)
        finally:
            self.uc.hook_del(h)
        got = {k: self.uc.reg_read(getattr(A, f"UC_ARM_REG_{k.upper()}")) for k in regs}
        got["sp"] = self.uc.reg_read(A.UC_ARM_REG_SP)
        got["flags"] = self.uc.reg_read(A.UC_ARM_REG_CPSR) & 0xF8000000
        before = dict(regs, sp=self.SP, flags=fl)
        return self.uc.reg_read(A.UC_ARM_REG_PC), got, before

    def _code(self, uc, a, size, _):
        if a in self.stops:
            uc.emu_stop()

    def nonstack(self):
        return [(hex(a), s) for a, s in self.writes if not self.SP - 0x400 <= a < self.SP]


def selftest_stubs(img):
    rnd = random.Random(287)
    em = SEmu(img)
    n = 0
    # 1. GHLUP/GHCAF: Cave (Auge) nur bei Bit 5 frei, Bits 3/4 (Altwerte) egal; Register/Flags/sp unveraendert
    for name, stub, at, bit, cave, orig in GTST:
        for v in list(range(256)) + [None]:
            em.setting(v)
            pc, got, before = em.run(stub, (cave, orig), rnd)
            want = cave if v is None or not v & SW_OFF else orig
            assert pc == want and got == before, (name, v, hex(pc))
            assert not em.nonstack(), em.nonstack()
            n += 1
    # 2. eye_stub (0x02663DF0 -> LYESP+0x18): AN -> CAVE4E, AUS -> Original 0x02664088 mit Augenpunkt 0/0
    for v in list(range(0, 256, 3)) + [0x20, 0x18, None]:
        em.setting(v)
        em.uc.mem_write(em.LVS + 0x835A, b"\x11\x22\x33\x44")
        em.uc.mem_write(LF_BASE, bytes(LF_SIZE))
        pc, got, before = em.run(0x02663DF0, (CAVE4E, EYE_RET), rnd, {"r7": em.LVS})
        off = v is not None and v & SW_OFF
        assert pc == (EYE_RET if off else CAVE4E) and got == before, (v, hex(pc))
        pt = bytes(em.uc.mem_read(em.LVS + 0x835A, 4))
        assert pt == (bytes(4) if off else b"\x11\x22\x33\x44"), (v, pt)
        ws = em.nonstack()
        assert sorted(ws) == (sorted([(hex(em.LVS + 0x835C), 2), (hex(em.LVS + 0x835A), 2)]) if off else []), (v, ws)
        n += 1
    # 3. fd_stub (FD3CL-Tabelle +0 -> LYESP+0x10): ohne Zustand/aktive Ebene nur lesen, dann fd3_pre mit allen Registern
    #    und Flags unveraendert (= Weg der FD3CL-Tabelle wie 2.76)
    for k in range(64):
        em.setting(rnd.choice((0, 0x20, None)))
        st = bytes(LF_SIZE) if k % 2 else bytes(rnd.getrandbits(8) for _ in range(LF_SIZE))
        em.uc.mem_write(LF_BASE, st)
        pc, got, before = em.run(FDTAB, (FD3_PRE,), rnd, {"r0": 0x48100000})
        assert pc == FD3_PRE and got == before, (k, hex(pc))
        assert not em.nonstack(), em.nonstack()
        n += 1
    # 4. heos_stub (0x02311154 -> LYESP+0x14): ohne Zustand -> GHEOS-Stub mit unveraenderten Registern/Flags; GHEOS dann
    #    Bit 5 -> Original 0x02311158 (Serienrahmen), sonst CAVE9B
    for v in (0, 0x20, 0x18, 0x38, None):
        em.setting(v)
        em.uc.mem_write(LF_BASE, bytes(LF_SIZE))
        pc, got, before = em.run(0x02311154, (GHEOS,), rnd)
        assert pc == GHEOS and got == before, (v, hex(pc))
        em.w32(em.SP + 0xC30, 0x12345678)
        pc, got, before = em.run(GHEOS, (HEOS_RET, CAVE9B), rnd)
        assert pc == (HEOS_RET if v is not None and v & SW_OFF else CAVE9B), (v, hex(pc))
        n += 1
    return (f"Stub-Emulator (2.87-Image): {n} Laeufe - GHLUP/GHCAF fuer alle 256 Werte + ohne Singleton (Auge nur bei "
            f"Bit 5 frei, Bits 3/4 egal), eye_stub AN/AUS (Augenpunkt 0/0 bei AUS), fd_stub ohne Zustand -> fd3_pre mit "
            f"unveraenderten Registern/Flags/sp, heos_stub -> GHEOS -> Original/CAVE9B; Schreibzugriffe nur Stapel/Augenpunkt")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--entries", action="store_true")
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--quick", action="store_true")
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
    s276 = S276_PATH.read_bytes()
    plist = patch_list()
    x = expected(blobs)
    img = image287(x)
    if S287_PATH.exists():
        bd = S287_PATH.read_bytes()
        diff = [i for i in range(0, 0x01000000, 4) if bd[i:i + 4] != img[i:i + 4]]
        assert [ROM + i for i in diff] in ([], [0x020001F0]), [hex(ROM + i) for i in diff[:8]]
        print("Image: s276 + 2.87-Eintraege == build/fwdc230b_dec_s287.bin (ausser Ausgleichswort 0x020001F0)")
    print(selftest_entries(blobs, plist))
    print(selftest_fw(dec, s276, img, blobs))
    print(selftest_gap(dec, img))
    print(selftest_audit(blobs))
    print(selftest_c5_static(blobs))
    print(selftest_stubs(img))
    print(P6.selftest_fdso(img, blobs).replace("FDSO-Emulator", "FDSO-Emulator (2.87-Image)"))
    if not a.quick:
        print(selftest_c5_emu(blobs))
    print(selftest_c5_chain(blobs))
    print("Selbsttests 2.87 OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
