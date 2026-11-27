/*
 * mod_ini.c — Stufe 1.96 (notes/stage_ini.md): Blob MODC @0x02AF2400, Konfig-Datei MODCFG.INI + Log-Ring + Logdateien.
 *
 * Einsprung nur aus dem GUI-Kontext: Hook HMENS2 (0x0245F710, FUN_0245f62c baut die Zeile [Firmware Info]) ersetzt
 * HMENS. Ablauf je Oeffnen (Entprellung MOD_GAP_MS gegen Redraws):
 *   1. Block holen bzw. einmal je Einschalten anlegen (Firmware-Malloc, Anker MOD_ANCHOR).
 *   2. LV-Sperre und Karte wie FD3SN3 (hp_file.c hpf_card): 300 ms LV-Zaehler, App-/Dateisystem-Objekt.
 *   3. C:\MODCFG.INI, sonst D:\MODCFG.INI: open (Modus 1 = nur lesen), EIN read in den genullten Puffer (der Treiber
 *      meldet keine Byteanzahl, 0-Byte = Dateiende), close. Parsen in die Arbeitskopie, dann unter IRQ-aus
 *      veroeffentlichen (seqlock). Keine Datei -> leere Tabelle (= Defaults der Verbraucher); Lesefehler -> alte Tabelle.
 *   4. Nur wenn LOG=1 in der INI: Ladeergebnis + Eintraege in den Ring, dann neuer Ring-Inhalt in C:\MODLnnnn.TXT
 *      (sonst D:), erste freie Nummer nach der zuletzt benutzten, Existenzprobe open(Modus 1); eine vorhandene Datei
 *      wird nie zum Schreiben geoeffnet.
 *   5. Menuetext "Ver:1.96 sss" (sss = Status, notes/stage_ini.md) im Block; die Huelle springt mit diesem Text
 *      nach FD3SN3 (0x02AE0000, Ausloesezaehler + Diagnosedateien wie 1.94) bei unveraendertem sp/lr.
 * Alle Puffer liegen im Block (flacher Stack an den Datei-API-Aufrufen, Grenze wie FD3SN3).
 * Kein .data/.bss; Firmware-Adressen in mod_ini.ld.
 */
#include "mod_cfg.h"

#define DRAM_LO     0x40000000u
#define DRAM_HI     0xC0000000u
#define FS_VT       0x02A62054u     /* vtable Dateisystem-Objekt (wie fd3_sdlog.c) */
#define APP_GRD     0x4040AA4Cu     /* Guard App-Singleton FUN_02513e08 */
#define APP_OBJ     0x4047C778u     /* App-Singleton, +0x10 = Dateisystem-Objekt */
#define APP_VT      0x02A6456Cu
#define LVCNT       0x4041DB6Cu     /* LV-Schleifenzaehler (fd3_glue.c LVCNT) */
#define VER_ASC     0x02000164u     /* Menue-Version "1.96" */
#define MOD_GAP_MS  2000u
#define MOD_LVWAIT  300
#define MOD_MAXSCAN 100u
#define MOD_MAXNUM  9999u
#define ANCHOR_TRY  0x54444F4Du     /* "MODT": Anlegen laeuft/gescheitert, +0xC = Versuche */

extern int      fw_get_otm(uint32_t *systim);
extern uint32_t fw_malloc(uint32_t dummy, uint32_t size, uint32_t kind);
extern uint32_t fw_irq_off(void);
extern void     fw_irq_on(uint32_t s);
extern int      fw_sd_dly(int ms);
extern int      fw_fs_ready(uint32_t fs, const char *drv);
extern int      fw_fs_wrok(uint32_t fs, const char *drv);
extern int      fw_fs_open(uint32_t fs, const char *path, uint32_t mode, uint32_t *h);
extern int      fw_fs_read(uint32_t fs, uint32_t h, void *buf, uint32_t n);
extern int      fw_fs_write(uint32_t fs, uint32_t h, const void *buf, uint32_t n);
extern int      fw_fs_close(uint32_t fs, uint32_t h);

#define RD32(a)    (*(volatile const uint32_t *)(uintptr_t)(a))
#define WR32(a, v) (*(volatile uint32_t *)(uintptr_t)(a) = (uint32_t)(v))
#define BARRIER()  __asm__ volatile("" ::: "memory")

