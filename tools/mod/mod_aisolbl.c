/*
 * mod_aisolbl.c — Blob MALBL (Stufe 2.06, notes/stage_aisolbl.md): AUTO-ISO-Dialog des Statusbilds zeigt die wirksame
 * Mindestzeit der eigenen Regel (AISO_SLOW/AISO_STD/AISO_FAST aus MODCFG.INI, Stufe 2.02) statt "Slow/Standard/Fast".
 *
 * Hook HALBL 0x023C2F50 in FUN_023c2ef0 (Fokus-ein des Unterdialogs Gruppe 0x131b, vtable 0x02A6022C +0x64):
 *     bl 0x024ed518  ->  bl MALBL      (r0 = Optionslisten-Widget 0x0131B007, r1 = Stellung 0xFF/0/1 aus this+0xe7)
 * Nach dem Aufruf sind r0..r3/r12 tot, Rueckgabe ungenutzt (notes/feas_aiso_label.md 2).
 *
 * Ablauf (immer genau EIN Aufruf des Originals FUN_024ed518 mit unveraenderten Argumenten):
 *  1. Steht im Textobjekt t = *(w+4) noch unsere Zeile (t+0x90 == Zeile im RAM): Cache w+0x25 = 0, damit das Original
 *     die Firmware-Zeile wirklich neu setzt.
 *  2. Original FUN_024ed518(w, val): Firmware-Label + Neuzeichnen; erst danach Modus t+0xac = gemerkter Firmware-Wert.
 *  3. Nur wenn MODC2-Block vorhanden, AISO != 0, Stellung 0xFF/0/1 und deren Regel nicht FW: Text in Englisch-Kodierung
 *     (ASCII - 0x1e, Ende 0) in den reservierten Teil des MODC2-Blocks, Zeile {&text}, erst Modus t+0xac = 1 (Spalte 0
 *     + englische Schrift in jeder Sprache), dann FUN_02873b08(t, &zeile, 4), FUN_0270aa64(w, 1).
 *  Invariante (review_aisolbl M1, Selbsttest per Schreibhook): t+0x90 == unsere Zeile => t+0xac == 1.
 *
 * Text: 1/N -> "1/Ns"; kXF -> N = round(k*f), f = Brennweite in mm; N >= 2 "1/Ns" (N > 8000 -> "1/8000s", die AE
 * begrenzt ohnehin auf ~1/8000), N = 1 -> "1s", N = 0 (k*f < 0.5) -> "Ts" mit T = round(1/(k*f)). Auch 1/1 -> "1s".
 * Brennweite wie die Firmware-GUI: Objektivtyp FUN_026f5038(cam) <= 2 -> SR-Brennweite Setting 0x94 (Index in Tabelle
 * 0x02A56196); sonst FUN_026fc290(cam) (mm*100, gleiche Rechnung FUN_026ec798 wie MakerNote 0x1d), gerundet auf mm;
 * ausserhalb 8..2048 mm (wie MAISO FL_MIN/FL_MAX) -> SR-Brennweite. Kein FUN_026c6c38 (AE-Kontext, im GUI tabu).
 *
 * RAM: MODC2-Block (mod_cfg2.h) res[8..15] = Offset 0x60..0x7F (32 B), siehe MALBL_* unten. Den Block gibt es genau
 * dann, wenn MODCFG.INI geladen wurde; ohne Block liefert mod_cfg_str -1 -> alle Regeln FW -> kein eigener Text noetig.
 * Block wird von MODC2 beim Anlegen genullt, nie freigegeben, res nie beschrieben. Kein Malloc, kein Datei-IO, kein
 * statischer Zustand im Flash.
 */
#include <stdint.h>
#include "mod_cfg2.h"

extern int      mod_cfg_str(const char *key, char *out, uint32_t n);   /* MODC2-Sprungtabelle +0xC */
extern uint32_t fw_cam(void);                                /* 0x026F1708 (auch unten, fuer MOD_SW) */
extern uint32_t fw_set_get(uint32_t cam, int id);            /* 0x026F1A50 */
#define MOD_SW_RD(c, id) fw_set_get((c), (id))
#include "mod_aiso_rule.h"                                            /* Parser identisch zu MAISO */

