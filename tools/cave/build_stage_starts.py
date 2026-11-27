#!/usr/bin/env python3
"""
build_stage_starts.py — Stufe 1.68 (Rueckweg 1.69): 1.66 + Startgruppen + zeitliche Stabilisierung.
Notiz: notes/stage_fd3.md Abschnitt 21.

  FD3CS  C-Blob 0x02AAD000 (Slot wie FD3CA; tools/fd3/fd3_glue.c -DFD3_GRP=1 -DFD3_STAB=1 auf den FD3CA-Schaltern,
         conf 160): Suche mit 3 Startgruppen (eye_grp.c), Halten/Ausreisserschutz im Hauptblock (+0x450..+0x47F,
         Zaehler +0x380..+0x38F), Dump Layout 3. FD3SC, Hooks, Modell unveraendert.

  PYTHONPATH=build/pytools:build/pylib python3 tools/cave/build_stage_starts.py [--quick|--entries|--check|--diff|--gui]
Image 68 = Stufe 66 mit FD3CS statt FD3CA + Version 1.68; 13r69 = Stufe 13 mit Version 1.69.
"""
import argparse, ctypes, random, struct, subprocess, sys, tempfile, time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT / "tools/cave"))
sys.path.insert(0, str(ROOT / "tools/fd3"))
import build_stage_fd3 as F                     # noqa: E402
import build_stage_sdlog as S                   # noqa: E402
import build_stage_crop as C                    # noqa: E402
import build_stage_aniso as A                   # noqa: E402
import build_stage_eye2 as e2                   # noqa: E402
import stab_ref as SR                           # noqa: E402

ROM_BASE, M32 = 0x02000000, 0xFFFFFFFF
FD3C_ADDR = F.FD3C_ADDR
CONF_S = 160                                    # Bestaetigungsschwelle 1.68 (bench_starts.py, 21.3)
EGP = (3, (0, 51, 13, 0), (0, -19, -38, 0))     # == fd3_glue.c EGP
K_LAYOUT_S = 3
B_STAB, B_SCTR = 0x450, 0x380
LIM_INS_S = 520_000
VERSIONS = {68: "fd3 1.66 + Startgruppen + Stabilisierung (FD3CS)", 69: "Rollback 13r nach Stufe 1.68"}
DESC_CS = ("C-Blob fd3 1.68 (zig, fd3_glue.c -DFD3_DIAG=1 -DFD3_HIRAM=1 -DFD3_FAST=1 -DFD3_CROP=1 -DFD3_ANISO=1 "
           "-DFD3_GRP=1 -DFD3_STAB=1 -DEA_AVGX=4 -DEA_AVGY=2 -DFD3_CONF_THR=160, eye_grp.c): wie FD3CA, Suche mit 3 "
           "Startgruppen (Versatz Box (0,0) (+0.20,-0.075) (+0.05,-0.15)), conf 160; Halten des letzten bestaetigten "
           "Paars (Box-relativ, <= 10 Ergebnisse / 800 ms, gleiches Gesicht), Ausreisser erst nach Bestaetigung; Zustand "
           "Block +0x450, Zaehler +0x380; Dump Layout 3; Sprungtabelle 0x02AAD000; schliesst FD3C..FD3CA aus")


def cs_defines():
    d = [x for x in A.ca_defines() if not x.startswith("-DFD3_CONF_THR=")]
    return d + [f"-DFD3_CONF_THR={CONF_S}", "-DFD3_GRP=1", "-DFD3_STAB=1"]


