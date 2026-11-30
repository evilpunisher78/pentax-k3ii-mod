/*
 * mod_mlens.c — Blob MLAP (Stufe 2.56 "mlens", notes/stage_mlens.md) @0x02B4C000.
 * Manuelle Objektive ohne A-Kontakte (Arbeitsblende): Mehrfeldmessung waehlbar + Blende per hinterem Einstellrad fuer
 * Statusbild/Live View/EXIF. Machbarkeit: notes/feas_mlens_metering.md, notes/feas_mlens_aperture_ui.md.
 *
 * Schalter: Setting 0x2AD Bit 6 (MSW_MAPV, C5 Seite 2 Zeile 7 "M LENS APERTURE"). Aus -> jeder Hook fuehrt exakt den
 * Originalbefehl/-weg aus. "Aktiv" = Schalter an && Objektivtyp (Item 1, FUN_026f5038) <= 2 && Belichtungsmodus
 * Item 0 in {0xA, 0xB, 0xC, 0x11} (Firmware-Modi "ohne A-Stellung", dieselbe Regel wie das Statusbild-"F--").
 * Laufzeit-Messart (HMLR) kennt Item 0 noch nicht und nimmt den Programmcode r6 in 9..0x12 (Arbeitsblenden-Codes,
 * die FUN_02510744 auf Item 0 0xA/0xB/0xC/0x11 abbildet; 9 -> 0xA ueber 0x02512094, review_mlens M1; 0x13 = Movie).
 *
 * NIE: RomType faelschen, ctx+0x38 (Avmin) oder AE-Block Item 5 schreiben (Belichtung/Blendenhebel). Die Belichtung
 * bleibt unberuehrt; geaendert werden nur Messart-Wahl, Anzeige und EXIF.
 *
 * Wert: Setting 0x2AF (global, nicht gebankt, im Aufnahme-Schnappschuss) = Av8-Code (F1.0 = 0x44, 1/8 EV), 0 = "Offen-
 * blende des aktiven Objektivprofils" (LENSn in MODCFG.INI, mod_lens.h). Ungueltige Werte (nicht 0x44..0x94 oder nicht
 * im 1/2- bzw. 1/3-EV-Raster) gelten als 0. Ohne Profil und ohne Wert: keine Anzeige ("F--" wie Serie), kein EXIF;
 * der erste Radklick setzt dann den Startwert F2.8 (0x5C).
 *
 * Sprungtabelle (Ziele der Hooks):
 *   +0x00 hmlr_stub   b  von 0x025131EC (mov fp,#1)      Laufzeit-Messart: Mehrfeld nicht durch mittenbetont ersetzen
 *   +0x04 hmlg1_stub  b  von 0x026F89F0 (push)           GUI-Praedikat FUN_026f89f0: 0 = Mehrfeld erlaubt
 *   +0x08 hmlg2_stub  b  von 0x026F88A4 (push)           GUI-Praedikat FUN_026f88a4
 *   +0x0C hmlg3_stub  b  von 0x026F8AFC (mov r0,#1)      FUN_026f8a84: erzwungenes Mittenbetont (Typ 0/1, effMode 4)
 *   +0x10 hmav_stub   b  von 0x02532578 (b 0x02532330)   hinteres Rad, Modus 0xA (Av ohne A), leeres Ende
 *   +0x14 hmam_stub   b  von 0x02532590 (b 0x02532528)   hinteres Rad, Modus 0xB (M ohne A)
 *   +0x18 hmval_stub  b  von 0x026F97EC (push)           FUN_026f97ec: Anzeige-F*10 (LV, LV-Cache/-Vergleich, Status)
 *   +0x1C hmlv_stub   bl von 0x02313930 (cmp r6,#0)      LV-Overlay: "F--" nur, wenn kein eigener Wert
 *   +0x20 hmst_stub   b  von 0x02369BCC (mov r1,#0)      Statusbild: r1 = eigener Wert statt 0 ("F--")
 *   +0x24 mapv_exif   b  von 0x027E9458 (Exif-Verteiler) ruft MLENS2+8 (mlens_exif), danach FNumber 0x829d
 *   +0x28 mapv_mn     bl von 0x025C7E54 (bl 0x025C6E74)  MakerNote 0x13 FNumber
 * Kein .data/.bss, kein Datei-IO, kein Malloc, keine Division.
 */
