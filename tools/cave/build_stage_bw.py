#!/usr/bin/env python3
"""
build_stage_bw.py — Quelle + Assembler + Datengeneratoren + Selbsttests fuer Stufe "bw" (Ver:1.40,
flash/40_bw_lever_looks). Belege/Vertraege: notes/stage_bw_lever_looks.md.

Basis = Stufe 13b (L13 OHNE CAVE8B/HS4C, Halbdruck-Fix hat am Body nicht gewirkt) OHNE FXCI/CAVE3B, plus:
  CAVEBWA/HSWB  Still/Movie-Hebel (Schalter-Item 8 "SMD"): Sub-CPU-Statusnachricht Typ 2 wird in eine
                Stack-Kopie uebernommen, Item 8 auf "Still" gezwungen, echte Stellung als Bit 0x80 in Byte 1
                (kein Item) -> Kamera bleibt im Fotomodus, Flag "B&W" im Schalter-Doppelpuffer.
  CAVEBWB/HTON  Ersatz fuer FUN_026fe150 (Leser des effektiven Bildtons u16 @bank+0x320; einzige Leser:
                FUN_02701434, FUN_0270145c(param_2==0xff), FUN_027013b8). Flag gesetzt und Ton <= 0xB ->
                Ton 6 (= umgebauter Reversal Film = Deep Tone). Nichts wird geschrieben -> nicht persistent.
  DTMX/DTCV     Reversal Film -> "Deep Tone Monochrome": Ton-Matrix 0x02a2c3a4 = Graumatrix, 7 Kurven
                0x02a33b94.. = Deep-Tone-Kurven (H(orig), tiefere Mitten/Schatten, weiche Schulter).
  CCMX          Bleach Bypass-Matrix 0x02a2c3b6 -> Classic-Chrome-Naeherung.
  CNMX          Radiant-Matrix 0x02a2c3c8 -> Classic-Negative-Naeherung.
  CAVEFXB/FXBW  Fx/RAW-Taste (Funktion "Shake Reduction"): Natural -> Bleach(Chrome-Look) ->
                Radiant(Neg-Look) -> Muted(Cine-Look) -> Vibrant(Vivid-Look) -> Natural. Ersetzt FXCI/CAVE3B.

  PYTHONPATH=build/pylib python3 tools/cave/build_stage_bw.py            # Listing + Selbsttests
  PYTHONPATH=build/pylib python3 tools/cave/build_stage_bw.py --entries  # Eintraege fuer apply_patch.py
  PYTHONPATH=build/pylib python3 tools/cave/build_stage_bw.py --check    # Vergleich mit apply_patch.py
build_stage12/13/14.py werden nur importiert, nicht veraendert.
"""
import argparse, math, struct, sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import build_stage12 as s12                     # noqa: E402
import build_stage13 as s13                     # noqa: E402
from armemu import Cpu, EmuError                # noqa: E402

ROOT = s12.ROOT
ROM_BASE = s12.ROM_BASE
asm, dis, branch_target = s12.asm, s12.dis, s12.branch_target
M32 = 0xFFFFFFFF
SP0 = 0x40F00000

# ---------------------------------------------------------------------------
# Adressen (belegt, notes/stage_bw_lever_looks.md)
# ---------------------------------------------------------------------------
CAVE_FX, CAVE_BWA, CAVE_BWB = 0x02AA4000, 0x02AA4080, 0x02AA4100
SLOTS = {CAVE_FX: 0x80, CAVE_BWA: 0x80, CAVE_BWB: 0x100}
RESERVED = [(0x02AA1400, 0x02AA4000, "Stufe 14/15 (belegt/reserviert)")]

# Fx/RAW (wie CAVE3B, Stufe 13)
HOOK_FX, HOOK_FX_ORIG = 0x026FBEE0, "70402de9"            # push {r4,r5,r6,lr} (FUN_026fbee0, SR-Toggle)
GET_CI, SET_CI, CI_EFF = s13.GET_CI, s13.SET_CI, s13.CI_EFF
NATURAL, VIBRANT, MUTED, REVERSAL, BLEACH, RADIANT, CROSS, MONO = 0, 4, 5, 6, 7, 8, 9, 10
FX_CYCLE = [(NATURAL, BLEACH), (BLEACH, RADIANT), (RADIANT, MUTED), (MUTED, VIBRANT), (VIBRANT, NATURAL)]
FX_DEFAULT = NATURAL
LOOK = {NATURAL: "Natural", BLEACH: "Chrome-Look (Bleach Bypass)", RADIANT: "Neg-Look (Radiant)",
        MUTED: "Cine-Look (Muted)", VIBRANT: "Vivid-Look (Vibrant)"}

# Schalter (Sub-CPU-Statustask FUN_025390fc, Nachricht Typ 2)
HOOK_SW, HOOK_SW_ORIG, SW_COPY = 0x025391B4, "543409eb", 0x0278630C      # bl FUN_0278630c
SMD_BYTE, SMD_MASK, BW_FLAG = 1, 0x02, 0x80                             # Item 8: Byte 1 & 2, 1 = Still

