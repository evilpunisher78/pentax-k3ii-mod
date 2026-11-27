#!/usr/bin/env python3
"""
build_stage_lvdiag3.py — Stufe 2.32 "lvdiag3" (notes/stage_lvdiag3.md): Diagnose-Stufe fuer die Lichtermessung, Basis 2.30,
Rueckweg 2.33. Blob MLVO = tools/mod/mod_lvdiag3.c (-DMOD_SW) @0x02B36000 statt MLVN, Hooks HLVF8/HPER7/HETA7/HETB7/HFWI5 an
den 2.30-Stellen + HSTI 0x025A8C7C (StoreImage, RAW-Schleife, bl FUN_02784e38). Image 2.32 = s230 mit MLVO statt MLVN.

  DIAG = 1 (MODCFG.INI): Periodik A/C/I/L/F, je Aufnahme S/D + Rasterdump KY/KR/KG/KB, Standbild-Statistik T/U + JY/JR/JG/JB,
  Flush-Task haengt nach jeder Aufnahme an D:\\MODLOG\\DIAGnnnn.TXT an; [Firmware Info] schreibt den Rest. Leser tools/diag_dump.py.

  PYTHONPATH=build/pytools:build/pylib python3 tools/cave/build_stage_lvdiag3.py [--quick|--entries|--check]
"""
import argparse, random, re, struct, sys, tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT / "tools/cave"))
sys.path.insert(0, str(ROOT / "tools"))
import build_stage12 as s12                     # noqa: E402
import build_stage_eye2 as e2                   # noqa: E402
import build_stage_hpdiag as H                  # noqa: E402
import build_stage_lvsw as SW                   # noqa: E402
import diag_dump as DD                          # noqa: E402

L, G, D2 = SW.L, SW.G, SW.D2
ROM, M32 = 0x02000000, 0xFFFFFFFF
DEC = L.DEC
MOD_DIR = ROOT / "tools/mod"
S230_PATH = ROOT / "build/fwdc230b_dec_s230.bin"
LV_ADDR, LV_SLOT = 0x02B36000, 0xA000
MAGIC = 0x314F564C                               # "LVO1"
OLD_SIZE = 672                                   # Zustand lvd_st = MLVN 2.30; Neues in lvd_ext hinter dem Textpuffer
HSTI_AT, IQ_GET = 0x025A8C7C, 0x02784E38
HSTI_ORIG = bytes.fromhex("6d7007eb")            # bl 0x02784e38
BUF_SIZE, BUF_RESERVE, BUF_KEEP, BUF_AREA = 256 * 1024, 96 * 1024, 4 * 1024, D2.BUF_AREA
GR_MAX, GR_WMAX, GR_HMAX, SI_N, SG_N, SI_SCAN, SI_CLIP = 1024, 48, 64, 16, 4, 4096, 0xFF0
FL_QUIET, FL_TMO, FL_MAX = 2000, 10000, 16 * 1024 * 1024
SH_DEV, SH_IQ, SH_BLK, DEV_WHITE, SH_IQ_EMB, SH_DEV_EMB, SH_CFG_EMB = 0x151C, 0x1520, 0x1550, 0x7A68, 0xDD98, 0xE2FC, 0xDDB8
FW = dict(SW.FW, seek=0x026F01C0, dly=0x0270BF34, cre=0x0270C034, sta=0x0270C044, ref=0x024ACF90, ison=0x026FF660,
          stw=0x026EF63C, stw_get=0x026EF9D8, iq_get=IQ_GET)
LDNAME = dict(SW.LDNAME, seek="fw_fs_seek", dly="fw_dly", cre="fw_cre_tsk", sta="fw_sta_tsk", ref="fw_ref_tsk",
              ison="fw_ison", stw="fw_stw", stw_get="fw_stw_get", iq_get="fw_iq_get")
JUMPS = SW.JUMPS
OLD = ("MLVN", "HLVF7", "HPER6", "HETA6", "HETB6", "HFWI4")
NEW = ("MLVO", "HLVF8", "HPER7", "HETA7", "HETB7", "HFWI5", "HSTI")
VERSIONS = {232: "2.30 + Diagnose Lichtermessung (DIAG=1: Rasterdump je Aufnahme, LV-Gains, Standbild-IQ-Statistik ueber "
                 "StoreImage-Hook HSTI, Flush-Task nach jeder Aufnahme; MLVO statt MLVN)",
            233: "Rollback 13r nach Stufe 2.32"}
DESC_MLVO = ("C-Blob 2.32 (zig, tools/mod/mod_lvdiag3.c -DMOD_SW): wie MLVN 2.30 (LV-Zeilen, Lichtermessung, Schalter 0x2AD), "
             "dazu nur mit DIAG = 1: Zeile C (g_R/g_B [AE+0x10]+0x5c/+0x62, hellster Block R/Gr/Gb/B/Y aus [AE+4]), je Aufnahme "
             "D-Zeile + Rasterdump KY/KR/KG/KB (AE+0x50 und Blockquelle im Stand vor der Aufnahme), Standbild-Statistik T/U + "
             "JY/JR/JG/JB aus dem StoreImage-Hook (liest nur RAM), eigene Flush-Task (lazy, Prio 0x14) haengt nach jeder "
             "Aufnahme an D:\\MODLOG\\DIAGnnnn.TXT an (Gates wie 2.22 + review_lvlog), [Firmware Info] schreibt den Rest; "
             "ersetzt MLVN")
DESC = {"HLVF8": SW.DESC["HLVF7"].replace("MLVN", "MLVO").replace("ersetzt HLVF2/HLVF5", "ersetzt HLVF7"),
        "HPER7": SW.DESC["HPER6"].replace("MLVN", "MLVO").replace("ersetzt HPER/HPER3", "ersetzt HPER6"),
        "HETA7": SW.DESC["HETA6"].replace("MLVN", "MLVO") + "/HETA6; 2.32: + Rasterschnappschuss bei DIAG",
        "HETB7": SW.DESC["HETB6"].replace("MLVN", "MLVO") + "/HETB6",
        "HFWI5": ("FUN_0245f62c ([Firmware Info]): bl 0x025d671c (FWLS-Suche) -> bl MLVO+0x10 (hfwi_stub: Original mit "
                  "unveraenderten Argumenten, dann bei DIAG den Rest des Diagnosepuffers an D:\\MODLOG\\DIAGnnnn.TXT; r0 = "
                  "Originalrueckgabe, r1-r3/ip/Flags wie nach dem Original); ersetzt HFWI4"),
        "HSTI": ("StoreImage FUN_025a8790 (RAW-Schleife, Zustandswort 0x12 = 2): 'bl 0x02784e38' (IQ-Statistik-Getter, r0 = "
                 "shot) -> 'bl MLVO+0x14' (hsti_stub: r0-r3/ip/lr/APSR sichern, lvd_sti liest bei DIAG nur RAM in den eigenen "
                 "Zustand, alles zurueck, dann b 0x02784e38 = Original; Register/Flags exakt wie nach dem Original)")}
SITES = {"HLVF8": (L.HLVF_AT, L.HLVF_ORIG, 0, 0x0, False), "HPER7": (L.HPER_AT, L.HPER_ORIG, 4, 0xE, True),
         "HETA7": (L.HETA_AT, L.HETA_ORIG, 8, 0xE, True), "HETB7": (L.HETB_AT, L.HETB_ORIG, 12, 0xE, True),
         "HFWI5": (D2.HFWI_AT, D2.HFWI_ORIG, 16, 0xE, True), "HSTI": (HSTI_AT, HSTI_ORIG, 20, 0xE, True)}
_V = SW.LVL_VENEER
assert _V.count("    b     hfwi_stub\n") == 1
LVO_VENEER = _V.replace("    b     hfwi_stub\n", "    b     hfwi_stub\n    b     hsti_stub\n") + """hsti_stub:
    push  {{r0, r1, r2, r3, ip, lr}}
    mrs   r1, apsr
    push  {{r1, r2}}
    bl    {lvd_sti}
    pop   {{r1, r2}}
    msr   apsr_nzcvq, r1
    pop   {{r0, r1, r2, r3, ip, lr}}
    b     {iq_get}
lvo_nop:
    bx    lr
"""
OFFT_C = r"""
#include <stddef.h>
#include "mod_lvdiag3_st.h"
#define O(f) (uint32_t)offsetof(lvd_st, f)
#define X(f) (uint32_t)offsetof(lvd_ext, f)
__attribute__((section(".text.offt"))) const uint32_t offt[] = { %s, (uint32_t)sizeof(lvd_st), (uint32_t)sizeof(lv_snap),
    (uint32_t)sizeof(sti_rec), (uint32_t)sizeof(sti_grid), (uint32_t)sizeof(lvd_ext) };
"""
NEWF = ["bdone", "bgen", "drop_d", "lv_tick", "last_f0", "sh_ptr", "sh_tot", "sh_ms", "pr_lc", "pr_lcp", "pr_lcact",
        "pr_mode", "pr_face", "tk_obj", "tk_st", "tk_free", "lk_t", "lk_g", "fl_st", "fl_file", "fl_size", "fl_bytes", "fl_n",
        "fl_err", "fl_bad", "fl_prev12", "fl_ptick", "fl_shot", "fl_si", "fl_req", "fl_loops", "fl_def", "si_n", "si_fmt",
        "si_drop", "si_ms", "sg_n", "sg_fmt", "si", "sa", "sp", "sg"]
OLDF = ["tick", "buf", "blen", "drop_p", "drop_s", "lines", "wr_n", "wr_st", "wr_num", "fnext", "wr_bytes", "wr_try", "lc",
        "lc_p", "lc_act", "lc_on", "ae_mode", "hist", "path", "l1", "l2", "sh_cnt", "sh_ok", "sh_n", "kok", "pr_ok", "diag"]
SNAP = dict(seq=0, w=4, h=8, n=12, fl=16, gr=20, gb=24, jx=28, jv=32, y=52, r=52 + 2048, g=52 + 4096, b=52 + 6144)
REC = dict(seq=0, fl=4, n=8, white=12, cbc=16, cfl=20, cnt=24, gslot=28, x1c=32, sum=36, w=56, h=58, mx=60, ct=70, blk=80)


# ===========================================================================
# Bau
# ===========================================================================
def build():
    v = e2.zig("version", capture=True).stdout.strip()
    assert v == e2.ZIG_VERSION, f"zig {v} != {e2.ZIG_VERSION}"
    elf = Path(tempfile.mkdtemp()) / "mlvo.elf"
    e2.zig("cc", *e2.CFLAGS, "-Os", "-g", "-DMOD_SW=1", "-I", str(MOD_DIR), str(MOD_DIR / "mod_lvdiag3.c"), "-o", str(elf),
           "-T", str(MOD_DIR / "mod_lvdiag3.ld"), "-Wl,--gc-sections", "-Wl,--entry=lvd_entry", capture=True)
    code, sym = H._text(elf.read_bytes(), LV_ADDR)
    code += b"\xff" * (-len(code) % 4)
    assert sym["lvd_entry"] == LV_ADDR and len(code) <= LV_SLOT, (hex(sym["lvd_entry"]), len(code))
    return code, sym


def struct_offsets():
    """Offsets des Zustands aus einem ARM-Objekt mit derselben Toolchain (Tabelle offsetof(...))"""
    tmp = Path(tempfile.mkdtemp())
    names = OLDF + NEWF
    (tmp / "offt.c").write_text(OFFT_C % ", ".join([f"O({n})" for n in OLDF] + [f"X({n})" for n in NEWF]))
    (tmp / "offt.ld").write_text("ENTRY(offt)\nSECTIONS { .text 0x1000 : { KEEP(*(.text.offt)) }\n"
                                 "/DISCARD/ : { *(.ARM.exidx*) *(.ARM.extab*) *(.ARM.attributes) *(.comment) } }\n")
    elf = tmp / "offt.elf"
    e2.zig("cc", *e2.CFLAGS, "-Os", "-g", "-I", str(MOD_DIR), str(tmp / "offt.c"), "-o", str(elf), "-T", str(tmp / "offt.ld"),
           "-Wl,--entry=offt", capture=True)
    raw, sym = H._text(elf.read_bytes(), 0x1000)
    vals = struct.unpack_from(f"<{len(names) + 5}I", raw, sym["offt"] - 0x1000)
    out = dict(zip(names, vals))
    out["size"], out["snap_size"], out["rec_size"], out["grid_size"], out["xsize"] = vals[len(names):]
    return out


def entries(code):
    e = {"MLVO": (LV_ADDR, b"\xff" * len(code), code, DESC_MLVO)}
    for k, (at, orig, off, cond, link) in SITES.items():
        e[k] = (at, orig, L.b_insn(at, LV_ADDR + off, cond=cond, link=link), DESC[k])
    D2.VERSIONS = VERSIONS
    e.update(D2._versions())
    return e


def image232(e):
    """s230 mit MLVO/HLVF8/HPER7/HETA7/HETB7/HFWI5 statt MLVN/..., + HSTI, Version 2.32"""
    from apply_patch import PATCHES
    assert S230_PATH.exists(), "build/fwdc230b_dec_s230.bin fehlt: python3 tools/build_all.py --only 230"
    d = bytearray(S230_PATH.read_bytes())
    for k in OLD:
        a, o, n, _ = PATCHES[k]
        assert bytes(d[a - ROM:a - ROM + len(n)]) == n, f"s230: {k} fehlt"
        d[a - ROM:a - ROM + len(n)] = o
    for k in NEW:
        a, o, n, _ = e[k]
        assert bytes(d[a - ROM:a - ROM + len(o)]) == o, f"s230: {k} belegt"
        d[a - ROM:a - ROM + len(n)] = n
    for k in ("VN232A", "VN232B", "V232A", "V232B"):
        a, o, n, _ = e[k]
        assert bytes(d[a - ROM:a - ROM + len(n)]) in (bytes([30, 2]), b"2.30"), f"s230: {k}"
        d[a - ROM:a - ROM + len(n)] = n
    return bytes(d)


