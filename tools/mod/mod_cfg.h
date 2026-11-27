/*
 * mod_cfg.h — gemeinsames Layout des Mod-Konfig-/Log-Blocks (Stufe 1.96, notes/stage_ini.md).
 *
 * Ein Block (MOD_BLK_SIZE ~10 KiB, Pool 4 wie fd3/hpdiag: klein halten) per Firmware-Malloc, einmal je Einschalten, angelegt NUR im GUI-Kontext (Hook HMENS2 beim
 * Oeffnen von [Firmware Info]). Gefunden ueber den Anker MOD_ANCHOR (28 B tote .data-Liste, frueher RAM-Tab-Listen;
 * seit 1.88 ohne Leser, Pruefung im Builder). Andere Tasks lesen nur (Sprungtabelle des Blobs MODC):
 *     0x02AF2400  b mod_mline       Hook HMENS2 (GUI): INI laden, Log schreiben, dann weiter nach FD3SN3 0x02AE0000
 *     0x02AF2404  b mod_log         void mod_log(const char *s): eine Zeile in den Ring (jede Task; nicht aus IRQ/Handlern)
 *     0x02AF2408  b mod_cfg_int     int32 mod_cfg_int(const char *key, int32 def)
 *     0x02AF240C  b mod_cfg_str     int mod_cfg_str(const char *key, char *out, uint32 n): Laenge oder -1
 * Fehlt der Block oder der Schluessel, liefern die Getter den Default des Aufrufers -> Verhalten wie ohne INI.
 */
#ifndef MOD_CFG_H
#define MOD_CFG_H
#include <stdint.h>

#define MOD_ANCHOR        0x40409518u   /* +0 Magic, +4 Block, +8 Block ^ MOD_PTR_XOR, +0xC Anlege-Versuche */
#define MOD_ANCHOR_MAGIC  0x31444F4Du   /* "MOD1" */
#define MOD_PTR_XOR       0xA5C3965Au
#define MOD_BLK_MAGIC     0x4746434Du   /* "MCFG" */
#define MOD_LAYOUT        1u
#define MOD_TRIES         8u            /* malloc-Versuche je Einschalten */

#define MOD_NENT          32u
#define MOD_KEYLEN        20u           /* inkl. 0 */
#define MOD_VALLEN        32u           /* inkl. 0 */
#define MOD_LINELEN       128u          /* Zeilenpuffer inkl. 0; laengere Zeilen = Fehler */
#define MOD_FILEMAX       2048u         /* INI-Groesse (Rest wird ignoriert + Fehler); Firmware SYSPARAM: 1 KiB */
#define MOD_RING          4096u         /* Log-Ring, Zweierpotenz */
#define MOD_LOGLINE       120u          /* max. Zeichen je mod_log-Zeile inkl. Zeitstempel und CR LF */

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
    uint32_t t_load;                    /* 0x1C otm ms des letzten Ladeversuchs mit Ergebnis */
    uint32_t lines;                     /* 0x20 Zeilen der letzten Datei */
    uint32_t nunk;                      /* 0x24 verworfene Eintraege (voll) */
    uint32_t t_try;                     /* 0x28 otm des letzten Versuchs (Entprellung) */
    uint32_t ntry;                      /* 0x2C Versuche */
    uint32_t log_head;                  /* 0x30 Bytes je in den Ring geschrieben (nur unter IRQ-aus) */
    uint32_t log_done;                  /* 0x34 Bytes davon in Dateien */
    uint32_t log_lost;                  /* 0x38 ueberschriebene Bytes (Ring voll) */
    uint32_t log_fnum;                  /* 0x3C letzte Dateinummer MODLnnnn.TXT */
    uint32_t log_st;                    /* 0x40 Status letzter Flush: Zeichen | Treiberfehler<<8 */
    char     mtxt[16];                  /* 0x44 Menuetext fuer FD3SN3 */
    uint32_t res[11];                   /* 0x54 */
    mod_ent  ent[MOD_NENT];             /* 0x80 veroeffentlicht */
    mod_ent  stg[MOD_NENT];             /* Arbeitskopie des Parsers (nur GUI) */
    char     line[MOD_LINELEN];
    char     path[16];
    uint8_t  rbuf[MOD_FILEMAX + 4];     /* Lesepuffer, vor jedem Lesen genullt */
    char     ring[MOD_RING];
} mod_blk;

#define MOD_BLK_SIZE ((uint32_t)sizeof(mod_blk))

_Static_assert(sizeof(mod_ent) == 60, "mod_ent");
_Static_assert(__builtin_offsetof(mod_blk, mtxt) == 0x44, "mtxt");
_Static_assert(__builtin_offsetof(mod_blk, ent) == 0x80, "ent");
_Static_assert((MOD_RING & (MOD_RING - 1)) == 0, "Ring keine Zweierpotenz");
_Static_assert(sizeof(mod_blk) % 4 == 0, "Groesse");

#endif
