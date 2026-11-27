#!/usr/bin/env python3
"""
build_stage_ini.py — Stufe 1.96 (Rueckweg 1.97): 1.94 + Konfig-Datei MODCFG.INI + Log-Ring/Logdateien.
Notiz: notes/stage_ini.md. Quelle tools/mod/mod_ini.c, mod_cfg.h, mod_ini.ld.

  MODC    C-Blob 0x02AF2400 (Slot 0x1C00): Sprungtabelle +0 Huelle mod_v_mline (Hook), +4 mod_log, +8 mod_cfg_int,
          +0xC mod_cfg_str. Block ~10 KiB per Firmware-Malloc (Anker 0x40409518), nur im GUI-Kontext angelegt.
  HMENS2  0x0245F710 FUN_0245f62c (Zeile [Firmware Info]): bl 0x0270b4bc -> bl MODC (ersetzt HMENS = bl FD3SN3).
          MODC springt am Ende mit unveraendertem sp/lr nach FD3SN3 0x02AE0000 (Ausloesezaehler + Diagnosedateien).

  PYTHONPATH=build/pytools:build/pylib python3 tools/cave/build_stage_ini.py [--quick|--entries|--check]
Image 96 = Stufe 94 mit HMENS2+MODC statt HMENS, Version 1.96; 13r97 = Stufe 13 mit 1.97.
"""
import argparse, random, re, struct, sys, tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT / "tools/cave"))
sys.path.insert(0, str(ROOT / "tools"))
import build_stage12 as s12                     # noqa: E402
import build_stage_eye2 as e2                   # noqa: E402
import build_stage_c5 as C5                     # noqa: E402
import build_stage_hpdiag as H                  # noqa: E402

ROM = 0x02000000
DEC = C5.DEC
S94_PATH = ROOT / "build/fwdc230b_dec_s94.bin"
MOD_DIR = ROOT / "tools/mod"
MOD_ADDR, MOD_SLOT = 0x02AF2400, 0x1C00
HOOK, HOOK_ORIG = 0x0245F710, bytes.fromhex("69af0aeb")         # bl 0x0270b4bc
HPF = 0x02AE0000
FW = dict(otm=0x024C4768, malloc=0x0270C56C, irqoff=0x026D592C, irqon=0x026D5940, dly=0x0270BF34,
          ready=0x026F0CEC, wrok=0x026F0D10, open=0x026EFF48, read=0x026F0098, write=0x026F012C, close=0x026F000C)
FS_CALLS = ("ready", "wrok", "open", "read", "write", "close")
FS_DEPTH_MAX = 152                               # wie FD3SN3: FUN_025d671c an derselben Aufrufstelle (Rahmen 152 B)
ANCHOR, ANCHOR_MAGIC, ANCHOR_TRY, PTR_XOR = 0x40409518, 0x31444F4D, 0x54444F4D, 0xA5C3965A
BLK_MAGIC, LAYOUT, TRIES = 0x4746434D, 1, 8
FS_VT, APP_GRD, APP_OBJ, APP_VT, LVCNT = 0x02A62054, 0x4040AA4C, 0x4047C778, 0x02A6456C, 0x4041DB6C
GAP_MS, MAXSCAN, MAXNUM = 2000, 100, 9999


def hdr_consts():
    s = (MOD_DIR / "mod_cfg.h").read_text()
    g = lambda n: int(re.search(rf"#define {n}\s+(0x[0-9A-Fa-f]+|\d+)u", s).group(1), 0)
    return {n: g(n) for n in ("MOD_ANCHOR", "MOD_ANCHOR_MAGIC", "MOD_PTR_XOR", "MOD_BLK_MAGIC", "MOD_LAYOUT", "MOD_TRIES",
                              "MOD_NENT", "MOD_KEYLEN", "MOD_VALLEN", "MOD_LINELEN", "MOD_FILEMAX", "MOD_RING",
                              "MOD_LOGLINE")}


K = hdr_consts()
NENT, KEYLEN, VALLEN, LINELEN, FILEMAX, RING, LOGLINE = (K[n] for n in ("MOD_NENT", "MOD_KEYLEN", "MOD_VALLEN",
                                                                      "MOD_LINELEN", "MOD_FILEMAX", "MOD_RING", "MOD_LOGLINE"))
assert (K["MOD_ANCHOR"], K["MOD_ANCHOR_MAGIC"], K["MOD_PTR_XOR"], K["MOD_BLK_MAGIC"], K["MOD_LAYOUT"], K["MOD_TRIES"]) == \
    (ANCHOR, ANCHOR_MAGIC, PTR_XOR, BLK_MAGIC, LAYOUT, TRIES)
ENT = KEYLEN + VALLEN + 8
O = dict(magic=0, self=4, size=8, layout=12, seq=0x10, nent=0x14, st=0x18, t_load=0x1C, lines=0x20, nunk=0x24, t_try=0x28,
         ntry=0x2C, log_head=0x30, log_done=0x34, log_lost=0x38, log_fnum=0x3C, log_st=0x40, mtxt=0x44, ent=0x80)
O["stg"] = O["ent"] + NENT * ENT
O["line"] = O["stg"] + NENT * ENT
O["path"] = O["line"] + LINELEN
O["rbuf"] = O["path"] + 16
O["ring"] = O["rbuf"] + FILEMAX + 4
BLK_SIZE = O["ring"] + RING
VERSIONS = {96: "1.94 + Konfig-Datei MODCFG.INI + Log (MODC/HMENS2)", 97: "Rollback 13r nach Stufe 1.96"}
DESC_MODC = ("C-Blob 1.96 (zig, tools/mod/mod_ini.c): Sprungtabelle 0x02AF2400 +0 Huelle Hook HMENS2 (MODCFG.INI von C: oder D: "
             "lesen, nur bei LOG=1 Ring -> neue Datei MODLnnnn.TXT, Menuetext 'Ver:1.96 sss', dann b FD3SN3 0x02AE0000 mit "
             "unveraendertem sp/lr), +4 mod_log, +8 mod_cfg_int, +0xC mod_cfg_str; Block per Firmware-Malloc, Anker 0x40409518")
DESC_HMENS2 = ("FUN_0245f62c (Menue Firmware-Info): bl 0x0270b4bc -> bl MODC 0x02AF2400 (Konfig/Log, danach weiter nach FD3SN3 "
               "wie HMENS); ersetzt HMENS")