# Effektiver Ton (FUN_026fe150: add r2,r1,r1,lsl#1; add r1,r2,r1,lsl#7; add r0,r0,r1,lsl#3; add r0,#0x300;
# ldrh r0,[r0,#0x20]; bx lr)
HOOK_TON, HOOK_TON_ORIG = 0x026FE150, "812081e0"
TON_BODY = "812081e0811382e0810180e0030c80e2b002d0e11eff2fe1"
SB_CTOR, SB_READ, SB_DTOR = 0x027860F8, 0x027861F4, 0x02786404
# Singleton FUN_0270d180: Guard-Wort 0x4040a7f4 (Bit 0 = konstruiert), Objekt 0x4047b754 (Literal 0x0270dbc8),
# Schalter-Doppelpuffer = Objekt+0xc (FUN_0278593c). Kein Aufruf von FUN_0270d180 (lazy Konstruktion/Reentrancy).
SB_GUARD, SB_OBJ, SB_BUF_OFF = 0x4040A7F4, 0x4047B754, 0xC
BW_TONE = REVERSAL
TONE_USER_MAX = 0x0B

# ---------------------------------------------------------------------------
# Daten: Matrizen (Q13, 9 x s16, Zeilen = Ausgabe R,G,B, Zeilensumme 8192) und Kurven
# ---------------------------------------------------------------------------
MTX_REV, MTX_BLEACH, MTX_RADIANT = 0x02A2C3A4, 0x02A2C3B6, 0x02A2C3C8
CURVES_REV, N_CURVES, CURVE_LEN = 0x02A33B94, 7, 256
LUMA = (0.299, 0.587, 0.114)                  # Rec.601, wie die Saettigungstabellen 0x02a2c56a (belegt)

# Deep Tone: Graugewichte (leicht orange-filterartig, mehr Rot, weniger Blau als Rec.601 -> dunklerer Himmel,
# hellere Haut, Nikon-"Deep Tone"-Charakter) und Kurvenformer
DT_WEIGHTS = (3277, 4096, 819)               # 0.40 / 0.50 / 0.10, Summe 8192
DT_MID_IN, DT_MID_OUT = 7552, 6400           # Mittelgrau der Original-Reversal-Kurven -> Deep Tone
DT_CONTRAST = 1.25                           # Stufe 40 (v1): Steigung im Mittelgrau
# Stufe 42 (v2): FUN_024dd924 blendet zwei Nachbarkurven so, dass der Ausgang am Pegel x (= Mittelgrau-Bezug, aus
# Belichtung) IMMER T = *(u16*)0x02a31d92 * 0x76 = 7552 wird (bzw. >= T, wenn beide Kurven dort >= T liegen).
# Eine dunklere Mitte ist damit strukturell unmoeglich (v1 wurde per Gewicht bis 1.57 extrapoliert und wieder auf
# 7552 gezogen). v2 haelt den Anker fest (G(7552) = 7552) und formt nur darum herum:
DT2_ANCHOR = 7552            # = 64 * 0x76
DT2_SHADOW = 1.35            # Potenz unterhalb des Ankers (Schatten tiefer, Toe dunkler)
DT2_SHOULDER = 1.10          # Potenz oberhalb (obere Mitten etwas heller, Schulter laeuft weich gegen den Endwert)
BL_THR = (128, 181, 256, 362, 512, 724, 1024)   # 0x02a1e6bc (belegt)
BL_ANCHOR_U16, BL_MUL, BL_DIVK = 64, 0x76, 0x3F90   # 0x02a31d92 = 64 (belegt), T = 64*0x76, Divisor (64>>6)*0x3f90
BL_W_MAX = 1.10              # Original erreicht 1.084 (555/512)
FULL = 16383


def mtx_desat(d):
    """Pro-Ausgabekanal Chroma-Gain d=(dR,dG,dB) um die Luma: M = 1 w^T + D (I - 1 w^T)."""
    return [[LUMA[j] + d[i] * ((1.0 if i == j else 0.0) - LUMA[j]) for j in range(3)] for i in range(3)]


def mtx_mul(a, b):
    return [[sum(a[i][k] * b[k][j] for k in range(3)) for j in range(3)] for i in range(3)]


def q13(m):
    """Q13 runden, Zeilensumme exakt 8192 (Rest auf die Diagonale)."""
    out = []
    for i, row in enumerate(m):
        r = [int(round(v * 8192)) for v in row]
        r[i] += 8192 - sum(r)
        out += r
    return out


# Chrome-Look: gedaempft (Chroma ~0.70), Rot/Gelb staerker gedaempft (R-Zeile 0.60), Blau Richtung Cyan
# (G-Ausgang nimmt 6 % aus B -> blaue Flaechen bekommen Gruen = Cyanstich; Neutrale bleiben neutral).
CC_DESAT = (0.60, 0.72, 0.78)
CC_MIX = [[1.0, 0.0, 0.0], [0.0, 0.94, 0.06], [0.0, 0.0, 1.0]]
# Neg-Lookative: kraeftiger (Chroma ~1.10), Rot gegen Gruen abgegrenzt (R-Zeile +4 % R -4 % G),
# Gruen/Himmel Richtung Teal (G nimmt 5 % aus B), Blau kuehler (B +5 % gegen R).
CN_DESAT = (1.12, 1.04, 1.10)
CN_MIX = [[1.04, -0.04, 0.0], [0.0, 0.95, 0.05], [-0.05, 0.0, 1.05]]


def gen_matrices():
    cc = q13(mtx_mul(CC_MIX, mtx_desat(CC_DESAT)))
    cn = q13(mtx_mul(CN_MIX, mtx_desat(CN_DESAT)))
    dt = list(DT_WEIGHTS) * 3
    return {"DTMX": dt, "CCMX": cc, "CNMX": cn}


