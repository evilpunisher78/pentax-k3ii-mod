/*
 * mod_rvzc.c — Blob RVZP4 (PLAY-Zoom auf die Fokusstelle mit Satz-Cache, Stufen 2.86/2.87) @0x02B59000, ersetzt RVZP3
 * (mod_rvzp.c, 2.83) im selben Slot mit denselben Einspruengen (+0 HPZE, +4 HPZN, +8 HMNB, +0xC HMNT, +0x10 "RVZP").
 *
 * Fehler 2.83 (Test): Bild oeffnen + Zoom -> Fokusstelle; heraus und wieder hinein -> Mitte. Ursache: EIN Satz, den
 * HMNB/HMNT bei jeder EXIF-Analyse fuellen; die Kamera analysiert auch Nachbardateien (Vorauslesen beim Blaettern,
 * Indexansicht) -> Schluessel != angezeigtes Bild -> P_KEY -> Mitte.
 * 2.86: Cache mit RVZC_NSLOT Saetzen je Datei (mod_rvzc.h, 0x40408400..0x404087FF), Schluessel Karte/Ordner/Datei,
 * Boot-Fingerabdruck im Kopf, LRU (Uhr je HMNB und je PLAY-Treffer, frei vor aeltestem).
 *   HMNB: Satz der Datei suchen; vorhanden -> behalten (keine Tags loeschen, Zustand bleibt), sonst Opfer leeren und
 *     Zustand 1. Satznummer RC_CUR: gleiche Datei -> gleicher Satz, auch bei jedem verschachtelten Beginn (FUN_027bd170
 *     ruft vt+8 je Rekursion, Body 2.81).
 *   HMNT: wie 2.83, schreibt in den Satz RC_CUR, nur wenn dessen Schluessel zum Pfad der Schnittstelle passt; Tags werden
 *     bei erneuter Analyse ueberschrieben, nie geloescht (eine abgebrochene Analyse zerstoert keinen fertigen Satz).
 *   PLAY (HPZE/HPZN): Satz zum angezeigten Bild suchen, in den Kopf 0x40408000 spiegeln (+0x08..+0x3F, Diagnose wie bisher)
 *     und aus dem Spiegel rechnen (Momentaufnahme); kein Satz -> P_KEY, Kopf-Zustand 0 mit Schluessel des Bildes.
 * Rechnung/Quellen/Gates unveraendert wie 2.83 (mod_rvzp.c). Keine Datei-IO, keine Sperren.
 */
#include <stdint.h>
#include "mod_sw.h"
#include "mod_cfg2.h"
#include "mod_rvzp.h"
#include "mod_rvzc.h"

extern uint32_t fw_cam(void);
extern uint32_t fw_set_cur(uint32_t cam, uint32_t id);
extern int32_t fw_vbegin(uint32_t itf);
extern int32_t fw_vtag(uint32_t itf, uint32_t tag, int32_t art, int32_t depth);

#define RD32(a)    (*(volatile const uint32_t *)(uintptr_t)(a))
#define RD16(a)    (*(volatile const uint16_t *)(uintptr_t)(a))
#define RD8(a)     (*(volatile const uint8_t *)(uintptr_t)(a))
#define WR32(a, v) (*(volatile uint32_t *)(uintptr_t)(a) = (v))
#define FW_W       720u
#define FW_H       480u
#define SEARCH_X   200u
#define SEARCH_Y   144u
#define SEARCH_W   320u
#define SEARCH_H   192u

static int ptr_ok(uint32_t p, uint32_t span)
{
    return (p & 3u) == 0 && p >= 0x40000000u && p < 0x80000000u && span <= 0x80000000u - p;
}

static int byte_ok(uint32_t p, uint32_t span)
{
    return p >= 0x40000000u && p < 0x80000000u && span <= 0x80000000u - p;
}

static uint32_t boot_fp(void)
{
    return RD32(MOD2_ANCHOR) == MOD2_MAGIC ? RD32(MOD2_ANCHOR + 0x14u) : 0u;
}

