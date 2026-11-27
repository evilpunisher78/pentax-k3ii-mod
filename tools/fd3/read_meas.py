#!/usr/bin/env python3
"""
read_meas.py — Auswertung der Zeitmessung 1.74 (notes/stage_fd3.md 24) aus C:\\FD3CROP.BIN.

  python3 tools/fd3/read_meas.py build/body/run174/FD3CROP.BIN

Messfeld = Dump-Block +0x5410..+0x54FF (fd3_glue.c mt_pre/mt_post, Hook HGF um FdGetFrame). Je Schleifendurchlauf des
FDS-Tasks (Eintritt FdGetFrame n -> Eintritt n+1):
  Periode  = Abstand zweier Eintritte (= Takt der Gesichtserkennung)
  Warten   = Dauer von FdGetFrame (immer inkl. D-Cache-Flush, dazu ggf. Warten auf die Hardware-Kaskade)
  Detect   = Ende FdGetFrame -> Start des eigenen Producers (Detect + GetResult + FUN_02752a08 + Listener bis zum Hook)
  Rest     = Start Producer -> naechster Eintritt (eigene Augensuche + Rest des Listeners)
  Arbeit   = Ende FdGetFrame -> naechster Eintritt in Laeufen OHNE Producer (kein Hauptgesicht)
"""
import struct, sys

K_SIZE, K_MAGIC = 0x5500, 0xFD3C0D01
MT_OFF, MT_SIZE, MT_MAGIC = 0x5410, 0xF0, 0xFD3E7401
MS_EDGES = (5, 10, 20, 40, 60, 80, 120)
CD_EDGES = (0, 3, 10, 30, 100, 300, 1000)
MS_NAMES = ["<5", "<10", "<20", "<40", "<60", "<80", "<120", ">=120"]
CD_NAMES = ["0", "1-3", "4-10", "11-30", "31-100", "101-300", "301-1000", ">1000"]


def cms(v):
    for i, e in enumerate(MS_EDGES):
        if v < e:
            return i
    return 7


def ccd(v):
    for i, e in enumerate(CD_EDGES):
        if v <= e:
            return i
    return 7


def parse(d):
    assert len(d) >= K_SIZE, f"Datei zu kurz: {len(d)} B"
    u32 = lambda o: struct.unpack_from("<I", d, o)[0]
    assert u32(0) == K_MAGIC, f"kein Dump-Block (Magic {u32(0):#x})"
    m = d[MT_OFF:MT_OFF + MT_SIZE]
    r = lambda o: struct.unpack_from("<I", m, o)[0]
    h = lambda o, n: list(struct.unpack_from(f"<{n}H", m, o))
    if r(0) != MT_MAGIC:
        return None
    return dict(state=r(4), n=r(0x20), still=r(0x24), bad=r(0x28), s_per=r(0x2c), s_wait=r(0x30), s_det=r(0x34),
                s_post=r(0x38), n_prod=r(0x3c), s_nof=r(0x40), n_nof=r(0x44), s_lv=r(0x48), s_cand=r(0x4c),
                max_cand=r(0x50), mx=h(0x54, 4), h_per=h(0x60, 8), h_wait=h(0x70, 8), h_det=h(0x80, 8),
                h_done=h(0x90, 4), h_lvw=h(0x98, 4), h_nof=h(0xa0, 8), h_cand=h(0xb0, 8),
                sdet_c=list(struct.unpack_from("<8I", m, 0xc0)), ndet_c=h(0xe0, 8),
                version=d[0x40:0x44].decode("ascii", "replace"), pcnt=u32(0x4c),
                sum_ok=sum(struct.unpack(f"<{K_SIZE // 4}I", d[:K_SIZE])) & 0xFFFFFFFF == 0)


def row(name, hist, names):
    tot = sum(hist) or 1
    return f"  {name:<10}" + "".join(f"{names[i]:>9}" for i in range(len(hist))) + "\n" + \
           " " * 12 + "".join(f"{100 * v / tot:8.1f}%" for v in hist) + "\n" + \
           " " * 12 + "".join(f"{v:>9}" for v in hist)


