#!/usr/bin/env python3
"""
build_stage_afmode.py - Stufe 3.00.1 (private notes): 3.00 mit LYESH statt LYESG.
Fehler seit 2.84: der gruene Gesichts-/Augenrahmen (Ebene 1) und die eigene Augensuche liefen im LV in JEDEM
AF-Feldmodus (auch MF mit Einzelfeld), weil die Pentax-Erkennung immer laeuft und erst die GUI (Feldmodus 2) ausblendet.
  LYESH    0x02B56000  statt LYESG: mod_eyesw.c -DEYS_FD_DIRECT -DEYS_GOLDEN -DEYS_AFMODE (Feldmodus != Gesicht = wie
                       EYE DETECTION AUS; Golden-Kasten unberuehrt)
  FD3SN5, VD1A/VD1B    Entwicklungsnummer ".1" (Versionsfelder bleiben 3.00)
3.00 und alle aelteren Stufen bleiben bytegleich (LYESG ohne -DEYS_AFMODE).

  PYTHONPATH=build/pytools:build/pylib python3 tools/cave/build_stage_afmode.py [--entries|--check]
"""
import argparse, random, struct, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT / "tools/cave"))
sys.path.insert(0, str(ROOT / "tools"))
import build_stage12                            # noqa: E402,F401
import build_stage_public276 as P6              # noqa: E402
import build_stage_public287 as P7              # noqa: E402

ROM = 0x02000000
BASE, NEW = "300", "300.1"
FLAGS_G = ("-DEYS_FD_DIRECT=1", "-DEYS_GOLDEN=1")
FLAGS_H = FLAGS_G + ("-DEYS_AFMODE=1",)
DESC = ("C-Blob 3.00.1 (zig, tools/mod/mod_eyesw.c -DEYS_FD_DIRECT -DEYS_GOLDEN -DEYS_AFMODE): wie LYESG, eigene "
        "Augenerkennung + Ebene-1-Rahmen nur im LV-AF-Feldmodus Gesicht (Tick liest FUN_026f6da4(this+0xB4, 0) nach "
        "F_AFM; Feldmodus != 2 wirkt wie EYE DETECTION AUS); Sprungtabelle wie LYESG")

# mod_eyesw.h / mod_eyesw.c
LF_BASE, LF_MAGIC = 0x40408100, 0x31535945
F_MAGIC, F_FP, F_LAST, F_SW, F_OFFT = 0x00, 0x04, 0x08, 0x10, 0x1C
F_AFM, F_AFMT = 0x84, 0x88
S_EYEOFF = 0x90 + 0x50
K_OTM = 0x403081E0
LVS_EYE_A, LVS_EYE_B = 0x835A, 0x835C
FW_AFMODE, FW_C5BITS, FW_GOLD_KEY = 0x026F6DA4, 0x02AF1800, 0x02B5A000
CAVE4E, EYE_RET = 0x02AAC000, 0x02664088
SW_OFF = 0x20


def build():
    code, sym = P6.cc("mod_eyesw.c", "mod_eyesw.ld", "lyf_entry", P7.LF_ADDR, FLAGS_H)
    assert len(code) <= P7.LF_SLOT, len(code)
    return code, sym


def entries(code):
    return {"LYESH": (P7.LF_ADDR, b"\xff" * len(code), code, DESC)}


def patch_list():
    import build_all
    r = {"LYESG": "LYESH", "FD3SN4": "FD3SN5"}
    return [r.get(k, k) for k in build_all.STAGES[BASE][2].split(",")] + ["VD1A", "VD1B"]


