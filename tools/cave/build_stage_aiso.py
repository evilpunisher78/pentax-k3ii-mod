#!/usr/bin/env python3
"""
build_stage_aiso.py — Stufe 2.02 Auto-ISO-Mindestzeit (Basis 2.00, Rueckweg 2.03). Notiz: notes/stage_aiso.md.
Quelle tools/mod/mod_aiso.c + mod_aiso.ld. Image 2.02 = s200 + MAISO + HAISO + Version.

  MAISO  C-Blob 0x02AF5000 (Slot 0x800): Schwelle "langsamste Zeit vor ISO-Anhebung" je Stellung Slow/Standard/Fast
         (Setting 0x74) nach Regel aus MODCFG.INI (AISO_SLOW/AISO_STD/AISO_FAST = FW | 1/N | kXF, AISO = 0 aus);
         manuelle Objektive mit SR-Brennweite (Setting 0x94).
  HAISO  0x0250494C: b 0x025047f0 -> b MAISO (Tail-Call am Ende von FUN_02504904).

  PYTHONPATH=build/pytools:build/pylib python3 tools/cave/build_stage_aiso.py [--quick|--entries|--check]
"""
import argparse, math, re, struct, sys, tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT / "tools/cave"))
sys.path.insert(0, str(ROOT / "tools"))
import build_stage12 as s12                     # noqa: E402
import build_stage_eye2 as e2                   # noqa: E402
import build_stage_hpdiag as H                  # noqa: E402

ROM = 0x02000000
DEC = (ROOT / "build/fwdc230b_dec.bin").read_bytes()
MOD_DIR = ROOT / "tools/mod"
MA_ADDR, MA_SLOT = 0x02AF5000, 0x800
HOOK, HOOK_ORIG, ORIG = 0x0250494C, bytes.fromhex("a7ffffea"), 0x025047F0
FW = dict(orig=ORIG, cam=0x026F1708, set=0x026F1A50, fl=0x026C6C38, cfg=0x02AF240C)
FOCAL = 0x02A56196
FOCAL_MM = struct.unpack_from("<38H", DEC, FOCAL - ROM)
S200_PATH = ROOT / "build/fwdc230b_dec_s200.bin"
VERSIONS = {202: "2.00 + Auto-ISO-Mindestzeit je Slow/Standard/Fast aus MODCFG.INI, manuelle Objektive mit SR-Brennweite "
                 "(MAISO/HAISO)",
            203: "Rollback 13r nach Stufe 2.02"}
DESC_MAISO = ("C-Blob 2.02 (zig, tools/mod/mod_aiso.c): Auto-ISO-Schwelle (langsamste Zeit vor ISO-Anhebung) je Stellung "
              "Setting 0x74 nach AISO_SLOW/AISO_STD/AISO_FAST aus MODCFG.INI (FW | 1/N | kXF, AISO=0 aus; Getter MODC2 "
              "+0xC); ohne Brennweitendaten (Merker X+0xb8/+0xc1 wie FUN_026c6c38) SR-Brennweite Setting 0x94; "
              "sonst Original 0x025047F0")
DESC_HAISO = ("FUN_02504904 Tail-Call: b 0x025047f0 -> b MAISO 0x02AF5000 (Auto-ISO-Schwelle, r0 = this, Ergebnis sxth "
              "wie Original)")


def build(defs=()):
    v = e2.zig("version", capture=True).stdout.strip()
    assert v == e2.ZIG_VERSION, f"zig {v} != {e2.ZIG_VERSION}"
    elf = Path(tempfile.mkdtemp()) / "maiso.elf"
    e2.zig("cc", *e2.CFLAGS, "-Os", "-g", *defs, str(MOD_DIR / "mod_aiso.c"), "-o", str(elf), "-T",
           str(MOD_DIR / "mod_aiso.ld"), "-Wl,--gc-sections", "-Wl,--entry=ma_entry", capture=True)
    code, sym = H._text(elf.read_bytes(), MA_ADDR)
    assert sym["ma_entry"] == MA_ADDR and len(code) <= MA_SLOT and len(code) % 4 == 0, (hex(sym["ma_entry"]), len(code))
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
    e = {"MAISO": (MA_ADDR, b"\xff" * len(code), code, DESC_MAISO),
         "HAISO": (HOOK, HOOK_ORIG, s12.asm(f"b {MA_ADDR:#x}", HOOK), DESC_HAISO)}
    e.update(version_entries())
    return e


