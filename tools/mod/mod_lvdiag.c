/*
 * mod_lvdiag.c — Blob MLVI (Stufe 2.20 "lvdiag", notes/stage_lvdiag.md, Bauplan notes/feas_lv_meter_ettr.md A-D):
 * Diagnose-Anzeige im Live View, KEIN Datei-IO, kein mod_log, kein Setting. Schalter nur per MODCFG.INI:
 *     DIAG   = 0 | 1..4   (0, fehlend, ohne INI oder ausserhalb 1..4: alles wie 2.10)
 *     DIAGEV = n          (1/256 EV, auf +-768 geklemmt, positiv = heller; wirkt nur bei DIAG != 0)
 *
 * Sprungtabelle @0x02B20000 (Builder prueft die Huellen bytegenau gegen LVD_VENEER in build_stage_lvdiag.py):
 *   +0x0  b lvi_stub   <- HLVF3 0x0230CDDC `beq` (FUN_0230cd88, Nicht-Debug-Zweig; ersetzt HLVF2)
 *   +0x4  b hper_stub  <- HPER  0x023186C4 `bl` statt `ldr r0,[r4,#0x158]` (LV-Periodik FUN_0231857c, GUI-Task)
 *   +0x8  b heta_stub  <- HETA  0x024BF3F8 `bl` statt `mov r1,r0` (FUN_024bf134 nach FUN_024d760c, AE voll)
 *   +0xC  b hetb_stub  <- HETB  0x024BF9FC `bl` statt `movw r1,#0x6c68` (FUN_024bf90c nach FUN_024d7cb4, AE Nachf.)
 *
 * lvi_stub: sichert r0-r3/ip/lr + APSR, lvi_diag() liest DIAG. 0 -> alles zurueck, `b lvf_stub` (C5C4, bisheriges
 *   Ziel von HLVF2) mit bitgleichen Registern. Sonst lvi_text(r6 Screen, r8 Feld 0x011020cb, sb Feld 0x011020cc) ->
 *   Bits b0 cb zeigen ([sp+0x28]), b1 cc zeigen (r5), b2 tief (r7 = fp = 1, r4 = sl = -96); weiter bei 0x0230cee4
 *   (Firmware schiebt cb bei r5 != 0 selbst um 48 px hoch). Registervertrag feas A5.
 * hper_stub: sichert r0-r3/ip/lr + APSR, lvd_per(r4 = LV-Screen), stellt alles her, fuehrt `ldr r0,[r4,#0x158]` aus.
 * heta/hetb_stub: r0 = lvd_ae(r4 = AE-Objekt, r0 = Mittel, Pfad); danach die Originalinstruktion. APSR (NZCVQ) wird
 *   gesichert und wiederhergestellt; zerstoert r2/r3/ip (Builder belegt per Capstone: bis zum naechsten bl nicht gelesen).
 *
 * Zustand: einmaliges Firmware-Malloc (0x0270C56C, Pool wie die anderen Blobs) aus dem GUI-Teil, erst nach voll-
 * staendiger Initialisierung als Zeiger im MODC2-Block res[0] (+0x40) veroeffentlicht; res[1] (+0x44) = Malloc-Versuche
 * (max. LVD_TRIES). Nie freigegeben. Ohne MODC2-Block (keine INI) gibt es keinen Zustand -> AE-Teil reicht durch.
 * AE-Teil: keine Firmware-Aufrufe, kein mod_cfg, nur Lesen des Zustands (Magic/self) + Schnappschuss-Schreiben,
 * Histogramm 64 x u16 im Zustand (auf dem Stack waeren es mit Registern > 160 B), Merker ae_busy gegen einen zweiten
 * verdraengenden Aufrufer (dann nur ae_skip++). Builder misst den Stack (<= 160 B inkl. Huelle).
 * GUI-Teil (HLVF3/HPER, beide GUI-Task): liest DIAG/DIAGEV und schreibt sie als Worte in den Zustand; Widget-Zeiger
 * werden nie gemerkt (HPER holt sie jedes Mal wie FUN_0230cd88 per FUN_026d60e8(Screen, ID)).
 * Text: nur Zeichen, deren Glyph-Slot im Font des Widgets existiert und != 0 ist (sonst ' ' bzw. weggelassen):
 * der Renderer 0x0270B700 dereferenziert den Slot ungeprueft (review_fd3_round4 NIEDRIG-1). FUN_0270b4bc nur, wenn
 * der Glyph-Vektor des Widgets nicht schon genau diesen Text enthaelt.
 *
 * Freistehend: kein .data/.bss, keine Division ausser udiv32 (Schleife), keine Floats.
 */
