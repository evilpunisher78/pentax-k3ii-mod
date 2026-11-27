#!/usr/bin/env python3
"""
build_stage13.py — Quelle + Assembler + Selbsttests fuer Stufe 13 "eye_v1_ci" (Ver:1.23).

Stufe 13 = Stufe 12 (unveraendert aus build_stage12.py: CAVE5/HEYZ, CAVE6/HCAF, CAVE7/HLUP) plus
  CAVE4B/HEYEB  Augen-Producer V1: kameranahes Auge (Geometrie), Hysterese, EMA-Glaettung relativ
                zur Gesichtsbox, Halten bei Augenverlust. Zustand 24 B in lvs+0x83f8 (Eintrag 0 der
                Gesichtsliste, Sub-Feld-Array +0xa8..+0xbf, Beleg notes/stage13_eye_v1_ci.md).
                Ersetzt CAVE4/HEYE (Stufe 12). Packformat lvs+0x835a/0x835c und Leser bleiben gleich.
  CAVE3B        Custom-Image-Zyklus Natural(0)->Monochrome(10)->Landscape(3)->Portrait(2)->Natural
                (ersetzt CAVE3, gleiche Adresse, gleicher Hook FXCI).
  CAVE9/HEOS    Augenrahmen im LV-OSD (notes/eye_frame_osd.md): Standard-Rahmen-Widget zeigt bei gezeichnetem
                Hauptgesicht ein Quadrat um den Augenpunkt (Groesse = CAF-Augenfenster B2), + HEQ (GUI-Kopie
                der Gesichtsliste immer erneuern, damit der Augenpunkt aktuell ist). In s13 und s13nofix.
  CAVE8/HS4C    Halbdruck-Fix (notes/halfpress_flaky.md): S1 im Fenster f0==0 nach dem Schliessen der
                Lupe oeffnet in MF die Lupe neu statt verworfen zu werden. Optional (Variante s13nofix).

  PYTHONPATH=build/pylib python3 tools/cave/build_stage13.py            # Listing + Selbsttests
  PYTHONPATH=build/pylib python3 tools/cave/build_stage13.py --entries  # Eintraege fuer apply_patch.py
  PYTHONPATH=build/pylib python3 tools/cave/build_stage13.py --check    # Vergleich mit apply_patch.py
                                                                         # (inkl. Stufe-12-Eintraege)
Stufe 12 bleibt bit-identisch: build_stage12.py wird nur importiert, nicht veraendert.
Selbsttests: ARM-Emulation (tools/cave/armemu.py) der assemblierten Bytes gegen ein Python-
Referenzmodell (Zufallssequenzen ueber viele Frames mit persistentem Zustand).
"""
import argparse, math, random, struct, sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import build_stage12 as s12                     # noqa: E402  (Stufe-12-Quelle, unveraendert)
from armemu import Cpu                           # noqa: E402

ROOT = s12.ROOT
ROM_BASE = s12.ROM_BASE
asm, dis, branch_target, src_hash = s12.asm, s12.dis, s12.branch_target, s12.src_hash
UDIV = s12.UDIV
EYE_RET = s12.EYE_RET
M32 = 0xFFFFFFFF

# ---------------------------------------------------------------------------
# Justierbare Konstanten V1 (am Body nachstellen)
# ---------------------------------------------------------------------------
N_SWITCH     = 5      # Augenwechsel erst nach N_SWITCH aufeinanderfolgenden Frames mit Gegenvotum
HOLD_FRAMES  = 10     # beide Augen weg (oder nur das nicht gewaehlte): letzten Offset so viele Frames halten
DEADBAND_256 = 16     # Totband: |Augenmitte_x - Boxmitte_x| <= W*DEADBAND_256/256 -> frontal, Auge behalten
EMA_SHIFT    = 1      # EMA alpha = 1/2^EMA_SHIFT
JUMP_SHIFT   = 1      # Box-Sprung: |d Mitte| > alte Kante >> JUMP_SHIFT (bzw. Breite *2 / /2) -> Reset
NEAR_FARTHER = True   # True: kameranah = Auge mit GROESSEREM |Augenmitte_x - Boxmitte_x| (Auftrag, Variante b).
                      # Geometrisch nicht belegt (haengt davon ab, worauf AHFD die Box zentriert) ->
                      # am Body pruefen, ggf. False (siehe notes/stage13_eye_v1_ci.md).
EYE_FIRST    = s12.EYE_FIRST   # Startauge nach Boot / ungueltigem Zustand (1 = Auge1, Record +0x1c)
MAGIC        = (0xA5000000, 0x005A0000)   # Pruefwort-Konstante (zwei ARM-Immediates, XOR = 0xA55A0000)
assert 1 <= N_SWITCH < 256 and 1 <= HOLD_FRAMES < 256 and 0 < DEADBAND_256 < 256
assert 1 <= EMA_SHIFT <= 4 and JUMP_SHIFT in (0, 1, 2)

# Zustand: S = lvs + STATE_OFF (24 B, 4-aligned), Eintrag 0 der Gesichtsliste lvs+0x8350 +0xa8..+0xbf
STATE_OFF = 0x83F8
assert STATE_OFF % 4 == 0 and 0x8350 + 0x98 <= STATE_OFF and STATE_OFF + 24 <= 0x8350 + 0xC2
# Offsets der Eintrag-0-Felder relativ zu S (ldrh/strh imm8)
F_X, F_Y, F_W, F_H, F_A, F_B = (0x8352 - STATE_OFF, 0x8354 - STATE_OFF, 0x8356 - STATE_OFF,
                                0x8358 - STATE_OFF, 0x835A - STATE_OFF, 0x835C - STATE_OFF)
assert all(-255 <= v < 0 for v in (F_X, F_Y, F_W, F_H, F_A, F_B))
# Woerter: +0 chk, +4 Track-ID, +8 cx|cy<<16, +0xc W|H<<16, +0x10 sx|sy<<16, +0x14 ctrl
# ctrl = sel (Bit 0..7, 0=Auge1/1=Auge2) | cnt<<8 | hold<<16 | have<<24
HAVE = 0x1000000

# ---------------------------------------------------------------------------
# Adressen / Layout
# ---------------------------------------------------------------------------
CAVE_CI    = 0x02AA0100   # CAVE3B (Slot bis 0x02AA0200, wie CAVE3)
CAVE_HP    = 0x02AA0700   # CAVE8  Halbdruck-Fix
CAVE_EYE2  = 0x02AA0800   # CAVE4B Augen-Producer V1
CAVE_EOS   = 0x02AA1000   # CAVE9  Augenrahmen OSD
SLOTS = {CAVE_CI: 0x100, CAVE_HP: 0x100, CAVE_EYE2: 0x800, CAVE_EOS: 0x400}
FREE = [(0x02AA0200, 0x02AA0400, "alter CAVE4-Slot (Stufe 12), in Stufe 13 unbelegt"),
        (0x02AA1400, 0x02AB0000, "frei (0xFF), weiter bis 0x02B9FFFF laut code_cave.md")]

GET_CI, SET_CI, CI_EFF = 0x026F2768, 0x026F5148, 0x026F29E0   # Getter/Setter Setting 0x39, eff. Ton
CI_CYCLE = [(0, 10), (10, 3), (3, 2), (2, 0)]   # Natural->Mono->Landscape->Portrait->Natural; sonst -> 0
CI_DEFAULT = 0

# Augenrahmen (FUN_02310648, GUI-Task)
HOOK_EOS, HOOK_EOS_ORIG, EOS_RET = 0x02311154, "300c9de5", 0x02311158   # ldr r0,[sp,#0xc30]
F_C68, F_ADC, F_B00, F_C8C, F_B24, F_CDC, F_B64 = (0x02661C68, 0x02661ADC, 0x02661B00, 0x02661C8C,
                                                    0x02661B24, 0x02661CDC, 0x02661B64)
F_COLOR, F_CLAMP = 0x02310604, 0x023105A0
W_MODE, W_THICK, W_CONTOUR = 0x0270A854, 0x0270A818, 0x0270A8CC
EYE_FRAME_THICK = 2        # Strichstaerke Augenrahmen (Original Standardrahmen 8, Gesicht 4)
HEQ_ADDR, HEQ_ORIG = 0x026DFE94, "0300001a"   # bne 0x026dfea8 (FUN_026df728 "gleich" -> keine Kopie)

HOOK_HP, HOOK_HP_ORIG, HP_DROP = 0x023239FC, "b6feff1a", 0x023234DC   # bne 0x023234dc
FOCUS_MF, LUPE_ON = 0x026F6F1C, 0x02323DE0                             # wie CAVE1


# ---------------------------------------------------------------------------
# CAVE4B: Augen-Producer V1. Einsprung per "b" von 0x02663DF0 (HEYEB), Vertrag wie CAVE4 (Stufe 12):
# live/erhalten r4=Wb r5=Hb r6=P r7=lvs r8=Hq sb=Wq sl=MainIdx fp; frei r0-r3, ip, lr.
# Frame des Aufrufers [sp+FR+...]: +4 ox, +0x14 oy, +0x34 lvs[0x9dc1], +0x3c lvs+0x9dd4, +0x40 &lvs[0x9d80].
# Eigener Frame: push {r10,r11} + 16 B Locals ([sp]=e1x,[sp+4]=e1y,[sp+8]=e2x,[sp+0xc]=e2y) -> FR = 24.
# Unterroutine conv (push 16 B) sieht den Aufrufer-Frame bei [sp+FR+16+...]. sp bleibt ueberall 8-aligned.
# Fixrunde (review_s13_producer.md): HOCH-1 Votum entlang der Augenachse im 720er-Raum (roll-fest,
# Hochformat), NIEDRIG-1 cnt=0, wenn im Ein-Auge-Fall das gewaehlte Auge sichtbar ist.
# ---------------------------------------------------------------------------
FR = 24
FRC = FR + 16


