/*
 * mod_rvzc.h — Stufen 2.86/2.87 (mod_rvzc.c): Satz-Cache je Datei fuer den
 * PLAY-Zoom auf Fokusstelle. Ergaenzt mod_rvzp.h (Offsets RP_*, Ergebnis-/Quellcodes, Firmware-Konstanten unveraendert).
 *
 * RAM (NOINIT-Luecke, statisch frei geprueft, Stufen-Builder):
 *   0x40408000..0x4040804F  Kopf wie 2.81..2.83 (Layout mod_rvzp.h):
 *                           +0 "RVZP", +4 Boot-Fingerabdruck, +0x08..+0x3F Spiegel des Satzes, den der letzte PLAY-Zoom
 *                           benutzt hat (kein Satz -> Zustand 0, Schluessel = angezeigtes Bild), +0x40..+0x4C Diagnose
 *                           (Ergebnis/Quelle/Art, Mitte, Laeufe, Analysen) wie bisher.
 *   0x40408400..0x4040843F  Cache-Kopf "RVZC" (RC_*).
 *   0x40408440..0x404087FF  RVZC_NSLOT Saetze zu je 0x40 B: +0 Zeitstempel (LRU), +4 Analysen dieser Datei, +0x08..+0x3F
 *                           genau wie Kopf +0x08..+0x3F (RP_STATE..RP_CAF, gleiche Offsets).
 */
#ifndef MOD_RVZC_H
#define MOD_RVZC_H

#define RVZC_HDR       0x40408400u
#define RVZC_MAGIC     0x435A5652u   /* "RVZC" */
#define RVZC_SLOTS     0x40408440u
#define RVZC_SLOT_SIZE 0x40u
#define RVZC_NSLOT     15u
#define RVZC_END       0x40408800u

#define RC_MAGIC   0x00u
#define RC_FP      0x04u   /* Boot-Fingerabdruck wie Kopf +4 */
#define RC_CUR     0x08u   /* Satz der laufenden Analyse (HMNB), RC_NONE = keiner (Pfad ungueltig) */
#define RC_CLOCK   0x0Cu   /* LRU-Uhr: +1 je HMNB und je PLAY-Treffer */
#define RC_NEW     0x10u   /* Diagnose: neu belegte Saetze (davon verdraengt: RC_EVICT) */
#define RC_EVICT   0x14u   /* Diagnose: verdraengte (belegte) Saetze */
#define RC_HIT     0x18u   /* Diagnose: PLAY-Zoom mit Satz */
#define RC_MISS    0x1Cu   /* Diagnose: PLAY-Zoom ohne Satz (P_KEY) */
#define RC_SIZE    0x40u
#define RC_NONE    0xFFFFFFFFu

#define SL_STAMP   0x00u
#define SL_WALKS   0x04u   /* HMNB-Aufrufe fuer diese Datei (inkl. verschachtelter Beginne) */

#endif
