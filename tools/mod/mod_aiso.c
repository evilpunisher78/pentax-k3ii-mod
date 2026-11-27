/*
 * mod_aiso.c — Auto-ISO mit eigener Mindest-Verschlusszeit (Entwurf, nur Emulator; notes/stage_aiso.md).
 *
 * Hook HAISO 0x0250494C (Tail-Call `b 0x025047f0` am Ende von FUN_02504904) -> `b MAISO`. FUN_025047f0 liefert die
 * Schwelle "langsamste Zeit, bevor Auto-ISO die Empfindlichkeit anhebt" als Tv-Code (1/8 EV, Tv8 = 8*log2(1/t) + 68,
 * notes/feas_autoiso.md). Registervertrag: r0 = this (this+0xc = AE-Kontext ctx), lr = Ruecksprung in FUN_02504970 bzw.
 * FUN_02504cac, Rueckgabe r0 (sxth). Laeuft im AE-Task (Sucher und LV) bei jedem Belichtungszyklus.
 *
 * Die vorhandene Einstellung AUTO-ISO-Parameter (Setting 0x74: Slow 0xFF / Standard 0 / Fast 1, je Modus gebankt)
 * waehlt die Regel; die Regel je Stellung kommt aus MODCFG.INI (Getter mod_cfg_str der Stufe A):
 *     AISO_SLOW / AISO_STD / AISO_FAST = FW | 1/<N> | <k>XF        (k mit hoechstens einer Nachkommastelle, 0.1..10)
 *       FW     wie die Firmware (Steigung 3/4 ueber der Brennweite, Slow -1 EV, Fast +1 EV)
 *       1/250  feste Mindestzeit 1/N s (N 1..8000)
 *       2XF    Mindestzeit 1/(k*f) s, f = Brennweite in mm (ohne Crop-Faktor; 1.5XF = Kleinbild-Regel 1/f)
 *     AISO   = 0 schaltet den Blob ganz ab (immer Firmware). Ungueltige Werte gelten wie FW.
 *   Ohne INI-Eintrag gilt MA_DEF_* (mod_aiso_rule.h, Parser gemeinsam mit MALBL 2.06).
 * Brennweite: Objektiv mit Daten -> FLcode der Firmware (FUN_026c6c38, ~8*log2 f + 1). "Ohne Daten" genau wie
 * FUN_026c6c38 selbst: X = *(ctx+4), X+0xc1 == 0 und X+0xb8 == 0 (FUN_024ead64 setzt beide je AE-Zyklus aus dem
 * Objektivtyp; 0x026C6CB8..0x026C6CF0). Dann SR-Brennweite Setting 0x94 (Index in Tabelle 0x02A56196) statt der festen
 * 0x30 (~64 mm) der Firmware. Index ungueltig -> 0x30 wie die Firmware. (Entwurf rief FUN_026f5038: +280 B Stack.)
 * Eigene Regeln: Ergebnis auf [ctx+0x48, ctx+0x3c] begrenzt; Regel FW rechnet exakt wie 0x025048D4..0x025048FC (danach
 * begrenzt der Aufrufer wie im Original). Objektiv mit Daten + Regel FW -> unveraendert
 * die Original-Funktion 0x025047f0 (bytegleiches Verhalten).
 */
#include <stdint.h>

#define DRAM_LO      0x40000000u
#define DRAM_HI      0xC0000000u
#define SET_AISO     0x74
#define SET_FOCAL    0x94
#define FOCAL_N      38u
#define FL_NODATA    0x30
#define FL_MIN       0x19             /* 8 mm:  8*log2(8) + 1 */
#define FL_MAX       0x59             /* 2048 mm */
#define TV_OFF       68

extern int      fw_aiso_orig(uint32_t self);                 /* 0x025047F0 Original-Schwelle */
extern uint32_t fw_cam(void);                                /* 0x026F1708 Kamera-Singleton */
extern uint32_t fw_set_get(uint32_t cam, int id);            /* 0x026F1A50 Setting (aktuelle Bank) */
extern uint32_t fw_flcode(uint32_t ctx);                     /* 0x026C6C38 FLcode ~ 8*log2(f) + 1, 0x30 ohne Daten */
extern int      mod_cfg_str(const char *key, char *out, uint32_t n);   /* MODC-Sprungtabelle +0xC: Laenge oder -1 */
extern const uint16_t fw_focal_mm[];                         /* 0x02A56196 u16[38] */

#define RD32(a)    (*(volatile const uint32_t *)(uintptr_t)(a))
#define RDS16(a)   (*(volatile const int16_t *)(uintptr_t)(a))
#define RD8(a)     (*(volatile const uint8_t *)(uintptr_t)(a))

