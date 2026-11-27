#!/usr/bin/env python3
"""
build_stage_looks.py — Stufe "looks" (Ver:1.84): Pentax-Looks Satobi + Gold (aus K-1-FW 2.51) statt Film-Looks.
Basis 1.82 (STAGES["82"] in build_all.py); Deep-Tone-Hebel (CAVEBWA/HSWB, CAVEBWB2/HTON, DTMX, DTCV2) unveraendert.
Belege: notes/k1_looks_satobi_gold.md, notes/stage_looks.md.

  SATMX   Radiant-Ton-Matrix 0x02A2C3C8 (nur obj5) -> Satobi-Matrix (K-1 0x40ACB974). Ersetzt CNMX.
  GLDMX   Landscape-Ton-Matrix 0x02A2C34A (nur obj3) -> Gold-Matrix (K-1 0x40ACB9CE).
          Bleach-Matrix 0x02A2C3B6 bleibt original (CCMX entfaellt).
  GLDCV   Gold-R/G/B-Kurven (3 x 256 u16, K-1 0x40A9AA40..) -> Cave 0x02AA4400 (Daten).
  CAVEGLA/HGLA  FUN_024dd6d4 @0x024DD6F8: bl FUN_02526724 ("Cross aktiv" = pp+0xC0) -> bl CAVEGLA:
          Basis-Ton pp+0x44 == GOLD -> 1, sonst Original (Tail-Call). Nur diese Aufrufstelle.
  CAVEGLB/HGLB  FUN_024dd6d4 @0x024DD764: bl FUN_024d98d0 (Cross-Kurvenzeiger) -> bl CAVEGLB: Original aufrufen
          (Seiteneffekt obj+4 = 0 bleibt), danach bei Basis-Ton GOLD die drei Zeiger auf GLDCV.
          Komposition wie K-1 FUN_40233ef0 (Ton 0x12): Lookup FUN_024dd3ec == FUN_40233c44, Luma 77/150/29.
  CAVEFXL Fx-Zyklus (Slot und Hook FXBW wie CAVEFXB): Natural -> Satobi -> Gold -> Natural, sonst Natural.

  PYTHONPATH=build/pylib:build/pytools python3 tools/cave/build_stage_looks.py            # Listing + Selbsttests
  PYTHONPATH=build/pylib:build/pytools python3 tools/cave/build_stage_looks.py --entries  # Eintraege apply_patch.py
  PYTHONPATH=build/pylib:build/pytools python3 tools/cave/build_stage_looks.py --check    # Vergleich apply_patch.py
"""
import argparse, hashlib, struct, sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import build_stage12 as s12                     # noqa: E402
import build_stage_bw as sbw                    # noqa: E402
from armemu import Cpu                          # noqa: E402

ROOT, ROM_BASE = s12.ROOT, s12.ROM_BASE
asm, dis, branch_target = s12.asm, s12.dis, s12.branch_target
SP0 = 0x40F00000

# Slots (Basis-Ton p0 = pp+0x44, Auswahl FUN_024bb16c). Scan ldr [..,#0x44] + cmp im Bildcode 0x024B0000..0x02530000:
# Sonderwege nur fuer 2 (Portrait), 4 (Vibrant), 7 (Bleach) -> Landscape (3) und Radiant (8) sind sauber.
NATURAL, LANDSCAPE, RADIANT = 0, 3, 8
SATOBI, GOLD = RADIANT, LANDSCAPE
MTX_LANDSCAPE, MTX_RADIANT = 0x02A2C34A, 0x02A2C3C8
# Satobi/Gold-Daten (Matrizen, Gold-Kurven) stehen nicht im Quelltext: sie werden aus der K-1-Firmware 2.51 gelesen
# (fwdc228b.bin von Ricoh, entpackt mit tools/k1_decompress.py nach build/k1/k1_dec.bin) und per sha256 geprueft.
K1_IMG, K1_BASE = ROOT / "build/k1/k1_dec.bin", 0x40000000
K1_SATOBI, K1_GOLD, K1_GOLDCV = 0x40ACB974, 0x40ACB9CE, 0x40A9AA40      # Ton 13 / Ton 18 / R,G,B-Kurven
K1_SHA = {K1_SATOBI: "73d60bcddaefe4d7f7834fe6b925c065cecae9d578420f11e9cc71ab74c7f641",
          K1_GOLD: "2e1624a8ec9f8c58ac492898efe83673bd9a4ff91bddcb31029c0c81e15c9ca2",
          K1_GOLDCV: "66ba2068b77a4f9654a3b50e1deafe9b697da642da9f20a7cdc8bedbfc65f111"}
