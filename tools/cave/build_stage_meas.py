#!/usr/bin/env python3
"""
build_stage_meas.py — Stufe 1.74 (Rueckweg 1.75): 1.72 + Zeitmessung der FDS-Schleife (Gesichtserkennung).
Notiz: notes/stage_fd3.md Abschnitt 24.

  FD3CM  C-Blob 0x02AAD000 (Slot wie FD3CN; tools/fd3/fd3_glue.c -DFD3_MEAS=1 auf den FD3CN-Schaltern): Producer
         (fd3_pre ...) wie 1.72; zusaetzlich Sprungtabelle +0x10 -> fd3_gf = Huelle um FdGetFrame (mt_pre, Original
         0x0279581C, mt_post). Messfeld = Dump-Block +0x5410..+0x54FF (FD3CROP.BIN, FD3SC unveraendert).
  HGF    0x02752FB4 `bl 0x0279581c` -> `bl 0x02AAD010`.

  PYTHONPATH=build/pytools:build/pylib python3 tools/cave/build_stage_meas.py [--quick|--entries|--check|--diff]
Image 74 = Stufe 72 mit FD3CM statt FD3CN + HGF + Version 1.74; 13r75 = Stufe 13 mit Version 1.75.
Auswertung der Karte: tools/fd3/read_meas.py FD3CROP.BIN
"""
import argparse, random, struct, sys, tempfile, time
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT / "tools/cave"))
sys.path.insert(0, str(ROOT / "tools/fd3"))
import build_stage_fd3 as F                     # noqa: E402
import build_stage_sdlog as S                   # noqa: E402
import build_stage_crop as C                    # noqa: E402
import build_stage_aniso as A                   # noqa: E402
import build_stage_starts as ST                 # noqa: E402
import build_stage_near as N                    # noqa: E402
import build_stage_eye2 as e2                   # noqa: E402
import build_stage13 as s13                     # noqa: E402
import read_meas as RM                          # noqa: E402

ROM_BASE, M32 = 0x02000000, 0xFFFFFFFF
FD3C_ADDR = F.FD3C_ADDR
GF_ENTRY = FD3C_ADDR + 0x10                     # Sprungtabelle, 5. Eintrag
HOOK_GF, HOOK_GF_ORIG, FW_GETFRAME = 0x02752FB4, "180a01eb", 0x0279581C
MT_OFF, MT_SIZE, MT_MAGIC = RM.MT_OFF, RM.MT_SIZE, RM.MT_MAGIC
MGR_GUARD, MGR_LVS, LVS_VT, LVCNT = 0x4041D9E8, 0x4048471C, 0x02A5EAE4, 0x4041DB28 + 0x44
MT_AHIP, MT_SLOT, MT_DESC0 = 0x4041E878, 0x4041E8B8, 0x404A7980
LIM_MT_INS, LIM_MT_STK = 1500, 160
VERSIONS = {74: "fd3 1.72 + Zeitmessung FDS-Schleife (FD3CM, HGF)", 75: "Rollback 13r nach Stufe 1.74"}
DESC_CM = ("C-Blob fd3 1.74 (zig, fd3_glue.c, Schalter wie FD3CN + -DFD3_MEAS=1): Producer wie FD3CN (1.72); Sprungtabelle "
           "+0x10 -> fd3_gf (Huelle um FdGetFrame 0x0279581C: mt_pre/mt_post, nur FDS-Task); Messfeld Dump-Block "
           "+0x5410..+0x54FF (Periode/Warten/Detect/Rest, HW-Kandidaten); schliesst FD3C..FD3CN aus")
DESC_GF = "Hook FdGetFrame in DetectOnce FUN_02752fa4: bl 0x0279581c -> bl 0x02AAD010 (FD3CM fd3_gf, Messung 1.74)"


def bl_word(src, dst):
    off = (dst - src - 8) >> 2
    assert (dst - src - 8) % 4 == 0 and -(1 << 23) <= off < (1 << 23)
    return struct.pack("<I", 0xEB000000 | (off & 0xFFFFFF))


def cm_defines():
    return N.cn_defines() + ["-DFD3_MEAS=1"]


def build_cm():
    v = e2.zig("version", capture=True).stdout.strip()
    assert v == F.ZIG_VERSION
    td = Path(tempfile.mkdtemp())
    elf = td / "fd3cm.elf"
    e2.zig("cc", *F.CFLAGS, *cm_defines(), "-I", str(F.FD3_DIR), str(F.FD3_DIR / "fd3_glue.c"), "-o", str(elf),
           "-T", str(F.FD3_DIR / "fd3.ld"), "-Wl,--gc-sections", "-Wl,--entry=fd3_entry", capture=True)
    d = elf.read_bytes()
    alloc, syms = e2.elf_symbols(d)
    assert sorted(a[0] for a in alloc) == [".model", ".text"], alloc
    shoff, = struct.unpack_from("<I", d, 0x20)
    shentsize, shnum, shstrndx = struct.unpack_from("<HHH", d, 0x2E)
    secs = [struct.unpack_from("<IIIIIIIIII", d, shoff + i * shentsize) for i in range(shnum)]
    stro = secs[shstrndx][4]
    nm = lambda o: d[stro + o:d.index(b"\0", stro + o)].decode()
    body = {nm(s[0]): d[s[4]:s[4] + s[5]] for s in secs if s[2] & 2 and s[5]}
    sym = {n: v for n, v, *_ in syms}
    assert sym.get("fd3_entry") == FD3C_ADDR
    return body[".text"], body[".model"], sym, sym["__fd3_code_end"]


