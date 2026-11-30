/*
 * mod_slap.c — Blob SLAP (Stufe 2.71 "slow_aperture", notes/stage_slow_aperture.md, Machbarkeit notes/feas_slow_aperture.md)
 * @0x02B52000. "Langsame Blende": Wartezeit zwischen Abblenden (Kmd 1) und Belichtung (Kmd 2) fuer Objektive mit
 * traegen Lamellen (Body 2026-11-30, M 50/1.4: Hebel frei -> ~0,4 s bis f/8).
 *
 * Patch HSLAP @0x02638598 in FUN_02637d80 (Capture-Task Prio 0xA), direkt hinter dem einzigen Kmd-1-Aufruf
 * `bl FUN_0258fee8` (0x02638594): `ldr r0,[sp,#0x6c]` -> `b SLAP+0`. Der Stub ruft slap_run(r4 = Capture-Objekt),
 * stellt r0..r3/ip/lr wieder her, fuehrt den Originalbefehl aus und springt nach 0x0263859C (alle Register wie Original).
 * Unabhaengig von HSHOT/MLAV (oeffentlich verwendbar).
 *
 * slap_run: nur wenn
 *   Schalter 0x2AD Bit 6 (M-Objektiv, C5 S.2 Zeile 7) && SLOW_APERTURE_MS (MODCFG.INI, 0..1500) > 0
 *   && in diesem Bild lief Kmd 1 (seq+0x34E != zuletzt gesehener Wert; nur FUN_0263fd84 zaehlt, einziger Weg 0x02638594)
 *   && Hebel frei (seq+0xE6 != 0)
 *   && Objektiv ohne A-Kontakt bzw. neben A (ae+0xC3 == 1, ae+0xB5 == 0, ae+0xB6 || ae+0xB7 = MLAV-Gate 4)
 *   && kein LV (Capture+0x340 == 0) && Verschluss wird benutzt (cps+0xCBD == 0)
 * wartet sie, bis Kmd 1 fertig ist (fe+0x37 != 1 = Meldung 0x400001: Spiegel oben, Hebel am Ziel; hoechstens 2000 ms),
 * prueft seq+0x4B4 == 0 (keine el. Blende) und schlaeft dann ms per FUN_0270bf34 (tk_dly_tsk-Huelle).
 * SLAP_LV (Stufe 2.73, notes/stage_mlav_lv.md): kein LV-Ausschluss mehr (LV-Aufnahme = FUN_02637d80 mit Kmd 1; der
 * Hebel ist im LV ab 2.73 frei, wenn MLAV gilt). Grund 7 kommt dann nicht mehr vor.
 * Diagnose: Satz SLAP_REC (0x40 B, Adresse per -DSLAP_REC, mod_slap.h), je Einschalten neu angelegt.
 * SLAP_MIN (Stufe 2.76, oeffentlich): Satz nur 0x10 B (Magic, Boot-Fingerabdruck, letztes otm, Kmd-1-Zaehler fuer
 * Grund 2), alle Diagnosefelder entfallen; Ablauf und Gruende unveraendert.
 *
 * SLAP_PROF (Stufe 2.75, notes/stage_slow_aperture.md Abschnitt 10): Wartezeit je Objektivprofil statt global.
 *   ms = 4. Feld des aktiven Profils (Setting 0x2AC, nur gueltig wenn seine Brennweite auf den SR-Index 0x94 faellt,
 *   wie prof_f10 in mod_mlav.c; Parser mod_lens.h -DML_DLY). SLOW_APERTURE_MS wird NICHT mehr gelesen (Grund 4 kommt
 *   nicht mehr vor). Neue Gruende: 11 kein gueltiges Profil, 12 Profil ohne Wartezeit (4. Feld fehlt oder 0),
 *   13 Blende offen (Setting 0x2AF == 0, kein gueltiger Blendencode oder <= Profil-Offenblende, Rechnung wie MLAV
 *   av_valid/av_open). Satz +0x34 = k | idx << 8 | 0x2AF << 16 | Av_offen << 24, +0x38 = Profil-Offenblende F*10.
 */
