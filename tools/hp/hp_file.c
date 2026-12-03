/*
 * hp_file.c — Stufe 1.76 (notes/stage_hpdiag.md): Blob FD3SN @0x02AE0000 (ersetzt FD3SC im selben Slot, Hook HMENS).
 *
 * Beim Oeffnen von [Firmware Info] entstehen NEUE, nummerierte Dateien statt FD3DIAG.TXT / FD3CROP.BIN:
 *     HPDGnnnn.TXT   Halbdruck-Diagnose (immer, auch ohne fd3-Block und ohne Diagnoseblock)
 *     FD3Dnnnn.TXT   Inhalt bytegenau wie FD3DIAG.TXT (nur wenn der fd3-Block existiert)
 *     FD3Cnnnn.BIN   Inhalt bytegenau wie FD3CROP.BIN (nur wenn der Dump-Block existiert)
 * nnnn (0001..9999) = kleinste Nummer ab der zuletzt benutzten (lvs-Zelle, nach dem Einschalten ab 1), fuer die KEINE
 * der drei Dateien existiert. Existenzprobe = open Modus 1 (nur lesen) + close. Eine vorhandene Datei wird nie zum
 * Schreiben geoeffnet. Jedes Oeffnen schreibt (Entprellung FD3S_GAP_MS gegen Redraws); LV-Sperre, Karte bereit/
 * schreibbar und die Fehlerpfade wie FD3SC.
 *
 * tools/fd3/fd3_sdlog.c (und damit fd3_glue.c) wird UNVERAENDERT mit den FD3SC-Schaltern eingebunden: Blocklayout,
 * get_blk, k_get, dg_views, sd_line, sd_views, cr_views sind dieselben wie in 1.74. Der alte Einsprung fd3s_mline
 * wird vom Linker verworfen.
 *
 * Stufe 1.80 (notes/stage_hppoll.md, -DHP_POLL, Blob FD3SN2 im selben Slot): einzige Unterschiede sind die Layoutnummer 2
 * (Kopf "L:2", Blockpruefung) und drei zusaetzliche Wortzeilen PA1..PA3 (Zaehler/Zustand der Poll-Aktion) nach OPN3.
 * Nummernlogik, FD3Dnnnn.TXT und FD3Cnnnn.BIN sind unveraendert. Ohne -DHP_POLL entsteht bytegleich FD3SN (1.76).
 */
#include "../fd3/fd3_sdlog.c"
#include "hp_layout.h"

#if !FD3S_CROP
#error "hp_file.c setzt die FD3SC-Schalter voraus"
#endif

#ifndef HPF_MAXSCAN
#define HPF_MAXSCAN 400u      /* hoechstens so viele Nummern je Oeffnen pruefen (harte Schleifengrenze) */
#endif
#define HPF_MAXNUM  9999u
#define HPF_LL      64u       /* Zeilenlaenge HPDG inkl. CR LF */

typedef struct {
    uint32_t fs, lvs, now, h;
    uint32_t drv;                                   /* 'C' / 'D', 0 = keins */
    uint32_t num;                                   /* Dateinummer dieses Oeffnens */
    uint32_t perr;                                  /* fs+0x20 nach der letzten gescheiterten Existenzprobe */
    uint32_t natt;                                  /* Versuchszaehler des fd3-Blocks (Kopfzeile FD3D, wie bisher) */
    uint32_t hp;                                    /* Diagnoseblock oder 0 */
    fd3_blk *b;                                     /* fd3-Block oder 0 */
    char g, hs, ds, cs;                             /* global (0 = Nummer gefunden) / HPDG / FD3D / FD3C */
    char path[16];
} hpf_ctx;

__attribute__((noinline))
static void hpf_path(hpf_ctx *c, uint32_t kind)
{
    static const char tag[3][8] = { "HPDGTXT", "FD3DTXT", "FD3CBIN" };
    char *p = c->path;
    p[0] = (char)c->drv; p[1] = ':'; p[2] = '\\';
    for (int i = 0; i < 4; i++) p[3 + i] = tag[kind][i];
    put_dec(p + 7, c->num, 4);
    p[11] = '.';
    for (int i = 0; i < 3; i++) p[12 + i] = tag[kind][4 + i];
    p[15] = 0;
}

