#!/usr/bin/env python3
"""
build_stage_lvdiag2.py — Stufe 2.24 "lvdiag2" (Diagnose in RAM sammeln, Datei nur beim Oeffnen von [Firmware Info]),
Basis 2.10 (LV-Zeile wie 2.10: HLVF2 bleibt), Rueckweg 2.25. Notiz: notes/stage_lvdiag2.md. Quelle tools/mod/mod_lvdiag2.c.
Image 2.24 = s210 + MLVK + HPER3/HETA3/HETB3 (Stellen wie HPER/HETA/HETB) + HFWI + Version.

  MLVK   C-Blob 0x02B26000 (Slot 0x4000): +0 hper_stub, +4 heta_stub, +8 hetb_stub, +0xC hfwi_stub.
  HFWI   0x0245F694 (FUN_0245f62c, [Firmware Info]): bl 0x025d671c -> bl MLVK+0xC (Original zuerst, dann Datei).

  PYTHONPATH=build/pytools:build/pylib python3 tools/cave/build_stage_lvdiag2.py [--quick|--entries|--check]
"""
import argparse, random, re, struct, sys, tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT / "tools/cave"))
sys.path.insert(0, str(ROOT / "tools"))
import build_stage12 as s12                     # noqa: E402
import build_stage_eye2 as e2                   # noqa: E402
import build_stage_hpdiag as H                  # noqa: E402
import build_stage_lvdiag as L                  # noqa: E402
import build_stage_lvlog as G                   # noqa: E402
import build_stage_cfg as CFG                   # noqa: E402

ROM, M32 = 0x02000000, 0xFFFFFFFF
DEC = L.DEC
MOD_DIR = ROOT / "tools/mod"
LV_ADDR, LV_SLOT = 0x02B26000, 0x4000
LVK_MAGIC = 0x314B564C
HFWI_AT, FWLS = 0x0245F694, 0x025D671C
HFWI_ORIG = bytes.fromhex("20dc05eb")
VER_RE = rb"2\.24"                               # Kopfzeile der DIAG-Datei (Nachfolger 2.26 setzt es neu)
BUF_SIZE, BUF_RESERVE, BUF_AREA = 256 * 1024, 16 * 1024, 0x44000000
FW = dict(cfg_int=0x02AF2408, malloc=0x0270C56C, set_get=0x02701EF4, lens_type=0x026F5038, otm=0x024C4768,
          dc_inval=0x0272C734, aeb_ctor=0x026EAD78, aeb_copy=0x026EAEBC, aeb_get=0x026EB180, aeb_dtor=0x026EB16C,
          cam_mgr=0x024FBFE0, drv_idx=0x026EFF28, ready=0x026F0CEC, wrok=0x026F0D10, mkdir=0x026F0444, open=0x026EFF48,
          write=0x026F012C, close=0x026F000C, fwls=FWLS)
LDNAME = dict(cfg_int="mod_cfg_int", malloc="fw_malloc", set_get="fw_set_get", lens_type="fw_lens_type", otm="fw_get_otm",
              dc_inval="fw_dc_inval", aeb_ctor="fw_aeb_ctor", aeb_copy="fw_aeb_copy", aeb_get="fw_aeb_get",
              aeb_dtor="fw_aeb_dtor", cam_mgr="fw_cam_mgr", drv_idx="fw_drv_idx", ready="fw_fs_ready", wrok="fw_fs_wrok",
              mkdir="fw_fs_mkdir", open="fw_fs_open", write="fw_fs_write", close="fw_fs_close", fwls="fw_fwls")
NEW = ("MLVK", "HPER3", "HETA3", "HETB3", "HFWI")
VERSIONS = {224: "2.10 + Diagnose in RAM (DIAG=1, alle Werte + Zeile je Ausloesung), Datei D:\\MODLOG\\DIAGnnnn.TXT beim "
                 "Oeffnen von [Firmware Info] (MLVK/HPER3/HETA3/HETB3/HFWI), LV-Anzeige wie 2.10",
            225: "Rollback 13r nach Stufe 2.24"}
DESC_MLVK = ("C-Blob 2.24 (zig, tools/mod/mod_lvdiag2.c): DIAG 1..4 sammelt alle Diagnosewerte (AE-Schnappschuss/DIAGEV, "
             "Items, Fokus-Kern, LV-Puffer, Zeile je Ausloesung mit Vorher/Nachher) in einen RAM-Puffer 256 KiB (einmal "
             "Malloc, S-Zeilen Vorrang, letzte 16 KiB nur S); kein Display, keine Task; beim Oeffnen von [Firmware Info] "
             "neue Datei D:\\MODLOG\\DIAGnnnn.TXT (nie ueberschreiben), danach Puffer leer")
