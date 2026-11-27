#!/usr/bin/env python3
"""
build_stage_c5c.py — Stufe 1.92 (Rueckweg 1.93): 1.90 + Brennweite fuer manuelle Objektive in der UI.
Notiz: notes/stage_focal.md. Die Stufe 1.90 (build_stage_c5b.py, tools/c5/c5_menu2.c) bleibt unveraendert nachbaubar.

Gegenueber 1.90:
  - C5 bekommt eine achte Zeile "SR BRENNW: nnMM" (Wippe links/rechts = Setting 0x94 -/+, Verlauf des Original-Dialogs
    wird mitgefuehrt). Acht Zeilen im 43er-Raster statt sieben im 48er.
  - Live View zeigt bei Objektiv ohne eigene Brennweitenmeldung (Typ 0..2) "nnmm" im Textfeld 0x011020cb (ab Werk nur "Debug Mode").

  C5DAT3    0x02AF0000  wie C5DAT2, vtable-Kopie mit den Adressen aus C5C3
  C5C3      0x02AF0800  C-Blob tools/c5/c5_menu3.c (c5_build, c5_event, c5_focus, c5_tab5, lvf_stub, lvf_text)
  C5GRP3    0x02AF1C00  GUI-Gruppe 0x1410 mit 8 Zeilen (der Platz 0x02AF0400 von C5GRP bleibt leer)
  HC5M1..4  wie HC5N1..4, Ziel c5_tab5 aus C5C3
  HLVF      0x0230CDDC  beq 0x0230cef4 -> beq lvf_stub (Nicht-Debug-Zweig der Debug-Text-Funktion des LV-Screens)
  unveraendert aus 1.90: C5F, HC5F, TABP/TABK/TABPD/TABKD, C5G und die Schalter-Hooks G*, CAVEBWA4

  PYTHONPATH=build/pytools:build/pylib python3 tools/cave/build_stage_c5c.py [--entries|--check]
"""
import argparse, struct, sys, tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT / "tools/cave"))
sys.path.insert(0, str(ROOT / "tools"))
import build_stage12 as s12                     # noqa: E402
import build_stage_eye2 as e2                   # noqa: E402
import build_stage_c5 as C5                     # noqa: E402
import build_stage_c5b as B                     # noqa: E402
import c5_gates as G                            # noqa: E402

ROM, DEC, w32, rom, FW, run = C5.ROM, C5.DEC, C5.w32, C5.rom, C5.FW, C5.run
PAGE, STORE, CAMOBJ, TABCTX, SP0 = C5.PAGE, C5.STORE, C5.CAMOBJ, C5.TABCTX, C5.SP0
CAVE = C5.CAVE
TXT_FIVE, TXT_DASH, VT_COPY = B.TXT_FIVE, B.TXT_DASH, B.VT_COPY
GROUP, GROUP_SLOT = CAVE + 0x1C00, 0x600
C5C_ADDR, C5C_SLOT = B.C5C_ADDR, B.C5C_SLOT
CAVE_END = CAVE + 0x2200
SCREEN, RES_C5, RES_TEST = C5.SCREEN, C5.RES_C5, C5.RES_TEST
SET_ID, SET_OFF = C5.SET_ID, C5.SET_OFF
N_ROWS, N_SW, ROW_FOC, PITCH = 8, 7, 7, 43
ROW_Y = lambda i: 80 + PITCH * i
INV, ROW_TEXT, ROW_BITS = B.INV, B.ROW_TEXT, B.ROW_BITS
CPAGES = B.CPAGES
R_ICON, R_FIVE, R_TABFOCUS, R_LINE_L, R_LINE_R = B.R_ICON, B.R_FIVE, B.R_TABFOCUS, B.R_LINE_L, B.R_LINE_R
FIVE_X, FIVE_Y, FIVE_SLOT_X, TAB_X = B.FIVE_X, B.FIVE_Y, B.FIVE_SLOT_X, B.TAB_X

ROWC = lambda i: 0x003 + i if i < 6 else 0x030 + 4 * (i - 6)
ROWT = lambda i: 0x00F + 3 * i if i < 6 else 0x031 + 4 * (i - 6)
ROWB = lambda i: 0x010 + 3 * i if i < 6 else 0x032 + 4 * (i - 6)
ROWI = lambda i: 0x011 + 3 * i if i < 6 else 0x033 + 4 * (i - 6)

# Brennweite: Setting 0x94 (Index), Tabelle Index -> mm, Verlauf des Dialogs "Input Focal Length"
FOC_ID, FOC_N, FOC_TAB, FOC_MRU = 0x94, 38, 0x02A56196, 9
FOC_MM = [8, 10, 12, 15, 18, 20, 24, 28, 30, 35, 40, 45, 50, 55, 65, 70, 75, 85, 100, 120, 135, 150, 180, 200, 250, 300,
          350, 400, 450, 500, 550, 600, 700, 800, 1000, 1200, 1600, 2000]
BANK_TAB = 0x02A52680                           # u16[id][8]: Bank -> Speicherbank (FUN_024b14c4)
MRU_OFF = 0x14 + 0x108                          # store + 0x14 + 0x108 + i (FUN_026fddbc), Spiegel *(store+0xc) + 0x108 + i
RAW_MRU, RAW_MRUB = (0x02700E50, 0x02700E84), (0x026FDDBC, 0x026FDDD4)

# Live View: Debug-Text-Funktion des LV-Screens (Tail-Call aus FUN_02314d68 @0x02314f40)
LV_FN, LV_FN_END = 0x0230CD88, 0x0230CF54
HLVF_ADDR, LV_TAIL = 0x0230CDDC, 0x0230CEF4
LV_BUILD, LV_BUILD_END = 0x02319940, 0x02322FD0
RES_LVT, RES_LVT2 = 0x011020CB, 0x011020CC      # Typ-8-Textfelder "Debug Mode" / "SysParaID=..."
LV_POS = (16, 368)
FW_LV = dict(lens=0x026F5038, low=0x026F7214, sprintf=0x0270BEC0, dbgobj=0x02704458, dbgget=0x02707128, memcpy=0x02712898)
VT_TEXT8 = 0x02A622A0                           # vtable der Typ-8-Textklasse (FUN_0278ec0c)
FONT_GET, FONT_PTR = 0x0297C4D0, 0x4040B114     # vt[0xcc]: return *(0x4040b114)
RAW_TEXT = [(0x0270B4BC, 0x0270B534), (0x02832100, 0x02832574), (0x0285A2D8, 0x0285A2E0), (0x0270AA64, 0x0270AA6C),
            (FONT_GET, FONT_GET + 12)]

VERSIONS = {92: "1.90 + Brennweite fuer manuelle Objektive: Zeile auf C5, Anzeige im Live View",
            93: "Rollback 13r nach Stufe 1.92"}


def cond_b(frm, to, cond):
    i = bytearray(C5.b_insn(frm, to))
    i[3] = (i[3] & 0x0F) | (cond << 4)
    return bytes(i)


