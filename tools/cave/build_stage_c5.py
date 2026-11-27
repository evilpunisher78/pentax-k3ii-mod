#!/usr/bin/env python3
"""
build_stage_c5.py — Stufe 1.88 (Rueckweg 1.89): 1.86 + eigene Menueseite "C5" hinter C4 mit dem Schalter
"B&W-Hebel an/aus". Notiz: notes/stage_c5menu.md.

  C5DAT     0x02AF0000  Daten: Zeilentexte, Kopftext, Tab-Listen, Stringzeile, vtable-Kopie, GUI-Gruppe 0x1410
  C5F       0x02AF0380  Factory-Stub: Screen 0x68 = Objekt der TEST-MODE-Klasse mit eigener vtable
  C5T/HC5T  0x02AF03A0 / 0x024AEC60  FUN_024aec54: Debug-Tab-Liste auch, wenn RAM-Byte 0x40409518 == 1 (Zeile 2)
  C5C       0x02AF0400  C-Blob tools/c5/c5_menu.c (Seitenaufbau c5_build, Tastenhandler c5_event)
  HC5F      0x026D90F0  Screen-Factory FUN_026d8f00, Sprungtabelle Eintrag 0x68: b default -> b C5F
  TABP/TABK   0x024AF9AC / 0x024AECD4  Tab-Liste normal: 14 Seiten (RAM) -> 15 Seiten (C5DAT), ... C4, C5
  TABPD/TABKD 0x024AF9A8 / 0x024AECCC  Tab-Liste Debug: 15 -> 16 Seiten (... TEST MODE, C1..C4, C5)
  CAVEBWA3  0x02AA4080  wie CAVEBWA, aber Setting 0x151 (Bank 0) == 1 -> Hebel aus (Movie bleibt Movie)

  PYTHONPATH=build/pytools:build/pylib python3 tools/cave/build_stage_c5.py [--entries|--check]
Image 88 = Stufe 86 mit CAVEBWA3 statt CAVEBWA + C5-Patches, Version 1.88; 13r89 = Stufe 13 mit 1.89.
"""
import argparse, struct, sys, tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT / "tools/cave"))
sys.path.insert(0, str(ROOT / "tools"))
import build_stage12 as s12                     # noqa: E402
import build_stage_eye2 as e2                   # noqa: E402
import build_stage_bw as BW                     # noqa: E402

ROM = 0x02000000
C5_DIR = ROOT / "tools/c5"
DEC = (ROOT / "build/fwdc230b_dec.bin").read_bytes()


def w32(a, d=DEC):
    return struct.unpack_from("<I", d, a - ROM)[0]


def rom(a, n, d=DEC):
    return d[a - ROM:a - ROM + n]


# ---------------------------------------------------------------------------
# Adressen
# ---------------------------------------------------------------------------
CAVE = 0x02AF0000
TXT_ON, TXT_OFF, TXT2_ON, TXT2_OFF, HDR_STR = CAVE + 0x00, CAVE + 0x18, CAVE + 0x30, CAVE + 0x48, CAVE + 0x60
TAB_N, TAB_D = CAVE + 0x70, CAVE + 0x80
STR_ROW = CAVE + 0x90                              # 21 Zeiger (Kopftext je Sprache)
VT_COPY = CAVE + 0xE8                              # 2 Kopfwoerter + vtable
GROUP = CAVE + 0x1D8                               # GUI-Gruppe 0x1410
C5F_ADDR, C5F_SLOT = CAVE + 0x380, 0x20
C5T_ADDR, C5T_SLOT = CAVE + 0x3A0, 0x20
C5C_ADDR, C5C_SLOT = CAVE + 0x400, 0x800
DAT_SIZE = 0x380
HC5T_ADDR = 0x024AEC60                             # FUN_024aec54: ldmia r5,{r3,r4} (param_6 = Debug, param_7 = Gruppe)
DBG_FLAG = 0x40409518                              # altes RAM-Tab-Listen-Byte 0 (Bootwert 0x37); 1 = Debug-Seite an

SCREEN = 0x68                                      # freie Screen-ID (Factory-Default)
FACTORY_TAB, FACTORY_COMMON = 0x026D8F50, 0x026DA178
HC5F_ADDR = FACTORY_TAB + 4 * SCREEN
ALLOC, TEST_CTOR, TEST_OBJ_SIZE = 0x02712828, 0x024AC2FC, 0xE8
VT_TEST, VT_TEST_END = 0x02A5ABD0, 0x02A5ACB4      # vtable der TEST-MODE-Seite (Eintraege bis 0x02A5ACB0)
VT_SLOT_BUILD, VT_SLOT_EVENT, VT_SLOT_FOCUS = 0x02A5AC5C - VT_TEST, 0x02A5ACA4 - VT_TEST, 0xBC
ORIG_FOCUS, ORIG_FOCUS_END = 0x024ACC20, 0x024ACC98
ORIG_BUILD, ORIG_BUILD_END, ORIG_EVENT, ORIG_EVENT_END = 0x024AC3BC, 0x024ACC20, 0x024ACC9C, 0x024ACECC
GROUP_TEST = 0x029B5B4C                            # Gruppe 0x140f
RES_TEST, RES_C5 = 0x0140F000, 0x01410000
ROW_TESTMODE = 0x02E4B69C                          # Stringzeile 0x37a "TEST MODE"
LATIN_COLS = list(range(0, 8)) + list(range(14, 20))
TABP, TABPD, TABK, TABKD = 0x024AF9AC, 0x024AF9A8, 0x024AECD4, 0x024AECCC
TAB_NORMAL = bytes([0x37, 0x38, 0x39, 0x3A, 0x3B, 0x3C, 0x3D, 0x3E, 0x3F, 0x40, 0x41, 0x42, 0x43, 0x44, SCREEN])
TAB_DEBUG = bytes([0x37, 0x38, 0x39, 0x3A, 0x3B, 0x3C, 0x3D, 0x3E, 0x3F, 0x40, 0x46, 0x41, 0x42, 0x43, 0x44, SCREEN])
N_ROWS = 2
ROW_TEXT_ON, ROW_TEXT_OFF, HEADER = b"BW HEBEL: AN", b"BW HEBEL: AUS", "C5 EXTRAS"
ROW2_TEXT_ON, ROW2_TEXT_OFF = b"DEBUG SEITE: AN", b"DEBUG SEITE: AUS"

# Einstellung: ID 0x151, Bank 0 -> Byte store + 0x14 + 0x588 + 0*0x418 + 0x151 (FUN_02701ef4 / FUN_026fe5bc)
SET_ID = 0x151
SET_OFF = 0x14 + 0x588 + SET_ID
CAM_GUARD, CAM_OBJ = 0x4041D890, 0x40483F7C        # Singleton FUN_026f1708 (Literale 0x026f1c0c / 0x026f1c10)
CAVE_BWA = BW.CAVE_BWA

FW = dict(page_begin=0x026D5FE4, builder=0x02709124, builder_group=0x0270916C, widget=0x0270A1B8,
          add_child=0x027085E4, add_focus=0x02707B48, link=0x02707B80, set_root=0x026FEF1C, find=0x026D60E8,
          set_text=0x0270B4BC, cam=0x026F1708, set_get=0x02701EF4, set_put=0x02700E84, event_orig=ORIG_EVENT,
          debug=0x026FCEEC, dial_group=0x026FF660, tab_next=0x024AEC54, goto=0x026D5FF0, page_back=0x026D6024,
          tree=0x026DA5D4, cam_of=0x026DA5E4, focus_of=0x026CBCBC, tabctx_of=0x024B17D8,
          col=0x0270B29C, row=0x0270B2A8)

