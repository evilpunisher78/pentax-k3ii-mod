/*
 * mod_eyesw.c — Augenerkennung + Gesichts-/Augenrahmen auf OSD-Ebene 1 @0x02B56000 (Stufen 2.85/2.86, oeffentlich ab 2.87).
 * Rahmen auf Ebene 1, gezeichnet im FDS je FD-Ergebnis (am Body deutlich fluessiger als der GUI-Rahmen):
 *   - Modus fest "nur Ebene 1", kein Versatz (Body: Lage 1..2 px);
 *   - ein Schalter: C5 Seite 1 "EYE DETECTION" = Setting 0x151 Bank 0 Bit 5 (gesetzt = AUS), gelesen ueber den
 *     C5G-Leser 'bits' (0x02AF1800, wie alle C5-Schalter-Stubs);
 *       AN : eigene Augenerkennung (CAVE4E/fd3/eye2) + Rahmen auf Ebene 1, GUI-Hauptrahmen aus, solange Ebene 1 einen
 *            aktuellen Rahmen zeigt (Review N44);
 *       AUS: HEYEG laesst den Augen-Producer CAVE4E ganz aus (Original-Sprung 0x02664088) und macht den gepackten
 *            Augenpunkt lvs+0x835A/C ungueltig (0/0, Stufe 12) -> Rueckschau-Zoom nimmt das Gesicht; Lupe/CAF aufs
 *            Auge sind ueber die C5G-Stubs GHLUP/GHCAF (2.85/2.86: Bit 3|5 bzw. 4|5, ab 2.87 nur Bit 5) dann
 *            Original wie ab Werk;
 *            keine Ebene, GUI-Rahmen ueber GHEOS mit Bit 5 = Original-Befehl (gelber Serienrahmen, kein Augenrahmen);
 *   - Zustand in der NOINIT-Luecke 0x40408100, Haltezeit-Zaehler (Review M15), nach LOST ein Tick
 *     Pause (N47).
 *
 * Einbau (Sprungtabelle am Blob-Anfang):
 *   +0x00 per_stub   LYVB8 0x02A5A8FC  LV-Screen-vt+0xB8 (Periodik, Steuer-Task ~11/s): Original, dann lyf_tick(this)
 *   +0x04 deact_stub LYVB0 0x02A5A8F4  LV-Screen-vt+0xB0 (Verlassen): lyf_deact(this), dann Original
 *   +0x10 fd_stub    0x02AAD000        FD3CL-Tabelle +0 (FDS, je FD-Ergebnis mit Hauptgesicht, nur bei AN erreicht):
 *                                      lyf_fd(ctx), dann bisheriges Ziel des Tabellenworts (mit -DEYS_FD_DIRECT
 *                                      fd3_pre 0x02AAEFA4, sonst ein privates Ziel) mit unveraenderten Registern/Flags
 *   +0x14 heos_stub  0x02311154        FUN_02310648 vor show(Standard): lyf_heos(sp); 0 -> GHEOS-Stub 0x02AF19C4 mit
 *                                      unveraenderten Registern/Flags (= 2.83), 1 -> Show-Flags [sp+0xC3C]/[sp+0xC40] = 0
 *                                      und verdraengter Befehl
 *   +0x18 eye_stub   0x02663DF0        FUN_026639a0 Ende Hauptgesicht-Zweig (FDS, vorher HEYED 'b CAVE4E'):
 *                                      lyf_eye(r7 = lvs); 1 -> b CAVE4E (0x02AAC000), 0 -> b 0x02664088 (Original),
 *                                      jeweils mit unveraenderten Registern/Flags
 *
 * Kein .data/.bss, keine Division, kein Malloc, kein svc/CP15 (Cache-Pflege ueber FUN_0272c734).
 *
 * -DEYS_GOLDEN (Stufe 2.89, LYESG, private notes): Kasten "Goldene/Blaue Stunde" (Blob GOLD 0x02B5A000,
 * mod_golden.c) auf derselben Ebene. Ebene an, wenn Augenerkennung AN oder gold_key() != 0; der Tick zeichnet den
 * Kasten (x GB_X..+GB_W, y GB_Y..+GB_H) bei neuem Schluessel unter dem Mutex in BEIDE Puffer bzw. loescht ihn und zieht
 * die gespeicherten Rahmen nach; draw_swap kopiert den Kasten nach dem Zeichnen der Rahmen aus dem vorderen in den
 * hinteren Puffer (Rahmen-Loeschen/-Zeichnen trifft den Kasten nie sichtbar). Gezeichneter Schluessel in F_GKEY.
 *
 * -DEYS_AFMODE (Stufe 3.00.1, LYESH, private notes): eigene Augenerkennung + Ebene-1-Rahmen nur im LV-AF-Feldmodus
 * "Gesicht". Die Pentax-Erkennung laeuft im LV in jedem Feldmodus (auch MF, face_detection_mf.md); bis 2.83 blendete
 * erst die GUI (Feldmodus 2) aus, ab 2.84 zeichnete lyf_fd jedes Ergebnis. Der Tick liest den wirksamen Feldmodus wie
 * die GUI (FUN_026f6da4(cam, 0), cam = this+0xB4) und legt ihn in F_AFM ab; Feldmodus != 2 wirkt wie Schalter AUS
 * (lyf_eye: Original-Sprung, Augenpunkt 0/0; Tick: eigene Ebene aus, ausser fuer den Golden-Kasten). Unbekannt
 * (F_AFM = 0: kein Tick in dieser Sitzung, cam ungueltig) = bisheriges Verhalten.
 */
#include <stdint.h>
#include "mod_cfg2.h"
#include "mod_eyesw.h"

/* Firmware (mod_eyesw.ld) */
extern uint32_t fw_c5bits(void);                                        /* C5G 'bits': Byte Setting 0x151 Bank 0 */
extern uint32_t fw_mtx_lock(uint32_t id, int32_t tmo);                  /* 0x0230823C tk_loc_mtx: 0 = ok */
extern uint32_t fw_mtx_unlock(uint32_t id);                             /* 0x02308264 tk_unl_mtx */
extern void     fw_l1_onoff(uint32_t lcd, uint32_t on, uint32_t addr, uint32_t w, uint32_t h, uint32_t stride,
                            uint32_t x);                                 /* FUN_0254adf0 */