# ===========================================================================
# Firmware-Fakten
# ===========================================================================
dis, u32 = L.dis, L.u32


def callers(t, lo=0x2E0000, hi=0xA80000):
    out = []
    for off in range(lo, hi, 4):
        w = struct.unpack_from("<I", DEC, off)[0]
        if (w >> 24) & 0xF in (0xA, 0xB) and (w >> 28) != 0xF and \
                ROM + off + 8 + ((((w & 0xFFFFFF) ^ 0x800000) - 0x800000) << 2) == t:
            out.append(ROM + off)
    return out


def selftest_fw(e, img):
    from apply_patch import PATCHES, EXCLUSIVE
    # --- alle 2.20..2.30-Fakten ueber die Kette SW -> D2 -> L mit dem neuen Blob/Slot ---
    SW.LV_ADDR, SW.LV_SLOT, SW.NEW = LV_ADDR, LV_SLOT, NEW
    alias = dict(e)
    for o, n in zip(OLD, NEW):
        alias[o] = e[n]
        assert any({o, n} <= g for g in EXCLUSIVE), f"EXCLUSIVE {o}/{n} fehlt"
    base = SW.selftest_fw(alias, img)
    s230 = S230_PATH.read_bytes()
    # --- HSTI: Stelle, Kontext, Original ---
    assert DEC[HSTI_AT - ROM:HSTI_AT - ROM + 4] == HSTI_ORIG and s12.branch_target(HSTI_ORIG, HSTI_AT)[0] == IQ_GET
    assert dis(0x025A8C74, 0x1C) == ["ldr r0, [sp]", "bl #0x273dd4c", "bl #0x2784e38", "ldr r1, [sb]", "mov r2, r0",
                                     "add r0, sp, #4", "bl #0x27d0e24"], "HSTI-Kontext (r0 = shot = [rec+0x134])"
    assert dis(0x0273DD4C, 8) == ["ldr r0, [r0, #0x134]", "bx lr"]
    assert dis(IQ_GET, 12) == ["movw r1, #0x1520", "ldr r0, [r0, r1]", "bx lr"], "Original FUN_02784e38 (zerstoert r1)"
    assert dis(0x02784E20, 12) == ["movw r1, #0x151c", "ldr r0, [r0, r1]", "bx lr"], "dev = [shot+0x151c]"
    assert dis(0x0273E110, 12) == ["movw r1, #0x7a68", "ldr r0, [r0, r1]", "bx lr"], "White = [dev+0x7a68]"
    assert dis(0x02719614, 12) == ["movw r2, #0x7a68", "str r1, [r0, r2]", "bx lr"]
    assert dis(0x024DF868, 0x14) == ["bl #0x24fa918", "sub r0, r4, r0", "lsr r1, r0, #2", "mov r0, sb", "bl #0x2719614"], \
        "White = (0xFFFB|0xFFBF - cfg+0xbc) >> 2"
    assert dis(0x024FA918, 8) == ["ldr r0, [r0, #0xbc]", "bx lr"]
    for a, off in ((0x027B2EFC, 0x50), (0x027B2F1C, 0x58), (0x027B2F0C, 0x60), (0x027B2EEC, 0x68)):
        assert dis(a, 12) == ["add r0, r0, r1, lsl #1", "add r0, r0, #0x1500", f"ldrh r0, [r0, #{off:#x}]"], hex(a)
    # DNG-Schreiber: +0x74 = shot (Black), +0x78 = FUN_02784e20(shot) (White)
    assert "bl #0x2784e20" in dis(0x027EE5D8, 0x60) and "str r0, [r4, #0x78]" in dis(0x027EE5D8, 0x60)
    # vier Aufrufstellen in FUN_025a8790 (+ Kamera-RAW-Entwicklung); gehakt wird nur die RAW-Schleife
    assert callers(IQ_GET) == [0x02529FE4, 0x025A8914, 0x025A8C7C, 0x025A8EBC, 0x025A9244], [hex(x) for x in callers(IQ_GET)]
    assert callers(0x025A8790) == [0x025A97E8], "FUN_025a8790 nur aus dem StoreImage-Handler FUN_025a9704"
    assert dis(0x025A8BD0, 0x20) == ["bl #0x26ef63c", "mov r3, #0", "mov r2, #2", "mov r1, #0x12", "bl #0x26ef6e8",
                                     "ldr r0, [sp, #0x30]", "mov r1, fp", "bl #0x272d7f4"], "RAW-Schleife: Zustand 0x12 = 2"
    # nur diese Schleife kennt Mehrbild-Dateien (HDR/Pixel Shift = mehrere RAW-Teilbilder) -> RAW [vermutet stark]
    assert DEC[0x025A91C0 - ROM:0x025A91C0 - ROM + 12] == b"HDR STORE NG" and DEC[0x025A96F4 - ROM:0x025A96F4 - ROM + 12] == b"RRS STORE NG"
    # IQ-Objekt: +0 W, +2 H, +4 Y, +8 R, +0xC Gr, +0x10 Gb, +0x14 B (u16-Felder), +0x18 u32-Feld
    assert dis(0x02538174, 16) == ["ldrh r0, [r0]", "bx lr", "ldrh r0, [r0, #2]", "bx lr"]
    for a, off in ((0x02538118, 4), (0x02544E2C, 8), (0x02544E3C, 0xC), (0x02544E34, 0x10), (0x02544E24, 0x14)):
        assert dis(a, 8) == [f"ldr r0, [r0, #{off:#x}]" if off >= 10 else f"ldr r0, [r0, #{off}]", "bx lr"], hex(a)
    for s_, a in ((b"[IQ Y Data]", 0x025779B8), (b"[IQ R Data]", 0x025779D0), (b"[IQ Gr Data]", 0x025779E0),
                  (b"[IQ Gb Data]", 0x025779F0), (b"[IQ B Data]", 0x02577A00)):
        assert DEC[a - ROM:a - ROM + len(s_)] == s_
    # ctx-Layout (FUN_02653444): shot = ctx+0x30C, IQ = ctx+0xE0A4, dev = ctx+0xE608
    assert dis(0x02653F74, 0x18) == ["mov r1, r7", "add r0, r4, #0x30c", "bl #0x27199e0", "mov r1, r6", "add r0, r4, #0x30c",
                                     "bl #0x287baac"]
    assert dis(0x02653BF8, 4) == ["movw sb, #0xe0a4"] and dis(0x02653C28, 4) == ["movw sl, #0xe608"]
    assert dis(0x02653E94, 4) == ["add r6, r4, sl"]
    assert (0xE0A4 - 0x30C, 0xE608 - 0x30C, 0xE0C4 - 0x30C) == (SH_IQ_EMB, SH_DEV_EMB, SH_CFG_EMB)
    assert dis(0x027199E0, 12) == ["movw r2, #0x1520", "str r1, [r0, r2]", "bx lr"]
    assert dis(0x0287BAAC, 12) == ["movw r2, #0x151c", "str r1, [r0, r2]", "bx lr"]
    # --- AE: Gains, Blockquelle, voller Lauf setzt this+4/+8/+0xc/+0x10 und rechnet das Raster vor HETA ---
    assert dis(0x0254CA00, 16) == ["ldrh r0, [r0, #0x62]", "bx lr", "ldrh r0, [r0, #0x5c]", "bx lr"], "g_B +0x62, g_R +0x5c"
    f = dis(0x024BF134, 0x2C8)
    assert f[5:13] == ["mov r0, r2", "ldr r6, [sp, #0x130]", "bl #0x24e1780", "add r1, r4, #4", "stm r1, {r0, r5}",
                       "add r1, r4, #0xc", "ldr r0, [sp, #0x108]", "stm r1, {r0, r6}"], f[5:13]
    assert f.index("bl #0x24be91c") < f.index("bl #0x24d760c") == (L.HETA_AT - 4 - 0x024BF134) // 4
    assert "bl #0x24be91c" not in dis(0x024BF90C, L.HETB_AT - 0x024BF90C), "Nachfuehrung rechnet das Raster nicht neu"
    be = dis(0x024BEDD0, 0xA0)
    for a_, b_ in (("ldr r0, [r4, #0x10]", "bl #0x254ca08"), ("ldr r0, [r4, #0x10]", "bl #0x254ca00"),
                   ("ldr r0, [r4, #4]", "bl #0x2544e2c"), ("ldr r0, [r4, #4]", "bl #0x2544e3c"),
                   ("ldr r0, [r4, #4]", "bl #0x2544e34"), ("ldr r0, [r4, #4]", "bl #0x2544e24")):
        assert be[be.index(b_) - 1] == a_, (a_, b_, be)      # FUN_024be91c: Gains aus [this+0x10], Kanaele aus [this+4]
    # --- Task-/Datei-API wie MLVJ 2.22 (review_lvlog): seek-Kette, Modus 2, isOn, Zustandswort ---
    ldb = (MOD_DIR / "mod_boot2.ld").read_text() + (MOD_DIR / "mod_cfgd.ld").read_text() + (MOD_DIR / "mod_lvlog.ld").read_text()
    for k_ in ("dly", "cre", "sta", "ref", "seek", "ison", "stw", "stw_get"):
        assert int(re.search(rf"\b{LDNAME[k_]}\s*=\s*(0x[0-9A-Fa-f]+)", ldb).group(1), 16) == FW[k_], k_
    for off, k_ in ((0x14, "open"), (0x18, "close"), (0x20, "write"), (0x24, "seek")):
        assert u32(G.FS_VT + off) == FW[k_], k_
    ds = dis(0x0257304C, 0x7C)
    assert ds[-3:] == ["asr r0, r5, #0x1f", "add r0, r0, #1", "pop {r3, r4, r5, r6, r7, pc}"], "seek auf FAT immer 1"
    assert not [x for x in ds[1:12] if x.split(" ")[1].rstrip(",") == "r3"], "whence bis zum FAT-seek unveraendert"
    assert dis(0x02572DC8, 0x30) == ["cmp r1, #0", "mov r0, #0", "movweq r0, #0x102", "cmpne r1, #1", "bxeq lr",
                                     "cmp r1, #2", "moveq r0, #2", "bxeq lr", "cmp r1, #3", "movwne r0, #0xffff",
                                     "moveq r0, #0xa", "bx lr"], "Modus 0 = O_CREAT|O_RDWR, 1 = lesen, 2 = O_RDWR"
    assert dis(FW["stw_get"], 0x18) == ["cmp r1, #0x2b", "mov r2, r0", "mov r0, #0", "addlo r0, r2, r1, lsl #2",
                                        "ldrlo r0, [r0, #4]", "bx lr"]
    c = (MOD_DIR / "mod_lvdiag3.c").read_text()
    for pat in ("#define TK_PRIO      0x14", "#define TK_STACK     0x1000", "#define TK_RESERVE   16u",
                "#define LVS_FACE     0x8350u"):
        assert pat in c, pat
    assert "RD8(lvs + 0x8350u) != 1" in (ROOT / "tools/fd3/fd3_glue.c").read_text(), "Gesichtsliste lvs+0x8350 (fd3)"
    # --- Cave/Slot, Hookstelle frei, .ld == FW ---
    assert L.CAVE_MINE[0] <= LV_ADDR and LV_ADDR + LV_SLOT <= L.CAVE_MINE[1]
    assert s230[LV_ADDR - ROM:LV_ADDR + LV_SLOT - ROM] == b"\xff" * LV_SLOT, "Slot in s230 belegt"
    mlvn = PATCHES["MLVN"]
    assert mlvn[0] + len(mlvn[2]) <= LV_ADDR
    for k_, (a, _, n, _) in PATCHES.items():
        if k_ in e:
            continue
        assert a + len(n) <= HSTI_AT or HSTI_AT + 4 <= a, f"HSTI-Stelle von {k_} belegt"
        assert a + len(n) <= LV_ADDR or LV_ADDR + LV_SLOT <= a, f"{k_} im Slot MLVO"
    ld = (MOD_DIR / "mod_lvdiag3.ld").read_text()
    for k_, nm in LDNAME.items():
        assert int(re.search(rf"\b{nm}\s*=\s*(0x[0-9A-Fa-f]+)", ld).group(1), 16) == FW[k_], k_
    for k_, a in JUMPS.items():
        assert int(re.search(rf"\bfw_{k_}\s*=\s*(0x[0-9A-Fa-f]+)", ld).group(1), 16) == a, k_
    assert f"ORIGIN = {LV_ADDR:#010X}".replace("0X", "0x") in ld and f"LENGTH = {LV_SLOT:#x}".replace("0xa", "0xA") in ld, "ld-Slot"
    # Image: Diff s230 -> 2.32 nur an den erwarteten Stellen
    diff = [ROM + i for i in range(0, 0x01000000, 4) if img[i:i + 4] != s230[i:i + 4]]
    exp = {0x0200011C, 0x02000164, 0x0202001C, 0x02020064, HSTI_AT} | {SITES[k_][0] for k_ in SITES}
    rest = [a for a in diff if a not in exp and not (mlvn[0] <= a < mlvn[0] + len(mlvn[2])) and
            not (LV_ADDR <= a < LV_ADDR + len(e["MLVO"][2]))]
    assert not rest and exp <= set(diff), [hex(a) for a in rest[:8]]
    assert img[mlvn[0] - ROM:mlvn[0] - ROM + len(mlvn[2])] == b"\xff" * len(mlvn[2]), "MLVN-Bereich wieder 0xFF"
    return base + "\n  2.32: HSTI 0x025A8C7C (RAW-Schleife von FUN_025a8790, r0 = shot, Original movw/ldr/bx zerstoert r1), IQ " \
                  "+0/+2/+4..+0x14, dev = [shot+0x151c], White dev+0x7a68, Black shot+0x1550/58/60/68, ctx-Abstaende, Gains " \
                  "+0x5c/+0x62, voller AE-Lauf setzt this+4/+0x10 und rechnet das Raster vor HETA, seek/Modus/Task-API == " \
                  f"2.22, Slot {LV_ADDR:#x}+{LV_SLOT:#x} frei in s230, Diff s230 -> 2.32 nur Version/Hooks/HSTI/MLVN weg/MLVO"


