#!/usr/bin/env python3
"""
build_stage_cfg.py — Stufe 2.00 "A" (Rueckweg 2.01): MODCFG.INI automatisch nach dem Boot, Log nach D:\\MODLOG.
Notiz: notes/stage_cfg.md. Quellen tools/mod/mod_boot2.c + mod_boot2.ld, mod_cfgd.c + mod_cfgd.ld, mod_cfg2.h.

  MBOOT2  C-Blob 0x02AF4000 (ersetzt MBOOT 1.98): Huelle Hook HBOOT + Boot-Task (wartet <= 20 s auf D:, ruft MODC2 +0).
  MODC2   C-Blob 0x02AF2400 (Nachfolger MODC 1.96): +0 mod_boot_load (INI von D: lesen, bei LOG=1 Log nach
          D:\\MODLOG\\MODLnnnn.TXT), +4 mod_log, +8 mod_cfg_int, +0xC mod_cfg_str (Adressen wie 1.96).
  HBOOT   unveraendert (bl 0x0270c3cc -> bl 0x02AF4000), FD3SN4 unveraendert (Firmware Info = Version + Zaehler).

  PYTHONPATH=build/pytools:build/pylib python3 tools/cave/build_stage_cfg.py [--quick|--entries|--check]
Image 200 = Stufe 98 mit MBOOT2 statt MBOOT + MODC2, Version 2.00; 13r201 = Stufe 13 mit 2.01.
"""
import argparse, random, re, struct, sys, tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT / "tools/cave"))
sys.path.insert(0, str(ROOT / "tools"))
import build_stage12 as s12                     # noqa: E402
import build_stage_eye2 as e2                   # noqa: E402
import build_stage_hpdiag as H                  # noqa: E402
import build_stage_ini as INI                   # noqa: E402
import build_stage_boot as BOOT                 # noqa: E402

ROM = 0x02000000
DEC = INI.DEC
S98_PATH = ROOT / "build/fwdc230b_dec_s98.bin"
MOD_DIR = ROOT / "tools/mod"
MB_ADDR, MB_SLOT = BOOT.MB_ADDR, BOOT.MB_SLOT
MC_ADDR, MC_SLOT = INI.MOD_ADDR, INI.MOD_SLOT
HOOK, SET_FLG = BOOT.HOOK, BOOT.SET_FLG
FW = dict(otm=0x024C4768, dly=0x0270BF34, cre=0x0270C034, sta=0x0270C044, ref=0x024ACF90, drvidx=0x026EFF28,
          ready=0x026F0CEC, wrok=0x026F0D10, mkdir=0x026F0444, open=0x026EFF48, read=0x026F0098, write=0x026F012C,
          close=0x026F000C, malloc=0x0270C56C, irqoff=0x026D592C, irqon=0x026D5940)
MB_FW = ("otm", "dly", "cre", "sta", "ref", "drvidx", "ready")
MC_FW = ("otm", "dly", "malloc", "irqoff", "irqon", "ready", "wrok", "mkdir", "open", "read", "write", "close")
FS_CALLS = ("drvidx", "ready", "wrok", "mkdir", "open", "read", "write", "close")
FS_VT, APP_GRD, APP_OBJ, APP_VT = INI.FS_VT, INI.APP_GRD, INI.APP_OBJ, INI.APP_VT
POLL, WAIT, SETTLE, PARK, MDLY = 200, 20000, 500, 60000, 200
MAXTSK, E_NOEXS = 130, 0xFFD60000
PRIO, STACK = 0x18, 0x1000


def hdr():
    s = (MOD_DIR / "mod_cfg2.h").read_text()
    g = lambda n: int(re.search(rf"#define {n}\s+(0x[0-9A-Fa-f]+|\d+)u", s).group(1), 0)
    return {n: g(n) for n in ("MOD2_ANCHOR", "MOD2_MAGIC", "MOD2_BLKPTR", "MOD_BLK_MAGIC", "MOD_LAYOUT", "MOD_TRIES",
                              "MOD_NENT", "MOD_KEYLEN", "MOD_VALLEN", "MOD_LINELEN", "MOD_FILEMAX", "MOD_RING",
                              "MOD_LOGLINE", "MOD_MAXNUM")}


K = hdr()
ANCHOR, MAGIC, BLKPTR = K["MOD2_ANCHOR"], K["MOD2_MAGIC"], K["MOD2_BLKPTR"]
BLK_MAGIC, LAYOUT, TRIES, MAXNUM = K["MOD_BLK_MAGIC"], K["MOD_LAYOUT"], K["MOD_TRIES"], K["MOD_MAXNUM"]
NENT, KEYLEN, VALLEN, LINELEN, FILEMAX, RING, LOGLINE = (K[n] for n in ("MOD_NENT", "MOD_KEYLEN", "MOD_VALLEN",
                                                                      "MOD_LINELEN", "MOD_FILEMAX", "MOD_RING", "MOD_LOGLINE"))
assert (ANCHOR, MAGIC, BLKPTR, LAYOUT) == (0x40409518, 0x32444F4D, 0x18, 2)
assert (NENT, KEYLEN, VALLEN, LINELEN, FILEMAX, RING, LOGLINE) == (INI.NENT, INI.KEYLEN, INI.VALLEN, INI.LINELEN,
                                                                    INI.FILEMAX, INI.RING, INI.LOGLINE), "Parser-Konstanten != 1.96"
ENT = KEYLEN + VALLEN + 8
O = dict(magic=0, self=4, size=8, layout=12, seq=0x10, nent=0x14, st=0x18, t_load=0x1C, lines=0x20, nunk=0x24,
         log_head=0x28, log_done=0x2C, log_lost=0x30, log_fnum=0x34, log_st=0x38, log_probes=0x3C, ent=0x80)