def src_conv():
    """Unterroutine conv: r0 = Augen-Record (Q-Raum x,y,w,h) -> r0 = X720, r1 = Y720.
    Formel exakt Stufe 12 CAVE4 (= FUN_026639a0 point()). Erhaelt r4-r11 (sichert r10/r11 selbst)."""
    return f"""
conv:
    push  {{r10, r11, ip, lr}}         @ 16 B
    ldm   r0, {{r0, r1, r2, r3}}       @ Auge x,y,w,h (Q-Raum, u32)
    add   r10, r0, r2, lsr #1        @ xq = x + w/2
    add   r11, r1, r3, lsr #1        @ yq = y + h/2
    mul   r2, r10, r4                @ X = aH*(xq*Wb + Wq/2) / (Wq*1000)
    add   r2, r2, sb, lsr #1
    ldrh  r1, [r6, #6]
    mul   r0, r1, r2
    mov   r1, #1000
    mul   r1, sb, r1
    bl    {UDIV:#x}
    mov   r10, r0
    ldrh  r0, [r6, #6]               @   + (1000-aH)*Wb/2000
    rsb   r0, r0, #1000
    mul   r0, r4, r0
    mov   r1, #2000
    bl    {UDIV:#x}
    add   r10, r10, r0
    ldr   r0, [sp, #{FRC + 4}]        @   + ox
    add   r10, r10, r0
    mul   r2, r11, r5                @ Y = aV*(yq*Hb + Hq/2) / (Hq*1000)
    add   r2, r2, r8, lsr #1
    ldrh  r1, [r6, #8]
    mul   r0, r1, r2
    mov   r1, #1000
    mul   r1, r8, r1
    bl    {UDIV:#x}
    mov   r11, r0
    ldrh  r0, [r6, #8]               @   + (1000-aV)*Hb/2000
    rsb   r0, r0, #1000
    mul   r0, r5, r0
    mov   r1, #2000
    bl    {UDIV:#x}
    add   r11, r11, r0
    ldr   r0, [sp, #{FRC + 0x14}]     @   + oy
    add   r11, r11, r0
    ldr   r0, [sp, #{FRC + 0x40}]     @ Crop: lvs[0x9d80]==1 && lvs[0x9dc1]==0
    ldrb  r0, [r0]
    cmp   r0, #1
    ldreq r0, [sp, #{FRC + 0x34}]
    cmpeq r0, #0
    bne   conv_nocrop
    add   r0, r4, r4, lsl #2         @ mx = (Wb*5+50)/100
    add   r0, r0, #50
    mov   r1, #100
    bl    {UDIV:#x}
    cmp   r10, r0
    subhi r10, r10, r0
    movls r10, #0
    add   r0, r5, r5, lsl #2         @ my = (Hb*5+50)/100
    add   r0, r0, #50
    mov   r1, #100
    bl    {UDIV:#x}
    cmp   r11, r0
    subhi r11, r11, r0
    movls r11, #0
conv_nocrop:
    mov   r0, r10
    mov   r1, r11
    pop   {{r10, r11, ip, pc}}
"""