DESC = {"HPER3": L.DESC_HPER.replace("MLVI", "MLVK").replace("Tickzaehler/Zeilen/Fokus-Kern", "Messwerte sammeln") +
                 "; ersetzt HPER",
        "HETA3": L.DESC_HETA.replace("MLVI", "MLVK") + "; ersetzt HETA",
        "HETB3": L.DESC_HETB.replace("MLVI", "MLVK") + "; ersetzt HETB",
        "HFWI": ("FUN_0245f62c ([Firmware Info]): bl 0x025d671c (FWLS-Suche) -> bl MLVK+0xC (hfwi_stub: Original mit "
                 "unveraenderten Argumenten, dann bei DIAG und vollem Puffer Datei D:\\MODLOG\\DIAGnnnn.TXT; r0 = "
                 "Originalrueckgabe, r1-r3/ip/Flags wie nach dem Original)")}
SITES = {"HPER3": (L.HPER_AT, L.HPER_ORIG, 0, 0xE, True), "HETA3": (L.HETA_AT, L.HETA_ORIG, 4, 0xE, True),
         "HETB3": (L.HETB_AT, L.HETB_ORIG, 8, 0xE, True), "HFWI": (HFWI_AT, HFWI_ORIG, 12, 0xE, True)}
LVK_VENEER = """
    b     hper_stub
    b     heta_stub
    b     hetb_stub
    b     hfwi_stub
hper_stub:
    push  {{r0, r1, r2, r3, ip, lr}}
    mrs   r1, apsr
    push  {{r1, r2}}
    mov   r0, r4
    bl    {lvd_per}
    pop   {{r1, r2}}
    msr   apsr_nzcvq, r1
    pop   {{r0, r1, r2, r3, ip, lr}}
    ldr   r0, [r4, #0x158]
    bx    lr
heta_stub:
    push  {{r4, r5, r6, lr}}
    mrs   r5, apsr
    mov   r1, r0
    mov   r0, r4
    mov   r2, #0
    bl    {lvd_ae}
    msr   apsr_nzcvq, r5
    pop   {{r4, r5, r6, lr}}
    mov   r1, r0
    bx    lr
hetb_stub:
    push  {{r4, r5, r6, lr}}
    mrs   r5, apsr
    mov   r1, r0
    mov   r0, r4
    mov   r2, #1
    bl    {lvd_ae}
    msr   apsr_nzcvq, r5
    pop   {{r4, r5, r6, lr}}
    movw  r1, #0x6c68
    bx    lr
hfwi_stub:
    push  {{r4, lr}}
    bl    {fwls}
    push  {{r0, r1, r2, r3, ip, lr}}
    mrs   r1, apsr
    push  {{r1, r2, r3, r4}}
    bl    {lvk_fwi}
    pop   {{r1, r2, r3, r4}}
    msr   apsr_nzcvq, r1
    pop   {{r0, r1, r2, r3, ip, lr}}
    pop   {{r4, pc}}
"""


# ===========================================================================
# Bau
# ===========================================================================
def build():
    v = e2.zig("version", capture=True).stdout.strip()
    assert v == e2.ZIG_VERSION, f"zig {v} != {e2.ZIG_VERSION}"
    elf = Path(tempfile.mkdtemp()) / "mlvk.elf"
    e2.zig("cc", *e2.CFLAGS, "-Os", "-g", "-I", str(MOD_DIR), str(MOD_DIR / "mod_lvdiag2.c"), "-o", str(elf), "-T",
           str(MOD_DIR / "mod_lvdiag2.ld"), "-Wl,--gc-sections", "-Wl,--entry=lvd_entry", capture=True)
    code, sym = H._text(elf.read_bytes(), LV_ADDR)
    code += b"\xff" * (-len(code) % 4)
    assert sym["lvd_entry"] == LV_ADDR and len(code) <= LV_SLOT, (hex(sym["lvd_entry"]), len(code))
    return code, sym


def _versions():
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
    e = {"MLVK": (LV_ADDR, b"\xff" * len(code), code, DESC_MLVK)}
    for k, (at, orig, off, cond, link) in SITES.items():
        e[k] = (at, orig, L.b_insn(at, LV_ADDR + off, cond=cond, link=link), DESC[k])
    e.update(_versions())
    return e


def image224(e):
    d = bytearray(L.S210_PATH.read_bytes())
    for k in NEW:
        a, o, n, _ = e[k]
        assert bytes(d[a - ROM:a - ROM + len(o)]) == o, f"s210: {k} belegt"
        d[a - ROM:a - ROM + len(n)] = n
    for k in ("VN224A", "VN224B", "V224A", "V224B"):
        a, o, n, _ = e[k]
        assert bytes(d[a - ROM:a - ROM + len(n)]) in (bytes([10, 2]), b"2.10"), f"s210: {k}"
        d[a - ROM:a - ROM + len(n)] = n
    return bytes(d)


# ===========================================================================
# Firmware-Fakten
# ===========================================================================
dis, u32 = L.dis, L.u32


