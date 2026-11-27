#!/usr/bin/env python3
"""
build_stage_grid.py — Stufe 1.94 (Rueckweg 1.95): 1.92 + LV-Fokusrahmen im Sechstel-Raster.
Notiz: notes/stage_grid.md.

  GRIDC  0x02AF2200  Cave (ARM, keystone): ersetzt die Schrittlogik (+-8 px) von FUN_02317990 (Editor des
                     LV-Kontrast-AF-Rahmens, Zustand 2) durch "naechster Rasterwert in Tastenrichtung".
  HGRID  0x023179EC  'cmp r8,#0xb' -> 'b GRIDC'. Der Sprungverteiler 0x023179f0..0x02317ad0 wird damit tot;
                     Ruecksprung 0x02317ad4 (Vergleich alt/neu, Speichern FUN_026f70b8, Meldung vt+0x144 original).

Raster (linke obere Ecke des 0x30-Rahmens, relativ zum Bewegungsbereich xmin=(W-0x240)/2, ymin=(H-0x140)/2):
  x: 24, 144, 264, 384, 504   -> Rahmenmitte W/2 + {-240,-120,0,120,240}; bei W=720 = 1/6, 1/3, 1/2, 2/3, 5/6
  y:  0,  56, 136, 216, 272   -> Rahmenmitte H/2 + {-136,-80,0,80,136}; bei H=480 = Anschlag, 1/3, 1/2, 2/3, Anschlag
Alle Werte liegen in den Originalgrenzen (x 0..528, y 0..272 relativ).

  PYTHONPATH=build/pytools:build/pylib python3 tools/cave/build_stage_grid.py [--entries|--check]
"""
import argparse, struct, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT / "tools/cave"))
sys.path.insert(0, str(ROOT / "tools"))
import build_stage12 as s12                     # noqa: E402
import build_stage_c5 as C5                     # noqa: E402

ROM, DEC, rom = C5.ROM, C5.DEC, C5.rom
GRID_ADDR, GRID_SLOT = 0x02AF2200, 0x100
FN, FN_END = 0x02317990, 0x02317B40
HOOK, BACK = 0x023179EC, 0x02317AD4
XTAB = [24, 144, 264, 384, 504]
YTAB = [0, 56, 136, 216, 272]
XMAX, YMAX = 0x240 - 0x30, 0x140 - 0x30
# Richtung (r8) -> Bits: 1 = y-, 2 = y+, 4 = x-, 8 = x+ (wie die Faelle 1..8 des Originals)
DIRBITS = [0, 1, 2, 4, 8, 5, 9, 6, 10]
VERSIONS = {94: "1.92 + LV-Fokusrahmen im Sechstel-Raster (Drittel/Mitte)",
            95: "Rollback 13r nach Stufe 1.94"}
DESC_GRIDC = ("Cave LV-Fokusrahmen-Raster (FUN_02317990, Hook 0x023179ec): Richtung 1..8 -> naechster Rasterwert "
              "(x rel. 24/144/264/384/504, y rel. 0/56/136/216/272) statt +-8 px; 9 = Mitte, 10 = erzwungenes Senden "
              "(r7=1), sonst nichts; Ruecksprung 0x02317ad4")
DESC_HGRID = "FUN_02317990: 'cmp r8,#0xb' -> 'b GRIDC' (Schrittlogik des LV-Kontrast-AF-Rahmens im Cave)"


def tab(vals):
    return ", ".join(str(v) for v in vals) + ", 0xffff"


def src():
    return f"""
grid:
    cmp   r8, #10
    moveq r7, #1                @ Fall 10: Senden erzwingen
    bhs   out                   @ >= 10: keine Bewegung
    cmp   r8, #9
    beq   center
    adr   r9, dirtab
    ldrb  r10, [r9, r8]         @ Bit0 y-, Bit1 y+, Bit2 x-, Bit3 x+
    sub   r3, r1, r2            @ y relativ zu ymin
    adr   r9, ytab
    bl    step
    add   r3, r3, r2
    strh  r3, [r4, #4]
    mov   r10, r10, lsr #2
    sub   r3, r0, r5            @ x relativ zu xmin
    adr   r9, xtab
    bl    step
    add   r3, r3, r5
    strh  r3, [r4, #6]
out:
    b     {BACK:#x}
center:
    add   r3, r2, #0x88
    strh  r3, [r4, #4]
    add   r3, r5, #0x108
    strh  r3, [r4, #6]
    b     out
step:                           @ r3 = rel (signed), r9 = Tabelle auf/ab, r10 Bit0 minus / Bit1 plus; r12 Temp
    tst   r10, #3
    bxeq  lr
    tst   r10, #1
    addne r9, r9, #12           @ absteigende Tabelle
next:
    ldrsh r12, [r9], #2
    cmn   r12, #1
    bxeq  lr                    @ Ende: kein Rasterwert in dieser Richtung -> unveraendert
    tst   r10, #1
    beq   plus
    cmp   r12, r3
    bge   next
    b     take
plus:
    cmp   r12, r3
    ble   next
take:
    mov   r3, r12
    bx    lr
ytab:
    .hword {tab(YTAB)}
    .hword {tab(YTAB[::-1])}
xtab:
    .hword {tab(XTAB)}
    .hword {tab(XTAB[::-1])}
dirtab:
    .byte {", ".join(str(b) for b in DIRBITS)}
    .balign 4
"""