/* Pfad steht in c->path (hpf_path). Eigener, flacher Rahmen: jeder open-Aufruf liegt gleich tief. */
__attribute__((noinline))
static int hpf_open(hpf_ctx *c, uint32_t mode)
{
    c->h = 0;
    return fw_fs_open(c->fs, c->path, mode, &c->h) != 0;
}

__attribute__((noinline))
static int hpf_close(hpf_ctx *c)
{
    uint32_t h = c->h;
    c->h = 0;
    if (!h) return 0;
    return fw_fs_close(c->fs, h) != 0;
}

/* 1 = Datei kind/c->num existiert (liess sich zum Lesen oeffnen) */
static int hpf_exists(hpf_ctx *c, uint32_t kind)
{
    hpf_path(c, kind);
    if (hpf_open(c, 1)) {
        hpf_close(c);
        return 1;
    }
    c->perr = RD8(c->fs + 0x20);
    hpf_close(c);                                   /* h == 0 -> nichts */
    return 0;
}

/* Freie Nummer ab start suchen. 0 = gefunden (c->num), 'V' = bis 9999 alles belegt, 'N' = Suchgrenze erreicht
 * (c->num = letzte gepruefte, belegte Nummer; das naechste Oeffnen sucht dort weiter). */
static char hpf_find(hpf_ctx *c, uint32_t start)
{
    for (uint32_t k = 0; k < HPF_MAXSCAN; k++) {
        uint32_t n = start + k;
        if (n > HPF_MAXNUM)
            return 'V';
        c->num = n;
        if (!hpf_exists(c, 0) && !hpf_exists(c, 1) && !hpf_exists(c, 2))
            return 0;
    }
    return 'N';
}

/* LV-Sperre, Dateisystem-Objekt, Laufwerk (wie sd_write in fd3_sdlog.c). 0 = ok, sonst L F M P */
__attribute__((noinline))
static char hpf_card(hpf_ctx *c)
{
    uint32_t c0 = RD32(LVCNT);
    fw_sd_dly(FD3S_LVWAIT_MS);
    if (RD32(LVCNT) != c0)
        return 'L';
    if (!(RD32(APP_GRD) & 1u) || RD32(APP_OBJ) != APP_VT)
        return 'F';
    uint32_t fs = RD32(APP_OBJ + 0x10u);
    if (!ptr_ok(fs, 0x24) || RD32(fs) != FS_VT)
        return 'F';
    c->fs = fs;
    char st = 'M';
    if (fw_fs_ready(fs, "C:")) {
        if (fw_fs_wrok(fs, "C:")) { c->drv = 'C'; return 0; }
        st = 'P';
    }
    if (fw_fs_ready(fs, "D:")) {
        if (fw_fs_wrok(fs, "D:")) { c->drv = 'D'; return 0; }
        st = 'P';
    }
    return st;
}

static void put_hex8(char *p, uint32_t v)
{
    for (int i = 0; i < 8; i++)
        p[i] = hexc(v >> (28 - 4 * i));
}

/* Diagnoseblock pruefen: 0 = keiner/ungueltig */
static uint32_t hpf_blk(uint32_t lvs)
{
    uint32_t p = RD32(lvs + HP_OFF_PTR), k = RD32(lvs + HP_OFF_PCHK);
    if (k == (p ^ HP_PTR_MAGIC) && ptr_ok(p, HP_SIZE) && RD32(p) == HP_MAGIC && RD32(p + 4) == p &&
        RD32(p + 8) == HP_SIZE && RD32(p + 12) == HP_LAYOUT_CUR)
        return p;
    return 0;
}

