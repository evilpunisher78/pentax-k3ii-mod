#!/usr/bin/env python3
"""
build_stage_shot.py — Stufe 1.86 (Rueckweg 1.87): 1.84 + Ausloesezaehler in der Menuezeile [Firmware Info].
Notiz: notes/stage_shotcnt.md.

  FD3SN3  C-Blob 0x02AE0000 (tools/hp/hp_file.c mit -DHP_POLL -DHP_SHOTCNT), ersetzt FD3SN2 im selben Slot, Hook HMENS
          unveraendert. Zeile "Ver:1.86 123456" (Firmware-Text + ' ' + Zaehler dezimal ohne fuehrende Nullen, '?' wenn
          ein Zeiger nicht plausibel ist). Diagnosedateien (hpf_step) wie 1.80.
          Zaehler = **(FUN_024fbfe0() + 0x40) wie FUN_026fd234 (notes/stage_shotcnt.md).

  PYTHONPATH=build/pytools:build/pylib python3 tools/cave/build_stage_shot.py [--entries|--check]
Image 86 = Stufe 84 mit FD3SN3 statt FD3SN2, Version 1.86; 13r87 = Stufe 13 mit 1.87.
"""
import argparse, struct, sys, tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT / "tools/cave"))
sys.path.insert(0, str(ROOT / "tools"))
import build_stage_hpdiag as H                  # noqa: E402

F, e2 = H.F, H.e2
HP_DIR = H.HP_DIR
FADDR, FSLOT = H.FD3SN_ADDR, H.FD3SN_SLOT
CAM_MGR, SET_TEXT = 0x024FBFE0, 0x0270B4BC
VERSIONS = {86: "1.84 + Ausloesezaehler in der Menuezeile Firmware-Info (FD3SN3)",
            87: "Rollback 13r nach Stufe 1.86"}
DESC_FD3SN3 = ("C-Blob 1.86 (zig, tools/hp/hp_file.c -DHP_POLL -DHP_SHOTCNT): wie FD3SN2 (Diagnosedateien unveraendert), "
               "Menuezeile aber 'Ver:1.86 <Ausloesezaehler>' = **(FUN_024fbfe0()+0x40) wie FUN_026fd234, '?' bei "
               "unplausiblem Zeiger; Einsprung 0x02AE0000 (HMENS); ersetzt FD3SN2")


def build_file(shot=True):
    elf = Path(tempfile.mkdtemp()) / "fd3sn3.elf"
    defs = ["-DHP_POLL=1"] + (["-DHP_SHOTCNT=1"] if shot else [])
    e2.zig("cc", *F.CFLAGS, *H.file_defines(), *defs, "-I", str(F.FD3_DIR), "-I", str(HP_DIR), str(HP_DIR / "hp_file.c"),
           "-o", str(elf), "-T", str(HP_DIR / "hp_file.ld"), "-Wl,--gc-sections", "-Wl,--entry=hpf_entry", capture=True)
    code, sym = H._text(elf.read_bytes(), FADDR)
    assert sym["hpf_entry"] == FADDR and len(code) <= FSLOT, (hex(sym["hpf_entry"]), len(code))
    return code, sym


def version_entries():
    out = {}
    for n, d in VERSIONS.items():
        out[f"VN{n}A"] = (0x0200011C, b"\x0c", bytes([n]), f"Binaeres Versionsfeld KopieA: 1.{n} ({d})")
        out[f"VN{n}B"] = (0x0202001C, b"\x0c", bytes([n]), f"Binaeres Versionsfeld KopieB: 1.{n}")
        out[f"V{n}A"] = (0x02000166, b"12", str(n).encode(), f"ASCII KopieA: Menue 'Ver:1.{n}'")
        out[f"V{n}B"] = (0x02020066, b"12", str(n).encode(), f"ASCII KopieB: 1.{n}")
    return out


def entries(code):
    e = {"FD3SN3": (FADDR, b"\xff" * len(code), code, DESC_FD3SN3)}
    e.update(version_entries())
    return e


