/*
 * hp_hooks.c — Stufe 1.76 (notes/stage_hpdiag.md): Halbdruck-Diagnose, Blob HPDC @0x02AA2000.
 *
 * Vier Hooks im LV-Screen-Code (keiner im Schalter-Handler FUN_02309258), jeder verlagert genau einen Befehl:
 *   +0x0  HDG2 0x02323480  (Down-Handler FUN_02323450, bisher `bl CAVED`): hp_down_c, dann weiter nach CAVED
 *   +0x4  HUP  0x023243BC  (Up-Handler FUN_023243b4, `ldrb r0,[r0,#0xf3]`): hp_up_c, dann der Originalbefehl
 *   +0x8  HTK  0x02318588  (Periodik FUN_0231857c, `bl 0x026da5e4`): hp_tick_c, dann weiter nach 0x026da5e4
 *   +0xc  HOP  0x02316E44  (FUN_02316a4c, `bl 0x026df03c`): Original rufen, Rueckgabe an hp_op_c, Rueckgabe durchreichen
 * Die Hooks aendern nichts am Verhalten: sie lesen Felder des Screens/Controllers, rufen nur die Getter, die der
 * jeweilige Firmware-Pfad selbst ruft (MF 0x026F6F1C, 0x026F3BA8, isOn 0x026FF660), tk_get_otm und einmal je
 * Einschalten malloc (TMO_POL). Geschrieben wird nur in den eigenen Block und lvs+0x83B0..0x83BB.
 * Keine Schleife ausser dem einmaligen Nullen des Blocks, kein Blockieren, kein Dateizugriff.
 * Freistehend: keine libc, .data/.bss leer, keine Floats, keine Division.
 *
 * Stufe 1.80 (notes/stage_hppoll.md, -DHP_POLL, Blob HPDC2 im selben Slot, Linkerskript hp_poll.ld): der Periodik-Hook
 * oeffnet/schliesst zusaetzlich pegelgesteuert. hp_tick_c entscheidet nur und liefert (op, Stufe) zurueck; den Aufruf
 * FUN_02316a4c(this, op, Stufe) macht die Huelle NACH der Rueckkehr von hp_tick_c (Stack am Aufruf = Hook-sp - 32, wie
 * beim Firmware-eigenen Aufruf FUN_0231857c -> FUN_02316eac -> FUN_02316a4c). Ohne -DHP_POLL entsteht bytegleich HPDC (1.76).
 *
 * Stufe 2.50 "hpfix" (notes/stage_hpfix.md, -DHP_FIX schliesst -DHP_POLL ein, Blob HPDC3 im selben Slot, Layout 3): die
 * op-Huelle ruft VOR dem Senden hp_op_pre. Fuehrt FUN_02316a4c gerade op4 aus (0x10f == 4, f0 == 4), in MF und mit S1
 * gehalten bzw. vor < 300 ms gehalten gesehen, setzt sie den Merker HP_PA_FLAG. Damit schliesst der Poll eine Halbdruck-Lupe
 * auch dann, wenn kein Poll sie bei gehaltenem S1 gesehen hat (kurzer Tipp; CAVE10 oeffnet in der Steuer-Task) und das Up
 * verloren ging. Ausserdem gibt hp_op_pre 0x10f/f0 vor dem Senden an hp_op_c weiter (op-Zaehlung). Ohne -DHP_FIX entstehen
 * HPDC und HPDC2 bytegleich wie bisher.
 */
#if defined(HP_FIX) && !defined(HP_POLL)
#define HP_POLL 1
#endif
#include <stdint.h>
#include "hp_layout.h"

#define DRAM_LO   0x40000000u
#define DRAM_HI   0xC0000000u   /* RAM liegt am Body auch oberhalb 0x80000000 (stage_fd3.md 16), ab 0xC0000000 MMIO */
#define MGR_GUARD 0x4041D9E8u
#define MGR_LVS   0x4048471Cu
#define LVS_VT    0x02A5EAE4u

extern int fw_get_otm(uint32_t *systim);
extern uint32_t fw_malloc(uint32_t dummy, uint32_t size, uint32_t kind);
extern uint32_t fw_is_af(uint32_t cam);
extern uint32_t fw_f3ba8(uint32_t cam);
extern uint32_t fw_ison(uint32_t id, uint32_t zero);
#ifdef HP_POLL
extern uint32_t fw_f71b4(uint32_t cam);            /* Lupenstufe aus Setting 0x93 (1..4), wie CAVE10 / Keyhandler 0x02323DE8 */
#endif

#define RD32(a) (*(volatile const uint32_t *)(uintptr_t)(a))
#define RD8(a)  ((uint32_t)*(volatile const uint8_t *)(uintptr_t)(a))
#define WR32(a, v) (*(volatile uint32_t *)(uintptr_t)(a) = (uint32_t)(v))

typedef struct {
    uint32_t ok;                                    /* HP_FL_THIS | HP_FL_CTRL | HP_FL_CAM */
    uint32_t f0, f3, b10f, b110, b113, b168, mov;
    uint32_t c8, c13, c11, c19, c14;
    uint32_t cam;
} hp_st;