def dt_shape(v):
    """Deep-Tone-Former H: [0,FULL] -> [0,FULL], monoton, H(0)=0, H(DT_MID_IN)=DT_MID_OUT."""
    u = v / FULL
    m = DT_MID_OUT / FULL
    g = math.log(m) / math.log(DT_MID_IN / FULL)
    w = u ** g
    if w < m:
        y = m * (w / m) ** DT_CONTRAST
    else:
        y = 1.0 - (1.0 - m) * ((1.0 - w) / (1.0 - m)) ** DT_CONTRAST
    return y * FULL


def gen_curves_v1(img):
    """Stufe 40 (v1, Legacy fuer --check): c_k -> d_k = H(c_k), auf den Original-Endwert skaliert.
    Wirkung im Bild: Mitte wird vom Blend wieder auf 7552 gezogen (review_s_bw_independent.md NIEDRIG-2)."""
    out = []
    for k in range(N_CURVES):
        a = CURVES_REV + k * 2 * CURVE_LEN - ROM_BASE
        c = struct.unpack_from(f"<{CURVE_LEN}H", img, a)
        end = c[-1]
        hend = dt_shape(end)
        d = [int(round(dt_shape(x) * end / hend)) for x in c]
        for i in range(1, CURVE_LEN):            # Rundung kann Monotonie nicht brechen (H monoton), sicherheitshalber
            d[i] = max(d[i], d[i - 1])
        out.append(d)
    return out


def dt2_shape(v):
    """Deep-Tone-Former v2: monoton, G(0)=0, G(DT2_ANCHOR)=DT2_ANCHOR (Anker fest)."""
    m = DT2_ANCHOR / FULL
    u = v / FULL
    if u < m:
        y = m * (u / m) ** DT2_SHADOW
    else:
        y = 1.0 - (1.0 - m) * ((1.0 - u) / (1.0 - m)) ** DT2_SHOULDER
    return y * FULL


def orig_curves(img):
    return [list(struct.unpack_from(f"<{CURVE_LEN}H", img, CURVES_REV + k * 2 * CURVE_LEN - ROM_BASE))
            for k in range(N_CURVES)]


def gen_curves(img):
    """Stufe 42 (v2): d_k = G(c_k); Werte ueber dem Anker auf den Original-Endwert c_k[255] skaliert, darunter
    unskaliert (Anker bleibt exakt). Gleiche Reihenfolge relativ zu T wie das Original -> Blendgewichte bleiben
    im Originalbereich."""
    out = []
    for c in orig_curves(img):
        end = c[-1]
        top = (end - DT2_ANCHOR) / (dt2_shape(end) - DT2_ANCHOR)
        d = []
        for x in c:
            if x <= DT2_ANCHOR:
                d.append(int(round(dt2_shape(x))))
            else:
                d.append(int(round(DT2_ANCHOR + (dt2_shape(x) - DT2_ANCHOR) * top)))
        d[-1] = end
        for i in range(1, CURVE_LEN):
            d[i] = max(d[i], d[i - 1])
        out.append(d)
    return out


def blend_eff(cs, x):
    """Exakte Nachbildung FUN_024dd924 (ab Pegel x, geklemmt 0x80..0x400): -> (Gewicht/512, 256 Ausgangswerte)."""
    x = min(max(x, 0x80), 0x400)
    k = k2 = 4
    for i in range(7):
        if BL_THR[6 - i] <= x:
            k = 6 - i
            k2 = k + 1 if k < 6 else k
            break
    i = x >> 4
    a, b = cs[k][i], cs[k2][i]
    t = (BL_ANCHOR_U16 * BL_MUL) & 0xFFFF
    w = 0x200
    if b < a:
        w = int((t - b) * 0x200 / (a - b)) if b < t else 0      # FUN_02712c44: Division mit Abschneiden
    div = (BL_ANCHOR_U16 >> 6) * BL_DIVK
    out = []
    for j in range(CURVE_LEN):
        sm = (cs[k2][j] * (0x200 - w) + cs[k][j] * w + 0x100) & M32
        v = (((sm >> 9) << 14) & M32) // div
        out.append(min(v, 0x4000))
    return w, out


def pack_mtx(m):
    return struct.pack("<9h", *m)


def pack_curves(cs):
    return b"".join(struct.pack(f"<{CURVE_LEN}H", *c) for c in cs)


# ---------------------------------------------------------------------------
# Cave-Quellen
# ---------------------------------------------------------------------------
def src_fx():
    """Einsprung 'b' von FUN_026fbee0 (FXBW), r0=cam, lr=Ruecksprung (wie CAVE3B)."""
    sel = "\n".join(f"    cmp   r0, #{a}\n    moveq r1, #{b}" for a, b in FX_CYCLE)
    return f"""
    push  {{r4, lr}}
    mov   r4, r0                     @ cam
    bl    {GET_CI:#x}                @ r0 = Setting 0x39 (Nutzerwert, nicht der Hebel-Override)
    mov   r1, #{FX_DEFAULT}
{sel}
    mov   r0, r4
    bl    {SET_CI:#x}                @ Setting 0x39 = r1
    mov   r0, r4
    pop   {{r4, lr}}
    b     {CI_EFF:#x}                @ effektiven Ton neu berechnen (Tail-Call)
"""


