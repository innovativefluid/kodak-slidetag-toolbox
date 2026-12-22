#!/bin/sh
# Removes everything install.sh put in your home folder. System packages are left alone.
set -eu
DATA="${XDG_DATA_HOME:-$HOME/.local/share}"
rm -rf "$DATA/slidetag-toolbox"
rm -f "$HOME/.local/bin/slidetag" "$DATA/applications/slidetag-toolbox.desktop" \
      "$DATA/icons/hicolor/scalable/apps/slidetag-toolbox.svg"
echo "SlideTag Toolbox removed."
ALBUM="${XDG_STATE_HOME:-$HOME/.local/state}/slidetag-toolbox"
if [ -d "$ALBUM" ]; then
    echo "What it remembered (your tag and copies of its pictures) is still in $ALBUM. Delete that folder if you don't need it."
fi