static int switch_on(void)
{
    uint32_t cam = fw_cam();
    return cam && (fw_set_cur(cam, MOD_SW_ID) & MSW_RVZ);
}

static uint32_t u16le(uint32_t p)
{
    return RD8(p) | (uint32_t)RD8(p + 1u) << 8;
}

/* ------------------------------------------------------------------------------------------------- Cache */
static uint32_t slot(uint32_t i)
{
    return RVZC_SLOTS + i * RVZC_SLOT_SIZE;
}

static int cache_ok(uint32_t fp)
{
    return RD32(RVZP_REC + RP_MAGIC) == RVZP_MAGIC && RD32(RVZP_REC + RP_FP) == fp &&
           RD32(RVZC_HDR + RC_MAGIC) == RVZC_MAGIC && RD32(RVZC_HDR + RC_FP) == fp;
}

/* nur aus HMNB (Reader-Task): Muell/anderer Boot -> Kopf und Cache leeren */
static void cache_init(uint32_t fp)
{
    for (uint32_t i = 0; i < RVZP_REC_SIZE; i += 4)
        WR32(RVZP_REC + i, 0);
    for (uint32_t p = RVZC_HDR; p < RVZC_END; p += 4)
        WR32(p, 0);
    WR32(RVZC_HDR + RC_CUR, RC_NONE);
    WR32(RVZC_HDR + RC_FP, fp);
    WR32(RVZC_HDR + RC_MAGIC, RVZC_MAGIC);
    WR32(RVZP_REC + RP_FP, fp);
    WR32(RVZP_REC + RP_MAGIC, RVZP_MAGIC);
}

/* belegter Satz mit diesem Schluessel, sonst RC_NONE */
static uint32_t cache_find(uint32_t card, uint32_t num)
{
    for (uint32_t i = 0; i < RVZC_NSLOT; i++) {
        uint32_t s = slot(i);
        if (RD32(s + RP_STATE) != 0u && RD32(s + RP_CARD) == card && RD32(s + RP_NUM) == num)
            return i;
    }
    return RC_NONE;
}

/* freier Satz, sonst der am laengsten unbenutzte (Alter = Uhr - Stempel, ueberlauffest) */
static uint32_t cache_victim(uint32_t clk)
{
    uint32_t best = 0, age = 0;
    for (uint32_t i = 0; i < RVZC_NSLOT; i++) {
        uint32_t s = slot(i), g;
        if (RD32(s + RP_STATE) == 0u)
            return i;
        g = clk - RD32(s + SL_STAMP);
        if (g > age) {
            age = g;
            best = i;
        }
    }
    return best;
}

/* Schluessel aus der Visitor-Schnittstelle: [[itf+4]+4] = Pfadobjekt, +0x14 s8 Karte, +0x10/+0x12 u16 Ordner/Datei */
static int itf_key(uint32_t itf, uint32_t *card, uint32_t *num)
{
    uint32_t ziel, pfad;
    if (!ptr_ok(itf, 8u) || !ptr_ok(ziel = RD32(itf + 4u), 8u) || !ptr_ok(pfad = RD32(ziel + 4u), 0x18u))
        return 0;
    *card = (uint32_t)(int32_t)(int8_t)RD8(pfad + 0x14u);
    *num = RD16(pfad + 0x10u) | (uint32_t)RD16(pfad + 0x12u) << 16;
    return 1;
}

