#!/usr/bin/env python3
"""Two RADV_DEBUG=shaderstats runs of the same shaders (pipeline_stats.py's tagged format), compared
shader by shader: spilled SGPRs and VGPRs, instructions, SGPRs, waves; for all of them and for the
pipelines that take the most GPU time.

usage: stats_diff.py BEFORE_LOG AFTER_LOG SPIRV_DUMP_DIR STAMPS_RUN_LOG...
"""
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import pipeline_stats as ps  # noqa: E402
import stamps  # noqa: E402


def first(stats):
    return {k: v[0][1] for k, v in stats.items() if v}


def main():
    before, after = first(ps.driver_stats(sys.argv[1])), first(ps.driver_stats(sys.argv[2]))
    dump, logs = sys.argv[3], sys.argv[4:]
    keys = ["Spilled SGPRs", "Spilled VGPRs", "Instructions", "VGPRs", "Max Waves", "Latency"]
    both = [h for h in before if h in after]
    print(f"{len(both)} shaders in both runs")
    for k in keys:
        b = sum(before[h].get(k, 0) for h in both)
        a = sum(after[h].get(k, 0) for h in both)
        print(f"  {k:15s} {b:12.0f} -> {a:12.0f} ({100 * (a - b) / max(1, b):+.1f} %)")
    spirv_of_dxil = {}
    for name in os.listdir(dump):
        if name.endswith(".spv"):
            with open(os.path.join(dump, name), "rb") as f:
                spirv_of_dxil[name[:16]] = ps.fnv1(f.read())
    hashes_of = {}
    for line in open(sys.argv[1], errors="replace"):
        m = re.search(r"pipeline shader hashes name=(\[.*?\]) dxil=([0-9a-f,]+)", re.sub(r"\x1b\[[0-9;]*m", "", line))
        if m:
            hashes_of[m.group(1)] = m.group(2).split(",")
    times = {}
    for log in logs:
        a, _, _ = stamps.load(log)
        for k, (ms, _) in a.items():
            name = re.sub(r"^mesh (indirect )?", "", k)
            times[name] = times.get(name, 0) + ms
    print("the pipelines with the most GPU time (spilled SGPRs, instructions, waves: before -> after):")
    for name, ms in sorted(times.items(), key=lambda kv: -kv[1])[:20]:
        parts = []
        for d in hashes_of.get(name, []):
            s = spirv_of_dxil.get(d)
            if s in before and s in after:
                b, a = before[s], after[s]
                parts.append(f"{b.get('Spilled SGPRs', 0):.0f}->{a.get('Spilled SGPRs', 0):.0f} sp, "
                             f"{b.get('Instructions', 0):.0f}->{a.get('Instructions', 0):.0f} in, "
                             f"{b.get('Max Waves', 0):.0f}->{a.get('Max Waves', 0):.0f} w")
        print(f"  {ms:5.2f} ms {name}: {' | '.join(parts) or '-'}")


if __name__ == "__main__":
    main()
