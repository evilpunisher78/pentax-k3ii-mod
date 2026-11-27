/*
 * mod_lvdiag2.c — Blob MLVK (Stufe 2.24 "lvdiag2", notes/stage_lvdiag2.md). Nachfolger von MLVJ (2.22, verworfen).
 * Autor 2026-11-21: EIN Schalter DIAG (1..4 = an) sammelt ALLE Diagnosewerte in einen eigenen RAM-Puffer; kein Display-
 * Overlay (LV-Zeile wie 2.10, HLVF2 bleibt), keine Task, kein Schreiben waehrend LV. Geschrieben wird nur beim Oeffnen
 * von [Firmware Info] (Hook HFWI 0x0245F694, `bl 0x025d671c` = FWLS-Suche der Firmware mit Datei-API im selben Kontext):
 * neue Datei D:\MODLOG\DIAGnnnn.TXT (Existenzprobe open(1), nie ueberschreiben), danach Puffer leer. Nur SD2.
 *
 * Sprungtabelle @0x02B26000: +0 hper_stub (HPER3 0x023186C4), +4 heta_stub (HETA3), +8 hetb_stub (HETB3),
 *                            +0xC hfwi_stub (HFWI 0x0245F694).
 * Inhalt je HPER-Tick (GUI, ~11 Hz) bei DIAG an: Items, Ausloesezaehler (Zeile S je Ausloesung mit Vorher/Nachher),
 * Fokus-Kern (f0 1/4/5); je 10 Ticks vier kompakte Zeilen A/I/L/F. Puffer BUF_SIZE einmal per Malloc (Pool 4);
 * Periodik-Zeilen nur, solange mehr als BUF_RESERVE frei ist (S-Zeilen haben Vorrang), Verworfenes wird gezaehlt.
 * AE-Teil (HETA3/HETB3) wie 2.20/2.22: Schnappschuss + Mittel - DIAGEV, ohne Firmware-Aufrufe.
 * Freistehend: kein .data/.bss, Division nur udiv32/Konstanten.
 */
#include <stdint.h>
#include "mod_cfg2.h"

extern int32_t  mod_cfg_int(const char *key, int32_t def);              /* 0x02AF2408 MODC2 +8 */
extern uint32_t fw_malloc(uint32_t dummy, uint32_t size, uint32_t kind); /* 0x0270C56C */
extern uint32_t fw_set_get(uint32_t store, int id, int slot);           /* 0x02701EF4 */
extern uint32_t fw_lens_type(uint32_t cam);                             /* 0x026F5038 */
extern int      fw_get_otm(uint32_t *systim);                           /* 0x024C4768 */
extern void     fw_dc_inval(uint32_t addr, uint32_t len);               /* 0x0272C734 */
extern void     fw_aeb_ctor(void *copy);                                /* 0x026EAD78 */
extern void     fw_aeb_copy(uint32_t src, void *copy, int lock);        /* 0x026EAEBC */
extern uint32_t fw_aeb_get(void *copy, int item);                       /* 0x026EB180 */
extern void     fw_aeb_dtor(void *copy);                                /* 0x026EB16C */
extern uint32_t fw_cam_mgr(void);                                       /* 0x024FBFE0 */
extern int      fw_drv_idx(uint32_t fs, const char *path);              /* 0x026EFF28 */
extern int      fw_fs_ready(uint32_t fs, const char *drv);              /* 0x026F0CEC */
extern int      fw_fs_wrok(uint32_t fs, const char *drv);               /* 0x026F0D10 */
extern int      fw_fs_mkdir(uint32_t fs, const char *path);             /* 0x026F0444 */
extern int      fw_fs_open(uint32_t fs, const char *path, uint32_t mode, uint32_t *h);  /* 0x026EFF48 */
extern int      fw_fs_write(uint32_t fs, uint32_t h, const void *buf, uint32_t n);   /* 0x026F012C */
extern int      fw_fs_close(uint32_t fs, uint32_t h);                   /* 0x026F000C */

#define DRAM_LO      0x40000000u
#define DRAM_HI      0xC0000000u
#define LVJ_MAGIC    0x314B564Cu      /* "LVK1" (Name LVJ_MAGIC aus dem 2.22-Code uebernommen) */
#define LVD_TRIES    8u
#define RES0         0x40u
#define RES1         0x44u
#define EV_MAX       768
#define DIAG_MAX     4
#define SCR_CAM      0xB4u
#define SCR_F0       0xF0u
#define SCR_F1       0xF1u
#define SCR_RY       0x104u
#define SCR_RX       0x106u
#define LUPE_X       0x404095C4u
#define LUPE_Y       0x404095C8u
#define MGR_GUARD    0x4041D9E8u
#define MGR_LVS      0x4048471Cu
#define LVS_VT       0x02A5EAE4u
#define LVCNT        (0x4041DB28u + 0x44u)
#define PT_LOAD      0xF8100600u
#define PT_CNT       0xF8100604u
#define PT_CTRL      0xF8100608u
#define SET_PROF     0x2AC
#define SET_FOCAL    0x94
#define TMAX_MS      15u
#define WIN          128
#define REBUILD      10u
#define LTXT         106u             /* Text je Zeile (ohne Zeitstempel/CR LF) */
#define LMAX         (9u + LTXT + 2u) /* Zeile im Puffer: "tttttttt " + Text + CR LF */
#define TA_MAX       1024u
#define BUF_SIZE     (256u * 1024u)   /* ~12..15 min Periodik (~300 B/s) + Reserve */
#define BUF_RESERVE  (16u * 1024u)    /* nur S-Zeilen in den letzten 16 KiB (~130 Ausloesungen) */
#define BUF_TRIES    4u
#define CHUNK        (32u * 1024u)    /* write je Aufruf */
#define MAXNUM       9999u
#define FS_VT        0x02A62054u
#define APP_GRD      0x4040AA4Cu
#define APP_OBJ      0x4047C778u
#define APP_VT       0x02A6456Cu
#define VER_ASC      0x02000164u