extern void     fw_l_cfg(uint32_t lcd, uint32_t mode, uint32_t layer, uint32_t desc);   /* FUN_025497b8 */
extern void     fw_l_en(uint32_t lcd, uint32_t on, uint32_t mask);      /* FUN_02549330 */
extern uint32_t fw_lcd_run(uint32_t lcd);                               /* FUN_0254931c */
extern uint32_t fw_ch_run(uint32_t dev);                                /* FUN_02545a38 */
extern void     fw_ch_sync(uint32_t lcd, uint32_t x);                   /* FUN_02548e7c */
extern void     fw_l_addr(uint32_t lcd, uint32_t layer, uint32_t addr, uint32_t a, uint32_t b);  /* FUN_02549734 */
extern uint32_t fw_lcd_ok(uint32_t lcd);                                /* FUN_02548ddc */
extern void     fw_dc_clean(uint32_t addr, uint32_t len);               /* FUN_0272c734 L1-D clean+inv */
extern uint32_t fw_stat2f(uint32_t ctx);                                /* FUN_026f7de8 Statusfeld 0x2F */
extern uint32_t fw_m_c68(uint32_t z, uint32_t v);                       /* FUN_02661c68 .. Gesichtsrahmen-Abbildung */
extern uint32_t fw_m_adc(uint32_t z, uint32_t v);
extern uint32_t fw_m_b00(uint32_t z, uint32_t v);
extern uint32_t fw_m_b24(uint32_t z, uint32_t a, uint32_t b);
extern uint32_t fw_m_b64(uint32_t z, uint32_t a, uint32_t b);
extern uint32_t fw_m_c8c(uint32_t z, uint32_t a, uint32_t b);
extern uint32_t fw_m_cdc(uint32_t z, uint32_t a, uint32_t b);
extern uint32_t ly_cpsr(void);
#ifdef EYS_AFMODE
extern uint32_t fw_afmode(uint32_t cam, uint32_t raw);                  /* FUN_026f6da4: LV-AF-Feldmodus (Setting 0x8F, wirksam) */
#define F_AFM      0x84u            /* Feldmodus beim letzten Tick + 1 (0 = unbekannt), Steuer-Task schreibt, FDS liest */
#define F_AFMT     0x88u            /* Ticks mit Feldmodus != Gesicht (Augenerkennung deshalb aus) */
#define AFM_FACE   2u
#endif
#ifdef EYS_GOLDEN
extern uint32_t fw_gold_key(uint32_t thiz, uint32_t now);              /* GOLD+0x00 */
extern void     fw_gold_render(uint32_t buf);                           /* GOLD+0x04 */
#define F_GKEY     0x118u           /* gezeichneter Schluessel des Kastens (0 = kein Kasten in den Puffern) */
#define GB_X       338u
#define GB_Y       3u
#define GB_W       122u
#define GB_H       44u
#endif

#define DRAM_LO    0x40000000u
#define DRAM_HI    0xC0000000u
#define RD32(a)    (*(volatile const uint32_t *)(uintptr_t)(a))
#define RD16(a)    (*(volatile const uint16_t *)(uintptr_t)(a))
#define RD8(a)     (*(volatile const uint8_t *)(uintptr_t)(a))
#define WR32(a, v) (*(volatile uint32_t *)(uintptr_t)(a) = (v))
#define WR16(a, v) (*(volatile uint16_t *)(uintptr_t)(a) = (uint16_t)(v))
#define WR8(a, v)  (*(volatile uint8_t *)(uintptr_t)(a) = (uint8_t)(v))
#define INC(a)     WR32((a), RD32(a) + 1u)
#define F(o)       (LF_BASE + (o))
#define ST(o)      (LF_BASE + F_STAT + (o))

#define K_OTM      0x403081E0u
#define DM         0x404A2C7Cu      /* FUN_0270de4c-Singleton (Literal 0x0270EB88) */
#define DM_GUARD   0x4041DEDCu
#define DEV_VT     0x02A5AA1Cu      /* OSD-Kanal-Objekt (Ctor 0x025455D0) */
#define OSD0       0x20108000u      /* Kanal idx 0 = Geraet 0x108 = Ebene 1 */
#define LVS_FACE   0x8350u          /* u8 gueltig (1), X, Y, W, H u16 ab +2 (Gesichtslisten-Raum 720x480) */
#define LVS_EYE_A  0x835Au          /* gepackter Augenpunkt (Stufe 12), 0/0 = ungueltig */
#define LVS_EYE_B  0x835Cu
#define LVS_S      0x83F8u          /* CAVE4C-Zustand: chk, ID, cx|cy, W|H, sx|sy, ctrl (stage13 "RAM-Ziel") */
#define C4_MAGIC   0xA55A0000u
#define C4_HAVE    0x1000000u
#define C_LVS      0x00u            /* fd3_ctx (fd3_glue.c): +0 lvs, +0x18 Record */
#define C_REC      0x18u
#define REC_TID    0x14u

/* dm / lcd */
#define DM_MODE    0x50u
#define DM_OVL     0x55u
#define DM_MTX     0x38u            /* Mutex-ID von dm+0x34 */
#define DM_BSIZE   0x64u
#define DM_BRAW    0x6Cu
#define DM_D200    0x200u
#define DM_D318    0x318u
#define DM_LCD     0xBACu
#define L_CFG      0xB8u
#define L_OWN      0xCDu
#define L_D1       0xDCu
#define L_DEV1     0xF0u

/* GUI-Rahmenaufbau FUN_02310648 (Frame sub sp,#0xd20): Show-Flags Hauptrahmen aussen/innen */
#define HEOS_MAIN  0xC3Cu
#define HEOS_INNER 0xC40u

static int ptr_ok(uint32_t p, uint32_t span)
{
    return (p & 3u) == 0 && p >= DRAM_LO && p < DRAM_HI && span <= DRAM_HI - p;
}

static uint32_t umin(uint32_t a, uint32_t b)
{
    return a < b ? a : b;
}

static uint32_t boot_fp(void)
{
    return RD32(MOD2_ANCHOR) == MOD2_MAGIC ? RD32(MOD2_ANCHOR + 0x14u) : 0u;
}

static int sw_off(void)
{
    return (fw_c5bits() & SW_OFF) != 0u;
}

/* ---------------------------------------------------------------- Zustand */
/* nur lesen: Zustand dieser Sitzung vorhanden (Magic, Fingerabdruck, kein Neustart) */
static int st_ok(uint32_t now)
{
    uint32_t last = RD32(F(F_LAST));
    return RD32(F(F_MAGIC)) == LF_MAGIC && RD32(F(F_FP)) == boot_fp() && !(last > now && last - now > 10000u);
}

