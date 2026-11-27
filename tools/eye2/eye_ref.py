#!/usr/bin/env python3
"""
eye_ref.py — Integer-Referenzmodell "Stufe eye2": Iris-/Pupillenmitte um die grobe AHFD-Augenbox.
Unabhaengige Gegenprobe zu tools/eye2/eye_refine.c (bitgleich, test_eye_ref.py --c, arm_check.py).

Algorithmus (notes/eye2_algorithm.md):
  A) Raster: ROI GW x GH Zellen (Zellkante c = E*CELL_Q8/256, E = Augenbox-Kante) um die Boxmitte,
     Zellmittelwert aus n x n Stichproben (Schritt s = c >> SUB_SHIFT). -> grid[GH][GW] u8 (Stack).
  B) Flanken-Kontrast: fuer jede Kandidatenzelle
        I  = Summe Innenblock (2*IN+1)^2 Zellen          (Iris);  CM: Ie = (I + k*hellste Innenspalte)/2
        Fl = Summe linker Flankenblock (2*IN+1) x FL     (Sklera links)
        Fr = Summe rechter Flankenblock                  (Sklera rechts)
        Fb = Summe Block unterhalb FL x (2*IN+1)         (Unterlid/Haut, BL=1)
        S  = min(Fl,Fr,Fb)*nI - Ie*nF                   (= nI*nF * (Flankenmittel - Innenmittel))
        score = S - PRIOR * d2                           (d2 = Abstand zur Boxmitte in Halbzellen^2)
     min() der beiden Flanken toetet laengliche dunkle Strukturen (Braue, Brillenbuegel, Lidstrich,
     geschlossenes Auge) und einseitig dunkle Raender (Haare, Schatten), Iris hat beidseitig Sklera.
  C) Eindeutigkeit: bestes S2 ausserhalb +-EXCL Zellen um den Sieger.
  D) Fein: 1..FINE_IT Iterationen gewichteter Schwerpunkt w = max(0, T - Y) im Vollbild um den Sieger,
     T = (Innen- + Flankenmittel)/2, Fenster +-FINE_HX/FINE_HY Viertelzellen, Schritt sf.
  E) Konfidenz = Weber-Kontrast (Q8) * Eindeutigkeit (Q8) >> 8, 0..255.
     conf < CONF_THR -> ok=0 und Ausgabe = Boxmitte (Rueckfall).

Schnittstelle (1:1 wie eye_refine.c):
  eye_refine(img, stride, W, H, bx, by, bw, bh, p=DEFAULT) -> (x_q4, y_q4, conf, ok, dbg)
    img        : Bytefolge, Pixel (x,y) = img[y*stride + x], 8-Bit-Luma
    bx,by,bw,bh: Augenbox in Pixeln desselben Bildes (AHFD: quadratisch, Kante = Augenabstand/2)
    x_q4,y_q4  : Ergebnis in 1/16 Pixel, Pixel i ueberdeckt [i, i+1) -> Pixelmitte = 16*i + 8
    conf       : 0..255 ; ok = conf >= CONF_THR (sonst x/y = Boxmitte)
    dbg        : dict nur fuer Host-Tests (nicht Teil der Assembler-Schnittstelle)

Arbeitsspeicher: grid GW*GH Bytes (Default 20*14 = 280 B) + ~16 Woerter Register/Spill.
Divisionen pro Aufruf: 1 udiv (Kehrwert Zellmittel) + 2 udiv (Boxmitte in Halbzellen) + 1 udiv (T)
  + 2 idiv je Fein-Iteration + 2 udiv Konfidenz  -> <= 10.
Ueberlaufgrenzen (alle < 2^31, im Code per assert geprueft): siehe Kommentare "BOUND".
"""

