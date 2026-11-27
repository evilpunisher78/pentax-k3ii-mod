/*
 * eye2_glue.c — Stufe eye2 (notes/stage_eye2.md): Glue zwischen CAVE4D (Augen-Producer, FDS-Task, Hook
 * HEYEC 0x02663DF0) und eye_refine() (tools/eye2/eye_refine.c, unveraendert per #include eingebunden).
 *
 * Aufruf: genau einmal pro FD-Ergebnis an `use_sel` von CAVE4D (gewaehltes Auge sichtbar), AAPCS:
 *     void eye2_step(e2_ctx *c);        r0 = Kontext auf dem Stack von CAVE4D (Assembler-Stub)
 * Erhaelt r4-r11/sp (AAPCS), zerstoert r0-r3/ip/lr. Ergebnis: c->ex/c->ey (720er-Raum) ggf. verschoben.
 *
 * Bildquelle (Builder-Konstante EYE2_SRC, KEIN Mischbetrieb in einem Image):
 *   1 = LV-Hauptframe-Ring lvs+0x9b00[lvs+0x9b10] (Hi-Res, ~5 LV-px je FD-px), ohne IRQ-Sperre gelesen,
 *       Riss-Schutz per Sequenzpruefung (Index/Puffer vor+nach, Zeit tk_get_otm), L1-Clean+Invalidate 0x0272C734.
 *   2 = FD-Bild desc = **(u32**)0x4041E8B8, Y = desc[1], Stride fdW (gueltig bis zum naechsten FdGetFrame).
 * Jede Pruefung, die nicht haelt -> c->ex/ey unveraendert (= Stufe 13) + Diagnosegrund in EYE2D.
 *
 * Freistehend: keine libc, keine Globals (.data/.bss leer, Linker-ASSERT), keine Floats, keine Division
 * ausser udiv32/sdiv32 aus eye_refine.c, Firmware-Aufrufe nur fw_get_otm/fw_dc_inval (--defsym, Allowlist).
 * Alle Speicherzugriffe auf Firmware-Daten ueber volatile-Makros (keine Zusammenfassung/Umordnung).
 */
#include <stdint.h>
#include "eye_refine.c"

#if !defined(EYE2_SRC) || (EYE2_SRC != 1 && EYE2_SRC != 2)
#error "EYE2_SRC=1 (LV-Hauptframe-Ring) oder EYE2_SRC=2 (FD-Bild) setzen"
#endif

/* ---- Konstanten (Builder setzt sie per -D; Defaults = Builder-Defaults) ---- */
#ifndef EYE2_CONF_THR
#define EYE2_CONF_THR   (EYE2_SRC == 1 ? 20 : 30)
#endif
#ifndef EYE2_EMIN
#define EYE2_EMIN       9       /* min. Augenbox-Kante in Bildpixeln */
#endif
#ifndef EYE2_DMAX
#define EYE2_DMAX       154     /* Plausibilitaet |d| <= 0,6 E je Achse (E/256) */
#endif
#ifndef EYE2_CONFIRM
#define EYE2_CONFIRM    26      /* 2-Frame-Bestaetigung |d - p| < 0,1 E */
#endif
#ifndef EYE2_JUMP
#define EYE2_JUMP       31      /* Sprunggrenze |d - o| > 0,12 E */
#endif
#ifndef EYE2_HOLD
#define EYE2_HOLD       5       /* Frames Halten ohne gueltige Messung */
#endif
#ifndef EYE2_DROP
#define EYE2_DROP       15      /* danach Abklingen o -= o>>2, ab DROP o = 0 */
#endif
#ifndef EYE2_TMAX_MS
#define EYE2_TMAX_MS    20      /* Riss-Schutz Quelle 1: Rechnung + Verdraengung <= 20 ms */
#endif
#ifndef EYE2_MAGIC_S
#define EYE2_MAGIC_S    0xE2530000u
#endif
#ifndef EYE2_MAGIC_D
#define EYE2_MAGIC_D    0xE2440000u
#endif

/* lvs-Felder (Eintrag 0 der Gesichtsliste lvs+0x8350, im Original unbenutzt, Beleg eye2_integration.md 1) */
#define OFF_EYE2S       0x83A0u     /* 16 B: chk, o, p, fl */
#define OFF_EYE2D       0x83D8u     /* 12 B: chk, used|rej<<16, reason|tmax<<8|tlast<<16 */

