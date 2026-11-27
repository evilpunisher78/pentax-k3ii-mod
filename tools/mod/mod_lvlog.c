/*
 * mod_lvlog.c — Blob MLVJ (Stufe 2.22 "lvlog", notes/stage_lvlog.md): Nachfolger von MLVI (2.20, mod_lvdiag.c).
 * Gleiche Hookstellen (HLVF4/HPER2/HETA2/HETB2 = HLVF3/HPER/HETA/HETB mit Ziel MLVJ), gleiches DIAG-0-Verhalten
 * (bitgleich 2.10), dazu:
 *   - Laufzeit-Log: bei LOG=1 und DIAG 1..4 schreibt der GUI-Teil (HPER) je Neuaufbau (~1 s) vier Zeilen mit ALLEN
 *     Diagnosewerten per mod_log (MODC2 +4) in den Ring; je Ausloesung (Ausloesezaehler gestiegen) eine Zeile mit dem
 *     Stand des letzten Ticks davor (AE-Schnappschuss + Items) und den Items jetzt.
 *   - eigene Flush-Task (einmal lazy aus dem GUI-Teil angelegt, Prio 0x14, Stack 0x1000, Task-ID-Reserve wie MBOOT2):
 *     alle ~5 s neue Ring-Bytes per open(2)/seek/write/close an die Boot-Logdatei D:\MODLOG\MODLnnnn.TXT dieses
 *     Einschaltens anhaengen (MODC2 log_fnum), nur waehrend Standbild-LV (HPER tickt, f0 1/4/5), D: bereit+schreibbar,
 *     S1/S2 los, Zustandswort 0x12 zweimal 0;
 *     hoechstens FL_MAX Byte; jeder Treiberfehler schaltet den Flush dauerhaft ab.
 *   - Fokus-Laufzeit ueber den Mittelwert der tk_get_otm-Differenzen (Global Timer steht am Body); Private Timer nur
 *     gelesen und roh geloggt.
 *   - Displayzeilen <= 26 Zeichen (Feldbreite am Body), alle Zeilen ueber begrenzte Schreiber.
 *
 * Sprungtabelle @0x02B22000: +0 lvi_stub (HLVF4), +4 hper_stub (HPER2), +8 heta_stub (HETA2), +0xC hetb_stub (HETB2).
 * Registervertraege wie mod_lvdiag.c (heta/hetb sichern APSR). Freistehend: kein .data/.bss, Division nur udiv32.
 */
#include <stdint.h>
#include "mod_cfg2.h"

extern void     mod_log(const char *s);                                 /* 0x02AF2404 MODC2 +4 */
extern int32_t  mod_cfg_int(const char *key, int32_t def);              /* 0x02AF2408 MODC2 +8 */
extern uint32_t fw_malloc(uint32_t dummy, uint32_t size, uint32_t kind); /* 0x0270C56C */
extern uint32_t fw_find(uint32_t screen, uint32_t res);                 /* 0x026D60E8 */
extern void     fw_set_text(uint32_t w, const char *s);                 /* 0x0270B4BC */
extern uint32_t fw_set_get(uint32_t store, int id, int slot);           /* 0x02701EF4 */
extern uint32_t fw_lens_type(uint32_t cam);                             /* 0x026F5038 */
extern uint32_t fw_lv_low(uint32_t cam);                                /* 0x026F7214 */
extern int      fw_get_otm(uint32_t *systim);                           /* 0x024C4768 */
extern void     fw_dc_inval(uint32_t addr, uint32_t len);               /* 0x0272C734 */
extern void     fw_aeb_ctor(void *copy);                                /* 0x026EAD78 */
extern void     fw_aeb_copy(uint32_t src, void *copy, int lock);        /* 0x026EAEBC */
extern uint32_t fw_aeb_get(void *copy, int item);                       /* 0x026EB180 */
extern void     fw_aeb_dtor(void *copy);                                /* 0x026EB16C */
extern uint32_t fw_cam_mgr(void);                                       /* 0x024FBFE0 (Ausloesezaehler **(m+0x40)) */
extern int      fw_dly(int ms);                                         /* 0x0270BF34 tk_dly_tsk */
extern int      fw_cre_tsk(void *obj, int prio, int stksz);             /* 0x0270C034 */
extern int      fw_sta_tsk(void *obj);                                  /* 0x0270C044 */
extern int      fw_ref_tsk(int tid, void *pk);                          /* 0x024ACF90 */
extern int      fw_drv_idx(uint32_t fs, const char *path);              /* 0x026EFF28 */
extern int      fw_fs_ready(uint32_t fs, const char *drv);              /* 0x026F0CEC */
extern int      fw_fs_wrok(uint32_t fs, const char *drv);               /* 0x026F0D10 */
extern int      fw_fs_open(uint32_t fs, const char *path, uint32_t mode, uint32_t *h);  /* 0x026EFF48 */
extern int      fw_fs_seek(uint32_t fs, uint32_t h, uint32_t off, uint32_t wh);      /* 0x026F01C0 */
extern int      fw_fs_write(uint32_t fs, uint32_t h, const void *buf, uint32_t n);   /* 0x026F012C */
extern int      fw_fs_close(uint32_t fs, uint32_t h);                   /* 0x026F000C */
extern uint32_t fw_ison(uint32_t sw, uint32_t z);                       /* 0x026FF660 isOn(0 = S1, 1 = S2) */
extern uint32_t fw_stw(void);                                           /* 0x026EF63C Zustandswort-Store */
extern uint32_t fw_stw_get(uint32_t store, uint32_t id);                /* 0x026EF9D8 */