DEFAULT = dict(
    GW=20, GH=14,        # Rastergroesse in Zellen (Bytes = GW*GH)
    CELL_Q8=28,          # Zellkante = E*28/256 ~ 0.11 E ; Irisdurchmesser ~0.37 E ~ 3.4 Zellen
    CMAX=32,             # Zellkante max. (BOUND fuer Fein-Summen)
    SUB_SHIFT=2,         # Stichprobenschritt in der Zelle s = max(1, c >> 2) -> <= 7x7 Stichproben
    IN=1,                # Innenblock (2*IN+1)^2 Zellen
    FL=2,                # Flankenbreite in Zellen
    CM=1,                # 1: Innenblock mit hellster Innenspalte mischen (gegen duenne senkrechte Linien)
    BL=1,                # 1: zusaetzlich Block unterhalb (Unterlid/Haut) in min() -> toetet senkrechte Balken
    PRIOR=6,             # Strafterm je Halbzelle^2, in S-Einheiten (S = 54 * Grauwertkontrast)
    EXCL=2,              # Eindeutigkeit: Kandidaten mit max(|dx|,|dy|) > EXCL Zellen
    FINE_IT=2,           # Fein-Iterationen (0 = nur Rasterzelle)
    FINE_HX=8, FINE_HY=6,  # Fein-Fenster-Halbbreite in Viertelzellen (8 -> 2 Zellen)
    FINE_N=16,           # Zielanzahl Stichproben je Achse im Fein-Fenster
    UNIQ_K=4,            # Eindeutigkeit: u = min(256, (S1-S2)*256*UNIQ_K/S1)
    CONF_PRIOR=1,        # Konfidenz aus S - Prior
    CONF_THR=20,         # Rueckfallschwelle 0..255 (Hi-Res); FD-Bild: 30
    EMIN=9,              # Boxkante < EMIN Pixel -> kein Versuch (Iris < ~3 px, Zelle = 1 px: unzuverlaessig)
)


def _idiv(a, b):
    """C/ARM-Semantik: Rundung gegen 0 (__aeabi_idiv)."""
    q = abs(a) // abs(b)
    return q if (a >= 0) == (b > 0) else -q


def build_grid(img, stride, W, H, bx, by, bw, bh, p=DEFAULT):
    """Schritt A. Rueckgabe (grid als Liste GH*GW, geom) oder (None, grund)."""
    GW, GH = p["GW"], p["GH"]
    E = bw if bw > bh else bh
    if E <= 0 or E < p["EMIN"]:
        return None, "box"
    c = (E * p["CELL_Q8"] + 128) >> 8
    if c < 1:
        c = 1
    if c > p["CMAX"]:
        c = p["CMAX"]
    s = c >> p["SUB_SHIFT"]
    if s < 1:
        s = 1
    n = c // s                       # Stichproben je Achse, 1..7 (c<=32, SUB_SHIFT=2) ; udiv oder Schleife
    cnt = n * n
    recip = 65536 // cnt             # udiv #1 ; mean = (sum*recip)>>16, BOUND sum <= 255*49 -> < 2^24
    cx2, cy2 = 2 * bx + bw, 2 * by + bh   # doppelte Boxmitte
    if cx2 < 0 or cy2 < 0 or cx2 > 2 * W or cy2 > 2 * H:
        return None, "box"                 # Boxmitte ausserhalb -> uq/vq unten immer >= 0
    RW, RH = GW * c, GH * c
    if RW > W or RH > H:
        return None, "roi>img"
    x0 = (cx2 - RW) >> 1             # asr (Boden)
    y0 = (cy2 - RH) >> 1
    if x0 < 0:
        x0 = 0
    if x0 > W - RW:
        x0 = W - RW
    if y0 < 0:
        y0 = 0
    if y0 > H - RH:
        y0 = H - RH
    grid = [0] * (GW * GH)
    for gy in range(GH):
        ry = y0 + gy * c
        for gx in range(GW):
            rx = x0 + gx * c
            acc = 0
            for ky in range(n):
                row = (ry + ky * s) * stride + rx
                for kx in range(n):
                    acc += img[row + kx * s]
            m = (acc * recip) >> 16
            assert 0 <= m <= 255
            grid[gy * GW + gx] = m
    # Boxmitte in Halbzell-Einheiten des Rasters (fuer den Strafterm), udiv #2/#3
    uq = ((cx2 - 2 * x0) + (c >> 1)) // c    # >= 0 da Box im ROI-Bereich bzw. geklemmt
    vq = ((cy2 - 2 * y0) + (c >> 1)) // c
    return grid, dict(c=c, s=s, n=n, x0=x0, y0=y0, uq=uq, vq=vq, E=E)