def version_entries():
    out = {}
    for n, d in VERSIONS.items():
        out[f"VN{n}A"] = (0x0200011C, b"\x0c", bytes([n]), f"Binaeres Versionsfeld KopieA: 1.{n} ({d})")
        out[f"VN{n}B"] = (0x0202001C, b"\x0c", bytes([n]), f"Binaeres Versionsfeld KopieB: 1.{n}")
        out[f"V{n}A"] = (0x02000166, b"12", str(n).encode(), f"ASCII KopieA: Menue 'Ver:1.{n}'")
        out[f"V{n}B"] = (0x02020066, b"12", str(n).encode(), f"ASCII KopieB: 1.{n}")
    return out


def build():
    code = s12.asm(src(), GRID_ADDR)
    assert len(code) <= GRID_SLOT and len(code) % 4 == 0, len(code)
    e = {"GRIDC": (GRID_ADDR, b"\xff" * len(code), code, DESC_GRIDC),
         "HGRID": (HOOK, bytes.fromhex("0b0058e3"), C5.b_insn(HOOK, GRID_ADDR), DESC_HGRID)}
    e.update(version_entries())
    return e, code


# ---------------------------------------------------------------------------
# Selbsttests
# ---------------------------------------------------------------------------
def s16(v):
    v &= 0xFFFFFFFF
    return v - (1 << 32) if v & 0x80000000 else v


def model_axis(v, vmin, t, minus, plus):
    rel = s16(v - vmin)
    if minus:
        c = [g for g in t if g < rel]
        return (vmin + max(c)) & 0xFFFF if c else v
    if plus:
        c = [g for g in t if g > rel]
        return (vmin + min(c)) & 0xFFFF if c else v
    return v


def model(d, x, y, xmin, ymin):
    """-> (x, y, r7) nach der Schrittlogik (Richtung d)."""
    if d == 9:
        return (xmin + 0x108) & 0xFFFF, (ymin + 0x88) & 0xFFFF, 0
    if d >= 10:
        return x, y, int(d == 10)
    b = DIRBITS[d]
    return model_axis(x, xmin, XTAB, b & 4, b & 8), model_axis(y, ymin, YTAB, b & 1, b & 2), 0


def orig_model(d, x, y, xmin, ymin):
    """Original (+-8 px), aus dem Disassembly 0x023179ec..0x02317ad0."""
    r7 = 0
    ny, nx = y, x
    if d in (1, 5, 6) and y - 8 >= ymin:
        ny = y - 8
    if d in (2, 7, 8) and y + 0x38 <= ymin + 0x140:
        ny = y + 8
    if d in (3, 5, 7) and x - 8 >= xmin:
        nx = x - 8
    if d in (4, 6, 8) and x + 0x38 <= xmin + 0x240:
        nx = x + 8
    if d == 9:
        nx, ny = xmin + 0x108, ymin + 0x88
    if d == 10:
        r7 = 1
    return nx & 0xFFFF, ny & 0xFFFF, r7


