#!/usr/bin/env python3
"""
build_stage_c5b.py — Stufe 1.90 (Rueckweg 1.91): 1.88 mit umgebauter Menueseite C5. Notiz: notes/stage_c5menu.md
Abschnitt 8. Die Stufe 1.88 (build_stage_c5.py, tools/c5/c5_menu.c) bleibt unveraendert nachbaubar.

Gegenueber 1.88:
  - Zeile "DEBUG SEITE" und ihr Hook entfallen (C5T/HC5T nicht mehr im Image).
  - Sieben Schalter, alle als Bitmaske in Setting 0x151 Bank 0 (ROM-Default 0 = Verhalten von 1.86).
  - Schalter-Stubs C5G (c5_gates.py) vor den bestehenden Hooks; die Caves der Funktionen bleiben bytegleich.
  - C5 zeigt die normale Reiterleiste (Icons wie C1..C4) mit einer "5" als Text; C1..C4 zeigen die "5" ebenfalls.

  C5DAT2    0x02AF0000  Texte "5"/"-", Tab-Listen (Adressen wie 1.88), vtable-Kopie (Adresse wie 1.88)
  C5F       0x02AF0380  unveraendert aus 1.88 (Factory-Stub), ebenso HC5F, TABP/TABK/TABPD/TABKD
  C5GRP     0x02AF0400  GUI-Gruppe 0x1410
  C5C2      0x02AF0800  C-Blob tools/c5/c5_menu2.c (c5_build, c5_event, c5_focus, c5_tab5)
  C5G       0x02AF1800  Schalter-Stubs
  HC5N1..4  bl fw_add_child -> bl c5_tab5 in den Aufbaufunktionen von C1..C4
  CAVEBWA4  0x02AA4080  wie CAVEBWA3, aber Bit 0 statt Wert 1

  PYTHONPATH=build/pytools:build/pylib python3 tools/cave/build_stage_c5b.py [--entries|--check]
"""
import argparse, struct, sys, tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT / "tools/cave"))
sys.path.insert(0, str(ROOT / "tools"))
import build_stage12 as s12                     # noqa: E402
import build_stage_eye2 as e2                   # noqa: E402
import build_stage_bw as BW                     # noqa: E402
import build_stage_c5 as C5                     # noqa: E402
import c5_gates as G                            # noqa: E402

ROM, DEC, w32, rom, FW, run = C5.ROM, C5.DEC, C5.w32, C5.rom, C5.FW, C5.run
PAGE, STORE, CAMOBJ, TABCTX, SP0 = C5.PAGE, C5.STORE, C5.CAMOBJ, C5.TABCTX, C5.SP0
CAVE = C5.CAVE
TXT_FIVE, TXT_DASH = CAVE + 0x00, CAVE + 0x08
TAB_N, TAB_D, VT_COPY = C5.TAB_N, C5.TAB_D, C5.VT_COPY
DAT_SIZE = 0x380
GROUP, GROUP_SLOT = CAVE + 0x400, 0x400
C5C_ADDR, C5C_SLOT = CAVE + 0x800, 0x1000
CAVE_END = CAVE + 0x1C00
SCREEN, RES_C5, RES_TEST, GROUP_TEST = C5.SCREEN, C5.RES_C5, C5.RES_TEST, C5.GROUP_TEST
SET_ID, SET_OFF, CAM_GUARD, CAM_OBJ, CAVE_BWA = C5.SET_ID, C5.SET_OFF, C5.CAM_GUARD, C5.CAM_OBJ, C5.CAVE_BWA
N_ROWS = 7
INV = G.BIT_AHFD
ROW_TEXT = [("BW HEBEL: AN", "BW HEBEL: AUS"), ("FX LOOKS: AN", "FX LOOKS: AUS"),
            ("HALBDRUCK LUPE: AN", "HALBDRUCK LUPE: AUS"), ("LUPE AUF AUGE: AN", "LUPE AUF AUGE: AUS"),
            ("CAF AUF AUGE: AN", "CAF AUF AUGE: AUS"), ("AUGENRAHMEN: AN", "AUGENRAHMEN: AUS"),
            ("PENTAX AUGENSUCHE: AN", "PENTAX AUGENSUCHE: AUS")]
ROW_BITS = [G.BIT_BW, G.BIT_FX, G.BIT_HP, G.BIT_LUPE, G.BIT_CAF, G.BIT_FRAME, G.BIT_AHFD]

# Ressourcennummern in der Gruppe 0x1410 (wie c5_menu2.c)
ROWC = lambda i: 0x003 + i if i < 6 else 0x030
ROWT = lambda i: 0x00F + 3 * i if i < 6 else 0x031
ROWB = lambda i: 0x010 + 3 * i if i < 6 else 0x032
ROWI = lambda i: 0x011 + 3 * i if i < 6 else 0x033
R_ICON, R_FIVE, R_TABFOCUS, R_LINE_L, R_LINE_R = 0x040, 0x04A, 0x04B, 0x04C, 0x04D
FIVE_X, FIVE_Y, FIVE_SLOT_X = 480, 8, 464
TAB_X = [16, 64, 112, 160, 208, 224, 272, 320, 368, 416]

# Seiten C1..C4: (Gruppen-ID, Hook = letzter add_child(Tab-Container, Fokusanker))
CPAGES = [("C1", 0x140A, 0x024A2308), ("C2", 0x140B, 0x024A4768), ("C3", 0x140C, 0x024A6BE4), ("C4", 0x140D, 0x024A8DCC)]

VERSIONS = {90: "1.88 mit Menueseite C5 v2: 7 Schalter (Bitmaske Setting 0x151), Reiterleiste mit 5, ohne Debug-Zeile",
            91: "Rollback 13r nach Stufe 1.90"}


def find_group(gid):
    hits = [a for a in range(0x0297C000, 0x029D0000, 4) if w32(a) == gid << 12]
    assert len(hits) == 1, (hex(gid), hits)
    out, n = {}, 0
    while w32(hits[0] + 20 * n):
        r = struct.unpack_from("<5I", DEC, hits[0] + 20 * n - ROM)
        out[r[0] & 0xFFF] = r[1:]
        n += 1
    return hits[0], out


