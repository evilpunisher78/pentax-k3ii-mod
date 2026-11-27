#!/usr/bin/env python3
"""
ahfd_emu.py — fuehrt die AHFD-Gesichtserkennungsbibliothek (FW 1.12, ARM) in unicorn aus.

Ablauf wie FDLS (FUN_0273ab30/ac28/acc8/ad50/adac), aber direkt gegen die Lib-Vtables:
  lib = 0x02ec2d7c (Vtable 0x02f1393c): Init(+4), CreateDetector(+8), GetWorkSize(+0xc)
  det (Vtable 0x02ec4244): Detect(+4), GetNext(+8), GetMainFace(+0x14)
Die AHIP-Hardware (Kaskaden-Scan, Histogramme, Y/Chroma-Ebenen) wird durch Python ersetzt:
  Deskriptor (0x30 B) {0x30, Y, C1, C2, Y2x=0, p4, p5, Hist(3x256 u32), tag, nCand, Cand*}
  Kandidat 8 B: w0 = score(bits0..19) | klasse<<24 ; w1 = skalenidx | cx<<8 | cy<<20.
Nutzung als Modul: AHFD(W,H).detect(y_u8, candidates) -> (rc, faces, stats)
"""
import os, struct, sys
import numpy as np
from unicorn import Uc, UC_ARCH_ARM, UC_MODE_ARM, UC_HOOK_BLOCK, UC_HOOK_MEM_UNMAPPED, \
    UC_HOOK_MEM_WRITE, UcError
from unicorn.arm_const import *
from capstone import Cs, CS_ARCH_ARM, CS_MODE_ARM

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
IMG = os.path.join(ROOT, "build", "fwdc230b_dec.bin")

ROM, ROM_SZ = 0x02000000, 0x01100000
RAM, RAM_SZ = 0x40000000, 0x00800000
DATA_ROM, DATA_RAM, DATA_LEN = 0x02A84504, 0x404094B0, 0x15EB0
WRK, WRK_SZ = 0x60000000, 0x01000000     # Lib-Heap, Bilder, Deskriptor
STK, STK_SZ = 0x70000000, 0x00100000
TRAP = 0x7F000000

LIB = 0x02EC2D7C
SCALES = 0x02EC3950                       # 39 x u32 Q10
POSE_LIST0 = 0x4041D8F0                   # Lage 0 (FDLS: *DAT_0273b018 = 0x4041d8ec+4)

# Speicherplan im WRK-Bereich
A_HEAP = WRK + 0x000000                   # 0x32000 Lib-Arbeitsspeicher
A_CFG = WRK + 0x040000
A_OUT = WRK + 0x040100                    # &alloc, &iface, &det
A_DESC = WRK + 0x040200
A_HIST = WRK + 0x041000
A_CAND = WRK + 0x042000                   # bis 0xbfe8 B
A_Y = WRK + 0x100000
A_C1 = WRK + 0x140000
A_C2 = WRK + 0x150000
A_P4 = WRK + 0x160000
WORKSIZE = 0x32000

u32 = lambda b, o=0: struct.unpack_from("<I", b, o)[0]


class EmuFault(Exception):
    pass


