/*
 * mod_lens.c — Blob MLENS (Stufe 2.04 Objektivprofile; notes/stage_lens.md) @0x02AF5800.
 *
 * Sprungtabelle:
 *   +0  u32 mlens_next(u32 k, u32 idx, u32 right)  C5-Zeile OBJEKTIV: naechste Position im Kreis
 *                                                  [gueltige Profile 1..9, Brennweiten-Index 0..37] -> (k << 8) | idx
 *   +4  u32 mlens_label(u32 k, u32 idx, char *out) 1 = "OBJ: <NAME>" (<= 22 Zeichen + 0) in out, 0 = kein Profil aktiv
 *   +8  int mlens_exif(prov, tag)    Hook 0x027E9458 (Eintritt Exif-Verteiler, `b` statt `push {r4,r5,r6,lr}`):
 *                                    Original ueber das Trampolin, danach bei Aufnahme + Profil + Objektiv ohne Daten:
 *                                    0x920a FocalLength = mm/1, 0xa405 FocalLengthIn35mm = mm*1.5, 0xa434 LensModel
 *                                    (sonst Leerstring). Rueckgabe des Originals, fuer 0xa434 immer 1.
 *   +C  void mlens_push(list, tag)   statt `bl push_back` nach 0xa40c in den Tag-Listen von JPEG A, DNG, PEF: haengt
 *                                    zusaetzlich ein ASCII-Tag 0xa434 (Puffer 0x21) an (Allokator/Ctor der Firmware).
 *   +10 int mlens_mn(prov, tag)      statt `bl 0x025C6464` (MakerNote 0x1d FocalLength): danach mm*100 bei Profil, damit
 *                                    Neuspeichern in der Wiedergabe die Brennweite kennt.
 * "Aufnahme" = Container *(prov+4) ist der der StoreImage-Task (*(ctr-0x420) == vtable 0x02A6B89C) und Quelle nicht 2/3
 * (notes/feas_lensprofiles.md 7.1). Werte aus der Einstellungskopie des Shots (shot+0x1160, Ausloesezeitpunkt, 7.2).
 * k = Setting 0x2AC (0 = kein Profil), idx = Setting 0x94. Profil aktiv nur, wenn gueltig und seine Brennweite auf idx
 * faellt (mod_lens.h). Nur GUI/Task-Kontext (mod_cfg_str), kein Datei-IO, kein Malloc, kein .data/.bss.
 */
#include "mod_lens.h"

#define FOC_N  38u

extern const uint16_t fw_focal_mm[];                         /* 0x02A56196 */
extern int      fw_exif_orig(uint32_t prov, uint32_t tag);   /* Trampolin: push {r4,r5,r6,lr}; b 0x027E945C */
extern int      fw_mn_focal(uint32_t prov, uint32_t tag);    /* 0x025C6464 MakerNote 0x1d */
extern void     fw_push_back(uint32_t list, uint32_t tag);   /* 0x026AD7B0 */
extern uint32_t fw_tag_alloc(uint32_t size);                 /* 0x026C657C Pool 2, blockiert nie, 0 = Fehler */
extern void     fw_tag_ascii(uint32_t obj, uint32_t id, uint32_t typ, uint32_t n, uint32_t init); /* 0x027626D4 */
extern void     fw_tag_delete(uint32_t obj);                 /* 0x027626F4 deleting dtor (vtable 0x02A5F5B8 +4) */
extern void     fw_tag_word(uint32_t tag, uint32_t i, uint32_t v);         /* 0x026C612C */
extern void     fw_tag_half(uint32_t tag, uint32_t i, uint32_t v);         /* 0x026C6114 */
extern void     fw_tag_copy(uint32_t tag, const void *src, uint32_t n);    /* 0x026C6140 */
extern uint32_t fw_ctr_info(uint32_t ctr);                   /* 0x0281D26C Bildinfo des Containers */
extern uint32_t fw_info_src(uint32_t info);                  /* 0x0281D84C Quelle (Byte +0x137) */
extern uint32_t fw_ctr_shot(uint32_t ctr);                   /* 0x0282D8A8 Shot des Containers */
extern uint32_t fw_snap_get(uint32_t snap, uint32_t id);     /* 0x026EF450 Byte snap+0xec+id */

