/*
 * mod_pkblk.c — Blob PKBLK (Stufe 2.36, notes/stage_pkblk.md, Machbarkeit notes/feas_peak_blink.md): blinkendes Fokus-Peaking.
 *
 * Patch HPKB @0x024E3184: Peaking-Getter FUN_024e3184 (`ldrb r0,[r0,#0xd4]; bx lr`) -> `b pkb_get`.
 * Aufrufer sind nur die Bildaufbereitung (FUN_024bb1f0 Zeilenwahl, FUN_024bb880 Aenderungserkennung, FUN_024d9d5c Kanten).
 * Live View (lvp+0x92), Peaking an und Schalter C5 Seite 2 "PEAKING BLINKT" (Setting 0x2AD Bit 5, wie 2.34): im Takt PEAK_BLINK ms
 * (MODCFG.INI, Default 250, geklemmt 100..1000) abwechselnd Original und 0. Die Firmware erkennt den Wechsel selbst
 * (Cache in FUN_024bb880 -> tuning+0x1b380) und laedt den Kantensatz neu wie bei einem Peaking-Wechsel von Hand.
 * Sonst (aus, nicht live = Aufnahme/RAW-Entwicklung, Schalter aus, Uhr nicht lesbar): Originalwert. Kein RAM-Zustand.
 */
#include <stdint.h>
#include "mod_sw.h"

extern int      fw_get_otm(uint32_t *systim);                        /* 0x024C4768 */
extern uint32_t fw_cam(void);                                        /* 0x026F1708 */
extern uint32_t fw_set_get(uint32_t cam, int id);                    /* 0x026F1A50 */
extern int32_t  mod_cfg_int(const char *key, int32_t def);           /* MODC2-Sprungtabelle +8 */

#define LVP_LIVE      0x92u           /* FUN_024e31a4 */
#define LVP_PEAK      0xD4u           /* Original-Getter */
#define DEF_MS        250
#define MIN_MS        100
#define MAX_MS        1000

/* n / d ohne __aeabi_uidiv (Schiebe-Subtrahier, d >= 1) */
static uint32_t udiv(uint32_t n, uint32_t d)
{
    uint32_t q = 0, r = 0;
    for (int i = 31; i >= 0; i--) {
        r = (r << 1) | ((n >> i) & 1u);
        if (r >= d) {
            r -= d;
            q |= 1u << i;
        }
    }
    return q;
}

__attribute__((used, noinline, section(".text.pkb_get")))
uint32_t pkb_get(const uint8_t *lvp)
{
    uint32_t v = lvp[LVP_PEAK];
    if (!v || !lvp[LVP_LIVE])
        return v;
    uint32_t cam = fw_cam();
    if (!cam || !(fw_set_get(cam, MOD_SW_ID) & MSW_BLINK))
        return v;
    uint32_t t[2] = { 0, 0 };
    if (fw_get_otm(t) != 0)
        return v;
    int32_t h = mod_cfg_int("PEAK_BLINK", DEF_MS);
    if (h < MIN_MS) h = MIN_MS;
    if (h > MAX_MS) h = MAX_MS;
    return (udiv(t[1], (uint32_t)h) & 1u) ? 0u : v;
}