class AHFD:
    def __init__(self, W=320, H=178, flags=9, minface=0xe, poses=None, cfg18=0, cfg1c=0,
                 maxfaces=16, rom_writes_fatal=False):
        assert W % 8 == 0 and H % 2 == 0
        self.W, self.H = W, H
        img = open(IMG, "rb").read()
        self.img = img
        uc = Uc(UC_ARCH_ARM, UC_MODE_ARM)
        try:
            from unicorn.arm_const import UC_CPU_ARM_CORTEX_A9
            uc.ctl_set_cpu_model(UC_CPU_ARM_CORTEX_A9)
        except Exception:
            pass
        self.uc = uc
        uc.mem_map(ROM, ROM_SZ)
        uc.mem_write(ROM, img[:ROM_SZ])
        uc.mem_map(RAM, RAM_SZ)
        uc.mem_write(DATA_RAM, img[DATA_ROM - ROM:DATA_ROM - ROM + DATA_LEN])
        uc.mem_map(WRK, WRK_SZ)
        uc.mem_map(STK, STK_SZ)
        uc.mem_map(TRAP, 0x1000)
        uc.mem_write(TRAP, b"\xfe\xff\xff\xea")  # b .
        # VFP/NEON an
        cp = uc.reg_read(UC_ARM_REG_C1_C0_2)
        uc.reg_write(UC_ARM_REG_C1_C0_2, cp | 0xF00000)
        uc.reg_write(UC_ARM_REG_FPEXC, 0x40000000)
        # Statistik: Instruktionen/Speicherinsns pro Block (statisch gezaehlt)
        self.md = Cs(CS_ARCH_ARM, CS_MODE_ARM)
        self.blk = {}
        self.icount = 0
        self.mcount = 0
        self.fn_hist = None
        uc.hook_add(UC_HOOK_BLOCK, self._hb)
        uc.hook_add(UC_HOOK_MEM_UNMAPPED, self._hunm)
        self.rom_writes = []
        uc.hook_add(UC_HOOK_MEM_WRITE, self._hrw, begin=ROM, end=ROM + ROM_SZ - 1)
        self.rom_writes_fatal = rom_writes_fatal

        # --- Init(lib, mem, size, &alloc)
        lib_vt = u32(self.rd(LIB, 4))
        self.lib_vt = lib_vt
        rc = self.call(u32(self.rd(lib_vt + 4, 4)), [LIB, A_HEAP, WORKSIZE, A_OUT])
        if rc != 0:
            raise EmuFault(f"Init rc={rc:#x}")
        self.alloc = u32(self.rd(A_OUT, 4))
        # --- Config (0x2c), wie FDLS FUN_0273ab30
        if poses is None:
            pose_ptr = POSE_LIST0
        else:
            pose_ptr = A_CFG + 0x80
            self.wr(pose_ptr, struct.pack("<%dI" % (len(poses) + 1), *poses, 0))
        cfg = struct.pack("<11I", 0x2C, flags, W, H, minface, pose_ptr, cfg18, cfg1c & 0xFFFFFFFF,
                          0, maxfaces, 0)
        self.wr(A_CFG, cfg)
        ws = self.call(u32(self.rd(lib_vt + 0xC, 4)), [LIB, A_CFG])
        if ws > WORKSIZE:
            raise EmuFault(f"WorkSize {ws:#x} > {WORKSIZE:#x}")
        # --- CreateDetector(lib, alloc, cfg, &iface, &det)
        self.wr(STK + STK_SZ - 0x100, struct.pack("<I", A_OUT + 8))   # 5. Arg auf Stack
        rc = self.call(u32(self.rd(lib_vt + 8, 4)), [LIB, self.alloc, A_CFG, A_OUT + 4],
                       stack_args=[A_OUT + 8])
        if rc != 0:
            raise EmuFault(f"CreateDetector rc={rc:#x}")
        self.det = u32(self.rd(A_OUT + 8, 4))
        self.iface = u32(self.rd(A_OUT + 4, 4))
        self.det_vt = u32(self.rd(self.det, 4))
        self.core = u32(self.rd(self.det + 0x24, 4))
        slot = u32(self.rd(self.det + 0x48, 4))
        self.slot = slot
        # Skalenliste der Lib (core+4, Anzahl core+8)
        n = self.rd(self.core + 8, 1)[0]
        sp = u32(self.rd(self.core + 4, 4))
        self.scales = list(struct.unpack("<%dI" % n, self.rd(sp, 4 * n)))
        self.win = struct.unpack("<H", self.rd(self.core + 10, 2))[0]
        self.init_icount = self.icount
        self.frame = 0

    # ------------------------------------------------------------ Emu-Basis
    def rd(self, a, n):
        return bytes(self.uc.mem_read(a, n))

    def wr(self, a, b):
        self.uc.mem_write(a, bytes(b))

    def _hb(self, uc, addr, size, _):
        b = self.blk.get(addr)
        if b is None or b[0] != size:
            code = bytes(uc.mem_read(addr, size))
            ni = nm = 0
            for ins in self.md.disasm(code, addr):
                ni += 1
                m = ins.mnemonic
                if m.startswith(("ldr", "str", "ldm", "stm", "push", "pop", "vld", "vst", "pld")):
                    if m.startswith(("ldm", "stm", "push", "pop", "vldm", "vstm", "vpush", "vpop")):
                        nm += max(1, ins.op_str.count(",") + 1 - (0 if m[:4] in ("push", "pop ") or m.startswith(("vpush", "vpop")) else 1))
                    else:
                        nm += 1
            b = (size, ni, nm)
            self.blk[addr] = b
        self.icount += b[1]
        self.mcount += b[2]
        if self.fn_hist is not None:
            self.fn_hist[addr] = self.fn_hist.get(addr, 0) + b[1]

    def _hunm(self, uc, access, addr, size, value, _):
        pc = uc.reg_read(UC_ARM_REG_PC)
        self.fault = f"unmapped access {access} @{addr:#x} size {size} pc={pc:#x} lr={uc.reg_read(UC_ARM_REG_LR):#x}"
        return False

    def _hrw(self, uc, access, addr, size, value, _):
        pc = uc.reg_read(UC_ARM_REG_PC)
        if len(self.rom_writes) < 50:
            self.rom_writes.append((pc, addr, size, value))

    def call(self, fn, args, stack_args=(), max_insn=0):
        uc = self.uc
        sp = STK + STK_SZ - 0x100
        if stack_args:
            self.wr(sp, struct.pack("<%dI" % len(stack_args), *stack_args))
        uc.reg_write(UC_ARM_REG_CPSR, 0x1F)  # SYS, ARM (vor SP setzen: gebankte Register)
        regs = [UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3]
        for r, v in zip(regs, args):
            uc.reg_write(r, v & 0xFFFFFFFF)
        uc.reg_write(UC_ARM_REG_SP, sp)
        uc.reg_write(UC_ARM_REG_LR, TRAP)
        self.fault = None
        try:
            uc.emu_start(fn, TRAP, count=max_insn)
        except UcError as e:
            raise EmuFault(f"{e} pc={uc.reg_read(UC_ARM_REG_PC):#x} lr={uc.reg_read(UC_ARM_REG_LR):#x} {self.fault or ''}")
        if uc.reg_read(UC_ARM_REG_PC) != TRAP:
            raise EmuFault(f"stopped at {uc.reg_read(UC_ARM_REG_PC):#x}")
        return uc.reg_read(UC_ARM_REG_R0)

    # ------------------------------------------------------------ Frame-Eingabe
    def scale_index_for(self, size):
        """naechster Skalenindex fuer Kantenlaenge size (FD-px)."""
        best, bi = 1e9, 0
        for i, s in enumerate(self.scales):
            sz = (s * (self.win - 1) + 0x400) >> 10
            if abs(sz - size) < best:
                best, bi = abs(sz - size), i
        return bi

    def size_of(self, idx):
        return (self.scales[idx] * (self.win - 1) + 0x400) >> 10

    def write_frame(self, y, cands):
        W, H = self.W, self.H
        y = np.ascontiguousarray(y, dtype=np.uint8)
        assert y.shape == (H, W)
        self.wr(A_Y, y.tobytes())
        neutral = bytes([128]) * (W * H // 4)
        self.wr(A_C1, neutral)
        self.wr(A_C2, neutral)
        # p4 (halbe Aufloesung, Haut-/Hilfsebene [vermutet]) -> 0, p5 (Integral) -> NULL
        self.wr(A_P4, bytes(W * H // 4))
        # Histogramme: Y aus Bild, Chroma alles bei 128; Summe = W*H-0x500 (core+0xa4)
        tot = W * H - 0x500
        hy = np.bincount(y.ravel(), minlength=256).astype(np.float64)
        hy = np.floor(hy * tot / hy.sum()).astype(np.int64)
        hy[int(np.median(y))] += tot - hy.sum()
        hc = np.zeros(256, np.int64)
        hc[128] = tot
        self.wr(A_HIST, struct.pack("<768I", *hy.tolist(), *hc.tolist(), *hc.tolist()))
        blob = b"".join(struct.pack("<II", w0, w1) for (w0, w1) in cands)
        assert len(blob) <= 0xBFE8
        self.wr(A_CAND, blob)
        desc = struct.pack("<12I", 0x30, A_Y, A_C1, A_C2, 0, A_P4, 0, A_HIST, 0,
                           len(cands), A_CAND, 0)
        self.wr(A_DESC, desc)
        self.wr(self.slot, struct.pack("<I", A_DESC))

    @staticmethod
    def make_cand(cx, cy, scale_idx, cls=0, score=1000):
        return ((score & 0xFFFFF) | ((cls & 0x3F) << 24),
                (scale_idx & 0xFF) | ((int(cx) & 0x3FF) << 8) | ((int(cy) & 0x3FF) << 20))

    # ------------------------------------------------------------ Detect
    def detect(self, y, cands, profile=False):
        self.write_frame(y, cands)
        i0, m0 = self.icount, self.mcount
        if profile:
            self.fn_hist = {}
        rc = self.call(u32(self.rd(self.det_vt + 4, 4)), [self.det])
        if rc & 0x80000000:
            rc -= 1 << 32
        stats = {"insn": self.icount - i0, "mem": self.mcount - m0}
        if profile:
            stats["blocks"] = self.fn_hist
            self.fn_hist = None
        self.frame += 1
        faces = self.results()
        return rc, faces, stats

    def results(self):
        n = u32(self.rd(self.det + 8, 4))
        base = u32(self.rd(self.det + 0xC, 4))
        out = []
        for i in range(n):
            r = struct.unpack("<25i", self.rd(base + i * 100, 100))
            f = {"x": r[1] / 256, "y": r[2] / 256, "w": r[3] / 256, "h": r[4] / 256,
                 "roll": r[5], "yaw": r[6], "conf": r[7], "id": r[8],
                 "eye1": tuple(v / 256 for v in r[9:13]), "eye2": tuple(v / 256 for v in r[13:17]),
                 "mouth": tuple(v / 256 for v in r[17:21]), "raw": r}
            out.append(f)
        return out

    def reset(self):
        self.call(u32(self.rd(self.det_vt + 0xC, 4)), [self.det])


if __name__ == "__main__":
    a = AHFD()
    print("init ok: det=%#x core=%#x insn=%d scales=%d win=%d" % (a.det, a.core, a.icount, len(a.scales), a.win))
    print("sizes:", [a.size_of(i) for i in range(len(a.scales))])
    print("ROM writes:", [(hex(p), hex(x)) for p, x, s, v in a.rom_writes[:10]])
    y = np.full((a.H, a.W), 100, np.uint8)
    rc, faces, st = a.detect(y, [])
    print("empty frame rc", rc, faces, st)