void mod_log(const char *s);
int32_t mod_cfg_int(const char *key, int32_t def);
int mod_cfg_str(const char *key, char *out, uint32_t n);
const char *mod_mline_c(uint32_t widget, const char *txt);

/* ---------------------------------------------------------------------------------------------------------------------
 * Kleinkram (keine Bibliothek, keine Division)
 */
static int ptr_ok(uint32_t p, uint32_t span)
{
    return (p & 3u) == 0 && p >= DRAM_LO && p < DRAM_HI && span <= DRAM_HI - p;
}

static int otm_ms(uint32_t *ms)
{
    uint32_t t[2];
    t[0] = 0; t[1] = 0;
    if (fw_get_otm(t) != 0)
        return 0;
    *ms = t[1];
    return 1;
}

static const uint32_t P10[10] = { 1000000000u, 100000000u, 10000000u, 1000000u, 100000u, 10000u, 1000u, 100u, 10u, 1u };

/* v dezimal; w > 0: genau w Stellen (fuehrende Nullen, hoehere Stellen abgeschnitten), w == 0: ohne fuehrende Nullen */
static char *put_udec(char *o, uint32_t v, uint32_t w)
{
    int lead = 0;
    for (uint32_t k = 0; k < 10; k++) {
        uint32_t d = 0;
        while (v >= P10[k]) { v -= P10[k]; d++; }
        if (w ? (10u - k <= w) : (d || lead || k == 9)) {
            *o++ = (char)('0' + d);
            lead = 1;
        }
    }
    return o;
}

static char *put_sdec(char *o, int32_t v)
{
    uint32_t u = (uint32_t)v;
    if (v < 0) {
        *o++ = '-';
        u = 0u - u;
    }
    return put_udec(o, u, 0);
}

static char *put_str(char *o, const char *s, const char *end)
{
    while (*s && o < end)
        *o++ = *s++;
    return o;
}

static char upc(char c)
{
    return (c >= 'a' && c <= 'z') ? (char)(c - 32) : c;
}

static int streq(const char *a, const char *b)
{
    while (*a && *a == *b) { a++; b++; }
    return *a == *b;
}

static int key_eq(const char *k, const char *q)         /* q case-insensitive gegen gespeicherten Schluessel */
{
    uint32_t i = 0;
    for (; i < MOD_KEYLEN - 1 && k[i]; i++)
        if (upc(q[i]) != k[i])
            return 0;
    return k[i] == 0 && q[i] == 0;
}

/* ---------------------------------------------------------------------------------------------------------------------
 * Block
 */
static mod_blk *blk_valid(uint32_t p)
{
    if (!ptr_ok(p, MOD_BLK_SIZE))
        return 0;
    if (RD32(p) != MOD_BLK_MAGIC || RD32(p + 4) != p || RD32(p + 8) != MOD_BLK_SIZE || RD32(p + 12) != MOD_LAYOUT)
        return 0;
    return (mod_blk *)(uintptr_t)p;
}

static mod_blk *blk_get(void)
{
    if (RD32(MOD_ANCHOR) != MOD_ANCHOR_MAGIC)
        return 0;
    uint32_t p = RD32(MOD_ANCHOR + 4);
    if (RD32(MOD_ANCHOR + 8) != (p ^ MOD_PTR_XOR))
        return 0;
    return blk_valid(p);
}

/* Nur GUI-Kontext (einziger Schreiber des Ankers). */
__attribute__((noinline))
static mod_blk *blk_create(void)
{
    mod_blk *b = blk_get();
    if (b)
        return b;
    uint32_t tries = RD32(MOD_ANCHOR) == ANCHOR_TRY ? RD32(MOD_ANCHOR + 12) : 0;
    if (tries >= MOD_TRIES)
        return 0;
    WR32(MOD_ANCHOR + 12, tries + 1u);
    WR32(MOD_ANCHOR, ANCHOR_TRY);
    uint32_t q = fw_malloc(0, MOD_BLK_SIZE, 0);
    if (q == 0)
        return 0;
    if (!ptr_ok(q, MOD_BLK_SIZE)) {                 /* unbrauchbar: nie wieder versuchen */
        WR32(MOD_ANCHOR + 12, MOD_TRIES);
        return 0;
    }
    for (uint32_t i = 0; i < MOD_BLK_SIZE; i += 4)
        WR32(q + i, 0);
    WR32(q + 4, q);
    WR32(q + 8, MOD_BLK_SIZE);
    WR32(q + 12, MOD_LAYOUT);
    WR32(q, MOD_BLK_MAGIC);
    WR32(MOD_ANCHOR + 4, q);
    WR32(MOD_ANCHOR + 8, q ^ MOD_PTR_XOR);
    BARRIER();
    WR32(MOD_ANCHOR, MOD_ANCHOR_MAGIC);             /* zuletzt */
    return (mod_blk *)(uintptr_t)q;
}

