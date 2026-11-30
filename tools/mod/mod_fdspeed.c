/*
 * mod_fdspeed.c — GUI-Present billiger: Ersatz der CLUT-Wandlung FUN_02594F3C (8-bit-Leinwand -> 32-bit-Ebene,
 * dst[i] = *pal[src[i]] fuer i < w*h, Palette = Zeigertabelle dm+0x3A8). Ergebnis bitidentisch zum Original.
 *   A' (inhaltsbasiert): eigene 8-bit-Schattenkopie S der Leinwand + "zuletzt geaendert"-Generation LC je 32-px-Block;
 *     je Zielpuffer (bis 4) wird nur gewandelt, was sich seit dessen letztem Stand geaendert hat. NUR wenn
 *     (1) Live View aktiv (lv_active), (2) gegatet (HPGATE, inkrementelles Present FUN_026FF874, GUI-Task),
 *     (3) Zustand vorhanden, (4) Quelle == Leinwand der Ebene 2 ([dm+0xBC] = Speicher des Deskriptors dm+0xB4),
 *     (5) Eingaben plausibel.
 *   Sonst: das ORIGINAL FUN_02594F3C mit unveraenderten Argumenten (clut_stub springt mit r0..r3/lr/sp wie an der Stelle
 *     hinein). Ausserhalb des LV (Start, Menue, Sucher, Wiedergabe) also exakt der Originalweg; geschrieben wird dann
 *     (nur wenn ein Zustand existiert) das Ziel-Eintrag-Loeschen bzw. nach >= 300 ms ohne LV einmal lv_valid = 0, epoch++.
 *
 * Sprungtabelle @0x02B4A000 (Hooks, ARM, je ein `bl` ersetzt):
 *   +0x0 b clut_stub  HCLUT  0x025954B0 in FUN_02595354: bl 0x02594F3C (r0 gfx, r1 src, r2 dst, r3 w, [sp] h)
 *   +0x4 b gate_stub  HPGATE 0x026FFAC8 in FUN_026FF874: bl 0x0270F2D0 (5 Argumente, 5. auf dem Stapel)
 *
 * Zustand: einmal fw_malloc (Pool 4, TMO_POL) im GUI-Task beim ersten gegateten Present MIT aktivem LV.
 * Schreiber: Zustand nur der gegatete LV-Pfad (GUI-Task, im Present-Mutex dm+0x34); ungegatete Aufrufer im LV schreiben nur
 * epoch++ und ihren Zaehler.
 * Freistehend: kein .data/.bss, kein VFP/NEON, keine Division, kein Kernelaufruf ausser dem einmaligen fw_malloc.
 */
/*
 * FDS_SOLO (Stufe 2.76, oeffentliche Fassung, Blob FDSO): eigenstaendig, ohne Messblock.
 *   Merker 0x40409534 (1 Byte, .data-Init 0x44 bei JEDEM Start; tote alte RAM-Tab-Liste 2, nur solange TABP/TABPD drin
 *   sind) = Status dieses Einschaltens: 0x44 noch nichts, 0xA0 Anker angelegt, 0xA5 Zustand da, 0xE1..0xE7 malloc-
 *   Fehlversuche, 0xEF aufgegeben.
 *   Anker 0x40409480..0x4040949F (32 B am Ende der NOINIT-Luecke 0x403094B0..0x404094AF, statisch ohne Verweise):
 *   +0 "FDSA", +4 Zeiger, +8 ~Zeiger, +0xC ms des letzten malloc-Versuchs, +0x10 LV-Zaehler bei der letzten Probe,
 *   +0x14 ms der letzten Probe, +0x18 ms der letzten beobachteten Zaehler-Aenderung, +0x1C 0.
 *   Angelegt beim ersten gegateten Present dieses Einschaltens (GUI-Task, nicht im USR-Modus); ein Anker aus dem vorigen
 *   Einschalten wird nie benutzt (Merker ist dann wieder 0x44).
 *   LV aktiv: der LV-Iterationszaehler *(0x4041DB28+0x44) (++ je LV-Bild, 0x026739BC) hat sich innerhalb von LV_MS
 *   geaendert. Probe (Schreiben) nur in fds_gate_on (GUI-Task); fds_clut liest nur.
 */
#include <stdint.h>

