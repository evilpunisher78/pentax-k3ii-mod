/*
 * mod_rvz.c — Blob RVZ (Stufe 2.80 "rvz", notes/stage_rvz1.md; Plan notes/plan_rvz1.md, Grundlagen
 * notes/feas_rvz1_hook.md, notes/feas_rvz1_snap.md, Body-Messung notes/stage_rvz0.md) @0x02B58000.
 * Sofortrueckschau: der erste Zoom (hinteres Rad / Quick Zoom) startet an der Fokusstelle der LV-Aufnahme statt in der
 * Bildmitte. Schalter 0x2AD Bit 5 (C5 Seite 2 Zeile 6). Danach Wippe/Rad/GREEN/OK wie Original.
 *
 * rvz_zoom (HRVZ @0x023338A0 in FUN_02333800, Steuer-Task, einmal je Zoom-Eintritt; Original `mov r0,#4`):
 *   liest den Shot DES ANGEZEIGTEN BILDES aus dem BackEnd-Slot 0 der Wiedergabe-Engine (derselbe Job, den der Render
 *   gleich danach zeichnet; nur Zeigerlesen, kein Mutex, wie der Render ausserhalb FUN_0252936c), Gate LV-Flag, und
 *   waehlt das Ziel (720x480): im Gesichtsmodus (0x8F == 2) eigener Augenpunkt (nur wenn der HSNAP-Schluessel zu
 *   diesem Shot passt und der Satz < 30 s alt ist) > AF-Fenster im Hauptgesicht (von CAVE6 aufs Auge gelegt) >
 *   Hauptgesicht (Mitte, 1/10 Hoehe nach oben; Shot+0x1834, bei MF-Objektiv leer -> Gesicht aus dem Satz);
 *   Mehrfeld (6) bzw. Gesicht ohne Gesicht: erstes Treffer-Rechteck;
 *   sonst Mitte des AF-Rahmens. Umrechnung in Bildpixel
 *   (W/H = +0x136/+0x138), innen klemmen auf den halben Ausschnitt der neuen Stufe, strh +0x132/+0x134.
 * rvz_snap (HSNAP @0x026396A4 in FUN_02637d80, Capture-Task, je Einzelbild hinter allen Shot-Kopien; Original
 *   `bl FUN_02630e24` mit r0 = Capture, r1 = Job): nur der eigene Augenpunkt steht nicht im Shot. Er wird aus
 *   lvs+0x835A/C (Pruefsumme, Stufe 12) gelesen, gegen das Hauptgesicht (Shot+0x1834, sonst LV-Gesichtseintrag 0
 *   lvs+0x8350 - mit MF-Objektiv fuellt die Firmware Shot+0x1834 nicht, Body K3II8213) geprueft und mit dem Schluessel
 *   (Shot-Zeiger + 0x14 B Rahmen) in den Satz RVZ_REC geschrieben (Seqlock, Pruefwort, Boot-Fingerabdruck). Der Satz
 *   wird bei jeder Aufnahme geschrieben (Schalter aus: ohne Auge), damit nie ein altes Auge zu einem neuen Bild passt.
 * Alles nur lesen ausser: Satz RVZ_REC (0x4C B) und Screen+0x132/+0x134. Keine Firmware-Aufrufe ausser fw_cam/fw_set_cur.
 */
#include <stdint.h>
#include "mod_sw.h"
#include "mod_cfg2.h"
#include "mod_rvz.h"

extern uint32_t fw_cam(void);                                        /* 0x026F1708 */
extern uint32_t fw_set_cur(uint32_t cam, uint32_t id);               /* 0x026F1A50, 0x2AD global */
extern const uint32_t fw_ztab[13];                                   /* 0x029B690C */