#include <stdint.h>
#include "mod_cfg2.h"

extern int32_t  mod_cfg_int(const char *key, int32_t def);              /* 0x02AF2408 MODC2 +8 */
extern uint32_t fw_malloc(uint32_t dummy, uint32_t size, uint32_t kind); /* 0x0270C56C */
extern uint32_t fw_find(uint32_t screen, uint32_t res);                 /* 0x026D60E8 Kind-Widget per ID */
extern void     fw_set_text(uint32_t w, const char *s);                 /* 0x0270B4BC */
extern uint32_t fw_set_get(uint32_t store, int id, int slot);           /* 0x02701EF4 */
extern uint32_t fw_lens_type(uint32_t cam);                             /* 0x026F5038 */
extern uint32_t fw_lv_low(uint32_t cam);                                /* 0x026F7214 Setting 0x8d == 1 */
extern int      fw_get_otm(uint32_t *systim);                           /* 0x024C4768 tk_get_otm {hi, lo} ms */
extern void     fw_dc_inval(uint32_t addr, uint32_t len);               /* 0x0272C734 L1 clean+invalidate */
extern void     fw_aeb_ctor(void *copy);                                /* 0x026EAD78 AE-Block-Kopie anlegen */
extern void     fw_aeb_copy(uint32_t src, void *copy, int lock);        /* 0x026EAEBC Kopie aus cam+0x30 */
extern uint32_t fw_aeb_get(void *copy, int item);                       /* 0x026EB180 Item lesen */
extern void     fw_aeb_dtor(void *copy);                                /* 0x026EB16C */

#define DRAM_LO      0x40000000u
#define DRAM_HI      0xC0000000u
#define ROM_LO       0x02000000u
#define ROM_HI       0x03000000u

#define LVD_MAGIC    0x3144564Cu      /* "LVD1" */
#define LVD_TRIES    8u
#define RES0         0x40u            /* mod_blk.res[0]: Zustandszeiger */
#define RES1         0x44u            /* mod_blk.res[1]: Malloc-Versuche */
#define EV_MAX       768
#define DIAG_MAX     4

#define ID_CB        0x011020CBu      /* Zeile 1 (FUN_0230cd88 r8) */
#define ID_CC        0x011020CCu      /* Zeile 2 (FUN_0230cd88 sb) */
#define SCR_CAM      0xB4u            /* FUN_026da5e4 */
#define SCR_F0       0xF0u
#define SCR_F1       0xF1u
#define SCR_LOW      0x137u
#define SCR_RY       0x104u           /* Rahmen linke obere Ecke y (u16, 720x480) */
#define SCR_RX       0x106u
#define LUPE_X       0x404095C4u      /* Lupenmitte MF (720x480) */
#define LUPE_Y       0x404095C8u
#define MGR_GUARD    0x4041D9E8u
#define MGR_LVS      0x4048471Cu
#define LVS_VT       0x02A5EAE4u
#define LVCNT        (0x4041DB28u + 0x44u)
#define GTIMER       0xF8100200u      /* Global Timer, Zaehler lo */
#define SET_PROF     0x2AC
#define SET_FOCAL    0x94
#define FONT_VT_OFF  0xCCu
#define TMAX_MS      15u              /* Riss-Schutz: Messung <= 15 ms */
#define WIN          128              /* Fensterkante (Ring-Pixel) */
#define REBUILD      10u              /* Werte-Zeilen alle 10 Ticks (~0,9 s bei 10,9 Hz) */
#define LMAX         52u

#define RD32(a)    (*(volatile const uint32_t *)(uintptr_t)(a))
#define RD16(a)    ((uint32_t)*(volatile const uint16_t *)(uintptr_t)(a))
#define RD8(a)     ((uint32_t)*(volatile const uint8_t *)(uintptr_t)(a))
#define WR32(a, v) (*(volatile uint32_t *)(uintptr_t)(a) = (uint32_t)(v))
#define BARRIER()  __asm__ volatile("" ::: "memory")
#define DMB()      __asm__ volatile("dmb" ::: "memory")

