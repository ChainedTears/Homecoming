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
import subprocess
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
    "rtable_lo": 0x4E41000A,  # card address of the table of views by record (16 bytes a row)
    "rtable_hi": 0x4E41000B,
    "sampler_lo": 0x4E41000C,  # card address of the sampler heap's descriptor 0
    "sampler_hi": 0x4E41000D,
    "sampler_stride": 0x4E41000E,
    "debug_lo": 0x4E410008,  # card address of xmem's debug words (NATIVE_DEBUG only)
    "debug_hi": 0x4E410009,
}
# NATIVE_DEBUG=<offset>: the program stores what it sees into 64 debug words: its first eight
# user SGPRs at the start (words 0-7), and for the descriptor load at <offset> the record (8-15),
# the two places' entries (16-23), the slot (24) and the descriptor it loads (32-39); for a
# constant buffer load there, its record (40-47) and the descriptor made (48-51). Offsets
# comma-separated.
DEBUG = os.environ.get("NATIVE_DEBUG")
DEBUG = {int(x, 16) for x in DEBUG.split(",")} if DEBUG else None
# NATIVE_DEBUG_EACH=1: instead, only the descriptor each listed texture or buffer load ends with, the
# k-th offset (in order) at words 8 + 8k (up to seven offsets).
DEBUG_EACH = sorted(DEBUG) if DEBUG and os.environ.get("NATIVE_DEBUG_EACH") == "1" else None
# NATIVE_DEBUG_BEFORE=<offset>: also SGPRs s0-s7 as they are just before the instruction at
# <offset>, at words 56-63.
DEBUG_BEFORE = int(os.environ["NATIVE_DEBUG_BEFORE"], 16) if os.environ.get("NATIVE_DEBUG_BEFORE") else None
# NATIVE_DEBUG_SLOTS=1 (with NATIVE_DEBUG_EACH=1): instead of its descriptor, each listed texture
# load's record tag and the heap slot its places gave (0: neither place held its key), the k-th
# listed offset at words 8 + 2k and 9 + 2k (up to 28 offsets).
DEBUG_SLOTS = DEBUG_EACH is not None and os.environ.get("NATIVE_DEBUG_SLOTS") == "1"
DEBUG_VGPR = None
# The programs qualified with every thread-id component their console code declares filled in
# (config/native-cs-declared-threads.txt): their .meta says `threads declared`, and xmem asks RADV
# for them. The others run as they were qualified: with the components their translation reads.
DECLARED_THREADS = set()
_declared = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "config",
                         "native-cs-declared-threads.txt")
if os.path.exists(_declared):
    DECLARED_THREADS = {l.split()[0] for l in open(_declared) if l.strip() and not l.startswith("#")}
RECORD_TAG = int.from_bytes(b"vVIE", "little")
PLACES_INSIDE = ((1 << 22) * 16 - 1) & ~15
SLOT_MASK = (1 << 20) - 1
# Word 3 of a raw buffer descriptor on gfx11 (RADV's storage buffer descriptor on the 8060S).
RAW_WORD3 = 0x30016FAC

LOAD = re.compile(r"^s_load_dwordx(4|8) s\[(\d+):(\d+)\], s\[(\d+):(\d+)\], (0x[0-9a-f]+|\d+|null|s\d+)(?: offset:(0x[0-9a-f]+|\d+))?$")
SGPR = re.compile(r"\bs\[(\d+):(\d+)\]|\bs(\d+)\b")


def max_sgpr(texts):
    top = -1
    for t in texts:
        if not t:
            continue
        for m in SGPR.finditer(t):
            top = max(top, int(m.group(2) or m.group(3)))
    return top


