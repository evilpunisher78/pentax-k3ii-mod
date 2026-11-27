/*
 * eye_refine.c — Stufe eye2: Iris-/Pupillenmitte um die grobe AHFD-Augenbox (notes/eye2_algorithm.md).
 *
 * Freistehendes C99: keine libc, keine Globals (.data/.bss leer), keine Floats, kein '/' oder '%'
 * (Cortex-A9 hat kein Hardware-Divide; eigene udiv32-Schleife, <= ~12 Aufrufe je Aufruf).
 * Bitgleich zu tools/eye2/eye_ref.py (Python-Gegenprobe, test_eye_ref.py --c).
 *
 * Host:  gcc -O2 -std=c99 -shared -fPIC -o eye_refine.so eye_refine.c
 * ARM:   PYTHONPATH=build/pytools python3 -m ziglang cc -target arm-freestanding-eabi -mcpu=cortex_a9 -marm
 *        -O2 -ffreestanding -fno-builtin -nostdlib -c eye_refine.c
 *
 * Annahmen: int = 32 Bit, '>>' auf negativen int ist arithmetisch (gcc/clang: ja).
 */
#include <stdint.h>

typedef struct {
    int32_t gw, gh;         /* Raster in Zellen, work >= gw*gh Bytes                      (20, 14)  */
    int32_t cell_q8;        /* Zellkante = E*cell_q8/256                                     (28)     */
    int32_t cmax;           /* max. Zellkante, <= 32 (Ueberlaufgrenzen)                      (32)     */
    int32_t sub_shift;      /* Stichprobenschritt in der Zelle s = max(1, c >> sub_shift)    (2)      */
    int32_t in;             /* Innenblock (2*in+1)^2 Zellen                                  (1)      */
    int32_t fl;             /* Flankenbreite in Zellen                                       (2)      */
    int32_t cm;             /* 1: hellste Innenspalte einmischen                             (1)      */
    int32_t bl;             /* 1: Block unterhalb in min()                                   (1)      */
    int32_t prior;          /* Strafe je Halbzelle^2                                         (6)      */
    int32_t excl;           /* Eindeutigkeit: Ausschluss +-excl Zellen                       (2)      */
    int32_t fine_it;        /* Fein-Iterationen                                              (2)      */
    int32_t fine_hx, fine_hy; /* Fein-Fenster-Halbbreite in Viertelzellen                    (8, 6)   */
    int32_t fine_n;         /* Stichproben je Achse im Fein-Fenster                          (16)     */
    int32_t uniq_k;         /* Eindeutigkeitsfaktor                                          (4)      */
    int32_t conf_prior;     /* 1: Konfidenz aus Score inkl. Prior                            (1)      */
    int32_t conf_thr;       /* Rueckfallschwelle 0..255 (Hi-Res 20, FD-Bild 30)              (20)     */
    int32_t emin;           /* min. Boxkante in Pixeln, darunter Rueckfall                   (9)      */
} eye2_params;

#define EYE2_DEFAULTS { 20, 14, 28, 32, 2, 1, 2, 1, 1, 6, 2, 2, 8, 6, 16, 4, 1, 20, 9 }

enum { EYE2_OK = 0, EYE2_BOX = 1, EYE2_ROI = 2, EYE2_LOWCONF = 3, EYE2_PARAM = 4 };

static uint32_t udiv32(uint32_t n, uint32_t d)          /* d != 0, Rest verworfen */
{
    uint32_t q = 0, r = 0;
    for (int i = 31; i >= 0; i--) {
        r = (r << 1) | ((n >> i) & 1u);
        if (r >= d) { r -= d; q |= 1u << i; }
    }
    return q;
}

static int32_t sdiv32(int32_t n, int32_t d)             /* Rundung gegen 0, d > 0 */
{
    if (n >= 0)
        return (int32_t)udiv32((uint32_t)n, (uint32_t)d);
    return -(int32_t)udiv32((uint32_t)(-n), (uint32_t)d);
}

