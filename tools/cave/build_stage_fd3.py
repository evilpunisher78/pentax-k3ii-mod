#!/usr/bin/env python3
"""
build_stage_fd3.py — Quelle + Assembler + C-Blob + Selbsttests fuer Stufe "fd3" (eigene Augensuche/-verfolgung).
Basis Stufe 48 (eye2 Hi-Res). Notiz: notes/stage_fd3.md.

  CAVE4E/HEYED  Augen-Producer = CAVE4C (Stufe 13, Quelltext 1:1) + drei eingefuegte Aufrufe:
                (1) nach R/S: `bl pre_glue; mov r11, r0` -> C fd3_pre: eye_locate auf dem LV-Hauptframe mit der
                    AHFD-Gesichtsbox; bestaetigtes Paar -> Zeiger auf eine Record-Kopie mit eigenen Augen (sonst R),
                (2) an use_sel `bl glue` (eye2-Glue, Ziel fd3_sel: ruft eye2_step, ausser fd3 hat ersetzt),
                (3) vor dem Ruecksprung `bl post_glue` (fd3_post).
  CAVEV3/HVER3  Menue-Versionszeile wie CAVEV2, eye2-Segment -> fd3-Ansichten (C fd3_menu).
  FD3C / FD3CT  C-Blob 0x02AAD000 (tools/fd3/fd3_glue.c + eye_locate.c [+ eye_track.c]), FD3CT mit Tracker (1.54).
  FD3M          Modell (EM_STAGES/TESTS/LEAVES) 0x02AB4000, fuer beide Varianten bytegleich.
  CAVEH/HFRM    (1.54) 0x02673a40 bl 0x026727ec -> bl CAVEH: Ring weiterschalten (Original), dann fd3_frame
                (Flag setzen, keine Rechnung im LV-Task).
  CAVEQ/HFREE   (1.54) FUN_0266510c (Freigabe aller LV-Puffer) Eintritt -> b CAVEQ: fd3_quiesce (Tracker anhalten,
                Leerlauf abwarten), dann Original-push und weiter bei 0x02665110.

  PYTHONPATH=build/pylib:build/pytools python3 tools/cave/build_stage_fd3.py [--quick|--entries|--check|--diff]
Stufen 12/13/14/eye2 bleiben bit-identisch: deren Builder werden nur importiert.
"""
import argparse, bisect, ctypes, math, os, random, struct, subprocess, sys, tempfile, time
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT0 = HERE.parents[1]
for p in (ROOT0 / "build/pylib", ROOT0 / "build/pytools", HERE, ROOT0 / "tools/eye2", ROOT0 / "tools/fd3"):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))
import build_stage12 as s12                     # noqa: E402
import build_stage13 as s13                     # noqa: E402
import build_stage14 as s14                     # noqa: E402
import build_stage_eye2 as e2                   # noqa: E402
from armemu import Cpu                           # noqa: E402

ROOT, ROM_BASE = s12.ROOT, s12.ROM_BASE
asm, dis, branch_target = s12.asm, s12.dis, s12.branch_target
UDIV, EYE_RET = s12.UDIV, s12.EYE_RET
M32 = 0xFFFFFFFF
FD3_DIR = ROOT / "tools/fd3"
ZIG_VERSION = e2.ZIG_VERSION
# Modell: austauschbar (paralleler Agent trainiert eye_model_<Name>.h); jede Aenderung aendert FD3M/FD3C/FD3CT
EM_MODEL = FD3_DIR / "eye_model_D.h"     # Runde 3: Modell D (notes/fd3_model_training.md), vorher eye_model.h (A)
EM_MODEL_SIZE = 148_572                  # exakte Groesse .model: Tests+Blaetter 148 440 B + Stufentabelle 11x12 B (Audit)

# ---------------------------------------------------------------------------
# Konstanten (jede Aenderung aendert FD3C/FD3CT -> apply_patch.py neu eintragen)
# ---------------------------------------------------------------------------
NP = 9                      # eye_locate-Starts; Runde 3 (Modell D): 9 statt 15 (~2,0 statt 3,4 Mio. Insn, Quote gleich)
CONF_THR = 96               # Runde 3: Bestaetigungsschwelle fuer Modell D (Kurve fd3_model_training 4.4)
AGE_MS, AGE_RUNS = 1500, 0  # Runde 3: Tracker-Altersgrenze in ms seit Anker (vorher 2 Producer-Laeufe)
TMAX_MS = 40                # Riss-Schutz: Rechnung + Verdraengung (< 4 Frames @60 fps, Aliasing mod 4)
FW_MIN, FW_MAX = 32, 1200   # Gesichtsbox im Bild (Pixel)
CMIN = 24                   # min. Kontrast (max-min, 7x7 Stichproben im Abstand IOD/16) um jedes Auge
BLK_MAGIC, PTR_MAGIC, DIAG_MAGIC, TRK_MAGIC = 0xFD3B1000, 0x5AFD3000, 0xFD3D0000, 0xFD370000
TASK_PRIO, TASK_STACK = 0x15, 0x1000
QWAIT_MS, TASK_TRIES = 1000, 3
BLK_SIZE = 0x400
OFF_PTR, OFF_PCHK = 0x8360, 0x8364
LVCNT = 0x4041DB28 + 0x44
assert OFF_PTR + 8 <= 0x8368                     # 0x8368..69 = Anzahl (Firmware), 0x8370.. CAVEF
LIM_INS = 2_600_000         # (d) Producer gesamt je FD-Ergebnis (Runde 3, Modell D np=9 ~2,0 M + eye2 0,18 M + Tracker-Init)
LIM_STACK = 1536            # (d) zusaetzliche Tiefe ab Hook-sp im FDS-Task (Stack 4 KiB)
LIM_INS_T = 300_000         # (d) Tracker-Schritt
LIM_STACK_T = 2048          # (d) Tracker-Task (eigener Stack 4 KiB)

# ---------------------------------------------------------------------------
# Adressen / Layout
# ---------------------------------------------------------------------------
CAVE_E4E = 0x02AAC000      # CAVE4E (Slot 0x800)
CAVE_V3 = 0x02AAC800       # CAVEV3 (Slot 0x400)
CAVE_H = 0x02AACC00        # CAVEH  (Slot 0x100, nur 1.54)
CAVE_Q = 0x02AACD00        # CAVEQ  (Slot 0x100, nur 1.54)
FD3C_ADDR = 0x02AAD000     # C-Blob (Slot 0x7000)
FD3M_ADDR = 0x02AB4000     # Modell (Slot 0x26000 -> bis 0x02ADA000; Original 0xFF bis 0x02B9FFFF)
SLOTS = {CAVE_E4E: 0x800, CAVE_V3: 0x400, CAVE_H: 0x100, CAVE_Q: 0x100, FD3C_ADDR: 0x7000, FD3M_ADDR: 0x26000}
E_PRE, E_SEL, E_POST, E_MENU, E_FRAME, E_QUIESCE, E_TASK, E_MLINE = (FD3C_ADDR + 4 * i for i in range(8))
FW_SET_TEXT = 0x0270B4BC                       # Runde 4: Widget-Text setzen
HOOK_MEN, HOOK_MEN_ORIG = 0x0245F710, "69af0aeb"   # FUN_0245f62c (Screen 0x94 Firmware-Info): bl 0x0270b4bc
EYE2C_ADDR = e2.EYE2C_ADDR
EYE2_BLOB = "EYE2C3"        # aktueller eye2-Blob (fd3-Fixrunde: Zeitstempel vor i0); fd3 nur damit kombinierbar
FW_OTM, FW_INVAL = e2.FW_OTM, e2.FW_INVAL
FW_MALLOC = 0x0270C56C
FW_CRE_TSK, FW_STA_TSK, FW_CRE_FLG = 0x0270C034, 0x0270C044, 0x0270C384
FW_SET_FLG, FW_CLR_FLG, FW_WAI_FLG, FW_DLY = 0x0270C3CC, 0x0270C3E8, 0x0270C408, 0x0270BF34
FW_REF_TSK, FW_CHG_PRI, FW_RST_PRI = 0x024ACF90, 0x0270C070, 0x0270C098     # Fixrunde (review_fd3_tracker M1/N1)
MAXTSK, TSK_RESERVE, QPRIO, TASK_MARK, OFF_TMARK = 130, 16, 0x0A, 0xFD37A5C3, 0x836C
C_ALLOW = {0: {FW_OTM, FW_INVAL, FW_MALLOC, EYE2C_ADDR, FW_SET_TEXT},
           1: {FW_OTM, FW_INVAL, FW_MALLOC, EYE2C_ADDR, FW_CRE_TSK, FW_STA_TSK, FW_CRE_FLG, FW_SET_FLG, FW_CLR_FLG,
               FW_WAI_FLG, FW_DLY, FW_REF_TSK, FW_CHG_PRI, FW_RST_PRI, FW_SET_TEXT}}
HOOK_VER, HOOK_VER_ORIG = s14.HOOK_VER, s14.HOOK_VER_ORIG
HOOK_FRM, HOOK_FRM_ORIG, RING_ADV = 0x02673A40, "69fbffeb", 0x026727EC
HOOK_FREE, HOOK_FREE_ORIG, FREE_CONT = 0x0266510C, "f0472de9", 0x02665110
# In Basis 48 belegt + Reservierungen: fd3 darf nichts davon beruehren
BUSY = e2.BUSY + [(0x02AA8000, 0x02AAC000, "eye2 (CAVE4D/CAVEV2/EYE2C2)")]
CAVE_END = 0x02BA0000      # Ende Kandidat 1 (notes/code_cave.md, MMU 1:1 Section, XN=0, lesbar/ausfuehrbar)

VERSIONS = {52: "fd3 Augensuche (eye_locate im FDS-Task)", 53: "Rollback 13r nach Stufe 1.52",
            54: "fd3 Augensuche + Tracker-Task", 55: "Rollback 13r nach Stufe 1.54",
            56: "fd3 Diagnose (1.52 + Histogramm/Stellen/Zeiger)", 57: "Rollback 13r nach Stufe 1.56",
            58: "fd3 Fix Zeigerfenster bis 0xC0000000 (1.56 + FD3CH/EYE2C4)", 59: "Rollback 13r nach Stufe 1.58",
            60: "fd3 schnell: erst kopieren, dann rechnen (1.58 + FD3CF statt FD3CH)", 61: "Rollback 13r nach Stufe 1.60"}
# 1.56 (notes/stage_fd3.md 15): Diagnose-Variante FD3CD = FD3C + -DFD3_DIAG=1, gleicher Slot 0x02AAD000 (wie FD3CT,
# schliesst FD3C/FD3CT aus). Diagnosefelder im Block ab 0x3ac (fd3_glue.c OFFCHK), nur FDS-Task schreibt.
DG_QMAGIC = 0xFD3DA000
DG_HIST, DG_QCNT, DG_LCNT, DG_QFPTR, DG_QLPTR, DG_QLCHK = 0x3ac, 0x3c4, 0x3ce, 0x3d0, 0x3d4, 0x3d8
DG_QFSITE, DG_QLSITE, DG_LMS, DG_SF, DG_SL, DG_SMASK, DG_END = 0x3dc, 0x3dd, 0x3de, 0x3e0, 0x3e4, 0x3e8, 0x3f0
DG_KEY, DG_WKEY, DG_WMAX = "ACSLBQGKRTDF", "GRKT", (10, 5, 4, 3)

# ---------------------------------------------------------------------------
# CAVE4E = CAVE4C + pre/sel/post
# ---------------------------------------------------------------------------
FR = s13.FR                 # 24
CTX = 48                    # fd3_ctx / e2_ctx
GL = 8 + CTX
ANCHOR_S = "    add   r10, r10, #0xf8    @ S = lvs+0x83f8\n"
ANCHOR_FIN = "    add   sp, sp, #16\n    pop   {r10, r11}\n    b     0x2664088\n"


def src_pre_glue():
    return f"""
@ ---- fd3-pre: fd3_ctx {{lvs, Wb, Hb, Wq, Hq, P, R, MainIdx, ox, oy, lvs[0x9dc1], &lvs[0x9d80]}} -> r0 = Record
pre_glue:
    push  {{r4, lr}}
    sub   sp, sp, #{CTX}
    str   r7, [sp]
    str   r4, [sp, #4]
    str   r5, [sp, #8]
    str   sb, [sp, #12]
    str   r8, [sp, #16]
    str   r6, [sp, #20]
    str   r11, [sp, #24]             @ R (Original-Record)
    ldr   r0, [sp, #{GL + 16}]        @ MainIdx (sl, von CAVE4C gesichert)
    str   r0, [sp, #28]
    ldr   r0, [sp, #{GL + FR + 4}]    @ ox
    str   r0, [sp, #32]
    ldr   r0, [sp, #{GL + FR + 0x14}]  @ oy
    str   r0, [sp, #36]
    ldr   r0, [sp, #{GL + FR + 0x34}]  @ lvs[0x9dc1] (Wort, wie conv)
    str   r0, [sp, #40]
    ldr   r0, [sp, #{GL + FR + 0x40}]  @ &lvs[0x9d80]
    str   r0, [sp, #44]
    mov   r0, sp
    bl    {E_PRE:#x}
    add   sp, sp, #{CTX}
    pop   {{r4, pc}}
@ ---- fd3-post: r0 = lvs
post_glue:
    push  {{r4, lr}}
    mov   r0, r7
    bl    {E_POST:#x}
    pop   {{r4, pc}}
"""


def src_eye4e():
    s = s13.src_eye2()
    for a in (ANCHOR_S, e2.ANCHOR, ANCHOR_FIN):
        assert s.count(a) == 1, f"Einhaengestelle nicht eindeutig: {a!r}"
    s = s.replace(ANCHOR_S, ANCHOR_S + "    bl    pre_glue                   @ fd3: Record ggf. mit eigenen Augen\n"
                                        "    mov   r11, r0\n")
    s = s.replace(e2.ANCHOR, e2.ANCHOR + "    bl    glue                       @ eye2 (ausser fd3 hat ersetzt)\n")
    s = s.replace(ANCHOR_FIN, "    bl    post_glue\n" + ANCHOR_FIN)
    g = e2.src_glue()
    assert g.count(f"bl    {EYE2C_ADDR:#x}") == 1
    return s + g.replace(f"bl    {EYE2C_ADDR:#x}", f"bl    {E_SEL:#x}") + src_pre_glue()


def src_ver3():
    t = s14.src_ver_full()
    a, f, c = t.index("@ ---- Fokus"), t.index("fin:"), t.index("@ r0 = Wert")
    seg = f"""@ ---- fd3 (C fd3_menu): 7 Zeichen + NUL nach S+0x1c..S+0x23
    mov   r0, r7
    mov   r1, r3
    bl    {E_MENU:#x}
"""
    return t[:a] + seg + t[f:c]


def src_caveh():
    return f"""
@ CAVEH: LV-Task, 0x02673a40 (r0 = r4 = lvs). Original-Aufruf, dann fd3_frame(lvs) (nur Flag).
    push  {{r4, lr}}
    bl    {RING_ADV:#x}
    mov   r0, r4
    bl    {E_FRAME:#x}
    pop   {{r4, pc}}
"""


def src_caveq():
    return f"""
@ CAVEQ: Eintritt FUN_0266510c (r0 = lvs, LV-Task). fd3_quiesce(lvs), dann Original-push, weiter 0x02665110.
    push  {{r0, r1, r2, r3, r4, lr}}
    bl    {E_QUIESCE:#x}
    pop   {{r0, r1, r2, r3, r4, lr}}
    push  {{r4, r5, r6, r7, r8, sb, sl, lr}}
    b     {FREE_CONT:#x}
"""


ROUTINES = [
    ("CAVE4E", CAVE_E4E, src_eye4e, 0,
     "Cave Augen-Producer fd3 = CAVE4C (Stufe 13) + pre (eye_locate auf dem LV-Hauptframe, bestaetigtes Paar -> "
     "Record-Kopie mit eigenen Augen), use_sel -> fd3_sel (eye2 ausser bei Ersetzung), post; ersetzt CAVE4D (Hook HEYED)"),
    ("CAVEV3", CAVE_V3, src_ver3, 0,
     "Cave Menue-Versionszeile wie CAVEV2, eye2-Segment -> fd3_menu (Ansichten OO/NNgT, F.f:MMM, [TT:LLsq]); "
     "ersetzt CAVEV2 (Hook HVER3)"),
    ("CAVEH", CAVE_H, src_caveh, 1,
     "Cave LV-Frame-Hook (1.54): Ring weiterschalten (Original 0x026727ec), dann fd3_frame (nur Eventflag)"),
    ("CAVEQ", CAVE_Q, src_caveq, 1,
     "Cave vor Freigabe der LV-Puffer (1.54): fd3_quiesce (Tracker anhalten, Leerlauf abwarten), Original-push, "
     "weiter 0x02665110"),
]
HOOKS = [
    ("HEYED", s12.HOOK_EYE, s12.HOOK_EYE_ORIG, f"b {CAVE_E4E:#x}", CAVE_E4E, 0xE, False, 0,
     "FUN_026639a0 Ende Hauptgesicht-Zweig: b 0x02664088 -> b CAVE4E (fd3-Producer, kehrt nach 0x02664088 zurueck); "
     "ersetzt HEYEC"),
    ("HVER3", HOOK_VER, HOOK_VER_ORIG, f"bl {CAVE_V3:#x}", CAVE_V3, 0xE, True, 0,
     "FUN_02327584: bl 0x0270bc30 -> bl CAVEV3 (Versionszeile mit fd3-Diagnose); ersetzt HVER2"),
    ("HMEN", HOOK_MEN, HOOK_MEN_ORIG, f"bl {E_MLINE:#x}", E_MLINE, 0xE, True, 0,
     "FUN_0245f62c (Menue Firmware-Info, Screen 0x94): bl 0x0270b4bc (Kameraversion setzen) -> bl fd3_mline "
     "(eigener Puffer: Original-Text + Zeigerstatus + fd3-Diagnose); ersetzt HVER3 (Update-Bildschirm wieder Original)"),
    ("HFRM", HOOK_FRM, HOOK_FRM_ORIG, f"bl {CAVE_H:#x}", CAVE_H, 0xE, True, 1,
     "LV-Schleife 0x02673a40: bl 0x026727ec (Ring) -> bl CAVEH (+ fd3_frame: Eventflag fuer den Tracker)"),
    ("HFREE", HOOK_FREE, HOOK_FREE_ORIG, f"b {CAVE_Q:#x}", CAVE_Q, 0xE, False, 1,
     "FUN_0266510c (Freigabe LV-Puffer inkl. Ring 0x9b00) Eintritt: push -> b CAVEQ (Tracker vorher anhalten)"),
]
BLOBS = [("FD3C", 0, "C-Blob fd3 1.52 (zig, fd3_glue.c+eye_locate.c, Modell in FD3M), Sprungtabelle 0x02AAD000"),
         ("FD3CT", 1, "C-Blob fd3 1.54 (zig, fd3_glue.c+eye_locate.c+eye_track.c, Modell in FD3M, Tracker-Task), "
                      "Sprungtabelle 0x02AAD000; schliesst FD3C aus"),
         ("FD3CD", 0, "C-Blob fd3 1.56 Diagnose (zig, fd3_glue.c -DFD3_DIAG=1: Verhalten 1.52 + Histogramm/Stellen/"
                      "Zeiger/eye_locate-Zaehler, Menue-Ansichten), Sprungtabelle 0x02AAD000; schliesst FD3C/FD3CT aus"),
         ("FD3CH", 0, "C-Blob fd3 1.58 (zig, fd3_glue.c -DFD3_DIAG=1 -DFD3_HIRAM=1: wie FD3CD, Zeigerplausibilitaet "
                      "0x40000000..0xBFFFFFFF statt ..0x7FFFFFFF; Body 1.56: Rohliste @0x84E8..), Sprungtabelle 0x02AAD000; "
                      "nur mit EYE2C4; schliesst FD3C/FD3CT/FD3CD aus")]
DIAG_BLOBS, HIRAM_BLOBS = ("FD3CD", "FD3CH"), ("FD3CH",)
SAME_SLOT = ("FD3CT", "FD3CD", "FD3CH")          # weitere Varianten im Slot 0x02AAD000 (neben FD3C)
EYE2_FOR = {"FD3CH": "EYE2C4"}                     # eye2-Blob je fd3-Blob (sonst EYE2_BLOB)
# ---- 1.60 (notes/stage_fd3.md 17): FD3CF = FD3CH + -DFD3_FAST=1 (erst kopieren, dann rechnen; eye_fast.c statt
# eye_locate.c; eye2 aus; Zeitklassen + CPU-Eichung). Gleicher Slot, gleiches Modell FD3M, EYE2C4 bleibt im Image (tot).
FAST_BLOBS = ("FD3CF",)
BLOBS.append(("FD3CF", 0, "C-Blob fd3 1.60 (zig, fd3_glue.c -DFD3_DIAG=1 -DFD3_HIRAM=1 -DFD3_FAST=1: Gesichtsausschnitt "
                          "erst in den Block kopieren (64x64, Augenabstand 20 px), Ring-/Zeitpruefung nur ueber die Kopie, "
                          "dann eye_fast.c auf der Kopie (4 Starts, 6 Baeume je Stufe, conf 128); eye2 aus; Zeitklassen "
                          "Kopie/Rechnung, CPU-/Modell-Eichung), Sprungtabelle 0x02AAD000; schliesst FD3C/FD3CT/FD3CD/FD3CH aus"))
DIAG_BLOBS, HIRAM_BLOBS = DIAG_BLOBS + FAST_BLOBS, HIRAM_BLOBS + FAST_BLOBS
SAME_SLOT = SAME_SLOT + FAST_BLOBS
EYE2_FOR["FD3CF"] = "EYE2C4"                       # im Image (bytegleich 1.58), von FD3CF nie gerufen
FAST_NP, FAST_NTREE, FAST_CONF, FAST_IODN, FAST_CYQ8 = 4, 6, 128, 20, 108   # Varianten-Tabelle 17.4 (bench_fast.py)
FAST_N = 64                                        # Kopie 64x64 (eye_fast.c EZ_N)
BLK_SIZE_F, CBUF_OFF = 0x1480, 0x480               # Block 1.60: 0x480 Verwaltung/Diagnose + Kopie 4096 B
REJ_MAGIC = 0xA5FD3E00                             # lvs+0x8364 = Zeiger ^ REJ_MAGIC: malloc-Block abgelehnt (kein Leck)
CAL_EVERY, CAL_K, CAL_MAXCH, CAL_MAXSPIN = 64, 4, 4000, 20000
CAL_INS = (2048, 1280)                             # Schleifenkoerper je Block: CPU / Modell (Selbsttest misst nach)
LIM_INS_F = 300_000                                # 1.60: Deckel Producer gesamt je FD-Ergebnis (ohne Eichlauf)
DGF_CP, DGF_CM, DGF_CAL, DGF_CMAX, DGF_CALV = 0x400, 0x40a, 0x414, 0x416, 0x418


# ---------------------------------------------------------------------------
# C-Blob (zig) + Pruefungen
# ---------------------------------------------------------------------------
CFLAGS = e2.CFLAGS


def c_defines(track, enable=1, age=None, diag=0, hiram=0, fast=0):
    if fast:                                       # 1.60: eigene Parameter, sonst identische Liste wie FD3CH
        base = c_defines(track, enable, age, diag, hiram)
        base = [x for x in base if not x.startswith(("-DFD3_NP=", "-DFD3_CONF_THR="))]
        return base + [f"-DFD3_NP={FAST_NP}", f"-DFD3_CONF_THR={FAST_CONF}", "-DFD3_FAST=1", f"-DFD3_NTREE={FAST_NTREE}",
                       f"-DFD3_IODN={FAST_IODN}", f"-DFD3_CYQ8={FAST_CYQ8}", f"-DEZ_N={FAST_N}",
                       f"-DFD3_REJ_MAGIC={REJ_MAGIC:#x}u", f"-DFD3_CAL_EVERY={CAL_EVERY}u", f"-DFD3_CAL_K={CAL_K}u"]
    am, ar = age if age else (AGE_MS, AGE_RUNS)
    # 1.56: -fno-jump-tables nur im Diagnose-Build (Audit: keine indirekten Spruenge; 1.52/1.54 unveraendert)
    return ([f"-DFD3_DIAG={diag}", f"-DFD3_DG_QMAGIC={DG_QMAGIC:#x}u", "-fno-jump-tables"] if diag else []) + [f"-DFD3_TRACK={track}", f"-DFD3_ENABLE={enable}", f"-DFD3_NP={NP}", f"-DFD3_CONF_THR={CONF_THR}",
            f"-DFD3_AGE_MS={am}", f"-DFD3_AGE_RUNS={ar}", f"-DFD3_TMAX_MS={TMAX_MS}",
            f"-DFD3_FW_MIN={FW_MIN}", f"-DFD3_FW_MAX={FW_MAX}", f"-DFD3_CMIN={CMIN}", f"-DFD3_BLK_MAGIC={BLK_MAGIC:#x}u",
            f"-DFD3_PTR_MAGIC={PTR_MAGIC:#x}u", f"-DFD3_DIAG_MAGIC={DIAG_MAGIC:#x}u", f"-DFD3_TRK_MAGIC={TRK_MAGIC:#x}u",
            f"-DFD3_TASK_PRIO={TASK_PRIO:#x}", f"-DFD3_TASK_STACK={TASK_STACK:#x}", f"-DFD3_QWAIT_MS={QWAIT_MS}",
            f"-DFD3_TASK_TRIES={TASK_TRIES}", f"-DFD3_MAXTSK={MAXTSK}", f"-DFD3_TSK_RESERVE={TSK_RESERVE}",
            f"-DFD3_QPRIO={QPRIO:#x}", f"-DFD3_TASK_MARK={TASK_MARK:#x}u", f"-DFD3_HASH_K0={s12.HASH_K0:#x}", f"-DFD3_HASH_K={s12.HASH_K:#x}u",
            f'-DEM_MODEL="{EM_MODEL}"'] + (["-DFD3_HIRAM=1"] if hiram else [])   # 1.58: nur FD3CH


def build_c(track, enable=1, age=None, diag=0, hiram=0, fast=0):
    v = e2.zig("version", capture=True).stdout.strip()
    assert v == ZIG_VERSION, f"zig {v} != gepinnt {ZIG_VERSION}"
    td = Path(tempfile.mkdtemp())
    elf = td / "fd3.elf"
    e2.zig("cc", *CFLAGS, *c_defines(track, enable, age, diag, hiram, fast), "-I", str(FD3_DIR), str(FD3_DIR / "fd3_glue.c"), "-o", str(elf),
           "-T", str(FD3_DIR / "fd3.ld"), "-Wl,--gc-sections", "-Wl,--entry=fd3_entry", capture=True)
    d = elf.read_bytes()
    alloc, syms = e2.elf_symbols(d)
    names = [a[0] for a in alloc]
    assert sorted(names) == [".model", ".text"], f"Sektionen {alloc}"
    sec = {n: (a, s) for n, a, s in alloc}
    assert sec[".text"][0] == FD3C_ADDR and sec[".model"][0] == FD3M_ADDR, alloc
    # Sektionsinhalt aus dem ELF (Programm-Header-unabhaengig)
    shoff, = struct.unpack_from("<I", d, 0x20)
    shentsize, shnum, shstrndx = struct.unpack_from("<HHH", d, 0x2E)
    secs = [struct.unpack_from("<IIIIIIIIII", d, shoff + i * shentsize) for i in range(shnum)]
    stro = secs[shstrndx][4]
    nm = lambda o: d[stro + o:d.index(b"\0", stro + o)].decode()
    body = {nm(s[0]): d[s[4]:s[4] + s[5]] for s in secs if s[2] & 2 and s[5]}
    sym = {n: v for n, v, *_ in syms}
    assert sym.get("fd3_entry") == FD3C_ADDR
    cend = sym["__fd3_code_end"]
    assert FD3C_ADDR < cend <= FD3C_ADDR + len(body[".text"])
    return body[".text"], body[".model"], sym, cend


def audit_blob(code, cend, track, fast=0):
    """Builder-Pruefungen am C-Blob (wie eye2): kein VFP/NEON/udiv/sdiv/mrc/mcr/svc/ldrex, indirekte Spruenge nur
    bx lr, externe Ziele nur Allowlist, pc-Literale nur im Datenteil, keine Rekursion, Frames begrenzt."""
    from capstone import Cs, CS_ARCH_ARM, CS_MODE_ARM
    md = Cs(CS_ARCH_ARM, CS_MODE_ARM)
    end = FD3C_ADDR + len(code)
    blk = code[:cend - FD3C_ADDR]
    ins = list(md.disasm(blk, FD3C_ADDR))
    assert sum(i.size for i in ins) == len(blk), "nicht disassemblierbar"
    ext, starts, max_sub, n = set(), {FD3C_ADDR + 4 * k for k in range(8)}, 0, 0
    for i in ins:
        n += 1
        m, o = i.mnemonic, i.op_str
        assert not m.startswith(("mrc", "mcr", "mrs", "msr", "cps", "svc", "udiv", "sdiv", "smc", "wfi", "wfe",
                                 "ldrex", "strex", "swp", "bkpt", "udf", "vmrs", "vmsr")), f"{i.address:#x} {m}"
        assert not m.startswith("v"), f"VFP/NEON {i.address:#x} {m} {o}"
        if m in ("bx", "blx") or (m.startswith(("bx", "blx")) and not o.startswith("#")):
            assert m.startswith("bx") and o == "lr", f"indirekter Sprung {i.address:#x} {m} {o}"
        if m.startswith("b") and o.startswith("#"):
            t = int(o[1:], 16)
            if not FD3C_ADDR <= t < end:
                # bl oder unbedingter Endaufruf b (lr unveraendert = Ruecksprung zum Aufrufer) auf die Allowlist
                assert m in ("bl", "b") and t in C_ALLOW[track] and not (fast and t == EYE2C_ADDR), \
                    f"Ziel ausserhalb {i.address:#x} {m} {o}"
                ext.add(t)
            elif m.startswith("bl"):
                starts.add(t)
        if "pc" in o.replace("pc}", "") and m not in ("pop", "ldm") and not m.startswith("b"):
            assert m == "ldr" and "[pc" in o, f"pc-relativ {i.address:#x} {m} {o}"
            t = i.address + 8 + int(o.split("#")[1].rstrip("]"), 0)
            assert cend <= t < end, f"Literal im Code {i.address:#x}"
        if m == "sub" and o.startswith("sp, sp, #"):
            max_sub = max(max_sub, int(o.split("#")[1], 0))
    st = sorted(starts)
    calls = {}
    for i in ins:
        if i.mnemonic in ("bl", "b") and i.op_str.startswith("#"):
            t = int(i.op_str[1:], 16)
            if FD3C_ADDR <= t < end and (i.mnemonic == "bl" or t in starts):
                f = st[bisect.bisect_right(st, i.address) - 1]
                if t != f:
                    calls.setdefault(f, set()).add(t)
    seen, stack = set(), set()

    def dfs(f):
        assert f not in stack, f"Rekursion ueber {f:#x}"
        if f in seen:
            return
        stack.add(f)
        for t in calls.get(f, ()):
            if t in starts:
                dfs(t)
        stack.discard(f)
        seen.add(f)
    for s0 in sorted(starts):
        dfs(s0)
    assert max_sub <= 1024, f"sub sp {max_sub}"
    need = {FW_OTM, FW_INVAL, FW_MALLOC, FW_SET_TEXT} | (set() if fast else {EYE2C_ADDR})
    assert need <= ext <= C_ALLOW[track] - ({EYE2C_ADDR} if fast else set()), f"externe Aufrufe {sorted(map(hex, ext))}"
    return dict(insn=n, ext=sorted(ext), max_sub=max_sub, funcs=len(starts), code_bytes=cend - FD3C_ADDR,
                data_bytes=end - cend)


