#!/usr/bin/env python3
"""
build_stage_sdlog.py — Stufe 1.62 (Rueckweg 1.63): Diagnose der Stufe 1.60 zusaetzlich als Textdatei auf die Karte.
Notiz: notes/stage_fd3.md Abschnitt 18.

  FD3S   C-Blob 0x02AE0000 (tools/fd3/fd3_sdlog.c, bindet fd3_glue.c mit den FD3CF-Schaltern ein; behalten wird nur
         was von fd3s_entry erreichbar ist): Menuezeile wie 1.60 + SD-Ansicht, beim Oeffnen von [Firmware-Info]
         einmal je neuem Datenstand C:\\FD3DIAG.TXT (sonst D:) schreiben, ueber das Datei-API der Firmware.
  HMENS  0x0245F710 `bl 0x0270b4bc` -> `bl FD3S` (statt HMEN -> FD3CF+0x1c). FD3CF bleibt bytegleich (tot: fd3_mline).

  PYTHONPATH=build/pytools:build/pylib python3 tools/cave/build_stage_sdlog.py [--quick|--entries|--check|--diff]
Image 62 = Stufe 60 mit HMENS statt HMEN + FD3S + Version 1.62; 13r63 = Stufe 13 mit Version 1.63 (tools/build_all.py).
Alle anderen Builder/Blobs werden nur importiert (bit-identisch).
"""
import argparse, random, struct, sys, tempfile, time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT / "tools/cave"))
import build_stage_fd3 as F                     # noqa: E402
import build_stage_eye2 as e2                   # noqa: E402
import build_stage14 as s14                     # noqa: E402

ROM_BASE, M32 = 0x02000000, 0xFFFFFFFF
FD3S_ADDR, FD3S_SLOT = 0x02AE0000, 0x4000      # nach dem Modell (Slot bis 0x02ADA000), gleiche 1-MiB-Section wie 0x02AA0000
HOOK, HOOK_ORIG = 0x0245F710, "69af0aeb"      # FUN_0245f62c: bl 0x0270b4bc (Text der Versionszeile setzen)
FW = dict(ready=0x026F0CEC, wrok=0x026F0D10, open=0x026EFF48, write=0x026F012C, close=0x026F000C, dly=0x0270BF34,
          otm=0x024C4768, set_text=0x0270B4BC)
FS_VT, APP_GRD, APP_OBJ, APP_VT = 0x02A62054, 0x4040AA4C, 0x4047C778, 0x02A6456C
LVCNT = F.LVCNT
LL, NV, NR = 40, 48, 15
NL = 2 + NV + NR + 1
GAP_MS, LVWAIT_MS = 2000, 300
FS_DEPTH_FW = 152                               # FUN_025d671c (gleiche Aufrufstelle in FUN_0245f62c): Rahmen 152 B
BLK_SIZE_F = F.BLK_SIZE_F
S_OFF = 0x3f0                                   # Block +0x3f0..+0x3ff (fres0): sd_ms, sd_pc, w2, w3
LOCKED = [(0x02AA2000, 0x02AA4000, "Stufe 15 (andere Sitzung)"), (0x02AA4000, 0x02AA8000, "B&W (andere Sitzung)")]
VERSIONS = {62: "fd3 1.60 + Diagnose als Datei C:\\\\FD3DIAG.TXT (FD3S/HMENS)", 63: "Rollback 13r nach Stufe 1.62"}
DESC_FD3S = ("C-Blob fd3 1.62 Datei-Diagnose (zig, tools/fd3/fd3_sdlog.c = fd3_glue.c mit FD3CF-Schaltern + SD-Teil): "
             "Menuezeile wie 1.60 + SD-Ansicht; beim Oeffnen von Firmware-Info einmal je neuem Datenstand C:\\\\FD3DIAG.TXT "
             "(sonst D:) ueber das Datei-API der Firmware (0x026EFF48/0x026F012C/0x026F000C), Einsprung 0x02AE0000; nur mit FD3CF")
DESC_HMENS = ("FUN_0245f62c (Menue Firmware-Info): bl 0x0270b4bc -> bl FD3S 0x02AE0000 (Datei-Diagnose + Menuezeile); "
              "ersetzt HMEN (fd3_mline in FD3CF bleibt, tot)")


# ---------------------------------------------------------------------------
# Bau
# ---------------------------------------------------------------------------
def defines():
    return F.c_defines(0, diag=1, hiram=1, fast=1) + [f"-DFD3S_GAP_MS={GAP_MS}u", f"-DFD3S_LVWAIT_MS={LVWAIT_MS}"]


def build_blob():
    v = e2.zig("version", capture=True).stdout.strip()
    assert v == F.ZIG_VERSION, f"zig {v} != {F.ZIG_VERSION}"
    td = Path(tempfile.mkdtemp())
    elf = td / "fd3s.elf"
    e2.zig("cc", *F.CFLAGS, *defines(), "-I", str(F.FD3_DIR), str(F.FD3_DIR / "fd3_sdlog.c"), "-o", str(elf),
           "-T", str(F.FD3_DIR / "fd3s.ld"), "-Wl,--gc-sections", "-Wl,--entry=fd3s_entry", capture=True)
    d = elf.read_bytes()
    alloc, syms = e2.elf_symbols(d)
    assert [a[0] for a in alloc] == [".text"], alloc
    assert alloc[0][1] == FD3S_ADDR, alloc
    shoff, = struct.unpack_from("<I", d, 0x20)
    shentsize, shnum, shstrndx = struct.unpack_from("<HHH", d, 0x2E)
    secs = [struct.unpack_from("<IIIIIIIIII", d, shoff + i * shentsize) for i in range(shnum)]
    t = [s for s in secs if s[2] & 2 and s[3] == FD3S_ADDR][0]
    code = d[t[4]:t[4] + t[5]]
    sym = {n: v for n, v, *_ in syms}
    assert sym["fd3s_entry"] == FD3S_ADDR and len(code) <= FD3S_SLOT
    return code, sym