extern void     fw_lbl_orig(uint32_t w, uint32_t val);       /* 0x024ED518 Optionsliste: Label zum Wert setzen */
extern uint32_t fw_cam(void);                                /* 0x026F1708 Kamera-Singleton */
extern uint32_t fw_set_get(uint32_t cam, int id);            /* 0x026F1A50 Setting (aktuelle Bank) */
extern uint32_t fw_lens_type(uint32_t cam);                  /* 0x026F5038 Objektivtyp (Item 1), 0..2 = ohne Daten */
extern int32_t  fw_focal100(uint32_t cam);                   /* 0x026FC290 Brennweite mm*100, 0 ohne Daten */
extern void     fw_txt_set(uint32_t t, const void *row, uint32_t style);   /* 0x02873B08 t+0x84 = style, t+0x90 = row */
extern void     fw_redraw(uint32_t w, uint32_t on);          /* 0x0270AA64 w+0x1c = on (Neuzeichnen anfordern) */
extern const uint16_t fw_focal_mm[];                         /* 0x02A56196 u16[38] */

#define DRAM_LO      0x40000000u
#define DRAM_HI      0xC0000000u
#define SET_FOCAL    0x94
#define FOCAL_N      38u
#define LENS_NOFOCAL 2u
#define MM_MIN       8u               /* wie MAISO FL_MIN (0x19 ~ 8 mm) */
#define MM_MAX       2048u            /* wie MAISO FL_MAX (0x59 ~ 2048 mm) */
#define N_MAX        8000u
#define GLYPH_OFF    0x1e             /* Englisch-Spalte: Code = ASCII - 0x1e */
#define TXT_MODE_EN  1u               /* t+0xac = 1: Spalte 0, englische Schrift */
#define TXT_STYLE    4u               /* wie 0x024ED574 */

/* Reservierung im MODC2-Block (mod_cfg2.h res[8..15]) */
#define MALBL_OFF    (0x40u + 8u * 4u)                       /* 0x60 */
#define MALBL_ROW    0x00u            /* u32 Zeile[0] = &Text (Spalte 0) */
#define MALBL_MODE   0x04u            /* u8 Firmware-Wert t+0xac vor dem Umschalten */
#define MALBL_TXT    0x08u            /* Text, kodiert, 0-terminiert (max. 24 B) */
#define MALBL_TXTLEN 24u
_Static_assert(MALBL_OFF + MALBL_TXT + MALBL_TXTLEN == __builtin_offsetof(mod_blk, ent), "MALBL ragt in ent");
_Static_assert(__builtin_offsetof(mod_blk, res) + sizeof(((mod_blk *)0)->res) == MALBL_OFF + 0x20u, "res");

#define RD32(a)    (*(volatile const uint32_t *)(uintptr_t)(a))
#define RD8(a)     (*(volatile const uint8_t *)(uintptr_t)(a))
#define WR32(a, v) (*(volatile uint32_t *)(uintptr_t)(a) = (uint32_t)(v))
#define WR8(a, v)  (*(volatile uint8_t *)(uintptr_t)(a) = (uint8_t)(v))

void malbl_hook(uint32_t w, uint32_t val);

static int ptr_ok(uint32_t p, uint32_t span)
{
    return (p & 3u) == 0 && p >= DRAM_LO && p < DRAM_HI && span <= DRAM_HI - p;
}

/* Wie blk_get/blk_valid in mod_cfgd.c: Anker-Magic, Zeiger, Kopf (Magic/self/size/layout). -> Platz oder 0 */
static uint32_t slot_get(void)
{
    if (RD32(MOD2_ANCHOR) != MOD2_MAGIC)
        return 0;
    uint32_t p = RD32(MOD2_ANCHOR + MOD2_BLKPTR);
    if (!ptr_ok(p, MOD_BLK_SIZE))
        return 0;
    if (RD32(p) != MOD_BLK_MAGIC || RD32(p + 4) != p || RD32(p + 8) != MOD_BLK_SIZE || RD32(p + 12) != MOD_LAYOUT)
        return 0;
    return p + MALBL_OFF;
}

/* Dezimal ohne Division (v < 100000) */
static char *put_u(char *o, uint32_t v)
{
    static const uint32_t P[5] = { 10000u, 1000u, 100u, 10u, 1u };
    int started = 0;
    for (int i = 0; i < 5; i++) {
        uint32_t d = 0;
        while (v >= P[i]) { v -= P[i]; d++; }
        if (d || started || i == 4) {
            *o++ = (char)('0' + d);
            started = 1;
        }
    }
    return o;
}