#define DRAM_LO      0x40000000u
#define DRAM_HI      0xC0000000u
#define ROM_LO       0x02000000u
#define ROM_HI       0x03000000u

#define LVJ_MAGIC    0x314A564Cu      /* "LVJ1" */
#define LVD_TRIES    8u
#define RES0         0x40u
#define RES1         0x44u
#define EV_MAX       768
#define DIAG_MAX     4

#define ID_CB        0x011020CBu
#define ID_CC        0x011020CCu
#define SCR_CAM      0xB4u
#define SCR_F0       0xF0u
#define SCR_F1       0xF1u
#define SCR_LOW      0x137u
#define SCR_RY       0x104u
#define SCR_RX       0x106u
#define LUPE_X       0x404095C4u
#define LUPE_Y       0x404095C8u
#define MGR_GUARD    0x4041D9E8u
#define MGR_LVS      0x4048471Cu
#define LVS_VT       0x02A5EAE4u
#define LVCNT        (0x4041DB28u + 0x44u)
#define PT_LOAD      0xF8100600u      /* A9 Private Timer: nur lesen */
#define PT_CNT       0xF8100604u
#define PT_CTRL      0xF8100608u
#define SET_PROF     0x2AC
#define SET_FOCAL    0x94
#define FONT_VT_OFF  0xCCu
#define TMAX_MS      15u
#define WIN          128
#define REBUILD      10u
#define DMAX         26u              /* Displayzeile (Body 2.20: Feld ~26 Zeichen, Ueberlauf ueberschreibt vorn) */
#define D2B          21u              /* Zeile 2 ohne " #nnn" */
#define LOGTXT       106u             /* mod_log: 9 Zeichen Zeit + Text + CR LF <= MOD_LOGLINE (120) */
#define TA_MAX       1024u            /* Mittelung Laufzeit: danach halbieren */

/* Task / Flush */
#define TK_PRIO      0x14             /* wie die Kartenschacht-Tasks (eigener fs-IO), review_lvlog M2 */
#define TK_STACK     0x1000
#define TK_MAXTSK    130
#define TK_RESERVE   16u
#define E_NOEXS      0xFFD60000u
#define FS_VT        0x02A62054u
#define APP_GRD      0x4040AA4Cu
#define APP_OBJ      0x4047C778u
#define APP_VT       0x02A6456Cu
#define FL_POLL_MS   1000
#define FL_EVERY_MS  5000u
#define FL_MAX       (256u * 1024u)   /* angehaengte Bytes je Einschalten */
#define FL_BUF       MOD_RING
#define STW_STORE_IMG 0x12u

#define RD32(a)    (*(volatile const uint32_t *)(uintptr_t)(a))
#define RD16(a)    ((uint32_t)*(volatile const uint16_t *)(uintptr_t)(a))
#define RD8(a)     ((uint32_t)*(volatile const uint8_t *)(uintptr_t)(a))
#define WR32(a, v) (*(volatile uint32_t *)(uintptr_t)(a) = (uint32_t)(v))
#define BARRIER()  __asm__ volatile("" ::: "memory")
#define DMB()      __asm__ volatile("dmb" ::: "memory")

/* Flush-Status (fl_st) */
#define FS_WAIT      0u               /* Boot-Flush noch nicht fertig / noch nicht aktiv */
#define FS_ON        'W'
#define FS_OFF       'X'              /* Treiberfehler: dauerhaft aus */
#define FS_NOBOOT    'N'              /* keine Boot-Logdatei (MODC2 log_st != 'O') */
#define FS_NOMEM     'A'
#define FS_FULL      'V'

typedef struct { uint32_t tv, av, sv, w, b, ok; } lvj_items;

