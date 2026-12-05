#!/bin/sh
# Removes everything install.sh put in your home folder. System packages are left alone.
set -eu
DATA="${XDG_DATA_HOME:-$HOME/.local/share}"
rm -rf "$DATA/slidetag-toolbox"
rm -f "$HOME/.local/bin/slidetag" "$DATA/applications/slidetag-toolbox.desktop" \
      "$DATA/icons/hicolor/scalable/apps/slidetag-toolbox.svg"
echo "SlideTag Toolbox removed."
