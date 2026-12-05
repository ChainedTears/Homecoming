#!/usr/bin/env python3
"""Rewrite title compute programs for RDNA 3.5 so that they find the host's
descriptors themselves, for xmem's native compute path (docs/NATIVE-CS.md).

usage: resolve.py EXPORT OUTDIR HASH...

EXPORT is what `native_cs_census` writes with NATIVE_EXPORT=<file> (its code,
instructions and, per scalar load, the root parameter and the instructions
that use what it loads). The program is rewritten as `rdna3.py` rewrites it,
and every load of a descriptor from a table becomes code that does what a
translated shader does with the record xmem keeps there:

- a texture (eight dwords, used by image instructions): the record's key is
  looked up at the two places of the table of the views' slots the record
  carries (VICTORY_RECORD_PLACES), and the host's descriptor is loaded from
  vkd3d-proton's view heap at that slot;
- a constant buffer (four dwords, used by s_buffer_load): a raw buffer
  descriptor is built around the title address and size the record names.

Title memory, the slots table and the heap are reached at addresses only the
running game knows: the code holds placeholder literals there, which xmem
fills in before it hands the program to RADV. Writes OUTDIR/<hash>.bin (the
code), OUTDIR/<hash>.json (what was done) and OUTDIR/<hash>.meta, which xmem
reads: wave size, VGPRs, SGPRs, COMPUTE_PGM_RSRC2 (from census.tsv beside
EXPORT), the tables' user SGPRs, and the byte offsets of every placeholder.

The outputs are derived from the game: keep them outside the repository.
"""
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import rdna3  # noqa: E402

# Placeholders xmem fills in (`victory-gpu/src/native.rs`, `PLACEHOLDERS`).
HOLES = {
    "title_lo": 0x4E410001,  # card address of title address 0, low dword
    "title_hi": 0x4E410002,
    "places_lo": 0x4E410003,  # card address of the table of the views' slots
    "places_hi": 0x4E410004,
    "heap_lo": 0x4E410005,  # card address of view heap descriptor 0
    "heap_hi": 0x4E410006,
    "heap_stride": 0x4E410007,  # bytes from one heap descriptor to the next
}
RECORD_TAG = int.from_bytes(b"vVIE", "little")
PLACES_INSIDE = ((1 << 22) * 16 - 1) & ~15
SLOT_MASK = (1 << 20) - 1
# Word 3 of a raw buffer descriptor on gfx11 (RADV's storage buffer descriptor on the 8060S).
RAW_WORD3 = 0x30016FAC

LOAD = re.compile(r"^s_load_dwordx(4|8) s\[(\d+):(\d+)\], s\[(\d+):(\d+)\], (0x[0-9a-f]+|\d+|null)$")
SGPR = re.compile(r"\bs\[(\d+):(\d+)\]|\bs(\d+)\b")


def max_sgpr(texts):
    top = -1
    for t in texts:
        if not t:
            continue
        for m in SGPR.finditer(t):
            top = max(top, int(m.group(2) or m.group(3)))
    return top


def record_address(base, imm, ta, tb):
    """Ta:Tb = the card address of the record at title address s[base] + imm."""
    return [
        f"s_add_u32 s{ta}, s{base}, {imm}",
        f"s_addc_u32 s{tb}, 0, 0",
        f"s_add_u32 s{ta}, s{ta}, 0x{HOLES['title_lo']:08x}",
        f"s_addc_u32 s{tb}, s{tb}, 0x{HOLES['title_hi']:08x}",
    ]


