/*
 * eye_aniso.c — Stufe fd3 1.66 (notes/stage_fd3.md 20): Kopie + Suche wie eye_fast.c (1.60), aber mit GETRENNTEN
 * Schrittweiten sx (Bildspalten je Kopiepixel) und sy (Bildzeilen je Kopiepixel).
 *
 * Anlass (Body 1.64): Der LV-Hauptframe ist anamorph (z. B. 2000 x 570 fuer eine 3:2-Szene, Pixel ~2,33x hoeher als
 * breit; Faktor je LV-Modus verschieden, P+0x104/0x106 = 7/3, 13/3, 11/3, 3, 5/3, 1). eye_fast.c tastet isotrop ab
 * (step nach der Boxbreite) -> das Gesicht ist in der Kopie 2,3x gestaucht. Hier: sx wie bisher aus der Boxbreite,
 * sy = sx * rq10 / 1024, rq10 = Bildzeilen je Bildspalte gleicher Szenenlaenge (Q10, vom Aufrufer aus der FD-Geometrie
 * berechnet). Damit ist die Kopie in Szeneneinheiten isotrop (Gesicht wie in Training/Benchmark, IOD ~20 px).
 *
 * Kopie: naechster Nachbar (EA_AVGX = EA_AVGY = 1, bytegleich eye_fast bei rq10 = 1024) oder Mittelwert aus
 * EA_AVGX x EA_AVGY Stichproben je Kopiepixel (gleichmaessig in der Zelle, Abstand (sx/EA_AVGX)>>8 bzw. (sy/EA_AVGY)>>8;
 * am Bildrand wird die erste Stichprobe so geklemmt, dass alle im Bild liegen -> Randpixel-Fortsetzung).
 * Suche: identisch ez_search (gleiche Kaskade, Starts, Plausibilitaet, conf) — nur Box-Hoehe in der Kopie aus sy und
 * Ruecktransformation je Achse. eye_fast.c wird unveraendert eingebunden (ez_run/ez_sort/ez_clamp, Modell).
 *
 * Freistehendes C99 wie eye_fast.c: keine Globals, keine Floats, keine Division ausser udiv32.
 */
#include "eye_fast.c"

#ifndef EA_AVGX
#define EA_AVGX 1               /* Stichproben je Kopiepixel horizontal: 1, 2 oder 4 */
#endif
#ifndef EA_AVGY
#define EA_AVGY 1               /* ... vertikal: 1 oder 2 */
#endif
typedef char ea_avg_ok[((EA_AVGX == 1 || EA_AVGX == 2 || EA_AVGX == 4) && (EA_AVGY == 1 || EA_AVGY == 2)) ? 1 : -1];
#define EA_RQ_MIN 64            /* rq10-Bereich (1/16 .. 4); ausserhalb weist der Aufrufer ab */
#define EA_RQ_MAX 4096

typedef struct { int32_t x0, y0, sx, sy; } ea_geo;   /* Kopie (i, j) <- Bild ((x0 + i*sx + sx/2) >> 8, (y0 + j*sy + sy/2) >> 8) */

/* Kopiergeometrie: sx wie ez_geom (>= 256, nur verkleinern), sy = round(sx * rq10 / 1024) (>= 16 bei rq10 >= 64;
 * bei sy < 256 wiederholt die Kopie Zeilen). Start-Augenmitte wie ez_geom. */
static void ea_geom(const fd3_box *face, const ez_params *p, int32_t rq10, ea_geo *g)
{
    int32_t u0 = face->w * p->uq_q8;
    int32_t iodn = p->iodn < 4 ? 4 : p->iodn;
    int32_t sx = (int32_t)udiv32((uint32_t)(2 * u0 + iodn - 1), (uint32_t)iodn);
    if (sx < 256) sx = 256;
    if (rq10 < EA_RQ_MIN) rq10 = EA_RQ_MIN;
    if (rq10 > EA_RQ_MAX) rq10 = EA_RQ_MAX;
    int32_t sy = (sx * rq10 + 512) >> 10;
    int32_t mx = (face->x << 8) + face->w * p->ex_q8, my = (face->y << 8) + face->h * p->ey_q8;
    g->sx = sx;
    g->sy = sy;
    g->x0 = mx - (EZ_N >> 1) * sx;
    g->y0 = my - ((EZ_N * p->cy_q8) >> 8) * sy;
}

