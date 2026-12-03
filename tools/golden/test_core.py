#!/usr/bin/env python3
"""test_core.py - Host-Test fuer tools/mod/golden_core.c (Goldene/Blaue Stunde, notes/plan_golden.md).

1. Host-Bau (gcc) und Vergleich mit tools/golden/sun.py (double):
   Sonnenhoehe, Phase, naechster Wechsel, GPS-Umrechnung, Datum -> Sekunden.
2. Kreuzbau wie die Blobs (zig, arm-freestanding, Soft-Float, -nostdlib): keine offenen Symbole (keine
   __aeabi-Division/-Float), kein VFP/NEON, kein .data/.bss, Groesse.
3. Bild: Leiste 2c-schmal auf einen LV-Hintergrund (build/golden/lv_bg.png, falls vorhanden) -> build/golden/core_*.png
  PYTHONPATH=build/pytools:build/pylib python3 tools/golden/test_core.py [--n 4000]
"""
import argparse, math, random, struct, subprocess, sys, tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(Path(__file__).parent))
sys.path.insert(0, str(ROOT / "tools/cave"))
import sun                                        # noqa: E402

MOD = ROOT / "tools/mod"
OUT = ROOT / "build/golden"
EPOCH = datetime(2000, 1, 1, tzinfo=timezone.utc)

HOST_MAIN = r"""
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "golden_core.h"
int main(void) {
    char cmd[16];
    long a, b, c;
    while (scanf("%15s %ld %ld %ld", cmd, &a, &b, &c) == 4) {
        if (!strcmp(cmd, "sun")) {
            int nx = -1;
            int32_t s = gc_sinh((int32_t)a, (int32_t)b, (uint32_t)c);
            uint32_t dt = gc_next_change((int32_t)a, (int32_t)b, (uint32_t)c, &nx);
            char t[32];
            gc_text(t, sizeof t, (int32_t)a, (int32_t)b, (uint32_t)c);
            printf("%d %d %u %d |%s|\n", s, gc_phase(s), dt, nx, t);
        } else if (!strcmp(cmd, "gps")) {
            printf("%d\n", gc_deg6_from_gps((uint32_t)a, (int)b));
        } else if (!strcmp(cmd, "utc")) {
            printf("%u\n", gc_utc_from_gps((uint32_t)a, (uint32_t)b));
        } else if (!strcmp(cmd, "draw")) {   /* a=lat6 b=lon6 c=t; liest 720x480 RGBA von stdin-Datei */
            static uint32_t buf[720 * 480];
            FILE *f = fopen("in.rgba", "rb"); if (fread(buf, 4, 720 * 480, f) != 720 * 480) return 1; fclose(f);
            gc_canvas cv = { buf, 720, 338, 3, 122, 44 };
            printf("drawn %d\n", gc_draw(&cv, (int32_t)a, (int32_t)b, (uint32_t)c));
            f = fopen("out.rgba", "wb"); fwrite(buf, 4, 720 * 480, f); fclose(f);
            printf("ok\n");
        }
        fflush(stdout);
    }
    return 0;
}
"""


def host_build(tmp):
    (tmp / "main.c").write_text(HOST_MAIN)
    exe = tmp / "gc"
    subprocess.run(["gcc", "-O2", "-Wall", "-Wextra", "-Werror", "-I", str(MOD), str(tmp / "main.c"),
                    str(MOD / "golden_core.c"), "-o", str(exe)], check=True)
    return exe


def run(exe, lines, cwd):
    r = subprocess.run([str(exe)], input="\n".join(lines) + "\n", capture_output=True, text=True, cwd=cwd, check=True)
    return r.stdout.splitlines()


def ref(lat, lon, t):
    """sun.py mit derselben Definition: (sinh, Phase, Sekunden bis Wechsel, naechste Phase)"""
    tt = EPOCH + timedelta(seconds=t)
    h = sun.sun_pos(tt, lat, lon)[0]
    ph = lambda h: 3 if h > 6 else 2 if h >= -4 else 1 if h >= -6 else 0
    p0 = ph(h)
    for s in range(60, 86401, 60):
        if ph(sun.sun_pos(tt + timedelta(seconds=s), lat, lon)[0]) != p0:
            lo, hi = s - 60, s
            while hi - lo > 1:
                m = (lo + hi) // 2
                if ph(sun.sun_pos(tt + timedelta(seconds=m), lat, lon)[0]) != p0:
                    hi = m
                else:
                    lo = m
            return math.sin(math.radians(h)), p0, hi, ph(sun.sun_pos(tt + timedelta(seconds=hi), lat, lon)[0]), h
    return math.sin(math.radians(h)), p0, None, None, h