#include <stdint.h>
#include "mod_lens.h"
#include "mod_sw.h"

#define P2_ID      0x2ADu
#define AV_ID      0x2AFu
#define STEP_ID    0x141u                                   /* 0 = 1/2 EV, sonst 1/3 EV (FUN_026f2d0c) */
#define FOCAL_ID   0x94u
#define FOC_N      38u
#define AV_MIN     0x44u                                    /* F1.0 */
#define AV_MAX     0x94u                                    /* F32 */
#define AV_START   0x5Cu                                    /* F2.8: erster Radklick ohne Profil */
#define LENS_MAX   2u                                       /* Objektivtyp 0..2 = ohne ROM-Daten */
#define SNAP_OFF   0x1160u
#define LENS_TYPE  0x61u
#define SI_VT      0x02A6B89Cu
#define TAG_FNUM   0x829Du
#define DRAM_LO    0x40000000u
#define DRAM_HI    0xC0000000u
#define RD32(a)    (*(volatile const uint32_t *)(uintptr_t)(a))
#define RD16(a)    (*(volatile const uint16_t *)(uintptr_t)(a))
#define RD8(a)     (*(volatile const uint8_t *)(uintptr_t)(a))

/* Firmware (mod_mlens.ld) */
extern void    *fw_cam(void);                                        /* FUN_026f1708 Kamera-Singleton */
extern uint32_t fw_set_cur(void *cam, uint32_t id);                  /* FUN_026f1a50 Setting, aktuelle Bank */
extern void     fw_set_put(void *store, uint32_t id, uint32_t v, uint32_t slot);   /* FUN_02700e84 */
extern uint32_t fw_lens_type(void *cam);                             /* FUN_026f5038 Objektiv-Item 1 */
extern uint32_t fw_mode(void *cam);                                  /* FUN_026f24c4 Item 0 */
extern void    *fw_scr_cam(void *scr);                               /* FUN_026da5e4 screen+0xb4 */
extern uint32_t fw_step2(uint32_t z, uint32_t av, int32_t n);        /* FUN_02530330 Av-Raster 1/2 EV */
extern uint32_t fw_step3(uint32_t z, uint32_t av, int32_t n);        /* FUN_0253024c Av-Raster 1/3 EV */
extern const uint16_t fw_ftab[];                                     /* 0x02A54DB8: [schritt*0x6C + av - 0x43] = F*10 (FUN_026eca38) */
extern const uint16_t fw_focal_mm[];                                 /* 0x02A56196 */
extern int      mlens_exif(uint32_t prov, uint32_t tag);             /* MLENS2 +8 (ruft das Original) */
extern void     fw_mn_fnum(uint32_t prov, uint32_t tag);             /* 0x025C6E74 MakerNote 0x13 */
extern uint32_t fw_exif_mode(uint32_t prov);                         /* FUN_027e87f0: Item 0 aus [prov+0x14] */
extern uint32_t mn_mode(uint32_t prov);                              /* Huelle unten: Item 0 aus [prov+0x18] */
extern void     fw_tag_word(uint32_t tag, uint32_t i, uint32_t v);   /* 0x026C612C */
extern void     fw_tag_half(uint32_t tag, uint32_t i, uint32_t v);   /* 0x026C6114 */
extern uint32_t fw_ctr_info(uint32_t ctr);                           /* 0x0281D26C */
extern uint32_t fw_info_src(uint32_t info);                          /* 0x0281D84C */
extern uint32_t fw_ctr_shot(uint32_t ctr);                           /* 0x0282D8A8 */
extern uint32_t fw_snap_get(uint32_t snap, uint32_t id);             /* 0x026EF450 */

/* Grenzen F (in 1/100) zwischen zwei 1/8-EV-Codes: ceil(100 * 2^((k + 0.5) / 16)), k = 0..79 (Builder prueft);
 * x = F*100 ganzzahlig, also x >= ceil(g) <=> x >= g: Code = naechster 1/8-EV-Wert zu 16*log2(F) */
