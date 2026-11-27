/*
 * eye_flank.c — fd3-Variante F (Vergleich, nicht empfohlen): Augenpaar per Flanken-Kontrast-Suche (notes/fd3_eye_locate_track.md).
 *
 * Verfahren (kein Modell, keine Tabellen):
 *  A  Zellraster ueber die obere Gesichtshaelfte (Zelle ~ halber Irisdurchmesser, <= EF_GMAX Zellen).
 *  B  Iris-Merkmal je Rasterpunkt: 2x2-Innenblock dunkel, Flanken links/rechts (Sklera) und unten (Unterlid)
 *     heller; S = 2*min(L,R,U) - I  (wie eye2/eye_refine, nur gröber und ueber die ganze Region).
 *  C  Top-K lokale Maxima, dann Paarsuche: Abstand (rel. Boxbreite), Neigung (<= ~50 Grad), Lage der Mitte in
 *     der Box, Staerke-Balance; bestes Paar, sonst bestes Einzelauge (verdeckt/Halbprofil).
 *  D  Verfeinerung je Auge mit eye_refine (tools/eye2, unveraendert per #include) in einer Box um den Kandidaten
 *     (Kante aus dem Paarabstand), anschliessend Paar-Recheck.
 * Ausgabe je Auge: Mitte (Q4, Pixelmitte = 16i+8), Irisradius (Q4, anthropometrisch 0,093 * Augenabstand),
 * Konfidenz 0..255 (0 = nicht gefunden).
 *
 * Freistehendes C99, keine Globals/libc/Floats, kein '/' '%'. Host: gcc -O2 -shared -fPIC.
 */
#include "fd3_common.h"

typedef struct {
    int32_t cell_q10;      /* Zellkante = w*cell_q10/1024 (~halber Irisdurchmesser)           35 */
    int32_t rx0_q8, rx1_q8;/* Suchregion x relativ zur Box (Q8, darf < 0 / > 256 sein)       -20, 276 */
    int32_t ry0_q8, ry1_q8;/* Suchregion y                                                   28, 190 */
    int32_t gmax_w, gmax_h;/* Rastergrenze (work >= gmax_w*gmax_h)                            36, 22 */
    int32_t kmax;          /* Kandidaten (<= 12)                                              10 */
    int32_t dmin_q8, dmax_q8; /* Augenabstand rel. Boxbreite                                  50, 160 */
    int32_t d0_q8;         /* erwarteter Augenabstand                                         92 */
    int32_t tan_q8;        /* max |dy|/|dx| (Neigung)  256*tan(50 Grad)=305                   305 */
    int32_t mx0_q8, mx1_q8;/* Paarmitte x in der Box                                          60, 196 */
    int32_t my0_q8, my1_q8;/* Paarmitte y                                                     50, 175 */
    int32_t ey_q8;         /* erwartete Augenhoehe (Strafterm)                                107 */
    int32_t pen_d, pen_y;  /* Strafgewichte (Q8 von S-Summe je 1/4 Abweichung)                 64, 64 */
    int32_t bal_q8;        /* min(Si,Sj) >= bal*max/256                                        48 */
    int32_t conf_thr;      /* Paar-/Augen-Mindestkonfidenz                                     24 */
    int32_t refine;        /* 1 = eye_refine je Auge                                           1 */
    int32_t e_q8;          /* Augenbox fuer eye_refine = d*e_q8/256                             128 */
    int32_t single;        /* 1 = Einzelauge erlauben, wenn kein Paar                          1 */
} ef_params;

#define EF_DEFAULTS { 35, -20, 276, 28, 190, 36, 22, 10, 50, 160, 92, 305, 60, 196, 50, 175, 107, 64, 64, 48, 24, 1, 128, 1 }
#define EF_KMAX 12

enum { EF_NONE = 0, EF_SINGLE = 1, EF_PAIR = 2 };

typedef struct { int32_t s, x, y, f; } ef_cand;

/* Merkmal am Gitterpunkt (gx,gy) = linke obere Ecke des 2x2-Innenblocks; liest gx-1..gx+2, gy..gy+2.
 * S = 2*min(L,R,U) - I (Summen: I ueber 4 Zellen, Flanken ueber 2), *f = min-Flanke (2 Zellen). */
static int32_t ef_s(const uint8_t *g, int32_t GW, int32_t gx, int32_t gy, int32_t *f)
{
    const uint8_t *b0 = g + gy * GW + gx, *b1 = b0 + GW, *b2 = b1 + GW;
    int32_t I = b0[0] + b0[1] + b1[0] + b1[1], L = b0[-1] + b1[-1], R = b0[2] + b1[2], U = b2[0] + b2[1];
    int32_t m = L < R ? L : R;
    if (U < m) m = U;
    *f = m;
    return 2 * m - I;
}   /* Score, Mitte (Pixel*2), Flankenmittel*4 */

