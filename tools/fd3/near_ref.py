#!/usr/bin/env python3
"""
near_ref.py — 1.72 (notes/stage_fd3.md 23): Python-Referenz der Vorgabe "kameranahes Auge" (fd3_glue.c FD3_NEAR),
wortgenau wie nr_step/nr_force. Benutzt von build_stage_near.py und der Folgen-Simulation (python3 near_ref.py).

Zustand (Hauptblock): w0 +0x390 = P | C<<8 | n<<16, w1 +0x394 = Track-ID, w2 +0x398 = w0 ^ w1 ^ NR_MAGIC.
Zaehler: +0x39C Wechsel von P, +0x3A0 Ausgaben mit Vorgabe links, +0x3A4 ohne Vorgabe, +0x3A8 mit Vorgabe rechts.
Befund o: Yaw >= +22 -> 2 (bildrechtes Auge naeher), Yaw <= -22 -> 1 (bildlinkes), sonst 0; None = nicht pruefbar.
Vorzeichen belegt per AHFD-Emulator (Abschnitt 23.2): Yaw +45 wird fuer Gesichter mit Nase bildlinks gemeldet.
"""
M32 = 0xFFFFFFFF
NR_MAGIC = 0x4EA21720
NR_YAW = 22
NR_N = 3


def obs_of(yaw):
    return 2 if yaw >= NR_YAW else (1 if yaw <= -NR_YAW else 0)


def step(w, o, rid):
    """w = [w0, w1, w2, c_switch]; o = Befund (0..2) oder None; rid = Track-ID. Rueckgabe (w, ret) mit
    ret = (o oder 3) | P << 8 (wie nr_step)."""
    w0, w1, w2, csw = w
    if w2 != (w0 ^ w1 ^ NR_MAGIC) & M32:
        w0 = w1 = 0
    if o is not None:
        if rid != w1:
            w0, w1 = 0, rid & M32
        P, C, n = w0 & 0xFF, (w0 >> 8) & 0xFF, (w0 >> 16) & 0xFF
        if o == P:
            C, n = P, 0
        elif o == C:
            n = min(n + 1, 255)
            if n >= NR_N:
                P, n = C, 0
                csw = (csw + 1) & M32
        else:
            C, n = o, 1
        w0 = P | C << 8 | n << 16
    w2 = (w0 ^ w1 ^ NR_MAGIC) & M32
    return [w0, w1, w2, csw], (3 if o is None else o) | (w0 & 0xFF) << 8


def force(P, s1, s2):
    """Beide Slots auf das nahe Auge (P 1 = bildlinks, 2 = bildrechts); Rueckgabe (s1, s2, Zaehlerindex 0 links,
    1 keine, 2 rechts)."""
    if P in (1, 2):
        one = s1[0] == s2[0] or ((P == 2) == (s1[0] > s2[0]))
        return (s1, s1, 0 if P == 1 else 2) if one else (s2, s2, 0 if P == 1 else 2)
    return s1, s2, 1


def simulate(seqs=400, n=150, seed=1720):
    """Folgen: Kopf frontal/gedreht (Phasen 5..40 Ergebnisse), AHFD-Yaw mit Aussetzern (Yaw 0 trotz Drehung 30 %),
    vereinzelt falsches Vorzeichen (3 %), Gesichtswechsel ~1/120, Rohliste nicht pruefbar 2 %. Kennzahlen: Anteil
    Ergebnisse mit Ziel = nahes Auge waehrend Drehung (1.68-Modell: CAVE4C waehlt geometrisch, im Kameramodell
    zufaellig bzw. systematisch ein Auge -> 50 %), Wechsel je 100 Ergebnisse, Verzoegerung nach Drehbeginn."""
    import random
    rnd = random.Random(seed)
    tot = dict(turn=0, near=0, front=0, forced_front=0, switches=0, n=0, delay=[])
    for _ in range(seqs):
        w = [0, 0, 0, 0]
        rid, turn, left = 1, 0, 0
        since = None
        for t in range(n):
            if rnd.random() < 1 / 120:
                rid += 1
            if left <= 0:
                turn = rnd.choice((0, 0, 1, 2))           # 0 frontal, 1 nahes Auge bildlinks, 2 bildrechts
                left = rnd.randint(5, 40)
                since = 0 if turn else None
            left -= 1
            yaw = 0
            if turn:
                yaw = (-45 if turn == 1 else 45) if rnd.random() > 0.3 else 0
                if rnd.random() < 0.03:
                    yaw = -yaw
            elif rnd.random() < 0.03:
                yaw = rnd.choice((-45, 45))
            o = None if rnd.random() < 0.02 else obs_of(yaw)
            P0 = w[0] & 0xFF
            w, ret = step(w, o, rid)
            P = ret >> 8
            tot["n"] += 1
            tot["switches"] += P != P0
            if turn:
                tot["turn"] += 1
                tot["near"] += P == turn
                if since is not None:
                    if P == turn:
                        tot["delay"].append(since)
                        since = None
                    else:
                        since += 1
            else:
                tot["front"] += 1
                tot["forced_front"] += P != 0
    return tot


if __name__ == "__main__":
    import statistics
    r = simulate()
    print(f"Ergebnisse {r['n']}: bei Drehung Ziel = nahes Auge {r['near'] / r['turn']:.2f} (1.68: Geometrie, ~0,5), "
          f"frontal mit Vorgabe {r['forced_front'] / r['front']:.2f}, Wechsel der Vorgabe je 100 {100 * r['switches'] / r['n']:.2f}, "
          f"Verzoegerung Median {statistics.median(r['delay'])} Ergebnisse")