_K1 = []


def k1_bytes(addr, n):
    if not _K1:
        assert K1_IMG.exists(), f"{K1_IMG} fehlt: K-1 FW 2.51 (fwdc228b.bin) mit tools/k1_decompress.py entpacken"
        _K1.append(K1_IMG.read_bytes())
    b = _K1[0][addr - K1_BASE:addr - K1_BASE + n]
    assert hashlib.sha256(b).hexdigest() == K1_SHA[addr], f"K-1-Daten @0x{addr:08X} passen nicht (falsche Version?)"
    return b


def k1_mtx(addr):
    return struct.unpack("<9h", k1_bytes(addr, 18))
CURVE_N, FULL = 256, 16383

CAVE_FX = sbw.CAVE_FX                            # 0x02AA4000, Hook FXBW unveraendert
CAVE_GLA, CAVE_GLB, CAVE_GLDCV = 0x02AA4200, 0x02AA4240, 0x02AA4400
SLOTS = {CAVE_FX: 0x80, CAVE_GLA: 0x40, CAVE_GLB: 0x80}
GET_CI, SET_CI, CI_EFF = sbw.GET_CI, sbw.SET_CI, sbw.CI_EFF
FX_CYCLE = [(NATURAL, SATOBI), (SATOBI, GOLD), (GOLD, NATURAL)]
FX_DEFAULT = NATURAL
LOOK = {NATURAL: "Natural", SATOBI: "Satobi (Radiant)", GOLD: "Gold (Landscape)"}

# Kurven-Komposition FUN_024dd6d4: r4 = Kurvenobjekt, pp = [r4 + 0x18a18] (Literal 0x024de218)
HOOK_GLA, HOOK_GLA_ORIG, CROSS_GET = 0x024DD6F8, "092401eb", 0x02526724   # bl FUN_02526724 = ldr r0,[r0,#0xc0]
HOOK_GLB, HOOK_GLB_ORIG, CROSS_CV = 0x024DD764, "59f0ffeb", 0x024D98D0    # bl FUN_024d98d0(obj, &r, &g, &b)
PP_OFF, PP_LIT, TONE_OFF = 0x18A18, 0x024DE218, 0x44
# Tonabhaengige Zusatzstufe FUN_024bc108 (Sprungtabelle @0x024BC1FC, [r4+8] = FUN_0254c9f0 + off + 4), Pendant zu
# K-1 FUN_4022c77c: Radiant off +3, K-1 Satobi -1 -> Eintrag 8 auf den Natural-Zweig (mvn r5,#0) umbiegen (Review M1).
HOOK_RADOF, HOOK_RADOF_ORIG, RADOF_TGT = 0x024BC224, "050000ea", 0x024BC228


def gold_curves():
    raw = k1_bytes(K1_GOLDCV, 3 * CURVE_N * 2)
    assert len(raw) == 3 * CURVE_N * 2
    return raw


def pack_mtx(m):
    return struct.pack("<9h", *m)


# ---------------------------------------------------------------------------
# Cave-Quellen
# ---------------------------------------------------------------------------
def src_fx():
    """Einsprung 'b' von FUN_026fbee0 (FXBW), r0 = cam (wie CAVEFXB)."""
    sel = "\n".join(f"    cmp   r0, #{a}\n    moveq r1, #{b}" for a, b in FX_CYCLE)
    return f"""
    push  {{r4, lr}}
    mov   r4, r0
    bl    {GET_CI:#x}                @ r0 = Setting 0x39 (Nutzerwert)
    mov   r1, #{FX_DEFAULT}
{sel}
    mov   r0, r4
    bl    {SET_CI:#x}
    mov   r0, r4
    pop   {{r4, lr}}
    b     {CI_EFF:#x}
"""


