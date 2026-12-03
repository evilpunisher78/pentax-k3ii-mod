#!/usr/bin/env python3
"""
build_stage_devver.py - Entwicklungsnummern x.yy.n fuer Testbilder (die Hauptnummer
steigt nur je Release). Die Versionsfelder bleiben x.yy (Binaerfeld 0x11C fuer den Updater, 4 ASCII-Ziffern @0x164 fuer die
Firmware-Info). Die Nummer n steht als ".n" im ROM-Versionstext direkt hinter den 4 Ziffern (0x02000168, im Original
Leerzeichen: "Version 1.12      ") und wird von der eigenen Firmware-Info-Zeile angehaengt: "Ver:2.92.1 <Zaehler>".

  FD3SN5   0x02AE0000  hp_file.c wie FD3SN4 + -DHP_DEVVER (haengt '.'/Ziffern ab 0x02000168 an, hoechstens 4 Zeichen)
  VDnA/B   0x02000168 / 0x02020068  ".n" statt Leerzeichen (n = 1..99)

Ohne VDnA/B zeigt FD3SN5 genau dasselbe wie FD3SN4 (Leerzeichen brechen ab).

  PYTHONPATH=build/pytools:build/pylib python3 tools/cave/build_stage_devver.py [--entries N|--check N]
"""
import argparse, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT / "tools/cave"))
sys.path.insert(0, str(ROOT / "tools"))
import build_stage12                            # noqa: E402,F401  (Importreihenfolge wie die anderen Builder)
import build_stage_boot as BO                   # noqa: E402

ROM = 0x02000000
TXT_A, TXT_B = 0x02000168, 0x02020068
SET_TEXT, CAM_MGR = 0x0270B4BC, 0x024FBFE0
DESC_SN5 = ("C-Blob (zig, tools/hp/hp_file.c -DHP_POLL -DHP_SHOTCNT -DHP_NOFILES -DHP_DEVVER): wie FD3SN4, Firmware-Info-"
            "Zeile haengt die Entwicklungsnummer '.n' aus dem ROM-Versionstext (0x02000168) an: 'Ver:2.92.1 <Zaehler>'")


def build_sn5():
    return BO.build_sn4(True, ("-DHP_DEVVER=1",))


def dev_entries(n):
    assert 1 <= n <= 99
    s = f".{n}".encode()
    return {f"VD{n}A": (TXT_A, b" " * len(s), s, f"Entwicklungsnummer KopieA: Versionstext 'Version x.yy.{n}' (FD3SN5 zeigt "
                                                  f"'Ver:x.yy.{n}')"),
            f"VD{n}B": (TXT_B, b" " * len(s), s, f"Entwicklungsnummer KopieB: .{n}")}


def entries(n=None):
    code, _ = build_sn5()
    e = {"FD3SN5": (BO.HPF, b"\xff" * len(code), code, DESC_SN5)}
    if n:
        e.update(dev_entries(n))
    return e


def emu_line(code, sym, rom_text):
    """hpf_mline(widget, "Ver:2.92") im Emulator, ROM-Versionstext rom_text @0x0200015c; Rueckgabe: Text an set_text"""
    from unicorn import Uc, UC_ARCH_ARM, UC_MODE_ARM, UC_HOOK_CODE
    from unicorn.arm_const import UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_SP, UC_ARM_REG_LR, UC_ARM_REG_PC
    mu = Uc(UC_ARCH_ARM, UC_MODE_ARM)
    mu.mem_map(ROM, 0x1000)
    mu.mem_write(0x0200015C, rom_text)
    mu.mem_map(BO.HPF & ~0xFFF, (len(code) + 0x1FFF) & ~0xFFF)
    mu.mem_write(BO.HPF, code)
    for a in (SET_TEXT, CAM_MGR):
        mu.mem_map(a & ~0xFFF, 0x1000)
        mu.mem_write(a, bytes.fromhex("1eff2fe1"))              # bx lr
    mu.mem_map(0x40000000, 0x100000)
    mgr, cnt = 0x40001000, 0x40002000
    mu.mem_write(mgr + 0x40, cnt.to_bytes(4, "little"))
    mu.mem_write(cnt, (123456).to_bytes(4, "little"))
    mu.mem_write(0x40003000, b"Ver:2.92\0")
    got = {}

    def hook(u, addr, size, _):
        if addr == CAM_MGR:
            u.reg_write(UC_ARM_REG_R0, mgr)
        elif addr == SET_TEXT:
            p = u.reg_read(UC_ARM_REG_R1)
            got["t"] = bytes(u.mem_read(p, 40)).split(b"\0")[0].decode()
    mu.hook_add(UC_HOOK_CODE, hook)
    mu.reg_write(UC_ARM_REG_R0, 0x40004000)
    mu.reg_write(UC_ARM_REG_R1, 0x40003000)
    mu.reg_write(UC_ARM_REG_SP, 0x400F0000)
    mu.reg_write(UC_ARM_REG_LR, 0x40000000)
    mu.emu_start(sym["hpf_mline"], 0x40000000, count=200000)
    assert mu.reg_read(UC_ARM_REG_PC) == 0x40000000, "hpf_mline kehrt nicht zurueck"
    return got.get("t")