typedef struct {
    uint32_t magic, self;             /* 0x00 */
    volatile int32_t diag, ev;        /* 0x08 */
    /* --- AE-Schnappschuss (nur AE-Teil schreibt), Layout wie MLVI --- */
    uint32_t ae_n[2];                 /* 0x10 */
    uint32_t ae_w, ae_h, ae_cnt;      /* 0x18 */
    int32_t  ae_mean, ae_tgt, ae_out; /* 0x24 */
    int32_t  ae_p98, ae_p50, ae_max, ae_vmax;  /* 0x30 */
    uint32_t ae_mode, ae_c184, ae_bad;         /* 0x40 */
    uint32_t ae_busy;                          /* 0x4C */
    /* --- GUI --- */
    uint32_t tick, hlvf, nb;                   /* 0x50 */
    uint32_t b_tick, b_hlvf, b_ms, b_ae0, b_ae1, b_lv;          /* 0x5C */
    uint32_t r_per10, r_hlvf10, r_ae0, r_ae1, r_lv;             /* 0x74 */
    uint32_t fm_v, fm_max, fm_riss, fm_ok, fm_why, fm_cx, fm_cy, fm_x, fm_y, fm_f0, fm_lvd;   /* 0x88 */
    uint32_t fm_tsum, fm_truns, fm_pt, fm_ptl, fm_ptc, fm_w, fm_h;                           /* 0xB4 */
    lvj_items it, pr_it;                       /* 0xD0 Items jetzt / beim letzten Tick */
    uint32_t prof, fidx, typ;                  /* 0x100 */
    int32_t  pr_mean, pr_tgt, pr_out, pr_p98;  /* 0x10C AE-Stand beim letzten Tick */
    uint32_t pr_ms, pr_ok;                     /* 0x11C */
    uint32_t sh_cnt, sh_ok, sh_n;              /* 0x124 Ausloesezaehler, gueltig, geloggte Ausloesungen */
    uint32_t lg_on, lg_n;                      /* 0x130 LOG=1, geloggte Zeilen */
    /* --- Task (Objekt muss ewig leben: hier im Zustand) --- */
    uint32_t tk_obj[4];                        /* 0x138 {vt, tid, prio, stksz} fuer 0x0270C034 */
    uint32_t tk_st, tk_free;                   /* 0x148 Status ('T' laeuft, 'R' Reserve, 'C' cre, 'S' sta), freie IDs */
    /* --- Flush (nur die Task schreibt) --- */
    uint32_t fl_st, fl_done, fl_size, fl_bytes, fl_lost, fl_n, fl_err, fl_buf, fl_fnum, fl_last, fl_prev12, fl_loops;
    uint32_t fl_def[4];                        /* aufgeschoben: Karte, Schreibschutz, S1/S2, Bild in Arbeit */
    uint32_t fl_logged;                        /* Stand der letzten LW-Zeile */
    uint32_t fl_ptick, fl_def4;                /* HPER-Tick bei der letzten Pruefung, aufgeschoben weil LV steht */
    uint32_t last_f0;                          /* f0 des letzten HPER-Ticks (GUI schreibt) */
    uint32_t ae_skip;
    uint16_t hist[64];
    char     l1[DMAX + 2], l2b[D2B + 3], l2[DMAX + 2], path[32];
} lvd_st;

_Static_assert(sizeof(lvd_st) % 4 == 0, "lvd_st");
_Static_assert(__builtin_offsetof(lvd_st, tick) == 0x50, "lvd_st tick");
_Static_assert(__builtin_offsetof(lvd_st, tk_obj) == 0x138, "tk_obj");

void     lvd_per(uint32_t scr);
int32_t  lvd_ae(uint32_t th, int32_t m, uint32_t path);
int32_t  lvi_diag(void);
uint32_t lvi_text(uint32_t scr, uint32_t cb, uint32_t cc);
void     lvj_task(void *obj);
void     lvj_nop(void);
extern const uint32_t lvj_vtab[3];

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

static int glyph_ok(uint32_t g)
{
    return g != 0 && (g & 3u) == 0 && ((g >= DRAM_LO && g < DRAM_HI) || (g >= ROM_LO && g < ROM_HI));
}

/* Text ins Widget, wenn anders; Zeichen ohne Glyph -> ' '/weg (wie MLVI) */
__attribute__((noinline))
static void txt_set(uint32_t w, const char *s)
{
    if (!ptr_ok(w, 0x2Cu))
        return;
    uint32_t vt = RD32(w);
    if ((vt & 3u) || vt < ROM_LO || vt >= ROM_HI)
        return;
    uint32_t fn = RD32(vt + FONT_VT_OFF);
    if ((fn & 3u) || fn < ROM_LO || fn >= ROM_HI)
        return;
    uint32_t font = ((uint32_t (*)(uint32_t))(uintptr_t)fn)(w);
    if (!ptr_ok(font, 0xCu))
        return;
    uint32_t tb = RD32(font + 4u), te = RD32(font + 8u);
    if (!ptr_ok(tb, 4u) || te < tb || te - tb > 0x400u || (te - tb) & 3u)
        return;
    uint32_t ng = (te - tb) >> 2;
    int sp_ok = ng > 0 && glyph_ok(RD32(tb));
    char buf[DMAX + 2];
    uint32_t n = 0;
    for (; *s && n < DMAX; s++) {
        uint32_t c = (uint8_t)*s;
        if (c >= 0x20u && c - 0x20u < ng && glyph_ok(RD32(tb + 4u * (c - 0x20u))))
            buf[n++] = (char)c;
        else if (sp_ok)
            buf[n++] = ' ';
    }
    buf[n] = 0;
    uint32_t wb0 = RD32(w + 0x24u), we = RD32(w + 0x28u);
    int same = ptr_ok(wb0, 4u) && we >= wb0 && (we - wb0) == 4u * n;
    for (uint32_t i = 0; same && i < n; i++)
        if (RD32(wb0 + 4u * i) != RD32(tb + 4u * ((uint8_t)buf[i] - 0x20u)))
            same = 0;
    if (!same)
        fw_set_text(w, buf);
}