def src_gla():
    """'bl' statt FUN_02526724, r0 = pp. Rueckgabe r0 (nur == 0 geprueft). Veraendert nur r0, r1, Flags."""
    return f"""
    ldr   r1, [r0, #{TONE_OFF:#x}]
    cmp   r1, #{GOLD}
    moveq r0, #1
    bxeq  lr
    b     {CROSS_GET:#x}
"""


def src_glb():
    """'bl' statt FUN_024d98d0, r0 = obj (Singleton), r1/r2/r3 = &R/&G/&B, r4 = Kurvenobjekt (Aufrufer).
    Gold: Original NICHT aufrufen (obj+0x14c ist ohne vorheriges Cross Processing 0 -> ldrb [0x1d], Review K1).
    Sonst Tail-Call ins Original (bitgleich). r12 ist an der Aufrufstelle frei (erst @0x024DD780 gesetzt)."""
    return f"""
    movw  r12, #{PP_OFF & 0xFFFF:#x}
    movt  r12, #{PP_OFF >> 16:#x}
    add   r12, r4, r12
    ldr   r12, [r12]                 @ pp = [r4 + 0x18a18]
    ldr   r12, [r12, #{TONE_OFF:#x}]
    cmp   r12, #{GOLD}
    bne   {CROSS_CV:#x}              @ kein Gold: Original (Tail-Call)
    movw  r12, #{CAVE_GLDCV & 0xFFFF:#x}
    movt  r12, #{CAVE_GLDCV >> 16:#x}
    str   r12, [r1]
    add   r12, r12, #0x200
    str   r12, [r2]
    add   r12, r12, #0x200
    str   r12, [r3]
    bx    lr
"""


ROUTINES = [
    ("CAVEFXL", CAVE_FX, src_fx,
     "Cave Fx/RAW (Funktion SR): Custom Image Natural->Radiant(Satobi)->Landscape(Gold)->Natural, sonst Natural; "
     "dann FUN_026f29e0. Ersetzt CAVEFXB (Hook FXBW)"),
    ("CAVEGLA", CAVE_GLA, src_gla,
     "Cave Gold A (statt FUN_02526724 in FUN_024dd6d4): Basis-Ton pp+0x44 == 3 (Landscape=Gold) -> 1 (R/G/B-Kurvenpfad), "
     "sonst pp+0xC0"),
    ("CAVEGLB", CAVE_GLB, src_glb,
     "Cave Gold B (statt FUN_024d98d0 in FUN_024dd6d4): Basis-Ton 3 -> R/G/B-Zeiger auf GLDCV ohne Original (obj+0x14c evtl. 0), sonst Tail-Call Original"),
]
HOOKS = [
    ("RADOF", HOOK_RADOF, HOOK_RADOF_ORIG, f"b {RADOF_TGT:#x}", RADOF_TGT,
     "FUN_024bc108 Sprungtabelle Eintrag 8 (Radiant=Satobi): b +3 -> b -1 (wie K-1 Satobi/Natural)"),
    ("HGLA", HOOK_GLA, HOOK_GLA_ORIG, f"bl {CAVE_GLA:#x}", CAVE_GLA,
     "FUN_024dd6d4: bl FUN_02526724 -> bl CAVEGLA (Gold aktiviert den R/G/B-Kurvenpfad)"),
    ("HGLB", HOOK_GLB, HOOK_GLB_ORIG, f"bl {CAVE_GLB:#x}", CAVE_GLB,
     "FUN_024dd6d4: bl FUN_024d98d0 -> bl CAVEGLB (Gold-Kurven statt Cross-Kurven)"),
]


