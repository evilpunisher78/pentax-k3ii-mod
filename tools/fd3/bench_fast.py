#!/usr/bin/env python3
"""
bench_fast.py — 1.60 (notes/stage_fd3.md 17): eye_fast.c (Kopie + billige Suche) gegen eye_locate (1.58: np 9,
conf_thr 96) — Genauigkeit UND ARM-Instruktionen je Variante.

  PYTHONPATH=build/pytools:build/pylib python3 -P tools/fd3/bench_fast.py --variants 'V1:np=3,iodn=20' ... \
        [--sets bioid,bioid100,new100,new0] [--arm 120] [--max 0]

Datensaetze (nie build/datasets/own):
  bioid    : BioID-Testhaelfte (Index >= 760) mit ECHTER AHFD-Box (build/fd3/ahfd_baseline.csv, Frame 4, Detektion),
             Box aus dem FD-Rahmen (320x178) ins Originalbild zurueckgerechnet (IOD ~51 px); alle IOD_fd-Stufen.
  bioid100 : wie bioid, Bild + Box 2x hochskaliert (IOD ~100, "Hauptframe").
  new100   : neuer Testsplit (WFLW/COFW/CelebA, 5134) "Hauptframe IOD 100", AHFD-artige Box (bench_eyes2 Bedingung 2).
  new0     : neuer Testsplit nativ (IOD <= 72), AHFD-artige Box.
  neg      : 1142 Nicht-Gesicht-Boxen (Fehlalarm FA).
Kennzahlen: med = Median e_max/IOD ueber alle; <.10 = Anteil e_max < 0,10 (alle); gef. = bestaetigtes Paar;
fb = bestaetigt UND e_max > 0,10 (Anteil aller); fb|g = Anteil Fehlbestaetigungen unter den bestaetigten.
ARM: zig (wie Firmware, Cortex-A9 ARM, -O2), unicorn, Instruktionen je Aufruf eye_fast (Kopie + Suche) bzw.
eye_locate, auf --arm Faellen aus bioid100 + new100 (gemischt); Median / 95 % / Max.
"""
import argparse, ctypes, math, struct, subprocess, sys, tempfile
from multiprocessing import Pool
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(ROOT / "tools" / "eye2"))
MODEL = HERE / "eye_model_D.h"
REF = dict(np=9, ex_q8=123, ey_q8=65, uq_q8=64, conf_thr=96)          # 1.58 (eye_locate)
_G = {}


def ez_fields():
    import fd3_host
    src = (HERE / "eye_fast.c").read_text()
    defs = fd3_host.Lib._model_defs(str(MODEL))
    return fd3_host.c_struct(src, "ez_params", "EZ_DEFAULTS", defs)


class FastLib:
    def __init__(self, n=64):
        td = Path(tempfile.mkdtemp())
        so = td / "ez.so"
        subprocess.check_call(["gcc", "-O2", "-std=c99", "-Wall", "-shared", "-fPIC", f'-DEM_MODEL="{MODEL}"',
                               f"-DEZ_N={n}", "-I", str(HERE), "-o", str(so), str(HERE / "fd3_fast_all.c")])
        self.lib = ctypes.CDLL(str(so))
        self.fields, self.default = ez_fields()
        self.P = type("EZP", (ctypes.Structure,), {"_fields_": [(f, ctypes.c_int32) for f in self.fields]})
        self.work = ctypes.create_string_buffer(n * n)

    def locate(self, img, box, params):
        p = dict(self.default, **params)
        P = self.P(*[p[f] for f in self.fields])
        H, W = img.shape
        img = np.ascontiguousarray(img, np.uint8)
        fb = (ctypes.c_int32 * 4)(*[int(v) for v in box])
        out = (ctypes.c_int32 * 8)()
        st = self.lib.eye_fast(img.ctypes.data_as(ctypes.c_void_p), W, W, H, fb, out, ctypes.byref(P), self.work)
        return st, [(out[4 * k] / 16, out[4 * k + 1] / 16, out[4 * k + 3]) for k in range(2)]


THRS = (64, 96, 128, 160, 192)


def parse_variants(spec):
    out = []
    for s in spec:
        name, _, kv = s.partition(":")
        d = {}
        for item in filter(None, kv.split(",")):
            k, v = item.split("=")
            d[k] = int(v)
        out.append((name, d))
    return out