extern uint32_t fw_malloc(uint32_t dummy, uint32_t size, uint32_t kind); /* 0x0270C56C, Pool 4, TMO_POL, 0 = Fehler */
extern uint32_t fw_dm(void);                                             /* 0x0270DE4C, dm-Singleton */
/* fw_clut 0x02594F3C (Original) wird nur aus clut_stub per `b` angesprungen */

#define K_OTM        0x403081E0u
#define LV_MS        200u             /* "LV aktiv": juengste Aktivitaet hoechstens so alt */
#define LV_OFF_MS    300u             /* LV-Ende-Markierung (epoch++) erst nach so langer Zeit ohne LV */
#define MARK         0x40409534u
#define MARK_BOOT    0x44u            /* .data-Init bei jedem Start */
#define MARK_LIVE    0xA0u            /* Anker angelegt, noch kein Zustand */
#define ANC          0x40409480u
#define ANC_SIZE     0x20u
#define ANC_MAGIC    0x41534446u      /* "FDSA" */
#define A_P          0x04u
#define A_NP         0x08u
#define A_TRY        0x0Cu
#define A_LVC        0x10u
#define A_LVS        0x14u
#define A_LVT        0x18u
#define LVCNT        (0x4041DB28u + 0x44u)
#define WR8(a, v)    (*(volatile uint8_t *)(uintptr_t)(a) = (uint8_t)(v))

#define DM_PAL       0x3A8u           /* FUN_025975BC: add r0, r0, #0x3a8 */
#define DM_CANVAS    0xBCu            /* dm+0xB4 = Deskriptor der Ebene-2-Leinwand, +8 = Speicher */
#define FDS_MAGIC    0x31534446u      /* "FDS1" */
#define FDS_LAYOUT   3u
#define ST_OK        0xA5u
#define ST_TRY0      0xE0u
#define ST_GIVEUP    0xEFu
#define TRIES        8u
#define RETRY_MS     1000u
#define GATE_WIN     0x800u           /* gate_sp - sp: gleicher Stapel (Present-Kette ~0x150 B tief) */
#define NPIX_MAX     (720u * 480u)
#define NB_MAX       (NPIX_MAX / 32u)
#define NENT         4u
#define PERIOD       32u              /* nach 32 Diff-Wandlungen je Puffer eine volle */
#define GEN_LIMIT    0xFF00u          /* LC ist u16 */
#define NCAN         64u
#define DRAM_LO      0x40000000u
#define DRAM_HI      0xC0000000u
#define MODE_USR     0x10u

/* Gruende fuer volle Wandlung (A') */
#define W_INIT    0u
#define W_SRC     1u                  /* Leinwand-Speicher/-Groesse geaendert */
#define W_GENWRAP 2u
#define W_EPOCH   3u
#define W_PAL     4u
#define W_NEWDST  5u
#define W_PERIOD  6u
#define W_CANARY  7u
#define W_ENTPV   8u
#define W_NONE    0xFFu

#define RD32(a)    (*(volatile const uint32_t *)(uintptr_t)(a))
#define RD8(a)     ((uint32_t)*(volatile const uint8_t *)(uintptr_t)(a))
#define WR32(a, v) (*(volatile uint32_t *)(uintptr_t)(a) = (uint32_t)(v))
#define BARRIER()  __asm__ volatile("" ::: "memory")

typedef struct {
    uint32_t dst, n, gen, pv;         /* Zielpuffer, Pixelzahl, Stand (Generation), Paletten-Version */
    uint32_t ndiff, nfull, ndiff_tot, res;
} fds_ent;