/* ---------------------------------------------------------------------------------------------------------------------
 * Log-Ring (jede Task): Zeile "tttttttt text\r\n", Kopieren unter IRQ-aus (<= MOD_LOGLINE Byte)
 */
static void ring_put(mod_blk *b, const char *buf, uint32_t n)
{
    uint32_t s = fw_irq_off();
    uint32_t h = *(volatile uint32_t *)&b->log_head;
    for (uint32_t i = 0; i < n; i++)
        ((volatile char *)b->ring)[(h + i) & (MOD_RING - 1u)] = buf[i];
    *(volatile uint32_t *)&b->log_head = h + n;
    fw_irq_on(s);
}

__attribute__((noinline))
void mod_log(const char *s)
{
    mod_blk *b = blk_get();
    if (!b || !s)
        return;
    char buf[MOD_LOGLINE];
    uint32_t now = 0;
    otm_ms(&now);
    char *o = put_udec(buf, now, 8);
    *o++ = ' ';
    o = put_str(o, s, buf + MOD_LOGLINE - 2);
    *o++ = '\r';
    *o++ = '\n';
    ring_put(b, buf, (uint32_t)(o - buf));
}

/* ---------------------------------------------------------------------------------------------------------------------
 * Getter (jede Task): seqlock, hoechstens 4 Versuche, sonst Default
 */
static const mod_ent *find_ent(const mod_blk *b, const char *key, uint32_t n)
{
    for (uint32_t i = 0; i < n && i < MOD_NENT; i++)
        if (key_eq(b->ent[i].key, key))
            return &b->ent[i];
    return 0;
}

__attribute__((noinline))
int32_t mod_cfg_int(const char *key, int32_t def)
{
    mod_blk *b = blk_get();
    if (!b || !key)
        return def;
    for (int t = 0; t < 4; t++) {
        uint32_t s1 = *(volatile uint32_t *)&b->seq;
        BARRIER();
        if (s1 & 1u)
            continue;
        const mod_ent *e = find_ent(b, key, *(volatile uint32_t *)&b->nent);
        int32_t v = def;
        if (e && (e->flags & MOD_EF_INT))
            v = e->ival;
        BARRIER();
        if (*(volatile uint32_t *)&b->seq == s1)
            return v;
    }
    return def;
}

__attribute__((noinline))
int mod_cfg_str(const char *key, char *out, uint32_t n)
{
    mod_blk *b = blk_get();
    if (!b || !key || !out || n == 0)
        return -1;
    for (int t = 0; t < 4; t++) {
        uint32_t s1 = *(volatile uint32_t *)&b->seq;
        BARRIER();
        if (s1 & 1u)
            continue;
        const mod_ent *e = find_ent(b, key, *(volatile uint32_t *)&b->nent);
        int len = -1;
        if (e) {
            uint32_t i = 0;
            for (; i + 1 < n && i < MOD_VALLEN - 1 && e->sval[i]; i++)
                out[i] = e->sval[i];
            out[i] = 0;
            len = (int)i;
        }
        BARRIER();
        if (*(volatile uint32_t *)&b->seq == s1)
            return len;
    }
    out[0] = 0;
    return -1;
}

/* ---------------------------------------------------------------------------------------------------------------------
 * Parser (nur GUI): Zeilen aus b->rbuf in b->stg
 */
typedef struct {
    uint32_t n;                                     /* Eintraege in stg */
    uint32_t err, eline, lines, full;
} pstate;

static int is_sp(char c) { return c == ' ' || c == '\t'; }

static void perr(pstate *ps, uint32_t ln)
{
    if (ps->err == 0)
        ps->eline = ln;
    ps->err++;
}