#ifndef EYE2_HIRAM
#define EYE2_HIRAM      0           /* 1 = Blob EYE2C4 (1.58, notes/stage_fd3.md 16): Fenster bis 0xC0000000 */
#endif
#define DRAM_LO         0x40000000u /* Plausibilitaet fuer Zeiger: DRAM-Fenster (ROM-MMU 0x40000000.., 1 GiB angenommen) */
#if EYE2_HIRAM
#define DRAM_HI         0xC0000000u /* ROM-MMU 0x40000000..0xBFFFFFFF Normal; ab 0xC0000000 MMIO */
#else
#define DRAM_HI         0x80000000u
#endif

/* Firmware-Routinen (feste Adressen, Builder: --defsym + Allowlist) */
extern int  fw_get_otm(uint32_t *systim);           /* 0x024C4768 tk_get_otm(SYSTIM *): {hi, lo} in ms, E_OK=0 */
#if EYE2_SRC == 1
extern void fw_dc_inval(uint32_t addr, uint32_t len); /* 0x0272C734: DCCIMVAC addr..addr+len (32-B-Zeilen), len >= 1
                                                        * (clean+invalidate: nie destruktiv; Fixrunde, review_eye2_glue M1) */
#endif

typedef struct {
    uint32_t lvs;        /* r7 */
    uint32_t wb, hb;     /* r4, r5: 720er-Zielmasse inkl. Crop 20/18 */
    uint32_t wq, hq;     /* sb, r8: Q-Raum */
    uint32_t pfds;       /* r6 = lvs+0x8f70 (aH +6, aV +8 Promille) */
    uint32_t rec;        /* Q-Record Hauptgesicht (lvs+0x9dd4 + i*0x3c) */
    uint32_t midx;       /* MainIdx i */
    uint32_t ctrl;       /* CAVE4C ctrl = sel | cnt<<8 | hold<<16 | have<<24 */
    int32_t  ex, ey;     /* ein/aus: Mitte des gewaehlten Auges im 720er-Raum */
    uint32_t pad;
} e2_ctx;

#define RD32(a) (*(volatile const uint32_t *)(uintptr_t)(a))
#define RD16(a) ((uint32_t)*(volatile const uint16_t *)(uintptr_t)(a))
#define RD8(a)  ((uint32_t)*(volatile const uint8_t *)(uintptr_t)(a))
#define WR32(a, v) (*(volatile uint32_t *)(uintptr_t)(a) = (uint32_t)(v))

/* Gruende (ASCII, Menuezeile): */
#define R_OK   'A'   /* verfeinert und uebernommen */
#define R_SRC  'Q'   /* Bildquelle/Zeiger ungueltig */
#define R_GEO  'G'   /* Geometrie inkonsistent */
#define R_KON  'K'   /* Rohliste <-> Q-Record inkonsistent / Index */
#define R_SML  'S'   /* Augenbox < EMIN */
#define R_BOX  'B'   /* Box/ROI am oder ausserhalb des Bildrands */
#define R_CON  'C'   /* Konfidenz zu klein */
#define R_PLA  'P'   /* Ergebnis ausserhalb der Augenbox (|d| > DMAX) */
#define R_RNG  'R'   /* Ring steht / Index > 3 / Ring waehrend der Rechnung >= 2x weitergeschaltet */
#define R_TIM  'T'   /* Zeitgeber-Fehler oder Rechnung + Verdraengung > TMAX */

static const eye2_params E2P = { 20, 14, 28, 32, 2, 1, 2, 1, 1, 6, 2, 2, 8, 6, 16, 4, 1, EYE2_CONF_THR, EYE2_EMIN };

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
    *ms = t[1];                                  /* SYSTIM.lo (ms), FUN_0281b654: lo bei +4 */
    return 1;
}

typedef struct {
    int32_t bx, by, bw, bh;       /* Box fuer eye_refine (Bildpixel) */
    int32_t cxq4, cyq4;           /* exakte AHFD-Augenmitte im Bild, Q4 (Pixelmitte 16i+8) */
    int32_t sx8, sy8;             /* exakte Boxkante im Bild, Q8 */
} e2_box;

