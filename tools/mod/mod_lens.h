/*
 * mod_lens.h — Objektivprofile aus MODCFG.INI (Stufe 2.04, notes/stage_lens.md). Gemeinsam fuer C5-Zeile und EXIF-Teil.
 *
 * INI:  LENS1 .. LENS9 = <Name>, <mm>[, <Offenblende>]      z. B. "LENS1 = Takumar 50/1.4, 50, 1.4"
 *   Name 1..31 Zeichen (ohne Komma), mm 1..2000 (ganzzahlig), Offenblende 0.7..64 mit hoechstens einer
 *   Nachkommastelle ('.'), optional. Die ganze Zeile hinter '=' ist auf 31 Zeichen begrenzt (MOD_VALLEN).
 *   Ab dem ersten '#' oder ';' ist der Rest Kommentar.
 * Aktives Profil = Setting 0x2AC (global, frei, mitgesichert; notes/feas_lensprofiles.md 6.5) = Profilnummer 1..9,
 * 0 = keins. Gueltig nur, wenn die Profilbrennweite auf den aktuellen SR-Index (Setting 0x94) faellt; sonst gilt
 * "kein Profil" (z. B. nach Aenderung im Pentax-Dialog "Brennweite eingeben").
 * Nur Header-Funktionen (static), kein .data/.bss, keine Division.
 */
#ifndef MOD_LENS_H
#define MOD_LENS_H
#include <stdint.h>

#define ML_ID       0x2AC
#define ML_MAX      9u
#define ML_NAMELEN  32u
#define ML_MM_MAX   2000u

typedef struct {
    char     name[ML_NAMELEN];          /* getrimmt, 0-terminiert */
    uint32_t mm;
    uint32_t f10;                       /* Offenblende * 10, 0 = unbekannt */
} ml_prof;

extern int mod_cfg_str(const char *key, char *out, uint32_t n);

static inline int ml_dig(char c) { return c >= '0' && c <= '9'; }
static inline int ml_sp(char c) { return c == ' ' || c == '\t'; }

/* Zahl aus [s, e): Ziffern, optional '.' + eine Ziffer (wenn frac); Leerraum aussen erlaubt. -> Wert*10^frac, -1 Fehler */
static inline int32_t ml_num(const char *s, const char *e, int frac)
{
    while (s < e && ml_sp(*s)) s++;
    while (e > s && ml_sp(e[-1])) e--;
    if (s == e || !ml_dig(*s)) return -1;
    int32_t v = 0;
    while (s < e && ml_dig(*s)) {
        v = v * 10 + (*s++ - '0');
        if (v > 100000) return -1;
    }
    int32_t f = 0;
    if (s < e && *s == '.' && frac) {
        s++;
        if (s == e || !ml_dig(*s)) return -1;
        f = *s++ - '0';
    }
    if (s != e) return -1;
    return frac ? v * 10 + f : v;
}

/* "Name, mm[, f]" -> 1 ok */
static inline int ml_parse(const char *s, ml_prof *p)
{
    const char *c1 = 0, *c2 = 0, *e = s;
    int n = 0;
    for (; *e; e++)
        if (*e == ',') {
            if (n == 0) c1 = e;
            else if (n == 1) c2 = e;
            n++;
        }
    if (n < 1 || n > 2) return 0;
    const char *a = s, *b = c1;
    while (a < b && ml_sp(*a)) a++;
    while (b > a && ml_sp(b[-1])) b--;
    if (b == a || (uint32_t)(b - a) >= ML_NAMELEN) return 0;
    int32_t mm = ml_num(c1 + 1, n == 2 ? c2 : e, 0);
    if (mm < 1 || mm > (int32_t)ML_MM_MAX) return 0;
    int32_t f10 = 0;
    if (n == 2) {
        f10 = ml_num(c2 + 1, e, 1);
        if (f10 < 7 || f10 > 640) return 0;
    }
    uint32_t i = 0;
    for (; a + i < b; i++) p->name[i] = a[i];
    for (; i < ML_NAMELEN; i++) p->name[i] = 0;
    p->mm = (uint32_t)mm;
    p->f10 = (uint32_t)f10;
    return 1;
}

/* Profil k (1..9) aus der INI -> 1 ok */
static inline int ml_get(uint32_t k, ml_prof *p)
{
    char key[6], v[32];
    if (k < 1u || k > ML_MAX) return 0;
    key[0] = 'L'; key[1] = 'E'; key[2] = 'N'; key[3] = 'S'; key[4] = (char)('0' + k); key[5] = 0;
    int n = mod_cfg_str(key, v, sizeof(v));
    if (n <= 0 || n >= (int)sizeof(v)) return 0;
    v[n] = 0;
    for (int i = 0; i < n; i++)                 /* Kommentar hinter dem Wert (MODC2 speichert roh, review_aiso M1) */
        if (v[i] == '#' || v[i] == ';') { v[i] = 0; break; }
    return ml_parse(v, p);
}

/* naechster Tabellenindex zu mm (gleich weit: kleinerer Index) */
static inline uint32_t ml_nearest(const uint16_t *tab, uint32_t n, uint32_t mm)
{
    uint32_t best = 0, bd = 0xFFFFFFFFu;
    for (uint32_t i = 0; i < n; i++) {
        uint32_t d = tab[i] > mm ? tab[i] - mm : mm - tab[i];
        if (d < bd) { bd = d; best = i; }
    }
    return best;
}

#endif
