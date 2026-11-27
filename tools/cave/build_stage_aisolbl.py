#!/usr/bin/env python3
"""
build_stage_aisolbl.py — Stufe 2.06 AUTO-ISO-Dialog zeigt die wirksame Zeit (Basis 2.04, Rueckweg 2.07).
Notiz: notes/stage_aisolbl.md, Grundlage notes/feas_aiso_label.md. Quelle tools/mod/mod_aisolbl.c + .ld, Parser
tools/mod/mod_aiso_rule.h (gemeinsam mit MAISO 2.02). Image 2.06 = s204 + MALBL + HALBL + Version.

  MALBL  C-Blob 0x02AF6800 (Slot 0x800): nach dem Original-Label-Setzer FUN_024ed518 eigener Text "1/Ns" in den
         reservierten Teil des MODC2-Blocks (+0x60..+0x7F), wenn die Regel der fokussierten Stellung nicht FW ist.
  HALBL  0x023C2F50 (FUN_023c2ef0, Fokus-ein Statusbild-Unterdialog 0x131b): bl 0x024ed518 -> bl MALBL.

  PYTHONPATH=build/pytools:build/pylib python3 tools/cave/build_stage_aisolbl.py [--quick|--entries|--check]
"""
import argparse, math, random, re, struct, sys, tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT / "tools/cave"))
sys.path.insert(0, str(ROOT / "tools"))
import build_stage12 as s12                     # noqa: E402
import build_stage_eye2 as e2                   # noqa: E402
import build_stage_hpdiag as H                  # noqa: E402
import build_stage_c5 as C5                     # noqa: E402
import build_stage_aiso as AI                   # noqa: E402

ROM = 0x02000000
DEC = (ROOT / "build/fwdc230b_dec.bin").read_bytes()
MOD_DIR = ROOT / "tools/mod"
LB_ADDR, LB_SLOT = 0x02AF6800, 0x800
HOOK, HOOK_ORIG, ORIG = 0x023C2F50, bytes.fromhex("70a904eb"), 0x024ED518
RET_SITE = HOOK + 4
FW = dict(orig=ORIG, cam=0x026F1708, set=0x026F1A50, typ=0x026F5038, f100=0x026FC290, txt=0x02873B08,
          redraw=0x0270AA64, cfg=0x02AF240C)
STUBS = ("cam", "set", "typ", "f100", "cfg")               # im Emulator gestubbt; orig/txt/redraw laufen echt aus dem ROM
FOCAL = 0x02A56196
FOCAL_MM = struct.unpack_from("<38H", DEC, FOCAL - ROM)
OPTLIST, EMPTY_ROW = 0x0298E44C, 0x02E39294
WIDTH_TAB = 0x02DDDB88                                    # u8[21]: 1 = 8-Bit-Codes, 0 = 16-Bit
ANCHOR, MAGIC2, BLKPTR, BLK_MAGIC, LAYOUT = 0x40409518, 0x32444F4D, 0x18, 0x4746434D, 2
RES_OFF, SLOT_OFF = 0x40, 0x60                            # mod_blk.res / Reservierung MALBL (res[8..15])
S204_PATH = ROOT / "build/fwdc230b_dec_s204.bin"
VERSIONS = {206: "2.04 + AUTO-ISO-Dialog im Statusbild zeigt die wirksame Zeit der eigenen Regel (MALBL/HALBL)",
            207: "Rollback 13r nach Stufe 2.06"}
DESC_MALBL = ("C-Blob 2.06 (zig, tools/mod/mod_aisolbl.c, Parser mod_aiso_rule.h wie MAISO): AUTO-ISO-Dialog Statusbild "
              "(Gruppe 0x131b) - nach FUN_024ed518 eigener Text 1/Ns fuer die fokussierte Stellung, wenn AISO_SLOW/STD/"
              "FAST nicht FW (kXF mit Brennweite: Typ <= 2 Setting 0x94, sonst FUN_026fc290); Zeile+Text im MODC2-Block "
              "+0x60..+0x7F, Textmodus +0xac = 1; Ruecksetzen vor dem naechsten Original-Aufruf")
DESC_HALBL = ("FUN_023c2ef0 (Fokus-ein ISO AUTO Setting, Statusbild): bl 0x024ed518 -> bl MALBL 0x02AF6800 (r0 = Widget "
              "0x0131B007, r1 = Stellung 0xFF/0/1; Original wird immer genau einmal gerufen)")


def build():
    v = e2.zig("version", capture=True).stdout.strip()
    assert v == e2.ZIG_VERSION, f"zig {v} != {e2.ZIG_VERSION}"
    elf = Path(tempfile.mkdtemp()) / "malbl.elf"
    e2.zig("cc", *e2.CFLAGS, "-Os", "-g", "-I", str(MOD_DIR), str(MOD_DIR / "mod_aisolbl.c"), "-o", str(elf), "-T",
           str(MOD_DIR / "mod_aisolbl.ld"), "-Wl,--gc-sections", "-Wl,--entry=malbl_entry", capture=True)
    code, sym = H._text(elf.read_bytes(), LB_ADDR)
    assert sym["malbl_entry"] == LB_ADDR and len(code) <= LB_SLOT and len(code) % 4 == 0, (hex(sym["malbl_entry"]), len(code))
    return code, sym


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


def entries(code):
    e = {"MALBL": (LB_ADDR, b"\xff" * len(code), code, DESC_MALBL),
         "HALBL": (HOOK, HOOK_ORIG, C5.bl_insn(HOOK, LB_ADDR), DESC_HALBL)}
    e.update(version_entries())
    return e


def image206(e):
    assert S204_PATH.exists(), "build/fwdc230b_dec_s204.bin fehlt: python3 tools/build_all.py --only 204"
    d = bytearray(S204_PATH.read_bytes())
    for k in ("MALBL", "HALBL"):
        a, o, n, _ = e[k]
        assert bytes(d[a - ROM:a - ROM + len(o)]) == o, f"s204: {k} belegt"
        d[a - ROM:a - ROM + len(n)] = n
    for k in ("VN206A", "VN206B", "V206A", "V206B"):
        a, o, n, _ = e[k]
        assert bytes(d[a - ROM:a - ROM + len(n)]) in (bytes([4, 2]), b"2.04"), f"s204: {k}"
        d[a - ROM:a - ROM + len(n)] = n
    return bytes(d)


# ===========================================================================
# Firmware-Fakten
# ===========================================================================
def dis(a, n):
    return [f"{i.mnemonic} {i.op_str}" for i in s12.dis(DEC[a - ROM:a - ROM + n], a)]


