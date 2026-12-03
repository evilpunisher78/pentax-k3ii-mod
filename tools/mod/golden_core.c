/*
 * golden_core.c - siehe golden_core.h. Sonne nach der Low-Precision-Formel des Astronomical Almanac (~0.01 Grad),
 * Hoehe als Skalarprodukt Sonnenvektor (aequatorial) . Zenitvektor (lokale Sternzeit), daher kein atan2/asin.
 * Winkel als 32-bit-Binaerwinkel (Ueberlauf = mod 360), sin/cos aus der Viertelwellen-Tabelle mit Interpolation.
 * Kein .data/.bss (nur const), keine Division ausser gc_udiv (Schieben/Subtrahieren), kein VFP.
 */
#include "golden_core.h"
#include "golden_tab.h"

uint32_t gc_udiv(uint32_t n, uint32_t d)
{
    uint32_t q = 0, r = 0;
    if (!d)
        return 0;
    for (int i = 31; i >= 0; i--) {
        r = (r << 1) | ((n >> i) & 1u);
        if (r >= d) {
            r -= d;
            q |= 1u << i;
        }
    }
    return q;
}

static uint32_t umod(uint32_t n, uint32_t d)
{
    return n - gc_udiv(n, d) * d;
}

/* ---------------------------------------------------------------- Winkel */
static int32_t isin(uint32_t a)                 /* Q30 */
{
    uint32_t quad = a >> 30, w = (a >> 6) & 0xFFFFFFu;         /* 24 bit innerhalb des Quadranten */
    if (quad & 1u)
        w = 0x1000000u - w;
    uint32_t i = w >> 16, f = w & 0xFFFFu;                     /* 256 Stuetzstellen, 16 bit Bruch */
    int32_t v;
    if (i >= GT_SIN_N)
        v = gt_sin[GT_SIN_N];
    else
        v = gt_sin[i] + (int32_t)(((int64_t)(gt_sin[i + 1] - gt_sin[i]) * f) >> 16);
    return quad & 2u ? -v : v;
}

static int32_t icos(uint32_t a)
{
    return isin(a + 0x40000000u);
}

static int32_t mulq(int32_t a, int32_t b)
{
    return (int32_t)(((int64_t)a * b) >> 30);
}

static uint32_t ang(uint32_t w0, uint32_t ri, uint32_t rf, uint32_t t)
{
    return w0 + ri * t + (uint32_t)(((uint64_t)rf * t) >> 32);
}

static uint32_t bam6(int32_t deg6)
{
    return (uint32_t)(((int64_t)deg6 * GT_DEG6) >> 24);
}

/* ---------------------------------------------------------------- GPS */
int32_t gc_deg6_from_gps(uint32_t mag, int neg)
{
    uint32_t d = gc_udiv(mag, 1000000u), m4 = mag - d * 1000000u;          /* Minuten * 1e4 */
    uint32_t v = d * 1000000u + gc_udiv(m4 * 10u, 6u);                     /* Minuten*1e4 * 100/60 */
    return neg ? -(int32_t)v : (int32_t)v;
}

static uint32_t days_from_civil(uint32_t y, uint32_t m, uint32_t d)   /* Tage seit 2000-01-01 */
{
    if (m <= 2)
        y--;
    uint32_t era = gc_udiv(y, 400u), yoe = y - era * 400u;
    uint32_t mp = m > 2 ? m - 3 : m + 9;
    uint32_t doy = gc_udiv(153u * mp + 2u, 5u) + d - 1u;
    uint32_t doe = yoe * 365u + (yoe >> 2) - gc_udiv(yoe, 100u) + doy;
    return era * 146097u + doe - 730425u;                                  /* 730425 = Tage 0000-03-01 .. 2000-01-01 */
}

uint32_t gc_utc_from_gps(uint32_t hhmmssmmm, uint32_t ddmmyyyy)
{
    uint32_t s = gc_udiv(hhmmssmmm, 1000u);
    uint32_t hh = gc_udiv(s, 10000u), mm = umod(gc_udiv(s, 100u), 100u), ss = umod(s, 100u);
    uint32_t dd = gc_udiv(ddmmyyyy, 1000000u), mo = umod(gc_udiv(ddmmyyyy, 10000u), 100u), y = umod(ddmmyyyy, 10000u);
    if (y < 2000u || y > 2135u || mo < 1u || mo > 12u || dd < 1u || dd > 31u || hh > 23u || mm > 59u || ss > 60u)
        return GC_NONE;
    return days_from_civil(y, mo, dd) * 86400u + hh * 3600u + mm * 60u + ss;
}