def emu(image, d, x, y, xmin, ymin):
    """Fuehrt ab HOOK bis BACK aus (Registerbelegung wie im Original an dieser Stelle). -> (x, y, r7, regs)."""
    from unicorn import Uc, UC_ARCH_ARM, UC_MODE_ARM, UC_HOOK_MEM_WRITE
    from unicorn import arm_const as A
    uc = Uc(UC_ARCH_ARM, UC_MODE_ARM)
    uc.mem_map(ROM, 0x01010000)
    uc.mem_write(ROM, image)
    OBJ, SP = 0x40400000, 0x40F0F000
    uc.mem_map(0x40400000, 0x1000)
    uc.mem_map(0x40F00000, 0x10000)
    uc.mem_write(OBJ + 0x104, struct.pack("<HH", y, x))
    wr = []
    uc.hook_add(UC_HOOK_MEM_WRITE, lambda u, acc, a, n, v, _: wr.append((a, n)))
    reg = {A.UC_ARM_REG_R0: x, A.UC_ARM_REG_R1: y, A.UC_ARM_REG_R2: ymin, A.UC_ARM_REG_R4: OBJ + 0x100,
           A.UC_ARM_REG_R5: xmin, A.UC_ARM_REG_R6: OBJ, A.UC_ARM_REG_R7: 0, A.UC_ARM_REG_R8: d, A.UC_ARM_REG_R9: 1,
           A.UC_ARM_REG_SP: SP, A.UC_ARM_REG_LR: 0xDEAD0000}
    for k, v in reg.items():
        uc.reg_write(k, v)
    uc.emu_start(HOOK, BACK, count=400)
    assert uc.reg_read(A.UC_ARM_REG_PC) == BACK, hex(uc.reg_read(A.UC_ARM_REG_PC))
    for k in (A.UC_ARM_REG_R0, A.UC_ARM_REG_R1, A.UC_ARM_REG_R4, A.UC_ARM_REG_R6, A.UC_ARM_REG_R8, A.UC_ARM_REG_SP):
        assert uc.reg_read(k) == reg[k], "Register veraendert"
    assert all(a in (OBJ + 0x104, OBJ + 0x106) and n == 2 for a, n in wr), wr
    ny, nx = struct.unpack("<HH", uc.mem_read(OBJ + 0x104, 4))
    return nx, ny, uc.reg_read(A.UC_ARM_REG_R7)


def patched_image(e):
    d = bytearray(DEC)
    for k in ("GRIDC", "HGRID"):
        a, o, n, _ = e[k]
        assert d[a - ROM:a - ROM + len(o)] == o, k
        d[a - ROM:a - ROM + len(n)] = n
    return bytes(d)


def selftest_fw(e):
    assert rom(GRID_ADDR, GRID_SLOT) == b"\xff" * GRID_SLOT, "Cave belegt"
    assert rom(FN, 4).hex() == "fc472de9" and rom(HOOK, 8).hex() == "0b0058e308f18f30", "FUN_02317990 Kopf/Verteiler"
    assert rom(BACK, 8).hex() == "b650d4e1000055e1", "Ruecksprungziel: ldrh r5,[r4,#6]; cmp r5,r0"
    # Nach BACK werden r2, r3, r9, r10, r12 nicht mehr gelesen, bevor sie neu gesetzt sind (Cave darf sie zerstoeren):
    seen = set()
    from capstone import Cs, CS_ARCH_ARM, CS_MODE_ARM
    md = Cs(CS_ARCH_ARM, CS_MODE_ARM)
    md.detail = True
    for i in md.disasm(rom(BACK, FN_END - BACK), BACK):
        rd, wr_ = i.regs_access()
        for r in rd:
            n = i.reg_name(r)
            assert n not in ("r2", "r3", "sb", "sl", "ip") or n in seen or i.address >= 0x02317B0C, \
                (hex(i.address), i.mnemonic, i.op_str)
        if i.mnemonic.startswith("bl"):
            seen |= {"r2", "r3", "ip"}
        seen |= {i.reg_name(r) for r in wr_}
        if i.address == 0x02317B08:
            break
    # Einzige Einspruenge in den Verteilerbereich kommen aus der Funktion selbst (kein Sprung von aussen hinein)
    tg = s12.branch_target(e["HGRID"][2], HOOK)
    assert tg[0] == GRID_ADDR and tg[1] == 0xE and not tg[2], tg
    tb = [s12.branch_target(e["GRIDC"][2][o:o + 4], GRID_ADDR + o) for o in range(0, 0x60, 4)
          if e["GRIDC"][2][o + 3] == 0xEA]
    assert (BACK, 0xE, False) in tb, tb
    return "Firmware: FUN_02317990 wie angenommen, Cave frei, Hook -> GRIDC, Ruecksprung 0x02317ad4, Register frei"


def selftest_layout(e):
    from apply_patch import PATCHES
    sys.path.insert(0, str(ROOT / "tools"))
    import build_all
    names = build_all.STAGES["92"][2].split(",")
    lo = {k: (PATCHES[k][0], PATCHES[k][0] + len(PATCHES[k][2])) for k in names}
    for k in ("GRIDC", "HGRID"):
        a, b = e[k][0], e[k][0] + len(e[k][2])
        for n, (c, d_) in lo.items():
            assert b <= c or d_ <= a, f"{k} ueberlappt {n}"
    for n, (c, d_) in lo.items():                           # kein anderer Patch der Stufe 1.92 in FUN_02317990
        assert d_ <= FN or FN_END <= c, n
    return f"Layout: GRIDC/HGRID ueberlappen keinen der {len(names)} Patches aus 1.92; FUN_02317990 sonst ungepatcht"


