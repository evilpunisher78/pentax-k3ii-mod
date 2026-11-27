/*
 * eye_fast.c — Stufe fd3 1.60 (notes/stage_fd3.md 17): Augensuche wie eye_locate.c, aber auf einer KOPIE.
 *
 * (1) ez_geom/ez_copy: Gesichtsausschnitt in einem Zug in einen eigenen Puffer EZ_N x EZ_N (Stride EZ_N) kopieren,
 *     unterabgetastet auf einen festen Ziel-Augenabstand iodn (nur verkleinern, nie vergroessern; naechster Nachbar
 *     an der Mitte der Zielzelle). Ausserhalb des Bildes: Randpixel (wie em_pix).
 * (2) ez_search: Kaskade (gleiches Modell, gleiches Format wie eye_locate.c) auf der Kopie; Pixel ausserhalb der Kopie
 *     werden auf deren Rand geklemmt. Parameter fuer weniger Starts / Baeume je Stufe / Stufen.
 * Ergebnis in Bild-Q4 (wie eye_locate: out[0] = links im Bild), conf je Auge wie eye_locate (Streuung der Starts).
 *
 * Freistehendes C99: keine Globals (Modell = const), keine Floats, keine Division ausser udiv32/sdiv32 (je Aufruf
 * wenige), kein '/' '%'. Stack < 0,5 KiB. Unveraendert: eye_locate.c, eye_model*.h.
 */
#include "fd3_common.h"
#ifndef EM_MODEL
#define EM_MODEL "eye_model.h"
#endif
#include EM_MODEL

#ifndef EZ_N
#define EZ_N 64                 /* Kopie EZ_N x EZ_N Bytes (Zweierpotenz: Klemmen per usat) */
#endif
#define EZ_NP_MAX 9

typedef struct {
    int32_t np;            /* Starts 1..9                                                          3 */
    int32_t jit_q8;        /* Positions-Jitter der Starts, Anteil Boxbreite (Q8)                  20 */
    int32_t sjit_q8;       /* Skalen-Jitter (Q8)                                                  20 */
    int32_t ey_q8, uq_q8;  /* Box-Konvention: Augenhoehe, halber Augenabstand (Q8 von h bzw. w)  65, 64 */
    int32_t ex_q8;         /* Augenmitte x (Q8 von w)                                            123 */
    int32_t nsp, nse;      /* benutzte Paar-/Augenstufen (von vorn)                               EM */
    int32_t ntp, nte;      /* Baeume je Paar-/Augenstufe (von vorn)                               EM */
    int32_t sprd_q8;       /* Streuung (Einheit |u|/256), bei der conf = 0                         96 */
    int32_t dmin_q8, dmax_q8; /* Augenabstand rel. Boxbreite                                     45, 200 */
    int32_t tan_q8;        /* max. Neigung |dy|/|dx|                                             300 */
    int32_t conf_thr;      /* Mindest-conf je Auge                                                96 */
    int32_t iodn;          /* Ziel-Augenabstand in der Kopie (px)                                  20 */
    int32_t cy_q8;         /* Zeile der Start-Augenmitte in der Kopie (Q8 von EZ_N)               108 */
} ez_params;

#define EZ_DEFAULTS { 3, 20, 20, 65, 64, 123, EM_NPSTAGE, EM_NSTAGE - EM_NPSTAGE, 30, 30, 96, 45, 200, 300, 96, 20, 108 }

typedef struct { int32_t x0, y0, step; } ez_geo;     /* Kopie (i, j) <- Bild ((x0 + i*step + step/2) >> 8, ...) Q8 */

