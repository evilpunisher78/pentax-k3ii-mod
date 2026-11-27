#!/usr/bin/env python3
"""
build_stage_eye2.py — Quelle + Assembler + C-Blob + Selbsttests fuer Stufe "eye2" (Iris-/Pupillenmitte im
Augen-Producer). Basis Stufe 44 (L13B_NOFX + S14E + SBWE42). Notiz: notes/stage_eye2.md.

  CAVE4D/HEYEC  Augen-Producer = CAVE4C (Stufe 13, Bytes 1:1 aus build_stage13.src_eye2) + an `use_sel` ein
                `bl glue`: Assembler-Stub baut den Kontext auf dem Stack und ruft den C-Blob EYE2C; der darf die
                Augenmitte (r2/r11, 720er-Raum) verschieben. Rest (Offset 0..256 in der Box, EMA, Packformat,
                Halten) unveraendert -> Leser CAVE6/CAVE7/CAVE9B unveraendert gueltig.
  EYE2C/EYE2CF  C-Blob 0x02AA9000 (tools/eye2/eye2_glue.c + eye_refine.c, zig cc, eye2.ld):
                EYE2C  = Bildquelle 1 LV-Hauptframe-Ring lvs+0x9b00 (Ver 1.48),
                EYE2CF = Bildquelle 2 FD-Bild (Ver 1.50). Gleiche Adresse, schliessen sich aus.
                EYE2C4 = EYE2C3 mit -DEYE2_HIRAM=1 (Zeigerfenster bis 0xC0000000, Stufe 1.58, notes/stage_fd3.md 16).
  CAVEV2/HVER2  Menue-Versionszeile wie CAVEV (Stufe 14), Fokus-Segment ersetzt durch eye2 "UU/RRgT".

  PYTHONPATH=build/pylib:build/pytools python3 tools/cave/build_stage_eye2.py            # Selbsttests + Listing
  ... build_stage_eye2.py --quick      # weniger Faelle
  ... build_stage_eye2.py --entries    # Eintraege fuer apply_patch.py
  ... build_stage_eye2.py --check      # Vergleich mit apply_patch.py (baut den C-Blob neu, Compiler-Drift = MISMATCH)
  ... build_stage_eye2.py --diff       # Byte-Diff build/fwdc230b_dec_s48/s50 gegen s44 (nach build_all)
Stufen 12/13/14 bleiben bit-identisch: build_stage12/13/14.py werden nur importiert.
"""
import argparse, bisect, math, os, random, struct, subprocess, sys, tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT0 = HERE.parents[1]
for p in (ROOT0 / "build/pylib", ROOT0 / "build/pytools", HERE, ROOT0 / "tools/eye2"):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))
import build_stage12 as s12                     # noqa: E402
import build_stage13 as s13                     # noqa: E402
import build_stage14 as s14                     # noqa: E402
from armemu import Cpu                           # noqa: E402

ROOT, ROM_BASE = s12.ROOT, s12.ROM_BASE
asm, dis, branch_target = s12.asm, s12.dis, s12.branch_target
UDIV, EYE_RET = s12.UDIV, s12.EYE_RET
M32 = 0xFFFFFFFF
EYE2_DIR = ROOT / "tools/eye2"
ZIG_VERSION = "0.17.1"

# ---------------------------------------------------------------------------
# Konstanten (am Body nachstellen; jede Aenderung aendert EYE2C/EYE2CF -> apply_patch.py neu eintragen)
# ---------------------------------------------------------------------------
CONF_THR = {1: 20, 2: 30}   # Konfidenzschwelle je Bildquelle (eye2_algorithm.md 5)
EMIN = 9                    # min. Augenbox-Kante (Bildpixel)
DMAX = 154                  # |d| <= 0,6 E je Achse (Plausibilitaet, Grund 'P')
CONFIRM = 26                # 2-Frame-Bestaetigung |d - p| < 0,1 E
JUMP = 31                   # Sprunggrenze |d - o| > 0,12 E
HOLD = 5                    # Frames Halten ohne Messung
DROP = 15                   # ab hier o = 0 (dazwischen o -= o>>2)
TMAX_MS = 20                # Quelle 1: Zeitgrenze Rechnung+Verdraengung (Riss-Schutz gegen Index-Aliasing mod 4)
MAGIC_S = 0xE2530000        # Pruefwort EYE2S
MAGIC_D = 0xE2440000        # Pruefwort EYE2D
EYE2S_OFF, EYE2D_OFF = 0x83A0, 0x83D8
assert EYE2S_OFF + 16 <= 0x83B0 and 0x83C8 <= EYE2D_OFF and EYE2D_OFF + 12 <= s14.DIAG_OFF   # 0x83B0..C7 = Stufe 15
assert s14.FOC_OFF + 48 <= EYE2S_OFF and s14.R10B_OFF + 8 <= EYE2D_OFF
DRAM_LO, DRAM_HI = 0x40000000, 0x80000000
EXTRA_MAPS = []            # 1.58-Tests: (Basis, Groesse) statt (A_FB, 16 MiB) zusaetzlich mappen (Adress-Layouts, set_layout)
LIM_INS = 300_000          # (d) ~0,75-1,1 ms @400 MHz bei CPI 1-1,5 (ohne DRAM-Fehlzugriffe)
LIM_STACK = 1024           # (d) zusaetzliche Stacktiefe ab Hook-sp (Auftrag: <= 1 KiB)

# ---------------------------------------------------------------------------
# Adressen / Layout
# ---------------------------------------------------------------------------
CAVE_E4D = 0x02AA8000      # CAVE4D  (Slot 0x800)
CAVE_V2 = 0x02AA8800       # CAVEV2  (Slot 0x400)
EYE2C_ADDR = 0x02AA9000    # EYE2C/EYE2CF (Slot 0x3000)
SLOTS = {CAVE_E4D: 0x800, CAVE_V2: 0x400, EYE2C_ADDR: 0x3000}
FW_OTM, FW_INVAL = 0x024C4768, 0x0272C734    # tk_get_otm-Stub (svc #6), L1-DCCIMVAC (clean+inv)-Schleife (Fixrunde)
C_ALLOW = {1: {FW_OTM, FW_INVAL}, 2: {FW_OTM}}
HOOK_VER, HOOK_VER_ORIG = s14.HOOK_VER, s14.HOOK_VER_ORIG
FD_SLOT, FD_DESC0 = 0x4041E8B8, 0x404A7980
# In Basis 44 belegt (Stufe 12/13/14/bw) + Reservierung Stufe 15 + B&W-Puffer: eye2 darf nichts davon beruehren
BUSY = [(0x02AA0000, 0x02AA0200, "CAVE1/2/3B"), (0x02AA0400, 0x02AA0700, "CAVE5/6/7"),
        (0x02AA0700, 0x02AA0800, "CAVE8B (13r)"), (0x02AA0800, 0x02AA1000, "CAVE4C-Slot"),
        (0x02AA1000, 0x02AA1400, "CAVE9B"), (0x02AA1400, 0x02AA20C0, "Stufe 14"),
        (0x02AA2000, 0x02AA4000, "Stufe 15 (Parallel-Session)"), (0x02AA4000, 0x02AA8000, "B&W + Puffer")]


# ---------------------------------------------------------------------------
# CAVE4D = CAVE4C + `bl glue` an use_sel + Glue-Stub
# ---------------------------------------------------------------------------
FR = s13.FR                 # 24: push {r10,r11} + 16 B Locals; [sp+16] = gesichertes sl = MainIdx
CTX = 48                    # e2_ctx (eye2_glue.c)
GL = 8 + CTX                # Glue-Frame: push {r4,lr} + ctx
ANCHOR = "    ldr   r2, [r0]                   @ ex\n"


def src_glue():
    return f"""
@ ---- eye2-Glue: r2 = ex, r11 = ey (720er-Raum), r10 = S (CAVE4C-Zustand), sp = CAVE4D-Locals.
@      Kontext e2_ctx auf dem Stack, bl EYE2C (AAPCS: erhaelt r4-r11), Ergebnis zurueck nach r2/r11.
@      Zerstoert r0, r1, r3, ip, lr (an use_sel tot: lr wird vor der EMA neu aus [r10,#0x14] geladen).
glue:
    push  {{r4, lr}}
    sub   sp, sp, #{CTX}
    str   r7, [sp]                   @ lvs
    str   r4, [sp, #4]               @ Wb
    str   r5, [sp, #8]               @ Hb
    str   sb, [sp, #12]              @ Wq
    str   r8, [sp, #16]              @ Hq
    str   r6, [sp, #20]              @ lvs+0x8f70 (aH/aV)
    ldr   r0, [sp, #{GL + 16}]        @ MainIdx (sl, von CAVE4C gesichert)
    str   r0, [sp, #28]
    ldr   r1, [sp, #{GL + FR + 0x3c}]   @ lvs+0x9dd4 (Aufrufer-Frame)
    rsb   r0, r0, r0, lsl #4
    add   r1, r1, r0, lsl #2         @ Q-Record Hauptgesicht
    str   r1, [sp, #24]
    ldr   r0, [r10, #0x14]           @ ctrl (an use_sel eben gespeichert)
    str   r0, [sp, #32]
    str   r2, [sp, #36]              @ ex
    str   r11, [sp, #40]             @ ey
    mov   r0, sp
    bl    {EYE2C_ADDR:#x}
    ldr   r2, [sp, #36]
    ldr   r11, [sp, #40]
    add   sp, sp, #{CTX}
    pop   {{r4, pc}}
"""


def src_eye4d():
    s = s13.src_eye2()
    assert s.count(ANCHOR) == 1, "Einhaengestelle use_sel in s13.src_eye2 nicht eindeutig"
    s = s.replace(ANCHOR, ANCHOR + "    bl    glue                       @ eye2: Augenmitte ggf. verfeinern\n")
    return s + src_glue()


# ---------------------------------------------------------------------------
# CAVEV2 = s14.src_ver_full, Fokus-Segment -> eye2 "UU/RRgT"
#   UU = benutzt mod 100, RR = verworfen mod 100, g = letzter Grund (A..Z, sonst 'N'), T = t_max ms (hex, <=F)
#   EYE2D ungueltig (nie gelaufen / Muell): "00/00N0"
# ---------------------------------------------------------------------------
def src_ver2():
    t = s14.src_ver_full()
    a, b, c = t.index("@ ---- Fokus"), t.index("nul:"), t.index("@ r0 = Wert")
    md = (MAGIC_D & 0xFF000000, MAGIC_D & 0x00FF0000)
    seg = f"""@ ---- eye2 (EYE2D lvs+{EYE2D_OFF:#x}): "UU/RRgT"
    add   r6, r7, #{EYE2D_OFF & 0xFF00:#x}
    add   r6, r6, #{EYE2D_OFF & 0xFF:#x}
    ldm   r6, {{r0, r1, r2}}
    eor   lr, r1, r2
    eor   lr, lr, #{md[0]:#x}
    eor   lr, lr, #{md[1]:#x}
    cmp   lr, r0
    movne r1, #0
    movne r2, #0x4e                  @ ungueltig: 00/00N0
    uxth  r0, r1
    bl    dec2                       @ benutzt
    mov   r0, #0x2f
    strb  r0, [r3]
    add   r3, r3, #1
    lsr   r0, r1, #16
    bl    dec2                       @ verworfen
    and   r0, r2, #0xff              @ Grund
    cmp   r0, #0x41
    blo   badg
    cmp   r0, #0x5a
    bls   okg
badg:
    mov   r0, #0x4e
okg:
    strb  r0, [r3]
    add   r3, r3, #1
    ubfx  r0, r2, #8, #8             @ t_max ms
    cmp   r0, #15
    movhi r0, #15
    add   r0, r0, #0x30
    cmp   r0, #0x3a
    addhs r0, r0, #7
    strb  r0, [r3]
    add   r3, r3, #1
"""
    tail = """@ r0 (0..99, saettigend) -> 2 Dezimalziffern nach [r3], r3 += 2; nutzt nur r0, ip
dec2:
    cmp   r0, #99
    movhi r0, #99
    mov   ip, #0x30
d2l:
    cmp   r0, #10
    subhs r0, r0, #10
    addhs ip, ip, #1
    bhs   d2l
    strb  ip, [r3]
    add   r0, r0, #0x30
    strb  r0, [r3, #1]
    add   r3, r3, #2
    bx    lr
"""
    return t[:a] + seg + t[b:c] + tail


ROUTINES = [
    ("CAVE4D", CAVE_E4D, src_eye4d,
     "Cave Augen-Producer eye2 = CAVE4C (Stufe 13) + an use_sel bl Glue -> C-Blob EYE2C (Pupillen-/Irismitte, "
     "Versatz o relativ zur AHFD-Augenmitte, 2-Frame-Bestaetigung, Halten/Abklingen); ersetzt CAVE4C (Hook HEYEC)"),
    ("CAVEV2", CAVE_V2, src_ver2,
     "Cave Menue-Versionszeile wie CAVEV (Stufe 14), Fokus-Segment ersetzt durch eye2 'UU/RRgT' (benutzt/verworfen "
     "mod 100, letzter Grund, t_max ms); ersetzt CAVEV (Hook HVER2)"),
]
HOOKS = [
    ("HEYEC", s12.HOOK_EYE, s12.HOOK_EYE_ORIG, f"b {CAVE_E4D:#x}", CAVE_E4D, 0xE, False,
     "FUN_026639a0 Ende Hauptgesicht-Zweig: b 0x02664088 -> b CAVE4D (eye2-Producer, kehrt nach 0x02664088 zurueck); ersetzt HEYEB"),
    ("HVER2", HOOK_VER, HOOK_VER_ORIG, f"bl {CAVE_V2:#x}", CAVE_V2, 0xE, True,
     "FUN_02327584: bl 0x0270bc30 -> bl CAVEV2 (Versionszeile mit eye2-Diagnose); ersetzt HVER"),
]
BLOBS = [("EYE2C3", 1, "C-Blob eye2 (zig, eye2_glue.c+eye_refine.c), Bildquelle 1 = LV-Hauptframe-Ring lvs+0x9b00 "
          "(Riss-Schutz Index/Puffer/Zeit, Zeitstempel vor dem Indexlesen, L1-Clean+Invalidate 0x0272c734, Stride/voff <= 8192), "
          "Einsprung eye2_step 0x02AA9000; ersetzt EYE2C2 (fd3-Fixrunde review_fd3_producer N1)"),
         ("EYE2CF", 2, "C-Blob eye2 (zig, eye2_glue.c+eye_refine.c), Bildquelle 2 = FD-Bild **0x4041e8b8 "
          "(Konfidenz 30), Einsprung eye2_step 0x02AA9000; ersetzt EYE2C (Variante 1.50)"),
         ("EYE2C4", 1, "C-Blob eye2 wie EYE2C3, aber -DEYE2_HIRAM=1: Zeigerplausibilitaet 0x40000000..0xBFFFFFFF "
          "(Body 1.56: Rohliste/Heap oberhalb 0x80000000), Einsprung eye2_step 0x02AA9000; ersetzt EYE2C3 (Stufe 1.58)")]
HIRAM_BLOBS = ("EYE2C4",)
VERSIONS = {48: "eye2 Hi-Res (LV-Ring)", 49: "Rollback 13r nach Stufe eye2", 50: "eye2 FD-Bild",
            51: "Rollback 13r nach Stufe 1.50"}


# ---------------------------------------------------------------------------
# C-Blob (zig) + Pruefungen
# ---------------------------------------------------------------------------
CFLAGS = ["-target", "arm-freestanding-eabi", "-mcpu=cortex_a9", "-marm", "-O2", "-ffreestanding", "-fno-builtin",
          "-nostdlib", "-fno-pic", "-ffunction-sections", "-fdata-sections", "-mfloat-abi=soft", "-fno-vectorize",
          "-fno-slp-vectorize", "-fomit-frame-pointer", "-fno-stack-protector", "-fno-unwind-tables",
          "-fno-asynchronous-unwind-tables", "-Wall", "-Wextra", "-Werror", "-Wframe-larger-than=1024"]


