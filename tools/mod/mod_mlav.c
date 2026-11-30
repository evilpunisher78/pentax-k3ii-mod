/*
 * mod_mlav.c — Blob MLAV (Stufe 2.58 "mlens_av", notes/stage_mlens_av.md) @0x02B4D000, im MLAP-Slot 0x02B4C000..0x02B4FFFF
 * hinter MLAP (2.56, unveraendert). Machbarkeit: notes/feas_mlens_av.md, Review: notes/review_mlens_av.md.
 *
 * Av mit Objektiven ohne A-Kontakte (Arbeitsblenden-Kontakt ae+0xC3 == 1): die Firmware misst im Sucher offen, rechnet
 * Tv = Ev - Av_ref und gibt dem Blendenhebel 0 Schritte (Aufnahme offen). Mit Schalter 0x2AD Bit 6 und eingestellter
 * Blende (Setting 0x2AF, 2.56) > Profil-Offenblende:
 *   HAVT 0x025028E0 (FUN_02502894, 'cmp r6,#1' -> bl havt_stub): Av_ref += delta = Av_rad - Av_offen -> Tv-Wert kleiner
 *        = Belichtungszeit LAENGER (abgeblendet braucht mehr Licht). Jeder Modus-0-Aufruf (Tv-Rechnung) schreibt das
 *        Ergebnis in den Merker PEND.
 *   HAVL 0x024E9308 (FUN_024e9214, 'bne 0x024E92F4' -> b havl_stub): Hebel = FUN_024e9200 (0x54/0x48 wie M ohne A)
 *        genau dann, wenn das zuletzt festgeschriebene Tv mit Verschiebung gerechnet wurde (Review M2):
 *        - normaler Durchlauf (Aufrufer FUN_024e9310, Rueckkehr 0x024E934C): COMMIT = PEND (Tv dieses Durchlaufs),
 *          PEND = 0 (verbraucht);
 *        - Hebel-only-Durchlauf (FUN_02534b54 0x025354C8, kein Programm, Tv alt): Hebel = COMMIT.
 *        HAVL rechnet das Gate nicht selbst, verlangt aber im laufenden Durchlauf ctx+0x68 == 9 und ctx+0x40 == 0xA
 *        (Review R2: ein veralteter PEND/COMMIT gibt ausserhalb des Arbeitsblenden-Av nie frei).
 *   HAVP 0x02636790 (FUN_02636694 Abblendmessung Bit 0x40, 'bl FUN_024eb934' -> bl havp_stub): ist der Hebelwert nur
 *        wegen MLAV frei (COMMIT, c3 == 1, nicht 0x11), bekommt Kmd 8 den Originalwert 0 -> keine Abblendung (Review M1).
 * Gate G (mlav_delta) zusaetzlich falsch, solange Capture+0x380 Bit 0x40/0x80 (Abblend-/Vorschau-Anforderung) ansteht
 * und HOLD_MS danach (abgeblendete Messung nicht mit Verschiebung verrechnen).
 *
 * RAM: MODC2-Block (mod_cfg2.h) res[2..4] = +0x48 PEND, +0x4C COMMIT, +0x50 HOLD (ms|1). Von MODC2 beim Anlegen genullt,
 * sonst von keinem Blob benutzt (res[0..1] MLVQ, res[8..15] MALBL). Ohne Block (ohne INI) gibt es kein Profil -> G
 * immer falsch, HAVL/HAVP Original.
 *
 * Gate G (alle):
 *   Zeiger: prog = [ae+0x14], ctx = [ae+0x1C], [prog+4] == ae, [prog+0xC] == ctx (in HAVT zusaetzlich [ae+0x14] == prog)
 *   ae+0xC3 == 1, ae+0xB5 == 0, ae+0xB6 || ae+0xB7 (RomType 1/2)
 *   ctx+0x68 == 9 && ctx+0x40 == 0xA (Arbeitsblenden-Programm, Item 0 "Av ohne A")
 *   ae+0x85 == 0 (Movie, FUN_02597d10), ae+0xA3 == 0 (AE waehlt Blitzprogramm, FUN_024e9d78)
 *   Capture-Objekt [FUN_024f1748()+0x18] (FUN_0272d844) gueltig, +0x340 == 0 (LV-Sitzung), +0x380 & 0xC0 == 0 und
 *   seit dem letzten Sehen >= HOLD_MS vergangen
 *   Setting 0x2AD Bit 6, Profil-Offenblende bekannt (LENSn passend zur SR-Brennweite, >= F1.0), 0x2AF gueltig > Offenblende
 * Kein .data/.bss, kein Datei-IO, kein Malloc, keine Division.
 *
 * MLAV_CAMITEM (Stufe 2.61 "mlav_fix", notes/stage_mlav_fix.md, Body 2.59: ctx+0x40 = 0 in Av mit M 50/1.4):
 * ctx+0x40 ist NICHT der Modus, sondern Item 0 des AE-Einstellblocks (FUN_02533b90 0x02533DF0 -> 0x02533E64). Der Modus
 * (Item 0 des Kamerazustands, 0xA = Av ohne A) kommt aus FUN_026ec280(0x4047B284, 0) (0x02533EE0, Switch 0x02533F44).
 * Mit MLAV_CAMITEM pruefen Gate und HAVL diesen Wert; die Diagnose zeichnet Code/Modus bei JEDEM Aufruf auf.
 *
 * MLAV_SHOT (Stufe 2.63 "mlav_fix2", notes/stage_mlav_fix2.md, Body 2.61: Av f/8 -> Zeit 1/8 s (HAVT wirkt), Bild
 * aber offen = ueberbelichtet): zusaetzlicher Hook HSHOT 0x02638594 in FUN_02637d80 ('bl FUN_0258fee8', einziger Weg zu
 * Kmd 1 FUN_0251a9e8 -> FUN_0263fd84 +0xE6) -> bl MLAV+0x10. Dort steht der Hebelwert, mit dem die Aufnahme WIRKLICH
 * faehrt (r3 = [sp+0x58], nach allen Firmware-Ueberschreibungen inkl. LV -> 0). mlav_shot gibt ihn frei (FUN_024e9200,
 * 0x48/0x54 wie M), wenn er 0 ist und die Aufnahme mit verschobenem Tv laeuft: Tv der Aufnahme (Item 4 = [sp+0x90])
 * == Tv des letzten HAVL-Normaldurchlaufs mit Freigabe (Satz S) und kein juengerer Normaldurchlauf ohne Freigabe mit
 * demselben Tv (Satz U); dazu statisch wie G (c3/RomType/Code 9/Modus 0xA/kein Movie/Blitz, Schalter, Profil, Rad >
 * offen) und Firmware-LV FUN_02754ba4(FUN_02704458()) == 0, Faehigkeit 0x79 aus, sb != 0. Aufzeichnung (Satz S/U, Shot-
 * Satz, HAVL-Ring) im stg-Bereich des MODC2-Blocks (+0x800, nur nach t_load != 0 = Parser fertig; nur Boot-Task nutzt
 * stg, und die parkt danach).
 *
 * MLAV_LV (Stufe 2.73 "mlav_lv", notes/stage_mlav_lv.md): Gate G (Schritt 16) und HSHOT (Grund 13) schliessen eine
 * LV-Sitzung (Capture+0x340) nicht mehr aus. Im LV bleibt das Objektiv offen (LV-Start Kmd 7 mit 0, LV-Blende
 * 0x02636FD0 gibt bei c3 nur fuer Av 0xFF frei), der LV-Bv ist also wie im Sucher die Offenblenden-Messung -> gleiche
 * Verschiebung; die LV-Aufnahme laeuft ueber FUN_02637d80 mit Kmd 1 (Hebel aus Item 0x1f) wie im Sucher.
 *
 * Sprungtabelle:
 *   +0x00 havt_stub  bl von 0x025028E0
 *   +0x04 havl_stub  b  von 0x024E9308
 *   +0x08 havp_stub  bl von 0x02636790
 *   +0x0C (nur private Diagnose-Stufen; sonst Platzhalter 'bx lr', nie angesprungen)
 *   +0x10 shot_stub  (MLAV_SHOT) bl von 0x02638594
 *
 * MLAV_LATCH (Stufe 2.76, oeffentliche Fassung): HSHOT braucht nur die Saetze S/U (letzter HAVL-Normaldurchlauf mit bzw.
 * ohne Freigabe: ae|1 und Tv). Sie liegen im MODC2-Block res[5..7] (+0x54 S.ae|1, +0x58 U.ae|1, +0x5C S.tv, +0x5D U.tv,
 * +0x5E 1 = U ist der juengere), keine Aufzeichnung, kein stg-Bereich. Unterschied zu den Zeitstempeln der privaten
 * Stufen: werden S und U in derselben Millisekunde geschrieben, gilt der zuletzt geschriebene als juenger (privat: U).
 * Ohne MODC2-Block (keine INI) -> Grund 10 (wie privat vor dem Laden der INI).
 */
