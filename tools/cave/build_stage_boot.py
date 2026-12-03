#!/usr/bin/env python3
"""
build_stage_boot.py — Stufe 1.98 (Rueckweg 1.99): Probe "Boot fertig" + Firmware Info ohne Diagnosedateien.
Notiz: notes/stage_boot.md. Quellen tools/mod/mod_boot.c + mod_boot.ld, tools/hp/hp_file.c (-DHP_NOFILES).

  FD3SN4  C-Blob 0x02AE0000 (hp_file.c -DHP_POLL -DHP_SHOTCNT -DHP_NOFILES): Zeile [Firmware Info] = Version +
          Ausloesezaehler wie 1.86, KEINE Dateien mehr (HPDG/FD3D/FD3C entfallen). Hook HMENS unveraendert.
  MBOOT   C-Blob 0x02AF4000: Huelle des Hooks HBOOT + eigene Task (Warten auf D:, mkdir D:\\MODLOG, eine Logzeile).
  HBOOT   0x0230A480 Steuer-Task FUN_0230a324 vor der Ereignisschleife: bl 0x0270c3cc -> bl MBOOT.

  PYTHONPATH=build/pytools:build/pylib python3 tools/cave/build_stage_boot.py [--entries|--check]
Image 98 = Stufe 94 mit FD3SN4 statt FD3SN3 + MBOOT/HBOOT, Version 1.98; 13r99 = Stufe 13 mit 1.99.
"""
import argparse, re, struct, sys, tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT / "tools/cave"))
sys.path.insert(0, str(ROOT / "tools"))
import build_stage12 as s12                     # noqa: E402
import build_stage_eye2 as e2                   # noqa: E402
import build_stage_hpdiag as H                  # noqa: E402
import build_stage_shot as SH                   # noqa: E402
import build_stage_ini as INI                   # noqa: E402

ROM = 0x02000000
DEC = INI.DEC
MOD_DIR = ROOT / "tools/mod"
MB_ADDR, MB_SLOT = 0x02AF4000, 0x1000
HOOK, HOOK_ORIG, SET_FLG = 0x0230A480, bytes.fromhex("d10710eb"), 0x0270C3CC
HPF, HPF_SLOT = SH.FADDR, SH.FSLOT
FW = dict(otm=0x024C4768, dly=0x0270BF34, cre=0x0270C034, sta=0x0270C044, ref=0x024ACF90, drvidx=0x026EFF28, ready=0x026F0CEC,
          wrok=0x026F0D10, mkdir=0x026F0444, open=0x026EFF48, write=0x026F012C, close=0x026F000C)
FS_CALLS = ("drvidx", "ready", "wrok", "mkdir", "open", "write", "close")
ANCHOR, MAGIC = 0x40409518, 0x42444F4D
PRIO, STACK = 0x18, 0x1000
POLL, WAIT, SETTLE, PARK, MAXSCAN = 200, 20000, 500, 60000, 100
MAXTSK, RESERVE, E_NOEXS = 130, 16, 0xFFD60000
FS_VT, APP_GRD, APP_OBJ, APP_VT = INI.FS_VT, INI.APP_GRD, INI.APP_OBJ, INI.APP_VT
VERSIONS = {98: "1.94 + Boot-Probe (MBOOT/HBOOT, Log D:\\MODLOG) + Firmware Info ohne Dateien (FD3SN4)",
            99: "Rollback 13r nach Stufe 1.98"}
DESC_FD3SN4 = ("C-Blob 1.98 (zig, tools/hp/hp_file.c -DHP_POLL -DHP_SHOTCNT -DHP_NOFILES): Menuezeile 'Ver:1.98 "
               "<Ausloesezaehler>' wie FD3SN3, aber ohne Diagnosedateien (HPDG/FD3D/FD3C); Einsprung 0x02AE0000 (HMENS); "
               "ersetzt FD3SN3")
DESC_MODB = ("C-Blob 1.98 (zig, tools/mod/mod_boot.c): Huelle Hook HBOOT (push r0-r3/r12/lr, bl mb_hook_c, pop, b 0x0270c3cc); "
             "mb_hook_c legt einmal je Einschalten eine Task an (Prio 0x18, Stack 0x1000, Objekt im Anker 0x40409518); "
             "Task wartet <= 20 s auf D:, mkdir D:\\MODLOG, schreibt eine Zeile in D:\\MODLOG\\MODLnnnn.TXT, parkt")
DESC_HBOOT = ("FUN_0230a324 (Steuer-Task vor der Ereignisschleife, einmal je Einschalten): bl 0x0270c3cc -> bl MBOOT "
              "0x02AF4000 (Task anlegen, dann weiter nach 0x0270c3cc mit Original-r0..r3)")


# ===========================================================================
# Bau
# ===========================================================================
def build_mb():
    v = e2.zig("version", capture=True).stdout.strip()
    assert v == e2.ZIG_VERSION, f"zig {v} != {e2.ZIG_VERSION}"
    elf = Path(tempfile.mkdtemp()) / "modb.elf"
    e2.zig("cc", *e2.CFLAGS, "-Os", "-g", str(MOD_DIR / "mod_boot.c"), "-o", str(elf), "-T", str(MOD_DIR / "mod_boot.ld"),
           "-Wl,--gc-sections", "-Wl,--entry=mb_entry", capture=True)
    code, sym = H._text(elf.read_bytes(), MB_ADDR)
    assert sym["mb_entry"] == MB_ADDR and len(code) <= MB_SLOT and len(code) % 4 == 0, (hex(sym["mb_entry"]), len(code))
    return code, sym


