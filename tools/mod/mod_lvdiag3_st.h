/*
 * mod_lvdiag3_st.h — Zustand des Blobs MLVO (Stufe 2.32, mod_lvdiag3.c). Eigener Header, damit der Builder
 * (tools/cave/build_stage_lvdiag3.py) die Offsets mit einem Host-Programm ausrechnen kann (nur uint32/uint16/char:
 * Layout auf ARM EABI und Host gleich). lvd_st = MLVN 2.30 (mod_lvmeter.c, 672 B); alles Neue in lvd_ext.
 */
#ifndef MOD_LVDIAG3_ST_H
#define MOD_LVDIAG3_ST_H
#include <stdint.h>

#define LTX          32u
#define GR_MAX       1024u            /* Zellen je Rasterdump */
#define GR_WMAX      48u              /* Spalten je Dumpzeile (2 Zeichen je Zelle) */
#define SI_N         16u              /* StoreImage-Saetze (Ring, Zweierpotenz) */
#define SG_N         4u               /* StoreImage-Raster (Ring, Zweierpotenz) */

typedef struct {                      /* LV-Messraster im Stand eines vollen AE-Laufs (HETA) */
    volatile uint32_t seq;            /* ungerade = die AE-Task schreibt gerade */
    uint32_t w, h, n, fl;             /* fl: 1 y gueltig, 2 r/g/b + jv gueltig, 4 Gains gueltig, 0x80 Kopie zerrissen */
    uint32_t gr, gb, jx;              /* g_R, g_B, Index des hellsten Blocks (Maximum von AE+0x50) */
    uint32_t jv[5];                   /* Blockquelle am hellsten Block: R, Gr, Gb, B, Y */
    uint16_t y[GR_MAX], r[GR_MAX], g[GR_MAX], b[GR_MAX];
} lv_snap;

typedef struct {                      /* ein Aufruf des StoreImage-Hooks */
    uint32_t seq, fl, n, white, cbc, cfl, cnt, gslot, x1c;
    uint32_t sum[5];                  /* Y, R, Gr, Gb, B */
    uint16_t w, h, mx[5], ct[5], blk[4];
} sti_rec;

typedef struct { uint16_t y[GR_MAX], r[GR_MAX], g[GR_MAX], b[GR_MAX]; } sti_grid;

typedef struct { uint32_t tv, av, sv, w, b, ok; } lvj_items;

typedef struct {
    uint32_t magic, self;             /* 0x00 */
    volatile int32_t diag, ev;        /* 0x08 */
    uint32_t ae_n[2];                 /* 0x10 AE-Schnappschuss wie 2.20 (nur AE-Teil schreibt) */
    uint32_t ae_w, ae_h, ae_cnt;
    int32_t  ae_mean, ae_tgt, ae_out;
    int32_t  ae_p98, ae_p50, ae_max, ae_vmax;
    uint32_t ae_mode, ae_c184, ae_bad;
    uint32_t ae_busy;                 /* 0x4C */
    uint32_t tick, nb, b_tick, b_ms, b_ae0, b_ae1, b_lv;       /* 0x50 */
    uint32_t r_per10, r_ae0, r_ae1, r_lv;
    uint32_t fm_v, fm_max, fm_riss, fm_ok, fm_why, fm_cx, fm_cy, fm_x, fm_y, fm_f0, fm_lvd;
    uint32_t fm_tsum, fm_truns, fm_pt, fm_ptl, fm_ptc, fm_w, fm_h;
    lvj_items it, pr_it;
    uint32_t prof, fidx, typ;
    int32_t  pr_mean, pr_tgt, pr_out, pr_p98;
    uint32_t pr_ms, pr_ok;
    uint32_t sh_cnt, sh_ok, sh_n;
    uint32_t buf, blen, btries, drop_p, drop_s, lines;          /* RAM-Puffer (GUI-Task schreibt und leert) */
    uint32_t kprev[4], kok;                                     /* lvs+0x9c8c beim letzten L (K nur bei Aenderung) */
    uint32_t wr_n, wr_st, wr_num, fnext, wr_bytes, wr_try;      /* Dateien */
    uint32_t ae_skip;
    uint32_t lvf, lvt, warn, thr8, thr_ok, fm_low, lvi_n, fm_bad;  /* 2.26: LV-Schalter, Tick, Warnung, Schwelle Tv8 */
    uint32_t lc_on, lc_max, lc_white, lc_cfg, lc_act;           /* 2.28: Lichtermessung (GUI schreibt on/max/white/cfg) */
    int32_t  lc, lc_p, lc_z;                                    /* 2.28: Versatz 1/256 EV, P98, Ziel (AE-Teil schreibt) */
    uint32_t lc_ms, lc_seen;                                    /* 2.28: letzter HPER-Tick mit LICHTER (GUI) */
    char     thr_txt[12];
    char     l1[LTX], l2[LTX];
    uint16_t hist[64];
    char     path[32];
} lvd_st;

_Static_assert(sizeof(lvd_st) % 4 == 0, "lvd_st");
_Static_assert(__builtin_offsetof(lvd_st, tick) == 0x50, "lvd_st tick");
_Static_assert(sizeof(lvd_st) == 672, "lvd_st wie MLVN 2.30 (672 B)");

/* 2.32: Diagnose-Zustand. Liegt hinter dem Textpuffer im selben Malloc (buf + BUF_SIZE) und existiert nur mit DIAG = 1
 * (s->buf != 0); ohne DIAG gibt es weder den Block noch einen Zugriff darauf -> Zustand und Malloc wie 2.30. */
typedef struct {
    uint32_t bdone, bgen, drop_d;                               /* Puffer: schon geschrieben, Generation, Dumps verworfen */
    uint32_t lv_tick, last_f0;                                  /* Standbild-LV-Tick (GUI), f0 dabei (review_lvlog H1) */
    uint32_t sh_ptr, sh_tot, sh_ms;                             /* Zaehlerzeiger (fuer den Hook), Aufnahmen, otm der letzten */
    int32_t  pr_lc, pr_lcp;                                     /* Stand beim letzten Tick: Versatz, P98 */
    uint32_t pr_lcact, pr_mode, pr_face[5];                     /* aktiv, Messmodus, Gesicht gueltig/x/y/w/h */
    uint32_t tk_obj[4], tk_st, tk_free;                         /* Task-Objekt {vt, tid, prio, stksz}, Status, freie IDs */
    volatile uint32_t lk_t, lk_g;                               /* Versuchssperre Datei: Task / GUI ([Firmware Info]) */
    uint32_t fl_st, fl_file, fl_size, fl_bytes, fl_n, fl_err, fl_bad, fl_prev12, fl_ptick, fl_shot, fl_si, fl_req,
             fl_loops;
    uint32_t fl_def[8];                                         /* aufgeschoben: Karte, Schutz, S1/S2, 0x12, LV, Ruhe, Satz, Sperre */
    volatile uint32_t si_n;                                     /* StoreImage-Saetze (nur der Hook schreibt) */
    uint32_t si_fmt, si_drop, si_ms;                            /* formatiert (GUI), verworfen (Hook), otm des letzten (GUI) */
    volatile uint32_t sg_n;                                     /* StoreImage-Raster (nur der Hook schreibt) */
    uint32_t sg_fmt;
    sti_rec  si[SI_N];
    lv_snap  sa, sp;                                            /* AE-Schnappschuss (AE-Task) / Kopie beim letzten Tick (GUI) */
    sti_grid sg[SG_N];
} lvd_ext;

_Static_assert(sizeof(lvd_ext) % 4 == 0, "lvd_ext");

#endif