def src_bwa():
    """'bl' von 0x025391B4: r0 = Schalter-Doppelpuffer, r1 = Mailbox 0x40080020 (10 Byte). Rueckgabe unbenutzt."""
    return f"""
    push  {{r4, lr}}
    sub   sp, sp, #0x10              @ 16 B Kopie, sp 8-aligned (8 + 16)
    mov   r4, r0
    ldr   r2, [r1]
    ldr   r3, [r1, #4]
    ldrh  ip, [r1, #8]
    str   r2, [sp]
    str   r3, [sp, #4]
    strh  ip, [sp, #8]
    ldrb  r2, [sp, #{SMD_BYTE}]
    tst   r2, #{SMD_MASK}            @ Item 8: 1 = Still
    orreq r2, r2, #{SMD_MASK | BW_FLAG}   @ Movie -> Still erzwingen + B&W-Flag
    bicne r2, r2, #{BW_FLAG}         @ Still -> Flag loeschen (HW-Bit 0x80 wird ignoriert)
    strb  r2, [sp, #{SMD_BYTE}]
    mov   r0, r4
    mov   r1, sp
    bl    {SW_COPY:#x}               @ Original mit der Kopie
    add   sp, sp, #0x10
    pop   {{r4, pc}}
"""


def src_bwb(harden=True):
    """Ersatz fuer FUN_026fe150 (Einsprung 'b', lr = Aufrufer). r0 = store+0x14, r1 = Slot -> r0 = Ton.
    Erhaelt r1-r3, ip (Original veraendert nur r0-r2; Schutz gegen interprozedurale Registerannahmen).
    Liest das Flag nur, wenn das Singleton fertig konstruiert ist (Guard-Bit) und der Puffer existiert;
    harden (Stufe 42, NIEDRIG-1): zusaetzlich beide Pufferhaelften [buf+4]/[buf+8] != 0 (Init-Fenster FUN_0270d1c8 ->
    FUN_02786128 legt sie erst nach dem Speichern von [obj+0xc] an)."""
    HALVES = """    ldr   r0, [r6, #4]
    cmp   r0, #0
    beq   flag
    ldr   r0, [r6, #8]
    cmp   r0, #0
    beq   flag
"""
    return f"""
    push  {{r1, r2, r3, r4, r5, r6, ip, lr}}
    sub   sp, sp, #0x18              @ Temp-Schalterobjekt (wie FUN_026f1a64), 32 + 24 = 56 -> 8-aligned
    add   r2, r1, r1, lsl #1         @ --- Originalrumpf FUN_026fe150 ---
    add   r1, r2, r1, lsl #7
    add   r0, r0, r1, lsl #3
    add   r0, r0, #0x300
    ldrh  r4, [r0, #0x20]            @ r4 = Ton
    cmp   r4, #{TONE_USER_MAX}
    bhi   out                        @ AUTO/Szenen (>= 0xC) nie ueberschreiben
    mov   r5, #0
    movw  r0, #{SB_GUARD & 0xFFFF:#x}
    movt  r0, #{SB_GUARD >> 16:#x}
    ldr   r0, [r0]
    tst   r0, #1
    beq   flag                       @ Singleton noch nicht konstruiert -> kein B&W
    movw  r0, #{SB_OBJ & 0xFFFF:#x}
    movt  r0, #{SB_OBJ >> 16:#x}
    ldr   r6, [r0, #{SB_BUF_OFF:#x}] @ Schalter-Doppelpuffer
    cmp   r6, #0
    beq   flag
{HALVES if harden else ""}    mov   r0, sp
    bl    {SB_CTOR:#x}
    mov   r0, r6
    mov   r1, sp
    bl    {SB_READ:#x}               @ lock-frei in das Temp-Objekt kopieren
    ldrb  r5, [sp, #{4 + SMD_BYTE}]  @ Datenbyte 1 (Objekt +4)
    mov   r0, sp
    bl    {SB_DTOR:#x}
flag:
    tst   r5, #{BW_FLAG}
    movne r4, #{BW_TONE}             @ Hebel auf Movie -> Deep Tone (umgebauter Reversal)
out:
    mov   r0, r4
    add   sp, sp, #0x18
    pop   {{r1, r2, r3, r4, r5, r6, ip, pc}}
"""


ROUTINES = [
    ("CAVEFXB", CAVE_FX, src_fx,
     "Cave Fx/RAW (Funktion SR): Custom Image Natural->Bleach(Chrome-Look)->Radiant(Neg-Look)->Muted(Cine-Look)"
     "->Vibrant(Vivid-Look)->Natural, sonst Natural; dann FUN_026f29e0. Ersetzt CAVE3B (Hook FXBW)"),
    ("CAVEBWA", CAVE_BWA, src_bwa,
     "Cave Still/Movie-Hebel: Mailbox Typ 2 in Stack-Kopie, Item 8 (Byte1&2) -> Still erzwingen, echte Stellung "
     "als Bit 0x80 in Byte 1 (B&W-Flag), dann FUN_0278630c(Kopie)"),
    ("CAVEBWB2", CAVE_BWB, src_bwb,
     "Cave effektiver Bildton (Ersatz FUN_026fe150): Ton <= 0xB && B&W-Flag im Schalter-Doppelpuffer -> 6 "
     "(Deep Tone); Singleton-Guard 0x4040a7f4 nicht gesetzt, Puffer 0 oder Pufferhaelfte +4/+8 = 0 -> Original; "
     "erhaelt r1-r3/ip. Ersetzt CAVEBWB (Stufe 40)"),
]
# Stufe 40 (Ver:1.40) – nur fuer --check der vorhandenen apply_patch-Eintraege, nicht in Stufe 42
LEGACY_ROUTINES = [
    ("CAVEBWB", CAVE_BWB, lambda: src_bwb(False),
     "Cave effektiver Bildton (Ersatz FUN_026fe150): Ton <= 0xB && B&W-Flag im Schalter-Doppelpuffer -> 6 "
     "(Deep Tone); Singleton-Guard 0x4040a7f4 nicht gesetzt oder Puffer 0 -> Original; erhaelt r1-r3/ip"),
]
HOOKS = [
    ("FXBW", HOOK_FX, HOOK_FX_ORIG, f"b {CAVE_FX:#x}", CAVE_FX, 0xE, False,
     "FUN_026fbee0 (SR-Toggle per Fx): push -> b CAVEFXB (Film-Look-Zyklus); ersetzt FXCI"),
    ("HSWB", HOOK_SW, HOOK_SW_ORIG, f"bl {CAVE_BWA:#x}", CAVE_BWA, 0xE, True,
     "FUN_025390fc Nachricht Typ 2: bl FUN_0278630c -> bl CAVEBWA (Still erzwingen + B&W-Flag)"),
    ("HTON", HOOK_TON, HOOK_TON_ORIG, f"b {CAVE_BWB:#x}", CAVE_BWB, 0xE, False,
     "FUN_026fe150 (Leser effektiver Ton): add r2,r1,r1,lsl#1 -> b CAVEBWB (Hebel -> Ton 6)"),
]