def build_sn4(nofiles=True, extra=()):
    elf = Path(tempfile.mkdtemp()) / "fd3sn4.elf"
    defs = ["-DHP_POLL=1", "-DHP_SHOTCNT=1"] + (["-DHP_NOFILES=1"] if nofiles else []) + list(extra)
    e2.zig("cc", *SH.F.CFLAGS, *H.file_defines(), *defs, "-I", str(SH.F.FD3_DIR), "-I", str(SH.HP_DIR),
           str(SH.HP_DIR / "hp_file.c"), "-o", str(elf), "-T", str(SH.HP_DIR / "hp_file.ld"), "-Wl,--gc-sections",
           "-Wl,--entry=hpf_entry", capture=True)
    code, sym = H._text(elf.read_bytes(), HPF)
    assert sym["hpf_entry"] == HPF and len(code) <= HPF_SLOT, (hex(sym["hpf_entry"]), len(code))
    return code, sym


def version_entries():
    out = {}
    for n, d in VERSIONS.items():
        out[f"VN{n}A"] = (0x0200011C, b"\x0c", bytes([n]), f"Binaeres Versionsfeld KopieA: 1.{n} ({d})")
        out[f"VN{n}B"] = (0x0202001C, b"\x0c", bytes([n]), f"Binaeres Versionsfeld KopieB: 1.{n}")
        out[f"V{n}A"] = (0x02000166, b"12", str(n).encode(), f"ASCII KopieA: Menue 'Ver:1.{n}'")
        out[f"V{n}B"] = (0x02020066, b"12", str(n).encode(), f"ASCII KopieB: 1.{n}")
    return out


def entries(mb, sn4):
    e = {"FD3SN4": (HPF, b"\xff" * len(sn4), sn4, DESC_FD3SN4),
         "MBOOT": (MB_ADDR, b"\xff" * len(mb), mb, DESC_MODB),
         "HBOOT": (HOOK, HOOK_ORIG, H.bl(HOOK, MB_ADDR), DESC_HBOOT)}
    e.update(version_entries())
    return e


def image98(e):
    from apply_patch import PATCHES
    d = bytearray(INI.s94())
    n3 = len(PATCHES["FD3SN3"][2])
    assert bytes(d[HPF - ROM:HPF - ROM + n3]) == PATCHES["FD3SN3"][2], "s94: FD3SN3"
    d[HPF - ROM:HPF - ROM + n3] = b"\xff" * n3
    for k in ("FD3SN4", "MBOOT", "HBOOT", "VN98A", "VN98B", "V98A", "V98B"):
        a, o, n, _ = e[k]
        cur = bytes(d[a - ROM:a - ROM + len(o)])
        assert cur == o or (k.startswith("V") and len(o) <= 2), (k, cur.hex())
        d[a - ROM:a - ROM + len(n)] = n
    return bytes(d)


# ===========================================================================
# Firmware-Fakten
# ===========================================================================
def dis(d, a, n):
    return [f"{i.mnemonic} {i.op_str}" for i in s12.dis(d[a - ROM:a - ROM + n], a)]


