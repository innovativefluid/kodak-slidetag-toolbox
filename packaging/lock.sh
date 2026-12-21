#!/bin/sh
# Rebuilds the locked package lists (exact versions with checksums) after editing the .in files. Needs uv.
set -eu
cd "$(dirname "$0")"
for list in requirements-app requirements; do
    uv pip compile --quiet --universal --generate-hashes --python-version 3.11 --upgrade \
        --custom-compile-command "packaging/lock.sh" "$list.in" -o "$list.txt"
done