def data_patches(img):
    rd = lambda a, n: img[a - ROM_BASE:a - ROM_BASE + n]
    cv = gold_curves()
    return [
        ("SATMX", MTX_RADIANT, rd(MTX_RADIANT, 18), pack_mtx(k1_mtx(K1_SATOBI)),
         "Radiant-Ton-Matrix -> Satobi (K-1 FW 2.51, Ton 13); ersetzt CNMX"),
        ("GLDMX", MTX_LANDSCAPE, rd(MTX_LANDSCAPE, 18), pack_mtx(k1_mtx(K1_GOLD)),
         "Landscape-Ton-Matrix -> Gold (K-1 FW 2.51, Ton 18)"),
        ("GLDCV", CAVE_GLDCV, b"\xff" * len(cv), cv,
         "Gold-R/G/B-Kurven (3 x 256 u16, K-1 0x40A9AA40) im Cave"),
    ]


def build():
    img = (ROOT / "build/fwdc230b_dec.bin").read_bytes()
    rd = lambda a, n: img[a - ROM_BASE:a - ROM_BASE + n]
    assert struct.unpack_from("<I", img, PP_LIT - ROM_BASE)[0] == PP_OFF, "pp-Offset 0x024de218"
    assert rd(CROSS_GET, 8).hex() == "c00090e51eff2fe1", "FUN_02526724 = ldr r0,[r0,#0xc0]; bx lr"
    res = {}
    for name, addr, fn, desc in ROUTINES:
        code = asm(fn(), addr)
        dis(code, addr)
        assert len(code) <= SLOTS[addr], f"{name} {len(code)} > Slot"
        assert rd(addr, len(code)) == b"\xff" * len(code), f"{name}: Cave nicht 0xFF"
        res[name] = (addr, code, desc)
    for name, addr, orig, s, tgt, desc in HOOKS:
        code = asm(s, addr)
        assert rd(addr, 4).hex() == orig, f"{name}: Original {rd(addr, 4).hex()}"
        assert branch_target(code, addr) == (tgt, 0xE, name != "RADOF"), name
        res[name] = (addr, code, desc, bytes.fromhex(orig))
    for name, addr, orig, new, desc in data_patches(img):
        assert len(orig) == len(new)
        if name == "GLDCV":
            assert orig == rd(addr, len(new)), "GLDCV: Cave nicht 0xFF"
        res[name] = (addr, new, desc, orig)
    return res


# ---------------------------------------------------------------------------
# Selbsttests
# ---------------------------------------------------------------------------
def selftest_data(img):
    for nm, m in (("Satobi", k1_mtx(K1_SATOBI)), ("Gold", k1_mtx(K1_GOLD))):
        assert all(sum(m[i:i + 3]) == 8192 for i in (0, 3, 6)), nm
    cv = gold_curves()
    cs = [struct.unpack_from(f"<{CURVE_N}H", cv, i * 512) for i in range(3)]
    for c in cs:
        assert all(c[i] <= c[i + 1] for i in range(CURVE_N - 1)) and c[-1] == FULL and max(c) <= FULL
    # Gegenprobe gegen das K-1-Image, falls vorhanden (build/k1/, tools/k1_decompress.py)
    k1 = "K-1-Image fehlt, Gegenprobe uebersprungen"
    if K1_IMG.exists():
        d = K1_IMG.read_bytes()
        assert d[K1_SATOBI - K1_BASE:K1_SATOBI - K1_BASE + 18] == pack_mtx(k1_mtx(K1_SATOBI))
        assert d[K1_GOLD - K1_BASE:K1_GOLD - K1_BASE + 18] == pack_mtx(k1_mtx(K1_GOLD))
        assert d[K1_GOLDCV - K1_BASE:K1_GOLDCV - K1_BASE + len(cv)] == cv
        k1 = "bytegleich mit K-1 FW 2.51"
    # Original-Slots: Landscape/Radiant-Matrix unveraendert im Basis-Image (nicht schon gepatcht)
    assert img[MTX_LANDSCAPE - ROM_BASE:MTX_LANDSCAPE - ROM_BASE + 18] == pack_mtx(
        (9408, -288, -928, -256, 9632, -1184, -928, -1024, 10144))
    return f"Daten: Matrizen Zeilensumme 8192, Kurven monoton 0..16383, {k1}"