def u32(a, d=DEC):
    return struct.unpack_from("<I", d, a - ROM)[0]


def selftest_fw():
    # Hookstelle + Registervertrag (FUN_023c2ef0)
    assert DEC[HOOK - ROM:HOOK - ROM + 4] == HOOK_ORIG and s12.branch_target(HOOK_ORIG, HOOK)[0] == ORIG, "Hook"
    f = dis(0x023C2EF0, 0x80)
    assert f[0] == "push {r4, r5, r6, lr}" and f[1:3] == ["mov r5, r1", "mov r4, r0"], f[:3]
    i = f.index("bl #0x24ed518")
    assert f[i - 4:i + 4] == ["mov r0, r4", "ldr r1, [pc, #0x570]", "bl #0x26d60e8", "ldrb r1, [r4, #0xe7]",
                              "bl #0x24ed518", "mov r0, r4", "bl #0x23c2e28", "mov r1, r5"], f[i - 4:i + 4]
    assert u32(0x023C2F44 + 8 + 0x570) == 0x0131B007, "Widget-ID"
    assert u32(0x023C2F14 + 8 + 0x610) == (-0x0131B012) & 0xFFFFFFFF, "Bild-IDs 0x0131B012.."
    assert f[f.index("cmp r0, #1") - 3:f.index("cmp r0, #1") + 6] == [
        "adds r0, r0, r5", "moveq r0, #0xff", "beq #0x23c2f3c", "cmp r0, #1", "moveq r0, #0", "beq #0x23c2f3c",
        "cmp r0, #2", "moveq r0, #1", "bne #0x23c2f40"], "Stellung 0xFF/0/1"
    assert u32(0x02A6022C + 0x64) == 0x023C2EF0, "vtable +0x64 = Fokus-ein"
    # Original FUN_024ed518: Cache +0x24/+0x25, Liste +0x20 (8-B-Eintraege), Textobjekt +4, Stil 4, Neuzeichnen
    assert dis(ORIG, 0x80) == [
        "push {r4, r5, r6, lr}", "mov r4, r0", "ldrb r0, [r0, #0x24]", "mov r2, r1", "cmp r0, r2", "bne #0x24ed53c",
        "ldrb r0, [r4, #0x25]", "cmp r0, #0", "popne {r4, r5, r6, pc}", "mov r5, #0", "mov r1, r5",
        "strb r2, [r4, #0x24]", "ldr r0, [r4, #0x20]", "ldr r3, [r0, #4]", "cmp r3, #0", "beq #0x24ed570",
        "ldrb r3, [r0]", "cmp r3, r2", "ldreq r1, [r0, #4]", "moveq r5, #1", "addne r0, r0, #8", "bne #0x24ed54c",
        "ldr r0, [r4, #4]", "mov r2, #4", "cmp r1, #0", "ldreq r1, [pc, #0x15c]", "bl #0x2873b08",
        "strb r5, [r4, #0x25]", "mov r0, r4", "pop {r4, r5, r6, lr}", "mov r1, #1", "b #0x270aa64"], "FUN_024ed518"
    assert u32(0x024ED57C + 8 + 0x15c) == EMPTY_ROW
    assert dis(FW["txt"], 12) == ["strh r2, [r0, #0x84]", "str r1, [r0, #0x90]", "bx lr"], "FUN_02873b08"
    assert dis(FW["redraw"], 8) == ["strb r1, [r0, #0x1c]", "bx lr"], "FUN_0270aa64"
    # Textobjekt: ctor +0x84 = 4, +0x90 = 0, +0xac = 0; Zeichnen liest +0xac/+0x90 jedes Mal; Modus != 0 -> Spalte 0
    c = dis(0x0287386C, 0x80)
    for s in ("mov r2, #4", "strh r2, [r4, #0x84]", "mov r1, #0", "str r1, [r4, #0x90]", "strb r1, [r4, #0xac]"):
        assert s in c, s
    assert dis(0x02873E40, 0x48)[2:12] == ["ldrb r0, [r0, #0xac]", "sub sp, sp, #0xf4", "mov r2, #0", "cmp r0, #0",
                                           "bne #0x2873e68", "bl #0x2874138", "bl #0x28c446c", "mov r2, r0",
                                           "ldr r1, [r4, #0x90]", "ldrb r3, [r4, #0xac]"], "Zeichnen"
    z = dis(0x02873964, 0x70)
    assert z[18:21] == ["ldr r0, [pc, #0x70c]", "ldr r1, [r5, r6, lsl #2]", "ldrb r7, [r0, r6]"], z[18:21]
    assert u32(0x028739AC + 8 + 0x70c) == WIDTH_TAB and DEC[WIDTH_TAB - ROM] == 1, "Spalte 0 = 8-Bit-Codes"
    assert dis(0x02977674, 0x10) == ["ldrh r0, [r1]", "cmp r0, #0", "moveq r0, #1", "movne r0, #0"], "Ende = Code 0"
    assert dis(0x02873B44, 0x1C) == ["cmp r2, #0", "movne r1, #2", "bne #0x2873b58", "cmp r1, #0", "movne r1, #1",
                                     "strb r1, [r0, #0xac]", "bx lr"], "Modus-Setter (Firmware nutzt Modus 1)"
    # Kodierung Englisch: Optionsliste Slow/Standard/Fast, Spalte 0 = ASCII - 0x1e
    lab = {}
    a = OPTLIST
    while u32(a + 4):
        lab[DEC[a - ROM]] = cstr8(u32(u32(a + 4)))
        a += 8
    assert {k: dec_en(v) for k, v in lab.items()} == {0xFF: "Slow", 0: "Standard", 1: "Fast"}, lab
    # review M1: Modus 1 auf einer Firmware-Zeile (Optionsliste + Leerzeile) liest Spalte 0 = gueltiger ROM-String
    a = OPTLIST
    rows = [EMPTY_ROW]
    while u32(a + 4):
        rows.append(u32(a + 4))
        a += 8
    for r in rows:
        p = u32(r)
        assert ROM <= p < ROM + len(DEC) and len(cstr8(p, 256)) < 64, hex(r)
    # alle benutzten Codes kommen in Firmware-Texten der Spalte 0 vor ('/', '0'..'9', 's')
    col0 = set()
    for r in range(EMPTY_ROW, 0x02E4B840, 0x54):
        p = u32(r)
        if ROM <= p < ROM + len(DEC):
            col0 |= set(cstr8(p, 40))
    need = {ord(ch) - 0x1E for ch in "/0123456789s"}
    assert need <= col0, sorted(need - col0)
    # Brennweite im GUI
    assert dis(FW["typ"], 0x40) == ["push {r4, lr}", "mov r4, r0", "sub sp, sp, #0x88", "mov r0, sp", "bl #0x26eb764",
                                    "mov r1, sp", "mov r0, r4", "bl #0x26f5030", "mov r1, #1", "mov r0, sp",
                                    "bl #0x26eba08", "and r4, r0, #0xff", "mov r0, sp", "bl #0x26eb9f4",
                                    "add sp, sp, #0x88", "mov r0, r4"], "FUN_026f5038"
    assert dis(FW["f100"], 0x44) == ["push {r4, lr}", "mov r4, r0", "sub sp, sp, #0x88", "mov r0, sp", "bl #0x26eb764",
                                     "mov r1, sp", "mov r0, r4", "bl #0x26f5030", "ldr r0, [r4, #0x18]", "mov r1, sp",
                                     "bl #0x26ec798", "mov r4, r0", "mov r0, sp", "bl #0x26eb9f4", "add sp, sp, #0x88",
                                     "mov r0, r4", "pop {r4, pc}"], "FUN_026fc290 = Objektivblock -> FUN_026ec798"
    assert dis(0x025C6498, 4) == ["bl #0x26ec798"], "FUN_026ec798 live (MakerNote 0x1d)"
    e = dis(0x026EC798, 0x140)
    assert "cmp r5, #0x40" in e and "movlo r0, #0" in e and "mov r1, #0x64" in e, "mm*100, Item 0x1f < 0x40 -> 0"
    assert e[e.index("cmp r4, #2"):e.index("cmp r4, #2") + 4] == ["cmp r4, #2", "cmpne r4, #1", "cmpne r4, #0",
                                                                   "moveq r0, #0"], "Typ 0..2 -> 0"
    assert dis(FW["set"], 12) == ["ldr r0, [r0, #0xc]", "mov r2, #0xff", "b #0x2701ef4"], "Setting-Getter"
    assert dis(0x026EEC70, 12)[1:] == ["add r0, r0, r1, lsl #1", "ldrh r0, [r0]"] and \
        u32(0x026EEC70 + 8 + 0x524) == FOCAL, "Tabelle SR-Brennweite"
    assert FOCAL_MM[0] == 8 and FOCAL_MM[12] == 50 and FOCAL_MM[-1] == 2000 and list(FOCAL_MM) == sorted(FOCAL_MM)
    # Cave/Hook frei, keine Ueberlappung
    assert DEC[LB_ADDR - ROM:LB_ADDR - ROM + LB_SLOT] == b"\xff" * LB_SLOT, "Cave belegt"
    from apply_patch import PATCHES
    for k, (a, _, n, _) in PATCHES.items():
        if k in ("MALBL", "HALBL"):
            continue
        assert a + len(n) <= LB_ADDR or LB_ADDR + LB_SLOT <= a, k
        assert a + len(n) <= HOOK or HOOK + 4 <= a, f"Hook von {k} belegt"
    ml = PATCHES["MLENS"]
    assert ml[0] + 0x1000 <= LB_ADDR, "MLENS-Slot"
    # Linker-Adressen == FW, Getter == MODC2 +0xC, Layout-Konstanten == mod_cfg2.h
    src = (MOD_DIR / "mod_aisolbl.ld").read_text()
    for k, nm in (("orig", "fw_lbl_orig"), ("cam", "fw_cam"), ("set", "fw_set_get"), ("typ", "fw_lens_type"),
                  ("f100", "fw_focal100"), ("txt", "fw_txt_set"), ("redraw", "fw_redraw"), ("cfg", "mod_cfg_str")):
        assert int(re.search(rf"{nm}\s*=\s*(0x[0-9A-Fa-f]+)", src).group(1), 16) == FW[k], k
    assert int(re.search(r"fw_focal_mm\s*=\s*(0x[0-9A-Fa-f]+)", src).group(1), 16) == FOCAL
    import build_stage_cfg as CFG
    assert (CFG.ANCHOR, CFG.MAGIC, CFG.BLKPTR, CFG.BLK_MAGIC, CFG.LAYOUT) == (ANCHOR, MAGIC2, BLKPTR, BLK_MAGIC, LAYOUT)
    assert CFG.O["log_probes"] + 4 == RES_OFF and CFG.O["ent"] == SLOT_OFF + 0x20, "res[8..15] = 0x60..0x7F direkt vor ent"
    assert re.search(r"uint32_t res\[16\];\s*/\* 0x40", (MOD_DIR / "mod_cfg2.h").read_text()), "mod_cfg2.h res[16] @0x40"
    for f in ("mod_cfgd.c", "mod_boot2.c", "mod_aiso.c", "mod_lens.c", "mod_lens.h"):
        t = (MOD_DIR / f).read_text()
        assert not re.search(r"\bres\b", t.replace("res[16]", "")), f"{f} benutzt mod_blk.res"
    mc = (MOD_DIR / "mod_cfgd.c").read_text()
    assert re.search(r'"    b     mod_boot_load\\n"\s*"    b     mod_log\\n"\s*"    b     mod_cfg_int\\n"\s*"    b     mod_cfg_str\\n"', mc)
    assert "for (uint32_t i = 0; i < MOD_BLK_SIZE; i += 4)\n            WR32(q + i, 0);" in mc, "Block genullt"
    assert "free" not in re.sub(r"find_free|frei", "", mc), "Block wird nie freigegeben"
    # Parser: MAISO und MALBL binden denselben Header ein; MAISO bytegleich zu 2.02
    for f in ("mod_aiso.c", "mod_aisolbl.c"):
        t = (MOD_DIR / f).read_text()
        assert '#include "mod_aiso_rule.h"' in t and "parse_rule(const" not in t, f
    mcode, _ = AI.build()
    assert PATCHES["MAISO"][2] == mcode, "MAISO aus gemeinsamem Header != 2.02"
    return "Firmware: Hook/Registervertrag FUN_023c2ef0 (Widget 0x0131B007, Stellung 0xFF/0/1, vtable +0x64), FUN_024ed518 " \
           "(Cache +0x24/+0x25, Liste, Stil 4, Leerzeile), Setter 0x02873b08/0x0270aa64, Textobjekt (ctor +0xac = 0, " \
           "Zeichnen liest +0x90/+0xac, Spalte 0 8-Bit, Ende 0), Kodierung Slow/Standard/Fast = ASCII-0x1e, Glyphen " \
           "'/0-9s' in Spalte 0 vorhanden, FUN_026f5038/FUN_026fc290 (-> FUN_026ec798, live via MakerNote), " \
           "SR-Tabelle, Cave/Hook frei, .ld == FW, MODC2-Layout/res unbenutzt/genullt/nie frei, MAISO bytegleich"