#define HP_ALL (HP_FL_THIS | HP_FL_CTRL | HP_FL_CAM)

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

static void inc(uint32_t a)
{
    uint32_t v = RD32(a);
    if (v != 0xFFFFFFFFu)
        WR32(a, v + 1u);
}

/* Block suchen; create: einmal je Einschalten anlegen (hoechstens HP_TRIES Versuche). 0 = keiner. */
static uint32_t hp_get(int create)
{
    if (!(RD32(MGR_GUARD) & 1u))
        return 0;
    uint32_t lvs = RD32(MGR_LVS);
    if (lvs == 0 || !ptr_ok(lvs, 0xE000) || RD32(lvs) != LVS_VT)
        return 0;
    uint32_t p = RD32(lvs + HP_OFF_PTR), c = RD32(lvs + HP_OFF_PCHK);
    if (c == (p ^ HP_PTR_MAGIC) && ptr_ok(p, HP_SIZE) && RD32(p) == HP_MAGIC && RD32(p + 4) == p &&
        RD32(p + 8) == HP_SIZE
#ifdef HP_POLL
        && RD32(p + 12) == HP_LAYOUT_CUR
#endif
        )
        return p;
    if (!create)
        return 0;
    uint32_t st = RD32(lvs + HP_OFF_ASTAT);
    if ((st & 0xFFu) >= HP_TRIES || (st & ~0xFFu) != 0)
        return 0;
    st++;
    WR32(lvs + HP_OFF_ASTAT, st);
    uint32_t q = fw_malloc(0, HP_SIZE, 0);
    if (q == 0)
        return 0;
    if (!ptr_ok(q, HP_SIZE)) {                      /* unbrauchbarer Zeiger: nie wieder versuchen (kein Leck-Kreislauf) */
        WR32(lvs + HP_OFF_ASTAT, st | 0x100u);
        return 0;
    }
    for (uint32_t i = 0; i < HP_SIZE; i += 4)
        WR32(q + i, 0);
    uint32_t now = 0;
    otm_ms(&now);
    WR32(q + 4, q);
    WR32(q + 8, HP_SIZE);
    WR32(q + 12, HP_LAYOUT_CUR);
    WR32(q + HP_H_TALLOC, now);
    WR32(q + HP_H_STUCKN, HP_STUCK_N);
    WR32(q + HP_TK_DTMIN, 0xFFFFFFFFu);
    WR32(q + HP_PL_STATE, 2);
    WR32(q, HP_MAGIC);
    WR32(lvs + HP_OFF_PTR, q);
    WR32(lvs + HP_OFF_PCHK, q ^ HP_PTR_MAGIC);      /* Pruefwort zuletzt */
    return q;
}

static void hp_read(uint32_t self, hp_st *s)
{
    s->ok = 0;
    s->f0 = s->f3 = s->b10f = s->b110 = s->b113 = s->b168 = s->mov = 0xFF;
    s->c8 = s->c13 = s->c11 = s->c19 = 0xFF;
    s->c14 = 0xFFFFFFFFu;
    s->cam = 0;
    if (!ptr_ok(self, 0x170))
        return;
    s->ok = HP_FL_THIS;
    s->f0 = RD8(self + 0xf0); s->f3 = RD8(self + 0xf3); s->mov = RD8(self + 0xef);
    s->b10f = RD8(self + 0x10f); s->b110 = RD8(self + 0x110); s->b113 = RD8(self + 0x113); s->b168 = RD8(self + 0x168);
    uint32_t ctrl = RD32(self + 8);
    if (ptr_ok(ctrl, 0x20)) {
        s->ok |= HP_FL_CTRL;
        s->c8 = RD8(ctrl + 8); s->c13 = RD8(ctrl + 0x13); s->c11 = RD8(ctrl + 0x11); s->c19 = RD8(ctrl + 0x19);
        s->c14 = RD32(ctrl + 0x14);
    }
    uint32_t cam = RD32(self + 0xb4);
    if (ptr_ok(cam, 0x40)) {
        s->ok |= HP_FL_CAM;
        s->cam = cam;
    }
}

static int hp_busy(const hp_st *s)                  /* FUN_026df3d4: de2d0 (c8==6 | c14==7) | c19 | c14==0x18 */
{
    return s->c8 == 6 || s->c14 == 7 || s->c19 != 0 || s->c14 == 0x18;
}

static int hp_de328(const hp_st *s) { return s->c13 >= 1 && s->c13 <= 4; }
static int hp_de918(const hp_st *s) { return s->c14 == 0xd || s->c11 != 0; }

