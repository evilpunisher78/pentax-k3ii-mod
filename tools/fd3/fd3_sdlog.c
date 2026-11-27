/*
 * fd3_sdlog.c — Stufe 1.62 (notes/stage_fd3.md 18): Diagnose der Stufe 1.60 zusaetzlich als Textdatei auf die Karte.
 *
 * fd3_glue.c wird UNVERAENDERT mit denselben Schaltern wie FD3CF (-DFD3_DIAG=1 -DFD3_HIRAM=1 -DFD3_FAST=1 ...)
 * eingebunden: Blocklayout, get_blk, dg_views (alle Ansichten) sind damit bytegenau die von 1.60. Der Linker behaelt
 * nur, was von fd3s_entry erreichbar ist (--gc-sections); der FDS-Code (fd3_pre ...) bleibt das FD3CF im Slot
 * 0x02AAD000 und wird hier NICHT mitgebaut. Einziger Einsprung: Hook HMENS 0x0245F710 (statt HMEN) -> fd3s_mline.
 *
 * Ablauf (GUI-Kontext des Bildschirms [Firmware-Info], FUN_0245f62c; dieselbe Funktion ruft eine Zeile vorher selbst
 * das Datei-API der Firmware auf, FUN_025d671c: FWLS*.BIN suchen/oeffnen/lesen/schliessen):
 *   1. sd_step(): nur wenn lvs/Block gueltig UND seit dem letzten erfolgreichen Schreiben neue FD-Laeufe (pcnt) UND
 *      >= FD3S_GAP_MS seit dem letzten Versuch: LV-Pruefung (LV-Schleifenzaehler steht FD3S_LVWAIT_MS lang), dann
 *      C:\FD3DIAG.TXT (sonst D:) mit fester Laenge FD3S_NL x FD3S_LL Byte schreiben (Modus 0 = O_CREAT|O_RDWR ohne
 *      O_TRUNC -> feste Laenge, damit kein Rest einer laengeren alten Datei bleibt).
 *   2. Menuezeile wie 1.60 (`Ver:1.62 K` + 7 Zeichen). Ansichten = dg_views + SD-Ansicht(en) am Zyklusende; hat
 *      dieser Aufruf geschrieben, zeigt die Zeile die SD-Ansicht (Zaehler bleibt stehen).
 *
 * Zustand (nur dieser GUI-Pfad schreibt): Block +0x3f0..+0x3ff (fres0, in 1.60 frei und 0).
 */
#include "fd3_glue.c"

#ifndef FD3S_CROP
#define FD3S_CROP 0           /* 1 = 1.64 (notes/stage_fd3.md 19): zusaetzlich C:\FD3CROP.BIN (Ausschnitt-Dump) */
#endif
#if FD3S_CROP && !FD3_CROP
#error "FD3S_CROP setzt FD3_CROP voraus (Blocklayout/Dump-Block wie FD3CG)"
#endif

#ifndef FD3S_GAP_MS
#define FD3S_GAP_MS 2000u     /* hoechstens ein Schreibversuch je 2 s (Redraw-Schutz) */
#endif
#ifndef FD3S_LVWAIT_MS
#define FD3S_LVWAIT_MS 300    /* LV-Pruefung: Zaehler muss so lange stehen */
#endif
#define FD3S_LL 40u           /* Zeilenlaenge inkl. CR LF */
#define FD3S_NV 48u           /* Ansichtszeilen (max. 45 Ansichten in 1.60) */
#if FD3S_CROP
#define FD3S_NR 17u           /* 1.64: + R430/R440 (Dump-Zeiger, Status FD3CROP.BIN) */
#else
#define FD3S_NR 15u           /* Rohzeilen (16 B hex je Zeile) */
#endif
#define FD3S_NL (2u + FD3S_NV + FD3S_NR + 1u)
#define FS_VT    0x02A62054u  /* vtable Dateisystem-Objekt (Ctor 0x026efe24) */
#define APP_GRD  0x4040AA4Cu  /* Guard des App-Singletons (FUN_02513e08) */
#define APP_OBJ  0x4047C778u  /* App-Singleton; +0x10 = Dateisystem-Objekt (0x02513f24, Getter 0x027dbb94) */
#define APP_VT   0x02A6456Cu
#define VER_ASC  0x02000164u  /* "1.62" (4 ASCII) */

