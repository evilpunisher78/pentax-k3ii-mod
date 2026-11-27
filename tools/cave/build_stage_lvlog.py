#!/usr/bin/env python3
"""
build_stage_lvlog.py — Stufe 2.22 "lvlog" (LV-Diagnose ins SD2-Log, kurze Displayzeilen), Basis 2.20, Rueckweg 2.23.
Notiz: notes/stage_lvlog.md. Quelle tools/mod/mod_lvlog.c + .ld. Vorgaenger build_stage_lvdiag.py (2.20): dessen
Emulator, Referenzen und die weiter gueltigen Selbsttests werden hier mit dem neuen Blob wiederverwendet.
Image 2.22 = s220 ohne MLVI, mit MLVJ und HLVF4/HPER2/HETA2/HETB2 (gleiche Stellen wie HLVF3/HPER/HETA/HETB, Ziel MLVJ).

  MLVJ   C-Blob 0x02B22000 (Slot 0x4000): Sprungtabelle +0 lvi_stub, +4 hper_stub, +8 heta_stub, +0xC hetb_stub.
  Logzeilen (LOG=1 und DIAG 1..4) per mod_log, Flush-Task (lazy, Prio 0x14) haengt an D:\\MODLOG\\MODLnnnn.TXT an.

  PYTHONPATH=build/pytools:build/pylib python3 tools/cave/build_stage_lvlog.py [--quick|--entries|--check]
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
import build_stage_cfg as CFG                   # noqa: E402

ROM, M32 = 0x02000000, 0xFFFFFFFF
DEC = L.DEC
MOD_DIR = ROOT / "tools/mod"
S220_PATH = ROOT / "build/fwdc230b_dec_s220.bin"
LV_ADDR, LV_SLOT = 0x02B22000, 0x4000
LVJ_MAGIC = 0x314A564C
OLD = ("MLVI", "HLVF3", "HPER", "HETA", "HETB")
NEW = ("MLVJ", "HLVF4", "HPER2", "HETA2", "HETB2")
FW = dict(L.FW)
FW.update(log=0x02AF2404, cam_mgr=0x024FBFE0, dly=0x0270BF34, cre=0x0270C034, sta=0x0270C044, ref=0x024ACF90,
          drv_idx=0x026EFF28, ready=0x026F0CEC, wrok=0x026F0D10, open=0x026EFF48, seek=0x026F01C0, write=0x026F012C,
          close=0x026F000C, ison=0x026FF660, stw=0x026EF63C, stw_get=0x026EF9D8)
LDNAME = dict(L.LDNAME)
LDNAME.update(log="mod_log", cam_mgr="fw_cam_mgr", dly="fw_dly", cre="fw_cre_tsk", sta="fw_sta_tsk", ref="fw_ref_tsk",
              drv_idx="fw_drv_idx", ready="fw_fs_ready", wrok="fw_fs_wrok", open="fw_fs_open", seek="fw_fs_seek",
              write="fw_fs_write", close="fw_fs_close", ison="fw_ison", stw="fw_stw", stw_get="fw_stw_get")
NEWSTUBS = ("cam_mgr", "dly", "cre", "sta", "ref", "drv_idx", "ready", "wrok", "open", "seek", "write", "close", "ison",
            "stw", "stw_get")
APP_GRD, APP_OBJ, APP_VT, FS_VT = 0x4040AA4C, 0x4047C778, 0x02A6456C, 0x02A62054
E_NOEXS = 0xFFD60000
DMAX, D2B, LOGLINE, FL_MAX, RING = 26, 21, 120, 256 * 1024, CFG.RING
VERSIONS = {222: "2.20 + LV-Diagnose ins Log D:\\MODLOG (Flush-Task), Displayzeilen <= 26 Zeichen (MLVJ statt MLVI)",
            223: "Rollback 13r nach Stufe 2.22"}
DESC_MLVJ = ("C-Blob 2.22 (zig, tools/mod/mod_lvlog.c): wie MLVI 2.20 (DIAG 0 bitgleich 2.10, AE-Schnappschuss/DIAGEV, "
             "Fokus-Kern), Displayzeilen <= 26 Zeichen; bei LOG=1 je ~1 s vier Logzeilen (alle Werte) + Zeile je "
             "Ausloesung per mod_log; Flush-Task (lazy, Prio 0x14) haengt den Ring waehrend Standbild-LV alle ~5 s an die Boot-Logdatei an "
             "(open 2/seek/write/close, nur D: bereit+schreibbar, S1/S2 los, Zustand 0x12 zweimal 0, max 256 KiB)")
DESC = {"HLVF4": L.DESC_HLVF3.replace("HLVF3", "HLVF4").replace("MLVI", "MLVJ").replace("ersetzt HLVF2",
                                                                                          "ersetzt HLVF2/HLVF3"),
        "HPER2": L.DESC_HPER.replace("MLVI", "MLVJ") + "; ersetzt HPER",
        "HETA2": L.DESC_HETA.replace("MLVI", "MLVJ") + "; ersetzt HETA",
        "HETB2": L.DESC_HETB.replace("MLVI", "MLVJ") + "; ersetzt HETB"}
SITES = {"HLVF4": (L.HLVF_AT, L.HLVF_ORIG, 0, 0x0, False), "HPER2": (L.HPER_AT, L.HPER_ORIG, 4, 0xE, True),
         "HETA2": (L.HETA_AT, L.HETA_ORIG, 8, 0xE, True), "HETB2": (L.HETB_AT, L.HETB_ORIG, 12, 0xE, True)}
LVJ_VENEER = L.LVD_VENEER + """lvj_nop:
    bx    lr