def _block(grid, GW, gx, gy, IN, FL, BL, CM):
    """Innen-Summe I, effektive Innen-Summe Ie und min(links, rechts, unten) der Flanken-Summen
    (alle nF = (2IN+1)*FL Zellen). Unterer Block: Zeilen gy+IN+1 .. gy+IN+FL, Spalten gx-IN..gx+IN (BL=1).
    CM=1: Ie = (I + k*Cmax) >> 1, Cmax = hellste Innenspalte (k Zellen) -> duenne senkrechte Linien im
    Innenblock (Brillenrahmen) zaehlen kaum, eine Iris fuellt alle Spalten."""
    k = 2 * IN + 1
    I = Fl = Fr = 0
    Cmax = 0
    for xx in range(gx - IN, gx + IN + 1):
        col = 0
        for yy in range(gy - IN, gy + IN + 1):
            col += grid[yy * GW + xx]
        I += col
        if col > Cmax:
            Cmax = col
    for yy in range(gy - IN, gy + IN + 1):
        b = yy * GW
        for xx in range(gx - IN - FL, gx - IN):
            Fl += grid[b + xx]
        for xx in range(gx + IN + 1, gx + IN + 1 + FL):
            Fr += grid[b + xx]
    Fm = Fl if Fl < Fr else Fr
    if BL:
        Fb = 0
        for yy in range(gy + IN + 1, gy + IN + 1 + FL):
            b = yy * GW
            for xx in range(gx - IN, gx + IN + 1):
                Fb += grid[b + xx]
        if Fb < Fm:
            Fm = Fb
    Ie = (I + k * Cmax) >> 1 if CM else I
    return I, Ie, Fm


def scan(grid, g, p=DEFAULT):
    """Schritte B/C. Rueckgabe (bgx, bgy, S1raw, I, Fmin, S2raw)."""
    GW, GH, IN, FL, BL, CM = p["GW"], p["GH"], p["IN"], p["FL"], p["BL"], p["CM"]
    k = 2 * IN + 1
    ylo, yhi = IN, GH - IN - (FL if BL else 0)     # Kandidatenzeilen [ylo, yhi)
    nI, nF = k * k, k * FL
    best = None
    bsc = -(1 << 30)
    for gy in range(ylo, yhi):
        for gx in range(IN + FL, GW - IN - FL):
            I, Ie, Fm = _block(grid, GW, gx, gy, IN, FL, BL, CM)
            S = Fm * nI - Ie * nF            # BOUND |S| <= 255*nI*nF = 13770
            du = 2 * gx + 1 - g["uq"]
            dv = 2 * gy + 1 - g["vq"]
            sc = S - p["PRIOR"] * (du * du + dv * dv)   # BOUND d2 <= (2*GW)^2*2 = 3200 -> |sc| < 2^16
            if sc > bsc:                     # strikt: erster Treffer in Zeilenreihenfolge gewinnt
                bsc = sc
                best = (gx, gy, S, I, Fm, sc)
    bgx, bgy, S1, I1, F1, P1 = best
    # zweiter Durchlauf: bestes S (ohne Prior) ausserhalb des Ausschlussfensters
    S2 = 0
    for gy in range(ylo, yhi):
        for gx in range(IN + FL, GW - IN - FL):
            ax = gx - bgx if gx > bgx else bgx - gx
            ay = gy - bgy if gy > bgy else bgy - gy
            if ax <= p["EXCL"] and ay <= p["EXCL"]:
                continue
            I, Ie, Fm = _block(grid, GW, gx, gy, IN, FL, BL, CM)
            S = Fm * nI - Ie * nF
            if S > S2:
                S2 = S
    return bgx, bgy, S1, I1, F1, S2, P1


def fine(img, stride, W, H, g, bgx, bgy, T, p=DEFAULT):
    """Schritt D. Rueckgabe (x_q4, y_q4)."""
    c = g["c"]
    fx = g["x0"] + bgx * c + (c >> 1)      # Pixelindex der Zellmitte
    fy = g["y0"] + bgy * c + (c >> 1)
    xq, yq = fx * 16 + 8, fy * 16 + 8
    hx = (p["FINE_HX"] * c) >> 2
    hy = (p["FINE_HY"] * c) >> 2
    if hx < 1:
        hx = 1
    if hy < 1:
        hy = 1
    sf = (2 * hx) // p["FINE_N"]           # konstante Division -> im Asm: Shift, da FINE_N=16
    if sf < 1:
        sf = 1
    for _ in range(p["FINE_IT"]):
        xa, xb, ya, yb = fx - hx, fx + hx, fy - hy, fy + hy
        if xa < 0:
            xa = 0
        if ya < 0:
            ya = 0
        if xb > W - 1:
            xb = W - 1
        if yb > H - 1:
            yb = H - 1
        sw = sx = sy = 0
        y = ya
        while y <= yb:
            row = y * stride
            dy = y - fy
            x = xa
            while x <= xb:
                v = img[row + x]
                if v < T:
                    w = T - v
                    sw += w
                    sx += w * (x - fx)
                    sy += w * dy
                x += sf
            y += sf
        # BOUND: w<=255, |off|<=hx<=2*CMAX=64, Stichproben<=(2*64/sf+1)^2 ~ 17^2..65^2
        assert abs(sx) * 16 < 1 << 31 and abs(sy) * 16 < 1 << 31 and sw < 1 << 31
        if sw == 0:
            break
        ddx = _idiv(sx * 16, sw)           # idiv
        ddy = _idiv(sy * 16, sw)           # idiv
        xq = fx * 16 + 8 + ddx
        yq = fy * 16 + 8 + ddy
        fx = xq >> 4                        # neues Fensterzentrum (Pixel, Boden)
        fy = yq >> 4
    return xq, yq