/* Firmware (fd3s.ld) */
extern int fw_fs_ready(uint32_t fs, const char *drv);      /* 0x026F0CEC: Laufwerk bereit (drv+0x24) -> 1 */
extern int fw_fs_wrok(uint32_t fs, const char *drv);       /* 0x026F0D10: nicht schreibgeschuetzt (drv+0x28 == 0) -> 1 */
extern int fw_fs_open(uint32_t fs, const char *path, uint32_t mode, uint32_t *h);   /* 0x026EFF48 (vt+0x14) -> !=0 ok */
extern int fw_fs_write(uint32_t fs, uint32_t h, const void *buf, uint32_t n);       /* 0x026F012C (vt+0x20) -> !=0 ok */
extern int fw_fs_close(uint32_t fs, uint32_t h);           /* 0x026F000C (vt+0x18), h == 0 -> 0 */
extern int fw_sd_dly(int ms);                               /* 0x0270BF34 tk_dly_tsk -> 1 ok */

/* Zustand im Block (GUI) */
#define S_MS(b)  ((b)->fres0[0])                /* otm des letzten Versuchs */
#define S_PC(b)  ((b)->fres0[1])                /* pcnt beim letzten erfolgreichen Schreiben */
#define S_W2(b)  ((b)->fres0[2])                /* Versuche (16) | Status<<16 | Treiberfehler<<24 */
#define S_W3(b)  ((b)->fres0[3])                /* Laufwerk ('C'/'D') | erfolgreiche Schreibvorgaenge<<16 */

static void put_dec(char *p, uint32_t v, int n)     /* n Stellen (1..10), saettigend */
{
    if (n < 10) {                                   /* 10^10 > 2^32: zehnstellig passt jedes uint32_t */
        uint32_t lim = 1;
        for (int i = 0; i < n; i++) lim *= 10u;
        if (v >= lim) v = lim - 1;
    }
    for (int i = n - 1; i >= 0; i--) {
        uint32_t q = udiv32(v, 10u);
        p[i] = (char)('0' + (v - q * 10u));
        v = q;
    }
}

static void put_str(char *p, const char *s)
{
    while (*s) *p++ = *s++;
}

/* lvs nach demselben Schema wie fd3_mline; 0 = nicht gefunden */
static uint32_t find_lvs(char *st)
{
    uint32_t lvs = 0;
    char c = 'K';
    if (!(RD32(MGR_GUARD) & 1u)) c = 'W';
    else if ((lvs = RD32(MGR_LVS)) == 0 || !ptr_ok(lvs, 0xE000)) c = 'X';
    else if (RD32(lvs) != LVS_VT) c = 'J';
    *st = c;
    return c == 'K' ? lvs : 0;
}

static void diag_d12(fd3_blk *b, uint32_t *d1, uint32_t *d2, int *ok)
{
    uint32_t a = (uint32_t)(uintptr_t)b;
    uint32_t x1 = RD32(a + 0x14), x2 = RD32(a + 0x18), x3 = RD32(a + 0x1c);
    *ok = RD32(a + 0x10) == (x1 ^ x2 ^ x3 ^ FD3_DIAG_MAGIC);
    if (!*ok) { x1 = 'N' << 16; x2 = 0; }
    *d1 = x1; *d2 = x2;
}

