#!/bin/bash
# Set up Homecoming for your PC: check the hardware and system, ask where your
# own copy of the game is, and write run.conf with a preset for your GPU.
# In a release it then fetches the redistributable DLLs (DXC, DXVK's dxgi,
# d3dcompiler, optionally FSR 4) and makes the Wine prefix (./setup.sh dlls
# prefix fsr4). It never downloads game files.
#
# usage: ./install.sh [--check] [--dry-run] [--game DIR] [--preset NAME] [--yes]
#
#   --check        check this PC and name the preset; write nothing
#   --dry-run      also ask for the game folder, then print run.conf's
#                  changes instead of writing them; download nothing
#   --game DIR     your game folder (the one with game_scarlett_master.exe)
#   --preset NAME  use this preset instead of the one picked for your GPU
#   --yes          do not ask before downloading the DLLs
set -uo pipefail
if (( EUID == 0 )); then echo "run install.sh as your normal user, not with sudo"; exit 1; fi
root=$(cd "$(dirname "$(readlink -f "$0")")" && pwd)
check=0 dry=0 game= preset= yes=0
while (( $# )); do
  case $1 in
    --check) check=1; shift;;
    --dry-run) dry=1; shift;;
    --game) game=${2:?--game needs a folder}; shift 2;;
    --preset) preset=${2:?--preset needs a name}; shift 2;;
    --yes) yes=1; shift;;
    -h|--help) sed -n '2,/^set -uo/p' "$0" | sed '$d; s/^# \{0,1\}//'; exit 0;;
    *) echo "unknown argument: $1 (see --help)"; exit 1;;
  esac
done

release=0
[ -f "$root/RELEASE" ] && release=1
bad=0 warned=0
ok()   { printf '  ok    %s\n' "$*"; }
warn() { printf '  WARN  %s\n' "$*"; warned=1; }
no()   { printf '  STOP  %s\n' "$*"; bad=1; }
note() { printf '        %s\n' "$*"; }
release_value() { sed -n "s/^$1=//p" "$root/RELEASE" 2>/dev/null | head -1; }
version_ge() { [ "$(printf '%s\n%s\n' "$2" "$1" | sort -V | head -1)" = "$2" ]; }

echo "Homecoming setup ($([ $release = 1 ] && echo "release $(release_value version)" || echo "source checkout"))"
echo

# --- GPU ----------------------------------------------------------------------
echo "GPU"
gfx= gpu_name= gpu_dev= vram_mib=0 apu=0 amd=0 others=()
for dev in /sys/bus/pci/devices/*; do
  [[ $(cat "$dev/class" 2>/dev/null) == 0x03* ]] || continue
  vendor=$(cat "$dev/vendor" 2>/dev/null)
  if [ "$vendor" != 0x1002 ]; then
    case $vendor in 0x10de) others+=(NVIDIA);; 0x8086) others+=(Intel);; *) others+=("vendor $vendor");; esac
    continue
  fi
  amd=1
  ip=$dev/ip_discovery/die/0/GC/0
  this=
  if [ -r "$ip/major" ]; then
    this=$(printf 'gfx%d%x%x' "$(cat "$ip/major")" "$(cat "$ip/minor")" "$(cat "$ip/revision")")
  fi
  v=$(( $(cat "$dev/mem_info_vram_total" 2>/dev/null || echo 0) >> 20 ))
  # Several AMD GPUs (an APU and a card): keep the one with the most memory.
  if [ -z "$gfx" ] || (( v > vram_mib )); then
    gfx=$this vram_mib=$v gpu_dev=$dev
    gpu_name=$(lspci -s "${dev##*/}" 2>/dev/null | sed -E 's/^[^:]*:[^:]*: //')
  fi
done
if (( ! amd )); then
  no "no AMD GPU found${others[*]:+ (found: ${others[*]})}. Homecoming runs on AMD GPUs with its patched RADV driver only."
fi
if (( amd )) && [ -z "$gfx" ] && command -v vulkaninfo >/dev/null; then
  # Older kernels have no IP discovery in sysfs: ask the driver (RADV names it).
  icd=$root/deps/mesa-inst/share/vulkan/icd.d/radeon_icd.x86_64.json
  gfx=$( { if [ -f "$icd" ]; then VK_DRIVER_FILES=$icd vulkaninfo --summary; else vulkaninfo --summary; fi; } 2>/dev/null \
    | grep -o 'RADV GFX[0-9A-F]*' | head -1 | sed 's/RADV GFX/gfx/' | tr 'A-F' 'a-f')