def selftest_fw(e):
    d94 = INI.s94()
    r = lambda a, n, d=DEC: d[a - ROM:a - ROM + n]
    # Hookstelle: Original und s94 gleich; Kontext wie notes/feas_boot_ready.md K2
    assert r(HOOK, 4) == HOOK_ORIG and r(HOOK, 4, d94) == HOOK_ORIG, "HBOOT: Originalbytes"
    ctx = dis(DEC, HOOK - 8, 16)
    assert ctx == ["mov r1, #0x108", "mov r0, r5", "bl #0x270c3cc", "bl #0x270de4c"], ctx
    assert dis(DEC, 0x0270DE4C, 4) == ["ldr r0, [pc, #0xd2c]"], "Nachfolger ueberschreibt r0 sofort"
    # set_flg-Wrapper (Ziel der Huelle)
    assert dis(DEC, SET_FLG, 8) == ["push {r4, lr}", "ldr r0, [r0, #4]"], "0x0270c3cc"
    # Task-Wrapper (Muster fd3 1.54, notes/stage_fd3.md 5)
    assert dis(DEC, FW["cre"], 16) == ["mov r3, r2", "mov r2, r1", "mov r1, #0", "b #0x270bf7c"], "cre_tsk-Wrapper"
    c = dis(DEC, 0x0270BF7C, 0x68)
    assert "add r3, r4, #4" in c and "stm r3, {r5, r6, r7}" in c and "str r5, [r4, #4]" in c and "str r4, [sp]" in c, c
    assert struct.unpack_from("<3I", DEC, 0x02A546BC - ROM) == (0, 3, 0x0270C1DC), "T_CTSK-Vorlage {exinf, attr 3, task}"
    assert dis(DEC, 0x0270C1DC, 24) == ["push {r4, lr}", "ldr r1, [r0]", "ldr r1, [r1, #8]", "blx r1",
                                         "pop {r4, lr}", "b #0x2308208"], "Task-Einsprung ruft obj->vt[2](obj)"
    assert dis(DEC, FW["sta"], 12) == ["push {r4, lr}", "mov r1, r0", "ldr r0, [r0, #4]"], "sta_tsk-Wrapper"
    # tk_ref_tsk wie fd3 (build_stage_fd3.py Fixrunde): Stub, svc #9, Firmware-Taskliste zaehlt rc == 0, TMaxTskId
    assert r(FW["ref"], 0x28) == bytes.fromhex("04e02de50cd04de2f000cde10d00a0e10c209de508109fe55e1100eb0cd08de204f09de4"
                                               "00021880"), "tk_ref_tsk-Stub"
    assert r(0x024B1528, 12) == bytes.fromhex("10402de9090000ef1080bde8"), "svc #9"
    assert r(0x0270C184, 0x14) == bytes.fromhex("0d10a0e10400a0e17f83f6eb000050e30b00001a"), "Taskliste: ref_tsk, rc==0"
    assert r(0x0270C270, 10) == b"TMaxTskId\0" and r(0x02A57190, 4) == struct.pack("<I", MAXTSK), "TMaxTskId"
    # Laufwerks-Index / Treibertabelle / mkdir (notes/feas_boot_ready.md 2 + 5)
    assert dis(DEC, FW["drvidx"], 8) == ["ldr r0, [r0, #8]", "b #0x2736b14"], "drv_idx"
    assert dis(DEC, 0x026EFF30, 24) == ["mov r2, r0", "cmp r1, #0", "mov r0, #0", "ldrge r0, [r2, #0x14]",
                                         "ldrge r0, [r0, r1, lsl #2]", "bx lr"], "Treibertabelle fs+0x14[idx]"
    mk = dis(DEC, FW["mkdir"], 0x6C)
    assert mk[3:6] == ["mov r6, #0", "bl #0x26eff28", "mov r1, r0"] and "ldr r2, [r0, #0x28]" in mk and \
        "strb r0, [r5, #0x20]" in mk and mk[-1] == "pop {r4, r5, r6, r7, r8, pc}", mk
    op = dis(DEC, FW["open"], 0x34)
    assert op[11:13] == ["movs r4, r0", "beq #0x26efffc"], "open: ohne Treiber sofort 0"
    # Adressen wie die schon am Body gelaufenen Blobs
    src = (ROOT / "tools/hp/hp_file.ld").read_text() + (ROOT / "tools/mod/mod_ini.ld").read_text()
    for k, nm in (("open", "fw_fs_open"), ("write", "fw_fs_write"), ("close", "fw_fs_close"), ("ready", "fw_fs_ready"),
                  ("wrok", "fw_fs_wrok"), ("otm", "fw_get_otm")):
        assert int(re.search(rf"{nm}\s*=\s*(0x[0-9A-Fa-f]+)", src).group(1), 16) == FW[k], k
    g = (ROOT / "tools/fd3/fd3.ld").read_text()
    for k, nm in (("cre", "fw_cre_tsk"), ("sta", "fw_sta_tsk"), ("dly", "fw_dly_tsk"), ("ref", "fw_ref_tsk")):
        assert int(re.search(rf"{nm}\s*=\s*(0x[0-9A-Fa-f]+)", g).group(1), 16) == FW[k], k
    ld = (MOD_DIR / "mod_boot.ld").read_text()
    for k, nm in (("otm", "fw_get_otm"), ("dly", "fw_dly"), ("cre", "fw_cre_tsk"), ("sta", "fw_sta_tsk"), ("ref", "fw_ref_tsk"),
                  ("drvidx", "fw_drv_idx"), ("ready", "fw_fs_ready"), ("wrok", "fw_fs_wrok"), ("mkdir", "fw_fs_mkdir"),
                  ("open", "fw_fs_open"), ("write", "fw_fs_write"), ("close", "fw_fs_close")):
        assert int(re.search(rf"{nm}\s*=\s*(0x[0-9A-Fa-f]+)", ld).group(1), 16) == FW[k], k
    assert int(re.search(r"fw_set_flg\s*=\s*(0x[0-9A-Fa-f]+)", ld).group(1), 16) == SET_FLG
    src_c = (MOD_DIR / "mod_boot.c").read_text()
    for n, v in (("FS_VT", FS_VT), ("APP_GRD", APP_GRD), ("APP_OBJ", APP_OBJ), ("APP_VT", APP_VT), ("MB_ANCHOR", ANCHOR),
                 ("MB_MAGIC", MAGIC)):
        assert re.search(rf"#define {n}\s+0x{v:08X}u", src_c), n
    # Cave frei (Basis, s94), keine Ueberlappung mit den Patches von 1.94 bzw. MODC (1.96)
    assert r(MB_ADDR, MB_SLOT) == b"\xff" * MB_SLOT and r(MB_ADDR, MB_SLOT, d94) == b"\xff" * MB_SLOT, "Cave belegt"
    from apply_patch import PATCHES
    from build_all import STAGES
    for k in STAGES["94"][2].split(",") + ["MODC"]:
        a, _, n, _ = PATCHES[k]
        assert a + len(n) <= MB_ADDR or MB_ADDR + MB_SLOT <= a, k
        assert a + len(n) <= HOOK or HOOK + 4 <= a, k
    INI.selftest_fw(None)                           # Anker 0x40409518 ohne Leser (Literal/movw ARM+Thumb), Nachbarn
    return ("Firmware: Hook K2 (Kontext, r0 danach neu), set_flg/cre/sta/Task-Einsprung/T_CTSK, drv_idx/Tabelle/mkdir/"
            "open, Adressen == Body-Blobs, Cave frei, Anker ohne Leser")


