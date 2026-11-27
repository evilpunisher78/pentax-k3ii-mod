/*
 * eye_track.c — fd3 (2): Augenpaar von Frame zu Frame verfolgen (notes/fd3_eye_locate_track.md).
 *
 * Je Frame und Auge:
 *  1. Vorhersage (konstante Geschwindigkeit, gedaempft).
 *  2. Messung (meas=0, Standard): ZNCC-Suche eines u-normierten Augenausschnitts (12x8 Stichproben im
 *     Rahmen des Augenpaars -> Neigung und Massstab werden mitgefuehrt) gegen die Referenz vom Einstieg,
 *     grob (+-srad Schritte zu sstep*|u|, jede 2. Stichprobe), dann 2x fein (+-1 zu sstep/2, sstep/4).
 *     meas=1: gelernte Kaskadenstufen [st0, st1) aus eye_locate.c ab Vorhersage (Vergleichsvariante).
 *  3. Auge ok, wenn ZNCC >= ncc_ok und die Paargeometrie (Abstand) plausibel bleibt. Referenz wird nur bei
 *     sehr hoher ZNCC langsam nachgefuehrt (1/2^upd_shift).
 *  4. Nicht ok (Blinzeln, Verdeckung): Position mit der Bewegung des anderen Auges bzw. der Vorhersage halten.
 *     Beide > hold Frames nicht ok oder Paar entartet -> ET_LOST; Wiedereinstieg ueber eye_locate()
 *     (Box aus eye_track_box() oder neue Bibliotheksbox). Drift: der Aufrufer kann jederzeit mit einem
 *     bestaetigten eye_locate-Paar eye_track_init() erneut aufrufen (Re-Anker).
 * Zustand: et_state (Aufrufer, ET_STATE_BYTES). Kein Arbeitspuffer; Stack ~0,3 KiB. Keine Globals.
 */
#include "fd3_common.h"

#define ET_TW 12
#define ET_TH 8
#define ET_TN (ET_TW * ET_TH)
#define ET_STATE_BYTES 256

typedef struct {
    int32_t magic;
    int32_t e[4];          /* Augen Q8-Pixel (x0,y0,x1,y1), e0 links im Bild */
    int32_t v[4];          /* Geschwindigkeit Q8/Frame */
    int32_t miss[2];       /* Frames ohne Bestaetigung je Auge */
    int32_t frames;        /* Frames seit Einstieg */
    int32_t ncc[2];        /* letzte ZNCC je Auge (Q8, -256..256) */
    uint8_t tpl[2][ET_TN]; /* Referenzausschnitte */
} et_state;

typedef struct {
    int32_t meas;          /* 0 = ZNCC-Suche, 1 = gelernte Kaskade                    0 */
    int32_t st0, st1;      /* Kaskadenstufen (meas=1)                                 EM_NPSTAGE-1, EM_NSTAGE */
    int32_t valpha_q8;     /* Geschwindigkeit: v += alpha*(Messung - v) (Q8)          128 */
    int32_t ncc_ok;        /* ZNCC-Schwelle Auge ok (Q8)                             215 */
    int32_t ncc_upd;       /* ZNCC-Schwelle Referenz nachfuehren (Q8)                235 */
    int32_t upd_shift;     /* Referenz-Nachfuehrung 1/2^n                             4 */
    int32_t hold;          /* Frames ohne Bestaetigung bis Verlust (beide Augen)      12 */
    int32_t dmax_q8;       /* max. relative Aenderung Augenabstand je Frame (Q8)      40 */
    int32_t tw_q8, th_q8;  /* Ausschnitt-Halbbreite/-hoehe in |u| (Q8)              128, 80 */
    int32_t srad;          /* Suchradius grob in Schritten                            3 */
    int32_t sstep_q8;      /* Schrittweite grob in |u| (Q8), fein = /3               30 */
    int32_t tap;           /* wie el_params.tap                                      0 */
} et_params;

#define ET_DEFAULTS { 0, EM_NPSTAGE - 1, EM_NSTAGE, 128, 215, 235, 4, 12, 40, 128, 80, 3, 30, 0 }
#define ET_MAGIC 0x45545231

enum { ET_LOST = 0, ET_OK = 1, ET_PARTIAL = 2, ET_HOLD = 3 };