# ===========================================================================
# Bau
# ===========================================================================
def build_c():
    v = e2.zig("version", capture=True).stdout.strip()
    assert v == e2.ZIG_VERSION, f"zig {v} != {e2.ZIG_VERSION}"
    elf = Path(tempfile.mkdtemp()) / "modc.elf"
    # -Os (6,7 KiB statt 9,7 KiB mit -O2); -g, weil zig bei -Os sonst die Symboltabelle entfernt
    e2.zig("cc", *e2.CFLAGS, "-Os", "-g", "-I", str(MOD_DIR), str(MOD_DIR / "mod_ini.c"), "-o", str(elf),
           "-T", str(MOD_DIR / "mod_ini.ld"), "-Wl,--gc-sections", "-Wl,--entry=mod_entry", capture=True)
    code, sym = H._text(elf.read_bytes(), MOD_ADDR)
    assert sym["mod_entry"] == MOD_ADDR and len(code) <= MOD_SLOT and len(code) % 4 == 0, (hex(sym["mod_entry"]), len(code))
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
    e = {"MODC": (MOD_ADDR, b"\xff" * len(code), code, DESC_MODC),
         "HMENS2": (HOOK, HOOK_ORIG, H.bl(HOOK, MOD_ADDR), DESC_HMENS2)}
    e.update(version_entries())
    return e


def s94():
    assert S94_PATH.exists(), "build/fwdc230b_dec_s94.bin fehlt: python3 tools/build_all.py --only 94"
    return S94_PATH.read_bytes()


def image96(e):
    d = bytearray(s94())
    for k in ("MODC", "VN96A", "VN96B", "V96A", "V96B"):
        a, o, n, _ = e[k]
        cur = bytes(d[a - ROM:a - ROM + len(o)])
        assert cur == o or (k.startswith("V") and len(o) <= 2), (k, cur.hex())
        d[a - ROM:a - ROM + len(n)] = n
    assert d[HOOK - ROM:HOOK - ROM + 4] == H.bl(HOOK, HPF), "s94: HMENS"
    d[HOOK - ROM:HOOK - ROM + 4] = e["HMENS2"][2]
    return bytes(d)


# ===========================================================================
# Firmware-Fakten
# ===========================================================================
def selftest_fw(e):
    d94 = s94()
    r = lambda a, n, d=DEC: d[a - ROM:a - ROM + n]
    w = lambda a, d=DEC: struct.unpack_from("<I", d, a - ROM)[0]
    assert r(HOOK, 4) == HOOK_ORIG and r(HOOK, 4, d94) == H.bl(HOOK, HPF), "Hook: Original bl 0x0270b4bc, s94 bl FD3SN3"
    assert s12.branch_target(r(HPF, 4, d94), HPF)[1:] == (0xE, False), "FD3SN3 +0: b hpf_mline"
    from apply_patch import PATCHES
    assert r(HPF, len(PATCHES["FD3SN3"][2]), d94) == PATCHES["FD3SN3"][2], "FD3SN3 in s94"
    assert r(MOD_ADDR, MOD_SLOT, d94) == b"\xff" * MOD_SLOT and r(MOD_ADDR, MOD_SLOT) == b"\xff" * MOD_SLOT, "Cave belegt"
    # Firmware-Funktionen (Bytes wie in hp_file.ld/fd3s.ld benutzt; read/irq/malloc neu)
    assert r(FW["irqoff"], 20).hex() == "00000fe10010a0e1801081e301f02fe11eff2fe1", "irq_off"
    assert r(FW["irqon"], 8).hex() == "00f02fe11eff2fe1", "irq_on"
    assert r(FW["malloc"], 4) == s12.asm("b 0x0270c4ec", FW["malloc"]), "malloc"
    rd = [f"{i.mnemonic} {i.op_str}" for i in s12.dis(r(FW["read"], 0x8c), FW["read"])]
    assert rd[0] == "push {r4, r5, r6, r7, r8, sb, sl, lr}" and rd[1] == "movs r6, r1" and "ldr r6, [r0, #0x18]" in rd \
        and rd[-1] == "pop {r4, r5, r6, r7, r8, sb, sl, pc}", rd
    drv = [f"{i.mnemonic} {i.op_str}" for i in s12.dis(r(0x02572F44, 0x7c), 0x02572F44)]
    assert drv[-2:] == ["asr r0, r5, #0x1f", "add r0, r0, #1"] and "bl #0x2e8a2dc" in drv, "Treiber read: 1 wenn >= 0"
    assert [f"{i.mnemonic} {i.op_str}" for i in s12.dis(r(0x02E8A2DC, 0x30), 0x02E8A2DC)][8:10] == \
        ["ldrne r0, [sp]", "bne #0x2e8a308"], "read liefert Byteanzahl intern, Huelle nur bool"
    for k in ("open", "write", "close", "ready", "wrok", "otm", "dly"):           # dieselben Adressen wie FD3SN3
        src = (ROOT / "tools/hp/hp_file.ld").read_text()
        nm = {"open": "fw_fs_open", "write": "fw_fs_write", "close": "fw_fs_close", "ready": "fw_fs_ready",
              "wrok": "fw_fs_wrok", "otm": "fw_get_otm", "dly": "fw_sd_dly"}[k]
        assert int(re.search(rf"{nm}\s*=\s*(0x[0-9A-Fa-f]+)", src).group(1), 16) == FW[k], k
    g = (ROOT / "tools/fd3/fd3_glue.c").read_text() + (ROOT / "tools/fd3/fd3_sdlog.c").read_text()
    assert "#define LVCNT     (0x4041DB28u + 0x44u)" in g and 0x4041DB28 + 0x44 == LVCNT
    for n, v in (("FS_VT", FS_VT), ("APP_GRD", APP_GRD), ("APP_OBJ", APP_OBJ), ("APP_VT", APP_VT)):
        assert re.search(rf"#define {n}\s+0x{v:08X}u", g), n
    # Anker: im Original nur die zwei Literale von FUN_024aec54 (TABP/TABPD, in s94 auf C5DAT umgebogen), sonst weder
    # Literal noch movw/movt (ARM/Thumb) im Bereich 0x40409400..0x4040953F; Nachbarn enden vor dem Anker.
    for img, exp in ((DEC, {0x024AF9A8: 0x40409526, 0x024AF9AC: 0x40409518}), (d94, {})):
        ws = struct.unpack_from(f"<{0xBA0000 // 4}I", img, 0)
        hits = {ROM + 4 * i: x for i, x in enumerate(ws) if ANCHOR <= x < ANCHOR + 28}
        assert hits == exp, {hex(a): hex(x) for a, x in hits.items()}
    near = {ROM + 4 * i: x for i, x in enumerate(struct.unpack_from(f"<{0xA80000 // 4}I", DEC, 0)) if 0x40409500 <= x < 0x40409540}
    assert set(near.values()) == {0x40409508, 0x4040950C, 0x40409514, 0x40409518, 0x40409526, 0x40409535, 0x40409538}, \
        sorted(hex(x) for x in set(near.values()))
    assert (w(0x029879C0), w(0x029879C4)) == (0x40409508, 2), "0x40409508: Tabelle (Zeiger, Anzahl 2) -> endet vor 0x4040950C"
    gd = [f"{i.mnemonic} {i.op_str}" for i in s12.dis(r(0x026D6378, 8), 0x026D6378)]
    assert gd == ["ldr r0, [pc, #0xef4]", "bl #0x27126ac"] and w(0x026D6378 + 8 + 0xEF4) == 0x40409514, \
        "0x40409514 = Guard-Wort (cxa_guard 0x027126ac, 4 B)"
    # movw #0x95xx + movt #0x4040 (gleiches Register, <= 5 Befehle danach), ARM und Thumb
    hs = struct.unpack_from(f"<{0xA80000 // 2}H", DEC, 0)
    t32 = lambda h1, h2: (h1 & 0xF) << 12 | ((h1 >> 10) & 1) << 11 | ((h2 >> 12) & 7) << 8 | (h2 & 0xFF)
    for k in range(len(hs) - 1):
        h1, h2 = hs[k], hs[k + 1]
        if (h1 & 0xFBF0) == 0xF240 and not h2 & 0x8000 and 0x9500 <= t32(h1, h2) < 0x9540:
            for j in range(k + 2, min(k + 12, len(hs) - 1)):
                g1, g2 = hs[j], hs[j + 1]
                assert not ((g1 & 0xFBF0) == 0xF2C0 and not g2 & 0x8000 and (g2 >> 8) & 0xF == (h2 >> 8) & 0xF
                            and t32(g1, g2) == 0x4040), f"Thumb movw/movt @{ROM + 2 * k:#x}"
    aw = struct.unpack_from(f"<{0xA80000 // 4}I", DEC, 0)
    imm16 = lambda x: ((x >> 16) & 0xF) << 12 | (x & 0xFFF)
    for i, x in enumerate(aw):
        if (x >> 20) & 0xFF == 0x30 and (x >> 28) != 0xF and 0x9500 <= imm16(x) < 0x9540:
            for y in aw[i + 1:i + 6]:
                assert not ((y >> 20) & 0xFF == 0x34 and imm16(y) == 0x4040 and (y >> 12) & 0xF == (x >> 12) & 0xF), \
                    f"ARM movw/movt @{ROM + 4 * i:#x}"
    from build_all import STAGES
    l94 = STAGES["94"][2].split(",")
    assert "HMENS" in l94 and "FD3SN3" in l94 and "TABP" in l94 and "TABPD" in l94 and "C5T" not in l94
    for k in l94:                                                     # keine Ueberlappung mit MODC
        a, _, n, _ = PATCHES[k]
        assert a + len(n) <= MOD_ADDR or MOD_ADDR + MOD_SLOT <= a or k == "HMENS", k
    return (f"Firmware: Hook/FD3SN3/Cave, irq/malloc/read (Treiber bool), API-Adressen == FD3SN3, Konstanten == fd3, "
            f"Anker 0x{ANCHOR:08X} ohne Leser (Literal/movw ARM+Thumb), s94-Patches ueberlappen MODC nicht")