#define RD32(a)    (*(volatile const uint32_t *)(uintptr_t)(a))
#define RD16(a)    ((uint32_t)*(volatile const uint16_t *)(uintptr_t)(a))
#define RD8(a)     ((uint32_t)*(volatile const uint8_t *)(uintptr_t)(a))
#define WR32(a, v) (*(volatile uint32_t *)(uintptr_t)(a) = (uint32_t)(v))
#define WR8(a, v)  (*(volatile uint8_t *)(uintptr_t)(a) = (uint8_t)(v))
#define BARRIER()  __asm__ volatile("" ::: "memory")
#define DMB()      __asm__ volatile("dmb" ::: "memory")

typedef struct { uint32_t tv, av, sv, w, b, ok; } lvj_items;

typedef struct {
    uint32_t magic, self;             /* 0x00 */
    volatile int32_t diag, ev;        /* 0x08 */
    uint32_t ae_n[2];                 /* 0x10 AE-Schnappschuss wie 2.20 (nur AE-Teil schreibt) */
    uint32_t ae_w, ae_h, ae_cnt;
    int32_t  ae_mean, ae_tgt, ae_out;
    int32_t  ae_p98, ae_p50, ae_max, ae_vmax;
    uint32_t ae_mode, ae_c184, ae_bad;
    uint32_t ae_busy;                 /* 0x4C */
    uint32_t tick, nb, b_tick, b_ms, b_ae0, b_ae1, b_lv;       /* 0x50 */
    uint32_t r_per10, r_ae0, r_ae1, r_lv;
    uint32_t fm_v, fm_max, fm_riss, fm_ok, fm_why, fm_cx, fm_cy, fm_x, fm_y, fm_f0, fm_lvd;
    uint32_t fm_tsum, fm_truns, fm_pt, fm_ptl, fm_ptc, fm_w, fm_h;
    lvj_items it, pr_it;
    uint32_t prof, fidx, typ;
    int32_t  pr_mean, pr_tgt, pr_out, pr_p98;
    uint32_t pr_ms, pr_ok;
    uint32_t sh_cnt, sh_ok, sh_n;
    uint32_t buf, blen, btries, drop_p, drop_s, lines;          /* RAM-Puffer (GUI-Task schreibt und leert) */
    uint32_t kprev[4], kok;                                     /* lvs+0x9c8c beim letzten L (K nur bei Aenderung) */
    uint32_t wr_n, wr_st, wr_num, fnext, wr_bytes, wr_try;      /* Dateien */
    uint32_t ae_skip;
    uint16_t hist[64];
    char     path[32];
} lvd_st;

_Static_assert(sizeof(lvd_st) % 4 == 0, "lvd_st");
_Static_assert(__builtin_offsetof(lvd_st, tick) == 0x50, "lvd_st tick");

void     lvd_per(uint32_t scr);
int32_t  lvd_ae(uint32_t th, int32_t m, uint32_t path);
void     lvk_fwi(void);

static int ptr_ok(uint32_t p, uint32_t span)
{
    return (p & 3u) == 0 && p >= DRAM_LO && p < DRAM_HI && span <= DRAM_HI - p;
}

__attribute__((noinline))
static uint32_t udiv32(uint32_t n, uint32_t d)
{
    if (d == 0)
        return 0xFFFFFFFFu;
    uint32_t q = 0, r = 0;
    for (int i = 31; i >= 0; i--) {
        r = (r << 1) | ((n >> i) & 1u);
        if (r >= d) { r -= d; q |= 1u << i; }
    }
    return q;
}

static uint32_t blk_get(void)
{
    if (RD32(MOD2_ANCHOR) != MOD2_MAGIC)
        return 0;
    uint32_t p = RD32(MOD2_ANCHOR + MOD2_BLKPTR);
    if (!ptr_ok(p, MOD_BLK_SIZE))
        return 0;
    if (RD32(p) != MOD_BLK_MAGIC || RD32(p + 4) != p || RD32(p + 8) != MOD_BLK_SIZE || RD32(p + 12) != MOD_LAYOUT)
        return 0;
    return p;
}

static lvd_st *st_peek(void)
{
    uint32_t b = blk_get();
    if (!b)
        return 0;
    uint32_t p = RD32(b + RES0);
    if (!ptr_ok(p, sizeof(lvd_st)) || RD32(p) != LVJ_MAGIC || RD32(p + 4) != p)
        return 0;
    return (lvd_st *)(uintptr_t)p;
}

__attribute__((noinline))
static lvd_st *st_make(void)
{
    lvd_st *s = st_peek();
    if (s)
        return s;
    uint32_t b = blk_get();
    if (!b)
        return 0;
    uint32_t t = RD32(b + RES1);
    if (t >= LVD_TRIES)
        return 0;
    WR32(b + RES1, t + 1u);
    uint32_t p = fw_malloc(0, sizeof(lvd_st), 0);
    if (!ptr_ok(p, sizeof(lvd_st)))
        return 0;
    for (uint32_t i = 0; i < sizeof(lvd_st); i += 4)
        WR32(p + i, 0);
    WR32(p + 4, p);
    WR32(p, LVJ_MAGIC);
    BARRIER();
    WR32(b + RES0, p);
    return (lvd_st *)(uintptr_t)p;
}

static int32_t clamp_ev(int32_t v)
{
    return v > EV_MAX ? EV_MAX : v < -EV_MAX ? -EV_MAX : v;
}

