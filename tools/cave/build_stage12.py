#!/usr/bin/env python3
"""
build_stage12.py — Quelle + Assembler fuer Stufe 12 "face_eye_af" (Ver:1.21).

Einzige Quelle der Cave-Bytes fuer die apply_patch.py-Eintraege
CAVE4/HEYE, CAVE5/HEYZ, CAVE6/HCAF, CAVE7/HLUP (siehe notes/stage12_face_eye_af.md).

  PYTHONPATH=build/pylib python3 tools/cave/build_stage12.py            # Listing + Hex + Selbsttest
  PYTHONPATH=build/pylib python3 tools/cave/build_stage12.py --entries  # Python-Eintraege fuer apply_patch.py
  PYTHONPATH=build/pylib python3 tools/cave/build_stage12.py --check    # Vergleich mit tools/apply_patch.py
(keystone liegt dauerhaft unter build/pylib; Aufruf aus dem Projektwurzelverzeichnis)

Assembliert mit keystone (ARM, LE) an der Zieladresse, liest mit Capstone gegen,
prueft Originalbytes der Hook-Stellen und 0xFF im Cave (build/fwdc230b_dec.bin) sowie
die Sprungziele jedes Hook-Branches.

Alle Routinen ARM-Modus (Hook-Umgebung 0x0231/0x0266/0x0267 ist ARM). Einziger Aufruf:
FUN_02712c44 = __aeabi_uidiv (ARM, r0/r1 -> r0, zerstoert nur r0-r3/ip).
"""
import argparse, re, sys
from pathlib import Path

from keystone import Ks, KS_ARCH_ARM, KS_MODE_ARM
from capstone import Cs, CS_ARCH_ARM, CS_MODE_ARM

ROOT = Path(__file__).resolve().parents[2]
ROM_BASE = 0x02000000

# ---------------------------------------------------------------------------
# Justierbare Konstanten (am Body nachstellen, dann neu bauen + apply_patch.py aktualisieren)
# Brueche num/den werden als (v * ceil(num*65536/den)) >> 16 gerechnet (keine Division).
# ---------------------------------------------------------------------------
EYE_FIRST       = 1        # 1: Auge1 (FDS-Record +0x1c, vermutl. bildlinks) zuerst; 2: Auge2 (+0x2c) zuerst
EYE_FALLBACK    = True     # bevorzugtes Auge ungueltig (w==0) -> anderes Auge versuchen
B2_EDGE         = (3, 8)   # B2: Augenfenster quadratisch, Kante = max(MIN_EDGE, W*3/8)
B3_W            = (5, 8)   # B3: Teilfenster Breite  = max(MIN_EDGE, W*5/8)
B3_H            = (1, 2)   # B3: Teilfenster Hoehe   = max(MIN_EDGE, H/2)
B3_CY           = (2, 5)   # B3: Mitte y = Y + H*2/5 (Augenlinie); Mitte x = X + W/2
LUPE_CY         = (2, 5)   # B4: Lupen-Fallback (kein Auge) y = Y + H*2/5, x = X + W/2
MIN_EDGE        = 48       # Mindestkante CAF-Fenster (= Firmware-Fallback 0x30)
CLAMP_X0, CLAMP_X1 = 0, 720    # CAF-Fenster X in [0, 720-w] (= Engine-Klemmung FUN_02799edc; Review CAF MITTEL-1)
CLAMP_Y0, CLAMP_Y1 = 0, 480    # CAF-Fenster Y in [0, 480-h]
W_MAX, H_MAX    = 720, 480     # CAF-Fenster w <= 720, h <= 480
assert W_MAX <= CLAMP_X1 - CLAMP_X0 and H_MAX <= CLAMP_Y1 - CLAMP_Y0