# ---------------------------------------------------------------------------
# Selbsttests
# ---------------------------------------------------------------------------
def selftest_regress():
    """Ohne -DHP_SHOTCNT muss bytegenau FD3SN2 (1.80/1.84) entstehen: der Schalter beruehrt nichts anderes."""
    from apply_patch import PATCHES
    code, _ = build_file(shot=False)
    assert code == PATCHES["FD3SN2"][2], "Build ohne HP_SHOTCNT != FD3SN2"
    return f"Regression: ohne HP_SHOTCNT bytegleich FD3SN2 ({len(code)} B)"


def emu_text(code, sym, mgr_ret, mem, txt=b"Ver:1.86"):
    """hpf_shot_text(widget, txt) im Unicorn; fw_cam_mgr liefert mgr_ret, mem = {addr: u32}. -> (Text, Aufrufe)."""
    from unicorn import Uc, UC_ARCH_ARM, UC_MODE_ARM, UC_HOOK_CODE, UC_HOOK_MEM_READ
    from unicorn.arm_const import UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_SP, UC_ARM_REG_LR, UC_ARM_REG_PC
    fn = sym["hpf_shot_text"]
    uc = Uc(UC_ARCH_ARM, UC_MODE_ARM)
    uc.mem_map(0x02000000, 0x01000000)                      # ROM (Blob + Stub-Adressen)
    uc.mem_map(0x40000000, 0x00100000)                      # RAM-Fenster fuer mgr/Zaehler
    uc.mem_map(0x40F00000, 0x00010000)                      # Stack
    uc.mem_write(FADDR, code)
    for a in (CAM_MGR, SET_TEXT):                           # Stubs: bx lr
        uc.mem_write(a, bytes.fromhex("1eff2fe1"))
    RET = 0x02FFFFF0
    uc.mem_write(RET, bytes.fromhex("feffffea"))
    for a, v in mem.items():
        uc.mem_write(a, struct.pack("<I", v))
    TXT, WID, SP = 0x40F08000, 0x1234ABCD, 0x40F0F000
    uc.mem_write(TXT, txt + b"\0")
    out = {"text": None, "mgr": 0, "reads": []}
    lo, hi = 0x40000000, 0x40100000

    def on_code(u, a, s, _):
        if a == CAM_MGR:
            out["mgr"] += 1
            u.reg_write(UC_ARM_REG_R0, mgr_ret)
        elif a == SET_TEXT:
            assert u.reg_read(UC_ARM_REG_R0) == WID
            p = u.reg_read(UC_ARM_REG_R1)
            out["text"] = bytes(u.mem_read(p, 40)).split(b"\0")[0]
    uc.hook_add(UC_HOOK_CODE, on_code, begin=CAM_MGR, end=CAM_MGR)
    uc.hook_add(UC_HOOK_CODE, on_code, begin=SET_TEXT, end=SET_TEXT)
    uc.hook_add(UC_HOOK_MEM_READ, lambda u, acc, a, n, v, d: out["reads"].append(a) if lo <= a < hi else None)
    uc.reg_write(UC_ARM_REG_R0, WID)
    uc.reg_write(UC_ARM_REG_R1, TXT)
    uc.reg_write(UC_ARM_REG_SP, SP)
    uc.reg_write(UC_ARM_REG_LR, RET)
    uc.emu_start(fn | (fn & 1), RET, count=200_000)
    assert uc.reg_read(UC_ARM_REG_PC) == RET and uc.reg_read(UC_ARM_REG_SP) == SP, "Ruecksprung/sp"
    return out