/* Steuer-Task: Zustand holen bzw. (live) neu anlegen */
static uint32_t st_get(uint32_t now, int live)
{
    if (!st_ok(now)) {
        if (!live)
            return 0;
        for (uint32_t i = 0; i < LF_SIZE; i += 4)
            WR32(F(i), 0);
        WR32(F(F_FP), boot_fp());
        WR32(F(F_MAGIC), LF_MAGIC);
    }
    WR32(F(F_LAST), now);
    return 1;
}

static uint32_t dm_get(uint32_t *lcd, uint32_t *dev)
{
    uint32_t l, d;
    if (!(RD32(DM_GUARD) & 1u) || !ptr_ok(l = RD32(DM + DM_LCD), 0x100u))
        return 0;
    d = RD32(l + L_DEV1);
    if (!ptr_ok(d, 0x14u) || RD32(d) != DEV_VT || RD8(d + 0x11u) != 0u)
        return 0;
    *lcd = l;
    *dev = d;
    return DM;
}

/* Ebene-1-Puffer A/B pruefen (wie 2.78) */
static uint32_t bufs_get(uint32_t dm, uint32_t lcd, uint32_t *a, uint32_t *b)
{
    uint32_t d = dm + DM_D318, lo = RD32(dm + DM_BRAW), n = RD32(dm + DM_BSIZE), x[2], g;
    if (RD32(lcd + L_D1) != d || !ptr_ok(lo, 0x10u) || n < 2u * LF_BYTES || n > 0x04000000u || lo + n > DRAM_HI ||
        lo + n < lo)
        return 0;
    for (uint32_t i = 0; i < 2; i++) {
        uint32_t s = d + 4u + 0x40u * i, p = RD32(s + 8u);
        if (RD8(s + 4u) != 1u || RD8(s + 5u) != 1u || RD16(s + 0xCu) != LF_W || RD16(s + 0xEu) != LF_W ||
            RD16(s + 0x10u) != LF_H || RD8(s + 0x12u) != 2u || (p & 7u) != 0u || p < lo || p - lo > n - LF_BYTES)
            return 0;
        x[i] = p;
    }
    if ((x[0] > x[1] ? x[0] - x[1] : x[1] - x[0]) < LF_BYTES)
        return 0;
    for (uint32_t i = 0; i < 2; i++) {
        g = RD32(dm + DM_D200 + 4u + 0x40u * i + 8u);
        for (uint32_t j = 0; j < 2; j++)
            if (g < x[j] + LF_BYTES && x[j] < g + LF_BYTES)
                return 0;
    }
    *a = x[0];
    *b = x[1];
    return 1;
}

static int mode_ok(uint32_t dm, uint32_t lcd)
{
    return RD8(dm + DM_MODE) == 2u && RD8(lcd) == 2u && fw_lcd_ok(lcd);
}

/* Ebene 1 an und uns (ohne Pufferadresse; lesend, auch ohne Mutex unkritisch) */
static int shown(uint32_t dm, uint32_t lcd)
{
    return RD8(dm + DM_OVL) == 0u && RD8(dm + DM_MODE) == 2u && RD8(lcd + L_OWN) == 1u && RD8(lcd + 6u) == 1u;
}

/* Ebene 1 gehoert noch uns und zeigt den Puffer, den wir zuletzt gesetzt haben? */
static int still_ours(uint32_t dm, uint32_t lcd)
{
    uint32_t f = RD32(F(F_FRONT)) & 1u;
    return shown(dm, lcd) && RD32(lcd + L_CFG + 8u) == RD32(F(F_BUF + 4u * f));
}

/* unter dem Mutex: Ebene aktiv, unsere, Puffer unveraendert -> 1 und Puffer A/B */
static int draw_ok(uint32_t dm, uint32_t lcd, uint32_t *ba, uint32_t *bb)
{
    return (RD32(F(F_FLAGS)) & FF_ACTIVE) && mode_ok(dm, lcd) && bufs_get(dm, lcd, ba, bb) && *ba == RD32(F(F_BUF)) &&
           *bb == RD32(F(F_BUF + 4u)) && still_ours(dm, lcd);
}

/* Ebene unsere und Puffer unveraendert (ohne F_FLAGS); ohne Mutex nur Vorpruefung (FDS-Tausch schreibt lcd+0xC0 und
 * F_FRONT nacheinander -> kurz inkonsistent), entschieden wird unter dem Mutex */
static int consistent(uint32_t dm, uint32_t lcd)
{
    uint32_t ba, bb;
    return still_ours(dm, lcd) && bufs_get(dm, lcd, &ba, &bb) && ba == RD32(F(F_BUF)) && bb == RD32(F(F_BUF + 4u));
}

/* ---------------------------------------------------------------- Zeichnen */
/* FUN_0272c734 sperrt waehrend der Schleife die IRQs -> je Aufruf hoechstens 16 KiB */
#define CLEAN_CHUNK 0x4000u
static void dclean(uint32_t a, uint32_t n)
{
    while (n > CLEAN_CHUNK) {
        fw_dc_clean(a, CLEAN_CHUNK);
        a += CLEAN_CHUNK;
        n -= CLEAN_CHUNK;
    }
    if (n)
        fw_dc_clean(a, n);
}

static void fill32(uint32_t buf, uint32_t x, uint32_t y, uint32_t w, uint32_t h, uint32_t px)
{
    for (uint32_t r = 0; r < h; r++) {
        uint32_t p = buf + (y + r) * LF_STRIDE + 4u * x;
        for (uint32_t c = 0; c < w; c++)
            WR32(p + 4u * c, px);
    }
}

static void clear_buf(uint32_t buf)
{
    fill32(buf, 0, 0, LF_W, LF_H, 0u);
    dclean(buf, LF_BYTES);
}

/* waagrechter Balken (lw Zeilen) + Reinigung genau dieser Zeilen (<= 3 Zeilen = <= 8640 B) */
static void hbar(uint32_t buf, uint32_t x, uint32_t y, uint32_t w, uint32_t lw, uint32_t px)
{
    fill32(buf, x, y, w, lw, px);
    fw_dc_clean(buf + y * LF_STRIDE + 4u * x, (lw - 1u) * LF_STRIDE + 4u * w);
}