O["stg"] = O["ent"] + NENT * ENT
O["line"] = O["stg"] + NENT * ENT
O["path"] = O["line"] + LINELEN
O["rbuf"] = O["path"] + 32
O["ring"] = O["rbuf"] + FILEMAX + 4
BLK_SIZE = O["ring"] + RING
VERSIONS = {200: "1.98 + MODCFG.INI automatisch nach dem Boot von D: (MBOOT2/MODC2), Log D:\\MODLOG nur bei LOG=1",
            201: "Rollback 13r nach Stufe 2.00"}
DESC_MBOOT2 = ("C-Blob 2.00 (zig, tools/mod/mod_boot2.c): Huelle Hook HBOOT wie 1.98; Hook legt einmal je Einschalten eine "
               "Task an (Prio 0x18, Stack 0x1000, Anker 0x40409518 Layout 'MOD2'); Task wartet <= 20 s auf D:, dann "
               "MODC2 +0 mod_boot_load(fs, Bootzeile), parkt. Ersetzt MBOOT")
DESC_MODC2 = ("C-Blob 2.00 (zig, tools/mod/mod_cfgd.c): Sprungtabelle 0x02AF2400 +0 mod_boot_load (nur MBOOT2-Task: "
              "D:\\MODCFG.INI pruefen, sonst nichts; Block per Malloc, lesen/parsen/veroeffentlichen; bei LOG=1 oder "
              "Lesefehler Ring -> neue D:\\MODLOG\\MODLnnnn.TXT), +4 mod_log, +8 mod_cfg_int, +0xC mod_cfg_str. "
              "Nachfolger von MODC (1.96)")


# ===========================================================================
# Bau
# ===========================================================================
def _cc(src, ld, entry, addr, slot):
    v = e2.zig("version", capture=True).stdout.strip()
    assert v == e2.ZIG_VERSION, f"zig {v} != {e2.ZIG_VERSION}"
    elf = Path(tempfile.mkdtemp()) / "blob.elf"
    e2.zig("cc", *e2.CFLAGS, "-Os", "-g", "-I", str(MOD_DIR), str(MOD_DIR / src), "-o", str(elf), "-T", str(MOD_DIR / ld),
           "-Wl,--gc-sections", f"-Wl,--entry={entry}", capture=True)
    code, sym = H._text(elf.read_bytes(), addr)
    assert sym[entry] == addr and len(code) <= slot and len(code) % 4 == 0, (src, hex(sym[entry]), len(code))
    return code, sym


def build_mb():
    return _cc("mod_boot2.c", "mod_boot2.ld", "mb_entry", MB_ADDR, MB_SLOT)


def build_mc():
    return _cc("mod_cfgd.c", "mod_cfgd.ld", "mod_entry", MC_ADDR, MC_SLOT)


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


def entries(mb, mc):
    e = {"MBOOT2": (MB_ADDR, b"\xff" * len(mb), mb, DESC_MBOOT2),
         "MODC2": (MC_ADDR, b"\xff" * len(mc), mc, DESC_MODC2)}
    e.update(version_entries())
    return e


def s98():
    assert S98_PATH.exists(), "build/fwdc230b_dec_s98.bin fehlt: python3 tools/build_all.py --only 98"
    return S98_PATH.read_bytes()


def image200(e):
    from apply_patch import PATCHES
    d = bytearray(s98())
    old = PATCHES["MBOOT"][2]
    assert bytes(d[MB_ADDR - ROM:MB_ADDR - ROM + len(old)]) == old, "s98: MBOOT"
    d[MB_ADDR - ROM:MB_ADDR - ROM + len(old)] = b"\xff" * len(old)
    for k in ("MBOOT2", "MODC2"):
        a, o, n, _ = e[k]
        assert bytes(d[a - ROM:a - ROM + len(o)]) == o, k
        d[a - ROM:a - ROM + len(n)] = n
    for k in ("VN200A", "VN200B", "V200A", "V200B"):
        a, o, n, _ = e[k]
        d[a - ROM:a - ROM + len(n)] = n
    assert d[HOOK - ROM:HOOK - ROM + 4] == H.bl(HOOK, MB_ADDR), "s98: HBOOT"
    return bytes(d)


# ===========================================================================
# Firmware-Fakten, Audit
# ===========================================================================
def ldsyms(name):
    return {m.group(1): int(m.group(2), 16) for m in re.finditer(r"^(\w+)\s*=\s*(0x[0-9A-Fa-f]+);", (MOD_DIR / name).read_text(), re.M)}


def selftest_fw(e):
    BOOT.selftest_fw({})                            # Hook K2, Task-API, drv_idx/mkdir/open, Anker ohne Leser
    d98 = s98()
    r = lambda a, n, d=DEC: d[a - ROM:a - ROM + n]
    # read/irq/malloc-Bytes: INI.selftest_fw ueber BOOT.selftest_fw (read-Huelle bool, Treiber intern Byteanzahl)
    # Linker-Symbole == FW
    nm = dict(otm="fw_get_otm", dly="fw_dly", cre="fw_cre_tsk", sta="fw_sta_tsk", ref="fw_ref_tsk", drvidx="fw_drv_idx",
              ready="fw_fs_ready", wrok="fw_fs_wrok", mkdir="fw_fs_mkdir", open="fw_fs_open", read="fw_fs_read",
              write="fw_fs_write", close="fw_fs_close", malloc="fw_malloc", irqoff="fw_irq_off", irqon="fw_irq_on")
    for ld, keys in (("mod_boot2.ld", MB_FW), ("mod_cfgd.ld", MC_FW)):
        s = ldsyms(ld)
        for k in keys:
            assert s[nm[k]] == FW[k], (ld, k)
    assert ldsyms("mod_boot2.ld")["fw_set_flg"] == SET_FLG and ldsyms("mod_boot2.ld")["mod_boot_load"] == MC_ADDR
    old = {**ldsyms("mod_boot.ld"), **ldsyms("mod_ini.ld")}         # am Body (1.98) bzw. geprueft (1.96)
    for k in FW:
        if nm[k] in old:
            assert old[nm[k]] == FW[k], k
    assert ldsyms("mod_ini.ld")["fw_sd_dly"] == FW["dly"]
    for f in ("mod_boot2.c", "mod_cfgd.c"):
        src = (MOD_DIR / f).read_text()
        assert re.search(rf"#define FS_VT\s+0x{FS_VT:08X}u", src), f
    src = (MOD_DIR / "mod_boot2.c").read_text()
    for n, v in (("APP_GRD", APP_GRD), ("APP_OBJ", APP_OBJ), ("APP_VT", APP_VT), ("MB_MAGIC", MAGIC)):
        assert re.search(rf"#define {n}\s+0x{v:08X}u", src), n
    # Caves: MODC2-Slot in s98 frei, MBOOT-Slot nur MBOOT (wird ersetzt), keine Ueberlappung mit Stufe 98
    from apply_patch import PATCHES
    from build_all import STAGES
    assert r(MC_ADDR, MC_SLOT, d98) == b"\xff" * MC_SLOT, "MODC2-Slot in s98 belegt"
    for k in STAGES["98"][2].split(","):
        a, _, n, _ = PATCHES[k]
        if k == "MBOOT":
            continue
        for lo, sz in ((MC_ADDR, MC_SLOT), (MB_ADDR, MB_SLOT)):
            assert a + len(n) <= lo or lo + sz <= a, k
    # Version: Binaerfeld minor/major, ASCII 4 Byte (notes/doc_interfaces.md: nur Anzeige, nicht gegatet)
    assert r(0x0200011C, 2) == b"\x0c\x01" and r(0x02000164, 4) == b"1.12" and r(0x02020064, 4) == b"1.12"
    return ("Firmware: 1.98-Fakten, read-Huelle, Linker-Symbole == FW == Body-Blobs (1.98) / 1.96, Caves frei, "
            "Versionsfelder 0x11C/0x164")