def fw_facts(rd):
    """Belege im Original-Image fuer Hook und gelesene Adressen."""
    u = lambda a: struct.unpack("<I", rd(a, 4))[0]
    assert rd(HOOK_GF, 4).hex() == HOOK_GF_ORIG and bl_word(HOOK_GF, FW_GETFRAME).hex() == HOOK_GF_ORIG
    # DetectOnce: push {r2-r6,lr}; mov r4,r0; ldr r0,[r0,#0x1c]; add r1,r4,#4; bl; cmn r0,#4; mov r5,r0
    assert rd(0x02752FA4, 16).hex() == "7c402de90040a0e11c0090e5041084e2", rd(0x02752FA4, 16).hex()
    assert rd(0x02752FB8, 8).hex() == "040070e30050a0e1", rd(0x02752FB8, 8).hex()
    # FdGetFrame: push {r4,lr}; mov r4,r0; bl flush; bl flush; ldr r0,[r4,#0xc]; pop {r4,lr}; b Treiber
    assert rd(FW_GETFRAME, 8).hex() == "10402de90040a0e1" and rd(FW_GETFRAME + 0x10, 8).hex() == "0c0094e51040bde8"
    # Treiber: Zustand st, Deskriptor-Basis (GetFrame/IRQ), frameOut-Zeiger st+0x40
    assert u(0x024F3BB0) == MT_AHIP and u(0x024F5050) == MT_DESC0 and u(0x024F3C04) == MT_DESC0
    assert MT_SLOT == MT_AHIP + 0x40 and LVCNT == C_LVCNT()
    # LV-Singleton wie fd3_mline (MGR_GUARD/MGR_LVS/LVS_VT): vtable-Wort muss im ROM liegen
    assert ROM_BASE <= u(LVS_VT) < ROM_BASE + 0x1100000


def C_LVCNT():
    return 0x4041DB6C


def build():
    img = (ROOT / "build/fwdc230b_dec.bin").read_bytes()
    rd = lambda a, n: img[a - ROM_BASE:a - ROM_BASE + n]
    S.fw_facts(img)
    F.fw_facts(rd)
    fw_facts(rd)
    code, mdl, sym, cend = build_cm()
    assert FD3C_ADDR + len(code) <= F.FD3M_ADDR, f"FD3CM {len(code)} > Slot"
    assert rd(FD3C_ADDR, len(code)) == b"\xff" * len(code)
    sys.path.insert(0, str(ROOT / "tools"))
    from apply_patch import PATCHES
    assert PATCHES["FD3M"][2] == mdl, "Modell != FD3M"
    old = F.C_ALLOW[0]
    F.C_ALLOW[0] = old | {FW_GETFRAME}
    try:
        info = A.audit_blob_a(code, cend)
    finally:
        F.C_ALLOW[0] = old
    assert FW_GETFRAME in info["ext"], "fd3_gf ruft FdGetFrame nicht"
    info["sym"] = sym
    # Sprungtabelle: Eintrag 4 -> fd3_gf, sonst wie FD3CN (b fd3_pre/sel/post/menu, bx lr x2, b fd3_mline)
    tab = struct.unpack("<8I", code[:32])
    tgt = lambda i: FD3C_ADDR + 4 * i + 8 + ((tab[i] & 0xFFFFFF) << 2)
    assert tab[4] >> 24 == 0xEA and tgt(4) == sym["fd3_gf"] and tab[5] == tab[6] == 0xE12FFF1E
    assert tgt(0) == sym["fd3_pre"] and tab[7] >> 24 == 0xEA
    # Huelle: exakt 8 Befehle
    g = sym["fd3_gf"] - FD3C_ADDR
    w = struct.unpack("<8I", code[g:g + 32])
    assert w[0] == 0xE92D401F and w[2] == 0xE8BD000F and w[4] == 0xE1A04000 and w[6] == 0xE1A00004 and w[7] == 0xE8BD8010
    assert w[1] == struct.unpack("<I", bl_word(sym["fd3_gf"] + 4, sym["mt_pre"]))[0]
    assert w[3] == struct.unpack("<I", bl_word(sym["fd3_gf"] + 12, FW_GETFRAME))[0]
    assert w[5] == struct.unpack("<I", bl_word(sym["fd3_gf"] + 20, sym["mt_post"]))[0]
    scode, _ = C.build_sc()
    assert scode == PATCHES["FD3SC"][2]
    hooks = {"HGF": (HOOK_GF, bytes.fromhex(HOOK_GF_ORIG), bl_word(HOOK_GF, GF_ENTRY), DESC_GF)}
    return {"FD3CM": (FD3C_ADDR, code, DESC_CM)}, hooks, info