def selftest():
    from apply_patch import PATCHES
    out = []
    sn4 = BO.build_sn4(True)[0]
    assert sn4 == PATCHES["FD3SN4"][2], "FD3SN4 weicht vom Neubau ab"
    code, sym = build_sn5()
    assert len(code) <= BO.HPF_SLOT, len(code)
    b = BO.H.audit(code, BO.HPF, sym["__hpf_code_end"], {BO.SH.CAM_MGR, BO.SH.SET_TEXT}, name="FD3SN5")
    out.append(f"FD3SN4 bytegleich zum Neubau; FD3SN5 {len(code)} B (FD3SN4 {len(sn4)} B, Slot {BO.HPF_SLOT} B), "
               f"Audit {b['insn']} Befehle, externe Ziele nur Zaehler-Singleton + set_text")
    s4 = BO.build_sn4(True)[1]
    base = b"Version 2.92      \0\0"
    cases = [(base, "Ver:2.92 123456"),
             (b"Version 2.92.1    \0\0", "Ver:2.92.1 123456"),
             (b"Version 2.92.12   \0\0", "Ver:2.92.12 123456"),
             (b"Version 2.92.1234567\0", "Ver:2.92.123 123456"),   # hoechstens 4 Zeichen
             (b"Version 2.92x1    \0\0", "Ver:2.92 123456")]
    for rom, want in cases:
        g = emu_line(code, sym, rom)
        assert g == want, (rom, g, want)
    g4 = emu_line(sn4, s4, b"Version 2.92.1    \0\0")
    assert g4 == "Ver:2.92 123456", g4
    out.append("Emulator hpf_mline: " + "; ".join(f"'{w}'" for _, w in cases) + f"; FD3SN4 ignoriert '.1' ('{g4}')")
    for n in (1, 9, 10, 99):
        for k, (a, o, nb, _) in dev_entries(n).items():
            assert a in (TXT_A, TXT_B) and o == b" " * len(nb) and len(nb) <= 3
    dec = (ROOT / "build/fwdc230b_dec.bin").read_bytes()
    assert dec[0x164:0x16E] == b"1.12      " and dec[0x20064:0x2006E] == b"1.12      ", "ROM-Versionstext 1.12"
    out.append("Original: 'Version 1.12' + 6 Leerzeichen in beiden Kopien (Platz fuer '.n' bis '.99')")
    return "\n".join(out)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--entries", type=int, metavar="N")
    ap.add_argument("--check", type=int, metavar="N")
    a = ap.parse_args()
    if a.entries:
        for k, (addr, orig, new, desc) in entries(a.entries).items():
            print(f'    "{k}": (0x{addr:08X}, {orig!r}, {new!r},\n             "{desc}"),')
        return 0
    if a.check:
        from apply_patch import PATCHES
        bad = 0
        for k, v in entries(a.check).items():
            p = PATCHES.get(k)
            ok = p is not None and tuple(p[:3]) == tuple(v[:3])
            print(f"{k:8} {'OK' if ok else 'MISMATCH'}")
            bad += not ok
        return 1 if bad else 0
    print(selftest())
    print("Selbsttests Entwicklungsnummer OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
