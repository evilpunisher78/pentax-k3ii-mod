/*
 * mod_sw.h — Schalter der eigenen Stufen auf C5 Seite 2 ("6", Stufe 2.30, notes/stage_c5p2.md).
 * Setting 0x2AD (global, nicht gebankt, ROM-Default 0, mitgesichert; notes/feas_lensprofiles.md), Bit gesetzt = AN,
 * Ausnahme MSW_INV (Auto-ISO-Zeit: gesetzt = AUS, damit nach dem Flash wie 2.28 inkl. SR-Brennweite; review_c5p2 M3).
 * Bit 7 merkt sich nur die angezeigte C5-Seite (tools/c5/c5_menu3.c, C5_PAGE2).
 * Lesen ueber FUN_026f1a50(cam, id): fuer IDs >= 0x180 ignoriert FUN_02701ef4 den Slot (global).
 */
#ifndef MOD_SW_H
#define MOD_SW_H
#define MOD_SW_ID    0x2AD
#define MSW_LICHT    0x01u            /* Lichtermessung (mittenbetont im LV) */
#define MSW_WARN     0x02u            /* LV-Zeitwarnung */
#define MSW_AISO     0x04u            /* Auto-ISO-Mindestzeit (MAISO/MALBL), gesetzt = AUS */
#define MSW_PROF     0x08u            /* LV Profilname */
#define MSW_FOCUS    0x10u            /* LV Fokuswert */
#define MSW_PEAK     0x20u            /* 2.34 PKDIM (verworfen); dasselbe Bit ab 2.36 = MSW_BLINK */
#define MSW_BLINK    0x20u            /* Peaking blinkt (PKBLK, Stufe 2.36), Zeile 6 "PEAKING BLINKT" */
#define MSW_RVZ      0x20u            /* Rueckschau-Zoom auf AF-Punkt (RVZ, Stufe 2.80), Zeile 6 "REVIEW ZOOM AF";
                                         nur 2.56/2.77-Linie (dort Bit 5 frei), in der 2.36-Linie = MSW_BLINK */
#define MSW_MAPV     0x40u            /* M-Objektiv-Blende (MLAP, Stufe 2.56), Zeile 7 "M LENS APERTURE" */
#define MSW_PAGE     0x80u            /* C5 zeigt Seite 2 (kein Funktionsschalter) */
#define MSW_INV      MSW_AISO         /* Bits mit umgekehrtem Sinn */
#endif