def image202(e):
    assert S200_PATH.exists(), "build/fwdc230b_dec_s200.bin fehlt: python3 tools/build_all.py --only 200"
    d = bytearray(S200_PATH.read_bytes())
    for k in ("MAISO", "HAISO"):
        a, o, n, _ = e[k]
        assert bytes(d[a - ROM:a - ROM + len(o)]) == o, f"s200: {k} belegt"
        d[a - ROM:a - ROM + len(n)] = n
    for k in ("VN202A", "VN202B", "V202A", "V202B"):
        a, o, n, _ = e[k]
        assert bytes(d[a - ROM:a - ROM + len(n)]) in (bytes([0, 2]), b"2.00"), f"s200: {k}"
        d[a - ROM:a - ROM + len(n)] = n
    return bytes(d)


# ===========================================================================
# Firmware-Fakten
# ===========================================================================
def dis(a, n):
    return [f"{i.mnemonic} {i.op_str}" for i in s12.dis(DEC[a - ROM:a - ROM + n], a)]


def selftest_fw():
    assert DEC[HOOK - ROM:HOOK - ROM + 4] == HOOK_ORIG and s12.branch_target(HOOK_ORIG, HOOK)[0] == ORIG, "Hook"
    assert dis(HOOK - 8, 12) == ["mov r0, r5", "pop {r4, r5, r6, lr}", "b #0x25047f0"], "Tail-Call mit r0 = this, lr = Aufrufer"
    f = dis(ORIG, 0x114)
    for s in ("mov r1, #0x74", "bl #0x26f1a50", "bl #0x26f1708", "ldr r0, [r6, #0xc]", "bl #0x26c6f34",
              "sub r0, r0, #8", "cmp r4, #0xff", "subeq r0, r0, #8", "cmp r4, #1", "addeq r0, r0, #8"):
        assert s in f, s
    i = f.index("bl #0x26c6f34")
    assert f[i:i + 11] == ["bl #0x26c6f34", "sub r0, r0, #8", "sxth r0, r0", "cmp r4, #0xff", "subeq r0, r0, #8",
                           "beq #0x25048fc", "cmp r4, #1", "addeq r0, r0, #8", "popne {r4, r5, r6, pc}",
                           "sxth r0, r0", "pop {r4, r5, r6, pc}"], f[i:i + 11]
    assert dis(0x026C6F34, 0x34) == ["push {r4, lr}", "mov r4, r0", "bl #0x26c6c38", "uxth r0, r0", "mov r1, #0x60",
                                     "ldrsh r3, [r4, #0x3c]", "ldrsh r2, [r4, #0x48]", "add r0, r0, r0, lsl #1",
                                     "add r0, r1, r0, lsr #2", "sxth r1, r0", "mov r0, r4", "pop {r4, lr}",
                                     "b #0x26c67d0"], "FUN_026c6f34"
    assert dis(0x026C67D0, 24) == ["cmp r1, r2", "mov r0, r1", "movlt r0, r2", "cmp r0, r3", "movgt r0, r3", "bx lr"]
    assert dis(FW["set"], 12) == ["ldr r0, [r0, #0xc]", "mov r2, #0xff", "b #0x2701ef4"], "Setting-Getter"
    # "ohne Brennweitendaten" wie FUN_026c6c38: X = *(ctx+4); X+0xc1 -> eigener Zweig, sonst X+0xb8, sonst r4 = 0x30
    fl = dis(0x026C6CB8, 0x40)
    assert fl[:5] == ["ldr r0, [r6, #4]", "mov r4, #0x30", "bl #0x2834984", "cmp r0, #0", "beq #0x26c6ce4"], fl
    assert fl[10] == "b #0x26c6d40" and fl[11:15] == ["ldr r0, [r6, #4]", "bl #0x2560b54", "cmp r0, #0", "beq #0x26c6d44"], fl
    assert dis(0x02834984, 8) == ["ldrb r0, [r0, #0xc1]", "bx lr"] and dis(0x02560B54, 8) == ["ldrb r0, [r0, #0xb8]", "bx lr"]
    assert dis(0x026C6D40, 0x10) == ["sxth r4, r0", "mov r0, r4", "strh r4, [r6, #0x54]", "pop {r4, r5, r6, pc}"]
    assert dis(0x026C6C38, 8) == ["push {r4, r5, r6, lr}", "mov r6, r0"], "FLcode: r6 = ctx"
    assert dis(0x026EEC70, 12)[1:] == ["add r0, r0, r1, lsl #1", "ldrh r0, [r0]"] and \
        struct.unpack_from("<I", DEC, 0x026EEC70 + 8 + 0x524 - ROM)[0] == FOCAL, "Tabelle SR-Brennweite"
    assert FOCAL_MM[0] == 8 and FOCAL_MM[12] == 50 and len(FOCAL_MM) == 38 and list(FOCAL_MM) == sorted(FOCAL_MM)
    assert DEC[MA_ADDR - ROM:MA_ADDR - ROM + MA_SLOT] == b"\xff" * MA_SLOT, "Cave belegt"
    from apply_patch import PATCHES
    for k, (a, _, n, _) in PATCHES.items():
        if k in ("MAISO", "HAISO"):
            continue
        assert a + len(n) <= MA_ADDR or MA_ADDR + MA_SLOT <= a, k
        assert a + len(n) <= HOOK or HOOK + 4 <= a, f"Hook von {k} belegt"
    src = (MOD_DIR / "mod_aiso.ld").read_text()
    for k, nm in (("orig", "fw_aiso_orig"), ("cam", "fw_cam"), ("set", "fw_set_get"), ("fl", "fw_flcode"),
                  ("cfg", "mod_cfg_str")):
        assert int(re.search(rf"{nm}\s*=\s*(0x[0-9A-Fa-f]+)", src).group(1), 16) == FW[k], k
    assert int(re.search(r"fw_focal_mm\s*=\s*(0x[0-9A-Fa-f]+)", src).group(1), 16) == FOCAL
    mc = (MOD_DIR / "mod_cfgd.c").read_text()
    assert re.search(r'"    b     mod_boot_load\\n"\s*"    b     mod_log\\n"\s*"    b     mod_cfg_int\\n"\s*"    b     mod_cfg_str\\n"', mc), \
        "Getter-Adresse == MODC2-Sprungtabelle +0xC"
    return "Firmware: Hook = Tail-Call (r0 = this), FUN_025047f0 Slow/Fast-Arithmetik, FUN_026c6f34/clamp, Setting-Getter, " \
           "SR-Tabelle 0x02A56196 (38 Werte 8..2000 mm), Merker X+0xc1/X+0xb8 wie FUN_026c6c38, Cave/Hook frei, " \
           "Adressen == mod_aiso.ld, Getter == MODC2 +0xC"


