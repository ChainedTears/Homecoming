#!/bin/bash
# Native compute (docs/NATIVE-CS.md): makes the title's compute programs for
# RDNA 3.5 from YOUR game files, on this PC. They are the console's own code,
# rewritten, so they are never shipped: each PC makes its own.
#
#   1. census: every compute program in <game>/shaders.rpf, decoded
#   2. rewrite: each qualified program for gfx1151, with LLVM's assembler
#      (tools/native/resolve.py)
#   3. check: only programs whose code is the same as the code qualified on
#      the reference PC are kept (config/native-cs-qualified.txt)
#   4. run.conf: VICTORY_NATIVE_CS_DIR names the result; run.sh does the rest
#
# usage: tools/native/make-programs.sh [--game DIR] [--out DIR] [--llvm DIR]
#                                      [--jobs N] [--keep] [--no-conf]
#   --game   the game folder (default: GAME in run.conf)
#   --out    where the programs go (default: local/native-cs)
#   --llvm   a folder with llvm-mc and llvm-objcopy (default: ROCm's LLVM,
#            else the newest LLVM found; 21 or newer)
#   --keep   keep the census's export (about 770 MB) in <out>/work
#   --no-conf  do not write VICTORY_NATIVE_CS_DIR into run.conf
# Takes about 3 minutes on a 16-core CPU, and about 1 GB of disk while it runs.
set -uo pipefail
root=$(cd "$(dirname "$(readlink -f "$0")")/../.." && pwd)
game= out=$root/local/native-cs llvm=${LLVM_BIN:-} jobs=$(nproc) keep=0 conf=1
while (( $# )); do
  case $1 in
    --game) game=${2:?--game DIR}; shift 2;;
    --out) out=${2:?--out DIR}; shift 2;;
    --llvm) llvm=${2:?--llvm DIR}; shift 2;;
    --jobs) jobs=${2:?--jobs N}; shift 2;;
    --keep) keep=1; shift;;
    --no-conf) conf=0; shift;;
    -h|--help) sed -n '2,/^set -uo/p' "$0" | sed '$d; s/^# \{0,1\}//'; exit 0;;
    *) echo "unknown argument: $1 (see --help)" >&2; exit 2;;
  esac
done
fail() { echo "make-programs: $*" >&2; exit 1; }

# --- What it needs ------------------------------------------------------------
if [ -z "$game" ] && [ -f "$root/run.conf" ]; then
  game=$( (source "$root/run.conf" >/dev/null 2>&1; printf '%s' "${GAME:-}") )
fi
[ -n "$game" ] || fail "no game folder: pass --game DIR (or run ./install.sh first)"
rpf=$game/shaders.rpf
[ -f "$rpf" ] || fail "no shaders.rpf in $game"

gfx=$(cat /sys/class/drm/card*/device/ip_discovery/die/0/GC/0/{major,minor,revision} 2>/dev/null | head -3 | tr -d '\n')
case $gfx in
  1151|1150|1152) ;;
  '') echo "note: could not tell the GPU's generation; the programs are for RDNA 3.5 (gfx115x)";;
  *) fail "this GPU is gfx$gfx; the programs are written for RDNA 3.5 (gfx115x) and would not run on it";;
esac

# The programs are qualified with the driver patches/mesa.patch makes: in a source checkout, the
# driver must be built from this patch (setup.sh records which in deps/mesa/.git/um-stamp; an
# update does not rebuild it). A release carries its own driver and has no deps/mesa.
stamp=$root/deps/mesa/.git/um-stamp
if [ -f "$stamp" ]; then
  want=$(cat "$root/patches/mesa.patch" "$root"/patches/mesa.*.patch 2>/dev/null | sha256sum)
  [ "$(cut -d' ' -f2- "$stamp")" = "$want" ] \
    || fail "the driver was built from an older patches/mesa.patch, which some programs need: run ./setup.sh mesa first"
fi

command -v python3 >/dev/null || fail "python3 is needed"
python3 -c 'import sys; sys.exit(sys.version_info < (3, 8))' || fail "python 3.8 or newer is needed"

# LLVM: an assembler that knows gfx1151 and a disassembler that knows gfx1030.
llvm_works() {
  [ -x "$1/llvm-mc" ] && [ -x "$1/llvm-objcopy" ] || return 1
  echo 's_nop 0' | "$1/llvm-mc" -triple=amdgcn -mcpu=gfx1151 -filetype=obj -o /dev/null 2>/dev/null || return 1
  echo '0x00 0x00 0x80 0xbf' | "$1/llvm-mc" -disassemble -triple=amdgcn -mcpu=gfx1030 2>/dev/null | grep -q s_nop
}
if [ -n "$llvm" ]; then
  llvm_works "$llvm" || fail "$llvm has no llvm-mc/llvm-objcopy that knows gfx1151"
