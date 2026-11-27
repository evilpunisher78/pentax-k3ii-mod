#!/usr/bin/env python3
"""
build_stage_hppoll.py — Stufe 1.80 (Rueckweg 1.81): 1.76 + pegelgesteuertes Oeffnen/Schliessen der MF-Lupe im Periodik-Hook.
Notiz: notes/stage_hppoll.md. Die Diagnose der Stufe 1.76 bleibt (tools/cave/build_stage_hpdiag.py wird importiert, nicht geaendert).

  HPDC2  C-Blob 0x02AA2000 (tools/hp/hp_hooks.c mit -DHP_POLL, Linkerskript hp_poll.ld), ersetzt HPDC im selben Slot. Die vier
         Hook-Worte HDG2/HUP/HTK/HOP bleiben bytegleich. Neu nur im Periodik-Hook: hp_tick_c liefert (op, Stufe), die Huelle
         ruft danach FUN_02316a4c(this, op, Stufe) und hp_tick_post.
  FD3SN2 C-Blob 0x02AE0000 (tools/hp/hp_file.c mit -DHP_POLL), ersetzt FD3SN: Layout 2 (Kopf "L:2", Zeilen PA1..PA3).

  PYTHONPATH=build/pytools:build/pylib python3 tools/cave/build_stage_hppoll.py [--quick|--entries|--check|--diff|--replay f]
Image 80 = Stufe 76 mit HPDC2 statt HPDC, FD3SN2 statt FD3SN, Version 1.80; 13r81 = Stufe 13 mit 1.81.
"""
import argparse, contextlib, hashlib, random, re, struct, sys, tempfile, time
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT / "tools/cave"))
sys.path.insert(0, str(ROOT / "tools"))
import build_stage_hpdiag as H                  # noqa: E402  (Stufe 1.76: Referenzen, Datei-Modell, Audit)

RH, F, S, C, e2, s14 = H.RH, H.F, H.S, H.C, H.e2, H.s14
ROM_BASE, M32 = 0x02000000, 0xFFFFFFFF
HP_DIR = H.HP_DIR
BASE_TAG = "s76"
ADDR, SLOT = H.HPDC_ADDR, H.HPDC_SLOT
FADDR, FSLOT = H.FD3SN_ADDR, H.FD3SN_SLOT
FW_P = dict(H.FW_H, op=0x02316A4C, f71b4=0x026F71B4)
MGR_GUARD, MGR_LVS, LVS_VT = H.MGR_GUARD, H.MGR_LVS, H.LVS_VT
LIM_INS, LIM_INS_ALLOC, LIM_STK, OP_DEPTH = 1100, 9200, 256, 32
VERSIONS = {80: "1.76 + pegelgesteuertes Oeffnen/Schliessen der MF-Lupe im Periodik-Hook (HPDC2/FD3SN2)",
            81: "Rollback 13r nach Stufe 1.80"}
DESC_HPDC2 = ("C-Blob 1.80 (zig, tools/hp/hp_hooks.c -DHP_POLL, hp_poll.ld): Halbdruck-Diagnose wie HPDC + pegelgesteuertes "
              "Oeffnen/Schliessen der MF-Lupe im Periodik-Hook (2 Polls in Folge < 500 ms und >= 80 ms, Gates wie CAVE10 bzw. "
              "Up-Handler/CAVE2, Bremse 300 ms, hoechstens 2 Versuche je S1-Druck); die Huelle ruft FUN_02316a4c nach hp_tick_c "
              "(Stack Hook-sp - 32, wie FUN_0231857c -> FUN_02316eac -> FUN_02316a4c); Sprungtabelle 0x02AA2000 unveraendert; "
              "ersetzt HPDC")
DESC_FD3SN2 = ("C-Blob 1.80 nummerierte Diagnose-Dateien (zig, tools/hp/hp_file.c -DHP_POLL): wie FD3SN, aber Diagnoseblock-Layout 2 "
               "(Kopf L:2) und drei Zeilen PA1..PA3 (Poll-Aktion) in HPDGnnnn.TXT; FD3Dnnnn/FD3Cnnnn und Nummernlogik "
               "unveraendert; Einsprung 0x02AE0000 (HMENS); ersetzt FD3SN")
PA = RH
T_POLLS, T_GAP, T_HOLD, T_BRAKE, T_MAX = RH.HP_PA_POLLS, RH.HP_PA_GAP_MS, RH.HP_PA_HOLD_MS, RH.HP_PA_BRAKE_MS, RH.HP_PA_MAXTRY


# ===========================================================================
# Bau
# ===========================================================================
def build_hooks():
    v = e2.zig("version", capture=True).stdout.strip()
    assert v == F.ZIG_VERSION, f"zig {v} != {F.ZIG_VERSION}"
    elf = Path(tempfile.mkdtemp()) / "hpdc2.elf"
    e2.zig("cc", *e2.CFLAGS, "-DHP_POLL=1", "-I", str(HP_DIR), str(HP_DIR / "hp_hooks.c"), "-o", str(elf), "-T",
           str(HP_DIR / "hp_poll.ld"), "-Wl,--gc-sections", "-Wl,--entry=hpd_entry", capture=True)
    code, sym = H._text(elf.read_bytes(), ADDR)
    assert sym["hpd_entry"] == ADDR and len(code) <= SLOT
    return code, sym


def build_file():
    elf = Path(tempfile.mkdtemp()) / "fd3sn2.elf"
    e2.zig("cc", *F.CFLAGS, *H.file_defines(), "-DHP_POLL=1", "-I", str(F.FD3_DIR), "-I", str(HP_DIR), str(HP_DIR / "hp_file.c"),
           "-o", str(elf), "-T", str(HP_DIR / "hp_file.ld"), "-Wl,--gc-sections", "-Wl,--entry=hpf_entry", capture=True)
    code, sym = H._text(elf.read_bytes(), FADDR)
    assert sym["hpf_entry"] == FADDR and len(code) <= FSLOT
    return code, sym


# Huellen: Down / Up / op wie 1.76 (H.VENEER_SRC), nur die Periodik-Huelle ist neu
VENEER_TICK = """
tick:
    push  {{r0, r1, r2, r3, ip, lr}}
    mrs   r2, apsr
    push  {{r2, r4}}
    bl    {c_tick}
    movs  r4, r0
    beq   tick1
    mov   r2, r1
    mov   r1, r4
    ldr   r0, [sp, #8]
    bl    {fwop}
    ldr   r0, [sp, #8]
    mov   r1, r4
    bl    {c_post}
tick1:
    pop   {{r2, r4}}
    msr   apsr_nzcvq, r2
    pop   {{r0, r1, r2, r3, ip, lr}}
    b     {da5e4}
"""


def veneer_src():
    a, b = H.VENEER_SRC.index("tick:"), H.VENEER_SRC.index("op:")
    return H.VENEER_SRC[:a] + VENEER_TICK.strip("\n") + "\n" + H.VENEER_SRC[b:]


def check_veneer(code, sym):
    """Sprungtabelle + Huellen bytegenau gegen die Quelle (keystone); Down/Up/op-Huelle == 1.76 bis auf die bl-Ziele."""
    end = min(sym[n] for n in ("hp_down_c", "hp_up_c", "hp_tick_c", "hp_op_c", "hp_get", "hp_tick_post"))
    src = veneer_src().format(down="down", up="up", tick="tick", op="op", c_down=f"{sym['hp_down_c']:#x}",
                              c_up=f"{sym['hp_up_c']:#x}", c_tick=f"{sym['hp_tick_c']:#x}", c_op=f"{sym['hp_op_c']:#x}",
                              c_post=f"{sym['hp_tick_post']:#x}", fwop=f"{FW_P['op']:#x}", caved=f"{FW_P['caved']:#x}",
                              da5e4=f"{FW_P['da5e4']:#x}", df03c=f"{FW_P['df03c']:#x}")
    exp = s14.asm(src, ADDR)
    assert len(exp) == end - ADDR, (len(exp), end - ADDR)
    assert code[:len(exp)] == exp, "Huellen != Quelle"
    for k, nm in enumerate(("hpd_v_down", "hpd_v_up", "hpd_v_tick", "hpd_v_op")):
        assert s14.branch_target(code[4 * k:4 * k + 4], ADDR + 4 * k)[0] == sym[nm]
    # Vergleich mit HPDC (1.76) aus apply_patch: Sprungtabelle-Eintraege 0/1 und Down-/Up-Huelle wortgleich bis auf bl-Felder
    from apply_patch import PATCHES
    old = PATCHES["HPDC"][2]
    nd = (sym["hpd_v_tick"] - ADDR) // 4
    for k in list(range(0, 2)) + list(range(4, nd)):
        wo, wn = struct.unpack_from("<I", old, 4 * k)[0], struct.unpack_from("<I", code, 4 * k)[0]
        is_bl = (wo & 0x0F000000) == 0x0B000000
        assert wo == wn or (is_bl and (wn & 0xFF000000) == (wo & 0xFF000000)), f"Huelle Wort {k}: {wo:#x} / {wn:#x}"
    return end


def build():
    fw_facts()
    hcode, hsym = build_hooks()
    vend = check_veneer(hcode, hsym)
    hinfo = H.audit(hcode, ADDR, hsym["__hpd_code_end"], FW_P.values(), veneer_end=vend, name="HPDC2")
    assert hsym["__hpd_code_end"] - ADDR == len(hcode), "HPDC2: Daten hinter dem Code"
    audit_calls(hcode, hsym, vend)
    fcode, fsym = build_file()
    finfo = H.audit(fcode, FADDR, fsym["__hpf_code_end"], S.FW.values(), name="FD3SN2")
    hinfo["sym"], finfo["sym"] = hsym, fsym
    return {"HPDC2": (ADDR, hcode, DESC_HPDC2), "FD3SN2": (FADDR, fcode, DESC_FD3SN2)}, hinfo, finfo


def audit_calls(code, sym, vend):
    """FUN_02316a4c (fw_op) wird im ganzen Blob genau einmal angesprungen: aus der Periodik-Huelle, per bl. FUN_026f71b4 genau
    einmal (aus hp_poll_act bzw. dem dorthin eingebetteten Code, nicht aus Down/Up/op)."""
    from capstone import Cs, CS_ARCH_ARM, CS_MODE_ARM
    md = Cs(CS_ARCH_ARM, CS_MODE_ARM)
    hits = {FW_P["op"]: [], FW_P["f71b4"]: []}
    for i in md.disasm(code, ADDR):
        if i.mnemonic.startswith("b") and i.op_str.startswith("#"):
            t = int(i.op_str[1:], 16)
            if t in hits:
                hits[t].append((i.address, i.mnemonic))
    assert len(hits[FW_P["op"]]) == 1 and hits[FW_P["op"]][0][1] == "bl" and sym["hpd_v_tick"] <= hits[FW_P["op"]][0][0] < sym["hpd_v_op"], \
        f"fw_op: {hits[FW_P['op']]}"
    assert len(hits[FW_P["f71b4"]]) == 1 and hits[FW_P["f71b4"]][0][0] >= vend, f"fw_f71b4: {hits[FW_P['f71b4']]}"
    funcs = sorted(v for k, v in sym.items() if k.startswith("hp_") and ADDR <= v < ADDR + len(code))
    a = hits[FW_P["f71b4"]][0][0]
    owner = max(f for f in funcs if f <= a)
    assert owner in (sym.get("hp_poll_act", -1), sym["hp_tick_c"]), f"fw_f71b4 aus {owner:#x}"


def version_entries():
    out = {}
    for n, d in VERSIONS.items():
        out[f"VN{n}A"] = (0x0200011C, b"\x0c", bytes([n]), f"Binaeres Versionsfeld KopieA: 1.{n} ({d})")
        out[f"VN{n}B"] = (0x0202001C, b"\x0c", bytes([n]), f"Binaeres Versionsfeld KopieB: 1.{n}")
        out[f"V{n}A"] = (0x02000166, b"12", str(n).encode(), f"ASCII KopieA: Menue 'Ver:1.{n}'")
        out[f"V{n}B"] = (0x02020066, b"12", str(n).encode(), f"ASCII KopieB: 1.{n}")
    return out