def selftest_audit(code, sym):
    allowed = set(FW.values()) - {FW["dly"]} | {FW["dly"], HPF}
    cend = sym["__mod_code_end"]
    a = H.audit(code, MOD_ADDR, cend, allowed, veneer_end=None, name="MODC")
    exp = s12.asm(f"""
        b {sym['mod_v_mline']:#x}
        b {sym['mod_log']:#x}
        b {sym['mod_cfg_int']:#x}
        b {sym['mod_cfg_str']:#x}
        push {{r0, r1, r2, lr}}
        bl {sym['mod_mline_c']:#x}
        mov r1, r0
        pop {{r0, r2, r3, lr}}
        b {HPF:#x}""", MOD_ADDR)
    assert code[:len(exp)] == exp and sym["mod_v_mline"] == MOD_ADDR + 16, "Sprungtabelle/Huelle != Quelle"
    return f"Audit: {a['insn']} Befehle, {a['code_bytes']} B Code + {len(code) - a['code_bytes']} B Daten, max sub sp {a['maxsub']}, " \
           f"externe Ziele = Allowlist ({len(allowed)}), Huelle bytegenau"


# ===========================================================================
# Referenz (Python) fuer Parser, Status, Log
# ===========================================================================
def upc(c):
    return c - 32 if 0x61 <= c <= 0x7A else c


def ref_int(s):
    u = bytes(upc(c) for c in s[:7])
    if len(s) <= 7:
        if u in (b"AN", b"EIN", b"ON", b"JA", b"YES", b"TRUE"):
            return 1
        if u in (b"AUS", b"OFF", b"NEIN", b"NO", b"FALSE"):
            return 0
    if s[:1] == b"0" and s[1:2] in (b"x", b"X"):
        h = s[2:]
        if not h or any(chr(upc(c)) not in "0123456789ABCDEF" for c in h):
            return None
        v = 0
        for c in h:
            if v > 0x0FFFFFFF:
                return None
            v = v << 4 | int(chr(c), 16)
        return v - (1 << 32) if v & 0x80000000 else v
    neg = s[:1] == b"-"
    t = s[1:] if neg else s
    if not t or any(not 0x30 <= c <= 0x39 for c in t):
        return None
    v = 0
    for c in t:
        d = c - 0x30
        if v > 214748364 or (v == 214748364 and d > (8 if neg else 7)):
            return None
        v = v * 10 + d
    return -v if neg else v


def ref_parse(data):
    rb = bytearray(FILEMAX + 4)
    rb[:min(len(data), FILEMAX)] = data[:FILEMAX]
    ents, st = [], dict(err=0, eline=0, full=0)

    def perr(ln):
        if st["err"] == 0:
            st["eline"] = ln
        st["err"] += 1

    def line(L, ln):
        s, e = 0, len(L)
        while s < e and L[s] in (0x20, 9):
            s += 1
        while e > s and L[e - 1] in (0x20, 9):
            e -= 1
        L = L[:e]
        if s >= e or L[s] in b"#;[":
            return
        eq = L.find(b"=", s)
        if eq < 0:
            return perr(ln)
        ke = eq
        while ke > s and L[ke - 1] in (0x20, 9):
            ke -= 1
        kl = ke - s
        if kl == 0 or kl > KEYLEN - 1:
            return perr(ln)
        key = bytes(upc(c) for c in L[s:ke])
        if any(not (0x41 <= c <= 0x5A or 0x30 <= c <= 0x39 or c == 0x5F) for c in key):
            return perr(ln)
        v = eq + 1
        while v < e and L[v] in (0x20, 9):
            v += 1
        val = L[v:e]
        if len(val) > VALLEN - 1:
            return perr(ln)
        for x in ents:
            if x[0] == key:
                x[1] = val
                break
        else:
            if len(ents) >= NENT:
                st["full"] += 1
                return perr(ln)
            ents.append([key, val])

    p = 3 if rb[:3] == b"\xef\xbb\xbf" else 0
    cur, ln, over = bytearray(), 1, False
    while p < FILEMAX and rb[p]:
        c = rb[p]
        if c in (0x0A, 0x0D):
            if c == 0x0D and p + 1 < FILEMAX and rb[p + 1] == 0x0A:
                p += 1
            perr(ln) if over else line(bytes(cur), ln)
            cur, over, ln = bytearray(), False, ln + 1
        elif len(cur) < LINELEN - 1:
            cur.append(c)
        else:
            over = True
        p += 1
    if cur or over:
        perr(ln) if over else line(bytes(cur), ln)
    else:
        ln -= 1
    if rb[FILEMAX - 1]:
        perr(ln)
    out = [(k, v, ref_int(v)) for k, v in ents]
    return out, st["err"], st["eline"], ln, st["full"]