/* ------------------------------------------------------------------------------------------- Lesen (Reader) */
__attribute__((used, noinline))
int32_t rvzp_begin(uint32_t itf)
{
    int32_t r = fw_vbegin(itf);
    uint32_t h = RVZC_HDR, fp = boot_fp(), card, num, clk, i, s;
    if (!cache_ok(fp))
        cache_init(fp);
    WR32(RVZP_REC + RP_WALKS, RD32(RVZP_REC + RP_WALKS) + 1u);
    if (!itf_key(itf, &card, &num)) {
        WR32(h + RC_CUR, RC_NONE);
        return r;
    }
    clk = RD32(h + RC_CLOCK) + 1u;
    WR32(h + RC_CLOCK, clk);
    /* Der Walker FUN_027bd170 ruft vt+8 auch fuer jedes verschachtelte Element (MakerNote, Interop-IFD, ...) derselben
     * Datei, die Kamera analysiert dieselbe Datei mehrfach (Anzeige, Vorauslesen, RAW+JPEG): vorhandenen Satz behalten. */
    i = cache_find(card, num);
    if (i == RC_NONE) {
        i = cache_victim(clk);
        s = slot(i);
        if (RD32(s + RP_STATE) != 0u)
            WR32(h + RC_EVICT, RD32(h + RC_EVICT) + 1u);
        WR32(h + RC_NEW, RD32(h + RC_NEW) + 1u);
        WR32(s + RP_STATE, 0);
        for (uint32_t o = 0; o < RVZC_SLOT_SIZE; o += 4)
            WR32(s + o, 0);
        WR32(s + RP_CARD, card);
        WR32(s + RP_NUM, num);
        WR32(s + RP_STATE, 1);
    }
    s = slot(i);
    WR32(s + SL_STAMP, clk);
    WR32(s + SL_WALKS, RD32(s + SL_WALKS) + 1u);
    WR32(h + RC_CUR, i);
    return r;
}

static const uint8_t tsize[11] = {0, 1, 1, 2, 4, 8, 1, 1, 2, 4, 8};

/* Datenadresse eines Tags mit mindestens n Bytes, sonst 0 */
static uint32_t tag_data(uint32_t tag, uint32_t n)
{
    uint32_t t = RD16(tag + TAG_TYPE), c = RD32(tag + TAG_COUNT), sz, p;
    if (t == 0u || t > 10u || c > 0x10000u)
        return 0;
    sz = tsize[t] * c;
    if (sz < n)
        return 0;
    p = RD32(tag + TAG_PTR);
    if (p == 0u) {
        if (sz > 4u)
            return 0;
        p = tag + TAG_INLINE;
    }
    return byte_ok(p, n) ? p : 0u;
}

