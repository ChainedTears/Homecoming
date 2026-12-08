#!/bin/bash
# Pack a release of Homecoming from a local build: the launcher scripts and
# documents as committed, victory.exe, the patched RADV and the patched
# vkd3d-proton DLLs, and the licences that go with them.
#
# Nothing from the game goes in. Only the paths on the allowlists below are
# packed, and at the end the archive's own listing is checked against them
# and against the patterns of game-derived files. The rewritten compute
# programs of VICTORY_NATIVE_CS are the title's code: they are never packed.
# What makes them is: tools/native/make-programs.sh, its scripts and the
# census program, which each user runs on their own game files.
#
# usage: tools/release/package.sh [--dry-run] [--version NAME] [--out DIR]
#
#   --dry-run       print what would be packed, with sizes, and run every
#                   check; write nothing
#   --version NAME  the release's name (default: <date>-<commit>)
#   --out DIR       where the archive goes (default: local/release, ignored by git)
#
#   BUILD_ROOT=DIR      the checkout whose deps/ and target/ hold the build
#                       (default: this checkout)
#   EXE=FILE            victory.exe (default: the release build under BUILD_ROOT)
#   MESA_INST=DIR       the installed driver (default: BUILD_ROOT/deps/mesa-inst);
#                       tools/release/build-mesa.sh stages one built for /usr,
#                       which names no home folder
#   ALLOW_HOME_PATHS=1  pack even though built files name your home folder.
#                       Rust and Mesa keep their build paths in the binaries;
#                       to leave them out, build with
#                       EXTRA_RUSTFLAGS="--remap-path-prefix=$HOME=/build" ./build.sh
#                       and Mesa with a prefix outside your home folder.
set -euo pipefail

root=$(cd "$(dirname "$(readlink -f "$0")")/../.." && pwd)
build=${BUILD_ROOT:-$root}
build=$(cd "$build" && pwd)
dry=0 version= out=$root/local/release
while (( $# )); do
  case $1 in
    --dry-run) dry=1; shift;;
    --version) version=${2:?--version needs a name}; shift 2;;
    --out) out=${2:?--out needs a folder}; shift 2;;
    -h|--help) sed -n '2,/^set -euo/p' "$0" | sed '$d; s/^# \{0,1\}//'; exit 0;;
    *) echo "unknown argument: $1 (see --help)"; exit 1;;
  esac
done
for v in NATIVE_DIR RADV_NATIVE_DIR VICTORY_NATIVE_FROM; do
  if [ -n "${!v:-}" ]; then
    echo "refused: $v is set. The native compute programs are rewritten from the title's own code;"
    echo "they are game-derived and never go into a release. Each user makes them from their own copy."
    exit 1
  fi
done

fail() { echo "package: $*" >&2; exit 1; }
size() { stat -c %s "$1"; }
human() { numfmt --to=iec-i --suffix=B --format=%.1f "$1" 2>/dev/null || echo "$1 B"; }

# --- Allowlist 1: committed files, by path pattern (git ls-files) -------------
SOURCE_PATTERNS=(
  README.md CREDITS.md LICENSE .victory-root
  install.sh setup.sh env.sh run.sh run.conf.default tools/homecoming
  'presets/*.conf'
  'tools/launcher/*.py' 'tools/launcher/*.css' 'tools/launcher/icons/*.png'
  config/native-compute.txt config/native-cs-qualified.txt config/native-cs-declared-threads.txt
  tools/native/make-programs.sh tools/native/resolve.py tools/native/rdna3.py tools/native/verify.py
  tools/play-wine.sh tools/mute.sh tools/bench-results.sh tools/session-fps.sh tools/backup-saves.sh tools/sdk.sh
  'docs/*.md'
  'patches/*.patch'
)