/* Zeile i der Datei (genau FD3S_LL Byte, Leerzeichen-aufgefuellt, CR LF) */
static void sd_line(fd3_blk *b, uint32_t lvs, uint32_t i, uint32_t n_att, uint32_t now, char *L)
{
    uint32_t d1, d2;
    int dok;
    for (uint32_t k = 0; k < FD3S_LL - 2; k++) L[k] = ' ';
    L[FD3S_LL - 2] = '\r'; L[FD3S_LL - 1] = '\n';
    diag_d12(b, &d1, &d2, &dok);
    uint32_t nv = dg_views(b, lvs, d1, d2, 0xFFFFFFFFu, L);    /* nur zaehlen (k nie erreicht) */
    if (i == 0) {                                   /* "FD3DIAG 1.62 N:0001 T:0000123456" */
        put_str(L, "FD3DIAG ");
        for (uint32_t k = 0; k < 4; k++) L[8 + k] = (char)RD8(VER_ASC + k);
        put_str(L + 12, " N:");
        put_dec(L + 15, n_att, 4);
        put_str(L + 19, " T:");
        put_dec(L + 22, now, 10);
    } else if (i == 1) {                            /* "VIEWS:14 PCNT:0000000123 DG:OK" */
        put_str(L, "VIEWS:");
        put_dec(L + 6, nv, 2);
        put_str(L + 8, " PCNT:");
        put_dec(L + 14, b->pcnt, 10);
        put_str(L + 24, dok ? " DG:OK" : " DG:BAD");
    } else if (i < 2u + FD3S_NV) {                  /* "V01 27/05A9" bzw. "V46 -------" */
        uint32_t k = i - 2u;
        L[0] = 'V';
        put_dec(L + 1, k + 1u, 2);
        if (k < nv) {
            char t[8];
            dg_views(b, lvs, d1, d2, k, t);
            for (uint32_t j = 0; j < 7; j++) L[4 + j] = t[j];
        } else {
            put_str(L + 4, "-------");
        }
    } else if (i < 2u + FD3S_NV + FD3S_NR) {        /* "R370 00112233..." Block roh, 16 B je Zeile */
        uint32_t r = i - 2u - FD3S_NV;
        uint32_t off = r < 3u ? 0x10u + r * 16u : 0x370u + (r - 3u) * 16u;   /* 0x010..0x03f, 0x370..0x42f */
        uint32_t a = (uint32_t)(uintptr_t)b + off;
        L[0] = 'R';
        L[1] = hexc(off >> 8); L[2] = hexc(off >> 4); L[3] = hexc(off);
        for (uint32_t j = 0; j < 16; j++) {
            uint32_t v = RD8(a + j);
            L[5 + 2 * j] = hexc(v >> 4);
            L[6 + 2 * j] = hexc(v);
        }
    } else {
        put_str(L, "END");
    }
}

/* Schreibversuch; Rueckgabe Statusbuchstabe ('O' = ok) */
static char sd_write(fd3_blk *b, uint32_t lvs, uint32_t n_att, uint32_t now, uint32_t *drv, uint32_t *err)
{
    char L[FD3S_LL];
    uint32_t c0 = RD32(LVCNT);
    fw_sd_dly(FD3S_LVWAIT_MS);
    if (RD32(LVCNT) != c0)
        return 'L';                                  /* LV laeuft: nicht schreiben */
    if (!(RD32(APP_GRD) & 1u) || RD32(APP_OBJ) != APP_VT)
        return 'F';
    uint32_t fs = RD32(APP_OBJ + 0x10u);
    if (!ptr_ok(fs, 0x24) || RD32(fs) != FS_VT)
        return 'F';
    const char *path = 0;
    char st = 'M';
    if (fw_fs_ready(fs, "C:")) {
        if (fw_fs_wrok(fs, "C:")) path = "C:\\FD3DIAG.TXT";
        else st = 'P';
    }
    if (!path && fw_fs_ready(fs, "D:")) {
        if (fw_fs_wrok(fs, "D:")) path = "D:\\FD3DIAG.TXT";
        else st = 'P';
    }
    if (!path)
        return st;
    *drv = (uint8_t)path[0];
    uint32_t h = 0;
    if (!fw_fs_open(fs, path, 0, &h)) {
        *err = RD8(fs + 0x20);
        fw_fs_close(fs, h);                          /* h == 0 -> sofort 0 (0x026f000c), wie die Firmware-Muster */
        return 'A';
    }
    st = 'O';
    for (uint32_t i = 0; i < FD3S_NL; i++) {
        sd_line(b, lvs, i, n_att, now, L);
        if (!fw_fs_write(fs, h, L, FD3S_LL)) { st = 'B'; break; }
    }
    if (!fw_fs_close(fs, h) && st == 'O')
        st = 'C';
    *err = RD8(fs + 0x20);
    return st;
}