def fbounds(hook):
    a = hook
    while w32(a) & 0xFFFF4000 != 0xE92D4000:                   # push {..., lr}
        a -= 4
    b = hook
    while w32(b) & 0xFFFF8000 != 0xE8BD8000:                   # pop {..., pc}
        b += 4
    return a, b + 4


def page_tab(gid, hook, patches=(), raw=(), pre=None):
    """Aufbaufunktion einer C-Seite emulieren -> (Aufrufprotokoll, Tab-Kinder [(art, res, x, y)], Objekt -> (res, x, y))."""
    lo, hi = fbounds(hook)
    st = run(lo, lo, hi, patches, raw=raw, pre=pre)
    obj = {}
    for c in st["calls"]:
        if c[0] == FW["widget"]:
            obj[c[4]] = (c[1], c[2], c[3])
    tab = [o for o, v in obj.items() if v[0] == (gid << 12) + 2]
    assert len(tab) == 1
    kids = [("c" if c[0] == FW["add_child"] else "f",) + obj[c[2]] for c in st["calls"]
            if c[0] in (FW["add_child"], FW["add_focus"]) and c[1] == tab[0]]
    return st["calls"], kids, obj, tab[0]


def tab_icons():
    """Icon-Eintraege der Reiterleiste aus den Gruppen von C3/C4 (Ziffern 1..3 inaktiv aus C4, 4 inaktiv aus C3)."""
    _, g4 = find_group(0x140D)
    _, g3 = find_group(0x140C)
    _, k4, _, _ = page_tab(0x140D, CPAGES[3][2])
    _, k3, _, _ = page_tab(0x140C, CPAGES[2][2])
    assert [k[2:] for k in k4[:10]] == [(x, 0) for x in TAB_X] == [k[2:] for k in k3[:10]], (k4, k3)
    assert all(k[0] == "c" for k in k4 + k3) and len(k4) == len(k3) == 11
    e4 = [g4[k[1] & 0xFFF] for k in k4[:10]]
    e3 = [g3[k[1] & 0xFFF] for k in k3[:10]]
    assert [e[:2] for e in e4] == [(1, 0xB0), (1, 0xB2), (1, 0xB4), (1, 0xB7), (1, 0xB6), (1, 0x2DD), (1, 0x2E7),
                                   (1, 0x2E8), (1, 0x2E9), (1, 0x2E5)], e4
    assert e3[:8] == e4[:8] and e3[8][:2] == (1, 0x2E4) and e3[9][:2] == (1, 0x2EA), e3
    assert g4[k4[10][1] & 0xFFF][0] == 2 and g3[k3[10][1] & 0xFFF][0] == 2      # Fokusanker Typ 2
    return e4[:9] + [e3[9]]


def group_entries():
    _, gt = find_group(0x140F)
    _, g4 = find_group(0x140D)
    ent = {}
    for n in (0, 1, 2, 9, 0xA, 0xB, 0x21, 0x22):
        ent[n] = gt[n]
    assert all(gt[n] == (0x16, 0, 0, 0) for n in range(0, 10))
    for i in range(N_ROWS):
        ent[ROWC(i)] = gt[3]
        assert gt[0x18][0] == 7 and gt[0x18][2:] == (3, 0)
        ent[ROWT(i)] = (7, TXT_DASH, 3, 0)                     # Text setzt c5_label (FUN_0270b4bc)
        ent[ROWB(i)] = gt[0x10]
        ent[ROWI(i)] = gt[0x11]
        assert gt[0x10] == (0xB, 0x1D, 0x02800003, 0x30) and gt[0x11] == (1, 0x19D, 3, 0)
    for i, en in enumerate(tab_icons()):
        ent[R_ICON + i] = en
    ent[R_FIVE] = (7, TXT_FIVE, 3, 0)
    assert gt[0xE] == (0xB, 0x1D, 0x01400003, 0x30)            # Fokusbalken der Tab-Zeile, 320 breit
    ent[R_TABFOCUS] = (0xB, 0x1D, 0x00300003, 0x30)            # derselbe Balken, 48 breit
    # Kopflinien 16x2 wie C4 (Elemente 00f/010 bei (0,46) und (704,46))
    # C4 setzt deren Lage nicht ueber die Factory, sondern aus der Tabelle 0x029b6790 (s16 Spalte, Zeile, dx, dy; Raster
    # 16): (0,3,0,-2) = (0,46) und (0x2c,3,0,-2) = (704,46); c5_build uebergibt dieselben Pixel an die Factory.
    assert struct.unpack_from("<8h", DEC, 0x029B67A0 - ROM) == (0, 3, 0, -2, 0x2C, 3, 0, -2)
    assert g4[0xF] == g4[0x10] == (0xA, 0x2A, 0x00100003, 2), (g4[0xF], g4[0x10])
    ent[R_LINE_L], ent[R_LINE_R] = g4[0xF], g4[0x10]
    out = b"".join(struct.pack("<5I", RES_C5 + n, *ent[n]) for n in sorted(ent))
    return out + bytes(20), ent


def data_blob(sym):
    d = bytearray(b"\xff" * DAT_SIZE)

    def put(a, b):
        assert all(x == 0xFF for x in d[a - CAVE:a - CAVE + len(b)])
        d[a - CAVE:a - CAVE + len(b)] = b
    put(TXT_FIVE, b"5\0\0\0\0\0\0\0")
    put(TXT_DASH, b"-\0\0\0\0\0\0\0")
    put(TAB_N, C5.TAB_NORMAL.ljust(16, b"\0"))
    put(TAB_D, C5.TAB_DEBUG)
    vt = bytearray(rom(C5.VT_TEST - 8, C5.VT_TEST_END - C5.VT_TEST + 8))
    struct.pack_into("<I", vt, 8 + C5.VT_SLOT_BUILD, sym["c5_build"])
    struct.pack_into("<I", vt, 8 + C5.VT_SLOT_EVENT, sym["c5_event"])
    struct.pack_into("<I", vt, 8 + C5.VT_SLOT_FOCUS, sym["c5_focus"])
    put(VT_COPY, bytes(vt))
    return bytes(d)