def group_entries():
    _, gt = B.find_group(0x140F)
    _, g4 = B.find_group(0x140D)
    ent = {}
    for n in (0, 1, 2, 9, 0xA, 0xB, 0x21, 0x22):
        ent[n] = gt[n]
    assert all(gt[n] == (0x16, 0, 0, 0) for n in range(0, 10))
    assert gt[0x18][0] == 7 and gt[0x18][2:] == (3, 0)
    assert gt[0x10] == (0xB, 0x1D, 0x02800003, 0x30) and gt[0x11] == (1, 0x19D, 3, 0)
    for i in range(N_ROWS):
        ent[ROWC(i)] = gt[3]
        ent[ROWT(i)] = (7, TXT_DASH, 3, 0)                     # Text setzt c5_label (FUN_0270b4bc)
        ent[ROWB(i)] = (0xB, 0x1D, 0x02800003, PITCH)          # Markierungsbalken 640 x 43 (Original 640 x 48)
        ent[ROWI(i)] = gt[0x11]
    for i, en in enumerate(B.tab_icons()):
        ent[R_ICON + i] = en
    ent[R_FIVE] = (7, TXT_FIVE, 3, 0)
    assert gt[0xE] == (0xB, 0x1D, 0x01400003, 0x30)
    ent[R_TABFOCUS] = (0xB, 0x1D, 0x00300003, 0x30)
    assert g4[0xF] == g4[0x10] == (0xA, 0x2A, 0x00100003, 2)
    ent[R_LINE_L], ent[R_LINE_R] = g4[0xF], g4[0x10]
    assert len(ent) == len({RES_C5 + n for n in ent})
    out = b"".join(struct.pack("<5I", RES_C5 + n, *ent[n]) for n in sorted(ent))
    return out + bytes(20), ent


def build_c():
    elf = Path(tempfile.mkdtemp()) / "c5.elf"
    # -Os: mit -O2 (wie C5C2) waere der Blob 4319 B und passte nicht in den Slot vor C5G (0x1000); -g, weil zig bei -Os
    # sonst die Symboltabelle entfernt (die Debug-Abschnitte landen nicht im Blob)
    e2.zig("cc", *e2.CFLAGS, "-Os", "-g", str(C5.C5_DIR / "c5_menu3.c"), "-o", str(elf), "-T", str(C5.C5_DIR / "c5_menu3.ld"),
           "-Wl,--gc-sections", "-Wl,--entry=c5_build", "-Wl,-u,c5_tab5", "-Wl,-u,c5_event", "-Wl,-u,c5_focus",
           "-Wl,-u,lvf_stub", "-Wl,-u,lvf_text", capture=True)
    d = elf.read_bytes()
    alloc, syms = e2.elf_symbols(d)
    assert [a[0] for a in alloc] == [".text"] and alloc[0][1] == C5C_ADDR, alloc
    shoff, = struct.unpack_from("<I", d, 0x20)
    shentsize, shnum, _ = struct.unpack_from("<HHH", d, 0x2E)
    secs = [struct.unpack_from("<IIIIIIIIII", d, shoff + i * shentsize) for i in range(shnum)]
    t = [s for s in secs if s[2] & 2 and s[3] == C5C_ADDR][0]
    code = d[t[4]:t[4] + t[5]]
    sym = {n: v for n, v, *_ in syms}
    assert sym["c5_build"] == C5C_ADDR and len(code) <= C5C_SLOT, (hex(sym["c5_build"]), len(code))
    for f in ("c5_event", "c5_focus", "c5_tab5", "lvf_stub", "lvf_text"):
        assert C5C_ADDR <= sym[f] < C5C_ADDR + len(code) and sym[f] % 4 == 0, f
    return code, sym


def version_entries():
    out = {}
    for n, d in VERSIONS.items():
        out[f"VN{n}A"] = (0x0200011C, b"\x0c", bytes([n]), f"Binaeres Versionsfeld KopieA: 1.{n} ({d})")
        out[f"VN{n}B"] = (0x0202001C, b"\x0c", bytes([n]), f"Binaeres Versionsfeld KopieB: 1.{n}")
        out[f"V{n}A"] = (0x02000166, b"12", str(n).encode(), f"ASCII KopieA: Menue 'Ver:1.{n}'")
        out[f"V{n}B"] = (0x02020066, b"12", str(n).encode(), f"ASCII KopieB: 1.{n}")
    return out


def build_all():
    code, sym = build_c()
    dat = B.data_blob(sym)
    grp, ent = group_entries()
    assert len(grp) <= GROUP_SLOT and len(dat) == B.DAT_SIZE
    e = {
        "C5DAT3": (CAVE, b"\xff" * len(dat), dat,
                   "Daten Menueseite C5 (1.92): wie C5DAT2, vtable-Kopie mit c5_build/c5_focus/c5_event aus C5C3"),
        "C5C3": (C5C_ADDR, b"\xff" * len(code), code,
                 "C-Blob 1.92 (zig, tools/c5/c5_menu3.c): wie C5C2, dazu Zeile 8 'SR BRENNW' (links/rechts = Setting 0x94 "
                 "-/+ mit Verlauf des Original-Dialogs), 8 Zeilen im 43er-Raster, lvf_stub/lvf_text (Brennweite im Live View)"),
        "C5GRP3": (GROUP, b"\xff" * len(grp), grp,
                   "GUI-Gruppe 0x1410 (1.92): wie C5GRP, aber 8 Zeilen und Markierungsbalken 640x43"),
        "HLVF": (HLVF_ADDR, cond_b(HLVF_ADDR, LV_TAIL, 0), cond_b(HLVF_ADDR, sym["lvf_stub"], 0),
                 "LV-Screen, Debug-Text-Funktion 0x0230cd88: 'beq 0x0230cef4' (kein Debug-Modus) -> 'beq lvf_stub' (C5C3): "
                 "bei Objektivtyp 0..2 (keine Brennweite vom Objektiv, FUN_026f5038) 'nnmm' (Setting 0x94) ins Textfeld 0x011020cb, sonst wie Original"),
    }
    for (name, gid, hook), n in zip(CPAGES, "1234"):
        e[f"HC5M{n}"] = (hook, C5.bl_insn(hook, FW["add_child"]), C5.bl_insn(hook, sym["c5_tab5"]),
                         f"Aufbau {name} (Gruppe {gid:#x}): wie HC5N{n}, Ziel c5_tab5 aus C5C3")
    e.update(version_entries())
    return e, code, sym, ent


def blob_patches(e):
    from apply_patch import PATCHES
    return [(e[k][0], e[k][2]) for k in ("C5DAT3", "C5GRP3", "C5C3")] + [(PATCHES["C5F"][0], PATCHES["C5F"][2])]


def alias(e):
    """Schluesselnamen von 1.90, damit die unveraenderten Selbsttests aus build_stage_c5b laufen."""
    a = dict(e)
    a.update(C5DAT2=e["C5DAT3"], C5GRP=e["C5GRP3"], C5C2=e["C5C3"])
    for n in "1234":
        a[f"HC5N{n}"] = e[f"HC5M{n}"]
    return a


# ---------------------------------------------------------------------------
# Selftests
# ---------------------------------------------------------------------------
def vlog_hook(log):
    """Code-Hook: jeden 'blx/bx <reg>' in das Fake-vtable-Fenster mit r0..r3 und [sp] festhalten (C5.run merkt sich nur r0)."""
    from unicorn import UC_HOOK_CODE
    from unicorn.arm_const import UC_ARM_REG_R0, UC_ARM_REG_SP
    def add(uc):
        def h(u, a, s, _):
            i, = struct.unpack("<I", bytes(u.mem_read(a, 4)))
            if i & 0x0FFFFFD0 == 0x012FFF10:
                t = u.reg_read(UC_ARM_REG_R0 + (i & 15))
                if C5.VCALL <= t < C5.VCALL + 0x8000:
                    r = [u.reg_read(UC_ARM_REG_R0 + k) for k in range(4)]
                    log.append((t - C5.VCALL, r[0], r[1], r[2], r[3]))
        uc.hook_add(UC_HOOK_CODE, h)
    return add