#define SI_VT      0x02A6B89Cu                               /* vtable StoreImage, Container = SI+0x420 */
#define SNAP_OFF   0x1160u
#define LENS_TYPE  0x61u                                     /* shot+0x61 & 0xF = Objektivtyp (Item 1) */
#define FOCAL_ID   0x94u
#define TAG_FL     0x920Au
#define TAG_FL35   0xA405u
#define TAG_MODEL  0xA434u
#define MODEL_N    0x21u
#define DRAM_LO    0x40000000u
#define DRAM_HI    0xC0000000u
#define RD32(a)    (*(volatile const uint32_t *)(uintptr_t)(a))
#define RD16(a)    (*(volatile const uint16_t *)(uintptr_t)(a))
#define RD8(a)     (*(volatile const uint8_t *)(uintptr_t)(a))

int mlens_exif(uint32_t prov, uint32_t tag);
void mlens_push(uint32_t list, uint32_t tag);
int mlens_mn(uint32_t prov, uint32_t tag);

uint32_t mlens_next(uint32_t k, uint32_t idx, uint32_t right);
uint32_t mlens_label(uint32_t k, uint32_t idx, char *out);

/* aktives Profil (k) oder 0 */
static uint32_t cur(uint32_t k, uint32_t idx, ml_prof *p)
{
    if (k < 1u || k > ML_MAX || idx >= FOC_N || !ml_get(k, p))
        return 0;
    return ml_nearest(fw_focal_mm, FOC_N, p->mm) == idx ? k : 0;
}

/* naechstes gueltiges Profil ab k in Richtung (k exklusiv), 0 = keins */
static uint32_t step(uint32_t k, uint32_t right, ml_prof *p)
{
    for (;;) {
        k = right ? k + 1u : k - 1u;
        if (k < 1u || k > ML_MAX)
            return 0;
        if (ml_get(k, p))
            return k;
    }
}

__attribute__((noinline))
uint32_t mlens_next(uint32_t k, uint32_t idx, uint32_t right)
{
    ml_prof p;
    uint32_t c = cur(k, idx, &p), nk = 0, ni;
    right = right != 0;
    if (c) {
        nk = step(c, right, &p);
        ni = nk ? ml_nearest(fw_focal_mm, FOC_N, p.mm) : (right ? 0u : FOC_N - 1u);
    } else if (idx >= FOC_N) {
        ni = 0;
    } else if (right ? idx + 1u < FOC_N : idx > 0u) {
        ni = right ? idx + 1u : idx - 1u;
    } else {
        nk = step(right ? 0u : ML_MAX + 1u, right, &p);
        ni = nk ? ml_nearest(fw_focal_mm, FOC_N, p.mm) : (right ? 0u : FOC_N - 1u);
    }
    return nk << 8 | ni;
}

/* Anzeige: Grossbuchstaben, Ziffern, Leerzeichen, ':', '.', '-'; '/' -> '-', sonst ' ' (Glyphen wie Firmware-Info) */
static char glyph(char c)
{
    if (c >= 'a' && c <= 'z') return (char)(c - 32);
    if ((c >= 'A' && c <= 'Z') || (c >= '0' && c <= '9') || c == ' ' || c == ':' || c == '.' || c == '-') return c;
    if (c == '/') return '-';
    return ' ';
}

__attribute__((noinline))
uint32_t mlens_label(uint32_t k, uint32_t idx, char *out)
{
    ml_prof p;
    if (!out || !cur(k, idx, &p))
        return 0;
    char *o = out;
#ifdef MOD_EN
    *o++ = 'L'; *o++ = 'E'; *o++ = 'N'; *o++ = 'S'; *o++ = ' ';   /* 2.46: "LENS <NAME>", Praefix bleibt 5 Zeichen (LV-Zeile ueberspringt 5) */
#else
    *o++ = 'O'; *o++ = 'B'; *o++ = 'J'; *o++ = ':'; *o++ = ' ';
#endif
    for (uint32_t j = 0; j < 17u && p.name[j]; j++)
        *o++ = glyph(p.name[j]);
    *o = 0;
    return 1;
}

/* ---------------------------------------------------------------------------------------------------------------------
 * EXIF (Writer-Task)
 */