typedef struct {
    uint32_t magic, self, size, layout;                 /* 0x00 */
    uint32_t gate_sp, gate_tcb, epoch, epoch_seen;      /* 0x10 */
    uint32_t s_valid, s_src, s_n, gen;                  /* 0x20 */
    uint32_t pv, lv_valid, t_init, rr;                  /* 0x30 lv_valid: A' lief seit dem letzten LV-Ende */
    fds_ent  ent[NENT];                                 /* 0x40 */
    uint32_t n_gate, n_clut, n_gated, n_ungated;        /* 0xC0 */
    uint32_t n_other, n_implaus, n_badpal, n_usr;       /* 0xD0 gegatet: andere Quelle / unplausibel / Palette */
    uint32_t n_full, n_diff, blk_conv, blk_ch;          /* 0xE0 blk_conv: gewandelte Bloecke in Diff-Wandlungen */
    uint32_t why[12];                                   /* 0xF0 volle Wandlungen je Grund W_* */
    uint32_t cyc_full256, cyc_diff256, cyc_full_max, cyc_diff_max; /* 0x120 Zyklen (CCNT) je A'-Wandlung */
    uint32_t cyc_last, last_kind, last_conv, last_ch;   /* 0x130 last_kind: 0 diff / 1 voll | Grund << 8 */
    uint32_t n_lvoff, nb, dm, lv_last;                  /* 0x140 n_lvoff: LV-Enden (>= 300 ms); lv_last: ms zuletzt LV */
    uint32_t n_lvgap;                                   /* 0x150 Originalwandlungen in kurzen Nicht-LV-Luecken */
    uint32_t res[43];                                   /* 0x154 */
    uint32_t F[256];                                    /* 0x200 flache Palette dieser Wandlung */
    uint32_t P[256];                                    /* 0x600 flache Palette der letzten A'-Wandlung */
    uint16_t LC[NB_MAX];                                /* 0xA00 Generation der letzten Aenderung je Block */
    uint8_t  pad[0x20];
    uint8_t  S[NPIX_MAX];                               /* 0x5E80 Schattenkopie der Leinwand */
} fds_st;

#define ST_SIZE ((uint32_t)sizeof(fds_st))
#define ST_HDR  0x5E80u

_Static_assert(sizeof(fds_ent) == 0x20, "fds_ent");
_Static_assert(__builtin_offsetof(fds_st, n_gate) == 0xC0, "n_gate");
_Static_assert(__builtin_offsetof(fds_st, why) == 0xF0, "why");
_Static_assert(__builtin_offsetof(fds_st, cyc_full256) == 0x120, "cyc");
_Static_assert(__builtin_offsetof(fds_st, F) == 0x200, "F");
_Static_assert(__builtin_offsetof(fds_st, LC) == 0xA00, "LC");
_Static_assert(__builtin_offsetof(fds_st, S) == ST_HDR, "S");
_Static_assert(sizeof(fds_st) == 0x5A480u, "size");

int fds_clut(uint32_t gfx, const uint8_t *src, uint32_t *dst, uint32_t w, uint32_t h);
fds_st *fds_gate_on(uint32_t sp);
void fds_gate_off(fds_st *st);

static inline uint32_t cpu_mode(void)
{
    uint32_t r;
    __asm__ volatile("mrs %0, cpsr" : "=r"(r));
    return r & 0x1Fu;
}

static inline uint32_t ccnt(void)
{
    uint32_t r;
    __asm__ volatile("mrc p15, 0, %0, c9, c13, 0" : "=r"(r));
    return r;
}

static inline uint32_t percpu(void)
{
    uint32_t r;
    __asm__ volatile("mrc p15, 0, %0, c13, c0, 4" : "=r"(r));
    return r;
}

static inline uint32_t cur_sp(void)
{
    uint32_t r;
    __asm__ volatile("mov %0, sp" : "=r"(r));
    return r;
}

static int ptr_ok(uint32_t p, uint32_t span)
{
    return (p & 3u) == 0 && p >= 0x40080000u && p < DRAM_HI && span <= DRAM_HI - p;
}

/* [a, a+len) liegt im DRAM ohne Ueberlauf */
static int dram_ok(uint32_t a, uint32_t len)
{
    return a >= DRAM_LO && a < DRAM_HI && len <= DRAM_HI - a;
}

static int overlap(uint32_t a, uint32_t al, uint32_t b, uint32_t bl)
{
    return a < b + bl && b < a + al;
}

static uint32_t cur_tcb(void)             /* nur ausserhalb des USR-Modus aufrufen */
{
    uint32_t p = percpu();
    return ptr_ok(p, 4) ? RD32(p) : 0;
}

/* Anker dieses Einschaltens oder 0 (Merker 0xA0/0xA5/0xE1..0xEF und Magic) */
static uint32_t fdp_get(void)
{
    uint32_t m = RD8(MARK);
    if (m != MARK_LIVE && m != ST_OK && !(m > ST_TRY0 && m <= ST_GIVEUP))
        return 0;
    if (RD32(ANC) != ANC_MAGIC)
        return 0;
    return ANC;
}