#include <stdint.h>
#include "mod_lens.h"
#include "mod_sw.h"
#include "mod_cfg2.h"

#define P2_ID      0x2ADu
#define AV_ID      0x2AFu
#define FOCAL_ID   0x94u
#define FOC_N      38u
#define AV_MIN     0x44u
#define AV_MAX     0x94u
#define DRAM_LO    0x40000000u
#define DRAM_HI    0xC0000000u
#define RD32(a)    (*(volatile const uint32_t *)(uintptr_t)(a))
#define RD16(a)    (*(volatile const uint16_t *)(uintptr_t)(a))
#define RD8(a)     (*(volatile const uint8_t *)(uintptr_t)(a))

/* ae (AE-Zustand, FUN_024e9214/FUN_024e9d78) */
#define AE_PROG    0x14u
#define AE_CTX     0x1Cu
#define AE_MOVIE   0x85u
#define AE_FLASH   0xA3u
#define AE_RT0     0xB5u
#define AE_RT1     0xB6u
#define AE_RT2     0xB7u
#define AE_WA      0xC3u
/* prog (FUN_02502894) */
#define PR_AE      0x04u
#define PR_CTX     0x0Cu
/* ctx */
#define CTX_ITEM0  0x40u
#define CTX_CODE   0x68u
/* Capture-Objekt */
#define CAP_LV     0x340u
#ifdef MLAV_LV
#define CAP_LV_BLOCKS(cap) 0            /* 2.73: LV-Sitzung schliesst Gate G / HSHOT nicht mehr aus */
#else
#define CAP_LV_BLOCKS(cap) (RD8((cap) + CAP_LV) != 0u)
#endif
#define CAP_REQ    0x380u           /* Anforderungsmaske (FUN_02630db0 setzt, FUN_02636694 loescht am Ende) */
#define REQ_STOP   0xC0u            /* 0x40 Abblendmessung (Kmd 8 mit ctx+0x3e), 0x80 ganz abblenden (Kmd 8 mit 0xFF) */
/* Merker im MODC2-Block */
#define M_PEND     0x48u
#define M_COMMIT   0x4Cu
#define M_HOLD     0x50u
#define HOLD_MS    500u
#define K_OTM      0x403081E0u      /* Kernel-ms lo32 */
#define RET_NORM   0x024E934Cu      /* Rueckkehr in FUN_024e9310 = normaler Durchlauf */
#define WR32(a, v) (*(volatile uint32_t *)(uintptr_t)(a) = (v))