def _funcs(code, sym):
    """Funktionsgrenzen im Code (Symbole) -> [(start, ende, name)]"""
    cend = sym["__lvd_code_end"]
    st = sorted({v: k for k, v in sym.items() if LV_ADDR <= v < cend and not k.startswith("$")}.items())
    return [(a, (st[i + 1][0] if i + 1 < len(st) else cend), n) for i, (a, n) in enumerate(st)]


def selftest_audit(code, sym):
    from capstone import Cs, CS_ARCH_ARM, CS_MODE_ARM
    md = Cs(CS_ARCH_ARM, CS_MODE_ARM)
    cend = sym["__lvd_code_end"]
    src = LVO_VENEER.format(lvi_on=f"{sym['lvi_on']:#x}", lvi_text=f"{sym['lvi_text']:#x}",
                            lvf_stub=f"{JUMPS['lvf_stub']:#x}", lv_ret=f"{JUMPS['lv_ret']:#x}",
                            lvd_per=f"{sym['lvd_per']:#x}", lvd_ae=f"{sym['lvd_ae']:#x}", lvk_fwi=f"{sym['lvk_fwi']:#x}",
                            fwls=f"{D2.FWLS:#x}", lvd_sti=f"{sym['lvd_sti']:#x}", iq_get=f"{IQ_GET:#x}")
    exp = s12.asm(src, LV_ADDR)
    ven_end = LV_ADDR + len(exp)
    assert code[:len(exp)] == exp, "Huellen != LVO_VENEER"
    assert sym["lvo_nop"] == ven_end - 4
    n, ext, a, blx, edges = 0, set(), LV_ADDR, [], {}
    for i in md.disasm(code[:cend - LV_ADDR], LV_ADDR):
        a = i.address + i.size
        n += 1
        m, op = i.mnemonic, i.op_str
        bad = ("udiv", "sdiv", "svc", "mrc", "mcr", "ldrex", "strex", "cps", "tbb", "tbh", "bkpt", "smc", "wfi")
        assert not (m in bad or m.startswith("v")), f"verboten {i.address:#x} {m}"
        if m in ("mrs", "msr"):
            assert i.address < ven_end and "apsr" in op, f"{m} {i.address:#x}"
        if m.startswith("blx"):
            blx.append(i.address)
            continue
        assert not (m.startswith("bx") and op != "lr"), f"indirekt {i.address:#x} {m} {op}"
        assert not (m.startswith(("ldr", "mov", "add", "sub", "ldm", "and", "orr", "eor", "rsb")) and op.startswith("pc")), \
            f"pc-Ziel {i.address:#x} {m} {op}"
        if m.startswith("pop") or m.startswith("ldm"):
            assert "pc" not in op or m.startswith("pop"), f"{i.address:#x} {m} {op}"
        if m in ("b", "bl") or (m.startswith("b") and len(m) <= 4 and op.startswith("#")):
            tgt = int(op[1:], 16)
            edges.setdefault(i.address, tgt)
            if not LV_ADDR <= tgt < cend:
                ext.add(tgt)
    assert a == cend, f"Disassembly bricht ab bei {a:#x}"
    assert len(blx) == 1 and sym["txt_set"] <= blx[0] < sym["txt_set"] + 0x100, [hex(x) for x in blx]
    want = set(FW.values()) | set(JUMPS.values())
    assert ext == want, ([hex(x) for x in sorted(ext - want)], [hex(x) for x in sorted(want - ext)])
    for k, nm in enumerate(("lvi_stub", "hper_stub", "heta_stub", "hetb_stub", "hfwi_stub", "hsti_stub")):
        assert s12.branch_target(code[4 * k:4 * k + 4], LV_ADDR + 4 * k)[0] == sym[nm]
    vv = struct.unpack_from("<3I", code, sym["lvo_vtab"] - LV_ADDR)
    assert vv == (sym["lvo_nop"], sym["lvo_nop"], sym["lvo_task"]), vv
    # Aufrufgraph: von lvd_sti (StoreImage-Task) und lvd_ae (AE-Task) aus ist kein externes Ziel und kein blx erreichbar
    fn = _funcs(code, sym)

    def reach(root):
        seen, todo = set(), [root]
        while todo:
            f0 = todo.pop()
            if f0 in seen:
                continue
            seen.add(f0)
            lo, hi, _ = next(x for x in fn if x[0] == f0)
            assert not [b for b in blx if lo <= b < hi], f"blx in {f0:#x}"
            for at, tgt in edges.items():
                if lo <= at < hi and not lo <= tgt < hi:
                    assert LV_ADDR <= tgt < cend, f"{root:#x}: externes Ziel {tgt:#x} @ {at:#x}"
                    todo.append(next(x[0] for x in fn if x[0] <= tgt < x[1]))
        return seen
    rs, ra = reach(sym["lvd_sti"]), reach(sym["lvd_ae"])
    nm = {a_: n_ for a_, _, n_ in fn}
    return f"Audit: {n} Befehle bis {cend:#x}, ein blx (Font-Getter in txt_set), externe Ziele genau {len(want)} " \
           f"({len(FW)} Aufrufe + lvf_stub/0x0230cee4), Huellen == LVO_VENEER ({len(exp)} B), Task-vtable {sym['lvo_vtab']:#x}; " \
           f"Aufrufgraph ohne externes Ziel: lvd_sti -> {sorted(nm[x] for x in rs)}, lvd_ae -> {sorted(nm[x] for x in ra)}"


# ===========================================================================
# Emulator
# ===========================================================================
Base230 = SW.Emu                                 # Emulator-Klasse der Stufe 2.30 (fuer das Referenz-Image s230)
OFF, XOFF = {}, {}                               # Offsets in lvd_st (wie MLVN) / in lvd_ext (buf + BUF_SIZE)


class Emu(Base230):
    SHOT_AREA = 0x40D00000                       # StoreImage-Welt
    ext_quiet = False                            # uebernommene Tests: Schreibzugriffe auf lvd_ext nicht melden

    def __init__(self, img, blk_bytes=None):
        from unicorn import UC_HOOK_CODE
        self._ready = False
        super().__init__(img, blk_bytes)
        self.uc.mem_map(self.SHOT_AREA, 0x40000)
        self.uc.hook_add(UC_HOOK_CODE, self._sp, begin=LV_ADDR, end=LV_ADDR + LV_SLOT)
        self._ready = True
        self.reset()

    def reset(self, cfg=None, blk=True, scfg=None):
        super().reset(cfg, blk, scfg)
        self.dfiles, self.created, self.fslog, self.handles, self.hn = {}, [], [], {}, 0x700
        self.preexist = {}
        self.on_write = None
        if self._ready:
            self.uc.mem_write(self.SHOT_AREA, bytes(0x40000))
            self.uc.mem_write(BUF_AREA + BUF_SIZE, b"\xEE" * XOFF.get("size", 0))     # Malloc liefert keinen genullten Block

    def _wr(self, uc, access, a, size, value, _):
        if self.ext_quiet and BUF_AREA + BUF_SIZE <= a < BUF_AREA + BUF_SIZE + XOFF["size"]:
            return
        return super()._wr(uc, access, a, size, value, _)

    def run(self, start, stop, regs, count=60_000_000):
        return super().run(start, stop, regs, count)

    def _stub(self, uc, a, size, _):
        k = self.stubs[a]
        r0, r1, r2, r3 = (self.r(f"r{i}") for i in range(4))
        if k == "malloc" and self.malloc_ret is None and r1 == BUF_SIZE + XOFF["size"]:
            assert r0 == 0 and r2 == 0
            self.calls.append(("malloc", BUF_SIZE))           # Protokoll wie 2.24 (Textpuffer); dahinter liegt lvd_ext
            self.w("r0", 0 if "bufmalloc" in self.fail else BUF_AREA)
            self.w("pc", self.r("lr"))
            return
        if k == "cre":
            self.depth[k] = max(self.depth.get(k, 0), self.SP0 - self.r("sp"))
            self.tasks.append(("cre", r0, r1, r2))
            assert self.rd32(r0) == self.sym["lvo_vtab"], "Task-Objekt: vt"
            if self.cre_ret > 0:
                self.wr32(r0 + 4, self.cre_tid)
                self.wr32(r0 + 8, r1)
                self.wr32(r0 + 12, r2)
            self.calls.append((k,))
            self.w("r0", self.cre_ret & M32)
            self.w("pc", self.r("lr"))
            return
        if k in ("open", "seek", "write", "close", "mkdir"):
            self.depth[k] = max(self.depth.get(k, 0), self.SP0 - self.r("sp"))
            ret = 0
            if k == "mkdir":
                assert r0 == self.FSO and self._cstr(r1, 16) == "D:\\MODLOG"
                self.fslog.append(("mkdir",))
                ret = 1
            elif k == "open":
                p = self._cstr(r1, 40)
                assert r0 == self.FSO and re.fullmatch(r"D:\\MODLOG\\DIAG\d{4}\.TXT", p) and r2 in (0, 1, 2), (p, r2)
                self.fslog.append(("open", p, r2))
                if r2 == 1:                                    # Existenzprobe
                    ok = p in self.dfiles
                elif r2 == 0:                                  # anlegen: nie auf eine vorhandene Datei
                    assert p not in self.dfiles, f"vorhandene Datei {p} zum Schreiben geoeffnet (Modus 0)"
                    ok = "open" not in self.fail and "open0" not in self.fail
                    if ok:
                        self.dfiles[p] = bytearray()
                        self.created.append(p)
                else:                                          # anhaengen: nur an die eigene Datei dieses Einschaltens
                    assert p in self.created, f"fremde Datei {p} zum Schreiben geoeffnet (Modus 2)"
                    ok = "open" not in self.fail and "open2" not in self.fail and p in self.dfiles
                if ok:
                    self.hn += 1
                    self.handles[self.hn] = [p, 0, r2]
                    uc.mem_write(r3, struct.pack("<I", self.hn))
                    ret = 1
                else:
                    self.wr8(self.FSO + 0x20, 0x11)
            elif k == "seek":
                assert r1 in self.handles and self.handles[r1][2] == 2, "seek nur auf der zum Anhaengen geoeffneten Datei"
                assert r3 == 0, "whence 0 (absolut)"
                self.fslog.append(("seek", r2, r3))
                if "seek" not in self.fail:                    # exFAT meldet Fehler, FAT liefert immer 1
                    p = self.handles[r1][0]
                    self.handles[r1][1] = min(r2, len(self.dfiles[p]))   # FUN_02ebf8b4: auf die Dateigroesse geklemmt
                    ret = 1
            elif k == "write":
                assert r1 in self.handles and self.handles[r1][2] in (0, 2), "write ohne Schreib-Handle"
                data = self.rd(r2, r3)
                self.fslog.append(("write", r3))
                if self.on_write:
                    self.on_write(self)
                if "write" not in self.fail:
                    p, pos, _m = self.handles[r1]
                    f = self.dfiles[p]
                    assert pos == len(f), f"write nicht am Dateiende ({pos} != {len(f)})"
                    f[pos:pos + len(data)] = data
                    self.handles[r1][1] = pos + len(data)
                    ret = 1
            elif k == "close":
                self.fslog.append(("close", r1))
                if r1 in self.handles:
                    del self.handles[r1]
                    ret = 0 if "close" in self.fail else 1
            self.calls.append((k,))
            self.w("r0", ret)
            self.w("pc", self.r("lr"))
            return
        return super()._stub(uc, a, size, _)

    def state(self):
        p = self.rd32(self.BLK + L.RES0) if self.rd32(L.ANCHOR) == L.MAGIC2 else 0
        return p if p and self.rd32(p) == MAGIC else 0

    def task(self, loops, hook=None, tick=True):
        """lvo_task fuer `loops` Durchlaeufe (dly-Stub haelt an); mit tick laeuft Standbild-LV (HPER tickt)"""
        def h(em, user=hook):
            if tick and em.lv_on and em.state() and sget(em, "buf"):
                sset(em, "lv_tick", sget(em, "lv_tick") + 11)
            if user:
                user(em)
        self.dlys, self.dly_limit, self.dly_hook = 0, loops + 1, h
        regs = {f"r{i}": 0x54540000 + i for i in range(13)}
        regs.update(r0=self.TOBJ, sp=self.SP0, lr=L.RET)
        for n, v in regs.items():
            self.w(n, v)
        self.minsp = self.SP0
        self.uc.emu_start(self.sym["lvo_task"], L.RET, count=400_000_000)
        assert self.dlys == loops + 1, (self.dlys, loops)
        self.dly_limit = None
        self.now -= 1000                                 # der letzte dly haelt nur an: `loops` Pruefungen = `loops` Sekunden
        return self.SP0 - self.minsp


def run_sti(em, shot, regs, apsr):
    """HSTI-Stelle: bl @0x025A8C7C bis 0x025A8C80 -> (Register danach, Schreibzugriffe, Stack)"""
    regs = dict(regs, r0=shot & M32, sp=em.SP0, lr=0x0BADBAD0)
    em.w("cpsr", (em.r("cpsr") & 0x07FFFFFF) | (apsr & 0xF8000000))
    em.minsp = em.SP0
    em.watch, em.writes = True, []
    n0 = len(em.calls)
    em.run(HSTI_AT, HSTI_AT + 4, regs)
    em.watch = False
    assert len(em.calls) == n0, f"StoreImage-Hook ruft Firmware: {em.calls[n0:]}"
    return em.snap_regs(), list(em.writes), em.SP0 - em.minsp


