#!/bin/bash
# Homecoming in one command:
#
#   curl -fsSL https://raw.githubusercontent.com/ChainedTears/homecoming/main/get.sh | bash
#
# Downloads the latest release from GitHub, checks its SHA-256, unpacks it, and
# runs its install.sh, which checks this PC and asks for your own copy of the
# game (nothing of the game is downloaded). Then it offers a `homecoming`
# command for playing, settings and updates.
#
# Run again (or `homecoming update`) to update: your settings, Wine prefix,
# caches and saves are kept.
#
# Options (after `bash -s --` when piped):
#   --dir DIR      where Homecoming goes (default ~/.local/share/homecoming)
#   --version TAG  a given release instead of the latest (e.g. v0.2.0)
#   --update       update an existing install without the first-time questions
#   --game DIR     your game folder (the one with game_scarlett_master.exe)
#   --yes          take the default answer to every question
set -euo pipefail

REPO=ChainedTears/homecoming
dir=${HOMECOMING_DIR:-${XDG_DATA_HOME:-$HOME/.local/share}/homecoming}
want="" update=0 yes=0 game=""
while [ $# -gt 0 ]; do
  case "$1" in
    --dir) dir=$2; shift ;;
    --version) want=$2; shift ;;
    --update) update=1 ;;
    --yes) yes=1 ;;
    --game) game=$2; shift ;;
    -h|--help) sed -n '2,19p' "$0" 2>/dev/null | sed 's/^# \{0,1\}//'; exit 0 ;;
    *) echo "unknown option: $1"; exit 1 ;;
  esac
  shift
done

bold() { printf '\033[1m%s\033[0m\n' "$*"; }
say() { printf '  %s\n' "$*"; }
fail() { printf '\nHomecoming: %s\n' "$*" >&2; exit 1; }

# Questions come from the terminal even when this script arrives through a pipe.
if [ -t 0 ]; then tty=/dev/stdin
elif [ -r /dev/tty ] && (exec </dev/tty) 2>/dev/null; then tty=/dev/tty
else tty=""; yes=1; fi
ask() { # ask "question" default(y|n)
  local answer
  if (( yes )) || [ -z "$tty" ]; then [ "$2" = y ]; return; fi
  if [ "$2" = y ]; then read -r -p "  $1 [Y/n] " answer <"$tty" || answer=y; [[ ! $answer =~ ^[Nn] ]]
  else read -r -p "  $1 [y/N] " answer <"$tty" || answer=n; [[ $answer =~ ^[Yy] ]]; fi
}
ask_text() { # ask_text "question" default -> prints the answer
  local answer
  if (( yes )) || [ -z "$tty" ]; then printf '%s' "$2"; return; fi
  read -r -e -p "  $1 [$2]: " answer <"$tty" || answer=""
  printf '%s' "${answer:-$2}"
}

echo
bold "Homecoming"
say "A GDK compatibility layer for Xbox Series titles on Linux with an AMD GPU."
say "It never downloads the game: you need your own copy."
echo