def status3(drv, code, nent, eline):
    if code == "O":
        return drv + f"{min(nent, 99):02d}"
    if code == "E":
        return f"E{min(min(eline, 255), 99):02d}"
    return {"N": "NOF", "L": "SDL", "M": "SDM", "F": "SDF", "R": "SDR"}.get(code, "XXX")


def logline(now, text):
    t = f"{now % 100000000:08d} ".encode() + text[:LOGLINE - 2 - 9]
    return t + b"\r\n"


# ===========================================================================
# Emulator
# ===========================================================================
class Cam:
    """Unicorn-Kamera: Image 96, RAM-Fenster, Firmware-Funktionen als Modell (Datei-API, otm, malloc, irq, dly)."""
    SP0, WIDGET, TXT = 0x40F0F000, 0x4123ABC0, 0x40F08000
    FSO = 0x40450000

    def __init__(self, img, blk_addr=0x40800000, hi=False):
        from unicorn import Uc, UC_ARCH_ARM, UC_MODE_ARM, UC_HOOK_CODE
        from unicorn import arm_const as A
        self.A = A
        uc = self.uc = Uc(UC_ARCH_ARM, UC_MODE_ARM)
        uc.mem_map(ROM, 0x01000000)
        uc.mem_write(ROM, img[:0x01000000])
        uc.mem_map(0x40400000, 0x100000)
        uc.mem_map(0x40800000, 0x100000)
        uc.mem_map(0x40F00000, 0x10000)
        if hi:
            uc.mem_map(0xBFF00000, 0x100000)
        uc.mem_write(ANCHOR, bytes(range(0x37, 0x37 + 28)))      # .data-Muell wie nach dem Boot
        uc.mem_write(APP_GRD, struct.pack("<I", 1))
        uc.mem_write(APP_OBJ, struct.pack("<I", APP_VT))
        uc.mem_write(APP_OBJ + 0x10, struct.pack("<I", self.FSO))
        uc.mem_write(self.FSO, struct.pack("<I", FS_VT))
        self.blk_addr = blk_addr
        self.now = 1000
        self.files = {}                                            # "C:\\X" -> bytearray
        self.ready = {"C": True, "D": False}
        self.wrok = {"C": True, "D": True}
        self.lv = False
        self.fail = set()                                          # ("open", path) / ("read",) / ("write", path) / ("close", path) / "otm" / "malloc"
        self.malloc_ret = None
        self.mallocs = 0
        self.handles = {}
        self.hn = 0x100
        self.irq = 0
        self.irqmax = 0
        self.calls = []
        self.depth = {}
        fw_at = {v: k for k, v in FW.items()}
        for a in fw_at:
            uc.mem_write(a, bytes.fromhex("1eff2fe1"))            # bx lr, Modell im Hook
        uc.hook_add(UC_HOOK_CODE, self._fw, begin=min(fw_at), end=max(fw_at))
        self.fw_at = fw_at

    def r(self, n):
        return self.uc.reg_read(getattr(self.A, f"UC_ARM_REG_{n.upper()}"))

    def w(self, n, v):
        self.uc.reg_write(getattr(self.A, f"UC_ARM_REG_{n.upper()}"), v & 0xFFFFFFFF)

    def rd32(self, a):
        return struct.unpack("<I", self.uc.mem_read(a, 4))[0]

    def cstr(self, a, n=64):
        return bytes(self.uc.mem_read(a, n)).split(b"\0")[0]

    def _fw(self, uc, a, size, _):
        k = self.fw_at.get(a)
        if k is None:
            return
        ret = 0
        sp = self.r("sp")
        if k in FS_CALLS:
            self.depth[k] = max(self.depth.get(k, 0), self.top_sp - sp)
            assert self.r("r0") == self.FSO, (k, hex(self.r("r0")))
        if k == "otm":
            ret = 1 if "otm" in self.fail else 0
            if not ret:
                uc.mem_write(self.r("r0"), struct.pack("<II", 0, self.now))
        elif k == "malloc":
            self.mallocs += 1
            assert (self.r("r0"), self.r("r1"), self.r("r2")) == (0, BLK_SIZE, 0)
            ret = 0 if "malloc" in self.fail else (self.malloc_ret if self.malloc_ret is not None else self.blk_addr)
            if ret and ret == self.blk_addr:
                uc.mem_write(ret, b"\xA5" * BLK_SIZE)              # Muell
        elif k == "irqoff":
            assert self.irq == 0, "irq_off verschachtelt"
            self.irq += 1
            ret = 0x13
        elif k == "irqon":
            assert self.irq == 1 and self.r("r0") == 0x13, "irq_on ohne off / falscher Zustand"
            self.irq -= 1
        elif k == "dly":
            assert self.r("r0") == 300
            if self.lv:
                uc.mem_write(LVCNT, struct.pack("<I", self.rd32(LVCNT) + 1))
            ret = 1
        elif k in ("ready", "wrok"):
            dn = self.cstr(self.r("r1"))
            assert dn in (b"C:", b"D:"), dn
            ret = int((self.ready if k == "ready" else self.wrok)[chr(dn[0])])
            self.calls.append((k, dn.decode()))
        elif k == "open":
            path = self.cstr(self.r("r1")).decode()
            mode, hp = self.r("r2"), self.r("r3")
            self.calls.append(("open", path, mode))
            assert mode in (0, 1)
            assert self.ready[path[0]], "open auf nicht bereitem Laufwerk"
            ok = ("open", path) not in self.fail
            if mode == 1:
                ok = ok and path in self.files
            else:
                assert path not in self.files, f"Modus 0 auf vorhandene Datei {path}"
                assert self.wrok[path[0]], "Schreiben auf geschuetztes Laufwerk"
                if ok:
                    self.files[path] = bytearray()
            if ok:
                self.hn += 4
                self.handles[self.hn] = [path, mode, 0]
                uc.mem_write(hp, struct.pack("<I", self.hn))
            ret = int(ok)
        elif k == "read":
            h, buf, n = self.r("r1"), self.r("r2"), self.r("r3")
            assert h in self.handles and self.handles[h][1] == 1, "read auf falschem Handle"
            self.calls.append(("read", n))
            if ("read",) in self.fail:
                ret = 0
            else:
                p, _, pos = self.handles[h]
                dat = bytes(self.files[p][pos:pos + n])
                uc.mem_write(buf, dat)
                self.handles[h][2] += len(dat)
                ret = 1
        elif k == "write":
            h, buf, n = self.r("r1"), self.r("r2"), self.r("r3")
            assert h in self.handles and self.handles[h][1] == 0, "write auf Lese-Handle"
            p = self.handles[h][0]
            self.calls.append(("write", p, n))
            assert 0 < n <= RING
            if ("write", p) in self.fail:
                ret = 0
            else:
                self.files[p] += bytes(uc.mem_read(buf, n))
                ret = 1
        elif k == "close":
            h = self.r("r1")
            assert h in self.handles, "close ohne open"
            p = self.handles.pop(h)[0]
            self.calls.append(("close", p))
            ret = 0 if ("close", p) in self.fail else 1
        self.w("r0", ret)
        self.w("pc", self.r("lr"))

    def run(self, entry, args, until, sp=None, maxins=3_000_000):
        sp = sp or self.SP0
        self.top_sp = sp
        for i, v in enumerate(args):
            self.w(f"r{i}", v)
        saved = {n: 0x11110000 + i for i, n in enumerate(("r4", "r5", "r6", "r7", "r8", "r9", "r10", "r11"))}
        for n, v in saved.items():
            self.w(n, v)
        self.w("sp", sp)
        self.w("lr", until)
        self.uc.emu_start(entry, until, count=maxins)
        assert self.r("pc") == until, hex(self.r("pc"))
        assert self.r("sp") == sp, "sp nicht wiederhergestellt"
        for n, v in saved.items():
            assert self.r(n) == v, f"{n} zerstoert"
        assert self.irq == 0, "IRQ aus geblieben"
        return self.r("r0")

    def mline(self, txt=b"Ver:1.96"):
        self.calls = []
        self.uc.mem_write(self.TXT, txt + b"\0")
        self.top_sp = self.SP0
        self.w("r0", self.WIDGET)
        self.w("r1", self.TXT)
        saved = {n: 0x22220000 + i for i, n in enumerate(("r4", "r5", "r6", "r7", "r8", "r9", "r10", "r11"))}
        for n, v in saved.items():
            self.w(n, v)
        LR = HOOK + 4
        self.uc.mem_write(LR, bytes.fromhex("feffffea"))
        self.w("sp", self.SP0)
        self.w("lr", LR)
        self.uc.emu_start(MOD_ADDR, HPF, count=5_000_000)
        assert self.r("pc") == HPF, hex(self.r("pc"))
        assert self.r("sp") == self.SP0 and self.r("lr") == LR and self.r("r0") == self.WIDGET, "Huelle: sp/lr/r0"
        for n, v in saved.items():
            assert self.r(n) == v, f"{n} zerstoert"
        assert self.irq == 0 and not self.handles, "IRQ/Handle offen"
        return self.cstr(self.r("r1"))

    def blk(self):
        if self.rd32(ANCHOR) != ANCHOR_MAGIC:
            return None
        return self.rd32(ANCHOR + 4)

    def ents(self):
        b = self.blk()
        n = self.rd32(b + O["nent"])
        out = []
        for i in range(n):
            e = bytes(self.uc.mem_read(b + O["ent"] + i * ENT, ENT))
            k, v = e[:KEYLEN].split(b"\0")[0], e[KEYLEN:KEYLEN + VALLEN].split(b"\0")[0]
            iv, fl = struct.unpack_from("<iI", e, KEYLEN + VALLEN)
            out.append((k, v, iv if fl & 1 else None))
        return out