def version_entries():
    out = {}
    for n, d in VERSIONS.items():
        out[f"VN{n}A"] = (0x0200011C, b"\x0c", bytes([n]), f"Binaeres Versionsfeld KopieA: 1.{n} ({d})")
        out[f"VN{n}B"] = (0x0202001C, b"\x0c", bytes([n]), f"Binaeres Versionsfeld KopieB: 1.{n}")
        out[f"V{n}A"] = (0x02000166, b"12", str(n).encode(), f"ASCII KopieA: Menue 'Ver:1.{n}'")
        out[f"V{n}B"] = (0x02020066, b"12", str(n).encode(), f"ASCII KopieB: 1.{n}")
    return out


# ===========================================================================
# Referenz der Messung (Spiegel von mt_pre/mt_post in fd3_glue.c)
# ===========================================================================
class MRef:
    def __init__(self):
        self.m = bytearray(MT_SIZE)

    def r32(self, o): return struct.unpack_from("<I", self.m, o)[0]
    def w32(self, o, v): struct.pack_into("<I", self.m, o, v & M32)
    def r16(self, o): return struct.unpack_from("<H", self.m, o)[0]
    def add(self, o, v): self.w32(o, self.r32(o) + v)

    def h(self, o, i):
        v = self.r16(o + 2 * i)
        if v < 0xFFFF:
            struct.pack_into("<H", self.m, o + 2 * i, v + 1)

    def max16(self, o, v):
        v = min(v, 0xFFFF)
        if v > self.r16(o):
            struct.pack_into("<H", self.m, o, v)

    def get(self, pcnt):
        if self.r32(0) != MT_MAGIC:
            self.m[:] = bytes(MT_SIZE)
            self.w32(0x18, pcnt)
            self.w32(0, MT_MAGIC)

    def pre(self, now, ok, lv, pc, tp, tpok, a4c, a50):
        self.get(pc)
        if not ok:
            now = 0                                     # otm_ms laesst now = 0
        r, st = self.r32, self.r32(4)
        z = self.r16(0x5e)
        if st != 0:
            z = 0 if lv != r(0xc) else min(z + 1, 0xFFFF)
        if ok and st == 3 and r(0x20) < 0xFFFF:
            tE, tX = r(8), r(0x10)
            per, dlv = (now - tE) & M32, (lv - r(0xc)) & M32
            wait, work = (tX - tE) & M32, (now - tX) & M32
            if z > 2:
                self.add(0x24, 1)
            elif per > 2000 or dlv > 255 or wait > per:
                self.add(0x28, 1)
            else:
                nc, lw, dn = r(0x1c), (r(0x14) - r(0xc)) & M32, self.r16(0x5c)
                cc = RM.ccd(nc)
                self.add(0x20, 1); self.add(0x2c, per); self.add(0x30, wait); self.add(0x48, dlv)
                self.h(0x60, RM.cms(per)); self.h(0x70, RM.cms(wait))
                self.max16(0x54, per); self.max16(0x56, wait)
                self.h(0x90, min(dn, 3)); self.h(0x98, min(lw, 3))
                if nc != M32:
                    self.h(0xb0, cc); self.add(0x4c, nc)
                    if nc > r(0x50): self.w32(0x50, nc)
                det = (tp - tX) & M32
                if pc != r(0x18) and tpok == 1 and det <= work:
                    post = (now - tp) & M32
                    self.add(0x3c, 1); self.add(0x34, det); self.add(0x38, post)
                    self.h(0x80, RM.cms(det)); self.max16(0x58, det); self.max16(0x5a, post)
                    if nc != M32:
                        self.add(0xc0 + 4 * cc, det); self.h(0xe0, cc)
                elif pc == r(0x18):
                    self.add(0x44, 1); self.add(0x40, work); self.h(0xa0, RM.cms(work))
        dn = a50
        if a4c != M32 and dn != 0:
            dn -= 1
        if dn > 0x7FFFFFFF:
            dn = 0
        dn = min(dn, 0xFFFF)
        self.w32(8, now); self.w32(0xc, lv); self.w32(0x18, pc); self.w32(0x5c, dn | z << 16)
        self.w32(4, 1 if ok else 0)

    def post(self, rc, now, ok, lv, nc, pcnt):
        self.get(pcnt)
        if self.r32(4) != 1:
            return
        if rc != 0 or not ok:
            self.w32(4, 0)
            return
        self.w32(0x10, now); self.w32(0x14, lv); self.w32(0x1c, nc)
        self.w32(4, 3)


