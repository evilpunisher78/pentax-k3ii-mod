#!/usr/bin/env python3
"""
stab_ref.py — 1.68 (notes/stage_fd3.md 21.4): Python-Referenz der zeitlichen Stabilisierung (fd3_glue.c FD3_STAB),
ganzzahlig und wortgenau wie der C-Code. Benutzt von build_stage_starts.py (Emulator-Referenz) und sim_stab.py.

Zustand (Hauptblock +0x450..+0x47F, nur FDS-Task; Woerter):
  0 flag  bit0 gueltig, bit1 Kandidat (Ausreisser) liegt vor, bit16..31 = pcnt & 0xFFFF des Kandidaten
  1 sid   Track-ID (Q-Record +0x14) des gehaltenen Paars
  2 sms   otm ms der letzten Uebernahme
  3 spc   pcnt der letzten Uebernahme
  4 sr0   Auge 0 (links im Bild) relativ zur Q-Gesichtsbox: int16 rx | int16 ry << 16, Q12 (4096 = Boxbreite/-hoehe)
  5 sr1   Auge 1
  6 sk    Augenbox-Halbe relativ: u16 kx*4096/Wq | u16 ky*4096/Hq << 16
  7 sbw   Q-Box der letzten Uebernahme: Wq | Hq << 16
  8 pr0   Kandidat Auge 0, 9 pr1 Kandidat Auge 1, 10 pk Kandidat k
  11 chk  = xor(Wort 0..10) ^ STAB_MAGIC  (sonst Zustand = leer)
Zaehler (+0x380..+0x38F, nur FDS-Task, je u32): 0 gehalten, 1 Ausreisser gehalten, 2 Kandidat bestaetigt
  (Wechsel), 3 Zustand verworfen (Q/G/K/S/L/D, anderes Gesicht, zu alt).
"""
M32 = 0xFFFFFFFF
STAB_MAGIC = 0x57AB1680
STAB_N = 10            # max. Ergebnisse seit der letzten Uebernahme
STAB_MS = 800          # max. ms seit der letzten Uebernahme
STAB_DEV_Q8 = 77       # Ausreisser: Abweichung > 0,30 x Augenabstand (L1, Box-relativ)
HOLD_OK = "CFRTB"      # Gruende, bei denen gehalten werden darf (Kopie/Suche ohne sicheres Paar)
NSTATE = 12


def s16(v):
    v &= 0xFFFF
    return v - 0x10000 if v & 0x8000 else v


def pack(a, b):
    return (a & 0xFFFF) | (b & 0xFFFF) << 16


def chk(w):
    c = STAB_MAGIC
    for x in w[:11]:
        c ^= x
    return c & M32


def rel(q, o, size):
    """Q-Koordinate -> Q12 relativ zur Box, auf [0, 4096] geklemmt (u32-Arithmetik wie C)."""
    d = q - o
    if d <= 0:
        return 0
    v = ((d << 12) & M32) // size
    return min(v, 4096)


def absq(r, o, size):
    """Q12 relativ -> Q-Koordinate in der Box [o, o+size-1]."""
    v = o + ((r * size) >> 12)
    return min(v, o + size - 1)


def step(state, ctr, r, rec, pcnt, ts, ts_ok, pair=None):
    """Ein FD-Ergebnis. state: 12 Woerter (Rohspeicher), ctr: 4 Zaehler. r: Grund aus locate ('A', 'C', ...).
    rec: (QX, QY, Wq, Hq, id). pair: bei 'A' (q[4], kx, ky) aus der Suche.
    Rueckgabe (state, ctr, out, mode): out = None (keine Ersetzung) oder (q[4], kx, ky);
    mode: 0 nichts, 1 A uebernommen, 2 gehalten (kein A), 3 Ausreisser -> gehalten, 4 Kandidat bestaetigt."""
    st = list(state)
    ctr = list(ctr)
    if st[11] != chk(st):
        st = [0] * NSTATE
    QX, QY, Wq, Hq, rid = rec
    valid = st[0] & 1
    inc = lambda i: ctr.__setitem__(i, (ctr[i] + 1) & M32)

    def clear():
        nonlocal st
        if st[0] & 1:
            inc(3)
        st = [0] * NSTATE

    def recon(i0, i1, ik):
        q = [absq(s16(st[i]), QX, Wq) if j == 0 else absq(s16(st[i] >> 16), QY, Hq)
             for i in (i0, i1) for j in (0, 1)]
        kx = max(1, (st[ik] & 0xFFFF) * Wq >> 12)
        ky = max(1, (st[ik] >> 16) * Hq >> 12)
        return q, kx, ky

    def store(base, q, kx, ky):
        st[base] = pack(rel(q[0], QX, Wq), rel(q[1], QY, Hq))
        st[base + 1] = pack(rel(q[2], QX, Wq), rel(q[3], QY, Hq))
        st[base + 2] = pack(min(((kx << 12) & M32) // Wq, 0xFFFF), min(((ky << 12) & M32) // Hq, 0xFFFF))

    def accept(q, kx, ky):
        st[0] = 1
        st[1], st[2], st[3] = rid & M32, ts & M32, pcnt & M32
        store(4, q, kx, ky)
        st[7] = pack(Wq, Hq)
        st[8] = st[9] = st[10] = 0

    mode, out = 0, None
    if Wq == 0 or Hq == 0 or Wq > 0x7FFF or Hq > 0x7FFF or not ts_ok or r not in ("A",) + tuple(HOLD_OK):
        clear()
    else:
        sw, sh = st[7] & 0xFFFF, st[7] >> 16
        same = valid and st[1] == rid & M32 and 3 * Wq >= 2 * sw and 2 * Wq <= 3 * sw and 3 * Hq >= 2 * sh \
            and 2 * Hq <= 3 * sh and ((pcnt - st[3]) & M32) <= STAB_N and ((ts - st[2]) & M32) <= STAB_MS
        if valid and not same:
            clear()
            valid = 0
        if r == "A":
            q, kx, ky = pair
            if not valid:
                accept(q, kx, ky)
                mode, out = 1, (q, kx, ky)
            else:
                n0 = [rel(q[0], QX, Wq), rel(q[1], QY, Hq), rel(q[2], QX, Wq), rel(q[3], QY, Hq)]
                h = [s16(st[4]), s16(st[4] >> 16), s16(st[5]), s16(st[5] >> 16)]
                iod = abs(h[2] - h[0]) + abs(h[3] - h[1])
                thr = (iod * STAB_DEV_Q8) >> 8
                dev = lambda a, b: max(abs(a[0] - b[0]) + abs(a[1] - b[1]), abs(a[2] - b[2]) + abs(a[3] - b[3]))
                if dev(n0, h) <= thr:
                    accept(q, kx, ky)
                    mode, out = 1, (q, kx, ky)
                else:
                    pend = st[0] & 2 and (st[0] >> 16) == ((pcnt - 1) & 0xFFFF)
                    p = [s16(st[8]), s16(st[8] >> 16), s16(st[9]), s16(st[9] >> 16)]
                    if pend and dev(n0, p) <= thr:
                        accept(q, kx, ky)
                        inc(2)
                        mode, out = 4, (q, kx, ky)
                    else:
                        store(8, q, kx, ky)
                        st[0] = (st[0] & 1) | 2 | (pcnt & 0xFFFF) << 16
                        inc(1)
                        mode, out = 3, recon(4, 5, 6)
        elif valid:
            inc(0)
            mode, out = 2, recon(4, 5, 6)
    st[11] = chk(st)
    return st, ctr, out, mode