#include <stdint.h>
#include "mod_sw.h"
#include "mod_cfg2.h"
#include "mod_slap.h"
#ifdef SLAP_PROF
#ifndef ML_DLY
#define ML_DLY 1
#endif
#include "mod_lens.h"
#endif

extern uint32_t fw_cam(void);                                        /* 0x026F1708 */
extern uint32_t fw_set_cur(uint32_t cam, uint32_t id);               /* 0x026F1A50, 0x2AD global */
extern int32_t  mod_cfg_int(const char *key, int32_t def);           /* MODC2-Sprungtabelle +8 */
extern uint32_t fw_dly(uint32_t ms);                                 /* FUN_0270bf34 */

#define DRAM_LO    0x40000000u
#define DRAM_HI    0xC0000000u
#define RD32(a)    (*(volatile const uint32_t *)(uintptr_t)(a))
#define RD16(a)    (*(volatile const uint16_t *)(uintptr_t)(a))
#define RD8(a)     (*(volatile const uint8_t *)(uintptr_t)(a))
#define WR32(a, v) (*(volatile uint32_t *)(uintptr_t)(a) = (v))

/* Capture-Objekt (r4 von FUN_02637d80) */
#define CAP_CPS    0x30u            /* 0x02638588 ldr r0,[r4,#0x30] = cps (1. Argument FUN_0258fee8) */
#define CAP_AE     0x54u
#define CAP_LV     0x340u
/* cps / Front-End / Sequenz */
#define CPS_FE     0x44u            /* FUN_0258fee8 -> FUN_0251a9e8([cps+0x44]) */
#define CPS_NOSH   0xCBDu           /* != 0: kein Kmd 2 (FUN_02591eb8) */
#define FE_SEQ     0x20u
#define FE_STATE   0x37u            /* 1 = Kmd 1 offen (FUN_0251a9e8), 0 nach 0x400001 (FUN_0251a504) */
#define SEQ_E6     0xE6u
#define SEQ_E8     0xE8u
#define SEQ_F3     0xF3u
#define SEQ_F4     0xF4u
#define SEQ_KCNT   0x34Eu           /* u16, ++ in FUN_0263fd84 */
#define SEQ_EAP    0x4B4u           /* 1 = elektronische Blende (Objektivdienst) */
/* ae */
#define AE_RT0     0xB5u
#define AE_RT1     0xB6u
#define AE_RT2     0xB7u
#define AE_WA      0xC3u

#define K_OTM      0x403081E0u      /* Kernel-ms lo32 */
#ifdef SLAP_MIN
#define DWR32(a, v) ((void)0)       /* 2.76: Diagnosefelder entfallen */
#else
#define DWR32(a, v) WR32(a, v)
#endif
#define KMD1_TMO   2000u

#ifdef SLAP_PROF
extern const uint16_t fw_ftab[];                                     /* 0x02A54DB8 F*10-Tabellen */
extern const uint16_t fw_focal_mm[];                                 /* 0x02A56196 SR-Brennweiten */
#define PROF_ID    0x2ACu
#define FOCAL_ID   0x94u
#define AV_ID      0x2AFu
#define FOC_N      38u
#define AV_MIN     0x44u
#define AV_MAX     0x94u

/* wie mod_mlav.c (av_thr/av_valid/av_open, Builder prueft gegen MLAV) */
static const uint16_t av_thr[80] = {
    103, 107, 112, 117, 122, 127, 133, 139, 145, 151, 158, 165, 172, 180, 188, 196, 205, 214, 223, 233,
    244, 254, 266, 277, 290, 302, 316, 330, 344, 359, 375, 392, 409, 427, 446, 466, 487, 508, 531, 554,
    579, 604, 631, 659, 688, 718, 750, 783, 818, 854, 892, 931, 973, 1016, 1061, 1108, 1157, 1208, 1261, 1317,
    1375, 1436, 1500, 1566, 1636, 1708, 1784, 1862, 1945, 2031, 2121, 2215, 2313, 2415, 2522, 2634, 2750, 2872, 2999, 3132,
};