def selftest_fw(e):
    msg = B.selftest_fw(e)
    assert rom(CAVE, CAVE_END - CAVE) == b"\xff" * (CAVE_END - CAVE), "Cave belegt"
    a = s12.asm
    # Brennweite: Tabelle, Index -> mm, Verlauf
    tab = list(struct.unpack_from(f"<{FOC_N}H", DEC, FOC_TAB - ROM))
    assert tab == FOC_MM and len(tab) == FOC_N and tab == sorted(set(tab)) and tab[-1] < 10000, tab
    assert w32(0x026EF19C) == FOC_TAB and rom(0x026EEC70, 16) == a("ldr r0, [pc, #0x524]\nadd r0, r0, r1, lsl #1\nldrh r0, [r0]\nbx lr", 0)
    assert rom(0x026EECA8, 4) == a("cmp r2, #0x26", 0)                         # FUN_026eec80: 38 Eintraege
    # Original-Setter FUN_02700f08: Setting 0x94 (Bank 0xff) + Verlauf; Dialog-Commit FUN_023cc49c endet mit Sprung dorthin
    assert rom(0x02700F18, 16) == a("mov r3, #0xff\nmov r2, r6\nmov r1, #0x94", 0) + C5.bl_insn(0x02700F24, FW["set_put"])
    assert rom(0x02700F60, 4) == a("cmp r4, #9", 0)
    assert rom(0x02700E7C, 8) == a("add r0, r0, #0x14", 0) + C5.b_insn(0x02700E80, 0x026FDDC8)
    assert rom(0x026FDDBC, 24).hex() == "020080e00811c0e51eff2fe1010080e00801d0e51eff2fe1", "MRU-Zugriff store+0x108+i"
    assert rom(0x023CAEE0, 8) == a("mov r1, #0", 0) + C5.bl_insn(0x023CAEE4, 0x026FC2D4)   # Dialog: aktueller Wert = Verlauf[0]
    # API-Setter prueft idx <= 0x25
    assert rom(0x0286BB9C, 4) == a("cmp r1, #0x25", 0)
    # LV: Debug-Text-Funktion
    assert rom(0x02314F40, 4) == C5.b_insn(0x02314F40, LV_FN), "Tail-Call aus FUN_02314d68"
    assert rom(LV_FN, 4) == a("push {r4, r5, r6, r7, r8, r9, r10, r11, lr}", 0) and rom(LV_FN + 12, 4) == a("sub sp, sp, #0x2c", 0)
    assert (w32(0x0230D190), w32(0x0230D194)) == (RES_LVT, RES_LVT2)
    assert rom(0x0230CDB0, 28) == a("mov r0, #0\nmov r7, r0\nmov r4, r0\nmov r5, r0\nmov r11, r0\nmov r10, r0\nstr r0, [sp, #0x28]", 0)
    assert rom(0x0230CDD0, 16) == C5.bl_insn(0x0230CDD0, FW["cam_of"]) + C5.bl_insn(0x0230CDD4, FW["debug"]) + \
        a("cmp r0, #0", 0) + cond_b(HLVF_ADDR, LV_TAIL, 0)
    assert rom(LV_TAIL, 44) == a("ldr r0, [r8]\nmov r1, r7\nmov r2, r4\nldr r3, [r0, #0x58]\nmov r0, r8\nblx r3\n"
                                 "ldr r0, [r8]\nldr r1, [sp, #0x28]\nldr r2, [r0, #0xc]\nmov r0, r8\nblx r2", 0)
    assert rom(0x0230CEC0, 20) == a("mov r0, #6", 0) + C5.bl_insn(0x0230CEC4, 0x0270BB6C) + a("rsb r0, r0, #0\nmov r11, #1\nsxth r4, r0", 0)
    assert rom(0x0270BB6C, 12) == a("ubfx r0, r0, #0, #12\nlsl r0, r0, #4\nbx lr", 0) or \
        rom(0x0270BB6C, 8) == rom(FW["row"], 8), "FUN_0270bb6c = (n & 0xfff) << 4"
    assert rom(0x0230CEA4, 4) == C5.bl_insn(0x0230CEA4, FW_LV["low"]) and rom(0x0230CEB0, 8) == a("ldrb r0, [r6, #0x137]\ncmp r0, #1", 0)
    assert rom(0x0230CDE0, 28) == a("ldrb r0, [r6, #0xf0]\ncmp r0, #1\ncmpne r0, #5", 0) + cond_b(0x0230CDEC, LV_TAIL, 1) + \
        a("ldrb r0, [r6, #0xf1]\ncmp r0, #0", 0) + cond_b(0x0230CDF8, LV_TAIL, 1)
    # Objektivtyp: GUI-Getter FUN_026f5038 = Item 1 der Objektivdaten [cam+0x38]; FUN_026ec798 (Brennweite aus dem
    # Objektiv, mm*100) liest ebenfalls Item 1 und liefert fuer Typ 0/1/2 und fuer Code < 0x40 den Wert 0
    assert rom(0x026F5030, 8) == a("ldr r0, [r0, #0x38]", 0) + C5.b_insn(0x026F5034, 0x026EB860)
    assert rom(0x026F5054, 16) == C5.bl_insn(0x026F5054, 0x026F5030) + a("mov r1, #1\nmov r0, sp", 0) + \
        C5.bl_insn(0x026F5060, 0x026EBA08)
    assert rom(0x026EC7D4, 4) == a("mov r1, #1", 0) and rom(0x026EC7E4, 4) == a("and r4, r0, #0xff", 0)
    assert rom(0x026EC8CC, 8) == a("cmp r5, #0x40\nmovlo r0, #0", 0)
    assert rom(FW["cam_of"], 8) == a("ldr r0, [r0, #0xb4]\nbx lr", 0)
    # Textfeld: Ressource Typ 8, Klasse, Font-Getter, Glyph-Vektor
    res = [struct.unpack_from("<5I", DEC, x - ROM) for x in range(0x0297D4D8, 0x0297E4DC, 20)]
    assert [r[1:] for r in res if r[0] in (RES_LVT, RES_LVT2)] == [(8, 0, 3, 0)] * 2
    assert w32(0x0278F0DC) == VT_TEXT8 and w32(VT_TEXT8 + 0xCC) == FONT_GET and w32(VT_TEXT8 + 0xC) == 0x0270AA6C
    assert w32(VT_TEXT8 + 0x58) == 0x0270AD54
    assert rom(FONT_GET, 12) == a("ldr r0, [pc, #4]\nldr r0, [r0]\nbx lr", 0) and w32(FONT_GET + 12) == FONT_PTR
    assert rom(0x0270B4C8, 8) == a("add r0, r0, #0x20", 0) + C5.bl_insn(0x0270B4CC, 0x02832554)
    assert rom(0x0270B4D4, 20) == a("ldr r0, [r5]\nldr r1, [r0, #0xcc]\nmov r0, r5\nblx r1", 0) + C5.bl_insn(0x0270B4E4, 0x0285A2D8)
    assert rom(0x02832554, 28) == a("add r1, r0, #4\nstr lr, [sp, #-4]!\nmov r3, r0\nldm r1, {r1, r2}", 0) + \
        C5.bl_insn(0x02832564, 0x028322A8) + a("ldr r0, [r3, #4]\nstr r0, [r3, #8]", 0)
    return msg + "; Brennweitentabelle/-Setter/-Verlauf, LV-Debug-Text-Funktion, Textklasse Typ 8 wie angenommen"