/* u-normierter Ausschnitt um (cx,cy) (Q8), Rahmen u = (ux,uy) (Q8), gespiegelt fuer k=0 wie das Modell */
static void et_patch(const em_img *m, int32_t cx, int32_t cy, int32_t ux, int32_t uy, int32_t k,
                     const et_params *p, uint8_t *dst)
{
    int32_t sx = k ? 1 : -1;
    /* Stichprobe (i,j) bei (tw*(2i+1-TW)/TW, th*(2j+1-TH)/TH) |u| in Q8; 1/12 ~ 21/256, 1/8 = 32/256 */
    int32_t ax = (sx * p->tw_q8 * 2 * 21) >> 8, ay = (p->th_q8 * 2 * 32) >> 8;     /* Schritt Q8 |u| */
    int32_t sxx = (ax * ux) >> 8, sxy = (ax * uy) >> 8, syx = -((ay * uy) >> 8), syy = (ay * ux) >> 8;
    int32_t ox0 = (sx * p->tw_q8 * (1 - ET_TW) * 21) >> 8, oy0 = (p->th_q8 * (1 - ET_TH) * 32) >> 8;
    int32_t rx = cx + ((ox0 * ux - oy0 * uy) >> 8), ry = cy + ((ox0 * uy + oy0 * ux) >> 8);
    for (int32_t j = 0; j < ET_TH; j++) {
        int32_t px = rx, py = ry;
        for (int32_t i = 0; i < ET_TW; i++) {
            int32_t v = em_pix(m, px, py);
            dst[j * ET_TW + i] = (uint8_t)(m->tap ? v >> 2 : v);
            px += sxx; py += sxy;
        }
        rx += syx; ry += syy;
    }
}

/* ZNCC zweier Ausschnitte, Q8 (-256..256), ohne Wurzel (Binaersuche ueber r^2 * saa*sbb <= sab^2) */
static int32_t et_zncc(const uint8_t *a, const uint8_t *b)
{
    int32_t sa = 0, sb = 0;
    for (int32_t i = 0; i < ET_TN; i++) { sa += a[i]; sb += b[i]; }
    int64_t saa = 0, sbb = 0, sab = 0;
    for (int32_t i = 0; i < ET_TN; i++) {
        int32_t x = a[i] * ET_TN - sa, y = b[i] * ET_TN - sb;   /* * TN statt Mittelwert-Division */
        saa += (int64_t)x * x; sbb += (int64_t)y * y; sab += (int64_t)x * y;
    }
    if (saa == 0 || sbb == 0) return 0;
    int32_t sg = sab < 0 ? -1 : 1;
    if (sab < 0) sab = -sab;
    while (saa > (1 << 30) || sbb > (1 << 30) || sab > (1 << 30)) { saa >>= 2; sbb >>= 2; sab >>= 2; }
    uint64_t prod = ((uint64_t)saa * (uint64_t)sbb) >> 16, num = (uint64_t)sab * (uint64_t)sab;
    int32_t lo = 0, hi = 256;
    while (lo < hi) {
        int32_t mid = (lo + hi + 1) >> 1;
        if ((uint64_t)(mid * mid) * prod <= num) lo = mid; else hi = mid - 1;
    }
    return sg * lo;
}

/* r aus Summen: ncc = sab / sqrt(saa*sbb), Q8, Binaersuche ueber r^2 * saa*sbb <= sab^2 (ohne Wurzel/Division) */
static int32_t et_ncc_q8(int64_t sab, int64_t saa, int64_t sbb)
{
    if (saa <= 0 || sbb <= 0) return 0;
    int32_t sg = sab < 0 ? -1 : 1;
    if (sab < 0) sab = -sab;
    while (saa > (1 << 30) || sbb > (1 << 30) || sab > (1 << 30)) { saa >>= 2; sbb >>= 2; sab >>= 2; }
    uint64_t prod = ((uint64_t)saa * (uint64_t)sbb) >> 16, num = (uint64_t)sab * (uint64_t)sab;
    int32_t lo = 0, hi = 256;
    while (lo < hi) {
        int32_t mid = (lo + hi + 1) >> 1;
        if ((uint64_t)(mid * mid) * prod <= num) lo = mid; else hi = mid - 1;
    }
    return sg * lo;
}

/*
 * ZNCC des Ausschnitts bei (cx,cy) gegen tpl, ohne den Ausschnitt zu speichern. sub = 1: alle 96 Stichproben,
 * sub = 2: jede zweite Spalte/Zeile (24). ta/taa = Summe/Quadratsumme der benutzten Vorlagen-Stichproben.
 * Liegt der Ausschnitt ganz im Bild, wird ohne Randklemmung gelesen.
 */