/* x = Kehrwert der Zeit in Zehnteln (N*10 bzw. k10*mm) -> ASCII "1/Ns" | "1s" | "Ts", 0-terminiert */
__attribute__((noinline))
static void fmt_time(char *o, uint32_t x10)
{
    uint32_t n = (x10 + 5u) / 10u;                       /* round(x10/10), Konstante -> Multiplikation */
    if (n >= 2u) {
        if (n > N_MAX) n = N_MAX;
        *o++ = '1';
        *o++ = '/';
        o = put_u(o, n);
    } else if (n == 1u) {
        *o++ = '1';
    } else {                                             /* x10 1..4: T = round(10/x10) = 10, 5, 3, 3 */
        static const uint8_t T[5] = { 0, 10, 5, 3, 3 };
        o = put_u(o, T[x10 < 5u ? x10 : 0u]);
    }
    *o++ = 's';
    *o = 0;
}

/* Brennweite in mm wie die Firmware-GUI (0 = unbekannt) */
__attribute__((noinline))
static uint32_t focal_mm(uint32_t cam)
{
    uint32_t mm = 0;
    if (fw_lens_type(cam) > LENS_NOFOCAL) {
        int32_t c = fw_focal100(cam);
        if (c > 0) {
            mm = ((uint32_t)c + 50u) / 100u;
            if (mm < MM_MIN || mm > MM_MAX)
                mm = 0;
        }
    }
    if (mm == 0) {
        uint32_t idx = fw_set_get(cam, SET_FOCAL) & 0xFFu;
        if (idx < FOCAL_N)
            mm = fw_focal_mm[idx];
    }
    return mm;
}

/* -> Text (ASCII) fuer die Stellung oder 0 = Firmware-Label lassen */
__attribute__((noinline))
static int make_text(uint32_t val, char *a)
{
    if (val != 0xFFu && val > 1u)
        return 0;
    if (aiso_off())
        return 0;
    rule r = val == 0xFFu ? get_rule("AISO_SLOW", MA_DEF_SLOW)
           : val == 1u    ? get_rule("AISO_FAST", MA_DEF_FAST)
           :                get_rule("AISO_STD", MA_DEF_STD);
    if (r.kind == 1) {
        fmt_time(a, r.v * 10u);
        return 1;
    }
    if (r.kind != 2)
        return 0;
    uint32_t cam = fw_cam();
    if (!ptr_ok(cam, 0x3Cu))
        return 0;
    uint32_t mm = focal_mm(cam);
    if (mm == 0)
        return 0;
    fmt_time(a, r.v * mm);                               /* k10 * mm = 10 * k * f */
    return 1;
}

__attribute__((noinline))
void malbl_hook(uint32_t w, uint32_t val)
{
    uint32_t slot = slot_get();
    uint32_t t = 0;
    if (ptr_ok(w, 0x28u)) {
        t = RD32(w + 4u);
        if (!ptr_ok(t, 0xB0u))
            t = 0;
    }
    /* review_aisolbl M1: nie "Modus != 1 und unsere Zeile" gleichzeitig. Mit Modus 1 liest jeder Leser nur zeile[0]:
     * bei unserer Zeile &Text, bei einer Firmware-Zeile deren Spalte 0 (Englisch, gueltiger Stringzeiger). */
    int restore = 0;
    if (slot && t && RD32(t + 0x90u) == slot + MALBL_ROW) {     /* unsere Zeile steht noch (Modus 1) */
        restore = 1;
        WR8(w + 0x25u, 0);                                       /* Cache aus: Original setzt die Firmware-Zeile */
    }
    fw_lbl_orig(w, val);
    if (restore)                                                 /* erst jetzt (Firmware-Zeile steht) Modus zurueck */
        WR8(t + 0xACu, RD8(slot + MALBL_MODE));
    if (!slot || !t)
        return;
    char a[16];
    if (!make_text(val & 0xFFu, a))
        return;
    uint32_t i = 0;
    for (; i < MALBL_TXTLEN - 1u && a[i]; i++)
        WR8(slot + MALBL_TXT + i, (uint8_t)(a[i] - GLYPH_OFF));
    WR8(slot + MALBL_TXT + i, 0);
    WR8(slot + MALBL_MODE, RD8(t + 0xACu));                      /* Firmware-Modus (nach dem Restore gelesen) */
    WR32(slot + MALBL_ROW, slot + MALBL_TXT);
    WR8(t + 0xACu, TXT_MODE_EN);                                 /* ZUERST Modus 1 (Firmware-Zeile, Spalte 0 gueltig) */
    fw_txt_set(t, (const void *)(uintptr_t)(slot + MALBL_ROW), TXT_STYLE);   /* DANN unsere Zeile */
    fw_redraw(w, 1u);
}

__asm__(".section .text.malbl_entry,\"ax\",%progbits\n"
        ".arm\n"
        ".global malbl_entry\n"
        "malbl_entry:\n"
        "    b     malbl_hook\n"
        ".text\n");
