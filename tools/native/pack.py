#!/usr/bin/env python3
"""Pack an RDNA 3.5 program for RADV's native compute path (RADV_NATIVE_DIR).

usage: pack.py CODE.bin OUT.bin --vgprs N --user-sgprs N --rsrc2 X [--wave64] [--lds BYTES]
               [--float-mode X]

The header RADV reads (ten u32): magic 'RNCS', version 1, SGPRs, VGPRs, LDS
bytes, FLOAT_MODE, the console's user SGPR count, its COMPUTE_PGM_RSRC2 (which
group ids and thread ids the code expects), wave64, code bytes; the code
follows. RADV puts a prologue in front that loads the console's user SGPRs
from the address in the first two push-constant dwords, moves the group ids
behind them and unpacks the thread ids from v0.
"""
import argparse
import struct

a = argparse.ArgumentParser()
a.add_argument("code")
a.add_argument("out")
a.add_argument("--vgprs", type=int, required=True)
a.add_argument("--user-sgprs", type=int, required=True)
a.add_argument("--rsrc2", type=lambda x: int(x, 0), required=True)
a.add_argument("--wave64", action="store_true")
a.add_argument("--lds", type=int, default=0)
a.add_argument("--float-mode", type=lambda x: int(x, 0), default=0xC0)
o = a.parse_args()
code = open(o.code, "rb").read()
code += b"\0" * (-len(code) % 4)
hdr = struct.pack("<10I", 0x53434E52, 1, 106, o.vgprs, o.lds, o.float_mode, o.user_sgprs, o.rsrc2,
                  int(o.wave64), len(code))
open(o.out, "wb").write(hdr + code)