def selftest_audit(mb, msym, mc, csym):
    a = H.audit(mb, MB_ADDR, msym["__mb_code_end"], {FW[k] for k in MB_FW} | {SET_FLG, MC_ADDR}, name="MBOOT2")
    exp = s12.asm(f"""
        push {{r0, r1, r2, r3, r12, lr}}
        bl {msym['mb_hook_c']:#x}
        pop {{r0, r1, r2, r3, r12, lr}}
        b {SET_FLG:#x}
        bx lr""", MB_ADDR)
    assert mb[:len(exp)] == exp and msym["mb_nop"] == MB_ADDR + 16, "MBOOT2-Huelle != Quelle"
    vt = struct.unpack_from("<3I", mb, msym["mb_vtab"] - MB_ADDR)
    assert vt == (msym["mb_nop"], msym["mb_nop"], msym["mb_task"])
    c = H.audit(mc, MC_ADDR, csym["__mod_code_end"], {FW[k] for k in MC_FW}, name="MODC2")
    exp = s12.asm(f"""
        b {csym['mod_boot_load']:#x}
        b {csym['mod_log']:#x}
        b {csym['mod_cfg_int']:#x}
        b {csym['mod_cfg_str']:#x}""", MC_ADDR)
    assert mc[:16] == exp, "MODC2-Sprungtabelle != Quelle"
    return (f"Audit: MBOOT2 {a['insn']} Befehle (extern {len(MB_FW)} FW + set_flg + MODC2), MODC2 {c['insn']} Befehle "
            f"(extern {len(MC_FW)} FW), keine indirekten Spruenge, Huelle/vt/Sprungtabelle bytegenau")


# ===========================================================================
# Emulator: Hook + Task + MODC2
# ===========================================================================
class Park(Exception):
    pass


