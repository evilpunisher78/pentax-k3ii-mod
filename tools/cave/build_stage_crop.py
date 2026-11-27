#!/usr/bin/env python3
"""
build_stage_crop.py — Stufe 1.64 (Rueckweg 1.65): 1.62 + Ausschnitt-Dump C:\\FD3CROP.BIN.
Notiz: notes/stage_fd3.md Abschnitt 19.

  FD3CG  C-Blob 0x02AAD000 (Slot wie FD3CF; tools/fd3/fd3_glue.c -DFD3_CROP=1 auf den FD3CF-Schaltern): Verhalten 1.60/1.62
         + zweiter malloc-Block (Dump, 0x5500 B) mit Schnappschuessen der 64x64-Kopie (letzter / letzter A / erster C ab
         pcnt 64) und selten einer Uebersicht (96x64 Y + 256-B-Rohzeile) mit eigener Ring-/Zeitpruefung.
  FD3SC  C-Blob 0x02AE0000 (Slot wie FD3S; tools/fd3/fd3_sdlog.c -DFD3_CROP=1 -DFD3S_CROP=1): wie FD3S, zusaetzlich nach
         FD3DIAG.TXT die Datei FD3CROP.BIN (Dump-Block roh, feste Laenge), eigener Status, Menue-Ansichten CR.*.
  Hooks unveraendert (HEYED/CAVE4E -> 0x02AAD000, HMENS -> 0x02AE0000).

  PYTHONPATH=build/pytools:build/pylib python3 tools/cave/build_stage_crop.py [--quick|--entries|--check|--diff|--fds|--gui]
Image 64 = Stufe 62 mit FD3CG statt FD3CF und FD3SC statt FD3S + Version 1.64; 13r65 = Stufe 13 mit Version 1.65.
"""
import argparse, ctypes, random, struct, sys, tempfile, time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT / "tools/cave"))
sys.path.insert(0, str(ROOT / "tools/fd3"))
import build_stage_fd3 as F                     # noqa: E402
import build_stage_sdlog as S                   # noqa: E402
import build_stage_eye2 as e2                   # noqa: E402
import build_stage14 as s14                     # noqa: E402
import build_stage13 as s13                     # noqa: E402
import build_stage12 as s12                     # noqa: E402

ROM_BASE, M32 = 0x02000000, 0xFFFFFFFF
FD3C_ADDR, FD3S_ADDR = F.FD3C_ADDR, S.FD3S_ADDR
# Dump-Block (== fd3_glue.c FD3_CROP)
K_MAGIC, K_PTR_MAGIC, K_SIZE, K_LAYOUT = 0xFD3C0D01, 0x5AFD3C00, 0x5500, 1
K_NSLOT, K_SLOT0, K_SLOTSZ, K_CROP, K_TAIL = 3, 0x100, 0x1300, 0x200, 0x1200
K_OV, K_OVW, K_OVH, K_STRIP, K_OVTAIL = 0x3A00, 96, 64, 256, 0x1A00
K_TRIES, K_MIDC, K_OVEVERY, K_CHUNK = 16, 64, 64, 256
B_KPTR, B_KCHK, B_KSTAT, B_CRW2, B_CRW3 = 0x430, 0x434, 0x438, 0x440, 0x444
VERSIONS = {64: "fd3 1.62 + Ausschnitt-Dump C:\\\\FD3CROP.BIN (FD3CG/FD3SC)", 65: "Rollback 13r nach Stufe 1.64"}
DESC_CG = ("C-Blob fd3 1.64 (zig, fd3_glue.c -DFD3_DIAG=1 -DFD3_HIRAM=1 -DFD3_FAST=1 -DFD3_CROP=1): Verhalten 1.60 (Suche, "
           "Ersetzung, Diagnose bytegenau wie FD3CF) + Ausschnitt-Dump in zweitem malloc-Block (0x5500 B): Schnappschuesse "
           "der 64x64-Kopie (letzter/letzter A/erster C ab pcnt 64) und Uebersicht 96x64; Sprungtabelle 0x02AAD000; "
           "schliesst FD3C/FD3CT/FD3CD/FD3CH/FD3CF aus")
DESC_SC = ("C-Blob fd3 1.64 Datei-Diagnose + Ausschnitt-Dump (zig, tools/fd3/fd3_sdlog.c -DFD3_CROP=1 -DFD3S_CROP=1): wie "
           "FD3S (C:\\\\FD3DIAG.TXT, 68 Zeilen) und danach C:\\\\FD3CROP.BIN (Dump-Block roh, 21760 B, eigener Status, Ansichten "
           "CR.*), Einsprung 0x02AE0000; nur mit FD3CG")


# ---------------------------------------------------------------------------
# Bau
# ---------------------------------------------------------------------------
def cg_defines():
    return F.c_defines(0, diag=1, hiram=1, fast=1) + ["-DFD3_CROP=1"]


MODEL_ADDR, MODEL_LEN = F.FD3M_ADDR, F.EM_MODEL_SIZE


def sc_defines():
    return S.defines() + ["-DFD3_CROP=1", "-DFD3S_CROP=1", f"-DK_MODEL_ADDR={MODEL_ADDR:#x}u", f"-DK_MODEL_LEN={MODEL_LEN}u"]


def build_cg():
    v = e2.zig("version", capture=True).stdout.strip()
    assert v == F.ZIG_VERSION, f"zig {v} != {F.ZIG_VERSION}"
    td = Path(tempfile.mkdtemp())
    elf = td / "fd3cg.elf"
    e2.zig("cc", *F.CFLAGS, *cg_defines(), "-I", str(F.FD3_DIR), str(F.FD3_DIR / "fd3_glue.c"), "-o", str(elf),
           "-T", str(F.FD3_DIR / "fd3.ld"), "-Wl,--gc-sections", "-Wl,--entry=fd3_entry", capture=True)
    d = elf.read_bytes()
    alloc, syms = e2.elf_symbols(d)
    assert sorted(a[0] for a in alloc) == [".model", ".text"], alloc
    shoff, = struct.unpack_from("<I", d, 0x20)
    shentsize, shnum, shstrndx = struct.unpack_from("<HHH", d, 0x2E)
    secs = [struct.unpack_from("<IIIIIIIIII", d, shoff + i * shentsize) for i in range(shnum)]
    stro = secs[shstrndx][4]
    nm = lambda o: d[stro + o:d.index(b"\0", stro + o)].decode()
    body = {nm(s[0]): d[s[4]:s[4] + s[5]] for s in secs if s[2] & 2 and s[5]}
    sym = {n: v for n, v, *_ in syms}
    assert sym.get("fd3_entry") == FD3C_ADDR
    cend = sym["__fd3_code_end"]
    return body[".text"], body[".model"], sym, cend


def build_sc():
    v = e2.zig("version", capture=True).stdout.strip()
    assert v == F.ZIG_VERSION
    td = Path(tempfile.mkdtemp())
    elf = td / "fd3sc.elf"
    e2.zig("cc", *F.CFLAGS, *sc_defines(), "-I", str(F.FD3_DIR), str(F.FD3_DIR / "fd3_sdlog.c"), "-o", str(elf),
           "-T", str(F.FD3_DIR / "fd3s.ld"), "-Wl,--gc-sections", "-Wl,--entry=fd3s_entry", capture=True)
    d = elf.read_bytes()
    alloc, syms = e2.elf_symbols(d)
    assert [a[0] for a in alloc] == [".text"] and alloc[0][1] == FD3S_ADDR, alloc
    shoff, = struct.unpack_from("<I", d, 0x20)
    shentsize, shnum, shstrndx = struct.unpack_from("<HHH", d, 0x2E)
    secs = [struct.unpack_from("<IIIIIIIIII", d, shoff + i * shentsize) for i in range(shnum)]
    t = [s for s in secs if s[2] & 2 and s[3] == FD3S_ADDR][0]
    code = d[t[4]:t[4] + t[5]]
    sym = {n: v for n, v, *_ in syms}
    assert sym["fd3s_entry"] == FD3S_ADDR and len(code) <= S.FD3S_SLOT
    return code, sym


def build():
    img = (ROOT / "build/fwdc230b_dec.bin").read_bytes()
    rd = lambda a, n: img[a - ROM_BASE:a - ROM_BASE + n]
    S.fw_facts(img)
    F.fw_facts(rd)
    code, mdl, sym, cend = build_cg()
    assert len(code) <= F.SLOTS[FD3C_ADDR], f"FD3CG {len(code)} > Slot"
    assert rd(FD3C_ADDR, len(code)) == b"\xff" * len(code)
    sys.path.insert(0, str(ROOT / "tools"))
    from apply_patch import PATCHES
    assert PATCHES["FD3M"][2] == mdl and PATCHES["FD3M"][0] == MODEL_ADDR and len(mdl) == MODEL_LEN, "Modell != FD3M"
    info_cg = F.audit_blob(code, cend, 0, fast=1)
    info_cg["sym"] = sym
    scode, ssym = build_sc()
    info_sc = S.audit(scode, ssym)
    info_sc["sym"] = ssym
    res = {"FD3CG": (FD3C_ADDR, code, DESC_CG), "FD3SC": (FD3S_ADDR, scode, DESC_SC)}
    return res, info_cg, info_sc


def version_entries():
    out = {}
    for n, d in VERSIONS.items():
        out[f"VN{n}A"] = (0x0200011C, b"\x0c", bytes([n]), f"Binaeres Versionsfeld KopieA: 1.{n} ({d})")
        out[f"VN{n}B"] = (0x0202001C, b"\x0c", bytes([n]), f"Binaeres Versionsfeld KopieB: 1.{n}")
        out[f"V{n}A"] = (0x02000166, b"12", str(n).encode(), f"ASCII KopieA: Menue 'Ver:1.{n}'")
        out[f"V{n}B"] = (0x02020066, b"12", str(n).encode(), f"ASCII KopieB: 1.{n}")
    return out



# ===========================================================================
# FDS-Selbsttests: FD3CG == FD3CF (Verhalten 1.60/1.62) + Dump-Block == unabhaengige Python-Referenz
# ===========================================================================
def kptr_ok(p, span):
    return p % 4 == 0 and 0x40000000 <= p < 0xC0000000 and span <= 0xC0000000 - p


class KOS(F.OS):
    """F.OS + Dump-malloc: kaddr = feste Adresse (0 = malloc liefert 0), Standard HEAP + 0x2000."""
    def __init__(self, seq, kaddr=None, **kw):
        super().__init__(seq, **kw)
        self.kaddr = F.HEAP + 0x2000 if kaddr is None else kaddr
        self.kgot = None

    def malloc(self, size):
        if size == K_SIZE:
            self.log.append(("malloc", size))
            self.kgot = self.kaddr
            return self.kaddr
        return super().malloc(size)


