#!/usr/bin/env python3
"""
bench_aniso.py — 1.66 (notes/stage_fd3.md 20): Augensuche mit SIMULIERTER Kamera-Abtastung.

  PYTHONPATH=build/pytools:build/pylib python3 -P tools/fd3/bench_aniso.py [--sets bioid,new0,neg] [--max 2000]
        [--asp 2.3333] [--sp 0,0.025] [--arm 100]

Simulation je Fall (Datensaetze wie bench_fast.py, nie build/datasets/own):
  Ziel-Schrittweite sx_t ~ U[5, 12] Quellpixel je Kopiepixel (Body 1.64: 5,2 / 9,7 / 12,3). Originalbild horizontal um
  fx = 40*sx_t/w vergroessern (w = Boxbreite; Kopie-Boxbreite 40 px), vertikal um fy = fx/asp (asp = Pixel-Seiten-
  verhaeltnis, Body 2000x570 fuer 3:2: 7/3). PIL BICUBIC (antialiasiert beim Verkleinern). Optional Salz-und-Pfeffer
  (Anteil p, je zur Haelfte 0/255) im Quellbild (Modell der am Body beobachteten Ausreisser/feinen Strukturen).
  Box/Augen werden mitskaliert; gefundene Augen zurueck ins Original (x/fx, y/fy) und dort gegen die Wahrheit bewertet.
Methoden:
  1.60orig  eye_fast (1.60/1.64-Suche) auf dem ORIGINALBILD (Referenz = Zahlen aus stage_fd3 17.4)
  1.64cam   eye_fast auf dem Kamerabild (isotrope Abtastung nach der Breite = Body 1.64)
  1.66nn    eye_aniso, sy = sx*rq10/1024, naechster Nachbar
  1.66hXvY  eye_aniso mit Mittelung X x Y Stichproben je Kopiepixel
Kennzahlen wie bench_fast.py: med, <.10, gef. (bestaetigt), fb (bestaetigt UND e_max > 0,10, Anteil aller), FA (neg).
--arm N: ARM-Instruktionen (zig wie Firmware, unicorn) je Kopie+Suche auf N Faellen; Host == ARM bitgleich geprueft.
"""
import argparse, ctypes, math, struct, subprocess, sys, tempfile, zlib
from multiprocessing import Pool
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(HERE))
import bench_fast as BF                          # noqa: E402

MODEL = BF.MODEL
EZP = dict(np=4, jit_q8=20, sjit_q8=20, ey_q8=65, uq_q8=64, ex_q8=123, ntp=6, nte=6, sprd_q8=96, dmin_q8=45,
           dmax_q8=200, tan_q8=300, conf_thr=128, iodn=20, cy_q8=108)        # FD3CF/FD3CG/FD3CA (unveraendert)
AVGS = [(1, 1), (2, 1), (4, 1), (2, 2), (4, 2)]
_G = {}


class AnisoLib:
    def __init__(self, ax, ay):
        td = Path(tempfile.mkdtemp())
        so = td / "ea.so"
        subprocess.check_call(["gcc", "-O2", "-std=c99", "-Wall", "-shared", "-fPIC", f'-DEM_MODEL="{MODEL}"',
                               "-DEZ_N=64", f"-DEA_AVGX={ax}", f"-DEA_AVGY={ay}", "-I", str(HERE), "-o", str(so),
                               str(HERE / "fd3_aniso_all.c")])
        self.lib = ctypes.CDLL(str(so))
        self.fields, self.default = BF.ez_fields()
        self.P = type("EZP", (ctypes.Structure,), {"_fields_": [(f, ctypes.c_int32) for f in self.fields]})
        self.work = ctypes.create_string_buffer(64 * 64)

    def pbytes(self, params):
        p = dict(self.default, **params)
        return self.P(*[p[f] for f in self.fields])

    def locate(self, img, box, params, rq10):
        P = self.pbytes(params)
        H, W = img.shape
        img = np.ascontiguousarray(img, np.uint8)
        fb = (ctypes.c_int32 * 4)(*[int(v) for v in box])
        out = (ctypes.c_int32 * 8)()
        st = self.lib.eye_aniso(img.ctypes.data_as(ctypes.c_void_p), W, W, H, fb, out, ctypes.byref(P), int(rq10),
                                self.work)
        return st, [(out[4 * k] / 16, out[4 * k + 1] / 16, out[4 * k + 3]) for k in range(2)], list(out)


