#!/usr/bin/env python3
"""Summarise RADV_DEBUG=shaderstats output (a benchmark's run.log).

usage: shaderstats.py <run.log>

Per stage: how many shaders, and the spread of their VGPRs, SGPRs, spills,
scratch, instructions and the waves a SIMD can hold. The largest and the
spilling ones are listed.
"""
import re
import sys
from collections import defaultdict


def shaders(path):
    stage, stats, inside = None, {}, False
    with open(path, errors="replace") as f:
        for line in f:
            line = line.rstrip("\n")
            line = re.sub(r"\x1b\[[0-9;]*m", "", line)
            if line == "*** SHADER STATS ***":
                inside, stats = True, {}
                continue
            if inside:
                if line.startswith("****"):
                    inside = False
                    yield stage, stats
                    continue
                if ": " in line:
                    k, v = line.split(": ", 1)
                    try:
                        stats[k.strip()] = float(v)
                    except ValueError:
                        stats[k.strip()] = v
                continue
            if line.endswith(":") and " " in line and len(line) < 60:
                stage = line[:-1]


def pct(xs, p):
    xs = sorted(xs)
    return xs[min(len(xs) - 1, int(p / 100 * len(xs)))] if xs else 0


def main():
    by = defaultdict(list)
    for stage, s in shaders(sys.argv[1]):
        by[stage].append(s)
    keys = []
    for ss in by.values():
        for s in ss:
            keys += [k for k, v in s.items() if isinstance(v, float) and k not in keys and "hash" not in k.lower()]
    waves_key = next((k for k in keys if "wave" in k.lower() or "subgroups" in k.lower()), None)
    spill_keys = [k for k in keys if "spill" in k.lower() or "scratch" in k.lower()]
    for stage, ss in sorted(by.items(), key=lambda kv: -len(kv[1])):
        print(f"== {stage}: {len(ss)} shaders")
        for k in keys:
            xs = [s[k] for s in ss if isinstance(s.get(k), float)]
            if not xs:
                continue
            nz = sum(1 for x in xs if x > 0)
            print(f"  {k:20s} p50 {pct(xs,50):8.0f}  p90 {pct(xs,90):8.0f}  max {max(xs):8.0f}  nonzero {nz}")
        waves = [s.get(waves_key) for s in ss if isinstance(s.get(waves_key), float)]
        if waves:
            hist = defaultdict(int)
            for w in waves:
                hist[int(w)] += 1
            print("  waves per SIMD:", dict(sorted(hist.items())))
        num = lambda s, k: s.get(k) if isinstance(s.get(k), float) else 0
        spill = [s for s in ss if any(num(s, k) for k in spill_keys)]
        print(f"  shaders that spill or use scratch: {len(spill)}")
        for s in sorted(spill, key=lambda s: -sum(num(s, k) for k in spill_keys))[:8]:
            print("  spills:", {k: s.get(k) for k in keys if k in s})
    if not by:
        print("no SHADER STATS blocks found")


if __name__ == "__main__":
    main()
