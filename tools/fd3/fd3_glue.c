/*
 * fd3_glue.c — Stufe fd3 (notes/stage_fd3.md): eigene Augensuche (eye_locate) im Augen-Producer CAVE4E
 * (FDS-Task) und, mit -DFD3_TRACK=1, eigene Augenverfolgung (eye_track) in einem eigenen Task pro LV-Frame.
 *
 * eye_locate.c / eye_track.c / eye_model.h / fd3_common.h werden UNVERAENDERT per #include eingebunden.
 * Bildzugriff, Riss-/Zeitpruefung, Cache-Behandlung und Koordinatenabbildung folgen eye2_glue.c (Stufe eye2,
 * Quelle 1 = LV-Hauptframe-Ring); die eye2-Pruefungen sind hier wortgleich uebernommen (acquire()).
 *
 * Einspruenge (Sprungtabelle am Blob-Anfang, feste Adressen, AAPCS, erhalten r4-r11):
 *   +0x00 fd3_pre(fd3_ctx *c)      -> Record-Zeiger fuer CAVE4C (Original R oder Kopie mit eigenen Augen)
 *   +0x04 fd3_sel(e2_ctx *c)       -> an use_sel: ruft eye2_step (0x02AA9000), ausser fd3 hat ersetzt
 *   +0x08 fd3_post(uint32_t lvs)   -> Ende des Producers (FDS-busy loeschen)
 *   +0x0c fd3_menu(uint32_t lvs, char *dst)  -> 7 Zeichen + NUL (Menue-Versionszeile, GUI-Task)
 *   +0x10 fd3_frame(uint32_t lvs)  -> (FD3_TRACK) LV-Task, pro neuem Hauptframe: nur Flag setzen
 *   +0x14 fd3_quiesce(uint32_t lvs)-> (FD3_TRACK) LV-Task, vor jeder Freigabe der LV-Puffer (FUN_0266510c)
 *   +0x18 fd3_task(fw_obj *o)      -> (FD3_TRACK) Einsprung des eigenen Tasks (obj->vt[2])
 *
 * Speicher: ein Block (FD3_BLK_SIZE) per Firmware-Malloc 0x0270C56C, einmal je Boot; Zeiger in lvs+0x8360,
 * Pruefwort lvs+0x8364 = Zeiger ^ FD3_PTR_MAGIC (Eintrag 0 der Gesichtsliste, im Original und in allen Stufen
 * unbenutzt; geloescht nur im lvs-Konstruktor). Jedes Wort des Blocks hat genau EINEN schreibenden Task.
 *
 * Freistehend: keine libc, .data/.bss leer, keine Floats, keine Division ausser udiv32/sdiv32.
 */
#include <stdint.h>
#include "fd3_common.h"
#ifndef FD3_LL
#define FD3_LL 0              /* 1 = 2.10 Lastsenkung (notes/stage_fd3.md 27): RAM-Modell + NEAR, frueher Gruppenabbruch, ohne Eichung */
#endif
#if FD3_LL
#ifndef FD3_LL_THR
#define FD3_LL_THR FD3_CONF_THR /* Abbruchschwelle min(conf0, conf1); 0 = nie (Selbsttest: == eg_search) */
#endif
#define EG_EARLY 1           /* eye_grp.c: eg_search_e (erste Gruppe = letzter Gewinner, Abbruch bei Bestaetigung) */
#endif
#if FD3_RAM
#include "eye_ram.c"         /* 1.70 (notes/stage_fd3.md 22): wie eye_grp, Modell ueber Zeiger (Flash oder RAM-Kopie) */
#elif FD3_GRP
#include "eye_grp.c"         /* 1.68 (notes/stage_fd3.md 21): wie eye_aniso, Suche mit Startgruppen */
#elif FD3_ANISO
#include "eye_aniso.c"       /* 1.66 (notes/stage_fd3.md 20): wie eye_fast, getrennte Schrittweiten sx/sy (+ Mittelung) */
#elif FD3_FAST
#include "eye_fast.c"        /* 1.60 (notes/stage_fd3.md 17): Kopie + billige Suche statt eye_locate */
#else
#include "eye_locate.c"
#endif
#if FD3_TRACK
#include "eye_track.c"
#endif

#ifndef FD3_TRACK
#define FD3_TRACK 0
#endif
#ifndef FD3_DIAG
#define FD3_DIAG 0            /* 1 = Diagnose-Build 1.56 (Histogramm, Stellen, Zeiger; notes/stage_fd3.md 15) */
#endif
#if FD3_DIAG && FD3_TRACK
#error "FD3_DIAG nur ohne FD3_TRACK (Basis 1.52)"
#endif
#ifndef FD3_FAST
#define FD3_FAST 0            /* 1 = 1.60: erst kopieren, dann rechnen (eye_fast.c), eye2 aus, Zeitklassen, CPU-Eichung */
#endif
#if FD3_FAST && !(FD3_DIAG && FD3_HIRAM)
#error "FD3_FAST setzt FD3_DIAG und FD3_HIRAM voraus (Basis 1.58)"
#endif
#ifndef FD3_CROP
#define FD3_CROP 0            /* 1 = 1.64 (notes/stage_fd3.md 19): Ausschnitt-Dump (zweiter Block, Schnappschuesse) */
#endif
#if FD3_CROP && !FD3_FAST
#error "FD3_CROP setzt FD3_FAST voraus (Basis 1.60/1.62)"
#endif
#ifndef FD3_ANISO
#define FD3_ANISO 0           /* 1 = 1.66 (notes/stage_fd3.md 20): anamorphe Abtastung sx/sy, Q-Augenboxen je Achse */
#endif
#if FD3_ANISO && !FD3_CROP
#error "FD3_ANISO setzt FD3_CROP voraus (Basis 1.64)"
#endif
#ifndef FD3_GRP
#define FD3_GRP 0             /* 1 = 1.68 (notes/stage_fd3.md 21): Startgruppen (eye_grp.c) */
#endif
#ifndef FD3_STAB
#define FD3_STAB 0            /* 1 = 1.68: zeitliche Stabilisierung (Halten, Ausreisserschutz), Zustand Block +0x450 */
#endif
#ifndef FD3_NEAR
#define FD3_NEAR 0            /* 1 = 1.72 (notes/stage_fd3.md 23): bei Yaw +-45 das kameranahe Auge vorgeben */
#endif
#if FD3_NEAR && ((FD3_RAM && !FD3_LL) || !(FD3_GRP && FD3_STAB))
#error "FD3_NEAR setzt FD3_GRP und FD3_STAB voraus (Basis 1.68, ohne FD3_RAM)"
#endif
#ifndef FD3_RAM
#define FD3_RAM 0             /* 1 = 1.70: kompakte Modellkopie im RAM (eigener malloc-Block), Eichung Flash/RAM */
#endif
#if FD3_RAM && !(FD3_GRP && FD3_STAB)
#error "FD3_RAM setzt FD3_GRP und FD3_STAB voraus (Basis 1.68)"
#endif
#if (FD3_GRP || FD3_STAB) && !FD3_ANISO
#error "FD3_GRP/FD3_STAB setzen FD3_ANISO voraus (Basis 1.66)"
#endif
#ifndef FD3_MEAS
#define FD3_MEAS 0            /* 1 = 1.74 (notes/stage_fd3.md 24): Zeitmessung der FDS-Schleife um FdGetFrame (Hook HGF) */
#endif
#if FD3_MEAS && !(FD3_NEAR && FD3_CROP)
#error "FD3_MEAS setzt FD3_NEAR/FD3_CROP voraus (Basis 1.72, Messfeld im Dump-Block)"
#endif
#if FD3_LL && !(FD3_RAM && FD3_NEAR && !FD3_MEAS)
#error "FD3_LL setzt FD3_RAM und FD3_NEAR voraus, ohne FD3_MEAS (Basis 1.72 + 1.70)"
#endif
#ifndef FD3_DG_QMAGIC
#define FD3_DG_QMAGIC 0xFD3DA000u
#endif
#ifndef FD3_ENABLE
#define FD3_ENABLE 1          /* 0 = eigene Suche aus (nur Selbsttest (a)) */
#endif
#ifndef FD3_NP
#define FD3_NP 9
#endif
#ifndef FD3_TMAX_MS
#define FD3_TMAX_MS 40        /* Riss-Schutz: Rechnung + Verdraengung <= 40 ms (< 4 Frames @60 fps) */
#endif
#ifndef FD3_FW_MIN
#define FD3_FW_MIN 32         /* Gesichtsbox im Bild (Pixel) */
#endif
#ifndef FD3_FW_MAX
#define FD3_FW_MAX 1200
#endif
#ifndef FD3_CMIN
#define FD3_CMIN 24           /* min. Kontrast (max - min) um jedes Auge */
#endif
#ifndef FD3_BLK_MAGIC
#define FD3_BLK_MAGIC 0xFD3B1000u
#endif
#ifndef FD3_PTR_MAGIC
#define FD3_PTR_MAGIC 0x5AFD3000u
#endif
#ifndef FD3_REJ_MAGIC
#define FD3_REJ_MAGIC 0xA5FD3E00u /* 1.60: Marke "malloc-Block abgelehnt" in lvs+0x8364 */
#endif
#ifndef FD3_DIAG_MAGIC
#define FD3_DIAG_MAGIC 0xFD3D0000u
#endif
#ifndef FD3_TRK_MAGIC
#define FD3_TRK_MAGIC 0xFD370000u
#endif
#ifndef FD3_TASK_PRIO
#define FD3_TASK_PRIO 0x15
#endif
#ifndef FD3_TASK_STACK
#define FD3_TASK_STACK 0x1000
#endif
#ifndef FD3_QWAIT_MS
#define FD3_QWAIT_MS 1000     /* wie der FDS-Stop (0x027534ac, Timeout 1000 ms) */
#endif
#ifndef FD3_TASK_TRIES
#define FD3_TASK_TRIES 3
#endif
#if FD3_FAST
#define FD3_BLK_SIZE 0x1480u  /* 1.60: Block 0x480 + Kopie EZ_N*EZ_N (4096 B) ab +0x480 */
#define FD3_CBUF_OFF 0x480u
#else
#define FD3_BLK_SIZE 0x400u
#endif
#ifndef FD3_MAXTSK
#define FD3_MAXTSK 130        /* TMaxTskId (Sysconf 0x02A57190 = 0x82) */
#endif
#ifndef FD3_TSK_RESERVE
#define FD3_TSK_RESERVE 16    /* nach dem Anlegen muessen >= 16 Task-IDs frei bleiben */
#endif
#ifndef FD3_AGE_MS
#define FD3_AGE_MS 1500       /* Tracker aus, wenn der letzte bestaetigte Anker aelter ist (0 = aus) */
#endif
#ifndef FD3_AGE_RUNS
#define FD3_AGE_RUNS 0        /* alte Grenze (Fixrunde: 2 Producer-Laeufe), nur fuer Vergleichstests */
#endif
#ifndef FD3_QPRIO
#define FD3_QPRIO 0x0A        /* Tracker-Prioritaet waehrend Quiesce (knapp unter LV 9) */
#endif
#ifndef FD3_TASK_MARK
#define FD3_TASK_MARK 0xFD37A5C3u
#endif
#define OFF_TMARK 0x836Cu     /* lvs: boot-globale Marke "Tracker-Erzeugung versucht" (unabhaengig vom Block) */

#define OFF_PTR   0x8360u     /* lvs: Blockzeiger */
#define OFF_PCHK  0x8364u     /* lvs: Zeiger ^ FD3_PTR_MAGIC */
#define OFF_EYE2S 0x83A0u     /* eye2-Zustand (wird bei Ersetzung neu gestartet) */
#define OFF_C4S   0x83F8u     /* CAVE4C-Zustand (24 B) */
#define C4_MAGIC  0xA55A0000u
#define LVCNT     (0x4041DB28u + 0x44u)   /* LV-Schleifenzaehler (++ @0x026739c8) */

#ifndef FD3_HIRAM
#define FD3_HIRAM 0           /* 1 = 1.58 (notes/stage_fd3.md 16): Zeigerfenster bis 0xC0000000 (Body 1.56: Rohliste @0x84E8..) */
#endif
#define DRAM_LO   0x40000000u
#if FD3_HIRAM
#define DRAM_HI   0xC0000000u /* ROM-MMU 0x40000000..0xBFFFFFFF Normal (TEX4/B1), Kernel-Region 2 0x80020000..0xBFFFFFFF;
                               * ab 0xC0000000 Device/Strongly-ordered (MMIO) -> nie lesen */
#else
#define DRAM_HI   0x80000000u
#endif

/* Firmware-Routinen (Linker-Skript, Allowlist im Builder) */
extern int  fw_get_otm(uint32_t *systim);                       /* 0x024C4768 */
extern void fw_dc_inval(uint32_t addr, uint32_t len);           /* 0x0272C734, len >= 1 */
extern uint32_t fw_malloc(uint32_t dummy, uint32_t size, uint32_t kind);   /* 0x0270C56C, 0 = Fehler */
extern void eye2_step(void *c);                                 /* 0x02AA9000 (EYE2C2, unveraendert) */
#if FD3_TRACK
extern int  fw_cre_tsk(void *obj, int prio, int stksz);         /* 0x0270C034 -> tid > 0 */
extern int  fw_sta_tsk(void *obj);                              /* 0x0270C044 -> 1 = ok */
extern int  fw_cre_flg(void *obj, uint32_t iptn);               /* 0x0270C384 -> id > 0 */
extern int  fw_set_flg(void *obj, uint32_t ptn);                /* 0x0270C3CC -> 1 = ok */
extern int  fw_clr_flg(void *obj, uint32_t ptn);                /* 0x0270C3E8 -> 1 = ok */
extern int  fw_wai_flg(void *obj, uint32_t ptn, uint32_t *p, int tmo);  /* 0x0270C408 (ORW) -> 1 = ok */
extern int  fw_dly_tsk(int ms);                                 /* 0x0270BF34 -> 1 = ok */
extern int  fw_ref_tsk(int tid, void *pk);                      /* 0x024ACF90 tk_ref_tsk (svc #9, TFN 0x80180200), 0 = E_OK */
extern int  fw_chg_pri(void *obj, int pri);                     /* 0x0270C070 tk_chg_pri(obj->tid, pri) -> 1 = ok */
extern int  fw_rst_pri(void *obj);                              /* 0x0270C098 tk_chg_pri(obj->tid, obj->prio) -> 1 = ok */
extern const uint32_t fd3_vtab[3];                              /* Linker: vt im Blob */
#endif

#define RD32(a) (*(volatile const uint32_t *)(uintptr_t)(a))
#define RD16(a) ((uint32_t)*(volatile const uint16_t *)(uintptr_t)(a))
#define RD8(a)  ((uint32_t)*(volatile const uint8_t *)(uintptr_t)(a))
#define WR32(a, v) (*(volatile uint32_t *)(uintptr_t)(a) = (uint32_t)(v))
#define WR16(a, v) (*(volatile uint16_t *)(uintptr_t)(a) = (uint16_t)(v))
#define DMB() __asm__ volatile("dmb sy" ::: "memory")

/* Gruende (ASCII, Menuezeile) */
#define R_OK  'A'   /* Paar bestaetigt, Augen ersetzt */
#define R_CON 'C'   /* eye_locate: kein bestaetigtes Paar */
#define R_SML 'S'   /* Gesichtsbox im Bild zu klein */
#define R_LRG 'L'   /* Gesichtsbox im Bild zu gross */
#define R_BOX 'B'   /* Auge ausserhalb Bild/FD-Bereich/Q-Raum */
#define R_SRC 'Q'   /* Zeiger ungueltig */
#define R_GEO 'G'   /* Geometrie inkonsistent */
#define R_KON 'K'   /* Rohliste <-> Q-Record */
#define R_RNG 'R'   /* Ring steht / Riss */
#define R_TIM 'T'   /* Zeitgeber / zu langsam */
#define R_OFF 'D'   /* abgeschaltet (FD3_ENABLE=0) */
#define R_FLT 'F'   /* bestaetigtes Paar, aber kein Kontrast an den Augen (strukturloses Bild) */

/* ---- Kontexte (Assembler-Glue in build_stage_fd3.py, Offsets dort per assert) ---- */
typedef struct {
    uint32_t lvs, wb, hb, wq, hq, pfds, rec, midx;     /* wie e2_ctx */
    uint32_t ox, oy, crop_a, crop_p;                   /* Aufrufer-Frame +4, +0x14, +0x34 (lvs[0x9dc1]), +0x40 */
} fd3_ctx;

typedef struct {                                       /* == e2_ctx (eye2_glue.c) */
    uint32_t lvs, wb, hb, wq, hq, pfds, rec, midx, ctrl;
    int32_t ex, ey;
    uint32_t pad;
} e2_ctx_t;

typedef struct { uint32_t vt, tid, prio, stksz; } fw_obj;     /* Basis-Ctor 0x0270bf4c */
typedef struct { uint32_t vt, id; } fw_flg;                   /* Ctor 0x0270c2f4 */

typedef struct {        /* Geometrie-Schnappschuss (Producer -> Tracker) */
    uint32_t fdW, fdH, hd, vd, offX, offY, cW, cH, QW, QH;
    uint32_t aH, aV, wb, hb, wq, hq, ox, oy, crop;
    uint32_t W, H;
} fd3_geo;

typedef struct {
    uint32_t magic, self, size, variant;               /* +0x00 */
    /* ---- FDS-Task (Producer) ---- */
    uint32_t dchk, d1, d2, d3;                         /* +0x10 Diagnose */
    uint32_t tp_lv, tp_ms, tp_ok;                      /* +0x20 Taktmessung */
    uint32_t subst;                                    /* +0x2c Ersetzung in diesem Lauf */
    uint32_t fbusy;                                    /* +0x30 Producer laeuft */
    uint32_t rec[15];                                  /* +0x34 Record-Kopie (0x3c) */
    uint32_t tstate, ttries, lvs, pad0;                /* +0x70 Task: 0 nichts, 1 Flag, 2 Task, 3 gestartet; lvs */
    fw_obj   tobj;                                     /* +0x80 */
    fw_flg   flg;                                      /* +0x90 */
    uint32_t mseq;                                     /* +0x98 Postfach (ungerade = wird geschrieben) */
    uint32_t mmap;                                     /* +0x9c Bit0: Slot +0x1c = Tracker-Auge 1 */
    fd3_geo  mgeo;                                     /* +0xa0 (21 Worte) */
    uint8_t  mst[256];                                 /* +0xf4 et_state (vorbereitet) */
    /* ---- GUI-Task ---- */
    uint32_t view;                                     /* +0x1f4 */
    /* ---- LV-Task ---- */
    uint32_t run, fseq, qchk, qto;                     /* +0x1f8 run, Framezaehler, Pruefwort, Quiesce-Zeitueberschreitungen */
    /* ---- Tracker-Task ---- */
    uint32_t tbusy, tact, tseq, tchk, t1, t2;          /* +0x208 */
    fd3_geo  tgeo;                                     /* +0x220 */
    uint32_t tmap;                                     /* +0x274 */
    uint8_t  tst[256];                                 /* +0x278 et_state (laufend) */
    /* ---- Fixrunde (review_fd3_*): FDS-Task ---- */
    uint32_t pcnt, lmap, tfree, mpcnt, mgen, mtid;     /* +0x378 Laufzaehler, Seitenzuordnung, freie Task-IDs, Postfach */
    /* ---- LV-Task ---- */
    uint32_t gen, qerr;                                /* +0x390 LV-Generation (Quiesce), Prioritaets-Rueckgabefehler */
    /* ---- Tracker-Task ---- */
    uint32_t tpcnt, tgen, ttid;                        /* +0x398 Anker: Producer-Lauf, Generation, Track-ID */
    /* ---- Runde 3: FDS-Task / Tracker-Task ---- */
    uint32_t mms, tms;                                 /* +0x3a4 Anker-Zeit (ms, otm) FDS / Tracker */
#if FD3_DIAG
    /* ---- 1.56 Diagnose: nur FDS-Task schreibt (Halbwort/Byte/Wort je einzeln atomar), GUI liest ---- */
    uint16_t dhist[12];                                /* +0x3ac Gruende "ACSLBQGKRTDF", saettigend */
    uint16_t dqcnt[5];                                 /* +0x3c4 'Q' je Stelle 1..5, saettigend */
    uint16_t dlcnt;                                    /* +0x3ce eye_locate-Aufrufe, saettigend */
    uint32_t dqfptr, dqlptr, dqlchk;                   /* +0x3d0 'Q'-Zeiger erstes/letztes Auftreten, Pruefwort */
    uint8_t  dqfsite, dqlsite, dlms, dpad;             /* +0x3dc Stelle erstes/letztes 'Q', max. ms eye_locate-Fenster */
    uint8_t  dsf[4], dsl[4];                           /* +0x3e0 erste/letzte Stelle G,R,K,T */
    uint16_t dsmask[4];                                /* +0x3e8 Stellen-Bitmaske G,R,K,T */
#endif
#if FD3_FAST
    /* ---- 1.60: nur FDS-Task schreibt (einzeln atomar), GUI liest ---- */
    uint32_t fres0[4];                                 /* +0x3f0 frei (0) */
    uint16_t dcp[5];                                   /* +0x400 Kopierfenster je Klasse <10,<20,<40,<80,>=80 ms */
    uint16_t dcm[5];                                   /* +0x40a Rechenfenster je Klasse */
    uint16_t dcal;                                     /* +0x414 erfolgreiche Eichlaeufe */
    uint8_t  dcmax, fpad;                              /* +0x416 max. Rechenfenster ms (255) */
    uint32_t cal[6];                                   /* +0x418 Bloecke je Fenster: CPU min/EMA/max, Modell min/EMA/max */
#if FD3_CROP
    /* ---- 1.64 Ausschnitt-Dump: FDS-Task ---- */
    uint32_t kptr, kchk, kstat, kres;                  /* +0x430 Dump-Block, Zeiger ^ K_PTR_MAGIC, malloc-Versuche|abgelehnt<<8 */
    /* ---- 1.64: GUI-Task (Datei FD3CROP.BIN) ---- */
    uint32_t cr_w2, cr_w3, cr_res[2];                  /* +0x440 Versuch|Status<<16|Fehler<<24, Laufwerk|Erfolge<<16 */
#if FD3_STAB
    uint32_t stab[12];                                 /* +0x450 1.68 Stabilisierung (nur FDS-Task, tools/fd3/stab_ref.py) */
#else
    uint32_t fres1[12];                                /* +0x450 frei (0) */
#endif
#else
    uint32_t fres1[20];                                /* +0x430 frei (0) */
#endif
    uint8_t  cbuf[EZ_N * EZ_N];                        /* +0x480 Kopie (FDS-Task) */
#endif
} fd3_blk_t;                                           /* 0x3ac <= FD3_BLK_SIZE */
typedef volatile fd3_blk_t fd3_blk;

