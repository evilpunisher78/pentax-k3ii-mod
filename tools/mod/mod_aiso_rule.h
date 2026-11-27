/*
 * mod_aiso_rule.h — Regelparser AISO_SLOW/AISO_STD/AISO_FAST und Schalter AISO, gemeinsam fuer
 *   MAISO (tools/mod/mod_aiso.c, Stufe 2.02: Wirkung im AE-Task) und
 *   MALBL (tools/mod/mod_aisolbl.c, Stufe 2.06: Anzeige im AUTO-ISO-Dialog des Statusbilds).
 * Beide Blobs uebersetzen denselben Quelltext -> die REGEL-ERKENNUNG (FW / 1/N / kXF, AISO = 0) ist identisch.
 * Die Zahlen koennen abweichen (review_aisolbl N1, notes/stage_aisolbl.md 1): MAISO kappt auf die AE-Grenzen, entscheidet
 * "ohne Brennweitendaten" ueber Merker statt Objektivtyp und rechnet mit dem FLcode statt mm.
 * Aus mod_aiso.c herausgezogen (2.06); MAISO bleibt bytegleich (build_stage_aisolbl.py prueft das gegen apply_patch).
 *
 * Werte: FW | 1/N (N 1..8000) | kXF bzw. kF (k 0.1..10, eine Nachkommastelle, '.' oder ',').
 * Ungueltig oder fehlend -> Default (MA_DEF_*, "FW"). Der Wert endet am ersten Leerzeichen/Tab/'#'/';'.
 * Vor dem Einbinden: mod_cfg_str deklariert (MODC2-Sprungtabelle +0xC).
 */
#ifndef MOD_AISO_RULE_H
#define MOD_AISO_RULE_H
#include <stdint.h>

#ifndef MA_DEF_SLOW
#define MA_DEF_SLOW  "FW"
#endif
#ifndef MA_DEF_STD
#define MA_DEF_STD   "FW"
#endif
#ifndef MA_DEF_FAST
#define MA_DEF_FAST  "FW"
#endif

/* Regel: 0 = FW, 1 = fest (v = N), 2 = Faktor (v = k*10) */
typedef struct { int kind; uint32_t v; } rule;

static int is_dig(char c) { return c >= '0' && c <= '9'; }
static char upc(char c) { return (c >= 'a' && c <= 'z') ? (char)(c - 32) : c; }

static rule parse_rule(const char *s)
{
    rule r = { 0, 0 };
    if (s[0] == '1' && s[1] == '/') {
        uint32_t n = 0, i = 2;
        if (!is_dig(s[i])) return r;
        while (is_dig(s[i]) && n <= 100000u) n = n * 10u + (uint32_t)(s[i++] - '0');
        if (s[i] != 0 || n < 1u || n > 8000u) return r;
        r.kind = 1; r.v = n;
        return r;
    }
    uint32_t w = 0, i = 0, frac = 0;
    if (!is_dig(s[0])) return r;
    while (is_dig(s[i]) && w <= 1000u) w = w * 10u + (uint32_t)(s[i++] - '0');
    w *= 10u;
    if (s[i] == '.' || s[i] == ',') {
        i++;
        if (!is_dig(s[i])) return r;
        frac = (uint32_t)(s[i++] - '0');
    }
    w += frac;
    if (upc(s[i]) == 'X') i++;
    if (upc(s[i]) != 'F' || s[i + 1] != 0 || w < 1u || w > 100u) return r;
    r.kind = 2; r.v = w;
    return r;
}

/* Wert holen und am ersten Leerzeichen/Tab/'#'/';' abschneiden (MODC2 speichert alles hinter '=' roh, review_aiso M1).
 * -> Laenge nach dem Abschneiden, -1 ohne Eintrag. */
static int get_val(const char *key, char *buf)
{
    int n = mod_cfg_str(key, buf, 32u);                 /* 32 = MOD_VALLEN: Werte werden nie gekuerzt */
    if (n < 0 || n >= 32)
        return -1;
    buf[n] = 0;
    for (int i = 0; i < n; i++)
        if (buf[i] == ' ' || buf[i] == '\t' || buf[i] == '#' || buf[i] == ';') {
            buf[i] = 0;
            return i;
        }
    return n;
}

__attribute__((noinline))                  /* 32-B-Puffer nur waehrend mod_cfg_str auf dem Stack */
static rule get_rule(const char *key, const char *def)
{
    char buf[32];
    int n = get_val(key, buf);
    return parse_rule(n > 0 ? buf : def);
}

#ifdef MOD_SW
/* Ab 2.30: an/aus nur ueber C5 Seite 2 (Setting 0x2AD Bit MSW_AISO, gesetzt = AUS), nicht mehr ueber AISO in der INI.
 * MOD_SW_RD(cam, id) = Setting-Getter des Blobs (FUN_026f1a50); ohne gueltige Kamera -> aus (Firmware). */
#include "mod_sw.h"
__attribute__((noinline))
static int aiso_off(void)
{
    uint32_t c = fw_cam();
    if ((c & 3u) || c < 0x40000000u || c >= 0xC0000000u)
        return 1;
    return (MOD_SW_RD(c, MOD_SW_ID) & MSW_AISO) != 0u;
}
#else
/* AISO = 0 -> ganze Stufe aus (Firmware-Verhalten, auch keine eigene Anzeige) */
__attribute__((noinline))
static int aiso_off(void)
{
    char sw[32];
    return get_val("AISO", sw) == 1 && sw[0] == '0';
}
#endif

#endif