def selftest_lv_layout():
    """Aufbau des LV-Screens emulieren: Lage der beiden Textfelder (vt+0x40: Layout, x, y) und ihr Elternknoten."""
    log = []
    st = run(LV_BUILD, LV_BUILD, LV_BUILD_END, pre=lambda uc, st: vlog_hook(log)(uc))
    obj = {c[4]: c[1] for c in st["calls"] if c[0] == FW["widget"]}
    pos = {}
    for off, r0, r1, r2, r3 in log:
        if off == 0x40 and obj.get(r0) in (RES_LVT, RES_LVT2):
            pos.setdefault(obj[r0], []).append((r1, r2, r3))
    assert pos == {RES_LVT: [(0, *LV_POS), (1, *LV_POS)], RES_LVT2: [(0, *LV_POS), (1, *LV_POS)]}, pos
    par = [obj[c[1]] for c in st["calls"] if c[0] == FW["add_child"] and obj.get(c[2]) == RES_LVT]
    assert par == [0x01102000], par
    return f"LV-Aufbau: Textfeld 0x011020cb in den Layouts 0/1 bei {LV_POS}, Kind der Wurzel 0x01102000"


def exp_build():
    W = lambda n, x, y: ("widget", n, x, y)
    wid = [W(0, 0, 0), W(1, 0, 0), W(2, 0, 0), W(9, 0, 0), W(0xA, 0, 64), W(0xB, 0, 428), W(R_LINE_L, 0, 46),
           W(R_LINE_R, 704, 46), W(R_FIVE, FIVE_X, FIVE_Y), W(R_TABFOCUS, FIVE_SLOT_X, 0), W(0x21, 16, 432), W(0x22, 112, 432)]
    wid += [W(R_ICON + i, x, 0) for i, x in enumerate(TAB_X)]
    child = [(1, 0xA), (1, 0xB), (1, R_LINE_L), (1, R_LINE_R)] + [(2, R_ICON + i) for i in range(10)] + [(2, R_FIVE)]
    focus = [(2, R_TABFOCUS)]
    for i in range(N_ROWS):
        y = ROW_Y(i)
        wid += [W(ROWC(i), 0, 0), W(ROWT(i), 16, y - 2), W(ROWB(i), 0, y), W(ROWI(i), 0x260, y - 2)]
        child.append((ROWC(i), ROWT(i)))
        focus += [(ROWC(i), ROWB(i)), (ROWC(i), ROWI(i))]
    child += [(9, 0x21), (9, 0x22), (0, 1), (0, 2)] + [(0, ROWC(i)) for i in range(N_ROWS)] + [(0, 9)]
    chain = [2] + [ROWC(i) for i in range(N_ROWS)]
    link = []
    for i, n in enumerate(chain):
        link += [("link", n, chain[i - 1], 0x1E), ("link", n, chain[(i + 1) % len(chain)], 0x1F)]
    return wid, child, focus, link


text_at = B.text_at


def foc_text(idx):
    return "SR BRENNW: " + (f"{FOC_MM_ALL[idx]}MM" if idx < FOC_N else "-")


FOC_MM_ALL = list(struct.unpack_from(f"<{FOC_N}H", DEC, FOC_TAB - ROM))


def foc_off(bank=3):
    """Byte-Offset von Setting 0x94 im Store fuer die laufende Bank (FUN_024b14c4: Tabelle [id][bank])."""
    eff, = struct.unpack_from("<H", DEC, BANK_TAB + FOC_ID * 16 + bank * 2 - ROM)
    return 0x14 + 0x588 + eff * 0x418 + FOC_ID


def selftest_build(e, sym, ent):
    orig = C5.norm_build(run(C5.ORIG_BUILD, C5.ORIG_BUILD, C5.ORIG_BUILD_END)["calls"], RES_TEST)
    ow = {c[1]: c[2:] for c in orig if c[0] == "widget"}
    wid, child, focus, link = exp_build()
    ew = {c[1]: c[2:] for c in wid}
    for n in (0, 1, 2, 9, 0xA, 0xB, 0x21, 0x22):               # Flaeche, Kopf, Fuss: Lage wie FUN_024ac3bc
        assert ow[n] == ew[n], (hex(n), ow[n], ew[n])
    assert ow[ROWT(0)] == (16, 80) and ow[ROWB(0)] == (0, 80) and ow[ROWI(0)] == (0x260, 80)   # Original: Zeile 1 bei y = 80
    # Raster: Zeile 1 beginnt wie im Original, die letzte endet vor der Fusslinie; Balkenhoehe = Raster
    assert ROW_Y(0) == 80 and ROW_Y(N_ROWS - 1) + PITCH <= ew[0xB][1], "Zeile 8 reicht in die Fusslinie"
    assert all(ent[ROWB(i)][3] == PITCH and ent[ROWB(i)][2] >> 16 == 640 for i in range(N_ROWS))
    assert len({ROWC(i) for i in range(N_ROWS)} | {ROWT(i) for i in range(N_ROWS)} | {ROWB(i) for i in range(N_ROWS)} |
               {ROWI(i) for i in range(N_ROWS)}) == 4 * N_ROWS
    n = 0
    fo = foc_off()
    for val, idx in ((0, 12), (1, 0), (2, 37), (4, 38), (8, 0xFF), (0x10, 20), (0x20, 1), (0x40, 33), (0x7F, 34), (0xFF, 5),
                     (0x80, 36), (0x55, 18)):
        def pre(uc, st, val=val, idx=idx):
            uc.mem_write(CAMOBJ + 0xC, struct.pack("<I", STORE))
            uc.mem_write(STORE + SET_OFF, bytes([val]))
            uc.mem_write(STORE + 0x23C8, bytes([3]))
            uc.mem_write(STORE + fo, bytes([idx]))
        log = []
        ret = {FW["cam"]: lambda r, s, st: CAMOBJ,
               FW["find"]: lambda r, s, st: (log.append(("find", r[0], r[1])), st["newobj"]())[1],
               FW["set_text"]: lambda r, s, st: log.append(("text", text_at(st["uc"], r[1]))) or 0}
        st = run(sym["c5_build"], C5C_ADDR, C5C_ADDR + C5C_SLOT, blob_patches(e), pre=pre, ret=ret,
                 raw=[C5.RAW_GET, C5.RAW_RD, C5.RAW_BANK])
        got = {}
        for c in C5.norm_build(st["calls"], RES_C5):
            got.setdefault(c[0], []).append(c)
        assert set(got) == {"begin", "group", "widget", "child", "focus", "link", "root"}, sorted(got)
        assert got["group"] == [("group", 0x50070000, GROUP)] and got["begin"] == [("begin", PAGE)], got["group"]
        assert sorted(got["widget"]) == sorted(wid), sorted(set(got["widget"]) ^ set(wid))
        assert [c[1:] for c in got["child"]] == child, got["child"]
        assert [c[1:] for c in got["focus"]] == focus, got["focus"]
        assert sorted(got["link"]) == sorted(link)
        assert got["root"] == [("root", PAGE + 0xC, 0)]
        exp = []
        for i in range(N_SW):
            off = ((val ^ INV) >> i) & 1
            exp += [("find", PAGE, RES_C5 + ROWT(i)), ("text", ROW_TEXT[i][off])]
        exp += [("find", PAGE, RES_C5 + ROWT(ROW_FOC)), ("text", foc_text(idx))]
        assert log == exp, (val, idx, log)
        n += 1
    assert {c[1] for c in wid} == set(ent), sorted({c[1] for c in wid} ^ set(ent))
    for t in [x for ab in ROW_TEXT for x in ab] + [foc_text(i) for i in range(FOC_N)]:
        assert len(t) < 24 and all(c == " " or c == ":" or c.isdigit() or "A" <= c <= "Z" for c in t), t
    assert max(len(foc_text(i)) for i in range(FOC_N)) < 20, "buf[20] in c5_label"
    assert max(len(f"{v}mm") for v in FOC_MM_ALL) < 8, "buf[8] in lvf_text"
    return (f"c5_build: {len(wid)} Widgets, {len(child)} Kinder, {len(focus)} Fokus-Widgets; Kopf/Fuss wie FUN_024ac3bc, "
            f"{N_ROWS} Zeilen von y={ROW_Y(0)} bis {ROW_Y(N_ROWS - 1) + PITCH} (Fusslinie 428); Texte fuer {n} Zustaende")


