/*
 * mod_boot.c — Stufe 1.98 (notes/stage_boot.md): Blob MODB @0x02AF4000, Probe "Boot fertig" ohne INI.
 *
 * Hook HBOOT 0x0230A480 (Steuer-Task FUN_0230a324 vor der Ereignisschleife, einmal je Einschalten, notes/feas_boot_ready.md
 * K2): `bl 0x0270c3cc` -> `bl MODB`. Die Huelle sichert r0-r3/r12/lr, ruft mb_hook und springt mit den Original-
 * Argumenten nach 0x0270c3cc (set_flg). mb_hook macht NUR: Einmal-Pruefung im Anker, Task-Objekt fuellen,
 * tk_cre_tsk + tk_sta_tsk ueber die Firmware-Wrapper (Muster fd3 1.54). Kein Datei-IO, kein Warten, kein Malloc.
 *
 * Eigene Task (Prio MB_PRIO, Stack MB_STACK, Einsprung ueber 0x0270c1dc -> obj->vt[2]):
 *   1. alle 200 ms pruefen, hoechstens 20 s: App-Singleton/Dateisystem-Objekt fertig, Laufwerk D: hat einen Treiber
 *      (fs+0x14[idx] != 0 = gemountet, feas_boot_ready 2). Sonst aufgeben (keine Datei, nur Anker-Status).
 *   2. 500 ms Nachlauf (Mount-Schwanz/DCIM-Scan), D: schreibbar?
 *   3. mkdir D:\MODLOG zweimal (Rueckgabe + Treiberfehler fs+0x20 je Versuch: zweiter Versuch zeigt "existiert").
 *   4. erste freie D:\MODLOG\MODLnnnn.TXT (Probe open Modus 1, hoechstens 100) bzw. D:\MODLnnnn.TXT, wenn der Ordner
 *      fehlt; open Modus 0, eine Zeile, close. Vorhandene Dateien werden nie zum Schreiben geoeffnet.
 *   5. parken (tk_dly_tsk 60 s in einer Schleife), nie beenden, nie wieder IO.
 * Nur Laufwerk D: (SD2). SD1 (C:) wird nie angefasst.
 *
 * Anker MB_ANCHOR (28 B tote .data, wie 1.96): +0 "MODB", +4 Task-Objekt {vt, tid, prio, stksz}, +0x14 otm des Hooks,
 * +0x18 Status (Byte 0 Hook, Byte 1 Task-Phase, Byte 2 Ergebnis).
 */
#include <stdint.h>

#define MB_ANCHOR    0x40409518u
#define MB_MAGIC     0x42444F4Du    /* "MODB" */
#define MB_PRIO      0x18
#define MB_STACK     0x1000
#define MB_POLL_MS   200
#define MB_WAIT_MS   20000u
#define MB_SETTLE_MS 500
#define MB_PARK_MS   60000
#define MB_MAXSCAN   100u
#define MB_MAXNUM    9999u
#define MB_MAXTSK    130            /* TMaxTskId (Sysconf 0x02A57190 = 0x82), wie fd3 */
#define MB_RESERVE   16u            /* nach dem Anlegen muessen >= 16 Task-IDs frei bleiben (wie fd3 1.54) */
#define E_NOEXS      0xFFD60000u

#define DRAM_LO      0x40000000u
#define DRAM_HI      0xC0000000u
#define FS_VT        0x02A62054u
#define APP_GRD      0x4040AA4Cu
#define APP_OBJ      0x4047C778u
#define APP_VT       0x02A6456Cu
#define VER_ASC      0x02000164u

extern int      fw_get_otm(uint32_t *systim);
extern int      fw_dly(int ms);
extern int      fw_cre_tsk(void *obj, int prio, int stksz);
extern int      fw_sta_tsk(void *obj);
extern int      fw_ref_tsk(int tid, void *pk);
extern int      fw_drv_idx(uint32_t fs, const char *path);
extern int      fw_fs_ready(uint32_t fs, const char *drv);
extern int      fw_fs_wrok(uint32_t fs, const char *drv);
extern int      fw_fs_mkdir(uint32_t fs, const char *path);
extern int      fw_fs_open(uint32_t fs, const char *path, uint32_t mode, uint32_t *h);
extern int      fw_fs_write(uint32_t fs, uint32_t h, const void *buf, uint32_t n);
extern int      fw_fs_close(uint32_t fs, uint32_t h);

#define RD32(a)    (*(volatile const uint32_t *)(uintptr_t)(a))
#define WR32(a, v) (*(volatile uint32_t *)(uintptr_t)(a) = (uint32_t)(v))
#define RD8(a)     (*(volatile const uint8_t *)(uintptr_t)(a))