def selftest_emu(e):
    img = patched_image(e)
    n = 0
    geo = [(72, 80), (0, 0), (160, 200)]                    # (xmin, ymin): 720x480 und zwei andere
    for xmin, ymin in geo:
        xs = sorted(set(list(range(xmin, xmin + XMAX + 1, 8)) + [xmin + g for g in XTAB] + [xmin + 1, xmin + XMAX - 3]))
        ys = sorted(set(list(range(ymin, ymin + YMAX + 1, 8)) + [ymin + g for g in YTAB] + [ymin + 5]))
        if (xmin, ymin) != (72, 80):
            xs, ys = xs[::7], ys[::5]
        for d in list(range(0, 13)) + [0xFF, 0x7FFFFFFF, 0xFFFFFFFF]:
            for x in xs:
                for y in ys:
                    got = emu(img, d, x, y, xmin, ymin)
                    assert got == model(d, x, y, xmin, ymin), (d, x, y, got)
                    assert xmin <= got[0] <= xmin + XMAX and ymin <= got[1] <= ymin + YMAX, (d, x, y, got)
                    n += 1
    # Werte ausserhalb des Bereichs (kaputtes Setting): plus rastet ein, minus laesst stehen; nie Schreiben woandershin
    for x, y in ((0, 0), (0xFFFF, 0xFFFF), (71, 79), (700, 400)):
        for d in range(0, 11):
            assert emu(img, d, x, y, 72, 80) == model(d, x, y, 72, 80), (d, x, y)
            n += 1
    # Gegen das Original (unveraendertes Image): Faelle ohne Rasterlogik bytegleiches Verhalten
    m = 0
    for d in (0, 9, 10, 11, 12, 0xFF):
        for x, y in ((72, 80), (336, 216), (600, 352), (96, 136)):
            o = emu(DEC, d, x, y, 72, 80)
            assert o == orig_model(d, x, y, 72, 80) == emu(img, d, x, y, 72, 80), (d, x, y, o)
            m += 1
    for d in range(1, 9):                                   # orig_model stimmt mit dem Original ueberein (Richtungssinn)
        for x, y in ((72, 80), (336, 216), (600, 352), (96, 136), (592, 344)):
            assert emu(DEC, d, x, y, 72, 80) == orig_model(d, x, y, 72, 80), (d, x, y)
            dx, dy = (a - b for a, b in zip(emu(img, d, 336, 216, 72, 80)[:2], (336, 216)))
            ox, oy = (a - b for a, b in zip(orig_model(d, 336, 216, 72, 80)[:2], (336, 216)))
            assert (dx, dy) == (15 * ox, 10 * oy), (d, dx, dy)
            m += 1
    return f"Emulation: {n} Faelle Cave == Modell und in den Grenzen; {m} Faelle gegen das Original (Richtung, 0/9/10/>10)"


def selftest_grid():
    """Rahmenmitten bei 720x480 und Erreichbarkeit: aus jeder 8er-Position in <= 5 Druecken je Achse am Rand."""
    xmin, ymin = (720 - 0x240) // 2, (480 - 0x140) // 2
    cx = [xmin + g + 0x18 for g in XTAB]
    cy = [ymin + g + 0x18 for g in YTAB]
    assert cx == [120, 240, 360, 480, 600] and cy == [104, 160, 240, 320, 376], (cx, cy)
    assert xmin + 0x108 - xmin in XTAB and 0x88 in YTAB and max(XTAB) <= XMAX and max(YTAB) <= YMAX
    for x in range(xmin, xmin + XMAX + 1, 8):
        for d, end in ((3, xmin + XTAB[0]), (4, xmin + XTAB[-1])):
            v, k = x, 0
            while model(d, v, 216, xmin, ymin)[0] != v:
                v, k = model(d, v, 216, xmin, ymin)[0], k + 1
            assert k <= 5 and (v == end or (d == 3 and x < end) or (d == 4 and x > end)), (x, d, v)
    return f"Raster 720x480: Rahmenmitte x {cx}, y {cy}"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--entries", action="store_true")
    ap.add_argument("--check", action="store_true")
    a = ap.parse_args()
    res, code = build()
    if a.entries:
        for k, (addr, orig, new, desc) in res.items():
            o = f'b"\\xff"*{len(orig)}' if orig == b"\xff" * len(orig) and len(orig) > 1 else \
                (f'bytes.fromhex("{orig.hex()}")' if len(orig) > 2 else repr(orig))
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
    print(selftest_fw(res))
    print(selftest_layout(res))
    print(selftest_grid())
    print(selftest_emu(res))
    for i in s12.dis(code[:0xA4], GRID_ADDR):
        print(f"  {i.address:08x}  {i.bytes.hex()}  {i.mnemonic} {i.op_str}")
    print(f"GRIDC: {len(code)} B @0x{GRID_ADDR:08X} (Slot {GRID_SLOT:#x})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