/* Firmware (mod_mlav.ld) */
extern void    *fw_cam(void);                                        /* FUN_026f1708 */
extern uint32_t fw_set_cur(void *cam, uint32_t id);                  /* FUN_026f1a50 */
extern uint32_t fw_app(void);                                        /* FUN_024f1748 App-Singleton */
extern uint32_t fw_cap(uint32_t app);                                /* FUN_0272d844: [app+0x18] Capture-Objekt */
extern const uint16_t fw_ftab[];                                     /* 0x02A54DB8 */
extern const uint16_t fw_focal_mm[];                                 /* 0x02A56196 */
#ifdef MLAV_CAMITEM
extern uint32_t fw_item(uint32_t blk, uint32_t item);                /* FUN_026ec280 Item-Getter (rein lesend) */
#define CAM_STATE  0x4047B284u      /* Kamerazustand (Literal 0x02534B20, FUN_02533b90 0x02533EE0) */
#define AV_NOA     0xAu             /* Item 0 0xA = Av ohne A-Stellung -> Code 9 (0x02534000) */
static uint32_t mode_item(void)
{
    return fw_item(CAM_STATE, 0) & 0xFFFFu;
}
#define ITEM0(ctx) mode_item()
#else
#define ITEM0(ctx) RD16((ctx) + CTX_ITEM0)
#endif