/* Umriss (Staerke lw) mit Farbe px; Rechteck schon geklemmt; nur beruehrte Zeilenstuecke reinigen */
__attribute__((noinline))
static void outline(uint32_t buf, uint32_t x, uint32_t y, uint32_t w, uint32_t h, uint32_t lw, uint32_t px)
{
    if (w <= 2u * lw || h <= 2u * lw) {
        for (uint32_t r = 0; r < h; r++)
            hbar(buf, x, y + r, w, 1u, px);
        return;
    }
    hbar(buf, x, y, w, lw, px);
    hbar(buf, x, y + h - lw, w, lw, px);
    for (uint32_t r = lw; r < h - lw; r++) {
        uint32_t p = buf + (y + r) * LF_STRIDE + 4u * x;
        for (uint32_t c = 0; c < lw; c++) {
            WR32(p + 4u * c, px);
            WR32(p + 4u * (w - lw + c), px);
        }
        if (w <= 64u) {
            fw_dc_clean(p, 4u * w);
        } else {
            fw_dc_clean(p, 4u * lw);
            fw_dc_clean(p + 4u * (w - lw), 4u * lw);
        }
    }
}

static int rect_ok(uint32_t xy, uint32_t wh)
{
    uint32_t x = xy & 0xFFFFu, y = xy >> 16, w = wh & 0xFFFFu, h = wh >> 16;
    return x < LF_W && y < LF_H && w != 0u && h != 0u && w <= LF_W - x && h <= LF_H - y;
}

#ifdef EYS_GOLDEN
/* Kastenzeilen reinigen (je Zeile 488 B) */
static void box_clean(uint32_t buf)
{
    for (uint32_t r = 0; r < GB_H; r++)
        fw_dc_clean(buf + (GB_Y + r) * LF_STRIDE + 4u * GB_X, 4u * GB_W);
}

/* Kasten aus src (angezeigt, enthaelt ihn) nach dst kopieren (Mutex gehalten) */
static void box_copy(uint32_t src, uint32_t dst)
{
    for (uint32_t r = 0; r < GB_H; r++) {
        uint32_t o = (GB_Y + r) * LF_STRIDE + 4u * GB_X;
        for (uint32_t c = 0; c < GB_W; c++)
            WR32(dst + o + 4u * c, RD32(src + o + 4u * c));
    }
    box_clean(dst);
}
#endif

/* hinteren Puffer: alte Rechtecke loeschen, neue zeichnen, anzeigen, tauschen (Mutex gehalten, Puffer geprueft) */
__attribute__((noinline))
static void draw_swap(uint32_t lcd, uint32_t ba, uint32_t bb, const uint32_t *nr)
{
    static const uint8_t LWS[2] = {LW_FACE, LW_EYE};
    static const uint32_t COL[2] = {C_FACE, C_EYE};
    uint32_t f = RD32(F(F_FRONT)) & 1u, k = f ^ 1u, buf = k ? bb : ba, o = F(F_RECT) + 16u * k, j;
    for (j = 0; j < 2; j++) {
        uint32_t oxy = RD32(o + 8u * j), owh = RD32(o + 8u * j + 4u);
        if (owh == 0u)
            continue;
        if (!rect_ok(oxy, owh)) {                        /* Zustand verfaelscht: ganzen Puffer leeren */
            clear_buf(buf);
            break;
        }
        outline(buf, oxy & 0xFFFFu, oxy >> 16, owh & 0xFFFFu, owh >> 16, LWS[j], 0u);
    }
    for (j = 0; j < 2; j++) {
        if (nr[2u * j + 1u])
            outline(buf, nr[2u * j] & 0xFFFFu, nr[2u * j] >> 16, nr[2u * j + 1u] & 0xFFFFu, nr[2u * j + 1u] >> 16,
                    LWS[j], COL[j]);
        WR32(o + 8u * j, nr[2u * j + 1u] ? nr[2u * j] : 0u);
        WR32(o + 8u * j + 4u, nr[2u * j + 1u]);
    }
#ifdef EYS_GOLDEN
    if (RD32(F(F_GKEY)))
        box_copy(f ? bb : ba, buf);
#endif
    fw_l_addr(lcd, 1u, buf, 0u, 0u);
    WR32(lcd + L_CFG + 8u, buf);
    WR32(F(F_FRONT), k);
}

static int front_same(const uint32_t *nr)
{
    uint32_t o = F(F_RECT) + 16u * (RD32(F(F_FRONT)) & 1u);
    for (uint32_t i = 0; i < 4; i++)
        if (RD32(o + 4u * i) != nr[i])
            return 0;
    return 1;
}

static int front_empty(void)
{
    uint32_t o = F(F_RECT) + 16u * (RD32(F(F_FRONT)) & 1u);
    return RD32(o + 4u) == 0u && RD32(o + 12u) == 0u;
}

static int front_face(void)
{
    return RD32(F(F_RECT) + 16u * (RD32(F(F_FRONT)) & 1u) + 4u) != 0u;
}

/* ---------------------------------------------------------------- Rechtecke (Gesichtslisten-Raum -> Anzeige) */
/* Abbildung wie FUN_02310648 0x02310934..0x023109C8 (Hauptgesicht) bzw. CAVE9B (Augenfenster), dann Klemmung auf
 * 720x480 (Rest >= MIN_PX); Ergebnis x|y<<16 | Bit 31, w|h<<16 oder 0 */
static uint32_t map_rect(uint32_t X, uint32_t Y, uint32_t W, uint32_t H, uint32_t *wh)
{
    uint32_t cw = fw_m_c68(0, W) & 0xFFFFu, ch = fw_m_c68(0, H) & 0xFFFFu;
    int32_t w = (int32_t)(fw_m_adc(0, cw) & 0xFFFFu), h = (int32_t)(fw_m_b00(0, ch) & 0xFFFFu);
    int32_t x = (int32_t)(fw_m_b24(0, cw, fw_m_c8c(0, W, X) & 0xFFFFu) & 0xFFFFu);
    int32_t y = (int32_t)(fw_m_b64(0, ch, fw_m_cdc(0, H, Y) & 0xFFFFu) & 0xFFFFu);
    if (x >= 0x8000)                                     /* negativ (16 bit) wie CAVE9B */
        x -= 0x10000;
    if (y >= 0x8000)
        y -= 0x10000;
    if (x < 0) {
        w += x;
        x = 0;
    }
    if (y < 0) {
        h += y;
        y = 0;
    }
    if (x >= (int32_t)LF_W || y >= (int32_t)LF_H)
        return 0;
    if (w > (int32_t)LF_W - x)
        w = (int32_t)LF_W - x;
    if (h > (int32_t)LF_H - y)
        h = (int32_t)LF_H - y;
    if (w < (int32_t)MIN_PX || h < (int32_t)MIN_PX)
        return 0;
    *wh = (uint32_t)w | (uint32_t)h << 16;
    return (uint32_t)x | (uint32_t)y << 16 | 0x80000000u;   /* Bit 31 = gueltig (x < 720 -> sonst frei) */
}