# ===========================================================================
# Firmware-Fakten (opcode-genau, Basis s76 und Original)
# ===========================================================================
def fw_facts(full=False):
    from apply_patch import PATCHES
    org = (ROOT / "build/fwdc230b_dec.bin").read_bytes()
    b76 = (ROOT / f"build/fwdc230b_dec_{BASE_TAG}.bin").read_bytes()
    assert len(org) == len(b76) == 0x100F000
    o = lambda a, n=4: org[a - ROM_BASE:a - ROM_BASE + n]
    s = lambda a, n=4: b76[a - ROM_BASE:a - ROM_BASE + n]
    u = lambda a: struct.unpack("<I", o(a))[0]
    hx = lambda a, n=4: s(a, n).hex()
    bl = H.bl
    tg = lambda a, img=None: s14.branch_target((img or s)(a) if img else s(a), a)[0]
    # ---- Basis s76: Hooks zeigen auf die Sprungtabelle, HPDC/FD3SN wie apply_patch, Rest des Slots frei
    for nm, (addr, _orig, _b74, tgt, _d) in H.HOOKS.items():
        assert s(addr) == bl(addr, tgt) == PATCHES[nm][2], f"{nm} in s76"
    for nm, a in (("HPDC", ADDR), ("FD3SN", FADDR)):
        blob = PATCHES[nm][2]
        assert PATCHES[nm][0] == a and s(a, len(blob)) == blob, f"{nm} in s76 != apply_patch"
    n = len(PATCHES["HPDC"][2])
    assert s(ADDR + n, SLOT - n) == b"\xff" * (SLOT - n), "Slot 0x02AA2000 hinter HPDC nicht frei"
    n = len(PATCHES["FD3SN"][2])
    assert s(FADDR + n, 0x02B00000 - FADDR - n) == b"\xff" * (0x02B00000 - FADDR - n)
    # ---- CAVE10 (Stufe 14, H-READY) in s76: Bedingungen und Aufruf, die der Poll uebernimmt
    c10 = PATCHES["CAVE10"]
    assert c10[0] == 0x02AA1400 and s(0x02AA1400, len(c10[2])) == c10[2], "CAVE10 in s76"
    assert hx(0x02AA1408) == "1351d4e5" and hx(0x02AA1428, 8) == "6801d4e5000050e3"         # 0x113, 0x168 == 0
    assert hx(0x02AA1434, 8) == "f000d4e5010050e3" and hx(0x02AA1440, 8) == "f300d4e5000050e3"  # f0 == 1, f3 != 0
    assert hx(0x02AA144C, 8) == "080094e5000050e3" and hx(0x02AA1458, 8) == "b40094e5000050e3"  # ctrl, cam != 0
    order = [(0x02AA1468, 0x026DE9D4, "1a"), (0x02AA1478, 0x026DE600, "1a"), (0x02AA1488, 0x026DF3D4, "1a"),
             (0x02AA1498, 0x026DE328, "1a"), (0x02AA14A8, 0x026DE918, "1a"), (0x02AA14B8, 0x026F3BA8, "1a"),
             (0x02AA14C8, 0x026F6F1C, "1a"), (0x02AA14DC, 0x026FF660, "0a"), (0x02AA14F0, 0x026FF660, "1a")]
    for a, t, cc in order:                               # bl Getter; cmp r0,#0; bne/beq Ausgang 0x02AA1518
        assert s(a) == bl(a, t) and hx(a + 4) == "000050e3" and s(a + 8)[3:].hex() == cc and tg(a + 8) == 0x02AA1518, hex(a)
    assert hx(0x02AA14D4, 8) == "0000a0e30010a0e3" and hx(0x02AA14E8, 8) == "0100a0e30010a0e3"   # isOn(0,0), isOn(1,0)
    assert hx(0x02AA14FC) == "b40094e5" and s(0x02AA1500) == bl(0x02AA1500, 0x026F71B4)
    assert hx(0x02AA1504, 12) == "ff2000e20410a0e30400a0e1" and s(0x02AA1510) == bl(0x02AA1510, 0x02316A4C)   # op4, Stufe & 0xff
    # FUN_026f71b4: Setting 0x93 -> 1..4 (liest nur ueber FUN_026f1a50(cam, 0x93))
    assert o(0x026F71B4, 16).hex() == "10402de90140a0e39310a0e3" + bl(0x026F71C0, 0x026F1A50).hex()
    assert o(0x026F71EC, 8).hex() == "0400a0e11080bde8"
    # ---- Schliessen wie der Up-Handler: Gates 0x023243BC..F8 (H.fw_facts), HS3C -> CAVE2 (MF) -> op3
    assert s(0x023243C0, 0x90 - 0xC) == o(0x023243C0, 0x90 - 0xC), "Up-Handler bis 0x02324450 in s76 == Original"
    assert hx(0x02324450, 16) == "f030d4e5040053e3000055030c00000a" and tg(0x0232445C) == 0x02324494
    assert tg(0x02324494) == 0x02AA0020
    assert hx(0x02AA0020, 0x24) == ("b40094e5" + bl(0x02AA0024, 0x026F6F1C).hex() + "000050e37080bd18" + "0400a0e10310a0e30020a0e3"
                                    "7040bde8" + "81dae1ea") and tg(0x02AA0040) == 0x02316A4C
    # HS1M/CAVE11 (S1-Down bei offener Lupe tut in MF nichts): Voraussetzung dafuer, dass ein verspaeteter Down nach dem
    # Poll-Oeffnen nicht wieder schliesst
    assert tg(0x0232362C) == 0x02AA1600 and hx(0x02AA1600, 4) == "b40094e5" and s(0x02AA1604) == bl(0x02AA1604, 0x026F6F1C)
    assert hx(0x02AA1608, 4) == "000050e3" and tg(0x02AA160C) == 0x023234DC and tg(0x02AA1610) == 0x02323714
    # ---- FUN_02316a4c: Rahmen 0x30 + 0xD00, op-Tabelle, was op3/op4 schreiben (Original == s76 an diesen Stellen)
    def ob(a, n=4):
        assert o(a, n) == s(a, n), f"s76 != Original bei {a:#x}"
        return o(a, n).hex()
    assert ob(0x02316A4C, 12) == "f74f2de90040a0e10ddc4de2"
    assert ob(0x02316B4C, 12) == "040d9de50e0050e300f18f30"                                    # op-Tabelle (op < 14)
    assert tg(0x02316B68) == 0x02316CB8 and tg(0x02316B6C) == 0x02316BC0 and ob(0x02316B68, 8)  # op3, op4
    assert ob(0x02316BC0, 8) == "05005be39f00002a" and ob(0x02316C8C, 4) == "b0b1cae1"         # Stufe < 5; 0x110 = Stufe
    assert ob(0x02316D14, 16) == "f000d4e50050a0e3040050e3b001dae1"                            # f0 == 4?
    assert ob(0x02316D34, 8) == "0400a0e3f000c4e5" and ob(0x02316DCC, 8) == "000050e3f050c405"  # f0 = 4 / f0 = 0
    assert ob(0x02316D68, 16) == "580194e5230050e32300a01358018415"                            # 0x158 = 0x23
    assert ob(0x02316DF8, 4) == "0f01c4e5" and ob(0x02316E08, 12) == "1251c4850100a0931201c495"  # 0x10f, 0x112
    # ---- Praezedenz im SELBEN Rahmen: die Periodik ruft selbst FUN_02316eac (0x023185B8), das ohne weiteren Stack
    #      (push 8 Register = 32 B) FUN_026de868 (synchroner Befehl ueber FUN_026de354) und FUN_02316a4c(this, 3, 0) ruft.
    assert s(0x0231857C, 0x1B8)[:12] == o(0x0231857C, 12) and s(0x0231858C, 0x1A8) == o(0x0231858C, 0x1A8)
    assert o(0x0231857C, 4).hex() == "7c402de9" and o(0x02318730, 4).hex() == "7c80bde8"          # push/pop {r2-r6,lr}
    assert o(0x023185B8) == bl(0x023185B8, 0x02316EAC) and o(0x02316EAC, 4).hex() == "fc412de9"   # push {r2-r8,lr} = 32 B
    assert o(0x02316F78) == bl(0x02316F78, 0x026DE868) and o(0x026DE8AC) == bl(0x026DE8AC, 0x026DE354)
    assert o(0x02316F8C, 12).hex() == "0020a0e30310a0e30400a0e1" and o(0x02316F98) == bl(0x02316F98, 0x02316A4C)
    assert o(0x02316EE8, 8).hex() == "0010a0e30100a0e3" and o(0x02316EF0) == bl(0x02316EF0, 0x026FF660)   # isOn(1,0) dort
    from capstone import Cs, CS_ARCH_ARM, CS_MODE_ARM
    md = Cs(CS_ARCH_ARM, CS_MODE_ARM)
    for i in md.disasm(o(0x02316EB0, 0x02316F9C - 0x02316EB0), 0x02316EB0):               # kein weiterer Stack bis zum op-Aufruf
        assert not (i.mnemonic.startswith(("push", "stm")) or ("sp" in i.op_str.split(",")[0] and i.mnemonic != "cmp")), \
            f"FUN_02316eac aendert sp bei {i.address:#x}"
    # Felder, die FUN_0231857c ueber r4 (this) anspricht — op3/op4 schreiben davon nur f0 (0xf0) und 0x158
    offs = set()
    for i in md.disasm(o(0x0231857C, 0x1B8), 0x0231857C):
        mm = re.search(r"\[r4(?:, #(0x[0-9a-f]+|\d+))?\]", i.op_str)
        if mm:
            offs.add(int(mm.group(1) or "0", 0))
    assert offs == {0, 8, 0x102, 0x120, 0x13D, 0x142, 0x14C, 0x158, 0x160, 0xF0}, sorted(hex(x) for x in offs)
    wr142 = []
    for a in range(0x0230C000, 0x0232B000, 4):                                           # 0x142 schreiben nur Ctor/Create/Periodik
        w, = struct.unpack_from("<I", org, a - ROM_BASE)
        if (w & 0x0FF00FFF) == 0x05C00142:
            wr142.append(a)
    assert wr142 == [0x0230CB4C, 0x02316418, 0x02318590], [hex(x) for x in wr142]
    # ---- Kein Wiedereintritt: FUN_0231857c hat keinen direkten Aufrufer, die Adresse steht nur in der vtable
    lit = [a for a in range(ROM_BASE, ROM_BASE + 0x1000000, 4) if org[a - ROM_BASE:a - ROM_BASE + 4] == struct.pack("<I", 0x0231857C)]
    assert lit == [H.LV_VT + 0xB8], [hex(x) for x in lit]
    if full:
        for img in (org, b76):
            for a in range(0x02100000, 0x02A00000, 4):
                w, = struct.unpack_from("<I", img, a - ROM_BASE)
                if (w & 0x0E000000) == 0x0A000000 and (w >> 28) != 0xF:
                    off = w & 0xFFFFFF
                    off -= (off & 0x800000) << 1
                    assert a + 8 + (off << 2) != 0x0231857C, f"direkter Sprung nach FUN_0231857c von {a:#x}"
    # ---- Task-Kontext: FUN_02317b40 ruft den synchronen Befehl an die Tasten-/Fenster-Task (FUN_026ff324 -> FUN_026fef58,
    #      wartet ohne Timeout) nur bei param_2 == 0; die Notify-/Aktivierungs-Aufrufer uebergeben 0, die Tasten-Handler 1
    assert o(0x02317E00, 12).hex() == "14009de5000050e30400001a" and o(0x02317E1C) == bl(0x02317E1C, 0x026FF324)
    for a in (0x02319458, 0x0231807C, 0x02318C98, 0x02317314, 0x023194D0, 0x02319618):
        assert o(a).hex() == "0010a0e3", hex(a)                                         # mov r1,#0
    assert o(0x02324328, 4).hex() == "0120a0e3" and o(0x02324330, 4).hex() == "0210a0e1" and o(0x02324334) == bl(0x02324334, 0x02317B40)
    assert o(0x023244F0, 4).hex() == "0120a0e3" and o(0x023244F8, 4).hex() == "0210a0e1" and tg(0x02324500, o) == 0x02317B40
    assert u(0x026FFB34) == 0x02A5461C and u(0x02A5461C) == 0xFFFFFFFF                    # Wartezeit FUN_026fef58: ohne Timeout
    assert o(0x026FF028) == bl(0x026FF028, 0x0270C408)
    # Befehlskanal: FUN_026de354 nimmt zuerst den Mutex ctrl+0x1300 -> Befehle aus zwei Tasks sind serialisiert
    assert o(0x026DE374, 8).hex() == "130c86e2" + bl(0x026DE378, 0x02704038).hex() and o(0x026DF060) == bl(0x026DF060, 0x026DE354)
    # ---- Ursache des Down-Verlusts (nur Beleg des Mechanismus, kein Patch): Tastenereignisse sind Nachrichten (Code 1) an
    #      die Fenster-Task; nach JEDER verteilten Nachricht verwirft FUN_027da734 alle wartenden Nachrichten mit Code & 1
    assert o(0x02875AFC, 16).hex() == "081080e40120a0e3002080e51eff2fe1"                   # Tastennachricht: Code 1
    assert o(0x026FF478) == bl(0x026FF478, 0x027DA690)                                    # FUN_026ff410 stellt sie ein
    assert o(0x027DAAD0, 16).hex() == "1c00d4e5000050e30400a001" + "14ffff0b" and tg(0x027DAADC, o) == 0x027DA734
    assert o(0x027DA77C, 4).hex() == "0110a0e3" and o(0x027DA780) == bl(0x027DA780, 0x02875B30)
    assert o(0x027DA784, 12).hex() == "000050e300009de50a00000a" and o(0x027DA798) == bl(0x027DA798, 0x02875AD8) and \
        o(0x027DA79C) == bl(0x027DA79C, 0x02712844)                                       # Code & 1 -> freigeben
    assert o(0x02875B30, 16).hex() == "080090e5010010e00100a0131eff2fe1"
    # FUN_026d5f0c filtert nur Taste 0x1d (nicht S1): der vermutete Filter ist es nicht
    assert o(0x026D5F10, 4).hex() == "1d0051e3" and o(0x026D5F18, 8).hex() == "0150a0e30300001a"
    return True


def getter_check(n=4000, seed=5):
    """Die fuenf ctrl-Getter laufen echt aus dem ROM (unicorn) gegen die Rohfeld-Nachbildung der Referenz (H.g_busy usw.)."""
    from unicorn import Uc, UC_ARCH_ARM, UC_MODE_ARM, UC_PROT_READ, UC_PROT_EXEC, UC_PROT_ALL
    from unicorn.arm_const import UC_ARM_REG_R0, UC_ARM_REG_SP, UC_ARM_REG_LR
    rom = (ROOT / f"build/fwdc230b_dec_{BASE_TAG}.bin").read_bytes()[:0x1000000]
    uc = Uc(UC_ARCH_ARM, UC_MODE_ARM)
    uc.mem_map(ROM_BASE, 0x1000000, UC_PROT_READ | UC_PROT_EXEC)
    uc.mem_write(ROM_BASE, rom)
    uc.mem_map(0x40000000, 0x10000, UC_PROT_ALL)
    rnd = random.Random(seed)
    ctrl = 0x40001000
    fn = {"de9d4": (0x026DE9D4, lambda st: st["c14"] == 2), "de600": (0x026DE600, lambda st: st["c8"] == 4),
          "df3d4": (0x026DF3D4, H.g_busy), "de328": (0x026DE328, lambda st: 1 <= st["c13"] <= 4),
          "de918": (0x026DE918, lambda st: st["c14"] == 0xD or st["c11"] != 0)}
    hit = Counter()
    for _ in range(n):
        st = dict(c8=rnd.choice((0, 2, 2, 4, 6, 3, 255)), c13=rnd.choice((0, 0, 1, 2, 3, 4, 5, 255)),
                  c14=rnd.choice((0, 0, 2, 7, 0xD, 0x18, 0x102, 0x107, 0x10D, 0x118, rnd.getrandbits(32))),
                  c11=rnd.choice((0, 0, 1, 0x80)), c19=rnd.choice((0, 0, 1, 0x40)))
        uc.mem_write(ctrl, bytes(0x40))
        uc.mem_write(ctrl + 8, bytes([st["c8"]])); uc.mem_write(ctrl + 0x13, bytes([st["c13"]]))
        uc.mem_write(ctrl + 0x14, struct.pack("<I", st["c14"])); uc.mem_write(ctrl + 0x11, bytes([st["c11"]]))
        uc.mem_write(ctrl + 0x19, bytes([st["c19"]]))
        for nm, (a, py) in fn.items():
            uc.reg_write(UC_ARM_REG_R0, ctrl); uc.reg_write(UC_ARM_REG_SP, 0x4000F000); uc.reg_write(UC_ARM_REG_LR, 0x02000000)
            uc.emu_start(a, 0x02000000, count=200)
            got = uc.reg_read(UC_ARM_REG_R0) != 0
            assert got == bool(py(st)), (nm, st, got)
            hit[nm, got] += 1
    assert all(hit[nm, v] > 20 for nm in fn for v in (False, True)), hit
    return n * len(fn)


# ===========================================================================
# Referenz (Python, arbeitet auf dem Speicherbild): Diagnose-Teil = H.ref_tick (1.76), dazu die Poll-Aktion
# ===========================================================================
class Env(H.Env):
    """Stub-Antworten fuer EIN Ereignis. op_f0: {op: f0 nach dem Aufruf oder None = FUN_02316a4c tut nichts}."""
    def __init__(self, now=0, otm_ok=True, malloc=0, mf=0, f3ba8=0, s1=0, s2=0, stufe=4, op_f0=None):
        super().__init__(now, otm_ok, malloc, mf, f3ba8, s1, s2)
        self.stufe = stufe
        self.op_f0 = {4: 4, 3: 0} if op_f0 is None else op_f0

    def apply_op(self, wr8, this, op, arg):
        """Modell FUN_02316a4c fuer op3/op4 (nur die Felder, die die Hooks lesen)."""
        nf0 = self.op_f0.get(op)
        if nf0 is None:
            return
        wr8(this + 0xF0, nf0)
        wr8(this + 0x10F, op)
        wr8(this + 0x110, arg if op == 4 else 0)