def live_after_hfwi():
    """Nach 0x0245F698 (beide Pfade) bis zum naechsten bl: r1-r3/ip/lr nicht gelesen bevor geschrieben; Flags erst nach
    cmp r0 gelesen; r0 wird ausgewertet (Rueckgabe)."""
    from capstone import Cs, CS_ARCH_ARM, CS_MODE_ARM
    from capstone.arm import ARM_CC_AL
    md = Cs(CS_ARCH_ARM, CS_MODE_ARM)
    md.detail = True
    out = {}
    for start, stop in ((0x0245F698, 0x0245F6AC), (0x0245F724, 0x0245F72C)):
        live, flags_set, n = {"r1", "r2", "r3", "ip", "lr"}, start != 0x0245F698, 0
        reads0 = False
        for i in md.disasm(DEC[start - ROM:stop - ROM], start):
            rd, wr_ = i.regs_access()
            rn = {i.reg_name(r) for r in rd}
            assert not (rn & live), (hex(i.address), i.mnemonic, i.op_str)
            if "r0" in rn and start == 0x0245F698:
                reads0 = True
            if i.cc != ARM_CC_AL:
                assert flags_set, f"Flags vor dem Setzen gelesen {i.address:#x}"
            if i.update_flags:
                flags_set = True
            live -= {i.reg_name(r) for r in wr_}
            n += 1
        out[start] = n
        if start == 0x0245F698:
            assert reads0, "r0 (Rueckgabe) wird ausgewertet"
    return out


def selftest_fw(e, img):
    L.LV_ADDR = LV_ADDR
    alias = dict(e)
    alias["MLVI"] = e["MLVK"]
    base = L.selftest_fw(alias, img)
    # HFWI: Stelle, einziger Aufrufer, Kontext
    f = dis(0x0245F62C, 0xF8)
    assert f[0] == "push {r4, r5, lr}" and f[2] == "sub sp, sp, #0x2c", f[:3]
    assert DEC[HFWI_AT - ROM:HFWI_AT - ROM + 4] == HFWI_ORIG and s12.branch_target(HFWI_ORIG, HFWI_AT)[0] == FWLS
    i = (HFWI_AT - 0x0245F62C) // 4
    assert f[i - 3:i + 5] == ["mov r2, r0", "ldr r0, [r4, #0xf0]", "add r1, sp, #0x24", "bl #0x25d671c",
                              "ldr r5, [pc, #0x258]", "cmp r0, #0", "beq #0x245f724", "ldr r0, [r4, #0xf4]"], f[i - 3:i + 5]
    assert dis(0x0245F724, 8) == ["mov r1, r5", "mov r0, r4"]
    from apply_patch import PATCHES
    for k, (a, _, n, _) in PATCHES.items():
        if k in NEW or k in e:
            continue
        assert a + len(n) <= HFWI_AT or HFWI_AT + 4 <= a, f"HFWI-Stelle von {k} belegt"
        assert a + len(n) <= LV_ADDR or LV_ADDR + LV_SLOT <= a, f"{k} im Slot MLVK"
    callers = lambda t: [ROM + off for off in range(0x2E0000, 0xA80000, 4)
                         if (lambda w: (w >> 24) & 0xF in (0xA, 0xB) and (w >> 28) != 0xF and
                             ROM + off + 8 + ((((w & 0xFFFFFF) ^ 0x800000) - 0x800000) << 2) == t)
                         (struct.unpack_from("<I", DEC, off)[0])]
    assert callers(FWLS) == [HFWI_AT] and callers(0x0245F62C) == [0x0245F830], "einzige Aufrufer"
    assert dis(FWLS, 8) == ["push {r4, r5, r6, r7, r8, sb, lr}", "mov r4, r0"], "FUN_025d671c (Datei-API, 152 B Rahmen)"
    nlive = live_after_hfwi()
    # HMENS (fd3) bleibt: 0x0245F710 in s210 = bl FD3SN4 0x02AE0000
    s210 = L.S210_PATH.read_bytes()
    assert s12.branch_target(s210[0x0245F710 - ROM:0x0245F714 - ROM], 0x0245F710)[0] == 0x02AE0000
    assert img[0x0245F710 - ROM:0x0245F714 - ROM] == s210[0x0245F710 - ROM:0x0245F714 - ROM]
    # Datei-API == MODC2 (Adressen), mkdir
    ldm = (MOD_DIR / "mod_cfgd.ld").read_text() + (MOD_DIR / "mod_boot2.ld").read_text()
    for k in ("drv_idx", "ready", "wrok", "mkdir", "open", "write", "close"):
        assert int(re.search(rf"\b{LDNAME[k]}\s*=\s*(0x[0-9A-Fa-f]+)", ldm).group(1), 16) == FW[k], k
    assert dis(0x02572DC8, 0x10)[:3] == ["cmp r1, #0", "mov r0, #0", "movweq r0, #0x102"], "Modus 0 = O_CREAT|O_RDWR"
    # Cave
    for img_ in (DEC, s210):
        assert img_[LV_ADDR - ROM:LV_ADDR + LV_SLOT - ROM] == b"\xff" * LV_SLOT
    ld = (MOD_DIR / "mod_lvdiag2.ld").read_text()
    for k, nm in LDNAME.items():
        assert int(re.search(rf"\b{nm}\s*=\s*(0x[0-9A-Fa-f]+)", ld).group(1), 16) == FW[k], k
    return base + f"; neu: HFWI 0x0245F694 (bl FUN_025d671c, einziger Aufrufer; FUN_0245f62c nur aus 0x0245F830), danach " \
                  f"r1-r3/ip/lr/Flags tot ({nlive[0x0245F698]}+{nlive[0x0245F724]} Befehle, r0 ausgewertet), HMENS/FD3SN4 " \
                  f"unveraendert, Datei-API == MODC2/MBOOT2, Cave {LV_ADDR:#x}+{LV_SLOT:#x} frei, .ld == FW"