/* Gesichtsbox + Augenfenster des aktuellen FD-Ergebnisses -> nr[4] (Anzeige); Rueckgabe 0 = kein Gesicht */
__attribute__((noinline))
static uint32_t frame_rects(uint32_t c, uint32_t *nr)
{
    uint32_t lvs, rec, X, Y, W, H, s, ctrl, sx, sy, ex, ey, k, kw, kh, wh = 0, xy;
    int32_t x0, y0;
    nr[0] = nr[1] = nr[2] = nr[3] = 0;
    if (!ptr_ok(c, 0x20u) || !ptr_ok(lvs = RD32(c + C_LVS), 0xD388u))
        return 0;
    X = RD16(lvs + LVS_FACE + 2u);
    Y = RD16(lvs + LVS_FACE + 4u);
    W = RD16(lvs + LVS_FACE + 6u);
    H = RD16(lvs + LVS_FACE + 8u);
    if (RD8(lvs + LVS_FACE) != 1u || W == 0u || H == 0u || W > 4000u || H > 4000u || X > 8000u || Y > 8000u)
        return 0;
    if (!(xy = map_rect(X, Y, W, H, &wh)))
        return 0;
    nr[0] = xy & 0x7FFFFFFFu;
    nr[1] = wh;
    /* Auge: Offset s (0..256 je Achse) aus dem CAVE4C-Zustand auf die AKTUELLE Box (wie CAVE4C beim Halten), nur bei
     * gueltigem Pruefwort, gehaltenem Auge und gleicher Track-ID wie das aktuelle Ergebnis */
    s = lvs + LVS_S;
    ctrl = RD32(s + 0x14u);
    rec = RD32(c + C_REC);
    if ((RD32(s) ^ RD32(s + 4u) ^ RD32(s + 8u) ^ RD32(s + 0xCu) ^ RD32(s + 0x10u) ^ ctrl) != C4_MAGIC ||
        !(ctrl & C4_HAVE) || !ptr_ok(rec, 0x3Cu) || RD32(s + 4u) != RD32(rec + REC_TID))
        return 1;
    sx = RD32(s + 0x10u) & 0xFFFFu;
    sy = RD32(s + 0x10u) >> 16;
    if (sx > 256u || sy > 256u)
        return 1;
    ex = X + ((sx * W + 128u) >> 8);
    ey = Y + ((sy * H + 128u) >> 8);
    /* Fenster wie CAVE9B: k = max(48, W*3/8), w <= 720, h <= 480, x0/y0 in [0, 720-w] x [0, 480-h] */
    k = (W * EYE_K16) >> 16;
    if (k < EYE_KMIN)
        k = EYE_KMIN;
    kw = umin(k, LF_W);
    kh = umin(k, LF_H);
    x0 = (int32_t)ex - (int32_t)(k >> 1);
    y0 = (int32_t)ey - (int32_t)(k >> 1);
    if (x0 < 0)
        x0 = 0;
    if (x0 > (int32_t)(LF_W - kw))
        x0 = (int32_t)(LF_W - kw);
    if (y0 < 0)
        y0 = 0;
    if (y0 > (int32_t)(LF_H - kh))
        y0 = (int32_t)(LF_H - kh);
    if ((xy = map_rect((uint32_t)x0, (uint32_t)y0, kw, kh, &wh)) != 0u) {
        nr[2] = xy & 0x7FFFFFFFu;
        nr[3] = wh;
    }
    return 1;
}

/* ---------------------------------------------------------------- Ebene schalten (Mutex gehalten) */
__attribute__((noinline))
static void l1_on(uint32_t lcd, uint32_t dev, uint32_t addr)
{
    WR8(lcd + L_OWN, 1u);
    WR8(lcd + L_CFG + 0u, 0u);                           /* Format 0 = 32 bit */
    WR16(lcd + L_CFG + 2u, LF_W);                        /* Stride px */
    WR16(lcd + L_CFG + 4u, LF_W);
    WR16(lcd + L_CFG + 6u, LF_H);
    WR32(lcd + L_CFG + 8u, addr);
    WR8(lcd + L_CFG + 0xCu, 1u);                         /* keine Skalierung */
    WR8(lcd + L_CFG + 0xDu, 1u);
    WR8(lcd + L_CFG + 0xEu, 1u);
    WR8(lcd + L_CFG + 0xFu, 1u);
    WR8(lcd + L_CFG + 0x10u, 0u);                        /* Alpha-Register 0 (Body 2.78 V1: Pixel-Alpha wirkt) */
    fw_l_cfg(lcd, RD8(lcd), 1u, RD32(lcd + L_D1));
    fw_l_en(lcd, 1u, 1u);
    if (fw_lcd_run(lcd) && !fw_ch_run(dev))
        fw_ch_sync(lcd, 0u);
}

static void vrec(uint32_t now)
{
    static const uint16_t RR[10] = {0x100, 0x200, 0x204, 0x210, 0x21C, 0x300, 0x314, 0x318, 0x350, 0x404};
    uint32_t r = F(F_VREC);
    if (RD32(r) == 0u)
        WR32(r + 4u, now);
    INC(r);
    for (uint32_t i = 0; i < 10; i++)
        WR32(r + 8u + 4u * i, RD32(OSD0 + RR[i]));
}

static void set_err(uint32_t e)
{
    WR32(F(F_ERR), e);
    INC(F(F_NERR));
}

static void smax(uint32_t o, uint32_t v)
{
    if (v > RD32(ST(o)))
        WR32(ST(o), v);
}

/* Ebene abschalten, falls unsere (Mutex wird hier geholt). force = 0: nur, wenn unter dem Mutex nicht mehr
 * konsistent. Rueckgabe 1 = abgeschaltet bzw. als verloren aufgegeben */
static uint32_t drop(uint32_t why, int32_t tmo, int force)
{
    uint32_t lcd = 0, dev = 0, dm = dm_get(&lcd, &dev), id;
    if (!(RD32(F(F_FLAGS)) & FF_ACTIVE))
        return 0;
    if (!dm) {
        WR32(F(F_FLAGS), RD32(F(F_FLAGS)) & ~FF_ACTIVE);
        INC(F(F_LOST));
        return 1;
    }
    id = RD32(dm + DM_MTX);
    if (id == 0u || fw_mtx_lock(id, tmo) != 0u) {
        set_err(FE_LOCK);
        return 0;                                        /* bleibt aktiv, naechster Tick/Verlassen versucht es neu */
    }
    if (!force && consistent(dm, lcd)) {                 /* nur ein halber FDS-Tausch gesehen: nichts tun */
        fw_mtx_unlock(id);
        return 0;
    }
    if (RD8(dm + DM_OVL) == 0u && RD8(lcd + L_OWN) == 1u) {
        fw_l1_onoff(lcd, 0u, 0u, 0u, 0u, 0u, 0u);
        INC(F(why));
    } else {
        INC(F(F_LOST));                                  /* Firmware-Overlay hat Ebene 1 uebernommen: nicht anfassen */
    }
    WR32(F(F_FLAGS), RD32(F(F_FLAGS)) & ~FF_ACTIVE);
#ifdef EYS_GOLDEN
    WR32(F(F_GKEY), 0);
#endif
    fw_mtx_unlock(id);
    return 1;
}