fi
generation=unknown
case $gfx in
  gfx1150) generation=rdna35 apu=1 gpu_kind="RDNA 3.5 APU (Strix Point: Radeon 890M/880M)";;
  gfx1151) generation=rdna35 apu=1 gpu_kind="RDNA 3.5 APU (Strix Halo: Radeon 8060S/8050S)";;
  gfx1152) generation=rdna35 apu=1 gpu_kind="RDNA 3.5 APU (Krackan Point: Radeon 860M/840M)";;
  gfx115?) generation=rdna35 apu=1 gpu_kind="RDNA 3.5 APU";;
  gfx1103) generation=rdna3 apu=1 gpu_kind="RDNA 3 APU (Phoenix / Hawk Point: Radeon 780M/760M/740M)";;
  gfx110?) generation=rdna3 gpu_kind="RDNA 3 graphics card (Radeon RX 7000)";;
  gfx1033) generation=rdna2 apu=1 gpu_kind="RDNA 2 APU (Steam Deck)";;
  gfx1035|gfx1036|gfx1037) generation=rdna2 apu=1 gpu_kind="RDNA 2 APU (Radeon 680M/660M/610M)";;
  gfx103?) generation=rdna2 gpu_kind="RDNA 2 graphics card (Radeon RX 6000)";;
  gfx120?) generation=rdna4 gpu_kind="RDNA 4 graphics card (Radeon RX 9000)";;
  gfx101?) generation=rdna1 gpu_kind="RDNA 1 (Radeon RX 5000)";;
  gfx9*|gfx8*) generation=gcn gpu_kind="GCN / Vega";;
  *) gpu_kind="AMD GPU, generation not recognised";;
esac
if (( amd )); then
  case $generation in
    rdna35)
      if [ "$gfx" = gfx1151 ]; then
        ok "$gpu_kind, $gfx: the hardware Homecoming is measured on."
      else
        ok "$gpu_kind, $gfx: the generation Homecoming is tuned for (measured only on the 8060S so far)."
      fi;;
    rdna3|rdna4)
      ok "$gpu_kind, $gfx: runs as in VIctory xmem; not measured by Homecoming."
      note "Native compute (VICTORY_NATIVE_CS) is written for RDNA 3.5 and is not for this GPU.";;
    rdna2)
      ok "$gpu_kind, $gfx: runs as in VIctory xmem; not measured by Homecoming."
      note "This is the console's own GPU generation. Native compute is not set up for it yet.";;
    rdna1|gcn)
      no "$gpu_kind, $gfx: not supported. The title draws with mesh shaders, which RADV offers from RDNA 2 on.";;
    *)
      warn "${gpu_name:-AMD GPU}: could not tell its generation (no IP discovery in sysfs, no vulkaninfo). Continuing; pick a preset by hand if needed.";;
  esac
  [ -n "$gpu_name" ] && note "$gpu_name"
  # A graphics card: how much of its memory the CPU reaches (BAR 0). With resizable BAR off it is
  # 256 MiB, and the title's memory stays in system RAM (um.rs wants 4 GiB or more): slower.
  if (( ! apu )) && [ -n "$gpu_dev" ] && [ -r "$gpu_dev/resource" ] && (( vram_mib > 0 )); then
    read -r bar_start bar_end _ < "$gpu_dev/resource"
    bar_mib=$(( (bar_end - bar_start + 1) >> 20 ))
    if (( bar_end > bar_start && bar_mib < 4096 )); then
      warn "resizable BAR looks off: the CPU reaches $bar_mib MiB of the card's $vram_mib MiB. The game then keeps its memory in system RAM, which is slower."
      note "Turn on Resizable BAR (also called Smart Access Memory) and Above 4G Decoding in the PC's firmware (BIOS/UEFI) settings."
    elif (( bar_end > bar_start )); then
      ok "resizable BAR: the CPU reaches $bar_mib MiB of the card's memory"
    fi
  fi
fi

# --- Memory -------------------------------------------------------------------
echo "Memory"
ram_mib=$(awk '/MemTotal/{print int($2/1024)}' /proc/meminfo)
gtt_mib=$(awk '{if($1>m)m=$1} END{print int(m/1048576)}' /sys/class/drm/card*/device/mem_info_gtt_total 2>/dev/null)
if (( ram_mib < 15000 )); then
  no "$((ram_mib / 1024)) GiB of RAM: the title holds about 12 GB (Series X) or 7.8 GB (Series S) of it at start; 16 GB is the least that fits."