def selftest_audit(code, sym):
    from capstone import Cs, CS_ARCH_ARM, CS_MODE_ARM
    md = Cs(CS_ARCH_ARM, CS_MODE_ARM)
    cend = sym["__lvd_code_end"]
    src = LVK_VENEER.format(lvd_per=f"{sym['lvd_per']:#x}", lvd_ae=f"{sym['lvd_ae']:#x}", lvk_fwi=f"{sym['lvk_fwi']:#x}",
                            fwls=f"{FWLS:#x}")
    exp = s12.asm(src, LV_ADDR)
    ven_end = LV_ADDR + len(exp)
    assert code[:len(exp)] == exp, "Huellen != LVK_VENEER"
    n, ext, a = 0, set(), LV_ADDR
    for i in md.disasm(code[:cend - LV_ADDR], LV_ADDR):
        a = i.address + i.size
        n += 1
        m, op = i.mnemonic, i.op_str
        bad = ("udiv", "sdiv", "svc", "mrc", "mcr", "ldrex", "strex", "cps", "tbb", "tbh", "bkpt", "smc", "wfi")
        assert not (m in bad or m.startswith("v")), f"verboten {i.address:#x} {m}"
        if m in ("mrs", "msr"):
            assert i.address < ven_end and "apsr" in op, f"{m} {i.address:#x}"
        assert not m.startswith("blx") and not (m.startswith("bx") and op != "lr"), f"indirekt {i.address:#x} {m} {op}"
        assert not (m.startswith(("ldr", "mov", "add", "sub", "ldm", "and", "orr", "eor", "rsb")) and op.startswith("pc")), \
            f"pc-Ziel {i.address:#x} {m} {op}"
        if m.startswith("pop") or m.startswith("ldm"):
            assert "pc" not in op or m.startswith("pop"), f"{i.address:#x} {m} {op}"
        if m in ("b", "bl") or (m.startswith("b") and len(m) <= 4 and op.startswith("#")):
            tgt = int(op[1:], 16)
            if not LV_ADDR <= tgt < cend:
                ext.add(tgt)
    assert a == cend, f"Disassembly bricht ab bei {a:#x}"
    assert ext == set(FW.values()), ([hex(x) for x in sorted(ext - set(FW.values()))],
                                     [hex(x) for x in sorted(set(FW.values()) - ext)])
    for k, nm in enumerate(("hper_stub", "heta_stub", "hetb_stub", "hfwi_stub")):
        assert s12.branch_target(code[4 * k:4 * k + 4], LV_ADDR + 4 * k)[0] == sym[nm]
    return f"Audit: {n} Befehle bis {cend:#x}, kein indirekter Sprung, externe Ziele genau {len(FW)} (ohne Text-/Task-/" \
           f"seek-API), Huellen == LVK_VENEER ({len(exp)} B)"


