#!/usr/bin/env python3
"""
build_stage_lvinfo.py — Stufe 2.26 "lvinfo" (LV-Infozeilen: Profilname, Zeitwarnung, Fokus-Messwert; Diagnose wie 2.24),
Basis 2.10, Rueckweg 2.27. Notiz: notes/stage_lvinfo.md. Quelle tools/mod/mod_lvinfo.c (+ .ld).
Image 2.26 = s210 mit HLVF5 statt HLVF2 + MLVL + HPER4/HETA4/HETB4/HFWI2 (Stellen wie HPER3/HETA3/HETB3/HFWI) + Version.

  MLVL   C-Blob 0x02B2A000 (Slot 0x4000): +0 lvi_stub, +4 hper_stub, +8 heta_stub, +0xC hetb_stub, +0x10 hfwi_stub.
  HLVF5  0x0230CDDC: beq 0x0230cef4 -> beq MLVL+0 (LVPROF/LVWARN/LVFOCUS alle aus: bitgleich weiter nach lvf_stub/C5C4).

  PYTHONPATH=build/pytools:build/pylib python3 tools/cave/build_stage_lvinfo.py [--quick|--entries|--check]
"""
import argparse, math, random, re, struct, sys, tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT / "tools/cave"))
sys.path.insert(0, str(ROOT / "tools"))
import build_stage12 as s12                     # noqa: E402
import build_stage_eye2 as e2                   # noqa: E402
import build_stage_hpdiag as H                  # noqa: E402
import build_stage_lvdiag as L                  # noqa: E402
import build_stage_lvlog as G                   # noqa: E402
import build_stage_lvdiag2 as D2                # noqa: E402

ROM, M32 = 0x02000000, 0xFFFFFFFF
DEC = L.DEC
MOD_DIR = ROOT / "tools/mod"
LV_ADDR, LV_SLOT = 0x02B2A000, 0x4000
LVL_MAGIC = 0x314C564C
FW = dict(D2.FW, cfg_str=0x02AF240C, mlens=0x02AF5804, find=0x026D60E8, set_text=0x0270B4BC, lv_low=0x026F7214,
          cam=0x026F1708, set_cur=0x026F1A50, focal100=0x026FC290)
LDNAME = dict(D2.LDNAME, cfg_str="mod_cfg_str", mlens="mlens_label", find="fw_find", set_text="fw_set_text",
              lv_low="fw_lv_low", cam="fw_cam", set_cur="fw_set_cur", focal100="fw_focal100")
JUMPS = dict(lvf_stub=0x02AF0EEC, lv_ret=0x0230CEE4)          # Spruenge (kein Aufruf)
FOCAL_TAB = 0x02A56196
FOCAL = (8, 10, 12, 15, 18, 20, 24, 28, 30, 35, 40, 45, 50, 55, 65, 70, 75, 85, 100, 120, 135, 150, 180, 200, 250, 300, 350,
         400, 450, 500, 550, 600, 700, 800, 1000, 1200, 1600, 2000)
NEW = ("MLVL", "HLVF5", "HPER4", "HETA4", "HETB4", "HFWI2")
LDISP = 26
VERSIONS = {226: "2.10 + LV-Infozeilen (LVPROF Profilname, LVWARN Zeitwarnung, LVFOCUS Fokus-Messwert) + Diagnose wie 2.24 "
                 "(MLVL/HLVF5/HPER4/HETA4/HETB4/HFWI2)",
            227: "Rollback 13r nach Stufe 2.26"}
DESC_MLVL = ("C-Blob 2.26 (zig, tools/mod/mod_lvinfo.c): LV-Infozeilen aus MODCFG.INI - LVPROF Zeile 1 Profilname (MLENS) "
             "statt nnmm, LVWARN Zeile 1 + '1/20<1/75' wenn die LV-Zeit laenger als die Auto-ISO-Mindestzeit ist, LVFOCUS "
             "Zeile 2 Fokus-Messwert mit Balken und Max (Rahmen/Lupe); alle aus = LV-Zeile wie 2.10. Diagnose DIAG/DIAGEV "
             "+ Datei bei [Firmware Info] wie 2.24 (MLVK)")
DESC = {"HLVF5": ("LV-Screen FUN_0230cd88: 'beq 0x0230cef4' (kein Debug-Modus) -> 'beq MLVL+0' (lvi_stub): LVPROF/LVWARN/"
                  "LVFOCUS aus -> b lvf_stub (C5C4, wie HLVF2) mit unveraenderten Registern; sonst Zeilen 0x011020cb/"
                  "0x011020cc, Lage ueber den Firmware-Zweizeilenpfad 0x0230cee4; ersetzt HLVF2"),
        "HPER4": D2.DESC["HPER3"].replace("MLVK+0", "MLVL+4").replace("MLVK", "MLVL").replace("ersetzt HPER",
                                                                                          "+ LV-Zeilen; ersetzt HPER/HPER3"),
        "HETA4": D2.DESC["HETA3"].replace("MLVK+4", "MLVL+8").replace("MLVK", "MLVL") + "/HETA3",
        "HETB4": D2.DESC["HETB3"].replace("MLVK+8", "MLVL+0xC").replace("MLVK", "MLVL") + "/HETB3",
        "HFWI2": D2.DESC["HFWI"].replace("MLVK+0xC", "MLVL+0x10").replace("MLVK", "MLVL") + "; ersetzt HFWI"}