#ifdef MLAV_SHOT
extern uint32_t fw_cfgobj(void);                                     /* FUN_02704458 Konfig-Singleton */
extern uint32_t fw_lv_on(uint32_t cfg);                              /* FUN_02754ba4: ldrb [cfg+0x20] (LV, 0x02638510) */
extern uint32_t fw_capab(uint32_t cfg, uint32_t id);                 /* FUN_02706b30 Faehigkeit (0x026383F8: 0x79) */
#define CTX_TV     0x22u            /* Tv (FUN_026c78c0) = AE-Item 4 = Aufnahme-Item 4 [sp+0x90] */
#define SH_BASE    0x800u           /* MODC2 stg[] (Parser-Arbeitskopie, nach t_load frei) */
#define SH_TLOAD   0x1Cu
#define SH_MAGIC   0x3353564Du      /* "MVS3" */
/* +0x00 magic, +0x04 Shot-Zaehler, +0x05 Hebel ein, +0x06 Hebel aus, +0x07 Grund (0 = frei gegeben),
 * +0x08 sb, +0x09 Tv Aufnahme, +0x0A Cap+0x340, +0x0B Cap+0x380 &0xFF, +0x0C COMMIT, +0x10 PEND, +0x14 t (ms),
 * +0x18 S.tag, +0x1C S.tv, +0x20 S.t, +0x24 U.tag, +0x28 U.tv, +0x2C U.t,
 * +0x30 Ring-Index, +0x31 Code, +0x32 Modus-Item, +0x33 delta statisch, +0x34 HAVL-Aufrufe (u32),
 * +0x40 Ring 16 x 8: u16 t, u16 Rueckkehr lo16, u8 Code, u8 Flags (1 av, 2 dec, 4 normal, 8 PEND==ae, 0x10 COMMIT==ae),
 *       u8 ctx+0x22, u8 Rueckgabe (1 = frei) */
#define SH_N       0x04u
#define SH_LIN     0x05u
#define SH_LOUT    0x06u
#define SH_WHY     0x07u
#define SH_SB      0x08u
#define SH_TV      0x09u
#define SH_LV      0x0Au
#define SH_REQ     0x0Bu
#define SH_COMMIT  0x0Cu
#define SH_PEND    0x10u
#define SH_T       0x14u
#define SH_S       0x18u
#define SH_U       0x24u
#define SH_RI      0x30u
#define SH_CODE    0x31u
#define SH_MODE    0x32u
#define SH_DS      0x33u
#define SH_NL      0x34u
#define SH_RING    0x40u
#define SH_RN      16u
/* 2.76: Saetze S/U im MODC2-Block res[5..7] (sonst ungenutzt; private Stufen: Diagnose) */
#define L_S        0x54u            /* ae|1 des letzten Normaldurchlaufs MIT Freigabe (Satz S), 0 = keiner */
#define L_U        0x58u            /* ae|1 des letzten Normaldurchlaufs OHNE Freigabe (Satz U), 0 = keiner */
#define L_STV      0x5Cu            /* u8 Tv von S */
#define L_UTV      0x5Du            /* u8 Tv von U */
#define L_UNEW     0x5Eu            /* 1 = U zuletzt geschrieben (juenger als S), 0 = S */
#endif

/* wie mod_mlens.c (2.56), Builder prueft gegen Formel und Modell */
static const uint16_t av_thr[80] = {
    103, 107, 112, 117, 122, 127, 133, 139, 145, 151, 158, 165, 172, 180, 188, 196, 205, 214, 223, 233,
    244, 254, 266, 277, 290, 302, 316, 330, 344, 359, 375, 392, 409, 427, 446, 466, 487, 508, 531, 554,
    579, 604, 631, 659, 688, 718, 750, 783, 818, 854, 892, 931, 973, 1016, 1061, 1108, 1157, 1208, 1261, 1317,
    1375, 1436, 1500, 1566, 1636, 1708, 1784, 1862, 1945, 2031, 2121, 2215, 2313, 2415, 2522, 2634, 2750, 2872, 2999, 3132,
};

static int ptr_ok(uint32_t p, uint32_t span)
{
    return (p & 3u) == 0 && p >= DRAM_LO && p < DRAM_HI && span <= DRAM_HI - p;
}

/* Nennwert F*10 (nur als Gueltigkeitspruefung wie 2.56 av_f10), 0 = ungueltig */
__attribute__((noinline))
uint32_t av_valid(uint32_t av)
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

