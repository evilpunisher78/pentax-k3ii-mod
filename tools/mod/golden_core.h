/*
 * golden_core.h - Goldene/Blaue Stunde: Sonnenrechnung + Zeichnen der LV-Leiste 2c-schmal (notes/plan_golden.md).
 * Reiner Kern ohne Firmware-Aufrufe, nur Ganzzahl (kein VFP, keine Division per Bibliothek), host-testbar
 * (tools/golden/test_core.py). Einbau: mod_golden.c (Stufen 2.89/2.90).
 */
#ifndef GOLDEN_CORE_H
#define GOLDEN_CORE_H
#include <stdint.h>

/* Phasen nach Sonnenhoehe h: Nacht < -6 <= Blau < -4 <= Gold <= +6 < Tag */
enum { GC_NIGHT = 0, GC_BLUE = 1, GC_GOLD = 2, GC_DAY = 3 };
#define GC_NONE 0xFFFFFFFFu
#define GC_LEAD 3600u      /* Vorlauf: Anzeige ab 60 min vor Gold (abends) bzw. Blau (morgens) */

/* GPS (feas_golden_gps.md 1): Betrag = Grad*1e6 + Minuten*1e4, neg = S bzw. W -> Dezimalgrad * 1e6 */
int32_t  gc_deg6_from_gps(uint32_t mag, int neg);
/* GPS-UTC: Item 0xB = HHMMSSmmm, Item 0xC = DDMMYYYY (dezimal) -> s seit 2000-01-01 00:00 UTC, GC_NONE wenn ungueltig */
uint32_t gc_utc_from_gps(uint32_t hhmmssmmm, uint32_t ddmmyyyy);

/* sin(Sonnenhoehe) in Q30 fuer Ort (Dezimalgrad*1e6) und Zeit t (s seit 2000-01-01 00:00 UTC) */
int32_t  gc_sinh(int32_t lat6, int32_t lon6, uint32_t t);
int      gc_phase(int32_t sinh_q30);
/* Sekunden bis zum naechsten Phasenwechsel (Suche bis 24 h, auf 1 s genau), GC_NONE wenn keiner; *next = neue Phase */
uint32_t gc_next_change(int32_t lat6, int32_t lon6, uint32_t t, int *next);

/* Leiste 2c-schmal in einen 32-bit-Puffer (Bytes R,G,B,A wie Ebene 1), Kasten x0,y0,w,h (Schirmkoordinaten) */
typedef struct {
    uint32_t *buf;       /* Pixel (0,0) */
    uint32_t stride;     /* Pixel je Zeile */
    int32_t  x0, y0, w, h;
} gc_canvas;
/* 1 = gezeichnet, 0 = ausgeblendet (nichts geschrieben; Aufrufer raeumt den Bereich) */
int      gc_draw(const gc_canvas *c, int32_t lat6, int32_t lon6, uint32_t t);
/* Text (englisch): in der Phase "Gold 43 min" / "Blue 9 min", davor "Gold in 49 min" / "Blue in 12 min";
 * sichtbar nur in Gold/Blau und hoechstens GC_LEAD vor deren Beginn. Rueckgabe Farbe, 0 = ausgeblendet (Text leer) */
uint32_t gc_text(char *out, uint32_t n, int32_t lat6, int32_t lon6, uint32_t t);

uint32_t gc_udiv(uint32_t n, uint32_t d);
#endif