typedef char fd3_blk_size_ok[(sizeof(fd3_blk_t) <= FD3_BLK_SIZE) ? 1 : -1];
#define OFFCHK(f, o) typedef char fd3_off_##f[(__builtin_offsetof(fd3_blk_t, f) == (o)) ? 1 : -1]
OFFCHK(dchk, 0x10); OFFCHK(tp_lv, 0x20); OFFCHK(subst, 0x2c); OFFCHK(fbusy, 0x30); OFFCHK(rec, 0x34);
OFFCHK(tobj, 0x80); OFFCHK(flg, 0x90); OFFCHK(mseq, 0x98); OFFCHK(mst, 0xf4); OFFCHK(view, 0x1f4);
OFFCHK(run, 0x1f8); OFFCHK(tbusy, 0x208); OFFCHK(tst, 0x278);
OFFCHK(mms, 0x3a4); OFFCHK(tms, 0x3a8);
#if FD3_DIAG
OFFCHK(dhist, 0x3ac); OFFCHK(dqcnt, 0x3c4); OFFCHK(dlcnt, 0x3ce); OFFCHK(dqfptr, 0x3d0); OFFCHK(dqlptr, 0x3d4);
OFFCHK(dqlchk, 0x3d8); OFFCHK(dqfsite, 0x3dc); OFFCHK(dqlsite, 0x3dd); OFFCHK(dlms, 0x3de); OFFCHK(dsf, 0x3e0);
OFFCHK(dsl, 0x3e4); OFFCHK(dsmask, 0x3e8);
#if FD3_FAST
OFFCHK(dcp, 0x400); OFFCHK(dcm, 0x40a); OFFCHK(dcal, 0x414); OFFCHK(dcmax, 0x416); OFFCHK(cal, 0x418);
OFFCHK(cbuf, FD3_CBUF_OFF);
#if FD3_CROP
OFFCHK(kptr, 0x430); OFFCHK(kstat, 0x438); OFFCHK(cr_w2, 0x440); OFFCHK(cr_w3, 0x444);
#if FD3_STAB
OFFCHK(stab, 0x450); OFFCHK(tfree, 0x380);
#endif
#endif
typedef char fd3_dg_size_ok[(sizeof(fd3_blk_t) == FD3_BLK_SIZE) ? 1 : -1];
#else
typedef char fd3_dg_size_ok[(sizeof(fd3_blk_t) == 0x3f0) ? 1 : -1];
#endif
#endif
OFFCHK(pcnt, 0x378); OFFCHK(mtid, 0x38c); OFFCHK(gen, 0x390); OFFCHK(qerr, 0x394); OFFCHK(tpcnt, 0x398); OFFCHK(ttid, 0x3a0);
#if FD3_TRACK
typedef char fd3_et_size_ok[(sizeof(et_state) <= 256) ? 1 : -1];
#endif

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

static void zero32(uint32_t a, uint32_t n)
{
    for (uint32_t i = 0; i < n; i += 4)
        WR32(a + i, 0);
}

/* Block holen; create = 1 nur im Producer (FDS-Task). 0 = keiner. */
static fd3_blk *get_blk(uint32_t lvs, int create)
{
    uint32_t p = RD32(lvs + OFF_PTR), c = RD32(lvs + OFF_PCHK);
    if (c == (p ^ FD3_PTR_MAGIC) && ptr_ok(p, FD3_BLK_SIZE) && RD32(p) == FD3_BLK_MAGIC && RD32(p + 4) == p &&
        RD32(p + 8) == FD3_BLK_SIZE)
        return (fd3_blk *)(uintptr_t)p;
    if (!create)
        return 0;
#if FD3_FAST
    /* 1.60 (Nebenbefund 16.2): abgelehnter malloc-Block wird markiert (Zeiger ^ FD3_REJ_MAGIC) -> nie erneut malloc,
     * hoechstens ein Block je Boot (kein Leck). malloc == 0 (Pool leer) wird beim naechsten Mal wiederholt. */
    if (c == (p ^ FD3_REJ_MAGIC) && p != 0)
        return 0;
#endif
    uint32_t q = fw_malloc(0, FD3_BLK_SIZE, 0);
#if FD3_FAST
    if (q != 0 && !ptr_ok(q, FD3_BLK_SIZE)) {
        WR32(lvs + OFF_PTR, q);
        WR32(lvs + OFF_PCHK, q ^ FD3_REJ_MAGIC);
        return 0;
    }
#endif
    if (!ptr_ok(q, FD3_BLK_SIZE))
        return 0;
    zero32(q, FD3_BLK_SIZE);
    WR32(q + 4, q);
    WR32(q + 8, FD3_BLK_SIZE);
    WR32(q + 12, FD3_TRACK ? 0x54u : 0x4Cu);
    WR32(q, FD3_BLK_MAGIC);
    DMB();
    WR32(lvs + OFF_PTR, q);
    WR32(lvs + OFF_PCHK, q ^ FD3_PTR_MAGIC);                /* Pruefwort zuletzt */
    return (fd3_blk *)(uintptr_t)q;
}

/* ---- Bild (LV-Hauptframe-Ring), Pruefungen wortgleich eye2_glue.c measure() Quelle 1 ---- */
typedef struct {
    uint32_t fds, fdW, fdH, W, H, hd, vd, offX, offY, cW, cH, QW, QH;
    uint32_t buf, img, stride, i0, slot, t0;
#if FD3_DIAG
    uint32_t dsite, dptr, dloc, ddt, ddtok;            /* Stelle + Wert des Rueckgabegrunds, eye_locate lief, Fenster ms */
#endif
#if FD3_FAST
    uint32_t t1, dcm, dcmok;                           /* Ende Kopierphase (otm), Rechenfenster ms */
#endif
#if FD3_CROP
    uint32_t ksrch, kP, kraw;                          /* 1.64: Suche lief; P, Rohlisten-Eintrag (geprueft) */
    int32_t kst, kce[4], kg[3], kbox[4];               /* ez_search-Status, Kopie-Q8, Geometrie, Gesichtsbox (Bild) */
#endif
#if FD3_ANISO
    int32_t krq, ksy, kfq[4];                          /* 1.66: rq10, sy (Q8), Augen in FD-Q8 (fuer die Q-Augenboxen) */
#endif
#if FD3_GRP || FD3_STAB
    int32_t kgsel, ksmode;                             /* 1.68: gewaehlte Startgruppe, Stabilisierungs-Modus */
#endif
#if FD3_RAM
    int32_t kram;                                      /* 1.70: Suche las das Modell aus der RAM-Kopie */
#endif
#if FD3_NEAR
    int32_t kyaw, knear;                               /* 1.72: Yaw der Rohliste, Befund | Vorgabe<<8 | gesetzt<<16 */
#endif
} fd3_frm;

/* 1.56: Stelle des Rueckgabegrunds merken (sonst leer -> Code bytegleich 1.52) */
#if FD3_DIAG
#define DS(fp, s, p) (((fd3_frm *)(fp))->dsite = (uint32_t)(s), ((fd3_frm *)(fp))->dptr = (uint32_t)(p))
#define DL(fp) (((fd3_frm *)(fp))->dloc = 1u)
#define DT(fp, v) (((fd3_frm *)(fp))->ddt = (v) > 255u ? 255u : (v), ((fd3_frm *)(fp))->ddtok = 1u)
#else
#define DS(fp, s, p) ((void)0)
#define DL(fp) ((void)0)
#define DT(fp, v) ((void)0)
#endif

static int geo_read(uint32_t lvs, fd3_frm *f)
{
    uint32_t fds = RD32(lvs + 0x9740u);
    if (!ptr_ok(fds, 0x100)) { DS(f, 1, fds); return R_SRC; }
    f->fds = fds;
    f->fdW = RD16(fds + 0x30); f->fdH = RD16(fds + 0x32); f->W = RD16(fds + 0x34); f->H = RD16(fds + 0x36);
    f->hd = RD8(fds + 0x38); f->vd = RD8(fds + 0x39);
    f->offX = RD32(fds + 0x3c); f->offY = RD32(fds + 0x40); f->cW = RD32(fds + 0x44); f->cH = RD32(fds + 0x48);
    f->QW = RD16(fds + 0x64); f->QH = RD16(fds + 0x66);
    if (f->fdW != RD16(fds + 0xb8) || f->fdH != RD16(fds + 0xba)) { DS(f, 1, 0); return R_GEO; }
    if (f->fdW < 32 || f->fdW > 480 || f->fdH < 16 || f->fdH > 480 || f->QW == 0 || f->QW > 8192 ||
        f->QH == 0 || f->QH > 8192)
        { DS(f, 2, 0); return R_GEO; }
    if (f->W < 64 || f->W > 8192 || f->H < 64 || f->H > 8192 || f->hd < 1 || f->hd > 63 || f->vd < 1 || f->vd > 63)
        { DS(f, 3, 0); return R_GEO; }
    if (f->cW < 2 || f->cH < 2 || f->cW > 4096 || f->cH > 4096 || f->offX > 4096 || f->offY > 4096)
        { DS(f, 4, 0); return R_GEO; }
    if ((f->offX + f->cW) * f->hd > f->W || (f->offY + f->cH) * f->vd > f->H) { DS(f, 5, 0); return R_GEO; }
    return 0;
}

/* Hauptframe-Deskriptor P und Ring: wie eye2 (Quelle 1). Setzt buf/img/stride/i0/slot/t0. */
static int frame_open(uint32_t lvs, fd3_frm *f)
{
    uint32_t W = f->W, H = f->H;
    uint32_t P = RD32(lvs + 0x94e0u);
    if (!ptr_ok(P, 0x110)) { DS(f, 4, P); return R_SRC; }
    if (RD16(P + 6) != W || RD16(P + 8) != H || RD16(P + 0xfc) != W || RD16(P + 0xfe) != H) { DS(f, 6, 0); return R_GEO; }
    if (RD8(P + 0x108) != 0 || RD8(P + 0xe) != 2) { DS(f, 7, 0); return R_GEO; }
    uint32_t stride = RD16(P + 0xa), bh = RD16(P + 0xc);
    if (stride < W || bh < H || stride > 8192) { DS(f, 8, 0); return R_GEO; }
    uint32_t voff = (bh - H) >> 1;
    uint32_t mode = RD8(lvs + 0x9d7cu);
    if (mode == 0x19 || mode == 0x1a) voff = RD16(lvs + 0xd262u);
    if (voff > 8192) { DS(f, 9, 0); return R_GEO; }
    uint32_t plane = RD32(lvs + 0x9ba4u);
    if (plane == 0 || plane > 0x1790u * 0xFA0u || (voff + H) * stride + 64u > plane) { DS(f, 10, 0); return R_GEO; }
    if (RD16(lvs + 0x94eeu) > 1) { DS(f, 1, 0); return R_RNG; }
    if (!otm_ms(&f->t0)) { DS(f, 1, 0); return R_TIM; }    /* vor i0 (review_fd3_producer N1) */
    uint32_t i0 = RD32(lvs + 0x9b10u);
    if (i0 > 3) { DS(f, 2, 0); return R_RNG; }
    uint32_t slot = lvs + 0x9b00u + 4u * i0;
    uint32_t buf = RD32(slot);
    if (!ptr_ok(buf, plane)) { DS(f, 5, buf); return R_SRC; }
    f->buf = buf; f->img = buf + voff * stride; f->stride = stride; f->i0 = i0; f->slot = slot;
#if FD3_CROP
    f->kP = P;
#endif
    return 0;
}

/* Nach der Rechnung: hoechstens 1 Weiterschaltung, Puffer gleich, Zeit <= TMAX (wie eye2) */
static int frame_close(uint32_t lvs, const fd3_frm *f)
{
    DMB();
    uint32_t i1 = RD32(lvs + 0x9b10u), buf1 = RD32(f->slot);
    if (i1 > 3 || ((i1 - f->i0) & 3u) > 1 || buf1 != f->buf) {
        DS(f, i1 > 3 ? 3 : (((i1 - f->i0) & 3u) > 1 ? 4 : 5), 0);
        return R_RNG;
    }
    uint32_t t1;
    if (!otm_ms(&t1)) { DS(f, 2, 0); return R_TIM; }
#if FD3_FAST
    ((fd3_frm *)f)->t1 = t1;
#endif
    DT(f, t1 - f->t0);
    if (t1 - f->t0 > FD3_TMAX_MS) { DS(f, 3, 0); return R_TIM; }
    return 0;
}

/* L1-Clean+Invalidate eines Rechtecks (Bildpixel, aufs Bild geklemmt), Zeilen nie unterhalb buf */
static void inval_rect(const fd3_frm *f, int32_t xa, int32_t ya, int32_t xb, int32_t yb)
{
    if (xa < 0) xa = 0;
    if (ya < 0) ya = 0;
    if (xb > (int32_t)f->W) xb = (int32_t)f->W;
    if (yb > (int32_t)f->H) yb = (int32_t)f->H;
    for (int32_t y = ya; y < yb; y++) {
        uint32_t a = f->img + (uint32_t)y * f->stride + (uint32_t)xa;
        uint32_t e = a + (uint32_t)(xb - xa);
        uint32_t a0 = a & ~31u;
        if (a0 < f->buf) a0 += 32u;
        if (xb > xa && e > a0) fw_dc_inval(a0, e - a0);
    }
}

/* FD-Q8 (stetig) -> Bild-Q8: wie eye2 map_axis (Quelle 1): X = dec*(off + 1/2 + (u - 1/2)*(c-1)/(f-1)) */
static int32_t fd2img(int32_t v8, uint32_t f, uint32_t dec, uint32_t off, uint32_t crop)
{
    return (int32_t)dec * ((int32_t)off * 256 + 128 + sdiv32((v8 - 128) * (int32_t)(crop - 1), (int32_t)(f - 1)));
}

/* Umkehrung: Bild-Q8 -> FD-Q8 */
static int32_t img2fd(int32_t X8, uint32_t f, uint32_t dec, uint32_t off, uint32_t crop)
{
    int32_t t = sdiv32(X8, (int32_t)dec) - (int32_t)off * 256 - 128;
    return 128 + sdiv32(t * (int32_t)(f - 1), (int32_t)(crop - 1));
}

/* Firmware-Formel FUN_02752a08 (FD-Q8 -> Q), u32 */
static uint32_t q_of(uint32_t v, uint32_t qd, uint32_t fd)
{
    return udiv32(v * qd + (fd >> 1) + 0x80u, fd << 8);
}

static int32_t iabs(int32_t v) { return v < 0 ? -v : v; }

#if !FD3_FAST
/* Kontrast um ein Auge: 7x7 Stichproben im Abstand IOD/16 (aufs Bild geklemmt), max - min. Ein bestaetigtes
 * Paar auf strukturlosem Bild (alle Starts laufen gleich -> Streuung 0 -> conf 255) wird so verworfen. */
static int32_t eye_contrast(const fd3_frm *f, const fd3_eye *e, const fd3_eye *o)
{
    int32_t step = (iabs(e->x_q4 - o->x_q4) + iabs(e->y_q4 - o->y_q4)) >> 8;      /* ~IOD/16 Pixel */
    if (step < 1) step = 1;
    int32_t cx = e->x_q4 >> 4, cy = e->y_q4 >> 4, mn = 255, mx = 0;
    for (int32_t j = -3; j <= 3; j++)
        for (int32_t i = -3; i <= 3; i++) {
            int32_t x = cx + i * step, y = cy + j * step;
            if (x < 0) x = 0;
            if (y < 0) y = 0;
            if (x > (int32_t)f->W - 1) x = (int32_t)f->W - 1;
            if (y > (int32_t)f->H - 1) y = (int32_t)f->H - 1;
            int32_t v = (int32_t)RD8(f->img + (uint32_t)y * f->stride + (uint32_t)x);
            if (v < mn) mn = v;
            if (v > mx) mx = v;
        }
    return mx - mn;
}
#endif

#ifndef FD3_CONF_THR
#define FD3_CONF_THR 64
#endif
#if FD3_FAST
#ifndef FD3_NTREE
#define FD3_NTREE 6           /* Baeume je Stufe (von 30) */
#endif
#ifndef FD3_IODN
#define FD3_IODN 20           /* Ziel-Augenabstand in der Kopie (px) */
#endif
#ifndef FD3_CYQ8
#define FD3_CYQ8 108          /* Start-Augenmitte in Zeile EZ_N*108/256 der Kopie */
#endif
static const ez_params EZP = { FD3_NP, 20, 20, 65, 64, 123, EM_NPSTAGE, EM_NSTAGE - EM_NPSTAGE, FD3_NTREE, FD3_NTREE,
                               96, 45, 200, 300, FD3_CONF_THR, FD3_IODN, FD3_CYQ8 };
#if FD3_GRP
/* 1.68: Startgruppen (Versatz in Q8 Boxbreite/-hoehe; Body-Slots 1.64/1.66: Augen bei x 0,61..0,73 w, y 0,06..0,26 h) */
static const eg_grp EGP = { 3, { 0, 51, 13, 0 }, { 0, -19, -38, 0 } };
#endif

#if !FD3_ANISO
/* Zeilen der Kopie invalidieren (nur die abgetasteten Bildzeilen, Spalten xa..xb), je Zeile wie inval_rect */
static void inval_copy(const fd3_frm *f, const ez_geo *g)
{
    int32_t h = g->step >> 1;
    int32_t xa = ez_clamp((g->x0 + h) >> 8, (int32_t)f->W - 1);
    int32_t xb = ez_clamp((g->x0 + (EZ_N - 1) * g->step + h) >> 8, (int32_t)f->W - 1) + 1;
    int32_t prev = -1;
    for (int32_t j = 0; j < EZ_N; j++) {
        int32_t y = ez_row(g, j, (int32_t)f->H);
        if (y == prev) continue;
        prev = y;
        inval_rect(f, xa, y, xb, y + 1);
    }
}
#endif