# ===========================================================================
# Tests
# ===========================================================================
def rnd_ini(rng):
    keys = ["LOG", "TEST", "AISO_MIN", "lens1", "Lens_Name", "X" * 19, "Y" * 20, "BAD KEY", "A-B", "", "K" + "Z" * 5]
    vals = ["1", "0", "-5", "2147483647", "-2147483648", "2147483648", "0x1F", "0XFFFFFFFF", "0x100000000", "an", "AUS",
            "Yes", "nein", "true", "Takumar 50/1.4", "  spaced  ", "", "=x", "v" * 31, "w" * 32, "\xe4\xf6", "12a", "0x", "-"]
    lines = []
    for _ in range(rng.randrange(0, 45)):
        t = rng.random()
        if t < 0.08:
            lines.append(rng.choice(["# Kommentar", "; x=1", "[Abschnitt]", "", "   ", "\t"]))
        elif t < 0.12:
            lines.append("ohne gleich")
        elif t < 0.15:
            lines.append("L" * rng.choice([126, 127, 128, 200]))
        else:
            k = rng.choice(keys) if rng.random() < 0.6 else f"K{rng.randrange(60)}"
            lines.append(rng.choice(["", " ", "\t"]) + k + rng.choice(["=", " = ", "\t=\t"]) + rng.choice(vals) +
                         rng.choice(["", " ", "\t"]))
    eol = rng.choice(["\n", "\r\n", "\r", "mix"])
    out = ""
    for L in lines:
        out += L + (rng.choice(["\n", "\r\n", "\r", "\n\r"]) if eol == "mix" else eol)
    if rng.random() < 0.3 and out:
        out = out[:-1]
    data = out.encode("latin-1")
    if rng.random() < 0.1:
        data = b"\xef\xbb\xbf" + data
    if rng.random() < 0.05:
        p = rng.randrange(len(data) + 1)
        data = data[:p] + b"\0" + data[p:]
    if rng.random() < 0.05:
        data = data + b"Q=1\n" * rng.randrange(400, 700)
    return data


def check_load(cam, data, txt, drv="C"):
    ref, err, eline, lines, full = ref_parse(data)
    got = cam.ents()
    assert got == ref, f"Eintraege\n{got}\n{ref}"
    b = cam.blk()
    st = cam.rd32(b + O["st"])
    code = "E" if err else "O"
    assert st == ord(drv) | ord(code) << 8 | min(err, 255) << 16 | min(eline, 255) << 24, (hex(st), err, eline)
    assert cam.rd32(b + O["lines"]) == lines and cam.rd32(b + O["nunk"]) == full, (cam.rd32(b + O["lines"]), lines)
    exp = b"Ver:1.96 " + status3(drv, code, len(ref), eline).encode()
    assert txt == exp, (txt, exp)


def selftest_parser(img, n=600, seed=196):
    rng = random.Random(seed)
    cam = Cam(img)
    cases = [b"", b"LOG=1", b"a=1\nb=2\n", b"\xef\xbb\xbfX=7\r\n", b"Q" * 2047 + b"\n", b"Q=" + b"1" * 2046,
             b"Z=1\n" * 600, b"".join(b"K%d=%d\n" % (i, i) for i in range(40)), b"K=1\nK=2\nk=3\n", b"=5\n", b" X =  y z  \n"]
    for i in range(n + len(cases)):
        data = cases[i] if i < len(cases) else rnd_ini(rng)
        cam.files = {"C:\\MODCFG.INI": bytearray(data)}
        cam.now += GAP_MS
        txt = cam.mline()
        check_load(cam, data, txt)
        assert [c for c in cam.calls if c[0] in ("open", "read", "close") and (c[0] == "read" or "MODCFG" in c[1])] == [
            ("open", "C:\\MODCFG.INI", 1), ("read", FILEMAX), ("close", "C:\\MODCFG.INI")], cam.calls
    return f"Parser: {n + len(cases)} INI-Dateien (Zufall + Grenzfaelle) == Python-Referenz (Eintraege, Status, Zeilen, Menuetext)"


