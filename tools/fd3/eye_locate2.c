/*
 * eye_locate2.c — Variante von eye_locate.c (notes/fd3_model_training.md): gleiche Schnittstelle eye_locate(),
 * gleiches Modellformat, zusaetzlich eye_locate_seed(): Starts am Augenpaar einer anderen Quelle (z.B. Mitten der
 * AHFD-Augenboxen der Herstellerbibliothek) statt aus der Gesichtsbox; Neigung des Saatpaars wird uebernommen.
 * Unplausible Saat (Abstand ausserhalb dmin..dmax der Box, |dy| > tan*|dx|) -> Start aus der Box wie eye_locate.
 * eye_locate.c bleibt unveraendert; diese Datei ersetzt sie (nicht zusaetzlich einbinden: gleiche Symbole).
 *
 * --- urspruenglicher Kopf eye_locate.c ---
 * eye_locate.c — fd3 (1): beide Augen direkt aus der Gesichtsbox (notes/fd3_eye_locate_track.md).
 *
 * Gelerntes Modell (tools/fd3/train_eyes.py, MUCT): Kaskade aus Regressionsbaeumen mit Pixelvergleichen,
 * Tests relativ zum aktuellen Augenpaar (u = halber Augenabstandsvektor -> Massstab und Neigung ohne
 * Trigonometrie). Paar-Stufen verschieben beide Augen gemeinsam, Augen-Stufen je Auge (gespiegelt, ein Modell).
 * P Starts (Box-Jitter) -> Median; Streuung der Starts = Konfidenz. Danach Paar-Plausibilitaet.
 *
 * Freistehendes C99: keine Globals (Modell = const im .text/.rodata), keine Floats, kein '/' '%'.
 * Stack: ~ P*16 B Ergebnisse + ~150 B (P <= 15 -> < 0,5 KiB). Kein Arbeitspuffer.
 */
#include "fd3_common.h"
#ifndef EM_MODEL
#define EM_MODEL "eye_model.h"
#endif
#include EM_MODEL

typedef struct {
    int32_t np;            /* Starts (1..15)                                                    15 */
    int32_t jit_q8;        /* Positions-Jitter der Starts, Anteil Boxbreite (Q8)                 20 */
    int32_t sjit_q8;       /* Skalen-Jitter (Q8)                                                 20 */
    int32_t ey_q8, uq_q8;  /* Box-Konvention: Augenhoehe, halber Augenabstand (Q8 von h bzw. w) EM */
    int32_t ex_q8;         /* Augenmitte x (Q8 von w)                                           128 */
    int32_t st0, st1;      /* Stufenbereich [st0, st1)                                          0, EM_NSTAGE */
    int32_t sprd_q8;       /* Streuung (Einheit |u|/256), bei der conf = 0                        96 */
    int32_t dmin_q8, dmax_q8; /* Augenabstand rel. Boxbreite                                   45, 200 */
    int32_t tan_q8;        /* max. Neigung |dy|/|dx|                                            300 */
    int32_t conf_thr;      /* Mindest-conf je Auge                                               64 */
    int32_t tap;           /* 0 = Einzelpixel, sonst Pixelmittel 2x2 ab Augenabstand >= tap px      0 */
} el_params;

#define EL_DEFAULTS { 15, 20, 20, EM_EY_Q8, EM_UQ_Q8, 128, 0, EM_NSTAGE, 96, 45, 200, 300, 64, 0 }

enum { EL_NONE = 0, EL_SINGLE = 1, EL_PAIR = 2 };

typedef struct { const uint8_t *img; int32_t stride, W, H, tap; } em_img;

static int32_t em_pix(const em_img *m, int32_t xq8, int32_t yq8)
{
    int32_t x = xq8 >> 8, y = yq8 >> 8;
    if (x < 0) x = 0;
    if (y < 0) y = 0;
    if (x > m->W - 2) x = m->W - 2;
    if (y > m->H - 2) y = m->H - 2;
    const uint8_t *p = m->img + y * m->stride + x;
    if (!m->tap) return p[0];
    return p[0] + p[1] + p[m->stride] + p[m->stride + 1];
}

/*
 * Kaskade auf einem Augenpaar e[0..3] = (x0, y0, x1, y1) in Q8-Pixeln, Stufen [s0, s1).
 * eye_mask: Bit k = Auge k in Augen-Stufen bewegen (Tracker: nur sichtbare Augen).
 */
