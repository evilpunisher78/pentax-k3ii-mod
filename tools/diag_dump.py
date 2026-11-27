#!/usr/bin/env python3
"""
diag_dump.py — Leser fuer D:\\MODLOG\\DIAGnnnn.TXT der Stufe 2.32 "lvdiag3" (notes/stage_lvdiag3.md).

Zeilen: "tttttttt <Text>" (ms seit Einschalten). Arten (erstes Wort):
  A I L F   Periodik wie 2.24/2.30          C   Gains g_R/g_B + hellster Block (R,Gr,Gb,B,Y), je ~1 s
  S         Aufnahme (Zaehler, Stand davor) D   Fortsetzung: Lichter-Versatz, P98, Messmodus, Gains, hellster Block, Gesicht
  KYzz KRzz KGzz KBzz   LV-Raster vor der Aufnahme: LogCompY (AE+0x50), R, Gr, B der Blockquelle; zz = Rasterzeile
  T U       Standbild-Statistik (StoreImage-Hook): Kopf / je Kanal Max/Anzahl >= 0xFF0/Mittel
  JYzz JRzz JGzz JBzz   Standbild-Raster (IQ-Blockstatistik Y, R, Gr, B), nur bei W*H <= 1024
  W         Status je Schreibvorgang (Task T / [Firmware Info] F)
Rasterzeile: je Zelle 2 Zeichen, Wert = 64*(c1-48) + (c2-48), 0..4095 (Zeichen '0'..'o').

  python3 tools/diag_dump.py DIAG0001.TXT              # Uebersicht
  python3 tools/diag_dump.py DIAG0001.TXT --pgm out/   # Raster als 16-bit-PGM (Maxval 4095)
  python3 tools/diag_dump.py DIAG0001.TXT --csv out/   # Raster als CSV
Als Modul: parse(text) -> dict(head, shots, stills, lines); decode_row / encode_row.
"""
import argparse, re, sys
from pathlib import Path

GRID_RE = re.compile(r"([KJ])([YRGB])(\d\d) (\S*)$")


def encode_row(vals):
    """Referenz der Kodierung im Blob (w_cells): 2 Zeichen je Zelle, auf 0..4095 geklemmt"""
    out = []
    for v in vals:
        v = max(0, min(4095, v))
        out.append(chr(48 + (v >> 6)) + chr(48 + (v & 63)))
    return "".join(out)


def decode_row(s):
    if len(s) % 2:
        raise ValueError(f"ungerade Laenge {len(s)}")
    out = []
    for i in range(0, len(s), 2):
        a, b = ord(s[i]) - 48, ord(s[i + 1]) - 48
        if not (0 <= a < 64 and 0 <= b < 64):
            raise ValueError(f"Zeichen ausserhalb '0'..'o': {s[i:i + 2]!r}")
        out.append(a * 64 + b)
    return out


def fields(txt):
    """'S N123 +1 P5 M2304' -> {'N': '123', '+': '1', ...}: Buchstaben-Praefix (bzw. '+') = Schluessel, Rest = Wert"""
    d = {}
    for tok in txt.split()[1:]:
        m = re.match(r"([A-Za-z]+|\+)(.*)$", tok)
        if m and m.group(1) not in d:
            d[m.group(1)] = m.group(2)
    return d


def _grid(block, ch, row, data):
    g = block["grids"].setdefault(ch, [])
    if row != len(g):
        block.setdefault("errors", []).append(f"Raster {ch}: Zeile {row} statt {len(g)}")
        return
    g.append(decode_row(data))


