/*
 * mod_golden.c - Stufen 2.89 "golden" / 2.90 "golden2" (notes/plan_golden.md, stage_golden.md): Goldene/Blaue Stunde als Kasten
 * 2c-schmal in der LV-Symbolzeile (x 338..459, y 3..46) auf OSD-Ebene 1. Blob @0x02B5A000 (Slot 0x3000).
 *
 * Dieser Blob zeichnet nur in Puffer, die ihm mod_eyesw.c (-DEYS_GOLDEN, LYESG) unter dem Ebenen-Mutex uebergibt; die
 * Ebene selbst (an/aus, Puffer, Tausch) verwaltet allein LYESG. Aufrufe nur aus der Steuer-Task (LV-Tick).
 *
 * Sprungtabelle am Blob-Anfang:
 *   +0x00 b gold_key(thiz, now)  -> 0 = nichts zeigen, sonst Schluessel (aendert sich, wenn neu gezeichnet werden muss)
 *   +0x04 b gold_render(buf)     -> Kasten in den 720x480x32-Puffer zeichnen (nur nach gold_key != 0)
 *   +0x08 "GLD1", +0x0C Layout 1
 *
 * Sichtbar nur, wenn: C5 Seite 5 "GOLDEN HOUR" an (Setting 0x151 Bit 7 gesetzt), Foto-LV (screen+0xEF == 0), GPS an
 * (FUN_026f2248(cam) == 1, Setting 0x2A3), Fix (Item 0x61 in {2,3}, wie FUN_026fc610), gueltige GPS-UTC und laut
 * golden_core in Gold/Blau oder hoechstens 60 min davor. GPS wird hoechstens 1x/s gelesen (ein Schnappschuss wie die
 * Firmware: Ctor 0x026e9ad8, Kopie 0x026ea244, Feld 0x026ea43c, Dtor 0x026ea428), Paketzaehler svc+0x2C vorher/nachher.
 * Ab 2.90 (GOLD2): steht svc+0x2C laenger als GPS_STALE_MS, gilt der Fix als veraltet (aus, Grund GW_STALE).
 *
 * Zustand GLD_BASE (NOINIT-Luecke, zwischen EYS1 0x40408100..0x4040821F und RVZC 0x40408400): nur mit Magic +
 * Boot-Fingerabdruck gueltig. Kein .data/.bss, keine Division (gc_udiv), kein VFP, keine Datei-IO, keine Schreibzugriffe
 * ausserhalb GLD_BASE und des uebergebenen Puffers.
 */
#include <stdint.h>
#include "mod_cfg2.h"
#include "golden_core.c"

extern uint32_t fw_c5bits(void);                         /* C5G 'bits': Byte Setting 0x151 Bank 0 */
extern uint32_t fw_cam(void);                            /* FUN_026f1708 Kamera-Singleton */
extern uint32_t fw_gps_on(uint32_t cam);                 /* FUN_026f2248: Setting 0x2A3 */
extern void     fw_gps_ctor(void *buf);                  /* FUN_026e9ad8 (0xA4 B, Stack 0xA8 wie FUN_026fc5cc) */
extern void     fw_gps_copy(uint32_t svc, void *buf);    /* FUN_026ea244 */
extern uint32_t fw_gps_item(void *buf, uint32_t item);   /* FUN_026ea43c */
extern void     fw_gps_dtor(void *buf);                  /* FUN_026ea428 */

#define RD32(a)    (*(volatile const uint32_t *)(uintptr_t)(a))
#define RD8(a)     (*(volatile const uint8_t *)(uintptr_t)(a))
#define WR32(a, v) (*(volatile uint32_t *)(uintptr_t)(a) = (v))
#define INC(a)     WR32((a), RD32(a) + 1u)

