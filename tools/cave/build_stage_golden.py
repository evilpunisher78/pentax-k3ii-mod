#!/usr/bin/env python3
"""
build_stage_golden.py - Stufe 2.90 "golden2" (= 2.89 "golden" mit GOLD2: veraltete GPS-Daten -> aus); Stufe 2.89 (notes/stage_golden.md, Plan notes/plan_golden.md): 2.88 + Kasten
"Goldene/Blaue Stunde" (2c-schmal) in der LV-Symbolzeile auf OSD-Ebene 1, Schalter C5 Seite 5 "GOLDEN HOUR" (Vorgabe AUS).
Kein Rollback-Image (Rueckweg Original 1.12).

  GOLD     0x02B5A000  neu: mod_golden.c + golden_core.c (Sonnenrechnung, GPS-Schnappschuss, Kasten zeichnen)
  LYESG    0x02B56000  statt LYESP: mod_eyesw.c -DEYS_FD_DIRECT -DEYS_GOLDEN (Ebene auch fuer den Kasten, Kasten in
                       beide Puffer, Kopie im Rahmentausch)
  C5CD     0x02AF0800  statt C5CC: c5_menu3.c ... -DC5_GOLD (Seite 5 Zeile 6 "GOLDEN HOUR", Setting 0x151 Bit 7 = AN)
  C5DATA, HC5E1..4     statt C5DAT9, HC5G1..4 (Einspruenge aus C5CD)
  MLVU     0x02B32000  statt MLVT, nur falls lvf_stub wandert
  VN289A/B, V289A/B    Version 2.89

  2.90: GOLD2 statt GOLD (gleiche Adresse): Paketzaehler svc+0x2C steht > 10 s -> Kasten aus (Review 2.89 N3).
        Die 2.89-Eintraege (GOLD, LYESG, C5CD, ...) sind in apply_patch eingefroren; dieser Builder erzeugt GOLD2 + Version 2.90
        und prueft LYESG/C5CD/C5DATA/HC5E1..4/MLVU weiter gegen den Neubau.

  PYTHONPATH=build/pytools:build/pylib python3 tools/cave/build_stage_golden.py [--entries|--check]
"""
import argparse, struct, subprocess, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT / "tools/cave"))
sys.path.insert(0, str(ROOT / "tools"))
import build_stage_public287 as P7              # noqa: E402
import build_stage_public276 as P6              # noqa: E402
import build_stage_c5 as C5                     # noqa: E402
import build_stage_c5c as Cc                    # noqa: E402
import build_stage_lens as LN                   # noqa: E402
import build_stage_c5p2 as CP                   # noqa: E402

ROM = 0x02000000
GOLD_ADDR, GOLD_SLOT = 0x02B5A000, 0x3000
GLD_BASE, GLD_SIZE = 0x40408300, 0x80
LF_ADDR, LF_SLOT = P7.LF_ADDR, P7.LF_SLOT
S288_PATH = ROOT / "build/fwdc230b_dec_s288.bin"
FLAGS_C5 = P7.FLAGS_C5 + ["-DC5_GOLD=1"]
VERSION = (290, "2.89 mit GOLD2: Kasten aus, wenn seit 10 s keine GPS-Daten mehr kommen (Fix eingefroren)")
DESC = {
    "GOLD2": ("C-Blob 2.90 (zig, tools/mod/mod_golden.c + golden_core.c): wie GOLD (2.89), dazu Paketzaehler svc+0x2C: steht er "
              "laenger als 10 s, gilt der Fix als veraltet -> Kasten aus (Grund 8); Zustand 0x40408300 'GLD1' +0x34 otm der "
              "letzten Zaehleraenderung"),
    "GOLD": ("C-Blob 2.89 (zig, tools/mod/mod_golden.c + golden_core.c): Goldene/Blaue Stunde - GPS-Schnappschuss wie die "
             "Firmware (FUN_026e9ad8/026ea244/026ea43c/026ea428, Fix = Item 0x61 in {2,3}, GPS an = FUN_026f2248), Sonnenrechnung "
             "Ganzzahl, Kasten 122x44 bei (338,3); +0 gold_key(thiz, now), +4 gold_render(buf); Zustand 0x40408300 'GLD1'"),
    "LYESG": ("C-Blob 2.89 (zig, tools/mod/mod_eyesw.c -DEYS_FD_DIRECT -DEYS_GOLDEN): wie LYESP (2.87) + Kasten GOLD auf "
              "Ebene 1: Ebene an bei Augenerkennung AN oder gold_key != 0, Kasten in beide Puffer, Kopie vorne -> hinten im "
              "Rahmentausch; Sprungtabelle wie LYESP"),
    "C5CD": ("C-Blob 2.89 (zig, tools/c5/c5_menu3.c wie C5CC + -DC5_GOLD): Seite 1 Zeile 6 'GOLDEN HOUR: ON/OFF' "
             "(Setting 0x151 Bit 7, gesetzt = AN), Fokuskette Objektivzeile -> GOLDEN HOUR -> Tab; Einspruenge verschoben "
             "-> C5DATA/HC5E1..4"),
    "C5DATA": "Daten Menueseite C5 (2.89): vtable-Kopie mit c5_build/c5_focus/c5_event aus C5CD",
    "MLVU": "C-Blob 2.89 (zig, tools/mod/mod_lvmeter.c -DMOD_SW -DMOD_EN): wie MLVT, 'b fw_lvf_stub' auf lvf_stub in C5CD",
}