def selftest_event(e, sym):
    """c5_event gegen FUN_024acc9c (alles ausser links/rechts auf einer Zeile), Schalter je Zeile, Brennweitenzeile."""
    fo = foc_off()

    def mk(focus, nxt, store_val=0, log=None, idx=12, mru=None):
        def pre(uc, st):
            uc.mem_write(PAGE + 0xD4, struct.pack("<I", focus))
            uc.mem_write(PAGE + 0xB4, struct.pack("<I", CAMOBJ))
            uc.mem_write(PAGE + 200, struct.pack("<I", TABCTX))
            uc.mem_write(PAGE + 0xC4, struct.pack("<I", 0x40270000))
            uc.mem_write(CAMOBJ + 0xC, struct.pack("<I", STORE))
            uc.mem_write(STORE + SET_OFF, bytes([store_val]))
            uc.mem_write(STORE + 0x23C8, bytes([3]))
            uc.mem_write(STORE + fo, bytes([idx]))
            uc.mem_write(STORE + MRU_OFF, bytes(mru or [idx] + [0] * 8))
        ret = {FW["tab_next"]: lambda r, s, st: st["calls"].append((FW["tab_next"], r[0], r[1], r[2], r[3], s[0], s[1], s[2])) or nxt,
               FW["goto"]: lambda r, s, st: st["calls"].append((FW["goto"], r[0], r[1], r[2], r[3], s[0], s[1])) or 0,
               FW["debug"]: lambda r, s, st: st["calls"].append((FW["debug"],)) or 0x77,
               FW["dial_group"]: lambda r, s, st: st["calls"].append((FW["dial_group"], r[0], r[1])) or 0x55,
               FW["page_back"]: lambda r, s, st: st["calls"].append((FW["page_back"], r[0], r[1])) or 1,
               FW["cam"]: lambda r, s, st: CAMOBJ,
               FW["find"]: lambda r, s, st: (log.append(("find", r[0], r[1])), st["newobj"]())[1],
               FW["set_text"]: lambda r, s, st: log.append(("text", text_at(st["uc"], r[1]))) or 0,
               FW["set_put"]: lambda r, s, st: (log.append(("put", r[0], r[1], r[2], r[3])),
                                                st["uc"].mem_write(STORE + (SET_OFF if r[1] == SET_ID else fo),
                                                                   bytes([r[2] & 0xFF])))[0] or 0,
               0x02700E7C: lambda r, s, st: st["uc"].mem_read(STORE + MRU_OFF + r[1], 1)[0],
               0x02700E50: lambda r, s, st: (log.append(("mru", r[0], r[1], r[2])),
                                             st["uc"].mem_write(STORE + MRU_OFF + r[2], bytes([r[1] & 0xFF])))[0] or 0}
        return pre, ret
    n = 0
    args = (0x1234, 0x5678)
    lo, hi = C5C_ADDR, C5C_ADDR + C5C_SLOT
    rawev = [(C5.ORIG_EVENT, C5.ORIG_EVENT_END)]
    rawget = rawev + [C5.RAW_GET, C5.RAW_RD, C5.RAW_BANK]
    for ev in range(0x41):
        for nxt in (0, 0x3D):
            for fo_, fc in ((RES_TEST + 2, RES_C5 + 2), (RES_TEST + 3, RES_C5 + ROWC(0)), (RES_TEST + 8, RES_C5 + ROWC(6)),
                            (RES_TEST + 8, RES_C5 + ROWC(ROW_FOC))):
                if ev == 0x21 and fo_ != RES_TEST + 2:
                    continue
                if ev == 0x20 and fc == RES_C5 + ROWC(ROW_FOC):
                    continue
                pre, ret = mk(fo_, nxt)
                a = run(C5.ORIG_EVENT, C5.ORIG_EVENT, C5.ORIG_EVENT_END, args=(PAGE, ev) + args, pre=pre, ret=ret)
                log = []
                pre, ret = mk(fc, nxt, log=log)
                b = run(sym["c5_event"], lo, hi, blob_patches(e), args=(PAGE, ev) + args, pre=pre, ret=ret, raw=rawev)
                assert C5.norm_event(a["calls"], 0x46) == C5.norm_event(b["calls"], SCREEN), (hex(ev), hex(fc))
                assert log == [], (hex(ev), hex(fc), log)
                n += 1
    t = 0
    for i in range(N_SW):
        for val in (0, 1 << i, 0x7F, 0xFF, 0x80, 0x2A, 0x55):
            log = []
            pre, ret = mk(RES_C5 + ROWC(i), 0x3D, val, log)
            st = run(sym["c5_event"], lo, hi, blob_patches(e), args=(PAGE, 0x21) + args, pre=pre, ret=ret, raw=rawget)
            new = val ^ (1 << i)
            off = ((new ^ INV) >> i) & 1
            assert st["calls"] == [], st["calls"]
            assert log == [("put", STORE, SET_ID, new, 0), ("find", PAGE, RES_C5 + ROWT(i)), ("text", ROW_TEXT[i][off])], (i, val, log)
            assert ROW_BITS[i] == 1 << i
            t += 1
    # Brennweitenzeile: alle Indizes, beide Richtungen, mit Verlauf
    f = 0
    for idx in list(range(FOC_N)) + [38, 0x80, 0xFF]:
        for ev in (0x20, 0x21):
            for mru in ([idx & 0xFF, 3, 4, 5, 6, 7, 8, 9, 10], [idx & 0xFF] + [0] * 8, [20, 21, 22, 23, 24, 25, 26, 27, 28],
                        [idx & 0xFF, 1, 2, 11, 12, 13, 14, 36, 37]):
                log = []
                pre, ret = mk(RES_C5 + ROWC(ROW_FOC), 0x3D, 0x15, log, idx=idx & 0xFF, mru=mru)
                st = run(sym["c5_event"], lo, hi, blob_patches(e), args=(PAGE, ev) + args, pre=pre, ret=ret, raw=rawget)
                new = 0 if idx >= FOC_N else ((idx + 1) % FOC_N if ev == 0x21 else (idx - 1) % FOC_N)
                assert st["calls"] == [], st["calls"]
                exp = [("put", STORE, FOC_ID, new, 0xFF)]
                m = list(mru)
                if m[0] != new:
                    if new in m[1:]:
                        j = m.index(new, 1)
                        exp.append(("mru", STORE, m[0], j))
                        m[j] = m[0]
                    exp.append(("mru", STORE, new, 0))
                    m[0] = new
                exp += [("find", PAGE, RES_C5 + ROWT(ROW_FOC)), ("text", foc_text(new))]
                assert log == exp, (idx, ev, mru, log, exp)
                uc = st["uc"]
                assert list(uc.mem_read(STORE + MRU_OFF, 9)) == m and uc.mem_read(STORE + fo, 1)[0] == new
                assert m[0] == new and (sorted(m) == sorted(mru) or sorted(m[1:]) == sorted(mru[1:]))
                assert uc.mem_read(STORE + SET_OFF, 1)[0] == 0x15                # Schalter-Byte unberuehrt
                f += 1
    for fx in (RES_C5 + 9, RES_C5 + 0x38, RES_C5 + R_FIVE, 0, RES_TEST + 3, RES_C5 + ROWT(0), RES_C5 + ROWT(ROW_FOC),
               RES_C5 + ROWB(ROW_FOC)):
        for ev in (0x20, 0x21):
            log = []
            pre, ret = mk(fx, 0x3D, 0, log)
            st = run(sym["c5_event"], lo, hi, blob_patches(e), args=(PAGE, ev) + args, pre=pre, ret=ret, raw=rawev)
            assert st["calls"] == [] and log == [], (hex(fx), st["calls"], log)
    for fx in (RES_C5 + 3, RES_C5 + ROWC(ROW_FOC)):            # Store-Zeiger 0 -> nichts
        for ev in (0x20, 0x21):
            log = []
            pre, ret = mk(fx, 0x3D, 0, log)
            pre2 = lambda uc, st, pre=pre: (pre(uc, st), uc.mem_write(CAMOBJ + 0xC, bytes(4)))
            st = run(sym["c5_event"], lo, hi, blob_patches(e), args=(PAGE, ev) + args, pre=pre2, ret=ret)
            assert st["calls"] == [] and log == [], log
    return (f"c5_event: {n} Faelle aufrufgleich mit FUN_024acc9c (Screen 0x68 statt 0x46); Schalter {t} Faelle; Brennweite "
            f"{f} Faelle (alle Indizes, links/rechts mit Umlauf, Verlauf[0] = Setting 0x94, kein Wert geht doppelt ein); "
            f"fremder Fokus/Store 0 -> nichts")