/* ===================================================================================================================
 * GUI-Teil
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

static void log_line(lvd_st *s, const char *t)
{
    mod_log(t);
    s->lg_n++;
}

/* Zeile je Ausloesung: Stand beim letzten Tick davor + Items jetzt */
__attribute__((noinline))
static void shot_check(lvd_st *s)
{
    uint32_t v;
    if (!shot_read(&v)) {
        s->sh_ok = 0;
        return;
    }
    if (s->sh_ok && v != s->sh_cnt && s->pr_ok) {
        char t[LOGTXT + 2];
        WB(w, t, LOGTXT);
        ws(&w, "LS N"); wn(&w, v, 0xFFFFFFFFu);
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
        log_line(s, t);
        s->sh_n++;
    }
    s->sh_cnt = v;
    s->sh_ok = 1;
}

/* Freie Task-IDs wie MBOOT2 */
__attribute__((noinline))
static uint32_t free_tids(void)
{
    uint32_t pk[24], used = 0;
    for (int id = 1; id <= TK_MAXTSK; id++)
        if ((uint32_t)fw_ref_tsk(id, pk) != E_NOEXS) used++;
    if (used < 3u || used > (uint32_t)TK_MAXTSK) return 0;
    return (uint32_t)TK_MAXTSK - used;
}

/* Flush-Task einmal anlegen (GUI-Teil, nur mit LOG=1) */
__attribute__((noinline))
static void task_make(lvd_st *s)
{
    if (s->tk_st)
        return;
    s->tk_st = 'R';                                      /* vor dem Anlegen: hoechstens ein Versuch je Einschalten */
    s->tk_free = free_tids();
    if (s->tk_free < 1u + TK_RESERVE)
        return;
    s->tk_obj[0] = (uint32_t)(uintptr_t)lvj_vtab;
    s->tk_obj[1] = 0;
    s->tk_obj[2] = 0;
    s->tk_obj[3] = 0;
    s->tk_st = 'C';
    if (fw_cre_tsk(s->tk_obj, TK_PRIO, TK_STACK) <= 0 || (int32_t)s->tk_obj[1] <= 0)
        return;
    s->tk_st = 'S';
    if (fw_sta_tsk(s->tk_obj) != 1)
        return;
    s->tk_st = 'T';
}

/* vier Logzeilen mit allen Werten (GUI-Teil, je Neuaufbau) */
__attribute__((noinline))
static void log_all(lvd_st *s, uint32_t scr)
{
    char t[LOGTXT + 2];
    {
        WB(w, t, LOGTXT);
        ws(&w, "LA F"); wu(&w, s->r_ae0); ws(&w, " T"); wu(&w, s->r_ae1);
        ws(&w, " M"); wi(&w, s->ae_mean); ws(&w, " Z"); wi(&w, s->ae_tgt); ws(&w, " O"); wi(&w, s->ae_out);
        ws(&w, " E"); wi(&w, clamp_ev(s->ev));
        ws(&w, " H"); wi(&w, s->ae_p98); ws(&w, " L"); wi(&w, s->ae_p50);
        ws(&w, " X"); wi(&w, s->ae_max); ws(&w, " V"); wi(&w, s->ae_vmax);
        ws(&w, " G"); wu(&w, s->ae_w); wc(&w, 'x'); wu(&w, s->ae_h); ws(&w, " N"); wu(&w, s->ae_cnt);
        ws(&w, " D"); wu(&w, s->ae_mode); ws(&w, " C"); wu(&w, s->ae_c184);
        ws(&w, " B"); wu(&w, s->ae_bad); ws(&w, " K"); wu(&w, s->ae_skip);
        wz(&w);
        log_line(s, t);
    }
    {
        WB(w, t, LOGTXT);
        ws(&w, "LI");
        w_items(&w, &s->it);
        ws(&w, " PR"); wu(&w, s->prof); ws(&w, " SR"); wu(&w, s->fidx); ws(&w, " TY"); wu(&w, s->typ);
        ws(&w, " F"); wu(&w, RD8(scr + SCR_F0)); wc(&w, '/'); wu(&w, RD8(scr + SCR_F1));
        ws(&w, " S"); if (s->sh_ok) wn(&w, s->sh_cnt, 0xFFFFFFFFu); else wc(&w, '-');
        ws(&w, " HL"); w10(&w, s->r_hlvf10); ws(&w, " PE"); w10(&w, s->r_per10);
        ws(&w, " TK"); wc(&w, (char)(s->tk_st ? s->tk_st : '0')); wu(&w, s->tk_free);
        wz(&w);
        log_line(s, t);
    }
    {
        WB(w, t, LOGTXT);
        ws(&w, "LL");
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
        if (lvs) {
            ws(&w, " K");
            for (uint32_t i = 0; i < 16u; i++)
                wx(&w, RD8(lvs + 0x9C8Cu + i), 2);
        }
        wz(&w);
        log_line(s, t);
    }
    {
        WB(w, t, LOGTXT);
        ws(&w, "LF V"); wu(&w, s->fm_v); ws(&w, " X"); wu(&w, s->fm_max);
        ws(&w, " Y"); wc(&w, (char)(s->fm_why ? s->fm_why : '0')); wu(&w, s->fm_ok);
        ws(&w, " W"); wu(&w, s->fm_x); wc(&w, ','); wu(&w, s->fm_y);
        ws(&w, " G"); wu(&w, s->fm_w); wc(&w, 'x'); wu(&w, s->fm_h);
        ws(&w, " TA"); wu(&w, fm_us(s)); ws(&w, " N"); wu(&w, s->fm_truns);
        ws(&w, " PT"); wn(&w, s->fm_pt, 0xFFFFFFFFu); ws(&w, " PL"); wn(&w, s->fm_ptl, 0xFFFFFFFFu);
        ws(&w, " PC"); wx(&w, s->fm_ptc, 2);
        ws(&w, " R"); wu(&w, s->fm_riss); ws(&w, " D"); wu(&w, s->fm_lvd); ws(&w, " F"); wu(&w, s->fm_f0);
        wz(&w);
        log_line(s, t);
    }
}