def report(x):
    if x is None:
        return "kein Messfeld (Magic fehlt): Image aelter als 1.74, oder seit dem Einschalten nie ein Gesicht im Live View"
    n, npd, nnf = x["n"], x["n_prod"], x["n_nof"]
    out = [f"FD3-Zeitmessung, Firmware {x['version']}, Producer-Laeufe gesamt {x['pcnt']}"
           + ("" if x["sum_ok"] else "  [Dateisumme stimmt nicht: FDS lief waehrend des Schreibens, Werte trotzdem brauchbar]")]
    out.append(f"Durchlaeufe im Live View {n}; LV stand (Sucher/Menue) {x['still']}; verworfen (Pause > 2 s o. ae.) {x['bad']}")
    if n >= 0xFFFF:
        out.append("Messung voll (65535 Durchlaeufe) und eingefroren: Werte gelten fuer die ersten 65535 Durchlaeufe seit dem Einschalten")
    if not n:
        return "\n".join(out + ["keine Durchlaeufe gemessen"])
    av = lambda s, k: f"{s / k:6.1f}" if k else "   n/a"
    per = x["s_per"] / n
    out.append(f"Periode  Mittel {av(x['s_per'], n)} ms  max {x['mx'][0]} ms  = {x['s_lv'] / n:.2f} LV-Frames "
               f"({x['s_per'] / max(x['s_lv'], 1):.1f} ms je LV-Frame) -> {1000 / per:.1f} Ergebnisse/s")
    out.append(f"Warten   Mittel {av(x['s_wait'], n)} ms  max {x['mx'][1]} ms  = {100 * x['s_wait'] / max(x['s_per'], 1):.0f} % der Periode")
    out.append(f"Mit Gesicht (Producer lief): {npd} Laeufe ({100 * npd / n:.0f} %)")
    out.append(f"  Detect Mittel {av(x['s_det'], npd)} ms  max {x['mx'][2]} ms")
    out.append(f"  Rest   Mittel {av(x['s_post'], npd)} ms  max {x['mx'][3]} ms  (eigene Augensuche + Listener; jeder 64. Lauf + Eichung ~10 ms)")
    out.append(f"Ohne Producer-Lauf (kein Hauptgesicht): {nnf} Laeufe, Arbeit Mittel {av(x['s_nof'], nnf)} ms")
    if n - npd - nnf:
        out.append(f"Nicht aufteilbar (Producer-Zeit ausserhalb des Laufs): {n - npd - nnf}")
    out.append("")
    out.append("Histogramme (ms-Klassen; Zeile 2 Anteil, Zeile 3 Anzahl)")
    out.append(row("Periode", x["h_per"], MS_NAMES))
    out.append(row("Warten", x["h_wait"], MS_NAMES))
    out.append(row("Detect", x["h_det"], MS_NAMES))
    out.append(row("ohne Ges.", x["h_nof"], MS_NAMES))
    out.append("")
    out.append("Fertige Bilder bei Eintritt in FdGetFrame (0 = FDS wartet auf die Hardware, >= 1 = Hardware wartet auf den FDS)")
    out.append(row("fertig", x["h_done"], ["0", "1", "2", ">=3"]))
    out.append("LV-Frames waehrend des Wartens")
    out.append(row("Frames", x["h_lvw"], ["0", "1", "2", ">=3"]))
    out.append("")
    nk = sum(x["h_cand"])
    out.append("(Kandidaten = Deskriptor +0x24 = Summe der drei Pass-Zaehler der Hardware; Deutung als Kandidatenzahl vermutet)")
    out.append(f"Kandidaten der Hardware-Kaskade je Bild: Mittel {x['s_cand'] / nk if nk else 0:.1f}, max {x['max_cand']}")
    out.append(row("Kandidaten", x["h_cand"], CD_NAMES))
    out.append("  Detect-Zeit je Kandidatenklasse (nur Laeufe mit Gesicht):")
    out.append(" " * 12 + "".join(f"{(str(round(s / k, 1)) + ' ms') if k else '-':>9}" for s, k in zip(x["sdet_c"], x["ndet_c"])))
    out.append(" " * 12 + "".join(f"{k:>9}" for k in x["ndet_c"]))
    out.append("")
    w, d0 = x["s_wait"] / n, x["h_done"][0] / max(sum(x["h_done"]), 1)
    ws = w / per
    out.append("Lesart (massgeblich ist der Anteil Warten an der Periode):")
    if ws > 0.5:
        out.append(f"  Warten {w:.0f} ms von {per:.0f} ms ({100 * ws:.0f} %), in {100 * d0:.0f} % der Laeufe lag bei Eintritt kein "
                   f"fertiges Bild vor -> der FDS wartet auf die Hardware-Kaskade. Software kuerzen bringt wenig; "
                   f"Hebel = eigene Verfolgung pro LV-Frame.")
    elif ws < 0.2:
        out.append(f"  Warten nur {w:.0f} ms von {per:.0f} ms ({100 * ws:.0f} %) -> Software (Detect/Rest/Verdraengung) bestimmt "
                   f"den Takt. Hebel = Detect verschlanken, Prioritaet, eigene Suche verbilligen.")
    else:
        out.append(f"  Gemischt: Warten {w:.0f} ms von {per:.0f} ms ({100 * ws:.0f} %); {100 * d0:.0f} % der Laeufe ohne fertiges "
                   f"Bild bei Eintritt.")
    return "\n".join(out)


if __name__ == "__main__":
    if len(sys.argv) != 2:
        print(__doc__)
        raise SystemExit(2)
    print(report(parse(open(sys.argv[1], "rb").read())))