SITES = {"HLVF5": (L.HLVF_AT, L.HLVF_ORIG, 0, 0x0, False), "HPER4": (L.HPER_AT, L.HPER_ORIG, 4, 0xE, True),
         "HETA4": (L.HETA_AT, L.HETA_ORIG, 8, 0xE, True), "HETB4": (L.HETB_AT, L.HETB_ORIG, 12, 0xE, True),
         "HFWI2": (D2.HFWI_AT, D2.HFWI_ORIG, 16, 0xE, True)}
LVL_VENEER = """
    b     lvi_stub
    b     hper_stub
    b     heta_stub
    b     hetb_stub
    b     hfwi_stub
lvi_stub:
    push  {{r0, r1, r2, r3, ip, lr}}
    mrs   r0, apsr
    push  {{r0, r1}}
    bl    {lvi_on}
    cmp   r0, #0
    pop   {{r0, r1}}
    bne   on
    msr   apsr_nzcvq, r0
    pop   {{r0, r1, r2, r3, ip, lr}}
    b     {lvf_stub}
on:
    pop   {{r0, r1, r2, r3, ip, lr}}
    mov   r0, r6
    mov   r1, r8
    mov   r2, r9
    bl    {lvi_text}
    and   r1, r0, #1
    str   r1, [sp, #0x28]
    ubfx  r5, r0, #1, #1
    ubfx  r7, r0, #2, #1
    mov   r11, r7
    mvn   r1, #95
    rsb   r2, r7, #0
    and   r4, r1, r2
    mov   r10, r4
    b     {lv_ret}
""" + D2.LVK_VENEER.split("    b     hfwi_stub\n", 1)[1]


# ===========================================================================
# Bau
# ===========================================================================
def build():
    v = e2.zig("version", capture=True).stdout.strip()
    assert v == e2.ZIG_VERSION, f"zig {v} != {e2.ZIG_VERSION}"
    elf = Path(tempfile.mkdtemp()) / "mlvl.elf"
    e2.zig("cc", *e2.CFLAGS, "-Os", "-g", "-I", str(MOD_DIR), str(MOD_DIR / "mod_lvinfo.c"), "-o", str(elf), "-T",
           str(MOD_DIR / "mod_lvinfo.ld"), "-Wl,--gc-sections", "-Wl,--entry=lvd_entry", capture=True)
    code, sym = H._text(elf.read_bytes(), LV_ADDR)
    code += b"\xff" * (-len(code) % 4)
    assert sym["lvd_entry"] == LV_ADDR and len(code) <= LV_SLOT, (hex(sym["lvd_entry"]), len(code))
    return code, sym


def entries(code):
    e = {"MLVL": (LV_ADDR, b"\xff" * len(code), code, DESC_MLVL)}
    for k, (at, orig, off, cond, link) in SITES.items():
        e[k] = (at, orig, L.b_insn(at, LV_ADDR + off, cond=cond, link=link), DESC[k])
    D2.VERSIONS = VERSIONS
    e.update(D2._versions())
    return e


def image226(e):
    from apply_patch import PATCHES
    d = bytearray(L.S210_PATH.read_bytes())
    a, o, n, _ = PATCHES["HLVF2"]
    assert bytes(d[a - ROM:a - ROM + 4]) == n, "s210: HLVF2 fehlt"
    d[a - ROM:a - ROM + 4] = o                      # HLVF2 zurueck auf das Original, dann HLVF5
    for k in NEW:
        a, o, n, _ = e[k]
        assert bytes(d[a - ROM:a - ROM + len(o)]) == o, f"s210: {k} belegt"
        d[a - ROM:a - ROM + len(n)] = n
    for k in ("VN226A", "VN226B", "V226A", "V226B"):
        a, o, n, _ = e[k]
        assert bytes(d[a - ROM:a - ROM + len(n)]) in (bytes([10, 2]), b"2.10"), f"s210: {k}"
        d[a - ROM:a - ROM + len(n)] = n
    return bytes(d)


# ===========================================================================
# Firmware-Fakten
# ===========================================================================
dis, u32 = L.dis, L.u32


