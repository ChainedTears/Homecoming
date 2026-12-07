#!/usr/bin/env python3
"""Rewrite the title's native RDNA 2 compute programs for RDNA 3.5 (gfx1151).

usage: rdna3.py EXPORT OUTDIR [HASH...]

EXPORT is what `native_cs_census` writes with NATIVE_EXPORT=<file>: each
program's code and its decoded instructions. Every instruction is printed
as RDNA 2 assembly by LLVM's disassembler (gfx1030), except the console-only
forms LLVM does not know (v_mac_f32, v_mad_f32, v_madak_f32, v_madmk_f32),
which are printed here from their fields. The text is then rewritten where
RDNA 3 has no such instruction or form:

- SDWA operand and result selects become v_bfe/v_cvt_*ubyte/op_sel forms
  on a scratch VGPR above those the program uses;
- v_mac/v_mad/v_madak/v_madmk (separately rounded, as the translator runs
  them) become v_mul_f32 + v_add_f32 on a scratch VGPR;
- the two VOP3 v_nop words that carry data at the start become s_nops;
- branches name labels, constant data after the code moves with it and
  s_getpc-relative offsets to it are recomputed;
- in wave64 programs a s_waitcnt_depctr follows every SALU exec write and
  every SALU write of an SGPR a VALU read as a lane mask (the two RDNA 3.5
  hazards ACO handles for wave64, VALUPartialForwarding and VALUMaskWrite,
  conservatively);

and assembled for gfx1151 by LLVM, which re-encodes every instruction
(renumbered opcodes, s_waitcnt fields, SMEM/MUBUF/MTBUF/MIMG/FLAT layouts).

Writes OUTDIR/<hash>.s (the RDNA 3.5 assembly), OUTDIR/<hash>.bin (the
code), and OUTDIR/summary.tsv: per program, the instructions in and out,
the scratch VGPRs added, what was rewritten, and why a program failed.
The outputs are derived from the game: keep them outside the repository.
"""
import collections
import os
import re
import subprocess
import sys

LLVM = os.environ.get("LLVM_BIN", "/opt/rocm/llvm/bin")
HAND = {"v_mac_f32", "v_mad_f32", "v_madak_f32", "v_madmk_f32"}
SERIALIZE = os.environ.get("NATIVE_SERIALIZE") == "1"


def programs(path):
    prog = None
    with open(path) as f:
        for line in f:
            if line.startswith("P "):
                if prog:
                    yield prog
                _, h, w64, vgprs, code = line.split()
                prog = dict(hash=h, w64=w64 == "1", vgprs=int(vgprs), code=bytes.fromhex(code), insts=[],
                            layout={}, sites={}, constants=[], why=[], lanes=False, used=[])
            elif line[:2] in ("L ", "S ", "K ", "X ", "U ") or line.strip() == "W":
                f = line.split()
                if f[0] == "L":
                    prog["layout"][int(f[1])] = dict(root=f[2], user=int(f[3]), sgprs=int(f[4]), table=int(f[5]))
                elif f[0] == "S":
                    uses = [] if f[5] == "-" else [u.split("@")[0] for u in f[5].split(",")]
                    at = [] if f[5] == "-" else [int(u.split("@")[1].split(":")[0], 16) for u in f[5].split(",")]
                    roles = [] if f[5] == "-" else [u.split(":")[1] for u in f[5].split(",")]
                    prog["sites"][int(f[1], 16)] = dict(param=f[2] if f[2] in ("-", "C", "M") else int(f[2]),
                                                         offset=int(f[3], 16), computed=f[4] == "1", uses=uses, at=at, roles=roles)
                elif f[0] == "U":
                    prog["used"].append(dict(kind=f[1], root=f[2], user=int(f[3]), table=int(f[4]),
                                             stride=int(f[5]), dwords=int(f[6])))
                elif f[0] == "K":
                    prog["constants"].append(line.split(None, 1)[1].strip())
                elif f[0] == "X":
                    prog["why"].append(line.split(None, 1)[1].strip())
                else:
                    prog["lanes"] = True
            else:
                off, enc, name, words = line.split()
                prog["insts"].append((int(off, 16), enc, name, [int(w, 16) for w in words.split(",")]))
    if prog:
        yield prog