__attribute__((noinline))
uint32_t av_open(uint32_t f10)
{
    uint32_t x = f10 * 10u, k = 0;
    while (k < 80u && x >= av_thr[k])
        k++;
    return AV_MIN + k;
}

__attribute__((noinline))
static uint32_t prof_f10(uint32_t k, uint32_t idx)
{
    ml_prof p;
    if (k < 1u || k > ML_MAX || idx >= FOC_N || !ml_get(k, &p))
        return 0;
    if (ml_nearest(fw_focal_mm, FOC_N, p.mm) != idx)
        return 0;
    return p.f10;
}

/* MODC2-Block oder 0 (wie mod_lvmeter.c blk_get) */
static uint32_t blk_get(void)
{
    uint32_t p;
    if (RD32(MOD2_ANCHOR) != MOD2_MAGIC)
        return 0;
    p = RD32(MOD2_ANCHOR + MOD2_BLKPTR);
    if (!ptr_ok(p, MOD_BLK_SIZE))
        return 0;
    if (RD32(p) != MOD_BLK_MAGIC || RD32(p + 4u) != p || RD32(p + 8u) != MOD_BLK_SIZE || RD32(p + 12u) != MOD_LAYOUT)
        return 0;
    return p;
}

/* Abblend-/Vorschau-Anforderung aktiv oder kuerzer als HOLD_MS her (merkt den Zeitpunkt im Block) */
static int stop_busy(uint32_t cap, uint32_t b)
{
    uint32_t now = RD32(K_OTM), h;
    if (RD32(cap + CAP_REQ) & REQ_STOP) {
        WR32(b + M_HOLD, now | 1u);
        return 1;
    }
    h = RD32(b + M_HOLD);
    return h != 0u && now - (h & ~1u) < HOLD_MS;
}

#ifdef MLAV_SHOT
extern uint32_t fw_lvfree(uint32_t ae);                              /* FUN_024e9200: b6 ? 0x48 : 0x54 */
#define WR16(a, v) (*(volatile uint16_t *)(uintptr_t)(a) = (uint16_t)(v))
#ifndef WR8
#define WR8(a, v)  (*(volatile uint8_t *)(uintptr_t)(a) = (uint8_t)(v))
#endif


/* statischer Teil von G (ohne Capture-/Anforderungs-Pruefungen): delta oder 0 */
__attribute__((noinline))
static uint32_t shot_delta(uint32_t ae, uint32_t ctx)
{
    uint32_t s, pf, op;
    void *cam;
    if (RD8(ae + AE_WA) != 1u || RD8(ae + AE_RT0) != 0u || (RD8(ae + AE_RT1) == 0u && RD8(ae + AE_RT2) == 0u))
        return 0;
    if (RD16(ctx + CTX_CODE) != 9u || ITEM0(ctx) != AV_NOA || RD8(ae + AE_MOVIE) != 0u || RD8(ae + AE_FLASH) != 0u)
        return 0;
    cam = fw_cam();
    if (!cam || !(fw_set_cur(cam, P2_ID) & MSW_MAPV))
        return 0;
    s = fw_set_cur(cam, AV_ID) & 0xFFu;
    if (!av_valid(s))
        return 0;
    pf = prof_f10(fw_set_cur(cam, ML_ID) & 0xFFu, fw_set_cur(cam, FOCAL_ID) & 0xFFu);
    if (pf < 10u)
        return 0;
    op = av_open(pf);
    return s > op ? s - op : 0u;
}

/* 2.76: nur Normaldurchlauf -> Satz S (frei) bzw. U (nicht frei) mit Tv dieses Durchlaufs, Reihenfolge-Merker */
__attribute__((noinline))
static void sh_rec(uint32_t b, uint32_t ae, uint32_t ctx, uint32_t code, uint32_t ret, uint32_t fl, uint32_t dec)
{
    uint32_t tv;
    (void)code;
    (void)fl;
    if (!b || ret != RET_NORM)
        return;
    tv = ptr_ok(ctx, 0x80u) ? RD16(ctx + CTX_TV) : 0xFFFFu;
    if (dec) {
        WR32(b + L_S, ae | 1u);
        WR8(b + L_STV, tv);
        WR8(b + L_UNEW, 0u);
    } else {
        WR32(b + L_U, ae | 1u);
        WR8(b + L_UTV, tv);
        WR8(b + L_UNEW, 1u);
    }
}