def lookup(c, x):
    """FUN_024dd3ec / K-1 FUN_40233c44 (x 14 Bit, 64er-Stuetzstellen, linear)."""
    i = x >> 6
    if i >= 0xFF:
        return c[255]
    v = c[i] + ((((c[i + 1] - c[i]) * (x & 0x3F)) + (0x3F if (c[i + 1] - c[i]) * (x & 0x3F) < 0 else 0)) >> 6)
    return v & 0xFFFF


def selftest_gold_effect():
    cs = [struct.unpack_from(f"<{CURVE_N}H", gold_curves(), i * 512) for i in range(3)]
    out = []
    for name, y in (("Schatten", 1024), ("Mitte", 7552), ("Lichter", 14000)):
        r, g, b = (lookup(c, y) for c in cs)
        out.append(f"{name} {y}: R {r} G {g} B {b}")
    sh = [lookup(c, 1024) for c in cs]
    hi = [lookup(c, 14000) for c in cs]
    assert sh[2] > sh[0], "Schatten blau"
    assert hi[0] > hi[2] and hi[1] > hi[2], "Lichter gelb"
    return "Gold auf Grau: " + "; ".join(out)


def selftest_fx(code):
    seen = {}
    for cur in list(range(0, 0x2A)) + [0xFF, 0x12345]:
        log = []
        def get(c, cur=cur): c.r[0] = cur
        def setv(c): log.append(c.r[1])
        def eff(c): log.append("eff")
        cpu = Cpu({CAVE_FX: code}, hooks={GET_CI: get, SET_CI: setv, CI_EFF: eff})
        cpu.r = [0] * 16
        cpu.r[0], cpu.r[13], cpu.r[14], cpu.r[4] = 0xCA4, SP0, 0x0BADF00C, 0x44
        cpu.mem_default = 0
        cpu.run(CAVE_FX, {0x0BADF00C})
        assert cpu.r[4] == 0x44 and cpu.r[13] == SP0 and log[-1] == "eff" and len(log) == 2
        seen[cur] = log[0]
    want = dict(FX_CYCLE)
    for cur, nv in seen.items():
        assert nv == want.get(cur, FX_DEFAULT), (cur, nv)
    order, t = [NATURAL], NATURAL
    for _ in range(len(FX_CYCLE)):
        t = seen[t]
        order.append(t)
    return "CAVEFXL: " + " -> ".join(LOOK[x] for x in order) + f" (sonst {LOOK[FX_DEFAULT]}), {len(seen)} Faelle"


PP = 0x41000000


def selftest_gla(code):
    n = 0
    for tone in list(range(0, 0x2A)) + [0xFF, 0xFFFF, 0x80000003]:
        for c0 in (0, 1, 2, 5):
            def cross_get(c):
                c.r[0] = c.rd(c.r[0] + 0xC0, 4)
            cpu = Cpu({CAVE_GLA: code}, hooks={CROSS_GET: cross_get})
            cpu.r = [0] * 16
            cpu.r[0], cpu.r[13], cpu.r[14] = PP, SP0, 0x0BADF00C
            for i in range(4, 12):
                cpu.r[i] = 0x1000 + i
            cpu.wr(PP + TONE_OFF, 4, tone)
            cpu.wr(PP + 0xC0, 4, c0)
            cpu.trace_mem = []
            cpu.run(CAVE_GLA, {0x0BADF00C})
            want = 1 if tone == GOLD else c0
            assert cpu.r[0] == want, (tone, c0, cpu.r[0])
            assert all(cpu.r[i] == 0x1000 + i for i in range(4, 12)) and cpu.r[13] == SP0
            assert not [t for t in cpu.trace_mem if t[0] == "w"]
            n += 1
    return f"CAVEGLA: {n} Faelle (Ton 0..0x29/0xFF/0xFFFF/0x80000003 x C0 0/1/2/5): Gold -> 1, sonst pp+0xC0"