typedef struct {
    uint32_t magic, self;             /* 0x00 */
    volatile int32_t diag, ev;        /* 0x08 vom GUI-Teil geschrieben, vom AE-Teil gelesen */
    /* --- AE-Schnappschuss (nur AE-Teil schreibt) --- */
    uint32_t ae_n[2];                 /* 0x10 Aufrufe voll / Nachfuehrung */
    uint32_t ae_w, ae_h, ae_cnt;      /* 0x18 Blockraster und ausgewertete Bloecke */
    int32_t  ae_mean, ae_tgt, ae_out; /* 0x24 Mittel (r0), Ziel this+0x6c6c, Rueckgabe */
    int32_t  ae_p98, ae_p50, ae_max, ae_vmax;  /* 0x30 this+0x16d0 (0..4095 geklemmt; max roh), max this+0x50 */
    uint32_t ae_mode, ae_c184, ae_bad;         /* 0x40 [[this+0xc]+4], [[this+0xc]+0x184], Zeigerfehler */
    uint32_t ae_busy;                          /* 0x4C Histogramm in Arbeit (zweiter AE-Aufrufer -> ae_skip) */
    /* --- GUI --- */
    uint32_t tick, hlvf, nb;          /* 0x50 HPER-Ticks, HLVF3-Aufrufe (DIAG != 0), Neuaufbauten */
    uint32_t b_tick, b_hlvf, b_ms, b_gt, b_ae0, b_ae1, b_lv;   /* Stand beim letzten Neuaufbau */
    uint32_t r_per10, r_hlvf10, r_ae0, r_ae1, r_lv, gt_ms;     /* Raten (x10 bzw. /s), Global-Timer-Takte je ms */
    uint32_t fm_v, fm_max, fm_gt, fm_riss, fm_ok, fm_why, fm_cx, fm_cy, fm_x, fm_y, fm_f0, fm_lvd;
    uint32_t ae_skip;
    uint16_t hist[64];                /* nur AE-Teil (Arbeitsspeicher statt Stack, Stack-Grenze 160 B) */
    char     l1[LMAX], l2b[LMAX], l2[LMAX + 8];
} lvd_st;

_Static_assert(sizeof(lvd_st) % 4 == 0, "lvd_st");
_Static_assert(__builtin_offsetof(lvd_st, tick) == 0x50, "lvd_st tick");

void    lvd_per(uint32_t scr);
int32_t lvd_ae(uint32_t th, int32_t m, uint32_t path);
int32_t lvi_diag(void);
uint32_t lvi_text(uint32_t scr, uint32_t cb, uint32_t cc);

static int ptr_ok(uint32_t p, uint32_t span)
{
    return (p & 3u) == 0 && p >= DRAM_LO && p < DRAM_HI && span <= DRAM_HI - p;
}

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

/* MODC2-Block wie mod_aisolbl.c slot_get (Anker-Magic, Zeiger, Kopf) -> Blockadresse oder 0 */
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

/* Zustand nur lesen (AE- und GUI-Teil): Block + res[0] + Magic/self */
static lvd_st *st_peek(void)
{
    uint32_t b = blk_get();
    if (!b)
        return 0;
    uint32_t p = RD32(b + RES0);
    if (!ptr_ok(p, sizeof(lvd_st)) || RD32(p) != LVD_MAGIC || RD32(p + 4) != p)
        return 0;
    return (lvd_st *)(uintptr_t)p;
}

/* Nur GUI-Teil: anlegen, wenn noetig (hoechstens LVD_TRIES Malloc-Versuche je Einschalten) */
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
    WR32(p, LVD_MAGIC);
    BARRIER();
    WR32(b + RES0, p);                                   /* erst jetzt sichtbar fuer den AE-Teil */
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
 * AE-Teil (Task des AE-Service): keine Firmware-Aufrufe, Stack klein
 */
#define AE_HIST 64u