static void em_run(const em_img *m, int32_t *e, int32_t s0, int32_t s1, int32_t eye_mask)
{
    for (int32_t si = s0; si < s1; si++) {
        const em_stage *st = &EM_STAGES[si];
        int32_t ux = (e[2] - e[0]) >> 1, uy = (e[3] - e[1]) >> 1;
        const int8_t *T = EM_TESTS + (uint32_t)st->first * (4 * ((1 << EM_DEPTH) - 1));
        const int8_t *L = EM_LEAVES + st->leaf0;
        int32_t nb = st->pair ? 1 : 2, dim = st->pair ? 4 : 2;
        int32_t acc[4];
        for (int32_t k = 0; k < nb; k++) {
            if (!st->pair && !((eye_mask >> k) & 1)) continue;
            int32_t ox, oy, sx, sh;
            if (st->pair) { ox = (e[0] + e[2]) >> 1; oy = (e[1] + e[3]) >> 1; sx = 1; sh = EM_PU_SHIFT; }
            else { ox = e[2 * k]; oy = e[2 * k + 1]; sx = k ? 1 : -1; sh = EM_EU_SHIFT; }
            acc[0] = acc[1] = acc[2] = acc[3] = 0;
            const int8_t *t = T;
            const int8_t *l = L;
            for (int32_t tr = 0; tr < st->ntree; tr++) {
                int32_t nd = 0;
                for (int32_t d = 0; d < EM_DEPTH; d++) {
                    const int8_t *c = t + 4 * nd;
                    int32_t ax = sx * c[0], ay = c[1], bx = sx * c[2], by = c[3];
                    int32_t p1 = em_pix(m, ox + ((ax * ux - ay * uy) >> sh), oy + ((ax * uy + ay * ux) >> sh));
                    int32_t p2 = em_pix(m, ox + ((bx * ux - by * uy) >> sh), oy + ((bx * uy + by * ux) >> sh));
                    nd = 2 * nd + 1 + (p1 > p2);
                }
                const int8_t *lv = l + (nd - ((1 << EM_DEPTH) - 1)) * dim;
                for (int32_t j = 0; j < dim; j++) acc[j] += lv[j];
                t += 4 * ((1 << EM_DEPTH) - 1);
                l += (1 << EM_DEPTH) * dim;
            }
            /* Rahmen -> Bild: d = (fx*ux - fy*uy, fx*uy + fy*ux), f = acc*q16/65536 (Einheit |u|) */
            for (int32_t j = 0; j < dim; j += 2) {
                int32_t fx = st->pair ? acc[j] : sx * acc[0], fy = st->pair ? acc[j + 1] : acc[1];
                int64_t dx = ((int64_t)fx * ux - (int64_t)fy * uy) * st->q16;
                int64_t dy = ((int64_t)fx * uy + (int64_t)fy * ux) * st->q16;
                int32_t w = st->pair ? j : 2 * k;
                e[w] += (int32_t)(dx >> 16);
                e[w + 1] += (int32_t)(dy >> 16);
            }
        }
    }
}

static void em_sort(int32_t *a, int32_t n)
{
    for (int32_t i = 1; i < n; i++) {
        int32_t v = a[i], j = i;
        while (j > 0 && a[j - 1] > v) { a[j] = a[j - 1]; j--; }
        a[j] = v;
    }
}

/*
 * img/stride/W/H : Luma; face: Gesichtsbox; out[0] = Auge links im Bild, out[1] rechts.
 * p NULL -> Defaults. Rueckgabe EL_NONE / EL_SINGLE (nur ein Auge conf >= thr) / EL_PAIR.
 * out[k].conf = 0 heisst: dieses Auge nicht bestaetigt (Position trotzdem bester Schaetzwert).
 */
