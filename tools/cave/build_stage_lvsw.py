#!/usr/bin/env python3
"""
build_stage_lvsw.py — Stufe 2.30 Teil 2: LV-Blob MLVN = tools/mod/mod_lvmeter.c mit -DMOD_SW (LVPROF/LVWARN/LVFOCUS/LICHTER
aus Setting 0x2AD = C5 Seite 2 statt INI; mod_sw.h), Hooks HLVF7/HPER6/HETA6/HETB6/HFWI4 an den 2.28-Stellen, Versionen
2.30/2.31 und das Gesamt-Image (s210 + C5C5/C5DAT5/HC5K1..4/MAISO2/MALBL2 aus build_stage_c5p2.py + MLVN). Basis 2.10,
Rueckweg 2.31. Notiz notes/stage_c5p2.md. Abgeleitet aus build_stage_lvmeter.py (2.28 bleibt nachbaubar).

  PYTHONPATH=build/pytools:build/pylib python3 tools/cave/build_stage_lvsw.py [--quick|--entries|--check]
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
LV_ADDR, LV_SLOT = 0x02B32000, 0x4000
LVL_MAGIC = 0x314C564C
FW = dict(D2.FW, cfg_str=0x02AF240C, mlens=0x02AF5804, find=0x026D60E8, set_text=0x0270B4BC, lv_low=0x026F7214,
          cam=0x026F1708, set_cur=0x026F1A50, focal100=0x026FC290)
LDNAME = dict(D2.LDNAME, cfg_str="mod_cfg_str", mlens="mlens_label", find="fw_find", set_text="fw_set_text",
              lv_low="fw_lv_low", cam="fw_cam", set_cur="fw_set_cur", focal100="fw_focal100")
JUMPS = dict(lvf_stub=0x02AF10AC, lv_ret=0x0230CEE4)          # lvf_stub in C5C5 (2.30)
JUMPS_OLD = 0x02AF0EEC          # Spruenge (kein Aufruf)
FOCAL_TAB = 0x02A56196
FOCAL = (8, 10, 12, 15, 18, 20, 24, 28, 30, 35, 40, 45, 50, 55, 65, 70, 75, 85, 100, 120, 135, 150, 180, 200, 250, 300, 350,
         400, 450, 500, 550, 600, 700, 800, 1000, 1200, 1600, 2000)
NEW = ("MLVN", "HLVF7", "HPER6", "HETA6", "HETB6", "HFWI4")
LDISP = 26
VERSIONS = {230: "2.10 + Schalter auf C5 Seite 2 (Lichtermessung, Zeitwarnung, Auto-ISO-Zeit, Profilname, Fokuswert; "
                 "Setting 0x2AD) + Lichtermessung/LV-Zeilen/Diagnose wie 2.28 (C5C5/MAISO2/MALBL2/MLVN)",
            231: "Rollback 13r nach Stufe 2.30"}
DESC_MLVN = ("C-Blob 2.30 (zig, tools/mod/mod_lvmeter.c -DMOD_SW): wie MLVM 2.28, aber LVPROF/LVWARN/LVFOCUS/LICHTER aus "
             "Setting 0x2AD (C5 Seite 2) statt INI, Zeitwarnung nur mit AUTO ISO ZEIT an; lvf_stub aus C5C5. Rest wie MLVM: LICHTER: im LV wird mittenbetont zur "
             "Lichtermessung (P98 des Messrasters knapp unter Saettigung, Versatz im AE-Pfad, LICHTER_MAX/LICHTER_RES, "
             "Zeile 1 'L-1.3'). LV-Infozeilen aus MODCFG.INI - LVPROF Zeile 1 Profilname (MLENS) "
             "statt nnmm, LVWARN Zeile 1 + '1/20<1/75' wenn die LV-Zeit laenger als die Auto-ISO-Mindestzeit ist, LVFOCUS "
             "Zeile 2 Fokus-Messwert mit Balken und Max (Rahmen/Lupe); alle aus = LV-Zeile wie 2.10. Diagnose DIAG/DIAGEV "
             "+ Datei bei [Firmware Info] wie 2.24 (MLVK); ersetzt MLVL/MLVM")
DESC = {"HLVF7": ("LV-Screen FUN_0230cd88: 'beq 0x0230cef4' (kein Debug-Modus) -> 'beq MLVN+0' (lvi_stub): LVPROF/LVWARN/"
                  "LVFOCUS aus -> b lvf_stub (C5C4, wie HLVF2) mit unveraenderten Registern; sonst Zeilen 0x011020cb/"
                  "0x011020cc, Lage ueber den Firmware-Zweizeilenpfad 0x0230cee4; ersetzt HLVF2/HLVF5"),
        "HPER6": D2.DESC["HPER3"].replace("MLVK+0", "MLVN+4").replace("MLVK", "MLVN").replace("ersetzt HPER",
                                                                                          "+ LV-Zeilen; ersetzt HPER/HPER3"),
        "HETA6": D2.DESC["HETA3"].replace("MLVK+4", "MLVN+8").replace("MLVK", "MLVN") + "/HETA3",
        "HETB6": D2.DESC["HETB3"].replace("MLVK+8", "MLVN+0xC").replace("MLVK", "MLVN") + "/HETB3",
        "HFWI4": D2.DESC["HFWI"].replace("MLVK+0xC", "MLVN+0x10").replace("MLVK", "MLVN") + "; ersetzt HFWI"}
SITES = {"HLVF7": (L.HLVF_AT, L.HLVF_ORIG, 0, 0x0, False), "HPER6": (L.HPER_AT, L.HPER_ORIG, 4, 0xE, True),
         "HETA6": (L.HETA_AT, L.HETA_ORIG, 8, 0xE, True), "HETB6": (L.HETB_AT, L.HETB_ORIG, 12, 0xE, True),
         "HFWI4": (D2.HFWI_AT, D2.HFWI_ORIG, 16, 0xE, True)}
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
    elf = Path(tempfile.mkdtemp()) / "mlvn.elf"
    e2.zig("cc", *e2.CFLAGS, "-Os", "-g", "-DMOD_SW=1", "-I", str(MOD_DIR), str(MOD_DIR / "mod_lvmeter.c"), "-o", str(elf), "-T",
           str(MOD_DIR / "mod_lvsw.ld"), "-Wl,--gc-sections", "-Wl,--entry=lvd_entry", capture=True)
    code, sym = H._text(elf.read_bytes(), LV_ADDR)
    code += b"\xff" * (-len(code) % 4)
    assert sym["lvd_entry"] == LV_ADDR and len(code) <= LV_SLOT, (hex(sym["lvd_entry"]), len(code))
    return code, sym


def entries(code):
    e = {"MLVN": (LV_ADDR, b"\xff" * len(code), code, DESC_MLVN)}
    for k, (at, orig, off, cond, link) in SITES.items():
        e[k] = (at, orig, L.b_insn(at, LV_ADDR + off, cond=cond, link=link), DESC[k])
    D2.VERSIONS = VERSIONS
    e.update(D2._versions())
    return e


def image230(e):
    from apply_patch import PATCHES
    d = bytearray(L.S210_PATH.read_bytes())
    a, o, n, _ = PATCHES["HLVF2"]
    assert bytes(d[a - ROM:a - ROM + 4]) == n, "s210: HLVF2 fehlt"
    d[a - ROM:a - ROM + 4] = o                      # HLVF2 zurueck auf das Original, dann HLVF7
    from apply_patch import SUB230
    import build_stage_c5p2 as P2
    part1 = {nn: old for nn, old in SUB230.items() if nn in P2.NEW}
    assert set(part1) == set(P2.NEW)
    for nn, old in part1.items():                  # Teil 1 (build_stage_c5p2.py): Vorgaenger raus, Nachfolger rein
        a, o, n, _ = PATCHES[old]
        assert bytes(d[a - ROM:a - ROM + len(n)]) == n, f"s210: {old} fehlt"
        d[a - ROM:a - ROM + len(n)] = o
    for nn in part1:
        a, o, n, _ = PATCHES[nn]
        assert bytes(d[a - ROM:a - ROM + len(o)]) == o, f"s210: {nn} belegt"
        d[a - ROM:a - ROM + len(n)] = n
    for k in NEW:
        a, o, n, _ = e[k]
        assert bytes(d[a - ROM:a - ROM + len(o)]) == o, f"s210: {k} belegt"
        d[a - ROM:a - ROM + len(n)] = n
    for k in ("VN230A", "VN230B", "V230A", "V230B"):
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
    alias["MLVK"] = e["MLVN"]
    from apply_patch import EXCLUSIVE
    for PREV in (("MLVL", "HLVF5", "HPER4", "HETA4", "HETB4", "HFWI2"), ("MLVM", "HLVF6", "HPER5", "HETA5", "HETB5", "HFWI3")):
        for o, nn in zip(PREV, NEW):                 # Vorgaenger 2.26/2.28 (gleiche Stellen, EXCLUSIVE)
            assert o in PATCHES and any({o, nn} <= g for g in EXCLUSIVE), (o, nn)
            alias.setdefault(o, PATCHES[o])
    for k in ("MLVO", "HLVF8", "HPER7", "HETA7", "HETB7", "HFWI5", "HSTI"):     # Nachfolger 2.32 (EXCLUSIVE, gleiche Stellen)
        if k in PATCHES:
            alias.setdefault(k, PATCHES[k])
    # lvf_stub: neues Sprungziel ist lvf_stub von C5C5 (Symbol aus dem Teil-1-Build), im Image vorhanden
    import build_stage_c5p2 as P2
    _c5, c5sym = P2.build_c5()
    assert c5sym["lvf_stub"] == JUMPS["lvf_stub"] and PATCHES["C5C5"][2] == _c5, "lvf_stub/C5C5 != build_stage_c5p2"
    o5 = JUMPS["lvf_stub"] - PATCHES["C5C5"][0]
    assert img[JUMPS["lvf_stub"] - ROM:JUMPS["lvf_stub"] - ROM + 64] == _c5[o5:o5 + 64]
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
    # Slot frei (Basis, s210, s224, s226) und ausserhalb aller fremden Patches
    extra = [q.read_bytes() for q in (ROOT / "build/fwdc230b_dec_s224.bin", ROOT / "build/fwdc230b_dec_s226.bin") if q.exists()]
    for img_ in (DEC, s210) + tuple(extra):
        assert img_[LV_ADDR - ROM:LV_ADDR + LV_SLOT - ROM] == b"\xff" * LV_SLOT
    for k, (a, _, n, _) in PATCHES.items():
        if k in e:
            continue
        assert a + len(n) <= LV_ADDR or LV_ADDR + LV_SLOT <= a, f"{k} im Slot MLVN"
    ld = (MOD_DIR / "mod_lvsw.ld").read_text()
    for k, nm in LDNAME.items():
        assert int(re.search(rf"\b{nm}\s*=\s*(0x[0-9A-Fa-f]+)", ld).group(1), 16) == FW[k], k
    for k, a in JUMPS.items():
        assert int(re.search(rf"\bfw_{k}\s*=\s*(0x[0-9A-Fa-f]+)", ld).group(1), 16) == a, k
    assert int(re.search(r"\bfw_focal_mm\s*=\s*(0x[0-9A-Fa-f]+)", ld).group(1), 16) == FOCAL_TAB
    return base + "\n  2.26/2.28: MLENS +4 = mlens_label (s210), MODC2 +0xC = mod_cfg_str, Kamera/Setting/Brennweite == MALBL, " \
                  f"SR-Tabelle 38 Werte, Slot {LV_ADDR:#x}+{LV_SLOT:#x} frei (Basis/s210/s224/s226), .ld == FW"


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


class _EmuIni(Emu):
    """2.30: lv_flags/aiso_off lesen FUN_026f1a50(cam, 0x2AD). Die Bits entstehen aus der Test-INI der 2.20..2.28-Tests
    (LVPROF/LVWARN/LVFOCUS/LICHTER == 1, AISO != 0) -> dieselben Tests pruefen die Bit-Variante; p2 erzwingt Bits."""
    p2 = None

    def _stub(self, uc, a, size, _):
        if self.stubs.get(a) == "set_cur" and self.r("r1") == 0x2AD:
            assert self.r("r0") == self.CAM
            if self.p2 is not None:
                b = self.p2
            else:
                c = self.cfg or {}
                b = (1 if c.get("LICHTER") == 1 else 0) | (2 if c.get("LVWARN") == 1 else 0) | \
                    (8 if c.get("LVPROF") == 1 else 0) | (16 if c.get("LVFOCUS") == 1 else 0)
                av = (getattr(self, "scfg", None) or {}).get("AISO")
                if av is not None and re.split(r"[ \t#;]", av[:31], maxsplit=1)[0] == "0":
                    b |= 4                                   # 2.30: Bit 2 gesetzt = Auto-ISO-Zeit AUS
            if self.calls and self.calls[-1] == ("cam",):
                self.calls.pop()                             # fw_cam fuer den Schalter-Getter: frueher INI-Zugriff
            self.calls.append(("cfg", "SW2AD"))              # Protokoll wie der fruehere mod_cfg_int-Zugriff
            self.p2_reads = getattr(self, "p2_reads", 0) + 1
            self.w("r0", b & 0xFF)
            self.w("pc", self.r("lr"))
            return
        return super()._stub(uc, a, size, _)


    def run(self, start, stop, regs, count=3_000_000):
        """2.20..2.28-Tests halten am alten lvf_stub (C5C4 0x02AF0EEC); im 2.30-Image liegt er in C5C5"""
        if stop == JUMPS_OLD:
            mov = bytes.fromhex("0600a0e1")                      # mov r0, r6 (erste Instruktion von lvf_stub)
            if bytes(self.uc.mem_read(JUMPS_OLD, 4)) != mov and bytes(self.uc.mem_read(JUMPS["lvf_stub"], 4)) == mov:
                stop = JUMPS["lvf_stub"]
        return super().run(start, stop, regs, count)


Emu = _EmuIni
OFF = {}


def offsets():
    D2.offsets()
    names = ["lvf", "lvt", "warn", "thr8", "thr_ok", "fm_low", "lvi_n", "fm_bad",
             "lc_on", "lc_max", "lc_white", "lc_cfg", "lc_act", "lc", "lc_p", "lc_z", "lc_ms", "lc_seen"]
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
    L.INTEG_SDCARD_STATE = False                     # 2.30: INI schaltet nichts mehr (Schalter = Setting 0x2AD)
    out = [L.selftest_diag0(img, s210), L.selftest_ae(img, quick), L.selftest_lifecycle(img), L.selftest_integration(img)]
    D2.Emu = Emu
    D2.LVK_MAGIC = LVL_MAGIC
    D2.VER_RE = rb"2\.30"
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
    # Profilname / nnmm / AF-Objektiv (Zeile 1), HLVF7 und HPER setzen denselben Text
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
    """Schreibwaechter: HPER/HLVF7 mit Extremwerten schreiben nur Zustand, Widgets (Stub) und Stack"""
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
    e.reset(cfg={"DIAG": 1, "LVPROF": 1, "LVWARN": 1, "LVFOCUS": 1, "LICHTER": 1}, scfg={"AISO_STD": "1.5XF"})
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
    wf = e.SP0 - e.minsp
    lc_world(e, 1)
    e.wr32(e.state() + OFF["lc_white"], 3164)
    wa = max(e.ae(k & 1, e.AE, 2300)[2] for k in range(4))
    assert wa <= 160, wa
    return f"Stack: AE-Teil mit Lichtermessung {wa} B, HPER {w} B eigene Frames (alle Schalter + DIAG), HLVF7 {wl} B inkl. FUN_0230cd88-Frame, " \
           f"Firmware Info {wf} B, tiefster Firmware-Aufruf {max(e.depth.values())} B"

# ===========================================================================
# Lichtermessung (2.28)
# ===========================================================================
LC_CLIP, LC_CLIPT, LC_MIN, LC_STEP, LC_DOWN, LC_DEAD, LC_WMAX, LC_SETTLE = 3249, 3240, -1024, 256, 128, 12, 3216, 32


def ref_lc_cfg(mx=3, rs=3):
    mx, rs = max(0, min(9, mx)), max(0, min(9, rs))
    return (mx * 256 + 1) // 3, min(LC_WMAX, LC_CLIP - (rs * 256 + 1) // 3)


def ref_lc(lc, p, m, z, ev, wh, mx):
    """Spiegel von lc_update (ohne busy)"""
    if mx < 0 or mx > 768:
        mx = 0
    if lc < LC_MIN or lc > mx:
        lc = 0
    if z <= 0 or z >= 4096 or m <= -4096 or m >= 8192 or wh < LC_CLIP - 768 or wh > LC_WMAX:
        return lc
    clip = p >= LC_CLIPT
    t = wh - z - ev - (p - m)
    if clip:
        if not -LC_SETTLE < m - ev - lc - z < LC_SETTLE:
            return lc
        t = min(t, lc - LC_DOWN)
    t = max(LC_MIN, min(mx, t))
    dl = t - lc
    if -LC_DEAD < dl < LC_DEAD:
        return lc
    if not clip:
        dl = int(dl / 2)                                  # C: Division rundet zur Null
    dl = max(-LC_STEP, min(LC_STEP, dl))
    return max(LC_MIN, min(mx, lc + dl))


def lc_world(e, mode=1, w=32, h=32, z=2304):
    th = e.AE
    cfg, obj, mc = th + 0x7000, th + 0x7100, th + 0x7200
    e.wr32(th + 8, cfg)
    e.wr32(cfg + 4, obj)
    e.wr16(obj, w)
    e.wr16(obj + 2, h)
    e.wr32(th + 0xC, mc)
    e.wr32(mc + 4, mode)
    e.wr32(th + 0x6C6C, z & M32)
    return th


def lc_cells(e, vals):
    e.uc.mem_write(e.AE + 0x50, b"".join(struct.pack("<I", v & M32) for v in vals))


def selftest_lichter(img, quick):
    e = Emu(img)
    rnd = random.Random(228)
    n = 0
    s32 = L.s32
    # 1) Schalter: LICHTER fehlt/0/2 -> AE durchgereicht ohne Schreiben (auch mit anderen LV-Schaltern), Messmodus egal
    for cfg in ({"LVPROF": 1}, {"LVPROF": 1, "LICHTER": 0}, {"LVWARN": 1, "LICHTER": 2, "LICHTER_MAX": 9}):
        e.reset(cfg=cfg)
        lvset(e)
        e.per()
        assert e.state() and sget(e, "lc_on") == 0
        lc_world(e, 1)
        lc_cells(e, [3249] * 1440)
        for site in (0, 1):
            r0, _, _ = e.ae(site, e.AE, 2222)
            assert r0 == 2222 and not e.writes, (cfg, e.writes[:3])
            n += 1
    # 2) Konfiguration: LICHTER_MAX/RES (Drittel, geklemmt 0..9) -> 1/256 EV
    for mx, rs in ((None, None), (0, 0), (3, 1), (9, 9), (-5, 12), (2, 3)):
        cfg = {"LICHTER": 1}
        if mx is not None:
            cfg.update(LICHTER_MAX=mx, LICHTER_RES=rs)
        e.reset(cfg=cfg)
        lvset(e)
        e.per()
        emx, ewh = ref_lc_cfg(*((3, 3) if mx is None else (mx, rs)))
        assert (sget(e, "lc_on"), sget(e, "lc_cfg"), sget(e, "lc_max"), sget(e, "lc_white")) == (1, 1, emx, ewh), \
            (mx, rs, sget(e, "lc_max"), sget(e, "lc_white"))
        n += 1
    # 3) Messmodus: nur mittenbetont (1); 0/2/3/kaputter Zeiger -> Versatz 0 sofort, auch nach aktivem Versatz
    e.reset(cfg={"LICHTER": 1})
    lvset(e)
    e.per()
    p = e.state()
    lc_world(e, 1)
    lc_cells(e, [3249] * 1440)
    r0, _, _ = e.ae(0, e.AE, 2304)
    lc1 = s32(sget(e, "lc"))
    assert lc1 < 0 and r0 == 2304 - lc1 and sget(e, "lc_act") == 1, (lc1, r0)
    for mode, mcp in ((0, None), (2, None), (3, None), (1, 0x40600001)):
        lc_world(e, mode)
        if mcp:
            e.wr32(e.AE + 0xC, mcp)
        r0, _, _ = e.ae(1, e.AE, 2304)
        assert r0 == 2304 and s32(sget(e, "lc")) == 0 and sget(e, "lc_act") == 0, (mode, r0)
        assert all(p <= a < p + OFF["size"] for a, _, _ in e.writes)
        n += 1
    # 4) Einzelschritt gegen Referenz (Zufall: Raster, Mittel, Ziel, Startversatz, Grenzen, DIAGEV)
    reps = 150 if quick else 1500
    for i in range(reps):
        mx, rs = rnd.randrange(10), rnd.randrange(10)
        d = rnd.random() < 0.3
        ev = rnd.choice((0, 256, -300, 768)) if d else 0
        cfg = {"LICHTER": 1, "LICHTER_MAX": mx, "LICHTER_RES": rs}
        if d:
            cfg.update(DIAG=1, DIAGEV=ev)
        e.reset(cfg=cfg)
        lvset(e)
        e.per()
        p = e.state()
        w, h = rnd.choice(((32, 32), (32, 32), (36, 40), (0, 0), (7, 3)))
        z = rnd.choice((2304, 1792, 2560, rnd.randrange(-50, 4200)))
        lc_world(e, 1, w, h, z)
        kind = i % 4
        if kind == 0:
            vals = [rnd.randrange(1500, 3249) for _ in range(1440)]
        elif kind == 1:
            vals = [rnd.choice((3249, 3249, 3100, 2000)) for _ in range(1440)]
        elif kind == 2:
            vals = [rnd.randrange(-100, 4300) for _ in range(1440)]
        else:
            vals = [rnd.getrandbits(32) for _ in range(1440)]
        lc_cells(e, vals)
        lc0 = rnd.choice((0, -200, 100, -1024, -1280, 900, -5000, rnd.randrange(-1100, 800)))
        e.wr32(p + OFF["lc"], lc0 & M32)
        m = rnd.choice((rnd.randrange(500, 3500), rnd.randrange(-5000, 9000)))
        r0, _, _ = e.ae(i & 1, e.AE, m)
        nn = w * h if 0 < w * h <= 1440 else 1024
        pp = L.ref_pct([s32(v) for v in vals[:nn]], nn - nn // 50)
        emx, ewh = ref_lc_cfg(mx, rs)
        if i & 1:                                           # Pfad 1 (HETB): nur anwenden (review_lvmeter M3)
            exp = lc0 if LC_MIN <= lc0 <= emx else 0
            assert sget(e, "lc_p") == 0 and s32(sget(e, "lc")) == exp, (i, lc0, s32(sget(e, "lc")))
        else:
            exp = ref_lc(lc0, pp, m, s32(z), L.clamp_ev(ev), ewh, emx)
            assert s32(sget(e, "lc_p")) == pp and s32(sget(e, "lc")) == exp, (i, lc0, pp, m, z, ev, mx, rs,
                                                                              s32(sget(e, "lc")), exp)
        assert r0 == m - L.clamp_ev(ev) - exp, (i, r0)
        assert LC_MIN <= exp <= emx and sget(e, "ae_busy") == 0
        assert all(p <= a < p + OFF["size"] for a, _, _ in e.writes)
        n += 1
    # 5) Regelkreis: Kamera stellt die Belichtung so, dass out -> Ziel; Raster = Szene + Belichtung (Saettigung 3249)
    def loop(scene, mx=3, rs=1, z=2304, steps=60, ev=0, lag=0, hetb=False):
        cfg = {"LICHTER": 1, "LICHTER_MAX": mx, "LICHTER_RES": rs}
        if ev:
            cfg.update(DIAG=1, DIAGEV=ev)
        e.reset(cfg=cfg)
        lvset(e)
        e.per()
        lc_world(e, 1, z=z)
        E, pend, lo = 0, [], 0
        for _ in range(steps):
            cells = [min(LC_CLIP, max(0, v + E)) for v in scene]
            lc_cells(e, cells)
            m = sum(cells) // len(cells)                    # Mittel aus dem (gesaettigten) Raster
            out, _, _ = e.ae(0, e.AE, m)
            if hetb:
                e.ae(1, e.AE, m)
            lo = min(lo, s32(sget(e, "lc")))
            pend.append((z - out) // 2 if lag else z - out)  # Regelung setzt nach 'lag' Aufrufen gedaempft um
            if len(pend) > lag:
                E += pend.pop(0)
        E += sum(pend)                                      # ausstehende Korrekturen, dann Kamera mit festem Versatz
        lcf, evf = s32(sget(e, "lc")), L.clamp_ev(ev)
        for _ in range(40):
            cells = [min(LC_CLIP, max(0, v + E)) for v in scene]
            E += z - (sum(cells) // len(cells) - evf - lcf)
        cells = [min(LC_CLIP, max(0, v + E)) for v in scene]
        loop.lo = lo
        return E, L.ref_pct(cells, 1024 - 20), s32(sget(e, "lc"))
    wh = LC_CLIP - 85
    # Landschaft: Himmel (25 %) ~4,6 EV ueber dem Boden -> ohne Messung ausgebrannt, mit Messung knapp darunter
    land = [3500 + rnd.randrange(-30, 30) for _ in range(256)] + [1900 + rnd.randrange(-200, 200) for _ in range(768)]
    off, pp, lc = loop(land)
    assert lc < -256 and abs(pp - wh) < 2 * LC_DEAD and pp < LC_CLIPT, (off, pp, lc)
    n += 1
    # Verzoegerte Regelung (1..3 Aufrufe) und HETB-Aufrufe: kein Ueberschiessen im Ausgebrannt-Zweig (review M1/M3)
    for lag in (1, 2, 3):
        for hetb in (False, True):
            off, pp, lc = loop(land, lag=lag, hetb=hetb, steps=80)
            assert abs(pp - wh) < 2 * LC_DEAD and loop.lo >= lc - LC_DOWN - LC_DEAD, (lag, hetb, pp, lc, loop.lo)
            n += 1
    # RES 0: Ziel auf LC_WMAX geklemmt -> eingeschwungen, kein Pendeln zwischen den Zweigen (review M2)
    off, pp, lc = loop(land, rs=0, steps=60)
    seq = []
    for _ in range(10):
        cells = [min(LC_CLIP, max(0, v + off)) for v in land]
        lc_cells(e, cells)
        e.ae(0, e.AE, sum(cells) // 1024)
        seq.append(s32(sget(e, "lc")))
    assert len(set(seq)) == 1 and pp < LC_CLIPT and abs(pp - LC_WMAX) < 2 * LC_DEAD, (seq, pp)
    n += 1
    # ausgebrannte Flaeche (Sonne/Himmel weit ueber Saettigung): schrittweise dunkler bis unter die Saettigung
    sun = [3900] * 100 + [2304] * 924
    off, pp, lc = loop(sun)
    assert pp < LC_CLIPT and lc < -512 and abs(pp - wh) < 2 * LC_DEAD, (off, pp, lc)
    off, pp, lc = loop([9000] * 100 + [2304] * 924, steps=120)    # jenseits von 4 EV: bleibt bei -4 EV stehen
    assert lc == LC_MIN, lc
    n += 2
    # flaue Szene: Lichter weit unter Weiss -> aufhellen, aber hoechstens LICHTER_MAX (Standard +1 EV, 0 = nie)
    flat = [2304 + rnd.randrange(-100, 100) for _ in range(1024)]
    for mx in (3, 0, 9):
        off, pp, lc = loop(flat, mx=mx)
        emx = ref_lc_cfg(mx, 1)[0]
        assert lc > emx - LC_DEAD or abs(pp - wh) < 2 * LC_DEAD, (mx, lc, pp)
        assert lc <= emx and lc >= 0, (mx, lc)
        n += 1
    # Schnee: Lichter 0,5 EV unter Weiss -> aufhellen bis knapp unter Weiss
    snow = [3000 + rnd.randrange(-40, 40) for _ in range(1024)]
    off, pp, lc = loop(snow, mx=9, rs=3)
    assert lc > 0 and abs(pp - ref_lc_cfg(9, 3)[1]) < 2 * LC_DEAD, (lc, pp)
    off, pp, lc = loop(snow, mx=3, rs=3)
    assert ref_lc_cfg(3, 3)[0] - LC_DEAD < lc <= ref_lc_cfg(3, 3)[0], (lc, pp)
    n += 1
    # LICHTER_RES = 3 (1 EV Abstand), DIAGEV wirkt zusaetzlich (Versatz gleicht es aus), dynamisches Ziel
    for rs, ev, z in ((3, 0, 2304), (1, 256, 2304), (1, 0, 1792), (0, -300, 2560)):
        off, pp, lc = loop(land, rs=rs, z=z, ev=ev)
        assert abs(pp - ref_lc_cfg(3, rs)[1]) < 2 * LC_DEAD, (rs, ev, z, pp, lc)
        n += 1
    # LV-Wiedereintritt: HPER-Pause > 2 s -> Versatz 0; kurze Pause behaelt ihn
    for gap, keep in ((500, True), (2500, False)):
        e.reset(cfg={"LICHTER": 1})
        lvset(e)
        e.per()
        e.wr32(e.state() + OFF["lc"], (-400) & M32)
        e.now += gap
        e.per()
        assert s32(sget(e, "lc")) == (-400 if keep else 0), (gap, s32(sget(e, "lc")))
        n += 1
    # 6) Zeile 1: "L-1.3" nur bei aktiver Messung; mit Profil/Warnung <= 26 Zeichen; AF-Objektiv sichtbar
    for lcv, txt in ((-333, "L-1.3"), (179, "L+0.7"), (0, "L0.0"), (5, "L0.0"), (-1024, "L-4.0"), (13, "L+0.1")):
        e.reset(cfg={"LICHTER": 1})
        lvset(e, ltype=3)
        e.per()
        q = e.state()
        e.wr32(q + OFF["lc"], lcv & M32)
        e.wr32(q + OFF["lc_act"], 1)
        e.per()
        assert e.widget_text(e.CB) == txt, (lcv, e.widget_text(e.CB))
        tr = [c for c in e.lvf() if c[0] == "vc"]
        assert tr[0] == ("vc", e.CB, 1), tr
        e.wr32(q + OFF["lc_act"], 0)
        e.per()
        assert e.widget_text(e.CB) == "", e.widget_text(e.CB)
        n += 2
    e.reset(cfg={"LICHTER": 1, "LVPROF": 1, "LVWARN": 1}, scfg={"AISO_STD": "1/8000"})
    e.profiles[1] = ("Super-Takumar 1234567890 xyz", 50)
    lvset(e, prof=1, fidx=12)
    e.items[4] = 102
    e.per()
    q = e.state()
    e.wr32(q + OFF["lc"], (-333) & M32)
    e.wr32(q + OFF["lc_act"], 1)
    e.per()
    t = e.widget_text(e.CB)
    assert len(t) <= LDISP and t.endswith(" L-1.3 1/20<1/8000") and t.startswith("SUPER"), t
    e.reset(cfg={"LICHTER": 1})
    lvset(e, prof=0, fidx=12)
    e.per()
    e.wr32(e.state() + OFF["lc_act"], 1)
    e.per()
    assert e.widget_text(e.CB) == "50mm L0.0", e.widget_text(e.CB)
    n += 2
    return f"Lichtermessung: {n} Pruefungen (Schalter aus ohne Schreiben, INI-Grenzen, nur mittenbetont, {reps} Einzelschritte " \
           f"== Referenz, Regelkreis Landschaft/Verzoegerung 1-3/HETB/RES 0/Sonne/flau/Schnee/RES/DIAGEV/Ziel, LV-Pause, Zeile 1 'L-1.3' <= {LDISP})"



def selftest_sw(img, s210):
    """2.30: nur Setting 0x2AD schaltet; INI-Schluessel LVPROF/LVWARN/LVFOCUS/LICHTER/AISO ohne Wirkung"""
    e, e0 = Emu(img), Emu(s210)
    n = 0
    sc = {"AISO_STD": "1.5XF"}
    allini = {"LVPROF": 1, "LVWARN": 1, "LVFOCUS": 1, "LICHTER": 1}
    # Bits 0: wie 2.10, auch wenn die INI alles einschaltet
    for p2 in (0x00, 0x80, 0x04, 0x84, 0x64):
        for ltype, f0 in ((0, 1), (3, 1), (0, 4)):
            outs = []
            for em in (e0, e):
                em.reset(cfg=allini, scfg=sc)
                em.p2 = p2
                lvset(em, f0, 0, ltype)
                em.calls = []
                for _ in range(3 if em is e else 0):
                    em.per()
                assert not [c for c in em.calls if c[0] in ("find", "set_text", "mlens", "cfg_str")], (p2, em.calls)
                outs.append((em.lvf(), em.widget_text(em.CB), em.widget_text(em.CC)))
            assert outs[0] == outs[1] and e.state() == 0, (p2, outs)
            n += 1
    # einzelne Bits ohne INI
    for p2, ltype, exp1 in ((0x08, 0, "PENTAX-A 50-1.7"), (0x10, 0, "50mm"), (0x01, 3, ""), (0x02, 3, None)):
        e.reset(cfg={}, scfg=sc)
        e.p2 = p2
        lvset(e, ltype=ltype, prof=1, fidx=12)
        e.per()
        assert sget(e, "lvf") == ((8 >> 3) * 1 if p2 & 8 else 0) | (2 if p2 & 2 else 0) | (4 if p2 & 0x10 else 0) | \
            (8 if p2 & 1 else 0), (hex(p2), sget(e, "lvf"))
        assert sget(e, "lc_on") == (1 if p2 & 1 else 0)
        assert exp1 is None or e.widget_text(e.CB) == exp1, (hex(p2), e.widget_text(e.CB))
        assert e.widget_text(e.CC) == ("F -" if p2 & 0x10 else ""), e.widget_text(e.CC)
        n += 1
    # Zeitwarnung braucht AUTO ISO ZEIT an (Bit 2 = 0); AISO = 0 in der INI wirkt nicht mehr
    for p2, scf, warn in ((0x02, sc, True), (0x02 | 0x04, sc, False), (0x02, dict(sc, AISO="0"), True)):
        e.reset(cfg={}, scfg=scf)
        e.p2 = p2
        lvset(e, prof=0, fidx=12)
        e.items[4] = 70
        e.per()
        assert ("<" in e.widget_text(e.CB)) == warn, (hex(p2), scf, e.widget_text(e.CB))
        n += 1
    assert e.p2_reads > 0
    return f"Schalter 0x2AD: {n} Faelle (nur Bit 7/Auto-ISO trotz voller Test-INI -> LV-Zeile wie 2.10 (Referenz s210 nur " \
           f"lvf), Einzelbits mit leerer INI (Block vorhanden), Zeitwarnung nur mit AUTO ISO ZEIT an)"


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
    img = image230(res)
    s210 = L.S210_PATH.read_bytes()
    built = ROOT / "build/fwdc230b_dec_s230.bin"
    if built.exists():
        bd = built.read_bytes()
        diff = [i for i in range(0, 0x01000000, 4) if bd[i:i + 4] != img[i:i + 4]]
        assert [ROM + i for i in diff] in ([], [0x020001F0]), [hex(ROM + i) for i in diff[:8]]
        print("Image: Emulator-Image == build/fwdc230b_dec_s230.bin (ausser Ausgleichswort 0x020001F0)")
    print(selftest_fw(res, img))
    print(selftest_audit(code, sym))
    print(selftest_reuse(img, s210, a.quick))
    print(selftest_off(img, s210))
    print(selftest_contract(img))
    print(selftest_lines(img))
    print(selftest_focusline(img))
    print(selftest_extreme(img))
    print(selftest_sw(img, s210))
    print(selftest_lichter(img, a.quick))
    print(selftest_stack(img))
    print(f"MLVN: {len(code)} B @0x{LV_ADDR:08X} (Slot {LV_SLOT:#x}, Code bis {sym['__lvd_code_end']:#x}), Zustand "
          f"{OFF['size']} B; Selbsttests 2.30 (LV) OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