elif (( ram_mib <= 18432 )); then
  warn "$((ram_mib / 1024)) GiB of RAM: it fits, tightly (docs/RUNNING.md, \"16 GB of RAM\"). Close browsers and launchers before playing."
else
  ok "$((ram_mib / 1024)) GiB of RAM"
fi
if (( amd )); then
  if (( ${gtt_mib:-0} > 0 && gtt_mib < 10240 )); then
    warn "the GPU driver may use $gtt_mib MiB of RAM (GTT); below 10240 MiB it runs out of submission memory."
    note "Add amdgpu.gttsize=11264 ttm.pages_limit=3145728 to the kernel command line and reboot."
  elif (( ${gtt_mib:-0} > 0 )); then
    ok "GPU driver memory (GTT): $gtt_mib MiB"
  fi
  (( vram_mib > 0 )) && note "video memory: $vram_mib MiB$( (( apu )) && echo " (carve-out of system RAM)")"
fi

# --- System -------------------------------------------------------------------
echo "System"
kernel=$(uname -r)
kver=$(echo "$kernel" | grep -o '^[0-9]*\.[0-9]*')
if [ "$(uname -m)" != x86_64 ]; then no "$(uname -m): Homecoming is built for x86_64 only"; fi
if version_ge "$kver" 6.14; then
  ok "kernel $kernel"
else
  warn "kernel $kernel: Homecoming has not been tried on kernels older than 6.14; RDNA 3.5 APUs need a recent kernel and linux-firmware."
fi
glibc=$(getconf GNU_LIBC_VERSION 2>/dev/null | awk '{print $2}')
need_glibc=$(release_value glibc)
if [ -n "$need_glibc" ]; then
  if [ -n "$glibc" ] && version_ge "$glibc" "$need_glibc"; then ok "glibc $glibc"
  else no "glibc ${glibc:-unknown}: this release's driver needs glibc $need_glibc or newer. Build from source instead (docs/BUILD.md), or use a newer distribution."; fi
fi
if { /sbin/ldconfig -p || ldconfig -p; } 2>/dev/null | grep -q 'libvulkan\.so\.1 ' ||
   [ -e /usr/lib/x86_64-linux-gnu/libvulkan.so.1 ] || [ -e /usr/lib64/libvulkan.so.1 ] || [ -e /usr/lib/libvulkan.so.1 ]; then
  ok "Vulkan loader (libvulkan.so.1)"