def src_eye2(near_farther=None):
    nf = NEAR_FARTHER if near_farther is None else near_farther
    v_pos = 1 if nf else 0     # Votum, wenn die Augenmitte Richtung Auge2 verschoben ist (Auge2 weiter weg)
    return f"""
    push  {{r10, r11}}
    sub   sp, sp, #16                @ e1x, e1y, e2x, e2y (720er-Raum)
    ldr   r0, [sp, #{FR + 0x3c}]      @ lvs+0x9dd4
    rsb   r1, sl, sl, lsl #4
    add   r11, r0, r1, lsl #2        @ R = Hauptgesicht-Record (0x3c B)
    add   r10, r7, #0x8300
    add   r10, r10, #{STATE_OFF - 0x8300:#x}    @ S = lvs+{STATE_OFF:#x}
@ ---- Zustand laden + Pruefwort (chk = MAGIC ^ w1^..^w5); Muell/0 nach Boot -> Neustart
    ldm   r10, {{r0, r1, r2, r3, ip, lr}}  @ r0 chk, r1 ID, r2 cx|cy, r3 W|H, ip s, lr ctrl
    eor   ip, ip, r1
    eor   ip, ip, r2
    eor   ip, ip, r3
    eor   ip, ip, lr
    eor   ip, ip, #{MAGIC[0]:#x}
    eor   ip, ip, #{MAGIC[1]:#x}
    cmp   ip, r0
    movne lr, #{EYE_FIRST - 1}             @ ungueltig: sel=Startauge, cnt=hold=have=0
@ ---- Gesichtswechsel: Track-ID (Record +0x14 = Roh+0x4c) oder Box-Sprung -> cnt=hold=have=0
    ldr   ip, [r11, #0x14]
    cmp   ip, r1
    andne lr, lr, #0xff
    str   ip, [r10, #4]
    ldrh  r0, [r10, #{F_X}]           @ X (Eintrag 0, eben geschrieben)
    ldrh  ip, [r10, #{F_W}]           @ W
    add   r0, r0, ip, lsr #1         @ cx
    strh  r0, [r10, #8]
    strh  ip, [r10, #0xc]
    uxth  r1, r2                     @ alte cx
    subs  r0, r0, r1
    rsblt r0, r0, #0
    uxth  r1, r3                     @ alte W
    cmp   r0, r1, lsr #{JUMP_SHIFT}
    andhi lr, lr, #0xff
    cmp   ip, r1, lsl #1             @ W > 2*W_alt
    andhi lr, lr, #0xff
    cmp   r1, ip, lsl #1             @ W_alt > 2*W
    andhi lr, lr, #0xff
    ldrh  r0, [r10, #{F_Y}]           @ Y
    ldrh  ip, [r10, #{F_H}]           @ H
    add   r0, r0, ip, lsr #1         @ cy
    strh  r0, [r10, #0xa]
    strh  ip, [r10, #0xe]
    lsr   r1, r2, #16                @ alte cy
    subs  r0, r0, r1
    rsblt r0, r0, #0
    lsr   r1, r3, #16                @ alte H
    cmp   r0, r1, lsr #{JUMP_SHIFT}
    andhi lr, lr, #0xff
@ ---- Augen vorhanden? (w != 0)
    ldr   r0, [r11, #0x24]           @ w Auge1
    ldr   r1, [r11, #0x34]           @ w Auge2
    orrs  r0, r0, r1
    beq   none
@ ---- sichtbare Augen nach 720x480 umrechnen (ctrl vorher sichern: bl zerstoert lr)
    str   lr, [r10, #0x14]
    ldr   r0, [r11, #0x24]
    cmp   r0, #0
    beq   conv_e2
    add   r0, r11, #0x1c
    bl    conv
    str   r0, [sp]
    str   r1, [sp, #4]
conv_e2:
    ldr   r0, [r11, #0x34]
    cmp   r0, #0
    beq   conv_done
    add   r0, r11, #0x2c
    bl    conv
    str   r0, [sp, #8]
    str   r1, [sp, #0xc]
conv_done:
    ldr   lr, [r10, #0x14]
    ldr   r0, [r11, #0x24]
    ldr   r1, [r11, #0x34]
    cmp   r0, #0
    movne r0, #1
    cmp   r1, #0
    orrne r0, r0, #2                 @ Maske 1/2/3
    cmp   r0, #3
    beq   both
@ ---- genau ein Auge sichtbar (o = Maske-1)
    sub   r3, r0, #1
    and   r0, lr, #0xff
    cmp   r0, r3
    biceq lr, lr, #0xff00            @ gewaehltes Auge sichtbar: cnt=0 (Gegenvoten muessen aufeinanderfolgen)
    beq   use_sel
    tst   lr, #{HAVE:#x}
    beq   take                       @ nichts zu halten -> sofort wechseln
    add   lr, lr, #0x100             @ Gegenvotum
    ubfx  r0, lr, #8, #8
    cmp   r0, #{N_SWITCH}
    bhs   take
    ubfx  r0, lr, #16, #8
    cmp   r0, #{HOLD_FRAMES}
    bhs   take
    add   lr, lr, #0x10000           @ hold++ und alten Offset halten
    b     hold
none:
    tst   lr, #{HAVE:#x}
    beq   inval_clr
    ubfx  r0, lr, #16, #8
    cmp   r0, #{HOLD_FRAMES}
    bhs   inval_clr
    add   lr, lr, #0x10000
hold:
    str   lr, [r10, #0x14]
    b     emit
inval_clr:
    bic   lr, lr, #{HAVE:#x}
    str   lr, [r10, #0x14]
    b     invalid
@ ---- beide Augen: Votum entlang der Augenachse (720er-Raum, doppelte Koordinaten)
@      d = e2-e1, m = e1+e2-2c, dot = m.d ; T = (W*DB>>7)*(|dx|+|dy|)
@      dot > T: Augenmitte Richtung Auge2 verschoben -> Auge2 weiter von der Boxmitte
both:
    ldr   r0, [sp]                   @ e1x
    ldr   r1, [sp, #8]               @ e2x
    sub   r2, r1, r0                 @ dx
    add   r0, r0, r1
    ldrh  r1, [r10, #{F_X}]
    ldrh  r3, [r10, #{F_W}]
    add   r1, r3, r1, lsl #1         @ 2X+W
    sub   r0, r0, r1                 @ mx
    mul   r0, r2, r0                 @ mx*dx
    ldr   r1, [sp, #4]               @ e1y
    ldr   r3, [sp, #0xc]             @ e2y
    sub   ip, r3, r1                 @ dy
    add   r1, r1, r3
    ldrh  r3, [r10, #{F_Y}]
    ldrh  r11, [r10, #{F_H}]         @ (R wird ab hier nicht mehr gebraucht)
    add   r3, r11, r3, lsl #1        @ 2Y+H
    sub   r1, r1, r3                 @ my
    mul   r1, ip, r1
    add   r0, r0, r1                 @ dot
    cmp   r2, #0
    rsblt r2, r2, #0
    cmp   ip, #0
    rsblt ip, ip, #0
    add   r2, r2, ip                 @ |dx|+|dy|
    ldrh  r1, [r10, #{F_W}]
    mov   r3, #{DEADBAND_256}
    mul   r1, r3, r1
    lsr   r1, r1, #7
    mul   r1, r2, r1                 @ T
    mov   r3, #{v_pos}
    cmp   r0, r1
    bgt   vote
    mov   r3, #{1 - v_pos}
    cmn   r0, r1
    blt   vote
    bic   lr, lr, #0xff00            @ Totband (frontal): Auge behalten, cnt=0
    b     use_sel
vote:
    tst   lr, #{HAVE:#x}
    beq   take                       @ neues Gesicht/kein Zustand: Votum sofort uebernehmen
    and   r0, lr, #0xff
    cmp   r0, r3
    biceq lr, lr, #0xff00
    beq   use_sel
    add   lr, lr, #0x100             @ Gegenvotum zaehlen
    ubfx  r0, lr, #8, #8
    cmp   r0, #{N_SWITCH}
    blo   use_sel
take:
    and   lr, r3, #0xff              @ sel = r3, cnt=hold=have=0 (EMA startet neu)
use_sel:
    bic   lr, lr, #0xff0000          @ hold = 0
    str   lr, [r10, #0x14]
    and   r0, lr, #0xff
    add   r0, sp, r0, lsl #3         @ Locals des gewaehlten Auges
    ldr   r11, [r0, #4]              @ ey
    ldr   r2, [r0]                   @ ex
@ ---- relativer Offset in 1/256 Box, geklemmt 0..256
    ldrh  r1, [r10, #{F_W}]
    cmp   r1, #0
    beq   inval_clr2
    ldrh  r0, [r10, #{F_X}]
    subs  r0, r2, r0
    movlt r0, #0
    lsl   r0, r0, #8
    bl    {UDIV:#x}
    cmp   r0, #256
    movhi r0, #256
    str   r0, [sp]                   @ rx
    ldrh  r1, [r10, #{F_H}]
    cmp   r1, #0
    beq   inval_clr2
    ldrh  r0, [r10, #{F_Y}]
    subs  r0, r11, r0
    movlt r0, #0
    lsl   r0, r0, #8
    bl    {UDIV:#x}
    cmp   r0, #256
    movhi r0, #256                   @ ry
    ldr   r11, [sp]                  @ rx
@ ---- EMA (erste Messung: uebernehmen)
    ldr   lr, [r10, #0x14]
    tst   lr, #{HAVE:#x}
    bne   ema
    orr   lr, lr, #{HAVE:#x}
    str   lr, [r10, #0x14]
    b     store_s
ema:
    ldrh  r1, [r10, #0x10]
    sub   r2, r11, r1
    add   r11, r1, r2, asr #{EMA_SHIFT}
    ldrh  r1, [r10, #0x12]
    sub   r2, r0, r1
    add   r0, r1, r2, asr #{EMA_SHIFT}
store_s:
    strh  r11, [r10, #0x10]
    strh  r0, [r10, #0x12]
@ ---- Punkt = Box + Offset (aktuelle Box), packen wie Stufe 12
emit:
    ldrh  r0, [r10, #0x10]
    ldrh  r1, [r10, #{F_W}]
    mul   r0, r1, r0
    add   r0, r0, #0x80
    ldrh  r1, [r10, #{F_X}]
    add   r2, r1, r0, lsr #8         @ px
    ldrh  r0, [r10, #0x12]
    ldrh  r1, [r10, #{F_H}]
    mul   r0, r1, r0
    add   r0, r0, #0x80
    ldrh  r1, [r10, #{F_Y}]
    add   r3, r1, r0, lsr #8         @ py
    cmp   r2, #1024
    bhs   invalid
    cmp   r3, #512
    bhs   invalid
{src_hash("r2", "r3", "r1", "r0")}
    and   r0, r1, #0x3f
    orr   r0, r2, r0, lsl #10        @ A = px | c[5:0]<<10
    lsr   r1, r1, #6
    orr   r1, r3, r1, lsl #9         @ B = py | c[12:6]<<9
    dmb   sy                         @ Rechteck vor Augenpunkt sichtbar (wie Stufe 12)
    strh  r1, [r10, #{F_B}]
    strh  r0, [r10, #{F_A}]
    b     finish
inval_clr2:
    ldr   lr, [r10, #0x14]
    bic   lr, lr, #{HAVE:#x}
    str   lr, [r10, #0x14]
invalid:
    mov   r0, #0
    strh  r0, [r10, #{F_A}]           @ 0/0 = ungueltig
    strh  r0, [r10, #{F_B}]
finish:
    ldmib r10, {{r0, r1, r2, r3, ip}}
    eor   r0, r0, r1
    eor   r0, r0, r2
    eor   r0, r0, r3
    eor   r0, r0, ip
    eor   r0, r0, #{MAGIC[0]:#x}
    eor   r0, r0, #{MAGIC[1]:#x}
    str   r0, [r10]                  @ Pruefwort zuletzt
    add   sp, sp, #16
    pop   {{r10, r11}}
    b     {EYE_RET:#x}
{src_conv()}
"""

# ---------------------------------------------------------------------------
# CAVE3B: wie CAVE3 (Stufe 11), neuer Zyklus. Einsprung "b" von FUN_026fbee0 (FXCI), r0=cam, lr=Ruecksprung.
# ---------------------------------------------------------------------------
def src_ci():
    sel = "\n".join(f"    cmp   r0, #{a}\n    moveq r1, #{b}" for a, b in CI_CYCLE)
    return f"""
    push  {{r4, lr}}
    mov   r4, r0                     @ cam
    bl    {GET_CI:#x}                @ r0 = Setting 0x39
    mov   r1, #{CI_DEFAULT}          @ unbekannt -> Natural
{sel}
    mov   r0, r4
    bl    {SET_CI:#x}                @ Setting 0x39 = r1
    mov   r0, r4
    pop   {{r4, lr}}
    b     {CI_EFF:#x}                @ effektiven Ton neu berechnen (Tail-Call)
"""


# ---------------------------------------------------------------------------
# CAVE8: "bne" von 0x023239FC (FUN_02323450, Normalzweig, f0 nicht 1 und nicht 5).
# Lage dort (belegt): r4=this, sb=logische Taste, r0=f0 (ldrb [r4,#0xf0] @0x023239EC), Flags aus cmp r0,#5.
# Gleicher Registerzustand wie auf dem Weg 0x023239F4 -> 0x02323BE8 -> Tabelle -> CAVE1 (nur Flags anders).
# f0==0 && Taste 0 (S1) && MF -> Lupe ein ueber 0x02323DE0 (Patch C: op4), sonst Original (verwerfen).
# ---------------------------------------------------------------------------
def src_hp():
    return f"""
    cmp   r0, #0                     @ f0 == 0 (Fenster nach Lupe-aus)?
    cmpeq sb, #0                     @ und Taste 0 (S1)?
    bne   {HP_DROP:#x}               @ sonst wie Original verwerfen
    ldrb  r0, [r4, #0x10f]           @ letzte Lupen-Op (FUN_02316a4c @0x02316df8; Create 0x023161e8 -> 0)
    cmp   r0, #3                     @ == Schliessen (op3)? (review_s13_halfpress MITTEL-1)
    ldrbeq r0, [r4, #0x113]          @ Nachhol-Ereignis offen? (0x023172bc setzt 1, FUN_02317b40 holt nach)
    cmpeq r0, #0                     @ (MITTEL-2)
    bne   {HP_DROP:#x}
    ldr   r0, [r4, #0xb4]            @ = FUN_026da5e4(this), wie CAVE1
    bl    {FOCUS_MF:#x}              @ 0 = MF
    cmp   r0, #0
    beq   {LUPE_ON:#x}               @ MF: Lupe ein (wie CAVE1)
    b     {HP_DROP:#x}               @ AF: verwerfen wie Original
"""