def c_defines(src, hiram=0):
    return ([f"-DEYE2_HIRAM=1"] if hiram else []) + [f"-DEYE2_SRC={src}", f"-DEYE2_CONF_THR={CONF_THR[src]}", f"-DEYE2_EMIN={EMIN}", f"-DEYE2_DMAX={DMAX}",
            f"-DEYE2_CONFIRM={CONFIRM}", f"-DEYE2_JUMP={JUMP}", f"-DEYE2_HOLD={HOLD}", f"-DEYE2_DROP={DROP}",
            f"-DEYE2_TMAX_MS={TMAX_MS}", f"-DEYE2_MAGIC_S={MAGIC_S:#x}u", f"-DEYE2_MAGIC_D={MAGIC_D:#x}u"]


def zig(*args, capture=False):
    env = dict(os.environ, PYTHONPATH=str(ROOT / "build/pytools"))
    return subprocess.run([sys.executable, "-m", "ziglang", *args], check=True, env=env, text=True,
                          capture_output=capture)


def elf_symbols(d):
    shoff, = struct.unpack_from("<I", d, 0x20)
    shentsize, shnum, shstrndx = struct.unpack_from("<HHH", d, 0x2E)
    secs = [struct.unpack_from("<IIIIIIIIII", d, shoff + i * shentsize) for i in range(shnum)]
    stro = secs[shstrndx][4]
    nm = lambda base, o: d[base + o:d.index(b"\0", base + o)].decode()
    alloc = [(nm(stro, s[0]), s[3], s[5]) for s in secs if s[2] & 2 and s[5]]
    syms = []
    for s in secs:
        if s[1] == 2:                                      # SHT_SYMTAB
            st = secs[s[6]][4]
            for i in range(s[5] // 16):
                n, v, sz, inf, oth, sh = struct.unpack_from("<IIIBBH", d, s[4] + i * 16)
                syms.append((nm(st, n), v, sz, inf))
    return alloc, syms


def build_c(src, hiram=0):
    v = zig("version", capture=True).stdout.strip()
    assert v == ZIG_VERSION, f"zig {v} != gepinnt {ZIG_VERSION} (Compiler-Drift -> Blob kann abweichen)"
    td = Path(tempfile.mkdtemp())
    elf = td / "eye2.elf"
    zig("cc", *CFLAGS, *c_defines(src, hiram), str(EYE2_DIR / "eye2_glue.c"), "-o", str(elf), "-T",
        str(EYE2_DIR / "eye2.ld"), "-Wl,--entry=eye2_step", capture=True)
    zig("objcopy", "-O", "binary", str(elf), str(td / "eye2.bin"))
    code = (td / "eye2.bin").read_bytes()
    alloc, syms = elf_symbols(elf.read_bytes())
    assert [a[0] for a in alloc] == [".text"] and alloc[0][1] == EYE2C_ADDR, f"Sektionen {alloc}"
    assert alloc[0][2] == len(code)
    sym = {n: v for n, v, *_ in syms}
    assert sym.get("eye2_step") == EYE2C_ADDR, "Einsprung eye2_step nicht am Blob-Anfang"
    # Code/Daten-Grenze aus dem Linker-Skript (__eye2_code_end vor *(.rodata*))
    cend = sym["__eye2_code_end"]
    assert EYE2C_ADDR < cend <= EYE2C_ADDR + len(code)
    return code, sym, cend


def audit_blob(code, cend, src):
    """Builder-Pruefungen am C-Blob (eye2_integration.md 6). Rueckgabe Kennzahlen."""
    from capstone import Cs, CS_ARCH_ARM, CS_MODE_ARM
    md = Cs(CS_ARCH_ARM, CS_MODE_ARM)
    end = EYE2C_ADDR + len(code)
    n = 0
    calls = {}           # Funktionsstart -> Ziele (fuer Rekursionspruefung)
    starts = set()
    ext = set()
    max_sub = 0
    cr = [(EYE2C_ADDR, cend)]
    for a0, a1 in cr:
        blk = code[a0 - EYE2C_ADDR:a1 - EYE2C_ADDR]
        ins = list(md.disasm(blk, a0))
        assert sum(i.size for i in ins) == len(blk), f"nicht disassemblierbar bei {a0:#x}"
        for i in ins:
            n += 1
            m, o = i.mnemonic, i.op_str
            assert not m.startswith(("mrc", "mcr", "mrs", "msr", "cps", "svc", "udiv", "sdiv", "smc", "wfi",
                                     "wfe", "ldrex", "strex", "swp", "bkpt", "udf", "vmrs", "vmsr")), f"{i.address:#x} {m}"
            assert not m.startswith("v"), f"VFP/NEON {i.address:#x} {m} {o}"
            if m in ("bx", "blx") or (m.startswith(("bx", "blx")) and not o.startswith("#")):
                assert m == "bx" and o == "lr", f"indirekter Sprung {i.address:#x} {m} {o}"
            if m.startswith("b") and o.startswith("#"):
                t = int(o[1:], 16)
                if not EYE2C_ADDR <= t < end:
                    assert m == "bl" and t in C_ALLOW[src], f"Ziel ausserhalb {i.address:#x} {m} {o}"
                    ext.add(t)
                elif m.startswith("bl"):
                    starts.add(t)
                    calls.setdefault(t, set())
            if "[pc" in o:                             # Literal nur im Datenteil (hinter dem Code)
                assert m == "ldr", f"pc-relativ {i.address:#x} {m} {o}"
                t = i.address + 8 + int(o.split("#")[1].rstrip("]"), 0)
                assert cend <= t < end, f"Literal im Code {i.address:#x}"
            if m == "sub" and o.startswith("sp, sp, #"):
                max_sub = max(max_sub, int(o.split("#")[1], 0))
    # Aufrufgraph: Funktionsgrenzen = bl-Ziele (+ Einsprung); keine Rekursion
    starts.add(EYE2C_ADDR)
    st = sorted(starts)
    for a0, a1 in cr:
        for i in md.disasm(code[a0 - EYE2C_ADDR:a1 - EYE2C_ADDR], a0):
            if i.mnemonic == "bl" and i.op_str.startswith("#"):
                t = int(i.op_str[1:], 16)
                if EYE2C_ADDR <= t < end:
                    f = st[bisect.bisect_right(st, i.address) - 1]
                    calls.setdefault(f, set()).add(t)
    seen, stack = set(), set()

    def dfs(f):
        assert f not in stack, f"Rekursion ueber {f:#x}"
        if f in seen:
            return
        stack.add(f)
        for t in calls.get(f, ()):
            dfs(t)
        stack.discard(f)
        seen.add(f)
    dfs(EYE2C_ADDR)
    assert max_sub <= 1024, f"sub sp {max_sub} > 1024"
    assert ext == C_ALLOW[src], f"externe Aufrufe {sorted(map(hex, ext))}"
    return dict(insn=n, ext=sorted(ext), max_sub=max_sub, funcs=len(starts), code_bytes=cend - EYE2C_ADDR,
                data_bytes=end - cend)


# ---------------------------------------------------------------------------
# build()
# ---------------------------------------------------------------------------
def build(with_blobs=True):
    img = (ROOT / "build/fwdc230b_dec.bin").read_bytes()
    rd = lambda a, n: img[a - ROM_BASE:a - ROM_BASE + n]
    res = {}
    for name, addr, fn, desc in ROUTINES:
        code = asm(fn(), addr)
        dis(code, addr)
        assert len(code) <= SLOTS[addr], f"{name} {len(code)} > Slot {SLOTS[addr]:#x}"
        assert rd(addr, len(code)) == b"\xff" * len(code), f"{name}: Cave nicht 0xFF"
        res[name] = (addr, code, desc)
    for name, addr, orig, s, tgt, cond, link, desc in HOOKS:
        code = asm(s, addr)
        assert rd(addr, 4).hex() == orig, f"{name}: Original {rd(addr, 4).hex()} != {orig}"
        t, c, l = branch_target(code, addr)
        assert (t, c, l) == (tgt, cond, link), f"{name}: Ziel {t:#x} cond {c:#x} link {l}"
        res[name] = (addr, code, desc, bytes.fromhex(orig))
    info = {}
    if with_blobs:
        for name, src, desc in BLOBS:
            code, sym, cend = build_c(src, hiram=int(name in HIRAM_BLOBS))
            assert len(code) <= SLOTS[EYE2C_ADDR], f"{name} {len(code)} > Slot"
            assert rd(EYE2C_ADDR, len(code)) == b"\xff" * len(code), f"{name}: Cave nicht 0xFF"
            info[name] = audit_blob(code, cend, src)
            info[name]["sym"] = sym
            res[name] = (EYE2C_ADDR, code, desc)
    # CAVE4D muss CAVE4C bis auf das eingefuegte bl + Glue entsprechen (Quelltext-Ebene geprueft oben);
    # Firmware-Fakten, auf die sich der Code verlaesst (Original-Opcodes):
    assert rd(FW_INVAL, 0x3C) == bytes.fromhex(
        "1f402de900400fe180000cf11f2000e2021081e01f00c0e31f1081e2a112a0e13e0f07ee200080e2011051e2fbffff1a"
        "4ff07ff504f021e11f80bde8"), "0x0272C734: push {r0-r4,lr}; mrs r4; cpsid i; DCCIMVAC-Schleife; dsb; msr cpsr_c,r4; pop"
    assert rd(FW_OTM, 0x20) == bytes.fromhex("08402de910109fe504209de500008de50d00a0e14c0102eb0880bde800015780"), \
        "tk_get_otm-Stub"
    assert rd(0x02544CB4, 12) == bytes.fromhex("10402de9060000ef1080bde8"), "svc-Dispatcher"
    for a, w in ((0x026727EC, "101b09e3"), (0x02672808, "141b09e3"), (0x0281D58C, "101b09e3"),
                 (0x02672D18, "0200a0e3"), (0x02673A38, "72fbffeb"), (0x02673A40, "69fbffeb")):
        assert rd(a, 4).hex() == w, f"Ring-Logik {a:#x}"
    assert rd(0x024F4C54, 4).hex() == "4010b5e5" and rd(0x024F5050, 8) == struct.pack("<II", FD_DESC0, 0x4041E878), \
        "FdGetFrame slot/desc"
    # Layout
    used = [(v[0], v[0] + len(v[1])) for k, v in res.items() if len(v) == 3 and k not in ("EYE2CF",) + HIRAM_BLOBS]
    used.sort()
    for (a0, a1), (b0, b1) in zip(used, used[1:]):
        assert a1 <= b0, f"Cave-Ueberlappung {a0:#x}..{a1:#x} / {b0:#x}"
    for a0, a1 in used + [(EYE2C_ADDR, EYE2C_ADDR + len(res[k][1])) for k in ("EYE2CF",) + HIRAM_BLOBS if k in res]:
        for b0, b1, d in BUSY:
            assert a1 <= b0 or a0 >= b1, f"{a0:#x} kollidiert mit {d}"
        for base, sz in SLOTS.items():
            if base <= a0 < base + sz:
                assert a1 <= base + sz
    return res, info


def version_entries():
    out = {}
    for n, d in VERSIONS.items():
        out[f"VN{n}A"] = (0x0200011C, b"\x0c", bytes([n]), f"Binaeres Versionsfeld KopieA: 1.{n} ({d})")
        out[f"VN{n}B"] = (0x0202001C, b"\x0c", bytes([n]), f"Binaeres Versionsfeld KopieB: 1.{n}")
        out[f"V{n}A"] = (0x02000166, b"12", str(n).encode(), f"ASCII KopieA: Menue 'Ver:1.{n}'")
        out[f"V{n}B"] = (0x02020066, b"12", str(n).encode(), f"ASCII KopieB: 1.{n}")
    return out


# ---------------------------------------------------------------------------
# (a) armemu: CAVE4D mit Glue-Stub gegen CAVE4C-Referenz (s13.ref_step) bzw. ref_step_d
# ---------------------------------------------------------------------------
LVS = s13.LVS
SP0 = s13.SP0


def ref_step_d(mem_state, rec, rect, g, meas=None):
    """= s13.ref_step (Stufe 13), aber Messung im Modus 'eye' durch meas(ex, ey, sel, ctrl) -> (ex, ey)
    ersetzbar (Einhaengestelle use_sel). meas=None -> exakt Stufe 13."""
    nf = s13.NEAR_FARTHER
    MAGIC = s13.MAGIC
    chk, wid, wc, wwh, ws, ctrl = mem_state
    if chk != (wid ^ wc ^ wwh ^ ws ^ ctrl ^ MAGIC[0] ^ MAGIC[1]):
        ctrl = s13.EYE_FIRST - 1
    sel, cnt, hold, have = ctrl & 0xFF, (ctrl >> 8) & 0xFF, (ctrl >> 16) & 0xFF, ctrl >> 24
    X, Y, W, H = rect
    fresh = rec["id"] != wid
    cx, cy = X + (W >> 1), Y + (H >> 1)
    pcx, pcy, pW, pH = wc & 0xFFFF, wc >> 16, wwh & 0xFFFF, wwh >> 16
    J = s13.JUMP_SHIFT
    if abs(cx - pcx) > pW >> J or W > 2 * pW or pW > 2 * W or abs(cy - pcy) > pH >> J:
        fresh = True
    if fresh:
        cnt = hold = have = 0
    sx, sy = ws & 0xFFFF, ws >> 16
    v1, v2 = rec["e"][0][2] != 0, rec["e"][1][2] != 0
    N, HF = s13.N_SWITCH, s13.HOLD_FRAMES

    def take(o):
        return o, 0, 0, 0
    mode = None
    if v1 and v2:
        (e1x, e1y), (e2x, e2y) = (s13.ref_point(e[0] + (e[2] >> 1), e[1] + (e[3] >> 1), g) for e in rec["e"])
        dx, dy = e2x - e1x, e2y - e1y
        mx, my = e1x + e2x - (2 * X + W), e1y + e2y - (2 * Y + H)
        dot = mx * dx + my * dy
        T = ((W * s13.DEADBAND_256) >> 7) * (abs(dx) + abs(dy))
        far = 1 if dot > T else 0 if dot < -T else None
        nv = None if far is None else (far if nf else 1 - far)
        if nv is None:
            cnt = 0
        elif not have:
            sel, cnt, hold, have = take(nv)
        elif nv == sel:
            cnt = 0
        else:
            cnt += 1
            if cnt >= N:
                sel, cnt, hold, have = take(nv)
        mode = "eye"
    elif v1 or v2:
        o = 0 if v1 else 1
        if o == sel:
            cnt = 0
            mode = "eye"
        elif not have:
            sel, cnt, hold, have = take(o); mode = "eye"
        else:
            cnt += 1
            if cnt >= N or hold >= HF:
                sel, cnt, hold, have = take(o); mode = "eye"
            else:
                hold += 1; mode = "hold"
    else:
        if have and hold < HF:
            hold += 1; mode = "hold"
        else:
            have = 0; mode = "inval"
    if mode == "eye":
        hold = 0
        e = rec["e"][sel]
        ex, ey = s13.ref_point(e[0] + (e[2] >> 1), e[1] + (e[3] >> 1), g)
        if meas is not None:
            ex, ey = meas(ex, ey, sel, sel | cnt << 8 | have << 24)
        if W == 0 or H == 0:
            have = 0; mode = "inval"
        else:
            sdx = (ex - X) if ex >= X and ex - X < 1 << 31 else 0
            sdy = (ey - Y) if ey >= Y and ey - Y < 1 << 31 else 0
            rx = min(256, s13.udiv(sdx << 8, W))
            ry = min(256, s13.udiv(sdy << 8, H))
            if not have:
                have, sx, sy = 1, rx, ry
            else:
                sx = sx + ((rx - sx) >> s13.EMA_SHIFT)
                sy = sy + ((ry - sy) >> s13.EMA_SHIFT)
            mode = "emit"
    if mode == "hold":
        mode = "emit"
    AB = (0, 0)
    if mode == "emit":
        px = X + ((sx * W + 0x80) >> 8)
        py = Y + ((sy * H + 0x80) >> 8)
        if px < 1024 and py < 512:
            AB = s12.eye_pack(px, py)
    ctrl = sel | cnt << 8 | hold << 16 | have << 24
    words = [rec["id"] & M32, (cx & 0xFFFF) | (cy & 0xFFFF) << 16, (W & 0xFFFF) | (H & 0xFFFF) << 16,
             (sx & 0xFFFF) | (sy & 0xFFFF) << 16, ctrl]
    c = MAGIC[0] ^ MAGIC[1]
    for w in words:
        c ^= w
    return [c] + words, AB


def emu_eye_d(code, state, rec, rect, g, idx, rnd, meas=None):
    """CAVE4D in armemu, EYE2C als Hook: meas(ex,ey,sel,ctrl) -> (ex,ey) bzw. None = unveraendert lassen."""
    L = LVS
    calls = []

    def udiv_hook(c):
        a, b = c.r[0], c.r[1]
        assert b != 0, "udiv /0"
        c.r[0] = a // b
        c.r[1], c.r[2], c.r[3], c.r[12] = (rnd.getrandbits(32) for _ in range(4))

    def eye2c(c):
        x = c.r[0]
        assert x % 8 == 0, "sp beim Aufruf nicht 8-aligned"
        f = [c.rd(x + 4 * k, 4) for k in range(12)]
        exp = [L, g["Wb"], g["Hb"], g["Wq"], g["Hq"], L + 0x8F70, L + 0x9DD4 + idx * 0x3C, idx]
        assert f[:8] == exp, f"Kontext {list(map(hex, f[:8]))} != {list(map(hex, exp))}"
        calls.append((f[9], f[10], f[8]))
        if meas is not None:
            ex, ey = meas(f[9], f[10], f[8] & 0xFF, f[8])
            c.wr(x + 36, 4, ex & M32)
            c.wr(x + 40, 4, ey & M32)
        c.r[0], c.r[1], c.r[2], c.r[3], c.r[12] = (rnd.getrandbits(32) for _ in range(5))

    cpu = Cpu({CAVE_E4D: code}, hooks={UDIV: udiv_hook, EYE2C_ADDR: eye2c})
    R = L + 0x9DD4 + idx * 0x3C

    def w32(a, v): cpu.load(a, struct.pack("<I", v & M32))

    def w16(a, v): cpu.load(a, struct.pack("<H", v & 0xFFFF))
    for k, v in ((0, rec["x"]), (4, rec["y"]), (8, rec["w"]), (0xc, rec["h"]), (0x10, 0), (0x14, rec["id"])):
        w32(R + k, v)
    for j, base in enumerate((0x1C, 0x2C)):
        for k in range(4):
            w32(R + base + 4 * k, rec["e"][j][k])
    X, Y, W, H = rect
    for off, v in ((0x8352, X), (0x8354, Y), (0x8356, W), (0x8358, H), (0x835A, 0x1234), (0x835C, 0x4321)):
        w16(L + off, v)
    for k, v in enumerate(state):
        w32(L + s13.STATE_OFF + 4 * k, v)
    P = L + 0x8F70
    w16(P + 6, g["aH"]); w16(P + 8, g["aV"])
    cpu.load(L + 0x9D80, bytes([1 if g["crop"] else 0]))
    sp = SP0
    frame = {4: g["ox"], 0x14: g["oy"], 0x34: 0, 0x3c: L + 0x9DD4, 0x40: L + 0x9D80}
    for k in range(0, 0x48, 4):
        w32(sp + k, frame.get(k, 0xDEAD0000 + k))
    regs = [rnd.getrandbits(32) for _ in range(16)]
    regs[4], regs[5], regs[6], regs[7] = g["Wb"], g["Hb"], P, L
    regs[8], regs[9], regs[10], regs[11] = g["Hq"], g["Wq"], idx, 0x5A5A1234
    regs[13] = sp
    cpu.r = regs[:]
    pc = cpu.run(CAVE_E4D, {EYE_RET}, max_steps=40000)
    assert pc == EYE_RET
    for i in (4, 5, 6, 7, 8, 9, 10, 11, 13):
        assert cpu.r[i] == regs[i], f"r{i} nicht erhalten"
    for rw, a, n, v in cpu.trace_mem:
        if rw == "w":
            ok = (L + s13.STATE_OFF <= a < L + s13.STATE_OFF + 24 or a in (L + 0x835A, L + 0x835C)
                  or SP0 - FR - GL <= a < SP0)
            assert ok, f"Schreibzugriff ausserhalb {a:#x}"
    st = [cpu.rd(L + s13.STATE_OFF + 4 * k, 4) for k in range(6)]
    return st, (cpu.rd(L + 0x835A, 2), cpu.rd(L + 0x835C, 2)), calls


def gen_frames(rnd, n_seq, n_frames):
    """Zufallssequenzen wie s13.selftest_eye (gleicher Generator, gleiche Verteilungen)."""
    for sq in range(n_seq):
        g = s13.gen_geom(rnd)
        state = [rnd.getrandbits(32) for _ in range(6)] if sq % 3 else [0] * 6
        fid = rnd.getrandbits(8)
        fx, fy, fw = rnd.randrange(0, g["Wq"] - 200), rnd.randrange(0, g["Hq"] - 200), rnd.randrange(30, 200)
        yaw = rnd.uniform(-1, 1)
        roll = rnd.choice([0.0, 0.0, math.pi / 2, -math.pi / 2, rnd.uniform(-0.8, 0.8)])
        p_eye = rnd.choice([1.0, 0.9, 0.6, 0.3])
        frames = []
        for fr in range(n_frames):
            r = rnd.random()
            if r < 0.03:
                fid = rnd.getrandbits(8)
            elif r < 0.06:
                fx, fy = rnd.randrange(0, g["Wq"] - 200), rnd.randrange(0, g["Hq"] - 200)
            fx = max(0, fx + rnd.randint(-6, 6)); fy = max(0, fy + rnd.randint(-6, 6))
            fw = max(20, min(400, fw + rnd.randint(-4, 4)))
            yaw = max(-1.0, min(1.0, yaw + rnd.uniform(-0.15, 0.15)))
            fh = fw
            ew = max(2, fw * 23 // 100)
            roll += rnd.uniform(-0.03, 0.03)
            cs, sn = math.cos(roll), math.sin(roll)
            eyes = []
            for side in (-1, 1):
                if rnd.random() < p_eye:
                    ox_ = yaw * fw * 0.15 + side * fw * 0.2 * (1 - 0.3 * abs(yaw))
                    oy_ = -fh * 0.12
                    ex = int(fx + fw / 2 + cs * ox_ - sn * oy_ - ew / 2 + rnd.randint(-2, 2))
                    ey = int(fy + fh / 2 + sn * ox_ + cs * oy_ - ew / 2 + rnd.randint(-2, 2))
                    eyes.append([max(0, ex), max(0, ey), ew, ew])
                else:
                    eyes.append([0, 0, 0, 0])
            rec = dict(x=fx, y=fy, w=fw, h=fh, id=fid, e=eyes)
            rect = s13.face_rect(rec, g)
            if rnd.random() < 0.01:
                rect = (rect[0], rect[1], 0, rect[3])
            frames.append((rec, rect, rnd.randrange(16)))
        yield g, state, frames


def selftest_a(code, n_seq, n_frames=60, seed=13):
    """(a) CAVE4D mit abgeschalteter Verfeinerung (EYE2C-Stub laesst ex/ey unveraendert) == CAVE4C-Referenz
    s13.ref_step ueber die Zufallssequenzen von build_stage13; (a2) Stub verschiebt ex/ey -> ref_step_d."""
    rnd = random.Random(seed)
    n = n_calls = 0
    for g, state, frames in gen_frames(rnd, n_seq, n_frames):
        for rec, rect, idx in frames:
            exp_s, exp_ab = s13.ref_step(state, rec, rect, g)
            got_s, got_ab, calls = emu_eye_d(code, state, rec, rect, g, idx, rnd)
            assert (got_s, got_ab) == (exp_s, exp_ab), f"CAVE4D(aus) != CAVE4C: {got_ab} {exp_ab}"
            n_calls += len(calls)
            state = exp_s
            n += 1
    rnd = random.Random(seed + 1)
    shift = lambda ex, ey, sel, ctrl: ((ex + (ex * 7 + sel * 13 + (ctrl >> 24) * 5) % 41 - 20) & 0x7FF,
                                       (ey + (ey * 5 + 3) % 29 - 14) & 0x7FF)
    m = 0
    for g, state, frames in gen_frames(rnd, max(10, n_seq // 3), n_frames):
        for rec, rect, idx in frames:
            exp_s, exp_ab = ref_step_d(state, rec, rect, g, shift)
            got_s, got_ab, calls = emu_eye_d(code, state, rec, rect, g, idx, rnd, shift)
            assert (got_s, got_ab) == (exp_s, exp_ab), "CAVE4D(Stub verschiebt) != ref_step_d"
            if exp_ab != (0, 0):
                pt = s12.eye_unpack(*exp_ab)
                assert pt and rect[0] <= pt[0] <= rect[0] + rect[2] and rect[1] <= pt[1] <= rect[1] + rect[3], \
                    "Leserbedingung (Punkt im Gesichtsrechteck) verletzt"
            state = exp_s
            m += 1
    return (f"(a) CAVE4D, Verfeinerung aus: {n} Frames bitgleich CAVE4C/s13.ref_step ({n_calls} Glue-Aufrufe, Kontext "
            f"geprueft); Stub verschiebt: {m} Frames == ref_step_d, Punkt stets im Gesichtsrechteck")


# ---------------------------------------------------------------------------
# CAVEV2 (armemu)
# ---------------------------------------------------------------------------
def d_chk(w1, w2):
    return w1 ^ w2 ^ MAGIC_D


def ref_ver2(diag, r10b, e2d, lv_ok, ver=s14.VERSION_TXT):
    full = s14.ref_ver(diag, r10b, [0] * 12, lv_ok, ver)
    if not lv_ok:
        return full
    head = full[:full.rindex(b" ") + 1]
    chk, w1, w2 = e2d
    if d_chk(w1, w2) != chk:
        w1, w2 = 0, 0x4E
    u, r = min(w1 & 0xFFFF, 99), min(w1 >> 16, 99)
    gch = w2 & 0xFF
    if not 0x41 <= gch <= 0x5A:
        gch = 0x4E
    t = min((w2 >> 8) & 0xFF, 15)
    return head + b"%02d/%02d" % (u, r) + bytes([gch]) + b"%X" % t


def selftest_ver2(code, n=2000, seed=148):
    rnd = random.Random(seed)
    samples = set()
    D = s14
    for i in range(n):
        lv_ok = rnd.random() > 0.1
        w1 = rnd.choice((0, ord(rnd.choice(D.GATES + "L")) | rnd.randrange(100) << 8 | rnd.getrandbits(16) << 16))
        w2, w3, w4 = rnd.getrandbits(32), rnd.getrandbits(32), rnd.getrandbits(16)
        diag = (D.diag_chk(w1, w2, w3, w4) if rnd.random() > 0.1 else rnd.getrandbits(32), w1, w2, w3, w4)
        cnt = rnd.choice((rnd.randrange(10) | rnd.randrange(10) << 8, rnd.getrandbits(32)))
        r10b = (D.cnt_chk(D.R10B_OFF, cnt) if rnd.random() > 0.1 else rnd.getrandbits(32), cnt)
        e1 = rnd.choice((rnd.randrange(100) | rnd.randrange(100) << 16, rnd.getrandbits(32)))
        e2 = rnd.choice((ord(rnd.choice("AQGKSBCPRTN")) | rnd.randrange(16) << 8 | rnd.randrange(256) << 16,
                         rnd.getrandbits(32)))
        e2d = (d_chk(e1, e2) if rnd.random() > 0.15 else rnd.getrandbits(32), e1, e2)
        cpu = Cpu({CAVE_V2: code}, hooks={D.F_HDR: D.mk_hook(0x0200015C)})
        cpu.r = [0x4000 + k for k in range(16)]
        cpu.r[13], cpu.r[14] = SP0, HOOK_VER + 4
        before = list(cpu.r)
        cpu.load(0x0200015C + 8, D.VERSION_TXT)
        cpu.load(SP0 + 0x10, b"Ver:0.00\0\0\0\0" + b"0.00\0\0\0\0" + b"0.00\0\0\0\0")
        D.setup_lvs(cpu, lv_ok)
        cpu.load(D.LVS + D.DIAG_OFF, struct.pack("<5I", *diag))
        cpu.load(D.LVS + D.R10B_OFF, struct.pack("<II", *r10b))
        cpu.load(D.LVS + EYE2D_OFF, struct.pack("<3I", *[x & M32 for x in e2d]))
        cpu.run(CAVE_V2, {HOOK_VER + 4})
        D.check_callee_saved(cpu, before, SP0)
        assert cpu.r[0] == SP0 + 0xC
        cpu.load(SP0 + 0x14, D.rdmem(cpu, cpu.r[0] + 8, 4))
        buf = D.rdmem(cpu, SP0 + 0x10, 20)
        assert b"\0" in buf
        txt = buf.split(b"\0")[0]
        exp = ref_ver2(diag, r10b, e2d, lv_ok)
        assert txt == exp, (txt, exp)
        assert set(txt[4:]) <= D.ALLOWED_CHARS and len(txt) - 4 <= 15, txt
        fw = D.foreign_writes(cpu, SP0 - 40, SP0)
        assert all(SP0 + 0x14 <= a < SP0 + 0x24 for a, *_ in fw), [hex(a) for a, *_ in fw]
        if len(samples) < 6:
            samples.add(txt.decode())
    return f"CAVEV2: {n} Faelle == Referenz, Zeichenvorrat ok, <=15 Zeichen; Beispiele {sorted(samples)}"


# ---------------------------------------------------------------------------
# Python-Referenz des C-Glues (unabhaengig geschrieben, gleiche Integer-Semantik)
# ---------------------------------------------------------------------------
def sdiv(a, b):
    q = abs(a) // abs(b)
    return q if (a >= 0) == (b > 0) else -q


def s16(v):
    v &= 0xFFFF
    return v - 0x10000 if v & 0x8000 else v


class Mem:
    """Speicherbild fuer Referenz und unicorn: Regionen {basis: bytearray}."""
    def __init__(self):
        self.reg = {}

    def add(self, base, size, fill=0):
        self.reg[base] = bytearray([fill]) * size if fill else bytearray(size)
        return base

    def find(self, a, n):
        for b, d in self.reg.items():
            if b <= a and a + n <= b + len(d):
                return d, a - b
        return None, None

    def rd(self, a, n):
        d, o = self.find(a, n)
        assert d is not None, f"Referenz liest ungemappt {a:#x}"
        return int.from_bytes(d[o:o + n], "little")

    def wr(self, a, n, v):
        d, o = self.find(a, n)
        assert d is not None, f"Referenz schreibt ungemappt {a:#x}"
        d[o:o + n] = (v & ((1 << (8 * n)) - 1)).to_bytes(n, "little")

    def r32(self, a): return self.rd(a, 4)
    def r16(self, a): return self.rd(a, 2)
    def r8(self, a): return self.rd(a, 1)


def eye_params(src):
    import eye_ref
    return dict(eye_ref.DEFAULT, CONF_THR=CONF_THR[src], EMIN=EMIN)


def ptr_ok(p, span):
    return p % 4 == 0 and DRAM_LO <= p < DRAM_HI and span <= DRAM_HI - p


def q_of(v, qd, fd):
    return (((v * qd) & M32) + (fd >> 1) + 0x80) // (fd << 8)


def ref_box(src, x8, y8, w8, h8, geo):
    """FD-Q8-Augenrechteck -> (bx,by,bw,bh, cxq4,cyq4, sx8,sy8) im Bild der Quelle (Integer, wie C)."""
    fdW, fdH, hd, vd, offX, offY, cW, cH = geo
    cx8, cy8 = x8 + (w8 >> 1), y8 + (h8 >> 1)
    if src == 1:
        cx = hd * (offX * 256 + 128 + sdiv((cx8 - 128) * (cW - 1), fdW - 1))
        cy = vd * (offY * 256 + 128 + sdiv((cy8 - 128) * (cH - 1), fdH - 1))
        sx = hd * ((w8 * (cW - 1)) // (fdW - 1))
        sy = vd * ((h8 * (cH - 1)) // (fdH - 1))
    else:
        cx, cy, sx, sy = cx8, cy8, w8, h8
    if sx <= 0 or sy <= 0:
        return None
    bw, bh = (sx + 128) >> 8, (sy + 128) >> 8
    return ((cx - bw * 128 + 128) >> 8, (cy - bh * 128 + 128) >> 8, bw, bh, cx >> 4, cy >> 4, sx, sy)


def ref_measure(mem, ctx, src, sel, otm, img_of):
    """Spiegel von measure() in eye2_glue.c. otm(): naechster tk_get_otm-Wert (rc, ms). img_of(addr, n) -> bytes.
    Rueckgabe (Grund, dx, dy, info)."""
    import eye_ref
    lvs = ctx["lvs"]
    info = {}
    fds = mem.r32(lvs + 0x9740)
    if not ptr_ok(fds, 0x100): return "Q", 0, 0, info
    fdW, fdH, W, H = (mem.r16(fds + o) for o in (0x30, 0x32, 0x34, 0x36))
    hd, vd = mem.r8(fds + 0x38), mem.r8(fds + 0x39)
    offX, offY, cW, cH = (mem.r32(fds + o) for o in (0x3c, 0x40, 0x44, 0x48))
    QW, QH = mem.r16(fds + 0x64), mem.r16(fds + 0x66)
    if fdW != mem.r16(fds + 0xb8) or fdH != mem.r16(fds + 0xba): return "G", 0, 0, info
    if not (32 <= fdW <= 480 and 16 <= fdH <= 480 and 0 < QW <= 8192 and 0 < QH <= 8192): return "G", 0, 0, info
    if src == 1:
        if not (64 <= W <= 8192 and 64 <= H <= 8192 and 1 <= hd <= 63 and 1 <= vd <= 63): return "G", 0, 0, info
        if not (2 <= cW <= 4096 and 2 <= cH <= 4096 and offX <= 4096 and offY <= 4096): return "G", 0, 0, info
        if (offX + cW) * hd > W or (offY + cH) * vd > H: return "G", 0, 0, info
    elif fdW % 8:
        return "G", 0, 0, info
    fdls = mem.r32(fds + 0x20)
    if not ptr_ok(fdls, 0x30): return "Q", 0, 0, info
    cnt = mem.r32(fdls + 0x28)
    if cnt > 16 or ctx["midx"] >= cnt or sel > 1: return "K", 0, 0, info
    raw = mem.r32(fds + 0x4c)
    if not ptr_ok(raw, 16 * 0x60): return "Q", 0, 0, info
    e = raw + ctx["midx"] * 0x60
    if mem.r32(e + 0x4c) != mem.r32(ctx["rec"] + 0x14): return "K", 0, 0, info
    er, qr = e + (0x10 if sel else 0x20), ctx["rec"] + (0x2c if sel else 0x1c)
    x8, y8 = s32(mem.r32(er)), s32(mem.r32(er + 4))
    w8, h8 = mem.r32(er + 8), mem.r32(er + 12)
    if (q_of(max(x8, 0), QW, fdW), q_of(max(y8, 0), QH, fdH), q_of(w8, QW, fdW), q_of(h8, QH, fdH)) != \
            tuple(mem.r32(qr + 4 * k) for k in range(4)):
        return "K", 0, 0, info
    if not (0 < w8 <= 480 * 256 and 0 < h8 <= 480 * 256 and -480 * 256 <= x8 <= 480 * 256 and -480 * 256 <= y8 <= 480 * 256):
        return "K", 0, 0, info
    b = ref_box(src, x8, y8, w8, h8, (fdW, fdH, hd, vd, offX, offY, cW, cH))
    if b is None: return "S", 0, 0, info
    bx, by, bw, bh, cxq4, cyq4, sx8, sy8 = b
    info["box"] = b
    if max(bw, bh) < EMIN: return "S", 0, 0, info
    p = eye_params(src)
    if src == 1:
        P = mem.r32(lvs + 0x94e0)
        if not ptr_ok(P, 0x110): return "Q", 0, 0, info
        if (mem.r16(P + 6), mem.r16(P + 8), mem.r16(P + 0xfc), mem.r16(P + 0xfe)) != (W, H, W, H): return "G", 0, 0, info
        if mem.r8(P + 0x108) != 0 or mem.r8(P + 0xe) != 2: return "G", 0, 0, info
        stride, bufh = mem.r16(P + 0xa), mem.r16(P + 0xc)
        if stride < W or bufh < H or stride > 8192: return "G", 0, 0, info
        voff = (bufh - H) >> 1
        if mem.r8(lvs + 0x9d7c) in (0x19, 0x1a):
            voff = mem.r16(lvs + 0xd262)
        if voff > 8192: return "G", 0, 0, info
        plane = mem.r32(lvs + 0x9ba4)
        if plane == 0 or plane > 0x1790 * 0xFA0 or ((voff + H) * stride + 64) & M32 > plane: return "G", 0, 0, info
        if mem.r16(lvs + 0x94ee) > 1: return "R", 0, 0, info
        rc, t0 = otm()                                   # Zeitstempel vor i0 (fd3-Fixrunde)
        if rc: return "T", 0, 0, info
        i0 = mem.r32(lvs + 0x9b10)
        if i0 > 3: return "R", 0, 0, info
        buf = mem.r32(lvs + 0x9b00 + 4 * i0)
        if not ptr_ok(buf, plane): return "Q", 0, 0, info
        info["img"] = (buf, voff * stride, stride, W, H)
        img = img_of(buf + voff * stride, (H - 1) * stride + W)
        xq, yq, conf, ok, dbg = eye_ref.eye_refine(img, stride, W, H, bx, by, bw, bh, p)
        i1, buf1 = ctx["after"](mem, i0)
        if i1 > 3 or ((i1 - i0) & 3) > 1 or buf1 != buf: return "R", 0, 0, info
        rc, t1 = otm()
        if rc: return "T", 0, 0, info
        if ((t1 - t0) & M32) > TMAX_MS: return "T", 0, 0, info
    else:
        sl = mem.r32(FD_SLOT)
        if not ptr_ok(sl, 4): return "Q", 0, 0, info
        desc = mem.r32(sl)
        if ((desc - FD_DESC0) & M32) not in (0, 0x30, 0x60, 0x90): return "Q", 0, 0, info
        if mem.r32(desc) != 0x30: return "Q", 0, 0, info
        y = mem.r32(desc + 4)
        if not ptr_ok(y, fdW * fdH): return "Q", 0, 0, info
        img = img_of(y, fdW * fdH)
        xq, yq, conf, ok, dbg = eye_ref.eye_refine(img, fdW, fdW, fdH, bx, by, bw, bh, p)
    info["conf"] = conf
    if not ok:
        return ("B" if "reason" in dbg else "C"), 0, 0, info
    dx, dy = sdiv((xq - cxq4) * 4096, sx8), sdiv((yq - cyq4) * 4096, sy8)
    info["res"] = (xq, yq)
    if abs(dx) > DMAX or abs(dy) > DMAX: return "P", 0, 0, info
    return "A", dx, dy, info


def s32(v):
    v &= M32
    return v - (1 << 32) if v & 0x80000000 else v


def ref_glue(mem, ctx, src, otm, img_of):
    """Spiegel von eye2_step(). Aendert mem (EYE2S/EYE2D), Rueckgabe (ex, ey, Grund, info)."""
    lvs = ctx["lvs"]
    S, D = lvs + EYE2S_OFF, lvs + EYE2D_OFF
    rc, ts = otm()
    t_ok = rc == 0
    sel = ctx["ctrl"] & 0xFF
    fresh = not (ctx["ctrl"] >> 24) & 1
    so, sp, fl = mem.r32(S + 4), mem.r32(S + 8), mem.r32(S + 12)
    if mem.r32(S) != so ^ sp ^ fl ^ MAGIC_S or (fl >> 16) & 0xFF != sel or fl & 0xFF0000FC:
        fresh = True
    if fresh:
        so = sp = fl = 0
    ox, oy, px, py = s16(so), s16(so >> 16), s16(sp), s16(sp >> 16)
    have_o, have_p, miss = fl & 1, (fl >> 1) & 1, (fl >> 8) & 0xFF
    r, dx, dy, info = ref_measure(mem, ctx, src, sel, otm, img_of)
    if r == "A":
        miss = 0
        near = have_p and abs(dx - px) < CONFIRM and abs(dy - py) < CONFIRM
        if not have_o:
            if near:
                ox, oy, have_o = dx, dy, 1
        elif abs(dx - ox) > JUMP or abs(dy - oy) > JUMP:
            if near:
                ox, oy = dx, dy
        else:
            ox, oy = dx, dy
        px, py, have_p = dx, dy, 1
    else:
        have_p = 0
        if have_o:
            miss = min(miss + 1, 255)
            if miss >= DROP:
                ox = oy = have_o = miss = 0
            elif miss > HOLD:
                ox -= ox >> 2
                oy -= oy >> 2
        else:
            miss = 0
    if not have_o:
        ox = oy = 0
    ex, ey = ctx["ex"], ctx["ey"]
    if have_o and ctx["wq"] and ctx["hq"]:
        qr = ctx["rec"] + (0x2c if sel else 0x1c)
        aH, aV = mem.r16(ctx["pfds"] + 6), mem.r16(ctx["pfds"] + 8)
        bw = (((mem.r32(qr + 8) * ((aH * ctx["wb"] & M32) // 1000)) & M32) + (ctx["wq"] >> 1)) // ctx["wq"]
        bh = (((mem.r32(qr + 12) * ((aV * ctx["hb"] & M32) // 1000)) & M32) + (ctx["hq"] >> 1)) // ctx["hq"]
        bw, bh = min(bw, 720), min(bh, 720)
        ex = max(0, min(2047, s32(ex) + ((ox * bw + 128) >> 8)))
        ey = max(0, min(2047, s32(ey) + ((oy * bh + 128) >> 8)))
        info["d720"] = ((ox * bw + 128) >> 8, (oy * bh + 128) >> 8)
    fl = have_o | have_p << 1 | miss << 8 | sel << 16
    so, sp = (ox & 0xFFFF) | (oy & 0xFFFF) << 16, (px & 0xFFFF) | (py & 0xFFFF) << 16
    mem.wr(S + 4, 4, so); mem.wr(S + 8, 4, sp); mem.wr(S + 12, 4, fl); mem.wr(S, 4, so ^ sp ^ fl ^ MAGIC_S)
    d1, d2 = mem.r32(D + 4), mem.r32(D + 8)
    if mem.r32(D) != d1 ^ d2 ^ MAGIC_D or d1 & 0xFFFF > 99 or d1 >> 16 > 99:
        d1 = d2 = 0
    used, rej, tmax, tlast = d1 & 0xFFFF, d1 >> 16, (d2 >> 8) & 0xFF, (d2 >> 16) & 0xFF
    if tmax > 15:
        tmax = 0
    if r == "A":
        used = (used + 1) % 100
    else:
        rej = (rej + 1) % 100
    if t_ok:
        rc, te = otm()
        if rc == 0:
            dt = (te - ts) & M32
            tlast = min(dt, 255)
            if dt > tmax:
                tmax = min(dt, 15)
    d1, d2 = used | rej << 16, ord(r) | tmax << 8 | tlast << 16
    mem.wr(D + 4, 4, d1); mem.wr(D + 8, 4, d2); mem.wr(D, 4, d1 ^ d2 ^ MAGIC_D)
    info.update(o=(ox, oy), have_o=have_o, reason=r)
    return ex & M32, ey & M32, r, info


# ---------------------------------------------------------------------------
# Szenario-Generator (Speicherbild wie zur Laufzeit) + unabhaengiges Fliesskommamodell der Koordinaten
# ---------------------------------------------------------------------------
L_LVS = 0x40100000
A_FDS, A_RAW, A_FDLS, A_P = 0x40200000, 0x40210000, 0x40220000, 0x40230000
A_FDIMG = 0x40500000
A_FB = 0x48000000
STK_LO, STK_SP = 0x40E00000, 0x40F00000
# 1.58 (notes/stage_fd3.md 16): Adress-Layouts fuer die Tests der HIRAM-Blobs. Am Body (1.56) lag die AHFD-Rohliste
# bei 0x84E8..0x87D5 (Kernel-Region 2 0x80020000..0xBFFFFFFF). Jedes Layout mischt hohe und niedrige Adressen; je
# eine Struktur endet genau an 0xC0000000 (fds: HC, fdls: HB, raw: HA, P: HD, Puffer+Ebene: HF, Block: HE). HS/HX
# legen Strukturen bzw. den Bildpuffer UEBER 0x80000000 (kommt am Body nicht vor: Region 1 endet 0x7FB00000) -
# reiner Test auf Vorzeichenvergleiche/int32-Arithmetik mit Adressen im uebersetzten Code.
# Felder: fds, raw, fdls, P, fb (Puffer des aktuellen Slots), heap (Testhalde fd3-Block), heap0 (erste malloc-
# Adresse, None = heap), maps (zusaetzlich gemappte Fenster).
PLANE_MAX = 0x1790 * 0xFA0
LAYOUTS = {
    "LOW": dict(fds=0x40200000, raw=0x40210000, fdls=0x40220000, P=0x40230000, fb=0x48000000, heap=0x40540000,
                heap0=None, maps=[]),
    "HA": dict(fds=0xBFF00000, raw=0xBFFFFA00, fdls=0xBFF20000, P=0xBFF30000, fb=0xBC000000, heap=0xBFF40000,
               heap0=None, maps=[(0xBC000000, 0x3F00000), (0xBFF00000, 0x100000)]),
    "HB": dict(fds=0x40200000, raw=0x80020000, fdls=0xBFFFFFD0, P=0x40230000, fb=0x80100000, heap=0x40540000,
               heap0=None, maps=[(0x80000000, 0x100000), (0x80100000, 0x2000000), (0xBFF00000, 0x100000)]),
    "HC": dict(fds=0xBFFFFF00, raw=0x40210000, fdls=0x40220000, P=0x9C000000, fb=0x48000000, heap=0x9C100000,
               heap0=None, maps=[(0x48000000, 0x2000000), (0x9C000000, 0x200000), (0xBFF00000, 0x100000)]),
    "HD": dict(fds=0x9C000000, raw=0x9C010000, fdls=0x9C020000, P=0xBFFFFEF0, fb=0xA0000000, heap=0xBFF00000,
               heap0=None, maps=[(0x9C000000, 0x100000), (0xA0000000, 0x2000000), (0xBFF00000, 0x100000)]),
    "HE": dict(fds=0x80020000, raw=0x80020100, fdls=0x80020700, P=0x80020800, fb=0xB0000000, heap=0xBFFF0000,
               heap0=0xBFFFFC00, maps=[(0x80000000, 0x100000), (0xB0000000, 0x2000000), (0xBFF00000, 0x100000)]),
    "HF": dict(fds=0xBFF00000, raw=0xBFF10000, fdls=0xBFF20000, P=0xBFF30000, fb=0xC0000000 - PLANE_MAX,
               heap=0xBFF40000, heap0=None, maps=[(0xBE800000, 0x1700000), (0xBFF00000, 0x100000)]),
    "HS": dict(fds=0x7FFFFC00, raw=0x7FFFFD00, fdls=0x80000300, P=0x80000400, fb=0x90000000, heap=0x80010000,
               heap0=None, maps=[(0x7FF00000, 0x200000), (0x90000000, 0x2000000)]),
    "HX": dict(fds=0x40200000, raw=0x40210000, fdls=0x40220000, P=0x40230000, fb=0x7FF00000, heap=0x40540000,
               heap0=None, maps=[(0x7FF00000, 0x2000000)]),
}
HI_LAYOUTS = ("LOW", "HA", "HB", "HC", "HD", "HE", "HF", "HS", "HX")


def set_layout(name, hiram):
    """Setzt die Adress-Globalen dieses Moduls (Scene/Uni/Referenz lesen sie zur Laufzeit) und DRAM_HI der Referenz
    (0xC0000000 fuer HIRAM-Blobs). Rueckgabe: vorheriger Zustand (fuer restore_layout)."""
    g = globals()
    old = {k: g[k] for k in ("A_FDS", "A_RAW", "A_FDLS", "A_P", "A_FB", "DRAM_HI")}
    old["EXTRA_MAPS"] = list(EXTRA_MAPS)
    lay = LAYOUTS[name]
    g.update(A_FDS=lay["fds"], A_RAW=lay["raw"], A_FDLS=lay["fdls"], A_P=lay["P"], A_FB=lay["fb"],
             DRAM_HI=0xC0000000 if hiram else 0x80000000)
    EXTRA_MAPS[:] = lay["maps"]
    return old


def restore_layout(old):
    old = dict(old)
    EXTRA_MAPS[:] = old.pop("EXTRA_MAPS")
    globals().update(old)


# Hauptframe-Deskriptoren aus eye2_image_source.md 1b: (W, H, Stride, Puffer-H)
GEOMS = [(2000, 1332, 2016, 1332), (2000, 1124, 2016, 1332), (2000, 800, 2016, 800), (2000, 676, 2016, 800),
         (2000, 570, 2016, 570), (2000, 482, 2016, 570), (2000, 442, 2016, 442), (2000, 362, 2016, 362),
         (2000, 306, 2016, 306), (6000, 1090, 6016, 3996)]


def fds_geom(W, H, aH=800, aV=666):
    """Modell von FUN_02752074 (Capstone 0x02752074..0x02752460, Seitenverhaeltnis 1:1, Querformat)."""
    r8, r5 = W, H
    A, B = r8 * 100, r5 * 100
    s = max(A // 320, B // 240)
    fw, fh = A // s, B // s
    hd, vd = W // (2 * fw), H // (2 * fh)
    if hd == 0:
        hd, vd = 2, vd + 2
    elif hd == 1:
        hd, vd = 2, vd + 1
    dW, dH = W // hd, H // vd
    offX = (W * (1000 - aH) // 2000) // hd
    offY = max(8, H * (1000 - aV) // 2000) // vd
    cW, cH = (dW - 2 * offX) & ~1, (dH - 2 * offY) & ~1
    fdW = fw & ~1
    fdH = (int(cH * fdW * vd / (hd * cW)) + 1) & ~1
    return dict(fdW=fdW, fdH=fdH, W=W, H=H, hd=hd, vd=vd, offX=offX, offY=offY, cW=cW, cH=cH)


def fd2lv(u, fd, dec, off, crop):
    """Unabhaengiges Fliesskommamodell: FD stetig (Pixel j = [j,j+1)) -> Bild stetig. Dezimierung als
    Blockmittel (dezimiertes Pixel k = [k*dec, (k+1)*dec)), Crop in dezimierten Einheiten, Resizer
    'align corners' (Pixelmitten j <-> j*(crop-1)/(fd-1))."""
    return dec * (off + 0.5 + (u - 0.5) * (crop - 1) / (fd - 1))


def lv2fd(X, fd, dec, off, crop):
    return (X / dec - off - 0.5) * (fd - 1) / (crop - 1) + 0.5


class Scene:
    """Ein Speicherbild fuer einen FD-Durchlauf (alle Felder, die CAVE4D/EYE2C lesen)."""
    def __init__(self, src, rnd, nr, geom=None, E_fd=None, qw=None):
        self.src, self.rnd, self.nr = src, rnd, nr
        W, H, stride, bufh = geom or rnd.choice(GEOMS)
        self.fg = fds_geom(W, H, aV=rnd.choice([666, 800]))
        fg = self.fg
        self.stride, self.bufh, self.voff = stride, bufh, (bufh - H) >> 1
        self.QW = qw or rnd.choice([720, 1280, 1920, 640])
        self.QH = max(1, self.QW * fg["fdH"] // fg["fdW"])
        self.g = dict(aH=800, aV=rnd.choice([666, 788, 800]), Wb=720, Hb=rnd.choice([480, 405]), Wq=self.QW,
                      Hq=self.QH, ox=0, oy=0, crop=rnd.random() < 0.2)
        if self.g["Hb"] == 405:
            self.g["oy"] = 38
        if self.g["crop"]:
            self.g["Wb"], self.g["Hb"] = (self.g["Wb"] * 20 + 9) // 18, (self.g["Hb"] * 20 + 9) // 18
        self.midx = rnd.randrange(3)
        self.cnt = self.midx + 1 + rnd.randrange(2)
        self.fid = rnd.getrandbits(16)
        # Gesicht in FD-Pixeln
        lo = 9 if src == 2 else 5
        E = E_fd if E_fd else rnd.uniform(max(lo, 6), 20 if src == 2 else 22)
        self.E_fd = E
        fw = E / 0.227
        self.face = [rnd.uniform(fw * 0.6, fg["fdW"] - fw * 0.6), rnd.uniform(fw * 0.6, fg["fdH"] - fw * 0.6), fw]
        self.yaw = rnd.uniform(-0.3, 0.3)
        self.eyeP = [None, None]
        self.jit = None
        self.time = rnd.randrange(1 << 20)

    def eyes_fd(self):
        fx, fy, fw = self.face
        out = []
        for side in (-1, 1):
            out.append((fx + side * fw * 0.2 + self.yaw * fw * 0.1, fy - 0.12 * fw))
        return out

    def step_motion(self):
        fg = self.fg
        fx, fy, fw = self.face
        fx = min(max(fx + self.rnd.uniform(-0.3, 0.3), fw * 0.6), fg["fdW"] - fw * 0.6)
        fy = min(max(fy + self.rnd.uniform(-0.3, 0.3), fw * 0.6), fg["fdH"] - fw * 0.6)
        self.face = [fx, fy, fw]

    def build(self, state, s_words, d_words, off_e=0.25, draw=True, rejitter=True):
        """Speicherbild + CAVE4C-Eingaben. Rueckgabe dict."""
        import synth_eye
        rnd, fg, src = self.rnd, self.fg, self.src
        m = Mem()
        m.add(L_LVS, 0xE000)
        m.add(A_FDS, 0x100); m.add(A_RAW, 16 * 0x60); m.add(A_FDLS, 0x30); m.add(A_P, 0x110)
        m.add(0x4041E800, 0x100); m.add(0x404A7900, 0x200)
        m.add(STK_LO, STK_SP - STK_LO + 0x100)
        L = L_LVS
        # fds
        for o, v in ((0x30, fg["fdW"]), (0x32, fg["fdH"]), (0x34, fg["W"]), (0x36, fg["H"]),
                     (0x64, self.QW), (0x66, self.QH), (0xb8, fg["fdW"]), (0xba, fg["fdH"])):
            m.wr(A_FDS + o, 2, v)
        m.wr(A_FDS + 0x38, 1, fg["hd"]); m.wr(A_FDS + 0x39, 1, fg["vd"])
        for o, k in ((0x3c, "offX"), (0x40, "offY"), (0x44, "cW"), (0x48, "cH")):
            m.wr(A_FDS + o, 4, fg[k])
        m.wr(A_FDS + 0x20, 4, A_FDLS); m.wr(A_FDS + 0x4c, 4, A_RAW); m.wr(A_FDLS + 0x28, 4, self.cnt)
        m.wr(L + 0x9740, 4, A_FDS)
        # Rohliste + Q-Records (alle Eintraege; Hauptgesicht midx)
        for i in range(16):
            m.wr(A_RAW + i * 0x60 + 0x4c, 4, rnd.getrandbits(32))
        fx, fy, fw = self.face
        e = A_RAW + self.midx * 0x60
        m.wr(e + 0x4c, 4, self.fid)
        q8 = lambda v: int(round(v * 256))
        m.wr(e, 4, q8(fx - fw / 2) & M32); m.wr(e + 4, 4, q8(fy - fw / 2) & M32)
        m.wr(e + 8, 4, q8(fw)); m.wr(e + 12, 4, q8(fw))
        lids, truth, boxes = self.eyes_fd(), [], []
        if rejitter or self.jit is None:
            self.jit = []
            for j in range(2):
                a, r = rnd.uniform(0, 2 * math.pi), off_e * self.E_fd * math.sqrt(rnd.random())
                self.jit.append((r * math.cos(a), r * math.sin(a), self.E_fd * rnd.uniform(0.9, 1.1)))
        for j, (lx, ly) in enumerate(lids):
            jx, jy, Eb = self.jit[j]
            bx, by = lx + jx - Eb / 2, ly + jy - Eb / 2
            boxes.append((q8(bx), q8(by), q8(Eb), q8(Eb)))
            off = 0x20 if j == 0 else 0x10
            for k, v in enumerate(boxes[-1]):
                m.wr(e + off + 4 * k, 4, v & M32)
        R = L + 0x9DD4 + self.midx * 0x3C
        rd = lambda o: s32(m.r32(e + o))
        fdW, fdH = fg["fdW"], fg["fdH"]
        recq = lambda o: [q_of(max(rd(o), 0), self.QW, fdW), q_of(max(rd(o + 4), 0), self.QH, fdH),
                          q_of(m.r32(e + o + 8), self.QW, fdW), q_of(m.r32(e + o + 12), self.QH, fdH)]
        face_q = recq(0)
        eyes_q = [recq(0x20), recq(0x10)]
        rec = dict(x=face_q[0], y=face_q[1], w=face_q[2], h=face_q[3], id=self.fid, e=eyes_q)
        for k, v in enumerate(face_q):
            m.wr(R + 4 * k, 4, v)
        m.wr(R + 0x14, 4, self.fid)
        for j, base in enumerate((0x1C, 0x2C)):
            for k in range(4):
                m.wr(R + base + 4 * k, 4, eyes_q[j][k])
        rect = s13.face_rect(rec, self.g)
        X, Y, W_, H_ = rect
        for off, v in ((0x8352, X), (0x8354, Y), (0x8356, W_), (0x8358, H_), (0x835A, 0x1234), (0x835C, 0x4321)):
            m.wr(L + off, 2, v)
        for k, v in enumerate(state):
            m.wr(L + s13.STATE_OFF + 4 * k, 4, v)
        for k, v in enumerate(s_words):
            m.wr(L + EYE2S_OFF + 4 * k, 4, v)
        for k, v in enumerate(d_words):
            m.wr(L + EYE2D_OFF + 4 * k, 4, v)
        P8 = L + 0x8F70
        m.wr(P8 + 6, 2, self.g["aH"]); m.wr(P8 + 8, 2, self.g["aV"])
        m.wr(L + 0x9D80, 1, 1 if self.g["crop"] else 0)
        # Bild
        W, H = fg["W"], fg["H"]
        if src == 1:
            for o, v in ((6, W), (8, H), (0xa, self.stride), (0xc, self.bufh), (0xfc, W), (0xfe, H)):
                m.wr(A_P + o, 2, v)
            m.wr(A_P + 0xe, 1, 2); m.wr(A_P + 0x108, 1, 0)
            m.wr(L + 0x94e0, 4, A_P)
            m.wr(L + 0x94ee, 2, rnd.choice([0, 1]))
            m.wr(L + 0x9d7c, 1, rnd.choice([0, 3, 7]))
            m.wr(L + 0x9ba4, 4, 0x1790 * 0xFA0)
            idx = rnd.randrange(4)
            m.wr(L + 0x9b10, 4, idx); m.wr(L + 0x9b14, 4, (idx + 2) & 3)
            for k in range(4):
                m.wr(L + 0x9b00 + 4 * k, 4, A_FB if k == idx else 0x50000000 + 0x100000 * k)
            plane = bytearray(b"\x80") * ((self.voff + H) * self.stride)
            for j, (lx, ly) in enumerate(lids):
                if not draw:
                    break
                Xl = fd2lv(lx, fdW, fg["hd"], fg["offX"], fg["cW"])
                Yl = fd2lv(ly, fdH, fg["vd"], fg["offY"], fg["cH"])
                El = self.E_fd * fg["hd"] * (fg["cW"] - 1) / (fdW - 1)
                if self.eyeP[j] is None:
                    self.eyeP[j] = synth_eye.rand_params(rnd, "open")
                pw, ph = int(2.0 * El), int(2.6 * El) + 8   # 2E: Augen kacheln
                x0, y0 = int(round(Xl - pw / 2)), int(round(Yl - ph / 2))
                im, (ix, iy), Rp = synth_eye.render(self.eyeP[j], El, pw, ph, Xl - x0, Yl - y0, sigma=0.0,
                                                    noise=2.0, rnd=self.nr, ss=2)
                truth.append((x0 + ix, y0 + iy, Rp))
                for yy in range(ph):
                    Y_ = y0 + yy
                    if 0 <= Y_ < H:
                        xa, xb = max(0, x0), min(W, x0 + pw)
                        if xa < xb:
                            o = (self.voff + Y_) * self.stride
                            plane[o + xa:o + xb] = im[yy, xa - x0:xb - x0].tobytes()
            img = dict(base=A_FB, data=plane)
        else:
            m.wr(FD_SLOT, 4, 0x4041E8C0)
            k = rnd.randrange(3)
            m.wr(0x4041E8C0, 4, FD_DESC0 + 0x30 * k)
            m.wr(FD_DESC0 + 0x30 * k, 4, 0x30); m.wr(FD_DESC0 + 0x30 * k + 4, 4, A_FDIMG)
            import numpy as np
            fim = np.full((fdH, fdW), 128, np.uint8)
            for j, (lx, ly) in enumerate(lids):
                if not draw:
                    break
                if self.eyeP[j] is None:
                    self.eyeP[j] = synth_eye.rand_params(rnd, "open")
                El = self.E_fd
                pw, ph = int(2.0 * El), int(2.6 * El) + 8                  # 2E: Augen kacheln (Abstand 2E)
                x0, y0 = int(round(lx - pw / 2)), int(round(ly - ph / 2))
                im, (ix, iy), Rp = synth_eye.render(self.eyeP[j], El, pw, ph, lx - x0, ly - y0, noise=2.0,
                                                    rnd=self.nr, ss=4)
                truth.append((x0 + ix, y0 + iy, Rp))
                ya, yb, xa, xb = max(0, y0), min(fdH, y0 + ph), max(0, x0), min(fdW, x0 + pw)
                if ya < yb and xa < xb:
                    fim[ya:yb, xa:xb] = im[ya - y0:yb - y0, xa - x0:xb - x0]
            img = dict(base=A_FDIMG, data=bytearray(fim.tobytes()))
        return dict(mem=m, rec=rec, rect=rect, img=img, truth=truth, lids=lids, boxes=boxes)


# ---------------------------------------------------------------------------
# unicorn: Gesamtlauf HEYEC-Einsprung -> CAVE4D -> Glue -> EYE2C -> 0x02664088
# ---------------------------------------------------------------------------
class Uni:
    def __init__(self, cave4d, blob):
        from unicorn import Uc, UC_ARCH_ARM, UC_MODE_ARM, UC_PROT_READ, UC_PROT_EXEC, UC_PROT_ALL
        rom = bytearray((ROOT / "build/fwdc230b_dec.bin").read_bytes()[:0x1000000])
        rom[CAVE_E4D - ROM_BASE:CAVE_E4D - ROM_BASE + len(cave4d)] = cave4d
        rom[EYE2C_ADDR - ROM_BASE:EYE2C_ADDR - ROM_BASE + len(blob)] = blob
        bxlr = bytes.fromhex("1eff2fe1")
        for a in (FW_OTM, FW_INVAL):              # Firmware-Stubs: Wirkung in Python (Hooks), dann bx lr
            rom[a - ROM_BASE:a - ROM_BASE + 4] = bxlr
        self.uc = uc = Uc(UC_ARCH_ARM, UC_MODE_ARM)
        uc.mem_map(ROM_BASE, 0x1000000, UC_PROT_READ | UC_PROT_EXEC)
        uc.mem_write(ROM_BASE, bytes(rom))
        self.blob_end = EYE2C_ADDR + len(blob)
        for base, size in ((0x40000000, 0x00600000), (STK_LO, 0x110000)) + tuple(EXTRA_MAPS or [(A_FB, 0x01000000)]):
            uc.mem_map(base, size, UC_PROT_ALL)

    def run(self, sc, src, regs, otm_seq, inject=None, count=True, ring_inject=None):
        """Ein Durchlauf. otm_seq: Liste (rc, ms) je tk_get_otm-Aufruf. inject: (n, fn(uc)) nach n Bildlesezugriffen.
        Rueckgabe dict (Register, Speicher, Statistik)."""
        from unicorn import (UC_HOOK_CODE, UC_HOOK_MEM_READ, UC_HOOK_MEM_WRITE, UC_HOOK_BLOCK,
                             UC_HOOK_MEM_UNMAPPED, UcError)
        from unicorn.arm_const import (UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_SP, UC_ARM_REG_LR, UC_ARM_REG_PC,
                                       UC_ARM_REG_CPSR)
        uc = self.uc
        uc.ctl_remove_cache(ROM_BASE, ROM_BASE + 0x1000000)   # Hooks wirken nur auf neu uebersetzte Bloecke
        m = sc["mem"]
        for base, d in m.reg.items():
            uc.mem_write(base, bytes(d))
        img = sc["img"]
        uc.mem_write(img["base"], bytes(img["data"]))
        L = L_LVS
        fbase, flen = img["base"], len(img["data"])
        mask = bytearray(flen) if src == 1 else None
        st = dict(ins=0, sp_min=STK_SP, reads_img=0, inval=[], otm=0, errors=[], writes=[], idx_reads=0, inj_at=None)
        otm_it = iter(otm_seq)
        hooks = []
        ar = []                                       # erlaubte Lesebereiche
        ptr = lambda a: m.rd(a, 4) if m.find(a, 4)[0] is not None else None
        fds = ptr(L + 0x9740)
        ar += [(L, L + 0xE000), (STK_LO, STK_SP + 0x100), (ROM_BASE, ROM_BASE + 0x1000000)]
        img_ok = False
        if fds is not None and ptr_ok(fds, 0x100) and m.find(fds, 0x100)[0] is not None:
            ar.append((fds, fds + 0x100))
            for o, span in ((0x20, None), (0x4c, 16 * 0x60)):
                q = ptr(fds + o)
                if q is not None and ptr_ok(q, span or 0x30):
                    ar.append((q + (0x28 if span is None else 0), q + (0x2c if span is None else span)))
        Pp = ptr(L + 0x94e0)
        if src == 1 and Pp is not None and ptr_ok(Pp, 0x110):
            ar.append((Pp, Pp + 0x110))
        if src == 2:
            ar.append((FD_SLOT, FD_SLOT + 4))
            sl = ptr(FD_SLOT)
            if sl is not None and ptr_ok(sl, 4):
                ar.append((sl, sl + 4))
                dsc = ptr(sl)
                if dsc is not None and ((dsc - FD_DESC0) & M32) in (0, 0x30, 0x60, 0x90):
                    ar.append((dsc, dsc + 8))
                    img_ok = m.rd(dsc, 4) == 0x30 and m.rd(dsc + 4, 4) == fbase
        ar.sort()

        def h_otm(uc_, addr, size, ud):
            st["otm"] += 1
            rc, ms = next(otm_it)
            p = uc_.reg_read(UC_ARM_REG_R0)
            if not (STK_LO <= p and p + 8 <= STK_SP):
                st["errors"].append(f"otm-Puffer ausserhalb Stack {p:#x}")
            if rc == 0:
                uc_.mem_write(p, struct.pack("<II", 0, ms & M32))
            uc_.reg_write(UC_ARM_REG_R0, rc & M32)

        def h_inval(uc_, addr, size, ud):
            a, n = uc_.reg_read(UC_ARM_REG_R0), uc_.reg_read(UC_ARM_REG_R1)
            st["inval"].append((a, n))
            buf = fbase
            if n == 0 or a < buf or a % 32 or a + n > buf + flen:
                st["errors"].append(f"Invalidate ausserhalb/len0 {a:#x}+{n:#x}")
                return
            hi = min(flen, ((a + n + 31) & ~31) - buf)
            mask[a - buf:hi] = b"\x01" * (hi - (a - buf))

        def h_read(uc_, acc, addr, size, value, ud):
            if fbase <= addr < fbase + flen:
                st["reads_img"] += 1
                if src == 1 and not mask[addr - fbase] and addr - fbase >= 32:
                    st["errors"].append(f"Bildlesen ohne vorheriges Invalidate {addr:#x}")
                if src == 2 and not img_ok:
                    st["errors"].append(f"FD-Bild gelesen trotz ungueltigem Deskriptor {addr:#x}")
                if inject and st["reads_img"] == inject[0]:
                    inject[1](uc_)
                return
            if addr == L + 0x9b10:
                st["idx_reads"] += 1
            i = bisect.bisect_right(ar, (addr, M32)) - 1
            if i < 0 or not (ar[i][0] <= addr and addr + size <= ar[i][1]):
                st["errors"].append(f"Lesen ausserhalb erlaubter Bereiche {addr:#x}")

        allowed_w = [(L + s13.STATE_OFF, L + s13.STATE_OFF + 24), (L + 0x835A, L + 0x835C + 2),
                     (L + EYE2S_OFF, L + EYE2S_OFF + 16), (L + EYE2D_OFF, L + EYE2D_OFF + 12),
                     (STK_SP - 1024 - FR - GL - 64, STK_SP)]

        def h_write(uc_, acc, addr, size, value, ud):
            if STK_LO <= addr < STK_SP:
                st["sp_min"] = min(st["sp_min"], addr)
            if addr in (L + 0x835B, L + 0x835D) or not any(a <= addr and addr + size <= b for a, b in allowed_w):
                st["errors"].append(f"Schreiben ausserhalb {addr:#x} n={size}")
            st["writes"].append(addr)

        def h_block(uc_, addr, size, ud):
            st["ins"] += size // 4
            # Ring-Weiterschaltung (LV-Task verdraengt FDS) an zufaelliger Stelle nach dem ersten Indexlesen
            if ring_inject and st["inj_at"] is None and st["ins"] >= ring_inject[0] and st["idx_reads"] >= 1:
                i = struct.unpack("<I", bytes(uc_.mem_read(L + 0x9b10, 4)))[0]
                uc_.mem_write(L + 0x9b10, struct.pack("<I", (i + ring_inject[1]) & 3))
                st["inj_at"] = st["idx_reads"]

        def h_unm(uc_, acc, addr, size, value, ud):
            st["errors"].append(f"ungemappter Zugriff {addr:#x}")
            return False
        hooks.append(uc.hook_add(UC_HOOK_CODE, h_otm, begin=FW_OTM, end=FW_OTM))
        hooks.append(uc.hook_add(UC_HOOK_CODE, h_inval, begin=FW_INVAL, end=FW_INVAL))
        hooks.append(uc.hook_add(UC_HOOK_MEM_READ, h_read))
        hooks.append(uc.hook_add(UC_HOOK_MEM_WRITE, h_write))
        hooks.append(uc.hook_add(UC_HOOK_MEM_UNMAPPED, h_unm))
        hooks.append(uc.hook_add(UC_HOOK_BLOCK, h_block))   # immer: TB-Cache wird unten ohnehin geleert
        for i, v in enumerate(regs):
            if i < 13:
                uc.reg_write(UC_ARM_REG_R0 + i, v & M32)
        uc.reg_write(UC_ARM_REG_SP, STK_SP)
        uc.reg_write(UC_ARM_REG_LR, 0xDEADBEE0)
        try:
            uc.emu_start(CAVE_E4D, EYE_RET, count=5_000_000)
        except UcError as ex:
            st["errors"].append(f"unicorn: {ex} pc={uc.reg_read(UC_ARM_REG_PC):#x}")
        finally:
            for h in hooks:
                uc.hook_del(h)
        st["pc"] = uc.reg_read(UC_ARM_REG_PC)
        st["regs"] = [uc.reg_read(UC_ARM_REG_R0 + i) for i in range(13)] + [uc.reg_read(UC_ARM_REG_SP)]
        rdw = lambda a: struct.unpack("<I", bytes(uc.mem_read(a, 4)))[0]
        st["state"] = [rdw(L + s13.STATE_OFF + 4 * k) for k in range(6)]
        st["ab"] = (struct.unpack("<H", bytes(uc.mem_read(L + 0x835A, 2)))[0],
                    struct.unpack("<H", bytes(uc.mem_read(L + 0x835C, 2)))[0])
        st["S"] = [rdw(L + EYE2S_OFF + 4 * k) for k in range(4)]
        st["D"] = [rdw(L + EYE2D_OFF + 4 * k) for k in range(3)]
        st["otm_left"] = sum(1 for _ in otm_it)
        return st


def init_regs(sc, rnd):
    g = sc["g"]
    regs = [rnd.getrandbits(32) for _ in range(13)]
    regs[4], regs[5], regs[6], regs[7] = g["Wb"], g["Hb"], L_LVS + 0x8F70, L_LVS
    regs[8], regs[9], regs[10], regs[11] = g["Hq"], g["Wq"], sc["midx"], 0x5A5A1234
    return regs


def caller_frame(m, g):
    sp = STK_SP
    frame = {4: g["ox"], 0x14: g["oy"], 0x30: 0, 0x34: 0, 0x3c: L_LVS + 0x9DD4, 0x40: L_LVS + 0x9D80}
    for k in range(0, 0x48, 4):
        m.wr(sp + k, 4, frame.get(k, 0xDEAD0000 + k))


def run_case(uni, scn, b, src, state, rnd, otm_seq, inject=None, after=None, count=True, ring_inject=None):
    """Fuehrt einen Durchlauf in unicorn und in der Referenz aus, vergleicht bitgenau. Rueckgabe (st, ref)."""
    m = b["mem"]
    caller_frame(m, scn.g)
    sc = dict(mem=m, img=b["img"], g=scn.g, midx=scn.midx)
    regs = init_regs(sc, rnd)
    st = uni.run(sc, src, regs, otm_seq, inject, count, ring_inject)
    if ring_inject and st["inj_at"] == 1:          # zwischen i0- und i1-Lesen weitergeschaltet
        kk = ring_inject[1]
        after = lambda mm, i0: ((i0 + kk) & 3, mm.r32(L_LVS + 0x9b00 + 4 * i0))
    # Referenz
    otm_it = iter(otm_seq)
    data, base = b["img"]["data"], b["img"]["base"]
    img_of = lambda a, n: bytes(data[a - base:a - base + n])
    info_box = {}

    def meas(ex, ey, sel, ctrl):
        ctx = dict(lvs=L_LVS, wb=scn.g["Wb"], hb=scn.g["Hb"], wq=scn.g["Wq"], hq=scn.g["Hq"], pfds=L_LVS + 0x8F70,
                   rec=L_LVS + 0x9DD4 + scn.midx * 0x3C, midx=scn.midx, ctrl=ctrl, ex=ex, ey=ey,
                   after=after or (lambda mm, i0: (mm.r32(L_LVS + 0x9b10), mm.r32(L_LVS + 0x9b00 + 4 * i0))))
        nx, ny, r, info = ref_glue(m, ctx, src, lambda: next(otm_it), img_of)
        info_box.update(info, sel=sel, ex0=ex, ey0=ey, ex=nx, ey=ny)
        return nx, ny
    exp_state, exp_ab = ref_step_d(state, b["rec"], b["rect"], scn.g, meas)
    errs = list(st["errors"])
    if st["pc"] != EYE_RET:
        errs.append(f"pc {st['pc']:#x}")
    for i in (4, 5, 6, 7, 8, 9, 10, 11):
        if st["regs"][i] != regs[i] & M32:
            errs.append(f"r{i} nicht erhalten")
    if st["regs"][13] != STK_SP:
        errs.append("sp nicht erhalten")
    S_ref = [m.r32(L_LVS + EYE2S_OFF + 4 * k) for k in range(4)]
    D_ref = [m.r32(L_LVS + EYE2D_OFF + 4 * k) for k in range(3)]
    if (st["state"], st["ab"]) != (exp_state, exp_ab):
        errs.append(f"CAVE4C-Zustand/Ausgabe emu {st['ab']} ref {exp_ab}")
    if st["S"] != S_ref or st["D"] != D_ref:
        errs.append(f"EYE2S/D emu {list(map(hex, st['S'] + st['D']))} ref {list(map(hex, S_ref + D_ref))}")
    if exp_ab != (0, 0):
        pt = s12.eye_unpack(*exp_ab)
        R = b["rect"]
        if not (pt and R[0] <= pt[0] <= R[0] + R[2] and R[1] <= pt[1] <= R[1] + R[3]):
            errs.append("Leserbedingung verletzt")
    assert not errs, f"Abweichung: {errs[:6]}"
    return st, dict(state=exp_state, ab=exp_ab, info=info_box)


def otm_default(rnd, t0, n=6):
    seq, t = [], t0
    for _ in range(n):
        t += rnd.randrange(0, 2)
        seq.append((0, t))
    return seq


def fresh_words(rnd):
    return [rnd.getrandbits(32) for _ in range(4)], [rnd.getrandbits(32) for _ in range(3)]


def selftest_chain(uni, src, n_seq, n_frames, seed):
    """(b) Gesamtlauf in unicorn gegen die Python-Referenz, Sequenzen mit Zustand ueber Frames."""
    import numpy as np
    rnd = random.Random(seed)
    nr = np.random.default_rng(seed)
    from collections import Counter
    reasons, faults, ring_pos = Counter(), Counter(), Counter()
    err_ref, err_box, n_ok, ins_max, stk_max, ins_list = [], [], 0, 0, 0, []
    for sq in range(n_seq):
        scn = Scene(src, rnd, nr)
        state = [0] * 6 if sq % 2 else [rnd.getrandbits(32) for _ in range(6)]
        S, D = fresh_words(rnd)
        for fr in range(n_frames):
            b = scn.build(state, S, D, off_e=rnd.choice([0.1, 0.2, 0.3]))
            seq, ri = otm_default(rnd, scn.time), None
            if rnd.random() < 0.35:                   # Stoerung im laufenden Betrieb (mehr Verwerfungsgruende)
                mm, L = b["mem"], L_LVS
                f = rnd.choice(["ring", "ring", "otm", "94ee", "pw", "tid", "cnt"] if src == 1 else
                               ["otm", "tid", "cnt", "desc"])
                faults[f] += 1
                if f == "ring":
                    ri = (rnd.randrange(0, 200_000), rnd.randrange(1, 4))
                elif f == "otm":
                    seq[rnd.randrange(4)] = (-1, 0)
                elif f == "94ee":
                    mm.wr(L + 0x94ee, 2, 2)
                elif f == "pw":
                    mm.wr(A_P + 6, 2, mm.r16(A_P + 6) ^ 1)
                elif f == "tid":
                    mm.wr(A_RAW + scn.midx * 0x60 + 0x4c, 4, scn.fid ^ 0x100)
                elif f == "cnt":
                    mm.wr(A_FDLS + 0x28, 4, scn.midx)
                elif f == "desc":
                    mm.wr(mm.r32(0x4041E8C0), 4, 0)
            st, ref = run_case(uni, scn, b, src, state, rnd, seq, ring_inject=ri)
            if ri:
                ring_pos[st["inj_at"]] += 1
            scn.time += 33
            state = ref["state"]
            S, D = st["S"], st["D"]
            info = ref["info"]
            r = info.get("reason")
            if r:
                reasons[r] += 1
            ins_max = max(ins_max, st["ins"])
            ins_list.append(st["ins"])
            stk_max = max(stk_max, STK_SP - st["sp_min"])
            if r == "A" and "res" in info and info["sel"] < len(b["truth"]):
                tx, ty, Rp = b["truth"][info["sel"]]
                xq, yq = info["res"]
                bx, by, bw, bh, cxq4, cyq4, sx8, sy8 = info["box"]
                err_ref.append(math.hypot(xq / 16 - tx, yq / 16 - ty) / Rp)
                err_box.append(math.hypot(cxq4 / 16 - tx, cyq4 / 16 - ty) / Rp)
                n_ok += 1
            scn.step_motion()
    med = lambda v: float(np.median(v)) if v else float("nan")
    return dict(frames=n_seq * n_frames, reasons=dict(reasons), faults=dict(faults), ring_pos=dict(ring_pos), ok=n_ok, err_ref=med(err_ref), err_box=med(err_box),
                p90_ref=float(np.quantile(err_ref, 0.9)) if err_ref else float("nan"),
                ins_max=ins_max, ins_med=int(np.median(ins_list)), stk_max=stk_max)


def selftest_faults(uni, src, seed):
    """(c) Fehlerinjektion: jeder Fall frisch (EYE2S Muell -> Neustart) -> Ausgabe == Stufe 13 (s13.ref_step),
    erwarteter Grund, keine Zugriffe ausserhalb (run_case prueft Lesen/Schreiben/Register)."""
    import numpy as np
    rnd = random.Random(seed)
    nr = np.random.default_rng(seed)
    L = L_LVS
    cases = []

    def F(name, reason, mut=None, inject=None, after=None, otm=None, keep=False, geom=None):
        cases.append((name, reason, mut, inject, after, otm, keep, geom))
    W32 = lambda a, v: (lambda b: b["mem"].wr(a, 4, v))
    W16 = lambda a, v: (lambda b: b["mem"].wr(a, 2, v))
    W8 = lambda a, v: (lambda b: b["mem"].wr(a, 1, v))
    inj = dict(hit=False, last=False)
    F("fds=0", "Q", W32(L + 0x9740, 0))
    F("fds unaligned", "Q", W32(L + 0x9740, A_FDS + 2))
    F("fds < DRAM", "Q", W32(L + 0x9740, 0x3FFFFFF0))
    F("fds >= DRAM_HI", "Q", W32(L + 0x9740, DRAM_HI))
    F("fdW != fds+0xb8", "G", W16(A_FDS + 0xb8, 321))
    F("fdW=0", "G", lambda b: (b["mem"].wr(A_FDS + 0x30, 2, 0), b["mem"].wr(A_FDS + 0xb8, 2, 0)))
    F("QW=0", "G", W16(A_FDS + 0x64, 0))
    F("Sensor-W=0 (fds+0x34)", "G" if src == 1 else None, W16(A_FDS + 0x34, 0))
    F("Sensor-H=0 (fds+0x36)", "G" if src == 1 else None, W16(A_FDS + 0x36, 0))
    F("fdls=0", "Q", W32(A_FDS + 0x20, 0))
    F("cnt=0", "K", W32(A_FDLS + 0x28, 0))
    F("cnt>16", "K", W32(A_FDLS + 0x28, 17))
    F("raw=0", "Q", W32(A_FDS + 0x4c, 0))
    F("raw unaligned", "Q", W32(A_FDS + 0x4c, A_RAW + 1))
    F("Track-ID", "K", "tid")
    F("Muell EYE2S/EYE2D", None, None, keep=True)
    if src == 1:
        F("hd=0", "G", W8(A_FDS + 0x38, 0))
        F("vd=0", "G", W8(A_FDS + 0x39, 0))
        F("offX+cW>W/hd", "G", W32(A_FDS + 0x3c, 4000))
        F("cW=1", "G", W32(A_FDS + 0x44, 1))
        F("P=0", "Q", W32(L + 0x94e0, 0))
        F("P unaligned", "Q", W32(L + 0x94e0, A_P + 2))
        F("P+6 != W", "G", W16(A_P + 6, 1999))
        F("P+0xfe != H", "G", W16(A_P + 0xfe, 1))
        F("Pillarbox P+0x108", "G", W8(A_P + 0x108, 1))
        F("Format != 2", "G", W8(A_P + 0xe, 1))
        F("Stride < W", "G", W16(A_P + 0xa, 100))
        F("Stride 65535 (Ueberlauf)", "G", W16(A_P + 0xa, 0xFFFF))
        F("Stride 65535 + voff-Muell 0x19", "G", lambda b: (b["mem"].wr(A_P + 0xa, 2, 0xFFFF), b["mem"].wr(L + 0x9d7c, 1, 0x19), b["mem"].wr(L + 0xd262, 2, 0xFFFF)))
        F("Stride 65535 + voff 2 (0x1a)", "G", lambda b: (b["mem"].wr(A_P + 0xa, 2, 0xFFFF), b["mem"].wr(L + 0x9d7c, 1, 0x1a), b["mem"].wr(L + 0xd262, 2, 2)))
        F("voff 8193 (0x19)", "G", lambda b: (b["mem"].wr(L + 0x9d7c, 1, 0x19), b["mem"].wr(L + 0xd262, 2, 8193)))
        F("Puffer-H < H", "G", W16(A_P + 0xc, 10))
        F("Ebene 0", "G", W32(L + 0x9ba4, 0))
        F("Ebene zu klein", "G", W32(L + 0x9ba4, 4096))
        F("voff (0x9d7c=0x19) riesig", "G", lambda b: (b["mem"].wr(L + 0x9d7c, 1, 0x19), b["mem"].wr(L + 0xd262, 2, 0xFFFF)))
        F("Ring steht 0x94ee=2", "R", W16(L + 0x94ee, 2))
        F("Index 4", "R", W32(L + 0x9b10, 4))
        F("Index 0xFFFFFFFF", "R", W32(L + 0x9b10, 0xFFFFFFFF))
        F("Puffer 0", "Q", lambda b: b["mem"].wr(L + 0x9b00 + 4 * b["mem"].r32(L + 0x9b10), 4, 0))
        F("Puffer unaligned", "Q", lambda b: b["mem"].wr(L + 0x9b00 + 4 * b["mem"].r32(L + 0x9b10), 4, A_FB + 1))
        F("otm-Fehler t0", "T", otm=[(0, 100), (-1, 0), (0, 101), (0, 102)])
        F("otm-Fehler t1", "T", otm=[(0, 100), (0, 100), (-1, 0), (0, 102)])
        F("Rechnung+Verdraengung 25 ms", "T", otm=[(0, 100), (0, 100), (0, 125), (0, 126)])
        F("4x weitergeschaltet (Aliasing) 140 ms", "T", otm=[(0, 100), (0, 100), (0, 240), (0, 241)],
          inject=(50, lambda uc: None))
        # 1.58: Die Referenz folgt dem Emulator nur, wenn die Injektion (n-tes Bildlesen) wirklich stattfand; liest
        # eye_refine weniger (Box am Rand -> 'B'), bleibt der Ring (vorher Fehlalarm je nach Zufallsszene/Adresse).
        # Fand sie statt, muss bei +2/+3 und Pufferwechsel 'R' herauskommen (Pruefung unten, inj["last"]).
        def _ring_inj(kk):
            def f(uc):
                inj["hit"] = True
                uc.mem_write(L + 0x9b10, struct.pack("<I", (struct.unpack("<I", bytes(uc.mem_read(L + 0x9b10, 4)))[0] + kk) & 3))
            return f

        def _ring_after(kk):
            def f(mm, i0):
                h = inj["last"] = inj["hit"]
                inj["hit"] = False
                return ((i0 + kk) & 3) if h else mm.r32(L + 0x9b10), mm.r32(L + 0x9b00 + 4 * i0)
            return f
        for k in (1, 2, 3):
            F(f"Ring +{k} waehrend der Rechnung", None, inject=(200, _ring_inj(k)), after=_ring_after(k))

        def _ptr_inj(uc):
            inj["hit"] = True
            uc.mem_write(L + 0x9b00 + 4 * struct.unpack("<I", bytes(uc.mem_read(L + 0x9b10, 4)))[0],
                         struct.pack("<I", 0x50F00000))

        def _ptr_after(mm, i0):
            h = inj["last"] = inj["hit"]
            inj["hit"] = False
            return mm.r32(L + 0x9b10), 0x50F00000 if h else mm.r32(L + 0x9b00 + 4 * i0)
        F("Pufferzeiger waehrend der Rechnung", None, inject=(100, _ptr_inj), after=_ptr_after)
        F("6000x1090 (Lupe?)", None, geom=GEOMS[-1])
    else:
        F("slot=0", "Q", W32(FD_SLOT, 0))
        F("desc fremd", "Q", W32(0x4041E8C0, FD_DESC0 + 0x10))
        F("desc[0] != 0x30", "Q", lambda b: b["mem"].wr(b["mem"].r32(0x4041E8C0), 4, 0x31))
        F("Y=0", "Q", lambda b: b["mem"].wr(b["mem"].r32(0x4041E8C0) + 4, 4, 0))
        F("fdW%8", "G", lambda b: (b["mem"].wr(A_FDS + 0x30, 2, 324), b["mem"].wr(A_FDS + 0xb8, 2, 324)))
    # Rand/Groesse/Bild
    F("Auge am Bildrand", None, mut="edge")
    F("Auge ausserhalb", "B", mut="outside")
    F("Auge zu klein", "S", mut="small", geom=GEOMS[0])
    F("Augenbox w8=0 (Q != Roh)", "K", mut="w0")
    F("Q-Record != Rohliste", "K", mut="qmis")
    F("leeres Bild (Konfidenz)", "C", mut="blank")
    F("Gesichtsrechteck W=0", None, mut="W0")
    # 1.58: Spanne ragt um 4 B ueber DRAM_HI (Zeiger selbst < DRAM_HI) -> weiterhin 'Q' (am Ende: Zufallsfolge der
    # aelteren Faelle bleibt unveraendert)
    F("fds-Spanne ueber DRAM_HI", "Q", W32(L + 0x9740, DRAM_HI - 0x100 + 4))
    F("fdls-Spanne ueber DRAM_HI", "Q", W32(A_FDS + 0x20, DRAM_HI - 0x30 + 4))
    F("raw-Spanne ueber DRAM_HI", "Q", W32(A_FDS + 0x4c, DRAM_HI - 0x600 + 4))
    if src == 1:
        F("P-Spanne ueber DRAM_HI", "Q", W32(L + 0x94e0, DRAM_HI - 0x110 + 4))
        F("Puffer+Ebene ueber DRAM_HI", "Q", lambda b: b["mem"].wr(L + 0x9b00 + 4 * b["mem"].r32(L + 0x9b10), 4,
                                                                  DRAM_HI - b["mem"].r32(L + 0x9ba4) + 4))
        F("Puffer = DRAM_HI", "Q", lambda b: b["mem"].wr(L + 0x9b00 + 4 * b["mem"].r32(L + 0x9b10), 4, DRAM_HI))
    n = 0
    seen = {}
    for name, reason, mut, inject, after, otm, keep, geom in cases:
        for rep in range(3):
            scn = Scene(src, rnd, nr, geom=geom)
            draw = mut != "blank"
            if mut == "small":
                scn.E_fd = 1.2 if src == 1 else 6.0
                scn.face[2] = scn.E_fd / 0.227
            state = [0] * 6
            S, D = fresh_words(rnd)
            b = scn.build(state, S, D, draw=draw)
            mm = b["mem"]
            if callable(mut):
                mut(b)
            elif mut in ("edge", "outside"):
                e = A_RAW + scn.midx * 0x60
                for off in (0x20, 0x10):
                    x8 = -200 * 256 if mut == "outside" else 0
                    mm.wr(e + off, 4, x8 & M32)
                    mm.wr(e + off + 4, 4, x8 & M32)
                fix_records(scn, b)
            elif mut == "w0":
                mm.wr(A_RAW + scn.midx * 0x60 + 0x28, 4, 0)
                mm.wr(A_RAW + scn.midx * 0x60 + 0x18, 4, 0)
            elif mut == "qmis":
                R = L + 0x9DD4 + scn.midx * 0x3C
                for base in (0x1C, 0x2C):
                    mm.wr(R + base, 4, mm.r32(R + base) + 1)
                b["rec"]["e"] = [[mm.r32(R + base + 4 * k) for k in range(4)] for base in (0x1C, 0x2C)]
                b["rect"] = s13.face_rect(b["rec"], scn.g)
            elif mut == "W0":
                mm.wr(L + 0x8356, 2, 0)
                b["rect"] = (b["rect"][0], b["rect"][1], 0, b["rect"][3])
            if mut == "tid":
                mm.wr(A_RAW + scn.midx * 0x60 + 0x4c, 4, scn.fid ^ 1)
            seq = otm if otm else otm_default(rnd, 1000)
            seq = list(seq) + [(0, 2000)] * 4
            try:
                st, ref = run_case(uni, scn, b, src, state, rnd, seq, inject, after)
            except AssertionError as ex:
                raise AssertionError(f"{name} (rep {rep}): {ex}")
            r = ref["info"].get("reason")
            if after is not None and inj["last"] and name != "Ring +1 waehrend der Rechnung":
                assert r == "R", f"{name}: Injektion erfolgt, Grund {r} != R"
            inj["last"] = False
            exp13 = s13.ref_step(state, b["rec"], b["rect"], scn.g)
            if reason is not None:
                assert r == reason, f"{name}: Grund {r} != {reason}"
            if r != "A" and r is not None:
                assert (ref["state"], ref["ab"]) == exp13, f"{name}: Ausgabe != Stufe 13"
            seen.setdefault(name, set()).add(r)
            n += 1
    return n, len(cases), seen


def fix_records(scn, b):
    """Q-Records/Gesichtsrechteck nach Aenderung der Rohliste neu berechnen (Konsistenz wie die Firmware)."""
    mm, fg, L = b["mem"], scn.fg, L_LVS
    e = A_RAW + scn.midx * 0x60
    R = L + 0x9DD4 + scn.midx * 0x3C
    for roff, qoff in ((0x20, 0x1C), (0x10, 0x2C)):
        x8, y8 = s32(mm.r32(e + roff)), s32(mm.r32(e + roff + 4))
        v = [q_of(max(x8, 0), scn.QW, fg["fdW"]), q_of(max(y8, 0), scn.QH, fg["fdH"]),
             q_of(mm.r32(e + roff + 8), scn.QW, fg["fdW"]), q_of(mm.r32(e + roff + 12), scn.QH, fg["fdH"])]
        for k in range(4):
            mm.wr(R + qoff + 4 * k, 4, v[k])
    b["rec"]["e"] = [[mm.r32(R + base + 4 * k) for k in range(4)] for base in (0x1C, 0x2C)]
    b["rect"] = s13.face_rect(b["rec"], scn.g)
    X, Y, W, H = b["rect"]
    for off, v in ((0x8352, X), (0x8354, Y), (0x8356, W), (0x8358, H)):
        mm.wr(L + off, 2, v)


def selftest_temporal(uni, src, seed):
    """Zeitliche Logik gezielt: Bestaetigung, Halten 5, Abklingen, Abwurf 15, Reset bei Augenwechsel/Muell."""
    import numpy as np
    rnd = random.Random(seed)
    nr = np.random.default_rng(seed)
    import synth_eye
    scn = Scene(src, rnd, nr, geom=GEOMS[0], E_fd=12 if src == 1 else 16)
    scn.face = [scn.fg["fdW"] / 2, scn.fg["fdH"] / 2, scn.E_fd / 0.227]
    for j in range(2):
        P = synth_eye.rand_params(rnd, "open")
        P.update(glasses=False, hair=False, brow=False, glint=False, roll=0.0)
        scn.eyeP[j] = P
    state = [0] * 6
    S, D = [0] * 4, [0] * 3
    log = []
    for fr in range(26):
        blank = 4 <= fr < 4 + DROP + 2
        b = scn.build(state, S, D, off_e=0.2, draw=not blank, rejitter=fr == 0)
        st, ref = run_case(uni, scn, b, src, state, rnd, otm_default(rnd, 5000 + 33 * fr), count=False)
        state, S, D = ref["state"], st["S"], st["D"]
        i = ref["info"]
        log.append((i.get("reason"), i.get("have_o"), (S[3] >> 8) & 0xFF, i.get("o")))
    hv = [x[1] for x in log]
    assert hv[0] == 0 and hv[1] == 1, f"2-Frame-Bestaetigung {log[:3]}"
    ms = [x[2] for x in log[4:4 + DROP]]
    assert ms[:DROP - 1] == list(range(1, DROP)) and hv[4 + DROP - 1] == 0, f"Halten/Abwurf {log}"
    o_hold = log[3][3]
    assert all(log[4 + k][3] == o_hold for k in range(HOLD)), "Halten: o unveraendert"
    dec = tuple(v - (v >> 2) for v in o_hold)
    assert log[4 + HOLD][3] == dec, f"Abklingen {log[4 + HOLD][3]} != {dec}"
    assert log[4 + DROP + 2][1] == 0 and log[-1][1] == 1, f"Neustart nach Abwurf {log[-6:]}"
    return f"zeitliche Logik ({'Hi-Res' if src == 1 else 'FD'}): Bestaetigung im 2. Frame, {HOLD} Frames Halten, Abklingen, Abwurf nach {DROP}"


def selftest_worst(uni, src, seed):
    """(d) Worst Case: Augenkante ueber den ganzen Bereich (Zellkante c = 1..32), Instruktionen/Stack/Invalidate."""
    import numpy as np
    rnd = random.Random(seed)
    nr = np.random.default_rng(seed)
    rows = []
    sizes = [5, 6, 8, 10, 12, 13, 14, 16, 18, 20, 24, 28, 34, 40] if src == 1 else [9, 10, 12, 14, 16, 18, 20, 24]
    for E_fd in sizes:
        scn = Scene(src, rnd, nr, geom=GEOMS[0], E_fd=E_fd)
        fw = E_fd / 0.227
        scn.face = [scn.fg["fdW"] / 2, min(max(scn.fg["fdH"] / 2, fw * 0.6), scn.fg["fdH"] - fw * 0.3), fw]
        b = scn.build([0] * 6, [0] * 4, [0] * 3, off_e=0.1)
        st, ref = run_case(uni, scn, b, src, [0] * 6, rnd, otm_default(rnd, 9000))
        lines = sum(((a + n + 31) // 32) - a // 32 for a, n in st["inval"])
        rows.append((E_fd, ref["info"].get("box", (0, 0, 0))[2], ref["info"].get("reason"), st["ins"],
                     STK_SP - st["sp_min"], len(st["inval"]), lines, st["reads_img"]))
    return rows


def selftest_coords():
    """(e) Koordinatenformel (Integer, wie C; Gleichheit C==Referenz in (b)) gegen das unabhaengige
    Fliesskommamodell fd2lv/lv2fd fuer alle Geometrien der Bildquellen-Notiz, hin und zurueck."""
    rnd = random.Random(77)
    n, worst, worst_back, worst_size = 0, 0.0, 0.0, 0.0
    for W, H, stride, bufh in GEOMS:
        for aV in (666, 800):
            fg = fds_geom(W, H, aV=aV)
            assert (fg["offX"] + fg["cW"]) * fg["hd"] <= W and (fg["offY"] + fg["cH"]) * fg["vd"] <= H
            geo = (fg["fdW"], fg["fdH"], fg["hd"], fg["vd"], fg["offX"], fg["offY"], fg["cW"], fg["cH"])
            for _ in range(400):
                u, v = rnd.uniform(0, fg["fdW"]), rnd.uniform(0, fg["fdH"])
                e = rnd.uniform(3, 30)
                x8, y8, w8 = int(round((u - e / 2) * 256)), int(round((v - e / 2) * 256)), int(round(e * 256))
                b = ref_box(1, x8, y8, w8, w8, geo)
                cu, cv = (x8 + (w8 >> 1)) / 256, (y8 + (w8 >> 1)) / 256
                X = fd2lv(cu, fg["fdW"], fg["hd"], fg["offX"], fg["cW"])
                Y = fd2lv(cv, fg["fdH"], fg["vd"], fg["offY"], fg["cH"])
                dx, dy = b[4] / 16 - X, b[5] / 16 - Y
                worst = max(worst, abs(dx), abs(dy))
                assert abs(dx) <= (fg["hd"] + 16) / 256 + 1 / 16 and abs(dy) <= (fg["vd"] + 16) / 256 + 1 / 16, (W, H, dx, dy)
                ub = lv2fd(b[4] / 16, fg["fdW"], fg["hd"], fg["offX"], fg["cW"])
                vb = lv2fd(b[5] / 16, fg["fdH"], fg["vd"], fg["offY"], fg["cH"])
                worst_back = max(worst_back, abs(ub - cu), abs(vb - cv))
                assert abs(ub - cu) < 0.03 and abs(vb - cv) < 0.03
                sx = w8 / 256 * fg["hd"] * (fg["cW"] - 1) / (fg["fdW"] - 1)
                worst_size = max(worst_size, abs(b[6] / 256 - sx))
                assert abs(b[6] / 256 - sx) <= fg["hd"] / 256 + 1e-9
                assert abs((b[0] + b[2] / 2) - b[4] / 16) <= 0.5 + 1 / 16 and abs(b[2] - b[6] / 256) <= 0.5
                n += 1
    # Plausibilitaet: 3:2-Beispiel der Notiz (X = 198 + x_fd*5,01)
    fg = fds_geom(2000, 1332)
    assert (fg["hd"], fg["vd"], fg["offX"], fg["offY"], fg["cW"], fg["cH"], fg["fdW"], fg["fdH"]) == \
        (3, 3, 66, 74, 534, 296, 320, 178), fg
    return (f"(e) Koordinaten: {n} Punkte, {len(GEOMS)} Geometrien x aV 666/800: |Integer - Fliesskomma| <= "
            f"{worst:.3f} LV-px, zurueck <= {worst_back:.4f} FD-px, Kante <= {worst_size:.3f} px; 3:2-Beispiel der Notiz reproduziert")


def selftest_alias(cave4d, blob, n=12, seed=61):
    """fd3-Fixrunde (review_fd3_producer N1), unabhaengig von der Referenz formuliert: Der FDS-Task wird direkt
    nach dem Lesen des Ringindex i0 fuer 70 ms verdraengt, waehrenddessen schaltet der Ring 4x weiter (Aliasing
    mod 4: Index und Slot danach wie vorher). Modell der Uhr: 100 ms bis zum ersten Lesen von lvs+0x9b10, danach
    170 ms. Erwartet: verworfen ('T'), nie 'A'. Gegenprobe: der alte Blob EYE2C2 (Zeitstempel nach i0) uebernimmt."""
    import numpy as np
    from unicorn import UC_HOOK_MEM_READ
    sys.path.insert(0, str(ROOT / "tools"))
    from apply_patch import PATCHES
    old = PATCHES["EYE2C2"][2]
    rnd = random.Random(seed)
    nr = np.random.default_rng(seed)
    res_ = {}
    for name, code in (("neu", blob), ("alt EYE2C2", old)):
        uni = Uni(cave4d, code)
        got = []
        for k in range(n):
            scn = Scene(1, rnd, nr, geom=GEOMS[0], E_fd=12)
            b = scn.build([0] * 6, [0] * 4, [0] * 3, off_e=0.1)
            caller_frame(b["mem"], scn.g)
            sc = dict(mem=b["mem"], img=b["img"], g=scn.g, midx=scn.midx)
            seen = [False]

            class Clock:
                n = 0

                def __iter__(self):
                    return self

                def __next__(self):
                    self.n += 1
                    if self.n > 16:                       # endlich (Uni.run zaehlt den Rest)
                        raise StopIteration
                    return (0, 170 if seen[0] else 100)
            h = uni.uc.hook_add(UC_HOOK_MEM_READ, lambda u_, a_, ad, n_, v_, d_: seen.__setitem__(0, True),
                                begin=L_LVS + 0x9b10, end=L_LVS + 0x9b13)
            try:
                st = uni.run(sc, 1, init_regs(sc, rnd), Clock())
            finally:
                uni.uc.hook_del(h)
            got.append(chr(st["D"][2] & 0xFF))
        res_[name] = got
    assert all(g != "A" for g in res_["neu"]) and "T" in res_["neu"], res_
    return (f"Aliasing-Test (Verdraengung 70 ms + 4 Weiterschaltungen zwischen i0-Lesen und Zeitstempel): EYE2C3 "
            f"Gruende {''.join(res_['neu'])} (nie A); alter Blob EYE2C2 {''.join(res_['alt EYE2C2'])}")


# ---------------------------------------------------------------------------
# --diff: Image-Diff gegen Stufe 44
# ---------------------------------------------------------------------------
def selftest_hiram(res, quick=False):
    """1.58 (notes/stage_fd3.md 16): EYE2C4 (DRAM_HI 0xC0000000) in allen Adress-Layouts (LAYOUTS) gegen die
    Referenz mit DRAM_HI = 0xC0000000: Fehlerinjektion (alle Faelle inkl. Spanne ueber 0xC0000000 -> 'Q'), Kette mit
    Stoerungen, zeitliche Logik und Worst Case. Zusaetzlich: EYE2C4 in LOW == Referenz (wie EYE2C3) und Aliasing-Test."""
    out = []
    blob, cave = res["EYE2C4"][1], res["CAVE4D"][1]
    tot, tot_f = 0, 0
    for k, lay in enumerate(HI_LAYOUTS):
        old = set_layout(lay, True)
        try:
            uni = Uni(cave, blob)
            n, nc, seen = selftest_faults(uni, 1, 131 + k)
            r = selftest_chain(uni, 1, n_seq=3 if quick else 8, n_frames=4 if quick else 6, seed=141 + k)
            # Kette ohne Zeigerfehler: nie 'Q' -> jede Struktur (auch genau bis 0xC0000000 bzw. ueber 0x80000000) akzeptiert
            assert "Q" not in r["reasons"] and "A" in r["reasons"], f"{lay}: {r['reasons']}"
            rows = selftest_worst(uni, 1, 151 + k) if lay in ("LOW", "HF", "HX") else []
            if lay in ("LOW", "HA", "HS"):
                selftest_temporal(uni, 1, 161 + k)
            if lay == "LOW":
                out.append("  " + selftest_alias(cave, blob).replace("EYE2C3", "EYE2C4"))
            ins_w = max([x[3] for x in rows] + [r["ins_max"]])
            assert ins_w <= LIM_INS
            q = "".join(sorted(v for v in seen.get("fds-Spanne ueber DRAM_HI", ()) | seen.get("raw-Spanne ueber DRAM_HI", ())))
            out.append(f"  {lay}: fds {A_FDS:#010x} raw {A_RAW:#010x} fdls {A_FDLS:#010x} P {A_P:#010x} Puffer {A_FB:#010x}: "
                       f"(c) {nc} Arten x3 = {n} == Referenz (Spanne ueber 0xC0000000: {q}); (b) {r['frames']} Frames == "
                       f"Referenz, Gruende {r['reasons']}, verfeinert {r['ok']}; Insn max {ins_w}")
            tot += n + r["frames"]
            tot_f += nc
        finally:
            restore_layout(old)
    return (f"1.58 EYE2C4 (DRAM_HI 0xC0000000) in {len(HI_LAYOUTS)} Adress-Layouts, {tot} Laeufe bitgenau == Referenz:\n"
            + "\n".join(out))


def image_diff(tag, base="s44"):
    a = (ROOT / f"build/fwdc230b_dec_{base}.bin").read_bytes()
    b = (ROOT / f"build/fwdc230b_dec_{tag}.bin").read_bytes()
    runs, i = [], 0
    while i < len(a):
        if a[i] != b[i]:
            j = i
            while j < len(a) and (a[j] != b[j] or (j + 1 < len(a) and a[j + 1] != b[j + 1])):
                j += 1
            if runs and ROM_BASE + i - runs[-1][1] <= 32:
                runs[-1] = (runs[-1][0], ROM_BASE + j)
            else:
                runs.append((ROM_BASE + i, ROM_BASE + j))
            i = j
        i += 1
    allowed = [(0x0200011C, 0x0200011D), (0x02000166, 0x02000168), (0x0202001C, 0x0202001D), (0x02020066, 0x02020068),
               (0x020001F0, 0x020001F4), (0x02663DF0, 0x02663DF4), (0x02327644, 0x02327648),
               (0x02AA0800, 0x02AA1000), (0x02AA1A80, 0x02AA1CC0), (CAVE_E4D, CAVE_E4D + 0x800),
               (CAVE_V2, CAVE_V2 + 0x400), (EYE2C_ADDR, EYE2C_ADDR + 0x3000)]
    bad = [(x, y) for x, y in runs if not any(p <= x and y <= q for p, q in allowed)]
    return runs, bad


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--entries", action="store_true")
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--quick", action="store_true")
    ap.add_argument("--diff", action="store_true")
    a = ap.parse_args()
    if a.diff:
        bad_any = 0
        for tag in ("s48", "s50"):
            runs, bad = image_diff(tag)
            print(f"{tag} vs s44: {len(runs)} Bereiche: " + ", ".join(f"{x:#x}..{y:#x}" for x, y in runs))
            print("  unerwartet: " + (", ".join(f"{x:#x}..{y:#x}" for x, y in bad) if bad else "keine"))
            bad_any += len(bad)
        return 1 if bad_any else 0
    res, info = build()
    ver = version_entries()
    if a.entries:
        for k, v in res.items():
            addr, code, desc = v[:3]
            o = f'bytes.fromhex("{v[3].hex()}")' if len(v) > 3 else f'b"\\xff"*{len(code)}'
            print(f'    "{k}": (0x{addr:08X}, {o}, bytes.fromhex("{code.hex()}"),\n             "{desc}"),')
        for k, (addr, o, n, d) in ver.items():
            bl = lambda x: 'b"' + "".join(f"\\x{c:02x}" if c < 0x20 or c > 0x7e else chr(c) for c in x) + '"'
            print(f'    "{k}": (0x{addr:08X}, {bl(o)}, {bl(n)}, "{d}"),')
        return 0
    if a.check:
        sys.path.insert(0, str(ROOT / "tools"))
        from apply_patch import PATCHES
        bad = 0
        items = {k: (v[0], v[3] if len(v) > 3 else b"\xff" * len(v[1]), v[1]) for k, v in res.items()}
        items.update({k: (x[0], x[1], x[2]) for k, x in ver.items()})
        for k, (addr, orig, code) in items.items():
            p = PATCHES.get(k)
            ok = p is not None and p[0] == addr and p[1] == orig and p[2] == code
            print(f"{k:7} {'OK' if ok else 'MISMATCH'}")
            bad += not ok
        return 1 if bad else 0
    import time
    t0 = time.time()
    for k in ("EYE2C3", "EYE2CF") + HIRAM_BLOBS:
        i = info[k]
        print(f"{k}: {len(res[k][1])} B, {i['insn']} Instruktionen (Code {i['code_bytes']} B), {i['funcs']} Funktionen, "
              f"max sub sp {i['max_sub']}, extern {[hex(x) for x in i['ext']]}, keine Rekursion/VFP/mrc/mcr/svc")
    print(selftest_coords())
    print(selftest_ver2(res["CAVEV2"][1], n=500 if a.quick else 2000))
    print(selftest_a(res["CAVE4D"][1], n_seq=40 if a.quick else 300))
    print(selftest_alias(res["CAVE4D"][1], res["EYE2C3"][1]))
    for name, src in (("EYE2C3", 1), ("EYE2CF", 2)):
        uni = Uni(res["CAVE4D"][1], res[name][1])
        print(selftest_temporal(uni, src, 21 + src))
        n, nc, seen = selftest_faults(uni, src, 31 + src)
        print(f"(c) {name}: {nc} Fehlerarten x3 = {n} Laeufe == Referenz, Ausgabe bei Verwurf == Stufe 13; "
              f"Gruende {dict((k, ''.join(sorted(map(str, v)))) for k, v in seen.items())}")
        r = selftest_chain(uni, src, n_seq=8 if a.quick else 30, n_frames=6 if a.quick else 8, seed=41 + src)
        print(f"(b) {name}: {r['frames']} Frames Hook->Stub->C == Referenz (Zustand, Ausgabe, EYE2S/D, Register, "
              f"Zugriffe); Gruende {r['reasons']}; verfeinert {r['ok']}: Fehler Median {r['err_ref']:.2f} R "
              f"(p90 {r['p90_ref']:.2f}) vs AHFD-Box {r['err_box']:.2f} R; Stoerungen {r['faults']}, "
              f"Ring-Injektion nach Index-Lesen Nr. {r['ring_pos']} (1 = waehrend der Rechnung)")
        rows = selftest_worst(uni, src, 51 + src)
        ins_w = max([x[3] for x in rows] + [r["ins_max"]])
        stk_w = max([x[4] for x in rows] + [r["stk_max"]])
        print(f"(d) {name}: Instruktionen je FD-Frame max {ins_w} (Median Sequenzen {r['ins_med']}) <= {LIM_INS}; "
              f"Stack max {stk_w} B ab Hook-sp (CAVE4D+Glue+C) <= {LIM_STACK}")
        print("    E_fd  E_bild Grund  Insn    Stack Inval-Aufrufe Zeilen Bildlesen")
        for x in rows:
            print(f"    {x[0]:4}  {x[1]:6} {x[2]!s:5} {x[3]:7} {x[4]:5} {x[5]:6} {x[6]:9} {x[7]:7}")
        assert ins_w <= LIM_INS and stk_w <= LIM_STACK
    print(selftest_hiram(res, a.quick))
    for k, v in res.items():
        if k.startswith("EYE2"):
            continue
        addr, code = v[0], v[1]
        print(f"===== {k} @ 0x{addr:08X}  ({len(code)} B)")
    print(f"Selbsttests OK ({time.time() - t0:.0f} s)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
