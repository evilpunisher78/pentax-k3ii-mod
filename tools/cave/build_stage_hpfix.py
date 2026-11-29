#!/usr/bin/env python3
"""
build_stage_hpfix.py — Stufe 2.50 "hpfix": 2.46 mit HPDC3 statt HPDC2 (korrigierter Halbdruck-Poll). Notiz: notes/stage_hpfix.md.

  HPDC3  C-Blob 0x02AA2000 (tools/hp/hp_hooks.c mit -DHP_FIX, Linkerskript hp_poll.ld), ersetzt HPDC2 im selben Slot. Die
         Sprungtabelle +0/+4/+8/+0xc bleibt, die Hook-Worte HDG2/HUP/HOP und der Schalter-Hook GHTK sind unveraendert.
         Neu: die op-Huelle ruft VOR dem Senden hp_op_pre(this). Fuehrt FUN_02316a4c gerade op4 aus (0x10f == 4, f0 == 4), in
         MF und mit S1 gehalten (isOn) bzw. vor < 300 ms gehalten gesehen (Poll / Down-Hook Taste 0), setzt sie den Merker
         HP_PA_FLAG. Der Poll schliesst damit auch nach kurzem Tipp oder nach CAVE10 (H-READY), wenn das Up verloren ging.
         hp_op_pre liefert ausserdem 0x10f/f0 vor dem Senden an hp_op_c (op-Zaehlung). Der Poll erkennt ueber einen
         Generationszaehler, wenn der op-Hook den Merker nach seinem Schnappschuss gesetzt hat, und ueberschreibt ihn dann
         nicht. Platz: die Analyse "S1 gehalten, f0==1" der Stufe 1.76 (Ereignis 'S', HP_PL_RUN..STOBS) entfaellt.

  PYTHONPATH=build/pytools:build/pylib python3 tools/cave/build_stage_hpfix.py [--quick|--entries|--check|--diff]
Image 250 = Stufe 246 mit HPDC3 statt HPDC2, Version 2.50 (kein Rollback-Image, Rueckweg = Original 1.12).
"""
import argparse, hashlib, random, re, struct, sys, tempfile, time
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT / "tools/cave"))
sys.path.insert(0, str(ROOT / "tools"))
import build_stage_hpdiag as H                  # noqa: E402  (Stufe 1.76: Bau-Helfer, Audit, Referenz-Speicher)
import build_stage_hppoll as P                  # noqa: E402  (Stufe 1.80: Emulator, Szenario-Welt, fw_facts)

RH, e2, s14, F = H.RH, H.e2, H.s14, H.F
ROM_BASE, M32 = 0x02000000, 0xFFFFFFFF
HP_DIR = H.HP_DIR
BASE_TAG = "s246"
ADDR, SLOT = H.HPDC_ADDR, H.HPDC_SLOT
FW_P = P.FW_P
SP0, HLAY, HOOK_AT = P.SP0, P.HLAY, P.HOOK_AT
OP_FRAME = 40                                   # Stack der op-Huelle am Aufruf von FUN_026df03c (Hook-sp - 40)
WIN = RH.HP_FX_WIN_MS
FX = RH
VERSIONS = {250: "2.46 + korrigierter Halbdruck-Poll (HPDC3 statt HPDC2: Merker im op-Hook, op-Zaehlung vor dem Senden)"}
DESC_HPDC3 = ("C-Blob 2.50 (zig, tools/hp/hp_hooks.c -DHP_FIX, hp_poll.ld): wie HPDC2, dazu ruft die op-Huelle VOR dem Senden "
              "hp_op_pre: bei op4 (0x10f == 4, f0 == 4) in MF mit S1 gehalten oder vor < 300 ms gehalten gesehen wird der Merker "
              "'S1-Lupe' gesetzt (Poll schliesst nach verlorenem Up auch nach kurzem Tipp/CAVE10); 0x10f/f0 vor dem Senden fuer die "
              "op-Zaehlung; Layout 3 (+0x2F0..0x2FF); ohne Analyse 'S1 gehalten, f0==1' (Platz); Sprungtabelle 0x02AA2000 "
              "unveraendert; ersetzt HPDC2")


# ===========================================================================
# Bau
# ===========================================================================
def build_hooks(defines=("-DHP_FIX=1",)):
    v = e2.zig("version", capture=True).stdout.strip()
    assert v == F.ZIG_VERSION, f"zig {v} != {F.ZIG_VERSION}"
    elf = Path(tempfile.mkdtemp()) / "hpdc3.elf"
    e2.zig("cc", *e2.CFLAGS, *defines, "-I", str(HP_DIR), str(HP_DIR / "hp_hooks.c"), "-o", str(elf), "-T",
           str(HP_DIR / "hp_poll.ld"), "-Wl,--gc-sections", "-Wl,--entry=hpd_entry", capture=True)
    code, sym = H._text(elf.read_bytes(), ADDR)
    assert sym["hpd_entry"] == ADDR and len(code) <= SLOT
    return code, sym


VENEER_OP = """
op:
    push  {{r0, r1, r2, r3, r4, r5, r6, r7, r8, lr}}
    mrs   r7, apsr
    ldrb  r5, [r0, #8]
    mov   r0, r4
    bl    {c_pre}
    mov   r6, r0
    msr   apsr_nzcvq, r7
    ldm   sp, {{r0, r1, r2, r3}}
    bl    {df03c}
    mov   r8, r0
    mov   r1, r0
    mov   r0, r4
    mov   r2, r5
    mov   r3, r6
    bl    {c_op}
    mov   r0, r8
    add   sp, sp, #16
    pop   {{r4, r5, r6, r7, r8, pc}}
"""


def veneer_src():
    s = P.veneer_src()
    return s[:s.index("op:")] + VENEER_OP.strip("\n") + "\n"


