#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
#
# pfw_decrypt.py - deobfuscate a Pentax K-3 II firmware image (fwdc230b.bin).
#
# Python port of the little-endian deobfuscation path of pfwtool
# (https://github.com/twang2218/pentax-firmware-tool, Copyright Tao Wang, GPL-2.0),
# which is based on the work of MooseV2 (pfwtool_html), svenpeter42 (pfwtool) and bootcoder.
#
# This file is licensed under the GNU General Public License version 2, unlike the rest of the
# repository. It is a separate program: other tools only run it as a subprocess.
#
# The transformation is an XOR, so the same call also re-obfuscates a decrypted image.
#
#   python3 tools/pfw_decrypt.py IN OUT
import struct
import sys

KEY_SIZE = 0x20
BLOCK_SIZE = 0x80
M32 = 0xFFFFFFFF


def calc_key(iv):
    t0 = (iv[0] + (~iv[2] & M32)) & M32
    t1 = (iv[1] + (~iv[3] & M32)) & M32
    tmp = (t0, t1, ~t0 & M32, ~t1 & M32)
    key = [0] * KEY_SIZE
    for i in range(4):
        for j in range(4):
            key[i + 8 * j] = (tmp[i] + iv[j] - 1) & M32
            key[i + 8 * j + 4] = (tmp[i] - iv[j] - 1) & M32
    return key


def deobfuscate(buf, base, iv_off, start, length):
    if start % BLOCK_SIZE or length % BLOCK_SIZE:
        raise ValueError(f"start 0x{start:x} / length 0x{length:x} not aligned to 0x{BLOCK_SIZE:x}")
    key = calc_key(struct.unpack_from("<4I", buf, base + iv_off))
    for b in range(length // BLOCK_SIZE):
        o = b * BLOCK_SIZE + start
        p = base + o
        ks = struct.pack("<32I", *((k - o) & M32 for k in key))
        blk = int.from_bytes(buf[p:p + BLOCK_SIZE], "little") ^ int.from_bytes(ks, "little")
        buf[p:p + BLOCK_SIZE] = blk.to_bytes(BLOCK_SIZE, "little")


def decode(data):
    buf = bytearray(data)
    if buf[0x124:0x12D] != b"Copyright":
        raise ValueError("not a little-endian Pentax firmware image ('Copyright' at 0x124 missing)")
    size = len(buf)
    part = 0x02000000 if size > 0x02000000 + 20 and buf[0x0200000A:0x02000013] == b"Copyright" else 0x01000000
    deobfuscate(buf, 0, 0x100, 0, 0x100)
    deobfuscate(buf, 0, 0x100, 0x200, part - 0x200)
    deobfuscate(buf, part, 0, 0x80, size - part - 0x80)
    return bytes(buf)


def main():
    if len(sys.argv) != 3:
        sys.exit("usage: pfw_decrypt.py IN OUT")
    data = open(sys.argv[1], "rb").read()
    try:
        out = decode(data)
    except ValueError as e:
        sys.exit(f"error: {e}")
    with open(sys.argv[2], "wb") as f:
        f.write(out)
    print(f"OK {sys.argv[2]} ({len(out)} bytes)")


if __name__ == "__main__":
    main()