def selftest_glb(code):
    """Mit dem ECHTEN FUN_024d98d0 + Gettern aus dem Image; ungeschriebener Speicher (z.B. NULL+0x1d) -> EmuError."""
    img = (ROOT / "build/fwdc230b_dec.bin").read_bytes()
    rd = lambda a, n: img[a - ROM_BASE:a - ROM_BASE + n]
    TAB = struct.unpack_from("<I", img, 0x024D993C - ROM_BASE)[0]
    OBJ, CO, RP, XV = 0x40500000, 0x40600000, SP0 - 0x100, 0x40700000
    n = 0
    for tone in list(range(0, 0x2A)) + [0xFF, 0xFFFF]:
        for x14c in (0, XV):
            def orig(c):
                """FUN_024d98d0 nachgebildet (Disassembly 0x024D98D0..0x024D9920, Getter 0x024FAB60/68/70):
                gleiche Lesezugriffe -> ungeschriebener Speicher (NULL+0x1d) wirft EmuError."""
                o = c.r[0]
                for k, off in enumerate((0x1D, 0x1E, 0x1F)):
                    idx = c.rd(c.rd(o + 0x14C, 4) + off, 1)
                    c.wr(c.r[1 + k], 4, c.rd(TAB + 4 * idx, 4))
                c.wr(o + 4, 1, 0)
                c.r[0] = 0
                for i in (1, 2, 3, 12):
                    c.r[i] = 0xDEAD0 + i
            assert rd(CROSS_CV, 0x54).hex().startswith("f0412de90040a0e14c0190e5"), "FUN_024d98d0 Prolog"
            cpu = Cpu({CAVE_GLB: code}, hooks={CROSS_CV: orig})
            cpu.r = [0] * 16
            cpu.r[0], cpu.r[1], cpu.r[2], cpu.r[3] = OBJ, RP, RP + 4, RP + 8
            cpu.r[13], cpu.r[14] = SP0 - 0x48, 0x0BADF00C
            for i in range(4, 12):
                cpu.r[i] = 0x2000 + i
            cpu.r[4] = CO
            cpu.wr(CO + PP_OFF, 4, PP)
            cpu.wr(PP + TONE_OFF, 4, tone)
            cpu.wr(OBJ + 4, 1, 1)
            cpu.wr(OBJ + 0x14C, 4, x14c)
            for i in range(3):
                cpu.wr(RP + 4 * i, 4, 0)
            if x14c:
                cpu.load(XV + 0x1D, bytes([1, 2, 0]))
            for i in range(8):
                cpu.wr(TAB + 4 * i, 4, 0xC0 + i)
            assert TAB == 0x4040BA60
            cpu.trace_mem = []
            try:
                cpu.run(CAVE_GLB, {0x0BADF00C})
                fault = None
            except Exception as e:      # noqa: BLE001
                fault = str(e)
            got = [cpu.rd(RP + 4 * i, 4) for i in range(3)]
            if tone == GOLD:
                assert fault is None, f"Gold, 0x14c={x14c:#x}: {fault}"
                assert got == [CAVE_GLDCV, CAVE_GLDCV + 0x200, CAVE_GLDCV + 0x400], got
                assert cpu.rd(OBJ + 4, 1) == 1, "Gold darf das Original nicht aufrufen"
                assert not [t for t in cpu.trace_mem if t[0] == "r" and t[1] in (OBJ + 0x14C,)]
            elif x14c == 0:
                assert fault is not None, "Original ohne Cross muss im Emulator NULL lesen (Testvoraussetzung)"
                continue
            else:
                assert fault is None, fault
                assert got == [0xC1, 0xC2, 0xC0], got
                assert cpu.rd(OBJ + 4, 1) == 0
            assert cpu.r[4] == CO and all(cpu.r[i] == 0x2000 + i for i in range(5, 12)) and cpu.r[13] == SP0 - 0x48
            for rw, a, sz, _v in cpu.trace_mem:
                if rw == "w":
                    assert a in (RP, RP + 4, RP + 8, OBJ + 4) or SP0 - 0x48 - 0x18 <= a < SP0 - 0x48, f"Schreiben {a:#x}"
            n += 1
    return (f"CAVEGLB: {n} Faelle mit nachgebildetem FUN_024d98d0 (gleiche Lesezugriffe): Gold ohne Originalaufruf (auch obj+0x14c = 0), "
            "sonst Original bitgleich (Zeiger aus Tabelle, obj+4 = 0); Original mit 0x14c = 0 liest NULL+0x1d (nachgewiesen)")