#if FD3_ANISO
/* 1.66: Zeilen/Spalten der anisotropen Kopie (alle Stichproben) invalidieren; Zeilenfolge ist nicht fallend -> jede
 * Bildzeile genau einmal. Spalten [erste Stichprobe der Spalte 0, letzte Stichprobe der Spalte EZ_N-1]. */
static void inval_copy_a(const fd3_frm *f, const ea_geo *g)
{
    int32_t dx, dy;
    int32_t xa = ea_col(g, 0, (int32_t)f->W, &dx);
    int32_t xb = ea_col(g, EZ_N - 1, (int32_t)f->W, &dx) + (EA_AVGX - 1) * dx + 1;
    int32_t prev = -1;
    for (int32_t j = 0; j < EZ_N; j++) {
        int32_t y = ea_row(g, j, (int32_t)f->H, &dy);
        for (int32_t t = 0; t < EA_AVGY; t++, y += dy) {
            if (y == prev) continue;
            prev = y;
            inval_rect(f, xa, y, xb, y + 1);
        }
    }
}
#endif

/* Kontrast um Auge k auf der KOPIE: 7x7 Stichproben im Abstand IOD/16 (Kopie-Pixel, >= 1), geklemmt, max - min */
static int32_t cp_contrast(const uint8_t *m, const int32_t *ce, int k)
{
    int32_t ex = ce[2 * k], ey = ce[2 * k + 1], ox = ce[2 - 2 * k], oy = ce[3 - 2 * k];
    int32_t step = (iabs(ex - ox) + iabs(ey - oy)) >> 12;
    if (step < 1) step = 1;
    int32_t cx = ex >> 8, cy = ey >> 8, mn = 255, mx = 0;
    for (int32_t j = -3; j <= 3; j++)
        for (int32_t i = -3; i <= 3; i++) {
            int32_t v = m[ez_clamp(cy + j * step, EZ_N - 1) * EZ_N + ez_clamp(cx + i * step, EZ_N - 1)];
            if (v < mn) mn = v;
            if (v > mx) mx = v;
        }
    return mx - mn;
}
#else
static const el_params ELP = { FD3_NP, 20, 20, 65, 64, 123, 0, EM_NSTAGE, 96, 45, 200, 300, FD3_CONF_THR, 0 };
#endif
#if FD3_TRACK
static const et_params ETP = ET_DEFAULTS;
#endif

#if FD3_RAM
/* ==== 1.70 (notes/stage_fd3.md 22.3): kompakte Modellkopie im RAM =============================================
 * Eigener malloc-Block (Pool 4, kind 0), einmal je Boot, hoechstens R_TRIES Versuche; Zeiger/Pruefwort/Status im
 * Hauptblock +0x398/+0x39C/+0x3A0 (ohne Tracker unbenutzt; nur FDS-Task). Inhalt = die ER_NT ersten Baeume jeder
 * Stufe (Tests aller Stufen, dann Blaetter aller Stufen; Layout eye_ram.c er_setup), 22 Segmente. Kopie stueckweise
 * (R_SEG_PER Segmente je FD-Ergebnis, nach der Suche), jedes Segment nach dem Schreiben gegen den Flash verglichen
 * (Wortsumme); danach je FD-Ergebnis ein Segment rollierend nachgeprueft. Fehler -> RAM-Pfad in diesem Boot aus.
 * Block: +0 Magic, +4 self, +8 Groesse, +0xC kopierte Segmente, +0x10 Zustand (0 kopieren, 1 fertig, 2 Fehler),
 * +0x14 Pruef-Cursor, +0x18 Pruefungen ok, +0x1C Fehlersegment | Ort<<8, +0x40 Daten. */
#define R_MAGIC     0xFD3E0A70u
#define R_PTR_MAGIC 0x5AFD3E70u
#define R_TRIES     16u
#define R_SEG_PER   6u
#define R_DATA      0x40u
#define R_NSEG      (2u * EM_NSTAGE)
#define R_BYTES     (EM_NSTAGE * ER_NT * ER_TB + (EM_NPSTAGE * 64u * 4u + (EM_NSTAGE - EM_NPSTAGE) * 64u * 2u) * ER_NT)
#define R_SIZE      ((R_DATA + R_BYTES + 0xFFu) & ~0xFFu)
#define R_ST_FAIL   0x200u
#define R_ST_READY  0x400u
typedef char r_bytes_ok[((R_BYTES & 3u) == 0 && (ER_NT * ER_TB) % 4 == 0) ? 1 : -1];
#if FD3_LL
/* 2.10: +0x390..+0x3A8 gehoeren FD3_NEAR -> RAM-Felder in den (ohne Eichung unbenutzten) Eichfeldern cal[0..2] */
#define B_RPTR(b)  ((b)->cal[0])                       /* +0x418 */
#define B_RCHK(b)  ((b)->cal[1])                       /* +0x41C */
#define B_RSTAT(b) ((b)->cal[2])                       /* +0x420 Versuche | abgelehnt<<8 | Fehler<<9 | je fertig<<10 */
#define B_LGRP(b)  ((b)->cal[3])                       /* +0x424 Gewinnergruppe des letzten Ergebnisses (0..2) | Gruppen<<8 */
#else
#define B_RPTR(b)  ((b)->tpcnt)                        /* +0x398 */
#define B_RCHK(b)  ((b)->tgen)                         /* +0x39C */
#define B_RSTAT(b) ((b)->ttid)                         /* +0x3A0 Versuche | abgelehnt<<8 | Fehler<<9 | je fertig<<10 */
#endif

/* Segment k: Quelle im Flash, Ziel-Offset in den Daten, Laenge (Byte) */
static uint32_t r_seg(uint32_t k, uint32_t *off, uint32_t *len)
{
    uint32_t o = 0, si = k < EM_NSTAGE ? k : k - EM_NSTAGE;
    for (uint32_t j = 0; j < EM_NSTAGE; j++) {
        uint32_t lb = (EM_STAGES[j].pair ? 64u * 4u : 64u * 2u) * ER_NT;
        if (k >= EM_NSTAGE && j < si) o += lb;
    }
    if (k < EM_NSTAGE) {
        *off = si * (ER_NT * ER_TB); *len = ER_NT * ER_TB;
        return (uint32_t)(uintptr_t)(EM_TESTS + (uint32_t)EM_STAGES[si].first * ER_TB);
    }
    *off = EM_NSTAGE * ER_NT * ER_TB + o; *len = (EM_STAGES[si].pair ? 64u * 4u : 64u * 2u) * ER_NT;
    return (uint32_t)(uintptr_t)(EM_LEAVES + EM_STAGES[si].leaf0);
}

/* Gueltiger Block (Pruefwort, Zeiger, Kopf) oder 0 */
static uint32_t r_blk(fd3_blk *b)
{
    uint32_t p = B_RPTR(b), c = B_RCHK(b);
    if (c == (p ^ R_PTR_MAGIC) && ptr_ok(p, R_SIZE) && RD32(p) == R_MAGIC && RD32(p + 4) == p && RD32(p + 8) == R_SIZE)
        return p;
    return 0;
}

/* Datenzeiger der fertigen, nicht fehlerhaften Kopie oder 0 (dann Flash) */
static uint32_t r_base(fd3_blk *b)
{
    if (B_RSTAT(b) & R_ST_FAIL) return 0;
    uint32_t p = r_blk(b);
    return p && RD32(p + 0x10) == 1u ? p + R_DATA : 0;
}

/* Segment-Wortsummen Flash / RAM gleich? */
static int r_cmp(uint32_t p, uint32_t k)
{
    uint32_t off, len, src = r_seg(k, &off, &len), a = 0, c = 0;
    for (uint32_t i = 0; i < len; i += 4) { a += RD32(src + i); c += RD32(p + R_DATA + off + i); }
    return a == c;
}

/* Nach der Suche (FDS-Task): anlegen / weiterkopieren / nachpruefen */
__attribute__((noinline))
static void r_step(fd3_blk *b)
{
    uint32_t st = B_RSTAT(b);
    if (st & (R_ST_FAIL | 0x100u)) return;
    uint32_t p = r_blk(b);
    if (!p) {
        if ((st & 0xFFu) >= R_TRIES) return;
        B_RSTAT(b) = ++st;
        uint32_t q = fw_malloc(0, R_SIZE, 0);
        if (q == 0) return;
        if (!ptr_ok(q, R_SIZE)) { B_RPTR(b) = q; B_RSTAT(b) = st | 0x100u; return; }
        zero32(q, R_DATA);
        WR32(q + 4, q); WR32(q + 8, R_SIZE); WR32(q, R_MAGIC);
        DMB();
        B_RPTR(b) = q; B_RCHK(b) = q ^ R_PTR_MAGIC;
        return;                                        /* Kopie ab dem naechsten FD-Ergebnis */
    }
    uint32_t state = RD32(p + 0x10);
    if (state == 0) {
        uint32_t n = RD32(p + 0xC);
        for (uint32_t i = 0; i < R_SEG_PER && n < R_NSEG; i++, n++) {
            uint32_t off, len, src = r_seg(n, &off, &len);
            for (uint32_t j = 0; j < len; j += 4) WR32(p + R_DATA + off + j, RD32(src + j));
            if (!r_cmp(p, n)) { WR32(p + 0x1C, n | 1u << 8); WR32(p + 0x10, 2); B_RSTAT(b) = st | R_ST_FAIL; return; }
        }
        WR32(p + 0xC, n);
        if (n >= R_NSEG) { DMB(); WR32(p + 0x10, 1); B_RSTAT(b) = st | R_ST_READY; }
    } else if (state == 1) {
        uint32_t k = RD32(p + 0x14);
        if (k >= R_NSEG) k = 0;
        if (!r_cmp(p, k)) { WR32(p + 0x1C, k | 2u << 8); WR32(p + 0x10, 2); B_RSTAT(b) = st | R_ST_FAIL; return; }
        WR32(p + 0x14, k + 1 >= R_NSEG ? 0 : k + 1);
        WR32(p + 0x18, RD32(p + 0x18) + 1);
    } else {
        B_RSTAT(b) = st | R_ST_FAIL;
    }
}
#endif

#if FD3_NEAR
/* ==== 1.72 (notes/stage_fd3.md 23): kameranahes Auge bei gedrehtem Kopf, Referenz tools/fd3/near_ref.py ==========
 * Zustand Hauptblock (nur FDS-Task; Tracker-/LV-Felder, ohne Tracker unbenutzt): +0x390 P | C<<8 | n<<16 (P = Vorgabe:
 * 0 keine, 1 bildlinkes, 2 bildrechtes Auge; C = Kandidat; n = aufeinanderfolgende Befunde C), +0x394 Track-ID,
 * +0x398 Pruefwort = +0x390 ^ +0x394 ^ NR_MAGIC. Zaehler +0x39C/+0x3A0/+0x3A4/+0x3A8: Wechsel von P / Ausgaben mit
 * Vorgabe links / Ausgaben ohne Vorgabe / Ausgaben mit Vorgabe rechts. Befund aus Yaw (Rohliste +0x44, Grad):
 * Yaw >= +NR_YAW -> 2 (Kopf zur Bildlinken gedreht, bildrechtes Auge naeher), Yaw <= -NR_YAW -> 1, sonst 0; Rohliste/
 * Track-ID nicht pruefbar -> kein Befund (Zustand unveraendert). */
#define NR_MAGIC 0x4EA21720u
#define NR_YAW   22
#define NR_N     3u
static int32_t nr_obs(const fd3_ctx *c, int32_t *yaw)
{
    *yaw = 0;
    uint32_t fds = RD32(c->lvs + 0x9740u);
    if (!ptr_ok(fds, 0x100)) return -1;
    uint32_t fdls = RD32(fds + 0x20);
    if (!ptr_ok(fdls, 0x30)) return -1;
    uint32_t cnt = RD32(fdls + 0x28);
    if (cnt > 16 || c->midx >= cnt) return -1;
    uint32_t raw = RD32(fds + 0x4c);
    if (!ptr_ok(raw, 16 * 0x60)) return -1;
    uint32_t e = raw + c->midx * 0x60u;
    if (RD32(e + 0x4c) != RD32(c->rec + 0x14)) return -1;
    int32_t y = (int32_t)RD32(e + 0x44);
    *yaw = y;
    return y >= NR_YAW ? 2 : (y <= -NR_YAW ? 1 : 0);
}

/* Rueckgabe: Befund (0..2, 3 = keiner) | Vorgabe P << 8 */
__attribute__((noinline))
static int32_t nr_step(fd3_blk *b, const fd3_ctx *c, int32_t *yaw)
{
    uint32_t w0 = b->gen, w1 = b->qerr;
    if (b->tpcnt != (w0 ^ w1 ^ NR_MAGIC)) { w0 = 0; w1 = 0; }
    int32_t o = nr_obs(c, yaw);
    if (o >= 0) {
        uint32_t rid = RD32(c->rec + 0x14);
        if (rid != w1) { w0 = 0; w1 = rid; }
        uint32_t P = w0 & 0xFFu, C = (w0 >> 8) & 0xFFu, n = (w0 >> 16) & 0xFFu;
        if ((uint32_t)o == P) { C = P; n = 0; }
        else if ((uint32_t)o == C) {
            if (n < 255u) n++;
            if (n >= NR_N) { P = C; n = 0; b->tgen = b->tgen + 1u; }
        } else { C = (uint32_t)o; n = 1; }
        w0 = P | C << 8 | n << 16;
    }
    b->gen = w0; b->qerr = w1; b->tpcnt = w0 ^ w1 ^ NR_MAGIC;
    return (o >= 0 ? o : 3) | (int32_t)(w0 & 0xFFu) << 8;
}

/* Ausgabe: bei Vorgabe beide Slots auf das nahe Auge (CAVE4C: Votum im Totband -> gewaehlter Slot = nahes Auge) */
static void nr_force(fd3_blk *b, int32_t P, int32_t *s1x, int32_t *s1y, int32_t *s2x, int32_t *s2y)
{
    if (P == 1 || P == 2) {
        int one = *s1x == *s2x || (P == 2) == (*s1x > *s2x);    /* Slot 1 ist das nahe Auge */
        if (one) { *s2x = *s1x; *s2y = *s1y; } else { *s1x = *s2x; *s1y = *s2y; }
        if (P == 1) b->ttid = b->ttid + 1u; else b->tms = b->tms + 1u;
    } else {
        b->mms = b->mms + 1u;
    }
}
#endif

/*
 * Eigene Suche fuer das Hauptgesicht. Rueckgabe Grund; bei R_OK: Augen-Q-Mitten q[0..3] (x0,y0,x1,y1,
 * Auge 0 = links im Bild) und Bildpositionen eyes[2].
 */