class Sys:
    SP0 = 0x40F0F000
    FSO, ARR, VOL = 0x40450000, 0x40450100, 0x40450200
    BLK = 0x40800000

    def __init__(self, img, blk_addr=None):
        from unicorn import Uc, UC_ARCH_ARM, UC_MODE_ARM, UC_HOOK_CODE
        from unicorn import arm_const as A
        self.A = A
        uc = self.uc = Uc(UC_ARCH_ARM, UC_MODE_ARM)
        uc.mem_map(ROM, 0x01000000)
        uc.mem_write(ROM, img[:0x01000000])
        uc.mem_map(0x40400000, 0x100000)
        uc.mem_map(0x40800000, 0x100000)
        uc.mem_map(0x40F00000, 0x10000)
        uc.mem_write(ANCHOR, bytes(range(0x37, 0x37 + 28)))
        self.blk_addr = blk_addr or self.BLK
        self.now = 1142
        self.app_at, self.mnt_at, self.umnt_at = 0, 0, None
        self.used = set(range(1, 101))
        self.idx = 1
        self.ready, self.wrok = True, True
        self.dirs, self.files, self.fail = set(), {}, set()
        self.mk_ret = 1                                            # Body 1.98: mkdir liefert 1 auch bei vorhandenem Ordner
        self.malloc_ret, self.mallocs = None, 0
        self.cre_ret, self.cre_tid, self.sta_ret = 7, 7, 1
        self.vanish, self.ini_opens = False, 0
        self.irq = 0
        self.calls, self.handles, self.hn = [], {}, 0x100
        self.depth, self.top_sp, self.dlys = {}, self.SP0, []
        fw_at = {v: k for k, v in FW.items()}
        for a in fw_at:
            uc.mem_write(a, bytes.fromhex("1eff2fe1"))
        uc.hook_add(UC_HOOK_CODE, self._fw, begin=min(fw_at), end=max(fw_at))
        self.fw_at = fw_at
        self._tick()

    def r(self, n):
        return self.uc.reg_read(getattr(self.A, f"UC_ARM_REG_{n.upper()}"))

    def w(self, n, v):
        self.uc.reg_write(getattr(self.A, f"UC_ARM_REG_{n.upper()}"), v & 0xFFFFFFFF)

    def rd32(self, a):
        return struct.unpack("<I", self.uc.mem_read(a, 4))[0]

    def wr32(self, a, v):
        self.uc.mem_write(a, struct.pack("<I", v & 0xFFFFFFFF))

    def cstr(self, a, n=64):
        return bytes(self.uc.mem_read(a, n)).split(b"\0")[0]

    def mounted(self):
        return self.mnt_at is not None and self.now >= self.mnt_at and not (self.umnt_at is not None and self.now >= self.umnt_at)

    def _tick(self):
        on = self.now >= self.app_at
        self.wr32(APP_GRD, 1 if on else 0)
        self.wr32(APP_OBJ, APP_VT if on else 0)
        self.wr32(APP_OBJ + 0x10, self.FSO if on else 0)
        self.wr32(self.FSO, FS_VT)
        self.wr32(self.FSO + 8, self.VOL)
        self.wr32(self.FSO + 0x14, self.ARR)
        self.wr32(self.ARR + 4 * self.idx if 0 <= self.idx < 4 else self.ARR, 0x40460000 if self.mounted() else 0)

    def _fw(self, uc, a, size, _):
        k = self.fw_at.get(a)
        if k is None:
            return
        ret = 0
        self.depth[k] = max(self.depth.get(k, 0), self.top_sp - self.r("sp"))
        if k in FS_CALLS:
            assert self.r("r0") == self.FSO, (k, hex(self.r("r0")))
            assert self.now >= self.app_at, f"{k} vor App-Singleton"
        if k == "otm":
            ret = 1 if "otm" in self.fail else 0
            if not ret:
                uc.mem_write(self.r("r0"), struct.pack("<II", 0, self.now))
        elif k == "dly":
            ms = self.r("r0")
            self.dlys.append(ms)
            if ms == PARK:
                raise Park()
            assert self.irq == 0
            self.now += ms
            self._tick()
            ret = 1
        elif k == "cre":
            obj, prio, stk = self.r("r0"), self.r("r1"), self.r("r2")
            self.calls.append(("cre", obj, prio, stk))
            self.wr32(obj + 4, self.cre_tid)
            self.wr32(obj + 8, prio)
            self.wr32(obj + 12, stk)
            ret = self.cre_ret
        elif k == "sta":
            self.calls.append(("sta", self.r("r0")))
            ret = self.sta_ret
        elif k == "ref":
            ret = 0 if self.r("r0") in self.used else E_NOEXS
        elif k == "malloc":
            self.mallocs += 1
            assert (self.r("r0"), self.r("r1"), self.r("r2")) == (0, BLK_SIZE, 0)
            self.calls.append(("malloc",))
            ret = 0 if "malloc" in self.fail else (self.malloc_ret if self.malloc_ret is not None else self.blk_addr)
            if ret == self.blk_addr:
                uc.mem_write(ret, b"\xA5" * BLK_SIZE)
        elif k == "irqoff":
            assert self.irq == 0, "irq_off verschachtelt"
            self.irq += 1
            ret = 0x13
        elif k == "irqon":
            assert self.irq == 1 and self.r("r0") == 0x13
            self.irq -= 1
        elif k == "drvidx":
            assert self.cstr(self.r("r1")) == b"D:"
            self.calls.append(("idx",))
            ret = self.idx
        elif k in ("ready", "wrok"):
            assert self.cstr(self.r("r1")) == b"D:", "nur D:"
            self.calls.append((k,))
            ret = int(self.ready if k == "ready" else self.wrok)
        elif k == "mkdir":
            p = self.cstr(self.r("r1")).decode()
            assert p == "D:\\MODLOG" and self.mounted() and self.wrok, p
            self.calls.append(("mkdir", p))
            if ("mkdir", p) in self.fail:
                ret = 0
            else:
                self.dirs.add(p)
                ret = self.mk_ret
            uc.mem_write(self.FSO + 0x20, bytes([0]))
        elif k == "open":
            path = self.cstr(self.r("r1")).decode()
            mode, hp = self.r("r2"), self.r("r3")
            self.calls.append(("open", path, mode))
            assert path.startswith("D:\\") and mode in (0, 1) and len(path) < 32, path
            assert self.mounted(), "open ohne Mount"
            assert not self.handles, "zwei Handles offen"
            dr = path.rsplit("\\", 1)[0]
            ok = ("open", path) not in self.fail and (dr == "D:" or dr in self.dirs)
            if path == "D:\\MODCFG.INI":
                self.ini_opens += 1
                ok = ok and not (self.vanish and self.ini_opens >= 2)
            if mode == 1:
                ok = ok and path in self.files
            else:
                assert path not in self.files, f"Modus 0 auf vorhandene Datei {path}"
                assert self.wrok and path.startswith("D:\\MODLOG\\MODL")
                if ok:
                    self.files[path] = bytearray()
            if ok:
                self.hn += 4
                self.handles[self.hn] = [path, mode, 0]
                uc.mem_write(hp, struct.pack("<I", self.hn))
            ret = int(ok)
            uc.mem_write(self.FSO + 0x20, bytes([0 if ok else 4]))
        elif k == "read":
            h, buf, n = self.r("r1"), self.r("r2"), self.r("r3")
            assert h in self.handles and self.handles[h][1] == 1
            self.calls.append(("read", n))
            if "read" in self.fail:
                ret = 0
            else:
                p, _, pos = self.handles[h]
                dat = bytes(self.files[p][pos:pos + n])
                uc.mem_write(buf, dat)
                self.handles[h][2] += len(dat)
                ret = 1
        elif k == "write":
            h, buf, n = self.r("r1"), self.r("r2"), self.r("r3")
            assert h in self.handles and self.handles[h][1] == 0, "write auf Lese-Handle"
            p = self.handles[h][0]
            self.calls.append(("write", p, n))
            assert 0 < n <= RING
            if ("write", p) in self.fail:
                ret = 0
            else:
                self.files[p] += bytes(uc.mem_read(buf, n))
                ret = 1
        elif k == "close":
            h = self.r("r1")
            assert h in self.handles, "close ohne open"
            p = self.handles.pop(h)[0]
            self.calls.append(("close", p))
            ret = 0 if ("close", p) in self.fail else 1
        self.w("r0", ret)
        self.w("pc", self.r("lr"))

    def hook(self):
        self.calls = []
        regs = dict(r0=0x40412340, r1=0x108, r2=0x22220002, r3=0x22220003, r12=0x2222000C)
        saved = {n: 0x11110000 + i for i, n in enumerate(("r4", "r5", "r6", "r7", "r8", "r9", "r10", "r11"))}
        for n, v in list(regs.items()) + list(saved.items()):
            self.w(n, v)
        self.top_sp = self.SP0
        self.w("sp", self.SP0)
        self.w("lr", HOOK + 4)
        self.uc.emu_start(MB_ADDR, SET_FLG, count=500_000)
        assert self.r("pc") == SET_FLG and self.r("sp") == self.SP0 and self.r("lr") == HOOK + 4
        for n, v in list(regs.items()) + list(saved.items()):
            assert self.r(n) == v, f"Huelle: {n}"
        return [c[0] for c in self.calls]

    def task(self, maxins=40_000_000):
        self.calls, self.dlys = [], []
        self._tick()
        self.top_sp = self.SP0
        self.w("r0", ANCHOR + 4)
        self.w("sp", self.SP0)
        self.w("lr", 0x02FFFFF0)
        try:
            self.uc.emu_start(0x0270C1DC, 0x02FFFFF0, count=maxins)
        except Park:
            pass
        else:
            raise AssertionError(f"Task nicht geparkt, pc {self.r('pc'):#x}")
        assert not self.handles and self.irq == 0, "Handle/IRQ offen"

    def call(self, entry, args, maxins=20_000_000):
        RET = 0x02FFFFF0
        self.uc.mem_write(RET, bytes.fromhex("feffffea"))
        for i, v in enumerate(args):
            self.w(f"r{i}", v)
        saved = {n: 0x33330000 + i for i, n in enumerate(("r4", "r5", "r6", "r7", "r8", "r9", "r10", "r11"))}
        for n, v in saved.items():
            self.w(n, v)
        self.top_sp = self.SP0
        self.w("sp", self.SP0)
        self.w("lr", RET)
        self.uc.emu_start(entry, RET, count=maxins)
        assert self.r("pc") == RET and self.r("sp") == self.SP0 and self.irq == 0 and not self.handles
        for n, v in saved.items():
            assert self.r(n) == v, n
        return self.r("r0")

    def load(self, bootline=b"BOOTZEILE"):
        """mod_boot_load direkt (Anker wie nach dem Hook)."""
        if self.rd32(ANCHOR) != MAGIC:
            self.uc.mem_write(ANCHOR, struct.pack("<7I", MAGIC, 0, 0, 0, 0, self.now, 0))
        self.calls = []
        self.uc.mem_write(0x40F0A000, bootline + b"\0")
        return chr(self.call(MC_ADDR, [self.FSO, 0x40F0A000]) & 0xFF)

    def blk(self):
        return self.rd32(ANCHOR + BLKPTR) if self.rd32(ANCHOR) == MAGIC else 0

    def ents(self):
        b = self.blk()
        out = []
        for i in range(self.rd32(b + O["nent"])):
            e = bytes(self.uc.mem_read(b + O["ent"] + i * ENT, ENT))
            k, v = e[:KEYLEN].split(b"\0")[0], e[KEYLEN:KEYLEN + VALLEN].split(b"\0")[0]
            iv, fl = struct.unpack_from("<iI", e, KEYLEN + VALLEN)
            out.append((k, v, iv if fl & 1 else None))
        return out

    def gi(self, key, dflt):
        self.uc.mem_write(0x40F0B000, key + b"\0")
        v = self.call(MC_ADDR + 8, [0x40F0B000, dflt & 0xFFFFFFFF])
        return v - (1 << 32) if v & 0x80000000 else v

    def gs(self, key, n=64):
        self.uc.mem_write(0x40F0B000, key + b"\0")
        self.uc.mem_write(0x40F0B100, b"\x55" * 64)
        v = self.call(MC_ADDR + 12, [0x40F0B000, 0x40F0B100, n])
        return (v - (1 << 32) if v & 0x80000000 else v), self.cstr(0x40F0B100)