def record_address(base, imm, ta, tb, soff=None):
    """Ta:Tb = the card address of the record at title address s[base] + imm
    (+ s[soff])."""
    out = [
        f"s_add_u32 s{ta}, s{base}, {imm}",
        f"s_addc_u32 s{tb}, 0, 0",
    ]
    if soff is not None:
        out += [f"s_add_u32 s{ta}, s{ta}, s{soff}", f"s_addc_u32 s{tb}, s{tb}, 0"]
    return out + [
        f"s_add_u32 s{ta}, s{ta}, 0x{HOLES['title_lo']:08x}",
        f"s_addc_u32 s{tb}, s{tb}, 0x{HOLES['title_hi']:08x}",
    ]


PLACE_MIX = [0x9E3779B1, 0x85EBCA77, 0x2C1B3C6D, 0x7FEB352D, 0x846CA68B, 0xC2B2AE3D]


def typed_buffer(d, base, imm, t, soff=None, debug=False):
    """The host's descriptor of the typed buffer view whose record is at
    s[base] + imm (+ s[soff]), into s[d:d+3]: its slot from the places its key
    hashes to (its record carries its range, not its places), then the
    view's descriptor from vkd3d-proton's heap. Temporaries s[t:t+7]."""
    ta, tb, ts, slot = t, t + 1, t + 2, t + 3
    e = t + 4
    a, b, c, dd, ee, f = (f"0x{m:08x}" for m in PLACE_MIX)
    out = [f"s_cselect_b32 s{ts}, 1, 0"]
    out += record_address(base, imm, ta, tb, soff)
    out += [
        f"s_load_dwordx4 s[{d}:{d + 3}], s[{ta}:{tb}], 0x0",
        "s_waitcnt lgkmcnt(0)",
    ]
    if debug:
        out += dump(range(d, d + 4), 8, t)
    out += [
        # d: tag, key first, key second, word; the key's two places (`record_places`)
        f"s_mul_i32 s{e}, s{d + 1}, {a}",
        f"s_mul_i32 s{e + 1}, s{d + 2}, {b}",
        f"s_xor_b32 s{e}, s{e}, s{e + 1}",
        f"s_lshr_b32 s{e + 1}, s{e}, 15",
        f"s_xor_b32 s{e}, s{e}, s{e + 1}",
        f"s_mul_i32 s{e}, s{e}, {c}",
        f"s_lshr_b32 s{e + 1}, s{d + 1}, 16",
        f"s_xor_b32 s{e + 1}, s{d + 1}, s{e + 1}",
        f"s_mul_i32 s{e + 1}, s{e + 1}, {dd}",
        f"s_mul_i32 s{e + 2}, s{d + 2}, {ee}",
        f"s_add_u32 s{e + 1}, s{e + 1}, s{e + 2}",
        f"s_lshr_b32 s{e + 2}, s{e + 1}, 15",
        f"s_xor_b32 s{e + 1}, s{e + 1}, s{e + 2}",
        f"s_mul_i32 s{e + 1}, s{e + 1}, {f}",
        f"s_lshr_b32 s{e}, s{e}, 10",
        f"s_lshl_b32 s{e}, s{e}, 4",
        f"s_lshr_b32 s{d + 3}, s{e + 1}, 10",
        f"s_lshl_b32 s{d + 3}, s{d + 3}, 4",
        f"s_add_u32 s{ta}, s{e}, 0x{HOLES['places_lo']:08x}",
        f"s_addc_u32 s{tb}, 0x{HOLES['places_hi']:08x}, 0",
        f"s_load_dwordx4 s[{e}:{e + 3}], s[{ta}:{tb}], 0x0",
        "s_waitcnt lgkmcnt(0)",
        f"s_cmp_eq_u32 s{e}, s{d + 1}",
        f"s_cselect_b32 s{slot}, s{e + 2}, 0",
        f"s_cmp_eq_u32 s{e + 1}, s{d + 2}",
        f"s_cselect_b32 s{slot}, s{slot}, 0",
        f"s_add_u32 s{ta}, s{d + 3}, 0x{HOLES['places_lo']:08x}",
        f"s_addc_u32 s{tb}, 0x{HOLES['places_hi']:08x}, 0",
        f"s_load_dwordx4 s[{e}:{e + 3}], s[{ta}:{tb}], 0x0",
        "s_waitcnt lgkmcnt(0)",
        f"s_cmp_eq_u32 s{e}, s{d + 1}",
        f"s_cselect_b32 s{e + 2}, s{e + 2}, 0",
        f"s_cmp_eq_u32 s{e + 1}, s{d + 2}",
        f"s_cselect_b32 s{e + 2}, s{e + 2}, 0",
        f"s_or_b32 s{slot}, s{slot}, s{e + 2}",
        f"s_and_b32 s{slot}, s{slot}, 0x{SLOT_MASK:x}",
        f"s_cmp_eq_u32 s{d}, 0x{RECORD_TAG:08x}",
        f"s_cselect_b32 s{slot}, s{slot}, 0",
        f"s_mul_i32 s{ta}, s{slot}, 0x{HOLES['heap_stride']:08x}",
        f"s_add_u32 s{ta}, s{ta}, 0x{HOLES['heap_lo']:08x}",
        f"s_addc_u32 s{tb}, 0x{HOLES['heap_hi']:08x}, 0",
        f"s_load_dwordx4 s[{d}:{d + 3}], s[{ta}:{tb}], 0x0",
    ]
    if debug:
        out += ["s_waitcnt lgkmcnt(0)"] + dump([slot], 24, t) + dump(range(d, d + 8), 32, t)
    out += [f"s_cmp_lg_u32 s{ts}, 0"]
    return out