typedef struct { char name[6]; uint8_t n; uint8_t pad; uint16_t off; } hpf_row;
static const hpf_row HPF_ROWS[] = {
    { "HDR",  6, 0, 0x000 },
    { "DN",   6, 0, HP_DN_TOTAL }, { "DN2", 1, 0, HP_DN_NOSNAP },
    { "DNG1", 6, 0, HP_DN_GATE }, { "DNG2", 6, 0, HP_DN_GATE + 24 }, { "DNG3", 4, 0, HP_DN_GATE + 48 },
    { "UP",   5, 0, HP_UP_TOTAL }, { "UPF1", 6, 0, HP_UP_FATE }, { "UPF2", 2, 0, HP_UP_FATE + 24 },
    { "TK",   6, 0, HP_TK_TOTAL }, { "TK2", 2, 0, HP_TK_DTMAX },
    { "TKD1", 6, 0, HP_TK_DT }, { "TKD2", 6, 0, HP_TK_DT + 24 },
    { "PL",   6, 0, HP_PL_STATE }, { "PL2", 6, 0, HP_PL_HOPEN }, { "PL3", 1, 0, HP_PL_STFIX },
    { "FIX1", 6, 0, HP_PL_FIX }, { "FIX2", 6, 0, HP_PL_FIX + 24 },
    { "STO1", 6, 0, HP_PL_STOBS }, { "STO2", 6, 0, HP_PL_STOBS + 24 },
    { "OP",   6, 0, HP_OP_TOTAL },
    { "OPA1", 6, 0, HP_OP_ALL }, { "OPA2", 6, 0, HP_OP_ALL + 24 }, { "OPA3", 4, 0, HP_OP_ALL + 48 },
    { "OPN1", 6, 0, HP_OP_NS }, { "OPN2", 6, 0, HP_OP_NS + 24 }, { "OPN3", 4, 0, HP_OP_NS + 48 },
};
#define HPF_NROWS ((uint32_t)(sizeof(HPF_ROWS) / sizeof(HPF_ROWS[0])))
#ifdef HP_POLL
#define HPF_R2(nm, cnt, o) { nm, cnt, 0, o }
static const hpf_row HPF_ROWS2[] = {                /* Layout 2: Poll-Aktion (read_hpdg.ROWS2) */
    HPF_R2("PA1", 6, HP_PA_OPEN), HPF_R2("PA2", 6, HP_PA_CFAIL), HPF_R2("PA3", 6, HP_PA_TRIES),
};
#define HPF_NROWS2 ((uint32_t)(sizeof(HPF_ROWS2) / sizeof(HPF_ROWS2[0])))
#else
#define HPF_NROWS2 0u
#endif

static void hpf_words(char *L, const char *name, uint32_t a, uint32_t n)
{
    for (uint32_t i = 0; i < 5 && name[i]; i++) L[i] = name[i];
    for (uint32_t j = 0; j < n; j++)
        put_hex8(L + 6 + 9 * j, RD32(a + 4 * j));
}

static uint32_t ring_cnt(uint32_t hp, uint32_t seqoff, uint32_t n)
{
    uint32_t s = RD32(hp + seqoff);
    return s < n ? s : n;
}

/* Ringzeile j (chronologisch, 0 = aeltester): "D07 tttttttt <20 Byte hex> aaaaaaaa" */
static void hpf_ring(char *L, char tagc, uint32_t hp, uint32_t ring, uint32_t n, uint32_t seqoff, uint32_t j)
{
    uint32_t s = RD32(hp + seqoff);
    uint32_t e = hp + ring + ((s < n ? j : s + j) & (n - 1u)) * HP_EV;
    L[0] = tagc;
    put_dec(L + 1, j, 2);
    put_hex8(L + 4, RD32(e));
    for (uint32_t k = 0; k < 20; k++) {
        uint32_t v = RD8(e + 4 + k);
        L[13 + 2 * k] = hexc(v >> 4);
        L[14 + 2 * k] = hexc(v);
    }
    put_hex8(L + 54, RD32(e + 28));
}