# ---------------- Faelle ----------------
def bioid_cases(scale):
    import bioid, cases
    from bioid_frame import load
    recs = [r for r in cases.load_ahfd() if r["face"] and r["phase"] == "det" and r["frame"] == 4
            and r["img"] >= bioid.SPLIT]
    out = []
    for r in recs:
        _, eL, eR = load(r["img"])
        ex, ey = (eL[0] + eR[0]) / 2, (eL[1] + eR[1]) / 2
        s = r["iod"] / math.hypot(eR[0] - eL[0], eR[1] - eL[1])
        fx, fy, fw, fh = r["face"]
        box = ((fx - r["cx"]) / s + ex, (fy - r["cy"]) / s + ey, fw / s, fh / s)
        out.append(dict(kind="bioid", i=r["img"], box=tuple(v * scale for v in box), scale=scale, iod_fd=r["iod"]))
    return out


def load_case(c):
    if c["kind"] == "bioid":
        import bioid, cases
        img = bioid.load_img(c["i"])
        e0, e1 = bioid.load_eyes(c["i"])
        if c["scale"] != 1:
            img, fx, fy = cases._resize(img, c["scale"])
            e0, e1 = (e0[0] * fx, e0[1] * fy), (e1[0] * fx, e1[1] * fy)
        b = c["box"]
        box = (int(round(b[0])), int(round(b[1])), max(8, int(round(b[2]))), max(8, int(round(b[3]))))
        return img, box, (e0, e1)
    if c["kind"] == "new":
        import bench_eyes2 as be
        if "m" not in be._G:
            m = np.load(be.DATA / "meta.npz")
            be._G["m"] = {k: m[k] for k in m.files}
            be._G["flat"] = np.load(be.DATA / "store.npy", mmap_mode="r")
        return be.make_case(c["i"], be.CONDS[c["cond"]][1], 1000003 * c["cond"] + c["i"])
    if c["kind"] == "neg":
        from PIL import Image
        img = np.ascontiguousarray(np.asarray(Image.open(c["path"]).convert("L")))
        return img, (int(c["x"]), int(c["y"]), int(c["w"]), int(c["w"])), None
    raise ValueError(c)


def new_cases(cond, mx):
    import bench_eyes2 as be
    m = np.load(be.DATA / "meta.npz")
    ids = np.nonzero(m["split"] == 2)[0]
    ids = ids[m["src"][ids] != list(m["srcnames"]).index("muct")]
    if mx:
        ids = np.sort(np.random.default_rng(0).choice(ids, min(mx, len(ids)), replace=False))
    return [dict(kind="new", i=int(i), cond=cond) for i in ids]


def neg_cases():
    import bench_eyes2 as be
    nb = np.load(be.DATA / "neg_test.npy"); paths = (be.DATA / "neg_test.txt").read_text().split()
    return [dict(kind="neg", path=p, x=x, y=y, w=w) for p, (_, x, y, w) in zip(paths, nb)]


def _init(variants, ns, curve=False):
    import fd3_host
    _G["curve"] = curve
    _G["ref"] = fd3_host.Lib(model=str(MODEL))
    _G["fast"] = {n: FastLib(n) for n in ns}
    _G["variants"] = variants


def job(c):
    import cases
    img, box, eyes = load_case(c)
    res = {}
    st, e = _G["ref"].locate(img, box, REF)
    res["1.58"] = (st, ((e[0][0], e[0][1]), (e[1][0], e[1][1])), 999 if st == 2 else 0)
    for name, p in _G["variants"]:
        q = dict(p); n = q.pop("N", 64)
        if _G.get("curve"):
            q["conf_thr"] = 0
        st, e = _G["fast"][n].locate(img, box, q)
        res[name] = (st, ((e[0][0], e[0][1]), (e[1][0], e[1][1])), min(e[0][2], e[1][2]))
    out = {}
    for k, (st, pr, cmin) in res.items():
        ev = cases.eval_pair(pr, eyes)["emax"] if eyes else None
        out[k] = (st, ev, cmin)
    return c.get("kind"), c.get("iod_fd"), out


# ---------------- ARM (Instruktionen) ----------------
LD = """ENTRY(%s)
SECTIONS { . = 0x02AAD000; .text : { *(.text*) *(.rodata*) } .data : { *(.data*) *(.bss*) }
  /DISCARD/ : { *(.ARM.exidx*) *(.ARM.extab*) *(.comment) } }
ASSERT(SIZEOF(.data) == 0, "data")
"""
def cflags():
    """Gleiche zig-Flags wie die Firmware-Blobs (build_stage_eye2.CFLAGS) -> gleiche Instruktionszahlen."""
    sys.path.insert(0, str(ROOT / "tools" / "cave"))
    import build_stage_eye2 as e2
    return [x for x in e2.CFLAGS if x != "-Werror"] + ["-Wno-unused-function"]


