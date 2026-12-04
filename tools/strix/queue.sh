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
  line=$(grep -m1 -vE '^\s*(#|$)' "$q" || true)
  [ -z "$line" ] && break
  # Take it off the queue before running it.
  awk -v l="$line" 'done || $0 != l { print; next } { done = 1 }' "$q" > "$q.tmp" && mv "$q.tmp" "$q"
  read -r -a words <<< "$line"
  if [ "${words[0]}" = BUILD ]; then
    echo "== build ${words[1]:-release} $(date +%T)"
    ( . "$HOME/.cargo/env"; PROFILE=${words[1]:-release} "$root/build.sh" 2>&1 | tail -2 )
    continue
  fi
  echo "== ${words[0]} $(date +%T)"
  env ${BENCH_ENV:-} "$root/tools/strix/bench.sh" "${words[@]}"
done
echo "== queue empty $(date +%T)"