def data_patches(img):
    rd = lambda a, n: img[a - ROM_BASE:a - ROM_BASE + n]
    m = gen_matrices()
    cv = pack_curves(gen_curves(img))
    return [
        ("DTMX", MTX_REV, rd(MTX_REV, 18), pack_mtx(m["DTMX"]),
         "Reversal-Ton-Matrix -> Graumatrix (0.40/0.50/0.10) = Deep Tone Monochrome"),
        ("DTCV2", CURVES_REV, rd(CURVES_REV, len(cv)), cv,
         f"Reversal-Kurvenfamilie (7 x 256 u16) -> Deep Tone v2 (Anker {DT2_ANCHOR} fest wie vom Blend FUN_024dd924 "
         f"erzwungen, Schatten Potenz {DT2_SHADOW}, Schulter {DT2_SHOULDER}); ersetzt DTCV"),
        ("CCMX", MTX_BLEACH, rd(MTX_BLEACH, 18), pack_mtx(m["CCMX"]),
         "Bleach-Bypass-Ton-Matrix -> Chrome-Look (Chroma R/G/B 0.60/0.72/0.78, B->Cyan 6 %)"),
        ("CNMX", MTX_RADIANT, rd(MTX_RADIANT, 18), pack_mtx(m["CNMX"]),
         "Radiant-Ton-Matrix -> Neg-Lookative (Chroma 1.12/1.04/1.10, R/G-Trennung, Teal, kuehles Blau)"),
    ]


def build():
    img = (ROOT / "build/fwdc230b_dec.bin").read_bytes()
    rd = lambda a, n: img[a - ROM_BASE:a - ROM_BASE + n]
    assert rd(HOOK_TON, 24).hex() == TON_BODY, "FUN_026fe150 Rumpf"
    res = {}
    for name, addr, fn, desc in ROUTINES:
        code = asm(fn(), addr)
        dis(code, addr)
        assert len(code) <= SLOTS[addr], f"{name} {len(code)} > Slot {SLOTS[addr]:#x}"
        assert rd(addr, len(code)) == b"\xff" * len(code), f"{name}: Cave nicht 0xFF"
        for r0, r1, _ in RESERVED:
            assert addr + len(code) <= r0 or addr >= r1, f"{name} im reservierten Bereich"
        res[name] = (addr, code, desc)
    for name, addr, orig, s, tgt, cond, link, desc in HOOKS:
        code = asm(s, addr)
        assert rd(addr, 4).hex() == orig, f"{name}: Original {rd(addr, 4).hex()} != {orig}"
        t, c, l = branch_target(code, addr)
        assert (t, c, l) == (tgt, cond, link), f"{name}: Ziel {t:#x} cond {c:#x} link {l}"
        res[name] = (addr, code, desc, bytes.fromhex(orig))
    for name, addr, orig, new, desc in data_patches(img):
        assert len(orig) == len(new)
        res[name] = (addr, new, desc, orig)
    return res


def build_legacy():
    """Stufe-40-Fassungen (CAVEBWB, DTCV) bytegenau wie in apply_patch.py – nur fuer --check."""
    img = (ROOT / "build/fwdc230b_dec.bin").read_bytes()
    res = {}
    for name, addr, fn, desc in LEGACY_ROUTINES:
        res[name] = (addr, asm(fn(), addr), desc)
    cv = pack_curves(gen_curves_v1(img))
    res["DTCV"] = (CURVES_REV, cv, "", img[CURVES_REV - ROM_BASE:CURVES_REV - ROM_BASE + len(cv)])
    return res