def selftest_fw(e, img):
    from apply_patch import PATCHES
    # 2.20/2.24-Fakten (FUN_0230cd88/0x0230cee4-Vertrag, lvf_stub, FUN_0270b4bc/Font, HPER/HETA/HETB, HFWI, Datei-API)
    D2.LV_ADDR, D2.LV_SLOT, D2.NEW = LV_ADDR, LV_SLOT, NEW + ("MLVK", "HPER3", "HETA3", "HETB3", "HFWI")
    alias = dict(e)
    alias["MLVK"] = e["MLVL"]
    for k in ("MLVM", "HLVF6", "HPER5", "HETA5", "HETB5", "HFWI3"):      # Nachfolger 2.28 (EXCLUSIVE, gleiche Stellen)
        if k in PATCHES:
            alias.setdefault(k, PATCHES[k])
    base = D2.selftest_fw(alias, img)
    s210 = L.S210_PATH.read_bytes()
    # MLENS +4 = mlens_label (2.04), in s210 vorhanden; Signatur wie in der Quelle
    assert s12.branch_target(s210[FW["mlens"] - ROM:FW["mlens"] - ROM + 4], FW["mlens"])[1] == 0xE
    ml = PATCHES["MLENS"]
    assert ml[0] == 0x02AF5800 and s210[ml[0] - ROM:ml[0] - ROM + len(ml[2])] == ml[2]
    assert "uint32_t mlens_label(uint32_t k, uint32_t idx, char *out)" in (MOD_DIR / "mod_lens.c").read_text()
    assert re.search(r'"    b     mlens_next\\n"\s*"    b     mlens_label\\n"', (MOD_DIR / "mod_lens.c").read_text())
    # MODC2 +0xC = mod_cfg_str; MALBL-Getter (Kamera, Setting aktuelle Bank, Brennweite) wie hier
    assert PATCHES["MODC2"][0] == 0x02AF2400
    assert s12.branch_target(PATCHES["MODC2"][2][12:16], 0x02AF240C)[0] > 0x02AF240C
    mc = (MOD_DIR / "mod_cfgd.c").read_text()
    assert re.search(r'"    b     mod_cfg_int\\n"\s*"    b     mod_cfg_str\\n"', mc)
    al = (MOD_DIR / "mod_aisolbl.ld").read_text() + (MOD_DIR / "mod_aiso.ld").read_text()
    for k, nm in (("cam", "fw_cam"), ("set_cur", "fw_set_get"), ("focal100", "fw_focal100")):
        assert int(re.search(rf"\b{nm}\s*=\s*(0x[0-9A-Fa-f]+)", al).group(1), 16) == FW[k], k
    assert struct.unpack_from("<38H", DEC, FOCAL_TAB - ROM) == FOCAL
    # MALBL-Rechnung (Brennweite, fmt_time, Regelwahl 0x74) als Vorbild: Quelltext-Stellen
    src = (MOD_DIR / "mod_aisolbl.c").read_text()
    for pat in ("fw_lens_type(cam) > LENS_NOFOCAL", "mm = ((uint32_t)c + 50u) / 100u;", "fmt_time(a, r.v * mm);"):
        assert pat in src, pat
    assert "uint32_t s74 = fw_set_get(cam, SET_AISO) & 0xFFu;" in (MOD_DIR / "mod_aiso.c").read_text()
    # Slot frei (Basis, s210, s224) und ausserhalb aller fremden Patches
    s224 = ROOT / "build/fwdc230b_dec_s224.bin"
    for img_ in (DEC, s210) + ((s224.read_bytes(),) if s224.exists() else ()):
        assert img_[LV_ADDR - ROM:LV_ADDR + LV_SLOT - ROM] == b"\xff" * LV_SLOT
    for k, (a, _, n, _) in PATCHES.items():
        if k in e:
            continue
        assert a + len(n) <= LV_ADDR or LV_ADDR + LV_SLOT <= a, f"{k} im Slot MLVL"
    ld = (MOD_DIR / "mod_lvinfo.ld").read_text()
    for k, nm in LDNAME.items():
        assert int(re.search(rf"\b{nm}\s*=\s*(0x[0-9A-Fa-f]+)", ld).group(1), 16) == FW[k], k
    for k, a in JUMPS.items():
        assert int(re.search(rf"\bfw_{k}\s*=\s*(0x[0-9A-Fa-f]+)", ld).group(1), 16) == a, k
    assert int(re.search(r"\bfw_focal_mm\s*=\s*(0x[0-9A-Fa-f]+)", ld).group(1), 16) == FOCAL_TAB
    return base + "\n  2.26: MLENS +4 = mlens_label (s210), MODC2 +0xC = mod_cfg_str, Kamera/Setting/Brennweite == MALBL, " \
                  f"SR-Tabelle 38 Werte, Slot {LV_ADDR:#x}+{LV_SLOT:#x} frei (Basis/s210/s224), .ld == FW"


def selftest_audit(code, sym):
    from capstone import Cs, CS_ARCH_ARM, CS_MODE_ARM
    md = Cs(CS_ARCH_ARM, CS_MODE_ARM)
    cend = sym["__lvd_code_end"]
    src = LVL_VENEER.format(lvi_on=f"{sym['lvi_on']:#x}", lvi_text=f"{sym['lvi_text']:#x}",
                            lvf_stub=f"{JUMPS['lvf_stub']:#x}", lv_ret=f"{JUMPS['lv_ret']:#x}",
                            lvd_per=f"{sym['lvd_per']:#x}", lvd_ae=f"{sym['lvd_ae']:#x}", lvk_fwi=f"{sym['lvk_fwi']:#x}",
                            fwls=f"{D2.FWLS:#x}")
    exp = s12.asm(src, LV_ADDR)
    ven_end = LV_ADDR + len(exp)
    assert code[:len(exp)] == exp, "Huellen != LVL_VENEER"
    n, ext, a, blx = 0, set(), LV_ADDR, []
    for i in md.disasm(code[:cend - LV_ADDR], LV_ADDR):
        a = i.address + i.size
        n += 1
        m, op = i.mnemonic, i.op_str
        bad = ("udiv", "sdiv", "svc", "mrc", "mcr", "ldrex", "strex", "cps", "tbb", "tbh", "bkpt", "smc", "wfi")
        assert not (m in bad or m.startswith("v")), f"verboten {i.address:#x} {m}"
        if m in ("mrs", "msr"):
            assert i.address < ven_end and "apsr" in op, f"{m} {i.address:#x}"
        if m.startswith("blx"):
            blx.append(i.address)
            continue
        assert not (m.startswith("bx") and op != "lr"), f"indirekt {i.address:#x} {m} {op}"
        assert not (m.startswith(("ldr", "mov", "add", "sub", "ldm", "and", "orr", "eor", "rsb")) and op.startswith("pc")), \
            f"pc-Ziel {i.address:#x} {m} {op}"
        if m.startswith("pop") or m.startswith("ldm"):
            assert "pc" not in op or m.startswith("pop"), f"{i.address:#x} {m} {op}"
        if m in ("b", "bl") or (m.startswith("b") and len(m) <= 4 and op.startswith("#")):
            tgt = int(op[1:], 16)
            if not LV_ADDR <= tgt < cend:
                ext.add(tgt)
    assert a == cend, f"Disassembly bricht ab bei {a:#x}"
    assert len(blx) == 1 and sym["txt_set"] <= blx[0] < sym["txt_set"] + 0x100, [hex(x) for x in blx]
    want = set(FW.values()) | set(JUMPS.values())
    assert ext == want, ([hex(x) for x in sorted(ext - want)], [hex(x) for x in sorted(want - ext)])
    for k, nm in enumerate(("lvi_stub", "hper_stub", "heta_stub", "hetb_stub", "hfwi_stub")):
        assert s12.branch_target(code[4 * k:4 * k + 4], LV_ADDR + 4 * k)[0] == sym[nm]
    return f"Audit: {n} Befehle bis {cend:#x}, ein blx (Font-Getter in txt_set), externe Ziele genau {len(want)} " \
           f"({len(FW)} Aufrufe + lvf_stub/0x0230cee4), Huellen == LVL_VENEER ({len(exp)} B)"