static const uint16_t av_thr[80] = {
    103, 107, 112, 117, 122, 127, 133, 139, 145, 151, 158, 165, 172, 180, 188, 196, 205, 214, 223, 233,
    244, 254, 266, 277, 290, 302, 316, 330, 344, 359, 375, 392, 409, 427, 446, 466, 487, 508, 531, 554,
    579, 604, 631, 659, 688, 718, 750, 783, 818, 854, 892, 931, 973, 1016, 1061, 1108, 1157, 1208, 1261, 1317,
    1375, 1436, 1500, 1566, 1636, 1708, 1784, 1862, 1945, 2031, 2121, 2215, 2313, 2415, 2522, 2634, 2750, 2872, 2999, 3132,
};

/* ---------------------------------------------------------------------------------------------------------------------
 * Werte
 */
/* Nennwert F*10 eines Av8-Codes aus den Firmware-Tabellen (Codes = 4/0 mod 8: 1/2-Reihe, 1/7 mod 8: 1/3-Reihe), 0 = ungueltig */
__attribute__((noinline))
uint32_t av_f10(uint32_t av)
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

/* Av8 einer Blendenzahl F*10 (naechster 1/8-EV-Code, geklemmt auf F1.0..F32) */
__attribute__((noinline))
uint32_t f10_av(uint32_t f10)
{
    uint32_t x = f10 * 10u, k = 0;
    while (k < 80u && x >= av_thr[k])
        k++;
    return AV_MIN + k;
}

/* Offenblende F*10 des Profils k bei SR-Index idx (wie mlens: nur gueltig + passend zur Brennweite), 0 = keine */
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

/* wirksamer Wert: gespeicherter Code s (gueltig und offener-als-Offenblende ausgeschlossen) oder Offenblende pf.
 * -> F*10 (0 = kein Wert), *av = Code */
__attribute__((noinline))
uint32_t eff_f10(uint32_t s, uint32_t pf, uint32_t *av)
{
    uint32_t open = pf ? f10_av(pf) : 0u, f = av_f10(s);
    if (f && s > open) {
        *av = s;
        return f;
    }
    *av = open;
    return open ? pf : 0u;
}

/* neuer Speicherwert nach n Rastschritten (n != 0) */
__attribute__((noinline))
uint32_t dial_new(uint32_t s, uint32_t pf, int32_t n, uint32_t third)
{
    uint32_t av, lo = pf ? f10_av(pf) : AV_MIN, v;
    if (!eff_f10(s, pf, &av))
        v = AV_START;
    else
        v = (third ? fw_step3(0, av, n) : fw_step2(0, av, n)) & 0xFFFFu;
    if (v < lo)
        v = lo;
    if (v > AV_MAX)
        v = AV_MAX;
    return (pf && v <= lo) ? 0u : v;
}

/* ---------------------------------------------------------------------------------------------------------------------
 * Live-Zustand (GUI / AE-Task)
 */
static int mode_ok(uint32_t m)
{
    return m == 0xAu || m == 0xBu || m == 0xCu || m == 0x11u;
}

static int sw_on(void *cam)
{
    return (fw_set_cur(cam, P2_ID) & MSW_MAPV) != 0;
}

/* Schalter + Objektiv ohne ROM-Daten + Modus ohne A-Stellung */
static int active(void *cam)
{
    return cam && sw_on(cam) && fw_lens_type(cam) <= LENS_MAX && mode_ok(fw_mode(cam) & 0xFFu);
}

static uint32_t live_f10(void *cam)
{
    uint32_t av;
    uint32_t pf = prof_f10(fw_set_cur(cam, ML_ID) & 0xFFu, fw_set_cur(cam, FOCAL_ID) & 0xFFu);
    return eff_f10(fw_set_cur(cam, AV_ID) & 0xFFu, pf, &av);
}

/* HMLR: 1 = Setting-Messart (Mehrfeld) behalten */
__attribute__((noinline))
uint32_t mlr_keep(uint32_t romtype, uint32_t prog)
{
    void *cam;
    if (romtype > LENS_MAX || prog < 9u || prog > 0x12u)
        return 0;
    cam = fw_cam();
    return cam && sw_on(cam);
}

/* HMLG1/2/3: 1 = Mehrfeld nicht sperren */
__attribute__((noinline))
uint32_t mlg_free(void *cam)
{
    return (uint32_t)active(cam);
}

/* HMVAL: F*10 oder 0xFFFFFFFF = Original */
__attribute__((noinline))
uint32_t mapv_val(void *cam)
{
    uint32_t f;
    if (!active(cam))
        return 0xFFFFFFFFu;
    f = live_f10(cam);
    return f ? f : 0xFFFFFFFFu;
}