static const char GLY1[] = "nnmm abc 0123456789";
static const char GLY2[] = "ABCDEFGHIJKLMNOPQRSTUVWXYZ";

/* Raten, Displayzeilen (<= 26 bzw. 21 Zeichen) und bei LOG=1 die Logzeilen; ~1/s */
__attribute__((noinline))
static void rebuild(lvd_st *s, uint32_t scr)
{
    uint32_t now = otm(), lvc = RD32(LVCNT);
    uint32_t dt = now - s->b_ms;
    if (s->nb && dt > 0 && dt < 100000u) {
        s->r_per10 = udiv32((s->tick - s->b_tick) * 10000u, dt);
        s->r_hlvf10 = udiv32((s->hlvf - s->b_hlvf) * 10000u, dt);
        s->r_ae0 = udiv32((s->ae_n[0] - s->b_ae0) * 1000u + dt / 2u, dt);
        s->r_ae1 = udiv32((s->ae_n[1] - s->b_ae1) * 1000u + dt / 2u, dt);
        s->r_lv = udiv32((lvc - s->b_lv) * 1000u + dt / 2u, dt);
    }
    s->b_ms = now; s->b_lv = lvc;
    s->b_tick = s->tick; s->b_hlvf = s->hlvf; s->b_ae0 = s->ae_n[0]; s->b_ae1 = s->ae_n[1];
    s->nb++;
    if (!s->lg_on)
        items_read(s, scr);                              /* mit LOG je Tick (lvd_per) */
    WB(w1, s->l1, DMAX);
    WB(w2, s->l2b, D2B);
    int32_t d = s->diag;
    if (d == 1) {
        ws(&w1, "M"); wi(&w1, s->ae_mean); ws(&w1, " Z"); wi(&w1, s->ae_tgt);
        ws(&w1, " E"); wi(&w1, clamp_ev(s->ev)); ws(&w1, " F"); wu(&w1, s->r_ae0); ws(&w1, " T"); wu(&w1, s->r_ae1);
        ws(&w2, "H"); wi(&w2, s->ae_p98); ws(&w2, " L"); wi(&w2, s->ae_p50); ws(&w2, " X"); wi(&w2, s->ae_max);
    } else if (d == 2) {
        if (s->it.ok) {
            ws(&w1, "TV"); wu(&w1, s->it.tv); ws(&w1, " AV"); wu(&w1, s->it.av); ws(&w1, " SV"); wu(&w1, s->it.sv);
            ws(&w1, " W"); wu(&w1, s->it.w); ws(&w1, " B"); wx(&w1, s->it.b, s->it.b > 0xFFu ? 4 : 2);
        } else {
            ws(&w1, "AE-");
        }
        ws(&w2, "PR"); wu(&w2, s->prof); ws(&w2, " SR"); wu(&w2, s->fidx); ws(&w2, " TY"); wu(&w2, s->typ);
        ws(&w2, " F"); wu(&w2, RD8(scr + SCR_F0)); wc(&w2, '/'); wu(&w2, RD8(scr + SCR_F1));
    } else if (d == 3) {
        uint32_t lvs = lvs_get(), P = lvs ? RD32(lvs + 0x94E0u) : 0;
        if (lvs && ptr_ok(P, 0x110u)) {
            wu(&w1, RD16(P + 6u)); wc(&w1, 'X'); wu(&w1, RD16(P + 8u));
            ws(&w1, " S"); wu(&w1, RD16(P + 0xAu)); ws(&w1, " B"); wu(&w1, RD16(P + 0xCu));
            ws(&w1, " I"); wu(&w1, RD32(lvs + 0x9B10u));
        } else {
            ws(&w1, lvs ? "P-" : "LVS-");
        }
        ws(&w2, "R"); wu(&w2, RD16(scr + SCR_RX)); wc(&w2, ','); wu(&w2, RD16(scr + SCR_RY));
        ws(&w2, " Z"); wu(&w2, RD16(LUPE_X)); wc(&w2, ','); wu(&w2, RD16(LUPE_Y));
    } else {
        if (s->fm_why && !s->fm_ok) {
            ws(&w1, "FM- "); wc(&w1, (char)s->fm_why);
        } else {
            ws(&w1, "FM"); wu(&w1, s->fm_v); ws(&w1, " X"); wu(&w1, s->fm_max);
            ws(&w1, " T"); wu(&w1, fm_us(s));
            if (s->fm_why) { wc(&w1, ' '); wc(&w1, (char)s->fm_why); }
        }
        ws(&w1, " R"); wu(&w1, s->fm_riss);
        ws(&w2, "HL"); w10(&w2, s->r_hlvf10); ws(&w2, " PE"); w10(&w2, s->r_per10); ws(&w2, " L"); wu(&w2, s->fm_lvd);
    }
    wz(&w1);
    wz(&w2);
    if (s->lg_on) {
        log_all(s, scr);
        task_make(s);
    }
}