#if FD3_FAST
static int locate(const fd3_ctx *c, fd3_frm *f, int32_t *q, fd3_eye *eyes, fd3_blk *b)
#else
static int locate(const fd3_ctx *c, fd3_frm *f, int32_t *q, fd3_eye *eyes)
#endif
{
    uint32_t lvs = c->lvs;
    int r = geo_read(lvs, f);
    if (r) return r;
    uint32_t fds = f->fds;
    uint32_t fdls = RD32(fds + 0x20);
    if (!ptr_ok(fdls, 0x30)) { DS(f, 2, fdls); return R_SRC; }
    uint32_t cnt = RD32(fdls + 0x28);
    if (cnt > 16 || c->midx >= cnt) { DS(f, 1, 0); return R_KON; }
    uint32_t raw = RD32(fds + 0x4c);
    if (!ptr_ok(raw, 16 * 0x60)) { DS(f, 3, raw); return R_SRC; }
    uint32_t e = raw + c->midx * 0x60u;
    if (RD32(e + 0x4c) != RD32(c->rec + 0x14)) { DS(f, 2, 0); return R_KON; }     /* Track-ID */
    int32_t x8 = (int32_t)RD32(e), y8 = (int32_t)RD32(e + 4);
    uint32_t w8 = RD32(e + 8), h8 = RD32(e + 12);
    if (q_of(x8 < 0 ? 0u : (uint32_t)x8, f->QW, f->fdW) != RD32(c->rec) ||
        q_of(y8 < 0 ? 0u : (uint32_t)y8, f->QH, f->fdH) != RD32(c->rec + 4) ||
        q_of(w8, f->QW, f->fdW) != RD32(c->rec + 8) || q_of(h8, f->QH, f->fdH) != RD32(c->rec + 12))
        { DS(f, 3, 0); return R_KON; }
    if (w8 == 0 || h8 == 0 || w8 > 480u * 256u || h8 > 480u * 256u ||
        x8 < -(480 * 256) || x8 > 480 * 256 || y8 < -(480 * 256) || y8 > 480 * 256)
        { DS(f, 4, 0); return R_KON; }
    /* Gesichtsbox -> Bild (Mitte + Kante, wie eye2) */
    int32_t cx8 = fd2img(x8 + (int32_t)(w8 >> 1), f->fdW, f->hd, f->offX, f->cW);
    int32_t cy8 = fd2img(y8 + (int32_t)(h8 >> 1), f->fdH, f->vd, f->offY, f->cH);
    int32_t sx8 = (int32_t)f->hd * (int32_t)udiv32(w8 * (f->cW - 1), f->fdW - 1);
    int32_t sy8 = (int32_t)f->vd * (int32_t)udiv32(h8 * (f->cH - 1), f->fdH - 1);
    fd3_box box;
    box.w = (sx8 + 128) >> 8;
    box.h = (sy8 + 128) >> 8;
    box.x = (cx8 - box.w * 128 + 128) >> 8;
    box.y = (cy8 - box.h * 128 + 128) >> 8;
#if FD3_ANISO
    /* 1.66: Bildzeilen je Bildspalte gleicher Szenenlaenge, Q10 (FD-Pixel sind quadratisch: fdH = cropH*fdW*a*vd/(b*hd*
     * cropW), FUN_02752074; a/b = P+0x104/0x106). Gleiche Achsabbildung wie fd2img: ((c-1)/(fd-1))*dec je Achse. */
    uint32_t ga = f->vd * (f->cH - 1u) * (f->fdW - 1u), gb = f->hd * (f->cW - 1u) * (f->fdH - 1u);
    int32_t rq10 = (int32_t)udiv32((ga << 10) + (gb >> 1), gb);
    f->krq = rq10;
    if (rq10 < EA_RQ_MIN || rq10 > EA_RQ_MAX) { DS(f, 2, (uint32_t)rq10); return R_GEO; }
    /* Groessengrenzen S/L in Szeneneinheiten (Bildspalten): Hoehe -> h * 1024 / rq10 */
    int32_t heq = (int32_t)udiv32(((uint32_t)box.h << 10) + ((uint32_t)rq10 >> 1), (uint32_t)rq10);
    int32_t bm = box.w > heq ? box.w : heq, bn = box.w < heq ? box.w : heq;
#else
    int32_t bm = box.w > box.h ? box.w : box.h, bn = box.w < box.h ? box.w : box.h;
#endif
    if (bn < FD3_FW_MIN) return R_SML;
    if (bm > FD3_FW_MAX) return R_LRG;
    if (box.x + box.w <= 0 || box.y + box.h <= 0 || box.x >= (int32_t)f->W || box.y >= (int32_t)f->H) return R_BOX;
#if !FD3_ENABLE
    return R_OFF;
#endif
#if FD3_ANISO
    /* 1.66: wie 1.60/1.64, aber Kopie mit sx (Spalten) / sy (Zeilen) und EA_AVGX x EA_AVGY Stichproben je Kopiepixel */
    ea_geo g;
    ea_geom(&box, &EZP, rq10, &g);
    r = frame_open(lvs, f);
    if (r) return r;
    DL(f);
    inval_copy_a(f, &g);
    uint8_t *cb = (uint8_t *)(uintptr_t)((uint32_t)(uintptr_t)b + FD3_CBUF_OFF);
    ea_copy((const uint8_t *)(uintptr_t)f->img, (int32_t)f->stride, (int32_t)f->W, (int32_t)f->H, &g, cb);
    r = frame_close(lvs, f);
    if (r) return r;
    int32_t ce[4];
    ce[0] = 0; ce[1] = 0; ce[2] = 0; ce[3] = 0;
#if FD3_GRP
    int32_t gsel = 0;
#if FD3_RAM
    er_params P;                                       /* 1.70: Modell aus der RAM-Kopie, falls fertig, sonst Flash */
    const int8_t *rb = (const int8_t *)(uintptr_t)r_base(b);
    er_setup(&P, &EZP, rb);
    f->kram = rb ? 1 : 0;
#if FD3_LL
    /* 2.10: zuerst die Gruppe des letzten Ergebnisses, Abbruch sobald eine Gruppe beide Augen bestaetigt */
    uint32_t lg = B_LGRP(b) & 0xFFu;
    int32_t nrun = 0;
    int st = eg_search_e(cb, &g, &box, eyes, &P.p, &EGP, lg < 3u ? (int32_t)lg : 0, FD3_LL_THR, ce, &gsel, &nrun);
    B_LGRP(b) = (uint32_t)gsel | (uint32_t)nrun << 8;
#else
    int st = eg_search(cb, &g, &box, eyes, &P.p, &EGP, ce, &gsel);
#endif
#else
    int st = eg_search(cb, &g, &box, eyes, &EZP, &EGP, ce, &gsel);
#endif
    f->kgsel = gsel;
#else
    int st = ea_search(cb, &g, &box, eyes, &EZP, ce);
#endif
    f->ksrch = 1; f->kst = st; f->kraw = e;
    f->kce[0] = ce[0]; f->kce[1] = ce[1]; f->kce[2] = ce[2]; f->kce[3] = ce[3];
    f->kg[0] = g.x0; f->kg[1] = g.y0; f->kg[2] = g.sx; f->ksy = g.sy;
    f->kbox[0] = box.x; f->kbox[1] = box.y; f->kbox[2] = box.w; f->kbox[3] = box.h;
    int flat = st == 2 && (cp_contrast(cb, ce, 0) < FD3_CMIN || cp_contrast(cb, ce, 1) < FD3_CMIN);
    uint32_t t2;
    if (otm_ms(&t2)) { f->dcm = t2 - f->t1; f->dcmok = 1; }
    if (st != 2) return R_CON;
    if (flat) return R_FLT;
#elif FD3_FAST
    /* 1.60: erst kopieren (Ring-/Zeitpruefung nur ueber diese kurze Phase), dann auf der Kopie rechnen */
    ez_geo g;
    ez_geom(&box, &EZP, &g);
    r = frame_open(lvs, f);
    if (r) return r;
    DL(f);
    inval_copy(f, &g);
    uint8_t *cb = (uint8_t *)(uintptr_t)((uint32_t)(uintptr_t)b + FD3_CBUF_OFF);
    ez_copy((const uint8_t *)(uintptr_t)f->img, (int32_t)f->stride, (int32_t)f->W, (int32_t)f->H, &g, cb);
    r = frame_close(lvs, f);
    if (r) return r;
    int32_t ce[4];
#if FD3_CROP
    ce[0] = 0; ce[1] = 0; ce[2] = 0; ce[3] = 0;
#endif
    int st = ez_search(cb, &g, &box, eyes, &EZP, ce);
#if FD3_CROP
    f->ksrch = 1; f->kst = st; f->kraw = e;
    f->kce[0] = ce[0]; f->kce[1] = ce[1]; f->kce[2] = ce[2]; f->kce[3] = ce[3];
    f->kg[0] = g.x0; f->kg[1] = g.y0; f->kg[2] = g.step;
    f->kbox[0] = box.x; f->kbox[1] = box.y; f->kbox[2] = box.w; f->kbox[3] = box.h;
#endif
    int flat = st == 2 && (cp_contrast(cb, ce, 0) < FD3_CMIN || cp_contrast(cb, ce, 1) < FD3_CMIN);
    uint32_t t2;
    if (otm_ms(&t2)) { f->dcm = t2 - f->t1; f->dcmok = 1; }
    if (st != 2) return R_CON;
    if (flat) return R_FLT;
#else
    r = frame_open(lvs, f);
    if (r) return r;
    /* Gesichtsbox +- 1/8 invalidieren; seltene Zugriffe weiter aussen (Paar-Stufen) deckt das volle
     * L1-Clean+Invalidate von FdGetFrame am Anfang jedes FDS-Durchlaufs (0x0279581c -> 0x026febac) */
    inval_rect(f, box.x - (box.w >> 3), box.y - (box.h >> 3), box.x + box.w + (box.w >> 3),
               box.y + box.h + (box.h >> 3));
    DL(f);
    int st = eye_locate((const uint8_t *)(uintptr_t)f->img, (int)f->stride, (int)f->W, (int)f->H, &box, eyes, &ELP);
    int flat = st == EL_PAIR && (eye_contrast(f, &eyes[0], &eyes[1]) < FD3_CMIN ||
                                 eye_contrast(f, &eyes[1], &eyes[0]) < FD3_CMIN);
    r = frame_close(lvs, f);
    if (r) return r;
    if (st != EL_PAIR) return R_CON;
    if (flat) return R_FLT;
#endif
    for (int k = 0; k < 2; k++) {
        int32_t X8 = eyes[k].x_q4 << 4, Y8 = eyes[k].y_q4 << 4;
        if (X8 < 0 || Y8 < 0 || X8 >= (int32_t)(f->W << 8) || Y8 >= (int32_t)(f->H << 8)) return R_BOX;
        int32_t u8 = img2fd(X8, f->fdW, f->hd, f->offX, f->cW);
        int32_t v8 = img2fd(Y8, f->fdH, f->vd, f->offY, f->cH);
        if (u8 < 0 || v8 < 0 || u8 >= (int32_t)(f->fdW << 8) || v8 >= (int32_t)(f->fdH << 8)) return R_BOX;
#if FD3_ANISO
        f->kfq[2 * k] = u8; f->kfq[2 * k + 1] = v8;
#endif
        q[2 * k] = (int32_t)udiv32((uint32_t)u8 * f->QW + (f->fdW << 7), f->fdW << 8);
        q[2 * k + 1] = (int32_t)udiv32((uint32_t)v8 * f->QH + (f->fdH << 7), f->fdH << 8);
    }
    return R_OK;
}

/* Diagnose (FDS-Task): d1 = ok | nok<<8 | Grund<<16 | tmax<<24, d2 = Frames/FD (Q4) | ms/FD<<16, d3 = tlast */
static void diag_update(fd3_blk *b, int r, uint32_t ts, int ts_ok)
{
    uint32_t a = (uint32_t)(uintptr_t)b;
    uint32_t d1 = RD32(a + 0x14), d2 = RD32(a + 0x18), d3 = RD32(a + 0x1c);
    if (RD32(a + 0x10) != (d1 ^ d2 ^ d3 ^ FD3_DIAG_MAGIC) || (d1 & 0xFFu) > 99 || ((d1 >> 8) & 0xFFu) > 99) {
        d1 = 0; d2 = 0; d3 = 0;
    }
    uint32_t ok = d1 & 0xFFu, nok = (d1 >> 8) & 0xFFu, tmax = d1 >> 24;
    if (r == R_OK) { if (++ok >= 100) ok = 0; }
    else { if (++nok >= 100) nok = 0; }
    uint32_t te;
    if (ts_ok && otm_ms(&te)) {
        uint32_t dt = te - ts;
        if (dt > 255) dt = 255;
        if (dt > tmax) tmax = dt;
        d3 = dt;
    }
    d1 = ok | nok << 8 | (uint32_t)r << 16 | tmax << 24;
    WR32(a + 0x14, d1);
    WR32(a + 0x18, d2);
    WR32(a + 0x1c, d3);
    WR32(a + 0x10, d1 ^ d2 ^ d3 ^ FD3_DIAG_MAGIC);
}

/* Taktmessung: LV-Frames und ms seit dem vorigen Producer-Lauf, EMA 1/4 (Q4 bzw. ms) in d2 */
static void tact_update(fd3_blk *b, uint32_t ms, int ms_ok)
{
    uint32_t a = (uint32_t)(uintptr_t)b;
    uint32_t lv = RD32(LVCNT);
    uint32_t d1 = RD32(a + 0x14), d2 = RD32(a + 0x18), d3 = RD32(a + 0x1c);
    int dok = RD32(a + 0x10) == (d1 ^ d2 ^ d3 ^ FD3_DIAG_MAGIC);
    if (!ms_ok) { WR32(a + 0x28, 0); return; }
    if (RD32(a + 0x28) == 1 && dok) {
        uint32_t df = lv - RD32(a + 0x20), dm = ms - RD32(a + 0x24);
        if (df <= 255 && dm <= 2000) {                 /* sonst Pause (kein Gesicht) -> nicht mitteln */
            uint32_t f4 = d2 & 0xFFFFu, m = d2 >> 16;
            if (f4 == 0 && m == 0) { f4 = df << 4; m = dm; }
            else {
                f4 = (uint32_t)((int32_t)f4 + (((int32_t)(df << 4) - (int32_t)f4) >> 2));
                m = (uint32_t)((int32_t)m + (((int32_t)dm - (int32_t)m) >> 2));
            }
            if (f4 > 0xFFFFu) f4 = 0xFFFFu;
            d2 = f4 | m << 16;
            WR32(a + 0x18, d2);
            WR32(a + 0x10, d1 ^ d2 ^ d3 ^ FD3_DIAG_MAGIC);
        }
    }
    WR32(a + 0x20, lv);
    WR32(a + 0x24, ms);
    WR32(a + 0x28, 1);
}

#if FD3_TRACK
/* Task/Flag einmalig je Boot anlegen (FDS-Task). tstate: 0 nichts, 1 Flag, 2 Task, 3 gestartet */
/* Belegte Task-IDs zaehlen wie die Firmware selbst (Task-Liste FUN_0270c154: tk_ref_tsk ueber alle IDs, E_OK =
 * existiert; Puffer dort 0x48 B, hier 0x60 B). Rueckgabe freie IDs. */
static uint32_t free_tids(void)
{
    /* Runde 3 (review_fd3_fixround N2): nur E_NOEXS (0xFFD60000, Kernel 0x02139444) zaehlt als frei, jeder andere
     * Fehler als belegt; weniger als 3 belegte IDs ist unplausibel (FDS-Task u. a. existieren) -> 0 = nicht anlegen */
    uint32_t pk[24], used = 0;
    for (int id = 1; id <= FD3_MAXTSK; id++)
        if ((uint32_t)fw_ref_tsk(id, pk) != 0xFFD60000u) used++;
    if (used < 3 || used > FD3_MAXTSK) return 0;
    return FD3_MAXTSK - used;
}

static void task_setup(fd3_blk *b, uint32_t lvs)
{
    if (b->tstate >= 3 || b->ttries >= FD3_TASK_TRIES) return;
    /* hoechstens EIN Erzeugungsversuch-Strang je Boot: Marke in lvs+0x836C (wie der Blockzeiger nur vom lvs-Ctor
     * geloescht). Neuer Block bei gesetzter Marke (= Blockzeiger verloren) -> nie wieder anlegen. */
    if (b->tstate == 0 && b->ttries == 0 && RD32(lvs + OFF_TMARK) == FD3_TASK_MARK) {
        b->ttries = FD3_TASK_TRIES;
        return;
    }
    WR32(lvs + OFF_TMARK, FD3_TASK_MARK);
    b->ttries++;
    if (b->tstate == 0) {
        b->flg.vt = 0; b->flg.id = 0;
        if (fw_cre_flg((void *)(uintptr_t)&b->flg, 0) <= 0 || (int32_t)b->flg.id <= 0) return;
        b->tstate = 1;
    }
    if (b->tstate == 1) {
        uint32_t fr = free_tids();
        b->tfree = fr;
        if (fr < 1 + FD3_TSK_RESERVE) return;           /* Reserve fuer spaeter angelegte Firmware-Tasks */
        b->lvs = lvs;
        b->tobj.vt = (uint32_t)(uintptr_t)fd3_vtab; b->tobj.tid = 0; b->tobj.prio = 0; b->tobj.stksz = 0;
        if (fw_cre_tsk((void *)(uintptr_t)&b->tobj, FD3_TASK_PRIO, FD3_TASK_STACK) <= 0 || (int32_t)b->tobj.tid <= 0) return;
        b->tstate = 2;
    }
    if (b->tstate == 2) {
        if (fw_sta_tsk((void *)(uintptr_t)&b->tobj) != 1) return;
        DMB();
        b->tstate = 3;
    }
}

/* Postfach fuer den Tracker (FDS-Task): Init auf dem Bild des Producers, seq ungerade waehrend des Schreibens */
static void mb_begin(fd3_blk *b) { b->mseq |= 1u; DMB(); }
static void mb_publish(fd3_blk *b) { DMB(); b->mseq = (b->mseq | 1u) + 1u; }
#endif

#if FD3_DIAG
/* 1.56 (FDS-Task): Histogramm je Grund, Stellen, Zeiger, eye_locate-Zaehler. Jedes Feld einzeln atomar (strh/strb/
 * str), saettigend; nur das Paar "letzter Q-Zeiger" braucht ein Pruefwort (GUI kann den FDS-Task dazwischen
 * verdraengen). Erster Q-Zeiger: Wert zuerst, Stelle (!= 0 = gueltig) zuletzt, danach nie mehr geschrieben. */
/* Zeichen-/Zahlentabellen als gepackte Konstanten (keine .rodata-Tabellen: Audit erlaubt pc-relativ nur ldr) */
static uint32_t pk8(uint32_t w0, uint32_t w1, uint32_t w2, uint32_t i)
{
    uint32_t w = i < 4 ? w0 : (i < 8 ? w1 : w2);
    return (w >> (8u * (i & 3u))) & 0xFFu;
}
#define DG_KEYC(i) pk8(0x4C534341u, 0x4B475142u, 0x46445452u, (i))   /* "ACSL" "BQGK" "RTDF" */
#define DG_WKEYC(j) pk8(0x544B5247u, 0, 0, (j))                         /* "GRKT" */
#define DG_WMAX(j)  pk8(0x0304050Au, 0, 0, (j))                         /* 10, 5, 4, 3 Stellen */

static void inc16(volatile uint16_t *p)
{
    uint32_t v = *p;
    if (v < 0xFFFFu) *p = (uint16_t)(v + 1u);
}

#if FD3_FAST
/* Zeitklasse: 0 <10, 1 <20, 2 <40, 3 <80, 4 >=80 ms */
static uint32_t ms_class(uint32_t ms)
{
    return ms < 10u ? 0u : (ms < 20u ? 1u : (ms < 40u ? 2u : (ms < 80u ? 3u : 4u)));
}
#endif
static void dg_update(fd3_blk *b, int r, const fd3_frm *f)
{
    for (uint32_t i = 0; i < 12; i++)
        if (DG_KEYC(i) == (uint32_t)r) { inc16(&b->dhist[i]); break; }
    if (f->dloc) {
        inc16(&b->dlcnt);
        if (f->ddtok && f->ddt > b->dlms) b->dlms = (uint8_t)f->ddt;
    }
#if FD3_FAST
    if (f->ddtok) inc16(&b->dcp[ms_class(f->ddt)]);          /* Kopierfenster (auch bei 'T') */
    if (f->dcmok) {
        inc16(&b->dcm[ms_class(f->dcm)]);
        if (f->dcm > b->dcmax) b->dcmax = (uint8_t)(f->dcm > 255u ? 255u : f->dcm);
    }
#endif
    uint32_t s = f->dsite, p = f->dptr;
    if (s == 0 || s > 15) return;
    if (r == R_SRC) {
        if (s > 5) return;
        inc16(&b->dqcnt[s - 1]);
        if (b->dqfsite == 0) { b->dqfptr = p; DMB(); b->dqfsite = (uint8_t)s; }
        b->dqlsite = (uint8_t)s;
        b->dqlptr = p;
        b->dqlchk = p ^ s ^ FD3_DG_QMAGIC;
        return;
    }
    uint32_t j = 0;                                   /* G, R, K, T (Schleife statt Sprungtabelle) */
    while (j < 4 && DG_WKEYC(j) != (uint32_t)r) j++;
    if (j >= 4) return;
    if (b->dsf[j] == 0) b->dsf[j] = (uint8_t)s;
    b->dsl[j] = (uint8_t)s;
    b->dsmask[j] = (uint16_t)(b->dsmask[j] | 1u << s);
}
#endif

#if FD3_FAST && !FD3_LL
/* ---- 1.60 CPU-Eichung (FDS-Task, jedes FD3_CAL_EVERY-te FD-Ergebnis): zwei feste Schleifen bekannter Laenge je
 * FD3_CAL_K ms (otm) zaehlen. CPU: 256 x 8 ALU-Befehle ohne Speicherzugriff (2048 Insn je Block). Modell: 256 Wort-
 * Ladevorgaenge im Abstand 32 B zyklisch durch das Modell (148 KB > L1), 5 Insn je Ladevorgang (1280 Insn je Block).
 * Ergebnis = Bloecke je Fenster (inkl. Verdraengung; otm-Aufruf je Block nicht mitgezaehlt). ---- */
#ifndef FD3_CAL_EVERY
#define FD3_CAL_EVERY 64u
#endif
#ifndef FD3_CAL_K
#define FD3_CAL_K 4u
#endif
#define FD3_CAL_MAXCH 4000u    /* Schutz: max. Bloecke je Fenster */
#define FD3_CAL_MAXSPIN 20000u /* Schutz: max. otm-Aufrufe bis zur Taktflanke */
static void cal_cpu(void)
{
    uint32_t n = 256, a = 1, x = 2;
    __asm__ volatile("1:\n"
                     "    add  %1, %1, %2\n"
                     "    eor  %2, %2, %1, ror #3\n"
                     "    add  %1, %1, #1\n"
                     "    eor  %2, %2, #5\n"
                     "    add  %1, %1, %2, lsl #1\n"
                     "    sub  %2, %2, %1\n"
                     "    subs %0, %0, #1\n"
                     "    bne  1b\n"
                     : "+r"(n), "+r"(a), "+r"(x) : : "cc");
}
static uint32_t cal_mdl(uint32_t p)
{
    uint32_t n = 256, t, lo = (uint32_t)(uintptr_t)EM_TESTS, hi = (uint32_t)(uintptr_t)EM_LEAVES + sizeof(EM_LEAVES) - 4u;
    __asm__ volatile("1:\n"
                     "    ldr  %2, [%1], #32\n"
                     "    cmp  %1, %4\n"
                     "    movhs %1, %3\n"
                     "    subs %0, %0, #1\n"
                     "    bne  1b\n"
                     : "+r"(n), "+r"(p), "=&r"(t) : "r"(lo), "r"(hi) : "cc", "memory");
    return p;
}
/* Bloecke in einem Fenster von FD3_CAL_K ms ab einer Taktflanke; 0 = Fehler/Schutzgrenze */
static uint32_t cal_win(int mdl)
{
    uint32_t t0, t, s = 0, n = 0, p = (uint32_t)(uintptr_t)EM_TESTS;
    if (!otm_ms(&t0)) return 0;
    do {
        if (!otm_ms(&t)) return 0;
    } while (t == t0 && ++s < FD3_CAL_MAXSPIN);
    if (t == t0) return 0;
    t0 = t;
    for (;;) {
        if (mdl) p = cal_mdl(p); else cal_cpu();
        n++;
        if (!otm_ms(&t)) return 0;
        if (t - t0 >= FD3_CAL_K) return n;
        if (n >= FD3_CAL_MAXCH) return 0;
    }
}
static void cal_upd(volatile uint32_t *c, uint32_t v, int first)
{
    if (first) { c[0] = v; c[1] = v; c[2] = v; return; }
    if (v < c[0]) c[0] = v;
    c[1] = (uint32_t)((int32_t)c[1] + (((int32_t)v - (int32_t)c[1]) >> 2));
    if (v > c[2]) c[2] = v;
}
#if FD3_RAM
static uint32_t r_base(fd3_blk *b);
/* 1.70: 256 Ladevorgaenge im Abstand 32 B ab p (8 KiB), davor L1-Clean+Invalidate dieser 8 KiB -> jede Zeile wird neu
 * gefuellt (Flash: aus dem Flash bzw. L2; RAM: aus dem DRAM, aussen nicht cachebar). Gleiche Schleife fuer beide Quellen. */