# ---------------------------------------------------------------------------
# CAVE9: "b" von 0x02311154 (FUN_02310648, direkt vor show(Standardrahmen, r7)). Belegt (Capstone Original):
# Funktionsframe intakt (sp = Funktions-sp, 8-aligned), r4 = this (nur 0x0231064c geschrieben),
# r7 = Show-Flag Standardrahmen, sb = &local_40; [sp+0xc3c] = 1 nur 0x02310930 (Hauptgesicht-Zweig,
# dort r7=0 @0x0231092c, danach kein r7-Schreiber), Init 0 @0x023107dc auf allen Wegen.
# Eintrag 0 der GUI-Kopie bei sp+0x10 (FUN_026e0280 @0x02310914, danach unveraendert):
# +2 X sp+0x12, Y sp+0x14, W sp+0x16, H sp+0x18, A sp+0x1a, B sp+0x1c, Status sp+0x1e.
# Ab 0x02311158 werden nur r7, sb, r4(bis 0x023111a0 ungenutzt, dann neu) und Stack-Slots gelesen;
# r5 neu geladen; r6/r8/sl/fp/ip/lr frei (pop restauriert). [sp..sp+0xc] Scratch wie im Original.
# Auge gueltig (Pruefsumme + im Gesichtsrechteck, exakt CAVE7) -> Standard-Widget ([sp+0xc30]) als
# Vollrahmen um das CAF-B2-Fenster (Kante max(48,W*3/8), w<=720, h<=480, x/y in [0,720-w]x[0,480-h]
# wie CAVE6), Anzeigeumrechnung exakt wie Hauptrahmen 0x02310934..0x02310a28, Farbe FUN_02310604(Status,1),
# Attribute Modus 0 / Staerke EYE_FRAME_THICK / Kontur 0, r7 = 1 (show(1) folgt im Original, kein Toggle).
# Sonst nichts aendern (r7 bleibt 0 -> Standardrahmen unsichtbar wie im Original).
# ---------------------------------------------------------------------------
def src_eos():
    return f"""
    ldr   r0, [sp, #0xc3c]           @ Hauptgesicht gezeichnet?
    cmp   r0, #1
    bne   out
    ldrh  r1, [sp, #0x12]            @ X
    ldrh  r2, [sp, #0x14]            @ Y
    ldrh  r3, [sp, #0x16]            @ W
    ldrh  ip, [sp, #0x18]            @ H
    ldrh  r0, [sp, #0x1a]            @ A
    ldrh  lr, [sp, #0x1c]            @ B
    ubfx  r5, r0, #0, #10            @ ex
    ubfx  r8, lr, #0, #9             @ ey
    lsr   r0, r0, #10
    lsr   lr, lr, #9
    orr   r0, r0, lr, lsl #6         @ c gespeichert
{src_hash("r5", "r8", "lr", "sl")}
    cmp   lr, r0                     @ Pruefsumme
    bne   out
    cmp   r5, r1                     @ Punkt im Gesichtsrechteck
    blo   out
    add   sl, r1, r3
    cmp   r5, sl
    bhi   out
    cmp   r8, r2
    blo   out
    add   sl, r2, ip
    cmp   r8, sl
    bhi   out
    movw  sl, #{s12.mul16(s12.B2_EDGE)}       @ k = max(MIN, W*{s12.B2_EDGE[0]}/{s12.B2_EDGE[1]}) wie CAVE6
    mul   sl, r3, sl
    lsr   sl, sl, #16
    cmp   sl, #{s12.MIN_EDGE}
    movlo sl, #{s12.MIN_EDGE}
    sub   r5, r5, sl, lsr #1         @ x0 = ex - k/2
    sub   r8, r8, sl, lsr #1         @ y0 = ey - k/2
    mov   r6, sl                     @ w
    cmp   r6, #{s12.W_MAX}
    movhi r6, #{s12.W_MAX}
    mov   fp, sl                     @ h
    cmp   fp, #{s12.H_MAX}
    movhi fp, #{s12.H_MAX}
    cmp   r5, #{s12.CLAMP_X0}
    movlt r5, #{s12.CLAMP_X0}
    rsb   r0, r6, #{s12.CLAMP_X1}
    cmp   r5, r0
    movgt r5, r0
    cmp   r8, #{s12.CLAMP_Y0}
    movlt r8, #{s12.CLAMP_Y0}
    rsb   r0, fp, #{s12.CLAMP_Y1}
    cmp   r8, r0
    movgt r8, r0
@ ---- Anzeige-Umrechnung wie Hauptrahmen (w,h,x0,y0 statt W,H,X,Y)
    mov   r0, r4
    mov   r1, r6
    bl    {F_C68:#x}
    mov   r1, r0
    mov   r0, r4
    bl    {F_ADC:#x}
    strh  r0, [sp, #8]               @ w'
    mov   r0, r4
    mov   r1, fp
    bl    {F_C68:#x}
    mov   r1, r0
    mov   r0, r4
    bl    {F_B00:#x}
    strh  r0, [sp, #0xc]             @ h'
    mov   r0, r4
    mov   r1, r6
    mov   r2, r5
    bl    {F_C8C:#x}
    mov   r5, r0
    mov   r0, r4
    mov   r1, r6
    bl    {F_C68:#x}
    mov   r1, r0
    mov   r2, r5
    mov   r0, r4
    bl    {F_B24:#x}
    mov   r5, r0                     @ x'
    mov   r0, r4
    mov   r1, fp
    mov   r2, r8
    bl    {F_CDC:#x}
    mov   r8, r0
    mov   r0, r4
    mov   r1, fp
    bl    {F_C68:#x}
    mov   r1, r0
    mov   r2, r8
    mov   r0, r4
    bl    {F_B64:#x}
    mov   r8, r0                     @ y'
    ldrb  r1, [sp, #0x1e]            @ Status Eintrag 0
    mov   r2, #1
    mov   r0, r4
    bl    {F_COLOR:#x}
    mov   fp, r0                     @ Farbe wie Hauptrahmen
    add   r0, sp, #0xc
    str   r0, [sp]
    add   r3, sp, #8
    mov   r2, r8
    mov   r1, r5
    mov   r0, r4
    bl    {F_CLAMP:#x}               @ Klemmung w'/h' auf Anzeige
    cmp   r5, #0x8000                @ x'/y' negativ (16 Bit) -> Renderer zeichnet nichts: lieber gar nicht
    bhs   out                        @ setzen (review_s13_osd NIEDRIG-1); r7 bleibt 0
    cmp   r8, #0x8000
    bhs   out
    ldrh  r0, [sp, #8]
    ldrh  r1, [sp, #0xc]
    str   r0, [sp]                   @ setRect(obj, farbe, x', y', [sp]=w', [sp+4]=h')
    str   r1, [sp, #4]
    mov   r1, fp
    mov   r2, r5
    mov   r3, r8
    ldr   r0, [sp, #0xc30]           @ Standard-Widget 0x1102066
    ldr   ip, [r0]
    ldr   ip, [ip, #0xc8]
    blx   ip
    ldr   r0, [sp, #0xc30]
    mov   r1, #0
    bl    {W_MODE:#x}                @ Vollrahmen
    ldr   r0, [sp, #0xc30]
    mov   r1, #{EYE_FRAME_THICK}
    bl    {W_THICK:#x}               @ duenn
    ldr   r0, [sp, #0xc30]
    mov   r1, #0
    bl    {W_CONTOUR:#x}             @ keine Kontur
    mov   r7, #1                     @ show(Standard, 1) folgt im Original
out:
    ldr   r0, [sp, #0xc30]           @ verdraengter Befehl
    b     {EOS_RET:#x}
"""


ROUTINES = [
    ("CAVE3B", CAVE_CI, src_ci,
     "Cave Custom Image (Setting 0x39) reihum Natural(0)->Monochrome(10)->Landscape(3)->Portrait(2)->Natural, "
     "sonst Natural; dann FUN_026f29e0. Ersetzt CAVE3 (gleiche Adresse, Hook FXCI)"),
    ("CAVE9B", CAVE_EOS, src_eos,
     "Cave Augenrahmen LV-OSD: Hauptgesicht gezeichnet && Auge gueltig (Pruefsumme+Rechteck) -> Standard-Widget "
     "als duenner Vollrahmen um das CAF-Augenfenster (max(48,3W/8), geklemmt), Farbe wie Hauptrahmen, r7=1; "
     "Anzeige-x'/y' >= 0x8000 (negativ) -> kein Rahmen. Ersetzt CAVE9"),
    ("CAVE8B", CAVE_HP, src_hp,
     "Cave Halbdruck-Fix v2: Keyhandler f0==0 && Taste 0 && [this+0x10f]==3 (letzte Op Schliessen) && [this+0x113]==0 "
     "&& MF -> Lupe ein (0x02323de0), sonst verwerfen (0x023234dc). Ersetzt CAVE8"),
    ("CAVE4C", CAVE_EYE2, src_eye2,
     "Cave Augen-Producer V1 (Fixrunde): kameranahes Auge per Votum entlang der Augenachse im 720er-Raum (roll-fest), "
     "Totband, Hysterese N_SWITCH (aufeinanderfolgend), EMA relativ zur Box, Halten HOLD_FRAMES; Zustand 24 B "
     "lvs+0x83f8 mit Pruefwort; Ausgabe wie CAVE4. Ersetzt CAVE4B (gleiche Adresse, Hook HEYEB)"),
]
HOOKS = [
    ("HEYEB", s12.HOOK_EYE, s12.HOOK_EYE_ORIG, f"b {CAVE_EYE2:#x}", CAVE_EYE2, 0xE, False,
     "FUN_026639a0 Ende Hauptgesicht-Zweig: b 0x02664088 -> b CAVE4B (Producer V1, kehrt nach 0x02664088 zurueck); ersetzt HEYE"),
    ("HEOS", HOOK_EOS, HOOK_EOS_ORIG, f"b {CAVE_EOS:#x}", CAVE_EOS, 0xE, False,
     "FUN_02310648 vor show(Standardrahmen): ldr r0,[sp,#0xc30] -> b CAVE9 (Augenrahmen)"),
    ("HS4C", HOOK_HP, HOOK_HP_ORIG, f"bne {CAVE_HP:#x}", CAVE_HP, 0x1, False,
     "FUN_02323450 Normalzweig f0 nicht 1/5: bne 0x023234dc -> bne CAVE8 (Halbdruck-Fix MF)"),
]