__attribute__((noinline))
static uint32_t pct_pick(uint32_t a, uint32_t n, uint32_t k, uint16_t *h)
{
    /* k-kleinster Wert (1-basiert) der auf 0..4095 geklemmten Werte: Grobklasse v>>6, dann exakt in der Klasse */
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
    if (s->ae_busy) {                                    /* nur bei einem zweiten, verdraengenden AE-Aufrufer */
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
 * Text
 */
static char *pt(char *o, const char *s)
{
    while (*s) *o++ = *s++;
    return o;
}

/* Zahlen hoechstens 6 Ziffern (review_lvdiag M1): Werte > NUM_MAX werden auf NUM_MAX geklemmt */
#define NUM_MAX 999999u

static char *pu(char *o, uint32_t v)
{
    static const uint32_t P[6] = { 100000u, 10000u, 1000u, 100u, 10u, 1u };
    int st = 0;
    if (v > NUM_MAX) v = NUM_MAX;
    for (int i = 0; i < 6; i++) {
        uint32_t d = 0;
        while (v >= P[i]) { v -= P[i]; d++; }
        if (d || st || i == 5) { *o++ = (char)('0' + d); st = 1; }
    }
    return o;
}

static char *ps(char *o, int32_t v)
{
    if (v < 0) { *o++ = '-'; return pu(o, 0u - (uint32_t)v); }
    return pu(o, (uint32_t)v);
}

static char *px(char *o, uint32_t v, int nd)
{
    for (int i = nd - 1; i >= 0; i--) {
        uint32_t d = (v >> (4 * i)) & 15u;
        *o++ = (char)(d < 10 ? '0' + d : 'A' + d - 10);
    }
    return o;
}

static char *p10(char *o, uint32_t v10)                  /* Zehntel -> "X.Y" */
{
    uint32_t q = v10 / 10u;                              /* Konstante: Multiplikation, kein Bibliotheksaufruf */
    o = pu(o, q);
    *o++ = '.';
    *o++ = (char)('0' + (v10 - q * 10u));
    return o;
}

static int glyph_ok(uint32_t g)
{
    return g != 0 && (g & 3u) == 0 && ((g >= DRAM_LO && g < DRAM_HI) || (g >= ROM_LO && g < ROM_HI));
}

/* Text ins Widget, wenn anders (FUN_0270b4bc setzt dann selbst das Dirty-Byte). Zeichen ohne Glyph -> ' '/weg. */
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
    uint32_t font = ((uint32_t (*)(uint32_t))(uintptr_t)fn)(w);   /* wie FUN_0270b4bc je Zeichen */
    if (!ptr_ok(font, 0xCu))
        return;
    uint32_t tb = RD32(font + 4u), te = RD32(font + 8u);
    if (!ptr_ok(tb, 4u) || te < tb || te - tb > 0x400u || (te - tb) & 3u)
        return;
    uint32_t ng = (te - tb) >> 2;
    int sp_ok = ng > 0 && glyph_ok(RD32(tb));
    char buf[LMAX + 8];
    uint32_t n = 0;
    for (; *s && n < LMAX + 7u; s++) {
        uint32_t c = (uint8_t)*s;
        if (c >= 0x20u && c - 0x20u < ng && glyph_ok(RD32(tb + 4u * (c - 0x20u))))
            buf[n++] = (char)c;
        else if (sp_ok)
            buf[n++] = ' ';
    }
    buf[n] = 0;
    uint32_t wb = RD32(w + 0x24u), we = RD32(w + 0x28u);
    int same = ptr_ok(wb, 4u) && we >= wb && (we - wb) == 4u * n;
    for (uint32_t i = 0; same && i < n; i++)
        if (RD32(wb + 4u * i) != RD32(tb + 4u * ((uint8_t)buf[i] - 0x20u)))
            same = 0;
    if (!same)
        fw_set_text(w, buf);
}

/* ===================================================================================================================
 * GUI-Teil: Messungen und Zeilen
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

/* Fokus-Kern: Summe |Laplace| (4-Nachbarn, Abstand 1) auf jedem 2. Pixel jeder 2. Zeile eines 128x128-Fensters,
 * normiert auf die Summe Y. Rueckgabe 0 = ok, sonst Grund. */
__attribute__((noinline))
static uint32_t fm_kernel(uint32_t img, uint32_t stride, uint32_t x0, uint32_t y0, uint32_t *sl, uint32_t *sy)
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
    return 0;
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
    for (uint32_t y = y0 - 1u; y <= y0 + WIN; y++) {     /* Fenster + 1 Pixel Rand, nie vor buf */
        uint32_t a = img + y * stride + x0 - 1u, e = a + WIN + 2u, a0 = a & ~31u;
        if (a0 < buf) a0 += 32u;
        if (e > a0) fw_dc_inval(a0, e - a0);
    }
    uint32_t g0 = RD32(GTIMER), sl, sy;
    fm_kernel(img, stride, x0, y0, &sl, &sy);
    uint32_t g1 = RD32(GTIMER);
    DMB();
    uint32_t i1 = RD32(lvs + 0x9B10u), b1 = RD32(slot), t1 = otm();
    s->fm_lvd = RD32(LVCNT) - c0;
    if (i1 > 3u || ((i1 - i0) & 3u) > 1u || b1 != buf || t1 - t0 > TMAX_MS) {
        s->fm_riss++;
        s->fm_why = 'R';
        return;
    }
    if (sl > 4294000u) sl = 4294000u;
    uint32_t v = udiv32(sl * 1000u, sy + 1u);
    uint32_t dx = X > s->fm_x ? X - s->fm_x : s->fm_x - X, dy = Y > s->fm_y ? Y - s->fm_y : s->fm_y - Y;
    if (!s->fm_ok || f0 != s->fm_f0 || dx > WIN / 4 || dy > WIN / 4)
        s->fm_max = v;                                   /* Fenster/Lupe gewechselt: Max-Merker neu */
    else if (v > s->fm_max)
        s->fm_max = v;
    s->fm_v = v;
    s->fm_x = X;
    s->fm_y = Y;
    s->fm_f0 = f0;
    s->fm_gt = g1 - g0;
    s->fm_ok = 1;
    s->fm_why = 0;
}