# ===========================================================================
# Emulator
# ===========================================================================
class Emu(G.Emu):
    def __init__(self, img, blk_bytes=None):
        from unicorn import UC_HOOK_CODE
        super().__init__(img, blk_bytes)
        self.uc.mem_map(BUF_AREA, 0x00080000)
        for k in ("mkdir", "fwls"):
            a = FW[k]
            self.uc.mem_write(a, bytes.fromhex("1eff2fe1"))
            self.uc.hook_add(UC_HOOK_CODE, self._stub, begin=a, end=a)
            self.stubs[a] = k
        self.uc.hook_add(UC_HOOK_CODE, self._sp, begin=LV_ADDR, end=LV_ADDR + LV_SLOT)
        self.reset()

    def reset(self, cfg=None, blk=True):
        super().reset(cfg, blk)
        self.fwls_regs = None
        self.dfiles = {}
        self.dlog = []
        self.created = []

    def _stub(self, uc, a, size, _):
        k = self.stubs[a]
        if k == "malloc" and self.malloc_ret is None and self.r("r1") == BUF_SIZE:
            assert self.r("r0") == 0 and self.r("r2") == 0
            self.calls.append(("malloc", BUF_SIZE))           # eigener Zaehler: mallocs zaehlt nur den Zustand
            ret = 0 if "bufmalloc" in self.fail else BUF_AREA
            self.w("r0", ret)
            self.w("pc", self.r("lr"))
            return
        if k in ("open", "write", "close", "mkdir", "fwls"):
            r0, r1, r2, r3 = (self.r(f"r{i}") for i in range(4))
            ret = 0
            if k == "fwls":
                self.calls.append(("fwls", r0, r1, r2))
                if self.fwls_regs:
                    for n, v in self.fwls_regs.items():
                        self.w(n, v)
                    self.w("pc", self.r("lr"))
                    return
                ret = 1
            elif k == "mkdir":
                assert self._cstr(r1, 16) == "D:\\MODLOG"
                self.dlog.append(("mkdir",))
                ret = 1
            elif k == "open":
                p = self._cstr(r1, 40)
                assert r0 == self.FSO and re.fullmatch(r"D:\\MODLOG\\DIAG\d{4}\.TXT", p) and r2 in (0, 1), (p, r2)
                self.dlog.append(("open", p, r2))
                if r2 == 1:
                    if p in self.dfiles:
                        self.hn += 1
                        self.handles[self.hn] = [p, 0]
                        uc.mem_write(r3, struct.pack("<I", self.hn))
                        ret = 1
                else:
                    assert p not in self.dfiles, f"vorhandene Datei {p} zum Schreiben geoeffnet"
                    if "open" in self.fail:
                        ret = 0
                    else:
                        self.dfiles[p] = bytearray()
                        self.created.append(p)
                        self.hn += 1
                        self.handles[self.hn] = [p, 0]
                        uc.mem_write(r3, struct.pack("<I", self.hn))
                        ret = 1
            elif k == "write":
                assert r1 in self.handles
                data = self.rd(r2, r3)
                self.dlog.append(("write", r3))
                if "write" in self.fail:
                    ret = 0
                else:
                    p, pos = self.handles[r1]
                    self.dfiles[p][pos:pos + len(data)] = data
                    self.handles[r1][1] = pos + len(data)
                    ret = 1
            elif k == "close":
                self.dlog.append(("close",))
                if r1 in self.handles:
                    del self.handles[r1]
                    ret = 0 if "close" in self.fail else 1
            self.calls.append((k,))
            self.w("r0", ret)
            self.w("pc", self.r("lr"))
            return
        return super()._stub(uc, a, size, _)

    def state(self):
        p = self.rd32(self.BLK + L.RES0) if self.rd32(L.ANCHOR) == L.MAGIC2 else 0
        return p if p and self.rd32(p) == LVK_MAGIC else 0

    def fwi(self, regs_after=None):
        """HFWI-Stelle: bl 0x0245F694 bis 0x0245F698; liefert Registerstand danach"""
        rnd = random.Random(len(self.calls) + 7)
        regs = {f"r{i}": rnd.getrandbits(32) for i in range(13)}
        regs.update(sp=self.SP0, lr=0x0BADBAD0)
        self.fwls_regs = regs_after
        self.minsp = self.SP0
        self.run(HFWI_AT, HFWI_AT + 4, regs, count=50_000_000)
        self.fwls_regs = None
        got = self.snap_regs()
        for n in ("r4", "r5", "r6", "r7", "r8", "r9", "r10", "r11"):
            assert got[n] == regs[n], f"HFWI: {n}"
        assert got["sp"] == self.SP0                       # lr: nach dem Original undefiniert, danach tot (live_after_hfwi)
        return got


OFF = {}


def offsets():
    names = ["magic", "self", "diag", "ev", "ae_n0", "ae_n1", "ae_w", "ae_h", "ae_cnt", "ae_mean", "ae_tgt", "ae_out",
             "ae_p98", "ae_p50", "ae_max", "ae_vmax", "ae_mode", "ae_c184", "ae_bad", "ae_busy", "tick", "nb", "b_tick",
             "b_ms", "b_ae0", "b_ae1", "b_lv", "r_per10", "r_ae0", "r_ae1", "r_lv"]
    names += ["fm_" + k for k in G.FM2]
    names += ["it_" + k for k in ("tv", "av", "sv", "w", "b", "ok")] + ["pr_it_" + k for k in ("tv", "av", "sv", "w", "b", "ok")]
    names += ["prof", "fidx", "typ", "pr_mean", "pr_tgt", "pr_out", "pr_p98", "pr_ms", "pr_ok", "sh_cnt", "sh_ok", "sh_n",
              "buf", "blen", "btries", "drop_p", "drop_s", "lines", "k0", "k1", "k2", "k3", "kok", "wr_n", "wr_st",
              "wr_num", "fnext", "wr_bytes", "wr_try", "ae_skip"]
    for i, n in enumerate(names):
        OFF[n] = 4 * i
    OFF["hist"] = 4 * len(names)
    OFF["path"] = OFF["hist"] + 128
    OFF["size"] = OFF["path"] + 32
    assert OFF["tick"] == 0x50


def sget(e, k):
    return e.rd32(e.state() + OFF[k])


def sset(e, k, v):
    e.wr32(e.state() + OFF[k], v)


def buf_lines(e):
    p = e.state()
    n = sget(e, "blen")
    raw = e.rd(sget(e, "buf"), n) if n else b""
    return raw.decode("latin-1").split("\r\n")[:-1] if raw else []


def mk(e, diag=1, ev=0):
    e.reset(cfg={"DIAG": diag, "DIAGEV": ev})
    e.per()