def selftest_layout(res):
    """Keine Ueberlappung mit der Patchliste der Basis 1.82 (ohne die ersetzten CCMX/CNMX/CAVEFXB/Version)."""
    sys.path.insert(0, str(ROOT / "tools"))
    from apply_patch import PATCHES
    import importlib.util
    spec = importlib.util.spec_from_file_location("ba", ROOT / "tools/build_all.py")
    ba = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(ba)
    base = [k for k in ba.STAGES["82"][2].split(",") if k not in ("CCMX", "CNMX", "CAVEFXB")]
    spans = [(PATCHES[k][0], PATCHES[k][0] + len(PATCHES[k][2]), k) for k in base]
    spans += [(v[0], v[0] + len(v[1]), k) for k, v in res.items()]
    spans.sort()
    for (a0, a1, k0), (b0, b1, k1) in zip(spans, spans[1:]):
        assert a1 <= b0, f"Ueberlappung {k0} {a0:#x}..{a1:#x} / {k1} {b0:#x}"
    return f"Layout: {len(spans)} Patches (Basis 1.82 + looks) ueberlappungsfrei"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--entries", action="store_true")
    ap.add_argument("--check", action="store_true")
    a = ap.parse_args()
    res = build()
    if a.entries:
        for k, v in res.items():
            addr, code, desc = v[:3]
            orig = v[3] if len(v) > 3 else None
            o = f'bytes.fromhex("{orig.hex()}")' if orig is not None and orig != b"\xff" * len(code) else f'b"\\xff"*{len(code)}'
            print(f'    "{k}": (0x{addr:08X}, {o}, bytes.fromhex("{code.hex()}"),\n             "{desc}"),')
        return 0
    if a.check:
        sys.path.insert(0, str(ROOT / "tools"))
        from apply_patch import PATCHES
        bad = 0
        for k, v in res.items():
            addr, code = v[0], v[1]
            orig = v[3] if len(v) > 3 else b"\xff" * len(code)
            p = PATCHES.get(k)
            ok = p is not None and p[0] == addr and p[1] == orig and p[2] == code
            print(f"{k:8} {'OK' if ok else 'MISMATCH'}")
            bad += not ok
        return 1 if bad else 0
    img = (ROOT / "build/fwdc230b_dec.bin").read_bytes()
    print(selftest_data(img))
    print(selftest_gold_effect())
    print(selftest_fx(res["CAVEFXL"][1]))
    print(selftest_gla(res["CAVEGLA"][1]))
    print(selftest_glb(res["CAVEGLB"][1]))
    print(selftest_layout(res))
    for k, v in res.items():
        addr, code = v[0], v[1]
        if k in ("GLDCV",):
            print(f"===== {k} @ 0x{addr:08X}  ({len(code)} B Daten)")
            continue
        if k in ("SATMX", "GLDMX"):
            print(f"===== {k} @ 0x{addr:08X}  {struct.unpack('<9h', v[3])} -> {struct.unpack('<9h', code)}")
            continue
        print(f"===== {k} @ 0x{addr:08X}  ({len(code)} B)  {code.hex()}")
        for i in dis(code, addr):
            print(f"  {i.address:08x}  {i.bytes.hex()}  {i.mnemonic:7} {i.op_str}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