/* Zahl: [-]dezimal oder 0x hex (bis 0xFFFFFFFF), sonst AN/EIN/ON/JA/YES/TRUE = 1, AUS/OFF/NEIN/NO/FALSE = 0 */
static int parse_int(const char *s, int32_t *out)
{
    static const char *const T[] = { "AN", "EIN", "ON", "JA", "YES", "TRUE" };
    static const char *const F[] = { "AUS", "OFF", "NEIN", "NO", "FALSE" };
    char u[8];
    uint32_t i = 0;
    for (; i < 7 && s[i]; i++)
        u[i] = upc(s[i]);
    u[i] = 0;
    if (!s[i]) {
        for (uint32_t k = 0; k < 6; k++)
            if (streq(u, T[k])) { *out = 1; return 1; }
        for (uint32_t k = 0; k < 5; k++)
            if (streq(u, F[k])) { *out = 0; return 1; }
    }
    int neg = 0;
    uint32_t v = 0;
    if (s[0] == '0' && (s[1] == 'x' || s[1] == 'X')) {
        s += 2;
        if (!*s)
            return 0;
        for (; *s; s++) {
            uint32_t d;
            char c = upc(*s);
            if (c >= '0' && c <= '9') d = (uint32_t)(c - '0');
            else if (c >= 'A' && c <= 'F') d = (uint32_t)(c - 'A' + 10);
            else return 0;
            if (v > 0x0FFFFFFFu)
                return 0;
            v = v << 4 | d;
        }
        *out = (int32_t)v;
        return 1;
    }
    if (*s == '-') { neg = 1; s++; }
    if (!*s)
        return 0;
    for (; *s; s++) {
        if (*s < '0' || *s > '9')
            return 0;
        uint32_t d = (uint32_t)(*s - '0');
        if (v > 214748364u || (v == 214748364u && d > (neg ? 8u : 7u)))
            return 0;
        v = v * 10u + d;
    }
    *out = neg ? (int32_t)(0u - v) : (int32_t)v;
    return 1;
}

/* eine Zeile (b->line, 0-terminiert) */
__attribute__((noinline))
static void do_line(mod_blk *b, pstate *ps, uint32_t ln)
{
    char *s = b->line, *e;
    while (is_sp(*s)) s++;
    e = s;
    while (*e) e++;
    while (e > s && is_sp(e[-1])) e--;
    *e = 0;
    if (!*s || *s == '#' || *s == ';' || *s == '[')
        return;
    char *eq = s;
    while (*eq && *eq != '=') eq++;
    if (!*eq) { perr(ps, ln); return; }
    char *ke = eq;
    while (ke > s && is_sp(ke[-1])) ke--;
    uint32_t kl = (uint32_t)(ke - s);
    if (kl == 0 || kl > MOD_KEYLEN - 1) { perr(ps, ln); return; }
    char key[MOD_KEYLEN];
    for (uint32_t i = 0; i < kl; i++) {
        char c = upc(s[i]);
        if (!((c >= 'A' && c <= 'Z') || (c >= '0' && c <= '9') || c == '_')) { perr(ps, ln); return; }
        key[i] = c;
    }
    key[kl] = 0;
    char *v = eq + 1;
    while (is_sp(*v)) v++;
    uint32_t vl = (uint32_t)(e - v);
    if (e < v) vl = 0;
    if (vl > MOD_VALLEN - 1) { perr(ps, ln); return; }
    uint32_t k = 0;
    while (k < ps->n && !streq(b->stg[k].key, key)) k++;
    if (k == ps->n) {
        if (ps->n >= MOD_NENT) { ps->full++; perr(ps, ln); return; }
        ps->n++;
    }
    mod_ent *d = &b->stg[k];
    for (uint32_t i = 0; i < MOD_KEYLEN; i++) d->key[i] = i <= kl ? key[i] : 0;
    for (uint32_t i = 0; i < MOD_VALLEN; i++) d->sval[i] = i < vl ? v[i] : 0;
    int32_t iv = 0;
    d->flags = parse_int(d->sval, &iv) ? MOD_EF_INT : 0u;
    d->ival = iv;
}