int ma_thresh(uint32_t self);

static int ptr_ok(uint32_t p, uint32_t span)
{
    return (p & 3u) == 0 && p >= DRAM_LO && p < DRAM_HI && span <= DRAM_HI - p;
}

/* round(8*log2(num/den)) fuer num, den in 1..2^24, ohne Division: Exponent per Schieben, Achtel per Vergleich mit
 * den Grenzen 2^((2k+1)/16) (Q30). */
static const uint32_t L8B[8] = {
    0x42D561B4u, 0x48E1E9BAu, 0x4F7A9930u, 0x56AC1F75u,
    0x5E8451D0u, 0x6712460Bu, 0x70666F76u, 0x7A92BE8Bu,
};

static int32_t l8(uint32_t num, uint32_t den)
{
    int32_t e = 0;
    uint64_t n = num, d = den;
    while (n >= (d << 1)) { d <<= 1; e++; }
    while (n < d) { n <<= 1; e--; }
    /* jetzt d <= n < 2d: Achtel k = Anzahl Grenzen, die n/d ueberschreitet */
    int32_t k = 0;
    for (int i = 0; i < 8; i++)
        if ((n << 30) >= d * (uint64_t)L8B[i]) k++;
    return 8 * e + k;
}

#define MOD_SW_RD(c, id) fw_set_get((c), (id))
#include "mod_aiso_rule.h"                 /* Regelparser, gemeinsam mit MALBL (2.06) */

static int32_t clamp(int32_t v, int32_t lo, int32_t hi)
{
    if (v < lo) v = lo;               /* wie FUN_026c67d0: erst Untergrenze, dann Obergrenze */
    if (v > hi) v = hi;
    return v;
}

__attribute__((noinline))
int ma_thresh(uint32_t self)
{
    if (aiso_off())
        return fw_aiso_orig(self);
    uint32_t cam = fw_cam();
    if (!ptr_ok(cam, 0x10u) || !ptr_ok(self, 0x10u))
        return fw_aiso_orig(self);
    uint32_t ctx = RD32(self + 0xCu);
    if (!ptr_ok(ctx, 0x4Cu))
        return fw_aiso_orig(self);
    uint32_t x = RD32(ctx + 4u);
    if (!ptr_ok(x, 0xC4u))
        return fw_aiso_orig(self);
    uint32_t s74 = fw_set_get(cam, SET_AISO) & 0xFFu;
    rule r = s74 == 0xFFu ? get_rule("AISO_SLOW", MA_DEF_SLOW)
           : s74 == 1u    ? get_rule("AISO_FAST", MA_DEF_FAST)
           :                get_rule("AISO_STD", MA_DEF_STD);
    int manual = RD8(x + 0xC1u) == 0u && RD8(x + 0xB8u) == 0u;     /* wie FUN_026c6c38: dann FLcode 0x30 */
    if (r.kind == 0 && !manual)
        return fw_aiso_orig(self);
    int32_t lo = RDS16(ctx + 0x48u), hi = RDS16(ctx + 0x3Cu);
    int32_t fl;
    if (!manual) {
        fl = (int32_t)(fw_flcode(ctx) & 0xFFFFu);
        if (fl < FL_MIN || fl > FL_MAX)                 /* unplausibel (review_aiso N2): wie ohne Daten -> SR */
            manual = 1;
    }
    if (manual) {
        uint32_t idx = fw_set_get(cam, SET_FOCAL) & 0xFFu;
        fl = idx < FOCAL_N ? l8(fw_focal_mm[idx], 1u) + 1 : FL_NODATA;
    }
    int32_t t;
    if (r.kind == 0) {                                  /* Firmware-Formel mit (SR-)Brennweite, exakt wie 0x025048D4.. */
        t = (int16_t)(0x60 + (((uint32_t)fl * 3u) >> 2));
        t = (int16_t)(clamp(t, lo, hi) - 8);
        if (s74 == 0xFFu) t -= 8;
        else if (s74 == 1u) t += 8;
        return (int16_t)t;                              /* Begrenzung macht der Aufrufer (0x1C..0xAC) wie im Original */
    } else if (r.kind == 1) {
        t = TV_OFF + l8(r.v, 1u);
    } else {
        t = TV_OFF + (fl - 1) + l8(r.v, 10u);
    }
    return (int16_t)clamp(t, lo, hi);
}

__asm__(".section .text.ma_entry,\"ax\",%progbits\n"
        ".arm\n"
        ".global ma_entry\n"
        "ma_entry:\n"
        "    b     ma_thresh\n"
        ".text\n");