def audit(code, sym):
    """Lueckenlos disassemblierbar bis Code-Ende, keine verbotenen Befehle, externe Ziele nur die Allowlist."""
    from capstone import Cs, CS_ARCH_ARM, CS_MODE_ARM
    md = Cs(CS_ARCH_ARM, CS_MODE_ARM)
    cend = sym["__fd3s_code_end"]
    n, ext, maxsub, a = 0, set(), 0, FD3S_ADDR
    for i in md.disasm(code[:cend - FD3S_ADDR], FD3S_ADDR):
        a = i.address + i.size
        n += 1
        m, op = i.mnemonic, i.op_str
        assert not (m in ("udiv", "sdiv", "svc", "mrc", "mcr", "ldrex", "strex", "msr", "mrs", "cps", "tbb", "tbh")
                    or m.startswith("v")), f"verboten {i.address:#x} {m}"
        assert not m.startswith("blx") and not (m.startswith("bx") and op != "lr"), f"indirekt {i.address:#x} {m} {op}"
        assert not (m.startswith(("ldr", "mov", "add", "sub", "pop", "ldm")) and op.startswith("pc")), f"pc-Ziel {i.address:#x}"
        if m.startswith("pop") or m.startswith("ldm"):
            assert "pc" not in op or m in ("pop",) , f"{i.address:#x} {m} {op}"
        if m in ("b", "bl") or (m.startswith("b") and len(m) <= 3 and op.startswith("#")):
            tgt = int(op[1:], 16)
            if not FD3S_ADDR <= tgt < cend:
                ext.add(tgt)
        if m == "sub" and op.startswith("sp, sp, #"):
            maxsub = max(maxsub, int(op.split("#")[1], 0))
    assert a == cend, f"Disassembly bricht ab bei {a:#x} (Ende {cend:#x})"
    assert ext <= set(FW.values()), f"unerwartete externe Ziele {[hex(x) for x in ext - set(FW.values())]}"
    assert ext == set(FW.values()), f"nicht alle Firmware-Routinen benutzt? {[hex(x) for x in ext]}"
    return dict(insn=n, code_bytes=cend - FD3S_ADDR, maxsub=maxsub, ext=sorted(ext))


def bl(at, tgt):
    return struct.pack("<I", 0xEB000000 | (((tgt - at - 8) >> 2) & 0xFFFFFF))


def fw_facts(img):
    """Firmware-Fakten, auf die FD3S baut (Opcode-genau am Original-Image)."""
    w = lambda a: struct.unpack_from("<I", img, a - ROM_BASE)[0]
    rb = lambda a, n: img[a - ROM_BASE:a - ROM_BASE + n]
    assert rb(HOOK, 4).hex() == HOOK_ORIG and bl(HOOK, FW["set_text"]) == rb(HOOK, 4)
    assert w(0x0245F694) == struct.unpack("<I", bl(0x0245F694, 0x025D671C))[0], "Praezedenz: FUN_0245f62c ruft FUN_025d671c"
    # Dateisystem-Objekt: Ctor 0x026efe24 laedt vtable FS_VT; Slots open/close/write
    assert w(0x026EFE34 + 8 + 0xDF4) == FS_VT
    assert (w(FS_VT + 0x14), w(FS_VT + 0x18), w(FS_VT + 0x20)) == (FW["open"], FW["close"], FW["write"])
    # App-Singleton FUN_02513e08: Guard/Objekt, vtable, +0x10 = Dateisystem (0x02513f24), Getter 0x027dbb94
    assert w(0x02513E08 + 8 + 0x330) == APP_GRD and w(0x02513E48 + 8 + 0x2F4) == APP_OBJ
    assert w(0x02513DD8 + 8 + 0x35C) == APP_VT and w(APP_VT + 8) == 0x02513E50
    assert w(0x02513F24) == 0xE5840010 and w(0x027DBB94) == 0xE5900010 and w(0x027DBB98) == 0xE12FFF1E
    # bereit / schreibbar: Treiber-vtable +0x24 (!= 0 -> 1) / +0x28 (== 0 -> 1); Laufwerk ueber 0x02736b78 (1. Zeichen)
    assert w(0x026F0CF4) == struct.unpack("<I", bl(0x026F0CF4, 0x02736B78))[0] and w(0x026F0CFC) == 0xE5911024
    assert w(0x026F0D08) == 0x13A00001
    assert w(0x026F0D18) == struct.unpack("<I", bl(0x026F0D18, 0x02736B78))[0] and w(0x026F0D20) == 0xE5911028
    assert w(0x026F0D2C) == 0x03A00001 and w(0x026F0D30) == 0x13A00000
    # open-Modus 0 -> 0x102 (O_CREAT|O_RDWR, kein O_TRUNC 0x200) im FAT-Treiber 0x02572dc8
    assert w(0x02572DD0) == 0x03000102
    # close(h == 0) -> 0 ohne Treiberaufruf
    assert w(0x026F0010) == 0xE1B06001 and w(0x026F001C) == 0x0A000019
    # tk_dly_tsk-Wrapper; LV-Schleifenzaehler ++ (0x4041db28+0x44)
    assert w(0x0270BF38) == struct.unpack("<I", bl(0x0270BF38, 0x027DB350))[0]
    assert w(0x026739C8) == 0xE5801044 and w(0x026739C4) == 0xE2811001 and w(0x026739C0) == 0xE5901044
    assert w(0x026739BC + 8 - 0xDCC) == 0x4041DB28
    assert rb(0x02000164, 4) == b"1.12"
    for a in range(FD3S_ADDR, FD3S_ADDR + FD3S_SLOT, 4):
        assert w(a) == M32, f"Cave {a:#x} nicht 0xFF"
    for lo, hi, d in LOCKED + [(b0, b1, d) for b0, b1, d in F.BUSY]:
        assert FD3S_ADDR + FD3S_SLOT <= lo or FD3S_ADDR >= hi, f"Kollision mit {d}"
    assert F.FD3M_ADDR + F.SLOTS[F.FD3M_ADDR] <= FD3S_ADDR