def selftest_audit(code, sym):
    a = H.audit(code, MA_ADDR, sym["__ma_code_end"], set(FW.values()), name="MAISO")
    assert code[:4] == s12.asm(f"b {sym['ma_thresh']:#x}", MA_ADDR), "Einsprung"
    return f"Audit: {a['insn']} Befehle, max sub sp {a['maxsub']}, externe Ziele = {len(FW)} (Original, Singleton, Setting, " \
           f"FLcode, mod_cfg_str)"


# ===========================================================================
# Referenz
# ===========================================================================
def r8(x):
    """round(8*log2(x)) mit Halbschritt nach oben (wie l8: Grenzen 2^((2k+1)/16))."""
    return math.floor(8 * math.log2(x) + 0.5)


def near_tie(x):
    v = 8 * math.log2(x) + 0.5
    return abs(v - round(v)) < 1e-6


def ref_fw(fl, lo, hi, s74):
    """FUN_026c6f34 + 0x025048DC..: sxth(clamp(0x60 + fl*3/4)) - 8, Slow -8, Fast +8."""
    def sx(v):
        v &= 0xFFFF
        return v - 0x10000 if v & 0x8000 else v
    t = sx(0x60 + ((fl * 3) >> 2))
    t = max(t, lo)
    t = min(t, hi)
    t = sx(t - 8)
    if s74 == 0xFF:
        t = sx(t - 8)
    elif s74 == 1:
        t = sx(t + 8)
    return t


def parse_ref(s):
    """None = FW, ('N', n), ('K', k10)"""
    m = re.fullmatch(r"1/(\d+)", s)
    if m:
        n = int(m.group(1))
        return ("N", n) if 1 <= n <= 8000 and len(m.group(1)) <= 7 else None
    m = re.fullmatch(r"(\d+)(?:[.,](\d))?[xX]?[fF]", s)
    if m:
        k = int(m.group(1)) * 10 + int(m.group(2) or 0)
        return ("K", k) if 1 <= k <= 100 and len(m.group(1)) <= 4 else None
    return None


