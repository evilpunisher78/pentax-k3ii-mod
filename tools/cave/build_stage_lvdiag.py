#!/usr/bin/env python3
"""
build_stage_lvdiag.py — Stufe 2.20 "lvdiag" (Diagnose-Anzeige im LV, kein Datei-IO), Basis 2.10, Rueckweg 2.21.
Notiz: notes/stage_lvdiag.md, Bauplan notes/feas_lv_meter_ettr.md A-D. Quelle tools/mod/mod_lvdiag.c + .ld.
Image 2.20 = s210 mit HLVF3 statt HLVF2 + MLVI + HPER + HETA + HETB + Version 2.20; 13r221 = Stufe 13 mit Version 2.21.

  MLVI   C-Blob 0x02B20000 (Slot 0x2000): Sprungtabelle +0 lvi_stub, +4 hper_stub, +8 heta_stub, +0xC hetb_stub.
  HLVF3  0x0230CDDC (FUN_0230cd88): beq 0x0230cef4 -> beq MLVI+0 (DIAG == 0: weiter nach lvf_stub/C5C4 wie HLVF2).
  HPER   0x023186C4 (FUN_0231857c, LV-Periodik): ldr r0,[r4,#0x158] -> bl MLVI+4.
  HETA   0x024BF3F8 (FUN_024bf134 nach FUN_024d760c): mov r1,r0 -> bl MLVI+8.
  HETB   0x024BF9FC (FUN_024bf90c nach FUN_024d7cb4): movw r1,#0x6c68 -> bl MLVI+0xC.
  Schalter nur per MODCFG.INI: DIAG = 1..4 (Ansicht), DIAGEV = n (1/256 EV, +-768, positiv = heller).

  PYTHONPATH=build/pytools:build/pylib python3 tools/cave/build_stage_lvdiag.py [--quick|--entries|--check]
"""
import argparse, random, re, struct, sys, tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT / "tools/cave"))
sys.path.insert(0, str(ROOT / "tools"))
import build_stage12 as s12                     # noqa: E402
import build_stage_eye2 as e2                   # noqa: E402
import build_stage_hpdiag as H                  # noqa: E402
import build_stage_c5 as C5                     # noqa: E402

ROM = 0x02000000
M32 = 0xFFFFFFFF
DEC = (ROOT / "build/fwdc230b_dec.bin").read_bytes()
MOD_DIR = ROOT / "tools/mod"
S210_PATH = ROOT / "build/fwdc230b_dec_s210.bin"
LV_ADDR, LV_SLOT = 0x02B20000, 0x2000
CAVE_FLASH = (0x02AA0000, 0x02BA0000)          # notes/code_cave.md: Sektoren 0x55..0x5C, vom Updater geschrieben
CAVE_MINE = (0x02B20000, 0x02B40000)           # Session-Vergabe 2.20..2.29 (Autor)

HLVF_AT, HLVF_ORIG = 0x0230CDDC, bytes.fromhex("4400000a")          # beq 0x0230cef4
HPER_AT, HPER_ORIG = 0x023186C4, bytes.fromhex("580194e5")          # ldr r0,[r4,#0x158]
HETA_AT, HETA_ORIG = 0x024BF3F8, bytes.fromhex("0010a0e1")          # mov r1,r0
HETB_AT, HETB_ORIG = 0x024BF9FC, bytes.fromhex("681c06e3")          # movw r1,#0x6c68
LV_RET, DBG_TAIL, LVF_FN = 0x0230CEE4, 0x0230CEF4, 0x0230CD88

FW = dict(cfg_int=0x02AF2408, malloc=0x0270C56C, find=0x026D60E8, set_text=0x0270B4BC, set_get=0x02701EF4,
          lens_type=0x026F5038, lv_low=0x026F7214, otm=0x024C4768, dc_inval=0x0272C734, aeb_ctor=0x026EAD78,
          aeb_copy=0x026EAEBC, aeb_get=0x026EB180, aeb_dtor=0x026EB16C, lvf_stub=0x02AF0EEC, lv_ret=LV_RET)
LDNAME = dict(cfg_int="mod_cfg_int", malloc="fw_malloc", find="fw_find", set_text="fw_set_text", set_get="fw_set_get",
              lens_type="fw_lens_type", lv_low="fw_lv_low", otm="fw_get_otm", dc_inval="fw_dc_inval",
              aeb_ctor="fw_aeb_ctor", aeb_copy="fw_aeb_copy", aeb_get="fw_aeb_get", aeb_dtor="fw_aeb_dtor",
              lvf_stub="fw_lvf_stub", lv_ret="fw_lv_ret")
ANCHOR, MAGIC2, BLKPTR, BLK_MAGIC, LAYOUT = 0x40409518, 0x32444F4D, 0x18, 0x4746434D, 2
RES0, RES1 = 0x40, 0x44
LVD_MAGIC = 0x3144564C
ID_CB, ID_CC = 0x011020CB, 0x011020CC
LUPE_X, LUPE_Y, MGR_GUARD, MGR_LVS, LVS_VT = 0x404095C4, 0x404095C8, 0x4041D9E8, 0x4048471C, 0x02A5EAE4
LVCNT, GTIMER = 0x4041DB28 + 0x44, 0xF8100200
FONT_GET = 0x0297C4D0                           # vt+0xcc der Textklasse 0x02A622A0: ldr r0,=0x4040b114; ldr r0,[r0]
GLYPHS = "nnmm abc 0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ"
EV_MAX = 768
VERSIONS = {220: "2.10 + LV-Diagnose (MLVI/HLVF3/HPER/HETA/HETB, DIAG/DIAGEV aus MODCFG.INI, kein Datei-IO)",
            221: "Rollback 13r nach Stufe 2.20"}
DESC_MLVI = ("C-Blob 2.20 (zig, tools/mod/mod_lvdiag.c): LV-Diagnose nur Anzeige - Sprungtabelle +0 lvi_stub (HLVF3: DIAG "
             "aus INI, 0 -> bitgleich weiter nach lvf_stub/C5C4, sonst Zeilen cb/cc + Ruecksprung 0x0230cee4), +4 hper_stub "
             "(HPER: Tickzaehler, Werte ~1/s, Fokus-Kern bei DIAG=4, dann ldr r0,[r4,#0x158]), +8/+0xC heta/hetb_stub "
             "(AE: Schnappschuss + Mittel - DIAGEV, ohne Firmware-Aufrufe); Zustand per Malloc, Zeiger MODC2-Block res[0]")
DESC_HLVF3 = ("LV-Screen FUN_0230cd88: 'beq 0x0230cef4' (kein Debug-Modus) -> 'beq MLVI+0' (lvi_stub): DIAG == 0 -> b lvf_stub "
              "(C5C4, wie HLVF2) mit unveraenderten Registern; DIAG 1..4 -> Diagnosezeilen in 0x011020cb/0x011020cc, "
              "Lage ueber den Firmware-Zweizeilenpfad 0x0230cee4; ersetzt HLVF2")
DESC_HPER = ("LV-Periodik FUN_0231857c: 'ldr r0,[r4,#0x158]' -> 'bl MLVI+4' (hper_stub: DIAG != 0 Tickzaehler/Zeilen/Fokus-Kern, "
             "dann die Originalinstruktion; r1-r3/ip/Flags erhalten)")
DESC_HETA = ("AE voll FUN_024bf134 nach FUN_024d760c: 'mov r1,r0' -> 'bl MLVI+8' (heta_stub: r0 = Mittel - DIAGEV bei DIAG != 0, "
             "sonst unveraendert; Schnappschuss; dann mov r1,r0)")
DESC_HETB = ("AE Nachfuehrung FUN_024bf90c nach FUN_024d7cb4: 'movw r1,#0x6c68' -> 'bl MLVI+0xC' (hetb_stub: wie HETA, dann "
             "movw r1,#0x6c68)")

LVD_VENEER = """
    b     lvi_stub
    b     hper_stub
    b     heta_stub
    b     hetb_stub
lvi_stub:
    push  {{r0, r1, r2, r3, ip, lr}}
    mrs   r0, apsr
    push  {{r0, r1}}
    bl    {lvi_diag}
    cmp   r0, #0
    pop   {{r0, r1}}
    bne   on
    msr   apsr_nzcvq, r0
    pop   {{r0, r1, r2, r3, ip, lr}}
    b     {lvf_stub}
on:
    pop   {{r0, r1, r2, r3, ip, lr}}
    mov   r0, r6
    mov   r1, r8
    mov   r2, r9
    bl    {lvi_text}
    and   r1, r0, #1
    str   r1, [sp, #0x28]
    ubfx  r5, r0, #1, #1
    ubfx  r7, r0, #2, #1
    mov   r11, r7
    mvn   r1, #95
    rsb   r2, r7, #0
    and   r4, r1, r2
    mov   r10, r4
    b     {lv_ret}
hper_stub:
    push  {{r0, r1, r2, r3, ip, lr}}
    mrs   r1, apsr
    push  {{r1, r2}}
    mov   r0, r4
    bl    {lvd_per}
    pop   {{r1, r2}}
    msr   apsr_nzcvq, r1
    pop   {{r0, r1, r2, r3, ip, lr}}
    ldr   r0, [r4, #0x158]
    bx    lr
heta_stub:
    push  {{r4, r5, r6, lr}}
    mrs   r5, apsr
    mov   r1, r0
    mov   r0, r4
    mov   r2, #0
    bl    {lvd_ae}
    msr   apsr_nzcvq, r5
    pop   {{r4, r5, r6, lr}}
    mov   r1, r0
    bx    lr
hetb_stub:
    push  {{r4, r5, r6, lr}}
    mrs   r5, apsr
    mov   r1, r0
    mov   r0, r4
    mov   r2, #1
    bl    {lvd_ae}
    msr   apsr_nzcvq, r5
    pop   {{r4, r5, r6, lr}}
    movw  r1, #0x6c68
    bx    lr
"""


# ===========================================================================
# Bau
# ===========================================================================
def build():
    v = e2.zig("version", capture=True).stdout.strip()
    assert v == e2.ZIG_VERSION, f"zig {v} != {e2.ZIG_VERSION}"
    elf = Path(tempfile.mkdtemp()) / "mlvi.elf"
    e2.zig("cc", *e2.CFLAGS, "-Os", "-g", "-I", str(MOD_DIR), str(MOD_DIR / "mod_lvdiag.c"), "-o", str(elf), "-T",
           str(MOD_DIR / "mod_lvdiag.ld"), "-Wl,--gc-sections", "-Wl,--entry=lvd_entry", capture=True)
    code, sym = H._text(elf.read_bytes(), LV_ADDR)
    assert sym["lvd_entry"] == LV_ADDR and len(code) <= LV_SLOT and len(code) % 4 == 0, (hex(sym["lvd_entry"]), len(code))
    return code, sym


def b_insn(frm, to, cond=0xE, link=False):
    off = (to - frm - 8) >> 2
    return struct.pack("<I", (cond << 28) | (0x0B000000 if link else 0x0A000000) | (off & 0xFFFFFF))


def version_entries():
    out = {}
    for n, d in VERSIONS.items():
        mj, mn = divmod(n, 100)
        asc = f"{mj}.{mn:02d}".encode()
        out[f"VN{n}A"] = (0x0200011C, b"\x0c\x01", bytes([mn, mj]), f"Binaeres Versionsfeld KopieA: {asc.decode()} ({d})")
        out[f"VN{n}B"] = (0x0202001C, b"\x0c\x01", bytes([mn, mj]), f"Binaeres Versionsfeld KopieB: {asc.decode()}")
        out[f"V{n}A"] = (0x02000164, b"1.12", asc, f"ASCII KopieA: Menue 'Ver:{asc.decode()}'")
        out[f"V{n}B"] = (0x02020064, b"1.12", asc, f"ASCII KopieB: {asc.decode()}")
    return out


def entries(code):
    e = {"MLVI": (LV_ADDR, b"\xff" * len(code), code, DESC_MLVI),
         "HLVF3": (HLVF_AT, HLVF_ORIG, b_insn(HLVF_AT, LV_ADDR, cond=0x0), DESC_HLVF3),
         "HPER": (HPER_AT, HPER_ORIG, b_insn(HPER_AT, LV_ADDR + 4, link=True), DESC_HPER),
         "HETA": (HETA_AT, HETA_ORIG, b_insn(HETA_AT, LV_ADDR + 8, link=True), DESC_HETA),
         "HETB": (HETB_AT, HETB_ORIG, b_insn(HETB_AT, LV_ADDR + 12, link=True), DESC_HETB)}
    e.update(version_entries())
    return e