void mb_hook_c(void);
void mb_task(void *obj);
void mb_nop(void);
extern const uint32_t mb_vtab[3];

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

static void st_set(uint32_t byte, uint32_t v)
{
    uint32_t s = RD32(MB_ANCHOR + 0x18u);
    s = (s & ~(0xFFu << (8u * byte))) | (v & 0xFFu) << (8u * byte);
    WR32(MB_ANCHOR + 0x18u, s);
}

/* Freie Task-IDs wie fd3 (review_fd3_fixround N2): nur E_NOEXS zaehlt als frei; < 3 belegte = unplausibel -> 0 */
__attribute__((noinline))
static uint32_t free_tids(void)
{
    uint32_t pk[24], used = 0;
    for (int id = 1; id <= MB_MAXTSK; id++)
        if ((uint32_t)fw_ref_tsk(id, pk) != E_NOEXS) used++;
    if (used < 3u || used > (uint32_t)MB_MAXTSK) return 0;
    return (uint32_t)MB_MAXTSK - used;
}

/* ---------------------------------------------------------------------------------------------------------------------
 * Hook (Steuer-Task, vor der ersten UI). Hook-Status Byte 0: 'R' zu wenig freie Task-IDs, 'C' cre_tsk, 'S' sta_tsk,
 * 'T' ok; Byte 3 = freie Task-IDs vor dem Anlegen (max. 255).
 */
__attribute__((noinline))
void mb_hook_c(void)
{
    uint32_t now = 0;
    int ok = otm_ms(&now);
    /* Einmal je Kernel-Lauf: Magic da und Hook-Zeit nicht in der Zukunft -> schon gelaufen. Nach einem Neustart ohne
     * .data-Neuinitialisierung ist die alte Hook-Zeit groesser als otm jetzt -> neu anlegen. */
    if (RD32(MB_ANCHOR) == MB_MAGIC && (!ok || RD32(MB_ANCHOR + 0x14u) <= now))
        return;
    WR32(MB_ANCHOR + 0x04u, (uint32_t)(uintptr_t)mb_vtab);
    WR32(MB_ANCHOR + 0x08u, 0);
    WR32(MB_ANCHOR + 0x0Cu, 0);
    WR32(MB_ANCHOR + 0x10u, 0);
    WR32(MB_ANCHOR + 0x14u, ok ? now : 0u);
    WR32(MB_ANCHOR + 0x18u, 0);
    WR32(MB_ANCHOR, MB_MAGIC);                      /* vor dem Anlegen: hoechstens ein Versuch je Einschalten */
    uint32_t fr = free_tids();
    st_set(3, fr > 255u ? 255u : fr);
    if (fr < 1u + MB_RESERVE) {                     /* Reserve fuer spaeter angelegte Firmware-Tasks (USB, HDMI, ...) */
        st_set(0, 'R');
        return;
    }
    void *obj = (void *)(uintptr_t)(MB_ANCHOR + 4u);
    if (fw_cre_tsk(obj, MB_PRIO, MB_STACK) <= 0 || (int32_t)RD32(MB_ANCHOR + 0x08u) <= 0) {
        st_set(0, 'C');
        return;
    }
    if (fw_sta_tsk(obj) != 1) {
        st_set(0, 'S');
        return;
    }
    st_set(0, 'T');
}

/* ---------------------------------------------------------------------------------------------------------------------
 * Task
 */
static const uint32_t P10[10] = { 1000000000u, 100000000u, 10000000u, 1000000u, 100000u, 10000u, 1000u, 100u, 10u, 1u };

static char *put_udec(char *o, uint32_t v, uint32_t w)       /* w = feste Stellen (0 = ohne fuehrende Nullen) */
{
    int started = 0;
    for (uint32_t i = 0; i < 10; i++) {
        uint32_t d = 0;
        while (v >= P10[i]) { v -= P10[i]; d++; }
        if (d || started || i == 9 || (w && 10u - i <= w)) {
            *o++ = (char)('0' + d);
            started = 1;
        }
    }
    return o;
}

static char *put_sdec(char *o, int32_t v)
{
    if (v < 0) { *o++ = '-'; return put_udec(o, 0u - (uint32_t)v, 0); }
    return put_udec(o, (uint32_t)v, 0);
}

static char *put_hex(char *o, uint32_t v)
{
    for (int i = 7; i >= 0; i--) {
        uint32_t n = (v >> (4 * i)) & 0xFu;
        *o++ = (char)(n < 10 ? '0' + n : 'A' + n - 10);
    }
    return o;
}