__attribute__((used, noinline))
int32_t rvzp_tag(uint32_t itf, uint32_t tag, int32_t art, int32_t depth)
{
    int32_t r = fw_vtag(itf, tag, art, depth);
    uint32_t a, id, p, i, card, num;
    if (art != (int32_t)ART_MN || !ptr_ok(tag, 0x14u) || !cache_ok(boot_fp()) || (i = RD32(RVZC_HDR + RC_CUR)) >= RVZC_NSLOT)
        return r;
    a = slot(i);
    if (RD32(a + RP_STATE) == 0u || !itf_key(itf, &card, &num) || RD32(a + RP_CARD) != card || RD32(a + RP_NUM) != num)
        return r;
    id = RD16(tag + TAG_ID);
    switch (id) {
    case 0x0224:
        if ((p = tag_data(tag, 24u)) != 0) {
            WR32(a + RP_B224, RD8(p + 3u) | (uint32_t)RD8(p + 4u) << 8 | (uint32_t)RD8(p + 5u) << 16);
            WR32(a + RP_SEEN, RD32(a + RP_SEEN) | SEEN_224);
            /* 2.83: Der Baum enthaelt nur Tags, die der Firmware-Visitor kennt (Body 2.82: 0x0224/0x0238 ja, 0x0060/0x0227/
             * 0x0228/0x0231 nie) -> AF-Rahmen aus 0x0224 u16[6..11] = 720, 480, w, h, x, y (ohne Seitenverhaeltnis-
             * Ausgleich, bei 3:2 gleich 0x0231). Ein spaeteres 0x0231 (falls je vorhanden) ueberschreibt. */
            if (u16le(p + 12u) == FW_W && u16le(p + 14u) == FW_H) {
                WR32(a + RP_RWH, u16le(p + 16u) | u16le(p + 18u) << 16);
                WR32(a + RP_RXY, u16le(p + 20u) | u16le(p + 22u) << 16);
                WR32(a + RP_SEEN, RD32(a + RP_SEEN) | SEEN_231);
            }
        }
        break;
    case 0x0060:
        if ((p = tag_data(tag, 1u)) != 0) {
            WR32(a + RP_NFACE, RD8(p));
            WR32(a + RP_SEEN, RD32(a + RP_SEEN) | SEEN_060);
        }
        break;
    case 0x0227:
    case 0x0228:
        i = (RD32(a + RP_B224) >> 16) & 0xFFu;          /* Hauptgesicht-Index (0x0224 kommt vorher) */
        if (i >= 16u)
            i = 0;
        if ((p = tag_data(tag, 4u * i + 4u)) != 0) {
            WR32(a + (id == 0x0227 ? RP_FXY : RP_FWH), u16le(p + 4u * i) | u16le(p + 4u * i + 2u) << 16);
            WR32(a + RP_SEEN, RD32(a + RP_SEEN) | (id == 0x0227 ? SEEN_227 : SEEN_228));
        }
        break;
    case 0x0231:
        if ((p = tag_data(tag, 8u)) != 0) {
            WR32(a + RP_RXY, u16le(p) | u16le(p + 2u) << 16);
            WR32(a + RP_RWH, u16le(p + 4u) | u16le(p + 6u) << 16);
            WR32(a + RP_SEEN, RD32(a + RP_SEEN) | SEEN_231);
        }
        break;
    case 0x0238:
        if ((p = tag_data(tag, 14u)) != 0) {
            for (i = 0; i < 16u; i += 4)
                WR32(a + RP_CAF + i, (i + 0u < 14u ? RD8(p + i) : 0u) | (i + 1u < 14u ? (uint32_t)RD8(p + i + 1u) << 8 : 0u) |
                                         (i + 2u < 14u ? (uint32_t)RD8(p + i + 2u) << 16 : 0u) |
                                         (i + 3u < 14u ? (uint32_t)RD8(p + i + 3u) << 24 : 0u));
            WR32(a + RP_SEEN, RD32(a + RP_SEEN) | SEEN_238);
        }
        break;
    default:
        if (id > 0x0238u)
            WR32(a + RP_STATE, 2);
        break;
    }
    return r;
}

/* -------------------------------------------------------------------------------------------- Setzen (UI) */
static int in_face(uint32_t x, uint32_t y, uint32_t cx, uint32_t cy, uint32_t fw, uint32_t fh)
{
    return x + fw / 2u >= cx && x <= cx + fw / 2u && y + fh / 2u >= cy && y <= cy + fh / 2u;
}

/* Mitte der Huelle der "scharf"-Felder (Bit 1 je Feldpaar) im 9x5-Raster, 0 = keine (ohne Division) */
static int caf_center(uint32_t a, uint32_t *tx, uint32_t *ty)
{
    uint32_t b0 = RD32(a + RP_CAF), c0 = 9u, c1 = 0, r0 = 5u, r1 = 0;
    if ((b0 >> 8 & 0xFFu) != 0x95u)                     /* Byte1: 9 Spalten x 5 Zeilen */
        return 0;
    for (uint32_t i = 0, c = 0, r = 0; i < 45u; i++) {
        uint32_t byte = 2u + i / 4u, sh = 6u - 2u * (i % 4u);
        uint32_t v = RD32(a + RP_CAF + (byte & ~3u)) >> (8u * (byte & 3u)) & 0xFFu;
        if (v >> sh & 2u) {
            c0 = c < c0 ? c : c0;
            c1 = c > c1 ? c : c1;
            r0 = r < r0 ? r : r0;
            r1 = r > r1 ? r : r1;
        }
        if (++c == 9u) {
            c = 0;
            r++;
        }
    }
    if (c0 > c1)
        return 0;
    *tx = 72u + 32u * (c0 + c1) + 32u;                  /* (Mitte erstes + Mitte letztes Feld) / 2 */
    *ty = 80u + 32u * (r0 + r1) + 32u;
    return 1;
}