static void cal_ld(uint32_t p)
{
    fw_dc_inval(p, 8192u);
    uint32_t n = 256, t;
    __asm__ volatile("1:\n"
                     "    ldr  %2, [%1], #32\n"
                     "    subs %0, %0, #1\n"
                     "    bne  1b\n"
                     : "+r"(n), "+r"(p), "=&r"(t) : : "cc", "memory");
}
static uint32_t cal_win_i(uint32_t base)
{
    uint32_t t0, t, s = 0, n = 0;
    if (!otm_ms(&t0)) return 0;
    do {
        if (!otm_ms(&t)) return 0;
    } while (t == t0 && ++s < FD3_CAL_MAXSPIN);
    if (t == t0) return 0;
    t0 = t;
    for (;;) {
        cal_ld(base);
        n++;
        if (!otm_ms(&t)) return 0;
        if (t - t0 >= FD3_CAL_K) return n;
        if (n >= FD3_CAL_MAXCH) return 0;
    }
}
#endif
static void cal_run(fd3_blk *b)
{
    uint32_t nc = cal_win(0);
    uint32_t nm = nc ? cal_win(1) : 0;
    if (!nc || !nm) return;
    int first = b->dcal == 0;
    cal_upd(&b->cal[0], nc, first);
    cal_upd(&b->cal[3], nm, first);
    inc16(&b->dcal);
#if FD3_RAM
    /* 1.70: Flash vs. RAM mit identischer Schleife (8 KiB, je Block vorher invalidiert); nur wenn die Kopie fertig ist.
     * RAM min/EMA/max -> +0x390/+0x394/+0x3A4, Flash EMA -> +0x3A8 (ohne Tracker unbenutzt). Erstes Mal: +0x394 == 0. */
    uint32_t rb = r_base(b);
    if (!rb) return;
    uint32_t nr = cal_win_i(rb);
    uint32_t nf = nr ? cal_win_i((uint32_t)(uintptr_t)EM_TESTS) : 0;
    if (!nr || !nf) return;
    if (b->qerr == 0) { b->gen = nr; b->qerr = nr; b->mms = nr; b->tms = nf; return; }
    if (nr < b->gen) b->gen = nr;
    b->qerr = (uint32_t)((int32_t)b->qerr + (((int32_t)nr - (int32_t)b->qerr) >> 2));
    if (nr > b->mms) b->mms = nr;
    b->tms = (uint32_t)((int32_t)b->tms + (((int32_t)nf - (int32_t)b->tms) >> 2));
#endif
}
#endif


#if FD3_CROP
/* ==== 1.64 (notes/stage_fd3.md 19): Ausschnitt-Dump fuer die PC-Auswertung =================================
 * Zweiter Block (K_SIZE, eigener malloc, einmal je Boot; Zeiger im Hauptblock +0x430). Nur der FDS-Task schreibt
 * ausser dem GUI-Kopf [0x40, 0x80). Schnappschuss = Metadaten + Kopie der 64x64-Ausschnittskopie (Block +0x480), die
 * die Suche in DIESEM Lauf benutzt hat; Schreiben erst nach der Suche (reine Speicherkopie, kein Bildzugriff).
 * Slots: 0 = letzter berechneter Ausschnitt, 1 = letzter mit Grund A, 2 = erster C mit pcnt >= K_MIDC.
 * Uebersicht (96 x 64 Y des ganzen Quellbilds + 256 B Rohzeile): eigene Kopierphase mit frame_open/frame_close (Ring/
 * Zeit wie die Ausschnittskopie) auf einer Kopie von fd3_frm, NACH Diagnose und Eichung (aendert nichts davon).
 * Konsistenz je Slot: Kopf- und Schlusswort (Folgenummer) werden zu Beginn ungerade, am Ende gerade gesetzt. */
#ifndef K_MAGIC
#define K_MAGIC     0xFD3C0D01u
#endif
#ifndef K_PTR_MAGIC
#define K_PTR_MAGIC 0x5AFD3C00u
#endif
#define K_SIZE      0x5500u
#if FD3_NEAR
#define K_LAYOUT    5u                  /* 1.72: wie 3 + Slot +0x1b0 Yaw, +0x1b4 Befund | Vorgabe<<8 | gesetzt<<16, +0x1b8 Zustand */
#elif FD3_RAM
#define K_LAYOUT    4u                  /* 1.70: wie 3 + Slot +0x1b0 Modellquelle (1 = RAM-Kopie) */
#elif FD3_GRP || FD3_STAB
#define K_LAYOUT    3u                  /* 1.68: wie 2 + Slot +0x1a0 Gruppe | Modus<<8 | ausgegeben<<16, +0x1a4..+0x1ac Zustand */
#elif FD3_ANISO
#define K_LAYOUT    2u                  /* 1.66: Slot +0x190 sy, +0x194 rq10, +0x198 Mittelung, +0x19c Q-Augenbox-Halbe */
#else
#define K_LAYOUT    1u
#endif
#define K_NSLOT     3u
#define K_SLOT0     0x100u
#define K_SLOTSZ    0x1300u
#define K_CROP      0x200u              /* Ausschnitt im Slot */
#define K_TAIL      0x1200u             /* Schlusswort im Slot */
#define K_OV        0x3A00u             /* Uebersicht: Kopf 0x100, Rohzeile +0x100, Bild +0x200, Schluss +0x1A00 */
#define K_OVW       96u
#define K_OVH       64u
#define K_STRIP     256u
#define K_OVTAIL    0x1A00u
#define K_TRIES     16u                 /* malloc == 0: hoechstens so viele Versuche je Boot */
#ifndef K_MIDC
#define K_MIDC      64u
#endif
#ifndef K_OVEVERY
#define K_OVEVERY   64u                 /* Uebersicht: erster berechneter Lauf, dann bei pcnt % 64 == 32 */
#endif
typedef char k_layout_ok[(K_SLOT0 + K_NSLOT * K_SLOTSZ <= K_OV && K_OV + K_OVTAIL + 0x10u <= K_SIZE &&
                          K_CROP + EZ_N * EZ_N <= K_TAIL && K_TAIL + 4u <= K_SLOTSZ &&
                          0x200u + K_OVW * K_OVH <= K_OVTAIL) ? 1 : -1];

/* Dump-Block holen; create nur im FDS-Task. 0 = keiner. */
static uint32_t k_get(fd3_blk *b, int create)
{
    uint32_t p = b->kptr, c = b->kchk;
    if (c == (p ^ K_PTR_MAGIC) && ptr_ok(p, K_SIZE) && RD32(p) == K_MAGIC && RD32(p + 4) == p && RD32(p + 8) == K_SIZE)
        return p;
    if (!create)
        return 0;
    uint32_t st = b->kstat;
    if ((st & 0xFFu) >= K_TRIES || (st & 0x100u))
        return 0;                                           /* Versuche erschoepft bzw. Block abgelehnt (kein Leck) */
    st++;
    b->kstat = st;
    uint32_t q = fw_malloc(0, K_SIZE, 0);
    if (q == 0)
        return 0;
    if (!ptr_ok(q, K_SIZE)) {
        b->kptr = q;
        b->kstat = st | 0x100u;
        return 0;
    }
    zero32(q, K_SIZE);
    WR32(q + 4, q); WR32(q + 8, K_SIZE); WR32(q + 0x0c, K_LAYOUT);
    WR32(q + 0x10, K_NSLOT); WR32(q + 0x14, K_SLOT0); WR32(q + 0x18, K_SLOTSZ); WR32(q + 0x1c, EZ_N);
    WR32(q + 0x20, K_OV); WR32(q + 0x24, K_OVW); WR32(q + 0x28, K_OVH); WR32(q + 0x2c, K_STRIP);
    WR32(q + 0x30, (uint32_t)(uintptr_t)b);
    WR32(q, K_MAGIC);
    DMB();
    b->kptr = q;
    b->kchk = q ^ K_PTR_MAGIC;
    return q;
}

static uint32_t k_begin(uint32_t s, uint32_t tail)
{
    uint32_t n = (RD32(s) + 1u) | 1u;                       /* ungerade = wird geschrieben */
    WR32(s, n);
    WR32(s + tail, n);
    DMB();
    return n;
}

static void k_end(uint32_t s, uint32_t tail, uint32_t n)
{
    DMB();
    WR32(s + tail, n + 1u);
    WR32(s, n + 1u);
}

static void k_copy(uint32_t dst, uint32_t src, uint32_t n)
{
    for (uint32_t i = 0; i < n; i += 4)
        WR32(dst + i, RD32(src + i));
}

static void k_snap(uint32_t s, uint32_t kind, fd3_blk *b, const fd3_ctx *c, const fd3_frm *f, int r, int r0,
                   const int32_t *q, const fd3_eye *eyes)
{
    uint32_t n = k_begin(s, K_TAIL);
    const uint8_t *cb = (const uint8_t *)(uintptr_t)((uint32_t)(uintptr_t)b + FD3_CBUF_OFF);
    WR32(s + 0x04, kind);
    WR32(s + 0x08, b->pcnt);
    WR32(s + 0x0c, (uint32_t)(r & 0xFF) | (uint32_t)(r0 & 0xFF) << 8 | (uint32_t)(f->kst & 0xFF) << 16 |
                   (f->dsite & 0xFFu) << 24);
    WR32(s + 0x10, f->t0); WR32(s + 0x14, f->t1); WR32(s + 0x18, f->dcmok ? f->dcm : 0xFFFFFFFFu); WR32(s + 0x1c, f->ddt);
    for (uint32_t k = 0; k < 2; k++) {
        WR32(s + 0x20 + 16 * k, eyes[k].x_q4); WR32(s + 0x24 + 16 * k, eyes[k].y_q4);
        WR32(s + 0x28 + 16 * k, eyes[k].r_q4); WR32(s + 0x2c + 16 * k, eyes[k].conf);
    }
    for (uint32_t k = 0; k < 4; k++) {
        WR32(s + 0x40 + 4 * k, f->kce[k]);
        WR32(s + 0x5c + 4 * k, f->kbox[k]);
        WR32(s + 0x6c + 4 * k, r0 == R_OK ? q[k] : 0);
    }
    WR32(s + 0x50, f->kg[0]); WR32(s + 0x54, f->kg[1]); WR32(s + 0x58, f->kg[2]);
    WR32(s + 0x7c, c->midx);
    WR32(s + 0x80, f->fdW); WR32(s + 0x84, f->fdH); WR32(s + 0x88, f->W); WR32(s + 0x8c, f->H);
    WR32(s + 0x90, f->hd); WR32(s + 0x94, f->vd); WR32(s + 0x98, f->offX); WR32(s + 0x9c, f->offY);
    WR32(s + 0xa0, f->cW); WR32(s + 0xa4, f->cH); WR32(s + 0xa8, f->QW); WR32(s + 0xac, f->QH);
    WR32(s + 0xb0, f->buf); WR32(s + 0xb4, f->img); WR32(s + 0xb8, f->stride); WR32(s + 0xbc, f->i0);
    WR32(s + 0xc0, (uint32_t)cp_contrast(cb, f->kce, 0)); WR32(s + 0xc4, (uint32_t)cp_contrast(cb, f->kce, 1));
    WR32(s + 0xc8, b->subst); WR32(s + 0xcc, b->lmap);
    k_copy(s + 0xd0, c->rec, 0x3c);
    WR32(s + 0x10c, c->lvs);
    k_copy(s + 0x110, f->kraw, 0x60);
    uint32_t P = f->kP;
    WR32(s + 0x170, P); WR32(s + 0x174, RD16(P + 0xc)); WR32(s + 0x178, RD32(c->lvs + 0x9ba4u));
    WR32(s + 0x17c, RD8(P + 0xe) | RD8(c->lvs + 0x9d7cu) << 8 | RD8(P + 0x108) << 16);
    WR32(s + 0x180, f->kraw); WR32(s + 0x184, f->fds); WR32(s + 0x188, RD32(LVCNT)); WR32(s + 0x18c, f->dptr);
#if FD3_ANISO
    WR32(s + 0x190, f->ksy); WR32(s + 0x194, f->krq); WR32(s + 0x198, EA_AVGX | EA_AVGY << 8);
    WR32(s + 0x19c, b->subst ? (b->rec[9] >> 1) | (b->rec[10] >> 1) << 16 : 0u);
#endif
#if FD3_GRP || FD3_STAB
    WR32(s + 0x1a0, (uint32_t)f->kgsel | (uint32_t)f->ksmode << 8);
#if FD3_STAB
    WR32(s + 0x1a4, b->stab[0]); WR32(s + 0x1a8, b->pcnt - b->stab[3]); WR32(s + 0x1ac, b->stab[2]);
#endif
#if FD3_RAM
    WR32(s + 0x1b0, (uint32_t)f->kram);
#endif
#if FD3_NEAR
    WR32(s + 0x1b0, (uint32_t)f->kyaw); WR32(s + 0x1b4, (uint32_t)f->knear); WR32(s + 0x1b8, b->gen);
#endif
#endif
    k_copy(s + K_CROP, (uint32_t)(uintptr_t)cb, EZ_N * EZ_N);
    k_end(s, K_TAIL, n);
}

/* Nach der Suche (vor dg_update): Schnappschuesse. r = endgueltiger Grund, r0 = Rueckgabe von locate. */
static void crop_snap(fd3_blk *b, const fd3_ctx *c, const fd3_frm *f, int r, int r0, const int32_t *q,
                      const fd3_eye *eyes)
{
    if (!f->ksrch)
        return;
    uint32_t k = k_get(b, 1);
    if (!k)
        return;
    k_snap(k + K_SLOT0, 0, b, c, f, r, r0, q, eyes);
    if (r == R_OK)
        k_snap(k + K_SLOT0 + K_SLOTSZ, 1, b, c, f, r, r0, q, eyes);
    else if (r == R_CON && b->pcnt >= K_MIDC && RD32(k + K_SLOT0 + 2u * K_SLOTSZ) == 0)
        k_snap(k + K_SLOT0 + 2u * K_SLOTSZ, 2, b, c, f, r, r0, q, eyes);
}

typedef char k_frm_ok[(sizeof(fd3_frm) & 3u) == 0 ? 1 : -1];

/* Uebersicht: eigene Kopierphase (frame_open .. frame_close auf einer fd3_frm-Kopie), nur nach einem berechneten Lauf,
 * erstmals sofort, danach bei pcnt % K_OVEVERY == K_OVEVERY/2 (nie im Eichlauf pcnt % 64 == 0). */
__attribute__((noinline))
static void crop_ov(fd3_blk *b, const fd3_ctx *c, const fd3_frm *f0)
{
    if (!f0->ksrch)
        return;
    uint32_t k = k_get(b, 0);
    if (!k)
        return;
    uint32_t o = k + K_OV, pc = b->pcnt, nov = RD32(o + 4);
    if ((pc & (FD3_CAL_EVERY - 1u)) == 0 || !(nov == 0 || (pc & (K_OVEVERY - 1u)) == (K_OVEVERY >> 1)))
        return;
    fd3_frm f;
    k_copy((uint32_t)(uintptr_t)&f, (uint32_t)(uintptr_t)f0, sizeof(fd3_frm));   /* ohne memcpy (freistehend) */
    f.dsite = 0; f.ddt = 0; f.ddtok = 0;
    uint32_t n = k_begin(o, K_OVTAIL);
    WR32(o + 4, nov + 1u);
    WR32(o + 8, pc);
    int r = frame_open(c->lvs, &f);
    uint32_t W = f.W, H = f.H, sx = udiv32(W << 8, K_OVW), sy = udiv32(H << 8, K_OVH), ys = 0, x0 = 0, ns = 0;
    if (!r) {
        uint16_t xi[K_OVW];
        for (uint32_t i = 0; i < K_OVW; i++)
            xi[i] = (uint16_t)ez_clamp((int32_t)((i * sx + (sx >> 1)) >> 8), (int32_t)W - 1);
        for (uint32_t j = 0; j < K_OVH; j++) {
            uint32_t y = (uint32_t)ez_clamp((int32_t)((j * sy + (sy >> 1)) >> 8), (int32_t)H - 1);
            inval_rect(&f, 0, (int32_t)y, (int32_t)W, (int32_t)y + 1);
            const volatile uint8_t *row = (const volatile uint8_t *)(uintptr_t)(f.img + y * f.stride);
            volatile uint8_t *dst = (volatile uint8_t *)(uintptr_t)(o + 0x200u + j * K_OVW);
            for (uint32_t i = 0; i < K_OVW; i++)
                dst[i] = row[xi[i]];
        }
        /* Rohzeile: Start-Augenhoehe der Gesichtsbox (wie ez_geom), ab Boxanfang, 256 Byte ohne Unterabtastung */
        ys = (uint32_t)ez_clamp((f0->kbox[1] * 256 + f0->kbox[3] * 65) >> 8, (int32_t)H - 1);
        ns = W < K_STRIP ? W : K_STRIP;
        x0 = (uint32_t)ez_clamp(f0->kbox[0], (int32_t)(W - ns));
        inval_rect(&f, (int32_t)x0, (int32_t)ys, (int32_t)(x0 + ns), (int32_t)ys + 1);
        uint32_t row = f.img + ys * f.stride + x0;
        for (uint32_t i = 0; i < ns; i++)
            *(volatile uint8_t *)(uintptr_t)(o + 0x100u + i) = (uint8_t)RD8(row + i);
        r = frame_close(c->lvs, &f);
    }
    WR32(o + 0x0c, (uint32_t)(r & 0xFF) | (f.dsite & 0xFFu) << 8 | (f.ddtok ? f.ddt & 0xFFu : 0xFFu) << 16);
    WR32(o + 0x10, f.t0); WR32(o + 0x14, f.t1);
    WR32(o + 0x18, f.buf); WR32(o + 0x1c, f.img); WR32(o + 0x20, f.stride); WR32(o + 0x24, f.i0);
    WR32(o + 0x28, W); WR32(o + 0x2c, H); WR32(o + 0x30, sx); WR32(o + 0x34, sy);
    WR32(o + 0x38, ys); WR32(o + 0x3c, x0); WR32(o + 0x40, ns); WR32(o + 0x44, r ? 0u : 1u);
    k_end(o, K_OVTAIL, n);
}
#endif

#if FD3_STAB
/* ==== 1.68 (notes/stage_fd3.md 21.4): zeitliche Stabilisierung, Referenz tools/fd3/stab_ref.py =====================
 * Zustand Block +0x450..+0x47F (b->stab[12], nur FDS-Task), Zaehler +0x380..+0x38F (tfree..mtid, ohne Tracker frei):
 * [0] gehalten, [1] Ausreisser -> gehalten, [2] Kandidat bestaetigt (Wechsel), [3] Zustand verworfen.
 * Paar relativ zur Q-Gesichtsbox (Q12), folgt damit der Box. */
#define STAB_MAGIC  0x57AB1680u
#define STAB_N      10u                 /* max. Ergebnisse seit der letzten Uebernahme */
#define STAB_MS     800u                /* max. ms seit der letzten Uebernahme */
#define STAB_DEV_Q8 77                  /* Ausreisser: Abweichung > 0,30 x Augenabstand */

static uint32_t st_chk(const uint32_t *w)
{
    uint32_t c = STAB_MAGIC;
    for (uint32_t i = 0; i < 11; i++) c ^= w[i];
    return c;
}

static int32_t st_s16(uint32_t v) { return (int32_t)(int16_t)(uint16_t)(v & 0xFFFFu); }
static uint32_t st_pack(uint32_t a, uint32_t b) { return (a & 0xFFFFu) | (b & 0xFFFFu) << 16; }

static uint32_t st_rel(int32_t q, int32_t o, uint32_t size)
{
    int32_t d = q - o;
    if (d <= 0) return 0;
    uint32_t v = udiv32((uint32_t)d << 12, size);
    return v > 4096u ? 4096u : v;
}

static int32_t st_abs(int32_t r, int32_t o, int32_t size)
{
    int32_t v = o + ((r * size) >> 12);
    return v > o + size - 1 ? o + size - 1 : v;
}