def selftest_unit(code, sym, n, seed):
    """fd3_gf ueber die Sprungtabelle (ARM, unicorn) gegen MRef: Zufallsfolgen (Takt, Warten, Producer, Kandidaten,
    LV steht, Pausen, Fehler). Prueft Messfeld bytegenau, Durchreichen von r0..r3/Rueckgabe, r4..r11/sp, Schreiben nur
    Messfeld + Stack, Befehls-/Stackbudget. Adresslayouts niedrig und >= 0x80000000."""
    from unicorn import Uc, UC_ARCH_ARM, UC_MODE_ARM, UC_HOOK_MEM_WRITE, UC_HOOK_CODE, UC_HOOK_MEM_UNMAPPED
    from unicorn.arm_const import (UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3, UC_ARM_REG_R4,
                                   UC_ARM_REG_SP, UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_CPSR)
    RET = 0x02AA0000
    rnd = random.Random(seed)
    tot = Counter()
    worst = dict(ins=0, stk=0)
    for layout, (LVS, BLK, K, STK) in (("LOW", (0x40600000, 0x40700000, 0x40710000, 0x40900000)),
                                       ("HIGH", (0x84000000, 0x87D50000, 0xBFF00000, 0x40900000)),
                                       ("MIX", (0x40600000, 0x9A000000, 0x40710000, 0x40900000))):
        mu = Uc(UC_ARCH_ARM, UC_MODE_ARM)
        mu.mem_map(0x02A00000, 0x200000)
        mu.mem_write(FD3C_ADDR, code)
        mu.mem_write(RET, b"\x1e\xff\x2f\xe1")
        for a in (F.FW_OTM, FW_GETFRAME):
            mu.mem_map(a & ~0xFFF, 0x1000)
            mu.mem_write(a, b"\x1e\xff\x2f\xe1")
        mu.mem_map(0x40400000, 0x100000)                # Firmware-Globals
        mu.mem_map(STK - 0x10000, 0x10000)
        for base, size in ((LVS, 0x10000), (BLK, 0x2000), (K, 0x6000)):
            mu.mem_map(base, size)
        w32 = lambda a, v: mu.mem_write(a, struct.pack("<I", v & M32))
        r32 = lambda a: struct.unpack("<I", mu.mem_read(a, 4))[0]
        FDS, SLOTP = LVS + 0xF000, 0x404F0000

        def setup():
            w32(MGR_GUARD, 1); w32(MGR_LVS, LVS); w32(LVS, LVS_VT); w32(LVS + 0x9740, FDS)
            w32(LVS + F.OFF_PTR, BLK); w32(LVS + F.OFF_PCHK, BLK ^ F.PTR_MAGIC)
            w32(BLK, F.BLK_MAGIC); w32(BLK + 4, BLK); w32(BLK + 8, F.BLK_SIZE_F)
            w32(BLK + C.B_KPTR, K); w32(BLK + C.B_KCHK, K ^ C.K_PTR_MAGIC)
            w32(K, C.K_MAGIC); w32(K + 4, K); w32(K + 8, C.K_SIZE); w32(K + 0x30, BLK)
            w32(MT_SLOT, SLOTP); w32(SLOTP, MT_DESC0 + 0x30); w32(MT_DESC0 + 0x30, 0x30)
        setup()
        st = dict(t=rnd.randrange(1 << 31), lv=rnd.getrandbits(32), otm_ok=True, rc=0, dwait=0, dlvw=0, nc=0, seen=None,
                  otm_calls=0)
        writes, errs = [], []

        def on_code(uc, addr, size, u):
            if addr == F.FW_OTM:
                st["otm_calls"] += 1
                if st["otm_ok"]:
                    p = uc.reg_read(UC_ARM_REG_R0)
                    uc.mem_write(p, struct.pack("<II", 0, st["t"] & M32))
                    uc.reg_write(UC_ARM_REG_R0, 0)
                else:
                    uc.reg_write(UC_ARM_REG_R0, 0xFFFFFFEF)
            elif addr == FW_GETFRAME:
                st["seen"] = tuple(uc.reg_read(r) for r in (UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3))
                st["sp_gf"] = uc.reg_read(UC_ARM_REG_SP)
                st["t"] = (st["t"] + st["dwait"]) & M32
                st["lv"] = (st["lv"] + st["dlvw"]) & M32
                w32(LVCNT, st["lv"])
                d = MT_DESC0 + 0x30 * rnd.randrange(4)             # Index 3 = Konfigurationskopie: ungueltig
                st["gf_calls"] += 1
                for rr in (UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3):
                    uc.reg_write(rr, rnd.getrandbits(32))            # Original darf r1..r3/ip zerstoeren
                # *0x4041E8B8 = Zeiger auf den frameOut-Slot (st+0x40), *Slot = Deskriptor (wie eye2_glue.c Quelle 2)
                if st["slot_ok"]:
                    w32(MT_SLOT, SLOTP); w32(SLOTP, d)
                elif rnd.random() < 0.5:
                    w32(MT_SLOT, rnd.choice((0, 0xC0000000, SLOTP + 2)))
                else:
                    w32(MT_SLOT, SLOTP); w32(SLOTP, rnd.choice((0, d + 4, MT_DESC0 + 0xC0, MT_DESC0 - 0x30)))
                w32(d, 0x30 if st["desc_ok"] else 0x31)
                st["dsel"] = d
                w32(d + 0x24, st["nc"])
                uc.reg_write(UC_ARM_REG_R0, st["rc"] & M32)
        mu.hook_add(UC_HOOK_CODE, on_code, begin=F.FW_OTM, end=F.FW_OTM)
        mu.hook_add(UC_HOOK_CODE, on_code, begin=FW_GETFRAME, end=FW_GETFRAME)
        mu.hook_add(UC_HOOK_MEM_WRITE, lambda uc, acc, a, sz, v, u: writes.append((a, sz)))
        mu.hook_add(UC_HOOK_MEM_UNMAPPED, lambda uc, acc, a, sz, v, u: errs.append((acc, hex(a))) or False)
        icount = [0]
        mu.hook_add(UC_HOOK_CODE, lambda uc, a, s, u: icount.__setitem__(0, icount[0] + 1), begin=FD3C_ADDR,
                    end=FD3C_ADDR + len(code))
        ref = MRef()

        def tally():
            if ref.r32(0) == MT_MAGIC:
                tot["_n_it"] += ref.r32(0x20); tot["_n_prod"] += ref.r32(0x3c); tot["_still"] += ref.r32(0x24)
                tot["_bad"] += ref.r32(0x28); tot["_nof"] += ref.r32(0x44)
                tot["_kand"] += sum(struct.unpack_from("<8H", ref.m, 0xb0))
        pcnt, tp, tpok, still_left, frozen = rnd.randrange(1000), 0, 0, 0, False
        for i in range(n):
            # ---- Szenario dieses Durchlaufs
            fault = rnd.choices(["none", "guard", "lvs0", "vt", "fds", "blk", "k", "kmagic"], [93, 1, 1, 1, 1, 1, 1, 1])[0]
            setup()
            if fault == "guard": w32(MGR_GUARD, 0)
            elif fault == "lvs0": w32(MGR_LVS, rnd.choice((0, LVS + 2, 0xC0000000)))
            elif fault == "vt": w32(LVS, LVS_VT ^ 4)
            elif fault == "blk": w32(LVS + F.OFF_PCHK, BLK ^ F.PTR_MAGIC ^ 1)
            elif fault == "k": w32(BLK + C.B_KCHK, K ^ C.K_PTR_MAGIC ^ 0x100)
            elif fault == "kmagic": w32(K, C.K_MAGIC ^ 1)
            fds_arg = FDS + (8 if fault == "fds" else 0)
            if still_left > 0:
                mode, still_left = "still", still_left - 1
            else:
                mode = rnd.choices(["lv", "still", "pause", "wrap"], [90, 4, 4, 2])[0]
                if mode == "still":
                    still_left = rnd.choice((0, 1, 2, 5, 12))
            st["otm_ok"] = rnd.random() > 0.02
            st["rc"] = rnd.choices([0, -4, -1, -6], [95, 2, 2, 1])[0]
            st["dwait"] = rnd.choice((0, 0, 1, 3, 12, 17, 33, 50, 67, 90, 150, 2500))
            st["dlvw"] = 0 if mode == "still" else rnd.choice((0, 0, 1, 2, 3, 4, 7))
            st["nc"] = rnd.choice((0, 1, 3, 4, 10, 11, 30, 31, 100, 101, 300, 301, 1000, 1001, 5000, rnd.getrandbits(16)))
            st["slot_ok"], st["desc_ok"] = rnd.random() > 0.03, rnd.random() > 0.03
            if i == n - 60:                             # M2: Zaehler kurz vor voll -> Messung friert bei 65535 ein
                tally()
                frozen = True
                ref.w32(0x20, 0xFFFD)
            if rnd.random() < 0.002 and not frozen:
                tally()
                w32(K + MT_OFF, 0)                       # Magic verloren -> Neuaufbau
                ref.m[0:4] = bytes(4)
            w32(BLK + 0x378, pcnt); w32(BLK + 0x24, tp); w32(BLK + 0x28, tpok)
            w32(LVCNT, st["lv"])
            a4c, a50 = rnd.choice((M32, 0, 1, 2)), rnd.choice((0, 1, 2, 3, 4, 0x80000001))
            w32(MT_AHIP + 0x4c, a4c); w32(MT_AHIP + 0x50, a50)
            mu.mem_write(K + MT_OFF, bytes(ref.m))
            before_k = bytes(mu.mem_read(K, C.K_SIZE))
            before_b = bytes(mu.mem_read(BLK, 0x1480))
            regs = [rnd.getrandbits(32) for _ in range(13)]
            regs[0], regs[1] = 0x40480000, fds_arg + 4
            for k in range(13):
                mu.reg_write(UC_ARM_REG_R0 + k if k < 13 else 0, regs[k])
            mu.reg_write(UC_ARM_REG_CPSR, 0x1F)
            mu.reg_write(UC_ARM_REG_SP, STK); mu.reg_write(UC_ARM_REG_LR, RET)
            writes.clear(); errs.clear(); icount[0] = 0
            st["seen"], st["otm_calls"], st["gf_calls"], st["dsel"] = None, 0, 0, None
            # ---- Referenz: pre mit dem Zustand VOR dem Aufruf
            active = fault == "none"
            t_pre, lv_pre = st["t"], st["lv"]
            if active:
                ref.pre(t_pre, st["otm_ok"], lv_pre, pcnt, tp, tpok, a4c, a50)
            mu.emu_start(GF_ENTRY, RET, count=200000)
            assert not errs and mu.reg_read(UC_ARM_REG_PC) == RET, (i, errs, hex(mu.reg_read(UC_ARM_REG_PC)))
            assert st["seen"] == (regs[0], regs[1], regs[2], regs[3]), "Argumente an FdGetFrame veraendert"
            assert st["gf_calls"] == 1, "FdGetFrame nicht genau einmal gerufen"
            assert st["sp_gf"] == STK - 8 and st["sp_gf"] % 8 == 0
            assert mu.reg_read(UC_ARM_REG_R0) == st["rc"] & M32, "Rueckgabe veraendert"
            for k in range(4, 12):
                assert mu.reg_read(UC_ARM_REG_R0 + k) == regs[k], f"r{k} veraendert"
            assert mu.reg_read(UC_ARM_REG_SP) == STK
            # post: mt_get(0) ohne fds-Pruefung -> bei fault 'fds' laeuft post mit Zustand von vorher
            if fault in ("none", "fds"):
                nc = st["nc"] if st["slot_ok"] and st["desc_ok"] and st["dsel"] != MT_DESC0 + 0x90 else M32
                ref.post(st["rc"], st["t"], st["otm_ok"], st["lv"], nc, pcnt)
            got = bytes(mu.mem_read(K + MT_OFF, MT_SIZE))
            if got != bytes(ref.m):
                dif = [j for j in range(MT_SIZE) if got[j] != ref.m[j]]
                raise AssertionError(f"{layout} Lauf {i} ({fault}/{mode}): Messfeld +{dif[0]:#x}..+{dif[-1]:#x} != Referenz")
            after_k = bytearray(mu.mem_read(K, C.K_SIZE))
            after_k[MT_OFF:MT_OFF + MT_SIZE] = before_k[MT_OFF:MT_OFF + MT_SIZE]
            assert bytes(after_k) == before_k and bytes(mu.mem_read(BLK, 0x1480)) == before_b, "Schreiben ausserhalb Messfeld"
            lo = STK
            for a, sz in writes:
                if K + MT_OFF <= a and a + sz <= K + MT_OFF + MT_SIZE:
                    continue
                assert STK - 0x1000 <= a < STK, f"Schreiben {a:#x}"
                lo = min(lo, a)
            if fault != "none" and fault != "fds":
                assert not [w for w in writes if not STK - 0x1000 <= w[0] < STK], "Schreiben trotz Fehlerpfad"
            worst["ins"] = max(worst["ins"], icount[0]); worst["stk"] = max(worst["stk"], STK - lo)
            tot[fault] += 1
            # ---- Zeit bis zum naechsten Eintritt: Detect, evtl. Producer, Rest
            det = rnd.choice((0, 1, 2, 4, 6, 9, 15, 25, 45, 70, 130))
            st["t"] = (st["t"] + det) & M32
            if rnd.random() < 0.7:
                pcnt += 1
                tpok = 1 if rnd.random() > 0.03 else 0
                tp = st["t"] if rnd.random() > 0.03 else (st["t"] - rnd.choice((500, 5000))) & M32
                st["t"] = (st["t"] + rnd.choice((0, 1, 2, 5, 9, 14, 30, 60, 100))) & M32
            if mode == "pause":
                st["t"] = (st["t"] + rnd.choice((2001, 5000, 60000))) & M32
                st["lv"] = (st["lv"] + rnd.choice((1, 300, 4000))) & M32
            elif mode == "wrap":
                st["t"], st["lv"] = 0xFFFFFFF0 + rnd.randrange(8), 0xFFFFFFFD
            elif mode == "lv":
                st["lv"] = (st["lv"] + rnd.choice((0, 1, 1, 2, 3, 5))) & M32
        if not frozen:
            tally()
        assert frozen and ref.r32(0x20) == 0xFFFF and sum(struct.unpack_from("<8H", ref.m, 0x60)) < 0xFFFF
    assert worst["ins"] <= LIM_MT_INS and worst["stk"] <= LIM_MT_STK, worst
    assert tot["_n_it"] > n and tot["_n_prod"] > n // 2 and tot["_still"] > n // 50 and tot["_bad"] > n // 50 and \
        tot["_nof"] > n // 10 and tot["_kand"] > n, dict(tot)
    return dict(n=3 * n, worst=worst, tot=dict(tot))


