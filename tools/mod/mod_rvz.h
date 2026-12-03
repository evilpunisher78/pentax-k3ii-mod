/*
 * mod_rvz.h — Stufe 2.80 "rvz" (mod_rvz.c, notes/stage_rvz1.md): Satz im RAM und Shot-/Screen-Offsets.
 * Satz RVZ_REC (0x4C B) in der NOINIT-Luecke 0x40409400 (Reserve bis 0x4040946F, notes/feas_rvz1_infra.md 4).
 * Alle Felder u32, LE.
 */
#ifndef MOD_RVZ_H
#define MOD_RVZ_H

#define RVZ_REC        0x40409400u
#define RVZ_REC_SIZE   0x4Cu
#define RVZ_MAGIC      0x315A5652u   /* "RVZ1" */
#define RVZ_CHK_XOR    0x5256A5C3u

/* Satz: +0x00..+0x33 Schnappschuss (HSNAP, Capture-Task), Pruefwort +0x34 ueber +0x00..+0x33 ohne Seq;
 * +0x38..+0x4B Diagnose ausserhalb des Pruefworts */
#define RR_MAGIC   0x00u
#define RR_FP      0x04u   /* Boot-Fingerabdruck MOD2-Anker +0x14 (0 ohne Anker) */
#define RR_SEQ     0x08u   /* Seqlock: ungerade = Schreiber aktiv */
#define RR_OTM     0x0Cu   /* otm des Schnappschusses */
#define RR_SHOT    0x10u   /* Shot-Zeiger (Job+0x30C) der Aufnahme */
#define RR_FRAME   0x14u   /* Kopie Shot+0x176C .. +0x17F (0x14 B: Rahmen W/H, w, h, x|y<<16) */
#define RR_EYE     0x28u   /* ex | ey << 16 (720x480), 0xFFFFFFFF = kein gueltiger Augenpunkt */
#define RR_LFXY    0x2Cu   /* Hauptgesicht beim Ausloesen (Shot+0x1834, sonst lvs+0x8350 Eintrag 0): Mitte x | y << 16,
                              0xFFFFFFFF = keins (MF-Objektiv: die Firmware fuellt Shot+0x1834 dann nicht, Body 8213) */
#define RR_LFWH    0x30u   /* dessen Breite | Hoehe << 16 */
#define RR_CHK     0x34u   /* XOR +0x00..+0x33 ohne +0x08 (Seq) ^ RVZ_CHK_XOR */
#define RR_CHK_END 0x34u
#define RR_SNAPS   0x38u   /* Diagnose: Anzahl HSNAP-Laeufe */
#define RR_RES     0x3Cu   /* Diagnose HRVZ: Ergebnis R_* | Quelle S_* << 8 | Stufe << 16 | AF-Modus << 24 */
#define RR_XY      0x40u   /* Diagnose HRVZ: gesetzte Mitte cx | cy << 16 (Bildpixel) */
#define RR_ZOOMS   0x44u   /* Diagnose HRVZ: Anzahl Laeufe */
#define RR_SDIAG   0x48u   /* Diagnose HSNAP: Schalter | LV-Flag << 1 | Rahmen geschrieben (2.81) << 7 | Shot-Gesichter (n, max 255) << 8 |
                              lvs-Eintrag-0 valid << 16 | Augen-Pruefsumme ok << 24 | Gesichtsquelle (1 Shot, 2 lvs) << 28 */

/* HRVZ-Ergebnis */
#define R_SET      0u      /* Mitte gesetzt */
#define R_SWITCH   1u      /* Schalter 0x2AD Bit 5 aus */
#define R_SCREEN   2u      /* Screen-Felder: W/H 0, +0xEF != 0, +0x11A != 0, kein 3:2 */
#define R_PTR      3u      /* Engine/BackEnd/Slot/Job ungueltig */
#define R_NOLV     4u      /* Shot+0x1768 != 1 (Sucheraufnahme) */
#define R_FRAME    5u      /* AF-Rahmen unplausibel */
/* Quelle */
#define S_NONE     0u
#define S_EYE      1u      /* eigener Augenpunkt (HSNAP, Schluessel passt, im Hauptgesicht) */
#define S_FACE     2u      /* Hauptgesicht (Shot+0x1834 bzw. Satz), Mitte 1/10 Hoehe nach oben wie CAVE7 */
#define S_HIT      3u      /* erstes Treffer-Rechteck Shot+0x176C +0x1C.. */
#define S_RECT     4u      /* Mitte AF-Rahmen Shot+0x176C (= MakerNote 0x0231) */
#define S_WIN      5u      /* Gesichtsmodus ohne gespeichertes Auge: AF-Fenster (0x0231) != Suchflaeche und Mitte im
                              Hauptgesicht = von CAVE6 aufs Auge gelegtes Fenster (Review N7) */