def image220(e):
    assert S210_PATH.exists(), "build/fwdc230b_dec_s210.bin fehlt: python3 tools/build_all.py --only 210"
    d = bytearray(S210_PATH.read_bytes())
    from apply_patch import PATCHES
    a, o, n, _ = PATCHES["HLVF2"]
    assert bytes(d[a - ROM:a - ROM + 4]) == n, "s210: HLVF2 fehlt"
    d[a - ROM:a - ROM + 4] = o                      # HLVF2 zurueck auf das Original, dann HLVF3
    for k in ("MLVI", "HLVF3", "HPER", "HETA", "HETB"):
        a, o, n, _ = e[k]
        assert bytes(d[a - ROM:a - ROM + len(o)]) == o, f"s210: {k} belegt"
        d[a - ROM:a - ROM + len(n)] = n
    for k in ("VN220A", "VN220B", "V220A", "V220B"):
        a, o, n, _ = e[k]
        assert bytes(d[a - ROM:a - ROM + len(n)]) in (bytes([10, 2]), b"2.10"), f"s210: {k}"
        d[a - ROM:a - ROM + len(n)] = n
    return bytes(d)


# ===========================================================================
# Firmware-Fakten
# ===========================================================================
def dis(a, n, d=DEC):
    return [f"{i.mnemonic} {i.op_str}" for i in s12.dis(d[a - ROM:a - ROM + n], a)]


def u32(a, d=DEC):
    return struct.unpack_from("<I", d, a - ROM)[0]


def regs_dead(start, stop, regs, flags=True):
    """Ab start (einschliesslich) bis vor stop (bl bzw. pop): regs werden nicht gelesen, bevor sie geschrieben sind;
    mit flags: keine bedingte Ausfuehrung / kein Flag-Leser bis zum ersten Flag-Setzer. Linearer Bereich, keine Spruenge."""
    from capstone import Cs, CS_ARCH_ARM, CS_MODE_ARM
    from capstone.arm import ARM_CC_AL
    md = Cs(CS_ARCH_ARM, CS_MODE_ARM)
    md.detail = True
    live, fl = set(regs), flags
    n = 0
    for i in md.disasm(DEC[start - ROM:stop - ROM], start):
        rd, wr_ = i.regs_access()
        rn = {i.reg_name(r) for r in rd}
        assert not (rn & live), (hex(i.address), i.mnemonic, i.op_str, rn & live)
        if fl:
            assert i.cc == ARM_CC_AL and i.mnemonic not in ("adc", "sbc", "rsc", "mrs") and not i.mnemonic.startswith(("adc", "sbc")), \
                (hex(i.address), i.mnemonic)
            if i.update_flags:
                fl = False
        assert not (i.mnemonic.startswith("b") and i.mnemonic not in ("bl", "bic", "bics")), (hex(i.address), i.mnemonic)
        live -= {i.reg_name(r) for r in wr_}
        n += 1
    assert n == (stop - start) // 4
    return n