def bytes_line(words):
    return ",".join(f"0x{b:02x}" for w in words for b in w.to_bytes(4, "little"))


def wave_attr(w64):
    return f"-mattr=+wavefrontsize{64 if w64 else 32}"


def disasm(insts, w64, mcpu="gfx1030"):
    """LLVM's text of each instruction (None for those printed by hand)."""
    feed = [i for i in insts if i[2] not in HAND and not (i[1] == "Vop3" and i[2] == "v_nop")]
    src = "\n".join(bytes_line(i[3]) for i in feed) + "\n"
    r = subprocess.run([f"{LLVM}/llvm-mc", "-disassemble", "-triple=amdgcn", f"-mcpu={mcpu}", wave_attr(w64)],
                       input=src, capture_output=True, text=True)
    lines = [l.strip() for l in r.stdout.splitlines() if l.startswith("\t")]
    if "warning" in r.stderr or len(lines) != len(feed):
        raise ValueError(f"disassembly: {len(lines)} lines for {len(feed)} instructions; "
                         + r.stderr.strip().splitlines()[0] if r.stderr.strip() else "")
    it = iter(lines)
    return [None if (i[2] in HAND or (i[1] == "Vop3" and i[2] == "v_nop")) else next(it) for i in insts]


SRC_NAMES = {106: "vcc_lo", 107: "vcc_hi", 124: "null", 125: "m0", 126: "exec_lo", 127: "exec_hi",
             128: "0", 240: "0.5", 241: "-0.5", 242: "1.0", 243: "-1.0", 244: "2.0", 245: "-2.0",
             246: "4.0", 247: "-4.0", 248: "0.15915494"}


def src_text(v, lit=None):
    if v < 106:
        return f"s{v}"
    if v in SRC_NAMES:
        return SRC_NAMES[v]
    if 129 <= v <= 192:
        return str(v - 128)
    if 193 <= v <= 208:
        return str(-(v - 192))
    if v == 255:
        return f"0x{lit:08x}"
    if v >= 256:
        return f"v{v - 256}"
    raise ValueError(f"source {v}")


def hand_text(enc, name, words):
    """(dst, [src0, src1, src2], neg, abs, clamp, omod) of a console-only VALU form."""
    w0 = words[0]
    if enc == "Vop2":
        dst = w0 >> 17 & 0xFF
        s0, s1 = w0 & 0x1FF, (w0 >> 9 & 0xFF) + 256
        lit = words[1] if len(words) > 1 else None
        if s0 == 0xF9 or s0 == 0xFA or s0 == 0xE9 or s0 == 0xEA:
            raise ValueError(f"{name} with SDWA/DPP")
        a = src_text(s0, lit)
        b = src_text(s1)
        if name == "v_mac_f32":
            return f"v{dst}", [a, b, f"v{dst}"], 0, 0, False, 0
        if name == "v_madak_f32":
            return f"v{dst}", [a, b, f"0x{lit:08x}"], 0, 0, False, 0
        if name == "v_madmk_f32":
            return f"v{dst}", [a, f"0x{lit:08x}", b], 0, 0, False, 0
    if enc == "Vop3":
        w1 = words[1]
        lit = words[2] if len(words) > 2 else None
        dst = w0 & 0xFF
        absm = w0 >> 8 & 7
        clamp = bool(w0 >> 15 & 1)
        s = [w1 & 0x1FF, w1 >> 9 & 0x1FF, w1 >> 18 & 0x1FF]
        omod = w1 >> 27 & 3
        neg = w1 >> 29 & 7
        srcs = [src_text(x, lit) for x in s]
        if name == "v_mac_f32":
            srcs[2] = f"v{dst}"
        return f"v{dst}", srcs, neg, absm, clamp, omod
    raise ValueError(f"{enc} {name}")


def mods(x, i, neg, absm):
    if absm >> i & 1:
        x = f"|{x}|"
    if neg >> i & 1:
        x = f"-{x}"
    return x