# ===========================================================================
# Emulator
# ===========================================================================
class Emu:
    SP0, SELF, CTX, CAM, X = 0x40F0F000, 0x40500000, 0x40500100, 0x40500200, 0x40500300
    RET = 0x02FFFFF0
    ORIG_RET = 0x5A5

    def __init__(self, code):
        from unicorn import Uc, UC_ARCH_ARM, UC_MODE_ARM, UC_HOOK_CODE
        from unicorn import arm_const as A
        self.A = A
        uc = self.uc = Uc(UC_ARCH_ARM, UC_MODE_ARM)
        uc.mem_map(ROM, 0x01000000)
        uc.mem_write(ROM, DEC[:0x01000000])
        uc.mem_write(MA_ADDR, code)
        uc.mem_map(0x40400000, 0x200000)
        uc.mem_map(0x40F00000, 0x10000)
        uc.mem_write(self.RET, bytes.fromhex("feffffea"))
        fw_at = {v: k for k, v in FW.items()}
        for a in fw_at:
            uc.mem_write(a, bytes.fromhex("1eff2fe1"))
        uc.hook_add(UC_HOOK_CODE, self._fw, begin=min(fw_at), end=max(fw_at))
        self.fw_at = fw_at
        self.reset()

    def reset(self, s74=0, lens=5, fl=0x30, focal=12, cfg=None, lo=0x1C, hi=0xAC, cam=None, ctx=None, x=None, flags=None):
        self.s74, self.lens, self.fl, self.focal = s74, lens, fl, focal
        # Merker wie FUN_024ead64: Typ 3..8 -> +0xb8, 7/8 -> +0xc1 (feas_autoiso 6.4); flags = (b8, c1) ueberschreibt
        b8, c1 = flags if flags is not None else (int(3 <= lens <= 8), int(lens in (7, 8)))
        self.uc.mem_write(self.X + 0xB8, bytes([b8]))
        self.uc.mem_write(self.X + 0xC1, bytes([c1]))
        self.uc.mem_write(self.CTX + 4, struct.pack("<I", self.X if x is None else x))
        self.cfg = dict(cfg or {})
        self.cam = self.CAM if cam is None else cam
        self.uc.mem_write(self.SELF + 0xC, struct.pack("<I", self.CTX if ctx is None else ctx))
        self.uc.mem_write(self.CTX + 0x48, struct.pack("<h", lo))
        self.uc.mem_write(self.CTX + 0x3C, struct.pack("<h", hi))
        self.calls = []
        self.depth = 0
        self.dk = getattr(self, "dk", {})

    def r(self, n):
        return self.uc.reg_read(getattr(self.A, f"UC_ARM_REG_{n.upper()}"))

    def w(self, n, v):
        self.uc.reg_write(getattr(self.A, f"UC_ARM_REG_{n.upper()}"), v & 0xFFFFFFFF)

    def _fw(self, uc, a, size, _):
        k = self.fw_at.get(a)
        if k is None:
            return
        self.depth = max(self.depth, self.SP0 - self.r("sp"))
        self.dk[k] = max(self.dk.get(k, 0), self.SP0 - self.r("sp"))
        ret = 0
        if k == "orig":
            assert self.r("r0") == self.SELF
            self.calls.append(("orig",))
            ret = self.ORIG_RET
        elif k == "cam":
            ret = self.cam
        elif k == "set":
            assert self.r("r0") == self.CAM
            i = self.r("r1")
            self.calls.append(("set", i))
            ret = {0x74: self.s74, 0x94: self.focal}[i]
        elif k == "fl":
            assert self.r("r0") == self.CTX
            self.calls.append(("fl",))
            ret = self.fl
        elif k == "cfg":
            key = bytes(uc.mem_read(self.r("r0"), 24)).split(b"\0")[0].decode()
            out, n = self.r("r1"), self.r("r2")
            self.calls.append(("cfg", key))
            v = self.cfg.get(key)
            if v is None:
                ret = 0xFFFFFFFF
            else:
                b = v.encode()[:n - 1]
                uc.mem_write(out, b + b"\0")
                ret = len(b)
        self.w("r0", ret)
        self.w("pc", self.r("lr"))

    def run(self):
        self.w("r0", self.SELF)
        saved = {n: 0x11110000 + i for i, n in enumerate(("r4", "r5", "r6", "r7", "r8", "r9", "r10", "r11"))}
        for n, v in saved.items():
            self.w(n, v)
        self.w("sp", self.SP0)
        self.w("lr", self.RET)
        self.uc.emu_start(MA_ADDR, self.RET, count=200_000)
        assert self.r("pc") == self.RET and self.r("sp") == self.SP0, "Ruecksprung/sp"
        for n, v in saved.items():
            assert self.r(n) == v, f"{n} zerstoert"
        v = self.r("r0")
        return v - (1 << 32) if v & 0x80000000 else v