# --- Allowlist 2: built files: source under BUILD_ROOT -> path in the release --
exe=${EXE:-$build/target/x86_64-pc-windows-msvc/release/victory.exe}
mesa=${MESA_INST:-$build/deps/mesa-inst}
vkd3d=$build/deps/vkd3d
BUILT=(
  "$exe|target/x86_64-pc-windows-msvc/release/victory.exe"
  "$mesa/lib/x86_64-linux-gnu/libvulkan_radeon.so|deps/mesa-inst/lib/x86_64-linux-gnu/libvulkan_radeon.so"
  "$mesa/share/drirc.d/00-mesa-defaults.conf|deps/mesa-inst/share/drirc.d/00-mesa-defaults.conf"
  "$mesa/share/drirc.d/00-radv-defaults.conf|deps/mesa-inst/share/drirc.d/00-radv-defaults.conf"
  "$mesa/share/drirc.d/01-radv-performance.conf|deps/mesa-inst/share/drirc.d/01-radv-performance.conf"
  "$vkd3d/build/libs/d3d12/d3d12.dll|deps/vkd3d-bin/d3d12.dll"
  "$vkd3d/build/libs/d3d12core/d3d12core.dll|deps/vkd3d-bin/d3d12core.dll"
  # The census make-programs.sh runs (built for Linux:
  # RUSTFLAGS="--remap-path-prefix=$HOME=/build" cargo build --release -p victory-shader --example native_cs_census).
  "$build/target/release/examples/native_cs_census|tools/native/bin/native-cs-census"
)
# Licences of what is built in, from the upstream sources the build used.
LICENCES=(
  "$build/deps/mesa/docs/license.rst|licenses/mesa/license.rst"
  "$vkd3d/LICENSE|licenses/vkd3d-proton/LICENSE"
  "$vkd3d/COPYING|licenses/vkd3d-proton/COPYING"
  "$vkd3d/AUTHORS|licenses/vkd3d-proton/AUTHORS"
  "$vkd3d/subprojects/dxil-spirv/LICENSE.MIT|licenses/dxil-spirv/LICENSE.MIT"
  "$vkd3d/subprojects/dxil-spirv/third_party/SPIRV-Cross/LICENSE|licenses/SPIRV-Cross/LICENSE"
  "$vkd3d/subprojects/dxil-spirv/third_party/SPIRV-Tools/LICENSE|licenses/SPIRV-Tools/LICENSE"
  "$vkd3d/subprojects/dxil-spirv/third_party/spirv-headers/LICENSE|licenses/SPIRV-Headers/LICENSE"
)
for f in "$build"/deps/mesa/licenses/* "$build"/deps/mesa/licenses/exceptions/*; do
  if [ -f "$f" ]; then LICENCES+=("$f|licenses/mesa/${f#"$build"/deps/mesa/licenses/}"); fi
done
# Written by this script.
GENERATED=(
  deps/mesa-inst/share/vulkan/icd.d/radeon_icd.x86_64.json
  RELEASE
  licenses/libdrm/NOTICE
)
# libdrm (linked into the driver) has no licence file: its notices are the
# comments at the top of its sources, the core's and the amdgpu library's.
libdrm_src=$build/deps/src-libdrm
for f in xf86drm.c amdgpu/amdgpu_device.c; do
  [ -f "$libdrm_src/$f" ] || fail "no $libdrm_src/$f for libdrm's licence notice"
done

# --- Never in a release, whatever the lists above say -------------------------
# Checked against every path of the final listing. The tools that make the
# native programs (NATIVE_TOOLS) are the one exception to "native".
NATIVE_TOOLS=' tools/native/make-programs.sh tools/native/resolve.py tools/native/rdna3.py tools/native/verify.py tools/native/bin/native-cs-census '
# The launcher's icons: the project's own logo at four sizes, committed; the one exception to
# ".png". Any other image stays forbidden.
OWN_ART=' tools/launcher/icons/homecoming-48.png tools/launcher/icons/homecoming-128.png tools/launcher/icons/homecoming-256.png tools/launcher/icons/homecoming-512.png '
FORBIDDEN_RE='(^|/)(local|cache|caches|saves|saves-backup|prefix|dump|dumps|game|games|benchmark|captures?|screenshots?|native|mesa-cache|vkd3d-cache)(/|$)|\.(rpf|xvd|xvc|msixvc|bin|meta|tsv|png|jpe?g|bmp|webp|mp4|mkv|bk2|bik|log|dds|dxbc|dxil|spv|cso|pdb|zip|7z|rar|cab|tar|gz|xz|sav)$|game_scarlett|vkd3d-proton\.cache'

files=()     # release path
sources=()   # where it comes from: git:<path>, a file, or gen:
add() { files+=("$1"); sources+=("$2"); }

# Committed files.
mapfile -t tracked < <(git -C "$root" ls-files)
for pat in "${SOURCE_PATTERNS[@]}"; do
  hit=0
  for t in "${tracked[@]}"; do
    # shellcheck disable=SC2053
    if [[ $t == $pat ]]; then add "$t" "git:$t"; hit=1; fi
  done
  (( hit )) || fail "nothing committed matches $pat"
done
dirty=$(git -C "$root" status --porcelain -- "${files[@]}")
if [ -n "$dirty" ]; then
  echo "note: these differ from the commit; the release takes the committed version:"
  echo "$dirty" | sed 's/^/  /'
fi

# Built files and licences.
missing=()
for e in "${BUILT[@]}" "${LICENCES[@]}"; do
  src=${e%%|*} dst=${e#*|}
  if [ -f "$src" ]; then add "$dst" "$src"; else missing+=("$src"); fi
done
for g in "${GENERATED[@]}"; do add "$g" gen:; done
if (( ${#missing[@]} )); then
  echo "missing (build with ./setup.sh and ./build.sh first, or set BUILD_ROOT):"
  printf '  %s\n' "${missing[@]}"
  (( dry )) || exit 1
fi

# The build must be the patches of this commit (the release names them as its source).
stamp_ok() {
  local name=$1 ref=$2 patch=$root/patches/$1.patch sub subs=()
  for sub in "$root/patches/$name".*.patch; do if [ -f "$sub" ]; then subs+=("$sub"); fi; done
  local want
  want="$ref $(cat "$patch" ${subs[@]+"${subs[@]}"} | sha256sum)"
  [ "$(cat "$build/deps/$name/.git/um-stamp" 2>/dev/null)" = "$want" ]
}
mesa_ref=$(sed -n 's/^MESA=([^ ]* \([^)]*\))$/\1/p' "$root/setup.sh")
vkd3d_ref=$(sed -n 's/^VKD3D=([^ ]* \([^)]*\))$/\1/p' "$root/setup.sh")
problems=()
stamp_ok mesa "$mesa_ref" || problems+=("deps/mesa was not built from this commit's patches/mesa.patch on $mesa_ref: run ./setup.sh mesa")
stamp_ok vkd3d "$vkd3d_ref" || problems+=("deps/vkd3d was not built from this commit's patches/vkd3d*.patch on $vkd3d_ref: run ./setup.sh vkd3d")

# victory.exe carries the commit it was built from (VICTORY_BUILD, shown on
# the panel): it must be this one, which RELEASE names as the source.
head7=$(git -C "$root" rev-parse --short=7 HEAD)
if [ -f "$exe" ] && ! grep -a -q -F "$head7" "$exe"; then
  problems+=("victory.exe was not built from this commit ($head7): build it from this checkout with ./build.sh")
fi

# The newest glibc symbol the driver needs: install.sh checks it.
glibc=
so=$mesa/lib/x86_64-linux-gnu/libvulkan_radeon.so
if [ -f "$so" ]; then
  glibc=$( (objdump -T "$so" 2>/dev/null || strings "$so") | grep -o 'GLIBC_[0-9.]*' | sed 's/GLIBC_//' | sort -Vu | tail -1)
fi

# Built files must not carry the builder's home folder (names, paths).
home_hits=()
for i in "${!files[@]}"; do
  src=${sources[$i]}
  [[ $src == git:* || $src == gen: ]] && continue
  n=$(grep -c -a -F "$HOME" "$src" || true)
  if (( n > 0 )); then home_hits+=("${files[$i]}: $n places name $HOME"); fi
done
if (( ${#home_hits[@]} )); then
  problems+=("built files name your home folder (see --help, ALLOW_HOME_PATHS):")
  for h in "${home_hits[@]}"; do problems+=("  $h"); done
fi

# Every path checked before anything is written.
check_paths() {
  local bad=0 p
  for p in "$@"; do
    if [[ $NATIVE_TOOLS == *" $p "* || $OWN_ART == *" $p "* ]]; then continue; fi
    if [[ $p =~ $FORBIDDEN_RE ]]; then echo "FORBIDDEN: $p"; bad=1; fi
    case $p in
      *.exe) [ "$p" = target/x86_64-pc-windows-msvc/release/victory.exe ] || { echo "FORBIDDEN executable: $p"; bad=1; };;
      *.dll) [[ $p == deps/vkd3d-bin/d3d12.dll || $p == deps/vkd3d-bin/d3d12core.dll ]] || { echo "FORBIDDEN library: $p"; bad=1; };;
    esac
  done
  return $bad
}
check_paths "${files[@]}" || fail "a forbidden path is on the list; nothing was written"

[ -n "$version" ] || version="$(date -u +%Y%m%d)-$(git -C "$root" rev-parse --short=7 HEAD)"
top=homecoming-$version
name=$top-linux-x86_64.tar.xz

if (( dry )); then
  total=0
  echo "Dry run: $name would hold, under $top/:"
  for i in "${!files[@]}"; do
    src=${sources[$i]}
    case $src in
      git:*) s=$(git -C "$root" cat-file -s "HEAD:${src#git:}"); from="committed";;
      gen:) s=0; from="written by this script";;
      *) s=$(size "$src"); from=$src;;
    esac
    [[ ${files[$i]} == *.dll ]] && from="$from (before strip)"
    total=$((total + s))
    printf '  %10s  %-62s %s\n' "$(human "$s")" "${files[$i]}" "$from"
  done
  echo "${#files[@]} files, $(human "$total") before compression (DLLs counted before strip)."
  est=$(for i in "${!files[@]}"; do
    src=${sources[$i]}
    case $src in git:*) git -C "$root" show "HEAD:${src#git:}";; gen:) ;; *) cat "$src";; esac
  done | xz -T0 -6 -c | wc -c)
  echo "Compressed with xz -6: about $(human "$est")."
  echo "Driver needs glibc ${glibc:-unknown} or newer."
  if (( ${#problems[@]} )); then
    echo "A real run would stop here:"
    printf '  %s\n' "${problems[@]}"
  else
    echo "No problems found."
  fi
  exit 0
fi

if (( ${#problems[@]} )); then
  printf '%s\n' "${problems[@]}" >&2
  if (( ${#home_hits[@]} )) && [ "${ALLOW_HOME_PATHS:-0}" = 1 ] && (( ${#problems[@]} == ${#home_hits[@]} + 1 )); then
    echo "packing anyway (ALLOW_HOME_PATHS=1)" >&2
  else
    exit 1
  fi
fi
command -v x86_64-w64-mingw32-strip >/dev/null || fail "x86_64-w64-mingw32-strip is needed to strip the DLLs"

stage=$out/stage
rm -rf "$stage"
mkdir -p "$stage/$top"
dest=$stage/$top
git_paths=()
for i in "${!files[@]}"; do [[ ${sources[$i]} == git:* ]] && git_paths+=("${sources[$i]#git:}"); done
git -C "$root" archive --format=tar HEAD -- "${git_paths[@]}" | tar -x -C "$dest"
for i in "${!files[@]}"; do
  src=${sources[$i]} dst=$dest/${files[$i]}
  [[ $src == git:* || $src == gen: ]] && continue
  mkdir -p "$(dirname "$dst")"
  case $dst in
    *.dll) x86_64-w64-mingw32-strip -o "$dst" "$src";;
    *) cp "$src" "$dst";;
  esac
done
chmod 755 "$dest/target/x86_64-pc-windows-msvc/release/victory.exe" "$dest/tools/native/bin/native-cs-census"
# The driver's manifest names the library relative to itself (the loader
# reads a relative path from the manifest's folder).
mkdir -p "$dest/deps/mesa-inst/share/vulkan/icd.d"
api=$(sed -n 's/.*"api_version": *"\([^"]*\)".*/\1/p' "$mesa/share/vulkan/icd.d/radeon_icd.x86_64.json")
cat > "$dest/deps/mesa-inst/share/vulkan/icd.d/radeon_icd.x86_64.json" <<JSON
{
    "ICD": {
        "api_version": "${api:-1.4.0}",
        "library_arch": "64",
        "library_path": "../../../lib/x86_64-linux-gnu/libvulkan_radeon.so"
    },
    "file_format_version": "1.0.1"
}
JSON
mkdir -p "$dest/licenses/libdrm"
for f in xf86drm.c amdgpu/amdgpu_device.c; do
  echo "libdrm, $f:"
  # The first comment block that holds a copyright.
  awk '/^\/\*/ { b = "" } { b = b $0 "\n" } /\*\// { if (b ~ /Copyright/) { printf "%s", b; exit } b = "" }' "$libdrm_src/$f"
  echo