static int32_t diag_ini(void)
{
    int32_t d = mod_cfg_int("DIAG", 0);
    return d >= 1 && d <= DIAG_MAX ? d : 0;
}

/* ===================================================================================================================
 * AE-Teil: unveraendert aus MLVI 2.20 (keine Firmware-Aufrufe)
 */
#define AE_HIST 64u

__attribute__((noinline))
static uint32_t pct_pick(uint32_t a, uint32_t n, uint32_t k, uint16_t *h)
{
    for (uint32_t i = 0; i < AE_HIST; i++) h[i] = 0;
    for (uint32_t i = 0; i < n; i++) {
        int32_t v = (int32_t)RD32(a + 4u * i);
        uint32_t c = v < 0 ? 0u : v > 4095 ? 4095u : (uint32_t)v;
        h[c >> 6]++;
    }
    uint32_t cls = 0, cum = 0;
    for (; cls < AE_HIST - 1u; cls++) {
        if (cum + h[cls] >= k)
            break;
        cum += h[cls];
    }
    k -= cum;
    for (uint32_t i = 0; i < AE_HIST; i++) h[i] = 0;
    for (uint32_t i = 0; i < n; i++) {
        int32_t v = (int32_t)RD32(a + 4u * i);
        uint32_t c = v < 0 ? 0u : v > 4095 ? 4095u : (uint32_t)v;
        if ((c >> 6) == cls)
            h[c & 63u]++;
    }
    uint32_t f = 0;
    for (cum = 0; f < AE_HIST - 1u; f++) {
        if (cum + h[f] >= k)
            break;
        cum += h[f];
    }
    return (cls << 6) | f;
}

__attribute__((noinline))
int32_t lvd_ae(uint32_t th, int32_t m, uint32_t path)
{
    lvd_st *s = st_peek();
    if (!s || s->diag == 0)
        return m;
    int32_t ev = clamp_ev(s->ev);
    int32_t out = m - ev;
    s->ae_n[path & 1u]++;
    s->ae_mean = m;
    s->ae_out = out;
    if (!ptr_ok(th, 0x6D00u)) {
        s->ae_bad++;
        return out;
    }
    s->ae_tgt = (int32_t)RD32(th + 0x6C6Cu);
    uint32_t cfg = RD32(th + 8u), mc = RD32(th + 0xCu), w = 0, h = 0;
    if (ptr_ok(cfg, 8u)) {
        uint32_t obj = RD32(cfg + 4u);
        if ((obj & 1u) == 0 && obj >= DRAM_LO && obj < DRAM_HI - 4u) {
            w = RD16(obj);
            h = RD16(obj + 2u);
        }
    }
    if (ptr_ok(mc, 0x188u)) {
        s->ae_mode = RD32(mc + 4u);
        s->ae_c184 = RD8(mc + 0x184u);
    } else {
        s->ae_bad++;
    }
    s->ae_w = w;
    s->ae_h = h;
    uint32_t n = w * h;
    if (w == 0 || h == 0 || w > 1440u || h > 1440u || n > 1440u)
        n = 1024u;
    s->ae_cnt = n;
    int32_t mx = (int32_t)0x80000000, vx = (int32_t)0x80000000;
    for (uint32_t i = 0; i < n; i++) {
        int32_t v = (int32_t)RD32(th + 0x16D0u + 4u * i), u = (int32_t)RD32(th + 0x50u + 4u * i);
        if (v > mx) mx = v;
        if (u > vx) vx = u;
    }
    s->ae_max = mx;
    s->ae_vmax = vx;
    if (s->ae_busy) {
        s->ae_skip++;
        return out;
    }
    s->ae_busy = 1;
    BARRIER();
    s->ae_p98 = (int32_t)pct_pick(th + 0x16D0u, n, n - n / 50u, s->hist);
    s->ae_p50 = (int32_t)pct_pick(th + 0x16D0u, n, (n + 1u) >> 1, s->hist);
    BARRIER();
    s->ae_busy = 0;
    return out;
}

/* ===================================================================================================================
 * Begrenzter Schreiber: e zeigt auf den letzten Platz fuer ein Zeichen; wz terminiert (Puffer >= e - Anfang + 2)
 */
typedef struct { char *o, *e; } wb;

#define NUM_MAX 999999u

__attribute__((noinline))
static void wc(wb *w, char c)
{
    if (w->o < w->e)
        *w->o++ = c;
}

__attribute__((noinline))
static void ws(wb *w, const char *s)
{
    while (*s)
        wc(w, *s++);
}

__attribute__((noinline))
static void wn(wb *w, uint32_t v, uint32_t lim)          /* dezimal, auf lim geklemmt */
{
    static const uint32_t P[10] = { 1000000000u, 100000000u, 10000000u, 1000000u, 100000u, 10000u, 1000u, 100u,
                                    10u, 1u };
    int st = 0;
    if (v > lim) v = lim;
    for (int i = 0; i < 10; i++) {
        uint32_t d = 0;
        while (v >= P[i]) { v -= P[i]; d++; }
        if (d || st || i == 9) { wc(w, (char)('0' + d)); st = 1; }
    }
}

__attribute__((noinline))
static void wu(wb *w, uint32_t v)
{
    wn(w, v, NUM_MAX);
}

__attribute__((noinline))
static void wi(wb *w, int32_t v)
{
    if (v < 0) { wc(w, '-'); wu(w, 0u - (uint32_t)v); }
    else wu(w, (uint32_t)v);
}

__attribute__((noinline))
static void wx(wb *w, uint32_t v, int nd)
{
    for (int i = nd - 1; i >= 0; i--) {
        uint32_t d = (v >> (4 * i)) & 15u;
        wc(w, (char)(d < 10 ? '0' + d : 'A' + d - 10));
    }
}

