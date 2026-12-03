#!/usr/bin/env python3
"""
build_all.py — baut alle flash/-Stufen 11..14, bw/40, bw/42, 44 = 14+42 (+Rueckwege) aus tools/apply_patch.py nach und vergleicht mit flash/ und dem
erwarteten sha256 (enc). Prueft je Stufe: Laenge, Block0-Wortsumme 0, pfwtool-Roundtrip (verify_roundtrip.sh).

  python3 tools/build_all.py                 # alle Stufen, mit Roundtrip
  python3 tools/build_all.py --no-roundtrip  # schneller
  python3 tools/build_all.py --only 13,13b
  python3 tools/build_all.py --install 13    # gebautes enc nach flash/<ordner>/fwdc230b.bin kopieren
                                             # (nur wenn sha256 == erwartet)
  python3 tools/build_all.py --tag-prefix rv_ # eigene Ausgabedateien build/*rv_<tag>* (Referenz-Builds bleiben)
  python3 tools/build_all.py --no-check       # Cave-Builder-Abgleich (--check) ueberspringen
Rueckgabe 0 = alles gruen.
"""
import argparse, hashlib, os, shutil, struct, subprocess, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BASE11 = "A,B,Bp,FF,C,FE,FS,FM,HS2C,HS3C,CAVE1,CAVE2,FXCI"
S12E = "CAVE5,HEYZ,CAVE6,HCAF,CAVE7,HLUP"
L11 = f"{BASE11},CAVE3"
L12 = f"{BASE11},CAVE3,CAVE4,HEYE,{S12E}"
L13 = f"{BASE11},CAVE3B,CAVE4C,HEYEB,{S12E},CAVE9B,HEOS,HEQ"
S14E = "CAVE10,HRDY,CAVE10B,HRDB,CAVE11,HS1M,CAVED,HDG,CAVEV,HVER,CAVEF,HFOC"   # Stufe 14 (ohne CAVE8B/HS4C)
# Stufe "bw" (Ver:1.40): Basis 13b (L13 ohne CAVE8B/HS4C) ohne FXCI/CAVE3B, plus Hebel/Looks (build_stage_bw.py)
L13B_NOFX = "A,B,Bp,FF,C,FE,FS,FM,HS2C,HS3C,CAVE1,CAVE2,CAVE4C,HEYEB," + S12E + ",CAVE9B,HEOS,HEQ"
SBWE = "CAVEFXB,FXBW,CAVEBWA,HSWB,CAVEBWB,HTON,DTMX,DTCV,CCMX,CNMX"
# Stufe 42 (Ver:1.42): Korrektur nach review_s_bw_independent.md (CAVEBWB2, DTCV2)
SBWE42 = "CAVEFXB,FXBW,CAVEBWA,HSWB,CAVEBWB2,HTON,DTMX,DTCV2,CCMX,CNMX"


def ver(n):
    return f"VN{n}A,VN{n}B,V{n}A,V{n}B"


# id: (flash-Ordner, Tag, Patch-Liste, erwarteter enc-sha256)
STAGES = {
    "11":   ("11_fx_custom_image", "s11", f"{L11},{ver(20)}",
             "b79b4fd128a90473574f00b5b954967056681a23241d093f17c4da587031c3a4"),
    "11r":  ("11r_rollback_v1.22", "s11r", f"{L11},{ver(22)}",
             "d6ce9b54766843b2c6b1d34e65a8a7cb3b9fdffa4a6bef6f3a6ee7806fbd7f64"),
    "12":   ("12_face_eye_af", "s12", f"{L12},{ver(21)}",
             "3dd6cb99a38d5afa2146909ad6d0e72da7f066ed30ff8a3d11296a87a0dd33e2"),
    "12r":  ("12r_rollback_v1.24", "s12r", f"{L12},{ver(24)}",
             "67233b707e673b96a96807e5f9a0bb0fff70d227933fb64acb23777bf85530fe"),
    "12r6": ("12r_rollback_v1.26", "s12r126", f"{L12},{ver(26)}",
             "8fa10c35581d1d10d73661a15d1d0c8a763adc2609f945686d32b3a645ef1f2b"),
    "13":   ("13_eye_v1_ci", "s13", f"{L13},CAVE8B,HS4C,{ver(23)}",
             "33edc8538c300279b012b0ab8a2c597f668b5bdf4341006dc55282a804225c02"),
    "13b":  ("13b_eye_v1_ci_nofix", "s13nofix", f"{L13},{ver(25)}",
             "c838a3fe383507d9c4390a7e55dda920051c96f644495e1c36228d7d1d84f733"),
    "14":   ("14_halfpress_diag_focus", "s14", f"{L13},{S14E},{ver(27)}",
             "ef98210d8f516127380275621246d444353830520e6db6f93688e47d1ea49a7f"),
    "13r":  ("13r_rollback_v1.28", "s13r", f"{L13},CAVE8B,HS4C,{ver(28)}",
             "032d22a27642cfd0688ef17379effa9a61c327d468f079b786dca5d9de2d01d4"),
    "40":   ("40_bw_lever_looks", "sbw", f"{L13B_NOFX},{SBWE},{ver(40)}",
             "1833be0f6340c7da4ed509236d3ab9e45f1881ca14241c15a303b70454e00758"),
    "13r41": ("13r_rollback_v1.41", "s13r41", f"{L13},CAVE8B,HS4C,{ver(41)}",
              "56d48c71e17cdbf45031ed0aa07ca9f1f1f2ba585f7b3041f5d4e39f1f27fdab"),
    "42":   ("42_bw_lever_looks", "sbw42", f"{L13B_NOFX},{SBWE42},{ver(42)}",
             "32cd4fb575501ba71309ebebe45cf75035e0d191653684803c98238f8527e068"),
    "13r43": ("13r_rollback_v1.43", "s13r43", f"{L13},CAVE8B,HS4C,{ver(43)}",
              "895c8b3e5b0b452a35ec2a517103c7fedcdee1e38d1a8e4c7e774bdca173bfa1"),
    "44":   ("44_s14_bw42", "s44", f"{L13B_NOFX},{S14E},{SBWE42},{ver(44)}",
             "66defda45f6f0894442cde435b9a72975c9f9c51b86315a49901fd1252566cf6"),
    "13r45": ("13r_rollback_v1.45", "s13r45", f"{L13},CAVE8B,HS4C,{ver(45)}",
              "8bfadac2ebe0ca8a4ffb4bf185e8a2552d109285b1547d1009a179207f0b026f"),
}
# Stufe eye2 (angehaengt, tools/cave/build_stage_eye2.py, private notes): Basis 44, CAVE4C/HEYEB -> CAVE4D/HEYEC
# + C-Blob EYE2C (1.48, Hi-Res-Ring) bzw. EYE2CF (1.50, FD-Bild), CAVEV/HVER -> CAVEV2/HVER2; 1.49 = Rollback Stufe 13.
L44_NOEYE = L13B_NOFX.replace("CAVE4C,HEYEB,", "")
S14E_NOVER = S14E.replace("CAVEV,HVER,", "")
SEYE2 = "CAVE4D,HEYEC,CAVEV2,HVER2"
STAGES["48"] = ("48_eye2_hires", "s48", f"{L44_NOEYE},{S14E_NOVER},{SBWE42},{SEYE2},EYE2C2,{ver(48)}",
    "92412c3d5adc366dbe9f633208552b9e6a75c217e98518b7d45c67e62ff8739e")   # Fixrunde: EYE2C2 statt EYE2C
STAGES["13r49"] = ("13r_rollback_v1.49", "s13r49", f"{L13},CAVE8B,HS4C,{ver(49)}",
    "0033322a6e561b2785cbfef6d725105c06aa78c4fdd1dbdc35976b03c72649c1")
STAGES["50"] = ("50_eye2_fd", "s50", f"{L44_NOEYE},{S14E_NOVER},{SBWE42},{SEYE2},EYE2CF,{ver(50)}",
    "e900a0aa0f8ce740f195ab2b900623c873df228de2e70e822f70b6202bf631bd")
STAGES["13r51"] = ("13r_rollback_v1.51", "s13r51", f"{L13},CAVE8B,HS4C,{ver(51)}",
    "fb2929e00e89517a61cba60aafdde962e0e8c8f74e963fcf4d04cf369026cdc7")   # Rueckweg nach 1.50
# Stufe fd3 (angehaengt, tools/cave/build_stage_fd3.py, private notes): Basis 48, CAVE4D/HEYEC -> CAVE4E/HEYED,
# CAVEV2/HVER2 -> CAVEV3/HVER3, EYE2C2 bleibt (von fd3_sel gerufen), + C-Blob FD3C (1.52) bzw. FD3CT + CAVEH/HFRM +
# CAVEQ/HFREE (1.54), Modell FD3M; 1.53/1.55 = Rollback Stufe 13.
SFD3 = "CAVE4E,HEYED,HMEN,EYE2C3,FD3M"   # fd3 Runde 4: Menuezeile ueber HMEN (Firmware-Info), HVER3 entfaellt (Update-Bildschirm Original)
STAGES["52"] = ("52_fd3_locate", "s52", f"{L44_NOEYE},{S14E_NOVER},{SBWE42},{SFD3},FD3C,{ver(52)}",
    "654597bca68dd65ee350305e816033c627c21b7902650d50299d8302f06bba5d")   # fd3 Runde 4 Menuezeile (vorher 0fe1b455..., 50c39450..., 1ddfe6fb...)
STAGES["13r53"] = ("13r_rollback_v1.53", "s13r53", f"{L13},CAVE8B,HS4C,{ver(53)}",
    "9cb1601deecc30e67a8c334ec6a6911a9a8aa0a4f4b11308f0ae9f902dcebcb9")
STAGES["54"] = ("54_fd3_track", "s54", f"{L44_NOEYE},{S14E_NOVER},{SBWE42},{SFD3},FD3CT,CAVEH,HFRM,CAVEQ,HFREE,{ver(54)}",
    "6333afc1a3559cf37ed2a593a76d176397b057192831b2dc2ffe27b0eba7baef")   # fd3 Runde 4 Menuezeile (vorher e0d58bc2..., d03ad899..., d043c62e...)
STAGES["13r55"] = ("13r_rollback_v1.55", "s13r55", f"{L13},CAVE8B,HS4C,{ver(55)}",
    "a01cb3421f6e23ffc1868a41a4bd8b379c87c9fb37229c56338d27b69f1417c4")
# fd3-Fixrunde (review_fd3_producer N1): Stufe 48 mit EYE2C3 (Zeitstempel vor dem Indexlesen) statt EYE2C2.
STAGES["48"] = ("48_eye2_hires", "s48", f"{L44_NOEYE},{S14E_NOVER},{SBWE42},{SEYE2},EYE2C3,{ver(48)}",
    "4a25c82749fcec9b82c4e1d4d6e52fc06cd75560943c491dcca4d3ef5022d377")

# Stufe fd3 Diagnose (angehaengt, private notes 15): 1.56 = exakt 1.52, aber FD3CD (-DFD3_DIAG=1) statt FD3C;
# 1.57 = Rollback Stufe 13 nach 1.56.
STAGES["56"] = ("56_fd3_diag", "s56", f"{L44_NOEYE},{S14E_NOVER},{SBWE42},{SFD3},FD3CD,{ver(56)}",
    "e3f3bdec02f21c6c9cc7fca42893e0f6e41c7f08fd6b122a1ec23d16bd607dbb")
STAGES["13r57"] = ("13r_rollback_v1.57", "s13r57", f"{L13},CAVE8B,HS4C,{ver(57)}",
    "af5298fa3150d87b090d330efea54b27ff0ab90ff205a669cb453cb03d9ca3c6")


# Stufe fd3 Fix (angehaengt, private notes 16): 1.58 = exakt 1.56, aber FD3CH/EYE2C4 (Zeigerfenster bis
# 0xC0000000) statt FD3CD/EYE2C3; 1.59 = Rollback Stufe 13 nach 1.58.
STAGES["58"] = ("58_fd3_fix", "s58", f"{L44_NOEYE},{S14E_NOVER},{SBWE42},{SFD3.replace('EYE2C3', 'EYE2C4')},FD3CH,{ver(58)}",
    "516ab475a557309c5d47f049881c2033d6316a41cc59e73e3e7483e23d772018")
STAGES["13r59"] = ("13r_rollback_v1.59", "s13r59", f"{L13},CAVE8B,HS4C,{ver(59)}",
    "e33610881fa7ad8e005864f360e72f13abfde5dc8d7674d072a0f98a405490ff")


# Stufe fd3 schnell (angehaengt, private notes 17): 1.60 = exakt 1.58, aber FD3CF (erst kopieren, dann rechnen;
# eye_fast.c; eye2 aus) statt FD3CH; 1.61 = Rollback Stufe 13 nach 1.60.
STAGES["60"] = ("60_fd3_fast", "s60", f"{L44_NOEYE},{S14E_NOVER},{SBWE42},{SFD3.replace('EYE2C3', 'EYE2C4')},FD3CF,{ver(60)}",
    "bb653111d48a4a0539097d694750ed900d3e086d2d5e41b4614e77a5d3d39d19")
