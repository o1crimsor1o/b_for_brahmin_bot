#!/usr/bin/env bash
# B for Brahmin Bot for Linux (Steam / Proton). Run:  ./brahmin.sh     (or: bash brahmin.sh)
#
#   First run : checks Python 3 + Tk, the Tesseract text reader and the X11 libraries; if something is missing it
#               shows the ONE command it would run (apt / dnf / pacman / zypper) and asks first. No, or SteamOS / an
#               immutable distro, = a private copy of Python + Tk + Tesseract from conda-forge inside runtime/.
#               Then it installs requirements-linux.txt into runtime/ (nothing system-wide), makes sure Fallout 76
#               runs as an X11 / XWayland window (PROTON_ENABLE_WAYLAND=0), adds a B for Brahmin Bot app-menu entry, and opens
#               the Control Panel.
#   Later runs: straight to the Control Panel (packages are installed again only when requirements-linux.txt changes).
#
#   ./brahmin.sh --steam-options   set / check the Fallout 76 Steam launch option only
#   ./brahmin.sh --setup           run the first-run setup again (repair)
#   ./brahmin.sh --doctor          check everything the bot needs (display, XTest, Tesseract, the game) and exit
#   ./brahmin.sh --help
#
# The logic that matters for Wayland lives in launcher/linux_steam_options.py.
#
# Installed from a deb, rpm or Arch package, the b-for-brahmin-bot command runs this with BRAHMIN_PACKAGED=1: the app
# folder is read-only there, so runtime/ moves to ~/.local/share/brahmin/runtime and the package's own app-menu entry
# replaces the one this script writes.

set -u
SELF="$(readlink -f "${BASH_SOURCE[0]}")"
HERE="$(dirname "$SELF")"
cd "$HERE" || exit 1
chmod +x "$SELF" 2>/dev/null || true          # an update may have written this file without the executable bit

if [ "${BRAHMIN_PACKAGED:-}" = 1 ]; then
    RT="${XDG_DATA_HOME:-$HOME/.local/share}/brahmin/runtime"
else
    RT="$HERE/runtime"
fi
VENV="$RT/venv"
CENV="$RT/env"                                # the conda-forge fallback environment
REQ="$HERE/requirements-linux.txt"
MARK="$RT/packages.ok"
LOG="$RT/setup.log"
UI="$HERE/src/ui.py"

say()  { printf '  %s\n' "$*"; }
step() { printf '\n  [%s] %s\n' "$1" "$2"; }
die()  {
    printf '\n  !! %s\n\n  Nothing was broken. Fix the thing above and run ./brahmin.sh again: it carries on where it stopped.\n  Details for whoever helps you: %s\n\n' "$1" "$LOG"
    exit 1
}
ask()  { local a; read -r -p "  $1 [Y/n] " a || a=n; case "${a:-y}" in y|Y|yes|YES|"") return 0 ;; *) return 1 ;; esac; }

case "${1:-}" in
    -h|--help) sed -n '2,/^[^#]/p' "$SELF" | sed '$d' | sed 's/^# \{0,1\}//'; exit 0 ;;
esac

[ -f "$UI" ] || die "This isn't a B for Brahmin Bot folder (no src/ui.py). Unpack the whole archive and run brahmin.sh from inside it."
mkdir -p "$RT"

# ---- the game must be an X11 / XWayland window: the bot can't see a native Wayland one --------------------------------
export PROTON_ENABLE_WAYLAND=0

# ---- what to do ---------------------------------------------------------------------------------------------------------
PY=""
FORCE_SETUP=0
STEAM_ONLY=0
DOCTOR=0
ARGS=()                                        # what is left for the Control Panel itself
for a in "$@"; do
    case "$a" in
        --setup) FORCE_SETUP=1 ;;
        --steam-options) STEAM_ONLY=1 ;;
        --doctor) DOCTOR=1 ;;
        *) ARGS+=("$a") ;;
    esac
done

