#!/usr/bin/env python3
"""
build_stage_near.py — Stufe 1.72 (Rueckweg 1.73): 1.68 + Vorgabe "kameranahes Auge" bei gedrehtem Kopf (Yaw).
Notiz: notes/stage_fd3.md Abschnitt 23.

  FD3CN  C-Blob 0x02AAD000 (Slot wie FD3CS; tools/fd3/fd3_glue.c -DFD3_NEAR=1 auf den FD3CS-Schaltern): wie 1.68; zusaetzlich
         Befund aus dem AHFD-Yaw (Rohliste +0x44) mit Hysterese 3, bei Vorgabe beide Augen-Slots des ersetzten Records auf
         das nahe Auge (CAVE4C: Totband -> gewaehlter Slot = nahes Auge). Zustand Block +0x390..+0x398, Zaehler
         +0x39C..+0x3A8. Dump Layout 5. FD3SC, Hooks, Modell unveraendert. Basis 1.68 (nicht 1.70/RAM).

  PYTHONPATH=build/pytools:build/pylib python3 tools/cave/build_stage_near.py [--quick|--entries|--check|--diff]
Image 72 = Stufe 68 mit FD3CN statt FD3CS + Version 1.72; 13r73 = Stufe 13 mit Version 1.73.
"""
import argparse, random, struct, sys, tempfile, time
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT / "tools/cave"))
sys.path.insert(0, str(ROOT / "tools/fd3"))
import build_stage_fd3 as F                     # noqa: E402
import build_stage_sdlog as S                   # noqa: E402
import build_stage_crop as C                    # noqa: E402
import build_stage_aniso as A                   # noqa: E402
import build_stage_starts as ST                 # noqa: E402
import build_stage_eye2 as e2                   # noqa: E402
import build_stage13 as s13                     # noqa: E402
import near_ref as NR                           # noqa: E402

ROM_BASE, M32 = 0x02000000, 0xFFFFFFFF
FD3C_ADDR = F.FD3C_ADDR
B_NW0, B_NW1, B_NW2 = 0x390, 0x394, 0x398
B_NSW, B_NL, B_NNONE, B_NR = 0x39C, 0x3A0, 0x3A4, 0x3A8
K_LAYOUT_N = 5
VERSIONS = {72: "fd3 1.68 + nahes Auge bei Yaw (FD3CN)", 73: "Rollback 13r nach Stufe 1.72"}
DESC_CN = ("C-Blob fd3 1.72 (zig, fd3_glue.c -DFD3_DIAG=1 -DFD3_HIRAM=1 -DFD3_FAST=1 -DFD3_CROP=1 -DFD3_ANISO=1 "
           "-DFD3_GRP=1 -DFD3_STAB=1 -DFD3_NEAR=1 -DEA_AVGX=4 -DEA_AVGY=2 -DFD3_CONF_THR=160): wie FD3CS (1.68); bei AHFD-Yaw "
           ">= +22 bzw. <= -22 (Rohliste +0x44, Hysterese 3 Ergebnisse, Track-ID) beide Augen-Slots des ersetzten Records "
           "auf das kameranahe Auge (Yaw > 0: bildrechtes); Zustand Block +0x390, Zaehler +0x39C; Dump Layout 5; "
           "Sprungtabelle 0x02AAD000; schliesst FD3C..FD3CS, FD3CR aus")


def cn_defines():
    return ST.cs_defines() + ["-DFD3_NEAR=1"]


