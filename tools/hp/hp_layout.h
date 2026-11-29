/* hp_layout.h — Stufe 1.76 (notes/stage_hpdiag.md): Layout des Halbdruck-Diagnoseblocks und der lvs-Zellen.
 * Gemeinsam fuer tools/hp/hp_hooks.c (Blob HPDC, schreibt) und tools/hp/hp_file.c (Blob FD3SN, liest/schreibt Datei).
 * Spiegel in Python: tools/hp/read_hpdg.py (Auswerter) und tools/cave/build_stage_hpdiag.py (Referenz). */
#ifndef HP_LAYOUT_H
#define HP_LAYOUT_H

/* lvs+0x83B0..0x83C7 (24 B, fuer die nie gebaute Stufe 15 reserviert; lvs wird im Ctor genullt) */
#define HP_OFF_PTR    0x83B0u   /* Hooks: Blockzeiger */
#define HP_OFF_PCHK   0x83B4u   /* Hooks: Zeiger ^ HP_PTR_MAGIC */
#define HP_OFF_ASTAT  0x83B8u   /* Hooks: malloc-Versuche (Bit 0..7) | abgelehnt (Bit 8) */
#define HP_OFF_FNUM   0x83BCu   /* GUI: letzte Dateinummer (16) | Status<<16 | Treiberfehler<<24 */
#define HP_OFF_FMS    0x83C0u   /* GUI: otm ms des letzten Versuchs */
#define HP_OFF_FCHK   0x83C4u   /* GUI: FNUM ^ FMS ^ HP_FILE_MAGIC */
#define HP_PTR_MAGIC  0x5A485044u
#define HP_FILE_MAGIC 0x48504600u
#define HP_TRIES      8u        /* malloc-Versuche je Einschalten */

#define HP_MAGIC      0x31445048u   /* "HPD1" */
#define HP_SIZE       0x1700u
#define HP_LAYOUT     1u
#define HP_STUCK_N    3u        /* Polls in Folge "S1 gehalten, MF, f0==1" bis zum Ereignis 'S' */

/* Kopf */
#define HP_H_TALLOC   0x10u
#define HP_H_STUCKN   0x14u
/* Down (nur Hook HDG2) */
#define HP_DN_TOTAL   0x40u     /* S1-Down (Taste 0) am Handler */
#define HP_DN_MF      0x44u
#define HP_DN_AF      0x48u
#define HP_DN_SEQ     0x4Cu
#define HP_DN_LAST    0x50u
#define HP_DN_OTHER   0x54u     /* Down anderer Tasten */
#define HP_DN_NOSNAP  0x58u     /* this/ctrl/cam nicht lesbar */
#define HP_DN_GATE    0x60u     /* u32[16]: 0 kein Gate, 1..11 A..K, 12 L, 13 Zeiger ungueltig (nur MF) */
/* Up (nur Hook HUP) */
#define HP_UP_TOTAL   0xA0u
#define HP_UP_MF      0xA4u
#define HP_UP_SEQ     0xA8u
#define HP_UP_LAST    0xACu
#define HP_UP_OTHER   0xB0u
#define HP_UP_FATE    0xC0u     /* u32[8]: 0 schliesst (f0==4), 1 A f3==0, 2 B, 3 C, 4 D busy, 5 f0!=4, 6 Zeiger */
/* Tick (nur Hook HTK) */
#define HP_TK_TOTAL   0x100u
#define HP_TK_LAST    0x104u
#define HP_TK_FIRST   0x108u
#define HP_TK_DTN     0x10Cu
#define HP_TK_DTSUM   0x110u
#define HP_TK_DTMIN   0x114u
#define HP_TK_DTMAX   0x118u
#define HP_TK_OTMERR  0x11Cu
#define HP_TK_DT      0x120u    /* u32[12]: <5 <10 <20 <35 <50 <70 <100 <150 <250 <500 <1000 >=1000 ms */
#define HP_PL_STATE   0x150u    /* 0 los, 1 gedrueckt, sonst unbekannt (Start: 2) */
#define HP_PL_RISE    0x154u
#define HP_PL_FALL    0x158u
#define HP_PL_RISEMF  0x15Cu
#define HP_PL_SEQ     0x160u
#define HP_PL_HELD    0x164u    /* Polls mit S1 gedrueckt */
#define HP_PL_HOPEN   0x168u    /* Polls: S1 gedrueckt und f0==4 */
#define HP_PL_OPENNO  0x16Cu    /* Polls: S1 los und f0==4 (OK-Lupe oder verwaist) */
#define HP_PL_RUN     0x170u    /* laufende Folge "S1, MF, f0==1" */
#define HP_PL_STUCK   0x174u    /* Ereignisse: Folge erreicht HP_STUCK_N */
#define HP_PL_STPOLLS 0x178u    /* Polls in diesem Zustand */
#define HP_PL_STMAX   0x17Cu
#define HP_PL_STFIX   0x180u    /* Ereignisse, bei denen der geplante Fix geoeffnet haette */
#define HP_TK_HAVE    0x184u    /* 1 = HP_TK_LAST gueltig (Periodik-Hook) */
#define HP_PL_FIX     0x190u    /* u32[12] je steigender Poll-Flanke: 0 Fix oeffnet, 1 f0 sonst, 2 f3==0, 3 nicht MF, 4 S2,
                                 * 5 ctrl+8!=2, 6 busy, 7 de328, 8 de918, 9 f3ba8, 10 Zeiger, 11 f0==4 (schon offen) */