/* Gate des Down-Handlers fuer Taste 0 (Reihenfolge wie FUN_02323450 / CAVED): 0 keins, 1..11 A..K, 12 L, 13 Zeiger */
static uint32_t hp_gate(const hp_st *s, uint32_t f3b)
{
    if ((s->ok & HP_ALL) != HP_ALL) return 13;
    if (s->f3 == 0) return 1;
    if (s->c14 == 2) return 2;
    if (s->c8 == 4) return 3;
    if (hp_busy(s)) return 4;
    if (s->f0 == 4) return 5;
    if (f3b) return 6;
    if (hp_de328(s)) return 7;
    if (s->f0 == 2 || s->f0 == 3) return 8;
    if (hp_de918(s)) return 9;
    if (s->f0 == 0) return 10;
    if (s->f0 == 5) return 11;
    if (s->f0 == 1) return 0;
    return 12;
}

/* Hindernis fuer den geplanten pegelgesteuerten Fix (nur zaehlen): 0 = wuerde oeffnen */
static uint32_t hp_obst(const hp_st *s, uint32_t mf, uint32_t f3b, uint32_t s2)
{
    if ((s->ok & HP_ALL) != HP_ALL) return 10;
    if (s->f0 == 4) return 11;
    if (s->f0 != 1) return 1;
    if (s->f3 == 0) return 2;
    if (mf != 0) return 3;
    if (s2 != 0) return 4;
    if (s->c8 != 2) return 5;
    if (hp_busy(s)) return 6;
    if (hp_de328(s)) return 7;
    if (hp_de918(s)) return 8;
    if (f3b) return 9;
    return 0;
}

static void hp_ev(uint32_t b, uint32_t ring, uint32_t n, uint32_t seqoff, uint32_t t, uint32_t kind, uint32_t gate,
                  const hp_st *s, uint32_t w5, uint32_t aux)
{
    uint32_t seq = RD32(b + seqoff);
    uint32_t e = b + ring + (seq & (n - 1u)) * HP_EV;
    WR32(e, t);
    WR32(e + 4, (kind & 0xFFu) | (gate & 0xFFu) << 8 | (s->f0 & 0xFFu) << 16 | (s->f3 & 0xFFu) << 24);
    WR32(e + 8, (s->b10f & 0xFFu) | (s->b110 & 0xFFu) << 8 | (s->b113 & 0xFFu) << 16 | (s->b168 & 0xFFu) << 24);
    WR32(e + 12, (s->c8 & 0xFFu) | (s->c13 & 0xFFu) << 8 | (s->c11 & 0xFFu) << 16 | (s->c19 & 0xFFu) << 24);
    WR32(e + 16, s->c14);
    WR32(e + 20, w5);
    WR32(e + 24, seq);
    WR32(e + 28, aux);
    WR32(b + seqoff, seq + 1u);
}

static uint32_t hp_w5(const hp_st *s, uint32_t mf, uint32_t s1, uint32_t s2, uint32_t f3b)
{
    uint32_t fl = s->ok | (f3b ? HP_FL_F3BA8 : 0u) | ((s->ok & HP_FL_THIS) && s->mov ? HP_FL_MOVIE : 0u);
    return (mf & 0xFFu) | (s1 & 0xFFu) << 8 | (s2 & 0xFFu) << 16 | fl << 24;
}

/* ---- Down-Handler FUN_02323450 @0x02323480: r0 = this (r4), r1 = Taste (sb) ---- */
void hp_down_c(uint32_t self, uint32_t key)
{
    uint32_t b = hp_get(1);
    if (!b)
        return;
    if (key != 0) {
        inc(b + HP_DN_OTHER);
#ifdef HP_FIX
        WR32(b + HP_FX_S1OK, 0);                    /* andere Taste (z.B. OK) nach S1: Fenster zu, OK-Lupe setzt keinen Merker */
#endif
        return;
    }
    hp_st s;
    hp_read(self, &s);
    uint32_t now = 0, mf = 0xFF, f3b = 0;
#ifdef HP_FIX
    if (otm_ms(&now)) {                             /* S1-Down am Handler: S1 "gehalten gesehen" (Fenster fuer hp_op_pre) */
        WR32(b + HP_FX_S1T, now);
        WR32(b + HP_FX_S1OK, 1);
    }
#else
    otm_ms(&now);
#endif
    if (s.ok & HP_FL_CAM) {
        mf = fw_is_af(s.cam) & 0xFFu;
        f3b = fw_f3ba8(s.cam) != 0;
    }
    uint32_t s1 = fw_ison(0, 0) != 0, s2 = fw_ison(1, 0) != 0;
    uint32_t g = hp_gate(&s, f3b);
    inc(b + HP_DN_TOTAL);
    if ((s.ok & HP_ALL) != HP_ALL)
        inc(b + HP_DN_NOSNAP);
    if (mf == 0) {
        inc(b + HP_DN_MF);
        inc(b + HP_DN_GATE + 4u * g);
    } else {
        inc(b + HP_DN_AF);
    }
    WR32(b + HP_DN_LAST, now);
    hp_ev(b, HP_RING_DN, HP_N_DN, HP_DN_SEQ, now, 'D', g == 0 ? '-' : g == 13 ? '?' : 'A' + g - 1u, &s,
          hp_w5(&s, mf, s1, s2, f3b), RD32(b + HP_DN_TOTAL));
}