VERSIONS = {88: "1.86 + Menueseite C5 mit Schalter B&W-Hebel an/aus",
            89: "Rollback 13r nach Stufe 1.88"}


# ---------------------------------------------------------------------------
# Daten
# ---------------------------------------------------------------------------
def group_entries():
    """Kopie der benoetigten Eintraege der Gruppe 0x140f mit Gruppen-ID 0x1410; Kopftext -> eigene Stringzeile,
    Zeilentext -> ASCII-Typ 7 (Textsetter FUN_0270b4bc, wie die Zeilen 'Icon Test' usw. derselben Seite)."""
    need = [0, 1, 2] + [3 + i for i in range(N_ROWS)] + [9, 0xA, 0xB, 0xC, 0xD, 0xE]
    for i in range(N_ROWS):
        need += [0xF + 3 * i, 0x10 + 3 * i, 0x11 + 3 * i]
    need += [0x21, 0x22]
    out = b""
    for n in sorted(need):
        rid, t, v, t2, v2 = struct.unpack_from("<5I", DEC, GROUP_TEST + 20 * n - ROM)
        assert rid == RES_TEST + n, hex(rid)
        if n == 0xD:
            assert (t, v) == (3, ROW_TESTMODE)
            v = STR_ROW
        if n >= 0xF and n < 0x21 and (n - 0xF) % 3 == 0:
            assert t in (3, 7)
            t, v = 7, (TXT_ON, TXT2_OFF)[(n - 0xF) // 3]
        out += struct.pack("<5I", RES_C5 + n, t, v, t2, v2)
    return out + bytes(20)                                     # Abschluss (ResID 0)


def data_blob(sym):
    d = bytearray(b"\xff" * DAT_SIZE)

    def put(a, b):
        d[a - CAVE:a - CAVE + len(b)] = b
    for a, t in ((TXT_ON, ROW_TEXT_ON), (TXT_OFF, ROW_TEXT_OFF), (TXT2_ON, ROW2_TEXT_ON), (TXT2_OFF, ROW2_TEXT_OFF)):
        assert len(t) < 0x18 and all(c == 0x20 or c == 0x3A or 0x30 <= c <= 0x39 or 0x41 <= c <= 0x5A for c in t), t
        put(a, t.ljust(0x18, b"\0"))
    put(HDR_STR, bytes((ord(c) - 0x1E) & 0xFF for c in HEADER).ljust(16, b"\0"))
    put(TAB_N, TAB_NORMAL.ljust(16, b"\0"))
    put(TAB_D, TAB_DEBUG)
    row = [w32(ROW_TESTMODE + 4 * c) for c in range(21)]
    for c in LATIN_COLS:
        row[c] = HDR_STR
    put(STR_ROW, struct.pack("<21I", *row))
    vt = bytearray(rom(VT_TEST - 8, VT_TEST_END - VT_TEST + 8))
    struct.pack_into("<I", vt, 8 + VT_SLOT_BUILD, sym["c5_build"])
    struct.pack_into("<I", vt, 8 + VT_SLOT_EVENT, sym["c5_event"])
    struct.pack_into("<I", vt, 8 + VT_SLOT_FOCUS, sym["c5_focus"])
    put(VT_COPY, bytes(vt))
    g = group_entries()
    assert GROUP + len(g) <= CAVE + DAT_SIZE and VT_COPY + len(vt) <= GROUP and STR_ROW + 84 <= VT_COPY
    put(GROUP, g)
    return bytes(d)


# ---------------------------------------------------------------------------
# Assembler
# ---------------------------------------------------------------------------
def src_factory():
    """Sprungziel des Factory-Tabelleneintrags 0x68 (r4 = Screen-Manager, r5 = ID). Wie der Fall 0x46
    (0x026D95B4: mov r0,#0xe8; bl alloc; bl ctor; str r0,[r4,#0x118]; b common), plus eigene vtable."""
    return f"""
    mov   r0, #{TEST_OBJ_SIZE:#x}
    bl    {ALLOC:#x}
    bl    {TEST_CTOR:#x}
    ldr   r1, vt
    str   r1, [r0]
    str   r0, [r4, #{4 * SCREEN:#x}]
    b     {FACTORY_COMMON:#x}
vt: .word {VT_COPY + 8:#x}
"""


def src_tabflag():
    """'bl' von 0x024AEC60 (FUN_024aec54, nach push {r4,r5,r6,lr}; r5 = sp+0x14): ersetzte Instruktion
    ldmia r5,{r3,r4} (r3 = Debug-Flag, r4 = Kategoriesprung), dann r3 |= 1, wenn das RAM-Byte DBG_FLAG == 1 ist.
    r5 wird danach vom Original vor dem naechsten Gebrauch neu geladen; die Flags setzt das folgende cmp r4,#0."""
    return f"""
    ldm   r5, {{r3, r4}}
    ldr   r5, flag
    ldrb  r5, [r5]
    cmp   r5, #1
    orreq r3, r3, #1
    bx    lr
flag: .word {DBG_FLAG:#x}
"""


def bl_insn(frm, to):
    off = (to - frm - 8) >> 2
    return struct.pack("<I", 0xEB000000 | (off & 0xFFFFFF))


def src_bwa3():
    """Wie CAVEBWA ('bl' von 0x025391B4: r0 = Schalter-Doppelpuffer, r1 = Mailbox, 10 Byte), aber Movie wird nur dann
    auf Still + Flag umgeschrieben, wenn der Hebel nicht per Menue abgeschaltet ist (Setting 0x151 Bank 0 == 1).
    Kamera-Singleton noch nicht konstruiert oder Store-Zeiger 0 -> Verhalten wie CAVEBWA (Hebel an)."""
    return f"""
    push  {{r4, lr}}
    sub   sp, sp, #0x10
    mov   r4, r0
    ldm   r1, {{r2, r3}}
    ldrh  ip, [r1, #8]
    stm   sp, {{r2, r3}}
    strh  ip, [sp, #8]
    ldrb  r2, [sp, #{BW.SMD_BYTE}]
    tst   r2, #{BW.SMD_MASK}            @ Item 8: 1 = Still
    bne   clear
    ldr   r3, guard
    ldr   r3, [r3]
    tst   r3, #1                        @ Kamera-Singleton konstruiert?
    beq   force
    ldr   r3, cam
    ldr   r3, [r3, #0xc]                @ Settings-Store
    cmp   r3, #0
    beq   force
    ldrb  r3, [r3, #{SET_OFF:#x}]
    cmp   r3, #1                        @ 1 = Hebel aus
    beq   clear
force:
    orr   r2, r2, #{BW.SMD_MASK | BW.BW_FLAG}
    b     store
clear:
    bic   r2, r2, #{BW.BW_FLAG}
store:
    strb  r2, [sp, #{BW.SMD_BYTE}]
    mov   r0, r4
    mov   r1, sp
    bl    {BW.SW_COPY:#x}
    add   sp, sp, #0x10
    pop   {{r4, pc}}
guard: .word {CAM_GUARD:#x}
cam:   .word {CAM_OBJ:#x}
"""


def b_insn(frm, to):
    off = (to - frm - 8) >> 2
    return struct.pack("<I", 0xEA000000 | (off & 0xFFFFFF))


# ---------------------------------------------------------------------------
# C-Blob
# ---------------------------------------------------------------------------
def build_c():
    elf = Path(tempfile.mkdtemp()) / "c5.elf"
    e2.zig("cc", *e2.CFLAGS, str(C5_DIR / "c5_menu.c"), "-o", str(elf), "-T", str(C5_DIR / "c5_menu.ld"),
           "-Wl,--gc-sections", "-Wl,--entry=c5_build", capture=True)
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
    for f in ("c5_event", "c5_focus"):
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
    dat = data_blob(sym)
    c5f = s12.asm(src_factory(), C5F_ADDR)
    bwa3 = s12.asm(src_bwa3(), CAVE_BWA)
    c5t = s12.asm(src_tabflag(), C5T_ADDR)
    assert len(c5f) <= C5F_SLOT and len(bwa3) <= 0x80 and len(c5t) <= C5T_SLOT, (len(c5f), len(bwa3), len(c5t))
    e = {
        "C5DAT": (CAVE, b"\xff" * len(dat), dat,
                  "Daten Menueseite C5 (1.88): Zeilentexte 'BW HEBEL: AN/AUS', 'DEBUG SEITE: AN/AUS', Kopftext 'C5 EXTRAS', Tab-Listen "
                  "(normal 15, Debug 16 Seiten), Stringzeile, vtable-Kopie der TEST-MODE-Seite mit c5_build/c5_focus/c5_event, "
                  "GUI-Gruppe 0x1410"),
        "C5F": (C5F_ADDR, b"\xff" * len(c5f), c5f,
                "Factory-Stub Screen 0x68: alloc 0xe8, Konstruktor FUN_024ac2fc, vtable = C5DAT-Kopie, [r4+0x1a0], "
                "weiter 0x026da178"),
        "C5C": (C5C_ADDR, b"\xff" * len(code), code,
                "C-Blob 1.88 (zig, tools/c5/c5_menu.c): c5_build (Seitenaufbau aus Gruppe 0x1410, zwei Zeilen) und "
                "c5_event (Tab-Wechsel mit Screen 0x68; rechts auf Zeile 1 schaltet Setting 0x151 Bank 0 um, auf Zeile 2 "
                "das RAM-Byte 0x40409518 zwischen 1 und 0)"),
        "C5T": (C5T_ADDR, b"\xff" * len(c5t), c5t,
                "Stub in FUN_024aec54: ldmia r5,{r3,r4}; RAM-Byte 0x40409518 == 1 -> r3 |= 1 (Debug-Tab-Liste mit TEST MODE)"),
        "HC5T": (HC5T_ADDR, bytes.fromhex("180095e8"), bl_insn(HC5T_ADDR, C5T_ADDR),
                 "FUN_024aec54: ldmia r5,{r3,r4} -> bl C5T (Menue C5 'DEBUG SEITE')"),
        "HC5F": (HC5F_ADDR, b_insn(HC5F_ADDR, FACTORY_COMMON), b_insn(HC5F_ADDR, C5F_ADDR),
                 "Screen-Factory FUN_026d8f00, Sprungtabelle Eintrag 0x68 (unbenutzt): b 0x026da178 -> b C5F"),
        "TABP": (TABP, struct.pack("<I", 0x40409518), struct.pack("<I", TAB_N),
                 "FUN_024aec54 Literal Tab-Liste normal: RAM 0x40409518 (14) -> C5DAT (15, ... C4, C5)"),
        "TABK": (TABK, bytes.fromhex("0e40a003"), bytes.fromhex("0f40a003"),
                 "FUN_024aec54: moveq r4,#0xe -> #0xf (Seitenzahl normal)"),
        "TABPD": (TABPD, struct.pack("<I", 0x40409526), struct.pack("<I", TAB_D),
                  "FUN_024aec54 Literal Tab-Liste Debug: RAM 0x40409526 (15) -> C5DAT (16, ... TEST, C1..C4, C5)"),
        "TABKD": (TABKD, bytes.fromhex("0f40a013"), bytes.fromhex("1040a013"),
                  "FUN_024aec54: movne r4,#0xf -> #0x10 (Seitenzahl Debug)"),
        "CAVEBWA3": (CAVE_BWA, b"\xff" * len(bwa3), bwa3,
                     "Stufe 1.88: wie CAVEBWA (Movie -> Still + B&W-Flag), aber nur wenn Setting 0x151 Bank 0 != 1 "
                     "(Menue C5 'BW HEBEL'); Kamera-Singleton 0x4041d890 nicht konstruiert oder Store 0 -> wie CAVEBWA"),
    }
    e.update(version_entries())
    return e, code, sym


# ---------------------------------------------------------------------------
# Emulator (unicorn): Firmware-Funktion oder Blob laufen lassen, alle Aufrufe nach aussen protokollieren
# ---------------------------------------------------------------------------
PAGE, STORE, CAMOBJ, TABCTX = 0x40100000, 0x40300000, 0x40280000, 0x40290000
VT_FAKE, VCALL, RET, SP0 = 0x50080000, 0x60000000, 0x60008000, 0x40F0F000


def run(entry, lo, hi, patches=(), args=(PAGE,), stack=(), pre=None, ret=None, raw=()):
    """Fuehrt Code in [lo, hi) aus. Jeder Sprung nach aussen wird als Aufruf protokolliert und beantwortet
    (ret: {adresse: fn(regs, state) -> r0}); raw = Adressen, die echt ausgefuehrt werden."""
    from unicorn import Uc, UC_ARCH_ARM, UC_MODE_ARM, UC_HOOK_CODE
    from unicorn.arm_const import (UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3, UC_ARM_REG_R4,
                                   UC_ARM_REG_R12, UC_ARM_REG_SP, UC_ARM_REG_LR, UC_ARM_REG_PC)
    uc = Uc(UC_ARCH_ARM, UC_MODE_ARM)
    uc.mem_map(ROM, 0x01100000)
    uc.mem_write(ROM, DEC)
    for a, b in patches:
        uc.mem_write(a, b)
    uc.mem_map(0x40000000, 0x00800000)
    uc.mem_map(0x40F00000, 0x00010000)
    uc.mem_map(0x50000000, 0x00100000)
    uc.mem_map(VCALL, 0x00010000)
    for i in range(0, 0x1000, 4):
        uc.mem_write(VT_FAKE + i, struct.pack("<I", VCALL + i))
    st = {"n": 0, "calls": [], "uc": uc}

    def newobj():
        a = 0x50000000 + st["n"] * 0x100
        st["n"] += 1
        uc.mem_write(a, struct.pack("<I", VT_FAKE))
        return a
    st["newobj"] = newobj
    ret = ret or {}
    R = (UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3)

    def on_code(u, a, s, _):
        try:
            on_code2(u, a)
        except BaseException as ex:                           # Ausnahmen in Hooks gehen sonst verloren
            st["err"] = repr(ex)
            u.emu_stop()

    def on_code2(u, a):
        if lo <= a < hi or a in raw_rng:
            return
        if a == RET:
            u.emu_stop()
            return
        r = [u.reg_read(x) for x in R]
        sp = u.reg_read(UC_ARM_REG_SP)
        assert sp % 8 == 0, f"sp nicht 8-aligned bei Aufruf {a:#x}"
        sk = struct.unpack("<4I", bytes(u.mem_read(sp, 16)))
        if VCALL <= a < VCALL + 0x8000:
            st["calls"].append(("vcall", a - VCALL, r[0]))
            v = 0
        elif a in ret:
            v = ret[a](r, sk, st)
        elif a in (FW["col"], FW["row"]):
            v = (r[0] & 0xFFF) << 4
        elif a == FW["widget"]:
            v = newobj()
            st["calls"].append((a, r[1], r[2], r[3], v))
        elif a == FW["builder"]:
            v = 0x50070000
        elif a == FW["tree"]:
            v = r[0] + 0xC
        elif a == FW["cam_of"]:
            v = struct.unpack("<I", bytes(u.mem_read(r[0] + 0xB4, 4)))[0]
        elif a == FW["focus_of"]:
            v = struct.unpack("<I", bytes(u.mem_read(r[0] + 0xD4, 4)))[0]
        elif a == FW["tabctx_of"]:
            v = struct.unpack("<I", bytes(u.mem_read(r[0] + 200, 4)))[0]
        else:
            st["calls"].append((a, r[0], r[1], r[2], r[3]))
            v = 0
        r1 = 0xDEAD0000                                       # aufrufer-gesicherte Register sind danach Muell
        if isinstance(v, tuple):                              # (r0, r1), z.B. Division mit Rest
            v, r1 = v
        u.reg_write(UC_ARM_REG_R0, v & 0xFFFFFFFF)
        u.reg_write(UC_ARM_REG_R1, r1 & 0xFFFFFFFF)
        for x in (UC_ARM_REG_R2, UC_ARM_REG_R3, UC_ARM_REG_R12):
            u.reg_write(x, 0xDEAD0000)
        u.reg_write(UC_ARM_REG_PC, u.reg_read(UC_ARM_REG_LR))
    raw_rng = set()
    for a, b in raw:
        raw_rng.update(range(a, b, 4))
    uc.hook_add(UC_HOOK_CODE, on_code)
    if pre:
        pre(uc, st)
    regs = list(args) + [0xDEAD0001, 0xDEAD0002, 0xDEAD0003][len(args) - 1:]
    for x, v in zip(R, regs):
        uc.reg_write(x, v)
    uc.reg_write(UC_ARM_REG_R4, 0x44444444)
    sp = SP0 - 4 * len(stack)
    uc.mem_write(sp, struct.pack(f"<{len(stack)}I", *stack)) if stack else None
    uc.reg_write(UC_ARM_REG_SP, sp)
    uc.reg_write(UC_ARM_REG_LR, RET)
    uc.emu_start(entry, RET, count=2_000_000)
    assert "err" not in st, st["err"]
    assert uc.reg_read(UC_ARM_REG_PC) == RET and uc.reg_read(UC_ARM_REG_SP) == sp, \
        f"Ruecksprung/sp: pc {uc.reg_read(UC_ARM_REG_PC):#x} sp {uc.reg_read(UC_ARM_REG_SP):#x} {st.get('err')} {st['calls'][-3:]}"
    assert uc.reg_read(UC_ARM_REG_R4) == 0x44444444, "r4 nicht erhalten"
    st["r0"] = uc.reg_read(UC_ARM_REG_R0)
    return st


# echt ausgefuehrte Firmware-Funktionen (Settings-Getter/-Setter samt Helfern), [Anfang, Ende)
RAW_GET, RAW_RD, RAW_BANK = (0x02701EF4, 0x02701F40), (0x026FE5BC, 0x026FE5D4), (0x024B14C4, 0x024B14D8)
RAW_PUT, RAW_WR = (0x02700E84, 0x02700F08), (0x026FE52C, 0x026FE54C)


def blob_patches(e):
    return [(e[k][0], e[k][2]) for k in ("C5DAT", "C5F", "C5T", "C5C")]


# ---------------------------------------------------------------------------
# Selftests
# ---------------------------------------------------------------------------
def selftest_fw():
    """Annahmen ueber die Firmware 1.12 bytegenau."""
    # Factory: Fall 0x46 und freier Eintrag 0x68
    assert rom(0x026D95B4, 20).hex() == "e800a0e39ae400eb4e4bf7eb180184e5eb0200ea", "Factory Fall 0x46"
    assert rom(FACTORY_TAB + 4 * 0x46, 4) == b_insn(FACTORY_TAB + 4 * 0x46, 0x026D95B4)
    assert rom(HC5F_ADDR, 4) == b_insn(HC5F_ADDR, FACTORY_COMMON), "Screen 0x68 nicht frei"
    assert rom(0x026D8F40, 16).hex() == "bf0055e3006084e005f18f30890400ea", "Factory-Dispatch"
    assert rom(0x026DA178, 8).hex() == "850085e0057194e7", "Factory gemeinsamer Teil liest [r4 + id*4]"
    # Tab-Navigation
    assert (w32(TABP), w32(TABPD)) == (0x40409518, 0x40409526)
    assert rom(0x024AECC8, 16).hex() == "d85c9f150f40a013d45c9f050e40a003", "FUN_024aec54 Listenwahl"
    data_rom = lambda ram: ram - 0x404094B0 + 0x02A84504
    assert rom(data_rom(0x40409518), 14) == TAB_NORMAL[:14] and rom(data_rom(0x40409526), 15) == TAB_DEBUG[:15]
    # Hook HC5T: Prolog sichert lr, r5 wird nach dem ldmia in beiden Pfaden neu geladen bzw. nicht mehr gelesen
    assert rom(0x024AEC54, 24).hex() == "70402de90300a0e114508de2180095e8000054e31400000a", "FUN_024aec54 Prolog"
    # die alten RAM-Listen 0x40409518..0x40409534 haben ausser den beiden Literalen keinen Leser (Literal + movw/movt)
    lit = [a for a in range(ROM, 0x02A80000, 4) if 0x40409518 <= w32(a) <= 0x40409534]
    assert lit == [TABPD, TABP], [hex(a) for a in lit]
    for a in range(ROM, 0x0297C000, 4):
        i = w32(a)
        if (i >> 20) & 0xFF == 0x30 and (i >> 28) != 0xF:                      # movw
            imm = ((i >> 16) & 0xF) << 12 | (i & 0xFFF)
            if 0x9518 <= imm <= 0x9534:
                for b in range(a + 4, a + 20, 4):
                    j = w32(b)
                    assert not ((j >> 20) & 0xFF == 0x34 and (((j >> 16) & 0xF) << 12 | (j & 0xFFF)) == 0x4040 and
                                (j >> 12) & 0xF == (i >> 12) & 0xF), f"movw/movt auf RAM-Tab-Liste @{a:#x}"
    # TEST-MODE-Seite: vtable, Konstruktor, Gruppe
    assert (w32(VT_TEST - 8), w32(VT_TEST - 4)) == (0, 0) and (w32(VT_TEST_END), w32(VT_TEST_END + 4)) == (0, 0)
    assert w32(VT_TEST + VT_SLOT_BUILD) == ORIG_BUILD and w32(VT_TEST + VT_SLOT_EVENT) == ORIG_EVENT
    assert w32(VT_TEST + VT_SLOT_FOCUS) == ORIG_FOCUS
    # uebrige klassenspezifische Eintraege (Review B/M1): Destruktoren, +0x98 Aktivierung, +0xc0 Fokus merken, +0xd8 leer
    assert [w32(VT_TEST + o) for o in (0, 4, 0x98, 0xC0, 0xD8)] == [0x024AC318, 0x024AC31C, 0x024AC32C, 0x024ACC98,
                                                                    0x024ACECC]
    assert rom(0x024ACC98, 4).hex() == "471200ea" and rom(0x024ACECC, 4).hex() == "1eff2fe1"
    assert w32(0x024ACED0) == VT_TEST and w32(0x024ACED4) == GROUP_TEST
    assert all(w32(GROUP_TEST + 20 * n) == RES_TEST + n for n in range(0x23))
    # Gruppe 0x1410 unbenutzt
    a = 0x0297C000
    while a < 0x029D0000:
        assert (w32(a) & 0xFFFFF000) != RES_C5, hex(a)
        a += 4
    # Kopftext: Zeile 0x37a hat in den lateinischen Spalten ueberall 'TEST MODE' (Kodierung Zeichen - 0x1e)
    enc = bytes(ord(c) - 0x1E for c in "TEST MODE") + b"\0"
    for c in LATIN_COLS:
        assert rom(w32(ROW_TESTMODE + 4 * c), 10) == enc, c
    # Settings: Getter/Setter und Kamera-Singleton
    assert rom(0x026FE5BC, 16).hex()[:8] and w32(0x026F1C0C) == CAM_GUARD and w32(0x026F1C10) == CAM_OBJ
    assert rom(0x026F1A50, 12).hex() == "0c0090e5ff20a0e3" + rom(0x026F1A58, 4).hex(), "FUN_026f1a50"
    assert struct.unpack_from("<8H", DEC, 0x02A52680 + SET_ID * 16 - ROM)[0] == 0, "Banktabelle Slot 0"
    # Cave frei
    assert rom(CAVE, 0x1000) == b"\xff" * 0x1000
    return "Firmware: Factory, Tab-Listen, vtable/Gruppe TEST MODE, Stringzeile, Kamera-Singleton, Cave wie angenommen"


def selftest_setting_unused():
    """Setting 0x151 kommt im ARM-Code nirgends als Immediate (mov/movw/cmp/add/sub) vor, 0x152 (AF w/ Remote) schon."""
    hits = {0x151: 0, 0x152: 0}
    for a in range(ROM, 0x0297C000, 4):
        i = w32(a)
        if (i >> 28) == 0xF or (i >> 25) & 7 != 1:
            continue
        if (i >> 20) & 0xFF == 0x30:
            imm = ((i >> 16) & 0xF) << 12 | (i & 0xFFF)
        elif (i >> 21) & 0xF in (0xD, 0xA, 0x4, 0x2, 0x3):
            rot = ((i >> 8) & 0xF) * 2
            v = i & 0xFF
            imm = ((v >> rot) | (v << (32 - rot))) & 0xFFFFFFFF
        else:
            continue
        if imm in hits:
            hits[imm] += 1
    assert hits[0x151] == 0 and hits[0x152] > 0, hits
    return f"Setting 0x151: 0 Immediate-Treffer im Code (Gegenprobe 0x152: {hits[0x152]})"


def norm_build(calls, res_base):
    """Aufrufprotokoll eines Seitenaufbaus -> vergleichbare Form (Objekte durch ihre Ressourcennummer ersetzt)."""
    obj = {}
    out = []
    for c in calls:
        if c[0] == FW["widget"]:
            _, rid, x, y, o = c
            obj[o] = rid - res_base
            out.append(("widget", rid - res_base, x, y))
        elif c[0] == "vcall":
            out.append(("vcall", c[1], obj[c[2]]))
        elif c[0] in (FW["add_child"], FW["add_focus"]):
            out.append(({FW["add_child"]: "child", FW["add_focus"]: "focus"}[c[0]], obj[c[1]], obj[c[2]]))
        elif c[0] == FW["link"]:
            out.append(("link", obj[c[1]], obj[c[2]], c[3]))
        elif c[0] == FW["set_root"]:
            out.append(("root", c[1], obj[c[2]]))
        elif c[0] == FW["page_begin"]:
            out.append(("begin", c[1]))
        elif c[0] == FW["builder_group"]:
            out.append(("group", c[1], c[2]))
        else:
            out.append(("other",) + tuple(c))
    return out


def selftest_build(e, sym):
    """c5_build gegen den Original-Aufbau FUN_024ac3bc: dieselben Aufrufe, beschraenkt auf die behaltenen Widgets."""
    orig = norm_build(run(ORIG_BUILD, ORIG_BUILD, ORIG_BUILD_END)["calls"], RES_TEST)
    rows = [3 + i for i in range(N_ROWS)]
    keep = set([0, 1, 2, 9, 0xA, 0xB, 0xC, 0xD, 0xE, 0x21, 0x22] + rows)
    for i in range(N_ROWS):
        keep |= {0xF + 3 * i, 0x10 + 3 * i, 0x11 + 3 * i}
    exp = {}
    for c in orig:
        k = c[0]
        if k == "widget":
            if c[1] in keep:
                exp.setdefault(k, []).append(c)
        elif k in ("child", "focus"):
            assert (c[1] in keep) == (c[2] in keep) or c[1] == 0, c      # Kind einer behaltenen Zeile ist behalten
            if c[1] in keep and c[2] in keep:
                exp.setdefault(k, []).append(c)
        elif k in ("vcall", "root", "begin"):
            exp.setdefault(k, []).append(c)
        elif k == "group":
            exp.setdefault(k, []).append(("group", c[1], GROUP))
        else:
            assert k == "link", c
    chain = [2] + rows
    exp["link"] = []
    for i, n in enumerate(chain):
        exp["link"] += [("link", n, chain[i - 1], 0x1E), ("link", n, chain[(i + 1) % len(chain)], 0x1F)]

    n = 0
    for val, text, dbg, text2 in ((0, TXT_ON, 0x37, TXT2_OFF), (1, TXT_OFF, 1, TXT2_ON), (2, TXT_ON, 0, TXT2_OFF),
                                  (0xFF, TXT_ON, 0xFF, TXT2_OFF)):
        def pre(uc, st, val=val, dbg=dbg):
            uc.mem_write(CAMOBJ + 0xC, struct.pack("<I", STORE))
            uc.mem_write(STORE + SET_OFF, bytes([val]))
            uc.mem_write(DBG_FLAG, bytes([dbg]))
        log = []
        ret = {FW["cam"]: lambda r, s, st: CAMOBJ,
               FW["find"]: lambda r, s, st: (log.append(("find", r[0], r[1])), st["newobj"]())[1],
               FW["set_text"]: lambda r, s, st: log.append(("text", r[0], r[1])) or 0}
        st = run(sym["c5_build"], C5C_ADDR, C5C_ADDR + C5C_SLOT, blob_patches(e), pre=pre, ret=ret,
                 raw=[RAW_GET, RAW_RD, RAW_BANK])
        got = {}
        for c in norm_build(st["calls"], RES_C5):
            got.setdefault(c[0], []).append(c)
        assert set(got) == set(exp), (sorted(got), sorted(exp))
        for k in exp:
            a, b = got[k], exp[k]
            if k in ("widget", "link"):                        # Reihenfolge der Erzeugung/Verkettung ist frei
                a, b = sorted(a), sorted(b)
            assert a == b, (k, a, b)
        assert got["root"][0][1] == PAGE + 0xC
        assert [x[0] for x in log] == ["find", "text"] * N_ROWS, log
        assert log[0][1:] == (PAGE, RES_C5 + 0xF) and log[2][1:] == (PAGE, RES_C5 + 0x12), log
        assert log[1][2] == text and log[3][2] == text2, (val, dbg, log)
        n += 1
    nw = len(exp["widget"])
    return (f"c5_build: {nw} Widgets, {len(exp['child'])} Kinder, {len(exp['focus'])} Fokus-Widgets, Kopf-vcall, Wurzel "
            f"wie FUN_024ac3bc (auf {N_ROWS} Zeilen beschraenkt), Fokusring {chain}; Zeilentexte fuer {n} Wertepaare")


def norm_event(calls, screen):
    out = []
    for c in calls:
        if c[0] == FW["tab_next"]:
            assert c[2] == screen, c
            out.append(("tab_next",) + tuple(c[1:2]) + tuple(c[3:]))
        else:
            out.append(c)
    return out


def selftest_event(e, sym):
    """c5_event gegen FUN_024acc9c: fuer alle Ereignisse 0..0x40 und Fokus Tab-Zeile/Zeile dieselben Aufrufe (bis auf
    die Screen-ID 0x46 -> 0x68); Ausnahme rechts (0x21) auf einer Zeile: dort schaltet C5 um, das Original oeffnet
    einen Test-Unterscreen."""
    def mk(focus, nxt, store_val=0, log=None, dbg_val=0x37):
        def pre(uc, st):
            uc.mem_write(PAGE + 0xD4, struct.pack("<I", focus))
            uc.mem_write(PAGE + 0xB4, struct.pack("<I", CAMOBJ))
            uc.mem_write(PAGE + 200, struct.pack("<I", TABCTX))
            uc.mem_write(PAGE + 0xC4, struct.pack("<I", 0x40270000))
            uc.mem_write(CAMOBJ + 0xC, struct.pack("<I", STORE))
            uc.mem_write(STORE + SET_OFF, bytes([store_val]))
            uc.mem_write(STORE + 0x23C8, bytes([3]))           # aktueller Slot U2: darf keine Rolle spielen
            uc.mem_write(DBG_FLAG, bytes([dbg_val]))
        ret = {FW["tab_next"]: lambda r, s, st: st["calls"].append((FW["tab_next"], r[0], r[1], r[2], r[3], s[0], s[1], s[2])) or nxt,
               FW["goto"]: lambda r, s, st: st["calls"].append((FW["goto"], r[0], r[1], r[2], r[3], s[0], s[1])) or 0,
               FW["debug"]: lambda r, s, st: st["calls"].append((FW["debug"],)) or 0x77,
               FW["dial_group"]: lambda r, s, st: st["calls"].append((FW["dial_group"], r[0], r[1])) or 0x55,
               FW["page_back"]: lambda r, s, st: st["calls"].append((FW["page_back"], r[0], r[1])) or 1,
               FW["cam"]: lambda r, s, st: CAMOBJ,
               FW["find"]: lambda r, s, st: (log.append(("find", r[0], r[1])), st["newobj"]())[1],
               FW["set_text"]: lambda r, s, st: log.append(("text", r[1])) or 0,
               FW["set_put"]: lambda r, s, st: (log.append(("put", r[0], r[1], r[2], r[3])),
                                                st["uc"].mem_write(STORE + SET_OFF, bytes([r[2] & 0xFF])))[0] or 0}
        return pre, ret
    n = 0
    args = (0x1234, 0x5678)
    ours_lo, ours_hi = C5C_ADDR, C5C_ADDR + C5C_SLOT
    for ev in range(0x41):
        for nxt in (0, 0x3D):
            for fo, fc in ((RES_TEST + 2, RES_C5 + 2), (RES_TEST + 3, RES_C5 + 3), (RES_TEST + 8, RES_C5 + 8)):
                if ev == 0x21 and fo != RES_TEST + 2:
                    continue
                pre, ret = mk(fo, nxt)
                a = run(ORIG_EVENT, ORIG_EVENT, ORIG_EVENT_END, args=(PAGE, ev) + args, pre=pre, ret=ret)
                pre, ret = mk(fc, nxt, log=[])
                b = run(sym["c5_event"], ours_lo, ours_hi, blob_patches(e), args=(PAGE, ev) + args, pre=pre, ret=ret,
                        raw=[(ORIG_EVENT, ORIG_EVENT_END)])
                assert norm_event(a["calls"], 0x46) == norm_event(b["calls"], SCREEN), (hex(ev), hex(fo), a["calls"], b["calls"])
                n += 1
    # Umschalten: rechts auf Zeile 1
    t = 0
    for val, new, text in ((0, 1, TXT_OFF), (1, 0, TXT_ON), (2, 1, TXT_OFF), (0xFF, 1, TXT_OFF)):
        log = []
        pre, ret = mk(RES_C5 + 3, 0x3D, val, log)
        st = run(sym["c5_event"], ours_lo, ours_hi, blob_patches(e), args=(PAGE, 0x21) + args, pre=pre, ret=ret,
                 raw=[(ORIG_EVENT, ORIG_EVENT_END), RAW_GET, RAW_RD,
                      RAW_BANK])
        assert st["calls"] == [], st["calls"]
        assert log == [("put", STORE, SET_ID, new, 0), ("find", PAGE, RES_C5 + 0xF), ("text", text)], (val, log)
        t += 1
    # Zeile 2: RAM-Byte 1 <-> 0 (Bootwert 0x37 -> 1), kein Zugriff auf den Settings-Store
    t2 = 0
    for val, new, text in ((0x37, 1, TXT2_ON), (1, 0, TXT2_OFF), (0, 1, TXT2_ON), (0xFF, 1, TXT2_ON)):
        log = []
        pre, ret = mk(RES_C5 + 4, 0x3D, 0, log, dbg_val=val)
        st = run(sym["c5_event"], ours_lo, ours_hi, blob_patches(e), args=(PAGE, 0x21) + args, pre=pre, ret=ret,
                 raw=[(ORIG_EVENT, ORIG_EVENT_END)])
        assert st["calls"] == [], st["calls"]
        assert log == [("find", PAGE, RES_C5 + 0x12), ("text", text)], (val, log)
        assert bytes(st["uc"].mem_read(DBG_FLAG - 8, 24)) == bytes(8) + bytes([new]) + bytes(15), val
        assert bytes(st["uc"].mem_read(STORE + SET_OFF, 1)) == b"\0"
        t2 += 1
    # rechts auf einer (kuenftigen) anderen Zeile: nichts
    for f in (RES_C5 + 5, RES_C5 + 8, 0, RES_TEST + 3):
        log = []
        pre, ret = mk(f, 0x3D, 0, log)
        st = run(sym["c5_event"], ours_lo, ours_hi, blob_patches(e), args=(PAGE, 0x21) + args, pre=pre, ret=ret,
                 raw=[(ORIG_EVENT, ORIG_EVENT_END)])
        assert st["calls"] == [] and log == [], (hex(f), st["calls"], log)
    # Store-Zeiger 0: kein Schreiben
    log = []
    pre, ret = mk(RES_C5 + 3, 0x3D, 0, log)
    pre2 = lambda uc, st: (pre(uc, st), uc.mem_write(CAMOBJ + 0xC, bytes(4)))
    st = run(sym["c5_event"], ours_lo, ours_hi, blob_patches(e), args=(PAGE, 0x21) + args, pre=pre2, ret=ret)
    assert st["calls"] == [] and log == [], log
    return (f"c5_event: {n} Faelle (Ereignis 0..0x40 x Fokus x Folgeseite) aufrufgleich mit FUN_024acc9c (Screen 0x68 "
            f"statt 0x46); Zeile 1: {t} Werte (schreibt Setting 0x151 Slot 0, Text passend); Zeile 2: {t2} Werte (nur RAM-Byte "
            f"{DBG_FLAG:#x}); fremde Zeile/Store 0 -> nichts")


def selftest_real_setter(e, sym):
    """Umschalten mit dem ECHTEN Firmware-Setter FUN_02700e84 und -Getter: es aendert sich genau das Byte
    store+0x14+0x588+0x151 (Bank 0) und sein Spiegel in *(store+0xc), auch wenn der aktuelle Slot 3 ist."""
    MIRROR = 0x40400000
    snap = {}

    def pre(uc, st):
        uc.mem_write(PAGE + 0xD4, struct.pack("<I", RES_C5 + 3))
        uc.mem_write(CAMOBJ + 0xC, struct.pack("<I", STORE))
        uc.mem_write(STORE + 0xC, struct.pack("<I", MIRROR))
        uc.mem_write(STORE + 0x23C8, bytes([3]))
        uc.mem_write(STORE + 0x23CC, struct.pack("<I", 0x40260000))
        snap["a"] = bytes(uc.mem_read(STORE, 0x4000)), bytes(uc.mem_read(MIRROR, 0x4000))
    ret = {FW["cam"]: lambda r, s, st: CAMOBJ, FW["find"]: lambda r, s, st: st["newobj"](),
           FW["set_text"]: lambda r, s, st: snap.__setitem__("text", r[1]) or 0}
    st = run(sym["c5_event"], C5C_ADDR, C5C_ADDR + C5C_SLOT, blob_patches(e), args=(PAGE, 0x21, 0, 0), pre=pre, ret=ret,
             raw=[RAW_PUT, RAW_GET, RAW_RD, RAW_WR,
                  RAW_BANK])
    uc = st["uc"]
    assert st["calls"] == [], [tuple(hex(x) if isinstance(x, int) else x for x in c) for c in st["calls"]]
    b = bytes(uc.mem_read(STORE, 0x4000)), bytes(uc.mem_read(MIRROR, 0x4000))
    d0 = [i for i in range(0x4000) if snap["a"][0][i] != b[0][i]]
    d1 = [i for i in range(0x4000) if snap["a"][1][i] != b[1][i]]
    assert d0 == [SET_OFF] and b[0][SET_OFF] == 1, [hex(x) for x in d0]
    assert d1 == [SET_OFF - 0x14] and b[1][SET_OFF - 0x14] == 1, [hex(x) for x in d1]
    assert snap["text"] == TXT_OFF
    return (f"echter Setter FUN_02700e84: genau store+{SET_OFF:#x} und Spiegel+{SET_OFF - 0x14:#x} = 1 (Slot 3 aktiv, "
            f"Bank 0 geschrieben)")


def selftest_factory(e):
    """Factory FUN_026d8f00 mit Hook HC5F fuer Screen 0x68 gegen Screen 0x46 ohne Hook: gleiche Aufrufe, Objekt an
    [mgr + id*4], vtable = Kopie; vtable-Kopie unterscheidet sich von der TEST-vtable genau in zwei Eintraegen."""
    MGR = 0x40500000
    lo, hi = 0x026D8F00, 0x026DA238
    res = {}
    for name, sid, patches in (("orig", 0x46, []), ("c5", SCREEN, blob_patches(e) + [(HC5F_ADDR, e["HC5F"][2])])):
        objs = []
        ret = {ALLOC: lambda r, s, st: st["calls"].append(("alloc", r[0])) or 0x40600000,
               TEST_CTOR: lambda r, s, st, objs=objs: (objs.append(r[0]), st["uc"].mem_write(r[0], struct.pack("<I", VT_TEST)),
                                                         st["calls"].append(("ctor", r[0])), r[0])[3],
               0x026D8ECC: lambda r, s, st: 1}
        st = run(lo, lo, hi, patches, args=(MGR, sid), ret=ret, raw=[(C5F_ADDR, C5F_ADDR + C5F_SLOT)])
        uc = st["uc"]
        obj = struct.unpack("<I", bytes(uc.mem_read(MGR + 4 * sid, 4)))[0]
        vt = struct.unpack("<I", bytes(uc.mem_read(obj, 4)))[0]
        calls = [c for c in st["calls"]]
        sub = {sid: "ID", MGR + 0x300 + sid * 0x30: "REC"}       # ID-abhaengige Argumente (Screen-ID, Datensatz je Screen)
        res[name] = (obj, vt, [c if c[0] in ("alloc", "ctor", "vcall") else
                               (c[0],) + tuple(sub.get(x, x) for x in c[1:3]) for c in calls])
    assert res["orig"][0] == res["c5"][0] == 0x40600000
    assert res["orig"][1] == VT_TEST and res["c5"][1] == VT_COPY + 8
    # gleiche Aufruffolge; der vtable-Aufruf (+0x30) geht im Test ueber die echte bzw. kopierte vtable -> dieselbe Adresse
    assert res["orig"][2] == res["c5"][2], (res["orig"][2], res["c5"][2])
    dat = e["C5DAT"][2]
    vt_new = dat[VT_COPY - CAVE:VT_COPY - CAVE + (VT_TEST_END - VT_TEST) + 8]
    vt_old = rom(VT_TEST - 8, len(vt_new))
    diff = [i - 8 for i in range(0, len(vt_new), 4) if vt_new[i:i + 4] != vt_old[i:i + 4]]
    assert diff == sorted([VT_SLOT_BUILD, VT_SLOT_EVENT, VT_SLOT_FOCUS]), diff
    return f"Factory: Screen 0x68 wie 0x46 ({len(res['c5'][2])} Aufrufe gleich), vtable-Kopie weicht in genau 3 Eintraegen ab"


def selftest_focus(e, sym):
    """c5_focus gegen 0x024acc20 (vt+0xbc, Startfokus): Wurzel-ResID -> Tab-Zeile (Original: page+0xe6 ausserhalb
    0x7c..0x81), jede andere ResID unveraendert; beide ohne Aufrufe."""
    n = 0
    for e6 in (0, 0x37, 0x44, 0x46, 0x68, 0x7B, 0x82, 0xFF):
        pre = lambda uc, st, e6=e6: uc.mem_write(PAGE + 0xE6, bytes([e6]))
        for k in list(range(0x23)) + [0x123, 0xFFF]:
            a = run(ORIG_FOCUS, ORIG_FOCUS, ORIG_FOCUS_END, args=(PAGE, RES_TEST + k), pre=pre)
            b = run(sym["c5_focus"], C5C_ADDR, C5C_ADDR + C5C_SLOT, blob_patches(e), args=(PAGE, RES_C5 + k), pre=pre)
            assert a["calls"] == [] and b["calls"] == []
            assert a["r0"] - RES_TEST == b["r0"] - RES_C5 == (2 if k == 0 else k), (e6, k, hex(a["r0"]), hex(b["r0"]))
            n += 1
        for other in (0, RES_TEST, RES_TEST + 2, 0x01400000, 0x01411000, 0xFFFFFFFF):
            b = run(sym["c5_focus"], C5C_ADDR, C5C_ADDR + C5C_SLOT, blob_patches(e), args=(PAGE, other), pre=pre)
            assert b["r0"] == other and b["calls"] == []
    return f"c5_focus: {n} Faelle wie 0x024acc20 (Wurzel -> Tab-Zeile, sonst unveraendert), fremde ResIDs unveraendert"


def selftest_tabs(e):
    """FUN_024aec54 mit TABP/TABK/TABPD/TABKD: Ring ueber 15 bzw. 16 Seiten, C5 hinter C4; Kategoriesprung."""
    lo, hi = 0x024AEC54, 0x024AEDA4
    patches = blob_patches(e) + [(e[k][0], e[k][2]) for k in ("TABP", "TABK", "TABPD", "TABKD", "HC5T")]

    sx = lambda v: v - (1 << 32) if v & 0x80000000 else v     # FUN_02712c44 = Division mit Vorzeichen: r0 = Quotient, r1 = Rest

    def nav(cur, d, step, dbg, group, pat=patches, flag=0x37):
        sdiv = lambda r, s, st: (int(sx(r[0]) / sx(r[1])), sx(r[0]) - int(sx(r[0]) / sx(r[1])) * sx(r[1]))
        st = run(lo, lo, hi, pat, args=(0, cur, d, step), stack=(0, dbg, group, 0), ret={0x02712C44: sdiv},
                 raw=[(C5T_ADDR, C5T_ADDR + C5T_SLOT)], pre=lambda uc, st: uc.mem_write(DBG_FLAG, bytes([flag])))
        return st["r0"]
    for dbg, lst in ((0, TAB_NORMAL), (1, TAB_DEBUG)):
        n = len(lst)
        for i, cur in enumerate(lst):
            for step in (1, 2, 3):
                assert nav(cur, 1, step, dbg, 0) == lst[(i + step) % n], (dbg, hex(cur), step)
                assert nav(cur, 0, step, dbg, 0) == lst[(i - step) % n], (dbg, hex(cur), step)
    assert nav(0x44, 1, 1, 0, 0) == SCREEN and nav(SCREEN, 1, 1, 0, 0) == 0x37 and nav(0x37, 0, 1, 0, 0) == SCREEN
    # Kategoriesprung: C5 verhaelt sich wie C1..C4; ohne Patches identisch fuer alle alten Seiten
    assert nav(SCREEN, 1, 1, 0, 1) == 0x37 and nav(SCREEN, 0, 1, 0, 1) == 0x3D and nav(SCREEN, 0, 1, 1, 1) == 0x46
    for cur in TAB_DEBUG[:-1]:
        for d in (0, 1):
            for dbg in (0, 1):
                assert nav(cur, d, 1, dbg, 1) == nav(cur, d, 1, dbg, 1, pat=[]), hex(cur)
    # Zeile 2 (RAM-Byte == 1) wirkt genau wie das Debug-Flag; jeder andere Wert wie ohne
    k = 0
    for cur in TAB_DEBUG:
        for d in (0, 1):
            for group in (0, 1):
                assert nav(cur, d, 1, 0, group, flag=1) == nav(cur, d, 1, 1, group), hex(cur)
                assert nav(cur, d, 1, 1, group, flag=1) == nav(cur, d, 1, 1, group), hex(cur)
                for fl in (0, 2, 0x37, 0xFF):
                    assert nav(cur, d, 1, 0, group, flag=fl) == nav(cur, d, 1, 0, group), (hex(cur), fl)
                k += 1
    assert nav(0x40, 1, 1, 0, 0, flag=1) == 0x46 and nav(0x40, 1, 1, 0, 0) == 0x41
    # ungepatcht: alte Listen unveraendert erreichbar (Gegenprobe des Testaufbaus) -> RAM-Listen fehlen im Emulator,
    # daher nur die gepatchte Fassung geprueft.
    return ("Tab-Navigation: 15 Seiten normal / 16 Debug, alle Schritte 1..3 in beide Richtungen, C4 -> C5 -> Aufnahme 1; "
            f"Kategoriesprung; RAM-Byte == 1 wirkt wie das Debug-Flag ({k} Faelle), andere Werte nicht")


def selftest_bwa3(code):
    """CAVEBWA3: ohne Abschaltung bitgleich im Verhalten zu CAVEBWA; mit Setting == 1 bleibt Movie Movie (Flag geloescht)."""
    from unicorn import UC_HOOK_MEM_WRITE
    MBOX, BUF = 0x40080020, 0x40600000
    old = None
    from apply_patch import PATCHES
    old = PATCHES["CAVEBWA"][2]
    n = 0
    for b1 in range(256):
        for extra in (bytes(range(10)), bytes([0xFF] * 10)):
            mb = bytearray(extra)
            mb[1] = b1
            for guard, store, val in ((1, STORE, 0), (1, STORE, 1), (1, STORE, 2), (1, STORE, 0xFF), (0, STORE, 1),
                                      (0xFFFFFFFE, STORE, 1), (1, 0, 1)):
                outs = []
                for blob in (code, old):
                    got = {}
                    writes = []

                    def pre(uc, st, guard=guard, store=store, val=val):
                        uc.mem_write(MBOX, bytes(mb))
                        uc.mem_write(CAM_GUARD, struct.pack("<I", guard))
                        uc.mem_write(CAM_OBJ + 0xC, struct.pack("<I", store))
                        uc.mem_write(STORE + SET_OFF, bytes([val]))
                        uc.hook_add(UC_HOOK_MEM_WRITE, lambda u, acc, a, sz, v, d: writes.append(a))
                    ret = {BW.SW_COPY: lambda r, s, st, got=got: got.update(
                        r0=r[0], data=bytes(st["uc"].mem_read(r[1], 10))) or 0}
                    st = run(CAVE_BWA, CAVE_BWA, CAVE_BWA + 0x80, [(CAVE_BWA, blob.ljust(0x80, b"\xff"))],
                             args=(BUF, MBOX), pre=pre, ret=ret)
                    assert bytes(st["uc"].mem_read(MBOX, 10)) == bytes(mb), "Mailbox veraendert"
                    assert all(SP0 - 0x18 <= a < SP0 for a in writes), [hex(a) for a in writes]
                    assert got["r0"] == BUF
                    outs.append(got["data"])
                off = guard & 1 and store and val == 1
                exp = bytearray(mb)
                if b1 & 2 or off:
                    exp[1] = b1 & ~0x80
                else:
                    exp[1] = b1 | 0x82
                assert outs[0] == bytes(exp), (b1, guard, store, val, outs[0].hex())
                if not off:
                    assert outs[0] == outs[1], "weicht ohne Abschaltung von CAVEBWA ab"
                n += 1
    return f"CAVEBWA3: {n} Faelle; Hebel an = wie CAVEBWA, Hebel aus = Movie bleibt Movie, Flag immer geloescht; Mailbox unveraendert"


def selftest_layout(e):
    spans = sorted((a, a + len(n), k) for k, (a, o, n, d) in e.items() if not k.startswith("V"))
    for (a0, a1, k0), (b0, b1, k1) in zip(spans, spans[1:]):
        assert a1 <= b0, (k0, k1)
    s86 = (ROOT / "build/fwdc230b_dec_s86.bin")
    if s86.exists():
        d = s86.read_bytes()
        assert d[CAVE - ROM:CAVE - ROM + 0x1000] == b"\xff" * 0x1000, "Cave in 1.86 belegt"
        assert d[HC5F_ADDR - ROM:HC5F_ADDR - ROM + 4] == e["HC5F"][1]
        for k in ("TABP", "TABK", "TABPD", "TABKD", "HC5T"):
            assert d[e[k][0] - ROM:e[k][0] - ROM + 4] == e[k][1], k
        from apply_patch import PATCHES
        old = PATCHES["CAVEBWA"][2]
        assert d[CAVE_BWA - ROM:CAVE_BWA - ROM + 0x80] == old.ljust(0x80, b"\xff"), "CAVEBWA-Slot in 1.86"
    return "Layout: Patches ueberlappungsfrei, Cave 0x02AF0000..0FFF in 1.86 frei, Hook-Stellen in 1.86 original"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--entries", action="store_true")
    ap.add_argument("--check", action="store_true")
    a = ap.parse_args()
    res, code, sym = build_all()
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
    print(selftest_fw())
    print(selftest_setting_unused())
    print(selftest_layout(res))
    print(selftest_build(res, sym))
    print(selftest_event(res, sym))
    print(selftest_real_setter(res, sym))
    print(selftest_factory(res))
    print(selftest_focus(res, sym))
    print(selftest_tabs(res))
    print(selftest_bwa3(res["CAVEBWA3"][2]))
    print(f"C5C: {len(code)} B @0x{C5C_ADDR:08X} (Slot {C5C_SLOT:#x}), c5_event @0x{sym['c5_event']:08X}; "
          f"C5F {len(res['C5F'][2])} B, C5T {len(res['C5T'][2])} B, CAVEBWA3 {len(res['CAVEBWA3'][2])} B")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