def run_producer_k(emu, sc, os_, inject=None):
    """Kopie von F.run_producer mit Dump-Block in den erlaubten Bereichen (nur wenn der Hauptblock einen gueltigen
    Dump-Zeiger traegt bzw. malloc ihn in diesem Lauf geliefert hat). Sonst identische Pruefungen."""
    from unicorn import UC_HOOK_MEM_READ, UC_HOOK_MEM_WRITE, UC_HOOK_BLOCK, UC_HOOK_MEM_UNMAPPED, UcError
    from unicorn.arm_const import UC_ARM_REG_R0, UC_ARM_REG_SP, UC_ARM_REG_LR, UC_ARM_REG_PC
    uc, m, L = emu.uc, sc["mem"], F.L_LVS
    uc.ctl_remove_cache(ROM_BASE, ROM_BASE + 0x1000000)
    emu.load_mem(m)
    planes = sc["planes"]
    for b0, pl in planes.items():
        uc.mem_write(b0, pl.tobytes())
    st = dict(ins=0, sp_min=F.STK_SP, reads_img=0, reads_uninv=0, inval=[], inv_lines=set(), otm=0, errors=[],
              idx_reads=0, kreads=0, kwrites=0)
    fb = lambda: [(b0, pl.size) for b0, pl in planes.items()]
    hs = F.os_hooks(uc, os_, st, F.STK_LO, F.STK_SP, fb)
    r32 = lambda a: struct.unpack("<I", bytes(uc.mem_read(a, 4)))[0]

    def blk_cur():
        b = r32(L + F.OFF_PTR)
        return b if F.ptr_ok(b, F.BLK_SIZE) and r32(L + F.OFF_PCHK) == b ^ F.PTR_MAGIC else 0

    def kblk_cur():
        b = blk_cur()
        if not b:
            return 0
        k = r32(b + B_KPTR)
        if r32(b + B_KCHK) == k ^ K_PTR_MAGIC and kptr_ok(k, K_SIZE):
            return k
        kg = getattr(os_, "kgot", None)                   # frisch geliefert, Zeiger noch nicht veroeffentlicht
        return kg if kg and kptr_ok(kg, K_SIZE) else 0

    def allowed_read(a, n):
        b = blk_cur()
        if b and b <= a and a + n <= b + F.BLK_SIZE:
            return True
        k = kblk_cur()
        if k and k <= a and a + n <= k + K_SIZE:
            st["kreads"] += 1
            return True
        return any(bb <= a and a + n <= bb + len(d) for bb, d in m.reg.items())

    def h_read(uc_, acc, a, n, v, u):
        for b0, pl in planes.items():
            if b0 <= a < b0 + pl.size:
                st["reads_img"] += 1
                if a + n > b0 + pl.size:
                    st["errors"].append(f"Bildlesen ueber Puffer {a:#x}")
                if (a >> 5) not in st["inv_lines"]:
                    st["reads_uninv"] += 1
                return
        if a == L + 0x9b10:
            st["idx_reads"] += 1
            if inject and st["idx_reads"] == inject[0]:
                inject[1](uc_)
        if (0x40000000 <= a < 0x40600000 or any(b0 <= a < b0 + ln for b0, ln in emu.maps)) and not allowed_read(a, n):
            st["errors"].append(f"Lesen ausserhalb erlaubter Bereiche {a:#x}")

    def h_write(uc_, acc, a, n, v, u):
        if F.STK_LO <= a < F.STK_SP:
            st["sp_min"] = min(st["sp_min"], a)
            return
        b = blk_cur()
        k = kblk_cur()
        ok = (L + s13.STATE_OFF <= a and a + n <= L + s13.STATE_OFF + 24) or a in (L + 0x835A, L + 0x835C) and n == 2 \
            or (L + e2.EYE2S_OFF <= a and a + n <= L + e2.EYE2S_OFF + 16) \
            or (L + e2.EYE2D_OFF <= a and a + n <= L + e2.EYE2D_OFF + 12) \
            or (L + F.OFF_PTR <= a and a + n <= L + F.OFF_PTR + 8) or (a == L + F.OFF_TMARK and n == 4) \
            or (b and b <= a and a + n <= b + F.BLK_SIZE) \
            or (F.HEAP <= a < F.HEAP + 0x10000 and a + n <= F.HEAP + 0x10000 and not b)
        if not ok and k and k <= a and a + n <= k + K_SIZE:
            ok = True
            st["kwrites"] += 1
            pub = b and r32(b + B_KCHK) == r32(b + B_KPTR) ^ K_PTR_MAGIC and r32(b + B_KPTR) == k
            if pub and k + 0x40 <= a < k + 0x80:          # nach der Veroeffentlichung gehoert der Kopf der GUI
                st["errors"].append(f"FDS schreibt GUI-Kopf {a:#x}")
        if not ok:
            st["errors"].append(f"Schreiben ausserhalb {a:#x} n={n}")

    def h_block(uc_, addr, size, u):
        st["ins"] += size // 4

    def h_unm(uc_, acc, a, n, v, u):
        st["errors"].append(f"ungemappter Zugriff {a:#x}")
        return False
    hs += [uc.hook_add(UC_HOOK_MEM_READ, h_read, begin=0x40000000, end=0x40600000)] + \
        [uc.hook_add(UC_HOOK_MEM_READ, h_read, begin=b0, end=b0 + ln - 1) for b0, ln in emu.maps] + \
        [uc.hook_add(UC_HOOK_MEM_WRITE, h_write), uc.hook_add(UC_HOOK_MEM_UNMAPPED, h_unm),
         uc.hook_add(UC_HOOK_BLOCK, h_block)]
    regs = sc["regs"]
    for i, v in enumerate(regs):
        if i < 13:
            uc.reg_write(UC_ARM_REG_R0 + i, v & M32)
    uc.reg_write(UC_ARM_REG_SP, F.STK_SP)
    uc.reg_write(UC_ARM_REG_LR, 0xDEADBEE0)
    try:
        uc.emu_start(s12.HOOK_EYE, F.EYE_RET, count=20_000_000)
    except UcError as ex:
        st["errors"].append(f"unicorn: {ex} pc={uc.reg_read(UC_ARM_REG_PC):#x}")
    finally:
        for h in hs:
            uc.hook_del(h)
    st["errors"] = [x for x in st["errors"] if x != f"malloc({K_SIZE:#x}, 0)"]   # Dump-malloc ist gewollt
    st["pc"] = uc.reg_read(UC_ARM_REG_PC)
    st["regs"] = [uc.reg_read(UC_ARM_REG_R0 + i) for i in range(13)] + [uc.reg_read(UC_ARM_REG_SP)]
    emu.save_mem(m)
    return st


# ---- unabhaengige Referenz des Dump-Teils (Python, aus den Referenzwerten von F.ref_pre) ----
def _w(d, o, v):
    struct.pack_into("<I", d, o, v & M32)


def ref_slot(d, base, kind, mi, ctx, info, r0, q0, pcnt, blkv):
    """Slot `kind` im Dump-Abbild d (bytearray, Offset base) wie k_snap schreiben (Kopf/Schluss eingeschlossen)."""
    f, ds = info["f"], info["ds"]
    n = ((struct.unpack_from("<I", d, base)[0] + 1) | 1) & M32
    r = info["reason"]
    W = lambda o, v: _w(d, base + o, v)
    W(0x04, kind); W(0x08, pcnt)
    W(0x0c, ord(r) | ord(r0) << 8 | (f["el"] & 0xFF) << 16 | (ds.get("s", 0) & 0xFF) << 24)
    W(0x10, f["t0"]); W(0x14, f["t1"]); W(0x18, ds["cm"] if "cm" in ds else M32); W(0x1c, ds["dt"])
    for k in range(2):
        for j in range(4):
            W(0x20 + 16 * k + 4 * j, f["eyes"][k][j])
    for k in range(4):
        W(0x40 + 4 * k, f["ce"][k]); W(0x5c + 4 * k, f["box"][k]); W(0x6c + 4 * k, q0[k] if r0 == "A" else 0)
    for k in range(3):
        W(0x50 + 4 * k, f["geo"][k])
    W(0x7c, ctx["midx"])
    for i, key in enumerate(("fdW", "fdH", "W", "H", "hd", "vd", "offX", "offY", "cW", "cH", "QW", "QH")):
        W(0x80 + 4 * i, f[key])
    for i, key in enumerate(("buf", "img", "stride", "i0")):
        W(0xb0 + 4 * i, f[key])
    cb = f["cb"]
    W(0xc0, F.ref_contrast_cp(cb, f["ce"], 0)); W(0xc4, F.ref_contrast_cp(cb, f["ce"], 1))
    W(0xc8, blkv["subst"]); W(0xcc, blkv["lmap"])
    for i in range(0, 0x3c, 4):
        W(0xd0 + i, mi.r32(ctx["rec"] + i))
    W(0x10c, ctx["lvs"])
    L = ctx["lvs"]
    e = mi.r32(f["fds"] + 0x4c) + ctx["midx"] * 0x60
    for i in range(0, 0x60, 4):
        W(0x110 + i, mi.r32(e + i))
    P = mi.r32(L + 0x94e0)
    W(0x170, P); W(0x174, mi.r16(P + 0xc)); W(0x178, mi.r32(L + 0x9ba4))
    W(0x17c, mi.r8(P + 0xe) | mi.r8(L + 0x9d7c) << 8 | mi.r8(P + 0x108) << 16)
    W(0x180, e); W(0x184, f["fds"]); W(0x188, mi.r32(F.LVCNT)); W(0x18c, ds.get("p", 0))
    d[base + K_CROP:base + K_CROP + 4096] = cb
    W(K_TAIL, n + 1); W(0, n + 1)


def ref_ov_frame(rm, L, f, os_):
    """Spiegel von frame_open/frame_close (C-Semantik: t0 sofort nach otm, t1 vor der Zeitpruefung)."""
    W, H = f["W"], f["H"]
    P = rm.r32(L + 0x94e0)
    if not kptr_ok(P, 0x110): return "Q", 4
    if (rm.r16(P + 6), rm.r16(P + 8), rm.r16(P + 0xfc), rm.r16(P + 0xfe)) != (W, H, W, H): return "G", 6
    if rm.r8(P + 0x108) != 0 or rm.r8(P + 0xe) != 2: return "G", 7
    stride, bh = rm.r16(P + 0xa), rm.r16(P + 0xc)
    if stride < W or bh < H or stride > 8192: return "G", 8
    voff = (bh - H) >> 1
    if rm.r8(L + 0x9d7c) in (0x19, 0x1a):
        voff = rm.r16(L + 0xd262)
    if voff > 8192: return "G", 9
    plane = rm.r32(L + 0x9ba4)
    if plane == 0 or plane > 0x1790 * 0xFA0 or ((voff + H) * stride + 64) & M32 > plane: return "G", 10
    if rm.r16(L + 0x94ee) > 1: return "R", 1
    rc, t0 = os_.get_otm()
    if rc: return "T", 1
    f["t0"] = t0 & M32
    i0 = rm.r32(L + 0x9b10)
    if i0 > 3: return "R", 2
    slot = L + 0x9b00 + 4 * i0
    buf = rm.r32(slot)
    if not kptr_ok(buf, plane): return "Q", 5
    f.update(buf=buf, img=buf + voff * stride, stride=stride, i0=i0, slot=slot)
    return None, 0