/* ---- Up-Handler FUN_023243b4 @0x023243BC: r0 = this, r1 = Taste ---- */
void hp_up_c(uint32_t self, uint32_t key)
{
    uint32_t b = hp_get(1);
    if (!b)
        return;
    if (key != 0) {
        inc(b + HP_UP_OTHER);
        return;
    }
    hp_st s;
    hp_read(self, &s);
    uint32_t now = 0, mf = 0xFF, f3b = 0;
    otm_ms(&now);
    if (s.ok & HP_FL_CAM) {
        mf = fw_is_af(s.cam) & 0xFFu;
        f3b = fw_f3ba8(s.cam) != 0;
    }
    uint32_t s1 = fw_ison(0, 0) != 0, s2 = fw_ison(1, 0) != 0;
    uint32_t fate;                                  /* Gates des Up-Handlers 0x023243BC..0x0232445C */
    if ((s.ok & HP_ALL) != HP_ALL) fate = 6;
    else if (s.f3 == 0) fate = 1;
    else if (s.c14 == 2) fate = 2;
    else if (s.c8 == 4) fate = 3;
    else if (hp_busy(&s)) fate = 4;
    else if (s.f0 == 4) fate = 0;
    else fate = 5;
    inc(b + HP_UP_TOTAL);
    if (mf == 0)
        inc(b + HP_UP_MF);
    inc(b + HP_UP_FATE + 4u * fate);
    WR32(b + HP_UP_LAST, now);
    hp_ev(b, HP_RING_UP, HP_N_UP, HP_UP_SEQ, now, 'U', '0' + fate, &s, hp_w5(&s, mf, s1, s2, f3b),
          RD32(b + HP_UP_TOTAL));
}

static uint32_t dt_class(uint32_t dt)
{
    if (dt < 5) return 0;
    if (dt < 10) return 1;
    if (dt < 20) return 2;
    if (dt < 35) return 3;
    if (dt < 50) return 4;
    if (dt < 70) return 5;
    if (dt < 100) return 6;
    if (dt < 150) return 7;
    if (dt < 250) return 8;
    if (dt < 500) return 9;
    if (dt < 1000) return 10;
    return 11;
}

#ifdef HP_POLL
/* ===== Stufe 1.80: pegelgesteuertes Oeffnen/Schliessen (nur Periodik-Hook) =====
 * Folge "Bedingung gilt": zaehlt Polls in Folge (Abstand < HP_PA_GAP_MS), faellig ab HP_PA_POLLS Polls und HP_PA_HOLD_MS. */
static int hp_run(uint32_t b, uint32_t off, int q, uint32_t now)
{
    if (!q) {
        WR32(b + off, 0);
        return 0;
    }
    uint32_t n = RD32(b + off), t0 = RD32(b + off + 4), t1 = RD32(b + off + 8);
    if (n == 0 || now - t1 >= HP_PA_GAP_MS) {
        n = 1;
        t0 = now;
    } else if (n < 0xFFFFu) {
        n++;
    }
    WR32(b + off, n);
    WR32(b + off + 4, t0);
    WR32(b + off + 8, now);
    return n >= HP_PA_POLLS && now - t0 >= HP_PA_HOLD_MS;
}

/* Rueckgabe: 0 = nichts; sonst op (3 zu / 4 auf) in Bit 0..31 und die Lupenstufe in Bit 32..63 (r0 / r1 der Huelle).
 * mf/f3b/s2 kommen aus dem Diagnose-Teil (0xFF = dort nicht gelesen). */