# ===========================================================================
# Selbsttests
# ===========================================================================
def selftest_reuse(img, s210, quick):
    out = [L.selftest_diag0(img, s210), L.selftest_ae(img, quick), L.selftest_lifecycle(img), L.selftest_integration(img)]
    return "\n".join("  (2.20) " + x for x in out)


def selftest_lv_as_210(img, s210):
    """LV-Zeile bei DIAG=1..4 und DIAGEV wie 2.10 (kein Overlay): ganze FUN_0230cd88 aufrufgleich, HPER schreibt keine
    Texte (kein find/set_text)"""
    e, e0 = Emu(img), Emu(s210)
    n = 0
    for cfg in ({"DIAG": 1}, {"DIAG": 4, "DIAGEV": 256}, {"DIAG": 2}):
        for ltype, f0, f1, low in ((0, 1, 0, 0), (2, 5, 0, 1), (3, 1, 0, 0), (0, 4, 0, 0), (1, 1, 1, 0)):
            outs = []
            for em in (e0, e):
                em.reset(cfg=cfg)
                em.ltype, em.low = ltype, low
                em.wr8(em.SCR + 0xF0, f0)
                em.wr8(em.SCR + 0xF1, f1)
                em.calls = []
                for _ in range(3 if em is e else 0):           # 2.10 hat an der HPER-Stelle das Original
                    em.per()
                assert not [c for c in em.calls if c[0] in ("find", "set_text")], "HPER setzt Text"
                tr = em.lvf()
                outs.append((tr, em.widget_text(em.CB), em.widget_text(em.CC), em.rd(em.CB, 0x30)))
            assert outs[0] == outs[1], (cfg, ltype, f0)
            n += 1
    return f"LV-Anzeige wie 2.10 bei DIAG 1/2/4 (+DIAGEV): {n} Faelle aufrufgleich mit dem Image 2.10, kein Overlay"


def selftest_buffer(img):
    e = Emu(img)
    lv = L.LvWorld(e)
    n = 0
    # Inhalt: je 10 Ticks A/I/L/F; K nur bei Aenderung; S-Zeile mit Vorher/Nachher
    mk(e, 1)
    lv.W, lv.H, lv.S, lv.BH = 2000, 570, 2016, 570
    lv.install()
    e.uc.mem_write(lv.lvs + 0x9C8C, bytes.fromhex("58DC924558F14A46AABBCCDDEEFF0011"))
    p = e.state()
    assert sget(e, "buf") == BUF_AREA
    for _ in range(25):
        e.now += 92
        e.per()
    ls = buf_lines(e)
    kinds = [x[9] for x in ls]
    assert kinds == list("AILF") * 3, kinds
    for x in ls:
        assert re.fullmatch(r"\d{8} .{1,106}", x), x
    lines_l = [x[9:] for x in ls if x[9] == "L"]
    assert " K58DC924558F14A46AABBCCDDEEFF0011" in lines_l[1] or " K58DC9245" in "".join(lines_l)
    assert sum(" K" in x for x in lines_l) == 1, lines_l              # K nur beim ersten Mal (unveraendert)
    e.uc.mem_write(lv.lvs + 0x9C8C, b"\x01" * 16)
    for _ in range(10):
        e.per()
    assert " K01010101" in buf_lines(e)[-2], buf_lines(e)[-2]
    n += 3
    e.items = {4: 102, 5: 80, 6: 64, 0x12: 0, 0x1E: 0xD6}
    e.wr32(p + OFF["ae_mean"], 2304)
    e.per()
    t_pre = e.now
    e.wr32(p + OFF["ae_mean"], 9999)
    e.items = {4: 98, 5: 80, 6: 72, 0x12: 0, 0x1E: 0xD6}
    e.shots += 2
    e.per()
    sl = [x[9:] for x in buf_lines(e) if x[9] == "S"]
    assert len(sl) == 1 and sl[0].startswith(f"S N{e.shots} +2 P{t_pre} M2304 ") and \
        "TV102 AV80 SV64 W0 B00D6 / TV98 AV80 SV72 W0 B00D6" in sl[0], sl
    n += 1
    # Puffer fast voll: Periodik verworfen, S hat Vorrang; ganz voll: auch S verworfen; nie ueber BUF_SIZE
    mk(e, 1)
    lv.install()
    sset(e, "blen", BUF_SIZE - BUF_RESERVE - 50)
    for _ in range(25):
        e.now += 92
        e.per()
    assert sget(e, "drop_p") >= 2 and sget(e, "blen") <= BUF_SIZE - BUF_RESERVE, (sget(e, "drop_p"), sget(e, "blen"))
    k0 = sget(e, "blen")
    for _ in range(5):
        e.shots += 1
        e.per()
    assert sget(e, "blen") > k0 and sget(e, "drop_s") == 0
    sset(e, "blen", BUF_SIZE - 60)
    e.shots += 1
    e.per()
    assert sget(e, "drop_s") == 1 and sget(e, "blen") == BUF_SIZE - 60
    sset(e, "blen", BUF_SIZE)
    for _ in range(12):
        e.shots += 1
        e.per()
    assert sget(e, "blen") == BUF_SIZE and sget(e, "drop_s") == 13
    n += 3
    # Puffer-Malloc scheitert: hoechstens 4 Versuche, sonst nichts
    e.reset(cfg={"DIAG": 1})
    e.fail = {"bufmalloc"}
    for _ in range(10):
        e.per()
    assert sget(e, "buf") == 0 and sget(e, "btries") == 4 and len([c for c in e.calls if c == ("malloc", BUF_SIZE)]) == 4
    n += 1
    # Extremwerte: Schreibwaechter (nur Zustand + Puffer), Zeilen <= 106
    for pat in (0xFFFFFFFF, 0x80000000, 0x7FFFFFFF):
        mk(e, 1)
        G.big(lv)
        lv.install()
        e.items = {k: pat for k in (4, 5, 6, 0x12, 0x1E)}
        e.prof = e.fidx = e.ltype = pat
        p = e.state()
        e.uc.mem_write(p + OFF["size"], b"\xA5" * 0x40)
        for off in range(0x10, OFF["hist"], 4):
            if off not in (OFF["buf"], OFF["blen"]):
                e.wr32(p + off, pat)
        e.wr32(p + OFF["ae_busy"], 0)
        e.wr32(p + OFF["b_tick"], e.rd32(p + OFF["tick"]) - 20)
        e.shots = pat
        e.watch, e.writes = True, []
        e.per()
        e.watch = False
        for a, sz, _ in e.writes:
            assert (p <= a < p + OFF["size"]) or (BUF_AREA <= a < BUF_AREA + BUF_SIZE), (hex(pat), hex(a))
        assert e.rd(p + OFF["size"], 0x40) == b"\xA5" * 0x40
        for x in buf_lines(e):
            assert len(x) <= 8 + 1 + 106, x
        n += 1
    return f"Puffer: {n} Pruefungen (A/I/L/F je 10 Ticks, K nur bei Aenderung, S mit Vorher/Nachher, Reserve 16 KiB nur S, " \
           f"voll -> verworfen gezaehlt, Malloc 4 Versuche, Extremwerte nur Zustand/Puffer beschrieben)"


