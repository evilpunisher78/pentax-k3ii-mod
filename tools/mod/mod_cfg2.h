/*
 * mod_cfg2.h — Layout 2 des Mod-Konfig-/Log-Blocks (Stufe 2.00 "A", notes/stage_cfg.md). Nachfolger von mod_cfg.h (1.96).
 *
 * Geladen EINMAL je Einschalten aus der Boot-Task von MBOOT2 (Hook HBOOT, notes/stage_boot.md), nur von D: (SD2).
 * Kein Datei-IO aus [Firmware Info] mehr. Sprungtabelle des Blobs MODC2 @0x02AF2400 (Adressen wie 1.96):
 *     0x02AF2400  b mod_boot_load   char mod_boot_load(uint32 fs, const char *bootline) — NUR aus der MBOOT2-Task
 *     0x02AF2404  b mod_log         void mod_log(const char *s): Zeile in den Ring (jede Task; nicht aus IRQ/Handlern)
 *     0x02AF2408  b mod_cfg_int     int32 mod_cfg_int(const char *key, int32 def)
 *     0x02AF240C  b mod_cfg_str     int mod_cfg_str(const char *key, char *out, uint32 n): Laenge oder -1
 * Fehlt der Block oder der Schluessel, liefern die Getter den Default des Aufrufers -> Verhalten wie ohne INI.
 *
 * Anker MOD2_ANCHOR (28 B tote .data, frueher RAM-Tab-Listen; nur tot mit TABP/TABPD), gemeinsam mit MBOOT2:
 *     +0x00 Magic "MOD2" (Hook HBOOT, vor dem Anlegen der Task)
 *     +0x04 Task-Objekt {vt, tid, prio, stksz} (Hook / tk_cre_tsk)
 *     +0x14 otm des Hooks (Einmal-Pruefung)
 *     +0x18 Blockzeiger (Hook: 0; MODC2 in der Task: nach vollstaendigem Anlegen)
 */
#ifndef MOD_CFG2_H
#define MOD_CFG2_H
#include <stdint.h>

#define MOD2_ANCHOR       0x40409518u
#define MOD2_MAGIC        0x32444F4Du   /* "MOD2" */
#define MOD2_BLKPTR       0x18u         /* Offset Blockzeiger im Anker */
#define MOD_BLK_MAGIC     0x4746434Du   /* "MCFG" */
#define MOD_LAYOUT        2u
#define MOD_TRIES         3u            /* malloc-Versuche (je 200 ms Abstand) */

#define MOD_NENT          32u
#define MOD_KEYLEN        20u           /* inkl. 0 */
#define MOD_VALLEN        32u           /* inkl. 0 */
#define MOD_LINELEN       128u          /* Zeilenpuffer inkl. 0; laengere Zeilen = Fehler */
#define MOD_FILEMAX       2048u         /* INI-Groesse (Rest wird ignoriert + Fehler) */
#define MOD_RING          4096u         /* Log-Ring, Zweierpotenz */
#define MOD_LOGLINE       120u          /* max. Zeichen je mod_log-Zeile inkl. Zeitstempel und CR LF */
#define MOD_MAXNUM        9999u         /* MODLnnnn.TXT */

#define MOD_EF_INT        1u            /* ival gueltig (Zahl oder AN/AUS) */

typedef struct {
    char     key[MOD_KEYLEN];           /* Grossbuchstaben, Ziffern, '_' */
    char     sval[MOD_VALLEN];          /* Wert wie in der Datei (getrimmt) */
    int32_t  ival;
    uint32_t flags;
} mod_ent;                              /* 60 B */

typedef struct {
    uint32_t magic, self, size, layout; /* 0x00 */
    uint32_t seq;                       /* 0x10 seqlock fuer ent/nent (ungerade = wird geschrieben) */
    uint32_t nent;                      /* 0x14 veroeffentlichte Eintraege */
    uint32_t st;                        /* 0x18 Laufwerk | Status<<8 | Fehler<<16 (sat 255) | erste Fehlerzeile<<24 (sat 255) */
    uint32_t t_load;                    /* 0x1C otm ms des Ladens */
    uint32_t lines;                     /* 0x20 Zeilen der Datei */
    uint32_t nunk;                      /* 0x24 verworfene Eintraege (voll) */
    uint32_t log_head;                  /* 0x28 Bytes je in den Ring geschrieben (nur unter IRQ-aus) */
    uint32_t log_done;                  /* 0x2C Bytes davon in Dateien */
    uint32_t log_lost;                  /* 0x30 ueberschriebene Bytes (Ring voll) */
    uint32_t log_fnum;                  /* 0x34 letzte Dateinummer MODLnnnn.TXT */
    uint32_t log_st;                    /* 0x38 Status letzter Flush: Zeichen | Treiberfehler<<8 */
    uint32_t log_probes;                /* 0x3C Existenzproben des letzten Flush */
    uint32_t res[16];                   /* 0x40; res[8..15] (+0x60..+0x7F) belegt MALBL 2.06 (Anzeige-Zeile+Text, mod_aisolbl.c) */
    mod_ent  ent[MOD_NENT];             /* 0x80 veroeffentlicht */
    mod_ent  stg[MOD_NENT];             /* Arbeitskopie des Parsers (nur Boot-Task) */
    char     line[MOD_LINELEN];
    char     path[32];
    uint8_t  rbuf[MOD_FILEMAX + 4];     /* Lesepuffer, vor dem Lesen genullt */
    char     ring[MOD_RING];
} mod_blk;

#define MOD_BLK_SIZE ((uint32_t)sizeof(mod_blk))

_Static_assert(sizeof(mod_ent) == 60, "mod_ent");
_Static_assert(__builtin_offsetof(mod_blk, res) == 0x40, "res");
_Static_assert(__builtin_offsetof(mod_blk, ent) == 0x80, "ent");
_Static_assert((MOD_RING & (MOD_RING - 1)) == 0, "Ring keine Zweierpotenz");
_Static_assert(sizeof(mod_blk) % 4 == 0, "Groesse");

#endif
