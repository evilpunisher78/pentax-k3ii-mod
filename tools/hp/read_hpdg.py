#!/usr/bin/env python3
"""
read_hpdg.py — Auswerter fuer HPDGnnnn.TXT (Stufe 1.76, Halbdruck-Diagnose; notes/stage_hpdiag.md) und Stufe 1.80
(Layout 2: zusaetzlich Poll-Aktion, notes/stage_hppoll.md). Liest beide Formate. Ab Stufe 2.50 (Layout 3, Merker aus dem
op-Hook) gibt es keine Datei mehr; dann liest --block einen Speicherabzug des Blocks (0x1700 B ab [lvs+0x83B0], binaer oder
als Hexdump mit Zeilen "oooo: xx xx ...").

  python3 tools/hp/read_hpdg.py HPDG0001.TXT [HPDG0002.TXT ...] [--ring N]
  python3 tools/hp/read_hpdg.py --block abzug.bin [--ring N]

Gibt je Datei eine Klartext-Zusammenfassung aus: Zaehler, Gate-Histogramm der S1-Downs, Takt der Periodik
FUN_0231857c, Poll-Flanken gegen Down/Up, "haette der pegelgesteuerte Fix geoeffnet", op-Sendeergebnis und die
letzten Ereignisse aller vier Ringe in zeitlicher Reihenfolge.
Das Layout hier ist der Python-Spiegel von tools/hp/hp_layout.h (der Builder vergleicht beide).
"""
import argparse, re, struct, sys

# ---- Layout (== tools/hp/hp_layout.h) ----
HP_OFF_PTR, HP_OFF_PCHK, HP_OFF_ASTAT, HP_OFF_FNUM, HP_OFF_FMS, HP_OFF_FCHK = 0x83B0, 0x83B4, 0x83B8, 0x83BC, 0x83C0, 0x83C4
HP_PTR_MAGIC, HP_FILE_MAGIC, HP_TRIES = 0x5A485044, 0x48504600, 8
HP_MAGIC, HP_SIZE, HP_LAYOUT, HP_STUCK_N = 0x31445048, 0x1700, 1, 3
HP_H_TALLOC, HP_H_STUCKN = 0x10, 0x14
HP_DN_TOTAL, HP_DN_MF, HP_DN_AF, HP_DN_SEQ, HP_DN_LAST, HP_DN_OTHER, HP_DN_NOSNAP, HP_DN_GATE = \
    0x40, 0x44, 0x48, 0x4C, 0x50, 0x54, 0x58, 0x60
HP_UP_TOTAL, HP_UP_MF, HP_UP_SEQ, HP_UP_LAST, HP_UP_OTHER, HP_UP_FATE = 0xA0, 0xA4, 0xA8, 0xAC, 0xB0, 0xC0
HP_TK_TOTAL, HP_TK_LAST, HP_TK_FIRST, HP_TK_DTN, HP_TK_DTSUM, HP_TK_DTMIN, HP_TK_DTMAX, HP_TK_OTMERR, HP_TK_DT, HP_TK_HAVE = \
    0x100, 0x104, 0x108, 0x10C, 0x110, 0x114, 0x118, 0x11C, 0x120, 0x184
HP_PL_STATE, HP_PL_RISE, HP_PL_FALL, HP_PL_RISEMF, HP_PL_SEQ, HP_PL_HELD, HP_PL_HOPEN, HP_PL_OPENNO = \
    0x150, 0x154, 0x158, 0x15C, 0x160, 0x164, 0x168, 0x16C
HP_PL_RUN, HP_PL_STUCK, HP_PL_STPOLLS, HP_PL_STMAX, HP_PL_STFIX, HP_PL_FIX, HP_PL_STOBS = \
    0x170, 0x174, 0x178, 0x17C, 0x180, 0x190, 0x1C0
HP_OP_TOTAL, HP_OP_SENT, HP_OP_NOTSENT, HP_OP_SEQ, HP_OP_NS_C80, HP_OP_NS_C8X, HP_OP_ALL, HP_OP_NS = \
    0x200, 0x204, 0x208, 0x20C, 0x210, 0x214, 0x220, 0x260
HP_EV = 32
HP_RING_DN, HP_N_DN, HP_RING_UP, HP_N_UP, HP_RING_PL, HP_N_PL, HP_RING_OP, HP_N_OP = \
    0x300, 32, 0x700, 32, 0xB00, 64, 0x1300, 32