# ---------------------------------------------------------------------------- statisch
def selftest_static(code, sym):
    from apply_patch import PATCHES, check_groups
    out = []
    g, gs = P6.cc("mod_eyesw.c", "mod_eyesw.ld", "lyf_entry", P7.LF_ADDR, FLAGS_G)
    assert g == PATCHES["LYESG"][2], "LYESG (3.00) weicht vom Neubau ohne -DEYS_AFMODE ab"
    out.append(f"LYESG bytegleich zum Neubau ohne -DEYS_AFMODE; LYESH {len(code)} B (LYESG {len(g)} B, Slot {P7.LF_SLOT:#x})")
    # Sprungtabelle: Kopf gleich (b-Ziele zeigen auf die gleichnamigen Stubs)
    assert code[8:16] == g[8:16] == struct.pack("<II", LF_MAGIC, 1)
    for off in (0, 4, 0x10, 0x14, 0x18):
        assert P7.btarget(struct.unpack_from("<I", code, off)[0], P7.LF_ADDR + off) is not None
    lsyms = set(P7.ld_syms("mod_eyesw.ld").values())
    n, ext = P7._audit("LYESH", code, sym, P7.LF_ADDR, "__lyf_code_end", lsyms)
    _, ext_g = P7._audit("LYESG", g, gs, P7.LF_ADDR, "__lyf_code_end", lsyms)
    assert ext - ext_g == {FW_AFMODE}, sorted(hex(x) for x in ext ^ ext_g)
    assert ext_g <= ext
    out.append(f"Audit LYESH {n} Befehle, extern = LYESG + FUN_026f6da4")
    ws_h = {w for w in P6.blob_consts(code) if 0x40400000 <= w < 0x40410000}
    ws_g = {w for w in P6.blob_consts(g) if 0x40400000 <= w < 0x40410000}
    stray = [hex(w) for w in ws_h if w != P7.MOD2_ANCHOR and not P7.LF_BASE <= w < P7.LF_BASE + P7.LF_SIZE]
    assert not stray, stray
    out.append(f"RAM-Konstanten nur EYS1/MOD2 ({len(ws_h)}; LYESG {len(ws_g)})")
    # F_AFM/F_AFMT: kein anderer Patch der 3.00 verweist auf 0x40408184..0x4040818B
    import build_all
    hits = [(k, hex(w)) for k in build_all.STAGES[BASE][2].split(",") if k != "LYESG"
            for w in P6.blob_consts(PATCHES[k][2]) if LF_BASE + F_AFM <= w < LF_BASE + F_AFMT + 4]
    assert not hits, hits
    # F_AFM/F_AFMT liegen in der Luecke F_DRAWT+4 .. F_STAT: LYESG schreibt/liest dort nie (Offsets 0x84/0x88 nicht als
    # Immediate relativ zu LF_BASE) -> im Emulator unten geprueft (Schreibwaechter)
    plist = patch_list()
    err = check_groups(plist)
    assert not err, err
    out.append(f"check_groups: Patchliste 3.00.1 ({len(plist)} Patches) ok")
    return "\n".join(out)


# ---------------------------------------------------------------------------- Emulator
class Emu:
    """LYESH allein, Firmware-Aufrufe per Hook: fw_c5bits/fw_afmode/fw_gold_key mit Vorgaben, alles andere -> 0"""
    RET = 0x02FFFF00
    CAM, THIZ, LVS = 0x41000000, 0x41100000, 0x41200000

    def __init__(self, code, sym):
        from unicorn import Uc, UC_ARCH_ARM, UC_MODE_ARM, UC_HOOK_CODE, UC_HOOK_MEM_WRITE
        from unicorn.arm_const import UC_ARM_REG_SP
        self.uc = uc = Uc(UC_ARCH_ARM, UC_MODE_ARM)
        uc.mem_map(ROM, 0x01000000)
        uc.mem_map(0x40000000, 0x00500000)
        uc.mem_map(0x41000000, 0x00400000)
        uc.mem_map(0x42000000, 0x00100000)              # Stapel
        uc.mem_write(P7.LF_ADDR, code)
        self.sym, self.code_end = sym, P7.LF_ADDR + len(code)
        self.c5 = 0
        self.afm = 2
        self.calls = []
        self.writes = []
        uc.hook_add(UC_HOOK_CODE, self._code)
        uc.hook_add(UC_HOOK_MEM_WRITE, self._write)
        self.sp0 = 0x42080000
        uc.reg_write(UC_ARM_REG_SP, self.sp0)

    def _write(self, uc, access, addr, size, value, data):
        self.writes.append((addr, size, value))

    def _code(self, uc, addr, size, data):
        from unicorn.arm_const import UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_LR, UC_ARM_REG_PC
        if P7.LF_ADDR <= addr < self.code_end or addr == self.RET or addr in (CAVE4E, EYE_RET):
            return
        r0, r1 = uc.reg_read(UC_ARM_REG_R0), uc.reg_read(UC_ARM_REG_R1)
        self.calls.append((addr, r0, r1))
        ret = {FW_C5BITS: self.c5, FW_AFMODE: self.afm, FW_GOLD_KEY: 0}.get(addr, 0)
        uc.reg_write(UC_ARM_REG_R0, ret)
        uc.reg_write(UC_ARM_REG_PC, uc.reg_read(UC_ARM_REG_LR))

    def w32(self, a, v):
        self.uc.mem_write(a, struct.pack("<I", v & 0xFFFFFFFF))

    def r32(self, a):
        return struct.unpack("<I", self.uc.mem_read(a, 4))[0]

    def r16(self, a):
        return struct.unpack("<H", self.uc.mem_read(a, 2))[0]

    def state(self, valid, afm_field=0, now=100000):
        for i in range(0, 0x120, 4):
            self.w32(LF_BASE + i, 0)
        self.w32(K_OTM, now)
        if valid:
            self.w32(LF_BASE + F_MAGIC, LF_MAGIC)
            self.w32(LF_BASE + F_FP, 0)                  # MOD2-Anker leer -> Fingerabdruck 0
            self.w32(LF_BASE + F_LAST, now - 50)
        self.w32(LF_BASE + F_AFM, afm_field)

    def call(self, entry, r0, until=None):
        from unicorn.arm_const import UC_ARM_REG_R0, UC_ARM_REG_LR, UC_ARM_REG_SP
        self.calls, self.writes = [], []
        self.uc.reg_write(UC_ARM_REG_R0, r0)
        self.uc.reg_write(UC_ARM_REG_LR, self.RET)
        self.uc.reg_write(UC_ARM_REG_SP, self.sp0)
        self.uc.emu_start(entry, until if until is not None else self.RET, count=200000)
        assert self.uc.reg_read(UC_ARM_REG_SP) == self.sp0 or until is not None
        return self.uc.reg_read(UC_ARM_REG_R0)