def cstr8(p, n=64):
    b = DEC[p - ROM:p - ROM + n]
    return b.split(b"\0")[0]


def dec_en(b):
    return "".join(chr(c + 0x1E) for c in b)


def selftest_audit(code, sym):
    a = H.audit(code, LB_ADDR, sym["__malbl_code_end"], set(FW.values()), name="MALBL")
    assert code[:4] == s12.asm(f"b {sym['malbl_hook']:#x}", LB_ADDR), "Einsprung"
    return f"Audit: {a['insn']} Befehle, max sub sp {a['maxsub']}, keine indirekten Spruenge, externe Ziele = {len(FW)} " \
           f"({', '.join(f'{k} {v:#x}' for k, v in FW.items())})"


# ===========================================================================
# Referenz
# ===========================================================================
def ref_mm(typ, f100, idx):
    mm = 0
    if typ > 2:
        c = f100 - (1 << 32) if f100 & 0x80000000 else f100
        if c > 0:
            mm = (c + 50) // 100
            if not 8 <= mm <= 2048:
                mm = 0
    if mm == 0 and (idx & 0xFF) < 38:
        mm = FOCAL_MM[idx & 0xFF]
    return mm


def ref_fmt(x10):
    n = (x10 + 5) // 10
    if n >= 2:
        return f"1/{min(n, 8000)}s"
    if n == 1:
        return "1s"
    return f"{math.floor(10 / x10 + 0.5)}s"