HP_FL_THIS, HP_FL_CTRL, HP_FL_CAM, HP_FL_F3BA8, HP_FL_MOVIE = 1, 2, 4, 8, 0x80
# Stufe 1.80 (Layout 2): Poll-Aktion im bisher ungenutzten Bereich +0x2A0..0x2FF
HP_LAYOUT2 = 2
HP_PA_POLLS, HP_PA_GAP_MS, HP_PA_HOLD_MS, HP_PA_BRAKE_MS, HP_PA_MAXTRY = 2, 500, 80, 300, 2
HP_PA_OPEN, HP_PA_CLOSE, HP_PA_BRAKE, HP_PA_OLIM, HP_PA_CLIM, HP_PA_OFAIL, HP_PA_CFAIL, HP_PA_FLAG = \
    0x2A0, 0x2A4, 0x2A8, 0x2AC, 0x2B0, 0x2B4, 0x2B8, 0x2BC
HP_PA_OQN, HP_PA_OQT0, HP_PA_OQT1, HP_PA_CQN, HP_PA_CQT0, HP_PA_CQT1 = 0x2C0, 0x2C4, 0x2C8, 0x2CC, 0x2D0, 0x2D4
HP_PA_TRIES, HP_PA_CTRIES, HP_PA_LATCH, HP_PA_LASTT, HP_PA_HAVE, HP_PA_LASTOP = 0x2D8, 0x2DC, 0x2E0, 0x2E4, 0x2E8, 0x2EC
# Stufe 2.50 (Layout 3): Merker im op-Hook, letztes freies Stueck +0x2F0..0x2FF
HP_LAYOUT3, HP_FX_WIN_MS = 3, 300
HP_FX_S1T, HP_FX_S1OK, HP_FX_SET, HP_FX_SETWIN = 0x2F0, 0x2F4, 0x2F8, 0x2FC
# Felder des Blocks als (Offset, Anzahl Worte) — der Builder prueft, dass sich nichts ueberlappt
FIELDS = {"HDR": (0, 6), "DN_TOTAL": (HP_DN_TOTAL, 1), "DN_MF": (HP_DN_MF, 1), "DN_AF": (HP_DN_AF, 1), "DN_SEQ": (HP_DN_SEQ, 1),
          "DN_LAST": (HP_DN_LAST, 1), "DN_OTHER": (HP_DN_OTHER, 1), "DN_NOSNAP": (HP_DN_NOSNAP, 1), "DN_GATE": (HP_DN_GATE, 16),
          "UP_TOTAL": (HP_UP_TOTAL, 1), "UP_MF": (HP_UP_MF, 1), "UP_SEQ": (HP_UP_SEQ, 1), "UP_LAST": (HP_UP_LAST, 1),
          "UP_OTHER": (HP_UP_OTHER, 1), "UP_FATE": (HP_UP_FATE, 8),
          "TK_TOTAL": (HP_TK_TOTAL, 1), "TK_LAST": (HP_TK_LAST, 1), "TK_FIRST": (HP_TK_FIRST, 1), "TK_DTN": (HP_TK_DTN, 1),
          "TK_DTSUM": (HP_TK_DTSUM, 1), "TK_DTMIN": (HP_TK_DTMIN, 1), "TK_DTMAX": (HP_TK_DTMAX, 1), "TK_OTMERR": (HP_TK_OTMERR, 1),
          "TK_DT": (HP_TK_DT, 12), "TK_HAVE": (HP_TK_HAVE, 1),
          "PL_STATE": (HP_PL_STATE, 1), "PL_RISE": (HP_PL_RISE, 1), "PL_FALL": (HP_PL_FALL, 1), "PL_RISEMF": (HP_PL_RISEMF, 1),
          "PL_SEQ": (HP_PL_SEQ, 1), "PL_HELD": (HP_PL_HELD, 1), "PL_HOPEN": (HP_PL_HOPEN, 1), "PL_OPENNO": (HP_PL_OPENNO, 1),
          "PL_RUN": (HP_PL_RUN, 1), "PL_STUCK": (HP_PL_STUCK, 1), "PL_STPOLLS": (HP_PL_STPOLLS, 1), "PL_STMAX": (HP_PL_STMAX, 1),
          "PL_STFIX": (HP_PL_STFIX, 1), "PL_FIX": (HP_PL_FIX, 12), "PL_STOBS": (HP_PL_STOBS, 12),
          "OP_TOTAL": (HP_OP_TOTAL, 1), "OP_SENT": (HP_OP_SENT, 1), "OP_NOTSENT": (HP_OP_NOTSENT, 1), "OP_SEQ": (HP_OP_SEQ, 1),
          "OP_NS_C80": (HP_OP_NS_C80, 1), "OP_NS_C8X": (HP_OP_NS_C8X, 1), "OP_ALL": (HP_OP_ALL, 16), "OP_NS": (HP_OP_NS, 16),
          "PA_OPEN": (HP_PA_OPEN, 1), "PA_CLOSE": (HP_PA_CLOSE, 1), "PA_BRAKE": (HP_PA_BRAKE, 1), "PA_OLIM": (HP_PA_OLIM, 1),
          "PA_CLIM": (HP_PA_CLIM, 1), "PA_OFAIL": (HP_PA_OFAIL, 1), "PA_CFAIL": (HP_PA_CFAIL, 1), "PA_FLAG": (HP_PA_FLAG, 1),
          "PA_OQ": (HP_PA_OQN, 3), "PA_CQ": (HP_PA_CQN, 3), "PA_TRIES": (HP_PA_TRIES, 1), "PA_CTRIES": (HP_PA_CTRIES, 1),
          "PA_LATCH": (HP_PA_LATCH, 1), "PA_LASTT": (HP_PA_LASTT, 1), "PA_HAVE": (HP_PA_HAVE, 1), "PA_LASTOP": (HP_PA_LASTOP, 1),
          "FX_S1T": (HP_FX_S1T, 1), "FX_S1OK": (HP_FX_S1OK, 1), "FX_SET": (HP_FX_SET, 1), "FX_SETWIN": (HP_FX_SETWIN, 1),
          "RING_DN": (HP_RING_DN, HP_N_DN * 8), "RING_UP": (HP_RING_UP, HP_N_UP * 8), "RING_PL": (HP_RING_PL, HP_N_PL * 8),
          "RING_OP": (HP_RING_OP, HP_N_OP * 8)}
