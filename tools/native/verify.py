#!/usr/bin/env python3
"""Check rewritten native compute programs against the ones qualified on the
reference PC, by checksum (`config/native-cs-qualified.txt`).

usage: verify.py LIST DIR OUT        keep the programs in DIR that match LIST;
                                     write their hashes to OUT, one a line
       verify.py --make DIR HASHES   print LIST's lines for the programs in DIR

A program qualified (docs/NATIVE-CS.md, "Qualification") is one whose every
dispatch was checked against its translation in the game. A program made on
another PC from the same game files is only used if it is the same code: its
`.meta` and its code must hash as the qualified one did.

Assemblers differ in one thing that does not change what the code does: what
they put in the source fields an instruction does not read (the third source
of a two-source VOP3 or VOP3P instruction, the second and third of a
one-source one). LLVM from ROCm puts an inline 0 (0x80) there, LLVM 21 and 22
put s0 (0). The code is hashed with those fields that are 0 read as 0x80, so
both hash alike; nothing else is ignored.

The checksums say nothing about the game's code: they only let two copies of
the same program be recognised.
"""
import hashlib
import os
import struct
import sys


def canonical(code):
    """The code with unread VOP3/VOP3P source fields of 0 read as an inline 0."""
    n = len(code) // 4
    w = list(struct.unpack(f"<{n}I", code[:n * 4]))
    i = 0
    while i + 1 < n:
        # VOP3 (gfx11: bits 31:26 = 110101) and VOP3P (bits 31:24 = 0xCC): the
        # sources are in the next dword, src1 at bit 9 and src2 at bit 18.
        if (w[i] >> 26) == 0b110101 or (w[i] >> 24) == 0xCC:
            d = w[i + 1]
            for shift in (9, 18):
                if (d >> shift) & 0x1FF == 0:
                    d |= 0x80 << shift
            w[i + 1] = d
            i += 2
        else:
            i += 1
    return struct.pack(f"<{n}I", *w) + code[n * 4:]


def sums(directory, h):
    code = open(os.path.join(directory, h + ".bin"), "rb").read()
    meta = open(os.path.join(directory, h + ".meta"), "rb").read()
    return hashlib.sha256(canonical(code)).hexdigest(), hashlib.sha256(meta).hexdigest()


def main():
    if len(sys.argv) == 4 and sys.argv[1] == "--make":
        for h in open(sys.argv[3]).read().split():
            code, meta = sums(sys.argv[2], h)
            print(h, code, meta)
        return
    if len(sys.argv) != 4:
        sys.exit(__doc__)
    listed, directory, out = sys.argv[1:]
    want = {}
    for line in open(listed):
        f = line.split()
        if len(f) == 3 and not line.startswith("#"):
            want[f[0]] = (f[1], f[2])
    good, missing, differ = [], [], []
    for h, expect in want.items():
        if not os.path.exists(os.path.join(directory, h + ".bin")):
            missing.append(h)
        elif sums(directory, h) == expect:
            good.append(h)
        else:
            differ.append(h)
    with open(out, "w") as f:
        f.write("".join(h + "\n" for h in good))
    print(f"{len(good)} of {len(want)} programs are the qualified code; "
          f"{len(differ)} differ, {len(missing)} were not made")
    for h in differ:
        print(f"  {h}: not the qualified code (left out)")
    for h in missing:
        print(f"  {h}: not made (left out)")


if __name__ == "__main__":
    main()