def src_bwa4():
    s = C5.src_bwa3()
    old = "    cmp   r3, #1                        @ 1 = Hebel aus\n    beq   clear\n"
    assert old in s
    return s.replace(old, f"    tst   r3, #{G.BIT_BW}                        @ Bit 0 = Hebel aus\n    bne   clear\n")


def build_c():
    elf = Path(tempfile.mkdtemp()) / "c5.elf"
    e2.zig("cc", *e2.CFLAGS, str(C5.C5_DIR / "c5_menu2.c"), "-o", str(elf), "-T", str(C5.C5_DIR / "c5_menu2.ld"),
           "-Wl,--gc-sections", "-Wl,--entry=c5_build", "-Wl,-u,c5_tab5", "-Wl,-u,c5_event", "-Wl,-u,c5_focus", capture=True)
    d = elf.read_bytes()
    alloc, syms = e2.elf_symbols(d)
    assert [a[0] for a in alloc] == [".text"] and alloc[0][1] == C5C_ADDR, alloc
    shoff, = struct.unpack_from("<I", d, 0x20)
    shentsize, shnum, _ = struct.unpack_from("<HHH", d, 0x2E)
    secs = [struct.unpack_from("<IIIIIIIIII", d, shoff + i * shentsize) for i in range(shnum)]
    t = [s for s in secs if s[2] & 2 and s[3] == C5C_ADDR][0]
    code = d[t[4]:t[4] + t[5]]
    sym = {n: v for n, v, *_ in syms}
    assert sym["c5_build"] == C5C_ADDR and len(code) <= C5C_SLOT, (hex(sym["c5_build"]), len(code))
    for f in ("c5_event", "c5_focus", "c5_tab5"):
        assert C5C_ADDR <= sym[f] < C5C_ADDR + len(code) and sym[f] % 4 == 0, f
    return code, sym


def version_entries():
    out = {}
    for n, d in VERSIONS.items():
        out[f"VN{n}A"] = (0x0200011C, b"\x0c", bytes([n]), f"Binaeres Versionsfeld KopieA: 1.{n} ({d})")
        out[f"VN{n}B"] = (0x0202001C, b"\x0c", bytes([n]), f"Binaeres Versionsfeld KopieB: 1.{n}")
        out[f"V{n}A"] = (0x02000166, b"12", str(n).encode(), f"ASCII KopieA: Menue 'Ver:1.{n}'")
        out[f"V{n}B"] = (0x02020066, b"12", str(n).encode(), f"ASCII KopieB: 1.{n}")
    return out


def build_all():
    from apply_patch import PATCHES
    code, sym = build_c()
    dat = data_blob(sym)
    grp, ent = group_entries()
    assert len(grp) <= GROUP_SLOT
    bwa4 = s12.asm(src_bwa4(), CAVE_BWA)
    assert len(bwa4) == 0x80 == len(PATCHES["CAVEBWA3"][2])
    e = {
        "C5DAT2": (CAVE, b"\xff" * len(dat), dat,
                   "Daten Menueseite C5 v2 (1.90): Texte '5' und '-', Tab-Listen und vtable-Kopie an den Adressen von 1.88 "
                   "(vtable mit c5_build/c5_focus/c5_event aus C5C2)"),
        "C5GRP": (GROUP, b"\xff" * len(grp), grp,
                  "GUI-Gruppe 0x1410 (1.90): Container, 7 Zeilen (Text Typ 7, Balken, Pfeil), Reiterleiste (10 Icons wie "
                  "C1..C4, Text '5', Fokusbalken 48x48), Kopflinien, Fuss"),
        "C5C2": (C5C_ADDR, b"\xff" * len(code), code,
                 "C-Blob 1.90 (zig, tools/c5/c5_menu2.c): c5_build (7 Zeilen, Reiterleiste), c5_event (rechts auf Zeile i "
                 "kippt Bit i von Setting 0x151 Bank 0), c5_focus, c5_tab5 (Text '5' in die Reiterleiste von C1..C4)"),
        "CAVEBWA4": (CAVE_BWA, b"\xff" * len(bwa4), bwa4,
                     "Stufe 1.90: wie CAVEBWA3, aber Hebel aus bei Setting 0x151 Bit 0 (Bitmaske) statt Wert == 1"),
    }
    for (name, gid, hook), n in zip(CPAGES, "1234"):
        e[f"HC5N{n}"] = (hook, C5.bl_insn(hook, FW["add_child"]), C5.bl_insn(hook, sym["c5_tab5"]),
                         f"Aufbau {name} (Gruppe {gid:#x}): letzter bl fw_add_child(Tab-Container, Fokusanker) -> bl c5_tab5 "
                         f"(C5C2: dasselbe, danach Text '5' in die Reiterleiste)")
    ge, lab = G.build(PATCHES)
    e.update(ge)
    e.update(version_entries())
    return e, code, sym, lab, ent


def blob_patches(e):
    from apply_patch import PATCHES
    return [(e[k][0], e[k][2]) for k in ("C5DAT2", "C5GRP", "C5C2")] + [(PATCHES["C5F"][0], PATCHES["C5F"][2])]


# ---------------------------------------------------------------------------
# Selftests
# ---------------------------------------------------------------------------
def selftest_fw(e):
    msg = C5.selftest_fw()
    assert rom(CAVE, CAVE_END - CAVE) == b"\xff" * (CAVE_END - CAVE), "Cave belegt"
    for name, gid, hook in CPAGES:
        assert rom(hook, 4) == C5.bl_insn(hook, FW["add_child"]) and rom(hook - 4, 4) == s12.asm("mov r1, r5", 0), name
        _, kids, _, _ = page_tab(gid, hook)
        assert kids[-1][0] == "c" and find_group(gid)[1][kids[-1][1] & 0xFFF][0] == 2, name    # letzter = Fokusanker
        assert all(k[2] < FIVE_SLOT_X for k in kids), name     # Platz der "5" ist frei (Icons 48 breit bis 464)
    # Typ-7-Text entsteht in der Factory ueber FUN_02709f2c (einziger Aufrufer 0x0270a3e8)
    assert rom(0x0270A3E8, 4) == C5.bl_insn(0x0270A3E8, 0x02709F2C)
    # Gruppen-Registrierung: doppelte Anmeldung meldet nur (FUN_027073ec = Debug-Ausgabe), haengt dann an
    assert rom(0x027091C4, 4) == C5.bl_insn(0x027091C4, 0x028324E4)
    return msg + "; C1..C4: Hook-Stellen, Reiter-Icons, Platz bei x=464 frei"