static uint32_t av_valid(uint32_t av)
{
    uint32_t m = av & 7u;
    if (av < AV_MIN || av > AV_MAX)
        return 0;
    if (m == 0u || m == 4u)
        return fw_ftab[av - 0x43u];
    if (m == 1u || m == 7u)
        return fw_ftab[0x6Cu + av - 0x43u];
    return 0;
}

static uint32_t av_open(uint32_t f10)
{
    uint32_t x = f10 * 10u, k = 0;
    while (k < 80u && x >= av_thr[k])
        k++;
    return AV_MIN + k;
}
#endif

static int ptr_ok(uint32_t p, uint32_t span)
{
    return (p & 3u) == 0 && p >= DRAM_LO && p < DRAM_HI && span <= DRAM_HI - p;
}

static uint32_t otm(void)
{
    return RD32(K_OTM);
}

/* Diagnosesatz; neu bei fehlender Magic, anderem Boot-Fingerabdruck oder Neustart (letztes otm > jetzt + 10 s) */
static uint32_t rec_get(uint32_t now)
{
    uint32_t a = SLAP_REC, fp = RD32(MOD2_ANCHOR) == MOD2_MAGIC ? RD32(MOD2_ANCHOR + 0x14u) : 0u;
    uint32_t last = RD32(a + SR_LAST);
    if (RD32(a + SR_MAGIC) != SLAP_MAGIC || RD32(a + SR_FP) != fp || (last > now && last - now > 10000u)) {
        for (uint32_t i = 0; i < SLAP_REC_SIZE; i += 4)
            WR32(a + i, 0);
        WR32(a + SR_FP, fp);
        WR32(a + SR_KLAST, 0xFFFFFFFFu);
        WR32(a + SR_MAGIC, SLAP_MAGIC);
    }
    WR32(a + SR_LAST, now);
    return a;
}

static uint32_t why(uint32_t a, uint32_t r)
{
    (void)a;
    DWR32(a + SR_WHY, r);
    return r;
}

