/*
 * mod_slap.h — Stufe 2.71 "slow_aperture" (mod_slap.c, notes/stage_slow_aperture.md): Konstanten und Diagnosesatz.
 * Adresse des Satzes (SLAP_REC, 0x40 B bzw. mit SLAP_MIN 0x10 B, 4-ausgerichtet) setzt der Builder per -DSLAP_REC=...;
 * die oeffentliche Stufe 2.76 legt ihn mit SLAP_MIN nach 0x40409470 (Ende der NOINIT-Luecke, build_stage_public276.py).
 * Alle Felder u32, LE.
 */
#ifndef MOD_SLAP_H
#define MOD_SLAP_H
#ifndef SLAP_REC
#error "SLAP_REC (RAM-Adresse des Diagnosesatzes) per -DSLAP_REC=... setzen"
#endif
#define SLAP_MAX_MS    1500u
#ifdef SLAP_MIN
/* SLAP_MIN (Stufe 2.76, oeffentlich): nur der Zustand fuer Grund 2 (Kmd-1-Zaehler), keine Diagnose. 0x10 B. */
#define SLAP_REC_SIZE  0x10u
#define SLAP_MAGIC     0x324E4D53u   /* "SMN2" */
#define SR_MAGIC  0x00u
#define SR_FP     0x04u   /* Boot-Fingerabdruck MOD2-Anker +0x14 (0 ohne Anker) */
#define SR_LAST   0x08u   /* otm des letzten Laufs (Neustarterkennung) */
#define SR_KLAST  0x0Cu   /* zuletzt gesehener seq+0x34E (0xFFFFFFFF = keiner) */
#else
#define SLAP_REC_SIZE  0x40u
#define SLAP_MAGIC     0x31414C53u   /* "SLA1" */
#define SR_MAGIC  0x00u   /* "SLA1" */
#define SR_FP     0x04u   /* Boot-Fingerabdruck MOD2-Anker +0x14 (0 ohne Anker) */
#define SR_LAST   0x08u   /* otm des letzten Laufs (Neustarterkennung) */
#define SR_RUNS   0x0Cu   /* Hook-Laeufe (= Aufnahmen durch FUN_02637d80) */
#define SR_N      0x10u   /* Verzoegerungen */
#define SR_SUM    0x14u   /* Summe gemessene Wartezeit ms */
#define SR_MS     0x18u   /* letzte gemessene Wartezeit ms */
#define SR_KWAIT  0x1Cu   /* letzte Wartezeit auf Kmd 1 fertig (ms) */
#define SR_WHY    0x20u   /* letzter Grund W_* */
#define SR_TMO    0x24u   /* Kmd 1 nach 2000 ms nicht fertig (Anzahl) */
#define SR_KLAST  0x28u   /* zuletzt gesehener seq+0x34E (0xFFFFFFFF = keiner) */
#define SR_SEQ    0x2Cu   /* seq+0xE6 | +0xF4 << 8 | +0xE8 << 16 | +0xF3 << 24 (nach Kmd 1, sonst beim Hook) */
#define SR_CFG    0x30u   /* SLOW_APERTURE_MS nach Begrenzung (SLAP_PROF: Wartezeit des Profils) */
#define SR_PROF   0x34u   /* SLAP_PROF: k | idx << 8 | Setting 0x2AF << 16 | Av_offen << 24 */
#define SR_PF10   0x38u   /* SLAP_PROF: Profil-Offenblende F*10 */
#endif
/* Gruende */
#define W_DONE    0u      /* verzoegert */
#define W_PTR     1u      /* Zeiger Capture/cps/fe/seq ungueltig */
#define W_NOKMD1  2u      /* kein Kmd 1 in diesem Bild */
#define W_SWITCH  3u      /* Schalter 0x2AD Bit 6 aus */
#define W_OFF     4u      /* SLOW_APERTURE_MS 0 / fehlt / INI nicht geladen */
#define W_LEVER   5u      /* Hebel 0 (seq+0xE6) */
#define W_LENS    6u      /* Objektiv mit A-Kontakt auf A / mit ROM / kein Objektiv */
#define W_LV      7u      /* Live View (Capture+0x340) */
#define W_NOSHUT  8u      /* cps+0xCBD: kein Verschluss (Kmd 2) */
#define W_TMO     9u      /* Kmd 1 nach 2000 ms nicht fertig -> keine Wartezeit */
#define W_EAP     10u     /* elektronische Blende (seq+0x4B4) */
#define W_NOPROF  11u     /* SLAP_PROF: kein gueltiges Profil (0x2AC 0, Zeile ungueltig/fehlt, Brennweite != SR-Index) */
#define W_NODLY   12u     /* SLAP_PROF: Profil ohne Wartezeit (4. Feld fehlt oder 0) */
#define W_OPEN    13u     /* SLAP_PROF: Blende offen (0x2AF 0, ungueltig oder <= Profil-Offenblende) */
#endif