def st3(code, nent, eline):
    if code == "O":
        return f"D{min(nent, 99):02d}"
    if code == "E":
        return f"E{min(eline, 99):02d}"
    return {"N": "NOF", "R": "SDR"}.get(code, "XXX")


def ref_log(s, bootline, now):
    """Erwarteter Dateiinhalt (alle Zeilen mit demselben otm, keine dly in mod_boot_load ohne Malloc-Retry)."""
    b = s.blk()
    st = s.rd32(b + O["st"])
    ents = s.ents()
    code = chr(st >> 8 & 0xFF)
    head = (b"MOD 2.00 INI " + st3(code, len(ents), st >> 24).encode() + b" Z %d N %d F %d ZF %d V %d WEG %d" %
            (s.rd32(b + O["lines"]), len(ents), (st >> 16) & 0xFF, st >> 24, s.rd32(b + O["nunk"]), s.rd32(b + O["log_lost"])))
    lines = [bootline, head] + [b"  " + k + b"=" + v + (b" (%d)" % iv if iv is not None else b"") for k, v, iv in ents]
    return b"".join(INI.logline(now, L) for L in lines)


def ref_free(existing):
    lo, hi, n = 0, 1, 0
    while hi <= MAXNUM:
        n += 1
        if hi not in existing:
            break
        lo, hi = hi, hi << 1
    if hi > MAXNUM:
        hi = MAXNUM + 1
    while hi - lo > 1:
        m = (lo + hi) >> 1
        n += 1
        if m in existing:
            lo = m
        else:
            hi = m
    return hi, n


BOOT_RE = re.compile(rb"^(\d{8}) MOD 2\.00 BOOT hook (\d+) task (\d+) mnt (\d+) polls (\d+) frei (\d+)\r\n")
INI_LOG = b"LOG=1\nAISO_STD = 1.5XF\nLENS1 = Takumar 50/1.4, 50, 1.4\n"


def booted(img, **kw):
    s = Sys(img)
    assert s.hook() == ["cre", "sta"]
    for k, v in kw.items():
        setattr(s, k, v)
    return s