def selftest_scenarios(img):
    out = []
    cam = Cam(img)
    # 1. erstes Oeffnen: Anker-Muell -> Block, keine Datei -> NOF, leere Tabelle; Block-Kopf
    t = cam.mline()
    b = cam.blk()
    assert t == b"Ver:1.96 NOF" and b == cam.blk_addr and cam.mallocs == 1, (t, b)
    assert [cam.rd32(b + o) for o in (0, 4, 8, 12)] == [BLK_MAGIC, b, BLK_SIZE, LAYOUT]
    assert cam.rd32(ANCHOR + 8) == b ^ PTR_XOR and cam.ents() == []
    # 2. Entprellung: innerhalb 2 s kein Datei-API, gleicher Text, kein zweites malloc
    cam.files["C:\\MODCFG.INI"] = bytearray(b"A=1\n")
    cam.now += GAP_MS - 1
    assert cam.mline() == b"Ver:1.96 NOF" and not cam.calls and cam.mallocs == 1
    cam.now += 1
    assert cam.mline() == b"Ver:1.96 C01" and cam.ents() == [(b"A", b"1", 1)]
    out.append("Entprellung")
    # 3. Lesefehler -> alte Tabelle bleibt, SDR
    cam.files["C:\\MODCFG.INI"] = bytearray(b"A=2\nB=3\n")
    cam.fail = {("read",)}
    cam.now += GAP_MS
    assert cam.mline() == b"Ver:1.96 SDR" and cam.ents() == [(b"A", b"1", 1)]
    cam.fail = set()
    # 4. Datei entfernt -> leer (Defaults); nur D: mit Datei; C: bereit ohne Datei + D: mit Datei
    del cam.files["C:\\MODCFG.INI"]
    cam.now += GAP_MS
    assert cam.mline() == b"Ver:1.96 NOF" and cam.ents() == []
    cam.ready = {"C": False, "D": True}
    cam.files = {"D:\\MODCFG.INI": bytearray(b"D=4\n")}
    cam.now += GAP_MS
    assert cam.mline() == b"Ver:1.96 D01" and cam.ents() == [(b"D", b"4", 4)]
    cam.ready = {"C": True, "D": True}
    cam.now += GAP_MS
    assert cam.mline() == b"Ver:1.96 D01"
    assert [c for c in cam.calls if c[0] == "open"] == [("open", "C:\\MODCFG.INI", 1), ("open", "D:\\MODCFG.INI", 1)]
    cam.files["C:\\MODCFG.INI"] = bytearray(b"C=5\n")
    cam.now += GAP_MS
    assert cam.mline() == b"Ver:1.96 C01" and cam.ents() == [(b"C", b"5", 5)]
    out.append("C/D-Wahl")
    # 5. keine Karte / LV laeuft / Dateisystem-Objekt kaputt: Tabelle bleibt
    cam.ready = {"C": False, "D": False}
    cam.now += GAP_MS
    assert cam.mline() == b"Ver:1.96 SDM" and cam.ents() == [(b"C", b"5", 5)]
    cam.ready = {"C": True, "D": False}
    cam.lv = True
    cam.now += GAP_MS
    assert cam.mline() == b"Ver:1.96 SDL" and not [c for c in cam.calls if c[0] != "dly"]
    cam.lv = False
    cam.uc.mem_write(cam.FSO, struct.pack("<I", 0))
    cam.now += GAP_MS
    assert cam.mline() == b"Ver:1.96 SDF" and not cam.calls
    cam.uc.mem_write(cam.FSO, struct.pack("<I", FS_VT))
    cam.uc.mem_write(APP_GRD, struct.pack("<I", 0))
    cam.now += GAP_MS
    assert cam.mline() == b"Ver:1.96 SDF"
    cam.uc.mem_write(APP_GRD, struct.pack("<I", 1))
    out.append("SDM/SDL/SDF")
    # 6. otm scheitert: kein Versuch; Text bleibt der letzte Status
    cam.fail = {"otm"}
    cam.now += GAP_MS
    assert cam.mline() == b"Ver:1.96 SDF" and not cam.calls
    cam.fail = set()
    # 7. Textlaenge: Firmware-Text wird auf 8 Zeichen gekuerzt, kuerzer bleibt
    cam.now += GAP_MS
    assert cam.mline(b"Ver:1.96XXXXXXXX") == b"Ver:1.96 C01" and cam.mline(b"V") == b"V C01"
    out.append("Text")
    # 8. malloc scheitert: Text unveraendert, genau TRIES Versuche, dann nie wieder; unbrauchbarer Zeiger: 1 Versuch
    c2 = Cam(img)
    c2.fail = {"malloc"}
    for _ in range(TRIES + 3):
        assert c2.mline() == b"Ver:1.96" and not c2.calls
    assert c2.mallocs == TRIES and c2.rd32(ANCHOR) == ANCHOR_TRY
    for bad in (0x40800002, 0x02000000, 0xC0000000, 0xBFFFF000):
        c3 = Cam(img)
        c3.malloc_ret = bad
        for _ in range(3):
            assert c3.mline() == b"Ver:1.96"
        assert c3.mallocs == 1, hex(bad)
    c4 = Cam(img, blk_addr=0xC0000000 - BLK_SIZE - (BLK_SIZE % 4), hi=True)          # Block genau bis zur Grenze
    assert c4.mline() == b"Ver:1.96 NOF" and c4.blk() == c4.blk_addr
    out.append("malloc")
    return "Szenarien: " + ", ".join(out)


def ring_bytes(cam):
    b = cam.blk()
    return bytes(cam.uc.mem_read(b + O["ring"], RING))


def ref_logload(cam, ver=b"1.96", fnum=None, logst=None):
    b = cam.blk()
    st = cam.rd32(b + O["st"])
    ents = cam.ents()
    t3 = status3(chr(st & 0xFF) if st & 0xFF else "", chr((st >> 8) & 0xFF), len(ents), st >> 24).encode()
    ls = cam.rd32(b + O["log_st"]) & 0xFF if logst is None else logst
    head = (b"MOD " + ver + b" INI " + t3 + b" Z %d N %d F %d ZF %d V %d LOG %d " %
            (cam.rd32(b + O["lines"]), len(ents), (st >> 16) & 0xFF, st >> 24, cam.rd32(b + O["nunk"]),
             cam.rd32(b + O["log_fnum"]) if fnum is None else fnum) + bytes([ls or 0x2D]) + b" WEG %d" % cam.rd32(b + O["log_lost"]))
    lines = [head]
    for k, v, iv in ents:
        lines.append(b"  " + k + b"=" + v + (b" (%d)" % iv if iv is not None else b""))
    return lines