def build_cs():
    v = e2.zig("version", capture=True).stdout.strip()
    assert v == F.ZIG_VERSION
    td = Path(tempfile.mkdtemp())
    elf = td / "fd3cs.elf"
    e2.zig("cc", *F.CFLAGS, *cs_defines(), "-I", str(F.FD3_DIR), str(F.FD3_DIR / "fd3_glue.c"), "-o", str(elf),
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
    code, mdl, sym, cend = build_cs()
    assert FD3C_ADDR + len(code) <= F.FD3M_ADDR, f"FD3CS {len(code)} > Slot"
    assert rd(FD3C_ADDR, len(code)) == b"\xff" * len(code)
    sys.path.insert(0, str(ROOT / "tools"))
    from apply_patch import PATCHES
    assert PATCHES["FD3M"][2] == mdl, "Modell != FD3M"
    info = A.audit_blob_a(code, cend)
    info["sym"] = sym
    scode, _ = C.build_sc()
    assert scode == PATCHES["FD3SC"][2], "FD3SC nicht bytegleich"
    return {"FD3CS": (FD3C_ADDR, code, DESC_CS)}, info


def version_entries():
    out = {}
    for n, d in VERSIONS.items():
        out[f"VN{n}A"] = (0x0200011C, b"\x0c", bytes([n]), f"Binaeres Versionsfeld KopieA: 1.{n} ({d})")
        out[f"VN{n}B"] = (0x0202001C, b"\x0c", bytes([n]), f"Binaeres Versionsfeld KopieB: 1.{n}")
        out[f"V{n}A"] = (0x02000166, b"12", str(n).encode(), f"ASCII KopieA: Menue 'Ver:1.{n}'")
        out[f"V{n}B"] = (0x02020066, b"12", str(n).encode(), f"ASCII KopieB: 1.{n}")
    return out


# ===========================================================================
# Referenz 1.68
# ===========================================================================
_GLIB = None
_AX = {}


def host_grp_search(cb, g4, box):
    """eye_grp.c (Host-gcc): Suche mit Startgruppen; gsel -> _AX."""
    global _GLIB
    if _GLIB is None:
        import fd3_host
        td = Path(tempfile.mkdtemp())
        so = td / "eg.so"
        (td / "x.c").write_text(f'#include "{F.FD3_DIR / "eye_grp.c"}"\n'
                                "int eye_grp_search(const uint8_t *m, const int32_t *geo, const fd3_box *face, fd3_eye *out,"
                                " const ez_params *p, const eg_grp *G, int32_t *ce, int32_t *gs)"
                                "{ ea_geo g; g.x0 = geo[0]; g.y0 = geo[1]; g.sx = geo[2]; g.sy = geo[3];"
                                " return eg_search(m, &g, face, out, p, G, ce, gs); }\n")
        subprocess.check_call(["gcc", "-O2", "-std=c99", "-Wall", "-shared", "-fPIC", f'-DEM_MODEL="{F.EM_MODEL}"',
                               "-DEZ_N=64", "-DEA_AVGX=4", "-DEA_AVGY=2", "-I", str(F.FD3_DIR), "-o", str(so), str(td / "x.c")])
        lib = ctypes.CDLL(str(so))
        src = (F.FD3_DIR / "eye_fast.c").read_text()
        fields, dflt = fd3_host.c_struct(src, "ez_params", "EZ_DEFAULTS", fd3_host.Lib._model_defs(str(F.EM_MODEL)))
        P = type("EZP", (ctypes.Structure,), {"_fields_": [(f, ctypes.c_int32) for f in fields]})
        _GLIB = (lib, fields, dflt, P)
    lib, fields, dflt, P = _GLIB
    p = dict(dflt, np=F.FAST_NP, ex_q8=123, ey_q8=65, uq_q8=64, ntp=F.FAST_NTREE, nte=F.FAST_NTREE, conf_thr=CONF_S,
             iodn=F.FAST_IODN, cy_q8=F.FAST_CYQ8)
    PP = P(*[p[f] for f in fields])
    G = (ctypes.c_int32 * 9)(EGP[0], *EGP[1], *EGP[2])
    buf = ctypes.create_string_buffer(bytes(cb), 4096)
    geo = (ctypes.c_int32 * 4)(*g4)
    fb = (ctypes.c_int32 * 4)(*box)
    out = (ctypes.c_int32 * 8)()
    ce = (ctypes.c_int32 * 4)()
    gs = ctypes.c_int32()
    st = lib.eye_grp_search(buf, geo, fb, out, ctypes.byref(PP), G, ce, ctypes.byref(gs))
    _AX["gsel"] = gs.value
    return st, [tuple(out[4 * k:4 * k + 4]) for k in range(2)], list(ce)


def ref_locate_s(m, ctx, f_out, os_, planes, inval_log):
    _AX["gsel"] = 0
    r, q, eyes = A.ref_locate_a(m, ctx, f_out, os_, planes, inval_log)
    f_out["gsel"] = _AX["gsel"]
    return r, q, eyes


def ref_pre_s(m, ctx, os_, planes, track, inval_log, diag=False):
    """Spiegel von fd3_pre() 1.68 (ohne Tracker): wie F.ref_pre, Ausgabepaar aus der Stabilisierung (stab_ref.step)."""
    assert not track and diag
    F._DS.clear()
    info = {}
    lvs = ctx["lvs"]
    rc, ts = os_.get_otm()
    ts_ok = rc == 0
    b = F.ref_get_blk(m, lvs, True, os_, track)
    info["blk"] = b
    if not b:
        return ctx["rec"], info
    W = lambda o, v: m.wr(b + o, 4, v & M32)
    R_ = lambda o: m.r32(b + o)
    W(F.B_SUBST, 0); W(F.B_FBUSY, 1)
    W(F.B_PCNT, R_(F.B_PCNT) + 1)
    lv = m.r32(F.LVCNT)
    d1, d2, d3 = R_(F.B_D1), R_(F.B_D2), R_(F.B_D3)
    dok = R_(F.B_DCHK) == d1 ^ d2 ^ d3 ^ F.DIAG_MAGIC
    if not ts_ok:
        W(F.B_TPOK, 0)
    else:
        if R_(F.B_TPOK) == 1 and dok:
            df, dm = (lv - R_(F.B_TPLV)) & M32, (ts - R_(F.B_TPMS)) & M32
            if df <= 255 and dm <= 2000:
                f4, mm = d2 & 0xFFFF, d2 >> 16
                if f4 == 0 and mm == 0:
                    f4, mm = df << 4, dm
                else:
                    f4 = f4 + (((df << 4) - f4) >> 2)
                    mm = mm + ((dm - mm) >> 2)
                f4 = min(f4 & M32, 0xFFFF)
                d2 = (f4 | mm << 16) & M32
                W(F.B_D2, d2); W(F.B_DCHK, d1 ^ d2 ^ d3 ^ F.DIAG_MAGIC)
        W(F.B_TPLV, lv); W(F.B_TPMS, ts); W(F.B_TPOK, 1)
    R0 = ctx["rec"]
    w1_, w2_ = m.r32(R0 + 0x24), m.r32(R0 + 0x34)
    if w1_ and w2_:
        c1, c2 = (m.r32(R0 + 0x1c) + (w1_ >> 1)) & M32, (m.r32(R0 + 0x2c) + (w2_ >> 1)) & M32
        if c1 != c2:
            W(F.B_LMAP, 1 | (2 if c1 > c2 else 0))
    f = {}
    r, q, eyes = F.ref_locate(m, ctx, f, os_, planes, inval_log)
    info.update(f=f, reason=r)
    # --- Stabilisierung ---
    pair = None
    if r == "A":
        fq = f["fq"]
        kf = (abs(fq[2] - fq[0]) + abs(fq[3] - fq[1])) >> 2
        kx = max(1, ((kf * f["QW"] + (f["fdW"] << 7)) & M32) // (f["fdW"] << 8))
        ky = max(1, ((kf * f["QH"] + (f["fdH"] << 7)) & M32) // (f["fdH"] << 8))
        pair = (q, kx, ky)
    R = ctx["rec"]
    rw = lambda o: m.r32(R + o)
    rec = (rw(0), rw(4), rw(8), rw(12), rw(0x14))
    stv = [R_(B_STAB + 4 * i) for i in range(12)]
    ctr = [R_(B_SCTR + 4 * i) for i in range(4)]
    # C-Grenzen (u32-Vergleiche) wie stab_step: Q-Werte > 0x7FFF -> verwerfen
    if rec[0] > 0x7FFF or rec[1] > 0x7FFF:
        rec = (rec[0], rec[1], 0, 0, rec[4])
    stv, ctr, out, mode = SR.step(stv, ctr, r, rec, R_(F.B_PCNT), ts, ts_ok, pair)
    for i in range(12):
        W(B_STAB + 4 * i, stv[i])
    for i in range(4):
        W(B_SCTR + 4 * i, ctr[i])
    f["smode"] = mode | (1 << 8 if out else 0)
    subst = False
    if out:
        qq, kx, ky = out
        w1, w2 = rw(0x24), rw(0x34)
        a1x, a1y = rw(0x1c) + (w1 >> 1), rw(0x20) + (rw(0x28) >> 1)
        a2x, a2y = rw(0x2c) + (w2 >> 1), rw(0x30) + (rw(0x38) >> 1)
        a1x, a1y, a2x, a2y = (F.s32(v & M32) for v in (a1x, a1y, a2x, a2y))
        dd = lambda x, y, ax, ay: abs(x - ax) + abs(y - ay)
        d01, d11 = dd(qq[0], qq[1], a1x, a1y), dd(qq[2], qq[3], a1x, a1y)
        d02, d12 = dd(qq[0], qq[1], a2x, a2y), dd(qq[2], qq[3], a2x, a2y)
        if w1 and w2: swap = d01 + d12 > d11 + d02
        elif w1: swap = d01 > d11
        elif w2: swap = d12 > d02
        else: swap = bool((R_(F.B_LMAP) >> 1) & 1) if R_(F.B_LMAP) & 1 else False
        s1 = (qq[2], qq[3]) if swap else (qq[0], qq[1])
        s2 = (qq[0], qq[1]) if swap else (qq[2], qq[3])
        kx, ky = min(kx, s1[0], s2[0]), min(ky, s1[1], s2[1])
        if kx < 1 or ky < 1:
            if r == "A":
                r = "B"
        else:
            for i in range(0, 0x3c, 4):
                W(F.B_REC + i, rw(i))
            for base, (sx, sy) in ((0x1c, s1), (0x2c, s2)):
                W(F.B_REC + base, sx - kx); W(F.B_REC + base + 4, sy - ky)
                W(F.B_REC + base + 8, 2 * kx); W(F.B_REC + base + 12, 2 * ky)
            W(F.B_SUBST, 1)
            subst = True
            info.update(swap=swap, q=q, eyes=eyes)
    info["reason"] = r
    info["ds"] = dict(F._DS)
    F.ref_dg_update(m, b, r)
    d1, d2, d3 = R_(F.B_D1), R_(F.B_D2), R_(F.B_D3)
    if R_(F.B_DCHK) != d1 ^ d2 ^ d3 ^ F.DIAG_MAGIC or (d1 & 0xFF) > 99 or ((d1 >> 8) & 0xFF) > 99:
        d1 = d2 = d3 = 0
    ok, nok, tmax = d1 & 0xFF, (d1 >> 8) & 0xFF, d1 >> 24
    if r == "A":
        ok = (ok + 1) % 100
    else:
        nok = (nok + 1) % 100
    if ts_ok:
        rc, te = os_.get_otm()
        if rc == 0:
            dt = min((te - ts) & M32, 255)
            tmax = max(tmax, dt)
            d3 = dt
    d1 = ok | nok << 8 | ord(r) << 16 | tmax << 24
    W(F.B_D1, d1); W(F.B_D2, d2); W(F.B_D3, d3); W(F.B_DCHK, d1 ^ d2 ^ d3 ^ F.DIAG_MAGIC)
    if (R_(F.B_PCNT) & (F.CAL_EVERY - 1)) == 0:
        info["cal"] = F.ref_cal_run(m, b, os_)
    info["subst"] = subst
    _AX["modes"].append(mode)
    return (b + F.B_REC if subst else ctx["rec"]), info


_ORIG_SLOT_A = A.ref_slot_a


def ref_slot_s(d, base, kind, mi, ctx, info, r0, q0, pcnt, blkv):
    """A.ref_slot_a (Layout 2) + Layout 3: +0x1a0 Gruppe | Modus<<8 | ausgegeben<<16, +0x1a4 Flag, +0x1a8 Alter, +0x1ac sms."""
    _ORIG_SLOT_A(d, base, kind, mi, ctx, info, r0, q0, pcnt, blkv)
    f, rm, blk = info["f"], A._AX["rm"], info["blk"]
    W = lambda o, v: C._w(d, base + o, v)
    W(0x1a0, f.get("gsel", 0) | f.get("smode", 0) << 8)
    W(0x1a4, rm.r32(blk + B_STAB)); W(0x1a8, (pcnt - rm.r32(blk + B_STAB + 12)) & M32); W(0x1ac, rm.r32(blk + B_STAB + 8))


class starts_ref:
    def __enter__(self):
        self.old = (F.ref_locate, F.ref_pre, C.ref_slot, C.K_LAYOUT, A.host_aniso_search)
        A.host_aniso_search = host_grp_search
        F.ref_locate = ref_locate_s
        F.ref_pre = ref_pre_s
        C.ref_slot = ref_slot_s
        C.K_LAYOUT = K_LAYOUT_S
        C._wrap_ref_locate()
        _AX["modes"] = []
        return self

    def __exit__(self, *a):
        F.ref_locate, F.ref_pre, C.ref_slot, C.K_LAYOUT, A.host_aniso_search = self.old
        return False


def run_fds_tests(res, quick):
    """A.selftest_fds_a mit FD3CS (als 'FD3CA' eingetragen) gegen die 1.68-Referenz; Budget gegen FD3CA (als 'FD3CG')."""
    plan = [("LOW", "modes", 3 if quick else 12, 8 if quick else 14, False),
            ("HE", "modes", 1 if quick else 4, 10, False),
            ("HA", "modes", 1 if quick else 3, 10, False),
            ("LOW", "modes", 1 if quick else 3, 8, True),
            ("LOW", "ext", 3 if quick else 14, 6 if quick else 8, False),
            ("HE", "ext", 1 if quick else 4, 6, True)]
    r2 = dict(res)
    r2["FD3CA"], r2["FD3CG"] = res["FD3CS"], res["FD3CA"]
    out, tot, agg = [], 0, dict(stk=0, ins=0, ins_g=0, cp=0, cp_g=0, lines=0, lines_g=0)
    from collections import Counter
    modes = Counter()
    with starts_ref():
        for k, (lay, mode, ns, nf, fov) in enumerate(plan):
            _AX["modes"] = []
            with F.layout(lay, True), F.fastcfg():
                r = A.selftest_fds_a(r2, ns, nf, 6800 + 11 * k, mode, fov)
            modes.update(_AX["modes"])
            tot += r["frames"]
            agg["stk"] = max(agg["stk"], r["stk"])
            for key in ("ins", "ins_g", "cp", "cp_g", "lines", "lines_g"):
                agg[key] = max(agg[key], r[key][0])
            assert r["stk"] <= F.LIM_STACK and r["ins"][0] <= LIM_INS_S, (r["stk"], r["ins"])
            out.append(f"  [{lay}/{mode}{'/Uebersicht' if fov else ''}] {r['frames']} Laeufe == Referenz; {r['stat']}")
            out.append(f"      Insn max/Median 1.68 {r['ins'][0]}/{r['ins'][1]} (1.66 {r['ins_g'][0]}/{r['ins_g'][1]}); "
                       f"Kopierphase {r['cp'][0]} (1.66 {r['cp_g'][0]}); Invalidate-Zeilen {r['lines'][0]} (1.66 "
                       f"{r['lines_g'][0]}); Stack {r['stk']} B")
    out.append(f"  Stabilisierungs-Modi (0 nichts, 1 A, 2 gehalten, 3 Ausreisser->gehalten, 4 Wechsel): {dict(sorted(modes.items()))}")
    return tot, agg, out


# ===========================================================================
# stab_step direkt im Emulator gegen stab_ref.step (Zufallszustaende)
# ===========================================================================
def selftest_stab_unit(code, sym, n, seed):
    from unicorn import Uc, UC_ARCH_ARM, UC_MODE_ARM, UC_HOOK_MEM_WRITE, UC_HOOK_BLOCK
    from unicorn.arm_const import (UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3, UC_ARM_REG_SP,
                                   UC_ARM_REG_LR)
    from collections import Counter
    ent = sym["stab_step"]
    mu = Uc(UC_ARCH_ARM, UC_MODE_ARM)
    mu.mem_map(ROM_BASE + 0xA00000, 0x200000)
    mu.mem_write(FD3C_ADDR, code)
    BLK, REC, OUT, STK, RET = 0x40000000, 0x40010000, 0x40020000, 0x40110000, 0x02AA0000
    mu.mem_map(BLK, 0x30000); mu.mem_map(STK - 0x10000, 0x10000)
    mu.mem_write(RET, b"\x1e\xff\x2f\xe1")
    writes, ins = [], [0]
    mu.hook_add(UC_HOOK_MEM_WRITE, lambda uc, acc, a, sz, v, u: writes.append((a, sz)))
    mu.hook_add(UC_HOOK_BLOCK, lambda uc, a, s, u: ins.__setitem__(0, ins[0] + s // 4))
    rnd = random.Random(seed)
    R_CODES = {"A": ord("A"), "C": ord("C"), "F": ord("F"), "R": ord("R"), "T": ord("T"), "B": ord("B"),
               "Q": ord("Q"), "G": ord("G"), "K": ord("K"), "S": ord("S"), "L": ord("L"), "D": ord("D")}
    stv, ctr = [0] * 12, [0] * 4
    pc, ts, rid = rnd.getrandbits(32), rnd.getrandbits(32), 5
    box = [600, 150, 481, 246]
    cur = [.35, .2, .7, .2]
    modes, maxins, maxstk = Counter(), 0, 0
    for i in range(n):
        if rnd.random() < 0.02:
            stv = [rnd.getrandbits(32) for _ in range(12)]          # Muell
        if rnd.random() < 0.01:
            stv[11] ^= 1
        if rnd.random() < 0.03:
            rid = rnd.choice((rid + 1, rnd.getrandbits(32)))
        pc = (pc + (1 if rnd.random() < 0.9 else rnd.choice((2, 5, 11, 70000)))) & M32
        ts = (ts + rnd.choice((60, 72, 90, 300, 900, 0))) & M32
        box = [max(0, box[0] + rnd.randint(-20, 20)), max(0, box[1] + rnd.randint(-10, 10)),
               max(1, box[2] + rnd.randint(-20, 20)), max(1, box[3] + rnd.randint(-10, 10))]
        if rnd.random() < 0.03:
            box[2] = rnd.choice((0, 1, 0x7FFF, 0x8000, 3 * box[2]))
        if rnd.random() < 0.02:
            box[0] = rnd.choice((0, 0x7FFF, 0x8000, 0xFFFFFFF0))
        r = rnd.choice("AAAAACCCCFRTBQGKSLD")
        ts_ok = rnd.random() > 0.02
        q = [rnd.randint(0, 2000), rnd.randint(0, 600), rnd.randint(0, 2000), rnd.randint(0, 600)]
        if rnd.random() < 0.05:                                    # wahre Augenlage springt (Kopf dreht sich)
            cur = [rnd.uniform(.25, .45), rnd.uniform(.1, .3), rnd.uniform(.6, .8), rnd.uniform(.1, .3)]
        if rnd.random() < 0.75:                                    # nahe der wahren Lage (+ Rauschen) in der Box
            q = [box[0] + int(box[2] * (cur[0] + rnd.gauss(0, .01))), box[1] + int(box[3] * (cur[1] + rnd.gauss(0, .01))),
                 box[0] + int(box[2] * (cur[2] + rnd.gauss(0, .01))), box[1] + int(box[3] * (cur[3] + rnd.gauss(0, .01)))]
        q = [F.s32(v & M32) for v in q]
        kx, ky = rnd.randint(1, 200), rnd.randint(1, 100)
        rec = (box[0] & M32, box[1] & M32, box[2] & M32, box[3] & M32, rid & M32)
        # Speicher
        mu.mem_write(BLK, b"\0" * 0x500)
        for k in range(12):
            mu.mem_write(BLK + B_STAB + 4 * k, struct.pack("<I", stv[k]))
        for k in range(4):
            mu.mem_write(BLK + B_SCTR + 4 * k, struct.pack("<I", ctr[k]))
        mu.mem_write(BLK + F.B_PCNT, struct.pack("<I", pc))
        mu.mem_write(REC, struct.pack("<5I", *rec[:4], 0) + struct.pack("<I", rec[4]))
        mu.mem_write(OUT, struct.pack("<4i", *q) + b"\0" * 0x40)
        sp = STK - 0x200
        args = [BLK, REC, R_CODES[r], OUT, kx, ky, ts, int(ts_ok), OUT + 0x10, OUT + 0x20, OUT + 0x24, OUT + 0x28]
        mu.mem_write(sp, struct.pack("<8I", *[a & M32 for a in args[4:]]))
        for rg, v in zip((UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3), args[:4]):
            mu.reg_write(rg, v)
        mu.reg_write(UC_ARM_REG_SP, sp); mu.reg_write(UC_ARM_REG_LR, RET)
        writes.clear(); ins[0] = 0
        mu.emu_start(ent, RET, count=200000)
        ret = mu.reg_read(UC_ARM_REG_R0)
        est = list(struct.unpack("<12I", mu.mem_read(BLK + B_STAB, 48)))
        ectr = list(struct.unpack("<4I", mu.mem_read(BLK + B_SCTR, 16)))
        oq = list(struct.unpack("<4i", mu.mem_read(OUT + 0x10, 16)))
        okx, oky, emode = struct.unpack("<3i", mu.mem_read(OUT + 0x20, 12))
        rec_py = rec if rec[0] <= 0x7FFF and rec[1] <= 0x7FFF else (rec[0], rec[1], 0, 0, rec[4])
        stv, ctr, out, mode = SR.step(stv, ctr, r, rec_py, pc, ts, ts_ok, (q, kx, ky) if r == "A" else None)
        assert est == stv and ectr == ctr and ret == (1 if out else 0) and emode == mode, \
            (i, r, est, stv, ectr, ctr, ret, out, emode, mode)
        if out:
            assert (oq, okx, oky) == (list(out[0]), out[1], out[2]), (i, oq, okx, oky, out)
            if mode in (2, 3):                                   # gehaltenes Paar liegt in der aktuellen Box
                assert all(rec[0] <= oq[k] < rec[0] + rec[2] for k in (0, 2)) and \
                    all(rec[1] <= oq[k] < rec[1] + rec[3] for k in (1, 3)), (oq, rec)
        for a, sz in writes:
            okw = (BLK + B_STAB <= a and a + sz <= BLK + B_STAB + 48) or (BLK + B_SCTR <= a and a + sz <= BLK + B_SCTR + 16) \
                or (OUT + 0x10 <= a and a + sz <= OUT + 0x2c) or (STK - 0x10000 <= a < STK)
            assert okw, f"Schreiben ausserhalb {a:#x}"
        maxstk = max(maxstk, max([sp - a for a, sz in writes if STK - 0x10000 <= a < STK] or [0]))
        modes[mode] += 1
        maxins = max(maxins, ins[0])
    return dict(n=n, modes=dict(sorted(modes.items())), ins=maxins, stk=maxstk)


# ===========================================================================
def selftest_groups():
    sys.path.insert(0, str(ROOT / "tools"))
    import apply_patch as ap
    import build_all as ba
    ok68, ok66 = ba.STAGES["68"][2].split(","), ba.STAGES["66"][2].split(",")
    assert not ap.check_groups(ok68), ap.check_groups(ok68)
    assert [{"FD3CA": "FD3CS"}.get(x, x) for x in ok66 if not x.startswith("V")] == [x for x in ok68 if not x.startswith("V")]
    bad = {"FD3CS + FD3CA": ok68 + ["FD3CA"], "FD3CS + FD3CG": ok68 + ["FD3CG"], "FD3CS ohne FD3M": [x for x in ok68 if x != "FD3M"],
           "FD3CS mit EYE2C3": [x if x != "EYE2C4" else "EYE2C3" for x in ok68],
           "68 mit Version 66": [x for x in ok68 if not x.startswith("V")] + ["VN66A", "VN66B", "V66A", "V66B", "VN68A"]}
    for k, lst in bad.items():
        assert ap.check_groups(lst), f"nicht abgewiesen: {k}"
    return f"apply_patch-Gruppen: 68 gueltig, {len(bad)} Negativfaelle abgewiesen"


def image_diff():
    out, bad = [], 0
    V = [(0x0200011C, 0x0200011D), (0x02000166, 0x02000168), (0x020001F0, 0x020001F4), (0x0202001C, 0x0202001D),
         (0x02020066, 0x02020068)]
    for tag, base, allowed in (("s68", "s66", V + [(FD3C_ADDR, F.FD3M_ADDR)]), ("s13r69", "s13r67", V)):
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
        out.append(f"{tag} vs {base}: " + ", ".join(f"{x:#x}..{y - 1:#x}" for x, y in rr) +
                   f"; unerwartet: {unexp or 'keine'}")
        bad += len(unexp)
    a = (ROOT / "build/fwdc230b_dec_s66.bin").read_bytes()
    b = (ROOT / "build/fwdc230b_dec_s68.bin").read_bytes()
    for lo, hi, nm in ((0x02AA2000, 0x02AA8000, "Caves Stufe 15/B&W"), (0x02AA8000, 0x02AAD000, "eye2/CAVE4E/CAVEV3"),
                       (0x02AB4000, 0x02AE0000, "Modell"), (0x02AE0000, 0x02AE4000, "FD3SC")):
        same = a[lo - ROM_BASE:hi - ROM_BASE] == b[lo - ROM_BASE:hi - ROM_BASE]
        out.append(f"  {nm} {lo:#x}..{hi - 1:#x}: {'bytegleich 1.66' if same else 'VERSCHIEDEN'}")
        bad += not same
    return out, bad


def main():
    ap = argparse.ArgumentParser()
    for o in ("--entries", "--check", "--quick", "--diff", "--gui"):
        ap.add_argument(o, action="store_true")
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
    print(f"FD3CS: {len(res['FD3CS'][1])} B @ {FD3C_ADDR:#x} (Ende {FD3C_ADDR + len(res['FD3CS'][1]):#x}), {info['insn']} Insn, "
          f"max sub sp {info['max_sub']}, extern {[hex(x) for x in info['ext']]}; FD3SC bytegleich")
    u = selftest_stab_unit(res["FD3CS"][1], info["sym"], 3000 if a.quick else 30000, 1681)
    print(f"stab_step (ARM) == stab_ref.step: {u['n']} Zufallsfaelle, Modi {u['modes']}, max {u['ins']} Insn, Stack {u['stk']} B, "
          f"Schreiben nur Zustand/Zaehler/Ausgabe/Stack")
    resf, finfo = F.build()
    F._SYM.update(finfo["FD3CT"]["sym"])
    resc, _i1, _i2 = C.build()
    resa, _ia = A.build()
    resall = A.register_blob(resf, resc, resa)
    resall["FD3CS"] = res["FD3CS"]
    tot, agg, out = run_fds_tests(resall, a.quick)
    print(f"FDS (FD3CS == Referenz 1.68, alle Regionen + Dump + CAVE4C): {tot} Producer-Laeufe")
    print("\n".join(out))
    print(f"  gesamt: Stack max {agg['stk']} B; Producer max {agg['ins']} Insn (<= {LIM_INS_S}; 1.66 {agg['ins_g']}); "
          f"Kopierphase max {agg['cp']} (1.66 {agg['cp_g']}); Invalidate-Zeilen max {agg['lines']} (1.66 {agg['lines_g']})")
    print("  " + selftest_groups())
    print(f"Selbsttests 1.68 OK ({time.time() - t0:.0f} s)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
