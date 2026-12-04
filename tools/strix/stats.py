#!/usr/bin/env python3
"""Averages of the game log's per-interval `frame` stats over a benchmark's
timed part (after "benchmark: timing starts"): where a frame's time goes.

usage: stats.py <game.log>   prints one line of key=value pairs
"""
import re
import sys

ANSI = re.compile(r"\x1b\[[0-9;]*m")
FIELD = re.compile(r"(\w+)=([-0-9.]+)")
KEYS = ["fps", "frame_ms", "preparing_ms", "gpu_wait_ms", "copy_ms", "copy_mb",
        "texture_ms", "texture_mb", "draws", "dropped", "heap_buffer_ms"]


def main(path: str) -> None:
    timed = False
    rows = []
    with open(path, errors="replace") as f:
        for line in f:
            line = ANSI.sub("", line)
            if "benchmark: timing starts" in line:
                timed = True
            if timed and " frame" in line and "frame_ms=" in line and "preparing_ms=" in line:
                vals = dict(FIELD.findall(line))
                rows.append({k: float(vals[k]) for k in KEYS if k in vals})
    if not rows:
        print("stats_samples=0")
        return
    out = [f"stats_samples={len(rows)}"]
    for k in KEYS:
        xs = [r[k] for r in rows if k in r]
        if xs:
            out.append(f"{k}={sum(xs) / len(xs):.2f}")
    print(" ".join(out))


if __name__ == "__main__":
    main(sys.argv[1])