def exp_build():
    """Erwartete Widgets/Beziehungen von c5_build."""
    W = lambda n, x, y: ("widget", n, x, y)
    wid = [W(0, 0, 0), W(1, 0, 0), W(2, 0, 0), W(9, 0, 0), W(0xA, 0, 64), W(0xB, 0, 428), W(R_LINE_L, 0, 46),
           W(R_LINE_R, 704, 46), W(R_FIVE, FIVE_X, FIVE_Y), W(R_TABFOCUS, FIVE_SLOT_X, 0), W(0x21, 16, 432), W(0x22, 112, 432)]
    wid += [W(R_ICON + i, x, 0) for i, x in enumerate(TAB_X)]
    child = [(1, 0xA), (1, 0xB), (1, R_LINE_L), (1, R_LINE_R)] + [(2, R_ICON + i) for i in range(10)] + [(2, R_FIVE)]
    focus = [(2, R_TABFOCUS)]
    for i in range(N_ROWS):
        y = 16 * (5 + 3 * i)
        wid += [W(ROWC(i), 0, 0), W(ROWT(i), 16, y), W(ROWB(i), 0, y), W(ROWI(i), 0x260, y)]
        child.append((ROWC(i), ROWT(i)))
        focus += [(ROWC(i), ROWB(i)), (ROWC(i), ROWI(i))]
    child += [(9, 0x21), (9, 0x22), (0, 1), (0, 2)] + [(0, ROWC(i)) for i in range(N_ROWS)] + [(0, 9)]
    chain = [2] + [ROWC(i) for i in range(N_ROWS)]
    link = []
    for i, n in enumerate(chain):
        link += [("link", n, chain[i - 1], 0x1E), ("link", n, chain[(i + 1) % len(chain)], 0x1F)]
    return wid, child, focus, link


def text_at(uc, a):
    b = bytes(uc.mem_read(a, 32))
    return b[:b.index(0)].decode()


def selftest_build(e, sym, ent):
    """c5_build: Gegenprobe gegen den Original-Aufbau FUN_024ac3bc fuer die uebernommenen Teile (Fuss, Flaeche, Zeilen
    0..5 mit Geometrie) und gegen C4 fuer die Reiterleiste; dazu die vollstaendige erwartete Aufrufliste."""
    orig = C5.norm_build(run(C5.ORIG_BUILD, C5.ORIG_BUILD, C5.ORIG_BUILD_END)["calls"], RES_TEST)
    ow = {c[1]: c[2:] for c in orig if c[0] == "widget"}
    wid, child, focus, link = exp_build()
    ew = {c[1]: c[2:] for c in wid}
    same = [0, 1, 2, 9, 0xA, 0xB, 0x21, 0x22] + [n for i in range(6) for n in (ROWC(i), ROWT(i), ROWB(i), ROWI(i))]
    for n in same:
        assert ow[n] == ew[n], (hex(n), ow[n], ew[n])
    oc = [c[1:] for c in orig if c[0] == "child"]
    of = [c[1:] for c in orig if c[0] == "focus"]
    for c in child:
        if c[0] in same and c[1] in same:
            assert c in oc, c
    for c in focus:
        if c[1] in same:
            assert c in of, c
    assert (2, 0xE) in of                                      # Original: Fokusbalken haengt am Tab-Container
    # Zeile 6 = Fortsetzung des Rasters der Zeilen 0..5
    for i in range(1, 6):
        assert ow[ROWT(i)][1] - ow[ROWT(i - 1)][1] == 48
    assert ew[ROWT(6)][1] - ew[ROWT(5)][1] == 48 and ew[ROWT(6)][1] + 48 <= ew[0xB][1], "Zeile 7 reicht in die Fusslinie"
    n = 0
    for val in (0, 1, 2, 4, 8, 0x10, 0x20, 0x40, 0x7F, 0xFF, 0x80, 0x55):
        def pre(uc, st, val=val):
            uc.mem_write(CAMOBJ + 0xC, struct.pack("<I", STORE))
            uc.mem_write(STORE + SET_OFF, bytes([val]))
        log = []
        ret = {FW["cam"]: lambda r, s, st: CAMOBJ,
               FW["find"]: lambda r, s, st: (log.append(("find", r[0], r[1])), st["newobj"]())[1],
               FW["set_text"]: lambda r, s, st: log.append(("text", text_at(st["uc"], r[1]))) or 0}
        st = run(sym["c5_build"], C5C_ADDR, C5C_ADDR + C5C_SLOT, blob_patches(e), pre=pre, ret=ret,
                 raw=[C5.RAW_GET, C5.RAW_RD, C5.RAW_BANK])
        got = {}
        for c in C5.norm_build(st["calls"], RES_C5):
            got.setdefault(c[0], []).append(c)
        assert set(got) == {"begin", "group", "widget", "child", "focus", "link", "root"}, sorted(got)
        assert got["group"] == [("group", 0x50070000, GROUP)] and got["begin"] == [("begin", PAGE)], got["group"]
        assert sorted(got["widget"]) == sorted(wid), sorted(set(got["widget"]) ^ set(wid))
        assert [c[1:] for c in got["child"]] == child, got["child"]
        assert [c[1:] for c in got["focus"]] == focus, got["focus"]
        assert sorted(got["link"]) == sorted(link)
        assert got["root"] == [("root", PAGE + 0xC, 0)]
        exp = []
        for i in range(N_ROWS):
            off = ((val ^ INV) >> i) & 1
            exp += [("find", PAGE, RES_C5 + ROWT(i)), ("text", ROW_TEXT[i][off])]
        assert log == exp, (val, log)
        n += 1
    # alle Widgets haben einen Gruppeneintrag
    assert {c[1] for c in wid} == set(ent), sorted({c[1] for c in wid} ^ set(ent))
    for a, b in ROW_TEXT:
        for t in (a, b):
            assert len(t) < 24 and all(c == " " or c == ":" or c.isdigit() or "A" <= c <= "Z" for c in t), t
    return (f"c5_build: {len(wid)} Widgets, {len(child)} Kinder, {len(focus)} Fokus-Widgets; uebernommene Teile wie "
            f"FUN_024ac3bc, Reiter-Icons wie C3/C4, Zeile 7 im Raster; Zeilentexte fuer {n} Einstellungswerte")