def selftest_audit(mb, msym, sn4, ssym):
    a = H.audit(mb, MB_ADDR, msym["__mb_code_end"], set(FW.values()) | {SET_FLG}, veneer_end=None, name="MBOOT")
    exp = s12.asm(f"""
        push {{r0, r1, r2, r3, r12, lr}}
        bl {msym['mb_hook_c']:#x}
        pop {{r0, r1, r2, r3, r12, lr}}
        b {SET_FLG:#x}
        bx lr""", MB_ADDR)
    assert mb[:len(exp)] == exp and msym["mb_nop"] == MB_ADDR + 16, "Huelle != Quelle"
    vt = struct.unpack_from("<3I", mb, msym["mb_vtab"] - MB_ADDR)
    assert vt == (msym["mb_nop"], msym["mb_nop"], msym["mb_task"]), [hex(x) for x in vt]
    b = H.audit(sn4, HPF, ssym["__hpf_code_end"], {SH.CAM_MGR, SH.SET_TEXT}, name="FD3SN4")
    return (f"Audit: MBOOT {a['insn']} Befehle, max sub sp {a['maxsub']}, externe Ziele = {len(FW) + 1} Firmware-Funktionen, "
            f"Huelle/vt bytegenau; FD3SN4 {b['insn']} Befehle, externe Ziele nur Zaehler-Singleton + set_text (kein Datei-API)")


def selftest_regress():
    from apply_patch import PATCHES
    code, _ = build_sn4(nofiles=False)
    assert code == PATCHES["FD3SN3"][2], "Build ohne HP_NOFILES != FD3SN3"
    return f"Regression: ohne HP_NOFILES bytegleich FD3SN3 ({len(code)} B)"


def selftest_sn4(sn4, ssym):
    """hpf_entry (Hook HMENS) im Emulator: genau ein set_text mit Version + Zaehler, kein weiterer Aufruf."""
    from unicorn import Uc, UC_ARCH_ARM, UC_MODE_ARM, UC_HOOK_CODE
    from unicorn.arm_const import UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_SP, UC_ARM_REG_LR, UC_ARM_REG_PC
    n = 0
    for v, mgr, ok in ((0, 0x40001000, True), (12345, 0x40001000, True), (4294967295, 0x40001000, True),
                       (7, 0, False), (7, 0x40001002, False)):
        uc = Uc(UC_ARCH_ARM, UC_MODE_ARM)
        uc.mem_map(ROM, 0x01000000)
        uc.mem_map(0x40000000, 0x100000)
        uc.mem_map(0x40F00000, 0x10000)
        uc.mem_write(HPF, sn4)
        uc.mem_write(SH.CAM_MGR, bytes.fromhex("1eff2fe1"))
        uc.mem_write(SH.SET_TEXT, bytes.fromhex("1eff2fe1"))
        RET = 0x02FFFFF0
        uc.mem_write(RET, bytes.fromhex("feffffea"))
        uc.mem_write(0x40001040, struct.pack("<I", 0x40002000))
        uc.mem_write(0x40002000, struct.pack("<I", v))
        uc.mem_write(0x40F08000, b"Ver:1.98\0")
        out = []
        ext = []

        def on(u, a, s, _):
            if a == SH.CAM_MGR:
                u.reg_write(UC_ARM_REG_R0, mgr)
            elif a == SH.SET_TEXT:
                out.append(bytes(u.mem_read(u.reg_read(UC_ARM_REG_R1), 40)).split(b"\0")[0])
            elif not HPF <= a < HPF + HPF_SLOT and a != RET:
                ext.append(a)
        uc.hook_add(UC_HOOK_CODE, on)
        uc.reg_write(UC_ARM_REG_R0, 0x1234)
        uc.reg_write(UC_ARM_REG_R1, 0x40F08000)
        uc.reg_write(UC_ARM_REG_SP, 0x40F0F000)
        uc.reg_write(UC_ARM_REG_LR, RET)
        uc.emu_start(HPF, RET, count=200_000)
        assert uc.reg_read(UC_ARM_REG_PC) == RET and uc.reg_read(UC_ARM_REG_SP) == 0x40F0F000
        exp = b"Ver:1.98 " + (str(v).encode() if ok else b"?")
        assert out == [exp] and set(ext) <= {SH.CAM_MGR, SH.SET_TEXT}, (out, [hex(x) for x in ext])
        n += 1
    return f"FD3SN4 ueber hpf_entry: {n} Faelle, genau ein set_text 'Ver:1.98 <Zaehler>', keine anderen Aufrufe"