/* einmal je Einschalten (Merker == .data-Init 0x44): Anker anlegen; nur GUI-Task (fds_gate_on, nicht USR) */
static void anc_boot(void)
{
    if (RD8(MARK) != MARK_BOOT)
        return;
    uint32_t now = RD32(K_OTM);
    WR32(ANC + A_P, 0);
    WR32(ANC + A_NP, 0);
    WR32(ANC + A_TRY, 0);
    WR32(ANC + A_LVC, RD32(LVCNT));
    WR32(ANC + A_LVS, now);
    WR32(ANC + A_LVT, now - LV_MS - 1u);       /* noch keine Aenderung gesehen */
    WR32(ANC + 0x1Cu, 0);
    BARRIER();
    WR32(ANC, ANC_MAGIC);
    __asm__ volatile("dmb" ::: "memory");
    WR8(MARK, MARK_LIVE);
}

static fds_st *st_from(uint32_t f)
{
    if (RD8(MARK) != ST_OK)
        return 0;
    uint32_t q = RD32(f + A_P);
    if ((q ^ RD32(f + A_NP)) != 0xFFFFFFFFu || !ptr_ok(q, ST_SIZE))
        return 0;
    fds_st *st = (fds_st *)(uintptr_t)q;
    if (st->magic != FDS_MAGIC || st->self != q || st->size != ST_SIZE)
        return 0;
    return st;
}

/* LV-Zaehler-Probe (nur fds_gate_on, GUI-Task): Aenderung seit der letzten Probe -> Zeitpunkt merken, aber nur wenn die
 * letzte Probe hoechstens LV_MS alt ist (sonst ist unbekannt, wann sich der Zaehler geaendert hat) */
static void lv_sample(uint32_t f)
{
    uint32_t now = RD32(K_OTM), c = RD32(LVCNT);
    if (c != RD32(f + A_LVC)) {
        if (now - RD32(f + A_LVS) <= LV_MS)
            WR32(f + A_LVT, now);
        WR32(f + A_LVC, c);
    }
    WR32(f + A_LVS, now);
}

/* Live View aktiv? LV-Iterationszaehler innerhalb von LV_MS geaendert (rein lesend). Zweifel -> 0. */
static int lv_active(uint32_t f)
{
    uint32_t now = RD32(K_OTM);
    if (RD32(LVCNT) != RD32(f + A_LVC))
        return now - RD32(f + A_LVS) <= LV_MS;
    return now - RD32(f + A_LVT) <= LV_MS;
}

/* einmalige Anlage im GUI-Task (aus GATE, vor dem Present); Fehlschlag: alle >= 1 s neu, hoechstens 8 Versuche */
static fds_st *st_init(uint32_t f)
{
    uint32_t s = RD8(MARK);
    uint32_t tries = (s > ST_TRY0 && s < ST_TRY0 + TRIES) ? s - ST_TRY0 : 0;
    if (s != MARK_LIVE && !tries)             /* ST_OK mit kaputtem Zeiger, ST_GIVEUP oder unbekannt: nie wieder */
        return 0;
    uint32_t now = RD32(K_OTM);
    if (tries && now - RD32(f + A_TRY) < RETRY_MS)
        return 0;
    WR32(f + A_TRY, now);
    uint32_t p = fw_malloc(0, ST_SIZE, 0);
    if (!ptr_ok(p, ST_SIZE) || overlap(p, ST_SIZE, f, ANC_SIZE) || overlap(p, ST_SIZE, MARK, 1u)) {
        WR8(MARK, (p || tries + 1u >= TRIES) ? ST_GIVEUP : ST_TRY0 + tries + 1u);
        return 0;
    }
    for (uint32_t o = 0; o < ST_HDR; o += 4u)  /* Kopf, F, P, LC; S bleibt (s_valid = 0) */
        WR32(p + o, 0);
    fds_st *st = (fds_st *)(uintptr_t)p;
    st->self = p;
    st->size = ST_SIZE;
    st->layout = FDS_LAYOUT;
    st->t_init = now;
    BARRIER();
    st->magic = FDS_MAGIC;
    WR32(f + A_P, p);
    WR32(f + A_NP, ~p);
    __asm__ volatile("dmb" ::: "memory");
    WR8(MARK, ST_OK);
    return st;
}