static int32_t et_corr(const em_img *m, int32_t cx, int32_t cy, int32_t ux, int32_t uy, int32_t k,
                       const et_params *p, const uint8_t *tpl, int32_t sub, int32_t ta, int32_t taa)
{
    int32_t sx = k ? 1 : -1;
    int32_t ax = (sx * p->tw_q8 * 2 * 21) >> 8, ay = (p->th_q8 * 2 * 32) >> 8;
    int32_t sxx = (ax * ux) >> 8, sxy = (ax * uy) >> 8, syx = -((ay * uy) >> 8), syy = (ay * ux) >> 8;
    int32_t ox0 = (sx * p->tw_q8 * (1 - ET_TW) * 21) >> 8, oy0 = (p->th_q8 * (1 - ET_TH) * 32) >> 8;
    int32_t rx = cx + ((ox0 * ux - oy0 * uy) >> 8), ry = cy + ((ox0 * uy + oy0 * ux) >> 8);
    /* Eckpunkte pruefen (Ausschnitt ist ein Parallelogramm) */
    int32_t ex = rx + (ET_TW - 1) * sxx, ey = ry + (ET_TW - 1) * sxy, fx = rx + (ET_TH - 1) * syx, fy = ry + (ET_TH - 1) * syy;
    int32_t gx = ex + (ET_TH - 1) * syx, gy = ey + (ET_TH - 1) * syy;
    int32_t xmn = rx, xmx = rx, ymn = ry, ymx = ry;
#define ET_MM(a, b) { if (a < xmn) xmn = a; if (a > xmx) xmx = a; if (b < ymn) ymn = b; if (b > ymx) ymx = b; }
    ET_MM(ex, ey) ET_MM(fx, fy) ET_MM(gx, gy)
#undef ET_MM
    int32_t inside = !m->tap && xmn >= 0 && ymn >= 0 && (xmx >> 8) <= m->W - 2 && (ymx >> 8) <= m->H - 2;
    int32_t sb = 0, sbb = 0, sab = 0;
    int32_t sh = sub == 2 ? 1 : 0, nj = ET_TH >> sh, ni = ET_TW >> sh, n = nj * ni;   /* kein '/' */
    int32_t ts = 1 << sh;
    sxx <<= sh; sxy <<= sh; syx <<= sh; syy <<= sh;
    if (inside) {                           /* schneller Pfad: keine Klemmung, kein tap */
        const uint8_t *img = m->img;
        int32_t stride = m->stride;
        for (int32_t jj = 0; jj < nj; jj++) {
            const uint8_t *t = tpl + (jj << sh) * ET_TW;
            int32_t px = rx, py = ry;
            for (int32_t ii = 0; ii < ni; ii++) {
                int32_t v = img[(py >> 8) * stride + (px >> 8)];
                int32_t w = *t;
                sb += v; sbb += v * v; sab += v * w;
                t += ts; px += sxx; py += sxy;
            }
            rx += syx; ry += syy;
        }
    } else {
        for (int32_t jj = 0; jj < nj; jj++) {
            const uint8_t *t = tpl + (jj << sh) * ET_TW;
            int32_t px = rx, py = ry;
            for (int32_t ii = 0; ii < ni; ii++) {
                int32_t v = em_pix(m, px, py);
                if (m->tap) v >>= 2;
                sb += v; sbb += v * v; sab += v * *t;
                t += ts; px += sxx; py += sxy;
            }
            rx += syx; ry += syy;
        }
    }
    return et_ncc_q8((int64_t)n * sab - (int64_t)ta * sb, (int64_t)n * taa - (int64_t)ta * ta,
                     (int64_t)n * sbb - (int64_t)sb * sb);
}

/* ZNCC-Suche um (*px,*py) (Q8): grob (+-srad, Schritt sstep, jede 2. Stichprobe),
 * dann zweimal +-1 mit halbierter Schrittweite (alle Stichproben) -> deckt +-0,75 Grobschritt lueckenlos ab.
 * Rueckgabe beste ZNCC (alle Stichproben), Position in *px,*py. */
