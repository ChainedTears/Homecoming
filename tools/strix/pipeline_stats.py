#!/usr/bin/env python3
"""The driver's statistics of the pipelines that take the most GPU time.

usage: pipeline_stats.py STATS_RUN_LOG SPIRV_DUMP_DIR STAMPS_RUN_LOG [STAMPS_RUN_LOG...]

STATS_RUN_LOG: a run with RADV_DEBUG=shaderstats from a RADV that prints `SPIRV <fnv1>` before
each shader's statistics, VKD3D_SHADER_DUMP_PATH=SPIRV_DUMP_DIR and
VICTORY_LOG_SHADER_HASHES=1 (each pipeline's name and its stages' DXIL hashes), both caches off.
STAMPS_RUN_LOG: runs with VICTORY_RT_STAMPS=1 and/or VICTORY_MESH_STAMPS=1 (diagnostics build),
whose per-pipeline GPU times (tools/strix/stamps.py) rank the pipelines.
"""
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import stamps  # noqa: E402


def fnv1(data):
    h = 0xCBF29CE484222325
    for b in data:
        h = ((h * 0x100000001B3) & 0xFFFFFFFFFFFFFFFF) ^ b
    return h


def driver_stats(path):
    """SPIR-V hash -> list of (stage, {stat: value})."""
    out, cur, tag, stage = {}, None, None, None
    for line in open(path, errors="replace"):
        line = re.sub(r"\x1b\[[0-9;]*m", "", line.rstrip("\n"))
        m = re.match(r"^SPIRV ([0-9a-f]{16})", line)
        if m:
            tag, cur = int(m.group(1), 16), None
            continue
        if tag is not None and line.endswith(":") and " " in line and len(line) < 60 and cur is None:
            stage = line[:-1]
            continue
        if line == "*** SHADER STATS ***" and tag is not None:
            cur = {}
            continue
        if cur is not None:
            if line.startswith("****"):
                out.setdefault(tag, []).append((stage, cur))
                cur, tag = None, None
                continue
            if ": " in line:
                k, v = line.split(": ", 1)
                try:
                    cur[k.strip()] = float(v)
                except ValueError:
                    pass
    return out


def main():
    stats_log, dump_dir, stamp_logs = sys.argv[1], sys.argv[2], sys.argv[3:]
    by_spirv = driver_stats(stats_log)
    dxil_of_spirv = {}
    for name in os.listdir(dump_dir):
        if name.endswith(".spv"):
            with open(os.path.join(dump_dir, name), "rb") as f:
                dxil_of_spirv[fnv1(f.read())] = name[:16]
    stats_of_dxil = {dxil_of_spirv[s]: v for s, v in by_spirv.items() if s in dxil_of_spirv}
    hashes_of = {}
    for line in open(stats_log, errors="replace"):
        line = re.sub(r"\x1b\[[0-9;]*m", "", line)
        m = re.search(r"pipeline shader hashes name=(\[.*?\]) dxil=([0-9a-f,]+)", line)
        if m:
            hashes_of[m.group(1)] = m.group(2).split(",")
    times = {}
    for log in stamp_logs:
        a, _, _ = stamps.load(log)
        for k, (ms, n) in a.items():
            name = re.sub(r"^mesh (indirect )?", "", k)
            times[name] = times.get(name, 0) + ms
    total = sum(times.values())
    print(f"{len(by_spirv)} shaders with statistics, {len(stats_of_dxil)} matched to DXIL, "
          f"{len(hashes_of)} pipelines named; {total:.1f} ms a frame in the stamp runs")
    keys = ["SGPRs", "VGPRs", "Spilled SGPRs", "Spilled VGPRs", "Instructions", "Code size", "Latency",
            "Max Waves"]
    seen = 0
    for name, ms in sorted(times.items(), key=lambda kv: -kv[1])[:40]:
        seen += ms
        rows = []
        for h in hashes_of.get(name, []):
            for stage, st in stats_of_dxil.get(h, []):
                vals = " ".join(f"{k.split()[-1][:5]}={st.get(k, 0):.0f}" for k in keys if k in st)
                rows.append(f"      {stage}: {vals}")
        print(f"{ms:6.2f} ms ({100 * seen / total:3.0f}% so far) {name}")
        print("\n".join(rows) if rows else "      (no statistics matched)")


if __name__ == "__main__":
    main()