/* ---------------------------------------------------------------- Sonne */
int32_t gc_sinh(int32_t lat6, int32_t lon6, uint32_t t)
{
    uint32_t g = ang(GT_G_W0, GT_G_RI, GT_G_RF, t);
    uint32_t q = ang(GT_Q_W0, GT_Q_RI, GT_Q_RF, t);
    uint32_t L = q + (uint32_t)(((int64_t)isin(g) * (int32_t)GT_C1) >> 30) + (uint32_t)(((int64_t)isin(2u * g) * (int32_t)GT_C2) >> 30);
    int32_t sL = isin(L), cL = icos(L);
    int32_t x = cL, y = mulq(GT_COS_EPS, sL), z = mulq(GT_SIN_EPS, sL);
    uint32_t th = ang(GT_GMST_W0, GT_GMST_RI, GT_GMST_RF, t) + bam6(lon6);
    uint32_t ph = bam6(lat6);
    int32_t cp = icos(ph), sp = isin(ph);
    return mulq(mulq(cp, icos(th)), x) + mulq(mulq(cp, isin(th)), y) + mulq(sp, z);
}

int gc_phase(int32_t s)
{
    if (s > GT_S_DAY)
        return GC_DAY;
    if (s >= GT_S_GOLD)
        return GC_GOLD;
    if (s >= GT_S_BLUE)
        return GC_BLUE;
    return GC_NIGHT;
}

uint32_t gc_next_change(int32_t lat6, int32_t lon6, uint32_t t, int *next)
{
    int p0 = gc_phase(gc_sinh(lat6, lon6, t));
    uint32_t lo = 0, hi = 0;
    for (uint32_t s = 120u; s <= 86400u; s += 120u) {
        if (gc_phase(gc_sinh(lat6, lon6, t + s)) != p0) {
            hi = s;
            lo = s - 120u;
            break;
        }
    }
    if (!hi)
        return GC_NONE;
    while (hi - lo > 1u) {                              /* erste Sekunde mit anderer Phase */
        uint32_t m = (lo + hi) >> 1;
        if (gc_phase(gc_sinh(lat6, lon6, t + m)) != p0)
            hi = m;
        else
            lo = m;
    }
    if (next)
        *next = gc_phase(gc_sinh(lat6, lon6, t + hi));
    return hi;
}

/* ---------------------------------------------------------------- Text */
/* Deckend = Alpha GC_OPAQUE. Body 2.92.3 (Video 240 fps): Pixel mit Alpha 0xFF blinken auf Ebene 1 im
 * 0,5-s-Takt (Anzeige-Register 0x404 = 0x001EFFFF: 0x1E = 30 Bilder), halbtransparente (Kasten 0x8C, Kantenglaettung)
 * nicht; die Augenrahmen nutzen darum schon 0xFE (C_FACE). Ab GOLD3 (-DGC_AFE) deckend = 0xFE, ohne Flag wie 2.89/2.90. */
#ifdef GC_AFE
#define GC_OPAQUE 0xFE000000u
#else
#define GC_OPAQUE 0xFF000000u
#endif
#define COL_GOLD  (GC_OPAQUE | 0x28BAFFu)   /* R 255 G 186 B 40, Bytes R,G,B,A */
#define COL_BLUE  (GC_OPAQUE | 0xFFA05Au)   /* R 90 G 160 B 255 */
#define COL_WHITE (GC_OPAQUE | 0xFFFFFFu)
#define COL_BOX   0x8C000000u               /* schwarz, Alpha 140 (am Body halbtransparent, blinkt nicht) */
#define COL_DAY   (GC_OPAQUE | 0x969696u)
#define COL_NITE  (GC_OPAQUE | 0x8C4C4Cu)   /* R 76 G 76 B 140 */
#define COL_EDGE  (GC_OPAQUE | 0x000000u)

static char *put(char *p, char *e, const char *s)
{
    while (*s && p < e)
        *p++ = *s++;
    return p;
}

static char *put_u(char *p, char *e, uint32_t v, int min2)
{
    char tmp[10];
    int n = 0;
    do {
        uint32_t q = gc_udiv(v, 10u);
        tmp[n++] = (char)('0' + (v - q * 10u));
        v = q;
    } while (v && n < 10);
    if (min2 && n < 2)
        tmp[n++] = '0';
    while (n && p < e)
        *p++ = tmp[--n];
    return p;
}

uint32_t gc_text(char *out, uint32_t n, int32_t lat6, int32_t lon6, uint32_t t)
{
    char *p = out, *e = out + (n ? n - 1u : 0u);
    int nx = 0, ph = gc_phase(gc_sinh(lat6, lon6, t));
    uint32_t dt = gc_next_change(lat6, lon6, t, &nx), col = COL_WHITE;
    int in = ph == GC_GOLD || ph == GC_BLUE;
    if (n)
        out[0] = 0;
    /* sichtbar nur in Gold/Blau und hoechstens GC_LEAD s vor ihrem Beginn */
    if (!in && (dt == GC_NONE || dt > GC_LEAD || (nx != GC_GOLD && nx != GC_BLUE)))
        return 0;
    if (in) {
        /* in der Phase: Restzeit ("Gold 43 min"); Polartag/-nacht ohne Wechsel: nur der Name */
        p = put(p, e, ph == GC_GOLD ? "Gold" : "Blue");
        col = ph == GC_GOLD ? COL_GOLD : COL_BLUE;
        if (dt == GC_NONE) {
            *p = 0;
            return col;
        }
        p = put(p, e, " ");
    } else {
        /* davor: Zeit bis zum Beginn ("Gold in 49 min", morgens "Blue in 12 min") */
        p = put(p, e, nx == GC_GOLD ? "Gold in " : "Blue in ");
    }
    p = put_u(p, e, gc_udiv(dt + 59u, 60u), 0);
    p = put(p, e, " min");
    *p = 0;
    return col;
}