def check_veneer(code, sym):
    """Sprungtabelle + Huellen bytegenau gegen die Quelle (keystone); Down/Up/Periodik-Huelle wortgleich zu HPDC2 bis auf
    die bl-Felder. Rueckgabe: Ende der Huellen."""
    end = min(sym[n] for n in ("hp_down_c", "hp_up_c", "hp_tick_c", "hp_op_c", "hp_get", "hp_tick_post", "hp_op_pre"))
    src = veneer_src().format(down="down", up="up", tick="tick", op="op", c_down=f"{sym['hp_down_c']:#x}",
                              c_up=f"{sym['hp_up_c']:#x}", c_tick=f"{sym['hp_tick_c']:#x}", c_op=f"{sym['hp_op_c']:#x}",
                              c_post=f"{sym['hp_tick_post']:#x}", c_pre=f"{sym['hp_op_pre']:#x}", fwop=f"{FW_P['op']:#x}",
                              caved=f"{FW_P['caved']:#x}", da5e4=f"{FW_P['da5e4']:#x}", df03c=f"{FW_P['df03c']:#x}")
    exp = s14.asm(src, ADDR)
    assert len(exp) == end - ADDR, (len(exp), end - ADDR)
    assert code[:len(exp)] == exp, "Huellen != Quelle"
    for k, nm in enumerate(("hpd_v_down", "hpd_v_up", "hpd_v_tick", "hpd_v_op")):
        assert s14.branch_target(code[4 * k:4 * k + 4], ADDR + 4 * k)[0] == sym[nm]
    from apply_patch import PATCHES
    old = PATCHES["HPDC2"][2]
    for k in range((sym["hpd_v_op"] - ADDR) // 4):                    # Tabelle + Down/Up/Periodik
        wo, wn = struct.unpack_from("<I", old, 4 * k)[0], struct.unpack_from("<I", code, 4 * k)[0]
        is_b = (wo & 0x0E000000) == 0x0A000000
        assert wo == wn or (is_b and (wn & 0xFF000000) == (wo & 0xFF000000)), f"Huelle Wort {k}: {wo:#x} / {wn:#x}"
    return end


def audit_calls(code, sym, vend):
    """fw_op genau einmal (Periodik-Huelle), fw_f71b4 genau einmal (Poll-Routine), fw_df03c genau einmal (op-Huelle),
    hp_op_pre genau einmal (op-Huelle, vor fw_df03c)."""
    from capstone import Cs, CS_ARCH_ARM, CS_MODE_ARM
    md = Cs(CS_ARCH_ARM, CS_MODE_ARM)
    want = {FW_P["op"]: [], FW_P["f71b4"]: [], FW_P["df03c"]: [], sym["hp_op_pre"]: []}
    for i in md.disasm(code, ADDR):
        if i.mnemonic.startswith("b") and i.op_str.startswith("#"):
            t = int(i.op_str[1:], 16)
            if t in want:
                want[t].append((i.address, i.mnemonic))
    vt, vo = sym["hpd_v_tick"], sym["hpd_v_op"]
    (a_op, m_op), = want[FW_P["op"]]
    assert m_op == "bl" and vt <= a_op < vo, f"fw_op {want[FW_P['op']]}"
    (a_f7, _), = want[FW_P["f71b4"]]
    assert a_f7 >= vend and max(v for k, v in sym.items() if k.startswith("hp_") and v <= a_f7) in (sym["hp_poll_act"],)
    (a_df, m_df), = want[FW_P["df03c"]]
    (a_pre, m_pre), = want[sym["hp_op_pre"]]
    assert m_df == m_pre == "bl" and vo <= a_pre < a_df < vend, (hex(a_pre), hex(a_df))
    return dict(op=a_op, df=a_df, pre=a_pre)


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


def build():
    fw_facts()
    code, sym = build_hooks()
    vend = check_veneer(code, sym)
    info = H.audit(code, ADDR, sym["__hpd_code_end"], FW_P.values(), veneer_end=vend, name="HPDC3")
    assert sym["__hpd_code_end"] - ADDR == len(code), "HPDC3: Daten hinter dem Code"
    info["calls"] = audit_calls(code, sym, vend)
    info["sym"], info["vend"] = sym, vend
    return {"HPDC3": (ADDR, code, DESC_HPDC3)}, info


# ===========================================================================
# Firmware-Fakten (opcode-genau; Original und Basis s246)
# ===========================================================================
LV_CODE = (0x02309000, 0x02325000)               # Methoden der LV-Screen-Klasse (FUN_0230a324 .. FUN_023243b4)
CALLERS_ORG = {0x02316F98: 3, 0x023172B8: 3, 0x02317540: 3, 0x02317F8C: 3, 0x023183C0: 3, 0x02318E0C: 3, 0x02319020: 3,
               0x02319160: 3, 0x0231943C: "0x10f", 0x023243AC: "r6"}


def _calls_to(img, tgt, lo, hi):
    hits = []
    for a in range(lo, hi, 4):
        w, = struct.unpack_from("<I", img, a - ROM_BASE)
        if (w & 0x0E000000) == 0x0A000000 and (w >> 28) != 0xF:
            off = w & 0xFFFFFF
            off -= (off & 0x800000) << 1
            if a + 8 + (off << 2) == tgt:
                hits.append((a, "bl" if w & 0x01000000 else "b"))
    return hits


def fw_facts():
    from apply_patch import PATCHES
    import c5_gates
    org = (ROOT / "build/fwdc230b_dec.bin").read_bytes()
    b = (ROOT / f"build/fwdc230b_dec_{BASE_TAG}.bin").read_bytes()
    assert len(org) == len(b) == 0x100F000
    o = lambda a, n=4: org[a - ROM_BASE:a - ROM_BASE + n]
    s = lambda a, n=4: b[a - ROM_BASE:a - ROM_BASE + n]
    bl = H.bl
    # ---- Stufe 1.80 (Original + s76): FUN_02316a4c, Up-Handler, CAVE10, Praezedenz, Task-Belege, Purge der Tasten
    P.fw_facts()
    # ---- Basis s246: HPDC2 im Slot, Rest frei; Hook-Worte HDG2/HUP/HOP direkt, Periodik ueber den Schalter-Stub GHTK
    blob = PATCHES["HPDC2"][2]
    assert s(ADDR, len(blob)) == blob and s(ADDR + len(blob), SLOT - len(blob)) == b"\xff" * (SLOT - len(blob)), "Slot s246"
    for nm, k in (("HDG2", 0), ("HUP", 4), ("HOP", 12)):
        a = PATCHES[nm][0]
        assert s(a) == bl(a, ADDR + k) == PATCHES[nm][2], nm
    assert s(0x02318588) == PATCHES["GHTK"][2] != PATCHES["HTK"][2]
    g, = [x for x in c5_gates.GATES if x[0] == "GHTK"]
    assert g[1:5] == (0x02318588, "bl", ADDR + 8, 0x026DA5E4), g
    # ---- FUN_02316a4c: r4 = this ab 0x02316A50 bis zum Hook unveraendert; fw_is_af wird VOR der op-Tabelle immer gerufen
    from capstone import Cs, CS_ARCH_ARM, CS_MODE_ARM
    md = Cs(CS_ARCH_ARM, CS_MODE_ARM)
    assert o(0x02316A50).hex() == "0040a0e1"                                    # mov r4, r0
    for i in md.disasm(o(0x02316A54, 0x02316E44 - 0x02316A54), 0x02316A54):
        ops = i.op_str.split(",")
        writes_r4 = ops[0].strip() == "r4" and not i.mnemonic.startswith(("cmp", "tst", "str", "teq", "cmn"))
        assert not writes_r4 and not (i.mnemonic.startswith(("pop", "ldm")) and "r4" in i.op_str), f"r4 bei {i.address:#x}"
    for i in md.disasm(o(0x02316AB0, 0x02316B48 - 0x02316AB0), 0x02316AB0):    # gerade Strecke bis zum is_af-Aufruf
        assert i.mnemonic in ("ldr", "add", "mov", "blx", "bl", "uxth", "ldrh", "str", "cmp", "moveq", "movne") and \
            not i.op_str.startswith("pc"), f"Verzweigung {i.address:#x} {i.mnemonic}"
    assert o(0x02316B30, 12).hex() == "0400a0e1" + bl(0x02316B34, 0x026DA5E4).hex() + bl(0x02316B38, 0x026F6F1C).hex()
    assert o(0x02316A68, 4)[3] == 0x0A and s14.branch_target(o(0x02316A68), 0x02316A68)[0] == 0x02316AB0
    assert s14.branch_target(o(0x02316A7C), 0x02316A7C)[0] == 0x02316AB0
    # Reihenfolge der Schreibzugriffe bei op4: 0x110 (0x02316C8C) -> f0 = 4 (0x02316D38) -> 0x10f = op (0x02316DF8) -> HOP
    assert o(0x02316C8C).hex() == "b0b1cae1" and o(0x02316D34, 8).hex() == "0400a0e3f000c4e5"
    assert o(0x02316DF0, 12).hex() == "040d9de5" + "04808de2" + "0f01c4e5"
    assert o(0x02316E44) == bl(0x02316E44, 0x026DF03C)
    for i in md.disasm(o(0x02316DFC, 0x02316E44 - 0x02316DFC), 0x02316DFC):    # danach kein Schreiben von f0/0x10f mehr
        assert not (i.mnemonic.startswith("str") and re.search(r"\[r4, #0x(f0|10f)\]", i.op_str)), hex(i.address)
    # f0 nach op4 nur dann 4, wenn die Stufe (0x110) != 0: f0==4 & 0x110==0 -> f0 = 0; f0!=4 & 0x110==0 -> f0 bleibt
    assert o(0x02316D28, 12).hex() == "000050e3f050c415" + "2800000a" and s14.branch_target(o(0x02316D30), 0x02316D30)[0] == 0x02316DD8
    assert o(0x02316DCC, 12).hex() == "000050e3f050c405" + "d6ffff1a" and s14.branch_target(o(0x02316DD4), 0x02316DD4)[0] == 0x02316D34
    # ---- Aufrufer von FUN_02316a4c: im Original genau 10, alle in Methoden der LV-Screen-Klasse; ops: 8x op3 (mov r1,#3),
    #      0x0231943C = letzte op mit Stufe 0 (op4 ergibt dort nie f0 == 4), 0x023243AC = Tasten-Handler (r6)
    hits = _calls_to(org, 0x02316A4C, ROM_BASE, ROM_BASE + 0x1000000)
    assert sorted(a for a, _ in hits) == sorted(CALLERS_ORG) and all(m == "bl" for _, m in hits), hits
    for a, op in CALLERS_ORG.items():
        assert LV_CODE[0] <= a < LV_CODE[1]
        if op == 3:
            assert o(a - 8, 8).hex() == "0310a0e30400a0e1" and o(a - 12).hex() == "0020a0e3", hex(a)
    assert o(0x02319430, 8).hex() == "0f11d4e50020a0e3"
    assert o(0x023243A0, 12).hex() == "0a20a0e10610a0e10400a0e1"
    #      Basis s246: zusaetzlich GHS3C (Up-Handler, op3: 0x023244A4 b, davor mov r1,#3) und die eigenen Caves CAVE2 (op3),
    #      CAVE10/CAVE10B (H-READY, Steuer-Task, op4 bei S1) und die Poll-Huelle von HPDC2 (wird durch HPDC3 ersetzt)
    fw = _calls_to(b, 0x02316A4C, ROM_BASE, 0x02AA0000)
    assert fw == sorted(hits + [(0x023244A4, "b")]) and s(0x02324498, 8).hex() == "0310a0e30020a0e3", fw
    extra = sorted(_calls_to(b, 0x02316A4C, 0x02AA0000, 0x02B50000))
    assert extra == [(0x02AA0040, "b"), (0x02AA1510, "bl"), (0x02AA1740, "bl"), (ADDR + 0x70, "bl")], extra
    assert s(0x02AA1738, 4).hex() == "0410a0e3" and s(0x02AA1508, 4).hex() == "0410a0e3"          # CAVE10/CAVE10B: op4
    # isOn(S1/S2) ruft die Firmware selbst in beiden Tasks: Steuer-Task (FUN_02316eac, Periodik-Praezedenz) und Tasten-Handler
    assert o(0x02316EE8, 8).hex() == "0010a0e30100a0e3" and o(0x02316EF0) == bl(0x02316EF0, 0x026FF660)
    assert o(0x026FF660, 8).hex() == "00c0a0e1cc049fe5"                         # isOn: Tabellen-Dispatch ohne Sperre
    return dict(extra=extra)


# ===========================================================================
# Emulator: Image s246 mit HPDC3 im Slot. Der Schalter-Stub GHTK wird im Emulator durch den direkten Hook ersetzt (der
# Stub selbst ist Teil von C5G und dort getestet). otm/malloc/MF/f3ba8/isOn/df03c/FUN_026f71b4/FUN_02316a4c sind Modelle.
# ===========================================================================
class FEmu(P.PEmu):
    def __init__(self, hcode, lay, base=BASE_TAG):
        from unicorn import Uc, UC_ARCH_ARM, UC_MODE_ARM, UC_PROT_READ, UC_PROT_EXEC, UC_PROT_ALL
        from apply_patch import PATCHES
        rom = bytearray((ROOT / f"build/fwdc230b_dec_{base}.bin").read_bytes()[:0x1000000])
        put = lambda a, b: rom.__setitem__(slice(a - ROM_BASE, a - ROM_BASE + len(b)), b)
        put(ADDR, b"\xff" * SLOT)
        put(ADDR, hcode)
        if base == BASE_TAG:
            assert rom[0x02318588 - ROM_BASE:0x0231858C - ROM_BASE] == PATCHES["GHTK"][2]
            put(0x02318588, H.bl(0x02318588, ADDR + 8))
        for nm, (addr, _o, _b, tgt, _d) in H.HOOKS.items():
            assert rom[addr - ROM_BASE:addr - ROM_BASE + 4] == H.bl(addr, tgt), nm
        for k in P.STUBS:
            put(FW_P[k], bytes.fromhex("1eff2fe1"))
        self.uc = uc = Uc(UC_ARCH_ARM, UC_MODE_ARM)
        uc.mem_map(ROM_BASE, 0x1000000, UC_PROT_READ | UC_PROT_EXEC)
        uc.mem_write(ROM_BASE, bytes(rom))
        uc.mem_map(0x40000000, 0x00600000, UC_PROT_ALL)
        uc.mem_map(e2.STK_LO, 0x110000, UC_PROT_ALL)
        for b0, sz in lay["maps"]:
            uc.mem_map(b0, sz, UC_PROT_ALL)

    def run(self, m, kind, env, regs, flags, opx=None, cbs=None):
        """Wie P.PEmu.run; zusaetzlich: Flags am Eintritt in FUN_026df03c (out['df_flags']) und Rueckrufe cbs {Adresse:
        fn(uc)} an Firmware-Stubs (simuliert, was eine andere Task waehrend eines blockierenden Aufrufs tut)."""
        from unicorn import UC_HOOK_CODE
        from unicorn.arm_const import UC_ARM_REG_CPSR
        cap, hs = {}, []

        def at_df(u, a, sz, d):
            cap["df_flags"] = u.reg_read(UC_ARM_REG_CPSR) >> 28
        hs.append(self.uc.hook_add(UC_HOOK_CODE, at_df, begin=FW_P["df03c"], end=FW_P["df03c"]))
        for a, fn in (cbs or {}).items():
            hs.append(self.uc.hook_add(UC_HOOK_CODE, lambda u, aa, sz, d, fn=fn: fn(u), begin=a, end=a))
        try:
            out = super().run(m, kind, env, regs, flags, opx)
        finally:
            for h in hs:
                self.uc.hook_del(h)
        out["df_flags"] = cap.get("df_flags")
        return out


def check_op(out, regs, flags, rc, ctx):
    """Vertrag der Hook-Stelle HOP (0x02316E44): FUN_026df03c bekommt r0-r3 und die Flags wie am Hook, sp = Hook-sp - 40
    (8-Byte-ausgerichtet); zurueck: r0 = Rueckgabe, r4-r11 und sp unveraendert, weiter bei 0x02316E48."""
    assert not out["errs"] and out["pc"] == HOOK_AT["O"] + 4 and out["sp"] == SP0, (ctx, out["errs"], hex(out["pc"]))
    r, sp = out["df"]
    assert list(r) == list(regs[:4]), f"{ctx}: r0-r3 am FUN_026df03c {[hex(x) for x in r]} != {[hex(x) for x in regs[:4]]}"
    assert sp == SP0 - OP_FRAME and sp % 8 == 0, f"{ctx}: sp am FUN_026df03c {SP0 - sp}"
    assert out["df_flags"] == flags, f"{ctx}: Flags am FUN_026df03c {out['df_flags']} != {flags}"
    assert out["regs"][0] == rc and out["regs"][4:12] == list(regs[4:12]), f"{ctx}: r0/r4-r11"
    assert out["op"] == [], f"{ctx}: FUN_02316a4c aus der op-Huelle"


# ===========================================================================
# Szenario-Welt: P.World mit dem 2.50-Emulator; Tasten-Handler und CAVE10 oeffnen/schliessen ueber ein Modell von
# FUN_02316a4c, das die Felder in der Firmware-Reihenfolge schreibt und dann die Huelle HOP ausfuehrt.
# ===========================================================================
class FWorld(P.World):
    def __init__(self, hcode, vt, lname="LOW", t0=100000):
        self.lay = lay = HLAY[lname]
        self.emu, self.vt = FEmu(hcode, lay), vt
        self.m = P.hmem(lay)
        self.L, self.TH, self.CT, self.CA, self.heap = lay["lvs"], lay["this"], lay["ctrl"], lay["cam"], lay["heap"]
        self.t = t0
        self.st = dict(f0=1, f3=1, b113=0, b168=0, c8=2, c13=0, c14=0, c11=0, c19=0)
        self.s1 = self.s2 = self.mf = self.f3ba8 = 0
        self.stufe, self.mode, self.malloc_ok, self.otm_ok = 4, "ok", True, True
        self.ops, self.pending, self.this, self.nreg = [], None, self.TH, 0
        self.fops, self.hops = [], []

    def hop(self, rc=1, cbs=None, ctx="HOP"):
        self.put()
        self.nreg += 1
        regs = [0x71710000 + 0x101 * k + self.nreg for k in range(13)]
        regs[0], regs[1], regs[4] = self.CT, e2.STK_LO + 0x800, self.this
        flags = self.nreg % 16
        out = self.emu.run(self.m, "O", self.env(), regs, flags, opx=(rc, None), cbs=cbs)
        check_op(out, regs, flags, rc, f"{ctx} t={self.t}")
        P.writes_ok(out, self.heap, self.L, "O", ctx)
        self.hops.append(out)
        return out

    def fop(self, op, arg=0, dt=0, cbs=None):
        """FUN_02316a4c(this, op, arg) einer anderen Stelle (Tasten-Handler, CAVE10, Kreuzwippe): 0x110 (nur op3/op4), f0,
        0x10f wie 0x02316C8C/0x02316D14..0x02316DF8, dann die Huelle HOP (hp_op_pre, Senden, hp_op_c)."""
        self.t += dt
        self._settle()
        m, TH = self.m, self.TH
        b110, f0 = m.r8(TH + 0x110), self.st["f0"]
        if op in (3, 4):
            assert arg < 5
            b110 = arg
        f0 = (4 if b110 else 0) if f0 == 4 else (4 if b110 else f0)
        m.wr(TH + 0x110, 1, b110)
        m.wr(TH + 0x10F, 1, op)
        self.st["f0"] = f0
        if op == 3 and f0 == 0:
            self.pending = (self.t + 250, 1)
        self.fops.append((self.t, op, arg))
        return self.hop(cbs=cbs, ctx=f"op{op}")

    def tick(self, dt, zoom_ms=250):
        r = super().tick(dt, zoom_ms)
        if r:                                  # der Poll ruft FUN_02316a4c: dort laeuft auch die Huelle HOP (Zaehlung)
            self.hop(ctx=f"Poll-op{r[0]}")
        return r

    def key(self, kind, dt=0, delivered_action=True, key=0):
        self.t += dt
        self._settle()
        self.put()
        regs = [0x61610000 + k for k in range(13)]
        if kind == "D":
            regs[4], regs[9] = self.this, key
        else:
            regs[0] = regs[4] = self.this
            regs[1] = key
        out = self.emu.run(self.m, kind, self.env(), regs, 0x9)
        assert not out["errs"] and out["pc"] == HOOK_AT[kind] + 4 and out["op"] == [], (kind, out["errs"])
        if key != 0 or not delivered_action:
            return None
        gates = self.st["f3"] == 0 or self.st["c14"] == 2 or self.st["c8"] == 4 or H.g_busy(dict(self.st))
        if gates or self.mf != 0:
            return None
        if kind == "D" and self.st["f0"] == 1 and not (1 <= self.st["c13"] <= 4) and not self.f3ba8 and \
                not (self.st["c14"] == 0xD or self.st["c11"]):
            return self.fop(4, self.stufe)                              # CAVE1: FUN_02316a4c(this, 4, Stufe)
        if kind == "U" and self.st["f0"] == 4:
            return self.fop(3, 0)                                       # HS3C/CAVE2: FUN_02316a4c(this, 3, 0)
        return None

    def op_ring(self):
        """letzter Eintrag im op-Ring: (b10f, f0, S1-Spalte = Merker-Art, aux)"""
        n = self.w(RH.HP_OP_SEQ)
        e = RH.HP_RING_OP + 32 * ((n - 1) % RH.HP_N_OP)
        d = self.m.reg[self.heap]
        return d[e + 8], d[e + 6], d[e + 21], struct.unpack_from("<I", d, e + 28)[0]


def flag(w):
    return w.w(RH.HP_PA_FLAG)


def selftest_scenarios(hcode, vt, hcode2, vt2):
    """Ausgeschriebene Erwartungen (keine Referenzimplementierung). hcode2/vt2 = HPDC2 (2.46) fuer die Gegenproben."""
    n = 0
    new = lambda **kw: FWorld(hcode, vt, **kw)
    old = lambda: P.World(hcode2, vt2)
    PA = RH

    # ---- 1. Kurzer Tipp, Up verloren: Poll sieht S1 einmal, Down kommt 5 ms spaeter und oeffnet, S1 nach 45 ms los, das Up
    #         geht verloren. Der Merker steht seit dem Oeffnen -> der 2. Poll nach dem Loslassen schliesst.
    w = new(); w.run(3, 92)
    w.s1 = 1
    assert w.tick(92) is None
    w.key("D", 5)
    assert w.st["f0"] == 4 and flag(w) == 1 and w.w(FX.HP_FX_SET) == 1 and w.w(FX.HP_FX_SETWIN) == 0
    assert w.op_ring()[:3] == (4, 4, 1)                          # op-Ring: 0x10f/f0 vor dem Senden, Merker-Art 1 (S1)
    w.t += 40; w.s1 = 0                                          # Up verloren
    assert w.run(10, 92) == [(2, 3, 0)] and flag(w) == 0 and w.st["f0"] == 1   # op3, Zoom-Antwort nach 250 ms -> f0 1
    assert w.run(10, 92) == [] and w.st["f0"] == 1
    #     Gegenprobe HPDC2 (2.46): der Merker wird nie gesetzt -> die Lupe bleibt offen
    w = old(); w.run(3, 92)
    w.s1 = 1
    w.tick(92); w.key("D", 5)
    w.t += 40; w.s1 = 0
    assert w.st["f0"] == 4 and w.run(30, 92) == [] and w.st["f0"] == 4 and w.w(PA.HP_PA_FLAG) == 0
    n += 1
    # 1b. Tipp ganz zwischen zwei Polls (kein Poll sieht S1): Down 10 ms nach dem Poll, S1 40 ms spaeter los
    w = new(); w.run(3, 92)
    w.s1 = 1; w.key("D", 10); w.t += 40; w.s1 = 0
    assert w.w(RH.HP_PL_RISE) == 0 and flag(w) == 1
    assert w.run(10, 92) == [(2, 3, 0)]
    n += 1
    # ---- 2. CAVE10 (H-READY) oeffnet in der Steuer-Task bei gehaltenem S1 (Down verloren), Steuer-Task steht ~300 ms
    #         (kein Poll), S1 dabei los, Up verloren -> Poll schliesst
    w = new(); w.run(3, 92)
    w.s1 = 1
    assert w.tick(92) is None
    w.fop(4, 4, dt=20)                                           # CAVE10: FUN_02316a4c(this, 4, Stufe) in der Steuer-Task
    assert flag(w) == 1 and w.op_ring()[2] == 1
    w.t += 150; w.s1 = 0
    assert w.tick(150) is None                                   # erster Poll nach dem Befehl: Folge "Schliessen" 1
    assert w.tick(92) == (3, 0) and w.st["f0"] == 0
    w = old(); w.run(3, 92)                                      # Gegenprobe HPDC2: bleibt offen
    w.s1 = 1; w.tick(92); w.t += 20; w.st["f0"] = 4; w.t += 150; w.s1 = 0
    assert w.run(30, 92) == [] and w.st["f0"] == 4
    n += 1
    # 2b. CAVE10 mit gehaltenem S1 und Poll sieht danach S1 noch: wie bisher, ein op3 nach dem Loslassen
    w = new(); w.s1 = 1; w.run(1, 92); w.fop(4, 4, dt=10); w.run(3, 92); w.s1 = 0
    assert w.run(10, 92) == [(2, 3, 0)] and w.w(FX.HP_FX_SET) == 1
    n += 1
    # ---- 3. Wettlauf: S1-Down am Handler (Hook setzt "zuletzt gehalten"), S1 geht los, bevor FUN_02316a4c f0 = 4 setzt
    #         (isOn schon 0) -> Fenster 300 ms: Merker gesetzt (Art 2), Poll schliesst
    w = new(); w.run(3, 92)
    w.s1 = 1
    w.key("D", 5, delivered_action=False)
    w.s1 = 0
    w.fop(4, 4, dt=30)
    assert flag(w) == 1 and w.w(FX.HP_FX_SETWIN) == 1 and w.op_ring()[2] == 2
    assert w.run(10, 92) == [(2, 3, 0)]
    n += 1
    # 3b. Fenstergrenze: zuletzt gehalten gesehen vom Poll; op4 299 ms danach -> gesetzt, 300 ms danach -> nicht
    for dt, exp in ((299, 1), (300, 0), (250, 1), (5000, 0)):
        w = new(); w.run(3, 92)
        w.s1 = 1; w.tick(92); t_seen = w.t; w.s1 = 0
        w.fop(4, 4, dt=dt)
        assert w.t - t_seen == dt and flag(w) == exp and w.op_ring()[2] == (2 if exp else 0), (dt, flag(w))
        got = w.run(10, 92)
        assert got == ([(2, 3, 0)] if exp else []) and w.st["f0"] == (1 if exp else 4), (dt, got)
    n += 4
    # 3c. Uhr faellt im op-Hook aus: nur isOn zaehlt (Fenster nicht pruefbar)
    w = new(); w.run(3, 92); w.s1 = 1; w.tick(92); w.s1 = 0; w.otm_ok = False
    w.fop(4, 4, dt=50)
    assert flag(w) == 0 and w.op_ring()[2] == 0
    n += 1
    # ---- 4. OK-Lupe ohne S1: nie geschlossen; OK-Lupe 400 ms nach S1 los: nie geschlossen; OK-Lupe 100 ms nach S1 los, der
    #         OK-Down geht durch den Down-Hook (Taste != 0) -> Fenster zu, nie geschlossen
    w = new(); w.run(3, 92)
    w.key("D", 5, key=0x15)
    w.fop(4, 4, dt=5)
    assert flag(w) == 0 and w.op_ring()[2] == 0 and w.run(60, 92) == [] and w.st["f0"] == 4
    w = new(); w.run(3, 92)
    w.s1 = 1; w.tick(92); w.key("D", 5); w.run(3, 92); w.s1 = 0; w.key("U", 30)          # normaler Druck, Up zugestellt
    assert w.st["f0"] == 0
    w.run(5, 92)                                                  # Zoom-Antwort -> f0 1; 400+ ms seit S1
    assert w.st["f0"] == 1
    w.fop(4, 4, dt=5)
    assert flag(w) == 0 and w.run(60, 92) == [] and w.st["f0"] == 4
    w = new(); w.run(3, 92)
    w.s1 = 1; w.tick(92); w.s1 = 0
    w.key("D", 60, key=0x15)                                      # OK 60 ms nach dem letzten Poll mit S1
    w.fop(4, 4, dt=40)                                           # 100 ms nach "zuletzt gehalten"
    assert flag(w) == 0 and w.w(FX.HP_FX_S1OK) == 0 and w.run(60, 92) == [] and w.st["f0"] == 4
    n += 3
    # ---- 5. AF: kein Merker, keine Poll-Aktion; isOn wird im op-Hook dann nicht gerufen
    for mfv in (1, 2, 0xFF):
        w = new(); w.mf = mfv; w.run(3, 92)
        w.s1 = 1; w.tick(92)
        out = w.fop(4, 4, dt=5)
        assert ("is_af", w.CA) in out["calls"] and ("ison", 0) not in out["calls"] and flag(w) == 0
        assert w.op_ring()[2] == 0xFF
        w.s1 = 0
        assert w.run(30, 92) == [] and w.st["f0"] == 4
    n += 1
    # ---- 6. Normaler Druck mit zugestelltem Up: genau ein op3 (vom Up-Handler), der Poll tut nichts
    w = new(); w.run(3, 92)
    w.s1 = 1; w.tick(92); w.key("D", 5)
    assert w.run(10, 92) == []
    w.s1 = 0; w.key("U", 30)
    assert w.run(20, 92) == [] and [o for o in w.fops if o[1] == 3] == [(w.fops[-1][0], 3, 0)] and w.ops == []
    assert flag(w) == 0 and w.st["f0"] == 1
    n += 1
    # 6b. Pumpen: 5 Druecke je 150 ms, alle Downs/Ups zugestellt -> keine Poll-Aktion, 5 op4 / 5 op3
    w = new(); w.run(3, 92)
    for _ in range(5):
        w.s1 = 1; w.key("D", 30); w.tick(60); w.s1 = 0; w.key("U", 60); w.run(4, 92)
    assert w.ops == [] and [o[1] for o in w.fops] == [4, 3] * 5
    n += 1
    # ---- 7. HOP aus anderen Aufrufern: op1/op2 (Zoomstufe), op6..13 (Kreuzwippe), op3, op4 mit Stufe 0 (FUN_02319274):
    #         Merker und Generationszaehler unveraendert, kein Getter
    for pre_flag in (0, 1):
        w = new(); w.s1 = 1; w.run(3, 92)
        w.fop(4, 4)                                              # Lupe offen (Merker 1)
        if not pre_flag:
            w.m.wr(w.heap + RH.HP_PA_FLAG, 4, 0)
        g0 = w.w(FX.HP_FX_SET)
        for op in (1, 2, 6, 7, 8, 9, 10, 11, 12, 13):
            out = w.fop(op)
            assert flag(w) == pre_flag and w.w(FX.HP_FX_SET) == g0 and not [c for c in out["calls"] if c != "otm"], (op, out["calls"])
            assert w.op_ring()[:3] == (op, 4, 0xFF)
        out = w.fop(4, 0)                                        # op4 mit Stufe 0: f0 -> 0, nie Merker
        assert w.st["f0"] == 0 and w.w(FX.HP_FX_SET) == g0 and not [c for c in out["calls"] if c != "otm"]
        w.st["f0"] = 4; w.m.wr(w.TH + 0x110, 1, 4)
        out = w.fop(3, 0)
        assert w.w(FX.HP_FX_SET) == g0 and not [c for c in out["calls"] if c != "otm"]
    n += 2
    # ---- 8. Generationszaehler: der op-Hook (andere Task) setzt den Merker, waehrend der Poll in einem Getter blockiert
    #         (Schnappschuss f0 == 1 veraltet). Ohne Erkennung wuerde der Poll den Merker mit 0 ueberschreiben.
    w = new(); w.run(3, 92)
    w.s1 = 1

    def ui_task_opens(u):
        u.mem_write(w.TH + 0xF0, b"\x04"); u.mem_write(w.TH + 0x10F, b"\x04")
        u.mem_write(w.heap + RH.HP_PA_FLAG, struct.pack("<I", 1))
        g = struct.unpack("<I", bytes(u.mem_read(w.heap + FX.HP_FX_SET, 4)))[0]
        u.mem_write(w.heap + FX.HP_FX_SET, struct.pack("<I", g + 1))
    w.t += 92; w.put()
    out = w.emu.run(w.m, "T", w.env(), [w.TH] * 13, 0, cbs={FW_P["is_af"]: ui_task_opens})
    assert not out["errs"] and out["op"] == [] and flag(w) == 1, flag(w)
    w.st["f0"] = 4; w.s1 = 0
    assert w.run(10, 92) == [(2, 3, 0)]
    #     Gegenprobe: derselbe Ablauf ohne Weiterzaehlen der Generation -> der Poll ueberschreibt den Merker mit 0
    w = new(); w.run(3, 92); w.s1 = 1

    def ui_task_opens_nogen(u):
        u.mem_write(w.TH + 0xF0, b"\x04"); u.mem_write(w.TH + 0x10F, b"\x04")
        u.mem_write(w.heap + RH.HP_PA_FLAG, struct.pack("<I", 1))
    w.t += 92; w.put()
    out = w.emu.run(w.m, "T", w.env(), [w.TH] * 13, 0, cbs={FW_P["is_af"]: ui_task_opens_nogen})
    assert not out["errs"] and flag(w) == 0
    n += 1
    return n


def selftest_hop_random(hcode, n, seed):
    """Zufall an der Hook-Stelle HOP: Register/Flags/Stack-Vertrag, Merker nach ausgeschriebener Regel, Diagnose zaehlt die op
    aus dem Zustand VOR dem Senden, auch wenn eine andere Task 0x10f/f0 waehrend des Sendens aendert (HPDC2 zaehlt dann falsch)."""
    rnd = random.Random(seed)
    tot, depth = Counter(), 0
    for lname, lay in HLAY.items():
        emu = FEmu(hcode, lay)
        L, TH, CT, CA, heap = lay["lvs"], lay["this"], lay["ctrl"], lay["cam"], lay["heap"]
        for i in range(n // len(HLAY)):
            m = P.hmem(lay)
            b10f = rnd.choice((4, 4, 4, 3, 1, 2, 6, 13, 0))
            f0 = rnd.choice((4, 4, 4, 1, 0))
            mf, s1 = rnd.choice((0, 0, 0, 1, 0xFF)), rnd.choice((0, 0, 1))
            now = rnd.choice((0, 1000, 0xFFFFFF00, rnd.getrandbits(32)))
            s1ok, age = rnd.choice((0, 1, 1)), rnd.choice((0, 1, 150, 299, 300, 301, 5000, rnd.getrandbits(32)))
            otm_ok, rc, flag0 = rnd.random() < 0.9, rnd.choice((0, 1, 0x55)), rnd.choice((0, 1))
            blk = rnd.random() < 0.9
            m.wr(TH + 0x10F, 1, b10f); m.wr(TH + 0xF0, 1, f0); m.wr(TH + 0xF3, 1, 1)
            m.wr(CT + 8, 1, rnd.choice((2, 0, 4)))
            if rnd.random() < 0.05:
                m.wr(TH + 0xB4, 4, rnd.choice((0, 2, CA + 2)))                    # cam ungueltig
            if blk:                                                              # gueltiger Layout-3-Block anlegen
                env0 = P.Env(now=now, malloc=heap)
                e0 = emu.run(m, "T", env0, [TH] * 13, 0)
                assert not e0["errs"]
                m.wr(heap + RH.HP_PA_FLAG, 4, flag0)
                m.wr(heap + FX.HP_FX_S1OK, 4, s1ok); m.wr(heap + FX.HP_FX_S1T, 4, (now - age) & M32)
                m.wr(heap + FX.HP_FX_SET, 4, rnd.getrandbits(32))
                m.wr(TH + 0x10F, 1, b10f); m.wr(TH + 0xF0, 1, f0)
            other = rnd.random() < 0.3                                          # andere Task schreibt waehrend des Sendens
            nb10f, nf0 = rnd.choice((3, 4, 1)), rnd.choice((0, 4, 1))

            def during(u):
                if other:
                    u.mem_write(TH + 0x10F, bytes([nb10f])); u.mem_write(TH + 0xF0, bytes([nf0]))
            regs = [rnd.getrandbits(32) for _ in range(13)]
            regs[0], regs[4] = CT, TH
            flags = rnd.getrandbits(4)
            env = P.Env(now=now, otm_ok=otm_ok, malloc=heap, mf=mf, s1=s1)
            seq0, set0, win0 = (m.r32(heap + RH.HP_OP_SEQ), m.r32(heap + FX.HP_FX_SET), m.r32(heap + FX.HP_FX_SETWIN)) \
                if blk else (0, 0, 0)
            ops0 = [m.r32(heap + RH.HP_OP_ALL + 4 * k) for k in range(16)] if blk else None
            out = emu.run(m, "O", env, regs, flags, opx=(rc, None), cbs={FW_P["df03c"]: during})
            ctx = f"HOP {lname} #{i}"
            check_op(out, regs, flags, rc, ctx)
            depth = max(depth, P.writes_ok(out, heap, L, "O", ctx))
            # ---- Erwartung (ausgeschrieben)
            cam_ok = m.r32(TH + 0xB4) == CA
            evald = blk and b10f == 4 and f0 == 4 and cam_ok
            kind = 0xFF
            if evald and mf == 0:
                kind = 1 if s1 else (2 if s1ok == 1 and otm_ok and age < WIN else 0)
            calls = [c for c in out["calls"] if c != "otm"]
            assert calls == ([("is_af", CA)] if evald else []) + ([("ison", 0)] if evald and mf == 0 else []), (ctx, calls)
            if blk:
                assert m.r32(heap + RH.HP_PA_FLAG) == (1 if kind in (1, 2) else flag0), ctx
                assert m.r32(heap + FX.HP_FX_SET) == (set0 + (kind in (1, 2))) & M32, ctx
                assert m.r32(heap + FX.HP_FX_SETWIN) == min(M32, win0 + (kind == 2)), ctx
                assert m.r32(heap + RH.HP_OP_SEQ) == seq0 + 1
                ops1 = [m.r32(heap + RH.HP_OP_ALL + 4 * k) for k in range(16)]
                assert [b - a for a, b in zip(ops0, ops1)] == [int(k == (b10f & 15)) for k in range(16)], (ctx, b10f)
                e = heap + RH.HP_RING_OP + 32 * (seq0 % RH.HP_N_OP)
                assert (m.r8(e + 8), m.r8(e + 6), m.r8(e + 21)) == (b10f, f0, kind), ctx
                assert m.r32(e + 28) & 0xFF == b10f and (m.r32(e + 28) >> 16) & 1 == (rc != 0)
                tot["kind%d" % kind] += 1
                tot["other"] += other
                if other and nb10f != b10f:                                       # HPDC2 zaehlt in diesem Fall falsch
                    tot["miscount_old"] += 1
            else:
                assert all(not (heap <= a < heap + RH.HP_SIZE) for a, _ in out["writes"]), ctx
                tot["noblk"] += 1
    return tot, depth


def selftest_old_miscount(hcode2):
    """Gegenprobe HPDC2 (2.46): aendert eine andere Task 0x10f waehrend des Sendens, zaehlt hp_op_c die falsche op."""
    lay = HLAY["LOW"]
    emu = P.PEmu(hcode2, lay)
    m = P.hmem(lay)
    TH, CT, heap = lay["this"], lay["ctrl"], lay["heap"]
    emu.run(m, "T", P.Env(now=100, malloc=heap), [TH] * 13, 0)
    m.wr(TH + 0x10F, 1, 4); m.wr(TH + 0xF0, 1, 4)
    from unicorn import UC_HOOK_CODE
    h = emu.uc.hook_add(UC_HOOK_CODE, lambda u, a, s, d: u.mem_write(TH + 0x10F, b"\x03"), begin=FW_P["df03c"],
                        end=FW_P["df03c"])
    try:
        emu.run(m, "O", P.Env(now=200, malloc=heap), [CT] + [0] * 3 + [TH] + [0] * 8, 0, opx=(1, None))
    finally:
        emu.uc.hook_del(h)
    a3, a4 = m.r32(heap + RH.HP_OP_ALL + 12), m.r32(heap + RH.HP_OP_ALL + 16)
    assert (a3, a4) == (1, 0), (a3, a4)
    return "HPDC2 zaehlt op4 als op3, wenn 0x10f waehrend des Sendens wechselt (Befund 1.88 HPDG0004 nachgestellt)"


def selftest_poll_unchanged(hcode, hcode2, n, seed):
    """Differenz HPDC2 (s76) gegen HPDC3 (s246) auf identischen Zufallsfolgen OHNE op4-Merkerfall im op-Hook: dieselben
    Poll-Aufrufe FUN_02316a4c(this, op, Stufe) und dieselben Poll-Felder +0x2A0..0x2EF nach jedem Ereignis."""
    rnd = random.Random(seed)
    tot = Counter()
    PAOFF = range(RH.HP_PA_OPEN, RH.HP_PA_LASTOP + 4, 4)
    for lname, lay in HLAY.items():
        e3, e2_ = FEmu(hcode, lay), P.PEmu(hcode2, lay)
        TH, CT, heap = lay["this"], lay["ctrl"], lay["heap"]
        m3, m2 = P.hmem(lay), P.hmem(lay)
        W = dict(f0=1, f3=1, b10f=0, b113=0, b168=0, c8=2, c13=0, c14=0, c11=0, c19=0, mf=0, f3ba8=0, s1=0, s2=0)
        now = rnd.choice((0, 0xFFFFF000))
        for i in range(n // len(HLAY)):
            if rnd.random() < 0.08: W["s1"] = rnd.choice((0, 1))
            if rnd.random() < 0.04: W["f0"] = rnd.choice((1, 1, 4, 0))
            if rnd.random() < 0.01: W["mf"] = rnd.choice((0, 1))
            elif rnd.random() < 0.2: W["mf"] = 0
            if rnd.random() < 0.02: W["s2"] = 1
            elif rnd.random() < 0.3: W["s2"] = 0
            if rnd.random() < 0.03:
                k = rnd.choice(sorted(set(P.GATE_VALS) & set(W)))
                W[k] = rnd.choice(P.GATE_VALS[k])
            elif rnd.random() < 0.25:
                for k in set(P.GATE_VALS) & set(W):
                    W[k] = P.GATE_VALS[k][0]
            kind = rnd.choice("TTTTTTTTTDUO")
            b10f = rnd.choice((3, 1, 6, 0)) if kind == "O" else W["b10f"]
            if kind == "O" and rnd.random() < 0.3:
                b10f = 4                                          # op4, aber f0 != 4 (sonst waere es der Merkerfall)
                W["f0"] = rnd.choice((1, 0))
            now = (now + rnd.choice((1, 30, 60, 92, 92, 120, 400))) & M32
            env = P.Env(now=now, malloc=heap, mf=W["mf"], f3ba8=W["f3ba8"], s1=W["s1"], s2=W["s2"], stufe=4)
            outs = []
            for emu, m in ((e3, m3), (e2_, m2)):
                for off, k in ((0xF0, "f0"), (0xF3, "f3"), (0x113, "b113"), (0x168, "b168")):
                    m.wr(TH + off, 1, W[k])
                m.wr(TH + 0x10F, 1, b10f)
                m.wr(CT + 8, 1, W["c8"]); m.wr(CT + 0x13, 1, W["c13"]); m.wr(CT + 0x14, 4, W["c14"])
                m.wr(CT + 0x11, 1, W["c11"]); m.wr(CT + 0x19, 1, W["c19"])
                regs = [TH] * 13
                if kind == "D":
                    regs[9] = 0
                elif kind == "U":
                    regs[1] = 0
                elif kind == "O":
                    regs[0] = CT
                o = emu.run(m, kind, env, regs, 0, opx=(1, None))
                assert not o["errs"], (lname, i, kind, o["errs"])
                outs.append(o)
            assert [x[:3] for x in outs[0]["op"]] == [x[:3] for x in outs[1]["op"]], (lname, i, outs[0]["op"], outs[1]["op"])
            pa3 = [m3.r32(heap + a) for a in PAOFF]
            pa2 = [m2.r32(heap + a) for a in PAOFF]
            assert pa3 == pa2, (lname, i, kind, [(hex(a), x, y) for a, x, y in zip(PAOFF, pa3, pa2) if x != y])
            W["f0"] = m3.r8(TH + 0xF0)
            W["b10f"] = m3.r8(TH + 0x10F)
            tot[kind] += 1
            if outs[0]["op"]:
                tot["op%d" % outs[0]["op"][0][1]] += 1
    return tot


# ===========================================================================
# Nachspielen der Body-Dateien (1.76 Layout 1 und 1.88 Layout 2) mit HPDC3
# ===========================================================================
def replay(path, hcode, vt, verbose=False):
    h = RH.Hpdg(Path(path).read_bytes())
    assert not h.err and h.layout in (1, 2), h.err
    if h.blk != "OK":
        return None, h
    ev = h.merged()
    rel = lambda e: -((h.t - e["t"]) & M32)
    pol = [e for e in ev if e["ring"] == "P"]
    presses, cur = [], None
    for e in pol:
        if e["kind"] == "P":
            cur = dict(t_on=rel(e), f0=e["f0"], e=e)
        elif e["kind"] == "p" and cur:
            cur["t_off"] = rel(e)
            presses.append(cur)
            cur = None
    dn = [rel(e) for e in ev if e["kind"] == "D"]
    up = [rel(e) for e in ev if e["kind"] == "U"]
    period = max(20, round(h.w(RH.HP_TK_DTSUM) / max(1, h.w(RH.HP_TK_DTN))))
    res = dict(presses=len(presses), skipped=0, nodown=0, nodown_opened=0, delivered=0, delivered_dbl=0, up_lost=0,
               up_lost_closed=0, period=period, short=0)
    B = 1000000
    for p in presses:
        d = [t for t in dn if p["t_on"] - 60 <= t < p["t_off"]]
        u = [t for t in up if p["t_off"] - 120 <= t <= p["t_off"] + 300]
        if p["f0"] != 1 or p["e"]["gate"] != "a":
            res["skipped"] += 1
            continue
        tl = [(p["t_on"], 0, "T")] + [(t, 0, "T") for t in range(p["t_on"] + period, p["t_off"], period)] + \
             [(p["t_off"] + k * period, 0, "T") for k in range(9)]
        if d:
            tl.append((d[0], 1, "D"))
        if u:
            tl.append((u[0], 1, "U"))
        tl.sort()
        s_on, s_off = min([p["t_on"]] + d[:1]), min([p["t_off"]] + [t for t in u[:1] if t > p["t_on"]])
        w = FWorld(hcode, vt, t0=B + p["t_on"] - 3 * period)
        e = p["e"]
        w.st.update(f0=e["f0"], f3=e["f3"], b113=e["b113"], b168=e["b168"], c8=e["c8"], c13=e["c13"], c14=e["c14"], c11=e["c11"],
                    c19=e["c19"])
        w.mf, w.s2, w.f3ba8 = e["mf"], e["s2"], int(bool(e["fl"] & RH.HP_FL_F3BA8))
        w.m.wr(w.TH + 0x10F, 1, e["b10f"]); w.m.wr(w.TH + 0x110, 1, e["b110"])
        w.run(2, period)
        ops = []
        for t, _o, k in tl:
            w.s1 = int(s_on <= t < s_off)
            dt = B + t - w.t
            assert dt >= 0, (p, tl)
            if k == "T":
                r = w.tick(dt)
                if r:
                    ops.append((t - p["t_on"],) + r)
            else:
                w.key(k, dt)
        o4, o3 = [o for o in ops if o[1] == 4], [o for o in ops if o[1] == 3]
        assert len(o4) <= 1 and len(o3) <= 1, (p["t_on"], ops)
        if d:
            res["delivered"] += 1
            res["delivered_dbl"] += bool(o4)
        else:
            res["nodown"] += 1
            if o4:
                res["nodown_opened"] += 1
            elif p["t_off"] - p["t_on"] >= P.T_HOLD + 2 * period:
                raise AssertionError(f"Replay {path}: Druck bei {p['t_on']} ms ohne Down nicht geoeffnet")
            else:
                res["short"] += 1
        if not u and (d or o4):
            res["up_lost"] += 1
            res["up_lost_closed"] += bool(o3)
        assert w.st["f0"] in (0, 1), f"Replay {path}: Lupe bleibt offen nach Druck bei {p['t_on']} ms"
        if verbose:
            print(f"    Druck {p['t_on'] / 1000:9.3f} s, {p['t_off'] - p['t_on']:5d} ms, Down {'ja  ' if d else 'NEIN'}, Up "
                  f"{'ja  ' if u else 'NEIN'} -> Poll: {[(o[0], 'auf' if o[1] == 4 else 'zu') for o in ops] or 'keine Aktion'}")
    return res, h


# ===========================================================================
# Gruppen, Image-Diff
# ===========================================================================
def selftest_reader(hcode, vt):
    """Speicherabzug eines Layout-3-Blocks (kurzer Tipp, Poll schliesst) -> read_hpdg.py --block (binaer und als Hexdump)."""
    w = FWorld(hcode, vt)
    w.run(3, 92); w.s1 = 1; w.tick(92); w.key("D", 5); w.t += 40; w.s1 = 0; w.run(10, 92)
    blk = bytes(w.m.reg[w.heap])
    hexd = "\n".join("%04x: %-47s  x" % (i, " ".join("%02x" % c for c in blk[i:i + 16])) for i in range(0, len(blk), 16))
    outs = []
    for data in (blk, hexd.encode()):
        h = RH.Hpdg.from_block(RH.Hpdg.parse_dump(data))
        assert not h.err and h.layout == 3 and h.w(RH.HP_PA_CLOSE) == 1 and h.w(FX.HP_FX_SET) == 1, h.err
        txt = RH.summary(h)
        assert any("Merker aus dem op-Hook" in x and "gesetzt 1" in x for x in txt) and \
            any("GESETZT (S1)" in x for x in txt) and any("SCHLIESST" in x for x in txt), "\n".join(txt)
        outs.append(len(txt))
    return f"read_hpdg.py --block liest den Layout-3-Block (binaer/Hexdump, {outs[0]} Zeilen): Merker gesetzt 1, Poll schliesst 1"


def selftest_groups():
    import apply_patch as ap
    import build_all as ba
    l250, l246 = ba.STAGES["250"][2].split(","), ba.STAGES["246"][2].split(",")
    assert not ap.check_groups(l250), ap.check_groups(l250)
    core = lambda l: [x for x in l if not re.fullmatch(r"VN?\d+[AB]", x)]
    assert [("HPDC3" if x == "HPDC2" else x) for x in core(l246)] == core(l250), (core(l246), core(l250))
    assert [x for x in l250 if re.fullmatch(r"VN?\d+[AB]", x)] == ["VN250A", "VN250B", "V250A", "V250B"]
    bad = {"HPDC3 + HPDC2": l250 + ["HPDC2"], "HPDC3 + HPDC": l250 + ["HPDC"],
           "HOP ohne Blob": [x for x in l250 if x != "HPDC3"], "HPDC3 ohne CAVED": [x for x in l250 if x != "CAVED"],
           "HPDC3 ohne GHTK": [x for x in l250 if x != "GHTK"], "HPDC3 ohne GHS1M": [x for x in l250 if x != "GHS1M"],
           "HPDC3 ohne GHS3C": [x for x in l250 if x != "GHS3C"],
           "HPDC3 mit FD3SN3 (Dateien Layout 2)": [("FD3SN3" if x == "FD3SN4" else x) for x in l250],
           "250 mit Version 246": core(l250) + ["VN246A", "VN246B", "V246A", "V246B", "VN250A"]}
    for k, lst in bad.items():
        assert ap.check_groups(lst), f"nicht abgewiesen: {k}"
    assert not ap.check_groups(l246), "Stufe 246 muss gueltig bleiben"
    return f"apply_patch-Gruppen: 250 gueltig (246 weiterhin), {len(bad)} Negativfaelle abgewiesen"


def image_diff():
    out, bad = [], 0
    V = [(0x0200011C, 0x0200011E), (0x02000164, 0x02000168), (0x020001F0, 0x020001F4), (0x0202001C, 0x0202001E),
         (0x02020064, 0x02020068)]
    a = (ROOT / f"build/fwdc230b_dec_{BASE_TAG}.bin").read_bytes()
    b = (ROOT / "build/fwdc230b_dec_s250.bin").read_bytes()
    assert len(a) == len(b)
    diff = [i for i in range(len(a)) if a[i] != b[i]]
    runs = []
    for i in diff:
        if runs and i - runs[-1][1] <= 32:
            runs[-1][1] = i + 1
        else:
            runs.append([i, i + 1])
    rr = [(ROM_BASE + x, ROM_BASE + y) for x, y in runs]
    unexp = [r for r in rr if not any(p <= r[0] and r[1] <= q for p, q in V + [(ADDR, ADDR + SLOT)])]
    out.append(f"s250 vs {BASE_TAG}: " + ", ".join(f"{x:#x}..{y - 1:#x}" for x, y in rr) +
               f"; unerwartet: {[(hex(x), hex(y)) for x, y in unexp] or 'keine'}")
    bad += len(unexp)
    assert sum(struct.unpack(f"<{0x1000000 // 4}I", b[:0x1000000])) & M32 == 0, "s250: Block0-Wortsumme != 0"
    for nm in ("HDG2", "HUP", "HOP"):
        from apply_patch import PATCHES
        adr = PATCHES[nm][0]
        ok = b[adr - ROM_BASE:adr - ROM_BASE + 4] == a[adr - ROM_BASE:adr - ROM_BASE + 4] == PATCHES[nm][2]
        out.append(f"  {nm} {adr:#x}: {'bytegleich 2.46' if ok else 'FALSCH'}")
        bad += not ok
    ok = b[0x02318588 - ROM_BASE:0x0231858C - ROM_BASE] == a[0x02318588 - ROM_BASE:0x0231858C - ROM_BASE]
    out.append(f"  GHTK 0x2318588: {'bytegleich 2.46' if ok else 'FALSCH'}")
    bad += not ok
    ok = b[ADDR - ROM_BASE:ADDR - ROM_BASE + 16] == a[ADDR - ROM_BASE:ADDR - ROM_BASE + 16]
    out.append(f"  Sprungtabelle 0x{ADDR:08X}+0..+0xc: {'bytegleich 2.46' if ok else 'VERSCHIEDEN'}")
    bad += not ok
    n = 0
    for ln in (ROOT / "flash/SHA256SUMS").read_text().splitlines():
        hh, p = ln.split()
        f = ROOT / "flash" / p
        okf = f.exists() and hashlib.sha256(f.read_bytes()).hexdigest() == hh
        n += okf
        if not okf:
            out.append(f"  flash/{p}: sha256 != SHA256SUMS")
            bad += 1
    out.append(f"  flash/SHA256SUMS: {n} Images sha256 wie eingetragen")
    return out, bad


def main():
    ap = argparse.ArgumentParser()
    for o in ("--entries", "--check", "--quick", "--diff"):
        ap.add_argument(o, action="store_true")
    ap.add_argument("--replay", help="HPDG-Datei (1.76/1.88) mit HPDC3 nachspielen (ausfuehrlich)")
    a = ap.parse_args()
    if a.diff:
        out, bad = image_diff()
        print("\n".join(out))
        return 1 if bad else 0
    res, info = build()
    ver = version_entries()
    code = res["HPDC3"][1]
    sym = info["sym"]
    vt = (sym["hpd_v_tick"], sym["hpd_v_op"])
    blq = lambda x: 'b"' + "".join(f"\\x{c:02x}" if c < 0x20 or c > 0x7e or c in (0x22, 0x5c) else chr(c) for c in x) + '"'
    if a.entries:
        for k, (addr, c, desc) in res.items():
            print(f'    "{k}": (0x{addr:08X}, b"\\xff"*{len(c)}, bytes.fromhex("{c.hex()}"),\n             "{desc}"),')
        for k, (addr, o, nn, d) in ver.items():
            print(f'    "{k}": (0x{addr:08X}, {blq(o)}, {blq(nn)},\n             "{d}"),')
        return 0
    if a.check:
        from apply_patch import PATCHES
        bad = 0
        items = {k: (v[0], b"\xff" * len(v[1]), v[1]) for k, v in res.items()}
        items.update({k: (x[0], x[1], x[2]) for k, x in ver.items()})
        for k, (addr, orig, c) in items.items():
            p = PATCHES.get(k)
            ok = p is not None and p[0] == addr and p[1] == orig and p[2] == c
            print(f"{k:7} {'OK' if ok else 'MISMATCH'}")
            bad += not ok
        return 1 if bad else 0
    code2, sym2 = P.build_hooks()
    vt2 = (sym2["hpd_v_tick"], sym2["hpd_v_op"])
    if a.replay:
        r, _h = replay(a.replay, code, vt, verbose=True)
        print(r)
        return 0
    t0 = time.time()
    from apply_patch import PATCHES
    c1, _s1 = H.build_hooks()
    assert c1 == PATCHES["HPDC"][2] and code2 == PATCHES["HPDC2"][2], "HPDC/HPDC2 nicht mehr bytegleich"
    print(f"fw_facts OK (1.80-Fakten Original/s76; s246: HPDC2 im Slot, Hook-Worte HDG2/HUP/HOP, GHTK -> 0x{ADDR + 8:08X}; "
          f"FUN_02316a4c: r4 = this bis HOP, fw_is_af immer vor der op-Tabelle, Schreibfolge 0x110 -> f0 -> 0x10f -> HOP; "
          f"10 Firmware-Aufrufer, alle LV-Screen-Methoden, nur 0x023243AC/0x0231943C koennen op4 sein; Caves {len(fw_facts()['extra'])})")
    print(f"HPDC/HPDC2 ohne -DHP_FIX bytegleich zu apply_patch ({len(c1)} / {len(code2)} B)")
    print(f"HPDC3: {len(code)} B @ {ADDR:#x} (Slot {SLOT:#x}, frei {SLOT - len(code)} B), {info['insn']} Insn, max sub sp "
          f"{info['maxsub']}, extern {[hex(x) for x in info['ext']]}; Huellen bytegenau (Down/Up/Periodik wie HPDC2), "
          f"hp_op_pre @ {info['calls']['pre']:#x} vor fw_df03c @ {info['calls']['df']:#x}, genau ein bl FUN_02316a4c")
    nl = H.layout_check()
    assert all(off >= 0x2A0 and off + 4 * k <= 0x300 for nm, (off, k) in RH.FIELDS.items() if nm.startswith(("PA_", "FX_")))
    print(f"Konstanten hp_layout.h == read_hpdg.py: {nl}; neue Felder +0x2F0..0x2FF ueberlappen nicht")
    print("  " + selftest_old_miscount(code2))
    tot, depth = selftest_hop_random(code, 600 if a.quick else 6000, 2501)
    print(f"HOP-Huelle Zufall (r0-r3/Flags/sp am FUN_026df03c, r4-r11/sp/pc zurueck, Merker-Regel, op-Zaehlung vor dem Senden): "
          f"{sum(v for k, v in tot.items() if k.startswith('kind')) + tot['noblk']} Faelle, Merker-Art "
          f"{dict(sorted((k, v) for k, v in tot.items() if k.startswith('kind')))}, ohne Block {tot['noblk']}, andere Task "
          f"aendert 0x10f/f0 waehrend des Sendens {tot['other']}x (HPDC2 haette {tot['miscount_old']}x falsch gezaehlt); "
          f"Stack max {depth} B unter dem Hook")
    tp = selftest_poll_unchanged(code, code2, 1500 if a.quick else 12000, 2502)
    print(f"Poll-Logik unveraendert (HPDC3 == HPDC2 ohne op4-Merkerfall): {sum(tp[k] for k in 'TDUO')} Ereignisse "
          f"(T {tp['T']}, D {tp['D']}, U {tp['U']}, O {tp['O']}), Poll oeffnet {tp['op4']}x, schliesst {tp['op3']}x, "
          f"gleiche Aufrufe und Felder +0x2A0..0x2EF")
    nsc = selftest_scenarios(code, vt, code2, vt2)
    print(f"  {nsc} Szenarien mit ausgeschriebenen Erwartungen (kurzer Tipp, CAVE10, Wettlauf isOn/f0, Fenstergrenze, OK-Lupe, AF, "
          f"zugestelltes Up, Pumpen, andere Aufrufer, Generationszaehler; Gegenproben HPDC2): OK")
    for f in ("build/body/run176/HPDG0001.TXT", "build/body/run188/HPDG0003.TXT", "build/body/run188/HPDG0004.TXT"):
        if not (ROOT / f).exists():
            print(f"  Replay {f}: fehlt -> uebersprungen")
            continue
        r, _h = replay(ROOT / f, code, vt)
        assert r["delivered_dbl"] == 0 and r["up_lost_closed"] == r["up_lost"] and \
            r["nodown_opened"] + r["short"] == r["nodown"], r
        print(f"  Replay {f} (Takt {r['period']} ms): {r['presses']} Druecke, {r['skipped']} nicht im Normalzustand; ohne Down "
              f"{r['nodown']} -> Poll oeffnet {r['nodown_opened']} (kurz {r['short']}); mit Down {r['delivered']} -> zusaetzlich "
              f"{r['delivered_dbl']}; ohne Up {r['up_lost']} -> Poll schliesst {r['up_lost_closed']}")
    print("  " + selftest_reader(code, vt))
    print("  " + selftest_groups())
    print(f"Selbsttests 2.50 OK ({time.time() - t0:.0f} s)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