# ===========================================================================
# Emulator
# ===========================================================================
NEWSTUBS = ("cfg_str", "mlens", "cam", "set_cur", "focal100")


class Emu(D2.Emu):
    def __init__(self, img, blk_bytes=None):
        from unicorn import UC_HOOK_CODE
        super().__init__(img, blk_bytes)
        for k in NEWSTUBS:
            a = FW[k]
            self.uc.mem_write(a, bytes.fromhex("1eff2fe1"))
            self.uc.hook_add(UC_HOOK_CODE, self._stub, begin=a, end=a)
            self.stubs[a] = k
        self.uc.hook_add(UC_HOOK_CODE, self._sp, begin=LV_ADDR, end=LV_ADDR + LV_SLOT)
        self.reset()

    def reset(self, cfg=None, blk=True, scfg=None):
        super().reset(cfg, blk)
        self.scfg = dict(scfg or {})
        self.profiles = {1: ("Pentax-A 50/1.7", 50), 2: ("Pentax-A 28/2.8", 28)}
        self.aiso_st, self.f100 = 0, 0

    def _stub(self, uc, a, size, _):
        k = self.stubs[a]
        if k not in NEWSTUBS:
            return super()._stub(uc, a, size, _)
        sp = self.r("sp")
        self.depth[k] = max(self.depth.get(k, 0), self.SP0 - sp)
        r0, r1, r2 = self.r("r0"), self.r("r1"), self.r("r2")
        ret = 0
        if k == "cfg_str":
            key = self._cstr(r0, 24)
            v = self.scfg.get(key)
            if v is None or not self.rd32(L.ANCHOR) == L.MAGIC2:
                ret = M32
            else:
                b = v.encode()[:r2 - 1]
                uc.mem_write(r1, b + b"\0")
                ret = len(b)
            self.calls.append(("cfg_str", key))
        elif k == "mlens":
            kk, idx = r0, r1
            p = self.profiles.get(kk)
            if p and idx < 38 and min(range(38), key=lambda i: abs(FOCAL[i] - p[1])) == idx:
                nm = "".join(c.upper() if c.isalnum() or c in " :.-" else ("-" if c == "/" else " ") for c in p[0])[:17]
                uc.mem_write(r2, ("OBJ: " + nm).encode() + b"\0")
                ret = 1
            self.calls.append(("mlens", kk, idx))
        elif k == "cam":
            ret = self.CAM
            self.calls.append(("cam",))
        elif k == "set_cur":
            assert r0 == self.CAM
            ret = {0x74: self.aiso_st, 0x94: self.fidx}[r1]
            self.calls.append(("set_cur", r1))
        elif k == "focal100":
            assert r0 == self.CAM
            ret = self.f100
            self.calls.append(("focal100",))
        self.w("r0", ret & M32)
        self.w("pc", self.r("lr"))

    def state(self):
        p = self.rd32(self.BLK + L.RES0) if self.rd32(L.ANCHOR) == L.MAGIC2 else 0
        return p if p and self.rd32(p) == LVL_MAGIC else 0


OFF = {}


def offsets():
    D2.offsets()
    names = ["lvf", "lvt", "warn", "thr8", "thr_ok", "fm_low", "lvi_n", "fm_bad"]
    base = D2.OFF["hist"]
    for i, n in enumerate(names):
        OFF[n] = base + 4 * i
    OFF["thr_txt"] = base + 4 * len(names)
    OFF["l1"] = OFF["thr_txt"] + 12
    OFF["l2"] = OFF["l1"] + 32
    OFF["hist"] = OFF["l2"] + 32
    OFF["path"] = OFF["hist"] + 128
    OFF["size"] = OFF["path"] + 32
    for k, v in D2.OFF.items():
        OFF.setdefault(k, v)
    D2.OFF.clear()
    D2.OFF.update(OFF)


def sget(e, k):
    return e.rd32(e.state() + OFF[k])


def sstr(e, k, n=32):
    return e._cstr(e.state() + OFF[k], n)


# ===========================================================================
# Referenzen
# ===========================================================================
def ref_log2_64(x):
    e = x.bit_length() - 1
    f = x >> (e - 16) if e >= 16 else x << (16 - e)
    r = e * 64
    b = 32
    while b:
        f = (f * f) >> 16
        if f >= 0x20000:
            f >>= 1
            r += b
        b >>= 1
    return r


def ref_thr(x10):
    x10 = max(1, min(x10, 80000))
    t8 = 68 + ((ref_log2_64(x10) - ref_log2_64(10) + 4) >> 3)
    n = (x10 + 5) // 10
    txt = f"1/{min(n, 8000)}" if n >= 2 else "1S" if n == 1 else f"{[0, 10, 5, 3, 3][x10 if x10 < 5 else 0]}S"
    return t8, txt