def selftest_hook(img, sym):
    n = 0
    s = Sys(img)
    s.uc.mem_write(ANCHOR, struct.pack("<I", 0x42444F4D))             # 1.98-Magic "MODB" im Anker (Neustart nach Update)
    assert s.hook() == ["cre", "sta"] and s.calls[0] == ("cre", ANCHOR + 4, PRIO, STACK)
    assert [s.rd32(ANCHOR + o) for o in (0, 4, 8, 0x14, 0x18)] == [MAGIC, sym["mb_vtab"], 7, 1142, 0]
    n += 1
    s.now += 10
    assert s.hook() == []
    s.now = 900
    assert s.hook() == ["cre", "sta"]
    n += 2
    for used, exp in ((set(range(1, 114)), ["cre", "sta"]), (set(range(1, 115)), []), ({1, 2}, [])):
        s = Sys(img)
        s.used = used
        assert s.hook() == exp, len(used)
        s.now += 50
        assert s.hook() == []
        n += 2
    s = Sys(img)
    s.fail.add("otm")
    assert s.hook() == ["cre", "sta"] and s.hook() == []
    n += 2
    for cre_ret, tid, sta, exp in ((-1, 0, 1, ["cre"]), (5, 0, 1, ["cre"]), (5, 0xFFFFFFFE, 1, ["cre"]), (5, 5, 0, ["cre", "sta"])):
        s = Sys(img)
        s.cre_ret, s.cre_tid, s.sta_ret = cre_ret, tid, sta
        assert s.hook() == exp, (cre_ret, tid, sta, s.calls)
        s.now += 50
        assert s.hook() == [], "nach Fehler kein zweiter Versuch"
        n += 2
    return f"Hook: {n} Faelle (alter 1.98-Anker, einmal je Lauf, Neustart, Task-ID-Reserve, otm-Fehler), Register erhalten"


def selftest_task(img):
    out = []
    # 1. Normalfall mit LOG=1: Datei = Bootzeile + Kopf + Eintraege, Getter liefern die Werte
    s = booted(img, app_at=2000, mnt_at=2500)
    s.files["D:\\MODCFG.INI"] = bytearray(INI_LOG)
    s.task()
    f = bytes(s.files["D:\\MODLOG\\MODL0001.TXT"])
    m = BOOT_RE.match(f)
    assert m, f[:120]
    g = [int(x) for x in m.groups()]
    assert g[1] == 1142 and g[2] == 1142 and g[3] >= 2500 and g[4] == (2500 - 1142 + POLL - 1) // POLL and g[5] == 30, g      # Modell: 1..100 belegt (eigene Task zaehlt nicht)
    bl = f[9:f.index(b"\r\n")]
    assert f == ref_log(s, bl, s.now), f
    assert s.ents() == [(e[0], e[1], e[2]) for e in INI.ref_parse(INI_LOG)[0]]
    assert s.gi(b"log", 0) == 1 and s.gs(b"lens1") == (len(b"Takumar 50/1.4, 50, 1.4"), b"Takumar 50/1.4, 50, 1.4")
    io = [c for c in s.calls if c[0] in ("open", "read", "mkdir", "write", "close", "malloc", "wrok")]
    assert io[:5] == [("open", "D:\\MODCFG.INI", 1), ("close", "D:\\MODCFG.INI"), ("malloc",),
                      ("open", "D:\\MODCFG.INI", 1), ("read", FILEMAX)], io
    assert set(s.dlys) <= {POLL, SETTLE, PARK} and s.dlys.count(SETTLE) == 1
    out.append("LOG=1 bytegenau")
    # 2. keine INI: genau eine open-Probe, kein Malloc, kein Schreiben, Anker-Blockzeiger 0, Getter = Default
    s = booted(img)
    s.task()
    fio = [c for c in s.calls if c[0] not in ("idx", "ready")]
    assert fio == [("open", "D:\\MODCFG.INI", 1)] and s.mallocs == 0 and not s.files, fio
    assert s.rd32(ANCHOR + BLKPTR) == 0 and s.gi(b"LOG", 5) == 5 and s.gs(b"X")[0] == -1
    out.append("ohne INI nur 1 open")
    # 3. INI ohne LOG: geladen, kein mkdir/write
    s = booted(img)
    s.files["D:\\MODCFG.INI"] = bytearray(b"AISO = 0\n")
    s.task()
    assert s.gi(b"AISO", 7) == 0 and set(s.files) == {"D:\\MODCFG.INI"} and not [c for c in s.calls if c[0] in ("mkdir", "write", "wrok")]
    out.append("ohne LOG kein Schreiben")
    # 4. Lesefehler: Log trotzdem (SDR), Tabelle leer
    s = booted(img)
    s.files["D:\\MODCFG.INI"] = bytearray(b"LOG=0\nA=1\n")
    s.fail.add("read")
    s.task()
    f = bytes(s.files["D:\\MODLOG\\MODL0001.TXT"])
    assert b" INI SDR " in f and s.ents() == [] and f == ref_log(s, f[9:f.index(b"\r\n")], s.now)
    out.append("Lesefehler -> Log SDR")
    # 5. Malloc: 3 Versuche mit 200 ms, dann nichts; unbrauchbarer Zeiger: 1 Versuch
    s = booted(img)
    s.files["D:\\MODCFG.INI"] = bytearray(INI_LOG)
    s.fail.add("malloc")
    s.task()
    assert s.mallocs == TRIES and s.dlys.count(MDLY) == TRIES - 1 and set(s.files) == {"D:\\MODCFG.INI"} and s.blk() == 0
    for bad in (0x40800002, 0x02000000, 0xC0000000 - 0x100):
        s = booted(img, malloc_ret=bad)
        s.files["D:\\MODCFG.INI"] = bytearray(INI_LOG)
        s.task()
        assert s.mallocs == 1 and s.blk() == 0 and set(s.files) == {"D:\\MODCFG.INI"}
    out.append("Malloc 3x / unbrauchbar")
    # 6. D: nie gemountet / App nie / Index kaputt / Treiber nach Nachlauf weg / Karte steckt nicht: kein open
    for kw in (dict(mnt_at=None), dict(app_at=10 ** 9), dict(idx=-1), dict(idx=7), dict(mnt_at=1200, umnt_at=1400),
               dict(ready=False)):
        s = booted(img, **kw)
        s.files["D:\\MODCFG.INI"] = bytearray(INI_LOG)
        s.task()
        assert not [c for c in s.calls if c[0] in ("open", "malloc")], (kw, s.calls)
    out.append("kein D: -> kein IO")
    # 7. schreibgeschuetzt: geladen, Log P (kein mkdir/open 0)
    s = booted(img, wrok=False)
    s.files["D:\\MODCFG.INI"] = bytearray(INI_LOG)
    s.task()
    assert s.gi(b"LOG", 0) == 1 and s.rd32(s.blk() + O["log_st"]) & 0xFF == ord("P") and not [c for c in s.calls if c[0] == "mkdir"]
    out.append("Schreibschutz P")
    # 8. open/write/close-Fehler
    for f_, exp in ((("open", "D:\\MODLOG\\MODL0001.TXT"), "A"), (("write", "D:\\MODLOG\\MODL0001.TXT"), "B"),
                    (("close", "D:\\MODLOG\\MODL0001.TXT"), "C"), (("mkdir", "D:\\MODLOG"), "A")):
        s = booted(img)
        s.files["D:\\MODCFG.INI"] = bytearray(INI_LOG)
        s.fail.add(f_)
        s.task()
        assert chr(s.rd32(s.blk() + O["log_st"]) & 0xFF) == exp, (f_, s.rd32(s.blk() + O["log_st"]))
    out.append("A/B/C")
    # 9. otm scheitert in der Task (kein Mount): sofort parken
    s = booted(img, mnt_at=None)
    s.fail.add("otm")
    s.task()
    assert not [c for c in s.calls if c[0] == "open"]
    out.append("otm-Fehler")
    return "Task: " + ", ".join(out)


