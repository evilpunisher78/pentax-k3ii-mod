#!/usr/bin/env python3
"""
build_stage_release301.py - Stufe 3.01 (oeffentliche Fassung): Inhalt wie 3.00.1, Versionsnummer 3.01.
  - Firmware-Info-Zeile wie bisher oeffentlich mit FD3SN4 ("Ver:3.01 <Zaehler>"), ohne Entwicklungsnummer
    (FD3SN5/VD1A/VD1B entfallen)
  - V301A/B, VN301A/B statt V300A/B, VN300A/B
Pruefung: Patchliste == 3.00.1 bis auf genau diese Tausche; Abbild s300.1 und s301 unterscheiden sich nur in den
Versionsfeldern, im Firmware-Info-Blob (FD3SN5 -> FD3SN4) und im Ausgleichswort.

  PYTHONPATH=build/pytools:build/pylib python3 tools/cave/build_stage_release301.py [--entries|--check]
"""
import argparse, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT / "tools/cave"))
sys.path.insert(0, str(ROOT / "tools"))

ROM = 0x02000000
BASE, NEW, VER = "300.1", "301", 301
REPL = {"FD3SN5": "FD3SN4", "V300A": f"V{VER}A", "V300B": f"V{VER}B", "VN300A": f"VN{VER}A", "VN300B": f"VN{VER}B"}
DROP = {"VD1A", "VD1B"}


def versions():
    mj, mn = divmod(VER, 100)
    asc = f"{mj}.{mn:02d}".encode()
    d = "oeffentliche Fassung = 3.00.1 (Augenerkennung + gruener Rahmen nur im LV-AF-Feldmodus Gesicht)"
    return {f"VN{VER}A": (0x0200011C, b"\x0c\x01", bytes([mn, mj]), f"Binaeres Versionsfeld KopieA: {asc.decode()} ({d})"),
            f"VN{VER}B": (0x0202001C, b"\x0c\x01", bytes([mn, mj]), f"Binaeres Versionsfeld KopieB: {asc.decode()}"),
            f"V{VER}A": (0x02000164, b"1.12", asc, f"ASCII KopieA: Menue 'Ver:{asc.decode()}'"),
            f"V{VER}B": (0x02020064, b"1.12", asc, f"ASCII KopieB: {asc.decode()}")}


def patch_list(stages):
    return [REPL.get(k, k) for k in stages[BASE][2].split(",") if k not in DROP]


def selftest():
    import build_all
    from apply_patch import PATCHES, check_groups
    out = []
    pl = patch_list(build_all.STAGES)
    assert build_all.STAGES[NEW][2].split(",") == pl, "STAGES['301'] != 3.00.1 mit Versions-/Info-Tausch"
    err = check_groups(pl)
    assert not err, err
    assert not any(k.startswith("VD") for k in pl) and "FD3SN5" not in pl and "FD3SN4" in pl
    out.append(f"Patchliste 3.01 ({len(pl)}) == 3.00.1 mit {REPL}, ohne {sorted(DROP)}; check_groups ok")
    a = ROOT / "build/fwdc230b_dec_s300.1.bin"
    b = ROOT / "build/fwdc230b_dec_s301.bin"
    if a.exists() and b.exists():
        da, db = a.read_bytes(), b.read_bytes()
        allowed = set()
        for k in ("FD3SN4", "FD3SN5", "VD1A", "VD1B", "V300A", "V300B", "VN300A", "VN300B", *versions()):
            ad, _, nb = PATCHES[k][:3]
            allowed |= set(range(ad - ROM, ad - ROM + max(len(nb), len(PATCHES[k][1]))))
        allowed |= set(range(0x1F0, 0x1F4))                                     # Ausgleichswort
        diff = [i for i in range(len(da)) if da[i] != db[i]]
        assert all(i in allowed for i in diff), [hex(ROM + i) for i in diff if i not in allowed][:8]
        assert db[0x164:0x16E] == b"3.01      " and db[0x11C:0x11E] == b"\x01\x03"
        out.append(f"Abbild s300.1 -> s301: {len(diff)} Byte anders, alle in Versionsfeldern/Info-Blob/Ausgleichswort; "
                   f"'Version 3.01' ohne Entwicklungsnummer")
    return "\n".join(out)


def main():
    ap = argparse.ArgumentParser()
    for o in ("--entries", "--check"):
        ap.add_argument(o, action="store_true")
    a = ap.parse_args()
    if a.entries:
        for k, (addr, orig, new, desc) in versions().items():
            print(f'    "{k}": (0x{addr:08X}, {orig!r}, {new!r},\n             "{desc}"),')
        return 0
    if a.check:
        from apply_patch import PATCHES
        bad = 0
        for k, v in versions().items():
            p = PATCHES.get(k)
            ok = p is not None and tuple(p[:3]) == tuple(v[:3])
            print(f"{k:8} {'OK' if ok else 'MISMATCH'}")
            bad += not ok
        return 1 if bad else 0
    print(selftest())
    print("Selbsttests 3.01 OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