/* HSHOT: Hebelwert fuer Kmd 1 der Aufnahme. cobj = r4 von FUN_02637d80 ([+0x54] = ae), sb = Kmd 1 an,
 * lever = [sp+0x58] (nach allen Firmware-Ueberschreibungen), tv = [sp+0x90] (Aufnahme-Item 4) */
__attribute__((noinline))
uint32_t mlav_shot(uint32_t cobj, uint32_t sb, uint32_t lever, uint32_t tv)
{
    uint32_t b = blk_get(), ae = 0, ctx = 0, why, out = lever, d = 0, cfg, cap;
    if (ptr_ok(cobj, 0x58u)) {
        ae = RD32(cobj + 0x54u);
        if (ptr_ok(ae, 0x100u))
            ctx = RD32(ae + AE_CTX);
    }
    if (lever != 0u)
        why = 1;
    else if (!sb)
        why = 2;
    else if (!ptr_ok(ae, 0x100u) || !ptr_ok(ctx, 0x80u))
        why = 3;
    else if (RD8(ae + AE_WA) != 1u || RD8(ae + AE_RT0) != 0u || (RD8(ae + AE_RT1) == 0u && RD8(ae + AE_RT2) == 0u))
        why = 4;
    else if (RD16(ctx + CTX_CODE) != 9u || ITEM0(ctx) != AV_NOA)
        why = 5;
    else if (RD8(ae + AE_MOVIE) != 0u || RD8(ae + AE_FLASH) != 0u)
        why = 6;
    else if (!ptr_ok(cfg = fw_cfgobj(), 0x24u) || fw_lv_on(cfg) != 0u)
        why = 7;                                     /* Firmware-LV (0x02638510 setzt dort selbst 0) */
    else if (fw_capab(cfg, 0x79u) != 0u)
        why = 8;                                     /* Testwert-Faehigkeit (0x026383F8) */
    else if (!ptr_ok(cap = fw_cap(fw_app()), CAP_REQ + 4u) || CAP_LV_BLOCKS(cap) ||
             (RD32(cap + CAP_REQ) & REQ_STOP) != 0u)
        why = 13;                                    /* Review N1: Capture wie G (LV-Sitzung, Abblend-Anforderung) */
    else if ((d = shot_delta(ae, ctx)) == 0u)
        why = 9;
    else if (!b)
        why = 10;
    else {
        uint32_t s_ok = RD32(b + L_S) == (ae | 1u) && RD8(b + L_STV) == (tv & 0xFFu);
        uint32_t u_ok = RD32(b + L_U) == (ae | 1u) && RD8(b + L_UTV) == (tv & 0xFFu);
        if (!s_ok)
            why = 11;                                /* Tv der Aufnahme nicht der verschobene -> offen (Original) */
        else if (u_ok && RD8(b + L_UNEW) != 0u)
            why = 12;                                /* juengerer Durchlauf ohne Freigabe mit gleichem Tv */
        else {
            why = 0;
            out = fw_lvfree(ae);
        }
    }
    (void)why;
    (void)d;
    return out;
}
#endif


#define FAIL(n)    return 0