def trim(v):
    """Wert wie get_val: None ohne Eintrag, sonst bis vor das erste Leerzeichen/Tab/#/;"""
    if v is None:
        return None
    v = v.encode()[:31].decode()
    return re.split(r"[ \t#;]", v, maxsplit=1)[0]


def expect(s74, lens, fl, focal, cfg, lo, hi, defaults=("FW", "FW", "FW")):
    """-> ('orig',) oder Tv-Wert"""
    if trim(cfg.get("AISO")) == "0":
        return "orig"
    key = {0xFF: "AISO_SLOW", 1: "AISO_FAST"}.get(s74, "AISO_STD")
    dflt = {0xFF: defaults[0], 1: defaults[2]}.get(s74, defaults[1])
    v = trim(cfg.get(key))
    s = v if v else dflt
    rule = parse_ref(s)
    manual = not 3 <= lens <= 8
    if rule is None and not manual:
        return "orig"
    if not manual and not 0x19 <= fl & 0xFFFF <= 0x59:          # unplausibler FLcode -> wie ohne Daten
        manual = True
    f = (r8(FOCAL_MM[focal]) + 1 if focal < 38 else 0x30) if manual else fl & 0xFFFF
    if rule is None:
        return ref_fw(f, lo, hi, s74)
    t = 68 + r8(rule[1]) if rule[0] == "N" else 68 + (f - 1) + r8(rule[1] / 10)
    return min(max(t, lo), hi)


def check(e, **kw):
    cfg = kw.get("cfg", {})
    e.reset(**kw)
    got = e.run()
    exp = expect(kw.get("s74", 0), kw.get("lens", 5), kw.get("fl", 0x30), kw.get("focal", 12), cfg, kw.get("lo", 0x1C),
                 kw.get("hi", 0xAC))
    if exp == "orig":
        assert got == Emu.ORIG_RET and e.calls.count(("orig",)) == 1, (kw, got, e.calls)
    else:
        assert got == exp and ("orig",) not in e.calls, (kw, got, exp, e.calls)
    return got


def selftest_fixed(e, quick):
    n = 0
    rng = range(1, 8001) if not quick else list(range(1, 300)) + list(range(7900, 8001))
    for N in rng:
        if near_tie(N):
            continue
        check(e, cfg={"AISO_STD": f"1/{N}"})
        n += 1
    for bad in ("1/0", "1/8001", "1/", "1/12a", "1/-5", "2/250", "1/99999999999"):
        check(e, cfg={"AISO_STD": bad})
        n += 1
    return f"feste Zeit 1/N: {n} Faelle (N = 1..8000 exakt round(8*log2 N) + 68, ungueltig -> Firmware)"


def selftest_factor(e, quick):
    n = 0
    for k10 in range(1, 101):
        for fl in ((0x18, 0x29, 0x31, 0x39, 0x41, 0x49, 0x51) if quick else range(0x10, 0x60, 3)):
            if near_tie(k10 / 10):
                continue
            s = f"{k10 // 10}.{k10 % 10}XF" if k10 % 10 else f"{k10 // 10}XF"
            check(e, cfg={"AISO_FAST": s}, s74=1, fl=fl)
            n += 1
    for s in ("2F", "2xf", "1,5XF", "0.5xF", "10XF", "0XF", "10.1XF", "11XF", "2.XF", "2.55XF", "X F", "2X", "XF", "FW",
              "fw", ""):
        check(e, cfg={"AISO_FAST": s}, s74=1, fl=0x30)
        n += 1
    return f"Faktor k*f: {n} Faelle (k = 0.1..10, FLcode der Firmware, ungueltig -> Firmware)"