def selftest_same(res, n_seq, n_frames, seed):
    """Producer FD3CM == FD3CN (1.72) mit Yaw-Folgen: ALLE Speicherregionen (inkl. Block, Dump-Block), Register,
    OS-Aufrufe, Invalidate-Folge — der Producer darf sich durch FD3_MEAS nicht aendern."""
    import numpy as np
    rnd = random.Random(seed)
    nr = np.random.default_rng(seed)
    es, en = F.Emu(res, "FD3CN"), F.Emu(res, "FD3CM")
    L = F.L_LVS
    frames = subst = 0
    with N.near_ref(True):
        for sq in range(n_seq):
            geom, ab, iod = A.scene_pick(rnd, "modes")
            scn = A.FSceneA(rnd, nr, geom, ab, iod_fd=iod, qbody=rnd.random() < 0.5)
            state = [0] * 6
            S_, D_ = e2.fresh_words(rnd)
            lvc, t = rnd.getrandbits(32), rnd.randrange(1 << 20)
            keep = {}
            for fr in range(n_frames):
                b = scn.build(state, S_, D_, off_e=0.2, blank=rnd.random() < 0.05, lvcnt=lvc)
                e2.caller_frame(b["mem"], scn.g)
                mm = b["mem"]
                seq = F.otm_seq_default(rnd, t, n=24)
                regs = e2.init_regs(dict(g=scn.g, midx=scn.midx), rnd)
                out = {}
                for nm, emu in (("S", es), ("N", en)):
                    m = F.copy_mem(mm)
                    if nm in keep:
                        m.reg[F.HEAP][:] = keep[nm][0]
                        m.wr(L + F.OFF_PTR, 4, keep[nm][1]); m.wr(L + F.OFF_PCHK, 4, keep[nm][1] ^ F.PTR_MAGIC)
                    os_ = C.KOS(seq, tick=50)
                    st = C.run_producer_k(emu, dict(mem=m, planes=b["planes"], regs=regs), os_, None)
                    assert not st["errors"], (nm, st["errors"][:3])
                    out[nm] = (m, st, os_)
                    keep[nm] = (bytes(m.reg[F.HEAP]), m.r32(L + F.OFF_PTR))
                (ms, ss, os_s), (mn, sn, os_n) = out["S"], out["N"]
                for base in ms.reg:
                    if base == F.STK_LO:
                        continue
                    if ms.reg[base] != mn.reg[base]:
                        a_, b_ = ms.reg[base], mn.reg[base]
                        dif = [i for i in range(len(a_)) if a_[i] != b_[i]]
                        raise AssertionError(f"Speicher {base:#x}+{dif[0]:#x}..{dif[-1]:#x} FD3CM != FD3CN")
                assert (ss["pc"], ss["regs"]) == (sn["pc"], sn["regs"])
                assert os_s.log == os_n.log and (os_s.n_otm, os_s.extra) == (os_n.n_otm, os_n.extra)
                assert ss["inval"] == sn["inval"]
                blk = mn.r32(L + F.OFF_PTR)
                if blk and F.ptr_ok(blk, 4):
                    subst += mn.r32(blk + 0x2c) == 1
                frames += 1
                state = [mn.r32(L + s13.STATE_OFF + 4 * k) for k in range(6)]
                lvc = (lvc + rnd.randrange(1, 5)) & M32
                t += rnd.randrange(30, 120)
                scn.step_motion()
    assert subst > frames // 10, (subst, frames)
    return frames, subst