static const char GLYPHS[] = "nnmm abc 0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ";

__attribute__((noinline))
static void view_items(lvd_st *s, uint32_t scr, char *o1, char *o2)
{
    uint32_t cam = RD32(scr + SCR_CAM);
    if (!ptr_ok(cam, 0x3Cu)) {
        pt(o1, " CAM-")[0] = 0;
        o2[0] = 0;
        return;
    }
    uint32_t src = RD32(cam + 0x30u);
    if (ptr_ok(src, 0x30u)) {
        uint32_t copy[0x38 / 4];                         /* Firmware-Kopie 0x34 B (FUN_026f968c sp+0) */
        fw_aeb_ctor(copy);
        fw_aeb_copy(src, copy, 0);
        uint32_t tv = fw_aeb_get(copy, 4), av = fw_aeb_get(copy, 5), sv = fw_aeb_get(copy, 6);
        uint32_t wa = fw_aeb_get(copy, 0x12), bv = fw_aeb_get(copy, 0x1E);
        fw_aeb_dtor(copy);
        o1 = pt(o1, " TV"); o1 = pu(o1, tv & 0xFFu);
        o1 = pt(o1, " AV"); o1 = pu(o1, av & 0xFFu);
        o1 = pt(o1, " SV"); o1 = pu(o1, sv & 0xFFu);
        o1 = pt(o1, " W"); o1 = pu(o1, wa & 0xFFu);
        o1 = pt(o1, " B"); o1 = px(o1, bv & 0xFFFFu, 4);
    } else {
        o1 = pt(o1, " AE-");
    }
    *o1 = 0;
    uint32_t st = RD32(cam + 0xCu);
    uint32_t prof = ptr_ok(st, 4u) ? fw_set_get(st, SET_PROF, 0) & 0xFFu : 0xFFu;
    uint32_t idx = ptr_ok(st, 4u) ? fw_set_get(st, SET_FOCAL, 0xFF) & 0xFFu : 0xFFu;
    uint32_t typ = fw_lens_type(cam) & 0xFFu;
    o2 = pt(o2, "PR"); o2 = pu(o2, prof);
    o2 = pt(o2, " SR"); o2 = pu(o2, idx);
    o2 = pt(o2, " TY"); o2 = pu(o2, typ);
    o2 = pt(o2, " F"); o2 = pu(o2, RD8(scr + SCR_F0));
    *o2++ = '/'; o2 = pu(o2, RD8(scr + SCR_F1));
    *o2 = 0;
    (void)s;
}

