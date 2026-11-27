#!/usr/bin/env python3
"""
build_stage_hpdiag.py — Stufe 1.76 (Rueckweg 1.77): 1.74 + Halbdruck-Diagnose + nummerierte Diagnose-Dateien.
Notiz: notes/stage_hpdiag.md. KEINE Verhaltensaenderung der Kamera ausser Diagnose.

  HPDC   C-Blob 0x02AA2000 (tools/hp/hp_hooks.c): Sprungtabelle +0 Down, +4 Up, +8 Periodik, +0xc op-Senden.
  HDG2   0x02323480  bl CAVED          -> bl HPDC+0   (Down-Handler FUN_02323450; HPDC springt danach nach CAVED)
  HUP    0x023243BC  ldrb r0,[r0,#0xf3] -> bl HPDC+4   (Up-Handler FUN_023243b4)
  HTK    0x02318588  bl 0x026da5e4      -> bl HPDC+8   (Periodik FUN_0231857c)
  HOP    0x02316E44  bl 0x026df03c      -> bl HPDC+0xc (FUN_02316a4c, Rueckgabe "gesendet")
  FD3SN  C-Blob 0x02AE0000 (tools/hp/hp_file.c, Slot von FD3SC, Hook HMENS unveraendert): je Oeffnen von
         [Firmware Info] neue Dateien HPDGnnnn.TXT / FD3Dnnnn.TXT / FD3Cnnnn.BIN.

  PYTHONPATH=build/pytools:build/pylib python3 tools/cave/build_stage_hpdiag.py [--quick|--entries|--check|--diff|--sample f]
Image 76 = Stufe 74 mit HDG2 statt HDG, FD3SN statt FD3SC, + HPDC/HUP/HTK/HOP + Version 1.76; 13r77 = Stufe 13 mit 1.77.
Auswertung der Karte: python3 tools/hp/read_hpdg.py HPDGnnnn.TXT
"""
import argparse, hashlib, random, re, struct, sys, tempfile, time
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT / "tools/cave"))
sys.path.insert(0, str(ROOT / "tools/fd3"))
sys.path.insert(0, str(ROOT / "tools/hp"))
import build_stage_fd3 as F                     # noqa: E402
import build_stage_sdlog as S                   # noqa: E402
import build_stage_crop as C                    # noqa: E402
import build_stage_eye2 as e2                   # noqa: E402
import build_stage14 as s14                     # noqa: E402
import read_hpdg as RH                          # noqa: E402

ROM_BASE, M32 = 0x02000000, 0xFFFFFFFF
HP_DIR = ROOT / "tools/hp"
BASE_TAG = "s74"
HPDC_ADDR, HPDC_SLOT = 0x02AA2000, 0x2000
FD3SN_ADDR, FD3SN_SLOT = S.FD3S_ADDR, S.FD3S_SLOT
FW_H = dict(otm=0x024C4768, malloc=0x0270C56C, is_af=0x026F6F1C, f3ba8=0x026F3BA8, ison=0x026FF660,
            caved=s14.CAVE_DG, da5e4=0x026DA5E4, df03c=0x026DF03C)
MGR_GUARD, MGR_LVS, LVS_VT = s14.MGR_GUARD, s14.MGR_LVS, s14.LVS_VT
LV_VT = 0x02A5A844                              # vtable der LV-Screen-Klasse
MAXSCAN, MAXNUM = 400, 9999
LIM_HP_INS, LIM_HP_INS_ALLOC, LIM_HP_STK = 900, 9000, 256
# Stack bei Datei-API-Aufrufen (unter dem Hook-sp): open/close/ready <= FUN_025d671c an derselben Stelle (152 B). write darf
# tiefer liegen, weil die write-Kette der Firmware flacher ist als die open-Kette (statische Tiefe direkter Aufrufe laut
# notes/stage_fd3.md 18.3: open 1496 B, write 1272 B): write-Tiefe + 1272 <= 152 + 1496 (am Body mit FD3SC bestaetigt).
CHAIN_OPEN, CHAIN_WRITE = 1496, 1272
LIM_FS_OPEN, LIM_FS_WRITE = S.FS_DEPTH_FW, 280
assert LIM_FS_WRITE + CHAIN_WRITE <= LIM_FS_OPEN + CHAIN_OPEN
VERSIONS = {76: "1.74 + Halbdruck-Diagnose (HPDC/HDG2/HUP/HTK/HOP) + nummerierte Dateien (FD3SN)",
            77: "Rollback 13r nach Stufe 1.76"}


def bl(at, tgt):
    off = (tgt - at - 8) >> 2
    assert (tgt - at - 8) % 4 == 0 and -(1 << 23) <= off < (1 << 23)
    return struct.pack("<I", 0xEB000000 | (off & 0xFFFFFF))


# Name: (Adresse, Original im Original-Image, Bytes in der Basis s74, Ziel, Beschreibung)
HOOKS = {
    "HDG2": (0x02323480, bytes.fromhex("f300d4e5"), bl(0x02323480, s14.CAVE_DG), HPDC_ADDR + 0,
             "Down-Handler FUN_02323450 (Keyhandler LV-Screen): ldrb r0,[r4,#0xf3] -> bl HPDC+0 0x02AA2000 (Halbdruck-Diagnose "
             "1.76: Ringeintrag + Gate-Histogramm, dann weiter nach CAVED 0x02AA1840); ersetzt HDG"),
    "HUP": (0x023243BC, bytes.fromhex("f300d0e5"), bytes.fromhex("f300d0e5"), HPDC_ADDR + 4,
            "Up-Handler FUN_023243b4: ldrb r0,[r0,#0xf3] -> bl HPDC+4 0x02AA2004 (Zaehler + Ringeintrag S1-Up, Originalbefehl "
            "in der Huelle, r1-r3/ip/Flags erhalten)"),
    "HTK": (0x02318588, bl(0x02318588, 0x026DA5E4), bl(0x02318588, 0x026DA5E4), HPDC_ADDR + 8,
            "Periodik FUN_0231857c (LV-Screen Slot 0xb8): bl 0x026da5e4 -> bl HPDC+8 0x02AA2008 (Takt messen, isOn(S1) "
            "abtasten, nur zaehlen; danach b 0x026da5e4)"),
    "HOP": (0x02316E44, bl(0x02316E44, 0x026DF03C), bl(0x02316E44, 0x026DF03C), HPDC_ADDR + 12,
            "FUN_02316a4c (Lupen-Op): bl 0x026df03c -> bl HPDC+0xc 0x02AA200C (ruft 0x026df03c, zaehlt Rueckgabe 0 = ZOOM "
            "nicht gesendet, reicht sie durch)"),
}
DESC_HPDC = ("C-Blob Halbdruck-Diagnose 1.76 (zig, tools/hp/hp_hooks.c): Sprungtabelle 0x02AA2000 +0 Down / +4 Up / +8 Periodik / "
             "+0xc op-Senden; eigener malloc-Block 0x1700 B (Zeiger lvs+0x83B0, Pruefwort +0x83B4), Zaehler, Histogramme, vier "
             "Ringpuffer; aendert kein Verhalten; Down-Huelle springt nach CAVED")
DESC_FD3SN = ("C-Blob 1.76 nummerierte Diagnose-Dateien (zig, tools/hp/hp_file.c, bindet tools/fd3/fd3_sdlog.c mit den FD3SC-"
              "Schaltern ein): je Oeffnen von Firmware-Info neue Dateien HPDGnnnn.TXT (Halbdruck-Diagnose, auch ohne fd3-Block), "
              "FD3Dnnnn.TXT (= FD3DIAG.TXT), FD3Cnnnn.BIN (= FD3CROP.BIN); nnnn = erste Nummer ohne vorhandene Datei, nie "
              "ueberschreiben; Einsprung 0x02AE0000 (HMENS); ersetzt FD3S/FD3SC")


# ===========================================================================
# Bau
# ===========================================================================
def _text(d, base):
    alloc, syms = e2.elf_symbols(d)
    assert [a[0] for a in alloc] == [".text"] and alloc[0][1] == base, alloc
    shoff, = struct.unpack_from("<I", d, 0x20)
    shentsize, shnum, _ = struct.unpack_from("<HHH", d, 0x2E)
    secs = [struct.unpack_from("<IIIIIIIIII", d, shoff + i * shentsize) for i in range(shnum)]
    t = [s for s in secs if s[2] & 2 and s[3] == base][0]
    return d[t[4]:t[4] + t[5]], {n: v for n, v, *_ in syms}


def build_hooks():
    v = e2.zig("version", capture=True).stdout.strip()
    assert v == F.ZIG_VERSION, f"zig {v} != {F.ZIG_VERSION}"
    elf = Path(tempfile.mkdtemp()) / "hpdc.elf"
    e2.zig("cc", *e2.CFLAGS, "-I", str(HP_DIR), str(HP_DIR / "hp_hooks.c"), "-o", str(elf), "-T", str(HP_DIR / "hp_hooks.ld"),
           "-Wl,--gc-sections", "-Wl,--entry=hpd_entry", capture=True)
    code, sym = _text(elf.read_bytes(), HPDC_ADDR)
    assert sym["hpd_entry"] == HPDC_ADDR and len(code) <= HPDC_SLOT
    return code, sym


def file_defines():
    return C.sc_defines() + [f"-DHPF_MAXSCAN={MAXSCAN}u"]


def build_file():
    elf = Path(tempfile.mkdtemp()) / "fd3sn.elf"
    e2.zig("cc", *F.CFLAGS, *file_defines(), "-I", str(F.FD3_DIR), "-I", str(HP_DIR), str(HP_DIR / "hp_file.c"), "-o", str(elf),
           "-T", str(HP_DIR / "hp_file.ld"), "-Wl,--gc-sections", "-Wl,--entry=hpf_entry", capture=True)
    code, sym = _text(elf.read_bytes(), FD3SN_ADDR)
    assert sym["hpf_entry"] == FD3SN_ADDR and len(code) <= FD3SN_SLOT
    return code, sym


VENEER_SRC = """
    b     {down}
    b     {up}
    b     {tick}
    b     {op}
down:
    push  {{r4, lr}}
    mov   r0, r4
    mov   r1, r9
    bl    {c_down}
    pop   {{r4, lr}}
    b     {caved}
up:
    push  {{r0, r1, r2, r3, ip, lr}}
    mrs   r2, apsr
    push  {{r2, r3}}
    bl    {c_up}
    pop   {{r2, r3}}
    msr   apsr_nzcvq, r2
    pop   {{r0, r1, r2, r3, ip, lr}}
    ldrb  r0, [r0, #0xf3]
    bx    lr
tick:
    push  {{r0, r1, r2, r3, ip, lr}}
    mrs   r2, apsr
    push  {{r2, r3}}
    bl    {c_tick}
    pop   {{r2, r3}}
    msr   apsr_nzcvq, r2
    pop   {{r0, r1, r2, r3, ip, lr}}
    b     {da5e4}
op:
    push  {{r4, r5, r6, lr}}
    ldrb  r5, [r0, #8]
    bl    {df03c}
    mov   r6, r0
    mov   r1, r0
    mov   r0, r4
    mov   r2, r5
    bl    {c_op}
    mov   r0, r6
    pop   {{r4, r5, r6, pc}}
"""


def audit(code, base, cend, allowed, veneer_end=None, name=""):
    """Lueckenlos disassemblierbar bis Code-Ende; keine VFP/div/svc/Koprozessor/exklusiven Zugriffe, keine indirekten
    Spruenge, keine pc-Ziele ausser `pop {..., pc}` / `bx lr`; externe Ziele genau `allowed`. mrs/msr nur in den Huellen
    (Bereich [base, veneer_end), der zusaetzlich bytegenau gegen die Quelle geprueft wird)."""
    from capstone import Cs, CS_ARCH_ARM, CS_MODE_ARM
    md = Cs(CS_ARCH_ARM, CS_MODE_ARM)
    n, ext, maxsub, a = 0, set(), 0, base
    for i in md.disasm(code[:cend - base], base):
        a = i.address + i.size
        n += 1
        m, op = i.mnemonic, i.op_str
        bad = ("udiv", "sdiv", "svc", "mrc", "mcr", "ldrex", "strex", "cps", "tbb", "tbh", "bkpt", "smc", "wfi")
        assert not (m in bad or m.startswith("v")), f"{name}: verboten {i.address:#x} {m}"
        if m in ("mrs", "msr"):
            assert veneer_end is not None and i.address < veneer_end and "apsr" in op, f"{name}: {m} {i.address:#x}"
        assert not m.startswith("blx") and not (m.startswith("bx") and op != "lr"), f"{name}: indirekt {i.address:#x} {m} {op}"
        assert not (m.startswith(("ldr", "mov", "add", "sub", "ldm", "and", "orr", "eor", "rsb")) and op.startswith("pc")), \
            f"{name}: pc-Ziel {i.address:#x} {m} {op}"
        if m.startswith("pop") or m.startswith("ldm"):
            assert "pc" not in op or m.startswith("pop"), f"{name}: {i.address:#x} {m} {op}"      # Ruecksprung (auch bedingt)
        if m in ("b", "bl") or (m.startswith("b") and len(m) <= 4 and op.startswith("#")):
            tgt = int(op[1:], 16)
            if not base <= tgt < cend:
                ext.add(tgt)
        if m == "sub" and op.startswith("sp, sp, #"):
            maxsub = max(maxsub, int(op.split("#")[1], 0))
    assert a == cend, f"{name}: Disassembly bricht ab bei {a:#x} (Ende {cend:#x})"
    assert ext == set(allowed), f"{name}: externe Ziele {[hex(x) for x in sorted(ext)]} != {[hex(x) for x in sorted(allowed)]}"
    return dict(insn=n, code_bytes=cend - base, maxsub=maxsub, ext=sorted(ext))


def check_veneer(code, sym):
    """Sprungtabelle + Huellen bytegenau gegen VENEER_SRC (keystone)."""
    end = sym["hp_down_c"]
    for nm in ("hp_up_c", "hp_tick_c", "hp_op_c", "hp_get"):
        assert sym[nm] > end, "Huellen nicht am Blob-Anfang"
    src = VENEER_SRC.format(down="down", up="up", tick="tick", op="op", c_down=f"{sym['hp_down_c']:#x}",
                            c_up=f"{sym['hp_up_c']:#x}", c_tick=f"{sym['hp_tick_c']:#x}", c_op=f"{sym['hp_op_c']:#x}",
                            caved=f"{FW_H['caved']:#x}", da5e4=f"{FW_H['da5e4']:#x}", df03c=f"{FW_H['df03c']:#x}")
    exp = s14.asm(src, HPDC_ADDR)
    assert len(exp) == end - HPDC_ADDR, (len(exp), end - HPDC_ADDR)
    assert code[:len(exp)] == exp, "Huellen != Quelle"
    for k, nm in enumerate(("hpd_v_down", "hpd_v_up", "hpd_v_tick", "hpd_v_op")):
        assert s14.branch_target(code[4 * k:4 * k + 4], HPDC_ADDR + 4 * k)[0] == sym[nm]
    return end


# ===========================================================================
# Firmware-Fakten (opcode-genau)
# ===========================================================================
def scan_lvs_cells(img, regions, lo=RH.HP_OFF_PTR, hi=RH.HP_OFF_FCHK + 3):
    """Befehle, die eine Konstante lvs+lo..hi bilden: Immediate direkt im Bereich oder Paar #0x8300 + #(lo&0xff..hi&0xff)
    innerhalb von 4 Befehlen."""
    from capstone import Cs, CS_ARCH_ARM, CS_MODE_ARM
    md = Cs(CS_ARCH_ARM, CS_MODE_ARM)
    hits = []
    for r0, r1 in regions:
        recent = []
        for a in range(r0, r1, 4):
            w = img[a - ROM_BASE:a - ROM_BASE + 4]
            ins = list(md.disasm(w, a)) if w != b"\xff\xff\xff\xff" else []
            if not ins:
                recent = []
                continue
            imms = [int(x, 16) for x in re.findall(r"#-?0x([0-9a-f]+)", ins[0].op_str)]
            imms += [int(x) for x in re.findall(r"#-?(\d+)(?![x\d])", ins[0].op_str)]
            for v in imms:
                if lo <= v <= hi or (lo & 0xFF <= v <= hi & 0xFF and any(r == (lo & 0xFF00) for _, r in recent)):
                    hits.append(a)
            recent = [x for x in [(a, v) for v in imms] + recent if a - x[0] <= 12]
    return hits


CAVE_CODE = [(0x02AA0000, 0x02AB4000), (0x02AE0000, 0x02AE4000)]      # ohne Modell 0x02AB4000..0x02ADA000 (Daten)
ORIG_CODE = [(0x02120000, 0x02158000), (0x022E0000, 0x02A80000)]