def dump(regs, word, t):
    """Stores SGPRs `regs` at debug word `word` on (v[DEBUG_VGPR+1:+2] the address, v[DEBUG_VGPR]
    the value: no SGPR of the program's)."""
    v, a = DEBUG_VGPR, DEBUG_VGPR + 1
    out = [f"v_mov_b32 v{a}, 0x{HOLES['debug_lo']:08x}", f"v_mov_b32 v{a + 1}, 0x{HOLES['debug_hi']:08x}"]
    for i, r in enumerate(regs):
        out += [f"v_mov_b32 v{v}, s{r}", f"global_store_dword v[{a}:{a + 1}], v{v}, off offset:{4 * (word + i)}"]
    return out


def texture(d, base, imm, t, debug=False, soff=None):
    """The host's descriptor of the texture whose record is at s[base] + imm,
    into s[d:d+7]. Temporaries s[t:t+7] (t a multiple of 4)."""
    ta, tb, ts, c = t, t + 1, t + 2, t + 4
    out = [f"s_cselect_b32 s{ts}, 1, 0"]
    out += record_address(base, imm, ta, tb, soff)
    out += [
        f"s_load_dwordx8 s[{d}:{d + 7}], s[{ta}:{tb}], 0x0",
        "s_waitcnt lgkmcnt(0)",
    ]
    each = isinstance(debug, tuple)
    if debug and not each:
        out += dump(range(d, d + 8), 8, t)
    out += [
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
    ]
    if debug and not each:
        out += dump(list(range(c, c + 4)) + list(range(d + 4, d + 8)), 16, t)
    out += [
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
    ]
    if each and DEBUG_SLOTS:
        out += dump([d, c + 2], 8 + 2 * debug[0], t)
    out += [
        f"s_mul_i32 s{ta}, s{c + 2}, 0x{HOLES['heap_stride']:08x}",
        f"s_add_u32 s{ta}, s{ta}, 0x{HOLES['heap_lo']:08x}",
        f"s_addc_u32 s{tb}, 0x{HOLES['heap_hi']:08x}, 0",
        f"s_load_dwordx8 s[{d}:{d + 7}], s[{ta}:{tb}], 0x0",
    ]
    if each and not DEBUG_SLOTS:
        out += ["s_waitcnt lgkmcnt(0)"] + dump(range(d, d + 8), 8 + 8 * debug[0], t)
    elif debug and not each:
        out += ["s_waitcnt lgkmcnt(0)"] + dump([c + 2], 24, t) + dump(range(d, d + 8), 32, t)
    out += [f"s_cmp_lg_u32 s{ts}, 0"]
    return out