def build():
    img = (ROOT / "build/fwdc230b_dec.bin").read_bytes()
    fw_facts(img)
    code, sym = build_blob()
    info = audit(code, sym)
    res = {"FD3S": (FD3S_ADDR, code, DESC_FD3S),
           "HMENS": (HOOK, bl(HOOK, FD3S_ADDR), DESC_HMENS, bytes.fromhex(HOOK_ORIG))}
    return res, info, sym


def version_entries():
    out = {}
    for n, d in VERSIONS.items():
        out[f"VN{n}A"] = (0x0200011C, b"\x0c", bytes([n]), f"Binaeres Versionsfeld KopieA: 1.{n} ({d})")
        out[f"VN{n}B"] = (0x0202001C, b"\x0c", bytes([n]), f"Binaeres Versionsfeld KopieB: 1.{n}")
        out[f"V{n}A"] = (0x02000166, b"12", str(n).encode(), f"ASCII KopieA: Menue 'Ver:1.{n}'")
        out[f"V{n}B"] = (0x02020066, b"12", str(n).encode(), f"ASCII KopieB: 1.{n}")
    return out


# ---------------------------------------------------------------------------
# Referenz (unabhaengig von fd3_sdlog.c in Python)
# ---------------------------------------------------------------------------
def ptr_ok(p, span):
    return p % 4 == 0 and 0x40000000 <= p < 0xC0000000 and span <= 0xC0000000 - p


def ref_lvs(m):
    if not m.r32(s14.MGR_GUARD) & 1:
        return "W", 0
    lvs = m.r32(s14.MGR_LVS)
    if lvs == 0 or not ptr_ok(lvs, 0xE000):
        return "X", 0
    if m.r32(lvs) != s14.LVS_VT:
        return "J", 0
    return "K", lvs


def ref_blk(m, lvs):
    p, c = m.r32(lvs + F.OFF_PTR), m.r32(lvs + F.OFF_PCHK)
    if (c == p ^ F.PTR_MAGIC and ptr_ok(p, BLK_SIZE_F) and m.find(p, 12)[0] is not None and m.r32(p) == F.BLK_MAGIC
            and m.r32(p + 4) == p and m.r32(p + 8) == BLK_SIZE_F):
        return p
    return 0


def ref_d12(m, p):
    d1, d2, d3 = m.r32(p + 0x14), m.r32(p + 0x18), m.r32(p + 0x1c)
    ok = m.r32(p + 0x10) == d1 ^ d2 ^ d3 ^ F.DIAG_MAGIC
    return (d1, d2, ok) if ok else (ord("N") << 16, 0, ok)


def ref_file(m, p, lvs, n, now, ver):
    d1, d2, ok = ref_d12(m, p)
    views = F.ref_dg_views(m, p, lvs, d1, d2)
    assert len(views) <= NV
    pad = lambda s: s.ljust(LL - 2)[:LL - 2] + b"\r\n"
    lines = [pad(b"FD3DIAG " + ver + b" N:%04d T:%010d" % (min(n, 9999), now)),
             pad(b"VIEWS:%02d PCNT:%010d" % (min(len(views), 99), m.r32(p + F.B_PCNT)) + (b" DG:OK" if ok else b" DG:BAD"))]
    for k in range(NV):
        lines.append(pad(b"V%02d " % (k + 1) + (views[k] if k < len(views) else b"-------")))
    for r in range(NR):
        off = 0x10 + 16 * r if r < 3 else 0x370 + 16 * (r - 3)
        lines.append(pad(b"R%03X " % off + bytes(m.rd(p + off + j, 1) for j in range(16)).hex().upper().encode()))
    lines.append(pad(b"END"))
    return b"".join(lines)


def ref_sdviews(m, p):
    w2, w3 = m.r32(p + S_OFF + 8), m.r32(p + S_OFF + 12)
    n, st, er = w2 & 0xFFFF, (w2 >> 16) & 0xFF, w2 >> 24
    if not n:
        v0 = b"SD.----"
    elif st == ord("O"):
        v0 = (b"SD2OK" if w3 & 0xFF == ord("D") else b"SD.OK") + b"%02d" % (n % 100)
    else:
        v0 = b"SD.ERR" + (bytes([st]) if 0x41 <= st <= 0x5A else b"N")
    if st in b"ABC":
        return [v0, b"SDERR%02X" % er]
    return [v0]


class FSModel:
    """Testmodell Datei-API + Umgebung (Firmware-Semantik laut notes/stage_fd3.md 18.2)."""
    def __init__(self, rnd, files=None):
        r = rnd.random
        self.lv = r() < 0.1
        self.app = r() > 0.04
        self.app_vt = r() > 0.03
        self.fs_kind = rnd.choice(["ok"] * 30 + ["null", "unal", "vt", "high"])
        self.drv = {"C": (r() > 0.12, r() > 0.1), "D": (r() > 0.5, r() > 0.1)}
        self.open_fail = r() < 0.07
        self.write_fail = rnd.randrange(NL) if r() < 0.07 else None
        self.close_fail = r() < 0.05
        self.err = rnd.choice((0x00, 0x13, 0x32, 0x1C, 0xFF))
        self.otm_fail = r() < 0.03
        self.files = files if files is not None else {}
        self.log = []

    def path(self):
        for d in "CD":
            ready, wr = self.drv[d]
            if ready and wr:
                return d
        return None

    def expect_status(self):
        if self.lv:
            return "L", 0
        if not (self.app and self.app_vt) or self.fs_kind != "ok":
            return "F", 0
        st = "M"
        for d in "CD":
            ready, wr = self.drv[d]
            if ready:
                if wr:
                    return d, 0
                st = "P"
        return st, 0