def fw_facts(full=False):
    """Belege im Original-Image und in der Basis s74 fuer alle benutzten Firmware-Stellen."""
    org = (ROOT / "build/fwdc230b_dec.bin").read_bytes()
    b74 = (ROOT / f"build/fwdc230b_dec_{BASE_TAG}.bin").read_bytes()
    assert len(org) == len(b74) == 0x100F000
    S.fw_facts(org)
    o = lambda a, n=4: org[a - ROM_BASE:a - ROM_BASE + n]
    s = lambda a, n=4: b74[a - ROM_BASE:a - ROM_BASE + n]
    u = lambda a: struct.unpack("<I", o(a))[0]
    hx = lambda a, n: o(a, n).hex()
    # ---- Hook-Stellen: Original, Zustand in s74, Umgebung
    for nm, (addr, orig, base, tgt, _d) in HOOKS.items():
        assert o(addr) == orig and s(addr) == base, f"{nm}: {o(addr).hex()} / {s(addr).hex()}"
    # Down-Handler: push {r0-r2,r4-r11,lr}; ...; mov r4,r0; mov sb,r1; ...; bl 0x02323390; [Hook]; cmp r0,#0; beq Epilog
    assert hx(0x02323450, 4) == "f74f2de9" and hx(0x0232345C, 8) == "0040a0e10190a0e1"
    assert o(0x0232347C) == bl(0x0232347C, 0x02323390) and hx(0x02323484, 8) == "000050e31300000a"
    assert s(0x0232347C, 4) == o(0x0232347C, 4) and s(0x02323484, 8) == o(0x02323484, 8)
    # CAVED in s74: push {r4-r10,lr}; cmp sb,#0 ... Ende: ldrb r0,[r4,#0xf3]; pop {r4-r10,pc}
    cd = s(s14.CAVE_DG, 0x240).rstrip(b"\xff")
    assert cd[:8].hex() == "f0472de9000059e3" and cd[-8:].hex() == "f300d4e5f087bde8", "CAVED"
    sys.path.insert(0, str(ROOT / "tools"))
    from apply_patch import PATCHES
    assert PATCHES["CAVED"][0] == s14.CAVE_DG and cd == PATCHES["CAVED"][2], "CAVED in s74 != apply_patch"
    assert PATCHES["HDG"][2] == HOOKS["HDG2"][2]
    # Up-Handler: push {r4,r5,r6,lr}; mov r4,r0; [Hook ldrb r0,[r0,#0xf3]]; mov r5,r1; cmp r0,#0; popeq
    assert hx(0x023243B4, 8) == "70402de90040a0e1" and hx(0x023243C0, 12) == "0150a0e1000050e37080bd08"
    assert s(0x023243B4, 0x9C) == o(0x023243B4, 0x9C), "Up-Handler bis 0x02324450 in s74 == Original"
    # s74 (Patch HS3C, Stufe 11): ldrb r3,[r4,#0xf0]; cmp r3,#4; cmpeq r5,#0; beq -> Schliessen nur bei f0==4 und Taste 0
    assert s(0x02324450, 16).hex() == "f030d4e5040053e3000055030c00000a"
    # Periodik: push {r2-r6,lr}; mov r4,r0; ldrb r5,[r0,#0x142]; [Hook bl 0x026da5e4]; bl 0x026f3ba8; strb r0,[r4,#0x142]
    assert hx(0x0231857C, 12) == "7c402de90040a0e14251d0e5" and o(0x0231858C) == bl(0x0231858C, 0x026F3BA8)
    assert hx(0x02318590, 4) == "4201c4e5" and s(0x0231857C, 0x1B8) == o(0x0231857C, 0x1B8)
    assert o(0x02318610) == bl(0x02318610, 0x026F6F1C) and o(0x023185A8) == bl(0x023185A8, 0x026DE328)
    assert hx(0x026DA5E4, 8) == "b40090e51eff2fe1"            # ldr r0,[r0,#0xb4]; bx lr
    # op: strb r0,[r4,#0x10f] (op); ...; mov r0,r4; blx r5; ldr r0,[r4,#8]; mov r1,r8; [Hook]; add r0,sp,#0xcf0 (Rueckgabe ignoriert)
    assert hx(0x02316DF8, 4) == "0f01c4e5" and hx(0x02316E34, 16) == "0400a0e135ff2fe1080094e50810a0e1"
    assert hx(0x02316E48, 4) == "cf0e8de2" and s(0x02316DF0, 0x60) == o(0x02316DF0, 0x60)
    # FUN_026df03c: push {r4,lr}; mov ip,r0; mov r3,#0; bl de858; cmp; beq -> mov r0,r3 (0 = nicht gesendet); de858 = ctrl+8 != 0
    assert hx(0x026DF03C, 12) == "10402de900c0a0e10030a0e3" and o(0x026DF048) == bl(0x026DF048, 0x026DE858)
    assert hx(0x026DF04C, 8) == "000050e30400000a" and hx(0x026DF068, 8) == "0300a0e11080bde8"
    assert hx(0x026DE858, 16) == "0800d0e5000050e30100a0131eff2fe1"
    # Gate-Getter (hp_hooks.c bildet sie aus den Rohfeldern nach)
    assert hx(0x026DE9D4, 20) == "140090e5020050e30100a0030000a0131eff2fe1"          # ctrl+0x14 == 2
    assert hx(0x026DE600, 20) == "0800d0e5040050e30100a0030000a0131eff2fe1"          # ctrl+8 == 4
    assert hx(0x026DE2BC, 20) == "140090e5070050e30100a0030000a0131eff2fe1"          # ctrl+0x14 == 7
    assert hx(0x026DE2D4, 8) == "0810d0e5060051e3" and o(0x026DE2EC) == bl(0x026DE2EC, 0x026DE2BC)   # ctrl+8 == 6 | de2bc
    assert hx(0x026DF3CC, 8) == "1900d0e51eff2fe1" and hx(0x026DF3B8, 8) == "140090e5180050e3"       # ctrl+0x19 / +0x14==0x18
    assert o(0x026DF3E0) == bl(0x026DF3E0, 0x026DE2D0) and o(0x026DF3F0) == bl(0x026DF3F0, 0x026DF3CC) and \
        o(0x026DF400) == bl(0x026DF400, 0x026DF3B8)
    assert hx(0x026DE330, 28) == "1310d1e5010051e3020051130200000a030051e304005113" + "1eff2f11"        # ctrl+0x13 in 1..4
    assert hx(0x026DE904, 8) == "140090e50d0050e3" and o(0x026DE920) == bl(0x026DE920, 0x026DE904) and \
        hx(0x026DE928, 4) == "1100d105"                                                  # ctrl+0x14 == 0xd | ctrl+0x11
    # Reihenfolge der Gates im Down-Handler (G2, G3, G4) und im Up-Handler
    assert o(0x02323490) == bl(0x02323490, 0x026DE9D4) and o(0x023234A0) == bl(0x023234A0, 0x026DE600) and \
        o(0x023234B0) == bl(0x023234B0, 0x026DF3D4)
    assert o(0x023243D0) == bl(0x023243D0, 0x026DE9D4) and o(0x023243E0) == bl(0x023243E0, 0x026DE600) and \
        o(0x023243F0) == bl(0x023243F0, 0x026DF3D4)
    # isOn: globales Schalterobjekt, vt+8 (bzw. +0x10), Tail-Call; im Down-Handler selbst benutzt (0x0232351C)
    assert hx(0x026FF660, 4) == "00c0a0e1" and hx(0x026FF670, 24) == "042090e5000092e5103090150830900502 00a0e1".replace(" ", "") + "13ff2fe1"
    assert o(0x0232351C) == bl(0x0232351C, 0x026FF660) and o(0x02318E90) == bl(0x02318E90, 0x026FF660)
    # MF-Getter liefert ein Byte (and r4,r0,#0xff ... mov r0,r4; pop)
    assert hx(0x026F6F4C, 4) == "ff4000e2" and hx(0x026F6F5C, 8) == "0400a0e11080bde8"
    # LV-Screen-vtable: Slots, Basis-Slot 0x5c ruft +0xb8 (Tail), Basis 0x20/0x24 rufen +0xd4/+0xd8
    assert (u(LV_VT + 0xB8), u(LV_VT + 0xD4), u(LV_VT + 0xD8), u(LV_VT + 0x5C)) == (0x0231857C, 0x02323450, 0x023243B4, 0x026D5D54)
    assert (u(LV_VT + 0x20), u(LV_VT + 0x24)) == (0x026D5F38, 0x026D5F8C)
    assert hx(0x026D5D7C, 4) == "b81090e5" and hx(0x026D5D88, 4) == "11ff2fe1"
    assert hx(0x026D5F7C, 4) == "d43090e5" and hx(0x026D5F90, 8) == "d82092e512ff2fe1"
    # Task-Schleife FUN_0230a324 (vtable 0x02A63B18 +0x34): ruft bei Flag 0x10000 Slot 0x5c des aktuellen Screens (-> Periodik)
    assert u(0x02A63B18 + 0x34) == 0x0230A324
    w0, w1 = u(0x0230A6F0), u(0x0230A6F4)
    assert (w0 & 0xFFF00FFF) == 0xE590005C and (w1 & 0x0FFFFFF0) == 0x012FFF30 and (w1 & 15) == (w0 >> 12) & 15
    # malloc: 0x0270C56C -> 0x0270C4EC -> FUN_026efc64 -> tk_get_mpl mit tmo 0 (POL); derselbe Allokator wie operator new
    # (0x02712828), den die Task-Schleife ueber FUN_0230a154 und der Tastenpfad ueber FUN_02317b40 benutzen
    assert s14.branch_target(o(0x0270C56C), 0x0270C56C)[0] == 0x0270C4EC and o(0x026EFCA0) == bl(0x026EFCA0, 0x0272CED8)
    assert hx(0x026EFC84, 4) == "0060a0e3" and hx(0x026EFC90, 4) == "0630a0e1"
    assert s14.branch_target(o(0x02712840), 0x02712840)[0] == 0x026EFC64
    assert u(0x0230A574) == 0x1BFFFEF6 and s14.branch_target(o(0x0230A574), 0x0230A574)[0] == 0x0230A154     # blne
    assert o(0x0230A188) == bl(0x0230A188, 0x02712828)
    # Datei-API: Modus 1 = nur lesen (Flags 0), Modus 0 = 0x102; DacLog-Muster der Firmware "open(2) scheitert -> open(0)"
    assert hx(0x02572DC8, 12) == "000051e30000a0e302010003" and u(0x02572DD0) == 0x03000102
    # ---- Kein Sprung in die Hook-Adressen, Caves frei
    tg = {h[0] for h in HOOKS.values()}
    for img in (org, b74):
        for a in range(0x02100000, 0x02A00000, 4):
            w, = struct.unpack_from("<I", img, a - ROM_BASE)
            if (w & 0x0E000000) == 0x0A000000 and (w >> 28) != 0xF:
                off = w & 0xFFFFFF
                off -= (off & 0x800000) << 1
                assert a + 8 + (off << 2) not in tg, f"Sprung in Hook-Adresse von {a:#x}"
    assert o(HPDC_ADDR, HPDC_SLOT) == b"\xff" * HPDC_SLOT and s(HPDC_ADDR, HPDC_SLOT) == b"\xff" * HPDC_SLOT
    assert s(FD3SN_ADDR + FD3SN_SLOT, 0x02B00000 - FD3SN_ADDR - FD3SN_SLOT).count(b"\xff") == 0x02B00000 - FD3SN_ADDR - FD3SN_SLOT
    assert s(FD3SN_ADDR, len(PATCHES["FD3SC"][2])) == PATCHES["FD3SC"][2] and s(S.HOOK) == bl(S.HOOK, FD3SN_ADDR)
    # ---- lvs+0x83B0..C7: niemand in s74 (Caves) bildet diese Adressen; Gegenprobe: der Scan findet R10/DIAG/fd3
    assert scan_lvs_cells(b74, CAVE_CODE) == [], "lvs+0x83B0..C7 in s74 benutzt"
    assert scan_lvs_cells(b74, CAVE_CODE, s14.R10_OFF, s14.R10_OFF + 3) and scan_lvs_cells(b74, CAVE_CODE, s14.DIAG_OFF, s14.DIAG_OFF + 3)
    assert scan_lvs_cells(b74, CAVE_CODE, F.OFF_PTR, F.OFF_PTR + 7)
    n = 0
    if full:
        assert scan_lvs_cells(org, ORIG_CODE) == [], "lvs+0x83B0..C7 im Original benutzt"
        n = sum((b - a) // 4 for a, b in ORIG_CODE)
    return n


def layout_check():
    """tools/hp/hp_layout.h == tools/hp/read_hpdg.py (alle #define HP_*)."""
    txt = (HP_DIR / "hp_layout.h").read_text()
    n = 0
    for nm, val in re.findall(r"^#define (HP_\w+)\s+(0x[0-9A-Fa-f]+|\d+)u\b", txt, re.M):
        if nm == "HP_LAYOUT_H":
            continue
        assert hasattr(RH, nm), f"{nm} fehlt in read_hpdg.py"
        assert getattr(RH, nm) == int(val, 0), f"{nm}: {val} != {getattr(RH, nm):#x}"
        n += 1
    assert n >= 60, n
    # kein Feld ueberlappt ein anderes; jedes HP_*-Offset des Blocks ist in FIELDS erfasst; Ringe sind Zweierpotenzen
    used = {}
    for nm, (off, k) in RH.FIELDS.items():
        assert off % 4 == 0 and off + 4 * k <= RH.HP_SIZE, nm
        for a in range(off, off + 4 * k, 4):
            assert a not in used, f"Layout: {nm} ueberlappt {used[a]} bei +{a:#x}"
            used[a] = nm
    for nm in dir(RH):
        if re.fullmatch(r"HP_(DN|UP|TK|PL|OP|RING)_\w+", nm):
            assert RH.FIELDS[nm[3:]][0] == getattr(RH, nm), f"{nm} nicht in FIELDS"
    for _t, _r, k, _s in RH.RINGS:
        assert k & (k - 1) == 0
    for nm, off, k in RH.ROWS:
        assert all(a in used for a in range(off, off + 4 * k, 4)), f"Zeile {nm} zeigt auf unbenutzte Worte"
    src = (HP_DIR / "hp_file.c").read_text()
    rows = re.findall(r'\{ "(\w+)",\s*(\d), 0, ([^}]+?) \}', src)
    ev = lambda e: eval(e, {k: getattr(RH, k) for k in dir(RH) if k.startswith("HP_")})
    assert [(a, ev(c), int(b)) for a, b, c in rows] == RH.ROWS, "HPF_ROWS != read_hpdg.ROWS"
    return n


def build():
    fw_facts()
    hcode, hsym = build_hooks()
    vend = check_veneer(hcode, hsym)
    hinfo = audit(hcode, HPDC_ADDR, hsym["__hpd_code_end"], FW_H.values(), veneer_end=vend, name="HPDC")
    assert hsym["__hpd_code_end"] - HPDC_ADDR == len(hcode), "HPDC: Daten hinter dem Code"
    fcode, fsym = build_file()
    finfo = audit(fcode, FD3SN_ADDR, fsym["__hpf_code_end"], S.FW.values(), name="FD3SN")
    hinfo["sym"], finfo["sym"] = hsym, fsym
    res = {"HPDC": (HPDC_ADDR, hcode, DESC_HPDC), "FD3SN": (FD3SN_ADDR, fcode, DESC_FD3SN)}
    hooks = {k: (v[0], v[1], bl(v[0], v[3]), v[4]) for k, v in HOOKS.items()}
    return res, hooks, hinfo, finfo


def version_entries():
    out = {}
    for n, d in VERSIONS.items():
        out[f"VN{n}A"] = (0x0200011C, b"\x0c", bytes([n]), f"Binaeres Versionsfeld KopieA: 1.{n} ({d})")
        out[f"VN{n}B"] = (0x0202001C, b"\x0c", bytes([n]), f"Binaeres Versionsfeld KopieB: 1.{n}")
        out[f"V{n}A"] = (0x02000166, b"12", str(n).encode(), f"ASCII KopieA: Menue 'Ver:1.{n}'")
        out[f"V{n}B"] = (0x02020066, b"12", str(n).encode(), f"ASCII KopieB: 1.{n}")
    return out


# ===========================================================================
# Referenz der Hooks (unabhaengig von hp_hooks.c; arbeitet auf einem Speicherbild e2.Mem)
# ===========================================================================
def ptr_ok(p, span):
    return p % 4 == 0 and 0x40000000 <= p < 0xC0000000 and span <= 0xC0000000 - p


class Env:
    """Antworten der Firmware-Stubs fuer EIN Ereignis (Referenz und Emulator benutzen dieselben Werte)."""
    def __init__(self, now=0, otm_ok=True, malloc=0, mf=0, f3ba8=0, s1=0, s2=0):
        self.now, self.otm_ok, self.malloc, self.mf, self.f3ba8, self.s1, self.s2 = now, otm_ok, malloc, mf, f3ba8, s1, s2
        self.n_malloc = 0

    def t(self):
        return self.now if self.otm_ok else 0


def r_inc(m, a):
    v = m.r32(a)
    if v != M32:
        m.wr(a, 4, v + 1)


def r_get(m, env, create):
    if not m.r32(MGR_GUARD) & 1:
        return 0
    lvs = m.r32(MGR_LVS)
    if lvs == 0 or not ptr_ok(lvs, 0xE000) or m.r32(lvs) != LVS_VT:
        return 0
    p, c = m.r32(lvs + RH.HP_OFF_PTR), m.r32(lvs + RH.HP_OFF_PCHK)
    if c == p ^ RH.HP_PTR_MAGIC and ptr_ok(p, RH.HP_SIZE) and m.r32(p) == RH.HP_MAGIC and m.r32(p + 4) == p and \
            m.r32(p + 8) == RH.HP_SIZE:
        return p
    if not create:
        return 0
    st = m.r32(lvs + RH.HP_OFF_ASTAT)
    if st & 0xFF >= RH.HP_TRIES or st >> 8:
        return 0
    st += 1
    m.wr(lvs + RH.HP_OFF_ASTAT, 4, st)
    env.n_malloc += 1
    q = env.malloc
    if q == 0:
        return 0
    if not ptr_ok(q, RH.HP_SIZE):
        m.wr(lvs + RH.HP_OFF_ASTAT, 4, st | 0x100)
        return 0
    d, o = m.find(q, RH.HP_SIZE)
    d[o:o + RH.HP_SIZE] = bytes(RH.HP_SIZE)
    for off, v in ((4, q), (8, RH.HP_SIZE), (12, RH.HP_LAYOUT), (RH.HP_H_TALLOC, env.t()), (RH.HP_H_STUCKN, RH.HP_STUCK_N),
                   (RH.HP_TK_DTMIN, M32), (RH.HP_PL_STATE, 2), (0, RH.HP_MAGIC)):
        m.wr(q + off, 4, v)
    m.wr(lvs + RH.HP_OFF_PTR, 4, q)
    m.wr(lvs + RH.HP_OFF_PCHK, 4, q ^ RH.HP_PTR_MAGIC)
    return q


def r_read(m, this):
    s = dict(ok=0, f0=0xFF, f3=0xFF, b10f=0xFF, b110=0xFF, b113=0xFF, b168=0xFF, mov=0xFF, c8=0xFF, c13=0xFF, c11=0xFF,
             c19=0xFF, c14=M32, cam=0)
    if not ptr_ok(this, 0x170):
        return s
    s["ok"] = 1
    for k, off in (("f0", 0xF0), ("f3", 0xF3), ("mov", 0xEF), ("b10f", 0x10F), ("b110", 0x110), ("b113", 0x113), ("b168", 0x168)):
        s[k] = m.r8(this + off)
    ctrl = m.r32(this + 8)
    if ptr_ok(ctrl, 0x20):
        s["ok"] |= 2
        s.update(c8=m.r8(ctrl + 8), c13=m.r8(ctrl + 0x13), c11=m.r8(ctrl + 0x11), c19=m.r8(ctrl + 0x19), c14=m.r32(ctrl + 0x14))
    cam = m.r32(this + 0xB4)
    if ptr_ok(cam, 0x40):
        s["ok"] |= 4
        s["cam"] = cam
    return s


def g_busy(s):
    return s["c8"] == 6 or s["c14"] == 7 or s["c19"] != 0 or s["c14"] == 0x18


def g_gate(s, f3b):
    """Index 0 kein Gate, 1..11 A..K, 12 L, 13 Zeiger. Reihenfolge notes/halfpress_flaky2.md G1..G11."""
    if s["ok"] != 7:
        return 13
    order = [s["f3"] == 0, s["c14"] == 2, s["c8"] == 4, g_busy(s), s["f0"] == 4, bool(f3b), 1 <= s["c13"] <= 4,
             s["f0"] in (2, 3), s["c14"] == 0xD or s["c11"] != 0, s["f0"] == 0, s["f0"] == 5]
    for i, hit in enumerate(order):
        if hit:
            return i + 1
    return 0 if s["f0"] == 1 else 12


def g_obst(s, mf, f3b, s2):
    if s["ok"] != 7:
        return 10
    if s["f0"] == 4:
        return 11
    for i, hit in enumerate([s["f0"] != 1, s["f3"] == 0, mf != 0, bool(s2), s["c8"] != 2, g_busy(s), 1 <= s["c13"] <= 4,
                             s["c14"] == 0xD or s["c11"] != 0, bool(f3b)]):
        if hit:
            return i + 1
    return 0


def r_ev(m, b, ring, n, seqoff, t, kind, gate, s, mf, s1, s2, f3b, aux):
    seq = m.r32(b + seqoff)
    e = b + ring + (seq % n) * RH.HP_EV
    fl = s["ok"] | (RH.HP_FL_F3BA8 if f3b else 0) | (RH.HP_FL_MOVIE if s["ok"] & 1 and s["mov"] else 0)
    raw = struct.pack("<I4B4B4BI4BII", t & M32, ord(kind), ord(gate), s["f0"], s["f3"], s["b10f"], s["b110"], s["b113"], s["b168"],
                      s["c8"], s["c13"], s["c11"], s["c19"], s["c14"], mf & 0xFF, s1 & 0xFF, s2 & 0xFF, fl, seq, aux & M32)
    d, o = m.find(e, RH.HP_EV)
    d[o:o + RH.HP_EV] = raw
    m.wr(b + seqoff, 4, seq + 1)


def r_getters(s, env):
    if s["ok"] & 4:
        return env.mf & 0xFF, int(env.f3ba8 != 0)
    return 0xFF, 0


def ref_down(m, env, this, key):
    b = r_get(m, env, True)
    if not b:
        return None
    if key != 0:
        r_inc(m, b + RH.HP_DN_OTHER)
        return ("other",)
    s = r_read(m, this)
    mf, f3b = r_getters(s, env)
    s1, s2 = int(env.s1 != 0), int(env.s2 != 0)
    g = g_gate(s, f3b)
    r_inc(m, b + RH.HP_DN_TOTAL)
    if s["ok"] != 7:
        r_inc(m, b + RH.HP_DN_NOSNAP)
    if mf == 0:
        r_inc(m, b + RH.HP_DN_MF)
        r_inc(m, b + RH.HP_DN_GATE + 4 * g)
    else:
        r_inc(m, b + RH.HP_DN_AF)
    m.wr(b + RH.HP_DN_LAST, 4, env.t())
    gc = "-" if g == 0 else "?" if g == 13 else chr(0x40 + g)
    r_ev(m, b, RH.HP_RING_DN, RH.HP_N_DN, RH.HP_DN_SEQ, env.t(), "D", gc, s, mf, s1, s2, f3b, m.r32(b + RH.HP_DN_TOTAL))
    return ("D", g, mf)


def ref_up(m, env, this, key):
    b = r_get(m, env, True)
    if not b:
        return None
    if key != 0:
        r_inc(m, b + RH.HP_UP_OTHER)
        return ("other",)
    s = r_read(m, this)
    mf, f3b = r_getters(s, env)
    s1, s2 = int(env.s1 != 0), int(env.s2 != 0)
    if s["ok"] != 7: fate = 6
    elif s["f3"] == 0: fate = 1
    elif s["c14"] == 2: fate = 2
    elif s["c8"] == 4: fate = 3
    elif g_busy(s): fate = 4
    elif s["f0"] == 4: fate = 0
    else: fate = 5
    r_inc(m, b + RH.HP_UP_TOTAL)
    if mf == 0:
        r_inc(m, b + RH.HP_UP_MF)
    r_inc(m, b + RH.HP_UP_FATE + 4 * fate)
    m.wr(b + RH.HP_UP_LAST, 4, env.t())
    r_ev(m, b, RH.HP_RING_UP, RH.HP_N_UP, RH.HP_UP_SEQ, env.t(), "U", chr(0x30 + fate), s, mf, s1, s2, f3b, m.r32(b + RH.HP_UP_TOTAL))
    return ("U", fate, mf)


def ref_tick(m, env, this):
    b = r_get(m, env, True)
    if not b:
        return None
    R, W = m.r32, lambda o, v: m.wr(b + o, 4, v)
    if not env.otm_ok:
        r_inc(m, b + RH.HP_TK_OTMERR)
        W(RH.HP_TK_HAVE, 0)
    else:
        now = env.now
        if R(b + RH.HP_TK_TOTAL) == 0:
            W(RH.HP_TK_FIRST, now)
        if R(b + RH.HP_TK_HAVE) == 1:
            dt = (now - R(b + RH.HP_TK_LAST)) & M32
            r_inc(m, b + RH.HP_TK_DT + 4 * sum(dt >= x for x in RH.DT_LIMITS))
            r_inc(m, b + RH.HP_TK_DTN)
            W(RH.HP_TK_DTSUM, min(R(b + RH.HP_TK_DTSUM) + dt, M32))
            W(RH.HP_TK_DTMIN, min(R(b + RH.HP_TK_DTMIN), dt))
            W(RH.HP_TK_DTMAX, max(R(b + RH.HP_TK_DTMAX), dt))
        W(RH.HP_TK_LAST, now)
        W(RH.HP_TK_HAVE, 1)
    r_inc(m, b + RH.HP_TK_TOTAL)
    s1 = int(env.s1 != 0)
    prev = R(b + RH.HP_PL_STATE)
    s = r_read(m, this)
    if s1:
        r_inc(m, b + RH.HP_PL_HELD)
    if s["ok"] & 1 and s["f0"] == 4:
        r_inc(m, b + (RH.HP_PL_HOPEN if s1 else RH.HP_PL_OPENNO))
    rise, fall = s1 and prev == 0, not s1 and prev == 1
    mf, f3b, s2, obs = 0xFF, 0, 0xFF, 10
    if rise or fall or (s1 and s["ok"] & 1 and s["f0"] == 1):
        mf, f3b = r_getters(s, env)
        s2 = int(env.s2 != 0)
        obs = g_obst(s, mf, f3b, s2)
    tot, out = R(b + RH.HP_TK_TOTAL), ["T"]
    if rise:
        r_inc(m, b + RH.HP_PL_RISE)
        if mf == 0:
            r_inc(m, b + RH.HP_PL_RISEMF)
        r_inc(m, b + RH.HP_PL_FIX + 4 * obs)
        r_ev(m, b, RH.HP_RING_PL, RH.HP_N_PL, RH.HP_PL_SEQ, env.t(), "P", chr(0x61 + obs), s, mf, s1, s2, f3b, tot)
        out.append(("P", obs))
    elif fall:
        r_inc(m, b + RH.HP_PL_FALL)
        r_ev(m, b, RH.HP_RING_PL, RH.HP_N_PL, RH.HP_PL_SEQ, env.t(), "p", chr(0x61 + obs), s, mf, s1, s2, f3b, tot)
        out.append(("p", obs))
    run = 0
    if s1 and s["ok"] == 7 and s["f0"] == 1 and mf == 0:
        run = min(R(b + RH.HP_PL_RUN) + 1, M32)
        r_inc(m, b + RH.HP_PL_STPOLLS)
        if run == RH.HP_STUCK_N:
            r_inc(m, b + RH.HP_PL_STUCK)
            r_inc(m, b + RH.HP_PL_STOBS + 4 * obs)
            if obs == 0:
                r_inc(m, b + RH.HP_PL_STFIX)
            r_ev(m, b, RH.HP_RING_PL, RH.HP_N_PL, RH.HP_PL_SEQ, env.t(), "S", chr(0x61 + obs), s, mf, s1, s2, f3b, tot)
            out.append(("S", obs))
        W(RH.HP_PL_STMAX, max(R(b + RH.HP_PL_STMAX), run))
    W(RH.HP_PL_RUN, run)
    W(RH.HP_PL_STATE, s1)
    return out


def ref_op(m, env, this, rc, c8pre):
    b = r_get(m, env, False)
    if not b:
        return None
    s = r_read(m, this)
    op = s["b10f"] & 15
    r_inc(m, b + RH.HP_OP_TOTAL)
    r_inc(m, b + RH.HP_OP_ALL + 4 * op)
    if rc:
        r_inc(m, b + RH.HP_OP_SENT)
    else:
        r_inc(m, b + RH.HP_OP_NOTSENT)
        r_inc(m, b + RH.HP_OP_NS + 4 * op)
        r_inc(m, b + (RH.HP_OP_NS_C80 if c8pre == 0 else RH.HP_OP_NS_C8X))
    aux = s["b10f"] | c8pre << 8 | (1 if rc else 0) << 16 | (rc & 0xFF) << 24
    r_ev(m, b, RH.HP_RING_OP, RH.HP_N_OP, RH.HP_OP_SEQ, env.t(), "O", "1" if rc else "0", s, 0xFF, 0xFF, 0xFF, 0, aux)
    return ("O", bool(rc))


# ===========================================================================
# Emulator der Hooks (unicorn): Image s74 + HPDC + 4 Hooks; gestartet wird AN der Hook-Adresse im Firmware-Code,
# gestoppt beim Folgebefehl. CAVED und die ctrl-Getter laufen echt (ROM), der Rest sind Stubs.
# ===========================================================================
SP0 = e2.STK_SP - 0x100
HLAY = {   # lvs, this, ctrl, cam, Halde, Fenster
    "LOW": dict(lvs=0x40100000, this=0x40500000, ctrl=0x40501184, cam=0x40502000, heap=0x40540000, maps=[]),
    "HIGH": dict(lvs=0x84000000, this=0x9A000000, ctrl=0x9A001184, cam=0x9A002000, heap=0xC0000000 - RH.HP_SIZE,
                 maps=[(0x84000000, 0x10000), (0x9A000000, 0x4000), (0xBFFF0000, 0x10000)]),
    "MIX": dict(lvs=0x40100000, this=0xBFFF0000, ctrl=0x40501184, cam=0xBFFF2000, heap=0x87D50000,
                maps=[(0xBFFF0000, 0x10000), (0x87D50000, 0x4000)]),
}
HOOK_AT = {"D": HOOKS["HDG2"][0], "U": HOOKS["HUP"][0], "T": HOOKS["HTK"][0], "O": HOOKS["HOP"][0]}


class HEmu:
    def __init__(self, hcode, lay):
        from unicorn import Uc, UC_ARCH_ARM, UC_MODE_ARM, UC_PROT_READ, UC_PROT_EXEC, UC_PROT_ALL
        rom = bytearray((ROOT / f"build/fwdc230b_dec_{BASE_TAG}.bin").read_bytes()[:0x1000000])
        put = lambda a, b: rom.__setitem__(slice(a - ROM_BASE, a - ROM_BASE + len(b)), b)
        put(HPDC_ADDR, hcode)
        for nm, (addr, _o, base, tgt, _d) in HOOKS.items():
            assert rom[addr - ROM_BASE:addr - ROM_BASE + 4] == base
            put(addr, bl(addr, tgt))
        for k in ("otm", "malloc", "is_af", "f3ba8", "ison", "df03c"):
            put(FW_H[k], bytes.fromhex("1eff2fe1"))
        self.uc = uc = Uc(UC_ARCH_ARM, UC_MODE_ARM)
        uc.mem_map(ROM_BASE, 0x1000000, UC_PROT_READ | UC_PROT_EXEC)
        uc.mem_write(ROM_BASE, bytes(rom))
        uc.mem_map(0x40000000, 0x00600000, UC_PROT_ALL)
        uc.mem_map(e2.STK_LO, 0x110000, UC_PROT_ALL)
        for b0, sz in lay["maps"]:
            uc.mem_map(b0, sz, UC_PROT_ALL)

    def run(self, m, kind, env, regs, flags, opx=None):
        """Ein Hook-Durchlauf. regs = r0..r12; opx = (rc, c8_nachher|None) fuer 'O'. Rueckgabe dict."""
        from unicorn import UC_HOOK_CODE, UC_HOOK_MEM_WRITE, UC_HOOK_MEM_UNMAPPED
        from unicorn.arm_const import (UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3, UC_ARM_REG_R12,
                                       UC_ARM_REG_SP, UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_CPSR)
        uc = self.uc
        for base, d in m.reg.items():
            uc.mem_write(base, bytes(d))
        out = dict(calls=[], writes=[], errs=[], n_malloc=0, df=None)
        rd = lambda k: uc.reg_read(UC_ARM_REG_R0 + k)

        def on_code(u, a, size, _):
            r = [rd(k) for k in range(4)]
            if a == FW_H["otm"]:
                out["calls"].append("otm")
                if env.otm_ok:
                    u.mem_write(r[0], struct.pack("<II", 0, env.now & M32))
                    u.reg_write(UC_ARM_REG_R0, 0)
                else:
                    u.reg_write(UC_ARM_REG_R0, 0xFFFFFFEF)
            elif a == FW_H["malloc"]:
                assert (r[0], r[1], r[2]) == (0, RH.HP_SIZE, 0), f"malloc-Argumente {r}"
                out["n_malloc"] += 1
                u.reg_write(UC_ARM_REG_R0, env.malloc)
            elif a in (FW_H["is_af"], FW_H["f3ba8"]):
                out["calls"].append(("is_af" if a == FW_H["is_af"] else "f3ba8", r[0]))
                u.reg_write(UC_ARM_REG_R0, env.mf if a == FW_H["is_af"] else env.f3ba8)
            elif a == FW_H["ison"]:
                assert r[1] == 0 and r[0] in (0, 1), f"isOn({r[0]},{r[1]})"
                out["calls"].append(("ison", r[0]))
                u.reg_write(UC_ARM_REG_R0, env.s2 if r[0] else env.s1)
            elif a == FW_H["df03c"]:
                assert out["df"] is None, "FUN_026df03c zweimal"
                out["df"] = (tuple(r), u.reg_read(UC_ARM_REG_SP))
                if opx[1] is not None:
                    u.mem_write(regs[0] + 8, bytes([opx[1]]))
                for k, v in ((1, 0xDEAD0001), (2, 0xDEAD0002), (3, 0xDEAD0003)):
                    u.reg_write(UC_ARM_REG_R0 + k, v)
                u.reg_write(UC_ARM_REG_R12, 0xDEAD000C)
                u.reg_write(UC_ARM_REG_R0, opx[0])
        hs = [uc.hook_add(UC_HOOK_CODE, on_code, begin=FW_H[k], end=FW_H[k]) for k in ("otm", "malloc", "is_af", "f3ba8", "ison", "df03c")]
        hs.append(uc.hook_add(UC_HOOK_MEM_WRITE, lambda u, acc, a, n, v, d: out["writes"].append((a, n))))
        hs.append(uc.hook_add(UC_HOOK_MEM_UNMAPPED, lambda u, acc, a, n, v, d: out["errs"].append((acc, hex(a))) or False))
        cnt = [0]
        hs.append(uc.hook_add(UC_HOOK_CODE, lambda u, a, sz, d: cnt.__setitem__(0, cnt[0] + 1), begin=HPDC_ADDR,
                              end=HPDC_ADDR + HPDC_SLOT))
        uc.reg_write(UC_ARM_REG_CPSR, 0x1F | flags << 28)       # zuerst (Moduswechsel tauscht sp/lr)
        for k, v in enumerate(regs):
            uc.reg_write(UC_ARM_REG_R0 + k, v)
        uc.reg_write(UC_ARM_REG_SP, SP0)
        uc.reg_write(UC_ARM_REG_LR, 0x0BADBAD0)
        at = HOOK_AT[kind]
        uc.ctl_remove_cache(ROM_BASE, ROM_BASE + 0x1000000)
        try:
            uc.emu_start(at, at + 4, count=200000)
        except Exception as ex:                      # noqa: BLE001
            out["errs"].append(str(ex))
        for h in hs:
            uc.hook_del(h)
        out["pc"], out["sp"] = uc.reg_read(UC_ARM_REG_PC), uc.reg_read(UC_ARM_REG_SP)
        out["regs"] = [rd(k) for k in range(13)]
        out["flags"] = uc.reg_read(UC_ARM_REG_CPSR) >> 28
        out["insn"] = cnt[0]
        for base, d in m.reg.items():
            d[:] = bytes(uc.mem_read(base, len(d)))
        return out


def hmem(lay):
    m = e2.Mem()
    m.add(lay["lvs"], 0xE000)
    for a in {MGR_GUARD & ~0xFFF, MGR_LVS & ~0xFFF}:
        m.add(a, 0x1000)
    for k in ("this", "ctrl", "cam"):
        m.add(lay[k] & ~0xFFF, 0x1000)
    return m


def selftest_hooks(hcode, n, seed):
    """Zufallsfolgen Down/Up/Periodik/op je Adresslayout: ARM == Referenz (alle Speicherbereiche bytegenau), Vertrag der
    Hook-Stellen (Rueckgabe, Register, Flags, sp), Schreiben nur Block / lvs+0x83B0..BB / (Down: DIAG) / Stack."""
    rnd = random.Random(seed)
    tot, worst = Counter(), dict(ins=0, ins_alloc=0, stk=0)
    sample = None
    for lname, lay in HLAY.items():
        emu = HEmu(hcode, lay)
        L, TH, CT, CA = lay["lvs"], lay["this"], lay["ctrl"], lay["cam"]
        heap = lay["heap"]
        for seq in range(max(4, n // 400)):
            # ---- "Einschalten": lvs genullt, Halde frisch
            m = hmem(lay)
            hreg = m.add(heap, RH.HP_SIZE)
            m.reg[hreg][:] = bytes(rnd.getrandbits(8) for _ in range(256)) * (RH.HP_SIZE // 256)
            m.wr(MGR_GUARD, 4, 1); m.wr(MGR_LVS, 4, L); m.wr(L, 4, LVS_VT)
            m.wr(TH + 8, 4, CT); m.wr(TH + 0xB4, 4, CA)
            diag = (0, 0, 0, 0, 0)
            scen = rnd.choice(["ok"] * 5 + ["fail3", "fail", "rej_hi", "rej_unal"])
            if seq == 0:
                scen = "ok"                          # je Layout mindestens ein normaler Lauf (Beispielblock fuer Ende-zu-Ende)
            fails = {"ok": 0, "fail3": 3, "fail": 99, "rej_hi": 0, "rej_unal": 0}[scen]
            now = rnd.choice((0, 5000, 0xFFFFF000, rnd.getrandbits(32)))
            s1, corr_left = 0, 3                     # hoechstens 3 Block-Stoerungen je Einschalten (sonst HP_TRIES erschoepft)
            for i in range(400):
                # ---- Zustand des Screens / Controllers
                f0 = rnd.choice((1, 1, 1, 1, 4, 4, 4, 0, 0, 5, 2, 3, 7))
                for off, v in ((0xF0, f0), (0xF3, rnd.choice((1, 1, 1, 1, 1, 1, 0))), (0xEF, rnd.choice((0, 0, 1))),
                               (0x10F, rnd.choice((0, 3, 3, 4, 4, 6, 9, 13, 0x25))), (0x110, rnd.randrange(5)),
                               (0x113, rnd.choice((0, 0, 1))), (0x168, rnd.choice((0, 0, 1)))):
                    m.wr(TH + off, 1, v)
                m.wr(CT + 8, 1, rnd.choice((2, 2, 2, 2, 2, 0, 4, 6, 3, 5)))
                m.wr(CT + 0x13, 1, rnd.choice((0, 0, 0, 0, 0, 0, 1, 2, 3, 4, 5)))
                m.wr(CT + 0x14, 4, rnd.choice((0, 0, 0, 0, 0, 0, 2, 7, 0xD, 0x18, 0x102, 0x10D, rnd.getrandbits(32))))
                m.wr(CT + 0x11, 1, rnd.choice((0, 0, 0, 0, 0, 1)))
                m.wr(CT + 0x19, 1, rnd.choice((0, 0, 0, 0, 0, 0, 1)))
                kind = rnd.choice("TTTTTTDDDUUUOO")
                # ---- Stoerungen
                fault = rnd.choices(["none", "guard", "lvs0", "lvsun", "vt", "magic", "chk", "ptrjunk"],
                                    [90, 1.5, 1, 1, 1.5, 2, 1.5, 1.5])[0]
                if fault in ("magic", "chk", "ptrjunk"):
                    fault, corr_left = (fault, corr_left - 1) if corr_left > 0 else ("none", 0)
                save = (m.r32(MGR_GUARD), m.r32(MGR_LVS), m.r32(L))
                if fault == "guard": m.wr(MGR_GUARD, 4, rnd.choice((0, 2)))
                elif fault == "lvs0": m.wr(MGR_LVS, 4, 0)
                elif fault == "lvsun":               # CAVED (Stufe 14) prueft den lvs-Zeiger nur auf 0 -> bei Down nur gemappt
                    m.wr(MGR_LVS, 4, L + 2 if kind == "D" else rnd.choice((L + 2, 0xC0000000, 0x3FFFF000)))
                elif fault == "vt": m.wr(L, 4, LVS_VT ^ 8)
                elif fault == "magic" and m.r32(L + RH.HP_OFF_PTR) == heap: m.wr(heap, 4, RH.HP_MAGIC ^ 1)
                elif fault == "chk": m.wr(L + RH.HP_OFF_PCHK, 4, m.r32(L + RH.HP_OFF_PCHK) ^ 0x10)
                elif fault == "ptrjunk":
                    j = rnd.choice((heap + 0x100, 0xC0000000, 2, TH))
                    m.wr(L + RH.HP_OFF_PTR, 4, j); m.wr(L + RH.HP_OFF_PCHK, 4, j ^ RH.HP_PTR_MAGIC)
                # Zeigervarianten (Down: CAVED dereferenziert ctrl/cam ungeprueft ausser auf 0 -> dort nur ok/0)
                ctrl_k = rnd.choices(["ok", "null", "unal", "hi", "lo"], [88, 4, 3, 3, 2])[0]
                cam_k = rnd.choices(["ok", "null", "unal", "hi", "lo"], [88, 4, 3, 3, 2])[0]
                this_k = rnd.choices(["ok", "unal"], [96, 4])[0]
                if kind == "D":
                    ctrl_k, cam_k, this_k = (ctrl_k if ctrl_k in ("ok", "null") else "ok"), (cam_k if cam_k in ("ok", "null") else "ok"), "ok"
                if kind == "O" and ctrl_k not in ("ok", "unal"):
                    ctrl_k = "ok"                    # die Firmware liest ctrl+8 dort selbst (FUN_026de858)
                pv = lambda k, base: {"ok": base, "null": 0, "unal": base + 2, "hi": 0xC0000000, "lo": 0x3FFFFFFC}[k]
                m.wr(TH + 8, 4, pv(ctrl_k, CT)); m.wr(TH + 0xB4, 4, pv(cam_k, CA))
                this = TH + (2 if this_k == "unal" else 0)
                if this_k == "unal":                 # die Firmware liest dann this+2+8 usw.: dort gueltige Zeiger ablegen
                    m.wr(this + 8, 4, CT); m.wr(this + 0xB4, 4, CA)
                # ---- Stub-Antworten
                now = (now + rnd.choice((1, 3, 8, 16, 17, 33, 34, 50, 66, 99, 130, 240, 400, 900, 1500))) & M32
                if rnd.random() < 0.3:
                    s1 = rnd.choice((0, 1, 1, 0x100))
                blk_valid = r_get(F.copy_mem(m), Env(), False)
                mal = 0
                if not blk_valid:
                    st = m.r32(L + RH.HP_OFF_ASTAT)
                    if scen == "rej_hi": mal = rnd.choice((0xC0000000 - RH.HP_SIZE + 4, 0xC0000000, 0xFFFFF000, 0x3FFFE000))
                    elif scen == "rej_unal": mal = heap + rnd.choice((1, 2, 3))
                    elif (st & 0xFF) >= fails: mal = heap
                env = Env(now=now, otm_ok=rnd.random() > 0.03, malloc=mal, mf=rnd.choice((0, 0, 0, 0, 1, 2, 0xFF)),
                          f3ba8=rnd.choice((0, 0, 0, 0, 0, 0, 1, 0x100)), s1=s1, s2=rnd.choice((0, 0, 0, 0, 1, 0x100)))
                key = rnd.choice((0, 0, 0, 0, 1, 6, 0x1E, 0x27))
                rc, c8pre = rnd.choice((1, 1, 0, 0, 0x100, 0xFFFFFFFF)), None
                regs = [rnd.getrandbits(32) for _ in range(13)]
                flags = rnd.getrandbits(4)
                opx = None
                if kind == "D":
                    regs[4], regs[9] = this, key
                elif kind == "U":
                    regs[0] = regs[4] = this
                    regs[1] = key
                elif kind == "T":
                    regs[0] = regs[4] = this
                else:
                    cv = m.r32(this + 8)
                    regs[0], regs[4] = cv, this
                    c8pre = m.r8(cv + 8)
                    c8post = rnd.choice((None, None, 0, 2, 4))
                    opx = (rc, c8post)
                # ---- Referenz
                mr = F.copy_mem(m)
                renv = Env(env.now, env.otm_ok, env.malloc, env.mf, env.f3ba8, env.s1, env.s2)
                if kind == "D":
                    res = ref_down(mr, renv, this, key)
                    af = env.mf != 0
                    cam0, ctrl0 = cam_k == "null", ctrl_k == "null"
                    st14 = dict(f0=mr.r8(TH + 0xF0), f3=mr.r8(TH + 0xF3), c8=mr.r8(CT + 8), c13=mr.r8(CT + 0x13),
                                c14=mr.r8(CT + 0x14), c11=mr.r8(CT + 0x11), c19=mr.r8(CT + 0x19), f3ba8=env.f3ba8 != 0)
                    c14w = mr.r32(CT + 0x14)
                    st14.update(de9d4=c14w == 2, de600=st14["c8"] == 4, de328=1 <= st14["c13"] <= 4,
                                df3d4=st14["c8"] == 6 or c14w == 7 or st14["c19"] != 0 or c14w == 0x18,
                                de918=c14w == 0xD or st14["c11"] != 0)
                    lv_ok = fault not in ("guard", "lvs0", "lvsun", "vt")
                    if lv_ok:
                        dw = [mr.r32(L + s14.DIAG_OFF + 4 * k) for k in range(5)]
                        dn = s14.ref_diag(tuple(dw), st14, key, af, cam0, ctrl0)
                        for k in range(5):
                            mr.wr(L + s14.DIAG_OFF + 4 * k, 4, dn[k])
                    if res and res[0] == "D" and key == 0 and not af and not cam0 and not ctrl0:
                        g14 = s14.ref_gate(st14)             # Gegenprobe: eigene Gate-Bestimmung == Referenz der Stufe 14
                        assert (chr(0x40 + res[1]) if res[1] else None) == g14, (res, g14)
                elif kind == "U":
                    res = ref_up(mr, renv, this, key)
                elif kind == "T":
                    res = ref_tick(mr, renv, this)
                else:
                    if opx[1] is not None:
                        mr.wr(cv + 8, 1, opx[1])
                    res = ref_op(mr, renv, this, rc, c8pre)
                # ---- Emulator
                out = emu.run(m, kind, env, regs, flags, opx)
                at = HOOK_AT[kind]
                ctx = f"{lname} Folge {seq} Ereignis {i} {kind} ({fault}/{ctrl_k}/{cam_k}/{this_k}/{scen})"
                assert not out["errs"] and out["pc"] == at + 4 and out["sp"] == SP0, (ctx, out["errs"], hex(out["pc"]))
                for base, d in m.reg.items():
                    if bytes(d) != bytes(mr.reg[base]):
                        k = next(j for j in range(len(d)) if d[j] != mr.reg[base][j])
                        raise AssertionError(f"{ctx}: Speicher {base:#x}+{k:#x} != Referenz")
                assert out["n_malloc"] == renv.n_malloc, (ctx, out["n_malloc"], renv.n_malloc)
                assert out["regs"][4:12] == regs[4:12], f"{ctx}: r4-r11"
                if kind == "D":
                    assert out["regs"][0] == m.r8(TH + 0xF3), f"{ctx}: r0 != [this+0xf3]"
                elif kind == "U":
                    assert out["regs"][0] == m.r8(this + 0xF3) and out["regs"][1:4] == regs[1:4] and out["regs"][12] == regs[12]
                    assert out["flags"] == flags, f"{ctx}: Flags"
                elif kind == "T":
                    assert out["regs"][0] == m.r32(this + 0xB4) and out["regs"][1:4] == regs[1:4] and out["regs"][12] == regs[12]
                    assert out["flags"] == flags, f"{ctx}: Flags"
                else:
                    assert out["df"] == (tuple(regs[0:4]), SP0 - 16), f"{ctx}: Argumente/sp an FUN_026df03c {out['df']}"
                    assert out["regs"][0] == rc & M32, f"{ctx}: Rueckgabe"
                # Aufrufe: nur die erlaubten, Getter nur mit cam
                for c in out["calls"]:
                    if isinstance(c, tuple) and c[0] in ("is_af", "f3ba8"):
                        assert c[1] == m.r32(this + 0xB4) and ptr_ok(c[1], 0x40) or kind == "D", (ctx, c)
                if kind == "O":
                    assert all(c == "otm" for c in out["calls"]), f"{ctx}: op-Hook ruft Getter"
                if res is None and kind != "D":
                    assert not out["calls"], f"{ctx}: Firmware-Aufrufe ohne Block {out['calls']}"
                # Schreibzugriffe
                blk = r_get(F.copy_mem(m), Env(), False)
                lo = SP0
                for a, sz in out["writes"]:
                    if SP0 - 0x400 <= a < SP0:
                        lo = min(lo, a)
                        continue
                    ok = (heap <= a and a + sz <= heap + RH.HP_SIZE) or (L + RH.HP_OFF_PTR <= a and a + sz <= L + RH.HP_OFF_FNUM) or \
                         (kind == "D" and L + s14.DIAG_OFF <= a and a + sz <= L + s14.DIAG_OFF + 20)
                    assert ok, f"{ctx}: schreibt {a:#x} ({sz})"
                if fault in ("guard", "lvs0", "lvsun", "vt"):
                    assert not [w for w in out["writes"] if not SP0 - 0x400 <= w[0] < SP0], f"{ctx}: Schreiben ohne lvs"
                alloc = out["n_malloc"] > 0
                worst["stk"] = max(worst["stk"], SP0 - lo)
                worst["ins_alloc" if alloc else "ins"] = max(worst["ins_alloc" if alloc else "ins"], out["insn"])
                # Statistik
                tot[kind] += 1
                tot["fault_" + fault] += 1
                if res is None:
                    tot["noblk"] += 1
                elif kind == "D" and res[0] == "D":
                    tot[f"gate{res[1]}"] += res[2] == 0
                elif kind == "U" and res[0] == "U":
                    tot[f"fate{res[1]}"] += 1
                elif kind == "T":
                    for x in res[1:]:
                        tot[f"{x[0]}obs{x[1]}"] += 1
                elif kind == "O":
                    tot["sent" if res[1] else "notsent"] += 1
                if out["n_malloc"]:
                    tot["malloc_" + ("ok" if blk and m.r32(L + RH.HP_OFF_ASTAT) < 0x100 else "0" if env.malloc == 0 else "rej")] += 1
                # Stoerung zuruecknehmen (Block-Magic/Pruefwort bleiben kaputt -> naechster Hook legt neu an)
                m.wr(MGR_GUARD, 4, save[0]); m.wr(MGR_LVS, 4, save[1]); m.wr(L, 4, save[2])
                if this_k == "unal":
                    m.wr(this + 8, 4, 0); m.wr(this + 0xB4, 4, 0)
            st = m.r32(L + RH.HP_OFF_ASTAT)
            assert (st & 0xFF) <= RH.HP_TRIES, f"{lname}: malloc-Versuche {st:#x}"
            if scen == "fail":
                assert st == RH.HP_TRIES and not r_get(F.copy_mem(m), Env(), False), "malloc 0: genau HP_TRIES Versuche"
            if scen.startswith("rej"):
                assert st == 0x101, f"abgelehnter Zeiger: {st:#x}"
            tot["scen_" + scen] += 1
            bv = r_get(F.copy_mem(m), Env(), False)
            if bv:                                   # Invarianten des Blocks (unabhaengig von der Referenz): Histogramm-Summen
                R_ = lambda o, k=1: sum(m.r32(bv + o + 4 * j) for j in range(k))
                inv = [(R_(RH.HP_TK_DT, 12), R_(RH.HP_TK_DTN)), (R_(RH.HP_DN_GATE, 16), R_(RH.HP_DN_MF)),
                       (R_(RH.HP_DN_MF) + R_(RH.HP_DN_AF), R_(RH.HP_DN_TOTAL)), (R_(RH.HP_UP_FATE, 8), R_(RH.HP_UP_TOTAL)),
                       (R_(RH.HP_PL_FIX, 12), R_(RH.HP_PL_RISE)), (R_(RH.HP_PL_STOBS, 12), R_(RH.HP_PL_STUCK)),
                       (R_(RH.HP_OP_SENT) + R_(RH.HP_OP_NOTSENT), R_(RH.HP_OP_TOTAL)), (R_(RH.HP_OP_ALL, 16), R_(RH.HP_OP_TOTAL)),
                       (R_(RH.HP_OP_NS, 16), R_(RH.HP_OP_NOTSENT)), (R_(RH.HP_OP_NS_C80) + R_(RH.HP_OP_NS_C8X), R_(RH.HP_OP_NOTSENT)),
                       (R_(RH.HP_DN_SEQ), R_(RH.HP_DN_TOTAL)), (R_(RH.HP_UP_SEQ), R_(RH.HP_UP_TOTAL)),
                       (R_(RH.HP_OP_SEQ), R_(RH.HP_OP_TOTAL)),
                       (R_(RH.HP_PL_SEQ), R_(RH.HP_PL_RISE) + R_(RH.HP_PL_FALL) + R_(RH.HP_PL_STUCK))]
                assert all(a == b for a, b in inv), f"{lname} Folge {seq}: Block-Invarianten {inv}"
                assert R_(RH.HP_TK_DTN) + R_(RH.HP_TK_OTMERR) <= R_(RH.HP_TK_TOTAL) and R_(RH.HP_TK_HAVE) in (0, 1)
                tot["_inv"] += 1
            if scen == "ok" and lname == "LOW" and r_get(F.copy_mem(m), Env(), False) == heap and \
                    (sample is None or m.r32(heap + RH.HP_DN_TOTAL) > sample.r32(heap + RH.HP_DN_TOTAL)):
                sample = F.copy_mem(m)
    assert worst["ins"] <= LIM_HP_INS and worst["ins_alloc"] <= LIM_HP_INS_ALLOC and worst["stk"] <= LIM_HP_STK, worst
    need = ["gate0", "gate1", "gate5", "fate0", "fate5", "Pobs0", "Pobs1", "sent", "notsent", "noblk", "malloc_ok"]
    if n >= 10000:                                  # Volllauf: jede Klasse mindestens einmal
        need = [f"gate{g}" for g in range(14)] + [f"fate{k}" for k in range(7)] + [f"Pobs{k}" for k in range(12)] + \
               ["sent", "notsent", "noblk", "malloc_ok", "malloc_0", "malloc_rej", "scen_fail", "scen_fail3"]
    miss = [k for k in need if not tot[k]]
    assert not miss, f"nicht getroffen: {miss} ({dict(tot)})"
    return tot, worst, sample


def selftest_hook_script(hcode):
    """Feste Folge mit ausgeschriebenen Erwartungen (unabhaengig von der Zufallsreferenz): typischer Fehlversuch
    'S1 gehalten, MF, Normalzustand, Lupe bleibt zu', Schliessfenster (Gate J), kurzer Tipp, op nicht gesendet."""
    lay = HLAY["LOW"]
    emu = HEmu(hcode, lay)
    L, TH, CT, CA, heap = lay["lvs"], lay["this"], lay["ctrl"], lay["cam"], lay["heap"]
    m = hmem(lay)
    m.add(heap, RH.HP_SIZE)
    m.wr(MGR_GUARD, 4, 1); m.wr(MGR_LVS, 4, L); m.wr(L, 4, LVS_VT)
    m.wr(TH + 8, 4, CT); m.wr(TH + 0xB4, 4, CA)
    T = [10000]

    def state(f0=1, f3=1, c8=2, c13=0, c14=0, c11=0, c19=0):
        m.wr(TH + 0xF0, 1, f0); m.wr(TH + 0xF3, 1, f3)
        m.wr(CT + 8, 1, c8); m.wr(CT + 0x13, 1, c13); m.wr(CT + 0x14, 4, c14); m.wr(CT + 0x11, 1, c11); m.wr(CT + 0x19, 1, c19)

    def ev(kind, dt, s1=0, s2=0, mf=0, key=0, rc=1):
        T[0] += dt
        env = Env(now=T[0], malloc=heap, mf=mf, s1=s1, s2=s2)
        regs = [0x11110000 + k for k in range(13)]
        opx = None
        if kind == "D":
            regs[4], regs[9] = TH, key
        elif kind in "UT":
            regs[0] = regs[4] = TH
            regs[1] = key
        else:
            regs[0], regs[4], opx = CT, TH, (rc, None)
        out = emu.run(m, kind, env, regs, 0x5, opx)
        assert not out["errs"] and out["pc"] == HOOK_AT[kind] + 4, (kind, out["errs"])

    W = lambda o, k=1: [m.r32(heap + o + 4 * j) for j in range(k)] if k > 1 else m.r32(heap + o)
    state()
    ev("T", 0)                                            # Periodik laeuft, S1 los; legt den Block an
    assert m.r32(L + RH.HP_OFF_PTR) == heap and m.r32(L + RH.HP_OFF_ASTAT) == 1 and W(RH.HP_PL_STATE) == 0
    for _ in range(4):
        ev("T", 33)
    # (1) S1 gehalten, der Down erreicht den Handler nie: 5 Polls gedrueckt, Lupe bleibt zu
    for _ in range(5):
        ev("T", 33, s1=1)
    assert (W(RH.HP_PL_RISE), W(RH.HP_PL_RISEMF), W(RH.HP_PL_FALL), W(RH.HP_DN_TOTAL)) == (1, 1, 0, 0)
    assert W(RH.HP_PL_FIX, 12) == [1] + [0] * 11, "Fix haette geoeffnet"
    assert (W(RH.HP_PL_STUCK), W(RH.HP_PL_STFIX), W(RH.HP_PL_STPOLLS), W(RH.HP_PL_STMAX), W(RH.HP_PL_RUN)) == (1, 1, 5, 5, 5)
    ev("T", 33)                                           # los
    assert (W(RH.HP_PL_FALL), W(RH.HP_PL_RUN), W(RH.HP_PL_HELD)) == (1, 0, 5)
    assert W(RH.HP_TK_TOTAL) == 11 and W(RH.HP_TK_DTN) == 10 and W(RH.HP_TK_DT, 12) == [0, 0, 0, 10] + [0] * 8
    assert (W(RH.HP_TK_DTMIN), W(RH.HP_TK_DTMAX), W(RH.HP_TK_DTSUM), W(RH.HP_TK_FIRST), W(RH.HP_TK_LAST)) == (33, 33, 330, 10000, 10330)
    pl = [bytes(m.reg[heap][RH.HP_RING_PL + 32 * k:RH.HP_RING_PL + 32 * k + 6]) for k in range(3)]
    assert [x[4:6] for x in pl] == [b"Pa", b"Sa", b"pa"] and W(RH.HP_PL_SEQ) == 3
    # (2) Nachdruecken ins Schliessfenster: Down bei f0==0 -> Gate J; Poll sieht S1, Hindernis "f0 weder 1 noch 4"
    state(f0=0)
    ev("D", 100, s1=1)
    ev("T", 20, s1=1)
    ev("U", 300, s1=0)
    ev("T", 13)
    assert (W(RH.HP_DN_TOTAL), W(RH.HP_DN_MF), W(RH.HP_DN_GATE + 4 * 10), W(RH.HP_UP_TOTAL), W(RH.HP_UP_FATE + 4 * 5)) == (1, 1, 1, 1, 1)
    assert W(RH.HP_PL_FIX + 4) == 1 and W(RH.HP_PL_RISE) == 2 and W(RH.HP_PL_FALL) == 2
    d0 = bytes(m.reg[heap][RH.HP_RING_DN:RH.HP_RING_DN + 32])
    assert d0[4:8] == b"DJ\x00\x01" and struct.unpack_from("<I", d0)[0] == 10430 and d0[20:23] == b"\x00\x01\x00"
    # (3) normaler Erfolg: Down ohne Gate, op 4 gesendet, Up schliesst (f0==4), op 3 gesendet
    state(f0=1)
    ev("D", 500, s1=1)
    m.wr(TH + 0x10F, 1, 4)
    ev("O", 5, rc=1)
    state(f0=4)
    ev("T", 30, s1=1)
    ev("U", 400)
    m.wr(TH + 0x10F, 1, 3)
    ev("O", 5, rc=1)
    assert W(RH.HP_DN_GATE) == 1 and W(RH.HP_UP_FATE) == 1 and W(RH.HP_PL_HOPEN) == 1 and W(RH.HP_PL_FIX + 4 * 11) == 1
    assert (W(RH.HP_OP_TOTAL), W(RH.HP_OP_SENT), W(RH.HP_OP_ALL + 16), W(RH.HP_OP_ALL + 12)) == (2, 2, 1, 1)
    # (4) Phantom: op 4 wird nicht gesendet (ctrl+8 == 0); Abblendmessung (Gate I); AF-Down zaehlt nicht ins Histogramm
    state(f0=1, c8=0)
    m.wr(TH + 0x10F, 1, 4)
    ev("O", 100, rc=0)
    assert (W(RH.HP_OP_NOTSENT), W(RH.HP_OP_NS_C80), W(RH.HP_OP_NS_C8X), W(RH.HP_OP_NS + 16)) == (1, 1, 0, 1)
    o2 = bytes(m.reg[heap][RH.HP_RING_OP + 64:RH.HP_RING_OP + 96])
    assert o2[4:6] == b"O0" and struct.unpack_from("<I", o2, 28)[0] == 0x00000004
    state(f0=1, c11=1)
    ev("D", 100, s1=1)
    state(f0=1)
    ev("D", 100, s1=1, mf=1)
    ev("D", 100, key=6)
    assert (W(RH.HP_DN_TOTAL), W(RH.HP_DN_MF), W(RH.HP_DN_AF), W(RH.HP_DN_OTHER), W(RH.HP_DN_GATE + 4 * 9)) == (4, 3, 1, 1, 1)
    assert sum(W(RH.HP_DN_GATE, 16)) == 3
    # CAVED (Stufe 14) hat parallel gezaehlt: 3 S1-Downs in MF, 1 ohne Gate, 2 verworfen, letztes Gate I
    w1, w3 = m.r32(L + s14.DIAG_OFF + 4), m.r32(L + s14.DIAG_OFF + 12)
    assert (w1 >> 16, (w1 >> 8) & 0xFF, chr(w1 & 0xFF), w3 >> 24) == (3, 2, "I", 1), hex(w1)
    return F.copy_mem(m)


# ===========================================================================
# GUI-Teil FD3SN: Referenz
# ===========================================================================
KINDS = ("HPDG", "FD3D", "FD3C")
EXT = {"HPDG": "TXT", "FD3D": "TXT", "FD3C": "BIN"}
S_OFF, GAP_MS, B_CRW2, B_CRW3 = S.S_OFF, S.GAP_MS, C.B_CRW2, C.B_CRW3
NL_HP_MAX = 4 + len(RH.ROWS) + RH.HP_N_DN + RH.HP_N_UP + RH.HP_N_PL + RH.HP_N_OP + 1


def fname(drv, kind, n):
    return f"{drv}:\\{kind}{n:04d}.{EXT[kind]}"


def ref_hpblk(m, lvs):
    p, c = m.r32(lvs + RH.HP_OFF_PTR), m.r32(lvs + RH.HP_OFF_PCHK)
    if c == p ^ RH.HP_PTR_MAGIC and ptr_ok(p, RH.HP_SIZE) and m.find(p, 16)[0] is not None and m.r32(p) == RH.HP_MAGIC and \
            m.r32(p + 4) == p and m.r32(p + 8) == RH.HP_SIZE and m.r32(p + 12) == RH.HP_LAYOUT:
        return p
    return 0


def ref_hpdg(m, lvs, num, now, ver, perr):
    hp = ref_hpblk(m, lvs)
    pad = lambda x: x.ljust(RH.LL - 2)[:RH.LL - 2] + b"\r\n"
    words = lambda nm, a, k: pad(nm.encode().ljust(5) + b"".join(b" %08X" % m.r32(a + 4 * j) for j in range(k)))
    bst = b"OK" if hp else b"BAD" if (m.r32(lvs + RH.HP_OFF_PTR) | m.r32(lvs + RH.HP_OFF_PCHK)) else b"NONE"
    lines = [pad(b"HPDG " + ver + b" N:%04d T:%010d L:%d B:" % (num, now, RH.HP_LAYOUT) + bst.ljust(4) + b" E:%02X" % perr),
             words("LVS1", lvs + RH.HP_OFF_PTR, 6), words("LVS2", lvs + s14.R10_OFF, 4), words("LVS3", lvs + s14.DIAG_OFF, 5)]
    if hp:
        for nm, off, k in RH.ROWS:
            lines.append(words(nm, hp + off, k))
        for tag, ring, n, seqoff in RH.RINGS:
            seq = m.r32(hp + seqoff)
            for j in range(min(seq, n)):
                e = hp + ring + ((j if seq < n else seq + j) % n) * RH.HP_EV
                d, o = m.find(e, RH.HP_EV)
                raw = bytes(d[o:o + RH.HP_EV])
                lines.append(pad(tag.encode() + b"%02d %08X " % (j, struct.unpack_from("<I", raw)[0]) +
                                 raw[4:24].hex().upper().encode() + b" %08X" % struct.unpack_from("<I", raw, 28)[0]))
    lines.append(pad(b"END"))
    return b"".join(lines)


def ref_state(m, lvs):
    a, b = m.r32(lvs + RH.HP_OFF_FNUM), m.r32(lvs + RH.HP_OFF_FMS)
    if m.r32(lvs + RH.HP_OFF_FCHK) != a ^ b ^ RH.HP_FILE_MAGIC or a & 0xFFFF > MAXNUM:
        return False, 0, 0
    return True, a, b


def ref_setstate(m, lvs, num, st, err, now):
    w0 = (num & 0xFFFF) | ord(st) << 16 | (err & 0xFF) << 24
    m.wr(lvs + RH.HP_OFF_FNUM, 4, w0); m.wr(lvs + RH.HP_OFF_FMS, 4, now); m.wr(lvs + RH.HP_OFF_FCHK, 4, w0 ^ now ^ RH.HP_FILE_MAGIC)


class FSN:
    """Testmodell Datei-API (Semantik notes/stage_fd3.md 18.2): open Modus 0 = O_CREAT ohne O_TRUNC, Modus 1 = lesen."""
    ENOENT = 0x02

    def __init__(self, rnd, files=None, ver=b"1.76"):
        r = rnd.random
        self.lv = r() < 0.06
        self.app, self.app_vt = r() > 0.03, r() > 0.03
        self.fs_kind = rnd.choice(["ok"] * 40 + ["null", "unal", "vt", "high"])
        self.drv = {"C": (r() > 0.1, r() > 0.08), "D": (r() > 0.5, r() > 0.1)}
        self.otm_fail = r() < 0.03
        self.open_fail = {k: r() < 0.07 for k in KINDS}
        self.write_fail = {"HPDG": rnd.randrange(NL_HP_MAX + 40) if r() < 0.1 else None,
                           "FD3D": rnd.randrange(C.NL_C) if r() < 0.07 else None,
                           "FD3C": rnd.randrange(C.K_SIZE // C.K_CHUNK) if r() < 0.07 else None}
        self.close_fail = {k: r() < 0.05 for k in KINDS}
        self.err = {"HPDG": rnd.choice((0x00, 0x13, 0x32, 0xFF)), "FD3D": rnd.choice((0x00, 0x1C, 0x31)),
                    "FD3C": rnd.choice((0x00, 0x14, 0x33, 0xFE))}
        self.files = files if files is not None else {}
        self.ver = ver

    def good(self):
        self.lv = self.otm_fail = False
        self.app = self.app_vt = True
        self.fs_kind = "ok"
        self.drv = {"C": (True, True), "D": (False, False)}
        self.open_fail = {k: False for k in KINDS}
        self.write_fail = {k: None for k in KINDS}
        self.close_fail = {k: False for k in KINDS}
        return self

    def card(self):
        if self.lv:
            return "L", None
        if not (self.app and self.app_vt) or self.fs_kind != "ok":
            return "F", None
        st = "M"
        for d in "CD":
            ready, wr = self.drv[d]
            if ready:
                if wr:
                    return None, d
                st = "P"
        return st, None


def ref_onefile(fsm, kind, data, chunk):
    """Status, Fehlerbyte, geschriebener Inhalt (None = keine Datei angelegt)."""
    if fsm.open_fail[kind]:
        return "A", fsm.err[kind], None
    st, wf = "O", fsm.write_fail[kind]
    if wf is not None and wf < len(data) // chunk:
        st, data = "B", data[:wf * chunk]
    if fsm.close_fail[kind] and st == "O":
        st = "C"
    return st, (fsm.err[kind] if st != "O" else 0), data


def run_ref_n(m, txt, now, fsm, ver):
    """Spiegel eines Hook-Aufrufs FD3SN. Aendert m. Rueckgabe dict(att, g, hs, ds, cs, num, new={pfad: daten}, line)."""
    let = lambda v: bytes([v]) if 0x41 <= v <= 0x5A else b"N"
    line = bytes(txt[:12].split(b"\0")[0])[:12] + b" "
    lc, lvs = S.ref_lvs(m)
    line += lc.encode()
    R = dict(att=False, g=None, hs=None, ds=None, cs=None, num=0, new={}, probes=0)
    p = S.ref_blk(m, lvs) if lvs else 0
    if lvs and not fsm.otm_fail:
        ok, w0, w1 = ref_state(m, lvs)
        last = w0 & 0xFFFF
        if not ((w0 >> 16) & 0xFF != 0 and (now - w1) & M32 < GAP_MS):
            R["att"] = True
            ref_setstate(m, lvs, last, "S", 0, now)
            natt = 0
            if p:
                natt = min((m.r32(p + S_OFF + 8) & 0xFFFF) + 1, 0xFFFF)
                m.wr(p + S_OFF, 4, now)
                m.wr(p + S_OFF + 8, 4, natt | ord("S") << 16)
            if fsm.lv:
                m.wr(F.LVCNT, 4, m.r32(F.LVCNT) + 3)
            g, drv = fsm.card()
            num, perr = 0, 0
            if g is None:                               # Nummernsuche
                start = last + 1
                g = "N"
                for n in range(start, start + MAXSCAN):
                    if n > MAXNUM:
                        g = "V"
                        break
                    num = n
                    ex = False
                    for k in KINDS:
                        R["probes"] += 1
                        if fname(drv, k, n) in fsm.files:
                            ex = True
                            break
                        perr = FSN.ENOENT
                    if not ex:
                        g = None
                        break
            hs, ds, cs = "X", ("X" if p else "N"), ("X" if p else "N")
            herr = derr = cerr = 0
            if g == "N":
                last = num
            if g is None:
                hs, herr, data = ref_onefile(fsm, "HPDG", ref_hpdg(m, lvs, num, now, ver, perr), RH.LL)
                if data is not None:
                    R["new"][fname(drv, "HPDG", num)] = data
                if p:
                    ds, derr, data = ref_onefile(fsm, "FD3D", C.ref_file_c(m, p, lvs, natt, now, ver), S.LL)
                    if data is not None:
                        R["new"][fname(drv, "FD3D", num)] = data
                    m.wr(p + B_CRW2, 4, natt | ord("S") << 16)
                    k = C.ref_kvalid_gui(m, p)
                    if not k:
                        cs = "N"
                    else:
                        for off, v in ((0x40, struct.unpack("<I", ver)[0]), (0x44, natt), (0x48, m.r32(p + S_OFF)),
                                       (0x4C, m.r32(p + F.B_PCNT)), (0x50, 0), (0x54, lvs), (0x58, m.r32(F.LVCNT)),
                                       (0x5C, C.model_sum()), (0x60, C.MODEL_ADDR), (0x64, C.MODEL_LEN)):
                            m.wr(k + off, 4, v)
                        m.wr(k + 0x50, 4, -sum(m.r32(k + i) for i in range(0, C.K_SIZE, 4)))
                        d, o = m.find(k, C.K_SIZE)
                        cs, cerr, data = ref_onefile(fsm, "FD3C", bytes(d[o:o + C.K_SIZE]), C.K_CHUNK)
                        if data is not None:
                            R["new"][fname(drv, "FD3C", num)] = data
                if any(x in "OBC" for x in (hs, ds, cs)):
                    last = num
            if p:
                dst = g if g else ds
                dv = ord(drv) if drv else 0
                if dst == "O":
                    m.wr(p + S_OFF + 4, 4, m.r32(p + F.B_PCNT))
                    m.wr(p + S_OFF + 12, 4, dv | min((m.r32(p + S_OFF + 12) >> 16) + 1, 0xFFFF) << 16)
                elif dv:
                    m.wr(p + S_OFF + 12, 4, dv | (m.r32(p + S_OFF + 12) & 0xFFFF0000))
                m.wr(p + S_OFF + 8, 4, natt | ord(dst) << 16 | (derr & 0xFF) << 24)
                if cs == "O":
                    m.wr(p + B_CRW3, 4, dv | min((m.r32(p + B_CRW3) >> 16) + 1, 0xFFFF) << 16)
                elif cs not in "XN":
                    m.wr(p + B_CRW3, 4, dv | (m.r32(p + B_CRW3) & 0xFFFF0000))
                m.wr(p + B_CRW2, 4, natt | ord(cs) << 16 | (cerr & 0xFF) << 24)
            ref_setstate(m, lvs, last, g if g else hs, herr, now)
            R.update(g=g, hs=hs, ds=ds, cs=cs, num=num)
    if lc == "K":
        ok, w0, _ = ref_state(m, lvs)
        hpv = b"HP.NULL" if (w0 >> 16) & 0xFF == 0 else b"HP" + let((w0 >> 16) & 0xFF) + b"%04d" % (w0 & 0xFFFF)
        if R["att"]:
            line += (b"SD.ERR" + R["g"].encode()) if R["g"] else (R["hs"] + R["ds"] + R["cs"]).encode() + b"%04d" % R["num"]
        elif p:
            d1, d2, _ = S.ref_d12(m, p)
            allv = F.ref_dg_views(m, p, lvs, d1, d2) + [b"SD.NULL" if v == b"SD.----" else v for v in S.ref_sdviews(m, p)] + \
                C.ref_crviews(m, p) + [hpv]
            v = m.r32(p + F.B_VIEW)
            if v >= len(allv):
                v = 0
            line += allv[v]
            m.wr(p + F.B_VIEW, 4, 0 if v + 1 >= len(allv) else v + 1)
        else:
            line += hpv if (ok and (w0 >> 16) & 0xFF) else b"NO.MEM."
    R["line"] = line
    return R


# ===========================================================================
# GUI-Teil: Emulator (Image s74 mit FD3SN im Slot, Datei-API als Python-Modell)
# ===========================================================================
class NEmu:
    def __init__(self, code, maps):
        from unicorn import Uc, UC_ARCH_ARM, UC_MODE_ARM, UC_PROT_READ, UC_PROT_EXEC, UC_PROT_ALL
        rom = bytearray((ROOT / f"build/fwdc230b_dec_{BASE_TAG}.bin").read_bytes()[:0x1000000])
        put = lambda a, b: rom.__setitem__(slice(a - ROM_BASE, a - ROM_BASE + len(b)), b)
        assert rom[S.HOOK - ROM_BASE:S.HOOK - ROM_BASE + 4] == bl(S.HOOK, FD3SN_ADDR), "Basis: HMENS"
        put(FD3SN_ADDR, b"\xff" * FD3SN_SLOT)
        put(FD3SN_ADDR, code)
        for a in S.FW.values():
            put(a, bytes.fromhex("1eff2fe1"))
        self.uc = uc = Uc(UC_ARCH_ARM, UC_MODE_ARM)
        uc.mem_map(ROM_BASE, 0x1000000, UC_PROT_READ | UC_PROT_EXEC)
        uc.mem_write(ROM_BASE, bytes(rom))
        uc.mem_map(0x40000000, 0x00600000, UC_PROT_ALL)
        uc.mem_map(e2.STK_LO, 0x110000, UC_PROT_ALL)
        for b0, sz in maps:
            uc.mem_map(b0, sz, UC_PROT_ALL)


def run_emu_n(se, m, txt, now, fsm, regs_seed, kaddr):
    from unicorn import UC_HOOK_CODE, UC_HOOK_MEM_WRITE
    from unicorn.arm_const import UC_ARM_REG_R0, UC_ARM_REG_SP, UC_ARM_REG_PC
    uc = se.uc
    SPH, FS_OBJ, H_BASE, WID = S.SP0, S.FS_OBJ, S.H_BASE, S.WID
    rnd = random.Random(regs_seed)
    for base, d in m.reg.items():
        uc.mem_write(base, bytes(d))
    uc.mem_write(S.APP_GRD, struct.pack("<I", 1 if fsm.app else 0))
    uc.mem_write(S.APP_OBJ, struct.pack("<I", S.APP_VT if fsm.app_vt else 0x02A64568))
    fsp = {"ok": FS_OBJ, "null": 0, "unal": FS_OBJ + 2, "vt": FS_OBJ, "high": 0xC0000000 - 0x10}[fsm.fs_kind]
    uc.mem_write(S.APP_OBJ + 0x10, struct.pack("<I", fsp))
    uc.mem_write(FS_OBJ, struct.pack("<I", S.FS_VT if fsm.fs_kind != "vt" else S.FS_VT + 4) + bytes(0x20))
    uc.mem_write(SPH + 0xC, txt + b"\0" * 4)
    out = dict(text=[], d_open=[], d_write=[], writes=[], opens=[], probes=0, dly=0)
    st = dict(h=None, pos=0, nwrite=0, path=None, kind=None, hn=0, mode=None)
    pre = set(fsm.files)

    def ret(v):
        uc.reg_write(UC_ARM_REG_R0, v & M32)

    def on_code(u, a, size, _):
        r = [u.reg_read(UC_ARM_REG_R0 + k) for k in range(4)]
        sp = u.reg_read(UC_ARM_REG_SP)
        if a == S.FW["otm"]:
            if fsm.otm_fail:
                ret(0xFFFFFFFF)
            else:
                u.mem_write(r[0], struct.pack("<II", 0, now))
                ret(0)
        elif a == S.FW["dly"]:
            assert r[0] == S.LVWAIT_MS
            out["dly"] += 1
            if fsm.lv:
                c = struct.unpack("<I", bytes(u.mem_read(F.LVCNT, 4)))[0]
                u.mem_write(F.LVCNT, struct.pack("<I", (c + 3) & M32))
            ret(1)
        elif a in (S.FW["ready"], S.FW["wrok"]):
            assert r[0] == FS_OBJ
            dv = S.cstr(u, r[1])
            assert dv in (b"C:", b"D:"), dv
            out["d_open"].append(SPH - sp)
            ready, wr = fsm.drv[dv[:1].decode()]
            ret(int(ready if a == S.FW["ready"] else wr))
        elif a == S.FW["open"]:
            assert r[0] == FS_OBJ and st["h"] is None, "open: fs / schon eine Datei offen"
            assert SPH - 0x200 <= r[3] < SPH, f"&h {r[3]:#x}"
            path = S.cstr(u, r[1]).decode()
            mt = re.fullmatch(r"[CD]:\\(HPDG|FD3D|FD3C)(\d{4})\.(TXT|BIN)", path)
            assert mt and EXT[mt.group(1)] == mt.group(3) and 1 <= int(mt.group(2)) <= MAXNUM, f"Pfad {path!r}"
            kind = mt.group(1)
            out["d_open"].append(SPH - sp)
            assert r[2] in (0, 1), f"Modus {r[2]}"
            if r[2] == 1:                               # Existenzprobe
                out["probes"] += 1
                if path in fsm.files:
                    st["hn"] += 1
                    h = H_BASE + 8 * st["hn"]
                    u.mem_write(r[3], struct.pack("<I", h))
                    st.update(h=h, path=path, kind=kind, mode=1)
                    u.mem_write(FS_OBJ + 0x20, b"\0")
                    ret(1)
                else:
                    u.mem_write(FS_OBJ + 0x20, bytes([FSN.ENOENT]))
                    ret(0)
                return
            assert path not in pre and path not in fsm.files, f"VORHANDENE Datei zum Schreiben geoeffnet: {path}"
            out["opens"].append(path)
            if fsm.open_fail[kind]:
                u.mem_write(FS_OBJ + 0x20, bytes([fsm.err[kind]]))
                ret(0)
            else:
                st["hn"] += 1
                h = H_BASE + 8 * st["hn"]
                u.mem_write(r[3], struct.pack("<I", h))
                st.update(h=h, pos=0, path=path, kind=kind, nwrite=0, mode=0)
                fsm.files[path] = bytearray()
                u.mem_write(FS_OBJ + 0x20, b"\0")
                ret(1)
        elif a == S.FW["write"]:
            assert r[0] == FS_OBJ and r[1] == st["h"] and st["mode"] == 0, "write: Handle / nur-lesen-Handle"
            out["d_write"].append(SPH - sp)
            k = st["kind"]
            if k == "FD3C":
                assert r[3] == C.K_CHUNK and r[2] == kaddr + st["nwrite"] * C.K_CHUNK, f"FD3C-Puffer {r[2]:#x} n {r[3]}"
            else:
                ll = RH.LL if k == "HPDG" else S.LL
                assert r[3] == ll and SPH - 0x200 <= r[2] and r[2] + ll <= SPH, f"{k}-Puffer {r[2]:#x} n {r[3]}"
            data = bytes(u.mem_read(r[2], r[3]))
            if fsm.write_fail[k] is not None and st["nwrite"] == fsm.write_fail[k]:
                u.mem_write(FS_OBJ + 0x20, bytes([fsm.err[k]]))
                ret(0)
            else:
                assert len(fsm.files[st["path"]]) == st["pos"]
                fsm.files[st["path"]].extend(data)
                st["pos"] += r[3]
                ret(1)
            st["nwrite"] += 1
        elif a == S.FW["close"]:
            assert r[0] == FS_OBJ and r[1] != 0 and r[1] == st["h"], f"close({r[1]:#x}) ohne offene Datei"
            out["d_open"].append(SPH - sp)
            fail = st["mode"] == 0 and fsm.close_fail[st["kind"]]
            if fail:
                u.mem_write(FS_OBJ + 0x20, bytes([fsm.err[st["kind"]]]))
            st["h"] = None
            ret(0 if fail else 1)
        elif a == S.FW["set_text"]:
            out["text"].append((r[0], bytes(u.mem_read(r[1], 40)), sp))
    regs = [rnd.getrandbits(32) for _ in range(13)]
    regs[0], regs[1] = WID, SPH + 0xC
    for k, v in enumerate(regs):
        uc.reg_write(UC_ARM_REG_R0 + k, v)
    uc.reg_write(UC_ARM_REG_SP, SPH)
    hs = [uc.hook_add(UC_HOOK_CODE, on_code, begin=a, end=a) for a in S.FW.values()]
    hs.append(uc.hook_add(UC_HOOK_MEM_WRITE, lambda u, acc, a, n, v, d: out["writes"].append((a, n))))
    cnt = [0]
    hs.append(uc.hook_add(UC_HOOK_CODE, lambda u, a, s_, d: cnt.__setitem__(0, cnt[0] + 1), begin=FD3SN_ADDR,
                          end=FD3SN_ADDR + FD3SN_SLOT))
    uc.ctl_remove_cache(ROM_BASE, ROM_BASE + 0x1000000)
    uc.emu_start(S.HOOK, S.HOOK + 4, count=80_000_000)
    for h in hs:
        uc.hook_del(h)
    assert uc.reg_read(UC_ARM_REG_PC) == S.HOOK + 4 and uc.reg_read(UC_ARM_REG_SP) == SPH, "Ruecksprung/sp"
    assert [uc.reg_read(UC_ARM_REG_R0 + k) for k in range(4, 12)] == regs[4:12], "r4-r11"
    assert st["h"] is None, "Datei nicht geschlossen"
    out["insn"] = cnt[0]
    for base, d in m.reg.items():
        d[:] = bytes(uc.mem_read(base, len(d)))
    return out


def rand_hpblock(rnd, m, hp):
    """Gueltiger Diagnoseblock mit Zufallsinhalt (Zaehler klein/gross, Ringe leer/teilweise/voll/uebergelaufen)."""
    d = m.reg[hp]
    d[:] = bytes(rnd.getrandbits(8) for _ in range(256)) * (RH.HP_SIZE // 256)
    for off in range(0x10, 0x300, 4):
        m.wr(hp + off, 4, rnd.choice((0, 1, 7, 300, 70000, M32, rnd.getrandbits(32))) if rnd.random() < 0.8 else 0)
    for _t, _r, n, seqoff in RH.RINGS:
        m.wr(hp + seqoff, 4, rnd.choice((0, 1, n - 1, n, n + 1, 3 * n + 5, 0xFFFFFFFE, rnd.randrange(4 * n))))
    for off, v in ((0, RH.HP_MAGIC), (4, hp), (8, RH.HP_SIZE), (12, RH.HP_LAYOUT)):
        m.wr(hp + off, 4, v)


def make_case_n(rnd, blk, kaddr, hp):
    m = C.make_case_c(rnd, blk, kaddr)
    L = F.L_LVS
    m.add(hp, RH.HP_SIZE)
    if rnd.random() < 0.35:                             # typischer Testfall: kein Gesicht seit dem Einschalten
        m.wr(L + F.OFF_PTR, 4, 0); m.wr(L + F.OFF_PCHK, 4, 0)
    k = rnd.random()
    if k < 0.65:
        rand_hpblock(rnd, m, hp)
        m.wr(L + RH.HP_OFF_PTR, 4, hp); m.wr(L + RH.HP_OFF_PCHK, 4, hp ^ RH.HP_PTR_MAGIC)
        j = rnd.random()
        if j < 0.04: m.wr(hp, 4, RH.HP_MAGIC ^ 1)
        elif j < 0.08: m.wr(hp + 4, 4, hp + 4)
        elif j < 0.12: m.wr(hp + 8, 4, RH.HP_SIZE - 4)
        elif j < 0.16: m.wr(hp + 12, 4, RH.HP_LAYOUT + 1)
        elif j < 0.20: m.wr(L + RH.HP_OFF_PCHK, 4, hp)
    elif k < 0.75:
        m.wr(L + RH.HP_OFF_PTR, 4, rnd.getrandbits(32)); m.wr(L + RH.HP_OFF_PCHK, 4, rnd.getrandbits(32))
    for a in (s14.R10_OFF, s14.R10_OFF + 4, s14.R10B_OFF, s14.R10B_OFF + 4, *range(s14.DIAG_OFF, s14.DIAG_OFF + 20, 4),
              RH.HP_OFF_ASTAT):
        m.wr(L + a, 4, rnd.choice((0, rnd.getrandbits(32))))
    q = rnd.random()                                    # Dateizustand: frisch / gueltig / Muell
    if q < 0.55:
        ref_setstate(m, L, rnd.choice((0, 1, 5, 17, 9990, 9998, 9999)), rnd.choice("OOOABCLMPFVNS"), rnd.getrandbits(8),
                     rnd.getrandbits(32))
    elif q < 0.65:
        for a in (RH.HP_OFF_FNUM, RH.HP_OFF_FMS, RH.HP_OFF_FCHK):
            m.wr(L + a, 4, rnd.getrandbits(32))
    elif q < 0.70:                                      # Pruefwort stimmt, Nummer > 9999
        w0, w1 = 0x4F0000 | rnd.randrange(10000, 65536), rnd.getrandbits(32)
        m.wr(L + RH.HP_OFF_FNUM, 4, w0); m.wr(L + RH.HP_OFF_FMS, 4, w1); m.wr(L + RH.HP_OFF_FCHK, 4, w0 ^ w1 ^ RH.HP_FILE_MAGIC)
    return m


def rand_files(rnd):
    """Vorhandene Dateien: zusammenhaengend, mit Luecken, nur einzelne Arten, hohe Nummern, beide Laufwerke."""
    files = {}
    mode = rnd.random()
    nums = set()
    if mode < 0.3:
        pass
    elif mode < 0.7:
        nums = set(range(1, rnd.randrange(1, 25)))
    elif mode < 0.85:
        nums = {n for n in range(1, 40) if rnd.random() < 0.6}
    else:
        nums = set(range(9985, 10000)) - ({9999} if rnd.random() < 0.5 else set())
    for n in nums:
        for d in "CD":
            if d == "D" and rnd.random() < 0.6:
                continue
            ks = [k for k in KINDS if rnd.random() < 0.7] or [rnd.choice(KINDS)]
            for k in ks:
                files[fname(d, k, n)] = bytearray(rnd.getrandbits(8) for _ in range(rnd.choice((0, 1, 40, 700))))
    if rnd.random() < 0.3:                              # die alten festen Namen stoeren nicht
        files["C:\\FD3DIAG.TXT"] = bytearray(b"alt" * 20)
        files["C:\\FD3CROP.BIN"] = bytearray(b"alt" * 9)
    return files


def one_call_n(se, m, blk, kaddr, hp, txt, now, fsm, seed, ver):
    m_ref = F.copy_mem(m)
    files_before = {k: bytes(v) for k, v in fsm.files.items()}
    R = run_ref_n(m_ref, txt, now, fsm, ver)
    out = run_emu_n(se, m, txt, now, fsm, seed, kaddr)
    assert len(out["text"]) == 1 and out["text"][0][0] == S.WID and out["text"][0][2] % 8 == 0, out["text"]
    got = out["text"][0][1].split(b"\0")[0]
    assert got == R["line"], (got, R["line"], R)
    assert set(got[got.index(b" "):]) <= s14.ALLOWED_CHARS, got
    for base, d in m.reg.items():
        if bytes(d) != bytes(m_ref.reg[base]):
            k = next(i for i in range(len(d)) if d[i] != m_ref.reg[base][i])
            raise AssertionError(f"Speicher {base:#x}+{k:#x} != Referenz ({R})")
    # Dateien: alle vorhandenen unveraendert, neue genau wie die Referenz, sonst nichts
    for k, v in files_before.items():
        assert bytes(fsm.files[k]) == v, f"vorhandene Datei {k} veraendert"
    new = {k: bytes(v) for k, v in fsm.files.items() if k not in files_before}
    if new != R["new"]:
        for k in sorted(set(new) | set(R["new"])):
            a, b = new.get(k), R["new"].get(k)
            if a != b:
                j = next((i for i in range(min(len(a or b""), len(b or b""))) if a[i] != b[i]), None) if a and b else None
                raise AssertionError(f"Datei {k}: Emulator {None if a is None else len(a)} B, Referenz "
                                     f"{None if b is None else len(b)} B, erste Abweichung {j}: "
                                     f"{a[j - j % 64:j - j % 64 + 64] if j is not None else ''!r} / "
                                     f"{b[j - j % 64:j - j % 64 + 64] if j is not None else ''!r}")
    exp_opens = [p for p in (fname("C", k, R["num"]) for k in KINDS)] if R["att"] and not R["g"] else []
    drvs = {p[0] for p in out["opens"]}
    assert len(drvs) <= 1 and [p[3:] for p in out["opens"]] == [p[3:] for p, st in zip(exp_opens, (R["hs"], R["ds"], R["cs"]))
                                                               if st in "OABC"], (out["opens"], R)
    assert out["probes"] == R["probes"] and out["probes"] <= 3 * MAXSCAN, (out["probes"], R["probes"])
    assert out["dly"] == (1 if R["att"] else 0)
    if not R["att"]:
        assert not out["opens"] and not out["probes"]
    return R, out


def check_writes_n(out, blk, kaddr, L):
    depth = 0
    for a, n in out["writes"]:
        if S.SP0 - 0x400 <= a < S.SP0:
            depth = max(depth, S.SP0 - a)
            continue
        ok = (a == blk + F.B_VIEW and n == 4) or (blk + S_OFF <= a and a + n <= blk + S_OFF + 16) or \
             (blk + B_CRW2 <= a and a + n <= blk + B_CRW2 + 8) or (kaddr + 0x40 <= a and a + n <= kaddr + 0x68) or \
             (L + RH.HP_OFF_FNUM <= a and a + n <= L + RH.HP_OFF_FCHK + 4)
        assert ok, f"FD3SN schreibt {a:#x} ({n})"
    return depth


def good_case(blk, kaddr, hp, fd3=True, dump=True, hpblk=True, seed=1):
    """Sauberer Zustand fuer die Folgen-Tests."""
    rnd = random.Random(seed)
    m = make_case_n(rnd, blk, kaddr, hp)
    L = F.L_LVS
    m.wr(s14.MGR_GUARD, 4, 1); m.wr(s14.MGR_LVS, 4, L); m.wr(L, 4, s14.LVS_VT)
    for a in (RH.HP_OFF_PTR, RH.HP_OFF_PCHK, RH.HP_OFF_ASTAT, RH.HP_OFF_FNUM, RH.HP_OFF_FMS, RH.HP_OFF_FCHK, F.OFF_PTR, F.OFF_PCHK):
        m.wr(L + a, 4, 0)
    if fd3:
        m.wr(L + F.OFF_PTR, 4, blk); m.wr(L + F.OFF_PCHK, 4, blk ^ F.PTR_MAGIC)
        for o, v in ((0, F.BLK_MAGIC), (4, blk), (8, F.BLK_SIZE_F)):
            m.wr(blk + o, 4, v)
        for o in range(0, 16, 4):
            m.wr(blk + S_OFF + o, 4, 0)
        m.wr(blk + B_CRW2, 4, 0); m.wr(blk + B_CRW3, 4, 0)
        m.wr(blk + C.B_KPTR, 4, 0); m.wr(blk + C.B_KCHK, 4, 0)
        if dump:
            for o, v in ((0, C.K_MAGIC), (4, kaddr), (8, C.K_SIZE)):
                m.wr(kaddr + o, 4, v)
            m.wr(blk + C.B_KPTR, 4, kaddr); m.wr(blk + C.B_KCHK, 4, kaddr ^ C.K_PTR_MAGIC)
    if hpblk:
        rand_hpblock(rnd, m, hp)
        m.wr(L + RH.HP_OFF_PTR, 4, hp); m.wr(L + RH.HP_OFF_PCHK, 4, hp ^ RH.HP_PTR_MAGIC)
    return m


def boot(m):
    """Aus/Ein: lvs wird im Ctor genullt -> Dateizustand, Blockzeiger, fd3-Zeiger weg."""
    L = F.L_LVS
    for a in (RH.HP_OFF_PTR, RH.HP_OFF_PCHK, RH.HP_OFF_ASTAT, RH.HP_OFF_FNUM, RH.HP_OFF_FMS, RH.HP_OFF_FCHK, F.OFF_PTR, F.OFF_PCHK):
        m.wr(L + a, 4, 0)


def selftest_seq(se, blk, kaddr, hp, ver):
    """Feste Folgen mit ausgeschriebenen Erwartungen (Dateinamen!), unabhaengig von der Zufallsreferenz."""
    n_ok = 0
    T = [1000]

    def call(m, fsm, dt, expect_line, expect_new):
        T[0] += dt
        before = set(fsm.files)
        R, out = one_call_n(se, m, blk, kaddr, hp, b"Ver:1.76\0", T[0], fsm, 7, ver)
        tail = R["line"].split(b" K", 1)[1].decode() if b" K" in R["line"] else R["line"].decode()
        new = sorted(set(fsm.files) - before)
        if expect_line is not None:
            assert tail == expect_line, (tail, expect_line)
        assert new == sorted(expect_new), (new, expect_new)
        return R

    P = lambda k, n, d="C": fname(d, k, n)
    # (1) Manuelles Objektiv ohne Gesicht: kein fd3-Block, Diagnoseblock da, leere Karte
    m, fsm = good_case(blk, kaddr, hp, fd3=False), FSN(random.Random(1)).good()
    call(m, fsm, 0, "ONN0001", [P("HPDG", 1)])
    call(m, fsm, 30, "HPO0001", [])                       # Redraw < 2 s: nichts
    call(m, fsm, 1900, "HPO0001", [])
    call(m, fsm, 100, "ONN0002", [P("HPDG", 2)])          # >= 2 s: jedes Oeffnen schreibt
    call(m, fsm, 5000, "ONN0003", [P("HPDG", 3)])
    boot(m)                                               # Aus/Ein: Nummer von der Karte
    call(m, fsm, 3000, "ONN0004", [P("HPDG", 4)])         # kein Block mehr (B:NONE), Datei trotzdem
    assert fsm.files[P("HPDG", 4)].startswith(b"HPDG 1.76 N:0004 ") and b" B:NONE" in fsm.files[P("HPDG", 4)][:64]
    assert len(fsm.files[P("HPDG", 4)]) == 5 * RH.LL
    n_ok += 6
    # (2) Luecken: es zaehlt jede der drei Arten; geloeschte Nummern werden nach Aus/Ein wieder benutzt
    del fsm.files[P("HPDG", 2)]
    boot(m)
    call(m, fsm, 3000, "ONN0002", [P("HPDG", 2)])
    del fsm.files[P("HPDG", 2)]
    fsm.files[P("FD3C", 2)] = bytearray(b"x")             # nur FD3C0002.BIN vorhanden -> 2 gilt als belegt
    fsm.files[P("FD3D", 5)] = bytearray(b"y")
    boot(m)
    call(m, fsm, 3000, "ONN0006", [P("HPDG", 6)])
    n_ok += 2
    # (3) Alle drei Dateien, gleiche Nummer; alte feste Namen bleiben unberuehrt
    m, fsm = good_case(blk, kaddr, hp), FSN(random.Random(2)).good()
    fsm.files["C:\\FD3DIAG.TXT"] = bytearray(b"alt")
    fsm.files["C:\\FD3CROP.BIN"] = bytearray(b"alt")
    R = call(m, fsm, 0, "OOO0001", [P("HPDG", 1), P("FD3D", 1), P("FD3C", 1)])
    assert len(fsm.files[P("FD3D", 1)]) == C.NL_C * S.LL and len(fsm.files[P("FD3C", 1)]) == C.K_SIZE
    assert fsm.files[P("FD3D", 1)].startswith(b"FD3DIAG 1.76 N:0001 ") and fsm.files["C:\\FD3DIAG.TXT"] == b"alt"
    assert sum(struct.unpack(f"<{C.K_SIZE // 4}I", bytes(fsm.files[P("FD3C", 1)]))) & M32 == 0
    sample = bytes(fsm.files[P("HPDG", 1)])
    call(m, fsm, 2500, "OOO0002", [P("HPDG", 2), P("FD3D", 2), P("FD3C", 2)])    # ohne neuen FD-Datenstand
    # (4) Fehlerpfade: Nummer nur verbraucht, wenn eine Datei entstand
    fsm.open_fail = {"HPDG": True, "FD3D": False, "FD3C": False}
    call(m, fsm, 2500, "AOO0003", [P("FD3D", 3), P("FD3C", 3)])
    fsm.open_fail = {k: True for k in KINDS}
    call(m, fsm, 2500, "AAA0004", [])
    call(m, fsm, 100, None, [])                           # < 2 s nach dem Fehler: nichts
    fsm.open_fail = {k: False for k in KINDS}
    call(m, fsm, 2500, "OOO0004", [P("HPDG", 4), P("FD3D", 4), P("FD3C", 4)])    # dieselbe Nummer erneut
    fsm.write_fail = {"HPDG": 5, "FD3D": None, "FD3C": 3}
    call(m, fsm, 2500, "BOB0005", [P("HPDG", 5), P("FD3D", 5), P("FD3C", 5)])
    assert len(fsm.files[P("HPDG", 5)]) == 5 * RH.LL and len(fsm.files[P("FD3C", 5)]) == 3 * C.K_CHUNK
    fsm.write_fail = {k: None for k in KINDS}
    fsm.close_fail = {"HPDG": False, "FD3D": True, "FD3C": False}
    call(m, fsm, 2500, "OCO0006", [P("HPDG", 6), P("FD3D", 6), P("FD3C", 6)])
    fsm.close_fail = {k: False for k in KINDS}
    m.wr(blk + C.B_KCHK, 4, 0)                            # Dump-Block weg
    call(m, fsm, 2500, "OON0007", [P("HPDG", 7), P("FD3D", 7)])
    # (5) Karte: keine / schreibgeschuetzt / LV laeuft / nur Steckplatz 2
    fsm.drv = {"C": (False, True), "D": (False, True)}
    call(m, fsm, 2500, "SD.ERRM", [])
    fsm.drv = {"C": (True, False), "D": (False, True)}
    call(m, fsm, 2500, "SD.ERRP", [])
    fsm.drv = {"C": (True, True), "D": (False, False)}
    fsm.lv = True
    call(m, fsm, 2500, "SD.ERRL", [])
    fsm.lv = False
    fsm.drv = {"C": (False, True), "D": (True, True)}
    call(m, fsm, 2500, "OON0008", [P("HPDG", 8, "D"), P("FD3D", 8, "D")])        # D: zaehlt eigenstaendig ab der RAM-Nummer
    n_ok += 13
    # (6) Suchgrenze und volle Karte
    m, fsm = good_case(blk, kaddr, hp, fd3=False), FSN(random.Random(3)).good()
    for n in range(1, MAXSCAN + 31):
        fsm.files[P("HPDG", n)] = bytearray(b"z")
    call(m, fsm, 0, "SD.ERRN", [])                        # 400 Nummern belegt -> Suche abgebrochen, Stand gemerkt
    assert m.r32(F.L_LVS + RH.HP_OFF_FNUM) & 0xFFFF == MAXSCAN
    call(m, fsm, 2500, f"ONN{MAXSCAN + 31:04d}", [P("HPDG", MAXSCAN + 31)])
    ref_setstate(m, F.L_LVS, 9994, "O", 0, 0)
    for n in range(9995, 10000):
        fsm.files[P("FD3D", n)] = bytearray(b"z")
    call(m, fsm, 2500, "SD.ERRV", [])                     # 9995..9999 belegt
    del fsm.files[P("FD3D", 9999)]
    call(m, fsm, 2500, "ONN9999", [P("HPDG", 9999)])
    call(m, fsm, 2500, "SD.ERRV", [])                     # voll: kein Schreiben, nichts ueberschrieben
    assert fsm.files[P("HPDG", 9999)].startswith(b"HPDG 1.76 N:9999 ")
    n_ok += 5
    return n_ok, sample


def selftest_gui(code, n_rand, seed=1760):
    rnd = random.Random(seed)
    ver = b"1.76"
    res, stat, depths, d_open, d_write, insn = [], Counter(), [], [], [], []
    sample, nseq = None, 0
    for lay, blk, kaddr, hp, maps in (
            ("LOW", 0x40540000, 0x40548000, 0x40550000, []),
            ("HE", 0xC0000000 - F.BLK_SIZE_F, 0xBFFF0100, 0xBFFF6000, [(0xBFFF0000, 0x10000)]),
            ("HT", 0xBFFF0000, 0xBFFF2000, 0xC0000000 - RH.HP_SIZE, [(0xBFFF0000, 0x10000)])):
        with F.layout("LOW", True), F.fastcfg():
            se = NEmu(code, maps)
            se.uc.mem_write(0x02000164, ver)
            for i in range(n_rand):
                m = make_case_n(rnd, blk, kaddr, hp)
                fsm = FSN(rnd, rand_files(rnd), ver)
                txt = rnd.choice((b"Ver:1.76\0", b"\0", b"Ver:1.76xxxxxxxxxx", b"V\0"))
                now = rnd.choice((0, 1999, 2000, 123456, 0xFFFFFF00, rnd.getrandbits(32)))
                if rnd.random() < 0.25:                 # knapp um die Entprellgrenze
                    now = (m.r32(F.L_LVS + RH.HP_OFF_FMS) + rnd.choice((0, 1, 1999, 2000, 2001, -1))) & M32
                R, out = one_call_n(se, m, blk, kaddr, hp, txt, now, fsm, seed + i, ver)
                key = (R["g"] or R["hs"] + R["ds"] + R["cs"]) if R["att"] else "-"
                stat[key] += 1
                depths.append(check_writes_n(out, blk, kaddr, F.L_LVS))
                d_open += out["d_open"]
                d_write += out["d_write"]
                insn.append(out["insn"])
                for pth, data in R["new"].items():
                    if "HPDG" in pth and R["hs"] == "O":
                        h = RH.Hpdg(data)                # Auswerter liest jede vollstaendige Datei fehlerfrei
                        assert not h.err and h.num == R["num"] and h.t == now, (h.err, pth)
                        hpb = ref_hpblk(m, F.L_LVS)
                        assert h.blk == ("OK" if hpb else h.blk) and (h.blk == "OK") == bool(hpb)
                        if hpb:
                            for nm, off, k in RH.ROWS:
                                assert h.w(off, k) == ([m.r32(hpb + off + 4 * j) for j in range(k)] if k > 1 else m.r32(hpb + off))
                            for tag, _r, n, seqoff in RH.RINGS:
                                assert len(h.rings[tag]) == min(m.r32(hpb + seqoff), n)
                            stat["_reader"] += 1
            k, smp = selftest_seq(se, blk, kaddr, hp, ver)
            nseq += k
            sample = sample or smp
            res.append(f"{lay} (fd3-Block {blk:#010x}, Dump {kaddr:#010x}, Diagnoseblock {hp:#010x}): {n_rand} Zufallsfaelle + "
                       f"{k} Folgeschritte == Referenz")
    return res, stat, max(depths), max(d_open), max(d_write), max(insn), sample


def selftest_e2e(hsample, fcode, stuck=None):
    """Ende zu Ende: Block aus dem Hook-Emulator -> FD3SN -> Datei -> Auswerter == Referenzzaehler."""
    L0 = HLAY["LOW"]
    blk, kaddr = 0x40548000, 0x40560000
    hp = L0["heap"]
    with F.layout("LOW", True), F.fastcfg():
        m = good_case(blk, kaddr, hp, fd3=False, hpblk=False)
        m.reg[hp][:] = hsample.reg[hp]
        L = F.L_LVS
        d, o = hsample.find(L0["lvs"] + RH.HP_OFF_PTR, 12)
        for k in range(3):
            m.wr(L + RH.HP_OFF_PTR + 4 * k, 4, int.from_bytes(d[o + 4 * k:o + 4 * k + 4], "little"))
        for a in range(s14.DIAG_OFF, s14.DIAG_OFF + 20, 4):
            m.wr(L + a, 4, hsample.r32(L0["lvs"] + a))
        m.wr(L + s14.R10_OFF, 4, 0x0204 ^ 0xA1100000); m.wr(L + s14.R10_OFF + 4, 4, 0x0204)      # R10: 4 Durchlaeufe, 2 Oeffnungen
        se = NEmu(fcode, [])
        se.uc.mem_write(0x02000164, b"1.76")
        fsm = FSN(random.Random(5)).good()
        R, out = one_call_n(se, m, blk, kaddr, hp, b"Ver:1.76\0", 0x00F00000, fsm, 3, b"1.76")
    assert R["line"].endswith(b"KONN0001"), R["line"]
    data = bytes(fsm.files["C:\\HPDG0001.TXT"])
    h = RH.Hpdg(data)
    assert not h.err and h.blk == "OK"
    for off in (RH.HP_DN_TOTAL, RH.HP_UP_TOTAL, RH.HP_TK_TOTAL, RH.HP_OP_TOTAL, RH.HP_PL_RISE, RH.HP_PL_STUCK):
        assert h.w(off) == hsample.r32(hp + off)
    txt = RH.summary(h, 12)
    assert any("R10 (H-READY, CAVE10): Durchlaeufe mod 10 = 4, Oeffnungen mod 10 = 2" in x for x in txt), txt[:6]
    assert any("S1-Down am LV-Screen" in x for x in txt) and any("Periodik" in x for x in txt)
    ev = h.merged()
    assert len(ev) == sum(min(hsample.r32(hp + so), n) for _t, _r, n, so in RH.RINGS)
    assert all((h.t - a["t"]) & M32 >= (h.t - b["t"]) & M32 for a, b in zip(ev, ev[1:])), "Ereignisse nicht zeitlich sortiert"
    if stuck is not None:
        assert h.w(RH.HP_PL_STUCK) == stuck
    return data, txt


def selftest_groups():
    sys.path.insert(0, str(ROOT / "tools"))
    import apply_patch as ap
    import build_all as ba
    ok76, ok74 = ba.STAGES["76"][2].split(","), ba.STAGES["74"][2].split(",")
    assert not ap.check_groups(ok76), ap.check_groups(ok76)
    core = lambda l: [x for x in l if not re.fullmatch(r"VN?\d+[AB]", x)]
    swap = {"HDG": "HDG2", "FD3SC": "FD3SN"}
    assert [swap.get(x, x) for x in core(ok74)] + ["HPDC", "HUP", "HTK", "HOP"] == core(ok76), (core(ok74), core(ok76))
    assert "CAVED" in ok76
    bad = {"HDG + HDG2": ok76 + ["HDG"], "HDG2 ohne HPDC": [x for x in ok76 if x != "HPDC"],
           "HUP ohne HPDC": [x for x in ok74] + ["HUP"], "HTK ohne HPDC": list(ok74) + ["HTK"], "HOP ohne HPDC": list(ok74) + ["HOP"],
           "HPDC ohne CAVED": [x for x in ok76 if x != "CAVED"], "FD3SC + FD3SN": ok76 + ["FD3SC"],
           "FD3S + FD3SN": ok76 + ["FD3S"], "HMENS ohne Blob": [x for x in ok76 if x != "FD3SN"],
           "FD3SN ohne fd3-Blob": [x for x in ok76 if x != "FD3CM"],
           "76 mit Version 74": core(ok76) + ["VN74A", "VN74B", "V74A", "V74B", "VN76A"]}
    for k, lst in bad.items():
        assert ap.check_groups(lst), f"nicht abgewiesen: {k}"
    return f"apply_patch-Gruppen: 76 gueltig, {len(bad)} Negativfaelle abgewiesen"


def image_diff():
    out, bad = [], 0
    V = [(0x0200011C, 0x0200011D), (0x02000166, 0x02000168), (0x020001F0, 0x020001F4), (0x0202001C, 0x0202001D),
         (0x02020066, 0x02020068)]
    hk = [(h[0], h[0] + 4) for h in HOOKS.values()]
    for tag, base, allowed in (("s76", BASE_TAG, V + hk + [(HPDC_ADDR, HPDC_ADDR + HPDC_SLOT), (FD3SN_ADDR, FD3SN_ADDR + FD3SN_SLOT)]),
                               ("s13r77", "s13r75", V)):
        a = (ROOT / f"build/fwdc230b_dec_{base}.bin").read_bytes()
        b = (ROOT / f"build/fwdc230b_dec_{tag}.bin").read_bytes()
        assert len(a) == len(b)
        diff = [i for i in range(len(a)) if a[i] != b[i]]
        runs = []
        for i in diff:
            if runs and i - runs[-1][1] <= 32:
                runs[-1][1] = i + 1
            else:
                runs.append([i, i + 1])
        rr = [(ROM_BASE + x, ROM_BASE + y) for x, y in runs]
        unexp = [r for r in rr if not any(p <= r[0] and r[1] <= q for p, q in allowed)]
        out.append(f"{tag} vs {base}: " + ", ".join(f"{x:#x}..{y - 1:#x}" for x, y in rr) +
                   f"; unerwartet: {[(hex(x), hex(y)) for x, y in unexp] or 'keine'}")
        bad += len(unexp)
    a = (ROOT / f"build/fwdc230b_dec_{BASE_TAG}.bin").read_bytes()
    b = (ROOT / "build/fwdc230b_dec_s76.bin").read_bytes()
    for nm, (addr, _o, _b, tgt, _d) in HOOKS.items():
        w = b[addr - ROM_BASE:addr - ROM_BASE + 4]
        ok = w == bl(addr, tgt)
        out.append(f"  {nm} {addr:#x}: {a[addr - ROM_BASE:addr - ROM_BASE + 4].hex()} -> {w.hex()} ({'bl ' + hex(tgt) if ok else 'FALSCH'})")
        bad += not ok
    for lo, hi, nm in ((0x02AA0000, 0x02AA2000, "Caves Stufe 11-14 (CAVE10/10B/11/CAVED ...)"),
                       (0x02AA4000, 0x02AAD000, "B&W, eye2, CAVE4E"), (0x02AAD000, 0x02AB4000, "FD3CM"),
                       (0x02AB4000, 0x02AE0000, "Modell"), (0x02AE4000, 0x02BA0000, "Rest des Caves (0xFF)")):
        same = a[lo - ROM_BASE:hi - ROM_BASE] == b[lo - ROM_BASE:hi - ROM_BASE]
        out.append(f"  {nm} {lo:#x}..{hi - 1:#x}: {'bytegleich 1.74' if same else 'VERSCHIEDEN'}")
        bad += not same
    # alte flash/-Images unveraendert (flash/SHA256SUMS)
    n = 0
    for ln in (ROOT / "flash/SHA256SUMS").read_text().splitlines():
        h, p = ln.split()
        f = ROOT / "flash" / p
        ok = f.exists() and hashlib.sha256(f.read_bytes()).hexdigest() == h
        n += ok
        if not ok:
            out.append(f"  flash/{p}: sha256 != SHA256SUMS")
            bad += 1
    out.append(f"  flash/SHA256SUMS: {n} Images sha256 unveraendert")
    return out, bad


def main():
    ap = argparse.ArgumentParser()
    for o in ("--entries", "--check", "--quick", "--diff"):
        ap.add_argument(o, action="store_true")
    ap.add_argument("--sample", help="Beispieldatei HPDG schreiben (Pfad)")
    a = ap.parse_args()
    if a.diff:
        out, bad = image_diff()
        print("\n".join(out))
        return 1 if bad else 0
    res, hooks, hinfo, finfo = build()
    ver = version_entries()
    blq = lambda x: 'b"' + "".join(f"\\x{c:02x}" if c < 0x20 or c > 0x7e else chr(c) for c in x) + '"'
    if a.entries:
        for k, (addr, code, desc) in res.items():
            print(f'    "{k}": (0x{addr:08X}, b"\\xff"*{len(code)}, bytes.fromhex("{code.hex()}"),\n             "{desc}"),')
        for k, (addr, o, n, d) in hooks.items():
            print(f'    "{k}": (0x{addr:08X}, bytes.fromhex("{o.hex()}"), bytes.fromhex("{n.hex()}"),\n            "{d}"),')
        for k, (addr, o, n, d) in ver.items():
            print(f'    "{k}": (0x{addr:08X}, {blq(o)}, {blq(n)}, "{d}"),')
        return 0
    if a.check:
        sys.path.insert(0, str(ROOT / "tools"))
        from apply_patch import PATCHES
        bad = 0
        items = {k: (v[0], b"\xff" * len(v[1]), v[1]) for k, v in res.items()}
        items.update({k: (x[0], x[1], x[2]) for k, x in hooks.items()})
        items.update({k: (x[0], x[1], x[2]) for k, x in ver.items()})
        for k, (addr, orig, code) in items.items():
            p = PATCHES.get(k)
            ok = p is not None and p[0] == addr and p[1] == orig and p[2] == code
            print(f"{k:7} {'OK' if ok else 'MISMATCH'}")
            bad += not ok
        return 1 if bad else 0
    t0 = time.time()
    nl = layout_check()
    ns = fw_facts(full=True)
    print(f"fw_facts OK (Hook-Stellen, Getter, vtable, malloc, Datei-API; lvs+0x83B0..C7 unbenutzt: Caves s74 + {ns} Befehle "
          f"Original); Layout hp_layout.h == read_hpdg.py ({nl} Konstanten, {len(RH.ROWS)} Zeilen)")
    hc, fc = res["HPDC"][1], res["FD3SN"][1]
    print(f"HPDC: {len(hc)} B @ {HPDC_ADDR:#x} (Slot {HPDC_SLOT:#x}), {hinfo['insn']} Insn, max sub sp {hinfo['maxsub']}, extern "
          f"{[hex(x) for x in hinfo['ext']]}; Huellen bytegenau, mrs/msr nur dort")
    for k, (addr, o, n, d) in hooks.items():
        print(f"  {k:5} {addr:#x}: {HOOKS[k][2].hex()} (s74; Original {o.hex()}) -> {n.hex()} (bl {HOOKS[k][3]:#x})")
    print(f"FD3SN: {len(fc)} B @ {FD3SN_ADDR:#x} (Slot {FD3SN_SLOT:#x}), {finfo['insn']} Insn (Code {finfo['code_bytes']} B), max sub sp "
          f"{finfo['maxsub']}, extern {[hex(x) for x in finfo['ext']]}")
    tot, worst, hsample = selftest_hooks(hc, 1200 if a.quick else 12000, 1761)
    nev = sum(tot[k] for k in "DUTO")
    print(f"Hooks (ARM, an den Hook-Adressen der Firmware) == Referenz: {nev} Ereignisse in {len(HLAY)} Adresslayouts "
          f"(Down {tot['D']}, Up {tot['U']}, Periodik {tot['T']}, op {tot['O']}); max {worst['ins']} Insn (mit Anlegen "
          f"{worst['ins_alloc']}), Stack {worst['stk']} B")
    print("  Gates " + " ".join(f"{'-ABCDEFGHIJKL?'[g]}:{tot[f'gate{g}']}" for g in range(14)) +
          " | Up " + " ".join(f"{k}:{tot[f'fate{k}']}" for k in range(7)))
    print("  Poll-Flanken je Hindernis " + " ".join(f"{k}:{tot[f'Pobs{k}']}" for k in range(12)) +
          f" | 'haengt' {sum(tot[f'Sobs{k}'] for k in range(12))} | op gesendet {tot['sent']} / nicht {tot['notsent']}")
    print("  Stoerungen " + " ".join(f"{k[6:]}:{v}" for k, v in sorted(tot.items()) if k.startswith("fault_")) +
          f" | ohne Block {tot['noblk']} | malloc ok {tot['malloc_ok']} / 0 {tot['malloc_0']} / abgelehnt {tot['malloc_rej']}")
    hscript = selftest_hook_script(hc)
    print("  Feste Folge (S1 gehalten ohne Down -> 'haengt' + 'Fix haette geoeffnet'; Gate J; Erfolg; op nicht gesendet; Gate I; "
          "AF): Zaehler/Ringe == ausgeschriebene Erwartung, CAVED zaehlt parallel")
    lines, stat, depth, dop, dwr, insn, fsample = selftest_gui(fc, 120 if a.quick else 1000)
    for x in lines:
        print("  " + x)
    print(f"  Status-Verteilung: {dict(sorted(stat.items()))}")
    print(f"  Stack FD3SN: max {depth} B unter dem Hook-sp; open/close/ready max {dop} B (Firmware FUN_025d671c: {S.FS_DEPTH_FW} B), "
          f"write max {dwr} B (Grenze {LIM_FS_WRITE}); Instruktionen je Aufruf max {insn}")
    assert dop <= LIM_FS_OPEN and dwr <= LIM_FS_WRITE and depth <= 400, (dop, dwr, depth)
    need = {"-", "L", "F", "M", "P", "V", "OOO", "ONN", "OON"}
    if not a.quick:
        need |= {"AOO", "OAO", "OOA", "BOO", "OBO", "OOB", "COO"}
    assert need <= set(stat), f"nicht alle Status getroffen: {need - set(stat)}"
    assert hsample is not None, "kein Beispielblock aus dem Hook-Test"
    data, txt = selftest_e2e(hsample, fc)
    data2, txt2 = selftest_e2e(hscript, fc, stuck=1)
    assert any("1 Ereignisse (5 Polls, laengste Folge 5); davon haette der Fix 1 geoeffnet" in x for x in txt2), txt2
    assert any("Mittel 46.8 ms" in x for x in txt2) or any("Periodik FUN_0231857c: 14 Aufrufe" in x for x in txt2), txt2
    print(f"Ende zu Ende (Hook-Emulator -> FD3SN -> HPDG0001.TXT {len(data)} B -> read_hpdg.py): Zaehler == Referenz")
    for x in txt[:14]:
        print("    | " + x)
    if a.sample:
        Path(a.sample).write_bytes(data)
    print("  " + selftest_groups())
    print(f"Selbsttests 1.76 OK ({time.time() - t0:.0f} s)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