def offsets():
    SW.offsets()
    arm = struct_offsets()
    for k in OLDF:
        assert arm[k] == SW.OFF[k], (k, arm[k], SW.OFF[k])          # lvd_st wie MLVN
    assert SW.OFF["size"] == OLD_SIZE == arm["size"]
    assert (arm["snap_size"], arm["rec_size"], arm["grid_size"]) == (52 + 8 * GR_MAX, 88, 8 * GR_MAX), arm
    OFF.update(SW.OFF)
    XOFF.update({k: arm[k] for k in NEWF})
    XOFF["size"] = arm["xsize"]
    assert not set(XOFF) & set(OFF) - {"size"}


def xa(e, k=None):
    """Adresse von lvd_ext (bzw. eines Feldes darin): hinter dem Textpuffer; nur mit DIAG vorhanden"""
    b = e.rd32(e.state() + OFF["buf"])
    assert b == BUF_AREA, hex(b)
    return b + BUF_SIZE + (XOFF[k] if k else 0)


def sget(e, k, i=0):
    return e.rd32((xa(e, k) if k in XOFF else e.state() + OFF[k]) + 4 * i)


def sset(e, k, v, i=0):
    e.wr32((xa(e, k) if k in XOFF else e.state() + OFF[k]) + 4 * i, v)


def own(e, a):
    """Schreibadresse im eigenen Speicher: Zustand, Textpuffer oder lvd_ext"""
    p = e.state()
    return (p and p <= a < p + OFF["size"]) or BUF_AREA <= a < BUF_AREA + BUF_SIZE + XOFF["size"]


def buf_text(e, frm=0):
    n = sget(e, "blen")
    return e.rd(sget(e, "buf") + frm, n - frm).decode("latin-1") if n > frm else ""


def buf_lines(e):
    t = buf_text(e)
    return [x[9:] for x in t.split("\r\n")[:-1]]


# ===========================================================================
# Welten: AE-Raster / StoreImage
# ===========================================================================
def ae_world(e, w=32, h=32, y=None, r=None, g=None, gb=None, b=None, ysrc=None, gains=(8192, 8192), mode=1, z=2304):
    """AE-Objekt wie nach FUN_024bf134: this+4 = [this+8]+4 = Blockquelle (W, H, +4 Y, +8 R, +0xC Gr, +0x10 Gb, +0x14 B),
    this+0x10 = Gains (+0x5c/+0x62), Raster this+0x50"""
    th = SW.lc_world(e, mode, w, h, z)
    obj, pp, arr = th + 0x7100, th + 0x7300, th + 0x8000
    n = w * h
    e.wr32(th + 4, obj)
    e.wr32(th + 0x10, pp)
    e.wr16(pp + 0x5C, gains[0])
    e.wr16(pp + 0x62, gains[1])
    cells = min(n, 1440)
    if y is not None:
        e.uc.mem_write(th + 0x50, b"".join(struct.pack("<I", v & M32) for v in y[:1440]))
    for k, (off, vals) in enumerate(((4, ysrc), (8, r), (0xC, g), (0x10, gb), (0x14, b))):
        a = arr + 0xC00 * k
        e.wr32(obj + off, a)
        if vals is not None:
            e.uc.mem_write(a, struct.pack(f"<{min(len(vals), cells)}H", *[v & 0xFFFF for v in vals[:cells]]))
    return th


def sti_world(e, w=32, h=24, chans=None, white=16383, black=(512, 513, 514, 515), cbc=2052, cfl=(0, 0), x1c=0x1234,
              embedded=True, cnt=4711):
    """shot (ctx+0x30C) mit IQ-Objekt, dev (+0x7a68 White), BlackLevel, cfg; chans = [Y, R, Gr, Gb, B] je w*h Werte"""
    base = Emu.SHOT_AREA
    shot = base + 0x1000
    iq = shot + SH_IQ_EMB if embedded else base + 0x30000
    dev = shot + SH_DEV_EMB if embedded else base + 0x20000
    e.wr32(shot + SH_IQ, iq)
    e.wr32(shot + SH_DEV, dev)
    for k, v in enumerate(black):
        e.wr16(shot + SH_BLK + 8 * k, v)
    e.wr32(dev + DEV_WHITE, white)
    e.wr32(shot + SH_CFG_EMB + 0xBC, cbc)
    e.wr8(shot + SH_CFG_EMB + 0x92, cfl[0])
    e.wr8(shot + SH_CFG_EMB + 0xA4, cfl[1])
    e.wr16(iq, w)
    e.wr16(iq + 2, h)
    e.wr32(iq + 0x1C, x1c)
    arr = base + 0x32000
    for k in range(5):
        a = arr + 0x2800 * k
        e.wr32(iq + 4 + 4 * k, a)
        if chans is not None:
            e.uc.mem_write(a, struct.pack(f"<{len(chans[k])}H", *chans[k]))
    e.shots = cnt
    return shot, iq, dev, arr


def mk(e, cfg=None, p2=0, ticks=1):
    c = {"DIAG": 1}
    c.update(cfg or {})
    e.reset(cfg=c)
    e.p2 = p2
    for _ in range(ticks):
        e.now += 92
        e.per()


def tick(e, n=1, step=92):
    w = 0
    for _ in range(n):
        e.now += step
        w = max(w, e.per())
    return w


RND = random.Random(232)


def rgrid(n, lo=0, hi=4095):
    return [RND.randrange(lo, hi + 1) for _ in range(n)]


# ===========================================================================
# Selbsttests: Uebernahme 2.20..2.30
# ===========================================================================
def selftest_reuse(img, s210, quick):
    for m in (L, D2, SW):
        m.Emu = Emu
    Emu.ext_quiet = True                             # deren Schreibwaechter kennen lvd_ext nicht (hier eigene Tests)
    L.LVD_MAGIC, D2.LVK_MAGIC, SW.LVL_MAGIC = MAGIC, MAGIC, MAGIC
    L.ST_SPAN = OFF["size"]
    L.INTEG_SDCARD_STATE = False
    D2.VER_RE = rb"2\.32"
    out = [L.selftest_diag0(img, s210), L.selftest_ae(img, quick), L.selftest_lifecycle(img), L.selftest_integration(img),
           D2.selftest_lv_as_210(img, s210), D2.selftest_buffer(img)]
    out = ["  (2.20/2.24) " + x for x in out]
    out += ["  (2.26..2.30) " + f(img, *a) for f, a in ((SW.selftest_off, (s210,)), (SW.selftest_contract, ()),
                                                        (SW.selftest_lines, ()), (SW.selftest_focusline, ()),
                                                        (SW.selftest_extreme, ()), (SW.selftest_sw, (s210,)),
                                                        (SW.selftest_lichter, (quick,)))]
    Emu.ext_quiet = False
    return "\n".join(out)


# ===========================================================================
# DIAG = 0 / ohne INI: bitgleich zum Image 2.30
# ===========================================================================
def selftest_same230(img, s230):
    """Ohne DIAG: jede Hookstelle liefert im Image 2.32 dieselben Register, Firmware-Aufrufe und Speicherzugriffe wie im
    Image 2.30 (einzige Unterschiede: Magic des Zustands, Groesse des Zustands-Malloc)"""
    e, e0 = Emu(img), Base230(s230)
    e0.uc.mem_map(Emu.SHOT_AREA, 0x40000)
    rnd = random.Random(2320)
    grid = rgrid(192)
    n = 0
    cases = [({}, 0, True), ({}, 0, False), ({"DIAG": 0}, 0x1F, True), ({}, 0x1B, True), ({"DIAG": 5}, 0x01, True),
             ({"DIAGEV": 300}, 0x11, True), ({"DIAG": 0, "LICHTER_MAX": 9}, 0x9B, True), ({"DIAG": -1}, 0x02, True)]
    for cfg, p2, blk in cases:
        seeds = [rnd.getrandbits(32) for _ in range(40)]
        res = []
        for em in (e0, e):
            em.reset(cfg=cfg, blk=blk, scfg={"AISO_STD": "1.5XF"})
            em.p2 = p2
            SW.lvset(em, 1, 0, 0, prof=1, fidx=12)
            SW.lc_world(em, 1)
            SW.lc_cells(em, [2000 + (i * 37) % 1249 for i in range(1440)])
            sh0 = em.shots
            sti_world(em, 16, 12, [grid] * 5)
            em.shots = sh0
            tr = []
            rr = random.Random(seeds[0])
            for step in ("per", "per", "ae0", "ae1", "lvf", "per", "shot", "per", "ae0", "sti", "fwi", "per", "sti", "lvf"):
                em.now += 92
                em.calls = []
                if step == "shot":
                    em.shots += 1
                    continue
                em.watch, em.writes = True, []
                if step == "per":
                    em.per()
                    got = None
                elif step in ("ae0", "ae1"):
                    got = em.ae(int(step[2]), em.AE, 2100 + rr.randrange(500))[:2]
                elif step == "lvf":
                    got = em.lvf()
                elif step == "fwi":
                    g = em.fwi()
                    got = {k: g[k] for k in ("r0", "r1", "r2", "r3", "r12", "cpsr")}
                else:
                    regs = {f"r{i}": rr.getrandbits(32) for i in range(1, 13)}
                    g, wr, _ = run_sti(em, Emu.SHOT_AREA + 0x1000, regs, rr.getrandbits(32))
                    got = g
                    em.writes = wr
                em.watch = False
                st = em.state()
                # gleich bis auf das Magic des Zustands ("LVO1" statt "LVL1"); auch die Malloc-Groesse (672) ist gleich
                wr = [(a, sz, v) for a, sz, v in em.writes if not (st and a == st and v in (MAGIC, 0x314C564C))]
                tr.append((step, got, list(em.calls), wr, em.widget_text(em.CB), em.widget_text(em.CC)))
            st = em.state()
            res.append((tr, em.rd(st + 8, OLD_SIZE - 8) if st else None, bool(st)))
            if em is e:
                assert not st or e.rd32(st + OFF["buf"]) == 0, "Puffer/lvd_ext ohne DIAG angelegt"
                assert not e.tasks and not e.fslog and not e.dfiles
                assert e.rd(BUF_AREA + BUF_SIZE, XOFF["size"]) == b"\xEE" * XOFF["size"], "lvd_ext ohne DIAG beschrieben"
        assert len(res[0][0]) == len(res[1][0])
        for a, b in zip(res[0][0], res[1][0]):
            assert a == b, (cfg, hex(p2), blk, a[0], [(x, y) for x, y in zip(a, b) if x != y][:2])
        assert res[0][1:] == res[1][1:], (cfg, hex(p2), blk)
        n += len(res[0][0])
    return f"Ohne DIAG == 2.30: {len(cases)} Konfigurationen x 13 Hook-Aufrufe = {n} Vergleiche gegen das Image 2.30 (Register, " \
           f"Firmware-Aufrufe inkl. Malloc-Groesse, alle Schreibzugriffe, Texte, ganzer Zustand), keine Task, kein Datei-API, " \
           f"kein Puffer/lvd_ext"


# ===========================================================================
# StoreImage-Hook
# ===========================================================================
def ref_rec(chans, w, h):
    n = w * h
    return [(max(c[:n]), sum(1 for v in c[:n] if v >= SI_CLIP), sum(c[:n])) for c in chans]


def rec_get(e, idx):
    p = xa(e, "si") + 88 * (idx % SI_N)
    raw = e.rd(p, 88)
    d = dict(zip(("seq", "fl", "n", "white", "cbc", "cfl", "cnt", "gslot", "x1c"), struct.unpack_from("<9I", raw, 0)))
    d["sum"] = struct.unpack_from("<5I", raw, 36)
    d["w"], d["h"] = struct.unpack_from("<2H", raw, 56)
    d["mx"], d["ct"], d["blk"] = (struct.unpack_from("<5H", raw, 60), struct.unpack_from("<5H", raw, 70),
                                  struct.unpack_from("<4H", raw, 80))
    return d