#define RD32(a)    (*(volatile const uint32_t *)(uintptr_t)(a))
#define RD16(a)    (*(volatile const uint16_t *)(uintptr_t)(a))
#define RD8(a)     (*(volatile const uint8_t *)(uintptr_t)(a))
#define WR32(a, v) (*(volatile uint32_t *)(uintptr_t)(a) = (v))
#define WR16(a, v) (*(volatile uint16_t *)(uintptr_t)(a) = (uint16_t)(v))
#define DMB()      __asm__ volatile("dmb sy" ::: "memory")
#define K_OTM      0x403081E0u      /* Kernel-ms lo32 */
#define FW_W       720u
#define FW_H       480u
#define NO_EYE     0xFFFFFFFFu

/* A9-DRAM, 4-ausgerichtet, ganze Spanne darin */
static int ptr_ok(uint32_t p, uint32_t span)
{
    return (p & 3u) == 0 && p >= 0x40000000u && p < 0x80000000u && span <= 0x80000000u - p;
}

static int switch_on(void)
{
    uint32_t cam = fw_cam();
    return cam && (fw_set_cur(cam, MOD_SW_ID) & MSW_RVZ);
}

static uint32_t boot_fp(void)
{
    return RD32(MOD2_ANCHOR) == MOD2_MAGIC ? RD32(MOD2_ANCHOR + 0x14u) : 0u;
}

static uint32_t rec_chk(void)
{
    uint32_t x = RVZ_CHK_XOR;
    for (uint32_t i = 0; i < RR_CHK_END; i += 4)
        if (i != RR_SEQ)                        /* Seq aendert sich nach dem Pruefwort (Seqlock) */
            x ^= RD32(RVZ_REC + i);
    return x;
}

/* AF-Rahmen Shot+0x176C plausibel (720x480, Rechteck darin) */
static int frame_ok(uint32_t shot)
{
    uint32_t a = shot + SH_AF, w = RD32(a + 8u), h = RD32(a + 0xCu), x = RD16(a + 0x10u), y = RD16(a + 0x12u);
    return RD32(a) == FW_W && RD32(a + 4u) == FW_H && w && h && w <= FW_W && h <= FW_H && x <= FW_W - w &&
           y <= FW_H - h;
}

/* Hauptgesicht aus Shot+0x1834: Mitte/Groesse (720x480), 0 = keins */
static int main_face(uint32_t shot, uint32_t *cx, uint32_t *cy, uint32_t *fw, uint32_t *fh)
{
    uint32_t f = shot + SH_FD, n = RD16(f), i;
    if (n == 0u || n > FD_MAX || RD32(f + FD_FW) != FW_W || RD32(f + FD_FH) != FW_H)
        return 0;
    i = RD16(f + FD_MAIN);
    if (i >= n)
        i = 0;
    *cx = RD32(f + FD_C + 8u * i);
    *cy = RD32(f + FD_C + 8u * i + 4u);
    *fw = RD32(f + FD_S + 8u * i);
    *fh = RD32(f + FD_S + 8u * i + 4u);
    return *cx < FW_W && *cy < FW_H && *fw && *fh && *fw <= FW_W && *fh <= FW_H;
}

/* gepackter Augenpunkt (notes/stage12_face_eye_af.md "Packschema"): 1 = gueltig */
static int eye_unpack(uint32_t A, uint32_t B, uint32_t *ex, uint32_t *ey)
{
    uint32_t x = A & 0x3FFu, y = B & 0x1FFu, c = (A >> 10 & 0x3Fu) | (B >> 9 & 0x7Fu) << 6;
    uint32_t want = ((x | y << 10) + 0x5A5u) * 0x9E3779B1u >> 19;
    *ex = x;
    *ey = y;
    return c == want && x < FW_W && y < FW_H;
}

static int in_face(uint32_t ex, uint32_t ey, uint32_t cx, uint32_t cy, uint32_t fw, uint32_t fh)
{
    return ex + fw / 2u >= cx && ex <= cx + fw / 2u && ey + fh / 2u >= cy && ey <= cy + fh / 2u;
}