FR = (13, 16, 20, 25, 30, 40, 50, 60, 80, 100, 130, 150, 200, 250, 300, 400, 500, 600, 800, 1000, 1250, 1600, 2000, 2500,
      3200, 4000, 5000, 6400, 8000, 10000, 12500, 16000, 20000, 25000, 32000, 40000, 50000, 64000, 80000)
SE = (10, 13, 16, 20, 25, 32, 40, 50, 60, 80, 100, 130, 150, 200, 250, 300)


def ref_tv(tv8):
    i = max(-15, min(39, ((tv8 - 68) * 3 + 4) >> 3))
    t10 = FR[i - 1] if i > 0 else SE[-i]
    q, f = divmod(t10, 10)
    s = f"{q}.{f}" if f else f"{q}"
    return f"1/{s}" if i > 0 else f"{s}S"


def ref_lines(e, warn_state=None):
    """Erwartete Zeilen aus der Emulator-Welt (Zustand der Fokusmessung aus dem Blob)"""
    cfg = e.cfg
    l1base = ""
    if e.ltype <= 2 and e.fidx < 38:
        p = e.profiles.get(e.prof)
        if cfg.get("LVPROF") == 1 and p and min(range(38), key=lambda i: abs(FOCAL[i] - p[1])) == e.fidx:
            l1base = "".join(c.upper() if c.isalnum() or c in " :.-" else ("-" if c == "/" else " ") for c in p[0])[:17]
        else:
            l1base = f"{FOCAL[e.fidx]}mm"
    return l1base


# ===========================================================================
# Selbsttests
# ===========================================================================
def selftest_reuse(img, s210, quick):
    L.Emu = Emu
    L.LVD_MAGIC = LVL_MAGIC
    L.ST_SPAN = OFF["size"]
    L.INTEG_SDCARD_STATE = bool(re.search(r"^(LVPROF|LVWARN|LVFOCUS)\s*=\s*1\s*$", (ROOT / "sdcard/MODCFG.INI").read_text(
        encoding="latin-1").replace("\r", ""), re.M))                # ein LV-Schalter an -> Zustand wird angelegt
    out = [L.selftest_diag0(img, s210), L.selftest_ae(img, quick), L.selftest_lifecycle(img), L.selftest_integration(img)]
    D2.Emu = Emu
    D2.LVK_MAGIC = LVL_MAGIC
    D2.VER_RE = rb"2\.26"
    out += [D2.selftest_lv_as_210(img, s210), D2.selftest_buffer(img), D2.selftest_fwi(img, s210)]
    return "\n".join("  (2.20/2.24) " + x for x in out)


def lvset(e, f0=1, f1=0, ltype=0, prof=1, fidx=12, low=0, l137=0):
    e.ltype, e.prof, e.fidx, e.low = ltype, prof, fidx, low
    e.wr8(e.SCR + 0xF0, f0)
    e.wr8(e.SCR + 0xF1, f1)
    e.wr8(e.SCR + 0x137, l137)


def selftest_off(img, s210):
    """LVPROF/LVWARN/LVFOCUS aus (fehlend, 0, 2, -1), mit/ohne DIAG: FUN_0230cd88 aufrufgleich mit 2.10, HPER setzt keinen Text"""
    e, e0 = Emu(img), Emu(s210)
    n = 0
    for cfg in ({}, {"LVPROF": 0, "LVWARN": 0, "LVFOCUS": 0}, {"LVPROF": 2, "LVFOCUS": -1}, {"DIAG": 1, "LVWARN": 0}):
        for ltype, f0, f1, low in ((0, 1, 0, 0), (2, 5, 0, 1), (3, 1, 0, 0), (0, 4, 0, 0), (1, 1, 1, 0)):
            outs = []
            for em in (e0, e):
                em.reset(cfg=cfg, scfg={"AISO_STD": "1.5XF"})
                lvset(em, f0, f1, ltype, low=low)
                em.calls = []
                for _ in range(3 if em is e else 0):
                    em.per()
                assert not [c for c in em.calls if c[0] in ("find", "set_text", "mlens", "cfg_str")], em.calls
                tr = em.lvf()
                outs.append((tr, em.widget_text(em.CB), em.widget_text(em.CC), em.rd(em.CB, 0x30)))
            assert outs[0] == outs[1], (cfg, ltype, f0, outs)
            n += 1
    return f"LV-Schalter aus: {n} Faelle FUN_0230cd88 == 2.10, HPER ohne Text/INI-String/MLENS"


def per_n(e, k=1):
    for _ in range(k):
        e.now += 92
        e.per()