/* Zeile 2 = Werte (<= 21) + " #nnn"; DIAG=1: in 3 von 20 Neuaufbauten Glyphentest in zwei Haelften */
static void line2(lvd_st *s)
{
    WB(w, s->l2, DMAX);
    if (s->diag == 1 && s->nb - (s->nb / 20u) * 20u < 3u) {
        ws(&w, (s->nb & 1u) ? GLY1 : GLY2);
    } else {
        ws(&w, s->l2b);
        ws(&w, " #");
        wu(&w, s->tick - (s->tick / 1000u) * 1000u);
    }
    wz(&w);
}

/* Stand dieses Ticks fuer die naechste Ausloesungszeile merken */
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

/* HPER (GUI-Task, ~11 Hz, r4 = LV-Screen) */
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
    s->lg_on = mod_cfg_int("LOG", 0) != 0;
    if (!ptr_ok(scr, 0x160u))
        return;
    uint32_t f0 = RD8(scr + SCR_F0);
    s->last_f0 = f0;                                     /* vor dem Tick: die Task sieht nie neuen Tick mit altem f0 */
    BARRIER();
    s->tick++;
    if (s->lg_on) {
        items_read(s, scr);
        shot_check(s);
    }
    if ((d == 4 || s->lg_on) && f0_show(f0))
        fm_step(s, scr, f0);
    if (s->nb == 0 || s->tick - s->b_tick >= REBUILD)
        rebuild(s, scr);
    line2(s);
    if (f0_show(f0)) {
        txt_set(fw_find(scr, ID_CB), s->l1);
        txt_set(fw_find(scr, ID_CC), s->l2);
    }
    if (s->lg_on)
        pre_save(s);
}

__attribute__((noinline))
int32_t lvi_diag(void)
{
    int32_t d = diag_ini();
    lvd_st *s = st_peek();
    if (d && !s)
        s = st_make();
    if (s) {
        s->diag = d;
        if (d) {
            s->ev = clamp_ev(mod_cfg_int("DIAGEV", 0));
            s->hlvf++;
        }
    }
    return d;
}

__attribute__((noinline))
uint32_t lvi_text(uint32_t scr, uint32_t cb, uint32_t cc)
{
    lvd_st *s = st_peek();
    if (!s || !ptr_ok(scr, 0x160u) || !ptr_ok(cb, 0x2Cu) || !ptr_ok(cc, 0x2Cu))
        return 0;
    uint32_t f0 = RD8(scr + SCR_F0), f1 = RD8(scr + SCR_F1);
    if (!(((f0 == 1u || f0 == 5u) && f1 == 0) || f0 == 4u))
        return 0;
    if (s->nb == 0)
        rebuild(s, scr);
    line2(s);
    txt_set(cb, s->l1);
    txt_set(cc, s->l2);
    uint32_t cam = RD32(scr + SCR_CAM);
    uint32_t low = (ptr_ok(cam, 0x3Cu) && fw_lv_low(cam)) || RD8(scr + SCR_LOW) == 1u;
    return 3u | (low ? 4u : 0u);
}