/* Gate G: delta (1/8 EV, > 0) oder 0 = Originalverhalten */
__attribute__((noinline))
uint32_t mlav_delta(uint32_t ae)
{
    uint32_t prog, ctx, cap, s, pf, op, b;
    void *cam;
    if (!ptr_ok(ae, 0x100u))
        FAIL(3);
    prog = RD32(ae + AE_PROG);
    ctx = RD32(ae + AE_CTX);
    if (!ptr_ok(prog, 0x10u) || !ptr_ok(ctx, 0x80u))
        FAIL(3);
    if (RD32(prog + PR_AE) != ae)
        FAIL(4);
    if (RD32(prog + PR_CTX) != ctx)
        FAIL(5);
    if (RD8(ae + AE_WA) != 1u)
        FAIL(6);
    if (RD8(ae + AE_RT0) != 0u)
        FAIL(7);
    if (RD8(ae + AE_RT1) == 0u && RD8(ae + AE_RT2) == 0u)
        FAIL(8);
    if (RD16(ctx + CTX_CODE) != 9u)
        FAIL(9);
    if (ITEM0(ctx) != 0xAu)
        FAIL(10);
    if (RD8(ae + AE_MOVIE) != 0u)
        FAIL(11);
    if (RD8(ae + AE_FLASH) != 0u)
        FAIL(12);
    cam = fw_cam();
    if (!cam || !(fw_set_cur(cam, P2_ID) & MSW_MAPV))
        FAIL(13);
    b = blk_get();
    if (!b)
        FAIL(14);
    cap = fw_cap(fw_app());
    if (!ptr_ok(cap, CAP_REQ + 4u))
        FAIL(15);
    if (CAP_LV_BLOCKS(cap))
        FAIL(16);
    if (stop_busy(cap, b))
        FAIL(17);
    s = fw_set_cur(cam, AV_ID) & 0xFFu;
    if (!av_valid(s))
        FAIL(18);
    pf = prof_f10(fw_set_cur(cam, ML_ID) & 0xFFu, fw_set_cur(cam, FOCAL_ID) & 0xFFu);
    if (pf < 10u)                                    /* ohne Profil-Offenblende oder < F1.0 (Rad beginnt bei F1.0) */
        FAIL(19);
    op = av_open(pf);
    return s > op ? s - op : 0u;
}

/* HAVT: neues Av_ref (r5, sxth); Modus 0 (Tv-Rechnung) schreibt PEND */
__attribute__((noinline))
int32_t mlav_avt(uint32_t prog, int32_t avref, uint32_t mode)
{
    uint32_t ae, d = 0, b;
    int32_t v;
    if (!ptr_ok(prog, 0x10u)) {
        return avref;
    }
    ae = RD32(prog + PR_AE);
    if (ptr_ok(ae, 0x100u) && RD32(ae + AE_PROG) == prog)
        d = mlav_delta(ae);
    if (mode == 0u && (b = blk_get()) != 0u)
        WR32(b + M_PEND, d ? (ae | 1u) : 0u);
    if (!d)
        return avref;
    v = avref + (int32_t)d;
    return v > 0xFF ? 0xFF : v;
}

/* HAVL: 1 = Hebel frei (FUN_024e9200). code = ctx+0x68, ret = gesicherte Rueckkehr von FUN_024e9214 */
__attribute__((noinline))
uint32_t mlav_lever(uint32_t ae, uint32_t code, uint32_t ret)
{
    uint32_t b = blk_get(), dec, ctx = RD32(ae + AE_CTX);
    /* Review R2: frei nur im Arbeitsblenden-Av dieses Durchlaufs (wie Gate Zeile 3), nie aus einem veralteten PEND */
    uint32_t av = code == 9u && ptr_ok(ctx, 0x80u) && ITEM0(ctx) == 0xAu;
#ifdef MLAV_SHOT
    uint32_t fl0 = b ? ((RD32(b + M_PEND) == (ae | 1u) ? 8u : 0u) | (RD32(b + M_COMMIT) == (ae | 1u) ? 0x10u : 0u)) : 0u;
#endif
    if (ret == RET_NORM) {                           /* normaler Durchlauf: Tv dieses Durchlaufs festschreiben */
        dec = av && b && RD32(b + M_PEND) == (ae | 1u);
        if (b) {
            WR32(b + M_COMMIT, dec ? (ae | 1u) : 0u);
            WR32(b + M_PEND, 0u);
        }
    } else {                                         /* Hebel-only: Tv ist das zuletzt festgeschriebene */
        dec = av && b && RD32(b + M_COMMIT) == (ae | 1u);
    }
#ifdef MLAV_SHOT
    sh_rec(b, ae, ctx, code, ret, (av ? 1u : 0u) | (dec ? 2u : 0u) | (ret == RET_NORM ? 4u : 0u) | fl0, dec);
#endif
    return code == 0x11u || dec;
}

/* HAVP: Hebelwert fuer Kmd 8 der Abblendmessung (v = FUN_024eb934(ae)); 0 = wie Original Av ohne A */
__attribute__((noinline))
uint32_t mlav_prv(uint32_t ae, uint32_t v)
{
    uint32_t b, ctx;
    if (!v || !ptr_ok(ae, 0x100u) || RD8(ae + AE_WA) != 1u || RD8(ae + AE_RT0) != 0u)
        return v;
    ctx = RD32(ae + AE_CTX);
    if (!ptr_ok(ctx, 0x80u) || RD16(ctx + CTX_CODE) == 0x11u)
        return v;
    b = blk_get();
    return (b && RD32(b + M_COMMIT) == (ae | 1u)) ? 0u : v;
}