# ---------------------------------------------------------------------------
# Selbsttests
# ---------------------------------------------------------------------------
def selftest_data(img):
    m = gen_matrices()
    for k, v in m.items():
        assert len(v) == 9 and all(-32768 <= x < 32768 for x in v), k
        assert all(sum(v[i:i + 3]) == 8192 for i in (0, 3, 6)), f"{k} Zeilensumme"
        assert all(abs(x) <= 2 * 8192 for x in v), f"{k} > 2.0"
    dt = m["DTMX"]
    assert dt[0:3] == dt[3:6] == dt[6:9], "Graumatrix: identische Zeilen"
    # Algebra: Graumatrix * beliebige Matrix mit Zeilensumme 1 (Saettigung) bleibt grau
    sat4 = struct.unpack_from("<9h", img, 0x02A2C56A + 8 * 18 - ROM_BASE)
    prod = [[sum(sat4[3 * i + k] * dt[3 * k + j] for k in range(3)) for j in range(3)] for i in range(3)]
    assert prod[0] == prod[1] == prod[2], "Sat(+4) x Grau nicht grau"
    # Chroma-Gain der Looks (Testfarbe gesaettigtes Rot/Blau, linear) und Neutralerhalt
    def ap(mm, c):
        return [sum(mm[3 * i + j] * c[j] for j in range(3)) / 8192 for i in range(3)]
    for k in ("CCMX", "CNMX"):
        g = ap(m[k], (0.5, 0.5, 0.5))
        assert all(abs(x - 0.5) < 1e-3 for x in g), f"{k} Neutral"
    cc_r = ap(m["CCMX"], (0.8, 0.2, 0.2)); cn_r = ap(m["CNMX"], (0.8, 0.2, 0.2))
    assert (cc_r[0] - cc_r[1]) < 0.65 * 0.6 + 0.05 and (cn_r[0] - cn_r[1]) > 0.6, (cc_r, cn_r)
    cc_b = ap(m["CCMX"], (0.1, 0.2, 0.8))
    assert cc_b[1] > 0.2 * 0.72 + 0.0, cc_b               # Blau bekommt Gruen (Cyan)
    return f"Matrizen: DTMX {m['DTMX'][:3]} x3, CCMX {m['CCMX']}, CNMX {m['CNMX']} (Zeilensummen 8192, Neutral, grau)"


EFF_X = list(range(0x80, 0x401))           # alle Pegel, die FUN_024dd924 nach der Klemmung annehmen kann