else warn "no libvulkan.so.1 found: install your distribution's Vulkan loader (vulkan-loader, libvulkan1)"; fi
missing=()
for t in curl unzip tar xz sha256sum systemd-run unshare; do command -v "$t" >/dev/null || missing+=("$t"); done
if (( ${#missing[@]} )); then no "install first: ${missing[*]}"; else ok "tools: curl unzip tar xz sha256sum systemd-run unshare"; fi
if ! systemctl --user show-environment >/dev/null 2>&1; then
  warn "no systemd user session: run.sh starts the game with systemd-run --user"
fi
if [ -f /etc/os-release ]; then note "$(. /etc/os-release; echo "${PRETTY_NAME:-Linux}")"; fi

# --- Proton -------------------------------------------------------------------
echo "Proton"
proton_conf=   # a PROTON= line for run.conf when env.sh would not find it
proton_found=
# shellcheck disable=SC1091
proton_found=$( (source "$root/env.sh" >/dev/null 2>&1 && echo "${PROTON_DIR:-}") )
if [ -n "$proton_found" ]; then
  ok "$proton_found"
else
  # Other places Steam lives (Debian's package, Flatpak); Proton Experimental first.
  steams=("$HOME/.steam/steam" "$HOME/.steam/debian-installation" "$HOME/.var/app/com.valvesoftware.Steam/.local/share/Steam")
  cands=()
  for s in "${steams[@]}"; do cands+=("$s/steamapps/common/Proton - Experimental"); done
  for s in "${steams[@]}"; do cands+=("$s"/compatibilitytools.d/GE-Proton* "$s"/steamapps/common/Proton\ [0-9]*); done
  for cand in "${cands[@]}" /usr/share/steam/compatibilitytools.d/*; do
    if [ -x "$cand/files/bin/wine" ]; then proton_conf=$cand; break; fi
  done
  if [ -n "$proton_conf" ]; then
    ok "$proton_conf (written to run.conf as PROTON=)"
  elif command -v wine >/dev/null; then
    warn "no Proton found; the system's $(wine --version 2>/dev/null) would be used. Homecoming is tested with Proton Experimental."
    note "In Steam: Library, Tools, Proton Experimental, Install. Then run ./install.sh again."
  else
    no "no Proton found. In Steam: Library, Tools, Proton Experimental, Install (or put GE-Proton in ~/.local/share/Steam/compatibilitytools.d). Or set PROTON=/path/to/proton in run.conf."
  fi
fi

# --- Disk ---------------------------------------------------------------------
echo "Disk"
free_gib=$(( $(df -Pk "$root" | awk 'NR==2{print $4}') / 1048576 ))
# The first play prepares the title's pipelines: roughly 8 GiB of cache
# (docs/RUNNING.md), plus the Wine prefix (~0.7 GiB) and the driver's cache.
if (( free_gib < 15 )); then
  no "$free_gib GiB free where Homecoming is ($root); it needs about 15 GiB for its caches and Wine prefix."
elif (( free_gib < 25 )); then
  warn "$free_gib GiB free: enough to start; caches grow by several GiB each time the preset or the translator settings change."
else
  ok "$free_gib GiB free"
fi

# --- Preset -------------------------------------------------------------------
pick=
case $generation in
  rdna35) pick=strix;;
  rdna3|rdna2|rdna4)
    if (( apu )); then pick=strix
    elif (( vram_mib >= 20000 )); then pick=ultra
    elif (( vram_mib >= 15000 )); then pick=high
    elif (( vram_mib >= 11000 )); then pick=medium
    elif (( vram_mib >= 7500 )); then pick=low
    else pick=potato; fi;;
esac
if [ -n "$preset" ]; then
  if [ ! -f "$root/presets/$preset.conf" ]; then echo "no preset '$preset': $(cd "$root/presets" && ls -- *.conf | sed 's/\.conf$//' | tr '\n' ' ')"; exit 1; fi
  pick=$preset
fi
echo "Preset"
if [ -n "$pick" ]; then
  ok "$pick$([ -n "$preset" ] && echo " (as asked)")"
  case $pick in
    strix) note "Series S profile (1280x720 rendered, 1920x1080 output), ray tracing on. On the 8060S: 37.7 fps in play, measured before the title's 30 fps cap was kept (docs/STRIX-HALO.md).";
           [ "$gfx" = gfx1151 ] || note "Not measured on this GPU: if it is too slow, try VICTORY_RENDER_SCALE=0.5 or the low preset.";
           note "For a 2560x1440 output with ray tracing: strix-1440. Change it any time in the F1 menu.";;
    *) note "From presets/$pick.conf (VIctory xmem's presets by card memory). Change it any time in the F1 menu.";;
  esac
else
  note "none picked; choose one in the F1 menu"
fi
note "PortWatch Lab runs (VICTORY_BENCH=rt) use the Lab's own settings whatever the preset: see docs/QUICKSTART.md."

echo
if (( bad )); then
  echo "Homecoming will not run on this PC as it is: see STOP above."
  exit 1
fi
if (( check )); then
  echo "Checks done$( (( warned )) && echo ", with warnings"). Nothing was written (--check)."
  exit 0
fi

# --- Game folder --------------------------------------------------------------
current_game=
if [ -f "$root/run.conf" ]; then
  # shellcheck disable=SC1091
  current_game=$( (source "$root/run.conf" >/dev/null 2>&1; printf '%s' "${GAME:-}") )
fi
if [ -z "$game" ] && [ ! -t 0 ]; then echo "no terminal to ask in: pass --game DIR"; exit 1; fi
while :; do
  if [ -z "$game" ]; then
    echo "Where is your game folder (the one with game_scarlett_master.exe)?"
    echo "Use your own, lawfully obtained copy. Homecoming never downloads game files."
    read -r -e -p "Game folder${current_game:+ [$current_game]}: " game || exit 1
    [ -z "$game" ] && game=$current_game
  fi
  game=${game/#\~/$HOME}
  game=${game%/}
  if [ -f "$game/game_scarlett_master.exe" ] && [ -f "$game/shaders.rpf" ]; then
    game=$(cd "$game" && pwd)
    break
  fi
  if [ -f "$game/game_scarlett_master.exe" ]; then echo "'$game' has game_scarlett_master.exe but no shaders.rpf: the copy is incomplete."
  else echo "No game_scarlett_master.exe in '$game'."; fi
  if [ ! -t 0 ]; then exit 1; fi
  game=
done
case $game/ in
  "$root"/*) echo "note: your game folder is inside Homecoming's folder. Keep it elsewhere, so it is never packed or shared by mistake.";;
esac

# --- run.conf -----------------------------------------------------------------
conf=$root/run.conf
changes=()
set_conf() {
  local name=$1 line mode=append
  line=$(printf '%s=%q' "$name" "$2")
  changes+=("$line")
  (( dry )) && return
  if grep -q "^$name=" "$conf"; then mode=active
  elif grep -q "^#$name=" "$conf"; then mode=commented; fi
  if [ "$mode" = append ]; then printf '%s\n' "$line" >> "$conf"; return; fi
  # awk takes the values from the environment: the path needs no escaping.
  N=$name L=$line M=$mode awk '
    BEGIN { n = ENVIRON["N"] "="; l = ENVIRON["L"]; m = ENVIRON["M"] }
    m == "active" && index($0, n) == 1 { print l; next }
    m == "commented" && !done && index($0, "#" n) == 1 { print l; done = 1; next }
    { print }' "$conf" > "$conf.tmp" && mv "$conf.tmp" "$conf"
}
if (( ! dry )); then
  if [ -f "$conf" ]; then
    cp "$conf" "$conf.bak-$(date +%Y%m%d-%H%M%S)"
    echo "Kept a copy of your run.conf as $(basename "$conf").bak-*"
  else
    # As run.sh's first start writes it: every setting commented out.
    sed -E 's/^([A-Za-z0-9_]+=)/#\1/' "$root/run.conf.default" > "$conf"
  fi
fi
set_conf GAME "$game"
[ -n "$pick" ] && set_conf VICTORY_PRESET "$pick"
[ -n "$proton_conf" ] && set_conf PROTON "$proton_conf"
# Series X (the Lab's profile) in 16 GB: Series S's streaming heap (docs/RUNNING.md).
(( ram_mib <= 18432 )) && set_conf VICTORY_TILE_HEAP_MB 3977
if (( dry )); then
  echo "Would set in $conf:"
  printf '  %s\n' "${changes[@]}"
  echo "Nothing was written or downloaded (--dry-run)."
  exit 0
fi
echo "Wrote to $conf:"
printf '  %s\n' "${changes[@]}"

# --- DLLs and prefix ----------------------------------------------------------
if (( release )); then
  echo
  echo "Next, setup.sh fetches these from their makers (checked by SHA-256), and makes the Wine prefix:"
  echo "  DXC (Microsoft), DXVK's dxgi.dll, d3dcompiler_47.dll (mozilla/fxc2),"
  echo "  and for FSR 4 (the PortWatch Lab needs it): AMD's FidelityFX DLLs and amdxcffx64.dll."
  if (( ! yes )); then
    read -r -p "Go ahead? [Y/n] " answer || exit 1
    [[ ${answer:-y} =~ ^[Yy] ]] || { echo "Stopped. Run ./install.sh again when ready."; exit 1; }
  fi
  "$root/setup.sh" dlls prefix || { echo "setup.sh failed: see the lines above"; exit 1; }
  if ! "$root/setup.sh" fsr4; then
    echo "FSR 4 was not set up: Lab runs need it. Install Proton Experimental or GE-Proton, then run ./setup.sh fsr4"
  fi
elif [ ! -f "$root/target/x86_64-pc-windows-msvc/release/victory.exe" ] || [ ! -d "$root/deps/mesa-inst" ]; then
  echo
  echo "This is a source checkout and it is not built yet: run ./setup.sh (it builds Mesa, vkd3d-proton and Homecoming), then ./setup.sh fsr4."
  exit 0
fi

# --- Native compute (RDNA 3.5) --------------------------------------------------
if (( amd )) && [ "$generation" = rdna35 ] && [ -t 0 ]; then
  echo
  echo "Native compute (recommended on RDNA 3.5): the title's own compute programs, rewritten for RDNA 3.5, run in place"
  echo "of their translations (docs/NATIVE-CS.md). They are made here from your game files: about 3 minutes,"
  echo "LLVM 21 or newer (or ROCm) needed. Measured on the Radeon 8060S: +3.5 % frame rate, better 1 % lows."
  read -r -p "Make them now? [Y/n] " answer || answer=n
  if [[ ${answer:-y} =~ ^[Yy] ]]; then
    "$root/tools/native/make-programs.sh" --game "$game" || echo "Not made (see above); tools/native/make-programs.sh makes them later."
  else
    echo "  Later: tools/native/make-programs.sh"
  fi
fi

echo
echo "Done. Next:"
echo "  ./run.sh shaders      translate the game's shaders (once, several minutes)"
echo "  ./run.sh play         play; the first start prepares pipelines (several minutes, once)"
echo "  ./run.sh play VICTORY_BENCH=rt VICTORY_BENCH_MINUTES=10    a PortWatch Lab run (docs/QUICKSTART.md)"