RANGE_MARK = int.from_bytes(b"vRNG", "little")
RANGE_HIGH = 20


def constant_buffer(d, base, imm, t, debug=False, soff=None, stride=0):
    """A raw buffer descriptor of the buffer whose record is at s[base] + imm,
    into s[d:d+3], as a translated shader finds its bytes (`record_carried`):
    a constant buffer's record names its title address and size; any other
    buffer view's carries its range in words 4 to 7. Temporaries s[t:t+7]."""
    ta, tb, ts, kind = t, t + 1, t + 2, t + 3
    w4, w5, w6, w7 = t + 4, t + 5, t + 6, t + 7
    out = [f"s_cselect_b32 s{ts}, 1, 0"]
    out += record_address(base, imm, ta, tb, soff)
    out += [
        f"s_load_dwordx4 s[{d}:{d + 3}], s[{ta}:{tb}], 0x0",
        f"s_load_dwordx4 s[{w4}:{w7}], s[{ta}:{tb}], 0x10",
        "s_waitcnt lgkmcnt(0)",
    ]
    each = isinstance(debug, tuple)
    if debug and not each:
        out += dump(list(range(d, d + 4)) + list(range(w4, w7 + 1)), 40, t)
    if stride == -1:
        # The record's row of the host's table (`record_range`): an entry's by its index, a
        # placed view's by its shape, none else; the stride in that row's word 3.
        x, e = t + 8, t + 9
        ent = 1 << 20
        out += [
            f"s_min_u32 s{e}, s{d + 1}, 0x{ent - 2:x}",
            f"s_bfe_u32 s{x}, s{d + 2}, 0x160008",
            f"s_add_u32 s{x}, s{x}, 0x{ent:x}",
            f"s_lshr_b32 s{ta}, s{d + 2}, 30",
            f"s_cmp_eq_u32 s{ta}, 2",
            f"s_cselect_b32 s{x}, s{x}, 0x{ent - 1:x}",
            f"s_cmp_eq_u32 s{ta}, 0",
            f"s_cselect_b32 s{x}, s{e}, s{x}",
            f"s_lshl_b32 s{ta}, s{x}, 4",
            f"s_add_u32 s{ta}, s{ta}, 0x{HOLES['rtable_lo']:08x}",
            f"s_addc_u32 s{tb}, 0x{HOLES['rtable_hi']:08x}, 0",
            f"s_load_dword s{x}, s[{ta}:{tb}], 0xc",
            "s_waitcnt lgkmcnt(0)",
            f"s_and_b32 s{x}, s{x}, 0x{(1 << 29) - 1:x}",
        ]
    out += [
        # d: tag, first, second, word; w4..w7: start, length, the key again (the second marked)
        f"s_xor_b32 s{w7}, s{w7}, s{d + 2}",
        f"s_xor_b32 s{w7}, s{w7}, 0x{RANGE_MARK:08x}",
        f"s_lshr_b32 s{kind}, s{d + 2}, 30",
        f"s_cmp_eq_u32 s{w6}, s{d + 1}",
        f"s_cselect_b32 s{w7}, s{w7}, 1",
        f"s_lshr_b32 s{w6}, s{d + 3}, {RANGE_HIGH}",
        f"s_bfe_u32 s{d + 3}, s{d + 2}, 0xf000f",
        f"s_and_b32 s{ta}, s{d + 3}, 0x3fff",
        f"s_lshl_b32 s{ta}, s{ta}, 8",
        f"s_cmp_lt_u32 s{d + 3}, 0x4000",
        f"s_cselect_b32 s{d + 3}, s{d + 3}, s{ta}",
        f"s_cmp_eq_u32 s{kind}, 1",
        f"s_cselect_b32 s{w4}, s{d + 1}, s{w4}",
        f"s_cselect_b32 s{w6}, s{d + 2}, s{w6}",
        f"s_cselect_b32 s{d + 3}, s{d + 3}, s{w5}",
        f"s_cselect_b32 s{w7}, 0, s{w7}",
        f"s_cmp_eq_u32 s{d}, 0x{RECORD_TAG:08x}",
        f"s_cselect_b32 s{w7}, s{w7}, 1",
        f"s_cmp_eq_u32 s{w7}, 0",
        f"s_cselect_b32 s{d + 3}, s{d + 3}, 0",
        f"s_and_b32 s{w6}, s{w6}, 0xff",
        f"s_add_u32 s{d}, s{w4}, 0x{HOLES['title_lo']:08x}",
        f"s_addc_u32 s{d + 1}, s{w6}, 0x{HOLES['title_hi']:08x}",
        f"s_and_b32 s{d + 1}, s{d + 1}, 0xffff",
        f"s_mov_b32 s{d + 2}, s{d + 3}",
        f"s_mov_b32 s{d + 3}, 0x{RAW_WORD3:08x}",
    ]
    if stride == -1:
        # Read by index, the view picked from the heap: its stride from the host's table of views
        # by record (computed above into s[t+8]).
        out += [f"s_lshl_b32 s{t + 8}, s{t + 8}, 16", f"s_and_b32 s{t + 8}, s{t + 8}, 0x3fff0000",
                f"s_or_b32 s{d + 1}, s{d + 1}, s{t + 8}"]
    elif stride:
        # Read by index: the element stride in word 1 (bits 16-29); the range stays in bytes.
        out += [f"s_or_b32 s{d + 1}, s{d + 1}, 0x{stride << 16:x}"]
    if each:
        out += dump(range(d, d + 4), 8 + 8 * debug[0], t)
    elif debug:
        out += dump(range(d, d + 4), 48, t)
    out += [f"s_cmp_lg_u32 s{ts}, 0"]
    return out