def selftest_event(e, sym):
    """c5_event gegen FUN_024acc9c (alle Ereignisse ausser 'rechts auf Zeile'), dann das Umschalten je Zeile."""
    def mk(focus, nxt, store_val=0, log=None):
        def pre(uc, st):
            uc.mem_write(PAGE + 0xD4, struct.pack("<I", focus))
            uc.mem_write(PAGE + 0xB4, struct.pack("<I", CAMOBJ))
            uc.mem_write(PAGE + 200, struct.pack("<I", TABCTX))
            uc.mem_write(PAGE + 0xC4, struct.pack("<I", 0x40270000))
            uc.mem_write(CAMOBJ + 0xC, struct.pack("<I", STORE))
            uc.mem_write(STORE + SET_OFF, bytes([store_val]))
            uc.mem_write(STORE + 0x23C8, bytes([3]))
        ret = {FW["tab_next"]: lambda r, s, st: st["calls"].append((FW["tab_next"], r[0], r[1], r[2], r[3], s[0], s[1], s[2])) or nxt,
               FW["goto"]: lambda r, s, st: st["calls"].append((FW["goto"], r[0], r[1], r[2], r[3], s[0], s[1])) or 0,
               FW["debug"]: lambda r, s, st: st["calls"].append((FW["debug"],)) or 0x77,
               FW["dial_group"]: lambda r, s, st: st["calls"].append((FW["dial_group"], r[0], r[1])) or 0x55,
               FW["page_back"]: lambda r, s, st: st["calls"].append((FW["page_back"], r[0], r[1])) or 1,
               FW["cam"]: lambda r, s, st: CAMOBJ,
               FW["find"]: lambda r, s, st: (log.append(("find", r[0], r[1])), st["newobj"]())[1],
               FW["set_text"]: lambda r, s, st: log.append(("text", text_at(st["uc"], r[1]))) or 0,
               FW["set_put"]: lambda r, s, st: (log.append(("put", r[0], r[1], r[2], r[3])),
                                                st["uc"].mem_write(STORE + SET_OFF, bytes([r[2] & 0xFF])))[0] or 0}
        return pre, ret
    n = 0
    args = (0x1234, 0x5678)
    lo, hi = C5C_ADDR, C5C_ADDR + C5C_SLOT
    rawev = [(C5.ORIG_EVENT, C5.ORIG_EVENT_END)]
    for ev in range(0x41):
        for nxt in (0, 0x3D):
            for fo, fc in ((RES_TEST + 2, RES_C5 + 2), (RES_TEST + 3, RES_C5 + ROWC(0)), (RES_TEST + 8, RES_C5 + ROWC(6))):
                if ev == 0x21 and fo != RES_TEST + 2:
                    continue
                pre, ret = mk(fo, nxt)
                a = run(C5.ORIG_EVENT, C5.ORIG_EVENT, C5.ORIG_EVENT_END, args=(PAGE, ev) + args, pre=pre, ret=ret)
                pre, ret = mk(fc, nxt, log=[])
                b = run(sym["c5_event"], lo, hi, blob_patches(e), args=(PAGE, ev) + args, pre=pre, ret=ret, raw=rawev)
                assert C5.norm_event(a["calls"], 0x46) == C5.norm_event(b["calls"], SCREEN), (hex(ev), hex(fo))
                n += 1
    t = 0
    for i in range(N_ROWS):
        for val in (0, 1 << i, 0x7F, 0xFF, 0x80, 0x2A, 0x55):
            log = []
            pre, ret = mk(RES_C5 + ROWC(i), 0x3D, val, log)
            st = run(sym["c5_event"], lo, hi, blob_patches(e), args=(PAGE, 0x21) + args, pre=pre, ret=ret,
                     raw=rawev + [C5.RAW_GET, C5.RAW_RD, C5.RAW_BANK])
            new = val ^ (1 << i)
            off = ((new ^ INV) >> i) & 1
            assert st["calls"] == [], st["calls"]
            assert log == [("put", STORE, SET_ID, new, 0), ("find", PAGE, RES_C5 + ROWT(i)), ("text", ROW_TEXT[i][off])], (i, val, log)
            assert ROW_BITS[i] == 1 << i
            t += 1
    for f in (RES_C5 + 9, RES_C5 + 0x34, RES_C5 + R_FIVE, 0, RES_TEST + 3, RES_C5 + ROWT(0)):
        log = []
        pre, ret = mk(f, 0x3D, 0, log)
        st = run(sym["c5_event"], lo, hi, blob_patches(e), args=(PAGE, 0x21) + args, pre=pre, ret=ret, raw=rawev)
        assert st["calls"] == [] and log == [], (hex(f), st["calls"], log)
    log = []
    pre, ret = mk(RES_C5 + 3, 0x3D, 0, log)
    pre2 = lambda uc, st: (pre(uc, st), uc.mem_write(CAMOBJ + 0xC, bytes(4)))
    st = run(sym["c5_event"], lo, hi, blob_patches(e), args=(PAGE, 0x21) + args, pre=pre2, ret=ret)
    assert st["calls"] == [] and log == [], log
    return (f"c5_event: {n} Faelle aufrufgleich mit FUN_024acc9c (Screen 0x68 statt 0x46); Umschalten {t} Faelle (Zeile i "
            f"kippt genau Bit i, Text passend); fremder Fokus/Store 0 -> nichts")