def selftest_real_setter(e, sym):
    """Schalter und Brennweite mit den ECHTEN Settern/Gettern: nur die erwarteten Bytes in Store und Spiegel aendern sich."""
    MIRROR = 0x40400000
    fo = foc_off()
    assert fo != SET_OFF and not (MRU_OFF <= fo < MRU_OFF + 9) and not (MRU_OFF <= SET_OFF < MRU_OFF + 9)
    val, idx, mru = 0, 12, [12, 20, 13, 0, 0, 0, 0, 0, 0]
    steps = [(i, 0x21) for i in range(N_SW)] + [(ROW_FOC, 0x21), (ROW_FOC, 0x21), (0, 0x21), (ROW_FOC, 0x20), (ROW_FOC, 0x20),
                                                (ROW_FOC, 0x20), (6, 0x21), (ROW_FOC, 0x21)]
    for i, ev in steps:
        snap = {}

        def pre(uc, st, i=i, val=val, idx=idx, mru=tuple(mru)):
            uc.mem_write(PAGE + 0xD4, struct.pack("<I", RES_C5 + ROWC(i)))
            uc.mem_write(CAMOBJ + 0xC, struct.pack("<I", STORE))
            uc.mem_write(STORE + 0xC, struct.pack("<I", MIRROR))
            uc.mem_write(STORE + 0x23C8, bytes([3]))
            uc.mem_write(STORE + 0x23CC, struct.pack("<I", 0x40260000))
            for base, d in ((STORE, 0), (MIRROR, 0x14)):
                uc.mem_write(base + SET_OFF - d, bytes([val]))
                uc.mem_write(base + fo - d, bytes([idx]))
                uc.mem_write(base + MRU_OFF - d, bytes(mru))
            snap["a"] = bytes(uc.mem_read(STORE, 0x4000)), bytes(uc.mem_read(MIRROR, 0x4000))
        ret = {FW["cam"]: lambda r, s, st: CAMOBJ, FW["find"]: lambda r, s, st: st["newobj"](),
               FW["set_text"]: lambda r, s, st: 0}
        st = run(sym["c5_event"], C5C_ADDR, C5C_ADDR + C5C_SLOT, blob_patches(e), args=(PAGE, ev, 0, 0), pre=pre, ret=ret,
                 raw=[C5.RAW_PUT, C5.RAW_GET, C5.RAW_RD, C5.RAW_WR, C5.RAW_BANK, RAW_MRU, RAW_MRUB])
        uc = st["uc"]
        assert st["calls"] == [], [tuple(hex(x) if isinstance(x, int) else x for x in c) for c in st["calls"]]
        b = bytes(uc.mem_read(STORE, 0x4000)), bytes(uc.mem_read(MIRROR, 0x4000))
        want = {}
        if i == ROW_FOC:
            new = (idx + (1 if ev == 0x21 else -1)) % FOC_N
            m = list(mru)
            if new in m[1:]:
                m[m.index(new, 1)] = m[0]
            m[0] = new
            want[fo] = new
            for k in range(9):
                if m[k] != mru[k]:
                    want[MRU_OFF + k] = m[k]
            idx, mru = new, m
        else:
            val ^= 1 << i
            want[SET_OFF] = val
        for which, d in ((0, 0), (1, 0x14)):
            ch = {k + d: b[which][k] for k in range(0x4000) if snap["a"][which][k] != b[which][k]}
            assert ch == want, (i, ev, which, ch, want)
    return (f"echte Setter (FUN_02700e84, FUN_02700e50): {len(steps)} Schritte, je genau die erwarteten Bytes in Store und "
            f"Spiegel (Schalter store+{SET_OFF:#x}, Brennweite store+{fo:#x}, Verlauf store+{MRU_OFF:#x}..); Ende {idx} = "
            f"{FOC_MM_ALL[idx]} mm, Verlauf {mru[:3]}")


