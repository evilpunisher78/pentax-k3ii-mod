#!/usr/bin/env python3
"""
build_stage_pkblk.py — Stufe 2.36 "pkblk" (notes/stage_pkblk.md, Machbarkeit notes/feas_peak_blink.md, Autor 2026-11-23):
blinkendes Fokus-Peaking, schaltbar auf C5 Seite 2. Basis 2.30 (2.34 pkdim verworfen), Rueckweg 2.37.

  C5C7   0x02AF0800  C5-Blob tools/c5/c5_menu3.c -DC5_LENS -DC5_PAGE2 -DC5_BLINK: wie C5C6 (2.34), nur Text der Zeile 6
                     "PEAKING BLINKT" (Setting 0x2AD Bit 5 wie 2.34; ein Bit 6 haette die Einsprungadressen verschoben). Einsprungadressen gleich
                     C5C5 -> C5DAT5, HC5K1..4, HLVF7/MLVN bleiben.
  PKBLK  0x02B3C000  tools/mod/mod_pkblk.c: Ersatz fuer den Peaking-Getter FUN_024e3184; live && Peaking && Bit 5 ->
                     im Takt PEAK_BLINK ms (MODCFG.INI, Default 250, 100..1000) abwechselnd Original / 0.
  HPKB   0x024E3184  FUN_024e3184: 'ldrb r0,[r0,#0xd4]' -> 'b PKBLK' (bx lr dahinter bleibt unerreicht)

  PYTHONPATH=build/pytools:build/pylib python3 tools/cave/build_stage_pkblk.py [--quick|--entries|--check]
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
PB_ADDR, PB_SLOT = 0x02B3C000, 0x1000
HPKB_AT, HPKB_ORIG = 0x024E3184, bytes.fromhex("d400d0e5")          # ldrb r0,[r0,#0xd4]
FW = {"otm": 0x024C4768, "cam": 0x026F1708, "set_get": 0x026F1A50, "cfg_int": 0x02AF2408}
MSW_BLINK, P2_ID = 0x20, 0x2AD
TXT_BLINK = ("PEAKING BLINKT: AN", "PEAKING BLINKT: AUS")
C5_SYMS = ("c5_build", "c5_event", "c5_focus", "c5_tab5", "lvf_stub", "lvf_text")
GETTER_CALLERS = [0x024BB22C, 0x024BB970, 0x024D9DF8]                # FUN_024bb1f0, FUN_024bb880, FUN_024d9d5c
VERSIONS = {236: "2.30 + blinkendes Fokus-Peaking (PKBLK/HPKB, Schalter C5 Seite 2 'PEAKING BLINKT' = 0x2AD Bit 5, "
                 "Takt PEAK_BLINK in MODCFG.INI; C5C7 statt C5C5)",
            237: "Rollback 13r nach Stufe 2.36"}
DESC = {
    "C5C7": ("C-Blob 2.36 (zig, tools/c5/c5_menu3.c -DC5_LENS -DC5_PAGE2 -DC5_BLINK): Code wie C5C6 (2.34), Seite 2 "
             "Zeile 6 'PEAKING BLINKT' = Setting 0x2AD Bit 5 (gesetzt = an); Einsprungadressen wie C5C5"),
    "PKBLK": ("C-Blob 2.36 (zig, tools/mod/mod_pkblk.c): Ersatz Peaking-Getter FUN_024e3184 (LV-Param +0xd4); nur bei "
              "+0x92 (live) && Peaking && 0x2AD Bit 5: im Takt PEAK_BLINK ms (MODCFG.INI, Default 250, 100..1000, "
              "tk_get_otm) abwechselnd Original / 0, sonst Original"),
    "HPKB": ("Peaking-Getter FUN_024e3184 (Aufrufer nur FUN_024bb1f0/FUN_024bb880/FUN_024d9d5c): 'ldrb r0,[r0,#0xd4]' "
             "-> 'b PKBLK'"),
}


# ===========================================================================
# Bau
# ===========================================================================
def build_pkb():
    v = e2.zig("version", capture=True).stdout.strip()
    assert v == e2.ZIG_VERSION, f"zig {v} != {e2.ZIG_VERSION}"
    elf = Path(tempfile.mkdtemp()) / "pkb.elf"
    e2.zig("cc", *e2.CFLAGS, "-Os", "-g", "-I", str(MOD_DIR), str(MOD_DIR / "mod_pkblk.c"), "-o", str(elf),
           "-T", str(MOD_DIR / "mod_pkblk.ld"), "-Wl,--gc-sections", "-Wl,--entry=pkb_get", capture=True)
    code, sym = H._text(elf.read_bytes(), PB_ADDR)
    code += b"\xff" * (-len(code) % 4)
    assert sym["pkb_get"] == PB_ADDR and len(code) <= PB_SLOT, (hex(sym["pkb_get"]), len(code))
    return code, sym


def build_c5(flag):
    with CP._Flags(["-DC5_PAGE2=1"] + ([f"-D{flag}=1"] if flag else [])):
        return LN.build(lens=True)


def b_insn(at, to):
    off = (to - at - 8) >> 2
    return struct.pack("<I", 0xEA000000 | (off & 0xFFFFFF))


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


def entries(c5code, pbcode):
    e = {"C5C7": (Cc.C5C_ADDR, b"\xff" * len(c5code), c5code, DESC["C5C7"]),
         "PKBLK": (PB_ADDR, b"\xff" * len(pbcode), pbcode, DESC["PKBLK"]),
         "HPKB": (HPKB_AT, HPKB_ORIG, b_insn(HPKB_AT, PB_ADDR), DESC["HPKB"])}
    e.update(versions())
    return e


def image236(e):
    """s230 mit C5C7 statt C5C5, + PKBLK/HPKB, Version 2.36"""
    from apply_patch import PATCHES
    assert S230_PATH.exists(), "build/fwdc230b_dec_s230.bin fehlt: python3 tools/build_all.py --only 230"
    d = bytearray(S230_PATH.read_bytes())
    a, o, n, _ = PATCHES["C5C5"]
    assert bytes(d[a - ROM:a - ROM + len(n)]) == n, "s230: C5C5 fehlt"
    d[a - ROM:a - ROM + len(n)] = o
    for k in ("C5C7", "PKBLK", "HPKB"):
        a, o, n, _ = e[k]
        assert bytes(d[a - ROM:a - ROM + len(o)]) == o, f"s230: {k} belegt"
        d[a - ROM:a - ROM + len(n)] = n
    for k in ("VN236A", "VN236B", "V236A", "V236B"):
        a, o, n, _ = e[k]
        assert bytes(d[a - ROM:a - ROM + len(n)]) in (bytes([30, 2]), b"2.30"), f"s230: {k}"
        d[a - ROM:a - ROM + len(n)] = n
    return bytes(d)


# ===========================================================================
# Firmware-Fakten und Audit
# ===========================================================================
def selftest_fw(s230):
    """Getter, Aufrufer, Live-Gate, Zeitquelle byte-genau im 2.30-Image (notes/feas_peak_blink.md 2)"""
    from capstone import Cs, CS_ARCH_ARM, CS_MODE_ARM
    md = Cs(CS_ARCH_ARM, CS_MODE_ARM)

    def dis(a, n):
        return [f"{i.mnemonic} {i.op_str}" for i in md.disasm(s230[a - ROM:a - ROM + 4 * n], a)]
    # Getter: 2 Befehle, Nachbarn enden mit bx lr (kein Durchfallen in 0x024E3184)
    assert dis(0x024E3180, 4) == ["bx lr", "ldrb r0, [r0, #0xd4]", "bx lr", "ldrb r0, [r0, #0xd5]"]
    assert dis(0x024E31A4, 2) == ["ldrb r0, [r0, #0x92]", "bx lr"]
    # ARM-Spruenge (b/bl, alle Bedingungen) auf 0x024E3184..0x024E3188 im ganzen Code-Bereich
    hits = []
    for o in range(0, 0xB00000, 4):
        w = struct.unpack_from("<I", s230, o)[0]
        if (w >> 25) & 7 == 5 and w >> 28 != 0xF:
            off = w & 0xFFFFFF
            off -= (off & 0x800000) << 1
            t = ROM + o + 8 + off * 4
            if t in (HPKB_AT, HPKB_AT + 4):
                hits.append(ROM + o)
    assert hits == GETTER_CALLERS, [hex(x) for x in hits]
    for c in GETTER_CALLERS:
        assert dis(c, 1) == ["bl #0x24e3184"], hex(c)
    # keine Zeiger auf den Getter (vtable/Tabellen) im ganzen Image, auch nicht Thumb (|1)
    for v in (HPKB_AT, HPKB_AT | 1):
        assert s230.find(struct.pack("<I", v)) == -1, hex(v)
    # Thumb-BL/BLX auf den Getter: Halbwort-Paare F000..F7FF / F800 bzw. E800 durchsuchen
    th = []
    for o in range(0, 0xB00000, 2):
        h1, h2 = struct.unpack_from("<HH", s230, o)
        if h1 >> 11 == 0x1E and h2 >> 11 in (0x1F, 0x1D):
            s = (h1 >> 10) & 1
            j1, j2 = (h2 >> 13) & 1, (h2 >> 11) & 1
            i1, i2 = 1 - (j1 ^ s), 1 - (j2 ^ s)
            off = (s << 24) | (i1 << 23) | (i2 << 22) | ((h1 & 0x3FF) << 12) | ((h2 & 0x7FF) << 1)
            off -= (off & 0x1000000) << 1
            t = ROM + o + 4 + off
            if h2 >> 11 == 0x1D:
                t &= ~3
            if t in (HPKB_AT, HPKB_AT + 4):
                th.append(ROM + o)
    assert th == [], [hex(x) for x in th]
    # Zeilenwahl FUN_024bb1f0 und Kanteneinheit FUN_024d9d5c fragen live (0x92) mit demselben Objekt
    assert dis(0x024BB208, 1) == ["bl #0x24e31a4"] and dis(0x024D9E08, 1) == ["bl #0x24e31a4"]
    # Aenderungserkennung FUN_024bb880 laeuft im Tuning vor der Zeilenwahl und FUN_024bac88 (Kanten)
    assert dis(0x024BC2C4, 1) == ["bl #0x24bb880"] and dis(0x024BC2F4, 1) == ["bl #0x24bb1f0"] and \
        dis(0x024BC320, 1) == ["bl #0x24bac88"]
    # Slot frei
    assert set(s230[PB_ADDR - ROM:PB_ADDR - ROM + PB_SLOT]) == {0xFF}
    assert struct.unpack_from("<I", s230, FW["cfg_int"] - ROM)[0] >> 24 == 0xEA
    return "Firmware: Getter 0x024E3184 (2 Befehle), genau 3 ARM-Aufrufer (0x024bb22c/0x024bb970/0x024d9df8), keine " \
           "Thumb-Aufrufer, keine Zeiger; Live-Getter in Zeilenwahl/Kanten; Slot 0x02B3C000 frei"


def selftest_audit(pbcode, pbsym, c5code, c5sym, c5old, c5oldsym, c5peak):
    from apply_patch import PATCHES
    from capstone import Cs, CS_ARCH_ARM, CS_MODE_ARM
    md = Cs(CS_ARCH_ARM, CS_MODE_ARM)
    out = []
    assert c5old == PATCHES["C5C5"][2], "C5C5 ohne Schalter nicht mehr bytegleich"
    assert c5peak == PATCHES["C5C6"][2], "C5C6 (2.34) nicht mehr bytegleich"
    for s in C5_SYMS:
        assert c5sym[s] == c5oldsym[s], (s, hex(c5sym[s]), hex(c5oldsym[s]))
    assert Cc.B.data_blob(c5sym) == PATCHES["C5DAT5"][2]
    assert len(c5code) <= Cc.C5C_SLOT
    # C5C7 == C5C6 bis in den String-Pool (review_pkblk N3): erster Unterschied hinter dem Pool-Anfang
    pool = c5peak.find(b"FOKUSWERT LV: AUS\0")
    d = next(i for i in range(min(len(c5code), len(c5peak))) if c5code[i] != c5peak[i])
    assert 0 < pool <= d and len(c5code) == len(c5peak), (hex(pool), hex(d))
    assert all(Cc.C5C_ADDR + pool > c5sym[s] for s in C5_SYMS if s != "lvf_text"), "Code hinter dem String-Pool"
    out.append(f"C5C7 {len(c5code)} B (C5C5 {len(c5old)} B), C5C5/C5C6 bytegleich, C5C7 == C5C6 bis 0x{Cc.C5C_ADDR + d:08X} "
               f"(String-Pool ab 0x{Cc.C5C_ADDR + pool:08X}), Einsprungadressen gleich, C5DAT5 unveraendert")
    ext = set()
    code_end = pbsym["__pkb_code_end"]
    for i in md.disasm(pbcode[:code_end - PB_ADDR], PB_ADDR):
        m = i.mnemonic
        assert not m.startswith(("svc", "mcr", "mrc", "cps", "msr", "str")) or m in ("str", "strb", "strh"), (hex(i.address), m)
        if m.startswith("b") and i.op_str.startswith("#"):
            t = int(i.op_str[1:], 16)
            if not PB_ADDR <= t < code_end:
                ext.add(t)
        assert "pc" not in i.op_str or m in ("pop", "ldr") or i.op_str.startswith("pc"), (hex(i.address), m, i.op_str)
        if m.startswith("str"):
            assert "[sp" in i.op_str, (hex(i.address), m, i.op_str)            # nur Stack schreiben
    assert ext <= set(FW.values()), [hex(x) for x in ext]
    out.append(f"PKBLK {len(pbcode)} B, externe Ziele {sorted(hex(x) for x in ext)}, Speicherschreibzugriffe nur Stack")
    return "Audit: " + "; ".join(out)


def selftest_c5(e, c5sym):
    from apply_patch import PATCHES
    saved = (CP.P2_SW, CP.P2_TEXT)
    CP.P2_SW, CP.P2_TEXT = 6, CP.P2_TEXT + (TXT_BLINK,)
    try:
        ent = {"C5C5": e["C5C7"], "C5DAT5": PATCHES["C5DAT5"], **{f"HC5K{n}": PATCHES[f"HC5K{n}"] for n in "1234"}}
        r = [CP.selftest_c5_build_p2(ent, c5sym), CP.selftest_c5_event(ent, c5sym)]
    finally:
        CP.P2_SW, CP.P2_TEXT = saved
    return "\n".join("  (2.30, Zeile 6 = Bit 5 PEAKING BLINKT) " + x for x in r)


# ===========================================================================
# PKBLK im Emulator: gepatchter Getter mit echtem Blob, Firmware-Ziele als Stubs
# ===========================================================================
class Emu:
    LVP = 0x40700000
    STK = 0x40800000
    CAM = 0x40900000
    RET = 0x40A00000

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
        if a == self.RET:
            uc.emu_stop()
            return
        k = self.stubs.get(a)
        if k is None:
            if not (PB_ADDR <= a < PB_ADDR + PB_SLOT or a == HPKB_AT):
                self.stray.append(a)
                uc.emu_stop()
            return
        ret = 0
        if k == "otm":
            p = self.r("r0")
            assert self.STK - 0x400 <= p < self.STK, hex(p)                  # Puffer auf dem Stack
            self.calls.append(("otm",))
            if self.otm_ok:
                uc.mem_write(p, struct.pack("<II", 0x77, self.ms))
            ret = 0 if self.otm_ok else 0xFFFFFFEF
        elif k == "cam":
            self.calls.append(("cam",))
            ret = self.cam
        elif k == "set_get":
            assert self.r("r0") == self.cam and self.r("r1") == P2_ID
            self.calls.append(("set",))
            ret = self.bits
        elif k == "cfg_int":
            key = bytes(uc.mem_read(self.r("r0"), 16)).split(b"\0")[0].decode()
            assert key == "PEAK_BLINK" and self.r("r1") == 250, (key, self.r("r1"))
            self.calls.append(("cfg",))
            ret = self.cfg if self.cfg is not None else 250
        for n in ("r1", "r2", "r3", "ip"):
            self.w(n, 0xDEAD0000 | len(self.calls))
        self.w("r0", ret)
        self.w("pc", self.r("lr"))

    def run(self, live, peak, bits, cam, otm_ok, ms, cfg):
        uc = self.uc
        self.calls, self.stray = [], []
        self.bits, self.cam, self.otm_ok, self.ms, self.cfg = bits, cam, otm_ok, ms, cfg
        lvp = bytearray(0x100)
        lvp[0x92], lvp[0xD4] = live, peak
        uc.mem_write(self.LVP, bytes(lvp))
        sp = self.STK - 0x100
        guard = bytes(range(256)) * 2
        uc.mem_write(sp, guard)                                     # oberhalb sp: Aufrufer-Frame
        regs = {f"r{i}": 0x1000 * i + 0x41000000 for i in range(4, 12)}
        for n, v in regs.items():
            self.w(n, v)
        self.w("r0", self.LVP)
        self.w("sp", sp)
        self.w("lr", self.RET)
        uc.emu_start(HPKB_AT, self.RET, count=20000)
        assert not self.stray, [hex(x) for x in self.stray]
        assert self.r("pc") == self.RET and self.r("sp") == sp
        for n, v in regs.items():
            assert self.r(n) == v, n
        assert bytes(uc.mem_read(self.LVP, 0x100)) == bytes(lvp), "LV-Parameter veraendert"
        assert bytes(uc.mem_read(sp, 512)) == guard, "Aufrufer-Frame veraendert"
        return self.r("r0")


def ref(live, peak, bits, cam, otm_ok, ms, cfg):
    calls = []
    if not peak or not live:
        return peak, calls
    calls.append(("cam",))
    if not cam:
        return peak, calls
    calls.append(("set",))
    if not bits & MSW_BLINK:
        return peak, calls
    calls.append(("otm",))
    if not otm_ok:
        return peak, calls
    calls.append(("cfg",))
    h = 250 if cfg is None else cfg
    h = h - (1 << 32) if h >= 1 << 31 else h
    h = max(100, min(1000, h))
    return (0 if (ms // h) & 1 else peak), calls


def selftest_pkblk(img, quick):
    em = Emu(img)
    rnd = random.Random(236)
    n = off = 0
    mss = [0, 1, 249, 250, 251, 499, 500, 999, 1000, 0x7FFFFFFF, 0xFFFFFFFF, 0xFFFFFF00]
    cfgs = [None, 100, 99, 0, 0xFFFFFFFF, 1000, 1001, 333, 0x80000000]
    for live in (0, 1, 0x40):
        for peak in (0, 1, 0x80):
            for bits in (0, MSW_BLINK, 0x40, 0xFF, 0xFF ^ MSW_BLINK, MSW_BLINK | 0x80):
                for cam in (0, Emu.CAM):
                    for otm_ok in (0, 1):
                        full = live and peak and cam and bits & MSW_BLINK and otm_ok
                        for ms in (mss if full else mss[:2]):
                            for cfg in (cfgs if full else cfgs[:1]):
                                got = em.run(live, peak, bits, cam, otm_ok, ms, cfg)
                                exp, calls = ref(live, peak, bits, cam, otm_ok, ms, cfg)
                                assert got == exp, (live, peak, hex(bits), cam, otm_ok, ms, cfg, got, exp)
                                assert em.calls == calls, (em.calls, calls)
                                off += peak and not exp
                                n += 1
    for _ in range(300 if quick else 5000):
        ms, cfg = rnd.getrandbits(32), rnd.choice([None, rnd.randint(-50, 1200) & 0xFFFFFFFF])
        got = em.run(1, 1, MSW_BLINK, Emu.CAM, 1, ms, cfg)
        assert got == ref(1, 1, MSW_BLINK, Emu.CAM, 1, ms, cfg)[0], (ms, cfg, got)
        n += 1
    # Takt mit Default: 0..249 an, 250..499 aus, 500.. an
    seq = [em.run(1, 1, MSW_BLINK, Emu.CAM, 1, t, None) for t in (0, 249, 250, 499, 500)]
    assert seq == [1, 1, 0, 0, 1], seq
    return f"PKBLK: {n} Faelle ({off} 'aus'): Gate Peaking/live/Kamera/Bit 5/Uhr, Takt t/PEAK_BLINK " \
           f"(geklemmt 100..1000, ohne INI 250), sonst Originalwert; r4..r11/sp/Frame/LV-Parameter erhalten"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--quick", action="store_true")
    ap.add_argument("--entries", action="store_true")
    ap.add_argument("--check", action="store_true")
    a = ap.parse_args()
    LN.MLCODE.extend(LN.build_ml())
    pbcode, pbsym = build_pkb()
    c5code, c5sym = build_c5("C5_BLINK")
    res = entries(c5code, pbcode)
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
    c5old, c5oldsym = build_c5(None)
    c5peak, _ = build_c5("C5_PEAK")
    s230 = S230_PATH.read_bytes()
    img = image236(res)
    built = ROOT / "build/fwdc230b_dec_s236.bin"
    if built.exists():
        bd = built.read_bytes()
        diff = [i for i in range(0, 0x01000000, 4) if bd[i:i + 4] != img[i:i + 4]]
        assert [ROM + i for i in diff] in ([], [0x020001F0]), [hex(ROM + i) for i in diff[:8]]
        print("Image: Emulator-Image == build/fwdc230b_dec_s236.bin (ausser Ausgleichswort 0x020001F0)")
    print(selftest_fw(s230))
    print(selftest_audit(pbcode, pbsym, c5code, c5sym, c5old, c5oldsym, c5peak))
    print(selftest_c5(res, c5sym))
    print(selftest_pkblk(img, a.quick))
    print(f"C5C7 {len(c5code)} B, PKBLK {len(pbcode)} B @0x{PB_ADDR:08X}; Selbsttests 2.36 OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