def selftest_log(img):
    out = []
    cam = Cam(img)
    # LOG aus: keine Datei, kein Ringinhalt
    cam.files = {"C:\\MODCFG.INI": bytearray(b"TEST=42\n")}
    cam.mline()
    assert set(cam.files) == {"C:\\MODCFG.INI"} and cam.rd32(cam.blk() + O["log_head"]) == 0
    # LOG an: Datei 0001 = Kopf + Eintraege
    ini = b"LOG=1\nTEST=42\nNAME=Takumar 50/1.4\n"
    cam.files["C:\\MODCFG.INI"] = bytearray(ini)
    cam.now += GAP_MS
    exp_lines = ref_logload(cam, fnum=0, logst=0)              # vor dem Lauf unbekannt -> nach dem Lauf neu rechnen
    t = cam.mline()
    assert t == b"Ver:1.96 C03", t
    b = cam.blk()
    exp_lines = ref_logload(cam, fnum=0, logst=0)
    exp = b"".join(logline(cam.now, L) for L in exp_lines)
    assert bytes(cam.files["C:\\MODL0001.TXT"]) == exp, (bytes(cam.files["C:\\MODL0001.TXT"]), exp)
    assert cam.rd32(b + O["log_fnum"]) == 1 and cam.rd32(b + O["log_st"]) == ord("O")
    assert cam.rd32(b + O["log_done"]) == cam.rd32(b + O["log_head"]) == len(exp)
    out.append("Datei 0001 bytegenau")
    # vorhandene Dateien werden uebersprungen und nie geoeffnet zum Schreiben (Modell prueft Modus 0)
    for n in (2, 3, 5):
        cam.files[f"C:\\MODL{n:04d}.TXT"] = bytearray(b"alt")
    cam.now += GAP_MS
    cam.mline()
    assert bytes(cam.files["C:\\MODL0004.TXT"]).startswith(b"%08d MOD 1.96 INI C03" % cam.now)
    assert cam.files["C:\\MODL0002.TXT"] == b"alt" and cam.rd32(b + O["log_fnum"]) == 4
    cam.now += GAP_MS
    cam.mline()
    assert "C:\\MODL0006.TXT" in cam.files and cam.files["C:\\MODL0005.TXT"] == b"alt"
    out.append("Nummern/Luecken")
    # Ring-Umlauf: 50 Eintraege -> mehr als RING Bytes je Lauf? (ein Lauf ~ 1,5 KiB) -> drei Laeufe ohne Flush simulieren
    cam.files["C:\\MODCFG.INI"] = bytearray(b"LOG=1\n" + b"".join(b"K%02d=%s\n" % (i, b"v" * 30) for i in range(31)))
    cam.wrok = {"C": False, "D": False}
    for _ in range(3):
        cam.now += GAP_MS
        cam.mline()
    assert cam.rd32(b + O["log_st"]) & 0xFF == ord("P")
    cam.wrok = {"C": True, "D": True}
    head0, done0 = cam.rd32(b + O["log_head"]), cam.rd32(b + O["log_done"])
    cam.now += GAP_MS
    cam.mline()
    head = cam.rd32(b + O["log_head"])
    lost = cam.rd32(b + O["log_lost"])
    f = bytes(cam.files["C:\\MODL0007.TXT"])
    assert head - done0 > RING and lost == head - done0 - RING and len(f) == RING, (head - done0, lost, len(f))
    ring = ring_bytes(cam)
    exp = bytes(ring[(p & (RING - 1))] for p in range(head - len(f), head))
    assert f == exp
    out.append(f"Schreibschutz P, Ring {head - done0} B seit Flush -> Datei {len(f)} B, WEG {lost}")
    # Schreibfehler: B, Teil bleibt, log_done vorgerueckt (keine Endlosschleife); open-Fehler: A, nichts verbraucht
    cam.fail = {("write", "C:\\MODL0008.TXT")}
    cam.now += GAP_MS
    cam.mline()
    assert cam.rd32(b + O["log_st"]) & 0xFF == ord("B") and cam.rd32(b + O["log_done"]) == cam.rd32(b + O["log_head"])
    cam.fail = {("open", "C:\\MODL0009.TXT")}
    cam.now += GAP_MS
    cam.mline()
    assert cam.rd32(b + O["log_st"]) & 0xFF == ord("A") and cam.rd32(b + O["log_done"]) < cam.rd32(b + O["log_head"])
    cam.fail = {("close", "C:\\MODL0009.TXT")}
    cam.now += GAP_MS
    cam.mline()
    assert cam.rd32(b + O["log_st"]) & 0xFF == ord("C")
    cam.fail = set()
    out.append("A/B/C")
    # Suchgrenze und 9999
    for n in range(10, 10 + MAXSCAN):
        cam.files[f"C:\\MODL{n:04d}.TXT"] = bytearray(b"x")
    cam.now += GAP_MS
    cam.mline()
    assert cam.rd32(b + O["log_st"]) & 0xFF == ord("S") and cam.rd32(b + O["log_fnum"]) == 9 + MAXSCAN
    cam.now += GAP_MS
    cam.mline()
    assert cam.rd32(b + O["log_st"]) & 0xFF == ord("O") and f"C:\\MODL{10 + MAXSCAN:04d}.TXT" in cam.files
    cam.uc.mem_write(b + O["log_fnum"], struct.pack("<I", MAXNUM - 1))
    cam.now += GAP_MS
    cam.mline()
    assert cam.rd32(b + O["log_st"]) & 0xFF == ord("O") and "C:\\MODL9999.TXT" in cam.files
    cam.now += GAP_MS
    cam.mline()
    assert cam.rd32(b + O["log_st"]) & 0xFF == ord("V")
    out.append("Suchgrenze S / 9999 V")
    # nur D: schreibbar
    c2 = Cam(img)
    c2.ready = {"C": True, "D": True}
    c2.wrok = {"C": False, "D": True}
    c2.files = {"C:\\MODCFG.INI": bytearray(b"LOG=ja\n")}
    c2.mline()
    assert "D:\\MODL0001.TXT" in c2.files
    out.append("D: bei C: geschuetzt")
    return "Log: " + ", ".join(out)


def put_block(cam, ents, seq=0):
    b = cam.blk_addr
    cam.uc.mem_write(b, bytes(BLK_SIZE))
    cam.uc.mem_write(b, struct.pack("<4IIi", BLK_MAGIC, b, BLK_SIZE, LAYOUT, seq, len(ents)))
    for i, (k, v, iv, fl) in enumerate(ents):
        cam.uc.mem_write(b + O["ent"] + i * ENT, k.ljust(KEYLEN, b"\0") + v.ljust(VALLEN, b"\0") + struct.pack("<iI", iv, fl))
    cam.uc.mem_write(ANCHOR, struct.pack("<III", ANCHOR_MAGIC, b, b ^ PTR_XOR))


