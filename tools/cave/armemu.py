#!/usr/bin/env python3
"""
armemu.py — winziger ARM-Interpreter (A32, LE) fuer die Selbsttests der Cave-Builder.

Deckt genau die Instruktionen ab, die die Cave-Routinen benutzen (Capstone dekodiert, die Semantik
steht hier). Unbekannte Instruktionen -> Exception (kein stilles Weiterlaufen).
Speicher: dict Byte-Adresse -> Wert; ungeschriebene Bytes lesen als Muell-Exception, ausser
`mem_default` ist gesetzt. Aufrufe an Firmware-Helfer werden ueber `hooks` {adresse: fn(cpu)} emuliert.
"""
from capstone import Cs, CS_ARCH_ARM, CS_MODE_ARM
from capstone import arm as A

M32 = 0xFFFFFFFF
REGS = {A.ARM_REG_R0 + i: i for i in range(13)}
REGS.update({A.ARM_REG_SB: 9, A.ARM_REG_SL: 10, A.ARM_REG_FP: 11, A.ARM_REG_IP: 12,
             A.ARM_REG_SP: 13, A.ARM_REG_LR: 14, A.ARM_REG_PC: 15})


class EmuError(Exception):
    pass


class Cpu:
    def __init__(self, code_regions, hooks=None, mem_default=None):
        """code_regions: {addr: bytes}; hooks: {addr: fn(cpu)} (wird wie 'bx lr' beendet)."""
        self.md = Cs(CS_ARCH_ARM, CS_MODE_ARM)
        self.md.detail = True
        self.code = {}
        for base, blob in code_regions.items():
            for ins in self.md.disasm(blob, base):
                self.code[ins.address] = ins
        self.hooks = hooks or {}
        self.mem = {}
        self.mem_default = mem_default
        self.r = [0] * 16
        self.N = self.Z = self.C = self.V = False
        self.steps = 0
        self.trace_mem = []      # (rw, addr, size, val)

    # ---------------- Speicher
    def rd8(self, a):
        if a in self.mem:
            return self.mem[a]
        if self.mem_default is None:
            raise EmuError(f"Lesen ungeschriebener Speicher {a:#x}")
        return self.mem_default

    def rd(self, a, n):
        v = 0
        for i in range(n):
            v |= self.rd8(a + i) << (8 * i)
        self.trace_mem.append(("r", a, n, v))
        return v

    def wr(self, a, n, v):
        if a % n:
            raise EmuError(f"unaligned {n}B-Store {a:#x}")
        self.trace_mem.append(("w", a, n, v & ((1 << (8 * n)) - 1)))
        for i in range(n):
            self.mem[a + i] = (v >> (8 * i)) & 0xFF

    def load(self, a, data):
        for i, b in enumerate(data):
            self.mem[a + i] = b

    # ---------------- Hilfen
    def cond(self, cc):
        N, Z, C, V = self.N, self.Z, self.C, self.V
        return {
            A.ARM_CC_INVALID: True, A.ARM_CC_AL: True,
            A.ARM_CC_EQ: Z, A.ARM_CC_NE: not Z, A.ARM_CC_HS: C, A.ARM_CC_LO: not C,
            A.ARM_CC_MI: N, A.ARM_CC_PL: not N, A.ARM_CC_VS: V, A.ARM_CC_VC: not V,
            A.ARM_CC_HI: C and not Z, A.ARM_CC_LS: (not C) or Z,
            A.ARM_CC_GE: N == V, A.ARM_CC_LT: N != V,
            A.ARM_CC_GT: (not Z) and N == V, A.ARM_CC_LE: Z or N != V,
        }[cc]

    def reg(self, r):
        i = REGS[r]
        return (self.r[15] + 8) & M32 if i == 15 else self.r[i]

    def setreg(self, r, v):
        self.r[REGS[r]] = v & M32

    def op2(self, op):
        """Wert + Schieber-Carry eines Operanden."""
        if op.type == A.ARM_OP_IMM:
            return op.imm & M32, self.C
        if op.type != A.ARM_OP_REG:
            raise EmuError("op2-Typ")
        v = self.reg(op.reg)
        st, sv = op.shift.type, op.shift.value
        if st == A.ARM_SFT_INVALID or sv == 0 and st == A.ARM_SFT_LSL:
            return v, self.C
        if st == A.ARM_SFT_LSL:
            return (v << sv) & M32, bool((v >> (32 - sv)) & 1)
        if st == A.ARM_SFT_LSR:
            return v >> sv, bool((v >> (sv - 1)) & 1)
        if st == A.ARM_SFT_ASR:
            s = v - (1 << 32) if v & 0x80000000 else v
            return (s >> sv) & M32, bool((s >> (sv - 1)) & 1)
        raise EmuError(f"Shift {st}")

    def flags_nz(self, v):
        self.N = bool(v & 0x80000000)
        self.Z = (v & M32) == 0

    def addc(self, a, b, c):
        u = a + b + c
        s = (a ^ 0x80000000) - 0x80000000 + (b ^ 0x80000000) - 0x80000000 + c
        r = u & M32
        self.flags_nz(r)
        self.C = u > M32
        self.V = not (-(1 << 31) <= s < (1 << 31))
        return r

    def memaddr(self, op):
        base = self.reg(op.mem.base)
        if op.mem.index != 0:
            raise EmuError("Index-Adressierung nicht unterstuetzt")
        d = op.mem.disp          # Capstone 5: bei '#-x' bereits negativ (subtracted=True)
        return (base + d) & M32

    # ---------------- Ausfuehrung
    def run(self, pc, stop, max_steps=20000):
        self.r[15] = pc
        while self.r[15] not in stop:
            self.steps += 1
            if self.steps > max_steps:
                raise EmuError("zu viele Schritte")
            pc = self.r[15]
            if pc in self.hooks:
                self.hooks[pc](self)
                self.r[15] = self.r[14]
                continue
            ins = self.code.get(pc)
            if ins is None:
                raise EmuError(f"kein Code bei {pc:#x}")
            self.r[15] = pc + 4
            if not self.cond(ins.cc):
                continue
            self.exec(ins)
        return self.r[15]

    def exec(self, ins):
        m = ins.mnemonic
        ops = ins.operands
        uf = ins.update_flags
        base = m
        # Bedingungs-/s-Suffix abschneiden (Capstone liefert z.B. 'movne', 'subs', 'rsblt')
        for cc in ("eq", "ne", "hs", "lo", "mi", "pl", "vs", "vc", "hi", "ls", "ge", "lt", "gt", "le", "al"):
            if ins.cc not in (A.ARM_CC_AL, A.ARM_CC_INVALID) and base.endswith(cc) and len(base) > 2:
                base = base[:-2]
                break
        if uf and base.endswith("s") and base not in ("cmps",):
            base = base[:-1]
        if base in ("mov", "mvn"):
            v, c = self.op2(ops[1])
            if base == "mvn":
                v = ~v & M32
            self.setreg(ops[0].reg, v)
            if uf:
                self.flags_nz(v); self.C = c
        elif base == "movw":
            self.setreg(ops[0].reg, ops[1].imm & 0xFFFF)
        elif base == "movt":
            r = ops[0].reg
            self.setreg(r, (self.reg(r) & 0xFFFF) | (ops[1].imm & 0xFFFF) << 16)
        elif base in ("add", "sub", "rsb", "cmp", "cmn"):
            if base in ("cmp", "cmn"):
                a = self.reg(ops[0].reg); b, _ = self.op2(ops[1])
            else:
                a = self.reg(ops[1].reg) if len(ops) == 3 else self.reg(ops[0].reg)
                b, _ = self.op2(ops[2] if len(ops) == 3 else ops[1])
            if base == "rsb":
                a, b = b, a
            if base in ("add", "cmn"):
                save = (self.N, self.Z, self.C, self.V)
                r = self.addc(a, b, 0)
            else:
                save = (self.N, self.Z, self.C, self.V)
                r = self.addc(a, ~b & M32, 1)
            if base in ("cmp", "cmn"):
                return
            if not uf:
                self.N, self.Z, self.C, self.V = save
            self.setreg(ops[0].reg, r)
        elif base in ("and", "orr", "eor", "bic", "tst", "teq"):
            if base in ("tst", "teq"):
                a = self.reg(ops[0].reg); b, c = self.op2(ops[1])
            else:
                a = self.reg(ops[1].reg) if len(ops) == 3 else self.reg(ops[0].reg)
                b, c = self.op2(ops[2] if len(ops) == 3 else ops[1])
            r = {"and": a & b, "tst": a & b, "orr": a | b, "eor": a ^ b, "teq": a ^ b,
                 "bic": a & ~b & M32}[base]
            if base in ("tst", "teq") or uf:
                self.flags_nz(r); self.C = c
            if base not in ("tst", "teq"):
                self.setreg(ops[0].reg, r)
        elif base in ("lsl", "lsr", "asr"):
            if len(ops) == 2:            # Capstone: 'lsl r0, r0, #8' als Operand mit Shift
                r, _ = self.op2(ops[1])
                if uf:
                    self.flags_nz(r)
                self.setreg(ops[0].reg, r)
                return
            v = self.reg(ops[1].reg)
            n = ops[2].imm if ops[2].type == A.ARM_OP_IMM else self.reg(ops[2].reg) & 0xFF
            if base == "lsl":
                r = (v << n) & M32
            elif base == "lsr":
                r = v >> n if n < 32 else 0
            else:
                s = v - (1 << 32) if v & 0x80000000 else v
                r = (s >> min(n, 31)) & M32
            if uf:
                self.flags_nz(r)
            self.setreg(ops[0].reg, r)
        elif base == "mul":
            r = (self.reg(ops[1].reg) * self.reg(ops[2].reg)) & M32
            if uf:
                self.flags_nz(r)
            self.setreg(ops[0].reg, r)
        elif base == "ubfx":
            v = self.reg(ops[1].reg)
            self.setreg(ops[0].reg, (v >> ops[2].imm) & ((1 << ops[3].imm) - 1))
        elif base == "uxth":
            self.setreg(ops[0].reg, self.reg(ops[1].reg) & 0xFFFF)
        elif base in ("ldr", "ldrh", "ldrb", "ldrsh", "str", "strh", "strb"):
            a = self.memaddr(ops[1])
            if ins.writeback or len(ops) > 2:
                raise EmuError(f"Writeback/Post-Index nicht unterstuetzt: {ins.mnemonic} {ins.op_str}")
            n = {"ldr": 4, "str": 4, "ldrh": 2, "strh": 2, "ldrsh": 2, "ldrb": 1, "strb": 1}[base]
            if base.startswith("ldr"):
                if a % n:
                    raise EmuError(f"unaligned Load {a:#x}")
                v = self.rd(a, n)
                if base == "ldrsh" and v & 0x8000:
                    v -= 0x10000
                self.setreg(ops[0].reg, v)
            else:
                self.wr(a, n, self.reg(ops[0].reg))
        elif base in ("push", "pop", "ldm", "ldmib", "stm"):
            if base == "push":
                regs = [REGS[o.reg] for o in ops]
                sp = self.r[13] - 4 * len(regs)
                for k, i in enumerate(sorted(regs)):
                    self.wr(sp + 4 * k, 4, self.r[i])
                self.r[13] = sp
            elif base == "pop":
                regs = sorted(REGS[o.reg] for o in ops)
                sp = self.r[13]
                for k, i in enumerate(regs):
                    self.r[i] = self.rd(sp + 4 * k, 4)
                self.r[13] = sp + 4 * len(regs)
            else:
                b = REGS[ops[0].reg]
                regs = sorted(REGS[o.reg] for o in ops[1:])
                a = self.r[b] + (4 if base == "ldmib" else 0)
                if ins.writeback or a % 4:
                    raise EmuError("ldm writeback/unaligned")
                for k, i in enumerate(regs):
                    if base == "stm":
                        self.wr(a + 4 * k, 4, self.r[i])
                    else:
                        self.r[i] = self.rd(a + 4 * k, 4)
        elif base in ("b", "bl"):
            if base == "bl":
                self.r[14] = self.r[15]
            self.r[15] = ops[0].imm & M32
        elif base == "blx":
            if ops[0].type != A.ARM_OP_REG:
                raise EmuError("blx imm (Moduswechsel) nicht unterstuetzt")
            t = self.reg(ops[0].reg)
            self.r[14] = self.r[15]
            if t & 1:
                raise EmuError("blx nach Thumb")
            self.r[15] = t
        elif base == "bx":
            self.r[15] = self.reg(ops[0].reg) & ~1
        elif base == "dmb":
            pass
        else:
            raise EmuError(f"nicht emuliert: {ins.mnemonic} {ins.op_str}")