/* Stichprobenraster je Achse: erste Stichprobe bei Zellmitte - (n-1)/(2n) * s (Q8), weitere im festen Abstand
 * d = (s/n) >> 8 Pixel. Rand: die ERSTE Stichprobe wird auf [0, lim - (n-1)*d] geklemmt (alle n liegen damit im Bild;
 * passt (n-1)*d nicht in lim, ist d = 0). n = 1: naechster Nachbar in der Zellmitte, geklemmt (== eye_fast). */
static int32_t ea_step(int32_t s, int32_t n, int32_t lim)
{
    int32_t d = n == 1 ? 0 : (n == 2 ? (s >> 1) >> 8 : (s >> 2) >> 8);
    return (n - 1) * d > lim ? 0 : d;
}

static int32_t ea_first(int32_t o, int32_t s, int32_t k, int32_t n, int32_t d, int32_t lim)
{
    int32_t v = o + k * s + (s >> 1) - (n == 1 ? 0 : (n == 2 ? s >> 2 : (3 * s) >> 3));
    return ez_clamp(v >> 8, lim - (n - 1) * d);
}

/* Erste Bildspalte / Bildzeile der Stichproben von Kopiespalte i / Kopiezeile j und der Abstand (fuer Invalidate) */
__attribute__((unused)) static int32_t ea_col(const ea_geo *g, int32_t i, int32_t W, int32_t *d)
{
    *d = ea_step(g->sx, EA_AVGX, W - 1);
    return ea_first(g->x0, g->sx, i, EA_AVGX, *d, W - 1);
}

__attribute__((unused)) static int32_t ea_row(const ea_geo *g, int32_t j, int32_t H, int32_t *d)
{
    *d = ea_step(g->sy, EA_AVGY, H - 1);
    return ea_first(g->y0, g->sy, j, EA_AVGY, *d, H - 1);
}

/* Kopie dst[EZ_N*EZ_N] = Mittel der EA_AVGX x EA_AVGY Stichproben (gerundet); liest nur Zeilen ea_row(j) + t*dy,
 * Spalten ea_col(i) + t*dx. */
static void ea_copy(const uint8_t *img, int32_t stride, int32_t W, int32_t H, const ea_geo *g, uint8_t *dst)
{
    uint16_t xi[EZ_N];
    int32_t dx, dy;
    for (int32_t i = 0; i < EZ_N; i++)
        xi[i] = (uint16_t)ea_col(g, i, W, &dx);
    for (int32_t j = 0; j < EZ_N; j++) {
        uint8_t *dd = dst + j * EZ_N;
        const uint8_t *r0 = img + ea_row(g, j, H, &dy) * stride;
#if EA_AVGX == 1 && EA_AVGY == 1
        (void)dx; (void)dy;
        for (int32_t i = 0; i < EZ_N; i += 4) {
            dd[i] = r0[xi[i]]; dd[i + 1] = r0[xi[i + 1]]; dd[i + 2] = r0[xi[i + 2]]; dd[i + 3] = r0[xi[i + 3]];
        }
#else
        /* je Stichprobe ein eigener Zeilenzeiger (Spaltenversatz t*dx eingerechnet): innen nur ldrb [p, c] + add */
        const uint8_t *p0 = r0, *p1 = r0 + dx, *p2 = r0 + 2 * dx, *p3 = r0 + 3 * dx;
#if EA_AVGY == 2
        const uint8_t *q0 = r0 + dy * stride, *q1 = q0 + dx, *q2 = q0 + 2 * dx, *q3 = q0 + 3 * dx;
#endif
        (void)p2; (void)p3; (void)p1;
        for (int32_t i = 0; i < EZ_N; i++) {
            int32_t c = xi[i];
            int32_t s = p0[c];
#if EA_AVGX >= 2
            s += p1[c];
#endif
#if EA_AVGX == 4
            s += p2[c] + p3[c];
#endif
#if EA_AVGY == 2
            s += q0[c];
#if EA_AVGX >= 2
            s += q1[c];
#endif
#if EA_AVGX == 4
            s += q2[c] + q3[c];
#endif
            (void)q1; (void)q2; (void)q3;
#endif
#define EA_NS (EA_AVGX * EA_AVGY)
            dd[i] = (uint8_t)(EA_NS == 2 ? (s + 1) >> 1 : (EA_NS == 4 ? (s + 2) >> 2 : (s + 4) >> 3));
        }
#endif
    }
}