static int32_t et_search(const em_img *m, int32_t *px, int32_t *py, int32_t ux, int32_t uy, int32_t k,
                         const uint8_t *tpl, const et_params *p)
{
    int32_t ta1 = 0, taa1 = 0, ta2 = 0, taa2 = 0;
    for (int32_t j = 0; j < ET_TH; j++)
        for (int32_t i = 0; i < ET_TW; i++) {
            int32_t v = tpl[j * ET_TW + i];
            ta1 += v; taa1 += v * v;
            if (!((i | j) & 1)) { ta2 += v; taa2 += v * v; }
        }
    int32_t bc = -1000, bx = *px, by = *py, step = p->sstep_q8, S = p->srad;
    for (int32_t lev = 0; lev < 3; lev++) {
        int32_t cx = bx, cy = by, sub = lev ? 1 : 2;
        int32_t dxx = (step * ux) >> 8, dxy = (step * uy) >> 8;      /* Schritt entlang u bzw. senkrecht */
        if (lev == 1) bc = et_corr(m, cx, cy, ux, uy, k, p, tpl, 1, ta1, taa1);   /* Mitte mit allen Stichproben */
        for (int32_t dy = -S; dy <= S; dy++)
            for (int32_t dx = -S; dx <= S; dx++) {
                if (lev && !(dx | dy)) continue;
                int32_t qx = cx + dx * dxx - dy * dxy, qy = cy + dx * dxy + dy * dxx;
                int32_t c = et_corr(m, qx, qy, ux, uy, k, p, tpl, sub, sub == 1 ? ta1 : ta2, sub == 1 ? taa1 : taa2);
                if (c > bc) { bc = c; bx = qx; by = qy; }
            }
        step >>= 1;                                                  /* 1/2, 1/4 */
        S = 1;
    }
    *px = bx; *py = by;
    return bc;
}

/* Einstieg: Zustand aus einem gefundenen Paar (Q4-Koordinaten wie fd3_eye) */
void eye_track_init(et_state *s, const uint8_t *img, int stride, int W, int H, const fd3_eye *eyes,
                    const et_params *p)
{
    et_params defp = ET_DEFAULTS;
    if (!p) p = &defp;
    em_img m = { img, stride, W, H, 0 };
    s->magic = ET_MAGIC;
    for (int32_t k = 0; k < 2; k++) {
        s->e[2 * k] = eyes[k].x_q4 << 4; s->e[2 * k + 1] = eyes[k].y_q4 << 4;
        s->v[2 * k] = s->v[2 * k + 1] = 0; s->miss[k] = 0; s->ncc[k] = 256;
    }
    int32_t ux = (s->e[2] - s->e[0]) >> 1, uy = (s->e[3] - s->e[1]) >> 1;
    if (p->tap && (ux >> 7) >= p->tap) m.tap = 1;
    s->frames = 0;
    for (int32_t k = 0; k < 2; k++) et_patch(&m, s->e[2 * k], s->e[2 * k + 1], ux, uy, k, p, s->tpl[k]);
}

/* Gesichtsbox fuer den Wiedereinstieg ueber eye_locate (Box-Konvention des Modells) */
void eye_track_box(const et_state *s, fd3_box *b)
{
    int32_t dx = s->e[2] - s->e[0], dy = s->e[3] - s->e[1];
    int32_t d = (int32_t)isqrt32((uint32_t)(((int64_t)dx * dx + (int64_t)dy * dy) >> 16));   /* px */
    int32_t w = (int32_t)udiv32((uint32_t)(d * 128), (uint32_t)EM_UQ_Q8);                   /* d/(2*UQ) */
    int32_t mx = (s->e[0] + s->e[2]) >> 9, my = (s->e[1] + s->e[3]) >> 9;
    b->w = b->h = w;
    b->x = mx - (w >> 1);
    b->y = my - ((w * EM_EY_Q8) >> 8);
}

/*
 * Ein Frame. out[2]: aktuelle Augen (Q4), conf = ZNCC (0..255; 0 = nicht bestaetigt, Position gehalten).
 * Rueckgabe ET_OK (beide bestaetigt), ET_PARTIAL (eines), ET_HOLD (keins, noch gehalten), ET_LOST.
 */