def selftest_real_setter(e, sym):
    """Alle 7 Zeilen nacheinander mit dem ECHTEN Setter/Getter: nur store+SET_OFF und der Spiegel aendern sich."""
    MIRROR = 0x40400000
    val = 0
    for i in list(range(N_ROWS)) + [0, 6, 3]:
        snap = {}

        def pre(uc, st, i=i, val=val):
            uc.mem_write(PAGE + 0xD4, struct.pack("<I", RES_C5 + ROWC(i)))
            uc.mem_write(CAMOBJ + 0xC, struct.pack("<I", STORE))
            uc.mem_write(STORE + 0xC, struct.pack("<I", MIRROR))
            uc.mem_write(STORE + 0x23C8, bytes([3]))
            uc.mem_write(STORE + 0x23CC, struct.pack("<I", 0x40260000))
            uc.mem_write(STORE + SET_OFF, bytes([val]))
            uc.mem_write(MIRROR + SET_OFF - 0x14, bytes([val]))
            snap["a"] = bytes(uc.mem_read(STORE, 0x4000)), bytes(uc.mem_read(MIRROR, 0x4000))
        ret = {FW["cam"]: lambda r, s, st: CAMOBJ, FW["find"]: lambda r, s, st: st["newobj"](),
               FW["set_text"]: lambda r, s, st: 0}
        st = run(sym["c5_event"], C5C_ADDR, C5C_ADDR + C5C_SLOT, blob_patches(e), args=(PAGE, 0x21, 0, 0), pre=pre, ret=ret,
                 raw=[C5.RAW_PUT, C5.RAW_GET, C5.RAW_RD, C5.RAW_WR, C5.RAW_BANK])
        uc = st["uc"]
        assert st["calls"] == []
        b = bytes(uc.mem_read(STORE, 0x4000)), bytes(uc.mem_read(MIRROR, 0x4000))
        new = val ^ (1 << i)
        assert [k for k in range(0x4000) if snap["a"][0][k] != b[0][k]] == [SET_OFF] and b[0][SET_OFF] == new
        assert [k for k in range(0x4000) if snap["a"][1][k] != b[1][k]] == [SET_OFF - 0x14] and b[1][SET_OFF - 0x14] == new
        val = new
    return f"echter Setter FUN_02700e84: 10 Umschaltungen in Folge, je genau store+{SET_OFF:#x} und Spiegel, Endwert {val:#x}"


def selftest_factory(e):
    MGR = 0x40500000
    lo, hi = 0x026D8F00, 0x026DA238
    from apply_patch import PATCHES
    res = {}
    for name, sid, patches in (("orig", 0x46, []), ("c5", SCREEN, blob_patches(e) + [(PATCHES["HC5F"][0], PATCHES["HC5F"][2])])):
        ret = {C5.ALLOC: lambda r, s, st: st["calls"].append(("alloc", r[0])) or 0x40600000,
               C5.TEST_CTOR: lambda r, s, st: (st["uc"].mem_write(r[0], struct.pack("<I", C5.VT_TEST)),
                                               st["calls"].append(("ctor", r[0])), r[0])[2],
               0x026D8ECC: lambda r, s, st: 1}
        st = run(lo, lo, hi, patches, args=(MGR, sid), ret=ret, raw=[(C5.C5F_ADDR, C5.C5F_ADDR + C5.C5F_SLOT)])
        uc = st["uc"]
        obj = struct.unpack("<I", bytes(uc.mem_read(MGR + 4 * sid, 4)))[0]
        vt = struct.unpack("<I", bytes(uc.mem_read(obj, 4)))[0]
        sub = {sid: "ID", MGR + 0x300 + sid * 0x30: "REC"}
        res[name] = (obj, vt, [c if c[0] in ("alloc", "ctor", "vcall") else
                               (c[0],) + tuple(sub.get(x, x) for x in c[1:3]) for c in st["calls"]])
    assert res["orig"][0] == res["c5"][0] == 0x40600000 and res["orig"][1] == C5.VT_TEST and res["c5"][1] == VT_COPY + 8
    assert res["orig"][2] == res["c5"][2]
    dat = e["C5DAT2"][2]
    vt_new = dat[VT_COPY - CAVE:VT_COPY - CAVE + (C5.VT_TEST_END - C5.VT_TEST) + 8]
    vt_old = rom(C5.VT_TEST - 8, len(vt_new))
    diff = [i - 8 for i in range(0, len(vt_new), 4) if vt_new[i:i + 4] != vt_old[i:i + 4]]
    assert diff == sorted([C5.VT_SLOT_BUILD, C5.VT_SLOT_EVENT, C5.VT_SLOT_FOCUS]), diff
    return f"Factory: Screen 0x68 wie 0x46 ({len(res['c5'][2])} Aufrufe gleich, C5F/HC5F aus 1.88), vtable-Kopie weicht in genau 3 Eintraegen ab"


def selftest_focus(e, sym):
    n = 0
    for e6 in (0, 0x46, 0x68, 0x7B, 0xFF):
        pre = lambda uc, st, e6=e6: uc.mem_write(PAGE + 0xE6, bytes([e6]))
        for k in list(range(0x50)) + [0x123, 0xFFF]:
            b = run(sym["c5_focus"], C5C_ADDR, C5C_ADDR + C5C_SLOT, blob_patches(e), args=(PAGE, RES_C5 + k), pre=pre)
            assert b["calls"] == [] and b["r0"] - RES_C5 == (2 if k == 0 else k), (e6, k)
            if k < 0x23:
                a = run(C5.ORIG_FOCUS, C5.ORIG_FOCUS, C5.ORIG_FOCUS_END, args=(PAGE, RES_TEST + k), pre=pre)
                assert a["r0"] - RES_TEST == b["r0"] - RES_C5
            n += 1
    return f"c5_focus: {n} Faelle (Wurzel -> Tab-Zeile, sonst unveraendert; 0..0x22 wie 0x024acc20)"