/* LV-AF-Modus Setting 0x8F (gebankt, aktueller Slot): 2 Gesicht, 3 Verfolgung, 4 Select, 5 Spot, 6 Mehrfeld */
#define AFMODE_ID    0x8Fu
#define AFM_FACE     2u
#define AFM_MULTI    6u
#define RVZ_MAX_AGE  30000u   /* ms: Schnappschuss aelter -> Auge nicht benutzen (Review N1) */
/* Suchflaeche im Gesichtsmodus (MakerNote 0x0231 ohne Augen-Stufe) */
#define SEARCH_X     200u
#define SEARCH_Y     144u
#define SEARCH_W     320u
#define SEARCH_H     192u

/* Shot (= Job+0x30C) */
#define SHOT_SPAN    0x1950u
#define SH_LV        0x1768u  /* u8 1 = Aufnahme aus LV (MakerNote 0x0224[3]) */
#define SH_AF        0x176Cu  /* 0xC7 B: u32 FW, FH, w, h; u16 x @+0x10, y @+0x12; u16 nhit @+0x1C;
                                 u16 w[21] @+0x1E, h[21] @+0x48, x[21] @+0x72, y[21] @+0x9C; u8 hitvalid @+0xC6 */
#define AF_NHIT      0x1Cu
#define AF_HW        0x1Eu
#define AF_HH        0x48u
#define AF_HX        0x72u
#define AF_HY        0x9Cu
#define AF_HVALID    0xC6u
#define SH_MODE      0x12DBu  /* u8 Setting 0x8F (LV-AF-Modus) der Settings-Kopie Shot+0x1160 (+0xEC+n, FUN_026EF450) */
#define SH_FD        0x1834u  /* 0x11C B: u16 n; u32 FW @+0x10, FH @+0x14; u16 main @+0x18;
                                 u32 cx,cy @+0x1C+8i; u32 w,h @+0x9C+8i (i < 16) */
#define FD_FW        0x10u
#define FD_FH        0x14u
#define FD_MAIN      0x18u
#define FD_C         0x1Cu
#define FD_S         0x9Cu
#define FD_MAX       16u

/* Screen 5 (Rueckschau, vt 0x02A5B76C) */
#define SC_ENG       0xB8u    /* Wiedergabe-Engine; +8 BackEnd, BackEnd+0x2FC Slot 0 (u8 gueltig @+5, Job @+0) */
#define SC_KIND      0xEFu
#define SC_ASPECT    0x11Au
#define SC_LEVEL     0x130u
#define SC_CX        0x132u
#define SC_CY        0x134u
#define SC_W         0x136u
#define SC_H         0x138u
#define ENG_BE       0x08u
#define BE_SLOT0     0x2FCu
#define SLOT_VALID   0x05u
#define JOB_SHOT     0x30Cu

/* Capture / lvs */
#define SVC          0x40484708u   /* Service-Manager: +0x14 lvs */
#define SVC_GUARD    0x4041D9E8u
#define LVS_VT       0x02A5EAE4u
#define LVS_EYE_A    0x835Au       /* gepackter Augenpunkt (Stufe 12/eye2/fd3), notes/stage12_face_eye_af.md */
#define LVS_EYE_B    0x835Cu
#define LVS_FACE0    0x8350u       /* Gesichtseintrag 0 (Hauptgesicht): u8 valid (strb/ldrb), X, Y, W, H u16 @+2.. */

#endif