def fill(e, ticks=25):
    for _ in range(ticks):
        e.now += 92
        e.per()


def selftest_fwi(img, s210):
    """[Firmware Info]: Register nach dem Stub == nach dem Original (alles ausser Speicher); Datei/Nummern/Fehler"""
    e, e0 = Emu(img), Emu(s210)
    rnd = random.Random(224)
    n = 0
    # Registervertrag: Zufallsregister nach dem Original (r0..r3, ip, Flags) -> nach dem Stub gleich, in allen Faellen
    for case in ("off", "empty", "write", "fail"):
        for _ in range(4):
            after = {f"r{i}": rnd.getrandbits(32) for i in (0, 1, 2, 3, 12)}
            cp = rnd.getrandbits(5) << 27
            for em in (e0, e):
                em.reset(cfg={"DIAG": 0 if case == "off" else 1})
                if case != "off" and em is e:                   # 2.10: HPER-Stelle ist das Original
                    fill(em, 1 if case == "empty" else 25)
                    if case == "empty" and em.state():
                        sset(em, "blen", 0)
                    em.fail = {"write"} if case == "fail" else set()
            outs = []
            for em in (e0, e):
                em.w("cpsr", (em.r("cpsr") & 0x07FFFFFF) | cp)
                regs = dict(after)
                got = em.fwi(regs_after={**regs, "cpsr": (em.r("cpsr") & 0x07FFFFFF) | cp})
                outs.append({k: got[k] for k in ("r0", "r1", "r2", "r3", "r12")} | {"f": got["cpsr"] >> 27})
            assert outs[0] == outs[1] and outs[1]["r0"] == after["r0"], (case, outs)
            fw = [c for c in e.calls if c[0] == "fwls"]
            assert len(fw) == 1, fw
            n += 1
    # DIAG=0 / leerer Puffer: kein Datei-API
    for cfg in ({}, {"DIAG": 0}, {"DIAG": 1}):
        e.reset(cfg=cfg)
        if cfg.get("DIAG"):
            e.per()
            sset(e, "blen", 0)
        e.fwi()
        assert not e.dlog, (cfg, e.dlog)
        n += 1
    # Normalfall: neue Datei DIAG0001 = Kopf + Puffer, danach Puffer leer; zweites Oeffnen ohne neue Daten: nichts
    mk(e, 1)
    fill(e, 30)
    e.shots += 1
    e.per()
    raw = e.rd(sget(e, "buf"), sget(e, "blen"))
    nl = sget(e, "lines")
    e.fwi()
    assert e.created == ["D:\\MODLOG\\DIAG0001.TXT"], e.created
    f = bytes(e.dfiles["D:\\MODLOG\\DIAG0001.TXT"])
    head, body = f.split(b"\r\n", 1)
    assert body == raw and re.fullmatch(rb"DIAG " + VER_RE + rb" F1 Z%d B%d DP0 DS0 S1 W0 E0 T\d+" % (nl, len(raw)), head), head
    assert sget(e, "blen") == 0 and sget(e, "wr_n") == 1 and chr(sget(e, "wr_st")) == "O" and not e.handles
    e.dlog = []
    e.fwi()
    assert not e.dlog
    n += 2
    # Nummern: vorhandene 1..5 -> 6; Luecke wird genommen, nie eine vorhandene; naechstes Oeffnen weiter hinten
    for exist, exp in (({1, 2, 3, 4, 5}, 6), ({1, 2, 3, 7}, 4), (set(range(1, 40)), 40), ({2}, 1), (set(), 1)):
        mk(e, 1)
        for k in exist:
            e.dfiles[f"D:\\MODLOG\\DIAG{k:04d}.TXT"] = bytearray(b"alt")
        fill(e, 12)
        e.fwi()
        assert e.created == [f"D:\\MODLOG\\DIAG{exp:04d}.TXT"], (exist, e.created)
        for k in exist:
            assert e.dfiles[f"D:\\MODLOG\\DIAG{k:04d}.TXT"] == b"alt"
        fill(e, 12)
        e.fwi()
        assert len(e.created) == 2 and int(e.created[1][-8:-4]) > exp, e.created
        n += 1
    mk(e, 1)
    for k in range(1, 10000):
        e.dfiles[f"D:\\MODLOG\\DIAG{k:04d}.TXT"] = bytearray()
    fill(e, 12)
    e.fwi()
    assert not e.created and chr(sget(e, "wr_st")) == "V" and sget(e, "blen") > 0
    probes = len([x for x in e.dlog if x[0] == "open"])
    assert probes < 40, probes
    n += 1
    # Fehler: Karte fehlt / gesperrt -> kein open; open/write/close-Fehler -> Puffer bleibt, naechstes Mal neue Nummer
    for cond, st in (("ready", "M"), ("mount", "M"), ("wrok", "P")):
        mk(e, 1)
        fill(e, 12)
        if cond == "mount":
            e.wr32(e.ARR + 4, 0)
        else:
            setattr(e, cond, 0)
        e.fwi()
        assert not [x for x in e.dlog if x[0] == "open"] and chr(sget(e, "wr_st")) == st and sget(e, "blen") > 0
        n += 1
    for f, st in (("open", "A"), ("write", "B"), ("close", "C")):
        mk(e, 1)
        fill(e, 12)
        bl = sget(e, "blen")
        e.fail = {f}
        e.fwi()
        assert chr(sget(e, "wr_st")) == st and sget(e, "blen") == bl and not e.handles, (f, chr(sget(e, "wr_st")))
        e.fail = set()
        first = list(e.created)
        e.fwi()
        assert chr(sget(e, "wr_st")) == "O" and sget(e, "blen") == 0
        assert e.created[-1] not in first and (not first or int(e.created[-1][-8:-4]) > int(first[-1][-8:-4]))
        n += 1
    return f"Firmware Info: {n} Faelle (r0-r3/ip/Flags nach dem Stub == nach dem Original in 16 Laeufen, kein Datei-API " \
           f"ohne DIAG/Daten, Kopf + Puffer bytegenau, Nummern 1..9999 nie ueberschreiben, voll -> V, Karte/Schreibschutz " \
           f"-> kein open, open/write/close-Fehler -> Puffer bleibt, naechste Datei)"