def selftest_manual(e):
    n = 0
    for idx in range(0, 40):
        for s74 in (0xFF, 0, 1):
            for cfg in ({}, {"AISO_SLOW": "1XF", "AISO_STD": "1.5XF", "AISO_FAST": "3XF"}):
                if idx < 38 and near_tie(FOCAL_MM[idx]):
                    continue
                got = check(e, lens=(0, 1, 2, 9)[idx % 4], s74=s74, focal=idx, cfg=cfg, fl=0x77)
                assert ("fl",) not in e.calls and ("set", 0x94) in e.calls
                n += 1
    # Firmware ohne Objektivdaten (FLcode 0x30) vs. SR 50 mm: Standard 1/128 -> 1/99 (Tabelle feas_autoiso.md)
    e.reset(lens=0, focal=12)
    assert e.run() == ref_fw(r8(50) + 1, 0x1C, 0xAC, 0)
    return f"manuelles Objektiv: {n} Faelle (SR-Index 0..39, Merker aus, ohne/mit Regeln; FLcode der Firmware nie gerufen)"


def selftest_dispatch(e):
    n = 0
    for s74 in (0xFF, 0, 1, 2, 0x80):
        for lens in (3, 5, 8):
            e.reset(s74=s74, lens=lens)                      # Objektiv mit Daten, keine INI -> Original unveraendert
            assert e.run() == Emu.ORIG_RET and e.calls[-1] == ("orig",)
            key = {0xFF: "AISO_SLOW", 1: "AISO_FAST"}.get(s74, "AISO_STD")
            assert ("cfg", key) in e.calls and ("fl",) not in e.calls
            n += 1
    for cfg in ({"AISO": "0", "AISO_STD": "1/500"}, {"AISO": "0"}):
        for lens in (0, 5):
            e.reset(cfg=cfg, lens=lens)
            assert e.run() == Emu.ORIG_RET and e.calls == [("cfg", "AISO"), ("orig",)], e.calls
            n += 1
    e.reset(cfg={"AISO": "1", "AISO_STD": "1/500"})
    assert e.run() == 68 + r8(500)
    n += 1
    for cam in (0, 0x40500202, 0x02000000, 0xC0000000):    # Singleton unplausibel -> Original
        e.reset(cam=cam, cfg={"AISO_STD": "1/500"})
        assert e.run() == Emu.ORIG_RET
        n += 1
    for ctx in (0, 0x40500101, 0x01000000):                # Kontext unplausibel -> Original
        e.reset(ctx=ctx, cfg={"AISO_STD": "1/500"})
        assert e.run() == Emu.ORIG_RET
        n += 1
    for x in (0, 0x40500302, 0x02000000, 0xFFFFFF40):       # X = *(ctx+4) unplausibel -> Original
        for lens in (0, 5):
            e.reset(x=x, lens=lens, cfg={"AISO_STD": "1/500"})
            assert e.run() == Emu.ORIG_RET and ("fl",) not in e.calls
            n += 1
    for (b8, c1), man in (((0, 0), 1), ((1, 0), 0), ((0, 1), 0), ((1, 1), 0), ((2, 0), 0), ((0, 0xFF), 0)):
        e.reset(flags=(b8, c1), cfg={"AISO_STD": "1XF"}, fl=0x41, focal=12)   # Merker genau wie FUN_026c6c38
        f = r8(50) + 1 if man else 0x41
        assert e.run() == min(max(68 + (f - 1), 0x1C), 0xAC) and (("fl",) in e.calls) != bool(man), (b8, c1)
        n += 1
    for lo, hi in ((0x1C, 0xAC), (0x80, 0xAC), (0x1C, 0x60), (0x6C, 0x7C), (0x90, 0x90)):   # Grenzen ctx+0x48/+0x3c
        for s in ("1/30", "1/250", "1/8000", "1/1", "4XF"):
            check(e, cfg={"AISO_STD": s}, lo=lo, hi=hi, fl=0x40)
            n += 1
        for s74 in (0xFF, 0, 1):
            check(e, lens=1, s74=s74, lo=lo, hi=hi)
            n += 1
    long = "1/" + "1" * 29                                 # 31 Zeichen (Hoechstlaenge der INI) -> ungueltig -> FW
    check(e, cfg={"AISO_STD": long})
    n += 1
    # review_aiso M1: Kommentar/Leerzeichen hinter dem Wert
    for v in ("1/500 # x", "1/500\t;x", "1.5XF;", "1.5XF #", "2XF  ", "1/500#", " 1/500", "1 / 500", "#1/500", "FW # x"):
        for lens in (0, 5):
            check(e, cfg={"AISO_STD": v}, lens=lens, fl=0x31)
            n += 1
    for a in ("0", "0 # aus", "0;", "0\t", "00", "0x0", "1", " 0", "", "O"):
        for lens in (0, 5):
            check(e, cfg={"AISO": a, "AISO_STD": "1/500"}, lens=lens)
            n += 1
    # review_aiso N2: FLcode-Randwerte (Objektiv mit Daten) -> ausserhalb [0x19, 0x59] SR-Brennweite
    for fl in (0, 1, 0x18, 0x19, 0x30, 0x59, 0x5A, 0x7FFF, 0x8000, 0xFFFF, 0x10019):
        for v in ("1.5XF", "1/250", "FW"):
            got = check(e, cfg={"AISO_STD": v}, lens=5, fl=fl, focal=20)
            n += 1
    return f"Ablauf: {n} Faelle (Stellungen, Objektiv mit Daten ohne INI = Original, AISO=0, Zeiger, Grenzen, Puffer)"