SEL = {"BYTE_0": (0, 8), "BYTE_1": (8, 8), "BYTE_2": (16, 8), "BYTE_3": (24, 8),
       "WORD_0": (0, 16), "WORD_1": (16, 16), "DWORD": (0, 32)}
SDWA_RE = re.compile(r"^(\S+)_sdwa\s+(.*)$")


def split_ops(s):
    out, depth, cur = [], 0, ""
    for ch in s:
        if ch == "[":
            depth += 1
        elif ch == "]":
            depth -= 1
        if ch == "," and depth == 0:
            out.append(cur.strip())
            cur = ""
        else:
            cur += ch
    if cur.strip():
        out.append(cur.strip())
    return out


def rewrite_sdwa(text, scratch):
    """Instructions for an SDWA one, and how many scratch VGPRs they use."""
    m = SDWA_RE.match(text)
    op, rest = m.group(1), m.group(2)
    keys = dict(re.findall(r"\b(dst_sel|dst_unused|src0_sel|src1_sel):(\w+)", rest))
    body = re.sub(r"\s*\b(dst_sel|dst_unused|src0_sel|src1_sel):\w+", "", rest)
    clamp = " clamp" if re.search(r"\bclamp\b", body) else ""
    body = re.sub(r"\bclamp\b", "", body)
    omod = ""
    for o in ("mul:2", "mul:4", "div:2"):
        if o in rest:
            omod = " " + o
    ops = split_ops(body)
    is_cmp = op.startswith("v_cmp")
    dst = None if is_cmp and op.startswith("v_cmpx") else ops[0]
    srcs = ops[1:] if not (is_cmp and op.startswith("v_cmpx")) else ops
    if is_cmp and not op.startswith("v_cmpx") and dst == "vcc":
        dst = "vcc_lo"
    out, used = [], 0
    new_srcs = []
    for i, s in enumerate(srcs):
        sel = keys.get(f"src{i}_sel", "DWORD")
        if sel == "DWORD":
            new_srcs.append(s)
            continue
        off, width = SEL[sel]
        neg = s.startswith("-")
        core = s[1:] if neg else s
        absv = core.startswith("|")
        core = core.strip("|")
        sext = core.startswith("sext(")
        if sext:
            core = core[5:-1]
        if op.endswith("_f16") or "f16_f32" in op or "f32_f16" in op:
            if width != 16:
                raise ValueError(f"f16 op with {sel}")
            t = f"v{scratch + used}"
            used += 1
            out.append(f"v_lshrrev_b32 {t}, {off}, {core}" if off else f"v_mov_b32 {t}, {core}")
        elif op.startswith("v_cvt_f32_u32") and width == 8 and not sext:
            out.append(None)
            new_srcs.append(("ubyte", off // 8, core))
            continue
        else:
            t = f"v{scratch + used}"
            used += 1
            out.append(f"v_bfe_{'i' if sext else 'u'}32 {t}, {core}, {off}, {width}")
        x = f"|{t}|" if absv else t
        new_srcs.append(f"-{x}" if neg else x)
    out = [o for o in out if o]
    if new_srcs and isinstance(new_srcs[0], tuple):
        _, k, core = new_srcs[0]
        main_op, args = f"v_cvt_f32_ubyte{k}", [core]
    else:
        main_op, args = op, new_srcs
    dst_sel = keys.get("dst_sel", "DWORD")
    unused = keys.get("dst_unused", "UNUSED_PAD")
    if is_cmp:
        if op.startswith("v_cmpx"):
            out.append(f"{main_op}_e64 {', '.join(args)}")
        else:
            out.append(f"{main_op}_e64 {dst}, {', '.join(args)}")
        return out, used
    if dst_sel == "DWORD":
        out.append(f"{main_op}_e64 {dst}, {', '.join(args)}{clamp}{omod}")
        # A 16-bit result: SDWA's padding zeroes the high half, the plain instruction keeps it.
        result = next((t for t in main_op.split("_")[1:] if re.fullmatch(r"[fiub]\d+", t)), "")
        if result.endswith("16") and unused == "UNUSED_PAD":
            out.append(f"v_and_b32 {dst}, 0xffff, {dst}")
        return out, used
    off, width = SEL[dst_sel]
    r = f"v{scratch + used}"
    used += 1
    out.append(f"{main_op}_e64 {r}, {', '.join(args)}{clamp}{omod}")
    mask = ((1 << width) - 1) << off
    if unused == "UNUSED_PRESERVE":
        if off:
            out.append(f"v_lshlrev_b32 {r}, {off}, {r}")
        out.append(f"v_bfi_b32 {dst}, 0x{mask:08x}, {r}, {dst}")
    elif unused == "UNUSED_SEXT":
        out.append(f"v_bfe_i32 {r}, {r}, 0, {width}")
        out.append(f"v_lshlrev_b32 {dst}, {off}, {r}" if off else f"v_mov_b32 {dst}, {r}")
    else:
        out.append(f"v_and_b32 {r}, 0x{(1 << width) - 1:x}, {r}")
        out.append(f"v_lshlrev_b32 {dst}, {off}, {r}" if off else f"v_mov_b32 {dst}, {r}")
    return out, used


def regroup_bvh(text, scratch):
    """RDNA 3 takes the ray's origin, direction and inverse direction as three
    runs of three VGPRs; the console's NSA form names each VGPR apart."""
    op, rest = text.split(None, 1)
    m = re.match(r"^(\S+), \[(.*)\], (s\[\d+:\d+\])(.*)$", rest)
    dst, addrs, rsrc, tail = m.group(1), split_ops(m.group(2)), m.group(3), m.group(4)
    node_n = 2 if "bvh64" in op else 1
    if len(addrs) != node_n + 10:
        raise ValueError(f"{op} with {len(addrs)} addresses")
    node = addrs[0] if node_n == 1 else f"v[{addrs[0][1:]}:{addrs[1][1:]}]"
    ext = addrs[node_n]
    groups = [addrs[node_n + 1 + 3 * g: node_n + 4 + 3 * g] for g in range(3)]
    out, used, parts = [], 0, []
    for g in groups:
        regs = [int(x[1:]) for x in g]
        if regs == list(range(regs[0], regs[0] + 3)):
            parts.append(f"v[{regs[0]}:{regs[0] + 2}]")
            continue
        base = scratch + used
        used += 3
        for k, r in enumerate(regs):
            out.append(f"v_mov_b32 v{base + k}, v{r}")
        parts.append(f"v[{base}:{base + 2}]")
    out.append(f"{op} {dst}, [{node}, {ext}, {', '.join(parts)}], {rsrc}{tail}")
    return out, used


BRANCH = re.compile(r"^(s_branch|s_cbranch_\w+)\s+(-?\d+|0x[0-9a-f]+)$")


def branch_words(text):
    imm = int(BRANCH.match(text).group(2), 0) & 0xFFFF
    return imm - 0x10000 if imm & 0x8000 else imm
SALU_WRITE = re.compile(r"^s_\w+\s+(s\[\d+:\d+\]|s\d+|exec_lo|exec_hi|exec|vcc_lo|vcc_hi|vcc)\b")
LANEMASK_READ = re.compile(r"^v_(cndmask|addc|subb|subbrev|add_co_ci|sub_co_ci|subrev_co_ci|div_fmas)\w*\s")


def sgprs_of(op):
    m = re.match(r"^s\[(\d+):(\d+)\]$", op)
    if m:
        return set(range(int(m.group(1)), int(m.group(2)) + 1))
    m = re.match(r"^s(\d+)$", op)
    if m:
        return {int(m.group(1))}
    if op.startswith("vcc"):
        return {106, 107} if op == "vcc" else ({106} if op == "vcc_lo" else {107})
    if op.startswith("exec"):
        return {126, 127} if op == "exec" else ({126} if op == "exec_lo" else {127})
    return set()


def convert(p, replace=None):
    """`replace`: instruction offset -> the lines to put in its place (a
    function of the instruction's text and the first free SGPR)."""
    insts = p["insts"]
    texts = disasm(insts, p["w64"])
    scratch = max(p["vgprs"], 1)
    extra = 0
    notes = collections.Counter()
    end = max(o + 4 * len(w) for o, _, _, w in insts)
    targets = set()
    for (off, enc, name, words), t in zip(insts, texts):
        if t and BRANCH.match(t):
            targets.add(off + 4 + 4 * branch_words(t))
    getpc = {}
    for k, ((off, enc, name, words), t) in enumerate(zip(insts, texts)):
        if name == "s_getpc_b64" and k + 1 < len(insts):
            nxt = texts[k + 1] or ""
            m = re.match(r"^s_(add|sub)_u32 (s\d+), (s\d+), (0x[0-9a-f]+|\d+)$", nxt)
            reg = re.match(r"^s_getpc_b64 s\[(\d+):\d+\]$", t)
            if m and reg and m.group(2) == m.group(3) == f"s{reg.group(1)}":
                lit = int(m.group(4), 0)
                tgt = (off + 4 + (lit if m.group(1) == "add" else -lit)) & 0xFFFFFFFF
                getpc[k + 1] = (off, tgt)
                if tgt < end:
                    targets.add(tgt)
                notes["getpc_data"] += 1
            else:
                notes["getpc_other"] += 1
    lanemask = set()
    out = []
    for k, ((off, enc, name, words), t) in enumerate(zip(insts, texts)):
        if off in targets:
            out.append(f"L{off:x}:")
        if replace and off in replace:
            out += replace[off](t)
            continue
        if enc == "Vop3" and name == "v_nop":
            out += ["s_nop 0"] * 3
            notes["header_nop"] += 1
            continue
        if name in HAND:
            dst, (a, b, c), neg, absm, clamp, omod = hand_text(enc, name, words)
            tmp = f"v{scratch}"
            extra = max(extra, 1)
            om = {0: "", 1: " mul:2", 2: " mul:4", 3: " div:2"}[omod]
            out.append(f"v_mul_f32_e64 {tmp}, {mods(a, 0, neg, absm)}, {mods(b, 1, neg, absm)}")
            out.append(f"v_add_f32_e64 {dst}, {tmp}, {mods(c, 2, neg, absm)}{' clamp' if clamp else ''}{om}")
            notes[name] += 1
            continue
        if "_sdwa" in t.split()[0]:
            seq, used = rewrite_sdwa(t, scratch)
            extra = max(extra, used)
            out += seq
            notes["sdwa"] += 1
            continue
        bm = BRANCH.match(t)
        if bm:
            tgt = off + 4 + 4 * branch_words(t)
            out.append(f"{bm.group(1)} L{tgt:x}")
            continue
        if k in getpc:
            g_off, tgt = getpc[k]
            reg = t.split()[1].rstrip(",")
            # Data after the code has a label every 4 bytes; a table may start between them
            # (16-bit tables do): its label is the word's plus the bytes into it.
            label = f"L{tgt:x}" if tgt < end else f"D{tgt & ~3:x}" + (f"+{tgt & 3}" if tgt & 3 else "")
            if t.startswith("s_sub_u32"):
                out.append(f"s_sub_u32 {reg}, {reg}, G{g_off:x}-({label})")
            else:
                out.append(f"s_add_u32 {reg}, {reg}, {label}-G{g_off:x}")
            continue
        if name == "s_getpc_b64":
            out.append(t)
            out.append(f"G{off:x}:")
            continue
        if name == "image_gather4_l_o":
            raise ValueError("image_gather4_l_o")
        if name.startswith("image_bvh"):
            seq, used = regroup_bvh(t, scratch)
            extra = max(extra, used)
            out += seq
            notes["bvh_regroup"] += 1
            continue
        if name == "ds_cmpst_rtn_b32":
            d, a, cmp, new = split_ops(t.split(None, 1)[1])
            t = f"ds_cmpstore_rtn_b32 {d}, {a}, {new}, {cmp}"
            notes["ds_cmpstore"] += 1
        m16 = re.match(r"^(v_\w*(?:f16|_b16|_u16|_i16)\w*)_e32 (.*)$", t)
        if m16 and any(int(r) > 127 for r in re.findall(r"\bv(\d+)\b", m16.group(2))):
            t = f"{m16.group(1)}_e64 {m16.group(2)}"
            notes["e64_16bit"] += 1
        out.append(t)
        if SERIALIZE and not t.startswith(("s_endpgm", "s_branch", "s_cbranch", "s_setpc", "s_waitcnt")):
            # Every counter at zero and a pause after each instruction: no hazard of any kind is
            # left, so a program still wrong this way is wrong in what an instruction does, not in
            # when (a diagnosis: NATIVE_SERIALIZE=1; much slower).
            out += ["s_waitcnt vmcnt(0) lgkmcnt(0)", "s_waitcnt_vscnt null, 0x0", "s_waitcnt_depctr 0x0", "s_nop 7"]
            notes["serialize"] += 1
        if p["w64"]:
            if LANEMASK_READ.match(t):
                ops = split_ops(t.split(None, 1)[1])
                for o in ops[1:]:
                    lanemask |= sgprs_of(o)
            m = SALU_WRITE.match(t)
            if m and t.startswith("s_") and not t.startswith(("s_waitcnt", "s_cmp", "s_bitcmp")):
                w = sgprs_of(m.group(1))
                if w & {126, 127}:
                    out.append("s_waitcnt_depctr 0x0fff")
                    notes["depctr_exec"] += 1
                elif w & lanemask:
                    out.append("s_waitcnt_depctr 0xfffe")
                    notes["depctr_mask"] += 1
                    lanemask -= w
    # Constant data after the code: as is, word by word, behind its labels.
    data = p["code"][end:]
    out.append(".p2align 2")
    for i in range(0, len(data) - len(data) % 4, 4):
        a = end + i
        out.append(f"D{a:x}:")
        out.append(f".long 0x{int.from_bytes(data[i:i + 4], 'little'):08x}")
    return out, extra, notes


def assemble(lines, path, w64):
    # A label used but never placed would not stop llvm-mc: the object keeps a relocation that
    # objcopy drops, and the program reads from a wrong address. Refuse it here instead.
    defined = {l[:-1] for l in lines if l.endswith(":")}
    used = {u for l in lines if not l.endswith(":") for u in re.findall(r"\b[LDG][0-9a-f]+\b", l)}
    if used - defined:
        raise ValueError("labels used but not placed: " + " ".join(sorted(used - defined)[:8]))
    src ="\t.text\n" + "\n".join(l if l.endswith(":") else "\t" + l for l in lines) + "\n"
    with open(path + ".s", "w") as f:
        f.write(src)
    r = subprocess.run([f"{LLVM}/llvm-mc", "-triple=amdgcn", "-mcpu=gfx1151", wave_attr(w64), "-filetype=obj",
                        "-o", path + ".o", path + ".s"], capture_output=True, text=True)
    if r.returncode:
        raise ValueError("assembly: " + r.stderr.strip().splitlines()[0][:300])
    subprocess.run([f"{LLVM}/llvm-objcopy", "-O", "binary", "--only-section=.text", path + ".o",
                    path + ".bin"], check=True)
    os.remove(path + ".o")
    return os.path.getsize(path + ".bin")


def main():
    export, outdir = sys.argv[1], sys.argv[2]
    only = set(sys.argv[3:])
    os.makedirs(outdir, exist_ok=True)
    with open(os.path.join(outdir, "summary.tsv"), "w") as summary:
        for p in programs(export):
            if only and p["hash"] not in only:
                continue
            base = os.path.join(outdir, p["hash"])
            try:
                lines, extra, notes = convert(p)
                size = assemble(lines, base, p["w64"])
                n_out = sum(1 for l in lines if not l.endswith(":") and not l.startswith("."))
                status = "ok"
            except Exception as e:
                size, n_out, extra, notes, status = 0, 0, 0, {}, f"fail: {e}"
            summary.write(f"{p['hash']}\t{int(p['w64'])}\t{p['vgprs']}\t{len(p['insts'])}\t{len(p['code'])}\t"
                          f"{n_out}\t{size}\t{extra}\t{' '.join(f'{k}={v}' for k, v in sorted(notes.items()))}\t{status}\n")
            summary.flush()


if __name__ == "__main__":
    main()