def arm_build(src, entry, n=64):
    td = Path(tempfile.mkdtemp())
    (td / "x.ld").write_text(LD % entry)
    (td / "x.c").write_text(f'#include "{HERE / src}"\n')
    elf = td / "x.elf"
    subprocess.check_call([sys.executable, "-m", "ziglang", "cc", *cflags(), f'-DEM_MODEL="{MODEL}"', f"-DEZ_N={n}",
                           "-I", str(HERE), str(td / "x.c"), "-o", str(elf), "-T", str(td / "x.ld"),
                           "-Wl,--gc-sections", f"-Wl,--entry={entry}"])
    sys.path.insert(0, str(ROOT / "tools" / "cave"))
    import build_stage_eye2 as e2
    d = elf.read_bytes()
    alloc, syms = e2.elf_symbols(d)
    shoff, = struct.unpack_from("<I", d, 0x20)
    shentsize, shnum, shstrndx = struct.unpack_from("<HHH", d, 0x2E)
    secs = [struct.unpack_from("<IIIIIIIIII", d, shoff + i * shentsize) for i in range(shnum)]
    stro = secs[shstrndx][4]
    nm = lambda o: d[stro + o:d.index(b"\0", stro + o)].decode()
    body = {nm(s[0]): (s[3], d[s[4]:s[4] + s[5]]) for s in secs if s[2] & 2 and s[5]}
    return body[".text"], {k: v for k, v, *_ in syms}