def selftest_stack(img):
    e = Emu(img)
    lv = L.LvWorld(e)
    mk(e, 1)
    lv.install()
    w = 0
    for _ in range(25):
        e.now += 92
        e.shots += 1
        w = max(w, e.per())
    e.fwi()
    return f"Stack: HPER {w} B eigene Frames, Firmware Info {e.SP0 - e.minsp} B (FUN_0245f62c-Frame nicht enthalten), " \
           f"tiefster Firmware-Aufruf {max(e.depth.values())} B"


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
    img = image224(res)
    s210 = L.S210_PATH.read_bytes()
    built = ROOT / "build/fwdc230b_dec_s224.bin"
    if built.exists():
        bd = built.read_bytes()
        diff = [i for i in range(0, 0x01000000, 4) if bd[i:i + 4] != img[i:i + 4]]
        assert [ROM + i for i in diff] in ([], [0x020001F0]), [hex(ROM + i) for i in diff[:8]]
        print("Image: Emulator-Image == build/fwdc230b_dec_s224.bin (ausser Ausgleichswort 0x020001F0)")
    print(selftest_fw(res, img))
    print(selftest_audit(code, sym))
    L.Emu = Emu
    L.LVD_MAGIC = LVK_MAGIC
    L.ST_SPAN = OFF["size"]
    print(selftest_reuse(img, s210, a.quick))
    print(selftest_lv_as_210(img, s210))
    print(selftest_buffer(img))
    print(selftest_fwi(img, s210))
    print(selftest_stack(img))
    print(f"MLVK: {len(code)} B @0x{LV_ADDR:08X} (Slot {LV_SLOT:#x}, Code bis {sym['__lvd_code_end']:#x}), Zustand "
          f"{OFF['size']} B, Puffer {BUF_SIZE // 1024} KiB; Selbsttests 2.24 OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