def ref_text(val, cfg, typ=5, f100=5000, idx=12):
    """-> eigener Text (ASCII) oder None = Firmware-Label"""
    if val not in (0xFF, 0, 1):
        return None
    if AI.trim(cfg.get("AISO")) == "0":
        return None
    key = {0xFF: "AISO_SLOW", 1: "AISO_FAST"}[val] if val != 0 else "AISO_STD"
    v = AI.trim(cfg.get(key))
    rule = AI.parse_ref(v if v else "FW")
    if rule is None:
        return None
    if rule[0] == "N":
        return ref_fmt(rule[1] * 10)
    mm = ref_mm(typ, f100, idx)
    return ref_fmt(rule[1] * mm) if mm else None


def fw_label(val, lang):
    """Firmware-Label (Bytes, Breite) zur Stellung in Sprache lang (wie FUN_024ed518 + Zeichnen)"""
    row = EMPTY_ROW
    a = OPTLIST
    while u32(a + 4):
        if DEC[a - ROM] == val:
            row = u32(a + 4)
            break
        a += 8
    return read_text(lambda x, n: DEC[x - ROM:x - ROM + n], row, lang)


def read_text(rd, row, col):
    p = struct.unpack("<I", rd(row + 4 * col, 4))[0]
    w8 = DEC[WIDTH_TAB - ROM + col] != 0
    out = []
    for i in range(64):
        c = rd(p + i, 1)[0] if w8 else struct.unpack("<H", rd(p + 2 * i, 2))[0]
        if c == 0:
            break
        out.append(c)
    return tuple(out), w8