def run_ref(m, txt, now, fsm, ver):
    """Ein Aufruf (Hook) in der Referenz: (versucht?, Status, erwartete Datei, Zeile). Aendert m (Block-Zustand)."""
    line = bytes(c for c in txt[:12].split(b"\0")[0])[:12] + b" "
    st, lvs = ref_lvs(m)
    line += st.encode()
    attempted, status, data, path = False, None, None, None
    p = ref_blk(m, lvs) if lvs else 0
    if p and not fsm.otm_fail:
        w2 = m.r32(p + S_OFF + 8)
        n = w2 & 0xFFFF
        pc = m.r32(p + F.B_PCNT)
        skip = (n and m.r32(p + S_OFF + 4) == pc and (w2 >> 16) & 0xFF == ord("O")) or \
               (n and (now - m.r32(p + S_OFF)) & M32 < GAP_MS)
        if not skip:
            attempted = True
            n = min(n + 1, 0xFFFF) if n < 0xFFFF else n
            m.wr(p + S_OFF, 4, now)
            m.wr(p + S_OFF + 8, 4, n | ord("S") << 16)    # 'S' = Versuch laeuft (steht auch in der Rohzeile R3F0)
            if fsm.lv:                                   # Emulator: LV-Zaehler laeuft waehrend der Wartezeit weiter
                m.wr(LVCNT, 4, m.r32(LVCNT) + 3)
            exp, _ = fsm.expect_status()
            drv, err = 0, 0
            if exp in "CD":
                drv = ord(exp)
                path = f"{exp}:\\FD3DIAG.TXT"
                if fsm.open_fail:
                    status, err = "A", fsm.err
                else:
                    data = ref_file(m, p, lvs, n, now, ver)
                    status = "O"
                    if fsm.write_fail is not None:
                        status = "B"
                        data = data[:fsm.write_fail * LL]
                    if fsm.close_fail and status == "O":
                        status = "C"
                    err = fsm.err if status != "O" else 0
            else:
                status = exp
            if status == "O":
                m.wr(p + S_OFF + 4, 4, pc)
                ok = min((m.r32(p + S_OFF + 12) >> 16) + 1, 0xFFFF)
                m.wr(p + S_OFF + 12, 4, drv | ok << 16)
            elif drv:
                m.wr(p + S_OFF + 12, 4, drv | (m.r32(p + S_OFF + 12) & 0xFFFF0000))
            m.wr(p + S_OFF + 8, 4, n | ord(status) << 16 | (err & 0xFF) << 24)
    if st == "K":
        if not p:
            line += b"NO.MEM."
        else:
            d1, d2, _ = ref_d12(m, p)
            dg = F.ref_dg_views(m, p, lvs, d1, d2)
            sd = ref_sdviews(m, p)
            if attempted:
                line += sd[0]
            else:
                v = m.r32(p + F.B_VIEW)
                allv = dg + sd
                if v >= len(allv):
                    v = 0
                line += allv[v]
                m.wr(p + F.B_VIEW, 4, 0 if v + 1 >= len(allv) else v + 1)
    return attempted, status, data, path, line


# ---------------------------------------------------------------------------
# Emulator (unicorn): Image 1.60 + FD3S + HMENS, Firmware-Routinen als Python-Stubs
# ---------------------------------------------------------------------------
SP0 = e2.STK_SP - 0x100
WID = 0x40490000
FS_OBJ = 0x40580000
H_BASE = 0x40590000


class SEmu:
    def __init__(self, code, blk_maps):
        from unicorn import Uc, UC_ARCH_ARM, UC_MODE_ARM, UC_PROT_READ, UC_PROT_EXEC, UC_PROT_ALL
        base = ROOT / "build/fwdc230b_dec_s60.bin"
        assert base.exists(), "build/fwdc230b_dec_s60.bin fehlt (python3 tools/build_all.py --only 60)"
        rom = bytearray(base.read_bytes()[:0x1000000])
        put = lambda a, b: rom.__setitem__(slice(a - ROM_BASE, a - ROM_BASE + len(b)), b)
        assert rom[HOOK - ROM_BASE:HOOK - ROM_BASE + 4] == bl(HOOK, F.FD3C_ADDR + 0x1C), "Basis 60: HMEN"
        put(FD3S_ADDR, code)
        put(HOOK, bl(HOOK, FD3S_ADDR))
        for a in FW.values():
            put(a, bytes.fromhex("1eff2fe1"))
        self.uc = uc = Uc(UC_ARCH_ARM, UC_MODE_ARM)
        uc.mem_map(ROM_BASE, 0x1000000, UC_PROT_READ | UC_PROT_EXEC)
        uc.mem_write(ROM_BASE, bytes(rom))
        uc.mem_map(0x40000000, 0x00600000, UC_PROT_ALL)
        uc.mem_map(e2.STK_LO, 0x110000, UC_PROT_ALL)
        for b0, sz in blk_maps:
            uc.mem_map(b0, sz, UC_PROT_ALL)


def cstr(uc, a, n=64):
    b = bytes(uc.mem_read(a, n))
    return b.split(b"\0")[0]