def selftest_lines(img):
    e = Emu(img)
    n = 0
    sc = {"AISO_SLOW": "1XF", "AISO_STD": "1.5XF", "AISO_FAST": "2XF"}
    # Profilname / nnmm / AF-Objektiv (Zeile 1), HLVF5 und HPER setzen denselben Text
    for prof, fidx, ltype, exp in ((1, 12, 0, "PENTAX-A 50-1.7"), (2, 7, 2, "PENTAX-A 28-2.8"), (1, 7, 0, "28mm"),
                                   (0, 12, 1, "50mm"), (9, 12, 0, "50mm"), (1, 12, 3, ""), (1, 40, 0, "")):
        for via in ("per", "lvf"):
            e.reset(cfg={"LVPROF": 1}, scfg=sc)
            lvset(e, ltype=ltype, prof=prof, fidx=fidx)
            if via == "per":
                e.per()
            else:
                e.lvf()
            assert e.widget_text(e.CB) == exp and e.widget_text(e.CC) == "", (prof, fidx, ltype, via,
                                                                             e.widget_text(e.CB))
            n += 1
    # LVPROF aus, LVFOCUS an: Zeile 1 = nnmm wie 2.10 (lvf_text)
    e.reset(cfg={"LVFOCUS": 1}, scfg=sc)
    lvset(e, prof=1, fidx=12)
    e.lvf()
    assert e.widget_text(e.CB) == "50mm" and e.widget_text(e.CC) == "F -", (e.widget_text(e.CB), e.widget_text(e.CC))
    n += 1
    # Zeitwarnung: Schwelle je Stellung (Slow/Std/Fast), Hysterese, Text
    for st, rule, k10 in ((0xFF, "1XF", 10), (0, "1.5XF", 15), (1, "2XF", 20)):
        e.reset(cfg={"LVPROF": 1, "LVWARN": 1}, scfg=sc)
        lvset(e, prof=1, fidx=12)
        e.aiso_st = st
        t8, txt = ref_thr(k10 * 50)
        e.items[4] = t8 - 2
        e.per()
        assert sget(e, "thr_ok") == 1 and sget(e, "thr8") == t8 and sstr(e, "thr_txt", 12) == txt, \
            (st, sget(e, "thr8"), t8, sstr(e, "thr_txt", 12))
        w = f"{ref_tv(t8 - 2)}<{txt}"
        assert e.widget_text(e.CB) == f"PENTAX-A 50-1.7 {w}", e.widget_text(e.CB)
        e.items[4] = t8 - 1                                  # Hysterese: bleibt an
        per_n(e)
        assert e.widget_text(e.CB).endswith(f"{ref_tv(t8 - 1)}<{txt}")
        e.items[4] = t8                                      # aus
        per_n(e)
        assert e.widget_text(e.CB) == "PENTAX-A 50-1.7"
        e.items[4] = t8 - 1                                  # nicht wieder an (Schwelle - 1/8 EV)
        per_n(e)
        assert e.widget_text(e.CB) == "PENTAX-A 50-1.7"
        n += 4
    # 1/N-Regel, FW-Regel, AISO = 0, Stellung 2, Brennweite unbekannt, AF-Objektiv mit mm*100
    for scf, st, ltype, f100, fidx, warn in (({"AISO_STD": "1/250"}, 0, 0, 0, 12, "1/250"), ({"AISO_STD": "FW"}, 0, 0, 0, 12, None),
                                             ({"AISO_STD": "2XF", "AISO": "0"}, 0, 0, 0, 12, None), (sc, 2, 0, 0, 12, None),
                                             (sc, 0, 0, 0, 40, None), (sc, 0, 5, 3500, 12, "1/53"), ({}, 0, 0, 0, 12, None)):
        e.reset(cfg={"LVWARN": 1}, scfg=scf)
        lvset(e, ltype=ltype, prof=0, fidx=fidx)
        e.aiso_st, e.f100 = st, f100
        e.items[4] = 70
        e.per()
        t = e.widget_text(e.CB)
        if warn:
            assert t.endswith(f"{ref_tv(70)}<{warn}"), (scf, t)
        else:
            assert "<" not in t, (scf, t)
        n += 1
    # Schwellen-/Zeitreferenz ueber den ganzen Bereich (ueber die Regel 1/N mit N = 1..8000)
    for N in list(range(1, 60)) + [75, 90, 100, 125, 160, 250, 500, 1000, 2000, 4000, 7999, 8000]:
        e.reset(cfg={"LVWARN": 1}, scfg={"AISO_STD": f"1/{N}"})
        lvset(e, prof=0)
        e.items[4] = 40
        e.per()
        t8, txt = ref_thr(10 * N)
        assert sget(e, "thr8") == t8 and sstr(e, "thr_txt", 12) == txt, (N, sget(e, "thr8"), t8)
        assert abs(t8 - (68 + 8 * math.log2(N))) <= 0.5 + 1 / 8 + 1e-9, (N, t8)
        n += 1
    for tv in range(0, 200, 1):
        e.reset(cfg={"LVWARN": 1}, scfg={"AISO_STD": "1/8000"})
        lvset(e, ltype=3)
        e.items[4] = tv
        e.per()
        t = e.widget_text(e.CB)
        if tv + 1 < 172:
            assert t == f"{ref_tv(tv)}<1/8000", (tv, t)
        n += 1
    for tv8, s in ((102, "1/20"), (115, "1/60"), (124, "1/125"), (88, "1/6"), (68, "1S"), (60, "2S"), (0, "30S"),
                   (163, "1/4000"), (172, "1/8000"), (255, "1/8000"), (71, "1/1.3"), (63, "1.6S")):
        assert ref_tv(tv8) == s, (tv8, ref_tv(tv8), s)
    # Laenge: langer Name + Warnung <= 26, Warnung vollstaendig
    e.reset(cfg={"LVPROF": 1, "LVWARN": 1}, scfg={"AISO_STD": "1/8000"})
    e.profiles[1] = ("Super-Takumar 1234567890 xyz", 50)
    lvset(e, prof=1, fidx=12)
    e.items[4] = 102
    e.per()
    t = e.widget_text(e.CB)
    assert len(t) <= LDISP and t.endswith(" 1/20<1/8000") and t.startswith("SUPER-TAKUMAR"), t
    n += 1
    return f"Zeilen: {n} Pruefungen (Profil/nnmm/AF, Warnung je Stellung + Hysterese, 1/N/FW/AISO=0/ohne Brennweite/" \
           f"AF-mm, Schwelle 71 N aus 1..8000 gegen Referenz und 8*log2 N, Zeittext Tv8 0..199, Laenge <= {LDISP})"