/* ===================================================================================================================
 * Flush-Task (Prio 0x14): Ring -> Boot-Logdatei dieses Einschaltens anhaengen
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

static void fl_path(lvd_st *s, uint32_t num)
{
    WB(w, s->path, 30);
    ws(&w, "D:\\MODLOG\\MODL");
    wc(&w, (char)('0' + num / 1000u));
    wc(&w, (char)('0' + (num / 100u) % 10u));
    wc(&w, (char)('0' + (num / 10u) % 10u));
    wc(&w, (char)('0' + num % 10u));
    ws(&w, ".TXT");
    wz(&w);
}

static void fl_fail(lvd_st *s, uint32_t fs, char why)
{
    s->fl_err = (uint32_t)(uint8_t)why | (uint32_t)RD8(fs + 0x20u) << 8;
    s->fl_st = FS_OFF;
}

/* Statuszeile in den Ring (bei Zustandswechsel und alle 12 Flushes) */
static void fl_report(lvd_st *s)
{
    char t[LOGTXT + 2];
    WB(w, t, LOGTXT);
    ws(&w, "LW "); wc(&w, (char)(s->fl_st ? s->fl_st : '0'));
    ws(&w, " F"); wu(&w, s->fl_fnum); ws(&w, " N"); wu(&w, s->fl_n);
    ws(&w, " B"); wn(&w, s->fl_bytes, 0xFFFFFFFFu); ws(&w, " Z"); wn(&w, s->fl_size, 0xFFFFFFFFu);
    ws(&w, " V"); wu(&w, s->fl_lost);
    ws(&w, " A"); wu(&w, s->fl_def[0]); wc(&w, '/'); wu(&w, s->fl_def[1]); wc(&w, '/'); wu(&w, s->fl_def[2]);
    wc(&w, '/'); wu(&w, s->fl_def[3]);
    wc(&w, '/'); wu(&w, s->fl_def4);
    ws(&w, " E"); wx(&w, s->fl_err, 4);
    wz(&w);
    mod_log(t);
}

/* Ring [fl_done, head) lockfrei kopieren; ueberschriebene Anfangsbytes verwerfen -> Laenge */
__attribute__((noinline))
static uint32_t fl_copy(lvd_st *s, uint32_t b, uint32_t *headp)
{
    uint32_t from = s->fl_done, h1 = RD32(b + __builtin_offsetof(mod_blk, log_head));
    if (h1 - from > MOD_RING) {
        s->fl_lost += h1 - from - MOD_RING;
        from = h1 - MOD_RING;
    }
    uint32_t n = h1 - from;
    uint8_t *dst = (uint8_t *)(uintptr_t)s->fl_buf;
    uint32_t ring = b + __builtin_offsetof(mod_blk, ring);
    for (uint32_t i = 0; i < n; i++)
        dst[i] = (uint8_t)RD8(ring + ((from + i) & (MOD_RING - 1u)));
    DMB();
    uint32_t h2 = RD32(b + __builtin_offsetof(mod_blk, log_head));
    uint32_t skip = 0;
    if (h2 - from > MOD_RING) {                          /* waehrend des Kopierens ueberschrieben */
        skip = h2 - from - MOD_RING;
        if (skip > n) skip = n;
        s->fl_lost += skip;
    }
    *headp = h1;
    if (skip) {
        for (uint32_t i = 0; i + skip < n; i++)
            dst[i] = dst[i + skip];
    }
    return n - skip;
}

