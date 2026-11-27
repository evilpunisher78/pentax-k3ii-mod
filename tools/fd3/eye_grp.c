/*
 * eye_grp.c — Stufe fd3 1.68 (notes/stage_fd3.md 21): Augensuche mit mehreren STARTGRUPPEN auf der anisotropen Kopie
 * (eye_aniso.c, unveraendert eingebunden; FD3CA bleibt bytegleich).
 *
 * Anlass (Body 1.66): Die Augen liegen relativ zur AHFD-Box der Kamera systematisch anders als in der Emulator-Konvention
 * (ex 0,48 w / ey 0,25 h): in den Body-Slots bei x 0,61..0,73 w und y 0,06..0,26 h. Die Kaskade konvergiert nur aus
 * ~+-0,1 Boxbreite; groesserer Jitter zerstoert die Bestaetigung (Streuung der Starts). Daher: n Gruppen zu je np Starts,
 * jede Gruppe um (dx, dy) * (Boxbreite, Boxhoehe) gegen die Standard-Startmitte versetzt, jede Gruppe mit eigener
 * Bestaetigung (Median, Streuung, Paar-Plausibilitaet exakt wie ea_search). Ausgewaehlt wird die Gruppe mit dem
 * hoechsten min(conf0, conf1) (gleich: die fruehere). Gruppe 0 mit (0, 0) und gleicher LCG-Folge == ea_search.
 */
#ifndef EG_HAVE_ANISO
#include "eye_aniso.c"
#endif

#ifndef EG_RUN
#define EG_RUN ez_run        /* 1.70 (eye_ram.c): Kaskade mit Modellzeigern aus dem Parameterblock */
#endif
#define EG_MAXG 4
typedef struct {
    int32_t n;                      /* Gruppen 1..EG_MAXG */
    int32_t dx_q8[EG_MAXG];         /* Versatz der Gruppenmitte, Q8 der Boxbreite (Kopie) */
    int32_t dy_q8[EG_MAXG];         /* Versatz der Gruppenmitte, Q8 der Boxhoehe (Kopie), negativ = nach oben */
} eg_grp;