#define GLD_BASE   0x40408300u
#define GLD_SIZE   0x80u
#define GLD_MAGIC  0x31444C47u   /* "GLD1" */
#define G_MAGIC    0x00u
#define G_FP       0x04u
#define G_EVALT    0x08u         /* otm der letzten Auswertung */
#define G_KEY      0x0Cu         /* Ergebnis der letzten Auswertung (0 = aus) */
#define G_LAT      0x10u         /* Dezimalgrad * 1e6 */
#define G_LON      0x14u
#define G_T        0x18u         /* GPS-UTC, s seit 2000-01-01 */
#define G_WHY      0x1Cu         /* letzter Grund fuer "aus" (GW_*) */
#define G_EVALS    0x20u
#define G_RETRY    0x24u         /* Schnappschuss wiederholt (Zaehler hat sich bewegt) */
#define G_RENDER   0x28u
#define G_FIX      0x2Cu         /* Item 0x61 zuletzt */
#define G_CNT      0x30u         /* svc+0x2C zuletzt */
#define G_CNTT     0x34u         /* otm, als sich svc+0x2C zuletzt bewegt hat */
#define G_END      0x38u

#define GW_SW      1u            /* C5-Schalter aus */
#define GW_MOVIE   2u            /* nicht Foto-LV */
#define GW_CAM     3u            /* Kamera/GPS-Dienst nicht erreichbar */
#define GW_GPSOFF  4u            /* GPS aus (Setting 0x2A3) */
#define GW_NOFIX   5u            /* kein Fix */
#define GW_TIME    6u            /* GPS-UTC ungueltig */
#define GW_PHASE   7u            /* ausserhalb Gold/Blau und mehr als 60 min davor */
#define GW_STALE   8u            /* Paketzaehler svc+0x2C steht seit > GPS_STALE_MS (Fix eingefroren) */

#define SW_GOLD    0x80u         /* Setting 0x151 Bit 7: gesetzt = AN (Vorgabe 0 = AUS) */
#define SCR_MOVIE  0xEFu         /* LV-Screen: 0 = Foto-LV (FUN_02314f44 Layout 0) */
#define GX0 338
#define GY0 3
#define GW  122
#define GH  44
#define EVAL_MS    1000u
#define GPS_STALE_MS 10000u      /* normal 4 Seiten 0x5E je s (K-3MC je NMEA-Epoche); 10 s ohne Seite = veraltet */

static int ptr_ok(uint32_t p, uint32_t span)
{
    return (p & 3u) == 0 && p >= 0x40000000u && p < 0xC0000000u && span <= 0xC0000000u - p;
}

static uint32_t boot_fp(void)
{
    return RD32(MOD2_ANCHOR) == MOD2_MAGIC ? RD32(MOD2_ANCHOR + 0x14u) : 0u;
}

static void st_init(void)
{
    if (RD32(GLD_BASE + G_MAGIC) == GLD_MAGIC && RD32(GLD_BASE + G_FP) == boot_fp())
        return;
    for (uint32_t i = 0; i < GLD_SIZE; i += 4)
        WR32(GLD_BASE + i, 0);
    WR32(GLD_BASE + G_FP, boot_fp());
    WR32(GLD_BASE + G_MAGIC, GLD_MAGIC);
}

static uint32_t off(uint32_t why)
{
    WR32(GLD_BASE + G_WHY, why);
    WR32(GLD_BASE + G_KEY, 0);
    return 0;
}

/* ein konsistenter Schnappschuss (Zaehler svc+0x2C vorher == nachher, sonst einmal wiederholen) */
/* fresh_ok: vorige Auswertung hoechstens GPS_STALE_MS her -> eine Zaehlerbewegung seitdem heisst "Daten frisch".
 * Sonst (erste Auswertung, LV lange aus) ist das Alter unbekannt: Zaehler nur merken, Kasten erst nach der naechsten
 * Bewegung (~1 s spaeter) */
