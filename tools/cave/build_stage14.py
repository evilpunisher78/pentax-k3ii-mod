#!/usr/bin/env python3
"""
build_stage14.py — Quelle + Assembler + Selbsttests fuer Stufe 14 "halfpress_diag_focus" (Ver:1.27).
Stand: Fixrunde nach Review (notes/review_s14_*.md), siehe notes/stage14.md.

Stufe 14 = Stufe 13 (L13, unveraendert aus build_stage12/13.py) OHNE HS4C/CAVE8B, plus
  CAVE10/HRDY   H-READY in FUN_02317b40 (Hook 0x02317EC8 = 0x113-Pruefung, NACH f3=1, VOR der 0x113-Nachholung):
                0x113==0 && 0x168==0 && Aufrufer != FUN_023170f8 && f0==1 && kein Gate && MF && S1 && !S2
                -> Lupe ein ueber FUN_02316a4c(this,4,Stufe) wie CAVE1/op4. Zaehler R10 (Durchlaeufe/Oeffnungen).
  CAVE10B/HRDB  dieselbe Logik am Ende von FUN_023181d0 ("LV laeuft wieder", Hook 0x0231832C) fuer die Luecke
                "Aufnahme ohne Screenwechsel"; Zaehler R10B (im Menue angezeigt).
  CAVE11/HS1M   HS1-MF: Lupen-Tabelle Taste 0 (S1-Down bei f0==4) schliesst in MF NICHT mehr (AF: Original).
  CAVED/HDG     Diagnose: Keyhandler-Eingang, Taste 0 in MF -> Gate G1..G11 vorhersagen, Zaehler + Snapshot.
                'E' (S1 bei offener Lupe, in Stufe 14 gewollt) zaehlt getrennt, nicht als Verwurf.
  CAVEV/HVER    Menue [Firmware-Info]: "Ver:" + Version|Code + R10B-Ziffern + Fokus " NNN/MMM" (nur Ziffern,
                Grossbuchstaben, ' ', '/', ':'). Nur FUN_02327584 wird umgebogen.
  CAVEF/HFOC    Fokus-Messung LV-Task (vor FUN_026703cc), MF, kein AF-Lauf; Fenster nur im CAF-Feld-Fall
                (*(lvs+0xa65c)==lvs+0xa660) nach caf schreiben; programmierte Geometrie mitschreiben; Reset auch bei
                Fenster-/Lupenstufenwechsel. KEINE Farbaenderung.

  PYTHONPATH=build/pylib python3 tools/cave/build_stage14.py            # Listing + Selbsttests
  PYTHONPATH=build/pylib python3 tools/cave/build_stage14.py --entries  # Eintraege fuer apply_patch.py
  PYTHONPATH=build/pylib python3 tools/cave/build_stage14.py --check    # Vergleich mit apply_patch.py
Stufen 12/13 bleiben bit-identisch: build_stage12/13.py werden nur importiert, nicht veraendert.
"""
import argparse, random, struct, sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import build_stage12 as s12                     # noqa: E402
import build_stage13 as s13                     # noqa: E402
from armemu import Cpu                           # noqa: E402

ROOT, ROM_BASE = s12.ROOT, s12.ROM_BASE
asm, dis, branch_target = s12.asm, s12.dis, s12.branch_target
UDIV = s12.UDIV
M32 = 0xFFFFFFFF

# ---------------------------------------------------------------------------
# Schalter
# ---------------------------------------------------------------------------
SET_WINDOW = True          # CAVEF: CAF-Feld (a660) nach caf+0x24a8.. schreiben (nie Gesichts-/Tracking-Fenster)
VERSION_TXT = b"1.27"      # nur fuer Selbsttests (die Anzeige liest weiterhin 0x02000164, Patch V27A)

# ---------------------------------------------------------------------------
# Adressen (Capstone-gelesen, Belege notes/stage14.md)
# ---------------------------------------------------------------------------
CAVE_RDY  = 0x02AA1400     # CAVE10  H-READY (FUN_02317b40)
CAVE_S1M  = 0x02AA1600     # CAVE11  HS1-MF
CAVE_RDB  = 0x02AA1640     # CAVE10B H-READY nach "LV laeuft wieder" (FUN_023181d0)
CAVE_DG   = 0x02AA1840     # CAVED   Diagnose Keyhandler
CAVE_VER  = 0x02AA1A80     # CAVEV   Menue-Versionszeile
CAVE_FOC  = 0x02AA1CC0     # CAVEF   Fokus-Messung LV-Task
SLOTS = {CAVE_RDY: 0x200, CAVE_S1M: 0x40, CAVE_RDB: 0x200, CAVE_DG: 0x240, CAVE_VER: 0x240, CAVE_FOC: 0x400}
FREE = [(0x02AA0200, 0x02AA0400, "alter CAVE4-Slot (Stufe 12), unbelegt"),
        (0x02AA0700, 0x02AA0800, "CAVE8/8B-Slot, in Stufe 14 unbelegt (nur 13/13r)"),
        (0x02AA20C0, 0x02AB0000, "frei (0xFF), weiter bis 0x02B9FFFF laut code_cave.md")]

# Hooks
HOOK_RDY, HOOK_RDY_ORIG = 0x02317EC8, "1301d4e5"     # FUN_02317b40: ldrb r0,[r4,#0x113]
RDY_BAD_RET = 0x02317320                             # Rueckkehr in FUN_023170f8 (schliesst danach selbst)
HOOK_RDB, HOOK_RDB_ORIG = 0x0231832C, "2851c4e5"     # FUN_023181d0: strb r5,[r4,#0x128]
HOOK_S1M, HOOK_S1M_ORIG = 0x0232362C, "380000ea"     # Lupen-Tabelle Eintrag 0: b 0x02323714
S1M_AF, KEY_DROP = 0x02323714, 0x023234DC            # Original-Ziel / Keyhandler-Epilog
HOOK_DG, HOOK_DG_ORIG = 0x02323480, "f300d4e5"       # FUN_02323450: ldrb r0,[r4,#0xf3] (G1)
HOOK_VER, HOOK_VER_ORIG = 0x02327644, "79910feb"     # FUN_02327584: bl 0x0270bc30
HOOK_FOC, HOOK_FOC_ORIG = 0x02673CF0, "b5f1ffeb"     # LV-Hauptschleife: bl 0x026703cc
LV_FRAME = 0x026703CC

# Firmware-Helfer (Blatt-Getter, belegt)
F_DE9D4, F_DE600, F_DF3D4 = 0x026DE9D4, 0x026DE600, 0x026DF3D4   # ctrl+0x14==2 / ctrl+8==4 / busy
F_DE328, F_DE918 = 0x026DE328, 0x026DE918                        # AF laeuft (ctrl+0x13 1..4) / cmd 0xd
F_F3BA8, F_MF, F_STUFE = 0x026F3BA8, 0x026F6F1C, 0x026F71B4      # Taste-0x1e-Zustand / 0=MF / Setting 0x93
F_ISON, F_OP, F_HDR = 0x026FF660, 0x02316A4C, 0x0270BC30         # isOn(log) / Lupen-Op / Header-Basis
F_AFBUSY = 0x02663950                                             # lvs: 0x94e6|0x94ea|0x9577|0x9554

# RAM (lvs-relativ; Gesichtseintrag 0 lvs+0x8350, Bereich 0x8360..0x8411 im Original ungenutzt)
MGR_GUARD, MGR_LVS = 0x4041D9E8, 0x4048471C   # static-Guard / Service-Manager 0x40484708 +0x14 = lvs
LVS_VT = 0x02A5EAE4                           # vtable LiveViewService (Ctor FUN_02661d38 @0x02661d64)
FOC_OFF  = 0x8370     # 48 B: 8 Worte mit Pruefwort + 4 Info-Worte (Geometrie, Fenstersignatur)
R10_OFF  = 0x83C8     # 8 B: chk, Zaehler CAVE10
R10B_OFF = 0x83D0     # 8 B: chk, Zaehler CAVE10B
DIAG_OFF = 0x83E4     # 20 B: chk, w1..w4
assert 0x8370 <= FOC_OFF and FOC_OFF + 48 <= R10_OFF and R10_OFF + 8 <= R10B_OFF and R10B_OFF + 8 <= DIAG_OFF
assert DIAG_OFF + 20 <= s13.STATE_OFF and all(x % 4 == 0 for x in (FOC_OFF, R10_OFF, R10B_OFF, DIAG_OFF))
MAGIC_D = (0xD1000000, 0x00A60000)
MAGIC_F = (0xF0000000, 0x00C50000)
MAGIC_R = {R10_OFF: (0xA1000000, 0x00100000), R10B_OFF: (0xA2000000, 0x00200000)}
AFE_CTL = 0x20003000                          # Kontrastdetektor-Steuerregister, Bit0 = Enable

# Fokus-Flags (Bits 0..7 je Frame, 0x100 bis Reset)
FL_MF, FL_ZOOM, FL_BUSY, FL_DETOFF, FL_Y0, FL_MEAS, FL_NVAL, FL_WINCHG = 1, 2, 4, 8, 0x10, 0x20, 0x40, 0x80
FL_TRANS = 0xFF
FL_CHANGED = 0x100

GATES = "ABCDEFGHIJK"   # G1..G11, 'L' = unbekannter f0, 0 = kein Gate


def lohi(v):
    return v & 0xFFFF, v >> 16


def src_lvs(dst, tmp, fail):
    """dst = lvs ueber den Service-Manager, sonst b fail. Pruefung: static-Guard Bit0, Zeiger != 0,
    vtable == LiveViewService."""
    g, m = lohi(MGR_GUARD), lohi(MGR_LVS)
    return f"""
    movw  {tmp}, #{g[0]:#x}
    movt  {tmp}, #{g[1]:#x}
    ldr   {tmp}, [{tmp}]              @ Guard FUN_024f1748 (Bit0 = Manager konstruiert)
    tst   {tmp}, #1
    beq   {fail}
    movw  {tmp}, #{m[0]:#x}
    movt  {tmp}, #{m[1]:#x}
    ldr   {dst}, [{tmp}]              @ [0x40484708+0x14] = lvs (FUN_024f1790 @0x024f18d8)
    cmp   {dst}, #0
    beq   {fail}
    ldr   {tmp}, [{dst}]              @ vtable
    sub   {tmp}, {tmp}, #{LVS_VT & 0xFF000000:#x}
    sub   {tmp}, {tmp}, #{LVS_VT & 0x00FF0000:#x}
    sub   {tmp}, {tmp}, #{LVS_VT & 0x0000FF00:#x}
    subs  {tmp}, {tmp}, #{LVS_VT & 0x000000FF:#x}
    bne   {fail}                      @ != 0x02a5eae4 -> kein LiveViewService
"""