/* HMLV (LV-Screen) / HMST (Statusbild): F*10 oder 0 */
__attribute__((noinline))
uint32_t mapv_scr(void *scr)
{
    void *cam = scr ? fw_scr_cam(scr) : (void *)0;
    return active(cam) ? live_f10(cam) : 0u;
}

/* 1 = kein Profil gewaehlt (k == 0) oder sein Schluessel LENSk steht in der geladenen INI. 0 = Profil gewaehlt, aber
 * MODC2 kennt den Schluessel nicht (erste ~2 s nach dem Einschalten, ohne SD2/INI oder Zeile entfernt). */
__attribute__((noinline))
uint32_t prof_known(uint32_t k)
{
    char key[6], v[ML_NAMELEN];
    if (k < 1u || k > ML_MAX)
        return 1;
    key[0] = 'L'; key[1] = 'E'; key[2] = 'N'; key[3] = 'S'; key[4] = (char)('0' + k); key[5] = 0;
    return mod_cfg_str(key, v, sizeof(v)) >= 0;
}

/* HMAV/HMAM: hinteres Rad, n Schritte (vorzeichenbehaftet, Firmware-Drehrichtung schon eingerechnet) */
__attribute__((noinline))
void mapv_dial(int32_t n)
{
    void *cam = fw_cam(), *st;
    uint32_t s, ns, pf, k, av;
    if (!cam || n == 0 || !sw_on(cam) || fw_lens_type(cam) > LENS_MAX)
        return;
    st = *(void **)((uint8_t *)cam + 0xC);
    if (!st)
        return;
    s = fw_set_cur(cam, AV_ID) & 0xFFu;
    k = fw_set_cur(cam, ML_ID) & 0xFFu;
    pf = prof_f10(k, fw_set_cur(cam, FOCAL_ID) & 0xFFu);
    if (!eff_f10(s, pf, &av) && !prof_known(k))
        return;                       /* Profil gewaehlt, aber INI (noch) nicht geladen: kein Startwert (review N2) */
    ns = dial_new(s, pf, n, fw_set_cur(cam, STEP_ID) != 0u);
    if (ns != s)
        fw_set_put(st, AV_ID, ns, 0);
}

/* ---------------------------------------------------------------------------------------------------------------------
 * EXIF / MakerNote (Writer-Task): Werte aus dem Schnappschuss des Shots (Ausloesezeitpunkt)
 */
static int ptr_ok(uint32_t p, uint32_t span)
{
    return (p & 3u) == 0 && p >= DRAM_LO && p < DRAM_HI && span <= DRAM_HI - p;
}

/* Shot einer Aufnahme (StoreImage-Container, Quelle nicht 2/3; wie mlens shot_prof) oder 0 */
static uint32_t shot_of(uint32_t prov)
{
    uint32_t ctr, info, src, shot;
    if (!ptr_ok(prov, 0x30u))
        return 0;
    ctr = RD32(prov + 4u);
    if (!ptr_ok(ctr, 0x10u) || ctr < DRAM_LO + 0x420u || RD32(ctr - 0x420u) != SI_VT)
        return 0;
    info = fw_ctr_info(ctr);
    if (!ptr_ok(info, 0x138u))
        return 0;
    src = fw_info_src(info);
    if (src == 2u || src == 3u)
        return 0;
    shot = fw_ctr_shot(ctr);
    if (!ptr_ok(shot, SNAP_OFF + 0x39Cu))
        return 0;
    return shot;
}

/* Wert-Block [prov+off] plausibel (Objekt mit vtable im ROM), damit Item 0 gelesen werden darf */
static int blk_ok(uint32_t prov, uint32_t off)
{
    uint32_t o = RD32(prov + off), vt;
    if (!ptr_ok(o, 4u))
        return 0;
    vt = RD32(o);
    return (vt & 3u) == 0 && vt >= 0x02000000u && vt < 0x02C00000u;
}

/* Wert fuer das Bild: Schalter (Schnappschuss) && Objektivtyp <= 2 && Modus ohne A-Stellung (Firmwarewert wird
 * ueberschrieben: bei Typ 2 schreibt sie die Kontakt-Avmin, review_mlens M2). which: 0 = EXIF (Item 0 aus [prov+0x14]), 1 = MakerNote ([prov+0x18]) */
