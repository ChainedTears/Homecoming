#!/bin/bash
# Runs benchmarks from local/strix/queue.txt one by one until it is empty:
# each line is "<label> [rt|nort] [VAR=value ...]" (# comments allowed).
# Lines may be added while it runs; a line is taken off when its run starts.
# A line "BUILD <profile>" rebuilds first (release or diag).
set -uo pipefail
root=$(cd "$(dirname "$(readlink -f "$0")")/../.." && pwd)
q=$root/local/strix/queue.txt
mkdir -p "$root/local/strix"
touch "$q"
while :; do
  n=$(grep -n -m1 -vE '^\s*(#|$)' "$q" | cut -d: -f1)
  if [ -z "$n" ]; then
    # Empty: wait for more (local/strix/stop ends the runner).
    [ -e "$root/local/strix/stop" ] && break
    sleep 20
    continue
  fi
  line=$(sed -n "${n}p" "$q")
  # Take it off the queue (by line number) before running it.
  sed "${n}d" "$q" > "$q.tmp" && mv "$q.tmp" "$q"
  read -r -a words <<< "$line"
  if [ "${words[0]}" = BUILD ]; then
    echo "== build ${words[1]:-release} $(date +%T)"
    ( . "$HOME/.cargo/env"; PROFILE=${words[1]:-release} "$root/build.sh" 2>&1 | tail -2 )
    continue
  fi
  echo "== ${words[0]} $(date +%T)"
  start=$(date +%s)
  env ${BENCH_ENV:-} "$root/tools/strix/bench.sh" "${words[@]}"
  # Three runs in a row that end at once: something is wrong; stop.
  if (( $(date +%s) - start < 60 )); then fails=$(( ${fails:-0} + 1 )); else fails=0; fi
  if (( fails >= 3 )); then echo "== three runs failed at once; stopping $(date +%T)"; exit 1; fi
done
echo "== queue empty $(date +%T)"
