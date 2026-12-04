#!/usr/bin/env python3
"""Groups local/strix/results.tsv by configuration (the label without its
run number, e.g. "clusterS-2" -> "clusterS") and prints a Markdown table:
runs, mean and spread of the average frame rate, mean 1% low, p95 and
frames over 50 ms. Runs that ended without figures (a GPU reset, a crash)
are counted apart.

usage: summary.py [results.tsv]
"""
import csv
import re
import statistics
import sys
from collections import OrderedDict


def group_of(label: str) -> str:
    return re.sub(r"-(\d+[a-z]?)$", "", label)


def main() -> None:
    path = sys.argv[1] if len(sys.argv) > 1 else "local/strix/results.tsv"
    groups: "OrderedDict[str, list]" = OrderedDict()
    failed: "OrderedDict[str, int]" = OrderedDict()
    with open(path) as f:
        for row in csv.DictReader(f, delimiter="\t"):
            g = group_of(row["label"])
            if row["avg_fps"] in ("", "-"):
                failed[g] = failed.get(g, 0) + 1
                continue
            groups.setdefault(g, []).append(row)
    print("| Configuration | runs | avg fps (mean ± spread) | 1% low | p95 ms | frames > 50 ms | failed |")
    print("|---|---|---|---|---|---|---|")
    for g, rows in groups.items():
        fps = [float(r["avg_fps"]) for r in rows]
        spread = f" ± {statistics.pstdev(fps):.1f}" if len(fps) > 1 else ""
        mean = lambda k: statistics.mean(float(r[k]) for r in rows)
        print(f"| {g} | {len(rows)} | {statistics.mean(fps):.1f}{spread} | {mean('low1_fps'):.1f} | "
              f"{mean('p95_ms'):.1f} | {mean('over50'):.0f} | {failed.get(g, 0) or ''} |")
    for g, n in failed.items():
        if g not in groups:
            print(f"| {g} | 0 | - | - | - | - | {n} |")


if __name__ == "__main__":
    main()