def test_sun(exe, tmp, n):
    rnd = random.Random(7)
    cases = []
    for _ in range(n):
        lat = rnd.uniform(-66, 66)
        lon = rnd.uniform(-180, 180)
        t = rnd.randrange(int((datetime(2024, 1, 1, tzinfo=timezone.utc) - EPOCH).total_seconds()),
                          int((datetime(2040, 1, 1, tzinfo=timezone.utc) - EPOCH).total_seconds()))
        cases.append((lat, lon, t))
    out = run(exe, [f"sun {round(la * 1e6)} {round(lo * 1e6)} {t}" for la, lo, t in cases], tmp)
    dh, dts, phase_bad, near, vis_bad, vis_n = [], [], 0, 0, 0, 0
    for (la, lo, t), line in zip(cases, out):
        txt = line.split("|")[1]
        s, p, dt, nx = line.split("|")[0].split()
        s, p, dt = int(s) / 2 ** 30, int(p), int(dt)
        rs, rp, rdt, rnx, h = ref(la, lo, t)
        dh.append(abs(math.degrees(math.asin(max(-1, min(1, s)))) - h))
        if p != rp:
            # nur zulaessig direkt an einer Schwelle
            if min(abs(h - x) for x in (6, -4, -6)) < 0.03:
                near += 1
            else:
                phase_bad += 1
        elif rdt is not None and dt != 0xFFFFFFFF:
            dts.append(abs(dt - rdt))
            # Sichtbarkeit: in Gold/Blau oder <= 3600 s vor deren Beginn (Grenzfaelle +-30 s ausgenommen)
            want = rp in (1, 2) or (rnx in (1, 2) and rdt <= 3600)
            if abs(rdt - 3600) > 30:
                vis_n += want
                vis_bad += want != (txt != "")
    dh.sort(); dts.sort()
    q = lambda a, f: a[min(len(a) - 1, int(len(a) * f))]
    ok = phase_bad == 0 and dh[-1] < 0.05 and q(dts, 0.99) <= 60 and vis_bad == 0
    return ok, (f"Sonne: {n} Zufallsfaelle (Breite -66..66, 2024..2039): |dHoehe| max {dh[-1]:.4f} Grad, 99 % "
                f"{q(dh, .99):.4f}; Phase falsch {phase_bad} (an der Schwelle {near}); |dWechsel| median {q(dts, .5)} s, "
                f"99 % {q(dts, .99)} s, max {dts[-1]} s; Sichtbarkeit falsch {vis_bad} (sichtbar {vis_n})")


def test_gps(exe, tmp):
    cases = [(51300000, 0, 51.5), (10150000, 1, -(10 + 15 / 60)), (0, 0, 0.0),
             (179599999, 1, -(179 + 59.9999 / 60)), (48083000, 0, 48 + 8.3 / 60)]
    out = run(exe, [f"gps {m} {n} 0" for m, n, _ in cases], tmp)
    bad = [(c, o) for c, o in zip(cases, out) if abs(int(o) / 1e6 - c[2]) > 2e-6]
    dates = [(143000000, 2122026, datetime(2026, 12, 2, 14, 30)), (0, 1012000, datetime(2000, 1, 1)),
             (235959999, 29022028, datetime(2028, 2, 29, 23, 59, 59)), (120000000, 31122099, datetime(2099, 12, 31, 12))]
    out2 = run(exe, [f"utc {h} {d} 0" for h, d, _ in dates], tmp)
    bad += [(d, o) for d, o in zip(dates, out2)
            if int(o) != int((d[2].replace(tzinfo=timezone.utc) - EPOCH).total_seconds())]
    inv = run(exe, ["utc 250000000 2122026 0", "utc 120000000 32132026 0", "utc 120000000 1011999 0"], tmp)
    bad += [("ungueltig", o) for o in inv if int(o) != 0xFFFFFFFF]
    return not bad, f"GPS/Datum: {len(cases)} Koordinaten, {len(dates)} Daten, 3 ungueltige -> {'ok' if not bad else bad}"


def elf_info(d):
    """ELF32 LE: {Abschnitt: (Bytes, Groesse)}, offene Symbole"""
    shoff, = struct.unpack_from("<I", d, 0x20)
    shentsize, shnum, shstrndx = struct.unpack_from("<HHH", d, 0x2E)
    sh = [struct.unpack_from("<IIIIIIIIII", d, shoff + i * shentsize) for i in range(shnum)]
    strtab = sh[shstrndx]
    nm = lambda o, tab: d[tab[4] + o:d.index(b"\0", tab[4] + o)].decode()
    secs, und = {}, []
    for h in sh:
        name = nm(h[0], strtab)
        if h[5] and h[1] in (1, 8):          # PROGBITS / NOBITS
            secs[name] = (d[h[4]:h[4] + h[5]] if h[1] == 1 else b"", h[5])
        if h[1] == 2:                        # SYMTAB
            st = sh[h[6]]
            for o in range(h[4], h[4] + h[5], 16):
                n, v, sz, info, oth, shndx = struct.unpack_from("<IIIBBH", d, o)
                if shndx == 0 and n:
                    und.append(nm(n, st))
    return secs, sorted(set(und))


