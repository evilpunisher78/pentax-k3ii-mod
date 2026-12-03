/*
 * mod_rvzp.h — Stufe 2.81 "rvzp" (mod_rvzp.c, notes/stage_rvz2.md): PLAY-Zoom auf Fokusstelle. Satz im RAM, Offsets.
 * Satz RVZP_REC 0x40408000..0x4040804F (NOINIT-Luecke, notes/feas_rvz1_infra.md 4.2). u32, LE.
 */
#ifndef MOD_RVZP_H
#define MOD_RVZP_H

#define RVZP_REC       0x40408000u
#define RVZP_REC_SIZE  0x50u
#define RVZP_MAGIC     0x505A5652u   /* "RVZP" */

#define RP_MAGIC   0x00u
#define RP_FP      0x04u   /* Boot-Fingerabdruck MOD2-Anker +0x14 */
#define RP_STATE   0x08u   /* 0 leer, 1 sammelt (HMNB), 2 fertig (Tag-ID > 0x0238 gesehen) */
#define RP_CARD    0x0Cu   /* Karte (s8 aus Pfadobjekt+0x14) */
#define RP_NUM     0x10u   /* Ordner | Datei << 16 (Pfadobjekt +0x10/+0x12) */
#define RP_SEEN    0x14u   /* Bits: 0 = 0x0224, 1 = 0x0060, 2 = 0x0227, 3 = 0x0228, 4 = 0x0231, 5 = 0x0238 */
#define RP_B224    0x18u   /* 0x0224 Byte 3 (LV) | Byte 4 (Modus 0x8F) << 8 | Byte 5 (Hauptgesicht) << 16 */
#define RP_NFACE   0x1Cu   /* 0x0060 Byte 0 */
#define RP_RXY     0x20u   /* 0x0231 x | y << 16 */
#define RP_RWH     0x24u   /* 0x0231 w | h << 16 */
#define RP_FXY     0x28u   /* 0x0227 Eintrag Hauptgesicht: x | y << 16 (Mitte, 720x480) */
#define RP_FWH     0x2Cu   /* 0x0228 Eintrag Hauptgesicht: w | h << 16 */
#define RP_CAF     0x30u   /* 0x0238 Byte 0..13 (16 B) */
#define RP_RES     0x40u   /* Diagnose HPZE/HPZN: Ergebnis P_* | Quelle Q_* << 8 | Art (0 HPZE, 1 HPZN) << 16 */
#define RP_XY      0x44u   /* Diagnose: gesetzte Mitte cx | cy << 16 */
#define RP_ZOOMS   0x48u   /* Diagnose: Anzahl Laeufe HPZE/HPZN */
#define RP_WALKS   0x4Cu   /* Diagnose: Anzahl HMNB (analysierte Dateien) */

#define SEEN_224   0x01u
#define SEEN_060   0x02u
#define SEEN_227   0x04u
#define SEEN_228   0x08u
#define SEEN_231   0x10u
#define SEEN_238   0x20u

/* Ergebnis */
#define P_SET      0u
#define P_SWITCH   1u
#define P_IMG      2u      /* kein Standbild / nicht dekodiert / Zoomobjekt unplausibel / kein 3:2 */
#define P_KEY      3u      /* kein Satz zu diesem Bild (Schluessel, Zustand, Boot) */
#define P_NOLV     4u      /* 0x0224[3] != 1 (Sucher/fremd) oder 0x0231 fehlt/unplausibel */
/* Quelle */
#define Q_NONE     0u
#define Q_FACE     2u      /* Hauptgesicht 0x0227/0x0228, 1/10 Hoehe nach oben */
#define Q_WIN      5u      /* 0x0231 != Suchflaeche und Mitte im Hauptgesicht (CAVE6-Augenfenster) */
#define Q_CAF      3u      /* Mitte der Huelle der "scharf"-Felder 0x0238 */
#define Q_RECT     4u      /* Mitte 0x0231 (Select/Spot/MF-Rahmen, 2.81-Augen-/Gesichtsrahmen) */

/* Firmware */
#define CUR_IMG      0x40409700u   /* angezeigtes Bildobjekt (0x530 B) */
#define IMG_TYPE     0x19u         /* s8 2 = Standbild */
#define IMG_INFO     0x3Cu         /* Bildinfo (FUN_026f0e20): +4 s8 Karte, +6 u16 Ordner, +8 u16 Datei */
#define IMG_DECODED  0x52Cu
#define VIEW_ZOOM    0xF8u         /* Zoomobjekt eingebettet: +4/+8 W/H, +0x1C/+0x20 sichtbar, +0x32 %, +0x38/+0x3C Mitte */
#define TAG_ID       0x04u
#define TAG_TYPE     0x06u
#define TAG_COUNT    0x08u
#define TAG_INLINE   0x0Cu
#define TAG_PTR      0x10u
#define ART_MN       4u

#endif