def fw_facts(rd):
    """Firmware-Fakten, auf die sich Glue/Asm verlassen (Original-Opcodes, selbst gelesen)."""
    assert rd(FW_MALLOC, 4).hex() == "deffffea" and rd(0x0270C4EC, 0x44) == bytes.fromhex(
        "10402de9000052e30140a0e10000a0e30b00000a010052e30c00000a020052e30f00000a030052e31080bd18c28dffeb0520a0e3"
        "0410a0e1ce8dffeb000050e31080bd18"), "Malloc 0x0270C56C -> 0x0270C4EC (r1 = Groesse, r2 = Art)"
    assert rd(0x026EFC98, 0x10) == bytes.fromhex("0c0094e50510a0e18cf400eb000050e3"), "tk_get_mpl, tmo r3=0 (POL)"
    assert rd(0x0272CEFC, 4) == struct.pack("<I", 0x804D0400), "TFN tk_get_mpl"
    assert rd(0x026739BC, 0x10) == bytes.fromhex("cc0d1fe5441090e5011081e2441080e5") and \
        rd(0x026739BC + 8 - 0xDCC, 4) == struct.pack("<I", 0x4041DB28), "LV-Schleifenzaehler 0x4041db28+0x44"
    assert rd(HOOK_FRM - 4, 8).hex() == "0400a0e1" + HOOK_FRM_ORIG, "0x02673a40 mov r0,r4; bl 0x026727ec"
    assert rd(RING_ADV, 0x18) == bytes.fromhex("101b09e30110b0e7030051e30010a0a3011081b2001080e5"), "Ring-Inkrement"
    assert rd(HOOK_FREE, 8) == bytes.fromhex("f0472de90050a0e3"), "FUN_0266510c Eintritt"
    assert rd(0x02665180, 0x28) == bytes.fromhex("056184e09b6c86e2000096e5000050e30400000ac29c02eb001096e5262e8fe2f29c02eb008086e5"), \
        "FUN_0266510c gibt Ring 0x9b00[0..3] frei"
    for a in (0x026728D8, 0x02672CD0, 0x02674344):           # einzige Aufrufer (BL-Scan), alle im LV-Task, r0 = r4 = lvs
        w, = struct.unpack("<I", rd(a, 4))
        assert (w >> 24) & 0xF == 0xB and branch_target(rd(a, 4), a)[0] == HOOK_FREE, f"Aufruf {a:#x}"
    # Task-/Flag-API (T-Kernel-Funktionscodes in den svc-Stubs)
    for stub, fc in ((0x024ACFB8, 0x80010100), (0x024ACFD8, 0x80030200), (0x024AD000, 0x80320100),
                     (0x027B1610, 0x80340200), (0x027DB328, 0x80350200), (0x027B1638, 0x80360500),
                     (0x027DB350, 0x80580100)):
        lit = {0x024ACFB8: 0x024ACFD4, 0x024ACFD8: 0x024ACFFC, 0x024AD000: 0x024AD01C, 0x027B1610: 0x027B1634,
               0x027DB328: 0x027DB34C, 0x027B1638: 0x027B1660, 0x027DB350: 0x027DB36C}[stub]
        assert rd(lit, 4) == struct.pack("<I", fc), f"Funktionscode {stub:#x}"
    assert rd(FW_CRE_TSK, 0x10) == bytes.fromhex("0230a0e10120a0e10010a0e3cdffffea"), "cre_tsk-Wrapper"
    assert rd(0x0270BFC8, 0x18) == bytes.fromhex("fa83f6eb005050e20d0000da0500a0e134108de2045084e5"), "tk_cre_tsk -> tid"
    assert rd(0x02A546BC, 12) == struct.pack("<III", 0, 3, 0x0270C1DC), "T_CTSK-Vorlage (task = 0x0270c1dc)"
    assert rd(0x0270C1DC, 0x18) == bytes.fromhex("10402de9001090e5081091e531ff2fe11040bde804f0efea"), \
        "Task-Einsprung: obj->vt[2](obj), danach Ende"
    assert rd(FW_STA_TSK, 0x2C) == bytes.fromhex("10402de90010a0e1040090e5000050e3030000dade83f6eb000050e30100a003"
                                                 "1080bd080000a0e31080bde8"), "sta_tsk-Wrapper"
    assert rd(FW_CRE_FLG, 0xC) == bytes.fromhex("0120a0e10010a0e3e2ffffea") and rd(0x0270C358, 0xC) == bytes.fromhex(
        "2883f6eb000050e3040084c5"), "cre_flg-Wrapper -> obj+4"
    assert rd(FW_SET_FLG, 0x10) == bytes.fromhex("10402de9040090e58d9402eb000050e3"), "set_flg"
    assert rd(FW_CLR_FLG, 0x10) == bytes.fromhex("10402de90110e0e1040090e5cb3b03eb"), "clr_flg"
    assert rd(FW_WAI_FLG + 0x28, 4) == bytes.fromhex("0120a0e3"), "wai_flg Modus 1 (TWF_ORW)"
    assert rd(FW_DLY, 0x10) == bytes.fromhex("10402de9043d03eb000050e30100a003"), "dly_tsk"
    assert rd(0x02A54624, 8) == struct.pack("<II", 0, 8), "T_CFLG-Vorlage"
    # Fixrunde: tk_ref_tsk (svc #9 ueber 0x024b1528, TFN 0x80180200), Firmware-Taskliste FUN_0270c154 zaehlt genauso
    # (ref_tsk(id, sp) mit 0x48-B-Puffer, rc == 0 -> existiert), TMaxTskId = 0x82; chg_pri-Wrapper (TFN 0x80090200)
    assert rd(FW_REF_TSK, 0x28) == bytes.fromhex("04e02de50cd04de2f000cde10d00a0e10c209de508109fe55e1100eb0cd08de204f09de4"
                                                 "00021880"), "tk_ref_tsk-Stub"
    assert rd(0x024B1528, 12) == bytes.fromhex("10402de9090000ef1080bde8"), "svc #9"
    assert rd(0x0270C184, 0x14) == bytes.fromhex("0d10a0e10400a0e17f83f6eb000050e30b00001a"), "Taskliste: ref_tsk, rc==0"
    assert rd(0x0270C270, 10) == b"TMaxTskId\0" and rd(0x02A57190, 4) == struct.pack("<I", MAXTSK), "TMaxTskId"
    assert rd(FW_CHG_PRI, 0x28) == bytes.fromhex("10402de9040090e5000050e3030000da7c9502eb000050e30100a0031080bd08"
                                                 "0000a0e31080bde8"), "chg_pri(obj, pri)"
    assert rd(FW_RST_PRI, 0x30) == bytes.fromhex("10402de90010a0e1040090e5000050e3040000da081091e5709502eb000050e3"
                                                 "0100a0031080bd080000a0e31080bde8"), "chg_pri(obj, obj->prio)"
    assert rd(0x027B169C, 4) == struct.pack("<I", 0x80090200), "TFN tk_chg_pri"
    # Runde 4: Menuezeile. FUN_0245f62c: Vorlage "Ver:0.00" 0x0245f8ec -> sp+0xc, Version (0x0270bc30)+8 -> sp+0x10,
    # beide Zweige enden bei 0x0245f700: Widget = 0x026d60e8(this, 0x0181200a); r1 = sp+0xc; bl 0x0270b4bc; danach
    # r0 neu (add r0,sp,#0x20), Dtor, Epilog. 0x0270b4bc liest den Text nur in der Schleife (Glyph-Zeiger -> widget+0x20).
    assert rd(0x0245F700, 0x20) == bytes.fromhex("00129fe50400a0e176da09eb0c108de269af0aeb20008de217b10aeb2cd08de2"), \
        "0x0245f700..71c (Text setzen Kameraversion)"
    assert rd(0x0245F908, 4) == struct.pack("<I", 0x0181200A) and rd(0x0245F8EC, 9) == b"Ver:0.00\0", "Widget/Vorlage"
    assert rd(0x0245F62C, 0xC) == bytes.fromhex("30402de90040a0e12cd04de2"), "Prolog push{r4,r5,lr}; sub sp,#0x2c"
    assert rd(0x0245F670, 0xC) == bytes.fromhex("6eb10aeb080090e510008de5"), "Version -> sp+0x10"
    assert rd(0x0245F768, 4) == bytes.fromhex("e4ffffea"), "Zweig ohne FLU-Datei -> 0x0245f700"
    assert rd(FW_SET_TEXT, 0x14) == bytes.fromhex("70402de90050a0e10140a0e1200080e2209c04eb"), "0x0270b4bc"
    assert rd(0x0270B510, 0x14) == bytes.fromhex("014084e2000054e30000d4150000501 3ebffff1a".replace(" ", "")), "Textschleife bis NUL"


def build(with_blobs=True):
    img = (ROOT / "build/fwdc230b_dec.bin").read_bytes()
    rd = lambda a, n: img[a - ROM_BASE:a - ROM_BASE + n]
    res = {}
    for name, addr, fn, _tr, desc in ROUTINES:
        code = asm(fn(), addr)
        assert len(code) <= SLOTS[addr], f"{name} {len(code)} > Slot"
        assert rd(addr, len(code)) == b"\xff" * len(code), f"{name}: Cave nicht 0xFF"
        res[name] = (addr, code, desc)
    for name, addr, orig, s, tgt, cond, link, _tr, desc in HOOKS:
        code = asm(s, addr)
        assert rd(addr, 4).hex() == orig, f"{name}: Original {rd(addr, 4).hex()} != {orig}"
        t, c, l = branch_target(code, addr)
        assert (t, c, l) == (tgt, cond, link), f"{name}: Ziel {t:#x} cond {c:#x} link {l}"
        res[name] = (addr, code, desc, bytes.fromhex(orig))
    info = {}
    if with_blobs:
        model = None
        for name, track, desc in BLOBS:
            code, mdl, sym, cend = build_c(track, diag=int(name in DIAG_BLOBS), hiram=int(name in HIRAM_BLOBS),
                                           fast=int(name in FAST_BLOBS))
            assert len(code) <= SLOTS[FD3C_ADDR] and len(mdl) <= SLOTS[FD3M_ADDR]
            assert rd(FD3C_ADDR, len(code)) == b"\xff" * len(code) and rd(FD3M_ADDR, len(mdl)) == b"\xff" * len(mdl)
            assert model is None or model == mdl, "Modell nicht bytegleich zwischen den Varianten"
            assert len(mdl) == EM_MODEL_SIZE, f"Modellgroesse {len(mdl)} != {EM_MODEL_SIZE}"
            model = mdl
            info[name] = audit_blob(code, cend, track, fast=int(name in FAST_BLOBS))
            info[name]["sym"] = sym
            res[name] = (FD3C_ADDR, code, desc)
        res["FD3M"] = (FD3M_ADDR, model, f"Augenmodell fd3 ({EM_MODEL.name}: EM_STAGES/TESTS/LEAVES, {len(model)} B), "
                                         f"gelesen von FD3C/FD3CT")
        # Ende Modell in der Cave, Rest bis zum Cave-Ende 0xFF (lesbar, MMU-Section 1:1)
        assert FD3M_ADDR + len(model) <= CAVE_END
    fw_facts(rd)
    # Layout: keine Ueberlappung, nichts in belegten Bereichen, alles in den Slots
    used = sorted((v[0], v[0] + len(v[1])) for k, v in res.items() if len(v) == 3 and k not in SAME_SLOT)
    for (a0, a1), (b0, b1) in zip(used, used[1:]):
        assert a1 <= b0, f"Cave-Ueberlappung {a0:#x}..{a1:#x} / {b0:#x}"
    for a0, a1 in used + [(FD3C_ADDR, FD3C_ADDR + len(res[k][1])) for k in SAME_SLOT if k in res]:
        for b0, b1, d in BUSY:
            assert a1 <= b0 or a0 >= b1, f"{a0:#x} kollidiert mit {d}"
        assert any(base <= a0 and a1 <= base + sz for base, sz in SLOTS.items()), f"{a0:#x} ausserhalb der Slots"
    return res, info


def version_entries():
    out = {}
    for n, d in VERSIONS.items():
        out[f"VN{n}A"] = (0x0200011C, b"\x0c", bytes([n]), f"Binaeres Versionsfeld KopieA: 1.{n} ({d})")
        out[f"VN{n}B"] = (0x0202001C, b"\x0c", bytes([n]), f"Binaeres Versionsfeld KopieB: 1.{n}")
        out[f"V{n}A"] = (0x02000166, b"12", str(n).encode(), f"ASCII KopieA: Menue 'Ver:1.{n}'")
        out[f"V{n}B"] = (0x02020066, b"12", str(n).encode(), f"ASCII KopieB: 1.{n}")
    return out


# ===========================================================================
# Selbsttests
# ===========================================================================
L_LVS = e2.L_LVS
A_FDS, A_RAW, A_FDLS, A_P, A_FB = e2.A_FDS, e2.A_RAW, e2.A_FDLS, e2.A_P, e2.A_FB
STK_LO, STK_SP = e2.STK_LO, e2.STK_SP          # FDS-Task
TSTK_LO, TSTK_SP = 0x40D00000, 0x40D10000        # Tracker-Task
LSTK_LO, LSTK_SP = 0x40C00000, 0x40C10000        # LV-Task
HEAP = 0x40540000                                # Firmware-Malloc (Testhalde)
ALT_FB = A_FB + 0x1000000                         # Ersatzpuffer (Zeigerwechsel-Injektion)
SENT = 0x02B9FF00                               # Ruecksprung-Marke (nur im Test-ROM: bx lr)
Mem, s32, ptr_ok, q_of = e2.Mem, e2.s32, e2.ptr_ok, e2.q_of
HEAP0 = None                                     # 1.58: erste malloc-Adresse (None = HEAP), Layout HE
FASTMODE = False                                 # 1.60: Referenz/Tests fuer FD3CF (fastcfg)


class fastcfg:
    """1.60: Referenz + Testgeruest auf FD3CF umstellen (Blockgroesse 0x1480, Kopie, eye2 aus, Ansichten). Innerhalb
    eines layout(...)-Blocks benutzen; HE: erster Block endet genau an 0xC0000000."""
    def __enter__(self):
        g = globals()
        self.old = {k: g[k] for k in ("BLK_SIZE", "FASTMODE", "DG_PATTERNS", "HEAP0")}
        g.update(BLK_SIZE=BLK_SIZE_F, FASTMODE=True, DG_PATTERNS=DG_PATTERNS_F)
        if g["HEAP0"] is not None:
            g["HEAP0"] = 0xC0000000 - BLK_SIZE_F
        return self

    def __exit__(self, *a):
        globals().update(self.old)
        return False


class layout:
    """1.58 (notes/stage_fd3.md 16): Adress-Layout fuer Emulator + Referenz setzen (e2.LAYOUTS: fds/raw/fdls/P/Puffer/
    Halde gemischt hoch/niedrig, je eine Struktur genau bis 0xC0000000, HS/HX ueber 0x80000000). hiram = Referenz mit
    DRAM_HI 0xC0000000 (FD3CH/EYE2C4). Emu/Uni NACH dem Setzen anlegen (Mapping im Konstruktor)."""
    def __init__(self, name, hiram):
        self.name, self.hiram = name, hiram

    def __enter__(self):
        g = globals()
        self.old_e2 = e2.set_layout(self.name, self.hiram)
        self.old = {k: g[k] for k in ("A_FDS", "A_RAW", "A_FDLS", "A_P", "A_FB", "ALT_FB", "HEAP", "HEAP0")}
        lay = e2.LAYOUTS[self.name]
        g.update(A_FDS=lay["fds"], A_RAW=lay["raw"], A_FDLS=lay["fdls"], A_P=lay["P"], A_FB=lay["fb"],
                 ALT_FB=lay["fb"] + 0x1000000, HEAP=lay["heap"], HEAP0=lay["heap0"])
        return lay

    def __exit__(self, *a):
        globals().update(self.old)
        e2.restore_layout(self.old_e2)
        return False


def udiv(n, d):
    return (n & M32) // d


def sdiv(n, d):
    q = abs(n) // d
    return q if n >= 0 else -q


# ---------------------------------------------------------------------------
# (a) armemu: CAVE4E mit Stubs fuer pre/sel/post gegen Stufe 13 / ref_step_d
# ---------------------------------------------------------------------------
def emu_eye_e(code, state, rec, rect, g, idx, rnd, meas=None, subst=None):
    """CAVE4E in armemu. pre-Stub: Original-R (subst=None) oder Zeiger auf einen Ersatz-Record (Liste 15 Woerter);
    sel-Stub: meas(ex,ey,sel,ctrl) bzw. unveraendert; post-Stub prueft r0 = lvs."""
    L = s13.LVS
    calls = dict(pre=0, sel=0, post=0)
    R = L + 0x9DD4 + idx * 0x3C
    RS = 0x40300000

    def udiv_hook(c):
        a, b = c.r[0], c.r[1]
        assert b != 0
        c.r[0] = a // b
        c.r[1], c.r[2], c.r[3], c.r[12] = (rnd.getrandbits(32) for _ in range(4))

    def pre(c):
        x = c.r[0]
        assert x % 8 == 0
        f = [c.rd(x + 4 * k, 4) for k in range(12)]
        exp = [L, g["Wb"], g["Hb"], g["Wq"], g["Hq"], L + 0x8F70, R, idx, g["ox"], g["oy"], 0, L + 0x9D80]
        assert f == exp, f"pre-Kontext {list(map(hex, f))} != {list(map(hex, exp))}"
        calls["pre"] += 1
        c.r[0] = RS if subst is not None else R
        c.r[1], c.r[2], c.r[3], c.r[12] = (rnd.getrandbits(32) for _ in range(4))

    def sel(c):
        x = c.r[0]
        assert x % 8 == 0
        f = [c.rd(x + 4 * k, 4) for k in range(12)]
        exp = [L, g["Wb"], g["Hb"], g["Wq"], g["Hq"], L + 0x8F70, R, idx]
        assert f[:8] == exp, "sel-Kontext"
        calls["sel"] += 1
        if meas is not None:
            ex, ey = meas(f[9], f[10], f[8] & 0xFF, f[8])
            c.wr(x + 36, 4, ex & M32)
            c.wr(x + 40, 4, ey & M32)
        c.r[0], c.r[1], c.r[2], c.r[3], c.r[12] = (rnd.getrandbits(32) for _ in range(5))

    def post(c):
        assert c.r[0] == L and c.r[13] % 8 == 0
        calls["post"] += 1
        c.r[0], c.r[1], c.r[2], c.r[3], c.r[12] = (rnd.getrandbits(32) for _ in range(5))

    cpu = Cpu({CAVE_E4E: code}, hooks={UDIV: udiv_hook, E_PRE: pre, E_SEL: sel, E_POST: post})
    w32 = lambda a, v: cpu.load(a, struct.pack("<I", v & M32))
    w16 = lambda a, v: cpu.load(a, struct.pack("<H", v & 0xFFFF))
    for k, v in ((0, rec["x"]), (4, rec["y"]), (8, rec["w"]), (0xc, rec["h"]), (0x10, 0), (0x14, rec["id"])):
        w32(R + k, v)
    for j, base in enumerate((0x1C, 0x2C)):
        for k in range(4):
            w32(R + base + 4 * k, rec["e"][j][k])
    if subst is not None:
        for k, v in enumerate(subst):
            w32(RS + 4 * k, v)
    X, Y, W, H = rect
    for off, v in ((0x8352, X), (0x8354, Y), (0x8356, W), (0x8358, H), (0x835A, 0x1234), (0x835C, 0x4321)):
        w16(L + off, v)
    for k, v in enumerate(state):
        w32(L + s13.STATE_OFF + 4 * k, v)
    P = L + 0x8F70
    w16(P + 6, g["aH"]); w16(P + 8, g["aV"])
    cpu.load(L + 0x9D80, bytes([1 if g["crop"] else 0]))
    sp = s13.SP0
    frame = {4: g["ox"], 0x14: g["oy"], 0x34: 0, 0x3c: L + 0x9DD4, 0x40: L + 0x9D80}
    for k in range(0, 0x48, 4):
        w32(sp + k, frame.get(k, 0xDEAD0000 + k))
    regs = [rnd.getrandbits(32) for _ in range(16)]
    regs[4], regs[5], regs[6], regs[7] = g["Wb"], g["Hb"], P, L
    regs[8], regs[9], regs[10], regs[11] = g["Hq"], g["Wq"], idx, 0x5A5A1234
    regs[13] = sp
    cpu.r = regs[:]
    pc = cpu.run(CAVE_E4E, {EYE_RET}, max_steps=40000)
    assert pc == EYE_RET
    for i in (4, 5, 6, 7, 8, 9, 10, 11, 13):
        assert cpu.r[i] == regs[i], f"r{i} nicht erhalten"
    assert calls["pre"] == 1 and calls["post"] == 1, calls
    for rw, a, n, v in cpu.trace_mem:
        if rw == "w":
            ok = (L + s13.STATE_OFF <= a < L + s13.STATE_OFF + 24 or a in (L + 0x835A, L + 0x835C)
                  or sp - FR - GL - 8 <= a < sp)
            assert ok, f"Schreibzugriff ausserhalb {a:#x}"
    st = [cpu.rd(L + s13.STATE_OFF + 4 * k, 4) for k in range(6)]
    return st, (cpu.rd(L + 0x835A, 2), cpu.rd(L + 0x835C, 2)), calls