/* Innen-Summe *pi, effektive Innen-Summe *pie, min(Flanke links, rechts[, unten]) als Rueckgabe */
static int32_t block(const uint8_t *g, int32_t gw, int32_t gx, int32_t gy, const eye2_params *p,
                     int32_t *pi, int32_t *pie)
{
    int32_t in = p->in, fl = p->fl, k = 2 * in + 1;
    int32_t I = 0, cmx = 0, Fl = 0, Fr = 0, Fm;
    for (int32_t xx = gx - in; xx <= gx + in; xx++) {
        int32_t col = 0;
        for (int32_t yy = gy - in; yy <= gy + in; yy++)
            col += g[yy * gw + xx];
        I += col;
        if (col > cmx) cmx = col;
    }
    for (int32_t yy = gy - in; yy <= gy + in; yy++) {
        const uint8_t *b = g + yy * gw;
        for (int32_t xx = gx - in - fl; xx < gx - in; xx++) Fl += b[xx];
        for (int32_t xx = gx + in + 1; xx < gx + in + 1 + fl; xx++) Fr += b[xx];
    }
    Fm = Fl < Fr ? Fl : Fr;
    if (p->bl) {
        int32_t Fb = 0;
        for (int32_t yy = gy + in + 1; yy < gy + in + 1 + fl; yy++)
            for (int32_t xx = gx - in; xx <= gx + in; xx++) Fb += g[yy * gw + xx];
        if (Fb < Fm) Fm = Fb;
    }
    *pi = I;
    *pie = p->cm ? (I + k * cmx) >> 1 : I;
    return Fm;
}

/*
 * img/stride/W/H : 8-Bit-Luma, Pixel (x,y) = img[y*stride + x]
 * bx,by,bw,bh    : Augenbox in Pixeln dieses Bildes
 * p              : Parameter (NULL -> Defaults auf dem Stack)
 * out[0..3]      : x_q4, y_q4 (1/16 px, Pixelmitte = 16*i+8), conf (0..255), Status (EYE2_*)
 * work           : >= gw*gh Bytes (Default 280), z.B. auf dem Aufrufer-Stack
 * Rueckgabe      : 1 = verfeinert (conf >= conf_thr), 0 = Rueckfall (out = Boxmitte)
 * Stack eigener Frame: ~120 B + Parameterkopie 72 B (nur bei p == NULL).
 */