# ===========================================================================
# Emulator: Hook + Task
# ===========================================================================
class Park(Exception):
    pass


class Boot:
    """Unicorn: Image 98, Firmware-Funktionen als Modell (Zeit, Task-API, Dateisystem nur D:)."""
    SP0 = 0x40F0F000
    FSO, ARR, VOL = 0x40450000, 0x40450100, 0x40450200
    HOOKRET = HOOK + 4

    def __init__(self, img):
        from unicorn import Uc, UC_ARCH_ARM, UC_MODE_ARM, UC_HOOK_CODE
        from unicorn import arm_const as A
        self.A = A
        uc = self.uc = Uc(UC_ARCH_ARM, UC_MODE_ARM)
        uc.mem_map(ROM, 0x01000000)
        uc.mem_write(ROM, img[:0x01000000])
        uc.mem_map(0x40400000, 0x100000)
        uc.mem_map(0x40F00000, 0x10000)
        uc.mem_write(ANCHOR, bytes(range(0x37, 0x37 + 28)))      # .data-Inhalt nach dem Boot (alte Tab-Liste)
        self.now = 1500
        self.app_at = 0                                            # ab dieser Zeit App-Singleton fertig
        self.mnt_at = 0                                            # ab dieser Zeit D: gemountet (None = nie)
        self.umnt_at = None                                        # ab dieser Zeit Treiber wieder weg
        self.used = set(range(1, 101))                             # belegte Task-IDs (tk_ref_tsk -> E_OK)
        self.ref_err = None                                        # ref_tsk liefert immer diesen Code
        self.refs = 0
        self.idx = 1
        self.ready = True
        self.wrok = True
        self.dirs = set()
        self.files = {}
        self.fail = set()
        self.mk_err = 8                                            # Treiberfehler bei "existiert"
        self.mk_unsupported = False
        self.cre_ret, self.cre_tid, self.sta_ret = 7, 7, 1
        self.calls = []
        self.handles = {}
        self.hn = 0x100
        self.depth = {}
        self.top_sp = self.SP0
        self.dlys = []
        fw_at = {v: k for k, v in FW.items()}
        for a in fw_at:
            uc.mem_write(a, bytes.fromhex("1eff2fe1"))
        uc.hook_add(UC_HOOK_CODE, self._fw, begin=min(fw_at), end=max(fw_at))
        self.fw_at = fw_at
        self._app(False)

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

    def _app(self, on):
        self.wr32(APP_GRD, 1 if on else 0)
        self.wr32(APP_OBJ, APP_VT if on else 0)
        self.wr32(APP_OBJ + 0x10, self.FSO if on else 0)
        self.wr32(self.FSO, FS_VT)
        self.wr32(self.FSO + 8, self.VOL)
        self.wr32(self.FSO + 0x14, self.ARR)

    def _tick(self):
        self._app(self.now >= self.app_at)
        m = self.mounted()
        self.wr32(self.ARR + 4 * self.idx if 0 <= self.idx < 4 else self.ARR, 0x40460000 if m else 0)

    def mounted(self):
        return self.mnt_at is not None and self.now >= self.mnt_at and not (self.umnt_at is not None and
                                                                             self.now >= self.umnt_at)

    def _fw(self, uc, a, size, _):
        k = self.fw_at.get(a)
        if k is None:
            return
        ret = 0
        sp = self.r("sp")
        self.depth[k] = max(self.depth.get(k, 0), self.top_sp - sp)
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
            self.now += ms
            self._tick()
            ret = 1
        elif k == "cre":
            obj, prio, stk = self.r("r0"), self.r("r1"), self.r("r2")
            self.calls.append(("cre", obj, prio, stk))
            assert self.rd32(obj) != 0
            self.wr32(obj + 4, 0)
            self.wr32(obj + 8, prio)
            self.wr32(obj + 12, stk)
            if self.cre_ret > 0:
                self.wr32(obj + 4, self.cre_tid)
            ret = self.cre_ret
        elif k == "ref":
            tid = self.r("r0")
            self.refs += 1
            assert 1 <= tid <= MAXTSK and self.r("r1") >= 0x40F00000, tid
            ret = self.ref_err if self.ref_err is not None else (0 if tid in self.used else E_NOEXS)
        elif k == "sta":
            self.calls.append(("sta", self.r("r0")))
            ret = self.sta_ret
        elif k == "drvidx":
            p = self.cstr(self.r("r1"))
            assert p == b"D:", p
            self.calls.append(("idx",))
            ret = self.idx
        elif k in ("ready", "wrok"):
            dn = self.cstr(self.r("r1"))
            assert dn == b"D:", dn
            self.calls.append((k,))
            ret = int(self.ready if k == "ready" else self.wrok)
        elif k == "mkdir":
            p = self.cstr(self.r("r1")).decode()
            assert p == "D:\\MODLOG", p
            assert self.mounted() and self.wrok
            self.calls.append(("mkdir", p))
            if self.mk_unsupported or ("mkdir", p) in self.fail:
                ret, err = 0, 5
            elif p in self.dirs:
                ret, err = 0, self.mk_err
            else:
                self.dirs.add(p)
                ret, err = 1, 0
            uc.mem_write(self.FSO + 0x20, bytes([err]))
        elif k == "open":
            path = self.cstr(self.r("r1")).decode()
            mode, hp = self.r("r2"), self.r("r3")
            self.calls.append(("open", path, mode))
            assert path.startswith("D:\\") and mode in (0, 1) and len(path) < 40, path
            assert self.mounted(), "open ohne Mount"
            dr = path.rsplit("\\", 1)[0]
            assert dr == "D:" or dr in self.dirs, f"open in fehlendem Ordner {path}"
            ok = ("open", path) not in self.fail
            if mode == 1:
                ok = ok and path in self.files
            else:
                assert path not in self.files, f"Modus 0 auf vorhandene Datei {path}"
                assert self.wrok
                if ok:
                    self.files[path] = bytearray()
            if ok:
                self.hn += 4
                self.handles[self.hn] = [path, mode]
                uc.mem_write(hp, struct.pack("<I", self.hn))
            ret = int(ok)
            uc.mem_write(self.FSO + 0x20, bytes([0 if ok else 4]))
        elif k == "write":
            h, buf, n = self.r("r1"), self.r("r2"), self.r("r3")
            assert h in self.handles and self.handles[h][1] == 0, "write auf Lese-Handle"
            p = self.handles[h][0]
            self.calls.append(("write", p, n))
            assert 0 < n <= 320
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
        """Huelle wie aus FUN_0230a324: r0 = Flag-Objekt, r1 = 0x108; Ende an 0x0270c3cc mit Original-Registern."""
        self.calls = []
        regs = dict(r0=0x40412340, r1=0x108, r2=0x22220002, r3=0x22220003, r12=0x2222000C)
        saved = {n: 0x11110000 + i for i, n in enumerate(("r4", "r5", "r6", "r7", "r8", "r9", "r10", "r11"))}
        for n, v in list(regs.items()) + list(saved.items()):
            self.w(n, v)
        self.top_sp = self.SP0
        self.w("sp", self.SP0)
        self.w("lr", self.HOOKRET)
        self.uc.emu_start(MB_ADDR, SET_FLG, count=500_000)
        assert self.r("pc") == SET_FLG and self.r("sp") == self.SP0 and self.r("lr") == self.HOOKRET, "Huelle: pc/sp/lr"
        for n, v in list(regs.items()) + list(saved.items()):
            assert self.r(n) == v, f"Huelle: {n} veraendert"
        return [c[0] for c in self.calls]

    def task(self, maxins=20_000_000):
        """Task-Einsprung wie 0x0270c1dc: r0 = Objekt, ruft vt[2]. Laeuft bis zum Parken (dly 60 s)."""
        self.calls = []
        self.dlys = []
        self._tick()
        obj = ANCHOR + 4
        self.top_sp = self.SP0
        self.w("r0", obj)
        self.w("sp", self.SP0)
        self.w("lr", 0x02FFFFF0)
        try:
            self.uc.emu_start(0x0270C1DC, 0x02FFFFF0, count=maxins)
        except Park:
            pass
        else:
            raise AssertionError(f"Task nicht geparkt, pc {self.r('pc'):#x}")
        assert not self.handles, "Handle offen"
        return self.st()

    def st(self):
        s = self.rd32(ANCHOR + 0x18)
        return chr(s & 0xFF) if s & 0xFF else "-", chr(s >> 8 & 0xFF) if s >> 8 & 0xFF else "-", \
            chr(s >> 16 & 0xFF) if s >> 16 & 0xFF else "-"