#ifdef HP_FIX
#define HP_FX_GEN_P , uint32_t gen
#define HP_FX_GEN_A , gen
#else
#define HP_FX_GEN_P
#define HP_FX_GEN_A
#endif
__attribute__((noinline))
static uint64_t hp_poll_act(uint32_t b, const hp_st *s, uint32_t s1, uint32_t mf, uint32_t f3b, uint32_t s2, uint32_t now,
                            uint32_t have_now, uint32_t tot HP_FX_GEN_P)
{
    int all = (s->ok & HP_ALL) == HP_ALL;
    int open4 = (s->ok & HP_FL_THIS) && s->f0 == 4;
    uint32_t flag = RD32(b + HP_PA_FLAG) == 1u, latch = RD32(b + HP_PA_LATCH);
    if (!open4)
        flag = 0;                                   /* Merker "S1-Lupe" gilt nur bei offener Lupe */
    if (open4 && all && mf == 0xFF && (s1 ? !flag : flag))
        mf = fw_is_af(s->cam) & 0xFFu;              /* nur wenn gebraucht (Merker setzen / Schliessen pruefen) */
    if (open4 && all && s1 && mf == 0)
        flag = 1;
#ifdef HP_FIX
    if (RD32(b + HP_FX_SET) != gen)                 /* op-Hook (andere Task) hat den Merker nach dem Schnappschuss s gesetzt: */
        flag = 1;                                   /* nicht mit dem veralteten f0 ueberschreiben */
#endif
    WR32(b + HP_PA_FLAG, flag);
    if (!s1) {                                      /* S1 los: neue Oeffnen-Versuche erlaubt */
        WR32(b + HP_PA_TRIES, 0);
        latch &= ~2u;
    }
    if (s1 || !flag) {                              /* S1 wieder gedrueckt / Lupe zu: neue Schliessen-Versuche erlaubt */
        WR32(b + HP_PA_CTRIES, 0);
        latch &= ~4u;
    }
    int braked = RD32(b + HP_PA_HAVE) == 1u && now - RD32(b + HP_PA_LASTT) < HP_PA_BRAKE_MS;
    if (!braked)
        latch &= ~1u;
    /* Oeffnen: dieselben Bedingungen wie CAVE10 (0x02AA1408..0x02AA14F8), S2 nicht gedrueckt; zusaetzlich ctrl+8 == 2 und
     * ctrl+0x14 == 0 (kein synchroner LV-Befehl unterwegs: FUN_026de354 setzt das Wort fuer die Dauer des Befehls) */
    int idle = s->c14 == 0;
    int qo = have_now && all && s1 && s->f0 == 1 && s->f3 != 0 && mf == 0 && s2 == 0 && s->c8 == 2 && s->b113 == 0 &&
             s->b168 == 0 && s->c14 != 2 && !hp_busy(s) && !hp_de328(s) && !hp_de918(s) && !f3b && idle;
    /* Schliessen: Merker, S1 los und die Bedingungen des Up-Handlers bis CAVE2 (0x023243BC..0x0232445C, 0x02AA0020);
     * zusaetzlich ctrl+0x14 == 0 */
    int qc = have_now && all && flag && open4 && !s1 && s->f3 != 0 && s->c14 != 2 && s->c8 != 4 && !hp_busy(s) && mf == 0 &&
             idle;
    int due_o = hp_run(b, HP_PA_OQN, qo, now), due_c = hp_run(b, HP_PA_CQN, qc, now);
    uint32_t op = 0, arg = 0;
    if (due_o || due_c) {
        uint32_t toff = due_o ? HP_PA_TRIES : HP_PA_CTRIES, lbit = due_o ? 2u : 4u;
        uint32_t tries = RD32(b + toff);
        if (tries >= HP_PA_MAXTRY) {
            if (!(latch & lbit)) {
                latch |= lbit;
                inc(b + (due_o ? HP_PA_OLIM : HP_PA_CLIM));
                hp_ev(b, HP_RING_PL, HP_N_PL, HP_PL_SEQ, now, 'L', due_o ? 'o' : 'c', s, hp_w5(s, mf, s1, s2, f3b), tot);
            }
        } else if (braked) {
            if (!(latch & 1u)) {
                latch |= 1u;
                inc(b + HP_PA_BRAKE);
                hp_ev(b, HP_RING_PL, HP_N_PL, HP_PL_SEQ, now, 'B', due_o ? 'o' : 'c', s, hp_w5(s, mf, s1, s2, f3b), tot);
            }
        } else {
            op = due_o ? 4u : 3u;
            WR32(b + toff, tries + 1u);
            WR32(b + HP_PA_LASTT, now);
            WR32(b + HP_PA_HAVE, 1);
            WR32(b + HP_PA_LASTOP, op);
            WR32(b + HP_PA_OQN, 0);
            WR32(b + HP_PA_CQN, 0);
            inc(b + (due_o ? HP_PA_OPEN : HP_PA_CLOSE));
            hp_ev(b, HP_RING_PL, HP_N_PL, HP_PL_SEQ, now, due_o ? 'A' : 'Z', '1' + tries, s, hp_w5(s, mf, s1, s2, f3b), tot);
            if (due_o)
                arg = fw_f71b4(s->cam) & 0xFFu;     /* Stufe wie CAVE10: FUN_026f71b4([this+0xb4]) & 0xff */
        }
    }
    WR32(b + HP_PA_LATCH, latch);
    return (uint64_t)arg << 32 | op;
}

/* Nach dem op-Aufruf der Huelle: r0 = this, r1 = op. Merker nachfuehren, Fehlschlaege zaehlen. */
void hp_tick_post(uint32_t self, uint32_t op)
{
    uint32_t b = hp_get(0);
    if (!b || !ptr_ok(self, 0x170))
        return;
    uint32_t f0 = RD8(self + 0xf0);
    if (op == 4u) {
        if (f0 == 4u) WR32(b + HP_PA_FLAG, 1);
        else inc(b + HP_PA_OFAIL);
    } else {
        if (f0 != 4u) WR32(b + HP_PA_FLAG, 0);
        else inc(b + HP_PA_CFAIL);
    }
}
#define HP_TICK_RET uint64_t
#define HP_TICK_NONE 0
#else
#define HP_TICK_RET void
#define HP_TICK_NONE
#endif

