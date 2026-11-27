# SPDX-License-Identifier: GPL-2.0-only
# LZ decompression ported from pfwtool (https://github.com/twang2218/pentax-firmware-tool, Copyright Tao Wang, GPL-2.0),
# based on work by MooseV2, svenpeter42 and bootcoder. Licensed under GPL-2.0, unlike the rest of the repository;
# a separate program, other tools only run it as a subprocess.
# K-1 (fwdc228b.bin, v2.51) entpacken: unverschluesselt, pfwtool-LZ ab 0x200, Block 0xE000 = 0x6000 Byte roh.
# Aufruf: python3 tools/k1_decompress.py fwdc228b.bin out.bin 6000   (Ladeadresse 0x02000000)
import sys,struct
d=open(sys.argv[1],'rb').read()
def dec_block(p,bl,out):
    s=p; mask=0; cmap=0
    while p < s+bl-2:
        if mask==0:
            cmap=struct.unpack('>H',d[p:p+2])[0]; p+=2; mask=0x8000; continue
        if cmap&mask:
            s0,s1=d[p],d[p+1]; p+=2
            ln=(s0&7)+3
            if ln==10:
                while True:
                    b=d[p]; ln+=b; p+=1
                    if b!=0xff: break
            off=((s0>>3)<<8)|s1
            if off==0 or off>len(out): return False
            for i in range(ln): out.append(out[-off])
        else:
            out.append(d[p]); p+=1
        mask>>=1
    return d[s+bl-2:s+bl]==b'\0\0'
def run(p,out,raw_len,maxblk=None,verbose=False):
    n=0
    while maxblk is None or n<maxblk:
        bl=struct.unpack('>H',d[p:p+2])[0]; p+=2
        if bl==0: return ('eof',p,n)
        if bl==0xe000:
            out+=d[p:p+raw_len]; p+=raw_len
        else:
            if bl>0x10000 or not dec_block(p,bl,out): return ('bad',p-2,n)
            p+=bl
        n+=1
    return ('ok',p,n)
if sys.argv[2]=='search':
    out=bytearray(); r=run(0x200,out,0,maxblk=464); print(r)
    base=bytes(out); p=r[1]+2
    for L in range(2,0x20000,2):
        o=bytearray(base)+d[p:p+L]
        rr=run(p+L,o,0,maxblk=40)
        if rr[0]!='bad' or rr[2]>=30: print(hex(L),rr)
else:
    L=int(sys.argv[3],16); out=bytearray(); print(run(0x200,out,L)); open(sys.argv[2],'wb').write(out); print(hex(len(out)))
