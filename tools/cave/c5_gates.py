#!/usr/bin/env python3
"""
c5_gates.py — Schalter-Stubs der Stufe 1.90 (notes/stage_c5menu.md Abschnitt 8): macht bestehende Hooks zur Laufzeit
abschaltbar, ohne die Cave-Blobs der Funktionen anzufassen. Jeder Hook zeigt statt auf seinen Cave auf einen Stub im
Blob C5G; der Stub liest das Einstellungsbyte (Setting 0x151 Bank 0, Bitmaske, vom Menue C5 geschrieben) und springt
entweder in den bisherigen Cave (Bit 0 = Funktion an, Auslieferung) oder fuehrt genau den Original-Befehl der Firmware
aus (Bit 1 = Funktion aus). Alle Register und Flags bleiben erhalten; der Stub braucht 12 Byte Stack unter sp.

Wird von build_stage_c5b.py importiert (Bau + Selbsttest).
"""
import random, struct, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT / "tools/cave"))
sys.path.insert(0, str(ROOT / "tools"))
import build_stage12 as s12                     # noqa: E402
import build_stage_c5 as C5                     # noqa: E402

ROM, DEC = C5.ROM, C5.DEC
C5G_ADDR, C5G_SLOT = 0x02AF1800, 0x400
SET_OFF, CAM_GUARD, CAM_OBJ = C5.SET_OFF, C5.CAM_GUARD, C5.CAM_OBJ

# Bits des Einstellungsbytes. Bit gesetzt = Funktion AUS (Ausnahme AHFD: gesetzt = Hersteller-Augensuche AN),
# damit der ROM-Default 0 dem Verhalten von 1.86 entspricht.
BIT_BW, BIT_FX, BIT_HP, BIT_LUPE, BIT_CAF, BIT_FRAME, BIT_AHFD = 1, 2, 4, 8, 0x10, 0x20, 0x40

HS3C_ADDR, HS3C_BR = 0x02324450, 0x02324494     # umgebauter Up-Handler (92 B) und sein 'b CAVE2'

# name, Hook-Adresse, Art, Cave-Ziel (Funktion an), Original (Ziel oder Befehl), Bit, alter Patchname
#   b    : Hook 'b CAVE' ersetzt 'b ORIG'           -> aus: b ORIG
#   beq  : Hook 'beq CAVE' ersetzt 'beq ORIG'       -> aus: b ORIG (Stub wird nur bei Z erreicht)
#   bl   : Hook 'bl CAVE' ersetzt 'bl ORIG'         -> aus: b ORIG (lr = Hook+4 bleibt)
#   blx  : Hook 'bl CAVE' ersetzt einen Befehl      -> aus: Befehl; bx lr
#   bx   : Hook 'b CAVE' ersetzt einen Befehl       -> aus: Befehl; b Hook+4
#   ret  : 'b CAVE' in eigenem Code                 -> aus: Befehl (Ruecksprung)
GATES = [
    ("GFXBW", 0x026FBEE0, "bx", 0x02AA4000, "push {r4, r5, r6, lr}", BIT_FX, "FXBW"),
    ("GHS2C", 0x02323BF4, "b", 0x02AA0000, 0x02323578, BIT_HP, "HS2C"),
    ("GHS1M", 0x0232362C, "b", 0x02AA1600, 0x02323714, BIT_HP, "HS1M"),
    ("GHS3C", HS3C_BR, "ret", 0x02AA0020, "pop {r4, r5, r6, pc}", BIT_HP, "HS3C"),
    ("GHRDY", 0x02317EC8, "blx", 0x02AA1400, "ldrb r0, [r4, #0x113]", BIT_HP, "HRDY"),
    ("GHRDB", 0x0231832C, "blx", 0x02AA1640, "strb r5, [r4, #0x128]", BIT_HP, "HRDB"),
    ("GHTK", 0x02318588, "bl", 0x02AA2008, 0x026DA5E4, BIT_HP, "HTK"),
    ("GHLUP", 0x02316C20, "beq", 0x02AA0600, 0x02316C34, BIT_LUPE, "HLUP"),
    ("GHCAF", 0x026710BC, "bl", 0x02AA0420, 0x028330EC, BIT_CAF, "HCAF"),
    ("GHEOS", 0x02311154, "bx", 0x02AA1000, "ldr r0, [sp, #0xc30]", BIT_FRAME, "HEOS"),
]
AFL_ADDR = 0x027522AC                           # mov r1,#9 (Original) / mov r1,#1 (AFL1, 1.82)