/* ---------------------------------------------------------------------------------------------------------------------
 * Sprungtabelle und Stubs (ARM)
 */
__asm__(".section .text.mlav_entry,\"ax\",%progbits\n"
        ".arm\n"
        ".global mlav_entry\n"
        "mlav_entry:\n"
        "    b     havt_stub\n"            /* +0x00 */
        "    b     havl_stub\n"            /* +0x04 */
        "    b     havp_stub\n"            /* +0x08 */
#if defined(MLAV_SHOT)
        "    bx    lr\n"                   /* +0x0C Platzhalter (shot_stub bleibt auf +0x10) */
#endif
#ifdef MLAV_SHOT
        "    b     shot_stub\n"            /* +0x10 HSHOT (Kmd-1-Hebel der Aufnahme) */
#endif
        /* HAVT 0x025028E0 in FUN_02502894 (bl statt 'cmp r6,#1'): r4 = prog, r5 = Av_ref (sxth), r6 = Modus.
         * r0..r3/ip unveraendert zurueck, r5 ggf. + delta, Flags = cmp r6,#1 wie Original; lr = Rueckkehr. */
        "havt_stub:\n"
        "    push  {r0, r1, r2, r3, ip, lr}\n"
        "    mov   r0, r4\n"
        "    mov   r1, r5\n"
        "    mov   r2, r6\n"
        "    bl    mlav_avt\n"
        "    mov   r5, r0\n"
        "    pop   {r0, r1, r2, r3, ip, lr}\n"
        "    cmp   r6, #1\n"
        "    bx    lr\n"
        /* HAVL 0x024E9308 in FUN_024e9214 (statt 'bne 0x024E92F4'): r0 = ctx+0x68, r4 = ae; nur c3 == 1, RomType != 0,
         * p3 == 0. Rahmen push {r4-r8,lr} ohne weitere sp-Aenderung -> [sp+0x14] = Rueckkehr. Beide Ziele setzen r0 neu. */
        "havl_stub:\n"
        "    mov   r1, r0\n"
        "    mov   r0, r4\n"
        "    ldr   r2, [sp, #0x14]\n"
        "    bl    mlav_lever\n"
        "    cmp   r0, #0\n"
        "    bne   fw_avl_free\n"          /* 0x024E92E8: FUN_024e9200 (wie Original-M) */
        "    b     fw_avl_zero\n"          /* 0x024E92F4: 0 = offen (Original) */
        /* HAVP 0x02636790 in FUN_02636694 (bl statt 'bl FUN_024eb934'): r0 = ae; Ergebnis r0 -> [sp+0x34] -> Kmd 8 */
        "havp_stub:\n"
        "    push  {r4, lr}\n"
        "    mov   r4, r0\n"
        "    bl    fw_lever_get\n"         /* FUN_024eb934 (Original) */
        "    mov   r1, r0\n"
        "    mov   r0, r4\n"
        "    bl    mlav_prv\n"
        "    pop   {r4, pc}\n"
#ifdef MLAV_SHOT
        /* HSHOT 0x02638594 in FUN_02637d80 (bl statt 'bl FUN_0258fee8'): r0 = [r4+0x30], r1 = sb, r2 = [sp+0x80],
         * r3 = Hebel [sp+0x58]; Stapelargumente [sp+0..] und lr (= 0x02638598) muessen beim Sprung unveraendert sein.
         * [sp+0x90] = Aufnahme-Item 4 (Tv, & 0xFF). */
        "shot_stub:\n"
        "    push  {r0, r1, r2, lr}\n"
        "    mov   r0, r4\n"
        "    mov   r2, r3\n"
        "    ldr   r3, [sp, #0xA0]\n"         /* 0x10 (push) + 0x90 */
        "    bl    mlav_shot\n"
        "    mov   r3, r0\n"
        "    pop   {r0, r1, r2, lr}\n"
        "    b     fw_shot_kmd\n"         /* FUN_0258fee8 (Original) */
#endif
        ".global __mlav_stub_end\n"
        "__mlav_stub_end:\n"
        ".text\n");