def selftest_getters(img):
    cam = Cam(img)
    S = 0x40F0A000
    RET = 0x02FFFFF0
    cam.uc.mem_write(RET, bytes.fromhex("feffffea"))

    def gi(key, dflt):
        cam.uc.mem_write(S, key + b"\0")
        v = cam.run(MOD_ADDR + 8, [S, dflt & 0xFFFFFFFF], RET)
        return v - (1 << 32) if v & 0x80000000 else v

    def gs(key, n):
        cam.uc.mem_write(S, key + b"\0")
        cam.uc.mem_write(S + 0x100, b"\x55" * 64)
        v = cam.run(MOD_ADDR + 12, [S, S + 0x100, n], RET)
        v = v - (1 << 32) if v & 0x80000000 else v
        return v, bytes(cam.uc.mem_read(S + 0x100, 64))

    assert gi(b"A", 7) == 7 and gs(b"A", 8)[0] == -1                   # kein Anker
    ents = [(b"AISO_MIN", b"125", 125, 1), (b"NAME", b"Takumar 50/1.4", 0, 0), (b"NEG", b"-3", -3, 1), (b"Z", b"", 0, 0)]
    put_block(cam, ents)
    n = 0
    for key, dflt, exp in ((b"AISO_MIN", 1, 125), (b"aiso_min", 1, 125), (b"Aiso_Min", 1, 125), (b"NAME", 9, 9),
                           (b"NEG", 0, -3), (b"Z", 4, 4), (b"AISO", 2, 2), (b"AISO_MIN_", 2, 2), (b"", 5, 5),
                           (b"X" * 30, 6, 6)):
        assert gi(key, dflt) == exp, (key, gi(key, dflt))
        n += 1
    for key, m, exp in ((b"NAME", 64, b"Takumar 50/1.4"), (b"NAME", 5, b"Taku"), (b"NAME", 1, b""), (b"z", 8, b""),
                        (b"AISO_MIN", 3, b"12")):
        ln, buf = gs(key, m)
        assert ln == len(exp) and buf[:len(exp) + 1] == exp + b"\0" and buf[len(exp) + 1:] == b"\x55" * (63 - len(exp)), \
            (key, m, ln, buf)
        n += 1
    ln, buf = gs(b"FEHLT", 8)
    assert ln == -1 and buf[0] == 0x55, (ln, buf[:4])                  # nicht gefunden: Puffer unberuehrt
    assert gs(b"NAME", 0)[0] == -1
    put_block(cam, ents, seq=3)                                          # Schreiber "mitten drin": Default
    assert gi(b"AISO_MIN", 11) == 11 and gs(b"NAME", 8)[0] == -1
    for off, val in ((0, 0), (4, 0x40800004), (8, 123), (12, 2)):        # Block kaputt
        put_block(cam, ents)
        cam.uc.mem_write(cam.blk_addr + off, struct.pack("<I", val))
        assert gi(b"AISO_MIN", 13) == 13, off
    put_block(cam, ents)
    cam.uc.mem_write(ANCHOR + 8, struct.pack("<I", 0))
    assert gi(b"AISO_MIN", 14) == 14
    put_block(cam, ents)
    cam.uc.mem_write(cam.blk_addr + O["nent"], struct.pack("<I", 0xFFFFFFFF))   # nent Muell -> auf NENT begrenzt
    assert gi(b"NOPE", 15) == 15
    return f"Getter mod_cfg_int/str: {n + 9} Faelle (gross/klein, Default, Kuerzen, seqlock ungerade, Block/Anker kaputt)"


def selftest_modlog(img):
    cam = Cam(img)
    S, RET = 0x40F0A000, 0x02FFFFF0
    cam.uc.mem_write(RET, bytes.fromhex("feffffea"))
    cam.uc.mem_write(S, b"x\0")
    cam.run(MOD_ADDR + 4, [S], RET)                                      # ohne Block: nichts
    cam.run(MOD_ADDR + 4, [0], RET)
    put_block(cam, [])
    b = cam.blk_addr
    exp = bytearray()
    rng = random.Random(7)
    for i in range(300):
        s = bytes(rng.randrange(0x20, 0x7F) for _ in range(rng.choice([0, 1, 5, 50, 108, 109, 110, 200])))
        cam.now = rng.randrange(0, 1 << 32)
        cam.uc.mem_write(S, s + b"\0")
        cam.run(MOD_ADDR + 4, [S], RET)
        exp += logline(cam.now, s)
    head = cam.rd32(b + O["log_head"])
    assert head == len(exp) and len(exp) > 3 * RING
    ring = ring_bytes(cam)
    assert all(ring[p & (RING - 1)] == exp[p] for p in range(head - RING, head))
    cam.run(MOD_ADDR + 4, [0], RET)
    assert cam.rd32(b + O["log_head"]) == head
    return f"mod_log: 300 Zeilen ({head} B, Ring {RING} B mehrfach umgelaufen) bytegenau, Kuerzung auf {LOGLINE} B, IRQ paarig"


def selftest_stack(img):
    cam = Cam(img)
    cam.files = {"C:\\MODCFG.INI": bytearray(b"LOG=1\nA=1\n")}
    for _ in range(3):
        cam.now += GAP_MS
        cam.mline()
    cam.ready = {"C": False, "D": True}
    cam.files["D:\\MODCFG.INI"] = bytearray(b"LOG=1\n")
    cam.now += GAP_MS
    cam.mline()
    d = cam.depth
    assert set(d) == set(FS_CALLS), d
    assert max(d.values()) <= FS_DEPTH_MAX, d
    return "Stack an Datei-API-Aufrufen unter dem Hook-sp: " + ", ".join(f"{k} {v}" for k, v in sorted(d.items())) + \
           f" (Grenze {FS_DEPTH_MAX} wie FD3SN3)"


def selftest_layout(e):
    from apply_patch import PATCHES
    from build_all import STAGES
    names = STAGES["94"][2].split(",")
    a, n = e["MODC"][0], len(e["MODC"][2])
    for k in names:
        pa, _, pn, _ = PATCHES[k]
        assert pa + len(pn) <= a or a + n <= pa or k == "HMENS", k
    return f"Layout: MODC 0x{a:08X}..0x{a + n - 1:08X} ueberlappt keinen der {len(names)} Patches von 1.94"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--entries", action="store_true")
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--quick", action="store_true")
    a = ap.parse_args()
    code, sym = build_c()
    res = entries(code)
    if a.entries:
        for k, (addr, orig, new, desc) in res.items():
            o = f'b"\\xff"*{len(orig)}' if orig == b"\xff" * len(orig) and len(orig) > 1 else \
                (f'bytes.fromhex("{orig.hex()}")' if len(orig) > 2 else repr(orig))
            nb = f'bytes.fromhex("{new.hex()}")' if len(new) > 2 else repr(new)
            print(f'    "{k}": (0x{addr:08X}, {o}, {nb},\n             "{desc}"),')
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
    img = image96(res)
    print(selftest_fw(res))
    print(selftest_layout(res))
    print(selftest_audit(code, sym))
    print(selftest_getters(img))
    print(selftest_modlog(img))
    print(selftest_scenarios(img))
    print(selftest_log(img))
    print(selftest_stack(img))
    print(selftest_parser(img, n=80 if a.quick else 1500))
    print(f"MODC: {len(code)} B @0x{MOD_ADDR:08X} (Slot {MOD_SLOT:#x}), Block {BLK_SIZE} B; Selbsttests 1.96 OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