done > "$dest/licenses/libdrm/NOTICE"
commit=$(git -C "$root" rev-parse HEAD)
cat > "$dest/RELEASE" <<TXT
name=Homecoming
version=$version
commit=$commit
source=https://github.com/ChainedTears/Homecoming/tree/$commit
built=$(date -u +%Y-%m-%d)
mesa=$mesa_ref with patches/mesa.patch
vkd3d_proton=$vkd3d_ref with patches/vkd3d.patch and patches/vkd3d.dxil-spirv.patch
glibc=$glibc
TXT

mkdir -p "$out"
tar -C "$stage" --sort=name --owner=0 --group=0 --numeric-owner \
  --mtime="@$(git -C "$root" log -1 --format=%ct)" -cJf "$out/$name" "$top"

# Final check: the archive as written, against the lists.
mapfile -t listed < <(tar -tf "$out/$name" | grep -v '/$' | sed "s|^$top/||")
expected=$(printf '%s\n' "${files[@]}" | sort)
actual=$(printf '%s\n' "${listed[@]}" | sort)
if [ "$expected" != "$actual" ]; then
  diff <(echo "$expected") <(echo "$actual") >&2 || true
  rm -f "$out/$name"
  fail "the archive does not match the allowlist; removed it"
fi
check_paths "${listed[@]}" || { rm -f "$out/$name"; fail "a forbidden path is in the archive; removed it"; }
rm -rf "$stage"
echo "Contents:"
tar -tvf "$out/$name"
(cd "$out" && sha256sum "$name" > "$name.sha256")
echo "Wrote $out/$name ($(human "$(size "$out/$name")")), sha256 in $name.sha256. Nothing was published."