def run_emu(se, m, txt, now, fsm, regs_seed):
    """Ein Hook-Aufruf im Emulator. Rueckgabe dict mit Zeile, Dateien, Schreibzugriffen, Tiefen, Log."""
    from unicorn import UC_HOOK_CODE, UC_HOOK_MEM_WRITE
    from unicorn.arm_const import UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3, UC_ARM_REG_SP, UC_ARM_REG_PC
    uc = se.uc
    rnd = random.Random(regs_seed)
    # Speicher: Referenzbild laden, Umgebung (App, fs-Objekt) setzen
    for base, d in m.reg.items():
        uc.mem_write(base, bytes(d))
    uc.mem_write(APP_GRD, struct.pack("<I", 1 if fsm.app else 0))
    uc.mem_write(APP_OBJ, struct.pack("<I", APP_VT if fsm.app_vt else 0x02A64568))
    fsp = {"ok": FS_OBJ, "null": 0, "unal": FS_OBJ + 2, "vt": FS_OBJ, "high": 0xC0000000 - 0x10}[fsm.fs_kind]
    uc.mem_write(APP_OBJ + 0x10, struct.pack("<I", fsp))
    uc.mem_write(FS_OBJ, struct.pack("<I", FS_VT if fsm.fs_kind != "vt" else FS_VT + 4) + bytes(0x20))
    uc.mem_write(SP0 + 0xC, txt + b"\0" * 4)
    out = dict(text=[], log=[], fsdepth=[], writes=[], handles={})
    st = dict(h=None, pos=0, nwrite=0, path=None, dly=0)

    def ret(v):
        uc.reg_write(UC_ARM_REG_R0, v & M32)

    def on_code(u, a, size, _):
        r = [u.reg_read(UC_ARM_REG_R0 + k) for k in range(4)]
        sp = u.reg_read(UC_ARM_REG_SP)
        if a == FW["otm"]:
            out["log"].append("otm")
            if fsm.otm_fail:
                ret(0xFFFFFFFF)
            else:
                u.mem_write(r[0], struct.pack("<II", 0, now))
                ret(0)
        elif a == FW["dly"]:
            out["log"].append(("dly", r[0]))
            st["dly"] += 1
            if fsm.lv:
                c = struct.unpack("<I", bytes(u.mem_read(LVCNT, 4)))[0]
                u.mem_write(LVCNT, struct.pack("<I", (c + 3) & M32))
            ret(1)
        elif a in (FW["ready"], FW["wrok"]):
            assert r[0] == FS_OBJ, f"fs {r[0]:#x}"
            dv = cstr(u, r[1])
            assert dv in (b"C:", b"D:"), dv
            out["log"].append(("ready" if a == FW["ready"] else "wrok", dv))
            out["fsdepth"].append(SP0 - sp)
            ready, wr = fsm.drv[dv[:1].decode()]
            ret(int(ready if a == FW["ready"] else wr))
        elif a == FW["open"]:
            assert r[0] == FS_OBJ and r[2] == 0 and st["h"] is None
            assert SP0 - 0x200 <= r[3] < SP0, f"&h {r[3]:#x}"
            path = cstr(u, r[1]).decode()
            out["log"].append(("open", path))
            out["fsdepth"].append(SP0 - sp)
            if fsm.open_fail:
                u.mem_write(FS_OBJ + 0x20, bytes([fsm.err]))
                ret(0)
            else:
                h = H_BASE + 8 * len(out["handles"])
                out["handles"][h] = path
                u.mem_write(r[3], struct.pack("<I", h))
                st.update(h=h, pos=0, path=path)
                f = fsm.files.setdefault(path, bytearray())            # O_CREAT, kein O_TRUNC
                u.mem_write(FS_OBJ + 0x20, b"\0")
                ret(1)
        elif a == FW["write"]:
            assert r[0] == FS_OBJ and r[1] == st["h"] and r[3] == LL, (hex(r[1]), r[3])
            assert SP0 - 0x200 <= r[2] and r[2] + LL <= sp + 0x200 and r[2] + LL <= SP0, f"Puffer {r[2]:#x} sp {sp:#x}"
            out["fsdepth"].append(SP0 - sp)
            data = bytes(u.mem_read(r[2], LL))
            if fsm.write_fail is not None and st["nwrite"] == fsm.write_fail:
                u.mem_write(FS_OBJ + 0x20, bytes([fsm.err]))
                ret(0)
            else:
                f = fsm.files[st["path"]]
                p0 = st["pos"]
                if len(f) < p0 + LL:
                    f.extend(b"\0" * (p0 + LL - len(f)))
                f[p0:p0 + LL] = data
                st["pos"] += LL
                ret(1)
            st["nwrite"] += 1
        elif a == FW["close"]:
            assert r[0] == FS_OBJ
            out["log"].append(("close", r[1]))
            out["fsdepth"].append(SP0 - sp)
            if r[1] == 0:
                ret(0)                                   # 0x026f000c: h == 0 -> 0
            else:
                assert r[1] == st["h"], "close mit fremdem Handle"
                st["h"] = None
                if fsm.close_fail:
                    u.mem_write(FS_OBJ + 0x20, bytes([fsm.err]))
                ret(0 if fsm.close_fail else 1)
        elif a == FW["set_text"]:
            out["text"].append((r[0], bytes(u.mem_read(r[1], 40)), sp))
    regs = [rnd.getrandbits(32) for _ in range(13)]
    regs[0], regs[1] = WID, SP0 + 0xC
    for k, v in enumerate(regs):
        uc.reg_write(UC_ARM_REG_R0 + k, v)
    uc.reg_write(UC_ARM_REG_SP, SP0)
    hs = [uc.hook_add(UC_HOOK_CODE, on_code, begin=a, end=a) for a in FW.values()]
    hs.append(uc.hook_add(UC_HOOK_MEM_WRITE, lambda u, acc, a, n, v, d: out["writes"].append((a, n))))
    cnt = [0]
    hs.append(uc.hook_add(UC_HOOK_CODE, lambda u, a, s, d: cnt.__setitem__(0, cnt[0] + 1), begin=FD3S_ADDR,
                          end=FD3S_ADDR + FD3S_SLOT))
    uc.ctl_remove_cache(ROM_BASE, ROM_BASE + 0x1000000)
    uc.emu_start(HOOK, HOOK + 4, count=20_000_000)
    for h in hs:
        uc.hook_del(h)
    assert uc.reg_read(UC_ARM_REG_PC) == HOOK + 4 and uc.reg_read(UC_ARM_REG_SP) == SP0, "Ruecksprung/sp"
    assert [uc.reg_read(UC_ARM_REG_R0 + k) for k in range(4, 12)] == regs[4:12], "r4-r11"
    assert st["h"] is None, "Datei nicht geschlossen"
    out["insn"] = cnt[0]
    out["dly"] = st["dly"]
    for base, d in m.reg.items():
        d[:] = bytes(uc.mem_read(base, len(d)))
    return out