/* Rueckgabe wie ea_search; *gsel = gewaehlte Gruppe (optional) */
static int eg_search(const uint8_t *m, const ea_geo *g, const fd3_box *face, fd3_eye *out, const ez_params *p,
                     const eg_grp *G, int32_t *ce, int32_t *gsel)
{
    int32_t np = p->np < 1 ? 1 : (p->np > EZ_NP_MAX ? EZ_NP_MAX : p->np);
    int32_t ng = G->n < 1 ? 1 : (G->n > EG_MAXG ? EG_MAXG : G->n);
    int32_t R[4][EZ_NP_MAX];
    for (int32_t k = 0; k < 2; k++) out[k].x_q4 = out[k].y_q4 = out[k].r_q4 = out[k].conf = 0;
    if (gsel) *gsel = 0;
    if (face->w < 8 || face->h < 1 || g->sx < 256 || g->sy < 16) return 0;
    int32_t wc = (int32_t)udiv32((uint32_t)face->w << 16, (uint32_t)g->sx);
    int32_t hc = (int32_t)udiv32((uint32_t)face->h << 16, (uint32_t)g->sy);
    int32_t mx = (EZ_N >> 1) << 8, my = ((EZ_N * p->cy_q8) >> 8) << 8;
    int32_t u0 = (int32_t)(((int64_t)wc * p->uq_q8) >> 8);
    int32_t bx = mx - (int32_t)(((int64_t)wc * p->ex_q8) >> 8), by = my - (int32_t)(((int64_t)hc * p->ey_q8) >> 8);
    uint32_t rs = 0x9E3779B9u ^ (uint32_t)(face->x * 31 + face->y * 17 + face->w);
    int32_t best = -1, bmed[4] = { 0, 0, 0, 0 }, bconf[2] = { 0, 0 }, bd = 0;
#ifdef __clang__
#pragma clang loop unroll(disable)
#endif
    for (int32_t gi = 0; gi < ng; gi++) {
        int32_t gx = mx + (int32_t)(((int64_t)wc * G->dx_q8[gi]) >> 8);
        int32_t gy = my + (int32_t)(((int64_t)hc * G->dy_q8[gi]) >> 8);
        for (int32_t i = 0; i < np; i++) {
            int32_t jx = 0, jy = 0, js = 0;
            if (i) {
                rs = rs * 1664525u + 1013904223u; jx = (int32_t)(rs >> 24) - 128;
                rs = rs * 1664525u + 1013904223u; jy = (int32_t)(rs >> 24) - 128;
                rs = rs * 1664525u + 1013904223u; js = (int32_t)(rs >> 24) - 128;
            }
            int32_t cx = gx + (int32_t)(((int64_t)wc * p->jit_q8 * jx) >> 15);
            int32_t cy = gy + (int32_t)(((int64_t)wc * p->jit_q8 * jy) >> 15);
            int32_t uu = u0 + ((u0 >> 8) * ((p->sjit_q8 * js) >> 7));
            int32_t e[4] = { cx - uu, cy, cx + uu, cy };
            EG_RUN(m, e, p);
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
        int32_t ady = dyp < 0 ? -dyp : dyp;
        int32_t pm_x = ((med[0] + med[2]) >> 1) - bx, pm_y = ((med[1] + med[3]) >> 1) - by;
        int ok = ((int64_t)d * 256 >= (int64_t)wc * p->dmin_q8) && ((int64_t)d * 256 <= (int64_t)wc * p->dmax_q8)
             && dxp > 0 && (int64_t)ady * 256 <= (int64_t)dxp * p->tan_q8
             && pm_x >= -(wc >> 3) && pm_x <= wc + (wc >> 3) && pm_y >= -(hc >> 3) && pm_y <= hc;
        if (!ok) conf[0] = conf[1] = 0;
        int32_t sc = conf[0] < conf[1] ? conf[0] : conf[1];
        if (sc > best) {
            best = sc; bd = d; bconf[0] = conf[0]; bconf[1] = conf[1];
            for (int32_t j = 0; j < 4; j++) bmed[j] = med[j];
            if (gsel) *gsel = gi;
        }
    }
    int32_t rq4 = (int32_t)(((int64_t)bd * g->sx * 24) >> 20);
    for (int32_t k = 0; k < 2; k++) {
        int32_t X8 = g->x0 + (int32_t)(((int64_t)bmed[2 * k] * g->sx) >> 8);
        int32_t Y8 = g->y0 + (int32_t)(((int64_t)bmed[2 * k + 1] * g->sy) >> 8);
        out[k].x_q4 = X8 >> 4; out[k].y_q4 = Y8 >> 4;
        out[k].r_q4 = rq4; out[k].conf = bconf[k] >= p->conf_thr ? bconf[k] : 0;
    }
    if (ce) for (int32_t j = 0; j < 4; j++) ce[j] = bmed[j];
    int32_t n = (out[0].conf > 0) + (out[1].conf > 0);
    return n == 2 ? 2 : (n == 1 ? 1 : 0);
}

/* Host/Bench: Kopie + Suche */
int eye_grp(const uint8_t *img, int stride, int W, int H, const fd3_box *face, fd3_eye *out, const ez_params *p,
            int32_t rq10, const eg_grp *G, uint8_t *work)
{
    ea_geo g;
    ea_geom(face, p, rq10, &g);
    ea_copy(img, stride, W, H, &g, work);
    return eg_search(work, &g, face, out, p, G, 0, 0);
}

#ifdef EG_EARLY
/*
 * 2.10-Kandidat (Lastsenkung): wie eg_search, aber
 *  - die Gruppen laufen ab 'first' (dann first+1, ... zyklisch); jede Gruppe bekommt den LCG-Zustand, den sie in
 *    eg_search (Reihenfolge 0..n-1) haette -> je Gruppe bitgleiche Rechnung, unabhaengig von der Reihenfolge;
 *  - Abbruch, sobald eine Gruppe beide Augen >= early_thr bestaetigt (early_thr <= 0: nie, == eg_search);
 *  - Gleichstand: kleinerer Gruppenindex gewinnt (wie eg_search).
 * *nrun = gerechnete Gruppen (optional).
 */
static int eg_search_e(const uint8_t *m, const ea_geo *g, const fd3_box *face, fd3_eye *out, const ez_params *p,
                       const eg_grp *G, int32_t first, int32_t early_thr, int32_t *ce, int32_t *gsel, int32_t *nrun)
{
    int32_t np = p->np < 1 ? 1 : (p->np > EZ_NP_MAX ? EZ_NP_MAX : p->np);
    int32_t ng = G->n < 1 ? 1 : (G->n > EG_MAXG ? EG_MAXG : G->n);
    int32_t R[4][EZ_NP_MAX];
    for (int32_t k = 0; k < 2; k++) out[k].x_q4 = out[k].y_q4 = out[k].r_q4 = out[k].conf = 0;
    if (gsel) *gsel = 0;
    if (nrun) *nrun = 0;
    if (face->w < 8 || face->h < 1 || g->sx < 256 || g->sy < 16) return 0;
    if (first < 0 || first >= ng) first = 0;
    int32_t wc = (int32_t)udiv32((uint32_t)face->w << 16, (uint32_t)g->sx);
    int32_t hc = (int32_t)udiv32((uint32_t)face->h << 16, (uint32_t)g->sy);
    int32_t mx = (EZ_N >> 1) << 8, my = ((EZ_N * p->cy_q8) >> 8) << 8;
    int32_t u0 = (int32_t)(((int64_t)wc * p->uq_q8) >> 8);
    int32_t bx = mx - (int32_t)(((int64_t)wc * p->ex_q8) >> 8), by = my - (int32_t)(((int64_t)hc * p->ey_q8) >> 8);
    uint32_t rs0 = 0x9E3779B9u ^ (uint32_t)(face->x * 31 + face->y * 17 + face->w);
    int32_t best = -1, bgi = 0, bmed[4] = { 0, 0, 0, 0 }, bconf[2] = { 0, 0 }, bd = 0, nr = 0;
#ifdef __clang__
#pragma clang loop unroll(disable)
#endif
    for (int32_t gk = 0; gk < ng; gk++) {
        int32_t gi = first + gk;
        if (gi >= ng) gi -= ng;
        uint32_t rs = rs0;
        for (int32_t t = 0; t < 3 * (np - 1) * gi; t++) rs = rs * 1664525u + 1013904223u;
        int32_t gx = mx + (int32_t)(((int64_t)wc * G->dx_q8[gi]) >> 8);
        int32_t gy = my + (int32_t)(((int64_t)hc * G->dy_q8[gi]) >> 8);
        for (int32_t i = 0; i < np; i++) {
            int32_t jx = 0, jy = 0, js = 0;
            if (i) {
                rs = rs * 1664525u + 1013904223u; jx = (int32_t)(rs >> 24) - 128;
                rs = rs * 1664525u + 1013904223u; jy = (int32_t)(rs >> 24) - 128;
                rs = rs * 1664525u + 1013904223u; js = (int32_t)(rs >> 24) - 128;
            }
            int32_t cx = gx + (int32_t)(((int64_t)wc * p->jit_q8 * jx) >> 15);
            int32_t cy = gy + (int32_t)(((int64_t)wc * p->jit_q8 * jy) >> 15);
            int32_t uu = u0 + ((u0 >> 8) * ((p->sjit_q8 * js) >> 7));
            int32_t e[4] = { cx - uu, cy, cx + uu, cy };
            EG_RUN(m, e, p);
            if (e[0] > e[2]) { int32_t t = e[0]; e[0] = e[2]; e[2] = t; t = e[1]; e[1] = e[3]; e[3] = t; }
            for (int32_t j = 0; j < 4; j++) R[j][i] = e[j];
        }
        nr++;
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
        int32_t ady = dyp < 0 ? -dyp : dyp;
        int32_t pm_x = ((med[0] + med[2]) >> 1) - bx, pm_y = ((med[1] + med[3]) >> 1) - by;
        int ok = ((int64_t)d * 256 >= (int64_t)wc * p->dmin_q8) && ((int64_t)d * 256 <= (int64_t)wc * p->dmax_q8)
             && dxp > 0 && (int64_t)ady * 256 <= (int64_t)dxp * p->tan_q8
             && pm_x >= -(wc >> 3) && pm_x <= wc + (wc >> 3) && pm_y >= -(hc >> 3) && pm_y <= hc;
        if (!ok) conf[0] = conf[1] = 0;
        int32_t sc = conf[0] < conf[1] ? conf[0] : conf[1];
        if (sc > best || (sc == best && gi < bgi)) {
            best = sc; bgi = gi; bd = d; bconf[0] = conf[0]; bconf[1] = conf[1];
            for (int32_t j = 0; j < 4; j++) bmed[j] = med[j];
        }
        if (early_thr > 0 && sc >= early_thr) break;
    }
    if (gsel) *gsel = bgi;
    if (nrun) *nrun = nr;
    int32_t rq4 = (int32_t)(((int64_t)bd * g->sx * 24) >> 20);
    for (int32_t k = 0; k < 2; k++) {
        int32_t X8 = g->x0 + (int32_t)(((int64_t)bmed[2 * k] * g->sx) >> 8);
        int32_t Y8 = g->y0 + (int32_t)(((int64_t)bmed[2 * k + 1] * g->sy) >> 8);
        out[k].x_q4 = X8 >> 4; out[k].y_q4 = Y8 >> 4;
        out[k].r_q4 = rq4; out[k].conf = bconf[k] >= p->conf_thr ? bconf[k] : 0;
    }
    if (ce) for (int32_t j = 0; j < 4; j++) ce[j] = bmed[j];
    int32_t n = (out[0].conf > 0) + (out[1].conf > 0);
    return n == 2 ? 2 : (n == 1 ? 1 : 0);
}

/* Host/Bench */
int eye_grp_e(const uint8_t *img, int stride, int W, int H, const fd3_box *face, fd3_eye *out, const ez_params *p,
              int32_t rq10, const eg_grp *G, int32_t first, int32_t early_thr, int32_t *gsel, int32_t *nrun, uint8_t *work)
{
    ea_geo g;
    ea_geom(face, p, rq10, &g);
    ea_copy(img, stride, W, H, &g, work);
    return eg_search_e(work, &g, face, out, p, G, first, early_thr, 0, gsel, nrun);
}
#endif