/* Bedingungen fuer "Ebene darf an"; 0 = ok, sonst FE_* */
static uint32_t cond(uint32_t thiz, uint32_t dm, uint32_t lcd, int ours)
{
    uint32_t ctx;
    if (!dm || !ptr_ok(thiz, 0x100u))
        return FE_DM;
    if ((ly_cpsr() & 0x1Fu) == 0x10u)
        return FE_USR;
    if (!mode_ok(dm, lcd))
        return FE_MODE;
    if (RD8(dm + DM_OVL) != 0u)
        return FE_FWOVL;
    if (RD8(lcd + L_OWN) != 0u && !ours)
        return FE_FOREIGN;
    if (RD8(thiz + 0xF0u) != 1u)                         /* nur normales LV (FUN_02310648 zeichnet Gesichter nur bei 1) */
        return FE_SCREEN;
    ctx = RD32(thiz + 0xB4u);
    if (!ptr_ok(ctx, 0x40u) || fw_stat2f(ctx) != 0u)
        return FE_MEXP;
    return 0;
}

#ifdef EYS_GOLDEN
/* Kasten auf Schluessel g bringen (Ebene aktiv): g != 0 -> in beide Puffer zeichnen; g == 0 -> Kasten in beiden Puffern
 * loeschen und die dort gespeicherten Rahmen nachziehen (der Kasten lag ueber ihnen) */
__attribute__((noinline))
static void gold_update(uint32_t dm, uint32_t lcd, uint32_t g)
{
    static const uint8_t LWS[2] = {LW_FACE, LW_EYE};
    static const uint32_t COL[2] = {C_FACE, C_EYE};
    uint32_t id = RD32(dm + DM_MTX), ba = 0, bb = 0;
    if (id == 0u || fw_mtx_lock(id, LF_TICK_TMO) != 0u)
        return;                                          /* naechster Tick versucht es neu */
    if (draw_ok(dm, lcd, &ba, &bb)) {
        for (uint32_t k = 0; k < 2; k++) {
            uint32_t buf = k ? bb : ba, o = F(F_RECT) + 16u * k;
            if (g) {
                fw_gold_render(buf);
            } else {
                fill32(buf, GB_X, GB_Y, GB_W, GB_H, 0u);
                for (uint32_t j = 0; j < 2; j++) {
                    uint32_t xy = RD32(o + 8u * j), wh = RD32(o + 8u * j + 4u);
                    if (wh && rect_ok(xy, wh))
                        outline(buf, xy & 0xFFFFu, xy >> 16, wh & 0xFFFFu, wh >> 16, LWS[j], COL[j]);
                }
            }
            box_clean(buf);
        }
        WR32(F(F_GKEY), g);
    }
    fw_mtx_unlock(id);
}
#endif

#ifdef EYS_AFMODE
/* Feldmodus bekannt und nicht "Gesicht" (Zustand muss gueltig sein) */
static int afm_off(void)
{
    uint32_t v = RD32(F(F_AFM));
    return v != 0u && v != AFM_FACE + 1u;
}

/* Steuer-Task (Tick): wirksamen Feldmodus wie die GUI lesen (0x02323D48: FUN_026f6da4(FUN_026da5e4(screen), 0)) */
static void afm_update(uint32_t thiz)
{
    uint32_t cam = RD32(thiz + 0xB4u), v = 0u;
    if (ptr_ok(cam, 0x40u))
        v = (fw_afmode(cam, 0u) & 0xFFu) + 1u;
    WR32(F(F_AFM), v);
}
#define EYES_OFF() (sw_off() || afm_off())
#else
#define EYES_OFF() sw_off()
#endif