__attribute__((noinline))
static void fl_step(lvd_st *s)
{
    if (s->fl_st == FS_OFF || s->fl_st == FS_NOBOOT || s->fl_st == FS_NOMEM || s->fl_st == FS_FULL)
        return;
    uint32_t b = blk_get();
    if (!b || !s->lg_on)
        return;
    uint32_t now = otm();
    /* Zustandswort 0x12 (StoreImage) bei jedem Durchlauf, damit "zweimal 0" aufeinanderfolgende Sekunden meint */
    uint32_t st12 = fw_stw_get(fw_stw(), STW_STORE_IMG), was12 = s->fl_prev12;
    s->fl_prev12 = st12 ? 1u : 0u;
    s->fl_loops++;
    if (s->fl_st == FS_WAIT) {
        uint32_t ls = RD32(b + __builtin_offsetof(mod_blk, log_st)) & 0xFFu;
        if (ls == 0)
            return;                                      /* Boot-Flush laeuft noch */
        uint32_t num = RD32(b + __builtin_offsetof(mod_blk, log_fnum));
        if (ls != 'O' || num == 0 || num > MOD_MAXNUM) {
            s->fl_st = FS_NOBOOT;
            s->fl_err = ls;
            fl_report(s);
            return;
        }
        uint32_t p = fw_malloc(0, FL_BUF, 0);
        if (!ptr_ok(p, FL_BUF)) {
            s->fl_st = FS_NOMEM;
            fl_report(s);
            return;
        }
        s->fl_buf = p;
        s->fl_fnum = num;
        fl_path(s, num);
        uint32_t done = RD32(b + __builtin_offsetof(mod_blk, log_done));
        s->fl_done = done;
        s->fl_size = done > MOD_RING ? MOD_RING : done;  /* Boot-Flush schrieb [max(0, head-RING), head) */
        s->fl_last = now;
        s->fl_st = FS_ON;
        fl_report(s);
        return;
    }
    /* review_lvlog H1: nur waehrend Standbild-LV (HPER tickt seit der letzten Pruefung, letzter Tick f0 1/4/5) */
    uint32_t tk = s->tick, lv = tk != s->fl_ptick && f0_show(s->last_f0);
    s->fl_ptick = tk;
    if (now - s->fl_last < FL_EVERY_MS)
        return;
    if (RD32(b + __builtin_offsetof(mod_blk, log_head)) == s->fl_done)
        return;
    if (!lv) { s->fl_def4++; return; }
    uint32_t fs = get_fs();
    if (!fs || !drv_d(fs) || !fw_fs_ready(fs, "D:")) { s->fl_def[0]++; return; }
    if (!fw_fs_wrok(fs, "D:")) { s->fl_def[1]++; return; }
    if (fw_ison(0, 0) || fw_ison(1, 0)) { s->fl_def[2]++; return; }
    if (st12 || was12) { s->fl_def[3]++; return; }
    uint32_t head;
    uint32_t n = fl_copy(s, b, &head);
    int full = 0;
    if (s->fl_bytes + n >= FL_MAX) {
        n = FL_MAX - s->fl_bytes;
        full = 1;
    }
    uint32_t h = 0;
    if (!fw_fs_open(fs, s->path, 2, &h) || !h) {
        if (h) fw_fs_close(fs, h);
        fl_fail(s, fs, 'A');
        fl_report(s);
        return;
    }
    /* seek whence 0 = absolut; der FAT-Treiber klemmt das Ziel auf die Dateigroesse (zu grosse fl_size -> EOF) und
     * liefert immer 1 (Fehler nicht erkennbar), exFAT liefert 0 bei Fehler (review_lvlog M1) */
    if (fw_fs_seek(fs, h, s->fl_size, 0) != 1) {
        fw_fs_close(fs, h);
        fl_fail(s, fs, 'S');
        fl_report(s);
        return;
    }
    int ok = n == 0 || fw_fs_write(fs, h, (const void *)(uintptr_t)s->fl_buf, n) != 0;
    int cl = fw_fs_close(fs, h) != 0;
    s->fl_done = head;
    s->fl_last = now;
    s->fl_n++;
    if (!ok || !cl) {
        fl_fail(s, fs, ok ? 'C' : 'B');
        fl_report(s);
        return;
    }
    s->fl_size += n;
    s->fl_bytes += n;
    if (full) {
        s->fl_st = FS_FULL;
        fl_report(s);
        return;
    }
    if (s->fl_n - s->fl_logged >= 12u) {
        s->fl_logged = s->fl_n;
        fl_report(s);
    }
}

/* Task-Einsprung (0x0270c1dc ruft obj->vt[2](obj)); nie beenden */
__attribute__((noinline))
void lvj_task(void *obj)
{
    (void)obj;
    for (;;) {
        fw_dly(FL_POLL_MS);
        lvd_st *s = st_peek();
        if (s)
            fl_step(s);
    }
}

__attribute__((section(".rodata.lvj_vtab")))
const uint32_t lvj_vtab[3] = { (uint32_t)(uintptr_t)lvj_nop, (uint32_t)(uintptr_t)lvj_nop, (uint32_t)(uintptr_t)lvj_task };

/* Huellen (Builder: bytegenau == LVJ_VENEER) */
__asm__(".section .text.lvd_entry,\"ax\",%progbits\n"
        ".arm\n"
        ".global lvd_entry\n"
        "lvd_entry:\n"
        "    b     lvi_stub\n"
        "    b     hper_stub\n"
        "    b     heta_stub\n"
        "    b     hetb_stub\n"
        "lvi_stub:\n"
        "    push  {r0, r1, r2, r3, ip, lr}\n"
        "    mrs   r0, apsr\n"
        "    push  {r0, r1}\n"
        "    bl    lvi_diag\n"
        "    cmp   r0, #0\n"
        "    pop   {r0, r1}\n"
        "    bne   1f\n"
        "    msr   apsr_nzcvq, r0\n"
        "    pop   {r0, r1, r2, r3, ip, lr}\n"
        "    b     fw_lvf_stub\n"
        "1:\n"
        "    pop   {r0, r1, r2, r3, ip, lr}\n"
        "    mov   r0, r6\n"
        "    mov   r1, r8\n"
        "    mov   r2, r9\n"
        "    bl    lvi_text\n"
        "    and   r1, r0, #1\n"
        "    str   r1, [sp, #0x28]\n"
        "    ubfx  r5, r0, #1, #1\n"
        "    ubfx  r7, r0, #2, #1\n"
        "    mov   r11, r7\n"
        "    mvn   r1, #95\n"
        "    rsb   r2, r7, #0\n"
        "    and   r4, r1, r2\n"
        "    mov   r10, r4\n"
        "    b     fw_lv_ret\n"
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
        ".global lvj_nop\n"
        "lvj_nop:\n"
        "    bx    lr\n"
        ".text\n");