# Packschema Augenpunkt in Eintrag 0 +0x0a/+0x0c (je u16), Review ramfield MITTEL-1/2:
#   c  = (((ex | ey<<10) + HASH_K0) * HASH_K mod 2^32) >> 19   (13 Bit, multiplikativer Hash,
#        Fibonacci-Konstante; obere Bits haengen von allen Eingangsbits ab)
#   +0x0a = ex | (c & 0x3f) << 10        (ex < 1024)
#   +0x0c = ey | (c >> 6)   << 9         (ey <  512)
#   ungueltig = 0/0 (c(0,0) != 0 -> besteht die Pruefung nie). Beide Haelften tragen Hash-Bits,
#   Halbwort-Mischungen zweier Frames und Stack-Muell fallen mit ~1-2^-13 durch; Mischungen
#   benachbarter Punkte (Bewegung +-8 px) im Selbsttest nie akzeptiert (lineare Hashes taten das zu ~2 %).
HASH_K, HASH_K0 = 0x9E3779B1, 0x5A5

# ---------------------------------------------------------------------------
# Adressen
# ---------------------------------------------------------------------------
UDIV        = 0x02712C44   # __aeabi_uidiv (ARM)
CAVE_EYE    = 0x02AA0200   # Slot 0x200: Augen-Producer (FDS/LV-Service-Kontext, FUN_026639a0)
CAVE_EYEZ   = 0x02AA0400   # Slot 0x020: Augenfeld loeschen, wenn keine Gesichter
CAVE_CAF    = 0x02AA0420   # Slot 0x1E0: CAF-Fenster B2/B3 (LV-Task, FUN_02670c50)
CAVE_LUPE   = 0x02AA0600   # Slot 0x100: Lupe MF Gesicht -> Auge (GUI, FUN_02316a4c)
SLOTS = {CAVE_EYE: 0x200, CAVE_EYEZ: 0x20, CAVE_CAF: 0x1E0, CAVE_LUPE: 0x100}

HOOK_EYE, HOOK_EYE_ORIG, EYE_RET   = 0x02663DF0, "a40000ea", 0x02664088  # b 0x02664088
HOOK_EYEZ, HOOK_EYEZ_ORIG          = 0x02664140, "5053c0e5"              # strb r5,[r0,#0x350]
HOOK_CAF, HOOK_CAF_ORIG            = 0x026710BC, "0a0807eb"              # bl 0x028330ec (strh r1,[r0,#0xa])
HOOK_LUPE, HOOK_LUPE_ORIG          = 0x02316C20, "0300000a"              # beq 0x02316c34
LUPE_AF_PATH, LUPE_TAIL            = 0x02316C34, 0x02316D14