/* GATE (GUI-Task, vor FUN_0270F2D0): sp = sp an der Hook-Stelle */
fds_st *fds_gate_on(uint32_t sp)
{
    if (cpu_mode() == MODE_USR)
        return 0;
    anc_boot();
    uint32_t f = fdp_get();
    if (!f)
        return 0;
    lv_sample(f);
    if (!f || !lv_active(f))                  /* ausserhalb LV: nichts tun, kein malloc */
        return 0;
    fds_st *st = st_from(f);
    if (!st && !(st = st_init(f)))
        return 0;
    st->gate_tcb = cur_tcb();
    BARRIER();
    st->gate_sp = sp;
    st->n_gate++;
    return st;
}

void fds_gate_off(fds_st *st)
{
    if (st)
        st->gate_sp = 0;
}

/* ---------------------------------------------------------------------------------------------------------------- */
/* Wandlungen */

/* 32 px aus der flachen Palette F */
static inline __attribute__((always_inline)) void conv32(const uint32_t *restrict F, const uint32_t *restrict s, uint32_t *restrict d)
{
    for (uint32_t k = 0; k < 8u; k++) {
        uint32_t v = s[k];
        uint32_t d0 = F[v & 255u], d1 = F[(v >> 8) & 255u], d2 = F[(v >> 16) & 255u], d3 = F[v >> 24];
        d[0] = d0; d[1] = d1; d[2] = d2; d[3] = d3;
        d += 4;
    }
}

static void conv_f(const uint32_t *F, const uint8_t *src, uint32_t *dst, uint32_t n)
{
    const uint32_t *s = (const uint32_t *)(uintptr_t)src;
    uint32_t nb = n >> 5;
    for (uint32_t b = 0; b < nb; b++) {
        __builtin_prefetch(s + 32);
        conv32(F, s, dst);
        s += 8;
        dst += 32;
    }
    const uint8_t *t = (const uint8_t *)s;
    for (uint32_t i = 0; i < (n & 31u); i++)
        dst[i] = F[t[i]];
}

static int pal_ptr_ok(uint32_t p)
{
    return (p & 3u) == 0 && ((p >= 0x02000000u && p < 0x03000000u) || (p >= DRAM_LO && p < DRAM_HI - 4u));
}

/* F aus der Zeigertabelle; 0 = ein Zeiger unplausibel (dann nicht dereferenzieren) */
static int build_f(uint32_t *F, const uint32_t *pal)
{
    for (uint32_t i = 0; i < 256u; i++)
        if (!pal_ptr_ok(pal[i]))
            return 0;
    for (uint32_t i = 0; i < 256u; i++)
        F[i] = *(const uint32_t *)(uintptr_t)pal[i];
    return 1;
}

static void ent_clear(fds_st *st, fds_ent *keep)
{
    for (uint32_t i = 0; i < NENT; i++)
        if (&st->ent[i] != keep)
            st->ent[i].dst = st->ent[i].n = 0;
}

/* Eintraege, deren Puffer [dst, dst+4n) ueberlappt, ungueltig machen (ausser keep) */
static void ent_drop(fds_st *st, uint32_t dst, uint32_t n, fds_ent *keep)
{
    for (uint32_t i = 0; i < NENT; i++) {
        fds_ent *e = &st->ent[i];
        if (e != keep && e->n && overlap(e->dst, e->n * 4u, dst, n * 4u))
            e->dst = e->n = 0;
    }
}

/* Schatten mit der Quelle vergleichen; geaenderte Bloecke kopieren und LC = gn setzen. Rueckgabe: Zahl geaenderter.
 * Assembler (fds_scan unten): je 32-px-Block 2x ldm + 4x ldrd + 8 eor + 7 orr, ohne Verzweigung im Vergleich. */
uint32_t fds_scan(const uint32_t *s, uint32_t *sh, uint16_t *LC, uint32_t nb, uint32_t gn);

/* Bloecke mit LC > thr wandeln. Rueckgabe: Zahl gewandelter Bloecke */
static __attribute__((noinline)) uint32_t conv_sel(const uint32_t *F, const uint32_t *s, uint32_t *d, const uint16_t *LC,
                                                   uint32_t nb, uint32_t thr)
{
    uint32_t conv = 0;
    for (uint32_t b = 0; b < nb; b++) {
        if (LC[b] > thr) {
            conv32(F, s + 8u * b, d + 32u * b);
            conv++;
        }
    }
    return conv;
}