__attribute__((used, noinline))
void lyf_tick(uint32_t thiz)
{
    uint32_t now = RD32(K_OTM), lcd = 0, dev = 0, dm, e, id, act, dt, t0;
    uint32_t ba = 0, bb = 0;
#ifdef EYS_GOLDEN
    uint32_t g;
#endif
    st_get(now, 1);
    INC(F(F_TICKS));
    act = RD32(F(F_FLAGS)) & FF_ACTIVE;
    dt = now - RD32(F(F_TICKT));
    if (act && (RD32(F(F_FLAGS)) & FF_TICKT) && dt < LF_GAP)
        WR32(ST(S_MS), RD32(ST(S_MS)) + dt);
    WR32(F(F_TICKT), now);
    WR32(F(F_FLAGS), RD32(F(F_FLAGS)) | FF_TICKT);
#ifdef EYS_AFMODE
    afm_update(thiz);
    if (afm_off())
        INC(F(F_AFMT));
#endif
#ifdef EYS_GOLDEN
    g = fw_gold_key(thiz, now);
    if (EYES_OFF() && !g) {                                /* Augen AUS und kein Kasten: nur eigene Ebene abschalten */
#else
    if (EYES_OFF()) {                                    /* Schalter AUS: nur eigene Ebene wieder abschalten */
#endif
        WR32(F(F_SW), 1u);
        INC(F(F_OFFT));
        if (act)
            drop(F_DIS, LF_TICK_TMO, 1);
        return;
    }
#ifdef EYS_GOLDEN
    WR32(F(F_SW), EYES_OFF() ? 1u : 0u);                 /* Augen AUS, Ebene nur fuer den Kasten */
#else
    WR32(F(F_SW), 0u);
#endif
    dm = dm_get(&lcd, &dev);
    e = cond(thiz, dm, lcd, act != 0u);
    /* Zustand passt nicht mehr (auch: Firmware hat die Ebene-1-Puffer neu angelegt) -> abschalten; ohne Gate-Fehler
     * entscheidet die Pruefung unter dem Mutex. Nach LOST erst im naechsten Tick wieder ein (Review N47). */
    if (act && (e || !consistent(dm, lcd))) {
        if (drop(F_DIS, LF_TICK_TMO, e != 0u) && !e) {
            INC(F(F_LOST));
            return;
        }
        act = RD32(F(F_FLAGS)) & FF_ACTIVE;
    }
    if (e) {
        if (act)
            drop(F_DIS, LF_TICK_TMO, 1);
        set_err(e);
        return;
    }
    if (act) {
        /* Rahmen loeschen: seit > 300 ms kein FD-Ergebnis (Gesicht weg, FD steht) */
        if (!front_empty() && now - RD32(F(F_FDT)) > LF_FDTMO) {
            static const uint32_t NONE[4] = {0, 0, 0, 0};
            id = RD32(dm + DM_MTX);
            if (id != 0u && fw_mtx_lock(id, LF_TICK_TMO) == 0u) {
                if (draw_ok(dm, lcd, &ba, &bb) && !front_empty()) {
                    draw_swap(lcd, ba, bb, NONE);
                    INC(ST(S_CLR));
                    WR32(ST(S_CLRT), RD32(ST(S_CLRT)) + (RD32(K_OTM) - now));
                }
                fw_mtx_unlock(id);
            }
        }
#ifdef EYS_GOLDEN
        if (g != RD32(F(F_GKEY)))
            gold_update(dm, lcd, g);
#endif
        return;
    }
    /* einschalten: Puffer unter dem Mutex pruefen (Moduswechsel FUN_0270e854 legt sie unter dm+0x34 neu an) */
    id = RD32(dm + DM_MTX);
    if (id == 0u || fw_mtx_lock(id, LF_TICK_TMO) != 0u) {
        set_err(FE_LOCK);
        return;
    }
    t0 = RD32(K_OTM);
    if (!bufs_get(dm, lcd, &ba, &bb)) {
        set_err(FE_BUF);
    } else if (!mode_ok(dm, lcd)) {
        set_err(FE_MODE);
    } else if (RD8(dm + DM_OVL) == 0u && RD8(lcd + L_OWN) == 0u) {
        clear_buf(ba);
        clear_buf(bb);
        for (uint32_t i = 0; i < 8; i++)
            WR32(F(F_RECT + 4u * i), 0);
        WR32(F(F_FRONT), 0);
#ifdef EYS_GOLDEN
        WR32(F(F_GKEY), 0);                              /* Puffer leer: naechster Tick zeichnet den Kasten */
#endif
        WR32(F(F_BUF), ba);
        WR32(F(F_BUF + 4u), bb);
        l1_on(lcd, dev, ba);
        WR32(F(F_FLAGS), RD32(F(F_FLAGS)) | FF_ACTIVE);
        INC(F(F_ENA));
        vrec(now);
        smax(S_ENTM, RD32(K_OTM) - t0);
    } else {
        set_err(RD8(dm + DM_OVL) ? FE_FWOVL : FE_FOREIGN);
    }
    fw_mtx_unlock(id);
}

/* vt+0xB0: LV-Screen wird verlassen -> eigene Ebene aus */
__attribute__((used, noinline))
void lyf_deact(uint32_t thiz)
{
    (void)thiz;
    if (!st_get(RD32(K_OTM), 0))
        return;
    drop(F_DEACT, -1, 1);                                   /* wie 2.78 N36: FUN_0231834c wartet danach selbst unbegrenzt */
}

static void fd_err(uint32_t e)
{
    WR32(F(F_FDERR), e);
    INC(F(F_NFDERR));
    INC(ST(S_SKIP));
}

/* FDS, je FD-Ergebnis mit Hauptgesicht (nur bei Schalter AN erreicht: vor fd3_pre, c = fd3_ctx).
 * Ohne aktive Ebene: nur lesen. */
__attribute__((used, noinline))
void lyf_fd(uint32_t c)
{
    uint32_t now = RD32(K_OTM), dt, lcd = 0, dev = 0, dm, id, ba = 0, bb = 0, nr[4], lat, t0, hold;
    if (!st_ok(now) || !(RD32(F(F_FLAGS)) & FF_ACTIVE))
        return;
    INC(ST(S_FD));
    dt = now - RD32(F(F_FDT));
    if (dt < LF_GAP)
        smax(S_GAPM, dt);
    WR32(F(F_FDT), now);
    if ((ly_cpsr() & 0x1Fu) == 0x10u) {
        fd_err(FD_USR);
        return;
    }
    if (!frame_rects(c, nr))
        INC(ST(S_NOFACE));
    WR32(F(F_FACE), nr[0]);
    WR32(F(F_FACE + 4u), nr[1]);
    WR32(F(F_EYE), nr[2]);
    WR32(F(F_EYE + 4u), nr[3]);
    if (front_same(nr)) {                                /* ohne Mutex vorgeprueft, unter dem Mutex nochmals */
        INC(ST(S_SAME));
        return;
    }
    if (!(dm = dm_get(&lcd, &dev)) || (id = RD32(dm + DM_MTX)) == 0u) {
        fd_err(FD_DM);
        return;
    }
    if (fw_mtx_lock(id, LF_FD_TMO) != 0u) {
        INC(ST(S_BUSY));
        return;
    }
    t0 = RD32(K_OTM);
    if (!draw_ok(dm, lcd, &ba, &bb)) {
        fd_err(FD_STATE);
    } else if (front_same(nr)) {
        INC(ST(S_SAME));
    } else {
        draw_swap(lcd, ba, bb, nr);
        lat = RD32(K_OTM) - now;
        WR32(F(F_DRAWT), now + lat);
        INC(ST(S_DRAW));
        if (nr[3])
            INC(ST(S_EYE));
        WR32(ST(S_LATS), RD32(ST(S_LATS)) + lat);
        smax(S_LATM, lat);
        if (lat >= 2u)
            INC(ST(S_LAT2));
    }
    hold = RD32(K_OTM) - t0;                             /* Haltezeit dm+0x34 im FDS (Review M15) */
    WR32(ST(S_HOLDS), RD32(ST(S_HOLDS)) + hold);
    smax(S_HOLDM, hold);
    if (hold >= 2u)
        INC(ST(S_HOLD2));
    fw_mtx_unlock(id);
}

/* Steuer-Task, FUN_02310648 vor show(Standard): sp = dessen Frame. 1 = GUI-Hauptrahmen aus, sonst 0 (dann laeuft der
 * 2.83-Weg GHEOS unveraendert). Aus nur, wenn Ebene 1 an/unsere ist und einen Gesichtsrahmen aus einem hoechstens
 * 300 ms alten FD-Ergebnis zeigt (Review N44). Ohne aktive Ebene bzw. mit Schalter AUS: nur lesen. */
__attribute__((used, noinline))
uint32_t lyf_heos(uint32_t sp)
{
    uint32_t now = RD32(K_OTM), lcd = 0, dev = 0, dm;
    if (!st_ok(now) || !(RD32(F(F_FLAGS)) & FF_ACTIVE) || RD32(sp + HEOS_MAIN) != 1u || sw_off())
        return 0;
    INC(ST(S_GUI));
    if (!front_face() || now - RD32(F(F_FDT)) > LF_FDTMO || !(dm = dm_get(&lcd, &dev)) || !shown(dm, lcd)) {
        INC(ST(S_SHOW));
        return 0;
    }
    WR32(sp + HEOS_MAIN, 0u);
    WR32(sp + HEOS_INNER, 0u);
    INC(ST(S_HIDE));
    return 1;
}

/* FDS, FUN_026639a0 am Ende des Hauptgesicht-Zweigs (r7 = lvs, lvs+0x8350.. eben geschrieben): 1 = eigene
 * Augenerkennung (CAVE4E) laufen lassen, 0 = Original (Schalter AUS): Augenpunkt ungueltig, CAVE4E/fd3/eye2
 * und lyf_fd entfallen fuer dieses Ergebnis. */
__attribute__((used, noinline))
uint32_t lyf_eye(uint32_t lvs)
{
#ifdef EYS_AFMODE
    if (!sw_off() && !(st_ok(RD32(K_OTM)) && afm_off()))
        return 1;
#else
    if (!sw_off())
        return 1;
#endif
    if (ptr_ok(lvs, 0xD388u)) {
        WR16(lvs + LVS_EYE_B, 0u);                       /* 0/0 = ungueltig (Stufe 12), wie CAVE5 bei Number == 0 */
        WR16(lvs + LVS_EYE_A, 0u);
    }
    if (st_ok(RD32(K_OTM)))
        INC(ST(S_EYEOFF));
    return 0;
}

/* Sprungtabelle + Stubs (ARM) */
__asm__(".section .text.lyf_entry,\"ax\",%progbits\n"
        ".arm\n"
        ".global lyf_entry\n"
        "lyf_entry:\n"
        "    b     per_stub\n"              /* +0x00 Ziel von vt+0xB8 (LYVB8) */
        "    b     deact_stub\n"            /* +0x04 Ziel von vt+0xB0 (LYVB0) */
        "    .word 0x31535945\n"            /* +0x08 "EYS1" */
        "    .word 1\n"                     /* +0x0C Layout */
        "    b     fd_stub\n"               /* +0x10 Ziel von FD3CL-Tabelle +0 (FDS) */
        "    b     heos_stub\n"             /* +0x14 Ziel von 0x02311154 (Steuer-Task) */
        "    b     eye_stub\n"              /* +0x18 Ziel von 0x02663DF0 (FDS) */
        /* LV-Periodik: Original zuerst (gleiche Register), Rueckgabewert erhalten */
        "per_stub:\n"
        "    push  {r4, r5, r6, lr}\n"
        "    mov   r4, r0\n"
        "    bl    fw_lv_per\n"
        "    mov   r5, r0\n"
        "    mov   r0, r4\n"
        "    bl    lyf_tick\n"
        "    mov   r0, r5\n"
        "    pop   {r4, r5, r6, pc}\n"
        /* Verlassen: erst eigene Ebene aus, dann Original mit unveraenderten r0..r3/lr (Endaufruf) */
        "deact_stub:\n"
        "    push  {r0, r1, r2, r3, r4, lr}\n"
        "    bl    lyf_deact\n"
        "    pop   {r0, r1, r2, r3, r4, lr}\n"
        "    b     fw_lv_deact\n"
        /* FDS: r0 = fd3_ctx, lr = CAVE4E. Alle Register + Flags erhalten, dann bisheriges Ziel der Tabelle +0 */
        "fd_stub:\n"
        "    push  {r0, r1, r2, r3, ip, lr}\n"
        "    mrs   r1, apsr\n"
        "    push  {r1, r2}\n"
        "    bl    lyf_fd\n"
        "    pop   {r1, r2}\n"
        "    msr   apsr_nzcvq, r1\n"
        "    pop   {r0, r1, r2, r3, ip, lr}\n"
        "    b     fw_fd3_pre\n"
        /* GUI-Rahmen (Frame von FUN_02310648 intakt): alle Register + Flags erhalten; 0 -> GHEOS-Stub wie 2.83,
           1 -> verdraengter Befehl 'ldr r0,[sp,#0xc30]' und zurueck nach 0x02311158 (ohne eigenen GUI-Augenrahmen) */
        "heos_stub:\n"
        "    push  {r0, r1, r2, r3, ip, lr}\n"
        "    mrs   r1, apsr\n"
        "    push  {r1, r2}\n"
        "    add   r0, sp, #32\n"
        "    bl    lyf_heos\n"
        "    pop   {r1, r2}\n"
        "    cmp   r0, #0\n"
        "    bne   heos_hide\n"
        "    msr   apsr_nzcvq, r1\n"
        "    pop   {r0, r1, r2, r3, ip, lr}\n"
        "    b     fw_gheos\n"
        "heos_hide:\n"
        "    msr   apsr_nzcvq, r1\n"
        "    pop   {r0, r1, r2, r3, ip, lr}\n"
        "    ldr   r0, [sp, #0xc30]\n"
        "    b     fw_heos_ret\n"
        /* Augen-Producer (FDS, r7 = lvs): alle Register + Flags erhalten; 1 -> CAVE4E wie 2.84, 0 -> Original-Ziel
           des verdraengten 'b 0x02664088' */
        "eye_stub:\n"
        "    push  {r0, r1, r2, r3, ip, lr}\n"
        "    mrs   r1, apsr\n"
        "    push  {r1, r2}\n"
        "    mov   r0, r7\n"
        "    bl    lyf_eye\n"
        "    pop   {r1, r2}\n"
        "    cmp   r0, #0\n"
        "    beq   eye_off\n"
        "    msr   apsr_nzcvq, r1\n"
        "    pop   {r0, r1, r2, r3, ip, lr}\n"
        "    b     fw_cave4e\n"
        "eye_off:\n"
        "    msr   apsr_nzcvq, r1\n"
        "    pop   {r0, r1, r2, r3, ip, lr}\n"
        "    b     fw_eye_ret\n"
        ".global ly_cpsr\n"
        "ly_cpsr:\n"
        "    mrs   r0, cpsr\n"
        "    bx    lr\n"
        ".text\n");