int eye_track_step(et_state *s, const uint8_t *img, int stride, int W, int H, fd3_eye *out, const et_params *p)
{
    et_params defp = ET_DEFAULTS;
    if (!p) p = &defp;
    out[0].conf = out[1].conf = 0;
    if (s->magic != ET_MAGIC) return ET_LOST;
    em_img m = { img, stride, W, H, 0 };
    int32_t pr[4], me[4], ok[2];
    for (int32_t j = 0; j < 4; j++) me[j] = pr[j] = s->e[j] + s->v[j];
    int32_t ux = (pr[2] - pr[0]) >> 1, uy = (pr[3] - pr[1]) >> 1;
    if (ux <= 0) { s->magic = 0; return ET_LOST; }
    if (p->tap && (ux >> 7) >= p->tap) m.tap = 1;
    uint8_t pt[ET_TN];
    int32_t c[2];
    if (p->meas == 1) {
        em_run(&m, me, p->st0, p->st1, 3);
        if (me[0] >= me[2]) { s->magic = 0; return ET_LOST; }
        ux = (me[2] - me[0]) >> 1; uy = (me[3] - me[1]) >> 1;
    }
    for (int32_t k = 0; k < 2; k++) {
        if (p->meas == 1) {
            et_patch(&m, me[2 * k], me[2 * k + 1], ux, uy, k, p, pt);
            c[k] = et_zncc(pt, s->tpl[k]);
        } else {
            c[k] = et_search(&m, &me[2 * k], &me[2 * k + 1], ux, uy, k, s->tpl[k], p);
        }
        s->ncc[k] = c[k];
        if (c[k] >= p->ncc_upd) {             /* Referenz langsam nachfuehren (nur sehr sichere Treffer) */
            if (p->meas != 1) et_patch(&m, me[2 * k], me[2 * k + 1], ux, uy, k, p, pt);
            for (int32_t i = 0; i < ET_TN; i++)
                s->tpl[k][i] = (uint8_t)(s->tpl[k][i] + ((pt[i] - s->tpl[k][i]) >> p->upd_shift));
        }
    }
    /* Paargeometrie: Abstandsaenderung gegen Vorframe (L1-Naeherung) */
    int32_t dpx = me[2] - me[0], dpy = me[3] - me[1], dsx = s->e[2] - s->e[0], dsy = s->e[3] - s->e[1];
    int32_t lp = (dpx < 0 ? -dpx : dpx) + (dpy < 0 ? -dpy : dpy), ls = (dsx < 0 ? -dsx : dsx) + (dsy < 0 ? -dsy : dsy);
    int32_t dl = lp - ls; if (dl < 0) dl = -dl;
    int32_t geo_ok = dpx > 0 && (int64_t)dl * 256 <= (int64_t)ls * p->dmax_q8;
    ok[0] = c[0] >= p->ncc_ok; ok[1] = c[1] >= p->ncc_ok;
    if (ok[0] && ok[1] && !geo_ok) { if (c[0] >= c[1]) ok[1] = 0; else ok[0] = 0; }   /* schwaecheres verwerfen */
    for (int32_t k = 0; k < 2; k++) {
        int32_t o = ok[k] ? k : (ok[k ^ 1] ? k ^ 1 : -1);    /* Bewegungsquelle */
        int32_t nx, ny;
        if (ok[k]) { nx = me[2 * k]; ny = me[2 * k + 1]; s->miss[k] = 0; }
        else if (o >= 0) { nx = s->e[2 * k] + (me[2 * o] - s->e[2 * o]); ny = s->e[2 * k + 1] + (me[2 * o + 1] - s->e[2 * o + 1]); s->miss[k]++; }
        else { nx = pr[2 * k]; ny = pr[2 * k + 1]; s->miss[k]++; }
        int32_t vx = nx - s->e[2 * k], vy = ny - s->e[2 * k + 1];
        s->v[2 * k] += ((vx - s->v[2 * k]) * p->valpha_q8) >> 8;
        s->v[2 * k + 1] += ((vy - s->v[2 * k + 1]) * p->valpha_q8) >> 8;
        s->e[2 * k] = nx; s->e[2 * k + 1] = ny;
    }
    if (!ok[0] && !ok[1]) {                 /* nichts bestaetigt: Geschwindigkeit beider Augen angleichen */
        s->v[0] = s->v[2] = (s->v[0] + s->v[2]) >> 1; s->v[1] = s->v[3] = (s->v[1] + s->v[3]) >> 1;
    }
    s->frames++;
    dpx = s->e[2] - s->e[0]; dpy = s->e[3] - s->e[1];
    int32_t iod4 = (int32_t)isqrt32((uint32_t)(((int64_t)dpx * dpx + (int64_t)dpy * dpy) >> 8));    /* Q4 */
    for (int32_t k = 0; k < 2; k++) {
        out[k].x_q4 = s->e[2 * k] >> 4; out[k].y_q4 = s->e[2 * k + 1] >> 4;
        out[k].r_q4 = (iod4 * 24) >> 8;    /* 0,093 * IOD */
        out[k].conf = ok[k] ? (c[k] > 255 ? 255 : c[k]) : 0;
    }
    if (dpx <= 0 || (s->miss[0] > p->hold && s->miss[1] > p->hold)) { s->magic = 0; return ET_LOST; }
    return ok[0] && ok[1] ? ET_OK : (ok[0] || ok[1] ? ET_PARTIAL : ET_HOLD);
}