def selftest_fwformula():
    """FUN_026c6f34 + Clamp im Emulator (FUN_026c6c38 gestubbt) == ref_fw ohne den -8/+-8-Teil."""
    from unicorn import Uc, UC_ARCH_ARM, UC_MODE_ARM, UC_HOOK_CODE
    from unicorn import arm_const as A
    uc = Uc(UC_ARCH_ARM, UC_MODE_ARM)
    uc.mem_map(ROM, 0x01000000)
    uc.mem_write(ROM, DEC[:0x01000000])
    uc.mem_map(0x40F00000, 0x10000)
    uc.mem_write(0x02FFFFF0, bytes.fromhex("feffffea"))
    st = {"fl": 0}

    def on(u, a, s, _):
        u.reg_write(A.UC_ARM_REG_R0, st["fl"])
        u.reg_write(A.UC_ARM_REG_PC, u.reg_read(A.UC_ARM_REG_LR))
    uc.hook_add(UC_HOOK_CODE, on, begin=0x026C6C38, end=0x026C6C38)
    n = 0
    for fl in list(range(0, 0x100, 3)) + [0x30, 0xFFFF, 0x8000]:
        for lo, hi in ((0x1C, 0xAC), (0x80, 0xAC), (0x1C, 0x60), (0x6C, 0x7C)):
            uc.mem_write(0x40F08000 + 0x48, struct.pack("<h", lo))
            uc.mem_write(0x40F08000 + 0x3C, struct.pack("<h", hi))
            st["fl"] = fl
            uc.reg_write(A.UC_ARM_REG_R0, 0x40F08000)
            uc.reg_write(A.UC_ARM_REG_SP, 0x40F0F000)
            uc.reg_write(A.UC_ARM_REG_LR, 0x02FFFFF0)
            uc.emu_start(0x026C6F34, 0x02FFFFF0, count=1000)
            got = uc.reg_read(A.UC_ARM_REG_R0)
            got = got - (1 << 32) if got & 0x80000000 else got
            assert got == ref_fw(fl, lo, hi, 0) + 8, (fl, lo, hi, got)
            n += 1
    return f"Firmware-Formel: FUN_026c6f34 im Emulator == Referenz ({n} Faelle) -> Regel FW fuer manuelle Objektive exakt"