def selftest_reg(e, sym):
    """Gruppe 0x1410 wird nur angemeldet, wenn ihr Zeiger fehlt (wie 1.90, mit der neuen Gruppenadresse)."""
    BLD, LST = 0x50070000, 0x50071000
    g4 = B.find_group(0x140D)[0]
    n = 0
    for lst, want in (([], 1), ([GROUP], 0), ([g4, GROUP], 0), ([g4], 1), ([g4, B.GROUP_OLD], 1)):
        def pre(uc, st, lst=lst):
            uc.mem_write(LST, struct.pack(f"<{len(lst) + 1}I", *lst, GROUP))
            uc.mem_write(BLD + 4, struct.pack("<II", LST, LST + 4 * len(lst)))
            uc.mem_write(CAMOBJ + 0xC, struct.pack("<I", STORE))
            uc.mem_write(STORE + 0x23C8, bytes([3]))
        ret = {FW["cam"]: lambda r, s, st: CAMOBJ, FW["find"]: lambda r, s, st: st["newobj"](), FW["set_text"]: lambda r, s, st: 0}
        st = run(sym["c5_build"], C5C_ADDR, C5C_ADDR + C5C_SLOT, blob_patches(e), pre=pre, ret=ret,
                 raw=[C5.RAW_GET, C5.RAW_RD, C5.RAW_BANK])
        reg = [c for c in st["calls"] if c[0] == FW["builder_group"]]
        assert len(reg) == want and all(c[1:3] == (BLD, GROUP) for c in reg), (lst, reg)
        assert len([c for c in st["calls"] if c[0] == FW["widget"]]) == 22 + 4 * N_ROWS
        n += 1
    return f"Gruppen-Anmeldung: {n} Listen -> c5_build meldet genau dann an, wenn der Zeiger fehlt"


# --- Live View ---------------------------------------------------------------------------------------------------------
W8, W9, VTW, FONT, FTAB, GBUF = 0x50080000, 0x50080100, 0x50081000, 0x50082000, 0x50083000, 0x50084000
GLYPH = lambda c: 0xF0000000 + 7 * (ord(c) - 0x20)


def lv_run(e, sym, patched, f0, f1, dbg, manual, idx, low, p137, shown=None, w8null=False):
    """Debug-Text-Funktion 0x0230cd88 emulieren. Liefert (Fremdaufrufe, vcalls, Text im Feld, set_text-Aufrufe)."""
    from unicorn import UC_HOOK_CODE
    vlog, texts, lensq = [], [], []
    fo = foc_off()

    def pre(uc, st):
        uc.mem_write(PAGE + 0xB4, struct.pack("<I", CAMOBJ))
        uc.mem_write(PAGE + 0xF0, bytes([f0, f1]))
        uc.mem_write(PAGE + 0x137, bytes([p137]))
        uc.mem_write(CAMOBJ + 0xC, struct.pack("<I", STORE))
        uc.mem_write(STORE + 0x23C8, bytes([3]))
        uc.mem_write(STORE + fo, bytes([idx]))
        for i in range(0, 0x400, 4):
            uc.mem_write(VTW + i, struct.pack("<I", FONT_GET if i == 0xCC else C5.VCALL + i))
        uc.mem_write(FONT_PTR, struct.pack("<I", FONT))
        uc.mem_write(FONT + 4, struct.pack("<I", FTAB))
        uc.mem_write(FTAB, b"".join(struct.pack("<I", 0xF0000000 + 7 * i) for i in range(96)))
        for w, buf in ((W8, GBUF), (W9, GBUF + 0x400)):
            g = [GLYPH(c) for c in (shown or "")] if w == W8 else []
            uc.mem_write(buf, struct.pack(f"<{len(g)}I", *g) if g else b"")
            uc.mem_write(w, struct.pack("<I", VTW))
            uc.mem_write(w + 0x20, struct.pack("<IIII", 0, buf, buf + 4 * len(g), buf + 0x200))
            uc.mem_write(w + 0x1C, b"\0")
        vlog_hook(vlog)(uc)

        def h(u, a, s, _):
            if a == FW["set_text"]:
                from unicorn.arm_const import UC_ARM_REG_R0, UC_ARM_REG_R1
                texts.append((u.reg_read(UC_ARM_REG_R0), text_at(u, u.reg_read(UC_ARM_REG_R1))))
        uc.hook_add(UC_HOOK_CODE, h)
    ret = {FW["find"]: lambda r, s, st: (st["calls"].append((FW["find"], r[0], r[1])),
                                        {RES_LVT: 0 if w8null else W8, RES_LVT2: W9}[r[1]])[1],
           FW["debug"]: lambda r, s, st: st["calls"].append((FW["debug"],)) or dbg,
           FW_LV["lens"]: lambda r, s, st: lensq.append(("lens", r[0])) or manual,
           FW_LV["low"]: lambda r, s, st: (lensq if patched and not dbg else st["calls"]).append(("low", r[0])) or low,
           0x0270BB6C: lambda r, s, st: (r[0] & 0xFFF) << 4}
    patches = (blob_patches(e) + [(HLVF_ADDR, e["HLVF"][2])]) if patched else []
    raw = RAW_TEXT + [C5.RAW_GET, C5.RAW_RD, C5.RAW_BANK] + ([(C5C_ADDR, C5C_ADDR + C5C_SLOT)] if patched else [])
    st = run(LV_FN, LV_FN, LV_FN_END, patches, pre=pre, ret=ret, raw=raw)
    uc = st["uc"]
    beg, end = struct.unpack("<II", bytes(uc.mem_read(W8 + 0x24, 8)))
    glyphs = list(struct.unpack(f"<{(end - beg) // 4}I", bytes(uc.mem_read(beg, end - beg))))
    calls = [c for c in st["calls"] if c[0] != "vcall"]
    return calls, vlog, glyphs, texts, lensq, uc.mem_read(W8 + 0x1C, 1)[0]