#define HP_PL_STOBS   0x1C0u    /* u32[12] je Ereignis 'S': dasselbe Hindernis-Schema */
/* op (nur Hook HOP) */
#define HP_OP_TOTAL   0x200u
#define HP_OP_SENT    0x204u
#define HP_OP_NOTSENT 0x208u
#define HP_OP_SEQ     0x20Cu
#define HP_OP_NS_C80  0x210u    /* nicht gesendet und ctrl+8 == 0 vor dem Aufruf */
#define HP_OP_NS_C8X  0x214u    /* nicht gesendet, ctrl+8 != 0 */
#define HP_OP_ALL     0x220u    /* u32[16] je op (this+0x10f & 15) */
#define HP_OP_NS      0x260u    /* u32[16] je op: nicht gesendet */
/* Ringe: Eintrag 32 B */
#define HP_EV         32u
#define HP_RING_DN    0x300u
#define HP_N_DN       32u
#define HP_RING_UP    0x700u
#define HP_N_UP       32u
#define HP_RING_PL    0xB00u
#define HP_N_PL       64u
#define HP_RING_OP    0x1300u
#define HP_N_OP       32u                       /* alle Ringgroessen Zweierpotenzen (Index = Folgenummer & (N-1)) */
/* Eintrag: +0 t ms, +4 Art, +5 Gate/Schicksal, +6 f0, +7 f3, +8 0x10f, +9 0x110, +10 0x113, +11 0x168,
 * +12 ctrl+8, +13 ctrl+0x13, +14 ctrl+0x11, +15 ctrl+0x19, +16 ctrl+0x14 (u32), +20 MF-Getter (0 = MF, 0xFF nicht
 * gelesen), +21 S1, +22 S2 (0xFF nicht gelesen), +23 Flags, +24 Folgenummer, +28 aux */
#define HP_FL_THIS    0x01u
#define HP_FL_CTRL    0x02u
#define HP_FL_CAM     0x04u
#define HP_FL_F3BA8   0x08u
#define HP_FL_MOVIE   0x80u     /* this+0xef (= FUN_026f1ac0 beim LV-Init, Movie-Schalterstellung) */

/* ---- Stufe 1.80 (notes/stage_hppoll.md, Blob HPDC2 / FD3SN2, nur mit -DHP_POLL): pegelgesteuertes Oeffnen/Schliessen im
 * Periodik-Hook. Der Block bleibt 0x1700 B ("HPD1"), Layoutnummer 2; die Felder liegen im bisher ungenutzten Bereich
 * +0x2A0..0x2FF. Alle Zellen schreibt nur der Periodik-Hook (hp_tick_c / hp_tick_post). */