/* Rueckgabe 1 = in diesem Aufruf versucht (Zeile zeigt dann die SD-Ansicht) */
__attribute__((noinline))
static int sd_step(void)
{
    char c;
    uint32_t lvs = find_lvs(&c);
    if (!lvs) return 0;
    fd3_blk *b = get_blk(lvs, 0);
    if (!b) return 0;
    uint32_t now = 0;
    if (!otm_ms(&now)) return 0;
    uint32_t w2 = S_W2(b), n = w2 & 0xFFFFu;
    if (n && S_PC(b) == b->pcnt && ((w2 >> 16) & 0xFFu) == 'O'
#if FD3S_CROP
        && (((b->cr_w2 >> 16) & 0xFFu) == 'O' || ((b->cr_w2 >> 16) & 0xFFu) == 'N')
#endif
        )
        return 0;                                    /* nichts Neues seit dem letzten erfolgreichen Schreiben */
    if (n && now - S_MS(b) < FD3S_GAP_MS)
        return 0;
    if (n < 0xFFFFu) n++;
    uint32_t pc = b->pcnt;
    S_MS(b) = now;
    S_W2(b) = n | (uint32_t)'S' << 16;               /* 'S' = Versuch laeuft (sichtbar, falls er nie zurueckkehrt) */
    uint32_t drv = 0, err = 0;
    char st = sd_write(b, lvs, n, now, &drv, &err);
    if (st == 'O') {
        S_PC(b) = pc;
        uint32_t ok = S_W3(b) >> 16;
        if (ok < 0xFFFFu) ok++;
        S_W3(b) = drv | ok << 16;
    } else if (drv) {
        S_W3(b) = drv | (S_W3(b) & 0xFFFF0000u);
    }
    S_W2(b) = n | (uint32_t)(uint8_t)st << 16 | (err & 0xFFu) << 24;
#if FD3S_CROP
    return (int)(1u | (drv & 0xFFu) << 8 | (uint32_t)(uint8_t)st << 16);
#else
    return 1;
#endif
}

#if FD3S_CROP
/* ---- 1.64: zweite Datei C:\FD3CROP.BIN (bzw. D:) = Dump-Block roh (K_SIZE Byte, feste Laenge), NACH dem Schliessen
 * von FD3DIAG.TXT, eigener Status in Block +0x440/+0x444 (Fehler hier aendern Status/Datei der Diagnose nicht).
 * Eigene Funktion, direkt von fd3s_mline gerufen (Rahmen der Datei-API-Aufrufe flacher als sd_step). */
#ifndef K_MODEL_ADDR
#define K_MODEL_ADDR 0x02AB4000u  /* FD3M (Builder prueft gegen apply_patch) */
#endif
#ifndef K_MODEL_LEN
#define K_MODEL_LEN 148572u
#endif
typedef char k_model_ok[(K_MODEL_LEN % 4u) == 0 ? 1 : -1];
#define K_CHUNK 256u          /* < 1 Sektor: jede Uebertragung geht ueber den Sektorpuffer der FAT-Bibliothek */
typedef char k_chunk_ok[(K_SIZE % K_CHUNK) == 0 ? 1 : -1];

static char crop_write(fd3_blk *b, uint32_t lvs, uint32_t drv, uint32_t n, uint32_t *err)
{
    uint32_t k = k_get(b, 0);
    if (!k)
        return 'N';
    if (!(RD32(APP_GRD) & 1u) || RD32(APP_OBJ) != APP_VT)
        return 'F';
    uint32_t fs = RD32(APP_OBJ + 0x10u);
    if (!ptr_ok(fs, 0x24) || RD32(fs) != FS_VT)
        return 'F';
    /* GUI-Kopf [0x40, 0x68): Version, Versuch, Zeit, pcnt, Summe (alle Worte der Datei == 0 mod 2^32), lvs, LV-Zaehler,
     * Modellsumme/-adresse/-laenge */
    WR32(k + 0x40, RD32(VER_ASC)); WR32(k + 0x44, n); WR32(k + 0x48, S_MS(b)); WR32(k + 0x4c, b->pcnt);
    WR32(k + 0x50, 0); WR32(k + 0x54, lvs); WR32(k + 0x58, RD32(LVCNT));
    /* Modell-Lesepruefung: Wortsumme des Modells im Flash-Cave, so wie die Kamera es liest (PC vergleicht mit FD3M) */
    uint32_t ms = 0;
    for (uint32_t a = K_MODEL_ADDR; a < K_MODEL_ADDR + K_MODEL_LEN; a += 4)
        ms += RD32(a);
    WR32(k + 0x5c, ms); WR32(k + 0x60, K_MODEL_ADDR); WR32(k + 0x64, K_MODEL_LEN);
    uint32_t sum = 0;
    for (uint32_t i = 0; i < K_SIZE; i += 4)
        sum += RD32(k + i);
    WR32(k + 0x50, 0u - sum);
    uint32_t h = 0;
    if (!fw_fs_open(fs, drv == 'D' ? "D:\\FD3CROP.BIN" : "C:\\FD3CROP.BIN", 0, &h)) {
        *err = RD8(fs + 0x20);
        fw_fs_close(fs, h);                          /* h == 0 -> sofort 0 (wie FD3DIAG.TXT) */
        return 'A';
    }
    char st = 'O';
    for (uint32_t off = 0; off < K_SIZE; off += K_CHUNK)
        if (!fw_fs_write(fs, h, (const void *)(uintptr_t)(k + off), K_CHUNK)) { st = 'B'; break; }
    if (!fw_fs_close(fs, h) && st == 'O')
        st = 'C';
    *err = RD8(fs + 0x20);
    return st;
}

