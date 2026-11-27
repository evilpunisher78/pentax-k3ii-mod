#!/usr/bin/env python3
"""
build_stage_ram.py — Stufe 1.70 (Rueckweg 1.71): 1.68 + kompakte Modellkopie im RAM.
Notiz: notes/stage_fd3.md Abschnitt 22.

  FD3CR  C-Blob 0x02AAD000 (Slot wie FD3CS; tools/fd3/fd3_glue.c -DFD3_RAM=1 auf den FD3CS-Schaltern, eye_ram.c):
         Suche/Parameter/Stabilisierung wie 1.68; Modell aus einer kompakten RAM-Kopie (6 von 30 Baeumen je Stufe,
         29 688 B, eigener malloc-Block 0x7500 B, stueckweise kopiert und gegen den Flash geprueft), sonst aus dem Flash;
         Eichung zusaetzlich Flash vs. RAM (gleiche Schleife). Dump Layout 4. FD3SC, Hooks, Modell unveraendert.

  PYTHONPATH=build/pytools:build/pylib python3 tools/cave/build_stage_ram.py [--quick|--entries|--check|--diff]
Image 70 = Stufe 68 mit FD3CR statt FD3CS + Version 1.70; 13r71 = Stufe 13 mit Version 1.71.
"""
import argparse, random, re, struct, sys, tempfile, time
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

ROM_BASE, M32 = 0x02000000, 0xFFFFFFFF
FD3C_ADDR = F.FD3C_ADDR
ER_NT = 6
R_MAGIC, R_PTR_MAGIC, R_TRIES, R_SEG_PER, R_DATA = 0xFD3E0A70, 0x5AFD3E70, 16, 6, 0x40
B_RPTR, B_RCHK, B_RSTAT = 0x398, 0x39C, 0x3A0
B_RCAL = (0x390, 0x394, 0x3A4, 0x3A8)
VERSIONS = {70: "fd3 1.68 + Modellkopie im RAM (FD3CR)", 71: "Rollback 13r nach Stufe 1.70"}
DESC_CR = ("C-Blob fd3 1.70 (zig, fd3_glue.c -DFD3_DIAG=1 -DFD3_HIRAM=1 -DFD3_FAST=1 -DFD3_CROP=1 -DFD3_ANISO=1 "
           "-DFD3_GRP=1 -DFD3_STAB=1 -DFD3_RAM=1 -DEA_AVGX=4 -DEA_AVGY=2 -DFD3_CONF_THR=160, eye_ram.c): Suche/"
           "Stabilisierung wie FD3CS; Modell aus kompakter RAM-Kopie (6 Baeume je Stufe, 29688 B, malloc-Block 0x7500, "
           "stueckweise kopiert, Wortsummen gegen Flash, rollierend nachgeprueft; Fehler -> Flash), Eichung Flash/RAM, "
           "Zeiger Block +0x398; Dump Layout 4; Sprungtabelle 0x02AAD000; schliesst FD3C..FD3CS aus")


def model_layout():
    src = Path(F.EM_MODEL).read_text()
    st = [tuple(map(int, x)) for x in re.findall(r"\{ (\d+), (\d+), (\d+), (\d+), (-?\d+) \}", src)]
    nt_b = ER_NT * 252
    lb = [(256 if p else 128) * ER_NT for p, *_ in st]
    nbytes = len(st) * nt_b + sum(lb)
    return st, nbytes


STAGES_, R_BYTES = model_layout()
R_NSEG = 2 * len(STAGES_)
R_SIZE = (R_DATA + R_BYTES + 0xFF) & ~0xFF


def cr_defines():
    return ST.cs_defines() + ["-DFD3_RAM=1", f"-DER_NT={ER_NT}"]