DT_LIMITS = (5, 10, 20, 35, 50, 70, 100, 150, 250, 500, 1000)

LL = 64
# Zeilen der Datei: (Name, Blockoffset, Anzahl Worte) — Reihenfolge wie HPF_ROWS in hp_file.c
ROWS = [("HDR", 0x000, 6), ("DN", HP_DN_TOTAL, 6), ("DN2", HP_DN_NOSNAP, 1),
        ("DNG1", HP_DN_GATE, 6), ("DNG2", HP_DN_GATE + 24, 6), ("DNG3", HP_DN_GATE + 48, 4),
        ("UP", HP_UP_TOTAL, 5), ("UPF1", HP_UP_FATE, 6), ("UPF2", HP_UP_FATE + 24, 2),
        ("TK", HP_TK_TOTAL, 6), ("TK2", HP_TK_DTMAX, 2), ("TKD1", HP_TK_DT, 6), ("TKD2", HP_TK_DT + 24, 6),
        ("PL", HP_PL_STATE, 6), ("PL2", HP_PL_HOPEN, 6), ("PL3", HP_PL_STFIX, 1),
        ("FIX1", HP_PL_FIX, 6), ("FIX2", HP_PL_FIX + 24, 6), ("STO1", HP_PL_STOBS, 6), ("STO2", HP_PL_STOBS + 24, 6),
        ("OP", HP_OP_TOTAL, 6), ("OPA1", HP_OP_ALL, 6), ("OPA2", HP_OP_ALL + 24, 6), ("OPA3", HP_OP_ALL + 48, 4),
        ("OPN1", HP_OP_NS, 6), ("OPN2", HP_OP_NS + 24, 6), ("OPN3", HP_OP_NS + 48, 4)]
# nur Layout 2 (Stufe 1.80), in der Datei direkt nach OPN3 — HPF_ROWS2 in hp_file.c
ROWS2 = [("PA1", HP_PA_OPEN, 6), ("PA2", HP_PA_CFAIL, 6), ("PA3", HP_PA_TRIES, 6)]
RINGS = [("D", HP_RING_DN, HP_N_DN, HP_DN_SEQ), ("U", HP_RING_UP, HP_N_UP, HP_UP_SEQ),
         ("P", HP_RING_PL, HP_N_PL, HP_PL_SEQ), ("O", HP_RING_OP, HP_N_OP, HP_OP_SEQ)]

GATE_TXT = ["kein Gate (Firmware oeffnet)", "A f3==0 (Screen inaktiv / LV-Start laeuft)", "B ctrl+0x14==2 (LV-Stopp)",
            "C ctrl+8==4 (LV pausiert)", "D busy (ctrl+8==6 / 0x14==7 / 0x19 / 0x14==0x18)",
            "E f0==4 (Lupe schon offen; HS1-MF: nichts)", "F FUN_026f3ba8", "G de328 (ctrl+0x13 in 1..4, AF laeuft)",
            "H f0==2/3 (Rahmen-Editor)", "I de918 (ctrl+0x14==0xd / ctrl+0x11, Abblendmessung)",
            "J f0==0 (Schliessfenster / nach Create)", "K f0==5 (Sondermodus)", "L f0 unbekannt", "? Zeiger ungueltig"]