def sampler(d, base, imm, t, soff=None):
    """The host's sampler at byte offset s[base] + imm (+ s[soff]) of the sampler heap (16-byte
    console samplers; past 2,047 the null sampler, as translated shaders clamp), into s[d:d+3]."""
    ta, tb, ts = t, t + 1, t + 2
    out = [f"s_cselect_b32 s{ts}, 1, 0", f"s_add_u32 s{ta}, s{base}, {imm}"]
    if soff is not None:
        out += [f"s_add_u32 s{ta}, s{ta}, s{soff}"]
    return out + [
        f"s_lshr_b32 s{ta}, s{ta}, 4",
        f"s_min_u32 s{ta}, s{ta}, 0x7ff",
        f"s_mul_i32 s{ta}, s{ta}, 0x{HOLES['sampler_stride']:08x}",
        f"s_add_u32 s{ta}, s{ta}, 0x{HOLES['sampler_lo']:08x}",
        f"s_addc_u32 s{tb}, 0x{HOLES['sampler_hi']:08x}, 0",
        f"s_load_dwordx4 s[{d}:{d + 3}], s[{ta}:{tb}], 0x0",
        f"s_cmp_lg_u32 s{ts}, 0",
    ]


IMAGE = re.compile(r"^image_")
# Buffer instructions that read the bytes as they are (the descriptor's format unused).
RAW = re.compile(r"^(s_buffer_load_|buffer_(load|store)_(dword|byte|short|ubyte|sbyte|ushort|sshort)|buffer_atomic_|tbuffer_)")
TYPED = re.compile(r"^buffer_(load|store)_format_")


TEMPS = 10  # s[t:t+10]: the address pair, SCC, the record's tail, a stride and a spare