/* ---------------------------------------------------------------- Zeichnen */
static uint32_t blend(uint32_t bg, uint32_t fg, uint32_t a)   /* a 0..15, Bytes R,G,B,A */
{
    uint32_t r = 0;
    for (int s = 0; s < 32; s += 8) {
        uint32_t b = (bg >> s) & 0xFFu, f = (fg >> s) & 0xFFu;
        uint32_t v = s == 24 ? (b > (f * a + 7u) / 15u ? b : (f * a + 7u) / 15u)
                             : gc_udiv(b * (15u - a) + f * a + 7u, 15u);
        r |= v << s;
    }
    return r;
}

static void fill(const gc_canvas *c, int32_t x0, int32_t y0, int32_t x1, int32_t y1, uint32_t col)
{
    for (int32_t y = y0; y < y1; y++)
        for (int32_t x = x0; x < x1; x++)
            c->buf[(uint32_t)y * c->stride + (uint32_t)x] = col;
}

static int glyph(char ch)
{
    for (int i = 0; gt_chars[i]; i++)
        if (gt_chars[i] == ch)
            return i;
    return 0;
}

static int32_t text_w(const char *s)
{
    int32_t w = 0;
    while (*s)
        w += gt_w[glyph(*s++)];
    return w;
}

static void draw_text(const gc_canvas *c, int32_t x, int32_t y, const char *s, uint32_t col)
{
    for (; *s; s++) {
        int g = glyph(*s);
        uint32_t w = gt_w[g], o = gt_off[g];
        for (uint32_t gy = 0; gy < GT_FONT_H; gy++)
            for (uint32_t gx = 0; gx < w; gx++) {
                uint32_t k = gy * w + gx, a = (gt_px[o + (k >> 1)] >> ((k & 1u) << 2)) & 0xFu;
                int32_t px = x + (int32_t)gx, py = y + (int32_t)gy;
                if (!a || px < c->x0 || px >= c->x0 + c->w || py < c->y0 || py >= c->y0 + c->h)
                    continue;
                uint32_t *d = &c->buf[(uint32_t)py * c->stride + (uint32_t)px];
                *d = blend(*d, col, a);
            }
        x += (int32_t)w;
    }
}

static uint32_t phase_col(int ph)
{
    return ph == GC_GOLD ? COL_GOLD : ph == GC_BLUE ? COL_BLUE : ph == GC_DAY ? COL_DAY : COL_NITE;
}

int gc_draw(const gc_canvas *c, int32_t lat6, int32_t lon6, uint32_t t)
{
    char txt[24];
    uint32_t col = gc_text(txt, sizeof txt, lat6, lon6, t);
    if (!col)
        return 0;                                   /* ausgeblendet: Aufrufer laesst den Bereich leer */
    fill(c, c->x0, c->y0, c->x0 + c->w, c->y0 + c->h, COL_BOX);
    int32_t tw = text_w(txt);
    draw_text(c, c->x0 + ((c->w - tw) >> 1), c->y0 + 1, txt, col);
    /* Leiste: -45 .. +65 min um jetzt, eine Phase je Spalte */
    int32_t bx0 = c->x0 + 8, bx1 = c->x0 + c->w - 8, by0 = c->y0 + c->h - 15, by1 = by0 + 8;
    int32_t n = bx1 - bx0;
    if (n <= 0)
        return 1;
    uint32_t step = gc_udiv(6600u, (uint32_t)n), tnow = 0;
    for (int32_t i = 0; i < n; i++) {
        uint32_t tc = t - 2700u + (uint32_t)i * step;
        int32_t s = gc_sinh(lat6, lon6, tc);
        fill(c, bx0 + i, by0, bx0 + i + 1, by1, phase_col(gc_phase(s)));
        if (i && (gc_sinh(lat6, lon6, tc - step) >= GT_S_SET) != (s >= GT_S_SET))
            fill(c, bx0 + i, by0 - 1, bx0 + i + 1, by1 + 1, COL_WHITE);     /* Auf-/Untergang */
        if (tc <= t)
            tnow = (uint32_t)i;
    }
    int32_t xn = bx0 + (int32_t)tnow;
    fill(c, xn - 1, by0 - 2, xn + 1, by1 + 2, COL_WHITE);                    /* jetzt */
    fill(c, xn - 1, by1 + 2, xn + 1, by1 + 3, COL_EDGE);
    return 1;
}