/* ---- Periodik FUN_0231857c @0x02318588: r0 = this ---- */
HP_TICK_RET hp_tick_c(uint32_t self)
{
    uint32_t b = hp_get(1);
    if (!b)
        return HP_TICK_NONE;
    uint32_t now = 0;
    if (!otm_ms(&now)) {
        inc(b + HP_TK_OTMERR);
        WR32(b + HP_TK_HAVE, 0);
    } else {
        if (RD32(b + HP_TK_TOTAL) == 0)
            WR32(b + HP_TK_FIRST, now);
        if (RD32(b + HP_TK_HAVE) == 1u) {
            uint32_t dt = now - RD32(b + HP_TK_LAST);
            inc(b + HP_TK_DT + 4u * dt_class(dt));
            inc(b + HP_TK_DTN);
            uint32_t sum = RD32(b + HP_TK_DTSUM);
            WR32(b + HP_TK_DTSUM, sum + dt < sum ? 0xFFFFFFFFu : sum + dt);
            if (dt < RD32(b + HP_TK_DTMIN)) WR32(b + HP_TK_DTMIN, dt);
            if (dt > RD32(b + HP_TK_DTMAX)) WR32(b + HP_TK_DTMAX, dt);
        }
        WR32(b + HP_TK_LAST, now);
        WR32(b + HP_TK_HAVE, 1);
    }
    inc(b + HP_TK_TOTAL);

    uint32_t s1 = fw_ison(0, 0) != 0;
    uint32_t prev = RD32(b + HP_PL_STATE);
#ifdef HP_FIX
    if (s1 && RD32(b + HP_TK_HAVE) == 1u) {         /* Poll sieht S1 gehalten (Uhr gueltig): Zeitpunkt fuer hp_op_pre */
        WR32(b + HP_FX_S1T, now);
        WR32(b + HP_FX_S1OK, 1);
    }
    uint32_t gen = RD32(b + HP_FX_SET);             /* vor dem Schnappschuss: Merker-Setzen des op-Hooks erkennen */
#endif
    hp_st s;
    hp_read(self, &s);
    if (s1)
        inc(b + HP_PL_HELD);
    if ((s.ok & HP_FL_THIS) && s.f0 == 4)
        inc(b + (s1 ? HP_PL_HOPEN : HP_PL_OPENNO));
    int rise = s1 && prev == 0, fall = !s1 && prev == 1;
    uint32_t mf = 0xFF, f3b = 0, s2 = 0xFF, obs = 10;
    if (rise || fall || (s1 && (s.ok & HP_FL_THIS) && s.f0 == 1)) {
        if (s.ok & HP_FL_CAM) {
            mf = fw_is_af(s.cam) & 0xFFu;
            f3b = fw_f3ba8(s.cam) != 0;
        }
        s2 = fw_ison(1, 0) != 0;
        obs = hp_obst(&s, mf, f3b, s2);
    }
    if (rise) {
        inc(b + HP_PL_RISE);
        if (mf == 0)
            inc(b + HP_PL_RISEMF);
        inc(b + HP_PL_FIX + 4u * obs);
        hp_ev(b, HP_RING_PL, HP_N_PL, HP_PL_SEQ, now, 'P', 'a' + obs, &s, hp_w5(&s, mf, s1, s2, f3b),
              RD32(b + HP_TK_TOTAL));
    } else if (fall) {
        inc(b + HP_PL_FALL);
        hp_ev(b, HP_RING_PL, HP_N_PL, HP_PL_SEQ, now, 'p', 'a' + obs, &s, hp_w5(&s, mf, s1, s2, f3b),
              RD32(b + HP_TK_TOTAL));
    }
#ifndef HP_FIX
    /* Analyse "S1 gehalten, MF, f0==1" (1.76, Vorarbeit fuer den Poll). Entfaellt in 2.50 aus Platzgruenden: der Poll oeffnet
     * selbst (Ereignis 'A'), die Felder HP_PL_RUN..HP_PL_STOBS bleiben 0. */
    uint32_t run = 0;
    if (s1 && (s.ok & HP_ALL) == HP_ALL && s.f0 == 1 && mf == 0) {
        run = RD32(b + HP_PL_RUN);
        if (run != 0xFFFFFFFFu)
            run++;
        inc(b + HP_PL_STPOLLS);
        if (run == HP_STUCK_N) {
            inc(b + HP_PL_STUCK);
            inc(b + HP_PL_STOBS + 4u * obs);
            if (obs == 0)
                inc(b + HP_PL_STFIX);
            hp_ev(b, HP_RING_PL, HP_N_PL, HP_PL_SEQ, now, 'S', 'a' + obs, &s, hp_w5(&s, mf, s1, s2, f3b),
                  RD32(b + HP_TK_TOTAL));
        }
        if (run > RD32(b + HP_PL_STMAX))
            WR32(b + HP_PL_STMAX, run);
    }
    WR32(b + HP_PL_RUN, run);
#endif
    WR32(b + HP_PL_STATE, s1);
#ifdef HP_POLL
    return hp_poll_act(b, &s, s1, mf, f3b, s2, now, RD32(b + HP_TK_HAVE) == 1u, RD32(b + HP_TK_TOTAL) HP_FX_GEN_A);
#endif
}