__attribute__((noinline))
static void w10(wb *w, uint32_t v10)                    /* Zehntel -> "X.Y" */
{
    if (v10 > NUM_MAX) v10 = NUM_MAX;
    uint32_t q = v10 / 10u;
    wu(w, q);
    wc(w, '.');
    wc(w, (char)('0' + (v10 - q * 10u)));
}

static void wz(wb *w)
{
    *w->o = 0;
}

#define WB(name, buf, n) wb name; name.o = (buf); name.e = (buf) + (n)


/* ===================================================================================================================
 * GUI-Teil (Messungen, aus 2.22)
 */
static uint32_t otm(void)
{
    uint32_t t[2];
    t[0] = 0; t[1] = 0;
    if (fw_get_otm(t) != 0)
        return 0;
    return t[1];
}

static uint32_t lvs_get(void)
{
    if (!(RD32(MGR_GUARD) & 1u))
        return 0;
    uint32_t lvs = RD32(MGR_LVS);
    if (!ptr_ok(lvs, 0xE000u) || RD32(lvs) != LVS_VT)
        return 0;
    return lvs;
}

static int f0_show(uint32_t f0)
{
    return f0 == 1u || f0 == 4u || f0 == 5u;
}

__attribute__((noinline))
static void fm_kernel(uint32_t img, uint32_t stride, uint32_t x0, uint32_t y0, uint32_t *sl, uint32_t *sy)
{
    uint32_t aL = 0, aY = 0;
    for (uint32_t y = 0; y < WIN; y += 2) {
        uint32_t r = img + (y0 + y) * stride + x0;
        for (uint32_t x = 0; x < WIN; x += 2) {
            int32_t c = (int32_t)RD8(r + x);
            int32_t l = 4 * c - (int32_t)RD8(r + x - 1u) - (int32_t)RD8(r + x + 1u) - (int32_t)RD8(r + x - stride)
                        - (int32_t)RD8(r + x + stride);
            aL += (uint32_t)(l < 0 ? -l : l);
            aY += (uint32_t)c;
        }
    }
    *sl = aL;
    *sy = aY;
}

__attribute__((noinline))
static void fm_step(lvd_st *s, uint32_t scr, uint32_t f0)
{
    uint32_t cx, cy;
    if (f0 == 4u) {
        cx = RD16(LUPE_X);
        cy = RD16(LUPE_Y);
    } else {
        cx = RD16(scr + SCR_RX) + 24u;
        cy = RD16(scr + SCR_RY) + 24u;
    }
    s->fm_cx = cx;
    s->fm_cy = cy;
    if (cx >= 720u || cy >= 480u) { s->fm_why = 'K'; return; }
    uint32_t lvs = lvs_get();
    if (!lvs) { s->fm_why = 'Q'; return; }
    uint32_t P = RD32(lvs + 0x94E0u);
    if (!ptr_ok(P, 0x110u)) { s->fm_why = 'Q'; return; }
    uint32_t W = RD16(P + 6u), H = RD16(P + 8u), stride = RD16(P + 0xAu), bh = RD16(P + 0xCu);
    if (W < 2u * WIN || H < 2u * WIN || W > 8192u || H > 8192u || RD16(P + 0xFCu) != W || RD16(P + 0xFEu) != H ||
        RD8(P + 0x108u) != 0 || RD8(P + 0xEu) != 2u || stride < W || stride > 8192u || bh < H)
        { s->fm_why = 'G'; return; }
    uint32_t voff = (bh - H) >> 1, mode = RD8(lvs + 0x9D7Cu);
    if (mode == 0x19u || mode == 0x1Au) voff = RD16(lvs + 0xD262u);
    uint32_t plane = RD32(lvs + 0x9BA4u);
    if (voff > 8192u || plane == 0 || plane > 0x1790u * 0xFA0u || (voff + H) * stride + 64u > plane)
        { s->fm_why = 'G'; return; }
    if (RD16(lvs + 0x94EEu) > 1u) { s->fm_why = 'R'; return; }
    uint32_t X = cx * W / 720u, Y = cy * H / 480u;
    uint32_t x0 = X < WIN / 2 + 1u ? 1u : X - WIN / 2, y0 = Y < WIN / 2 + 1u ? 1u : Y - WIN / 2;
    if (x0 > W - WIN - 1u) x0 = W - WIN - 1u;
    if (y0 > H - WIN - 1u) y0 = H - WIN - 1u;
    uint32_t t0 = otm(), c0 = RD32(LVCNT);
    uint32_t i0 = RD32(lvs + 0x9B10u);
    if (i0 > 3u) { s->fm_why = 'R'; return; }
    uint32_t slot = lvs + 0x9B00u + 4u * i0, buf = RD32(slot);
    if (!ptr_ok(buf, plane)) { s->fm_why = 'Q'; return; }
    uint32_t img = buf + voff * stride;
    uint32_t p0 = RD32(PT_CNT);
    for (uint32_t y = y0 - 1u; y <= y0 + WIN; y++) {
        uint32_t a = img + y * stride + x0 - 1u, e = a + WIN + 2u, a0 = a & ~31u;
        if (a0 < buf) a0 += 32u;
        if (e > a0) fw_dc_inval(a0, e - a0);
    }
    uint32_t sl, sy;
    fm_kernel(img, stride, x0, y0, &sl, &sy);
    uint32_t p1 = RD32(PT_CNT);
    DMB();
    uint32_t i1 = RD32(lvs + 0x9B10u), b1 = RD32(slot), t1 = otm();
    s->fm_lvd = RD32(LVCNT) - c0;
    s->fm_pt = p0 - p1;                                  /* roh (Abwaertszaehler?), nur Diagnose */
    s->fm_ptl = RD32(PT_LOAD);
    s->fm_ptc = RD32(PT_CTRL);
    s->fm_w = W;
    s->fm_h = H;
    if (i1 > 3u || ((i1 - i0) & 3u) > 1u || b1 != buf || t1 - t0 > TMAX_MS) {
        s->fm_riss++;
        s->fm_why = 'R';
        return;
    }
    /* Laufzeit (Invalidate + Kern): Mittelwert der ms-Differenzen ist erwartungstreu bei zufaelliger Phase */
    s->fm_tsum += t1 - t0;
    s->fm_truns++;
    if (s->fm_truns >= TA_MAX) {
        s->fm_tsum >>= 1;
        s->fm_truns >>= 1;
    }
    if (sl > 4294000u) sl = 4294000u;
    uint32_t v = udiv32(sl * 1000u, sy + 1u);
    uint32_t dx = X > s->fm_x ? X - s->fm_x : s->fm_x - X, dy = Y > s->fm_y ? Y - s->fm_y : s->fm_y - Y;
    if (!s->fm_ok || f0 != s->fm_f0 || dx > WIN / 4 || dy > WIN / 4)
        s->fm_max = v;
    else if (v > s->fm_max)
        s->fm_max = v;
    s->fm_v = v;
    s->fm_x = X;
    s->fm_y = Y;
    s->fm_f0 = f0;
    s->fm_ok = 1;
    s->fm_why = 0;
}