def simulate(img, box, eyes, rng, asp, sp):
    """Kamera-Quellbild (anamorph, vergroessert) + Box/Augen + rq10 + Skalen."""
    from PIL import Image
    H, W = img.shape
    sxt = rng.uniform(5.0, 12.0)
    fx = 40.0 * sxt / max(box[2], 8)
    nw = max(64, int(round(W * fx)))
    fx = nw / W
    nh = max(64, int(round(H * fx / asp)))
    fy = nh / H
    src = np.asarray(Image.fromarray(img).resize((nw, nh), Image.BICUBIC))
    if sp > 0:
        src = src.copy()
        m = rng.random(src.shape) < sp
        src[m] = np.where(rng.random(int(m.sum())) < 0.5, 0, 255).astype(np.uint8)
    b = (int(round(box[0] * fx)), int(round(box[1] * fy)), max(8, int(round(box[2] * fx))), max(1, int(round(box[3] * fy))))
    rq10 = int(round(1024 * fy / fx))
    return src, b, rq10, fx, fy


def _init(asp, sps):
    _G["fast"] = BF.FastLib(64)
    _G["an"] = {a: AnisoLib(*a) for a in AVGS}
    _G["asp"], _G["sps"] = asp, sps


def job(c):
    import cases
    img, box, eyes = BF.load_case(c)
    seed = zlib.crc32(repr((c.get("kind"), c.get("i"), c.get("path"), c.get("x"))).encode())
    out = {}
    st, e = _G["fast"].locate(img, box, EZP)
    pr = ((e[0][0], e[0][1]), (e[1][0], e[1][1]))
    out["1.60orig"] = (st, cases.eval_pair(pr, eyes)["emax"] if eyes else None)
    for sp in _G["sps"]:
        rng = np.random.default_rng(seed)
        src, b, rq10, fx, fy = simulate(img, box, eyes, rng, _G["asp"], sp)
        tag = f"/p{sp:g}"
        st, e = _G["fast"].locate(src, b, EZP)
        back = lambda e: ((e[0][0] / fx, e[0][1] / fy), (e[1][0] / fx, e[1][1] / fy))
        out["1.64cam" + tag] = (st, cases.eval_pair(back(e), eyes)["emax"] if eyes else None)
        for a in AVGS:
            st, e, _ = _G["an"][a].locate(src, b, EZP, rq10)
            nm = "1.66nn" if a == (1, 1) else f"1.66h{a[0]}v{a[1]}"
            out[nm + tag] = (st, cases.eval_pair(back(e), eyes)["emax"] if eyes else None)
    return c["set"], out