/* Zeile i der HPDG-Datei; Rueckgabe 0 = Datei zu Ende (i liegt hinter END) */
static int hpf_line(const hpf_ctx *c, uint32_t i, char *L)
{
    uint32_t hp = c->hp, lvs = c->lvs;
    for (uint32_t k = 0; k < HPF_LL - 2; k++) L[k] = ' ';
    L[HPF_LL - 2] = '\r'; L[HPF_LL - 1] = '\n';
    if (i == 0) {                                   /* "HPDG 1.76 N:0012 T:0000123456 L:1 B:OK   E:00" */
        put_str(L, "HPDG ");
        for (uint32_t k = 0; k < 4; k++) L[5 + k] = (char)RD8(VER_ASC + k);
        put_str(L + 9, " N:");
        put_dec(L + 12, c->num, 4);
        put_str(L + 16, " T:");
        put_dec(L + 19, c->now, 10);
        put_str(L + 29, " L:");
        L[32] = hexc(HP_LAYOUT_CUR);
        put_str(L + 33, " B:");
        put_str(L + 36, hp ? "OK" : (RD32(lvs + HP_OFF_PTR) | RD32(lvs + HP_OFF_PCHK)) ? "BAD" : "NONE");
        put_str(L + 40, " E:");
        L[43] = hexc(c->perr >> 4); L[44] = hexc(c->perr);
        return 1;
    }
    if (i == 1) { hpf_words(L, "LVS1", lvs + HP_OFF_PTR, 6); return 1; }     /* lvs+0x83B0..C7 */
    if (i == 2) { hpf_words(L, "LVS2", lvs + 0x83C8u, 4); return 1; }         /* R10, R10B (Stufe 14) */
    if (i == 3) { hpf_words(L, "LVS3", lvs + 0x83E4u, 5); return 1; }         /* DIAG (CAVED) */
    i -= 4;
    if (hp) {
        if (i < HPF_NROWS) {
            hpf_words(L, HPF_ROWS[i].name, hp + HPF_ROWS[i].off, HPF_ROWS[i].n);
            return 1;
        }
        i -= HPF_NROWS;
#ifdef HP_POLL
        if (i < HPF_NROWS2) {
            hpf_words(L, HPF_ROWS2[i].name, hp + HPF_ROWS2[i].off, HPF_ROWS2[i].n);
            return 1;
        }
        i -= HPF_NROWS2;
#endif
        uint32_t n = ring_cnt(hp, HP_DN_SEQ, HP_N_DN);
        if (i < n) { hpf_ring(L, 'D', hp, HP_RING_DN, HP_N_DN, HP_DN_SEQ, i); return 1; }
        i -= n;
        n = ring_cnt(hp, HP_UP_SEQ, HP_N_UP);
        if (i < n) { hpf_ring(L, 'U', hp, HP_RING_UP, HP_N_UP, HP_UP_SEQ, i); return 1; }
        i -= n;
        n = ring_cnt(hp, HP_PL_SEQ, HP_N_PL);
        if (i < n) { hpf_ring(L, 'P', hp, HP_RING_PL, HP_N_PL, HP_PL_SEQ, i); return 1; }
        i -= n;
        n = ring_cnt(hp, HP_OP_SEQ, HP_N_OP);
        if (i < n) { hpf_ring(L, 'O', hp, HP_RING_OP, HP_N_OP, HP_OP_SEQ, i); return 1; }
        i -= n;
    }
    if (i == 0) { put_str(L, "END"); return 1; }
    return 0;
}

/* Schreiber: Datei ist offen (c->h). 1 = alles geschrieben */
__attribute__((noinline))
static int hpf_w_hpdg(hpf_ctx *c)
{
    char L[HPF_LL];
    for (uint32_t i = 0; i < 4u + HPF_NROWS + HPF_NROWS2 + HP_N_DN + HP_N_UP + HP_N_PL + HP_N_OP + 1u; i++) {
        if (!hpf_line(c, i, L))
            break;
        if (!fw_fs_write(c->fs, c->h, L, HPF_LL))
            return 0;
    }
    return 1;
}

__attribute__((noinline))
static int hpf_w_fd3d(hpf_ctx *c)
{
    char L[FD3S_LL];
    for (uint32_t i = 0; i < FD3S_NL; i++) {
        sd_line(c->b, c->lvs, i, c->natt, c->now, L);
        if (!fw_fs_write(c->fs, c->h, L, FD3S_LL))
            return 0;
    }
    return 1;
}

__attribute__((noinline))
static int hpf_w_fd3c(hpf_ctx *c, uint32_t k)
{
    for (uint32_t off = 0; off < K_SIZE; off += K_CHUNK)
        if (!fw_fs_write(c->fs, c->h, (const void *)(uintptr_t)(k + off), K_CHUNK))
            return 0;
    return 1;
}

/* GUI-Kopf des Dump-Blocks (wie crop_write in fd3_sdlog.c). 0 = kein Dump-Block */
__attribute__((noinline))
static uint32_t hpf_prep_fd3c(hpf_ctx *c)
{
    fd3_blk *b = c->b;
    uint32_t k = k_get(b, 0);
    if (!k)
        return 0;
    WR32(k + 0x40, RD32(VER_ASC)); WR32(k + 0x44, c->natt); WR32(k + 0x48, S_MS(b)); WR32(k + 0x4c, b->pcnt);
    WR32(k + 0x50, 0); WR32(k + 0x54, c->lvs); WR32(k + 0x58, RD32(LVCNT));
    uint32_t ms = 0;
    for (uint32_t a = K_MODEL_ADDR; a < K_MODEL_ADDR + K_MODEL_LEN; a += 4)
        ms += RD32(a);
    WR32(k + 0x5c, ms); WR32(k + 0x60, K_MODEL_ADDR); WR32(k + 0x64, K_MODEL_LEN);
    uint32_t sum = 0;
    for (uint32_t i = 0; i < K_SIZE; i += 4)
        sum += RD32(k + i);
    WR32(k + 0x50, 0u - sum);
    return k;
}