/* ---------------------------------------------------------------------------------------------------------------- */
/* A': gegatet, Zustand vorhanden, Eingaben plausibel. Rueckgabe 0 = nicht gewandelt (Aufrufer nimmt B). */
static int clut_a(fds_st *st, const uint8_t *src, uint32_t *dst, uint32_t n, const uint32_t *pal)
{
    uint32_t c0 = ccnt();
    uint32_t why = W_NONE;
    if (!build_f(st->F, pal)) {
        st->n_badpal++;
        return 0;
    }
    st->lv_valid = 1;
    uint32_t ep = *(volatile uint32_t *)&st->epoch;
    if (ep != st->epoch_seen) {
        st->epoch_seen = ep;
        ent_clear(st, 0);
        why = W_EPOCH;
    }
    uint32_t pd = 0;
    for (uint32_t i = 0; i < 256u; i++)
        pd |= st->F[i] ^ st->P[i];
    if (pd) {
        for (uint32_t i = 0; i < 256u; i++)
            st->P[i] = st->F[i];
        st->pv++;
        ent_clear(st, 0);
        why = W_PAL;
    }
    const uint32_t *F = st->F;
    uint32_t nb = n >> 5;
    uint32_t init = 0;
    if (!st->s_valid || st->gen >= GEN_LIMIT) {
        init = 1;
        why = st->s_valid ? W_GENWRAP : W_INIT;
    } else if ((uint32_t)(uintptr_t)src != st->s_src || n != st->s_n) {   /* Leinwand neu angelegt/andere Groesse */
        init = 1;
        why = W_SRC;
    }
    if (init) {
        st->s_valid = 0;
        ent_clear(st, 0);
        uint32_t *S = (uint32_t *)(uintptr_t)st->S;
        const uint32_t *s = (const uint32_t *)(uintptr_t)src;
        for (uint32_t i = 0; i < nb * 8u; i++)
            S[i] = s[i];
        for (uint32_t b = 0; b < nb; b++)
            st->LC[b] = 1;
        st->gen = 1;
        st->s_src = (uint32_t)(uintptr_t)src;
        st->s_n = n;
        st->nb = nb;
        st->s_valid = 1;
    }
    /* Ziel-Eintrag */
    fds_ent *e = 0;
    for (uint32_t i = 0; i < NENT; i++)
        if (st->ent[i].n == n && st->ent[i].dst == (uint32_t)(uintptr_t)dst)
            e = &st->ent[i];
    if (!e) {
        for (uint32_t i = 0; i < NENT && !e; i++)
            if (!st->ent[i].n)
                e = &st->ent[i];
        if (!e) {
            st->rr = (st->rr + 1u) & (NENT - 1u);
            e = &st->ent[st->rr];
        }
        e->dst = (uint32_t)(uintptr_t)dst;
        e->n = n;
        e->gen = 0;
        e->pv = st->pv;
        e->ndiff = e->nfull = e->ndiff_tot = 0;
        if (why == W_NONE)
            why = W_NEWDST;
    } else if (why == W_NONE) {
        if (e->pv != st->pv)
            why = W_ENTPV;
        else if (e->ndiff >= PERIOD)
            why = W_PERIOD;
    }
    uint32_t egen = e->gen;
    const uint8_t *S8 = st->S;
    /* Kanarien: in seit egen unveraenderten Bloecken muss das Ziel F[S] enthalten */
    if (why == W_NONE && nb) {
        for (uint32_t k = 0; k < NCAN; k++) {
            uint32_t b = (nb * k) >> 6;
            uint32_t p = (b << 5) + ((k * 13u) & 31u);
            if (st->LC[b] <= egen && dst[p] != F[S8[p]]) {
                why = W_CANARY;
                break;
            }
        }
    }
    uint32_t full = why != W_NONE || init;
    /* ein Durchlauf ueber alle Bloecke */
    uint32_t gn = st->gen + 1u, chn = 0, conv = 0;
    uint16_t *LC = st->LC;
    const uint32_t *s = (const uint32_t *)(uintptr_t)src;
    uint32_t *sh = (uint32_t *)(uintptr_t)st->S;
    uint32_t *d = dst;
    if (init) {
        conv_f(F, src, dst, nb << 5);
        conv = nb;
    } else {
        chn = fds_scan(s, sh, LC, nb, gn);         /* 1. Vergleich, Schatten + LC nachziehen */
        if (full) {                             /* 2. wandeln: alles bzw. seit egen geaenderte Bloecke */
            conv_f(F, src, dst, nb << 5);
            conv = nb;
        } else {
            conv = conv_sel(F, s, d, LC, nb, egen);
        }
        if (chn)
            st->gen = gn;
    }
    for (uint32_t i = nb << 5; i < n; i++)      /* Rest w*h % 32: immer */
        dst[i] = F[src[i]];
    e->gen = st->gen;
    e->pv = st->pv;
    if (full) {
        e->ndiff = 0;
        e->nfull++;
        st->n_full++;
        st->why[why < 12u ? why : 11u]++;
        if (why == W_CANARY)
            ent_clear(st, e);
    } else {
        e->ndiff++;
        e->ndiff_tot++;
        st->n_diff++;
        st->blk_conv += conv;
    }
    ent_drop(st, (uint32_t)(uintptr_t)dst, n, e);
    st->blk_ch += chn;
    uint32_t cyc = ccnt() - c0;
    st->cyc_last = cyc;
    st->last_kind = (full ? 1u : 0u) | ((full ? why : 0xFFu) << 8);
    st->last_conv = conv;
    st->last_ch = chn;
    if (full) {
        st->cyc_full256 += cyc >> 8;
        if (cyc > st->cyc_full_max) st->cyc_full_max = cyc;
    } else {
        st->cyc_diff256 += cyc >> 8;
        if (cyc > st->cyc_diff_max) st->cyc_diff_max = cyc;
    }
    return 1;
}