# ===========================================================================
# Emulator: Hookstelle im Image 2.06, Original/Setter echt aus dem ROM, Getter gestubbt
# ===========================================================================
class Emu:
    SP0, W, T, BLK, CAM = 0x40F0F000, 0x40500000, 0x40500100, 0x40600000, 0x40500400
    SENT = {n: 0x44440000 + i for i, n in enumerate(("r4", "r5", "r6", "r7", "r8", "r9", "r10", "r11"))}

    def __init__(self, img, real_cfg=None):
        from unicorn import Uc, UC_ARCH_ARM, UC_MODE_ARM, UC_HOOK_CODE, UC_HOOK_MEM_WRITE
        from unicorn import arm_const as A
        self.A = A
        if real_cfg is not None:                       # echter MODC2 (build_stage_cfg.Sys), Block aus mod_boot_load
            self.sy = real_cfg
            uc = self.uc = real_cfg.uc
            uc.mem_map(0x40500000, 0x1000)
        else:
            self.sy = None
            uc = self.uc = Uc(UC_ARCH_ARM, UC_MODE_ARM)
            uc.mem_map(ROM, 0x01000000)
            uc.mem_write(ROM, img[:0x01000000])
            uc.mem_map(0x40400000, 0x100000)
            uc.mem_map(0x40500000, 0x1000)
            uc.mem_map(0x40600000, 0x4000)
            uc.mem_map(0x40F00000, 0x10000)
        stubs = {FW[k]: k for k in STUBS if not (real_cfg is not None and k == "cfg")}
        for a in stubs:
            uc.mem_write(a, bytes.fromhex("1eff2fe1"))
            uc.hook_add(UC_HOOK_CODE, self._stub, begin=a, end=a)
        for k in ("orig", "txt", "redraw"):
            uc.hook_add(UC_HOOK_CODE, self._trace, begin=FW[k], end=FW[k])
        self.stubs = stubs
        self.at = {FW[k]: k for k in FW}
        uc.hook_add(UC_HOOK_MEM_WRITE, self._wr)
        self.dk = {}
        self.depth = 0
        self.inv_checks = 0

    # --- Speicher ------------------------------------------------------------------------------------------------
    def rd(self, a, n):
        return bytes(self.uc.mem_read(a, n))

    def rd32(self, a):
        return struct.unpack("<I", self.rd(a, 4))[0]

    def rd8(self, a):
        return self.rd(a, 1)[0]

    def wr32(self, a, v):
        self.uc.mem_write(a, struct.pack("<I", v & 0xFFFFFFFF))

    def r(self, n):
        return self.uc.reg_read(getattr(self.A, f"UC_ARM_REG_{n.upper()}"))

    def w(self, n, v):
        self.uc.reg_write(getattr(self.A, f"UC_ARM_REG_{n.upper()}"), v & 0xFFFFFFFF)

    def _wr(self, uc, access, a, size, value, _):
        if self.running and not (0x40F00000 <= a < 0x40F10000):
            self.writes.append((a, size))
            # review_aisolbl M1: nach JEDEM Schreibzugriff auf t+0x90/t+0xac gilt "Zeile ist unsere => Modus == 1"
            # (Hook laeuft vor dem Schreiben: Zustand danach aus value + Speicher)
            t = self.rd32(self.W + 4)
            hit90 = a <= t + 0x90 < a + size
            hitac = a <= t + 0xAC < a + size
            if hit90 or hitac:
                assert (not hit90 or (a, size) == (t + 0x90, 4)) and (not hitac or (a, size) == (t + 0xAC, 1)), \
                    (hex(a), size)
                row = (value & 0xFFFFFFFF) if hit90 else self.rd32(t + 0x90)
                mode = (value & 0xFF) if hitac else self.rd8(t + 0xAC)
                self.inv_checks += 1
                ours = row == self.slot_addr()
                assert not ours or mode == 1, f"M1: Zeile unsere, Modus {mode} (Schreiben {a:#x})"

    # --- Aufbau ------------------------------------------------------------------------------------------------------
    def setup(self, cfg=None, typ=5, f100=5000, idx=12, blk=True, blk_bad=None, cam=None):
        self.cfg = dict(cfg or {})
        self.typ, self.f100, self.idx = typ, f100, idx
        self.cam = self.CAM if cam is None else cam
        if self.sy is None:
            if blk:
                b = self.BLK
                self.uc.mem_write(b, bytes(0x80))
                self.uc.mem_write(b, struct.pack("<4I", BLK_MAGIC, b, BLK_SIZE, LAYOUT))
                self.uc.mem_write(ANCHOR, struct.pack("<7I", MAGIC2, 0, 0, 0, 0, 0, b))
                if blk_bad:
                    where, off, v = blk_bad
                    self.wr32((ANCHOR if where == "a" else b) + off, v)
            else:
                self.uc.mem_write(ANCHOR, bytes(28))

    def new_widget(self, w=None):
        """Optionslisten-Widget 0x0131B007 + Textobjekt wie nach den ctors"""
        self.uc.mem_write(self.W, bytes(0x28))
        self.uc.mem_write(self.T, bytes(0xB0))
        self.wr32(self.W + 4, self.T)
        self.wr32(self.W + 0x20, OPTLIST)
        self.uc.mem_write(self.W + 0x24, b"\xfe\x00")
        self.uc.mem_write(self.T + 0x84, b"\x04\x00")

    def slot_addr(self):
        """Platz laut Anker (auch ohne/kaputten Block: dann nie "unsere" Zeile)"""
        if self.rd32(ANCHOR) != MAGIC2:
            return None
        return self.rd32(ANCHOR + BLKPTR) + SLOT_OFF

    def slot(self):
        if self.sy is not None:
            return self.sy.blk() + SLOT_OFF
        return self.BLK + SLOT_OFF

    def _trace(self, uc, a, size, _):
        k = self.at[a]
        self.calls.append((k, self.r("r0"), self.r("r1"), self.r("r2")))
        self.dk[k] = max(self.dk.get(k, 0), self.SP0 - self.r("sp"))

    def _stub(self, uc, a, size, _):
        k = self.stubs[a]
        self.dk[k] = max(self.dk.get(k, 0), self.SP0 - self.r("sp"))
        self.depth = max(self.depth, self.SP0 - self.r("sp"))
        ret = 0
        if k == "cam":
            ret = self.cam
        elif k == "set":
            assert self.r("r0") == self.cam and self.r("r1") == 0x94, (hex(self.r("r0")), hex(self.r("r1")))
            ret = self.idx
        elif k == "typ":
            assert self.r("r0") == self.cam
            ret = self.typ
        elif k == "f100":
            assert self.r("r0") == self.cam
            ret = self.f100
        elif k == "cfg":
            key = bytes(uc.mem_read(self.r("r0"), 24)).split(b"\0")[0].decode()
            out, n = self.r("r1"), self.r("r2")
            v = self.cfg.get(key)
            if v is None:
                ret = 0xFFFFFFFF
            else:
                b = v.encode()[:min(n - 1, 31)]
                uc.mem_write(out, b + b"\0")
                ret = len(b)
        self.calls.append((k,))
        self.w("r0", ret)
        self.w("pc", self.r("lr"))

    def hook(self, val, w=None):
        """bl an der Hookstelle ausfuehren (r0 = Widget, r1 = Stellung), bis zur Ruecksprungadresse 0x023C2F54"""
        w = self.W if w is None else w
        self.calls, self.writes = [], []
        self.w("r0", w)
        self.w("r1", val)
        for n, v in self.SENT.items():
            self.w(n, v)
        self.w("sp", self.SP0)
        self.w("lr", 0x0BADBAD0)
        self.running = True
        try:
            self.uc.emu_start(HOOK, RET_SITE, count=100_000)
        finally:
            self.running = False
        assert self.r("pc") == RET_SITE and self.r("sp") == self.SP0, "Ruecksprung/sp"
        for n, v in self.SENT.items():
            assert self.r(n) == v, f"{n} zerstoert"
        origs = [c for c in self.calls if c[0] == "orig"]
        assert len(origs) == 1 and origs[0][1:3] == (w, val), self.calls    # Original genau einmal, gleiche Argumente

    def shown(self, lang):
        """Was das Zeichnen jetzt zeigen wuerde: (Codes, 8-Bit?) aus t+0x90 / t+0xac"""
        mode = self.rd8(self.T + 0xAC)
        return read_text(self.rd, self.rd32(self.T + 0x90), 0 if mode else lang)


BLK_SIZE = 0


def own(e, txt):
    """eigener Text sichtbar und korrekt abgelegt"""
    s = e.slot()
    exp = tuple(ord(ch) - 0x1E for ch in txt)
    for lang in (0, 1, 8, 10, 13, 20):
        assert e.shown(lang) == (exp, True), (txt, lang, e.shown(lang))
    assert e.rd32(e.T + 0x90) == s and e.rd32(s) == s + 8 and e.rd8(e.T + 0xAC) == 1
    assert e.rd(s + 8, len(exp) + 1) == bytes(exp) + b"\0"
    assert all(0x10 < c < 0x60 for c in exp)
    assert e.rd8(e.T + 0x84) == 4 and e.rd8(e.W + 0x1C) == 1
    kinds = [c[0] for c in e.calls]
    assert kinds[0] == "orig" and kinds.count("txt") in (1, 2) and kinds[-2:] == ["txt", "redraw"], kinds
    assert e.calls[-2][1:] == (e.T, s, 4) and e.calls[-1][1:3] == (e.W, 1), e.calls[-2:]