__attribute__((noinline))
static void view_lvs(lvd_st *s, uint32_t scr, char *o1, char *o2)
{
    uint32_t lvs = lvs_get();
    if (!lvs) {
        pt(o1, " LVS-")[0] = 0;
    } else {
        uint32_t P = RD32(lvs + 0x94E0u);
        if (ptr_ok(P, 0x110u)) {
            *o1++ = ' '; o1 = pu(o1, RD16(P + 6u)); *o1++ = 'X'; o1 = pu(o1, RD16(P + 8u));
            o1 = pt(o1, " S"); o1 = pu(o1, RD16(P + 0xAu));
            o1 = pt(o1, " B"); o1 = pu(o1, RD16(P + 0xCu));
        } else {
            o1 = pt(o1, " P-");
        }
        o1 = pt(o1, " M"); o1 = px(o1, RD8(lvs + 0x9D7Cu), 2);
        o1 = pt(o1, " I"); o1 = pu(o1, RD32(lvs + 0x9B10u));
        o1 = pt(o1, " L"); o1 = pu(o1, s->r_lv);
        o1 = pt(o1, " E"); o1 = pu(o1, RD16(lvs + 0x94EEu));
        *o1 = 0;
    }
    uint32_t ph = s->nb - (s->nb / 3u) * 3u;
    if (ph == 0 || !lvs) {
        o2 = pt(o2, "R"); o2 = pu(o2, RD16(scr + SCR_RX)); *o2++ = ','; o2 = pu(o2, RD16(scr + SCR_RY));
        o2 = pt(o2, " Z"); o2 = pu(o2, RD16(LUPE_X)); *o2++ = ','; o2 = pu(o2, RD16(LUPE_Y));
    } else {
        uint32_t k = ph == 1u ? 0u : 8u;
        o2 = pt(o2, k ? "K8 " : "K0 ");
        for (uint32_t i = 0; i < 8u; i++)
            o2 = px(o2, RD8(lvs + 0x9C8Cu + k + i), 2);
    }
    *o2 = 0;
}

/* Begrenzte Kopie: hoechstens n - 1 Zeichen, immer 0-terminiert (review_lvdiag M1) */
static char *pcopy(char *o, const char *s, uint32_t n)
{
    uint32_t i = 0;
    for (; i + 1u < n && s[i]; i++)
        o[i] = s[i];
    o[i] = 0;
    return o + i;
}

#define LTMP 128u                                        /* Arbeitszeile: Ansichten schreiben hoechstens ~70 Zeichen */

/* Raten und beide Zeilen neu (GUI-Teil, ~1/s) */
__attribute__((noinline))
static void rebuild(lvd_st *s, uint32_t scr)
{
    uint32_t now = otm(), gt = RD32(GTIMER), lvc = RD32(LVCNT);
    uint32_t dt = now - s->b_ms;
    if (s->nb && dt > 0 && dt < 100000u) {
        s->r_per10 = udiv32((s->tick - s->b_tick) * 10000u, dt);
        s->r_hlvf10 = udiv32((s->hlvf - s->b_hlvf) * 10000u, dt);
        s->r_ae0 = udiv32((s->ae_n[0] - s->b_ae0) * 1000u + dt / 2u, dt);
        s->r_ae1 = udiv32((s->ae_n[1] - s->b_ae1) * 1000u + dt / 2u, dt);
        s->r_lv = udiv32((lvc - s->b_lv) * 1000u + dt / 2u, dt);
        s->gt_ms = udiv32(gt - s->b_gt, dt);
    }
    s->b_ms = now; s->b_gt = gt; s->b_lv = lvc;
    s->b_tick = s->tick; s->b_hlvf = s->hlvf; s->b_ae0 = s->ae_n[0]; s->b_ae1 = s->ae_n[1];
    s->nb++;
    char b1[LTMP], b2[LTMP];
    char *o1 = b1, *o2 = b2;
    b2[0] = 0;
    int32_t d = s->diag;
    *o1++ = (char)('0' + (d >= 1 && d <= DIAG_MAX ? d : 0));
    if (d == 1) {
        o1 = pt(o1, " F"); o1 = pu(o1, s->r_ae0);
        o1 = pt(o1, " T"); o1 = pu(o1, s->r_ae1);
        o1 = pt(o1, " M"); o1 = ps(o1, s->ae_mean);
        o1 = pt(o1, " Z"); o1 = ps(o1, s->ae_tgt);
        o1 = pt(o1, " E"); o1 = ps(o1, clamp_ev(s->ev));
        o1 = pt(o1, " D"); o1 = pu(o1, s->ae_mode);
        o1 = pt(o1, " C"); o1 = pu(o1, s->ae_c184);
        *o1 = 0;
        o2 = pt(o2, "98:"); o2 = ps(o2, s->ae_p98);
        o2 = pt(o2, " 50:"); o2 = ps(o2, s->ae_p50);
        o2 = pt(o2, " X"); o2 = ps(o2, s->ae_max);
        o2 = pt(o2, " V"); o2 = ps(o2, s->ae_vmax);
        *o2++ = ' '; o2 = pu(o2, s->ae_w); *o2++ = 'X'; o2 = pu(o2, s->ae_h);
        *o2 = 0;
    } else if (d == 2) {
        view_items(s, scr, o1, o2);
    } else if (d == 3) {
        view_lvs(s, scr, o1, o2);
    } else {
        if (s->fm_why && !s->fm_ok) {
            o1 = pt(o1, " FM- "); *o1++ = (char)s->fm_why;
        } else {
            o1 = pt(o1, " FM"); o1 = pu(o1, s->fm_v);
            o1 = pt(o1, " X"); o1 = pu(o1, s->fm_max);
            uint32_t us = s->gt_ms >= 1000u ? udiv32(s->fm_gt, s->gt_ms / 1000u) : s->fm_gt;
            o1 = pt(o1, " T"); o1 = pu(o1, us); o1 = pt(o1, s->gt_ms >= 1000u ? "US" : "GT");
            if (s->fm_why) { *o1++ = ' '; *o1++ = (char)s->fm_why; }
        }
        o1 = pt(o1, " R"); o1 = pu(o1, s->fm_riss);
        o1 = pt(o1, " G"); o1 = pu(o1, s->gt_ms);
        *o1 = 0;
        o2 = pt(o2, "HL"); o2 = p10(o2, s->r_hlvf10);
        o2 = pt(o2, " PE"); o2 = p10(o2, s->r_per10);
        o2 = pt(o2, " W"); o2 = pu(o2, s->fm_x); *o2++ = ','; o2 = pu(o2, s->fm_y);
        o2 = pt(o2, " L"); o2 = pu(o2, s->fm_lvd);
        *o2 = 0;
    }
    b1[LTMP - 1] = 0;
    b2[LTMP - 1] = 0;
    pcopy(s->l1, b1, LMAX);
    pcopy(s->l2b, b2, LMAX);
}