/* HCLUT (aus clut_stub): 1 = gewandelt (A'), 0 = clut_stub ruft das Original FUN_02594F3C mit unveraenderten Argumenten */
int fds_clut(uint32_t gfx, const uint8_t *src, uint32_t *dst, uint32_t w, uint32_t h)
{
    (void)gfx;
    uint32_t f = fdp_get();
    if (!f)
        return 0;                               /* Start/kein Anker: nur das Merker-Byte gelesen */
    fds_st *st = st_from(f);
    uint32_t n = w * h;
    if (!lv_active(f)) {
        if (st && st->lv_valid) {
            if (RD32(K_OTM) - st->lv_last >= LV_OFF_MS) {   /* LV-Ende: naechste LV-Phase beginnt voll */
                st->lv_valid = 0;
                st->epoch++;
                st->n_lvoff++;
            } else if (n) {                     /* kurze Luecke: nur das Ziel dieser Originalwandlung vergessen */
                st->n_lvgap++;
                uint32_t da = (uint32_t)(uintptr_t)dst;
                if (n <= 0x10000000u && da <= 0xFFFFFFFFu - 4u * n)
                    ent_drop(st, da, n, 0);
                else
                    ent_clear(st, 0);
            }
        }
        return 0;
    }
    if (!st)
        return 0;
    st->lv_last = RD32(K_OTM);
    if (n == 0)                                 /* Original schreibt nichts */
        return 0;
    st->n_clut++;
    if (cpu_mode() == MODE_USR) {
        st->n_usr++;
        st->n_ungated++;
        st->epoch++;
        return 0;
    }
    uint32_t sp = cur_sp();
    if (!(st->gate_sp != 0 && st->gate_sp - sp < GATE_WIN && st->gate_tcb == cur_tcb())) {
        st->n_ungated++;                        /* fremde Wandlung im LV (Vollaufbau, Testbild, andere Tasks) */
        st->epoch++;
        return 0;
    }
    st->n_gated++;
    uint32_t dm = fw_dm();
    st->dm = dm;
    uint32_t sa = (uint32_t)(uintptr_t)src, da = (uint32_t)(uintptr_t)dst, so = (uint32_t)(uintptr_t)st;
    int plaus = ((sa | da) & 3u) == 0 && w < 0x10000u && h < 0x10000u && n <= NPIX_MAX && dram_ok(sa, n) &&
                dram_ok(da, 4u * n) && !overlap(sa, n, da, 4u * n) && !overlap(sa, n, so, ST_SIZE) &&
                !overlap(da, 4u * n, so, ST_SIZE);
    if (sa != RD32(dm + DM_CANVAS))
        st->n_other++;                          /* z. B. HDMI-Zwischenleinwand, Ebene 1/4: nie A' */
    else if (!plaus)
        st->n_implaus++;
    else if (clut_a(st, src, dst, n, (const uint32_t *)(uintptr_t)(dm + DM_PAL)))
        return 1;
    /* Original wandelt gleich in dst: ueberlappende Eintraege sind danach unbekannt */
    if (n <= 0x10000000u && da <= 0xFFFFFFFFu - 4u * n)
        ent_drop(st, da, n, 0);
    else
        ent_clear(st, 0);
    return 0;
}