def cond_b(frm, to, cond=0xE, link=False):
    off = (to - frm - 8) >> 2
    return struct.pack("<I", cond << 28 | (0xB if link else 0xA) << 24 | (off & 0xFFFFFF))


def source():
    s = f"""
bits:                                   @ r0 = Einstellungsbyte, 0 solange Kamera-Singleton/Store fehlen; nur r0, Flags
    ldr   r0, guard
    ldr   r0, [r0]
    ands  r0, r0, #1
    bxeq  lr
    ldr   r0, cam
    ldr   r0, [r0, #0xc]
    cmp   r0, #0
    ldrbne r0, [r0, #{SET_OFF:#x}]
    bx    lr
guard: .word {CAM_GUARD:#x}
cam:   .word {CAM_OBJ:#x}
"""
    for name, hook, kind, cave, orig, bit, _ in GATES:
        if kind in ("b", "beq", "bl"):
            off = f"    b     {orig:#x}"
        elif kind == "blx":
            off = f"    {orig}\n    bx    lr"
        elif kind == "bx":
            off = f"    {orig}\n    b     {hook + 4:#x}"
        else:
            off = f"    {orig}"
        s += f"""
{name}:
    push  {{r0, r1, lr}}
    mrs   r1, apsr
    bl    bits
    tst   r0, #{bit:#x}
    bne   {name}_off
    msr   apsr_nzcvq, r1
    pop   {{r0, r1, lr}}
    b     {cave:#x}
{name}_off:
    msr   apsr_nzcvq, r1
    pop   {{r0, r1, lr}}
{off}
"""
    s += f"""
GAFL:                                   @ 'bl' von {AFL_ADDR:#x} statt mov r1,#imm: r1 = 9 (Bit gesetzt) oder 1; lr dort tot
    push  {{r0, r2, lr}}
    mrs   r2, apsr
    bl    bits
    tst   r0, #{BIT_AHFD:#x}
    mov   r1, #1
    movne r1, #9
    msr   apsr_nzcvq, r2
    pop   {{r0, r2, lr}}
    bx    lr
"""
    return s


def labels(src, base):
    """Adressen der Stub-Einspruenge: jedes Label einzeln ueber die Laenge des Codes davor."""
    out = {}
    lines = src.split("\n")
    for i, ln in enumerate(lines):
        t = ln.split("@")[0].strip()
        if t.endswith(":") and not t.endswith("_off:") and t[:-1] not in ("bits", "guard", "cam"):
            pre = "\n".join(lines[:i])
            # Vorwaertsreferenzen im Praefix aufloesen: Praefix + Rest assemblieren ist noetig -> Laenge ueber Marker
            out[t[:-1]] = pre
    full = s12.asm(src, base)
    res = {}
    for name, pre in out.items():
        # Laenge des Praefix = Anzahl Befehle/Woerter davor; alle Zeilen erzeugen genau 4 Byte
        n = 0
        for ln in pre.split("\n"):
            t = ln.split("@")[0].strip()
            if not t or t.endswith(":"):
                continue
            if ":" in t and t.split(":")[1].strip().startswith(".word"):
                n += 4
                continue
            n += 4
        res[name] = base + n
    return full, res