def texture(d, base, imm, t):
    """The host's descriptor of the texture whose record is at s[base] + imm,
    into s[d:d+7]. Temporaries s[t:t+7] (t a multiple of 4)."""
    ta, tb, ts, c = t, t + 1, t + 2, t + 4
    out = [f"s_cselect_b32 s{ts}, 1, 0"]
    out += record_address(base, imm, ta, tb)
    out += [
        f"s_load_dwordx8 s[{d}:{d + 7}], s[{ta}:{tb}], 0x0",
        "s_waitcnt lgkmcnt(0)",
        # d: tag, key first, key second, word, place 0, place 1
        f"s_and_b32 s{d + 4}, s{d + 4}, 0x{PLACES_INSIDE:x}",
        f"s_and_b32 s{d + 5}, s{d + 5}, 0x{PLACES_INSIDE:x}",
        f"s_add_u32 s{ta}, s{d + 4}, 0x{HOLES['places_lo']:08x}",
        f"s_addc_u32 s{tb}, 0x{HOLES['places_hi']:08x}, 0",
        f"s_load_dwordx4 s[{c}:{c + 3}], s[{ta}:{tb}], 0x0",
        f"s_add_u32 s{ta}, s{d + 5}, 0x{HOLES['places_lo']:08x}",
        f"s_addc_u32 s{tb}, 0x{HOLES['places_hi']:08x}, 0",
        f"s_load_dwordx4 s[{d + 4}:{d + 7}], s[{ta}:{tb}], 0x0",
        "s_waitcnt lgkmcnt(0)",
        # each place: key first, key second, slot; the slot where the key matches
        f"s_cmp_eq_u32 s{c}, s{d + 1}",
        f"s_cselect_b32 s{c + 2}, s{c + 2}, 0",
        f"s_cmp_eq_u32 s{c + 1}, s{d + 2}",
        f"s_cselect_b32 s{c + 2}, s{c + 2}, 0",
        f"s_cmp_eq_u32 s{d + 4}, s{d + 1}",
        f"s_cselect_b32 s{d + 6}, s{d + 6}, 0",
        f"s_cmp_eq_u32 s{d + 5}, s{d + 2}",
        f"s_cselect_b32 s{d + 6}, s{d + 6}, 0",
        f"s_or_b32 s{c + 2}, s{c + 2}, s{d + 6}",
        f"s_and_b32 s{c + 2}, s{c + 2}, 0x{SLOT_MASK:x}",
        f"s_cmp_eq_u32 s{d}, 0x{RECORD_TAG:08x}",
        f"s_cselect_b32 s{c + 2}, s{c + 2}, 0",
        f"s_mul_i32 s{ta}, s{c + 2}, 0x{HOLES['heap_stride']:08x}",
        f"s_add_u32 s{ta}, s{ta}, 0x{HOLES['heap_lo']:08x}",
        f"s_addc_u32 s{tb}, 0x{HOLES['heap_hi']:08x}, 0",
        f"s_load_dwordx8 s[{d}:{d + 7}], s[{ta}:{tb}], 0x0",
        f"s_cmp_lg_u32 s{ts}, 0",
    ]
    return out


def constant_buffer(d, base, imm, t):
    """A raw buffer descriptor of the constant buffer whose record is at
    s[base] + imm, into s[d:d+3]. Temporaries s[t:t+7]."""
    ta, tb, ts, n, m = t, t + 1, t + 2, t + 4, t + 5
    out = [f"s_cselect_b32 s{ts}, 1, 0"]
    out += record_address(base, imm, ta, tb)
    out += [
        f"s_load_dwordx4 s[{d}:{d + 3}], s[{ta}:{tb}], 0x0",
        "s_waitcnt lgkmcnt(0)",
        # d: tag, title address (low), second word, word; the size code in bits 15-29 of the second
        f"s_bfe_u32 s{n}, s{d + 2}, 0xf000f",
        f"s_and_b32 s{m}, s{n}, 0x3fff",
        f"s_lshl_b32 s{m}, s{m}, 8",
        f"s_cmp_lt_u32 s{n}, 0x4000",
        f"s_cselect_b32 s{n}, s{n}, s{m}",
        f"s_cmp_eq_u32 s{d}, 0x{RECORD_TAG:08x}",
        f"s_cselect_b32 s{n}, s{n}, 0",
        f"s_and_b32 s{d + 2}, s{d + 2}, 0xff",
        f"s_add_u32 s{d}, s{d + 1}, 0x{HOLES['title_lo']:08x}",
        f"s_addc_u32 s{d + 1}, s{d + 2}, 0x{HOLES['title_hi']:08x}",
        f"s_and_b32 s{d + 1}, s{d + 1}, 0xffff",
        f"s_mov_b32 s{d + 2}, s{n}",
        f"s_mov_b32 s{d + 3}, 0x{RAW_WORD3:08x}",
        f"s_cmp_lg_u32 s{ts}, 0",
    ]
    return out


IMAGE = re.compile(r"^image_")
SBUFFER = re.compile(r"^s_buffer_load_")