def test_cross():
    import build_stage_eye2 as e2
    tmp = Path(tempfile.mkdtemp())
    obj = tmp / "gc.o"
    e2.zig("cc", *e2.CFLAGS, "-Os", "-c", "-I", str(MOD), str(MOD / "golden_core.c"), "-o", str(obj), capture=True)
    d = obj.read_bytes()
    secs, und = elf_info(d)
    text = sum(len(b) for k, (b, _) in secs.items() if k.startswith(".text"))
    ro = sum(len(b) for k, (b, _) in secs.items() if k.startswith(".rodata"))
    rw = sum(sz for k, (_, sz) in secs.items() if k.startswith((".data", ".bss")))
    from capstone import Cs, CS_ARCH_ARM, CS_MODE_ARM
    md = Cs(CS_ARCH_ARM, CS_MODE_ARM)
    vfp = []
    for k, (b, _) in secs.items():
        if k.startswith(".text"):
            for i in md.disasm(b, 0):
                if i.mnemonic.startswith("v") or i.mnemonic in ("sdiv", "udiv", "svc", "mrc", "mcr"):
                    vfp.append(f"{k}+{i.address:#x} {i.mnemonic}")
    ok = not und and not vfp and not rw
    return ok, (f"Kreuzbau zig {e2.ZIG_VERSION} (Blob-CFLAGS, -Os): .text {text} B, .rodata {ro} B, .data/.bss {rw} B, "
                f"offene Symbole {und or 'keine'}, VFP/div/svc {vfp[:5] or 'keine'}")


def test_draw(exe, tmp):
    from PIL import Image
    bgp = OUT / "lv_bg.png"                              # LV-Screenshot als Hintergrund, sonst graue Flaeche
    bg = Image.open(bgp).convert("RGBA") if bgp.exists() else Image.new("RGBA", (720, 480), (90, 90, 100, 255))
    shots = []
    lat6, lon6 = 51000000, 10000000
    for label, hh, mm in (("tag, 1 h 18 min vorher", 13, 0), ("tag, 49 min vorher", 13, 30), ("gold", 14, 58),
                          ("blue", 15, 46), ("nach blue", 16, 0), ("morgens", 5, 40)):
        t = int((datetime(2026, 12, 2, hh, mm, tzinfo=timezone.utc) - EPOCH).total_seconds())
        (tmp / "in.rgba").write_bytes(bg.tobytes())
        assert run(exe, [f"draw {lat6} {lon6} {t}"], tmp)[-1] == "ok"
        im = Image.frombytes("RGBA", bg.size, (tmp / "out.rgba").read_bytes())
        # Ebene 1 ueber das LV-Bild legen (Pixel-Alpha), wie die Hardware es [vermutet] mischt
        diff = Image.new("RGBA", bg.size, (0, 0, 0, 0))
        diff.paste(im.crop((338, 3, 460, 47)), (338, 3))
        comp = Image.alpha_composite(bg, diff)
        OUT.mkdir(parents=True, exist_ok=True)
        p = OUT / f"core_{label.split(',')[0].replace(' ', '_')}_{hh:02d}{mm:02d}.png"
        comp.convert("RGB").save(p)
        shots.append((label, f"{hh + 1:02d}:{mm:02d} MEZ", p))
    W, H, PAD, CAP = 720, 480, 12, 34
    sheet = Image.new("RGB", (2 * (W + PAD) + PAD, 3 * (H + CAP + PAD) + PAD), (245, 245, 245))
    from PIL import ImageDraw, ImageFont
    d = ImageDraw.Draw(sheet)
    fnt = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", 20)
    for i, (label, when, p) in enumerate(shots):
        x = PAD + (i % 2) * (W + PAD); y = PAD + (i // 2) * (H + CAP + PAD)
        d.text((x, y + 6), f"C-Kern: {label} ({when}, 51 N 10 O, 02.12.2026)", font=fnt, fill=(20, 20, 20))
        sheet.paste(Image.open(p), (x, y + CAP))
    OUT.mkdir(parents=True, exist_ok=True)
    sheet.save(OUT / "core_all.png")
    return True, f"Bild: {OUT / 'core_all.png'} ({len(shots)} Zustaende)"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--n", type=int, default=3000)
    a = ap.parse_args()
    tmp = Path(tempfile.mkdtemp())
    exe = host_build(tmp)
    res = [test_gps(exe, tmp), test_sun(exe, tmp, a.n), test_cross(), test_draw(exe, tmp)]
    for ok, txt in res:
        print(("[OK ] " if ok else "[BAD] ") + txt)
    return 0 if all(ok for ok, _ in res) else 1


if __name__ == "__main__":
    raise SystemExit(main())