def spilled(lines, t, lane_vgpr, w64, count=TEMPS):
    """`lines` with s[t:t+TEMPS] kept in lanes of v[lane_vgpr] around them (the program uses
    them): the lane writes ignore EXEC, the waits cover a VALU's SGPR write before scalar use
    and, in wave64, an SGPR a VALU read as a lane mask written by SALU in between."""
    # (The program's own scalar loads into those SGPRs land first: one still in flight would land
    # on the lookup's temporaries.)
    save = ["s_waitcnt lgkmcnt(0)"] + [f"v_writelane_b32 v{lane_vgpr}, s{t + i}, {i}" for i in range(count)]
    back = [f"v_readlane_b32 s{t + i}, v{lane_vgpr}, {i}" for i in range(count)]
    return save + lines + back + ["s_waitcnt_depctr 0xf1fe" if w64 else "s_waitcnt_depctr 0xf1ff"]


def far_pair(p, texts):
    """Two SGPRs no instruction of the program uses (the lookups' own are free between them)."""
    room = (max_sgpr(texts) + 4) & ~3
    return room if room + 2 <= 106 else None


def plan(p, texts):
    """The replacement of every descriptor load, the tables' user SGPRs, SGPRs and extra VGPRs."""
    if p["why"]:
        raise ValueError("tracker: " + p["why"][0][:120])
    top = max_sgpr(texts)
    room = (top + 4) & ~3
    need = TEMPS
    lane_vgpr = p["vgprs"] + 14
    replace, tables, sampler_tables = {}, set(), set()
    text_at = {o: x for (o, _, _, _), x in zip(p["insts"], texts)}
    spills = 0
    for (off, enc, name, words), text in zip(p["insts"], texts):
        site = p["sites"].get(off)
        if not name.startswith("s_load"):
            continue
        if site is None:
            raise ValueError(f"scalar load at {off:x} the tracker did not see")
        param = site["param"]
        uses = site["uses"]
        if param == "C":
            # Constants in the code (moved with it): data, or samplers (the same words on RDNA 3).
            if all(r == "S" for r in site["roles"]):
                continue
            raise ValueError(f"load at {off:x}: a resource descriptor in the code")
        layout = p["layout"].get(param) if isinstance(param, int) else None
        samplers = bool(uses) and all(r == "S" for r in site["roles"])
        if layout is not None and samplers and layout["root"] in ("SamplerHeap", "Table"):
            m = LOAD.match(text)
            if not m or m.group(1) != "4":
                raise ValueError(f"load at {off:x}: a sampler load {text}")
            d, base, imm = int(m.group(2)), int(m.group(4)), m.group(6)
            soff = None
            if imm.startswith("s"):
                soff, imm = int(imm[1:]), m.group(7) or "0"
            imm = "0" if imm == "null" else imm
            if room + 4 <= 106:
                replace[off] = lambda _t, d=d, b=base, i=imm, o=soff: sampler(d, b, i, room, o)
            else:
                busy = set(range(d, d + 4)) | {base} | ({soff} if soff is not None else set())
                ts = next((c for c in range(100, -1, -4) if not busy & set(range(c, c + 4))), None)
                if ts is None:
                    raise ValueError(f"load at {off:x}: no SGPRs for a sampler")
                spills += 1
                replace[off] = lambda _t, d=d, b=base, i=imm, o=soff, ts=ts: spilled(
                    sampler(d, b, i, ts, o), ts, lane_vgpr, p["w64"], 4)
            if layout["root"] == "Table":
                sampler_tables.add(layout["user"])
            continue
        if layout is None or layout["root"] not in ("Table", "ResourceHeap"):
            raise ValueError(f"load at {off:x}: not from a table or the heap ({layout and layout['root'] or param})")
        m = LOAD.match(text)
        if not uses and not (m and m.group(1) == "8"):
            raise ValueError(f"load at {off:x}: data, not a descriptor")
        if not m:
            raise ValueError(f"load at {off:x}: {text}")
        width, d, base, imm = int(m.group(1)), int(m.group(2)), int(m.group(4)), m.group(6)
        soff = None
        if imm.startswith("s"):
            soff, imm = int(imm[1:]), m.group(7) or "0"
        imm = "0" if imm == "null" else imm
        if site["computed"] and soff is None:
            raise ValueError(f"load at {off:x}: a computed address in the base registers")
        # Temporaries: above every SGPR the program uses, or, where there is no room, an aligned
        # block apart from this load's registers, kept in VGPR lanes around it.
        busy = set(range(d, d + width)) | {base, base + 1} | ({soff} if soff is not None else set())
        if room + need <= 106:
            t, spill = room, False
        else:
            t = next((c for c in range((106 - need) & ~3, -1, -4) if not busy & set(range(c, c + need))), None)
            if t is None:
                raise ValueError(f"load at {off:x}: no SGPRs for its lookup")
            spill = True
            spills += 1
        g = DEBUG is not None and off in DEBUG
        if g and DEBUG_EACH is not None:
            g = (DEBUG_EACH.index(off),)
        # (A texture descriptor whose fields the program reads, its size or levels, is the host's
        # too: the fields it reads lie where they lie in RDNA 2's.)
        if width == 8 and all(IMAGE.match(u) for u in uses):
            body = lambda d=d, b=base, i=imm, g=g, o=soff, t=t: texture(d, b, i, t, g, o)
        elif width == 4 and all(RAW.match(u) for u in uses):
            indexed = [a for a in site["at"] if "idxen" in (text_at.get(a) or "")]
            stride = 0
            if indexed and layout["root"] == "ResourceHeap":
                stride = -1
            elif indexed:
                found = [u for u in p["used"] if u["root"] == "Table" and u["user"] == layout["user"]
                         and 4 * u["table"] == int(imm, 0)]
                if soff is not None or len(found) != 1 or found[0]["stride"] < 4:
                    raise ValueError(f"load at {off:x}: no stride for a buffer read by index")
                stride = found[0]["stride"]
            body = lambda d=d, b=base, i=imm, g=g, o=soff, s=stride, t=t: constant_buffer(d, b, i, t, g, o, s)
        elif width == 4 and all(TYPED.match(u) for u in uses):
            body = lambda d=d, b=base, i=imm, o=soff, g=g, t=t: typed_buffer(d, b, i, t, o, g)
        else:
            raise ValueError(f"load at {off:x}: x{width} used by {','.join(sorted(set(uses)))}")
        if spill:
            replace[off] = lambda _t, body=body, t=t: spilled(body(), t, lane_vgpr, p["w64"])
        else:
            replace[off] = lambda _t, body=body: body()
        tables.add((layout["root"], layout["user"]))
    if sampler_tables & {u for r, u in tables if r == "Table"}:
        raise ValueError("a table read for samplers and views")
    p["sampler_tables"] = sorted(sampler_tables)
    if DEBUG is not None:
        first = next(o for o, _, n, _ in p["insts"] if n != "v_nop")
        inner = replace.get(first)
        replace[first] = lambda text, inner=inner: dump(range(8), 0, room) + (inner(text) if inner else [text])
        if DEBUG_BEFORE is not None:
            inner = replace.get(DEBUG_BEFORE)
            replace[DEBUG_BEFORE] = lambda text, inner=inner: dump(range(8), 56, room) + (inner(text) if inner else [text])
    sgprs = max(min(room + need, 106), top + 1)
    return replace, sorted(tables), sgprs, (15 if spills else 0)