static void st_store(uint32_t *w, uint32_t i, const int32_t *q, int32_t kx, int32_t ky, int32_t QX, int32_t QY,
                     uint32_t Wq, uint32_t Hq)
{
    w[i] = st_pack(st_rel(q[0], QX, Wq), st_rel(q[1], QY, Hq));
    w[i + 1] = st_pack(st_rel(q[2], QX, Wq), st_rel(q[3], QY, Hq));
    uint32_t a = udiv32((uint32_t)kx << 12, Wq), c = udiv32((uint32_t)ky << 12, Hq);
    w[i + 2] = st_pack(a > 0xFFFFu ? 0xFFFFu : a, c > 0xFFFFu ? 0xFFFFu : c);
}

static int32_t st_dev(const int32_t *a, const int32_t *b)
{
    int32_t d0 = iabs(a[0] - b[0]) + iabs(a[1] - b[1]), d1 = iabs(a[2] - b[2]) + iabs(a[3] - b[3]);
    return d0 > d1 ? d0 : d1;
}

/* Rueckgabe 1 = Paar ausgeben (oq, okx, oky); *mode wie stab_ref.step. */
__attribute__((noinline))
static int stab_step(fd3_blk *b, uint32_t R, int r, const int32_t *q, int32_t kx, int32_t ky, uint32_t ts, int ts_ok,
                     int32_t *oq, int32_t *okx, int32_t *oky, int32_t *mode)
{
    uint32_t w[12];
    for (uint32_t i = 0; i < 12; i++) w[i] = b->stab[i];
    volatile uint32_t *ctr = &b->tfree;
    if (w[11] != st_chk(w))
        for (uint32_t i = 0; i < 12; i++) w[i] = 0;
    uint32_t QXu = RD32(R), QYu = RD32(R + 4), Wq = RD32(R + 8), Hq = RD32(R + 12), rid = RD32(R + 0x14);
    uint32_t pc = b->pcnt;
    int32_t QX = (int32_t)QXu, QY = (int32_t)QYu;
    uint32_t valid = w[0] & 1u;
    int out = 0;
    *mode = 0;
    int hold_ok = r == R_CON || r == R_FLT || r == R_RNG || r == R_TIM || r == R_BOX;
    if (Wq == 0 || Hq == 0 || Wq > 0x7FFFu || Hq > 0x7FFFu || QXu > 0x7FFFu || QYu > 0x7FFFu || !ts_ok ||
        !(r == R_OK || hold_ok)) {
        if (valid) ctr[3]++;
        for (uint32_t i = 0; i < 12; i++) w[i] = 0;
    } else {
        uint32_t sw = w[7] & 0xFFFFu, sh = w[7] >> 16;
        int same = valid && w[1] == rid && 3u * Wq >= 2u * sw && 2u * Wq <= 3u * sw && 3u * Hq >= 2u * sh &&
                   2u * Hq <= 3u * sh && pc - w[3] <= STAB_N && ts - w[2] <= STAB_MS;
        if (valid && !same) {
            ctr[3]++;
            for (uint32_t i = 0; i < 12; i++) w[i] = 0;
            valid = 0;
        }
        int acc = 0, held = 0;
        if (r == R_OK) {
            if (!valid) { acc = 1; *mode = 1; }
            else {
                int32_t n0[4], h[4], p[4];
                n0[0] = (int32_t)st_rel(q[0], QX, Wq); n0[1] = (int32_t)st_rel(q[1], QY, Hq);
                n0[2] = (int32_t)st_rel(q[2], QX, Wq); n0[3] = (int32_t)st_rel(q[3], QY, Hq);
                h[0] = st_s16(w[4]); h[1] = st_s16(w[4] >> 16); h[2] = st_s16(w[5]); h[3] = st_s16(w[5] >> 16);
                p[0] = st_s16(w[8]); p[1] = st_s16(w[8] >> 16); p[2] = st_s16(w[9]); p[3] = st_s16(w[9] >> 16);
                int32_t thr = ((iabs(h[2] - h[0]) + iabs(h[3] - h[1])) * STAB_DEV_Q8) >> 8;
                if (st_dev(n0, h) <= thr) { acc = 1; *mode = 1; }
                else if ((w[0] & 2u) && (w[0] >> 16) == ((pc - 1u) & 0xFFFFu) && st_dev(n0, p) <= thr) {
                    acc = 1; *mode = 4; ctr[2]++;
                } else {
                    st_store(w, 8, q, kx, ky, QX, QY, Wq, Hq);
                    w[0] = (w[0] & 1u) | 2u | (pc & 0xFFFFu) << 16;
                    ctr[1]++;
                    held = 1; *mode = 3;
                }
            }
        } else if (valid) {
            ctr[0]++;
            held = 1; *mode = 2;
        }
        if (acc) {
            w[0] = 1; w[1] = rid; w[2] = ts; w[3] = pc;
            st_store(w, 4, q, kx, ky, QX, QY, Wq, Hq);
            w[7] = st_pack(Wq, Hq);
            w[8] = 0; w[9] = 0; w[10] = 0;
            oq[0] = q[0]; oq[1] = q[1]; oq[2] = q[2]; oq[3] = q[3]; *okx = kx; *oky = ky;
            out = 1;
        } else if (held) {
            oq[0] = st_abs(st_s16(w[4]), QX, (int32_t)Wq); oq[1] = st_abs(st_s16(w[4] >> 16), QY, (int32_t)Hq);
            oq[2] = st_abs(st_s16(w[5]), QX, (int32_t)Wq); oq[3] = st_abs(st_s16(w[5] >> 16), QY, (int32_t)Hq);
            int32_t a = (int32_t)(((w[6] & 0xFFFFu) * Wq) >> 12), c = (int32_t)(((w[6] >> 16) * Hq) >> 12);
            *okx = a < 1 ? 1 : a; *oky = c < 1 ? 1 : c;
            out = 1;
        }
    }
    w[11] = st_chk(w);
    for (uint32_t i = 0; i < 12; i++) b->stab[i] = w[i];
    return out;
}
#endif