__attribute__((noinline))
static uint32_t shot_f10(uint32_t prov, uint32_t which)
{
    uint32_t shot = shot_of(prov), snap, av, m;
    if (!shot || (RD8(shot + LENS_TYPE) & 0xFu) > LENS_MAX)
        return 0;
    snap = shot + SNAP_OFF;
    if (!(fw_snap_get(snap, P2_ID) & MSW_MAPV))
        return 0;
    if (!blk_ok(prov, which ? 0x18u : 0x14u))
        return 0;
    m = which ? mn_mode(prov) : fw_exif_mode(prov);
    if (!mode_ok(m & 0xFFu))
        return 0;
    return eff_f10(fw_snap_get(snap, AV_ID) & 0xFFu,
                   prof_f10(fw_snap_get(snap, ML_ID) & 0xFFu, fw_snap_get(snap, FOCAL_ID) & 0xFFu), &av);
}

/* Tag-Puffer wie FUN_026c612c: eigener Puffer +0x10, sonst inline ab +0xc */
static uint32_t tag_buf(uint32_t tag)
{
    uint32_t b = RD32(tag + 0x10u);
    return b ? b : tag + 0xCu;
}

__attribute__((noinline))
int mapv_exif(uint32_t prov, uint32_t tag)
{
    int r = mlens_exif(prov, tag);
    uint32_t f, b;
    if (!ptr_ok(tag, 0x18u) || RD16(tag + 4u) != TAG_FNUM)
        return r;
    b = RD32(tag + 0x10u);
    if (!ptr_ok(b, 8u))                                       /* RATIONAL nur mit eigenem Puffer (Wort 1 laege auf +0x10) */
        return r;
    f = shot_f10(prov, 0);
    if (f) {
        fw_tag_word(tag, 0, f);
        fw_tag_word(tag, 1, 10u);
    }
    return r;
}

__attribute__((noinline))
void mapv_mn(uint32_t prov, uint32_t tag)
{
    uint32_t f, b;
    fw_mn_fnum(prov, tag);
    if (!ptr_ok(tag, 0x18u))
        return;
    b = tag_buf(tag);
    if (b != tag + 0xCu && !ptr_ok(b, 2u))
        return;
    f = shot_f10(prov, 1);
    if (f)
        fw_tag_half(tag, 0, f);
}

/* ---------------------------------------------------------------------------------------------------------------------
 * Sprungtabelle und Stubs (ARM)
 */