def selftest_text(code, sym):
    assert "hpf_shot_text" in sym, "Symbol hpf_shot_text fehlt"
    M, P = 0x40001000, 0x40002000
    n = 0
    for v in (0, 1, 9, 10, 99, 100, 12345, 99999, 100000, 123456, 999999, 1000000, 4294967295):
        o = emu_text(code, sym, M, {M + 0x40: P, P: v})
        assert o["text"] == b"Ver:1.86 " + str(v).encode(), (v, o["text"])
        assert o["mgr"] == 1 and set(o["reads"]) <= {M + 0x40, P, 0x40F08000}, o
        n += 1
    bad_mgr = (0, 0x40001002, 0x02000000, 0xC0000000, 0xFFFFFFFC)
    for m in bad_mgr:                                       # mgr unplausibel -> '?' und kein Lesezugriff
        o = emu_text(code, sym, m, {})
        assert o["text"] == b"Ver:1.86 ?" and not [a for a in o["reads"] if a < 0x40F00000], (hex(m), o)
        n += 1
    for p in (0, 0x40002001, 0x01000000, 0xC0000004):     # Zaehlerzeiger unplausibel -> '?'
        o = emu_text(code, sym, M, {M + 0x40: p})
        assert o["text"] == b"Ver:1.86 ?" and o["reads"].count(M + 0x40) == 1, (hex(p), o)
        n += 1
    o = emu_text(code, sym, M, {M + 0x40: P, P: 42}, txt=b"ABCDEFGHIJKLMNOP")      # Kopie auf 12 Zeichen begrenzt
    assert o["text"] == b"ABCDEFGHIJKL 42", o["text"]
    return f"hpf_shot_text: {n + 1} Faelle OK (Zahlen 0..2^32-1, unplausible Zeiger -> '?', Textlaenge <= 12)"


def selftest_fw():
    """Annahmen ueber die Firmware im Basisimage (1.12) bytegenau."""
    d = (ROOT / "build/fwdc230b_dec.bin").read_bytes()
    w = lambda a: d[a - 0x02000000:a - 0x02000000 + 4]
    # FUN_026fd234: push {r3,lr}; bl 024fbfe0; mov r1,sp; bl 024fc450; mov r0,sp; bl 027dadb0; pop {r3,pc}
    assert d[0x6fd234:0x6fd250].hex() == "08402de968fbf7eb0d10a0e182fcf7eb0d00a0e1d87603eb0880bde8", "FUN_026fd234"
    # FUN_024fc450: r2=[r0,#0x40]; r2=[r2]; [r1]=r2 (Inhalt pruefen statt annehmen)
    from capstone import Cs, CS_ARCH_ARM, CS_MODE_ARM
    ins = [f"{i.mnemonic} {i.op_str}" for i in Cs(CS_ARCH_ARM, CS_MODE_ARM).disasm(d[0x4fc450:0x4fc460], 0x024fc450)]
    assert any("#0x40]" in s and s.startswith("ldr") for s in ins), ins
    # FUN_027dadb0: ldr r0,[r0]; bx lr
    assert w(0x027DADB0) + w(0x027DADB4) == bytes.fromhex("000090e5") + bytes.fromhex("1eff2fe1"), "FUN_027dadb0"
    # Slot hinter FD3SN2 bis Slot-Ende frei (im Basisimage alles 0xFF)
    assert d[FADDR - 0x02000000:FADDR - 0x02000000 + FSLOT] == b"\xff" * FSLOT
    return "Firmware: FUN_026fd234/024fc450/027dadb0 wie angenommen, Slot im Basisimage frei; " + " | ".join(ins)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--entries", action="store_true")
    ap.add_argument("--check", action="store_true")
    a = ap.parse_args()
    code, sym = build_file()
    res = entries(code)
    if a.entries:
        for k, (addr, orig, new, desc) in res.items():
            o = f'b"\\xff"*{len(orig)}' if orig == b"\xff" * len(orig) and len(orig) > 1 else repr(orig)
            n = f'bytes.fromhex("{new.hex()}")' if len(new) > 2 else repr(new)
            print(f'    "{k}": (0x{addr:08X}, {o}, {n},\n             "{desc}"),')
        return 0
    if a.check:
        from apply_patch import PATCHES
        bad = 0
        for k, v in res.items():
            p = PATCHES.get(k)
            ok = p is not None and tuple(p[:3]) == tuple(v[:3])
            print(f"{k:8} {'OK' if ok else 'MISMATCH'}")
            bad += not ok
        return 1 if bad else 0
    print(selftest_fw())
    print(selftest_regress())
    print(selftest_text(code, sym))
    print(f"FD3SN3: {len(code)} B @0x{FADDR:08X} (Slot {FSLOT} B), hpf_shot_text @0x{sym['hpf_shot_text']:08X}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