int eye_locate_seed(const uint8_t *img, int stride, int W, int H, const fd3_box *face, const fd3_eye *seed,
                    fd3_eye *out, const el_params *p)
{
    el_params defp = EL_DEFAULTS;
    if (!p) p = &defp;
    int32_t np = p->np < 1 ? 1 : (p->np > 15 ? 15 : p->np);
    int32_t R[4][15];
    for (int32_t k = 0; k < 2; k++) out[k].x_q4 = out[k].y_q4 = out[k].r_q4 = out[k].conf = 0;
    if (face->w < 8 || face->h < 8 || W < 4 || H < 4) return EL_NONE;
    em_img m = { img, stride, W, H, 0 };
    int32_t w8 = face->w << 8, h8 = face->h << 8;
    int32_t mx = (face->x << 8) + ((w8 >> 8) * p->ex_q8), my = (face->y << 8) + ((h8 >> 8) * p->ey_q8);
    int32_t u0 = (w8 >> 8) * p->uq_q8, u0y = 0;
    if (seed) {                                      /* Saat: Q4 -> Q8, Plausibilitaet relativ zur Box */
        int32_t sx0 = seed[0].x_q4 << 4, sy0 = seed[0].y_q4 << 4, sx1 = seed[1].x_q4 << 4, sy1 = seed[1].y_q4 << 4;
        if (sx0 > sx1) { int32_t t = sx0; sx0 = sx1; sx1 = t; t = sy0; sy0 = sy1; sy1 = t; }
        int32_t sdx = sx1 - sx0, sdy = sy1 - sy0, ady = sdy < 0 ? -sdy : sdy;
        if (sdx > 0 && (int64_t)sdx * 256 >= (int64_t)w8 * p->dmin_q8 && (int64_t)sdx * 256 <= (int64_t)w8 * p->dmax_q8
            && (int64_t)ady * 256 <= (int64_t)sdx * p->tan_q8) {
            mx = (sx0 + sx1) >> 1; my = (sy0 + sy1) >> 1; u0 = sdx >> 1; u0y = sdy >> 1;
        }
    }
    if (p->tap && 2 * (u0 >> 8) >= p->tap) m.tap = 1;
    uint32_t rs = 0x9E3779B9u ^ (uint32_t)(face->x * 31 + face->y * 17 + face->w);
    for (int32_t i = 0; i < np; i++) {
        int32_t jx = 0, jy = 0, js = 0;
        if (i) {                                   /* Start 0 ohne Jitter */
            rs = rs * 1664525u + 1013904223u; jx = (int32_t)(rs >> 24) - 128;
            rs = rs * 1664525u + 1013904223u; jy = (int32_t)(rs >> 24) - 128;
            rs = rs * 1664525u + 1013904223u; js = (int32_t)(rs >> 24) - 128;
        }
        int32_t cx = mx + (((face->w * p->jit_q8) * jx) >> 7), cy = my + (((face->w * p->jit_q8) * jy) >> 7);
        int32_t uu = u0 + ((u0 >> 8) * ((p->sjit_q8 * js) >> 7));
        int32_t uv = u0y + ((u0y >> 8) * ((p->sjit_q8 * js) >> 7));
        int32_t e[4] = { cx - uu, cy - uv, cx + uu, cy + uv };
        em_run(&m, e, p->st0, p->st1, 3);
        if (e[0] > e[2]) { int32_t t = e[0]; e[0] = e[2]; e[2] = t; t = e[1]; e[1] = e[3]; e[3] = t; }
        for (int32_t j = 0; j < 4; j++) R[j][i] = e[j];
    }
    int32_t med[4];
    for (int32_t j = 0; j < 4; j++) { em_sort(R[j], np); med[j] = R[j][np >> 1]; }
    /* Streuung je Auge: Median der L1-Abstaende zum Median (sortierte Arrays -> Abstaende neu sortieren) */
    int32_t dxp = med[2] - med[0], dyp = med[3] - med[1];
    int32_t d = (int32_t)isqrt32((uint32_t)(((int64_t)dxp * dxp + (int64_t)dyp * dyp) >> 8)) << 4;  /* Q8 */
    int32_t uabs = d >> 1;
    int32_t conf[2];
    for (int32_t k = 0; k < 2; k++) {
        int32_t sp;
        if (np >= 3) {
            int32_t a[15];
            for (int32_t i = 0; i < np; i++) {
                int32_t ax = R[2 * k][i] - med[2 * k], ay = R[2 * k + 1][i] - med[2 * k + 1];
                a[i] = (ax < 0 ? -ax : ax) + (ay < 0 ? -ay : ay);
            }
            em_sort(a, np);
            sp = a[np >> 1];                         /* Q8 Pixel; Median Abstand der Starts zum Median */
        } else sp = 0;
        /* conf = 255 * (1 - sp/(sprd*|u|/256)) */
        int32_t lim = (int32_t)(((int64_t)uabs * p->sprd_q8) >> 8);
        int32_t c = lim > 0 ? 255 - (int32_t)udiv32((uint32_t)(sp > lim ? lim : sp) * 255u, (uint32_t)lim) : 0;
        conf[k] = c;
    }
    /* Paar-Plausibilitaet */
    int32_t ady = dyp < 0 ? -dyp : dyp;
    int32_t pm_x = ((med[0] + med[2]) >> 1) - (face->x << 8), pm_y = ((med[1] + med[3]) >> 1) - (face->y << 8);
    int ok = ((int64_t)d * 256 >= (int64_t)w8 * p->dmin_q8) && ((int64_t)d * 256 <= (int64_t)w8 * p->dmax_q8)
         && dxp > 0 && (int64_t)ady * 256 <= (int64_t)dxp * p->tan_q8
         && pm_x >= -(w8 >> 3) && pm_x <= w8 + (w8 >> 3) && pm_y >= -(h8 >> 3) && pm_y <= h8;
    if (!ok) conf[0] = conf[1] = 0;
    int32_t rq4 = (int32_t)(((int64_t)d * 24) >> 12);      /* 0,093 * IOD in Q4: d(Q8)*16*0.0938/256 */
    for (int32_t k = 0; k < 2; k++) {
        out[k].x_q4 = med[2 * k] >> 4; out[k].y_q4 = med[2 * k + 1] >> 4;
        out[k].r_q4 = rq4; out[k].conf = conf[k] >= p->conf_thr ? conf[k] : 0;
    }
    int32_t n = (out[0].conf > 0) + (out[1].conf > 0);
    return n == 2 ? EL_PAIR : (n == 1 ? EL_SINGLE : EL_NONE);
}

int eye_locate(const uint8_t *img, int stride, int W, int H, const fd3_box *face, fd3_eye *out,
               const el_params *p)
{
    return eye_locate_seed(img, stride, W, H, face, (const fd3_eye *)0, out, p);
}