def selftest_numbers(img):
    rng = random.Random(200)
    sets = [set(), {1}, {1, 2, 3}, set(range(1, 8)), set(range(1, 9)), set(range(1, 101)), set(range(1, 1001)),
            {1, 2, 4}, {2, 3}, {1, 2, 3, 5, 6, 7, 8}, set(range(1, 9999)), set(range(1, 10000)), set(range(1, 5000)) | {9999}]
    for _ in range(40):
        k = rng.randrange(0, 3000)
        sets.append(set(range(1, k + 1)) | {rng.randrange(1, 9999) for _ in range(rng.randrange(0, 20))})
    worst = 0
    for ex in sets:
        s = Sys(img)
        s.dirs.add("D:\\MODLOG")
        s.files["D:\\MODCFG.INI"] = bytearray(b"LOG=1\n")
        for i in ex:
            s.files[f"D:\\MODLOG\\MODL{i:04d}.TXT"] = bytearray(b"alt")
        st = s.load()
        assert st == "O"
        exp, probes = ref_free(ex)
        b = s.blk()
        got = s.rd32(b + O["log_probes"])
        assert got == probes and probes <= 28, (len(ex), got, probes)
        worst = max(worst, probes)
        ls = chr(s.rd32(b + O["log_st"]) & 0xFF)
        if exp > MAXNUM:
            assert ls == "V" and all(v == b"alt" for k, v in s.files.items() if "MODLOG" in k)
        else:
            assert ls == "O" and s.rd32(b + O["log_fnum"]) == exp and f"D:\\MODLOG\\MODL{exp:04d}.TXT" in s.files
            assert all(s.files[f"D:\\MODLOG\\MODL{i:04d}.TXT"] == b"alt" for i in ex)
    return f"Dateinummern: {len(sets)} Belegungen (leer, Luecken, 1..9998, voll), == Referenz, nie vorhandene Datei " \
           f"geoeffnet, max {worst} Proben"


def selftest_parser(img, n):
    rng = random.Random(2000)
    cases = [b"", b"LOG=0", b"a=1\nb=2\n", b"\xef\xbb\xbfX=7\r\n", b"Q" * 2047 + b"\n", b"Z=1\n" * 600,
             b"".join(b"K%d=%d\n" % (i, i) for i in range(40)), b"K=1\nK=2\nk=3\n", b" X =  y z  \n"]
    s = Sys(img)
    for i in range(n + len(cases)):
        data = cases[i] if i < len(cases) else INI.rnd_ini(rng)
        s.files = {"D:\\MODCFG.INI": bytearray(data)}
        s.load()
        ref, err, eline, lines, full = INI.ref_parse(data)
        assert s.ents() == ref, (data[:80], s.ents()[:3], ref[:3])
        st = s.rd32(s.blk() + O["st"])
        code = "E" if err else "O"
        assert st == ord("D") | ord(code) << 8 | min(err, 255) << 16 | min(eline, 255) << 24, hex(st)
        assert s.rd32(s.blk() + O["lines"]) == lines and s.rd32(s.blk() + O["nunk"]) == full
        logon = any(k == b"LOG" and iv for k, _, iv in ref)
        assert (len([k for k in s.files if "MODLOG" in k]) > 0) == logon
        s.files = {}
    return f"Parser: {n + len(cases)} INI-Dateien == Referenz 1.96 (Eintraege, Status, Zeilen; Log genau bei LOG != 0)"