pick_python() {                                # the runtime Python that is already set up, if any
    if [ -x "$VENV/bin/python" ]; then PY="$VENV/bin/python"; return 0; fi
    if [ -x "$CENV/bin/python" ]; then PY="$CENV/bin/python"; return 0; fi
    return 1
}

req_hash() { sha256sum "$REQ" 2>/dev/null | cut -d' ' -f1; }

env_ok() {                                     # the chosen Python can import what the Control Panel needs
    "$PY" - >/dev/null 2>&1 <<'PYEOF'
import sys, tkinter, ctypes.util
import numpy, cv2, PIL, psutil, requests, pytesseract
assert ctypes.util.find_library("X11") or __import__("os").path.exists("/usr/lib/x86_64-linux-gnu/libX11.so.6")
PYEOF
}

# ---- system packages (the one command, with a yes/no) ------------------------------------------------------------------
sys_python_ok() {
    command -v python3 >/dev/null 2>&1 && python3 - >/dev/null 2>&1 <<'PYEOF'
import sys, tkinter, venv, ensurepip
assert sys.version_info >= (3, 9)
PYEOF
}
have_tesseract() { command -v tesseract >/dev/null 2>&1; }
have_lib() {                                   # have_lib X11 / Xtst
    python3 -c "import ctypes.util,sys; sys.exit(0 if ctypes.util.find_library('$1') else 1)" 2>/dev/null \
        || { command -v ldconfig >/dev/null 2>&1 && ldconfig -p 2>/dev/null | grep -q "lib$1\.so"; }
}

immutable_os() {                               # SteamOS, Silverblue ...: packages can't be installed normally
    [ -r /etc/os-release ] && . /etc/os-release
    case "${ID:-}${ID_LIKE:-}" in *steamos*|*bazzite*|*silverblue*|*kinoite*|*coreos*) return 0 ;; esac
    command -v rpm-ostree >/dev/null 2>&1 && return 0
    [ -r /etc/os-release ] && grep -qiE 'VARIANT_ID=.*(silverblue|kinoite|ostree|immutable)' /etc/os-release && return 0
    return 1
}

system_install_cmd() {                         # prints the install command for this distro, or nothing
    local su=""
    [ "$(id -u)" -ne 0 ] && su="sudo "
    if   command -v apt-get >/dev/null 2>&1; then echo "${su}apt-get install -y python3 python3-tk python3-venv tesseract-ocr libx11-6 libxtst6"
    elif command -v dnf     >/dev/null 2>&1; then echo "${su}dnf install -y python3 python3-tkinter tesseract tesseract-langpack-eng libX11 libXtst"
    elif command -v pacman  >/dev/null 2>&1; then echo "${su}pacman -S --needed --noconfirm python tk tesseract tesseract-data-eng libx11 libxtst"
    elif command -v zypper  >/dev/null 2>&1; then echo "${su}zypper --non-interactive install python3 python3-tk tesseract-ocr tesseract-ocr-traineddata-english libX11-6 libXtst6"
    fi
}

# Everything the system route needs is installed.
system_ready() { sys_python_ok && have_tesseract && have_lib X11 && have_lib Xtst; }

setup_system() {                               # 0 = system route is ready
    if ! system_ready; then
        immutable_os && { say "This looks like SteamOS / an immutable system: using a private copy instead."; return 1; }
        local cmd; cmd="$(system_install_cmd)"
        [ -n "$cmd" ] || { say "Couldn't tell how to install packages here: using a private copy instead."; return 1; }
        say "B for Brahmin Bot needs Python 3 with Tk, the Tesseract text reader and two X11 libraries."
        say "It would run:   $cmd"
        ask "Run it now?" || { say "OK: using a private copy (no system changes) instead."; return 1; }
        # shellcheck disable=SC2086
        $cmd >>"$LOG" 2>&1 || { say "That command didn't work (see $LOG): using a private copy instead."; return 1; }
        system_ready || { say "Still missing something after that: using a private copy instead."; return 1; }
    fi
    say "Creating a private Python environment ($VENV) ..."
    rm -rf "$VENV"
    python3 -m venv "$VENV" >>"$LOG" 2>&1 || { rm -rf "$VENV"; say "Couldn't create the environment (see $LOG)."; return 1; }
    PY="$VENV/bin/python"
    return 0
}

