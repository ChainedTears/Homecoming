root=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
[ -f "$root/run.conf" ] && source "$root/run.conf"
state=$root/local
# VICTORY_PREFIX: another prefix (a copy with other DLLs, for profiling).
export WINEPREFIX=${VICTORY_PREFIX:-$state/prefix}
export WINEDEBUG=${WINEDEBUG:--all}
export WINEFSYNC=${WINEFSYNC:-1}
export GLIBC_TUNABLES=${GLIBC_TUNABLES:-glibc.pthread.rseq=0}
# VICTORY_MESA: another build of the driver (a folder like deps/mesa-inst).
export VK_DRIVER_FILES=${VICTORY_MESA:-$root/deps/mesa-inst}/share/vulkan/icd.d/radeon_icd.x86_64.json
# A release's driver was built for another folder: point it at its own
# per-application settings (vkd3d-proton's among them).
if [ -f "$root/RELEASE" ] && [ -z "${DRIRC_CONFIGDIR:-}" ]; then
  export DRIRC_CONFIGDIR=${VICTORY_MESA:-$root/deps/mesa-inst}/share/drirc.d
fi
export MESA_SHADER_CACHE_DIR=$state/mesa-cache
export VKD3D_SHADER_CACHE_PATH=$state/vkd3d-cache

# Auto-detect Proton (matches the tested Proton-CachyOS / GE-Proton setup) unless
# USE_SYSTEM_WINE=1 is set. Users can also set PROTON=/path/to/proton in run.conf.
PROTON_DIR=""
if [ -n "${PROTON:-}" ]; then
  if [ ! -x "$PROTON/files/bin/wine" ]; then echo "no proton at $PROTON"; exit 1; fi
  PROTON_DIR="$PROTON"
  if [ "${USE_SYSTEM_WINE:-0}" = 1 ]; then export WINEPREFIX=$state/prefix-proton; fi
elif [ "${USE_SYSTEM_WINE:-0}" != 1 ]; then
  for cand in \
    /usr/share/steam/compatibilitytools.d/proton-cachyos-slr \
    "$HOME/.local/share/Steam/compatibilitytools.d"/GE-Proton* \
    "$HOME/.local/share/Steam/steamapps/common/Proton - Experimental" \
    "$HOME/.local/share/Steam/steamapps/common"/Proton*; do
    if [ -x "$cand/files/bin/wine" ]; then
      PROTON_DIR="$cand"
      break
    fi
  done
fi

if [ -n "$PROTON_DIR" ]; then
  export PROTON_DIR
  export WINE_BIN="$PROTON_DIR/files/bin/wine"
  # Proton's wineserver with memory views found by address (./setup.sh
  # proton-wineserver), while it was built for this Proton;
  # VICTORY_WINE_VIEW_TREE=0 keeps Proton's own.
  proton_server=$root/deps/proton-wineserver
  if [ -z "${PATCHED_WINESERVER:-}" ] && [ "${VICTORY_WINE_VIEW_TREE:-1}" != 0 ] && [ -x "$proton_server/server/wineserver" ] &&
     [ "$(cat "$proton_server/version" 2>/dev/null)" = "$(awk '{print $2}' "$PROTON_DIR/version" 2>/dev/null)" ]; then
    PATCHED_WINESERVER=$proton_server/server/wineserver
  fi
  export WINESERVER_BIN="${PATCHED_WINESERVER:-$PROTON_DIR/files/bin/wineserver}"
  export WINE_LIB_DIR="$PROTON_DIR/files/lib/x86_64-linux-gnu"
  if [ -d "$WINE_LIB_DIR" ]; then
    export LD_LIBRARY_PATH="$WINE_LIB_DIR${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"
  fi
else
  export WINE_BIN="$(command -v wine 2>/dev/null || echo wine)"
  export WINESERVER_BIN="${PATCHED_WINESERVER:-$(command -v wineserver 2>/dev/null || echo wineserver)}"
fi

win() { printf 'Z:%s' "${1//\//\\}"; }

patched() {
  git -C "$1" diff "${2:---full-index}" --ignore-submodules=dirty HEAD
  git -C "$1" submodule -q foreach --recursive "git diff ${2:---full-index} --ignore-submodules=dirty HEAD"
}

submodule_of() {
  local name=${2##*/}
  name=${name#*.}
  git -C "$1" submodule -q foreach --recursive 'echo "$displaypath"' | awk -F/ -v name="${name%.patch}" '$NF == name && !found { print; found = 1 }'
}