def selftest_lvf(e, sym):
    """HLVF/lvf_stub/lvf_text gegen die Original-Funktion ueber alle Zustaende."""
    n = shown_n = same_n = 0
    for f0 in (0, 1, 2, 3, 4, 5, 6):
        for f1 in (0, 1):
            for dbg in (0, 1):
                for manual in (0, 1, 2, 3, 4, 7, 0xFF):       # Objektivtyp
                    for idx in (0, 12, 20, 37, 38, 0xFF):
                        for low, p137 in ((0, 0), (1, 0), (0, 1), (0, 2), (1, 1)):
                            a = lv_run(e, sym, False, f0, f1, dbg, manual, idx, low, p137)
                            b = lv_run(e, sym, True, f0, f1, dbg, manual, idx, low, p137)
                            show = (not dbg) and f0 in (1, 5) and f1 == 0 and manual <= 2 and idx < FOC_N
                            if not show:
                                # Aufrufe, vtable-Aufrufe samt Argumenten, Textfeld und Dirty-Flag wie im Original
                                assert a[:4] == b[:4] and a[5] == b[5], (f0, f1, dbg, manual, idx, low, p137, a, b)
                                if dbg:
                                    assert b[4] == [], b[4]                    # Debug-Zweig: lvf_text laeuft nicht
                                n += 1
                                continue
                            up = low == 1 or p137 == 1
                            txt = f"{FOC_MM_ALL[idx]}mm"
                            assert a[0] == b[0], (a[0], b[0])                  # find x2, debug
                            vn = lambda v: [x[:4] if x[0] == 0x58 else x[:3] for x in v]   # vt+0x58(w, an, dy), vt+0xc(w, zeigen)
                            assert vn(a[1]) == [(0x58, W8, 0, 0), (0xC, W8, 0), (0x58, W9, 0, 0), (0xC, W9, 0)], a[1]
                            v = vn(b[1])
                            assert v == [(0x58, W8, 1, 0xFFFFFFA0) if up else (0x58, W8, 0, 0), (0xC, W8, 1), (0x58, W9, 0, 0),
                                         (0xC, W9, 0)], v
                            assert b[2] == [GLYPH(c) for c in txt] and b[3] == [(W8, txt)] and b[5] == 1
                            assert b[4] == [("lens", CAMOBJ), ("low", CAMOBJ)], b[4]
                            # zweiter Lauf mit schon gesetztem Text: kein set_text, kein Dirty-Flag
                            c = lv_run(e, sym, True, f0, f1, dbg, manual, idx, low, p137, shown=txt)
                            assert vn(c[1]) == v and c[2] == b[2] and c[3] == [] and c[5] == 0, c
                            same_n += 1
                            # anderer/laengerer/kuerzerer alter Text -> neu setzen
                            for old in ("Debug Mode", txt[:-1], txt + "m", "8mm" if txt != "8mm" else "10mm"):
                                d = lv_run(e, sym, True, f0, f1, dbg, manual, idx, low, p137, shown=old)
                                assert d[2] == b[2] and d[3] == [(W8, txt)] and d[5] == 1, (old, d)
                            shown_n += 1
    # Feld nicht gefunden (Original wuerde bei 0x0230cef4 ohnehin abstuerzen): lvf_text fasst es nicht an
    st_calls = []
    def pre(uc, st):
        uc.mem_write(PAGE + 0xB4, struct.pack("<I", CAMOBJ))
        uc.mem_write(PAGE + 0xF0, bytes([1, 0]))
    r = run(sym["lvf_text"], C5C_ADDR, C5C_ADDR + C5C_SLOT, blob_patches(e), args=(PAGE, 0), pre=pre,
            ret={FW_LV["lens"]: lambda r, s, st: st_calls.append(1) or 0})
    assert r["r0"] == 0 and r["calls"] == [] and st_calls == []
    for cam in (0,):
        r = run(sym["lvf_text"], C5C_ADDR, C5C_ADDR + C5C_SLOT, blob_patches(e), args=(PAGE, W8),
                pre=lambda uc, st: uc.mem_write(PAGE + 0xF0, bytes([1, 0])))
        assert r["r0"] == 0 and r["calls"] == []
    # Stub: Befehlsfolge
    stub = rom_blob(e, sym["lvf_stub"], 40)
    exp = s12.asm("mov r0, r6\nmov r1, r8", 0) + C5.bl_insn(sym["lvf_stub"] + 8, sym["lvf_text"]) + \
        s12.asm("cmp r0, #0\nmovne r1, #1\nstrne r1, [sp, #0x28]\ncmp r0, #2\nmoveq r7, #1\nmvneq r4, #95", 0) + \
        C5.b_insn(sym["lvf_stub"] + 36, LV_TAIL)
    assert stub == exp, stub.hex()
    return (f"HLVF: {n} Zustaende ohne Anzeige = Original (Aufrufe, vtable-Argumente, Textfeld, Dirty-Flag; Debug-Zweig "
            f"unberuehrt); {shown_n} mit Anzeige (Text 'nnmm', show 1, Versatz 0 bzw. -96, uebriges wie Original); "
            f"{same_n} Wiederholungen ohne set_text; Stub bytegenau")


def rom_blob(e, addr, n):
    a, _, code, _ = e["C5C3"]
    return code[addr - a:addr - a + n]


def selftest_layout(e):
    from apply_patch import PATCHES
    keep = ["C5F", "C5G", "HC5F", "TABP", "TABK", "TABPD", "TABKD", "CAVEBWA4"] + list(G.build(PATCHES)[0])
    spans = [(a, a + len(n), k) for k, (a, o, n, d) in e.items() if not k.startswith("V")]
    spans += [(PATCHES[k][0], PATCHES[k][0] + len(PATCHES[k][2]), k) for k in dict.fromkeys(keep)]
    spans.sort()
    for (a0, a1, k0), (b0, b1, k1) in zip(spans, spans[1:]):
        assert a1 <= b0, (k0, k1)
    d = (ROOT / "build/fwdc230b_dec_s90.bin").read_bytes()
    for k, (a, o, n, _) in e.items():
        if k.startswith("V"):
            continue
        got = d[a - ROM:a - ROM + len(o)]
        if k in ("C5DAT3", "C5C3") or k.startswith("HC5M"):
            old = {"C5DAT3": "C5DAT2", "C5C3": "C5C2"}.get(k, "HC5N" + k[-1])
            assert d[a - ROM:a - ROM + len(PATCHES[old][2])] == PATCHES[old][2], k        # 1.90 hat dort den Vorgaenger
        else:
            assert got == o, k                                 # HLVF: Original; C5GRP3: Cave frei
    assert d[CAVE + 0x1C00 - ROM:CAVE_END - ROM] == b"\xff" * (CAVE_END - CAVE - 0x1C00)
    # C5G und die Schalter-Stubs sind unveraendert aus 1.90 (Builder-Ausgabe == PATCHES)
    for k, v in G.build(PATCHES)[0].items():
        assert tuple(PATCHES[k][:3]) == tuple(v[:3]), k
    return ("Layout: Patches ueberlappungsfrei (mit C5F, C5G, G*, CAVEBWA4 aus 1.90); in 1.90 ist 0x02AF1C00..21FF frei, "
            "0x0230CDDC original; C5G/G* unveraendert")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--entries", action="store_true")
    ap.add_argument("--check", action="store_true")
    a = ap.parse_args()
    res, code, sym, ent = build_all()
    if a.entries:
        for k, (addr, orig, new, desc) in res.items():
            o = f'b"\\xff"*{len(orig)}' if orig == b"\xff" * len(orig) and len(orig) > 1 else \
                (f'bytes.fromhex("{orig.hex()}")' if len(orig) > 2 else repr(orig))
            n = f'bytes.fromhex("{new.hex()}")' if len(new) > 2 else repr(new)
            print(f'    "{k}": (0x{addr:08X}, {o}, {n},\n             "{desc}"),')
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
    al = alias(res)
    B.GROUP_OLD = B.GROUP
    B.GROUP, B.CAVE_END = GROUP, CAVE_END                      # die 1.90-Selbsttests mit der neuen Gruppenadresse fahren
    print(selftest_fw(res))
    print(selftest_lv_layout())
    print(selftest_layout(res))
    print(selftest_build(res, sym, ent))
    print(selftest_event(res, sym))
    print(selftest_real_setter(res, sym))
    print(B.selftest_factory(al))
    print(B.selftest_focus(al, sym))
    print(B.selftest_tabs(al))
    print(B.selftest_tab5(al, sym))
    print(selftest_reg(res, sym))
    print(selftest_lvf(res, sym))
    print(f"C5C3: {len(code)} B @0x{C5C_ADDR:08X} (Slot {C5C_SLOT:#x}), c5_event @0x{sym['c5_event']:08X}, c5_tab5 "
          f"@0x{sym['c5_tab5']:08X}, lvf_stub @0x{sym['lvf_stub']:08X}, lvf_text @0x{sym['lvf_text']:08X}; "
          f"C5GRP3 {len(res['C5GRP3'][2])} B @0x{GROUP:08X}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