# ---------------- ARM-Instruktionen (Kopie + Suche, wie Firmware gebaut) ----------------
def arm_costs(cases_, asp):
    from unicorn import Uc, UC_ARCH_ARM, UC_MODE_ARM, UC_HOOK_BLOCK
    from unicorn.arm_const import UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3, UC_ARM_REG_SP, UC_ARM_REG_LR
    res = {}
    for a in AVGS:
        td = Path(tempfile.mkdtemp())
        (td / "x.ld").write_text(BF.LD % "eye_aniso")
        (td / "x.c").write_text(f'#include "{HERE / "eye_aniso.c"}"\n')
        elf = td / "x.elf"
        subprocess.check_call([sys.executable, "-m", "ziglang", "cc", *BF.cflags(), f'-DEM_MODEL="{MODEL}"', "-DEZ_N=64",
                               f"-DEA_AVGX={a[0]}", f"-DEA_AVGY={a[1]}", "-I", str(HERE), str(td / "x.c"), "-o", str(elf),
                               "-T", str(td / "x.ld"), "-Wl,--gc-sections", "-Wl,--entry=eye_aniso"])
        sys.path.insert(0, str(ROOT / "tools" / "cave"))
        import build_stage_eye2 as e2
        d = elf.read_bytes()
        _alloc, syms = e2.elf_symbols(d)
        shoff, = struct.unpack_from("<I", d, 0x20)
        shentsize, shnum, shstrndx = struct.unpack_from("<HHH", d, 0x2E)
        secs = [struct.unpack_from("<IIIIIIIIII", d, shoff + i * shentsize) for i in range(shnum)]
        stro = secs[shstrndx][4]
        nm = lambda o: d[stro + o:d.index(b"\0", stro + o)].decode()
        body = {nm(s[0]): (s[3], d[s[4]:s[4] + s[5]]) for s in secs if s[2] & 2 and s[5]}
        base, code = body[".text"]
        entry = {k: v for k, v, *_ in syms}["eye_aniso"]
        IMG, STK, DAT, RET = 0x40000000, 0x50000000, 0x51000000, 0x02A00000
        mu = Uc(UC_ARCH_ARM, UC_MODE_ARM)
        mu.mem_map(base & ~0xFFFF, (len(code) + 0x20000) & ~0xFFFF)
        mu.mem_write(base, code)
        mu.mem_map(STK - 0x10000, 0x10000); mu.mem_map(DAT, 0x10000); mu.mem_map(RET, 0x1000)
        mu.mem_map(IMG, 0x4000000)
        cnt = [0]
        mu.hook_add(UC_HOOK_BLOCK, lambda uc, ad, s, u: cnt.__setitem__(0, cnt[0] + s // 4))
        L = AnisoLib(*a)
        pb = bytes(L.pbytes(EZP))
        r = []
        for src, b, rq10 in cases_:
            H, W = src.shape
            mu.mem_write(IMG, np.ascontiguousarray(src).tobytes())
            mu.mem_write(DAT, struct.pack("<4i", *b)); mu.mem_write(DAT + 0x100, pb)
            sp = STK - 0x100
            args = [IMG, W, W, H, DAT, DAT + 0x40, DAT + 0x100, rq10, DAT + 0x1000]
            mu.mem_write(sp, struct.pack("<5I", *args[4:]))
            for rg, v in zip((UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3), args[:4]):
                mu.reg_write(rg, v)
            mu.reg_write(UC_ARM_REG_SP, sp); mu.reg_write(UC_ARM_REG_LR, RET)
            cnt[0] = 0
            mu.emu_start(entry, RET, count=50_000_000)
            st = mu.reg_read(UC_ARM_REG_R0)
            o = struct.unpack("<8i", mu.mem_read(DAT + 0x40, 32))
            sh, _e, raw = L.locate(src, b, EZP, rq10)
            assert st == sh and tuple(o) == tuple(raw), ("ARM != Host", a, st, sh)
            r.append(cnt[0])
        res["1.66nn" if a == (1, 1) else f"1.66h{a[0]}v{a[1]}"] = r
    return res


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--sets", default="bioid,new0,neg")
    ap.add_argument("--max", type=int, default=2000)
    ap.add_argument("--asp", type=float, default=7 / 3)
    ap.add_argument("--sp", default="0,0.025")
    ap.add_argument("--arm", type=int, default=0)
    a = ap.parse_args()
    sps = [float(x) for x in a.sp.split(",")]
    jobs = []
    for s in a.sets.split(","):
        if s == "bioid":
            jobs += [dict(c, set=s) for c in BF.bioid_cases(1.0)]
        elif s == "new0":
            jobs += [dict(c, set=s) for c in BF.new_cases(0, a.max)]
        elif s == "new100":
            jobs += [dict(c, set=s) for c in BF.new_cases(2, a.max)]
        elif s == "neg":
            jobs += [dict(c, set=s) for c in BF.neg_cases()]
    with Pool(32, initializer=_init, initargs=(a.asp, sps)) as p:
        res = p.map(job, jobs, chunksize=4)
    names = list(res[0][1].keys())
    print(f"asp {a.asp:.4f}, Salz/Pfeffer {sps}, Faelle {len(jobs)}")
    print(f"{'Satz':7s} {'Methode':18s} {'n':>5s} {'med':>6s} {'<.10':>5s} {'gef.':>5s} {'fb':>6s} {'fb|g':>6s}")
    for s in a.sets.split(","):
        rr = [o for st_, o in res if st_ == s]
        for k in names:
            st = np.array([o[k][0] for o in rr])
            if s == "neg":
                print(f"{s:7s} {k:18s} {len(rr):5d} {'':6s} {'':5s} FA {np.mean(st == 2):6.3f}")
                continue
            e = np.array([o[k][1] for o in rr])
            g = st == 2
            print(f"{s:7s} {k:18s} {len(rr):5d} {np.median(e):6.3f} {np.mean(e < .1):5.2f} {np.mean(g):5.2f} "
                  f"{np.mean(g & (e > .1)):6.3f} {(np.mean(e[g] > .1) if g.any() else 0):6.3f}")
    if a.arm:
        rng = np.random.default_rng(7)
        pool = [c for c in jobs if c["set"] != "neg"]
        cs = []
        for i in rng.choice(len(pool), min(a.arm, len(pool)), replace=False):
            img, box, eyes = BF.load_case(pool[i])
            src, b, rq10, _fx, _fy = simulate(img, box, eyes, np.random.default_rng(int(i)), a.asp, sps[-1])
            cs.append((src, b, rq10))
        costs = arm_costs(cs, a.asp)
        print(f"\nARM-Instruktionen eye_aniso (Kopie + Suche), {len(cs)} Faelle, Host == ARM bitgleich")
        for k, v in costs.items():
            v = np.array(v)
            print(f"  {k:10s} Median {int(np.median(v)):8d}  95% {int(np.percentile(v, 95)):8d}  Max {int(v.max()):8d}")


if __name__ == "__main__":
    main()