def selftest_groups():
    sys.path.insert(0, str(ROOT / "tools"))
    import apply_patch as ap
    import build_all as ba
    ok74, ok72 = ba.STAGES["74"][2].split(","), ba.STAGES["72"][2].split(",")
    assert not ap.check_groups(ok74), ap.check_groups(ok74)
    core = lambda l: [x for x in l if not x.startswith("V")]
    assert [{"FD3CN": "FD3CM"}.get(x, x) for x in core(ok72)] + ["HGF"] == core(ok74), (core(ok72), core(ok74))
    bad = {"FD3CM + FD3CN": ok74 + ["FD3CN"], "HGF ohne FD3CM": [x for x in ok72] + ["HGF"],
           "FD3CM ohne FD3M": [x for x in ok74 if x != "FD3M"],
           "74 mit Version 72": core(ok74) + ["VN72A", "VN72B", "V72A", "V72B", "VN74A"]}
    for k, lst in bad.items():
        assert ap.check_groups(lst), f"nicht abgewiesen: {k}"
    return f"apply_patch-Gruppen: 74 gueltig, {len(bad)} Negativfaelle abgewiesen"


def image_diff():
    out, bad = [], 0
    V = [(0x0200011C, 0x0200011D), (0x02000166, 0x02000168), (0x020001F0, 0x020001F4), (0x0202001C, 0x0202001D),
         (0x02020066, 0x02020068)]
    for tag, base, allowed in (("s74", "s72", V + [(FD3C_ADDR, F.FD3M_ADDR), (HOOK_GF, HOOK_GF + 4)]),
                               ("s13r75", "s13r73", V)):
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
        out.append(f"{tag} vs {base}: " + ", ".join(f"{x:#x}..{y - 1:#x}" for x, y in rr) + f"; unerwartet: {unexp or 'keine'}")
        bad += len(unexp)
    a = (ROOT / "build/fwdc230b_dec_s72.bin").read_bytes()
    b = (ROOT / "build/fwdc230b_dec_s74.bin").read_bytes()
    hk = b[HOOK_GF - ROM_BASE:HOOK_GF - ROM_BASE + 4]
    ok = hk == bl_word(HOOK_GF, GF_ENTRY)
    out.append(f"  HGF {HOOK_GF:#x}: {hk.hex()} ({'bl 0x02AAD010' if ok else 'FALSCH'})")
    bad += not ok
    for lo, hi, nm in ((0x02AA2000, 0x02AA8000, "Caves Stufe 15/B&W"), (0x02AA8000, 0x02AAD000, "eye2/CAVE4E/CAVEV3"),
                       (0x02AB4000, 0x02AE0000, "Modell"), (0x02AE0000, 0x02AE4000, "FD3SC")):
        same = a[lo - ROM_BASE:hi - ROM_BASE] == b[lo - ROM_BASE:hi - ROM_BASE]
        out.append(f"  {nm} {lo:#x}..{hi - 1:#x}: {'bytegleich 1.72' if same else 'VERSCHIEDEN'}")
        bad += not same
    return out, bad