def src_count(off, opened_reg, fail):
    """Zaehlerblock lvs+off: [chk, cnt], cnt = Durchlaeufe mod 10 (Bit 0..7) | Oeffnungen mod 10 (Bit 8..15).
    Benutzt r0-r2, ip. opened_reg != 0 -> Oeffnung zaehlen."""
    m = MAGIC_R[off]
    return f"""
{src_lvs("r2", "r0", fail)}
    add   r2, r2, #{off & 0xFF00:#x}
    add   r2, r2, #{off & 0xFF:#x}
    ldm   r2, {{r0, r1}}
    eor   ip, r1, #{m[0]:#x}
    eor   ip, ip, #{m[1]:#x}
    cmp   ip, r0
    movne r1, #0                     @ ungueltig (Boot/fremd) -> 0
    and   ip, r1, #0xff
    add   ip, ip, #1
    cmp   ip, #10
    moveq ip, #0
    bic   r1, r1, #0xff
    orr   r1, r1, ip                 @ Durchlaeufe mod 10
    cmp   {opened_reg}, #0
    beq   cnt_noopen
    ubfx  ip, r1, #8, #8
    add   ip, ip, #1
    cmp   ip, #10
    moveq ip, #0
    bic   r1, r1, #0xff00
    orr   r1, r1, ip, lsl #8         @ Oeffnungen mod 10
cnt_noopen:
    eor   r0, r1, #{m[0]:#x}
    eor   r0, r0, #{m[1]:#x}
    stm   r2, {{r0, r1}}
"""


def src_ready(variant):
    """variant 'a' = CAVE10 (bl von 0x02317EC8, ersetzt ldrb r0,[r4,#0x113]; Rueckgabe r0 = [0x113]),
    variant 'b' = CAVE10B (bl von 0x0231832C, ersetzt strb r5,[r4,#0x128]; danach liest die Firmware nur r4)."""
    gate = "\n".join(f"""    ldr   r0, [r4, #8]
    bl    {f:#x}                @ {n}
    cmp   r0, #0
    bne   cnt""" for f, n in ((F_DE9D4, "G2 ctrl+0x14==2"), (F_DE600, "G3 ctrl+8==4"), (F_DF3D4, "G4 busy"),
                              (F_DE328, "G7 AF laeuft"), (F_DE918, "G9 cmd 0xd/0x11")))
    r = lohi(RDY_BAD_RET)
    if variant == "a":
        head = f"""
    push  {{r4, r5, r6, lr}}
    mov   r6, #0                     @ geoeffnet?
    ldrb  r5, [r4, #0x113]           @ Original-Instruktion (Rueckgabewert, Flags setzt erst cmp #1 danach)
    cmp   r5, #0
    bne   cnt                        @ 0x113-Nachholung (FUN_023170f8) laeuft gleich -> nichts tun
    ldr   r0, [sp, #{16 + 0x3c:#x}]          @ Ruecksprungadresse von FUN_02317b40 ([sp+0x3c] im 0x40-Frame)
    movw  r1, #{r[0]:#x}
    movt  r1, #{r[1]:#x}
    cmp   r0, r1
    beq   cnt                        @ Aufruf aus FUN_023170f8 (schliesst die Lupe danach selbst)
"""
        tail_ret = "    mov   r0, r5\n"
        off = R10_OFF
    else:
        head = f"""
    strb  r5, [r4, #0x128]           @ Original-Instruktion
    push  {{r4, r5, r6, lr}}
    mov   r6, #0
    ldrb  r0, [r4, #0x113]
    cmp   r0, #0
    bne   cnt                        @ Nachhol-Ereignis offen -> nichts tun
"""
        tail_ret = ""
        off = R10B_OFF
    return head + f"""
    ldrb  r0, [r4, #0x168]
    cmp   r0, #0
    bne   cnt                        @ Movie-Hinweis offen -> Firmware behandelt ihn
    ldrb  r0, [r4, #0xf0]
    cmp   r0, #1
    bne   cnt                        @ nur Normalzustand
    ldrb  r0, [r4, #0xf3]
    cmp   r0, #0
    beq   cnt                        @ G1
    ldr   r0, [r4, #8]
    cmp   r0, #0
    beq   cnt
    ldr   r0, [r4, #0xb4]
    cmp   r0, #0
    beq   cnt
{gate}
    ldr   r0, [r4, #0xb4]
    bl    {F_F3BA8:#x}                @ G6 Taste-0x1e-Zustand
    cmp   r0, #0
    bne   cnt
    ldr   r0, [r4, #0xb4]
    bl    {F_MF:#x}                   @ 0 = MF
    cmp   r0, #0
    bne   cnt
    mov   r0, #0
    mov   r1, #0
    bl    {F_ISON:#x}                 @ isOn(logisch 0 = S1)
    cmp   r0, #0
    beq   cnt
    mov   r0, #1
    mov   r1, #0
    bl    {F_ISON:#x}                 @ isOn(logisch 1 = S2): Ausloesung laeuft -> nicht oeffnen
    cmp   r0, #0
    bne   cnt
    ldr   r0, [r4, #0xb4]
    bl    {F_STUFE:#x}                @ Lupenstufe (Setting 0x93), wie 0x02323DE4..0x02323DF0
    and   r2, r0, #0xff
    mov   r1, #4
    mov   r0, r4
    bl    {F_OP:#x}                   @ FUN_02316a4c(this, 4, Stufe) = op4 (Patch C / HLUP-Auge)
    mov   r6, #1
cnt:
{src_count(off, "r6", "done")}
done:
{tail_ret}    pop   {{r4, r5, r6, pc}}
"""


def src_rdy():
    return src_ready("a")


def src_rdb():
    return src_ready("b")


# ---------------------------------------------------------------------------
# CAVE11 (HS1-MF): "b" von Lupen-Tabelle 0x0232362C (Taste 0, f0==4). r4=this, sb=0; r0-r3/ip/lr tot.
# ---------------------------------------------------------------------------
def src_s1m():
    return f"""
    ldr   r0, [r4, #0xb4]
    bl    {F_MF:#x}
    cmp   r0, #0
    beq   {KEY_DROP:#x}              @ MF: S1-Down in offener Lupe ignorieren (Schliessen nur S1-los/OK)
    b     {S1M_AF:#x}                @ AF: Original (AF-ON? sonst op3)
"""


# ---------------------------------------------------------------------------
# CAVED (Diagnose): "bl" von 0x02323480 (ersetzt ldrb r0,[r4,#0xf3]). r4=this, sb=Taste; r0-r3/ip/lr tot.
# DIAG (lvs+0x83e4): +0 chk = w1^w2^w3^w4^MAGIC_D, +4 w1 = Gate | Verwuerfe<<8 (max 99) | S1-Downs<<16,
# +8 w2 = f0 | f3<<8 | ctrl+8<<16 | ctrl+0x13<<24 (letzter Verwurf), +0xc w3 = ctrl+0x14 | ctrl+0x11<<8 |
# ctrl+0x19<<16 | ok<<24 (max 255), +0x10 w4 = 'E'-Faelle (S1 bei offener Lupe, max 0xffff).
# ---------------------------------------------------------------------------
def src_dg():
    def g(letter, body):
        return f"    mov   r5, #{ord(letter):#x}               @ '{letter}'\n{body}"
    return f"""
    push  {{r4, r5, r6, r7, r8, r9, r10, lr}}
    cmp   sb, #0
    bne   out
    ldr   r0, [r4, #0xb4]
    cmp   r0, #0
    beq   out                        @ Screen noch nicht angebunden (NIEDRIG-1)
    bl    {F_MF:#x}
    cmp   r0, #0
    bne   out                        @ nur MF
    ldr   r6, [r4, #8]               @ ctrl
    cmp   r6, #0
    beq   out
{g("A", '''    ldrb  r0, [r4, #0xf3]
    cmp   r0, #0
    beq   rec''')}
{g("B", f'''    mov   r0, r6
    bl    {F_DE9D4:#x}
    cmp   r0, #0
    bne   rec''')}
{g("C", f'''    mov   r0, r6
    bl    {F_DE600:#x}
    cmp   r0, #0
    bne   rec''')}
{g("D", f'''    mov   r0, r6
    bl    {F_DF3D4:#x}
    cmp   r0, #0
    bne   rec''')}
{g("E", '''    ldrb  r0, [r4, #0xf0]
    cmp   r0, #4
    beq   rec''')}
{g("F", f'''    ldr   r0, [r4, #0xb4]
    bl    {F_F3BA8:#x}
    cmp   r0, #0
    bne   rec''')}
{g("G", f'''    mov   r0, r6
    bl    {F_DE328:#x}
    cmp   r0, #0
    bne   rec''')}
{g("H", '''    ldrb  r0, [r4, #0xf0]
    cmp   r0, #2
    cmpne r0, #3
    beq   rec''')}
{g("I", f'''    mov   r0, r6
    bl    {F_DE918:#x}
    cmp   r0, #0
    bne   rec''')}
    ldrb  r0, [r4, #0xf0]
    mov   r5, #0x4a                  @ 'J' G10 f0==0
    cmp   r0, #0
    beq   rec
    mov   r5, #0x4b                  @ 'K' G11 f0==5
    cmp   r0, #5
    beq   rec
    mov   r5, #0                     @ kein Gate -> CAVE1 oeffnet
    cmp   r0, #1
    beq   rec
    mov   r5, #0x4c                  @ 'L' unbekannter f0
rec:
{src_lvs("r7", "r0", "out")}
    add   r7, r7, #{DIAG_OFF & 0xFF00:#x}
    add   r7, r7, #{DIAG_OFF & 0xFF:#x}         @ D = lvs+{DIAG_OFF:#x}
    ldm   r7, {{r0, r1, r2, r3, r9}}
    eor   ip, r1, r2
    eor   ip, ip, r3
    eor   ip, ip, r9
    eor   ip, ip, #{MAGIC_D[0]:#x}
    eor   ip, ip, #{MAGIC_D[1]:#x}
    cmp   ip, r0
    movne r1, #0                     @ ungueltig (Boot/fremd) -> neu
    movne r2, #0
    movne r3, #0
    movne r9, #0
    add   r1, r1, #0x10000           @ S1-Downs (MF) +1
    cmp   r5, #0
    bne   notok
    lsr   r8, r3, #24
    cmp   r8, #0xff
    addlo r3, r3, #0x1000000         @ ok +1 (saettigend)
    b     store
notok:
    cmp   r5, #0x45                  @ 'E': S1 bei offener Lupe (HS1-MF, gewollt) -> kein Verwurf
    bne   drop
    movw  r8, #0xffff
    cmp   r9, r8
    addlo r9, r9, #1
    b     store
drop:
    and   r8, r1, #0xff00
    cmp   r8, #0x6300
    addlo r1, r1, #0x100             @ Verwuerfe +1 (max 99)
    bic   r1, r1, #0xff
    orr   r1, r1, r5                 @ letztes Gate
    ldrb  r2, [r4, #0xf0]
    ldrb  r8, [r4, #0xf3]
    orr   r2, r2, r8, lsl #8
    ldrb  r8, [r6, #8]
    orr   r2, r2, r8, lsl #16
    ldrb  r8, [r6, #0x13]
    orr   r2, r2, r8, lsl #24
    and   r3, r3, #0xff000000
    ldrb  r8, [r6, #0x14]
    orr   r3, r3, r8
    ldrb  r8, [r6, #0x11]
    orr   r3, r3, r8, lsl #8
    ldrb  r8, [r6, #0x19]
    orr   r3, r3, r8, lsl #16
store:
    eor   r0, r1, r2
    eor   r0, r0, r3
    eor   r0, r0, r9
    eor   r0, r0, #{MAGIC_D[0]:#x}
    eor   r0, r0, #{MAGIC_D[1]:#x}
    stm   r7, {{r0, r1, r2, r3, r9}}
out:
    ldrb  r0, [r4, #0xf3]            @ Original-Instruktion
    pop   {{r4, r5, r6, r7, r8, r9, r10, pc}}
"""