/* Hauptgesicht aus dem LV-Gesichtseintrag 0 (lvs+0x8350), falls die Firmware Shot+0x1834 nicht fuellt (MF) */
static int lvs_face(uint32_t lvs, uint32_t *cx, uint32_t *cy, uint32_t *fw, uint32_t *fh)
{
    uint32_t f = lvs + LVS_FACE0, x = RD16(f + 2u), y = RD16(f + 4u), w = RD16(f + 6u), h = RD16(f + 8u);
    if (RD8(f) != 1u || !w || !h || w > FW_W || h > FW_H || x > FW_W - w || y > FW_H - h)
        return 0;
    *cx = x + w / 2u;
    *cy = y + h / 2u;
    *fw = w;
    *fh = h;
    return 1;
}

/* ------------------------------------------------------------------------------------------------ HSNAP (Capture) */
__attribute__((used, noinline))
void rvz_snap(uint32_t cap, uint32_t job)
{
    uint32_t a = RVZ_REC, fp, seq, shot, eye = NO_EYE, lfxy = NO_EYE, lfwh = 0, lvs = 0, ex, ey, cx, cy, fw, fh, d;
    uint32_t fsrc = 0;
    int on = switch_on();
    (void)cap;
    fp = boot_fp();
    if (RD32(a + RR_MAGIC) != RVZ_MAGIC || RD32(a + RR_FP) != fp) {
        for (uint32_t i = 0; i < RVZ_REC_SIZE; i += 4)
            WR32(a + i, 0);
        WR32(a + RR_FP, fp);
        WR32(a + RR_MAGIC, RVZ_MAGIC);
    }
    shot = job + JOB_SHOT;
    if (!ptr_ok(job, JOB_SHOT + SHOT_SPAN))
        shot = 0;
    d = (uint32_t)on;
    /* Satz immer neu schreiben (auch Schalter aus): kein altes Auge fuer ein spaeteres Bild (Review N1) */
    if (on && shot && RD8(shot + SH_LV) == 1u) {
        d |= 2u | (RD16(shot + SH_FD) > 255u ? 255u : RD16(shot + SH_FD)) << 8;
        if (RD32(SVC_GUARD) & 1u) {
            lvs = RD32(SVC + 0x14u);
            if (!ptr_ok(lvs, LVS_EYE_B + 2u) || RD32(lvs) != LVS_VT)
                lvs = 0;
        }
        if (lvs)
            d |= RD8(lvs + LVS_FACE0) << 16;
        if (main_face(shot, &cx, &cy, &fw, &fh))
            fsrc = 1;
        else if (lvs && lvs_face(lvs, &cx, &cy, &fw, &fh))
            fsrc = 2;
        if (fsrc) {
            lfxy = cx | cy << 16;
            lfwh = fw | fh << 16;
            d |= fsrc << 28;
        }
        if (lvs && eye_unpack(RD16(lvs + LVS_EYE_A), RD16(lvs + LVS_EYE_B), &ex, &ey)) {
            d |= 1u << 24;
            if (fsrc && in_face(ex, ey, cx, cy, fw, fh))
                eye = ex | ey << 16;
        }
#ifdef RVZ_WRITE
        /* 2.81 (notes/feas_rvz2_write.md): MF-Gesichtsmodus - die Firmware kennt kein Gesicht und schreibt nur die
         * Suchflaeche nach Shot+0x176C (-> MakerNote 0x0231/0x0224). Dann dort Auge bzw. Gesicht als AF-Rahmen eintragen,
         * BEVOR die Rahmenkopie (Schluessel) unten entsteht. Gate: Gesicht aus lvs, Modus beim Ausloesen 2 (Settings-Kopie
         * Shot+0x12DB), keine Shot-Gesichter, keine AF-Treffer, Rahmen exakt Suchflaeche. */
#if RVZ_WRITE >= 2
        /* 2.83: auch mit Firmware-Gesichtern (AF-Objektiv), weil die Wiedergabe Gesichts-Tags nicht lesen kann */
        if (fsrc != 0u && RD8(shot + SH_MODE) == AFM_FACE &&
            (fsrc == 1u || RD8(shot + SH_AF + AF_HVALID) == 0u) && RD32(shot + SH_AF + 8u) == SEARCH_W &&
#else
        if (fsrc == 2u && RD8(shot + SH_MODE) == AFM_FACE && RD16(shot + SH_FD) == 0u &&
            RD8(shot + SH_AF + AF_HVALID) == 0u && RD32(shot + SH_AF + 8u) == SEARCH_W &&
#endif
            RD32(shot + SH_AF + 0xCu) == SEARCH_H && RD16(shot + SH_AF + 0x10u) == SEARCH_X &&
            RD16(shot + SH_AF + 0x12u) == SEARCH_Y) {
            uint32_t bw, bh, bx, by;
            if (eye != NO_EYE) {                 /* Augenrahmen: 3/8 Gesichtsbreite, 16..160 px, um das Auge */
                bw = fw * 3u / 8u;
                bw = bw < 16u ? 16u : bw > 160u ? 160u : bw;
                bh = bw;
                bx = ex > bw / 2u ? ex - bw / 2u : 0u;
                by = ey > bh / 2u ? ey - bh / 2u : 0u;
            } else {                             /* Gesichtsrahmen */
                bw = fw;
                bh = fh;
                bx = cx > fw / 2u ? cx - fw / 2u : 0u;
                by = cy > fh / 2u ? cy - fh / 2u : 0u;
            }
            if (bx > FW_W - bw)
                bx = FW_W - bw;
            if (by > FW_H - bh)
                by = FW_H - bh;
            WR32(shot + SH_AF + 8u, bw);
            WR32(shot + SH_AF + 0xCu, bh);
            WR16(shot + SH_AF + 0x10u, bx);
            WR16(shot + SH_AF + 0x12u, by);
            d |= 1u << 7;                        /* Diagnose: Rahmen geschrieben */
        }
#endif
    }
    seq = RD32(a + RR_SEQ) | 1u;                 /* ungerade: Schreiber aktiv */
    WR32(a + RR_SEQ, seq);
    DMB();
    WR32(a + RR_OTM, RD32(K_OTM));
    WR32(a + RR_SHOT, shot);
    for (uint32_t i = 0; i < 0x14u; i += 4)
        WR32(a + RR_FRAME + i, shot ? RD32(shot + SH_AF + i) : 0u);
    WR32(a + RR_EYE, eye);
    WR32(a + RR_LFXY, lfxy);
    WR32(a + RR_LFWH, lfwh);
    WR32(a + RR_CHK, 0);
    WR32(a + RR_CHK, rec_chk());
    DMB();
    WR32(a + RR_SEQ, seq + 1u);                  /* gerade: fertig */
    WR32(a + RR_SNAPS, RD32(a + RR_SNAPS) + 1u);
    WR32(a + RR_SDIAG, d);
}

/* Satz lesen, wenn er zu diesem Shot gehoert (Schluessel, Pruefwort, Seqlock, Alter): 0 = nicht nutzbar */
typedef struct {
    uint32_t eye, lfxy, lfwh;
} snap_t;

static int snap_get(uint32_t shot, snap_t *o)
{
    uint32_t a = RVZ_REC, s1, ok;
    if (RD32(a + RR_MAGIC) != RVZ_MAGIC || RD32(a + RR_FP) != boot_fp())
        return 0;
    s1 = RD32(a + RR_SEQ);
    if (s1 & 1u || RD32(K_OTM) - RD32(a + RR_OTM) > RVZ_MAX_AGE)
        return 0;
    DMB();
    ok = RD32(a + RR_SHOT) == shot && RD32(a + RR_CHK) == rec_chk();
    for (uint32_t i = 0; ok && i < 0x14u; i += 4)
        ok = RD32(a + RR_FRAME + i) == RD32(shot + SH_AF + i);
    o->eye = RD32(a + RR_EYE);
    o->lfxy = RD32(a + RR_LFXY);
    o->lfwh = RD32(a + RR_LFWH);
    DMB();
    return ok && RD32(a + RR_SEQ) == s1;
}

/* Ziel 720x480 aus dem Shot; Rueckgabe Quelle S_* */
static uint32_t pick(uint32_t shot, uint32_t mode, uint32_t *tx, uint32_t *ty)
{
    uint32_t a = shot + SH_AF, cx = 0, cy = 0, fw = 0, fh = 0, ex = 0, ey = 0, n;
    uint32_t rw = RD32(a + 8u), rh = RD32(a + 0xCu), rx = RD16(a + 0x10u), ry = RD16(a + 0x12u);
    snap_t sn;
    int face = 0, eye = 0;
    if (mode == AFM_FACE) {                      /* Gesichter nur im Gesichtsmodus (M1) */
        int have = snap_get(shot, &sn);
        face = main_face(shot, &cx, &cy, &fw, &fh);
        if (!face && have && sn.lfxy != NO_EYE) {   /* MF: Gesicht aus dem Satz (lvs beim Ausloesen) */
            cx = sn.lfxy & 0xFFFFu;
            cy = sn.lfxy >> 16;
            fw = sn.lfwh & 0xFFFFu;
            fh = sn.lfwh >> 16;
            face = cx < FW_W && cy < FW_H && fw && fh && fw <= FW_W && fh <= FW_H;
        }
        if (face && have && sn.eye != NO_EYE) {
            ex = sn.eye & 0xFFFFu;
            ey = sn.eye >> 16;
            eye = ex < FW_W && ey < FW_H;
        }
    }
    if (face) {
        if (eye && in_face(ex, ey, cx, cy, fw, fh)) {
            *tx = ex;
            *ty = ey;
            return S_EYE;
        }
        if (!(rx == SEARCH_X && ry == SEARCH_Y && rw == SEARCH_W && rh == SEARCH_H) &&
            in_face(rx + rw / 2u, ry + rh / 2u, cx, cy, fw, fh)) {
            *tx = rx + rw / 2u;
            *ty = ry + rh / 2u;
            return S_WIN;
        }
        *tx = cx;
        *ty = cy > fh / 10u ? cy - fh / 10u : 0u;
        return S_FACE;
    }
    n = RD16(a + AF_NHIT);
    /* Treffer nur wie die Firmware selbst (FUN_025C25EC): Mehrfeld bzw. Gesichtsmodus ohne Gesicht (M1) */
    if ((mode == AFM_MULTI || mode == AFM_FACE) && n >= 1u && n <= 21u && RD8(a + AF_HVALID)) {
        uint32_t w = RD16(a + AF_HW), h = RD16(a + AF_HH), x = RD16(a + AF_HX), y = RD16(a + AF_HY);
        if (w && h && w <= FW_W && h <= FW_H && x <= FW_W - w && y <= FW_H - h) {
            *tx = x + w / 2u;
            *ty = y + h / 2u;
            return S_HIT;
        }
    }
    *tx = rx + rw / 2u;
    *ty = ry + rh / 2u;
    return S_RECT;
}

static uint32_t clampu(uint32_t v, uint32_t lo, uint32_t hi)
{
    return v < lo ? lo : v > hi ? hi : v;
}

/* ------------------------------------------------------------------------------------------- HRVZ (Steuer-Task) */
static uint32_t zoom(uint32_t scr, uint32_t *src, uint32_t *xy)
{
    uint32_t W, H, eng, be, slot, job, shot, tx, ty, cx, cy, s, S, hx, hy, cam, mode;
    cam = fw_cam();
    if (!cam || !(fw_set_cur(cam, MOD_SW_ID) & MSW_RVZ))
        return R_SWITCH;
    mode = fw_set_cur(cam, AFMODE_ID) & 0xFFu;
    W = RD16(scr + SC_W);
    H = RD16(scr + SC_H);
    if (!W || !H || RD8(scr + SC_KIND) != 0u || RD8(scr + SC_ASPECT) != 0u || W < H || W > 0x4000u ||
        (2u * W > 3u * H ? 2u * W - 3u * H : 3u * H - 2u * W) > 64u)
        return R_SCREEN;
    eng = RD32(scr + SC_ENG);
    if (!ptr_ok(eng, 0x10u))
        return R_PTR;
    be = RD32(eng + ENG_BE);
    if (!ptr_ok(be, BE_SLOT0 + 4u))
        return R_PTR;
    slot = RD32(be + BE_SLOT0);
    if (!ptr_ok(slot, 8u) || RD8(slot + SLOT_VALID) == 0u)
        return R_PTR;
    job = RD32(slot);
    if (!ptr_ok(job, JOB_SHOT + SHOT_SPAN))
        return R_PTR;
    shot = job + JOB_SHOT;
    if (RD8(shot + SH_LV) != 1u)
        return R_NOLV;
    if (!frame_ok(shot))
        return R_FRAME;
    *src = pick(shot, mode, &tx, &ty) | mode << 16;
    /* 720x480 -> Bildpixel (Mittelpunkt) */
    cx = ((2u * tx + 1u) * W) / (2u * FW_W);
    cy = ((2u * ty + 1u) * H) / (2u * FW_H);
    /* halber Ausschnitt der neuen Stufe (Massstab S = tab*W/720 wie FUN_02330dd0, +0x12C erst im Render) */
    s = RD16(scr + SC_LEVEL);
    if (s > 12u)
        s = 12u;
    S = fw_ztab[s] * W / FW_W;
    hx = (FW_W * S) >> 13;
    hy = (FW_H * S) >> 13;
    if (hx > W / 2u)
        hx = W / 2u;
    if (hy > H / 2u)
        hy = H / 2u;
    cx = clampu(cx, hx, W - hx);
    cy = clampu(cy, hy, H - hy);
    WR16(scr + SC_CX, cx);
    WR16(scr + SC_CY, cy);
    *xy = cx | cy << 16;
    return R_SET | s << 16;
}

__attribute__((used, noinline))
void rvz_zoom(uint32_t scr)
{
    uint32_t a = RVZ_REC, src = S_NONE, xy = 0, r;
    r = zoom(scr, &src, &xy);
    if (RD32(a + RR_MAGIC) == RVZ_MAGIC && RD32(a + RR_FP) == boot_fp()) {     /* Diagnose nur in gueltigen Satz */
        WR32(a + RR_RES, r | (src & 0xFFu) << 8 | (src >> 16) << 24);
        WR32(a + RR_XY, xy);
        WR32(a + RR_ZOOMS, RD32(a + RR_ZOOMS) + 1u);
    }
}

/* ---------------------------------------------------------------------------------------------------------------------
 * Einspruenge (ARM), Sprungtabelle:
 *   +0x00 HSNAP 0x026396A4 `bl RVZ+0` (statt `bl FUN_02630e24`): r0 = Capture, r1 = Job, lr = 0x026396A8.
 *         rvz_snap(r0, r1), dann Originalziel mit unveraenderten r0/r1/lr (Tail-Branch).
 *   +0x04 HRVZ  0x023338A0 `bl RVZ+4` (statt `mov r0,#4`): r4 = Screen, lr frei (FUN_02333800 hat lr gesichert),
 *         r1-r3/ip/Flags tot. rvz_zoom(r4), dann r0 = 4.
 *   +0x08 Magic "RVZ1", +0x0C Layout 1.
 */
__asm__(".section .text.rvz_entry,\"ax\",%progbits\n"
        ".arm\n"
        ".global rvz_entry\n"
        "rvz_entry:\n"
        "    b     snap_stub\n"
        "    b     zoom_stub\n"
        "    .word 0x315A5652\n"
        "    .word 1\n"
        "snap_stub:\n"
        "    push  {r0, r1, r2, r3, ip, lr}\n"
        "    bl    rvz_snap\n"
        "    pop   {r0, r1, r2, r3, ip, lr}\n"
        "    b     fw_setjob\n"                /* 0x02630E24, kehrt nach lr = 0x026396A8 zurueck */
        "zoom_stub:\n"
        "    push  {r4, lr}\n"
        "    mov   r0, r4\n"
        "    bl    rvz_zoom\n"
        "    mov   r0, #4\n"                   /* Originalbefehl 0x023338A0 */
        "    pop   {r4, pc}\n"
        ".text\n");
