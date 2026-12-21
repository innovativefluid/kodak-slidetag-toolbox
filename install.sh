#!/bin/sh
# Linux: install SlideTag Toolbox from this source folder, for the current user only.
# App in ~/.local/share/slidetag-toolbox, command in ~/.local/bin, plus a launcher entry.
# Asks for sudo only if system packages (Python, Tk, BlueZ) are missing.
set -eu
umask 022

if [ "$(id -u)" = "0" ]; then
    echo "Run this as your normal user, not as root." >&2
    exit 1
fi

SRC="$(cd "$(dirname "$0")" && pwd)"
PY="${PYTHON:-python3}"
DATA="${XDG_DATA_HOME:-$HOME/.local/share}"
PREFIX="$DATA/slidetag-toolbox"
BIN="$HOME/.local/bin"

say() { printf '\033[1m==>\033[0m %s\n' "$*"; }

# ----- system packages -----
missing=""
if command -v "$PY" >/dev/null 2>&1; then
    "$PY" -c 'import sys; sys.exit(sys.version_info < (3, 10))' || { echo "Python 3.10 or newer is needed." >&2; exit 1; }
    "$PY" -c 'import tkinter' 2>/dev/null || missing="$missing tk"
    "$PY" -c 'import venv, ensurepip' 2>/dev/null || missing="$missing venv"
else
    missing="$missing python"
fi
command -v bluetoothctl >/dev/null 2>&1 || missing="$missing bluez"

if [ -n "$missing" ]; then
    pkgs=""
    for m in $missing; do
        if command -v pacman >/dev/null 2>&1; then
            case $m in python) p="python" ;; tk) p="tk" ;; venv) p="python" ;; bluez) p="bluez bluez-utils" ;; esac
        elif command -v apt-get >/dev/null 2>&1; then
            case $m in python) p="python3" ;; tk) p="python3-tk" ;; venv) p="python3-venv" ;; bluez) p="bluez" ;; esac
        elif command -v dnf >/dev/null 2>&1; then
            case $m in python) p="python3" ;; tk) p="python3-tkinter" ;; venv) p="python3" ;; bluez) p="bluez" ;; esac
        elif command -v zypper >/dev/null 2>&1; then
            case $m in python) p="python3" ;; tk) p="python3-tk" ;; venv) p="python3" ;; bluez) p="bluez" ;; esac
        else
            echo "Missing:$missing. Install Python 3 with Tk, venv and BlueZ with your package manager, then run this again." >&2
            exit 1
        fi
        pkgs="$pkgs $p"
    done
    say "Installing system packages:$pkgs"
    # shellcheck disable=SC2086  # the list is built above from fixed names
    if command -v pacman >/dev/null 2>&1; then sudo pacman -S --needed $pkgs
    elif command -v apt-get >/dev/null 2>&1; then sudo apt-get install -y $pkgs
    elif command -v dnf >/dev/null 2>&1; then sudo dnf install -y $pkgs
    else sudo zypper install -y $pkgs
    fi
fi

# ----- the app, in its own environment -----
say "Installing SlideTag Toolbox into $PREFIX"
mkdir -p "$PREFIX" "$BIN" "$DATA/applications" "$DATA/icons/hicolor/scalable/apps"
"$PY" -m venv --clear "$PREFIX/venv"
VPY="$PREFIX/venv/bin/python"
if "$VPY" -c 'import sys; sys.exit(sys.version_info < (3, 11))'; then
    # exact versions with checksums, the same ones the releases are built from
    "$VPY" -m pip install --quiet --require-hashes -r "$SRC/packaging/requirements-app.txt"
    "$VPY" -m pip install --quiet --no-deps --no-build-isolation "$SRC"
else
    "$VPY" -m pip install --quiet "$SRC"
fi
"$PREFIX/venv/bin/slidetag" --self-test --no-window >/dev/null
ln -sf "$PREFIX/venv/bin/slidetag" "$BIN/slidetag"

# ----- launcher entry -----
cp "$SRC/packaging/linux/slidetag-toolbox.svg" "$DATA/icons/hicolor/scalable/apps/slidetag-toolbox.svg"
cat > "$DATA/applications/slidetag-toolbox.desktop" <<DESKTOP
[Desktop Entry]
Type=Application
Name=SlideTag Toolbox
Comment=Send photos, QR codes and name tags to a KODAK SlideTag over Bluetooth
Exec="$PREFIX/venv/bin/slidetag"
Icon=slidetag-toolbox
Terminal=false
Categories=Graphics;Photography;Utility;
StartupWMClass=Slidetag-toolbox
DESKTOP
command -v update-desktop-database >/dev/null 2>&1 && update-desktop-database "$DATA/applications" >/dev/null 2>&1 || true
command -v gtk-update-icon-cache >/dev/null 2>&1 && gtk-update-icon-cache -q -t "$DATA/icons/hicolor" >/dev/null 2>&1 || true

say "Done. Open SlideTag Toolbox from your app launcher, or run: slidetag"
case ":$PATH:" in *":$BIN:"*) ;; *) echo "    Note: $BIN is not on your PATH. Until it is, run $BIN/slidetag" ;; esac
if command -v systemctl >/dev/null 2>&1 && ! systemctl is-active --quiet bluetooth 2>/dev/null; then
    echo "    Note: Bluetooth is not running. Start it with: sudo systemctl enable --now bluetooth"
fi