# ---------------------------------------------------------------------------
# CAVEV (Menue): "bl" von 0x02327644 in FUN_02327584 (ersetzt bl 0x0270bc30). Danach: ldr r0,[r0,#8];
# str r0,[sp,#0x14]; Text ab S+0x10 an FUN_0270b4bc. S+0x18..S+0x23 (12 B) frei bis sprintf 0x02327688.
# Text: "Ver:" V4 [" " R O " " FOK]  (max 15 Zeichen nach "Ver:", NUL spaetestens S+0x23)
#   V4  = "1.27" bzw. Gate + ' ' + 2 Ziffern (Verwuerfe ohne 'E')
#   R O = CAVE10B Durchlaeufe mod 10, Oeffnungen mod 10 ("00" wenn Block ungueltig)
#   FOK = n_cur hex3 + ('/' Werte aendern sich | ':' konstant) + n_max hex3, sonst ein Buchstabe:
#         N nie/kein Frame seit Reset, M nicht MF, Z AF/LV beschaeftigt, X Detektor aus, Y Helligkeit 0
# Zeichenvorrat: Ziffern, Grossbuchstaben, ' ', '.', '/', ':' (NIEDRIG-3).
# ---------------------------------------------------------------------------
def src_ver_full():
    mb = MAGIC_R[R10B_OFF]
    return f"""
    push  {{r4, r5, r6, r7, r8, r9, r10, lr}}
    add   r8, sp, #32                @ S = sp des Aufrufers
    bl    {F_HDR:#x}                  @ Header-Basis (0x0200015C), wie Original
    ldr   r5, [r0, #8]               @ "1.27" (0x02000164, Patch V27A)
    mov   r0, #0
    strb  r0, [r8, #0x18]            @ Standard: nichts anhaengen
{src_lvs("r7", "r0", "fin")}
@ ---- Diagnose: Verwuerfe > 0 -> Gate + ' ' + 2 Ziffern
    add   r6, r7, #{DIAG_OFF & 0xFF00:#x}
    add   r6, r6, #{DIAG_OFF & 0xFF:#x}
    ldm   r6, {{r0, r1, r2, r3, r4}}
    eor   ip, r1, r2
    eor   ip, ip, r3
    eor   ip, ip, r4
    eor   ip, ip, #{MAGIC_D[0]:#x}
    eor   ip, ip, #{MAGIC_D[1]:#x}
    cmp   ip, r0
    bne   rb
    ubfx  r2, r1, #8, #8             @ Verwuerfe
    cmp   r2, #0
    beq   rb
    and   r5, r1, #0xff              @ Gate-Buchstabe
    orr   r5, r5, #0x2000            @ ' '
    mov   r3, #0x30                  @ Zehner
tens:
    cmp   r2, #10
    subhs r2, r2, #10
    addhs r3, r3, #1
    bhs   tens
    orr   r5, r5, r3, lsl #16
    add   r2, r2, #0x30
    orr   r5, r5, r2, lsl #24
rb:
@ ---- CAVE10B-Zaehler: " RO "
    mov   r0, #0x20
    strb  r0, [r8, #0x18]
    strb  r0, [r8, #0x1b]
    add   r6, r7, #{R10B_OFF & 0xFF00:#x}
    add   r6, r6, #{R10B_OFF & 0xFF:#x}
    ldm   r6, {{r0, r1}}
    eor   ip, r1, #{mb[0]:#x}
    eor   ip, ip, #{mb[1]:#x}
    cmp   ip, r0
    movne r1, #0
    and   r0, r1, #0xff
    cmp   r0, #9
    movhi r0, #9
    add   r0, r0, #0x30
    strb  r0, [r8, #0x19]
    ubfx  r0, r1, #8, #8
    cmp   r0, #9
    movhi r0, #9
    add   r0, r0, #0x30
    strb  r0, [r8, #0x1a]
    add   r3, r8, #0x1c              @ Schreibzeiger Fokusteil (S+0x1c..S+0x23)
@ ---- Fokus
    add   r6, r7, #{FOC_OFF & 0xFF00:#x}
    add   r6, r6, #{FOC_OFF & 0xFF:#x}
    ldm   r6, {{r0, r1, r2, r4, r6, r9, r10, ip}}   @ chk ncur nmax nmin Y frames flags sig
    eor   lr, r1, r2
    eor   lr, lr, r4
    eor   lr, lr, r6
    eor   lr, lr, r9
    eor   lr, lr, r10
    eor   lr, lr, ip
    eor   lr, lr, #{MAGIC_F[0]:#x}
    eor   lr, lr, #{MAGIC_F[1]:#x}
    mov   r4, #0x4e                  @ 'N' nie gemessen / kein Frame seit Reset
    cmp   lr, r0
    bne   one
    mov   r4, #0x4d                  @ 'M' nicht MF
    tst   r10, #{FL_MF}
    beq   one
    mov   r4, #0x5a                  @ 'Z' AF/LV beschaeftigt
    tst   r10, #{FL_BUSY}
    bne   one
    mov   r4, #0x58                  @ 'X' Detektor aus
    tst   r10, #{FL_DETOFF}
    bne   one
    mov   r4, #0x59                  @ 'Y' Helligkeit 0
    tst   r10, #{FL_Y0}
    bne   one
    mov   r4, #0x4e                  @ 'N'
    cmp   r9, #0
    beq   one
    mov   r0, r1
    bl    hex3                       @ n aktuell
    mov   r0, #0x3a                  @ ':' Werte konstant
    tst   r10, #{FL_CHANGED}
    movne r0, #0x2f                  @ '/' Werte aendern sich
    strb  r0, [r3]
    add   r3, r3, #1
    mov   r0, r2
    bl    hex3                       @ n max seit Reset
    b     nul
one:
    strb  r4, [r3]
    add   r3, r3, #1
nul:
    mov   r0, #0
    strb  r0, [r3]
fin:
    str   r5, [r8, #0x14]
    add   r0, r8, #0xc               @ ldr r0,[r0,#8] im Aufrufer liest S+0x14
    pop   {{r4, r5, r6, r7, r8, r9, r10, pc}}
@ r0 = Wert (saettigend 0xfff) -> 3 Hexziffern (Grossbuchstaben) nach [r3], r3 += 3
hex3:
    push  {{r1, r2}}
    movw  r1, #0xfff
    cmp   r0, r1
    movhi r0, r1
    mov   r1, #8
hexl:
    lsr   r2, r0, r1
    and   r2, r2, #0xf
    add   r2, r2, #0x30
    cmp   r2, #0x3a
    addhs r2, r2, #7
    strb  r2, [r3]
    add   r3, r3, #1
    subs  r1, r1, #4
    bpl   hexl
    pop   {{r1, r2}}
    bx    lr
"""