def selftest_tabs(e):
    """FUN_024aec54 mit TABP/TABK/TABPD/TABKD aus 1.88, OHNE HC5T: Ring ueber 15 bzw. 16 Seiten; die Stelle des frueheren
    Hooks ist wieder original."""
    from apply_patch import PATCHES
    lo, hi = 0x024AEC54, 0x024AEDA4
    patches = blob_patches(e) + [(PATCHES[k][0], PATCHES[k][2]) for k in ("TABP", "TABK", "TABPD", "TABKD")]
    assert (PATCHES["TABP"][2], PATCHES["TABPD"][2]) == (struct.pack("<I", TAB_N), struct.pack("<I", TAB_D))
    sx = lambda v: v - (1 << 32) if v & 0x80000000 else v

    def nav(cur, d, step, dbg, group, pat=patches, flag=0x37):
        sdiv = lambda r, s, st: (int(sx(r[0]) / sx(r[1])), sx(r[0]) - int(sx(r[0]) / sx(r[1])) * sx(r[1]))
        st = run(lo, lo, hi, pat, args=(0, cur, d, step), stack=(0, dbg, group, 0), ret={0x02712C44: sdiv},
                 pre=lambda uc, st: uc.mem_write(C5.DBG_FLAG, bytes([flag])))
        return st["r0"]
    for dbg, lst in ((0, C5.TAB_NORMAL), (1, C5.TAB_DEBUG)):
        for i, cur in enumerate(lst):
            for step in (1, 2, 3):
                assert nav(cur, 1, step, dbg, 0) == lst[(i + step) % len(lst)]
                assert nav(cur, 0, step, dbg, 0) == lst[(i - step) % len(lst)]
    assert nav(0x44, 1, 1, 0, 0) == SCREEN and nav(SCREEN, 1, 1, 0, 0) == 0x37 and nav(0x37, 0, 1, 0, 0) == SCREEN
    assert nav(SCREEN, 1, 1, 0, 1) == 0x37 and nav(SCREEN, 0, 1, 0, 1) == 0x3D
    for fl in (0, 1, 0x37, 0xFF):                              # das fruehere Debug-Byte hat keine Wirkung mehr
        assert nav(0x40, 1, 1, 0, 0, flag=fl) == 0x41
    return "Tab-Navigation: 15 Seiten normal / 16 mit echtem Debug-Flag, C4 -> C5 -> Aufnahme 1; RAM-Byte 0x40409518 ohne Wirkung"


def selftest_bwa4(code):
    from unicorn import UC_HOOK_MEM_WRITE
    from apply_patch import PATCHES
    MBOX, BUF = 0x40080020, 0x40600000
    old, old3 = PATCHES["CAVEBWA"][2], PATCHES["CAVEBWA3"][2]
    diff = [i for i in range(0, 0x80, 4) if code[i:i + 4] != old3[i:i + 4]]
    assert len(diff) == 2, diff                                # nur cmp/beq -> tst/bne
    n = 0
    for b1 in range(256):
        for extra in (bytes(range(10)), bytes([0xFF] * 10)):
            mb = bytearray(extra)
            mb[1] = b1
            for guard, store, val in ((1, STORE, 0), (1, STORE, 1), (1, STORE, 2), (1, STORE, 0xFF), (1, STORE, 0x7E),
                                      (1, STORE, 0x41), (0, STORE, 1), (0xFFFFFFFE, STORE, 1), (1, 0, 1)):
                outs = []
                for blob in (code, old):
                    got, writes = {}, []

                    def pre(uc, st, guard=guard, store=store, val=val, writes=writes):
                        uc.mem_write(MBOX, bytes(mb))
                        uc.mem_write(CAM_GUARD, struct.pack("<I", guard))
                        uc.mem_write(CAM_OBJ + 0xC, struct.pack("<I", store))
                        uc.mem_write(STORE + SET_OFF, bytes([val]))
                        uc.hook_add(UC_HOOK_MEM_WRITE, lambda u, acc, a, sz, v, d: writes.append(a))
                    ret = {BW.SW_COPY: lambda r, s, st, got=got: got.update(
                        r0=r[0], data=bytes(st["uc"].mem_read(r[1], 10))) or 0}
                    st = run(CAVE_BWA, CAVE_BWA, CAVE_BWA + 0x80, [(CAVE_BWA, blob.ljust(0x80, b"\xff"))],
                             args=(BUF, MBOX), pre=pre, ret=ret)
                    assert bytes(st["uc"].mem_read(MBOX, 10)) == bytes(mb), "Mailbox veraendert"
                    assert all(SP0 - 0x18 <= a < SP0 for a in writes)
                    assert got["r0"] == BUF
                    outs.append(got["data"])
                off = guard & 1 and store and val & G.BIT_BW
                exp = bytearray(mb)
                exp[1] = b1 & ~0x80 if (b1 & 2 or off) else b1 | 0x82
                assert outs[0] == bytes(exp), (b1, guard, store, val)
                if not off:
                    assert outs[0] == outs[1]
                n += 1
    return f"CAVEBWA4: {n} Faelle; Bit 0 = 0 wie CAVEBWA, Bit 0 = 1 Movie bleibt Movie; 2 Befehle anders als CAVEBWA3"


def selftest_tab5(e, sym):
    """Aufbau C1..C4 mit Hook HC5Nn gegen ohne: identische Aufrufe, plus direkt nach add_child(Tab, Fokusanker):
    builder(), builder_group(b, Gruppe 0x1410), widget(b, '5', 480, 8), add_child(Tab, Widget)."""
    lo5 = sym["c5_tab5"]
    for (name, gid, hook), n in zip(CPAGES, "1234"):
        a, kids_a, _, tab_a = page_tab(gid, hook)
        b, kids_b, obj_b, tab_b = page_tab(gid, hook, blob_patches(e) + [(hook, e[f"HC5N{n}"][2])],
                                           raw=[(C5C_ADDR, C5C_ADDR + C5C_SLOT)])
        assert tab_a == tab_b
        extra = [c for c in b if c[0] == FW["builder_group"] and c[2] == GROUP]
        assert len(extra) == 1
        i = b.index(extra[0])
        w = b[i + 1]
        assert w[0] == FW["widget"] and w[1:4] == (RES_C5 + R_FIVE, FIVE_X, FIVE_Y), w
        assert b[i + 2] == (FW["add_child"], tab_b, w[4], b[i + 2][3], b[i + 2][4]) and b[i + 2][0] == FW["add_child"]
        prev = b[i - 1]
        assert prev[0] == FW["add_child"] and prev[1] == tab_b and obj_b[prev[2]][0] == (gid << 12) + (kids_a[-1][1] & 0xFFF)
        # ohne die drei Zusatzaufrufe ist das Protokoll gleich (Objektadressen danach um eins verschoben -> normalisieren)
        rest = b[:i] + b[i + 3:]
        assert len(rest) == len(a)
        ren = {w[4]: None}
        na = C5.norm_build([c for c in a if c[0] in (FW["widget"], FW["add_child"], FW["add_focus"], FW["link"])], gid << 12)
        nb = C5.norm_build([c for c in rest if c[0] in (FW["widget"], FW["add_child"], FW["add_focus"], FW["link"])], gid << 12)
        assert na == nb, name
        assert [c[0] for c in a] == [c[0] for c in rest], name
        assert kids_b[:-1] == [k for k in kids_a] and kids_b[-1] == ("c", RES_C5 + R_FIVE, FIVE_X, FIVE_Y)
    return "c5_tab5: C1..C4 mit Hook = Original-Aufbau + (Gruppe 0x1410 anmelden, Widget '5' bei (480,8), an den Tab-Container)"