static char *put_str(char *o, const char *s)
{
    while (*s) *o++ = *s++;
    return o;
}

typedef struct {
    uint32_t t_task, t_fs, t_mnt, t_io, polls;
    uint32_t grd0, appvt0, fs0, arr0, drv0;      /* Rohwerte beim ersten Poll */
    int32_t  idx;
    int      ready, wrok, mk1, mk2;
    uint32_t e1, e2, fnum, ew;
    char     res;
    char     dir;                                /* 'O' Ordner, 'R' Wurzel */
    char     wr;                                 /* 'O' ok, 'A' open, 'B' write, 'C' close, 'S' Suche, 'V' voll */
} mb_res;

/* Dateisystem-Objekt, wenn App-Singleton fertig; sonst 0 */
static uint32_t get_fs(void)
{
    if (!(RD32(APP_GRD) & 1u) || RD32(APP_OBJ) != APP_VT)
        return 0;
    uint32_t fs = RD32(APP_OBJ + 0x10u);
    if (!ptr_ok(fs, 0x24u) || RD32(fs) != FS_VT || !ptr_ok(RD32(fs + 8u), 0x18u) || !ptr_ok(RD32(fs + 0x14u), 0x10u))
        return 0;
    return fs;
}

/* Treiber von D: (0 = nicht gemountet). Liest die Tabelle selbst statt 0x026EFF30 (Index pruefen). */
static uint32_t drv_d(uint32_t fs, int32_t *idx)
{
    int32_t i = fw_drv_idx(fs, "D:");
    *idx = i;
    if (i < 0 || i > 3)
        return 0;
    uint32_t arr = RD32(fs + 0x14u);
    if (!ptr_ok(arr, 0x10u))
        return 0;
    return RD32(arr + 4u * (uint32_t)i);
}

static void mk_name(char *o, int sub, uint32_t num)
{
    o = put_str(o, sub ? "D:\\MODLOG\\MODL" : "D:\\MODL");
    o = put_udec(o, num, 4);
    o = put_str(o, ".TXT");
    *o = 0;
}

static uint32_t mk_line(char *o0, const mb_res *r)
{
    char *o = o0;
    o = put_udec(o, r->t_io, 8);
    o = put_str(o, " MOD ");
    for (uint32_t i = 0; i < 4; i++) *o++ = (char)RD8(VER_ASC + i);
    o = put_str(o, " BOOT hook "); o = put_udec(o, RD32(MB_ANCHOR + 0x14u), 0);
    o = put_str(o, " task ");      o = put_udec(o, r->t_task, 0);
    o = put_str(o, " fs ");        o = put_udec(o, r->t_fs, 0);
    o = put_str(o, " mnt ");       o = put_udec(o, r->t_mnt, 0);
    o = put_str(o, " polls ");     o = put_udec(o, r->polls, 0);
    o = put_str(o, " rdy ");       o = put_sdec(o, r->ready);
    o = put_str(o, " wr ");        o = put_sdec(o, r->wrok);
    o = put_str(o, " mk ");        o = put_sdec(o, r->mk1); *o++ = '/'; o = put_udec(o, r->e1, 0);
    *o++ = ' ';                    o = put_sdec(o, r->mk2); *o++ = '/'; o = put_udec(o, r->e2, 0);
    o = put_str(o, " dir ");       *o++ = r->dir;
    o = put_str(o, " nr ");        o = put_udec(o, r->fnum, 0);
    o = put_str(o, " st ");        o = put_hex(o, RD32(MB_ANCHOR + 0x18u));
    o = put_str(o, " frei ");      o = put_udec(o, RD32(MB_ANCHOR + 0x18u) >> 24, 0);
    o = put_str(o, "\r\nP0 grd ");  o = put_hex(o, r->grd0);
    o = put_str(o, " app ");       o = put_hex(o, r->appvt0);
    o = put_str(o, " fs ");        o = put_hex(o, r->fs0);
    o = put_str(o, " arr ");       o = put_hex(o, r->arr0);
    o = put_str(o, " drv ");       o = put_hex(o, r->drv0);
    o = put_str(o, " idx ");       o = put_sdec(o, r->idx);
    o = put_str(o, "\r\n");
    return (uint32_t)(o - o0);
}