/* Eine Datei: neu anlegen (Modus 0; die Nummer wurde vorher als frei geprueft), schreiben, schliessen.
 * Status O / A (open) / B (write) / C (close); *err = fs+0x20 danach (wie FD3SC). */
static char hpf_file(hpf_ctx *c, uint32_t kind, uint32_t k, uint32_t *err)
{
    hpf_path(c, kind);
    if (!hpf_open(c, 0)) {
        *err = RD8(c->fs + 0x20);
        hpf_close(c);
        return 'A';
    }
    int ok = kind == 0 ? hpf_w_hpdg(c) : kind == 1 ? hpf_w_fd3d(c) : hpf_w_fd3c(c, k);
    char st = ok ? 'O' : 'B';
    if (!hpf_close(c) && st == 'O')
        st = 'C';
    *err = RD8(c->fs + 0x20);
    return st;
}

static void hpf_state(uint32_t lvs, uint32_t num, char st, uint32_t err, uint32_t now)
{
    uint32_t w0 = (num & 0xFFFFu) | (uint32_t)(uint8_t)st << 16 | (err & 0xFFu) << 24;
    WR32(lvs + HP_OFF_FNUM, w0);
    WR32(lvs + HP_OFF_FMS, now);
    WR32(lvs + HP_OFF_FCHK, w0 ^ now ^ HP_FILE_MAGIC);
}

/* gueltiger Dateizustand aus lvs: 1 = ok (*w0, *w1), sonst 0 und beide 0 */
static int hpf_getstate(uint32_t lvs, uint32_t *w0, uint32_t *w1)
{
    uint32_t a = RD32(lvs + HP_OFF_FNUM), b = RD32(lvs + HP_OFF_FMS);
    if (RD32(lvs + HP_OFF_FCHK) != (a ^ b ^ HP_FILE_MAGIC) || (a & 0xFFFFu) > HPF_MAXNUM) {
        *w0 = 0; *w1 = 0;
        return 0;
    }
    *w0 = a; *w1 = b;
    return 1;
}

static int created(char st) { return st == 'O' || st == 'B' || st == 'C'; }

/* Rueckgabe 0 = kein Versuch; sonst Bit 0 gesetzt, g<<8, hs<<16, ds<<24, cs<<32, Nummer<<40 (hpf_menu) */
#define HPF_RES(c) (1ull | (uint64_t)(uint8_t)(c)->g << 8 | (uint64_t)(uint8_t)(c)->hs << 16 | (uint64_t)(uint8_t)(c)->ds << 24 | \
                    (uint64_t)(uint8_t)(c)->cs << 32 | (uint64_t)((c)->num & 0xFFFFu) << 40)