def firmware(e, val, mode=0):
    """Firmware-Label in allen Sprachen (Modus != 0: Spalte 0 wie bei der Firmware), Modus wie vorher"""
    assert e.rd8(e.T + 0xAC) == mode
    for lang in range(21):
        assert e.shown(lang) == fw_label(val, lang if mode == 0 else 0), (val, lang)
    assert e.rd32(e.T + 0x90) != e.slot()


def check(e, val, cfg, **kw):
    e.setup(cfg=cfg, **kw)
    e.new_widget()
    e.hook(val)
    exp = ref_text(val, cfg, kw.get("typ", 5), kw.get("f100", 5000), kw.get("idx", 12))
    if exp is None:
        firmware(e, val)
        assert not any(e.slot() <= a < e.slot() + 0x20 for a, _ in e.writes), "Platz ohne Bedarf beschrieben"
    else:
        own(e, exp)
    return exp


# ===========================================================================
# Selbsttests
# ===========================================================================
RULES = {"AISO_SLOW": "1XF", "AISO_STD": "1.5XF", "AISO_FAST": "1/500"}


def selftest_contract(e):
    n = 0
    for val in (0xFF, 0, 1):
        for cfg in ({}, RULES):
            check(e, val, cfg, f100=5000)                 # hook() prueft r4..r11/sp/lr-Ziel und genau einen Original-Aufruf
            n += 1
    # Rueckgabewert/Scratch-Register sind nach dem Aufruf tot (r0 wird sofort neu gesetzt): Aufrufer-Code danach
    assert dis(RET_SITE, 4) == ["mov r0, r4"]
    return f"Hookvertrag: {n} Faelle (r4..r11/sp erhalten, Ruecksprung 0x023C2F54, Original genau einmal mit (w, val))"


def selftest_positions(e):
    n = 0
    exp = {0xFF: "1/50s", 0: "1/75s", 1: "1/500s"}
    for val in (0xFF, 0, 1):
        got = check(e, val, RULES, typ=5, f100=5000)
        assert got == exp[val], (val, got)
        n += 1
    # Autor-Beispiel: 1.5XF bei 50 mm -> 1/75s, auch als SR-Brennweite und mit Kleinbuchstaben/Komma
    for v in ("1.5XF", "1,5xf", "1.5F", "1.5f", "1.5XF # x", "1.5XF;k"):
        assert check(e, 0, {"AISO_STD": v}, typ=0, idx=12) == "1/75s", v
        n += 1
    # FW / ungueltig / fehlend / AISO = 0 / Stellung unbekannt -> Original, in allen Sprachen
    for cfg in ({}, {"AISO_STD": "FW"}, {"AISO_STD": "fw"}, {"AISO_STD": "1/0"}, {"AISO_STD": "1/8001"},
                {"AISO_STD": "11XF"}, {"AISO_STD": "0XF"}, {"AISO_STD": ""}, {"AISO_STD": " 1/500"},
                {"AISO": "0", "AISO_STD": "1/500"}, {"AISO": "0 # aus", "AISO_STD": "1/500"},
                {"AISO_SLOW": "1/500", "AISO_FAST": "1/500"}, {"AISO_STD": "1/" + "1" * 29}):
        for val in (0, 2, 0x80, 0xFE):
            check(e, val, cfg)
            n += 1
    for a in ("1", "00", " 0", "O", ""):                 # nur genau "0" schaltet ab (wie MAISO)
        assert check(e, 0, {"AISO": a, "AISO_STD": "1/500"}) == "1/500s", a
        n += 1
    # ohne Block (keine INI): kein eigener Text, kein Schreiben in RAM ausser dem Original
    for bad in (None, ("b", 0, 0), ("b", 4, 0), ("b", 8, 0x1234), ("b", 12, 1), ("a", 0, 0x4D4F4433)):
        for val in (0xFF, 0, 1):
            if bad is None:
                e.setup(cfg=RULES, blk=False)
            else:
                e.setup(cfg=RULES, blk_bad=bad)
            e.new_widget()
            e.hook(val)
            firmware(e, val)
            assert all(e.W <= a < e.W + 0x28 or e.T <= a < e.T + 0xB0 for a, _ in e.writes), [hex(a) for a, _ in e.writes]
            n += 1
    # Blockzeiger unplausibel
    for p in (0, 0x40600002, 0x02000000, 0xBFFFF000):
        e.setup(cfg=RULES)
        e.wr32(ANCHOR + BLKPTR, p)
        e.new_widget()
        e.hook(0)
        firmware(e, 0)
        n += 1
    return f"Stellungen/Regeln: {n} Faelle (Slow/Std/Fast, FW/ungueltig/fehlend/AISO=0/unbekannte Stellung, ohne bzw. " \
           f"kaputter Block -> Original-Label in allen 21 Sprachen)"


def selftest_restore(e):
    """Wechsel eigener Text <-> Firmware-Label: Modus +0xac und Cache +0x25 zurueck, Label in der Sprache"""
    n = 0
    cfg = {"AISO_STD": "1/250"}                           # Slow/Fast = FW
    for lang_mode in (0, 1, 2):                           # Firmware-Modus des Textobjekts vor dem ersten Umschalten
        e.setup(cfg=cfg)
        e.new_widget()
        e.uc.mem_write(e.T + 0xAC, bytes([lang_mode]))
        seq = [0, 0xFF, 0, 0, 1, 1, 0, 0xFF, 0xFF, 0]
        for val in seq:
            e.hook(val)
            if val == 0:
                own(e, "1/250s")
            else:
                firmware(e, val, lang_mode)
            n += 1
    # gleicher Wert zweimal mit eigenem Text: Cache darf nicht den eigenen Text "einfrieren", wenn die Regel FW wird
    e.setup(cfg=cfg)
    e.new_widget()
    e.hook(0)
    own(e, "1/250s")
    e.cfg = {"AISO_STD": "FW"}
    e.hook(0)
    firmware(e, 0)
    assert e.rd8(e.W + 0x25) == 1 and e.rd8(e.W + 0x24) == 0
    e.cfg = {"AISO": "0", "AISO_STD": "1/250"}
    e.hook(0)
    firmware(e, 0)
    n += 3
    # Zufallsfolge gegen Modell (Regeln wechseln zwischendurch)
    rnd = random.Random(206)
    vals = (0xFF, 0, 1)
    cfgs = [{}, RULES, {"AISO_SLOW": "FW", "AISO_STD": "2XF", "AISO_FAST": "1/1"}, {"AISO": "0", **RULES},
            {"AISO_FAST": "0.1XF", "AISO_SLOW": "10F"}]
    e.setup(cfg=RULES, typ=0, idx=20)
    e.new_widget()
    for _ in range(400):
        if rnd.random() < 0.2:
            e.cfg = dict(rnd.choice(cfgs))
        val = rnd.choice(vals)
        e.hook(val)
        exp = ref_text(val, e.cfg, typ=0, idx=20)
        if exp is None:
            firmware(e, val)
        else:
            own(e, exp)
        n += 1
    # neues Widget (Dialog neu geoeffnet) nach eigenem Text: alter Platzinhalt stoert nicht
    e.setup(cfg=RULES)
    e.new_widget()
    e.hook(0)
    own(e, "1/75s")
    e.new_widget()
    e.hook(0xFF)
    own(e, "1/50s")
    e.new_widget()
    e.cfg = {}
    e.hook(0)
    firmware(e, 0)
    n += 3
    return f"Rueckstellung: {n} Schritte (eigener Text <-> Firmware-Label, Modus 0/1/2 gemerkt, Cache +0x25, Regelwechsel, " \
           f"Zufallsfolge 400, neues Widget)"