def assemble_far(lines, base, w64, pair=None):
    """Assembles; a branch that does not reach its target is sent through islands: an
    `s_branch` half way, which the code around it jumps over (no register, SCC kept)."""
    n = 0
    for _ in range(24):
        try:
            return rdna3.assemble(lines, base, w64)
        except ValueError as e:
            if "branch size exceeds" not in str(e):
                raise
        r = subprocess.run([f"{rdna3.LLVM}/llvm-mc", "-triple=amdgcn", "-mcpu=gfx1151", rdna3.wave_attr(w64),
                            "-filetype=obj", "-o", "/dev/null", base + ".s"], capture_output=True, text=True)
        bad = {int(m) - 2 for m in re.findall(r"\.s:(\d+):\d+: error: branch size exceeds", r.stderr)}
        if not bad:
            raise ValueError("assembly: " + r.stderr.strip().splitlines()[0][:200])
        for at in bad:
            lines[at] = ("far", lines[at])
        while True:
            at = next((i for i, l in enumerate(lines) if isinstance(l, tuple)), None)
            if at is None:
                break
            op, target = lines[at][1].split()
            to = lines.index(f"{target}:")
            mid = (at + to) // 2
            while mid < len(lines) and (isinstance(lines[mid], tuple) or lines[mid].endswith(":")
                                        or lines[mid].startswith(".")):
                mid += 1
            n += 1
            lines[at] = f"{op} I{n}"
            lines[mid:mid] = [f"s_branch O{n}", f"I{n}:", f"s_branch {target}", f"O{n}:"]
    raise ValueError("far branches did not settle")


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
    # RESOLVE_KEEP_GOING=1: a program that cannot be rewritten is named (`<hash>: failed: ...`) and
    # the others still are; the exit status is 1 if any failed (make-programs.sh).
    keep_going = os.environ.get("RESOLVE_KEEP_GOING") == "1"
    failed = 0
    for p in rdna3.programs(export):
        if p["hash"] not in only:
            continue
        if not keep_going:
            one(p, outdir, census, census_path)
            continue
        try:
            one(p, outdir, census, census_path)
        except Exception as e:  # noqa: BLE001 - reported per program
            failed += 1
            print(f"{p['hash']}: failed: {str(e).splitlines()[0] if str(e) else type(e).__name__}", flush=True)
    if failed:
        sys.exit(1)


