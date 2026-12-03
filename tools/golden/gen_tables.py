#!/usr/bin/env python3
"""gen_tables.py - erzeugt tools/mod/golden_tab.h: Sinustabelle (Viertelwelle, Q30) und Bitmap-Schrift (4 bit Alpha).

Schrift: DejaVu Sans Condensed Bold (Bitstream-Vera-Lizenz, frei weitergebbar), gerendert mit PIL, nur die Zeichen,
die die Anzeige braucht. Keine Glyphen aus der Ricoh-Firmware (oeffentliches Repo).
  PYTHONPATH=build/pytools:build/pylib python3 tools/golden/gen_tables.py [--size 17]
"""
import argparse, math
from pathlib import Path
from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parent.parent.parent
OUT = ROOT / "tools/mod/golden_tab.h"
FONT = "/usr/share/fonts/truetype/dejavu/DejaVuSansCondensed-Bold.ttf"
CHARS = " 0123456789GoldBueinm"
SIN_N = 256                                      # Viertelwelle, 257 Stuetzstellen


def sin_table():
    return [round(math.sin(math.pi / 2 * i / SIN_N) * (1 << 30)) for i in range(SIN_N + 1)]


BAM = 2 ** 32 / 360.0


def rate(deg_per_day):
    """Winkelrate -> (ganzzahliger Teil, Bruchteil * 2^32) in Binaerwinkel je Sekunde"""
    r = deg_per_day * BAM / 86400.0
    ri = int(r)
    return ri, int(round((r - ri) * 2 ** 32))


def astro_consts():
    """Low-Precision-Sonne (Astronomical Almanac): Zeit t = s seit 2000-01-01 00:00 UTC, d = (t - 43200) / 86400"""
    out = ["", "/* Sonne: Winkel(t) = W0 + RI * t + (RF * t) >> 32, Binaerwinkel (2^32 = 360 Grad) */"]
    for name, c0, c1 in (("GMST", 280.46061837, 360.98564736629), ("G", 357.529, 0.98560028),
                         ("Q", 280.459, 0.98564736)):
        w0 = (c0 - 0.5 * c1) % 360.0
        ri, rf = rate(c1)
        out += [f"#define GT_{name}_W0 {int(round(w0 * BAM)) & 0xFFFFFFFF}u",
                f"#define GT_{name}_RI {ri}u", f"#define GT_{name}_RF {rf}u"]
    q30 = lambda v: int(round(v * (1 << 30)))
    eps = math.radians(23.4393)
    out += [f"#define GT_C1 {int(round(1.915 * BAM))}u   /* 1.915 Grad */",
            f"#define GT_C2 {int(round(0.020 * BAM))}u   /* 0.020 Grad */",
            f"#define GT_SIN_EPS {q30(math.sin(eps))}", f"#define GT_COS_EPS {q30(math.cos(eps))}",
            f"#define GT_S_DAY {q30(math.sin(math.radians(6.0)))}     /* Gold oben: +6 Grad */",
            f"#define GT_S_GOLD {q30(math.sin(math.radians(-4.0)))}  /* Gold unten = Blau oben: -4 Grad */",
            f"#define GT_S_BLUE {q30(math.sin(math.radians(-6.0)))}  /* Blau unten: -6 Grad */",
            f"#define GT_S_SET {q30(math.sin(math.radians(-0.833)))}  /* Auf-/Untergang */",
            "/* Dezimalgrad*1e6 -> Binaerwinkel: (x * GT_DEG6) >> 24 */",
            f"#define GT_DEG6 {int(round(BAM / 1e6 * 2 ** 24))}LL"]
    return out


def font(size):
    f = ImageFont.truetype(FONT, size)
    asc, desc = f.getmetrics()
    h = asc + desc
    glyphs = []
    for ch in CHARS:
        adv = round(f.getlength(ch))
        w = max(1, adv)
        im = Image.new("L", (w, h), 0)
        ImageDraw.Draw(im).text((0, 0), ch, font=f, fill=255)
        px = [p >> 4 for p in im.tobytes()]
        glyphs.append((ch, w, adv, px))
    return h, asc, glyphs


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--size", type=int, default=17)
    a = ap.parse_args()
    h, asc, glyphs = font(a.size)
    st = sin_table()
    L = ["/* golden_tab.h - erzeugt von tools/golden/gen_tables.py, nicht von Hand aendern */",
         "#ifndef GOLDEN_TAB_H", "#define GOLDEN_TAB_H", "#include <stdint.h>", "",
         f"#define GT_SIN_N {SIN_N}", f"static const int32_t gt_sin[{SIN_N + 1}] = {{"]
    for i in range(0, len(st), 8):
        L.append("    " + ", ".join(str(v) for v in st[i:i + 8]) + ",")
    L += ["};", "", f"#define GT_FONT_H {h}", f"#define GT_FONT_ASC {asc}",
          f"static const char gt_chars[] = \"{CHARS}\";",
          f"static const uint8_t gt_w[{len(glyphs)}] = {{{', '.join(str(g[1]) for g in glyphs)}}};"]
    offs, blob = [], []
    for ch, w, adv, px in glyphs:
        offs.append(len(blob))
        nib = px + [0] * (len(px) & 1)
        blob += [nib[i] | (nib[i + 1] << 4) for i in range(0, len(nib), 2)]
    L.append(f"static const uint16_t gt_off[{len(offs)}] = {{{', '.join(map(str, offs))}}};")
    L.append(f"static const uint8_t gt_px[{len(blob)}] = {{")
    for i in range(0, len(blob), 24):
        L.append("    " + ", ".join(f"0x{b:02x}" for b in blob[i:i + 24]) + ",")
    L.append("};")
    L += astro_consts()
    L += ["#endif", ""]
    OUT.write_text("\n".join(L))
    print(f"{OUT}: Sinus {SIN_N + 1} x 4 B, Schrift {len(glyphs)} Zeichen, Hoehe {h}, {len(blob)} B Pixel")


if __name__ == "__main__":
    main()