static uint32_t clamp_axis(uint32_t c, uint32_t vis, uint32_t full)
{
    uint32_t lo = vis / 2u, hi;
    if (vis + 16u > full)
        return full / 2u;
    hi = full - vis / 2u;
    c = c < lo ? lo : c > hi ? hi : c;
    return c < 2u ? 2u : c;
}

static uint32_t apply(uint32_t view, uint32_t *src, uint32_t *xy)
{
    uint32_t img, bi, a = RVZP_REC, z, W, H, vw, vh, seen, b224, rx, ry, rw, rh, tx = 0, ty = 0, cx, cy;
    if (!switch_on())
        return P_SWITCH;
    img = RD32(CUR_IMG);
    if (!ptr_ok(img, IMG_DECODED + 4u) || (int8_t)RD8(img + IMG_TYPE) != 2 || RD8(img + IMG_DECODED) == 0u ||
        !ptr_ok(view, VIEW_ZOOM + 0x5Cu))
        return P_IMG;
    z = view + VIEW_ZOOM;
    W = RD32(z + 4u);
    H = RD32(z + 8u);
    vw = RD32(z + 0x1Cu);
    vh = RD32(z + 0x20u);
    if (W < 16u || H < 16u || W > 0x4000u || H > 0x4000u || W < H || (2u * W > 3u * H ? 2u * W - 3u * H : 3u * H - 2u * W) > W / 32u ||
        RD8(z + 0x58u) != 0u || RD16(z + 0x32u) <= 100u || !vw || !vh)
        return P_IMG;
    bi = img + IMG_INFO;
    if (!cache_ok(boot_fp()))
        return P_KEY;
    {
        uint32_t card = (uint32_t)(int32_t)(int8_t)RD8(bi + 4u), num = RD16(bi + 6u) | (uint32_t)RD16(bi + 8u) << 16;
        uint32_t i = cache_find(card, num), h = RVZC_HDR, s, clk;
        if (i == RC_NONE) {
            for (uint32_t o = RP_STATE; o < RP_RES; o += 4)
                WR32(a + o, 0);
            WR32(a + RP_CARD, card);
            WR32(a + RP_NUM, num);
            WR32(h + RC_MISS, RD32(h + RC_MISS) + 1u);
            return P_KEY;
        }
        s = slot(i);
        clk = RD32(h + RC_CLOCK) + 1u;
        WR32(h + RC_CLOCK, clk);
        WR32(s + SL_STAMP, clk);
        WR32(h + RC_HIT, RD32(h + RC_HIT) + 1u);
        /* Momentaufnahme in den Kopf (Diagnose wie 2.83), gerechnet wird mit dem Spiegel */
        for (uint32_t o = RP_STATE; o < RP_RES; o += 4)
            WR32(a + o, RD32(s + o));
        if (RD32(a + RP_STATE) == 0u || RD32(a + RP_CARD) != card || RD32(a + RP_NUM) != num)
            return P_KEY;                               /* waehrend des Kopierens verdraengt */
    }
    seen = RD32(a + RP_SEEN);
    b224 = RD32(a + RP_B224);
    rx = RD32(a + RP_RXY) & 0xFFFFu;
    ry = RD32(a + RP_RXY) >> 16;
    rw = RD32(a + RP_RWH) & 0xFFFFu;
    rh = RD32(a + RP_RWH) >> 16;
    if (!(seen & SEEN_224) || (b224 & 0xFFu) != 1u || !(seen & SEEN_231) || !rw || !rh || rw > FW_W || rh > FW_H ||
        rx > FW_W - rw || ry > FW_H - rh)
        return P_NOLV;
    {
        uint32_t mode = b224 >> 8 & 0xFFu, fx = RD32(a + RP_FXY) & 0xFFFFu, fy = RD32(a + RP_FXY) >> 16;
        uint32_t fw = RD32(a + RP_FWH) & 0xFFFFu, fh = RD32(a + RP_FWH) >> 16;
        int search = rx == SEARCH_X && ry == SEARCH_Y && rw == SEARCH_W && rh == SEARCH_H;
        int face = mode == 2u && (seen & (SEEN_060 | SEEN_227 | SEEN_228)) == (SEEN_060 | SEEN_227 | SEEN_228) &&
                   RD32(a + RP_NFACE) != 0u && fx < FW_W && fy < FW_H && fw && fh && fw <= FW_W && fh <= FW_H;
        if (face && !search && in_face(rx + rw / 2u, ry + rh / 2u, fx, fy, fw, fh)) {
            *src = Q_WIN;
            tx = rx + rw / 2u;
            ty = ry + rh / 2u;
        } else if (face) {
            *src = Q_FACE;
            tx = fx;
            ty = fy > fh / 10u ? fy - fh / 10u : 0u;
        } else if ((mode == 6u || (mode == 2u && search)) && (seen & SEEN_238) && caf_center(a, &tx, &ty)) {
            *src = Q_CAF;
        } else {
            *src = Q_RECT;
            tx = rx + rw / 2u;
            ty = ry + rh / 2u;
        }
    }
    cx = clamp_axis(((2u * tx + 1u) * W) / (2u * FW_W), vw, W);
    cy = clamp_axis(((2u * ty + 1u) * H) / (2u * FW_H), vh, H);
    WR32(z + 0x38u, cx);
    WR32(z + 0x3Cu, cy);
    *xy = cx | cy << 16;
    return P_SET;
}