def r_get2(m, env, create):
    """Wie H.r_get, aber Layout 2 (und der Blob verlangt die Layoutnummer)."""
    if not m.r32(MGR_GUARD) & 1:
        return 0
    lvs = m.r32(MGR_LVS)
    if lvs == 0 or not H.ptr_ok(lvs, 0xE000) or m.r32(lvs) != LVS_VT:
        return 0
    p, c = m.r32(lvs + RH.HP_OFF_PTR), m.r32(lvs + RH.HP_OFF_PCHK)
    if c == p ^ RH.HP_PTR_MAGIC and H.ptr_ok(p, RH.HP_SIZE) and m.r32(p) == RH.HP_MAGIC and m.r32(p + 4) == p and \
            m.r32(p + 8) == RH.HP_SIZE and m.r32(p + 12) == RH.HP_LAYOUT2:
        return p
    if not create:
        return 0
    st = m.r32(lvs + RH.HP_OFF_ASTAT)
    if st & 0xFF >= RH.HP_TRIES or st >> 8:
        return 0
    st += 1
    m.wr(lvs + RH.HP_OFF_ASTAT, 4, st)
    env.n_malloc += 1
    q = env.malloc
    if q == 0:
        return 0
    if not H.ptr_ok(q, RH.HP_SIZE):
        m.wr(lvs + RH.HP_OFF_ASTAT, 4, st | 0x100)
        return 0
    d, o = m.find(q, RH.HP_SIZE)
    d[o:o + RH.HP_SIZE] = bytes(RH.HP_SIZE)
    for off, v in ((4, q), (8, RH.HP_SIZE), (12, RH.HP_LAYOUT2), (RH.HP_H_TALLOC, env.t()), (RH.HP_H_STUCKN, RH.HP_STUCK_N),
                   (RH.HP_TK_DTMIN, M32), (RH.HP_PL_STATE, 2), (0, RH.HP_MAGIC)):
        m.wr(q + off, 4, v)
    m.wr(lvs + RH.HP_OFF_PTR, 4, q)
    m.wr(lvs + RH.HP_OFF_PCHK, 4, q ^ RH.HP_PTR_MAGIC)
    return q


def cond_open(s, mf, f3b, s2, s1):
    """Bedingungen des Poll-Oeffnens: CAVE10 (0x113, 0x168, f0, f3, Zeiger, de9d4, de600, df3d4, de328, de918, f3ba8, MF, S1,
    !S2) + ctrl+8 == 2 + ctrl+0x14 == 0 (kein synchroner LV-Befehl unterwegs)."""
    return bool(s["ok"] == 7 and s["c14"] == 0 and s1 and s["b113"] == 0 and s["b168"] == 0 and s["f0"] == 1 and s["f3"] != 0 and
                s["c14"] != 2 and s["c8"] != 4 and not H.g_busy(s) and not 1 <= s["c13"] <= 4 and
                not (s["c14"] == 0xD or s["c11"] != 0) and not f3b and mf == 0 and s2 == 0 and s["c8"] == 2)


def cond_close(s, mf, s1, flag):
    """Up-Handler: f3 != 0, !de9d4, !de600, !busy, f0 == 4 (HS3C), MF (CAVE2); dazu Merker, S1 los, ctrl+0x14 == 0."""
    return bool(s["ok"] == 7 and s["c14"] == 0 and flag and not s1 and s["f0"] == 4 and s["f3"] != 0 and s["c14"] != 2 and s["c8"] != 4 and
                not H.g_busy(s) and mf == 0)


def ref_tick2(m, env, this):
    """Rueckgabe (Ereignisliste | None, op-Aufruf (this, op, arg) | None). Aendert m (inkl. Modell des op-Aufrufs)."""
    b0 = r_get2(F.copy_mem(m), Env(malloc=env.malloc), False)
    prev = m.r32(b0 + RH.HP_PL_STATE) if b0 else 2
    res = H.ref_tick(m, env, this)                      # Diagnose-Teil 1.76 (H.r_get ist auf r_get2 umgestellt)
    if res is None:
        return None, None
    b = r_get2(m, env, False)
    assert b
    R, W = (lambda o: m.r32(b + o)), (lambda o, v: m.wr(b + o, 4, v))
    s = H.r_read(m, this)
    s1, now, have = int(env.s1 != 0), env.t(), env.otm_ok
    tot = R(RH.HP_TK_TOTAL)
    allok, open4 = s["ok"] == 7, bool(s["ok"] & 1) and s["f0"] == 4
    # was der Diagnose-Teil gelesen hat (bestimmt mf/S2/f3ba8 in den Ringeintraegen)
    diag = (s1 and prev == 0) or (not s1 and prev == 1) or (s1 and s["ok"] & 1 and s["f0"] == 1)
    mf, f3b, s2 = 0xFF, 0, 0xFF
    if diag:
        mf, f3b = H.r_getters(s, env)
        s2 = int(env.s2 != 0)
    flag, latch = R(PA.HP_PA_FLAG) == 1, R(PA.HP_PA_LATCH)
    if not open4:
        flag = False
    if open4 and allok and mf == 0xFF and (not flag if s1 else flag):
        mf = env.mf & 0xFF
    if open4 and allok and s1 and mf == 0:
        flag = True
    W(PA.HP_PA_FLAG, int(flag))
    if not s1:
        W(PA.HP_PA_TRIES, 0)
        latch &= ~2
    if s1 or not flag:
        W(PA.HP_PA_CTRIES, 0)
        latch &= ~4
    braked = R(PA.HP_PA_HAVE) == 1 and (now - R(PA.HP_PA_LASTT)) & M32 < T_BRAKE
    if not braked:
        latch &= ~1
    qo = have and cond_open(s, mf, f3b, s2, s1)
    qc = have and cond_close(s, mf, s1, flag)

    def run(off, q):
        if not q:
            W(off, 0)
            return False
        n, t0, t1 = R(off), R(off + 4), R(off + 8)
        if n == 0 or (now - t1) & M32 >= T_GAP:
            n, t0 = 1, now
        elif n < 0xFFFF:
            n += 1
        W(off, n); W(off + 4, t0); W(off + 8, now)
        return n >= T_POLLS and (now - t0) & M32 >= T_HOLD
    due_o, due_c = run(PA.HP_PA_OQN, qo), run(PA.HP_PA_CQN, qc)
    call, ev = None, list(res)
    if due_o or due_c:
        toff, lbit, cnt_lim, gch = (PA.HP_PA_TRIES, 2, PA.HP_PA_OLIM, "o") if due_o else (PA.HP_PA_CTRIES, 4, PA.HP_PA_CLIM, "c")
        tries = R(toff)
        log = lambda kind, gate: H.r_ev(m, b, RH.HP_RING_PL, RH.HP_N_PL, RH.HP_PL_SEQ, env.t(), kind, gate, s, mf, s1, s2, f3b, tot)
        if tries >= T_MAX:
            if not latch & lbit:
                latch |= lbit
                H.r_inc(m, b + cnt_lim)
                log("L", gch)
                ev.append(("L", gch))
        elif braked:
            if not latch & 1:
                latch |= 1
                H.r_inc(m, b + PA.HP_PA_BRAKE)
                log("B", gch)
                ev.append(("B", gch))
        else:
            op = 4 if due_o else 3
            W(toff, tries + 1); W(PA.HP_PA_LASTT, now); W(PA.HP_PA_HAVE, 1); W(PA.HP_PA_LASTOP, op)
            W(PA.HP_PA_OQN, 0); W(PA.HP_PA_CQN, 0)
            H.r_inc(m, b + (PA.HP_PA_OPEN if due_o else PA.HP_PA_CLOSE))
            log("A" if due_o else "Z", chr(0x31 + tries))
            ev.append(("A" if due_o else "Z", tries + 1))
            call = (this, op, env.stufe & 0xFF if due_o else 0)
    W(PA.HP_PA_LATCH, latch)
    if call:                                            # Huelle: FUN_02316a4c, danach hp_tick_post
        env.apply_op(lambda a, v: m.wr(a, 1, v), *call)
        if r_get2(m, env, False) and H.ptr_ok(this, 0x170):
            f0 = m.r8(this + 0xF0)
            if call[1] == 4:
                W(PA.HP_PA_FLAG, 1) if f0 == 4 else H.r_inc(m, b + PA.HP_PA_OFAIL)
            else:
                W(PA.HP_PA_FLAG, 0) if f0 != 4 else H.r_inc(m, b + PA.HP_PA_CFAIL)
    return ev, call


@contextlib.contextmanager
def layout2():
    """Stellt die Referenzen der Stufe 1.76 (Modul H) fuer die Dauer der Tests auf Layout 2 / Basis s76 um."""
    keep = (H.r_get, RH.HP_LAYOUT, RH.ROWS, H.NL_HP_MAX, H.BASE_TAG)
    H.r_get, RH.HP_LAYOUT, RH.ROWS, H.BASE_TAG = r_get2, RH.HP_LAYOUT2, RH.ROWS + RH.ROWS2, BASE_TAG
    H.NL_HP_MAX = keep[3] + len(RH.ROWS2)
    try:
        yield
    finally:
        H.r_get, RH.HP_LAYOUT, RH.ROWS, H.NL_HP_MAX, H.BASE_TAG = keep


# ===========================================================================
# Emulator: Image s76 mit HPDC2 im Slot; gestartet AN der Hook-Adresse im Firmware-Code, gestoppt beim Folgebefehl.
# CAVED und die ctrl-Getter laufen echt (ROM); otm/malloc/MF/f3ba8/isOn/df03c/FUN_026f71b4/FUN_02316a4c sind Modelle,
# die r1-r3/ip (und bei FUN_02316a4c die Flags) zerstoeren.
# ===========================================================================
SP0 = H.SP0
HLAY, HOOK_AT = H.HLAY, H.HOOK_AT
STUBS = ("otm", "malloc", "is_af", "f3ba8", "ison", "df03c", "op", "f71b4")


class PEmu:
    def __init__(self, hcode, lay):
        from unicorn import Uc, UC_ARCH_ARM, UC_MODE_ARM, UC_PROT_READ, UC_PROT_EXEC, UC_PROT_ALL
        rom = bytearray((ROOT / f"build/fwdc230b_dec_{BASE_TAG}.bin").read_bytes()[:0x1000000])
        put = lambda a, b: rom.__setitem__(slice(a - ROM_BASE, a - ROM_BASE + len(b)), b)
        put(ADDR, b"\xff" * SLOT)
        put(ADDR, hcode)
        for nm, (addr, _o, _b, tgt, _d) in H.HOOKS.items():
            assert rom[addr - ROM_BASE:addr - ROM_BASE + 4] == H.bl(addr, tgt), nm       # Hook-Worte bleiben bytegleich
        for k in STUBS:
            put(FW_P[k], bytes.fromhex("1eff2fe1"))
        self.uc = uc = Uc(UC_ARCH_ARM, UC_MODE_ARM)
        uc.mem_map(ROM_BASE, 0x1000000, UC_PROT_READ | UC_PROT_EXEC)
        uc.mem_write(ROM_BASE, bytes(rom))
        uc.mem_map(0x40000000, 0x00600000, UC_PROT_ALL)
        uc.mem_map(e2.STK_LO, 0x110000, UC_PROT_ALL)
        for b0, sz in lay["maps"]:
            uc.mem_map(b0, sz, UC_PROT_ALL)

    def run(self, m, kind, env, regs, flags, opx=None):
        from unicorn import UC_HOOK_CODE, UC_HOOK_MEM_WRITE, UC_HOOK_MEM_UNMAPPED
        from unicorn.arm_const import (UC_ARM_REG_R0, UC_ARM_REG_R12, UC_ARM_REG_SP, UC_ARM_REG_LR, UC_ARM_REG_PC,
                                       UC_ARM_REG_CPSR)
        uc = self.uc
        for base, d in m.reg.items():
            uc.mem_write(base, bytes(d))
        out = dict(calls=[], writes=[], errs=[], n_malloc=0, df=None, op=[])
        rd = lambda k: uc.reg_read(UC_ARM_REG_R0 + k)

        def junk(u, r0):
            for k, v in ((1, 0xDEAD0001), (2, 0xDEAD0002), (3, 0xDEAD0003)):
                u.reg_write(UC_ARM_REG_R0 + k, v)
            u.reg_write(UC_ARM_REG_R12, 0xDEAD000C)
            u.reg_write(UC_ARM_REG_R0, r0 & M32)

        def on_code(u, a, size, _):
            r = [rd(k) for k in range(4)]
            sp = u.reg_read(UC_ARM_REG_SP)
            if a != FW_P["df03c"] or kind == "O":
                assert sp % 8 == 0, f"sp {sp:#x} am Firmware-Aufruf {a:#x} nicht 8-Byte-ausgerichtet"
            if a == FW_P["otm"]:
                out["calls"].append("otm")
                if env.otm_ok:
                    u.mem_write(r[0], struct.pack("<II", 0, env.now & M32))
                    junk(u, 0)
                else:
                    junk(u, 0xFFFFFFEF)
            elif a == FW_P["malloc"]:
                assert (r[0], r[1], r[2]) == (0, RH.HP_SIZE, 0), f"malloc-Argumente {r}"
                out["n_malloc"] += 1
                junk(u, env.malloc)
            elif a in (FW_P["is_af"], FW_P["f3ba8"], FW_P["f71b4"]):
                nm = {FW_P["is_af"]: "is_af", FW_P["f3ba8"]: "f3ba8", FW_P["f71b4"]: "f71b4"}[a]
                out["calls"].append((nm, r[0]))
                junk(u, {"is_af": env.mf, "f3ba8": env.f3ba8, "f71b4": env.stufe}[nm])
            elif a == FW_P["ison"]:
                assert r[1] == 0 and r[0] in (0, 1), f"isOn({r[0]},{r[1]})"
                out["calls"].append(("ison", r[0]))
                junk(u, env.s2 if r[0] else env.s1)
            elif a == FW_P["df03c"]:
                assert out["df"] is None, "FUN_026df03c zweimal"
                out["df"] = (tuple(r), sp)
                if opx[1] is not None:
                    u.mem_write(regs[0] + 8, bytes([opx[1]]))
                junk(u, opx[0])
            elif a == FW_P["op"]:
                out["op"].append((r[0], r[1], r[2], sp, u.reg_read(UC_ARM_REG_LR)))
                env.apply_op(lambda adr, v: u.mem_write(adr, bytes([v])), r[0], r[1], r[2])
                junk(u, 0xDEAD0000)
                u.reg_write(UC_ARM_REG_CPSR, 0x1F | ((~flags) & 0xF) << 28)     # Flags zerstoeren
        hs = [uc.hook_add(UC_HOOK_CODE, on_code, begin=FW_P[k], end=FW_P[k]) for k in STUBS]
        hs.append(uc.hook_add(UC_HOOK_MEM_WRITE, lambda u, acc, a, n, v, d: out["writes"].append((a, n))))
        hs.append(uc.hook_add(UC_HOOK_MEM_UNMAPPED, lambda u, acc, a, n, v, d: out["errs"].append((acc, hex(a))) or False))
        cnt = [0]
        hs.append(uc.hook_add(UC_HOOK_CODE, lambda u, a, sz, d: cnt.__setitem__(0, cnt[0] + 1), begin=ADDR, end=ADDR + SLOT))
        uc.reg_write(UC_ARM_REG_CPSR, 0x1F | flags << 28)
        for k, v in enumerate(regs):
            uc.reg_write(UC_ARM_REG_R0 + k, v)
        uc.reg_write(UC_ARM_REG_SP, SP0)
        uc.reg_write(UC_ARM_REG_LR, 0x0BADBAD0)
        at = HOOK_AT[kind]
        uc.ctl_remove_cache(ROM_BASE, ROM_BASE + 0x1000000)
        try:
            uc.emu_start(at, at + 4, count=200000)
        except Exception as ex:                      # noqa: BLE001
            out["errs"].append(str(ex))
        for h in hs:
            uc.hook_del(h)
        out["pc"], out["sp"] = uc.reg_read(UC_ARM_REG_PC), uc.reg_read(UC_ARM_REG_SP)
        out["regs"] = [rd(k) for k in range(13)]
        out["flags"] = uc.reg_read(UC_ARM_REG_CPSR) >> 28
        out["insn"] = cnt[0]
        for base, d in m.reg.items():
            d[:] = bytes(uc.mem_read(base, len(d)))
        return out