int eye_refine(const uint8_t *img, int stride, int W, int H, int bx, int by, int bw, int bh,
               int32_t *out, void *work, const eye2_params *p)
{
    eye2_params defp = EYE2_DEFAULTS;
    if (!p) p = &defp;
    uint8_t *grid = (uint8_t *)work;
    const int32_t GW = p->gw, GH = p->gh, IN = p->in, FL = p->fl;
    const int32_t k = 2 * IN + 1, nI = k * k, nF = k * FL;
    int32_t cx2 = 2 * bx + bw, cy2 = 2 * by + bh;

    out[0] = cx2 * 8; out[1] = cy2 * 8; out[2] = 0; out[3] = EYE2_PARAM;
    if (GW < 2 * (IN + FL) + 1 || GH < 2 * IN + 1 + (p->bl ? FL : 0) || p->cmax > 32 || p->cmax < 1
        || IN < 0 || FL < 1 || p->fine_n < 1 || p->conf_thr < 0)
        return 0;

    /* ---- A: Raster ---- */
    int32_t E = bw > bh ? bw : bh;
    out[3] = EYE2_BOX;
    if (E <= 0 || E < p->emin) return 0;
    int32_t c = (E * p->cell_q8 + 128) >> 8;
    if (c < 1) c = 1;
    if (c > p->cmax) c = p->cmax;
    int32_t s = c >> p->sub_shift;
    if (s < 1) s = 1;
    int32_t n = (int32_t)udiv32((uint32_t)c, (uint32_t)s);
    uint32_t recip = udiv32(65536u, (uint32_t)(n * n));
    if (cx2 < 0 || cy2 < 0 || cx2 > 2 * W || cy2 > 2 * H) return 0;
    int32_t RW = GW * c, RH = GH * c;
    out[3] = EYE2_ROI;
    if (RW > W || RH > H) return 0;
    int32_t x0 = (cx2 - RW) >> 1, y0 = (cy2 - RH) >> 1;
    if (x0 < 0) x0 = 0;
    if (x0 > W - RW) x0 = W - RW;
    if (y0 < 0) y0 = 0;
    if (y0 > H - RH) y0 = H - RH;
    for (int32_t gy = 0; gy < GH; gy++) {
        int32_t ry = y0 + gy * c;
        for (int32_t gx = 0; gx < GW; gx++) {
            const uint8_t *cell = img + ry * stride + x0 + gx * c;
            uint32_t acc = 0;                               /* <= 255*49 */
            for (int32_t ky = 0; ky < n; ky++) {
                const uint8_t *row = cell + ky * s * stride;
                for (int32_t kx = 0; kx < n; kx++) acc += row[kx * s];
            }
            grid[gy * GW + gx] = (uint8_t)((acc * recip) >> 16);
        }
    }
    int32_t uq = (int32_t)udiv32((uint32_t)(cx2 - 2 * x0 + (c >> 1)), (uint32_t)c);
    int32_t vq = (int32_t)udiv32((uint32_t)(cy2 - 2 * y0 + (c >> 1)), (uint32_t)c);

    /* ---- B: Kandidaten ---- */
    int32_t ylo = IN, yhi = GH - IN - (p->bl ? FL : 0);
    int32_t bsc = -(1 << 30), bgx = 0, bgy = 0, S1 = 0, I1 = 0, F1 = 0, P1 = 0;
    for (int32_t gy = ylo; gy < yhi; gy++)
        for (int32_t gx = IN + FL; gx < GW - IN - FL; gx++) {
            int32_t I, Ie, Fm = block(grid, GW, gx, gy, p, &I, &Ie);
            int32_t S = Fm * nI - Ie * nF;
            int32_t du = 2 * gx + 1 - uq, dv = 2 * gy + 1 - vq;
            int32_t sc = S - p->prior * (du * du + dv * dv);
            if (sc > bsc) { bsc = sc; bgx = gx; bgy = gy; S1 = S; I1 = I; F1 = Fm; P1 = sc; }
        }
    /* ---- C: Eindeutigkeit ---- */
    int32_t S2 = 0;
    for (int32_t gy = ylo; gy < yhi; gy++)
        for (int32_t gx = IN + FL; gx < GW - IN - FL; gx++) {
            int32_t ax = gx > bgx ? gx - bgx : bgx - gx, ay = gy > bgy ? gy - bgy : bgy - gy;
            if (ax <= p->excl && ay <= p->excl) continue;
            int32_t I, Ie, Fm = block(grid, GW, gx, gy, p, &I, &Ie);
            int32_t S = Fm * nI - Ie * nF;
            if (S > S2) S2 = S;
        }
    /* ---- E: Konfidenz ---- */
    int32_t conf = 0;
    if (S1 > 0) {
        int32_t Sp = p->conf_prior ? P1 : S1;
        int32_t web = Sp > 0 ? (int32_t)udiv32((uint32_t)(Sp * 256), (uint32_t)(F1 * nI + 1)) : 0;
        if (web > 256) web = 256;
        int32_t d = S2 > 0 ? S1 - S2 : S1;
        int32_t u = d > 0 ? (int32_t)udiv32((uint32_t)(d * 256 * p->uniq_k), (uint32_t)S1) : 0;
        if (u > 256) u = 256;
        conf = (web * u) >> 8;
        if (conf > 255) conf = 255;
    }
    out[2] = conf;
    out[3] = EYE2_LOWCONF;
    if (conf < p->conf_thr) return 0;

    /* ---- D: Fein (gewichteter Schwerpunkt der dunklen Pixel) ---- */
    int32_t T = (int32_t)udiv32((uint32_t)(I1 * nF + F1 * nI), (uint32_t)(2 * nI * nF));
    int32_t xq, yq;
    if (p->fine_it > 0) {
        int32_t fx = x0 + bgx * c + (c >> 1), fy = y0 + bgy * c + (c >> 1);
        int32_t hx = (p->fine_hx * c) >> 2, hy = (p->fine_hy * c) >> 2;
        xq = fx * 16 + 8; yq = fy * 16 + 8;
        if (hx < 1) hx = 1;
        if (hy < 1) hy = 1;
        int32_t sf = (int32_t)udiv32((uint32_t)(2 * hx), (uint32_t)p->fine_n);
        if (sf < 1) sf = 1;
        for (int32_t it = 0; it < p->fine_it; it++) {
            int32_t xa = fx - hx, xb = fx + hx, ya = fy - hy, yb = fy + hy;
            if (xa < 0) xa = 0;
            if (ya < 0) ya = 0;
            if (xb > W - 1) xb = W - 1;
            if (yb > H - 1) yb = H - 1;
            int32_t sw = 0, sx = 0, sy = 0;     /* |sx|,|sy| <= 255*64*65^2 < 2^27 */
            for (int32_t y = ya; y <= yb; y += sf) {
                const uint8_t *row = img + y * stride;
                int32_t dy = y - fy;
                for (int32_t x = xa; x <= xb; x += sf) {
                    int32_t v = row[x];
                    if (v < T) {
                        int32_t w = T - v;
                        sw += w; sx += w * (x - fx); sy += w * dy;
                    }
                }
            }
            if (sw == 0) break;
            xq = fx * 16 + 8 + sdiv32(sx * 16, sw);
            yq = fy * 16 + 8 + sdiv32(sy * 16, sw);
            fx = xq >> 4;
            fy = yq >> 4;
        }
    } else {
        xq = (x0 + bgx * c) * 16 + c * 8;
        yq = (y0 + bgy * c) * 16 + c * 8;
    }
    out[0] = xq; out[1] = yq; out[3] = EYE2_OK;
    return 1;
}
