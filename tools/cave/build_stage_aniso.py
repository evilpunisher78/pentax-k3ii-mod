#!/usr/bin/env python3
"""
build_stage_aniso.py — Stufe 1.66 (Rueckweg 1.67): 1.64 + anamorphe Abtastung der Gesichtskopie.
Notiz: notes/stage_fd3.md Abschnitt 20.

  FD3CA  C-Blob 0x02AAD000 (Slot wie FD3CG; tools/fd3/fd3_glue.c -DFD3_ANISO=1 auf den FD3CG-Schaltern, eye_aniso.c):
         Kopie mit getrennten Schrittweiten sx (Spalten, aus der Boxbreite wie 1.60) und sy = sx*rq10/1024 (rq10 =
         Bildzeilen je Bildspalte gleicher Szenenlaenge aus der FD-Geometrie), Mittelung 4 x 2 Stichproben je Kopiepixel,
         Ruecktransformation je Achse, Q-Augenboxen je Achse, Groessengrenzen in Szeneneinheiten; Dump Layout 2.
  FD3SC  unveraendert (bytegleich 1.64, Slot 0x02AE0000). Hooks unveraendert.

  PYTHONPATH=build/pytools:build/pylib python3 tools/cave/build_stage_aniso.py [--quick|--entries|--check|--diff|--gui]
Image 66 = Stufe 64 mit FD3CA statt FD3CG + Version 1.66; 13r67 = Stufe 13 mit Version 1.67.
"""
import argparse, ctypes, math, random, struct, subprocess, sys, tempfile, time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT / "tools/cave"))
sys.path.insert(0, str(ROOT / "tools/fd3"))
import build_stage_fd3 as F                     # noqa: E402
import build_stage_sdlog as S                   # noqa: E402
import build_stage_crop as C                    # noqa: E402
import build_stage_eye2 as e2                   # noqa: E402
import build_stage13 as s13                     # noqa: E402

ROM_BASE, M32 = 0x02000000, 0xFFFFFFFF
FD3C_ADDR, FD3S_ADDR = F.FD3C_ADDR, S.FD3S_ADDR
EA_AVGX, EA_AVGY = 4, 2                         # Mittelung (notes/stage_fd3.md 20.4, tools/fd3/bench_aniso.py)
EA_RQ_MIN, EA_RQ_MAX = 64, 4096
K_LAYOUT_A = 2
LIM_INS_A = 400_000                             # Deckel Producer je FD-Ergebnis ohne Eichlauf (1.64: 300 000)
VERSIONS = {66: "fd3 1.64 + anamorphe Abtastung sx/sy (FD3CA)", 67: "Rollback 13r nach Stufe 1.66"}
DESC_CA = ("C-Blob fd3 1.66 (zig, fd3_glue.c -DFD3_DIAG=1 -DFD3_HIRAM=1 -DFD3_FAST=1 -DFD3_CROP=1 -DFD3_ANISO=1 "
           "-DEA_AVGX=4 -DEA_AVGY=2, eye_aniso.c): wie FD3CG, aber Kopie anisotrop (sx aus der Boxbreite, sy = sx*rq10/1024 "
           "aus der FD-Geometrie, Mittel 4x2 Stichproben), Ruecktransformation und Q-Augenboxen je Achse, Groessengrenzen "
           "in Szeneneinheiten, Dump Layout 2; Sprungtabelle 0x02AAD000; schliesst FD3C/FD3CT/FD3CD/FD3CH/FD3CF/FD3CG aus")


# ---------------------------------------------------------------------------
# Bau
# ---------------------------------------------------------------------------
def ca_defines():
    return C.cg_defines() + ["-DFD3_ANISO=1", f"-DEA_AVGX={EA_AVGX}", f"-DEA_AVGY={EA_AVGY}"]