#ifdef HP_FIX
/* ---- Stufe 2.50: FUN_02316a4c @0x02316E44 VOR dem Senden, r0 = this. Alle Aufrufer von FUN_02316a4c sind Methoden des
 * LV-Screens (UI-Task bzw. Steuer-Task); FUN_02316a4c ruft fw_is_af selbst (0x02316B38) vor dieser Stelle, isOn rufen beide
 * Tasks selbst. Gehandelt wird trotzdem nur bei op4 mit f0 == 4 (sonst nur Schnappschuss, kein Getter, kein Block-Zugriff).
 * Rueckgabe: 0x10f | f0 << 8 | 1 << 16 (Schnappschuss gueltig) | Merker-Art << 24 (0xFF nicht geprueft, 0 geprueft und nicht
 * gesetzt, 1 gesetzt: S1 gehalten, 2 gesetzt: S1 vor < HP_FX_WIN_MS gesehen). 0 = this ungueltig. */
uint32_t hp_op_pre(uint32_t self)
{
    if (!ptr_ok(self, 0x170))
        return 0;
    uint32_t b10f = RD8(self + 0x10f), f0 = RD8(self + 0xf0), kind = 0xFFu;
    if (b10f == 4u && f0 == 4u) {
        uint32_t b = hp_get(0), cam = RD32(self + 0xb4);
        if (b && ptr_ok(cam, 0x40) && fw_is_af(cam) == 0) {
            uint32_t now = 0;
            kind = 0;
            if (fw_ison(0, 0) != 0)
                kind = 1;
            else if (RD32(b + HP_FX_S1OK) == 1u && otm_ms(&now) && now - RD32(b + HP_FX_S1T) < HP_FX_WIN_MS)
                kind = 2;
            if (kind) {
                WR32(b + HP_PA_FLAG, 1);
                WR32(b + HP_FX_SET, RD32(b + HP_FX_SET) + 1u);
                if (kind == 2)
                    inc(b + HP_FX_SETWIN);
            }
        }
    }
    return b10f | f0 << 8 | 1u << 16 | kind << 24;
}
#define HP_OP_PRE_P , uint32_t pre
#else
#define HP_OP_PRE_P
#endif

/* ---- FUN_02316a4c @0x02316E44: r0 = this, r1 = Rueckgabe FUN_026df03c (0 = nicht gesendet), r2 = ctrl+8 vorher ----
 * Legt den Block nicht an und ruft keine Getter (Aufrufer von FUN_02316a4c sind vielfaeltig).
 * 2.50: r3 = Schnappschuss aus hp_op_pre (0x10f/f0 vor dem Senden; nach dem Senden kann eine andere Task sie geaendert haben). */
void hp_op_c(uint32_t self, uint32_t rc, uint32_t c8pre HP_OP_PRE_P)
{
    uint32_t b = hp_get(0);
    if (!b)
        return;
    hp_st s;
    hp_read(self, &s);
#ifdef HP_FIX
    uint32_t w5 = hp_w5(&s, 0xFF, 0xFF, 0xFF, 0);
    if (pre & 0x10000u) {
        s.b10f = pre & 0xFFu;
        s.f0 = (pre >> 8) & 0xFFu;
        w5 = (w5 & ~0xFF00u) | (pre >> 24) << 8;    /* Spalte S1 im op-Ring: Merker-Art aus hp_op_pre */
    }
#endif
    uint32_t now = 0;
    otm_ms(&now);
    uint32_t op = s.b10f & 15u;
    inc(b + HP_OP_TOTAL);
    inc(b + HP_OP_ALL + 4u * op);
    if (rc != 0) {
        inc(b + HP_OP_SENT);
    } else {
        inc(b + HP_OP_NOTSENT);
        inc(b + HP_OP_NS + 4u * op);
        inc(b + ((c8pre & 0xFFu) == 0 ? HP_OP_NS_C80 : HP_OP_NS_C8X));
    }
#ifndef HP_FIX
    uint32_t w5 = hp_w5(&s, 0xFF, 0xFF, 0xFF, 0);
#endif
    hp_ev(b, HP_RING_OP, HP_N_OP, HP_OP_SEQ, now, 'O', rc != 0 ? '1' : '0', &s, w5,
          (s.b10f & 0xFFu) | (c8pre & 0xFFu) << 8 | (rc != 0 ? 1u : 0u) << 16 | (rc & 0xFFu) << 24);
}