def selftest_integration(img, code):
    """MAISO im s202-Image mit dem echten MODC2 (Block aus mod_boot_load mit echter INI) statt gestubbtem Getter."""
    import build_stage_cfg as CFG
    assert img[MA_ADDR - ROM:MA_ADDR - ROM + len(code)] == code
    assert img[HOOK - ROM:HOOK - ROM + 4] == s12.asm(f"b {MA_ADDR:#x}", HOOK)
    n = 0
    cases = [
        (b"AISO_STD = 1/500\n", dict(s74=0, lens=5), 68 + r8(500)),
        (b"AISO_SLOW = 1XF\nAISO_STD = 1.5XF\nAISO_FAST = 1/250\n", dict(s74=0xFF, lens=5, fl=0x41), 68 + 0x40),
        (b"AISO_SLOW = 1XF\nAISO_STD = 1.5XF\nAISO_FAST = 1/250\n", dict(s74=1, lens=5), 68 + r8(250)),
        (b"AISO_STD = 1.5XF\n", dict(s74=0, lens=0, focal=12), 68 + r8(50) + r8(1.5)),
        (b"AISO = 0\nAISO_STD = 1/500\n", dict(s74=0, lens=0), "orig"),
        (b"LOG=0\n", dict(s74=0, lens=5), "orig"),
        (b"aiso_std = 1/30\n", dict(s74=0, lens=5), 68 + r8(30)),                 # Schluessel ohne Gross/Klein
        (b"AISO_STD = 1/50000\n", dict(s74=0, lens=5), "orig"),
        (None, dict(s74=0, lens=5), "orig"),                                    # keine INI -> kein Block
        (None, dict(s74=0, lens=0, focal=12), ref_fw(r8(50) + 1, 0x1C, 0xAC, 0)),
        (b"AISO_STD = 1/500 # fest\n", dict(s74=0, lens=5), 68 + r8(500)),
        (b"AISO_STD = 1.5XF ; Kleinbild\n", dict(s74=0, lens=0, focal=12), 68 + r8(50) + r8(1.5)),
        (b"AISO = 0 # aus\nAISO_STD = 1/500\n", dict(s74=0, lens=5), "orig"),
    ]
    for ini, kw, exp in cases:
        sy = CFG.Sys(img)
        if ini is not None:
            sy.files["D:\\MODCFG.INI"] = bytearray(ini)
        st = sy.load()
        assert st == ("N" if ini is None else "O"), (ini, st)
        uc = sy.uc
        e = Emu.__new__(Emu)                                        # MAISO-Modell auf der Sys-Instanz, Getter echt
        from unicorn import arm_const as A, UC_HOOK_CODE
        e.A, e.uc = A, uc
        uc.mem_map(0x40500000, 0x1000)
        fw_at = {v: k for k, v in FW.items() if k != "cfg"}
        for a in fw_at:
            uc.mem_write(a, bytes.fromhex("1eff2fe1"))
        e.fw_at = fw_at
        uc.hook_add(UC_HOOK_CODE, e._fw, begin=min(fw_at), end=max(fw_at))
        e.reset(**kw)
        uc.mem_write(Emu.RET, bytes.fromhex("feffffea"))
        got = e.run()
        if exp == "orig":
            assert got == Emu.ORIG_RET and e.calls.count(("orig",)) == 1, (ini, kw, got, e.calls)
        else:
            assert got == exp and ("orig",) not in e.calls, (ini, kw, got, exp, e.calls)
        assert sy.irq == 0 and not sy.handles
        n += 1
    return f"Integration: {n} Faelle MAISO im Image 2.02 mit echtem MODC2-Getter (INI geladen per mod_boot_load / keine INI)"


def table():
    rows = []
    for f in (16, 24, 35, 50, 85, 135, 300):
        fl = r8(f) + 1
        fw = [ref_fw(fl, 0x1C, 0xAC, s) for s in (0xFF, 0, 1)]
        k = [68 + (fl - 1) + r8(x) for x in (1, 1.5, 2)]
        t = lambda v: f"1/{2 ** ((v - 68) / 8):.0f}"
        rows.append(f"  {f:4d} mm  FW Slow/Std/Fast {t(fw[0]):>7} {t(fw[1]):>7} {t(fw[2]):>7}   1XF {t(k[0]):>7}  "
                    f"1.5XF {t(k[1]):>7}  2XF {t(k[2]):>7}")
    return "Beispiele (Tv8 -> Zeit):\n" + "\n".join(rows)


def main():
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
    img = image202(res)
    built = ROOT / "build/fwdc230b_dec_s202.bin"
    if built.exists():                              # Emulator-Image == apply_patch-Image (bis aufs Ausgleichswort)
        bd = built.read_bytes()
        diff = [i for i in range(0, 0x01000000, 4) if bd[i:i + 4] != img[i:i + 4]]
        assert [ROM + i for i in diff] in ([], [0x020001F0]), [hex(ROM + i) for i in diff[:8]]
        print("Image: Emulator-Image == build/fwdc230b_dec_s202.bin (ausser Ausgleichswort 0x020001F0)")
    print(selftest_fw())
    print(selftest_audit(code, sym))
    print(selftest_fwformula())
    e = Emu(code)
    print(selftest_dispatch(e))
    print(selftest_manual(e))
    print(selftest_fixed(e, a.quick))
    print(selftest_factor(e, a.quick))
    print(f"Stack: max {e.depth} B an Firmware-Aufrufen (AE-Task; Original: 16 B an Setting, 24 B an FLcode); je Ziel " +
          ", ".join(f"{k} {v}" for k, v in sorted(e.dk.items())))
    print(selftest_integration(img, code))
    print(table())
    print(f"MAISO: {len(code)} B @0x{MA_ADDR:08X} (Slot {MA_SLOT:#x}); Selbsttests 2.02 OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