__attribute__((noinline))
static uint64_t hpf_step(void)
{
    hpf_ctx ctx, *c = &ctx;
    char lc;
    uint32_t lvs = find_lvs(&lc);
    if (!lvs) return 0;
    uint32_t now = 0;
    if (!otm_ms(&now)) return 0;
    uint32_t w0, w1;
    hpf_getstate(lvs, &w0, &w1);
    uint32_t last = w0 & 0xFFFFu;
    if (((w0 >> 16) & 0xFFu) != 0 && now - w1 < FD3S_GAP_MS)
        return 0;                                    /* Entprellung: Redraw / zweiter Aufruf */
    hpf_state(lvs, last, 'S', 0, now);              /* 'S' = Versuch laeuft */
    c->lvs = lvs; c->now = now; c->fs = 0; c->h = 0; c->drv = 0; c->num = 0; c->perr = 0; c->natt = 0;
    c->hp = hpf_blk(lvs);
    fd3_blk *b = get_blk(lvs, 0);
    c->b = b;
    if (b) {
        uint32_t n = S_W2(b) & 0xFFFFu;
        if (n < 0xFFFFu) n++;
        c->natt = n;
        S_MS(b) = now;
        S_W2(b) = n | (uint32_t)'S' << 16;
    }
    char g = hpf_card(c);
    if (!g)
        g = hpf_find(c, last + 1u);
    c->g = g;
    c->hs = 'X'; c->ds = b ? 'X' : 'N'; c->cs = b ? 'X' : 'N';
    uint32_t herr = 0, derr = 0, cerr = 0;
    if (g == 'N')
        last = c->num;                               /* alle bis hier belegt: naechstes Mal dort weiter */
    if (!g) {
        c->hs = hpf_file(c, 0, 0, &herr);
        if (b) {
            c->ds = hpf_file(c, 1, 0, &derr);
            b->cr_w2 = c->natt | (uint32_t)'S' << 16;
            uint32_t k = hpf_prep_fd3c(c);
            c->cs = k ? hpf_file(c, 2, k, &cerr) : 'N';
        }
        if (created(c->hs) || created(c->ds) || created(c->cs))
            last = c->num;
    }
    if (b) {                                         /* Zustand im fd3-Block wie FD3SC (Rohzeilen R3F0/R440, Ansichten) */
        char ds = g ? g : c->ds, cs = c->cs;
        uint32_t drv = c->drv;
        if (ds == 'O') {
            S_PC(b) = b->pcnt;
            uint32_t ok = S_W3(b) >> 16;
            if (ok < 0xFFFFu) ok++;
            S_W3(b) = drv | ok << 16;
        } else if (drv) {
            S_W3(b) = drv | (S_W3(b) & 0xFFFF0000u);
        }
        S_W2(b) = c->natt | (uint32_t)(uint8_t)ds << 16 | (derr & 0xFFu) << 24;
        if (cs == 'O') {
            uint32_t ok = b->cr_w3 >> 16;
            if (ok < 0xFFFFu) ok++;
            b->cr_w3 = drv | ok << 16;
        } else if (cs != 'X' && cs != 'N') {
            b->cr_w3 = drv | (b->cr_w3 & 0xFFFF0000u);
        }
        b->cr_w2 = c->natt | (uint32_t)(uint8_t)cs << 16 | (cerr & 0xFFu) << 24;
    }
    hpf_state(lvs, last, g ? g : c->hs, herr, now);
    return HPF_RES(c);
}

/* Ansicht des Dateizustands: "HPO0012" (Status + letzte Nummer) bzw. "HP.NULL" */
static void hpf_view(uint32_t lvs, char *t)
{
    uint32_t w0, w1;
    hpf_getstate(lvs, &w0, &w1);
    if (((w0 >> 16) & 0xFFu) == 0) {
        put_str(t, "HP.NULL");
    } else {
        t[0] = 'H'; t[1] = 'P'; t[2] = letter(w0 >> 16);
        put_dec(t + 3, w0 & 0xFFFFu, 4);
    }
}

static void hpf_menu(uint32_t lvs, char *dst, uint64_t res)
{
    int att = (int)(res & 1u);
    uint32_t rg = (uint32_t)(res >> 8) & 0xFFu, rh = (uint32_t)(res >> 16) & 0xFFu, rd = (uint32_t)(res >> 24) & 0xFFu;
    uint32_t rc = (uint32_t)(res >> 32) & 0xFFu, rn = (uint32_t)(res >> 40) & 0xFFFFu;
    char t[8];
    t[0] = 'N'; t[1] = 'O'; t[2] = '.'; t[3] = 'M'; t[4] = 'E'; t[5] = 'M'; t[6] = '.'; t[7] = 0;
    fd3_blk *b = get_blk(lvs, 0);
    if (att) {
        if (rg) {                                    /* "SD.ERRx": L M P F wie bisher, V = 9999 voll, N = Suche unvollstaendig */
            put_str(t, "SD.ERR");
            t[6] = letter(rg);
        } else {                                     /* "hdcnnnn": Status HPDG / FD3D / FD3C + Dateinummer */
            t[0] = letter(rh); t[1] = letter(rd); t[2] = letter(rc);
            put_dec(t + 3, rn, 4);
        }
    } else if (b) {
        uint32_t d1, d2;
        int dok;
        diag_d12(b, &d1, &d2, &dok);
        uint32_t nd = dg_views(b, lvs, d1, d2, 0xFFFFFFFFu, t);
        uint32_t ns = sd_views(b, 0xFFFFFFFFu, t);
        uint32_t nc = cr_views(b, 0xFFFFFFFFu, t);
        uint32_t v = b->view, nv = nd + ns + nc + 1u;
        if (v >= nv) v = 0;
        if (v < nd) dg_views(b, lvs, d1, d2, v, t);
        else if (v < nd + ns) sd_views(b, v - nd, t);
        else if (v < nd + ns + nc) cr_views(b, v - nd - ns, t);
        else hpf_view(lvs, t);
        b->view = v + 1 >= nv ? 0 : v + 1;
    } else {
        uint32_t w0, w1;
        if (hpf_getstate(lvs, &w0, &w1) && ((w0 >> 16) & 0xFFu) != 0)
            hpf_view(lvs, t);
    }
    for (int i = 0; i < 8; i++) dst[i] = t[i];
}