/* w = Rueckgabe von sd_step (Bit0 versucht, Laufwerk<<8, Status FD3DIAG<<16) */
__attribute__((noinline))
static void crop_step(uint32_t w)
{
    char c;
    uint32_t lvs = find_lvs(&c);
    if (!lvs) return;
    fd3_blk *b = get_blk(lvs, 0);
    if (!b) return;
    uint32_t n = S_W2(b) & 0xFFFFu, drv = (w >> 8) & 0xFFu, ds = (w >> 16) & 0xFFu, err = 0;
    char cs = 'X';                                   /* Karte nicht erreicht (FD3DIAG: L/M/P/F) */
    if (ds == 'O' || ds == 'A' || ds == 'B' || ds == 'C') {
        b->cr_w2 = n | (uint32_t)'S' << 16;          /* 'S' = Versuch laeuft */
        cs = crop_write(b, lvs, drv, n, &err);
    }
    if (cs == 'O') {
        uint32_t ok = b->cr_w3 >> 16;
        if (ok < 0xFFFFu) ok++;
        b->cr_w3 = drv | ok << 16;
    } else if (cs != 'X' && cs != 'N' && cs != 'F') {
        b->cr_w3 = drv | (b->cr_w3 & 0xFFFF0000u);
    }
    b->cr_w2 = n | (uint32_t)(uint8_t)cs << 16 | (err & 0xFFu) << 24;
}

/* Crop-Ansicht k (0: Status, 1: Treiberfehler bei A/B/C) */
static uint32_t cr_views(fd3_blk *b, uint32_t k, char *t)
{
    uint32_t w2 = b->cr_w2, n = w2 & 0xFFFFu, st = (w2 >> 16) & 0xFFu, er = w2 >> 24;
    uint32_t nv = (st == 'A' || st == 'B' || st == 'C') ? 2u : 1u;
    if (k == 0) {
        if (!n) { put_str(t, "CR.NULL"); }          /* noch kein Versuch (nur Zeichen aus ALLOWED_CHARS) */
        else if (st == 'O') {                         /* "CR.OKnn" (C:) / "CR2OKnn" (D:) */
            put_str(t, "CR.OK");
            if ((b->cr_w3 & 0xFFu) == 'D') t[2] = '2';
            put_dec(t + 5, n - udiv32(n, 100u) * 100u, 2);
        } else {                                      /* "CR.ERRx" */
            put_str(t, "CR.ERR");
            t[6] = (st >= 'A' && st <= 'Z') ? (char)st : 'N';
        }
    } else if (k == 1 && nv == 2) {                   /* "CRERRhh" */
        put_str(t, "CRERR");
        t[5] = hexc(er >> 4); t[6] = hexc(er);
    }
    return nv;
}

/* Sofortansicht nach einem Versuch: "Sd/Ccnn" (d = Status FD3DIAG, c = Status FD3CROP, nn = Versuch mod 100) */
static void both_view(fd3_blk *b, char *t)
{
    uint32_t w2 = S_W2(b), n = w2 & 0xFFFFu;
    t[0] = 'S'; t[1] = letter(w2 >> 16); t[2] = '/'; t[3] = 'C'; t[4] = letter(b->cr_w2 >> 16);
    put_dec(t + 5, n - udiv32(n, 100u) * 100u, 2);
}
#endif