def build_cr():
    v = e2.zig("version", capture=True).stdout.strip()
    assert v == F.ZIG_VERSION
    td = Path(tempfile.mkdtemp())
    elf = td / "fd3cr.elf"
    e2.zig("cc", *F.CFLAGS, *cr_defines(), "-I", str(F.FD3_DIR), str(F.FD3_DIR / "fd3_glue.c"), "-o", str(elf),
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
    code, mdl, sym, cend = build_cr()
    assert FD3C_ADDR + len(code) <= F.FD3M_ADDR, f"FD3CR {len(code)} > Slot"
    assert rd(FD3C_ADDR, len(code)) == b"\xff" * len(code)
    sys.path.insert(0, str(ROOT / "tools"))
    from apply_patch import PATCHES
    assert PATCHES["FD3M"][2] == mdl, "Modell != FD3M"
    info = A.audit_blob_a(code, cend)
    info["sym"] = sym
    scode, _ = C.build_sc()
    assert scode == PATCHES["FD3SC"][2]
    assert len(code) > 0
    return {"FD3CR": (FD3C_ADDR, code, DESC_CR)}, info


def version_entries():
    out = {}
    for n, d in VERSIONS.items():
        out[f"VN{n}A"] = (0x0200011C, b"\x0c", bytes([n]), f"Binaeres Versionsfeld KopieA: 1.{n} ({d})")
        out[f"VN{n}B"] = (0x0202001C, b"\x0c", bytes([n]), f"Binaeres Versionsfeld KopieB: 1.{n}")
        out[f"V{n}A"] = (0x02000166, b"12", str(n).encode(), f"ASCII KopieA: Menue 'Ver:1.{n}'")
        out[f"V{n}B"] = (0x02020066, b"12", str(n).encode(), f"ASCII KopieB: 1.{n}")
    return out


# ===========================================================================
# Differenztest FD3CR (Flash- und RAM-Pfad) gegen FD3CS (1.68) + RAM-Block-Zustaende
# ===========================================================================
class ROS(C.KOS):
    """KOS + malloc(R_SIZE): raddr (0 = malloc liefert 0); Standard HEAP + 0x7600 (Dump HEAP+0x2000..+0x74FF, Hauptblock HE bis 0xC0000000)."""
    def __init__(self, seq, raddr=None, **kw):
        super().__init__(seq, **kw)
        self.raddr = F.HEAP + 0x7600 if raddr is None else raddr
        self.rgot = None

    def malloc(self, size):
        if size == R_SIZE:
            self.log.append(("malloc", size))
            self.rgot = self.raddr
            return self.raddr
        return super().malloc(size)


_SYMS = {}


def run_k(emu, mem, planes, regs, os_, inj, rregion):
    """C.run_producer_k + Zulassung des RAM-Blocks; zaehlt Modell-Lesen im Flash und Lesen im RAM-Block."""
    from unicorn import UC_HOOK_MEM_READ, UC_HOOK_MEM_WRITE
    acc = dict(flash=0, rin=0, rout=0, rw_out=0, stages=0)
    lo, hi = F.FD3M_ADDR, F.FD3M_ADDR + F.EM_MODEL_SIZE
    slo = _SYMS.get("EM_STAGES", 0)

    def hr(uc, a_, a, n, v, u):
        if slo <= a < slo + 12 * len(STAGES_):
            acc["stages"] += 1                              # Stufentabelle (pair/ntree/first/leaf0/q16)
        elif lo <= a < hi:
            acc["flash"] += 1
        if rregion and rregion[0] - 0x80 <= a < rregion[0] + R_SIZE + 0x80:
            if rregion[0] <= a and a + n <= rregion[0] + R_SIZE:
                acc["rin"] += 1
            else:
                acc["rout"] += 1

    def hw(uc, a_, a, n, v, u):
        if rregion and rregion[0] - 0x80 <= a < rregion[0] + R_SIZE + 0x80 and \
                not (rregion[0] <= a and a + n <= rregion[0] + R_SIZE):
            acc["rw_out"] += 1
    hs = [emu.uc.hook_add(UC_HOOK_MEM_READ, hr), emu.uc.hook_add(UC_HOOK_MEM_WRITE, hw)]
    try:
        st = C.run_producer_k(emu, dict(mem=mem, planes=planes, regs=regs), os_,
                              (inj[0], lambda uc: inj[1](("uc", uc))) if inj else None)
    finally:
        for h in hs:
            emu.uc.hook_del(h)
    errs = []
    for e in st["errors"]:
        m = re.search(r"(0x[0-9a-f]+)", e)
        a = int(m.group(1), 16) if m else None
        if e == f"malloc({R_SIZE:#x}, 0)":
            continue
        if rregion and a is not None and ("Schreiben ausserhalb" in e or "Lesen ausserhalb" in e) and \
                rregion[0] <= a < rregion[0] + R_SIZE:
            continue
        if "Invalidate ausserhalb" in e and a is not None and (rregion and rregion[0] <= a < rregion[0] + R_SIZE or
                                                              F.FD3M_ADDR <= a < F.FD3M_ADDR + F.EM_MODEL_SIZE):
            continue                                        # Eichung Flash/RAM (cal_ld)
        errs.append(e)
    st["errors"] = errs
    st["acc"] = acc
    return st


def ref_copy():
    """Erwartete kompakte Kopie (Bytes) aus dem Modell-Header (wie er_setup/r_seg)."""
    sys.path.insert(0, str(ROOT / "tools"))
    from apply_patch import PATCHES
    import ctypes, subprocess
    td = Path(tempfile.mkdtemp())
    (td / "x.c").write_text(f'#include "{F.FD3_DIR / "eye_ram.c"}"\n'
                            "int er_size(void){int n=0;for(int si=0;si<EM_NSTAGE;si++)n+=ER_NT*ER_TB+ER_NT*ER_LEAFB(EM_STAGES[si].pair);return n;}\n"
                            "void er_fill(int8_t*d){int o=0;for(int si=0;si<EM_NSTAGE;si++){const int8_t*t=EM_TESTS+EM_STAGES[si].first*ER_TB;"
                            "for(int i=0;i<ER_NT*ER_TB;i++)d[o++]=t[i];}for(int si=0;si<EM_NSTAGE;si++){const int8_t*l=EM_LEAVES+EM_STAGES[si].leaf0;"
                            "for(int i=0;i<ER_NT*ER_LEAFB(EM_STAGES[si].pair);i++)d[o++]=l[i];}}\n")
    so = td / "r.so"
    subprocess.check_call(["gcc", "-O2", "-std=c99", "-Wno-unknown-pragmas", "-shared", "-fPIC", f'-DEM_MODEL="{F.EM_MODEL}"',
                           "-DEZ_N=64", "-DEA_AVGX=4", "-DEA_AVGY=2", f"-DER_NT={ER_NT}", "-I", str(F.FD3_DIR), "-o", str(so),
                           str(td / "x.c")])
    lib = ctypes.CDLL(str(so))
    n = lib.er_size()
    assert n == R_BYTES, (n, R_BYTES)
    buf = ctypes.create_string_buffer(n)
    lib.er_fill(buf)
    return bytes(buf.raw)


def selftest_diff(res, n_seq, n_frames, seed, mode="modes", rmode="heap", corrupt=False):
    """FD3CS und FD3CR auf identischen Szenen/Stoerungen/Uhr (je eigener Blockverlauf). Gleich: alle Speicherregionen
    ausser Hauptblock +0x390..+0x3AB (RAM-Felder), RAM-Block, Dump-Layoutwort und Slot +0x1b0; Register, OS-Aufrufe
    (ohne den RAM-malloc), Invalidate-Folge (ohne Eichung). RAM-Block: Zustand, Kopie == erwartete Bytes, Lesen/Schreiben
    nur im Block; im RAM-Pfad liest die Suche das Modell nicht aus dem Flash (Rest: Segmentpruefung <= 1 Segment)."""
    import numpy as np
    rnd = random.Random(seed)
    nr = np.random.default_rng(seed)
    es, er_ = F.Emu(res, "FD3CS"), F.Emu(res, "FD3CR")
    L = F.L_LVS
    exp = ref_copy()
    raddr = {"heap": None, "zero": 0, "rej": 0xC0000000, "unal": F.HEAP + 0x7602}[rmode]
    stat = Counter()
    ins_d, frames = [], 0
    for sq in range(n_seq):
        geom, ab, iod = ST.A.scene_pick(rnd, mode)
        scn = A.FSceneA(rnd, nr, geom, ab, iod_fd=iod, qbody=rnd.random() < 0.5)
        state = [0] * 6
        S_, D_ = e2.fresh_words(rnd)
        lvc, t = rnd.getrandbits(32), rnd.randrange(1 << 20)
        keep = {}
        nrm = 0
        for fr in range(n_frames):
            scn.eye_drop = [rnd.random() < 0.15, rnd.random() < 0.15]
            b = scn.build(state, S_, D_, off_e=0.2, blank=rnd.random() < 0.05, lvcnt=lvc)
            e2.caller_frame(b["mem"], scn.g)
            mm = b["mem"]
            seq, inj = F.otm_seq_default(rnd, t, n=24), None
            fk = rnd.choice(["none"] * 6 + ["ring2", "ptr", "otm", "slow", "94ee", "tid", "cnt"]) if fr else "none"
            if fk == "ring2": inj = F.ring_inject(2, adv=2)
            elif fk == "ptr": inj = F.ring_inject(2, ptr=F.ALT_FB)
            elif fk == "otm": seq[rnd.randrange(5)] = (-1, 0)
            elif fk == "slow": seq = [(0, t)] * 2 + [(0, t + 60)] * 22
            elif fk == "94ee": mm.wr(L + 0x94ee, 2, 2)
            elif fk == "tid": mm.wr(F.A_RAW + scn.midx * 0x60 + 0x4c, 4, scn.fid ^ 0x100)
            elif fk == "cnt": mm.wr(F.A_FDLS + 0x28, 4, scn.midx)
            regs = e2.init_regs(dict(g=scn.g, midx=scn.midx), rnd)
            out = {}
            for name, emu in (("S", es), ("R", er_)):
                m = F.copy_mem(mm)
                if name in keep:
                    m.reg[F.HEAP][:] = keep[name][0]
                    m.wr(L + F.OFF_PTR, 4, keep[name][1]); m.wr(L + F.OFF_PCHK, 4, keep[name][1] ^ F.PTR_MAGIC)
                    if keep[name][1] and (keep[name][2] % 64) == 63:   # Eichlauf im Differenztest vermeiden
                        m.wr(keep[name][1] + F.B_PCNT, 4, keep[name][2] + 1)
                if name == "R" and corrupt and fr == n_frames // 2:
                    rp = m.r32(keep["R"][1] + B_RPTR) if "R" in keep else 0
                    if rp and m.find(rp, R_SIZE)[0] is not None and m.r32(rp + 0x10) == 1:
                        a = rp + R_DATA + rnd.randrange(R_BYTES)
                        m.wr(a, 1, m.r8(a) ^ 0x40)               # RAM-Kopie beschaedigt
                        stat["Kopie beschaedigt"] += 1
                os_ = ROS(seq, raddr=raddr, tick=50) if name == "R" else C.KOS(seq, tick=50)
                rreg = None
                if name == "R":
                    rr = raddr if raddr is not None else F.HEAP + 0x7600
                    rreg = (rr,) if rr and rr % 4 == 0 and F.ptr_ok(rr, R_SIZE) else None
                st = run_k(emu, m, b["planes"], regs, os_, inj, rreg)
                assert not st["errors"], (name, fk, st["errors"][:3])
                out[name] = (m, st, os_)
                keep[name] = (bytes(m.reg[F.HEAP]), m.r32(L + F.OFF_PTR),
                              m.r32(m.r32(L + F.OFF_PTR) + F.B_PCNT) if F.ptr_ok(m.r32(L + F.OFF_PTR), F.BLK_SIZE) else 0)
            (ms, ss, os_s), (mr, sr, os_r) = out["S"], out["R"]
            blk = ms.r32(L + F.OFF_PTR)
            assert blk == mr.r32(L + F.OFF_PTR)
            kb = C.kvalid(ms, blk) if blk else 0
            rp = mr.r32(blk + B_RPTR) if blk else 0
            for base in ms.reg:
                if base == F.STK_LO:
                    continue
                a_, b_ = bytearray(ms.reg[base]), bytearray(mr.reg[base])
                if blk and base <= blk < base + len(a_):
                    o = blk - base
                    a_[o + 0x390:o + 0x3AC] = b_[o + 0x390:o + 0x3AC]
                if rp and base <= rp < base + len(a_) and F.ptr_ok(rp, R_SIZE):
                    o = rp - base
                    a_[o:o + R_SIZE] = b_[o:o + R_SIZE]
                if kb and base <= kb < base + len(a_):
                    o = kb - base
                    a_[o + 0xc:o + 0x10] = b_[o + 0xc:o + 0x10]
                    for k in range(3):
                        so = o + C.K_SLOT0 + k * C.K_SLOTSZ + 0x1b0
                        a_[so:so + 4] = b_[so:so + 4]
                if a_ != b_:
                    dif = [i for i in range(len(a_)) if a_[i] != b_[i]]
                    raise AssertionError(f"Speicher {base:#x}+{dif[0]:#x}..{dif[-1]:#x} ({len(dif)} B) FD3CR != FD3CS ({fk})")
            assert (ss["pc"], ss["regs"]) == (sr["pc"], sr["regs"]), "Register"
            assert os_s.log == [x for x in os_r.log if x != ("malloc", R_SIZE)], ("OS", os_s.log, os_r.log)
            assert (os_s.n_otm, os_s.extra) == (os_r.n_otm, os_r.extra), "otm"
            assert ss["inval"] == sr["inval"], "Invalidate"
            if kb:
                assert mr.r32(kb + 0xc) == 4, "Dump-Layout"
            # RAM-Block-Pruefungen
            acc = sr["acc"]
            assert acc["rout"] == 0 and acc["rw_out"] == 0, f"Zugriff am RAM-Block vorbei {acc}"
            rstat = mr.r32(blk + B_RSTAT) if blk else 0
            ok_ptr = rp and mr.r32(blk + B_RCHK) == rp ^ R_PTR_MAGIC and F.ptr_ok(rp, R_SIZE) and mr.find(rp, R_SIZE)[0] is not None
            used_ram = False
            if ok_ptr and mr.r32(rp) == R_MAGIC:
                stt, n = mr.r32(rp + 0x10), mr.r32(rp + 0xC)
                data = bytes(mr.find(rp, R_SIZE)[0][mr.find(rp, R_SIZE)[1] + R_DATA:mr.find(rp, R_SIZE)[1] + R_DATA + R_BYTES])
                if stt == 1:
                    if not corrupt:
                        assert data == exp, "RAM-Kopie != erwartete kompakte Kopie"
                    stat["RAM fertig"] += 1
                elif stt == 0:
                    stat[f"RAM kopiert {n}/{R_NSEG}"] += 1
                else:
                    stat["RAM Fehler"] += 1
                    assert rstat & 0x200
                # Modellquelle der Suche: Slot 0 +0x1b0 (nur wenn gesucht wurde)
                if kb and mr.r32(kb + C.K_SLOT0 + 8) == mr.r32(blk + F.B_PCNT):
                    used_ram = mr.r32(kb + C.K_SLOT0 + 0x1b0) == 1
                    stat["Suche aus RAM" if used_ram else "Suche aus Flash"] += 1
            if used_ram:                                     # nur Segmentpruefung (<= 1 Segment = 384 Worte)
                assert acc["flash"] <= 384, f"Modell aus dem Flash gelesen trotz RAM-Pfad ({acc['flash']})"
                stat["max Flash-Modell-Lesen im RAM-Pfad"] = max(stat.get("max Flash-Modell-Lesen im RAM-Pfad", 0), acc["flash"])
            else:
                stat["max Flash-Modell-Lesen (Flash-Pfad)"] = max(stat.get("max Flash-Modell-Lesen (Flash-Pfad)", 0), acc["flash"])
            stat[f"rstat {rstat & 0x700:#x}"] += 1
            nrm += sum(1 for x in os_r.log if x == ("malloc", R_SIZE))
            assert nrm <= (1 if rmode in ("rej", "unal") else R_TRIES) and (rstat & 0xFF) == min(nrm, 0xFF), (nrm, rstat)
            stat["max RAM-malloc je Folge"] = max(stat.get("max RAM-malloc je Folge", 0), nrm)
            ins_d.append(sr["ins"] - ss["ins"])
            stat["Stack max FD3CR/FD3CS"] = "%d/%d" % (max(int(str(stat.get("Stack max FD3CR/FD3CS", "0/0")).split("/")[0]), F.STK_SP - sr["sp_min"]),
                                                     max(int(str(stat.get("Stack max FD3CR/FD3CS", "0/0")).split("/")[1]), F.STK_SP - ss["sp_min"]))
            assert F.STK_SP - sr["sp_min"] <= F.LIM_STACK
            stat["Insn max FD3CR/FD3CS"] = "%d/%d" % (max(int(str(stat.get("Insn max FD3CR/FD3CS", "0/0")).split("/")[0]), sr["ins"]),
                                                    max(int(str(stat.get("Insn max FD3CR/FD3CS", "0/0")).split("/")[1]), ss["ins"]))
            frames += 1
            state = [mr.r32(L + s13.STATE_OFF + 4 * k) for k in range(6)]
            S_ = [mr.r32(L + e2.EYE2S_OFF + 4 * k) for k in range(4)]
            D_ = [mr.r32(L + e2.EYE2D_OFF + 4 * k) for k in range(3)]
            lvc = (lvc + rnd.randrange(1, 5)) & M32
            t += rnd.randrange(30, 120)
            scn.step_motion()
    return dict(frames=frames, stat=dict(sorted(stat.items())), dmax=max(ins_d), dmin=min(ins_d))


def selftest_cal(res, seed):
    """Eichlauf (pcnt % 64 == 0) mit fertiger RAM-Kopie: Felder +0x390/+0x394/+0x3A4/+0x3A8 gesetzt, Invalidate nur
    8-KiB-Bereiche im RAM-Block bzw. Modell, sonst wie FD3CS (Speicher ausser RAM-Feldern, Register)."""
    import numpy as np
    rnd = random.Random(seed)
    nr = np.random.default_rng(seed)
    er_ = F.Emu(res, "FD3CR")
    L = F.L_LVS
    scn = A.FSceneA(rnd, nr, (2000, 570, 2016, 570), (7, 3), iod_fd=18, qbody=True)
    state = [0] * 6
    S_, D_ = e2.fresh_words(rnd)
    keep, t, got = None, 50000, None
    for fr in range(12):
        b = scn.build(state, S_, D_, off_e=0.2, lvcnt=1000 + fr)
        e2.caller_frame(b["mem"], scn.g)
        m = b["mem"]
        if keep:
            m.reg[F.HEAP][:] = keep[0]
            m.wr(L + F.OFF_PTR, 4, keep[1]); m.wr(L + F.OFF_PCHK, 4, keep[1] ^ F.PTR_MAGIC)
            if fr == 11:
                m.wr(keep[1] + F.B_PCNT, 4, 63)
        seq = F.otm_seq_default(rnd, t, n=24)
        st = run_k(er_, m, b["planes"], e2.init_regs(dict(g=scn.g, midx=scn.midx), rnd), ROS(seq, tick=3), None,
                   (F.HEAP + 0x7600,))
        assert not st["errors"], st["errors"][:3]
        keep = (bytes(m.reg[F.HEAP]), m.r32(L + F.OFF_PTR))
        t += 70
        if fr == 11:
            blk = keep[1]
            got = [m.r32(blk + o) for o in B_RCAL]
            rp = m.r32(blk + B_RPTR)
            cal_inv = [(a, n) for a, n in st["inval"] if n == 8192]
            assert m.r32(rp + 0x10) == 1 and all(got) and cal_inv, (got, cal_inv)
            assert all((rp + R_DATA == a) or (a == F.FD3M_ADDR + 0) or F.FD3M_ADDR <= a < F.FD3M_ADDR + 0x30000
                       for a, n in cal_inv), cal_inv
    return got


def selftest_groups():
    sys.path.insert(0, str(ROOT / "tools"))
    import apply_patch as ap
    import build_all as ba
    ok70, ok68 = ba.STAGES["70"][2].split(","), ba.STAGES["68"][2].split(",")
    assert not ap.check_groups(ok70), ap.check_groups(ok70)
    assert [{"FD3CS": "FD3CR"}.get(x, x) for x in ok68 if not x.startswith("V")] == [x for x in ok70 if not x.startswith("V")]
    bad = {"FD3CR + FD3CS": ok70 + ["FD3CS"], "FD3CR ohne FD3M": [x for x in ok70 if x != "FD3M"],
           "FD3CR mit EYE2C3": [x if x != "EYE2C4" else "EYE2C3" for x in ok70],
           "70 mit Version 68": [x for x in ok70 if not x.startswith("V")] + ["VN68A", "VN68B", "V68A", "V68B", "VN70A"]}
    for k, lst in bad.items():
        assert ap.check_groups(lst), f"nicht abgewiesen: {k}"
    return f"apply_patch-Gruppen: 70 gueltig, {len(bad)} Negativfaelle abgewiesen"


def image_diff():
    out, bad = [], 0
    V = [(0x0200011C, 0x0200011D), (0x02000166, 0x02000168), (0x020001F0, 0x020001F4), (0x0202001C, 0x0202001D),
         (0x02020066, 0x02020068)]
    for tag, base, allowed in (("s70", "s68", V + [(FD3C_ADDR, F.FD3M_ADDR)]), ("s13r71", "s13r69", V)):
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
    b = (ROOT / "build/fwdc230b_dec_s70.bin").read_bytes()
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
    _SYMS.update(info["sym"])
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
    print(f"FD3CR: {len(res['FD3CR'][1])} B @ {FD3C_ADDR:#x} (Ende {FD3C_ADDR + len(res['FD3CR'][1]):#x}), {info['insn']} Insn, "
          f"max sub sp {info['max_sub']}, extern {[hex(x) for x in info['ext']]}; RAM-Kopie {R_BYTES} B, Block {R_SIZE:#x}, "
          f"{R_NSEG} Segmente, {R_SEG_PER} je FD-Ergebnis")
    resf, finfo = F.build()
    F._SYM.update(finfo["FD3CT"]["sym"])
    resc, _i1, _i2 = C.build()
    resa, _ia = A.build()
    ress, _is = ST.build()
    resall = A.register_blob(resf, resc, resa)
    resall["FD3CS"], resall["FD3CR"] = ress["FD3CS"], res["FD3CR"]
    for nm in ("FD3CS", "FD3CR"):
        if nm not in F.FAST_BLOBS:
            F.FAST_BLOBS += (nm,); F.DIAG_BLOBS += (nm,); F.HIRAM_BLOBS += (nm,); F.EYE2_FOR[nm] = "EYE2C4"
    plan = [("LOW", "modes", "heap", False, 3 if a.quick else 8, 10 if a.quick else 16),
            ("HE", "modes", "heap", False, 1 if a.quick else 3, 12),
            ("HA", "modes", "heap", True, 1 if a.quick else 3, 16),
            ("LOW", "ext", "heap", False, 2 if a.quick else 8, 8),
            ("LOW", "modes", "zero", False, 1, 20 if a.quick else 24),
            ("LOW", "modes", "rej", False, 1, 6), ("LOW", "modes", "unal", False, 1, 6)]
    tot, dmax = 0, 0
    for k, (lay, mode, rm, cor, ns, nf) in enumerate(plan):
        with F.layout(lay, True), F.fastcfg():
            r = selftest_diff(resall, ns, nf, 7000 + 13 * k, mode, rm, cor)
        tot += r["frames"]
        dmax = max(dmax, r["dmax"])
        print(f"  [{lay}/{mode}/malloc {rm}{'/Kopie beschaedigt' if cor else ''}] {r['frames']} Laeufe FD3CR == FD3CS; {r['stat']}; "
              f"Mehraufwand Insn {r['dmin']}..{r['dmax']}")
    with F.layout("LOW", True), F.fastcfg():
        got = selftest_cal(resall, 7090)
    print(f"  Eichung Flash/RAM: RAM min/EMA/max {got[:3]} Bloecke, Flash-EMA {got[3]} (Emulator: Stub-Helfer, nur Ablauf)")
    print(f"FD3CR == FD3CS (Flash- und RAM-Pfad): {tot} Laeufe; Mehraufwand je FD-Ergebnis max {dmax} Insn")
    print("  " + selftest_groups())
    print(f"Selbsttests 1.70 OK ({time.time() - t0:.0f} s)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