def selftest_format(e, quick):
    n = 0
    rng = range(1, 8001) if not quick else list(range(1, 400)) + list(range(7600, 8001))
    for N in rng:
        exp = "1s" if N == 1 else f"1/{N}s"
        assert check(e, 1, {"AISO_FAST": f"1/{N}"}) == exp
        n += 1
    for k10 in range(1, 101):
        s = f"{k10 // 10}.{k10 % 10}XF" if k10 % 10 else f"{k10 // 10}XF"
        for idx in (range(38) if not quick else (0, 5, 12, 25, 37)):
            check(e, 0xFF, {"AISO_SLOW": s}, typ=1, idx=idx)
            n += 1
    # N < 1 und Kappung (nur ueber kleine/grosse Brennweiten aus Objektivdaten erreichbar)
    for f100, k, exp in ((800, "0.1XF", "1s"), (5000, "10XF", "1/500s"), (204800, "10XF", "1/8000s"),
                         (100000, "1XF", "1/1000s"), (204800, "4XF", "1/8000s"), (1000, "0.1XF", "1s")):
        assert check(e, 0, {"AISO_STD": k}, typ=5, f100=f100) == exp, (f100, k)
        n += 1
    return f"Formatierung: {n} Faelle (1/N fuer N = 1..8000, kXF fuer k = 0.1..10 x SR-Tabelle, Grenzen/Kappung)"


def selftest_fmt_direct(code, sym):
    """fmt_time direkt fuer alle x10 1..204800 (k10*mm bis 100*2048) gegen ref_fmt"""
    from unicorn import Uc, UC_ARCH_ARM, UC_MODE_ARM
    from unicorn import arm_const as A
    uc = Uc(UC_ARCH_ARM, UC_MODE_ARM)
    uc.mem_map(LB_ADDR & ~0xFFFF, 0x10000)
    uc.mem_write(LB_ADDR, code)
    uc.mem_map(0x40F00000, 0x10000)
    uc.mem_write(LB_ADDR + LB_SLOT - 4, bytes.fromhex("feffffea"))
    n = 0
    for x10 in range(1, 204801):
        uc.mem_write(0x40F08000, b"\x55" * 16)
        uc.reg_write(A.UC_ARM_REG_R0, 0x40F08000)
        uc.reg_write(A.UC_ARM_REG_R1, x10)
        uc.reg_write(A.UC_ARM_REG_SP, 0x40F0F000)
        uc.reg_write(A.UC_ARM_REG_LR, LB_ADDR + LB_SLOT - 4)
        uc.emu_start(sym["fmt_time"], LB_ADDR + LB_SLOT - 4, count=2000)
        got = bytes(uc.mem_read(0x40F08000, 16))
        exp = ref_fmt(x10).encode() + b"\0"
        assert got[:len(exp)] == exp, (x10, got, exp)
        assert len(exp) <= 9
        n += 1
    return f"fmt_time: {n} Werte x10 = 1..204800 == Referenz (max. 8 Zeichen + Ende)"


def selftest_lens(e):
    n = 0
    for typ in range(0, 16):                                 # FUN_026f5038 liefert u8 (and #0xff)
        for f100 in (0, 49, 50, 749, 750, 1000, 5000, 5049, 5050, 13500, 204800, 204850, 204849, 0xFFFFFF9C, 0x80000000,
                     0x7FFFFFFF):
            for idx in (0, 12, 37, 38, 0xFF, 0x10C):
                got = check(e, 0, {"AISO_STD": "1XF"}, typ=typ, f100=f100, idx=idx)
                ks = [c[0] for c in e.calls]
                assert ("f100" in ks) == (typ > 2), (typ, ks)
                mm = ref_mm(typ, f100, idx)
                assert ("set" in ks) == (ref_mm(typ, f100, 0xFF) == 0), (typ, f100, idx, ks)
                assert (got is None) == (mm == 0)
                n += 1
    # Feste Zeit braucht keine Brennweite: keine Objektiv-/Setting-Aufrufe
    check(e, 0, {"AISO_STD": "1/500"}, typ=5)
    assert not {"cam", "typ", "f100", "set"} & {c[0] for c in e.calls}
    # Singleton unplausibel -> Original
    for cam in (0, 0x40500402, 0x02000000, 0xBFFFFFF0):
        e.setup(cfg={"AISO_STD": "1XF"}, cam=cam)
        e.new_widget()
        e.hook(0)
        firmware(e, 0)
        assert not {"typ", "f100", "set"} & {c[0] for c in e.calls}
        n += 1
    return f"Objektivtyp/Brennweite: {n} Faelle (Typ 0..15, mm*100 Grenzen/negativ, SR-Index gueltig/ungueltig, Singleton)"