# --- This PC --------------------------------------------------------------------
[ "$(uname -s)" = Linux ] || fail "Homecoming runs on Linux only (this is $(uname -s))."
[ "$(uname -m)" = x86_64 ] || fail "Homecoming needs an x86-64 PC (this is $(uname -m))."
missing=()
for tool in curl tar xz sha256sum python3; do command -v "$tool" >/dev/null || missing+=("$tool"); done
[ ${#missing[@]} -eq 0 ] || fail "missing: ${missing[*]}. Install them with your distribution's package manager, then run this again."
if ! grep -qs 0x1002 /sys/class/drm/card*/device/vendor; then
  say "No AMD GPU found. Homecoming needs an AMD GPU (RDNA 2 or newer); install.sh will check."
fi

# --- Where --------------------------------------------------------------------
existing=0
[ -f "$dir/RELEASE" ] && existing=1
if (( existing )); then
  have=$(sed -n 's/^version=//p' "$dir/RELEASE")
  say "Installed: Homecoming $have in $dir"
  (( update )) || ask "Update it to the newest release?" y || { say "Nothing changed."; exit 0; }
  update=1
else
  (( update )) && fail "no Homecoming in $dir to update (use --dir, or run without --update)"
  dir=$(ask_text "Install Homecoming in" "$dir")
  dir=${dir/#\~/$HOME}
  [ -e "$dir" ] && [ -n "$(ls -A "$dir" 2>/dev/null)" ] && fail "$dir is not empty: choose another folder with --dir"
fi

# --- Which release ----------------------------------------------------------------
api=https://api.github.com/repos/$REPO/releases/${want:+tags/$want}
[ -n "$want" ] || api=${api}latest
json=$(curl -fsSL -H 'Accept: application/vnd.github+json' "$api") || fail "could not reach GitHub ($api)"
read -r tag tarball sums < <(python3 -I -c '
import json, sys
r = json.load(sys.stdin)
urls = {a["name"]: a["browser_download_url"] for a in r.get("assets", [])}
tar = next((u for n, u in urls.items() if n.endswith("-linux-x86_64.tar.xz")), "")
print(r.get("tag_name", ""), tar, urls.get(tar.rsplit("/", 1)[-1] + ".sha256", ""))
' <<<"$json")
[ -n "$tag" ] && [ -n "$tarball" ] && [ -n "$sums" ] || fail "the release on GitHub has no Linux archive and checksum"
if (( update )) && [ "$tag" = "${have:-}" ]; then say "Already the newest release ($tag)."; exit 0; fi
say "Release: $tag"

# --- Download and check --------------------------------------------------------------
work=$(mktemp -d)
trap 'rm -rf -- "$work"' EXIT
say "Downloading $(basename "$tarball")"
curl -fL --progress-bar -o "$work/$(basename "$tarball")" "$tarball" || fail "download failed"
curl -fsSL -o "$work/$(basename "$sums")" "$sums" || fail "checksum download failed"
(cd "$work" && sha256sum -c --quiet "$(basename "$sums")") || fail "the download does not match its SHA-256: not installed"
say "Checked (SHA-256)."
mkdir -p "$work/new"
tar -xJf "$work/$(basename "$tarball")" -C "$work/new" || fail "could not unpack the archive"
top=$(find "$work/new" -mindepth 1 -maxdepth 1 -type d | head -1)
[ -f "$top/RELEASE" ] && [ -x "$top/install.sh" ] || fail "the archive is not a Homecoming release"

# --- Put it in place (an update keeps settings, prefix, caches and saves) -----------------
mkdir -p "$(dirname "$dir")"
if (( update )); then
  [ -d "$dir/local" ] && mv "$dir/local" "$top/local"
  for f in "$dir"/run.conf "$dir"/run.conf.bak-*; do [ -e "$f" ] && mv "$f" "$top/"; done
  mv "$dir" "$dir.old-$$"
  mv "$top" "$dir"
  rm -rf -- "$dir.old-$$"
else
  mv "$top" "$dir"
fi
say "Homecoming $tag is in $dir"

# --- First-time setup --------------------------------------------------------------
if (( ! update )); then
  echo
  bold "Setting up for this PC"
  args=(); [ -n "$game" ] && args+=(--game "$game")
  if [ -n "$tty" ] && (( ! yes )); then (cd "$dir" && ./install.sh "${args[@]}") <"$tty"
  else (cd "$dir" && ./install.sh --yes "${args[@]}"); fi
fi

# --- The homecoming command ----------------------------------------------------------
bin=${HOMECOMING_BIN:-$HOME/.local/bin}
cmd=$bin/homecoming
if [ -x "$dir/tools/homecoming" ]; then
  if [ -e "$cmd" ] || { echo; ask "Add a 'homecoming' command (play, settings, update) to $bin?" y; }; then
    mkdir -p "$bin"
    printf '#!/bin/sh\nexec "%s/tools/homecoming" "$@"\n' "$dir" > "$cmd"
    chmod 755 "$cmd"
    say "Added: $cmd"
    case ":$PATH:" in
      *":$bin:"*) ;;
      *)
        rc=$HOME/.profile
        case "${SHELL##*/}" in bash) rc=$HOME/.bashrc ;; zsh) rc=$HOME/.zshrc ;; esac
        line="export PATH=\"$bin:\$PATH\""
        [ "$bin" = "$HOME/.local/bin" ] && line='export PATH="$HOME/.local/bin:$PATH"'
        # A shell file is only changed when you answer yes yourself.
        if [ -n "$tty" ] && (( ! yes )) && ask "$bin is not on your PATH. Add it in $rc?" y; then
          printf '\n# Homecoming\n%s\n' "$line" >> "$rc"
          say "Added to $rc: open a new terminal for it to apply."
        else
          say "$bin is not on your PATH: add this line to $rc to use the command:"
          say "  $line"
        fi ;;
    esac
  fi
fi

# --- The launcher window, in the applications menu ----------------------------------------
if [ -f "$dir/tools/launcher/homecoming_gui.py" ] &&
   python3 -c "import gi; gi.require_version('Gtk', '4.0')" 2>/dev/null; then
  if [ -n "$(ls "${XDG_DATA_HOME:-$HOME/.local/share}"/applications/io.github.chainedtears.Homecoming.desktop 2>/dev/null)" ] ||
     { echo; ask "Add the Homecoming launcher to your applications menu?" y; }; then
    "$dir/tools/homecoming" desktop | sed 's/^/  /'
  fi
fi

# --- Native programs: a release that qualifies more of them offers to make them again ---------
if (( update )); then
  native=$( (source "$dir/run.conf" >/dev/null 2>&1; printf '%s' "${VICTORY_NATIVE_CS_DIR:-}") )
  if [ -n "$native" ] && [ "$native" != 0 ] && [ -f "$native/list.txt" ]; then
    made=$(grep -c . "$native/list.txt" || true)
    qualified=$(grep -c '^[0-9a-f]' "$dir/config/native-cs-qualified.txt" 2>/dev/null || echo 0)
    if (( qualified > made )); then
      echo
      if ask "This release runs $((qualified - made)) more compute programs natively ($qualified in all). Make them now (a few minutes)?" y; then
        (cd "$dir" && tools/native/make-programs.sh --out "$native" --no-conf) || say "Not made: 'homecoming native' makes them later."
      else
        say "Later: homecoming native"
      fi
    fi
  fi
fi

# --- Shaders ---------------------------------------------------------------------------
if (( ! update )) && grep -qs '^GAME=' "$dir/run.conf"; then
  echo
  if [ -z "${DISPLAY:-}${WAYLAND_DISPLAY:-}" ]; then
    if [ -x "$cmd" ]; then later="homecoming shaders"; else later="$dir/run.sh shaders"; fi
    say "No desktop here (over SSH?): prepare the shaders later from your desktop: $later"
  elif ask "Prepare the shaders now (once, a few minutes)?" y; then (cd "$dir" && ./run.sh shaders); fi
fi

echo
bold "Done."
if [ -x "$cmd" ]; then say "Play: homecoming play      Settings and more: homecoming"
else say "Play: $dir/run.sh play"; fi