static uint32_t fm_us(const lvd_st *s)
{
    return s->fm_truns ? udiv32((s->fm_tsum > 4294967u ? 4294967u : s->fm_tsum) * 1000u, s->fm_truns) : 0;
}

/* Items wie FUN_026f968c + Profil/Brennweite/Typ */
__attribute__((noinline))
static void items_read(lvd_st *s, uint32_t scr)
{
    s->it.ok = 0;
    uint32_t cam = RD32(scr + SCR_CAM);
    if (!ptr_ok(cam, 0x3Cu))
        return;
    uint32_t src = RD32(cam + 0x30u);
    if (ptr_ok(src, 0x30u)) {
        uint32_t copy[0x38 / 4];
        fw_aeb_ctor(copy);
        fw_aeb_copy(src, copy, 0);
        s->it.tv = fw_aeb_get(copy, 4) & 0xFFu;
        s->it.av = fw_aeb_get(copy, 5) & 0xFFu;
        s->it.sv = fw_aeb_get(copy, 6) & 0xFFu;
        s->it.w = fw_aeb_get(copy, 0x12) & 0xFFu;
        s->it.b = fw_aeb_get(copy, 0x1E) & 0xFFFFu;
        fw_aeb_dtor(copy);
        s->it.ok = 1;
    }
    uint32_t st = RD32(cam + 0xCu);
    s->prof = ptr_ok(st, 4u) ? fw_set_get(st, SET_PROF, 0) & 0xFFu : 0xFFu;
    s->fidx = ptr_ok(st, 4u) ? fw_set_get(st, SET_FOCAL, 0xFF) & 0xFFu : 0xFFu;
    s->typ = fw_lens_type(cam) & 0xFFu;
}

__attribute__((noinline))
static void w_items(wb *w, const lvj_items *it)
{
    if (!it->ok) { ws(w, " AE-"); return; }
    ws(w, " TV"); wu(w, it->tv);
    ws(w, " AV"); wu(w, it->av);
    ws(w, " SV"); wu(w, it->sv);
    ws(w, " W"); wu(w, it->w);
    ws(w, " B"); wx(w, it->b, 4);
}

/* Ausloesezaehler wie FUN_026fd234 (Zeiger geprueft) -> 1 = gueltig */
static int shot_read(uint32_t *v)
{
    uint32_t m = fw_cam_mgr(), p = 0;
    if (ptr_ok(m, 0x44u))
        p = RD32(m + 0x40u);
    if (!ptr_ok(p, 4u))
        return 0;
    *v = RD32(p);
    return 1;
}


/* ===================================================================================================================
 * RAM-Puffer: Zeile "tttttttt text\r\n"; Periodik nur oberhalb der Reserve, S-Zeilen solange Platz
 */
__attribute__((noinline))
static void buf_line(lvd_st *s, const char *t, int prio)
{
    if (!s->buf)
        return;
    uint32_t n = 0;
    while (t[n] && n < LTXT) n++;
    uint32_t need = 9u + n + 2u, free_ = s->blen <= BUF_SIZE ? BUF_SIZE - s->blen : 0;
    if (need > free_ || (!prio && free_ - need < BUF_RESERVE)) {
        if (prio) s->drop_s++; else s->drop_p++;
        return;
    }
    char ts[8];
    static const uint32_t P8[8] = { 10000000u, 1000000u, 100000u, 10000u, 1000u, 100u, 10u, 1u };
    uint32_t now = otm();
    if (now > 99999999u) now = 99999999u;
    for (int i = 0; i < 8; i++) {                        /* 8 Stellen mit fuehrenden Nullen wie mod_log */
        uint32_t dd = 0;
        while (now >= P8[i]) { now -= P8[i]; dd++; }
        ts[i] = (char)('0' + dd);
    }
    uint32_t o = s->buf + s->blen;
    for (uint32_t i = 0; i < 8u; i++) WR8(o + i, ts[i]);
    WR8(o + 8u, ' ');
    for (uint32_t i = 0; i < n; i++) WR8(o + 9u + i, t[i]);
    WR8(o + 9u + n, '\r');
    WR8(o + 10u + n, '\n');
    s->blen += need;
    s->lines++;
}