def selftest_sti(img, s230, quick):
    """Registertreue gegen das Original (Image 2.30), Inhalt gegen Referenz, nur Zustand beschrieben, keine Firmware"""
    e, e0 = Emu(img), Base230(s230)
    e0.uc.mem_map(Emu.SHOT_AREA, 0x40000)
    for em in (e, e0):                                      # das Original liest [shot+0x1520] ungeprueft: Seiten fuer die
        em.uc.mem_map(0x3FFFE000, 0x4000)                   # ungueltigen Test-Zeiger (unter/ueber dem DRAM-Fenster)
        em.uc.mem_map(0xBFFFE000, 0x4000)
    rnd = random.Random(2321)
    n, stk = 0, 0
    shot0 = Emu.SHOT_AREA + 0x1000

    def both(shot, expect_writes=True):
        nonlocal n, stk
        regs = {f"r{i}": rnd.getrandbits(32) for i in range(1, 13)}
        ap = rnd.getrandbits(32)
        e0.uc.mem_write(Emu.SHOT_AREA, e.rd(Emu.SHOT_AREA, 0x40000))
        g0, w0, _ = run_sti(e0, shot, regs, ap)
        g1, w1, st = run_sti(e, shot, regs, ap)
        assert g0 == g1, ("Register", {k: (hex(g0[k]), hex(g1[k])) for k in g0 if g0[k] != g1[k]})
        assert g1["lr"] == HSTI_AT + 4 and g1["r1"] == 0x1520 and g1["sp"] == e.SP0
        assert not w0
        assert bool(w1) == expect_writes, (len(w1), expect_writes)
        for a, sz, _v in w1:                                # nur Hook-Felder in lvd_ext: si_n..si, sg (nicht sa/sp)
            x0 = xa(e)
            assert x0 + XOFF["si_n"] <= a < x0 + XOFF["size"] and not (x0 + XOFF["sa"] <= a < x0 + XOFF["sg"]), hex(a)
        stk = max(stk, st)
        n += 1
        return g1

    # 1) ohne Block / ohne Zustand / DIAG 0 mit Zustand: kein Schreiben
    for cfg, blk, p2 in (({}, False, 0), ({}, True, 0), ({"DIAG": 0}, True, 0x1F), ({}, True, 0x08)):
        e.reset(cfg=cfg, blk=blk)
        e.p2 = p2
        e.per()
        sti_world(e, 8, 8, [rgrid(64)] * 5)
        for _ in range(3):
            both(shot0, expect_writes=False)
            both(rnd.choice((0x3FFFF000, 0xBFFFF000, shot0 + 1)), expect_writes=False)
    # 2) DIAG 1: Inhalt gegen Referenz (Groessen, eingebettet/nicht, Extremwerte), Rasterkopie
    dims = [(32, 24), (1, 1), (48, 21), (32, 32), (40, 25), (33, 32), (64, 64), (16, 64), (64, 16), (49, 20), (4, 65)]
    for i, (w, h) in enumerate(dims if not quick else dims[:7]):
        for emb in (True, False):
            mk(e)
            hi = 0xFFFF if i % 3 == 2 else 4095
            ch = [rgrid(w * h, 0, hi) for _ in range(5)]
            if i % 2:
                ch[2] = [4095] * (w * h)
            wl, bl, cbc = rnd.randrange(1 << 16), tuple(rnd.randrange(1 << 16) for _ in range(4)), rnd.getrandbits(32)
            shot, iq, dev, arr = sti_world(e, w, h, ch, wl, bl, cbc, (i & 1, emb), 0xABCD0000 + i, emb, 9000 + i)
            tick(e)                                         # Zaehlerzeiger fuer den Hook
            both(shot)
            r = rec_get(e, 0)
            ref = ref_rec(ch, w, h)
            grid = w <= GR_WMAX and h <= GR_HMAX and w * h <= GR_MAX
            fl = 1 | 2 | 4 | 8 | 0x20 | 0x80 | (0x40 if emb else 0) | (0x10 if grid else 0)
            assert (r["seq"], r["fl"], r["n"], r["w"], r["h"]) == (1, fl, w * h, w, h), (w, h, emb, r)
            assert r["mx"] == tuple(x[0] for x in ref) and r["ct"] == tuple(x[1] for x in ref) and \
                r["sum"] == tuple(x[2] for x in ref), (w, h)
            assert (r["white"], r["blk"], r["cnt"], r["x1c"]) == (wl, bl, 9000 + i, 0xABCD0000 + i)
            assert (r["cbc"], r["cfl"]) == ((cbc, (i & 1) | 0x100) if emb else (0, 0)), r
            assert sget(e, "si_n") == 1 and sget(e, "sg_n") == (1 if grid else 0)
            if grid:
                g = e.rd(xa(e, "sg"), 8 * GR_MAX)
                for k, c in enumerate((ch[0], ch[1], ch[2], ch[4])):
                    assert list(struct.unpack_from(f"<{w * h}H", g, 2 * GR_MAX * k)) == c, (w, h, k)
                assert r["gslot"] == 0
            else:
                assert r["gslot"] == 0xFF
    # 3) zu gross / kaputte Zeiger: Satz mit Flags, keine fremden Zugriffe (unzugeordnete Adressen wuerden abbrechen)
    for w, h, fl in ((65, 64, 0xA3), (4097, 1, 0xA3), (0, 9, 0xA3), (7, 0, 0xA3), (0xFFFF, 0xFFFF, 0xA3)):
        mk(e)
        shot, iq, dev, arr = sti_world(e, w, h, None, embedded=False)
        tick(e)
        both(shot)
        r = rec_get(e, 0)
        assert r["fl"] == fl and (r["w"], r["h"]) == (w, h) and r["mx"] == (0,) * 5 and r["gslot"] == 0xFF, (w, h, hex(r["fl"]))
    for what, fl in (("shot_odd", 0x80), ("shot_lo", 0x80), ("shot_hi", 0x80), ("iq_lo", 0xA1), ("iq_odd", 0xA1),
                     ("dev_bad", 0x87), ("arr_odd", 0xA7), ("arr_rom", 0xA7), ("arr_span", 0xA7), ("cnt_bad", 0x2F)):
        mk(e)
        ch = [rgrid(64)] * 5
        shot, iq, dev, arr = sti_world(e, 8, 8, ch, embedded=False)
        tick(e)
        s_ = shot
        if what == "shot_odd":
            s_ = shot + 2
        elif what == "shot_lo":
            s_ = 0x3FFFF000
        elif what == "shot_hi":
            s_ = 0xC0000000 - 0x1000
        elif what == "iq_lo":
            e.wr32(shot + SH_IQ, 0x02A00000)
        elif what == "iq_odd":
            e.wr32(shot + SH_IQ, iq + 1)
        elif what == "dev_bad":
            e.wr32(shot + SH_DEV, 0xBFFFF000)
            fl = 1 | 2 | 4 | 8 | 0x10 | 0x80
        elif what == "arr_odd":
            e.wr32(iq + 8, arr + 1)
        elif what == "arr_rom":
            e.wr32(iq + 0x14, 0x02A00000)
        elif what == "arr_span":
            e.wr32(iq + 4, 0xC0000000 - 64)
        elif what == "cnt_bad":
            sset(e, "sh_ptr", 0x12345)
            fl = 1 | 2 | 4 | 8 | 0x10 | 0x20
        both(s_)
        r = rec_get(e, 0)
        assert r["fl"] == fl, (what, hex(r["fl"]), hex(fl))
    # 4) Ringe: 16 Saetze ohne Abholen, der 17. wird verworfen (ohne Schreiben ausser dem Zaehler); 4 Raster, dann ohne
    mk(e)
    ch = [rgrid(64)] * 5
    shot, iq, dev, arr = sti_world(e, 8, 8, ch)
    tick(e)
    for i in range(SI_N):
        both(shot)
        r = rec_get(e, i)
        assert r["seq"] == i + 1 and r["gslot"] == (i if i < SG_N else 0xFF) and bool(r["fl"] & 0x10) == (i < SG_N)
    assert sget(e, "si_n") == SI_N and sget(e, "sg_n") == SG_N and sget(e, "si_drop") == 0
    snap = e.rd(xa(e, "si"), 88 * SI_N)
    both(shot)
    both(shot)
    assert sget(e, "si_n") == SI_N and sget(e, "si_drop") == 2 and e.rd(xa(e, "si"), 88 * SI_N) == snap
    tick(e)                                                 # GUI holt ab -> wieder Platz, Rasterplaetze frei
    assert sget(e, "si_fmt") == SI_N and sget(e, "sg_fmt") == SG_N
    both(shot)
    assert rec_get(e, SI_N)["seq"] == SI_N + 1 and rec_get(e, SI_N)["gslot"] == 0 and sget(e, "sg_n") == SG_N + 1
    assert stk <= 128, stk
    return f"StoreImage-Hook: {n} Laeufe mit Zufallsregistern/-flags, Register/APSR/sp/lr == Original im Image 2.30 (r1 = " \
           f"0x1520), ohne DIAG/Zustand kein Schreiben, Satz == Referenz (Max/Anzahl >= 0xFF0/Summe je Kanal, White, Black, " \
           f"cfg+0xbc nur eingebettet, Zaehler), W*H > 4096/0 und 10 kaputte Zeiger -> nur Flags, Ring 16 + Raster 4 " \
           f"(Ueberlauf gezaehlt), nur eigener Zustand beschrieben, keine Firmware-Aufrufe, Stack {stk} B"


# ===========================================================================
# AE-Schnappschuss
# ===========================================================================
def snap_get(e, which="sa"):
    raw = e.rd(xa(e, which), 52 + 8 * GR_MAX)
    d = dict(zip(("seq", "w", "h", "n", "fl", "gr", "gb", "jx"), struct.unpack_from("<8I", raw, 0)))
    d["jv"] = struct.unpack_from("<5I", raw, 32)
    for k, nm in enumerate("yrgb"):
        d[nm] = list(struct.unpack_from(f"<{GR_MAX}H", raw, 52 + 2 * GR_MAX * k))
    return d