/* Kopiergeometrie aus der Gesichtsbox (Bildpixel). step >= 256 (nur verkleinern). */
static void ez_geom(const fd3_box *face, const ez_params *p, ez_geo *g)
{
    int32_t u0 = face->w * p->uq_q8;                                /* halber Augenabstand, Bild-Q8 */
    int32_t iodn = p->iodn < 4 ? 4 : p->iodn;
    int32_t step = (int32_t)udiv32((uint32_t)(2 * u0 + iodn - 1), (uint32_t)iodn);
    if (step < 256) step = 256;
    int32_t mx = (face->x << 8) + face->w * p->ex_q8, my = (face->y << 8) + face->h * p->ey_q8;
    g->step = step;
    g->x0 = mx - (EZ_N >> 1) * step;
    g->y0 = my - ((EZ_N * p->cy_q8) >> 8) * step;
}

static int32_t ez_clamp(int32_t v, int32_t hi) { return v < 0 ? 0 : (v > hi ? hi : v); }

/* Kopie dst[EZ_N*EZ_N]; liest nur Zeilen ry(j) = clamp((y0 + j*step + step/2) >> 8) und Spalten cx(i). */
static void ez_copy(const uint8_t *img, int32_t stride, int32_t W, int32_t H, const ez_geo *g, uint8_t *dst)
{
    uint16_t xi[EZ_N];
    int32_t h = g->step >> 1;
    for (int32_t i = 0; i < EZ_N; i++)
        xi[i] = (uint16_t)ez_clamp((g->x0 + i * g->step + h) >> 8, W - 1);
    for (int32_t j = 0; j < EZ_N; j++) {
        const uint8_t *row = img + ez_clamp((g->y0 + j * g->step + h) >> 8, H - 1) * stride;
        uint8_t *d = dst + j * EZ_N;
        for (int32_t i = 0; i < EZ_N; i += 4) {
            d[i] = row[xi[i]]; d[i + 1] = row[xi[i + 1]]; d[i + 2] = row[xi[i + 2]]; d[i + 3] = row[xi[i + 3]];
        }
    }
}

/* Zeile der Kopie j -> Bildzeile (fuer Invalidate/Pruefungen im Glue) */
__attribute__((unused)) static int32_t ez_row(const ez_geo *g, int32_t j, int32_t H)
{
    return ez_clamp((g->y0 + j * g->step + (g->step >> 1)) >> 8, H - 1);
}

/* Klemmen auf die Kopie: clamp(v >> S, 0, EZ_N-1); ARM: ein usat (EZ_N == 64) */
#if defined(__arm__) && EZ_N == 64
#define EZ_CL(v, S) __extension__({ int32_t r_; __asm__("usat %0, #6, %1, asr #" #S : "=r"(r_) : "r"(v)); r_; })
#else
#define EZ_CL(v, S) ez_clamp((v) >> (S), EZ_N - 1)
#endif
#define EZ_NODE(S, SX) do { \
        const int8_t *c = t + 4 * nd; \
        int32_t ax = c[0], ay = c[1], bx = c[2], by = c[3]; \
        int32_t p1 = m[EZ_CL(OY + (SX) * ax * V + ay * U, S) * EZ_N + EZ_CL(OX + (SX) * ax * U - ay * V, S)]; \
        int32_t p2 = m[EZ_CL(OY + (SX) * bx * V + by * U, S) * EZ_N + EZ_CL(OX + (SX) * bx * U - by * V, S)]; \
        nd = 2 * nd + 1 + (p1 > p2); \
    } while (0)

/* Ein Baum (Tiefe 6, ausgerollt). Test (ax, ay), u = (U, V) Q8, Spiegelung SX = +-1 (Augen-Stufe, linkes Auge -1):
 * Kopie-Punkt = ((OX + SX*ax*U - ay*V) >> S, (OY + SX*ax*V + ay*U) >> S) mit OX = ox << sh, S = sh + 8
 * (== ox + ((SX*ax*U - ay*V) >> sh) in Q8, dann Pixel; exakt, da ox*2^sh ganzzahlig). Rueckgabe Blatt 0..63. */