setup_conda() {                                # the private conda-forge copy (micromamba): Python + Tk + Tesseract
    local arch url mm="$RT/micromamba"
    case "$(uname -m)" in x86_64|amd64) arch=linux-64 ;; aarch64|arm64) arch=linux-aarch64 ;; *) die "Unsupported CPU: $(uname -m)" ;; esac
    url="https://micro.mamba.pm/api/micromamba/$arch/latest"
    if [ ! -x "$mm" ]; then
        say "Downloading micromamba (a small package manager, kept in $RT) ..."
        command -v curl >/dev/null 2>&1 || command -v wget >/dev/null 2>&1 || die "Need curl or wget to download the private Python."
        command -v bzip2 >/dev/null 2>&1 || command -v bunzip2 >/dev/null 2>&1 || die "Need bzip2 to unpack micromamba."
        mkdir -p "$RT/dl"
        if command -v curl >/dev/null 2>&1; then curl -fsSL "$url" -o "$RT/dl/mm.tar.bz2" >>"$LOG" 2>&1; else wget -q "$url" -O "$RT/dl/mm.tar.bz2" >>"$LOG" 2>&1; fi \
            || die "Couldn't download micromamba (check the internet connection)."
        tar -xjf "$RT/dl/mm.tar.bz2" -C "$RT/dl" bin/micromamba >>"$LOG" 2>&1 || die "Couldn't unpack micromamba."
        mv "$RT/dl/bin/micromamba" "$mm" && chmod +x "$mm"
        rm -rf "$RT/dl"
    fi
    say "Installing Python 3.12 + Tk + Tesseract from conda-forge (a few minutes, once) ..."
    MAMBA_ROOT_PREFIX="$RT/mamba" "$mm" create -y -q -p "$CENV" -c conda-forge --override-channels python=3.12 tk tesseract >>"$LOG" 2>&1 \
        || die "Couldn't install Python / Tesseract from conda-forge (see $LOG)."
    PY="$CENV/bin/python"
}

use_conda_tesseract() {                        # only when the private copy is the one in use
    if [ "$PY" = "$CENV/bin/python" ] && [ -x "$CENV/bin/tesseract" ]; then
        export BRAHMIN_TESSERACT="$CENV/bin/tesseract"
        export TESSDATA_PREFIX="$CENV/share/tessdata"
    fi
}

install_packages() {                           # requirements-linux.txt into $PY's environment; notes its hash in $MARK
    say "Installing the bot's Python packages (requirements-linux.txt) ..."
    "$PY" -m pip install --disable-pip-version-check -q --upgrade pip >>"$LOG" 2>&1 || true
    "$PY" -m pip install --disable-pip-version-check -q -r "$REQ" >>"$LOG" 2>&1 \
        || die "Couldn't install the Python packages (check the internet connection)."
    # Belt and braces: every Python started from this environment (the Control Panel, the bot, and whatever it starts, e.g.
    # Steam) has PROTON_ENABLE_WAYLAND=0, even if an update later replaces this launcher. Steam's own launch option
    # (steam_option below) is what the game itself obeys when Steam is already running.
    local sp
    sp="$("$PY" -c 'import sysconfig; print(sysconfig.get_paths()["purelib"])' 2>/dev/null)"
    [ -d "$sp" ] && printf 'import os; os.environ["PROTON_ENABLE_WAYLAND"] = "0"\n' >"$sp/brahmin_env.pth"
    rm -f "$sp/john76_env.pth" 2>/dev/null || true          # the same file under the old name
    req_hash >"$MARK"
}