def mul16(fr):
    num, den = fr
    assert 0 < num < den, fr
    m = -(-num * 65536 // den)
    assert m <= 0xFFFF, fr
    return m


def eye_hash(ex, ey):
    return ((((ex | ey << 10) + HASH_K0) * HASH_K) & 0xFFFFFFFF) >> 19


def eye_pack(ex, ey):
    c = eye_hash(ex, ey)
    return ex | (c & 0x3F) << 10, ey | (c >> 6) << 9


def eye_unpack(a, b):
    """Referenz der Leserpruefung: (ex,ey) oder None."""
    ex, ey = a & 0x3FF, b & 0x1FF
    return (ex, ey) if ((a >> 10) | (b >> 9) << 6) == eye_hash(ex, ey) else None


def src_hash(rx, ry, rd, rt):
    """rd = eye_hash(rx, ry); rt Temp. rd darf nicht rx/ry sein."""
    return f"""
    orr   {rd}, {rx}, {ry}, lsl #10      @ k = ex | ey<<10
    movw  {rt}, #{HASH_K0:#x}
    add   {rd}, {rd}, {rt}              @ k + K0
    movw  {rt}, #{HASH_K & 0xFFFF:#x}
    movt  {rt}, #{HASH_K >> 16:#x}
    mul   {rd}, {rt}, {rd}              @ * K (mod 2^32)
    lsr   {rd}, {rd}, #19               @ c = obere 13 Bit
"""


OFF1 = 0x1C if EYE_FIRST == 1 else 0x2C
OFF2 = 0x2C if EYE_FIRST == 1 else 0x1C

# ---------------------------------------------------------------------------
# CAVE4 / EYE: Einsprung per "b" von 0x02663DF0 (Ende Hauptgesicht-Zweig in FUN_026639a0,
# Eintrag 0 lvs+0x8350 eben geschrieben). Live (erhalten!): r4=Wb r5=Hb r6=P(lvs+0x8f70)
# r7=lvs r8=Hq sb=Wq sl=i(=MainIdx) fp=Zaehler. Tot: r0-r3, ip, lr. sp 8-aligned.
# Frame des Aufrufers: [sp+4]=ox [sp+0x14]=oy [sp+0x34]=lvs[0x9dc1] [sp+0x3c]=lvs+0x9dd4
# [sp+0x40]=&lvs[0x9d80]. Nach push{r10,r11} alle Offsets +8.
# Ergebnis: lvs+0x835a/0x835c = gepackter Augenpunkt (720x480, Packschema oben); 0/0 = ungueltig.
# Umrechnung 1:1 wie FUN_026639a0 point() fuer das Gesicht (0x02663bb0..0x02663db0).
# ---------------------------------------------------------------------------
def src_eye():
    fb = f"""
    ldr   r0, [r11, #{OFF2 + 8}]       @ w des anderen Auges
    cmp   r0, #0
    addne r11, r11, #{OFF2}
    bne   have
""" if EYE_FALLBACK else ""
    return f"""
    push  {{r10, r11}}
    ldr   r0, [sp, #{8 + 0x3c}]       @ lvs+0x9dd4 (FDS-Liste, 0x3c-Records)
    rsb   r1, sl, sl, lsl #4         @ i*15
    add   r11, r0, r1, lsl #2        @ R = Liste + i*0x3c (Hauptgesicht)
    ldr   r0, [r11, #{OFF1 + 8}]       @ w des bevorzugten Auges
    cmp   r0, #0
    addne r11, r11, #{OFF1}
    bne   have
{fb}
invalid:
    add   r0, r7, #0x8300            @ kein Auge: ungueltig
    mov   r1, #0
    strh  r1, [r0, #0x5a]            @ 0/0 = ungueltig (Hash(0,0)!=0)
    strh  r1, [r0, #0x5c]
    b     done
have:
    ldm   r11, {{r0, r1, r2, r3}}      @ Auge x,y,w,h (Q-Raum, u32)
    add   r10, r0, r2, lsr #1        @ xq = x + w/2
    add   r11, r1, r3, lsr #1        @ yq = y + h/2
    mul   r2, r10, r4                @ X = aH*(xq*Wb + Wq/2) / (Wq*1000)
    add   r2, r2, sb, lsr #1
    ldrh  r1, [r6, #6]               @ aH = P+6 (FUN_0281c054)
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
    ldr   r0, [sp, #{8 + 4}]          @   + ox (Pillarbox)
    add   r10, r10, r0
    mul   r2, r11, r5                @ Y = aV*(yq*Hb + Hq/2) / (Hq*1000)
    add   r2, r2, r8, lsr #1
    ldrh  r1, [r6, #8]               @ aV = P+8 (FUN_0281c064)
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
    ldr   r0, [sp, #{8 + 0x14}]       @   + oy (Letterbox 16:9)
    add   r11, r11, r0
    ldr   r0, [sp, #{8 + 0x40}]       @ Crop wie 0x02663d44: lvs[0x9d80]==1 && lvs[0x9dc1]==0
    ldrb  r0, [r0]
    cmp   r0, #1
    ldreq r0, [sp, #{8 + 0x34}]
    cmpeq r0, #0
    bne   nocrop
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
nocrop:
    cmp   r10, #1024                 @ ex muss in 10 Bit, ey in 9 Bit passen
    bhs   invalid
    cmp   r11, #512
    bhs   invalid
{src_hash("r10", "r11", "r1", "r0")}
    and   r2, r1, #0x3f
    orr   r2, r10, r2, lsl #10       @ A = ex | c[5:0]<<10
    lsr   r1, r1, #6
    orr   r3, r11, r1, lsl #9        @ B = ey | c[12:6]<<9
    add   r0, r7, #0x8300
    dmb   sy                         @ Gesichtsrechteck vor Augenpunkt sichtbar (Mehrkern)
    strh  r3, [r0, #0x5c]
    strh  r2, [r0, #0x5a]
done:
    pop   {{r10, r11}}
    b     {EYE_RET:#x}
"""


# ---------------------------------------------------------------------------
# CAVE5 / EYEZ: "bl" von 0x02664140 (Zweig Number==0 in FUN_026639a0). Ersetzt
# strb r5,[r0,#0x350]; r0=lvs+0x8000, r5=0, r1=0x8412 (live!), r2/r3/ip/lr tot.
# ---------------------------------------------------------------------------
def src_eyez():
    return """
    strb  r5, [r0, #0x350]           @ Original: Eintrag 0 ungueltig
    add   r2, r0, #0x300
    strh  r5, [r2, #0x5a]            @ Auge X = 0 (ungueltig)
    strh  r5, [r2, #0x5c]            @ Auge Y = 0
    bx    lr
"""


# ---------------------------------------------------------------------------
# CAVE6 / CAF: "bl" von 0x026710BC (FUN_02670c50 Gesichtszweig, ersetzt bl 0x028330ec).
# Eingang r0 = lvs+0xa6bc (Fenster), r1 = Gesicht Y. Erhalten: r4=lvs r5=&a660 r6=&a65c
# r7 r8=lvs+0xa000 sb=&a6bc sl=lvs+0x8000 fp=0. sp 8-aligned. Fenster: +0 W u32, +4 H u32,
# +8 X u16, +0xa Y u16 (720x480). Beim Eintritt haben die Original-Setter W/H/X schon aus dem
# Gesicht geschrieben; nach `strh r1,[r0,#0xa]` steht also das Original-Gesichtsfenster drin.
# Neues Fenster immer frisch aus lvs+0x8352.. (nie aus altem a6bc). Schneidet das geklemmte
# Fenster das Gesichtsrechteck nicht, bleibt das Original-Gesichtsfenster stehen.
# ---------------------------------------------------------------------------
def src_caf():
    return f"""
    push  {{r4, r5, r6, r7, r8, lr}}  @ 24 B, sp bleibt 8-aligned
    strh  r1, [r0, #0xa]             @ Original-Setter FUN_028330ec (Y) -> Fenster = Gesicht
    add   ip, r4, #0x8300
    ldrh  r4, [ip, #0x5a]            @ A (gepackt)
    ldrh  r5, [ip, #0x5c]            @ B
    dmb   sy                         @ Augenpunkt vor Rechteck lesen (Producer: Rechteck, dmb, Auge)
    ldrh  r1, [ip, #0x52]            @ X
    ldrh  r2, [ip, #0x54]            @ Y
    ldrh  r3, [ip, #0x56]            @ W
    ldrh  ip, [ip, #0x58]            @ H
    ubfx  r6, r4, #0, #10            @ ex
    ubfx  r7, r5, #0, #9             @ ey
    lsr   r4, r4, #10
    lsr   r5, r5, #9
    orr   r4, r4, r5, lsl #6         @ c gespeichert
{src_hash("r6", "r7", "r5", "r8")}
    cmp   r5, r4                     @ Pruefsumme
    bne   b3
    cmp   r6, r1                     @ Plausibilitaet: Punkt im Gesichtsrechteck
    blo   b3
    add   r5, r1, r3
    cmp   r6, r5
    bhi   b3
    cmp   r7, r2
    blo   b3
    add   r5, r2, ip
    cmp   r7, r5
    bhi   b3
    movw  r8, #{mul16(B2_EDGE)}           @ B2: Kante = max(MIN, W*{B2_EDGE[0]}/{B2_EDGE[1]})
    mul   r8, r3, r8
    lsr   r8, r8, #16
    cmp   r8, #{MIN_EDGE}
    movlo r8, #{MIN_EDGE}
    sub   r4, r6, r8, lsr #1         @ x = ex - k/2
    sub   r5, r7, r8, lsr #1         @ y = ey - k/2
    mov   r6, r8                     @ w
    mov   r7, r8                     @ h
    b     clamp
b3:
    movw  r8, #{mul16(B3_W)}           @ B3: w = max(MIN, W*{B3_W[0]}/{B3_W[1]})
    mul   r6, r3, r8
    lsr   r6, r6, #16
    movw  r8, #{mul16(B3_H)}           @     h = max(MIN, H*{B3_H[0]}/{B3_H[1]})
    mul   r7, ip, r8
    lsr   r7, r7, #16
    cmp   r6, #{MIN_EDGE}
    movlo r6, #{MIN_EDGE}
    cmp   r7, #{MIN_EDGE}
    movlo r7, #{MIN_EDGE}
    add   r4, r1, r3, lsr #1         @ x = X + W/2 - w/2
    sub   r4, r4, r6, lsr #1
    movw  r8, #{mul16(B3_CY)}           @ y = Y + H*{B3_CY[0]}/{B3_CY[1]} - h/2
    mul   r5, ip, r8
    add   r5, r2, r5, lsr #16
    sub   r5, r5, r7, lsr #1
clamp:
    cmp   r6, #{W_MAX}
    movhi r6, #{W_MAX}
    cmp   r7, #{H_MAX}
    movhi r7, #{H_MAX}
    cmp   r4, #{CLAMP_X0}                  @ signed: x kann negativ sein
    movlt r4, #{CLAMP_X0}
    rsb   r8, r6, #{CLAMP_X1}
    cmp   r4, r8
    movgt r4, r8
    cmp   r5, #{CLAMP_Y0}
    movlt r5, #{CLAMP_Y0}
    rsb   r8, r7, #{CLAMP_Y1}
    cmp   r5, r8
    movgt r5, r8
    add   r8, r1, r3                 @ Schnitt mit Gesicht? x < X+W
    cmp   r4, r8
    bge   keep
    add   r8, r4, r6                 @ X < x+w
    cmp   r1, r8
    bge   keep
    add   r8, r2, ip                 @ y < Y+H
    cmp   r5, r8
    bge   keep
    add   r8, r5, r7                 @ Y < y+h
    cmp   r2, r8
    bge   keep
    str   r6, [r0]                   @ W
    str   r7, [r0, #4]               @ H
    strh  r4, [r0, #8]               @ X
    strh  r5, [r0, #0xa]             @ Y
keep:
    pop   {{r4, r5, r6, r7, r8, pc}}
"""


# ---------------------------------------------------------------------------
# CAVE7 / LUPE: "beq" von 0x02316C20 (FUN_02316a4c op4, Feldmodus 2, Hauptgesicht gueltig).
# r6 = sp+0xc4 = GUI-Kopie Eintrag 0 (+2 X,+4 Y,+6 W,+8 H,+0xa A,+0xc B). [sp+0xce4]=1 <=> MF.
# AF: unveraendert nach 0x02316C34. MF: r7=Ziel-X, r6=Ziel-Y (uxth wie Original),
# strh fp,[sl,#0x10], b 0x02316D14. Frei: r0-r3, ip, lr, r5 (0x02316d18 neu), r8 (0x02316df4 neu),
# sb (im op4-Schwanz ungenutzt). Kein Stack. Lokale Kopie -> kein dmb noetig.
# ---------------------------------------------------------------------------
def src_lupe():
    return f"""
    ldr   r0, [sp, #0xce4]           @ MF-Flag (FUN_026f6f1c()==0)
    cmp   r0, #0
    beq   {LUPE_AF_PATH:#x}             @ AF: Originalpfad (Gesichtsmitte), bitgleich
    ldrh  r1, [r6, #2]               @ X
    ldrh  r2, [r6, #4]               @ Y
    ldrh  r3, [r6, #6]               @ W
    ldrh  ip, [r6, #8]               @ H
    ldrh  r0, [r6, #0xa]             @ A (ueber 0xc20-Kopie aus lvs+0x835a)
    ldrh  lr, [r6, #0xc]             @ B
    ubfx  r5, r0, #0, #10            @ ex
    ubfx  r8, lr, #0, #9             @ ey
    lsr   r0, r0, #10
    lsr   lr, lr, #9
    orr   r0, r0, lr, lsl #6         @ c gespeichert
{src_hash("r5", "r8", "lr", "sb")}
    cmp   lr, r0                     @ Pruefsumme
    bne   fb
    cmp   r5, r1                     @ Plausibilitaet: Punkt im Gesichtsrechteck
    blo   fb
    add   sb, r1, r3
    cmp   r5, sb
    bhi   fb
    cmp   r8, r2
    blo   fb
    add   sb, r2, ip
    cmp   r8, sb
    bhi   fb
    mov   r7, r5                     @ Ziel = Auge
    mov   r6, r8
    b     out
fb:
    add   r7, r1, r3, lsr #1         @ Ziel = X + W/2
    movw  sb, #{mul16(LUPE_CY)}           @        Y + H*{LUPE_CY[0]}/{LUPE_CY[1]}
    mul   sb, ip, sb
    add   r6, r2, sb, lsr #16
out:
    uxth  r7, r7                     @ wie 0x02316c84/0x02316c94
    uxth  r6, r6
    strh  fp, [sl, #0x10]            @ wie 0x02316c8c
    b     {LUPE_TAIL:#x}
"""


ROUTINES = [
    ("CAVE4", CAVE_EYE,  src_eye,  "Cave Augen-Producer: Hauptgesicht -> Augenpunkt (720x480) gepackt mit 13-Bit-Pruefsumme nach lvs+0x835a/0x835c (Eintrag 0 +0x0a/+0x0c), 0/0 = ungueltig"),
    ("CAVE5", CAVE_EYEZ, src_eyez, "Cave: keine Gesichter (Number==0) -> Eintrag 0 ungueltig + Augenfeld 0"),
    ("CAVE6", CAVE_CAF,  src_caf,  "Cave CAF-Fenster Gesicht: B2 Auge (Kante max(48,3W/8), Pruefsumme+Rechteck) sonst B3 Augenpartie (5W/8 x H/2 um X+W/2,Y+2H/5), geklemmt 0..720x0..480, ohne Schnitt mit Gesicht -> Original"),
    ("CAVE7", CAVE_LUPE, src_lupe, "Cave Lupe op4 Gesicht: MF -> Auge (Pruefsumme+Rechteck), sonst X+W/2,Y+2H/5, uxth; AF -> Originalpfad"),
]


def strip(src):
    out = []
    for ln in src.splitlines():
        ln = ln.split("@", 1)[0].rstrip()
        if ln.strip():
            out.append(ln.strip())
    return "\n".join(out)


def asm(src, addr):
    ks = Ks(KS_ARCH_ARM, KS_MODE_ARM)
    enc, _ = ks.asm(strip(src), addr)
    return bytes(enc)


def dis(code, addr):
    md = Cs(CS_ARCH_ARM, CS_MODE_ARM)
    ins = list(md.disasm(code, addr))
    assert sum(i.size for i in ins) == len(code), "Capstone: nicht vollstaendig disassemblierbar"
    return ins


def branch_target(word_bytes, addr):
    w = int.from_bytes(word_bytes, "little")
    assert (w >> 25) & 7 == 0b101, hex(w)
    off = w & 0xFFFFFF
    if off & 0x800000:
        off -= 1 << 24
    return addr + 8 + (off << 2), (w >> 28), bool(w & (1 << 24))


def build():
    img = (ROOT / "build/fwdc230b_dec.bin").read_bytes()
    rd = lambda a, n: img[a - ROM_BASE:a - ROM_BASE + n]
    res = {}
    for name, addr, fn, desc in ROUTINES:
        code = asm(fn(), addr)
        assert len(code) <= SLOTS[addr], f"{name} {len(code)} > Slot {SLOTS[addr]:#x}"
        assert rd(addr, len(code)) == b"\xff" * len(code), f"{name}: Cave nicht 0xFF"
        res[name] = (addr, code, desc)
    hooks = [
        ("HEYE", HOOK_EYE,  HOOK_EYE_ORIG,  f"b {CAVE_EYE:#x}",  CAVE_EYE, 0xE, False,
         "FUN_026639a0 Ende Hauptgesicht-Zweig: b 0x02664088 -> b CAVE4 (Augen-Producer, kehrt nach 0x02664088 zurueck)"),
        ("HEYZ", HOOK_EYEZ, HOOK_EYEZ_ORIG, f"bl {CAVE_EYEZ:#x}", CAVE_EYEZ, 0xE, True,
         "FUN_026639a0 Number==0: strb r5,[r0,#0x350] -> bl CAVE5 (zusaetzlich Augenfeld loeschen)"),
        ("HCAF", HOOK_CAF,  HOOK_CAF_ORIG,  f"bl {CAVE_CAF:#x}",  CAVE_CAF, 0xE, True,
         "FUN_02670c50 Gesichtszweig: bl 0x028330ec (Fenster-Y) -> bl CAVE6 (CAF-Fenster B2/B3)"),
        ("HLUP", HOOK_LUPE, HOOK_LUPE_ORIG, f"beq {CAVE_LUPE:#x}", CAVE_LUPE, 0x0, False,
         "FUN_02316a4c op4 Gesicht gueltig: beq 0x02316c34 -> beq CAVE7 (MF: Lupe auf Auge)"),
    ]
    for name, addr, orig, s, tgt, cond, link, desc in hooks:
        code = asm(s, addr)
        assert rd(addr, 4).hex() == orig, f"{name}: Original {rd(addr,4).hex()} != {orig}"
        t, c, l = branch_target(code, addr)
        assert (t, c, l) == (tgt, cond, link), f"{name}: Ziel {t:#x} cond {c:#x} link {l}"
        res[name] = (addr, code, desc, bytes.fromhex(orig))
    return res


def selftest():
    """Packschema: Roundtrip aller Punkte, 0/0 ungueltig, Fehlannahmeraten."""
    import random
    assert eye_unpack(0, 0) is None and eye_hash(0, 0) != 0
    for ex in range(720):
        for ey in range(480):
            assert eye_unpack(*eye_pack(ex, ey)) == (ex, ey)
    rnd = random.Random(12)
    n = 200000
    junk = sum(eye_unpack(rnd.getrandbits(16), rnd.getrandbits(16)) is not None for _ in range(n))
    mix = near = 0
    for _ in range(n):
        p1 = (rnd.randrange(720), rnd.randrange(480)); p2 = (rnd.randrange(720), rnd.randrange(480))
        a1, b1 = eye_pack(*p1); a2, b2 = eye_pack(*p2)
        mix += p1 != p2 and eye_unpack(a1, b2) not in (None, (p1[0], p2[1])) or (
            p1[1] != p2[1] and eye_unpack(a1, b2) is not None)
        q = (max(0, min(719, p1[0] + rnd.randint(-8, 8))), max(0, min(479, p1[1] + rnd.randint(-8, 8))))
        a3, b3 = eye_pack(*q)
        near += q[1] != p1[1] and eye_unpack(a1, b3) is not None
        near += q[0] != p1[0] and eye_unpack(a3, b1) is not None
    print(f"Selbsttest Packschema: Roundtrip 720x480 OK, 0/0 ungueltig; Muell-Akzeptanz {junk}/{n}, "
          f"Halbwortmischung zufaellig {mix}/{n}, benachbart (+-8, beide Richtungen) {near}/{2 * n}  (Zufallserwartung ~{n >> 13} bzw. {n >> 12})")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--entries", action="store_true")
    ap.add_argument("--check", action="store_true")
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
            print(f"{k:6} {'OK' if ok else 'MISMATCH'}")
            bad += not ok
        return 1 if bad else 0
    selftest()
    for k, v in res.items():
        addr, code = v[0], v[1]
        print(f"===== {k} @ 0x{addr:08X}  ({len(code)} B)  {code.hex()}")
        for i in dis(code, addr):
            print(f"  {i.address:08x}  {i.bytes.hex()}  {i.mnemonic:7} {i.op_str}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