/* Achse: FD-Q8-Rechteck (v8 Anfang, s8 Kante) -> Bild. src1: X = hd*(off + 1/2 + (u - 1/2)*(c-1)/(f-1)) */
static int map_axis(int32_t v8, uint32_t s8, uint32_t f, uint32_t dec, uint32_t off, uint32_t crop,
                    int32_t *c8, int32_t *k8)
{
    int32_t cv8 = v8 + (int32_t)(s8 >> 1);                       /* Mitte, FD-Q8 (stetig) */
#if EYE2_SRC == 1
    int32_t q = sdiv32((cv8 - 128) * (int32_t)(crop - 1), (int32_t)(f - 1));   /* |..| < 2^29 */
    *c8 = (int32_t)dec * ((int32_t)off * 256 + 128 + q);
    *k8 = (int32_t)dec * (int32_t)udiv32(s8 * (crop - 1), f - 1);
#else
    (void)f; (void)dec; (void)off; (void)crop;
    *c8 = cv8;
    *k8 = (int32_t)s8;
#endif
    return *k8 > 0;
}

static void mk_box(int32_t cx8, int32_t cy8, int32_t sx8, int32_t sy8, e2_box *b)
{
    b->bw = (sx8 + 128) >> 8;
    b->bh = (sy8 + 128) >> 8;
    b->bx = (cx8 - b->bw * 128 + 128) >> 8;
    b->by = (cy8 - b->bh * 128 + 128) >> 8;
    b->cxq4 = cx8 >> 4;
    b->cyq4 = cy8 >> 4;
    b->sx8 = sx8;
    b->sy8 = sy8;
}

/* Firmware-Formel FUN_02752a08 (Rohliste -> Q-Record), u32-Arithmetik wie im Original */
static uint32_t q_of(uint32_t v, uint32_t qd, uint32_t fd)
{
    return udiv32(v * qd + (fd >> 1) + 0x80u, fd << 8);
}

#if EYE2_SRC == 1
/* L1-Clean+Invalidate genau des Bereichs, den eye_refine lesen kann (ROI + Fein-Rand 2c+2), nur Zeilen ab
 * buf: eine 32-B-Zeile, die vor buf beginnt, wird nie angefasst (fremde Daten; betrifft nur y=0/voff=0/xa<32,
 * dort ggf. veraltete Pixel, FdGetFrame cleant L1 ohnehin vorher). */
static void inval_roi(uint32_t buf, uint32_t img, uint32_t stride, int32_t W, int32_t H, const e2_box *b)
{
    int32_t E = b->bw > b->bh ? b->bw : b->bh;
    int32_t c = (E * E2P.cell_q8 + 128) >> 8;
    if (c < 1) c = 1;
    if (c > E2P.cmax) c = E2P.cmax;
    int32_t RW = E2P.gw * c, RH = E2P.gh * c;
    if (RW > W || RH > H) return;                           /* eye_refine liest dann nichts */
    int32_t x0 = (2 * b->bx + b->bw - RW) >> 1, y0 = (2 * b->by + b->bh - RH) >> 1;
    if (x0 < 0) x0 = 0;
    if (x0 > W - RW) x0 = W - RW;
    if (y0 < 0) y0 = 0;
    if (y0 > H - RH) y0 = H - RH;
    int32_t m = 2 * c + 2;
    int32_t xa = x0 - m, xb = x0 + RW + m, ya = y0 - m, yb = y0 + RH + m;
    if (xa < 0) xa = 0;
    if (xb > W) xb = W;
    if (ya < 0) ya = 0;
    if (yb > H) yb = H;
    for (int32_t y = ya; y < yb; y++) {
        uint32_t a = img + (uint32_t)y * stride + (uint32_t)xa;
        uint32_t e = a + (uint32_t)(xb - xa);
        uint32_t a0 = a & ~31u;
        if (a0 < buf) a0 += 32u;
        if (e > a0) fw_dc_inval(a0, e - a0);
    }
}
#endif

/*
 * Messung: Rueckgabe Grund; bei R_OK *dx,*dy = Versatz der Pupillenmitte relativ zur AHFD-Augenmitte in
 * E/256 je Achse (E = Augenbox-Kante im Bild).
 */