/* b->rbuf (MOD_FILEMAX Byte, Rest 0) -> stg. Rueckgabe Anzahl Eintraege. */
__attribute__((noinline))
static void parse(mod_blk *b, pstate *ps)
{
    const uint8_t *p = b->rbuf, *end = b->rbuf + MOD_FILEMAX;
    uint32_t n = 0, ln = 1, over = 0;
    if (p[0] == 0xEF && p[1] == 0xBB && p[2] == 0xBF)
        p += 3;
    for (; p < end && *p; p++) {
        char c = (char)*p;
        if (c == '\n' || c == '\r') {
            if (c == '\r' && p + 1 < end && p[1] == '\n') p++;
            b->line[n] = 0;
            if (over) perr(ps, ln); else do_line(b, ps, ln);
            n = 0; over = 0; ln++;
            continue;
        }
        if (n < MOD_LINELEN - 1) b->line[n++] = c; else over = 1;
    }
    if (n || over) {
        b->line[n] = 0;
        if (over) perr(ps, ln); else do_line(b, ps, ln);
    } else {
        ln--;
    }
    if (b->rbuf[MOD_FILEMAX - 1] != 0)                /* Datei laenger als MOD_FILEMAX: Rest ignoriert */
        perr(ps, ln);
    ps->lines = ln;
}

static void publish(mod_blk *b, uint32_t n)
{
    uint32_t s = fw_irq_off();
    volatile uint32_t *seq = (volatile uint32_t *)&b->seq;
    *seq = *seq + 1u;
    BARRIER();
    volatile uint32_t *dst = (volatile uint32_t *)(uintptr_t)b->ent;
    const uint32_t *src = (const uint32_t *)(uintptr_t)b->stg;
    for (uint32_t i = 0; i < n * (sizeof(mod_ent) / 4u); i++)
        dst[i] = src[i];
    *(volatile uint32_t *)&b->nent = n;
    BARRIER();
    *seq = *seq + 1u;
    fw_irq_on(s);
}

/* ---------------------------------------------------------------------------------------------------------------------
 * Karte / Dateien (nur GUI)
 */
typedef struct {
    uint32_t fs, h;
} fctx;

static void mk_path(mod_blk *b, char drv, const char *name)
{
    char *o = b->path;
    *o++ = drv; *o++ = ':'; *o++ = '\\';
    o = put_str(o, name, b->path + 15);
    *o = 0;
}

/* LV-Sperre + Dateisystem-Objekt: 0 = ok, sonst L/F */
__attribute__((noinline))
static char card_fs(fctx *c)
{
    uint32_t c0 = RD32(LVCNT);
    fw_sd_dly(MOD_LVWAIT);
    if (RD32(LVCNT) != c0)
        return 'L';
    if (!(RD32(APP_GRD) & 1u) || RD32(APP_OBJ) != APP_VT)
        return 'F';
    uint32_t fs = RD32(APP_OBJ + 0x10u);
    if (!ptr_ok(fs, 0x24) || RD32(fs) != FS_VT)
        return 'F';
    c->fs = fs;
    return 0;
}

__attribute__((noinline))
static int f_open(fctx *c, const char *path, uint32_t mode)
{
    c->h = 0;
    return fw_fs_open(c->fs, path, mode, &c->h) != 0;
}

__attribute__((noinline))
static int f_close(fctx *c)
{
    uint32_t h = c->h;
    c->h = 0;
    if (!h) return 0;
    return fw_fs_close(c->fs, h) != 0;
}

/* Datei lesen: 'O' gelesen, 'N' nicht da, 'R' Lesefehler */
__attribute__((noinline))
static char ini_read(mod_blk *b, fctx *c, char drv)
{
    mk_path(b, drv, "MODCFG.INI");
    if (!f_open(c, b->path, 1)) {
        f_close(c);
        return 'N';
    }
    for (uint32_t i = 0; i < MOD_FILEMAX + 4u; i += 4)
        WR32((uintptr_t)b->rbuf + i, 0);
    int ok = fw_fs_read(c->fs, c->h, b->rbuf, MOD_FILEMAX) != 0;
    f_close(c);
    return ok ? 'O' : 'R';
}

static uint32_t sat(uint32_t v, uint32_t m) { return v > m ? m : v; }

