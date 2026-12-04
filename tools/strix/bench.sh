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
# local/strix/pause: wait (a build that would skew the figures is running).
while [ -e "$root/local/strix/pause" ]; do sleep 5; done
rm -rf "$out"
mkdir -p "$out"

# Silent: a null sink the game plays into, so a night run makes no sound.
if ! wpctl status 2>/dev/null | grep -q 'Victory-Mute'; then
  pw-cli create-node adapter '{ factory.name=support.null-audio-sink node.name=victory_mute media.class=Audio/Sink object.linger=true audio.position=[FL FR] node.description=Victory-Mute }' >/dev/null 2>&1
fi
export PULSE_SINK=victory_mute

# Nothing of an earlier run may still be there: run.sh refuses to start
# while a game scope is active.
cleanup() {
  pkill -x victory.exe 2>/dev/null
  for u in $(systemctl --user list-units --type=scope --no-legend --plain 'um-*' 2>/dev/null | awk '{print $1}'); do
    timeout 10 systemctl --user stop "$u" 2>/dev/null || systemctl --user kill --signal=SIGKILL "$u" 2>/dev/null
  done
  for _ in $(seq 30); do
    systemctl --user list-units --type=scope --no-legend --plain 'um-*' 2>/dev/null | grep -q . || break
    sleep 1
  done
  rm -f "$root/local/restart"
}
cleanup
# The desktop session's display, as it is now (a session restarted while a
# long queue ran leaves it with an old X11 cookie).
while IFS='=' read -r k v; do
  case "$k" in DISPLAY|XAUTHORITY|WAYLAND_DISPLAY) export "$k=$v";; esac
done < <(systemctl --user show-environment 2>/dev/null)
# Settings also go into the environment: some (PATCHED_WINESERVER, RADV_*,
# VKD3D_*) are read before run.sh looks at its arguments.
for kv in "$@"; do case "$kv" in *=*) export "$kv";; esac; done

# The same start every time (and the user's save kept as it was): the saves
# are put back from local/strix/save-backup/baseline.tar.gz before each run
# (BENCH_SAVE=<name>: from save-backup/<name>.tar.gz instead). Saves written
# since the last restore (the user played and saved in between) are kept
# first, in save-backup/kept-<time>.tar.gz.
backups=$root/local/strix/save-backup
base=$backups/${BENCH_SAVE:-baseline}.tar.gz
if [ -n "${BENCH_SAVE:-}" ] && [ ! -f "$base" ]; then
  echo "no save backup $base" >&2
  exit 2
fi
if [ -f "$base" ]; then
  data=$root/local/data/7952987A
  mark=$backups/.restored
  if [ -d "$data/saves" ] && { [ ! -f "$mark" ] || [ -n "$(find "$data/saves" "$data/storage" -newer "$mark" -type f 2>/dev/null | head -1)" ]; }; then
    kept=$backups/kept-$(date +%Y%m%d-%H%M%S).tar.gz
    tar czf "$kept" -C "$data" saves $( [ -d "$data/storage" ] && echo storage ) && echo "saves written since the last run kept in $kept" >&2
  fi
  rm -rf "$data/saves" && mkdir -p "$data" && tar xzf "$base" -C "$data" && touch "$mark"
fi
# CPUS=<list>: the whole game on those processors (taskset).
pin=()
if [ -n "${CPUS:-}" ]; then pin=(taskset -c "$CPUS"); fi

start=$(date +%s)
BENCH_OUT=$out "${pin[@]}" timeout -k 20s $(( ${BENCH_MIN:-3} * 60 + 900 ))s \
  "$root/run.sh" play VICTORY_BENCH=$mode VICTORY_BENCH_OWN=1 VICTORY_BENCH_ONCE=1 \
  VICTORY_BENCH_WORLD=1 VICTORY_BENCH_MINUTES=${BENCH_MIN:-3} \
  VICTORY_BENCH_SETTLE=${BENCH_SETTLE:-15} VICTORY_BENCH_PAN=${BENCH_PAN:-0} \
  VICTORY_BENCH_PAN_FLIP=${BENCH_FLIP:-20} VICTORY_SKIP_BINK=1 "$@" > "$out/run.log" 2>&1
code=$?
cleanup
# What the run itself saved is not the user's.
[ -f "${mark:-}" ] && touch "$mark"
elapsed=$(( $(date +%s) - start ))
ln -sf run.log "$out/game.log"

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
python3 -I "$root/tools/strix/stats.py" "$out/game.log" > "$out/where.txt" 2>/dev/null
printf '%s\t%s\t%s\n' "$label" "$mode" "$(cat "$out/where.txt" 2>/dev/null)" >> "$root/local/strix/where.tsv"
echo "  where: $(cat "$out/where.txt" 2>/dev/null)"
echo "$label [$mode] avg=$(g average) 1%low=$(g low_1pct) p50=$(g p50_ms)ms p99=$(g p99_ms)ms >50ms=$(g over_50ms) >100ms=$(g over_100ms) world=$(g world) (${elapsed}s, exit $code)"