def selftest_reg(e, sym):
    """Review M1: die Gruppe 0x1410 wird nur angemeldet, wenn ihr Zeiger noch nicht in der Gruppenliste des Builders
    steht (begin [b+4], end [b+8]); geprueft fuer c5_build und c5_tab5 (aus C4)."""
    BLD, LST = 0x50070000, 0x50071000
    assert rom(0x0285A2D8, 8) == s12.asm("ldr r0, [r0, #4]\nbx lr", 0) and rom(0x0285A2B8, 8) == s12.asm("ldr r0, [r0, #8]\nbx lr", 0)
    g4 = find_group(0x140D)[0]
    g1 = find_group(0x140A)[0]
    n = 0
    for lst, want in (([], 1), ([GROUP], 0), ([g4, GROUP], 0), ([GROUP, g4, g1], 0), ([g4, g1], 1), ([g4, GROUP + 20], 1)):
        def pre(uc, st, lst=lst):
            uc.mem_write(LST, struct.pack(f"<{len(lst) + 1}I", *lst, GROUP))      # hinter end steht GROUP: darf nicht zaehlen
            uc.mem_write(BLD + 4, struct.pack("<II", LST, LST + 4 * len(lst)))
            uc.mem_write(CAMOBJ + 0xC, struct.pack("<I", STORE))
        ret = {FW["cam"]: lambda r, s, st: CAMOBJ, FW["find"]: lambda r, s, st: st["newobj"](), FW["set_text"]: lambda r, s, st: 0}
        st = run(sym["c5_build"], C5C_ADDR, C5C_ADDR + C5C_SLOT, blob_patches(e), pre=pre, ret=ret,
                 raw=[C5.RAW_GET, C5.RAW_RD, C5.RAW_BANK])
        reg = [c for c in st["calls"] if c[0] == FW["builder_group"]]
        assert reg == ([(FW["builder_group"], BLD, GROUP, reg[0][3], reg[0][4])] if want else []), (lst, reg)
        assert len([c for c in st["calls"] if c[0] == FW["widget"]]) == 50
        calls, kids, _, _ = page_tab(0x140D, CPAGES[3][2], blob_patches(e) + [(CPAGES[3][2], e["HC5N4"][2])],
                                     raw=[(C5C_ADDR, C5C_ADDR + C5C_SLOT)], pre=pre)
        reg = [c for c in calls if c[0] == FW["builder_group"] and c[2] == GROUP]
        assert len(reg) == want and kids[-1] == ("c", RES_C5 + R_FIVE, FIVE_X, FIVE_Y), (lst, reg)
        n += 1
    return f"Gruppen-Anmeldung: {n} Listen (leer, enthaelt 0x1410, nur fremde) -> c5_build und c5_tab5 melden genau dann an, wenn der Zeiger fehlt"


def selftest_layout(e):
    spans = sorted((a, a + len(n), k) for k, (a, o, n, d) in e.items() if not k.startswith("V"))
    from apply_patch import PATCHES
    spans.append((PATCHES["C5F"][0], PATCHES["C5F"][0] + len(PATCHES["C5F"][2]), "C5F"))
    spans.sort()
    for (a0, a1, k0), (b0, b1, k1) in zip(spans, spans[1:]):
        assert a1 <= b0, (k0, k1)
    s86 = (ROOT / "build/fwdc230b_dec_s86.bin")
    assert s86.exists()
    d = s86.read_bytes()
    assert d[CAVE - ROM:CAVE_END - ROM] == b"\xff" * (CAVE_END - CAVE), "Cave in 1.86 belegt"
    for k, (a, o, n, _) in e.items():
        if k.startswith(("G", "HC5N")) and k != "GAFL":
            old = {"GHS3C": "HS3C"}.get(k, k[1:])
            if k.startswith("G"):
                assert d[a - ROM:a - ROM + len(n)] == PATCHES[old][2], k      # 1.86 hat dort den alten Hook
            else:
                assert d[a - ROM:a - ROM + 4] == o, k
    assert d[G.AFL_ADDR - ROM:G.AFL_ADDR - ROM + 4] == PATCHES["AFL1"][2]
    return "Layout: Patches ueberlappungsfrei (inkl. C5F aus 1.88), Cave 0x02AF0000..1BFF in 1.86 frei, Hook-Stellen in 1.86 wie erwartet"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--entries", action="store_true")
    ap.add_argument("--check", action="store_true")
    a = ap.parse_args()
    res, code, sym, lab, ent = build_all()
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
    from apply_patch import PATCHES
    print(selftest_fw(res))
    print(C5.selftest_setting_unused())
    print(selftest_layout(res))
    print(selftest_build(res, sym, ent))
    print(selftest_event(res, sym))
    print(selftest_real_setter(res, sym))
    print(selftest_factory(res))
    print(selftest_focus(res, sym))
    print(selftest_tabs(res))
    print(selftest_bwa4(res["CAVEBWA4"][2]))
    print(selftest_tab5(res, sym))
    print(selftest_reg(res, sym))
    print(G.selftest(res, lab, PATCHES))
    print(f"C5C2: {len(code)} B @0x{C5C_ADDR:08X} (Slot {C5C_SLOT:#x}), c5_event @0x{sym['c5_event']:08X}, c5_tab5 "
          f"@0x{sym['c5_tab5']:08X}; C5GRP {len(res['C5GRP'][2])} B; C5G {len(res['C5G'][2])} B")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