def ref_ov_close(rm, L, f, os_):
    i1, buf1 = rm.r32(L + 0x9b10), rm.r32(f["slot"])
    if i1 > 3 or ((i1 - f["i0"]) & 3) > 1 or buf1 != f["buf"]:
        return "R", (3 if i1 > 3 else (4 if ((i1 - f["i0"]) & 3) > 1 else 5))
    rc, t1 = os_.get_otm()
    if rc: return "T", 2
    f["t1"] = t1 & M32
    f["ddt"] = min((t1 - f["t0"]) & M32, 255)
    if ((t1 - f["t0"]) & M32) > F.TMAX_MS: return "T", 3
    return None, 0


def ref_ov(d, rm, ctx, info, os_, planes, pc, inval_log):
    import numpy as np
    o = K_OV
    nov = struct.unpack_from("<I", d, o + 4)[0]
    if pc % F.CAL_EVERY == 0 or not (nov == 0 or pc % K_OVEVERY == K_OVEVERY // 2):
        return None
    f0 = info["f"]
    f = {k: f0[k] for k in ("W", "H", "buf", "img", "stride", "i0", "t0", "t1", "slot")}
    n = ((struct.unpack_from("<I", d, o)[0] + 1) | 1) & M32
    W_ = lambda off, v: _w(d, o + off, v)
    W_(4, nov + 1); W_(8, pc)
    L = ctx["lvs"]
    r, site = ref_ov_frame(rm, L, f, os_)
    W, H = f["W"], f["H"]
    sx, sy = (W << 8) // K_OVW, (H << 8) // K_OVH
    ys = x0 = ns = 0
    if r is None:
        pl = planes[f["buf"]].reshape(-1)
        off = f["img"] - f["buf"]
        cl = lambda v, hi: min(max(v, 0), hi)
        for j in range(K_OVH):
            y = cl((j * sy + (sy >> 1)) >> 8, H - 1)
            F.ref_inval(f, 0, y, W, y + 1, inval_log)
            for i in range(K_OVW):
                x = cl((i * sx + (sx >> 1)) >> 8, W - 1)
                d[o + 0x200 + j * K_OVW + i] = int(pl[off + y * f["stride"] + x])
        box = f0["box"]
        ys = cl((box[1] * 256 + box[3] * 65) >> 8, H - 1)
        ns = min(W, K_STRIP)
        x0 = cl(box[0], W - ns)
        F.ref_inval(f, x0, ys, x0 + ns, ys + 1, inval_log)
        a = off + ys * f["stride"] + x0
        d[o + 0x100:o + 0x100 + ns] = bytes(pl[a:a + ns].astype(np.uint8))
        r, site = ref_ov_close(rm, L, f, os_)
    W_(0x0c, (ord(r) if r else 0) | (site & 0xFF) << 8 | (f["ddt"] if "ddt" in f else 0xFF) << 16)
    W_(0x10, f["t0"]); W_(0x14, f["t1"])
    for i, k in enumerate(("buf", "img", "stride", "i0")):
        W_(0x18 + 4 * i, f[k])
    for i, v in enumerate((W, H, sx, sy, ys, x0, ns, 0 if r else 1)):
        W_(0x28 + 4 * i, v)
    W_(K_OVTAIL, n + 1); W_(0, n + 1)
    return r or "ok"


def ref_kget(m, blk, os_, create):
    """Spiegel von k_get auf dem Referenzspeicher m; Rueckgabe Dump-Adresse oder 0 (+ Initialisierung in m)."""
    p, c = m.r32(blk + B_KPTR), m.r32(blk + B_KCHK)
    if c == p ^ K_PTR_MAGIC and kptr_ok(p, K_SIZE) and m.find(p, 12)[0] is not None and m.r32(p) == K_MAGIC and \
            m.r32(p + 4) == p and m.r32(p + 8) == K_SIZE:
        return p
    if not create:
        return 0
    st = m.r32(blk + B_KSTAT)
    if (st & 0xFF) >= K_TRIES or st & 0x100:
        return 0
    st = (st + 1) & M32
    m.wr(blk + B_KSTAT, 4, st)
    q = os_.malloc(K_SIZE)
    if q == 0:
        return 0
    if not kptr_ok(q, K_SIZE):
        m.wr(blk + B_KPTR, 4, q)
        m.wr(blk + B_KSTAT, 4, st | 0x100)
        return 0
    hdr = bytearray(K_SIZE)
    for o, v in ((0, K_MAGIC), (4, q), (8, K_SIZE), (0xc, K_LAYOUT), (0x10, K_NSLOT), (0x14, K_SLOT0), (0x18, K_SLOTSZ),
                 (0x1c, 64), (0x20, K_OV), (0x24, K_OVW), (0x28, K_OVH), (0x2c, K_STRIP), (0x30, blk)):
        _w(hdr, o, v)
    d, off = m.find(q, K_SIZE)
    d[off:off + K_SIZE] = hdr
    m.wr(blk + B_KPTR, 4, q); m.wr(blk + B_KCHK, 4, q ^ K_PTR_MAGIC)
    return q


def ref_crop_run(m_in, m_out_ref, ctx, info, r0, q0, os_, planes, inval_log):
    """Dump-Teil eines Producer-Laufs auf m_out_ref (Speicher nach F.ref_pre). Rueckgabe (Slots, Uebersicht)."""
    blk = info.get("blk")
    f = info.get("f") or {}
    if not blk or "el" not in f:
        return [], None
    k = ref_kget(m_out_ref, blk, os_, True)
    if not k:
        return [], None
    d, off = m_out_ref.find(k, K_SIZE)
    dd = bytearray(d[off:off + K_SIZE])
    pc = m_out_ref.r32(blk + F.B_PCNT)
    blkv = dict(subst=m_out_ref.r32(blk + F.B_SUBST), lmap=m_out_ref.r32(blk + F.B_LMAP))
    slots = [0]
    ref_slot(dd, K_SLOT0, 0, m_in, ctx, info, r0, q0, pc, blkv)
    r = info["reason"]
    if r == "A":
        ref_slot(dd, K_SLOT0 + K_SLOTSZ, 1, m_in, ctx, info, r0, q0, pc, blkv); slots.append(1)
    elif r == "C" and pc >= K_MIDC and struct.unpack_from("<I", dd, K_SLOT0 + 2 * K_SLOTSZ)[0] == 0:
        ref_slot(dd, K_SLOT0 + 2 * K_SLOTSZ, 2, m_in, ctx, info, r0, q0, pc, blkv); slots.append(2)
    d[off:off + K_SIZE] = dd
    return slots, k


def ref_crop_ov(m_out_ref, rm_in, ctx, info, os_, planes, inval_log):
    blk = info.get("blk")
    f = info.get("f") or {}
    if not blk or "el" not in f:
        return None
    k = ref_kget(m_out_ref, blk, os_, False)
    if not k:
        return None
    d, off = m_out_ref.find(k, K_SIZE)
    dd = bytearray(d[off:off + K_SIZE])
    res = ref_ov(dd, rm_in, ctx, info, os_, planes, m_out_ref.r32(blk + F.B_PCNT), inval_log)
    d[off:off + K_SIZE] = dd
    return res


_CAP = {}


def kvalid(m, blk):
    if not blk:
        return 0
    k = m.r32(blk + B_KPTR)
    return k if m.r32(blk + B_KCHK) == k ^ K_PTR_MAGIC and kptr_ok(k, K_SIZE) else 0
TOP_REG = 0xBFFF0000                                # Testfenster: Dump endet genau an 0xC0000000 (kmode "top")


def _wrap_ref_locate():
    if getattr(F.ref_locate, "_k_wrapped", False):
        return
    orig = F.ref_locate

    def w(*a, **kw):
        r = orig(*a, **kw)
        _CAP["r0"], _CAP["q0"] = r[0], r[1]
        return r
    w._k_wrapped = True
    F.ref_locate = w


def register_blob(res_f, res_k):
    """FD3CG in die Testtabellen von build_stage_fd3 eintragen (wie FD3CF: Diagnose, HIRAM, FAST, eye2-Blob EYE2C4)."""
    res = dict(res_f)
    res["FD3CG"] = res_k["FD3CG"]
    if "FD3CG" not in F.FAST_BLOBS:
        F.FAST_BLOBS = F.FAST_BLOBS + ("FD3CG",)
        F.DIAG_BLOBS = F.DIAG_BLOBS + ("FD3CG",)
        F.HIRAM_BLOBS = F.HIRAM_BLOBS + ("FD3CG",)
        F.EYE2_FOR["FD3CG"] = "EYE2C4"
    return res


FAULTS = ["none"] * 6 + ["ring2", "ptr", "otm", "slow", "94ee", "pw", "tid", "cnt", "fds", "buf", "P", "idx7",
                         "ov_ring2", "ov_ptr", "ov_idx7", "ov_ring_close", "ov_otm0", "ov_otm1", "ov_slow"]


def selftest_fds(res, n_seq, n_frames, seed, kmode="heap"):
    """FD3CF und FD3CG in zwei Emulatoren auf identischen Szenen/Stoerungen/Uhr (wie F.selftest_equiv) + Referenz:
    (1) alles ausser Hauptblock +0x430..+0x43f und Dump-Block gleich (Speicher, Register, OS-Aufrufe ohne Dump-malloc,
        Invalidate-Folge von FD3CF ist Praefix), (2) Dump-Block == Python-Referenz (ref_crop_run/ref_crop_ov) bytegenau,
    (3) Zugriffe nur in eigenen Bereichen (run_producer_k). kmode: heap / zero (malloc 0) / rej (0xC0000000) /
    unal (unausgerichtet) / top (Dump endet genau an 0xC0000000) / junk (Muell in +0x430..)."""
    import numpy as np
    from collections import Counter
    _wrap_ref_locate()
    rnd = random.Random(seed)
    nr = np.random.default_rng(seed)
    if kmode == "top":                                # zusaetzliches Fenster (Layout LOW)
        e2.EXTRA_MAPS[:] = [(F.A_FB, 0x02000000), (TOP_REG, 0x10000)]
    ec, ek = F.Emu(res, "FD3CF"), F.Emu(res, "FD3CG")
    L = F.L_LVS
    kaddr = {"heap": None, "zero": 0, "rej": 0xC0000000, "unal": F.HEAP + 0x2002,
             "top": 0xC0000000 - K_SIZE, "junk": None, "ov": None}[kmode]
    stat = Counter()
    d_ins, d_ins_ov, kw_max, frames, stk_max, ins_max = [], [], 0, 0, 0, 0
    for sq in range(n_seq):
        scn = F.FScene(rnd, nr, geom=rnd.choice(e2.GEOMS[:9]))
        state = [0] * 6
        S_, D_ = e2.fresh_words(rnd)
        lvc, t = rnd.getrandbits(32), rnd.randrange(1 << 20)
        keep = {}
        nkm = 0
        kseen = set()
        pc0 = rnd.choice((0, 0, 29, 30, 61, 62, 93, 125))
        for fr in range(n_frames):
            scn.eye_drop = [rnd.random() < 0.15, rnd.random() < 0.15]
            b = scn.build(state, S_, D_, off_e=0.2, blank=rnd.random() < 0.05, lvcnt=lvc)
            e2.caller_frame(b["mem"], scn.g)
            mm = b["mem"]
            if kmode == "top":
                mm.add(TOP_REG, 0x10000)
            seq, inj = F.otm_seq_default(rnd, t, n=24), None
            fk = rnd.choice(FAULTS) if fr else "none"
            if "G" in keep and keep["G"][1]:                 # Uebersicht in diesem Lauf erwartet -> oft dort stoeren
                mk0 = F.copy_mem(mm)
                mk0.reg[F.HEAP][:] = keep["G"][0]
                if kmode == "top":
                    mk0.add(TOP_REG, 0x10000); mk0.reg[TOP_REG][:] = keep["G"][2]
                kb0 = kvalid(mk0, keep["G"][1])
                pcn = (pc0 if fr == 1 and pc0 else mk0.r32(keep["G"][1] + F.B_PCNT)) + 1
                if kmode == "ov":
                    pcn = 32
                if kb0 and pcn % 64 and (mk0.r32(kb0 + K_OV + 4) == 0 or pcn % 64 == 32) and \
                        rnd.random() < (0.9 if kmode == "ov" else 0.6):
                    fk = rnd.choice([x for x in FAULTS if x.startswith("ov_")] + ["none"])
            if fk == "ring2": inj = F.ring_inject(2, adv=2)
            elif fk == "ptr": inj = F.ring_inject(2, ptr=F.ALT_FB)
            elif fk == "idx7": inj = F.idx_inject(2, 7)
            elif fk == "otm": seq[rnd.randrange(5)] = (-1, 0)
            elif fk == "slow": seq = [(0, t)] * 2 + [(0, t + 60)] * 22
            elif fk == "94ee": mm.wr(L + 0x94ee, 2, 2)
            elif fk == "pw": mm.wr(F.A_P + 6, 2, mm.r16(F.A_P + 6) ^ 1)
            elif fk == "tid": mm.wr(F.A_RAW + scn.midx * 0x60 + 0x4c, 4, scn.fid ^ 0x100)
            elif fk == "cnt": mm.wr(F.A_FDLS + 0x28, 4, scn.midx)
            elif fk == "fds": mm.wr(L + 0x9740, 4, rnd.choice((0, F.A_FDS + 2)))
            elif fk == "P": mm.wr(L + 0x94e0, 4, rnd.choice((0, F.A_P + 1)))
            elif fk == "buf": mm.wr(L + 0x9b00 + 4 * mm.r32(L + 0x9b10), 4, F.A_FB + 2)
            elif fk == "ov_ring2": inj = F.ring_inject(4, adv=2)          # Uebersicht: Ring 2x weiter vor frame_close
            elif fk == "ov_ptr": inj = F.ring_inject(4, ptr=F.ALT_FB)
            elif fk == "ov_idx7": inj = F.idx_inject(3, 7)                # Uebersicht: Index 7 in frame_open
            elif fk == "ov_ring_close": inj = F.ring_inject(4, adv=1)    # 1 Weiterschaltung: noch gueltig
            elif fk == "ov_otm0": seq[5] = (-1, 0)                        # otm-Fehler (5./6./7. Aufruf)
            elif fk == "ov_otm1": seq[6] = (-1, 0)
            elif fk == "ov_slow": seq = seq[:6] + [(0, seq[5][1] + 41)] * 18
            regs = e2.init_regs(dict(g=scn.g, midx=scn.midx), rnd)
            out = {}
            for name, emu in (("F", ec), ("G", ek)):
                m = F.copy_mem(mm)
                if name in keep:
                    m.reg[F.HEAP][:] = keep[name][0]
                    if kmode == "top":
                        m.reg[TOP_REG][:] = keep[name][2]
                    m.wr(L + F.OFF_PTR, 4, keep[name][1]); m.wr(L + F.OFF_PCHK, 4, keep[name][1] ^ F.PTR_MAGIC)
                    if fr == 1 and pc0:
                        m.wr(keep[name][1] + F.B_PCNT, 4, pc0)
                    if kmode == "ov":                      # jeder Lauf ein Uebersichtslauf (pcnt -> 32 mod 64)
                        m.wr(keep[name][1] + F.B_PCNT, 4, 31 + 64 * fr)
                    if kmode == "junk" and fr == 1 and name == "G":
                        for o in (B_KPTR, B_KCHK):
                            m.wr(keep[name][1] + o, 4, rnd.getrandbits(32) & ~3)
                m_in = F.copy_mem(m)
                if name == "G":
                    os_ = KOS(seq, kaddr=kaddr, tick=50)
                else:
                    os_ = F.OS(seq, tick=50)
                w = []
                from unicorn import UC_HOOK_MEM_WRITE
                hw = emu.uc.hook_add(UC_HOOK_MEM_WRITE, lambda u_, acc, a, n_, v, d: w.append((a, n_)))
                try:
                    st = run_producer_k(emu, dict(mem=m, planes=b["planes"], regs=regs), os_,
                                        (inj[0], lambda uc: inj[1](("uc", uc))) if inj else None)
                finally:
                    emu.uc.hook_del(hw)
                assert not st["errors"], (name, fk, st["errors"][:3])
                out[name] = (m, st, os_, w, m_in)
                if name == "G":
                    nkm += sum(1 for x in os_.log if x == ("malloc", K_SIZE))
                    if os_.kgot and kptr_ok(os_.kgot, K_SIZE):
                        kseen.add(os_.kgot)
                keep[name] = (bytes(m.reg[F.HEAP]), m.r32(L + F.OFF_PTR), bytes(m.reg[TOP_REG]) if kmode == "top" else b"")
            (mc, sc_, oc, wc, _), (mk, sk, ok_, wk, mk_in) = out["F"], out["G"]
            blk = mc.r32(L + F.OFF_PTR)
            assert blk == mk.r32(L + F.OFF_PTR), "Blockzeiger"
            if inj and sk["idx_reads"] >= inj[0] > sc_["idx_reads"]:   # Stoerung erst in der Uebersicht ausgeloest:
                inj[1](("mem", mc))                                  # gleiche Speicherwirkung fuer den Vergleich
                stat["Stoerung in Uebersicht"] += 1
            # (1) Gleichheit ausser Dump-Feldern/Dump-Block
            kb = kvalid(mk, blk)
            for base in mc.reg:
                if base == F.STK_LO:
                    continue
                a_, b_ = bytearray(mc.reg[base]), bytearray(mk.reg[base])
                if blk and base <= blk < base + len(a_):
                    o = blk - base
                    assert not any(a_[o + 0x430:o + 0x440]), "FD3CF schreibt +0x430.."
                    a_[o + 0x430:o + 0x440] = b_[o + 0x430:o + 0x440]
                for kx in kseen | ({kb} if kb else set()):       # jeder je angelegte Dump-Block (auch verwaist)
                    if base <= kx < base + len(a_):
                        o = kx - base
                        a_[o:o + K_SIZE] = b_[o:o + K_SIZE]
                if a_ != b_:
                    dif = [i for i in range(len(a_)) if a_[i] != b_[i]]
                    raise AssertionError(f"Speicher {base:#x}+{dif[0]:#x}..{dif[-1]:#x} ({len(dif)} B) verschieden ausserhalb "
                                         f"des Dumps ({fk}, Frame {fr}, Block {blk:#x}, Dump {kb:#x})")
            assert (sc_["pc"], sc_["regs"]) == (sk["pc"], sk["regs"]), "Register/pc"
            assert sk["inval"][:len(sc_["inval"])] == sc_["inval"], "Invalidate (Praefix)"
            assert oc.log == [x for x in ok_.log if x != ("malloc", K_SIZE)], ("OS", oc.log, ok_.log)
            rest_k = (ok_.n_otm, ok_.extra)
            # (2) Referenz: F.ref_pre auf der FD3CG-Eingabe, dann Dump-Teil
            rm = F.CountMem(F.copy_mem(mk_in), (inj[0], lambda mm_: inj[1](("mem", mm_))) if inj else None)
            os_r = KOS(seq, kaddr=kaddr, tick=50)
            ctx = dict(lvs=L, wb=scn.g["Wb"], hb=scn.g["Hb"], wq=scn.g["Wq"], hq=scn.g["Hq"], pfds=L + 0x8F70,
                       rec=L + 0x9DD4 + scn.midx * 0x3C, midx=scn.midx, ox=scn.g["ox"], oy=scn.g["oy"], crop_a=0,
                       crop_p=L + 0x9D80)
            _CAP.clear()
            inv0 = []
            _, info = F.ref_pre(rm, ctx, os_r, b["planes"], 0, inv0, diag=True)
            inv_ov = []
            slots, kk = ref_crop_run(mk_in, rm, ctx, info, _CAP.get("r0"), _CAP.get("q0"), os_r, b["planes"], inv_ov)
            ov = ref_crop_ov(rm, rm, ctx, info, os_r, b["planes"], inv_ov)
            # Speicher Referenz == FD3CG (alle Regionen, inkl. Hauptblock und Dump)
            for base in mk.reg:
                if base == F.STK_LO:
                    continue
                got, exp = bytes(mk.reg[base]), bytes(rm.reg[base])
                if blk and base <= blk < base + len(got):        # Producer-Rest (CAVE4C etc.) vergleicht (1)
                    pass
                kb2 = kvalid(rm, blk)
                for lo, hi, nm in ((kb2, kb2 + K_SIZE, "Dump"), (blk + 0x430, blk + 0x440, "Hauptblock +0x430")):
                    if lo and base <= lo < base + len(got):
                        o0, o1 = lo - base, hi - base
                        if got[o0:o1] != exp[o0:o1]:
                            dif = next(i for i in range(o1 - o0) if got[o0 + i] != exp[o0 + i])
                            raise AssertionError(f"{nm} != Referenz bei +{dif:#x} ({fk}, Slots {slots}, ov {ov}): "
                                                 f"emu {got[o0 + dif - dif % 16:o0 + dif - dif % 16 + 16].hex()} "
                                                 f"ref {exp[o0 + dif - dif % 16:o0 + dif - dif % 16 + 16].hex()}")
            assert sk["inval"][len(sc_["inval"]):] == inv_ov, "Invalidate der Uebersicht != Referenz"
            assert (os_r.n_otm, os_r.extra) == rest_k, f"otm-Verbrauch FD3CG {rest_k} != Referenz {(os_r.n_otm, os_r.extra)}"
            assert (oc.n_otm, oc.extra) <= rest_k, "FD3CG ruft otm seltener als FD3CF"
            stat[f"Grund {chr((mk.r32(blk + F.B_D1) >> 16) & 0xFF)}" if blk else "kein Block"] += 1
            for sl in slots:
                stat[f"Slot{sl}"] += 1
            if ov:
                stat[f"Uebersicht {ov}"] += 1
            d = sk["ins"] - sc_["ins"]
            stk_max = max(stk_max, F.STK_SP - sk["sp_min"])
            if (mk.r32(blk + F.B_PCNT) if blk else 1) % F.CAL_EVERY:
                ins_max = max(ins_max, sk["ins"])
            (d_ins_ov if ov else d_ins).append(d)
            kw_max = max(kw_max, sk["kwrites"])
            # Konsistenz: alle Slots/Uebersicht mit geradem, gleichem Kopf-/Schlusswort
            if kb:
                for base, tail in [(K_SLOT0 + i * K_SLOTSZ, K_TAIL) for i in range(3)] + [(K_OV, K_OVTAIL)]:
                    h, tl = mk.r32(kb + base), mk.r32(kb + base + tail)
                    assert h == tl and h % 2 == 0, f"Folgenummer {base:#x} {h}/{tl}"
            frames += 1
            state = [mc.r32(L + s13.STATE_OFF + 4 * k) for k in range(6)]
            S_ = [mc.r32(L + e2.EYE2S_OFF + 4 * k) for k in range(4)]
            D_ = [mc.r32(L + e2.EYE2D_OFF + 4 * k) for k in range(3)]
            lvc = (lvc + rnd.randrange(1, 5)) & M32
            t += rnd.randrange(30, 120)
            scn.step_motion()
        blkL = keep["G"][1]
        mfin = F.copy_mem(mm)
        mfin.reg[F.HEAP][:] = keep["G"][0]
        kst = mfin.r32(blkL + B_KSTAT) if blkL else 0
        if kmode == "zero":
            assert nkm <= K_TRIES and kst == nkm and not kvalid(mfin, blkL), (nkm, kst)
            stat["malloc0-Versuche"] = max(stat.get("malloc0-Versuche", 0), nkm)
        elif kmode in ("rej", "unal"):
            assert nkm <= 1 and (nkm == 0 or kst == 0x101), (nkm, kst)
            stat["abgelehnt"] += nkm
        elif nkm:
            assert nkm == 1 + (kmode == "junk"), f"Dump-malloc {nkm}x"
    return dict(frames=frames, stat=dict(sorted(stat.items())), dmax=max(d_ins or [0]),
                dmed=int(np.median(d_ins)) if d_ins else 0, dmax_ov=max(d_ins_ov or [0]), kw=kw_max, stk=stk_max,
                ins=ins_max)


def run_fds_tests(res, quick):
    out = []
    plan = [("LOW", "heap", 4 if quick else 10, 10 if quick else 14), ("HE", "heap", 2 if quick else 5, 8),
            ("HA", "heap", 1 if quick else 3, 8), ("LOW", "zero", 1, 20 if quick else 48),
            ("LOW", "rej", 1, 6), ("LOW", "unal", 1, 6), ("LOW", "ov", 1 if quick else 3, 12), ("LOW", "top", 1 if quick else 3, 10), ("LOW", "junk", 1 if quick else 2, 8)]
    tot, dmax, dmax_ov, dmed, stk, ins = 0, 0, 0, [], 0, 0
    for k, (lay, km, ns, nf) in enumerate(plan):
        with F.layout(lay, True), F.fastcfg():
            r = selftest_fds(res, ns, nf, 6400 + 17 * k, km)
        tot += r["frames"]
        dmax, dmax_ov = max(dmax, r["dmax"]), max(dmax_ov, r["dmax_ov"])
        dmed.append(r["dmed"])
        stk, ins = max(stk, r["stk"]), max(ins, r["ins"])
        assert r["stk"] <= F.LIM_STACK and r["ins"] <= F.LIM_INS_F, (r["stk"], r["ins"])
        out.append(f"  [{lay}/{km}] {r['frames']} Frames: FD3CG == FD3CF ausser Dump, Dump == Referenz; {r['stat']}; "
                   f"Mehraufwand Insn max {r['dmax']} (Median {r['dmed']}), mit Uebersicht max {r['dmax_ov']}")
    out.append(f"  FDS gesamt: Stack max {stk} B (<= {F.LIM_STACK}), Producer max {ins} Insn ohne Eichlauf (<= {F.LIM_INS_F})")
    return tot, dmax, dmax_ov, out


# ===========================================================================
# GUI-Selbsttests FD3SC: zwei Dateien (FD3DIAG.TXT 68 Zeilen, FD3CROP.BIN = Dump-Block), Menuezeile, Fehlerpfade
# ===========================================================================
NR_C = 17
NL_C = 2 + S.NV + NR_C + 1
S_OFF, GAP_MS = S.S_OFF, S.GAP_MS
CR_PATTERNS = [rb"CR\.(NULL|OK\d\d|ERR[A-Z])", rb"CR2OK\d\d", rb"CRERR[0-9A-F]{2}", rb"S[A-Z]/C[A-Z]\d\d",
               rb"SD\.(NULL|OK\d\d|ERR[A-Z])", rb"SD2OK\d\d", rb"SDERR[0-9A-F]{2}"]


def ref_file_c(m, p, lvs, n, now, ver):
    old = S.NR
    S.NR = NR_C
    try:
        return S.ref_file(m, p, lvs, n, now, ver)
    finally:
        S.NR = old


def ref_crviews(m, p):
    w2, w3 = m.r32(p + B_CRW2), m.r32(p + B_CRW3)
    n, st, er = w2 & 0xFFFF, (w2 >> 16) & 0xFF, w2 >> 24
    if not n:
        v0 = b"CR.NULL"
    elif st == ord("O"):
        v0 = (b"CR2OK" if w3 & 0xFF == ord("D") else b"CR.OK") + b"%02d" % (n % 100)
    else:
        v0 = b"CR.ERR" + (bytes([st]) if 0x41 <= st <= 0x5A else b"N")
    return [v0, b"CRERR%02X" % er] if st in b"ABC" else [v0]


def ref_both(m, p):
    let = lambda v: bytes([v]) if 0x41 <= v <= 0x5A else b"N"
    w2 = m.r32(p + S_OFF + 8)
    return b"S" + let((w2 >> 16) & 0xFF) + b"/C" + let((m.r32(p + B_CRW2) >> 16) & 0xFF) + b"%02d" % ((w2 & 0xFFFF) % 100)


def ref_kvalid_gui(m, p):
    k, c = m.r32(p + B_KPTR), m.r32(p + B_KCHK)
    if c == k ^ K_PTR_MAGIC and kptr_ok(k, K_SIZE) and m.find(k, K_SIZE)[0] is not None and m.r32(k) == K_MAGIC \
            and m.r32(k + 4) == k and m.r32(k + 8) == K_SIZE:
        return k
    return 0


_MSUM = []


def model_sum():
    """Wortsumme des Modells FD3M (wie FD3SC sie im Flash-Cave liest)."""
    if not _MSUM:
        sys.path.insert(0, str(ROOT / "tools"))
        from apply_patch import PATCHES
        d = PATCHES["FD3M"][2]
        _MSUM.append(sum(struct.unpack(f"<{len(d) // 4}I", d)) & M32)
    return _MSUM[0]


def ref_crop_write(m, p, lvs, drv, n, fsm):
    k = ref_kvalid_gui(m, p)
    if not k:
        return "N", 0, None, None
    m.wr(k + 0x40, 4, struct.unpack("<I", fsm.ver)[0]); m.wr(k + 0x44, 4, n); m.wr(k + 0x48, 4, m.r32(p + S_OFF))
    m.wr(k + 0x4c, 4, m.r32(p + F.B_PCNT)); m.wr(k + 0x50, 4, 0); m.wr(k + 0x54, 4, lvs); m.wr(k + 0x58, 4, m.r32(F.LVCNT))
    m.wr(k + 0x5c, 4, model_sum()); m.wr(k + 0x60, 4, MODEL_ADDR); m.wr(k + 0x64, 4, MODEL_LEN)
    sm = sum(m.r32(k + i) for i in range(0, K_SIZE, 4)) & M32
    m.wr(k + 0x50, 4, (-sm) & M32)
    d, o = m.find(k, K_SIZE)
    data = bytes(d[o:o + K_SIZE])
    path = f"{chr(drv)}:\\FD3CROP.BIN"
    if fsm.c_open_fail:
        return "A", fsm.err2, None, path
    st = "O"
    if fsm.c_write_fail is not None:
        st, data = "B", data[:fsm.c_write_fail * K_CHUNK]
    if fsm.c_close_fail and st == "O":
        st = "C"
    err = fsm.err2 if st != "O" else 0
    return st, err, data, path


def run_ref_c(m, txt, now, fsm, ver):
    """Spiegel eines Hook-Aufrufs (FD3SC). Rueckgabe dict(att, ds, data, path, cs, cdata, cpath, line)."""
    line = bytes(c for c in txt[:12].split(b"\0")[0])[:12] + b" "
    st, lvs = S.ref_lvs(m)
    line += st.encode()
    R = dict(att=False, ds=None, data=None, path=None, cs=None, cdata=None, cpath=None)
    p = S.ref_blk(m, lvs) if lvs else 0
    if p and not fsm.otm_fail:
        w2 = m.r32(p + S_OFF + 8)
        n = w2 & 0xFFFF
        pc = m.r32(p + F.B_PCNT)
        crs = (m.r32(p + B_CRW2) >> 16) & 0xFF
        skip = (n and m.r32(p + S_OFF + 4) == pc and (w2 >> 16) & 0xFF == ord("O") and crs in (ord("O"), ord("N"))) or \
               (n and (now - m.r32(p + S_OFF)) & M32 < GAP_MS)
        if not skip:
            R["att"] = True
            n = min(n + 1, 0xFFFF) if n < 0xFFFF else n
            m.wr(p + S_OFF, 4, now)
            m.wr(p + S_OFF + 8, 4, n | ord("S") << 16)
            if fsm.lv:
                m.wr(F.LVCNT, 4, m.r32(F.LVCNT) + 3)
            exp, _ = fsm.expect_status()
            drv, err, status = 0, 0, None
            if exp in "CD":
                drv = ord(exp)
                R["path"] = f"{exp}:\\FD3DIAG.TXT"
                if fsm.open_fail:
                    status, err = "A", fsm.err
                else:
                    R["data"] = ref_file_c(m, p, lvs, n, now, ver)
                    status = "O"
                    if fsm.write_fail is not None:
                        status = "B"
                        R["data"] = R["data"][:fsm.write_fail * S.LL]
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
            R["ds"] = status
            # zweite Datei (crop_step)
            cs, cerr = "X", 0
            if status in "OABC":
                m.wr(p + B_CRW2, 4, n | ord("S") << 16)
                cs, cerr, R["cdata"], R["cpath"] = ref_crop_write(m, p, lvs, drv, n, fsm)
            if cs == "O":
                ok = min((m.r32(p + B_CRW3) >> 16) + 1, 0xFFFF)
                m.wr(p + B_CRW3, 4, drv | ok << 16)
            elif cs not in "XNF":
                m.wr(p + B_CRW3, 4, drv | (m.r32(p + B_CRW3) & 0xFFFF0000))
            m.wr(p + B_CRW2, 4, n | ord(cs) << 16 | (cerr & 0xFF) << 24)
            R["cs"] = cs
    if st == "K":
        if not p:
            line += b"NO.MEM."
        else:
            d1, d2, _ = S.ref_d12(m, p)
            dg = F.ref_dg_views(m, p, lvs, d1, d2)
            sd, cr = [b"SD.NULL" if v == b"SD.----" else v for v in S.ref_sdviews(m, p)], ref_crviews(m, p)
            if R["att"]:
                line += ref_both(m, p)
            else:
                v = m.r32(p + F.B_VIEW)
                allv = dg + sd + cr
                if v >= len(allv):
                    v = 0
                line += allv[v]
                m.wr(p + F.B_VIEW, 4, 0 if v + 1 >= len(allv) else v + 1)
    R["line"] = line
    return R


class FSModelC(S.FSModel):
    def __init__(self, rnd, files=None, ver=b"1.64"):
        super().__init__(rnd, files)
        r = rnd.random
        self.write_fail = rnd.randrange(NL_C) if r() < 0.07 else None
        self.c_open_fail = r() < 0.08
        self.c_write_fail = rnd.randrange(K_SIZE // K_CHUNK) if r() < 0.08 else None
        self.c_close_fail = r() < 0.06
        self.err2 = rnd.choice((0x00, 0x14, 0x33, 0x1D, 0xFE))
        self.ver = ver


class SEmuC:
    def __init__(self, code, maps):
        from unicorn import Uc, UC_ARCH_ARM, UC_MODE_ARM, UC_PROT_READ, UC_PROT_EXEC, UC_PROT_ALL
        base = ROOT / "build/fwdc230b_dec_s62.bin"
        assert base.exists(), "build/fwdc230b_dec_s62.bin fehlt (python3 tools/build_all.py --only 62)"
        rom = bytearray(base.read_bytes()[:0x1000000])
        put = lambda a, b: rom.__setitem__(slice(a - ROM_BASE, a - ROM_BASE + len(b)), b)
        assert rom[S.HOOK - ROM_BASE:S.HOOK - ROM_BASE + 4] == S.bl(S.HOOK, FD3S_ADDR), "Basis 62: HMENS"
        put(FD3S_ADDR, b"\xff" * S.FD3S_SLOT)
        put(FD3S_ADDR, code)
        for a in S.FW.values():
            put(a, bytes.fromhex("1eff2fe1"))
        self.uc = uc = Uc(UC_ARCH_ARM, UC_MODE_ARM)
        uc.mem_map(ROM_BASE, 0x1000000, UC_PROT_READ | UC_PROT_EXEC)
        uc.mem_write(ROM_BASE, bytes(rom))
        uc.mem_map(0x40000000, 0x00600000, UC_PROT_ALL)
        uc.mem_map(e2.STK_LO, 0x110000, UC_PROT_ALL)
        for b0, sz in maps:
            uc.mem_map(b0, sz, UC_PROT_ALL)


def run_emu_c(se, m, txt, now, fsm, regs_seed, kaddr):
    from unicorn import UC_HOOK_CODE, UC_HOOK_MEM_WRITE
    from unicorn.arm_const import UC_ARM_REG_R0, UC_ARM_REG_SP, UC_ARM_REG_PC
    uc = se.uc
    SP0, FS_OBJ, H_BASE, WID = S.SP0, S.FS_OBJ, S.H_BASE, S.WID
    rnd = random.Random(regs_seed)
    for base, d in m.reg.items():
        uc.mem_write(base, bytes(d))
    uc.mem_write(S.APP_GRD, struct.pack("<I", 1 if fsm.app else 0))
    uc.mem_write(S.APP_OBJ, struct.pack("<I", S.APP_VT if fsm.app_vt else 0x02A64568))
    fsp = {"ok": FS_OBJ, "null": 0, "unal": FS_OBJ + 2, "vt": FS_OBJ, "high": 0xC0000000 - 0x10}[fsm.fs_kind]
    uc.mem_write(S.APP_OBJ + 0x10, struct.pack("<I", fsp))
    uc.mem_write(FS_OBJ, struct.pack("<I", S.FS_VT if fsm.fs_kind != "vt" else S.FS_VT + 4) + bytes(0x20))
    uc.mem_write(SP0 + 0xC, txt + b"\0" * 4)
    out = dict(text=[], log=[], fsdepth=[], writes=[], opens=[], closes=[])
    st = dict(h=None, pos=0, nwrite=0, path=None, dly=0, kind=None, hn=0)

    def ret(v):
        uc.reg_write(UC_ARM_REG_R0, v & M32)

    def on_code(u, a, size, _):
        r = [u.reg_read(UC_ARM_REG_R0 + k) for k in range(4)]
        sp = u.reg_read(UC_ARM_REG_SP)
        if a == S.FW["otm"]:
            if fsm.otm_fail:
                ret(0xFFFFFFFF)
            else:
                u.mem_write(r[0], struct.pack("<II", 0, now))
                ret(0)
        elif a == S.FW["dly"]:
            st["dly"] += 1
            if fsm.lv:
                c = struct.unpack("<I", bytes(u.mem_read(F.LVCNT, 4)))[0]
                u.mem_write(F.LVCNT, struct.pack("<I", (c + 3) & M32))
            ret(1)
        elif a in (S.FW["ready"], S.FW["wrok"]):
            assert r[0] == FS_OBJ
            dv = S.cstr(u, r[1])
            assert dv in (b"C:", b"D:"), dv
            out["fsdepth"].append(SP0 - sp)
            ready, wr = fsm.drv[dv[:1].decode()]
            ret(int(ready if a == S.FW["ready"] else wr))
        elif a == S.FW["open"]:
            assert r[0] == FS_OBJ and r[2] == 0 and st["h"] is None, "open: fs/Modus/schon offen"
            assert SP0 - 0x200 <= r[3] < SP0, f"&h {r[3]:#x}"
            path = S.cstr(u, r[1]).decode()
            out["opens"].append(path)
            out["fsdepth"].append(SP0 - sp)
            kind = "crop" if path.endswith("FD3CROP.BIN") else "diag"
            fail = fsm.c_open_fail if kind == "crop" else fsm.open_fail
            if fail:
                u.mem_write(FS_OBJ + 0x20, bytes([fsm.err2 if kind == "crop" else fsm.err]))
                ret(0)
            else:
                st["hn"] += 1
                h = H_BASE + 8 * st["hn"]
                u.mem_write(r[3], struct.pack("<I", h))
                st.update(h=h, pos=0, path=path, kind=kind, nwrite=0)
                fsm.files.setdefault(path, bytearray())
                u.mem_write(FS_OBJ + 0x20, b"\0")
                ret(1)
        elif a == S.FW["write"]:
            assert r[0] == FS_OBJ and r[1] == st["h"], "write: Handle"
            out["fsdepth"].append(SP0 - sp)
            if st["kind"] == "diag":
                assert r[3] == S.LL and SP0 - 0x200 <= r[2] and r[2] + S.LL <= SP0, f"diag-Puffer {r[2]:#x}"
                fail = fsm.write_fail
            else:
                assert r[3] == K_CHUNK and r[2] == kaddr + st["nwrite"] * K_CHUNK, f"crop-Puffer {r[2]:#x} n {r[3]}"
                fail = fsm.c_write_fail
            n_ = r[3]
            data = bytes(u.mem_read(r[2], n_))
            if fail is not None and st["nwrite"] == fail:
                u.mem_write(FS_OBJ + 0x20, bytes([fsm.err2 if st["kind"] == "crop" else fsm.err]))
                ret(0)
            else:
                f = fsm.files[st["path"]]
                p0 = st["pos"]
                if len(f) < p0 + n_:
                    f.extend(b"\0" * (p0 + n_ - len(f)))
                f[p0:p0 + n_] = data
                st["pos"] += n_
                ret(1)
            st["nwrite"] += 1
        elif a == S.FW["close"]:
            assert r[0] == FS_OBJ
            out["fsdepth"].append(SP0 - sp)
            out["closes"].append(r[1])
            if r[1] == 0:
                ret(0)
            else:
                assert r[1] == st["h"], "close mit fremdem Handle"
                fail = fsm.c_close_fail if st["kind"] == "crop" else fsm.close_fail
                st["h"] = None
                if fail:
                    u.mem_write(FS_OBJ + 0x20, bytes([fsm.err2 if st["kind"] == "crop" else fsm.err]))
                ret(0 if fail else 1)
        elif a == S.FW["set_text"]:
            out["text"].append((r[0], bytes(u.mem_read(r[1], 40)), sp))
    regs = [rnd.getrandbits(32) for _ in range(13)]
    regs[0], regs[1] = WID, SP0 + 0xC
    for k, v in enumerate(regs):
        uc.reg_write(UC_ARM_REG_R0 + k, v)
    uc.reg_write(UC_ARM_REG_SP, SP0)
    hs = [uc.hook_add(UC_HOOK_CODE, on_code, begin=a, end=a) for a in S.FW.values()]
    hs.append(uc.hook_add(UC_HOOK_MEM_WRITE, lambda u, acc, a, n, v, d: out["writes"].append((a, n))))
    cnt = [0]
    hs.append(uc.hook_add(UC_HOOK_CODE, lambda u, a, s_, d: cnt.__setitem__(0, cnt[0] + 1), begin=FD3S_ADDR,
                          end=FD3S_ADDR + S.FD3S_SLOT))
    uc.ctl_remove_cache(ROM_BASE, ROM_BASE + 0x1000000)
    uc.emu_start(S.HOOK, S.HOOK + 4, count=40_000_000)
    for h in hs:
        uc.hook_del(h)
    assert uc.reg_read(UC_ARM_REG_PC) == S.HOOK + 4 and uc.reg_read(UC_ARM_REG_SP) == SP0, "Ruecksprung/sp"
    assert [uc.reg_read(UC_ARM_REG_R0 + k) for k in range(4, 12)] == regs[4:12], "r4-r11"
    assert st["h"] is None, "Datei nicht geschlossen"
    out["insn"], out["dly"] = cnt[0], st["dly"]
    for base, d in m.reg.items():
        d[:] = bytes(uc.mem_read(base, len(d)))
    return out


def make_case_c(rnd, blk, kaddr):
    m = S.make_case(rnd, blk)
    m.add(kaddr, K_SIZE)
    k = rnd.random()
    if F.ptr_ok(blk, 4) and m.r32(blk) == F.BLK_MAGIC:
        if k < 0.75:                                       # gueltiger Dump-Block mit Zufallsinhalt
            d = m.reg[kaddr]
            d[:] = bytes(rnd.getrandbits(8) for _ in range(256)) * (K_SIZE // 256)
            for o, v in ((0, K_MAGIC), (4, kaddr), (8, K_SIZE)):
                m.wr(kaddr + o, 4, v)
            m.wr(blk + B_KPTR, 4, kaddr); m.wr(blk + B_KCHK, 4, kaddr ^ K_PTR_MAGIC)
            j = rnd.random()
            if j < 0.05: m.wr(kaddr, 4, K_MAGIC ^ 1)
            elif j < 0.1: m.wr(kaddr + 4, 4, kaddr + 4)
            elif j < 0.15: m.wr(kaddr + 8, 4, K_SIZE - 4)
            elif j < 0.2: m.wr(blk + B_KCHK, 4, kaddr)
        elif k < 0.85:
            m.wr(blk + B_KPTR, 4, rnd.getrandbits(32)); m.wr(blk + B_KCHK, 4, rnd.getrandbits(32))
        q = rnd.random()                                   # Crop-Status: frisch / ok / Fehler / Muell
        if q < 0.3:
            m.wr(blk + B_CRW2, 4, m.r32(blk + S_OFF + 8) & 0xFFFF | ord(rnd.choice("OOONABCX")) << 16 |
                 rnd.getrandbits(8) << 24)
            m.wr(blk + B_CRW3, 4, ord(rnd.choice("CD")) | rnd.getrandbits(16) << 16)
        elif q < 0.4:
            m.wr(blk + B_CRW2, 4, rnd.getrandbits(32)); m.wr(blk + B_CRW3, 4, rnd.getrandbits(32))
    return m


def check_writes_c(out, blk, kaddr):
    depth = 0
    for a, n in out["writes"]:
        if S.SP0 - 0x400 <= a < S.SP0:
            depth = max(depth, S.SP0 - a)
            continue
        ok = (a == blk + F.B_VIEW and n == 4) or (blk + S_OFF <= a and a + n <= blk + S_OFF + 16) or \
             (blk + B_CRW2 <= a and a + n <= blk + B_CRW2 + 8) or (kaddr + 0x40 <= a and a + n <= kaddr + 0x68)
        assert ok, f"FD3SC schreibt {a:#x} ({n})"
    return depth


def one_call_c(se, m, blk, kaddr, txt, now, fsm, seed, ver):
    m_ref = F.copy_mem(m)
    files_ref = {k: bytearray(v) for k, v in fsm.files.items()}
    R = run_ref_c(m_ref, txt, now, fsm, ver)
    out = run_emu_c(se, m, txt, now, fsm, seed, kaddr)
    assert len(out["text"]) == 1 and out["text"][0][0] == S.WID and out["text"][0][2] % 8 == 0, out["text"]
    got = out["text"][0][1].split(b"\0")[0]
    assert got == R["line"], (got, R["line"])
    assert set(got[got.index(b" "):]) <= s14.ALLOWED_CHARS, got
    for base, d in m.reg.items():
        if bytes(d) != bytes(m_ref.reg[base]):
            dif = next(i for i in range(len(d)) if d[i] != m_ref.reg[base][i])
            raise AssertionError(f"Speicher {base:#x}+{dif:#x} != Referenz ({R['ds']}/{R['cs']})")
    exp_opens = ([R["path"]] if R["ds"] in ("O", "A", "B", "C") else []) + \
                ([R["cpath"]] if R["cs"] in ("O", "A", "B", "C") else [])
    assert out["opens"] == exp_opens, (out["opens"], exp_opens)
    for path, data in ((R["path"], R["data"]), (R["cpath"], R["cdata"])):
        if path and data is not None:
            pre = files_ref.get(path, bytearray())
            exp = bytearray(pre)
            if len(exp) < len(data):
                exp.extend(b"\0" * (len(data) - len(exp)))
            exp[:len(data)] = data
            assert bytes(fsm.files[path]) == bytes(exp), f"Dateiinhalt {path} != Referenz"
    for path in set(fsm.files) - {R["path"], R["cpath"]}:
        assert fsm.files[path] == files_ref.get(path, bytearray()), f"{path} unerwartet veraendert"
    if R["att"]:
        assert out["dly"] == 1
    else:
        assert out["dly"] == 0 and not out["opens"]
    return R, out


def selftest_gui(code, n_rand, seed=1640):
    import re
    rnd = random.Random(seed)
    ver = b"1.64"
    res, stat, depths, fsd, insn, sample = [], {}, [], [], [], None
    for lay, blk, kaddr, maps in (("LOW", 0x40540000, 0x40548000, []),
                                  ("HE", 0xC0000000 - F.BLK_SIZE_F, 0xBFFF0100, [(0xBFFF0000, 0x10000)]),
                                  ("HT", 0xBFFF0000, 0xC0000000 - K_SIZE, [(0xBFFF0000, 0x10000)])):
        with F.layout("LOW", True), F.fastcfg():
            se = SEmuC(code, maps)
            se.uc.mem_write(0x02000164, ver)
            for i in range(n_rand):
                m = make_case_c(rnd, blk, kaddr)
                files = {} if rnd.random() < 0.5 else {
                    "C:\\FD3DIAG.TXT": bytearray(rnd.getrandbits(8) for _ in range(rnd.choice((0, 10, 2719, 2720, 2721, 5000)))),
                    "C:\\FD3CROP.BIN": bytearray(b"y" * rnd.choice((0, 100, K_SIZE, K_SIZE + 7))),
                    "D:\\FD3DIAG.TXT": bytearray(b"x" * rnd.choice((0, 100, 3000)))}
                fsm = FSModelC(rnd, files, ver)
                txt = rnd.choice((b"Ver:1.64\0", b"\0", b"Ver:1.64xxxxxxxxxx", b"V\0"))
                now = rnd.choice((0, 1999, 2000, 123456, 0xFFFFFF00, rnd.getrandbits(32)))
                R, out = one_call_c(se, m, blk, kaddr, txt, now, fsm, seed + i, ver)
                key = f"{R['ds']}/{R['cs']}" if R["att"] else "-"
                stat[key] = stat.get(key, 0) + 1
                depths.append(check_writes_c(out, blk, kaddr))
                fsd += out["fsdepth"]
                insn.append(out["insn"])
                tail = R["line"][R["line"].index(b" ") + 2:] if b" K" in R["line"] else b""
                if tail[:2] in (b"CR", b"SD") or re.fullmatch(rb"S[A-Z]/C.*", tail):
                    assert sum(1 for rx in CR_PATTERNS if re.fullmatch(rx, tail)) == 1, tail
                if R["cs"] == "O" and sample is None:
                    sample = R["cdata"]
                    assert sum(struct.unpack(f"<{K_SIZE // 4}I", sample)) & M32 == 0, "Summe"
            # Folgen
            nseq = 0
            for j in range(max(10, n_rand // 40)):
                m = make_case_c(random.Random(seed * 7 + j), blk, kaddr)
                L = F.L_LVS
                m.wr(s14.MGR_GUARD, 4, 1); m.wr(s14.MGR_LVS, 4, L); m.wr(L, 4, s14.LVS_VT)
                m.wr(L + F.OFF_PTR, 4, blk); m.wr(L + F.OFF_PCHK, 4, blk ^ F.PTR_MAGIC)
                for o, v in ((0, F.BLK_MAGIC), (4, blk), (8, F.BLK_SIZE_F)):
                    m.wr(blk + o, 4, v)
                for o in range(0, 16, 4):
                    m.wr(blk + S_OFF + o, 4, 0)
                m.wr(blk + B_CRW2, 4, 0); m.wr(blk + B_CRW3, 4, 0)
                for o, v in ((0, K_MAGIC), (4, kaddr), (8, K_SIZE)):
                    m.wr(kaddr + o, 4, v)
                m.wr(blk + B_KPTR, 4, kaddr); m.wr(blk + B_KCHK, 4, kaddr ^ K_PTR_MAGIC)
                fsm = FSModelC(random.Random(j), ver=ver)
                fsm.lv = fsm.otm_fail = fsm.open_fail = fsm.close_fail = fsm.c_open_fail = fsm.c_close_fail = False
                fsm.write_fail = fsm.c_write_fail = None
                fsm.app = fsm.app_vt = True
                fsm.fs_kind = "ok"
                fsm.drv = {"C": (True, True), "D": (False, False)}
                t0 = 1000 + j
                steps = ((0, 0, None, "O/O"),          # neu -> beide schreiben
                         (30, 0, None, "-"),           # Redraw
                         (5000, 0, None, "-"),         # nichts Neues
                         (5100, 1, "copen", "O/A"),    # neue Daten, FD3CROP.BIN open scheitert (Diagnose bleibt O)
                         (6000, 0, None, "-"),         # < 2 s
                         (8000, 0, None, "O/O"),       # ohne neue Daten erneut, weil FD3CROP fehlte
                         (11000, 1, "cwrite", "O/B"),  # write der 2. Datei scheitert
                         (14000, 0, "dopen", "A/O"),   # FD3DIAG open scheitert -> 2. Datei trotzdem (unabhaengig)
                         (17000, 0, None, "O/O"),
                         (20000, 1, "nodump", "O/N"),  # Dump-Block ungueltig -> N, Diagnose O
                         (23000, 0, None, "-"),        # O/N gilt als fertig
                         (26000, 1, "card", "M/X"),    # keine Karte -> 2. Datei nicht versucht
                         (29000, 0, "cclose", "O/C"))  # Dump wieder gueltig, close der 2. Datei scheitert
                for dt, change, fail, e in steps:
                    if change:
                        m.wr(blk + F.B_PCNT, 4, m.r32(blk + F.B_PCNT) + 1)
                    fsm.c_open_fail, fsm.open_fail = fail == "copen", fail == "dopen"
                    fsm.c_write_fail = 3 if fail == "cwrite" else None
                    fsm.c_close_fail = fail == "cclose"
                    fsm.drv["C"] = (fail != "card", True)
                    m.wr(blk + B_KCHK, 4, (kaddr ^ K_PTR_MAGIC) ^ (1 if fail == "nodump" else 0))
                    R, out = one_call_c(se, m, blk, kaddr, b"Ver:1.64\0", t0 + dt, fsm, 99 + j, ver)
                    got = f"{R['ds']}/{R['cs']}" if R["att"] else "-"
                    assert got == e, (dt, got, e)
                nseq += 1
            res.append(f"{lay} (Block {blk:#010x}, Dump {kaddr:#010x}): {n_rand} Zufallsfaelle + {nseq} Folgen == Referenz")
    return res, stat, max(depths), max(fsd), max(insn), sample


def selftest_groups():
    sys.path.insert(0, str(ROOT / "tools"))
    import apply_patch as ap
    import build_all as ba
    ok64, ok62 = ba.STAGES["64"][2].split(","), ba.STAGES["62"][2].split(",")
    assert not ap.check_groups(ok64), ap.check_groups(ok64)
    sw = {"FD3CF": "FD3CG", "FD3S": "FD3SC"}
    assert [sw.get(x, x) for x in ok62 if not x.startswith("V")] == [x for x in ok64 if not x.startswith("V")], \
        "64 = 62 mit FD3CG statt FD3CF und FD3SC statt FD3S"
    bad = {"FD3SC ohne FD3CG": [x if x != "FD3CG" else "FD3CF" for x in ok64],
           "FD3S mit FD3CG": [x if x != "FD3SC" else "FD3S" for x in ok64] ,
           "FD3S + FD3SC": ok64 + ["FD3S"], "FD3CF + FD3CG": ok64 + ["FD3CF"],
           "FD3CG ohne FD3M": [x for x in ok64 if x != "FD3M"], "FD3CG mit EYE2C3": [x if x != "EYE2C4" else "EYE2C3" for x in ok64],
           "HMENS ohne FD3S/FD3SC": [x for x in ok64 if x != "FD3SC"],
           "64 mit Version 62": [x for x in ok64 if not x.startswith("V")] + ["VN62A", "VN62B", "V62A", "V62B", "VN64A"]}
    for k, lst in bad.items():
        assert ap.check_groups(lst), f"nicht abgewiesen: {k}"
    return f"apply_patch-Gruppen: 64 gueltig, {len(bad)} Negativfaelle abgewiesen ({', '.join(bad)})"


def image_diff():
    out, bad = [], 0
    V = [(0x0200011C, 0x0200011D), (0x02000166, 0x02000168), (0x020001F0, 0x020001F4), (0x0202001C, 0x0202001D),
         (0x02020066, 0x02020068)]
    for tag, base, allowed in (("s64", "s62", V + [(FD3C_ADDR, FD3C_ADDR + F.SLOTS[FD3C_ADDR]),
                                                   (FD3S_ADDR, FD3S_ADDR + S.FD3S_SLOT)]),
                               ("s13r65", "s13r51", V), ("s13r65", "s13r63", V)):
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
    # Stufe-15-/B&W-Caves und lvs+0x83B0..C7 (gesperrt): bytegleich 62; Hooks/Caves ausser den zwei Slots gleich
    a = (ROOT / "build/fwdc230b_dec_s62.bin").read_bytes()
    b = (ROOT / "build/fwdc230b_dec_s64.bin").read_bytes()
    assert a[0x02AA2000 - ROM_BASE:0x02AA8000 - ROM_BASE] == b[0x02AA2000 - ROM_BASE:0x02AA8000 - ROM_BASE]
    return out, bad


def write_sample(res, path):
    """Beispiel-FD3CROP.BIN aus einer Emulator-Sitzung (BioID-Gesicht, FD3CG) + GUI-Kopf wie FD3SC."""
    import numpy as np
    with F.layout("LOW", True), F.fastcfg():
        rnd = random.Random(4242)
        nr = np.random.default_rng(4242)
        ek = F.Emu(res, "FD3CG")
        L = F.L_LVS
        scn = F.FScene(rnd, nr, geom=e2.GEOMS[1], iod_fd=18, face=812, jit=0.03)
        state = [0] * 6
        S_, D_ = e2.fresh_words(rnd)
        lvc, t, keep = 1000, 50000, None
        for fr in range(70):
            b = scn.build(state, S_, D_, off_e=0.2, lvcnt=lvc)
            e2.caller_frame(b["mem"], scn.g)
            m = b["mem"]
            if keep:
                m.reg[F.HEAP][:] = keep[0]
                m.wr(L + F.OFF_PTR, 4, keep[1]); m.wr(L + F.OFF_PCHK, 4, keep[1] ^ F.PTR_MAGIC)
                if fr == 1:
                    m.wr(keep[1] + F.B_PCNT, 4, 60)
            st = run_producer_k(ek, dict(mem=m, planes=b["planes"], regs=e2.init_regs(dict(g=scn.g, midx=scn.midx), rnd)),
                                KOS(F.otm_seq_default(rnd, t, n=24), tick=50))
            assert not st["errors"], st["errors"][:3]
            keep = (bytes(m.reg[F.HEAP]), m.r32(L + F.OFF_PTR))
            state = [m.r32(L + s13.STATE_OFF + 4 * k) for k in range(6)]
            lvc += 4
            t += 65
            scn.step_motion(0.2)
            if fr % 7 == 3:
                scn.blank_face = not getattr(scn, "blank_face", False)   # zeitweise kein Gesicht im Bild -> 'C'
        blk = keep[1]
        m.wr(blk + S_OFF, 4, t + 20000)
        fsm = type("X", (), dict(ver=b"1.64", c_open_fail=False, c_write_fail=None, c_close_fail=False, err2=0))()
        cs, _, data, _ = ref_crop_write(m, blk, L, ord("C"), 1, fsm)
        assert cs == "O"
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        Path(path).write_bytes(data)
        return f"Beispiel {path}: {len(data)} B, pcnt {m.r32(blk + F.B_PCNT)}"


def main():
    ap = argparse.ArgumentParser()
    for o in ("--entries", "--check", "--quick", "--diff", "--fds", "--gui"):
        ap.add_argument(o, action="store_true")
    ap.add_argument("--sample", help="Beispiel FD3CROP.BIN aus dem Emulator schreiben (Pfad)")
    a = ap.parse_args()
    if a.diff:
        out, bad = image_diff()
        print("\n".join(out))
        return 1 if bad else 0
    res, icg, isc = build()
    ver = version_entries()
    if a.entries:
        for k, v in res.items():
            addr, code, desc = v
            print(f'    "{k}": (0x{addr:08X}, b"\\xff"*{len(code)}, bytes.fromhex("{code.hex()}"),\n             "{desc}"),')
        for k, (addr, o, n, d) in ver.items():
            blq = lambda x: 'b"' + "".join(f"\\x{c:02x}" if c < 0x20 or c > 0x7e else chr(c) for c in x) + '"'
            print(f'    "{k}": (0x{addr:08X}, {blq(o)}, {blq(n)}, "{d}"),')
        return 0
    if a.check:
        sys.path.insert(0, str(ROOT / "tools"))
        from apply_patch import PATCHES
        bad = 0
        items = {k: (v[0], b"\xff" * len(v[1]), v[1]) for k, v in res.items()}
        items.update({k: (x[0], x[1], x[2]) for k, x in ver.items()})
        for k, (addr, orig, code) in items.items():
            p = PATCHES.get(k)
            ok = p is not None and p[0] == addr and p[1] == orig and p[2] == code
            print(f"{k:7} {'OK' if ok else 'MISMATCH'}")
            bad += not ok
        return 1 if bad else 0
    t0 = time.time()
    print(f"FD3CG: {len(res['FD3CG'][1])} B @ {FD3C_ADDR:#x} (Slot bis {FD3C_ADDR + F.SLOTS[FD3C_ADDR]:#x}), "
          f"{icg['insn']} Instruktionen, max sub sp {icg['max_sub']}, extern {[hex(x) for x in icg['ext']]}")
    print(f"FD3SC: {len(res['FD3SC'][1])} B @ {FD3S_ADDR:#x}, {isc['insn']} Instruktionen, max sub sp {isc['maxsub']}, "
          f"extern {[hex(x) for x in isc['ext']]}")
    if not a.gui:
        resf, info = F.build()
        F._SYM.update(info["FD3CT"]["sym"])
        resall = register_blob(resf, res)
        tot, dmax, dmax_ov, out = run_fds_tests(resall, a.quick)
        print(f"FDS (FD3CG vs FD3CF + Dump-Referenz): {tot} Producer-Laeufe; Mehraufwand je FD-Ergebnis max {dmax} Insn, "
              f"mit Uebersicht/Anlegen max {dmax_ov} Insn")
        print("\n".join(out))
        if a.sample:
            print("  " + write_sample(resall, a.sample))
    if not a.fds:
        with F.layout("LOW", True), F.fastcfg():
            lines, stat, depth, fsd, insn, sample = selftest_gui(res["FD3SC"][1], 100 if a.quick else 1000)
        for x in lines:
            print("  " + x)
        print(f"  Status FD3DIAG/FD3CROP (Zufall): {dict(sorted(stat.items()))}")
        print(f"  Stack: max {depth} B unter dem Hook-sp; bei Datei-API-Aufrufen max {fsd} B (1.62/FUN_025d671c: "
              f"{S.FS_DEPTH_FW} B); Instruktionen je Aufruf max {insn}")
        assert fsd <= S.FS_DEPTH_FW, f"Datei-API tiefer als 1.62 ({fsd} > {S.FS_DEPTH_FW})"
        assert depth <= 320, depth
        need = {"O/O", "O/A", "O/B", "O/C", "O/N", "A/O", "M/X", "P/X", "F/X", "L/X", "-"}
        assert need <= set(stat), f"nicht alle Status getroffen {sorted(need - set(stat))}"
        print("  " + selftest_groups())
    print(f"Selbsttests 1.64 OK ({time.time() - t0:.0f} s)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