def check_tick(out, m, this, regs, flags, call, ctx, vt):
    """Vertrag der Periodik-Hook-Stelle, auch wenn der Poll FUN_02316a4c ruft."""
    assert not out["errs"] and out["pc"] == HOOK_AT["T"] + 4 and out["sp"] == SP0, (ctx, out["errs"], hex(out["pc"]))
    assert out["regs"][0] == m.r32(this + 0xB4), f"{ctx}: r0 != [this+0xb4]"
    assert out["regs"][1:4] == regs[1:4] and out["regs"][4:13] == regs[4:13], f"{ctx}: r1-r12"
    assert out["flags"] == flags, f"{ctx}: Flags"
    if call is None:
        assert out["op"] == [], f"{ctx}: unerwarteter op-Aufruf {out['op']}"
    else:
        assert len(out["op"]) == 1, f"{ctx}: op-Aufrufe {out['op']}, erwartet {call}"
        r0, r1, r2, sp, lr = out["op"][0]
        assert (r0, r1, r2) == call, f"{ctx}: FUN_02316a4c{(hex(r0), r1, r2)} != {call}"
        assert sp == SP0 - OP_DEPTH and vt[0] <= lr < vt[1], f"{ctx}: sp {SP0 - sp} B unter dem Hook / lr {lr:#x}"


def writes_ok(out, heap, L, kind, ctx):
    lo = SP0
    for a, sz in out["writes"]:
        if SP0 - 0x400 <= a < SP0:
            lo = min(lo, a)
            continue
        ok = (heap <= a and a + sz <= heap + RH.HP_SIZE) or (L + RH.HP_OFF_PTR <= a and a + sz <= L + RH.HP_OFF_FNUM) or \
             (kind == "D" and L + s14.DIAG_OFF <= a and a + sz <= L + s14.DIAG_OFF + 20)
        assert ok, f"{ctx}: schreibt {a:#x} ({sz})"
    return SP0 - lo


INV = lambda R_: [
    (R_(RH.HP_TK_DT, 12), R_(RH.HP_TK_DTN)), (R_(RH.HP_DN_GATE, 16), R_(RH.HP_DN_MF)),
    (R_(RH.HP_DN_MF) + R_(RH.HP_DN_AF), R_(RH.HP_DN_TOTAL)), (R_(RH.HP_UP_FATE, 8), R_(RH.HP_UP_TOTAL)),
    (R_(RH.HP_PL_FIX, 12), R_(RH.HP_PL_RISE)), (R_(RH.HP_PL_STOBS, 12), R_(RH.HP_PL_STUCK)),
    (R_(RH.HP_OP_SENT) + R_(RH.HP_OP_NOTSENT), R_(RH.HP_OP_TOTAL)), (R_(RH.HP_OP_ALL, 16), R_(RH.HP_OP_TOTAL)),
    (R_(RH.HP_OP_NS, 16), R_(RH.HP_OP_NOTSENT)), (R_(RH.HP_DN_SEQ), R_(RH.HP_DN_TOTAL)), (R_(RH.HP_UP_SEQ), R_(RH.HP_UP_TOTAL)),
    (R_(RH.HP_OP_SEQ), R_(RH.HP_OP_TOTAL)),
    # Poll-Ring: Flanken + 'haengt' + Poll-Aktionen + protokollierte Bremsen/Grenzen
    (R_(RH.HP_PL_SEQ), R_(RH.HP_PL_RISE) + R_(RH.HP_PL_FALL) + R_(RH.HP_PL_STUCK) + R_(PA.HP_PA_OPEN) + R_(PA.HP_PA_CLOSE) +
     R_(PA.HP_PA_BRAKE) + R_(PA.HP_PA_OLIM) + R_(PA.HP_PA_CLIM))]


def hmem(lay, heap_fill=None):
    m = H.hmem(lay)
    hreg = m.add(lay["heap"], RH.HP_SIZE)
    if heap_fill is not None:
        m.reg[hreg][:] = heap_fill
    L, TH, CT, CA = lay["lvs"], lay["this"], lay["ctrl"], lay["cam"]
    m.wr(MGR_GUARD, 4, 1); m.wr(MGR_LVS, 4, L); m.wr(L, 4, LVS_VT)
    m.wr(TH + 8, 4, CT); m.wr(TH + 0xB4, 4, CA)
    return m


GATE_VALS = {"f3": (1, 1, 0), "c8": (2, 2, 2, 0, 4, 6, 3), "c13": (0, 0, 0, 1, 3, 5), "c14": (0, 0, 0, 2, 7, 0xD, 0x18, 0x102),
             "c11": (0, 0, 1), "c19": (0, 0, 1), "b113": (0, 0, 1), "b168": (0, 0, 1), "f3ba8": (0, 0, 1, 0x100), "mov": (0, 1)}