# ---------------------------------------------------------------------------
# CAVEF (Fokus-Messung): "bl" von 0x02673CF0 (ersetzt bl 0x026703cc). r0=r4=lvs, r1-r3 und [sp],[sp+4],[sp+8]
# = Argumente von FUN_026703cc. push {r0-r11,ip,lr} (56 B), arbeiten, pop, "b 0x026703cc" (lr=0x02673cf4).
# FOC (lvs+0x8370): +0 chk, +4 n_cur, +8 n_max, +0xc n_min, +0x10 Y, +0x14 Frames seit Reset, +0x18 Flags,
# +0x1c sig (H+V+Y), chk = XOR(+4..+0x1c)^MAGIC_F. Info (ohne Pruefwort, nur MF/nicht busy aktualisiert):
# +0x20 caf+0x249c (W px) | caf+0x24a0<<16 (H px), +0x24 caf+0x24a4 (X px) | caf+0x24a6<<16 (Y px),
# +0x28 caf+0x5c (Fensteranzahl) | Mag lvs+0x9c28<<16, +0x2c Fenstersignatur (gew. + progr. Fenster + Mag).
# Reset (n_max=0, n_min=~0, Frames=0, CHANGED=0) bei MF/AF-Wechsel, Lupe auf/zu, Signaturwechsel.
# ---------------------------------------------------------------------------
def src_foc():
    win = f"""
@ ---- Messfenster: nur wenn aktives Fenster das CAF-Feld ist (*(lvs+0xa65c) == lvs+0xa660; review MITTEL-1)
    add   r0, r4, #0xa600
    ldr   r0, [r0, #0x5c]
    add   lr, r4, #0xa600
    add   lr, lr, #0x60
    cmp   r0, lr
    bne   nowin
    ldr   r1, [r0]
    ldr   r2, [r0, #4]
    ldrh  r3, [r0, #8]
    ldrh  ip, [r0, #0xa]
    cmp   r1, #720
    movhi r1, #720
    cmp   r2, #480
    movhi r2, #480
    cmp   r1, #0
    cmpne r2, #0
    beq   nowin
    rsb   lr, r1, #720
    cmp   r3, lr
    movhi r3, lr
    rsb   lr, r2, #480
    cmp   ip, lr
    movhi ip, lr
    add   r0, r4, #0x9700
    ldr   r0, [r0, #0x54]            @ caf = *(lvs+0x9754)
    cmp   r0, #0
    beq   nowin
    add   r0, r0, #0x2400
    ldr   lr, [r0, #0xa8]
    cmp   lr, r1
    strne r1, [r0, #0xa8]            @ caf+0x24a8 W
    ldr   lr, [r0, #0xac]
    cmp   lr, r2
    strne r2, [r0, #0xac]            @ caf+0x24ac H
    ldrh  lr, [r0, #0xb0]
    cmp   lr, r3
    strhne r3, [r0, #0xb0]           @ caf+0x24b0 X
    ldrh  lr, [r0, #0xb2]
    cmp   lr, ip
    strhne ip, [r0, #0xb2]           @ caf+0x24b2 Y
nowin:
""" if SET_WINDOW else ""
    ctl = lohi(AFE_CTL)
    return f"""
    push  {{r0, r1, r2, r3, r4, r5, r6, r7, r8, r9, r10, r11, ip, lr}}
    mov   r11, #0                    @ Modus-/Status-Bits dieses Frames
    add   r10, r4, #{FOC_OFF & 0xFF00:#x}
    add   r10, r10, #{FOC_OFF & 0xFF:#x}        @ F = lvs+{FOC_OFF:#x}
    add   r0, r4, #0xac00
    ldr   r0, [r0, #0x8c]            @ cam = *(lvs+0xac8c)
    bl    {F_MF:#x}
    cmp   r0, #0
    bne   p2                         @ AF: nichts messen (Reset bei Wechsel in Phase 2)
    orr   r11, r11, #{FL_MF}
    add   r0, r4, #0x9c00
    ldrh  r9, [r0, #0x28]            @ Zoom-Mag lvs+0x9c28 (0x100 = keine Lupe)
    cmp   r9, #0x100
    orrne r11, r11, #{FL_ZOOM}
    mov   r0, r4
    bl    {F_AFBUSY:#x}               @ FUN_02663950: CAF-Start/-Lauf/Sperre
    cmp   r0, #0
    orrne r11, r11, #{FL_BUSY}
    bne   p2
{win}
@ ---- programmierte Geometrie + Fenstersignatur (review MITTEL-2)
    add   r0, r4, #0x9700
    ldr   r0, [r0, #0x54]            @ caf
    cmp   r0, #0
    beq   nogeo
    ldrh  ip, [r0, #0x5c]            @ Fensteranzahl (1/9/15/21)
    orr   ip, ip, r9, lsl #16        @ | Mag
    add   r1, r0, #0x2400
    ldr   r2, [r1, #0x9c]            @ W px (u32)
    ldr   r3, [r1, #0xa0]            @ H px (u32)
    uxth  r2, r2
    orr   r2, r2, r3, lsl #16
    ldrh  r3, [r1, #0xa4]            @ X px
    ldrh  r0, [r1, #0xa6]            @ Y px
    orr   r3, r3, r0, lsl #16
    str   r2, [r10, #0x20]
    str   r3, [r10, #0x24]
    str   ip, [r10, #0x28]
    eor   r2, r2, r3, lsl #1
    eor   r2, r2, ip, lsl #2
    ldr   r0, [r1, #0xa8]            @ gewuenschtes Fenster W/H/X/Y
    eor   r2, r2, r0, lsl #3
    ldr   r0, [r1, #0xac]
    eor   r2, r2, r0, lsl #13
    ldrh  r0, [r1, #0xb0]
    eor   r2, r2, r0, lsl #7
    ldrh  r0, [r1, #0xb2]
    eor   r2, r2, r0, lsl #19
    ldr   r0, [r10, #0x2c]
    cmp   r0, r2
    orrne r11, r11, #{FL_WINCHG}
    strne r2, [r10, #0x2c]
nogeo:
    movw  r0, #{ctl[0]:#x}
    movt  r0, #{ctl[1]:#x}
    ldr   r0, [r0]                   @ 0x20003000: Bit0 = Detektor an (FUN_0273f7f4)
    tst   r0, #1
    orreq r11, r11, #{FL_DETOFF}
    beq   p2
    add   r0, r4, #0x9700
    ldr   r0, [r0, #0x54]            @ caf
    cmp   r0, #0
    beq   p2
    ldr   r0, [r0, #0x44]
    cmp   r0, #0
    beq   p2
    ldr   r0, [r0, #0xc]             @ hw = FUN_027dc768(caf+0x44)
    cmp   r0, #0
    beq   p2
    ldr   r0, [r0, #0x1c]            @ Fenster 0 = FUN_0273fec8(hw,0)
    cmp   r0, #0
    beq   p2
    ldr   r0, [r0]                   @ Registerblock
    cmp   r0, #0
    beq   p2
    ldr   r1, [r0, #0x28]            @ AFDATAH0 (FUN_02740bb4)
    ldr   r2, [r0, #0x30]            @ AFDATAV  (FUN_02740bcc)
    ldr   r6, [r0, #0x1c]            @ AFDATAS = Y (FUN_02740b88)
    lsr   r1, r1, #4                 @ >>4 wie FUN_027985ec
    lsr   r2, r2, #4
    lsr   r6, r6, #4
    add   r1, r1, r2                 @ H+V
    add   r7, r1, r6                 @ sig
    orr   r11, r11, #{FL_MEAS}
    cmp   r6, #0
    orreq r11, r11, #{FL_Y0}
    beq   p2
    mov   r0, r1
    mov   r1, r6
norm:
    cmp   r0, #0x800000              @ (H+V)<<8 muss in 32 Bit passen
    blo   div
    lsr   r0, r0, #1
    lsr   r1, r1, #1
    b     norm
div:
    cmp   r1, #0
    moveq r1, #1
    lsl   r0, r0, #8
    bl    {UDIV:#x}
    mov   r5, r0                     @ n
    orr   r11, r11, #{FL_NVAL}
p2:
@ ---- Phase 2: Statistik (keine Aufrufe)
    ldm   r10, {{r0, r1, r2, r3, r4, r8, r9, ip}}   @ chk ncur nmax nmin Y frames flags sig
    eor   lr, r1, r2
    eor   lr, lr, r3
    eor   lr, lr, r4
    eor   lr, lr, r8
    eor   lr, lr, r9
    eor   lr, lr, ip
    eor   lr, lr, #{MAGIC_F[0]:#x}
    eor   lr, lr, #{MAGIC_F[1]:#x}
    cmp   lr, r0
    beq   valid
    mov   r1, #0
    mov   r4, #0
    mov   ip, #0
    mov   r9, #0
    b     reset
valid:
    tst   r11, #{FL_WINCHG}
    bne   reset
    eor   r0, r9, r11
    tst   r0, #{FL_MF | FL_ZOOM}
    beq   noreset
reset:
    mov   r2, #0                     @ n_max
    mvn   r3, #0                     @ n_min
    mov   r8, #0                     @ Frames
    bic   r9, r9, #{FL_CHANGED}
noreset:
    bic   r9, r9, #{FL_TRANS}
    orr   r9, r9, r11
    tst   r11, #{FL_MEAS}
    beq   store
    add   r8, r8, #1
    cmp   r8, #1
    beq   first
    cmp   r7, ip
    orrne r9, r9, #{FL_CHANGED}
first:
    mov   ip, r7
    mov   r4, r6
    tst   r11, #{FL_NVAL}
    beq   store
    mov   r1, r5
    cmp   r5, r2
    movhi r2, r5
    cmp   r5, r3
    movlo r3, r5
store:
    eor   r0, r1, r2
    eor   r0, r0, r3
    eor   r0, r0, r4
    eor   r0, r0, r8
    eor   r0, r0, r9
    eor   r0, r0, ip
    eor   r0, r0, #{MAGIC_F[0]:#x}
    eor   r0, r0, #{MAGIC_F[1]:#x}
    stm   r10, {{r0, r1, r2, r3, r4, r8, r9, ip}}
    pop   {{r0, r1, r2, r3, r4, r5, r6, r7, r8, r9, r10, r11, ip, lr}}
    b     {LV_FRAME:#x}
"""