def build(old_patches):
    """-> (entries, labels). old_patches = apply_patch.PATCHES (fuer die Originalbytes der Hook-Stellen)."""
    src = source()
    code, lab = labels(src, C5G_ADDR)
    assert len(code) <= C5G_SLOT and len(code) % 4 == 0, len(code)
    e = {"C5G": (C5G_ADDR, b"\xff" * len(code), code,
                 "Schalter-Stubs 1.90 (tools/cave/c5_gates.py): je Hook Setting 0x151 Bank 0 (Bitmaske, Menue C5) lesen; "
                 "Bit 0 -> bisheriger Cave, Bit 1 -> Original-Befehl der Firmware; alle Register/Flags erhalten")}
    for name, hook, kind, cave, orig, bit, oldname in GATES:
        o = old_patches[oldname]
        if kind == "ret":
            assert o[0] == HS3C_ADDR and len(o[2]) == 92
            new = bytearray(o[2])
            i = hook - HS3C_ADDR
            assert bytes(new[i:i + 4]) == cond_b(hook, cave), "HS3C: b CAVE2 nicht an der erwarteten Stelle"
            new[i:i + 4] = cond_b(hook, lab[name])
            e[name] = (o[0], bytes(o[1]), bytes(new),
                       f"wie {oldname}, aber 'b CAVE2' @{hook:#x} -> b {name} (C5G, Bit {bit:#x}: aus -> Ruecksprung wie "
                       f"das Original bei f0==4)")
            continue
        assert o[0] == hook and len(o[1]) == 4, oldname
        cond = 0 if kind == "beq" else 0xE
        link = kind in ("bl", "blx")
        assert bytes(o[2]) == cond_b(hook, cave, cond, link), (oldname, bytes(o[2]).hex())
        if kind in ("b", "beq", "bl"):
            assert bytes(o[1]) == cond_b(hook, orig, cond, link), oldname
        else:
            assert bytes(o[1]) == s12.asm(orig, hook), oldname
        e[name] = (hook, bytes(o[1]), cond_b(hook, lab[name], cond, link),
                   f"wie {oldname}, aber ueber Schalter-Stub {name} (C5G, Setting 0x151 Bit {bit:#x}: gesetzt -> "
                   f"Original der Firmware, sonst Cave {cave:#x})")
    o = old_patches["AFL1"]
    assert o[0] == AFL_ADDR and bytes(o[1]) == s12.asm("mov r1, #9", 0) and bytes(o[2]) == s12.asm("mov r1, #1", 0)
    e["GAFL"] = (AFL_ADDR, bytes(o[1]), cond_b(AFL_ADDR, lab["GAFL"], link=True),
                 f"FUN_02752074: mov r1,#9 -> bl GAFL (C5G): AHFD-Flags 1 wie AFL1 (1.82), mit Setting 0x151 Bit "
                 f"{BIT_AHFD:#x} wieder 9 (Hersteller-Augensuche an)")
    return e, lab


# ---------------------------------------------------------------------------
# Selbsttest: jeder Stub gegen den Einzelschritt des alten Hook-Befehls (Bit 0) bzw. des Original-Befehls (Bit 1)
# ---------------------------------------------------------------------------
STK, OBJ, STORE = 0x40F08000, 0x40100000, 0x40300000


def _emu(patches, start, allowed, regs, flags, mem):
    from unicorn import Uc, UC_ARCH_ARM, UC_MODE_ARM, UC_HOOK_CODE
    from unicorn.arm_const import (UC_ARM_REG_R0, UC_ARM_REG_SP, UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_CPSR)
    uc = Uc(UC_ARCH_ARM, UC_MODE_ARM)
    uc.mem_map(ROM, 0x01100000)
    uc.mem_write(ROM, DEC)
    for a, b in patches:
        uc.mem_write(a, bytes(b))
    uc.mem_map(0x40000000, 0x00800000)
    uc.mem_map(0x40F00000, 0x00010000)
    for a, b in mem:
        uc.mem_write(a, b)
    for i, v in enumerate(regs[:13]):
        uc.reg_write(UC_ARM_REG_R0 + i, v)
    uc.reg_write(UC_ARM_REG_SP, STK)
    uc.reg_write(UC_ARM_REG_LR, regs[13])
    cpsr = (uc.reg_read(UC_ARM_REG_CPSR) & 0x0FFFFFFF) | flags << 28
    uc.reg_write(UC_ARM_REG_CPSR, cpsr)
    n = [0]

    def on_code(u, a, s, _):
        n[0] += 1
        if not allowed(a) or n[0] > 64:
            u.emu_stop()
    uc.hook_add(UC_HOOK_CODE, on_code)
    uc.emu_start(start, 0, count=100)
    out = [uc.reg_read(UC_ARM_REG_R0 + i) for i in range(13)]
    out += [uc.reg_read(UC_ARM_REG_SP), uc.reg_read(UC_ARM_REG_LR), uc.reg_read(UC_ARM_REG_PC),
            uc.reg_read(UC_ARM_REG_CPSR) >> 28]
    ram = bytes(uc.mem_read(OBJ, 0x200)) + bytes(uc.mem_read(STK, 0xC40)) + bytes(uc.mem_read(STK - 0x40, 0x40 - 12))
    return out, ram, bytes(uc.mem_read(STK - 12, 12))