#define EZ_TREE_FN(name, S, SX) \
static int32_t name(const uint8_t *m, const int8_t *t, int32_t U, int32_t V, int32_t OX, int32_t OY) \
{ \
    int32_t nd = 0; \
    EZ_NODE(S, SX); EZ_NODE(S, SX); EZ_NODE(S, SX); EZ_NODE(S, SX); EZ_NODE(S, SX); EZ_NODE(S, SX); \
    return nd - 63; \
}
typedef char ez_depth_ok[(EM_DEPTH == 6 && EM_PU_SHIFT == 5 && EM_EU_SHIFT == 7 && EZ_N == 64) ? 1 : -1];
EZ_TREE_FN(ez_tree_p, 13, 1)
EZ_TREE_FN(ez_tree_l, 15, -1)
EZ_TREE_FN(ez_tree_r, 15, 1)

/* Augenpaar e[4] (Kopie-Q8) im sicheren Bereich halten (Ueberlaufschutz bei divergierenden Starts) */
static void ez_bound(int32_t *e)
{
    for (int32_t j = 0; j < 4; j++) {
        if (e[j] < -(EZ_N << 8)) e[j] = -(EZ_N << 8);
        if (e[j] > (2 * EZ_N) << 8) e[j] = (2 * EZ_N) << 8;
    }
}

static void ez_run(const uint8_t *m, int32_t *e, const ez_params *p)
{
    for (int32_t si = 0; si < EM_NSTAGE; si++) {
        const em_stage *st = &EM_STAGES[si];
        int32_t nt;
        if (st->pair) { if (si >= p->nsp) continue; nt = p->ntp; }
        else { if (si - EM_NPSTAGE >= p->nse) break; nt = p->nte; }
        if (nt > st->ntree) nt = st->ntree;
        int32_t ux = (e[2] - e[0]) >> 1, uy = (e[3] - e[1]) >> 1;
        const int8_t *T = EM_TESTS + (uint32_t)st->first * (4 * ((1 << EM_DEPTH) - 1));
        const int8_t *L = EM_LEAVES + st->leaf0;
        /* Blattsummen gepackt (hi16 = erste, lo16 = zweite Komponente; |Summe| <= 30*127 < 2^15): weniger Register */
        if (st->pair) {
            int32_t OX = ((e[0] + e[2]) >> 1) << EM_PU_SHIFT, OY = ((e[1] + e[3]) >> 1) << EM_PU_SHIFT;
            int32_t s01 = 0, s23 = 0;
            const int8_t *Te = T + nt * (4 * 63);
            for (; T < Te; T += 4 * 63, L += 64 * 4) {
                const int8_t *lv = L + 4 * ez_tree_p(m, T, ux, uy, OX, OY);
                s01 += lv[0] * 65536 + lv[1];
                s23 += lv[2] * 65536 + lv[3];
            }
            int32_t a1 = (int16_t)s01, a0 = (s01 - a1) >> 16, a3 = (int16_t)s23, a2 = (s23 - a3) >> 16;
            e[0] += (int32_t)((((int64_t)a0 * ux - (int64_t)a1 * uy) * st->q16) >> 16);
            e[1] += (int32_t)((((int64_t)a0 * uy + (int64_t)a1 * ux) * st->q16) >> 16);
            e[2] += (int32_t)((((int64_t)a2 * ux - (int64_t)a3 * uy) * st->q16) >> 16);
            e[3] += (int32_t)((((int64_t)a2 * uy + (int64_t)a3 * ux) * st->q16) >> 16);
        } else {
            for (int32_t k = 0; k < 2; k++) {
                int32_t sx = k ? 1 : -1;
                int32_t OX = e[2 * k] << EM_EU_SHIFT, OY = e[2 * k + 1] << EM_EU_SHIFT;
                int32_t s01 = 0;
                const int8_t *t = T, *l = L, *te = T + nt * (4 * 63);
                for (; t < te; t += 4 * 63, l += 64 * 2) {
                    const int8_t *lv = l + 2 * (k ? ez_tree_r(m, t, ux, uy, OX, OY) : ez_tree_l(m, t, ux, uy, OX, OY));
                    s01 += lv[0] * 65536 + lv[1];
                }
                int32_t a1 = (int16_t)s01, a0 = (s01 - a1) >> 16;
                int32_t fx = sx * a0, fy = a1;
                e[2 * k] += (int32_t)((((int64_t)fx * ux - (int64_t)fy * uy) * st->q16) >> 16);
                e[2 * k + 1] += (int32_t)((((int64_t)fx * uy + (int64_t)fy * ux) * st->q16) >> 16);
            }
        }
        ez_bound(e);
    }
}