__attribute__((section(".text.fd3_pre")))
uint32_t fd3_pre(fd3_ctx *c)
{
    uint32_t ts = 0;
    int ts_ok = otm_ms(&ts);
    fd3_blk *b = get_blk(c->lvs, 1);
    if (!b) return c->rec;
    b->subst = 0;
    b->fbusy = 1;
    DMB();
    b->pcnt++;
    tact_update(b, ts, ts_ok);
    /* Seitenzuordnung der AHFD-Slots merken (fuer den w==0-Fall, review_fd3_producer N2): Bit0 gueltig,
     * Bit1 = Auge1 (+0x1c) liegt rechts im Bild */
    {
        uint32_t R = c->rec;
        uint32_t w1 = RD32(R + 0x24), w2 = RD32(R + 0x34);
        if (w1 && w2) {
            uint32_t c1 = RD32(R + 0x1c) + (w1 >> 1), c2 = RD32(R + 0x2c) + (w2 >> 1);
            if (c1 != c2) b->lmap = 1u | (c1 > c2 ? 2u : 0u);
        }
    }
#if FD3_TRACK
    task_setup(b, c->lvs);
#endif
    fd3_frm f;
    int32_t q[4];
    fd3_eye eyes[2];
#if FD3_DIAG
    f.dsite = 0; f.dptr = 0; f.dloc = 0; f.ddt = 0; f.ddtok = 0;
#endif
#if FD3_FAST
    f.t1 = 0; f.dcm = 0; f.dcmok = 0;
#endif
#if FD3_CROP
    f.ksrch = 0;
#endif
#if FD3_GRP || FD3_STAB
    f.kgsel = 0; f.ksmode = 0;
#endif
#if FD3_RAM
    f.kram = 0;
#endif
#if FD3_NEAR
    f.kyaw = 0; f.knear = 0;
#endif
#if FD3_TRACK
    uint32_t gen0 = b->gen;
    mb_begin(b);
#endif
#if FD3_FAST
    int r = locate(c, &f, q, eyes, b);
#if FD3_CROP
    int r0 = r;
#endif
#else
    int r = locate(c, &f, q, eyes);
#endif
#if FD3_STAB
    /* 1.68: Ausgabepaar aus der Stabilisierung (A uebernommen, gehalten oder Ausreisser -> gehalten) */
    int32_t sq[4] = { 0, 0, 0, 0 }, skx = 1, sky = 1;
    f.ksmode = 0;
    {
        int32_t kx0 = 1, ky0 = 1;
        if (r == R_OK) {
            int32_t kf = (iabs(f.kfq[2] - f.kfq[0]) + iabs(f.kfq[3] - f.kfq[1])) >> 2;
            kx0 = (int32_t)udiv32((uint32_t)kf * f.QW + (f.fdW << 7), f.fdW << 8);
            ky0 = (int32_t)udiv32((uint32_t)kf * f.QH + (f.fdH << 7), f.fdH << 8);
            if (kx0 < 1) kx0 = 1;
            if (ky0 < 1) ky0 = 1;
        }
        int32_t sm;
        int so = stab_step(b, c->rec, r, q, kx0, ky0, ts, ts_ok, sq, &skx, &sky, &sm);
        f.ksmode = sm | so << 8;
    }
#if FD3_NEAR
    f.knear = nr_step(b, c, &f.kyaw);                      /* 1.72: Vorgabe nahes Auge (Hysterese NR_N) */
#endif
#define QQ sq
    if (f.ksmode >> 8) {
#else
#define QQ q
    if (r == R_OK) {
#endif
        /* Slot-Zuordnung zu den AHFD-Augen (Auge1 = Record +0x1c): naechstgelegene, sonst Auge1 = links im Bild */
        uint32_t R = c->rec;
        uint32_t w1 = RD32(R + 0x24), w2 = RD32(R + 0x34);
        int32_t a1x = (int32_t)(RD32(R + 0x1c) + (w1 >> 1)), a1y = (int32_t)(RD32(R + 0x20) + (RD32(R + 0x28) >> 1));
        int32_t a2x = (int32_t)(RD32(R + 0x2c) + (w2 >> 1)), a2y = (int32_t)(RD32(R + 0x30) + (RD32(R + 0x38) >> 1));
        int32_t d01 = iabs(QQ[0] - a1x) + iabs(QQ[1] - a1y), d11 = iabs(QQ[2] - a1x) + iabs(QQ[3] - a1y);
        int32_t d02 = iabs(QQ[0] - a2x) + iabs(QQ[1] - a2y), d12 = iabs(QQ[2] - a2x) + iabs(QQ[3] - a2y);
        int swap;
        if (w1 && w2) swap = d01 + d12 > d11 + d02;
        else if (w1) swap = d01 > d11;
        else if (w2) swap = d12 > d02;
        else swap = (b->lmap & 1u) ? (int)((b->lmap >> 1) & 1u) : 0;
        int32_t s1x = swap ? QQ[2] : QQ[0], s1y = swap ? QQ[3] : QQ[1];
        int32_t s2x = swap ? QQ[0] : QQ[2], s2y = swap ? QQ[1] : QQ[3];
#if FD3_ANISO
        /* 1.66: Augenbox = Quadrat in FD-Pixeln (Kantenhalbe (|du|+|dv|)/4, wie AHFD-Augenboxen), je Achse wie
         * FUN_02752a08 in den Q-Raum (Q ist anisotrop: QW/fdW != QH/fdH); Mitte bleibt exakt (s1, s2). */
#if FD3_STAB
        int32_t kx = skx, ky = sky;
#else
        int32_t kf = (iabs(f.kfq[2] - f.kfq[0]) + iabs(f.kfq[3] - f.kfq[1])) >> 2;
        int32_t kx = (int32_t)udiv32((uint32_t)kf * f.QW + (f.fdW << 7), f.fdW << 8);
        int32_t ky = (int32_t)udiv32((uint32_t)kf * f.QH + (f.fdH << 7), f.fdH << 8);
        if (kx < 1) kx = 1;
        if (ky < 1) ky = 1;
#endif
        if (kx > s1x) kx = s1x;
        if (kx > s2x) kx = s2x;
        if (ky > s1y) ky = s1y;
        if (ky > s2y) ky = s2y;
#if FD3_STAB
        if (kx < 1 || ky < 1) { if (r == R_OK) r = R_BOX; }
#else
        if (kx < 1 || ky < 1) r = R_BOX;
#endif
        else {
            uint32_t a = (uint32_t)(uintptr_t)b->rec;
            for (uint32_t i = 0; i < 0x3c; i += 4) WR32(a + i, RD32(R + i));
#if FD3_NEAR
            nr_force(b, (f.knear >> 8) & 0xFF, &s1x, &s1y, &s2x, &s2y);
            f.knear |= 1 << 16;
#endif
            WR32(a + 0x1c, s1x - kx); WR32(a + 0x20, s1y - ky); WR32(a + 0x24, 2 * kx); WR32(a + 0x28, 2 * ky);
            WR32(a + 0x2c, s2x - kx); WR32(a + 0x30, s2y - ky); WR32(a + 0x34, 2 * kx); WR32(a + 0x38, 2 * ky);
#else
        int32_t k = (iabs(q[2] - q[0]) + iabs(q[3] - q[1])) >> 2;
        if (k < 1) k = 1;
        int32_t mn = s1x;
        if (s1y < mn) mn = s1y;
        if (s2x < mn) mn = s2x;
        if (s2y < mn) mn = s2y;
        if (k > mn) k = mn;
        if (k < 1) r = R_BOX;
        else {
            uint32_t a = (uint32_t)(uintptr_t)b->rec;
            for (uint32_t i = 0; i < 0x3c; i += 4) WR32(a + i, RD32(R + i));
            WR32(a + 0x1c, s1x - k); WR32(a + 0x20, s1y - k); WR32(a + 0x24, 2 * k); WR32(a + 0x28, 2 * k);
            WR32(a + 0x2c, s2x - k); WR32(a + 0x30, s2y - k); WR32(a + 0x34, 2 * k); WR32(a + 0x38, 2 * k);
#endif
            b->subst = 1;
#if FD3_TRACK
            /* Re-Anker: Tracker-Zustand auf dem Bild dieses Durchlaufs vorbereiten (vor dem Veroeffentlichen
             * erneut Riss pruefen) */
            volatile fd3_geo *g = &b->mgeo;
            g->fdW = f.fdW; g->fdH = f.fdH; g->hd = f.hd; g->vd = f.vd; g->offX = f.offX; g->offY = f.offY;
            g->cW = f.cW; g->cH = f.cH; g->QW = f.QW; g->QH = f.QH; g->W = f.W; g->H = f.H;
            g->aH = RD16(c->pfds + 6); g->aV = RD16(c->pfds + 8);
            g->wb = c->wb; g->hb = c->hb; g->wq = c->wq; g->hq = c->hq; g->ox = c->ox; g->oy = c->oy;
            g->crop = (RD8(c->lvs + 0x9d80u) == 1 && c->crop_a == 0) ? 1u : 0u;   /* wie conv() */
            b->mmap = (uint32_t)swap;
            /* Bildbereich ist in diesem Durchlauf schon invalidiert (Gesichtsbox +- 1/8) */
            if (f.buf == RD32(f.slot) && c->crop_p == c->lvs + 0x9d80u) {
                eye_track_init((et_state *)(uintptr_t)b->mst, (const uint8_t *)(uintptr_t)f.img, (int)f.stride,
                               (int)f.W, (int)f.H, eyes, &ETP);
                b->mpcnt = b->pcnt;
                b->mms = f.t0;
                b->mgen = gen0;
                b->mtid = RD32(R + 0x14);
                if (frame_close(c->lvs, &f) == 0 && b->gen == gen0)
                    mb_publish(b);
            }
#endif
        }
    }
#if FD3_CROP
    crop_snap(b, c, &f, r, r0, q, eyes);                   /* 1.64: nur Speicherkopie, nach der Suche */
#endif
#if FD3_DIAG
    dg_update(b, r, &f);
#endif
    diag_update(b, r, ts, ts_ok);
#if FD3_FAST && !FD3_LL
    if ((b->pcnt & (FD3_CAL_EVERY - 1u)) == 0)             /* selten: CPU-/Modell-Eichung (je ~FD3_CAL_K ms) */
        cal_run(b);
#endif
#if FD3_CROP
    crop_ov(b, c, &f);                                     /* 1.64: selten, eigene Ring-/Zeitpruefung */
#endif
#if FD3_RAM
    r_step(b);                                             /* 1.70: RAM-Modellkopie anlegen/kopieren/pruefen */
#endif
    return b->subst ? (uint32_t)(uintptr_t)b->rec : c->rec;
}

__attribute__((section(".text.fd3_sel")))
void fd3_sel(e2_ctx_t *c)
{
    fd3_blk *b = get_blk(c->lvs, 0);
#if FD3_FAST
    (void)b;                                                /* 1.60: eye2 aus (nie gerufen); ex/ey = Stufe 13 */
    return;
#else
    if (b && b->subst) {
        uint32_t S = c->lvs + OFF_EYE2S;                    /* eye2 startet neu, sobald fd3 nicht mehr ersetzt */
        WR32(S + 4, 0); WR32(S + 8, 0); WR32(S + 12, 0); WR32(S, 0);
        return;
    }
    eye2_step(c);
#endif
}

__attribute__((section(".text.fd3_post")))
void fd3_post(uint32_t lvs)
{
    fd3_blk *b = get_blk(lvs, 0);
    if (!b) return;
    DMB();
    b->fbusy = 0;
}

/* ---- Menue (GUI-Task): 7 Zeichen + NUL nach dst ---- */
static char *dec2(char *p, uint32_t v)
{
    if (v > 99) v = 99;
    uint32_t t = 0;
    while (v >= 10) { v -= 10; t++; }
    p[0] = (char)('0' + t);
    p[1] = (char)('0' + v);
    return p + 2;
}

static char b36(uint32_t v)
{
    if (v > 35) v = 35;
    return (char)(v < 10 ? '0' + v : 'A' + v - 10);
}

static char letter(uint32_t v)
{
    v &= 0xFFu;
    return (v >= 'A' && v <= 'Z') ? (char)v : 'N';
}

#if FD3_DIAG
/* ---- 1.56 Menue-Ansichten (GUI-Task, liest nur; schreibt ausser dem Ansichtszaehler nichts) ---- */
static char hexc(uint32_t v)
{
    v &= 15u;
    return (char)(v < 10 ? '0' + v : 'A' + v - 10);
}

/* n Dezimalstellen (v < 10^n vorausgesetzt, sonst Ziffern > 9 werden auf 9 geklemmt) */
static void decn(char *p, uint32_t v, int n)
{
    for (int i = n - 1; i >= 0; i--) {
        uint32_t pw = 1, d = 0;
        for (int j = 0; j < i; j++) pw *= 10u;
        while (v >= pw && d < 9) { v -= pw; d++; }
        *p++ = (char)('0' + d);
    }
}

/* 5 Zeichen: ":NNNN" fuer v <= 9999, sonst "NNNNN" (v <= 65535) */
static void num5(char *p, uint32_t v)
{
    if (v > 9999u) decn(p, v, 5);
    else { p[0] = ':'; decn(p + 1, v, 4); }
}

static void hex4(char *p, uint32_t v)
{
    p[0] = hexc(v >> 12); p[1] = hexc(v >> 8); p[2] = hexc(v >> 4); p[3] = hexc(v);
}

static char sitec(uint32_t s, uint32_t max)
{
    return (s >= 1 && s <= max) ? b36(s) : 'N';
}

/* Ansicht k (falls vorhanden) nach t[0..6] schreiben; Rueckgabe Anzahl der aktiven Ansichten */
static uint32_t dg_views(fd3_blk *b, uint32_t lvs, uint32_t d1, uint32_t d2, uint32_t k, char *t)
{
    uint32_t n = 0;
    if (n++ == k) {                                       /* "OO/NNgT" wie 1.52 */
        char *p = dec2(t, d1 & 0xFFu);
        *p++ = '/';
        p = dec2(p, (d1 >> 8) & 0xFFu);
        *p++ = letter(d1 >> 16);
        *p = b36(d1 >> 24);
    }
    if (n++ == k) {                                       /* "F.f:MMM" wie 1.52 */
        uint32_t f10 = ((d2 & 0xFFFFu) * 10u + 8u) >> 4, m = d2 >> 16;
        if (f10 > 99) f10 = 99;
        if (m > 999) m = 999;
        uint32_t fi = 0;
        while (f10 >= 10) { f10 -= 10; fi++; }
        t[0] = (char)('0' + fi); t[1] = '.'; t[2] = (char)('0' + f10); t[3] = ':';
        decn(t + 4, m, 3);
    }
    if (n++ == k) {                                       /* "YNNN:TT" eye_locate-Aufrufe, max. ms Fenster */
        uint32_t lc = b->dlcnt, lm = b->dlms;
        t[0] = 'Y';
        decn(t + 1, lc > 999 ? 999 : lc, 3);
        t[4] = ':';
        decn(t + 5, lm > 99 ? 99 : lm, 2);
    }
    for (uint32_t i = 0; i < 12; i++) {                   /* "Hg:NNNN" Histogramm, nur Gruende > 0 */
        uint32_t v = b->dhist[i];
        if (v && n++ == k) { t[0] = 'H'; t[1] = (char)DG_KEYC(i); num5(t + 2, v); }
    }
    for (uint32_t s = 1; s <= 5; s++) {                   /* "Qs:NNNN" 'Q' je Stelle, nur > 0 */
        uint32_t v = b->dqcnt[s - 1];
        if (v && n++ == k) { t[0] = 'Q'; t[1] = (char)('0' + s); num5(t + 2, v); }
    }
    uint32_t fs = b->dqfsite;
    if (fs) {                                             /* "Es:HHHH" / "Es.HHHH" erster 'Q'-Zeiger */
        uint32_t fp = b->dqfptr;
        for (uint32_t h = 0; h < 2; h++)
            if (n++ == k) { t[0] = 'E'; t[1] = sitec(fs, 5); t[2] = h ? '.' : ':'; hex4(t + 3, h ? fp : fp >> 16); }
    }
    uint32_t ls = b->dqlsite, lp = b->dqlptr, lk = b->dqlchk;
    if (ls | lp | lk) {                                   /* "Ls:HHHH" / "Ls.HHHH" letzter 'Q'-Zeiger */
        int ok = lk == (lp ^ ls ^ FD3_DG_QMAGIC) && ls >= 1 && ls <= 5;
        for (uint32_t h = 0; h < 2; h++)
            if (n++ == k) {
                t[0] = 'L'; t[1] = ok ? (char)('0' + ls) : 'N'; t[2] = h ? '.' : ':';
                if (ok) hex4(t + 3, h ? lp : lp >> 16);
                else { t[3] = '.'; t[4] = '.'; t[5] = '.'; t[6] = '.'; }
            }
    }
    for (uint32_t j = 0; j < 4; j++) {                    /* "WgF/L:m" Stellen G/R/K/T: erste/letzte, Anzahl */
        uint32_t sf = b->dsf[j];
        if (sf && n++ == k) {
            uint32_t mk = b->dsmask[j], c = 0;
            for (uint32_t x = 1; x <= 15; x++) c += (mk >> x) & 1u;
            t[0] = 'W'; t[1] = (char)DG_WKEYC(j); t[2] = sitec(sf, DG_WMAX(j)); t[3] = '/';
            t[4] = sitec(b->dsl[j], DG_WMAX(j));
            t[5] = ':'; t[6] = (char)('0' + (c > 9 ? 9 : c));
        }
    }
#if FD3_FAST
    if (n++ == k) {                                       /* "ZNNN:TT" Rechnungen auf der Kopie, max. Rechenfenster ms */
        uint32_t zc = 0;
        for (uint32_t i = 0; i < 5; i++) zc += b->dcm[i];
        uint32_t zm = b->dcmax;
        t[0] = 'Z';
        decn(t + 1, zc > 999 ? 999 : zc, 3);
        t[4] = ':';
        decn(t + 5, zm > 99 ? 99 : zm, 2);
    }
    for (uint32_t i = 0; i < 10; i++) {                   /* "Uk:NNNN" Kopier-, "Rk:NNNN" Rechenfenster je Klasse */
        uint32_t v = i < 5 ? b->dcp[i] : b->dcm[i - 5];
        if (v && n++ == k) { t[0] = i < 5 ? 'U' : 'R'; t[1] = (char)('1' + (i < 5 ? i : i - 5)); num5(t + 2, v); }
    }
    if (b->dcal) {                                        /* "PU/PT/PO", "MU/MT/MO": Eichung, 0,1 M Insn/s */
        for (uint32_t i = 0; i < 6; i++)
            if (n++ == k) {
                uint32_t c = b->cal[i];
                if (c > 100000u) c = 100000u;
                /* CPU: c * 2048 Insn / K ms; Modell: c * 1280 Insn / K ms -> Einheit 0,1 M Insn/s */
                uint32_t v = udiv32(c * (i < 3 ? 20480u : 12800u) + FD3_CAL_K * 500u, FD3_CAL_K * 1000u);
                t[0] = i < 3 ? 'P' : 'M'; t[1] = (char)pk8(0x004F5455u, 0, 0, i < 3 ? i : i - 3);   /* U T O */
                num5(t + 2, v > 65535u ? 65535u : v);
            }
    }
    (void)lvs;
#else
    if (n++ == k) {                                       /* "JUURRgT" eye2 EYE2D lvs+0x83D8 */
        uint32_t e0 = RD32(lvs + 0x83D8u), e1 = RD32(lvs + 0x83DCu), e2 = RD32(lvs + 0x83E0u);
        if (e0 == (e1 ^ e2 ^ 0xE2440000u) && (e1 & 0xFFFFu) <= 99 && (e1 >> 16) <= 99) {
            uint32_t tm = (e2 >> 8) & 0xFFu;
            t[0] = 'J';
            dec2(t + 1, e1 & 0xFFFFu);
            dec2(t + 3, e1 >> 16);
            t[5] = letter(e2);
            t[6] = hexc(tm > 15 ? 15 : tm);
        } else {
            t[0] = 'J'; t[1] = 'N'; t[2] = 'O'; t[3] = 'D'; t[4] = 'A'; t[5] = 'T'; t[6] = 'A';
        }
    }
#endif
    return n;
}
#endif

__attribute__((section(".text.fd3_menu")))
void fd3_menu(uint32_t lvs, char *dst)
{
    char t[8];                                          /* nur Zeichen aus s14.ALLOWED_CHARS */
    t[0] = 'N'; t[1] = 'O'; t[2] = '.'; t[3] = 'M'; t[4] = 'E'; t[5] = 'M'; t[6] = '.'; t[7] = 0;
#if FD3_STAB
    /* 1.68: Einsprung +0x0c/+0x1c ist seit 1.62 tot (Menue ueber HMENS -> FD3SC, CAVEV3/HVER3 nicht im Image);
     * ohne dg_views passt FD3CS in den Slot 0x7000. Feste Ausgabe "FD3.SC." */
    (void)lvs;
    t[0] = 'F'; t[1] = 'D'; t[2] = '3'; t[3] = '.'; t[4] = 'S'; t[5] = 'C'; t[6] = '.';
    fd3_blk *b = 0;
#else
    fd3_blk *b = get_blk(lvs, 0);
#endif
    if (b) {
        uint32_t a = (uint32_t)(uintptr_t)b;
        uint32_t d1 = RD32(a + 0x14), d2 = RD32(a + 0x18), d3 = RD32(a + 0x1c);
        int dok = RD32(a + 0x10) == (d1 ^ d2 ^ d3 ^ FD3_DIAG_MAGIC);
        if (!dok) { d1 = 'N' << 16; d2 = 0; }
#if FD3_DIAG
        uint32_t v = b->view;
        uint32_t nv = dg_views(b, lvs, d1, d2, v, t);
        if (v >= nv) { v = 0; dg_views(b, lvs, d1, d2, 0, t); }
        b->view = v + 1 >= nv ? 0 : v + 1;
        (void)d3;
#else
        uint32_t nv = FD3_TRACK ? 4u : 2u;
        uint32_t v = b->view;
        if (v >= nv) v = 0;
        b->view = v + 1 >= nv ? 0 : v + 1;
        if (v == 0) {                                     /* "OO/NNgT" */
            char *p = dec2(t, d1 & 0xFFu);
            *p++ = '/';
            p = dec2(p, (d1 >> 8) & 0xFFu);
            *p++ = letter(d1 >> 16);
            *p = b36(d1 >> 24);
        } else if (v == 1) {                              /* "F.f:MMM" Frames/FD-Ergebnis, ms/FD-Ergebnis */
            uint32_t f10 = ((d2 & 0xFFFFu) * 10u + 8u) >> 4, m = d2 >> 16;
            if (f10 > 99) f10 = 99;
            if (m > 999) m = 999;
            uint32_t fi = 0;
            while (f10 >= 10) { f10 -= 10; fi++; }
            t[0] = (char)('0' + fi); t[1] = '.'; t[2] = (char)('0' + f10); t[3] = ':';
            uint32_t h = 0;
            while (m >= 100) { m -= 100; h++; }
            t[4] = (char)('0' + h);
            dec2(t + 5, m);
        }
#if FD3_TRACK
        else if (v == 3) {                                /* "IDfffse" freie Task-IDs, tstate, qerr (Runde 3, N3) */
            uint32_t fr = b->tfree, ts = b->tstate, qe = b->qerr;
            t[0] = 'I'; t[1] = 'D';
            if (fr > 999 || ts == 0) { t[2] = '.'; t[3] = '.'; t[4] = '.'; }
            else {
                uint32_t h = 0;
                while (fr >= 100) { fr -= 100; h++; }
                t[2] = (char)('0' + h);
                dec2(t + 3, fr);
            }
            t[5] = (char)('0' + (ts > 9 ? 9 : ts));
            t[6] = (char)('0' + (qe > 9 ? 9 : qe));
        } else if (b->tstate != 3) {                      /* "TASK:st" Task nicht (oder noch nicht) gestartet */
            uint32_t ts = b->tstate, tt = b->ttries;
            t[0] = 'T'; t[1] = 'A'; t[2] = 'S'; t[3] = 'K'; t[4] = ':';
            t[5] = (char)('0' + (ts > 9 ? 9 : ts));
            t[6] = (char)('0' + (tt > 9 ? 9 : tt));
        } else {                                          /* "TT:LLsq" Tracker ok/verloren, Zustand, Quiesce-TO */
            uint32_t t1 = b->t1, tc = b->tchk;
            if (tc != (t1 ^ FD3_TRK_MAGIC) || (t1 & 0xFFu) > 99 || ((t1 >> 8) & 0xFFu) > 99) t1 = 'N' << 16;
            char *p = dec2(t, t1 & 0xFFu);
            *p++ = ':';
            p = dec2(p, (t1 >> 8) & 0xFFu);
            *p++ = letter(t1 >> 16);
            uint32_t qt = b->qto, qc = b->qchk;
            if (qc != (qt ^ FD3_TRK_MAGIC)) qt = 0;
            *p = (char)('0' + (qt > 9 ? 9 : qt));
        }
#endif
#endif /* FD3_DIAG */
    }
    for (int i = 0; i < 8; i++) dst[i] = t[i];
}

#if FD3_TRACK
/* ---- LV-Task: pro neuem Hauptframe (Hook 0x02673a40, nach der Ring-Weiterschaltung) nur Flag setzen ---- */
__attribute__((section(".text.fd3_frame")))
void fd3_frame(uint32_t lvs)
{
    fd3_blk *b = get_blk(lvs, 0);
    if (!b || b->tstate != 3) return;
    b->run = 1;
    b->fseq++;
    DMB();
    fw_set_flg((void *)(uintptr_t)&b->flg, 1);
}

/* ---- LV-Task: vor jeder Freigabe der LV-Puffer (FUN_0266510c): Tracker anhalten und Leerlauf abwarten ---- */
__attribute__((section(".text.fd3_quiesce")))
void fd3_quiesce(uint32_t lvs)
{
    fd3_blk *b = get_blk(lvs, 0);
    if (!b) return;
    b->run = 0;
    b->gen++;                                         /* LV-Generation: alter Tracker-Zustand gilt nicht mehr */
    DMB();
    if (b->tstate != 3 || !b->tbusy) return;
    /* Tracker rechnet: Prioritaet knapp unter LV anheben (keine Inversion durch Tasks 0xA..0x15), Grenze in echter
     * Zeit (tk_get_otm, ms), Rueckweg der Prioritaet in jedem Pfad */
    uint32_t t0 = 0, t = 0, i = 0;
    int tok = otm_ms(&t0);
    int boosted = fw_chg_pri((void *)(uintptr_t)&b->tobj, FD3_QPRIO) == 1;
    while (b->tbusy && i < 2 * FD3_QWAIT_MS) {              /* Zaehler-Notbremse (Runde 3, N4) */
        if (tok) {
            if (!otm_ms(&t) || t - t0 >= FD3_QWAIT_MS) break;
        } else if (i >= FD3_QWAIT_MS) break;
        if (fw_dly_tsk(1) != 1) break;
        i++;
    }
    if (boosted && fw_rst_pri((void *)(uintptr_t)&b->tobj) != 1) {
        uint32_t e = b->qerr;
        b->qerr = e < 255 ? e + 1 : e;
    }
    if (b->tbusy) {
        uint32_t qt = b->qto;
        if (b->qchk != (qt ^ FD3_TRK_MAGIC)) qt = 0;
        if (qt < 255) qt++;
        b->qto = qt;
        b->qchk = qt ^ FD3_TRK_MAGIC;
    }
}

/* Q (Integer) -> 720er-Raum: exakt conv() in CAVE4C (FUN_026639a0 point() + Crop) */
static uint32_t conv1(uint32_t xq, uint32_t a, uint32_t wb, uint32_t wq, uint32_t o, uint32_t crop)
{
    uint32_t X = udiv32(a * (xq * wb + (wq >> 1)), wq * 1000u) + udiv32((1000u - a) * wb, 2000u) + o;
    if (crop) {
        uint32_t m = udiv32(wb * 5u + 50u, 100u);
        X = X > m ? X - m : 0;
    }
    return X;
}

/* Tracker-Diagnose (Tracker-Task): t1 = ok | lost<<8 | Zustand<<16 */
static void trk_diag(fd3_blk *b, int ok, int lost, uint32_t st)
{
    uint32_t t1 = b->t1;
    if (b->tchk != (t1 ^ FD3_TRK_MAGIC) || (t1 & 0xFFu) > 99 || ((t1 >> 8) & 0xFFu) > 99) t1 = 0;
    uint32_t o = t1 & 0xFFu, l = (t1 >> 8) & 0xFFu;
    if (ok && ++o >= 100) o = 0;
    if (lost && ++l >= 100) l = 0;
    t1 = o | l << 8 | (st & 0xFFu) << 16;
    b->t1 = t1;
    b->tchk = t1 ^ FD3_TRK_MAGIC;
}

/* Gepackten Augenpunkt schreiben (Format Stufe 12, Reihenfolge B, dmb, A wie CAVE4C) */
#ifndef FD3_HASH_K0
#define FD3_HASH_K0 0
#endif
#ifndef FD3_HASH_K
#define FD3_HASH_K 1
#endif
static void emit_point(uint32_t lvs, uint32_t px, uint32_t py)
{
    uint32_t c = (((px | py << 10) + FD3_HASH_K0) * FD3_HASH_K) >> 19;
    uint32_t A = px | (c & 0x3Fu) << 10, B = py | (c >> 6) << 9;
    DMB();
    WR16(lvs + 0x835Cu, B);
    WR16(lvs + 0x835Au, A);
}

static void trk_step(fd3_blk *b, uint32_t lvs)
{
    /* Postfach uebernehmen (Producer kann den Tracker nicht verdraengen: Prio 0x16 < 0x15) */
    uint32_t s = b->mseq;
    if (!(s & 1u) && s != b->tseq) {
        DMB();
        uint32_t *dg = (uint32_t *)(void *)&b->tgeo;
        const uint32_t *sg = (const uint32_t *)(const void *)&b->mgeo;
        for (uint32_t i = 0; i < sizeof(fd3_geo) / 4; i++) dg[i] = sg[i];
        for (uint32_t i = 0; i < 256; i++) b->tst[i] = b->mst[i];
        b->tmap = b->mmap;
        b->tpcnt = b->mpcnt; b->tgen = b->mgen; b->ttid = b->mtid; b->tms = b->mms;
        DMB();
        if (b->mseq == s) { b->tseq = s; b->tact = 1; trk_diag(b, 0, 0, 'I'); }
        else b->tact = 0;
    }
    if (!b->tact) return;
    /* veraltet (review_fd3_tracker M2/N2): LV neu gestartet (Generation) oder 2 Producer-Laeufe ohne Re-Anker */
    uint32_t gen0 = b->gen;
    if (gen0 != b->tgen || (FD3_AGE_RUNS && b->pcnt - b->tpcnt >= FD3_AGE_RUNS)) {
        b->tact = 0; trk_diag(b, 0, 1, 'V'); return;
    }
    const volatile fd3_geo *g = &b->tgeo;
    fd3_frm f;
    int r = geo_read(lvs, &f);
    if (!r && (f.W != g->W || f.H != g->H || f.fdW != g->fdW || f.fdH != g->fdH || f.hd != g->hd || f.vd != g->vd ||
               f.offX != g->offX || f.offY != g->offY || f.cW != g->cW || f.cH != g->cH || f.QW != g->QW ||
               f.QH != g->QH))
        r = R_GEO;
    if (!r) r = frame_open(lvs, &f);
    if (r) {
        if (r == R_GEO || r == R_SRC) b->tact = 0;          /* Betriebsart gewechselt: auf FD-Takt zurueck */
        trk_diag(b, 0, 0, (uint32_t)r);
        return;
    }
    /* Altersgrenze in echter Zeit seit dem letzten bestaetigten Anker (Runde 3, review_fd3_fixround N1) */
    if (FD3_AGE_MS && f.t0 - b->tms > FD3_AGE_MS) { b->tact = 0; trk_diag(b, 0, 1, 'V'); return; }
    et_state ws;
    uint8_t *wp = (uint8_t *)(void *)&ws;
    for (uint32_t i = 0; i < sizeof(et_state); i++) wp[i] = b->tst[i];
    if ((uint32_t)ws.magic != (uint32_t)ET_MAGIC) { b->tact = 0; trk_diag(b, 0, 1, 'L'); return; }
    /* Zustand plausibel (Muell-Schutz vor Ueberlaeufen): Augen im Bild +- 1 Bild, |u| <= 2048 px, |v| <= 256 px */
    int32_t lim = (int32_t)(f.W > f.H ? f.W : f.H) << 8;
    for (int k = 0; k < 4; k++)
        if (ws.e[k] < -lim || ws.e[k] > 2 * lim || ws.v[k] < -(256 << 8) || ws.v[k] > (256 << 8)) {
            b->tact = 0; trk_diag(b, 0, 1, 'G'); return;
        }
    int32_t dx = ws.e[2] - ws.e[0], dy = ws.e[3] - ws.e[1];
    if (dx <= 0 || dx > (4096 << 8) || dy < -(4096 << 8) || dy > (4096 << 8)) { b->tact = 0; trk_diag(b, 0, 1, 'G'); return; }
    int32_t iod = (iabs(dx) + iabs(dy)) >> 8;
    int32_t xa = ((ws.e[0] < ws.e[2] ? ws.e[0] : ws.e[2]) >> 8) - iod;
    int32_t xb = ((ws.e[0] < ws.e[2] ? ws.e[2] : ws.e[0]) >> 8) + iod + 1;
    int32_t ya = ((ws.e[1] < ws.e[3] ? ws.e[1] : ws.e[3]) >> 8) - iod;
    int32_t yb = ((ws.e[1] < ws.e[3] ? ws.e[3] : ws.e[1]) >> 8) + iod + 1;
    inval_rect(&f, xa, ya, xb, yb);
    fd3_eye out[2];
    int st = eye_track_step(&ws, (const uint8_t *)(uintptr_t)f.img, (int)f.stride, (int)f.W, (int)f.H, out, &ETP);
    r = frame_close(lvs, &f);
    if (!r && b->gen != gen0) r = 'V';
    if (r || !b->run) {                                 /* Zustand verworfen */
        if (r == 'V') b->tact = 0;
        trk_diag(b, 0, 0, r ? (uint32_t)r : 'S');
        return;
    }
    for (uint32_t i = 0; i < sizeof(et_state); i++) b->tst[i] = wp[i];
    if (st == ET_LOST) { b->tact = 0; trk_diag(b, 0, 1, 'L'); return; }
    trk_diag(b, st == ET_OK || st == ET_PARTIAL, 0, st == ET_OK ? 'O' : (st == ET_PARTIAL ? 'P' : 'H'));
    if (st != ET_OK && st != ET_PARTIAL) return;
    /* Ausgabe nur, wenn der Producer gerade nicht schreibt und sein Zustand gueltig ist */
    if (b->fbusy) return;
    uint32_t S = lvs + OFF_C4S;
    uint32_t w0 = RD32(S + 4), w1 = RD32(S + 8), w2 = RD32(S + 12), w3 = RD32(S + 16), ctrl = RD32(S + 20);
    if (RD32(S) != (w0 ^ w1 ^ w2 ^ w3 ^ ctrl ^ C4_MAGIC)) return;
    if (!((ctrl >> 24) & 1u)) return;
    if (w0 != b->ttid) { b->tact = 0; trk_diag(b, 0, 1, 'V'); return; }   /* anderes Gesicht als beim Anker */
    uint32_t X = RD16(lvs + 0x8352u), Y = RD16(lvs + 0x8354u), W = RD16(lvs + 0x8356u), H = RD16(lvs + 0x8358u);
    if (W == 0 || H == 0 || (X + (W >> 1) != (w1 & 0xFFFFu)) || (Y + (H >> 1) != (w1 >> 16)) || (W | H << 16) != w2)
        return;                                         /* Rechteck nicht das des letzten Producer-Laufs */
    /* letzter Producer-Punkt gueltig (Pruefsumme) und Eintrag 0 gueltig: nach "kein Gesicht" (CAVE5 loescht
     * 0x8350/0x835a/0x835c, auch zerrissen) wird nie ein Punkt wiederbelebt */
    uint32_t A0 = RD16(lvs + 0x835Au), B0 = RD16(lvs + 0x835Cu), ax = A0 & 0x3FFu, ay = B0 & 0x1FFu;
    if (((A0 >> 10) | (B0 >> 9) << 6) != ((((ax | ay << 10) + FD3_HASH_K0) * FD3_HASH_K) >> 19)) return;
    if (RD8(lvs + 0x8350u) != 1) return;
    uint32_t sel = ctrl & 0xFFu;
    int k = (int)((sel ^ b->tmap) & 1u);               /* Slot +0x1c (sel 0) = Tracker-Auge 0, ausser getauscht */
    if (out[k].conf <= 0) return;
    int32_t X8 = out[k].x_q4 << 4, Y8 = out[k].y_q4 << 4;
    if (X8 < 0 || Y8 < 0 || X8 >= (int32_t)(f.W << 8) || Y8 >= (int32_t)(f.H << 8)) return;
    int32_t u8 = img2fd(X8, g->fdW, g->hd, g->offX, g->cW), v8 = img2fd(Y8, g->fdH, g->vd, g->offY, g->cH);
    if (u8 < 0 || v8 < 0 || u8 >= (int32_t)(g->fdW << 8) || v8 >= (int32_t)(g->fdH << 8)) return;
    uint32_t xq = udiv32((uint32_t)u8 * g->QW + (g->fdW << 7), g->fdW << 8);
    uint32_t yq = udiv32((uint32_t)v8 * g->QH + (g->fdH << 7), g->fdH << 8);
    if (g->wq == 0 || g->hq == 0 || g->wq > 8192 || g->hq > 8192 || g->aH > 1000 || g->aV > 1000 ||
        g->wb > 1024 || g->hb > 1024 || g->ox > 1024 || g->oy > 1024)
        return;
    uint32_t ex = conv1(xq, g->aH, g->wb, g->wq, g->ox, g->crop);
    uint32_t ey = conv1(yq, g->aV, g->hb, g->hq, g->oy, g->crop);
    /* wie CAVE4C: Offset in 1/256 der Box, geklemmt 0..256, Punkt = Box + Offset */
    uint32_t rx = ex > X ? udiv32((ex - X) << 8, W) : 0, ry = ey > Y ? udiv32((ey - Y) << 8, H) : 0;
    if (rx > 256) rx = 256;
    if (ry > 256) ry = 256;
    uint32_t px = X + ((rx * W + 0x80u) >> 8), py = Y + ((ry * H + 0x80u) >> 8);
    if (px >= 1024 || py >= 512) return;
    if (b->fbusy || !b->run || b->gen != gen0) return;
    emit_point(lvs, px, py);
}

/* ---- eigener Task (Prio FD3_TASK_PRIO): wartet auf das Frame-Flag, ein Schritt pro Frame ---- */
__attribute__((section(".text.fd3_task")))
void fd3_task(fw_obj *o)
{
    fd3_blk *b = (fd3_blk *)(void *)((uint8_t *)o - __builtin_offsetof(fd3_blk_t, tobj));
    for (;;) {
        uint32_t p = 0;
        if (fw_wai_flg((void *)(uintptr_t)&b->flg, 1, &p, -1) != 1) { fw_dly_tsk(100); continue; }
        fw_clr_flg((void *)(uintptr_t)&b->flg, 1);
        b->tbusy = 1;
        DMB();
        if (b->run && b->magic == FD3_BLK_MAGIC)
            trk_step(b, b->lvs);
        DMB();
        b->tbusy = 0;
    }
}
#endif

/* ---- Runde 4: Menuezeile "Firmware-Info" (Screen 0x94, FUN_0245f62c). Hook HMEN 0x0245f710: `bl 0x0270b4bc`
 * (Text setzen, r0 = Widget, r1 = Text "Ver:x.yy" auf dem Aufruferstack) -> bl fd3_mline. Eigener Puffer im EIGENEN
 * Frame; 0x0270b4bc liest den Text nur waehrend des Aufrufs (Glyph-Zeiger je Zeichen in widget+0x20, kein
 * Merken des Zeigers) -> Stackpuffer zulaessig. Zeile: Original-Text (max 12 Zeichen) + ' ' + Zeigerstatus
 * (K ok, W Guard fehlt, X lvs == 0, J vtable falsch) + Ansicht (7 Zeichen, nur bei K). ---- */
extern void fw_set_text(uint32_t widget, const char *txt);      /* 0x0270B4BC */
#define MGR_GUARD 0x4041D9E8u
#define MGR_LVS   0x4048471Cu
#define LVS_VT    0x02A5EAE4u

__attribute__((section(".text.fd3_mline")))
void fd3_mline(uint32_t widget, const char *txt)
{
    char buf[32];
    int n = 0;
    if (txt)
        while (n < 12 && txt[n]) { buf[n] = txt[n]; n++; }
    buf[n++] = ' ';
    char st = 'K';
    uint32_t lvs = 0;
    if (!(RD32(MGR_GUARD) & 1u)) st = 'W';
    else if ((lvs = RD32(MGR_LVS)) == 0 || !ptr_ok(lvs, 0xE000)) st = 'X';
    else if (RD32(lvs) != LVS_VT) st = 'J';
    buf[n++] = st;
    buf[n] = 0;
    if (st == 'K')
        fd3_menu(lvs, buf + n);                         /* 7 Zeichen + NUL */
    fw_set_text(widget, buf);
}

#if FD3_MEAS
/* ==== 1.74 (notes/stage_fd3.md 24): Zeitmessung der FDS-Schleife ===========================================
 * Hook HGF 0x02752FB4 (`bl 0x0279581c` FdGetFrame in DetectOnce FUN_02752fa4) -> Sprungtabelle +0x10 -> fd3_gf:
 * mt_pre, Original, mt_post. Laeuft nur im FDS-Task. Je Schleifendurchlauf (Eintritt n -> Eintritt n+1):
 *   Periode = E(n+1) - E(n); Warten = X(n) - E(n) (FdGetFrame inkl. Cache-Flush und Warten auf die HW-Kaskade);
 *   mit Producer-Lauf (pcnt geaendert, Startzeit P = Block +0x24; fd3_pre haengt ueber HEYED/CAVE4E im Listener
 *   FUN_026639a0): Detect = P - X(n) (Detect + GetResult + FUN_02752a08 + Listener bis zum Hook),
 *   Rest = E(n+1) - P (eigener Producer + Rest des Listeners); ohne Producer: Arbeit = E(n+1) - X(n).
 *   Liegt P nicht in [X(n), E(n+1)] (Producer in anderem Task/Lauf), wird der Lauf nicht aufgeteilt.
 * Dazu Kandidatenzahl der HW-Kaskade (Deskriptor +0x24), fertige Bilder bei Eintritt (st+0x50), LV-Frames im Warten.
 * Messfeld = Dump-Block +0x5410..+0x54FF (bisher frei und 0; FD3CROP.BIN enthaelt es ohne Aenderung an FD3SC).
 * Nur diese Funktionen schreiben das Feld; fd3_pre ist unveraendert (Builder: FD3CM-Producer == FD3CN). */
extern int fw_fd_getframe(uint32_t as, uint32_t a1);            /* 0x0279581C */
#define MT_OFF    0x5410u
#define MT_SIZE   0xF0u
#define MT_MAGIC  0xFD3E7401u
#define MT_AHIP   0x4041E878u     /* Treiberzustand: +0x4c gehaltener Deskriptor (-1 = keiner), +0x50 fertige Bilder */
#define MT_SLOT   0x4041E8B8u     /* frameOut: *slot = Deskriptor (0x404A7980 + i*0x30), +0x24 Kandidatenzahl */
#define MT_DESC0  0x404A7980u
typedef char mt_fits[(K_OV + K_OVTAIL + 4u <= MT_OFF && MT_OFF + MT_SIZE <= K_SIZE) ? 1 : -1];
/* Feld: +0x00 Magic, +0x04 Zustand (1 = Eintritt gemerkt, 3 = + Austritt), +0x08 tE, +0x0c lvE, +0x10 tX, +0x14 lvX,
 * +0x18 pcntE, +0x1c Kandidaten (0xFFFFFFFF = unbekannt), +0x20 Durchlaeufe (LV), +0x24 LV steht, +0x28 verworfen,
 * +0x2c Summe Periode, +0x30 Warten, +0x34 Detect, +0x38 Rest, +0x3c Laeufe mit Producer, +0x40 Summe Arbeit ohne
 * Producer, +0x44 Laeufe ohne, +0x48 Summe LV-Frames, +0x4c Summe Kandidaten, +0x50 max. Kandidaten,
 * +0x54 u16 max Periode/Warten/Detect/Rest, +0x5c u16 fertige Bilder bei Eintritt (dieser Lauf), +0x5e u16 Eintritte
 * in Folge ohne LV-Fortschritt (review_fd3_meas M1: ein schneller Durchlauf ohne neues LV-Frame zaehlt normal; erst
 * ab dem 3. in Folge gilt "LV steht" = Sucherbetrieb/Menue). Bei 65535 Durchlaeufen friert die Messung ein (M2:
 * die u16-Klassen und die Summen bleiben konsistent).
 * +0x60 u16[8] Periode, +0x70 Warten, +0x80 Detect, +0x90 u16[4] fertig bei Eintritt 0/1/2/>=3, +0x98 u16[4] LV-Frames
 * im Warten 0/1/2/>=3, +0xa0 u16[8] Arbeit ohne Producer, +0xb0 u16[8] Kandidatenklasse, +0xc0 u32[8] Summe Detect je
 * Kandidatenklasse, +0xe0 u16[8] Laeufe mit Producer je Kandidatenklasse.
 * ms-Klassen <5 <10 <20 <40 <60 <80 <120 >=120; Kandidatenklassen 0, <=3, <=10, <=30, <=100, <=300, <=1000, >1000. */
static uint32_t mt_cms(uint32_t v)
{
    return v < 5u ? 0u : v < 10u ? 1u : v < 20u ? 2u : v < 40u ? 3u : v < 60u ? 4u : v < 80u ? 5u : v < 120u ? 6u : 7u;
}
static uint32_t mt_ccd(uint32_t v)
{
    return v == 0u ? 0u : v <= 3u ? 1u : v <= 10u ? 2u : v <= 30u ? 3u : v <= 100u ? 4u : v <= 300u ? 5u :
           v <= 1000u ? 6u : 7u;
}
static void mt_h(uint32_t a, uint32_t i) { inc16((volatile uint16_t *)(uintptr_t)(a + 2u * i)); }
static void mt_max16(uint32_t a, uint32_t v)
{
    if (v > 0xFFFFu) v = 0xFFFFu;
    if (v > RD16(a)) WR16(a, v);
}
static void mt_add(uint32_t a, uint32_t v) { WR32(a, RD32(a) + v); }

/* Messfeld holen; fds != 0: nur wenn dieser FDS der des LV-Service ist. 0 = keins (kein Block/Dump-Block). */
static uint32_t mt_get(uint32_t fds, uint32_t *blk)
{
    if (!(RD32(MGR_GUARD) & 1u)) return 0;
    uint32_t lvs = RD32(MGR_LVS);
    if (lvs == 0 || !ptr_ok(lvs, 0xE000) || RD32(lvs) != LVS_VT) return 0;
    if (fds && RD32(lvs + 0x9740u) != fds) return 0;
    fd3_blk *b = get_blk(lvs, 0);
    if (!b) return 0;
    uint32_t k = k_get(b, 0);
    if (!k) return 0;
    uint32_t m = k + MT_OFF;
    if (RD32(m) != MT_MAGIC) {
        zero32(m, MT_SIZE);
        WR32(m + 0x18, b->pcnt);
        DMB();
        WR32(m, MT_MAGIC);
    }
    *blk = (uint32_t)(uintptr_t)b;
    return m;
}

__attribute__((noinline, used))
void mt_pre(uint32_t as, uint32_t a1)
{
    (void)as;
    uint32_t b = 0;
    uint32_t m = mt_get(a1 - 4u, &b);
    if (!m) return;
    uint32_t now = 0, lv = RD32(LVCNT), st = RD32(m + 4);
    int ok = otm_ms(&now);
    uint32_t pc = RD32(b + 0x378u);                              /* pcnt */
    uint32_t z = RD16(m + 0x5e);
    if (st != 0u) {
        if (lv != RD32(m + 0xc)) z = 0;
        else if (z < 0xFFFFu) z++;
    }
    if (ok && st == 3u && RD32(m + 0x20) < 0xFFFFu) {
        uint32_t tE = RD32(m + 8), tX = RD32(m + 0x10), per = now - tE, dlv = lv - RD32(m + 0xc);
        uint32_t wait = tX - tE, work = now - tX;
        if (z > 2u) mt_add(m + 0x24, 1);
        else if (per > 2000u || dlv > 255u || wait > per) mt_add(m + 0x28, 1);
        else {
            uint32_t nc = RD32(m + 0x1c), cc = mt_ccd(nc), lw = RD32(m + 0x14) - RD32(m + 0xc), dn = RD16(m + 0x5c);
            mt_add(m + 0x20, 1); mt_add(m + 0x2c, per); mt_add(m + 0x30, wait); mt_add(m + 0x48, dlv);
            mt_h(m + 0x60, mt_cms(per)); mt_h(m + 0x70, mt_cms(wait));
            mt_max16(m + 0x54, per); mt_max16(m + 0x56, wait);
            mt_h(m + 0x90, dn > 3u ? 3u : dn); mt_h(m + 0x98, lw > 3u ? 3u : lw);
            if (nc != 0xFFFFFFFFu) {
                mt_h(m + 0xb0, cc); mt_add(m + 0x4c, nc);
                if (nc > RD32(m + 0x50)) WR32(m + 0x50, nc);
            }
            uint32_t tp = RD32(b + 0x24u), det = tp - tX;               /* tp_ms */
            if (pc != RD32(m + 0x18) && RD32(b + 0x28u) == 1u && det <= work) {
                uint32_t post = now - tp;
                mt_add(m + 0x3c, 1); mt_add(m + 0x34, det); mt_add(m + 0x38, post);
                mt_h(m + 0x80, mt_cms(det)); mt_max16(m + 0x58, det); mt_max16(m + 0x5a, post);
                if (nc != 0xFFFFFFFFu) { mt_add(m + 0xc0 + 4u * cc, det); mt_h(m + 0xe0, cc); }
            } else if (pc == RD32(m + 0x18)) {
                mt_add(m + 0x44, 1); mt_add(m + 0x40, work); mt_h(m + 0xa0, mt_cms(work));
            }
        }
    }
    /* fertige Bilder, die ohne Warten geliefert werden koennen (FdGetFrame gibt zuerst das gehaltene frei) */
    uint32_t dn = RD32(MT_AHIP + 0x50u);
    if (RD32(MT_AHIP + 0x4cu) != 0xFFFFFFFFu && dn != 0u) dn--;
    if (dn > 0x7FFFFFFFu) dn = 0;
    if (dn > 0xFFFFu) dn = 0xFFFFu;
    WR32(m + 8, now); WR32(m + 0xc, lv); WR32(m + 0x18, pc); WR32(m + 0x5c, dn | z << 16);
    WR32(m + 4, ok ? 1u : 0u);
}

__attribute__((noinline, used))
void mt_post(int rc)
{
    uint32_t b = 0;
    uint32_t m = mt_get(0, &b);
    if (!m || RD32(m + 4) != 1u) return;
    uint32_t now = 0;
    if (rc != 0 || !otm_ms(&now)) { WR32(m + 4, 0); return; }
    uint32_t nc = 0xFFFFFFFFu, sl = RD32(MT_SLOT);
    if (ptr_ok(sl, 4)) {
        uint32_t desc = RD32(sl), k = desc - MT_DESC0;
        if ((k == 0u || k == 0x30u || k == 0x60u) && RD32(desc) == 0x30u)        /* 3 Deskriptoren (LV-Modus 2) */
            nc = RD32(desc + 0x24u);
    }
    WR32(m + 0x10, now); WR32(m + 0x14, RD32(LVCNT)); WR32(m + 0x1c, nc);
    WR32(m + 4, 3u);
}

/* Huelle um FdGetFrame: r0/r1 (AS-Objekt, fds+4) unveraendert an das Original, Rueckgabe unveraendert. r4 und lr
 * gesichert; sp bleibt 8-Byte-ausgerichtet (6 bzw. 2 Worte). */
__asm__(".section .text.fd3_gf,\"ax\",%progbits\n"
        ".global fd3_gf\n"
        "fd3_gf:\n"
        "    push {r0, r1, r2, r3, r4, lr}\n"
        "    bl mt_pre\n"
        "    pop {r0, r1, r2, r3}\n"
        "    bl fw_fd_getframe\n"
        "    mov r4, r0\n"
        "    bl mt_post\n"
        "    mov r0, r4\n"
        "    pop {r4, pc}\n"
        ".text\n");
#endif

/* ---- Sprungtabelle am Blob-Anfang (Linker: KEEP(.text.fd3_entry) zuerst, ASSERT Adresse) ---- */
__asm__(".section .text.fd3_entry,\"ax\",%progbits\n"
        ".global fd3_entry\n"
        "fd3_entry:\n"
        "    b fd3_pre\n"
        "    b fd3_sel\n"
        "    b fd3_post\n"
        "    b fd3_menu\n"
#if FD3_TRACK
        "    b fd3_frame\n"
        "    b fd3_quiesce\n"
        "    b fd3_task\n"
        "    b fd3_mline\n"
        "fd3_nop:\n"
        "    bx lr\n"
#else
#if FD3_MEAS
        "    b fd3_gf\n"
#else
        "    bx lr\n"
#endif
        "    bx lr\n"
        "    bx lr\n"
        "    b fd3_mline\n"
#endif
        ".text\n");
#if FD3_TRACK
extern void fd3_nop(void);
/* vt[2] = Task-Einsprung (0x0270c1dc ruft obj->vt[2](obj)); vt[0]/vt[1] werden nie gerufen (Task wird nie
 * geloescht), zeigen sicherheitshalber auf "bx lr" */
__attribute__((section(".rodata.fd3_vtab")))
const uint32_t fd3_vtab[3] = { (uint32_t)(uintptr_t)fd3_nop, (uint32_t)(uintptr_t)fd3_nop,
                               (uint32_t)(uintptr_t)fd3_task };
#endif