static int measure(const e2_ctx *c, uint32_t sel, int32_t *dx, int32_t *dy)
{
    uint32_t lvs = c->lvs;
    uint32_t fds = RD32(lvs + 0x9740u);
    if (!ptr_ok(fds, 0x100)) return R_SRC;
    uint32_t fdW = RD16(fds + 0x30), fdH = RD16(fds + 0x32), W = RD16(fds + 0x34), H = RD16(fds + 0x36);
    uint32_t hd = RD8(fds + 0x38), vd = RD8(fds + 0x39);
    uint32_t offX = RD32(fds + 0x3c), offY = RD32(fds + 0x40), cW = RD32(fds + 0x44), cH = RD32(fds + 0x48);
    uint32_t QW = RD16(fds + 0x64), QH = RD16(fds + 0x66);
    if (fdW != RD16(fds + 0xb8) || fdH != RD16(fds + 0xba)) return R_GEO;
    if (fdW < 32 || fdW > 480 || fdH < 16 || fdH > 480 || QW == 0 || QW > 8192 || QH == 0 || QH > 8192)
        return R_GEO;
#if EYE2_SRC == 1
    if (W < 64 || W > 8192 || H < 64 || H > 8192 || hd < 1 || hd > 63 || vd < 1 || vd > 63) return R_GEO;
    if (cW < 2 || cH < 2 || cW > 4096 || cH > 4096 || offX > 4096 || offY > 4096) return R_GEO;
    if ((offX + cW) * hd > W || (offY + cH) * vd > H) return R_GEO;
#else
    (void)W; (void)H;
    if (fdW & 7u) return R_GEO;
#endif
    /* Rohliste (FDLS, 0x60 B je Gesicht) und Konsistenz mit dem Q-Record dieses Durchlaufs */
    uint32_t fdls = RD32(fds + 0x20);
    if (!ptr_ok(fdls, 0x30)) return R_SRC;
    uint32_t cnt = RD32(fdls + 0x28);
    if (cnt > 16 || c->midx >= cnt || sel > 1) return R_KON;
    uint32_t raw = RD32(fds + 0x4c);
    if (!ptr_ok(raw, 16 * 0x60)) return R_SRC;
    uint32_t e = raw + c->midx * 0x60u;
    if (RD32(e + 0x4c) != RD32(c->rec + 0x14)) return R_KON;              /* Track-ID */
    uint32_t er = e + (sel ? 0x10u : 0x20u), qr = c->rec + (sel ? 0x2cu : 0x1cu);
    int32_t x8 = (int32_t)RD32(er), y8 = (int32_t)RD32(er + 4);
    uint32_t w8 = RD32(er + 8), h8 = RD32(er + 12);
    if (q_of(x8 < 0 ? 0u : (uint32_t)x8, QW, fdW) != RD32(qr) ||
        q_of(y8 < 0 ? 0u : (uint32_t)y8, QH, fdH) != RD32(qr + 4) ||
        q_of(w8, QW, fdW) != RD32(qr + 8) || q_of(h8, QH, fdH) != RD32(qr + 12))
        return R_KON;
    if (w8 == 0 || h8 == 0 || w8 > 480u * 256u || h8 > 480u * 256u ||
        x8 < -(480 * 256) || x8 > 480 * 256 || y8 < -(480 * 256) || y8 > 480 * 256)
        return R_KON;

    e2_box b;
    int32_t cx8, cy8, sx8, sy8;
    if (!map_axis(x8, w8, fdW, hd, offX, cW, &cx8, &sx8) || !map_axis(y8, h8, fdH, vd, offY, cH, &cy8, &sy8))
        return R_SML;
    mk_box(cx8, cy8, sx8, sy8, &b);
    if ((b.bw > b.bh ? b.bw : b.bh) < EYE2_EMIN) return R_SML;

    uint8_t work[20 * 14];
    int32_t out[4];
    int ok;
#if EYE2_SRC == 1
    /* Hauptframe-Deskriptor P und Ring */
    uint32_t P = RD32(lvs + 0x94e0u);
    if (!ptr_ok(P, 0x110)) return R_SRC;
    if (RD16(P + 6) != W || RD16(P + 8) != H || RD16(P + 0xfc) != W || RD16(P + 0xfe) != H) return R_GEO;
    if (RD8(P + 0x108) != 0 || RD8(P + 0xe) != 2) return R_GEO;
    uint32_t stride = RD16(P + 0xa), bh = RD16(P + 0xc);
    if (stride < W || bh < H || stride > 8192) return R_GEO;
    uint32_t voff = (bh - H) >> 1;
    uint32_t mode = RD8(lvs + 0x9d7cu);
    if (mode == 0x19 || mode == 0x1a) voff = RD16(lvs + 0xd262u);
    if (voff > 8192) return R_GEO;                    /* (voff+H)*stride <= 16384*8192 < 2^28: kein u32-Ueberlauf */
    uint32_t plane = RD32(lvs + 0x9ba4u);
    if (plane == 0 || plane > 0x1790u * 0xFA0u || (voff + H) * stride + 64u > plane) return R_GEO;
    if (RD16(lvs + 0x94eeu) > 1) return R_RNG;                            /* Ring steht (0x9b18 nie gesetzt) */
    uint32_t t0, t1;
    /* Fixrunde fd3 (review_fd3_producer N1): Zeitstempel VOR dem Lesen von i0 -> eine Verdraengung zwischen
     * i0-Lesen und Zeitstempel zaehlt mit (sonst koennten 4 Weiterschaltungen = Aliasing mod 4 unbemerkt bleiben) */
    if (!otm_ms(&t0)) return R_TIM;
    uint32_t i0 = RD32(lvs + 0x9b10u);
    if (i0 > 3) return R_RNG;
    uint32_t slot = lvs + 0x9b00u + 4u * i0;
    uint32_t buf = RD32(slot);
    if (!ptr_ok(buf, plane)) return R_SRC;
    uint32_t img = buf + voff * stride;
    inval_roi(buf, img, stride, (int32_t)W, (int32_t)H, &b);
    ok = eye_refine((const uint8_t *)(uintptr_t)img, (int)stride, (int)W, (int)H, b.bx, b.by, b.bw, b.bh,
                    out, work, &E2P);
    __asm__ volatile("dmb sy" ::: "memory");
    uint32_t i1 = RD32(lvs + 0x9b10u), buf1 = RD32(slot);
    /* Puffer i0 wird erst nach der 2. Weiterschaltung (0x9b14 == i0) Ziel der Pipeline: gueltig nur bei
     * hoechstens 1 Weiterschaltung; >= 4 (Aliasing mod 4) schliesst die Zeitgrenze aus. */
    if (i1 > 3 || ((i1 - i0) & 3u) > 1 || buf1 != buf) return R_RNG;
    if (!otm_ms(&t1)) return R_TIM;
    if (t1 - t0 > EYE2_TMAX_MS) return R_TIM;
#else
    uint32_t sl = RD32(0x4041E8B8u);
    if (!ptr_ok(sl, 4)) return R_SRC;
    uint32_t desc = RD32(sl);
    uint32_t k = desc - 0x404A7980u;
    if (k != 0 && k != 0x30 && k != 0x60 && k != 0x90) return R_SRC;
    if (RD32(desc) != 0x30) return R_SRC;
    uint32_t img = RD32(desc + 4);
    if (!ptr_ok(img, fdW * fdH)) return R_SRC;
    ok = eye_refine((const uint8_t *)(uintptr_t)img, (int)fdW, (int)fdW, (int)fdH, b.bx, b.by, b.bw, b.bh,
                    out, work, &E2P);
#endif
    if (!ok)
        return out[3] == EYE2_LOWCONF ? R_CON : R_BOX;
    int32_t ddx = sdiv32((out[0] - b.cxq4) * 4096, b.sx8);
    int32_t ddy = sdiv32((out[1] - b.cyq4) * 4096, b.sy8);
    if (ddx > EYE2_DMAX || ddx < -EYE2_DMAX || ddy > EYE2_DMAX || ddy < -EYE2_DMAX) return R_PLA;
    *dx = ddx;
    *dy = ddy;
    return R_OK;
}