/* INI laden, Ergebnis in b->st usw. */
__attribute__((noinline))
static void do_load(mod_blk *b, uint32_t now)
{
    fctx c;
    c.fs = 0; c.h = 0;
    char st = card_fs(&c), drv = 0;
    pstate ps;
    ps.n = 0; ps.err = 0; ps.eline = 0; ps.lines = 0; ps.full = 0;
    if (!st) {
        static const char D[2] = { 'C', 'D' };
        int any = 0;
        st = 'N';
        for (uint32_t k = 0; k < 2; k++) {
            char dn[3];
            dn[0] = D[k]; dn[1] = ':'; dn[2] = 0;
            if (!fw_fs_ready(c.fs, dn))
                continue;
            any = 1;
            char r = ini_read(b, &c, D[k]);
            if (r == 'N')
                continue;
            drv = D[k];
            st = r;
            break;
        }
        if (!any)
            st = 'M';
    }
    if (st == 'O') {
        parse(b, &ps);
        publish(b, ps.n);
        if (ps.err)
            st = 'E';
    } else if (st == 'N') {
        publish(b, 0);                              /* Datei entfernt -> Defaults */
    }
    b->st = (uint32_t)(uint8_t)drv | (uint32_t)(uint8_t)st << 8 | sat(ps.err, 255) << 16 | sat(ps.eline, 255) << 24;
    b->lines = ps.lines;
    b->nunk = ps.full;
    b->t_load = now;
}

/* Status fuer die Menuezeile (3 Zeichen, nur A-Z 0-9) */
static void status3(const mod_blk *b, char *t)
{
    char st = (char)(b->st >> 8);                   /* if-Kette statt switch: keine Sprungtabelle (Audit: kein ldr pc) */
    if (st == 'O') {
        t[0] = (char)b->st;
        put_udec(t + 1, sat(b->nent, 99), 2);
    } else if (st == 'E') {
        t[0] = 'E';
        put_udec(t + 1, sat(b->st >> 24, 99), 2);
    } else if (st == 'N') {
        t[0] = 'N'; t[1] = 'O'; t[2] = 'F';
    } else if (st == 'L' || st == 'M' || st == 'F' || st == 'R') {
        t[0] = 'S'; t[1] = 'D'; t[2] = st;
    } else {
        t[0] = 'X'; t[1] = 'X'; t[2] = 'X';
    }
}

/* ---------------------------------------------------------------------------------------------------------------------
 * Log: Ladeergebnis in den Ring, Ring in eine neue Datei
 */
__attribute__((noinline))
static void log_load(mod_blk *b)
{
    char buf[96], *o = buf, *end = buf + sizeof(buf) - 1;
    char t[3];
    status3(b, t);
    o = put_str(o, "MOD ", end);
    for (uint32_t i = 0; i < 4; i++) *o++ = *(const char *)(uintptr_t)(VER_ASC + i);
    o = put_str(o, " INI ", end);
    *o++ = t[0]; *o++ = t[1]; *o++ = t[2];
    o = put_str(o, " Z ", end);   o = put_udec(o, b->lines, 0);
    o = put_str(o, " N ", end);   o = put_udec(o, b->nent, 0);
    o = put_str(o, " F ", end);   o = put_udec(o, (b->st >> 16) & 0xFFu, 0);
    o = put_str(o, " ZF ", end);  o = put_udec(o, b->st >> 24, 0);
    o = put_str(o, " V ", end);   o = put_udec(o, b->nunk, 0);
    o = put_str(o, " LOG ", end); o = put_udec(o, b->log_fnum, 0);
    *o++ = ' '; *o++ = b->log_st ? (char)b->log_st : '-';
    o = put_str(o, " WEG ", end); o = put_udec(o, b->log_lost, 0);
    *o = 0;
    mod_log(buf);
    for (uint32_t i = 0; i < b->nent && i < MOD_NENT; i++) {
        const mod_ent *e = &b->ent[i];
        o = buf;
        o = put_str(o, "  ", end);
        o = put_str(o, e->key, end);
        *o++ = '=';
        o = put_str(o, e->sval, end);
        if (e->flags & MOD_EF_INT) {
            o = put_str(o, " (", end);
            o = put_sdec(o, e->ival);
            *o++ = ')';
        }
        *o = 0;
        mod_log(buf);
    }
}

/* Laufwerk zum Schreiben: 0 = ok (c->fs gesetzt, *drv), sonst M/P */
__attribute__((noinline))
static char log_drive(fctx *c, char *drv)
{
    char st = 'M';
    if (fw_fs_ready(c->fs, "C:")) {
        if (fw_fs_wrok(c->fs, "C:")) { *drv = 'C'; return 0; }
        st = 'P';
    }
    if (fw_fs_ready(c->fs, "D:")) {
        if (fw_fs_wrok(c->fs, "D:")) { *drv = 'D'; return 0; }
        st = 'P';
    }
    return st;
}