FATE_TXT = ["schliesst (f0==4)", "A f3==0", "B ctrl+0x14==2", "C ctrl+8==4", "D busy", "f0 != 4 (nichts zu schliessen)",
            "Zeiger ungueltig"]
OBS_TXT = ["Fix haette geoeffnet", "f0 weder 1 noch 4", "f3==0", "nicht MF", "S2 gedrueckt", "ctrl+8 != 2", "busy", "de328",
           "de918", "FUN_026f3ba8", "Zeiger ungueltig", "f0==4 (Lupe schon offen)"]
KIND_TXT = {"D": "Down ", "U": "Up   ", "P": "Poll+", "p": "Poll-", "S": "HAENGT", "O": "op   ",
            "A": "P-AUF", "Z": "P-ZU ", "B": "BREMSE", "L": "GRENZE"}


class Hpdg:
    """Geparste Datei. words[off] = u32 (nur Offsets, die in der Datei stehen); rings[tag] = Liste dict."""
    def __init__(self, data):
        self.err = []
        txt = data.decode("ascii", "replace")
        lines = [x.rstrip() for x in txt.split("\r\n")]
        if len(data) % LL:
            self.err.append(f"Dateilaenge {len(data)} ist kein Vielfaches von {LL} (abgeschnitten?)")
        m = re.match(r"HPDG (\S{4}) N:(\d{4}) T:(\d{10}) L:([0-9A-Z]) B:(\S+)\s+E:([0-9A-F]{2})", lines[0] if lines else "")
        if not m:
            raise ValueError("keine HPDG-Kopfzeile")
        self.ver, self.num, self.t, self.layout, self.blk, self.perr = (m.group(1), int(m.group(2)), int(m.group(3)),
                                                                        int(m.group(4), 36), m.group(5), int(m.group(6), 16))
        self.lvs, self.words, self.rings = {}, {}, {t: [] for t, *_ in RINGS}
        self.end = False
        rows = {n: (o, k) for n, o, k in list(ROWS) + list(ROWS2)}
        for ln in lines[1:]:
            if not ln:
                continue
            if ln == "END":
                self.end = True
                break
            name = ln[:5].strip()
            if name in ("LVS1", "LVS2", "LVS3"):
                self.lvs[name] = [int(x, 16) for x in ln[5:].split()]
            elif name in rows:
                off, k = rows[name]
                v = [int(x, 16) for x in ln[5:].split()]
                if len(v) != k:
                    self.err.append(f"Zeile {name}: {len(v)} statt {k} Werte")
                for j, x in enumerate(v):
                    self.words[off + 4 * j] = x
            elif re.match(r"[DUPO]\d\d ", ln):
                t = int(ln[4:12], 16)
                raw = bytes.fromhex(ln[13:53])
                aux = int(ln[54:62], 16)
                c14, = struct.unpack_from("<I", raw, 12)
                self.rings[ln[0]].append(dict(
                    ring=ln[0], idx=int(ln[1:3]), t=t, kind=chr(raw[0]), gate=chr(raw[1]), f0=raw[2], f3=raw[3], b10f=raw[4],
                    b110=raw[5], b113=raw[6], b168=raw[7], c8=raw[8], c13=raw[9], c11=raw[10], c19=raw[11], c14=c14,
                    mf=raw[16], s1=raw[17], s2=raw[18], fl=raw[19], aux=aux))
            else:
                self.err.append(f"unbekannte Zeile: {ln[:20]!r}")
        if not self.end:
            self.err.append("END fehlt (Datei unvollstaendig)")
        if self.layout not in (1, HP_LAYOUT2):
            self.err.append(f"Layout {self.layout}, Auswerter kennt 1 und {HP_LAYOUT2}")
        if self.blk == "OK" and self.end:
            have2 = [n for n, o, _k in ROWS2 if o in self.words]
            if self.layout == HP_LAYOUT2 and len(have2) != len(ROWS2):
                self.err.append("Layout 2, aber Zeilen PA1..PA3 fehlen")
            if self.layout < HP_LAYOUT2 and have2:
                self.err.append(f"Layout 1 mit Zeilen {have2}")

    @classmethod
    def from_block(cls, blk, t_now=None):
        """Speicherabzug des Blocks (Layout 1..3) statt Datei: alle Felder und Ringe direkt aus den Bytes. t_now = Uhr beim
        Abzug (ms); ohne Angabe die letzte Periodik-Zeit."""
        h = cls.__new__(cls)
        h.err, h.lvs, h.words, h.rings, h.end = [], {}, {}, {t: [] for t, *_ in RINGS}, True
        if len(blk) < HP_SIZE:
            raise ValueError(f"Block {len(blk)} B, erwartet {HP_SIZE}")
        u = lambda o: struct.unpack_from("<I", blk, o)[0]
        h.layout, h.ver, h.num, h.perr = u(12), "blk", 0, 0
        h.blk = "OK" if u(0) == HP_MAGIC and u(8) == HP_SIZE else "BAD"
        if h.blk != "OK":
            h.err.append(f"Magic/Groesse falsch ({u(0):#x}, {u(8):#x})")
        if h.layout not in (1, HP_LAYOUT2, HP_LAYOUT3):
            h.err.append(f"Layout {h.layout}, Auswerter kennt 1..{HP_LAYOUT3}")
        for _nm, (off, k) in FIELDS.items():
            if not off >= HP_RING_DN:
                for j in range(k):
                    h.words[off + 4 * j] = u(off + 4 * j)
        h.t = u(HP_TK_LAST) if t_now is None else t_now
        for tag, ring, n, seqoff in RINGS:
            seq = u(seqoff)
            for s in range(max(0, seq - n), seq):
                e = ring + (s % n) * HP_EV
                raw = blk[e + 4:e + 24]
                c14, = struct.unpack_from("<I", raw, 12)
                h.rings[tag].append(dict(
                    ring=tag, idx=s % n, t=u(e), kind=chr(raw[0]), gate=chr(raw[1]), f0=raw[2], f3=raw[3], b10f=raw[4],
                    b110=raw[5], b113=raw[6], b168=raw[7], c8=raw[8], c13=raw[9], c11=raw[10], c19=raw[11], c14=c14,
                    mf=raw[16], s1=raw[17], s2=raw[18], fl=raw[19], aux=u(e + 28)))
        return h

    @staticmethod
    def parse_dump(data):
        """Binaer (>= 0x1700 B) oder Hexdump-Text mit Zeilen 'oooo: xx xx ...' -> Bytes."""
        if len(data) >= HP_SIZE and not re.match(rb"\s*[0-9a-fA-F]+: [0-9a-fA-F]{2} ", data[:40]):
            return data[:HP_SIZE]
        out = bytearray()
        for ln in data.decode("ascii", "replace").splitlines():
            m = re.match(r"\s*([0-9a-fA-F]+): ((?:[0-9a-fA-F]{2} ?){1,16})", ln)
            if m:
                off = int(m.group(1), 16)
                if off != len(out):
                    raise ValueError(f"Hexdump: Offset {off:#x}, erwartet {len(out):#x}")
                out += bytes.fromhex(m.group(2).replace(" ", ""))
        return bytes(out)

    def w(self, off, n=1):
        v = [self.words.get(off + 4 * i, 0) for i in range(n)]
        return v[0] if n == 1 else v

    def merged(self):
        """Alle Ringeintraege zeitlich sortiert (Zeit modulo 2^32 relativ zur Dateizeit; stabil je Ring)."""
        ev = [e for t, *_ in RINGS for e in self.rings[t]]
        age = lambda e: (self.t - e["t"]) & 0xFFFFFFFF
        order = {"D": 0, "P": 1, "O": 2, "U": 3}
        return sorted(ev, key=lambda e: (-age(e), order[e["ring"]], e["idx"]))