def build_ca():
    v = e2.zig("version", capture=True).stdout.strip()
    assert v == F.ZIG_VERSION, f"zig {v} != {F.ZIG_VERSION}"
    td = Path(tempfile.mkdtemp())
    elf = td / "fd3ca.elf"
    e2.zig("cc", *F.CFLAGS, *ca_defines(), "-I", str(F.FD3_DIR), str(F.FD3_DIR / "fd3_glue.c"), "-o", str(elf),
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
    return body[".text"], body[".model"], sym, sym["__fd3_code_end"]


def build():
    img = (ROOT / "build/fwdc230b_dec.bin").read_bytes()
    rd = lambda a, n: img[a - ROM_BASE:a - ROM_BASE + n]
    S.fw_facts(img)
    F.fw_facts(rd)
    code, mdl, sym, cend = build_ca()
    assert len(code) <= F.SLOTS[FD3C_ADDR] and FD3C_ADDR + len(code) <= F.FD3M_ADDR, f"FD3CA {len(code)} > Slot"
    assert rd(FD3C_ADDR, len(code)) == b"\xff" * len(code)
    sys.path.insert(0, str(ROOT / "tools"))
    from apply_patch import PATCHES
    assert PATCHES["FD3M"][2] == mdl and PATCHES["FD3M"][0] == C.MODEL_ADDR, "Modell != FD3M"
    info = audit_blob_a(code, cend)
    info["sym"] = sym
    scode, _ssym = C.build_sc()
    assert scode == PATCHES["FD3SC"][2], "FD3SC nicht bytegleich 1.64"
    # gesperrte Bereiche: Cave 0x02AA2000..0x02AA7FFF wird nicht beruehrt (Slot 0x02AAD000..)
    assert not (FD3C_ADDR < 0x02AA8000 and FD3C_ADDR + len(code) > 0x02AA2000)
    return {"FD3CA": (FD3C_ADDR, code, DESC_CA)}, info


def audit_blob_a(code, cend):
    """Wie F.audit_blob (fast=1), aber Aufruf-Erkennung ueber das L-Bit des B/BL-Worts statt ueber den Mnemonic-Praefix
    'bl' (F.audit_blob haelt ein bedingtes 'blt'/'ble'/'bls'/'blo' faelschlich fuer einen Aufruf -> Schein-Rekursion
    bei FD3CA, fd3_pre+0x1624 'blt'). Gleiche Verbote/Allowlist/Grenzen."""
    import bisect
    from capstone import Cs, CS_ARCH_ARM, CS_MODE_ARM
    md = Cs(CS_ARCH_ARM, CS_MODE_ARM)
    end = FD3C_ADDR + len(code)
    blk = code[:cend - FD3C_ADDR]
    ins = list(md.disasm(blk, FD3C_ADDR))
    assert sum(i.size for i in ins) == len(blk), "nicht disassemblierbar"
    isbl = lambda i: (int.from_bytes(i.bytes, "little") >> 24) & 1 == 1
    ext, starts, max_sub, n = set(), {FD3C_ADDR + 4 * k for k in range(8)}, 0, 0
    for i in ins:
        n += 1
        m, o = i.mnemonic, i.op_str
        assert not m.startswith(("mrc", "mcr", "mrs", "msr", "cps", "svc", "udiv", "sdiv", "smc", "wfi", "wfe",
                                 "ldrex", "strex", "swp", "bkpt", "udf", "vmrs", "vmsr")), f"{i.address:#x} {m}"
        assert not m.startswith("v"), f"VFP/NEON {i.address:#x} {m} {o}"
        if m.startswith(("bx", "blx")) and not o.startswith("#"):
            assert m.startswith("bx") and o == "lr", f"indirekter Sprung {i.address:#x} {m} {o}"
        if m.startswith("b") and o.startswith("#"):
            t = int(o[1:], 16)
            if not FD3C_ADDR <= t < end:
                assert m in ("bl", "b") and t in F.C_ALLOW[0] and t != F.EYE2C_ADDR, f"Ziel ausserhalb {i.address:#x} {m} {o}"
                ext.add(t)
            elif isbl(i) or (m == "b" and i.address < FD3C_ADDR + 32):    # Aufruf bzw. Sprungtabelle
                starts.add(t)
        if "pc" in o.replace("pc}", "") and m not in ("pop", "ldm") and not m.startswith("b"):
            assert m == "ldr" and "[pc" in o, f"pc-relativ {i.address:#x} {m} {o}"
            t = i.address + 8 + int(o.split("#")[1].rstrip("]"), 0)
            assert cend <= t < end, f"Literal im Code {i.address:#x}"
        if m == "sub" and o.startswith("sp, sp, #"):
            max_sub = max(max_sub, int(o.split("#")[1], 0))
    st = sorted(starts)
    calls = {}
    for i in ins:
        if (i.mnemonic == "b" or (i.mnemonic.startswith("b") and isbl(i))) and i.op_str.startswith("#"):
            t = int(i.op_str[1:], 16)
            if FD3C_ADDR <= t < end and (isbl(i) or t in starts):
                f = st[bisect.bisect_right(st, i.address) - 1]
                if t != f:
                    calls.setdefault(f, set()).add(t)
    seen, stack = set(), set()

    def dfs(f):
        assert f not in stack, f"Rekursion ueber {f:#x}"
        if f in seen:
            return
        stack.add(f)
        for t in calls.get(f, ()):
            if t in starts:
                dfs(t)
        stack.discard(f)
        seen.add(f)
    for s0 in sorted(starts):
        dfs(s0)
    assert max_sub <= 1024, f"sub sp {max_sub}"
    need = {F.FW_OTM, F.FW_INVAL, F.FW_MALLOC, F.FW_SET_TEXT}
    assert need <= ext <= F.C_ALLOW[0] - {F.EYE2C_ADDR}, f"externe Aufrufe {sorted(map(hex, ext))}"
    return dict(insn=n, ext=sorted(ext), max_sub=max_sub, funcs=len(starts), code_bytes=cend - FD3C_ADDR,
                data_bytes=end - cend)


def version_entries():
    out = {}
    for n, d in VERSIONS.items():
        out[f"VN{n}A"] = (0x0200011C, b"\x0c", bytes([n]), f"Binaeres Versionsfeld KopieA: 1.{n} ({d})")
        out[f"VN{n}B"] = (0x0202001C, b"\x0c", bytes([n]), f"Binaeres Versionsfeld KopieB: 1.{n}")
        out[f"V{n}A"] = (0x02000166, b"12", str(n).encode(), f"ASCII KopieA: Menue 'Ver:1.{n}'")
        out[f"V{n}B"] = (0x02020066, b"12", str(n).encode(), f"ASCII KopieB: 1.{n}")
    return out


# ===========================================================================
# Unabhaengige Python-Referenz der 1.66-Teile (Rest: build_stage_fd3/build_stage_crop)
# ===========================================================================
_ALIB = None


def host_aniso_lib():
    """eye_aniso.c (Host-gcc, gleiche Schalter wie FD3CA) — nur fuer die Suche auf der fertigen Kopie."""
    global _ALIB
    if _ALIB is None:
        import fd3_host
        td = Path(tempfile.mkdtemp())
        so = td / "ea.so"
        subprocess.check_call(["gcc", "-O2", "-std=c99", "-Wall", "-shared", "-fPIC", f'-DEM_MODEL="{F.EM_MODEL}"',
                               f"-DEZ_N={F.FAST_N}", f"-DEA_AVGX={EA_AVGX}", f"-DEA_AVGY={EA_AVGY}", "-I", str(F.FD3_DIR),
                               "-o", str(so), str(F.FD3_DIR / "fd3_aniso_all.c")])
        lib = ctypes.CDLL(str(so))
        src = (F.FD3_DIR / "eye_fast.c").read_text()
        fields, dflt = fd3_host.c_struct(src, "ez_params", "EZ_DEFAULTS", fd3_host.Lib._model_defs(str(F.EM_MODEL)))
        P = type("EZP", (ctypes.Structure,), {"_fields_": [(f, ctypes.c_int32) for f in fields]})
        _ALIB = (lib, fields, dflt, P)
    return _ALIB


def host_aniso_search(cb, g4, box):
    lib, fields, dflt, P = host_aniso_lib()
    p = dict(dflt, np=F.FAST_NP, ex_q8=123, ey_q8=65, uq_q8=64, ntp=F.FAST_NTREE, nte=F.FAST_NTREE,
             conf_thr=F.FAST_CONF, iodn=F.FAST_IODN, cy_q8=F.FAST_CYQ8)
    PP = P(*[p[f] for f in fields])
    buf = ctypes.create_string_buffer(bytes(cb), F.FAST_N * F.FAST_N)
    geo = (ctypes.c_int32 * 4)(*g4)
    fb = (ctypes.c_int32 * 4)(*box)
    out = (ctypes.c_int32 * 8)()
    ce = (ctypes.c_int32 * 4)()
    st = lib.eye_aniso_search(buf, geo, fb, out, ctypes.byref(PP), ce)
    return st, [tuple(out[4 * k:4 * k + 4]) for k in range(2)], list(ce)


def ref_rq10(f):
    """Bildzeilen je Bildspalte gleicher Szenenlaenge (Q10) aus der FD-Geometrie, u32 wie im C."""
    ga = (f["vd"] * (f["cH"] - 1) * (f["fdW"] - 1)) & M32
    gb = (f["hd"] * (f["cW"] - 1) * (f["fdH"] - 1)) & M32
    return ((((ga << 10) & M32) + (gb >> 1)) & M32) // gb


def ref_geom_a(box, rq):
    x, y, w, h = box
    sx = max(256, (2 * w * 64 + F.FAST_IODN - 1) // F.FAST_IODN)
    rq = min(max(rq, EA_RQ_MIN), EA_RQ_MAX)
    sy = (sx * rq + 512) >> 10
    mx, my = (x << 8) + w * 123, (y << 8) + h * 65
    return mx - (F.FAST_N >> 1) * sx, my - ((F.FAST_N * F.FAST_CYQ8) >> 8) * sy, sx, sy


def _axis(o, s, n, lim, N=64):
    """Stichprobenraster einer Achse: (erste Stichprobe je Kopie-Index, Abstand d)."""
    d = 0 if n == 1 else ((s >> 1) >> 8 if n == 2 else (s >> 2) >> 8)
    if (n - 1) * d > lim:
        d = 0
    sub = 0 if n == 1 else (s >> 2 if n == 2 else (3 * s) >> 3)
    hi = lim - (n - 1) * d
    return [min(max((o + k * s + (s >> 1) - sub) >> 8, 0), hi) for k in range(N)], d


def ref_copy_a(plane, off, stride, W, H, g4):
    import numpy as np
    x0, y0, sx, sy = g4
    cols, dx = _axis(x0, sx, EA_AVGX, W - 1)
    rows, dy = _axis(y0, sy, EA_AVGY, H - 1)
    pl = plane.reshape(-1).astype(np.int64)
    acc = np.zeros((64, 64), np.int64)
    for ty in range(EA_AVGY):
        for tx in range(EA_AVGX):
            idx = off + (np.array(rows, np.int64)[:, None] + ty * dy) * stride + (np.array(cols, np.int64)[None, :] + tx * dx)
            acc += pl[idx]
    n = EA_AVGX * EA_AVGY
    out = (acc + n // 2) >> {1: 0, 2: 1, 4: 2, 8: 3}[n]
    return out.astype(np.uint8).tobytes(), cols, dx, rows, dy


def ref_locate_a(m, ctx, f_out, os_, planes, inval_log):
    """Spiegel von locate() 1.66 (FD3_ANISO), sonst wie F.ref_locate."""
    _ds, lvs = F._ds, ctx["lvs"]
    r, f = F.ref_geo(m, lvs)
    f_out.update(f or {})
    f = f_out
    if r: return r, None, None
    fds = f["fds"]
    fdls = m.r32(fds + 0x20)
    if not F.ptr_ok(fdls, 0x30): return _ds("Q", 2, fdls), None, None
    cnt = m.r32(fdls + 0x28)
    if cnt > 16 or ctx["midx"] >= cnt: return _ds("K", 1), None, None
    raw = m.r32(fds + 0x4c)
    if not F.ptr_ok(raw, 16 * 0x60): return _ds("Q", 3, raw), None, None
    e = raw + ctx["midx"] * 0x60
    rec = ctx["rec"]
    if m.r32(e + 0x4c) != m.r32(rec + 0x14): return _ds("K", 2), None, None
    x8, y8, w8, h8 = F.s32(m.r32(e)), F.s32(m.r32(e + 4)), m.r32(e + 8), m.r32(e + 12)
    QW, QH, fdW, fdH = f["QW"], f["QH"], f["fdW"], f["fdH"]
    q_of = F.q_of
    if (q_of(max(x8, 0), QW, fdW), q_of(max(y8, 0), QH, fdH), q_of(w8, QW, fdW), q_of(h8, QH, fdH)) != \
            tuple(m.r32(rec + 4 * k) for k in range(4)):
        return _ds("K", 3), None, None
    if not (0 < w8 <= 480 * 256 and 0 < h8 <= 480 * 256 and -480 * 256 <= x8 <= 480 * 256 and -480 * 256 <= y8 <= 480 * 256):
        return _ds("K", 4), None, None
    cx8 = F.fd2img(x8 + (w8 >> 1), fdW, f["hd"], f["offX"], f["cW"])
    cy8 = F.fd2img(y8 + (h8 >> 1), fdH, f["vd"], f["offY"], f["cH"])
    sx8 = f["hd"] * ((w8 * (f["cW"] - 1)) // (fdW - 1))
    sy8 = f["vd"] * ((h8 * (f["cH"] - 1)) // (fdH - 1))
    bw, bh = (sx8 + 128) >> 8, (sy8 + 128) >> 8
    bx, by = (cx8 - bw * 128 + 128) >> 8, (cy8 - bh * 128 + 128) >> 8
    f["box"] = (bx, by, bw, bh)
    rq = ref_rq10(f)
    f["rq"] = rq
    if not EA_RQ_MIN <= rq <= EA_RQ_MAX: return _ds("G", 2, rq), None, None
    heq = ((bh << 10) + (rq >> 1)) // rq
    if min(bw, heq) < F.FW_MIN: return "S", None, None
    if max(bw, heq) > F.FW_MAX: return "L", None, None
    if bx + bw <= 0 or by + bh <= 0 or bx >= f["W"] or by >= f["H"]: return "B", None, None
    box = (bx, by, bw, bh)
    g4 = ref_geom_a(box, rq)
    r = F.ref_frame_open(m, lvs, f, os_)
    if r: return r, None, None
    F._DS["loc"] = True
    off = f["img"] - f["buf"]
    cb, cols, dx, rows, dy = ref_copy_a(planes[f["buf"]], off, f["stride"], f["W"], f["H"], g4)
    xa, xb = cols[0], cols[-1] + (EA_AVGX - 1) * dx + 1
    prev = -1
    for y0 in rows:
        for t in range(EA_AVGY):
            y = y0 + t * dy
            if y != prev:
                F.ref_inval(f, xa, y, xb, y + 1, inval_log)
                prev = y
    b = m.r32(lvs + F.OFF_PTR)
    for i in range(0, len(cb), 4):
        m.wr(b + F.CBUF_OFF + i, 4, struct.unpack_from("<I", cb, i)[0])
    f["geo"], f["sy"], f["cb"] = g4[:3], g4[3], cb
    r = F.ref_frame_close(m, lvs, f, os_)
    if r: return r, None, None
    st, eyes, ce = host_aniso_search(cb, g4, box)
    f["eyes"], f["el"], f["ce"] = eyes, st, ce
    flat = st == 2 and (F.ref_contrast_cp(cb, ce, 0) < F.CMIN or F.ref_contrast_cp(cb, ce, 1) < F.CMIN)
    rc, t2 = os_.get_otm()
    if rc == 0:
        F._DS["cm"] = (t2 - f["t1"]) & M32
    if st != 2: return "C", None, None
    if flat: return "F", None, None
    q, fq = [], []
    for k in range(2):
        X8, Y8 = eyes[k][0] << 4, eyes[k][1] << 4
        if X8 < 0 or Y8 < 0 or X8 >= f["W"] << 8 or Y8 >= f["H"] << 8: return "B", None, None
        u8 = F.img2fd(X8, fdW, f["hd"], f["offX"], f["cW"])
        v8 = F.img2fd(Y8, fdH, f["vd"], f["offY"], f["cH"])
        if u8 < 0 or v8 < 0 or u8 >= fdW << 8 or v8 >= fdH << 8: return "B", None, None
        fq += [u8, v8]
        q += [((u8 * QW + (fdW << 7)) & M32) // (fdW << 8), ((v8 * QH + (fdH << 7)) & M32) // (fdH << 8)]
    f["fq"] = fq
    return "A", q, eyes


def ref_kbox(f, q, swap):
    """1.66: Q-Augenboxen je Achse (Quadrat in FD-Pixeln). Rueckgabe (kx, ky) oder None (-> 'B')."""
    fq = f["fq"]
    kf = (abs(fq[2] - fq[0]) + abs(fq[3] - fq[1])) >> 2
    kx = max(1, ((kf * f["QW"] + (f["fdW"] << 7)) & M32) // (f["fdW"] << 8))
    ky = max(1, ((kf * f["QH"] + (f["fdH"] << 7)) & M32) // (f["fdH"] << 8))
    s1 = (q[2], q[3]) if swap else (q[0], q[1])
    s2 = (q[0], q[1]) if swap else (q[2], q[3])
    kx, ky = min(kx, s1[0], s2[0]), min(ky, s1[1], s2[1])
    return (kx, ky, s1, s2) if kx >= 1 and ky >= 1 else None


_ORIG_REF_PRE = F.ref_pre


def ref_pre_a(m, ctx, os_, planes, track, inval_log, diag=False):
    """F.ref_pre mit ref_locate_a; danach die Q-Augenboxen des Record-Kopie je Achse neu (Grund 'B' ist bei 1.64/1.66
    identisch: beide scheitern genau dann, wenn eine Q-Koordinate der Augen 0 ist)."""
    assert not track
    rp, info = _ORIG_REF_PRE(m, ctx, os_, planes, track, inval_log, diag=diag)
    if info.get("subst"):
        f, b = info["f"], info["blk"]
        kb = ref_kbox(f, info["q"], info["swap"])
        assert kb is not None, "B-Bedingung 1.64 != 1.66"
        kx, ky, s1, s2 = kb
        for base, (sx, sy) in ((0x1c, s1), (0x2c, s2)):
            m.wr(b + F.B_REC + base, 4, sx - kx); m.wr(b + F.B_REC + base + 4, 4, sy - ky)
            m.wr(b + F.B_REC + base + 8, 4, 2 * kx); m.wr(b + F.B_REC + base + 12, 4, 2 * ky)
        info["kxy"] = (kx, ky)
    return rp, info


_ORIG_REF_SLOT = C.ref_slot
_AX = {}


def ref_slot_a(d, base, kind, mi, ctx, info, r0, q0, pcnt, blkv):
    """C.ref_slot + Layout-2-Felder (+0x190 sy, +0x194 rq10, +0x198 Mittelung, +0x19c Q-Augenbox-Halbe)."""
    _ORIG_REF_SLOT(d, base, kind, mi, ctx, info, r0, q0, pcnt, blkv)
    f = info["f"]
    W = lambda o, v: C._w(d, base + o, v)
    W(0x190, f["sy"]); W(0x194, f["rq"]); W(0x198, EA_AVGX | EA_AVGY << 8)
    rm, blk = _AX["rm"], info["blk"]
    W(0x19c, ((rm.r32(blk + F.B_REC + 0x24) >> 1) | (rm.r32(blk + F.B_REC + 0x28) >> 1) << 16) if blkv["subst"] else 0)


class aniso_ref:
    """Referenz auf 1.66 umstellen (Monkeypatch in build_stage_fd3/build_stage_crop), am Ende zuruecksetzen."""
    def __enter__(self):
        self.old = (F.ref_locate, F.ref_pre, C.ref_slot, C.K_LAYOUT)
        F.ref_locate = ref_locate_a
        F.ref_pre = ref_pre_a
        C.ref_slot = ref_slot_a
        C.K_LAYOUT = K_LAYOUT_A
        C._wrap_ref_locate()                            # faengt r0/q0 fuer die Slot-Referenz ab
        return self

    def __exit__(self, *a):
        F.ref_locate, F.ref_pre, C.ref_slot, C.K_LAYOUT = self.old
        return False


# ===========================================================================
# Szenen: anamorphe LV-Modi (FUN_02752074 mit a/b = P+0x104/0x106) + Extremgeometrie
# ===========================================================================
AB_TABLE = {1332: (1, 1), 1124: (1, 1), 800: (5, 3), 676: (5, 3), 570: (7, 3), 482: (7, 3), 442: (3, 1), 362: (11, 3),
            306: (13, 3)}                       # Builder 0x027d1e80..0x027d4fd4 (P+0x104/0x106), belegt (20.1)


def fds_geom_ab(W, H, a, b, aH=800, aV=666):
    """FUN_02752074 mit Pixel-Seitenkorrektur a/b (notes/face_image_feed.md 2b), Ganzzahl wie e2.fds_geom."""
    if b < a:
        Wc, Hc = W, H * a // b
    else:
        Wc, Hc = W * b // a, H
    A, B = Wc * 100, Hc * 100
    s = max(A // 320, B // 240)
    fw, fh = A // s, B // s
    hd, vd = W // (2 * fw), H // (2 * max(fh, 1))
    if hd == 0:
        hd, vd = 2, vd + 2
    elif hd == 1:
        hd, vd = 2, vd + 1
    vd = max(vd, 1)
    dW, dH = W // hd, H // vd
    offX = (W * (1000 - aH) // 2000) // hd
    offY = max(8, H * (1000 - aV) // 2000) // vd
    cW, cH = (dW - 2 * offX) & ~1, (dH - 2 * offY) & ~1
    fdW = fw & ~1
    fdH = (int(round(cH * fdW * a * vd / (b * hd * max(cW, 1)))) + 1) & ~1
    return dict(fdW=fdW, fdH=fdH, W=W, H=H, hd=hd, vd=vd, offX=offX, offY=offY, cW=cW, cH=cH)


class FSceneA(F.FScene):
    """F.FScene mit anamorpher Geometrie: a/b je LV-Modus (AB_TABLE) oder zufaellig; Q = W x H (wie am Body) oder
    wie e2.Scene; Gesicht wird in LV-Pixeln anamorph gerendert (FScene.render benutzt lv_per_fd je Achse)."""
    def __init__(self, rnd, nr, geom, ab, iod_fd=None, qbody=False):
        old = e2.fds_geom
        e2.fds_geom = lambda W, H, aH=800, aV=666: fds_geom_ab(W, H, ab[0], ab[1], aH, aV)
        try:
            super().__init__(rnd, nr, geom=geom, iod_fd=iod_fd)
        finally:
            e2.fds_geom = old
        self.ab = ab
        if qbody:
            self.QW, self.QH = self.fg["W"], self.fg["H"]
            self.g["Wq"], self.g["Hq"] = self.QW, self.QH


def scene_pick(rnd, mode):
    """(geom, a/b, iod_fd, Lage) fuer einen Szenentyp: 'modes' = reale LV-Modi, 'ext' = Extremgeometrie."""
    if mode == "modes":
        geom = rnd.choice(e2.GEOMS[:9])
        return geom, AB_TABLE[geom[1]], rnd.uniform(8, 26)
    for _ in range(1000):
        W = rnd.choice((64, 96, 200, 640, 1000, 2000, 3000, 4000, 8000))
        H = rnd.choice((64, 80, 120, 306, 570, 900, 1332, 2000))
        stride = min(8192, W + rnd.choice((0, 0, 16, 64, 128)))
        bufh = H + rnd.choice((0, 0, 2, 40, 200))
        ab = rnd.choice(((1, 1), (7, 3), (13, 3), (1, 3), (1, 4), (4, 1), (5, 1), (2, 5), (11, 3), (16, 1), (1, 16)))
        fg = fds_geom_ab(W, H, *ab)
        if bufh * stride <= 0x3F0000 and fg["fdW"] >= 32 and 16 <= fg["fdH"] <= 480 and fg["cW"] >= 4 and fg["cH"] >= 4:
            return (W, H, stride, bufh), ab, rnd.choice((3, 5, 8, 14, 26, 40, 70, 110))
    raise AssertionError("keine Geometrie")


def plane_hook(emu, planes, scn):
    """Strenge Lesepruefung: jedes Bildlesen innerhalb [img, img + (H-1)*stride + W) und Spalte + n <= W."""
    from unicorn import UC_HOOK_MEM_READ
    fg = scn.fg
    bad = []

    def h(uc_, acc, a, n, v, u):
        for b0, pl in planes.items():
            if b0 <= a < b0 + pl.size:
                img = b0 + scn.voff * scn.stride
                o = a - img
                if o < 0 or o // scn.stride >= fg["H"] or o % scn.stride + n > fg["W"]:
                    bad.append(a)
                return
    hs = [emu.uc.hook_add(UC_HOOK_MEM_READ, h, begin=b0, end=b0 + pl.size - 1) for b0, pl in planes.items()]
    return hs, bad


def otm_marks(emu):
    """Instruktionszaehler und Anzahl Invalidate-Aufrufe bei jedem otm-Aufruf (Laenge/Zeilen der Kopierphase =
    zwischen 2. und 3. otm-Aufruf: frame_open .. frame_close)."""
    from unicorn import UC_HOOK_BLOCK, UC_HOOK_CODE
    from unicorn.arm_const import UC_ARM_REG_R0, UC_ARM_REG_R1
    st = dict(n=0, marks=[], inv=[], imarks=[])

    def otm(uc_, a, s, u):
        st["marks"].append(st["n"])
        st["imarks"].append(len(st["inv"]))
    h1 = emu.uc.hook_add(UC_HOOK_BLOCK, lambda uc_, a, s, u: st.__setitem__("n", st["n"] + s // 4))
    h2 = emu.uc.hook_add(UC_HOOK_CODE, otm, begin=F.FW_OTM, end=F.FW_OTM)
    h3 = emu.uc.hook_add(UC_HOOK_CODE, lambda uc_, a, s, u: st["inv"].append((uc_.reg_read(UC_ARM_REG_R0),
                                                                             uc_.reg_read(UC_ARM_REG_R1))),
                         begin=F.FW_INVAL, end=F.FW_INVAL)
    return [h1, h2, h3], st


def copy_phase(om):
    """(Instruktionen, Invalidate-Zeilen) der Kopierphase oder None."""
    if len(om["marks"]) < 3:
        return None
    return om["marks"][2] - om["marks"][1], inv_lines(om["inv"][om["imarks"][1]:om["imarks"][2]])


def inv_lines(log):
    return sum(((a + n + 31) >> 5) - (a >> 5) for a, n in log)


def selftest_fds_a(res, n_seq, n_frames, seed, mode="modes", force_ov=False):
    """FD3CA im Emulator (komplettes Image-ROM wie F.Emu, CAVE4E/CAVE4C/Hooks) gegen die unabhaengige Referenz:
    F.ref_pre (Monkeypatch 1.66) + Dump-Referenz (C.ref_crop_run/ref_crop_ov, Layout 2) + CAVE4C-Referenz (e2.ref_step_d):
    ALLE Speicherregionen, Register, OS-Aufrufe, Invalidate-Folge bytegenau; Zugriffe (run_producer_k + strenge
    Bildgrenzen); daneben FD3CG auf derselben Szene nur fuer Instruktionen/Invalidate-Zeilen (Budget gegen 1.64)."""
    import numpy as np
    from collections import Counter
    rnd = random.Random(seed)
    nr = np.random.default_rng(seed)
    ea, eg = F.Emu(res, "FD3CA"), F.Emu(res, "FD3CG")
    L = F.L_LVS
    stat = Counter()
    ins_a, ins_g, cp_a, cp_g, lines_a, lines_g, stk, frames = [], [], [], [], [], [], 0, 0
    geo_seen, rq_seen = Counter(), set()
    for sq in range(n_seq):
        geom, ab, iod = scene_pick(rnd, mode)
        scn = FSceneA(rnd, nr, geom, ab, iod_fd=iod, qbody=rnd.random() < 0.5)
        geo_seen[f"{geom[0]}x{geom[1]} a/b {ab[0]}/{ab[1]}"] += 1
        state = [0] * 6
        S_, D_ = e2.fresh_words(rnd)
        lvc, t = rnd.getrandbits(32), rnd.randrange(1 << 20)
        keep = None
        for fr in range(n_frames):
            scn.eye_drop = [rnd.random() < 0.15, rnd.random() < 0.15]
            if mode == "ext" and rnd.random() < 0.4:              # Box teilweise ausserhalb
                w = 2 * scn.iod_fd
                scn.mid = [rnd.uniform(-0.4 * w, scn.fg["fdW"] + 0.4 * w), rnd.uniform(-0.4 * w, scn.fg["fdH"] + 0.4 * w)]
                scn.set_box()
            b = scn.build(state, S_, D_, off_e=0.2, blank=rnd.random() < 0.05, lvcnt=lvc)
            e2.caller_frame(b["mem"], scn.g)
            mm = b["mem"]
            seq, inj = F.otm_seq_default(rnd, t, n=24), None
            fk = rnd.choice(C.FAULTS) if fr else "none"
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
            elif fk == "ov_ring2": inj = F.ring_inject(4, adv=2)
            elif fk == "ov_ptr": inj = F.ring_inject(4, ptr=F.ALT_FB)
            elif fk == "ov_idx7": inj = F.idx_inject(3, 7)
            elif fk == "ov_ring_close": inj = F.ring_inject(4, adv=1)
            elif fk == "ov_otm0": seq[5] = (-1, 0)
            elif fk == "ov_otm1": seq[6] = (-1, 0)
            elif fk == "ov_slow": seq = seq[:6] + [(0, seq[5][1] + 41)] * 18
            if keep:
                mm.reg[F.HEAP][:] = keep[0]
                mm.wr(L + F.OFF_PTR, 4, keep[1]); mm.wr(L + F.OFF_PCHK, 4, keep[1] ^ F.PTR_MAGIC)
                if force_ov:
                    mm.wr(keep[1] + F.B_PCNT, 4, 31 + 64 * fr)
            regs = e2.init_regs(dict(g=scn.g, midx=scn.midx), rnd)
            m_in = F.copy_mem(mm)
            # --- FD3CA ---
            m = F.copy_mem(mm)
            os_ = C.KOS(seq, tick=50)
            hs_p, bad = plane_hook(ea, b["planes"], scn)
            hs_o, om = otm_marks(ea)
            try:
                st = C.run_producer_k(ea, dict(mem=m, planes=b["planes"], regs=regs), os_,
                                      (inj[0], lambda uc: inj[1](("uc", uc))) if inj else None)
            finally:
                for h in hs_p + hs_o:
                    ea.uc.hook_del(h)
            assert not st["errors"], (fk, st["errors"][:3])
            assert not bad, f"Bildlesen ausserhalb des Quellbilds {bad[:3]} ({fk})"
            # --- FD3CG (nur Budget) ---
            mg = F.copy_mem(mm)
            hs_g, omg = otm_marks(eg)
            try:
                stg = C.run_producer_k(eg, dict(mem=mg, planes=b["planes"], regs=regs), C.KOS(seq, tick=50),
                                       (inj[0], lambda uc: inj[1](("uc", uc))) if inj else None)
            finally:
                for h in hs_g:
                    eg.uc.hook_del(h)
            # --- Referenz ---
            rm = F.CountMem(F.copy_mem(m_in), (inj[0], lambda mm_: inj[1](("mem", mm_))) if inj else None)
            os_r = C.KOS(seq, tick=50)
            os_r.target = ("mem", rm)
            ctx = dict(lvs=L, wb=scn.g["Wb"], hb=scn.g["Hb"], wq=scn.g["Wq"], hq=scn.g["Hq"], pfds=L + 0x8F70,
                       rec=L + 0x9DD4 + scn.midx * 0x3C, midx=scn.midx, ox=scn.g["ox"], oy=scn.g["oy"], crop_a=0,
                       crop_p=L + 0x9D80)
            C._CAP.clear()
            inv0 = []
            rec_ptr, info = F.ref_pre(rm, ctx, os_r, b["planes"], 0, inv0, diag=True)
            _AX["rm"] = rm
            inv_ov = []
            slots, _k = C.ref_crop_run(m_in, rm, ctx, info, C._CAP.get("r0"), C._CAP.get("q0"), os_r, b["planes"], inv_ov)
            ov = C.ref_crop_ov(rm, rm, ctx, info, os_r, b["planes"], inv_ov)
            rec_used = dict(b["rec"], e=[[rm.r32(rec_ptr + base + 4 * k) for k in range(4)] for base in (0x1C, 0x2C)]) \
                if info.get("subst") else b["rec"]
            exp_state, exp_ab = e2.ref_step_d(state, rec_used, b["rect"], scn.g, lambda ex, ey, sel, ctrl: (ex, ey))
            for k, v in enumerate(exp_state):
                rm.wr(L + s13.STATE_OFF + 4 * k, 4, v)
            rm.wr(L + 0x835A, 2, exp_ab[0]); rm.wr(L + 0x835C, 2, exp_ab[1])
            if info.get("blk"):
                rm.wr(info["blk"] + F.B_FBUSY, 4, 0)
            for base, d in m.reg.items():
                if base == F.STK_LO:
                    continue
                r_ = rm.reg[base]
                if d != r_:
                    dif = [i for i in range(len(d)) if d[i] != r_[i]]
                    raise AssertionError(f"Speicher {base:#x}+{dif[0]:#x}..{dif[-1]:#x} ({len(dif)} B) emu "
                                         f"{bytes(d[dif[0]:dif[0] + 16]).hex()} ref {bytes(r_[dif[0]:dif[0] + 16]).hex()} "
                                         f"({fk}, Grund {info.get('reason')}, Slots {slots}, ov {ov}, Szene {geom} {scn.ab})")
            assert st["pc"] == F.EYE_RET and all(st["regs"][i] == regs[i] & M32 for i in range(4, 12)) and \
                st["regs"][13] == F.STK_SP, "Register/pc"
            assert st["inval"] == inv0 + inv_ov, f"Invalidate-Folge != Referenz ({fk})"
            assert os_.log == os_r.log and (os_.n_otm, os_.extra) == (os_r.n_otm, os_r.extra), ("OS", os_.log, os_r.log)
            r = info.get("reason", "-")
            stat[f"Grund {r}"] += 1
            for sl in slots:
                stat[f"Slot{sl}"] += 1
            if ov:
                stat[f"Uebersicht {ov}"] += 1
            rqv = (info.get("f") or {}).get("rq")
            if rqv is not None:
                rq_seen.add(rqv)
            blk = m.r32(L + F.OFF_PTR)
            pc = m.r32(blk + F.B_PCNT) if F.ptr_ok(blk, F.BLK_SIZE) else 1
            if pc % F.CAL_EVERY:
                ins_a.append(st["ins"]); ins_g.append(stg["ins"])
            if r in ("A", "C", "F"):
                ca, cg = copy_phase(om), copy_phase(omg)
                assert ca and ca[1] == inv_lines(inv0), "Kopierphase/Invalidate"
                cp_a.append(ca[0]); lines_a.append(ca[1])
                if cg and len(stg["inval"]) and r == chr((mg.r32(blk + F.B_D1) >> 16) & 0xFF):
                    cp_g.append(cg[0]); lines_g.append(cg[1])
            stk = max(stk, F.STK_SP - st["sp_min"])
            frames += 1
            keep = (bytes(m.reg[F.HEAP]), m.r32(L + F.OFF_PTR))
            state = [m.r32(L + s13.STATE_OFF + 4 * k) for k in range(6)]
            S_ = [m.r32(L + e2.EYE2S_OFF + 4 * k) for k in range(4)]
            D_ = [m.r32(L + e2.EYE2D_OFF + 4 * k) for k in range(3)]
            lvc = (lvc + rnd.randrange(1, 5)) & M32
            t += rnd.randrange(30, 120)
            scn.step_motion()
    st_ = {k: v for k, v in stat.items() if v}
    med = lambda v: int(np.median(v)) if v else 0
    if rq_seen:
        st_["rq10 min/max"] = f"{min(rq_seen)}/{max(rq_seen)}"
    return dict(frames=frames, stat=dict(sorted(st_.items())), geo=dict(geo_seen), stk=stk,
                ins=(max(ins_a or [0]), med(ins_a)), ins_g=(max(ins_g or [0]), med(ins_g)),
                cp=(max(cp_a or [0]), med(cp_a)), cp_g=(max(cp_g or [0]), med(cp_g)),
                lines=(max(lines_a or [0]), med(lines_a)), lines_g=(max(lines_g or [0]), med(lines_g)))


def register_blob(resf, resc, resa):
    res = dict(resf)
    res["FD3CG"] = resc["FD3CG"]
    res["FD3CA"] = resa["FD3CA"]
    for nm in ("FD3CG", "FD3CA"):
        if nm not in F.FAST_BLOBS:
            F.FAST_BLOBS = F.FAST_BLOBS + (nm,)
            F.DIAG_BLOBS = F.DIAG_BLOBS + (nm,)
            F.HIRAM_BLOBS = F.HIRAM_BLOBS + (nm,)
            F.EYE2_FOR[nm] = "EYE2C4"
    return res


def run_fds_tests(res, quick):
    plan = [("LOW", "modes", 3 if quick else 10, 8 if quick else 12, False),
            ("HE", "modes", 1 if quick else 4, 8, False),
            ("HA", "modes", 1 if quick else 3, 8, False),
            ("LOW", "modes", 1 if quick else 3, 8, True),
            ("LOW", "ext", 3 if quick else 14, 6 if quick else 8, False),
            ("HE", "ext", 1 if quick else 4, 6, True)]
    out, tot, agg = [], 0, dict(stk=0, ins=0, ins_g=0, cp=0, cp_g=0, lines=0, lines_g=0)
    meds = dict(ins=[], ins_g=[], cp=[], cp_g=[], lines=[], lines_g=[])
    with aniso_ref():
        for k, (lay, mode, ns, nf, fov) in enumerate(plan):
            with F.layout(lay, True), F.fastcfg():
                r = selftest_fds_a(res, ns, nf, 6600 + 13 * k, mode, fov)
            tot += r["frames"]
            agg["stk"] = max(agg["stk"], r["stk"])
            for key in ("ins", "ins_g", "cp", "cp_g", "lines", "lines_g"):
                agg[key] = max(agg[key], r[key][0])
                meds[key].append(r[key][1])
            assert r["stk"] <= F.LIM_STACK and r["ins"][0] <= LIM_INS_A, (r["stk"], r["ins"])
            out.append(f"  [{lay}/{mode}{'/Uebersicht' if fov else ''}] {r['frames']} Laeufe == Referenz; {r['stat']}")
            out.append(f"      Geometrien {r['geo']}")
            out.append(f"      Insn max/Median FD3CA {r['ins'][0]}/{r['ins'][1]} (FD3CG {r['ins_g'][0]}/{r['ins_g'][1]}); "
                       f"Kopierphase {r['cp'][0]}/{r['cp'][1]} (FD3CG {r['cp_g'][0]}/{r['cp_g'][1]}); Invalidate-Zeilen "
                       f"Kopie {r['lines'][0]}/{r['lines'][1]} (FD3CG {r['lines_g'][0]}/{r['lines_g'][1]}); Stack {r['stk']} B")
    return tot, agg, meds, out


# ===========================================================================
# Gruppen, Image-Diff
# ===========================================================================
def selftest_groups():
    sys.path.insert(0, str(ROOT / "tools"))
    import apply_patch as ap
    import build_all as ba
    ok66, ok64 = ba.STAGES["66"][2].split(","), ba.STAGES["64"][2].split(",")
    assert not ap.check_groups(ok66), ap.check_groups(ok66)
    sw = {"FD3CG": "FD3CA"}
    assert [sw.get(x, x) for x in ok64 if not x.startswith("V")] == [x for x in ok66 if not x.startswith("V")], \
        "66 = 64 mit FD3CA statt FD3CG"
    bad = {"FD3CA + FD3CG": ok66 + ["FD3CG"], "FD3CA + FD3CF": ok66 + ["FD3CF"],
           "FD3CA ohne FD3M": [x for x in ok66 if x != "FD3M"],
           "FD3CA mit EYE2C3": [x if x != "EYE2C4" else "EYE2C3" for x in ok66],
           "FD3S mit FD3CA": [x if x != "FD3SC" else "FD3S" for x in ok66],
           "66 mit Version 64": [x for x in ok66 if not x.startswith("V")] + ["VN64A", "VN64B", "V64A", "V64B", "VN66A"]}
    for k, lst in bad.items():
        assert ap.check_groups(lst), f"nicht abgewiesen: {k}"
    return f"apply_patch-Gruppen: 66 gueltig, {len(bad)} Negativfaelle abgewiesen ({', '.join(bad)})"


def image_diff():
    out, bad = [], 0
    V = [(0x0200011C, 0x0200011D), (0x02000166, 0x02000168), (0x020001F0, 0x020001F4), (0x0202001C, 0x0202001D),
         (0x02020066, 0x02020068)]
    for tag, base, allowed in (("s66", "s64", V + [(FD3C_ADDR, F.FD3M_ADDR)]),
                               ("s13r67", "s13r51", V), ("s13r67", "s13r65", V)):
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
        out.append(f"{tag} vs {base}: {len(rr)} Bereiche: " + ", ".join(f"{x:#x}..{y - 1:#x}" for x, y in rr))
        out.append("  unerwartet: " + (", ".join(f"{x:#x}..{y:#x}" for x, y in unexp) if unexp else "keine"))
        bad += len(unexp)
    a = (ROOT / "build/fwdc230b_dec_s64.bin").read_bytes()
    b = (ROOT / "build/fwdc230b_dec_s66.bin").read_bytes()
    for lo, hi, nm in ((0x02AA2000, 0x02AA8000, "Caves Stufe 15/B&W"), (0x02AB4000, 0x02AE0000, "Modell"),
                       (0x02AE0000, 0x02AE4000, "FD3SC"), (0x02AA8000, 0x02AAD000, "eye2/CAVE4E/CAVEV3")):
        same = a[lo - ROM_BASE:hi - ROM_BASE] == b[lo - ROM_BASE:hi - ROM_BASE]
        out.append(f"  {nm} {lo:#x}..{hi - 1:#x}: {'bytegleich 1.64' if same else 'VERSCHIEDEN'}")
        bad += not same
    return out, bad


def write_sample(res, path):
    """Beispiel-FD3CROP.BIN (Layout 2) aus einer FD3CA-Emulator-Sitzung: BioID-Gesicht in einer anamorphen Szene
    2000x570 (a/b 7/3, wie Body 1.64), GUI-Kopf wie FD3SC (C.ref_crop_write, Version "1.66")."""
    import numpy as np
    with F.layout("LOW", True), F.fastcfg():
        rnd = random.Random(6642)
        nr = np.random.default_rng(6642)
        ek = F.Emu(res, "FD3CA")
        L = F.L_LVS
        scn = FSceneA(rnd, nr, (2000, 570, 2016, 570), (7, 3), iod_fd=18, qbody=True)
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
            st = C.run_producer_k(ek, dict(mem=m, planes=b["planes"], regs=e2.init_regs(dict(g=scn.g, midx=scn.midx), rnd)),
                                  C.KOS(F.otm_seq_default(rnd, t, n=24), tick=50))
            assert not st["errors"], st["errors"][:3]
            keep = (bytes(m.reg[F.HEAP]), m.r32(L + F.OFF_PTR))
            state = [m.r32(L + s13.STATE_OFF + 4 * k) for k in range(6)]
            lvc += 4
            t += 65
            scn.step_motion(0.2)
            if fr % 7 == 3:
                scn.blank_face = not getattr(scn, "blank_face", False)
        blk = keep[1]
        m.wr(blk + C.S_OFF, 4, t + 20000)
        fsm = type("X", (), dict(ver=b"1.66", c_open_fail=False, c_write_fail=None, c_close_fail=False, err2=0))()
        cs, _, data, _ = C.ref_crop_write(m, blk, L, ord("C"), 1, fsm)
        assert cs == "O"
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        Path(path).write_bytes(data)
        return f"Beispiel {path}: {len(data)} B, pcnt {m.r32(blk + F.B_PCNT)}, Layout {struct.unpack_from('<I', data, 0xc)[0]}"


def main():
    ap = argparse.ArgumentParser()
    for o in ("--entries", "--check", "--quick", "--diff", "--gui"):
        ap.add_argument(o, action="store_true")
    ap.add_argument("--sample", help="Beispiel FD3CROP.BIN (Layout 2) aus dem Emulator schreiben (Pfad)")
    a = ap.parse_args()
    if a.diff:
        out, bad = image_diff()
        print("\n".join(out))
        return 1 if bad else 0
    res, info = build()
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
    print(f"FD3CA: {len(res['FD3CA'][1])} B @ {FD3C_ADDR:#x} (Ende {FD3C_ADDR + len(res['FD3CA'][1]):#x} < Modell "
          f"{F.FD3M_ADDR:#x}), {info['insn']} Instruktionen, max sub sp {info['max_sub']}, extern "
          f"{[hex(x) for x in info['ext']]}; FD3SC bytegleich 1.64")
    resf, finfo = F.build()
    F._SYM.update(finfo["FD3CT"]["sym"])
    resc, _icg, _isc = C.build()
    resall = register_blob(resf, resc, res)
    tot, agg, meds, out = run_fds_tests(resall, a.quick)
    print(f"FDS (FD3CA == Referenz, alle Regionen + Dump + CAVE4C): {tot} Producer-Laeufe")
    if a.sample:
        print("  " + write_sample(resall, a.sample))
    print("\n".join(out))
    print(f"  gesamt: Stack max {agg['stk']} B (<= {F.LIM_STACK}); Producer max {agg['ins']} Insn ohne Eichlauf (<= {LIM_INS_A}; "
          f"FD3CG {agg['ins_g']}); Kopierphase max {agg['cp']} (FD3CG {agg['cp_g']}); Invalidate-Zeilen Kopie max "
          f"{agg['lines']} (FD3CG {agg['lines_g']})")
    if a.gui:
        with F.layout("LOW", True), F.fastcfg():
            lines, stat, depth, fsd, insn, _s = C.selftest_gui(resc["FD3SC"][1], 100 if a.quick else 300)
        print("  GUI FD3SC (bytegleich 1.64) erneut: " + "; ".join(lines[:2]) + f"; Stack {depth}/{fsd} B")
    print("  " + selftest_groups())
    print(f"Selbsttests 1.66 OK ({time.time() - t0:.0f} s)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