/* Zeile je Ausloesung: Stand beim letzten Tick davor + Items jetzt (Vorrang) */
__attribute__((noinline))
static void shot_check(lvd_st *s)
{
    uint32_t v;
    if (!shot_read(&v)) {
        s->sh_ok = 0;
        return;
    }
    if (s->sh_ok && v != s->sh_cnt && s->pr_ok) {
        char t[LTXT + 2];
        WB(w, t, LTXT);
        ws(&w, "S N"); wn(&w, v, 0xFFFFFFFFu);
        ws(&w, " +"); wu(&w, v - s->sh_cnt);
        ws(&w, " P"); wn(&w, s->pr_ms, 0xFFFFFFFFu);
        ws(&w, " M"); wi(&w, s->pr_mean);
        ws(&w, " Z"); wi(&w, s->pr_tgt);
        ws(&w, " O"); wi(&w, s->pr_out);
        ws(&w, " H"); wi(&w, s->pr_p98);
        w_items(&w, &s->pr_it);
        ws(&w, " /");
        w_items(&w, &s->it);
        wz(&w);
        buf_line(s, t, 1);
        s->sh_n++;
    }
    s->sh_cnt = v;
    s->sh_ok = 1;
}

/* vier kompakte Zeilen mit allen Werten (je Neuaufbau ~1 s) */
__attribute__((noinline))
static void log_all(lvd_st *s, uint32_t scr)
{
    char t[LTXT + 2];
    {
        WB(w, t, LTXT);
        ws(&w, "A F"); wu(&w, s->r_ae0); ws(&w, " T"); wu(&w, s->r_ae1);
        ws(&w, " M"); wi(&w, s->ae_mean); ws(&w, " Z"); wi(&w, s->ae_tgt); ws(&w, " O"); wi(&w, s->ae_out);
        ws(&w, " E"); wi(&w, clamp_ev(s->ev));
        ws(&w, " H"); wi(&w, s->ae_p98); ws(&w, " L"); wi(&w, s->ae_p50);
        ws(&w, " X"); wi(&w, s->ae_max); ws(&w, " V"); wi(&w, s->ae_vmax);
        ws(&w, " G"); wu(&w, s->ae_w); wc(&w, 'x'); wu(&w, s->ae_h); ws(&w, " N"); wu(&w, s->ae_cnt);
        ws(&w, " D"); wu(&w, s->ae_mode); ws(&w, " C"); wu(&w, s->ae_c184);
        ws(&w, " B"); wu(&w, s->ae_bad); ws(&w, " K"); wu(&w, s->ae_skip);
        wz(&w);
        buf_line(s, t, 0);
    }
    {
        WB(w, t, LTXT);
        wc(&w, 'I');
        w_items(&w, &s->it);
        ws(&w, " PR"); wu(&w, s->prof); ws(&w, " SR"); wu(&w, s->fidx); ws(&w, " TY"); wu(&w, s->typ);
        ws(&w, " F"); wu(&w, RD8(scr + SCR_F0)); wc(&w, '/'); wu(&w, RD8(scr + SCR_F1));
        ws(&w, " S"); if (s->sh_ok) wn(&w, s->sh_cnt, 0xFFFFFFFFu); else wc(&w, '-');
        ws(&w, " PE"); w10(&w, s->r_per10);
        ws(&w, " DP"); wu(&w, s->drop_p); ws(&w, " DS"); wu(&w, s->drop_s);
        wz(&w);
        buf_line(s, t, 0);
    }
    {
        WB(w, t, LTXT);
        wc(&w, 'L');
        uint32_t lvs = lvs_get();
        if (!lvs) {
            ws(&w, " LVS-");
        } else {
            uint32_t P = RD32(lvs + 0x94E0u);
            if (ptr_ok(P, 0x110u)) {
                wc(&w, ' '); wu(&w, RD16(P + 6u)); wc(&w, 'x'); wu(&w, RD16(P + 8u));
                ws(&w, " S"); wu(&w, RD16(P + 0xAu)); ws(&w, " B"); wu(&w, RD16(P + 0xCu));
            } else {
                ws(&w, " P-");
            }
            ws(&w, " M"); wx(&w, RD8(lvs + 0x9D7Cu), 2);
            ws(&w, " I"); wu(&w, RD32(lvs + 0x9B10u));
            ws(&w, " E"); wu(&w, RD16(lvs + 0x94EEu));
        }
        ws(&w, " L"); wu(&w, s->r_lv);
        ws(&w, " R"); wu(&w, RD16(scr + SCR_RX)); wc(&w, ','); wu(&w, RD16(scr + SCR_RY));
        ws(&w, " Z"); wu(&w, RD16(LUPE_X)); wc(&w, ','); wu(&w, RD16(LUPE_Y));
        if (lvs) {                                       /* Lupen-Rechteck roh nur bei Aenderung */
            uint32_t k[4], same = s->kok;
            for (uint32_t i = 0; i < 4u; i++) {
                k[i] = RD32(lvs + 0x9C8Cu + 4u * i);
                if (k[i] != s->kprev[i]) same = 0;
            }
            if (!same) {
                ws(&w, " K");
                for (uint32_t i = 0; i < 16u; i++)
                    wx(&w, (k[i >> 2] >> (8u * (i & 3u))) & 0xFFu, 2);
                for (uint32_t i = 0; i < 4u; i++) s->kprev[i] = k[i];
                s->kok = 1;
            }
        }
        wz(&w);
        buf_line(s, t, 0);
    }
    {
        WB(w, t, LTXT);
        ws(&w, "F V"); wu(&w, s->fm_v); ws(&w, " X"); wu(&w, s->fm_max);
        ws(&w, " Y"); wc(&w, (char)(s->fm_why ? s->fm_why : '0')); wu(&w, s->fm_ok);
        ws(&w, " W"); wu(&w, s->fm_x); wc(&w, ','); wu(&w, s->fm_y);
        ws(&w, " G"); wu(&w, s->fm_w); wc(&w, 'x'); wu(&w, s->fm_h);
        ws(&w, " TA"); wu(&w, fm_us(s)); ws(&w, " N"); wu(&w, s->fm_truns);
        ws(&w, " PT"); wn(&w, s->fm_pt, 0xFFFFFFFFu); ws(&w, " PL"); wn(&w, s->fm_ptl, 0xFFFFFFFFu);
        ws(&w, " PC"); wx(&w, s->fm_ptc, 2);
        ws(&w, " R"); wu(&w, s->fm_riss); ws(&w, " D"); wu(&w, s->fm_lvd); ws(&w, " F"); wu(&w, s->fm_f0);
        wz(&w);
        buf_line(s, t, 0);
    }
}

