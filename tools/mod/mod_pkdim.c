/*
 * mod_pkdim.c — Blob PKDIM (Stufe 2.34, notes/stage_pkdim.md): Fokus-Peaking mit dunklem/grauem Grundbild
 * (Naeherung an "Extract Edge" der KP, notes/kp_peaking_magnification.md; Mechanismus notes/agent_PC2_dimmed_base.md).
 *
 * Hook HPKD @0x024BAECC in FUN_024bac88 (Image-Tuning, LV und Aufnahme): `bl 0x024c2774` (Farbe/YC berechnen) -> `bl pkd_entry`.
 * pkd_entry ruft das Original mit unveraenderten r0..r2 und danach pkd_after(Farbeinheit, LV-Parameter):
 *   - nur live (lvp+0x92), nicht im CAF-Scan (lvp+0xd5), Peaking an (lvp+0xd4) und Schalter C5 Seite 2 "PEAKING DUNKEL"
 *     (Setting 0x2AD Bit 5): YC-Matrix (Farbeinheit+0x24, 3x3 s16 Q12, Zeilen Y/Cb/Cr) skalieren: Y-Zeile x PEAK_Y %,
 *     Cb/Cr-Zeilen x PEAK_C % (MODCFG.INI, Default 50 / 0 = halb so hell und grau; ohne INI die Defaults).
 *     Das ist dieselbe Bedingung, mit der FUN_024bb1f0 die Peaking-Zeile 2 waehlt -> Aufnahme/RAW nie betroffen.
 *   - Apply-Dirty der Farbeinheit (tuning+6) setzen, wenn gedimmt wurde oder sich Peaking/CAF geaendert hat
 *     (tuning+0x1b380); ein Peaking-Wechsel setzt es in der Firmware nicht (FUN_024bb880), sonst bliebe die alte
 *     Matrix in der Hardware. Im CAF-Scan wird nichts gesetzt (Firmware haelt +6 dort bewusst 0).
 * Die YC-Matrix wird bei jedem Lauf von FUN_024c2774 frisch berechnet -> kein eigener Zustand, keine Akkumulation.
 */
#include <stdint.h>
#include "mod_sw.h"

extern void     fw_color(void *unit, uint32_t sat_hue, void *p);     /* 0x024C2774 Original */
extern uint32_t fw_cam(void);                                        /* 0x026F1708 */
extern uint32_t fw_set_get(uint32_t cam, int id);                    /* 0x026F1A50 */
extern int32_t  mod_cfg_int(const char *key, int32_t def);           /* MODC2-Sprungtabelle +8 */

#define UNIT_OFF      0x164u          /* Farbeinheit = tuning + 0x164 */
#define TUN_APPLY_COL 6u              /* Apply-Dirty Farbe (FUN_024bcd24 -> FUN_024c2c18) */
#define TUN_CHG_ROW   0x1B380u        /* Peaking/CAF geaendert (FUN_024bb880) */
#define UNIT_YC       0x24u           /* 9 x s16 Q12 */
#define LVP_LIVE      0x92u           /* FUN_024e31a4 */
#define LVP_PEAK      0xD4u           /* FUN_024e3184 */
#define LVP_CAF       0xD5u           /* FUN_024e318c */
#define DEF_Y         50
#define DEF_C         0

__asm__(
    ".section .text.pkd_entry,\"ax\",%progbits\n"
    ".arm\n"
    ".global pkd_entry\n"
    "pkd_entry:\n"
    "    ldr   r3, [sp, #4]\n"           /* param_2 (LV-Parameter) aus dem Frame von FUN_024bac88: push 14 Reg., kein sub sp */
    "    push  {r0, r3, r4, lr}\n"
    "    bl    fw_color\n"               /* Original, r0..r2 unveraendert */
    "    pop   {r0, r1, r4, lr}\n"
    "    b     pkd_after\n"
);

/* Prozent 0..100 -> Q8 0..256 ohne Division: p * 2622 >> 10 (50 -> 128, 100 -> 256) */
static int32_t q8(const char *key, int32_t def)
{
    int32_t p = mod_cfg_int(key, def);
    if (p < 0) p = 0;
    if (p > 100) p = 100;
    return (p * 2622) >> 10;
}

static int16_t scale(int16_t v, int32_t k)
{
    int32_t x = (int32_t)v * k;
    return (int16_t)((x + 128) >> 8);
}

__attribute__((used, noinline))
void pkd_after(uint8_t *unit, const uint8_t *lvp)
{
    if (!unit || !lvp)
        return;
    uint8_t *tun = unit - UNIT_OFF;
    if (!lvp[LVP_LIVE] || lvp[LVP_CAF])
        return;                                          /* Aufnahme/Entwicklung bzw. CAF-Scan: wie Firmware */
    int dim = 0;
    if (lvp[LVP_PEAK]) {
        uint32_t cam = fw_cam();
        dim = cam && (fw_set_get(cam, MOD_SW_ID) & MSW_PEAK);
    }
    if (dim) {
        int16_t *yc = (int16_t *)(unit + UNIT_YC);
        int32_t ky = q8("PEAK_Y", DEF_Y), kc = q8("PEAK_C", DEF_C);
        for (int i = 0; i < 9; i++)
            yc[i] = scale(yc[i], i < 3 ? ky : kc);
    }
    if (dim || tun[TUN_CHG_ROW])
        tun[TUN_APPLY_COL] = 1;
}