STAGES["13r61"] = ("13r_rollback_v1.61", "s13r61", f"{L13},CAVE8B,HS4C,{ver(61)}",
    "7734be5a0f0f21e50efdd8a549f3933ac40d2d9ce129d2089ef8707aa9c04228")

# Stufe fd3 Datei-Diagnose (angehaengt, private notes 18, tools/cave/build_stage_sdlog.py): 1.62 = exakt 1.60, aber
# HMENS (Ziel FD3S 0x02AE0000) statt HMEN + Blob FD3S; 1.63 = Rollback Stufe 13 nach 1.62.
STAGES["62"] = ("62_fd3_sdlog", "s62", STAGES["60"][2].replace(",HMEN,", ",HMENS,").replace(ver(60), "FD3S," + ver(62)),
    "86392ca6df46fa039344d7d06be28723d504a977818192875b1ca1d3d705d171")
STAGES["13r63"] = ("13r_rollback_v1.63", "s13r63", f"{L13},CAVE8B,HS4C,{ver(63)}",
    "34ea6d51cf0d2b8e80829765b8a04b8276532e9f69cf3bfa0add9009551306e9")

def sha(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def wordsum(b):
    return sum(struct.unpack_from(f"<{0x1000000 // 4}I", b, 0)) & 0xFFFFFFFF


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--only")
    ap.add_argument("--no-roundtrip", action="store_true")
    ap.add_argument("--install", default="", help="Komma-Liste der Stufen, deren enc nach flash/ kopiert wird")
    ap.add_argument("--tag-prefix", default="", help="Praefix fuer die Ausgabe-Tags (Default: keiner)")
    ap.add_argument("--no-check", action="store_true", help="build_stage1x.py --check nicht ausfuehren")
    a = ap.parse_args()
    bad = 0
    if not a.no_check:
        env = dict(os.environ, PYTHONPATH=str(ROOT / "build/pylib"))
        for b in ("build_stage12.py", "build_stage13.py", "build_stage14.py", "build_stage_bw.py",
                  "build_stage_eye2.py", "build_stage_fd3.py"):
            r = subprocess.run([sys.executable, str(ROOT / "tools/cave" / b), "--check"], capture_output=True,
                               text=True, env=env)
            n_ok = r.stdout.count(" OK")
            ok = r.returncode == 0 and "MISMATCH" not in r.stdout
            print(f"[{'OK ' if ok else 'BAD'}] --check {b}: {n_ok} OK" + ("" if ok else f" | {r.stdout}{r.stderr}"))
            bad += not ok
    ids = a.only.split(",") if a.only else list(STAGES)
    inst = set(filter(None, a.install.split(",")))
    for i in ids:
        folder, tag, plist, exp = STAGES[i]
        tag = a.tag_prefix + tag
        r = subprocess.run([sys.executable, str(ROOT / "tools/apply_patch.py"), "--patches", plist, "--tag", tag],
                           capture_output=True, text=True)
        enc, dec = ROOT / f"build/fwdc230b_{tag}_enc.bin", ROOT / f"build/fwdc230b_dec_{tag}.bin"
        msg = []
        ok = r.returncode == 0
        if not ok:
            msg.append(f"apply_patch rc={r.returncode}: {r.stderr.strip()}")
        else:
            h = sha(enc)
            d = dec.read_bytes()
            ok &= len(d) == 0x100F000 and enc.stat().st_size == 0x100F000
            ws = wordsum(d)
            ok &= ws == 0
            msg.append(f"sha256 {h[:16]}  Wortsumme {ws:#x}")
            if exp:
                ok &= h == exp
                msg.append("== erwartet" if h == exp else f"!= erwartet {exp[:16]}")
            else:
                msg.append("(kein erwarteter Wert hinterlegt)")
            fl = ROOT / "flash" / folder / "fwdc230b.bin"
            if i in inst:
                if exp and h == exp:
                    fl.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copyfile(enc, fl)
                    msg.append("-> installiert")
                else:
                    ok = False
                    msg.append("Installation verweigert (sha != erwartet)")
            if fl.exists():
                same = sha(fl) == h
                ok &= same
                msg.append("flash/ identisch" if same else "flash/ ABWEICHEND")
            else:
                msg.append("flash/ fehlt")
            if not a.no_roundtrip:
                rt = subprocess.run([str(ROOT / "tools/verify_roundtrip.sh"), str(enc), str(dec)],
                                    capture_output=True, text=True)
                rok = rt.returncode == 0 and rt.stdout.startswith("OK")
                ok &= rok
                msg.append("Roundtrip OK" if rok else "Roundtrip FEHLER")
        print(f"[{'OK ' if ok else 'BAD'}] {i:5} {folder:22} {' | '.join(msg)}")
        bad += not ok
    print("ALLES GRUEN" if not bad else f"{bad} Stufe(n) fehlerhaft")
    return 1 if bad else 0


# Stufe 1.62 (angehaengt): Builder-Abgleich tools/cave/build_stage_sdlog.py --check (FD3S/HMENS/Versionen 62/63) vor
# dem eigentlichen Lauf; schlaegt er fehl, wird "ALLES GRUEN" unterdrueckt und der Rueckgabewert 1.
_main_base = main


def main():
    if "--no-check" in sys.argv:
        return _main_base()
    env = dict(os.environ, PYTHONPATH=f"{ROOT / 'build/pytools'}:{ROOT / 'build/pylib'}")
    r = subprocess.run([sys.executable, str(ROOT / "tools/cave/build_stage_sdlog.py"), "--check"], capture_output=True,
                       text=True, env=env)
    ok = r.returncode == 0 and "MISMATCH" not in r.stdout
    print(f"[{'OK ' if ok else 'BAD'}] --check build_stage_sdlog.py: {r.stdout.count(' OK')} OK" +
          ("" if ok else f" | {r.stdout}{r.stderr}"), flush=True)
    if ok:
        return _main_base()

    class _Filter:
        def __init__(self, s):
            self.s = s

        def write(self, t):
            return self.s.write(t.replace("ALLES GRUEN", "1 Builder-Abgleich fehlerhaft (sdlog)"))

        def flush(self):
            self.s.flush()
    old, sys.stdout = sys.stdout, _Filter(sys.stdout)
    try:
        _main_base()
    finally:
        sys.stdout = old
    return 1



# Stufe fd3 Ausschnitt-Dump (angehaengt, private notes 19, tools/cave/build_stage_crop.py): 1.64 = exakt 1.62, aber
# FD3CG statt FD3CF (Slot 0x02AAD000) und FD3SC statt FD3S (Slot 0x02AE0000), Hooks unveraendert; 1.65 = Rollback Stufe 13.
STAGES["64"] = ("64_fd3_crop", "s64", STAGES["62"][2].replace(",FD3CF,", ",FD3CG,").replace(",FD3S,", ",FD3SC,")
                .replace(ver(62), ver(64)),
    "e467f0a3e70035668bba3bfec6e2dc0df03614c9a1b7ef58c8eaa29f2080e759")
STAGES["13r65"] = ("13r_rollback_v1.65", "s13r65", f"{L13},CAVE8B,HS4C,{ver(65)}",
    "1bb34263c3e5b1ac57201197feef992fc809764022632bf52f76870e360467b6")

# Builder-Abgleich build_stage_crop.py --check (FD3CG/FD3SC/Versionen 64/65) vor dem Lauf; Fehler unterdrueckt "ALLES GRUEN".
_main_162 = main


def main():
    if "--no-check" in sys.argv:
        return _main_162()
    env = dict(os.environ, PYTHONPATH=f"{ROOT / 'build/pytools'}:{ROOT / 'build/pylib'}")
    r = subprocess.run([sys.executable, str(ROOT / "tools/cave/build_stage_crop.py"), "--check"], capture_output=True,
                       text=True, env=env)
    ok = r.returncode == 0 and "MISMATCH" not in r.stdout
    print(f"[{'OK ' if ok else 'BAD'}] --check build_stage_crop.py: {r.stdout.count(' OK')} OK" +
          ("" if ok else f" | {r.stdout}{r.stderr}"), flush=True)
    if ok:
        return _main_162()

    class _Filter:
        def __init__(self, s):
            self.s = s

        def write(self, t):
            return self.s.write(t.replace("ALLES GRUEN", "1 Builder-Abgleich fehlerhaft (crop)"))

        def flush(self):
            self.s.flush()
    old, sys.stdout = sys.stdout, _Filter(sys.stdout)
    try:
        _main_162()
    finally:
        sys.stdout = old
    return 1



# Stufe fd3 anamorphe Abtastung (angehaengt, private notes 20, tools/cave/build_stage_aniso.py): 1.66 = exakt 1.64,
# aber FD3CA statt FD3CG (Slot 0x02AAD000), FD3SC/Hooks unveraendert; 1.67 = Rollback Stufe 13.
STAGES["66"] = ("66_fd3_aniso", "s66", STAGES["64"][2].replace(",FD3CG,", ",FD3CA,").replace(ver(64), ver(66)),
    "18e2a06f6ee8e018f158ada386caedd1f4d7f35aed3d28c4b19fa86071d5fd10")
STAGES["13r67"] = ("13r_rollback_v1.67", "s13r67", f"{L13},CAVE8B,HS4C,{ver(67)}",
    "28e639e882380da655eebabf457b6503aae4b74e0cc8fd2f22322bab348ce187")

# Builder-Abgleich build_stage_aniso.py --check (FD3CA/Versionen 66/67) vor dem Lauf; Fehler unterdrueckt "ALLES GRUEN".
_main_164 = main


def main():
    if "--no-check" in sys.argv:
        return _main_164()
    env = dict(os.environ, PYTHONPATH=f"{ROOT / 'build/pytools'}:{ROOT / 'build/pylib'}")
    r = subprocess.run([sys.executable, str(ROOT / "tools/cave/build_stage_aniso.py"), "--check"], capture_output=True,
                       text=True, env=env)
    ok = r.returncode == 0 and "MISMATCH" not in r.stdout
    print(f"[{'OK ' if ok else 'BAD'}] --check build_stage_aniso.py: {r.stdout.count(' OK')} OK" +
          ("" if ok else f" | {r.stdout}{r.stderr}"), flush=True)
    if ok:
        return _main_164()

    class _Filter:
        def __init__(self, s):
            self.s = s

        def write(self, t):
            return self.s.write(t.replace("ALLES GRUEN", "1 Builder-Abgleich fehlerhaft (aniso)"))

        def flush(self):
            self.s.flush()
    old, sys.stdout = sys.stdout, _Filter(sys.stdout)
    try:
        _main_164()
    finally:
        sys.stdout = old
    return 1



# Stufe fd3 Startgruppen + Stabilisierung (angehaengt, private notes 21, tools/cave/build_stage_starts.py): 1.68 = exakt
# 1.66, aber FD3CS statt FD3CA (Slot 0x02AAD000); 1.69 = Rollback Stufe 13.
STAGES["68"] = ("68_fd3_starts", "s68", STAGES["66"][2].replace(",FD3CA,", ",FD3CS,").replace(ver(66), ver(68)),
    "ca6e15abe4595af83f826fb0598d161c2dbdf7bcdbc08ba466392beae28980ec")
STAGES["13r69"] = ("13r_rollback_v1.69", "s13r69", f"{L13},CAVE8B,HS4C,{ver(69)}",
    "8c0362909064eb61213aeecd80529c91de58b51b82ce860371b1f1ffa5593c62")

# Builder-Abgleich build_stage_starts.py --check (FD3CS/Versionen 68/69) vor dem Lauf; Fehler unterdrueckt "ALLES GRUEN".
_main_166 = main


def main():
    if "--no-check" in sys.argv:
        return _main_166()
    env = dict(os.environ, PYTHONPATH=f"{ROOT / 'build/pytools'}:{ROOT / 'build/pylib'}")
    r = subprocess.run([sys.executable, str(ROOT / "tools/cave/build_stage_starts.py"), "--check"], capture_output=True,
                       text=True, env=env)
    ok = r.returncode == 0 and "MISMATCH" not in r.stdout
    print(f"[{'OK ' if ok else 'BAD'}] --check build_stage_starts.py: {r.stdout.count(' OK')} OK" +
          ("" if ok else f" | {r.stdout}{r.stderr}"), flush=True)
    if ok:
        return _main_166()

    class _Filter:
        def __init__(self, s):
            self.s = s

        def write(self, t):
            return self.s.write(t.replace("ALLES GRUEN", "1 Builder-Abgleich fehlerhaft (starts)"))

        def flush(self):
            self.s.flush()
    old, sys.stdout = sys.stdout, _Filter(sys.stdout)
    try:
        _main_166()
    finally:
        sys.stdout = old
    return 1



# Stufe fd3 Modellkopie im RAM (angehaengt, private notes 22, tools/cave/build_stage_ram.py): 1.70 = exakt 1.68, aber
# FD3CR statt FD3CS (Slot 0x02AAD000); 1.71 = Rollback Stufe 13.
STAGES["70"] = ("70_fd3_ram", "s70", STAGES["68"][2].replace(",FD3CS,", ",FD3CR,").replace(ver(68), ver(70)),
    "954afd9b4c1c9de263a1c6fd995ec867f3896f4a3165a8a1aed587b80d8fdca7")
STAGES["13r71"] = ("13r_rollback_v1.71", "s13r71", f"{L13},CAVE8B,HS4C,{ver(71)}",
    "a8c54dc7581c879f1979f10cbb57ce8c95bc71ceb2b4e673145aec976c81f92d")

# Builder-Abgleich build_stage_ram.py --check (FD3CR/Versionen 70/71) vor dem Lauf; Fehler unterdrueckt "ALLES GRUEN".
_main_168 = main


def main():
    if "--no-check" in sys.argv:
        return _main_168()
    env = dict(os.environ, PYTHONPATH=f"{ROOT / 'build/pytools'}:{ROOT / 'build/pylib'}")
    r = subprocess.run([sys.executable, str(ROOT / "tools/cave/build_stage_ram.py"), "--check"], capture_output=True,
                       text=True, env=env)
    ok = r.returncode == 0 and "MISMATCH" not in r.stdout
    print(f"[{'OK ' if ok else 'BAD'}] --check build_stage_ram.py: {r.stdout.count(' OK')} OK" +
          ("" if ok else f" | {r.stdout}{r.stderr}"), flush=True)
    if ok:
        return _main_168()

    class _Filter:
        def __init__(self, s):
            self.s = s

        def write(self, t):
            return self.s.write(t.replace("ALLES GRUEN", "1 Builder-Abgleich fehlerhaft (ram)"))

        def flush(self):
            self.s.flush()
    old, sys.stdout = sys.stdout, _Filter(sys.stdout)
    try:
        _main_168()
    finally:
        sys.stdout = old
    return 1



# Stufe fd3 nahes Auge (angehaengt, private notes 23, tools/cave/build_stage_near.py): 1.72 = exakt 1.68, aber FD3CN
# statt FD3CS (Slot 0x02AAD000); 1.73 = Rollback Stufe 13. (1.70/1.71 bleiben gebaut, nicht geflasht.)
STAGES["72"] = ("72_fd3_near", "s72", STAGES["68"][2].replace(",FD3CS,", ",FD3CN,").replace(ver(68), ver(72)),
    "0864d8eb05ec3fc7aea2d2f8394ae2a7ef7420cbed732c3b372ab51ea46c8fc6")
STAGES["13r73"] = ("13r_rollback_v1.73", "s13r73", f"{L13},CAVE8B,HS4C,{ver(73)}",
    "85c7d85aa2191f2c318ab1b42b150a815201981200e2cf23419b262c5f719893")

# Builder-Abgleich build_stage_near.py --check (FD3CN/Versionen 72/73) vor dem Lauf; Fehler unterdrueckt "ALLES GRUEN".
_main_170 = main


def main():
    if "--no-check" in sys.argv:
        return _main_170()
    env = dict(os.environ, PYTHONPATH=f"{ROOT / 'build/pytools'}:{ROOT / 'build/pylib'}")
    r = subprocess.run([sys.executable, str(ROOT / "tools/cave/build_stage_near.py"), "--check"], capture_output=True,
                       text=True, env=env)
    ok = r.returncode == 0 and "MISMATCH" not in r.stdout
    print(f"[{'OK ' if ok else 'BAD'}] --check build_stage_near.py: {r.stdout.count(' OK')} OK" +
          ("" if ok else f" | {r.stdout}{r.stderr}"), flush=True)
    if ok:
        return _main_170()

    class _Filter:
        def __init__(self, s):
            self.s = s

        def write(self, t):
            return self.s.write(t.replace("ALLES GRUEN", "1 Builder-Abgleich fehlerhaft (near)"))

        def flush(self):
            self.s.flush()
    old, sys.stdout = sys.stdout, _Filter(sys.stdout)
    try:
        _main_170()
    finally:
        sys.stdout = old
    return 1



# Stufe fd3 Zeitmessung (angehaengt, private notes 24, tools/cave/build_stage_meas.py): 1.74 = exakt 1.72, aber FD3CM
# statt FD3CN (Slot 0x02AAD000) + Hook HGF (FdGetFrame in DetectOnce); 1.75 = Rollback Stufe 13.
STAGES["74"] = ("74_fd3_meas", "s74", STAGES["72"][2].replace(",FD3CN,", ",FD3CM,").replace(ver(72), "HGF," + ver(74)),
    "ca581adc20d645293228c2f4d82d9fe6c5d0d0cf57886ef829be269a4e5cef37")
STAGES["13r75"] = ("13r_rollback_v1.75", "s13r75", f"{L13},CAVE8B,HS4C,{ver(75)}",
    "f8adf8162b7684f2b45b8652a3c54a81524b9bb04892c9a43d209a123f4b344f")

# Builder-Abgleich build_stage_meas.py --check (FD3CM/HGF/Versionen 74/75) vor dem Lauf; Fehler unterdrueckt "ALLES GRUEN".
_main_172 = main


def main():
    if "--no-check" in sys.argv:
        return _main_172()
    env = dict(os.environ, PYTHONPATH=f"{ROOT / 'build/pytools'}:{ROOT / 'build/pylib'}")
    r = subprocess.run([sys.executable, str(ROOT / "tools/cave/build_stage_meas.py"), "--check"], capture_output=True,
                       text=True, env=env)
    ok = r.returncode == 0 and "MISMATCH" not in r.stdout
    print(f"[{'OK ' if ok else 'BAD'}] --check build_stage_meas.py: {r.stdout.count(' OK')} OK" +
          ("" if ok else f" | {r.stdout}{r.stderr}"), flush=True)
    if ok:
        return _main_172()

    class _Filter:
        def __init__(self, s):
            self.s = s

        def write(self, t):
            return self.s.write(t.replace("ALLES GRUEN", "1 Builder-Abgleich fehlerhaft (meas)"))

        def flush(self):
            self.s.flush()
    old, sys.stdout = sys.stdout, _Filter(sys.stdout)
    try:
        _main_172()
    finally:
        sys.stdout = old
    return 1



# Stufe Halbdruck-Diagnose (angehaengt, private notes, tools/cave/build_stage_hpdiag.py): 1.76 = exakt 1.74, aber HDG2 statt HDG
# (Down-Hook ueber HPDC nach CAVED), FD3SN statt FD3SC (nummerierte Dateien HPDGnnnn/FD3Dnnnn/FD3Cnnnn, Slot 0x02AE0000) und
# zusaetzlich HPDC (0x02AA2000) + Hooks HUP/HTK/HOP im LV-Screen; 1.77 = Rollback Stufe 13.
STAGES["76"] = ("76_hp_diag", "s76", STAGES["74"][2].replace(",HDG,", ",HDG2,").replace(",FD3SC,", ",FD3SN,")
                .replace(ver(74), "HPDC,HUP,HTK,HOP," + ver(76)),
    "8a9dd4d400c31ca7794d1c470b64678d0244d26667c5aabbaad37f7a62a5f570")
STAGES["13r77"] = ("13r_rollback_v1.77", "s13r77", f"{L13},CAVE8B,HS4C,{ver(77)}",
    "da90c58a9521f0014db2a39328e52bc949844b7e1630ac004a52d327e8aea50d")

# Builder-Abgleich build_stage_hpdiag.py --check (HPDC/FD3SN/HDG2/HUP/HTK/HOP/Versionen 76/77) vor dem Lauf; Fehler
# unterdrueckt "ALLES GRUEN".
_main_174 = main


def main():
    if "--no-check" in sys.argv:
        return _main_174()
    env = dict(os.environ, PYTHONPATH=f"{ROOT / 'build/pytools'}:{ROOT / 'build/pylib'}")
    r = subprocess.run([sys.executable, str(ROOT / "tools/cave/build_stage_hpdiag.py"), "--check"], capture_output=True,
                       text=True, env=env)
    ok = r.returncode == 0 and "MISMATCH" not in r.stdout
    print(f"[{'OK ' if ok else 'BAD'}] --check build_stage_hpdiag.py: {r.stdout.count(' OK')} OK" +
          ("" if ok else f" | {r.stdout}{r.stderr}"), flush=True)
    if ok:
        return _main_174()

    class _Filter:
        def __init__(self, s):
            self.s = s

        def write(self, t):
            return self.s.write(t.replace("ALLES GRUEN", "1 Builder-Abgleich fehlerhaft (hpdiag)"))

        def flush(self):
            self.s.flush()
    old, sys.stdout = sys.stdout, _Filter(sys.stdout)
    try:
        _main_174()
    finally:
        sys.stdout = old
    return 1


# Stufe 1.80 (angehaengt, private notes, tools/cave/build_stage_hppoll.py): 1.80 = exakt 1.76, aber HPDC2 statt HPDC
# (pegelgesteuertes Oeffnen/Schliessen der MF-Lupe im Periodik-Hook, Slot 0x02AA2000, Hook-Worte HDG2/HUP/HTK/HOP bytegleich) und
# FD3SN2 statt FD3SN (Diagnoseblock-Layout 2, Zeilen PA1..PA3); 1.81 = Rollback Stufe 13.
STAGES["80"] = ("80_hp_poll", "s80", STAGES["76"][2].replace(",HPDC,", ",HPDC2,").replace(",FD3SN,", ",FD3SN2,")
                .replace(ver(76), ver(80)),
    "1f3a5382a5d798592ed5d34160b43ff87b8dc9fdbe69a925623a0338f5ccb61c")
STAGES["13r81"] = ("13r_rollback_v1.81", "s13r81", f"{L13},CAVE8B,HS4C,{ver(81)}",
    "1ecaf0776a5b5a2f74bfe200b8023d1f9ce5d6504871e8a19173196d20e1bb06")

# Builder-Abgleich build_stage_hppoll.py --check (HPDC2/FD3SN2/Versionen 80/81, Hook-Worte) vor dem Lauf; Fehler unterdrueckt
# "ALLES GRUEN".
_main_176 = main


def main():
    if "--no-check" in sys.argv:
        return _main_176()
    env = dict(os.environ, PYTHONPATH=f"{ROOT / 'build/pytools'}:{ROOT / 'build/pylib'}")
    r = subprocess.run([sys.executable, str(ROOT / "tools/cave/build_stage_hppoll.py"), "--check"], capture_output=True,
                       text=True, env=env)
    ok = r.returncode == 0 and "MISMATCH" not in r.stdout
    print(f"[{'OK ' if ok else 'BAD'}] --check build_stage_hppoll.py: {r.stdout.count(' OK')} OK" +
          ("" if ok else f" | {r.stdout}{r.stderr}"), flush=True)
    if ok:
        return _main_176()

    class _Filter:
        def __init__(self, s):
            self.s = s

        def write(self, t):
            return self.s.write(t.replace("ALLES GRUEN", "1 Builder-Abgleich fehlerhaft (hppoll)"))

        def flush(self):
            self.s.flush()
    old, sys.stdout = sys.stdout, _Filter(sys.stdout)
    try:
        _main_176()
    finally:
        sys.stdout = old
    return 1


# Stufe 1.82 (angehaengt, private notes Abschnitt 25): 1.82 = exakt 1.80 + AFL1 (AHFD-Flags 9 -> 1, ein Byte);
# 1.83 = Rollback Stufe 13. Pruefung der Wirkung: tools/fd3/ahfd_flags_cmp.py (Emulator, kein Blob -> kein Builder-Abgleich).
STAGES["82"] = ("82_fd_noeyes", "s82", STAGES["80"][2].replace(ver(80), "AFL1," + ver(82)),
    "3730f5312e172076cd83892d737b3cd12c3585c0f97bc6bc24ad4bb38b4ee2e1")
STAGES["13r83"] = ("13r_rollback_v1.83", "s13r83", f"{L13},CAVE8B,HS4C,{ver(83)}",
    "0e6379f6e1a8f520537f0f6bd0a0afdd798d07251021e1d0afa02b3716d1fce2")


# Stufe 1.84 "looks" (angehaengt, private notes, tools/cave/build_stage_looks.py): 1.84 = 1.82 ohne Film-Looks
# (CCMX/CNMX/CAVEFXB) + Satobi (SATMX, Radiant-Slot) + Gold (GLDMX, Landscape-Slot, GLDCV/CAVEGLA/HGLA/CAVEGLB/HGLB)
# + Fx-Zyklus CAVEFXL + RADOF (Radiant-Zusatzstufe wie K-1 Satobi); 1.85 = Rollback Stufe 13.
_L82 = [k for k in STAGES["82"][2].split(",") if k not in ("CCMX", "CNMX")]
_L82 = ["CAVEFXL" if k == "CAVEFXB" else k for k in _L82]
_L84 = ",".join(_L82).replace(ver(82), "SATMX,RADOF,GLDMX,GLDCV,CAVEGLA,HGLA,CAVEGLB,HGLB," + ver(84))
STAGES["84"] = ("84_looks_satobi_gold", "s84", _L84,
    "4fa0cee66fd7a068d9864224617598d92941eda68d1bb5e387855533abe98f64")
STAGES["13r85"] = ("13r_rollback_v1.85", "s13r85", f"{L13},CAVE8B,HS4C,{ver(85)}",
    "dc3b3ce37d2d743869ec5cf8b12e1164a7265a6dac2a9a57e27555a645acb89f")

# Builder-Abgleich build_stage_looks.py --check vor dem Lauf; Fehler unterdrueckt "ALLES GRUEN".
_main_182 = main


def main():
    if "--no-check" in sys.argv:
        return _main_182()
    env = dict(os.environ, PYTHONPATH=f"{ROOT / 'build/pytools'}:{ROOT / 'build/pylib'}")
    r = subprocess.run([sys.executable, str(ROOT / "tools/cave/build_stage_looks.py"), "--check"], capture_output=True,
                       text=True, env=env)
    ok = r.returncode == 0 and "MISMATCH" not in r.stdout
    print(f"[{'OK ' if ok else 'BAD'}] --check build_stage_looks.py: {r.stdout.count(' OK')} OK" +
          ("" if ok else f" | {r.stdout}{r.stderr}"), flush=True)
    if ok:
        return _main_182()

    class _Filter:
        def __init__(self, s):
            self.s = s

        def write(self, t):
            return self.s.write(t.replace("ALLES GRUEN", "1 Builder-Abgleich fehlerhaft (looks)"))

        def flush(self):
            self.s.flush()
    old, sys.stdout = sys.stdout, _Filter(sys.stdout)
    try:
        _main_182()
    finally:
        sys.stdout = old
    return 1


# Stufe 1.86 "Ausloesezaehler" (angehaengt, private notes, tools/cave/build_stage_shot.py): 1.86 = 1.84 mit FD3SN3 statt
# FD3SN2 (Menuezeile "Ver:1.86 <Ausloesezaehler>"); 1.87 = Rollback Stufe 13.
STAGES["86"] = ("86_shot_count", "s86", STAGES["84"][2].replace("FD3SN2", "FD3SN3").replace(ver(84), ver(86)),
    "98853091db383f404b3cf3a712db0a56d4b2b34db774398c2e3334ccb5e0aab8")
STAGES["13r87"] = ("13r_rollback_v1.87", "s13r87", f"{L13},CAVE8B,HS4C,{ver(87)}",
    "afef7904bed2eb1ee2bd3f917db685ed047a2451dd4aa095e133967906e4f297")

# Builder-Abgleich build_stage_shot.py --check vor dem Lauf; Fehler unterdrueckt "ALLES GRUEN".
_main_184 = main


def main():
    if "--no-check" in sys.argv:
        return _main_184()
    env = dict(os.environ, PYTHONPATH=f"{ROOT / 'build/pytools'}:{ROOT / 'build/pylib'}")
    r = subprocess.run([sys.executable, str(ROOT / "tools/cave/build_stage_shot.py"), "--check"], capture_output=True,
                       text=True, env=env)
    ok = r.returncode == 0 and "MISMATCH" not in r.stdout
    print(f"[{'OK ' if ok else 'BAD'}] --check build_stage_shot.py: {r.stdout.count(' OK')} OK" +
          ("" if ok else f" | {r.stdout}{r.stderr}"), flush=True)
    if ok:
        return _main_184()

    class _Filter:
        def __init__(self, s):
            self.s = s

        def write(self, t):
            return self.s.write(t.replace("ALLES GRUEN", "1 Builder-Abgleich fehlerhaft (shot)"))

        def flush(self):
            self.s.flush()
    old, sys.stdout = sys.stdout, _Filter(sys.stdout)
    try:
        _main_184()
    finally:
        sys.stdout = old
    return 1


# Stufe 1.88 "Menueseite C5" (angehaengt, private notes, tools/cave/build_stage_c5.py): 1.88 = 1.86 mit CAVEBWA3 statt
# CAVEBWA (Hebel per Menue abschaltbar) + eigener Screen 0x68 hinter C4 (C5DAT/C5F/C5C/HC5F, Tab-Listen TABP/TABK/TABPD/TABKD)
# + Zeile 2 Debug-Seite an/aus (C5T/HC5T, RAM-Byte, nicht gespeichert);
# 1.89 = Rollback Stufe 13.
_L88 = ["CAVEBWA3" if k == "CAVEBWA" else k for k in STAGES["86"][2].split(",")]
assert _L88.count("CAVEBWA3") == 1
STAGES["88"] = ("88_c5_menu", "s88", ",".join(_L88).replace(ver(86), "C5DAT,C5F,C5C,HC5F,C5T,HC5T,TABP,TABK,TABPD,TABKD," + ver(88)),
    "e8440452710121691d59860fc47bff29779eec236fd28951bba340a9464690f7")
STAGES["13r89"] = ("13r_rollback_v1.89", "s13r89", f"{L13},CAVE8B,HS4C,{ver(89)}",
    "702ad9ae4030994cb82bf45933a2e6c58dd86c3ffb8f73550faba78c30d5379b")

# Stufe 1.90 "Menueseite C5 v2" (private notes Abschnitt 8, tools/cave/build_stage_c5b.py): 1.88 ohne Debug-Zeile
# (C5T/HC5T), neue Daten/Gruppe/Blob (C5DAT2, C5GRP, C5C2), CAVEBWA4, "5" in der Reiterleiste von C1..C4 (HC5N1..4) und
# Schalter-Stubs C5G vor den Hooks FXBW, HS2C, HS1M, HS3C, HRDY, HRDB, HTK, HLUP, HCAF, HEOS, AFL1 (-> G*). 1.91 = Rollback.
_R90 = {"CAVEBWA3": "CAVEBWA4", "C5DAT": "C5DAT2,C5GRP,C5G", "C5C": "C5C2,HC5N1,HC5N2,HC5N3,HC5N4", "C5T": None, "HC5T": None,
        "FXBW": "GFXBW", "HS2C": "GHS2C", "HS1M": "GHS1M", "HS3C": "GHS3C", "HRDY": "GHRDY", "HRDB": "GHRDB", "HTK": "GHTK",
        "HLUP": "GHLUP", "HCAF": "GHCAF", "HEOS": "GHEOS", "AFL1": "GAFL"}
_L88b = STAGES["88"][2].replace(ver(88), ver(90)).split(",")
assert all(_L88b.count(k) == 1 for k in _R90), [k for k in _R90 if _L88b.count(k) != 1]
STAGES["90"] = ("90_c5_menu2", "s90", ",".join(_R90.get(k, k) for k in _L88b if _R90.get(k, k) is not None),
    "354676fb2500abb63ad55556ef24923142534ae81b9c534d2ef1de9c011ab003")
STAGES["13r91"] = ("13r_rollback_v1.91", "s13r91", f"{L13},CAVE8B,HS4C,{ver(91)}",
    "b4c09ef58ebee8bde871a91519abd2688952c5061723e67cfcb6287e55541b6c")

# Stufe 1.92 "Brennweite manueller Objektive" (private notes, tools/cave/build_stage_c5c.py): 1.90 mit C5DAT3/C5GRP3/
# C5C3 (Zeile 8 "SR BRENNW", 43er-Raster), HC5M1..4 statt HC5N1..4 und HLVF (Brennweite im Live View). 1.93 = Rollback.
_R92 = {"C5DAT2": "C5DAT3", "C5GRP": "C5GRP3", "C5C2": "C5C3,HLVF", "HC5N1": "HC5M1", "HC5N2": "HC5M2", "HC5N3": "HC5M3",
        "HC5N4": "HC5M4"}
_L90 = STAGES["90"][2].replace(ver(90), ver(92)).split(",")
assert all(_L90.count(k) == 1 for k in _R92), [k for k in _R92 if _L90.count(k) != 1]
STAGES["92"] = ("92_focal_ui", "s92", ",".join(_R92.get(k, k) for k in _L90),
    "410fe89c56a13c3c22f8d3d46ab296563ab5a93c7769c3c064153eb33f876acb")
STAGES["13r93"] = ("13r_rollback_v1.93", "s13r93", f"{L13},CAVE8B,HS4C,{ver(93)}",
    "3b24f9e55226fb28bedc4235c304bf9fab64e9f3451a92a82bb558a1e3427749")

# Stufe 1.94 "LV-Fokusrahmen im Sechstel-Raster" (private notes, tools/cave/build_stage_grid.py): 1.92 + GRIDC/HGRID.
# 1.95 = Rollback.
STAGES["94"] = ("94_af_grid", "s94", STAGES["92"][2].replace(ver(92), ver(94)) + ",GRIDC,HGRID",
    "706c5386ea286425c0dfc60123cb675526e78953769dacbc8a7d4eab94b1b37e")
STAGES["13r95"] = ("13r_rollback_v1.95", "s13r95", f"{L13},CAVE8B,HS4C,{ver(95)}",
    "1423508d72b0fe8f9a1fd5304c0ab358794e29db4a949d0d8a7aed0b52f30aa0")

# Stufe 1.96 "Konfig-Datei MODCFG.INI + Log" (private notes, tools/cave/build_stage_ini.py): 1.94 mit HMENS2+MODC statt
# HMENS (MODC springt danach nach FD3SN3). 1.97 = Rollback.
_L94 = STAGES["94"][2].replace(ver(94), ver(96)).split(",")
assert _L94.count("HMENS") == 1
STAGES["96"] = ("96_ini_log", "s96", ",".join("HMENS2,MODC" if k == "HMENS" else k for k in _L94),
    "9c88646fdbd0c0186271f7a41c33bb63a7c6568d6e80091236ac4e6a8096528f")
STAGES["13r97"] = ("13r_rollback_v1.97", "s13r97", f"{L13},CAVE8B,HS4C,{ver(97)}",
    "effdc11af14259fdb8f2b607e86354ffa90671fa49356e3dddf3a6580b8293b1")

# Stufe 1.98 "Boot-Probe" (private notes, tools/cave/build_stage_boot.py): 1.94 mit FD3SN4 statt FD3SN3 (Firmware Info
# nur Version + Ausloesezaehler, keine Diagnosedateien) + MBOOT/HBOOT (Task nach dem Boot, Logzeile D:\MODLOG). 1.99 = Rollback.
_L94b = STAGES["94"][2].replace(ver(94), ver(98)).split(",")
assert _L94b.count("FD3SN3") == 1
STAGES["98"] = ("98_boot_probe", "s98", ",".join("FD3SN4" if k == "FD3SN3" else k for k in _L94b).replace(ver(98), "MBOOT,HBOOT," + ver(98)),
    "2df0f7dbc1f3585df037b2f677bc5c34faf564e09344312ebc5f3b55e19db9aa")
STAGES["13r99"] = ("13r_rollback_v1.99", "s13r99", f"{L13},CAVE8B,HS4C,{ver(99)}",
    "d46bb0019e4789174de1cf1d8b60581df1d6e16a30456de3196024e7fe16f0c1")

# Builder-Abgleich build_stage_c5.py --check vor dem Lauf; Fehler unterdrueckt "ALLES GRUEN".
# Stufe 2.00 "A" (private notes, tools/cave/build_stage_cfg.py): 1.98 mit MBOOT2 statt MBOOT + MODC2 (MODCFG.INI
# automatisch nach dem Boot von D:, Log D:\MODLOG nur bei LOG=1). 2.01 = Rollback.
STAGES["200"] = ("200_ini_boot", "s200", STAGES["98"][2].replace("MBOOT,", "MODC2,MBOOT2,").replace(ver(98), ver(200)),
                  "cb335d797e83f18bcb690e5cc14aca3497a07f65aba8b7d6cb9fad6d9a53c5ad")
STAGES["13r201"] = ("13r_rollback_v2.01", "s13r201", f"{L13},CAVE8B,HS4C,{ver(201)}",
                     "33ee51cb328a784c567c503ac15d6b68b4bf5d4f6a0f87023ab6534878678cf4")

# Stufe 2.02 Auto-ISO-Mindestzeit (private notes, tools/cave/build_stage_aiso.py): 2.00 + MAISO/HAISO. 2.03 = Rollback.
STAGES["202"] = ("202_auto_iso", "s202", STAGES["200"][2].replace(ver(200), "MAISO,HAISO," + ver(202)),
                  "ada5aee5f0ffb1c6d9e55110f0c4ef6bb6c624ee6a2d9e079c4e2cd6093a1ae0")
STAGES["13r203"] = ("13r_rollback_v2.03", "s13r203", f"{L13},CAVE8B,HS4C,{ver(203)}",
                     "97b66aa57c1b647af92a02e8d517772cd7b4696ed835766a0d4801ebd4644fda")

# Stufe 2.04 Objektivprofile (private notes, tools/cave/build_stage_lens.py): 2.02 mit C5C4/C5DAT4/HLVF2/HC5L1..4
# statt C5C3/C5DAT3/HLVF/HC5M1..4 + MLENS + EXIF-Hooks HLX*. 2.05 = Rollback.
_L204 = [{"C5DAT3": "C5DAT4", "C5C3": "C5C4", "HLVF": "HLVF2", "HC5M1": "HC5L1", "HC5M2": "HC5L2", "HC5M3": "HC5L3",
          "HC5M4": "HC5L4"}.get(k, k) for k in STAGES["202"][2].split(",")]
assert _L204.count("C5C4") == 1 and _L204.count("HLVF2") == 1 and _L204.count("C5DAT4") == 1
STAGES["204"] = ("204_lens_profiles", "s204", ",".join(_L204).replace(ver(202), "MLENS,HLXV,HLXJ,HLXD,HLXP,HLXM," + ver(204)),
                  "5bb296e4ad0dddd264a749bc7b85e656d63de1df45b5d23dd9b030d1710fafdc")
STAGES["13r205"] = ("13r_rollback_v2.05", "s13r205", f"{L13},CAVE8B,HS4C,{ver(205)}",
                     "18b3dc7cce7dca7a884397e13d1fac36cf57f830cd99f6b8f74040008689bf45")

# Stufe 2.06 AUTO-ISO-Dialog zeigt die wirksame Zeit (private notes, tools/cave/build_stage_aisolbl.py): 2.04 +
# MALBL + HALBL. 2.07 = Rollback.
STAGES["206"] = ("206_aiso_label", "s206", STAGES["204"][2].replace(ver(204), "MALBL,HALBL," + ver(206)),
                  "081b2fc991faa589ec58cc470027c922dda253a8a8acbb921e643a6a70623b12")
STAGES["13r207"] = ("13r_rollback_v2.07", "s13r207", f"{L13},CAVE8B,HS4C,{ver(207)}",
                     "4aac3b35fbe3b5edac3e80d24f182e00850d2bb851d1a8c9c9fafc3b9c954b07")

# Stufe 2.08 "ISO 50" (private notes, private notes Variante B): 2.06 + ISOLOW (FUN_026f3128 5 -> 1).
# 2.09 = Rollback.
STAGES["208"] = ("208_iso_low", "s208", STAGES["206"][2].replace(ver(206), "ISOLOW," + ver(208)),
                  "897525b9277da266a0b7210f6410a0818314a2ed37b11132b73b87caaef5cc3d")
STAGES["13r209"] = ("13r_rollback_v2.09", "s13r209", f"{L13},CAVE8B,HS4C,{ver(209)}",
                     "cf06885e54bbe0cd4be02d55b1391bf18243a15c85af5c9698c6a76c5439f624")

# Stufe 2.10 fd3-Lastsenkung (private notes 27, tools/cave/build_stage_ll.py): 2.08 mit FD3CL statt FD3CM, ohne HGF.
# 2.11 = Rollback.
_L208 = STAGES["208"][2].replace(ver(208), ver(210)).split(",")
assert _L208.count("FD3CM") == 1 and _L208.count("HGF") == 1
STAGES["210"] = ("210_fd3_lowload", "s210", ",".join("FD3CL" if k == "FD3CM" else k for k in _L208 if k != "HGF"),
                  "5f47149e222d6965d04351fd9842934713195d260a285719572bfe598242f66a")
STAGES["13r211"] = ("13r_rollback_v2.11", "s13r211", f"{L13},CAVE8B,HS4C,{ver(211)}",
                     "e3fbc3c02992013331bd0292191cece9ed378888273d946bda4b167cd69ce04e")

# Stufe 2.20 "lvdiag" (private notes, tools/cave/build_stage_lvdiag.py): 2.10 mit HLVF3 statt HLVF2 + MLVI + HPER +
# HETA + HETB (LV-Diagnose nur Anzeige, DIAG/DIAGEV aus MODCFG.INI). 2.21 = Rollback.
_L220 = STAGES["210"][2].replace(ver(210), "MLVI,HPER,HETA,HETB," + ver(220)).split(",")
assert _L220.count("HLVF2") == 1
STAGES["220"] = ("220_lvdiag", "s220", ",".join("HLVF3" if k == "HLVF2" else k for k in _L220),
                  "ec1a9d786b61eb30e0be87b347e296436d49c4e5b135a7f227d1fb5d0f45ba2f")
STAGES["13r221"] = ("13r_rollback_v2.21", "s13r221", f"{L13},CAVE8B,HS4C,{ver(221)}",
                     "28ec362ef6a7d9ddfab2035d3f505dfce072479eb09ed074d4aa875724f4101e")

# Stufe 2.22 "lvlog" (private notes, tools/cave/build_stage_lvlog.py): 2.20 mit MLVJ/HLVF4/HPER2/HETA2/HETB2 statt
# MLVI/HLVF3/HPER/HETA/HETB (Log + Flush-Task, kurze Displayzeilen). 2.23 = Rollback.
_R222 = {"MLVI": "MLVJ", "HLVF3": "HLVF4", "HPER": "HPER2", "HETA": "HETA2", "HETB": "HETB2"}
_L222 = [_R222.get(k, k) for k in STAGES["220"][2].replace(ver(220), ver(222)).split(",")]
assert all(_L222.count(v) == 1 for v in _R222.values())
STAGES["222"] = ("222_lvlog", "s222", ",".join(_L222),
                  "bd7a641505fd4d978d2d2252eb3dda29e202040c4e057a32572249dd59c78e3a")
STAGES["13r223"] = ("13r_rollback_v2.23", "s13r223", f"{L13},CAVE8B,HS4C,{ver(223)}",
                     "70ef099571b032286edc4fdfca9181bb35b55eeb9238445efc82a4c623d509f0")

# Stufe 2.24 "lvdiag2" (private notes, tools/cave/build_stage_lvdiag2.py): 2.10 + MLVK + HPER3/HETA3/HETB3 + HFWI
# (Diagnose in RAM, Datei beim Oeffnen von [Firmware Info]; LV-Anzeige wie 2.10). 2.25 = Rollback. (2.22 verworfen.)
STAGES["224"] = ("224_lvdiag2", "s224", STAGES["210"][2].replace(ver(210), "MLVK,HPER3,HETA3,HETB3,HFWI," + ver(224)),
                  "583c6a6ce9d44a72b33a872764a1aafe078380e2fc40664bbb4a9b4f28d615eb")
STAGES["13r225"] = ("13r_rollback_v2.25", "s13r225", f"{L13},CAVE8B,HS4C,{ver(225)}",
                     "0fbc71b3bb3c0888ea4cdca602acdd684d0e77adac6f14633a834075aceafd20")

# Stufe 2.26 "lvinfo" (private notes, tools/cave/build_stage_lvinfo.py): 2.10 mit HLVF5 statt HLVF2 + MLVL +
# HPER4/HETA4/HETB4/HFWI2 (LV-Infozeilen LVPROF/LVWARN/LVFOCUS + Diagnose wie 2.24). 2.27 = Rollback.
_L226 = STAGES["210"][2].replace(ver(210), "MLVL,HPER4,HETA4,HETB4,HFWI2," + ver(226)).split(",")
assert _L226.count("HLVF2") == 1
STAGES["226"] = ("226_lvinfo", "s226", ",".join("HLVF5" if k == "HLVF2" else k for k in _L226),
                  "42534e1fcceb04bc13963771d6e66dbf4b8648ab9a1b730d5040eb39417240e3")
STAGES["13r227"] = ("13r_rollback_v2.27", "s13r227", f"{L13},CAVE8B,HS4C,{ver(227)}",
                     "1a81ddb84957df81acc1e798e994c582efe520097ff7c7613aa89a66a928c00b")

# Stufe 2.28 "lvmeter" (private notes, tools/cave/build_stage_lvmeter.py): 2.10 mit HLVF6 statt HLVF2 + MLVM +
# HPER5/HETA5/HETB5/HFWI3 (= 2.26 + Lichtermessung LICHTER). 2.29 = Rollback.
_L228 = STAGES["210"][2].replace(ver(210), "MLVM,HPER5,HETA5,HETB5,HFWI3," + ver(228)).split(",")
assert _L228.count("HLVF2") == 1
STAGES["228"] = ("228_lvmeter", "s228", ",".join("HLVF6" if k == "HLVF2" else k for k in _L228),
                  "970e1e41e767bc141263c9f9fc22be937691a6712493f8746c282338aed06e6d")
STAGES["13r229"] = ("13r_rollback_v2.29", "s13r229", f"{L13},CAVE8B,HS4C,{ver(229)}",
                     "4886493886561094388fe00cb07e5c830b0974c393cc4860f31df092902b2b3b")

# Stufe 2.30 "c5p2" (private notes, build_stage_c5p2.py + build_stage_lvsw.py): 2.28 mit C5C5/C5DAT5/HC5K1..4,
# MAISO2/MALBL2 und MLVN/HLVF7/HPER6/HETA6/HETB6/HFWI4 (Schalter auf C5 Seite 2, Setting 0x2AD). 2.31 = Rollback.
_R230 = {"C5C4": "C5C5", "C5DAT4": "C5DAT5", **{f"HC5L{_n}": f"HC5K{_n}" for _n in "1234"}, "MAISO": "MAISO2",
         "MALBL": "MALBL2", "MLVM": "MLVN", "HLVF6": "HLVF7", "HPER5": "HPER6", "HETA5": "HETA6", "HETB5": "HETB6",
         "HFWI3": "HFWI4"}
_L230 = [_R230.get(k, k) for k in STAGES["228"][2].replace(ver(228), ver(230)).split(",")]
assert all(_L230.count(v) == 1 for v in _R230.values())
STAGES["230"] = ("230_c5p2", "s230", ",".join(_L230),
                  "eb971968402f4ffe0caead2c22de2a838c2d60082377c6fc7aace6f520a2e2b3")
STAGES["13r231"] = ("13r_rollback_v2.31", "s13r231", f"{L13},CAVE8B,HS4C,{ver(231)}",
                     "8618e9d0ea4b981b9214592995360f4d5a38e15f62d787e44e0d2b0cac12a7b7")

_main_186 = main


def main():
    if "--no-check" in sys.argv:
        return _main_186()
    env = dict(os.environ, PYTHONPATH=f"{ROOT / 'build/pytools'}:{ROOT / 'build/pylib'}")
    r = subprocess.run([sys.executable, str(ROOT / "tools/cave/build_stage_c5.py"), "--check"], capture_output=True,
                       text=True, env=env)
    ok = r.returncode == 0 and "MISMATCH" not in r.stdout
    print(f"[{'OK ' if ok else 'BAD'}] --check build_stage_c5.py: {r.stdout.count(' OK')} OK" +
          ("" if ok else f" | {r.stdout}{r.stderr}"), flush=True)
    r2 = subprocess.run([sys.executable, str(ROOT / "tools/cave/build_stage_c5b.py"), "--check"], capture_output=True,
                        text=True, env=env)
    ok2 = r2.returncode == 0 and "MISMATCH" not in r2.stdout
    print(f"[{'OK ' if ok2 else 'BAD'}] --check build_stage_c5b.py: {r2.stdout.count(' OK')} OK" +
          ("" if ok2 else f" | {r2.stdout}{r2.stderr}"), flush=True)
    r3 = subprocess.run([sys.executable, str(ROOT / "tools/cave/build_stage_c5c.py"), "--check"], capture_output=True,
                        text=True, env=env)
    ok3 = r3.returncode == 0 and "MISMATCH" not in r3.stdout
    print(f"[{'OK ' if ok3 else 'BAD'}] --check build_stage_c5c.py: {r3.stdout.count(' OK')} OK" +
          ("" if ok3 else f" | {r3.stdout}{r3.stderr}"), flush=True)
    r4 = subprocess.run([sys.executable, str(ROOT / "tools/cave/build_stage_grid.py"), "--check"], capture_output=True,
                        text=True, env=env)
    ok4 = r4.returncode == 0 and "MISMATCH" not in r4.stdout
    print(f"[{'OK ' if ok4 else 'BAD'}] --check build_stage_grid.py: {r4.stdout.count(' OK')} OK" +
          ("" if ok4 else f" | {r4.stdout}{r4.stderr}"), flush=True)
    r5 = subprocess.run([sys.executable, str(ROOT / "tools/cave/build_stage_ini.py"), "--check"], capture_output=True,
                        text=True, env=env)
    ok5 = r5.returncode == 0 and "MISMATCH" not in r5.stdout
    print(f"[{'OK ' if ok5 else 'BAD'}] --check build_stage_ini.py: {r5.stdout.count(' OK')} OK" +
          ("" if ok5 else f" | {r5.stdout}{r5.stderr}"), flush=True)
    r6 = subprocess.run([sys.executable, str(ROOT / "tools/cave/build_stage_boot.py"), "--check"], capture_output=True,
                        text=True, env=env)
    ok6 = r6.returncode == 0 and "MISMATCH" not in r6.stdout
    print(f"[{'OK ' if ok6 else 'BAD'}] --check build_stage_boot.py: {r6.stdout.count(' OK')} OK" +
          ("" if ok6 else f" | {r6.stdout}{r6.stderr}"), flush=True)
    r7 = subprocess.run([sys.executable, str(ROOT / "tools/cave/build_stage_cfg.py"), "--check"], capture_output=True,
                        text=True, env=env)
    ok7 = r7.returncode == 0 and "MISMATCH" not in r7.stdout
    print(f"[{'OK ' if ok7 else 'BAD'}] --check build_stage_cfg.py: {r7.stdout.count(' OK')} OK" +
          ("" if ok7 else f" | {r7.stdout}{r7.stderr}"), flush=True)
    r8 = subprocess.run([sys.executable, str(ROOT / "tools/cave/build_stage_aiso.py"), "--check"], capture_output=True,
                        text=True, env=env)
    ok8 = r8.returncode == 0 and "MISMATCH" not in r8.stdout
    print(f"[{'OK ' if ok8 else 'BAD'}] --check build_stage_aiso.py: {r8.stdout.count(' OK')} OK" +
          ("" if ok8 else f" | {r8.stdout}{r8.stderr}"), flush=True)
    r9 = subprocess.run([sys.executable, str(ROOT / "tools/cave/build_stage_lens.py"), "--check"], capture_output=True,
                        text=True, env=env)
    ok9 = r9.returncode == 0 and "MISMATCH" not in r9.stdout
    print(f"[{'OK ' if ok9 else 'BAD'}] --check build_stage_lens.py: {r9.stdout.count(' OK')} OK" +
          ("" if ok9 else f" | {r9.stdout}{r9.stderr}"), flush=True)
    r10 = subprocess.run([sys.executable, str(ROOT / "tools/cave/build_stage_aisolbl.py"), "--check"], capture_output=True,
                         text=True, env=env)
    ok10 = r10.returncode == 0 and "MISMATCH" not in r10.stdout
    print(f"[{'OK ' if ok10 else 'BAD'}] --check build_stage_aisolbl.py: {r10.stdout.count(' OK')} OK" +
          ("" if ok10 else f" | {r10.stdout}{r10.stderr}"), flush=True)
    r11 = subprocess.run([sys.executable, str(ROOT / "tools/cave/build_stage_ll.py"), "--check"], capture_output=True,
                         text=True, env=env)
    ok11 = r11.returncode == 0 and "MISMATCH" not in r11.stdout
    print(f"[{'OK ' if ok11 else 'BAD'}] --check build_stage_ll.py: {r11.stdout.count(' OK')} OK" +
          ("" if ok11 else f" | {r11.stdout}{r11.stderr}"), flush=True)
    ok = ok and ok2 and ok3 and ok4 and ok5 and ok6 and ok7 and ok8 and ok9 and ok10 and ok11
    if ok:
        return _main_186()

    class _Filter:
        def __init__(self, s):
            self.s = s

        def write(self, t):
            return self.s.write(t.replace("ALLES GRUEN", "1 Builder-Abgleich fehlerhaft (c5)"))

        def flush(self):
            self.s.flush()
    old, sys.stdout = sys.stdout, _Filter(sys.stdout)
    try:
        _main_186()
    finally:
        sys.stdout = old
    return 1


# Builder-Abgleich build_stage_lvdiag.py --check (Stufe 2.20) vor dem Lauf; Fehler unterdrueckt "ALLES GRUEN".
_main_220 = main


def main():
    if "--no-check" in sys.argv:
        return _main_220()
    env = dict(os.environ, PYTHONPATH=f"{ROOT / 'build/pytools'}:{ROOT / 'build/pylib'}")
    r = subprocess.run([sys.executable, str(ROOT / "tools/cave/build_stage_lvdiag.py"), "--check"], capture_output=True,
                       text=True, env=env)
    ok = r.returncode == 0 and "MISMATCH" not in r.stdout
    print(f"[{'OK ' if ok else 'BAD'}] --check build_stage_lvdiag.py: {r.stdout.count(' OK')} OK" +
          ("" if ok else f" | {r.stdout}{r.stderr}"), flush=True)
    if ok:
        return _main_220()

    class _Filter:
        def __init__(self, s):
            self.s = s

        def write(self, t):
            return self.s.write(t.replace("ALLES GRUEN", "1 Builder-Abgleich fehlerhaft (lvdiag)"))

        def flush(self):
            self.s.flush()
    old, sys.stdout = sys.stdout, _Filter(sys.stdout)
    try:
        _main_220()
    finally:
        sys.stdout = old
    return 1


# Builder-Abgleich build_stage_lvlog.py --check (Stufe 2.22) vor dem Lauf; Fehler unterdrueckt "ALLES GRUEN".
_main_222 = main


def main():
    if "--no-check" in sys.argv:
        return _main_222()
    env = dict(os.environ, PYTHONPATH=f"{ROOT / 'build/pytools'}:{ROOT / 'build/pylib'}")
    r = subprocess.run([sys.executable, str(ROOT / "tools/cave/build_stage_lvlog.py"), "--check"], capture_output=True,
                       text=True, env=env)
    ok = r.returncode == 0 and "MISMATCH" not in r.stdout
    print(f"[{'OK ' if ok else 'BAD'}] --check build_stage_lvlog.py: {r.stdout.count(' OK')} OK" +
          ("" if ok else f" | {r.stdout}{r.stderr}"), flush=True)
    if ok:
        return _main_222()

    class _Filter:
        def __init__(self, s):
            self.s = s

        def write(self, t):
            return self.s.write(t.replace("ALLES GRUEN", "1 Builder-Abgleich fehlerhaft (lvlog)"))

        def flush(self):
            self.s.flush()
    old, sys.stdout = sys.stdout, _Filter(sys.stdout)
    try:
        _main_222()
    finally:
        sys.stdout = old
    return 1


# Builder-Abgleich build_stage_lvdiag2.py --check (Stufe 2.24) vor dem Lauf; Fehler unterdrueckt "ALLES GRUEN".
_main_224 = main


def main():
    if "--no-check" in sys.argv:
        return _main_224()
    env = dict(os.environ, PYTHONPATH=f"{ROOT / 'build/pytools'}:{ROOT / 'build/pylib'}")
    r = subprocess.run([sys.executable, str(ROOT / "tools/cave/build_stage_lvdiag2.py"), "--check"], capture_output=True,
                       text=True, env=env)
    ok = r.returncode == 0 and "MISMATCH" not in r.stdout
    print(f"[{'OK ' if ok else 'BAD'}] --check build_stage_lvdiag2.py: {r.stdout.count(' OK')} OK" +
          ("" if ok else f" | {r.stdout}{r.stderr}"), flush=True)
    if ok:
        return _main_224()

    class _Filter:
        def __init__(self, s):
            self.s = s

        def write(self, t):
            return self.s.write(t.replace("ALLES GRUEN", "1 Builder-Abgleich fehlerhaft (lvdiag2)"))

        def flush(self):
            self.s.flush()
    old, sys.stdout = sys.stdout, _Filter(sys.stdout)
    try:
        _main_224()
    finally:
        sys.stdout = old
    return 1


# Builder-Abgleich build_stage_lvinfo.py --check (Stufe 2.26) vor dem Lauf; Fehler unterdrueckt "ALLES GRUEN".
_main_226 = main


def main():
    if "--no-check" in sys.argv:
        return _main_226()
    env = dict(os.environ, PYTHONPATH=f"{ROOT / 'build/pytools'}:{ROOT / 'build/pylib'}")
    r = subprocess.run([sys.executable, str(ROOT / "tools/cave/build_stage_lvinfo.py"), "--check"], capture_output=True,
                       text=True, env=env)
    ok = r.returncode == 0 and "MISMATCH" not in r.stdout
    print(f"[{'OK ' if ok else 'BAD'}] --check build_stage_lvinfo.py: {r.stdout.count(' OK')} OK" +
          ("" if ok else f" | {r.stdout}{r.stderr}"), flush=True)
    if ok:
        return _main_226()

    class _Filter:
        def __init__(self, s):
            self.s = s

        def write(self, t):
            return self.s.write(t.replace("ALLES GRUEN", "1 Builder-Abgleich fehlerhaft (lvinfo)"))

        def flush(self):
            self.s.flush()
    old, sys.stdout = sys.stdout, _Filter(sys.stdout)
    try:
        _main_226()
    finally:
        sys.stdout = old
    return 1



# Builder-Abgleich build_stage_lvmeter.py --check (Stufe 2.28) vor dem Lauf; Fehler unterdrueckt "ALLES GRUEN".
_main_228 = main


def main():
    if "--no-check" in sys.argv:
        return _main_228()
    env = dict(os.environ, PYTHONPATH=f"{ROOT / 'build/pytools'}:{ROOT / 'build/pylib'}")
    r = subprocess.run([sys.executable, str(ROOT / "tools/cave/build_stage_lvmeter.py"), "--check"], capture_output=True,
                       text=True, env=env)
    ok = r.returncode == 0 and "MISMATCH" not in r.stdout
    print(f"[{'OK ' if ok else 'BAD'}] --check build_stage_lvmeter.py: {r.stdout.count(' OK')} OK" +
          ("" if ok else f" | {r.stdout}{r.stderr}"), flush=True)
    if ok:
        return _main_228()

    class _Filter:
        def __init__(self, s):
            self.s = s

        def write(self, t):
            return self.s.write(t.replace("ALLES GRUEN", "1 Builder-Abgleich fehlerhaft (lvmeter)"))

        def flush(self):
            self.s.flush()
    old, sys.stdout = sys.stdout, _Filter(sys.stdout)
    try:
        _main_228()
    finally:
        sys.stdout = old
    return 1


# Builder-Abgleich build_stage_c5p2.py / build_stage_lvsw.py --check (Stufe 2.30) vor dem Lauf.
_main_230 = main


def main():
    if "--no-check" in sys.argv:
        return _main_230()
    env = dict(os.environ, PYTHONPATH=f"{ROOT / 'build/pytools'}:{ROOT / 'build/pylib'}")
    ok = True
    for b in ("build_stage_c5p2.py", "build_stage_lvsw.py"):
        r = subprocess.run([sys.executable, str(ROOT / "tools/cave" / b), "--check"], capture_output=True, text=True, env=env)
        k = r.returncode == 0 and "MISMATCH" not in r.stdout
        print(f"[{'OK ' if k else 'BAD'}] --check {b}: {r.stdout.count(' OK')} OK" + ("" if k else f" | {r.stdout}{r.stderr}"),
              flush=True)
        ok &= k
    if ok:
        return _main_230()

    class _Filter:
        def __init__(self, s):
            self.s = s

        def write(self, t):
            return self.s.write(t.replace("ALLES GRUEN", "1 Builder-Abgleich fehlerhaft (2.30)"))

        def flush(self):
            self.s.flush()
    old, sys.stdout = sys.stdout, _Filter(sys.stdout)
    try:
        _main_230()
    finally:
        sys.stdout = old
    return 1


# Stufe 2.32 "lvdiag3" (private notes, tools/cave/build_stage_lvdiag3.py): 2.30 mit MLVO/HLVF8/HPER7/HETA7/HETB7/
# HFWI5 statt MLVN/HLVF7/HPER6/HETA6/HETB6/HFWI4 + HSTI (StoreImage-Hook): Diagnose der Lichtermessung (DIAG=1: Rasterdump je
# Aufnahme, Standbild-Statistik, Flush-Task nach jeder Aufnahme). 2.33 = Rollback.
_R232 = {"MLVN": "MLVO", "HLVF7": "HLVF8", "HPER6": "HPER7", "HETA6": "HETA7", "HETB6": "HETB7", "HFWI4": "HFWI5"}
_L232 = [_R232.get(k, k) for k in STAGES["230"][2].replace(ver(230), "HSTI," + ver(232)).split(",")]
assert all(_L232.count(v) == 1 for v in _R232.values()) and _L232.count("HSTI") == 1
STAGES["232"] = ("232_lvdiag3", "s232", ",".join(_L232),
                  "db44f0633d956f8af6e926cc330d3b4dcecf5fd2c1a3cb5168c2476f797ec739")
STAGES["13r233"] = ("13r_rollback_v2.33", "s13r233", f"{L13},CAVE8B,HS4C,{ver(233)}",
                     "ea413a0b15760b26c3f066c2f38778942e567a4b53f4ee719458ca6bbc9105b3")

# Builder-Abgleich build_stage_lvdiag3.py --check (Stufe 2.32) vor dem Lauf.
_main_232 = main


def main():
    if "--no-check" in sys.argv:
        return _main_232()
    env = dict(os.environ, PYTHONPATH=f"{ROOT / 'build/pytools'}:{ROOT / 'build/pylib'}")
    r = subprocess.run([sys.executable, str(ROOT / "tools/cave/build_stage_lvdiag3.py"), "--check"], capture_output=True,
                       text=True, env=env)
    ok = r.returncode == 0 and "MISMATCH" not in r.stdout
    print(f"[{'OK ' if ok else 'BAD'}] --check build_stage_lvdiag3.py: {r.stdout.count(' OK')} OK" +
          ("" if ok else f" | {r.stdout}{r.stderr}"), flush=True)
    if ok:
        return _main_232()

    class _Filter:
        def __init__(self, s):
            self.s = s

        def write(self, t):
            return self.s.write(t.replace("ALLES GRUEN", "1 Builder-Abgleich fehlerhaft (2.32)"))

        def flush(self):
            self.s.flush()
    old, sys.stdout = sys.stdout, _Filter(sys.stdout)
    try:
        _main_232()
    finally:
        sys.stdout = old
    return 1


# Stufe 2.34 "pkdim" (private notes, tools/cave/build_stage_pkdim.py): 2.30 mit C5C6 statt C5C5 + PKDIM/HPKD
# (Peaking mit dunklem/grauem Grundbild, Schalter C5 Seite 2 Zeile 6). 2.35 = Rollback.
_L234 = ["C5C6" if k == "C5C5" else k for k in STAGES["230"][2].replace(ver(230), "PKDIM,HPKD," + ver(234)).split(",")]
assert _L234.count("C5C6") == 1 and "C5C5" not in _L234
STAGES["234"] = ("234_pkdim", "s234", ",".join(_L234),
                  "48d88d35f0193a0b9292edfe8f3187e1343251bf1f422811f4dcd12e246b4662")
STAGES["13r235"] = ("13r_rollback_v2.35", "s13r235", f"{L13},CAVE8B,HS4C,{ver(235)}",
                     "89bc4c3630d1be462aa36bc052a775a709a051cb248f2515980596e16e6f5881")

# Builder-Abgleich build_stage_pkdim.py --check (Stufe 2.34) vor dem Lauf.
_main_234 = main


def main():
    if "--no-check" in sys.argv:
        return _main_234()
    env = dict(os.environ, PYTHONPATH=f"{ROOT / 'build/pytools'}:{ROOT / 'build/pylib'}")
    r = subprocess.run([sys.executable, str(ROOT / "tools/cave/build_stage_pkdim.py"), "--check"], capture_output=True,
                       text=True, env=env)
    ok = r.returncode == 0 and "MISMATCH" not in r.stdout
    print(f"[{'OK ' if ok else 'BAD'}] --check build_stage_pkdim.py: {r.stdout.count(' OK')} OK" +
          ("" if ok else f" | {r.stdout}{r.stderr}"), flush=True)
    if ok:
        return _main_234()

    class _Filter:
        def __init__(self, s):
            self.s = s

        def write(self, t):
            return self.s.write(t.replace("ALLES GRUEN", "1 Builder-Abgleich fehlerhaft (2.34)"))

        def flush(self):
            self.s.flush()
    old, sys.stdout = sys.stdout, _Filter(sys.stdout)
    try:
        _main_234()
    finally:
        sys.stdout = old
    return 1


# Stufe 2.36 "pkblk" (private notes, tools/cave/build_stage_pkblk.py): 2.30 mit C5C7 statt C5C5 + PKBLK/HPKB
# (blinkendes Fokus-Peaking, Schalter C5 Seite 2 Zeile 6). 2.34 verworfen. 2.37 = Rollback.
_L236 = ["C5C7" if k == "C5C5" else k for k in STAGES["230"][2].replace(ver(230), "PKBLK,HPKB," + ver(236)).split(",")]
assert _L236.count("C5C7") == 1 and "C5C5" not in _L236
STAGES["236"] = ("236_pkblk", "s236", ",".join(_L236),
                  "153c6e9f59bcaea6e369eb603d46afc5bdb024da10a56f5931cc22b89b985962")
STAGES["13r237"] = ("13r_rollback_v2.37", "s13r237", f"{L13},CAVE8B,HS4C,{ver(237)}",
                     "527c9c8725cc775ceb8c404c5e9e7f5c8789412c354292240d05acb9aecb6dbb")

# Builder-Abgleich build_stage_pkblk.py --check (Stufe 2.36) vor dem Lauf.
_main_236 = main


def main():
    if "--no-check" in sys.argv:
        return _main_236()
    env = dict(os.environ, PYTHONPATH=f"{ROOT / 'build/pytools'}:{ROOT / 'build/pylib'}")
    r = subprocess.run([sys.executable, str(ROOT / "tools/cave/build_stage_pkblk.py"), "--check"], capture_output=True,
                       text=True, env=env)
    ok = r.returncode == 0 and "MISMATCH" not in r.stdout
    print(f"[{'OK ' if ok else 'BAD'}] --check build_stage_pkblk.py: {r.stdout.count(' OK')} OK" +
          ("" if ok else f" | {r.stdout}{r.stderr}"), flush=True)
    if ok:
        return _main_236()

    class _Filter:
        def __init__(self, s):
            self.s = s

        def write(self, t):
            return self.s.write(t.replace("ALLES GRUEN", "1 Builder-Abgleich fehlerhaft (2.36)"))

        def flush(self):
            self.s.flush()
    old, sys.stdout = sys.stdout, _Filter(sys.stdout)
    try:
        _main_236()
    finally:
        sys.stdout = old
    return 1


# Stufe 2.46 "en" (tools/cave/build_stage_en.py): 2.30 mit englischen Texten (C5C8/MLENS2/MLVP statt C5C5/MLENS/MLVN),
# Grundlage der oeffentlichen Fassung. 2.47 = Rollback.
_EN = {"C5C5": "C5C8", "MLENS": "MLENS2", "MLVN": "MLVP"}
_L246 = [_EN.get(k, k) for k in STAGES["230"][2].replace(ver(230), ver(246)).split(",")]
assert all(_L246.count(v) == 1 for v in _EN.values()) and not set(_EN) & set(_L246)
STAGES["246"] = ("246_en", "s246", ",".join(_L246),
                  "bbd1836c912929e9b1d7ae7caa2ea161b19983fc5d3a047b237790d4296e3786")
STAGES["13r247"] = ("13r_rollback_v2.47", "s13r247", f"{L13},CAVE8B,HS4C,{ver(247)}",
                     "f175948dd1b0c74deab74a2fa92e7e45d74a05eb95d88454da07492335c2e519")

# Builder-Abgleich build_stage_en.py --check (Stufe 2.46) vor dem Lauf.
_main_246 = main


def main():
    if "--no-check" in sys.argv:
        return _main_246()
    env = dict(os.environ, PYTHONPATH=f"{ROOT / 'build/pytools'}:{ROOT / 'build/pylib'}")
    r = subprocess.run([sys.executable, str(ROOT / "tools/cave/build_stage_en.py"), "--check"], capture_output=True,
                       text=True, env=env)
    ok = r.returncode == 0 and "MISMATCH" not in r.stdout
    print(f"[{'OK ' if ok else 'BAD'}] --check build_stage_en.py: {r.stdout.count(' OK')} OK" +
          ("" if ok else f" | {r.stdout}{r.stderr}"), flush=True)
    if ok:
        return _main_246()

    class _Filter:
        def __init__(self, s):
            self.s = s

        def write(self, t):
            return self.s.write(t.replace("ALLES GRUEN", "1 Builder-Abgleich fehlerhaft (2.46)"))

        def flush(self):
            self.s.flush()
    old, sys.stdout = sys.stdout, _Filter(sys.stdout)
    try:
        _main_246()
    finally:
        sys.stdout = old
    return 1


# Stufe 2.50 "hpfix" (tools/cave/build_stage_hpfix.py, private notes): 2.46 mit HPDC3 statt HPDC2 (Merker "S1-Lupe" im
# op-Hook, op-Zaehlung vor dem Senden). Kein Rollback-Image (Rueckweg = Original 1.12).
_L250 = ["HPDC3" if k == "HPDC2" else k for k in STAGES["246"][2].replace(ver(246), ver(250)).split(",")]
assert _L250.count("HPDC3") == 1 and "HPDC2" not in _L250
STAGES["250"] = ("250_hpfix", "s250", ",".join(_L250),
                 "47e5b4e7d1fe89be367820927390096731981933a7485dc2d8fa6e5a7323fded")

# Builder-Abgleich build_stage_hpfix.py --check (Stufe 2.50) vor dem Lauf.
_main_250 = main


def main():
    if "--no-check" in sys.argv:
        return _main_250()
    env = dict(os.environ, PYTHONPATH=f"{ROOT / 'build/pytools'}:{ROOT / 'build/pylib'}")
    r = subprocess.run([sys.executable, str(ROOT / "tools/cave/build_stage_hpfix.py"), "--check"], capture_output=True,
                       text=True, env=env)
    ok = r.returncode == 0 and "MISMATCH" not in r.stdout
    print(f"[{'OK ' if ok else 'BAD'}] --check build_stage_hpfix.py: {r.stdout.count(' OK')} OK" +
          ("" if ok else f" | {r.stdout}{r.stderr}"), flush=True)
    if ok:
        return _main_250()

    class _Filter:
        def __init__(self, s):
            self.s = s

        def write(self, t):
            return self.s.write(t.replace("ALLES GRUEN", "1 Builder-Abgleich fehlerhaft (2.50)"))

        def flush(self):
            self.s.flush()
    old, sys.stdout = sys.stdout, _Filter(sys.stdout)
    try:
        _main_250()
    finally:
        sys.stdout = old
    return 1
# --- Ende Stufe 2.50 "hpfix" ---














# Stufe 2.76 "public" (tools/cave/build_stage_public276.py, private notes, OEFFENTLICH): 2.50 (2.46 "en" +
# Halbdruck-Fix) + Present-Optimierung FDSO (ohne Messblock) + M-Objektiv (2.56) + Av mit M-Objektiv auch im LV (MLAVP, ohne
# Diagnose/Lab) + langsame Blende je Objektivprofil (SLAPP, MLENS3/MLAP2 wie 2.75 Teil B). Kein Rollback-Image.
_R276 = {"C5C8": "C5C9", "C5DAT5": "C5DAT6", **{f"HC5K{_n}": f"HC5J{_n}" for _n in "1234"}, "MLVP": "MLVQ",
         "HLXV": "HLXV2", "MLENS2": "MLENS3"}
STAGES["276"] = ("276_public", "s276", ",".join([_R276.get(_x, _x) for _x in
                                                STAGES["250"][2].replace(ver(250), ver(276)).split(",")] +
                                               ["FDSO", "HCLUT", "HPGATE", "MLAP2", "HMLR", "HMLG1", "HMLG2", "HMLG3",
                                                "HMAV", "HMAM", "HMVAL", "HMLV", "HMST", "HLXF", "MLAVP", "HAVT", "HAVL",
                                                "HAVP", "HSHOT", "SLAPP", "HSLAP"]),
                 "ed18c10795260b5a23776d547ba0bfa5b75147a4b11b96981e2d615251b8166c")
assert all(STAGES["276"][2].split(",").count(_n) == 1 and _o not in STAGES["276"][2].split(",") for _o, _n in _R276.items())

_main_276 = main


def main():
    if "--no-check" in sys.argv:
        return _main_276()
    env = dict(os.environ, PYTHONPATH=f"{ROOT / 'build/pytools'}:{ROOT / 'build/pylib'}")
    r = subprocess.run([sys.executable, str(ROOT / "tools/cave/build_stage_public276.py"), "--check"], capture_output=True,
                       text=True, env=env)
    ok = r.returncode == 0 and "MISMATCH" not in r.stdout
    print(f"[{'OK ' if ok else 'BAD'}] --check build_stage_public276.py: {r.stdout.count(' OK')} OK" +
          ("" if ok else f" | {r.stdout}{r.stderr}"), flush=True)
    if ok:
        return _main_276()

    class _Filter:
        def __init__(self, s):
            self.s = s

        def write(self, t):
            return self.s.write(t.replace("ALLES GRUEN", "1 Builder-Abgleich fehlerhaft (2.76)"))

        def flush(self):
            self.s.flush()
    old, sys.stdout = sys.stdout, _Filter(sys.stdout)
    try:
        _main_276()
    finally:
        sys.stdout = old
    return 1
# --- Ende Stufe 2.76 "public" ---




















# Stufe 2.87 "public" (tools/cave/build_stage_public287.py, private notes, OEFFENTLICH): 2.76 + Rueckschau-/
# PLAY-Zoom auf die Fokusstelle (RVZ3/HSNAP/HRVZ, RVZP4/HPZE/HPZN/HMNB/HMNT) + Augenerkennung mit Rahmen auf OSD-Ebene 1
# hinter einem Schalter C5 "EYE DETECTION" (LYESP/LYVB8/LYVB0/HLYFD/HEOSL/HEYEG/GAFL1/GLUP5/GCAF5), C5 Seite 1 mit 4
# Schaltern (C5CC/C5DAT9/HC5G1..4/MLVT statt C5C9/C5DAT6/HC5J1..4/MLVQ). Kein Rollback-Image.
_R287 = {"C5C9": "C5CC", "C5DAT6": "C5DAT9", **{f"HC5J{_n}": f"HC5G{_n}" for _n in "1234"}, "MLVQ": "MLVT"}
STAGES["287"] = ("287_public", "s287", ",".join([_R287.get(_x, _x) for _x in
                                                STAGES["276"][2].replace(ver(276), ver(287)).split(",")] +
                                               ["RVZ3", "HSNAP", "HRVZ", "RVZP4", "HPZE", "HPZN", "HMNB", "HMNT", "LYESP",
                                                "LYVB8", "LYVB0", "HLYFD", "HEOSL", "HEYEG", "GAFL1", "GLUP5", "GCAF5"]),
                 "3cc07dc59c6f1efc88205d97923b5e87bb43053c48d0f688023aedcaca775892")
assert all(STAGES["287"][2].split(",").count(_n) == 1 and _o not in STAGES["287"][2].split(",") for _o, _n in _R287.items())

_main_287 = main


def main():
    if "--no-check" in sys.argv:
        return _main_287()
    env = dict(os.environ, PYTHONPATH=f"{ROOT / 'build/pytools'}:{ROOT / 'build/pylib'}")
    r = subprocess.run([sys.executable, str(ROOT / "tools/cave/build_stage_public287.py"), "--check"], capture_output=True,
                       text=True, env=env)
    ok = r.returncode == 0 and "MISMATCH" not in r.stdout
    print(f"[{'OK ' if ok else 'BAD'}] --check build_stage_public287.py: {r.stdout.count(' OK')} OK" +
          ("" if ok else f" | {r.stdout}{r.stderr}"), flush=True)
    if ok:
        return _main_287()

    class _Filter:
        def __init__(self, s):
            self.s = s

        def write(self, t):
            return self.s.write(t.replace("ALLES GRUEN", "1 Builder-Abgleich fehlerhaft (2.87)"))

        def flush(self):
            self.s.flush()
    old, sys.stdout = sys.stdout, _Filter(sys.stdout)
    try:
        _main_287()
    finally:
        sys.stdout = old
    return 1
# --- Ende Stufe 2.87 "public" ---


# Stufe 2.88 "monoicon" (tools/cave/build_stage_mono.py, private notes): 2.87 + HMONO/CAVEMI (Monochrome-Icon
# fuer Deep Tone / B&W-Hebel, nur Anzeige). Kein Rollback-Image.
STAGES["288"] = ("288_monoicon", "s288", STAGES["287"][2].replace(ver(287), "HMONO,CAVEMI," + ver(288)),
                 "f1494359affab9695ee3bd23515c12adb7c2878dd16ce3c677df112cbc0aaeb9")
assert STAGES["288"][2].split(",").count("HMONO") == 1
# --- Ende Stufe 2.88 "monoicon" ---


# Stufe 2.89 "golden" (tools/cave/build_stage_golden.py, private notes): 2.88 + Goldene/Blaue Stunde (GOLD,
# LYESG statt LYESP, C5CD/C5DATA/HC5E1..4/MLVU statt C5CC/C5DAT9/HC5G1..4/MLVT). Kein Rollback-Image.
_R289 = {"LYESP": "LYESG", "C5CC": "C5CD", "C5DAT9": "C5DATA", **{f"HC5G{_n}": f"HC5E{_n}" for _n in "1234"}, "MLVT": "MLVU"}
STAGES["289"] = ("289_golden", "s289", ",".join([_R289.get(_x, _x) for _x in
                                                STAGES["288"][2].replace(ver(288), ver(289)).split(",")] + ["GOLD"]),
                 "e4f6495ab91fcbbd10f4a5756fc3ffadc5fc41cfefbb980c1069000919e4b03d")
assert all(STAGES["289"][2].split(",").count(_n) == 1 and _o not in STAGES["289"][2].split(",") for _o, _n in _R289.items())
# --- Ende Stufe 2.89 "golden" ---


# Stufe 2.90 "golden2" (tools/cave/build_stage_golden.py): 2.89 mit GOLD2 statt GOLD (veraltete GPS-Daten -> Kasten aus).
STAGES["290"] = ("290_golden2", "s290", ",".join(["GOLD2" if _x == "GOLD" else _x for _x in
                                                 STAGES["289"][2].replace(ver(289), ver(290)).split(",")]),
                 "5dd7dba14d98e672680c61a16af695fb65f70844aaa03b799628eaa743b82af2")
assert STAGES["290"][2].split(",").count("GOLD2") == 1 and "GOLD" not in STAGES["290"][2].split(",")
# --- Ende Stufe 2.90 "golden2" ---


# Stufe 2.91 "c5order" (tools/cave/build_stage_c5gold2.py): 2.90 mit C5 Seite 5 Zeile 5 GOLDEN HOUR, Objektivzeile unten.
_R291 = {"C5CD": "C5CE", "C5DATA": "C5DATB", **{f"HC5E{_n}": f"HC5D{_n}" for _n in "1234"}, "MLVU": "MLVV"}
STAGES["291"] = ("291_c5order", "s291", ",".join([_R291.get(_x, _x) for _x in
                                                 STAGES["290"][2].replace(ver(290), ver(291)).split(",")]),
                 "c6828588aea3924462c9f13d0210505696d529084b793f1127f75f86f36323c8")
assert all(STAGES["291"][2].split(",").count(_n) == 1 and _o not in STAGES["291"][2].split(",") for _o, _n in _R291.items())
# --- Ende Stufe 2.91 "c5order" ---


# Stufe 2.92 "c5ui" (tools/cave/build_stage_c5ui.py, private notes): 2.91 mit neu gestalteten Menueseiten C5/C6
# (C5UI/C5DATC/C5F2/HC5U1..4/MLVW statt C5CE/C5DATB/C5F/HC5D1..4/MLVV, C5GRP3 entfaellt). Review private notes GO.
_R292 = {"C5CE": "C5UI", "C5DATB": "C5DATC", "C5F": "C5F2", "MLVV": "MLVW", **{f"HC5D{_n}": f"HC5U{_n}" for _n in "1234"}}
STAGES["292"] = ("292_c5ui", "s292", ",".join([_R292.get(_x, _x) for _x in
                                              STAGES["291"][2].replace(ver(291), ver(292)).split(",") if _x != "C5GRP3"]),
                 "6de2b4561ba76ffc52f65996d1c724441012cf2b7de68290d6b270349833ae2e")
assert all(STAGES["292"][2].split(",").count(_n) == 1 and _o not in STAGES["292"][2].split(",") for _o, _n in _R292.items())
assert "C5GRP3" not in STAGES["292"][2].split(",")
# --- Ende Stufe 2.92 "c5ui" ---


# Entwicklungsnummern x.yy.n (tools/cave/build_stage_devver.py): Body-Testbilder heissen x.yy.n, die
# Versionsfelder bleiben x.yy; FD3SN5 statt FD3SN4 zeigt "Ver:x.yy.n" in [Firmware Info]. Die oeffentliche Fassung ist
# das zuletzt am Body abgenommene x.yy.n-Bild selbst (kein Neubau ohne Nummer).
def dev(base, n, folder, sha=None):
    """Stufe base (z. B. "292") als Entwicklungsbild n: FD3SN4 -> FD3SN5, VDnA/VDnB dazu"""
    pl = [("FD3SN5" if _x == "FD3SN4" else _x) for _x in STAGES[base][2].split(",")]
    assert "FD3SN5" in pl, base
    return (folder, f"s{base}.{n}", ",".join(pl + [f"VD{n}A", f"VD{n}B"]), sha)


# 2.92 (faf4bcd5.., Commit a173592) war ein Testbild (Seitenwechsel beim Eintritt sichtbar); die Stufe 292
# oben ist der korrigierte Stand (9388a96) und nur noch Basis, ohne Ordner in flash/. 2.92.1 = 292 mit Nummer.
STAGES["292.1"] = dev("292", 1, "292_1_c5ui", "2851de33bb74b55a48939f6c7667efb222a5671d2ff57691c167b314b5bb2d20")
# 2.92.2 (tools/cave/build_stage_c5ui2.py, private notes 11): 2.92.1 mit c5_menu4.c -DC5UI_V2 (MENU zur letzten
# Stelle in C5/C6, Reiterziffern fett, Menuehintergrund wie C4); neue Namen, 292/292.1 bleiben bytegleich.
_R2922 = {"C5UI": "C5UJ", "C5DATC": "C5DATD", "MLVW": "MLVX", "VD1A": "VD2A", "VD1B": "VD2B",
          **{f"HC5U{_n}": f"HC5V{_n}" for _n in "1234"}}
STAGES["292.2"] = ("292_2_c5ui", "s292.2", ",".join(_R2922.get(_x, _x) for _x in STAGES["292.1"][2].split(",")), "f06c618c49a0805686bab11f274b63d5ee1b613e5e684b7be6e635530252ece8")
assert all(STAGES["292.2"][2].split(",").count(_n) == 1 and _o not in STAGES["292.2"][2].split(",") for _o, _n in _R2922.items())
# 2.92.3 (tools/cave/build_stage_c5ui3.py, private notes 12): 2.92.2 mit -DC5UI_V3 (C5/C6-Zeile in 0xde mit
# Kennbit 0x80 -> nach Aus/Ein oeffnet MENU Aufnahme 1 ohne geerbte C5-Zeile); neue Namen, 292..292.2 bleiben bytegleich.
_R2923 = {"C5UJ": "C5UK", "C5DATD": "C5DATE", "MLVX": "MLVY", "VD2A": "VD3A", "VD2B": "VD3B",
          **{f"HC5V{_n}": f"HC5W{_n}" for _n in "1234"}}
STAGES["292.3"] = ("292_3_c5ui", "s292.3", ",".join(_R2923.get(_x, _x) for _x in STAGES["292.2"][2].split(",")), "38ecf7403b460b6657cfd4cba200cdd2c1dbcc64ddba30ec18ae2736304df0d9")
assert all(STAGES["292.3"][2].split(",").count(_n) == 1 and _o not in STAGES["292.3"][2].split(",") for _o, _n in _R2923.items())
# 2.92.4 (tools/cave/build_stage_gold3.py, private notes 10): 2.92.3 mit GOLD3 (Golden-Kasten deckend mit Alpha
# 0xFE statt 0xFF: blinkte am Body im 0,5-s-Takt); 292..292.3 bleiben bytegleich.
_R2924 = {"GOLD2": "GOLD3", "VD3A": "VD4A", "VD3B": "VD4B"}
STAGES["292.4"] = ("292_4_gold", "s292.4", ",".join(_R2924.get(_x, _x) for _x in STAGES["292.3"][2].split(",")), "5f24463c5ef395d788f8988ab46d8daf9cd0601d71eb2ea35dc5856d404dd99d")
assert all(STAGES["292.4"][2].split(",").count(_n) == 1 and _o not in STAGES["292.4"][2].split(",") for _o, _n in _R2924.items())
# 3.00 (tools/cave/build_stage_release300.py): oeffentliche Fassung = 2.92.4 mit Version 3.00, Firmware-Info mit FD3SN4
# (ohne Entwicklungsnummer).
_R300 = {"FD3SN5": "FD3SN4", "V292A": "V300A", "V292B": "V300B", "VN292A": "VN300A", "VN292B": "VN300B"}
STAGES["300"] = ("300_release", "s300", ",".join(_R300.get(_x, _x) for _x in STAGES["292.4"][2].split(",")
                                                 if _x not in ("VD4A", "VD4B")), "03574522fc742b3dcdc2a5f068f02025b25ad2e2922e12fad3047f1aa312c0ed")
# 3.00.1 (tools/cave/build_stage_afmode.py, private notes): 3.00 mit LYESH statt LYESG (eigene Augenerkennung +
# gruener Rahmen nur im LV-AF-Feldmodus Gesicht), Entwicklungsnummer .1 (FD3SN5 + VD1A/VD1B, Versionsfelder 3.00).
_R3001 = {"LYESG": "LYESH", "FD3SN4": "FD3SN5"}
STAGES["300.1"] = ("300_1_afmode", "s300.1", ",".join([_R3001.get(_x, _x) for _x in STAGES["300"][2].split(",")]
                                                       + ["VD1A", "VD1B"]), "2cd39a0d1f98afcc7ea3017ac20b72b9202d701d8bf5ebf2b2638267034941e9")
assert all(STAGES["300.1"][2].split(",").count(_n) == 1 and _o not in STAGES["300.1"][2].split(",") for _o, _n in _R3001.items())
# 3.01 (tools/cave/build_stage_release301.py): oeffentliche Fassung = 3.00.1 mit Version 3.01, Firmware-Info mit FD3SN4
# (ohne Entwicklungsnummer).
_R301 = {"FD3SN5": "FD3SN4", "V300A": "V301A", "V300B": "V301B", "VN300A": "VN301A", "VN300B": "VN301B"}
STAGES["301"] = ("301_release", "s301", ",".join(_R301.get(_x, _x) for _x in STAGES["300.1"][2].split(",")
                                                 if _x not in ("VD1A", "VD1B")), "305c3db03c29fe9f608e4a03959460b4b3fdb744f3f30ce128cd58bf12f0051f")
# --- Ende Entwicklungsnummern ---


if __name__ == "__main__":
    raise SystemExit(main())