def selftest_focusline(img):
    import numpy as np
    e = Emu(img)
    lv = L.LvWorld(e)
    rnd = np.random.default_rng(226)
    n = 0
    e.reset(cfg={"LVFOCUS": 1})
    lv.W, lv.H, lv.S, lv.BH = 2000, 570, 2016, 570
    sharp = rnd.integers(0, 256, size=(570, 2000), dtype=np.uint8)
    blur = np.full((570, 2000), 120, dtype=np.uint8)
    lv.install(sharp)
    lvset(e, prof=0)
    e.per()
    v1, m1 = sget(e, "fm_v"), sget(e, "fm_max")
    assert sget(e, "fm_ok") == 1 and v1 == m1 > 0
    assert e.widget_text(e.CC) == f"F {min(v1, 9999)} {'#' * 10} {min(m1, 9999)}", e.widget_text(e.CC)
    n += 1
    # unscharf: Wert faellt, Max bleibt, Balken leer; ~2 s unter Max/4 -> Max neu
    lv.install(blur)
    e.per()
    v2 = sget(e, "fm_v")
    assert v2 < m1 // 4 and sget(e, "fm_max") == m1 and e.widget_text(e.CC) == f"F {v2} {'-' * 10} {m1}"
    for i in range(18):
        e.per()
    assert sget(e, "fm_max") == m1
    e.per()
    assert sget(e, "fm_max") == v2, (sget(e, "fm_max"), v2)
    n += 2
    # Balken proportional (halbe Kantenstaerke)
    lv.install(sharp)
    e.per()
    mx = sget(e, "fm_max")
    half = (sharp.astype(np.int32) // 2 + 60).astype(np.uint8)
    lv.install(half)
    e.per()
    v = sget(e, "fm_v")
    assert e.widget_text(e.CC) == f"F {v} {'#' * (v * 10 // mx)}{'-' * (10 - v * 10 // mx)} {mx}", e.widget_text(e.CC)
    n += 1
    # Lupe (f0 4) zeigt ebenfalls, Max neu; f0 2/3: keine Texte
    G.big(lv)
    lv.install(rnd.integers(0, 256, size=(1090, 6000), dtype=np.uint8))
    lvset(e, f0=4, prof=0)
    e.wr8(lv.lvs + 0x9D7C, 0x19)
    e.wr16(lv.lvs + 0xD262, 0)
    e.texts = []
    e.per()
    assert sget(e, "fm_f0") == 4 and e.widget_text(e.CC).startswith("F ") and e.texts, e.widget_text(e.CC)
    lvset(e, f0=2, prof=0)
    e.texts = []
    e.per()
    assert not e.texts
    n += 2
    # Messung scheitert dauerhaft (review_lvinfo N1): nach 5 Fehlschlaegen "F ?", danach gueltig -> wieder Wert
    lvset(e, f0=1, prof=0)
    P = e.rd32(lv.lvs + 0x94E0)
    e.wr32(lv.lvs + 0x94E0, 0)
    for i in range(5):
        e.per()
        assert e.widget_text(e.CC) != "F ?" or i == 4, (i, e.widget_text(e.CC))
    assert e.widget_text(e.CC) == "F ?", e.widget_text(e.CC)
    e.wr32(lv.lvs + 0x94E0, P)
    e.per()
    assert e.widget_text(e.CC).startswith("F ") and e.widget_text(e.CC) != "F ?"
    n += 2
    # Zeilenlaengen bei Extremwerten
    e.reset(cfg={"LVFOCUS": 1, "LVPROF": 1, "LVWARN": 1}, scfg={"AISO_STD": "1/8000"})
    lv.W, lv.H, lv.S, lv.BH = 2000, 570, 2016, 570
    lv.bufs = [e.RING + i * 0x00200000 for i in range(4)]
    lv.install(sharp)
    lvset(e, prof=1)
    e.per()
    for v, mx in ((0xFFFFFFFF, 0xFFFFFFFF), (5, 0), (123456, 7), (0, 0)):
        e.wr32(e.state() + OFF["fm_v"], v)
        e.wr32(e.state() + OFF["fm_max"], mx)
        e.uc.mem_write(lv.lvs + 0x94E0, b"\0\0\0\0")       # Messung scheitert -> Werte bleiben stehen
        e.per()
        t = e.widget_text(e.CC)
        assert len(t) <= LDISP and (t == "F ?" or re.fullmatch(r"F \d{1,4} [#-]{10} \d{1,4}", t)), (v, mx, t)
        n += 1
    return f"Fokuszeile: {n} Pruefungen (Wert/Balken/Max, Max haelt, ~2 s unter Max/4 -> neu, Lupe, f0 2 ohne Text, " \
           f"Extremwerte <= {LDISP} Zeichen)"


def selftest_contract(img):
    """Schalter an: Bits -> Lage/Sichtbarkeit beider Felder ueber 0x0230cee4 (wie HLVF3 2.20)"""
    e = Emu(img)
    n = 0
    for cfg, ltype, l1, l2 in (({"LVPROF": 1}, 0, 1, 0), ({"LVFOCUS": 1}, 3, 0, 1), ({"LVFOCUS": 1, "LVPROF": 1}, 0, 1, 1),
                               ({"LVPROF": 1}, 3, 0, 0), ({"LVWARN": 1}, 3, 1, 0), ({"LVWARN": 1, "LVFOCUS": 1}, 3, 1, 1)):
        for f0, f1, show in ((1, 0, 1), (5, 0, 1), (4, 0, 1), (4, 3, 1), (1, 1, 0), (2, 0, 0), (3, 0, 0), (0, 0, 0)):
            for low, l137 in ((0, 0), (1, 0), (0, 1)):
                e.reset(cfg=cfg)
                lvset(e, f0, f1, ltype, low=low, l137=l137)
                tr = [c for c in e.lvf() if c[0] in ("v58", "vc")]
                vis1, vis2 = show and l1, show and l2
                deep = (vis1 or vis2) and (low or l137 == 1)
                up = -48 if vis2 else 0
                exp = [("v58", e.CB, 1 if (deep or vis2) else 0, (up - 96) if deep else up), ("vc", e.CB, 1 if vis1 else 0),
                       ("v58", e.CC, 1 if deep else 0, -96 if deep else 0), ("vc", e.CC, 1 if vis2 else 0)]
                assert tr == exp, (cfg, ltype, f0, f1, low, l137, tr, exp)
                n += 1
    e0 = Emu(L.S210_PATH.read_bytes())                   # ohne Zustand (Malloc scheitert): wie 2.10 (lvf_stub)
    for em in (e, e0):
        em.reset(cfg={"LVPROF": 1})
        em.malloc_ret = 0
    assert e.lvf() == e0.lvf() and e.state() == 0 and e.widget_text(e.CB) == e0.widget_text(e.CB) == "50mm"
    n += 1
    return f"Stub-Vertrag: {n} Faelle (cb/cc sichtbar je Zeile, -48/-144/-96, beide aus ohne Zustand)"


def selftest_extreme(img):
    """Schreibwaechter: HPER/HLVF5 mit Extremwerten schreiben nur Zustand, Widgets (Stub) und Stack"""
    e = Emu(img)
    lv = L.LvWorld(e)
    n = 0
    for pat in (0xFFFFFFFF, 0x80000000, 0x7FFFFFFF, 0):
        e.reset(cfg={"LVPROF": 1, "LVWARN": 1, "LVFOCUS": 1}, scfg={"AISO_STD": "0.1XF", "AISO_FAST": "1/1"})
        G.big(lv)
        lv.install()
        e.per()
        p = e.state()
        e.items = {k: pat for k in (4, 5, 6, 0x12, 0x1E)}
        e.prof = e.fidx = e.ltype = pat & 0xFF
        e.aiso_st, e.f100 = pat & 0xFF, pat
        e.uc.mem_write(p + OFF["size"], b"\xA5" * 0x40)
        for k in ("fm_v", "fm_max", "thr8", "lvt", "fm_low", "warn"):
            e.wr32(p + OFF[k], pat)
        for via in ("per", "lvf"):
            e.watch, e.writes = True, []
            (e.per if via == "per" else e.lvf)()
            e.watch = False
            for a, sz, _ in e.writes:
                ok = (p <= a < p + OFF["size"]) or e.VEC <= a < e.VEC + 0x2000 or a in (e.CB + 0x24, e.CB + 0x28, e.CC + 0x24,
                                                                                        e.CC + 0x28, e.CB + 0x1C, e.CC + 0x1C)
                assert ok, (hex(pat), via, hex(a))
            assert e.rd(p + OFF["size"], 0x40) == b"\xA5" * 0x40
            for w in (e.CB, e.CC):
                assert len(e.widget_text(w)) <= LDISP
            n += 1
    return f"Extremwerte: {n} Laeufe (Items/Settings/Fokus/Schwelle INT_MIN..MAX), nur Zustand/Widgets beschrieben, <= {LDISP}"


def selftest_stack(img):
    import numpy as np
    e = Emu(img)
    lv = L.LvWorld(e)
    e.reset(cfg={"DIAG": 1, "LVPROF": 1, "LVWARN": 1, "LVFOCUS": 1}, scfg={"AISO_STD": "1.5XF"})
    lv.W, lv.H, lv.S, lv.BH = 2000, 570, 2016, 570
    lv.install(np.random.default_rng(1).integers(0, 256, size=(570, 2000), dtype=np.uint8))
    lvset(e, prof=1)
    e.items[4] = 90
    w = 0
    for _ in range(25):
        e.now += 92
        e.shots += 1
        w = max(w, e.per())
    e.lvf()
    wl = e.SP0 - e.minsp
    e.fwi()
    return f"Stack: HPER {w} B eigene Frames (alle Schalter + DIAG), HLVF5 {wl} B inkl. FUN_0230cd88-Frame, " \
           f"Firmware Info {e.SP0 - e.minsp} B, tiefster Firmware-Aufruf {max(e.depth.values())} B"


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
    offsets()
    L.Emu.sym = sym
    img = image226(res)
    s210 = L.S210_PATH.read_bytes()
    built = ROOT / "build/fwdc230b_dec_s226.bin"
    if built.exists():
        bd = built.read_bytes()
        diff = [i for i in range(0, 0x01000000, 4) if bd[i:i + 4] != img[i:i + 4]]
        assert [ROM + i for i in diff] in ([], [0x020001F0]), [hex(ROM + i) for i in diff[:8]]
        print("Image: Emulator-Image == build/fwdc230b_dec_s226.bin (ausser Ausgleichswort 0x020001F0)")
    print(selftest_fw(res, img))
    print(selftest_audit(code, sym))
    print(selftest_reuse(img, s210, a.quick))
    print(selftest_off(img, s210))
    print(selftest_contract(img))
    print(selftest_lines(img))
    print(selftest_focusline(img))
    print(selftest_extreme(img))
    print(selftest_stack(img))
    print(f"MLVL: {len(code)} B @0x{LV_ADDR:08X} (Slot {LV_SLOT:#x}, Code bis {sym['__lvd_code_end']:#x}), Zustand "
          f"{OFF['size']} B; Selbsttests 2.26 OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