def selftest_random(hcode, vt, n, seed):
    """Zusammenhaengende Zufallswelt je Adresslayout (Zustand bleibt ueber viele Ereignisse stehen, damit Folgen entstehen):
    ARM == Referenz (alle Speicherbereiche bytegenau, op-Aufruf mit Argumenten), Vertrag aller vier Hook-Stellen."""
    rnd = random.Random(seed)
    tot, worst = Counter(), dict(ins=0, ins_alloc=0, stk=0)
    sample = None
    for lname, lay in HLAY.items():
        emu = PEmu(hcode, lay)
        L, TH, CT, CA, heap = lay["lvs"], lay["this"], lay["ctrl"], lay["cam"], lay["heap"]
        for seq in range(max(3, n // 600)):
            m = hmem(lay, bytes(rnd.getrandbits(8) for _ in range(256)) * (RH.HP_SIZE // 256))
            scen = "ok" if seq == 0 else rnd.choice(["ok"] * 12 + ["fail3", "fail", "rej_hi", "rej_unal"])
            fails = {"ok": 0, "fail3": 3, "fail": 99, "rej_hi": 0, "rej_unal": 0}[scen]
            now = rnd.choice((0, 5000, 0xFFFFF000, rnd.getrandbits(32)))
            W = dict(f0=1, f3=1, mov=0, b10f=0, b110=0, b113=0, b168=0, c8=2, c13=0, c14=0, c11=0, c19=0, mf=0, f3ba8=0, s1=0, s2=0)
            corr_left, pace = 3, rnd.choice((33, 60, 92, 120))
            for i in range(600):
                # ---- Welt: meist ruhig (S1 bleibt ~20 Ereignisse stehen), Stoer-Zustaende heilen wieder aus
                if rnd.random() < 0.06: W["s1"] = rnd.choice((0, 1, 1, 0x100))
                if rnd.random() < 0.03: W["f0"] = rnd.choice((1, 1, 1, 1, 4, 4, 0, 5, 2, 3, 7))
                if rnd.random() < 0.01: W["mf"] = rnd.choice((0, 1, 0xFF, 0x100))
                elif rnd.random() < 0.2: W["mf"] = 0
                if rnd.random() < 0.015: W["s2"] = rnd.choice((1, 0x100))
                elif rnd.random() < 0.3: W["s2"] = 0
                if rnd.random() < 0.03:
                    k = rnd.choice(sorted(GATE_VALS))
                    W[k] = rnd.choice(GATE_VALS[k])
                elif rnd.random() < 0.25:
                    for k in GATE_VALS:
                        W[k] = GATE_VALS[k][0]
                for off, k in ((0xF0, "f0"), (0xF3, "f3"), (0xEF, "mov"), (0x10F, "b10f"), (0x110, "b110"), (0x113, "b113"), (0x168, "b168")):
                    m.wr(TH + off, 1, W[k])
                m.wr(CT + 8, 1, W["c8"]); m.wr(CT + 0x13, 1, W["c13"]); m.wr(CT + 0x14, 4, W["c14"])
                m.wr(CT + 0x11, 1, W["c11"]); m.wr(CT + 0x19, 1, W["c19"])
                kind = rnd.choice("TTTTTTTTTTTTDUO")
                # ---- Stoerungen
                fault = rnd.choices(["none", "guard", "lvs0", "lvsun", "vt", "magic", "chk", "ptrjunk", "layout"],
                                    [93, 1, 1, 1, 1, 1, 1, 1, 1])[0]
                if fault in ("magic", "chk", "ptrjunk", "layout"):
                    fault, corr_left = (fault, corr_left - 1) if corr_left > 0 else ("none", 0)
                save = (m.r32(MGR_GUARD), m.r32(MGR_LVS), m.r32(L))
                if fault == "guard": m.wr(MGR_GUARD, 4, rnd.choice((0, 2)))
                elif fault == "lvs0": m.wr(MGR_LVS, 4, 0)
                elif fault == "lvsun": m.wr(MGR_LVS, 4, L + 2 if kind == "D" else rnd.choice((L + 2, 0xC0000000, 0x3FFFF000)))
                elif fault == "vt": m.wr(L, 4, LVS_VT ^ 8)
                elif fault == "magic" and m.r32(L + RH.HP_OFF_PTR) == heap: m.wr(heap, 4, RH.HP_MAGIC ^ 1)
                elif fault == "layout" and m.r32(L + RH.HP_OFF_PTR) == heap: m.wr(heap + 12, 4, 1)                # Block der 1.76
                elif fault == "chk": m.wr(L + RH.HP_OFF_PCHK, 4, m.r32(L + RH.HP_OFF_PCHK) ^ 0x10)
                elif fault == "ptrjunk":
                    j = rnd.choice((heap + 0x100, 0xC0000000, 2, TH))
                    m.wr(L + RH.HP_OFF_PTR, 4, j); m.wr(L + RH.HP_OFF_PCHK, 4, j ^ RH.HP_PTR_MAGIC)
                ctrl_k = rnd.choices(["ok", "null", "unal", "hi", "lo"], [94, 2, 2, 1, 1])[0]
                cam_k = rnd.choices(["ok", "null", "unal", "hi", "lo"], [94, 2, 2, 1, 1])[0]
                this_k = rnd.choices(["ok", "unal"], [98, 2])[0]
                if kind == "D":
                    ctrl_k, cam_k, this_k = (ctrl_k if ctrl_k in ("ok", "null") else "ok"), (cam_k if cam_k in ("ok", "null") else "ok"), "ok"
                if kind == "O" and ctrl_k not in ("ok", "unal"):
                    ctrl_k = "ok"
                pv = lambda k, base: {"ok": base, "null": 0, "unal": base + 2, "hi": 0xC0000000, "lo": 0x3FFFFFFC}[k]
                m.wr(TH + 8, 4, pv(ctrl_k, CT)); m.wr(TH + 0xB4, 4, pv(cam_k, CA))
                this = TH + (2 if this_k == "unal" else 0)
                if this_k == "unal":
                    m.wr(this + 8, 4, CT); m.wr(this + 0xB4, 4, CA)
                # ---- Stub-Antworten
                now = (now + rnd.choice([pace] * 14 + [1, 3, pace + 20, 2 * pace, 240, 400, 499, 500, 501, 900, 1500])) & M32
                blk_valid = r_get2(F.copy_mem(m), Env(), False)
                mal = 0
                if not blk_valid:
                    st = m.r32(L + RH.HP_OFF_ASTAT)
                    if scen == "rej_hi": mal = rnd.choice((0xC0000000 - RH.HP_SIZE + 4, 0xC0000000, 0xFFFFF000, 0x3FFFE000))
                    elif scen == "rej_unal": mal = heap + rnd.choice((1, 2, 3))
                    elif (st & 0xFF) >= fails: mal = heap
                opm = rnd.choices([{4: 4, 3: 0}, {4: None, 3: None}, {4: 1, 3: 4}, {4: 4, 3: 1}, {4: 0, 3: 0}], [50, 15, 15, 12, 8])[0]
                otm_ok, stufe = rnd.random() > 0.02, rnd.choice((1, 2, 3, 4, 4, 0x104, 0xFFFFFF03))
                mk = lambda: Env(now=now, otm_ok=otm_ok, malloc=mal, mf=W["mf"], f3ba8=W["f3ba8"], s1=W["s1"], s2=W["s2"],
                                 stufe=stufe, op_f0=opm)
                env, renv = mk(), mk()
                key = rnd.choice((0, 0, 0, 0, 1, 6, 0x1E, 0x27))
                rc, c8pre = rnd.choice((1, 1, 0, 0, 0x100, 0xFFFFFFFF)), None
                regs = [rnd.getrandbits(32) for _ in range(13)]
                flags = rnd.getrandbits(4)
                opx = None
                if kind == "D":
                    regs[4], regs[9] = this, key
                elif kind == "U":
                    regs[0] = regs[4] = this
                    regs[1] = key
                elif kind == "T":
                    regs[0] = regs[4] = this
                else:
                    cv = m.r32(this + 8)
                    regs[0], regs[4] = cv, this
                    c8pre = m.r8(cv + 8)
                    c8post = rnd.choice((None, None, 0, 2, 4))
                    opx = (rc, c8post)
                # ---- Referenz
                mr = F.copy_mem(m)
                call = None
                if kind == "D":
                    res = H.ref_down(mr, renv, this, key)
                    af = env.mf != 0
                    cam0, ctrl0 = cam_k == "null", ctrl_k == "null"
                    c14w = mr.r32(CT + 0x14)
                    st14 = dict(f0=mr.r8(TH + 0xF0), f3=mr.r8(TH + 0xF3), c8=mr.r8(CT + 8), c13=mr.r8(CT + 0x13), c14=mr.r8(CT + 0x14),
                                c11=mr.r8(CT + 0x11), c19=mr.r8(CT + 0x19), f3ba8=env.f3ba8 != 0)
                    st14.update(de9d4=c14w == 2, de600=st14["c8"] == 4, de328=1 <= st14["c13"] <= 4,
                                df3d4=st14["c8"] == 6 or c14w == 7 or st14["c19"] != 0 or c14w == 0x18,
                                de918=c14w == 0xD or st14["c11"] != 0)
                    if fault not in ("guard", "lvs0", "lvsun", "vt"):
                        dw = [mr.r32(L + s14.DIAG_OFF + 4 * k) for k in range(5)]
                        dn = s14.ref_diag(tuple(dw), st14, key, af, cam0, ctrl0)
                        for k in range(5):
                            mr.wr(L + s14.DIAG_OFF + 4 * k, 4, dn[k])
                elif kind == "U":
                    res = H.ref_up(mr, renv, this, key)
                elif kind == "T":
                    res, call = ref_tick2(mr, renv, this)
                else:
                    if opx[1] is not None:
                        mr.wr(cv + 8, 1, opx[1])
                    res = H.ref_op(mr, renv, this, rc, c8pre)
                # ---- Emulator
                out = emu.run(m, kind, env, regs, flags, opx)
                ctx = f"{lname} Folge {seq} Ereignis {i} {kind} ({fault}/{ctrl_k}/{cam_k}/{this_k}/{scen})"
                assert not out["errs"] and out["pc"] == HOOK_AT[kind] + 4 and out["sp"] == SP0, (ctx, out["errs"], hex(out["pc"]))
                for base, d in m.reg.items():
                    if bytes(d) != bytes(mr.reg[base]):
                        k = next(j for j in range(len(d)) if d[j] != mr.reg[base][j])
                        raise AssertionError(f"{ctx}: Speicher {base:#x}+{k:#x} != Referenz (res {res}, call {call})")
                assert out["n_malloc"] == renv.n_malloc, (ctx, out["n_malloc"], renv.n_malloc)
                assert out["regs"][4:12] == regs[4:12], f"{ctx}: r4-r11"
                if kind == "D":
                    assert out["regs"][0] == m.r8(TH + 0xF3), f"{ctx}: r0 != [this+0xf3]"
                elif kind == "U":
                    assert out["regs"][0] == m.r8(this + 0xF3) and out["regs"][1:4] == regs[1:4] and out["regs"][12] == regs[12]
                    assert out["flags"] == flags, f"{ctx}: Flags"
                elif kind == "T":
                    check_tick(out, m, this, regs, flags, call, ctx, vt)
                else:
                    assert out["df"] == (tuple(regs[0:4]), SP0 - 16), f"{ctx}: Argumente/sp an FUN_026df03c {out['df']}"
                    assert out["regs"][0] == rc & M32, f"{ctx}: Rueckgabe"
                if kind != "T":
                    assert out["op"] == [] and not [c for c in out["calls"] if c != "otm" and c[0] == "f71b4"], f"{ctx}: op/Stufe ausserhalb der Periodik"
                for c in out["calls"]:
                    if isinstance(c, tuple) and c[0] in ("is_af", "f3ba8", "f71b4"):
                        assert c[1] == m.r32(this + 0xB4) and H.ptr_ok(c[1], 0x40) or kind == "D", (ctx, c)
                if kind == "O":
                    assert all(c == "otm" for c in out["calls"]), f"{ctx}: op-Hook ruft Getter"
                if res is None and kind != "D":
                    assert not out["calls"] and not out["op"], f"{ctx}: Firmware-Aufrufe ohne Block {out['calls']}"
                stk = writes_ok(out, heap, L, kind, ctx)
                if fault in ("guard", "lvs0", "lvsun", "vt"):
                    assert not [w for w in out["writes"] if not SP0 - 0x400 <= w[0] < SP0], f"{ctx}: Schreiben ohne lvs"
                alloc = out["n_malloc"] > 0
                worst["stk"] = max(worst["stk"], stk)
                worst["ins_alloc" if alloc else "ins"] = max(worst["ins_alloc" if alloc else "ins"], out["insn"])
                tot[kind] += 1
                tot["fault_" + fault] += 1
                if res is None:
                    tot["noblk"] += 1
                elif kind == "T":
                    for x in res[1:]:
                        tot[f"ev{x[0]}"] += 1
                    if call:
                        tot[f"op{call[1]}"] += 1
                        tot["hi_this"] += call[0] >= 0x80000000
                # ---- die Welt folgt dem op-Modell; Stoerung zuruecknehmen
                if call:
                    W["f0"], W["b10f"], W["b110"] = m.r8(TH + 0xF0), m.r8(TH + 0x10F), m.r8(TH + 0x110)
                m.wr(MGR_GUARD, 4, save[0]); m.wr(MGR_LVS, 4, save[1]); m.wr(L, 4, save[2])
                if this_k == "unal":
                    m.wr(this + 8, 4, 0); m.wr(this + 0xB4, 4, 0)
            st = m.r32(L + RH.HP_OFF_ASTAT)
            assert (st & 0xFF) <= RH.HP_TRIES
            if scen == "fail":
                assert st == RH.HP_TRIES and not r_get2(F.copy_mem(m), Env(), False)
            if scen.startswith("rej"):
                assert st == 0x101, f"abgelehnter Zeiger: {st:#x}"
            tot["scen_" + scen] += 1
            bv = r_get2(F.copy_mem(m), Env(), False)
            if bv:
                R_ = lambda o, k=1: sum(m.r32(bv + o + 4 * j) for j in range(k))
                inv = INV(R_)
                assert all(a == b for a, b in inv), f"{lname} Folge {seq}: Block-Invarianten {inv}"
                assert R_(PA.HP_PA_FLAG) in (0, 1) and R_(PA.HP_PA_TRIES) <= T_MAX and R_(PA.HP_PA_CTRIES) <= T_MAX
                assert R_(PA.HP_PA_OFAIL) <= R_(PA.HP_PA_OPEN) and R_(PA.HP_PA_CFAIL) <= R_(PA.HP_PA_CLOSE)
                tot["_inv"] += 1
                if scen == "ok" and lname == "LOW" and (sample is None or m.r32(heap + PA.HP_PA_OPEN) > sample.r32(heap + PA.HP_PA_OPEN)):
                    sample = F.copy_mem(m)
    assert worst["ins"] <= LIM_INS and worst["ins_alloc"] <= LIM_INS_ALLOC and worst["stk"] <= LIM_STK, worst
    need = ["op4", "op3", "evA", "evZ", "evB", "evL", "evP", "evp", "evS", "noblk", "hi_this"]
    miss = [k for k in need if not tot[k]]
    assert not miss, f"nicht getroffen: {miss} ({dict(tot)})"
    return tot, worst, sample


# ===========================================================================
# Referenzfreie Szenarien: Zustandsmodell der Kamera + ausgeschriebene Erwartungen
# ===========================================================================
class World:
    """LV-Screen im Normalzustand (MF, f0 == 1, ctrl+8 == 2). Die Firmware-Reaktion auf FUN_02316a4c ist ein Modell:
    mode 'ok' = op4 -> f0 4, op3 -> f0 0 und nach zoom_ms wieder 1 (Zoom-Antwort -> FUN_02317b40); 'ignore' = nichts;
    'bounce' = op4 -> f0 4, beim naechsten Ereignis zurueck auf 1."""
    def __init__(self, hcode, vt, lname="LOW", t0=100000):
        self.lay = lay = HLAY[lname]
        self.emu, self.vt = PEmu(hcode, lay), vt
        self.m = hmem(lay)
        self.L, self.TH, self.CT, self.CA, self.heap = lay["lvs"], lay["this"], lay["ctrl"], lay["cam"], lay["heap"]
        self.t = t0
        self.st = dict(f0=1, f3=1, b113=0, b168=0, c8=2, c13=0, c14=0, c11=0, c19=0)
        self.s1 = self.s2 = self.mf = self.f3ba8 = 0
        self.stufe, self.mode, self.malloc_ok, self.otm_ok = 4, "ok", True, True
        self.ops, self.pending, self.this, self.nreg = [], None, self.TH, 0

    def put(self):
        m, st = self.m, self.st
        for off, k in ((0xF0, "f0"), (0xF3, "f3"), (0x113, "b113"), (0x168, "b168")):
            m.wr(self.TH + off, 1, st[k])
        m.wr(self.CT + 8, 1, st["c8"]); m.wr(self.CT + 0x13, 1, st["c13"]); m.wr(self.CT + 0x14, 4, st["c14"])
        m.wr(self.CT + 0x11, 1, st["c11"]); m.wr(self.CT + 0x19, 1, st["c19"])

    def env(self):
        f = {"ok": {4: 4, 3: 0}, "ignore": {4: None, 3: None}, "bounce": {4: 4, 3: 0}}[self.mode]
        return Env(now=self.t & M32, otm_ok=self.otm_ok, malloc=self.heap if self.malloc_ok else 0, mf=self.mf, f3ba8=self.f3ba8,
                   s1=self.s1, s2=self.s2, stufe=self.stufe, op_f0=f)

    def _settle(self):
        if self.pending and self.t >= self.pending[0]:
            self.st["f0"] = self.pending[1]
            self.pending = None

    def tick(self, dt, zoom_ms=250):
        """Ein Aufruf der Periodik. Rueckgabe: op-Aufruf (op, arg) oder None."""
        self.t += dt
        self._settle()
        self.put()
        self.nreg += 1
        regs = [0x51510000 + 0x101 * k + self.nreg for k in range(13)]
        regs[0] = regs[4] = self.this
        flags = self.nreg % 16
        out = self.emu.run(self.m, "T", self.env(), regs, flags)
        check_tick(out, self.m, self.this, regs, flags, tuple(out["op"][0][:3]) if out["op"] else None, f"Szenario t={self.t}",
                   self.vt)
        writes_ok(out, self.heap, self.L, "T", f"Szenario t={self.t}")
        self.last = out
        if not out["op"]:
            return None
        op, arg = out["op"][0][1], out["op"][0][2]
        assert out["op"][0][0] == self.this
        self.ops.append((self.t, op, arg))
        if self.mode != "ignore":
            self.st["f0"] = self.m.r8(self.TH + 0xF0)
            if op == 3:
                self.pending = (self.t + zoom_ms, 1)
            elif self.mode == "bounce":
                self.pending = (self.t + 1, 1)
        return (op, arg)

    def key(self, kind, dt=0, delivered_action=True):
        """Down/Up erreicht den Handler: Hook laeuft (nur Diagnose), danach das Firmware-Modell (CAVE1 oeffnet bei f0 == 1,
        HS3C/CAVE2 schliesst bei f0 == 4; HS1M: Down bei f0 == 4 tut nichts)."""
        self.t += dt
        self._settle()
        self.put()
        regs = [0x61610000 + k for k in range(13)]
        if kind == "D":
            regs[4], regs[9] = self.this, 0
        else:
            regs[0] = regs[4] = self.this
            regs[1] = 0
        out = self.emu.run(self.m, kind, self.env(), regs, 0x9)
        assert not out["errs"] and out["pc"] == HOOK_AT[kind] + 4 and out["op"] == [], (kind, out["errs"])
        gates = self.st["f3"] == 0 or self.st["c14"] == 2 or self.st["c8"] == 4 or H.g_busy(dict(self.st))
        if delivered_action and not gates and self.mf == 0:
            if kind == "D" and self.st["f0"] == 1 and not (1 <= self.st["c13"] <= 4) and not self.f3ba8 and \
                    not (self.st["c14"] == 0xD or self.st["c11"]):
                self.st["f0"] = 4
            elif kind == "U" and self.st["f0"] == 4:
                self.st["f0"] = 0
                self.pending = (self.t + 250, 1)

    def run(self, n, dt):
        """n Polls im Abstand dt; Rueckgabe Liste der op-Aufrufe [(Poll-Index ab 1, op, arg)]."""
        got = []
        for i in range(n):
            r = self.tick(dt)
            if r:
                got.append((i + 1,) + r)
        return got

    def w(self, off, k=1):
        v = [self.m.r32(self.heap + off + 4 * j) for j in range(k)]
        return v[0] if k == 1 else v

    def ring(self):
        """Poll-Ring als Text 'Art+Gate' in zeitlicher Reihenfolge."""
        n = self.w(RH.HP_PL_SEQ)
        d = self.m.reg[self.heap]
        return [bytes(d[RH.HP_RING_PL + 32 * (k % RH.HP_N_PL) + 4:RH.HP_RING_PL + 32 * (k % RH.HP_N_PL) + 6]).decode()
                for k in range(max(0, n - RH.HP_N_PL), n)]


def selftest_scenarios(hcode, vt):
    """Jede Erwartung ist ausgeschrieben (keine Referenzimplementierung). Rueckgabe (Anzahl Szenarien, Beispiel-Speicherbild)."""
    n_ok = 0
    new = lambda **kw: World(hcode, vt, **kw)
    P = PA

    # ---- 1. Down verloren: S1 gehalten, kein Down. Polls alle 100 ms -> der 2. Poll oeffnet (2 Polls, 100 >= 80 ms)
    w = new()
    assert w.run(5, 100) == []                                    # S1 los: nichts
    w.s1 = 1
    assert w.tick(100) is None                                    # 1. Poll mit S1: nur merken
    assert (w.w(P.HP_PA_OQN), w.w(P.HP_PA_OQT0)) == (1, w.t)
    assert w.tick(100) == (4, 4)                                  # 2. Poll: FUN_02316a4c(this, 4, Stufe 4)
    assert w.last["op"][0][3] == SP0 - 32                         # Stack am Aufruf: Hook-sp - 32
    assert (w.w(P.HP_PA_OPEN), w.w(P.HP_PA_FLAG), w.w(P.HP_PA_TRIES), w.w(P.HP_PA_LASTOP), w.w(P.HP_PA_OFAIL)) == (1, 1, 1, 4, 0)
    assert w.st["f0"] == 4 and w.ring() == ["Pa", "A1"]
    assert w.run(30, 100) == []                                   # weiter gehalten, Lupe offen: keine weitere Aktion
    assert ("is_af", w.CA) not in w.last["calls"]                 # ... und kein zusaetzlicher Getter je Poll
    n_ok += 1
    # 1b. Polls alle 30 ms: 2 Polls reichen nicht (30 < 80 ms), geoeffnet wird beim 4. Poll (90 ms)
    w = new(); w.s1 = 1
    assert w.run(8, 30) == [(4, 4, 4)]
    n_ok += 1
    # 1c. Stufe: FUN_026f71b4 & 0xff wie CAVE10
    w = new(); w.s1 = 1; w.stufe = 0x103
    assert w.run(3, 100) == [(2, 4, 3)]
    n_ok += 1
    # ---- 2. Down zugestellt: Poll sieht S1, 5 ms spaeter oeffnet der Handler -> der Poll oeffnet NICHT doppelt
    w = new(); w.s1 = 1
    assert w.tick(100) is None
    w.key("D", 5)
    assert w.st["f0"] == 4
    assert w.run(20, 100) == [] and w.w(P.HP_PA_OPEN) == 0 and w.w(P.HP_PA_FLAG) == 1 and w.w(RH.HP_DN_TOTAL) == 1
    #      ... und das zugestellte Up schliesst; der Poll schliesst nicht zusaetzlich
    w.s1 = 0
    assert w.tick(40) is None
    w.key("U", 3)
    assert w.st["f0"] == 0 and w.run(20, 100) == [] and w.w(P.HP_PA_CLOSE) == 0 and w.w(P.HP_PA_FLAG) == 0 and w.st["f0"] == 1
    n_ok += 1
    # 2b. Down kommt spaet (60 ms nach dem ersten Poll, zwischen zwei Polls im 30-ms-Takt): immer noch kein Doppel
    w = new(); w.s1 = 1
    assert w.run(2, 30) == []
    w.key("D", 10)
    assert w.run(20, 30) == [] and w.w(P.HP_PA_OPEN) == 0
    # 2c. Poll hat geoeffnet, der Down kommt verspaetet doch noch: HS1M (Down bei f0 == 4 tut in MF nichts) -> bleibt offen
    w = new(); w.s1 = 1
    assert w.run(2, 100) == [(2, 4, 4)]
    w.key("D", 20)
    assert w.st["f0"] == 4 and w.run(10, 100) == []
    n_ok += 2
    # ---- 3. Up verloren: Lupe (per Down geoeffnet) bleibt offen, S1 los -> der 2. Poll schliesst mit op3
    w = new(); w.s1 = 1
    w.tick(100); w.key("D", 5)
    assert w.run(5, 100) == [] and w.w(P.HP_PA_FLAG) == 1
    w.s1 = 0
    assert w.tick(100) is None and w.tick(100) == (3, 0)
    assert (w.w(P.HP_PA_CLOSE), w.w(P.HP_PA_FLAG), w.w(P.HP_PA_CFAIL), w.w(P.HP_PA_LASTOP)) == (1, 0, 0, 3) and w.st["f0"] == 0
    assert w.ring()[-2:] == ["pl", "Z1"]
    assert w.run(20, 100) == [] and w.st["f0"] == 1                # Zoom-Antwort -> f0 1; S1 los: es wird nicht wieder geoeffnet
    # 3b. vom Poll geoeffnet, Up verloren -> Poll schliesst (Bremse: fruehestens 300 ms nach dem Oeffnen)
    w = new(); w.s1 = 1
    assert w.run(2, 100) == [(2, 4, 4)]
    t_open = w.t
    w.s1 = 0
    got = w.run(10, 50)
    assert got == [(6, 3, 0)] and w.ops[-1][0] - t_open == 300 and w.w(P.HP_PA_BRAKE) == 1 and "Bc" in w.ring()
    n_ok += 2
    # ---- 4. OK-Lupe ohne S1: f0 == 4, S1 nie gedrueckt -> der Poll fasst sie nie an
    w = new(); w.st["f0"] = 4
    assert w.run(60, 100) == [] and w.w(P.HP_PA_FLAG) == 0 and w.st["f0"] == 4 and w.w(RH.HP_PL_OPENNO) == 60
    #      S1 druecken (HS1M: nichts) und loslassen mit zugestelltem Up: der Up-Handler schliesst wie in 1.76
    w.s1 = 1
    assert w.run(3, 100) == [] and w.w(P.HP_PA_FLAG) == 1
    w.s1 = 0
    w.key("U", 10)
    assert w.st["f0"] == 0 and w.run(10, 100) == []
    n_ok += 1
    # ---- 5. AF-Modus: nie oeffnen, nie schliessen (auch bei offener AF-Lupe und S1-Wechseln)
    for mfv in (1, 2, 0xFF):
        w = new(); w.mf = mfv; w.s1 = 1
        assert w.run(40, 100) == []
        w.st["f0"] = 4
        assert w.run(10, 100) == [] and w.w(P.HP_PA_FLAG) == 0
        w.s1 = 0
        assert w.run(40, 100) == [] and w.st["f0"] == 4
        assert (w.w(P.HP_PA_OPEN), w.w(P.HP_PA_CLOSE), w.w(P.HP_PA_OQN), w.w(P.HP_PA_CQN)) == (0, 0, 0, 0)
    n_ok += 1
    # ---- 6. S2 gedrueckt (Ausloesen): nie oeffnen; nach S2 los und weiter gehaltenem S1 -> oeffnet
    w = new(); w.s1 = 1; w.s2 = 1
    assert w.run(40, 100) == [] and w.w(P.HP_PA_OQN) == 0
    w.s2 = 0
    assert w.run(3, 100) == [(2, 4, 4)]
    n_ok += 1
    # ---- 7. Jedes einzelne Gate des Oeffnens: 12 Polls mit S1 -> nichts; Gate weg -> der 2. Poll danach oeffnet
    gates_o = [("f3", 0), ("b113", 1), ("b168", 1), ("c8", 0), ("c8", 4), ("c8", 6), ("c8", 3), ("c13", 1), ("c13", 2), ("c13", 3),
               ("c13", 4), ("c14", 2), ("c14", 7), ("c14", 0xD), ("c14", 0x18), ("c14", 0x15), ("c14", 0x100), ("c11", 1), ("c19", 1), ("f0", 0), ("f0", 2),
               ("f0", 3), ("f0", 5), ("f0", 7)]
    for k, v in gates_o:
        w = new(); w.s1 = 1
        good = w.st[k]
        w.st[k] = v
        assert w.run(12, 100) == [], (k, v)
        assert w.w(P.HP_PA_OQN) == 0 and w.w(P.HP_PA_OPEN) == 0, (k, v)
        w.st[k] = good
        assert w.run(3, 100) == [(2, 4, 4)], (k, v)
    w = new(); w.s1 = 1; w.f3ba8 = 1                               # FUN_026f3ba8
    assert w.run(12, 100) == []
    w.f3ba8 = 0
    assert w.run(3, 100) == [(2, 4, 4)]
    for off, bad in ((8, 0), (8, 2), (8, 0xC0000000), (8, 0x3FFFFFFC), (0xB4, 0), (0xB4, 2), (0xB4, 0xC0000000)):   # ctrl / cam
        w = new(); w.s1 = 1
        base = w.m.r32(w.TH + off)
        w.m.wr(w.TH + off, 4, bad if bad != 2 else base + 2)
        got = []
        for _ in range(12):
            w.t += 100; w.put()
            out = w.emu.run(w.m, "T", w.env(), [w.TH] * 13, 0)
            assert not out["errs"]
            got += out["op"]
        assert got == [] and w.w(P.HP_PA_OPEN) == 0, (off, bad)
        w.m.wr(w.TH + off, 4, base)
        assert w.run(3, 100) == [(2, 4, 4)], (off, bad)
    n_ok += len(gates_o) + 8
    # 7b. Gates des Schliessens (Up-Handler): f3, de9d4, de600, busy, MF; danach schliesst der 2. Poll
    for k, v in (("f3", 0), ("c14", 2), ("c8", 4), ("c8", 6), ("c14", 7), ("c14", 0x18), ("c19", 1), ("c14", 0xD), ("c14", 0x15)):
        w = new(); w.s1 = 1
        w.tick(100); w.key("D", 5); w.run(4, 100)
        w.s1 = 0
        good = w.st[k]
        w.st[k] = v
        assert w.run(12, 100) == [] and w.w(P.HP_PA_FLAG) == 1 and w.w(P.HP_PA_CQN) == 0, (k, v)
        w.st[k] = good
        assert w.run(3, 100) == [(2, 3, 0)], (k, v)
    w = new(); w.s1 = 1
    w.tick(100); w.key("D", 5); w.run(4, 100)
    w.s1 = 0; w.mf = 1                                             # Objektiv inzwischen auf AF
    assert w.run(12, 100) == []
    w.mf = 0
    assert w.run(3, 100) == [(2, 3, 0)]
    #     de328 / ctrl+0x11 sperren das Schliessen NICHT (der Up-Handler prueft sie vor HS3C auch nicht)
    for k, v in (("c13", 3), ("c11", 1)):
        w = new(); w.s1 = 1
        w.tick(100); w.key("D", 5); w.run(4, 100)
        w.s1 = 0; w.st[k] = v
        assert w.run(3, 100) == [(2, 3, 0)], (k, v)
    n_ok += 12
    # ---- 8. Bremse + Versuchsgrenze: op4 wirkt, aber f0 springt sofort auf 1 zurueck (S1 bleibt gehalten), Polls alle 50 ms
    w = new(); w.mode = "bounce"
    w.run(2, 50)
    w.s1 = 1
    got = w.run(200, 50)                                           # 10 s
    assert [g[:1] + g[1:] for g in got] == [(3, 4, 4), (9, 4, 4)], got   # genau 2 Versuche: 3. Poll (100 ms), dann 300 ms spaeter
    assert w.ops[1][0] - w.ops[0][0] == 300                        # zweiter fruehestens 300 ms nach dem ersten
    assert (w.w(P.HP_PA_OPEN), w.w(P.HP_PA_BRAKE), w.w(P.HP_PA_OLIM), w.w(P.HP_PA_TRIES)) == (2, 1, 1, 2)
    assert w.ring() == ["Pa", "Sa", "A1", "Bo", "A2", "Lo"]        # 'haengt' (3. Poll) vor dem Oeffnen; Bremse/Grenze je EINMAL
    w.s1 = 0
    assert w.run(2, 50) == [] and w.w(P.HP_PA_TRIES) == 0          # S1 los: Zaehler zurueck
    w.s1 = 1
    got = w.run(200, 50)
    assert [g[1:] for g in got] == [(4, 4), (4, 4)] and w.w(P.HP_PA_OPEN) == 4 and w.w(P.HP_PA_OLIM) == 2
    n_ok += 1
    # 8b. kein Dauer-Auf/Zu: 60 s mit zufaelligem S1 und springendem f0 -> hoechstens 1 Aktion je 300 ms, <= 2 je S1-Druck
    rnd = random.Random(8)
    w = new(); w.mode = "bounce"
    presses = 0
    for _ in range(1200):
        if rnd.random() < 0.05:
            presses += w.s1 == 0
            w.s1 ^= 1
        if rnd.random() < 0.05:
            w.st["f0"] = rnd.choice((1, 4))
        w.tick(50)
    ts = [t for t, _o, _a in w.ops]
    assert all(b - a >= 300 for a, b in zip(ts, ts[1:])) and len([o for o in w.ops if o[1] == 4]) <= 2 * presses + 2
    n_ok += 1
    # ---- 9. op4 wird nicht ausgefuehrt (f0 bleibt 1): 2 Versuche je S1-Druck, dann Ruhe; "ohne Wirkung" wird gezaehlt
    w = new(); w.s1 = 1; w.mode = "ignore"
    got = w.run(100, 100)
    assert [g[0] for g in got] == [2, 5] and (w.w(P.HP_PA_OPEN), w.w(P.HP_PA_OFAIL), w.w(P.HP_PA_OLIM), w.w(P.HP_PA_FLAG)) == (2, 2, 1, 0)
    #      op3 wird nicht ausgefuehrt (f0 bleibt 4): 2 Schliess-Versuche, dann Ruhe bis zum naechsten S1-Druck
    w = new(); w.s1 = 1
    w.tick(100); w.key("D", 5); w.run(3, 100)
    w.s1 = 0; w.mode = "ignore"
    got = w.run(100, 100)
    assert [g[1:] for g in got] == [(3, 0), (3, 0)] and (w.w(P.HP_PA_CLOSE), w.w(P.HP_PA_CFAIL), w.w(P.HP_PA_CLIM), w.w(P.HP_PA_FLAG)) == (2, 2, 1, 1)
    n_ok += 2
    # ---- 10. Poll-Luecke >= 500 ms: zwei Polls gelten nicht als "in Folge"
    w = new(); w.s1 = 1
    assert w.run(8, 500) == [] and w.run(8, 2900) == [] and w.w(P.HP_PA_OQN) == 1
    assert w.run(2, 499) == [(1, 4, 4)]                            # 499 ms nach dem letzten: zaehlt als Folge
    #      Bedingung zwischendurch einen Poll lang nicht erfuellt (S1 prellt): Folge beginnt neu
    w = new()
    for s1 in (1, 0, 1, 0, 1, 0):
        w.s1 = s1
        assert w.tick(100) is None
    n_ok += 2
    # ---- 11. Block fehlt (malloc scheitert): keine Aktion, kein Firmware-Aufruf, nichts geschrieben ausser dem Versuchszaehler
    w = new(); w.s1 = 1; w.malloc_ok = False
    assert w.run(30, 100) == [] and w.m.r32(w.L + RH.HP_OFF_ASTAT) == RH.HP_TRIES and w.m.r32(w.L + RH.HP_OFF_PTR) == 0
    assert w.last["calls"] == []
    #      Block wird zu Muell (Magic / Layout der 1.76 / Zeiger): neuer Block aus dem naechsten Poll, alte Folge ist weg
    for what in ("magic", "layout", "ptr"):
        w = new(); w.s1 = 1
        assert w.tick(100) is None
        if what == "magic": w.m.wr(w.heap, 4, 0)
        elif what == "layout": w.m.wr(w.heap + 12, 4, 1)
        else: w.m.wr(w.L + RH.HP_OFF_PTR, 4, w.heap + 4)
        assert w.tick(100) is None                                 # Folge beginnt im neuen Block von vorn
        assert w.tick(100) == (4, 4) and w.m.r32(w.L + RH.HP_OFF_ASTAT) == 2
    #      lvs fehlt / falsche vtable / Guard 0: gar nichts
    for what in ("guard", "lvs", "vt"):
        w = new(); w.s1 = 1
        w.tick(100)
        keep = (w.m.r32(MGR_GUARD), w.m.r32(MGR_LVS), w.m.r32(w.L))
        if what == "guard": w.m.wr(MGR_GUARD, 4, 0)
        elif what == "lvs": w.m.wr(MGR_LVS, 4, 0)
        else: w.m.wr(w.L, 4, LVS_VT + 4)
        assert w.run(10, 100) == [] and [x for x in w.last["writes"] if not SP0 - 0x400 <= x[0] < SP0] == []
    n_ok += 7
    # ---- 12. Adressen >= 0x80000000 (Block endet genau bei 0xC0000000; this/cam hoch)
    for lname in ("HIGH", "MIX"):
        w = new(lname=lname); w.s1 = 1
        assert w.run(3, 100) == [(2, 4, 4)] and w.this >= 0x80000000 and w.ops[0][1:] == (4, 4)
        w.s1 = 0
        assert w.run(6, 100) == [(2, 3, 0)]                        # 2. Poll nach dem Loslassen (300 ms nach dem Oeffnen: Bremse vorbei)
    n_ok += 2
    # ---- 13. Uhr faellt aus: keine Aktion, Folgen werden verworfen; Uhr laeuft ueber 2^32: funktioniert
    w = new(); w.s1 = 1; w.otm_ok = False
    assert w.run(20, 100) == [] and w.w(P.HP_PA_OQN) == 0
    w.otm_ok = True
    assert w.run(3, 100) == [(2, 4, 4)]
    w = new(t0=0xFFFFFFFF - 150); w.s1 = 1
    assert w.run(3, 100) == [(2, 4, 4)] and (w.t & M32) < 1000
    w.s1 = 0
    assert w.run(6, 100) == [(2, 3, 0)]
    n_ok += 2
    # ---- 14. Serienbild / Ausloesen bei offener Lupe: S1+S2 gehalten, die Firmware schliesst (f0 -> 1), S2 bleibt -> nichts;
    #          Movie-Hinweis (0x168) gesetzt -> nichts
    w = new(); w.s1 = 1
    w.tick(100); w.key("D", 5); w.run(3, 100)
    w.s2 = 1; w.st["f0"] = 1
    assert w.run(30, 100) == []
    n_ok += 1
    return n_ok, F.copy_mem(w.m)


def sample_block(hcode, vt):
    """Fester Ablauf fuer Ende-zu-Ende: 2 verlorene Downs (Poll oeffnet), 1 verlorenes Up (Poll schliesst), 1 normaler Druck."""
    w = World(hcode, vt)
    w.run(3, 100)
    w.s1 = 1; w.run(4, 100)                 # Down verloren -> Poll oeffnet
    w.s1 = 0; w.run(6, 100)                 # Up verloren -> Poll schliesst
    w.s1 = 1; w.run(4, 100)                 # nochmal: oeffnet
    w.s1 = 0; w.tick(30); w.key("U", 5); w.run(5, 100)      # Up zugestellt
    w.s1 = 1; w.tick(100); w.key("D", 5); w.run(3, 100)     # Down zugestellt
    w.s1 = 0; w.tick(30); w.key("U", 5); w.run(3, 100)
    assert (w.w(PA.HP_PA_OPEN), w.w(PA.HP_PA_CLOSE), w.w(RH.HP_DN_TOTAL), w.w(RH.HP_UP_TOTAL), w.w(RH.HP_PL_RISE)) == (2, 1, 1, 2, 3)
    return w.m, HLAY["LOW"]


# ===========================================================================
# Replay der Body-Datei 1.76 (build/body/run176/HPDG0001.TXT): die Ringe liefern Zeiten und Zustand von Poll-Flanken,
# 'haengt', Down, Up und op. Daraus entsteht eine Zeitachse; die Periodik laeuft im gemessenen Takt (Mittel der Datei).
# ===========================================================================
def replay(path, hcode, vt, verbose=False):
    h = RH.Hpdg(Path(path).read_bytes())
    assert not h.err and h.ver == "1.76" and h.layout == 1, h.err
    ev = h.merged()
    rel = lambda e: -((h.t - e["t"]) & M32)                       # ms relativ zum Schreiben (negativ)
    pol = [e for e in ev if e["ring"] == "P"]
    # Druecke aus dem Poll-Ring: 'P' (Flanke auf) ... 'p' (Flanke ab)
    presses, cur = [], None
    for e in pol:
        if e["kind"] == "P":
            cur = dict(t_on=rel(e), f0=e["f0"], stuck=False, e=e)
        elif e["kind"] == "S" and cur:
            cur["stuck"] = True
        elif e["kind"] == "p" and cur:
            cur["t_off"] = rel(e)
            presses.append(cur)
            cur = None
    dn = [rel(e) for e in ev if e["kind"] == "D"]
    up = [rel(e) for e in ev if e["kind"] == "U"]
    period = max(20, round(h.w(RH.HP_TK_DTSUM) / max(1, h.w(RH.HP_TK_DTN))))
    res = dict(presses=len(presses), stuck=0, stuck_opened=0, delivered=0, delivered_dbl=0, up_lost=0, up_lost_closed=0,
               lat=[], period=period, ops=0, skipped=0)
    B = 1000000                                                     # Zeitnullpunkt der Nachspiel-Uhr
    for p in presses:
        d = [t for t in dn if p["t_on"] - 60 <= t < p["t_off"]]
        u = [t for t in up if p["t_off"] - 120 <= t <= p["t_off"] + 300]
        if p["f0"] != 1 or p["e"]["gate"] != "a":                 # Druck begann nicht im Normalzustand
            res["skipped"] += 1
            continue
        # Zeitachse: gemessener Poll bei t_on (sieht S1), danach Periodik im Takt bis zum gemessenen Poll bei t_off (S1 los),
        # 8 weitere Polls; Down/Up zum gemessenen Zeitpunkt, falls sie den Handler erreicht haben
        tl = [(p["t_on"], 0, "T")] + [(t, 0, "T") for t in range(p["t_on"] + period, p["t_off"], period)] + \
             [(p["t_off"] + k * period, 0, "T") for k in range(9)]
        if d:
            tl.append((d[0], 1, "D"))
        if u:
            tl.append((u[0], 1, "U"))
        tl.sort()
        s_on, s_off = min([p["t_on"]] + d[:1]), min([p["t_off"]] + [t for t in u[:1] if t > p["t_on"]])
        w = World(hcode, vt, t0=B + p["t_on"] - 3 * period)
        e = p["e"]                                                # aufgezeichneter Zustand bei der Flanke
        w.st.update(f0=e["f0"], f3=e["f3"], b113=e["b113"], b168=e["b168"], c8=e["c8"], c13=e["c13"], c14=e["c14"], c11=e["c11"],
                    c19=e["c19"])
        w.mf, w.s2, w.f3ba8 = e["mf"], e["s2"], int(bool(e["fl"] & RH.HP_FL_F3BA8))
        w.m.wr(w.TH + 0x10F, 1, e["b10f"]); w.m.wr(w.TH + 0x110, 1, e["b110"])
        w.run(2, period)                                          # Periodik laeuft vor dem Druck (S1 los)
        ops = []
        for t, _o, k in tl:
            w.s1 = int(s_on <= t < s_off)
            dt = B + t - w.t
            assert dt >= 0, (p, tl)
            if k == "T":
                r = w.tick(dt)
                if r:
                    ops.append((t - p["t_on"],) + r)
            else:
                w.key(k, dt)
        res["ops"] += len(ops)
        o4, o3 = [o for o in ops if o[1] == 4], [o for o in ops if o[1] == 3]
        assert len(o4) <= 1 and len(o3) <= 1, (p["t_on"], ops)
        if d:
            res["delivered"] += 1
            res["delivered_dbl"] += bool(o4)
        else:
            res["stuck"] += 1
            if o4:
                res["stuck_opened"] += 1
                res["lat"].append(o4[0][0])
            elif p["t_off"] - p["t_on"] >= T_HOLD + 2 * period:
                raise AssertionError(f"Replay: Druck bei {p['t_on']} ms ({p['t_off'] - p['t_on']} ms, ohne Down) nicht geoeffnet")
            else:
                res["short"] = res.get("short", 0) + 1
        if not u and (d or o4):
            res["up_lost"] += 1
            res["up_lost_closed"] += bool(o3)
        assert w.st["f0"] in (0, 1), f"Replay: Lupe bleibt offen nach Druck bei {p['t_on']} ms"
        if verbose:
            print(f"    Druck {p['t_on'] / 1000:9.3f} s, {p['t_off'] - p['t_on']:5d} ms, Down {'ja  ' if d else 'NEIN'}, Up "
                  f"{'ja  ' if u else 'NEIN'} -> Poll: {[(o[0], 'auf' if o[1] == 4 else 'zu') for o in ops] or 'keine Aktion'}")
    res["stuck_ring"] = sum(1 for p in presses if p["stuck"])
    return res, h


# ===========================================================================
# Datei-Blob FD3SN2: Tests der Stufe 1.76 (H.selftest_gui) mit Layout 2, dazu Vergleich FD3SN2 gegen FD3SN und Ende zu Ende
# ===========================================================================
def selftest_file_equiv(fcode, n=40, seed=31):
    """FD3SN2 (neu) gegen FD3SN (aus dem Image s76) auf identischen Eingaben OHNE Diagnoseblock: dieselbe Nummernwahl, dieselben
    Proben, FD3Dnnnn/FD3Cnnnn bytegleich, Menuezeile gleich; HPDG unterscheidet sich nur im Layout-Zeichen der Kopfzeile."""
    from apply_patch import PATCHES
    old = PATCHES["FD3SN"][2]
    rnd = random.Random(seed)
    blk, kaddr, hp = 0x40540000, 0x40548000, 0x40550000
    nfd3 = nfiles = 0
    with F.layout("LOW", True), F.fastcfg():
        keep = H.BASE_TAG
        H.BASE_TAG = BASE_TAG
        try:
            se_old, se_new = H.NEmu(old, []), H.NEmu(fcode, [])
        finally:
            H.BASE_TAG = keep
        for se in (se_old, se_new):
            se.uc.mem_write(0x02000164, b"1.80")
        for i in range(n):
            m = H.make_case_n(rnd, blk, kaddr, hp)
            L = F.L_LVS
            m.wr(L + RH.HP_OFF_PTR, 4, 0); m.wr(L + RH.HP_OFF_PCHK, 4, 0)       # kein Diagnoseblock (einziger Layout-Unterschied)
            files = H.rand_files(rnd)
            st = rnd.getstate()
            fa = H.FSN(rnd, {k: bytearray(v) for k, v in files.items()}, b"1.80")
            rnd.setstate(st)
            fb = H.FSN(rnd, {k: bytearray(v) for k, v in files.items()}, b"1.80")
            now = rnd.choice((0, 5000, 123456, rnd.getrandbits(32)))
            ma, mb = F.copy_mem(m), F.copy_mem(m)
            oa = H.run_emu_n(se_old, ma, b"Ver:1.80\0", now, fa, 100 + i, kaddr)
            ob = H.run_emu_n(se_new, mb, b"Ver:1.80\0", now, fb, 100 + i, kaddr)
            assert oa["text"][0][1] == ob["text"][0][1], (oa["text"], ob["text"])
            assert oa["opens"] == ob["opens"] and oa["probes"] == ob["probes"] and oa["dly"] == ob["dly"]
            assert set(fa.files) == set(fb.files)
            for k in fa.files:
                a, b = bytes(fa.files[k]), bytes(fb.files[k])
                if "HPDG" in k and k not in files and len(a) >= RH.LL:
                    assert a[32:33] == b"1" and b[32:33] == b"2" and a[:32] + a[33:] == b[:32] + b[33:], k
                else:
                    assert a == b, f"{k} verschieden"
                nfiles += k not in files
                nfd3 += k not in files and "HPDG" not in k
            for base in ma.reg:
                assert bytes(ma.reg[base]) == bytes(mb.reg[base]), f"Speicher {base:#x} verschieden"
    return n, nfiles, nfd3


def selftest_e2e(msample, lay, fcode, expect):
    """Block aus dem Hook-Emulator -> FD3SN2 -> HPDG0001.TXT (Kopf 1.80, L:2) -> read_hpdg.py."""
    blk, kaddr = 0x40548000, 0x40560000
    hp = lay["heap"]
    with F.layout("LOW", True), F.fastcfg():
        m = H.good_case(blk, kaddr, hp, fd3=False, hpblk=False)
        m.reg[hp][:] = msample.reg[hp]
        L = F.L_LVS
        for k in range(3):
            m.wr(L + RH.HP_OFF_PTR + 4 * k, 4, msample.r32(lay["lvs"] + RH.HP_OFF_PTR + 4 * k))
        for a in range(s14.DIAG_OFF, s14.DIAG_OFF + 20, 4):
            m.wr(L + a, 4, msample.r32(lay["lvs"] + a))
        se = H.NEmu(fcode, [])
        se.uc.mem_write(0x02000164, b"1.80")
        fsm = H.FSN(random.Random(5)).good()
        R, out = H.one_call_n(se, m, blk, kaddr, hp, b"Ver:1.80\0", 0x00F00000, fsm, 3, b"1.80")
    assert R["line"].endswith(b"KONN0001"), R["line"]
    data = bytes(fsm.files["C:\\HPDG0001.TXT"])
    assert data.startswith(b"HPDG 1.80 N:0001 T:0015728640 L:2 B:OK "), data[:64]
    h = RH.Hpdg(data)
    assert not h.err and h.blk == "OK" and h.layout == 2 and h.ver == "1.80", h.err
    for nm, off, k in RH.ROWS + RH.ROWS2:
        assert h.w(off, k) == ([msample.r32(hp + off + 4 * j) for j in range(k)] if k > 1 else msample.r32(hp + off)), nm
    for off, v in expect.items():
        assert h.w(off) == v, (hex(off), h.w(off), v)
    txt = RH.summary(h, 60)
    assert any(f"GEOEFFNET {expect[PA.HP_PA_OPEN]}, GESCHLOSSEN {expect[PA.HP_PA_CLOSE]}" in x for x in txt), txt
    assert any("P-AUF" in x and "Poll OEFFNET (op4), Versuch 1" in x for x in txt) and any("P-ZU" in x for x in txt)
    return data, txt


def reader_compat():
    """read_hpdg.py liest die Body-Datei der Stufe 1.76 unveraendert (Zahlen des Befunds)."""
    p = ROOT / "build/body/run176/HPDG0001.TXT"
    if not p.exists():
        return None
    h = RH.Hpdg(p.read_bytes())
    assert not h.err and (h.ver, h.layout, h.num, h.blk) == ("1.76", 1, 1, "OK")
    w = h.w
    got = (w(RH.HP_DN_TOTAL), w(RH.HP_UP_TOTAL), w(RH.HP_PL_RISE), w(RH.HP_PL_FALL), w(RH.HP_TK_TOTAL), w(RH.HP_PL_STUCK),
           w(RH.HP_PL_STFIX), w(RH.HP_PL_STMAX), w(RH.HP_OP_TOTAL), w(RH.HP_OP_SENT))
    assert got == (11, 25, 27, 27, 1268, 15, 15, 89, 30, 30), got
    txt = RH.summary(h, 40)
    assert not any("Poll-Aktion" in x for x in txt)
    assert any("mindestens 16 Druck(e) haben den Down-Handler des LV-Screens NIE erreicht" in x for x in txt)
    assert any("15 Ereignisse (271 Polls, laengste Folge 89); davon haette der Fix 15 geoeffnet" in x for x in txt)
    assert hashlib.sha256("\n".join(txt).encode()).hexdigest() == READER_176_SHA, "Ausgabe fuer die 1.76-Datei hat sich geaendert"
    return got


READER_176_SHA = "ba8c58735947609ddfc1ce75374775a5675e963cd4b630f909f3746bc2cc8a38"


def selftest_groups():
    import apply_patch as ap
    import build_all as ba
    ok80, ok76 = ba.STAGES["80"][2].split(","), ba.STAGES["76"][2].split(",")
    assert not ap.check_groups(ok80), ap.check_groups(ok80)
    core = lambda l: [x for x in l if not re.fullmatch(r"VN?\d+[AB]", x)]
    swap = {"HPDC": "HPDC2", "FD3SN": "FD3SN2"}
    assert [swap.get(x, x) for x in core(ok76)] == core(ok80), (core(ok76), core(ok80))
    assert {"CAVE10", "HRDY", "CAVE11", "HS1M", "CAVE2", "HS3C", "CAVE1", "HS2C", "CAVED", "HDG2", "HUP", "HTK", "HOP"} <= set(ok80)
    assert ba.STAGES["13r81"][2] == ba.STAGES["13r77"][2].replace("77", "81")
    bad = {"HPDC + HPDC2": ok80 + ["HPDC"], "FD3SN + FD3SN2": ok80 + ["FD3SN"], "HTK ohne Blob": [x for x in ok80 if x != "HPDC2"],
           "HPDC2 ohne CAVED": [x for x in ok80 if x != "CAVED"], "HPDC2 ohne HS1M": [x for x in ok80 if x != "HS1M"],
           "HPDC2 ohne HS3C": [x for x in ok80 if x != "HS3C"], "HPDC2 ohne HTK": [x for x in ok80 if x != "HTK"],
           "HPDC2 mit FD3SN (Layout 1)": [swap_back for swap_back in [("FD3SN" if x == "FD3SN2" else x) for x in ok80]],
           "FD3SN2 mit HPDC (Layout 1)": [("HPDC" if x == "HPDC2" else x) for x in ok80],
           "HMENS ohne Blob": [x for x in ok80 if x != "FD3SN2"], "FD3SN2 ohne fd3-Blob": [x for x in ok80 if x != "FD3CM"],
           "80 mit Version 76": core(ok80) + ["VN76A", "VN76B", "V76A", "V76B", "VN80A"]}
    for k, lst in bad.items():
        assert ap.check_groups(lst), f"nicht abgewiesen: {k}"
    assert not ap.check_groups(ok76), "Stufe 76 muss gueltig bleiben"
    return f"apply_patch-Gruppen: 80 gueltig (76 weiterhin), {len(bad)} Negativfaelle abgewiesen"


def image_diff():
    out, bad = [], 0
    V = [(0x0200011C, 0x0200011D), (0x02000166, 0x02000168), (0x020001F0, 0x020001F4), (0x0202001C, 0x0202001D),
         (0x02020066, 0x02020068)]
    for tag, base, allowed in (("s80", BASE_TAG, V + [(ADDR, ADDR + SLOT), (FADDR, FADDR + FSLOT)]), ("s13r81", "s13r77", V)):
        a = (ROOT / f"build/fwdc230b_dec_{base}.bin").read_bytes()
        b = (ROOT / f"build/fwdc230b_dec_{tag}.bin").read_bytes()
        assert len(a) == len(b)
        diff = [i for i in range(len(a)) if a[i] != b[i]]
        runs = []
        for i in diff:
            if runs and i - runs[-1][1] <= 32:
                runs[-1][1] = i + 1
            else:
                runs.append([i, i + 1])
        rr = [(ROM_BASE + x, ROM_BASE + y) for x, y in runs]
        unexp = [r for r in rr if not any(p <= r[0] and r[1] <= q for p, q in allowed)]
        out.append(f"{tag} vs {base}: " + ", ".join(f"{x:#x}..{y - 1:#x}" for x, y in rr) +
                   f"; unerwartet: {[(hex(x), hex(y)) for x, y in unexp] or 'keine'}")
        bad += len(unexp)
        assert sum(struct.unpack(f"<{0x1000000 // 4}I", b[:0x1000000])) & M32 == 0, f"{tag}: Block0-Wortsumme != 0"
    a = (ROOT / f"build/fwdc230b_dec_{BASE_TAG}.bin").read_bytes()
    b = (ROOT / "build/fwdc230b_dec_s80.bin").read_bytes()
    for nm, (addr, _o, _b, tgt, _d) in H.HOOKS.items():
        w = b[addr - ROM_BASE:addr - ROM_BASE + 4]
        ok = w == H.bl(addr, tgt) == a[addr - ROM_BASE:addr - ROM_BASE + 4]
        out.append(f"  {nm} {addr:#x}: {w.hex()} (bl {tgt:#x}) {'bytegleich 1.76' if ok else 'FALSCH'}")
        bad += not ok
    for lo, hi, nm in ((0x02000000 + 0x200, ADDR, "alles vor dem Slot inkl. Firmware-Code und Caves der Stufen 11-14 (ohne Kopf 0..0x1FF)"),
                       (ADDR + SLOT, FADDR, "B&W, eye2, CAVE4E, FD3CM, Modell"), (FADDR + FSLOT, 0x02000000 + len(a), "Rest")):
        da = bytearray(a[lo - ROM_BASE:hi - ROM_BASE]); db = bytearray(b[lo - ROM_BASE:hi - ROM_BASE])
        for p, q in V:                                              # Kopie B der Version liegt bei 0x02020000
            if lo <= p < hi:
                da[p - lo:q - lo] = db[p - lo:q - lo]
        same = da == db
        out.append(f"  {nm} {lo:#x}..{hi - 1:#x}: {'bytegleich 1.76' if same else 'VERSCHIEDEN'}")
        bad += not same
    n = 0
    for ln in (ROOT / "flash/SHA256SUMS").read_text().splitlines():
        hh, p = ln.split()
        f = ROOT / "flash" / p
        ok = f.exists() and hashlib.sha256(f.read_bytes()).hexdigest() == hh
        n += ok
        if not ok:
            out.append(f"  flash/{p}: sha256 != SHA256SUMS")
            bad += 1
    out.append(f"  flash/SHA256SUMS: {n} Images sha256 unveraendert")
    return out, bad


def main():
    ap = argparse.ArgumentParser()
    for o in ("--entries", "--check", "--quick", "--diff"):
        ap.add_argument(o, action="store_true")
    ap.add_argument("--replay", help="HPDG-Datei der Stufe 1.76 nachspielen (ausfuehrlich)")
    ap.add_argument("--sample", help="Beispieldatei HPDG 1.80 schreiben (Pfad)")
    a = ap.parse_args()
    if a.diff:
        out, bad = image_diff()
        print("\n".join(out))
        return 1 if bad else 0
    res, hinfo, finfo = build()
    ver = version_entries()
    hc, fc = res["HPDC2"][1], res["FD3SN2"][1]
    vt = (hinfo["sym"]["hpd_v_tick"], hinfo["sym"]["hpd_v_op"])
    blq = lambda x: 'b"' + "".join(f"\\x{c:02x}" if c < 0x20 or c > 0x7e else chr(c) for c in x) + '"'
    if a.entries:
        for k, (addr, code, desc) in res.items():
            print(f'    "{k}": (0x{addr:08X}, b"\\xff"*{len(code)}, bytes.fromhex("{code.hex()}"),\n             "{desc}"),')
        for k, (addr, o, n, d) in ver.items():
            print(f'    "{k}": (0x{addr:08X}, {blq(o)}, {blq(n)}, "{d}"),')
        return 0
    if a.check:
        from apply_patch import PATCHES
        bad = 0
        items = {k: (v[0], b"\xff" * len(v[1]), v[1]) for k, v in res.items()}
        items.update({k: (x[0], x[1], x[2]) for k, x in ver.items()})
        for k, (addr, orig, code) in items.items():
            p = PATCHES.get(k)
            ok = p is not None and p[0] == addr and p[1] == orig and p[2] == code
            print(f"{k:7} {'OK' if ok else 'MISMATCH'}")
            bad += not ok
        for k, (addr, orig, _b, tgt, _d) in H.HOOKS.items():        # Hook-Worte: unveraenderte Eintraege der Stufe 1.76
            p = PATCHES.get(k)
            ok = p is not None and p[0] == addr and p[1] == orig and p[2] == H.bl(addr, tgt)
            print(f"{k:7} {'OK' if ok else 'MISMATCH'}")
            bad += not ok
        return 1 if bad else 0
    if a.replay:
        r, h = replay(a.replay, hc, vt, verbose=True)
        print(r)
        return 0
    t0 = time.time()
    fw_facts(full=True)
    ng = getter_check()
    print(f"fw_facts OK (Basis s76: Hooks/HPDC/FD3SN, CAVE10-Gates und Aufruf, Up-Handler/HS3C/CAVE2, HS1M, FUN_02316a4c, Periodik -> "
          f"FUN_02316eac -> FUN_02316a4c als Praezedenz im selben Rahmen, Felder der Periodik, kein Aufrufer von FUN_0231857c ausser "
          f"der vtable, Task-Belege, Purge der Tastennachrichten); ctrl-Getter aus dem ROM == Rohfeld-Nachbildung ({ng} Aufrufe)")
    print(f"HPDC2: {len(hc)} B @ {ADDR:#x} (Slot {SLOT:#x}), {hinfo['insn']} Insn, max sub sp {hinfo['maxsub']}, extern "
          f"{[hex(x) for x in hinfo['ext']]}; Huellen bytegenau (Down/Up/op wie 1.76), genau ein bl FUN_02316a4c (Periodik-Huelle)")
    print(f"FD3SN2: {len(fc)} B @ {FADDR:#x} (Slot {FSLOT:#x}), {finfo['insn']} Insn, extern {[hex(x) for x in finfo['ext']]}")
    nl = H.layout_check()                           # hp_layout.h == read_hpdg.py (inkl. HP_PA_*), Felder ueberlappen nicht
    src = (HP_DIR / "hp_file.c").read_text()
    rows2 = re.findall(r'HPF_R2\("(\w+)", (\d), (HP_\w+)\)', src)
    assert [(a, getattr(RH, c), int(b)) for a, b, c in rows2] == RH.ROWS2, "HPF_ROWS2 != read_hpdg.ROWS2"
    assert all(off >= 0x2A0 and off + 4 * k <= 0x300 for nm, (off, k) in RH.FIELDS.items() if nm.startswith("PA_"))
    with layout2():
        tot, worst, rsample = selftest_random(hc, vt, 1800 if a.quick else 18000, 1801)
        nev = sum(tot[k] for k in "DUTO")
        print(f"Hooks (ARM, an den Hook-Adressen der Firmware) == Referenz: {nev} Ereignisse in {len(HLAY)} Adresslayouts (Periodik "
              f"{tot['T']}, Down {tot['D']}, Up {tot['U']}, op {tot['O']}); Poll oeffnet {tot['op4']}x, schliesst {tot['op3']}x "
              f"(davon this >= 0x80000000: {tot['hi_this']}), gebremst {tot['evB']}, Grenze {tot['evL']}; max {worst['ins']} Insn "
              f"(mit Anlegen {worst['ins_alloc']}), Stack {worst['stk']} B, am op-Aufruf {OP_DEPTH} B")
        print("  Stoerungen " + " ".join(f"{k[6:]}:{v}" for k, v in sorted(tot.items()) if k.startswith("fault_")) +
              f" | ohne Block {tot['noblk']} | Folgen {dict((k[5:], v) for k, v in tot.items() if k.startswith('scen_'))}")
        nsc, _ = selftest_scenarios(hc, vt)
        print(f"  {nsc} Szenarien mit ausgeschriebenen Erwartungen (Down verloren, Down zugestellt, verspaeteter Down, Up verloren, "
              f"OK-Lupe, AF, S2, jedes Gate einzeln, Bremse, Versuchsgrenze, op ohne Wirkung, Poll-Luecke, Block fehlt/Muell, "
              f"Adressen >= 0x80000000, Uhr): OK")
        rc = reader_compat()
        body = ROOT / "build/body/run176/HPDG0001.TXT"
        if body.exists():
            r, _h = replay(body, hc, vt)
            assert r["stuck"] >= 10 and r["stuck_opened"] + r.get("short", 0) == r["stuck"] and r["delivered_dbl"] == 0 and \
                r["up_lost_closed"] == r["up_lost"] and r["stuck_opened"] >= r["stuck_ring"], r
            lat = sorted(r["lat"])
            print(f"  Replay {body.relative_to(ROOT)} (Periodik-Takt {r['period']} ms): {r['presses']} Druecke im Ring, davon "
                  f"{r['skipped']} nicht im Normalzustand begonnen; {r['stuck']} ohne Down -> Poll oeffnet {r['stuck_opened']} "
                  f"(nach {lat[0]}..{lat[-1]} ms), {r['delivered']} mit Down -> Poll oeffnet zusaetzlich {r['delivered_dbl']}; "
                  f"{r['up_lost']} ohne Up -> Poll schliesst {r['up_lost_closed']}; read_hpdg.py liest die 1.76-Datei unveraendert {rc}")
        else:
            print("  Replay: build/body/run176/HPDG0001.TXT fehlt -> uebersprungen")
        lines, stat, depth, dop, dwr, insn, _fs = H.selftest_gui(fc, 60 if a.quick else 400, seed=1800)
        for x in lines:
            print("  FD3SN2 " + x)
        assert dop <= H.LIM_FS_OPEN and dwr <= H.LIM_FS_WRITE and depth <= 400, (dop, dwr, depth)
        print(f"  Status-Verteilung {dict(sorted(stat.items()))}; Stack max {depth} B, open/close {dop} B, write {dwr} B")
        ms, lay = sample_block(hc, vt)
        data, txt = selftest_e2e(ms, lay, fc, {PA.HP_PA_OPEN: 2, PA.HP_PA_CLOSE: 1, RH.HP_DN_TOTAL: 1, RH.HP_UP_TOTAL: 2,
                                               RH.HP_PL_RISE: 3, PA.HP_PA_OFAIL: 0, PA.HP_PA_CFAIL: 0})
        print(f"Ende zu Ende (Hook-Emulator -> FD3SN2 -> HPDG0001.TXT {len(data)} B, Kopf '{data[:35].decode()}' -> read_hpdg.py): OK")
        for x in txt:
            if "Poll-Aktion" in x or "ohne Wirkung" in x or "Lesart" in x:
                print("    | " + x.strip())
        if a.sample:
            Path(a.sample).write_bytes(data)
    ne, nf, nfd = selftest_file_equiv(fc, 12 if a.quick else 40)
    print(f"FD3SN2 gegen FD3SN (aus s76) ohne Diagnoseblock: {ne} Faelle, {nf} neue Dateien (davon {nfd} FD3D/FD3C bytegleich; HPDG "
          f"nur Layout-Zeichen), Menuezeile/Proben/Speicher gleich; Konstanten hp_layout.h == read_hpdg.py: {nl}")
    print("  " + selftest_groups())
    print(f"Selbsttests 1.80 OK ({time.time() - t0:.0f} s)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