static int ptr_ok(uint32_t p, uint32_t span)
{
    return (p & 3u) == 0 && p >= DRAM_LO && p < DRAM_HI && span <= DRAM_HI - p;
}

/* Profil fuer dieses Bild: Aufnahme, Objektiv ohne Brennweitendaten, gueltiges Profil passend zur SR-Brennweite */
__attribute__((noinline))
static int shot_prof(uint32_t prov, ml_prof *p)
{
    if (!ptr_ok(prov, 8u))
        return 0;
    uint32_t ctr = RD32(prov + 4u);
    if (!ptr_ok(ctr, 0x10u) || ctr < DRAM_LO + 0x420u || RD32(ctr - 0x420u) != SI_VT)
        return 0;
    uint32_t info = fw_ctr_info(ctr);
    if (!ptr_ok(info, 0x138u))
        return 0;
    uint32_t src = fw_info_src(info);
    if (src == 2u || src == 3u)
        return 0;
    uint32_t shot = fw_ctr_shot(ctr);
    if (!ptr_ok(shot, SNAP_OFF + 0x39Cu))
        return 0;
    if ((RD8(shot + LENS_TYPE) & 0xFu) > 2u)
        return 0;
    uint32_t snap = shot + SNAP_OFF;
    return cur(fw_snap_get(snap, ML_ID), fw_snap_get(snap, FOCAL_ID), p) != 0;
}

__attribute__((noinline))
int mlens_exif(uint32_t prov, uint32_t tag)
{
    int r = fw_exif_orig(prov, tag);
    if (!ptr_ok(tag, 0x18u))
        return r;
    uint32_t id = RD16(tag + 4u);
    if (id != TAG_FL && id != TAG_FL35 && id != TAG_MODEL)
        return r;
    ml_prof p;
    int on = shot_prof(prov, &p);
    if (id == TAG_MODEL) {
        char buf[MODEL_N + 3u];
        for (uint32_t i = 0; i < sizeof(buf); i++) buf[i] = 0;
        if (on)
            for (uint32_t i = 0; i < ML_NAMELEN - 1u && p.name[i]; i++)    /* EXIF ASCII: nur 0x20..0x7E (review_lens N2) */
                buf[i] = (p.name[i] >= 0x20 && p.name[i] <= 0x7E) ? p.name[i] : '_';
        if (RD32(tag + 0x10u) != 0)                       /* ohne eigenen Puffer wuerde 0x026C6140 nach +0xc kopieren */
            fw_tag_copy(tag, buf, MODEL_N);
        return 1;
    }
    if (!on)
        return r;
    if (id == TAG_FL) {
        fw_tag_word(tag, 0, p.mm);
        fw_tag_word(tag, 1, 1);
    } else {
        fw_tag_half(tag, 0, (p.mm * 3u) >> 1);
    }
    return r;
}

__attribute__((noinline))
void mlens_push(uint32_t list, uint32_t tag)
{
    fw_push_back(list, tag);
    uint32_t obj = fw_tag_alloc(0x18u);
    if (!obj)
        return;
    fw_tag_ascii(obj, TAG_MODEL, 2u, MODEL_N, 0);
    if (RD32(obj + 0x10u) == 0) {                         /* Puffer nicht bekommen -> nicht einfuegen */
        fw_tag_delete(obj);
        return;
    }
    fw_push_back(list, obj);
}

__attribute__((noinline))
int mlens_mn(uint32_t prov, uint32_t tag)
{
    int r = fw_mn_focal(prov, tag);
    ml_prof p;
    if (ptr_ok(tag, 0x18u) && shot_prof(prov, &p))
        fw_tag_word(tag, 0, p.mm * 100u);
    return r;
}

__asm__(".section .text.mlens_entry,\"ax\",%progbits\n"
        ".arm\n"
        ".global mlens_entry\n"
        "mlens_entry:\n"
        "    b     mlens_next\n"
        "    b     mlens_label\n"
        "    b     mlens_exif\n"
        "    b     mlens_push\n"
        "    b     mlens_mn\n"
        ".global fw_exif_orig\n"
        "fw_exif_orig:\n"
        "    push  {r4, r5, r6, lr}\n"
        "    b     fw_exif_cont\n"
        ".text\n");