/* Zeile 2 = Werte + Zaehler (jeder Tick, Test D-B1); DIAG=1: alle 20 Neuaufbauten 3x der Glyphentest */
static void line2(lvd_st *s)
{
    char *o = s->l2;
    if (s->diag == 1 && s->nb - (s->nb / 20u) * 20u < 3u) {
        pt(o, GLYPHS)[0] = 0;
        return;
    }
    o = pcopy(o, s->l2b, LMAX);                          /* l2 hat LMAX + 8: Platz fuer " #nnn" */
    o = pt(o, " #");
    o = pu(o, s->tick - (s->tick / 1000u) * 1000u);
    *o = 0;
}

/* HPER (GUI-Task, ~10,9 Hz, r4 = LV-Screen) */
__attribute__((noinline))
void lvd_per(uint32_t scr)
{
    int32_t d = diag_ini();
    lvd_st *s = st_peek();
    if (d == 0) {
        if (s)
            s->diag = 0;                                 /* AE-Teil reicht durch */
        return;
    }
    if (!s)
        s = st_make();
    if (!s)
        return;
    s->ev = clamp_ev(mod_cfg_int("DIAGEV", 0));
    s->diag = d;
    s->tick++;
    if (!ptr_ok(scr, 0x160u))
        return;
    uint32_t f0 = RD8(scr + SCR_F0);
    if (!f0_show(f0))
        return;
    if (d == 4)
        fm_step(s, scr, f0);
    if (s->nb == 0 || s->tick - s->b_tick >= REBUILD)
        rebuild(s, scr);
    line2(s);
    txt_set(fw_find(scr, ID_CB), s->l1);
    txt_set(fw_find(scr, ID_CC), s->l2);
}

/* HLVF3 (GUI-Task, aus FUN_0230cd88): DIAG lesen, Zustand anlegen, Aufrufe zaehlen */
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

/* HLVF3, DIAG != 0: Texte aus dem Zustand, Rueckgabe Bits b0 cb, b1 cc, b2 tief (0 = beide aus) */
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

/* Huellen (Builder: bytegenau == LVD_VENEER) */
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
        "    mrs   r5, apsr\n"                       /* review_lvdiag H1: Flags/Q (usat in pct_pick) zurueck */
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
        ".text\n");