def selftest_emu(code, sym):
    from unicorn.arm_const import UC_ARM_REG_PC
    em = Emu(code, sym)
    out, n = [], 0
    layer_fns = {0x0254ADF0, 0x025497B8, 0x02549330, 0x0254931C, 0x02545A38, 0x02548E7C, 0x02549734, 0x0230823C}
    # --- Tick: AN/AUS x Feldmodus x cam gueltig/ungueltig x Zustand neu/vorhanden
    for sw in (0, SW_OFF, 0xFF ^ SW_OFF, 0xFF):
        for afm in list(range(8)) + [0x11, 0xFF]:
            for cam_ok in (1, 0):
                for valid in (1, 0):
                    em.c5, em.afm = sw, afm
                    em.state(valid, afm_field=0x55)
                    em.w32(Emu.THIZ + 0xB4, Emu.CAM if cam_ok else 0x01234567)
                    t0 = em.r32(LF_BASE + F_AFMT)
                    em.call(sym["lyf_tick"], Emu.THIZ)
                    exp_afm = (afm + 1) if cam_ok else 0
                    assert em.r32(LF_BASE + F_AFM) == exp_afm, (sw, afm, cam_ok, hex(em.r32(LF_BASE + F_AFM)))
                    afm_off = cam_ok and afm != 2
                    assert em.r32(LF_BASE + F_AFMT) == (0 if not valid else t0) + (1 if afm_off else 0)
                    off = bool(sw & SW_OFF) or afm_off
                    assert em.r32(LF_BASE + F_SW) == (1 if off else 0), (sw, afm, cam_ok)
                    af_calls = [c for c in em.calls if c[0] == FW_AFMODE]
                    assert af_calls == ([(FW_AFMODE, Emu.CAM, 0)] if cam_ok else []), af_calls
                    if off:
                        # AUS-Weg: nur Schalter, Feldmodus, Golden-Schluessel; keine Ebene, kein Mutex
                        assert {c[0] for c in em.calls} <= {FW_C5BITS, FW_AFMODE, FW_GOLD_KEY}, em.calls
                        assert em.r32(LF_BASE + F_OFFT) >= 1
                    assert not any(c[0] in layer_fns for c in em.calls) or not off
                    # Schreibwaechter: nur eigener Zustand (+ Stapel)
                    for a, s, v in em.writes:
                        assert LF_BASE <= a < LF_BASE + 0x120 or 0x42000000 <= a < 0x42100000, hex(a)
                    n += 1
    out.append(f"Tick: {n} Faelle (Schalter x Feldmodus x cam x Zustand): F_AFM = Modus+1 bzw. 0, AUS bei Bit 5 oder "
               f"Modus != 2, AUS-Weg ohne Ebene/Mutex, nur EYS1 geschrieben")
    # --- lyf_eye (FDS) direkt
    m = 0
    for sw in (0, SW_OFF):
        for valid in (1, 0):
            for field in list(range(9)) + [0x12, 0x100]:
                for lvs in (Emu.LVS, 0, 0x01000000):
                    em.c5 = sw
                    em.state(valid, afm_field=field)
                    if lvs == Emu.LVS:
                        em.w32(lvs + LVS_EYE_A, 0xA5A5A5A5)
                    r = em.call(sym["lyf_eye"], lvs)
                    off = bool(sw) or (valid and field not in (0, 3))
                    assert r == (0 if off else 1), (sw, valid, field, r)
                    if lvs == Emu.LVS:
                        exp = (0, 0) if off else (0xA5A5, 0xA5A5)
                        assert (em.r16(lvs + LVS_EYE_A), em.r16(lvs + LVS_EYE_B)) == exp, (sw, valid, field)
                    assert not any(c[0] == FW_AFMODE for c in em.calls), "FDS ruft FUN_026f6da4"
                    assert {c[0] for c in em.calls} <= {FW_C5BITS}, em.calls
                    for a, s, v in em.writes:
                        ok = (LF_BASE <= a < LF_BASE + 0x120 or 0x42000000 <= a < 0x42100000
                              or (lvs == Emu.LVS and a in (lvs + LVS_EYE_A, lvs + LVS_EYE_B)))
                        assert ok, hex(a)
                    if off and valid and lvs == Emu.LVS:
                        assert em.r32(LF_BASE + S_EYEOFF) == 1
                    m += 1
    out.append(f"lyf_eye: {m} Faelle: 1 nur bei Schalter AN und (Zustand ungueltig oder F_AFM 0/3), sonst 0 mit "
               f"Augenpunkt 0/0; kein Firmware-Aufruf ausser C5G bits im FDS")
    # --- eye_stub: Register/Flags erhalten, Ziel CAVE4E bzw. Original
    from unicorn.arm_const import (UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3, UC_ARM_REG_R4,
                                   UC_ARM_REG_R5, UC_ARM_REG_R6, UC_ARM_REG_R7, UC_ARM_REG_R8, UC_ARM_REG_R9,
                                   UC_ARM_REG_R10, UC_ARM_REG_R11, UC_ARM_REG_R12, UC_ARM_REG_SP, UC_ARM_REG_LR,
                                   UC_ARM_REG_CPSR)
    regs = [UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3, UC_ARM_REG_R4, UC_ARM_REG_R5, UC_ARM_REG_R6,
            UC_ARM_REG_R8, UC_ARM_REG_R9, UC_ARM_REG_R10, UC_ARM_REG_R11, UC_ARM_REG_R12, UC_ARM_REG_LR]
    rnd = random.Random(3001)
    k = 0
    stub = P7.LF_ADDR + 0x18
    for field in (0, 1, 3, 4, 7):
        for sw in (0, SW_OFF):
            for _ in range(6):
                em.c5 = sw
                em.state(1, afm_field=field)
                vals = [rnd.getrandbits(32) for _ in regs]
                for r, v in zip(regs, vals):
                    em.uc.reg_write(r, v)
                em.uc.reg_write(UC_ARM_REG_R7, Emu.LVS)
                em.uc.reg_write(UC_ARM_REG_SP, em.sp0)
                flags = rnd.getrandbits(4) << 28
                em.uc.reg_write(UC_ARM_REG_CPSR, (em.uc.reg_read(UC_ARM_REG_CPSR) & 0x0FFFFFFF) | flags)
                em.calls = []
                hit = []

                def stop(uc, addr, size, data, hit=hit):
                    if addr in (CAVE4E, EYE_RET):
                        hit.append(addr)
                        uc.emu_stop()
                from unicorn import UC_HOOK_CODE
                h = em.uc.hook_add(UC_HOOK_CODE, stop, begin=CAVE4E, end=CAVE4E)
                h2 = em.uc.hook_add(UC_HOOK_CODE, stop, begin=EYE_RET, end=EYE_RET)
                em.uc.emu_start(stub, 0, count=100000)
                em.uc.hook_del(h)
                em.uc.hook_del(h2)
                off = bool(sw) or field not in (0, 3)
                assert hit == [EYE_RET if off else CAVE4E], (hit, sw, field)
                assert [em.uc.reg_read(r) for r in regs] == vals
                assert em.uc.reg_read(UC_ARM_REG_R7) == Emu.LVS and em.uc.reg_read(UC_ARM_REG_SP) == em.sp0
                assert em.uc.reg_read(UC_ARM_REG_CPSR) >> 28 == flags >> 28
                k += 1
    out.append(f"eye_stub: {k} Faelle, Ziel CAVE4E nur bei Augen AN und Feldmodus Gesicht/unbekannt, sonst 0x02664088; "
               f"r0-r12/sp/lr/NZCV erhalten")
    return "\n".join(out)


def main():
    ap = argparse.ArgumentParser()
    for o in ("--entries", "--check"):
        ap.add_argument(o, action="store_true")
    a = ap.parse_args()
    code, sym = build()
    res = entries(code)
    if a.entries:
        for k, (addr, orig, new, desc) in res.items():
            print(f'    "{k}": (0x{addr:08X}, b"\\xff"*{len(new)}, bytes.fromhex("{new.hex()}"),\n             "{desc}"),')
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
    print(selftest_static(code, sym))
    print(selftest_emu(code, sym))
    print("Selbsttests 3.00.1 OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