def make_case(rnd, blk, lvs_ok=True):
    m = e2.Mem()
    L = F.L_LVS
    m.add(L, 0xE000)
    m.add(s14.MGR_GUARD & ~0xFF, 0x100)
    m.add(s14.MGR_LVS & ~0xFF, 0x100)
    m.add(LVCNT & ~0xFF, 0x100)
    m.add(blk, BLK_SIZE_F)
    mode = rnd.random()
    m.wr(s14.MGR_GUARD, 4, 0 if (mode < 0.03 or not lvs_ok) else rnd.choice((1, 3)))
    m.wr(s14.MGR_LVS, 4, 0 if 0.03 <= mode < 0.06 else (L if mode >= 0.08 else 0x40100002))
    m.wr(L, 4, s14.LVS_VT if mode >= 0.1 or mode < 0.08 else 0x02A5EAE0)
    m.wr(LVCNT, 4, rnd.getrandbits(32))
    if rnd.random() > 0.06:
        m.wr(L + F.OFF_PTR, 4, blk); m.wr(L + F.OFF_PCHK, 4, blk ^ F.PTR_MAGIC)
        for o, v in ((0, F.BLK_MAGIC), (4, blk), (8, BLK_SIZE_F), (12, 0x4C)):
            m.wr(blk + o, 4, v)
        d1 = rnd.randrange(100) | rnd.randrange(100) << 8 | ord(rnd.choice("ACFSLBQGKRT")) << 16 | rnd.randrange(256) << 24
        d2, d3 = rnd.getrandbits(32), rnd.getrandbits(8)
        m.wr(blk + F.B_D1, 4, d1); m.wr(blk + F.B_D2, 4, d2); m.wr(blk + F.B_D3, 4, d3)
        m.wr(blk + F.B_DCHK, 4, d1 ^ d2 ^ d3 ^ F.DIAG_MAGIC if rnd.random() > 0.1 else 5)
        F.fill_diag(m, blk, L, rnd)
        m.wr(blk + F.B_PCNT, 4, rnd.choice((1, 7, 64, 9999, rnd.getrandbits(32))))
        for o in range(0x20, 0x3a0, 4):
            if o not in (F.B_PCNT, F.B_VIEW) and rnd.random() < 0.3:
                m.wr(blk + o, 4, rnd.getrandbits(32))
        m.wr(blk + F.B_VIEW, 4, rnd.choice((0, 1, 5, 40, 44, 46, rnd.getrandbits(32))))
        # SD-Zustand: frisch / nach Erfolg / nach Fehler / Muell
        k = rnd.random()
        if k < 0.4:
            pass
        elif k < 0.7:
            m.wr(blk + S_OFF + 8, 4, rnd.randrange(1, 70000) & 0xFFFF | ord(rnd.choice("OOLMPABCF")) << 16 |
                 rnd.getrandbits(8) << 24)
            m.wr(blk + S_OFF + 4, 4, m.r32(blk + F.B_PCNT) if rnd.random() < 0.5 else rnd.getrandbits(32))
            m.wr(blk + S_OFF + 12, 4, ord(rnd.choice("CD")) | rnd.getrandbits(16) << 16)
        else:
            for o in range(0, 16, 4):
                m.wr(blk + S_OFF + o, 4, rnd.getrandbits(32))
    return m


def check_writes(out, blk, allowed_extra=()):
    depth = 0
    for a, n in out["writes"]:
        if SP0 - 0x400 <= a < SP0:
            depth = max(depth, SP0 - a)
            continue
        ok = (a == blk + F.B_VIEW and n == 4) or (blk + S_OFF <= a and a + n <= blk + S_OFF + 16) or \
             any(lo <= a < hi for lo, hi in allowed_extra)
        assert ok, f"FD3S schreibt {a:#x} ({n})"
    return depth


def one_call(se, m, blk, txt, now, fsm, seed, ver):
    m_ref = F.copy_mem(m)
    files_ref = {k: bytearray(v) for k, v in fsm.files.items()}
    att, status, data, path, line = run_ref(m_ref, txt, now, fsm, ver)
    out = run_emu(se, m, txt, now, fsm, seed)
    assert len(out["text"]) == 1 and out["text"][0][0] == WID and out["text"][0][2] % 8 == 0, out["text"]
    got = out["text"][0][1].split(b"\0")[0]
    assert b"\0" in out["text"][0][1][:24], "NUL fehlt"
    assert got == line, (got, line)
    assert set(got[got.index(b" "):]) <= s14.ALLOWED_CHARS, got
    for base, d in m.reg.items():
        assert bytes(d) == bytes(m_ref.reg[base]), f"Speicher {base:#x} != Referenz"
    opened = [x for x in out["log"] if isinstance(x, tuple) and x[0] == "open"]
    if att and status in ("O", "B", "C", "A"):
        assert len(opened) == 1 and opened[0][1] == path, (opened, path)
        if status != "A":
            pre = files_ref.get(path, bytearray())
            exp = bytearray(pre)
            if len(exp) < len(data):
                exp.extend(b"\0" * (len(data) - len(exp)))
            exp[:len(data)] = data
            if bytes(fsm.files[path]) != bytes(exp):
                g, e = bytes(fsm.files[path]), bytes(exp)
                k = next(i for i in range(min(len(g), len(e))) if g[i] != e[i]) if g[:len(e)] != e[:len(g)] else min(len(g), len(e))
                raise AssertionError(f"Dateiinhalt != Referenz bei {k}: {g[k - k % LL:k - k % LL + LL]!r} / {e[k - k % LL:k - k % LL + LL]!r} (Laengen {len(g)}/{len(e)})")
            if status in ("O", "C"):
                assert len(data) == NL * LL and (len(pre) > NL * LL or len(fsm.files[path]) == NL * LL)
    else:
        assert not opened and fsm.files == files_ref, "Datei ohne Versuch geschrieben"
    if att:
        assert out["dly"] == 1, "LV-Pruefung genau einmal je Versuch"
    else:
        assert out["dly"] == 0
    return att, status, out, data