__attribute__((used, noinline))
uint32_t slap_run(uint32_t cap)
{
    uint32_t now = otm(), a = rec_get(now), cps, fe, seq, ae, k, ms, cam, t0, t1;
    int32_t v;
    DWR32(a + SR_RUNS, RD32(a + SR_RUNS) + 1u);
    if (!ptr_ok(cap, CAP_LV + 4u) || !ptr_ok(cps = RD32(cap + CAP_CPS), CPS_NOSH + 1u) ||
        !ptr_ok(fe = RD32(cps + CPS_FE), 0x40u) || !ptr_ok(seq = RD32(fe + FE_SEQ), SEQ_EAP + 1u))
        return why(a, W_PTR);
    k = RD16(seq + SEQ_KCNT);
    {
        uint32_t kl = RD32(a + SR_KLAST);
        WR32(a + SR_KLAST, k);
        DWR32(a + SR_SEQ, RD8(seq + SEQ_E6) | RD8(seq + SEQ_F4) << 8 | RD8(seq + SEQ_E8) << 16 | RD8(seq + SEQ_F3) << 24);
        if (kl == k)
            return why(a, W_NOKMD1);
    }
    cam = fw_cam();
    if (!cam || !(fw_set_cur(cam, MOD_SW_ID) & MSW_MAPV))
        return why(a, W_SWITCH);
#ifdef SLAP_PROF
    {
        ml_prof p;
        uint32_t k = fw_set_cur(cam, PROF_ID) & 0xFFu, idx = fw_set_cur(cam, FOCAL_ID) & 0xFFu, s, op;
        (void)v;
        DWR32(a + SR_PROF, k | idx << 8);
        DWR32(a + SR_PF10, 0u);
        DWR32(a + SR_CFG, 0u);
        if (k < 1u || k > ML_MAX || idx >= FOC_N || !ml_get(k, &p) || ml_nearest(fw_focal_mm, FOC_N, p.mm) != idx)
            return why(a, W_NOPROF);
        DWR32(a + SR_PF10, p.f10);
        ms = p.dly > SLAP_MAX_MS ? SLAP_MAX_MS : p.dly;
        DWR32(a + SR_CFG, ms);
        if (!ms)
            return why(a, W_NODLY);
        s = fw_set_cur(cam, AV_ID) & 0xFFu;
        op = av_open(p.f10);
        DWR32(a + SR_PROF, k | idx << 8 | s << 16 | (op & 0xFFu) << 24);
        if (s == 0u || !av_valid(s) || s <= op)
            return why(a, W_OPEN);
    }
#else
    v = mod_cfg_int("SLOW_APERTURE_MS", 0);
    ms = v <= 0 ? 0u : ((uint32_t)v > SLAP_MAX_MS ? SLAP_MAX_MS : (uint32_t)v);
    DWR32(a + SR_CFG, ms);
    if (!ms)
        return why(a, W_OFF);
#endif
    if (RD8(seq + SEQ_E6) == 0u)
        return why(a, W_LEVER);
    ae = RD32(cap + CAP_AE);
    if (!ptr_ok(ae, 0x100u) || RD8(ae + AE_WA) != 1u || RD8(ae + AE_RT0) != 0u ||
        (RD8(ae + AE_RT1) == 0u && RD8(ae + AE_RT2) == 0u))
        return why(a, W_LENS);
#ifndef SLAP_LV
    if (RD8(cap + CAP_LV) != 0u)
        return why(a, W_LV);
#endif
    if (RD8(cps + CPS_NOSH) != 0u)
        return why(a, W_NOSHUT);
    t0 = otm();
    while (RD8(fe + FE_STATE) == 1u) {
        if (otm() - t0 >= KMD1_TMO) {
            DWR32(a + SR_TMO, RD32(a + SR_TMO) + 1u);
            return why(a, W_TMO);
        }
        fw_dly(1u);
    }
    t1 = otm();
    (void)t1;
    DWR32(a + SR_KWAIT, t1 - t0);
    DWR32(a + SR_SEQ, RD8(seq + SEQ_E6) | RD8(seq + SEQ_F4) << 8 | RD8(seq + SEQ_E8) << 16 | RD8(seq + SEQ_F3) << 24);
    if (RD8(seq + SEQ_EAP) != 0u)
        return why(a, W_EAP);
    fw_dly(ms);
    now = otm();
    DWR32(a + SR_MS, now - t1);
    DWR32(a + SR_SUM, RD32(a + SR_SUM) + (now - t1));
    DWR32(a + SR_N, RD32(a + SR_N) + 1u);
    WR32(a + SR_LAST, now);
    return why(a, W_DONE);
}

/* ---------------------------------------------------------------------------------------------------------------------
 * Einsprung (ARM): HSLAP 0x02638598 `b SLAP+0`. r4 = Capture-Objekt. Register und Flags wie nach dem Originalbefehl
 * (Flags setzt 0x0263859C `cmp r0,#0` ohnehin neu).
 */
__asm__(".section .text.slap_entry,\"ax\",%progbits\n"
        ".arm\n"
        ".global slap_entry\n"
        "slap_entry:\n"
        "    push  {r0, r1, r2, r3, ip, lr}\n"
        "    mov   r0, r4\n"
        "    bl    slap_run\n"
        "    pop   {r0, r1, r2, r3, ip, lr}\n"
        "    ldr   r0, [sp, #0x6c]\n"          /* Originalbefehl 0x02638598 */
        "    b     fw_ret\n"                   /* 0x0263859C */
        ".text\n");