def eff_report(img, xs=(128, 181, 256, 512, 1024)):
    """Vorher/Nachher der EFFEKTIVEN Kurve (nach Blend): Original, Stufe 40 (v1), Stufe 42 (v2)."""
    sets = {"Original": orig_curves(img), "Stufe40": gen_curves_v1(img), "Stufe42": gen_curves(img)}
    rows = []
    for x in xs:
        i = x >> 4
        js = [max(1, i // 4), i // 2, i, min(255, i * 2), min(255, i * 4)]
        cells = []
        for n, cs in sets.items():
            w, o = blend_eff(cs, x)
            cells.append(f"{n} w={w / 512:.2f} " + "/".join(str(o[j]) for j in js))
        rows.append(f"  x={x:4d} Eingang j={js}: " + " | ".join(cells))
    return "\n".join(rows)


def selftest_curves(img):
    """Prueft die EFFEKTIVE Kurve nach FUN_024dd924 fuer alle x 0x80..0x400 (nicht die Rohtabelle)."""
    org, new = orig_curves(img), gen_curves(img)
    for k, d in enumerate(new):
        c = org[k]
        assert d[0] == 0 == c[0] and d[-1] == c[-1], f"Kurve {k} Endpunkte"
        assert all(d[i] <= d[i + 1] for i in range(CURVE_LEN - 1)), f"Kurve {k} roh monoton"
        assert all(0 <= v <= FULL for v in d)
        for kk in range(k + 1, N_CURVES):                       # Familienordnung c_k >= c_k+1 erhalten
            assert all(d[i] >= new[kk][i] for i in range(CURVE_LEN)), (k, kk)
    wmax_o = wmax_n = 0
    deeper = []
    for x in EFF_X:
        wo, eo = blend_eff(org, x)
        wn, en = blend_eff(new, x)
        wmax_o, wmax_n = max(wmax_o, wo), max(wmax_n, wn)
        assert 0 <= wn <= BL_W_MAX * 512, (x, wn / 512)
        dec_o = sum(eo[j] > eo[j + 1] for j in range(255))
        dec_n = sum(en[j] > en[j + 1] for j in range(255))
        assert dec_n <= dec_o and all(en[j] - en[j + 1] <= 1 for j in range(255)), (x, dec_o, dec_n)
        assert all(0 <= v <= 0x4000 for v in en) and en[255] == eo[255] and en[0] == eo[0] == 0, x
        i = x >> 4
        assert abs(en[i] - eo[i]) <= 8, (x, en[i], eo[i])          # Anker (Mittelgrau-Bezug) unveraendert (Rundung)
        assert all(en[j] <= eo[j] + 1 for j in range(1, i)), x       # Schatten nie heller
        assert en[i // 2] < eo[i // 2] * 0.85, (x, en[i // 2], eo[i // 2])   # 1 Blende unter Mitte deutlich tiefer
        assert all(en[j] >= eo[j] - 1 for j in range(i + 1, 256)), x  # Lichter nicht dunkler (weiche Schulter)
        assert all(en[j] - eo[j] <= 600 for j in range(256)), x       # keine harte Aufhellung
        deeper.append(eo[i // 2] - en[i // 2])
    return (f"Kurven v2 (effektiv nach Blend, x=0x80..0x400): Gewicht max {wmax_n / 512:.3f} (Original "
            f"{wmax_o / 512:.3f}), Anker = Original +-8 LSB, 1 Blende unter Mitte {min(deeper)}..{max(deeper)} LSB "
            f"tiefer, monoton wie Original, Endpunkte gleich, kein Ueberlauf")


def selftest_fx(code):
    seen = {}
    for cur in list(range(0, 0x2A)) + [0xFF, 0x12345]:
        log = []
        def get(c, cur=cur): c.r[0] = cur
        def setv(c): log.append(c.r[1])
        def eff(c): log.append("eff")
        cpu = Cpu({CAVE_FX: code}, hooks={GET_CI: get, SET_CI: setv, CI_EFF: eff})
        cpu.r = [0] * 16
        cpu.r[0], cpu.r[13], cpu.r[14], cpu.r[4] = 0xCA4, SP0, 0x0BADF00C, 0x44
        cpu.mem_default = 0
        cpu.run(CAVE_FX, {0x0BADF00C})
        assert cpu.r[4] == 0x44 and cpu.r[13] == SP0 and log[-1] == "eff" and len(log) == 2
        seen[cur] = log[0]
    want = dict(FX_CYCLE)
    for cur, nv in seen.items():
        assert nv == want.get(cur, FX_DEFAULT), (cur, nv)
    order, t = [NATURAL], NATURAL
    for _ in range(len(FX_CYCLE)):
        t = seen[t]
        order.append(t)
    return "CAVEFXB: " + " -> ".join(LOOK[x] for x in order)


MBOX, BUF = 0x40080020, 0x41000000


def selftest_bwa(code):
    cases = 0
    for b1 in range(256):
        for extra in (bytes(range(10)), bytes([0xFF] * 10)):
            mb = bytearray(extra); mb[1] = b1
            got = {}
            def copy(c):
                got["r0"] = c.r[0]
                got["data"] = bytes(c.rd8(c.r[1] + i) for i in range(10))
                got["sp_al"] = c.r[13] % 8
                c.r[0], c.r[1], c.r[2], c.r[3], c.r[12] = 0xDEAD0, 0xDEAD1, 0xDEAD2, 0xDEAD3, 0xDEADC
            cpu = Cpu({CAVE_BWA: code}, hooks={SW_COPY: copy})
            cpu.r = [0] * 16
            cpu.r[0], cpu.r[1], cpu.r[4], cpu.r[13], cpu.r[14] = BUF, MBOX, 0x44, SP0, 0x0BADF00C
            cpu.load(MBOX, mb)
            cpu.run(CAVE_BWA, {0x0BADF00C})
            assert cpu.r[4] == 0x44 and cpu.r[13] == SP0, "Register/Stack"
            assert bytes(cpu.rd8(MBOX + i) for i in range(10)) == bytes(mb), "Mailbox veraendert"
            assert got["r0"] == BUF and got["sp_al"] == 0
            exp = bytearray(mb)
            exp[1] = (b1 | 0x82) if not (b1 & 2) else (b1 & ~0x80)
            assert got["data"] == bytes(exp), (b1, got["data"].hex(), exp.hex())
            # keine Schreibzugriffe ausserhalb des eigenen Frames
            for rw, a, n, v in cpu.trace_mem:
                if rw == "w":
                    assert SP0 - 0x18 <= a < SP0, f"Schreibzugriff {a:#x}"
            cases += 1
    return f"CAVEBWA: {cases} Faelle (Byte1 0..255 x 2 Muster): Still erzwungen, Flag = (Movie), Mailbox unveraendert"


SWBUF = 0x40600000


def run_bwb(code, tone, slot, flag_byte, guard=1, swbuf=SWBUF, halves=(0x41100000, 0x41200000)):
    store = 0x40400000
    log = []
    def ctor(c):
        log.append("ctor"); t = c.r[0]
        c.wr(t, 4, 0x02A78258)
        for i in range(13):
            c.mem[t + 4 + i] = 0
        c.r[0] = t
    def read(c):
        log.append("read"); assert c.r[0] == swbuf and c.r[1] == c.r[13]
        for i in range(13):
            c.mem[c.r[1] + 4 + i] = 0x5A if i != 1 else flag_byte
    def dtor(c):
        log.append("dtor"); assert c.r[0] == c.r[13]
    cpu = Cpu({CAVE_BWB: code}, hooks={SB_CTOR: ctor, SB_READ: read, SB_DTOR: dtor})
    cpu.r = [0] * 16
    regs = [0, slot, 0x2222, 0x3333, 0x4444, 0x5555, 0x6666, 0x7777, 0x8888, 0x9999, 0xAAAA, 0xBBBB, 0xCCCC]
    cpu.r[:13] = regs
    cpu.r[0] = store + 0x14
    cpu.r[13], cpu.r[14] = SP0, 0x0BADF00C
    cpu.wr(store + 0x14 + slot * 0x418 + 0x320, 2, tone)
    cpu.wr(SB_GUARD, 4, guard)
    cpu.wr(SB_OBJ + SB_BUF_OFF, 4, swbuf)
    if swbuf:
        cpu.wr(swbuf + 4, 4, halves[0])
        cpu.wr(swbuf + 8, 4, halves[1])
    cpu.run(CAVE_BWB, {0x0BADF00C})
    assert cpu.r[13] == SP0
    assert cpu.r[1:13] == regs[1:13], "Register r1-r12 nicht erhalten"
    for rw, a, n, v in cpu.trace_mem:
        if rw == "w" and a not in (SB_GUARD, SB_OBJ + SB_BUF_OFF, swbuf + 4, swbuf + 8) \
                and not (store <= a < store + 0x2000):
            assert SP0 - 56 <= a < SP0, f"Schreibzugriff {a:#x}"
    return cpu.r[0], log


def selftest_bwb(code, hardened=True):
    n = 0
    for slot in range(5):
        for tone in list(range(0, 0x2B)) + [0xFF, 0xFFFF]:
            for fb in (0x00, 0x02, 0x80, 0x82, 0xFD, 0xFF, 0x7F):
                r, log = run_bwb(code, tone, slot, fb)
                want = BW_TONE if (tone <= TONE_USER_MAX and fb & BW_FLAG) else tone
                assert r == want, (slot, tone, fb, r)
                assert log == (["ctor", "read", "dtor"] if tone <= TONE_USER_MAX else []), log
                n += 1
    # Singleton noch nicht konstruiert (Guard-Bit 0, auch mit Muell in hoeheren Bits) bzw. Puffer 0
    for tone in (0, 6, 10, 11):
        for g in (0, 0xFFFFFFFE):
            r, log = run_bwb(code, tone, 0, 0x80, guard=g)
            assert r == tone and log == [], log
            n += 1
        r, log = run_bwb(code, tone, 0, 0x80, swbuf=0)
        assert r == tone and log == [], log
        r, log = run_bwb(code, tone, 0, 0x80, guard=0x101)
        assert r == BW_TONE and log == ["ctor", "read", "dtor"], log
        n += 2
        if hardened:
            for hv in ((0, 0x41200000), (0x41100000, 0), (0, 0)):
                r, log = run_bwb(code, tone, 0, 0x80, halves=hv)
                assert r == tone and log == [], (hv, log)
                n += 1
    tag = "CAVEBWB2" if hardened else "CAVEBWB (Stufe 40)"
    return f"{tag}: {n} Faelle (Slot 0..4, Ton 0..0x2A/0xFF/0xFFFF, Flagbytes, Guard 0/Puffer 0" + \
        (", Haelften 0" if hardened else "") + ") OK"


def selftest_ton_equiv(code):
    """Ohne Flag muss CAVEBWB exakt FUN_026fe150 entsprechen (Original-Code emuliert)."""
    img = (ROOT / "build/fwdc230b_dec.bin").read_bytes()
    orig = img[HOOK_TON - ROM_BASE:HOOK_TON - ROM_BASE + 24]
    for slot in range(5):
        for tone in (0, 3, 11, 12, 0x29, 0xFFFF):
            cpu = Cpu({HOOK_TON: orig})
            cpu.r = [0] * 16
            store = 0x40400000
            cpu.r[0], cpu.r[1], cpu.r[13], cpu.r[14] = store + 0x14, slot, SP0, 0x0BADF00C
            cpu.wr(store + 0x14 + slot * 0x418 + 0x320, 2, tone)
            cpu.run(HOOK_TON, {0x0BADF00C})
            r, _ = run_bwb(code, tone, slot, 0x00)
            assert cpu.r[0] == r == tone
    return "CAVEBWB ohne Flag == Original FUN_026fe150 (Adressrechnung slot*0x418+0x334)"


def selftest_layout(res):
    """Keine Ueberlappung mit Stufe-13b-Patches (apply_patch.py) und untereinander."""
    sys.path.insert(0, str(ROOT / "tools"))
    from apply_patch import PATCHES
    base = ("A,B,Bp,FF,C,FE,FS,FM,HS2C,HS3C,CAVE1,CAVE2,CAVE4C,HEYEB,CAVE5,HEYZ,CAVE6,HCAF,CAVE7,HLUP,"
            "CAVE9B,HEOS,HEQ").split(",")
    spans = [(PATCHES[k][0], PATCHES[k][0] + len(PATCHES[k][2]), k) for k in base]
    spans += [(v[0], v[0] + len(v[1]), k) for k, v in res.items()]
    spans.sort()
    for (a0, a1, k0), (b0, b1, k1) in zip(spans, spans[1:]):
        assert a1 <= b0, f"Ueberlappung {k0} {a0:#x}..{a1:#x} / {k1} {b0:#x}"
    return f"Layout: {len(spans)} Patches (Basis 13b + bw) ueberlappungsfrei"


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
            o = f'bytes.fromhex("{orig.hex()}")' if orig is not None else f'b"\\xff"*{len(code)}'
            print(f'    "{k}": (0x{addr:08X}, {o}, bytes.fromhex("{code.hex()}"),\n             "{desc}"),')
        return 0
    if a.check:
        sys.path.insert(0, str(ROOT / "tools"))
        from apply_patch import PATCHES
        bad = 0
        allres = dict(build_legacy())
        allres.update(res)
        for k, v in allres.items():
            addr, code = v[0], v[1]
            orig = v[3] if len(v) > 3 else b"\xff" * len(code)
            p = PATCHES.get(k)
            ok = p is not None and p[0] == addr and p[1] == orig and p[2] == code
            print(f"{k:7} {'OK' if ok else 'MISMATCH'}")
            bad += not ok
        return 1 if bad else 0
    img = (ROOT / "build/fwdc230b_dec.bin").read_bytes()
    print(selftest_data(img))
    print(selftest_curves(img))
    print("Effektive Kurve (Ausgang an Eingang j = x/64, x/32, x/16 [Anker], x/8, x/4):")
    print(eff_report(img))
    print(selftest_fx(res["CAVEFXB"][1]))
    print(selftest_bwa(res["CAVEBWA"][1]))
    print(selftest_bwb(res["CAVEBWB2"][1]))
    print(selftest_ton_equiv(res["CAVEBWB2"][1]))
    print(selftest_bwb(build_legacy()["CAVEBWB"][1], hardened=False))
    print(selftest_layout(res))
    for k, v in res.items():
        addr, code = v[0], v[1]
        if k in ("DTCV2",):
            print(f"===== {k} @ 0x{addr:08X}  ({len(code)} B Daten)")
            continue
        if k in ("DTMX", "CCMX", "CNMX"):
            print(f"===== {k} @ 0x{addr:08X}  {struct.unpack('<9h', v[3])} -> {struct.unpack('<9h', code)}")
            continue
        print(f"===== {k} @ 0x{addr:08X}  ({len(code)} B)  {code.hex()}")
        for i in dis(code, addr):
            print(f"  {i.address:08x}  {i.bytes.hex()}  {i.mnemonic:7} {i.op_str}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
