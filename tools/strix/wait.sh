#!/bin/bash
# Waits until local/strix/results.tsv has <n> more lines than when it started
# (each finished benchmark adds one), or until <minutes> have passed, then
# prints the new lines. Exit 0 when they came, 1 on the time limit.
# usage: wait.sh <n> [minutes, default 20 per run]
# It never looks for processes by name: a pattern that names a run also
# matches the command line of whatever looks for it.
set -u
root=$(cd "$(dirname "$(readlink -f "$0")")/../.." && pwd)
results=$root/local/strix/results.tsv
n=${1:?usage: wait.sh <n> [minutes]}
minutes=${2:-$(( 20 * n ))}
start=$(wc -l < "$results")
deadline=$(( $(date +%s) + minutes * 60 ))
while (( $(wc -l < "$results") < start + n )); do
  if (( $(date +%s) >= deadline )); then
    echo "timed out after $minutes min; $(( $(wc -l < "$results") - start )) of $n results came" >&2
    tail -n +$(( start + 1 )) "$results"
    tail -2 "$root"/local/strix/queue-round*.log 2>/dev/null | tail -3 >&2
    exit 1
  fi
  sleep 15
done
tail -n +$(( start + 1 )) "$results"