def selftest_pointers(e):
    n = 0
    for w in (0, 0x40500002, 0x02000000, 0xC0000000):
        e.setup(cfg=RULES)
        e.new_widget()
        try:
            e.hook(0, w=w)
        except Exception:                                   # Original faellt bei kaputtem w selbst (Firmware-Verhalten)
            origs = [c for c in e.calls if c[0] == "orig"]
            assert len(origs) == 1 and origs[0][1] == w
        assert not any(e.slot() <= a < e.slot() + 0x20 for a, _ in e.writes)
        n += 1
    for t in (0, 0x40500101, 0x02000000, 0xBFFFFF80):
        e.setup(cfg=RULES)
        e.new_widget()
        e.wr32(e.W + 4, t)
        try:
            e.hook(0)
        except Exception:
            origs = [c for c in e.calls if c[0] == "orig"]
            assert len(origs) == 1
        assert not any(e.slot() <= a < e.slot() + 0x20 for a, _ in e.writes)
        assert [c[0] for c in e.calls].count("txt") <= 1                  # nur der des Originals
        n += 1
    return f"Zeiger: {n} Faelle (Widget/Textobjekt unplausibel -> nur Original, Platz unberuehrt)"


def selftest_consistency(e):
    """Regel-Erkennung Anzeige == MAISO: eigener Text genau dann, wenn die MAISO-Referenz eine eigene Regel sieht
    (nur der Parser ist gemeinsam; Zahlenabweichungen siehe notes/stage_aisolbl.md 1, review_aisolbl N1)"""
    vals = ["FW", "1/500", "1/1", "1/8000", "1/8001", "1/0", "2XF", "1.5xf", "1,5F", "0.1XF", "10XF", "10.1XF", "0XF",
            "XF", "2.XF", "2.55XF", "1/500 #c", "1/500;c", "2XF\tx", "#1/500", " 1/500", "1 / 500", "", "abc", "1/12a",
            "1/99999999999", "100XF", "1.0XF", "01/500", "1/0500", "0010XF"]
    n = 0
    for v in vals:
        cfg = {"AISO_STD": v}
        got = check(e, 0, cfg, typ=5, f100=5000)
        maiso_own = AI.parse_ref(AI.trim(v) or "FW") is not None
        assert (got is not None) == maiso_own, (v, got)
        n += 1
    return f"Regel-Erkennung Anzeige == MAISO: {n} Regelwerte, eigener Text genau bei eigener MAISO-Regel (gemeinsamer Parser)"


def selftest_integration(img):
    """MALBL im Image 2.06 mit dem echten MODC2-Getter und Block (INI per mod_boot_load), Platz im echten Block"""
    import build_stage_cfg as CFG
    n = 0
    cases = [(b"AISO_SLOW = 1XF\nAISO_STD = 1.5XF\nAISO_FAST = 1/500\n", {0xFF: "1/50s", 0: "1/75s", 1: "1/500s"}),
             (b"AISO_STD = 1/250 # fest\nLOG=0\n", {0xFF: None, 0: "1/250s", 1: None}),
             (b"AISO = 0\nAISO_STD = 1/250\n", {0xFF: None, 0: None, 1: None}),
             (b"aiso_fast = 2xf\n", {0xFF: None, 0: None, 1: "1/100s"}),
             (None, {0xFF: None, 0: None, 1: None}),
             ((ROOT / "sdcard/MODCFG.INI").read_bytes(), {0xFF: "1/50s", 0: "1/75s", 1: "1/500s"})]
    for ini, exp in cases:
        sy = CFG.Sys(img)
        if ini is not None:
            sy.files["D:\\MODCFG.INI"] = bytearray(ini)
        assert sy.load() == ("N" if ini is None else "O")
        e = Emu(img, real_cfg=sy)
        e.setup(typ=5, f100=5000)
        e.new_widget()
        if ini is not None:
            b = sy.blk()
            assert e.rd(b + SLOT_OFF, 0x20) == bytes(0x20), "res nicht genullt"
        for val in (0xFF, 0, 1, 0, 0xFF, 1, 1):
            e.hook(val)
            if exp[val] is None:
                firmware(e, val)
            else:
                own(e, exp[val])
            n += 1
        if ini is not None:                                # Block-Kopf und Eintraege unberuehrt
            assert sy.rd32(sy.blk()) == BLK_MAGIC and sy.rd32(sy.blk() + 4) == sy.blk()
            for line in ini.decode("latin-1").splitlines():
                if "=" in line and not line.lstrip().startswith(("#", ";")):
                    k, v = (x.strip() for x in line.split("=", 1))
                    assert sy.gs(k.encode())[1].decode("latin-1") == v, (k, v)
        assert sy.irq == 0 and not sy.handles
    return f"Integration: {n} Hookaufrufe im Image 2.06 mit echtem MODC2 (4 INIs, sdcard/MODCFG.INI, ohne INI), Platz im echten Block"


def main():
    global BLK_SIZE
    ap = argparse.ArgumentParser()
    ap.add_argument("--quick", action="store_true")
    ap.add_argument("--entries", action="store_true")
    ap.add_argument("--check", action="store_true")
    a = ap.parse_args()
    code, sym = build()
    res = entries(code)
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
    import build_stage_cfg as CFG
    BLK_SIZE = CFG.BLK_SIZE
    img = image206(res)
    built = ROOT / "build/fwdc230b_dec_s206.bin"
    if built.exists():                              # Emulator-Image == apply_patch-Image (bis aufs Ausgleichswort)
        bd = built.read_bytes()
        diff = [i for i in range(0, 0x01000000, 4) if bd[i:i + 4] != img[i:i + 4]]
        assert [ROM + i for i in diff] in ([], [0x020001F0]), [hex(ROM + i) for i in diff[:8]]
        print("Image: Emulator-Image == build/fwdc230b_dec_s206.bin (ausser Ausgleichswort 0x020001F0)")
    print(selftest_fw())
    print(selftest_audit(code, sym))
    e = Emu(img)
    print(selftest_contract(e))
    print(selftest_positions(e))
    print(selftest_restore(e))
    print(selftest_lens(e))
    print(selftest_pointers(e))
    print(selftest_consistency(e))
    print(selftest_format(e, a.quick))
    if not a.quick:
        print(selftest_fmt_direct(code, sym))
    print(f"Invariante M1 (Schreibhook): {e.inv_checks} Schreibzugriffe auf t+0x90/t+0xac, nie unsere Zeile mit Modus != 1")
    assert e.inv_checks > 1000
    print(f"Stack (GUI-Task, ab Hookstelle): max {e.depth} B an Firmware-Aufrufen; je Ziel " +
          ", ".join(f"{k} {v}" for k, v in sorted(e.dk.items())))
    print(selftest_integration(img))
    print(f"MALBL: {len(code)} B @0x{LB_ADDR:08X} (Slot {LB_SLOT:#x}); RAM MODC2-Block +0x{SLOT_OFF:02X}..+0x{SLOT_OFF + 0x1F:02X}; "
          f"Selbsttests 2.06 OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