def busy(e):
    return e["c8"] == 6 or e["c14"] == 7 or e["c19"] != 0 or e["c14"] == 0x18


def ev_text(e, t_ref):
    age = (t_ref - e["t"]) & 0xFFFFFFFF
    st = f"f0={e['f0']} f3={e['f3']} 10f={e['b10f']:02X} 110={e['b110']:02X} 113={e['b113']} 168={e['b168']} | " \
         f"c8={e['c8']} c13={e['c13']} c14={e['c14']:X} c11={e['c11']} c19={e['c19']}"
    b = lambda v: "?" if v == 0xFF else str(v)
    mf = "?" if e["mf"] == 0xFF else ("MF" if e["mf"] == 0 else "AF")
    s = f"  -{age / 1000:9.3f} s  {KIND_TXT.get(e['kind'], e['kind']):6} "
    k = e["kind"]
    if k == "D":
        g = e["gate"]
        s += f"Gate {g if g != '-' else 'keins'}  "
    elif k == "U":
        i = ord(e["gate"]) - 0x30
        s += f"{FATE_TXT[i] if 0 <= i < len(FATE_TXT) else e['gate']}  "
    elif k in "PpS":
        i = ord(e["gate"]) - 0x61
        s += f"[{OBS_TXT[i] if 0 <= i < len(OBS_TXT) else e['gate']}]  "
    elif k in "AZ":
        s += f"Poll {'OEFFNET (op4)' if k == 'A' else 'SCHLIESST (op3)'}, Versuch {e['gate']}  "
    elif k in "BL":
        what = {"o": "Oeffnen", "c": "Schliessen"}.get(e["gate"], e["gate"])
        s += f"{what} faellig, aber {'gebremst (< %d ms seit der letzten Poll-Aktion)' % HP_PA_BRAKE_MS if k == 'B' else 'Versuchsgrenze %d erreicht' % HP_PA_MAXTRY}  "
    elif k == "O":
        op, c8pre, sent = e["aux"] & 0xFF, (e["aux"] >> 8) & 0xFF, (e["aux"] >> 16) & 1
        s += f"op {op} {'gesendet' if sent else 'NICHT GESENDET'} (ctrl+8 vorher {c8pre})  "
        if e["s1"] != 0xFF:                     # 2.50: Spalte S1 = Merker-Art aus hp_op_pre, Zustand = vor dem Senden
            s += f"Merker {({0: 'nicht gesetzt', 1: 'GESETZT (S1)', 2: 'GESETZT (Fenster)'}).get(e['s1'], e['s1'])}  "
    s += f"{mf} S1={b(e['s1'])} S2={b(e['s2'])} | {st}"
    if e["fl"] & HP_FL_MOVIE:
        s += " | Movie"
    if (e["fl"] & 7) != 7:
        s += f" | Zeiger-Flags {e['fl'] & 7}"
    return s