else
  for d in /opt/rocm/llvm/bin /opt/rocm/lib/llvm/bin $(ls -d /usr/lib/llvm-*/bin 2>/dev/null | sort -t- -k2 -nr) \
           "$(dirname "$(command -v llvm-mc 2>/dev/null || echo /none/llvm-mc)")"; do
    if llvm_works "$d"; then llvm=$d; break; fi
  done
  [ -n "$llvm" ] || fail "no LLVM with AMDGPU found: install ROCm, or LLVM 21 or newer (llvm-21 / llvm-22 packages), or pass --llvm DIR"
fi
llvm_version=$("$llvm/llvm-mc" --version | grep -o 'version [0-9]*' | head -1 | grep -o '[0-9]*')
echo "LLVM: $llvm (version ${llvm_version:-?})"
if (( ${llvm_version:-0} < 21 )); then
  echo "note: LLVM before 21 disassembles some RDNA 2 code differently; programs it cannot make are left out"
fi

# The census: a release ships it built; a source checkout builds it (for this PC, not Windows).
census=$root/tools/native/bin/native-cs-census
if [ ! -x "$census" ]; then
  [ -f "$root/Cargo.toml" ] && command -v cargo >/dev/null \
    || fail "no census program: a release has tools/native/bin/native-cs-census; a source checkout needs cargo"
  echo "Building the census (cargo)..."
  (cd "$root" && env -u CARGO_BUILD_TARGET -u CARGO_TARGET_DIR cargo build -q --release -p victory-shader --example native_cs_census) \
    || fail "the census did not build"
  census=$root/target/release/examples/native_cs_census
fi

list=$root/config/native-cs-qualified.txt
[ -f "$list" ] || fail "no $list"
free_mb=$(df -Pm "$(dirname "$out")" 2>/dev/null | awk 'NR==2{print $4}')
(( ${free_mb:-2000} >= 1200 )) || fail "about 1.2 GB of free disk is needed next to $out (${free_mb} MB free)"

# --- 1. Census ----------------------------------------------------------------
work=$out/work programs=$out/programs
rm -rf "$work" "$programs" "$out/list.txt"
mkdir -p "$work" "$programs" "$out/radv" || fail "cannot write into $out"
start=$(date +%s)
echo "1/3 Census of $rpf (about 2 minutes)..."
NATIVE_EXPORT=$work/export.txt "$census" "$work/census.tsv" "$rpf" > "$work/census.log" 2>&1 \
  || { tail -5 "$work/census.log" >&2; fail "the census failed (log: $work/census.log)"; }
tail -1 "$work/census.log"

# --- 2. Rewrite ---------------------------------------------------------------
n=$(grep -vc '^#' "$list")
echo "2/3 Rewriting the $n qualified programs for RDNA 3.5 ($jobs at a time)..."
grep -v '^#' "$list" | awk '{print $1}' \
  | xargs -P "$jobs" -n $(( (n + jobs - 1) / jobs )) \
      env RESOLVE_KEEP_GOING=1 LLVM_BIN="$llvm" python3 "$root/tools/native/resolve.py" "$work/export.txt" "$programs" \
      > "$work/resolve.log" 2>&1
failed=$(grep -c ': failed: ' "$work/resolve.log")
(( failed )) && echo "  $failed could not be rewritten with this LLVM (log: $work/resolve.log)"
if grep -q Traceback "$work/resolve.log"; then
  grep -A3 Traceback "$work/resolve.log" | tail -4 >&2
  fail "the rewriter stopped (log: $work/resolve.log)"
fi

# --- 3. Check -----------------------------------------------------------------
echo "3/3 Checking them against the qualified code..."
python3 "$root/tools/native/verify.py" "$list" "$programs" "$out/list.txt" | tee "$work/verify.log" | head -12
kept=$(grep -c . "$out/list.txt")
rm -f "$programs"/*.s
(( keep )) || rm -f "$work/export.txt"
(( kept )) || fail "no program matched: nothing to use"
echo "$kept programs in $programs ($(( $(date +%s) - start )) s)"

# --- 4. run.conf --------------------------------------------------------------
if (( conf )) && [ -f "$root/run.conf" ]; then
  if grep -q '^VICTORY_NATIVE_CS_DIR=' "$root/run.conf"; then
    sed -i "s|^VICTORY_NATIVE_CS_DIR=.*|VICTORY_NATIVE_CS_DIR=\"$out\"|" "$root/run.conf"
  else
    printf '# Native compute programs made by tools/native/make-programs.sh (0: off)\nVICTORY_NATIVE_CS_DIR="%s"\n' "$out" >> "$root/run.conf"
  fi
  echo "run.conf: VICTORY_NATIVE_CS_DIR=\"$out\" (./run.sh play uses them; VICTORY_NATIVE_CS_DIR=0 turns them off)"
else
  echo "To use them: ./run.sh play VICTORY_NATIVE_CS_DIR=\"$out\""
fi