def selftest_snap(img, quick):
    e = Emu(img)
    n = 0
    s32 = L.s32
    for w, h in ((32, 32), (48, 21), (1, 1), (36, 28), (16, 64)):
        for lich in (0, 1):
            mk(e, p2=lich)
            nn = w * h
            y = [RND.choice((RND.randrange(0, 3400), RND.randrange(-50, 70000))) for _ in range(nn)]
            r, g, gb, b, ys = (rgrid(nn, 0, 0xFFFF) for _ in range(5))
            ga = (RND.randrange(1 << 16), RND.randrange(1 << 16))
            th = ae_world(e, w, h, y, r, g, gb, b, ys, ga)
            lc0 = s32(sget(e, "lc"))
            out, _, _ = e.ae(1, th, 2300)                      # Nachfuehrung: kein Schnappschuss
            assert sget(e, "sa") == 0 and snap_get(e)["fl"] == 0
            out, _, stk = e.ae(0, th, 2300)
            assert all(own(e, a) for a, _, _ in e.writes)
            s = snap_get(e)
            jx = max(range(nn), key=lambda i: (y[i], -i))
            assert (s["seq"], s["w"], s["h"], s["n"], s["fl"], s["gr"], s["gb"], s["jx"]) == (2, w, h, nn, 7, ga[0], ga[1], jx), s
            assert s["y"][:nn] == [max(0, min(0xFFFF, v)) for v in y] and s["r"][:nn] == r and s["g"][:nn] == g and s["b"][:nn] == b
            assert s["jv"] == (r[jx], g[jx], gb[jx], b[jx], ys[jx])
            # Lichtermessung rechnet wie in 2.30 (Referenz aus build_stage_lvsw), der Schnappschuss aendert nichts daran
            if lich:
                emx, ewh = SW.ref_lc_cfg()
                pp = L.ref_pct([L.s32(v & M32) for v in y] if nn == 1024 else [L.s32(v & M32) for v in y[:nn]], nn - nn // 50)
                exp = SW.ref_lc(lc0, pp, 2300, 2304, 0, ewh, emx)
                assert s32(sget(e, "lc")) == exp and out == 2300 - exp, (w, h, s32(sget(e, "lc")), exp)
            assert stk <= 160, stk
            n += 1
    # kaputte Quellen: Flags, kein Zugriff ausserhalb (Raster bleibt gueltig, wenn nur die Blockquelle fehlt)
    for what, fl in (("src0", 5), ("src_odd", 5), ("dim", 5), ("arr", 5), ("gain", 3), ("big", 4), ("wh0", 4)):
        mk(e)
        w, h = (32, 32) if what != "big" else (40, 36)
        nn = w * h
        th = ae_world(e, w, h, rgrid(1440), rgrid(nn), rgrid(nn), rgrid(nn), rgrid(nn), rgrid(nn))
        obj = th + 0x7100
        if what == "src0":
            e.wr32(th + 4, 0)
        elif what == "src_odd":
            e.wr32(th + 4, obj + 2)
        elif what == "dim":
            e.wr32(th + 4, th + 0x7400)                        # anderes Objekt mit anderer Groesse
            e.wr16(th + 0x7400, 31)
            e.wr16(th + 0x7402, 32)
        elif what == "arr":
            e.wr32(obj + 0x10, 0xC0000000 - 100)
        elif what == "gain":
            e.wr32(th + 0x10, 0x12345678)
        elif what == "wh0":
            e.wr16(obj, 0)
        e.ae(0, th, 2300)
        s = snap_get(e)
        assert s["fl"] == fl and s["seq"] == 2, (what, s["fl"])
        n += 1
    # Kopie beim Tick: sp == sa; ungerade seq (AE in Arbeit) -> alte Kopie bleibt; Aenderung waehrend des Kopierens -> zerrissen
    mk(e)
    th = ae_world(e, 32, 32, rgrid(1024, 0, 3300), rgrid(1024), rgrid(1024), rgrid(1024), rgrid(1024), rgrid(1024))
    e.ae(0, th, 2300)
    tick(e)
    assert snap_get(e, "sp") == snap_get(e, "sa")
    old = snap_get(e, "sp")
    e.uc.mem_write(th + 0x50, struct.pack("<1024I", *rgrid(1024, 0, 3300)))
    e.ae(0, th, 2300)
    sset(e, "sa", 5)                                           # als waere die AE-Task mitten im Schreiben unterbrochen
    tick(e)
    assert snap_get(e, "sp") == old
    sset(e, "sa", 6)
    from unicorn import UC_HOOK_MEM_READ
    st = xa(e)
    hits = [0]

    def bump(uc, access, a, size, value, _):                   # AE-Lauf "waehrend" des Kopierens: seq aendert sich
        hits[0] += 1
        if hits[0] in (5, 17):                                # je Kopierdurchlauf 12 Lesezugriffe in diesem Fenster
            uc.mem_write(st + XOFF["sa"], struct.pack("<I", 8 if hits[0] == 5 else 10))
    hk = e.uc.hook_add(UC_HOOK_MEM_READ, bump, begin=st + XOFF["sa"] + 52, end=st + XOFF["sa"] + 100)
    tick(e)
    e.uc.hook_del(hk)
    assert snap_get(e, "sp")["fl"] == 0x80, hex(snap_get(e, "sp")["fl"])
    tick(e)
    assert snap_get(e, "sp") == snap_get(e, "sa") and snap_get(e, "sp")["fl"] == 7
    n += 3
    # DIAG 0 mit Lichtermessung: kein Schnappschuss
    e.reset(cfg={})
    e.p2 = 1
    e.per()
    th = ae_world(e, 32, 32, rgrid(1024, 0, 3300), rgrid(1024), rgrid(1024), rgrid(1024), rgrid(1024), rgrid(1024))
    e.ae(0, th, 2300)
    assert e.rd32(e.state() + OFF["buf"]) == 0 and e.rd(BUF_AREA + BUF_SIZE, XOFF["size"]) == b"\xEE" * XOFF["size"]
    n += 1
    return f"AE-Schnappschuss: {n} Faelle (Raster/Kanaele/Gains/hellster Block == Referenz, nur voller Lauf, Lichtermessung " \
           f"rechnet unveraendert == Referenz 2.30, 7 kaputte Quellen -> Flags, Kopie nur von geraden Staenden, zerrissen " \
           f"erkannt, ohne DIAG nichts), AE-Stack <= 160 B, keine Firmware-Aufrufe"


# ===========================================================================
# Dump-Kodierung, Zeilen, Puffer-Vorrang (Rundlauf mit tools/diag_dump.py)
# ===========================================================================
def shoot(e, w, h, lvw=32, lvh=32, emb=True, sti=True, lv=True):
    """Eine Aufnahme: AE-Lauf mit Zufallsraster, Tick, Zaehler +1, StoreImage-Hook, Tick -> Referenzdaten"""
    ref = {}
    if lv:
        nn = lvw * lvh
        ref["y"] = rgrid(nn, 0, 5000)
        ref["r"], ref["g"], ref["gb"], ref["b"], ref["ys"] = (rgrid(nn, 0, 4500) for _ in range(5))
        ref["ga"] = (RND.randrange(1 << 16), RND.randrange(1 << 16))
        th = ae_world(e, lvw, lvh, ref["y"], ref["r"], ref["g"], ref["gb"], ref["b"], ref["ys"], ref["ga"])
        e.ae(0, th, 2300)
        tick(e)
    e.shots += 1
    ref["cnt"] = e.shots
    if sti:
        ref["ch"] = [rgrid(w * h, 0, 4600) for _ in range(5)]
        shot, _, _, _ = sti_world(e, w, h, ref["ch"], embedded=emb, cnt=e.shots)
        e.wr32(e.CNT, e.shots)                                  # Zaehler im RAM (der Emulator schreibt ihn sonst erst im Getter)
        run_sti(e, shot, {f"r{i}": i for i in range(1, 13)}, 0)
    tick(e)
    return ref


def clamp12(vals):
    return [max(0, min(4095, v)) for v in vals]


def rows(vals, w):
    return [vals[i:i + w] for i in range(0, len(vals), w)]


def selftest_dump(img, quick):
    e = Emu(img)
    lv = L.LvWorld(e)
    n = 0
    # 1) Rundlauf: Blob schreibt, diag_dump.parse liest -> Raster == Original (auf 4095 geklemmt); Zeilen/Felder
    for (lw, lh), (w, h) in (((32, 32), (32, 24)), ((48, 21), (48, 21)), ((1, 1), (1, 1)), ((36, 28), (16, 64)),
                             ((32, 32), (40, 25))):
        mk(e, p2=1)
        lv.install()
        e.uc.mem_write(lv.lvs + 0x8350, struct.pack("<5H", 1, 300, 120, 80, 90))
        tick(e, 3)
        ref = shoot(e, w, h, lw, lh)                            # AE-Lauf rechnet die Lichtermessung (Schalter an)
        lcq, lcp = L.s32(sget(e, "lc")), L.s32(sget(e, "lc_p"))
        assert lcq != 0 and sget(e, "lc_act") == 1
        txt = buf_text(e)
        for x in txt.split("\r\n")[:-1]:
            assert re.fullmatch(r"\d{8} [\x20-\x7e]{1,106}", x), x
        res = DD.parse(txt)
        assert not res["errors"] and len(res["shots"]) == 1 and len(res["stills"]) == 1, res["errors"]
        s, t = res["shots"][0], res["stills"][0]
        assert s["grids"] == {"Y": rows(clamp12(ref["y"]), lw), "R": rows(clamp12(ref["r"]), lw),
                              "G": rows(clamp12(ref["g"]), lw), "B": rows(clamp12(ref["b"]), lw)}, (lw, lh)
        assert t["grids"] == {"Y": rows(clamp12(ref["ch"][0]), w), "R": rows(clamp12(ref["ch"][1]), w),
                              "G": rows(clamp12(ref["ch"][2]), w), "B": rows(clamp12(ref["ch"][4]), w)}, (w, h)
        jx = max(range(lw * lh), key=lambda i: (ref["y"][i], -i))
        D, S, T, U = s["D"], s["S"], t["T"], t["U"]
        assert S["N"] == str(ref["cnt"]) and S["+"] == "1"
        assert (D["Q"], D["P"], D["D"], D["G"], D["F"], D["K"], D["GR"], D["GB"], D["J"]) == \
            (str(lcq), f"{lcp}+", "1", f"{lw}x{lh}", "07", "4", str(ref["ga"][0]), str(ref["ga"][1]), str(jx)), s["d_txt"]
        assert D["V"] == ",".join(str(min(9999, v[jx])) for v in (ref["r"], ref["g"], ref["gb"], ref["b"], ref["ys"]))
        assert D["FC"] == "1,300,120,80,90", D
        rr = ref_rec(ref["ch"], w, h)
        assert (T["Q"], T["K"], T["N"], T["G"], T["F"], T["C"], T["WL"], T["BL"], T["CB"], T["CF"], T["X"]) == \
            ("1", "4", str(ref["cnt"]), f"{w}x{h}", "0FF", str(w * h), "16383", "512,513,514,515", "2052", "0000",
             "00001234"), t["t_txt"]
        for k, nm in enumerate(("Y", "R", "GR", "GB", "B")):
            assert U[nm] == f"{rr[k][0]}/{rr[k][1]}/{rr[k][2] // (w * h)}", (nm, U[nm])
        kinds = [x.split(" ")[0][:1] for x in buf_lines(e)]
        i0 = kinds.index("S")
        assert kinds[i0:i0 + 2 + 4 * lh] == ["S", "D"] + ["K"] * (4 * lh), kinds[i0:i0 + 6]
        n += 1
    # 2) Kodierung: alle 4096 Werte und Klemmung, Referenzkodierer == Blob
    mk(e)
    vals = list(range(4096)) + [4096, 5000, 0xFFFF, 0]
    for off in range(0, 4096, 1024):
        e.shots += 1
        ch = [vals[off:off + 1024]] * 5 if off < 3072 else [vals[3072:4096]] * 4 + [(vals[4096:] * 256)[:1024]]
        shot, _, _, _ = sti_world(e, 32, 32, ch, cnt=e.shots)
        run_sti(e, shot, {}, 0)
        tick(e)
        ls = [x for x in buf_lines(e) if x.startswith("J")]
        assert ls[-32 * 4:-32 * 3] == [f"JY{r:02d} " + DD.encode_row(ch[0][32 * r:32 * r + 32]) for r in range(32)]
        assert ls[-32:] == [f"JB{r:02d} " + DD.encode_row(ch[4][32 * r:32 * r + 32]) for r in range(32)]
        assert DD.decode_row(DD.encode_row(ch[4])) == clamp12(ch[4])
        sset(e, "blen", 0)
        n += 1
    assert DD.encode_row([0, 63, 64, 4095]) == "000o10oo"
    # 3) kein Dump: Raster zu gross/zu breit, nur Y (Blockquelle fehlt), nichts (kein AE-Lauf); Standbild > 1024 -> nur T/U
    mk(e)
    ref = shoot(e, 33, 32, 40, 36)
    res = DD.parse(buf_text(e))
    assert res["shots"][0]["grids"] == {} and res["shots"][0]["D"]["K"] == "0" and res["shots"][0]["D"]["F"] == "04"
    assert res["stills"][0]["grids"] == {} and res["stills"][0]["T"]["K"] == "0" and res["stills"][0]["T"]["F"] == "0EF"
    assert res["stills"][0]["U"]["Y"].startswith(str(max(ref["ch"][0])) + "/")
    mk(e)
    th = ae_world(e, 32, 32, rgrid(1024, 0, 3000))
    e.wr32(th + 4, 0)
    e.ae(0, th, 2300)
    tick(e)
    e.shots += 1
    tick(e)
    res = DD.parse(buf_text(e))
    assert list(res["shots"][0]["grids"]) == ["Y"] and res["shots"][0]["D"]["K"] == "1" and res["shots"][0]["D"]["F"] == "05"
    mk(e)
    tick(e, 2)
    e.shots += 3
    tick(e)
    res = DD.parse(buf_text(e))
    assert res["shots"][0]["S"]["+"] == "3" and res["shots"][0]["D"]["K"] == "0" and not res["shots"][0]["grids"]
    assert sget(e, "sh_tot") == 3
    n += 3
    # 4) C-Zeile je Periodik (nur mit AE-Schnappschuss), Reihenfolge A C I L F
    mk(e)
    lv.install()
    y, r, g, gb, b, ys = (rgrid(1024, 0, 4000) for _ in range(6))
    th = ae_world(e, 32, 32, y, r, g, gb, b, ys, (9000, 7000))
    e.ae(0, th, 2300)
    tick(e, 21)
    kinds = [x[0] for x in buf_lines(e)]
    assert kinds == ["A", "I", "L", "F"] + ["A", "C", "I", "L", "F"] * 2, kinds
    jx = max(range(1024), key=lambda i: (y[i], -i))
    c = [x for x in buf_lines(e) if x[0] == "C"][0]
    assert c == f"C GR9000 GB7000 J{jx} V{r[jx]},{g[jx]},{gb[jx]},{b[jx]},{ys[jx]} G32x32 F07 E1", c
    n += 1
    # 5) Puffer-Vorrang: Periodik nur oberhalb der Reserve; Dump als Ganzes oder gar nicht; S/T/U bis voll
    mk(e)
    lv.install()
    sset(e, "blen", BUF_SIZE - BUF_RESERVE - 100)
    tick(e, 25)
    assert sget(e, "drop_p") >= 6 and sget(e, "blen") <= BUF_SIZE - BUF_RESERVE
    b0 = sget(e, "blen")
    ref = shoot(e, 32, 24)                                     # Aufnahme-Daten passen in die Reserve
    res = DD.parse(buf_text(e, b0))
    assert len(res["shots"][0]["grids"]) == 4 and len(res["stills"][0]["grids"]) == 4 and sget(e, "drop_d") == 0
    assert not [x for _, x in res["lines"] if x[0] in "ACILF" and not DD.GRID_RE.match(x)], "Periodik in der Reserve"
    need_lv = 4 * 32 * (9 + 5 + 64 + 2)
    sset(e, "blen", BUF_SIZE - BUF_KEEP - need_lv + 1)         # 1 Byte zu wenig fuer den LV-Dump
    b0 = sget(e, "blen")
    ref = shoot(e, 32, 24)
    res = DD.parse(buf_text(e, b0))
    assert res["shots"][0]["D"]["K"] == "0" and not res["shots"][0]["grids"] and sget(e, "drop_d") == 1
    assert len(res["stills"][0]["grids"]) == 4 and len(res["stills"][0]["grids"]["Y"]) == 24, "kleinerer Dump passt noch"
    slen = 9 + len(res["shots"][0]["s_txt"]) + 2               # die S-Zeile steht vor dem Dump im Puffer
    for short, fits in ((1, False), (0, True)):                # Grenze genau: ein Byte zu wenig / passt genau
        sset(e, "blen", BUF_SIZE - BUF_KEEP - need_lv - slen + short)
        b0, dd0 = sget(e, "blen"), sget(e, "drop_d")
        ref = shoot(e, 32, 24, sti=False)
        res = DD.parse(buf_text(e, b0))
        assert 9 + len(res["shots"][0]["s_txt"]) + 2 == slen
        assert (len(res["shots"][0]["grids"]) == 4) == fits and sget(e, "drop_d") == dd0 + (0 if fits else 1), (short, fits)
        if fits:
            assert BUF_SIZE - sget(e, "blen") == BUF_KEEP - (9 + len(res["shots"][0]["d_txt"]) + 2)
    sset(e, "blen", BUF_SIZE - 600)                            # nur noch Zeilen: S/D/T/U, keine Raster
    b0 = sget(e, "blen")
    ds0 = sget(e, "drop_s")
    ref = shoot(e, 32, 24)
    res = DD.parse(buf_text(e, b0))
    assert res["shots"][0]["s_txt"] and res["shots"][0]["D"]["K"] == "0" and res["stills"][0]["T"]["K"] == "0" and \
        res["stills"][0]["u_txt"] and not res["shots"][0]["grids"] and not res["stills"][0]["grids"]
    assert sget(e, "drop_s") == ds0 and sget(e, "drop_d") == 4
    sset(e, "blen", BUF_SIZE - 20)                             # voll: alles verworfen und gezaehlt, nie ueber das Ende
    e.uc.mem_write(BUF_AREA + BUF_SIZE - 20, b"\xA5" * 20)
    e.watch, e.writes = True, []
    ref = shoot(e, 32, 24)
    e.watch = False
    assert sget(e, "blen") == BUF_SIZE - 20 and sget(e, "drop_s") == ds0 + 3 and sget(e, "drop_d") >= 5
    assert e.rd(BUF_AREA + BUF_SIZE - 20, 20) == b"\xA5" * 20 and sget(e, "bdone") == 0 and sget(e, "bgen") == 0
    n += 5
    # 6) Extremwerte im Zustand: Zeilen <= 106, nur Zustand/Puffer beschrieben
    for pat in (0xFFFFFFFF, 0x80000000, 0x7FFFFFFF):
        mk(e)
        lv.install()
        shoot(e, 32, 24)
        p = e.state()
        for k in ("pr_lc", "pr_lcp", "pr_lcact", "pr_mode"):
            sset(e, k, pat)
        for i in range(5):
            sset(e, "pr_face", pat, i)
        e.uc.mem_write(xa(e, "sp"), struct.pack("<13I", 2, 32, 32, 1024, 7, pat, pat, pat, pat, pat, pat, pat, pat))
        e.uc.mem_write(xa(e, "sa"), struct.pack("<I", 2))
        e.uc.mem_write(xa(e, "si"), struct.pack("<14I4H", pat, 0xFF, pat, pat, pat, pat, pat, 0, pat, pat, pat, pat, pat, pat,
                                                  32, 24, 0xFFFF, 0xFFFF) + b"\xff" * 28)
        sset(e, "si_n", sget(e, "si_n") + 1)
        sset(e, "sg_n", sget(e, "sg_n") + 1)
        e.shots = pat
        e.uc.mem_write(p + OFF["size"], b"\xA5" * 0x40)
        e.uc.mem_write(xa(e) + XOFF["size"], b"\xA5" * 0x40)
        e.watch, e.writes = True, []
        tick(e)
        e.watch = False
        for a, sz, _ in e.writes:
            assert own(e, a), (hex(pat), hex(a))
        assert e.rd(p + OFF["size"], 0x40) == b"\xA5" * 0x40 and e.rd(xa(e) + XOFF["size"], 0x40) == b"\xA5" * 0x40
        for x in buf_text(e).split("\r\n")[:-1]:
            assert re.fullmatch(r"\d{8} [\x20-\x7e]{1,106}", x), x
        n += 1
    return f"Dump/Zeilen: {n} Pruefungen (Rundlauf Blob -> diag_dump.parse fuer 5 Rastergroessen LV + Standbild, alle 4096 " \
           f"Werte + Klemmung == Referenzkodierer, D/T/U/C-Felder == Referenz, zu grosse Raster ohne Dump, Vorrang: Periodik " \
           f"nur ueber {BUF_RESERVE // 1024} KiB Reserve, Dump ganz oder gar nicht (+{BUF_KEEP // 1024} KiB fuer Zeilen), S/T/U " \
           f"bis voll, Zaehler DP/DS/DD, Extremwerte <= 106 Zeichen, nur Zustand/Puffer beschrieben)"


# ===========================================================================
# Task-Anlage und Flush
# ===========================================================================
def selftest_task(img):
    e = Emu(img)
    n = 0
    for free, cre, tid, sta, exp in ((40, 1, 77, 1, "T"), (17, 1, 77, 1, "T"), (16, 1, 77, 1, "R"), (2, 1, 77, 1, "R"),
                                     (40, 0, 77, 1, "C"), (40, 1, 0, 1, "C"), (40, 1, 77, 0, "S")):
        e.reset(cfg={"DIAG": 1})
        e.free_ids, e.cre_ret, e.cre_tid, e.sta_ret = free, cre, tid, sta
        tick(e, 35)
        assert chr(sget(e, "tk_st")) == exp, (free, cre, tid, sta, chr(sget(e, "tk_st")))
        cres = [t for t in e.tasks if t[0] == "cre"]
        assert len(cres) == (0 if exp == "R" else 1), e.tasks
        if cres:
            assert cres[0][1] == xa(e, "tk_obj") and cres[0][2:] == (0x14, 0x1000)
        assert len([t for t in e.tasks if t[0] == "sta"]) == (1 if exp in "TS" else 0)
        n += 1
    for cfg, p2 in (({}, 0x1F), ({"DIAG": 0}, 0x1B), ({"DIAG": 9}, 0x01)):      # ohne DIAG nie eine Task
        e.reset(cfg=cfg)
        e.p2 = p2
        tick(e, 35)
        e.shots += 1
        tick(e, 5)
        assert not e.tasks and not [c for c in e.calls if c[0] in ("ref", "cre", "sta")] and sget(e, "buf") == 0
        n += 1
    e.reset(cfg={"DIAG": 1})                                  # ohne Puffer (Malloc scheitert) keine Task
    e.fail = {"bufmalloc"}
    tick(e, 12)
    assert not e.tasks and sget(e, "buf") == 0
    n += 1
    return f"Task-Anlage: {n} Faelle (einmal je Einschalten, >= 17 freie IDs, cre/tid/sta-Fehler ohne Wiederholung, Objekt " \
           f"in lvd_ext, Prio 0x14, Stack 0x1000, ohne DIAG bzw. ohne Puffer keine Task)"


FN = "D:\\MODLOG\\DIAG%04d.TXT"


def fs_ops(e, kinds=("open", "seek", "write", "close", "mkdir")):
    return [x for x in e.fslog if x[0] in kinds]


def rest(e, ms=2300):
    """Ruhezeit nach einer Aufnahme (Uhr vor, ein Tick)"""
    e.now += ms
    tick(e)


def selftest_flush(img, s230, quick):
    e = Emu(img)
    lv = L.LvWorld(e)
    n = 0
    stk = 0

    def run(loops, hook=None, tick_=True):
        nonlocal stk
        stk = max(stk, e.task(loops, hook, tick_))

    def start(exist=(), lvw=False, **kw):
        mk(e, **kw)
        if lvw:
            lv.install()                                        # LV-Puffer nur, wo der Inhalt der L/F-Zeilen zaehlt (Laufzeit)
        for k in exist:
            e.dfiles[FN % k] = bytearray(b"alt%d" % k)
            e.preexist[FN % k] = b"alt%d" % k
        tick(e, 12)

    def check_pre():
        for p, c in e.preexist.items():
            assert bytes(e.dfiles[p]) == c, f"vorhandene Datei {p} veraendert"

    def body(path):
        """Dateiinhalt ohne Kopf- und W-Zeilen"""
        f = bytes(e.dfiles[path]).decode("latin-1")
        return "".join(x + "\r\n" for x in f.split("\r\n")[:-1] if not re.match(r"\d{8} (W |DIAG )", x))

    # --- 1) Normalfall: Aufnahme + Satz -> nach 2 s Ruhe Datei DIAGnnnn neu (Kopf + W + Puffer), danach Anhaengen
    start(exist=(1, 2, 3), lvw=True)
    stream = ""
    ref = shoot(e, 32, 24)
    run(1)
    assert not fs_ops(e) and sget(e, "fl_def", 5) == 1, "Flush vor Ablauf der Ruhezeit"
    stream += buf_text(e)
    run(1)
    path = FN % 4
    assert e.created == [path], e.created
    f = bytes(e.dfiles[path]).decode("latin-1")
    ls = f.split("\r\n")
    assert re.fullmatch(r"\d{8} DIAG 2\.32 F4 Raster 2 Zeichen je Zelle: Wert = 64\*\(c1-48\) \+ \(c2-48\)", ls[0]), ls[0]
    assert re.fullmatch(r"\d{8} W N0T Z0 B%d S1 I1/0 DP0 DS0 DD0 A0/0/0/0/0/1/0/0 TKT40" % len(stream), ls[1]), ls[1]
    assert body(path) == stream and sget(e, "bdone") == sget(e, "blen") == len(stream)
    assert sget(e, "fl_size") == len(f) and sget(e, "fl_file") == 4 and chr(sget(e, "wr_st")) == "O" and not e.handles
    ops = fs_ops(e)
    assert ops[0] == ("mkdir",) and [x for x in ops if x[0] == "open"][-1] == ("open", path, 0)
    assert [x[2] for x in ops if x[0] == "open"][:-1] == [1] * (len([x for x in ops if x[0] == "open"]) - 1)
    res = DD.parse(f)
    assert not res["errors"] and len(res["shots"]) == 1 and len(res["stills"]) == 1 and res["writes"][0]["B"] == str(len(stream))
    size1 = len(f)
    e.fslog = []
    tick(e, 11)                                           # Erzeuger setzt den Puffer zurueck (bdone == blen)
    assert sget(e, "bgen") == 1 and sget(e, "bdone") == 0
    run(5)
    assert not fs_ops(e), "Flush ohne neue Aufnahme"
    ref = shoot(e, 32, 24)
    stream += buf_text(e)
    run(4)
    ops = fs_ops(e)
    assert ops[:2] == [("open", path, 2), ("seek", size1, 0)] and ops[-1][0] == "close" and \
        {x[0] for x in ops[2:-1]} == {"write"}, ops
    assert body(path) == stream and e.created == [path] and sget(e, "fl_size") == len(e.dfiles[path])
    res = DD.parse(bytes(e.dfiles[path]).decode("latin-1"))
    assert not res["errors"] and len(res["shots"]) == 2 and len(res["stills"]) == 2 and len(res["writes"]) == 2
    check_pre()
    n += 2
    # --- 2) ohne Aufnahme nie ein Flush (auch mit viel Periodik); nur JPEG (kein Satz) -> erst nach 10 s
    start()
    for _ in range(12):
        tick(e, 11)
        run(1)
    assert not fs_ops(e) and sget(e, "blen") > 2500
    e.shots += 1
    tick(e)
    t0 = e.now
    while True:
        tick(e, 5)
        if e.now + 1000 - t0 >= FL_TMO:
            break
        run(1)
        assert not fs_ops(e), e.now - t0
    assert sget(e, "fl_def", 6) >= 5 and sget(e, "fl_def", 5) >= 1
    run(1)
    assert e.created == [FN % 1] and body(FN % 1).count(" S N") == 1
    n += 2
    # --- 3) Serie: Zaehler +5, Saetze tropfen ein -> ein Flush, erst 2 s nach dem letzten Satz
    start()
    e.shots += 5
    tick(e)
    for i in range(5):
        shot, _, _, _ = sti_world(e, 32, 24, [rgrid(768)] * 5, cnt=e.shots)
        run_sti(e, shot, {}, 0)
        tick(e, 10)
        run(1)
        assert not fs_ops(e), f"Flush mitten in der Serie ({i})"     # letzter Satz jeweils < 2 s her
    run(1)
    assert e.created == [FN % 1], "Flush 2 s nach dem letzten Satz"
    tick(e, 11)
    run(3)
    f = bytes(e.dfiles[FN % 1]).decode("latin-1")
    res = DD.parse(f)
    assert len(e.created) == 1 and len(res["writes"]) == 1 and len(res["stills"]) == 5 and res["shots"][0]["S"]["+"] == "5"
    assert [len(t["grids"]) for t in res["stills"]] == [4] * 5 and sget(e, "fl_shot") == 5 and sget(e, "fl_si") == 5
    n += 1
    # --- 4) Gates: Karte/Mount/Schreibschutz/S1/S2/0x12 (zweimal)/kein LV-Tick/f0 -> kein Datei-API; danach Flush
    gates = [("ready", 0), ("mounted", 0), ("wrok", 1), ("s1", 2), ("s2", 2), ("st12", 3), ("notick", 4), ("f0_0", 4),
             ("f0_2", 4), ("f0_3", 4), ("f0_6", 4), ("lock", 7)]
    for cond, idx in gates if not quick else gates[:8]:
        start()
        shoot(e, 16, 12)
        if cond != "notick":                                    # notick: LV endet direkt nach der Aufnahme
            rest(e)

        def setc(on):
            if cond in ("ready", "wrok"):
                setattr(e, cond, 0 if on else 1)
            elif cond == "mounted":
                e.wr32(e.ARR + 4, 0 if on else e.DRV)
            elif cond in ("s1", "s2", "st12"):
                setattr(e, cond, 1 if on else 0)
            elif cond.startswith("f0_"):
                sset(e, "last_f0", int(cond[3:]) if on else 1)
            elif cond == "lock":
                sset(e, "lk_g", 1 if on else 0)
        setc(True)
        run(8, tick_=cond != "notick")
        assert not fs_ops(e) and sget(e, "fl_def", idx) >= 6 and not e.created, (cond, sget(e, "fl_def", idx))
        setc(False)
        run(1)
        assert bool(e.created) == (cond != "st12"), cond       # 0x12 muss bei zwei Pruefungen 0 sein
        run(1)
        assert e.created == [FN % 1] and sget(e, "bdone") == sget(e, "blen"), cond
        n += 1
    # --- 5) Fehler: open(0)/write/close beim Anlegen, open(2)/seek/write/close beim Anhaengen -> X, nie wieder Datei-API,
    #        Puffer bleibt; [Firmware Info] schreibt danach alles in eine NEUE Datei
    for phase, fail, code in (("new", "open0", "A"), ("new", "write", "B"), ("new", "close", "C"), ("app", "open2", "A"),
                              ("app", "seek", "S"), ("app", "write", "B"), ("app", "close", "C")):
        start(exist=(1,))
        shoot(e, 16, 12)
        rest(e)
        if phase == "app":
            run(2)
            assert e.created == [FN % 2]
            shoot(e, 16, 12)
            rest(e)
        d0, b0 = sget(e, "bdone"), sget(e, "blen")
        keep = buf_text(e, d0)
        e.fail = {fail}
        e.fslog = []
        run(3)
        assert chr(sget(e, "fl_st")) == "X" and sget(e, "fl_err") & 0xFF == ord(code) and not e.handles, (phase, fail)
        assert sget(e, "bdone") == d0 and sget(e, "blen") == b0, "Puffer nach Fehler veraendert"
        if fail == "open0" or fail == "open2":
            assert sget(e, "fl_err") >> 8 == 0x11
        e.fail = set()
        nops = len(e.fslog)
        shoot(e, 16, 12)
        rest(e)
        run(15)
        assert len(e.fslog) == nops, f"Datei-API nach Fehler {fail}"
        keep = buf_text(e, d0)
        before = list(e.created)
        frozen = {p: bytes(c) for p, c in e.dfiles.items()}
        e.fwi()
        assert len(e.created) == len(before) + (0 if fail == "open0" else 1) or fail == "open0", (fail, e.created)
        newp = e.created[-1]
        assert newp not in before and int(newp[-8:-4]) > max([1] + [int(p[-8:-4]) for p in before]), (before, newp)
        for p, c in frozen.items():
            assert bytes(e.dfiles[p]) == c, f"{p} nach Fehler erneut beschrieben"
        assert body(newp) == keep and sget(e, "bdone") == sget(e, "blen") and chr(sget(e, "fl_st")) == "X"
        shoot(e, 16, 12)                                        # Automatik bleibt aus; [Firmware Info] haengt an die neue an
        rest(e)
        run(6)
        assert bytes(e.dfiles[newp]).decode("latin-1").count(" W ") == 1
        more = buf_text(e, sget(e, "bdone"))
        e.fwi()
        assert body(newp) == keep + more and e.created[-1] == newp
        check_pre()
        n += 1
    # --- 6) [Firmware Info]: schreibt den Rest in dieselbe Datei (ohne Aufnahme, ohne LV), ohne Daten kein Datei-API;
    #        Karte fehlt/gesperrt -> Status M/P; Sperre der Task gehalten -> nur vormerken, die Task schreibt
    start()
    e.fwi()
    assert e.created == [FN % 1] and body(FN % 1) == buf_text(e) and " W N0F Z0 " in bytes(e.dfiles[FN % 1]).decode("latin-1")
    e.fslog = []
    e.fwi()
    assert not e.fslog, "Firmware Info ohne neue Daten"
    stream = buf_text(e)
    shoot(e, 16, 12)
    stream += buf_text(e)
    run(4)
    assert body(FN % 1) == stream and e.created == [FN % 1], "Task haengt an die Datei von [Firmware Info] an"
    tick(e, 12)
    stream += buf_text(e)
    e.fwi()
    assert body(FN % 1) == stream and len(e.created) == 1
    for cond, st in (("ready", "M"), ("mount", "M"), ("wrok", "P")):
        start()
        if cond == "mount":
            e.wr32(e.ARR + 4, 0)
        else:
            setattr(e, cond, 0)
        e.fwi()
        assert not fs_ops(e) and chr(sget(e, "wr_st")) == st
        n += 1
    start()
    sset(e, "lk_t", 1)
    e.fwi()
    assert not fs_ops(e) and sget(e, "fl_req") == 1 and chr(sget(e, "wr_st")) == "L" and sget(e, "lk_g") == 0
    sset(e, "lk_t", 0)
    stream = buf_text(e)
    run(2)
    assert e.created == [FN % 1] and body(FN % 1) == stream and sget(e, "fl_req") == 0 and sget(e, "lk_t") == 0
    for cfg, p2 in (({}, 0x1F), ({"DIAG": 0}, 0)):
        e.reset(cfg=cfg)
        e.p2 = p2
        tick(e, 12)
        e.fwi()
        assert not e.fslog and not e.dfiles
    n += 4
    # Registervertrag HFWI gegen das Image 2.30 (Zufallsregister nach dem Original, alle Faelle)
    e0 = Base230(s230)
    rnd = random.Random(2322)
    for case in ("off", "empty", "write", "fail", "lock"):
        for _ in range(3):
            after = {f"r{i}": rnd.getrandbits(32) for i in (0, 1, 2, 3, 12)}
            cp = rnd.getrandbits(5) << 27
            outs = []
            for em in (e0, e):
                em.reset(cfg={"DIAG": 0 if case == "off" else 1})
                tick(em, 1 if case == "empty" else 14)
                if em is e and em.state():
                    if case == "empty":
                        sset(em, "blen", 0)
                    if case == "lock":
                        sset(em, "lk_t", 1)
                em.fail = {"write"} if case == "fail" else set()
                em.w("cpsr", (em.r("cpsr") & 0x07FFFFFF) | cp)
                got = em.fwi(regs_after={**after, "cpsr": (em.r("cpsr") & 0x07FFFFFF) | cp})
                outs.append({k: got[k] for k in ("r0", "r1", "r2", "r3", "r12")} | {"f": got["cpsr"] >> 27})
            assert outs[0] == outs[1] and outs[1]["r0"] == after["r0"], (case, outs)
            n += 1
    # --- 7) Erzeuger laeuft waehrend des Schreibens weiter (GUI verdraengt die Task): kein Verlust, keine Dopplung
    start()
    shoot(e, 16, 12)
    rest(e)
    stream = buf_text(e)
    extra = []

    def gui(em):                                                # wie buf_put: Bytes anhaengen, blen zuletzt
        if len(extra) < 3:
            t = f"{em.now:08d} X eingeschoben {len(extra)}\r\n".encode()
            bl = sget(em, "blen")
            em.uc.mem_write(BUF_AREA + bl, t)
            sset(em, "blen", bl + len(t))
            extra.append(t.decode())
    e.on_write = gui
    run(2)
    e.on_write = None
    assert body(FN % 1) == stream and sget(e, "bdone") == len(stream) and sget(e, "blen") == len(stream) + sum(map(len, extra))
    e.shots += 1
    tick(e)
    tail = buf_text(e, len(stream))
    rest(e)
    tail = buf_text(e, len(stream))
    run(12)
    assert body(FN % 1) == stream + tail and "".join(extra) in tail
    n += 1
    # Erzeuger setzt zwischen dem Lesen von bgen und den Grenzen zurueck -> Verbraucher bricht ab (Generation), spaeter alles
    start()
    shoot(e, 16, 12)
    rest(e)
    e.fwi()
    assert sget(e, "bdone") == sget(e, "blen")
    size1 = len(e.dfiles[FN % 1])
    shoot(e, 16, 12)                                            # setzt zurueck (Generation 1) und fuellt neu
    rest(e)
    assert sget(e, "bgen") == 1
    st = xa(e)
    from unicorn import UC_HOOK_MEM_READ
    fired = []

    def reset_now(uc, access, a, size, value, _):               # beim Lesen von bdone in fl_write: Reset + neue Zeile
        if not fired and sget(e, "lk_t") == 1:
            fired.append(1)
            t = b"00000001 X nach Reset\r\n"
            uc.mem_write(BUF_AREA, t)
            uc.mem_write(st + XOFF["bgen"], struct.pack("<I", 2))
            uc.mem_write(e.state() + OFF["blen"], struct.pack("<I", len(t)))
            uc.mem_write(st + XOFF["bdone"], struct.pack("<I", 0))
    hk = e.uc.hook_add(UC_HOOK_MEM_READ, reset_now, begin=st + XOFF["bdone"], end=st + XOFF["bdone"] + 3)
    e.fslog = []
    run(1)
    e.uc.hook_del(hk)
    assert fired and not fs_ops(e) and len(e.dfiles[FN % 1]) == size1 and sget(e, "lk_t") == 0, "Generation nicht erkannt"
    run(1)
    assert body(FN % 1).endswith("00000001 X nach Reset\r\n")
    n += 1
    # --- 8) Nummern: 1..39 belegt -> 40; alles belegt -> V ohne Anlegen; zu grosse Buchfuehrung -> seek auf EOF geklemmt
    start(exist=range(1, 40))
    shoot(e, 16, 12)
    rest(e)
    run(2)
    assert e.created == [FN % 40]
    check_pre()
    sset(e, "fl_size", sget(e, "fl_size") + 5000)
    size1 = len(e.dfiles[FN % 40])
    shoot(e, 16, 12)
    rest(e)
    run(2)
    assert ("seek", size1 + 5000, 0) in e.fslog and len(e.dfiles[FN % 40]) > size1, "Anhaengen am Dateiende"
    start(exist=range(1, 10000))
    shoot(e, 16, 12)
    rest(e)
    run(3)
    assert not e.created and chr(sget(e, "fl_st")) == "V" and len([x for x in e.fslog if x[0] == "open"]) < 40
    nops = len(e.fslog)
    run(5)
    e.fwi()
    assert len(e.fslog) == nops
    check_pre()
    start()
    shoot(e, 16, 12)
    rest(e)
    sset(e, "fl_bytes", FL_MAX - 100)
    run(2)
    assert chr(sget(e, "fl_st")) == "V" and e.created
    n += 4
    # --- 9) nach LV-Ende 20 s lang kein Schreiben (review_lvlog H1), Rest beim naechsten LV
    start()
    shoot(e, 16, 12)
    run(20, tick_=False)
    assert not fs_ops(e) and sget(e, "fl_def", 4) >= 15
    run(2)
    assert e.created == [FN % 1]
    n += 1
    assert stk <= 480, stk
    return f"Flush: {n} Szenarien (Datei = Kopf + W-Zeile + Pufferstrom bytegenau ueber mehrere Flushes, erste freie Nummer, " \
           f"open(1)-Proben/open(0) nur auf nicht vorhandene, open(2)+seek(Groesse) nur auf die eigene, vorhandene Dateien " \
           f"unveraendert, ohne Aufnahme nie, ohne Satz erst nach 10 s, Serie ein Flush nach Serienende, 12 Gates, 7 " \
           f"Fehlerpfade -> X ohne weiteres Datei-API + Puffererhalt + neue Datei per [Firmware Info], Versuchssperre beide " \
           f"Richtungen, HFWI-Register == 2.30 (15 Laeufe), Erzeuger waehrend des Schreibens, Generationswechsel, 9999 voll, " \
           f"seek auf EOF geklemmt, Groessengrenze, kein Schreiben nach LV-Ende); Task-Stack eigene Frames {stk} B"


def selftest_stack(img):
    import numpy as np
    e = Emu(img)
    lv = L.LvWorld(e)
    e.reset(cfg={"DIAG": 1, "LVPROF": 1, "LVWARN": 1, "LVFOCUS": 1, "LICHTER": 1}, scfg={"AISO_STD": "1.5XF"})
    lv.W, lv.H, lv.S, lv.BH = 2000, 570, 2016, 570
    lv.install(np.random.default_rng(1).integers(0, 256, size=(570, 2000), dtype=np.uint8))
    SW.lvset(e, prof=1)
    e.items[4] = 90
    w = 0
    for _ in range(6):
        ref = None
        th = ae_world(e, 32, 32, rgrid(1024, 0, 3300), rgrid(1024), rgrid(1024), rgrid(1024), rgrid(1024), rgrid(1024))
        wa = e.ae(0, th, 2300)[2]
        w = max(w, tick(e, 3))
        e.shots += 1
        shot, _, _, _ = sti_world(e, 32, 32, [rgrid(1024)] * 5, cnt=e.shots)
        ws = run_sti(e, shot, {}, 0)[2]
        w = max(w, tick(e, 2))
    e.lvf()
    wl = e.SP0 - e.minsp
    e.fwi()
    wf = e.SP0 - e.minsp
    assert wa <= 160 and ws <= 128 and w <= 480 and wf <= 480, (wa, ws, w, wf)
    return f"Stack (eigene Frames ab Hookstelle): AE {wa} B, StoreImage-Hook {ws} B, HPER {w} B (alle Schalter + DIAG + Dumps), " \
           f"HLVF8 {wl} B inkl. FUN_0230cd88-Frame, Firmware Info {wf} B (Flush-Task siehe Flush); tiefster Firmware-Aufruf " \
           f"{max(e.depth.values())} B"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--quick", action="store_true")
    ap.add_argument("--entries", action="store_true")
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--only", default="", help="nur diese Selbsttests (Komma-Liste: fw,audit,same230,sti,snap,dump,task,"
                                               "flush,stack,reuse); ohne Angabe alle")
    a = ap.parse_args()
    code, sym = build()
    res = entries(code)
    if a.entries:
        for k, (addr, orig, new, desc) in res.items():
            o = f'b"\\xff"*{len(orig)}' if orig == b"\xff" * len(orig) and len(orig) > 1 else \
                (f'bytes.fromhex("{orig.hex()}")' if len(orig) > 4 else repr(orig))
            nb = f'bytes.fromhex("{new.hex()}")' if len(new) > 4 else repr(new)
            dq = desc.replace("\\", "\\\\")
            print(f'    "{k}": (0x{addr:08X}, {o}, {nb},\n             "{dq}"),')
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
    offsets()
    L.Emu.sym = sym
    img = image232(res)
    s210, s230 = L.S210_PATH.read_bytes(), S230_PATH.read_bytes()
    built = ROOT / "build/fwdc230b_dec_s232.bin"
    if built.exists():
        bd = built.read_bytes()
        diff = [i for i in range(0, 0x01000000, 4) if bd[i:i + 4] != img[i:i + 4]]
        assert [ROM + i for i in diff] in ([], [0x020001F0]), [hex(ROM + i) for i in diff[:8]]
        print("Image: Emulator-Image == build/fwdc230b_dec_s232.bin (ausser Ausgleichswort 0x020001F0)")
    tests = (("fw", lambda: selftest_fw(res, img)), ("audit", lambda: selftest_audit(code, sym)),
             ("same230", lambda: selftest_same230(img, s230)), ("sti", lambda: selftest_sti(img, s230, a.quick)),
             ("snap", lambda: selftest_snap(img, a.quick)), ("dump", lambda: selftest_dump(img, a.quick)),
             ("task", lambda: selftest_task(img)), ("flush", lambda: selftest_flush(img, s230, a.quick)),
             ("stack", lambda: selftest_stack(img)), ("reuse", lambda: selftest_reuse(img, s210, a.quick)))
    only = set(filter(None, a.only.split(",")))
    assert only <= {k for k, _ in tests}, only
    for k, f in tests:
        if not only or k in only:
            print(f(), flush=True)
    print(f"MLVO: {len(code)} B @0x{LV_ADDR:08X} (Slot {LV_SLOT:#x}, Code bis {sym['__lvd_code_end']:#x}), Zustand "
          f"{OFF['size']} B wie 2.30 + lvd_ext {XOFF['size']} B hinter dem Puffer {BUF_SIZE // 1024} KiB (nur DIAG); Selbsttests 2.32 " + ("OK" if not only else f"TEILLAUF {sorted(only)}"))
    return 0 if not only else 2


if __name__ == "__main__":
    raise SystemExit(main())