def selftest(e, lab, old_patches):
    rnd = random.Random(1890)
    in_g = lambda a: C5G_ADDR <= a < C5G_ADDR + len(e["C5G"][2])
    blob = [(C5G_ADDR, e["C5G"][2])]
    cases = [(1, STORE, v) for v in (0, 0xFF, 0x7F, 0x80, 1, 2, 4, 8, 0x10, 0x20, 0x40, 0x55, 0xAA)] + \
            [(0, STORE, 0xFF), (0xFFFFFFFE, STORE, 0xFF), (1, 0, 0xFF)]
    total = 0
    for name, hook, kind, cave, orig, bit, oldname in GATES + [("GAFL", AFL_ADDR, "afl", 0, 0, BIT_AHFD, "AFL1")]:
        new = e[name]
        for guard, store, val in cases:
            eff = val if (guard & 1 and store) else 0
            for _ in range(40):
                regs = [rnd.getrandbits(32) for _ in range(14)]
                regs[4] = OBJ
                flags = rnd.getrandbits(4)
                stack = bytearray(rnd.getrandbits(8) for _ in range(0xC80))
                struct.pack_into("<I", stack, 0x40 + 12, 0x02345678 & ~3)      # pc-Wort fuer pop {r4,r5,r6,pc}
                mem = [(CAM_GUARD, struct.pack("<I", guard)), (CAM_OBJ + 0xC, struct.pack("<I", store)),
                       (STORE + SET_OFF, bytes([val])), (OBJ, bytes(rnd.getrandbits(8) for _ in range(0x200))),
                       (STK - 0x40, bytes(stack))]
                got = _emu(blob + [(new[0], new[2])], hook, lambda a: a == hook or in_g(a), regs, flags, mem)
                if kind == "afl":
                    ref_insn = s12.asm("mov r1, #9" if eff & bit else "mov r1, #1", hook)
                    assert ref_insn == (old_patches["AFL1"][1] if eff & bit else old_patches["AFL1"][2])
                elif eff & bit:                                 # aus -> Original-Befehl der Firmware
                    ref_insn = DEC[hook - ROM:hook - ROM + 4] if kind != "ret" else s12.asm(orig, hook)
                    if kind == "ret":                           # Original FUN_023243b4: f0 == 4 -> popeq {r4,r5,r6,pc}
                        assert DEC[0x02324458 - ROM:0x0232445C - ROM] == s12.asm("popeq {r4, r5, r6, pc}", 0)
                else:                                           # an -> der Hook-Befehl von 1.86
                    ref_insn = cond_b(hook, cave, 0 if kind == "beq" else 0xE, kind in ("bl", "blx"))
                    assert old_patches[oldname][2][hook - old_patches[oldname][0]:][:4] == ref_insn
                ref = _emu([(hook, ref_insn)], hook, lambda a: a == hook, regs, flags, mem)
                a, b = list(got[0]), list(ref[0])
                if kind == "afl" or (kind == "blx" and eff & bit):
                    # 'bl' ueberschreibt lr. AFL: dort tot (bl davor und danach). blx: schon der 1.86-Hook war ein bl
                    # an dieser Stelle (am Body seit Stufe 16/17), der Original-Befehl selbst laesst lr stehen.
                    assert a[14] == hook + 4 == a[15]
                    a[14] = b[14]
                assert a == b, (name, hex(val), [hex(x) for x in a], [hex(x) for x in b])
                assert got[1] == ref[1], (name, "Speicher")
                total += 1
    # Hook-Stellen: Kontext, auf den sich die Stubs verlassen
    w = lambda a: struct.unpack_from("<I", DEC, a - ROM)[0]
    assert w(AFL_ADDR - 4) >> 24 == 0xEB and w(AFL_ADDR + 8) >> 24 == 0xEB, "AFL: lr nicht tot (bl davor/danach)"
    assert DEC[AFL_ADDR + 4 - ROM:AFL_ADDR + 8 - ROM] == s12.asm("mov r0, sp", 0)
    return (f"C5G: {len(GATES) + 1} Stubs x {len(cases)} Einstellungswerte x 40 Zufallszustaende = {total} Faelle; "
            f"Bit 0 = Einzelschritt des 1.86-Hooks, Bit 1 = Einzelschritt des Original-Befehls (Register, Flags, sp, lr, "
            f"pc, Speicher gleich); {len(e['C5G'][2])} B")