def build():
    img = (ROOT / "build/fwdc230b_dec.bin").read_bytes()
    rd = lambda a, n: img[a - ROM_BASE:a - ROM_BASE + n]
    res = {}
    for name, addr, fn, desc in ROUTINES:
        code = asm(fn(), addr)
        dis(code, addr)
        assert len(code) <= SLOTS[addr], f"{name} {len(code)} > Slot {SLOTS[addr]:#x}"
        assert rd(addr, len(code)) == b"\xff" * len(code), f"{name}: Cave nicht 0xFF"
        res[name] = (addr, code, desc)
    for name, addr, orig, s, tgt, cond, link, desc in HOOKS:
        code = asm(s, addr)
        assert rd(addr, 4).hex() == orig, f"{name}: Original {rd(addr, 4).hex()} != {orig}"
        t, c, l = branch_target(code, addr)
        assert (t, c, l) == (tgt, cond, link), f"{name}: Ziel {t:#x} cond {c:#x} link {l}"
        res[name] = (addr, code, desc, bytes.fromhex(orig))
    # HEQ: einfacher Patch (bne -> nop), Original pruefen
    assert rd(HEQ_ADDR, 4).hex() == HEQ_ORIG, "HEQ Original"
    res["HEQ"] = (HEQ_ADDR, s12.asm("nop", HEQ_ADDR) if False else bytes.fromhex("0000a0e1"),
                  "FUN_026dfa0c Fall 5: bne 0x026dfea8 (FUN_026df728 'gleich' -> keine Kopie) -> NOP: GUI-Kopie der "
                  "Gesichtsliste immer erneuern (Augenpunkt +0x0a/+0x0c aktuell fuer Augenrahmen/Lupe)",
                  bytes.fromhex(HEQ_ORIG))
    # Layout: keine Ueberlappung mit Stufe-12-Routinen, die in Stufe 13 bleiben
    used = [(v[0], v[0] + len(v[1])) for k, v in res.items() if len(v) == 3]
    for k, a, fn, _ in s12.ROUTINES:
        if k in ("CAVE5", "CAVE6", "CAVE7"):
            used.append((a, a + len(asm(fn(), a))))
    used += [(0x02AA0000, 0x02AA0014), (0x02AA0020, 0x02AA0044)]          # CAVE1, CAVE2
    used.sort()
    for (a0, a1), (b0, b1) in zip(used, used[1:]):
        assert a1 <= b0, f"Cave-Ueberlappung {a0:#x}..{a1:#x} / {b0:#x}"
    for f0, f1, _ in FREE:
        assert all(a1 <= f0 or a0 >= f1 for a0, a1 in used), f"Frei-Bereich {f0:#x} belegt"
    return res


# ---------------------------------------------------------------------------
# Referenzmodell (Python) der Producer-Logik
# ---------------------------------------------------------------------------
def udiv(a, b):
    return (a & M32) // (b & M32)


def ref_point(xq, yq, g):
    aH, aV, Wb, Hb, Wq, Hq, ox, oy, crop = (g[k] for k in ("aH", "aV", "Wb", "Hb", "Wq", "Hq", "ox", "oy", "crop"))
    X = udiv(aH * (xq * Wb + (Wq >> 1)), Wq * 1000) + udiv((1000 - aH) * Wb, 2000) + ox
    Y = udiv(aV * (yq * Hb + (Hq >> 1)), Hq * 1000) + udiv((1000 - aV) * Hb, 2000) + oy
    if crop:
        mx, my = udiv(Wb * 5 + 50, 100), udiv(Hb * 5 + 50, 100)
        X = X - mx if X > mx else 0
        Y = Y - my if Y > my else 0
    return X & M32, Y & M32


def ref_step(mem_state, rec, rect, g, near_farther=None):
    """mem_state: 6 Woerter (Rohspeicher). rec: dict Q-Record. rect: (X,Y,W,H) Eintrag 0.
    Rueckgabe: (neue 6 Woerter, (A,B))."""
    nf = NEAR_FARTHER if near_farther is None else near_farther
    chk, wid, wc, wwh, ws, ctrl = mem_state
    if chk != (wid ^ wc ^ wwh ^ ws ^ ctrl ^ MAGIC[0] ^ MAGIC[1]):
        ctrl = EYE_FIRST - 1
    sel, cnt, hold, have = ctrl & 0xFF, (ctrl >> 8) & 0xFF, (ctrl >> 16) & 0xFF, ctrl >> 24
    X, Y, W, H = rect
    fresh = rec["id"] != wid
    cx, cy = X + (W >> 1), Y + (H >> 1)
    pcx, pcy, pW, pH = wc & 0xFFFF, wc >> 16, wwh & 0xFFFF, wwh >> 16
    if abs(cx - pcx) > pW >> JUMP_SHIFT or W > 2 * pW or pW > 2 * W or abs(cy - pcy) > pH >> JUMP_SHIFT:
        fresh = True
    if fresh:
        cnt = hold = have = 0
    sx, sy = ws & 0xFFFF, ws >> 16
    out = None          # None = ungueltig ; "emit"
    v1, v2 = rec["e"][0][2] != 0, rec["e"][1][2] != 0

    def take(o):
        return o, 0, 0, 0
    mode = None
    if v1 and v2:
        (e1x, e1y), (e2x, e2y) = (ref_point(e[0] + (e[2] >> 1), e[1] + (e[3] >> 1), g) for e in rec["e"])
        dx, dy = e2x - e1x, e2y - e1y
        mx, my = e1x + e2x - (2 * X + W), e1y + e2y - (2 * Y + H)
        dot = mx * dx + my * dy
        T = ((W * DEADBAND_256) >> 7) * (abs(dx) + abs(dy))
        assert abs(dot) < 1 << 31 and T < 1 << 31
        far = 1 if dot > T else 0 if dot < -T else None      # Auge, das weiter von der Boxmitte liegt
        nv = None if far is None else (far if nf else 1 - far)
        if nv is None:
            cnt = 0
        elif not have:
            sel, cnt, hold, have = take(nv)
        elif nv == sel:
            cnt = 0
        else:
            cnt += 1
            if cnt >= N_SWITCH:
                sel, cnt, hold, have = take(nv)
        mode = "eye"
    elif v1 or v2:
        o = 0 if v1 else 1
        if o == sel:
            cnt = 0
            mode = "eye"
        elif not have:
            sel, cnt, hold, have = take(o); mode = "eye"
        else:
            cnt += 1
            if cnt >= N_SWITCH or hold >= HOLD_FRAMES:
                sel, cnt, hold, have = take(o); mode = "eye"
            else:
                hold += 1; mode = "hold"
    else:
        if have and hold < HOLD_FRAMES:
            hold += 1; mode = "hold"
        else:
            have = 0; mode = "inval"
    if mode == "eye":
        hold = 0
        e = rec["e"][sel]
        ex, ey = ref_point(e[0] + (e[2] >> 1), e[1] + (e[3] >> 1), g)
        if W == 0 or H == 0:
            have = 0; mode = "inval"
        else:
            sdx = (ex - X) if ex >= X and ex - X < 1 << 31 else 0
            sdy = (ey - Y) if ey >= Y and ey - Y < 1 << 31 else 0
            rx = min(256, udiv(sdx << 8, W))
            ry = min(256, udiv(sdy << 8, H))
            if not have:
                have, sx, sy = 1, rx, ry
            else:
                sx = sx + ((rx - sx) >> EMA_SHIFT)
                sy = sy + ((ry - sy) >> EMA_SHIFT)
            mode = "emit"
    if mode == "hold":
        mode = "emit"
    AB = (0, 0)
    if mode == "emit":
        px = X + ((sx * W + 0x80) >> 8)
        py = Y + ((sy * H + 0x80) >> 8)
        if px < 1024 and py < 512:
            AB = s12.eye_pack(px, py)
    ctrl = sel | cnt << 8 | hold << 16 | have << 24
    words = [rec["id"] & M32, (cx & 0xFFFF) | (cy & 0xFFFF) << 16, (W & 0xFFFF) | (H & 0xFFFF) << 16,
             (sx & 0xFFFF) | (sy & 0xFFFF) << 16, ctrl]
    c = MAGIC[0] ^ MAGIC[1]
    for w in words:
        c ^= w
    return [c] + words, AB