def summary(h, n_ring=40):
    out = []
    p = out.append
    p(f"HPDG Nr. {h.num:04d}, Firmware {h.ver}, Zeit {h.t} ms seit Einschalten, Block {h.blk}, letzte Probe-Fehlernummer "
      f"0x{h.perr:02X}")
    for e in h.err:
        p(f"  WARNUNG: {e}")
    if h.ver == "blk":
        return summary_blk(h, n_ring, out)
    l1, l2, l3 = h.lvs.get("LVS1", [0] * 6), h.lvs.get("LVS2", [0] * 4), h.lvs.get("LVS3", [0] * 5)
    p(f"  lvs: Blockzeiger {l1[0]:#010x} (Pruefwort {'ok' if l1[1] == l1[0] ^ HP_PTR_MAGIC else 'FALSCH'}), malloc-Versuche "
      f"{l1[2] & 0xFF}{' ABGELEHNT' if l1[2] >> 8 else ''}")
    for nm, (chk, cnt), mg in (("R10 (H-READY, CAVE10)", l2[0:2], 0xA1100000), ("R10B (nach 'LV laeuft wieder', CAVE10B)", l2[2:4], 0xA2200000)):
        if chk == cnt ^ mg:
            p(f"  Stufe 14 {nm}: Durchlaeufe mod 10 = {cnt & 0xFF}, Oeffnungen mod 10 = {(cnt >> 8) & 0xFF}")
        else:
            p(f"  Stufe 14 {nm}: nie gelaufen / ungueltig")
    chk, w1, w2, w3, w4 = l3
    if chk == w1 ^ w2 ^ w3 ^ w4 ^ 0xD1A60000:
        g = w1 & 0xFF
        p(f"  Stufe 14 DIAG (CAVED, nur MF): S1-Downs {(w1 >> 16) & 0xFFFF}, ohne Gate {w3 >> 24}, verworfen {(w1 >> 8) & 0xFF} "
          f"(max 99), bei offener Lupe (E) {w4}, letztes Gate {chr(g) if g else '-'}")
        if g:
            p(f"      Zustand beim letzten Verwurf: f0={w2 & 0xFF} f3={(w2 >> 8) & 0xFF} ctrl+8={(w2 >> 16) & 0xFF} "
              f"ctrl+0x13={w2 >> 24} ctrl+0x14={w3 & 0xFF} ctrl+0x11={(w3 >> 8) & 0xFF} ctrl+0x19={(w3 >> 16) & 0xFF}")
    else:
        p("  Stufe 14 DIAG (CAVED): kein S1-Down in MF seit dem Einschalten / ungueltig")
    if h.blk != "OK":
        p("  KEIN DIAGNOSEBLOCK: die Hooks liefen seit dem Einschalten nicht (kein LV?) oder malloc scheiterte (siehe oben).")
        return out
    return summary_body(h, n_ring, out)