__asm__(".section .text.fds_entry,\"ax\",%progbits\n"
        ".arm\n"
        ".global fds_entry\n"
        "fds_entry:\n"
        "    b     clut_stub\n"
        "    b     gate_stub\n"
        "clut_stub:\n"
        "    push  {r0, r1, r2, r3, r4, lr}\n"
        "    ldr   r4, [sp, #24]\n"
        "    sub   sp, sp, #8\n"
        "    str   r4, [sp]\n"
        "    bl    fds_clut\n"
        "    add   sp, sp, #8\n"
        "    cmp   r0, #0\n"
        "    pop   {r0, r1, r2, r3, r4, lr}\n"
        "    bxne  lr\n"
        "    b     fw_clut\n"
        "gate_stub:\n"
        "    push  {r0, r1, r2, r3, r4, lr}\n"
        "    add   r0, sp, #24\n"
        "    bl    fds_gate_on\n"
        "    mov   r4, r0\n"
        "    ldr   ip, [sp, #24]\n"
        "    pop   {r0, r1, r2, r3}\n"
        "    sub   sp, sp, #8\n"
        "    str   ip, [sp]\n"
        "    bl    fw_present\n"
        "    add   sp, sp, #8\n"
        "    mov   r0, r4\n"
        "    bl    fds_gate_off\n"
        "    pop   {r4, pc}\n");

/* r0 s, r1 sh, r2 LC, r3 nb, [sp] gn -> r0 Zahl geaenderter Bloecke (s/sh 4-aligned; ldrd/ldm brauchen nur Wortausrichtung) */
__asm__(".section .text.fds_scan,\"ax\",%progbits\n"
        ".arm\n"
        ".global fds_scan\n"
        "fds_scan:\n"
        "    push  {r4, r5, r6, r7, r8, r9, r10, r11, ip, lr}\n"
        "    mov   ip, #0\n"
        "    add   r3, r2, r3, lsl #1\n"
        "    cmp   r2, r3\n"
        "    bhs   3f\n"
        "1:  pld   [r0, #128]\n"
        "    pld   [r1, #128]\n"
        "    ldm   r0, {r4, r5, r6, r7}\n"
        "    ldm   r1, {r8, r9, r10, r11}\n"
        "    eor   r4, r4, r8\n"
        "    eor   r5, r5, r9\n"
        "    eor   r6, r6, r10\n"
        "    eor   r7, r7, r11\n"
        "    orr   r4, r4, r5\n"
        "    orr   r6, r6, r7\n"
        "    orr   lr, r4, r6\n"
        "    ldrd  r4, r5, [r0, #16]\n"
        "    ldrd  r6, r7, [r0, #24]\n"
        "    ldrd  r8, r9, [r1, #16]\n"
        "    ldrd  r10, r11, [r1, #24]\n"
        "    eor   r4, r4, r8\n"
        "    eor   r5, r5, r9\n"
        "    eor   r6, r6, r10\n"
        "    eor   r7, r7, r11\n"
        "    orr   lr, lr, r4\n"
        "    orr   lr, lr, r5\n"
        "    orr   lr, lr, r6\n"
        "    orrs  lr, lr, r7\n"
        "    bne   2f\n"
        "    add   r0, r0, #32\n"
        "    add   r1, r1, #32\n"
        "    add   r2, r2, #2\n"
        "    cmp   r2, r3\n"
        "    blo   1b\n"
        "    b     3f\n"
        "2:  ldm   r0!, {r4, r5, r6, r7, r8, r9, r10, r11}\n"
        "    stm   r1!, {r4, r5, r6, r7, r8, r9, r10, r11}\n"
        "    ldr   lr, [sp, #40]\n"
        "    strh  lr, [r2], #2\n"
        "    add   ip, ip, #1\n"
        "    cmp   r2, r3\n"
        "    blo   1b\n"
        "3:  mov   r0, ip\n"
        "    pop   {r4, r5, r6, r7, r8, r9, r10, r11, ip, pc}\n");