def one(p, outdir, census, census_path):
    """Rewrites one program into OUTDIR: <hash>.bin, .json, .meta (and .s)."""
    texts = rdna3.disasm(p["insts"], p["w64"])
    global DEBUG_VGPR
    DEBUG_VGPR = p["vgprs"] + 12
    replace, tables, sgprs, lanes = plan(p, texts)
    lines, extra, notes = rdna3.convert(p, replace)
    extra = max(extra, lanes)
    base = os.path.join(outdir, p["hash"])
    assemble_far(lines, base, p["w64"], far_pair(p, texts))
    code = open(base + ".bin", "rb").read()
    holes = {}
    for name, value in HOLES.items():
        pat = value.to_bytes(4, "little")
        at = [i for i in range(0, len(code) - 3, 4) if code[i:i + 4] == pat]
        holes[name] = at
    rsrc2 = census.get(p["hash"])
    if rsrc2 is None:
        raise ValueError(f"{p['hash']}: not in {census_path}")
    vgprs = max(p["vgprs"] + extra, DEBUG_VGPR + 3 if DEBUG is not None else 0)
    meta = dict(hash=p["hash"], wave64=p["w64"], vgprs=vgprs, sgprs=sgprs, tables=tables,
                descriptors=len(replace), holes=holes, notes=dict(notes))
    json.dump(meta, open(base + ".json", "w"), indent=1)
    with open(base + ".meta", "w") as m:
        m.write(f"wave64 {int(p['w64'])}\nvgprs {meta['vgprs']}\nsgprs {sgprs}\nrsrc2 {rsrc2}\n")
        m.write(f"tables {' '.join(f'{r}@{u}' for r, u in tables)}\n")
        m.write(f"sampler_tables {' '.join(map(str, p.get('sampler_tables', [])))}\n")
        for name, at in holes.items():
            m.write(f"hole {name} {' '.join(map(str, at))}\n")
        if p["hash"] in DECLARED_THREADS:
            m.write("threads declared\n")
    print(f"{p['hash']}: {len(replace)} descriptor loads resolved, {len(code)} bytes, "
          f"SGPRs {sgprs}, VGPRs {meta['vgprs']}, tables {tables}, "
          f"holes {sum(len(v) for v in holes.values())}")


if __name__ == "__main__":
    main()
