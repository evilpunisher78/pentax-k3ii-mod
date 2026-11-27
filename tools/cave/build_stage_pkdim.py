#!/usr/bin/env python3
"""
build_stage_pkdim.py — Stufe 2.34 "pkdim" (notes/stage_pkdim.md, Autor 2026-11-23): Fokus-Peaking mit dunklem/grauem
Grundbild (Naeherung "Extract Edge" der KP), schaltbar auf C5 Seite 2. Basis 2.30, Rueckweg 2.35.

  C5C6   0x02AF0800  C5-Blob tools/c5/c5_menu3.c -DC5_LENS -DC5_PAGE2 -DC5_PEAK: wie C5C5 + Zeile 6 "PEAKING DUNKEL"
                     (Setting 0x2AD Bit 5, gesetzt = an). Einsprungadressen (c5_build/c5_event/c5_focus/c5_tab5/lvf_stub/
                     lvf_text) gleich C5C5 -> C5DAT5, HC5K1..4, HLVF7/MLVN bleiben.
  PKDIM  0x02B3C000  tools/mod/mod_pkdim.c: Original FUN_024c2774, dann bei live && !CAF && Peaking && Bit 5 YC-Matrix
                     Y x PEAK_Y %, Cb/Cr x PEAK_C % (MODCFG.INI, Default 50/0); Apply-Dirty Farbe bei Dimmen oder
                     Peaking-/CAF-Wechsel.
  HPKD   0x024BAECC  FUN_024bac88: bl 0x024c2774 -> bl PKDIM

  PYTHONPATH=build/pytools:build/pylib python3 tools/cave/build_stage_pkdim.py [--quick|--entries|--check]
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

ROM = 0x02000000
MOD_DIR = ROOT / "tools/mod"
S230_PATH = ROOT / "build/fwdc230b_dec_s230.bin"
PK_ADDR, PK_SLOT = 0x02B3C000, 0x1000
HPKD_AT, HPKD_ORIG = 0x024BAECC, bytes.fromhex("281e00eb")          # bl 0x024c2774
FW = {"color": 0x024C2774, "cam": 0x026F1708, "set_get": 0x026F1A50, "cfg_int": 0x02AF2408}
MSW_PEAK, P2_ID = 0x20, 0x2AD
TXT_PEAK = ("PEAKING DUNKEL: AN", "PEAKING DUNKEL: AUS")
C5_SYMS = ("c5_build", "c5_event", "c5_focus", "c5_tab5", "lvf_stub", "lvf_text")
VERSIONS = {234: "2.30 + Peaking mit dunklem/grauem Grundbild (PKDIM/HPKD, Schalter C5 Seite 2 'PEAKING DUNKEL', "
                 "Staerke PEAK_Y/PEAK_C in MODCFG.INI; C5C6 statt C5C5)",
            235: "Rollback 13r nach Stufe 2.34"}
DESC = {
    "C5C6": ("C-Blob 2.34 (zig, tools/c5/c5_menu3.c -DC5_LENS -DC5_PAGE2 -DC5_PEAK): wie C5C5 + Seite 2 Zeile 6 "
             "'PEAKING DUNKEL' = Setting 0x2AD Bit 5 (gesetzt = an); Einsprungadressen wie C5C5 (C5DAT5/HC5K/HLVF7 bleiben)"),
    "PKDIM": ("C-Blob 2.34 (zig, tools/mod/mod_pkdim.c): pkd_entry ruft FUN_024c2774 (Farbe/YC) unveraendert, danach nur "
              "bei LV-Param +0x92 (live) && !+0xd5 (CAF) && +0xd4 (Peaking) && 0x2AD Bit 5: YC-Matrix (Farbeinheit+0x24, "
              "3x3 s16) Y-Zeile x PEAK_Y %, Cb/Cr x PEAK_C % (MODCFG.INI, Default 50/0); tuning+6 (Apply Farbe) = 1 wenn "
              "gedimmt oder tuning+0x1b380 (Peaking/CAF geaendert), nie im CAF-Scan oder ausserhalb LV"),
    "HPKD": ("Image-Tuning FUN_024bac88 (LV und Aufnahme): 'bl 0x024c2774' (Farbe/YC berechnen, r0 = tuning+0x164, "
             "r1 = Sat|Hue<<8, r2 = Satz) -> 'bl PKDIM' (pkd_entry liest param_2 aus [sp+4] des Aufrufer-Frames)"),
}


# ===========================================================================
# Bau
# ===========================================================================
def build_pkd():
    v = e2.zig("version", capture=True).stdout.strip()
    assert v == e2.ZIG_VERSION, f"zig {v} != {e2.ZIG_VERSION}"
    elf = Path(tempfile.mkdtemp()) / "pkd.elf"
    e2.zig("cc", *e2.CFLAGS, "-Os", "-g", "-I", str(MOD_DIR), str(MOD_DIR / "mod_pkdim.c"), "-o", str(elf),
           "-T", str(MOD_DIR / "mod_pkdim.ld"), "-Wl,--gc-sections", "-Wl,--entry=pkd_entry", capture=True)
    code, sym = H._text(elf.read_bytes(), PK_ADDR)
    code += b"\xff" * (-len(code) % 4)
    assert sym["pkd_entry"] == PK_ADDR and len(code) <= PK_SLOT, (hex(sym["pkd_entry"]), len(code))
    return code, sym


def build_c5(peak=True):
    with CP._Flags(["-DC5_PAGE2=1"] + (["-DC5_PEAK=1"] if peak else [])):
        return LN.build(lens=True)


def versions():
    out = {}
    for n, d in VERSIONS.items():
        mj, mn = divmod(n, 100)
        asc = f"{mj}.{mn:02d}".encode()
        out[f"VN{n}A"] = (0x0200011C, b"\x0c\x01", bytes([mn, mj]), f"Binaeres Versionsfeld KopieA: {asc.decode()} ({d})")
        out[f"VN{n}B"] = (0x0202001C, b"\x0c\x01", bytes([mn, mj]), f"Binaeres Versionsfeld KopieB: {asc.decode()}")
        out[f"V{n}A"] = (0x02000164, b"1.12", asc, f"ASCII KopieA: Menue 'Ver:{asc.decode()}'")
        out[f"V{n}B"] = (0x02020064, b"1.12", asc, f"ASCII KopieB: {asc.decode()}")
    return out


def entries(c5code, pkcode):
    e = {"C5C6": (Cc.C5C_ADDR, b"\xff" * len(c5code), c5code, DESC["C5C6"]),
         "PKDIM": (PK_ADDR, b"\xff" * len(pkcode), pkcode, DESC["PKDIM"]),
         "HPKD": (HPKD_AT, HPKD_ORIG, C5.bl_insn(HPKD_AT, PK_ADDR), DESC["HPKD"])}
    e.update(versions())
    return e


def image234(e):
    """s230 mit C5C6 statt C5C5, + PKDIM/HPKD, Version 2.34"""
    from apply_patch import PATCHES
    assert S230_PATH.exists(), "build/fwdc230b_dec_s230.bin fehlt: python3 tools/build_all.py --only 230"
    d = bytearray(S230_PATH.read_bytes())
    a, o, n, _ = PATCHES["C5C5"]
    assert bytes(d[a - ROM:a - ROM + len(n)]) == n, "s230: C5C5 fehlt"
    d[a - ROM:a - ROM + len(n)] = o
    for k in ("C5C6", "PKDIM", "HPKD"):
        a, o, n, _ = e[k]
        assert bytes(d[a - ROM:a - ROM + len(o)]) == o, f"s230: {k} belegt"
        d[a - ROM:a - ROM + len(n)] = n
    for k in ("VN234A", "VN234B", "V234A", "V234B"):
        a, o, n, _ = e[k]
        assert bytes(d[a - ROM:a - ROM + len(n)]) in (bytes([30, 2]), b"2.30"), f"s230: {k}"
        d[a - ROM:a - ROM + len(n)] = n
    return bytes(d)


# ===========================================================================
# Firmware-Fakten und Audit
# ===========================================================================
def u32(d, a):
    return struct.unpack_from("<I", d, a - ROM)[0]


def selftest_fw(s230):
    """Hook-Stelle, Gate-Getter, Apply-Bytes byte-genau im 2.30-Image (notes/agent_PC2_dimmed_base.md 4.3)"""
    from capstone import Cs, CS_ARCH_ARM, CS_MODE_ARM
    md = Cs(CS_ARCH_ARM, CS_MODE_ARM)

    def dis(a, n):
        return [f"{i.mnemonic} {i.op_str}" for i in md.disasm(s230[a - ROM:a - ROM + 4 * n], a)]
    assert s230[HPKD_AT - ROM:HPKD_AT - ROM + 4] == HPKD_ORIG
    # FUN_024bac88: push 14 Register, kein sub sp -> [sp+4] = r1 = param_2; Kontext vor dem Aufruf
    assert dis(0x024BAC88, 1) == ["push {r0, r1, r2, r3, r4, r5, r6, r7, r8, sb, sl, fp, ip, lr}"]
    assert dis(0x024BAC88 + 4, 1) == ["mov r4, r0"]
    body = dis(0x024BAC88, (HPKD_AT - 0x024BAC88) // 4)
    assert not any(x.startswith(("sub sp", "add sp", "push", "pop", "str") ) and "sp" in x and not x.startswith("push {r0, r1")
                   for x in body[1:]), "Frame von FUN_024bac88 aendert sich vor der Hook-Stelle"
    assert not any(x.startswith("mov r4") or x.startswith("add r4") or x.startswith("ldr r4") for x in body[2:]), \
        "r4 (tuning) wird vor der Hook-Stelle ueberschrieben"
    assert dis(HPKD_AT - 12, 4) == ["ldr r2, [sp, #0x3c]", "mov r1, r6", "add r0, r4, #0x164", "bl #0x24c2774"]
    # nach dem Aufruf: r0 wird neu gesetzt, r1..r3/ip nicht gelesen (Rueckgabe und Scratch ungenutzt)
    assert dis(HPKD_AT + 4, 3) == ["add r0, r4, #0x18c00", "mov r1, fp", "add r0, r0, #0x2c4"]
    # Gate-Getter
    for a, off in ((0x024E31A4, 0x92), (0x024E3184, 0xD4), (0x024E318C, 0xD5)):
        assert dis(a, 2) == [f"ldrb r0, [r0, #{off:#x}]", "bx lr"], hex(a)
    # Zeilenwahl FUN_024bb1f0: live -> CAF ? 1 : (Peaking ? 2 : 3)
    assert dis(0x024BB208, 1) == ["bl #0x24e31a4"] and dis(0x024BB218, 1) == ["bl #0x24e318c"] and \
        dis(0x024BB22C, 1) == ["bl #0x24e3184"]
    # Apply FUN_024bcd24: Byte +6 -> FUN_024c2c18(tuning+0x164), danach +6 = 0
    assert dis(0x024BCD70, 6) == ["ldrb r0, [r4, #6]", "cmp r0, #0", "beq #0x24bcd88", "add r0, r4, #0x164",
                                  "bl #0x24c2c18", "strb r6, [r4, #6]"]
    # YC-Matrix: FUN_024c255c schreibt 9 x u16 nach Einheit+0x24 (FUN_024c24d4)
    assert dis(0x024C257C, 3) == ["add r1, r4, #0x24", "mov r0, r4", "bl #0x24c24d4"]
    # FUN_024c2774 benutzt nur r0..r2 als Argumente (r3 frei fuer pkd_entry)
    assert dis(0x024C2774, 5) == ["push {r4, r5, r6, r7, r8, lr}", "mov r7, r0", "mov r0, r2", "and r4, r1, #0xff",
                                  "lsr r5, r1, #8"]
    # Aufrufer von FUN_024bac88: nur die beiden Tuning-Pfade
    callers = []
    for o in range(0x300000, 0xA80000, 4):
        w = struct.unpack_from("<I", s230, o)[0]
        if (w >> 24) & 0xF == 0xB and w >> 28 != 0xF:
            off = w & 0xFFFFFF
            off -= (off & 0x800000) << 1
            if ROM + o + 8 + off * 4 == 0x024BAC88:
                callers.append(ROM + o)
    assert callers == [0x024BC320, 0x024BCAD0], [hex(c) for c in callers]
    # FUN_024bb880 (Dirty) laeuft in FUN_024bc270 VOR FUN_024bac88 -> unser +6 wird nicht ueberschrieben
    assert dis(0x024BC2C4, 1) == ["bl #0x24bb880"] and dis(0x024BC320, 1) == ["bl #0x24bac88"]
    assert dis(0x024BCA84, 1) == ["bl #0x24bb880"]               # Pfad FUN_024bc880 vor 0x024bcad0 (review_pkdim N3)
    # Slot frei
    assert set(s230[PK_ADDR - ROM:PK_ADDR - ROM + PK_SLOT]) == {0xFF}
    # MODC2 mod_cfg_int-Eintrag der Sprungtabelle ist ein Sprung
    assert u32(s230, FW["cfg_int"]) >> 24 == 0xEA
    return "Firmware: Hook-Stelle/Frame/Gate-Getter/Apply-Byte +6/YC-Layout/Aufrufer (0x024bc320, 0x024bcad0) byte-genau; " \
           "Slot 0x02B3C000 frei"


def selftest_audit(pkcode, pksym, c5code, c5sym, c5old, c5oldsym):
    from apply_patch import PATCHES
    from capstone import Cs, CS_ARCH_ARM, CS_MODE_ARM
    md = Cs(CS_ARCH_ARM, CS_MODE_ARM)
    out = []
    # C5: Einsprungadressen gleich C5C5, C5C5 ohne C5_PEAK bytegleich, C5DAT5 bleibt gueltig
    assert c5old == PATCHES["C5C5"][2], "C5C5 ohne C5_PEAK nicht mehr bytegleich"
    for s in C5_SYMS:
        assert c5sym[s] == c5oldsym[s], (s, hex(c5sym[s]), hex(c5oldsym[s]))
    assert Cc.B.data_blob(c5sym) == PATCHES["C5DAT5"][2]
    assert len(c5code) <= Cc.C5C_SLOT
    out.append(f"C5C6 {len(c5code)} B (C5C5 {len(c5old)} B), Einsprungadressen gleich, C5DAT5 unveraendert")
    # PKDIM: Spruenge nur in den Blob oder an die vier Firmware-Ziele, keine System-/Coprozessorbefehle
    ext = set()
    code_end = pksym["__pkd_code_end"]
    for i in md.disasm(pkcode[:code_end - PK_ADDR], PK_ADDR):
        m = i.mnemonic
        assert not m.startswith(("svc", "mcr", "mrc", "cps", "msr", "ldm", "stm")) or m in ("ldm", "stm"), (hex(i.address), m)
        if m in ("bl", "b") or m.startswith(("bl", "b")) and i.op_str.startswith("#"):
            if i.op_str.startswith("#"):
                t = int(i.op_str[1:], 16)
                if not PK_ADDR <= t < code_end:
                    ext.add(t)
        assert "pc" not in i.op_str or m in ("pop", "ldr") or i.op_str.startswith("pc"), (hex(i.address), m, i.op_str)
    assert ext <= set(FW.values()), [hex(x) for x in ext]
    out.append(f"PKDIM {len(pkcode)} B, externe Ziele {sorted(hex(x) for x in ext)}")
    return "Audit: " + "; ".join(out)


# ===========================================================================
# C5 Seite 2 mit Zeile 6 (Selbsttests von 2.30 mit P2_SW = 6)
# ===========================================================================
def selftest_c5(e, c5sym):
    from apply_patch import PATCHES
    saved = (CP.P2_SW, CP.P2_TEXT)
    CP.P2_SW, CP.P2_TEXT = 6, CP.P2_TEXT + (TXT_PEAK,)
    try:
        ent = {"C5C5": e["C5C6"], "C5DAT5": PATCHES["C5DAT5"], **{f"HC5K{n}": PATCHES[f"HC5K{n}"] for n in "1234"}}
        r = [CP.selftest_c5_build_p2(ent, c5sym), CP.selftest_c5_event(ent, c5sym)]
    finally:
        CP.P2_SW, CP.P2_TEXT = saved
    return "\n".join("  (2.30, 6 Schalter) " + x for x in r)


# ===========================================================================
# PKDIM im Emulator: Hook-Stelle mit echtem Blob, Firmware-Ziele als Stubs
# ===========================================================================
class Emu:
    TUN = 0x40600000                 # tuning-Objekt (r4)
    LVP = 0x40700000                 # LV-Parameter (param_2)
    STK = 0x40800000
    CAM = 0x40900000
    BASIS = (1224, 2403, 469, -691, -1357, 2048, 2048, -1715, -333)

    def __init__(self, img):
        from unicorn import Uc, UC_ARCH_ARM, UC_MODE_ARM, UC_HOOK_CODE
        self.uc = uc = Uc(UC_ARCH_ARM, UC_MODE_ARM)
        uc.mem_map(ROM, 0x01000000)
        uc.mem_write(ROM, img[:0x01000000])
        uc.mem_map(0x40000000, 0x01000000)
        self.stubs = {v: k for k, v in FW.items()}
        uc.hook_add(UC_HOOK_CODE, self._code)

    def r(self, n):
        from unicorn import arm_const as A
        return self.uc.reg_read(getattr(A, f"UC_ARM_REG_{n.upper()}"))

    def w(self, n, v):
        from unicorn import arm_const as A
        self.uc.reg_write(getattr(A, f"UC_ARM_REG_{n.upper()}"), v & 0xFFFFFFFF)

    def _code(self, uc, a, size, _):
        k = self.stubs.get(a)
        if k is None:
            if not (PK_ADDR <= a < PK_ADDR + PK_SLOT or a in (HPKD_AT, HPKD_AT + 4)):
                self.stray.append(a)
                uc.emu_stop()
            return
        ret = 0
        if k == "color":
            self.calls.append(("color", self.r("r0"), self.r("r1"), self.r("r2"), self.r("sp")))
            self.color_sp = self.r("sp")
            m = self.mat
            uc.mem_write(self.TUN + 0x164 + 0x24, struct.pack("<9h", *m))
            for n in ("r1", "r2", "r3", "ip"):                 # Scratch wie eine echte Funktion verwuesten
                self.w(n, 0xDEAD0000 | len(self.calls))
            ret = 0x5A5A
        elif k == "cam":
            self.calls.append(("cam",))
            ret = self.cam
        elif k == "set_get":
            assert self.r("r0") == self.cam and self.r("r1") == P2_ID, (hex(self.r("r0")), hex(self.r("r1")))
            self.calls.append(("set", self.r("r1")))
            ret = self.bits
        elif k == "cfg_int":
            key = bytes(uc.mem_read(self.r("r0"), 16)).split(b"\0")[0].decode()
            self.calls.append(("cfg", key, self.r("r1")))
            ret = self.cfg.get(key, self.r("r1"))
        self.w("r0", ret)
        self.w("pc", self.r("lr"))

    def run(self, live, caf, peak, chg, bits, cam, cfg, mat, b6=0):
        uc = self.uc
        self.calls, self.stray = [], []
        self.bits, self.cam, self.cfg, self.mat = bits, cam, cfg, mat
        uc.mem_write(self.TUN, bytes(0x1C000))
        uc.mem_write(self.TUN + 6, bytes([b6]))
        uc.mem_write(self.TUN + 0x1B380, bytes([chg]))
        uc.mem_write(self.LVP, bytes(0x100))
        uc.mem_write(self.LVP + 0x92, bytes([live]))
        uc.mem_write(self.LVP + 0xD4, bytes([peak]))
        uc.mem_write(self.LVP + 0xD5, bytes([caf]))
        sp = self.STK - 0x200
        frame = [0x11111111 * (i + 1) & 0xFFFFFFFF for i in range(16)]
        frame[1] = self.LVP                                   # [sp+4] = param_2
        uc.mem_write(sp, struct.pack("<16I", *frame))
        regs = {f"r{i}": 0x1000 * i + 0x40A00000 for i in range(4, 12)}     # r4..r11 (ip = Scratch nach AAPCS)
        regs["r4"] = self.TUN
        for n, v in regs.items():
            self.w(n, v)
        self.w("r0", self.TUN + 0x164)
        self.w("r1", 0x0304)
        self.w("r2", 0x40B00000)
        self.w("sp", sp)
        self.w("lr", 0xCAFE0000)
        before = (bytes(uc.mem_read(self.TUN, 0x1C000)), bytes(uc.mem_read(self.LVP, 0x100)), bytes(uc.mem_read(sp, 64)))
        uc.emu_start(HPKD_AT, HPKD_AT + 4, count=4000)
        assert not self.stray, [hex(x) for x in self.stray]
        assert self.r("pc") == HPKD_AT + 4
        assert self.r("sp") == sp, "sp"
        for n, v in regs.items():
            assert self.r(n) == v, n
        assert self.r("lr") == HPKD_AT + 4
        after = (bytes(uc.mem_read(self.TUN, 0x1C000)), bytes(uc.mem_read(self.LVP, 0x100)), bytes(uc.mem_read(sp, 64)))
        assert after[1] == before[1] and after[2] == before[2], "LV-Parameter/Aufrufer-Frame veraendert"
        diff = {i for i in range(0x1C000) if after[0][i] != before[0][i]}
        yc = struct.unpack("<9h", after[0][0x188:0x188 + 18])
        return yc, after[0][6], diff


def ref(live, caf, peak, chg, bits, cam, cfg, mat, b6):
    """Erwartung: (YC, Byte +6, Aufrufliste ohne color)"""
    calls = []
    if not live or caf:
        return list(mat), b6, calls
    dim = False
    if peak:
        calls.append(("cam",))
        if cam:
            calls.append(("set", P2_ID))
            dim = bool(bits & MSW_PEAK)
    yc = list(mat)
    if dim:
        def q(k, d):
            calls.append(("cfg", k, d))
            p = max(0, min(100, cfg.get(k, d) if cfg.get(k, d) < 1 << 31 else cfg.get(k, d) - (1 << 32)))
            return (p * 2622) >> 10
        ky, kc = q("PEAK_Y", 50), q("PEAK_C", 0)

        def s(v, k):
            x = v * k + 128
            return ((x >> 8) + 0x8000 & 0xFFFF) - 0x8000
        yc = [s(v, ky if i < 3 else kc) for i, v in enumerate(mat)]
    return yc, (1 if dim or chg else b6), calls


def selftest_pkdim(img, quick):
    em = Emu(img)
    rnd = random.Random(234)
    cfgs = [{}, {"PEAK_Y": 30, "PEAK_C": 100}, {"PEAK_Y": 100, "PEAK_C": 50}, {"PEAK_Y": 0},
            {"PEAK_Y": 0xFFFFFFFB, "PEAK_C": 250}, {"PEAK_Y": 77, "PEAK_C": 13}]
    mats = [Emu.BASIS, (4095, -4096, 1, -1, 0, 2047, -2048, 300, -300)]
    n = dimmed = 0
    for live in (0, 1):
        for caf in (0, 1):
            for peak in (0, 1, 0x80):
                for chg in (0, 1):
                    for bits in (0, MSW_PEAK, 0xFF, 0xFF ^ MSW_PEAK, MSW_PEAK | 0x80):
                        for cam in (0, Emu.CAM):
                            for cfg in (cfgs if live and not caf and peak and cam and bits & MSW_PEAK else cfgs[:1]):
                                for mat in mats:
                                    for b6 in (0, 1):
                                        yc, b, diff = em.run(live, caf, peak, chg, bits, cam, cfg, mat, b6)
                                        eyc, eb, ecalls = ref(live, caf, peak, chg, bits, cam, cfg, mat, b6)
                                        assert em.calls[0][:4] == ("color", Emu.TUN + 0x164, 0x0304, 0x40B00000), em.calls[0]
                                        assert list(yc) == eyc, (live, caf, peak, chg, hex(bits), cfg, yc, eyc)
                                        assert b == eb, (live, caf, peak, chg, hex(bits), cam, b, eb)
                                        assert em.calls[1:] == ecalls, (em.calls, ecalls)
                                        allowed = set(range(0x188, 0x188 + 18)) | {6}
                                        assert diff <= allowed, sorted(hex(x) for x in diff - allowed)
                                        dimmed += eyc != list(mat)
                                        n += 1
    # Zufallsmatrizen: Rundung/Vorzeichen gegen die Referenz
    for _ in range(200 if quick else 2000):
        mat = tuple(rnd.randint(-4096, 4095) for _ in range(9))
        cfg = {"PEAK_Y": rnd.randint(-20, 130), "PEAK_C": rnd.randint(-20, 130)}
        cfg = {k: v & 0xFFFFFFFF for k, v in cfg.items()}
        yc, b, _ = em.run(1, 0, 1, rnd.randint(0, 1), MSW_PEAK, Emu.CAM, cfg, mat)
        eyc, eb, _ = ref(1, 0, 1, 0, MSW_PEAK, Emu.CAM, cfg, mat, 0)
        assert list(yc) == eyc and b == 1, (mat, cfg, yc, eyc)
        n += 1
    # Default 50/0: Y halb, Farbe 0
    yc, b, _ = em.run(1, 0, 1, 0, MSW_PEAK, Emu.CAM, {}, Emu.BASIS)
    assert list(yc) == [612, 1202, 235, 0, 0, 0, 0, 0, 0] and b == 1, yc
    return f"PKDIM: {n} Faelle ({dimmed} gedimmt): Gate live/!CAF/Peaking/Bit 5, YC Y x PEAK_Y % / CbCr x PEAK_C % " \
           f"(geklemmt 0..100, ohne INI 50/0), +6 bei Dimmen oder 0x1b380, sonst nichts veraendert; Register/Frame/Stack " \
           f"erhalten, Original mit unveraenderten r0..r2; Default: Rec.601-Y {list(yc[:3])}, Cb/Cr 0"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--quick", action="store_true")
    ap.add_argument("--entries", action="store_true")
    ap.add_argument("--check", action="store_true")
    a = ap.parse_args()
    LN.MLCODE.extend(LN.build_ml())
    pkcode, pksym = build_pkd()
    c5code, c5sym = build_c5(True)
    c5old, c5oldsym = build_c5(False)
    res = entries(c5code, pkcode)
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
    s230 = S230_PATH.read_bytes()
    img = image234(res)
    built = ROOT / "build/fwdc230b_dec_s234.bin"
    if built.exists():
        bd = built.read_bytes()
        diff = [i for i in range(0, 0x01000000, 4) if bd[i:i + 4] != img[i:i + 4]]
        assert [ROM + i for i in diff] in ([], [0x020001F0]), [hex(ROM + i) for i in diff[:8]]
        print("Image: Emulator-Image == build/fwdc230b_dec_s234.bin (ausser Ausgleichswort 0x020001F0)")
    print(selftest_fw(s230))
    print(selftest_audit(pkcode, pksym, c5code, c5sym, c5old, c5oldsym))
    print(selftest_c5(res, c5sym))
    print(selftest_pkdim(img, a.quick))
    print(f"C5C6 {len(c5code)} B, PKDIM {len(pkcode)} B @0x{PK_ADDR:08X}; Selbsttests 2.34 OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