#ifdef HP_SHOTCNT
/* Stufe 1.86 (notes/stage_shotcnt.md): Menuezeile "Ver:1.86 123456" = Firmware-Text + Ausloesezaehler statt Diagnose.
 * Zaehler wie FUN_026fd234 (ohne Aufrufer im Original): mgr = FUN_024fbfe0(), Wert = **(mgr+0x40). Gleicher Wert wie
 * Service-Screen "TOTAL COUNT" und EXIF-ShutterCount (FUN_025c5204). Zeiger werden geprueft statt blind gelesen.
 * Die Diagnosedateien (hpf_step) bleiben unveraendert. */
extern uint32_t fw_cam_mgr(void);                           /* 0x024FBFE0 Singleton (lazy init, ueberall benutzt) */

__attribute__((noinline))
static void hpf_shot_text(uint32_t widget, const char *txt)
{
    char buf[32];
    int n = 0;
    if (txt)
        while (n < 12 && txt[n]) { buf[n] = txt[n]; n++; }
#ifdef HP_DEVVER
    /* Entwicklungsnummer: "Ver:2.92" + ".1" aus dem ROM-Versionstext hinter den 4 Ziffern
     * (0x02000168, im Original Leerzeichen; Patches VDnA/VDnB). Nur '.' und Ziffern, hoechstens 4 Zeichen. */
    for (int i = 0; i < 4; i++) {
        char c = *(volatile const char *)(uintptr_t)(0x02000168u + (uint32_t)i);
        if (c != '.' && (c < '0' || c > '9'))
            break;
        buf[n++] = c;
    }
#endif
    buf[n++] = ' ';
    uint32_t m = fw_cam_mgr(), p = 0;
    if (ptr_ok(m, 0x44u))
        p = *(volatile const uint32_t *)(uintptr_t)(m + 0x40u);
    if (ptr_ok(p, 4u)) {
        uint32_t v = *(volatile const uint32_t *)(uintptr_t)p, t = v;
        int d = 1;
        while (t >= 10u && d < 10) { t = udiv32(t, 10u); d++; }
        put_dec(buf + n, v, d);
        n += d;
    } else {
        buf[n++] = '?';
    }
    buf[n] = 0;
    fw_set_text(widget, buf);
}
#endif

__attribute__((noinline))
static void hpf_text(uint32_t widget, const char *txt, uint64_t res)
{
#ifdef HP_SHOTCNT
    (void)res;
    hpf_shot_text(widget, txt);
    return;
#endif
    char buf[32];
    int n = 0;
    if (txt)
        while (n < 12 && txt[n]) { buf[n] = txt[n]; n++; }
    buf[n++] = ' ';
    char st;
    uint32_t lvs = find_lvs(&st);
    buf[n++] = st;
    buf[n] = 0;
    if (st == 'K')
        hpf_menu(lvs, buf + n, res);
    fw_set_text(widget, buf);
}

/* Einsprung HMENS (statt `bl 0x0270b4bc`): r0 = Widget, r1 = Text */
__attribute__((section(".text.hpf_mline")))
void hpf_mline(uint32_t widget, const char *txt)
{
#if defined(HP_SHOTCNT) && defined(HP_NOFILES)
    /* Stufe 1.98 (notes/stage_boot.md): Zeile nur Version + Ausloesezaehler, keine Diagnosedateien (hpf_step entfaellt,
     * der Linker verwirft den Dateiteil). */
    hpf_shot_text(widget, txt);
    return;
#endif
    uint64_t res = hpf_step();
    hpf_text(widget, txt, res);
}

__asm__(".section .text.hpf_entry,\"ax\",%progbits\n"
        ".global hpf_entry\n"
        "hpf_entry:\n"
        "    b hpf_mline\n"
        ".text\n");