def selftest_fw(e, img):
    # --- HLVF3: FUN_0230cd88 (Nicht-Debug-Zweig) und Ruecksprungstelle 0x0230cee4 ---
    f = dis(LVF_FN, 0x1CC)
    assert f[0] == "push {r4, r5, r6, r7, r8, sb, sl, fp, lr}" and f[1] == "mov r6, r0" and f[3] == "sub sp, sp, #0x2c", f[:4]
    assert u32(0x0230CD90 + 8 + 0x3F8) == ID_CB and u32(0x0230CD9C + 8 + 0x3F0) == ID_CC, "Feld-IDs cb/cc"
    assert f[4:14] == ["bl #0x26d60e8", "ldr r1, [pc, #0x3f0]", "mov r8, r0", "mov r0, r6", "bl #0x26d60e8", "mov sb, r0",
                       "mov r0, #0", "mov r7, r0", "mov r4, r0", "mov r5, r0"], f[4:14]
    assert f[14:21] == ["mov fp, r0", "mov sl, r0", "str r0, [sp, #0x28]", "mov r0, r6", "bl #0x26da5e4", "bl #0x26fceec",
                        "cmp r0, #0"], f[14:21]
    assert DEC[HLVF_AT - ROM:HLVF_AT - ROM + 4] == HLVF_ORIG and f[21] == "beq #0x230cef4"
    i = (LV_RET - LVF_FN) // 4
    assert f[i:i + 4] == ["cmp r5, #0", "subne r0, r4, #0x30", "movne r7, #1", "sxthne r4, r0"], f[i:i + 4]
    assert f[i + 4:i + 28] == [
        "ldr r0, [r8]", "mov r1, r7", "mov r2, r4", "ldr r3, [r0, #0x58]", "mov r0, r8", "blx r3", "ldr r0, [r8]",
        "ldr r1, [sp, #0x28]", "ldr r2, [r0, #0xc]", "mov r0, r8", "blx r2", "ldr r0, [sb]", "mov r2, sl", "mov r1, fp",
        "ldr r3, [r0, #0x58]", "mov r0, sb", "blx r3", "ldr r0, [sb]", "mov r1, r5", "ldr r2, [r0, #0xc]",
        "add sp, sp, #0x2c", "mov r0, sb", "pop {r4, r5, r6, r7, r8, sb, sl, fp, lr}", "bx r2"], f[i + 4:i + 28]
    # Debug-Zweig setzt fuer die zweite Zeile genau dieselben Register (Firmware-Vorbild fuer b2 "tief": r7/fp = 1)
    assert f[(0x0230CEBC - LVF_FN) // 4:(0x0230CEE4 - LVF_FN) // 4] == [
        "mov r7, #1", "mov r0, #6", "bl #0x270bb6c", "rsb r0, r0, #0", "mov fp, #1", "sxth r4, r0", "mov r0, #6",
        "bl #0x270bb6c", "rsb r0, r0, #0", "sxth sl, r0"]
    assert dis(0x026DA5E4, 8) == ["ldr r0, [r0, #0xb4]", "bx lr"], "FUN_026da5e4 = screen+0xb4"
    assert dis(0x026F7214, 0x18) == ["push {r4, lr}", "mov r1, #0x8d", "bl #0x26f1a50", "cmp r0, #1", "movne r0, #0",
                                     "pop {r4, pc}"], "FUN_026f7214 = Setting 0x8d == 1"
    assert dis(FW["find"], 0x28) == ["push {r4, r5, r6, lr}", "mov r5, r1", "add r0, r0, #0xc", "bl #0x26fef34",
                                     "movs r4, r0", "moveq r1, r5", "addeq r0, pc, #0x104", "bleq #0x27073ec",
                                     "mov r0, r4", "pop {r4, r5, r6, pc}"], "FUN_026d60e8 (Lookup, 0 + printf wenn fehlt)"
    # einziger Einsprung in FUN_0230cd88 ist der Tail-Call aus FUN_02314d68 (r0 = this, wie Periodik r4)
    assert dis(0x02314F38, 12) == ["mov r0, r5", "pop {r4, r5, r6, lr}", "b #0x230cd88"]
    # HLVF2 in s210 springt nach lvf_stub (C5C4) == fw_lvf_stub; lvf_stub erwartet r6/r8/[sp+0x28] wie hier
    from apply_patch import PATCHES
    s210 = S210_PATH.read_bytes()
    assert s12.branch_target(PATCHES["HLVF2"][2], HLVF_AT) == (FW["lvf_stub"], 0x0, False)
    assert PATCHES["HLVF2"][1] == HLVF_ORIG
    assert dis(FW["lvf_stub"], 0x28, s210) == ["mov r0, r6", "mov r1, r8", "bl #0x2af10e8", "cmp r0, #0",
                                              "movne r1, #1", "strne r1, [sp, #0x28]", "cmp r0, #2", "moveq r7, #1",
                                              "mvneq r4, #0x5f", "b #0x230cef4"], "lvf_stub (C5C4)"
    c5 = PATCHES["C5C4"]
    assert c5[0] <= FW["lvf_stub"] < c5[0] + len(c5[2])
    # --- Textfeld: FUN_0270b4bc, Font-Getter, Font-Vektor ---
    assert dis(FW["set_text"], 0x78)[:9] == ["push {r4, r5, r6, lr}", "mov r5, r0", "mov r4, r1", "add r0, r0, #0x20",
                                            "bl #0x2832554", "b #0x270b514", "ldr r0, [r5]", "ldr r1, [r0, #0xcc]",
                                            "mov r0, r5"], "FUN_0270b4bc"
    assert dis(FW["set_text"] + 0x24, 0x10) == ["blx r1", "bl #0x285a2d8", "ldrb r3, [r4]", "mov r1, r0"]
    assert dis(FW["set_text"] + 0x68, 0x10) == ["mov r0, r5", "pop {r4, r5, r6, lr}", "mov r1, #1", "b #0x270aa64"]
    assert dis(0x0270AA64, 8) == ["strb r1, [r0, #0x1c]", "bx lr"]
    assert dis(0x0285A2D8, 8) == ["ldr r0, [r0, #4]", "bx lr"], "Font-Tabelle = [font+4]"
    assert dis(0x0285A2E0, 0x18)[:2] == ["push {r3, lr}", "add r1, r0, #8"], "Ende = [font+8]"
    assert dis(FONT_GET, 12) == ["ldr r0, [pc, #4]", "ldr r0, [r0]", "bx lr"] and u32(FONT_GET + 12) == 0x4040B114
    assert DEC.count(struct.pack("<I", FONT_GET)) == 1 and u32(0x02A622A0 + 0xCC) == FONT_GET
    # --- HPER: Periodik FUN_0231857c ---
    p = dis(0x02318678, 0xBC)
    assert p[:2] == ["mov r0, r4", "bl #0x23184dc"] and p[2:4] == ["cmp r0, #0", "beq #0x23186c4"]
    assert p[(HPER_AT - 0x02318678) // 4] == "ldr r0, [r4, #0x158]" and DEC[HPER_AT - ROM:HPER_AT - ROM + 4] == HPER_ORIG
    assert p[(0x023186C0 - 0x02318678) // 4] == "bl #0x2314d68" and p[-1] == "pop {r2, r3, r4, r5, r6, pc}"
    assert dis(0x0231857C, 8) == ["push {r2, r3, r4, r5, r6, lr}", "mov r4, r0"]
    from capstone import Cs, CS_ARCH_ARM, CS_MODE_ARM
    md = Cs(CS_ARCH_ARM, CS_MODE_ARM)
    md.detail = True
    for ins in md.disasm(DEC[HPER_AT + 4 - ROM:0x02318734 - ROM], HPER_AT + 4):   # lr nach dem Hook tot (pop pc)
        rd, _ = ins.regs_access()
        assert "lr" not in {ins.reg_name(r) for r in rd}, hex(ins.address)
    assert u32(0x02A5A8FC) == 0x0231857C, "Periodik = LV-Screen vtable 0x02A5A844 Slot 0xB8"
    # --- HETA/HETB: Stellen, Registervertrag (r2/r3/ip/Flags tot bis zum naechsten bl) ---
    assert dis(0x024BF3F4, 8) == ["bl #0x24d760c", "mov r1, r0"] and DEC[HETA_AT - ROM:HETA_AT - ROM + 4] == HETA_ORIG
    assert dis(0x024BF9F8, 8) == ["bl #0x24d7cb4", "movw r1, #0x6c68"] and DEC[HETB_AT - ROM:HETB_AT - ROM + 4] == HETB_ORIG
    na = regs_dead(HETA_AT + 4, 0x024BF414, ("r2", "r3", "ip"))
    nb = regs_dead(HETB_AT + 4, 0x024BFA10, ("r2", "r3", "ip"))
    assert dis(0x024BF414, 4) == ["bl #0x24d8154"] and dis(0x024BFA10, 4) == ["bl #0x24bd5e4"]
    assert dis(0x024BF3FC, 12) == ["movw r0, #0x6c68", "add r7, r4, r0", "str r1, [r7]"], "Mittel -> this+0x6c68"
    assert dis(0x024BFA00, 8) == ["mov r2, r0", "str r0, [r4, r1]"]
    assert dis(0x024BF134, 0x10)[0] == "push {r0, r1, r2, r3, r4, r5, r6, r7, r8, sb, sl, fp, lr}"
    assert dis(0x024BF90C, 0x10)[:2] == ["push {r1, r2, r3, r4, r5, r6, r7, lr}", "mov r4, r0"]
    # this+8 = cfg ([cfg+4] = Rasterobjekt W/H), this+0xc = Mess-Konfig ([+4] Messmodus, [+0x184] Byte)
    assert dis(0x024BF3E0, 0x18) == ["str r2, [sp]", "str r1, [sp, #4]", "add r1, r4, #8", "ldm r0, {r0, r3}",
                                     "ldm r1, {r1, r2}", "bl #0x24d760c"]
    assert dis(0x024BF9E8, 0x14) == ["str r1, [sp, #4]", "add r1, r4, #8", "ldm r0, {r0, r3}", "ldm r1, {r1, r2}",
                                     "bl #0x24d7cb4"]
    d7 = dis(0x024D760C, 0x3C)
    assert d7[2:12] == ["sub sp, sp, #0x104", "mov r0, r1", "add r1, sp, #0x120", "ldm r1, {r5, r6, r7}",
                        "stm r4, {r0, r2, r3, r5, r6, r7}", "bl #0x24e1780", "bl #0x2538174", "mov r7, r0", "ldr r0, [r4]",
                        "bl #0x24e1780"], d7
    assert dis(0x024D7A1C, 8) == ["ldr r0, [r4, #4]", "bl #0x24e36f8"]
    assert dis(0x024E1780, 8) == ["ldr r0, [r0, #4]", "bx lr"] and dis(0x024E36F8, 8) == ["ldr r0, [r0, #4]", "bx lr"]
    assert dis(0x02538174, 16) == ["ldrh r0, [r0]", "bx lr", "ldrh r0, [r0, #2]", "bx lr"]
    assert dis(0x024E373C, 8) == ["ldrb r0, [r0, #0x184]", "bx lr"]
    assert dis(0x024BD860, 8) == ["ldr r0, [r4, #0xc]", "bl #0x24e373c"], "cfg+0x184 = [this+0xc]+0x184"
    assert dis(0x024BE580, 0x18)[4] == "ldr r1, [r4, #0x3c]"
    # --- Items wie FUN_026f968c (AE-Block cam+0x30, Kopie 0x34 B, Lock-Argument 0), Aufrufer uebergibt [screen+0xb4] ---
    q = dis(0x026F9708, 0x30)
    assert q == ["mov r0, sp", "bl #0x26ead78", "ldr r0, [r5, #0x30]", "mov r2, #0", "mov r1, sp", "bl #0x26eaebc",
                 "mov r1, #4", "mov r0, sp", "bl #0x26eb180", "and r4, r0, #0xff", "mov r0, sp", "bl #0x26eb16c"], q
    assert dis(0x02313C9C, 0x20)[:2] == ["mov r0, r4", "bl #0x26da5e4"] and dis(0x02313CB8, 4) == ["bl #0x26f968c"]
    assert dis(0x026EAD78, 0x40)[-1] == "pop {r4, pc}" and "cmp r1, #0x30" in dis(0x026EAD78, 0x40), "ctor 0x34 B"
    assert dis(FW["aeb_dtor"], 4) == ["b #0x2520500"]
    assert dis(FW["aeb_get"], 0x14)[:4] == ["cmp r1, #0x2f", "mov r2, r0", "mov r0, #0", "bxge lr"]
    assert dis(FW["set_get"] - 0x02701EF4 + 0x026F1A50, 12) == ["ldr r0, [r0, #0xc]", "mov r2, #0xff", "b #0x2701ef4"]
    # --- Cave, Hooks frei, keine Ueberlappung ---
    assert CAVE_FLASH[0] <= CAVE_MINE[0] and CAVE_MINE[1] <= CAVE_FLASH[1]
    assert LV_ADDR >= CAVE_MINE[0] and LV_ADDR + LV_SLOT <= CAVE_MINE[1]
    assert DEC[CAVE_MINE[0] - ROM:CAVE_MINE[1] - ROM] == b"\xff" * (CAVE_MINE[1] - CAVE_MINE[0]), "Cave im Basis-Image belegt"
    assert s210[CAVE_MINE[0] - ROM:CAVE_MINE[1] - ROM] == b"\xff" * (CAVE_MINE[1] - CAVE_MINE[0]), "Cave in s210 belegt"
    mine = ("MLVI", "HLVF3", "HPER", "HETA", "HETB")
    succ_pairs = (("MLVI", "MLVJ"), ("HLVF3", "HLVF4"), ("HPER", "HPER2"), ("HETA", "HETA2"), ("HETB", "HETB2"),
                  ("MLVI", "MLVK"), ("HPER", "HPER3"), ("HETA", "HETA3"), ("HETB", "HETB3"))   # Nachfolger 2.22/2.24
    succ = tuple(nn for _, nn in succ_pairs)
    from apply_patch import EXCLUSIVE
    for o, nn in succ_pairs:
        assert nn not in PATCHES or any({o, nn} <= g for g in EXCLUSIVE), (o, nn)
    for k, (a, _, n, _) in PATCHES.items():
        if k in mine or k in succ or k in e:
            continue
        assert a + len(n) <= CAVE_MINE[0] or CAVE_MINE[1] <= a, f"{k} im Cave 0x02B20000.."
        for h in (HPER_AT, HETA_AT, HETB_AT):
            assert a + len(n) <= h or h + 4 <= a, f"Hook {h:#x} von {k} belegt"
        if k not in ("HLVF", "HLVF2"):
            assert a + len(n) <= HLVF_AT or HLVF_AT + 4 <= a, f"HLVF-Stelle von {k} belegt"
    # --- MODC2: Getter +8, res[0..7] frei (MALBL nutzt res[8..15]) ---
    import build_stage_cfg as CFG
    assert (CFG.ANCHOR, CFG.MAGIC, CFG.BLKPTR, CFG.BLK_MAGIC, CFG.LAYOUT) == (ANCHOR, MAGIC2, BLKPTR, BLK_MAGIC, LAYOUT)
    assert CFG.O["log_probes"] + 4 == RES0
    mc = (MOD_DIR / "mod_cfgd.c").read_text()
    assert re.search(r'"    b     mod_boot_load\\n"\s*"    b     mod_log\\n"\s*"    b     mod_cfg_int\\n"', mc)
    assert "for (uint32_t i = 0; i < MOD_BLK_SIZE; i += 4)\n            WR32(q + i, 0);" in mc, "Block genullt"
    for fn in ("mod_cfgd.c", "mod_boot2.c", "mod_aiso.c", "mod_lens.c", "mod_lens.h", "mod_aiso_rule.h"):
        t = (MOD_DIR / fn).read_text()
        assert not re.search(r"\bres\b", t.replace("res[16]", "")), f"{fn} benutzt mod_blk.res"
    al = (MOD_DIR / "mod_aisolbl.c").read_text()
    assert "#define MALBL_OFF    (0x40u + 8u * 4u)" in al and "res[0" not in al, "MALBL nur res[8..15]"
    assert PATCHES["MODC2"][0] == 0x02AF2400 and s12.branch_target(PATCHES["MODC2"][2][8:12], 0x02AF2408)[0] > 0x02AF2408
    # fd3/eye2-Konstanten (lvs, Ring, LV-Zaehler) wie hier
    fg = (ROOT / "tools/fd3/fd3_glue.c").read_text()
    for pat in (r"#define LVCNT\s+\(0x4041DB28u \+ 0x44u\)", r"#define MGR_GUARD 0x4041D9E8u", r"#define MGR_LVS\s+0x4048471Cu",
                r"#define LVS_VT\s+0x02A5EAE4u", r"RD32\(lvs \+ 0x94e0u\)", r"RD32\(lvs \+ 0x9b10u\)", r"lvs \+ 0x9b00u \+ 4u \* i0",
                r"RD8\(lvs \+ 0x9d7cu\)", r"RD16\(lvs \+ 0xd262u\)", r"RD32\(lvs \+ 0x9ba4u\)", r"RD16\(lvs \+ 0x94eeu\) > 1"):
        assert re.search(pat, fg), pat
    # Linker == FW
    ld = (MOD_DIR / "mod_lvdiag.ld").read_text()
    for k, nm in LDNAME.items():
        assert int(re.search(rf"\b{nm}\s*=\s*(0x[0-9A-Fa-f]+)", ld).group(1), 16) == FW[k], k
    assert img[LV_ADDR - ROM:LV_ADDR - ROM + len(e["MLVI"][2])] == e["MLVI"][2]
    return (f"Firmware: FUN_0230cd88 (IDs cb/cc, Hook, 0x0230cee4-Vertrag, Debug-Vorbild), lvf_stub C5C4 {FW['lvf_stub']:#x}, "
            f"FUN_0270b4bc/Font-Getter/Vektor, Periodik + HPER (lr tot), HETA/HETB ({na}/{nb} Befehle bis bl: r2/r3/ip/Flags "
            f"tot), AE-Objekt this+8/+0xc, Getter 0x184/+4/W/H, FUN_026f968c-Muster, Cave {CAVE_MINE[0]:#x}..{CAVE_MINE[1]:#x} "
            f"frei in Basis und s210 (im Flash-Bereich), Hooks frei, MODC2 res[0..7] frei, .ld == FW")


def selftest_audit(code, sym):
    """Wie build_stage_hpdiag.audit, aber genau ein indirekter Aufruf (blx in txt_set, Font-Getter wie FUN_0270b4bc)."""
    from capstone import Cs, CS_ARCH_ARM, CS_MODE_ARM
    md = Cs(CS_ARCH_ARM, CS_MODE_ARM)
    cend = sym["__lvd_code_end"]
    src = LVD_VENEER.format(lvi_diag=f"{sym['lvi_diag']:#x}", lvi_text=f"{sym['lvi_text']:#x}", lvd_per=f"{sym['lvd_per']:#x}",
                            lvd_ae=f"{sym['lvd_ae']:#x}", lvf_stub=f"{FW['lvf_stub']:#x}", lv_ret=f"{LV_RET:#x}")
    exp = s12.asm(src, LV_ADDR)
    ven_end = LV_ADDR + len(exp)
    names = sorted((v, k) for k, v in sym.items() if LV_ADDR <= v < cend and not k.startswith("$") and k not in ("lvd_entry",))
    txt_lo = sym["txt_set"]
    txt_hi = min(v for v, k in names if v > txt_lo)
    n, ext, blx, a = 0, set(), [], LV_ADDR
    for i in md.disasm(code[:cend - LV_ADDR], LV_ADDR):
        a = i.address + i.size
        n += 1
        m, op = i.mnemonic, i.op_str
        bad = ("udiv", "sdiv", "svc", "mrc", "mcr", "ldrex", "strex", "cps", "tbb", "tbh", "bkpt", "smc", "wfi")
        assert not (m in bad or m.startswith("v")), f"verboten {i.address:#x} {m}"
        if m in ("mrs", "msr"):
            assert i.address < ven_end and "apsr" in op, f"{m} {i.address:#x}"
        if m.startswith("blx") or (m.startswith("bx") and op != "lr"):
            assert m == "blx" and txt_lo <= i.address < txt_hi, f"indirekt {i.address:#x} {m} {op}"
            blx.append(i.address)
        assert not (m.startswith(("ldr", "mov", "add", "sub", "ldm", "and", "orr", "eor", "rsb")) and op.startswith("pc")), \
            f"pc-Ziel {i.address:#x} {m} {op}"
        if m.startswith("pop") or m.startswith("ldm"):
            assert "pc" not in op or m.startswith("pop"), f"{i.address:#x} {m} {op}"
        if m in ("b", "bl") or (m.startswith("b") and len(m) <= 4 and op.startswith("#")):
            tgt = int(op[1:], 16)
            if not LV_ADDR <= tgt < cend:
                ext.add(tgt)
    assert a == cend, f"Disassembly bricht ab bei {a:#x}"
    allowed = set(FW.values())
    assert ext == allowed, ([hex(x) for x in sorted(ext - allowed)], [hex(x) for x in sorted(allowed - ext)])
    assert len(blx) == 1, blx
    # Huellen bytegenau (danach beginnt C-Code: kein Funktionssymbol innerhalb der Huellen)
    assert code[:len(exp)] == exp, "Huellen != LVD_VENEER"
    assert all(not LV_ADDR + 0x10 <= v < ven_end for v, k in names if k not in ("lvi_stub", "hper_stub", "heta_stub", "hetb_stub"))
    for k, nm in enumerate(("lvi_stub", "hper_stub", "heta_stub", "hetb_stub")):
        assert s12.branch_target(code[4 * k:4 * k + 4], LV_ADDR + 4 * k)[0] == sym[nm]
    lit = code[cend - LV_ADDR:]
    return (f"Audit: {n} Befehle bis {cend:#x}, Konstanten {len(lit)} B, ein blx (txt_set {blx[0]:#x}), externe Ziele genau "
            f"{len(allowed)}, Huellen == LVD_VENEER ({len(exp)} B)")


# ===========================================================================
# Emulator
# ===========================================================================
STUB_BASE = 0x02FF0000                          # Stub-/vtable-Bereich im ROM-Fenster (Image dort 0xFF)
V58, VC, VFONT, RET = STUB_BASE + 0x100, STUB_BASE + 0x104, STUB_BASE + 0x108, STUB_BASE + 0x1F0
VT = STUB_BASE + 0x400                           # Widget-vtable (+0x58, +0xc, +0xcc)


class Emu:
    SP0 = 0x40F0F000
    SCR, CAM, STORE, AESRC, CB, CC, FONT = 0x40500000, 0x40501000, 0x40501400, 0x40501800, 0x40502000, 0x40502100, 0x40503000
    GL = 0x40504000                               # Glyph-Objekte
    VEC = 0x40508000                              # Glyph-Vektoren der Widgets
    AE, BLK, HEAP, LVS, RING = 0x40600000, 0x40700000, 0x40900000, 0x40A00000, 0x41000000

    def __init__(self, img, blk_bytes=None):
        from unicorn import Uc, UC_ARCH_ARM, UC_MODE_ARM, UC_HOOK_CODE, UC_HOOK_MEM_WRITE
        from unicorn import arm_const as A
        self.A = A
        uc = self.uc = Uc(UC_ARCH_ARM, UC_MODE_ARM)
        uc.mem_map(ROM, 0x01000000)
        uc.mem_write(ROM, img[:0x01000000])
        for a, n in ((0x40400000, 0x100000), (0x40500000, 0x10000), (self.AE, 0x10000), (self.BLK, 0x10000),
                     (self.HEAP, 0x10000), (self.LVS, 0x10000), (self.RING, 0x00800000), (0x40F00000, 0x10000)):
            uc.mem_map(a, n)
        self.gt, self.gt_step = 0x10000000, 0
        uc.mmio_map(0xF8100000, 0x1000, self._mmio_rd, None, lambda *a: None, None)
        self.real_cfg = blk_bytes is not None
        stubs = {v: k for k, v in FW.items() if k not in ("lvf_stub", "lv_ret") and not (self.real_cfg and k == "cfg_int")}
        stubs.update({V58: "v58", VC: "vc", VFONT: "vfont", 0x026FCEEC: "debug"})
        for a in stubs:
            uc.mem_write(a, bytes.fromhex("1eff2fe1"))
            uc.hook_add(UC_HOOK_CODE, self._stub, begin=a, end=a)
        self.stubs = stubs
        uc.mem_write(RET, bytes.fromhex("feffffea"))
        uc.mem_write(VT, b"\0" * 0x100)
        for off, a in ((0x58, V58), (0xC, VC), (0xCC, VFONT)):
            uc.mem_write(VT + off, struct.pack("<I", a))
        uc.hook_add(UC_HOOK_CODE, self._sp, begin=LV_ADDR, end=LV_ADDR + LV_SLOT)
        uc.hook_add(UC_HOOK_MEM_WRITE, self._wr)
        self.blk_bytes = blk_bytes
        self.ae_apsr, self.apsr_checks = 0, 0
        self.reset()

    # --- Speicher / Register ---
    def rd(self, a, n):
        return bytes(self.uc.mem_read(a, n))

    def rd32(self, a):
        return struct.unpack("<I", self.rd(a, 4))[0]

    def wr32(self, a, v):
        self.uc.mem_write(a, struct.pack("<I", v & M32))

    def wr16(self, a, v):
        self.uc.mem_write(a, struct.pack("<H", v & 0xFFFF))

    def wr8(self, a, v):
        self.uc.mem_write(a, bytes([v & 0xFF]))

    def r(self, n):
        return self.uc.reg_read(getattr(self.A, f"UC_ARM_REG_{n.upper()}"))

    def w(self, n, v):
        self.uc.reg_write(getattr(self.A, f"UC_ARM_REG_{n.upper()}"), v & M32)

    def _mmio_rd(self, uc, off, size, _):
        if off == 0x200:
            v = self.gt
            self.gt = (self.gt + self.gt_step) & M32
            self.gt_reads += 1
            return v
        return 0

    def _sp(self, uc, a, size, _):
        self.minsp = min(self.minsp, self.r("sp"))

    def _wr(self, uc, access, a, size, value, _):
        if self.watch and not (0x40F00000 <= a < 0x40F10000):
            self.writes.append((a, size, value))

    # --- Welt ---
    def reset(self, cfg=None, blk=True):
        self.cfg = dict(cfg or {})
        self.now, self.otm_step, self.otm_fail = 5000, 0, False
        self.malloc_ret, self.mallocs = None, 0
        self.items = {4: 115, 5: 48, 6: 40, 0x12: 1, 0x1E: 0x01A3}
        self.prof, self.fidx, self.ltype, self.low, self.debug = 3, 12, 1, 0, 0
        self.calls, self.texts, self.writes, self.watch = [], [], [], False
        self.minsp, self.gt_reads, self.depth = self.SP0, 0, {}
        self.on_otm = self.on_inval = None
        self.uc.mem_write(0x40400000, bytes(0x100000))
        self.uc.mem_write(0x40500000, bytes(0x10000))
        self.uc.mem_write(self.HEAP, bytes(0x10000))
        if self.blk_bytes is not None:
            self.uc.mem_write(self.BLK, self.blk_bytes)
            self.uc.mem_write(ANCHOR, struct.pack("<7I", MAGIC2, 0, 0, 0, 0, 0, self.BLK))
        elif blk:
            import build_stage_cfg as CFG
            self.uc.mem_write(self.BLK, bytes(0x80))
            self.uc.mem_write(self.BLK, struct.pack("<4I", BLK_MAGIC, self.BLK, CFG.BLK_SIZE, LAYOUT))
            self.uc.mem_write(ANCHOR, struct.pack("<7I", MAGIC2, 0, 0, 0, 0, 0, self.BLK))
        # LV-Screen, Kamera, Widgets, Font
        self.wr32(self.SCR + 0xB4, self.CAM)
        self.wr8(self.SCR + 0xF0, 1)
        self.wr16(self.SCR + 0x104, 216)
        self.wr16(self.SCR + 0x106, 336)
        self.wr32(self.SCR + 0x158, 0x17)
        self.wr32(self.CAM + 0xC, self.STORE)
        self.wr32(self.CAM + 0x30, self.AESRC)
        self.wr16(LUPE_X, 360)
        self.wr16(LUPE_Y, 240)
        for w in (self.CB, self.CC):
            self.wr32(w, VT)
            self.wr32(w + 0x24, self.VEC + (w != self.CB) * 0x40)
            self.wr32(w + 0x28, self.VEC + (w != self.CB) * 0x40)
        self.set_font()

    def set_font(self, missing="", n=0x5F, ok=True):
        self.font_missing = set(missing)
        tb = self.FONT + 0x40
        self.wr32(self.FONT + 4, tb)
        self.wr32(self.FONT + 8, tb + 4 * n if ok else tb - 4)
        self.font_n = n if ok else 0
        for i in range(0x60):
            c = chr(0x20 + i)
            self.wr32(tb + 4 * i, 0 if c in self.font_missing else self.GL + 16 * i)

    def glyph(self, c):
        i = ord(c) - 0x20
        if i < 0 or i >= self.font_n or c in self.font_missing:
            return None
        return self.GL + 16 * i

    def widget_text(self, w):
        b, e = self.rd32(w + 0x24), self.rd32(w + 0x28)
        out = ""
        for k in range((e - b) // 4):
            g = self.rd32(b + 4 * k)
            out += chr(0x20 + (g - self.GL) // 16)
        return out

    def _cstr(self, a, n=128):
        return self.rd(a, n).split(b"\0")[0].decode("latin-1")

    def _stub(self, uc, a, size, _):
        k = self.stubs[a]
        sp = self.r("sp")
        self.depth[k] = max(self.depth.get(k, 0), self.SP0 - sp)
        r0, r1, r2 = self.r("r0"), self.r("r1"), self.r("r2")
        ret = 0
        if k == "cfg_int":
            key = self._cstr(r0, 24)
            v = self.cfg.get(key)
            ret = r1 if v is None else v
            self.calls.append(("cfg", key))
        elif k == "malloc":
            assert r0 == 0 and r2 == 0, (r0, r2)
            self.mallocs += 1
            self.malloc_size = r1
            ret = self.HEAP + 0x100 if self.malloc_ret is None else self.malloc_ret
            self.calls.append(("malloc", r1))
        elif k == "find":
            ret = {ID_CB: self.CB, ID_CC: self.CC}.get(r1, 0)
            self.calls.append(("find", r0, r1))
        elif k == "set_text":
            s = self._cstr(r1)
            self.texts.append((r0, s))
            self.calls.append(("set_text", r0, s))
            if r0 in (self.CB, self.CC):
                vec = self.VEC + 0x1000 + (r0 != self.CB) * 0x200
                for i, c in enumerate(s):
                    g = self.glyph(c)
                    assert g is not None, f"Zeichen ohne Glyph gesetzt: {c!r}"
                    self.wr32(vec + 4 * i, g)
                self.wr32(r0 + 0x24, vec)
                self.wr32(r0 + 0x28, vec + 4 * len(s))
                self.wr8(r0 + 0x1C, 1)
        elif k == "set_get":
            assert r0 == self.STORE
            ret = {0x2AC: self.prof, 0x94: self.fidx}[r1]
            self.calls.append(("set_get", r1, r2))
        elif k == "lens_type":
            assert r0 == self.CAM
            ret = self.ltype
            self.calls.append(("lens_type",))
        elif k == "lv_low":
            assert r0 == self.CAM
            ret = self.low
            self.calls.append(("lv_low",))
        elif k == "otm":
            if self.on_otm:
                self.on_otm(self)
            ret = 1 if self.otm_fail else 0
            uc.mem_write(r0, struct.pack("<II", 0, self.now & M32))
            self.now += self.otm_step
            self.calls.append(("otm",))
        elif k == "dc_inval":
            if self.on_inval:
                self.on_inval(self)
            self.calls.append(("inval", r0, r1))
        elif k == "aeb_ctor":
            uc.mem_write(r0, b"\xAA" * 0x34)
            self.calls.append(("aeb_ctor", r0))
        elif k == "aeb_copy":
            assert r0 == self.AESRC and r2 == 0
            self.calls.append(("aeb_copy", r1))
        elif k == "aeb_get":
            ret = self.items.get(r1, 0)
            self.calls.append(("aeb_get", r0, r1))
        elif k == "aeb_dtor":
            self.calls.append(("aeb_dtor", r0))
        elif k == "v58":
            self.calls.append(("v58", r0, r1, r2 - (1 << 32) if r2 & 0x80000000 else r2))
        elif k == "vc":
            self.calls.append(("vc", r0, r1))
        elif k == "vfont":
            assert r0 in (self.CB, self.CC), hex(r0)
            ret = self.FONT
            self.calls.append(("vfont",))
        elif k == "debug":
            ret = self.debug
            self.calls.append(("debug",))
        self.w("r0", ret)
        self.w("pc", self.r("lr"))

    # --- Aufrufe ---
    def run(self, start, stop, regs, count=3_000_000):
        from unicorn import UC_HOOK_CODE
        for n, v in regs.items():
            self.w(n, v)
        # Stopp per Code-Hook: das until-Argument greift nur in neu uebersetzten Bloecken (TB-Cache)
        h = self.uc.hook_add(UC_HOOK_CODE, lambda uc, a, s, _: uc.emu_stop(), begin=stop, end=stop)
        try:
            self.uc.emu_start(start, stop, count=count)
        finally:
            self.uc.hook_del(h)
        assert self.r("pc") == stop, hex(self.r("pc"))

    def state(self):
        p = self.rd32(self.BLK + RES0) if self.rd32(ANCHOR) == MAGIC2 else 0
        return p if p and self.rd32(p) == LVD_MAGIC else 0

    def snap_regs(self):
        return {n: self.r(n) for n in ("r0", "r1", "r2", "r3", "r4", "r5", "r6", "r7", "r8", "r9", "r10", "r11", "r12",
                                        "sp", "lr", "cpsr")}

    def per(self, scr=None):
        """HPER-Stelle: bl MLVI+4 bis 0x023186C8"""
        scr = self.SCR if scr is None else scr
        regs = {f"r{i}": 0x51510000 + i for i in range(13)}
        regs.update(r4=scr, sp=self.SP0, lr=0x0BADBAD0)
        self.w("cpsr", (self.r("cpsr") & ~0xF0000000) | 0x60000000)
        self.minsp = self.SP0
        self.run(HPER_AT, HPER_AT + 4, regs)
        got = self.snap_regs()
        assert got["r0"] == self.rd32(scr + 0x158), "r0 != [r4,#0x158]"
        for n in ("r1", "r2", "r3", "r12"):
            assert got[n] == regs[n], f"HPER: {n} zerstoert"
        for n in ("r4", "r5", "r6", "r7", "r8", "r9", "r10", "r11"):
            assert got[n] == regs[n], f"HPER: {n}"
        assert got["sp"] == self.SP0 and got["lr"] == HPER_AT + 4 and got["cpsr"] >> 28 == 0x6, "HPER: sp/lr/Flags"
        return self.SP0 - self.minsp

    def ae(self, site, th, m):
        """HETA (0) / HETB (1): bl MLVI+8/+0xC bis zum Folgebefehl; liefert (r0, r1, Stack)"""
        at = (HETA_AT, HETB_AT)[site]
        regs = {f"r{i}": 0x52520000 + i for i in range(13)}
        regs.update(r0=m & M32, r4=th, sp=self.SP0, lr=0x0BADBAD0)
        self.ae_apsr = (self.ae_apsr + 0x08000000 * 5) & 0xF8000000            # NZCVQ reihum (review H1)
        self.w("cpsr", (self.r("cpsr") & 0x07FFFFFF) | self.ae_apsr)
        cp0 = self.r("cpsr")
        self.minsp = self.SP0
        self.watch = True
        self.writes = []
        n0 = len(self.calls)
        self.run(at, at + 4, regs)
        self.watch = False
        got = self.snap_regs()
        for n in ("r4", "r5", "r6", "r7", "r8", "r9", "r10", "r11"):
            assert got[n] == regs[n], f"AE: {n}"
        assert got["sp"] == self.SP0
        assert got["cpsr"] == cp0, f"AE: APSR {got['cpsr']:#x} != {cp0:#x}"
        self.apsr_checks += 1
        assert len(self.calls) == n0, f"AE-Teil ruft Firmware: {self.calls[n0:]}"
        r0 = got["r0"] - (1 << 32) if got["r0"] & 0x80000000 else got["r0"]
        return r0, got["r1"], self.SP0 - self.minsp

    def lvf(self, scr=None):
        """Ganze FUN_0230cd88 ab Eintritt (r0 = Screen) bis zum Tail-Call show(cc) -> RET"""
        scr = self.SCR if scr is None else scr
        regs = {f"r{i}": 0x53530000 + i for i in range(13)}
        regs.update(r0=scr, sp=self.SP0, lr=RET)
        self.minsp = self.SP0
        self.calls = []
        self.run(LVF_FN, RET, regs)
        got = self.snap_regs()
        for n in ("r4", "r5", "r6", "r7", "r8", "r9", "r10", "r11"):
            assert got[n] == regs[n], f"FUN_0230cd88: {n}"
        assert got["sp"] == self.SP0
        return [c for c in self.calls if c[0] in ("v58", "vc", "set_text")]


# ===========================================================================
# Referenzen
# ===========================================================================
def ref_pct(vals, k):
    c = sorted(0 if v < 0 else 4095 if v > 4095 else v for v in vals)
    return c[k - 1]


def s32(v):
    v &= M32
    return v - (1 << 32) if v & 0x80000000 else v


def clamp_ev(v):
    return max(-EV_MAX, min(EV_MAX, v))


def sanitize(e, s):
    sp = e.glyph(" ") is not None
    out = ""
    for c in s:
        if e.glyph(c) is not None:
            out += c
        elif sp:
            out += " "
    return out


ST_SPAN = 0x200                                               # Zustandsgroesse (Nachfolger 2.22 setzt sie neu)
ST = dict(magic=0, self=4, diag=8, ev=0xC, ae_n0=0x10, ae_n1=0x14, ae_w=0x18, ae_h=0x1C, ae_cnt=0x20, ae_mean=0x24,
          ae_tgt=0x28, ae_out=0x2C, ae_p98=0x30, ae_p50=0x34, ae_max=0x38, ae_vmax=0x3C, ae_mode=0x40, ae_c184=0x44,
          ae_bad=0x48, ae_busy=0x4C, tick=0x50, hlvf=0x54, nb=0x58)


def st_get(e, k):
    p = e.state()
    return e.rd32(p + ST[k])


# ===========================================================================
# Selbsttests
# ===========================================================================
def selftest_diag0(img, s210):
    """DIAG == 0 / ohne INI / ohne Block / DIAG ausserhalb 1..4: HLVF3 bitgleich (Register am lvf_stub-Eintritt), ganze
    FUN_0230cd88 gleich 2.10 (Aufrufe, Texte, Lage), HPER nur ldr, AE r0 unveraendert, kein Malloc, kein Schreiben."""
    e, e0 = Emu(img), Emu(s210)
    n = 0
    rnd = random.Random(220)
    worlds = [dict(cfg={}), dict(cfg={}, blk=False), dict(cfg={"DIAG": 0}), dict(cfg={"DIAG": 5}), dict(cfg={"DIAG": -1}),
              dict(cfg={"DIAG": 0, "DIAGEV": 256}), dict(cfg={"DIAGEV": -700})]
    for wd in worlds:
        for ltype, f0, f1, low, l137 in ((0, 1, 0, 0, 0), (1, 5, 0, 1, 0), (2, 1, 0, 0, 1), (3, 1, 0, 0, 0), (0, 4, 0, 0, 0),
                                         (0, 1, 1, 0, 0), (2, 2, 0, 0, 0)):
            outs = []
            for em in (e0, e):
                em.reset(**wd)
                em.ltype, em.low = ltype, low
                em.wr8(em.SCR + 0xF0, f0)
                em.wr8(em.SCR + 0xF1, f1)
                em.wr8(em.SCR + 0x137, l137)
                tr = em.lvf()
                tr2 = em.lvf()
                outs.append((tr, tr2, em.widget_text(em.CB), em.widget_text(em.CC), em.rd(em.CB, 0x30), em.mallocs))
            assert outs[0] == outs[1], (wd, ltype, f0, outs)
            assert e.mallocs == 0 and e.state() == 0
            n += 1
        # Register exakt am lvf_stub-Eintritt (Zufallsregister, Flags Z gesetzt wie nach cmp r0,#0 / beq)
        for _ in range(20):
            e.reset(**wd)
            regs = {f"r{i}": rnd.getrandbits(32) for i in range(13)}
            regs.update(r0=0, sp=e.SP0 - 0x50, lr=rnd.getrandbits(32) & ~3)
            e.uc.mem_write(e.SP0 - 0x50, bytes(rnd.getrandbits(8) for _ in range(0x50)))
            stk = e.rd(e.SP0 - 0x50, 0x50)
            cp = (e.r("cpsr") & 0x0FFFFFFF) | 0x40000000 | (rnd.getrandbits(1) << 29) | (rnd.getrandbits(1) << 28)
            e.w("cpsr", cp)
            cp = e.r("cpsr")
            e.watch, e.writes = True, []
            e.run(HLVF_AT, FW["lvf_stub"], regs)
            e.watch = False
            got = e.snap_regs()
            for k, v in regs.items():
                assert got[k] == v, (wd, k, hex(got[k]), hex(v))
            assert got["cpsr"] == cp and e.rd(e.SP0 - 0x50, 0x50) == stk, "Flags/Frame"
            assert not e.writes, [(hex(a), s) for a, s, _ in e.writes]
            n += 1
        # HPER: nur die Originalinstruktion (per() prueft r0..r12/sp/lr/Flags), kein Schreiben ausser Stack
        for _ in range(5):
            e.reset(**wd)
            e.wr32(e.SCR + 0x158, rnd.getrandbits(32))
            e.watch, e.writes = True, []
            e.per()
            e.watch = False
            assert not e.writes and e.mallocs == 0 and not [c for c in e.calls if c[0] not in ("cfg",)], e.calls
            n += 1
        # AE: r0 unveraendert, r1 wie Original
        for site in (0, 1):
            for m in (0, 2304, -5, 0x7FFFFFFF, -0x80000000):
                e.reset(**wd)
                r0, r1, _ = e.ae(site, e.AE, m)
                assert r0 == m and r1 == (m & M32 if site == 0 else 0x6C68), (site, m, r0, r1)
                assert not e.writes
                n += 1
    return f"DIAG=0/ohne INI/ohne Block/DIAG ausserhalb 1..4: {n} Faelle, FUN_0230cd88 == 2.10 (Aufrufe, Text, Lage), " \
           f"Register/Flags/Frame am lvf_stub bitgleich, HPER nur ldr, AE durchgereicht, kein Malloc/Schreiben"


def mk_state(e, diag=1, ev=0):
    e.reset(cfg={"DIAG": diag, "DIAGEV": ev})
    e.per()
    p = e.state()
    assert p == e.HEAP + 0x100 and e.mallocs == 1, (hex(p), e.mallocs)
    return p


def selftest_stub_contract(img):
    """DIAG != 0: Bits -> Lage/Sichtbarkeit beider Felder ueber den Firmware-Pfad 0x0230cee4"""
    e = Emu(img)
    n = 0
    for diag in (1, 2, 3, 4):
        for f0, f1, show in ((1, 0, 1), (5, 0, 1), (4, 0, 1), (4, 3, 1), (1, 1, 0), (5, 2, 0), (2, 0, 0), (3, 0, 0), (0, 0, 0),
                             (6, 0, 0)):
            for low, l137 in ((0, 0), (1, 0), (0, 1), (1, 1)):
                e.reset(cfg={"DIAG": diag, "DIAGEV": 0})
                e.low = low
                e.wr8(e.SCR + 0xF0, f0)
                e.wr8(e.SCR + 0xF1, f1)
                e.wr8(e.SCR + 0x137, l137)
                tr = [c for c in e.lvf() if c[0] in ("v58", "vc")]
                deep = show and (low or l137 == 1)
                if show:
                    exp = [("v58", e.CB, 1, -144 if deep else -48), ("vc", e.CB, 1),
                           ("v58", e.CC, 1 if deep else 0, -96 if deep else 0), ("vc", e.CC, 1)]
                else:
                    exp = [("v58", e.CB, 0, 0), ("vc", e.CB, 0), ("v58", e.CC, 0, 0), ("vc", e.CC, 0)]
                assert tr == exp, (diag, f0, f1, low, l137, tr)
                assert e.state() and st_get(e, "hlvf") == 1
                if show:
                    assert e.widget_text(e.CB).startswith(str(diag)), e.widget_text(e.CB)
                n += 1
    # lvi_text mit kaputtem Zustand / Widgets -> beide aus
    e.reset(cfg={"DIAG": 1})
    e.malloc_ret = 0
    tr = [c for c in e.lvf() if c[0] in ("v58", "vc")]
    assert tr == [("v58", e.CB, 0, 0), ("vc", e.CB, 0), ("v58", e.CC, 0, 0), ("vc", e.CC, 0)] and e.state() == 0
    n += 1
    return f"Stub-Registervertrag: {n} Faelle (f0/f1, Setting 0x8d/screen+0x137 -> cb -48/-144, cc 0/-96, beide aus)"


def selftest_ae(img, quick):
    e = Emu(img)
    rnd = random.Random(2201)
    n = 0
    maxstk = 0
    # ohne Block / Block ohne Zustand / Magic kaputt / self kaputt / diag 0 -> durchreichen
    for prep in ("noblk", "nostate", "magic", "self", "diag0", "badptr"):
        e.reset(cfg={"DIAG": 1, "DIAGEV": 256}, blk=prep != "noblk")
        if prep not in ("noblk", "nostate"):
            e.per()
            p = e.state()
            if prep == "magic":
                e.wr32(p, 0x12345678)
            elif prep == "self":
                e.wr32(p + 4, p + 4)
            elif prep == "diag0":
                e.wr32(p + ST["diag"], 0)
            elif prep == "badptr":
                e.wr32(e.BLK + RES0, 0x40000002)
        for site in (0, 1):
            r0, r1, stk = e.ae(site, e.AE, 1234)
            assert r0 == 1234, prep
            maxstk = max(maxstk, stk)
            n += 1
    # Klemmung DIAGEV (GUI schreibt das Wort, AE klemmt erneut)
    for ev in (-0x80000000, -100000, -769, -768, -1, 0, 1, 77, 256, 768, 769, 0x7FFFFFFF):
        p = mk_state(e, 1, ev)
        assert s32(e.rd32(p + ST["ev"])) == clamp_ev(ev), ev
        r0, _, _ = e.ae(0, e.AE, 2000)
        assert r0 == 2000 - clamp_ev(ev), (ev, r0)
        e.wr32(p + ST["ev"], ev)                        # unverklemmtes Wort (nur Test): AE klemmt selbst
        r0, _, _ = e.ae(1, e.AE, 2000)
        assert r0 == 2000 - clamp_ev(ev)
        n += 1
    # Schnappschuss: Statistik gegen Referenz
    geos = [(32, 32), (36, 40), (0, 32), (50, 50), (1, 1), (1440, 1), (40, 36), (7, 3), (2, 1)]
    reps = 3 if quick else 25
    for (w, h) in geos:
        for rep in range(reps):
            p = mk_state(e, 1, rnd.choice((0, 256, -300)))
            th = e.AE
            cfg, obj, mc = th + 0x7000, th + 0x7100, th + 0x7200
            e.wr32(th + 8, cfg)
            e.wr32(cfg + 4, obj)
            e.wr16(obj, w)
            e.wr16(obj + 2, h)
            e.wr32(th + 0xC, mc)
            mode, c184 = rnd.randrange(4), rnd.randrange(2)
            e.wr32(mc + 4, mode)
            e.wr8(mc + 0x184, c184)
            nn = w * h if 0 < w * h <= 1440 and w <= 1440 and h <= 1440 else 1024
            kind = rep % 5
            if kind == 0:
                a = [rnd.randrange(1500, 3200) for _ in range(1440)]
            elif kind == 1:
                a = [rnd.choice((0, 3071, 3071, 2000, -5, 5000, 0x7FFFFFFF)) for _ in range(1440)]
            elif kind == 2:
                a = [2304] * 1440
            elif kind == 3:
                a = [rnd.randrange(-100, 4200) for _ in range(1440)]
            else:
                a = [rnd.getrandbits(32) for _ in range(1440)]
            vv = [rnd.randrange(0, 4000) for _ in range(1440)]
            e.uc.mem_write(th + 0x16D0, b"".join(struct.pack("<I", x & M32) for x in a))
            e.uc.mem_write(th + 0x50, b"".join(struct.pack("<I", x & M32) for x in vv))
            e.wr32(th + 0x6C6C, 2560)
            m = rnd.randrange(1000, 3500)
            site = rep & 1
            r0, r1, stk = e.ae(site, th, m)
            maxstk = max(maxstk, stk)
            ev = clamp_ev(s32(e.rd32(p + ST["ev"])))
            assert r0 == m - ev and r1 == ((m - ev) & M32 if site == 0 else 0x6C68)
            av = [s32(x) for x in a[:nn]]
            assert st_get(e, "ae_cnt") == nn and st_get(e, "ae_w") == w and st_get(e, "ae_h") == h
            assert s32(st_get(e, "ae_max")) == max(av) and s32(st_get(e, "ae_vmax")) == max(vv[:nn])
            assert st_get(e, "ae_p98") == ref_pct(av, nn - nn // 50), (w, h, kind)
            assert st_get(e, "ae_p50") == ref_pct(av, (nn + 1) // 2), (w, h, kind)
            assert st_get(e, "ae_mode") == mode and st_get(e, "ae_c184") == c184
            assert s32(st_get(e, "ae_mean")) == m and s32(st_get(e, "ae_tgt")) == 2560 and s32(st_get(e, "ae_out")) == m - ev
            assert st_get(e, "ae_n0" if site == 0 else "ae_n1") == 1 and st_get(e, "ae_busy") == 0
            # AE schreibt nur in den Zustand (nie Firmware-Objekte)
            assert all(p <= a_ < p + ST_SPAN for a_, _, _ in e.writes), [hex(a_) for a_, _, _ in e.writes if not p <= a_ < p + ST_SPAN]
            n += 1
    # unplausible Zeiger im AE-Objekt
    p = mk_state(e, 1, 0)
    for th, cfgp, mcp in ((0x40600002, None, None), (0x02000000, None, None), (e.AE, 0, 0), (e.AE, 0x40600001, 0x02000000)):
        if cfgp is not None:
            e.wr32(e.AE + 8, cfgp)
            e.wr32(e.AE + 0xC, mcp)
        r0, _, stk = e.ae(0, th, 999)
        assert r0 == 999
        n += 1
    assert maxstk <= 160, f"AE-Stack {maxstk} > 160"
    return f"AE-Teil: {n} Faelle (ohne Block/Zustand/Magic/diag 0 -> durchgereicht, DIAGEV-Klemmung +-768, Histogramm/" \
           f"P98/P50/max gegen Referenz {len(geos)} Raster, Zeiger), keine Firmware-Aufrufe, schreibt nur den Zustand, " \
           f"Stack max {maxstk} B inkl. Huelle, APSR (NZCVQ) nach dem Stub unveraendert ({e.apsr_checks} Laeufe)"


def selftest_format(img):
    """Zahlen-/Zeilenaufbau: DIAG=1..4 gegen erwartete Texte, Zaehler je Tick, Neuaufbau alle 10 Ticks, Raten"""
    e = Emu(img)
    n = 0
    # --- DIAG=1: AE-Ansicht + Glyphentest + Zaehler ---
    e.reset(cfg={"DIAG": 1, "DIAGEV": -300})
    e.otm_step = 0
    e.per()                                               # Tick 1: Zustand, erster Neuaufbau (nb 1 -> Glyphentest)
    p = e.state()
    assert e.texts[-1] == (e.CC, GLYPHS) or e.texts[-1][1] == sanitize(e, GLYPHS)
    for k, v in (("ae_mean", 2304), ("ae_tgt", 2560), ("ae_p98", 2890), ("ae_p50", 2200), ("ae_max", 3070),
                 ("ae_vmax", 3100), ("ae_w", 32), ("ae_h", 32), ("ae_mode", 2), ("ae_c184", 1)):
        e.wr32(p + ST[k], v)
    seen = []
    for t in range(2, 70):
        e.now += 92
        e.wr32(p + ST["ae_n0"], e.rd32(p + ST["ae_n0"]) + 1)
        e.per()
        nb = st_get(e, "nb")
        l2 = e.widget_text(e.CC)
        if nb % 20 < 3:
            assert l2 == GLYPHS, (t, nb, l2)
        else:
            assert l2.endswith(f" #{t}") and l2.startswith("98:2890 50:2200 X3070 V3100 32X32"), (t, l2)
        seen.append(nb)
    assert e.widget_text(e.CB).startswith("1 F") and " M2304 Z2560 E-300 D2 C1" in e.widget_text(e.CB), e.widget_text(e.CB)
    assert seen.count(seen[-1]) <= 10 and max(seen) == 7, seen
    l1 = e.widget_text(e.CB)
    f = int(re.match(r"1 F(\d+) T0 ", l1).group(1))
    assert f == (10 * 1000 + 460) // 920, (l1, f)              # 1 Aufruf je Tick a 92 ms -> 11/s
    n += 69
    # Text nur bei Aenderung: Zeile 1 bleibt zwischen Neuaufbauten gleich -> kein set_text auf cb
    k0 = sum(1 for w, _ in e.texts if w == e.CB)
    for _ in range(5):
        e.now += 92
        e.per()
    k1 = sum(1 for w, _ in e.texts if w == e.CB)
    assert k1 - k0 <= 1, (k0, k1)
    n += 1
    # --- DIAG=2: Items + Profil ---
    e.reset(cfg={"DIAG": 2})
    e.items = {4: 115, 5: 48, 6: 40, 0x12: 1, 0x1E: 0x01A3}
    e.prof, e.fidx, e.ltype = 3, 12, 1
    e.per()
    assert e.widget_text(e.CB) == "2 TV115 AV48 SV40 W1 B01A3", e.widget_text(e.CB)
    assert e.widget_text(e.CC) == "PR3 SR12 TY1 F1/0 #1", e.widget_text(e.CC)
    cs = [c for c in e.calls if c[0].startswith("aeb")]
    cp = cs[0][1]
    assert [c[0] for c in cs] == ["aeb_ctor", "aeb_copy", "aeb_get", "aeb_get", "aeb_get", "aeb_get", "aeb_get", "aeb_dtor"]
    assert all(c[1] == cp for c in cs) and [c[2] for c in cs if c[0] == "aeb_get"] == [4, 5, 6, 0x12, 0x1E]
    assert ("set_get", 0x2AC, 0) in e.calls and ("set_get", 0x94, 0xFF) in e.calls
    e.wr32(e.CAM + 0x30, 0)
    e.items[4] = 1
    for _ in range(10):
        e.per()
    assert e.widget_text(e.CB) == "2 AE-", e.widget_text(e.CB)
    n += 2
    # --- DIAG=3: lvs-Ansicht ---
    lv = LvWorld(e)
    e.reset(cfg={"DIAG": 3})
    lv.install()
    e.uc.mem_write(lv.lvs + 0x9C8C, bytes(range(0xA0, 0xB0)))
    e.per()
    assert e.widget_text(e.CB) == "3 2000X1332 S2016 B1332 M00 I1 L0 E0", e.widget_text(e.CB)
    assert e.widget_text(e.CC) == "K0 A0A1A2A3A4A5A6A7 #1", e.widget_text(e.CC)          # nb 1: Phase 1
    for t in range(2, 12):
        e.now += 100
        e.per()
    assert e.widget_text(e.CC) == "K8 A8A9AAABACADAEAF #11", e.widget_text(e.CC)
    for t in range(12, 22):
        e.now += 100
        e.per()
    assert e.widget_text(e.CC) == "R336,216 Z360,240 #21", e.widget_text(e.CC)
    e.wr32(MGR_GUARD, 0)
    for t in range(22, 32):
        e.per()
    assert e.widget_text(e.CB) == "3 LVS-" and e.widget_text(e.CC).startswith("R336,216 Z360,240"), e.widget_text(e.CC)
    n += 4
    # --- DIAG=4: Fokus-Zeile (Werte siehe selftest_focus) ---
    e.reset(cfg={"DIAG": 4})
    lv.install()
    e.gt_step = 777
    for t in range(1, 12):
        e.now += 92
        e.per()
    l1, l2 = e.widget_text(e.CB), e.widget_text(e.CC)
    assert re.fullmatch(r"4 FM\d+ X\d+ T\d+(US|GT) R0 G\d+", l1), l1
    assert re.fullmatch(r"HL0\.0 PE10\.8 W1000,666 L0 #11", l2), l2
    n += 1
    # --- Zahlenformat direkt: pu/ps/px ueber die Zeile 1 von DIAG=1 (M, Z, E) ---
    rnd = random.Random(5)
    vals = [0, 1, 9, 10, 99, 100, 4294967295, 2147483647, 1000000000, 999999999] + [rnd.getrandbits(32) for _ in range(40)]
    for v in vals:
        e.reset(cfg={"DIAG": 1, "DIAGEV": 0})
        e.per()
        p = e.state()
        e.wr32(p + ST["ae_mean"], v)
        e.wr32(p + ST["ae_mode"], v)
        e.wr32(p + ST["tick"], 10)
        e.per()
        l1 = e.widget_text(e.CB)
        sv = max(-999999, min(999999, s32(v)))
        assert f" M{sv} " in l1 and f" D{min(v, 999999)} " in l1, (v, l1)
        n += 1
    return f"Zeilenaufbau: {n} Pruefungen (DIAG=1 Glyphentest 3 von 20 Neuaufbauten, Zaehler je Tick, Neuaufbau alle 10 " \
           f"Ticks, Raten, Text nur bei Aenderung; DIAG=2 Items im FUN_026f968c-Muster; DIAG=3 drei Phasen; DIAG=4; Zahlen)"


class LvWorld:
    """lvs + Hauptframe-Deskriptor + Ring im Emulator (Geometrie wie Body 3:2: 2000x1332, Stride 2016)"""
    W, H, S, BH = 2000, 1332, 2016, 1332

    def __init__(self, e):
        self.e = e
        self.lvs = e.LVS
        self.P = e.LVS + 0xF000
        self.bufs = [e.RING + i * 0x00200000 for i in range(4)]

    def install(self, img=None, i0=1):
        e, lvs, P = self.e, self.lvs, self.P
        e.uc.mem_write(lvs, bytes(0x10000))
        e.wr32(MGR_GUARD, 1)
        e.wr32(MGR_LVS, lvs)
        e.wr32(lvs, LVS_VT)
        e.wr32(lvs + 0x94E0, P)
        for off, v in ((6, self.W), (8, self.H), (0xA, self.S), (0xC, self.BH), (0xFC, self.W), (0xFE, self.H)):
            e.wr16(P + off, v)
        e.wr8(P + 0xE, 2)
        e.wr8(P + 0x108, 0)
        e.wr32(lvs + 0x9BA4, self.S * self.BH + 0x1000)
        for i, b in enumerate(self.bufs):
            e.wr32(lvs + 0x9B00 + 4 * i, b)
        e.wr32(lvs + 0x9B10, i0)
        if img is not None:
            b = self.bufs[i0]
            rows = b"".join(bytes(img[y]) + bytes(self.S - self.W) for y in range(self.H))
            e.uc.mem_write(b, rows)


def ref_focus(img, X, Y, W, H):
    x0 = 1 if X < 65 else X - 64
    y0 = 1 if Y < 65 else Y - 64
    x0 = min(x0, W - 129)
    y0 = min(y0, H - 129)
    sl = sy = 0
    for y in range(0, 128, 2):
        r = img[y0 + y]
        ru, rd_ = img[y0 + y - 1], img[y0 + y + 1]
        for x in range(0, 128, 2):
            c = r[x0 + x]
            l = 4 * c - r[x0 + x - 1] - r[x0 + x + 1] - ru[x0 + x] - rd_[x0 + x]
            sl += abs(l)
            sy += c
    sl = min(sl, 4294000)
    return (sl * 1000) // (sy + 1), x0, y0


def selftest_focus(img, quick):
    import numpy as np
    e = Emu(img)
    lv = LvWorld(e)
    rnd = np.random.default_rng(220)
    W, H = lv.W, lv.H
    base = (rnd.integers(0, 40, size=(H, W)) + 100).astype(np.uint8)
    yy, xx = np.mgrid[0:H, 0:W]
    sharp = base.copy()
    sharp[((xx // 3) + (yy // 3)) % 2 == 0] = 230              # Schachbrett: hoher Laplace
    imgs = {"rausch": base, "schach": sharp, "flach": np.full((H, W), 128, np.uint8),
            "null": np.zeros((H, W), np.uint8)}
    n = 0
    pos = [(336, 216, 1), (0, 0, 1), (648, 408, 1), (360, 240, 4), (719, 479, 4), (5, 470, 4), (100, 50, 5)]
    if quick:
        pos = pos[:3] + pos[3:4]
    for name, im in imgs.items():
        rows = [bytes(im[y]) for y in range(H)]
        for rx, ry, f0 in pos:
            e.reset(cfg={"DIAG": 4})
            lv.install(rows)
            e.gt_step = 1000
            e.wr8(e.SCR + 0xF0, f0)
            if f0 == 4:
                e.wr16(LUPE_X, rx)
                e.wr16(LUPE_Y, ry)
                cx, cy = rx, ry
            else:
                e.wr16(e.SCR + 0x106, rx)
                e.wr16(e.SCR + 0x104, ry)
                cx, cy = rx + 24, ry + 24
            e.calls = []
            e.per()
            p = e.state()
            X, Y = cx * W // 720, cy * H // 480
            v, x0, y0 = ref_focus(rows, X, Y, W, H)
            fm = fm_fields(e, p)
            assert fm["ok"] == 1 and fm["why"] == 0, (name, rx, ry, fm)
            assert fm["v"] == v and fm["max"] == v and (fm["x"], fm["y"]) == (X, Y), (name, rx, ry, fm, v)
            inv = [c for c in e.calls if c[0] == "inval"]
            buf = lv.bufs[1]
            assert len(inv) == 130, len(inv)
            for k, c in enumerate(inv):
                a = buf + (y0 - 1 + k) * lv.S + x0 - 1
                a0 = a & ~31
                a0 = a0 + 32 if a0 < buf else a0
                assert c[1:] == (a0, a + 130 - a0), (k, c, hex(a))
            n += 1
    # Max-Merker: gleiche Lage -> max bleibt, Bild unschaerfer -> v sinkt, max nicht; Lage weit weg -> neu
    rows_s = [bytes(sharp[y]) for y in range(H)]
    rows_b = [bytes(base[y]) for y in range(H)]
    e.reset(cfg={"DIAG": 4})
    lv.install(rows_s)
    e.per()
    p = e.state()
    v1 = fm_fields(e, p)["v"]
    lv.install(rows_b)
    e.per()
    f = fm_fields(e, p)
    assert f["v"] < v1 and f["max"] == v1, (f, v1)
    e.wr16(e.SCR + 0x106, 336 + 20)                           # 20 px * 2.78 = 55 Ring-px > 32 -> neu
    e.per()
    f = fm_fields(e, p)
    assert f["max"] == f["v"], f
    e.wr8(e.SCR + 0xF0, 4)                                    # Lupe auf -> neu
    e.per()
    f = fm_fields(e, p)
    assert f["max"] == f["v"] and f["f0"] == 4, f
    n += 3
    # Riss-Schutz: Ring schaltet waehrend der Messung 2x weiter / Puffer getauscht / > 15 ms / Index > 3
    for kind in ("2x", "buf", "time", "idx"):
        e.reset(cfg={"DIAG": 4})
        lv.install(rows_s)
        e.per()
        p = e.state()
        v1 = fm_fields(e, p)["v"]
        lv.install(rows_b)
        state = {"n": 0}

        def hook(em, kind=kind, state=state):
            state["n"] += 1
            if state["n"] == 1:                               # erstes Invalidate = nach Index/Puffer-Lesen, vor der Rechnung
                if kind == "2x":
                    em.wr32(lv.lvs + 0x9B10, 3)
                elif kind == "buf":
                    em.wr32(lv.lvs + 0x9B04, lv.bufs[2])
                elif kind == "time":
                    em.now += 16
                elif kind == "idx":
                    em.wr32(lv.lvs + 0x9B10, 4)
        e.on_inval = hook
        e.per()
        e.on_inval = None
        f = fm_fields(e, p)
        assert f["riss"] == 1 and f["v"] == v1 and f["why"] == ord("R"), (kind, f)
        n += 1
    # Geometrie-/Quellfehler -> kein Lesen, Grund
    for kind, why in (("guard", "Q"), ("vt", "Q"), ("P", "Q"), ("fmt", "G"), ("small", "G"), ("plane", "G"), ("94ee", "R"),
                      ("i0", "R"), ("buf", "Q"), ("coord", "K")):
        e.reset(cfg={"DIAG": 4})
        lv.install(rows_s)
        if kind == "guard":
            e.wr32(MGR_GUARD, 0)
        elif kind == "vt":
            e.wr32(lv.lvs, 0)
        elif kind == "P":
            e.wr32(lv.lvs + 0x94E0, 0x40000001)
        elif kind == "fmt":
            e.wr8(lv.P + 0xE, 1)
        elif kind == "small":
            e.wr16(lv.P + 6, 200)
            e.wr16(lv.P + 0xFC, 200)
        elif kind == "plane":
            e.wr32(lv.lvs + 0x9BA4, 1000)
        elif kind == "94ee":
            e.wr16(lv.lvs + 0x94EE, 2)
        elif kind == "i0":
            e.wr32(lv.lvs + 0x9B10, 7)
        elif kind == "buf":
            e.wr32(lv.lvs + 0x9B04, 0)
        elif kind == "coord":
            e.wr16(e.SCR + 0x106, 700)
        e.calls = []
        e.per()
        f = fm_fields(e, e.state())
        assert f["ok"] == 0 and f["why"] == ord(why), (kind, f)
        assert not [c for c in e.calls if c[0] == "inval"], kind
        assert e.widget_text(e.CB) == f"4 FM- {why} R0 G0", (kind, e.widget_text(e.CB))
        n += 1
    # Laufzeit: Global-Timer-Kalibrierung -> us in Zeile 1
    e.reset(cfg={"DIAG": 4})
    lv.install(rows_s)
    e.gt_step = 0
    e.per()
    p = e.state()
    for t in range(2, 23):
        e.gt += 100_000 * 92                                  # 100 MHz, 92 ms je Tick
        e.now += 92
        e.per()
    l1 = e.widget_text(e.CB)
    assert re.fullmatch(r"4 FM\d+ X\d+ T0US R0 G100000", l1), l1
    return f"Fokus-Kern: {n} Faelle (4 synthetische Bilder x {len(pos)} Lagen Rahmen/Lupe == numpy-Referenz, Invalidate je " \
           f"Zeile 130 x 130 B, Max-Merker, Riss-Schutz 4 Arten, Geometrie/Quelle 10 Arten ohne Lesen, Zeitbasis)"


def fm_fields(e, p):
    """fm_* aus dem Zustand (Offsets ueber die Struktur in mod_lvdiag.c)"""
    base = FM_OFF
    names = ("v", "max", "gt", "riss", "ok", "why", "cx", "cy", "x", "y", "f0", "lvd")
    return {k: e.rd32(p + base + 4 * i) for i, k in enumerate(names)}


FM_OFF = 0x5C + 4 * 13                                        # nach tick/hlvf/nb, b_* (7), r_* (6)


def selftest_glyphs(img):
    """Zeichen ohne Glyph-Slot werden nie an FUN_0270b4bc gegeben; kaputter Font-Vektor -> kein Text"""
    e = Emu(img)
    n = 0
    for missing in ("", "nmabc", "abcdefghijklmnopqrstuvwxyz#", "#:,", " "):
        e.reset(cfg={"DIAG": 1})
        e.set_font(missing)
        e.per()                                               # Glyphentest auf cc (prueft: jedes gesetzte Zeichen hat Glyph)
        assert e.widget_text(e.CC) == sanitize(e, GLYPHS), (missing, e.widget_text(e.CC))
        n += 1
    e.reset(cfg={"DIAG": 1})
    e.set_font(n=0x30)                                        # Tabelle endet vor 'P'
    e.per()
    assert e.widget_text(e.CC) == sanitize(e, GLYPHS)
    for bad in ("end<begin", "zero"):
        e.reset(cfg={"DIAG": 1})
        if bad == "end<begin":
            e.set_font(ok=False)
        else:
            e.wr32(e.FONT + 4, 0)
        e.per()
        assert not [c for c in e.calls if c[0] == "set_text"], bad
        n += 1
    return f"Glyphen: {n} Faelle (fehlende Slots -> ' '/weg, Tabelle kurz, kaputter Font-Vektor -> kein set_text)"


def selftest_lifecycle(img):
    """Malloc-Grenzen, Zeiger erst nach Init, DIAG wechselt, Widgets nicht gefunden, f0 ohne Anzeige"""
    e = Emu(img)
    n = 0
    e.reset(cfg={"DIAG": 2})
    e.malloc_ret = 0
    for _ in range(12):
        e.per()
    assert e.mallocs == 8 and e.state() == 0 and e.rd32(e.BLK + RES1) == 8, e.mallocs
    n += 1
    for bad in (0x40900102, 0x02000000, 0xBFFFFF00):
        e.reset(cfg={"DIAG": 2})
        e.malloc_ret = bad
        e.per()
        assert e.state() == 0 and e.rd32(e.BLK + RES0) == 0
        n += 1
    # Zeiger wird erst nach dem Nullen/Magic veroeffentlicht (Schreibreihenfolge)
    e.reset(cfg={"DIAG": 2})
    e.uc.mem_write(e.HEAP + 0x100, b"\x77" * 0x300)
    e.watch, e.writes = True, []
    e.per()
    e.watch = False
    p = e.state()
    wi = [i for i, (a, s, v) in enumerate(e.writes) if a == e.BLK + RES0]
    assert len(wi) == 1 and e.writes[wi[0]][2] == p
    before = {a for a, s, v in e.writes[:wi[0]]}
    assert p in before and p + 4 in before and all(p + i in before for i in range(0, e.malloc_size, 4))
    n += 1
    # DIAG faellt auf 0 (nur Test: INI aendert sich zur Laufzeit nicht) -> AE durchreichen
    e.cfg = {"DIAG": 0, "DIAGEV": 256}
    e.per()
    assert st_get(e, "diag") == 0
    r0, _, _ = e.ae(0, e.AE, 100)
    assert r0 == 100
    n += 1
    # Widgets nicht gefunden / f0 ohne Anzeige -> kein set_text, Tick laeuft
    for f0 in (0, 2, 3, 6):
        e.reset(cfg={"DIAG": 1})
        e.wr8(e.SCR + 0xF0, f0)
        e.per()
        assert not [c for c in e.calls if c[0] in ("set_text", "find")] and st_get(e, "tick") == 1
        n += 1
    e.reset(cfg={"DIAG": 1})
    e.wr32(e.CB, 0)                                           # vtable 0 -> txt_set verweigert
    e.per()
    assert not [c for c in e.calls if c[0] == "set_text" and c[1] == e.CB]
    n += 1
    # Speicherbedarf
    e.reset(cfg={"DIAG": 1})
    e.per()
    return f"Lebenszyklus: {n} Faelle (max. 8 Malloc-Versuche, unplausibles Malloc, Zeiger zuletzt, DIAG 0 -> durch, f0, " \
           f"Widget ohne vtable); Zustand {e.malloc_size} B"


INTEG_SDCARD_STATE = False                                    # 2.26 setzt True (LVPROF/LVWARN/LVFOCUS in der Beispiel-INI)


def selftest_integration(img):
    """echter MODC2-Parser (build_stage_cfg.Sys) -> Block -> echter mod_cfg_int im Image 2.20"""
    import build_stage_cfg as CFG
    n = 0
    cases = [(b"DIAG = 1\nDIAGEV = 256\n", 1, 256), (b"DIAG=4\nDIAGEV=-1000\n", 4, -768), (b"DIAG = 0\nDIAGEV = 99\n", 0, 0),
             (b"DIAG = AN\n", 1, 0), (b"DIAG = 7\n", 0, 0), (b"diag = 2\nDIAGEV = 0x100\n", 2, 256),
             (b"DIAG = 2 # Kommentar macht die Zahl ungueltig\nDIAGEV = 256\n", 0, 0),
             ((ROOT / "sdcard/MODCFG.INI").read_bytes(), 0, 0)]
    for ini, d, ev in cases:
        sy = CFG.Sys(img)
        sy.files["D:\\MODCFG.INI"] = bytearray(ini)
        st = sy.load()
        b = sy.blk()
        assert b and st in ("O", "F", "E", "P"), st          # Formatfehler (ungueltige Zahl) zaehlt nur, Block entsteht
        blk = bytes(sy.uc.mem_read(b, CFG.BLK_SIZE))
        # Block an die Emulator-Adresse verschieben: self/Kopf anpassen
        blk = struct.pack("<II", BLK_MAGIC, Emu.BLK) + blk[8:]
        e = Emu(img, blk_bytes=blk)
        e.per()
        if d:
            assert e.state() and st_get(e, "diag") == d and s32(st_get(e, "ev")) == ev, (ini, d, ev)
            r0, _, _ = e.ae(0, e.AE, 3000)
            assert r0 == 3000 - ev
        elif ini is cases[-1][0] and INTEG_SDCARD_STATE:     # Nachfolger 2.26: Beispiel-INI schaltet LV-Zeilen ein
            assert e.state() and st_get(e, "diag") == 0 and e.mallocs == 1, (e.state(), e.mallocs)
            r0, _, _ = e.ae(1, e.AE, 3000)
            assert r0 == 3000
        else:
            assert e.state() == 0 and e.mallocs == 0
            r0, _, _ = e.ae(1, e.AE, 3000)
            assert r0 == 3000
        n += 1
    return f"Integration: {n} INIs ueber den echten MODC2-Parser und mod_cfg_int (DIAG/DIAGEV, AN, Hex, Kommentar, " \
           f"Klemmung, sdcard/MODCFG.INI)"

L1_OFF, L2B_OFF, L2_OFF, ST_SIZE, LMAX = 0x144, 0x178, 0x1AC, 0x1E8, 52


def selftest_extreme(img):
    """review_lvdiag M1: Extremwerte in allen Zustandsfeldern, AE-Objekt (W=H=65535, INT_MIN), Items, Settings, lvs-
    Deskriptor fuer DIAG 1..4; Schreibwaechter: nur Zustand (488 B), res[0]/res[1], Stack; Waechterbytes hinter dem Block;
    Zeilen 0-terminiert innerhalb ihrer Puffer."""
    e = Emu(img)
    lv = LvWorld(e)
    n = 0
    for d in (1, 2, 3, 4):
        for pat in (0xFFFFFFFF, 0x80000000, 0x7FFFFFFF, 0x7FFF7FFF):
            e.reset(cfg={"DIAG": d, "DIAGEV": -0x80000000 if pat == 0x80000000 else 0x7FFFFFFF})
            lv.install()
            for off in (6, 8, 0xA, 0xC, 0xFC, 0xFE):
                e.wr16(lv.P + off, 0xFFFF)
            e.wr32(lv.lvs + 0x9B10, pat)
            e.wr16(lv.lvs + 0x94EE, 0xFFFF)
            e.wr8(lv.lvs + 0x9D7C, 0xFF)
            e.wr16(e.SCR + 0x104, 0xFFFF)
            e.wr16(e.SCR + 0x106, 0xFFFF)
            e.wr16(LUPE_X, 0xFFFF)
            e.wr16(LUPE_Y, 0xFFFF)
            e.wr8(e.SCR + 0xF1, 0xFF)
            e.items = {k: pat for k in (4, 5, 6, 0x12, 0x1E)}
            e.prof = e.fidx = e.ltype = pat
            e.per()
            p = e.state()
            assert p
            e.uc.mem_write(p + ST_SIZE, b"\xA5" * 0x100)
            th = e.AE
            e.wr32(th + 8, th + 0x7000)
            e.wr32(th + 0x7004, th + 0x7100)
            e.wr16(th + 0x7100, 0xFFFF)
            e.wr16(th + 0x7102, 0xFFFF)
            e.wr32(th + 0xC, th + 0x7200)
            e.wr32(th + 0x7204, pat)
            e.uc.mem_write(th + 0x16D0, struct.pack("<I", pat) * 1440)
            e.uc.mem_write(th + 0x50, struct.pack("<I", pat) * 1440)
            e.wr32(th + 0x6C6C, pat)
            for it in range(25):
                for off in range(0x10, L1_OFF, 4):
                    if off not in (ST["ae_busy"],):
                        e.wr32(p + off, pat)
                e.wr32(p + ST["ae_busy"], 0)
                e.wr32(p + ST["tick"], 0xFFFFFFF0 + it)
                e.wr32(p + 0x5C, 0xFFFFFFF0 + it - 20)          # b_tick: Neuaufbau erzwingen
                e.wr8(e.SCR + 0xF0, (1, 4, 5)[it % 3])
                e.watch, e.writes = True, []
                e.ae(it & 1, th, s32(pat))
                e.now += 50000
                e.gt += 0x40000000
                e.per()
                if it % 5 == 0:
                    e.wr8(e.SCR + 0xF1, 0)
                    e.calls = []
                    e.lvf()
                    e.wr8(e.SCR + 0xF1, 0xFF)
                e.watch = False
                for a, sz, _ in e.writes:
                    assert (p <= a and a + sz <= p + ST_SIZE) or a in (e.BLK + RES0, e.BLK + RES1), \
                        (d, hex(pat), it, hex(a), sz)
                assert e.rd(p + ST_SIZE, 0x100) == b"\xA5" * 0x100, "Waechter hinter dem Zustand"
                for off, cap in ((L1_OFF, LMAX), (L2B_OFF, LMAX), (L2_OFF, LMAX + 8)):
                    assert 0 in e.rd(p + off, cap), (d, hex(pat), it, hex(off))
                n += 1
            assert len(e.widget_text(e.CB)) < LMAX and len(e.widget_text(e.CC)) < LMAX + 8
    return f"Extremwerte (review M1): {n} Laeufe DIAG 1..4 x 4 Muster (INT_MIN/INT_MAX/-1, W=H=65535, Items/Settings/" \
           f"lvs-Deskriptor), nur Zustand/res beschrieben, Waechter hinter 488 B intakt, Zeilen terminiert"


def selftest_stack(img):
    e = Emu(img)
    lv = LvWorld(e)
    worst = {}
    for d in (1, 2, 3, 4):
        e.reset(cfg={"DIAG": d})
        lv.install()
        for _ in range(12):
            e.now += 92
            worst[f"HPER{d}"] = max(worst.get(f"HPER{d}", 0), e.per())
        e.calls = []
        e.lvf()
        worst[f"HLVF{d}"] = e.SP0 - e.minsp
    fwd = max(e.depth.values())
    return "Stack GUI (eigene Frames ab Hookstelle): " + ", ".join(f"{k} {v}" for k, v in worst.items()) + \
           f"; tiefster Firmware-Aufruf bei {fwd} B"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--quick", action="store_true")
    ap.add_argument("--entries", action="store_true")
    ap.add_argument("--check", action="store_true")
    a = ap.parse_args()
    code, sym = build()
    res = entries(code)
    if a.entries:
        for k, (addr, orig, new, desc) in res.items():
            o = f'b"\\xff"*{len(orig)}' if orig == b"\xff" * len(orig) and len(orig) > 1 else \
                (f'bytes.fromhex("{orig.hex()}")' if len(orig) > 4 else repr(orig))
            nb = f'bytes.fromhex("{new.hex()}")' if len(new) > 4 else repr(new)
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
    img = image220(res)
    s210 = S210_PATH.read_bytes()
    built = ROOT / "build/fwdc230b_dec_s220.bin"
    if built.exists():
        bd = built.read_bytes()
        diff = [i for i in range(0, 0x01000000, 4) if bd[i:i + 4] != img[i:i + 4]]
        assert [ROM + i for i in diff] in ([], [0x020001F0]), [hex(ROM + i) for i in diff[:8]]
        print("Image: Emulator-Image == build/fwdc230b_dec_s220.bin (ausser Ausgleichswort 0x020001F0)")
    print(selftest_fw(res, img))
    print(selftest_audit(code, sym))
    print(selftest_diag0(img, s210))
    print(selftest_stub_contract(img))
    print(selftest_ae(img, a.quick))
    print(selftest_format(img))
    print(selftest_glyphs(img))
    print(selftest_focus(img, a.quick))
    print(selftest_lifecycle(img))
    print(selftest_extreme(img))
    print(selftest_integration(img))
    print(selftest_stack(img))
    print(f"MLVI: {len(code)} B @0x{LV_ADDR:08X} (Slot {LV_SLOT:#x}, Code bis {sym['__lvd_code_end']:#x}); Selbsttests 2.20 OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