/* SD-Ansicht k (0: Status, 1: Treiberfehler bei A/B/C) */
static uint32_t sd_views(fd3_blk *b, uint32_t k, char *t)
{
    uint32_t w2 = S_W2(b), n = w2 & 0xFFFFu, st = (w2 >> 16) & 0xFFu, er = w2 >> 24;
    uint32_t nv = (st == 'A' || st == 'B' || st == 'C') ? 2u : 1u;
    if (k == 0) {
#if FD3S_CROP
        if (!n) { put_str(t, "SD.NULL"); }          /* 1.64: nur Zeichen aus ALLOWED_CHARS ('-' nicht belegt) */
#else
        if (!n) { put_str(t, "SD.----"); }
#endif
        else if (st == 'O') {                         /* "SD.OKnn" (C:) / "SD2OKnn" (D:), nn = Versuch N mod 100 */
            put_str(t, "SD.OK");
            if ((S_W3(b) & 0xFFu) == 'D') t[2] = '2';
            put_dec(t + 5, n - udiv32(n, 100u) * 100u, 2);
        } else {                                      /* "SD.ERRx" */
            put_str(t, "SD.ERR");
            t[6] = (st >= 'A' && st <= 'Z') ? (char)st : 'N';
        }
    } else if (k == 1 && nv == 2) {                   /* "SDERRhh" letzter Treiberfehler (fs+0x20) */
        put_str(t, "SDERR");
        t[5] = hexc(er >> 4); t[6] = hexc(er);
    }
    return nv;
}

static void fd3s_menu(uint32_t lvs, char *dst, int wrote)
{
    char t[8];
    t[0] = 'N'; t[1] = 'O'; t[2] = '.'; t[3] = 'M'; t[4] = 'E'; t[5] = 'M'; t[6] = '.'; t[7] = 0;
    fd3_blk *b = get_blk(lvs, 0);
    if (b) {
        uint32_t d1, d2;
        int dok;
        diag_d12(b, &d1, &d2, &dok);
        uint32_t nd = dg_views(b, lvs, d1, d2, 0xFFFFFFFFu, t);
        uint32_t ns = sd_views(b, 0xFFFFFFFFu, t);
#if FD3S_CROP
        uint32_t nc = cr_views(b, 0xFFFFFFFFu, t);
        if (wrote) {
            both_view(b, t);
        } else {
            uint32_t v = b->view, nv = nd + ns + nc;
            if (v >= nv) v = 0;
            if (v < nd) dg_views(b, lvs, d1, d2, v, t);
            else if (v < nd + ns) sd_views(b, v - nd, t);
            else cr_views(b, v - nd - ns, t);
            b->view = v + 1 >= nv ? 0 : v + 1;
        }
#else
        if (wrote) {
            sd_views(b, 0, t);
        } else {
            uint32_t v = b->view, nv = nd + ns;
            if (v >= nv) v = 0;
            if (v < nd) dg_views(b, lvs, d1, d2, v, t);
            else sd_views(b, v - nd, t);
            b->view = v + 1 >= nv ? 0 : v + 1;
        }
#endif
    }
    for (int i = 0; i < 8; i++) dst[i] = t[i];
}

__attribute__((noinline))
static void fd3s_text(uint32_t widget, const char *txt, int wrote)
{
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
        fd3s_menu(lvs, buf + n, wrote);
    fw_set_text(widget, buf);
}

/* Einsprung HMENS (statt `bl 0x0270b4bc`): r0 = Widget, r1 = Text. Erst die Karte (kleiner Rahmen, gleiche Tiefe wie
 * FUN_025d671c), dann die Zeile. */
__attribute__((section(".text.fd3s_mline")))
void fd3s_mline(uint32_t widget, const char *txt)
{
    int w = sd_step();
#if FD3S_CROP
    if (w)
        crop_step((uint32_t)w);
#endif
    fd3s_text(widget, txt, w);
}

__asm__(".section .text.fd3s_entry,\"ax\",%progbits\n"
        ".global fd3s_entry\n"
        "fd3s_entry:\n"
        "    b fd3s_mline\n"
        ".text\n");