ROUTINES = [
    ("CAVE10", CAVE_RDY, src_rdy,
     "Cave H-READY (FUN_02317b40, Hook 0x02317ec8): 0x113==0 && 0x168==0 && Aufrufer != FUN_023170f8 && f0==1 && "
     "kein Gate && MF && S1 && !S2 -> FUN_02316a4c(this,4,Stufe); Rueckgabe [this+0x113]; Zaehler lvs+0x83c8"),
    ("CAVE11", CAVE_S1M, src_s1m,
     "Cave HS1-MF: Lupen-Tabelle Taste 0 (S1-Down, f0==4): MF -> verwerfen (0x023234dc), AF -> Original 0x02323714"),
    ("CAVE10B", CAVE_RDB, src_rdb,
     "Cave H-READY nach 'LV laeuft wieder' (FUN_023181d0, Hook 0x0231832c): strb r5,[r4,#0x128] + Logik wie CAVE10 "
     "(ohne Aufrufertest); Zaehler lvs+0x83d0 (Menue)"),
    ("CAVED", CAVE_DG, src_dg,
     "Cave Diagnose Halbdruck: Keyhandler-Eingang, Taste 0 in MF -> Gate G1..G11 vorhersagen ('E' getrennt), Zaehler + "
     "Snapshot nach lvs+0x83e4 (20 B, Pruefwort; lvs ueber Service-Manager, vtable-geprueft)"),
    ("CAVEV", CAVE_VER, src_ver_full,
     "Cave Menue-Versionszeile (FUN_02327584): 'Ver:1.27 RO NNN/MMM' bzw. Diagnosecode 'D 03' statt 1.27; "
     "nur Ziffern/Grossbuchstaben/' '/'/'/':'; Header-Getter FUN_0270bc30 und 0x02000164 unveraendert"),
    ("CAVEF", CAVE_FOC, src_foc,
     "Cave Fokus-Messung LV-Task (vor FUN_026703cc): MF && !FUN_02663950 -> CAF-Feld (nur a65c==a660) nach "
     "caf+0x24a8.., Geometrie/Signatur, Detektor H/V/Y, n=(H+V)*256/Y, Statistik lvs+0x8370 (48 B)"),
]
HOOKS = [
    ("HRDY", HOOK_RDY, HOOK_RDY_ORIG, f"bl {CAVE_RDY:#x}", CAVE_RDY, 0xE, True,
     "FUN_02317b40 nach f3=1: ldrb r0,[r4,#0x113] -> bl CAVE10 (H-READY, vor der 0x113-Nachholung)"),
    ("HRDB", HOOK_RDB, HOOK_RDB_ORIG, f"bl {CAVE_RDB:#x}", CAVE_RDB, 0xE, True,
     "FUN_023181d0 ('LV laeuft wieder'): strb r5,[r4,#0x128] -> bl CAVE10B"),
    ("HS1M", HOOK_S1M, HOOK_S1M_ORIG, f"b {CAVE_S1M:#x}", CAVE_S1M, 0xE, False,
     "FUN_02323450 Lupen-Tabelle 0x0232362C Eintrag Taste 0: b 0x02323714 -> b CAVE11 (HS1-MF)"),
    ("HDG", HOOK_DG, HOOK_DG_ORIG, f"bl {CAVE_DG:#x}", CAVE_DG, 0xE, True,
     "FUN_02323450 G1: ldrb r0,[r4,#0xf3] -> bl CAVED (Diagnose, liefert f3 zurueck)"),
    ("HVER", HOOK_VER, HOOK_VER_ORIG, f"bl {CAVE_VER:#x}", CAVE_VER, 0xE, True,
     "FUN_02327584 (Menue Firmware-Info): bl 0x0270bc30 -> bl CAVEV (Versionszeile mit Diagnose/Fokus)"),
    ("HFOC", HOOK_FOC, HOOK_FOC_ORIG, f"bl {CAVE_FOC:#x}", CAVE_FOC, 0xE, True,
     "LV-Hauptschleife 0x02673cf0: bl 0x026703cc -> bl CAVEF (Fokus-Messung, springt nach 0x026703cc weiter)"),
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
    assert branch_target(bytes.fromhex(HOOK_S1M_ORIG), HOOK_S1M)[0] == S1M_AF
    assert branch_target(bytes.fromhex(HOOK_VER_ORIG), HOOK_VER)[0] == F_HDR
    assert branch_target(bytes.fromhex(HOOK_FOC_ORIG), HOOK_FOC)[0] == LV_FRAME
    assert rd(RDY_BAD_RET - 4, 4) == asm("bl 0x2317b40", RDY_BAD_RET - 4), "0x0231731c ist kein bl FUN_02317b40"
    assert rd(F_HDR, 8) == bytes.fromhex("34019fe51eff2fe1") and rd(0x0270BD6C, 4) == struct.pack("<I", 0x0200015C)
    assert rd(0x02662B74, 4) == struct.pack("<I", LVS_VT), "LVS_VT-Literal"
    assert rd(0x024F21B4, 8) == struct.pack("<II", MGR_GUARD, MGR_LVS - 0x14), "Manager-Literale"
    used = [(v[0], v[0] + len(v[1])) for v in res.values() if len(v) == 3]
    for k, a, fn, _ in s12.ROUTINES:
        if k in ("CAVE5", "CAVE6", "CAVE7"):
            used.append((a, a + len(asm(fn(), a))))
    for k, a, fn, _ in s13.ROUTINES:
        if k in ("CAVE3B", "CAVE9B", "CAVE4C"):
            used.append((a, a + len(asm(fn(), a))))
    used += [(0x02AA0000, 0x02AA0014), (0x02AA0020, 0x02AA0044)]          # CAVE1, CAVE2
    used.sort()
    for (a0, a1), (b0, b1) in zip(used, used[1:]):
        assert a1 <= b0, f"Cave-Ueberlappung {a0:#x}..{a1:#x} / {b0:#x}"
    for f0, f1, _ in FREE:
        assert all(a1 <= f0 or a0 >= f1 for a0, a1 in used), f"Frei-Bereich {f0:#x} belegt"
    return res


# ---------------------------------------------------------------------------
# Selbsttests (armemu)
# ---------------------------------------------------------------------------
SP0 = 0x40F00000
THIS, CTRL, LVS, CAF = 0x40200000, 0x40300000, 0x40100000, 0x40400000
SETOBJ = 0x40500000
GARBAGE = 0xDEADBEEF
ALLOWED_CHARS = set(b"0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ ./:")


def w32(cpu, a, v):
    cpu.load(a, struct.pack("<I", v & M32))


def rdmem(cpu, a, n):
    return bytes(cpu.rd8(a + i) for i in range(n))


def mk_hook(ret, log=None, name=None, clobber=True):
    def h(c):
        if log is not None:
            log.append((name, c.r[0], c.r[1], c.r[2]))
        c.r[0] = ret(c) if callable(ret) else ret
        if clobber:
            c.r[1], c.r[2], c.r[3], c.r[12] = GARBAGE, GARBAGE ^ 1, GARBAGE ^ 2, GARBAGE ^ 3
    return h


def check_callee_saved(cpu, before, sp):
    for i in range(4, 12):
        assert cpu.r[i] == before[i], f"r{i} {cpu.r[i]:#x} != {before[i]:#x}"
    assert cpu.r[13] == sp, f"sp {cpu.r[13]:#x}"


def foreign_writes(cpu, lo, hi):
    return [(a, n, v) for rw, a, n, v in cpu.trace_mem if rw == "w" and not lo <= a < hi]


def setup_lvs(cpu, ok=True, guard=1, vt=LVS_VT):
    w32(cpu, MGR_GUARD, guard)
    w32(cpu, MGR_LVS, LVS if ok else 0)
    w32(cpu, LVS, vt)


def cnt_chk(off, cnt):
    m = MAGIC_R[off]
    return cnt ^ m[0] ^ m[1]


def ref_count(off, mem, opened):
    chk, cnt = mem
    if cnt_chk(off, cnt) != chk:
        cnt = 0
    r, o = cnt & 0xFF, (cnt >> 8) & 0xFF
    r = (r + 1) % 10 if r + 1 != 10 else 0
    if opened:
        o = (o + 1) if o + 1 != 10 else 0
    cnt = (cnt & ~0xFFFF) | r | o << 8
    return (cnt_chk(off, cnt), cnt)


def selftest_ready(code, variant, n_rand=4000, seed=14):
    rnd = random.Random(seed + (variant == "b"))
    base_addr = CAVE_RDY if variant == "a" else CAVE_RDB
    hook = HOOK_RDY if variant == "a" else HOOK_RDB
    off = R10_OFF if variant == "a" else R10B_OFF
    names = ["ret_bad", "p113", "p168", "f0", "f3", "de9d4", "de600", "df3d4", "de328", "de918", "f3ba8", "af",
             "s1", "s2", "ctrl0", "cam0"]
    base = dict(ret_bad=0, p113=0, p168=0, f0=1, f3=1, de9d4=0, de600=0, df3d4=0, de328=0, de918=0, f3ba8=0, af=0,
                s1=1, s2=0, ctrl0=0, cam0=0)
    cases = [dict(base)]
    for k in names:
        c = dict(base)
        c[k] = {"f0": 4, "f3": 0, "s1": 0}.get(k, 1)
        cases.append(c)
    for _ in range(n_rand):
        c = {k: int(rnd.random() < 0.12) for k in names}
        c["f0"] = rnd.choice((1, 1, 1, 0, 4, 5))
        c["f3"] = 0 if rnd.random() < 0.1 else 1
        c["s1"] = 0 if rnd.random() < 0.15 else 1
        c["p113"] = rnd.choice((0, 0, 0, 0, 1, 2))
        c["p168"] = rnd.choice((0, 0, 0, 1))
        cases.append(c)
    mem = (0, 0)
    opens = 0
    for i, c in enumerate(cases):
        log = []
        ison = lambda cc: (c["s1"] * 0x55) if cc.r[0] == 0 else (c["s2"] * 7 if cc.r[0] == 1 else 99)
        hooks = {F_DE9D4: mk_hook(c["de9d4"], log, "de9d4"), F_DE600: mk_hook(c["de600"], log, "de600"),
                 F_DF3D4: mk_hook(c["df3d4"], log, "df3d4"), F_DE328: mk_hook(c["de328"], log, "de328"),
                 F_DE918: mk_hook(c["de918"], log, "de918"), F_F3BA8: mk_hook(c["f3ba8"], log, "f3ba8"),
                 F_MF: mk_hook(c["af"], log, "mf"), F_ISON: mk_hook(ison, log, "ison"),
                 F_STUFE: mk_hook(0x1203, log, "stufe"), F_OP: mk_hook(0, log, "op")}
        cpu = Cpu({base_addr: code}, hooks=hooks)
        cpu.r = [0x1000 + k for k in range(16)]
        cpu.r[4], cpu.r[11], cpu.r[13], cpu.r[14] = THIS, 0, SP0, hook + 4
        cpu.r[5] = 1 if variant == "a" else rnd.randrange(3)
        before = list(cpu.r)
        cpu.load(THIS + 0x113, bytes([c["p113"]]))
        cpu.load(THIS + 0x168, bytes([c["p168"]]))
        cpu.load(THIS + 0xF0, bytes([c["f0"]]))
        cpu.load(THIS + 0xF3, bytes([c["f3"]]))
        cpu.load(THIS + 0x128, b"\x77")
        w32(cpu, THIS + 8, 0 if c["ctrl0"] else CTRL)
        w32(cpu, THIS + 0xB4, 0 if c["cam0"] else SETOBJ)
        w32(cpu, SP0 + 0x3C, RDY_BAD_RET if c["ret_bad"] else 0x02319464)
        lv_ok = rnd.random() > 0.05
        setup_lvs(cpu, lv_ok)
        if rnd.random() < 0.02:
            mem = (rnd.getrandbits(32), rnd.getrandbits(32))
        cpu.load(LVS + off, struct.pack("<II", *mem))
        pc = cpu.run(base_addr, {hook + 4})
        assert pc == hook + 4
        check_callee_saved(cpu, before, SP0)
        if variant == "a":
            assert cpu.r[0] == c["p113"], "Rueckgabe != [this+0x113]"
        else:
            assert cpu.rd8(THIS + 0x128) == before[5] & 0xFF, "strb r5,[r4,#0x128] nicht nachgebildet"
        ok = ((variant == "b" or not c["ret_bad"]) and c["p113"] == 0 and c["p168"] == 0 and c["f0"] == 1 and
              c["f3"] != 0 and not c["ctrl0"] and not c["cam0"] and
              not any(c[k] for k in ("de9d4", "de600", "df3d4", "de328", "de918", "f3ba8", "af")) and
              c["s1"] and not c["s2"])
        ops = [e for e in log if e[0] == "op"]
        if ok:
            assert ops == [("op", THIS, 4, 0x03)], ops
            isons = [e[1:3] for e in log if e[0] == "ison"]
            assert isons == [(0, 0), (1, 0)], isons
            opens += 1
        else:
            assert not ops, (c, log)
        for e in log:
            if e[0] in ("de9d4", "de600", "df3d4", "de328", "de918"):
                assert e[1] == CTRL
            if e[0] in ("f3ba8", "mf", "stufe"):
                assert e[1] == SETOBJ
        exp = ref_count(off, mem, ok) if lv_ok else mem
        got = struct.unpack("<II", rdmem(cpu, LVS + off, 8))
        assert got == exp, (i, c, [hex(x) for x in got], [hex(x) for x in exp])
        mem = got
        allowed = [(SP0 - 16, SP0), (LVS + off, LVS + off + 8), (THIS + 0x128, THIS + 0x129)]
        for rw, a, n_, v in cpu.trace_mem:
            if rw == "w":
                assert any(lo <= a < hi for lo, hi in allowed), hex(a)
    nm = "CAVE10" if variant == "a" else "CAVE10B"
    return (f"{nm}: {len(cases)} Faelle, op4(this,4,Stufe&0xff) genau bei allen Bedingungen ({opens}x), S2-Gate, "
            f"Zaehler mod 10 == Referenz, " + ("r0=[0x113]" if variant == "a" else "strb 0x128 nachgebildet"))


def selftest_s1m(code):
    for mf in (0, 1):
        cpu = Cpu({CAVE_S1M: code}, hooks={F_MF: mk_hook(0 if mf else 1)})
        cpu.r = [0x2000 + i for i in range(16)]
        cpu.r[4], cpu.r[9], cpu.r[13] = THIS, 0, SP0
        before = list(cpu.r)
        w32(cpu, THIS + 0xB4, SETOBJ)
        pc = cpu.run(CAVE_S1M, {KEY_DROP, S1M_AF})
        assert pc == (KEY_DROP if mf else S1M_AF)
        check_callee_saved(cpu, before, SP0)
        assert not any(rw == "w" for rw, *_ in cpu.trace_mem)
    return "CAVE11: MF -> 0x023234dc (verwerfen), AF -> 0x02323714 (Original), keine Schreibzugriffe"


def ref_gate(s):
    if s["f3"] == 0: return "A"
    if s["de9d4"]: return "B"
    if s["de600"]: return "C"
    if s["df3d4"]: return "D"
    if s["f0"] == 4: return "E"
    if s["f3ba8"]: return "F"
    if s["de328"]: return "G"
    if s["f0"] in (2, 3): return "H"
    if s["de918"]: return "I"
    if s["f0"] == 0: return "J"
    if s["f0"] == 5: return "K"
    if s["f0"] == 1: return None
    return "L"


def diag_chk(w1, w2, w3, w4):
    return w1 ^ w2 ^ w3 ^ w4 ^ MAGIC_D[0] ^ MAGIC_D[1]


def ref_diag(mem, s, key, af, cam0, ctrl0):
    if key != 0 or af or cam0 or ctrl0:
        return mem
    chk, w1, w2, w3, w4 = mem
    if diag_chk(w1, w2, w3, w4) != chk:
        w1 = w2 = w3 = w4 = 0
    w1 = (w1 + 0x10000) & M32
    g = ref_gate(s)
    if g is None:
        if (w3 >> 24) < 255:
            w3 += 1 << 24
    elif g == "E":
        if w4 < 0xFFFF:
            w4 += 1
    else:
        if ((w1 >> 8) & 0xFF) < 99:
            w1 += 0x100
        w1 = (w1 & ~0xFF) | ord(g)
        w2 = s["f0"] | s["f3"] << 8 | s["c8"] << 16 | s["c13"] << 24
        w3 = (w3 & 0xFF000000) | s["c14"] | s["c11"] << 8 | s["c19"] << 16
    w1, w3 = w1 & M32, w3 & M32
    return (diag_chk(w1, w2, w3, w4), w1, w2, w3, w4)


def selftest_dg(code, n=3000, seed=141):
    rnd = random.Random(seed)
    mem = (0, 0, 0, 0, 0)
    stats = {}
    for i in range(n):
        key = 0 if rnd.random() < 0.8 else rnd.choice((1, 5, 0x1d, 0x1e))
        af = rnd.random() < 0.1
        cam0, ctrl0 = rnd.random() < 0.03, rnd.random() < 0.03
        s = dict(f3=0 if rnd.random() < 0.08 else 1, f0=rnd.choice((0, 1, 1, 1, 2, 3, 4, 5, 7)),
                 **{k: int(rnd.random() < 0.08) for k in ("de9d4", "de600", "df3d4", "f3ba8", "de328", "de918")},
                 c8=rnd.randrange(256), c13=rnd.randrange(256), c14=rnd.randrange(256), c11=rnd.randrange(256),
                 c19=rnd.randrange(256))
        lv_ok = rnd.random() > 0.03
        if rnd.random() < 0.01:
            mem = tuple(rnd.getrandbits(32) for _ in range(5))
        log = []
        hooks = {F_DE9D4: mk_hook(s["de9d4"], log, "de9d4"), F_DE600: mk_hook(s["de600"], log, "de600"),
                 F_DF3D4: mk_hook(s["df3d4"], log, "df3d4"), F_DE328: mk_hook(s["de328"], log, "de328"),
                 F_DE918: mk_hook(s["de918"], log, "de918"), F_F3BA8: mk_hook(s["f3ba8"], log, "f3ba8"),
                 F_MF: mk_hook(1 if af else 0, log, "mf")}
        cpu = Cpu({CAVE_DG: code}, hooks=hooks)
        cpu.r = [0x3000 + k for k in range(16)]
        cpu.r[4], cpu.r[9], cpu.r[13], cpu.r[14] = THIS, key, SP0, HOOK_DG + 4
        before = list(cpu.r)
        cpu.load(THIS + 0xF0, bytes([s["f0"]]))
        cpu.load(THIS + 0xF3, bytes([s["f3"]]))
        w32(cpu, THIS + 8, 0 if ctrl0 else CTRL)
        w32(cpu, THIS + 0xB4, 0 if cam0 else SETOBJ)
        if not ctrl0:
            cpu.load(CTRL + 8, bytes([s["c8"]]))
            cpu.load(CTRL + 0x13, bytes([s["c13"]]))
            cpu.load(CTRL + 0x14, bytes([s["c14"], 0, 0, 0]))
            cpu.load(CTRL + 0x11, bytes([s["c11"]]))
            cpu.load(CTRL + 0x19, bytes([s["c19"]]))
        setup_lvs(cpu, lv_ok)
        cpu.load(LVS + DIAG_OFF, struct.pack("<5I", *mem))
        cpu.run(CAVE_DG, {HOOK_DG + 4})
        check_callee_saved(cpu, before, SP0)
        assert cpu.r[0] == s["f3"], "r0 != f3"
        exp = ref_diag(mem, s, key, af, cam0, ctrl0) if lv_ok else mem
        got = struct.unpack("<5I", rdmem(cpu, LVS + DIAG_OFF, 20))
        assert got == exp, (i, s, key, af, [hex(x) for x in got], [hex(x) for x in exp])
        fw = foreign_writes(cpu, SP0 - 32, SP0)
        assert all(LVS + DIAG_OFF <= a < LVS + DIAG_OFF + 20 for a, *_ in fw), fw
        if cam0:
            assert log == [], "Aufruf trotz [this+0xb4]==0"
        mem = got
        if key == 0 and not af and lv_ok and not cam0 and not ctrl0:
            g = ref_gate(s) or "ok"
            stats[g] = stats.get(g, 0) + 1
    for guard, vt in ((0, LVS_VT), (1, LVS_VT + 4)):
        cpu = Cpu({CAVE_DG: code}, hooks={F_MF: mk_hook(0), F_DE9D4: mk_hook(1)})
        cpu.r = [0] * 16
        cpu.r[4], cpu.r[13], cpu.r[14] = THIS, SP0, HOOK_DG + 4
        cpu.load(THIS + 0xF3, b"\x01"); w32(cpu, THIS + 8, CTRL); w32(cpu, THIS + 0xB4, SETOBJ)
        cpu.load(CTRL + 8, bytes(0x20))
        setup_lvs(cpu, True, guard, vt)
        cpu.run(CAVE_DG, {HOOK_DG + 4})
        assert not foreign_writes(cpu, SP0 - 32, SP0)
    return (f"CAVED: {n} Tastendruecke == Referenz (Gate-Reihenfolge, 'E' getrennt, Null-Checks, Zaehler, Snapshot, "
            f"Pruefwort, Guard/vtable); Verteilung {dict(sorted(stats.items()))}")


def foc_chk(v):
    x = MAGIC_F[0] ^ MAGIC_F[1]
    for a in v:
        x ^= a
    return x


def ref_ver(diag, r10b, foc, lv_ok, ver=VERSION_TXT):
    if not lv_ok:
        return b"Ver:" + ver
    v = ver
    chk, w1, w2, w3, w4 = diag
    if diag_chk(w1, w2, w3, w4) == chk and (w1 >> 8) & 0xFF:
        c = (w1 >> 8) & 0xFF
        v = bytes([w1 & 0xFF, 0x20, 0x30 + c // 10, 0x30 + c % 10])
    cnt = r10b[1] if cnt_chk(R10B_OFF, r10b[1]) == r10b[0] else 0
    ro = bytes([0x30 + min(cnt & 0xFF, 9), 0x30 + min((cnt >> 8) & 0xFF, 9)])
    if foc_chk(foc[1:8]) != foc[0]:
        f = b"N"
    else:
        ncur, nmax, fr, fl = foc[1], foc[2], foc[5], foc[6]
        h = lambda x: b"%03X" % min(x, 0xFFF)
        if not fl & FL_MF: f = b"M"
        elif fl & FL_BUSY: f = b"Z"
        elif fl & FL_DETOFF: f = b"X"
        elif fl & FL_Y0: f = b"Y"
        elif fr == 0: f = b"N"
        else: f = h(ncur) + (b"/" if fl & FL_CHANGED else b":") + h(nmax)
    return b"Ver:" + v + b" " + ro + b" " + f


def selftest_ver(code, n=2000, seed=142):
    rnd = random.Random(seed)
    samples = set()
    for i in range(n):
        lv_ok = rnd.random() > 0.1
        w1 = rnd.choice((0, ord(rnd.choice(GATES + "L")) | rnd.randrange(100) << 8 | rnd.getrandbits(16) << 16))
        w2, w3, w4 = rnd.getrandbits(32), rnd.getrandbits(32), rnd.getrandbits(16)
        diag = (diag_chk(w1, w2, w3, w4) if rnd.random() > 0.1 else rnd.getrandbits(32), w1, w2, w3, w4)
        cnt = rnd.choice((rnd.randrange(10) | rnd.randrange(10) << 8, rnd.getrandbits(32)))
        r10b = (cnt_chk(R10B_OFF, cnt) if rnd.random() > 0.1 else rnd.getrandbits(32), cnt)
        fv = [rnd.choice((rnd.randrange(0x400), rnd.getrandbits(32))), rnd.choice((0, rnd.randrange(0x2000))),
              rnd.getrandbits(32), rnd.getrandbits(20), rnd.choice((0, rnd.randrange(1000))),
              rnd.getrandbits(9), rnd.getrandbits(32)]
        foc = [foc_chk(fv) if rnd.random() > 0.1 else rnd.getrandbits(32)] + fv + [rnd.getrandbits(32) for _ in range(4)]
        cpu = Cpu({CAVE_VER: code}, hooks={F_HDR: mk_hook(0x0200015C)})
        cpu.r = [0x4000 + k for k in range(16)]
        cpu.r[13], cpu.r[14] = SP0, HOOK_VER + 4
        before = list(cpu.r)
        cpu.load(0x0200015C + 8, VERSION_TXT)
        cpu.load(SP0 + 0x10, b"Ver:0.00\0\0\0\0" + b"0.00\0\0\0\0" + b"0.00\0\0\0\0")
        setup_lvs(cpu, lv_ok)
        cpu.load(LVS + DIAG_OFF, struct.pack("<5I", *diag))
        cpu.load(LVS + R10B_OFF, struct.pack("<II", *r10b))
        cpu.load(LVS + FOC_OFF, struct.pack("<12I", *[x & M32 for x in foc]))
        cpu.run(CAVE_VER, {HOOK_VER + 4})
        check_callee_saved(cpu, before, SP0)
        assert cpu.r[0] == SP0 + 0xC
        word = rdmem(cpu, cpu.r[0] + 8, 4)
        cpu.load(SP0 + 0x14, word)
        buf = rdmem(cpu, SP0 + 0x10, 20)
        assert b"\0" in buf, "kein NUL innerhalb S+0x10..S+0x23"
        txt = buf.split(b"\0")[0]
        exp = ref_ver(diag, r10b, foc, lv_ok)
        assert txt == exp, (txt, exp)
        assert set(txt[4:]) <= ALLOWED_CHARS, txt
        assert len(txt) - 4 <= 15
        fw = foreign_writes(cpu, SP0 - 40, SP0)
        assert all(SP0 + 0x14 <= a < SP0 + 0x24 for a, *_ in fw), [hex(a) for a, *_ in fw]
        if len(samples) < 8 and (i < 4 or txt[4:5] in GATES.encode()):
            samples.add(txt.decode())
    return f"CAVEV: {n} Faelle == Referenz, Zeichenvorrat ok, <=15 Zeichen nach 'Ver:'; Beispiele {sorted(samples)}"


def ref_geo(caf_fields, mag):
    """caf_fields: dict mit w,h (u32), x,y (u16), n (u16), rw,rh (u32), rx,ry (u16) -> (gw,gxy,gn,wsig)."""
    gw = (caf_fields["w"] & 0xFFFF) | (caf_fields["h"] << 16) & M32
    gxy = caf_fields["x"] | caf_fields["y"] << 16
    gn = caf_fields["n"] | mag << 16
    s = gw ^ ((gxy << 1) & M32) ^ ((gn << 2) & M32)
    s ^= (caf_fields["rw"] << 3) & M32
    s ^= (caf_fields["rh"] << 13) & M32
    s ^= (caf_fields["rx"] << 7) & M32
    s ^= (caf_fields["ry"] << 19) & M32
    return gw & M32, gxy, gn, s & M32


def ref_foc(state, info, fr, geo):
    """state = 8 Worte; info = 4 Worte (gw,gxy,gn,wsig); geo = None oder Tupel (gw,gxy,gn,wsig) -> (state', info')."""
    chk, ncur, nmax, nmin, y, frames, flags, sig = state
    info = list(info)
    m = 0
    n = sg = yv = None
    if fr["mf"]:
        m |= FL_MF
        if fr["mag"] != 0x100:
            m |= FL_ZOOM
        if fr["busy"]:
            m |= FL_BUSY
        else:
            if geo is not None:
                info[0:3] = geo[0:3]
                if info[3] != geo[3]:
                    m |= FL_WINCHG
                    info[3] = geo[3]
            if not fr["ctl"] & 1:
                m |= FL_DETOFF
            elif fr["chain_ok"]:
                H, V, S = (fr["H"] >> 4), (fr["V"] >> 4), (fr["S"] >> 4)
                hv = (H + V) & M32
                sg, yv = (hv + S) & M32, S
                m |= FL_MEAS
                if S == 0:
                    m |= FL_Y0
                else:
                    a, b = hv, S
                    while a >= 0x800000:
                        a >>= 1; b >>= 1
                    n = ((a << 8) & M32) // (b or 1)
                    m |= FL_NVAL
    if foc_chk([ncur, nmax, nmin, y, frames, flags, sig]) != chk:
        ncur = y = sig = flags = 0
        reset = True
    else:
        reset = bool(m & FL_WINCHG) or bool((flags ^ m) & (FL_MF | FL_ZOOM))
    if reset:
        nmax, nmin, frames = 0, M32, 0
        flags &= ~FL_CHANGED
    flags = (flags & ~FL_TRANS) | m
    if m & FL_MEAS:
        frames = (frames + 1) & M32
        if frames != 1 and sg != sig:
            flags |= FL_CHANGED
        sig, y = sg, yv
        if n is not None:
            ncur = n
            nmax, nmin = max(nmax, n), min(nmin, n)
    v = [ncur, nmax, nmin, y, frames, flags, sig]
    return [foc_chk(v)] + v, info


def selftest_foc(code, n_seq=150, n_frames=40, seed=143):
    rnd = random.Random(seed)
    A660 = LVS + 0xA660
    OTHER = LVS + 0xA6BC
    REGS_HW = [0x40700000, 0x40710000, 0x40720000, 0x40730000]
    nmeas = nwin = nreset_w = 0
    for q in range(n_seq):
        state = [0] * 8 if rnd.random() < 0.5 else [rnd.getrandbits(32) for _ in range(8)]
        info = [rnd.getrandbits(32) for _ in range(4)]
        cafw = [rnd.randrange(800), rnd.randrange(600), rnd.randrange(800), rnd.randrange(600)]
        prog = dict(w=rnd.getrandbits(32), h=rnd.getrandbits(32), x=rnd.randrange(0x10000), y=rnd.randrange(0x10000),
                    n=rnd.choice((1, 9, 15, 21)))
        last = None
        for f in range(n_frames):
            fr = dict(mf=rnd.random() > 0.15, mag=rnd.choice((0x100, 0x100, 0x100, 0x200, 0x400, 0xff)),
                      busy=rnd.random() < 0.1, ctl=rnd.choice((1, 1, 1, 0, 3)), chain_ok=rnd.random() > 0.05,
                      H=rnd.choice((rnd.getrandbits(16), rnd.getrandbits(32))), V=rnd.getrandbits(rnd.choice((8, 20, 32))),
                      S=rnd.choice((0, rnd.getrandbits(8), rnd.getrandbits(24), rnd.getrandbits(32))))
            if last and rnd.random() < 0.5:
                fr["H"], fr["V"], fr["S"], fr["mag"] = last["H"], last["V"], last["S"], last["mag"]
            last = fr
            if rnd.random() < 0.1:
                prog.update(x=rnd.randrange(0x10000), n=rnd.choice((1, 9, 15, 21)))
            ptr = rnd.choice((A660, A660, A660, OTHER, 0))
            win = dict(W=rnd.choice((0, rnd.randrange(1000), cafw[0])), H=rnd.choice((0, rnd.randrange(700), cafw[1])),
                       X=rnd.choice((rnd.randrange(0x10000), cafw[2])), Y=rnd.choice((rnd.randrange(0x10000), cafw[3])))
            caf_ok = rnd.random() > 0.03
            log = []

            def udiv(c):
                assert c.r[1] != 0
                c.r[0] = c.r[0] // c.r[1]
                c.r[1], c.r[2], c.r[3], c.r[12] = GARBAGE, 1, 2, 3
            hooks = {F_MF: mk_hook(0 if fr["mf"] else 1, log, "mf"), F_AFBUSY: mk_hook(int(fr["busy"]), log, "busy"),
                     UDIV: udiv}
            cpu = Cpu({CAVE_FOC: code}, hooks=hooks)
            cpu.r = [0x5000 + k for k in range(16)]
            cpu.r[0] = cpu.r[4] = LVS
            cpu.r[13], cpu.r[14] = SP0, HOOK_FOC + 4
            before = list(cpu.r)
            for k in range(3):
                w32(cpu, SP0 + 4 * k, 0x7700 + k)
            w32(cpu, LVS + 0xAC8C, SETOBJ)
            cpu.load(LVS + 0x9C28, struct.pack("<H", fr["mag"]))
            w32(cpu, LVS + 0xA65C, ptr)
            cpu.load(A660, struct.pack("<IIHH", win["W"], win["H"], win["X"], win["Y"]))
            cpu.load(OTHER, struct.pack("<IIHH", 99, 99, 9, 9))
            w32(cpu, LVS + 0x9754, CAF if caf_ok else 0)
            cpu.load(CAF + 0x5C, struct.pack("<H", prog["n"]))
            cpu.load(CAF + 0x249C, struct.pack("<IIHH", prog["w"], prog["h"], prog["x"], prog["y"]))
            cpu.load(CAF + 0x24A8, struct.pack("<IIHH", *cafw))
            w32(cpu, AFE_CTL, fr["ctl"])
            w32(cpu, CAF + 0x44, REGS_HW[0])
            w32(cpu, REGS_HW[0] + 0xC, REGS_HW[1])
            w32(cpu, REGS_HW[1] + 0x1C, REGS_HW[2])
            w32(cpu, REGS_HW[2], REGS_HW[3] if fr["chain_ok"] else 0)
            w32(cpu, REGS_HW[3] + 0x28, fr["H"])
            w32(cpu, REGS_HW[3] + 0x30, fr["V"])
            w32(cpu, REGS_HW[3] + 0x1C, fr["S"])
            cpu.load(LVS + FOC_OFF, struct.pack("<12I", *state, *info))
            pc = cpu.run(CAVE_FOC, {LV_FRAME})
            assert pc == LV_FRAME
            assert cpu.r == before[:15] + [LV_FRAME], "Register beim Weitersprung != Eintritt"
            assert all(cpu.rd(SP0 + 4 * k, 4) == 0x7700 + k for k in range(3)), "Stack-Argumente veraendert"
            # Fenster-Referenz
            ew = list(cafw)
            active = fr["mf"] and not fr["busy"]
            if SET_WINDOW and active and ptr == A660 and caf_ok:
                W, H = min(win["W"], 720), min(win["H"], 480)
                if W and H:
                    ew = [W, H, min(win["X"], 720 - W), min(win["Y"], 480 - H)]
                    nwin += ew != cafw
            gotw = list(struct.unpack("<IIHH", rdmem(cpu, CAF + 0x24A8, 12)))
            assert gotw == ew, (gotw, ew, win, ptr)
            cafw = gotw
            geo = None
            if active and caf_ok:
                geo = ref_geo(dict(w=prog["w"], h=prog["h"], x=prog["x"], y=prog["y"], n=prog["n"],
                                   rw=ew[0], rh=ew[1], rx=ew[2], ry=ew[3]), fr["mag"])
            fr2 = dict(fr)
            fr2["chain_ok"] = fr["chain_ok"] and caf_ok
            exp_s, exp_i = ref_foc(state, info, fr2, geo)
            got = list(struct.unpack("<12I", rdmem(cpu, LVS + FOC_OFF, 48)))
            assert got[:8] == exp_s and got[8:] == exp_i, (q, f, fr, [hex(x) for x in got], [hex(x) for x in exp_s + exp_i])
            nreset_w += bool(got[6] & FL_WINCHG)
            state, info = got[:8], got[8:]
            nmeas += bool(got[6] & FL_NVAL)
            allowed = [(LVS + FOC_OFF, LVS + FOC_OFF + 48), (CAF + 0x24A8, CAF + 0x24B4), (SP0 - 56, SP0)]
            for rw, a, n_, v in cpu.trace_mem:
                if rw == "w":
                    assert any(lo <= a < hi for lo, hi in allowed), hex(a)
            names = [e[0] for e in log]
            assert names == (["mf"] if not fr["mf"] else ["mf", "busy"])
    return (f"CAVEF: {n_seq}x{n_frames} Frames == Referenz (Reset inkl. Fenster-/Mag-Wechsel {nreset_w}x, Status, n, "
            f"Geometrie, Fenster nur bei a65c==a660: {nwin}x geschrieben), {nmeas} mit n")


def selftest_context():
    """Unabhaengige Pruefung der Konstanten/Hook-Umgebungen gegen das Original-Image (Capstone)."""
    img = (ROOT / "build/fwdc230b_dec.bin").read_bytes()
    rd32 = lambda a: struct.unpack_from("<I", img, a - ROM_BASE)[0]
    from capstone import Cs, CS_ARCH_ARM, CS_MODE_ARM
    md = Cs(CS_ARCH_ARM, CS_MODE_ARM)
    D = lambda a, b: {i.address: f"{i.mnemonic} {i.op_str}" for i in md.disasm(img[a - ROM_BASE:b - ROM_BASE], a)}
    ins = D(0x024F18CC, 0x024F18E0)
    assert ins[0x024F18D4] == "bl #0x2661d38" and ins[0x024F18D8] == "str r0, [r4, #0x14]" and ins[0x024F18CC] == "movw r0, #0xd388"
    ins = D(0x02661D5C, 0x02661D68)
    assert ins[0x02661D64] == "str r1, [r0]" and rd32(0x02661D5C + 8 + 0xE10) == LVS_VT
    # FUN_02317b40: f3=1, dann 0x113-Pruefung (Hook), cmp #1, bne 0x02317ee8; Frame 0x30+0x10
    ins = D(0x02317B40, 0x02317B50)
    assert ins[0x02317B40] == "push {r0, r1, r2, r4, r5, r6, r7, r8, sb, sl, fp, lr}" and ins[0x02317B4C] == "sub sp, sp, #0x10"
    ins = D(0x02317EC4, 0x02317EF0)
    assert ins[0x02317EC4] == "strb r5, [r4, #0xf3]" and ins[0x02317EC8] == "ldrb r0, [r4, #0x113]"
    assert ins[0x02317ECC] == "cmp r0, #1" and ins[0x02317ED0] == "bne #0x2317ee8" and ins[0x02317EE4] == "bl #0x23170f8"
    # FUN_023181d0: Frame push 4, r5=0 ab 0x023181ec, Hook strb r5,[r4,#0x128], danach nur r4
    ins = D(0x023181D0, 0x02318350)
    assert ins[0x023181D0] == "push {r4, r5, r6, lr}" and ins[0x023181EC] == "mov r5, #0"
    assert ins[0x023181E8] == "beq #0x2318330"
    assert all(not v.split()[1].startswith("r5") or k == 0x023181EC for k, v in ins.items() if 0x023181EC <= k < 0x0231832C
               and v.split()[0] in ("mov", "ldr", "ldrb", "add", "sub", "pop")), "r5 neu geschrieben?"
    assert ins[0x0231832C] == "strb r5, [r4, #0x128]" and ins[0x02318330] == "ldr r0, [r4, #8]"
    assert ins[0x02318344] == "pop {r4, r5, r6, lr}" and ins[0x02318348] == "b #0x26deb40"
    ins = D(0x02319690, 0x02319694)
    assert ins[0x02319690] == "bl #0x23181d0"
    ins = D(0x02323DE0, 0x02323DF8)
    assert ins[0x02323DE8] == "bl #0x26da5e4" and ins[0x02323DEC] == "bl #0x26f71b4" and ins[0x02323DF0] == "and sl, r0, #0xff"
    assert img[0x026DA5E4 - ROM_BASE:0x026DA5EC - ROM_BASE] == bytes.fromhex("b40090e51eff2fe1")
    ins = D(0x02327640, 0x02327664)
    assert ins[0x02327648] == "ldr r0, [r0, #8]" and ins[0x02327650] == "str r0, [sp, #0x14]" and ins[0x0232765C] == "add r1, sp, #0x10"
    ins = D(0x02673CEC, 0x02673CF8)
    assert ins[0x02673CEC] == "mov r0, r4" and ins[0x02673CF4] == "mov r0, sb"
    return ("Original-Kontext (Capstone): lvs-Manager/vtable, FUN_02317b40-Frame + 0x113-Hookstelle, FUN_023181d0 "
            "(r5=0, danach nur r4), Stufen-Getter, Menue-Puffer, LV-Schleife ok")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--entries", action="store_true")
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--quick", action="store_true")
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
        for k, v in res.items():
            addr, code = v[0], v[1]
            orig = v[3] if len(v) > 3 else b"\xff" * len(code)
            p = PATCHES.get(k)
            ok = p is not None and p[0] == addr and p[1] == orig and p[2] == code
            print(f"{k:7} {'OK' if ok else 'MISMATCH'}")
            bad += not ok
        return 1 if bad else 0
    q = a.quick
    print(selftest_context())
    print(selftest_ready(res["CAVE10"][1], "a", n_rand=800 if q else 4000))
    print(selftest_ready(res["CAVE10B"][1], "b", n_rand=800 if q else 4000))
    print(selftest_s1m(res["CAVE11"][1]))
    print(selftest_dg(res["CAVED"][1], n=800 if q else 3000))
    print(selftest_ver(res["CAVEV"][1], n=500 if q else 2000))
    print(selftest_foc(res["CAVEF"][1], n_seq=40 if q else 150))
    for k, v in res.items():
        addr, code = v[0], v[1]
        print(f"===== {k} @ 0x{addr:08X}  ({len(code)} B)  {code.hex()}")
        for i in dis(code, addr):
            print(f"  {i.address:08x}  {i.bytes.hex()}  {i.mnemonic:7} {i.op_str}")
    print("Freie Cave-Bereiche (Stufe 14):")
    for f0, f1, d in FREE:
        print(f"  0x{f0:08X}..0x{f1 - 1:08X}  {d}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