__attribute__((noinline))
static void rebuild(lvd_st *s, uint32_t scr)
{
    uint32_t now = otm(), lvc = RD32(LVCNT);
    uint32_t dt = now - s->b_ms;
    if (s->nb && dt > 0 && dt < 100000u) {
        s->r_per10 = udiv32((s->tick - s->b_tick) * 10000u, dt);
        s->r_ae0 = udiv32((s->ae_n[0] - s->b_ae0) * 1000u + dt / 2u, dt);
        s->r_ae1 = udiv32((s->ae_n[1] - s->b_ae1) * 1000u + dt / 2u, dt);
        s->r_lv = udiv32((lvc - s->b_lv) * 1000u + dt / 2u, dt);
    }
    s->b_ms = now; s->b_lv = lvc;
    s->b_tick = s->tick; s->b_ae0 = s->ae_n[0]; s->b_ae1 = s->ae_n[1];
    s->nb++;
    log_all(s, scr);
}

static void pre_save(lvd_st *s)
{
    s->pr_it = s->it;
    s->pr_mean = s->ae_mean;
    s->pr_tgt = s->ae_tgt;
    s->pr_out = s->ae_out;
    s->pr_p98 = s->ae_p98;
    s->pr_ms = otm();
    s->pr_ok = 1;
}

/* HPER (GUI-Task, ~11 Hz, r4 = LV-Screen): nur sammeln, nichts anzeigen */
__attribute__((noinline))
void lvd_per(uint32_t scr)
{
    int32_t d = diag_ini();
    lvd_st *s = st_peek();
    if (d == 0) {
        if (s)
            s->diag = 0;
        return;
    }
    if (!s)
        s = st_make();
    if (!s)
        return;
    s->ev = clamp_ev(mod_cfg_int("DIAGEV", 0));
    s->diag = d;
    if (!s->buf && s->btries < BUF_TRIES) {
        s->btries++;
        uint32_t p = fw_malloc(0, BUF_SIZE, 0);
        if (ptr_ok(p, BUF_SIZE))
            s->buf = p;
    }
    s->tick++;
    if (!ptr_ok(scr, 0x160u))
        return;
    uint32_t f0 = RD8(scr + SCR_F0);
    items_read(s, scr);
    shot_check(s);
    if (f0_show(f0))
        fm_step(s, scr, f0);
    if (s->nb == 0 || s->tick - s->b_tick >= REBUILD)
        rebuild(s, scr);
    pre_save(s);
}

/* ===================================================================================================================
 * [Firmware Info] (GUI-Task, nach FUN_025d671c): Puffer in neue Datei D:\MODLOG\DIAGnnnn.TXT
 */
static uint32_t get_fs(void)
{
    if (!(RD32(APP_GRD) & 1u) || RD32(APP_OBJ) != APP_VT)
        return 0;
    uint32_t fs = RD32(APP_OBJ + 0x10u);
    if (!ptr_ok(fs, 0x24u) || RD32(fs) != FS_VT || !ptr_ok(RD32(fs + 8u), 0x18u) || !ptr_ok(RD32(fs + 0x14u), 0x10u))
        return 0;
    return fs;
}

static uint32_t drv_d(uint32_t fs)
{
    int32_t i = fw_drv_idx(fs, "D:");
    if (i < 0 || i > 3)
        return 0;
    uint32_t arr = RD32(fs + 0x14u);
    if (!ptr_ok(arr, 0x10u))
        return 0;
    return RD32(arr + 4u * (uint32_t)i);
}

static void d_path(lvd_st *s, uint32_t num)
{
    WB(w, s->path, 30);
    ws(&w, "D:\\MODLOG\\DIAG");
    wc(&w, (char)('0' + num / 1000u));
    wc(&w, (char)('0' + (num / 100u) % 10u));
    wc(&w, (char)('0' + (num / 10u) % 10u));
    wc(&w, (char)('0' + num % 10u));
    ws(&w, ".TXT");
    wz(&w);
}

__attribute__((noinline))
static int d_exists(lvd_st *s, uint32_t fs, uint32_t num)
{
    uint32_t h = 0;
    d_path(s, num);
    int ok = fw_fs_open(fs, s->path, 1, &h) != 0;
    if (h)
        fw_fs_close(fs, h);
    return ok;
}

/* erste freie Nummer hinter fnext: verdoppeln bis frei, dann halbieren (Ergebnis immer geprobt frei oder MAXNUM+1) */
__attribute__((noinline))
static uint32_t d_free(lvd_st *s, uint32_t fs)
{
    uint32_t base = s->fnext, lo = base, step = 1, hi = base + 1u;
    while (hi <= MAXNUM && d_exists(s, fs, hi)) {
        lo = hi;
        step <<= 1;
        hi = base + step;
    }
    if (hi > MAXNUM)
        hi = MAXNUM + 1u;
    while (hi - lo > 1u) {
        uint32_t m = (lo + hi) >> 1;
        if (d_exists(s, fs, m)) lo = m; else hi = m;
    }
    return hi;
}