def plan(p, texts):
    """The replacement of every descriptor load, and the tables' user SGPRs."""
    if p["lanes"]:
        raise ValueError("descriptors kept per lane")
    if p["why"]:
        raise ValueError("tracker: " + p["why"][0][:120])
    top = max_sgpr(texts)
    t = (top + 4) & ~3
    if t + 8 > 106:
        raise ValueError(f"no room for 8 SGPRs above s{top}")
    replace, tables = {}, set()
    for (off, enc, name, words), text in zip(p["insts"], texts):
        site = p["sites"].get(off)
        if not name.startswith("s_load") and not name.startswith("s_buffer_load"):
            continue
        if name.startswith("s_buffer_load"):
            continue
        if site is None:
            raise ValueError(f"scalar load at {off:x} the tracker did not see")
        param = site["param"]
        layout = p["layout"].get(param) if param is not None else None
        if layout is None or layout["root"] != "Table" or site["computed"]:
            raise ValueError(f"load at {off:x}: not a table at a fixed offset ({layout and layout['root']})")
        uses = site["uses"]
        if not uses:
            raise ValueError(f"load at {off:x}: data, not a descriptor")
        m = LOAD.match(text)
        if not m:
            raise ValueError(f"load at {off:x}: {text}")
        width, d, base, imm = int(m.group(1)), int(m.group(2)), int(m.group(4)), m.group(6)
        imm = "0" if imm == "null" else imm
        if width == 8 and all(IMAGE.match(u) for u in uses):
            replace[off] = lambda _t, d=d, b=base, i=imm: texture(d, b, i, t)
        elif width == 4 and all(SBUFFER.match(u) for u in uses):
            replace[off] = lambda _t, d=d, b=base, i=imm: constant_buffer(d, b, i, t)
        else:
            raise ValueError(f"load at {off:x}: x{width} used by {','.join(sorted(set(uses)))}")
        tables.add(layout["user"])
    return replace, sorted(tables), t + 8


def main():
    export, outdir = sys.argv[1], sys.argv[2]
    only = set(sys.argv[3:])
    os.makedirs(outdir, exist_ok=True)
    # COMPUTE_PGM_RSRC2 of each program, from the census `native_cs_census` writes beside EXPORT.
    census_path = os.path.join(os.path.dirname(export), "census.tsv")
    census = {}
    with open(census_path) as f:
        for line in f:
            c = line.split("\t")
            census[c[0]] = int(c[3], 0)
    for p in rdna3.programs(export):
        if p["hash"] not in only:
            continue
        texts = rdna3.disasm(p["insts"], p["w64"])
        replace, tables, sgprs = plan(p, texts)
        lines, extra, notes = rdna3.convert(p, replace)
        base = os.path.join(outdir, p["hash"])
        rdna3.assemble(lines, base, p["w64"])
        code = open(base + ".bin", "rb").read()
        holes = {}
        for name, value in HOLES.items():
            pat = value.to_bytes(4, "little")
            at = [i for i in range(0, len(code) - 3, 4) if code[i:i + 4] == pat]
            holes[name] = at
        rsrc2 = census.get(p["hash"])
        if rsrc2 is None:
            raise ValueError(f"{p['hash']}: not in {census_path}")
        meta = dict(hash=p["hash"], wave64=p["w64"], vgprs=p["vgprs"] + extra, sgprs=sgprs, tables=tables,
                    descriptors=len(replace), holes=holes, notes=dict(notes))
        json.dump(meta, open(base + ".json", "w"), indent=1)
        with open(base + ".meta", "w") as m:
            m.write(f"wave64 {int(p['w64'])}\nvgprs {meta['vgprs']}\nsgprs {sgprs}\nrsrc2 {rsrc2}\n")
            m.write(f"tables {' '.join(map(str, tables))}\n")
            for name, at in holes.items():
                m.write(f"hole {name} {' '.join(map(str, at))}\n")
        print(f"{p['hash']}: {len(replace)} descriptor loads resolved, {len(code)} bytes, "
              f"SGPRs {sgprs}, VGPRs {meta['vgprs']}, tables {tables}, "
              f"holes {sum(len(v) for v in holes.values())}")


if __name__ == "__main__":
    main()