__asm__(".section .text.mlap_entry,\"ax\",%progbits\n"
        ".arm\n"
        ".global mlap_entry\n"
        "mlap_entry:\n"
        "    b     hmlr_stub\n"            /* +0x00 */
        "    b     hmlg1_stub\n"           /* +0x04 */
        "    b     hmlg2_stub\n"           /* +0x08 */
        "    b     hmlg3_stub\n"           /* +0x0C */
        "    b     hmav_stub\n"            /* +0x10 */
        "    b     hmam_stub\n"            /* +0x14 */
        "    b     hmval_stub\n"           /* +0x18 */
        "    b     hmlv_stub\n"            /* +0x1C */
        "    b     hmst_stub\n"            /* +0x20 */
        "    b     mapv_exif\n"            /* +0x24 */
        "    b     mapv_mn\n"              /* +0x28 */
        /* HMLR 0x025131EC in FUN_02510744: sl = RomType, r6 = Programmcode, fp = Setting-Messart (0 = Mehrfeld).
         * r0..r3/ip/lr/Flags sind dort frei (0x025131F0: mov r0,sp; bl ...). */
        "hmlr_stub:\n"
        "    mov   r0, sl\n"
        "    mov   r1, r6\n"
        "    bl    mlr_keep\n"
        "    cmp   r0, #0\n"
        "    moveq fp, #1\n"
        "    b     fw_mlr_cont\n"          /* 0x025131F0 */
        /* HMLG1/2: Eintritt FUN_026f89f0 / FUN_026f88a4 (r0 = Kamera, r1 = effMode, r2 = out) */
        "hmlg1_stub:\n"
        "    push  {r0, r1, r2, r3, ip, lr}\n"
        "    bl    mlg_free\n"
        "    cmp   r0, #0\n"
        "    pop   {r0, r1, r2, r3, ip, lr}\n"
        "    movne r0, #0\n"
        "    bxne  lr\n"
        "    push  {r4, r5, r6, r7, r8, lr}\n"
        "    b     fw_mlg1_cont\n"         /* 0x026F89F4 */
        "hmlg2_stub:\n"
        "    push  {r0, r1, r2, r3, ip, lr}\n"
        "    bl    mlg_free\n"
        "    cmp   r0, #0\n"
        "    pop   {r0, r1, r2, r3, ip, lr}\n"
        "    movne r0, #0\n"
        "    bxne  lr\n"
        "    push  {r4, r5, r6, r7, r8, lr}\n"
        "    b     fw_mlg2_cont\n"         /* 0x026F88A8 */
        /* HMLG3 0x026F8AFC in FUN_026f8a84 (r7 = Kamera): aktiv -> normaler Weg 0x026F8B0C (FUN_026f89f0) statt Zwang */
        "hmlg3_stub:\n"
        "    mov   r0, r7\n"
        "    bl    mlg_free\n"
        "    cmp   r0, #0\n"
        "    bne   fw_mlg3_free\n"         /* 0x026F8B0C */
        "    mov   r0, #1\n"
        "    b     fw_mlg3_cont\n"         /* 0x026F8B00 */
        /* HMAV 0x02532578 (Rad-Sprungtabelle Modus 0xA): r6 = E-Dial-Belegung 0x9F (2/4 schon behandelt), [sp+4] = Schritte */
        "hmav_stub:\n"
        "    cmp   r6, #5\n"
        "    beq   fw_dial_done\n"         /* 0x02532330: Belegung 'nichts' wie Original */
        "    ldr   r0, [sp, #4]\n"
        "    bl    mapv_dial\n"
        "    b     fw_dial_done\n"
        /* HMAM 0x02532590 (Modus 0xB): r0 = Belegung 0xA1 (ldrne davor); 1 = hinten Tv wie Original */
        "hmam_stub:\n"
        "    cmp   r0, #1\n"
        "    beq   fw_dial_tv\n"           /* 0x02532390 */
        "    ldr   r0, [sp, #4]\n"
        "    bl    mapv_dial\n"
        "    b     fw_dial_done\n"
        /* HMVAL: Eintritt FUN_026f97ec(cam) */
        "hmval_stub:\n"
        "    push  {r0, lr}\n"
        "    bl    mapv_val\n"
        "    cmn   r0, #1\n"
        "    popne {r1, pc}\n"
        "    pop   {r0, lr}\n"
        "    push  {r4, r5, r6, lr}\n"
        "    b     fw_val_cont\n"          /* 0x026F97F0 */
        /* HMLV 0x02313930 (bl statt 'cmp r6,#0'; r4 = LV-Screen): Z = 1 -> "F--" */
        "hmlv_stub:\n"
        "    cmp   r6, #0\n"
        "    bxne  lr\n"
        "    push  {r0, r1, r2, r3, ip, lr}\n"
        "    mov   r0, r4\n"
        "    bl    mapv_scr\n"
        "    cmp   r0, #0\n"
        "    pop   {r0, r1, r2, r3, ip, pc}\n"
        /* HMST 0x02369BCC (statt 'mov r1,#0'; r4 = Statusbild): r1 = Wert oder 0, weiter wie Original */
        "hmst_stub:\n"
        "    mov   r0, r4\n"
        "    bl    mapv_scr\n"
        "    mov   r1, r0\n"
        "    b     fw_st_cont\n"           /* 0x02369BC0 */
        /* Item 0 des MakerNote-Werteblocks [prov+0x18] wie FUN_025c6e74 (einziger indirekter Aufruf im Blob) */
        ".global mn_mode\n"
        "mn_mode:\n"
        "    push  {r4, lr}\n"
        "    ldr   r0, [r0, #0x18]\n"
        "    ldr   r1, [r0]\n"
        "    ldr   r2, [r1, #8]\n"
        "    mov   r1, #0\n"
        "    blx   r2\n"
        "    and   r0, r0, #0xff\n"
        "    pop   {r4, pc}\n"
        ".global __mlap_stub_end\n"
        "__mlap_stub_end:\n"
        ".text\n");