static void ez_sort(int32_t *a, int32_t n)
{
    for (int32_t i = 1; i < n; i++) {
        int32_t v = a[i], j = i;
        while (j > 0 && a[j - 1] > v) { a[j] = a[j - 1]; j--; }
        a[j] = v;
    }
}

/*
 * Suche auf der Kopie m (EZ_N x EZ_N) mit Geometrie g; face = Gesichtsbox im Bild. out wie eye_locate (Bild-Q4).
 * Rueckgabe EL_NONE(0) / EL_SINGLE(1) / EL_PAIR(2). ce[4] (optional): Augen in Kopie-Q8 (x0,y0,x1,y1).
 */
static int ez_search(const uint8_t *m, const ez_geo *g, const fd3_box *face, fd3_eye *out, const ez_params *p,
                     int32_t *ce)
{
    int32_t np = p->np < 1 ? 1 : (p->np > EZ_NP_MAX ? EZ_NP_MAX : p->np);
    int32_t R[4][EZ_NP_MAX];
    for (int32_t k = 0; k < 2; k++) out[k].x_q4 = out[k].y_q4 = out[k].r_q4 = out[k].conf = 0;
    if (face->w < 8 || face->h < 8 || g->step < 256) return 0;
    /* Box in Kopie-Q8: Breite wc = w*256*256/step; Start-Augenmitte genau (EZ_N/2, row(cy)) */
    int32_t wc = (int32_t)udiv32((uint32_t)face->w << 16, (uint32_t)g->step);
    int32_t mx = (EZ_N >> 1) << 8, my = ((EZ_N * p->cy_q8) >> 8) << 8;
    int32_t u0 = (int32_t)(((int64_t)wc * p->uq_q8) >> 8);
    uint32_t rs = 0x9E3779B9u ^ (uint32_t)(face->x * 31 + face->y * 17 + face->w);
    for (int32_t i = 0; i < np; i++) {
        int32_t jx = 0, jy = 0, js = 0;
        if (i) {
            rs = rs * 1664525u + 1013904223u; jx = (int32_t)(rs >> 24) - 128;
            rs = rs * 1664525u + 1013904223u; jy = (int32_t)(rs >> 24) - 128;
            rs = rs * 1664525u + 1013904223u; js = (int32_t)(rs >> 24) - 128;
        }
        int32_t cx = mx + (int32_t)(((int64_t)wc * p->jit_q8 * jx) >> 15);
        int32_t cy = my + (int32_t)(((int64_t)wc * p->jit_q8 * jy) >> 15);
        int32_t uu = u0 + ((u0 >> 8) * ((p->sjit_q8 * js) >> 7));
        int32_t e[4] = { cx - uu, cy, cx + uu, cy };
        ez_run(m, e, p);
        if (e[0] > e[2]) { int32_t t = e[0]; e[0] = e[2]; e[2] = t; t = e[1]; e[1] = e[3]; e[3] = t; }
        for (int32_t j = 0; j < 4; j++) R[j][i] = e[j];
    }
    int32_t med[4];
    for (int32_t j = 0; j < 4; j++) {                 /* Median; gerade np: Mittel der beiden mittleren */
        ez_sort(R[j], np);
        med[j] = (np & 1) ? R[j][np >> 1] : (R[j][(np >> 1) - 1] + R[j][np >> 1]) >> 1;
    }
    int32_t dxp = med[2] - med[0], dyp = med[3] - med[1];
    int32_t d = (int32_t)isqrt32((uint32_t)(((int64_t)dxp * dxp + (int64_t)dyp * dyp) >> 8)) << 4;  /* Q8 */
    int32_t uabs = d >> 1;
    int32_t conf[2];
    for (int32_t k = 0; k < 2; k++) {
        int32_t sp = 0;
        if (np >= 2) {
            int32_t a[EZ_NP_MAX];
            for (int32_t i = 0; i < np; i++) {
                int32_t ax = R[2 * k][i] - med[2 * k], ay = R[2 * k + 1][i] - med[2 * k + 1];
                a[i] = (ax < 0 ? -ax : ax) + (ay < 0 ? -ay : ay);
            }
            ez_sort(a, np);
            sp = a[np >> 1];
        }
        int32_t lim = (int32_t)(((int64_t)uabs * p->sprd_q8) >> 8);
        conf[k] = (lim > 0 && np >= 2) ? 255 - (int32_t)udiv32((uint32_t)(sp > lim ? lim : sp) * 255u, (uint32_t)lim) : 0;
    }
    /* Paar-Plausibilitaet (in Kopie-Q8; Box-Ursprung in der Kopie: Start-Mitte - (ex, ey) der Box) */
    int32_t hc = (int32_t)udiv32((uint32_t)face->h << 16, (uint32_t)g->step);
    int32_t bx = mx - (int32_t)(((int64_t)wc * p->ex_q8) >> 8), by = my - (int32_t)(((int64_t)hc * p->ey_q8) >> 8);
    int32_t ady = dyp < 0 ? -dyp : dyp;
    int32_t pm_x = ((med[0] + med[2]) >> 1) - bx, pm_y = ((med[1] + med[3]) >> 1) - by;
    int ok = ((int64_t)d * 256 >= (int64_t)wc * p->dmin_q8) && ((int64_t)d * 256 <= (int64_t)wc * p->dmax_q8)
         && dxp > 0 && (int64_t)ady * 256 <= (int64_t)dxp * p->tan_q8
         && pm_x >= -(wc >> 3) && pm_x <= wc + (wc >> 3) && pm_y >= -(hc >> 3) && pm_y <= hc;
    if (!ok) conf[0] = conf[1] = 0;
    /* Kopie-Q8 -> Bild-Q4: X8 = x0 + c*step/256 (Zellmitte: Kopie-Pixel i <-> Bild [x0 + i*step, x0 + (i+1)*step)) */
    int32_t rq4 = (int32_t)(((int64_t)d * g->step * 24) >> 20);
    for (int32_t k = 0; k < 2; k++) {
        int32_t X8 = g->x0 + (int32_t)(((int64_t)med[2 * k] * g->step) >> 8);
        int32_t Y8 = g->y0 + (int32_t)(((int64_t)med[2 * k + 1] * g->step) >> 8);
        out[k].x_q4 = X8 >> 4; out[k].y_q4 = Y8 >> 4;
        out[k].r_q4 = rq4; out[k].conf = conf[k] >= p->conf_thr ? conf[k] : 0;
    }
    if (ce) for (int32_t j = 0; j < 4; j++) ce[j] = med[j];
    int32_t n = (out[0].conf > 0) + (out[1].conf > 0);
    return n == 2 ? 2 : (n == 1 ? 1 : 0);
}

/* Host/Bench: Kopie + Suche in einem Aufruf (work >= EZ_N*EZ_N) */
int eye_fast(const uint8_t *img, int stride, int W, int H, const fd3_box *face, fd3_eye *out, const ez_params *p,
             uint8_t *work)
{
    ez_geo g;
    ez_geom(face, p, &g);
    ez_copy(img, stride, W, H, &g, work);
    return ez_search(work, &g, face, out, p, 0);
}