def selftest_direct(img):
    out = []
    s = Sys(img)
    s.uc.mem_write(ANCHOR, struct.pack("<I", 0x31444F4D))             # fremder Anker ("MOD1"): nichts
    s.files["D:\\MODCFG.INI"] = bytearray(b"A=1\n")
    assert chr(s.call(MC_ADDR, [s.FSO, 0]) & 0xFF) == "X" and s.mallocs == 0
    s = Sys(img)
    assert s.load() == "N"
    s.files["D:\\MODCFG.INI"] = bytearray(b"A=1\n")
    for bad in (0, 0x40450001, 0x02000000):
        assert chr(s.call(MC_ADDR, [bad, 0]) & 0xFF) == "F"
    s.wr32(s.FSO, 0)
    assert chr(s.call(MC_ADDR, [s.FSO, 0]) & 0xFF) == "F"
    s.wr32(s.FSO, FS_VT)
    s.ready = False
    assert s.load() == "M" and s.mallocs == 0
    s.ready = True
    out.append("Anker/fs-Pruefung, D: steckt nicht")
    # Probe ok, zweites open scheitert (Datei inzwischen weg): N, Defaults, kein Log, Block bleibt
    s2 = Sys(img)
    s2.files["D:\\MODCFG.INI"] = bytearray(b"LOG=1\nA=1\n")
    s2.vanish = True
    assert s2.load() == "N" and s2.mallocs == 1 and s2.blk() and s2.gi(b"A", 9) == 9
    assert not [k for k in s2.files if "MODLOG" in k]
    out.append("Probe ok/open weg")
    # zweiter Aufruf: Block wiederverwendet, neue Werte; Bootzeile NULL ok
    assert s.load() == "O" and s.gi(b"A", 0) == 1 and s.mallocs == 1
    s.files["D:\\MODCFG.INI"] = bytearray(b"A=2\nLOG=1\n")
    assert chr(s.call(MC_ADDR, [s.FSO, 0]) & 0xFF) == "O" and s.gi(b"A", 0) == 2 and s.mallocs == 1
    assert bytes(s.files["D:\\MODLOG\\MODL0001.TXT"]).startswith(b"%08d MOD 2.00 INI D02" % s.now)
    out.append("Wiederholung/NULL-Bootzeile")
    # Getter: kaputter Block / seqlock ungerade / alter Anker-Magic -> Default
    b = s.blk()
    s.wr32(b + O["seq"], s.rd32(b + O["seq"]) | 1)
    assert s.gi(b"A", 9) == 9 and s.gs(b"A")[0] == -1
    s.wr32(b + O["seq"], s.rd32(b + O["seq"]) + 1)
    assert s.gi(b"A", 9) == 2
    for off, val in ((0, 0), (4, b + 4), (8, 1), (12, 1)):
        old = s.rd32(b + off)
        s.wr32(b + off, val)
        assert s.gi(b"A", 9) == 9, off
        s.wr32(b + off, old)
    s.wr32(ANCHOR, 0x42444F4D)
    assert s.gi(b"A", 9) == 9
    s.wr32(ANCHOR, MAGIC)
    s.wr32(ANCHOR + BLKPTR, b + 0x10)
    assert s.gi(b"A", 9) == 9
    s.wr32(ANCHOR + BLKPTR, b)
    out.append("Getter-Pruefungen")
    # mod_log: Ring mehrfach umgelaufen, bytegenau
    head0 = s.rd32(b + O["log_head"])
    exp = bytearray()
    rng = random.Random(9)
    for _ in range(200):
        t = bytes(rng.randrange(0x20, 0x7F) for _ in range(rng.choice([0, 3, 60, 108, 109, 150])))
        s.now = rng.randrange(0, 1 << 32)
        s.uc.mem_write(0x40F0C000, t + b"\0")
        s.call(MC_ADDR + 4, [0x40F0C000])
        exp += INI.logline(s.now, t)
    head = s.rd32(b + O["log_head"])
    ring = bytes(s.uc.mem_read(b + O["ring"], RING))
    assert head - head0 == len(exp) > 2 * RING and all(ring[p & (RING - 1)] == exp[p - head0] for p in range(head - RING, head))
    out.append("mod_log Ring")
    # Ring-Ueberlauf vor dem Flush: Datei = letzte RING Bytes, WEG gezaehlt
    s.files["D:\\MODCFG.INI"] = bytearray(b"LOG=1\n")
    done0 = s.rd32(b + O["log_done"])
    s.load()
    f = bytes(s.files["D:\\MODLOG\\MODL0002.TXT"])
    head = s.rd32(b + O["log_head"])
    assert len(f) == RING and s.rd32(b + O["log_lost"]) == head - done0 - RING
    out.append("Ring-Ueberlauf WEG")
    return "Direkt: " + ", ".join(out)


def selftest_stack(img):
    s = booted(img)
    s.files["D:\\MODCFG.INI"] = bytearray(INI_LOG)
    s.task()
    d = dict(s.depth)
    assert max(d.values()) <= 1024, d
    return "Stack Task (bis in MODC2): max " + str(max(d.values())) + f" B an Firmware-Aufrufen (Task-Stack {STACK:#x}); " + \
        ", ".join(f"{k} {v}" for k, v in sorted(d.items()) if k in ("open", "read", "write", "malloc", "mkdir"))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--entries", action="store_true")
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--quick", action="store_true")
    a = ap.parse_args()
    mb, msym = build_mb()
    mc, csym = build_mc()
    res = entries(mb, mc)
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
    img = image200(res)
    built = ROOT / "build/fwdc230b_dec_s200.bin"
    if built.exists():                              # Emulator-Image == apply_patch-Image (bis aufs Ausgleichswort)
        bd = built.read_bytes()
        diff = [i for i in range(0, 0x01000000, 4) if bd[i:i + 4] != img[i:i + 4]]
        assert [ROM + i for i in diff] in ([], [0x020001F0]), [hex(ROM + i) for i in diff[:8]]
        print("Image: Emulator-Image == build/fwdc230b_dec_s200.bin (ausser Ausgleichswort 0x020001F0)")
    print(selftest_fw(res))
    print(selftest_audit(mb, msym, mc, csym))
    print(selftest_hook(img, msym))
    print(selftest_task(img))
    print(selftest_numbers(img))
    print(selftest_direct(img))
    print(selftest_stack(img))
    print(selftest_parser(img, 60 if a.quick else 800))
    print(f"MBOOT2: {len(mb)} B @0x{MB_ADDR:08X}; MODC2: {len(mc)} B @0x{MC_ADDR:08X}, Block {BLK_SIZE} B; Selbsttests 2.00 OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