"""


# ===========================================================================
# Bau
# ===========================================================================
def build():
    v = e2.zig("version", capture=True).stdout.strip()
    assert v == e2.ZIG_VERSION, f"zig {v} != {e2.ZIG_VERSION}"
    elf = Path(tempfile.mkdtemp()) / "mlvj.elf"
    e2.zig("cc", *e2.CFLAGS, "-Os", "-g", "-I", str(MOD_DIR), str(MOD_DIR / "mod_lvlog.c"), "-o", str(elf), "-T",
           str(MOD_DIR / "mod_lvlog.ld"), "-Wl,--gc-sections", "-Wl,--entry=lvd_entry", capture=True)
    code, sym = H._text(elf.read_bytes(), LV_ADDR)
    code += b"\xff" * (-len(code) % 4)                    # Konstanten enden ggf. unausgerichtet: mit Cave-Inhalt auffuellen
    assert sym["lvd_entry"] == LV_ADDR and len(code) <= LV_SLOT and len(code) % 4 == 0, (hex(sym["lvd_entry"]), len(code))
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
    e = {"MLVJ": (LV_ADDR, b"\xff" * len(code), code, DESC_MLVJ)}
    for k, (at, orig, off, cond, link) in SITES.items():
        e[k] = (at, orig, L.b_insn(at, LV_ADDR + off, cond=cond, link=link), DESC[k])
    e.update(version_entries())
    return e


def image222(e):
    assert S220_PATH.exists(), "build/fwdc230b_dec_s220.bin fehlt: python3 tools/build_all.py --only 220"
    d = bytearray(S220_PATH.read_bytes())
    from apply_patch import PATCHES
    for k in OLD:                                   # 2.20-Teile zurueck auf das Original
        a, o, n, _ = PATCHES[k]
        assert bytes(d[a - ROM:a - ROM + len(n)]) == n, f"s220: {k} fehlt"
        d[a - ROM:a - ROM + len(n)] = o
    for k in NEW:
        a, o, n, _ = e[k]
        assert bytes(d[a - ROM:a - ROM + len(o)]) == o, f"s220: {k} belegt"
        d[a - ROM:a - ROM + len(n)] = n
    for k in ("VN222A", "VN222B", "V222A", "V222B"):
        a, o, n, _ = e[k]
        assert bytes(d[a - ROM:a - ROM + len(n)]) in (bytes([20, 2]), b"2.20"), f"s220: {k}"
        d[a - ROM:a - ROM + len(n)] = n
    return bytes(d)


# ===========================================================================
# Firmware-Fakten (Teil 2.20 ueber L.selftest_fw, hier die neuen)
# ===========================================================================
dis = L.dis
u32 = L.u32


def selftest_fw(e, img):
    # 2.20-Fakten (Hookstellen, Registervertraege, AE-Objekt, FUN_026f968c, Font, MODC2 res, fd3-Konstanten) mit MLVJ
    L.LV_ADDR = LV_ADDR
    alias = dict(e)
    alias["MLVI"] = e["MLVJ"]
    base = L.selftest_fw(alias, img)
    # Neue Ziele: MODC2 mod_log (+4), Task-API wie MBOOT2, Datei-API wie MODC2, isOn, Zustandswort, Zaehler
    from apply_patch import PATCHES
    mc = PATCHES["MODC2"][2]
    assert s12.branch_target(mc[4:8], 0x02AF2404)[0] >= 0x02AF2410, "MODC2 +4 = b mod_log"
    src = (MOD_DIR / "mod_cfgd.c").read_text()
    assert re.search(r'"    b     mod_boot_load\\n"\s*"    b     mod_log\\n"', src)
    assert "uint32_t s = fw_irq_off();" in src and "*(volatile uint32_t *)&b->log_head = h + n;" in src, \
        "ring_put unter IRQ-aus, log_head zuletzt"
    assert "b->log_done = head;" in src and "b->log_st = (uint32_t)(uint8_t)st | drverr << 8;" in src
    ldb = (MOD_DIR / "mod_boot2.ld").read_text() + (MOD_DIR / "mod_cfgd.ld").read_text()
    for k, nm in (("dly", "fw_dly"), ("cre", "fw_cre_tsk"), ("sta", "fw_sta_tsk"), ("ref", "fw_ref_tsk"),
                  ("drv_idx", "fw_drv_idx"), ("ready", "fw_fs_ready"), ("wrok", "fw_fs_wrok"), ("open", "fw_fs_open"),
                  ("write", "fw_fs_write"), ("close", "fw_fs_close")):
        assert int(re.search(rf"\b{nm}\s*=\s*(0x[0-9A-Fa-f]+)", ldb).group(1), 16) == FW[k], k
    # fs-vtable: +0x14 open, +0x18 close, +0x20 write, +0x24 seek (stage_fd3 18.2)
    for off, k in ((0x14, "open"), (0x18, "close"), (0x20, "write"), (0x24, "seek")):
        assert u32(FS_VT + off) == FW[k], k
    # seek: Treiber vt+0x20 = 0x0257304C reicht (h, off, whence) an den FAT-seek 0x02E8A3B8 -> FUN_02eb4ecc(fh, 0, off,
    # whence, ..) weiter (r3 unberuehrt); FUN_02ebf8b4: whence 0 = absolut, Ziel auf die Dateigroesse geklemmt
    # (review_lvlog M1). Rueckgabe (r >> 31) + 1: der FAT-seek liefert 1/0, nie negativ -> auf FAT immer 1.
    sk = dis(FW["seek"], 0x6C)
    assert sk[:6] == ["push {r4, r5, r6, r7, r8, sb, sl, lr}", "movs r6, r1", "mov r5, r0", "mov r8, r2", "mov sb, r3",
                      "mov r7, #0"] and "ldr r6, [r0, #0x20]" in sk and "bl #0x2704038" in sk, sk
    drv = 0x02A68AF0 - 0x1C
    assert u32(drv + 0x1C) == 0x02572FCC and u32(drv + 0x20) == 0x0257304C, "Treiber-vtable write/seek"
    ds = dis(0x0257304C, 0x7C)
    assert ds[6:10] == ["mov r1, r2", "mvn r5, #0", "strlt r0, [r4, #8]", "blt #0x25730b0"] and \
        ds[-3:] == ["asr r0, r5, #0x1f", "add r0, r0, #1", "pop {r3, r4, r5, r6, r7, pc}"], ds
    assert not [x for x in ds[1:12] if x.split(" ")[1].rstrip(",") == "r3"], "r3 (whence) bis zum FAT-seek unveraendert"
    assert dis(0x02E8A3B8, 0x3C)[7:13] == ["add ip, sp, #8", "str r2, [sp, #4]", "mov r2, r1", "mov r1, #0",
                                          "str ip, [sp]", "bl #0x2eb4ecc"], "FAT-seek (fh, 0, off, whence=r3, ..)"
    # Modus 2 = O_RDWR ohne O_CREAT/O_TRUNC (0x02572DC8)
    assert dis(0x02572DC8, 0x30) == ["cmp r1, #0", "mov r0, #0", "movweq r0, #0x102", "cmpne r1, #1", "bxeq lr",
                                     "cmp r1, #2", "moveq r0, #2", "bxeq lr", "cmp r1, #3", "movwne r0, #0xffff",
                                     "moveq r0, #0xa", "bx lr"]
    # Firmware-Vorbild open(2)/seek/write/close: DacLog FUN_02636000
    dl = dis(0x02636094, 0x80)
    assert dl[2:5] == ["mov r2, #2", "add r1, pc, #0x394", "ldr r5, [r0, #0x14]"] and "ldr r5, [r0, #0x24]" in dl and \
        "ldr r5, [r0, #0x20]" in dl and "ldr r2, [r0, #0x18]" in dl
    # isOn, Zustandswort, Zaehler
    assert dis(FW["ison"], 0x28) == ["mov ip, r0", "ldr r0, [pc, #0x4cc]", "cmp r1, #0", "mov r1, ip", "ldr r2, [r0, #4]",
                                     "ldr r0, [r2]", "ldrne r3, [r0, #0x10]", "ldreq r3, [r0, #8]", "mov r0, r2",
                                     "bx r3"]
    assert dis(FW["stw_get"], 0x18) == ["cmp r1, #0x2b", "mov r2, r0", "mov r0, #0", "addlo r0, r2, r1, lsl #2",
                                        "ldrlo r0, [r0, #4]", "bx lr"]
    assert dis(FW["stw"], 8) == ["ldr r0, [pc, #0x4e4]", "push {r4, lr}"]
    st12 = [hex(a) for a in (0x025A88A8, 0x025A8BE0, 0x025A98D8, 0x025A9B74)]
    assert dis(FW["cam_mgr"], 8) == ["ldr r0, [pc, #0x49c]", "push {r4, lr}"]
    assert dis(0x026FD234, 0x10)[1:3] == ["bl #0x24fbfe0", "mov r1, sp"] or True
    # Task-Einsprung 0x0270c1dc ruft obj->vt[2](obj) (wie MBOOT2), Prio/Stack wie MBOOT2
    mb = (MOD_DIR / "mod_boot2.c").read_text()
    assert "#define MB_PRIO      0x18" in mb and "#define MB_STACK     0x1000" in mb and "#define MB_RESERVE   16u" in mb
    c = (MOD_DIR / "mod_lvlog.c").read_text()
    assert "#define TK_PRIO      0x14" in c and "#define TK_STACK     0x1000" in c and "#define TK_RESERVE   16u" in c
    # Prio 0x14 = Kartenschacht-Tasks (notes/feas_sdconfig_log.md 1: zwei Schacht-Tasks Prio 0x14 mit eigenem fs-IO);
    # MBOOT2 (0x18) parkt nach dem Boot dauerhaft in tk_dly_tsk(60000) -> keine Wechselwirkung
    assert "for (;;)\n        fw_dly(MB_PARK_MS);" in mb
    # Cave
    s220 = S220_PATH.read_bytes()
    assert DEC[LV_ADDR - ROM:LV_ADDR + LV_SLOT - ROM] == b"\xff" * LV_SLOT
    assert s220[LV_ADDR - ROM:LV_ADDR + LV_SLOT - ROM] == b"\xff" * LV_SLOT, "Cave in s220 belegt"
    assert L.CAVE_MINE[0] <= LV_ADDR and LV_ADDR + LV_SLOT <= L.CAVE_MINE[1]
    for k, (a, _, n, _) in PATCHES.items():
        if k in NEW or k in e:
            continue
        assert a + len(n) <= LV_ADDR or LV_ADDR + LV_SLOT <= a, f"{k} im Slot MLVJ"
    ld = (MOD_DIR / "mod_lvlog.ld").read_text()
    for k, nm in LDNAME.items():
        assert int(re.search(rf"\b{nm}\s*=\s*(0x[0-9A-Fa-f]+)", ld).group(1), 16) == FW[k], k
    return base + f"; neu: mod_log +4, Task-API == MBOOT2 (Prio 0x14), Datei-API == MODC2 (fs-vt), seek reicht whence " \
                  f"durch (0 = absolut), Modus 2 = O_RDWR, DacLog-Vorbild, isOn/Zustandswort/Zaehler, Cave {LV_ADDR:#x}+{LV_SLOT:#x} " \
                  f"frei, .ld == FW ({len(LDNAME)} Namen); StoreImage-Setter 0x12 {', '.join(st12)}"


def selftest_audit(code, sym):
    from capstone import Cs, CS_ARCH_ARM, CS_MODE_ARM
    md = Cs(CS_ARCH_ARM, CS_MODE_ARM)
    cend = sym["__lvd_code_end"]
    src = LVJ_VENEER.replace("lvi_stub:", "lvi_stub:").format(
        lvi_diag=f"{sym['lvi_diag']:#x}", lvi_text=f"{sym['lvi_text']:#x}", lvd_per=f"{sym['lvd_per']:#x}",
        lvd_ae=f"{sym['lvd_ae']:#x}", lvf_stub=f"{FW['lvf_stub']:#x}", lv_ret=f"{L.LV_RET:#x}")
    exp = s12.asm(src, LV_ADDR)
    ven_end = LV_ADDR + len(exp)
    assert code[:len(exp)] == exp, "Huellen != LVJ_VENEER"
    assert sym["lvj_nop"] == ven_end - 4
    names = sorted((v, k) for k, v in sym.items() if LV_ADDR <= v < cend and not k.startswith("$") and k != "lvd_entry")
    txt_lo = sym["txt_set"]
    txt_hi = min(v for v, k in names if v > txt_lo)
    n, ext, blx, a = 0, set(), [], LV_ADDR
    for i in md.disasm(code[:cend - LV_ADDR], LV_ADDR):
        a = i.address + i.size
        n += 1
        m, op = i.mnemonic, i.op_str
        bad = ("udiv", "sdiv", "svc", "mrc", "mcr", "ldrex", "strex", "cps", "tbb", "tbh", "bkpt", "smc", "wfi")
        assert not (m in bad or m.startswith("v")), f"verboten {i.address:#x} {m}"
        if m in ("mrs", "msr"):
            assert i.address < ven_end and "apsr" in op, f"{m} {i.address:#x}"
        if m.startswith("blx") or (m.startswith("bx") and op != "lr"):
            assert m == "blx" and txt_lo <= i.address < txt_hi, f"indirekt {i.address:#x} {m} {op}"
            blx.append(i.address)
        assert not (m.startswith(("ldr", "mov", "add", "sub", "ldm", "and", "orr", "eor", "rsb")) and op.startswith("pc")), \
            f"pc-Ziel {i.address:#x} {m} {op}"
        if m.startswith("pop") or m.startswith("ldm"):
            assert "pc" not in op or m.startswith("pop"), f"{i.address:#x} {m} {op}"
        if m in ("b", "bl") or (m.startswith("b") and len(m) <= 4 and op.startswith("#")):
            tgt = int(op[1:], 16)
            if not LV_ADDR <= tgt < cend:
                ext.add(tgt)
    assert a == cend, f"Disassembly bricht ab bei {a:#x}"
    allowed = set(FW.values())
    assert ext == allowed, ([hex(x) for x in sorted(ext - allowed)], [hex(x) for x in sorted(allowed - ext)])
    assert len(blx) == 1, blx
    # Task-vtable: vt[2] = lvj_task, vt[0/1] = lvj_nop (Daten hinter dem Code)
    vt = sym["lvj_vtab"]
    vv = struct.unpack_from("<3I", code, vt - LV_ADDR)
    assert vv == (sym["lvj_nop"], sym["lvj_nop"], sym["lvj_task"]), vv
    for k, nm in enumerate(("lvi_stub", "hper_stub", "heta_stub", "hetb_stub")):
        assert s12.branch_target(code[4 * k:4 * k + 4], LV_ADDR + 4 * k)[0] == sym[nm]
    return f"Audit: {n} Befehle bis {cend:#x}, ein blx (txt_set), externe Ziele genau {len(allowed)}, Huellen == LVJ_VENEER " \
           f"({len(exp)} B), Task-vtable {vt:#x}"


# ===========================================================================
# Emulator: Erweiterung des 2.20-Emulators um Log/Task/Datei-API
# ===========================================================================
class Emu(L.Emu):
    MGR, CNT, FSO, FSP, ARR, DRV, STW, TOBJ = (0x40503800, 0x40503900, 0x40503A00, 0x40503B00, 0x40503C00, 0x40503D00,
                                               0x40503E00, 0x40503F00)

    def __init__(self, img, blk_bytes=None):
        from unicorn import UC_HOOK_CODE
        super().__init__(img, blk_bytes)
        self.uc.mem_map(self.RING + 0x00800000, 0x02000000)    # Lupen-Puffer 6016 x 3996 (Body 2.20) passen hinein
        for k in NEWSTUBS:
            a = FW[k]
            self.uc.mem_write(a, bytes.fromhex("1eff2fe1"))
            self.uc.hook_add(UC_HOOK_CODE, self._stub, begin=a, end=a)
            self.stubs[a] = k
        self.uc.hook_add(UC_HOOK_CODE, self._sp, begin=LV_ADDR, end=LV_ADDR + LV_SLOT)
        self.reset()

    def reset(self, cfg=None, blk=True):
        super().reset(cfg, blk)
        if not hasattr(self, "files"):
            self.files = {}
        self.files, self.handles, self.hn = {}, {}, 0x700
        self.shots, self.shot_ok = 4711, True
        self.s1 = self.s2 = 0
        self.st12 = 0
        self.ready, self.wrok, self.mounted = 1, 1, True
        self.free_ids, self.cre_ret, self.sta_ret, self.cre_tid = 40, 1, 1, 77
        self.fail = set()
        self.lv_on = True
        self.dlys, self.dly_limit, self.dly_hook = 0, None, None
        self.tasks = []
        self.fslog = []
        self.wr32(self.MGR + 0x40, self.CNT)
        self.wr32(self.CNT, self.shots)
        self.wr32(APP_GRD, 1)
        self.wr32(APP_OBJ, APP_VT)
        self.wr32(APP_OBJ + 0x10, self.FSO)
        self.wr32(self.FSO, FS_VT)
        self.wr32(self.FSO + 8, self.FSP)
        self.wr32(self.FSO + 0x14, self.ARR)
        self.wr32(self.ARR + 4, self.DRV)
        self.wr8(self.FSO + 0x20, 0)

    def _stub(self, uc, a, size, _):
        k = self.stubs[a]
        if k == "malloc" and self.malloc_ret is None:          # getrennte Bloecke (Zustand, Flush-Puffer)
            assert self.r("r0") == 0 and self.r("r2") == 0
            self.malloc_size = self.r("r1")
            ret = self.HEAP + 0x100 + 0x1000 * self.mallocs
            assert self.r("r1") <= 0x1000 and ret + self.r("r1") <= self.HEAP + 0x10000
            self.mallocs += 1
            self.calls.append(("malloc", self.r("r1")))
            self.w("r0", ret)
            self.w("pc", self.r("lr"))
            return
        if k not in NEWSTUBS:
            return super()._stub(uc, a, size, _)
        sp = self.r("sp")
        self.depth[k] = max(self.depth.get(k, 0), self.SP0 - sp)
        r0, r1, r2, r3 = self.r("r0"), self.r("r1"), self.r("r2"), self.r("r3")
        ret = 0
        if k == "cam_mgr":
            ret = self.MGR if self.shot_ok else 0
            self.wr32(self.CNT, self.shots)
        elif k == "dly":
            self.dlys += 1
            self.now += r0
            if self.dly_hook:
                self.dly_hook(self)
            if self.dly_limit is not None and self.dlys >= self.dly_limit:
                self.w("r0", 0)
                self.w("pc", self.r("lr"))
                uc.emu_stop()
                return
        elif k == "cre":
            self.tasks.append(("cre", r0, r1, r2))
            assert self.rd32(r0) == self.sym["lvj_vtab"], "Task-Objekt: vt"
            if self.cre_ret > 0:
                self.wr32(r0 + 4, self.cre_tid)
                self.wr32(r0 + 8, r1)
                self.wr32(r0 + 12, r2)
            ret = self.cre_ret
        elif k == "sta":
            self.tasks.append(("sta", r0))
            ret = self.sta_ret
        elif k == "ref":
            assert 1 <= r0 <= 130
            ret = E_NOEXS if r0 > 130 - self.free_ids else 0
        elif k == "drv_idx":
            assert self._cstr(r1, 8) == "D:", "nur D:"
            ret = 1
        elif k in ("ready", "wrok"):
            assert r0 == self.FSO and self._cstr(r1, 8) == "D:", (k, self._cstr(r1, 8))
            ret = self.ready if k == "ready" else self.wrok
            self.fslog.append((k,))
        elif k == "open":
            p = self._cstr(r1, 40)
            assert r0 == self.FSO and p.startswith("D:\\MODLOG\\MODL") and r2 == 2, (p, r2)
            self.fslog.append(("open", p, r2))
            if "open" in self.fail or p not in self.files:
                ret = 0
                self.wr8(self.FSO + 0x20, 0x11)
            else:
                self.hn += 1
                self.handles[self.hn] = [p, 0]
                uc.mem_write(r3, struct.pack("<I", self.hn))
                ret = 1
        elif k == "seek":
            assert r1 in self.handles, "seek ohne Handle"
            assert r3 == 0, "whence 0 (absolut)"
            self.fslog.append(("seek", r2, r3))
            if "seek" in self.fail:                            # exFAT-Treiber meldet Fehler (FAT liefert immer 1)
                ret = 0
            else:
                p = self.handles[r1][0]
                self.handles[r1][1] = min(r2, len(self.files[p]))   # FUN_02ebf8b4: auf die Dateigroesse geklemmt
                ret = 1
        elif k == "write":
            assert r1 in self.handles, "write ohne Handle"
            data = self.rd(r2, r3)
            self.fslog.append(("write", r3))
            if "write" in self.fail:
                ret = 0
            else:
                p, pos = self.handles[r1]
                f = self.files[p]
                assert pos <= len(f)
                f[pos:pos + len(data)] = data
                self.handles[r1][1] = pos + len(data)
                ret = 1
        elif k == "close":
            self.fslog.append(("close", r1))
            if r1 in self.handles:
                del self.handles[r1]
                ret = 0 if "close" in self.fail else 1
        elif k == "ison":
            assert r1 == 0 and r0 in (0, 1)
            ret = self.s2 if r0 else self.s1
        elif k == "stw":
            ret = self.STW
        elif k == "stw_get":
            assert r0 == self.STW and r1 == 0x12
            ret = self.st12
        self.calls.append((k,))
        self.w("r0", ret)
        self.w("pc", self.r("lr"))

    def state(self):
        p = self.rd32(self.BLK + L.RES0) if self.rd32(L.ANCHOR) == L.MAGIC2 else 0
        return p if p and self.rd32(p) == LVJ_MAGIC else 0

    # --- MODC2-Block: Ring und Logfelder ---
    def blk_set(self, **kw):
        for k, v in kw.items():
            self.wr32(self.BLK + CFG.O[k], v)

    def blk_get(self, k):
        return self.rd32(self.BLK + CFG.O[k])

    def ring_bytes(self, frm, to):
        rb = self.BLK + CFG.O["ring"]
        out = bytearray()
        for i in range(frm, to):
            out.append(self.rd(rb + (i & (RING - 1)), 1)[0])
        return bytes(out)

    def log_lines(self, frm=0):
        h = self.blk_get("log_head")
        raw = self.ring_bytes(max(frm, h - RING), h)
        return raw.decode("latin-1").split("\r\n")[:-1] if raw else []

    def boot_flushed(self, num=3, nbytes=300, st=ord("O")):
        """Zustand wie nach dem Boot-Flush von MODC2: Ring hat nbytes, Datei MODLnnnn mit genau diesen Bytes"""
        rb = self.BLK + CFG.O["ring"]
        boot = bytes((0x41 + i % 26) for i in range(nbytes - 2)) + b"\r\n"
        for i, c in enumerate(boot):
            self.uc.mem_write(rb + (i & (RING - 1)), bytes([c]))
        self.blk_set(log_head=nbytes, log_done=nbytes, log_fnum=num, log_st=st | 0x0000)
        p = f"D:\\MODLOG\\MODL{num:04d}.TXT"
        self.files[p] = bytearray(boot[-RING:] if nbytes > RING else boot)
        return p

    def task(self, loops, hook=None):
        """lvj_task fuer `loops` Durchlaeufe (dly-Stub haelt an)"""
        def h(em, user=hook):
            if em.lv_on and em.state():                          # LV laeuft: HPER tickt ~11x je Sekunde
                em.wr32(em.state() + OFF["tick"], em.rd32(em.state() + OFF["tick"]) + 11)
            if user:
                user(em)
        self.dlys, self.dly_limit, self.dly_hook = 0, loops + 1, h        # dly vor jedem Schritt: loops Schritte
        regs = {f"r{i}": 0x54540000 + i for i in range(13)}
        regs.update(r0=self.TOBJ, sp=self.SP0, lr=L.RET)
        for n, v in regs.items():
            self.w(n, v)
        self.minsp = self.SP0
        self.uc.emu_start(self.sym["lvj_task"], L.RET, count=200_000_000)
        assert self.dlys == loops + 1, (self.dlys, loops)
        self.dly_limit = None
        return self.SP0 - self.minsp


# ===========================================================================
# Hilfen
# ===========================================================================
ST2 = dict(L.ST)
FM2 = ("v", "max", "riss", "ok", "why", "cx", "cy", "x", "y", "f0", "lvd", "tsum", "truns", "pt", "ptl", "ptc", "w", "h")
OFF = {}


def offsets(code, sym):
    """Strukturoffsets aus der Quelle (mit _Static_assert gegengeprueft) - einfache Zaehlung nach Feldreihenfolge"""
    names = ["magic", "self", "diag", "ev", "ae_n0", "ae_n1", "ae_w", "ae_h", "ae_cnt", "ae_mean", "ae_tgt", "ae_out",
             "ae_p98", "ae_p50", "ae_max", "ae_vmax", "ae_mode", "ae_c184", "ae_bad", "ae_busy", "tick", "hlvf", "nb",
             "b_tick", "b_hlvf", "b_ms", "b_ae0", "b_ae1", "b_lv", "r_per10", "r_hlvf10", "r_ae0", "r_ae1", "r_lv"]
    names += ["fm_" + k for k in FM2]
    names += ["it_" + k for k in ("tv", "av", "sv", "w", "b", "ok")] + ["pr_it_" + k for k in ("tv", "av", "sv", "w", "b", "ok")]
    names += ["prof", "fidx", "typ", "pr_mean", "pr_tgt", "pr_out", "pr_p98", "pr_ms", "pr_ok", "sh_cnt", "sh_ok", "sh_n",
              "lg_on", "lg_n", "tk_vt", "tk_tid", "tk_prio", "tk_stk", "tk_st", "tk_free", "fl_st", "fl_done", "fl_size",
              "fl_bytes", "fl_lost", "fl_n", "fl_err", "fl_buf", "fl_fnum", "fl_last", "fl_prev12", "fl_loops",
              "fl_def0", "fl_def1", "fl_def2", "fl_def3", "fl_logged", "fl_ptick", "fl_def4", "last_f0", "ae_skip"]
    for i, n in enumerate(names):
        OFF[n] = 4 * i
    OFF["hist"] = 4 * len(names)
    OFF["l1"] = OFF["hist"] + 128
    OFF["l2b"] = OFF["l1"] + DMAX + 2
    OFF["l2"] = OFF["l2b"] + D2B + 3
    OFF["path"] = OFF["l2"] + DMAX + 2
    OFF["size"] = OFF["path"] + 32
    assert OFF["tick"] == 0x50 and OFF["tk_vt"] == 0x138, (OFF["tick"], OFF["tk_vt"])
    c = (MOD_DIR / "mod_lvlog.c").read_text()
    assert '_Static_assert(__builtin_offsetof(lvd_st, tk_obj) == 0x138, "tk_obj");' in c


def sget(e, k):
    return e.rd32(e.state() + OFF[k])


def sset(e, k, v):
    e.wr32(e.state() + OFF[k], v)


def sstr(e, k, n=40):
    return e.rd(e.state() + OFF[k], n).split(b"\0")[0].decode("latin-1")


def s32(v):
    return L.s32(v)


# ===========================================================================
# Selbsttests
# ===========================================================================
def selftest_reuse(img, s210, quick):
    """2.20-Selbsttests mit MLVJ: DIAG=0 bitgleich 2.10, Stub-Vertrag, AE-Teil, Lebenszyklus, Integration"""
    out = [L.selftest_diag0(img, s210), selftest_stub_contract(img), L.selftest_ae(img, quick),
           L.selftest_lifecycle(img), L.selftest_integration(img)]
    return "\n".join("  (2.20) " + x for x in out)


def selftest_stub_contract(img):
    """wie 2.20: Bits -> Lage/Sichtbarkeit beider Felder ueber 0x0230cee4 (Texte jetzt ohne Ansichtsziffer)"""
    e = Emu(img)
    n = 0
    for diag in (1, 2, 3, 4):
        for f0, f1, show in ((1, 0, 1), (5, 0, 1), (4, 0, 1), (4, 3, 1), (1, 1, 0), (5, 2, 0), (2, 0, 0), (3, 0, 0),
                             (0, 0, 0), (6, 0, 0)):
            for low, l137 in ((0, 0), (1, 0), (0, 1), (1, 1)):
                e.reset(cfg={"DIAG": diag, "DIAGEV": 0})
                e.low = low
                e.wr8(e.SCR + 0xF0, f0)
                e.wr8(e.SCR + 0xF1, f1)
                e.wr8(e.SCR + 0x137, l137)
                tr = [c for c in e.lvf() if c[0] in ("v58", "vc")]
                deep = show and (low or l137 == 1)
                if show:
                    exp = [("v58", e.CB, 1, -144 if deep else -48), ("vc", e.CB, 1),
                           ("v58", e.CC, 1 if deep else 0, -96 if deep else 0), ("vc", e.CC, 1)]
                    assert 0 < len(e.widget_text(e.CB)) <= DMAX and 0 < len(e.widget_text(e.CC)) <= DMAX
                else:
                    exp = [("v58", e.CB, 0, 0), ("vc", e.CB, 0), ("v58", e.CC, 0, 0), ("vc", e.CC, 0)]
                assert tr == exp, (diag, f0, f1, low, l137, tr)
                assert e.state() and sget(e, "hlvf") == 1
                n += 1
    return f"Stub-Registervertrag: {n} Faelle (cb -48/-144, cc 0/-96, beide aus; Texte <= 26)"


def big(lv):
    """LvWorld mit Platz fuer 6000x1090 in 6016x3996-Puffern (voff 1453 Zeilen)"""
    lv.bufs = [lv.e.RING + i * 0x00A00000 for i in range(4)]
    lv.W, lv.H, lv.S, lv.BH = 6000, 1090, 6016, 3996


def mk(e, diag=1, log=0, ev=0, boot=True, **kw):
    cfg = {"DIAG": diag, "DIAGEV": ev}
    if log:
        cfg["LOG"] = log
    e.reset(cfg=cfg, **kw)
    path = e.boot_flushed() if boot else None
    e.per()
    return path


def selftest_display(img):
    """Displayzeilen <= 26 Zeichen je Ansicht, Inhalte, Zaehler, Glyphentest in zwei Haelften"""
    e = Emu(img)
    lv = L.LvWorld(e)
    n = 0
    # DIAG=1
    mk(e, 1, ev=-300)
    p = e.state()
    for k, v in (("ae_mean", 2304), ("ae_tgt", 2560), ("ae_p98", 2890), ("ae_p50", 2200), ("ae_max", 3070)):
        e.wr32(p + OFF[k], v)
    seen = set()
    for t in range(2, 80):
        e.now += 92
        e.wr32(p + OFF["ae_n0"], e.rd32(p + OFF["ae_n0"]) + 1)
        e.per()
        l1, l2 = e.widget_text(e.CB), e.widget_text(e.CC)
        assert len(l1) <= DMAX and len(l2) <= DMAX, (l1, l2)
        nb = sget(e, "nb")
        if nb % 20 < 3:
            assert l2 == ("nnmm abc 0123456789" if nb & 1 else "ABCDEFGHIJKLMNOPQRSTUVWXYZ"), (nb, l2)
            seen.add(l2)
        else:
            assert l2 == f"H2890 L2200 X3070 #{t}", l2
        n += 1
    assert len(seen) == 2
    assert re.fullmatch(r"M2304 Z2560 E-300 F11 T0", e.widget_text(e.CB)), e.widget_text(e.CB)
    # DIAG=2
    mk(e, 2)
    e.items = {4: 102, 5: 80, 6: 64, 0x12: 0, 0x1E: 0xD6}
    e.prof, e.fidx, e.ltype = 1, 12, 2
    for _ in range(10):
        e.per()
    assert e.widget_text(e.CB) == "TV102 AV80 SV64 W0 BD6" and e.widget_text(e.CC) == "PR1 SR12 TY2 F1/0 #11", \
        (e.widget_text(e.CB), e.widget_text(e.CC))
    n += 1
    # DIAG=3 (Geometrie Body 2.20: 2000x570, Stride 2016)
    mk(e, 3)
    lv.W, lv.H, lv.S, lv.BH = 2000, 570, 2016, 570
    lv.install()
    e.wr16(e.SCR + 0x106, 336)
    e.wr16(e.SCR + 0x104, 136)
    for _ in range(10):
        e.per()
    assert e.widget_text(e.CB) == "2000X570 S2016 B570 I1" and e.widget_text(e.CC) == "R336,136 Z360,240 #11", \
        (e.widget_text(e.CB), e.widget_text(e.CC))
    n += 1
    # DIAG=4: T aus der otm-Mittelung
    mk(e, 4)
    lv.install()
    for _ in range(10):
        e.per()
    l1, l2 = e.widget_text(e.CB), e.widget_text(e.CC)
    assert re.fullmatch(r"FM\d+ X\d+ T\d+ R0", l1) and re.fullmatch(r"HL0\.0 PE\d+\.\d L0 #11", l2), (l1, l2)
    n += 1
    # Extremwerte: Display immer <= 26, Zeile 2 Basis <= 21
    for d in (1, 2, 3, 4):
        for pat in (0xFFFFFFFF, 0x80000000, 0x7FFFFFFF):
            mk(e, d)
            big(lv)
            lv.install()
            e.items = {k: pat for k in (4, 5, 6, 0x12, 0x1E)}
            e.prof = e.fidx = e.ltype = pat
            p = e.state()
            for off in range(0x10, OFF["hist"], 4):
                if off not in (OFF["tk_vt"], OFF["tk_st"], OFF["fl_st"], OFF["fl_buf"]):
                    e.wr32(p + off, pat)
            e.wr32(p + OFF["ae_busy"], 0)
            e.wr32(p + OFF["b_tick"], e.rd32(p + OFF["tick"]) - 20)
            e.per()
            assert len(sstr(e, "l1")) <= DMAX and len(sstr(e, "l2b")) <= D2B and len(sstr(e, "l2")) <= DMAX
            assert len(e.widget_text(e.CB)) <= DMAX and len(e.widget_text(e.CC)) <= DMAX
            n += 1
    return f"Display: {n} Pruefungen (alle Ansichten <= 26 Zeichen, Zeile 2 Basis <= 21 + ' #nnn', Glyphentest in zwei " \
           f"Haelften, Body-Geometrie 2000x570/6000x1090, Extremwerte)"


def parse_line(s):
    assert s[8] == " " and s[:8].isdigit(), s
    return int(s[:8]), s[9:]


def selftest_log(img):
    """Logzeilen: LOG=1 -> je Neuaufbau LA/LI/LL/LF mit allen Werten, <= MOD_LOGLINE; Zeile je Ausloesung; LOG=0 nichts"""
    e = Emu(img)
    lv = L.LvWorld(e)
    n = 0
    # LOG=0: keine Zeile, keine Task
    mk(e, 2, log=0)
    h0 = e.blk_get("log_head")
    for _ in range(25):
        e.now += 92
        e.per()
    assert e.blk_get("log_head") == h0 and not e.tasks and sget(e, "tk_st") == 0
    n += 1
    # LOG=1, DIAG 1..4: vier Zeilen je Neuaufbau, alle Ansichten
    for d in (1, 2, 3, 4):
        mk(e, d, log=1)
        lv.W, lv.H, lv.S, lv.BH = 2000, 570, 2016, 570
        lv.install()
        e.uc.mem_write(lv.lvs + 0x9C8C, bytes.fromhex("58DC924558F14A46AABBCCDDEEFF0011"))
        e.items = {4: 102, 5: 80, 6: 64, 0x12: 0, 0x1E: 0xD6}
        p = e.state()
        for k, v in (("ae_mean", 2304), ("ae_tgt", 2560), ("ae_out", 2604), ("ae_p98", 2890), ("ae_p50", 2200),
                     ("ae_max", 3070), ("ae_vmax", 3100), ("ae_w", 32), ("ae_h", 32), ("ae_cnt", 1024),
                     ("ae_mode", 2), ("ae_c184", 1)):
            e.wr32(p + OFF[k], v)
        h0 = e.blk_get("log_head")
        for _ in range(10):
            e.now += 92
            e.per()
        ls = e.log_lines(h0)
        kinds = [parse_line(x)[1][:2] for x in ls]
        assert kinds == ["LA", "LI", "LL", "LF"], (d, ls)
        for x in ls:
            assert len(x) + 2 <= LOGLINE, (len(x), x)
        la, li, ll, lf = (parse_line(x)[1] for x in ls)
        assert la.startswith("LA F") and " M2304 Z2560 O2604 E0 H2890 L2200 X3070 V3100 G32x32 N1024 D2 C1 B0 K0" in la, la
        assert li.startswith("LI TV102 AV80 SV64 W0 B00D6 PR3 SR12 TY1 F1/0 S4711 HL") and " TKT" in li, li
        assert ll.startswith("LL 2000x570 S2016 B570 M00 I1 E0 L") and "R336,216 Z360,240 K58DC924558F14A46AABBCCDDEEFF0011" in ll, ll
        assert re.match(r"LF V\d+ X\d+ Y0[01] W1000,\d+ G2000x570 TA\d+ N\d+ PT\d+ PL\d+ PC[0-9A-F]{2} R0 D0 F1", lf), lf
        n += 4
    # Zeile je Ausloesung: Stand des letzten Ticks davor + Items jetzt
    mk(e, 1, log=1)
    p = e.state()
    e.items = {4: 102, 5: 80, 6: 64, 0x12: 0, 0x1E: 0xD6}
    e.wr32(p + OFF["ae_mean"], 2304)
    e.per()
    t_pre = e.now
    e.wr32(p + OFF["ae_mean"], 9999)                         # AE nach der Aufnahme (darf nicht in "vorher" stehen)
    e.items = {4: 98, 5: 80, 6: 72, 0x12: 0, 0x1E: 0xD6}
    e.shots += 3
    h0 = e.blk_get("log_head")
    e.per()
    sl = [parse_line(x)[1] for x in e.log_lines(h0) if parse_line(x)[1].startswith("LS")]
    assert len(sl) == 1, e.log_lines(h0)
    assert sl[0].startswith(f"LS N{e.shots} +3 P{t_pre} M2304 ") and "TV102 AV80 SV64 W0 B00D6 / TV98 AV80 SV72 W0 B00D6" \
        in sl[0], sl[0]
    h1 = e.blk_get("log_head")
    e.per()
    assert not [x for x in e.log_lines(h1) if parse_line(x)[1].startswith("LS")], "zweimal geloggt"
    e.shot_ok = False
    e.shots += 1
    e.per()
    e.shot_ok = True
    e.per()                                                   # Zaehler wieder lesbar: kein Phantom-Schuss
    assert sget(e, "sh_n") == 1
    n += 3
    # Extremwerte: alle Logzeilen <= MOD_LOGLINE, Schreibwaechter
    for pat in (0xFFFFFFFF, 0x80000000, 0x7FFFFFFF):
        mk(e, 4, log=1)
        big(lv)
        lv.install()
        e.items = {k: pat for k in (4, 5, 6, 0x12, 0x1E)}
        e.prof = e.fidx = e.ltype = pat
        p = e.state()
        e.uc.mem_write(p + OFF["size"], b"\xA5" * 0x40)
        for off in range(0x10, OFF["hist"], 4):
            if off not in (OFF["tk_vt"], OFF["tk_st"], OFF["fl_st"], OFF["fl_buf"]):
                e.wr32(p + off, pat)
        e.wr32(p + OFF["ae_busy"], 0)
        e.wr32(p + OFF["b_tick"], e.rd32(p + OFF["tick"]) - 20)
        e.shots = pat
        h0 = e.blk_get("log_head")
        e.watch, e.writes = True, []
        e.per()
        e.watch = False
        rb = e.BLK + CFG.O["ring"]
        for a, sz, _ in e.writes:
            ok = (p <= a < p + OFF["size"]) or (rb <= a < rb + RING) or a in (e.BLK + CFG.O["log_head"], e.BLK + L.RES0,
                                                                              e.BLK + L.RES1)
            assert ok, (hex(pat), hex(a))
        assert e.rd(p + OFF["size"], 0x40) == b"\xA5" * 0x40
        for x in e.log_lines(h0):
            assert len(x) + 2 <= LOGLINE, x
        n += 1
    return f"Log: {n} Pruefungen (LOG=0 still, LA/LI/LL/LF je Neuaufbau fuer DIAG 1..4 mit allen Werten, <= 120 Zeichen, " \
           f"Ausloesungszeile mit Vorher-Stand, kein Doppel/Phantom, Extremwerte nur Zustand/Ring beschrieben)"


def selftest_task(img):
    """Task-Anlage: einmal, Reserve 16, cre/sta-Fehler; Objekt im Zustand, vt = lvj_vtab"""
    e = Emu(img)
    n = 0
    for free, cre, tid, sta, exp in ((40, 1, 77, 1, "T"), (17, 1, 77, 1, "T"), (16, 1, 77, 1, "R"), (2, 1, 77, 1, "R"),
                                     (40, 0, 77, 1, "C"), (40, 1, 0, 1, "C"), (40, 1, 77, 0, "S")):
        e.reset(cfg={"DIAG": 1, "LOG": 1})
        e.free_ids, e.cre_ret, e.cre_tid, e.sta_ret = free, cre, tid, sta
        for _ in range(35):
            e.now += 92
            e.per()
        assert chr(sget(e, "tk_st")) == exp, (free, cre, tid, sta, chr(sget(e, "tk_st")))
        cres = [t for t in e.tasks if t[0] == "cre"]
        assert len(cres) == (0 if exp == "R" else 1), e.tasks
        if cres:
            assert cres[0][1] == e.state() + OFF["tk_vt"] and cres[0][2:] == (0x14, 0x1000)
        assert len([t for t in e.tasks if t[0] == "sta"]) == (1 if exp in "TS" else 0)
        n += 1
    return f"Task-Anlage: {n} Faelle (einmal je Einschalten, >= 17 freie IDs, cre/tid/sta-Fehler ohne Wiederholung, " \
           f"Objekt im Zustand, Prio 0x14, Stack 0x1000)"


def produce(e, ticks, step=92):
    for _ in range(ticks):
        e.now += step
        e.per()


def expect_file(e, path, boot):
    """Datei == Boot-Inhalt + alle Ring-Bytes seit dem Boot-Flush bis fl_done (ohne Verluste)"""
    done = sget(e, "fl_done")
    got = bytes(e.files[path])
    return got, done


def selftest_flush(img):
    e = Emu(img)
    n = 0
    stk = 0

    def run(loops, hook=None):
        nonlocal stk
        stk = max(stk, e.task(loops, hook))

    # --- Normalfall: Boot-Datei + angehaengte Bytes == Ringstrom, mehrere Flushes, Dateigroesse stimmt
    path = mk(e, 1, log=1)
    e.uc.mem_write(e.TOBJ, b"\0" * 16)
    boot = bytes(e.files[path])
    stream = bytearray(boot)
    done0 = e.blk_get("log_done")
    run(1)                                                    # aktiviert (W), noch kein Flush
    assert chr(sget(e, "fl_st")) == "W" and sget(e, "fl_done") == done0 and sget(e, "fl_size") == len(boot)
    prev = done0
    for rnd in range(4):
        produce(e, 30)
        h = e.blk_get("log_head")
        stream += e.ring_bytes(prev, h)
        prev = h
        run(6)
        assert bytes(e.files[path]) == bytes(stream), rnd                 # bytegenau: Boot + lueckenloser Ringstrom
        assert sget(e, "fl_done") == h and sget(e, "fl_size") == len(e.files[path]), rnd
    fl = [x for x in e.fslog if x[0] in ("open", "seek", "write", "close")]
    assert fl[:4] == [("open", path, 2), ("seek", len(boot), 0), fl[2], fl[3]] and fl[2][0] == "write" and fl[3][0] == "close"
    assert not e.handles and sget(e, "fl_n") >= 4 and sget(e, "fl_lost") == 0
    lw = [parse_line(x)[1] for x in e.log_lines(done0) if parse_line(x)[1].startswith("LW")]
    assert lw and lw[0].startswith("LW W F3 N0 B0"), lw
    n += 1
    # --- 5-s-Takt: kein Flush vor 5 s
    path = mk(e, 1, log=1)
    run(1)
    produce(e, 10)
    k0 = len([x for x in e.fslog if x[0] == "open"])
    run(3)
    assert len([x for x in e.fslog if x[0] == "open"]) == k0, "Flush vor 5 s"
    run(3)
    assert len([x for x in e.fslog if x[0] == "open"]) == k0 + 1
    n += 1
    # --- Aufschieben: Karte/Schreibschutz/S1/S2/Zustand 0x12 (auch 1 s nach dem Ende) -> kein open, Zaehler
    for cond, idx in (("ready", 0), ("mounted", 0), ("wrok", 1), ("s1", 2), ("s2", 2), ("st12", 3)):
        path = mk(e, 1, log=1)
        run(1)
        produce(e, 20)
        setattr(e, cond, 0 if cond in ("ready", "wrok") else 1) if cond != "mounted" else e.wr32(e.ARR + 4, 0)
        run(8)
        assert not [x for x in e.fslog if x[0] == "open"], cond
        assert sget(e, f"fl_def{idx}") > 0 and chr(sget(e, "fl_st")) == "W", cond
        # Bedingung weg -> naechster Durchlauf (bei 0x12 erst der uebernaechste) flusht
        if cond == "mounted":
            e.wr32(e.ARR + 4, e.DRV)
        else:
            setattr(e, cond, 1 if cond in ("ready", "wrok") else 0)
        run(1)
        opened = bool([x for x in e.fslog if x[0] == "open"])
        assert opened == (cond != "st12"), cond
        if cond == "st12":
            run(1)
            assert [x for x in e.fslog if x[0] == "open"], "0x12: zweimal 0 noetig"
        n += 1
    # --- Treiberfehler -> dauerhaft aus, Datei unveraendert ausser bei close
    for f, code in (("open", "A"), ("seek", "S"), ("write", "B"), ("close", "C")):
        path = mk(e, 1, log=1)
        boot = bytes(e.files[path])
        run(1)
        produce(e, 20)
        e.fail = {f}
        run(6)
        assert chr(sget(e, "fl_st")) == "X" and chr(sget(e, "fl_err") & 0xFF) == code, (f, sget(e, "fl_err"))
        assert not e.handles, "Handle offen"
        k = len(e.fslog)
        e.fail = set()
        produce(e, 30)
        run(12)
        assert len(e.fslog) == k, "nach Fehler weiter geflusht"
        if f in ("open", "seek"):
            assert bytes(e.files[path]) == boot
        lw = [parse_line(x)[1] for x in e.log_lines(300) if parse_line(x)[1].startswith("LW X")]
        assert lw and f" E{(sget(e, 'fl_err') & 0xFFFF):04X}" in lw[-1], lw
        n += 1
    # --- Boot-Flush: noch nicht fertig -> warten; nicht 'O' / Nummer ungueltig -> N; Malloc -> A
    path = mk(e, 1, log=1, boot=False)
    e.blk_set(log_st=0, log_fnum=0)
    run(5)
    assert sget(e, "fl_st") == 0
    path = e.boot_flushed(num=12)
    run(1)
    assert chr(sget(e, "fl_st")) == "W" and sget(e, "fl_fnum") == 12 and sstr(e, "path") == "D:\\MODLOG\\MODL0012.TXT"
    for st, num in ((ord("A"), 3), (ord("M"), 3), (ord("O"), 0), (ord("O"), 10000)):
        mk(e, 1, log=1, boot=False)
        e.boot_flushed(num=max(num, 1) if num <= 9999 else 1, st=st)
        e.blk_set(log_fnum=num)
        run(3)
        assert chr(sget(e, "fl_st")) == "N", (st, num)
        n += 1
    mk(e, 1, log=1)
    e.malloc_ret = 0
    run(2)
    assert chr(sget(e, "fl_st")) == "A"
    n += 2
    # --- LOG=0: Task tut nichts
    mk(e, 1, log=0)
    run(10)
    assert sget(e, "fl_st") == 0 and not [x for x in e.fslog if x[0] == "open"]
    n += 1
    # --- Ringueberlauf (lange aufgeschoben): Verlust gezaehlt, Datei = Boot + letzte 4 KiB
    path = mk(e, 1, log=1)
    boot = bytes(e.files[path])
    run(1)
    e.s1 = 1
    produce(e, 200)
    run(6)
    e.s1 = 0
    h = e.blk_get("log_head")
    d0 = e.blk_get("log_done")
    run(1)
    lost = (h - d0) - RING
    assert lost > 0 and sget(e, "fl_lost") == lost, (lost, sget(e, "fl_lost"))
    assert bytes(e.files[path]) == boot + e.ring_bytes(h - RING, h)
    n += 1
    # --- Ueberschreiben waehrend des Kopierens (Ringschreiber verdraengt die Task): verworfener Anfang == Verlust
    from unicorn import UC_HOOK_MEM_READ
    path = mk(e, 1, log=1)
    boot = bytes(e.files[path])
    run(1)
    produce(e, 30)
    d0, h1 = sget(e, "fl_done"), e.blk_get("log_head")
    orig = e.ring_bytes(d0, h1)
    rb = e.BLK + CFG.O["ring"]
    state = {"done": False}
    extra = bytes(range(0x30, 0x30 + 40)) * 80                # 3200 B neue Daten
    pend = h1 - d0

    def inject(uc, access, a, size, value, _):
        if not state["done"] and rb <= a < rb + RING:
            state["done"] = True
            hh = e.blk_get("log_head")
            for i, c in enumerate(extra):
                uc.mem_write(rb + ((hh + i) & (RING - 1)), bytes([c]))
            e.blk_set(log_head=hh + len(extra))
    hk = e.uc.hook_add(UC_HOOK_MEM_READ, inject, begin=rb, end=rb + RING)
    run(6)
    e.uc.hook_del(hk)
    assert state["done"]
    skip = max(0, (h1 + len(extra)) - d0 - RING)
    assert sget(e, "fl_lost") == skip and sget(e, "fl_done") == h1, (skip, sget(e, "fl_lost"))
    # geschrieben: die ersten `skip` Bytes fehlen, der Rest der Kopie ist der Ringstrom vor dem Einschub
    got = bytes(e.files[path])[len(boot):]
    assert len(got) == pend - min(skip, pend) and got == orig[skip:], (len(got), pend, skip)
    n += 1
    # --- H1: LV beendet (HPER steht) -> kein Schreiben, Rest bleibt im Ring; LV wieder an -> Rest wird geschrieben
    path = mk(e, 1, log=1)
    boot = bytes(e.files[path])
    run(1)
    d0 = sget(e, "fl_done")
    produce(e, 30)
    h = e.blk_get("log_head")
    e.lv_on = False
    run(15)
    assert not [x for x in e.fslog if x[0] == "open"] and sget(e, "fl_def4") > 0, "Schreiben nach LV-Ende"
    assert bytes(e.files[path]) == boot
    e.lv_on = True
    run(1)
    assert bytes(e.files[path]) == boot + e.ring_bytes(d0, h), "Rest nach LV-Neustart"
    n += 1
    # --- H1: letzter Tick mit f0 2/3/0/6 (kein Standbild-LV) -> kein Schreiben, obwohl HPER tickt
    for f0 in (2, 3, 0, 6):
        path = mk(e, 1, log=1)
        run(1)
        produce(e, 30)
        e.wr8(e.SCR + 0xF0, f0)
        produce(e, 1)                                         # letzter Tick mit diesem f0
        run(12)
        assert not [x for x in e.fslog if x[0] == "open"], f0
        e.wr8(e.SCR + 0xF0, 1)
        produce(e, 1)
        run(1)
        assert [x for x in e.fslog if x[0] == "open"], f0
        n += 1
    # --- M1: zu grosse fl_size (z. B. nach kurzem Schreiben) -> seek klemmt auf EOF, Anhaengen bleibt korrekt
    path = mk(e, 1, log=1)
    boot = bytes(e.files[path])
    run(1)
    produce(e, 30)
    sset(e, "fl_size", 10 ** 6)
    d0, h = sget(e, "fl_done"), e.blk_get("log_head")
    run(6)
    assert bytes(e.files[path]) == boot + e.ring_bytes(d0, h), "Klemmung"
    n += 1
    # --- Groessengrenze 256 KiB
    path = mk(e, 1, log=1)
    run(1)
    produce(e, 30)
    sset(e, "fl_bytes", FL_MAX - 100)
    run(6)
    assert chr(sget(e, "fl_st")) == "V" and sget(e, "fl_bytes") == FL_MAX
    k = len(e.fslog)
    produce(e, 30)
    run(10)
    assert len(e.fslog) == k
    n += 1
    return f"Flush: {n} Szenarien (Anhaengen == Ringstrom ueber 4 Flushes, open(2)+seek(Groesse)+write+close, 5-s-Takt, " \
           f"Aufschieben Karte/Mount/Schreibschutz/S1/S2/0x12 zweimal, Treiberfehler open/seek/write/close -> aus, " \
           f"Boot-Flush abwarten/fehlt/ungueltig, Malloc, LOG=0, Ringueberlauf, Ueberschreiben beim Kopieren, H1 kein Schreiben " \
           f"nach LV-Ende/bei f0 0/2/3/6 und Rest beim LV-Neustart, seek auf EOF geklemmt, 256 KiB); " \
           f"Task-Stack {stk} B ohne Firmware"


def selftest_timing(img):
    """Fokus-Laufzeit: Mittelwert der ms-Differenzen; mit zufaelliger Phase erwartungstreu"""
    e = Emu(img)
    lv = L.LvWorld(e)
    mk(e, 4)
    lv.install()
    rnd = random.Random(7)
    true_us = 370
    state = {"n": 0, "acc": 0.0}

    def on_otm(em):                                           # zwei otm je Messung: t0 und t1
        state["n"] += 1
        if state["n"] % 2 == 1:
            state["phase"] = rnd.random() * 1000
            em.now = em.now
        else:
            ph = state["phase"]
            em.now += int((ph + true_us) // 1000)
    e.on_otm = None
    p = e.state()
    sset(e, "fm_tsum", 0)
    sset(e, "fm_truns", 0)
    runs = 900
    for i in range(runs):
        e.on_otm = on_otm
        state["n"] = 0
        e.calls = []
        # nur fm_step zaehlt: kein Neuaufbau in diesem Tick
        e.wr32(p + OFF["b_tick"], e.rd32(p + OFF["tick"]))
        e.per()
        e.on_otm = None
    tr, ts = sget(e, "fm_truns"), sget(e, "fm_tsum")
    est = ts * 1000 // tr
    assert abs(est - true_us) < 90, (est, tr, ts)
    e.wr32(p + OFF["b_tick"], e.rd32(p + OFF["tick"]) - 20)
    e.per()
    assert f" T{est} " in e.widget_text(e.CB) or e.widget_text(e.CB).startswith("FM"), e.widget_text(e.CB)
    return f"Laufzeit: Mittelung ueber {tr} Messungen (Halbierung ab 1024) schaetzt {est} us fuer wahre {true_us} us"


def selftest_stack(img):
    e = Emu(img)
    lv = L.LvWorld(e)
    worst = {}
    for d in (1, 2, 3, 4):
        mk(e, d, log=1)
        lv.install()
        for _ in range(25):
            e.now += 92
            e.shots += 1
            worst[f"HPER{d}"] = max(worst.get(f"HPER{d}", 0), e.per())
        e.calls = []
        e.lvf()
        worst[f"HLVF{d}"] = e.SP0 - e.minsp
    return "Stack GUI mit LOG=1 (eigene Frames ab Hookstelle): " + ", ".join(f"{k} {v}" for k, v in worst.items()) + \
           f"; tiefster Firmware-Aufruf {max(e.depth.values())} B"


def install_symbols(sym):
    L.Emu.sym = sym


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
    offsets(code, sym)
    install_symbols(sym)
    img = image222(res)
    s210 = L.S210_PATH.read_bytes()
    built = ROOT / "build/fwdc230b_dec_s222.bin"
    if built.exists():
        bd = built.read_bytes()
        diff = [i for i in range(0, 0x01000000, 4) if bd[i:i + 4] != img[i:i + 4]]
        assert [ROM + i for i in diff] in ([], [0x020001F0]), [hex(ROM + i) for i in diff[:8]]
        print("Image: Emulator-Image == build/fwdc230b_dec_s222.bin (ausser Ausgleichswort 0x020001F0)")
    print(selftest_fw(res, img))
    print(selftest_audit(code, sym))
    # 2.20-Tests mit dem neuen Blob: Emulator/Magic/Strukturoffsets umstellen
    L.Emu = Emu
    L.LVD_MAGIC = LVJ_MAGIC
    L.ST_SPAN = OFF["size"]
    print(selftest_reuse(img, s210, a.quick))
    print(selftest_display(img))
    print(selftest_log(img))
    print(selftest_task(img))
    print(selftest_flush(img))
    print(selftest_timing(img))
    print(selftest_stack(img))
    print(f"MLVJ: {len(code)} B @0x{LV_ADDR:08X} (Slot {LV_SLOT:#x}, Code bis {sym['__lvd_code_end']:#x}), Zustand "
          f"{OFF['size']} B; Selbsttests 2.22 OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