static int32_t lo16(uint32_t w) { return (int32_t)(int16_t)(w & 0xFFFFu); }
static int32_t hi16(uint32_t w) { return (int32_t)(int16_t)(w >> 16); }
static uint32_t pk16(int32_t a, int32_t b) { return ((uint32_t)a & 0xFFFFu) | ((uint32_t)b << 16); }
static int32_t iabs(int32_t v) { return v < 0 ? -v : v; }

__attribute__((section(".text.eye2_step")))
void eye2_step(e2_ctx *c)
{
    uint32_t t_start = 0;
    int t_ok = otm_ms(&t_start);
    uint32_t S = c->lvs + OFF_EYE2S, D = c->lvs + OFF_EYE2D;
    uint32_t sel = c->ctrl & 0xFFu;
    int fresh = ((c->ctrl >> 24) & 1u) == 0;

    /* ---- Zustand EYE2S (Pruefwort; Muell/0 -> Neustart) ---- */
    uint32_t so = RD32(S + 4), sp = RD32(S + 8), fl = RD32(S + 12);
    if (RD32(S) != (so ^ sp ^ fl ^ EYE2_MAGIC_S) || ((fl >> 16) & 0xFFu) != sel || (fl & 0xFF0000FCu))
        fresh = 1;
    if (fresh) { so = 0; sp = 0; fl = 0; }
    int32_t ox = lo16(so), oy = hi16(so), px = lo16(sp), py = hi16(sp);
    uint32_t have_o = fl & 1u, have_p = (fl >> 1) & 1u, miss = (fl >> 8) & 0xFFu;

    int32_t dx = 0, dy = 0;
    int r = measure(c, sel, &dx, &dy);

    /* ---- zeitliche Logik (notes/eye2_algorithm.md 5) ---- */
    if (r == R_OK) {
        miss = 0;
        int near_p = have_p && iabs(dx - px) < EYE2_CONFIRM && iabs(dy - py) < EYE2_CONFIRM;
        if (!have_o) {
            if (near_p) { ox = dx; oy = dy; have_o = 1; }
        } else if (iabs(dx - ox) > EYE2_JUMP || iabs(dy - oy) > EYE2_JUMP) {
            if (near_p) { ox = dx; oy = dy; }
        } else {
            ox = dx; oy = dy;
        }
        px = dx; py = dy; have_p = 1;
    } else {
        have_p = 0;
        if (have_o) {
            if (miss < 255) miss++;
            if (miss >= EYE2_DROP) { ox = 0; oy = 0; have_o = 0; miss = 0; }
            else if (miss > EYE2_HOLD) { ox -= ox >> 2; oy -= oy >> 2; }
        } else {
            miss = 0;
        }
    }
    if (!have_o) { ox = 0; oy = 0; }

    /* ---- anwenden: d720 = o * Augenbox(720) / 256, Augenbox nach FUN_026639a0 size() ---- */
    if (have_o && c->wq != 0 && c->hq != 0) {
        uint32_t qr = c->rec + (sel ? 0x2cu : 0x1cu);
        uint32_t aH = RD16(c->pfds + 6), aV = RD16(c->pfds + 8);
        uint32_t bw = udiv32(RD32(qr + 8) * udiv32(aH * c->wb, 1000u) + (c->wq >> 1), c->wq);
        uint32_t bh = udiv32(RD32(qr + 12) * udiv32(aV * c->hb, 1000u) + (c->hq >> 1), c->hq);
        if (bw > 720) bw = 720;
        if (bh > 720) bh = 720;
        int32_t nx = c->ex + ((ox * (int32_t)bw + 128) >> 8);
        int32_t ny = c->ey + ((oy * (int32_t)bh + 128) >> 8);
        if (nx < 0) nx = 0;
        if (nx > 2047) nx = 2047;
        if (ny < 0) ny = 0;
        if (ny > 2047) ny = 2047;
        c->ex = nx;
        c->ey = ny;
    }

    fl = have_o | have_p << 1 | miss << 8 | sel << 16;
    so = pk16(ox, oy);
    sp = pk16(px, py);
    WR32(S + 4, so);
    WR32(S + 8, sp);
    WR32(S + 12, fl);
    WR32(S, so ^ sp ^ fl ^ EYE2_MAGIC_S);                                 /* Pruefwort zuletzt */

    /* ---- Diagnose EYE2D: benutzt/verworfen (mod 100), Grund, t_max/t_last (ms) ---- */
    uint32_t d1 = RD32(D + 4), d2 = RD32(D + 8);
    if (RD32(D) != (d1 ^ d2 ^ EYE2_MAGIC_D) || (d1 & 0xFFFFu) > 99 || (d1 >> 16) > 99) { d1 = 0; d2 = 0; }
    uint32_t used = d1 & 0xFFFFu, rej = d1 >> 16, tmax = (d2 >> 8) & 0xFFu, tlast = (d2 >> 16) & 0xFFu;
    if (tmax > 15) tmax = 0;
    if (r == R_OK) { if (++used >= 100) used = 0; }
    else { if (++rej >= 100) rej = 0; }
    uint32_t t_end;
    if (t_ok && otm_ms(&t_end)) {
        uint32_t dt = t_end - t_start;
        tlast = dt > 255 ? 255 : dt;
        if (dt > tmax) tmax = dt > 15 ? 15 : dt;
    }
    d1 = used | rej << 16;
    d2 = (uint32_t)r | tmax << 8 | tlast << 16;
    WR32(D + 4, d1);
    WR32(D + 8, d2);
    WR32(D, d1 ^ d2 ^ EYE2_MAGIC_D);
}