__attribute__((noinline))
void lvk_fwi(void)
{
    lvd_st *s = st_peek();
    if (!s || diag_ini() == 0 || !s->buf || s->blen == 0)
        return;
    s->wr_try++;
    uint32_t fs = get_fs();
    if (!fs || !drv_d(fs) || !fw_fs_ready(fs, "D:")) { s->wr_st = 'M'; return; }
    if (!fw_fs_wrok(fs, "D:")) { s->wr_st = 'P'; return; }
    fw_fs_mkdir(fs, "D:\\MODLOG");                       /* Rueckgabe sagt nichts (wie MODC2) */
    uint32_t num = d_free(s, fs);
    if (num > MAXNUM) { s->wr_st = 'V'; return; }
    d_path(s, num);
    uint32_t h = 0;
    if (!fw_fs_open(fs, s->path, 0, &h) || !h) {
        if (h) fw_fs_close(fs, h);
        s->wr_st = 'A';
        s->fnext = num;                                  /* Nummer nie wieder versuchen */
        return;
    }
    char t[LTXT + 2];
    {
        WB(w, t, LTXT);
        ws(&w, "DIAG ");
        for (uint32_t i = 0; i < 4u; i++) wc(&w, (char)RD8(VER_ASC + i));
        ws(&w, " F"); wu(&w, num); ws(&w, " Z"); wu(&w, s->lines); ws(&w, " B"); wn(&w, s->blen, 0xFFFFFFFFu);
        ws(&w, " DP"); wu(&w, s->drop_p); ws(&w, " DS"); wu(&w, s->drop_s); ws(&w, " S"); wu(&w, s->sh_n);
        ws(&w, " W"); wu(&w, s->wr_n); ws(&w, " E"); wc(&w, (char)(s->wr_st ? s->wr_st : '0'));
        ws(&w, " T"); wn(&w, otm(), 0xFFFFFFFFu);
        wc(&w, '\r'); wc(&w, '\n');
        wz(&w);
    }
    uint32_t hl = 0;
    while (t[hl]) hl++;
    int ok = fw_fs_write(fs, h, t, hl) != 0;
    for (uint32_t pos = 0; ok && pos < s->blen; pos += CHUNK) {
        uint32_t n = s->blen - pos > CHUNK ? CHUNK : s->blen - pos;
        ok = fw_fs_write(fs, h, (const void *)(uintptr_t)(s->buf + pos), n) != 0;
    }
    int cl = fw_fs_close(fs, h) != 0;
    s->fnext = num;
    s->wr_num = num;
    if (!ok || !cl) {
        s->wr_st = ok ? 'C' : 'B';                       /* Puffer bleibt, naechstes Oeffnen -> neue Datei */
        return;
    }
    s->wr_st = 'O';
    s->wr_n++;
    s->wr_bytes += s->blen;
    s->blen = 0;
    s->lines = 0;
    s->drop_p = 0;
    s->drop_s = 0;
    s->kok = 0;
}

/* Huellen (Builder: bytegenau == LVK_VENEER) */
__asm__(".section .text.lvd_entry,\"ax\",%progbits\n"
        ".arm\n"
        ".global lvd_entry\n"
        "lvd_entry:\n"
        "    b     hper_stub\n"
        "    b     heta_stub\n"
        "    b     hetb_stub\n"
        "    b     hfwi_stub\n"
        "hper_stub:\n"
        "    push  {r0, r1, r2, r3, ip, lr}\n"
        "    mrs   r1, apsr\n"
        "    push  {r1, r2}\n"
        "    mov   r0, r4\n"
        "    bl    lvd_per\n"
        "    pop   {r1, r2}\n"
        "    msr   apsr_nzcvq, r1\n"
        "    pop   {r0, r1, r2, r3, ip, lr}\n"
        "    ldr   r0, [r4, #0x158]\n"
        "    bx    lr\n"
        "heta_stub:\n"
        "    push  {r4, r5, r6, lr}\n"
        "    mrs   r5, apsr\n"
        "    mov   r1, r0\n"
        "    mov   r0, r4\n"
        "    mov   r2, #0\n"
        "    bl    lvd_ae\n"
        "    msr   apsr_nzcvq, r5\n"
        "    pop   {r4, r5, r6, lr}\n"
        "    mov   r1, r0\n"
        "    bx    lr\n"
        "hetb_stub:\n"
        "    push  {r4, r5, r6, lr}\n"
        "    mrs   r5, apsr\n"
        "    mov   r1, r0\n"
        "    mov   r0, r4\n"
        "    mov   r2, #1\n"
        "    bl    lvd_ae\n"
        "    msr   apsr_nzcvq, r5\n"
        "    pop   {r4, r5, r6, lr}\n"
        "    movw  r1, #0x6c68\n"
        "    bx    lr\n"
        "hfwi_stub:\n"
        "    push  {r4, lr}\n"
        "    bl    fw_fwls\n"
        "    push  {r0, r1, r2, r3, ip, lr}\n"
        "    mrs   r1, apsr\n"
        "    push  {r1, r2, r3, r4}\n"
        "    bl    lvk_fwi\n"
        "    pop   {r1, r2, r3, r4}\n"
        "    msr   apsr_nzcvq, r1\n"
        "    pop   {r0, r1, r2, r3, ip, lr}\n"
        "    pop   {r4, pc}\n"
        ".text\n");