class Arm:
    IMG, STK, DAT, RET = 0x40000000, 0x50000000, 0x51000000, 0x02A00000

    def __init__(self, src, entry, n=64):
        from unicorn import Uc, UC_ARCH_ARM, UC_MODE_ARM
        (base, code), self.sym = arm_build(src, entry, n)
        self.entry = self.sym[entry]
        self.mu = mu = Uc(UC_ARCH_ARM, UC_MODE_ARM)
        mu.mem_map(base & ~0xFFFF, (len(code) + 0x20000) & ~0xFFFF)
        mu.mem_write(base, code)
        mu.mem_map(self.STK - 0x10000, 0x10000); mu.mem_map(self.DAT, 0x10000); mu.mem_map(self.RET, 0x1000)
        mu.mem_map(self.IMG, 0x2000000)
        self.cnt = 0
        from unicorn import UC_HOOK_BLOCK
        mu.hook_add(UC_HOOK_BLOCK, lambda uc, a, s, u: setattr(self, "cnt", self.cnt + s // 4))

    def call(self, img, box, pbytes, extra_work=True):
        from unicorn.arm_const import UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3, UC_ARM_REG_SP, UC_ARM_REG_LR
        H, W = img.shape
        mu = self.mu
        mu.mem_write(self.IMG, np.ascontiguousarray(img).tobytes())
        D = self.DAT
        mu.mem_write(D, struct.pack("<4i", *box))
        mu.mem_write(D + 0x100, pbytes)
        sp = self.STK - 0x100
        args = [self.IMG, W, W, H, D, D + 0x40, D + 0x100] + ([D + 0x1000] if extra_work else [])
        mu.mem_write(sp, struct.pack(f"<{len(args) - 4}I", *args[4:]))
        for r, v in zip((UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3), args[:4]):
            mu.reg_write(r, v)
        mu.reg_write(UC_ARM_REG_SP, sp); mu.reg_write(UC_ARM_REG_LR, self.RET)
        self.cnt = 0
        mu.emu_start(self.entry, self.RET, count=50_000_000)
        return mu.reg_read(UC_ARM_REG_R0), struct.unpack("<8i", mu.mem_read(D + 0x40, 32)), self.cnt


def arm_costs(variants, cs, do_ref=True):
    import fd3_host
    out = {}
    if do_ref:
        L = fd3_host.Lib(model=str(MODEL))
        p = dict(L.el_default, **REF)
        pb = bytes(L.ELP(*[p[f] for f in L.el_fields]))
        A = Arm("eye_locate.c", "eye_locate")
        out["1.58"] = [A.call(img, box, pb, False)[2] for img, box in cs]
    arms = {}
    for name, p in variants:
        q = dict(p); n = q.pop("N", 64)
        F = FastLib(n)
        pp = dict(F.default, **q)
        pb = bytes(F.P(*[pp[f] for f in F.fields]))
        if n not in arms:
            arms[n] = Arm("eye_fast.c", "eye_fast", n)
        A = arms[n]
        r = []
        for img, box in cs:
            st, o, ins = A.call(img, box, pb)
            sh, eh = F.locate(img, box, q)
            host = tuple(v for k in range(2) for v in (int(round(eh[k][0] * 16)), int(round(eh[k][1] * 16))))
            assert st == sh and (o[0], o[1], o[4], o[5]) == host, ("ARM != Host", name, st, sh, o, host)
            r.append(ins)
        out[name] = r
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--variants", nargs="*", default=[])
    ap.add_argument("--sets", default="bioid,bioid100,new100,neg")
    ap.add_argument("--max", type=int, default=0, help="max. Gesichter neuer Testsplit (0 = alle 5134)")
    ap.add_argument("--arm", type=int, default=0, help="Faelle fuer ARM-Instruktionen (0 = keine)")
    ap.add_argument("--noref-arm", action="store_true")
    ap.add_argument("--curve", action="store_true", help="Bestaetigungskurve ueber conf_thr (THRS) statt Einzelwert")
    a = ap.parse_args()
    variants = parse_variants(a.variants)
    ns = sorted({p.get("N", 64) for _, p in variants} | {64})
    sets = a.sets.split(",")
    jobs = []
    for s in sets:
        if s == "bioid":
            jobs += [dict(c, set=s) for c in bioid_cases(1.0)]
        elif s == "bioid100":
            jobs += [dict(c, set=s) for c in bioid_cases(2.0)]
        elif s == "new100":
            jobs += [dict(c, set=s) for c in new_cases(2, a.max)]
        elif s == "new0":
            jobs += [dict(c, set=s) for c in new_cases(0, a.max)]
        elif s == "neg":
            jobs += [dict(c, set=s) for c in neg_cases()]
    with Pool(32, initializer=_init, initargs=(variants, ns, a.curve)) as p:
        res = p.map(job, jobs, chunksize=4)
    names = ["1.58"] + [n for n, _ in variants]
    print(f"Varianten: " + "; ".join(f"{n}={p}" for n, p in variants))
    print(f"{'Satz':9s} {'Variante':10s} {'n':>5s} {'med':>6s} {'<.10':>5s} {'gef.':>5s} {'fb':>6s} {'fb|g':>6s}")
    summary = {}
    for s in sets:
        rr = [r for c, r in zip(jobs, res) if c["set"] == s]
        for k in names:
            st = np.array([r[2][k][0] for r in rr])
            if s == "neg":
                fa = np.mean(st == 2)
                print(f"{s:9s} {k:10s} {len(rr):5d} {'':6s} {'':5s} FA {fa:6.3f}")
                summary[(s, k)] = dict(fa=fa)
                continue
            e = np.array([r[2][k][1] for r in rr])
            g = st == 2
            fb = np.mean(g & (e > .1))
            print(f"{s:9s} {k:10s} {len(rr):5d} {np.median(e):6.3f} {np.mean(e < .1):5.2f} {np.mean(g):5.2f} "
                  f"{fb:6.3f} {(np.mean(e[g] > .1) if g.any() else 0):6.3f}")
            summary[(s, k)] = dict(med=np.median(e), a10=np.mean(e < .1), gef=np.mean(g), fb=fb)
    if a.curve:
        print("\nKurve: thr -> je Satz gef./fb (bioid100, new100 ...), FA")
        for k in names[1:]:
            for thr in THRS:
                cols = []
                for s in sets:
                    rr = [r for c, r in zip(jobs, res) if c["set"] == s]
                    cm = np.array([r[2][k][2] for r in rr])
                    g = cm >= thr
                    if s == "neg":
                        cols.append(f"FA {np.mean(g):5.3f}")
                    else:
                        e = np.array([r[2][k][1] for r in rr])
                        cols.append(f"{s} {np.mean(g):5.2f}/{np.mean(g & (e > .1)):5.3f}")
                print(f"  {k:12s} thr {thr:3d}: " + "  ".join(cols))
    if a.arm:
        rng = np.random.default_rng(5)
        pool = [c for c in jobs if c["set"] in ("bioid100", "new100", "bioid")]
        pick = [pool[i] for i in rng.choice(len(pool), min(a.arm, len(pool)), replace=False)]
        cs = []
        for c in pick:
            img, box, _ = load_case(c)
            cs.append((img, box))
        costs = arm_costs(variants, cs, not a.noref_arm)
        print(f"\nARM-Instruktionen je Aufruf ({len(cs)} Faelle, gemischt bioid/bioid100/new100), Host == ARM bitgleich")
        for k, v in costs.items():
            v = np.array(v)
            print(f"  {k:10s} Median {int(np.median(v)):8d}  95% {int(np.percentile(v, 95)):8d}  Max {int(v.max()):8d}")


if __name__ == "__main__":
    main()