def build_blobs():
    out = {}
    out["GOLD"] = P6.cc("mod_golden.c", "mod_golden.ld", "gold_entry", GOLD_ADDR)
    out["LYESG"] = P6.cc("mod_eyesw.c", "mod_eyesw.ld", "lyf_entry", LF_ADDR, ("-DEYS_FD_DIRECT=1", "-DEYS_GOLDEN=1"))
    out["LYESP"] = P6.cc("mod_eyesw.c", "mod_eyesw.ld", "lyf_entry", LF_ADDR, ("-DEYS_FD_DIRECT=1",))
    with CP._Flags(FLAGS_C5):
        out["C5CD"] = LN.build(lens=True)
    out["C5CC"] = P7.build_c5()
    if out["C5CD"][1]["lvf_stub"] != out["C5CC"][1]["lvf_stub"]:
        out["MLVU"] = P7.build_mlv(out["C5CD"][1]["lvf_stub"])
    assert len(out["GOLD"][0]) <= GOLD_SLOT, len(out["GOLD"][0])
    assert len(out["LYESG"][0]) <= LF_SLOT, len(out["LYESG"][0])
    assert Cc.C5C_ADDR + len(out["C5CD"][0]) <= P7.C5_END, len(out["C5CD"][0])
    return out


def repl(blobs):
    r = {"LYESP": "LYESG", "C5CC": "C5CD", "C5DAT9": "C5DATA", **{f"HC5G{n}": f"HC5E{n}" for n in "1234"}}
    if "MLVU" in blobs:
        r["MLVT"] = "MLVU"
    return r


def versions():
    n, d = VERSION
    mj, mn = divmod(n, 100)
    asc = f"{mj}.{mn:02d}".encode()
    return {f"VN{n}A": (0x0200011C, b"\x0c\x01", bytes([mn, mj]), f"Binaeres Versionsfeld KopieA: {asc.decode()} ({d})"),
            f"VN{n}B": (0x0202001C, b"\x0c\x01", bytes([mn, mj]), f"Binaeres Versionsfeld KopieB: {asc.decode()}"),
            f"V{n}A": (0x02000164, b"1.12", asc, f"ASCII KopieA: Menue 'Ver:{asc.decode()}'"),
            f"V{n}B": (0x02020064, b"1.12", asc, f"ASCII KopieB: {asc.decode()}")}


def entries(blobs):
    """2.90: nur GOLD2 + Version (die 2.89-Teile stehen eingefroren in apply_patch, Vergleich in entries289)"""
    e = {"GOLD2": (GOLD_ADDR, b"\xff" * len(blobs["GOLD"][0]), blobs["GOLD"][0], DESC["GOLD2"])}
    e.update(versions())
    return e


def entries289(blobs):
    from apply_patch import PATCHES
    e = {"LYESG": (LF_ADDR, b"\xff" * len(blobs["LYESG"][0]), blobs["LYESG"][0], DESC["LYESG"]),
         "C5CD": (Cc.C5C_ADDR, b"\xff" * len(blobs["C5CD"][0]), blobs["C5CD"][0], DESC["C5CD"])}
    sym = blobs["C5CD"][1]
    e["C5DATA"] = (PATCHES["C5DAT5"][0], PATCHES["C5DAT5"][1], Cc.B.data_blob(sym), DESC["C5DATA"])
    for (name, gid, hook), n in zip(Cc.CPAGES, "1234"):
        e[f"HC5E{n}"] = (hook, PATCHES[f"HC5K{n}"][1], C5.bl_insn(hook, sym["c5_tab5"]),
                         f"Aufbau {name} (Gruppe {gid:#x}): wie HC5G{n}, Ziel c5_tab5 aus C5CD")
    if "MLVU" in blobs:
        e["MLVU"] = (P7.MLV_ADDR, b"\xff" * len(blobs["MLVU"][0]), blobs["MLVU"][0], DESC["MLVU"])
    return e


def patch_list(blobs):
    import build_all
    base = build_all.STAGES["289"][2].replace(build_all.ver(289), build_all.ver(290)).split(",")
    return ["GOLD2" if k == "GOLD" else k for k in base]