def selftest(code, n_rand, seed=1620):
    rnd = random.Random(seed)
    ver = b"1.62"
    res = []
    stat, depths, fsd, insn = {}, [], [], []
    sample = None
    for lay, blk, maps in (("LOW", 0x40540000, []), ("HE", 0xC0000000 - BLK_SIZE_F, [(0xBFFF0000, 0x10000)])):
        with F.layout(lay, True), F.fastcfg():
            se = SEmu(code, maps)
            se.uc.mem_write(0x02000164, ver)
            # (1) Zufallsfaelle (je ein Aufruf)
            for i in range(n_rand):
                m = make_case(rnd, blk)
                fsm = FSModel(rnd, files={} if rnd.random() < 0.5 else {
                    "C:\\FD3DIAG.TXT": bytearray(rnd.getrandbits(8) for _ in range(rnd.choice((0, 10, 2639, 2640, 2641, 5000)))),
                    "D:\\FD3DIAG.TXT": bytearray(b"x" * rnd.choice((0, 100, 3000)))})
                txt = rnd.choice((b"Ver:1.62\0", b"\0", b"Ver:1.62xxxxxxxxxx", b"V\0"))
                now = rnd.choice((0, 1999, 2000, 123456, 0xFFFFFF00, rnd.getrandbits(32)))
                att, status, out, data = one_call(se, m, blk, txt, now, fsm, seed + i, ver)
                key = status if att else "-"
                stat[key] = stat.get(key, 0) + 1
                depths.append(check_writes(out, blk))
                fsd += out["fsdepth"]
                insn.append(out["insn"])
                if att and status == "O" and sample is None and m.r32(blk + F.B_PCNT) < 10000:
                    sample = data
            # (2) Folgen: einmal je Oeffnen / neuer Datenstand / Wiederholung nach Fehler
            seq_ok = 0
            for j in range(max(20, n_rand // 20)):
                m = make_case(random.Random(seed * 7 + j), blk)
                L = F.L_LVS
                m.wr(s14.MGR_GUARD, 4, 1); m.wr(s14.MGR_LVS, 4, L); m.wr(L, 4, s14.LVS_VT)
                m.wr(L + F.OFF_PTR, 4, blk); m.wr(L + F.OFF_PCHK, 4, blk ^ F.PTR_MAGIC)
                for o, v in ((0, F.BLK_MAGIC), (4, blk), (8, BLK_SIZE_F)):
                    m.wr(blk + o, 4, v)
                for o in range(0, 16, 4):
                    m.wr(blk + S_OFF + o, 4, 0)
                fsm = FSModel(random.Random(j))
                fsm.lv = fsm.otm_fail = fsm.open_fail = fsm.close_fail = False
                fsm.write_fail = None
                fsm.app = fsm.app_vt = True
                fsm.fs_kind = "ok"
                fsm.drv = {"C": (True, True), "D": (False, False)}
                t0 = 1000 + j
                seq = []
                steps = ((0, 0, None, "O"),      # neu -> schreiben
                         (30, 0, None, "-"),     # Redraw/zweiter Aufruf: nichts Neues
                         (5000, 0, None, "-"),   # erneut oeffnen ohne neue FD-Laeufe
                         (5100, 1, None, "O"),   # neuer Datenstand
                         (6000, 1, None, "-"),   # neu, aber < 2 s seit dem letzten Versuch
                         (8000, 0, None, "O"),   # Datenstand von 6000 noch nicht geschrieben
                         (8030, 1, "open", "-"),  # < 2 s
                         (10100, 0, "open", "A"),  # open scheitert
                         (10200, 0, None, "-"),  # < 2 s nach dem Fehler
                         (12200, 0, None, "O"),  # Wiederholung
                         (20000, 1, "card", "M"),  # keine Karte bereit
                         (20500, 0, None, "-"),
                         (23000, 0, None, "O"))
                for dt, change, fail, _e in steps:
                    if change:
                        m.wr(blk + F.B_PCNT, 4, m.r32(blk + F.B_PCNT) + 1)
                    fsm.open_fail = fail == "open"
                    fsm.drv["C"] = (fail != "card", True)
                    att, status, out, _ = one_call(se, m, blk, b"Ver:1.62\0", t0 + dt, fsm, 99 + j, ver)
                    seq.append((status or "-") if att else "-")
                exp = [x[3] for x in steps]
                assert seq == exp, (seq, exp)
                seq_ok += 1
            res.append(f"{lay} (Block {blk:#010x}): {n_rand} Zufallsfaelle + {seq_ok} Folgen == Referenz")
    return res, stat, max(depths), max(fsd), max(insn), sample


def selftest_groups():
    """apply_patch REQUIRES/EXCLUSIVE fuer 1.62: Negativtests."""
    sys.path.insert(0, str(ROOT / "tools"))
    import apply_patch as ap
    import build_all as ba
    ok62, ok60 = ba.STAGES["62"][2].split(","), ba.STAGES["60"][2].split(",")
    assert not ap.check_groups(ok62), ap.check_groups(ok62)
    swap = {"HMEN": "HMENS"}
    assert [swap.get(x, x) for x in ok60 if not x.startswith("V")] + ["FD3S"] == sorted(
        [x for x in ok62 if not x.startswith("V")], key=lambda x: ([swap.get(y, y) for y in ok60] + ["FD3S"]).index(x)), \
        "62 = 60 mit HMENS statt HMEN + FD3S"
    bad = {"HMENS ohne FD3S": [x for x in ok62 if x != "FD3S"],
           "FD3S ohne FD3CF": [x if x != "FD3CF" else "FD3CH" for x in ok62],
           "HMEN + HMENS": ok62 + ["HMEN"], "HMENS + HVER3": ok62 + ["CAVEV3", "HVER3"],
           "62 mit Version 60": [x for x in ok62 if not x.startswith("V")] + ["VN60A", "VN60B", "V60A", "V60B", "VN62A"]}
    for k, lst in bad.items():
        assert ap.check_groups(lst), f"nicht abgewiesen: {k}"
    return f"apply_patch-Gruppen: 62 gueltig, {len(bad)} Negativfaelle abgewiesen ({', '.join(bad)})"


def image_diff():
    out, bad = [], 0
    for tag, base, allowed in (("s62", "s60", [(0x0200011C, 0x0200011D), (0x02000166, 0x02000168), (0x020001F0, 0x020001F4),
                                               (0x0202001C, 0x0202001D), (0x02020066, 0x02020068), (HOOK, HOOK + 4),
                                               (FD3S_ADDR, FD3S_ADDR + FD3S_SLOT)]),
                               ("s13r63", "s13r51", [(0x0200011C, 0x0200011D), (0x02000166, 0x02000168),
                                                     (0x020001F0, 0x020001F4), (0x0202001C, 0x0202001D),
                                                     (0x02020066, 0x02020068)])):
        a = (ROOT / f"build/fwdc230b_dec_{base}.bin").read_bytes()
        b = (ROOT / f"build/fwdc230b_dec_{tag}.bin").read_bytes()
        diff = [i for i in range(len(a)) if a[i] != b[i]]
        runs = []
        for i in diff:
            if runs and i - runs[-1][1] <= 32:
                runs[-1][1] = i + 1
            else:
                runs.append([i, i + 1])
        rr = [(ROM_BASE + x, ROM_BASE + y) for x, y in runs]
        unexp = [r for r in rr if not any(p <= r[0] and r[1] <= q for p, q in allowed)]
        out.append(f"{tag} vs {base}: {len(rr)} Bereiche: " + ", ".join(f"{x:#x}..{y:#x}" for x, y in rr))
        out.append("  unerwartet: " + (", ".join(f"{x:#x}..{y:#x}" for x, y in unexp) if unexp else "keine"))
        bad += len(unexp)
    return out, bad


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--entries", action="store_true")
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--quick", action="store_true")
    ap.add_argument("--diff", action="store_true")
    ap.add_argument("--sample", help="Beispieldatei schreiben (Pfad)")
    a = ap.parse_args()
    if a.diff:
        out, bad = image_diff()
        print("\n".join(out))
        return 1 if bad else 0
    res, info, sym = build()
    ver = version_entries()
    if a.entries:
        for k, v in res.items():
            addr, code, desc = v[:3]
            o = f'bytes.fromhex("{v[3].hex()}")' if len(v) > 3 else f'b"\\xff"*{len(code)}'
            print(f'    "{k}": (0x{addr:08X}, {o}, bytes.fromhex("{code.hex()}"),\n             "{desc}"),')
        for k, (addr, o, n, d) in ver.items():
            blq = lambda x: 'b"' + "".join(f"\\x{c:02x}" if c < 0x20 or c > 0x7e else chr(c) for c in x) + '"'
            print(f'    "{k}": (0x{addr:08X}, {blq(o)}, {blq(n)}, "{d}"),')
        return 0
    if a.check:
        sys.path.insert(0, str(ROOT / "tools"))
        from apply_patch import PATCHES
        bad = 0
        items = {k: (v[0], v[3] if len(v) > 3 else b"\xff" * len(v[1]), v[1]) for k, v in res.items()}
        items.update({k: (x[0], x[1], x[2]) for k, x in ver.items()})
        for k, (addr, orig, code) in items.items():
            p = PATCHES.get(k)
            ok = p is not None and p[0] == addr and p[1] == orig and p[2] == code
            print(f"{k:7} {'OK' if ok else 'MISMATCH'}")
            bad += not ok
        return 1 if bad else 0
    t0 = time.time()
    print(f"FD3S: {len(res['FD3S'][1])} B @ {FD3S_ADDR:#x}, {info['insn']} Instruktionen (Code {info['code_bytes']} B), "
          f"max sub sp {info['maxsub']}, extern {[hex(x) for x in info['ext']]}; keine indirekten Spruenge/VFP/div/svc")
    print(f"Funktionen: {sorted((hex(v), n) for n, v in sym.items() if FD3S_ADDR <= v < FD3S_ADDR + FD3S_SLOT and not n.startswith('$'))}")
    lines, stat, depth, fsd, insn, sample = selftest(res["FD3S"][1], 150 if a.quick else 1500)
    for x in lines:
        print("  " + x)
    print(f"  Status-Verteilung (Zufall): {dict(sorted(stat.items()))}")
    print(f"  Stack: max {depth} B unter dem Hook-sp; bei Datei-API-Aufrufen max {fsd} B (Firmware FUN_025d671c an "
          f"derselben Aufrufstelle: {FS_DEPTH_FW} B); Instruktionen je Aufruf max {insn}")
    assert fsd <= FS_DEPTH_FW, f"Datei-API tiefer als die Firmware-Praezedenz ({fsd} > {FS_DEPTH_FW})"
    assert depth <= 320, depth
    assert {"O", "A", "B", "C", "M", "P", "F", "L", "-"} <= set(stat), f"nicht alle Status getroffen {stat}"
    if sample is not None:
        print("  Beispiel (erste 8 und letzte 3 Zeilen):")
        ls = sample.split(b"\r\n")
        for x in ls[:8] + [b"..."] + ls[-4:-1]:
            print("    | " + x.decode())
        if a.sample:
            Path(a.sample).write_bytes(sample)
    print("  " + selftest_groups())
    print(f"Selbsttests 1.62 OK ({time.time() - t0:.0f} s)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