#define HP_LAYOUT2    2u
#define HP_PA_POLLS   2u        /* so viele Polls in Folge muss die Bedingung gelten */
#define HP_PA_GAP_MS  500u      /* groesster Abstand zweier aufeinanderfolgender Polls einer Folge */
#define HP_PA_HOLD_MS 80u       /* Bedingung muss seit dem ersten Poll der Folge mindestens so lange gelten */
#define HP_PA_BRAKE_MS 300u     /* nach einer Poll-Aktion so lange keine weitere */
#define HP_PA_MAXTRY  2u        /* Oeffnen-Versuche je S1-Druck bzw. Schliessen-Versuche je Loslassen */
#define HP_PA_OPEN    0x2A0u    /* Poll hat geoeffnet (op4 gerufen) */
#define HP_PA_CLOSE   0x2A4u    /* Poll hat geschlossen (op3 gerufen) */
#define HP_PA_BRAKE   0x2A8u    /* Aktion faellig, aber gebremst (einmal je Bremsphase) */
#define HP_PA_OLIM    0x2ACu    /* Oeffnen faellig, Versuchsgrenze erreicht (einmal je S1-Druck) */
#define HP_PA_CLIM    0x2B0u    /* Schliessen faellig, Versuchsgrenze erreicht (einmal je Loslassen) */
#define HP_PA_OFAIL   0x2B4u    /* nach op4 war f0 != 4 */
#define HP_PA_CFAIL   0x2B8u    /* nach op3 war f0 == 4 */
#define HP_PA_FLAG    0x2BCu    /* Merker "S1-Lupe": 1 = Poll sah f0==4, S1 gehalten, MF (oder Poll hat selbst geoeffnet; 2.50: op-Hook) */
#define HP_PA_OQN     0x2C0u    /* Oeffnen: Polls in Folge mit erfuellter Bedingung; +4 Zeit des ersten, +8 des letzten */
#define HP_PA_OQT0    0x2C4u
#define HP_PA_OQT1    0x2C8u
#define HP_PA_CQN     0x2CCu    /* Schliessen: dito */
#define HP_PA_CQT0    0x2D0u
#define HP_PA_CQT1    0x2D4u
#define HP_PA_TRIES   0x2D8u    /* Oeffnen-Versuche seit dem letzten Poll mit S1 los */
#define HP_PA_CTRIES  0x2DCu    /* Schliessen-Versuche, solange Merker gesetzt und S1 los */
#define HP_PA_LATCH   0x2E0u    /* Bit 0 Bremse protokolliert, Bit 1 Oeffnen-Grenze, Bit 2 Schliessen-Grenze */
#define HP_PA_LASTT   0x2E4u    /* otm ms der letzten Poll-Aktion */
#define HP_PA_HAVE    0x2E8u    /* 1 = HP_PA_LASTT gueltig */
#define HP_PA_LASTOP  0x2ECu    /* letzte Poll-Aktion: 0 keine, 3 zu, 4 auf */
/* Zusaetzliche Eintraege im Poll-Ring (Art / Gate): 'A' Poll oeffnet ('1','2' = Versuch), 'Z' Poll schliesst ('1','2'),
 * 'B' gebremst ('o' Oeffnen / 'c' Schliessen), 'L' Versuchsgrenze ('o' / 'c') */
/* ---- Stufe 2.50 "hpfix" (notes/stage_hpfix.md, Blob HPDC3, nur mit -DHP_FIX, das -DHP_POLL einschliesst): der op-Hook setzt
 * den Merker HP_PA_FLAG schon VOR dem Senden, wenn FUN_02316a4c op4 in MF bei gehaltenem (oder vor < HP_FX_WIN_MS gehaltenem)
 * S1 ausfuehrt. Layoutnummer 3; neue Felder im letzten freien Stueck +0x2F0..0x2FF. */
#define HP_LAYOUT3    3u
#define HP_FX_WIN_MS  300u      /* S1 gilt als "gerade noch gehalten", wenn zuletzt vor weniger als so vielen ms gesehen */
#define HP_FX_S1T     0x2F0u    /* otm ms, zu dem S1 zuletzt gehalten gesehen wurde (Poll mit S1, Down-Hook Taste 0) */
#define HP_FX_S1OK    0x2F4u    /* 1 = HP_FX_S1T gueltig; 0 nach dem Down einer anderen Taste */
#define HP_FX_SET     0x2F8u    /* op-Hook hat den Merker gesetzt (laeuft ueber, dient dem Poll als Generationszaehler) */
#define HP_FX_SETWIN  0x2FCu    /* davon nur ueber das Zeitfenster (isOn(S1) war schon los) */
#if defined(HP_FIX)
#define HP_LAYOUT_CUR HP_LAYOUT3
#elif defined(HP_POLL)
#define HP_LAYOUT_CUR HP_LAYOUT2
#else
#define HP_LAYOUT_CUR HP_LAYOUT
#endif

#if (HP_RING_OP + HP_N_OP * HP_EV) != HP_SIZE
#error "HP_SIZE"
#endif
#endif