def parse(text):
    """text: Dateiinhalt (str). Liefert dict:
       head   Kopfzeile(n), shots [ {t, S, D, s_txt, d_txt, grids{Y,R,G,B}} ], stills [ {t, T, U, t_txt, grids} ],
       lines  [(ms, text)] aller Zeilen, writes [W-Felder], errors"""
    res = dict(head=[], shots=[], stills=[], lines=[], writes=[], errors=[])
    cur_s = cur_t = None
    for ln, raw in enumerate(text.split("\n")):
        raw = raw.rstrip("\r")
        if not raw:
            continue
        m = re.match(r"(\d{8}) (.*)$", raw)
        if not m:
            res["errors"].append(f"Zeile {ln + 1}: kein Zeitstempel")
            continue
        ms, txt = int(m.group(1)), m.group(2)
        res["lines"].append((ms, txt))
        g = GRID_RE.match(txt)
        try:
            if g:
                blk = cur_s if g.group(1) == "K" else cur_t
                if blk is None:
                    res["errors"].append(f"Zeile {ln + 1}: Raster ohne Kopf")
                else:
                    _grid(blk, g.group(2), int(g.group(3)), g.group(4))
            elif txt.startswith("DIAG "):
                res["head"].append(txt)
            elif txt.startswith("S "):
                cur_s = dict(t=ms, S=fields(txt), D={}, s_txt=txt, d_txt="", grids={})
                res["shots"].append(cur_s)
            elif txt.startswith("D "):
                if cur_s is None or cur_s["d_txt"]:
                    cur_s = dict(t=ms, S={}, D={}, s_txt="", d_txt="", grids={})
                    res["shots"].append(cur_s)
                cur_s["D"], cur_s["d_txt"] = fields(txt), txt
            elif txt.startswith("T "):
                cur_t = dict(t=ms, T=fields(txt), U={}, t_txt=txt, u_txt="", grids={})
                res["stills"].append(cur_t)
            elif txt.startswith("U "):
                if cur_t is not None:
                    cur_t["U"], cur_t["u_txt"] = fields(txt), txt
            elif txt.startswith("W "):
                res["writes"].append(dict(t=ms, **fields(txt)))
        except ValueError as ex:
            res["errors"].append(f"Zeile {ln + 1}: {ex}")
    for kind, blocks in (("LV", res["shots"]), ("Standbild", res["stills"])):
        for b in blocks:
            res["errors"] += [f"{kind} t={b['t']}: {e}" for e in b.get("errors", [])]
            ws = {len(r) for g in b["grids"].values() for r in g}
            hs = {len(g) for g in b["grids"].values()}
            if len(ws) > 1 or len(hs) > 1:
                res["errors"].append(f"{kind} t={b['t']}: Raster ungleich gross {sorted(ws)} x {sorted(hs)}")
    return res


def write_pgm(path, grid):
    h, w = len(grid), len(grid[0])
    with open(path, "wb") as f:
        f.write(f"P5\n{w} {h}\n4095\n".encode())
        for row in grid:
            for v in row:
                f.write(bytes([v >> 8, v & 0xFF]))


def write_csv(path, grid):
    Path(path).write_text("\n".join(",".join(str(v) for v in row) for row in grid) + "\n")


def _stat(grid):
    flat = [v for r in grid for v in r]
    mx = max(flat)
    i = flat.index(mx)
    return f"{len(grid[0])}x{len(grid)} max {mx} @({i % len(grid[0])},{i // len(grid[0])}) mittel {sum(flat) // len(flat)}"


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("file")
    ap.add_argument("--pgm", metavar="DIR", help="Raster als PGM (16 bit, Maxval 4095) schreiben")
    ap.add_argument("--csv", metavar="DIR", help="Raster als CSV schreiben")
    a = ap.parse_args()
    p = Path(a.file)
    res = parse(p.read_bytes().decode("latin-1"))
    for h in res["head"]:
        print(h)
    kinds = {}
    for _, t in res["lines"]:
        k = t.split(" ", 1)[0]
        k = k[:2] if GRID_RE.match(t) else k
        kinds[k] = kinds.get(k, 0) + 1
    print("Zeilen:", " ".join(f"{k}:{v}" for k, v in sorted(kinds.items())))
    for d, ext, fn in ((a.pgm, "pgm", write_pgm), (a.csv, "csv", write_csv)):
        if d:
            Path(d).mkdir(parents=True, exist_ok=True)
    for i, s in enumerate(res["shots"]):
        print(f"Aufnahme {i + 1} t={s['t']} ms: {s['s_txt']}")
        if s["d_txt"]:
            print(f"    {s['d_txt']}")
        for ch, g in s["grids"].items():
            print(f"    K{ch} {_stat(g)}")
            for d, ext, fn in ((a.pgm, "pgm", write_pgm), (a.csv, "csv", write_csv)):
                if d:
                    fn(Path(d) / f"{p.stem}_lv{i + 1:03d}_N{s['S'].get('N', '0')}_K{ch}.{ext}", g)
    for i, s in enumerate(res["stills"]):
        print(f"Standbild {i + 1} t={s['t']} ms: {s['t_txt']}")
        if s["u_txt"]:
            print(f"    {s['u_txt']}")
        for ch, g in s["grids"].items():
            print(f"    J{ch} {_stat(g)}")
            for d, ext, fn in ((a.pgm, "pgm", write_pgm), (a.csv, "csv", write_csv)):
                if d:
                    fn(Path(d) / f"{p.stem}_st{i + 1:03d}_N{s['T'].get('N', '0')}_J{ch}.{ext}", g)
    for w in res["writes"]:
        print("Schreiben:", " ".join(f"{k}{v}" for k, v in w.items() if k != "t"), f"(t={w['t']})")
    for e in res["errors"]:
        print("FEHLER:", e, file=sys.stderr)
    return 1 if res["errors"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