def summary_blk(h, n_ring, out):
    out[0] = f"Speicherabzug des Blocks, Layout {h.layout}, Uhr {h.t} ms (letzte Periodik), Block {h.blk}"
    if h.blk != "OK":
        return out
    return summary_body(h, n_ring, out)


def summary_body(h, n_ring, out):
    p = out.append
    w = h.w
    dn, dmf, daf, dother = w(HP_DN_TOTAL), w(HP_DN_MF), w(HP_DN_AF), w(HP_DN_OTHER)
    up, upmf = w(HP_UP_TOTAL), w(HP_UP_MF)
    p("")
    p(f"S1-Down am LV-Screen: {dn} (MF {dmf}, AF {daf}); Down anderer Tasten {dother}; Zeiger nicht lesbar {w(HP_DN_NOSNAP)}")
    g = w(HP_DN_GATE, 16)
    for i, t in enumerate(GATE_TXT):
        if g[i]:
            p(f"    {g[i]:6d}  {t}")
    lost = sum(g[1:]) - g[5]
    if dmf:
        p(f"    -> in MF: {g[0]} ohne Gate, {g[5]} bei offener Lupe, {lost} verworfen ({100 * lost // dmf} %)")
    p(f"S1-Up am LV-Screen: {up} (MF {upmf}); Up anderer Tasten {w(HP_UP_OTHER)}")
    f = w(HP_UP_FATE, 8)
    for i, t in enumerate(FATE_TXT):
        if f[i]:
            p(f"    {f[i]:6d}  {t}")
    p("")
    tk, dtn, dts = w(HP_TK_TOTAL), w(HP_TK_DTN), w(HP_TK_DTSUM)
    p(f"Periodik FUN_0231857c: {tk} Aufrufe, Uhr-Fehler {w(HP_TK_OTMERR)}")
    if dtn:
        p(f"    Abstand: Mittel {dts / dtn:.1f} ms ({1000 * dtn / dts if dts else 0:.1f} /s), min {w(HP_TK_DTMIN)} ms, "
          f"max {w(HP_TK_DTMAX)} ms, erster Aufruf {w(HP_TK_FIRST)} ms, letzter {w(HP_TK_LAST)} ms")
        d = w(HP_TK_DT, 12)
        lab = [f"<{x}" for x in DT_LIMITS] + [">=1000"]
        p("    Histogramm ms: " + "  ".join(f"{lab[i]}:{d[i]}" for i in range(12) if d[i]))
    else:
        p("    KEIN Abstand gemessen: die Funktion lief hoechstens einmal -> keine Periodik des LV-Screens?")
    rise, fall, rmf = w(HP_PL_RISE), w(HP_PL_FALL), w(HP_PL_RISEMF)
    p(f"isOn(S1) per Poll: {rise} Flanken 'gedrueckt' (MF {rmf}), {fall} Flanken 'los'; Polls mit S1 gedrueckt {w(HP_PL_HELD)}")
    p(f"    Vergleich: Down am Handler {dn} / Poll-Flanken {rise}; Up am Handler {up} / Poll-Flanken {fall}")
    if rise > dn:
        p(f"    -> mindestens {rise - dn} Druck(e) haben den Down-Handler des LV-Screens NIE erreicht")
    elif dn > rise:
        p(f"    -> {dn - rise} Down(s) ohne Poll-Flanke (kuerzer als ein Poll-Abstand oder ausserhalb des LV-Screens begonnen)")
    fx = w(HP_PL_FIX, 12)
    p("    Bei der Poll-Flanke 'gedrueckt' (geplanter pegelgesteuerter Fix):")
    for i, t in enumerate(OBS_TXT):
        if fx[i]:
            p(f"      {fx[i]:6d}  {t}")
    p(f"    Polls: S1 gedrueckt und Lupe offen {w(HP_PL_HOPEN)}; S1 los und Lupe offen {w(HP_PL_OPENNO)}")
    n = w(HP_H_STUCKN) or HP_STUCK_N
    p(f"    'S1 gehalten, MF, f0==1, Lupe zu' ueber >= {n} Polls: {w(HP_PL_STUCK)} Ereignisse ({w(HP_PL_STPOLLS)} Polls, "
      f"laengste Folge {w(HP_PL_STMAX)}); davon haette der Fix {w(HP_PL_STFIX)} geoeffnet")
    so = w(HP_PL_STOBS, 12)
    for i, t in enumerate(OBS_TXT):
        if so[i] and i:
            p(f"      {so[i]:6d}  Hindernis: {t}")
    if h.layout >= HP_LAYOUT2:
        p("")
        p(f"Poll-Aktion (1.80, pegelgesteuert in der Periodik): GEOEFFNET {w(HP_PA_OPEN)}, GESCHLOSSEN {w(HP_PA_CLOSE)}, gebremst "
          f"{w(HP_PA_BRAKE)}, Versuchsgrenze Oeffnen {w(HP_PA_OLIM)} / Schliessen {w(HP_PA_CLIM)}")
        p(f"    ohne Wirkung: nach op4 f0 != 4: {w(HP_PA_OFAIL)}, nach op3 f0 == 4: {w(HP_PA_CFAIL)}")
        lop = {0: "keine", 3: "zu (op3)", 4: "auf (op4)"}.get(w(HP_PA_LASTOP), str(w(HP_PA_LASTOP)))
        p(f"    Zustand beim Schreiben: Merker 'S1-Lupe' {w(HP_PA_FLAG)}, Folge Oeffnen {w(HP_PA_OQN)} / Schliessen {w(HP_PA_CQN)} Polls, "
          f"Versuche Oeffnen {w(HP_PA_TRIES)} / Schliessen {w(HP_PA_CTRIES)}, letzte Aktion {lop}" +
          (f" vor {(h.t - w(HP_PA_LASTT)) & 0xFFFFFFFF} ms" if w(HP_PA_HAVE) == 1 else ""))
        p(f"    Regel: {HP_PA_POLLS} Polls in Folge (Abstand < {HP_PA_GAP_MS} ms) und >= {HP_PA_HOLD_MS} ms, Bremse "
          f"{HP_PA_BRAKE_MS} ms, hoechstens {HP_PA_MAXTRY} Versuche je S1-Druck")
        if rise:
            p(f"    Lesart: Poll-Flanken {rise}, Down am Handler {dn} -> der Poll sollte etwa {max(rise - dn, 0)} mal geoeffnet haben "
              f"(hat {w(HP_PA_OPEN)})")
    if h.layout >= HP_LAYOUT3:
        p(f"Merker aus dem op-Hook (2.50, op4 in MF bei S1): gesetzt {w(HP_FX_SET)}, davon nur ueber das {HP_FX_WIN_MS}-ms-Fenster "
          f"{w(HP_FX_SETWIN)}; S1 zuletzt gehalten bei {w(HP_FX_S1T)} ms (gueltig {w(HP_FX_S1OK)})")
    p("")
    ot, osent, ons = w(HP_OP_TOTAL), w(HP_OP_SENT), w(HP_OP_NOTSENT)
    p(f"Lupen-Befehle FUN_02316a4c -> FUN_026df03c: {ot}, gesendet {osent}, NICHT gesendet {ons} "
      f"(davon ctrl+8==0: {w(HP_OP_NS_C80)}, ctrl+8!=0: {w(HP_OP_NS_C8X)})")
    oa, on = w(HP_OP_ALL, 16), w(HP_OP_NS, 16)
    for i in range(16):
        if oa[i]:
            p(f"    op {i:2d}{' (auf)' if i == 4 else ' (zu)' if i == 3 else ''}: {oa[i]} Aufrufe, {on[i]} nicht gesendet")
    ev = h.merged()
    p("")
    p(f"Letzte Ereignisse (zeitlich, {min(n_ring, len(ev))} von {len(ev)}; Zeit relativ zum Schreiben der Datei):")
    for e in ev[-n_ring:]:
        p(ev_text(e, h.t))
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("files", nargs="*")
    ap.add_argument("--block", action="append", default=[], help="Speicherabzug des Blocks (binaer oder Hexdump)")
    ap.add_argument("--ring", type=int, default=40, help="Anzahl der gezeigten Ereignisse (Default 40)")
    a = ap.parse_args()
    rc = 0
    for f in a.block:
        print(f"=== {f} (Block)")
        try:
            h = Hpdg.from_block(Hpdg.parse_dump(open(f, "rb").read()))
        except (OSError, ValueError) as e:
            print(f"  FEHLER: {e}")
            rc = 1
            continue
        print("\n".join(summary(h, a.ring)))
        rc |= bool(h.err)
    for f in a.files:
        print(f"=== {f}")
        try:
            h = Hpdg(open(f, "rb").read())
        except (OSError, ValueError) as e:
            print(f"  FEHLER: {e}")
            rc = 1
            continue
        print("\n".join(summary(h, a.ring)))
        rc |= bool(h.err)
    return rc


if __name__ == "__main__":
    raise SystemExit(main())