# ===========================================================================
# Selbsttests
# ===========================================================================
def selftest_same(blobs):
    """ohne die neuen Flags bytegleich zur 2.87: LYESP und C5CC aus apply_patch"""
    from apply_patch import PATCHES
    for k in ("LYESP", "C5CC"):
        assert PATCHES[k][2] == blobs[k][0], f"{k}: Neubau ohne -DEYS_GOLDEN/-DC5_GOLD weicht von 2.87 ab"
    return "Neubau LYESP/C5CC ohne neue Flags == 2.87 (apply_patch)"


def selftest_audit(blobs):
    out = []
    gsyms = set(P7.ld_syms("mod_golden.ld").values())
    gc, gs = blobs["GOLD"]
    # Kopf: +0 b gold_key, +4 b gold_render, +8 "GLD1", +0xC 1 (Daten) -> Audit ab +0x10
    assert P7.btarget(struct.unpack_from("<I", gc, 0)[0], GOLD_ADDR) == gs["gold_key"]
    assert P7.btarget(struct.unpack_from("<I", gc, 4)[0], GOLD_ADDR + 4) == gs["gold_render"]
    n, ext = P7._audit("GOLD", gc[0x10:], gs, GOLD_ADDR + 0x10, "__gold_code_end", gsyms)
    out.append(f"GOLD {n} Befehle, extern {sorted(hex(x) for x in ext)}")
    lsyms = set(P7.ld_syms("mod_eyesw.ld").values())
    n, ext = P7._audit("LYESG", blobs["LYESG"][0], blobs["LYESG"][1], LF_ADDR, "__lyf_code_end", lsyms)
    assert {GOLD_ADDR, GOLD_ADDR + 4} <= ext and P7.FD3_PRE in ext, sorted(hex(x) for x in ext)
    out.append(f"LYESG {n} Befehle, ruft GOLD+0/+4")
    # RAM-Konstanten: GOLD nur GLD_BASE..+GLD_SIZE (+ MOD2-Anker); LYESG nur EYS1 (+ MOD2-Anker)
    for k, lo, hi in (("GOLD", GLD_BASE, GLD_BASE + GLD_SIZE), ("LYESG", P7.LF_BASE, P7.LF_BASE + P7.LF_SIZE)):
        ws = {w for w in P6.blob_consts(blobs[k][0]) if 0x40400000 <= w < 0x40410000}
        stray = [hex(w) for w in ws if w != P7.MOD2_ANCHOR and not lo <= w < hi]
        assert not stray, (k, stray)
        out.append(f"{k} RAM {sorted(hex(w) for w in ws)}")
    # GLD disjunkt zu allen bekannten Saetzen, in der NOINIT-Luecke
    used = [("EYS1", P7.LF_BASE, P7.LF_BASE + P7.LF_SIZE), ("RVZ", P7.RVZ_REC, P7.RVZ_REC_END),
            ("RVZP", P7.RVZP_REC, P7.RVZP_END), ("RVZC", P7.RVZC_HDR, P7.RVZC_END),
            ("SLAPP", P6.SLAP_REC, P6.SLAP_REC + P6.SLAP_REC_SIZE), ("FDSO", P6.ANC, P6.ANC + P6.ANC_SIZE),
            ("MOD2", P7.MOD2_ANCHOR, P7.MOD2_ANCHOR + 28), ("Merker", P6.MARK, P6.MARK + 1)]
    for n0, a0, e0 in used:
        assert GLD_BASE + GLD_SIZE <= a0 or e0 <= GLD_BASE, f"RAM GLD/{n0}"
    assert P6.GAP_LO <= GLD_BASE and GLD_BASE + GLD_SIZE <= P6.GAP_HI
    # RAM-Konstanten aller Patches der 2.88 (alle Blobs) treffen GLD nicht
    from apply_patch import PATCHES
    import build_all
    hits = []
    for k in build_all.STAGES["288"][2].split(","):
        for w in P6.blob_consts(PATCHES[k][2]):
            if GLD_BASE <= w < GLD_BASE + GLD_SIZE:
                hits.append((k, hex(w)))
    assert not hits, hits
    out.append("GLD 0x40408300..0x4040837F disjunkt (EYS1/RVZ/RVZP/RVZC/SLAPP/FDSO/MOD2/Merker), kein 2.88-Blob verweist darauf")
    return "Audit: " + "; ".join(out)