def build_cn():
    v = e2.zig("version", capture=True).stdout.strip()
    assert v == F.ZIG_VERSION
    td = Path(tempfile.mkdtemp())
    elf = td / "fd3cn.elf"
    e2.zig("cc", *F.CFLAGS, *cn_defines(), "-I", str(F.FD3_DIR), str(F.FD3_DIR / "fd3_glue.c"), "-o", str(elf),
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
    code, mdl, sym, cend = build_cn()
    assert FD3C_ADDR + len(code) <= F.FD3M_ADDR, f"FD3CN {len(code)} > Slot"
    assert rd(FD3C_ADDR, len(code)) == b"\xff" * len(code)
    sys.path.insert(0, str(ROOT / "tools"))
    from apply_patch import PATCHES
    assert PATCHES["FD3M"][2] == mdl, "Modell != FD3M"
    info = A.audit_blob_a(code, cend)
    info["sym"] = sym
    scode, _ = C.build_sc()
    assert scode == PATCHES["FD3SC"][2]
    return {"FD3CN": (FD3C_ADDR, code, DESC_CN)}, info


def version_entries():
    out = {}
    for n, d in VERSIONS.items():
        out[f"VN{n}A"] = (0x0200011C, b"\x0c", bytes([n]), f"Binaeres Versionsfeld KopieA: 1.{n} ({d})")
        out[f"VN{n}B"] = (0x0202001C, b"\x0c", bytes([n]), f"Binaeres Versionsfeld KopieB: 1.{n}")
        out[f"V{n}A"] = (0x02000166, b"12", str(n).encode(), f"ASCII KopieA: Menue 'Ver:1.{n}'")
        out[f"V{n}B"] = (0x02020066, b"12", str(n).encode(), f"ASCII KopieB: 1.{n}")
    return out


# ===========================================================================
# Referenz 1.72 = Referenz 1.68 (ST.ref_pre_s) + nr_step/nr_force (near_ref.py)
# ===========================================================================
_ORIG_PRE_S = ST.ref_pre_s
_ORIG_SLOT_S = ST.ref_slot_s


def ref_obs(m, ctx):
    """Spiegel von nr_obs: (Befund oder None, Yaw)."""
    lvs = ctx["lvs"]
    fds = m.r32(lvs + 0x9740)
    if not F.ptr_ok(fds, 0x100): return None, 0
    fdls = m.r32(fds + 0x20)
    if not F.ptr_ok(fdls, 0x30): return None, 0
    cnt = m.r32(fdls + 0x28)
    if cnt > 16 or ctx["midx"] >= cnt: return None, 0
    raw = m.r32(fds + 0x4c)
    if not F.ptr_ok(raw, 16 * 0x60): return None, 0
    e = raw + ctx["midx"] * 0x60
    if m.r32(e + 0x4c) != m.r32(ctx["rec"] + 0x14): return None, 0
    y = F.s32(m.r32(e + 0x44))
    return NR.obs_of(y), y


def ref_pre_n(m, ctx, os_, planes, track, inval_log, diag=False):
    """1.68-Referenz; der Befund wird VOR dem Lauf aus dem Eingangsspeicher bestimmt (nr_obs liest nur Rohliste/
    fds/fdls/Record, die der Lauf nicht schreibt), danach Zustand/Zaehler und bei Ersetzung die Slots wie nr_force."""
    o, yaw = ref_obs(m, ctx)
    rid = m.r32(ctx["rec"] + 0x14)
    rp, info = _ORIG_PRE_S(m, ctx, os_, planes, track, inval_log, diag)
    b = info.get("blk")
    if not b:
        return rp, info
    W = lambda off, v: m.wr(b + off, 4, v & M32)
    R_ = lambda off: m.r32(b + off)
    w, ret = NR.step([R_(B_NW0), R_(B_NW1), R_(B_NW2), R_(B_NSW)], o, rid)
    W(B_NW0, w[0]); W(B_NW1, w[1]); W(B_NW2, w[2]); W(B_NSW, w[3])
    P = ret >> 8
    knear = ret
    if info.get("subst"):
        a = b + F.B_REC
        kx, ky = R_(F.B_REC + 0x24) >> 1, R_(F.B_REC + 0x28) >> 1
        s1 = (R_(F.B_REC + 0x1c) + kx, R_(F.B_REC + 0x20) + ky)
        s2 = (R_(F.B_REC + 0x2c) + kx, R_(F.B_REC + 0x30) + ky)
        s1n, s2n, ci = NR.force(P, s1, s2)
        W(F.B_REC + 0x1c, s1n[0] - kx); W(F.B_REC + 0x20, s1n[1] - ky)
        W(F.B_REC + 0x2c, s2n[0] - kx); W(F.B_REC + 0x30, s2n[1] - ky)
        off = (B_NL, B_NNONE, B_NR)[ci]
        W(off, R_(off) + 1)
        knear |= 1 << 16
        info["near"] = (P, s1n)
    info["f"]["kyaw"], info["f"]["knear"] = yaw, knear
    _NX["log"].append((o, P, bool(info.get("subst"))))
    return rp, info


def ref_slot_n(d, base, kind, mi, ctx, info, r0, q0, pcnt, blkv):
    _ORIG_SLOT_S(d, base, kind, mi, ctx, info, r0, q0, pcnt, blkv)
    f, rm, blk = info["f"], A._AX["rm"], info["blk"]
    Wd = lambda o, v: C._w(d, base + o, v)
    Wd(0x1b0, f.get("kyaw", 0)); Wd(0x1b4, f.get("knear", 0)); Wd(0x1b8, rm.r32(blk + B_NW0))


_NX = {"log": []}
_ORIG_BUILD = A.FSceneA.build


def build_yaw(self, *a, **kw):
    """FSceneA.build + Yaw im Rohlisteneintrag des Hauptgesichts (Phasen frontal/+-45, Aussetzer, Fehlvorzeichen)."""
    b = _ORIG_BUILD(self, *a, **kw)
    st = self.__dict__.setdefault("_yaw", dict(turn=0, left=0))
    r = self.rnd
    if st["left"] <= 0:
        st["turn"], st["left"] = r.choice((0, 0, 45, -45, 30, -90)), r.randint(3, 12)
    st["left"] -= 1
    y = st["turn"] if r.random() > 0.25 else r.choice((0, -st["turn"], 22, -22, 21))
    b["mem"].wr(F.A_RAW + self.midx * 0x60 + 0x44, 4, y & M32)
    return b


class near_ref:
    def __init__(self, yaw=True):
        self.yaw = yaw

    def __enter__(self):
        self.st = ST.starts_ref().__enter__()
        self.old = (F.ref_pre, C.ref_slot, C.K_LAYOUT, A.FSceneA.build)
        F.ref_pre = ref_pre_n
        C.ref_slot = ref_slot_n
        C.K_LAYOUT = K_LAYOUT_N
        if self.yaw:
            A.FSceneA.build = build_yaw
        _NX["log"] = []
        return self

    def __exit__(self, *a):
        F.ref_pre, C.ref_slot, C.K_LAYOUT, A.FSceneA.build = self.old
        self.st.__exit__(*a)
        return False


def run_fds_ref(res, quick):
    """A.selftest_fds_a mit FD3CN (als 'FD3CA') gegen die 1.72-Referenz (mit Yaw-Folgen); Budget gegen FD3CS."""
    plan = [("LOW", "modes", 4 if quick else 14, 10 if quick else 16, False),
            ("HE", "modes", 1 if quick else 4, 12, False),
            ("HA", "modes", 1 if quick else 3, 12, False),
            ("LOW", "ext", 2 if quick else 8, 8, False),
            ("LOW", "modes", 1 if quick else 3, 8, True)]
    r2 = dict(res)
    r2["FD3CA"], r2["FD3CG"] = res["FD3CN"], res["FD3CS"]
    out, tot, agg = [], 0, dict(stk=0, ins=0, ins_g=0)
    obs, pv = Counter(), Counter()
    with near_ref(True):
        for k, (lay, mode, ns, nf, fov) in enumerate(plan):
            _NX["log"] = []
            with F.layout(lay, True), F.fastcfg():
                r = A.selftest_fds_a(r2, ns, nf, 7200 + 11 * k, mode, fov)
            for o, P, sub in _NX["log"]:
                obs["Befund " + ("keiner" if o is None else "012"[o])] += 1
                if sub:
                    pv[("keine", "links", "rechts")[P] if P in (0, 1, 2) else "?"] += 1
            tot += r["frames"]
            agg["stk"] = max(agg["stk"], r["stk"]); agg["ins"] = max(agg["ins"], r["ins"][0])
            agg["ins_g"] = max(agg["ins_g"], r["ins_g"][0])
            assert r["stk"] <= F.LIM_STACK and r["ins"][0] <= ST.LIM_INS_S
            out.append(f"  [{lay}/{mode}{'/Uebersicht' if fov else ''}] {r['frames']} Laeufe == Referenz; {r['stat']}")
    out.append(f"  Befunde {dict(obs)}; Ersetzungen mit Vorgabe {dict(pv)}")
    return tot, agg, out


def selftest_diff0(res, n_seq, n_frames, seed):
    """Yaw 0 (kein Signal): FD3CN == FD3CS (1.68) — alle Regionen ausser Block +0x390..+0x3AB, Dump-Layoutwort und
    Slot +0x1b0..+0x1bb; Register, OS-Aufrufe, Invalidate-Folge."""
    import numpy as np
    rnd = random.Random(seed)
    nr = np.random.default_rng(seed)
    es, en = F.Emu(res, "FD3CS"), F.Emu(res, "FD3CN")
    L = F.L_LVS
    frames = 0
    for sq in range(n_seq):
        geom, ab, iod = A.scene_pick(rnd, "modes")
        scn = A.FSceneA(rnd, nr, geom, ab, iod_fd=iod, qbody=rnd.random() < 0.5)
        state = [0] * 6
        S_, D_ = e2.fresh_words(rnd)
        lvc, t = rnd.getrandbits(32), rnd.randrange(1 << 20)
        keep = {}
        for fr in range(n_frames):
            b = scn.build(state, S_, D_, off_e=0.2, blank=rnd.random() < 0.05, lvcnt=lvc)
            e2.caller_frame(b["mem"], scn.g)
            mm = b["mem"]
            assert mm.r32(F.A_RAW + scn.midx * 0x60 + 0x44) == 0
            seq = F.otm_seq_default(rnd, t, n=24)
            regs = e2.init_regs(dict(g=scn.g, midx=scn.midx), rnd)
            out = {}
            for nm, emu in (("S", es), ("N", en)):
                m = F.copy_mem(mm)
                if nm in keep:
                    m.reg[F.HEAP][:] = keep[nm][0]
                    m.wr(L + F.OFF_PTR, 4, keep[nm][1]); m.wr(L + F.OFF_PCHK, 4, keep[nm][1] ^ F.PTR_MAGIC)
                os_ = C.KOS(seq, tick=50)
                st = C.run_producer_k(emu, dict(mem=m, planes=b["planes"], regs=regs), os_, None)
                assert not st["errors"], (nm, st["errors"][:3])
                out[nm] = (m, st, os_)
                keep[nm] = (bytes(m.reg[F.HEAP]), m.r32(L + F.OFF_PTR))
            (ms, ss, os_s), (mn, sn, os_n) = out["S"], out["N"]
            blk = ms.r32(L + F.OFF_PTR)
            kb = C.kvalid(ms, blk) if blk else 0
            for base in ms.reg:
                if base == F.STK_LO:
                    continue
                a_, b_ = bytearray(ms.reg[base]), bytearray(mn.reg[base])
                if blk and base <= blk < base + len(a_):
                    o = blk - base
                    a_[o + 0x390:o + 0x3AC] = b_[o + 0x390:o + 0x3AC]
                if kb and base <= kb < base + len(a_):
                    o = kb - base
                    a_[o + 0xc:o + 0x10] = b_[o + 0xc:o + 0x10]
                    for k in range(3):
                        so = o + C.K_SLOT0 + k * C.K_SLOTSZ + 0x1b0
                        a_[so:so + 12] = b_[so:so + 12]
                if a_ != b_:
                    dif = [i for i in range(len(a_)) if a_[i] != b_[i]]
                    raise AssertionError(f"Speicher {base:#x}+{dif[0]:#x}..{dif[-1]:#x} FD3CN != FD3CS bei Yaw 0")
            assert (ss["pc"], ss["regs"]) == (sn["pc"], sn["regs"])
            assert os_s.log == os_n.log and (os_s.n_otm, os_s.extra) == (os_n.n_otm, os_n.extra)
            assert ss["inval"] == sn["inval"]
            if blk:
                assert mn.r32(blk + B_NW0) & 0xFF == 0, "Vorgabe ohne Yaw"
            frames += 1
            state = [mn.r32(L + s13.STATE_OFF + 4 * k) for k in range(6)]
            lvc = (lvc + rnd.randrange(1, 5)) & M32
            t += rnd.randrange(30, 120)
            scn.step_motion()
    return frames


def selftest_unit(code, sym, n, seed):
    """nr_step direkt (ARM) gegen near_ref.step: Zufallszustaende/-Yaws/-IDs/Zeigerfehler; Schreiben nur Zustand,
    Wechselzaehler, Ausgabe, Stack."""
    from unicorn import Uc, UC_ARCH_ARM, UC_MODE_ARM, UC_HOOK_MEM_WRITE
    from unicorn.arm_const import UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_SP, UC_ARM_REG_LR
    mu = Uc(UC_ARCH_ARM, UC_MODE_ARM)
    mu.mem_map(ROM_BASE + 0xA00000, 0x200000)
    mu.mem_write(FD3C_ADDR, code)
    BLK, LVS, FDS, FDLS, RAW, REC, CTX, OUT, STK, RET = (0x40000000, 0x40100000, 0x40200000, 0x40210000, 0x40220000,
                                                         0x40230000, 0x40240000, 0x40250000, 0x40310000, 0x02AA0000)
    mu.mem_map(0x40000000, 0x400000)
    mu.mem_write(RET, b"\x1e\xff\x2f\xe1")
    writes = []
    mu.hook_add(UC_HOOK_MEM_WRITE, lambda uc, acc, a, sz, v, u: writes.append((a, sz)))
    rnd = random.Random(seed)
    w = [0, 0, 0, 0]
    ret_hist = Counter()
    for i in range(n):
        if rnd.random() < 0.02:
            w = [rnd.getrandbits(32) for _ in range(4)]
        rid = rnd.choice((5, 5, 5, 6, rnd.getrandbits(32)))
        yaw = rnd.choice((0, 0, 45, 45, -45, -45, 21, 22, -21, -22, 90, -90, rnd.getrandbits(32)))
        midx, cnt = rnd.choice(((0, 1), (1, 3), (2, 2), (16, 16))), None
        midx, cnt = midx
        fault = rnd.choice(["none"] * 8 + ["fds", "fdls", "raw", "cnt", "tid"])
        mu.mem_write(BLK, b"\0" * 0x400)
        for k, o in enumerate((B_NW0, B_NW1, B_NW2, B_NSW)):
            mu.mem_write(BLK + o, struct.pack("<I", w[k]))
        mu.mem_write(LVS + 0x9740, struct.pack("<I", FDS if fault != "fds" else FDS + 2))
        mu.mem_write(FDS + 0x20, struct.pack("<I", FDLS if fault != "fdls" else 0))
        mu.mem_write(FDS + 0x4c, struct.pack("<I", RAW if fault != "raw" else 0xC0000000))
        mu.mem_write(FDLS + 0x28, struct.pack("<I", cnt if fault != "cnt" else midx))
        e = RAW + (midx % 16) * 0x60
        mu.mem_write(e + 0x44, struct.pack("<I", yaw & M32))
        mu.mem_write(e + 0x4c, struct.pack("<I", rid if fault != "tid" else rid ^ 1))
        mu.mem_write(REC + 0x14, struct.pack("<I", rid))
        mu.mem_write(CTX, struct.pack("<12I", LVS, 0, 0, 0, 0, 0, REC, midx, 0, 0, 0, 0))
        mu.reg_write(UC_ARM_REG_R0, BLK); mu.reg_write(UC_ARM_REG_R1, CTX); mu.reg_write(UC_ARM_REG_R2, OUT)
        mu.reg_write(UC_ARM_REG_SP, STK); mu.reg_write(UC_ARM_REG_LR, RET)
        writes.clear()
        mu.emu_start(sym["nr_step"], RET, count=100000)
        ret = mu.reg_read(UC_ARM_REG_R0)
        ew = [struct.unpack("<I", mu.mem_read(BLK + o, 4))[0] for o in (B_NW0, B_NW1, B_NW2, B_NSW)]
        eyaw = struct.unpack("<i", mu.mem_read(OUT, 4))[0]
        ok_path = fault == "none" and midx < cnt and cnt <= 16
        o = NR.obs_of(F.s32(yaw & M32)) if ok_path else None
        w, rret = NR.step(w, o, rid)
        assert ew == w and ret == rret and eyaw == (F.s32(yaw & M32) if ok_path else 0), (i, fault, ew, w, ret, rret)
        for a, sz in writes:
            assert (BLK + B_NW0 <= a and a + sz <= BLK + B_NSW + 4) or a == OUT or STK - 0x1000 <= a < STK, hex(a)
        ret_hist[(rret & 0xFF, rret >> 8)] += 1
    return dict(n=n, hist=dict(sorted(ret_hist.items())))


def selftest_groups():
    sys.path.insert(0, str(ROOT / "tools"))
    import apply_patch as ap
    import build_all as ba
    ok72, ok68 = ba.STAGES["72"][2].split(","), ba.STAGES["68"][2].split(",")
    assert not ap.check_groups(ok72), ap.check_groups(ok72)
    assert [{"FD3CS": "FD3CN"}.get(x, x) for x in ok68 if not x.startswith("V")] == [x for x in ok72 if not x.startswith("V")]
    bad = {"FD3CN + FD3CS": ok72 + ["FD3CS"], "FD3CN + FD3CR": ok72 + ["FD3CR"], "FD3CN ohne FD3M": [x for x in ok72 if x != "FD3M"],
           "72 mit Version 68": [x for x in ok72 if not x.startswith("V")] + ["VN68A", "VN68B", "V68A", "V68B", "VN72A"]}
    for k, lst in bad.items():
        assert ap.check_groups(lst), f"nicht abgewiesen: {k}"
    return f"apply_patch-Gruppen: 72 gueltig, {len(bad)} Negativfaelle abgewiesen"


def image_diff():
    out, bad = [], 0
    V = [(0x0200011C, 0x0200011D), (0x02000166, 0x02000168), (0x020001F0, 0x020001F4), (0x0202001C, 0x0202001D),
         (0x02020066, 0x02020068)]
    for tag, base, allowed in (("s72", "s68", V + [(FD3C_ADDR, F.FD3M_ADDR)]), ("s13r73", "s13r69", V)):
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
        out.append(f"{tag} vs {base}: " + ", ".join(f"{x:#x}..{y - 1:#x}" for x, y in rr) + f"; unerwartet: {unexp or 'keine'}")
        bad += len(unexp)
    a = (ROOT / "build/fwdc230b_dec_s68.bin").read_bytes()
    b = (ROOT / "build/fwdc230b_dec_s72.bin").read_bytes()
    for lo, hi, nm in ((0x02AA2000, 0x02AA8000, "Caves Stufe 15/B&W"), (0x02AA8000, 0x02AAD000, "eye2/CAVE4E/CAVEV3"),
                       (0x02AB4000, 0x02AE0000, "Modell"), (0x02AE0000, 0x02AE4000, "FD3SC")):
        same = a[lo - ROM_BASE:hi - ROM_BASE] == b[lo - ROM_BASE:hi - ROM_BASE]
        out.append(f"  {nm} {lo:#x}..{hi - 1:#x}: {'bytegleich 1.68' if same else 'VERSCHIEDEN'}")
        bad += not same
    return out, bad


def main():
    ap = argparse.ArgumentParser()
    for o in ("--entries", "--check", "--quick", "--diff"):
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
    print(f"FD3CN: {len(res['FD3CN'][1])} B @ {FD3C_ADDR:#x} (Ende {FD3C_ADDR + len(res['FD3CN'][1]):#x}), {info['insn']} Insn, "
          f"max sub sp {info['max_sub']}, extern {[hex(x) for x in info['ext']]}")
    u = selftest_unit(res["FD3CN"][1], info["sym"], 3000 if a.quick else 30000, 1721)
    print(f"nr_step (ARM) == near_ref.step: {u['n']} Zufallsfaelle; (Befund, Vorgabe) {u['hist']}")
    resf, finfo = F.build()
    F._SYM.update(finfo["FD3CT"]["sym"])
    resc, _i1, _i2 = C.build()
    resa, _ia = A.build()
    ress, _is = ST.build()
    resall = A.register_blob(resf, resc, resa)
    resall["FD3CS"], resall["FD3CN"] = ress["FD3CS"], res["FD3CN"]
    for nm in ("FD3CS", "FD3CN"):
        if nm not in F.FAST_BLOBS:
            F.FAST_BLOBS += (nm,); F.DIAG_BLOBS += (nm,); F.HIRAM_BLOBS += (nm,); F.EYE2_FOR[nm] = "EYE2C4"
    with F.layout("LOW", True), F.fastcfg():
        n0 = selftest_diff0(resall, 3 if a.quick else 10, 10 if a.quick else 14, 7290)
    print(f"Yaw 0: FD3CN == FD3CS (1.68) in {n0} Laeufen (ausser neuen Feldern)")
    tot, agg, out = run_fds_ref(resall, a.quick)
    print(f"FDS mit Yaw-Folgen (FD3CN == Referenz 1.68 + near_ref, alle Regionen + Dump + CAVE4C): {tot} Laeufe")
    print("\n".join(out))
    print(f"  Stack max {agg['stk']} B, Producer max {agg['ins']} Insn (FD3CS {agg['ins_g']})")
    print("  " + selftest_groups())
    print(f"Selbsttests 1.72 OK ({time.time() - t0:.0f} s)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