def fresh(img, **kw):
    b = Boot(img)
    for k, v in kw.items():
        setattr(b, k, v)
    return b


def booted(img, **kw):
    """Hook gelaufen (Task angelegt), dann Task-Umgebung einstellen."""
    b = Boot(img)
    assert b.hook() == ["cre", "sta"] and b.st()[0] == "T"
    for k, v in kw.items():
        setattr(b, k, v)
    return b


def selftest_hook(img):
    n = 0
    b = Boot(img)
    assert b.hook() == ["cre", "sta"], b.calls
    assert b.calls[0] == ("cre", ANCHOR + 4, PRIO, STACK) and b.calls[1] == ("sta", ANCHOR + 4), b.calls
    assert b.rd32(ANCHOR) == MAGIC and b.rd32(ANCHOR + 4) == img_sym["mb_vtab"] and b.rd32(ANCHOR + 8) == 7
    assert b.rd32(ANCHOR + 0x14) == 1500 and b.st() == ("T", "-", "-")
    n += 1
    b.now += 10                                                    # zweiter Aufruf im selben Lauf: nichts
    assert b.hook() == [], b.calls
    n += 1
    b.now = 900                                                    # Neustart ohne .data-Neuinit: Hook-Zeit > jetzt
    assert b.hook() == ["cre", "sta"], b.calls
    assert b.rd32(ANCHOR + 0x14) == 900
    n += 1
    for cre_ret, tid, sta, exp in ((-1, 0, 1, "C"), (0, 0, 1, "C"), (5, 0, 1, "C"), (5, 0xFFFFFFFE, 1, "C"),
                                   (5, 5, 0, "S")):
        b = fresh(img, cre_ret=cre_ret, cre_tid=tid, sta_ret=sta)
        names = b.hook()
        assert b.st()[0] == exp and names[:1] == ["cre"] and (("sta" in names) == (exp == "S")), (cre_ret, names)
        b.now += 50
        assert b.hook() == [], "nach Fehler kein zweiter Versuch"
        n += 2
    for used, err, exp in ((set(range(1, 114)), None, "T"), (set(range(1, 115)), None, "R"), (set(), None, "R"),
                           ({1, 2}, None, "R"), (set(), 0xFFD70000, "R"), (set(), 0, "R")):
        b = fresh(img, used=used, ref_err=err)
        names = b.hook()
        assert b.st()[0] == exp and b.refs == MAXTSK and (names == ["cre", "sta"]) == (exp == "T"), (len(used), err, names)
        fr = MAXTSK - (MAXTSK if err is not None and err != E_NOEXS else len(used))
        assert b.rd32(ANCHOR + 0x18) >> 24 == (fr if (MAXTSK - fr) >= 3 else 0), hex(b.rd32(ANCHOR + 0x18))
        b.now += 50
        assert b.hook() == [] and b.refs == MAXTSK, "Reserve: kein zweiter Versuch"
        n += 2
    b = fresh(img)
    b.fail.add("otm")                                              # otm scheitert, kein Magic: trotzdem anlegen
    assert b.hook() == ["cre", "sta"] and b.rd32(ANCHOR + 0x14) == 0
    assert b.hook() == [], "otm scheitert + Magic: nichts"
    n += 2
    return f"Hook: {n} Faelle (einmal je Lauf, Neustart ohne .data-Init, cre/sta-Fehler ohne Wiederholung, Task-ID-Reserve 16 bzw. ref-Fehler -> R, otm-Fehler), " \
           f"r0-r3/r12/r4-r11/sp/lr am Sprung nach 0x0270c3cc unveraendert"