__attribute__((used, noinline))
void rvzp_apply(uint32_t view, uint32_t kind)
{
    uint32_t a = RVZP_REC, src = Q_NONE, xy = 0, r = apply(view, &src, &xy);
    if (cache_ok(boot_fp())) {
        WR32(a + RP_RES, r | src << 8 | kind << 16);
        WR32(a + RP_XY, xy);
        WR32(a + RP_ZOOMS, RD32(a + RP_ZOOMS) + 1u);
    }
}

/* ---------------------------------------------------------------------------------------------------------------------
 * Einspruenge (ARM):
 *   +0x00 HPZE 0x0288EDEC `bl RVZP+0` (statt `bl FUN_0288c784`): r0 = r4 = Ansicht; nach dem Original nur r4/r6/sl/fp
 *         lebendig (notes/feas_rvz2_hook.md).
 *   +0x04 HPZN 0x0288BEE4 `bl RVZP+4` (statt `bl FUN_026cd484`): r0 = Zoomobjekt, r1 = &Punkt, r4 = Ansicht; Rueckgabe
 *         unbenutzt.
 *   +0x08 HMNB vtable-Wort 0x02A76F18 -> RVZP+8 (b rvzp_begin), +0x0C HMNT 0x02A76F1C -> RVZP+0xC (b rvzp_tag):
 *         AAPCS-Funktionen, Rueckgabe des Originals.
 *   +0x10 Magic "RVZP", +0x14 Layout 2 (2.86: Cache 0x40408400, mod_rvzc.h).
 */
__asm__(".section .text.rvzp_entry,\"ax\",%progbits\n"
        ".arm\n"
        ".global rvzp_entry\n"
        "rvzp_entry:\n"
        "    b     hpze_stub\n"
        "    b     hpzn_stub\n"
        "    b     rvzp_begin\n"
        "    b     rvzp_tag\n"
        "    .word 0x505A5652\n"
        "    .word 2\n"
        "hpze_stub:\n"
        "    push  {r4, lr}\n"
        "    mov   r4, r0\n"
        "    bl    fw_zinit\n"                 /* Original FUN_0288c784(Ansicht) */
        "    mov   r0, r4\n"
        "    mov   r1, #0\n"
        "    bl    rvzp_apply\n"
        "    pop   {r4, pc}\n"
        "hpzn_stub:\n"
        "    push  {r4, lr}\n"                 /* r4 = Ansicht (Aufrufer), bleibt in den Callees erhalten */
        "    bl    fw_zsetc\n"                 /* Original FUN_026cd484(Zoomobjekt, &Punkt) */
        "    mov   r0, r4\n"
        "    mov   r1, #1\n"
        "    bl    rvzp_apply\n"
        "    pop   {r4, pc}\n"
        ".text\n");