def selftest_slots(blobs):
    from apply_patch import PATCHES
    s288 = S288_PATH.read_bytes()
    g = blobs["GOLD"][0]
    assert set(s288[GOLD_ADDR - ROM:GOLD_ADDR - ROM + GOLD_SLOT]) == {0xFF}, "GOLD-Slot in 2.88 belegt"
    clash = [k for k, (a, _, nb, _) in PATCHES.items() if a < GOLD_ADDR + GOLD_SLOT and GOLD_ADDR < a + len(nb)
             and k not in ("GOLD", "GOLD2")]
    assert not clash, clash
    lg = blobs["LYESG"][0]
    tail = s288[LF_ADDR - ROM + len(blobs["LYESP"][0]):LF_ADDR - ROM + LF_SLOT]
    assert set(tail) == {0xFF}, "LYESP-Slot-Rest in 2.88 nicht frei"
    assert g[8:16] == struct.pack("<II", 0x31444C47, 1) and lg[8:16] == struct.pack("<II", 0x31535945, 1)
    return (f"Slots: GOLD {len(g)} B von {GOLD_SLOT} (frei in 2.88, kein Patch), LYESG {len(lg)} B von {LF_SLOT} "
            f"(LYESP {len(blobs['LYESP'][0])} B), C5CD {len(blobs['C5CD'][0])} B (C5CC {len(blobs['C5CC'][0])} B), "
            f"{'MLVU neu' if 'MLVU' in blobs else 'lvf_stub unveraendert, MLVT bleibt'}")


def selftest_cave_data(blobs):
    """CAVE_DATA_WORDS fuer GOLD: genau die Woerter hinter dem Code-Ende, die wie B/BL in den Cave aussehen"""
    from apply_patch import CAVE_DATA_WORDS, CAVE_LO, CAVE_HI
    code, sym = blobs["GOLD"]
    end = sym["__gold_code_end"]
    look = set()
    for k in range(0, len(code) - 3, 4):
        w = struct.unpack_from("<I", code, k)[0]
        if (w >> 25) & 7 == 0b101 and (w >> 28) != 0xF:
            t = (GOLD_ADDR + k + 8 + ((((w & 0xFFFFFF) ^ 0x800000) - 0x800000) << 2)) & 0xFFFFFFFF
            if CAVE_LO <= t < CAVE_HI and not GOLD_ADDR <= t < GOLD_ADDR + len(code):
                look.add(GOLD_ADDR + k)
    data = {a for a in look if a >= end}
    code_hits = sorted(hex(a) for a in look - data)
    listed = {a for n, a in CAVE_DATA_WORDS if n == "GOLD2"}
    assert data == listed, (sorted(hex(a) for a in data), sorted(hex(a) for a in listed))
    return f"Cave-Datenwoerter GOLD {sorted(hex(a) for a in data)} >= Code-Ende {end:#x}; Code-Spruenge in den Cave {code_hits}"


def selftest_c5(blobs):
    code = blobs["C5CD"][0]
    for s in (b"GOLDEN HOUR: ON\0", b"GOLDEN HOUR: OFF\0", b"EYE DETECTION: ON\0", b"BW LEVER: OFF\0"):
        assert code.count(s) == 1, s
    return "C5CD: Texte GOLDEN HOUR: ON/OFF + Seite-1-Texte wie 2.87"


def selftest_core():
    env = {**__import__("os").environ, "PYTHONPATH": f"{ROOT / 'build/pytools'}:{ROOT / 'build/pylib'}"}
    r = subprocess.run([sys.executable, str(ROOT / "tools/golden/test_core.py"), "--n", "1500"], capture_output=True,
                       text=True, env=env)
    assert r.returncode == 0, r.stdout + r.stderr
    return "Kern (test_core.py --n 1500): " + " | ".join(line[6:60] for line in r.stdout.splitlines())


def main():
    ap = argparse.ArgumentParser()
    for o in ("--entries", "--check"):
        ap.add_argument(o, action="store_true")
    a = ap.parse_args()
    blobs = build_blobs()
    res = entries(blobs)
    if a.entries:
        for k, (addr, orig, new, desc) in res.items():
            print(f'    "{k}": (0x{addr:08X}, {orig!r}, {new!r},\n             "{desc}"),')
        print("# Patchliste:", ",".join(patch_list(blobs)))
        print("# repl:", repl(blobs))
        return 0
    if a.check:
        from apply_patch import PATCHES
        bad = 0
        for k, v in {**entries289(blobs), **res}.items():
            p = PATCHES.get(k)
            ok = p is not None and tuple(p[:3]) == tuple(v[:3])
            print(f"{k:8} {'OK' if ok else 'MISMATCH'}")
            bad += not ok
        return 1 if bad else 0
    print(selftest_same(blobs))
    print(selftest_slots(blobs))
    print(selftest_audit(blobs))
    print(selftest_c5(blobs))
    print(selftest_cave_data(blobs))
    print(selftest_core())
    from apply_patch import check_groups
    err = check_groups(patch_list(blobs))
    assert not err, err
    print(f"check_groups: Patchliste 2.90 ({len(patch_list(blobs))} Patches) ok")
    print("Selbsttests 2.90 OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
