/*
 * mod_boot2.c — Stufe 2.00 "A" (notes/stage_cfg.md): Blob MBOOT2 @0x02AF4000, Boot-Task laedt MODCFG.INI von D:.
 *
 * Nachfolger von mod_boot.c (1.98, am Body ok). Hook HBOOT 0x0230A480 unveraendert (`bl 0x0270c3cc` -> `bl MBOOT2`).
 * Huelle und Hook-Teil wie 1.98 (Einmal-Pruefung, Task-ID-Reserve, tk_cre_tsk + tk_sta_tsk), aber Anker-Layout 2
 * (mod_cfg2.h): +0 "MOD2", +4 Task-Objekt, +0x14 otm des Hooks, +0x18 Blockzeiger (Hook setzt 0, MODC2 fuellt ihn).
 * Kein Statuswort mehr im Anker (Platz fuer den Blockzeiger).
 *
 * Task (Prio MB_PRIO, Stack MB_STACK, Einsprung ueber 0x0270c1dc -> obj->vt[2]):
 *   1. alle 200 ms pruefen, hoechstens 20 s: App-Singleton/Dateisystem-Objekt fertig, D: hat einen Treiber.
 *      Sonst parken (kein IO).
 *   2. 500 ms Nachlauf, Treiber noch da, D: steckt (0x026F0CEC). Sonst parken.
 *   3. Boot-Zeile bauen und MODC2 +0 mod_boot_load(fs, zeile) rufen: INI lesen, ggf. Log schreiben (mod_cfgd.c).
 *   4. parken (tk_dly_tsk 60 s in einer Schleife), nie beenden, nie wieder IO.
 * Nur Laufwerk D: (SD2). SD1 (C:) wird nie angefasst. Kein Schreiben in dieser Datei (macht MODC2 nur bei LOG=1).
 */
#include <stdint.h>
#include "mod_cfg2.h"

#define MB_ANCHOR    MOD2_ANCHOR
#define MB_MAGIC     0x32444F4Du    /* "MOD2" == MOD2_MAGIC */
#define MB_PRIO      0x18
#define MB_STACK     0x1000
#define MB_POLL_MS   200
#define MB_WAIT_MS   20000u
#define MB_SETTLE_MS 500
#define MB_PARK_MS   60000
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

_Static_assert(MB_MAGIC == MOD2_MAGIC, "Magic");
_Static_assert(MOD2_BLKPTR == 0x18u, "Anker");

extern int      fw_get_otm(uint32_t *systim);
extern int      fw_dly(int ms);
extern int      fw_cre_tsk(void *obj, int prio, int stksz);
extern int      fw_sta_tsk(void *obj);
extern int      fw_ref_tsk(int tid, void *pk);
extern int      fw_drv_idx(uint32_t fs, const char *path);
extern int      fw_fs_ready(uint32_t fs, const char *drv);
extern char     mod_boot_load(uint32_t fs, const char *bootline);   /* MODC2 +0 (0x02AF2400) */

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

/* Freie Task-IDs wie fd3: nur E_NOEXS zaehlt als frei; < 3 belegte = unplausibel -> 0 */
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
 * Hook (Steuer-Task, vor der ersten UI): wie 1.98, ohne Statuswort.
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
    WR32(MB_ANCHOR + MOD2_BLKPTR, 0);               /* Blockzeiger: noch keiner */
    WR32(MB_ANCHOR, MB_MAGIC);                      /* vor dem Anlegen: hoechstens ein Versuch je Einschalten */
    if (free_tids() < 1u + MB_RESERVE)              /* Reserve fuer spaeter angelegte Firmware-Tasks (USB, HDMI, ...) */
        return;
    void *obj = (void *)(uintptr_t)(MB_ANCHOR + 4u);
    if (fw_cre_tsk(obj, MB_PRIO, MB_STACK) <= 0 || (int32_t)RD32(MB_ANCHOR + 0x08u) <= 0)
        return;
    fw_sta_tsk(obj);
}

/* ---------------------------------------------------------------------------------------------------------------------
 * Task
 */
static const uint32_t P10[10] = { 1000000000u, 100000000u, 10000000u, 1000000u, 100000u, 10000u, 1000u, 100u, 10u, 1u };

static char *put_udec(char *o, uint32_t v)
{
    int started = 0;
    for (uint32_t i = 0; i < 10; i++) {
        uint32_t d = 0;
        while (v >= P10[i]) { v -= P10[i]; d++; }
        if (d || started || i == 9) {
            *o++ = (char)('0' + d);
            started = 1;
        }
    }
    return o;
}

static char *put_str(char *o, const char *s)
{
    while (*s) *o++ = *s++;
    return o;
}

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

/* Treiber von D: (0 = nicht gemountet) */
static uint32_t drv_d(uint32_t fs)
{
    int32_t i = fw_drv_idx(fs, "D:");
    if (i < 0 || i > 3)
        return 0;
    uint32_t arr = RD32(fs + 0x14u);
    if (!ptr_ok(arr, 0x10u))
        return 0;
    return RD32(arr + 4u * (uint32_t)i);
}

/* "MOD 2.00 BOOT hook <ms> task <ms> mnt <ms> polls <n> frei <n>" (max. ~90 Zeichen, Puffer 112) */
static void mk_line(char *o, uint32_t t_task, uint32_t t_mnt, uint32_t polls, uint32_t fr)
{
    o = put_str(o, "MOD ");
    for (uint32_t i = 0; i < 4; i++) *o++ = (char)RD8(VER_ASC + i);
    o = put_str(o, " BOOT hook "); o = put_udec(o, RD32(MB_ANCHOR + 0x14u));
    o = put_str(o, " task ");      o = put_udec(o, t_task);
    o = put_str(o, " mnt ");       o = put_udec(o, t_mnt);
    o = put_str(o, " polls ");     o = put_udec(o, polls);
    o = put_str(o, " frei ");      o = put_udec(o, fr);
    *o = 0;
}

__attribute__((noinline))
void mb_task(void *obj)
{
    (void)obj;
    char line[112];
    uint32_t t_task = 0, t_mnt = 0, polls = 0, now = 0, fs = 0;
    otm_ms(&t_task);
    for (;;) {
        fs = get_fs();
        if (fs && drv_d(fs)) {
            otm_ms(&t_mnt);
            break;
        }
        polls++;
        if (!otm_ms(&now) || now - t_task >= MB_WAIT_MS)
            goto park;                              /* kein D: in 20 s: nichts tun */
        fw_dly(MB_POLL_MS);
    }
    fw_dly(MB_SETTLE_MS);
    if (get_fs() != fs || !drv_d(fs) || !fw_fs_ready(fs, "D:"))     /* Treiber steht ab Mount-Beginn: noch da? */
        goto park;
    mk_line(line, t_task, t_mnt, polls, free_tids());
    mod_boot_load(fs, line);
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