static uint32_t gps_read(uint32_t cam, uint32_t now, int fresh_ok)
{
    uint32_t buf[0xA8 / 4], svc = RD32(cam + 0x44u), c0, fix = 0, ok = 0;
    if (!ptr_ok(svc, 0x30u))
        return off(GW_CAM);
    for (int k = 0; k < 2 && !ok; k++) {
        c0 = RD32(svc + 0x2Cu);
        fw_gps_ctor(buf);
        fw_gps_copy(svc, buf);
        fix = fw_gps_item(buf, 0x61u) & 0xFFu;
        if (fix == 2u || fix == 3u) {
            WR32(GLD_BASE + G_LAT, (uint32_t)gc_deg6_from_gps(fw_gps_item(buf, 1u), fw_gps_item(buf, 0u) != 0u));
            WR32(GLD_BASE + G_LON, (uint32_t)gc_deg6_from_gps(fw_gps_item(buf, 4u), fw_gps_item(buf, 3u) != 0u));
            WR32(GLD_BASE + G_T, gc_utc_from_gps(fw_gps_item(buf, 0xBu), fw_gps_item(buf, 0xCu)));
        }
        fw_gps_dtor(buf);
        ok = RD32(svc + 0x2Cu) == c0;
        if (!ok)
            INC(GLD_BASE + G_RETRY);
    }
    WR32(GLD_BASE + G_FIX, fix);
    c0 = RD32(svc + 0x2Cu);
    if (c0 != RD32(GLD_BASE + G_CNT)) {                  /* neue Seiten seit der letzten Auswertung */
        WR32(GLD_BASE + G_CNT, c0);
        if (fresh_ok)
            WR32(GLD_BASE + G_CNTT, now);
    }
    if (fix != 2u && fix != 3u)
        return off(GW_NOFIX);
    if (now - RD32(GLD_BASE + G_CNTT) > GPS_STALE_MS)
        return off(GW_STALE);                            /* Fix-Byte steht noch, aber es kommen keine Daten mehr */
    return 1;
}

__attribute__((used, noinline))
uint32_t gold_key(uint32_t thiz, uint32_t now)
{
    uint32_t cam, t, prev;
    int32_t lat, lon;
    int fresh_ok;
    char txt[24];
    if (!(fw_c5bits() & SW_GOLD))
        return 0;                                        /* billigster Weg, ohne Zustand anzufassen */
    st_init();
    if (!ptr_ok(thiz, 0x100u) || RD8(thiz + SCR_MOVIE) != 0u)
        return off(GW_MOVIE);
    if (RD32(GLD_BASE + G_EVALS) && now - RD32(GLD_BASE + G_EVALT) < EVAL_MS)
        return RD32(GLD_BASE + G_KEY);
    prev = RD32(GLD_BASE + G_EVALT);
    fresh_ok = RD32(GLD_BASE + G_EVALS) != 0u && now - prev <= GPS_STALE_MS;
    WR32(GLD_BASE + G_EVALT, now);
    INC(GLD_BASE + G_EVALS);
    cam = fw_cam();
    if (!ptr_ok(cam, 0x48u))
        return off(GW_CAM);
    if (fw_gps_on(cam) != 1u)
        return off(GW_GPSOFF);
    if (!gps_read(cam, now, fresh_ok))
        return 0;
    t = RD32(GLD_BASE + G_T);
    if (t == GC_NONE)
        return off(GW_TIME);
    lat = (int32_t)RD32(GLD_BASE + G_LAT);
    lon = (int32_t)RD32(GLD_BASE + G_LON);
    if (!gc_text(txt, sizeof txt, lat, lon, t))
        return off(GW_PHASE);
    WR32(GLD_BASE + G_WHY, 0);
    /* neu zeichnen je Minute (Text und Leiste aendern sich hoechstens minuetlich); nie 0 */
    WR32(GLD_BASE + G_KEY, gc_udiv(t, 60u) | 0x80000000u);
    return RD32(GLD_BASE + G_KEY);
}

__attribute__((used, noinline))
void gold_render(uint32_t buf)
{
    gc_canvas c;
    if (RD32(GLD_BASE + G_MAGIC) != GLD_MAGIC || !RD32(GLD_BASE + G_KEY) || (buf & 7u) || buf < 0x40000000u)
        return;
    c.buf = (uint32_t *)(uintptr_t)buf;
    c.stride = 720;
    c.x0 = GX0;
    c.y0 = GY0;
    c.w = GW;
    c.h = GH;
    gc_draw(&c, (int32_t)RD32(GLD_BASE + G_LAT), (int32_t)RD32(GLD_BASE + G_LON), RD32(GLD_BASE + G_T));
    INC(GLD_BASE + G_RENDER);
}

__asm__(".section .text.gold_entry,\"ax\",%progbits\n"
        ".arm\n"
        ".global gold_entry\n"
        "gold_entry:\n"
        "    b     gold_key\n"                  /* +0x00 */
        "    b     gold_render\n"               /* +0x04 */
        "    .word 0x31444C47\n"                /* +0x08 "GLD1" */
        "    .word 1\n"                         /* +0x0C Layout */
        ".text\n");