# ---------------------------------------------------------------------------
# Emulation von CAVE4B
# ---------------------------------------------------------------------------
LVS = 0x40100000
SP0 = 0x40F00000


def emu_eye(code, state, rec, rect, g, idx, rnd):
    """Fuehrt CAVE4B einmal aus. Rueckgabe (state', (A,B), cpu)."""
    def udiv_hook(c):
        a, b = c.r[0], c.r[1]
        assert b != 0, "udiv /0"
        c.r[0] = a // b
        c.r[1], c.r[2], c.r[3], c.r[12] = (rnd.getrandbits(32) for _ in range(4))   # Muell
    cpu = Cpu({CAVE_EYE2: code}, hooks={UDIV: udiv_hook})
    L = LVS
    # Liste lvs+0x9dd4: Record idx
    R = L + 0x9DD4 + idx * 0x3C
    def w32(a, v): cpu.load(a, struct.pack("<I", v & M32))
    def w16(a, v): cpu.load(a, struct.pack("<H", v & 0xFFFF))
    for k, v in ((0, rec["x"]), (4, rec["y"]), (8, rec["w"]), (0xc, rec["h"]), (0x10, 0), (0x14, rec["id"])):
        w32(R + k, v)
    for j, base in enumerate((0x1C, 0x2C)):
        for k in range(4):
            w32(R + base + 4 * k, rec["e"][j][k])
    X, Y, W, H = rect
    for off, v in ((0x8352, X), (0x8354, Y), (0x8356, W), (0x8358, H), (0x835A, 0x1234), (0x835C, 0x4321)):
        w16(L + off, v)
    for k, v in enumerate(state):
        w32(L + STATE_OFF + 4 * k, v)
    P = L + 0x8F70
    w16(P + 6, g["aH"]); w16(P + 8, g["aV"])
    cpu.load(L + 0x9D80, bytes([1 if g["crop"] else 0]))
    sp = SP0
    frame = {4: g["ox"], 0x14: g["oy"], 0x34: 0, 0x3c: L + 0x9DD4, 0x40: L + 0x9D80}
    for k in range(0, 0x48, 4):
        w32(sp + k, frame.get(k, 0xDEAD0000 + k))
    regs = [rnd.getrandbits(32) for _ in range(16)]
    regs[4], regs[5], regs[6], regs[7] = g["Wb"], g["Hb"], P, L
    regs[8], regs[9], regs[10], regs[11] = g["Hq"], g["Wq"], idx, 0x5A5A1234
    regs[13] = sp
    cpu.r = regs[:]
    pc = cpu.run(CAVE_EYE2, {EYE_RET})
    assert pc == EYE_RET
    for i in (4, 5, 6, 7, 8, 9, 10, 11, 13):
        assert cpu.r[i] == regs[i], f"r{i} nicht erhalten"
    # nur erlaubte Schreibziele
    for rw, a, n, v in cpu.trace_mem:
        if rw == "w":
            ok = (L + STATE_OFF <= a < L + STATE_OFF + 24 or a in (L + 0x835A, L + 0x835C)
                  or SP0 - FR - 16 <= a < SP0)
            assert ok, f"Schreibzugriff ausserhalb {a:#x}"
    st = [struct.unpack("<I", bytes(cpu.mem[L + STATE_OFF + 4 * k + i] for i in range(4)))[0] for k in range(6)]
    A = cpu.rd(L + 0x835A, 2); B = cpu.rd(L + 0x835C, 2)
    return st, (A, B), cpu


def gen_geom(rnd):
    Wq = rnd.choice([720, 1280, 1920, 640]); Hq = Wq * 2 // 3
    crop = rnd.random() < 0.3
    Wb, Hb = 720, rnd.choice([480, 405])
    ox = 0 if rnd.random() < 0.7 else rnd.randrange(0, 80)
    oy = 38 if Hb == 405 else 0
    if crop:
        Wb, Hb = udiv(Wb * 20 + 9, 18), udiv(Hb * 20 + 9, 18)
    return dict(aH=800, aV=rnd.choice([666, 788, 800]), Wb=Wb, Hb=Hb, Wq=Wq, Hq=Hq, ox=ox, oy=oy, crop=crop)


def face_rect(rec, g):
    X, Y = ref_point(rec["x"], rec["y"], g)
    W = udiv(rec["w"] * udiv(g["aH"] * g["Wb"], 1000) + (g["Wq"] >> 1), g["Wq"])
    H = udiv(rec["h"] * udiv(g["aV"] * g["Hb"], 1000) + (g["Hq"] >> 1), g["Hq"])
    return (X & 0xFFFF, Y & 0xFFFF, W & 0xFFFF, H & 0xFFFF)