def selftest_a(code, n_seq, n_frames=60, seed=13):
    """(a1) pre liefert R, sel laesst ex/ey -> bitgleich Stufe 13 (s13.ref_step); (a2) sel verschiebt -> ref_step_d
    (= eye2-Einhaengestelle); (a3) pre liefert Ersatz-Record (andere Augen, auch w=0 -> beide sichtbar) ->
    ref_step_d auf dem Ersatz-Record, Punkt im Gesichtsrechteck."""
    rnd = random.Random(seed)
    n = 0
    for g, state, frames in e2.gen_frames(rnd, n_seq, n_frames):
        for rec, rect, idx in frames:
            exp = s13.ref_step(state, rec, rect, g)
            got_s, got_ab, calls = emu_eye_e(code, state, rec, rect, g, idx, rnd)
            assert (got_s, got_ab) == exp, "CAVE4E(aus) != CAVE4C"
            state = exp[0]
            n += 1
    rnd = random.Random(seed + 1)
    shift = lambda ex, ey, sel, ctrl: ((ex + (ex * 7 + sel * 13 + (ctrl >> 24) * 5) % 41 - 20) & 0x7FF,
                                       (ey + (ey * 5 + 3) % 29 - 14) & 0x7FF)
    m = 0
    for g, state, frames in e2.gen_frames(rnd, max(10, n_seq // 3), n_frames):
        for rec, rect, idx in frames:
            exp = e2.ref_step_d(state, rec, rect, g, shift)
            got = emu_eye_e(code, state, rec, rect, g, idx, rnd, shift)[:2]
            assert got == exp, "CAVE4E(sel verschiebt) != ref_step_d"
            state = exp[0]
            m += 1
    rnd = random.Random(seed + 2)
    k3 = 0
    for g, state, frames in e2.gen_frames(rnd, max(10, n_seq // 3), n_frames):
        for rec, rect, idx in frames:
            sub = dict(rec)
            fx, fy, fw = rec["x"], rec["y"], max(rec["w"], 8)
            sub["e"] = []
            for j in range(2):
                cx = fx + fw * (3 + 2 * j) // 8 + rnd.randint(-3, 3)
                cy = fy + fw // 3 + rnd.randint(-3, 3)
                k = max(1, fw // 10)
                sub["e"].append([max(cx - k, 0), max(cy - k, 0), 2 * k, 2 * k])
            words = [rec["x"], rec["y"], rec["w"], rec["h"], 0, rec["id"]] + \
                [rnd.getrandbits(32)] + sub["e"][0] + sub["e"][1]
            exp = e2.ref_step_d(state, sub, rect, g, None)
            got = emu_eye_e(code, state, rec, rect, g, idx, rnd, None, subst=words)[:2]
            assert got == exp, "CAVE4E(Ersatz-Record) != ref_step_d(Ersatz)"
            if exp[1] != (0, 0):
                pt = s12.eye_unpack(*exp[1])
                assert pt and rect[0] <= pt[0] <= rect[0] + rect[2] and rect[1] <= pt[1] <= rect[1] + rect[3]
            state = exp[0]
            k3 += 1
    return (f"(a) CAVE4E (armemu): pre->R/sel unveraendert {n} Frames bitgleich Stufe 13 (s13.ref_step); "
            f"sel verschiebt {m} Frames == ref_step_d; Ersatz-Record {k3} Frames == ref_step_d(Ersatz), Punkt im "
            f"Gesichtsrechteck; Kontexte/Register/Schreibzugriffe geprueft")


# ---------------------------------------------------------------------------
# unicorn-Grundgeruest: ROM + Caves + Blobs, Firmware-Stubs als Python-Hooks
# ---------------------------------------------------------------------------
def eye2_blob(name=EYE2_BLOB):
    sys.path.insert(0, str(ROOT / "tools"))
    from apply_patch import PATCHES
    a, o, code, d = PATCHES[name]
    assert a == EYE2C_ADDR
    return code


class Emu:
    STUBS = (FW_SET_TEXT, FW_OTM, FW_INVAL, FW_MALLOC, FW_CRE_TSK, FW_STA_TSK, FW_CRE_FLG, FW_SET_FLG, FW_CLR_FLG, FW_WAI_FLG, FW_DLY,
             FW_REF_TSK, FW_CHG_PRI, FW_RST_PRI)

    def __init__(self, res, blob_name, check_ref=True):
        from unicorn import Uc, UC_ARCH_ARM, UC_MODE_ARM, UC_PROT_READ, UC_PROT_EXEC, UC_PROT_ALL
        rom = bytearray((ROOT / "build/fwdc230b_dec.bin").read_bytes()[:0x1000000])
        put = lambda a, b: rom.__setitem__(slice(a - ROM_BASE, a - ROM_BASE + len(b)), b)
        for k in ("CAVE4E", "CAVEV3", "CAVEH", "CAVEQ", "FD3M", "HEYED", "HMEN", "HFRM", "HFREE"):
            put(res[k][0], res[k][1])
        put(FD3C_ADDR, res[blob_name][1])
        put(EYE2C_ADDR, eye2_blob(EYE2_FOR.get(blob_name, EYE2_BLOB)))
        self.track = blob_name == "FD3CT"
        self.diag = blob_name in DIAG_BLOBS
        self.hiram = blob_name in HIRAM_BLOBS
        self.fast = blob_name in FAST_BLOBS
        assert not check_ref or self.fast == FASTMODE, "Referenz-FASTMODE passt nicht zum Blob (fastcfg)"
        assert not check_ref or (e2.DRAM_HI == 0xC0000000) == self.hiram, "Referenz-DRAM_HI passt nicht zum Blob (layout)"
        bxlr = bytes.fromhex("1eff2fe1")
        for a in self.STUBS:
            put(a, bxlr)
        put(SENT, bxlr)
        self.uc = uc = Uc(UC_ARCH_ARM, UC_MODE_ARM)
        uc.mem_map(ROM_BASE, 0x1000000, UC_PROT_READ | UC_PROT_EXEC)
        uc.mem_write(ROM_BASE, bytes(rom))
        self.maps = list(e2.EXTRA_MAPS or [(A_FB, 0x02000000)])     # 1.58: Adress-Layouts (set_layout)
        for base, size in ((0x40000000, 0x00600000), (LSTK_LO, 0x10000), (TSTK_LO, 0x10000),
                           (STK_LO, 0x110000)) + tuple(self.maps):
            uc.mem_map(base, size, UC_PROT_ALL)

    # --- Speicher ---
    def r32(self, a): return struct.unpack("<I", bytes(self.uc.mem_read(a, 4)))[0]
    def r16(self, a): return struct.unpack("<H", bytes(self.uc.mem_read(a, 2)))[0]
    def w32(self, a, v): self.uc.mem_write(a, struct.pack("<I", v & M32))
    def load_mem(self, m):
        for base, d in m.reg.items():
            self.uc.mem_write(base, bytes(d))
    def save_mem(self, m):
        for base, d in m.reg.items():
            d[:] = bytes(self.uc.mem_read(base, len(d)))


class OS:
    """Testmodell der Firmware-Helfer (malloc, otm, Task/Flag-API) — gleiche Zustandsmaschine fuer Emulator und
    Referenz."""
    def __init__(self, otm_seq, malloc_ok=True, fail=(), used_tids=60, ref_err=None, heap=None, on_otm=None, tick=0):
        self.otm = iter(otm_seq)
        self.ref_err = ref_err                          # Test: ref_tsk liefert immer diesen Fehlercode
        self.used = set(range(1, used_tids + 1))       # belegte Task-IDs (tk_ref_tsk -> E_OK)
        self.heap = heap if heap is not None else (HEAP0 if HEAP0 is not None else HEAP)   # 1.58: Layout HE
        self.malloc_ok = malloc_ok
        self.fail = set(fail)          # {"cre_flg", "cre_tsk", "sta_tsk"}
        self.flg_next, self.tid_next = 0x31, 0x51
        self.log = []
        self.n_otm, self.last, self.extra = 0, 0, 0
        self.on_otm, self.target = on_otm, None          # 1.60: Injektion beim k-ten otm-Aufruf (wie ring_inject)
        self.tick = tick                                 # 1.60: nach Ende der Folge: Uhr +1 ms je `tick` Aufrufe (0 = aus)

    def get_otm(self):
        self.n_otm += 1
        if self.on_otm and self.n_otm == self.on_otm[0] and self.target is not None:
            self.on_otm[1](self.target)
        try:
            v = next(self.otm)
        except StopIteration:
            if not self.tick:
                raise
            self.extra += 1
            return 0, (self.last + self.extra // self.tick) & M32
        if v[0] == 0:
            self.last = v[1]
        return v

    def malloc(self, size):
        self.log.append(("malloc", size))
        if not self.malloc_ok:
            return 0
        a = self.heap
        self.heap += max(0x1000, (size + 0xFFF) & ~0xFFF)
        return a

    def cre_flg(self):
        self.log.append(("cre_flg",))
        if "cre_flg" in self.fail:
            return -1
        self.flg_next += 1
        return self.flg_next

    def cre_tsk(self, prio, stk):
        self.log.append(("cre_tsk", prio, stk))
        if "cre_tsk" in self.fail:
            return -2
        self.tid_next += 1
        while self.tid_next in self.used:
            self.tid_next += 1
        return self.tid_next

    def sta_tsk(self):
        self.log.append(("sta_tsk",))
        return 0 if "sta_tsk" in self.fail else 1

    def ref_tsk(self, tid):
        if self.ref_err is not None:
            return self.ref_err
        return 0 if tid in self.used else -(42 << 16)   # E_NOEXS

    def free_tids(self):
        self.log.append(("zaehle",))
        used = sum(1 for i in range(1, MAXTSK + 1) if (self.ref_tsk(i) & M32) != 0xFFD60000)
        return 0 if used < 3 or used > MAXTSK else MAXTSK - used


# ---------------------------------------------------------------------------
# Python-Referenz des C-Glues (unabhaengig geschrieben; eye_locate/eye_track = Host-C, gcc, gleiche Quelle)
# ---------------------------------------------------------------------------
_LIB = None


def host_lib():
    global _LIB
    if _LIB is None:
        import fd3_host
        _LIB = fd3_host.Lib(model=str(EM_MODEL))
        _LIB.lib.eye_locate.restype = ctypes.c_int
        _LIB.lib.eye_track_step.restype = ctypes.c_int
    return _LIB


def host_locate(plane, off, stride, W, H, box):
    lib = host_lib()
    p = dict(lib.el_default, np=NP, ex_q8=123, ey_q8=65, uq_q8=64, conf_thr=CONF_THR)
    P = lib.ELP(*[p[f] for f in lib.el_fields])
    fb = (ctypes.c_int32 * 4)(*box)
    out = (ctypes.c_int32 * 8)()
    ptr = ctypes.c_void_p(plane.ctypes.data + off)
    st = lib.lib.eye_locate(ptr, stride, W, H, fb, out, ctypes.byref(P))
    return st, [tuple(out[4 * k:4 * k + 4]) for k in range(2)]


_FLIB = None


def host_fast_lib():
    """1.60: eye_fast.c (Host-gcc, EZ_N = FAST_N) — Referenz fuer die Suche auf der Kopie."""
    global _FLIB
    if _FLIB is None:
        import fd3_host
        td = Path(tempfile.mkdtemp())
        so = td / "ez.so"
        subprocess.check_call(["gcc", "-O2", "-std=c99", "-Wall", "-shared", "-fPIC", f'-DEM_MODEL="{EM_MODEL}"',
                               f"-DEZ_N={FAST_N}", "-I", str(FD3_DIR), "-o", str(so), str(FD3_DIR / "fd3_fast_all.c")])
        lib = ctypes.CDLL(str(so))
        src = (FD3_DIR / "eye_fast.c").read_text()
        fields, dflt = fd3_host.c_struct(src, "ez_params", "EZ_DEFAULTS", fd3_host.Lib._model_defs(str(EM_MODEL)))
        P = type("EZP", (ctypes.Structure,), {"_fields_": [(f, ctypes.c_int32) for f in fields]})
        _FLIB = (lib, fields, dflt, P)
    return _FLIB


def host_fast_search(cb, g, box):
    """Suche auf der Kopie cb (64x64 Bytes) mit Geometrie g = (x0, y0, step) -> (Status, Augen Bild-Q4, Kopie-Q8)."""
    lib, fields, dflt, P = host_fast_lib()
    p = dict(dflt, np=FAST_NP, ex_q8=123, ey_q8=65, uq_q8=64, ntp=FAST_NTREE, nte=FAST_NTREE, conf_thr=FAST_CONF,
             iodn=FAST_IODN, cy_q8=FAST_CYQ8)
    PP = P(*[p[f] for f in fields])
    buf = ctypes.create_string_buffer(bytes(cb), FAST_N * FAST_N)
    geo = (ctypes.c_int32 * 3)(*g)
    fb = (ctypes.c_int32 * 4)(*box)
    out = (ctypes.c_int32 * 8)()
    ce = (ctypes.c_int32 * 4)()
    st = lib.eye_fast_search(buf, geo, fb, out, ctypes.byref(PP), ce)
    return st, [tuple(out[4 * k:4 * k + 4]) for k in range(2)], list(ce)


def ref_ez_geom(box):
    """Spiegel von ez_geom (unabhaengig): step = ceil(2*u0/iodn) >= 256, Start-Augenmitte auf (N/2, N*cy/256)."""
    x, y, w, h = box
    step = max(256, (2 * w * 64 + FAST_IODN - 1) // FAST_IODN)
    mx, my = (x << 8) + w * 123, (y << 8) + h * 65
    return mx - (FAST_N >> 1) * step, my - ((FAST_N * FAST_CYQ8) >> 8) * step, step


def ref_copy_idx(g, W, H):
    x0, y0, st = g
    h = st >> 1
    cl = lambda v, hi: min(max(v, 0), hi)
    return [cl((x0 + i * st + h) >> 8, W - 1) for i in range(FAST_N)], [cl((y0 + j * st + h) >> 8, H - 1) for j in range(FAST_N)]


def ref_contrast_cp(cb, ce, k):
    ex, ey, ox, oy = ce[2 * k], ce[2 * k + 1], ce[2 - 2 * k], ce[3 - 2 * k]
    step = max(1, (abs(ex - ox) + abs(ey - oy)) >> 12)
    cx, cy = ex >> 8, ey >> 8
    cl = lambda v: min(max(v, 0), FAST_N - 1)
    vals = [cb[cl(cy + j * step) * FAST_N + cl(cx + i * step)] for j in range(-3, 4) for i in range(-3, 4)]
    return max(vals) - min(vals)


def ms_class(ms):
    return 0 if ms < 10 else 1 if ms < 20 else 2 if ms < 40 else 3 if ms < 80 else 4


def ref_cal_win(os_, mdl):
    rc, t0 = os_.get_otm()
    if rc: return 0
    sp = 0
    while True:
        rc, t = os_.get_otm()
        if rc: return 0
        if t != t0: break
        sp += 1
        if sp >= CAL_MAXSPIN: break
    if t == t0: return 0
    t0, n = t, 0
    while True:
        n += 1
        rc, t = os_.get_otm()
        if rc: return 0
        if ((t - t0) & M32) >= CAL_K: return n
        if n >= CAL_MAXCH: return 0


def ref_cal_run(m, b, os_):
    nc = ref_cal_win(os_, 0)
    nm = ref_cal_win(os_, 1) if nc else 0
    if not nc or not nm:
        return None
    first = m.r16(b + DGF_CAL) == 0
    for base, v in ((DGF_CALV, nc), (DGF_CALV + 12, nm)):
        c = [m.r32(base + b + 4 * i) for i in range(3)]
        if first:
            c = [v, v, v]
        else:
            c = [min(c[0], v), (c[1] + (s32((v - c[1]) & M32) >> 2)) & M32, max(c[2], v)]
        for i in range(3):
            m.wr(b + base + 4 * i, 4, c[i])
    v = m.r16(b + DGF_CAL)
    if v < 0xFFFF:
        m.wr(b + DGF_CAL, 2, v + 1)
    return nc, nm


def host_track_init(plane, off, stride, W, H, eyes):
    lib = host_lib()
    P = lib.ETP(*[lib.et_default[f] for f in lib.et_fields])
    stt = ctypes.create_string_buffer(256)
    ev = (ctypes.c_int32 * 8)(*[v for e in eyes for v in e])
    lib.lib.eye_track_init(stt, ctypes.c_void_p(plane.ctypes.data + off), stride, W, H, ev, ctypes.byref(P))
    return bytes(stt.raw[:248])


def host_track_step(state, plane, off, stride, W, H):
    lib = host_lib()
    P = lib.ETP(*[lib.et_default[f] for f in lib.et_fields])
    stt = ctypes.create_string_buffer(bytes(state) + b"\0" * (256 - len(state)), 256)
    out = (ctypes.c_int32 * 8)()
    r = lib.lib.eye_track_step(stt, ctypes.c_void_p(plane.ctypes.data + off), stride, W, H, out, ctypes.byref(P))
    return r, bytes(stt.raw[:248]), [tuple(out[4 * k:4 * k + 4]) for k in range(2)]


# Blockfelder (Offsets == fd3_glue.c OFFCHK)
B_DCHK, B_D1, B_D2, B_D3, B_TPLV, B_TPMS, B_TPOK, B_SUBST, B_FBUSY, B_REC = \
    0x10, 0x14, 0x18, 0x1c, 0x20, 0x24, 0x28, 0x2c, 0x30, 0x34
B_TSTATE, B_TTRIES, B_LVS, B_TOBJ, B_FLG, B_MSEQ, B_MMAP, B_MGEO, B_MST = \
    0x70, 0x74, 0x78, 0x80, 0x90, 0x98, 0x9c, 0xa0, 0xf4
B_VIEW, B_RUN, B_FSEQ, B_QCHK, B_QTO = 0x1f4, 0x1f8, 0x1fc, 0x200, 0x204
B_TBUSY, B_TACT, B_TSEQ, B_TCHK, B_T1, B_T2, B_TGEO, B_TMAP, B_TST = \
    0x208, 0x20c, 0x210, 0x214, 0x218, 0x21c, 0x220, 0x274, 0x278
B_PCNT, B_LMAP, B_TFREE, B_MPCNT, B_MGEN, B_MTID, B_GEN, B_QERR, B_TPCNT, B_TGEN, B_TTID = \
    0x378, 0x37c, 0x380, 0x384, 0x388, 0x38c, 0x390, 0x394, 0x398, 0x39c, 0x3a0
B_MMS, B_TMS = 0x3a4, 0x3a8
GEO_F = ("fdW", "fdH", "hd", "vd", "offX", "offY", "cW", "cH", "QW", "QH", "aH", "aV", "wb", "hb", "wq", "hq", "ox",
         "oy", "crop", "W", "H")


_DS = {}                    # 1.56: Stelle/Wert des letzten Rueckgabegrunds (Spiegel von fd3_frm.dsite/dptr/dloc/ddt)


def _ds(r, s, p=0):
    _DS.update(s=s, p=p & M32)
    return r


def ref_get_blk(m, lvs, create, os_, track):
    p, c = m.r32(lvs + OFF_PTR), m.r32(lvs + OFF_PCHK)
    if c == p ^ PTR_MAGIC and ptr_ok(p, BLK_SIZE) and m.r32(p) == BLK_MAGIC and m.r32(p + 4) == p and \
            m.r32(p + 8) == BLK_SIZE:
        return p
    if not create:
        return 0
    if FASTMODE and c == p ^ REJ_MAGIC and p != 0:
        return 0
    q = os_.malloc(BLK_SIZE)
    if FASTMODE and q != 0 and not ptr_ok(q, BLK_SIZE):
        m.wr(lvs + OFF_PTR, 4, q); m.wr(lvs + OFF_PCHK, 4, q ^ REJ_MAGIC)
        return 0
    if not ptr_ok(q, BLK_SIZE):
        return 0
    for i in range(0, BLK_SIZE, 4):
        m.wr(q + i, 4, 0)
    m.wr(q + 4, 4, q); m.wr(q + 8, 4, BLK_SIZE); m.wr(q + 12, 4, 0x54 if track else 0x4C); m.wr(q, 4, BLK_MAGIC)
    m.wr(lvs + OFF_PTR, 4, q); m.wr(lvs + OFF_PCHK, 4, q ^ PTR_MAGIC)
    return q


def fd2img(v8, f, dec, off, crop):
    return dec * (off * 256 + 128 + sdiv((v8 - 128) * (crop - 1), f - 1))


def img2fd(X8, f, dec, off, crop):
    t = sdiv(X8, dec) - off * 256 - 128
    return 128 + sdiv(t * (f - 1), crop - 1)


def ref_geo(m, lvs):
    fds = m.r32(lvs + 0x9740)
    if not ptr_ok(fds, 0x100): return _ds("Q", 1, fds), None
    f = dict(fds=fds)
    for k, o in (("fdW", 0x30), ("fdH", 0x32), ("W", 0x34), ("H", 0x36), ("QW", 0x64), ("QH", 0x66)):
        f[k] = m.r16(fds + o)
    f["hd"], f["vd"] = m.r8(fds + 0x38), m.r8(fds + 0x39)
    for k, o in (("offX", 0x3c), ("offY", 0x40), ("cW", 0x44), ("cH", 0x48)):
        f[k] = m.r32(fds + o)
    if f["fdW"] != m.r16(fds + 0xb8) or f["fdH"] != m.r16(fds + 0xba): return _ds("G", 1), f
    if not (32 <= f["fdW"] <= 480 and 16 <= f["fdH"] <= 480 and 0 < f["QW"] <= 8192 and 0 < f["QH"] <= 8192):
        return _ds("G", 2), f
    if not (64 <= f["W"] <= 8192 and 64 <= f["H"] <= 8192 and 1 <= f["hd"] <= 63 and 1 <= f["vd"] <= 63):
        return _ds("G", 3), f
    if not (2 <= f["cW"] <= 4096 and 2 <= f["cH"] <= 4096 and f["offX"] <= 4096 and f["offY"] <= 4096):
        return _ds("G", 4), f
    if ((f["offX"] + f["cW"]) * f["hd"]) & M32 > f["W"] or ((f["offY"] + f["cH"]) * f["vd"]) & M32 > f["H"]:
        return _ds("G", 5), f
    return None, f


def ref_frame_open(m, lvs, f, os_):
    W, H = f["W"], f["H"]
    P = m.r32(lvs + 0x94e0)
    if not ptr_ok(P, 0x110): return _ds("Q", 4, P)
    if (m.r16(P + 6), m.r16(P + 8), m.r16(P + 0xfc), m.r16(P + 0xfe)) != (W, H, W, H): return _ds("G", 6)
    if m.r8(P + 0x108) != 0 or m.r8(P + 0xe) != 2: return _ds("G", 7)
    stride, bh = m.r16(P + 0xa), m.r16(P + 0xc)
    if stride < W or bh < H or stride > 8192: return _ds("G", 8)
    voff = (bh - H) >> 1
    if m.r8(lvs + 0x9d7c) in (0x19, 0x1a):
        voff = m.r16(lvs + 0xd262)
    if voff > 8192: return _ds("G", 9)
    plane = m.r32(lvs + 0x9ba4)
    if plane == 0 or plane > 0x1790 * 0xFA0 or ((voff + H) * stride + 64) & M32 > plane: return _ds("G", 10)
    if m.r16(lvs + 0x94ee) > 1: return _ds("R", 1)
    rc, t0 = os_.get_otm()                      # vor i0 (Fixrunde, review_fd3_producer N1)
    if rc: return _ds("T", 1)
    i0 = m.r32(lvs + 0x9b10)
    if i0 > 3: return _ds("R", 2)
    slot = lvs + 0x9b00 + 4 * i0
    buf = m.r32(slot)
    if not ptr_ok(buf, plane): return _ds("Q", 5, buf)
    f.update(buf=buf, img=buf + voff * stride, voff=voff, stride=stride, i0=i0, slot=slot, t0=t0 & M32)
    return None


def ref_frame_close(m, lvs, f, os_):
    i1, buf1 = m.r32(lvs + 0x9b10), m.r32(f["slot"])
    if i1 > 3 or ((i1 - f["i0"]) & 3) > 1 or buf1 != f["buf"]:
        return _ds("R", 3 if i1 > 3 else (4 if ((i1 - f["i0"]) & 3) > 1 else 5))
    rc, t1 = os_.get_otm()
    if rc: return _ds("T", 2)
    f["t1"] = t1 & M32
    _DS["dt"] = min((t1 - f["t0"]) & M32, 255)
    if ((t1 - f["t0"]) & M32) > TMAX_MS: return _ds("T", 3)
    return None


def ref_inval(f, xa, ya, xb, yb, log):
    xa, ya, xb, yb = max(xa, 0), max(ya, 0), min(xb, f["W"]), min(yb, f["H"])
    for y in range(ya, yb):
        a = f["img"] + y * f["stride"] + xa
        e = a + (xb - xa)
        a0 = a & ~31
        if a0 < f["buf"]:
            a0 += 32
        if xb > xa and e > a0:
            log.append((a0, e - a0))


def ref_locate(m, ctx, f_out, os_, planes, inval_log):
    lvs = ctx["lvs"]
    r, f = ref_geo(m, lvs)
    f_out.update(f or {})
    f = f_out
    if r: return r, None, None
    fds = f["fds"]
    fdls = m.r32(fds + 0x20)
    if not ptr_ok(fdls, 0x30): return _ds("Q", 2, fdls), None, None
    cnt = m.r32(fdls + 0x28)
    if cnt > 16 or ctx["midx"] >= cnt: return _ds("K", 1), None, None
    raw = m.r32(fds + 0x4c)
    if not ptr_ok(raw, 16 * 0x60): return _ds("Q", 3, raw), None, None
    e = raw + ctx["midx"] * 0x60
    rec = ctx["rec"]
    if m.r32(e + 0x4c) != m.r32(rec + 0x14): return _ds("K", 2), None, None
    x8, y8, w8, h8 = s32(m.r32(e)), s32(m.r32(e + 4)), m.r32(e + 8), m.r32(e + 12)
    QW, QH, fdW, fdH = f["QW"], f["QH"], f["fdW"], f["fdH"]
    if (q_of(max(x8, 0), QW, fdW), q_of(max(y8, 0), QH, fdH), q_of(w8, QW, fdW), q_of(h8, QH, fdH)) != \
            tuple(m.r32(rec + 4 * k) for k in range(4)):
        return _ds("K", 3), None, None
    if not (0 < w8 <= 480 * 256 and 0 < h8 <= 480 * 256 and -480 * 256 <= x8 <= 480 * 256 and
            -480 * 256 <= y8 <= 480 * 256):
        return _ds("K", 4), None, None
    cx8 = fd2img(x8 + (w8 >> 1), fdW, f["hd"], f["offX"], f["cW"])
    cy8 = fd2img(y8 + (h8 >> 1), fdH, f["vd"], f["offY"], f["cH"])
    sx8 = f["hd"] * ((w8 * (f["cW"] - 1)) // (fdW - 1))
    sy8 = f["vd"] * ((h8 * (f["cH"] - 1)) // (fdH - 1))
    bw, bh = (sx8 + 128) >> 8, (sy8 + 128) >> 8
    bx, by = (cx8 - bw * 128 + 128) >> 8, (cy8 - bh * 128 + 128) >> 8
    f["box"] = (bx, by, bw, bh)
    if min(bw, bh) < FW_MIN: return "S", None, None
    if max(bw, bh) > FW_MAX: return "L", None, None
    if bx + bw <= 0 or by + bh <= 0 or bx >= f["W"] or by >= f["H"]: return "B", None, None
    if FASTMODE:
        return ref_locate_fast(m, ctx, f, os_, planes, inval_log, (bx, by, bw, bh))
    r = ref_frame_open(m, lvs, f, os_)
    if r: return r, None, None
    ref_inval(f, bx - (bw >> 3), by - (bh >> 3), bx + bw + (bw >> 3), by + bh + (bh >> 3), inval_log)
    plane = planes[f["buf"]]
    _DS["loc"] = True
    st, eyes = host_locate(plane, f["img"] - f["buf"], f["stride"], f["W"], f["H"], (bx, by, bw, bh))
    f["eyes"], f["el"] = eyes, st

    def contrast(e, o):
        step = max(1, (abs(e[0] - o[0]) + abs(e[1] - o[1])) >> 8)
        cx, cy = e[0] >> 4, e[1] >> 4
        vals = []
        for j in range(-3, 4):
            for i in range(-3, 4):
                x, y = min(max(cx + i * step, 0), f["W"] - 1), min(max(cy + j * step, 0), f["H"] - 1)
                vals.append(int(plane.reshape(-1)[f["img"] - f["buf"] + y * f["stride"] + x]))
        return max(vals) - min(vals)
    flat = st == 2 and (contrast(eyes[0], eyes[1]) < CMIN or contrast(eyes[1], eyes[0]) < CMIN)
    r = ref_frame_close(m, lvs, f, os_)
    if r: return r, None, None
    if st != 2: return "C", None, None
    if flat: return "F", None, None
    q = []
    for k in range(2):
        X8, Y8 = eyes[k][0] << 4, eyes[k][1] << 4
        if X8 < 0 or Y8 < 0 or X8 >= f["W"] << 8 or Y8 >= f["H"] << 8: return "B", None, None
        u8 = img2fd(X8, fdW, f["hd"], f["offX"], f["cW"])
        v8 = img2fd(Y8, fdH, f["vd"], f["offY"], f["cH"])
        if u8 < 0 or v8 < 0 or u8 >= fdW << 8 or v8 >= fdH << 8: return "B", None, None
        q += [((u8 * QW + (fdW << 7)) & M32) // (fdW << 8), ((v8 * QH + (fdH << 7)) & M32) // (fdH << 8)]
    return "A", q, eyes


def ref_locate_fast(m, ctx, f, os_, planes, inval_log, box):
    """1.60: Kopierphase (Ring/Zeit), dann Suche auf der Kopie ohne Riss-/Zeitgrenze."""
    import numpy as np
    lvs = ctx["lvs"]
    g = ref_ez_geom(box)
    r = ref_frame_open(m, lvs, f, os_)
    if r: return r, None, None
    _DS["loc"] = True
    xi, rows = ref_copy_idx(g, f["W"], f["H"])
    h = g[2] >> 1
    xa = min(max((g[0] + h) >> 8, 0), f["W"] - 1)
    xb = min(max((g[0] + (FAST_N - 1) * g[2] + h) >> 8, 0), f["W"] - 1) + 1
    prev = -1
    for y in rows:
        if y != prev:
            ref_inval(f, xa, y, xb, y + 1, inval_log)
            prev = y
    plane = planes[f["buf"]].reshape(-1)
    off = f["img"] - f["buf"]
    idx = off + np.array(rows, dtype=np.int64)[:, None] * f["stride"] + np.array(xi, dtype=np.int64)[None, :]
    cb = plane[idx].astype(np.uint8).tobytes()
    b = m.r32(lvs + OFF_PTR)
    for i in range(0, len(cb), 4):
        m.wr(b + CBUF_OFF + i, 4, struct.unpack_from("<I", cb, i)[0])
    f["geo"], f["cb"] = g, cb
    r = ref_frame_close(m, lvs, f, os_)
    if r: return r, None, None
    st, eyes, ce = host_fast_search(cb, g, box)
    f["eyes"], f["el"], f["ce"] = eyes, st, ce
    flat = st == 2 and (ref_contrast_cp(cb, ce, 0) < CMIN or ref_contrast_cp(cb, ce, 1) < CMIN)
    rc, t2 = os_.get_otm()
    if rc == 0:
        _DS["cm"] = (t2 - f["t1"]) & M32
    if st != 2: return "C", None, None
    if flat: return "F", None, None
    q = []
    fdW, fdH, QW, QH = f["fdW"], f["fdH"], f["QW"], f["QH"]
    for k in range(2):
        X8, Y8 = eyes[k][0] << 4, eyes[k][1] << 4
        if X8 < 0 or Y8 < 0 or X8 >= f["W"] << 8 or Y8 >= f["H"] << 8: return "B", None, None
        u8 = img2fd(X8, fdW, f["hd"], f["offX"], f["cW"])
        v8 = img2fd(Y8, fdH, f["vd"], f["offY"], f["cH"])
        if u8 < 0 or v8 < 0 or u8 >= fdW << 8 or v8 >= fdH << 8: return "B", None, None
        q += [((u8 * QW + (fdW << 7)) & M32) // (fdW << 8), ((v8 * QH + (fdH << 7)) & M32) // (fdH << 8)]
    return "A", q, eyes


def ref_dg_update(m, b, r):
    """Spiegel von dg_update() (1.56)."""
    def inc(o):
        v = m.r16(b + o)
        if v < 0xFFFF:
            m.wr(b + o, 2, v + 1)
    if r in DG_KEY:
        inc(DG_HIST + 2 * DG_KEY.index(r))
    if _DS.get("loc"):
        inc(DG_LCNT)
        if "dt" in _DS and _DS["dt"] > m.r8(b + DG_LMS):
            m.wr(b + DG_LMS, 1, _DS["dt"])
    if FASTMODE:
        if "dt" in _DS:
            inc(DGF_CP + 2 * ms_class(_DS["dt"]))
        if "cm" in _DS:
            cm = _DS["cm"]
            inc(DGF_CM + 2 * ms_class(cm))
            if cm > m.r8(b + DGF_CMAX):
                m.wr(b + DGF_CMAX, 1, min(cm, 255))
    s, p = _DS.get("s", 0), _DS.get("p", 0)
    if not 1 <= s <= 15:
        return
    if r == "Q":
        if s > 5:
            return
        inc(DG_QCNT + 2 * (s - 1))
        if m.r8(b + DG_QFSITE) == 0:
            m.wr(b + DG_QFPTR, 4, p); m.wr(b + DG_QFSITE, 1, s)
        m.wr(b + DG_QLSITE, 1, s); m.wr(b + DG_QLPTR, 4, p); m.wr(b + DG_QLCHK, 4, p ^ s ^ DG_QMAGIC)
        return
    j = DG_WKEY.find(r)
    if j < 0:
        return
    if m.r8(b + DG_SF + j) == 0:
        m.wr(b + DG_SF + j, 1, s)
    m.wr(b + DG_SL + j, 1, s)
    m.wr(b + DG_SMASK + 2 * j, 2, m.r16(b + DG_SMASK + 2 * j) | 1 << s)


def ref_pre(m, ctx, os_, planes, track, inval_log, diag=False):
    """Spiegel von fd3_pre(). Rueckgabe (Record-Adresse, info)."""
    _DS.clear()
    info = {}
    lvs = ctx["lvs"]
    rc, ts = os_.get_otm()
    ts_ok = rc == 0
    b = ref_get_blk(m, lvs, True, os_, track)
    info["blk"] = b
    if not b:
        return ctx["rec"], info
    W = lambda o, v: m.wr(b + o, 4, v & M32)
    R_ = lambda o: m.r32(b + o)
    W(B_SUBST, 0); W(B_FBUSY, 1)
    W(B_PCNT, R_(B_PCNT) + 1)
    # tact_update
    lv = m.r32(LVCNT)
    d1, d2, d3 = R_(B_D1), R_(B_D2), R_(B_D3)
    dok = R_(B_DCHK) == d1 ^ d2 ^ d3 ^ DIAG_MAGIC
    if not ts_ok:
        W(B_TPOK, 0)
    else:
        if R_(B_TPOK) == 1 and dok:
            df, dm = (lv - R_(B_TPLV)) & M32, (ts - R_(B_TPMS)) & M32
            if df <= 255 and dm <= 2000:
                f4, mm = d2 & 0xFFFF, d2 >> 16
                if f4 == 0 and mm == 0:
                    f4, mm = df << 4, dm
                else:
                    f4 = f4 + (((df << 4) - f4) >> 2)
                    mm = mm + ((dm - mm) >> 2)
                f4 = min(f4 & M32, 0xFFFF)
                d2 = (f4 | mm << 16) & M32
                W(B_D2, d2); W(B_DCHK, d1 ^ d2 ^ d3 ^ DIAG_MAGIC)
        W(B_TPLV, lv); W(B_TPMS, ts); W(B_TPOK, 1)
    R0 = ctx["rec"]
    w1_, w2_ = m.r32(R0 + 0x24), m.r32(R0 + 0x34)
    if w1_ and w2_:
        c1, c2 = (m.r32(R0 + 0x1c) + (w1_ >> 1)) & M32, (m.r32(R0 + 0x2c) + (w2_ >> 1)) & M32
        if c1 != c2:
            W(B_LMAP, 1 | (2 if c1 > c2 else 0))
    if track:
        ts_, tt = R_(B_TSTATE), R_(B_TTRIES)
        if ts_ < 3 and tt < TASK_TRIES and ts_ == 0 and tt == 0 and m.r32(lvs + OFF_TMARK) == TASK_MARK:
            W(B_TTRIES, TASK_TRIES)
        elif ts_ < 3 and tt < TASK_TRIES:
            m.wr(lvs + OFF_TMARK, 4, TASK_MARK)
            W(B_TTRIES, tt + 1)
            ok = True
            if ts_ == 0:
                W(B_FLG, 0); W(B_FLG + 4, 0)
                rid = os_.cre_flg()
                if rid > 0:
                    W(B_FLG + 4, rid)
                if rid <= 0:
                    ok = False
                else:
                    ts_ = 1; W(B_TSTATE, 1)
            if ok and ts_ == 1:
                fr = os_.free_tids()
                W(B_TFREE, fr)
                ok = fr >= 1 + TSK_RESERVE
            if ok and ts_ == 1:
                W(B_LVS, lvs)
                W(B_TOBJ, res_sym("fd3_vtab")); W(B_TOBJ + 4, 0); W(B_TOBJ + 8, 0); W(B_TOBJ + 12, 0)
                tid = os_.cre_tsk(TASK_PRIO, TASK_STACK)
                W(B_TOBJ + 4, max(tid, 0)); W(B_TOBJ + 8, TASK_PRIO); W(B_TOBJ + 12, TASK_STACK)
                if tid <= 0:
                    ok = False
                else:
                    ts_ = 2; W(B_TSTATE, 2)
            if ok and ts_ == 2:
                if os_.sta_tsk() == 1:
                    W(B_TSTATE, 3)
        gen0 = R_(B_GEN)
        W(B_MSEQ, R_(B_MSEQ) | 1)
    f = {}
    r, q, eyes = ref_locate(m, ctx, f, os_, planes, inval_log)
    info.update(f=f, reason=r)
    subst = False
    if r == "A":
        R = ctx["rec"]
        rw = lambda o: m.r32(R + o)
        w1, w2 = rw(0x24), rw(0x34)
        a1x, a1y = rw(0x1c) + (w1 >> 1), rw(0x20) + (rw(0x28) >> 1)
        a2x, a2y = rw(0x2c) + (w2 >> 1), rw(0x30) + (rw(0x38) >> 1)
        a1x, a1y, a2x, a2y = (s32(v) for v in (a1x, a1y, a2x, a2y))
        dd = lambda x, y, ax, ay: abs(x - ax) + abs(y - ay)
        d01, d11 = dd(q[0], q[1], a1x, a1y), dd(q[2], q[3], a1x, a1y)
        d02, d12 = dd(q[0], q[1], a2x, a2y), dd(q[2], q[3], a2x, a2y)
        if w1 and w2: swap = d01 + d12 > d11 + d02
        elif w1: swap = d01 > d11
        elif w2: swap = d12 > d02
        else: swap = bool((R_(B_LMAP) >> 1) & 1) if R_(B_LMAP) & 1 else False
        s1 = (q[2], q[3]) if swap else (q[0], q[1])
        s2 = (q[0], q[1]) if swap else (q[2], q[3])
        k = max(1, (abs(q[2] - q[0]) + abs(q[3] - q[1])) >> 2)
        k = min(k, s1[0], s1[1], s2[0], s2[1])
        if k < 1:
            r = "B"
        else:
            for i in range(0, 0x3c, 4):
                W(B_REC + i, rw(i))
            for base, (sx, sy) in ((0x1c, s1), (0x2c, s2)):
                W(B_REC + base, sx - k); W(B_REC + base + 4, sy - k); W(B_REC + base + 8, 2 * k)
                W(B_REC + base + 12, 2 * k)
            W(B_SUBST, 1)
            subst = True
            info.update(swap=swap, q=q, k=k, eyes=eyes)
            if track:
                g = dict((kk, f[kk]) for kk in ("fdW", "fdH", "hd", "vd", "offX", "offY", "cW", "cH", "QW", "QH",
                                                 "W", "H"))
                g.update(aH=m.r16(ctx["pfds"] + 6), aV=m.r16(ctx["pfds"] + 8), wb=ctx["wb"], hb=ctx["hb"],
                         wq=ctx["wq"], hq=ctx["hq"], ox=ctx["ox"], oy=ctx["oy"],
                         crop=1 if (m.r8(lvs + 0x9d80) == 1 and ctx["crop_a"] == 0) else 0)
                for i, kk in enumerate(GEO_F):
                    W(B_MGEO + 4 * i, g[kk])
                W(B_MMAP, int(swap))
                if m.r32(f["slot"]) == f["buf"] and ctx["crop_p"] == lvs + 0x9d80:
                    st = host_track_init(planes[f["buf"]], f["img"] - f["buf"], f["stride"], f["W"], f["H"],
                                         [e[:4] for e in eyes])
                    for i in range(0, 248, 4):
                        W(B_MST + i, struct.unpack_from("<I", st, i)[0])
                    W(B_MPCNT, R_(B_PCNT)); W(B_MMS, f["t0"]); W(B_MGEN, gen0); W(B_MTID, rw(0x14))
                    if ref_frame_close(m, lvs, f, os_) is None and R_(B_GEN) == gen0:
                        W(B_MSEQ, (R_(B_MSEQ) | 1) + 1)
                        info["published"] = True
    info["reason"] = r
    info["ds"] = dict(_DS)
    if diag:
        ref_dg_update(m, b, r)
    # diag_update
    d1, d2, d3 = R_(B_D1), R_(B_D2), R_(B_D3)
    if R_(B_DCHK) != d1 ^ d2 ^ d3 ^ DIAG_MAGIC or (d1 & 0xFF) > 99 or ((d1 >> 8) & 0xFF) > 99:
        d1 = d2 = d3 = 0
    ok, nok, tmax = d1 & 0xFF, (d1 >> 8) & 0xFF, d1 >> 24
    if r == "A":
        ok = (ok + 1) % 100
    else:
        nok = (nok + 1) % 100
    if ts_ok:
        rc, te = os_.get_otm()
        if rc == 0:
            dt = min((te - ts) & M32, 255)
            tmax = max(tmax, dt)
            d3 = dt
    d1 = ok | nok << 8 | ord(r) << 16 | tmax << 24
    W(B_D1, d1); W(B_D2, d2); W(B_D3, d3); W(B_DCHK, d1 ^ d2 ^ d3 ^ DIAG_MAGIC)
    if FASTMODE and (R_(B_PCNT) & (CAL_EVERY - 1)) == 0:
        info["cal"] = ref_cal_run(m, b, os_)
    info["subst"] = subst
    return (b + B_REC if subst else ctx["rec"]), info


_SYM = {}


def res_sym(name):
    return _SYM[name]


# ---------------------------------------------------------------------------
# unicorn: ein Producer-Durchlauf HEYED-Einsprung -> CAVE4E -> pre/C, sel/eye2, post -> 0x02664088
# ---------------------------------------------------------------------------
def os_hooks(uc, os_, st, stack_lo, stack_hi, fb):
    """Firmware-Stubs: Wirkung wie die Firmware-Wrapper (siehe fw_facts), Pruefung der Argumente."""
    from unicorn.arm_const import UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2
    R = lambda i: uc.reg_read(UC_ARM_REG_R0 + i)

    def otm(uc_, a, s, u):
        st["otm"] += 1
        st.setdefault("otm_ins", []).append(st.get("ins", 0))
        rc, ms = os_.get_otm()
        p = R(0)
        if not (stack_lo <= p and p + 8 <= stack_hi):
            st["errors"].append(f"otm-Puffer ausserhalb Stack {p:#x}")
        if rc == 0:
            uc_.mem_write(p, struct.pack("<II", 0, ms & M32))
        uc_.reg_write(UC_ARM_REG_R0, rc & M32)

    def inval(uc_, a, s, u):
        x, n = R(0), R(1)
        st["inval"].append((x, n))
        ok = any(b0 <= x and x + n <= b0 + ln for b0, ln in fb())
        if n == 0 or x % 32 or not ok:
            st["errors"].append(f"Invalidate ausserhalb/len0 {x:#x}+{n:#x}")
            return
        for b0, ln in fb():
            if b0 <= x < b0 + ln:
                st["inv_lines"].update(range(x >> 5, (x + n + 31) >> 5))

    def malloc(uc_, a, s, u):
        if R(1) != BLK_SIZE or R(2) != 0:
            st["errors"].append(f"malloc({R(1):#x}, {R(2)})")
        uc_.reg_write(UC_ARM_REG_R0, os_.malloc(R(1)) & M32)

    def cre_flg(uc_, a, s, u):
        o = R(0)
        uc_.mem_write(o + 4, struct.pack("<I", 0))
        rid = os_.cre_flg()
        if rid > 0:
            uc_.mem_write(o + 4, struct.pack("<I", rid))
        if R(1) != 0:
            st["errors"].append("cre_flg iptn != 0")
        uc_.reg_write(UC_ARM_REG_R0, rid & M32)

    def ref_tsk(uc_, a, s, u):
        tid, pk = R(0), R(1)
        if tid == 1:
            os_.log.append(("zaehle",))
        st["ref_tsk"] = st.get("ref_tsk", 0) + 1
        if not (1 <= tid <= MAXTSK) or not (stack_lo <= pk and pk + 0x60 <= stack_hi):
            st["errors"].append(f"ref_tsk({tid}, {pk:#x})")
        if os_.ref_tsk(tid) == 0:
            uc_.mem_write(pk, bytes(0x48))
        uc_.reg_write(UC_ARM_REG_R0, os_.ref_tsk(tid) & M32)

    def cre_tsk(uc_, a, s, u):
        o, pr, sz = R(0), R(1), R(2)
        tid = os_.cre_tsk(pr, sz)
        if tid > 0:
            os_.used.add(tid)
        uc_.mem_write(o + 4, struct.pack("<III", max(tid, 0), pr, sz))
        if uc_.mem_read(o, 4) != struct.pack("<I", res_sym("fd3_vtab")):
            st["errors"].append("Task-Objekt ohne vtab")
        uc_.reg_write(UC_ARM_REG_R0, tid & M32)

    def sta_tsk(uc_, a, s, u):
        uc_.reg_write(UC_ARM_REG_R0, os_.sta_tsk())

    def bad(name):
        def h(uc_, a, s, u):
            st["errors"].append(f"unerwarteter Aufruf {name}")
        return h
    from unicorn import UC_HOOK_CODE
    hs = []
    for addr, fn in ((FW_OTM, otm), (FW_INVAL, inval), (FW_MALLOC, malloc), (FW_CRE_FLG, cre_flg),
                     (FW_CRE_TSK, cre_tsk), (FW_STA_TSK, sta_tsk), (FW_REF_TSK, ref_tsk)):
        hs.append(uc.hook_add(UC_HOOK_CODE, fn, begin=addr, end=addr))
    return hs


def run_producer(emu, sc, os_, inject=None):
    """sc: dict(mem, planes {buf: ndarray}, g, midx). inject: (k, fn(uc)) vor dem k-ten Lesen von lvs+0x9b10.
    Rueckgabe Statistik + Endzustand; Speicher wird nach sc['mem'] zurueckgeschrieben."""
    from unicorn import UC_HOOK_MEM_READ, UC_HOOK_MEM_WRITE, UC_HOOK_BLOCK, UC_HOOK_MEM_UNMAPPED, UcError
    from unicorn.arm_const import UC_ARM_REG_R0, UC_ARM_REG_SP, UC_ARM_REG_LR, UC_ARM_REG_PC
    uc, m, L = emu.uc, sc["mem"], L_LVS
    uc.ctl_remove_cache(ROM_BASE, ROM_BASE + 0x1000000)
    emu.load_mem(m)
    planes = sc["planes"]
    for b0, pl in planes.items():
        uc.mem_write(b0, pl.tobytes())
    st = dict(ins=0, sp_min=STK_SP, reads_img=0, reads_uninv=0, inval=[], inv_lines=set(), otm=0, errors=[],
              idx_reads=0)
    fb = lambda: [(b0, pl.size) for b0, pl in planes.items()]
    hs = os_hooks(uc, os_, st, STK_LO, STK_SP, fb)
    blk0 = m.r32(L + OFF_PTR)
    p = m.r32(L + 0x94e0)
    stride = m.r16(p + 0xa) if m.find(p, 0x10)[0] is not None else 0

    def allowed_read(a, n):
        blk = struct.unpack("<I", bytes(uc.mem_read(L + OFF_PTR, 4)))[0]
        if blk <= a and a + n <= blk + BLK_SIZE and ptr_ok(blk, BLK_SIZE):
            return True
        return any(b <= a and a + n <= b + len(d) for b, d in m.reg.items())

    def h_read(uc_, acc, a, n, v, u):
        for b0, pl in planes.items():
            if b0 <= a < b0 + pl.size:
                st["reads_img"] += 1
                if a + n > b0 + pl.size:
                    st["errors"].append(f"Bildlesen ueber Puffer {a:#x}")
                if (a >> 5) not in st["inv_lines"]:
                    st["reads_uninv"] += 1
                return
        if a == L + 0x9b10:
            st["idx_reads"] += 1
            if inject and st["idx_reads"] == inject[0]:
                inject[1](uc_)
        if (0x40000000 <= a < 0x40600000 or any(b0 <= a < b0 + ln for b0, ln in emu.maps)) and not allowed_read(a, n):
            st["errors"].append(f"Lesen ausserhalb erlaubter Bereiche {a:#x}")

    def h_write(uc_, acc, a, n, v, u):
        if STK_LO <= a < STK_SP:
            st["sp_min"] = min(st["sp_min"], a)
            return
        blk = struct.unpack("<I", bytes(uc.mem_read(L + OFF_PTR, 4)))[0]
        ok = (L + s13.STATE_OFF <= a and a + n <= L + s13.STATE_OFF + 24) or a in (L + 0x835A, L + 0x835C) and n == 2 \
            or (L + e2.EYE2S_OFF <= a and a + n <= L + e2.EYE2S_OFF + 16) \
            or (L + e2.EYE2D_OFF <= a and a + n <= L + e2.EYE2D_OFF + 12) \
            or (L + OFF_PTR <= a and a + n <= L + OFF_PTR + 8) or (a == L + OFF_TMARK and n == 4) \
            or (ptr_ok(blk, BLK_SIZE) and blk <= a and a + n <= blk + BLK_SIZE) \
            or (HEAP <= a < HEAP + 0x10000 and a + n <= HEAP + 0x10000)   # frisch allozierter Block (vor Zeiger)
        if not ok:
            st["errors"].append(f"Schreiben ausserhalb {a:#x} n={n}")

    def h_block(uc_, addr, size, u):
        st["ins"] += size // 4

    def h_unm(uc_, acc, a, n, v, u):
        st["errors"].append(f"ungemappter Zugriff {a:#x}")
        return False
    hs += [uc.hook_add(UC_HOOK_MEM_READ, h_read, begin=0x40000000, end=0x40600000)] + \
        [uc.hook_add(UC_HOOK_MEM_READ, h_read, begin=b0, end=b0 + ln - 1) for b0, ln in emu.maps] + \
        [uc.hook_add(UC_HOOK_MEM_WRITE, h_write), uc.hook_add(UC_HOOK_MEM_UNMAPPED, h_unm),
           uc.hook_add(UC_HOOK_BLOCK, h_block)]
    regs = sc["regs"]
    for i, v in enumerate(regs):
        if i < 13:
            uc.reg_write(UC_ARM_REG_R0 + i, v & M32)
    uc.reg_write(UC_ARM_REG_SP, STK_SP)
    uc.reg_write(UC_ARM_REG_LR, 0xDEADBEE0)
    try:
        uc.emu_start(s12.HOOK_EYE, EYE_RET, count=20_000_000)
    except UcError as ex:
        st["errors"].append(f"unicorn: {ex} pc={uc.reg_read(UC_ARM_REG_PC):#x}")
    finally:
        for h in hs:
            uc.hook_del(h)
    st["pc"] = uc.reg_read(UC_ARM_REG_PC)
    st["regs"] = [uc.reg_read(UC_ARM_REG_R0 + i) for i in range(13)] + [uc.reg_read(UC_ARM_REG_SP)]
    emu.save_mem(m)
    return st


# ---------------------------------------------------------------------------
# Szene mit echten Gesichtern (BioID, Testhaelfte) im LV-Hauptframe
# ---------------------------------------------------------------------------
_FACES = {}


def bioid_face(i):
    if i not in _FACES:
        import bioid
        _FACES[i] = (bioid.load_img(i), bioid.load_eyes(i))
    return _FACES[i]


class FScene(e2.Scene):
    """e2.Scene (Speicherbild wie zur Laufzeit) mit BioID-Gesicht statt synthetischer Augen. AHFD-Gesichtsbox nach
    der kalibrierten Konvention (Augenmitte 0,48 w / 0,25 h, IOD = 0,5 w) mit Box-Rauschen; AHFD-Augenboxen um die
    wahren Augen (Versatz off_e) oder w = 0."""
    def __init__(self, rnd, nr, geom=None, iod_fd=None, face=None, jit=0.06):
        super().__init__(1, rnd, nr, geom=geom, E_fd=6.0)
        fg = self.fg
        self.face_idx = face if face is not None else rnd.randrange(760, 1521)
        self.iod_fd = iod_fd or rnd.uniform(8, 26)
        w = 2 * self.iod_fd
        self.mid = [rnd.uniform(w * 0.7, fg["fdW"] - w * 0.7), rnd.uniform(w * 0.7, fg["fdH"] - w * 0.7)]
        self.bjit = jit
        self.eye_drop = [False, False]
        self.set_box()

    def lv_per_fd(self):
        fg = self.fg
        return fg["hd"] * (fg["cW"] - 1) / (fg["fdW"] - 1), fg["vd"] * (fg["cH"] - 1) / (fg["fdH"] - 1)

    def set_box(self):
        w = 2 * self.iod_fd * self.rnd.uniform(1 - self.bjit, 1 + self.bjit)
        jx, jy = (self.rnd.uniform(-self.bjit, self.bjit) * w for _ in range(2))
        self.face = [self.mid[0] + 0.02 * w + jx, self.mid[1] + 0.25 * w + jy, w]
        self.E_fd = 0.25 * w

    def eyes_fd(self):
        img, (a, b) = bioid_face(self.face_idx)
        sx, sy = self.lv_per_fd()
        iod_p = math.hypot(b[0] - a[0], b[1] - a[1])
        s = self.iod_fd * sx / iod_p                       # Photo-px -> LV-px
        dx, dy = (b[0] - a[0]) / 2 * s, (b[1] - a[1]) / 2 * s
        return [(self.mid[0] - dx / sx, self.mid[1] - dy / sy), (self.mid[0] + dx / sx, self.mid[1] + dy / sy)]

    def step_motion(self, amt=0.3):
        fg, w = self.fg, 2 * self.iod_fd
        self.mid = [min(max(self.mid[0] + self.rnd.uniform(-amt, amt), w * 0.7), fg["fdW"] - w * 0.7),
                    min(max(self.mid[1] + self.rnd.uniform(-amt, amt), w * 0.7), fg["fdH"] - w * 0.7)]
        self.set_box()

    def render(self):
        """Hauptframe-Ebene (voff+H) x stride: Grau + skaliertes Foto, Augenmitte an der Sollstelle."""
        import numpy as np
        from PIL import Image
        fg = self.fg
        img, (a, b) = bioid_face(self.face_idx)
        sx, sy = self.lv_per_fd()
        iod_p = math.hypot(b[0] - a[0], b[1] - a[1])
        s = self.iod_fd * sx / iod_p
        h, w = img.shape
        W2, H2 = max(1, int(round(w * s))), max(1, int(round(h * s * sy / sx)))
        im = np.array(Image.fromarray(img).resize((W2, H2), Image.BILINEAR))
        X = e2.fd2lv(self.mid[0], fg["fdW"], fg["hd"], fg["offX"], fg["cW"])
        Y = e2.fd2lv(self.mid[1], fg["fdH"], fg["vd"], fg["offY"], fg["cH"])
        pmx, pmy = (a[0] + b[0]) / 2 * W2 / w, (a[1] + b[1]) / 2 * H2 / h
        x0, y0 = int(round(X - pmx)), int(round(Y - pmy))
        plane = np.full((self.voff + fg["H"], self.stride), 0x80, np.uint8)
        noise = self.nr.integers(-3, 4, size=(fg["H"], fg["W"]))
        plane[self.voff:, :fg["W"]] = np.clip(0x80 + noise, 0, 255)
        ya, yb, xa, xb = max(0, y0), min(fg["H"], y0 + H2), max(0, x0), min(fg["W"], x0 + W2)
        if ya < yb and xa < xb and not getattr(self, "blank_face", False):
            plane[self.voff + ya:self.voff + yb, xa:xb] = im[ya - y0:yb - y0, xa - x0:xb - x0]
        self.truth = [(e2.fd2lv(u, fg["fdW"], fg["hd"], fg["offX"], fg["cW"]),
                       e2.fd2lv(v, fg["fdH"], fg["vd"], fg["offY"], fg["cH"])) for u, v in self.eyes_fd()]
        return plane

    def build(self, state, s_words, d_words, off_e=0.25, blank=False, lvcnt=0):
        b = super().build(state, s_words, d_words, off_e=off_e, draw=False)
        mm = b["mem"]
        mm.add(LVCNT & ~0xFF, 0x100)
        mm.wr(LVCNT, 4, lvcnt)
        mm.add(HEAP, 0x10000)
        mm.wr(L_LVS + 0x8350, 1, 1)                     # Eintrag 0 gueltig (FUN_026639a0, Hauptgesicht)
        if any(self.eye_drop):
            e = A_RAW + self.midx * 0x60
            for j, off in ((0, 0x20), (1, 0x10)):
                if self.eye_drop[j]:
                    for k in range(4):
                        mm.wr(e + off + 4 * k, 4, 0)
            e2.fix_records(self, b)
        plane = self.render()
        if blank:
            plane[:] = 0x80
        # alle Ring-Slots auf gueltige Puffer (gleicher Inhalt), dazu ein Ersatzpuffer fuer Zeigerwechsel
        idx = mm.r32(L_LVS + 0x9b10) & 3
        b["planes"] = {}
        for k in range(4):
            a = A_FB + 0x400000 * ((k - idx) & 3)
            mm.wr(L_LVS + 0x9b00 + 4 * k, 4, a)
            b["planes"][a] = plane
        b["planes"][ALT_FB] = plane
        return b


def copy_mem(m):
    c = Mem()
    for base, d in m.reg.items():
        c.reg[base] = bytearray(d)
    return c


class CountMem(Mem):
    """Referenz-Speicher, der das k-te Lesen von lvs+0x9b10 abfaengt (gleiche Injektion wie im Emulator)."""
    def __init__(self, m, inject=None):
        super().__init__()
        self.reg = m.reg
        self.inject, self.n = inject, 0

    def rd(self, a, n):
        if a == L_LVS + 0x9b10 and self.inject:
            self.n += 1
            if self.n == self.inject[0]:
                self.inject[1](self)
        return super().rd(a, n)


def run_case(emu, scn, b, state, rnd, otm_seq, track, inject=None, os_kw=None, ref_only=False):
    """Emulator gegen Referenz, bitgenau (Speicher aller Regionen, CAVE4C-Zustand, Ausgabe, Register)."""
    m = b["mem"]
    e2.caller_frame(m, scn.g)
    m_ref = copy_mem(m)
    os_kw = os_kw or {}
    regs = e2.init_regs(dict(g=scn.g, midx=scn.midx), rnd)
    os_e, os_r = OS(otm_seq, **os_kw), OS(otm_seq, **os_kw)
    os_e.target = ("uc", emu.uc)
    st = run_producer(emu, dict(mem=m, planes=b["planes"], regs=regs), os_e,
                      (inject[0], lambda uc: inject[1](("uc", uc))) if inject else None)
    # Referenz
    L = L_LVS
    rm = CountMem(m_ref, (inject[0], lambda mm: inject[1](("mem", mm))) if inject else None)
    os_r.target = ("mem", rm)
    ctx = dict(lvs=L, wb=scn.g["Wb"], hb=scn.g["Hb"], wq=scn.g["Wq"], hq=scn.g["Hq"], pfds=L + 0x8F70,
               rec=L + 0x9DD4 + scn.midx * 0x3C, midx=scn.midx, ox=scn.g["ox"], oy=scn.g["oy"], crop_a=0,
               crop_p=L + 0x9D80)
    inv = []
    rec_ptr, info = ref_pre(rm, ctx, os_r, b["planes"], track, inv, diag=getattr(emu, "diag", False))
    planes = b["planes"]

    def img_of(a, n):
        for b0, pl in planes.items():
            if b0 <= a and a + n <= b0 + pl.size:
                return pl.tobytes()[a - b0:a - b0 + n]
        raise AssertionError(f"Bild {a:#x}")
    e2info = {}
    if FASTMODE:                                    # 1.60: fd3_sel ruft eye2 nie, beruehrt EYE2S nicht
        rec_used = dict(b["rec"], e=[[rm.r32(rec_ptr + base + 4 * k) for k in range(4)] for base in (0x1C, 0x2C)]) \
            if info.get("subst") else b["rec"]

        def meas(ex, ey, sel, ctrl):
            return ex, ey
    elif info.get("subst"):
        rec_used = dict(b["rec"], e=[[rm.r32(rec_ptr + base + 4 * k) for k in range(4)] for base in (0x1C, 0x2C)])

        def meas(ex, ey, sel, ctrl):
            for k in range(4):
                rm.wr(L + e2.EYE2S_OFF + 4 * k, 4, 0)
            return ex, ey
    else:
        rec_used = b["rec"]

        def meas(ex, ey, sel, ctrl):
            c2 = dict(ctx, ctrl=ctrl, ex=ex, ey=ey,
                      after=lambda mm, i0: (mm.r32(L + 0x9b10), mm.r32(L + 0x9b00 + 4 * i0)))
            nx, ny, r, i2 = e2.ref_glue(rm, c2, 1, os_r.get_otm, img_of)
            e2info.update(i2, reason=r)
            return nx, ny
    exp_state, exp_ab = e2.ref_step_d(state, rec_used, b["rect"], scn.g, meas)
    for k, v in enumerate(exp_state):
        rm.wr(L + s13.STATE_OFF + 4 * k, 4, v)
    rm.wr(L + 0x835A, 2, exp_ab[0]); rm.wr(L + 0x835C, 2, exp_ab[1])
    if info.get("blk"):
        rm.wr(info["blk"] + B_FBUSY, 4, 0)
    errs = list(st["errors"])
    if st["pc"] != EYE_RET:
        errs.append(f"pc {st['pc']:#x}")
    for i in (4, 5, 6, 7, 8, 9, 10, 11):
        if st["regs"][i] != regs[i] & M32:
            errs.append(f"r{i} nicht erhalten")
    if st["regs"][13] != STK_SP:
        errs.append("sp nicht erhalten")
    for base, d in m.reg.items():
        if base == STK_LO:
            continue
        r = m_ref.reg[base]
        if d != r:
            diff = [i for i in range(len(d)) if d[i] != r[i]]
            errs.append(f"Speicher {base:#x}+{diff[0]:#x}.. emu {bytes(d[diff[0]:diff[0] + 8]).hex()} "
                        f"ref {bytes(r[diff[0]:diff[0] + 8]).hex()} ({len(diff)} B)")
    left_e, left_r = sum(1 for _ in os_e.otm), sum(1 for _ in os_r.otm)
    if left_e != left_r or os_e.log != os_r.log:
        errs.append(f"OS-Aufrufe emu {os_e.log} otm-Rest {left_e} / ref {os_r.log} {left_r}")
    if exp_ab != (0, 0):
        pt = s12.eye_unpack(*exp_ab)
        R = b["rect"]
        if not (pt and R[0] <= pt[0] <= R[0] + R[2] and R[1] <= pt[1] <= R[1] + R[3]):
            errs.append("Leserbedingung verletzt")
    assert not errs, f"Abweichung: {errs[:6]}"
    st["oslog"] = os_e.log
    return st, dict(state=exp_state, ab=exp_ab, info=info, e2=e2info, inv=inv)


def otm_seq_default(rnd, t0, n=16, step=(0, 2)):
    seq, t = [], t0
    for _ in range(n):
        t += rnd.randrange(*step)
        seq.append((0, t))
    return seq


def idx_inject(k, val):
    """Injektion vor dem k-ten Lesen von lvs+0x9b10: Index auf val (z. B. > 3) setzen."""
    L = L_LVS

    def f(t):
        kind, o = t
        if kind == "uc":
            o.mem_write(L + 0x9b10, struct.pack("<I", val))
        else:
            o.wr(L + 0x9b10, 4, val)
    return (k, f)


def ring_inject(k, adv=None, ptr=None):
    """Injektion vor dem k-ten Lesen von lvs+0x9b10: Ring um adv weiter oder Pufferzeiger des aktuellen Slots neu."""
    L = L_LVS

    def f(t):
        kind, o = t
        rd = (lambda a: struct.unpack("<I", bytes(o.mem_read(a, 4)))[0]) if kind == "uc" else o.r32
        wr = (lambda a, v: o.mem_write(a, struct.pack("<I", v & M32))) if kind == "uc" else (lambda a, v: o.wr(a, 4, v))
        i = rd(L + 0x9b10) if kind == "uc" else int.from_bytes(o.reg[L][0x9b10:0x9b14], "little")
        if adv is not None:
            wr(L + 0x9b10, (i + adv) & 3)
        if ptr is not None:
            wr(L + 0x9b00 + 4 * (i & 3), ptr)
    return (k, f)


def selftest_chain(emu, track, n_seq, n_frames, seed):
    """(b) Gesamtlauf Hook -> CAVE4E -> C -> eye2/Stufe 13 gegen die Referenz, Zustand ueber Frames, echte
    Gesichter (BioID-Testhaelfte), Stoerungen im laufenden Betrieb."""
    import numpy as np
    from collections import Counter
    rnd = random.Random(seed)
    nr = np.random.default_rng(seed)
    reasons, faults = Counter(), Counter()
    err_fd3, err_ahfd, ins, stk, uninv, tot_img, emitted, nsub, nw0, nw0_sub = [], [], [], 0, 0, 0, 0, 0, 0, 0
    for sq in range(n_seq):
        scn = FScene(rnd, nr, geom=rnd.choice(e2.GEOMS[:9]))
        state = [0] * 6 if sq % 2 else [rnd.getrandbits(32) for _ in range(6)]
        S, D = e2.fresh_words(rnd)
        lvc, t = rnd.getrandbits(32), rnd.randrange(1 << 20)
        mem_keep = None
        for fr in range(n_frames):
            scn.eye_drop = [rnd.random() < 0.15, rnd.random() < 0.15]
            b = scn.build(state, S, D, off_e=rnd.choice([0.1, 0.2, 0.3]), blank=rnd.random() < 0.05, lvcnt=lvc)
            if mem_keep is not None:                    # Block + lvs-Zeiger vom Vorframe uebernehmen
                b["mem"].reg[HEAP][:] = mem_keep[HEAP]
                b["mem"].wr(L_LVS + OFF_PTR, 4, mem_keep["p"]); b["mem"].wr(L_LVS + OFF_PCHK, 4, mem_keep["c"])
            seq, inj = otm_seq_default(rnd, t), None
            if rnd.random() < 0.3:
                mm, L = b["mem"], L_LVS
                fk = rnd.choice(["ring1", "ring2", "ring3", "ptr", "otm", "94ee", "pw", "tid", "cnt", "slow"])
                faults[fk] += 1
                if fk.startswith("ring"):
                    inj = ring_inject(rnd.choice([2, 2, 3]), adv=int(fk[-1]))
                elif fk == "ptr":
                    inj = ring_inject(2, ptr=ALT_FB)
                elif fk == "otm":
                    seq[rnd.randrange(5)] = (-1, 0)
                elif fk == "slow":
                    seq = [(0, t)] * 2 + [(0, t + 60)] * 14
                elif fk == "94ee":
                    mm.wr(L + 0x94ee, 2, 2)
                elif fk == "pw":
                    mm.wr(A_P + 6, 2, mm.r16(A_P + 6) ^ 1)
                elif fk == "tid":
                    mm.wr(A_RAW + scn.midx * 0x60 + 0x4c, 4, scn.fid ^ 0x100)
                elif fk == "cnt":
                    mm.wr(A_FDLS + 0x28, 4, scn.midx)
            st, ref = run_case(emu, scn, b, state, rnd, seq, track, inject=inj)
            i = ref["info"]
            reasons[i.get("reason", "-")] += 1
            ins.append(st["ins"])
            stk = max(stk, STK_SP - st["sp_min"])
            uninv += st["reads_uninv"]; tot_img += st["reads_img"]
            if all(scn.eye_drop):
                nw0 += 1
                nw0_sub += bool(i.get("subst"))
            if i.get("subst"):
                nsub += 1
                iod = math.hypot(scn.truth[1][0] - scn.truth[0][0], scn.truth[1][1] - scn.truth[0][1])
                ev = i["eyes"]
                e = max(math.hypot(ev[k][0] / 16 - scn.truth[k][0], ev[k][1] / 16 - scn.truth[k][1]) for k in range(2))
                err_fd3.append(e / iod)
                # AHFD-Augenmitten (Box-Mitte) zum Vergleich, sofern vorhanden
                if not any(scn.eye_drop):
                    lids = [(bx + bw / 2, by + bh / 2) for bx, by, bw, bh in ((v / 256 for v in bb) for bb in b["boxes"])]
                    fg = scn.fg
                    lv = [(e2.fd2lv(u, fg["fdW"], fg["hd"], fg["offX"], fg["cW"]),
                           e2.fd2lv(v, fg["fdH"], fg["vd"], fg["offY"], fg["cH"])) for u, v in lids]
                    err_ahfd.append(max(math.hypot(lv[k][0] - scn.truth[k][0], lv[k][1] - scn.truth[k][1])
                                        for k in range(2)) / iod)
            emitted += ref["ab"] != (0, 0)
            state, S, D = ref["state"], [b["mem"].r32(L_LVS + e2.EYE2S_OFF + 4 * k) for k in range(4)], \
                [b["mem"].r32(L_LVS + e2.EYE2D_OFF + 4 * k) for k in range(3)]
            mem_keep = dict(p=b["mem"].r32(L_LVS + OFF_PTR), c=b["mem"].r32(L_LVS + OFF_PCHK))
            mem_keep[HEAP] = bytes(b["mem"].reg[HEAP])
            lvc = (lvc + rnd.randrange(1, 5)) & M32
            t += rnd.randrange(30, 120)
            scn.step_motion()
    med = lambda v: float(np.median(v)) if v else float("nan")
    return dict(frames=n_seq * n_frames, reasons=dict(reasons), faults=dict(faults), subst=nsub,
                err_fd3=med(err_fd3), p90_fd3=float(np.quantile(err_fd3, 0.9)) if err_fd3 else float("nan"),
                lt10=float(np.mean(np.array(err_fd3) < 0.1)) if err_fd3 else float("nan"),
                err_ahfd=med(err_ahfd), ins_max=max(ins), ins_med=int(np.median(ins)), stk=stk,
                uninv=uninv / max(tot_img, 1), emitted=emitted, w0=(nw0, nw0_sub))


def base_ref(m0, scn, b, state, otm_const):
    """Basis (Stufe 48 = eye2 + Stufe 13) auf einer Kopie des Ausgangsspeichers."""
    m = copy_mem(m0)
    L = L_LVS
    planes = b["planes"]

    def img_of(a, n):
        for b0, pl in planes.items():
            if b0 <= a and a + n <= b0 + pl.size:
                return pl.tobytes()[a - b0:a - b0 + n]
        raise AssertionError
    ctx = dict(lvs=L, wb=scn.g["Wb"], hb=scn.g["Hb"], wq=scn.g["Wq"], hq=scn.g["Hq"], pfds=L + 0x8F70,
               rec=L + 0x9DD4 + scn.midx * 0x3C, midx=scn.midx)

    def meas(ex, ey, sel, ctrl):
        if FASTMODE:                                # 1.60: Basis = Stufe 13 ohne eye2
            return ex, ey
        c2 = dict(ctx, ctrl=ctrl, ex=ex, ey=ey, after=lambda mm, i0: (mm.r32(L + 0x9b10), mm.r32(L + 0x9b00 + 4 * i0)))
        return e2.ref_glue(m, c2, 1, lambda: otm_const, img_of)[:2]
    st, ab = e2.ref_step_d(state, b["rec"], b["rect"], scn.g, meas)
    return st, ab, [m.r32(L + e2.EYE2S_OFF + 4 * k) for k in range(4)], [m.r32(L + e2.EYE2D_OFF + 4 * k) for k in range(3)]


def selftest_faults(emu, track, seed):
    """(c) Fehlerinjektion, je Fall frisch: erwarteter Grund, == Referenz; ohne Ersetzung == Basis (Stufe 48)."""
    import numpy as np
    rnd = random.Random(seed)
    nr = np.random.default_rng(seed)
    L = L_LVS
    cases = []

    def F(name, reason, mut=None, inject=None, otm=None, os_kw=None, scene=None, base=True, check=None):
        cases.append((name, reason, mut, inject, otm, os_kw, scene, base, check))
    W32 = lambda a, v: (lambda b, s: b["mem"].wr(a, 4, v))
    W16 = lambda a, v: (lambda b, s: b["mem"].wr(a, 2, v))
    W8 = lambda a, v: (lambda b, s: b["mem"].wr(a, 1, v))
    F("fds=0", "Q", W32(L + 0x9740, 0))
    F("fds unaligned", "Q", W32(L + 0x9740, A_FDS + 2))
    DH = e2.DRAM_HI                                 # 0x80000000 (FD3C/FD3CT/FD3CD) bzw. 0xC0000000 (FD3CH)
    PL = 0x1790 * 0xFA0                             # Ebene lvs+0x9ba4 (Scene)
    F("fds >= DRAM_HI", "Q", W32(L + 0x9740, DH))
    F("fdW != fds+0xb8", "G", W16(A_FDS + 0xb8, 321))
    F("QW=0", "G", W16(A_FDS + 0x64, 0))
    F("hd=0", "G", W8(A_FDS + 0x38, 0))
    F("offX+cW > W/hd", "G", W32(A_FDS + 0x3c, 4000))
    F("cW=1", "G", W32(A_FDS + 0x44, 1))
    F("fdls=0", "Q", W32(A_FDS + 0x20, 0))
    F("cnt=0", "K", W32(A_FDLS + 0x28, 0))
    F("cnt>16", "K", W32(A_FDLS + 0x28, 17))
    F("raw=0", "Q", W32(A_FDS + 0x4c, 0))
    F("Track-ID", "K", lambda b, s: b["mem"].wr(A_RAW + s.midx * 0x60 + 0x4c, 4, s.fid ^ 1))
    F("Q-Gesicht != Roh", "K", lambda b, s: b["mem"].wr(L + 0x9DD4 + s.midx * 0x3C, 4,
                                                          b["mem"].r32(L + 0x9DD4 + s.midx * 0x3C) + 1))
    F("Roh w8=0 (Q != Roh)", "K", lambda b, s: b["mem"].wr(A_RAW + s.midx * 0x60 + 8, 4, 0))
    F("Roh w8=0 und Q w=0 (Bereich)", "K", lambda b, s: (b["mem"].wr(A_RAW + s.midx * 0x60 + 8, 4, 0),
                                                       b["mem"].wr(L + 0x9DD4 + s.midx * 0x3C + 8, 4, 0)))
    F("P=0", "Q", W32(L + 0x94e0, 0))
    F("P+6 != W", "G", W16(A_P + 6, 1999))
    F("Pillarbox", "G", W8(A_P + 0x108, 1))
    F("Format != 2", "G", W8(A_P + 0xe, 1))
    F("Stride < W", "G", W16(A_P + 0xa, 100))
    F("Stride 65535", "G", W16(A_P + 0xa, 0xFFFF))
    F("voff-Muell 0x19", "G", lambda b, s: (b["mem"].wr(L + 0x9d7c, 1, 0x19), b["mem"].wr(L + 0xd262, 2, 0xFFFF)))
    F("Ebene 0", "G", W32(L + 0x9ba4, 0))
    F("Ebene zu klein", "G", W32(L + 0x9ba4, 4096))
    F("Ring steht 0x94ee=2", "R", W16(L + 0x94ee, 2))
    F("Index 4", "R", W32(L + 0x9b10, 4))
    F("Puffer 0", "Q", lambda b, s: b["mem"].wr(L + 0x9b00 + 4 * b["mem"].r32(L + 0x9b10), 4, 0))
    F("Puffer unaligned", "Q", lambda b, s: b["mem"].wr(L + 0x9b00 + 4 * b["mem"].r32(L + 0x9b10), 4, A_FB + 1))
    F("Puffer DRAM_HI+0x1C000000 (oberhalb ptr_ok-Fenster)", "Q",
      lambda b, s: b["mem"].wr(L + 0x9b00 + 4 * b["mem"].r32(L + 0x9b10), 4, (DH + 0x1C000000) & M32))
    F("Puffer DRAM_HI-0x1000000 (Ebene ragt ueber DRAM_HI)", "Q",
      lambda b, s: b["mem"].wr(L + 0x9b00 + 4 * b["mem"].r32(L + 0x9b10), 4, DH - 0x1000000))
    F("otm-Fehler t0", "T", otm=[(0, 100), (-1, 0)] + [(0, 100)] * 14)
    F("otm-Fehler t1", "T", otm=[(0, 100), (0, 100), (-1, 0)] + [(0, 100)] * 13)
    F("Rechnung+Verdraengung 45 ms", "T", otm=[(0, 100), (0, 100)] + [(0, 145)] * 14, base=False)
    F("Ring +1 waehrend der Rechnung", None, inject=ring_inject(2, adv=1))
    F("Ring +2 waehrend der Rechnung", "R", inject=ring_inject(2, adv=2))
    F("Ring +3 waehrend der Rechnung", "R", inject=ring_inject(2, adv=3))
    F("Pufferzeiger waehrend der Rechnung", "R", inject=ring_inject(2, ptr=ALT_FB))
    F("Index 7 waehrend der Rechnung", "R", inject=idx_inject(2, 7))
    F("Gesicht zu klein", "S", scene=dict(iod_fd=2.5))
    F("Gesicht zu gross", "L", mut="large")
    F("Gesicht ausserhalb", "B", mut="outside")
    F("Gesicht am Rand", None, mut="edge")
    F("leeres Bild (C oder F, je nach Modell)", None, mut="blank", check="blank")
    F("Gesichtsrechteck W=0", None, lambda b, s: (b["mem"].wr(L + 0x8356, 2, 0),
                                                  b.__setitem__("rect", (b["rect"][0], b["rect"][1], 0, b["rect"][3]))))
    F("AHFD ohne Augen (w=0), Gesicht da", "A", mut="w0both", base=False, check="w0", scene=dict(iod_fd=20, jit=0.0))
    F("AHFD nur ein Auge", None, mut="w0one")
    F("Muell lvs-Zeiger/Pruefwort", None, lambda b, s: (b["mem"].wr(L + OFF_PTR, 4, rnd.getrandbits(32)),
                                                       b["mem"].wr(L + OFF_PCHK, 4, rnd.getrandbits(32))), check="malloc")
    F("gueltiger Zeiger, Block-Muell", None, mut="blkjunk", check="malloc")
    F("Diagnose-Muell", None, mut="diagjunk")
    F("malloc scheitert", None, os_kw=dict(malloc_ok=False), check="noblk")
    # 1.58: Zeiger < DRAM_HI, Spanne ragt 4 B darueber -> weiterhin 'Q' (Stelle + Zeiger je Fall; am Ende: Zufallsfolge der
    # aelteren Faelle unveraendert)
    F("fds-Spanne ueber DRAM_HI", "Q", W32(L + 0x9740, DH - 0x100 + 4))
    F("fdls-Spanne ueber DRAM_HI", "Q", W32(A_FDS + 0x20, DH - 0x30 + 4))
    F("raw-Spanne ueber DRAM_HI", "Q", W32(A_FDS + 0x4c, DH - 0x600 + 4))
    F("P-Spanne ueber DRAM_HI", "Q", W32(L + 0x94e0, DH - 0x110 + 4))
    F("P = 0xFFFFFFF0", "Q", W32(L + 0x94e0, 0xFFFFFFF0))
    F("Puffer+Ebene ueber DRAM_HI", "Q", lambda b, s: b["mem"].wr(L + 0x9b00 + 4 * b["mem"].r32(L + 0x9b10), 4, DH - PL + 4))
    F("malloc liefert Block ueber DRAM_HI", None, os_kw=dict(heap=DH - BLK_SIZE + 4), check="noblk")
    F("malloc liefert DRAM_HI", None, os_kw=dict(heap=DH), check="noblk")
    if FASTMODE:                                    # 1.60: Stoerungen NACH der Kopie (otm-Aufruf 3 = Ende Kopierphase)
        def img_trash(t):
            kind, o = t
            if kind == "uc":
                i = struct.unpack("<I", bytes(o.mem_read(L + 0x9b10, 4)))[0] & 3
                a = struct.unpack("<I", bytes(o.mem_read(L + 0x9b00 + 4 * i, 4)))[0]
                o.mem_write(a, bytes(0x300000))
        F("Bild nach der Kopie ueberschrieben", None, os_kw=dict(on_otm=(3, img_trash)), check="ok_reason")
        F("Ring +2 nach der Kopie (Rechenphase)", None, os_kw=dict(on_otm=ring_inject(3, adv=2)), check="ok_reason")
        F("Pufferzeiger neu nach der Kopie", None, os_kw=dict(on_otm=ring_inject(3, ptr=ALT_FB)), check="ok_reason")
        F("Rechnung 500 ms nach der Kopie", None, otm=[(0, 100), (0, 100), (0, 110)] + [(0, 610)] * 13, base=False,
          check="slowcalc")
        F("Kopie 39 ms (knapp unter TMAX)", None, otm=[(0, 100), (0, 100), (0, 139)] + [(0, 140)] * 13, base=False,
          check="ok_reason")
    if track:
        F("cre_flg scheitert", None, os_kw=dict(fail={"cre_flg"}), check="tstate0")
        F("cre_tsk scheitert", None, os_kw=dict(fail={"cre_tsk"}), check="tstate1")
        F("sta_tsk scheitert", None, os_kw=dict(fail={"sta_tsk"}), check="tstate2")
        F("Task-IDs erschoepft (120 belegt, Reserve 16)", None, os_kw=dict(used_tids=120), check="idfull")
        F("genau 17 frei -> anlegen", None, os_kw=dict(used_tids=113), check="tstate3")
        F("ref_tsk liefert nur E_ID (-> belegt)", None, os_kw=dict(ref_err=-(18 << 16)), check="idnone")
        F("ref_tsk: nur 2 belegt (unplausibel)", None, os_kw=dict(used_tids=2), check="idnone")
        F("Blockzeiger verloren, Marke gesetzt -> nie neuer Task", None,
          lambda b, s: b["mem"].wr(L + OFF_TMARK, 4, TASK_MARK), check="marker")
    # 1.56: erwartete Stelle (und Zeiger) je Fall (unabhaengig von der Referenz notiert)
    exp_site = {"fds=0": ("Q", 1, 0), "fds unaligned": ("Q", 1, A_FDS + 2), "fds >= DRAM_HI": ("Q", 1, DH),
                "fds-Spanne ueber DRAM_HI": ("Q", 1, DH - 0xFC), "fdls-Spanne ueber DRAM_HI": ("Q", 2, DH - 0x2C),
                "raw-Spanne ueber DRAM_HI": ("Q", 3, DH - 0x5FC), "P-Spanne ueber DRAM_HI": ("Q", 4, DH - 0x10C),
                "P = 0xFFFFFFF0": ("Q", 4, 0xFFFFFFF0), "Puffer+Ebene ueber DRAM_HI": ("Q", 5, DH - PL + 4),
                "fdW != fds+0xb8": ("G", 1), "QW=0": ("G", 2), "hd=0": ("G", 3), "cW=1": ("G", 4),
                "offX+cW > W/hd": ("G", 5), "fdls=0": ("Q", 2, 0), "cnt=0": ("K", 1), "cnt>16": ("K", 1),
                "raw=0": ("Q", 3, 0), "Track-ID": ("K", 2), "Q-Gesicht != Roh": ("K", 3), "Roh w8=0 (Q != Roh)": ("K", 3),
                "Roh w8=0 und Q w=0 (Bereich)": ("K", 4), "P=0": ("Q", 4, 0), "P+6 != W": ("G", 6),
                "Pillarbox": ("G", 7), "Format != 2": ("G", 7), "Stride < W": ("G", 8), "Stride 65535": ("G", 8),
                "voff-Muell 0x19": ("G", 9), "Ebene 0": ("G", 10), "Ebene zu klein": ("G", 10),
                "Ring steht 0x94ee=2": ("R", 1), "Index 4": ("R", 2), "Puffer 0": ("Q", 5, 0),
                "Puffer unaligned": ("Q", 5, A_FB + 1),
                "Puffer DRAM_HI+0x1C000000 (oberhalb ptr_ok-Fenster)": ("Q", 5, (DH + 0x1C000000) & M32),
                "Puffer DRAM_HI-0x1000000 (Ebene ragt ueber DRAM_HI)": ("Q", 5, DH - 0x1000000),
                "otm-Fehler t0": ("T", 1), "otm-Fehler t1": ("T", 2), "Rechnung+Verdraengung 45 ms": ("T", 3),
                "Ring +2 waehrend der Rechnung": ("R", 4), "Ring +3 waehrend der Rechnung": ("R", 4),
                "Pufferzeiger waehrend der Rechnung": ("R", 5), "Index 7 waehrend der Rechnung": ("R", 3)}
    sites_seen = set()
    n, seen = 0, {}
    for name, reason, mut, inject, otm, os_kw, scene, base, check in cases:
        for rep in range(3):
            kw = dict(geom=e2.GEOMS[rep % 3], iod_fd=18)
            kw.update(scene or {})
            if check == "w0":
                # Gesicht suchen, dessen Paar das Modell bestaetigt (sonst ist der Fall nicht pruefbar)
                for cand in range(40):
                    kw.update(face=800 + 3 * cand + rep, geom=e2.GEOMS[0])
                    pr = FScene(random.Random(9000 + cand), nr, **kw)
                    pr.eye_drop = [True, True]
                    bp = pr.build([0] * 6, [0] * 4, [0] * 3)
                    _s, rp = run_case(emu, pr, bp, [0] * 6, random.Random(1), [(0, 1000)] * 16, track)
                    if rp["info"].get("reason") == "A":
                        break
                scn = FScene(random.Random(9000 + cand), nr, **kw)
            else:
                scn = FScene(rnd, nr, **kw)
            if mut == "w0both":
                scn.eye_drop = [True, True]
            elif mut == "w0one":
                scn.eye_drop = [rep == 0, rep != 0]
            elif mut == "edge":
                scn.mid = [scn.iod_fd * 0.3 if rep != 1 else scn.fg["fdW"] - scn.iod_fd * 0.3, scn.mid[1]]
                scn.set_box()
            state = [0] * 6
            S, D = e2.fresh_words(rnd)
            b = scn.build(state, S, D, blank=mut == "blank")
            mm = b["mem"]
            e = A_RAW + scn.midx * 0x60
            if callable(mut):
                mut(b, scn)
            elif mut == "large" or mut == "outside":
                if mut == "large":
                    mm.wr(e, 4, 0); mm.wr(e + 4, 4, 0); mm.wr(e + 8, 4, 300 * 256); mm.wr(e + 12, 4, 170 * 256)
                else:
                    mm.wr(e, 4, (scn.fg["fdW"] + 40) * 256)
                R = L + 0x9DD4 + scn.midx * 0x3C
                fg = scn.fg
                for k, (qd, fd) in enumerate(((scn.QW, fg["fdW"]), (scn.QH, fg["fdH"]), (scn.QW, fg["fdW"]),
                                              (scn.QH, fg["fdH"]))):
                    mm.wr(R + 4 * k, 4, q_of(max(s32(mm.r32(e + 4 * k)), 0), qd, fd))
            elif mut == "blkjunk":
                mm.wr(HEAP + 0x8000, 4, BLK_MAGIC ^ 1); mm.wr(HEAP + 0x8004, 4, HEAP + 0x8000)
                mm.wr(L + OFF_PTR, 4, HEAP + 0x8000); mm.wr(L + OFF_PCHK, 4, (HEAP + 0x8000) ^ PTR_MAGIC)
            elif mut == "diagjunk":
                q = HEAP + 0x8000
                for i in range(0, BLK_SIZE, 4):
                    mm.wr(q + i, 4, rnd.getrandbits(32))
                for o, v in ((0, BLK_MAGIC), (4, q), (8, BLK_SIZE), (B_TSTATE, 3), (B_TTRIES, 3)):
                    mm.wr(q + o, 4, v)
                mm.wr(L + OFF_PTR, 4, q); mm.wr(L + OFF_PCHK, 4, q ^ PTR_MAGIC)
            m0 = copy_mem(mm)
            seq = otm or [(0, 1000)] * 16
            try:
                st, ref = run_case(emu, scn, b, state, rnd, seq, track, inject=inject, os_kw=os_kw)
            except AssertionError as ex:
                raise AssertionError(f"{name}: {ex}")
            i = ref["info"]
            r = i.get("reason")
            if reason is not None:
                assert r == reason, f"{name}: Grund {r} != {reason}"
            if getattr(emu, "diag", False) and i.get("blk"):
                bk = i["blk"]
                h = [mm.r16(bk + DG_HIST + 2 * k) for k in range(12)]
                if r in DG_KEY:
                    assert h[DG_KEY.index(r)] >= 1, f"{name}: Histogramm {r}"
                if name in exp_site:
                    es = exp_site[name]
                    if es[0] == "Q":
                        got = (mm.r8(bk + DG_QLSITE), mm.r32(bk + DG_QLPTR))
                        assert got == es[1:] and mm.r32(bk + DG_QLCHK) == got[1] ^ got[0] ^ DG_QMAGIC, \
                            f"{name}: Q-Stelle {got} != {es[1:]}"
                        assert mm.r8(bk + DG_QFSITE) == es[1] and mm.r32(bk + DG_QFPTR) == es[2], f"{name}: erstes Q"
                        assert mm.r16(bk + DG_QCNT + 2 * (es[1] - 1)) >= 1
                    else:
                        j = DG_WKEY.index(es[0])
                        got = (mm.r8(bk + DG_SF + j), mm.r8(bk + DG_SL + j), mm.r16(bk + DG_SMASK + 2 * j))
                        assert got[1] == es[1] and got[2] & (1 << es[1]), f"{name}: Stelle {got} != {es}"
                    sites_seen.add(es[:2])
            if not i.get("subst") and base and not inject:
                bs, bab, bS, bD = base_ref(m0, scn, b, state, (0, 1000))
                gotS = [mm.r32(L + e2.EYE2S_OFF + 4 * k) for k in range(4)]
                gotD = [mm.r32(L + e2.EYE2D_OFF + 4 * k) for k in range(3)]
                if otm is None:
                    assert (ref["state"], ref["ab"], gotS, gotD) == (bs, bab, bS, bD), f"{name}: != Basis"
                else:
                    assert (ref["state"], ref["ab"]) == (bs, bab), f"{name}: != Basis"
            if check == "w0":
                bs, bab, *_ = base_ref(m0, scn, b, state, (0, 1000))
                assert bab == (0, 0) and ref["ab"] != (0, 0), f"{name}: eigene Suche greift nicht ohne AHFD-Augen"
            if check == "malloc":
                assert i.get("blk") and i["blk"] != m0.r32(L + OFF_PTR), f"{name}: kein neuer Block"
            if check == "noblk":
                if FASTMODE and os_kw and os_kw.get("heap") is not None:    # 1.60: abgelehnter Block markiert
                    q = os_kw["heap"]
                    assert not i.get("blk") and mm.r32(L + OFF_PTR) == q and mm.r32(L + OFF_PCHK) == q ^ REJ_MAGIC, name
                else:
                    assert not i.get("blk") and mm.r32(L + OFF_PTR) == m0.r32(L + OFF_PTR)
            if check == "ok_reason":
                assert r in ("A", "C", "F", "B"), f"{name}: {r}"
            if check == "slowcalc":
                assert r in ("A", "C", "F", "B") and mm.r16(i["blk"] + DGF_CM + 8) >= 1, f"{name}: {r}"
            if check and check.startswith("tstate"):
                assert mm.r32(i["blk"] + B_TSTATE) == int(check[-1]), f"{name}: tstate"
            if check == "idfull":
                assert mm.r32(i["blk"] + B_TSTATE) == 1 and mm.r32(i["blk"] + B_TFREE) == 10 and not any(x[0] == "cre_tsk" for x in o_log(st)), name
            if check == "blank":
                assert r in ("C", "F") and not i.get("subst"), f"{name}: {r}"
            if check == "idnone":
                assert mm.r32(i["blk"] + B_TSTATE) == 1 and mm.r32(i["blk"] + B_TFREE) == 0 and \
                    not any(x[0] == "cre_tsk" for x in o_log(st)), name
            if check == "marker":
                assert mm.r32(i["blk"] + B_TTRIES) == TASK_TRIES and mm.r32(i["blk"] + B_TSTATE) == 0, name
            seen.setdefault(name, set()).add(str(r))
            n += 1
    # Wiederholungsgrenze der Task-Erzeugung: nach TASK_TRIES Versuchen keine OS-Aufrufe mehr
    if track:
        scn = FScene(rnd, nr, geom=e2.GEOMS[0], iod_fd=18)
        state, S, D = [0] * 6, *e2.fresh_words(rnd)
        keep, calls = None, []
        for k in range(TASK_TRIES + 3):
            b = scn.build(state, S, D)
            if keep:
                b["mem"].reg[HEAP][:] = keep[0]
                b["mem"].wr(L + OFF_PTR, 4, keep[1]); b["mem"].wr(L + OFF_PCHK, 4, keep[1] ^ PTR_MAGIC)
            os_kw = dict(fail={"cre_tsk"})
            st, ref = run_case(emu, scn, b, state, rnd, [(0, 1000)] * 16, track, os_kw=os_kw)
            o = OS([], **os_kw)
            keep = (bytes(b["mem"].reg[HEAP]), b["mem"].r32(L + OFF_PTR))
            calls.append(b["mem"].r32(keep[1] + B_TTRIES))
        assert calls == [1, 2, 3, 3, 3, 3], f"Versuche {calls}"
    if getattr(emu, "diag", False):
        need = {("Q", k) for k in range(1, 6)} | {("G", k) for k in range(1, 11)} | {("R", k) for k in range(1, 6)} | \
            {("K", k) for k in range(1, 5)} | {("T", k) for k in range(1, 4)}
        assert sites_seen == need, f"Stellen nicht abgedeckt: {sorted(need - sites_seen)}"
        seen["_Stellen"] = {f"{a}{b}" for a, b in sorted(sites_seen)}
    return n, len(cases), seen


def selftest_equiv(res, n_seq, n_frames, seed, pair=("FD3C", "FD3CD")):
    """1.56: Producer FD3CD == FD3C (1.52) bis auf den Diagnosebereich des Blocks [0x3ac, 0x3f0): gleiche
    Szenen/Stoerungen/Uhr in zwei Emulatoren, Vergleich aller Speicherregionen, Register, pc, OS-Aufrufe, Invalidate.
    Zusaetzlich: FD3CD schreibt ausserhalb von FD3C-Schreibstellen nur in den Diagnosebereich."""
    import numpy as np
    from collections import Counter
    rnd = random.Random(seed)
    nr = np.random.default_rng(seed)
    ec, ed = Emu(res, pair[0], check_ref=False), Emu(res, pair[1], check_ref=False)
    full = pair[0] in DIAG_BLOBS                    # 1.58: FD3CD vs FD3CH -> alles gleich (auch Diagnosebereich)
    hi = 0xC0000000 if pair[1] in HIRAM_BLOBS else 0x80000000    # Zeigerfehler nur ausserhalb beider Fenster
    L = L_LVS
    reasons, frames, ins_c, ins_d = Counter(), 0, [], []
    for sq in range(n_seq):
        scn = FScene(rnd, nr, geom=rnd.choice(e2.GEOMS[:9]))
        state = [0] * 6
        S, D = e2.fresh_words(rnd)
        lvc, t = rnd.getrandbits(32), rnd.randrange(1 << 20)
        keep = {}
        for fr in range(n_frames):
            scn.eye_drop = [rnd.random() < 0.15, rnd.random() < 0.15]
            b = scn.build(state, S, D, off_e=0.2, blank=rnd.random() < 0.05, lvcnt=lvc)
            e2.caller_frame(b["mem"], scn.g)
            seq, inj, mm = otm_seq_default(rnd, t), None, b["mem"]
            fk = rnd.choice(["none"] * 4 + ["ring2", "ptr", "otm", "slow", "94ee", "pw", "tid", "cnt", "fds", "buf",
                                            "bufhi", "P", "idx7"])
            if fk == "ring2": inj = ring_inject(2, adv=2)
            elif fk == "ptr": inj = ring_inject(2, ptr=ALT_FB)
            elif fk == "idx7": inj = idx_inject(2, 7)
            elif fk == "otm": seq[rnd.randrange(5)] = (-1, 0)
            elif fk == "slow": seq = [(0, t)] * 2 + [(0, t + 60)] * 14
            elif fk == "94ee": mm.wr(L + 0x94ee, 2, 2)
            elif fk == "pw": mm.wr(A_P + 6, 2, mm.r16(A_P + 6) ^ 1)
            elif fk == "tid": mm.wr(A_RAW + scn.midx * 0x60 + 0x4c, 4, scn.fid ^ 0x100)
            elif fk == "cnt": mm.wr(A_FDLS + 0x28, 4, scn.midx)
            elif fk == "fds": mm.wr(L + 0x9740, 4, rnd.choice((0, A_FDS + 2, hi)))
            elif fk == "P": mm.wr(L + 0x94e0, 4, rnd.choice((0, A_P + 1)))
            elif fk in ("buf", "bufhi"):
                mm.wr(L + 0x9b00 + 4 * mm.r32(L + 0x9b10), 4, (hi + 0x1C000000) & M32 if fk == "bufhi" else A_FB + 2)
            regs = e2.init_regs(dict(g=scn.g, midx=scn.midx), rnd)
            out = []
            for emu in (ec, ed):
                m = copy_mem(mm)
                if emu in keep:
                    m.reg[HEAP][:] = keep[emu][0]
                    m.wr(L + OFF_PTR, 4, keep[emu][1]); m.wr(L + OFF_PCHK, 4, keep[emu][1] ^ PTR_MAGIC)
                os_ = OS(seq)
                w = []
                from unicorn import UC_HOOK_MEM_WRITE
                hw = emu.uc.hook_add(UC_HOOK_MEM_WRITE, lambda u_, acc, a, n_, v, d: w.append((a, n_)))
                try:
                    st = run_producer(emu, dict(mem=m, planes=b["planes"], regs=regs), os_,
                                      (inj[0], lambda uc: inj[1](("uc", uc))) if inj else None)
                finally:
                    emu.uc.hook_del(hw)
                assert not st["errors"], st["errors"][:3]
                out.append((m, st, os_, w))
                keep[emu] = (bytes(m.reg[HEAP]), m.r32(L + OFF_PTR))
            (mc, sc_, oc, wc), (md, sd, od, wd) = out
            blk = mc.r32(L + OFF_PTR)
            assert blk == md.r32(L + OFF_PTR), "Blockzeiger"
            for base in mc.reg:
                if base == STK_LO:
                    continue
                a_, b_ = bytearray(mc.reg[base]), bytearray(md.reg[base])
                if blk and base <= blk < base + len(a_) and not full:
                    o = blk - base
                    a_[o + DG_HIST:o + DG_END] = bytes(DG_END - DG_HIST)
                    b_[o + DG_HIST:o + DG_END] = bytes(DG_END - DG_HIST)
                    assert not any(mc.reg[base][o + DG_HIST:o + DG_END]), "FD3C schreibt in den Diagnosebereich"
                assert a_ == b_, f"Speicher {base:#x} verschieden (ausserhalb Diagnose)"
            assert (sc_["pc"], sc_["regs"], sc_["inval"]) == (sd["pc"], sd["regs"], sd["inval"]), "Register/pc/Invalidate"
            assert oc.log == od.log and sum(1 for _ in oc.otm) == sum(1 for _ in od.otm), "OS-Aufrufe/otm"
            stk = lambda a: STK_LO <= a < STK_SP
            extra = set(a for a, n_ in wd if not stk(a)) - set(a for a, n_ in wc if not stk(a))
            assert all(blk + DG_HIST <= a < blk + DG_END and not full for a in extra), \
                f"{pair[1]} schreibt zusaetzlich {sorted(map(hex, extra))[:4]}"
            reasons[chr((md.r32(blk + B_D1) >> 16) & 0xFF) if blk else "-"] += 1
            ins_c.append(sc_["ins"]); ins_d.append(sd["ins"])
            frames += 1
            state = [mc.r32(L + s13.STATE_OFF + 4 * k) for k in range(6)]
            S = [mc.r32(L + e2.EYE2S_OFF + 4 * k) for k in range(4)]
            D = [mc.r32(L + e2.EYE2D_OFF + 4 * k) for k in range(3)]
            lvc = (lvc + rnd.randrange(1, 5)) & M32
            t += rnd.randrange(30, 120)
            scn.step_motion()
    dmax = max(d - c for c, d in zip(ins_c, ins_d))
    if full:
        return (f"{pair[1]} == {pair[0]} bei Adressen < 0x80000000: {frames} Frames in {n_seq} Sequenzen, Speicher "
                f"(inkl. Diagnosebereich)/Register/OS/Invalidate gleich; Gruende {dict(reasons)}; Instruktionen "
                f"{pair[1]} - {pair[0]}: max {dmax}, min {min(d - c for c, d in zip(ins_c, ins_d))}")
    return (f"1.56 == 1.52 (FD3CD vs FD3C): {frames} Frames in {n_seq} Sequenzen, Speicher/Register/OS/Invalidate gleich "
            f"ausser Diagnosebereich 0x3ac..0x3ef; Gruende {dict(reasons)}; Mehraufwand max {dmax} Instruktionen je "
            f"FD-Ergebnis (Median {int(np.median([d - c for c, d in zip(ins_c, ins_d)]))})")


def o_log(st):
    return st["oslog"]


def selftest_alias_fd3(emu, track, n=8, seed=71):
    """Fixrunde (review_fd3_producer N1), unabhaengig von der Referenz: Verdraengung von 70 ms mit 4 Ring-
    Weiterschaltungen (Aliasing mod 4) direkt am ersten Lesen von lvs+0x9b10. Uhr: 100 ms vorher, 170 ms danach.
    Erwartet: fd3-Grund 'T' (nie 'A')."""
    import numpy as np
    rnd = random.Random(seed)
    nr = np.random.default_rng(seed)
    got = []
    for k in range(n):
        scn = FScene(rnd, nr, geom=e2.GEOMS[0], iod_fd=20, face=800 + k % 4, jit=0.0)
        b = scn.build([0] * 6, [0] * 4, [0] * 3)
        e2.caller_frame(b["mem"], scn.g)
        seen = [False]

        class ClockOS(OS):
            def get_otm(self):
                return 0, 170 if seen[0] else 100
        os_ = ClockOS([])
        st = run_producer(emu, dict(mem=b["mem"], planes=b["planes"],
                                    regs=e2.init_regs(dict(g=scn.g, midx=scn.midx), rnd)), os_,
                          (1, lambda uc: seen.__setitem__(0, True)))
        assert not st["errors"], st["errors"][:3]
        blk = b["mem"].r32(L_LVS + OFF_PTR)
        got.append(chr((b["mem"].r32(blk + B_D1) >> 16) & 0xFF))
    assert all(g != "A" for g in got) and "T" in got, got
    return f"Aliasing-Test fd3 (70 ms + 4 Weiterschaltungen zwischen i0-Lesen und Zeitstempel): Gruende {''.join(got)} (nie A)"


def ref_mline(m, txt, track, diag=False):
    """Spiegel von fd3_mline: (Text) bzw. Zeile, die 0x0270b4bc erhaelt."""
    t = b""
    for c in txt[:12]:
        if c == 0:
            break
        t += bytes([c])
    t += b" "
    D = s14
    if not m.r32(D.MGR_GUARD) & 1:
        return t + b"W"
    lvs = m.r32(D.MGR_LVS)
    if lvs == 0 or not ptr_ok(lvs, 0xE000):
        return t + b"X"
    if m.r32(lvs) != D.LVS_VT:
        return t + b"J"
    return t + b"K" + ref_menu(m, lvs, track, diag)


def selftest_mline(res, blob, n, seed):
    """Runde 4: Hook HMEN 0x0245f710 -> fd3_mline in unicorn ab der Hookstelle bis 0x0245f714. Prueft Text an
    0x0270b4bc (Widget, Zeile), NUL, Laenge, r4-r11/sp, Schreiben nur im eigenen Frame (unter sp) + Ansicht im Block."""
    from unicorn import UC_HOOK_MEM_WRITE, UC_HOOK_CODE
    from unicorn.arm_const import UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_SP, UC_ARM_REG_PC
    track, diag = blob == "FD3CT", blob in DIAG_BLOBS
    emu = Emu(res, blob)
    uc = emu.uc
    rnd = random.Random(seed)
    D = s14
    SP0 = STK_SP - 0x100
    WID = 0x40490000
    kinds = {}
    blk = HEAP
    samples, maxdepth, lens = set(), 0, []
    for i in range(n):
        m = Mem()
        m.add(L_LVS, 0xE000); m.add(HEAP, max(0x1000, (BLK_SIZE + 0xFFF) & ~0xFFF)); m.add(D.MGR_GUARD & ~0xFF, 0x100)
        m.add(D.MGR_LVS & ~0xFF, 0x100)
        mode = rnd.random()
        m.wr(D.MGR_GUARD, 4, 0 if mode < 0.05 else rnd.choice((1, 3)))
        m.wr(D.MGR_LVS, 4, 0 if 0.05 <= mode < 0.1 else (L_LVS if mode >= 0.13 else 0x40100002))
        m.wr(L_LVS, 4, D.LVS_VT if mode >= 0.18 or mode < 0.13 else 0x02A5EAE0)
        if rnd.random() > 0.1:
            m.wr(L_LVS + OFF_PTR, 4, blk); m.wr(L_LVS + OFF_PCHK, 4, blk ^ PTR_MAGIC)
            for o, v in ((0, BLK_MAGIC), (4, blk), (8, BLK_SIZE)):
                m.wr(blk + o, 4, v)
            d1 = rnd.randrange(100) | rnd.randrange(100) << 8 | ord(rnd.choice("ACFSLBQGKRT")) << 16 | rnd.randrange(256) << 24
            d2, d3 = rnd.getrandbits(32), rnd.getrandbits(8)
            m.wr(blk + B_D1, 4, d1); m.wr(blk + B_D2, 4, d2); m.wr(blk + B_D3, 4, d3)
            m.wr(blk + B_DCHK, 4, d1 ^ d2 ^ d3 ^ DIAG_MAGIC if rnd.random() > 0.15 else 5)   # halb geschrieben
            m.wr(blk + B_VIEW, 4, rnd.choice((0, 1, 2, 3, rnd.getrandbits(32))))
            m.wr(blk + B_TSTATE, 4, rnd.choice((3, 3, 0, 1)))
            m.wr(blk + B_TFREE, 4, rnd.choice((0, 70, 999)))
            if diag:
                fill_diag(m, blk, L_LVS, rnd)
                m.wr(blk + B_VIEW, 4, rnd.choice((0, 1, 2, rnd.randrange(45 if FASTMODE else 30), rnd.getrandbits(32))))
        m_ref = copy_mem(m)
        emu.load_mem(m)
        txt = rnd.choice((b"Ver:1.52\0", b"Ver:1.54\0", b"\0", b"V\0", b"Ver:1.52xxxxxxxxxxxx",
                          bytes(rnd.randrange(0x21, 0x7f) for _ in range(rnd.randrange(0, 20))) + b"\0"))
        uc.mem_write(SP0 + 0xc, txt + b"\0" * 4)
        regs = [rnd.getrandbits(32) for _ in range(13)]
        regs[0], regs[1] = WID, SP0 + 0xc
        for k, v in enumerate(regs):
            uc.reg_write(UC_ARM_REG_R0 + k, v)
        uc.reg_write(UC_ARM_REG_SP, SP0)
        got, writes = [], []
        h1 = uc.hook_add(UC_HOOK_CODE, lambda u_, a, sz, d: got.append(
            (u_.reg_read(UC_ARM_REG_R0), bytes(u_.mem_read(u_.reg_read(UC_ARM_REG_R1), 40)),
             u_.reg_read(UC_ARM_REG_SP))), begin=FW_SET_TEXT, end=FW_SET_TEXT)
        h2 = uc.hook_add(UC_HOOK_MEM_WRITE, lambda u_, acc, a, n_, v, d: writes.append((a, n_)))
        uc.ctl_remove_cache(ROM_BASE, ROM_BASE + 0x1000000)
        uc.emu_start(HOOK_MEN, HOOK_MEN + 4, count=200000)
        uc.hook_del(h1); uc.hook_del(h2)
        assert uc.reg_read(UC_ARM_REG_PC) == HOOK_MEN + 4 and uc.reg_read(UC_ARM_REG_SP) == SP0
        assert [uc.reg_read(UC_ARM_REG_R0 + k) for k in range(4, 12)] == regs[4:12], "r4-r11"
        assert len(got) == 1 and got[0][0] == WID and got[0][2] % 8 == 0, got
        line = got[0][1].split(b"\0")[0]
        assert b"\0" in got[0][1][:24], "NUL fehlt / zu lang"
        exp = ref_mline(m_ref, txt, track, diag)
        assert line == exp, (line, exp)
        tl = next((k for k, c in enumerate(txt[:12]) if c == 0), min(len(txt), 12))
        if diag and exp[tl + 1:tl + 2] == b"K":
            vw = line[tl + 2:]
            assert len(vw) == 7, line
            kinds[dg_classify(vw)] = kinds.get(dg_classify(vw), 0) + 1
            assert len(line) <= 21, line
        if diag:
            emu.save_mem(m)
            if m_ref.find(blk, 4)[0] is not None and m_ref.r32(L_LVS + OFF_PTR) == blk:
                assert m.r32(blk + B_VIEW) == m_ref.r32(blk + B_VIEW), "Ansichtszaehler"
        assert set(line[len(line) - len(exp[exp.index(b" "):]):]) <= D.ALLOWED_CHARS | {ord(" ")}, line
        for a, n_ in writes:
            ok = SP0 - 256 <= a < SP0 or (a == blk + B_VIEW and n_ == 4)
            assert ok, f"fd3_mline schreibt {a:#x}"
            if SP0 - 256 <= a < SP0:
                maxdepth = max(maxdepth, SP0 - a)
        lens.append(len(line))
        if len(samples) < 8:
            samples.add(line.decode("latin-1"))
    if diag:
        assert set(kinds) >= {n for n, _ in DG_PATTERNS} - {"NO.MEM."}, f"nicht alle Ansichten getroffen {kinds}"
    return (f"HMEN/fd3_mline ({blob}): {n} Faelle == Referenz (0x0270b4bc mit Widget und eigenem Puffer, NUL, "
            f"Laenge <= {max(lens)}), r4-r11/sp erhalten, Schreiben nur im eigenen Frame (max {maxdepth} B) + "
            f"Ansicht; Beispiele {sorted(samples)}" + (f"; Ansichtsarten (je eindeutig) {kinds}" if diag else ""))


def selftest_groups():
    """apply_patch REQUIRES/EXCLUSIVE fuer fd3 (review_fd3_build N2): Negativtests."""
    sys.path.insert(0, str(ROOT / "tools"))
    import apply_patch as ap
    import build_all as ba
    ok52 = ba.STAGES["52"][2].split(",")
    ok54 = ba.STAGES["54"][2].split(",")
    assert not ap.check_groups(ok52) and not ap.check_groups(ok54), "Stufenlisten 52/54"
    bad = {
        "HFRM ohne HFREE": [x for x in ok54 if x != "HFREE"],
        "HFREE ohne CAVEQ": [x for x in ok54 if x != "CAVEQ"],
        "CAVEQ ohne CAVEH": [x for x in ok54 if x not in ("CAVEH", "HFRM")],
        "CAVEH ohne FD3CT": [x if x != "FD3CT" else "FD3C" for x in ok54],
        "fd3 mit altem eye2-Blob EYE2C2": [x if x != EYE2_BLOB else "EYE2C2" for x in ok52],
        "fd3 mit EYE2CF": [x if x != EYE2_BLOB else "EYE2CF" for x in ok52],
        "FD3C + FD3CT": ok52 + ["FD3CT"],
        "HMEN ohne fd3-Blob": [x for x in ok52 if x not in ("FD3C",)] ,
        "HMEN + HVER3 (Diagnose doppelt)": ok52 + ["CAVEV3", "HVER3"],
    }
    assert "HMEN" in ok52 and "HMEN" in ok54 and "HVER3" not in ok52 + ok54, "52/54 Menuezeile ueber HMEN"
    ok56 = ba.STAGES["56"][2].split(",")
    assert not ap.check_groups(ok56), "Stufenliste 56"
    assert [x for x in ok56 if not x.startswith("V")] == [x if x != "FD3C" else "FD3CD" for x in ok52 if not x.startswith("V")], \
        "56 = 52 mit FD3CD statt FD3C"
    bad.update({"FD3C + FD3CD": ok52 + ["FD3CD"], "FD3CT + FD3CD": ok54 + ["FD3CD"],
                "FD3CD ohne FD3M": [x for x in ok56 if x != "FD3M"]})
    # 1.58: 58 = 56 mit FD3CH statt FD3CD und EYE2C4 statt EYE2C3; Mischungen alt/neu abgewiesen
    ok58 = ba.STAGES["58"][2].split(",")
    assert not ap.check_groups(ok58), "Stufenliste 58"
    swap = {"FD3CD": "FD3CH", EYE2_BLOB: "EYE2C4"}
    assert [x for x in ok58 if not x.startswith("V")] == [swap.get(x, x) for x in ok56 if not x.startswith("V")], \
        "58 = 56 mit FD3CH/EYE2C4"
    bad.update({"FD3CH mit EYE2C3": [x if x != "EYE2C4" else EYE2_BLOB for x in ok58],
                "FD3CD mit EYE2C4": [x if x != "FD3CH" else "FD3CD" for x in ok58],
                "FD3C mit EYE2C4": [x if x != "FD3CH" else "FD3C" for x in ok58],
                "FD3CH + FD3CD": ok58 + ["FD3CD"], "FD3CH ohne FD3M": [x for x in ok58 if x != "FD3M"],
                "EYE2C4 + EYE2C3": ok58 + [EYE2_BLOB], "FD3CH ohne eye2": [x for x in ok58 if x != "EYE2C4"]})
    # 1.60: 60 = 58 mit FD3CF statt FD3CH (EYE2C4 bleibt, tot)
    ok60 = ba.STAGES["60"][2].split(",")
    assert not ap.check_groups(ok60), "Stufenliste 60"
    assert [x for x in ok60 if not x.startswith("V")] == [x if x != "FD3CH" else "FD3CF" for x in ok58 if not x.startswith("V")], \
        "60 = 58 mit FD3CF statt FD3CH"
    bad.update({"FD3CF + FD3CH": ok60 + ["FD3CH"], "FD3CF ohne FD3M": [x for x in ok60 if x != "FD3M"],
                "FD3CF mit EYE2C3": [x if x != "EYE2C4" else EYE2_BLOB for x in ok60],
                "FD3CF ohne eye2-Blob": [x for x in ok60 if x != "EYE2C4"]})
    for name, lst in bad.items():
        assert ap.check_groups(lst), f"nicht abgewiesen: {name}"
    return f"apply_patch-Gruppen: 52/54 gueltig, {len(bad)} unzulaessige Kombinationen abgewiesen ({', '.join(bad)})"


def selftest_worst(emu, track, seed):
    """(d) Worst Case ueber die Gesichtsgroesse: Instruktionen, Stack, Invalidate-Zeilen."""
    import numpy as np
    rnd = random.Random(seed)
    nr = np.random.default_rng(seed)
    rows = []
    for iod in (3.3, 4, 6, 8, 12, 16, 24, 32, 48, 64, 80, 100, 115):
        scn = FScene(rnd, nr, geom=e2.GEOMS[0], iod_fd=iod, jit=0.0)
        scn.mid = [scn.fg["fdW"] / 2, scn.fg["fdH"] / 2]
        scn.set_box()
        b = scn.build([0] * 6, [0] * 4, [0] * 3)
        st, ref = run_case(emu, scn, b, [0] * 6, rnd, [(0, 5000)] * 16, track)
        lines = sum(((a + n + 31) >> 5) - (a >> 5) for a, n in st["inval"])
        rows.append((iod, ref["info"]["f"].get("box", (0, 0, 0, 0))[2], ref["info"].get("reason"), st["ins"],
                     STK_SP - st["sp_min"], len(st["inval"]), lines, st["reads_img"]))
    return rows


# ---------------------------------------------------------------------------
# Menuezeile (CAVEV3 + fd3_menu) in unicorn gegen Referenz
# ---------------------------------------------------------------------------
B36 = b"0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ"


def ref_dg_views(m, p, lvs, d1, d2):
    """1.56: Liste aller aktiven Ansichten (je 7 Zeichen), unabhaengig von fd3_glue.c geschrieben."""
    d2c = lambda x: b"%02d" % min(x, 99)
    let = lambda x: bytes([x & 0xFF]) if 0x41 <= x & 0xFF <= 0x5A else b"N"
    b36 = lambda x: B36[min(x, 35):min(x, 35) + 1]
    num5 = lambda v: b"%05d" % v if v > 9999 else b":%04d" % v
    site = lambda s_, mx: b36(s_) if 1 <= s_ <= mx else b"N"
    r8, r16, r32 = (lambda o: m.r8(p + o)), (lambda o: m.r16(p + o)), (lambda o: m.r32(p + o))
    v = [d2c(d1 & 0xFF) + b"/" + d2c((d1 >> 8) & 0xFF) + let(d1 >> 16) + b36(d1 >> 24)]
    f10 = min((((d2 & 0xFFFF) * 10 + 8) & M32) >> 4, 99)
    v.append(b"%d.%d:%03d" % (f10 // 10, f10 % 10, min(d2 >> 16, 999)))
    v.append(b"Y%03d:%02d" % (min(r16(DG_LCNT), 999), min(r8(DG_LMS), 99)))
    for i, k in enumerate(DG_KEY):
        if r16(DG_HIST + 2 * i):
            v.append(b"H" + k.encode() + num5(r16(DG_HIST + 2 * i)))
    for s_ in range(1, 6):
        if r16(DG_QCNT + 2 * (s_ - 1)):
            v.append(b"Q%d" % s_ + num5(r16(DG_QCNT + 2 * (s_ - 1))))
    fs, fp = r8(DG_QFSITE), r32(DG_QFPTR)
    if fs:
        v += [b"E" + site(fs, 5) + b":%04X" % (fp >> 16), b"E" + site(fs, 5) + b".%04X" % (fp & 0xFFFF)]
    ls, lp, lk = r8(DG_QLSITE), r32(DG_QLPTR), r32(DG_QLCHK)
    if ls or lp or lk:
        if lk == lp ^ ls ^ DG_QMAGIC and 1 <= ls <= 5:
            v += [b"L%d:%04X" % (ls, lp >> 16), b"L%d.%04X" % (ls, lp & 0xFFFF)]
        else:
            v += [b"LN:....", b"LN....."]
    for j, k in enumerate(DG_WKEY):
        sf = r8(DG_SF + j)
        if sf:
            c = bin(r16(DG_SMASK + 2 * j) & 0xFFFE).count("1")
            v.append(b"W" + k.encode() + site(sf, DG_WMAX[j]) + b"/" + site(r8(DG_SL + j), DG_WMAX[j]) + b":%d" % min(c, 9))
    if FASTMODE:                                       # 1.60: Zeitklassen, Eichung; kein J (eye2 aus)
        zc = sum(r16(DGF_CM + 2 * i) for i in range(5))
        v.append(b"Z%03d:%02d" % (min(zc, 999), min(r8(DGF_CMAX), 99)))
        for i in range(10):
            vv = r16((DGF_CP + 2 * i) if i < 5 else (DGF_CM + 2 * (i - 5)))
            if vv:
                v.append((b"U" if i < 5 else b"R") + b"%d" % (i % 5 + 1) + num5(vv))
        if r16(DGF_CAL):
            for i in range(6):
                c = min(r32(DGF_CALV + 4 * i), 100000)
                val = (c * (20480 if i < 3 else 12800) + CAL_K * 500) // (CAL_K * 1000)
                v.append((b"P" if i < 3 else b"M") + b"UTO"[i % 3:i % 3 + 1] + num5(min(val, 65535)))
        return v
    e0, e1, e2_ = m.r32(lvs + 0x83D8), m.r32(lvs + 0x83DC), m.r32(lvs + 0x83E0)
    if e0 == e1 ^ e2_ ^ e2.MAGIC_D and (e1 & 0xFFFF) <= 99 and (e1 >> 16) <= 99:
        v.append(b"J%02d%02d" % (e1 & 0xFFFF, e1 >> 16) + let(e2_) + b"%X" % min((e2_ >> 8) & 0xFF, 15))
    else:
        v.append(b"JNODATA")
    return v


# Leseschluessel der 1.56-Ansichten: jede Ansicht passt auf genau ein Muster (Test: eindeutig erkennbar)
import re as _re                                        # noqa: E402
DG_PATTERNS = [("OO/NNgT", rb"\d\d/\d\d[A-Z][0-9A-Z]"), ("F.f:MMM", rb"\d\.\d:\d{3}"), ("YNNN:TT", rb"Y\d{3}:\d\d"),
               ("Hg:NNNN", rb"H[ACSLBQGKRTDF](:\d{4}|\d{5})"), ("Qs:NNNN", rb"Q[1-5](:\d{4}|\d{5})"),
               ("Es:HHHH", rb"E[1-5N][:.][0-9A-F]{4}"), ("Ls:HHHH", rb"L([1-5][:.][0-9A-F]{4}|N[:.]\.{4})"),
               ("WgF/L:m", rb"W[GRKT][1-9A-ZN]/[1-9A-ZN]:\d"), ("JUURRgT", rb"J(\d{4}[A-Z][0-9A-F]|NODATA)"),
               ("NO.MEM.", rb"NO\.MEM\.")]


DG_PATTERNS_F = [x for x in DG_PATTERNS if x[0] != "JUURRgT"] + [
    ("ZNNN:TT", rb"Z\d{3}:\d\d"), ("Uk:NNNN", rb"U[1-5](:\d{4}|\d{5})"), ("Rk:NNNN", rb"R[1-5](:\d{4}|\d{5})"),
    ("PU/PT/PO", rb"P[UTO](:\d{4}|\d{5})"), ("MU/MT/MO", rb"M[UTO](:\d{4}|\d{5})")]


def dg_classify(v):
    hits = [n for n, rx in DG_PATTERNS if _re.fullmatch(rx, v)]
    assert len(hits) == 1, (v, hits)
    return hits[0]


def fill_diag(m, blk, lvs, rnd):
    """Zufaelliger 1.56-Diagnosebereich: gueltig, saettigend, halb geschrieben, Muell."""
    mode = rnd.random()
    for i in range(12):
        m.wr(blk + DG_HIST + 2 * i, 2, rnd.choice((0, 0, 0, 1, 40, 9999, 10000, 65535, rnd.getrandbits(16))))
    for i in range(5):
        m.wr(blk + DG_QCNT + 2 * i, 2, rnd.choice((0, 0, 0, 3, 40, 65535, rnd.getrandbits(16))))
    m.wr(blk + DG_LCNT, 2, rnd.choice((0, 0, 5, 999, 1000, 65535)))
    m.wr(blk + DG_LMS, 1, rnd.choice((0, 14, 99, 100, 255)))
    fp = rnd.choice((0, 0x40009B02, 0x9C001000, 0x7F000000, rnd.getrandbits(32)))
    m.wr(blk + DG_QFPTR, 4, fp)
    m.wr(blk + DG_QFSITE, 1, rnd.choice((0, 0, 1, 5, rnd.getrandbits(8))))
    ls, lp = rnd.choice((0, 1, 2, 3, 4, 5, rnd.getrandbits(8))), rnd.choice((0, 0x9C000040, rnd.getrandbits(32)))
    m.wr(blk + DG_QLSITE, 1, ls); m.wr(blk + DG_QLPTR, 4, lp)
    m.wr(blk + DG_QLCHK, 4, lp ^ ls ^ DG_QMAGIC if mode > 0.25 else rnd.choice((0, rnd.getrandbits(32))))
    for j in range(4):
        m.wr(blk + DG_SF + j, 1, rnd.choice((0, 0, 1, 3, DG_WMAX[j], 11, rnd.getrandbits(8))))
        m.wr(blk + DG_SL + j, 1, rnd.choice((0, 1, 2, DG_WMAX[j], rnd.getrandbits(8))))
        m.wr(blk + DG_SMASK + 2 * j, 2, rnd.choice((0, 2, 0x7FE, 0xFFFF, rnd.getrandbits(16))))
    if mode < 0.08:                                         # Muell im ganzen Diagnosebereich
        for o in range(DG_HIST, DG_END, 4):
            m.wr(blk + o, 4, rnd.getrandbits(32))
    if FASTMODE:                                            # 1.60-Felder
        for i in range(5):
            m.wr(blk + DGF_CP + 2 * i, 2, rnd.choice((0, 0, 1, 12, 9999, 10000, 65535)))
            m.wr(blk + DGF_CM + 2 * i, 2, rnd.choice((0, 0, 3, 40, 65535)))
        m.wr(blk + DGF_CAL, 2, rnd.choice((0, 0, 1, 7, 65535)))
        m.wr(blk + DGF_CMAX, 1, rnd.choice((0, 30, 255)))
        for i in range(6):
            m.wr(blk + DGF_CALV + 4 * i, 4, rnd.choice((0, 1, 9, 120, 507, 3999, 100000, rnd.getrandbits(32))))
    if mode > 0.9:                                          # frisch: alles 0
        for o in range(DG_HIST, DG_END, 4):
            m.wr(blk + o, 4, 0)
        if FASTMODE:
            for o in range(DGF_CP, 0x430, 4):
                m.wr(blk + o, 4, 0)
    d1 = rnd.randrange(100) | rnd.randrange(100) << 16
    if rnd.random() < 0.2:
        d1 = rnd.getrandbits(32)
    d2 = ord(rnd.choice("AQGKSBCPRTx")) | rnd.randrange(20) << 8 | rnd.randrange(256) << 16
    ok = rnd.random()
    m.wr(lvs + 0x83DC, 4, d1); m.wr(lvs + 0x83E0, 4, d2)
    m.wr(lvs + 0x83D8, 4, d1 ^ d2 ^ e2.MAGIC_D if ok > 0.3 else rnd.choice((0, rnd.getrandbits(32))))


def ref_menu(m, lvs, track, diag=False):
    p, c = m.r32(lvs + OFF_PTR), m.r32(lvs + OFF_PCHK)
    if not (c == p ^ PTR_MAGIC and ptr_ok(p, BLK_SIZE) and m.find(p, 12)[0] is not None and m.r32(p) == BLK_MAGIC
            and m.r32(p + 4) == p and m.r32(p + 8) == BLK_SIZE):
        return b"NO.MEM."
    R_ = lambda o: m.r32(p + o)
    d1, d2, d3 = R_(B_D1), R_(B_D2), R_(B_D3)
    if R_(B_DCHK) != d1 ^ d2 ^ d3 ^ DIAG_MAGIC:
        d1, d2 = ord("N") << 16, 0
    if diag:
        views = ref_dg_views(m, p, lvs, d1, d2)
        v = R_(B_VIEW)
        if v >= len(views):
            v = 0
        m.wr(p + B_VIEW, 4, 0 if v + 1 >= len(views) else v + 1)
        return views[v]
    nv = 4 if track else 2
    v = R_(B_VIEW)
    if v >= nv:
        v = 0
    m.wr(p + B_VIEW, 4, 0 if v + 1 >= nv else v + 1)
    d2c = lambda x: b"%02d" % min(x, 99)
    let = lambda x: bytes([x & 0xFF]) if 0x41 <= x & 0xFF <= 0x5A else b"N"
    b36 = lambda x: b"0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ"[min(x, 35):min(x, 35) + 1]
    if v == 0:
        return d2c(d1 & 0xFF) + b"/" + d2c((d1 >> 8) & 0xFF) + let(d1 >> 16) + b36(d1 >> 24)
    if v == 1:
        f10 = min((((d2 & 0xFFFF) * 10 + 8) & M32) >> 4, 99)
        return b"%d.%d:%03d" % (f10 // 10, f10 % 10, min(d2 >> 16, 999))
    if v == 3:
        fr, ts = R_(B_TFREE), R_(B_TSTATE)
        mid = b"..." if fr > 999 or ts == 0 else b"%03d" % fr
        return b"ID" + mid + bytes([0x30 + min(ts, 9), 0x30 + min(R_(B_QERR), 9)])
    if R_(B_TSTATE) != 3:
        return b"TASK:" + bytes([0x30 + min(R_(B_TSTATE), 9), 0x30 + min(R_(B_TTRIES), 9)])
    t1, tc = R_(B_T1), R_(B_TCHK)
    if tc != t1 ^ TRK_MAGIC or (t1 & 0xFF) > 99 or ((t1 >> 8) & 0xFF) > 99:
        t1 = ord("N") << 16
    qt = R_(B_QTO) if R_(B_QCHK) == R_(B_QTO) ^ TRK_MAGIC else 0
    return d2c(t1 & 0xFF) + b":" + d2c((t1 >> 8) & 0xFF) + let(t1 >> 16) + bytes([0x30 + min(qt, 9)])


def selftest_menu(res, blob, n, seed):
    from unicorn import UC_HOOK_MEM_WRITE
    from unicorn.arm_const import UC_ARM_REG_R0, UC_ARM_REG_SP, UC_ARM_REG_LR
    track, dg = blob == "FD3CT", blob in DIAG_BLOBS
    emu = Emu(res, blob)
    uc = emu.uc
    rnd = random.Random(seed)
    D = s14
    SP0 = STK_SP - 0x100
    samples = set()
    blk = HEAP
    for i in range(n):
        m = Mem()
        m.add(L_LVS, 0xE000); m.add(HEAP, max(0x1000, (BLK_SIZE + 0xFFF) & ~0xFFF)); m.add(D.MGR_GUARD & ~0xFF, 0x100)
        m.add(D.MGR_LVS & ~0xFF, 0x100)
        lv_ok = rnd.random() > 0.1
        m.wr(D.MGR_GUARD, 4, 1); m.wr(D.MGR_LVS, 4, L_LVS if lv_ok else 0); m.wr(L_LVS, 4, D.LVS_VT)
        w1 = rnd.choice((0, ord(rnd.choice(D.GATES + "L")) | rnd.randrange(100) << 8 | rnd.getrandbits(16) << 16))
        w2, w3, w4 = rnd.getrandbits(32), rnd.getrandbits(32), rnd.getrandbits(16)
        diag = (D.diag_chk(w1, w2, w3, w4) if rnd.random() > 0.1 else rnd.getrandbits(32), w1, w2, w3, w4)
        cnt = rnd.randrange(10) | rnd.randrange(10) << 8
        r10b = (D.cnt_chk(D.R10B_OFF, cnt), cnt)
        for k, v in enumerate(diag):
            m.wr(L_LVS + D.DIAG_OFF + 4 * k, 4, v)
        m.wr(L_LVS + D.R10B_OFF, 4, r10b[0]); m.wr(L_LVS + D.R10B_OFF + 4, 4, r10b[1])
        mode = rnd.random()
        if mode > 0.1:
            m.wr(L_LVS + OFF_PTR, 4, blk); m.wr(L_LVS + OFF_PCHK, 4, blk ^ PTR_MAGIC if mode > 0.15 else 7)
            for o, v in ((0, BLK_MAGIC if mode > 0.2 else 0), (4, blk), (8, BLK_SIZE)):
                m.wr(blk + o, 4, v)
            d1 = rnd.randrange(100) | rnd.randrange(100) << 8 | ord(rnd.choice("ACSLBQGKRTDN?")) << 16 | \
                rnd.randrange(256) << 24
            d2 = rnd.choice((rnd.getrandbits(32), rnd.randrange(400) | rnd.randrange(1200) << 16))
            d3 = rnd.getrandbits(8)
            m.wr(blk + B_D1, 4, d1); m.wr(blk + B_D2, 4, d2); m.wr(blk + B_D3, 4, d3)
            m.wr(blk + B_DCHK, 4, d1 ^ d2 ^ d3 ^ DIAG_MAGIC if rnd.random() > 0.1 else 1)
            m.wr(blk + B_VIEW, 4, rnd.choice((0, 1, 2, 3, rnd.getrandbits(32))))
            t1 = rnd.choice((rnd.randrange(100) | rnd.randrange(100) << 8 | ord(rnd.choice("OPHLISRG")) << 16,
                             rnd.getrandbits(32)))
            m.wr(blk + B_T1, 4, t1); m.wr(blk + B_TCHK, 4, t1 ^ TRK_MAGIC if rnd.random() > 0.1 else 0)
            m.wr(blk + B_TSTATE, 4, rnd.choice((3, 3, 3, 0, 1, 2, rnd.getrandbits(32))))
            m.wr(blk + B_TFREE, 4, rnd.choice((0, 17, 70, 999, 1000, rnd.getrandbits(32))))
            m.wr(blk + B_QERR, 4, rnd.choice((0, 0, 1, 12, rnd.getrandbits(32))))
            m.wr(blk + B_TTRIES, 4, rnd.choice((0, 1, 3, rnd.getrandbits(32))))
            q = rnd.randrange(20)
            m.wr(blk + B_QTO, 4, q); m.wr(blk + B_QCHK, 4, q ^ TRK_MAGIC if rnd.random() > 0.2 else 0)
            if dg:
                fill_diag(m, blk, L_LVS, rnd)
        m_ref = copy_mem(m)
        emu.load_mem(m)
        uc.mem_write(SP0 + 0x10, b"Ver:0.00\0\0\0\0" + b"0.00\0\0\0\0" + b"0.00\0\0\0\0")
        regs = [0x4000 + k for k in range(13)]
        for k, v in enumerate(regs):
            uc.reg_write(UC_ARM_REG_R0 + k, v)
        uc.reg_write(UC_ARM_REG_SP, SP0)
        uc.reg_write(UC_ARM_REG_LR, HOOK_VER + 4)
        writes = []
        h = uc.hook_add(UC_HOOK_MEM_WRITE, lambda u_, a_, ad, n_, v_, d_: writes.append((ad, n_)))
        uc.ctl_remove_cache(ROM_BASE, ROM_BASE + 0x1000000)
        uc.emu_start(CAVE_V3, HOOK_VER + 4, count=200000)
        uc.hook_del(h)
        assert uc.reg_read(UC_ARM_REG_SP) == SP0 and [uc.reg_read(UC_ARM_REG_R0 + k) for k in range(4, 12)] == regs[4:12]
        r0 = uc.reg_read(UC_ARM_REG_R0)
        assert r0 == SP0 + 0xC
        uc.mem_write(SP0 + 0x14, bytes(uc.mem_read(r0 + 8, 4)))
        buf = bytes(uc.mem_read(SP0 + 0x10, 20))
        txt = buf.split(b"\0")[0]
        head = D.ref_ver(diag, r10b, [0] * 12, lv_ok, bytes(uc.mem_read(0x02000164, 4)))
        if lv_ok:
            head = head[:head.rindex(b" ") + 1]
            exp = head + ref_menu(m_ref, L_LVS, track, dg)
        else:
            exp = head
        assert txt == exp, (txt, exp)
        assert set(txt[4:]) <= D.ALLOWED_CHARS and len(txt) - 4 <= 15, txt
        for a, n_ in writes:
            ok = SP0 - 160 <= a < SP0 or SP0 + 0x14 <= a < SP0 + 0x24 or (a == blk + B_VIEW and n_ == 4)
            assert ok, f"Menue schreibt {a:#x}"
        emu.save_mem(m)
        if lv_ok and m_ref.r32(L_LVS + OFF_PTR) == blk:
            assert m.r32(blk + B_VIEW) == m_ref.r32(blk + B_VIEW)
        if len(samples) < 8:
            samples.add(txt.decode())
    return f"CAVEV3/fd3_menu ({blob}): {n} Faelle == Referenz, Zeichenvorrat ok, <= 15 Zeichen; Beispiele {sorted(samples)}"


# ===========================================================================
# (e) 1.54: Tracker-Task, LV-Hook, Quiesce — Referenz und Mehrtask-Simulation
# ===========================================================================
ET_MAGIC = 0x45545231
TRK_RANGE = [(B_TBUSY, 0x378), (B_TPCNT, 0x3a4), (B_TMS, 0x3ac)]   # vom Tracker-Task geschriebene Blockwoerter
LV_RANGE = [(B_RUN, B_TBUSY), (B_GEN, B_TPCNT)]      # vom LV-Task geschriebene Blockwoerter
P_RANGE = [(0x00, B_VIEW), (B_PCNT, B_GEN), (B_MMS, B_TMS)]       # vom FDS-Task geschriebene Blockwoerter


def conv1(xq, a, wb, wq, o, crop):
    X = udiv(a * ((xq * wb + (wq >> 1)) & M32), wq * 1000) + udiv((1000 - a) * wb, 2000) + o
    if crop:
        mm = udiv(wb * 5 + 50, 100)
        X = X - mm if X > mm else 0
    return X & M32


def ref_trk_diag(m, b, ok, lost, stc):
    t1 = m.r32(b + B_T1)
    if m.r32(b + B_TCHK) != t1 ^ TRK_MAGIC or (t1 & 0xFF) > 99 or ((t1 >> 8) & 0xFF) > 99:
        t1 = 0
    o, l = t1 & 0xFF, (t1 >> 8) & 0xFF
    if ok:
        o = (o + 1) % 100
    if lost:
        l = (l + 1) % 100
    t1 = o | l << 8 | (stc & 0xFF) << 16
    m.wr(b + B_T1, 4, t1); m.wr(b + B_TCHK, 4, t1 ^ TRK_MAGIC)


def ref_trk_step(m, b, os_, planes, info):
    """Spiegel von trk_step() (Tracker-Task), ohne Verdraengung."""
    lvs = m.r32(b + B_LVS)
    W = lambda o, v: m.wr(b + o, 4, v & M32)
    s = m.r32(b + B_MSEQ)
    if not s & 1 and s != m.r32(b + B_TSEQ):
        for i in range(0, 84, 4):
            W(B_TGEO + i, m.r32(b + B_MGEO + i))
        for i in range(0, 256, 4):
            W(B_TST + i, m.r32(b + B_MST + i))
        W(B_TMAP, m.r32(b + B_MMAP))
        W(B_TPCNT, m.r32(b + B_MPCNT)); W(B_TGEN, m.r32(b + B_MGEN)); W(B_TTID, m.r32(b + B_MTID))
        W(B_TMS, m.r32(b + B_MMS))
        W(B_TSEQ, s); W(B_TACT, 1); ref_trk_diag(m, b, 0, 0, ord("I"))
    if not m.r32(b + B_TACT):
        info["st"] = "inaktiv"
        return
    gen0 = m.r32(b + B_GEN)
    if gen0 != m.r32(b + B_TGEN) or (AGE_RUNS and ((m.r32(b + B_PCNT) - m.r32(b + B_TPCNT)) & M32) >= AGE_RUNS):
        W(B_TACT, 0); ref_trk_diag(m, b, 0, 1, ord("V")); info["st"] = "V"
        return
    g = dict(zip(GEO_F, (m.r32(b + B_TGEO + 4 * i) for i in range(21))))
    r, f = ref_geo(m, lvs)
    if r is None and any(f[k] != g[k] for k in ("W", "H", "fdW", "fdH", "hd", "vd", "offX", "offY", "cW", "cH",
                                                "QW", "QH")):
        r = "G"
    if r is None:
        r = ref_frame_open(m, lvs, f, os_)
    if r:
        if r in ("G", "Q"):
            W(B_TACT, 0)
        ref_trk_diag(m, b, 0, 0, ord(r))
        info["st"] = r
        return
    if AGE_MS and ((f["t0"] - m.r32(b + B_TMS)) & M32) > AGE_MS:
        W(B_TACT, 0); ref_trk_diag(m, b, 0, 1, ord("V")); info["st"] = "V-Alter"
        return
    ws = bytes(m.reg_bytes(b + B_TST, 248))
    v = struct.unpack("<14i", ws[:56])
    if v[0] != ET_MAGIC:
        W(B_TACT, 0); ref_trk_diag(m, b, 0, 1, ord("L")); info["st"] = "L"
        return
    lim = max(f["W"], f["H"]) << 8
    e, vel = v[1:5], v[5:9]
    if any(x < -lim or x > 2 * lim for x in e) or any(x < -(256 << 8) or x > 256 << 8 for x in vel):
        W(B_TACT, 0); ref_trk_diag(m, b, 0, 1, ord("G")); info["st"] = "G"
        return
    dx, dy = e[2] - e[0], e[3] - e[1]
    if dx <= 0 or dx > 4096 << 8 or dy < -(4096 << 8) or dy > 4096 << 8:
        W(B_TACT, 0); ref_trk_diag(m, b, 0, 1, ord("G")); info["st"] = "G"
        return
    rt, ws2, out = host_track_step(ws, planes[f["buf"]], f["img"] - f["buf"], f["stride"], f["W"], f["H"])
    r = ref_frame_close(m, lvs, f, os_)
    if not r and m.r32(b + B_GEN) != gen0:
        r = "V"
    if r or not m.r32(b + B_RUN):
        if r == "V":
            W(B_TACT, 0)
        ref_trk_diag(m, b, 0, 0, ord(r) if r else ord("S")); info["st"] = r or "S"
        return
    for i in range(0, 248, 4):
        W(B_TST + i, struct.unpack_from("<I", ws2, i)[0])
    if rt == 0:
        W(B_TACT, 0); ref_trk_diag(m, b, 0, 1, ord("L")); info["st"] = "LOST"
        return
    ref_trk_diag(m, b, rt in (1, 2), 0, ord("O") if rt == 1 else (ord("P") if rt == 2 else ord("H")))
    info.update(st={1: "OK", 2: "PARTIAL", 3: "HOLD"}[rt], out=out)
    if rt not in (1, 2) or m.r32(b + B_FBUSY):
        return
    S = lvs + s13.STATE_OFF
    w = [m.r32(S + 4 * k) for k in range(6)]
    if w[0] != w[1] ^ w[2] ^ w[3] ^ w[4] ^ w[5] ^ 0xA55A0000 or not (w[5] >> 24) & 1:
        return
    if w[1] != m.r32(b + B_TTID):
        W(B_TACT, 0); ref_trk_diag(m, b, 0, 1, ord("V")); info["st"] = "V-ID"
        return
    X, Y, Wd, Hd = (m.r16(lvs + o) for o in (0x8352, 0x8354, 0x8356, 0x8358))
    if Wd == 0 or Hd == 0 or X + (Wd >> 1) != w[2] & 0xFFFF or Y + (Hd >> 1) != w[2] >> 16 or (Wd | Hd << 16) != w[3]:
        return
    if s12.eye_unpack(m.r16(lvs + 0x835A), m.r16(lvs + 0x835C)) is None or m.r8(lvs + 0x8350) != 1:
        return
    k = (w[5] ^ m.r32(b + B_TMAP)) & 1
    if out[k][3] <= 0:
        return
    X8, Y8 = out[k][0] << 4, out[k][1] << 4
    if X8 < 0 or Y8 < 0 or X8 >= f["W"] << 8 or Y8 >= f["H"] << 8:
        return
    u8, v8 = img2fd(X8, g["fdW"], g["hd"], g["offX"], g["cW"]), img2fd(Y8, g["fdH"], g["vd"], g["offY"], g["cH"])
    if u8 < 0 or v8 < 0 or u8 >= g["fdW"] << 8 or v8 >= g["fdH"] << 8:
        return
    xq = ((u8 * g["QW"] + (g["fdW"] << 7)) & M32) // (g["fdW"] << 8)
    yq = ((v8 * g["QH"] + (g["fdH"] << 7)) & M32) // (g["fdH"] << 8)
    if not (0 < g["wq"] <= 8192 and 0 < g["hq"] <= 8192 and g["aH"] <= 1000 and g["aV"] <= 1000 and g["wb"] <= 1024
            and g["hb"] <= 1024 and g["ox"] <= 1024 and g["oy"] <= 1024):
        return
    ex = conv1(xq, g["aH"], g["wb"], g["wq"], g["ox"], g["crop"])
    ey = conv1(yq, g["aV"], g["hb"], g["hq"], g["oy"], g["crop"])
    rx = min(256, udiv((ex - X) << 8, Wd)) if ex > X else 0
    ry = min(256, udiv((ey - Y) << 8, Hd)) if ey > Y else 0
    px, py = X + ((rx * Wd + 0x80) >> 8), Y + ((ry * Hd + 0x80) >> 8)
    if px >= 1024 or py >= 512 or m.r32(b + B_FBUSY) or not m.r32(b + B_RUN) or m.r32(b + B_GEN) != gen0:
        return
    A, B = s12.eye_pack(px, py)
    m.wr(lvs + 0x835C, 2, B); m.wr(lvs + 0x835A, 2, A)
    info["emit"] = (px, py)


def _reg_bytes(self, a, n):
    d, o = self.find(a, n)
    assert d is not None
    return d[o:o + n]


Mem.reg_bytes = _reg_bytes


def selftest_conv():
    """conv1 (C/Python) == s13.ref_point (Stufe-13-Referenz der Firmware-Umrechnung)."""
    rnd = random.Random(5)
    for _ in range(3000):
        g = s13.gen_geom(rnd)
        xq, yq = rnd.randrange(0, g["Wq"]), rnd.randrange(0, g["Hq"])
        X, Y = s13.ref_point(xq, yq, g)
        assert conv1(xq, g["aH"], g["Wb"], g["Wq"], g["ox"], g["crop"]) == X
        assert conv1(yq, g["aV"], g["Hb"], g["Hq"], g["oy"], g["crop"]) == Y
    return "conv1 == s13.ref_point (3000 Faelle)"


class Sim:
    """Ein Speicher, drei Tasks (LV Prio 9 > Tracker 0x15 > FDS 0x16) mit gesicherten CPU-Kontexten in unicorn.
    Verdraengung an beliebiger Instruktion (count), blockierende Aufrufe (wai_flg, dly_tsk) als Hooks."""
    def __init__(self, emu, rnd):
        from unicorn.arm_const import UC_ARM_REG_R0
        self.emu, self.uc, self.rnd = emu, emu.uc, rnd
        self.flags = {}
        self.errors = []
        self.cur = None
        self.block = None
        self.freed = []                         # freigegebene Pufferbereiche
        self.ins = dict(T=0, P=0, L=0)
        self.tstep_ins, self.tstep_max = 0, 0
        self.stack_min = dict(T=TSTK_SP, P=STK_SP, L=LSTK_SP)
        self.qwait = 0
        self.rect_at_write = None
        self.reads_freed = 0
        self.emits = []
        self.T_tbusy_writes = 0
        self.tprio = TASK_PRIO
        self.chg_fail = False
        self.kerr = 0.0
        self.stale_T = False
        self.stale_reads = 0
        self.half_rect = False
        self.last_done_fid = None
        self.anchor_fid = None
        self.fid_fn = None

    def install(self, blk_fn, planes_fn, rect_fn, os_):
        from unicorn import UC_HOOK_CODE, UC_HOOK_MEM_READ, UC_HOOK_MEM_WRITE, UC_HOOK_BLOCK, UC_HOOK_MEM_UNMAPPED
        from unicorn.arm_const import UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3, UC_ARM_REG_LR
        uc = self.uc
        R = lambda i: uc.reg_read(UC_ARM_REG_R0 + i)
        self.os_ = os_
        st = dict(otm=0, errors=self.errors, inval=[], inv_lines=set())
        self.st = st
        hs = os_hooks(uc, os_, st, 0x40C00000, 0x40F00000, lambda: [(b0, pl.size) for b0, pl in planes_fn().items()])

        def set_flg(uc_, a, s, u):
            if self.cur != "L":
                self.errors.append(f"set_flg aus {self.cur}")
            fid = struct.unpack("<I", bytes(uc_.mem_read(R(0) + 4, 4)))[0]
            self.flags[fid] = self.flags.get(fid, 0) | R(1)
            uc_.reg_write(UC_ARM_REG_R0, 1)

        def clr_flg(uc_, a, s, u):
            fid = struct.unpack("<I", bytes(uc_.mem_read(R(0) + 4, 4)))[0]
            self.flags[fid] = self.flags.get(fid, 0) & ~R(1)
            uc_.reg_write(UC_ARM_REG_R0, 1)

        def wai_flg(uc_, a, s, u):
            fid = struct.unpack("<I", bytes(uc_.mem_read(R(0) + 4, 4)))[0]
            if self.cur != "T" or R(3) != M32:
                self.errors.append(f"wai_flg aus {self.cur} tmo {R(3):#x}")
            if self.rnd.random() < self.kerr:              # E_RLWAI/E_TMOUT: Wrapper liefert 0
                self.kerr_wai = getattr(self, "kerr_wai", 0) + 1
                uc_.reg_write(UC_ARM_REG_R0, 0)
            elif self.flags.get(fid, 0) & R(1):
                uc_.mem_write(R(2), struct.pack("<I", self.flags[fid]))
                uc_.reg_write(UC_ARM_REG_R0, 1)
            else:
                self.block = ("wai", [R(i) for i in range(4)] + [uc_.reg_read(UC_ARM_REG_LR)], fid)
                uc_.emu_stop()

        def dly(uc_, a, s, u):
            if self.cur == "L" and self.rnd.random() < self.kerr:   # E_CTX/E_RLWAI: sofort zurueck, Wrapper -> 0
                self.kerr_dly = getattr(self, "kerr_dly", 0) + 1
                uc_.reg_write(UC_ARM_REG_R0, 0)
                return
            self.block = ("dly", [R(i) for i in range(4)] + [uc_.reg_read(UC_ARM_REG_LR)], R(0))
            uc_.emu_stop()

        def chg_pri(uc_, a, s, u):
            if self.cur != "L":
                self.errors.append(f"chg_pri aus {self.cur}")
            self.chg_calls = getattr(self, "chg_calls", 0) + 1
            if self.chg_fail:
                uc_.reg_write(UC_ARM_REG_R0, 0)
                return
            self.tprio = R(1)
            self.boosts = getattr(self, "boosts", 0) + 1
            uc_.reg_write(UC_ARM_REG_R0, 1)

        def rst_pri(uc_, a, s, u):
            if self.cur != "L" or struct.unpack("<I", bytes(uc_.mem_read(R(0) + 8, 4)))[0] != TASK_PRIO:
                self.errors.append("rst_pri: falscher Task/Prio")
            self.tprio = TASK_PRIO
            uc_.reg_write(UC_ARM_REG_R0, 1)

        for addr, fn in ((FW_SET_FLG, set_flg), (FW_CLR_FLG, clr_flg), (FW_WAI_FLG, wai_flg), (FW_DLY, dly),
                         (FW_CHG_PRI, chg_pri), (FW_RST_PRI, rst_pri)):
            hs.append(uc.hook_add(UC_HOOK_CODE, fn, begin=addr, end=addr))

        def h_read(uc_, acc, a, n, v, u):
            for f0, f1 in self.freed:
                if f0 <= a < f1:
                    if self.cur == "T" and self.stale_T:   # nach Quiesce-Zeitueberschreitung: erlaubt, gezaehlt
                        self.stale_reads += 1
                        return
                    self.reads_freed += 1
                    self.errors.append(f"{self.cur} liest freigegebenen Puffer {a:#x}")
                    return

        def h_write(uc_, acc, a, n, v, u):
            c = self.cur
            if c in self.stack_min and {"T": TSTK_LO, "P": STK_LO, "L": LSTK_LO}[c] <= a < \
                    {"T": TSTK_SP, "P": STK_SP, "L": LSTK_SP}[c] + 0x100:
                self.stack_min[c] = min(self.stack_min[c], a)
                return
            b = blk_fn()
            L = L_LVS
            if b and b <= a < b + BLK_SIZE:
                o = a - b
                rng = {"T": TRK_RANGE, "L": LV_RANGE, "P": P_RANGE}[c]
                if not any(r0 <= o < r1 for r0, r1 in rng):
                    self.errors.append(f"{c} schreibt fremdes Blockwort +{o:#x}")
                return
            if c == "T":
                if a == L + 0x835A and n == 2:
                    self.emits.append(a)
                    if self.stale_T:
                        self.errors.append("Tracker schreibt Ausgabe aus altem Frame (nach Quiesce-Zeitueberschreitung)")
                    if self.half_rect:
                        self.errors.append("Tracker schreibt Ausgabe bei halb geschriebenem Rechteck")
                    if self.last_done_fid != self.anchor_fid:
                        self.errors.append(f"Tracker-Punkt nach Gesichtswechsel ohne Anker "
                                           f"({self.last_done_fid:#x} != {self.anchor_fid})")
                if a in (L + 0x835A, L + 0x835C) and n == 2:
                    if struct.unpack("<I", bytes(uc_.mem_read(b + B_FBUSY, 4)))[0]:
                        self.errors.append("Tracker schreibt Ausgabe waehrend der Producer laeuft")
                    if a == L + 0x835A:
                        self.rect_at_write = rect_fn()
                    return
                self.errors.append(f"Tracker schreibt {a:#x}")
            elif c == "L":
                if a in (L + 0x9b10, L + 0x9b14):
                    return
                self.errors.append(f"LV-Stub schreibt {a:#x}")
            elif c == "P":
                if a == L + 0x835A:
                    self.rect_at_write = rect_fn()
        hs += [uc.hook_add(UC_HOOK_MEM_READ, h_read, begin=A_FB, end=A_FB + 0x02000000),
               uc.hook_add(UC_HOOK_MEM_WRITE, h_write)]
        self.hs = hs

    def uninstall(self):
        for h in self.hs:
            self.uc.hook_del(h)


def emu_call(emu, entry, regs, sp, stop, count=50_000_000):
    from unicorn.arm_const import UC_ARM_REG_R0, UC_ARM_REG_SP, UC_ARM_REG_LR, UC_ARM_REG_PC
    uc = emu.uc
    for i, v in enumerate(regs):
        uc.reg_write(UC_ARM_REG_R0 + i, v & M32)
    uc.reg_write(UC_ARM_REG_SP, sp)
    uc.reg_write(UC_ARM_REG_LR, stop)
    uc.emu_start(entry, stop, count=count)
    return uc.reg_read(UC_ARM_REG_PC)


def selftest_hooks(res):
    """CAVEH / CAVEQ: Registervertrag, Original-Wirkung (Ring +1 bzw. Original-push), fd3_frame/fd3_quiesce-Wirkung."""
    from unicorn import UC_HOOK_CODE
    from unicorn.arm_const import UC_ARM_REG_R0, UC_ARM_REG_SP, UC_ARM_REG_LR, UC_ARM_REG_PC
    emu = Emu(res, "FD3CT")
    uc = emu.uc
    rnd = random.Random(3)
    L = L_LVS
    n = 0
    for case in range(200):
        m = Mem()
        m.add(L, 0xE000); m.add(HEAP, 0x1000)
        blk = HEAP
        mode = case % 4                                # 0 kein Block, 1 Block ohne Task, 2 Task gestartet, 3 Muell-Zeiger
        if mode:
            m.wr(L + OFF_PTR, 4, blk if mode < 3 else rnd.getrandbits(32))
            m.wr(L + OFF_PCHK, 4, blk ^ PTR_MAGIC if mode < 3 else rnd.getrandbits(32))
            for o, v in ((0, BLK_MAGIC), (4, blk), (8, BLK_SIZE), (B_TSTATE, 3 if mode == 2 else 1), (B_FLG + 4, 0x33),
                         (B_FSEQ, rnd.getrandbits(32)), (B_TBUSY, 0)):
                m.wr(blk + o, 4, v)
        i0 = rnd.randrange(4)
        m.wr(L + 0x9b10, 4, i0)
        emu.load_mem(m)
        regs = [rnd.getrandbits(32) for _ in range(13)]
        regs[0] = regs[4] = L
        calls = []
        h = uc.hook_add(UC_HOOK_CODE, lambda u_, a, s, d: calls.append((u_.reg_read(UC_ARM_REG_R0),
                        u_.reg_read(UC_ARM_REG_R0 + 1))), begin=FW_SET_FLG, end=FW_SET_FLG)
        uc.ctl_remove_cache(ROM_BASE, ROM_BASE + 0x1000000)
        pc = emu_call(emu, CAVE_H, regs, LSTK_SP, SENT)
        uc.hook_del(h)
        assert pc == SENT and uc.reg_read(UC_ARM_REG_SP) == LSTK_SP
        assert all(uc.reg_read(UC_ARM_REG_R0 + i) == regs[i] for i in range(4, 12)), "CAVEH r4-r11"
        assert emu.r32(L + 0x9b10) == (0 if i0 >= 3 else i0 + 1), "Ring-Inkrement (Original)"
        if mode == 2:
            assert calls == [(blk + B_FLG, 1)] and emu.r32(blk + B_RUN) == 1 and \
                emu.r32(blk + B_FSEQ) == (m.r32(blk + B_FSEQ) + 1) & M32
        else:
            assert not calls
        # CAVEQ: Eintritt wie FUN_0266510c, Stopp an 0x02665110 -> push muss dem Original entsprechen
        emu.load_mem(m)
        uc.ctl_remove_cache(ROM_BASE, ROM_BASE + 0x1000000)
        regs = [rnd.getrandbits(32) for _ in range(13)]
        regs[0] = L
        lr0 = 0x02674348
        for i, v in enumerate(regs):
            uc.reg_write(UC_ARM_REG_R0 + i, v)
        uc.reg_write(UC_ARM_REG_SP, LSTK_SP)
        uc.reg_write(UC_ARM_REG_LR, lr0)
        uc.emu_start(HOOK_FREE, FREE_CONT, count=100000)
        assert uc.reg_read(UC_ARM_REG_PC) == FREE_CONT
        assert [uc.reg_read(UC_ARM_REG_R0 + i) for i in range(13)] == regs and uc.reg_read(UC_ARM_REG_LR) == lr0
        assert uc.reg_read(UC_ARM_REG_SP) == LSTK_SP - 32
        assert bytes(uc.mem_read(LSTK_SP - 32, 32)) == struct.pack("<8I", *regs[4:11], lr0), "Original-push"
        if mode in (1, 2):
            assert emu.r32(blk + B_RUN) == 0
        n += 1
    return f"CAVEH/CAVEQ: {n} Faelle (kein Block / ohne Task / Task / Muell-Zeiger): Register, Ring-Inkrement, " \
           f"Original-push, run/fseq/set_flg wie erwartet"


class SimOS(OS):
    def __init__(self, sim):
        super().__init__([])
        self.sim = sim

    def get_otm(self):
        return 0, self.sim.now // self.sim.IPM


FD_REGIONS = [(A_FDS, 0x100), (A_RAW, 16 * 0x60), (A_FDLS, 0x30), (A_P, 0x110)]
LVS_FD_FIELDS = [(0x9DD4, 16 * 0x3C), (0x8352, 8), (0x8F70, 0x10), (0x9740, 4), (0x94e0, 4), (0x94ee, 2), (0x9d7c, 1),
                 (0x9ba4, 4), (0x9d80, 1), (0xd262, 2)]


def run_tracker_sim(emu, res, seed, n_frames, stops, preempt=True, exact=False, face=800, adv=0.0, hog=False,
                    chg_fail=False, kerr=0.0, faceswitch=0.0, partial=0.0, same_addr=False, miss=0.0):
    """Mehrtask-Simulation 1.54. exact=True: keine Verdraengung innerhalb von Schritten, Tracker-Schritte bitgenau
    gegen ref_trk_step. Rueckgabe Statistik."""
    import numpy as np
    from unicorn.arm_const import UC_ARM_REG_R0, UC_ARM_REG_SP, UC_ARM_REG_LR, UC_ARM_REG_PC
    uc = emu.uc
    rnd = random.Random(seed)
    nr = np.random.default_rng(seed)
    sim = Sim(emu, rnd)
    sim.chg_fail, sim.kerr = chg_fail, kerr
    hog_until = [0]
    sim.IPM = 200_000                             # Instruktionen je ms (Modell ~400 MHz, CPI ~2)
    sim.now = 0
    L = L_LVS
    scn = FScene(rnd, nr, geom=e2.GEOMS[0], iod_fd=18, face=face, jit=0.03)
    scn.mid = [scn.fg["fdW"] / 2, scn.fg["fdH"] / 2]
    scn.set_box()
    b0 = scn.build([0] * 6, [0] * 4, [0] * 3)
    mem = b0["mem"]
    e2.caller_frame(mem, scn.g)
    mem.wr(L + 0x835A, 2, 0); mem.wr(L + 0x835C, 2, 0)
    uc.ctl_remove_cache(ROM_BASE, ROM_BASE + 0x1000000)
    emu.load_mem(mem)
    gen = [0]
    bufs = {}

    def alloc():
        base = A_FB + 0x400000 * (4 * (gen[0] % 2 if not same_addr else 0))   # abwechselnd bzw. gleiche Adresse
        gen[0] += 1
        bufs.clear()
        pl = scn.render()
        for k in range(4):
            a = base + 0x400000 * k
            bufs[a] = pl.copy()
            uc.mem_write(a, pl.tobytes())
            emu.w32(L + 0x9b00 + 4 * k, a)
            sim.freed = [(f0, f1) for f0, f1 in sim.freed if not (f0 <= a < f1)]
        emu.w32(L + 0x9b10, 2); emu.w32(L + 0x9b14, 0)            # Start 0x02672d18
    alloc()
    blk_fn = lambda: emu.r32(L + OFF_PTR) if emu.r32(L + OFF_PCHK) == emu.r32(L + OFF_PTR) ^ PTR_MAGIC else 0
    rect_fn = lambda: tuple(emu.r16(L + o) for o in (0x8352, 0x8354, 0x8356, 0x8358))
    os_ = SimOS(sim)
    sim.install(blk_fn, lambda: dict(bufs), rect_fn, os_)
    for lo, hi in ((TSTK_LO, TSTK_SP), (STK_LO + 0xF0000, STK_SP), (LSTK_LO, LSTK_SP)):
        uc.mem_write(lo, b"\xA5" * (hi - lo))
    e2.caller_frame(mem, scn.g)
    uc.mem_write(STK_SP, bytes(mem.reg[STK_LO][STK_SP - STK_LO:STK_SP - STK_LO + 0x48]))
    tasks = dict(T=None, P=None, L=None)          # gespeicherte Kontexte
    blocked = dict(T=None, P=None, L=None)
    jobs_L, p_pending = [], [False]
    lv = dict(running=True, stopping=False)
    FP = int(16.7 * sim.IPM)
    t_frame, t_fd = FP, FP
    stop_at = sorted(stops)
    stats = dict(frames=0, fd=0, steps=0, emits=0, reader_bad=0, stops=0, starts=0, qwait=0, preempt_T=0, preempt_P=0,
                 tstates=set(), tdiag=None, tstep_max=0, timeouts=0, switches=0, partials=0)
    p_fid = [None]
    exact_ok = [0]
    resume_dly = {}
    t_acc = [0]

    def start_ctx(name, entry, regs, sp, stop):
        for i, v in enumerate(regs):
            uc.reg_write(UC_ARM_REG_R0 + i, v & M32)
        uc.reg_write(UC_ARM_REG_SP, sp)
        uc.reg_write(UC_ARM_REG_LR, stop)
        uc.reg_write(UC_ARM_REG_PC, entry)
        tasks[name] = (uc.context_save(), stop)

    def run_task(name, budget):
        ctx, stop = tasks[name]
        uc.context_restore(ctx)
        if resume_dly.pop(name, False):                # dly_tsk abgelaufen: Rueckkehr mit E_OK-Wrapperwert 1
            uc.reg_write(UC_ARM_REG_R0, 1)
            uc.reg_write(UC_ARM_REG_PC, uc.reg_read(UC_ARM_REG_LR))
        sim.cur = name
        sim.block = None
        pc0 = uc.reg_read(UC_ARM_REG_PC)
        n0 = sim.now
        cnt = [0]
        from unicorn import UC_HOOK_BLOCK
        h = uc.hook_add(UC_HOOK_BLOCK, lambda u_, a, s, d: cnt.__setitem__(0, cnt[0] + s // 4))
        try:
            uc.emu_start(pc0, stop, count=max(1, budget))
        finally:
            uc.hook_del(h)
        sim.now += cnt[0]
        sim.ins[name] += cnt[0]
        pc = uc.reg_read(UC_ARM_REG_PC)
        if sim.block:                              # blockierender Aufruf: bei Wiederaufnahme erneut ausfuehren
            kind, regs, arg = sim.block
            for i in range(4):
                uc.reg_write(UC_ARM_REG_R0 + i, regs[i])
            uc.reg_write(UC_ARM_REG_LR, regs[4])
            uc.reg_write(UC_ARM_REG_PC, FW_WAI_FLG if kind == "wai" else FW_DLY)
            blocked[name] = (kind, arg, sim.now)
            tasks[name] = (uc.context_save(), stop)
            return "blocked"
        if pc == stop:
            tasks[name] = None
            return "done"
        tasks[name] = (uc.context_save(), stop)
        return "preempted"

    def ready(name):
        if tasks[name] is None:
            return False
        bl = blocked[name]
        if bl is None:
            return True
        kind, arg, t0 = bl
        if kind == "wai":
            ok = bool(sim.flags.get(arg, 0) & 1)
        else:
            ok = sim.now >= t0 + arg * sim.IPM
            if ok:
                resume_dly[name] = True
                if name == "L":
                    stats["qwait"] += 1
        if ok:
            blocked[name] = None
        return ok

    def write_fd_fields():
        if faceswitch and rnd.random() < faceswitch:      # anderes Gesicht / anderer Hauptindex, meist unbestaetigt
            scn.fid = rnd.getrandbits(16)
            scn.face_idx = rnd.choice((802, 804, 805, 806))
            scn.blank_face = rnd.random() < 0.7
            scn.midx = rnd.randrange(3)
            scn.cnt = max(scn.cnt, scn.midx + 1)
            stats["switches"] += 1
        if miss:                                          # AHFD-Box grob daneben -> eye_locate bestaetigt meist nicht
            scn.bjit = 0.45 if rnd.random() < miss else 0.03
            scn.set_box()
        bb = scn.build([0] * 6, [0] * 4, [0] * 3)
        mm = bb["mem"]
        for a, n in FD_REGIONS:
            uc.mem_write(a, bytes(mm.reg[a][:n]))
        if partial and rnd.random() < partial and tasks["T"] is not None and blk_fn():
            # FUN_026639a0 halb geschrieben (neues X/Y, alte W/H), Tracker verdraengt den FDS-Task genau hier
            uc.mem_write(L + 0x8352, bytes(mm.reg[L][0x8352:0x8356]))
            sim.half_rect = True
            stats["partials"] += 1
            sim.flags[emu.r32(blk_fn() + B_FLG + 4)] = 1
            if ready("T"):
                run_task("T", 50_000_000)
            sim.half_rect = False
        for o, n in LVS_FD_FIELDS:
            uc.mem_write(L + o, bytes(mm.reg[L][o:o + n]))
        regs = e2.init_regs(dict(g=scn.g, midx=scn.midx), rnd)
        p_fid[0] = (scn.fid, emu.r32(blk_fn() + B_MSEQ) if blk_fn() else None)
        start_ctx("P", s12.HOOK_EYE, regs, STK_SP, EYE_RET)

    def frame_dma():
        i = emu.r32(L + 0x9b10)
        nxt = (i + 1) & 3
        a = emu.r32(L + 0x9b00 + 4 * nxt)
        scn.step_motion(0.25)
        pl = scn.render()
        if a in bufs:
            bufs[a][:] = pl
            uc.mem_write(a, pl.tobytes())
        emu.w32(L + 0x9b14, (emu.r32(L + 0x9b14) + 1) & 3)

    def reader_check():
        A, B = emu.r16(L + 0x835A), emu.r16(L + 0x835C)
        if lv.get("lost") and s12.eye_unpack(A, B) is not None:
            sim.errors.append("Augenpunkt nach Gesichtsverlust wiederbelebt")
        if (A, B) == (0, 0) or lv.get("lost"):
            return
        pt = s12.eye_unpack(A, B)
        if pt is None:                               # ungueltig (z.B. zerrissenes Loeschen) -> Leser verwirft
            stats["reader_invalid"] = stats.get("reader_invalid", 0) + 1
            return
        R = sim.rect_at_write
        if R is None or not (R[0] <= pt[0] <= R[0] + R[2] and R[1] <= pt[1] <= R[1] + R[3]):
            stats["reader_bad"] += 1
            sim.errors.append(f"Leser: A/B {A:#x}/{B:#x} ungueltig oder ausserhalb {R}")

    guard = 0
    while stats["frames"] < n_frames and guard < 100000:
        guard += 1
        # Ereignisse
        if sim.now >= t_frame:
            t_frame += FP + (rnd.randrange(-FP // 10, FP // 10) if preempt else 0)
            if lv["running"] and not lv["stopping"]:
                jobs_L.append("frame")
            if stop_at and stats["frames"] >= stop_at[0]:
                stop_at.pop(0)
                jobs_L.append("stop")
        if sim.now >= t_fd:
            t_fd += FP * rnd.choice((2, 3, 4)) + (rnd.randrange(0, FP) if preempt else 0)
            if lv["running"] and not lv["stopping"] and tasks["P"] is None:
                if rnd.random() < 0.15:                 # kein Gesicht: FUN_026639a0 + CAVE5 loeschen Eintrag 0/A/B
                    uc.mem_write(L + 0x8350, b"\0")
                    uc.mem_write(L + 0x835A, b"\0\0")
                    if rnd.random() < 0.5:                # zerrissen: B bleibt (Verdraengung zwischen den strh)
                        uc.mem_write(L + 0x835C, b"\0\0")
                    lv["lost"] = True
                    stats["lost"] = stats.get("lost", 0) + 1
                else:
                    uc.mem_write(L + 0x8350, b"\1")
                    lv["lost"] = False
                    write_fd_fields()
                    stats["fd"] += 1
        # L-Task
        if tasks["L"] is None and jobs_L:
            j = jobs_L.pop(0)
            if j == "frame":
                frame_dma()
                start_ctx("L", HOOK_FRM, [L, 0, 0, 0, L] + [0] * 8, LSTK_SP, HOOK_FRM + 4)
                tasks["Ljob"] = "frame"
            elif j == "stop":
                lv["stopping"] = True
                jobs_L.insert(0, "stop2")
            elif j == "stop2":
                if tasks["P"] is not None:               # FDS-Stop wartet auf den FDS-Task (Firmware 0x027534ac)
                    jobs_L.insert(0, "stop2")
                else:
                    start_ctx("L", HOOK_FREE, [L] + [0] * 12, LSTK_SP, FREE_CONT)
                    tasks["Ljob"] = "free"
                    if hog and blk_fn() and emu.r32(blk_fn() + B_TBUSY):
                        # Task mittlerer Prioritaet rechnet 1,5 s, waehrend der Tracker mitten im Schritt steht
                        hog_until[0] = sim.now + 1500 * sim.IPM
            elif j == "start":
                start_ctx("L", HOOK_FREE, [L] + [0] * 12, LSTK_SP, FREE_CONT)   # FUN_026728c8 gibt zuerst frei
                tasks["Ljob"] = "alloc"
        nxt = min(t_frame, t_fd)
        budget = max(1, nxt - sim.now)
        if exact:
            budget = 50_000_000
        if tasks["L"] is not None and ready("L"):
            r = run_task("L", budget)
            if r == "done":
                j = tasks.get("Ljob")
                if j == "frame":
                    stats["frames"] += 1
                    reader_check()
                elif j == "free":
                    b = blk_fn()
                    if b and emu.r32(b + B_TBUSY):
                        if emu.r32(b + B_QTO) > stats["timeouts"]:      # Quiesce-Zeitueberschreitung (gewollt)
                            stats["timeouts"] = emu.r32(b + B_QTO)
                            sim.stale_T = True
                        else:
                            sim.errors.append("Freigabe trotz laufendem Tracker-Schritt")
                    for a in list(bufs):
                        sim.freed.append((a, a + bufs[a].size))
                        emu.w32(L + 0x9b00 + 4 * ((a - A_FB) // 0x400000 % 4), 0)
                    bufs.clear()
                    lv.update(running=False, stopping=False)
                    stats["stops"] += 1
                    jobs_L.append("start")
                elif j == "alloc":
                    alloc()
                    lv.update(running=True)
                    stats["starts"] += 1
            continue
        if tasks["T"] is None:
            b = blk_fn()
            if b and emu.r32(b + B_TSTATE) == 3:
                start_ctx("T", 0x0270C1DC, [b + B_TOBJ] + [0] * 12, TSTK_SP, SENT)
        t_ready = tasks["T"] is not None and ready("T")
        if sim.now < hog_until[0] and not (t_ready and sim.tprio < 0x10):
            # Task mittlerer Prioritaet (0x10) belegt die CPU; nur LV (Weckzeit) und ein angehobener Tracker kommen dran
            wake = nxt
            if tasks["L"] is not None and blocked["L"] and blocked["L"][0] == "dly":
                wake = min(wake, blocked["L"][2] + blocked["L"][1] * sim.IPM)
            sim.now = max(sim.now + 1, min(hog_until[0], wake))
            continue
        if t_ready:
            if adv and tasks.get("Tfresh") and rnd.random() < adv:
                # LV-Ereignis mitten im Tracker-Schritt (Frame, mit Wahrscheinlichkeit auch LV-Stop)
                if tasks["P"] is None and rnd.random() < 0.5:
                    stop_at.insert(0, stats["frames"])
                    t_frame = min(t_frame, sim.now + rnd.randrange(100, 60_000))    # Stop sicher mitten im Schritt
                else:
                    t_frame = min(t_frame, sim.now + rnd.randrange(100, 160_000))
                budget = max(1, min(t_frame, t_fd) - sim.now)
            tasks["Tfresh"] = False
            snap = None
            b = blk_fn()
            if exact and b:
                snap = Mem()
                for base, d in mem.reg.items():
                    if base != STK_LO:
                        snap.reg[base] = bytearray(uc.mem_read(base, len(d)))
                t_before = sim.now
                planes_now = {a: pl.copy() for a, pl in bufs.items()}
            i0 = sim.ins["T"]
            r = run_task("T", budget)
            t_acc[0] += sim.ins["T"] - i0
            if r == "blocked":
                stats["tstep_max"] = max(stats["tstep_max"], t_acc[0])
                t_acc[0] = 0
            if snap is not None and r == "blocked" and snap.r32(b + B_RUN):
                info = {}
                ref_trk_step(snap, b, OS([(0, t_before // sim.IPM)] * 4), planes_now, info)
                got = bytes(uc.mem_read(b + B_TBUSY + 4, 0x378 - B_TBUSY - 4)) + bytes(uc.mem_read(b + B_TPCNT, 12))
                exp = bytes(snap.reg_bytes(b + B_TBUSY + 4, 0x378 - B_TBUSY - 4)) + bytes(snap.reg_bytes(b + B_TPCNT, 12))
                gab = (emu.r16(L + 0x835A), emu.r16(L + 0x835C))
                eab = (snap.r16(L + 0x835A), snap.r16(L + 0x835C))
                if got != exp or gab != eab:
                    k = next(i for i in range(len(got)) if got[i] != exp[i]) if got != exp else -1
                    sim.errors.append(f"Tracker != Referenz (Block +{B_TBUSY + 4 + k:#x}, A/B {gab} {eab}, {info})")
                else:
                    exact_ok[0] += 1
                    stats["tstates"].add(info.get("st"))
                    stats["emits"] += "emit" in info
            if r == "preempted":
                stats["preempt_T"] += 1
            if r == "blocked":
                stats["steps"] += 1
                tasks["Tfresh"] = True
                if blocked["T"] and blocked["T"][0] == "wai":
                    sim.stale_T = False
            if r == "done":
                sim.errors.append("Tracker-Task beendet sich")
            continue
        if tasks["P"] is not None and ready("P"):
            if adv and rnd.random() < adv * 0.2:
                t_frame = min(t_frame, sim.now + rnd.randrange(100, 1_200_000))
                budget = max(1, min(t_frame, t_fd) - sim.now)
            r = run_task("P", budget)
            if r == "preempted":
                stats["preempt_P"] += 1
            if r == "done":
                sim.last_done_fid = p_fid[0][0]
                b = blk_fn()
                ms = emu.r32(b + B_MSEQ) if b else None
                if ms is not None and not ms & 1 and ms != p_fid[0][1]:
                    sim.anchor_fid = p_fid[0][0]
            continue
        sim.now = max(sim.now + 1, nxt)            # Leerlauf
    if guard >= 100000:
        sim.errors.append(f"Simulation haengt: tasks {[(k, v is not None) for k, v in tasks.items() if k in 'TPL']} "
                          f"blocked {blocked} jobs {jobs_L[:5]} lv {lv} now {sim.now} t_frame {t_frame} t_fd {t_fd}")
    b = blk_fn()
    if b:
        t1 = emu.r32(b + B_T1)
        stats["tdiag"] = (t1 & 0xFF, (t1 >> 8) & 0xFF, chr((t1 >> 16) & 0xFF) if 0x41 <= (t1 >> 16) & 0xFF <= 0x5A else "?")
        stats["qto"] = emu.r32(b + B_QTO)
        stats["tstate"] = emu.r32(b + B_TSTATE)
    stk = {}
    for name, lo, hi in (("T", TSTK_LO, TSTK_SP), ("P", STK_LO + 0xF0000, STK_SP), ("L", LSTK_LO, LSTK_SP)):
        d = bytes(uc.mem_read(lo, hi - lo))
        k = 0
        while k < len(d) and d[k] == 0xA5:
            k += 1
        stk[name] = hi - lo - k
    stats["stack"] = stk
    stats["errors"] = sim.errors
    stats["reads_freed"] = sim.reads_freed
    stats["exact"] = exact_ok[0]
    stats["stale_reads"] = sim.stale_reads
    stats["boosts"] = getattr(sim, "boosts", 0)
    stats["busy_quiesce"] = getattr(sim, "chg_calls", 0)
    stats["kerr"] = getattr(sim, "kerr_wai", 0) + getattr(sim, "kerr_dly", 0)
    stats["qerr"] = emu.r32(b + B_QERR) if b else 0
    stats["emits_T"] = len(sim.emits)
    sim.uninstall()
    return stats


_INFO_SYM = {}


def info_sym():
    return _INFO_SYM


def selftest_tracker(emu, res, quick):
    """(e) 1.54: (e1) Tracker-Schritte bitgenau gegen ref_trk_step (ohne Verdraengung, mit LV-Stop/-Start);
    (e2) Mehrtask-Simulation mit Verdraengung an beliebiger Instruktion, LV-Stop/-Start inkl. Freigabe."""
    out = []
    tmax = 0
    n_ex, tot = 0, dict(frames=0, steps=0, stops=0, preempt_T=0, preempt_P=0, qwait=0, emits_T=0, fd=0, lost=0,
                        reader_invalid=0)
    stk = dict(T=0, P=0, L=0)
    for seed, face in ((1, 800), (2, 801), (3, 803)) if not quick else ((1, 800),):
        st = run_tracker_sim(emu, res, seed, 40 if not quick else 20, [12, 25], preempt=False, exact=True, face=face)
        assert not st["errors"] and st["reads_freed"] == 0, st["errors"][:4]
        assert st["exact"] >= (20 if not quick else 8), st
        n_ex += st["exact"]
        tmax = max(tmax, st["tstep_max"])
        for k in stk:
            stk[k] = max(stk[k], st["stack"][k])
    out.append(f"(e1) Tracker: {n_ex} Schritte bitgleich ref_trk_step (Host-C eye_track_step + Python-Glue), "
               f"inkl. LV-Stop/-Start")
    variants = [dict(), dict(faceswitch=0.35, partial=0.3), dict(hog=True, adv=1.0), dict(hog=True, chg_fail=True, adv=1.0),
                dict(hog=True, chg_fail=True, same_addr=True, adv=1.0), dict(kerr=0.05, faceswitch=0.2),
                dict(same_addr=True, partial=0.3), dict(faceswitch=0.5)]
    runs = len(variants) if quick else 3 * len(variants)
    vt = {}
    for seed in range(runs):
        var = variants[seed % len(variants)]
        kw = dict(dict(adv=0.5), **var)
        st = run_tracker_sim(emu, res, 100 + seed, 60 if quick else 90, [15, 30, 31, 45, 70], preempt=True,
                             exact=False, face=800 + seed % 4, **kw)
        assert not st["errors"] and st["reader_bad"] == 0, (seed, var, st["errors"][:4])
        assert st["tstate"] == 3
        if var.get("hog") and not var.get("chg_fail"):
            assert st["timeouts"] == 0, (var, st["timeouts"])
        if not var.get("hog") and not var.get("kerr"):
            assert st["reads_freed"] == 0 and st["timeouts"] == 0, (var, st)
        key = "+".join(sorted(k for k in var if k != "adv")) or "basis"
        a = vt.setdefault(key, dict(runs=0, timeouts=0, stale_reads=0, boosts=0, switches=0, partials=0, kerr=0))
        a["runs"] += 1
        for k in ("timeouts", "stale_reads", "boosts", "switches", "partials", "kerr"):
            a[k] += st.get(k, 0)
        for k in tot:
            tot[k] += st.get(k, 0)
        for k in stk:
            stk[k] = max(stk[k], st["stack"][k])
    assert sum(a["timeouts"] for k, a in vt.items() if "chg_fail" in k) > 0, "Timeout-Zweig nie durchlaufen"
    # Anhebung + Ruecksetzen muss vorkommen; unter Last (hog) ist sie zufallsabhaengig und wird nur berichtet
    assert quick or sum(a["boosts"] for a in vt.values()) > 0, "Prioritaetsanhebung nie durchlaufen"
    out.append(f"(e2) Mehrtask-Simulation {runs} Laeufe: {tot['frames']} LV-Frames, {tot['fd']} FD-Ergebnisse, "
               f"{tot['steps']} Tracker-Schritte, {tot['stops']} LV-Stops/-Starts mit Freigabe, Tracker mitten im "
               f"Schritt verdraengt {tot['preempt_T']}x, Producer verdraengt {tot['preempt_P']}x, Quiesce wartete "
               f"{tot['qwait']}x; Gesichtsverlust (CAVE5, auch zerrissen) {tot['lost']}x, nie wiederbelebt; gueltige "
               f"Lesewerte stets im Rechteck ihres Schreibzeitpunkts (ungueltige verworfen: {tot['reader_invalid']}), "
               f"Tracker-Ausgaben {tot['emits_T']} (nie bei laufendem Producer, nie bei halb geschriebenem Rechteck, nie "
               f"nach Gesichtswechsel ohne Anker, nie aus altem Frame nach Zeitueberschreitung), Blockwoerter nur vom "
               f"Eigentuemer-Task geschrieben")
    for k, a in vt.items():
        out.append(f"     {k}: {a}")
    # Vergleich Altersgrenze alt (2 Producer-Laeufe) gegen neu (AGE_MS) bei identischen Szenarien
    code_old, _m, sym_old, _c = build_c(1, age=(0, 2))
    res_old = dict(res, FD3CT=(FD3C_ADDR, code_old, "alt"))
    cmp_ = {}
    for label, rr, sym in (("alt (2 Laeufe)", res_old, sym_old), (f"neu ({AGE_MS} ms)", res, info_sym())):
        saved = dict(_SYM)
        _SYM.update(sym)
        em = Emu(rr, "FD3CT")
        e = st_ = nconf = 0
        for seed in range(4 if quick else 8):
            var = (dict(miss=0.6), dict(miss=0.6, faceswitch=0.35))[seed % 2]
            r_ = run_tracker_sim(em, rr, 300 + seed, 60 if quick else 90, [40], preempt=True, exact=False,
                                 face=800 + seed % 4, adv=0.3, **var)
            assert not r_["errors"], r_["errors"][:3]
            e += r_["emits_T"]; st_ += r_["steps"]; nconf += r_["fd"]
        _SYM.clear(); _SYM.update(saved)
        cmp_[label] = (e, st_, nconf)
    out.append("(e3) Altersgrenze, identische Szenarien: " + "; ".join(
        f"{k}: {e}/{n} Schritte mit Ausgabe = {e / max(n, 1):.0%}" for k, (e, n, c) in cmp_.items()) +
        " (60 % der FD-Ergebnisse mit grob falscher Box -> meist unbestaetigt)")
    out.append(f"(d) Tracker-Schritt max {tmax} Instruktionen (inkl. Warten/Flag/Glue) <= {LIM_INS_T}; Stack (Malmuster): "
               f"Tracker-Task {stk['T']} B (von {TASK_STACK}), FDS ab Hook {stk['P']} B, LV-Hooks {stk['L']} B")
    assert stk["T"] <= LIM_STACK_T and stk["P"] <= LIM_STACK and tmax <= LIM_INS_T
    return out


# ---------------------------------------------------------------------------
# 1.58: FD3CH (+ EYE2C4) mit Zeigern/Puffern/Block oberhalb 0x80000000 (notes/stage_fd3.md 16)
# ---------------------------------------------------------------------------
def selftest_hiram(res, quick):
    """FD3CH (DRAM_HI 0xC0000000, mit EYE2C4) gegen die Referenz (DRAM_HI 0xC0000000) in allen Adress-Layouts
    e2.LAYOUTS: Fehlerinjektion inkl. Spanne ueber 0xC0000000 ('Q' mit Stelle/Zeiger), Kette mit echten Gesichtern und
    Stoerungen (dort nie 'Q' -> jede Struktur auch genau bis 0xC0000000 akzeptiert), Worst Case; dazu FD3CH == FD3CD
    (zwei Emulatoren) bei Adressen < 0x80000000, Menue/Menuezeile mit Block oberhalb 0x80000000."""
    out = []
    with layout("LOW", True):
        out.append("  " + selftest_equiv(res, 3 if quick else 12, 5 if quick else 8, 358, pair=("FD3CD", "FD3CH")))
    for lay in ("LOW", "HA", "HE"):
        with layout(lay, True):
            out.append(f"  [{lay}, Block {HEAP0 or HEAP:#010x}] " + selftest_mline(res, "FD3CH", 300 if quick else 1500, 258))
            out.append(f"  [{lay}] " + selftest_menu(res, "FD3CH", 200 if quick else 600, 158))
    tot = 0
    for k, lay in enumerate(e2.HI_LAYOUTS):
        with layout(lay, True):
            emu = Emu(res, "FD3CH")
            if lay == "LOW":
                out.append("  " + selftest_alias_fd3(emu, 0))
            n, nc, seen = selftest_faults(emu, 0, 231 + k)
            r = selftest_chain(emu, 0, n_seq=2 if quick else 6, n_frames=4 if quick else 6, seed=241 + k)
            assert "Q" not in r["reasons"], f"{lay}: 'Q' ohne Zeigerfehler {r['reasons']}"
            assert set(r["reasons"]) & set("ACF"), f"{lay}: eye_locate nie erreicht {r['reasons']}"
            rows = selftest_worst(emu, 0, 251 + k) if lay in ("LOW", "HF", "HX") else []
            ins_w = max([x[3] for x in rows] + [r["ins_max"]])
            stk_w = max([x[4] for x in rows] + [r["stk"]])
            assert ins_w <= LIM_INS and stk_w <= LIM_STACK
            qs = "".join(f"{nm.split('-')[0]}:{''.join(sorted(seen[nm]))} " for nm in seen if "ueber DRAM_HI" in nm)
            out.append(f"  {lay}: fds {A_FDS:#010x} raw {A_RAW:#010x} fdls {A_FDLS:#010x} P {A_P:#010x} Puffer "
                       f"{A_FB:#010x} Block {HEAP0 or HEAP:#010x}: (c) {nc} Arten x3 = {n} == Referenz, Stellen "
                       f"{len(seen.get('_Stellen', ()))}/27; Spanne ueber "
                       f"0xC0000000 -> {qs.strip()}; (b) {r['frames']} Frames == Referenz, Gruende {r['reasons']}, "
                       f"ersetzt {r['subst']}; Insn max {ins_w}, Stack {stk_w} B")
            tot += n + r["frames"]
    return f"1.58 FD3CH/EYE2C4 (DRAM_HI 0xC0000000), {len(e2.HI_LAYOUTS)} Adress-Layouts, {tot} Producer-Laeufe == Referenz:\n" + \
        "\n".join(out)


# ---------------------------------------------------------------------------
# 1.60: FD3CF (erst kopieren, dann rechnen; notes/stage_fd3.md 17)
# ---------------------------------------------------------------------------
def selftest_cal(emu, seed=611):
    """Eichlauf (jedes 64. FD-Ergebnis): Emulator == Referenz (Bloecke je Fenster, min/EMA/max), Instruktionen je Block
    gemessen (zwischen zwei otm-Aufrufen), Uhr nach der Folge +1 ms je 3 otm-Aufrufe."""
    import numpy as np
    rnd = random.Random(seed)
    nr = np.random.default_rng(seed)
    L = L_LVS
    out = []
    for rep_ in range(3):
        scn = FScene(rnd, nr, geom=e2.GEOMS[0], iod_fd=18)
        b = scn.build([0] * 6, [0] * 4, [0] * 3)
        st, ref = run_case(emu, scn, b, [0] * 6, rnd, [(0, 1000)] * 16, 0)
        blk = ref["info"]["blk"]
        keep = (bytes(b["mem"].reg[HEAP]), blk)
        for k in range(2):                               # zwei Eichlaeufe hintereinander (erster / EMA)
            b = scn.build([0] * 6, [0] * 4, [0] * 3)
            b["mem"].reg[HEAP][:] = keep[0]
            b["mem"].wr(L + OFF_PTR, 4, blk); b["mem"].wr(L + OFF_PCHK, 4, blk ^ PTR_MAGIC)
            b["mem"].wr(blk + B_PCNT, 4, CAL_EVERY - 1)
            st, ref = run_case(emu, scn, b, [0] * 6, rnd, [(0, 2000 + 100 * k)] * 16, 0, os_kw=dict(tick=3 + k + rep_))
            cal = ref["info"].get("cal")
            assert cal, "Eichung lief nicht"
            nc, nm = cal
            d = [y - x for x, y in zip(st["otm_ins"], st["otm_ins"][1:])]
            dc = [x for x in d if 2048 <= x <= 2048 + 64]
            dm = [x for x in d if 1280 <= x <= 1280 + 64]
            assert len(dc) == nc and len(dm) == nm, (nc, nm, d[-40:])
            keep = (bytes(b["mem"].reg[HEAP]), blk)
            out.append((nc, nm, min(dc), max(dc), min(dm), max(dm), b["mem"].r16(blk + DGF_CAL),
                        [b["mem"].r32(blk + DGF_CALV + 4 * i) for i in range(6)]))
    return ("Eichung FD3CF: " + "; ".join(f"Bloecke CPU {o[0]} / Modell {o[1]}, Insn je Block CPU {o[2]}..{o[3]} "
                                          f"Modell {o[4]}..{o[5]}, dcal {o[6]}, cal {o[7]}" for o in out[:2]) +
            f" (+{len(out) - 2} weitere) == Referenz; Schleifenkoerper exakt {CAL_INS[0]}/{CAL_INS[1]} Insn + "
            f"Schleifen-/Aufruf-Rest {min(o[2] for o in out) - CAL_INS[0]}..{max(o[3] for o in out) - CAL_INS[0]} bzw. "
            f"{min(o[4] for o in out) - CAL_INS[1]}..{max(o[5] for o in out) - CAL_INS[1]} Insn")


def selftest_leak(emu, seed=621):
    """Nebenbefund 16.2 behoben: abgelehnter malloc-Block (Spanne ueber DRAM_HI) -> genau EIN malloc je Boot."""
    import numpy as np
    rnd = random.Random(seed)
    nr = np.random.default_rng(seed)
    L = L_LVS
    scn = FScene(rnd, nr, geom=e2.GEOMS[0], iod_fd=18)
    keep, calls = None, []
    q = e2.DRAM_HI - BLK_SIZE + 4
    for k in range(4):
        b = scn.build([0] * 6, [0] * 4, [0] * 3)
        if keep:
            b["mem"].wr(L + OFF_PTR, 4, keep[0]); b["mem"].wr(L + OFF_PCHK, 4, keep[1])
        st, ref = run_case(emu, scn, b, [0] * 6, rnd, [(0, 1000)] * 16, 0, os_kw=dict(heap=q))
        calls.append(sum(1 for x in st["oslog"] if x[0] == "malloc"))
        keep = (b["mem"].r32(L + OFF_PTR), b["mem"].r32(L + OFF_PCHK))
        assert keep == (q, q ^ REJ_MAGIC) and not ref["info"].get("blk")
    assert calls == [1, 0, 0, 0], calls
    # malloc == 0 (Pool leer) wird wiederholt, danach normaler Block
    keep, calls = None, []
    for k in range(3):
        b = scn.build([0] * 6, [0] * 4, [0] * 3)
        if keep:
            b["mem"].wr(L + OFF_PTR, 4, keep[0]); b["mem"].wr(L + OFF_PCHK, 4, keep[1])
            b["mem"].reg[HEAP][:] = keep[2]
        st, ref = run_case(emu, scn, b, [0] * 6, rnd, [(0, 1000)] * 16, 0, os_kw=dict(malloc_ok=k > 0))
        calls.append(sum(1 for x in st["oslog"] if x[0] == "malloc"))
        keep = (b["mem"].r32(L + OFF_PTR), b["mem"].r32(L + OFF_PCHK), bytes(b["mem"].reg[HEAP]))
    assert calls == [1, 1, 0], calls
    return (f"Leck-Schutz FD3CF: abgelehnter Block {q:#010x} -> Marke lvs+0x8364 = Zeiger ^ {REJ_MAGIC:#x}, malloc-Aufrufe "
            f"je Lauf [1, 0, 0, 0]; malloc == 0 -> Wiederholung, dann Block: [1, 1, 0]")


def selftest_fast(res, quick):
    """1.60 FD3CF gegen die Referenz (DRAM_HI 0xC0000000, Kopie + eye_fast, eye2 aus) in allen Adress-Layouts."""
    out = []
    tot, ins_all, stk_all = 0, [], 0
    for lay in ("LOW", "HA", "HE"):
        with layout(lay, True), fastcfg():
            out.append(f"  [{lay}, Block {HEAP0 or HEAP:#010x}] " + selftest_mline(res, "FD3CF", 1000 if quick else 2000, 268))
            out.append(f"  [{lay}] " + selftest_menu(res, "FD3CF", 200 if quick else 600, 168))
    lays = ("LOW", "HA", "HE", "HF", "HX") if quick else e2.HI_LAYOUTS
    for k, lay in enumerate(lays):
        with layout(lay, True), fastcfg():
            emu = Emu(res, "FD3CF")
            if lay == "LOW":
                out.append("  " + selftest_alias_fd3(emu, 0))
                out.append("  " + selftest_cal(emu))
                out.append("  " + selftest_leak(emu))
            n, nc, seen = selftest_faults(emu, 0, 631 + k)
            r = selftest_chain(emu, 0, n_seq=2 if quick else 6, n_frames=4 if quick else 8, seed=641 + k)
            assert "Q" not in r["reasons"], f"{lay}: 'Q' ohne Zeigerfehler {r['reasons']}"
            assert set(r["reasons"]) & set("ACF"), f"{lay}: Suche nie erreicht {r['reasons']}"
            rows = selftest_worst(emu, 0, 651 + k) if lay in ("LOW", "HF", "HX") else []
            ins_w = max([x[3] for x in rows] + [r["ins_max"]])
            stk_w = max([x[4] for x in rows] + [r["stk"]])
            assert ins_w <= LIM_INS_F and stk_w <= LIM_STACK, (ins_w, stk_w)
            ins_all += [x[3] for x in rows] + [r["ins_med"]]
            stk_all = max(stk_all, stk_w)
            fast_cases = {nm: "".join(sorted(v)) for nm, v in seen.items() if "nach der Kopie" in nm or "39 ms" in nm}
            out.append(f"  {lay}: Block {HEAP0 or HEAP:#010x}: (c) {nc} Arten x3 = {n} == Referenz, Stellen "
                       f"{len(seen.get('_Stellen', ()))}/27, neu {fast_cases}; (b) {r['frames']} Frames == Referenz, "
                       f"Gruende {r['reasons']}, ersetzt {r['subst']} (Fehler Median {r['err_fd3']:.3f} IOD, p90 "
                       f"{r['p90_fd3']:.3f}, < 0,10 {r['lt10']:.0%}; AHFD-Augenbox {r['err_ahfd']:.3f}); Insn max {ins_w} "
                       f"(Median Kette {r['ins_med']}), Stack {stk_w} B")
            if rows:
                out.append("    IOD_fd  Box  Grund  Insn     Stack Inval-Aufr. Zeilen  Bildlesen")
                out += [f"    {x[0]:6} {x[1]:5} {x[2]!s:5} {x[3]:8} {x[4]:5} {x[5]:7} {x[6]:7} {x[7]:7}" for x in rows]
            tot += n + r["frames"]
    return (f"1.60 FD3CF ({len(lays)} Adress-Layouts, {tot} Producer-Laeufe == Referenz), Worst Case {max(ins_all)} Insn "
            f"<= {LIM_INS_F}, Stack {stk_all} B <= {LIM_STACK}:\n" + "\n".join(out))


# ---------------------------------------------------------------------------
# --diff: Image-Diff gegen Stufe 48 bzw. 13r51
# ---------------------------------------------------------------------------
def image_diff(tag, base):
    a = (ROOT / f"build/fwdc230b_dec_{base}.bin").read_bytes()
    b = (ROOT / f"build/fwdc230b_dec_{tag}.bin").read_bytes()
    runs, i = [], 0
    while i < len(a):
        if a[i] != b[i]:
            j = i
            while j < len(a) and (a[j] != b[j] or (j + 1 < len(a) and a[j + 1] != b[j + 1])):
                j += 1
            if runs and ROM_BASE + i - runs[-1][1] <= 32:
                runs[-1] = (runs[-1][0], ROM_BASE + j)
            else:
                runs.append((ROM_BASE + i, ROM_BASE + j))
            i = j
        i += 1
    allowed = [(0x0200011C, 0x0200011D), (0x02000166, 0x02000168), (0x0202001C, 0x0202001D), (0x02020066, 0x02020068),
               (0x020001F0, 0x020001F4)]
    if not base.startswith("s13r"):
        allowed += [(s12.HOOK_EYE, s12.HOOK_EYE + 4), (HOOK_VER, HOOK_VER + 4), (HOOK_MEN, HOOK_MEN + 4),
                    (0x02AA8000, 0x02AA8C00),
                    (CAVE_E4E, CAVE_E4E + 0x800), (CAVE_V3, CAVE_V3 + 0x400), (FD3C_ADDR, FD3C_ADDR + 0x7000),
                    (FD3M_ADDR, FD3M_ADDR + SLOTS[FD3M_ADDR])]
        if tag.endswith("54"):
            allowed += [(HOOK_FRM, HOOK_FRM + 4), (HOOK_FREE, HOOK_FREE + 4), (CAVE_H, CAVE_H + 0x100),
                        (CAVE_Q, CAVE_Q + 0x100)]
    if tag == "s56" and base == "s52":                          # 1.56 vs 1.52: nur Version, Ausgleichswort, Blob
        allowed = allowed[:5] + [(FD3C_ADDR, FD3C_ADDR + SLOTS[FD3C_ADDR])]
    if tag == "s58" and base == "s56":                          # 1.58 vs 1.56: Version, Ausgleichswort, fd3- + eye2-Blob
        allowed = allowed[:5] + [(FD3C_ADDR, FD3C_ADDR + SLOTS[FD3C_ADDR]), (EYE2C_ADDR, EYE2C_ADDR + 0x3000)]
    if tag == "s60" and base == "s58":                          # 1.60 vs 1.58: nur Version, Ausgleichswort, fd3-Blob
        allowed = allowed[:5] + [(FD3C_ADDR, FD3C_ADDR + SLOTS[FD3C_ADDR])]
    bad = [(x, y) for x, y in runs if not any(p <= x and y <= q for p, q in allowed)]
    if tag in ("s52", "s54", "s56", "s58", "s60"):
        o = (ROOT / "build/fwdc230b_dec.bin").read_bytes()
        rb = lambda a, n: b[a - ROM_BASE:a - ROM_BASE + n]
        if rb(HOOK_VER, 4) != o[HOOK_VER - ROM_BASE:HOOK_VER - ROM_BASE + 4]:
            bad.append((HOOK_VER, HOOK_VER + 4))                  # Update-Bildschirm muss Original sein
        if rb(CAVE_V3, 0x400) != b"\xff" * 0x400 or rb(0x02AA8800, 0x400) != b"\xff" * 0x400:
            bad.append((CAVE_V3, CAVE_V3 + 0x400))                # alte Menue-Caves leer
    return runs, bad


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--entries", action="store_true")
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--quick", action="store_true")
    ap.add_argument("--diff", action="store_true")
    ap.add_argument("--hiram", action="store_true", help="nur die 1.58-Tests (FD3CH/EYE2C4, Adress-Layouts)")
    ap.add_argument("--fast", action="store_true", help="nur die 1.60-Tests (FD3CF)")
    a = ap.parse_args()
    if a.diff:
        bad_any = 0
        for tag, base in (("s52", "s48"), ("s54", "s48"), ("s13r53", "s13r51"), ("s13r55", "s13r51"),
                          ("s56", "s52"), ("s13r57", "s13r51"), ("s58", "s56"), ("s13r59", "s13r51"),
                          ("s60", "s58"), ("s13r61", "s13r51")):
            runs, bad = image_diff(tag, base)
            print(f"{tag} vs {base}: {len(runs)} Bereiche: " + ", ".join(f"{x:#x}..{y:#x}" for x, y in runs))
            print("  unerwartet: " + (", ".join(f"{x:#x}..{y:#x}" for x, y in bad) if bad else "keine"))
            bad_any += len(bad)
        return 1 if bad_any else 0
    res, info = build()
    _SYM.update(info["FD3CT"]["sym"])
    _INFO_SYM.update(info["FD3CT"]["sym"])
    ver = version_entries()
    if a.entries:
        for k, v in res.items():
            addr, code, desc = v[:3]
            o = f'bytes.fromhex("{v[3].hex()}")' if len(v) > 3 else f'b"\\xff"*{len(code)}'
            print(f'    "{k}": (0x{addr:08X}, {o}, bytes.fromhex("{code.hex()}"),\n             "{desc}"),')
        for k, (addr, o, n, d) in ver.items():
            bl = lambda x: 'b"' + "".join(f"\\x{c:02x}" if c < 0x20 or c > 0x7e else chr(c) for c in x) + '"'
            print(f'    "{k}": (0x{addr:08X}, {bl(o)}, {bl(n)}, "{d}"),')
        return 0
    if a.check:
        sys.path.insert(0, str(ROOT / "tools"))
        from apply_patch import PATCHES
        bad = 0
        items = {k: (v[0], v[3] if len(v) > 3 else b"\xff" * len(v[1]), v[1]) for k, v in res.items()}
        items.update({k: (x[0], x[1], x[2]) for k, x in ver.items()})
        for k, (addr, orig, code) in items.items():
            p = PATCHES.get(k)
            ok = p is not None and p[0] == addr and p[1] == orig and p[2] == code
            print(f"{k:7} {'OK' if ok else 'MISMATCH'}")
            bad += not ok
        return 1 if bad else 0
    t0 = time.time()
    q = a.quick
    if a.fast:
        i = info["FD3CF"]
        print(f"FD3CF: {len(res['FD3CF'][1])} B, {i['insn']} Instruktionen (Code {i['code_bytes']} B), max sub sp "
              f"{i['max_sub']}, extern {[hex(x) for x in i['ext']]}")
        print(selftest_fast(res, q))
        print(f"Selbsttests 1.60 OK ({time.time() - t0:.0f} s)")
        return 0
    if a.hiram:
        print(selftest_hiram(res, q))
        print(f"Selbsttests 1.58 OK ({time.time() - t0:.0f} s)")
        return 0
    for k in ("FD3C", "FD3CT", "FD3CD", "FD3CH"):
        i = info[k]
        print(f"{k}: {len(res[k][1])} B, {i['insn']} Instruktionen (Code {i['code_bytes']} B, Konstanten "
              f"{i['data_bytes']} B), {i['funcs']} Einspruenge/Funktionen, max sub sp {i['max_sub']}, extern "
              f"{[hex(x) for x in i['ext']]}; keine Rekursion/VFP/udiv/sdiv/mrc/mcr/svc/ldrex")
    print(f"FD3M: {len(res['FD3M'][1])} B Modell @ {FD3M_ADDR:#x}..{FD3M_ADDR + len(res['FD3M'][1]):#x} "
          f"(bytegleich in FD3C/FD3CT, Quelle {EM_MODEL.name})")
    print(selftest_conv())
    print(selftest_a(res["CAVE4E"][1], n_seq=40 if q else 300))
    print(selftest_menu(res, "FD3C", 300 if q else 2000, 152))
    print(selftest_menu(res, "FD3CT", 300 if q else 2000, 154))
    print(selftest_menu(res, "FD3CD", 300 if q else 2000, 156))
    print(selftest_hooks(res))
    print(selftest_groups())
    print(selftest_mline(res, "FD3C", 300 if q else 2000, 252))
    print(selftest_mline(res, "FD3CT", 300 if q else 2000, 254))
    print(selftest_mline(res, "FD3CD", 600 if q else 4000, 256))
    print(selftest_equiv(res, 4 if q else 20, 6 if q else 8, 356))
    for name, track in (("FD3C", 0), ("FD3CT", 1), ("FD3CD", 0)):
        emu = Emu(res, name)
        print(f"{name}: " + selftest_alias_fd3(emu, track))
        n, nc, seen = selftest_faults(emu, track, 31 + track)
        print(f"(c) {name}: {nc} Fehlerarten x3 = {n} Laeufe == Referenz; ohne Ersetzung == Basis (Stufe 48: eye2 + "
              f"Stufe 13); Gruende {dict((k, ''.join(sorted(v))) for k, v in seen.items())}")
        r = selftest_chain(emu, track, n_seq=6 if q else 30, n_frames=6 if q else 8, seed=41 + track)
        print(f"(b) {name}: {r['frames']} Frames HEYED->CAVE4E->C->eye2/Stufe 13 == Referenz (Speicher aller "
              f"Regionen, Zustand, Ausgabe, Register, OS-Aufrufe); Gruende {r['reasons']}; ersetzt {r['subst']}: "
              f"Augenfehler Median {r['err_fd3']:.3f} IOD (p90 {r['p90_fd3']:.3f}, < 0,10 IOD {r['lt10']:.0%}) vs "
              f"AHFD-Augenbox {r['err_ahfd']:.3f} IOD; Stoerungen {r['faults']}; Bildlesen ausserhalb invalidierter "
              f"Zeilen {r['uninv']:.1%}; AHFD ohne Augen (w=0): {r['w0'][0]} Frames, davon ersetzt {r['w0'][1]}")
        rows = selftest_worst(emu, track, 51 + track)
        ins_w = max([x[3] for x in rows] + [r["ins_max"]])
        print(f"(d) {name}: Instruktionen je FD-Ergebnis max {ins_w} (Median Sequenzen {r['ins_med']}) <= {LIM_INS}; "
              f"Stack ab Hook-sp max {max(x[4] for x in rows)} B <= {LIM_STACK} (FDS-Stack 0x1000)")
        print("    IOD_fd  Box  Grund  Insn     Stack Inval-Aufr. Zeilen  Bildlesen")
        for x in rows:
            print(f"    {x[0]:6} {x[1]:5} {x[2]!s:5} {x[3]:8} {x[4]:5} {x[5]:7} {x[6]:7} {x[7]:7}")
        assert ins_w <= LIM_INS and max(x[4] for x in rows) <= LIM_STACK
        if track:
            for line in selftest_tracker(emu, res, q):
                print(line)
    print(selftest_hiram(res, q))
    i = info["FD3CF"]
    print(f"FD3CF: {len(res['FD3CF'][1])} B, {i['insn']} Instruktionen (Code {i['code_bytes']} B), max sub sp "
          f"{i['max_sub']}, extern {[hex(x) for x in i['ext']]}; keine Rekursion/VFP/udiv/sdiv/mrc/mcr/svc/ldrex, kein eye2")
    print(selftest_fast(res, q))
    print(f"Selbsttests OK ({time.time() - t0:.0f} s)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