/*
 * Suche auf der Kopie m mit Geometrie g (sx, sy); face = Gesichtsbox im Bild. Wie ez_search; Unterschiede:
 * Box-Hoehe in der Kopie hc = h*256*256/sy, Ruecktransformation X8 = x0 + c*sx/256, Y8 = y0 + c*sy/256,
 * Augenradius rq4 aus sx (Bildspalten).
 */
static int ea_search(const uint8_t *m, const ea_geo *g, const fd3_box *face, fd3_eye *out, const ez_params *p,
                     int32_t *ce)
{
    int32_t np = p->np < 1 ? 1 : (p->np > EZ_NP_MAX ? EZ_NP_MAX : p->np);
    int32_t R[4][EZ_NP_MAX];
    for (int32_t k = 0; k < 2; k++) out[k].x_q4 = out[k].y_q4 = out[k].r_q4 = out[k].conf = 0;
    if (face->w < 8 || face->h < 1 || g->sx < 256 || g->sy < 16) return 0;
    int32_t wc = (int32_t)udiv32((uint32_t)face->w << 16, (uint32_t)g->sx);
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
    for (int32_t j = 0; j < 4; j++) {
        ez_sort(R[j], np);
        med[j] = (np & 1) ? R[j][np >> 1] : (R[j][(np >> 1) - 1] + R[j][np >> 1]) >> 1;
    }
    int32_t dxp = med[2] - med[0], dyp = med[3] - med[1];
    int32_t d = (int32_t)isqrt32((uint32_t)(((int64_t)dxp * dxp + (int64_t)dyp * dyp) >> 8)) << 4;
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
    /* Paar-Plausibilitaet in Kopie-Q8 (Kopie ist in Szeneneinheiten isotrop -> Grenzen wie eye_fast) */
    int32_t hc = (int32_t)udiv32((uint32_t)face->h << 16, (uint32_t)g->sy);
    int32_t bx = mx - (int32_t)(((int64_t)wc * p->ex_q8) >> 8), by = my - (int32_t)(((int64_t)hc * p->ey_q8) >> 8);
    int32_t ady = dyp < 0 ? -dyp : dyp;
    int32_t pm_x = ((med[0] + med[2]) >> 1) - bx, pm_y = ((med[1] + med[3]) >> 1) - by;
    int ok = ((int64_t)d * 256 >= (int64_t)wc * p->dmin_q8) && ((int64_t)d * 256 <= (int64_t)wc * p->dmax_q8)
         && dxp > 0 && (int64_t)ady * 256 <= (int64_t)dxp * p->tan_q8
         && pm_x >= -(wc >> 3) && pm_x <= wc + (wc >> 3) && pm_y >= -(hc >> 3) && pm_y <= hc;
    if (!ok) conf[0] = conf[1] = 0;
    int32_t rq4 = (int32_t)(((int64_t)d * g->sx * 24) >> 20);
    for (int32_t k = 0; k < 2; k++) {
        int32_t X8 = g->x0 + (int32_t)(((int64_t)med[2 * k] * g->sx) >> 8);
        int32_t Y8 = g->y0 + (int32_t)(((int64_t)med[2 * k + 1] * g->sy) >> 8);
        out[k].x_q4 = X8 >> 4; out[k].y_q4 = Y8 >> 4;
        out[k].r_q4 = rq4; out[k].conf = conf[k] >= p->conf_thr ? conf[k] : 0;
    }
    if (ce) for (int32_t j = 0; j < 4; j++) ce[j] = med[j];
    int32_t n = (out[0].conf > 0) + (out[1].conf > 0);
    return n == 2 ? 2 : (n == 1 ? 1 : 0);
}

/* Host/Bench: Kopie + Suche in einem Aufruf (work >= EZ_N*EZ_N) */
int eye_aniso(const uint8_t *img, int stride, int W, int H, const fd3_box *face, fd3_eye *out, const ez_params *p,
              int32_t rq10, uint8_t *work)
{
    ea_geo g;
    ea_geom(face, p, rq10, &g);
    ea_copy(img, stride, W, H, &g, work);
    return ea_search(work, &g, face, out, p, 0);
}
