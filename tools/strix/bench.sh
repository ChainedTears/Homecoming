#!/bin/bash
# One unattended benchmark run with this PC's settings (run.conf) plus the
# given overrides: the game loads the last save by itself, waits for the
# world, settles, records frame times for BENCH_MIN minutes, and closes.
# Results: local/strix/runs/<label>/ and a row in local/strix/results.tsv.
#
# usage: tools/strix/bench.sh <label> [rt|nort] [VAR=value ...]
# env:   BENCH_MIN (default 3), BENCH_SETTLE (15), BENCH_PAN (0.25; 0 = still)
set -uo pipefail
root=$(cd "$(dirname "$(readlink -f "$0")")/../.." && pwd)
label=${1:?usage: bench.sh <label> [rt|nort] [VAR=value ...]}
shift
mode=rt
if [[ ${1:-} =~ ^(rt|nort)$ ]]; then mode=$1; shift; fi
out=$root/local/strix/runs/$label
rm -rf "$out"
mkdir -p "$out"

# Silent: a null sink the game plays into, so a night run makes no sound.
if ! wpctl status 2>/dev/null | grep -q 'Victory-Mute'; then
  pw-cli create-node adapter '{ factory.name=support.null-audio-sink node.name=victory_mute media.class=Audio/Sink object.linger=true audio.position=[FL FR] node.description=Victory-Mute }' >/dev/null 2>&1
fi
export PULSE_SINK=victory_mute

pkill -f '[v]ictory.exe' 2>/dev/null && sleep 3

start=$(date +%s)
BENCH_OUT=$out timeout -k 20s $(( ${BENCH_MIN:-3} * 60 + 900 ))s \
  "$root/run.sh" play VICTORY_BENCH=$mode VICTORY_BENCH_OWN=1 VICTORY_BENCH_ONCE=1 \
  VICTORY_BENCH_WORLD=1 VICTORY_BENCH_MINUTES=${BENCH_MIN:-3} \
  VICTORY_BENCH_SETTLE=${BENCH_SETTLE:-15} VICTORY_BENCH_PAN=${BENCH_PAN:-0.25} \
  VICTORY_BENCH_PAN_FLIP=${BENCH_FLIP:-20} VICTORY_SKIP_BINK=1 "$@" > "$out/run.log" 2>&1
code=$?
pkill -f '[v]ictory.exe' 2>/dev/null
elapsed=$(( $(date +%s) - start ))
cp "$root/local/run/last.log" "$out/game.log" 2>/dev/null

declare -A s
if [ -f "$out/bench_stats.txt" ]; then
  while IFS='=' read -r k v; do [[ $k =~ ^[a-z0-9_]+$ ]] && s[$k]=$v; done < "$out/bench_stats.txt"
fi
g() { echo "${s[$1]:--}"; }
tsv=$root/local/strix/results.tsv
[ -f "$tsv" ] || printf 'when\tlabel\tmode\tavg_fps\tlow1_fps\tp50_ms\tp95_ms\tp99_ms\tmax_ms\tover50\tover100\tover2x\tworld\tsecs\texit\targs\n' > "$tsv"
printf '%s\t%s\t%s\t%s\t%s\t%s\t%s\t%s\t%s\t%s\t%s\t%s\t%s\t%s\t%s\t%s\n' "$(date '+%F %T')" "$label" "$mode" \
  "$(g average)" "$(g low_1pct)" "$(g p50_ms)" "$(g p95_ms)" "$(g p99_ms)" "$(g max_ms)" \
  "$(g over_50ms)" "$(g over_100ms)" "$(g over_2x_median)" "$(g world)" "$elapsed" "$code" "$*" >> "$tsv"
echo "$label [$mode] avg=$(g average) 1%low=$(g low_1pct) p50=$(g p50_ms)ms p99=$(g p99_ms)ms >50ms=$(g over_50ms) >100ms=$(g over_100ms) world=$(g world) (${elapsed}s, exit $code)"