/*
 * img/stride/W/H : Luma; face: Gesichtsbox; out[2]: Augen in Bild-Reihenfolge (out[0] links im Bild).
 * work           : >= gmax_w*gmax_h Bytes (Default 792) — auch Arbeitspuffer fuer eye_refine (280 B).
 * dbg (optional) : 4*kmax int32: Kandidaten (s, x2, y2, f) nach Stufe C.
 * Rueckgabe EF_NONE / EF_SINGLE / EF_PAIR.
 */
int eye_flank(const uint8_t *img, int stride, int W, int H, const fd3_box *face, fd3_eye *out,
               void *work, const ef_params *p, int32_t *dbg)
{
    ef_params defp = EF_DEFAULTS;
    if (!p) p = &defp;
    uint8_t *g = (uint8_t *)work;
    out[0].x_q4 = out[0].y_q4 = out[0].r_q4 = out[0].conf = 0;
    out[1] = out[0];
    int32_t fw = face->w, fh = face->h;
    if (fw < 8 || fh < 8 || p->kmax > EF_KMAX || p->kmax < 1) return EF_NONE;

    /* ---- A: Raster ---- */
    int32_t x0 = face->x + ((fw * p->rx0_q8) >> 8), x1 = face->x + ((fw * p->rx1_q8) >> 8);
    int32_t y0 = face->y + ((fh * p->ry0_q8) >> 8), y1 = face->y + ((fh * p->ry1_q8) >> 8);
    if (x0 < 0) x0 = 0;
    if (y0 < 0) y0 = 0;
    if (x1 > W) x1 = W;
    if (y1 > H) y1 = H;
    int32_t c = (fw * p->cell_q10 + 512) >> 10;
    if (c < 1) c = 1;
    int32_t GW, GH;
    for (;;) {
        GW = (int32_t)udiv32((uint32_t)(x1 - x0 > 0 ? x1 - x0 : 0), (uint32_t)c);
        GH = (int32_t)udiv32((uint32_t)(y1 - y0 > 0 ? y1 - y0 : 0), (uint32_t)c);
        if (GW <= p->gmax_w && GH <= p->gmax_h) break;
        c += (c >> 3) + 1;
    }
    if (GW < 6 || GH < 4) return EF_NONE;
    x0 += (x1 - x0 - GW * c) >> 1;
    y0 += (y1 - y0 - GH * c) >> 1;
    int32_t s = c >> 2;
    if (s < 1) s = 1;
    int32_t n = (int32_t)udiv32((uint32_t)c, (uint32_t)s);
    if (n > 7) n = 7;
    uint32_t recip = udiv32(65536u, (uint32_t)(n * n));
    for (int32_t gy = 0; gy < GH; gy++) {
        const uint8_t *rowc = img + (y0 + gy * c + ((c - (n - 1) * s) >> 1)) * stride + x0 + ((c - (n - 1) * s) >> 1);
        for (int32_t gx = 0; gx < GW; gx++) {
            const uint8_t *cell = rowc + gx * c;
            uint32_t acc = 0;
            for (int32_t ky = 0; ky < n; ky++) {
                const uint8_t *r = cell + ky * s * stride;
                for (int32_t kx = 0; kx < n; kx++) acc += r[kx * s];
            }
            g[gy * GW + gx] = (uint8_t)((acc * recip) >> 16);
        }
    }

    /* ---- B+C: Merkmal, lokale Maxima, Top-K ---- */
    ef_cand cd[EF_KMAX];
    int32_t nc = 0, K = p->kmax;
    for (int32_t gy = 0; gy + 2 < GH; gy++)
        for (int32_t gx = 1; gx + 2 < GW; gx++) {
            int32_t f, sc = ef_s(g, GW, gx, gy, &f);
            if (sc <= 0) continue;
            int32_t lm = 1;                                  /* lokales Maximum (8 Nachbarn, Gleichstand: erster) */
            for (int32_t dy = -1; dy <= 1 && lm; dy++)
                for (int32_t dx = -1; dx <= 1; dx++) {
                    int32_t qx = gx + dx, qy = gy + dy, f2;
                    if ((dx | dy) == 0 || qy < 0 || qy + 2 >= GH || qx < 1 || qx + 2 >= GW) continue;
                    int32_t s2 = ef_s(g, GW, qx, qy, &f2);
                    if (s2 > sc || (s2 == sc && (dy < 0 || (dy == 0 && dx < 0)))) { lm = 0; break; }
                }
            if (!lm) continue;
            int32_t k = nc < K ? nc++ : K - 1;
            if (k == K - 1 && nc == K && cd[k].s >= sc) continue;
            while (k > 0 && cd[k - 1].s < sc) { cd[k] = cd[k - 1]; k--; }
            cd[k].s = sc; cd[k].f = f;
            cd[k].x = 2 * (x0 + (gx + 1) * c);              /* Mitte des 2x2-Blocks, Pixel*2 */
            cd[k].y = 2 * (y0 + (gy + 1) * c);
        }
    if (dbg) for (int32_t i = 0; i < K; i++) {
        dbg[4 * i] = i < nc ? cd[i].s : 0; dbg[4 * i + 1] = i < nc ? cd[i].x : 0;
        dbg[4 * i + 2] = i < nc ? cd[i].y : 0; dbg[4 * i + 3] = i < nc ? cd[i].f : 0;
    }
    if (nc == 0) return EF_NONE;

    /* ---- Paarsuche ---- */
    int32_t fx2 = 2 * face->x, fy2 = 2 * face->y;
    int32_t dmin = fw * p->dmin_q8 >> 7, dmax = fw * p->dmax_q8 >> 7, d0 = fw * p->d0_q8 >> 7;   /* *2 */
    int32_t best = 0, bi = -1, bj = -1, bd = 0;
    for (int32_t i = 0; i < nc; i++)
        for (int32_t j = 0; j < nc; j++) {
            if (i == j || cd[i].x >= cd[j].x) continue;
            int32_t dx = cd[j].x - cd[i].x, dy = cd[j].y - cd[i].y, ady = dy < 0 ? -dy : dy;
            if (ady * 256 > dx * p->tan_q8) continue;
            int32_t d = (int32_t)isqrt32((uint32_t)(dx * dx + dy * dy));
            if (d < dmin || d > dmax) continue;
            int32_t mx = ((cd[i].x + cd[j].x) >> 1) - fx2, my = ((cd[i].y + cd[j].y) >> 1) - fy2;
            if (mx * 128 < fw * p->mx0_q8 || mx * 128 > fw * p->mx1_q8) continue;
            if (my * 128 < fh * p->my0_q8 || my * 128 > fh * p->my1_q8) continue;
            int32_t si = cd[i].s, sj = cd[j].s, mn = si < sj ? si : sj, mxs = si < sj ? sj : si;
            if (mn * 256 < mxs * p->bal_q8) continue;
            int32_t sum = si + sj;
            /* Strafen: |d-d0|/d0 und |my-ey|/h, je in Viertel, quadratisch, Q8 der Summe */
            int32_t ed = (int32_t)udiv32((uint32_t)((d > d0 ? d - d0 : d0 - d) * 64), (uint32_t)(d0 + 1));
            int32_t ey = my * 128 - fh * p->ey_q8; if (ey < 0) ey = -ey;
            int32_t eyq = (int32_t)udiv32((uint32_t)ey, (uint32_t)(fh * 4 + 1));        /* (|dy|/h)*64 */
            int32_t pen = (p->pen_d * ed * ed + p->pen_y * eyq * eyq) >> 8;              /* Q8 */
            if (pen > 255) pen = 255;
            int32_t sc = sum * (256 - pen) >> 8;
            if (sc > best) { best = sc; bi = i; bj = j; bd = d; }
        }

    int32_t res = EF_PAIR, nsel = 2, sel[2];
    if (bi < 0) {
        if (!p->single) return EF_NONE;
        res = EF_SINGLE; nsel = 1; sel[0] = 0; bd = d0;
    } else { sel[0] = bi; sel[1] = bj; }

    /* ---- D: Verfeinerung + Konfidenz ---- */
    int32_t rq4 = (bd * 16 * 24 + 256) >> 9;          /* 0,093 * d (d ist *2): d*16*0.093/2 ~ d*16*24/512 */
    int32_t E = (bd * p->e_q8 + 256) >> 9;
    eye2_params ep = EYE2_DEFAULTS;
    ep.prior = 6; ep.emin = 7;
    for (int32_t k = 0; k < nsel; k++) {
        ef_cand *q = &cd[sel[k]];
        int32_t conf = (int32_t)udiv32((uint32_t)(q->s * 256), (uint32_t)(2 * q->f + 1));   /* Weber, 0..256 */
        int32_t xq = q->x * 8, yq = q->y * 8;
        if (p->refine && E >= ep.emin) {
            int32_t o[4];
            int ok = eye_refine(img, stride, W, H, (q->x >> 1) - (E >> 1), (q->y >> 1) - (E >> 1), E, E, o, work, &ep);
            if (ok) { xq = o[0]; yq = o[1]; conf = (conf + o[2]) >> 1; }
            else conf >>= 1;
        }
        if (conf > 255) conf = 255;
        int32_t o = nsel == 1 ? 0 : k;
        out[o].x_q4 = xq; out[o].y_q4 = yq; out[o].r_q4 = rq4; out[o].conf = conf;
    }
    if (res == EF_PAIR) {
        int32_t cmin = out[0].conf < out[1].conf ? out[0].conf : out[1].conf;
        if (cmin < p->conf_thr) {
            /* schwaches Paar: nur das staerkere Auge behalten, wenn Einzelaugen erlaubt */
            int32_t k = out[0].conf >= out[1].conf ? 0 : 1;
            if (!p->single || out[k].conf < p->conf_thr) { out[0].conf = out[1].conf = 0; return EF_NONE; }
            out[k ^ 1].conf = 0;
            return EF_SINGLE;
        }
    } else if (out[0].conf < p->conf_thr) { out[0].conf = 0; return EF_NONE; }
    return res;
}
