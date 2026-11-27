/*
 * eye_ram.c — Stufe fd3 1.70 (notes/stage_fd3.md 22): Kaskade wie ez_run (eye_fast.c), aber Modelldaten ueber Zeiger
 * je Stufe aus einem Parameterblock (er_params, beginnt mit ez_params) — damit kann die Suche dasselbe Modell aus dem
 * Flash-Cave ODER aus einer kompakten RAM-Kopie lesen (nur die ER_NT ersten Baeume je Stufe, die die schnelle Suche
 * benutzt). Rechnung identisch zu ez_run, solange die Daten gleich sind (gleiche Baeume, gleiche Reihenfolge).
 * Liest im RAM-Pfad nichts aus dem Modell im Flash (Stufendaten pair/nt/q16 stehen ebenfalls im Parameterblock).
 * eye_grp.c wird mit EG_RUN = er_run eingebunden (eye_aniso.c / eye_fast.c unveraendert).
 */
#ifndef ER_NT
#define ER_NT 6                       /* Baeume je Stufe in der Kopie (== FD3_NTREE) */
#endif
#include "eye_aniso.c"
static void er_run(const uint8_t *m, int32_t *e, const ez_params *pp);
#define EG_HAVE_ANISO 1
#define EG_RUN(m, e, p) er_run((m), (e), (p))
#include "eye_grp.c"

typedef char er_nt_ok[(ER_NT >= 1 && ER_NT <= 30) ? 1 : -1];
typedef char er_par_ok[(sizeof(ez_params) % 4 == 0) ? 1 : -1];
#define ER_TB (4 * ((1 << EM_DEPTH) - 1))              /* Testbytes je Baum (252) */

typedef struct {
    ez_params p;                       /* MUSS erstes Feld sein (eg_search reicht &p durch) */
    const int8_t *t[EM_NSTAGE];        /* Tests der Stufe (Baum 0) */
    const int8_t *l[EM_NSTAGE];        /* Blaetter der Stufe (Baum 0) */
    int32_t q16[EM_NSTAGE];
    uint8_t pair[EM_NSTAGE], nt[EM_NSTAGE];
} er_params;

/* Groesse der kompakten Kopie (Tests + Blaetter der ersten ER_NT Baeume je Stufe), Byte */
#define ER_LEAFB(pr) ((pr) ? 64 * 4 : 64 * 2)

/* Parameterblock fuer das Modell im Flash (Original-Layout) bzw. eine kompakte Kopie ab base (Tests aller Stufen
 * hintereinander, dann Blaetter aller Stufen). ntree = min(ER_NT, Stufe.ntree). */
static void er_setup(er_params *P, const ez_params *p, const int8_t *base)
{
    {                                   /* Feldweise Kopie (freistehend: kein memcpy) */
        const volatile int32_t *a = (const volatile int32_t *)p;
        int32_t *d = (int32_t *)&P->p;
        for (uint32_t i = 0; i < sizeof(ez_params) / 4; i++) d[i] = a[i];
    }
    uint32_t ot = 0, ol = 0;
    for (int32_t si = 0; si < EM_NSTAGE; si++) ol += ER_NT * ER_TB;
    for (int32_t si = 0; si < EM_NSTAGE; si++) {
        const em_stage *st = &EM_STAGES[si];
        int32_t nt = st->ntree < ER_NT ? st->ntree : ER_NT;
        P->q16[si] = st->q16; P->pair[si] = st->pair; P->nt[si] = (uint8_t)nt;
        if (!base) {
            P->t[si] = EM_TESTS + (uint32_t)st->first * ER_TB;
            P->l[si] = EM_LEAVES + st->leaf0;
        } else {
            P->t[si] = base + ot;
            P->l[si] = base + ol;
        }
        ot += ER_NT * ER_TB;
        ol += ER_NT * ER_LEAFB(st->pair);
    }
}

/* == ez_run, Modell ueber P */
static void er_run(const uint8_t *m, int32_t *e, const ez_params *pp)
{
    const er_params *P = (const er_params *)pp;
    const ez_params *p = &P->p;
    for (int32_t si = 0; si < EM_NSTAGE; si++) {
        int32_t pair = P->pair[si], nt;
        if (pair) { if (si >= p->nsp) continue; nt = p->ntp; }
        else { if (si - EM_NPSTAGE >= p->nse) break; nt = p->nte; }
        if (nt > P->nt[si]) nt = P->nt[si];
        int32_t ux = (e[2] - e[0]) >> 1, uy = (e[3] - e[1]) >> 1;
        const int8_t *T = P->t[si];
        const int8_t *L = P->l[si];
        int32_t q16 = P->q16[si];
        if (pair) {
            int32_t OX = ((e[0] + e[2]) >> 1) << EM_PU_SHIFT, OY = ((e[1] + e[3]) >> 1) << EM_PU_SHIFT;
            int32_t s01 = 0, s23 = 0;
            const int8_t *Te = T + nt * (4 * 63);
            for (; T < Te; T += 4 * 63, L += 64 * 4) {
                const int8_t *lv = L + 4 * ez_tree_p(m, T, ux, uy, OX, OY);
                s01 += lv[0] * 65536 + lv[1];
                s23 += lv[2] * 65536 + lv[3];
            }
            int32_t a1 = (int16_t)s01, a0 = (s01 - a1) >> 16, a3 = (int16_t)s23, a2 = (s23 - a3) >> 16;
            e[0] += (int32_t)((((int64_t)a0 * ux - (int64_t)a1 * uy) * q16) >> 16);
            e[1] += (int32_t)((((int64_t)a0 * uy + (int64_t)a1 * ux) * q16) >> 16);
            e[2] += (int32_t)((((int64_t)a2 * ux - (int64_t)a3 * uy) * q16) >> 16);
            e[3] += (int32_t)((((int64_t)a2 * uy + (int64_t)a3 * ux) * q16) >> 16);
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
                e[2 * k] += (int32_t)((((int64_t)fx * ux - (int64_t)fy * uy) * q16) >> 16);
                e[2 * k + 1] += (int32_t)((((int64_t)fx * uy + (int64_t)fy * ux) * q16) >> 16);
            }
        }
        ez_bound(e);
    }
}

/* Host/Bench: Kopie + Suche; base = 0 (Flash-Layout) oder kompakte Kopie */
int eye_ram(const uint8_t *img, int stride, int W, int H, const fd3_box *face, fd3_eye *out, const ez_params *p,
            int32_t rq10, const eg_grp *G, const int8_t *base, uint8_t *work)
{
    er_params P;
    er_setup(&P, p, base);
    ea_geo g;
    ea_geom(face, p, rq10, &g);
    ea_copy(img, stride, W, H, &g, work);
    return eg_search(work, &g, face, out, &P.p, G, 0, 0);
}