/* Sprungtabelle + Huellen (ARM). Stack bleibt 8-Byte-ausgerichtet; HUP/HTK erhalten r0-r3, ip, lr und die Flags. */
__asm__(".section .text.hpd_entry,\"ax\",%progbits\n"
        ".arm\n"
        ".global hpd_entry\n"
        "hpd_entry:\n"
        "    b     hpd_v_down\n"
        "    b     hpd_v_up\n"
        "    b     hpd_v_tick\n"
        "    b     hpd_v_op\n"
        "hpd_v_down:\n"                     /* r4 = this, r9 = Taste; r0-r3/ip tot (nach bl 0x02323390), lr = 0x02323484 */
        "    push  {r4, lr}\n"
        "    mov   r0, r4\n"
        "    mov   r1, r9\n"
        "    bl    hp_down_c\n"
        "    pop   {r4, lr}\n"
        "    b     fw_caved\n"              /* CAVED: Zaehler Stufe 14 + Originalbefehl ldrb r0,[r4,#0xf3] */
        "hpd_v_up:\n"                       /* r0 = this, r1 = Taste */
        "    push  {r0, r1, r2, r3, ip, lr}\n"
        "    mrs   r2, apsr\n"
        "    push  {r2, r3}\n"
        "    bl    hp_up_c\n"
        "    pop   {r2, r3}\n"
        "    msr   apsr_nzcvq, r2\n"
        "    pop   {r0, r1, r2, r3, ip, lr}\n"
        "    ldrb  r0, [r0, #0xf3]\n"       /* Originalbefehl 0x023243BC */
        "    bx    lr\n"
#ifdef HP_POLL
        "hpd_v_tick:\n"                     /* r0 = this; 1.80: nach hp_tick_c ggf. FUN_02316a4c(this, op, Stufe) */
        "    push  {r0, r1, r2, r3, ip, lr}\n"
        "    mrs   r2, apsr\n"
        "    push  {r2, r4}\n"
        "    bl    hp_tick_c\n"             /* r0 = op (0 / 3 / 4), r1 = Stufe */
        "    movs  r4, r0\n"
        "    beq   1f\n"
        "    mov   r2, r1\n"
        "    mov   r1, r4\n"
        "    ldr   r0, [sp, #8]\n"          /* this (gesichertes r0) */
        "    bl    fw_op\n"                 /* FUN_02316a4c(this, op, Stufe); Stack = Hook-sp - 32 */
        "    ldr   r0, [sp, #8]\n"
        "    mov   r1, r4\n"
        "    bl    hp_tick_post\n"
        "1:\n"
        "    pop   {r2, r4}\n"
        "    msr   apsr_nzcvq, r2\n"
        "    pop   {r0, r1, r2, r3, ip, lr}\n"
        "    b     fw_da5e4\n"              /* Original-Ziel, kehrt nach 0x0231858C zurueck */
#else
        "hpd_v_tick:\n"                     /* r0 = this */
        "    push  {r0, r1, r2, r3, ip, lr}\n"
        "    mrs   r2, apsr\n"
        "    push  {r2, r3}\n"
        "    bl    hp_tick_c\n"
        "    pop   {r2, r3}\n"
        "    msr   apsr_nzcvq, r2\n"
        "    pop   {r0, r1, r2, r3, ip, lr}\n"
        "    b     fw_da5e4\n"              /* Original-Ziel, kehrt nach 0x0231858C zurueck */
#endif
#ifdef HP_FIX
        "hpd_v_op:\n"                       /* r0 = ctrl, r1 = Befehl, r4 = this; 2.50: hp_op_pre VOR dem Senden */
        "    push  {r0, r1, r2, r3, r4, r5, r6, r7, r8, lr}\n"   /* 40 B: Stack bleibt 8-Byte-ausgerichtet */
        "    mrs   r7, apsr\n"
        "    ldrb  r5, [r0, #8]\n"          /* ctrl+8 vor dem Senden */
        "    mov   r0, r4\n"
        "    bl    hp_op_pre\n"             /* Merker setzen, Schnappschuss 0x10f/f0 */
        "    mov   r6, r0\n"
        "    msr   apsr_nzcvq, r7\n"        /* Flags wie am Hook */
        "    ldm   sp, {r0, r1, r2, r3}\n"  /* Argumente des Originalaufrufs */
        "    bl    fw_df03c\n"
        "    mov   r8, r0\n"
        "    mov   r1, r0\n"
        "    mov   r0, r4\n"
        "    mov   r2, r5\n"
        "    mov   r3, r6\n"
        "    bl    hp_op_c\n"
        "    mov   r0, r8\n"
        "    add   sp, sp, #16\n"
        "    pop   {r4, r5, r6, r7, r8, pc}\n"
#else
        "hpd_v_op:\n"                       /* r0 = ctrl, r1 = Befehl, r4 = this */
        "    push  {r4, r5, r6, lr}\n"
        "    ldrb  r5, [r0, #8]\n"          /* ctrl+8 vor dem Senden (liest FUN_026de858 gleich danach ebenso) */
        "    bl    fw_df03c\n"              /* Originalaufruf, r0-r3 unveraendert */
        "    mov   r6, r0\n"
        "    mov   r1, r0\n"
        "    mov   r0, r4\n"
        "    mov   r2, r5\n"
        "    bl    hp_op_c\n"
        "    mov   r0, r6\n"
        "    pop   {r4, r5, r6, pc}\n"
#endif
        ".text\n");