def main():
    ap = argparse.ArgumentParser()
    for o in ("--entries", "--check", "--quick", "--diff"):
        ap.add_argument(o, action="store_true")
    a = ap.parse_args()
    if a.diff:
        out, bad = image_diff()
        print("\n".join(out))
        return 1 if bad else 0
    res, hooks, info = build()
    ver = version_entries()
    blq = lambda x: 'b"' + "".join(f"\\x{c:02x}" if c < 0x20 or c > 0x7e else chr(c) for c in x) + '"'
    if a.entries:
        for k, v in res.items():
            addr, code, desc = v
            print(f'    "{k}": (0x{addr:08X}, b"\\xff"*{len(code)}, bytes.fromhex("{code.hex()}"),\n             "{desc}"),')
        for k, (addr, o, n, d) in hooks.items():
            print(f'    "{k}": (0x{addr:08X}, bytes.fromhex("{o.hex()}"), bytes.fromhex("{n.hex()}"),\n            "{d}"),')
        for k, (addr, o, n, d) in ver.items():
            print(f'    "{k}": (0x{addr:08X}, {blq(o)}, {blq(n)}, "{d}"),')
        return 0
    if a.check:
        sys.path.insert(0, str(ROOT / "tools"))
        from apply_patch import PATCHES
        bad = 0
        items = {k: (v[0], b"\xff" * len(v[1]), v[1]) for k, v in res.items()}
        items.update({k: (x[0], x[1], x[2]) for k, x in hooks.items()})
        items.update({k: (x[0], x[1], x[2]) for k, x in ver.items()})
        for k, (addr, orig, code) in items.items():
            p = PATCHES.get(k)
            ok = p is not None and p[0] == addr and p[1] == orig and p[2] == code
            print(f"{k:7} {'OK' if ok else 'MISMATCH'}")
            bad += not ok
        return 1 if bad else 0
    t0 = time.time()
    code = res["FD3CM"][1]
    print(f"FD3CM: {len(code)} B @ {FD3C_ADDR:#x} (Ende {FD3C_ADDR + len(code):#x}), {info['insn']} Insn, "
          f"max sub sp {info['max_sub']}, extern {[hex(x) for x in sorted(info['ext'])]}")
    print(f"HGF: {HOOK_GF:#x} {HOOK_GF_ORIG} -> {hooks['HGF'][2].hex()} (bl {GF_ENTRY:#x} -> fd3_gf {info['sym']['fd3_gf']:#x})")
    u = selftest_unit(code, info["sym"], 2000 if a.quick else 20000, 1741)
    print(f"fd3_gf/mt_pre/mt_post (ARM) == Referenz: {u['n']} Durchlaeufe in 3 Adresslayouts; max {u['worst']['ins']} Insn, "
          f"Stack {u['worst']['stk']} B; {u['tot']}")
    resf, finfo = F.build()
    F._SYM.update(finfo["FD3CT"]["sym"])
    resc, _i1, _i2 = C.build()
    resa, _ia = A.build()
    ress, _is = ST.build()
    resn, _in = N.build()
    resall = A.register_blob(resf, resc, resa)
    resall["FD3CS"], resall["FD3CN"], resall["FD3CM"] = ress["FD3CS"], resn["FD3CN"], res["FD3CM"]
    for nm in ("FD3CS", "FD3CN", "FD3CM"):
        if nm not in F.FAST_BLOBS:
            F.FAST_BLOBS += (nm,); F.DIAG_BLOBS += (nm,); F.HIRAM_BLOBS += (nm,); F.EYE2_FOR[nm] = "EYE2C4"
    with F.layout("LOW", True), F.fastcfg():
        n1, s1 = selftest_same(resall, 3 if a.quick else 10, 10 if a.quick else 14, 7410)
    with F.layout("HE", True), F.fastcfg():
        n2, s2 = selftest_same(resall, 1 if a.quick else 4, 10, 7411)
    print(f"Producer FD3CM == FD3CN (1.72), alle Regionen: {n1 + n2} Laeufe (LOW {n1}, HE {n2}), {s1 + s2} Ersetzungen")
    print("  " + selftest_groups())
    print(f"Selbsttests 1.74 OK ({time.time() - t0:.0f} s)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