first_run_setup() {                            # Python (system or private), the bot's packages, then a check of both
    step 1/2 "Python, Tk, Tesseract"
    : >>"$LOG"
    PY=""
    if ! setup_system; then
        rm -rf "$VENV"
        setup_conda
    fi
    use_conda_tesseract
    step 2/2 "The bot's packages"
    install_packages
    use_conda_tesseract
    env_ok || die "The packages installed but Python still can't load them (see $LOG)."
    have_tesseract || [ -n "${BRAHMIN_TESSERACT:-}" ] || die "The Tesseract text reader isn't available."
    "$PY" - <<'PYEOF' || die "The X11 libraries (libX11, libXtst) aren't installed. Install them (apt: libx11-6 libxtst6, dnf: libX11 libXtst, pacman: libx11 libxtst) and run ./brahmin.sh again."
import ctypes.util, sys
sys.exit(0 if ctypes.util.find_library("X11") and ctypes.util.find_library("Xtst") else 1)
PYEOF
    say "Setup done."
}

# ---- Steam launch option ----------------------------------------------------------------------------------------------
steam_option() {                               # offer the Wayland launch option once, then only remind
    local rc
    "$PY" "$HERE/launcher/linux_steam_options.py" check; rc=$?
    case $rc in
        0) return 0 ;;
        1) if [ "$STEAM_ONLY" = 1 ] || [ ! -f "$RT/steam_option.asked" ]; then
               echo; "$PY" "$HERE/launcher/linux_steam_options.py" apply
               : >"$RT/steam_option.asked"
           else
               say "Reminder: Fallout 76 isn't set to run as an XWayland window. Set its Steam launch option to"
               say "    PROTON_ENABLE_WAYLAND=0 %command%     (or run ./brahmin.sh --steam-options)"
           fi ;;
        *) [ "$STEAM_ONLY" = 1 ] && "$PY" "$HERE/launcher/linux_steam_options.py" apply ;;
    esac
    return 0
}

# ---- app-menu entry -------------------------------------------------------------------------------------------------------
desktop_entry() {                              # write the app-menu entry; does nothing when it is already right
    local dir="${XDG_DATA_HOME:-$HOME/.local/share}/applications" f icon
    f="$dir/brahmin.desktop"
    rm -f "$dir/john76.desktop" 2>/dev/null || true          # the entry under the old name
    icon="$HERE/src/brand/icon.png"
    [ -f "$icon" ] || icon="utilities-terminal"
    local body
    body="[Desktop Entry]
Type=Application
Name=B for Brahmin Bot
Comment=Fallout 76 event bot and Scrap Bot
Exec=bash \"$HERE/brahmin.sh\"
Path=$HERE
Icon=$icon
Terminal=true
Categories=Game;"
    mkdir -p "$dir" 2>/dev/null || return 0
    [ "$(cat "$f" 2>/dev/null)" = "$body" ] || printf '%s\n' "$body" >"$f" 2>/dev/null || true
}

# ---- go ---------------------------------------------------------------------------------------------------------------------
printf '\n  B FOR BRAHMIN BOT (Linux)\n'

if [ "$FORCE_SETUP" = 1 ] || ! pick_python || [ "$(cat "$MARK" 2>/dev/null)" != "$(req_hash)" ]; then
    if [ "$FORCE_SETUP" = 0 ] && pick_python && "$PY" -c pass >/dev/null 2>&1; then
        # the environment is there but requirements-linux.txt changed (an update): install the new packages, no questions
        use_conda_tesseract
        step 1/1 "New packages for this version"
        : >>"$LOG"
        install_packages
    else
        first_run_setup
    fi
fi
pick_python || die "No Python environment was set up."
use_conda_tesseract
[ "$DOCTOR" = 1 ] && exec "$PY" "$HERE/src/doctor.py"

steam_option
[ "$STEAM_ONLY" = 1 ] && exit 0

if [ -z "${DISPLAY:-}" ]; then
    if [ -n "${WAYLAND_DISPLAY:-}" ]; then
        die "There's no X display (DISPLAY is empty). B for Brahmin Bot and the game both need XWayland: enable it in your desktop's settings, or log in to an X11 session."
    fi
    die "There's no graphical display (DISPLAY is empty). Run brahmin.sh from a desktop session."
fi

[ "${BRAHMIN_PACKAGED:-}" = 1 ] || desktop_entry

printf '\n'
exec "$PY" "$UI" ${ARGS[@]+"${ARGS[@]}"}
