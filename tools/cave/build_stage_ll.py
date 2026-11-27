#!/usr/bin/env python3
"""
build_stage_ll.py — Stufe 2.10 (Rueckweg 2.11): Lastsenkung der eigenen Augensuche (fd3) auf Basis 2.08.
Notiz: notes/stage_fd3.md Abschnitt 27.

  FD3CL  C-Blob 0x02AAD000 (Slot wie FD3CM; tools/fd3/fd3_glue.c -DFD3_LL=1 auf den FD3CN-Schaltern + -DFD3_RAM=1):
         Producer wie FD3CN (1.72, nahes Auge bei Yaw), dazu
         - kompakte Modellkopie im RAM wie FD3CR (1.70); RAM-Zeiger/Pruefwort/Status in Block +0x418/+0x41C/+0x420
           (Eichfelder cal[0..2]; +0x390..+0x3A8 gehoeren FD3_NEAR),
         - Startgruppen ab dem Gewinner des letzten Ergebnisses (Block +0x424 = Gruppe | gerechnete Gruppen<<8),
           Abbruch sobald eine Gruppe beide Augen mit conf >= 160 bestaetigt (eye_grp.c eg_search_e),
         - keine CPU-/Modell-Eichung, keine Zeitmessung (FD3_MEAS aus, Hook HGF entfaellt).
  Image 210 = Stufe 208 mit FD3CL statt FD3CM, ohne HGF, Version 2.10; 13r211 = Stufe 13 mit Version 2.11.

  PYTHONPATH=build/pytools:build/pylib python3 tools/cave/build_stage_ll.py [--quick|--entries|--check|--diff]

Selbsttests:
  (1) FD3CLX (= FD3CL mit Abbruchschwelle 0, also immer alle Gruppen) gegen FD3CN (1.72) auf identischen Szenen,
      Stoerungen und Uhr: alle Speicherregionen gleich ausser Block +0x418..+0x427 und RAM-Block; Register, OS-Aufrufe
      (ohne RAM-malloc), Invalidate-Folge gleich; RAM-Block-Zustaende (malloc 0 / abgelehnt / unausgerichtet / Kopie
      beschaedigt), Kopie == erwartete Bytes, im RAM-Pfad kein Modell-Lesen aus dem Flash.
  (2) FD3CL gegen FD3CLX je Lauf aus IDENTISCHEM Zustand: gleich, oder (nur wenn FD3CL frueh abgebrochen hat) andere
      Augen; Statistik Abbruchquote und Befehle.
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
import build_stage_near as N                    # noqa: E402
import build_stage_ram as R                     # noqa: E402
import build_stage_eye2 as e2                   # noqa: E402
import build_stage13 as s13                     # noqa: E402

ROM_BASE, M32 = 0x02000000, 0xFFFFFFFF
FD3C_ADDR = F.FD3C_ADDR
B_RPTR, B_RCHK, B_RSTAT, B_LGRP = 0x418, 0x41C, 0x420, 0x424
HOOK_GF, HOOK_GF_ORIG = 0x02752FB4, "180a01eb"
VERSIONS = {210: "2.08 + fd3-Lastsenkung (FD3CL: RAM-Modell, frueher Gruppenabbruch, ohne Eichung/Messung)",
            211: "Rollback 13r nach Stufe 2.10"}
DESC_CL = ("C-Blob fd3 2.10 (zig, fd3_glue.c Schalter wie FD3CN + -DFD3_RAM=1 -DER_NT=6 -DFD3_LL=1): Producer wie FD3CN "
           "(1.72); Modell aus kompakter RAM-Kopie wie FD3CR (Zeiger Block +0x418, Status +0x420); Startgruppen ab letztem "
           "Gewinner (+0x424), Abbruch bei conf >= 160 (eg_search_e); ohne Eichung und Zeitmessung; schliesst FD3C..FD3CM aus")


def cl_defines(thr=None):
    d = N.cn_defines() + ["-DFD3_RAM=1", f"-DER_NT={R.ER_NT}", "-DFD3_LL=1"]
    return d + ([f"-DFD3_LL_THR={thr}"] if thr is not None else [])


def build_blob(defs, tag):
    v = e2.zig("version", capture=True).stdout.strip()
    assert v == F.ZIG_VERSION
    td = Path(tempfile.mkdtemp())
    elf = td / f"{tag}.elf"
    e2.zig("cc", *F.CFLAGS, *defs, "-I", str(F.FD3_DIR), str(F.FD3_DIR / "fd3_glue.c"), "-o", str(elf),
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
    assert rd(HOOK_GF, 4).hex() == HOOK_GF_ORIG
    sys.path.insert(0, str(ROOT / "tools"))
    from apply_patch import PATCHES
    out, infos = {}, {}
    for name, defs in (("FD3CL", cl_defines()), ("FD3CLX", cl_defines(0))):
        code, mdl, sym, cend = build_blob(defs, name.lower())
        assert FD3C_ADDR + len(code) <= F.FD3M_ADDR, f"{name} {len(code)} > Slot"
        assert rd(FD3C_ADDR, len(code)) == b"\xff" * len(code)
        assert PATCHES["FD3M"][2] == mdl, "Modell != FD3M"
        info = A.audit_blob_a(code, cend)
        info["sym"] = sym
        assert "eg_search_e" in sym or info["insn"] > 0
        out[name] = (FD3C_ADDR, code, DESC_CL if name == "FD3CL" else "Testblob FD3CL mit Abbruchschwelle 0")
        infos[name] = info
    # Sprungtabelle wie FD3CN: Eintraege 0..3 (pre/sel/post/menu), 4..6 bx lr, 7 b fd3_mline
    for name in out:
        tab = struct.unpack("<8I", out[name][1][:32])
        sym = infos[name]["sym"]
        tgt = lambda i: FD3C_ADDR + 4 * i + 8 + ((tab[i] & 0xFFFFFF) << 2)
        assert tgt(0) == sym["fd3_pre"] and tab[4] == tab[5] == tab[6] == 0xE12FFF1E and tab[7] >> 24 == 0xEA, name
        assert "fd3_gf" not in sym and "cal_run" not in sym and "mt_pre" not in sym, name
    return out, infos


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


# ===========================================================================
# (1) FD3CLX == FD3CN (+ RAM-Block-Zustaende)
# ===========================================================================
def _scene_frame(rnd, scn, state, S_, D_, lvc, t, fr):
    scn.eye_drop = [rnd.random() < 0.15, rnd.random() < 0.15]
    b = scn.build(state, S_, D_, off_e=0.2, blank=rnd.random() < 0.05, lvcnt=lvc)
    e2.caller_frame(b["mem"], scn.g)
    mm = b["mem"]
    L = F.L_LVS
    seq, inj = F.otm_seq_default(rnd, t, n=24), None
    fk = rnd.choice(["none"] * 6 + ["ring2", "ptr", "otm", "slow", "94ee", "tid", "cnt"]) if fr else "none"
    if fk == "ring2": inj = F.ring_inject(2, adv=2)
    elif fk == "ptr": inj = F.ring_inject(2, ptr=F.ALT_FB)
    elif fk == "otm": seq[rnd.randrange(5)] = (-1, 0)
    elif fk == "slow": seq = [(0, t)] * 2 + [(0, t + 60)] * 22
    elif fk == "94ee": mm.wr(L + 0x94ee, 2, 2)
    elif fk == "tid": mm.wr(F.A_RAW + scn.midx * 0x60 + 0x4c, 4, scn.fid ^ 0x100)
    elif fk == "cnt": mm.wr(F.A_FDLS + 0x28, 4, scn.midx)
    return b, mm, seq, inj, fk


def _restore(m, keep):
    L = F.L_LVS
    m.reg[F.HEAP][:] = keep[0]
    m.wr(L + F.OFF_PTR, 4, keep[1]); m.wr(L + F.OFF_PCHK, 4, keep[1] ^ F.PTR_MAGIC)
    if keep[1] and (keep[2] % 64) == 63:              # Eichlauf von FD3CN (pcnt % 64 == 0) im Differenztest vermeiden
        m.wr(keep[1] + F.B_PCNT, 4, keep[2] + 1)


def _keep(m):
    L = F.L_LVS
    p = m.r32(L + F.OFF_PTR)
    return bytes(m.reg[F.HEAP]), p, m.r32(p + F.B_PCNT) if F.ptr_ok(p, F.BLK_SIZE) else 0


def selftest_x(res, n_seq, n_frames, seed, mode="modes", rmode="heap", corrupt=False):
    import numpy as np
    rnd = random.Random(seed)
    nr = np.random.default_rng(seed)
    en, ex = F.Emu(res, "FD3CN"), F.Emu(res, "FD3CLX")
    L = F.L_LVS
    exp = R.ref_copy()
    raddr = {"heap": None, "zero": 0, "rej": 0xC0000000, "unal": F.HEAP + 0x7602}[rmode]
    stat = Counter()
    frames, ins_d = 0, []
    for sq in range(n_seq):
        geom, ab, iod = A.scene_pick(rnd, mode)
        scn = A.FSceneA(rnd, nr, geom, ab, iod_fd=iod, qbody=rnd.random() < 0.5)
        state = [0] * 6
        S_, D_ = e2.fresh_words(rnd)
        lvc, t = rnd.getrandbits(32), rnd.randrange(1 << 20)
        keep, nrm = {}, 0
        for fr in range(n_frames):
            b, mm, seq, inj, fk = _scene_frame(rnd, scn, state, S_, D_, lvc, t, fr)
            regs = e2.init_regs(dict(g=scn.g, midx=scn.midx), rnd)
            out = {}
            for name, emu in (("N", en), ("X", ex)):
                m = F.copy_mem(mm)
                if name in keep:
                    _restore(m, keep[name])
                if name == "X" and corrupt and fr == n_frames // 2 and "X" in keep and keep["X"][1]:
                    rp = m.r32(keep["X"][1] + B_RPTR)
                    if rp and m.find(rp, R.R_SIZE)[0] is not None and m.r32(rp + 0x10) == 1:
                        a = rp + R.R_DATA + rnd.randrange(R.R_BYTES)
                        m.wr(a, 1, m.r8(a) ^ 0x40)
                        stat["Kopie beschaedigt"] += 1
                os_ = R.ROS(seq, raddr=raddr, tick=50) if name == "X" else C.KOS(seq, tick=50)
                rreg = None
                if name == "X":
                    rr = raddr if raddr is not None else F.HEAP + 0x7600
                    rreg = (rr,) if rr and rr % 4 == 0 and F.ptr_ok(rr, R.R_SIZE) else None
                st = R.run_k(emu, m, b["planes"], regs, os_, inj, rreg)
                assert not st["errors"], (name, fk, st["errors"][:3])
                out[name] = (m, st, os_)
                keep[name] = _keep(m)
            (mn, sn, os_n), (mx, sx, os_x) = out["N"], out["X"]
            blk = mn.r32(L + F.OFF_PTR)
            assert blk == mx.r32(L + F.OFF_PTR)
            rp = mx.r32(blk + B_RPTR) if blk else 0
            for base in mn.reg:
                if base == F.STK_LO:
                    continue
                a_, b_ = bytearray(mn.reg[base]), bytearray(mx.reg[base])
                if blk and base <= blk < base + len(a_):
                    o = blk - base
                    assert a_[o + 0x418:o + 0x430] == bytes(0x18), "FD3CN hat Eichfelder geschrieben (Eichlauf?)"
                    a_[o + 0x418:o + 0x428] = b_[o + 0x418:o + 0x428]
                if rp and base <= rp < base + len(a_) and F.ptr_ok(rp, R.R_SIZE):
                    o = rp - base
                    a_[o:o + R.R_SIZE] = b_[o:o + R.R_SIZE]
                if a_ != b_:
                    dif = [i for i in range(len(a_)) if a_[i] != b_[i]]
                    raise AssertionError(f"Speicher {base:#x}+{dif[0]:#x}..{dif[-1]:#x} ({len(dif)} B) FD3CLX != FD3CN ({fk})")
            assert (sn["pc"], sn["regs"]) == (sx["pc"], sx["regs"]), "Register"
            assert os_n.log == [x for x in os_x.log if x != ("malloc", R.R_SIZE)], ("OS", os_n.log, os_x.log)
            assert (os_n.n_otm, os_n.extra) == (os_x.n_otm, os_x.extra), "otm"
            assert sn["inval"] == sx["inval"], "Invalidate"
            acc = sx["acc"]
            assert acc["rout"] == 0 and acc["rw_out"] == 0, f"Zugriff am RAM-Block vorbei {acc}"
            rstat = mx.r32(blk + B_RSTAT) if blk else 0
            ok_ptr = rp and mx.r32(blk + B_RCHK) == rp ^ R.R_PTR_MAGIC and F.ptr_ok(rp, R.R_SIZE) and \
                mx.find(rp, R.R_SIZE)[0] is not None
            ram_ready = False
            if ok_ptr and mx.r32(rp) == R.R_MAGIC:
                stt, n = mx.r32(rp + 0x10), mx.r32(rp + 0xC)
                buf, off = mx.find(rp, R.R_SIZE)
                data = bytes(buf[off + R.R_DATA:off + R.R_DATA + R.R_BYTES])
                if stt == 1:
                    if not corrupt:
                        assert data == exp, "RAM-Kopie != erwartete kompakte Kopie"
                    stat["RAM fertig"] += 1
                    ram_ready = not (rstat & 0x200)
                elif stt == 0:
                    stat[f"RAM kopiert {n}/{R.R_NSEG}"] += 1
                else:
                    stat["RAM Fehler"] += 1
                    assert rstat & 0x200
            lg = mx.r32(blk + B_LGRP) if blk else 0
            searched = (lg >> 8) != 0
            if searched and ram_ready and keep.get("_ready_before"):
                assert acc["flash"] <= 384, f"Modell aus dem Flash gelesen trotz RAM-Pfad ({acc['flash']})"
                stat["Suche aus RAM"] += 1
            keep["_ready_before"] = ram_ready
            if searched:
                assert (lg & 0xFF) < 3 and (lg >> 8) == 3, f"Abbruch trotz Schwelle 0 ({lg:#x})"
            stat[f"rstat {rstat & 0x700:#x}"] += 1
            nrm += sum(1 for x in os_x.log if x == ("malloc", R.R_SIZE))
            assert nrm <= (1 if rmode in ("rej", "unal") else R.R_TRIES) and (rstat & 0xFF) == min(nrm, 0xFF), (nrm, rstat)
            assert F.STK_SP - sx["sp_min"] <= F.LIM_STACK, F.STK_SP - sx["sp_min"]
            stat["Stack max"] = max(stat.get("Stack max", 0), F.STK_SP - sx["sp_min"])
            ins_d.append(sx["ins"] - sn["ins"])
            frames += 1
            state = [mx.r32(L + s13.STATE_OFF + 4 * k) for k in range(6)]
            S_ = [mx.r32(L + e2.EYE2S_OFF + 4 * k) for k in range(4)]
            D_ = [mx.r32(L + e2.EYE2D_OFF + 4 * k) for k in range(3)]
            lvc = (lvc + rnd.randrange(1, 5)) & M32
            t += rnd.randrange(30, 120)
            scn.step_motion()
    return dict(frames=frames, stat=dict(sorted(stat.items())), dmin=min(ins_d), dmax=max(ins_d))


# ===========================================================================
# (2) FD3CL gegen FD3CLX aus identischem Zustand
# ===========================================================================
def selftest_early(res, n_seq, n_frames, seed, mode="modes"):
    import numpy as np
    rnd = random.Random(seed)
    nr = np.random.default_rng(seed)
    el, ex = F.Emu(res, "FD3CL"), F.Emu(res, "FD3CLX")
    L = F.L_LVS
    stat = Counter()
    ins_l, ins_x = [], []
    frames = 0
    for sq in range(n_seq):
        geom, ab, iod = A.scene_pick(rnd, mode)
        scn = A.FSceneA(rnd, nr, geom, ab, iod_fd=iod, qbody=rnd.random() < 0.5)
        state = [0] * 6
        S_, D_ = e2.fresh_words(rnd)
        lvc, t = rnd.getrandbits(32), rnd.randrange(1 << 20)
        keep = None
        for fr in range(n_frames):
            b, mm, seq, inj, fk = _scene_frame(rnd, scn, state, S_, D_, lvc, t, fr)
            regs = e2.init_regs(dict(g=scn.g, midx=scn.midx), rnd)
            out = {}
            for name, emu in (("X", ex), ("L", el)):
                m = F.copy_mem(mm)
                if keep:
                    _restore(m, keep)                    # beide aus dem Zustand von FD3CLX
                st = R.run_k(emu, m, b["planes"], regs, R.ROS(seq, tick=50), inj, (F.HEAP + 0x7600,))
                assert not st["errors"], (name, fk, st["errors"][:3])
                out[name] = (m, st)
            (mx, sx), (ml, sl) = out["X"], out["L"]
            blk = mx.r32(L + F.OFF_PTR)
            lgx, lgl = (mx.r32(blk + B_LGRP), ml.r32(blk + B_LGRP)) if blk else (0, 0)
            same = True
            for base in mx.reg:
                if base == F.STK_LO:
                    continue
                a_, b_ = bytearray(mx.reg[base]), bytearray(ml.reg[base])
                if blk and base <= blk < base + len(a_):
                    o = blk - base
                    a_[o + B_LGRP:o + B_LGRP + 4] = b_[o + B_LGRP:o + B_LGRP + 4]
                if a_ != b_:
                    same = False
            nl = lgl >> 8
            if nl:
                stat[f"Gruppen {nl}"] += 1
                ins_l.append(sl["ins"]); ins_x.append(sx["ins"])
            if not same:
                assert 0 < nl < 3, f"FD3CL weicht ab ohne fruehen Abbruch (Gruppen {nl}, {fk})"
                stat["abweichend (nach Abbruch)"] += 1
            elif nl and nl < 3:
                stat["gleich trotz Abbruch"] += 1
            assert (sx["pc"], sx["regs"][4:]) == (sl["pc"], sl["regs"][4:]) or not same
            assert F.STK_SP - sl["sp_min"] <= F.LIM_STACK
            stat["Stack max"] = max(stat.get("Stack max", 0), F.STK_SP - sl["sp_min"])
            frames += 1
            keep = _keep(mx)
            state = [mx.r32(L + s13.STATE_OFF + 4 * k) for k in range(6)]
            S_ = [mx.r32(L + e2.EYE2S_OFF + 4 * k) for k in range(4)]
            D_ = [mx.r32(L + e2.EYE2D_OFF + 4 * k) for k in range(3)]
            lvc = (lvc + rnd.randrange(1, 5)) & M32
            t += rnd.randrange(30, 120)
            scn.step_motion()
    return dict(frames=frames, stat=dict(sorted(stat.items())), ins_l=ins_l, ins_x=ins_x)


def selftest_groups():
    sys.path.insert(0, str(ROOT / "tools"))
    import apply_patch as ap
    import build_all as ba
    ok210, ok208 = ba.STAGES["210"][2].split(","), ba.STAGES["208"][2].split(",")
    assert not ap.check_groups(ok210), ap.check_groups(ok210)
    core = lambda l: [x for x in l if not x.startswith("V")]
    assert [{"FD3CM": "FD3CL"}.get(x, x) for x in core(ok208) if x != "HGF"] == core(ok210), (core(ok208), core(ok210))
    bad = {"FD3CL + FD3CM": ok210 + ["FD3CM"], "FD3CL + FD3CN": ok210 + ["FD3CN"], "HGF mit FD3CL": ok210 + ["HGF"],
           "FD3CL ohne FD3M": [x for x in ok210 if x != "FD3M"],
           "210 mit Version 208": core(ok210) + ["VN208A", "VN208B", "V208A", "V208B", "VN210A"]}
    for k, lst in bad.items():
        assert ap.check_groups(lst), f"nicht abgewiesen: {k}"
    return f"apply_patch-Gruppen: 210 gueltig, {len(bad)} Negativfaelle abgewiesen"


def image_diff():
    out, bad = [], 0
    V = [(0x0200011C, 0x0200011E), (0x02000164, 0x02000168), (0x020001F0, 0x020001F4), (0x0202001C, 0x0202001E),
         (0x02020064, 0x02020068)]
    for tag, base, allowed in (("s210", "s208", V + [(FD3C_ADDR, F.FD3M_ADDR), (HOOK_GF, HOOK_GF + 4)]),
                               ("s13r211", "s13r209", V)):
        a = (ROOT / f"build/fwdc230b_dec_{base}.bin").read_bytes()
        b = (ROOT / f"build/fwdc230b_dec_{tag}.bin").read_bytes()
        assert len(a) == len(b)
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
    b = (ROOT / "build/fwdc230b_dec_s210.bin").read_bytes()
    hk = b[HOOK_GF - ROM_BASE:HOOK_GF - ROM_BASE + 4].hex()
    out.append(f"  HGF {HOOK_GF:#x}: {hk} ({'Original bl 0x0279581c' if hk == HOOK_GF_ORIG else 'FALSCH'})")
    bad += hk != HOOK_GF_ORIG
    a = (ROOT / "build/fwdc230b_dec_s208.bin").read_bytes()
    for lo, hi, nm in ((0x02AA0000, FD3C_ADDR, "Caves vor fd3-Slot"), (F.FD3M_ADDR, 0x02BA0000, "Modell und Caves danach")):
        same = a[lo - ROM_BASE:hi - ROM_BASE] == b[lo - ROM_BASE:hi - ROM_BASE]
        out.append(f"  {nm} {lo:#x}..{hi - 1:#x}: {'bytegleich 2.08' if same else 'VERSCHIEDEN'}")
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
    res, infos = build()
    ver = version_entries()
    blq = lambda x: 'b"' + "".join(f"\\x{c:02x}" if c < 0x20 or c > 0x7e else chr(c) for c in x) + '"'
    if a.entries:
        addr, code, desc = res["FD3CL"]
        print(f'    "FD3CL": (0x{addr:08X}, b"\\xff"*{len(code)}, bytes.fromhex("{code.hex()}"),\n             "{desc}"),')
        for k, (addr, o, n, d) in ver.items():
            print(f'    "{k}": (0x{addr:08X}, {blq(o)}, {blq(n)},\n             "{d}"),')
        return 0
    if a.check:
        sys.path.insert(0, str(ROOT / "tools"))
        from apply_patch import PATCHES
        bad = 0
        items = {"FD3CL": (res["FD3CL"][0], b"\xff" * len(res["FD3CL"][1]), res["FD3CL"][1])}
        items.update({k: (x[0], x[1], x[2]) for k, x in ver.items()})
        for k, (addr, orig, code) in items.items():
            p = PATCHES.get(k)
            ok = p is not None and p[0] == addr and p[1] == orig and p[2] == code
            print(f"{k:7} {'OK' if ok else 'MISMATCH'}")
            bad += not ok
        return 1 if bad else 0
    t0 = time.time()
    for nm in ("FD3CL", "FD3CLX"):
        code, info = res[nm][1], infos[nm]
        print(f"{nm}: {len(code)} B @ {FD3C_ADDR:#x} (Ende {FD3C_ADDR + len(code):#x}, frei {F.FD3M_ADDR - FD3C_ADDR - len(code)} B), "
              f"{info['insn']} Insn, max sub sp {info['max_sub']}, extern {[hex(x) for x in sorted(info['ext'])]}")
    R._SYMS.update(infos["FD3CL"]["sym"])
    resf, finfo = F.build()
    F._SYM.update(finfo["FD3CT"]["sym"])
    resc, _i1, _i2 = C.build()
    resa, _ia = A.build()
    ress, _is = ST.build()
    resn, _in = N.build()
    resall = A.register_blob(resf, resc, resa)
    resall["FD3CS"], resall["FD3CN"] = ress["FD3CS"], resn["FD3CN"]
    resall["FD3CL"], resall["FD3CLX"] = res["FD3CL"], res["FD3CLX"]
    for nm in ("FD3CS", "FD3CN", "FD3CL", "FD3CLX"):
        if nm not in F.FAST_BLOBS:
            F.FAST_BLOBS += (nm,); F.DIAG_BLOBS += (nm,); F.HIRAM_BLOBS += (nm,); F.EYE2_FOR[nm] = "EYE2C4"
    plan = [("LOW", "modes", "heap", False, 3 if a.quick else 8, 10 if a.quick else 16),
            ("HE", "modes", "heap", False, 1 if a.quick else 3, 12),
            ("HA", "modes", "heap", True, 1 if a.quick else 3, 16),
            ("LOW", "ext", "heap", False, 2 if a.quick else 6, 8),
            ("LOW", "modes", "zero", False, 1, 20 if a.quick else 24),
            ("LOW", "modes", "rej", False, 1, 6), ("LOW", "modes", "unal", False, 1, 6)]
    tot = 0
    with N.near_ref(True):
        for k, (lay, mode, rm, cor, ns, nf) in enumerate(plan):
            with F.layout(lay, True), F.fastcfg():
                r = selftest_x(resall, ns, nf, 21000 + 13 * k, mode, rm, cor)
            tot += r["frames"]
            print(f"  (1) [{lay}/{mode}/malloc {rm}{'/Kopie beschaedigt' if cor else ''}] {r['frames']} Laeufe FD3CLX == FD3CN; "
                  f"{r['stat']}; Insn-Differenz {r['dmin']}..{r['dmax']}", flush=True)
        print(f"(1) FD3CLX == FD3CN (RAM-Pfad + NEAR): {tot} Laeufe")
        tot2, il, ix, agg = 0, [], [], Counter()
        for k, (lay, mode, ns, nf) in enumerate([("LOW", "modes", 3 if a.quick else 10, 16), ("HE", "modes", 1 if a.quick else 3, 16),
                                                 ("LOW", "ext", 1 if a.quick else 4, 10)]):
            with F.layout(lay, True), F.fastcfg():
                r = selftest_early(resall, ns, nf, 22000 + 17 * k, mode)
            tot2 += r["frames"]; il += r["ins_l"]; ix += r["ins_x"]
            agg.update({kk: v for kk, v in r["stat"].items() if kk != "Stack max"})
            print(f"  (2) [{lay}/{mode}] {r['frames']} Laeufe; {r['stat']}", flush=True)
    import numpy as np
    il, ix = np.array(il), np.array(ix)
    print(f"(2) FD3CL vs FD3CLX: {tot2} Laeufe, {dict(agg)}; Producer-Insn mit Suche: Median {int(np.median(il))} statt "
          f"{int(np.median(ix))} ({100 * (1 - np.median(il) / np.median(ix)):.0f} % weniger), Mittel {int(il.mean())} statt {int(ix.mean())}")
    print("  " + selftest_groups())
    print(f"Selbsttests 2.10 OK ({time.time() - t0:.0f} s)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