def selftest_eye(code, n_seq=300, n_frames=60, seed=13):
    rnd = random.Random(seed)
    stats = dict(frames=0, emit=0, inval=0, switch=0, hold=0)
    for sq in range(n_seq):
        g = gen_geom(rnd)
        state = [rnd.getrandbits(32) for _ in range(6)] if sq % 3 else [0] * 6   # Boot: 0 oder Muell
        fid = rnd.getrandbits(8)
        fx, fy, fw = rnd.randrange(0, g["Wq"] - 200), rnd.randrange(0, g["Hq"] - 200), rnd.randrange(30, 200)
        yaw = rnd.uniform(-1, 1)
        roll = rnd.choice([0.0, 0.0, math.pi / 2, -math.pi / 2, rnd.uniform(-0.8, 0.8)])   # inkl. Hochformat
        p_eye = rnd.choice([1.0, 0.9, 0.6, 0.3])
        for fr in range(n_frames):
            r = rnd.random()
            if r < 0.03:
                fid = rnd.getrandbits(8)                          # Gesichtswechsel (ID)
            elif r < 0.06:
                fx, fy = rnd.randrange(0, g["Wq"] - 200), rnd.randrange(0, g["Hq"] - 200)   # Sprung
            fx = max(0, fx + rnd.randint(-6, 6)); fy = max(0, fy + rnd.randint(-6, 6))
            fw = max(20, min(400, fw + rnd.randint(-4, 4)))
            yaw = max(-1.0, min(1.0, yaw + rnd.uniform(-0.15, 0.15)))
            fh = fw
            ew = max(2, fw * 23 // 100)
            roll += rnd.uniform(-0.03, 0.03)
            cs, sn = math.cos(roll), math.sin(roll)
            eyes = []
            for side in (-1, 1):
                if rnd.random() < p_eye:
                    ox_ = yaw * fw * 0.15 + side * fw * 0.2 * (1 - 0.3 * abs(yaw))   # Gesichtskoordinaten
                    oy_ = -fh * 0.12
                    ex = int(fx + fw / 2 + cs * ox_ - sn * oy_ - ew / 2 + rnd.randint(-2, 2))
                    ey = int(fy + fh / 2 + sn * ox_ + cs * oy_ - ew / 2 + rnd.randint(-2, 2))
                    eyes.append([max(0, ex), max(0, ey), ew, ew])
                else:
                    eyes.append([0, 0, 0, 0])
            rec = dict(x=fx, y=fy, w=fw, h=fh, id=fid, e=eyes)
            rect = face_rect(rec, g)
            if rnd.random() < 0.01:
                rect = (rect[0], rect[1], 0, rect[3])            # Randfall W=0
            idx = rnd.randrange(16)
            exp_state, exp_ab = ref_step(state, rec, rect, g)
            got_state, got_ab, cpu = emu_eye(code, state, rec, rect, g, idx, rnd)
            assert got_ab == exp_ab, f"seq {sq} fr {fr}: AB emu {got_ab} ref {exp_ab}"
            assert got_state == exp_state, f"seq {sq} fr {fr}: state emu {[hex(x) for x in got_state]} ref {[hex(x) for x in exp_state]}"
            if exp_ab != (0, 0):
                pt = s12.eye_unpack(*exp_ab)
                assert pt is not None and rect[0] <= pt[0] <= rect[0] + rect[2] and rect[1] <= pt[1] <= rect[1] + rect[3], \
                    "Ausgabe besteht Leserpruefung nicht"
                stats["emit"] += 1
            else:
                stats["inval"] += 1
            oc, nc = state[5], exp_state[5]
            stats["switch"] += (oc & 0xFF) != (nc & 0xFF)
            stats["hold"] += ((nc >> 16) & 0xFF) > 0
            stats["frames"] += 1
            state = exp_state
    return stats


def selftest_scenarios(code):
    """Gezielte Ablaeufe: Hysterese, Totband, Halten, Reset (Emulation == Referenz und erwartetes Verhalten)."""
    rnd = random.Random(7)
    g = dict(aH=800, aV=666, Wb=720, Hb=480, Wq=720, Hq=480, ox=0, oy=0, crop=False)
    base = dict(x=300, y=150, w=120, h=120, id=5)
    # Augen bei 0.3/0.7 der Breite; "rechts gedreht": Mitte nach rechts verschoben
    def rec_with(shift, v1=True, v2=True, rid=5, dx=0):
        e1 = [300 + dx + 36 - 13 + shift, 190, 26, 26] if v1 else [0, 0, 0, 0]
        e2 = [300 + dx + 84 - 13 + shift, 190, 26, 26] if v2 else [0, 0, 0, 0]
        return dict(base, x=300 + dx, id=rid, e=[e1, e2])
    state = [0] * 6
    def step(rec):
        nonlocal state
        rect = face_rect(rec, g)
        exp_state, exp_ab = ref_step(state, rec, rect, g)
        got_state, got_ab, _ = emu_eye(code, state, rec, rect, g, 3, rnd)
        assert (got_state, got_ab) == (exp_state, exp_ab)
        state = got_state
        return got_state[5] & 0xFF, (got_state[5] >> 8) & 0xFF, (got_state[5] >> 16) & 0xFF, got_state[5] >> 24, got_ab
    far_right = 0 if NEAR_FARTHER else 1   # shift>0 -> Auge2 weiter weg von der Mitte -> nah (bei NEAR_FARTHER) = Auge2
    sel, *_ = step(rec_with(0))                         # frontal, Start: Auge EYE_FIRST
    assert sel == EYE_FIRST - 1
    sel, cnt, *_ = step(rec_with(20))                   # neues Gesicht? nein (gleiche ID, have=1) -> Gegenvotum
    want = 1 if NEAR_FARTHER else 0
    if want != EYE_FIRST - 1:
        assert sel == EYE_FIRST - 1 and cnt == 1
        for k in range(N_SWITCH - 2):
            sel, cnt, *_ = step(rec_with(20))
            assert sel == EYE_FIRST - 1 and cnt == k + 2
        sel, cnt, *_ = step(rec_with(20))
        assert sel == want and cnt == 0, "Wechsel nach N_SWITCH"
    sel2, cnt, *_ = step(rec_with(0))                   # Totband: behalten
    assert sel2 == sel and cnt == 0
    other = -20 if want == 1 else 20                    # Gegenvotum zum jetzigen Auge
    for k in range(N_SWITCH - 2):
        step(rec_with(other))
    vis = (want == 0, want == 1)                        # nur das gewaehlte Auge sichtbar -> cnt=0 (NIEDRIG-1)
    s_, cnt, *_ = step(rec_with(0, *vis))
    assert s_ == sel and cnt == 0
    for k in range(N_SWITCH - 2):
        s_, cnt, *_ = step(rec_with(other))
    assert s_ == sel, "Gegenvoten muessen aufeinanderfolgen"
    s_, cnt, *_ = step(rec_with(0))
    sel3, cnt, *_ = step(rec_with(-20))                 # ein Gegenvotum, dann wieder Totband -> cnt=0
    sel3, cnt, *_ = step(rec_with(0))
    assert sel3 == sel and cnt == 0
    _, _, hold, have, ab = step(rec_with(0))
    ab_ref = ab
    for k in range(HOLD_FRAMES):                        # beide Augen weg: halten
        _, _, hold, have, ab = step(rec_with(0, False, False))
        assert have == 1 and hold == k + 1 and ab == ab_ref
    _, _, hold, have, ab = step(rec_with(0, False, False))
    assert have == 0 and ab == (0, 0), "nach HOLD_FRAMES ungueltig"
    _, _, hold, have, ab = step(rec_with(0, rid=9))     # neue ID: Reset, sofort gueltig
    assert have == 1 and ab != (0, 0) and hold == 0
    sel4, *_ = step(rec_with(25, rid=11))               # neue ID mit klarem Votum: sofort uebernommen
    assert sel4 == want
    return "Szenarien OK (Start, Hysterese, aufeinanderfolgende Gegenvoten, Totband, Halten, Reset, Sofortwahl)"


def selftest_geom(codes):
    """Unabhaengiger geometrischer Test (nicht ueber ref_step): synthetischer Kopf (Kugel, Augen bei +-ALPHA um die
    Hochachse, Nase vor der Kugel), Drehung yaw, dann Neigung roll in der Bildebene, orthografisch projiziert.
    Box-Zentrierung als Hypothese: 'nase' (Box um die Nasenspitze = Merkmal-zentriert) oder 'kopf' (Box um den
    Kopfumriss). Erwartung: mit passender Polaritaet (nase -> NEAR_FARTHER=True, kopf -> False) waehlt die
    assemblierte Routine das Auge mit groesserer Tiefe (kameranah); frontal (|yaw| < 3 Grad) bleibt sie bei jeder
    Neigung im Totband (Startauge). Auge1 = Auge mit Winkel yaw-ALPHA (bei roll 0 bildlinks), wie AHFD gesichtsbezogen."""
    g = dict(aH=1000, aV=1000, Wb=720, Hb=480, Wq=720, Hq=480, ox=0, oy=0, crop=False)   # Q-Raum = 720er-Raum
    ALPHA, R, NOSE = math.radians(32), 70.0, 1.3
    rnd = random.Random(5)
    res = {}
    for hyp, nf in (("nase", True), ("kopf", False), ("augen", True)):
        code = codes[nf]
        ok = bad = dead = 0
        for yaw_deg in (-45, -35, -25, -20, 20, 25, 35, 45, 0, 2, -2):
            for roll_deg in (0, 15, -15, 35, -35, 90, -90, 180, 60):
                yaw, roll = math.radians(yaw_deg), math.radians(roll_deg)
                cx0, cy0 = 360.0, 240.0
                def proj(px, py):
                    return (cx0 + px * math.cos(roll) - py * math.sin(roll), cy0 + px * math.sin(roll) + py * math.cos(roll))
                eyes3 = [(R * math.sin(yaw - ALPHA), R * math.cos(yaw - ALPHA)), (R * math.sin(yaw + ALPHA), R * math.cos(yaw + ALPHA))]
                ew = 16
                e = []
                for xe, _z in eyes3:
                    px, py = proj(xe, -0.25 * R)
                    e.append([int(round(px - ew / 2)), int(round(py - ew / 2)), ew, ew])
                if hyp == "nase":
                    bx, by = proj(NOSE * R * math.sin(yaw), 0.05 * R)
                elif hyp == "augen":                     # Box auf die Augenmitte zentriert (Fall 3)
                    bx, by = proj((eyes3[0][0] + eyes3[1][0]) / 2, 0.0)
                else:
                    bx, by = proj(0.0, 0.0)
                bw = int(1.7 * R)
                rec = dict(x=int(round(bx - bw / 2)), y=int(round(by - bw / 2)), w=bw, h=bw, id=1, e=e)
                rect = face_rect(rec, g)
                state = [0] * 6
                for _ in range(3):
                    state, ab, _c = emu_eye(code, state, rec, rect, g, 0, rnd)
                sel = state[5] & 0xFF
                near = 0 if eyes3[0][1] > eyes3[1][1] else 1
                if abs(yaw_deg) < 3 or hyp == "augen":
                    good = sel == EYE_FIRST - 1
                    dead += good
                else:
                    good = sel == near
                ok += good
                if not good:
                    bad += 1
                    res.setdefault("fehler", []).append((hyp, yaw_deg, roll_deg, sel, near))
        res[hyp] = (ok, bad, dead)
    assert "fehler" not in res, res["fehler"]
    return (f"Geometrie (unabhaengig, 3D-Kopf yaw/roll inkl. 90/180 Grad): Box-um-Nase + NEAR_FARTHER=True "
            f"{res['nase'][0]}/{sum(res['nase'][:2])} ok, Box-um-Kopf + NEAR_FARTHER=False {res['kopf'][0]}/{sum(res['kopf'][:2])} ok; "
            f"frontal stets Totband; Box-um-Augenmitte: immer Totband ({res['augen'][2]}/{sum(res['augen'][:2])}) = Fall 3")


def selftest_ci(code):
    seen = {}
    for cur in list(range(0, 12)) + [0xFF, 0x12345]:
        log = []
        def get(c): c.r[0] = cur
        def setv(c): log.append(c.r[1])
        def eff(c): log.append("eff")
        cpu = Cpu({CAVE_CI: code}, hooks={GET_CI: get, SET_CI: setv, CI_EFF: eff})
        cpu.r = [0] * 16
        cpu.r[0], cpu.r[13], cpu.r[14] = 0xCA4, SP0, 0x0BADF00C
        cpu.r[4] = 0x44
        cpu.mem_default = 0
        pc = cpu.run(CAVE_CI, {0x0BADF00C})
        assert cpu.r[4] == 0x44 and cpu.r[13] == SP0 and log[-1] == "eff" and len(log) == 2
        seen[cur] = log[0]
    want = {a: b for a, b in CI_CYCLE}
    for cur, nv in seen.items():
        assert nv == want.get(cur, CI_DEFAULT), (cur, nv)
    return "CAVE3B: " + ", ".join(f"{k}->{v}" for k, v in seen.items() if k <= 11)


def selftest_hp(code):
    """CAVE8B: alle Kombinationen f0, Taste, MF/AF, [this+0x10f] (letzte Lupen-Op), [this+0x113] (Nachholung)."""
    out = []
    import itertools
    for f0, key, mf, op, pend in itertools.product((0, 2, 3, 4), (0, 1, 0x11), (0, 1), (0, 3, 4, 6), (0, 1)):
        calls = []
        def focus(c):
            calls.append(c.r[0]); c.r[0] = 0 if mf else 1
        this = 0x40200000
        cpu = Cpu({CAVE_HP: code}, hooks={FOCUS_MF: focus})
        cpu.r = [0] * 16
        cpu.r[0], cpu.r[4], cpu.r[9], cpu.r[13] = f0, this, key, SP0
        cpu.load(this + 0xB4, struct.pack("<I", 0xCA4))
        cpu.load(this + 0x10F, bytes([op]))
        cpu.load(this + 0x113, bytes([pend]))
        cpu.N = cpu.Z = cpu.C = cpu.V = False   # Flags aus cmp f0,#5 (f0!=5) -> NE
        pc = cpu.run(CAVE_HP, {HP_DROP, LUPE_ON})
        gate = f0 == 0 and key == 0 and op == 3 and pend == 0
        exp = LUPE_ON if (gate and mf) else HP_DROP
        assert pc == exp, (f0, key, mf, op, pend, hex(pc))
        assert cpu.r[4] == this and cpu.r[9] == key and cpu.r[13] == SP0
        assert calls == ([0xCA4] if gate else []), (f0, key, op, pend, calls)   # AF/sonst: wie Original verwerfen
        assert not any(rw == "w" for rw, *_ in cpu.trace_mem)
        out.append(pc == LUPE_ON)
    return (f"CAVE8B: Lupe-ein nur bei f0==0, Taste 0, letzte Op 3, keine Nachholung, MF "
            f"({sum(out)}/{len(out)} Faelle); AF/sonst Ziel 0x023234dc, keine Speicherschreibzugriffe")


def selftest_eos(code):
    """Emulation CAVE9: Aufrufe/Argumente bei gueltigem Auge, keine Wirkung sonst."""
    rnd = random.Random(99)
    SP = 0x40E00000
    WIDGET, VT, SETRECT = 0x40D00000, 0x40D10000, 0x0BAD0C80
    n_draw = n_skip = 0
    for t in range(3000):
        X, Y = rnd.randrange(0, 700), rnd.randrange(0, 460)
        W, H = rnd.randrange(0, 400), rnd.randrange(0, 400)
        ex, ey = X + rnd.randrange(0, W + 1), Y + rnd.randrange(0, H + 1)
        kind = rnd.random()
        A, B = s12.eye_pack(ex, ey) if ex < 1024 and ey < 512 else (0, 0)
        if kind < 0.15:
            A, B = 0, 0
        elif kind < 0.25:
            A, B = rnd.getrandbits(16), rnd.getrandbits(16)
        elif kind < 0.30:
            ex2, ey2 = min(1023, X + W + 1 + rnd.randrange(0, 20)), ey   # Auge ausserhalb des Gesichts
            A, B = s12.eye_pack(ex2, ey2)
        drawn = 1 if rnd.random() < 0.85 else 0
        neg = rnd.random() < 0.05            # Anzeige-x' negativ (Skalierung > 1000) -> kein Rahmen
        calls = []
        def mk(name, f=None):
            def h(c):
                calls.append((name, c.r[0], c.r[1], c.r[2], c.r[3]))
                if f:
                    c.r[0] = f(c) & M32
                for k in (1, 2, 3, 12):
                    c.r[k] = rnd.getrandbits(32)
            return h
        hooks = {F_C68: mk("c68", lambda c: c.r[1] * 3), F_ADC: mk("adc", lambda c: c.r[1] + 1),
                 F_B00: mk("b00", lambda c: c.r[1] + 2), F_C8C: mk("c8c", lambda c: c.r[1] * 7 + c.r[2]),
                 F_B24: mk("b24", lambda c: (c.r[1] + c.r[2] + 5) if not neg else 0xFFF0),
                 F_CDC: mk("cdc", lambda c: c.r[1] * 11 + c.r[2]),
                 F_B64: mk("b64", lambda c: c.r[1] + c.r[2] + 9), F_COLOR: mk("color", lambda c: 0x17 + c.r[1]),
                 F_CLAMP: mk("clamp", lambda c: 0), W_MODE: mk("mode"), W_THICK: mk("thick"),
                 W_CONTOUR: mk("contour")}
        def setrect(c):
            calls.append(("rect", c.r[0], c.r[1], c.r[2], c.r[3], c.rd(c.r[13], 4), c.rd(c.r[13] + 4, 4)))
        hooks[SETRECT] = setrect
        cpu = Cpu({CAVE_EOS: code}, hooks=hooks)
        for off, v in ((0x12, X), (0x14, Y), (0x16, W), (0x18, H), (0x1a, A), (0x1c, B), (0x1e, 1)):
            cpu.load(SP + off, struct.pack("<H", v))
        cpu.load(SP + 0xc3c, struct.pack("<I", drawn))
        cpu.load(SP + 0xc30, struct.pack("<I", WIDGET))
        cpu.load(WIDGET, struct.pack("<I", VT)); cpu.load(VT + 0xc8, struct.pack("<I", SETRECT))
        for k in range(0, 0x10, 4):
            cpu.load(SP + k, struct.pack("<I", 0x11111111))
        regs = [rnd.getrandbits(32) for _ in range(16)]
        regs[7], regs[13], regs[4] = 0, SP, 0x40C00000
        cpu.r = regs[:]
        pc = cpu.run(CAVE_EOS, {EOS_RET})
        assert cpu.r[0] == WIDGET and cpu.r[4] == regs[4] and cpu.r[9] == regs[9] and cpu.r[13] == SP
        pt = s12.eye_unpack(A, B)
        valid = drawn == 1 and pt is not None and X <= pt[0] <= X + W and Y <= pt[1] <= Y + H
        if not valid:
            assert calls == [] and cpu.r[7] == 0, (t, calls)
            n_skip += 1
            continue
        if neg:
            assert not any(c[0] in ("rect", "mode", "thick", "contour") for c in calls) and cpu.r[7] == 0
            n_skip += 1
            continue
        k = max(s12.MIN_EDGE, (W * s12.mul16(s12.B2_EDGE)) >> 16)
        w, h = min(k, s12.W_MAX), min(k, s12.H_MAX)
        x0 = max(0, min(pt[0] - (k >> 1), 720 - w)); y0 = max(0, min(pt[1] - (k >> 1), 480 - h))
        xd = (w * 3) + (w * 7 + x0) + 5
        yd = (h * 3) + (h * 11 + y0) + 9
        rect = [c for c in calls if c[0] == "rect"]
        assert len(rect) == 1 and rect[0][1:] == (WIDGET, 0x18, xd & M32, yd & M32, (w * 3 + 1) & 0xFFFF, (h * 3 + 2) & 0xFFFF), \
            (t, rect, (xd, yd, w, h))
        names = [c[0] for c in calls]
        assert names[-3:] == ["mode", "thick", "contour"] and [c[2] for c in calls[-3:]] == [0, EYE_FRAME_THICK, 0]
        assert all(c[1] == 0x40C00000 for c in calls if c[0] in ("c68", "adc", "b00", "c8c", "b24", "cdc", "b64", "color", "clamp"))
        assert cpu.r[7] == 1
        n_draw += 1
    return f"CAVE9B: {n_draw} Augenrahmen gesetzt (Rechteck/Attribute wie Referenz), {n_skip} ohne Wirkung (r7=0; ungueltig/negativ: kein setRect)"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--entries", action="store_true")
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--quick", action="store_true", help="weniger Zufallssequenzen")
    a = ap.parse_args()
    res = build()
    if a.entries:
        for k, v in res.items():
            addr, code, desc = v[:3]
            orig = v[3] if len(v) > 3 else None
            o = f'bytes.fromhex("{orig.hex()}")' if orig else f'b"\\xff"*{len(code)}'
            print(f'    "{k}": (0x{addr:08X}, {o}, bytes.fromhex("{code.hex()}"),\n             "{desc}"),')
        return 0
    if a.check:
        sys.path.insert(0, str(ROOT / "tools"))
        from apply_patch import PATCHES
        bad = 0
        allres = dict(s12.build())
        allres.update(res)
        for k, v in allres.items():
            addr, code = v[0], v[1]
            orig = v[3] if len(v) > 3 else b"\xff" * len(code)
            p = PATCHES.get(k)
            ok = p is not None and p[0] == addr and p[1] == orig and p[2] == code
            print(f"{k:7} {'OK' if ok else 'MISMATCH'}")
            bad += not ok
        return 1 if bad else 0
    print(selftest_ci(res["CAVE3B"][1]))
    print(selftest_hp(res["CAVE8B"][1]))
    print(selftest_eos(res["CAVE9B"][1]))
    print(selftest_scenarios(res["CAVE4C"][1]))
    print(selftest_geom({NEAR_FARTHER: res["CAVE4C"][1],
                         not NEAR_FARTHER: asm(src_eye2(not NEAR_FARTHER), CAVE_EYE2)}))
    st = selftest_eye(res["CAVE4C"][1], n_seq=60 if a.quick else 300)
    print(f"CAVE4C Emulation == Referenz (inkl. Neigung/Hochformat): {st}")
    for k, v in res.items():
        addr, code = v[0], v[1]
        print(f"===== {k} @ 0x{addr:08X}  ({len(code)} B)  {code.hex()}")
        for i in dis(code, addr):
            print(f"  {i.address:08x}  {i.bytes.hex()}  {i.mnemonic:7} {i.op_str}")
    print("Freie Cave-Bereiche (Stufe 13):")
    for f0, f1, d in FREE:
        print(f"  0x{f0:08X}..0x{f1 - 1:08X}  {d}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