def eye_refine(img, stride, W, H, bx, by, bw, bh, p=DEFAULT):
    cxq = (2 * bx + bw) * 8                 # Boxmitte Q4
    cyq = (2 * by + bh) * 8
    grid, g = build_grid(img, stride, W, H, bx, by, bw, bh, p)
    if grid is None:
        return cxq, cyq, 0, 0, dict(reason=g)
    bgx, bgy, S1, I1, F1, S2, P1 = scan(grid, g, p)
    nI = (2 * p["IN"] + 1) ** 2
    nF = (2 * p["IN"] + 1) * p["FL"]
    conf = 0
    if S1 > 0:
        # Weber-Kontrast Q8: (Fm - Im)/Fm = S1 / (F1*nI)   udiv ; BOUND S1*256 < 2^22
        Sp = P1 if p["CONF_PRIOR"] else S1     # Konfidenz aus Score inkl. Prior (ferne Kandidaten brauchen mehr Kontrast)
        web = (Sp * 256) // (F1 * nI + 1) if Sp > 0 else 0
        if web > 256:
            web = 256
        d = S1 - S2 if S2 > 0 else S1
        u = (d * 256 * p["UNIQ_K"]) // S1  # udiv ; BOUND d*256*4 < 2^24
        if u > 256:
            u = 256
        if u < 0:
            u = 0
        conf = (web * u) >> 8
        if conf > 255:
            conf = 255
    dbg = dict(g=g, bgx=bgx, bgy=bgy, S1=S1, S2=S2, I=I1, F=F1, grid=grid)
    if conf < p["CONF_THR"]:
        return cxq, cyq, conf, 0, dbg
    # Schwelle T = (Innenmittel + Flankenmittel)/2 = (I*nF + F*nI) / (2*nI*nF)   udiv
    T = (I1 * nF + F1 * nI) // (2 * nI * nF)
    if p["FINE_IT"] > 0:
        xq, yq = fine(img, stride, W, H, g, bgx, bgy, T, p)
    else:
        c = g["c"]
        xq = (g["x0"] + bgx * c) * 16 + c * 8
        yq = (g["y0"] + bgy * c) * 16 + c * 8
    dbg["T"] = T
    return xq, yq, conf, 1, dbg


def cost(E, p=DEFAULT):
    """Grobe Operationszaehlung fuer eine Boxkante E (Pixel)."""
    c = max(1, min(p["CMAX"], (E * p["CELL_Q8"] + 128) >> 8))
    s = max(1, c >> p["SUB_SHIFT"])
    n = c // s
    GW, GH, IN, FL = p["GW"], p["GH"], p["IN"], p["FL"]
    k = 2 * IN + 1
    px_grid = GW * GH * n * n
    lines_grid = GH * n                       # DRAM-Zeilen (je Zeile ~GW*c Bytes zusammenhaengend)
    BL = p["BL"]
    cand = (GH - 2 * IN - (FL if BL else 0)) * (GW - 2 * IN - 2 * FL)
    cell_reads = 2 * cand * k * (k + 2 * FL + (FL if BL else 0))
    hx = max(1, (p["FINE_HX"] * c) >> 2)
    hy = max(1, (p["FINE_HY"] * c) >> 2)
    sf = max(1, (2 * hx) // p["FINE_N"])
    px_fine = p["FINE_IT"] * ((2 * hx) // sf + 1) * ((2 * hy) // sf + 1)
    roi_bytes = GW * c
    cache_lines = lines_grid * ((roi_bytes + 31) // 32 + 1) + p["FINE_IT"] * ((2 * hy) // sf + 1) * ((2 * hx + 31) // 32 + 1)
    return dict(c=c, s=s, n=n, px_grid=px_grid, cand=cand, cell_reads=cell_reads, px_fine=px_fine,
                cache_lines=cache_lines, mul=cand * 2 * 3 + px_fine * 3 + GW * GH)