/* Datei schreiben: Status 'O' / 'A' / 'B' / 'C' / 'S' / 'V' */
__attribute__((noinline))
static char write_log(uint32_t fs, mb_res *r, char *path, char *line)
{
    int sub = r->dir == 'O';
    for (uint32_t num = 1, k = 0; k < MB_MAXSCAN; num++, k++) {
        if (num > MB_MAXNUM)
            return 'V';
        mk_name(path, sub, num);
        uint32_t h = 0;
        if (fw_fs_open(fs, path, 1, &h) != 0) {     /* vorhanden: nie ueberschreiben */
            if (h) fw_fs_close(fs, h);
            continue;
        }
        if (h) fw_fs_close(fs, h);
        r->fnum = num;
        h = 0;
        otm_ms(&r->t_io);
        if (fw_fs_open(fs, path, 0, &h) == 0 || !h) {
            r->ew = RD8(fs + 0x20u);
            return 'A';
        }
        uint32_t n = mk_line(line, r);
        char st = fw_fs_write(fs, h, line, n) != 0 ? 'O' : 'B';
        if (fw_fs_close(fs, h) == 0 && st == 'O')
            st = 'C';
        r->ew = RD8(fs + 0x20u);
        return st;
    }
    return 'S';
}

/* Task-Phase (Status Byte 1): 'W' warten, 'G' aufgegeben (kein D:), 'P' nicht bereit/schreibgeschuetzt, 'L' Log
 * versucht (Ergebnis Byte 2). Danach parkt die Task in jedem Fall. */
__attribute__((noinline))
void mb_task(void *obj)
{
    (void)obj;
    mb_res r;
    char path[40], line[320];
    for (uint32_t i = 0; i < sizeof(r); i++) ((volatile char *)&r)[i] = 0;
    r.dir = '-'; r.wr = '-'; r.res = '-'; r.idx = -9;
    st_set(1, 'W');
    otm_ms(&r.t_task);
    uint32_t fs = 0, now = r.t_task;
    for (;;) {
        if (r.polls == 0) {
            r.grd0 = RD32(APP_GRD);
            r.appvt0 = RD32(APP_OBJ);
            r.fs0 = RD32(APP_OBJ + 0x10u);
        }
        fs = get_fs();
        if (fs) {
            if (!r.t_fs) { otm_ms(&r.t_fs); if (!r.t_fs) r.t_fs = 1; }
            int32_t idx;
            uint32_t d = drv_d(fs, &idx);
            if (r.polls == 0) { r.arr0 = RD32(fs + 0x14u); r.drv0 = d; }
            r.idx = idx;
            if (d) { otm_ms(&r.t_mnt); break; }
        }
        r.polls++;
        if (!otm_ms(&now) || now - r.t_task >= MB_WAIT_MS) {
            st_set(1, 'G');
            goto park;
        }
        fw_dly(MB_POLL_MS);
    }
    fw_dly(MB_SETTLE_MS);
    {                                               /* Treiber steht ab Mount-Beginn: nach dem Nachlauf noch da? */
        int32_t idx;
        if (!get_fs() || !drv_d(fs, &idx)) {
            st_set(1, 'P');
            goto park;
        }
    }
    r.ready = fw_fs_ready(fs, "D:");
    r.wrok = fw_fs_wrok(fs, "D:");
    if (!r.ready || !r.wrok) {
        st_set(1, 'P');
        goto park;
    }
    r.mk1 = fw_fs_mkdir(fs, "D:\\MODLOG");
    r.e1 = RD8(fs + 0x20u);
    r.mk2 = fw_fs_mkdir(fs, "D:\\MODLOG");
    r.e2 = RD8(fs + 0x20u);
    r.dir = (r.mk1 != 0 || r.mk2 != 0 || r.e2 == 8u) ? 'O' : 'R';
    st_set(1, 'L');
    r.wr = write_log(fs, &r, path, line);
    st_set(2, (uint32_t)(uint8_t)r.wr);
park:
    for (;;)
        fw_dly(MB_PARK_MS);
}

/* vt[2] = Task-Einsprung (0x0270c1dc ruft obj->vt[2](obj)); vt[0]/vt[1] nie gerufen (Task wird nie geloescht) */
__attribute__((section(".rodata.mb_vtab")))
const uint32_t mb_vtab[3] = { (uint32_t)(uintptr_t)mb_nop, (uint32_t)(uintptr_t)mb_nop, (uint32_t)(uintptr_t)mb_task };

__asm__(".section .text.mb_entry,\"ax\",%progbits\n"
        ".arm\n"
        ".global mb_entry\n"
        "mb_entry:\n"
        "    push  {r0, r1, r2, r3, r12, lr}\n"
        "    bl    mb_hook_c\n"
        "    pop   {r0, r1, r2, r3, r12, lr}\n"
        "    b     fw_set_flg\n"
        ".global mb_nop\n"
        "mb_nop:\n"
        "    bx    lr\n"
        ".text\n");