static void log_path(mod_blk *b, char drv, uint32_t num)
{
    char name[13], *o = name;
    o = put_str(o, "MODL", name + 12);
    o = put_udec(o, num, 4);
    o = put_str(o, ".TXT", name + 12);
    *o = 0;
    mk_path(b, drv, name);
}

/* Ring-Inhalt seit dem letzten Flush in eine neue Datei. Status: O ok, '-' nichts zu tun, A/B/C open/write/close,
 * M/P Karte, V 9999 voll, S Suche erschoepft, L/F wie card_fs. */
__attribute__((noinline))
static void log_flush(mod_blk *b)
{
    fctx c;
    c.fs = 0; c.h = 0;
    uint32_t head = *(volatile uint32_t *)&b->log_head, from = b->log_done;
    if (head == from) {
        b->log_st = '-';
        return;
    }
    char st = card_fs(&c), drv = 0;
    if (!st)
        st = log_drive(&c, &drv);
    if (st) {
        b->log_st = (uint32_t)(uint8_t)st;
        return;
    }
    if (head - from > MOD_RING) {
        b->log_lost += head - from - MOD_RING;
        from = head - MOD_RING;
    }
    uint32_t num = b->log_fnum;
    st = 'S';
    for (uint32_t k = 0; k < MOD_MAXSCAN; k++) {
        num++;
        if (num > MOD_MAXNUM) { st = 'V'; break; }
        log_path(b, drv, num);
        if (f_open(&c, b->path, 1)) {               /* vorhanden: nie ueberschreiben */
            f_close(&c);
            b->log_fnum = num;
            continue;
        }
        f_close(&c);
        if (!f_open(&c, b->path, 0)) { st = 'A'; break; }
        b->log_fnum = num;
        st = 'O';
        uint32_t pos = from;
        while (pos != head) {
            uint32_t off = pos & (MOD_RING - 1u), n = head - pos;
            if (n > MOD_RING - off) n = MOD_RING - off;
            if (!fw_fs_write(c.fs, c.h, b->ring + off, n)) { st = 'B'; break; }
            pos += n;
        }
        if (!f_close(&c) && st == 'O') st = 'C';
        break;
    }
    if (st == 'O' || st == 'B' || st == 'C')
        b->log_done = head;                         /* auch bei Teilfehler: nicht endlos wiederholen */
    uint32_t drverr = c.fs ? (uint32_t)*(volatile const uint8_t *)(uintptr_t)(c.fs + 0x20u) : 0u;
    b->log_st = (uint32_t)(uint8_t)st | drverr << 8;
}

/* ---------------------------------------------------------------------------------------------------------------------
 * Einsprung (GUI, Hook HMENS2 ueber die Huelle mod_v_mline). Rueckgabe = Text fuer FD3SN3.
 */
__attribute__((noinline))
const char *mod_mline_c(uint32_t widget, const char *txt)
{
    (void)widget;
    mod_blk *b = blk_create();
    if (!b)
        return txt;
    uint32_t now = 0;
    if (otm_ms(&now) && (b->ntry == 0 || now - b->t_try >= MOD_GAP_MS)) {
        b->t_try = now;
        if (b->ntry != 0xFFFFFFFFu) b->ntry++;
        do_load(b, now);
        if (mod_cfg_int("LOG", 0)) {
            log_load(b);
            log_flush(b);
        }
    }
    char *o = b->mtxt;
    for (uint32_t i = 0; i < 8 && txt && txt[i]; i++)
        *o++ = txt[i];
    *o++ = ' ';
    status3(b, o);
    o[3] = 0;
    return b->mtxt;
}

__asm__(".section .text.mod_entry,\"ax\",%progbits\n"
        ".arm\n"
        ".global mod_entry\n"
        "mod_entry:\n"
        "    b     mod_v_mline\n"
        "    b     mod_log\n"
        "    b     mod_cfg_int\n"
        "    b     mod_cfg_str\n"
        ".global mod_v_mline\n"
        "mod_v_mline:\n"
        "    push  {r0, r1, r2, lr}\n"
        "    bl    mod_mline_c\n"
        "    mov   r1, r0\n"
        "    pop   {r0, r2, r3, lr}\n"
        "    b     fw_hpf_entry\n"
        ".text\n");