LINE_RE = re.compile(rb"^(\d{8}) MOD 1\.98 BOOT hook (\d+) task (\d+) fs (\d+) mnt (\d+) polls (\d+) rdy (-?\d+) wr (-?\d+) "
                     rb"mk (-?\d+)/(\d+) (-?\d+)/(\d+) dir ([OR]) nr (\d+) st ([0-9A-F]{8}) frei (\d+)\r\n"
                     rb"P0 grd ([0-9A-F]{8}) app ([0-9A-F]{8}) fs ([0-9A-F]{8}) arr ([0-9A-F]{8}) drv ([0-9A-F]{8}) "
                     rb"idx (-?\d+)\r\n$")


def selftest_task(img):
    n = 0
    # 1. Normalfall: App nach 1 s, D: nach 3 s
    b = booted(img, app_at=2500, mnt_at=4500)
    st = b.task()
    assert st == ("T", "L", "O"), st
    assert list(b.files) == ["D:\\MODLOG\\MODL0001.TXT"], b.files
    m = LINE_RE.match(bytes(b.files["D:\\MODLOG\\MODL0001.TXT"]))
    assert m, bytes(b.files["D:\\MODLOG\\MODL0001.TXT"])
    g = [x.decode() for x in m.groups()]
    assert int(g[1]) == 1500 and int(g[2]) == 1500 and int(g[3]) >= 2500 and int(g[4]) >= 4500 and int(g[0]) >= int(g[4]) + SETTLE
    assert g[8:12] == ["1", "0", "0", "8"] and g[12] == "O" and g[13] == "1" and g[14] == "1E004C54" and g[15] == "30", g
    assert g[16] == "00000000" and g[18] == "00000000", g                           # erster Poll: App noch nicht fertig
    assert set(b.dlys) == {POLL, SETTLE, PARK} and b.dlys.count(SETTLE) == 1
    assert [c for c in b.calls if c[0] in ("mkdir",)] == [("mkdir", "D:\\MODLOG")] * 2
    assert not any(c[0] in ("ready", "wrok", "mkdir", "open") and b.now < 0 for c in b.calls)
    n += 1
    # 2. Dateien 1..3 vorhanden -> 4; Ordner schon da
    b = booted(img)
    b.dirs.add("D:\\MODLOG")
    for i in (1, 2, 3):
        b.files[f"D:\\MODLOG\\MODL{i:04d}.TXT"] = bytearray(b"alt")
    assert b.task() == ("T", "L", "O")
    assert b.files["D:\\MODLOG\\MODL0001.TXT"] == b"alt" and "D:\\MODLOG\\MODL0004.TXT" in b.files
    m = LINE_RE.match(bytes(b.files["D:\\MODLOG\\MODL0004.TXT"]))
    assert m and m.group(9, 10, 11, 12) == (b"0", b"8", b"0", b"8") and m.group(13) == b"O"
    n += 1
    # 3. mkdir nicht moeglich (Fehler 5) -> Wurzel D:\MODL0001.TXT
    b = booted(img, mk_unsupported=True)
    assert b.task() == ("T", "L", "O")
    assert list(b.files) == ["D:\\MODL0001.TXT"] and LINE_RE.match(bytes(b.files["D:\\MODL0001.TXT"])).group(13) == b"R"
    n += 1
    # 4. D: nie gemountet -> nach 20 s aufgeben, kein Datei-API ausser Index
    b = booted(img, mnt_at=None)
    assert b.task() == ("T", "G", "-")
    assert not b.files and {c[0] for c in b.calls} <= {"idx"}, b.calls
    assert WAIT - POLL <= (b.now - 1500) <= WAIT + POLL and b.dlys.count(POLL) in range(WAIT // POLL - 1, WAIT // POLL + 2)
    n += 1
    # 5. App-Singleton nie fertig -> kein einziger fs-Aufruf
    b = booted(img, app_at=10 ** 9)
    assert b.task() == ("T", "G", "-") and not b.calls
    n += 1
    # 6. Index ungueltig (-1 / 7) -> wie nicht gemountet
    for idx in (-1, 7):
        b = booted(img, idx=idx)
        assert b.task() == ("T", "G", "-") and not b.files
        n += 1
    # 7. Treibertabelle/Volume-Zeiger kaputt -> kein drv_idx, aufgeben
    for off, val in ((0x14, 0), (0x14, 0x40450101), (8, 0), (0, 0x02A62058)):
        b = booted(img)
        b._tick = (lambda bb, o, v: (lambda: (Boot._tick(bb), bb.wr32(bb.FSO + o, v))))(b, off, val)
        assert b.task() == ("T", "G", "-") and not b.calls, (off, b.calls)
        n += 1
    # 8. schreibgeschuetzt / Karte meldet "steckt nicht" -> P, kein mkdir/open
    for kw in (dict(wrok=False), dict(ready=False)):
        b = booted(img, **kw)
        assert b.task() == ("T", "P", "-") and not b.files and not [c for c in b.calls if c[0] in ("mkdir", "open")]
        n += 1
    # 8b. Treiber nach dem Nachlauf weg (Mount gescheitert / Karte gezogen) -> P, kein mkdir/open
    b = booted(img, mnt_at=1600, umnt_at=1800)
    b.now = 1500
    assert b.task() == ("T", "P", "-") and not [c for c in b.calls if c[0] in ("mkdir", "open", "ready", "wrok")]
    n += 1
    # 9. open/write/close scheitern
    for f, exp in ((("open", "D:\\MODLOG\\MODL0001.TXT"), "A"), (("write", "D:\\MODLOG\\MODL0001.TXT"), "B"),
                   (("close", "D:\\MODLOG\\MODL0001.TXT"), "C")):
        b = booted(img)
        b.fail.add(f)
        assert b.task() == ("T", "L", exp), (f, b.st())
        n += 1
    # 10. 100 Dateien vorhanden -> Suche erschoepft, nichts geschrieben
    b = booted(img)
    b.dirs.add("D:\\MODLOG")
    for i in range(1, 101):
        b.files[f"D:\\MODLOG\\MODL{i:04d}.TXT"] = bytearray(b"x")
    assert b.task() == ("T", "L", "S") and all(v == b"x" for v in b.files.values())
    n += 1
    # 11. otm scheitert in der Task -> sofort aufgeben (keine Endlosschleife)
    b = booted(img, mnt_at=None)
    b.fail.add("otm")
    assert b.task() == ("T", "G", "-")
    n += 1
    return f"Task: {n} Szenarien (Normalfall, Nummern, Ordner da/unmoeglich, kein Mount 20 s, App fehlt, Index/Tabelle " \
           f"kaputt, schreibgeschuetzt, open/write/close-Fehler, Suche erschoepft, otm-Fehler); nur D:, nie Modus 0 auf " \
           f"vorhandene Datei"


def selftest_stack(img):
    b = booted(img)
    b.task()
    d = dict(b.depth)
    h = Boot(img)
    h.hook()
    assert max(d.values()) <= 640, d
    assert max(h.depth.values()) <= 192, h.depth
    return "Stack: Task an Firmware-Aufrufen " + ", ".join(f"{k} {v}" for k, v in sorted(d.items())) + \
        f" B (Task-Stack {STACK:#x}); Hook bis cre/sta {max(h.depth.values())} B (Steuer-Task-Stack 0x2000)"


img_sym = {}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--entries", action="store_true")
    ap.add_argument("--check", action="store_true")
    a = ap.parse_args()
    mb, msym = build_mb()
    sn4, ssym = build_sn4()
    res = entries(mb, sn4)
    if a.entries:
        for k, (addr, orig, new, desc) in res.items():
            o = f'b"\\xff"*{len(orig)}' if orig == b"\xff" * len(orig) and len(orig) > 1 else \
                (f'bytes.fromhex("{orig.hex()}")' if len(orig) > 2 else repr(orig))
            nb = f'bytes.fromhex("{new.hex()}")' if len(new) > 2 else repr(new)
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
    img_sym.update(msym)
    img = image98(res)
    print(selftest_fw(res))
    print(selftest_audit(mb, msym, sn4, ssym))
    print(selftest_regress())
    print(selftest_sn4(sn4, ssym))
    print(selftest_hook(img))
    print(selftest_task(img))
    print(selftest_stack(img))
    print(f"MBOOT: {len(mb)} B @0x{MB_ADDR:08X} (Slot {MB_SLOT:#x}); FD3SN4: {len(sn4)} B @0x{HPF:08X}; Selbsttests 1.98 OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
