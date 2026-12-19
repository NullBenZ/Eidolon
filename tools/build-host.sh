#!/bin/sh
# Optional. Run from a checkout, targeting a project virtual environment.
set -eu
cd "$(dirname "$0")/.."
venv="${VIRTUAL_ENV:-$PWD/.venv}"
test -f "$venv/pyvenv.cfg" || { echo 'Activate a virtual environment first.' >&2; exit 1; }
dest="$venv/libexec/eidolon"
mkdir -p "$dest"
tmp=$(mktemp -d)
trap 'rm -f "$tmp/xdg-shell-protocol.h"; rmdir "$tmp"' EXIT
wayland-scanner server-header "$(pkg-config --variable=pkgdatadir wayland-protocols)/stable/xdg-shell/xdg-shell.xml" "$tmp/xdg-shell-protocol.h"
if [ "$#" -eq 1 ]; then
    # Optional private prefix extracted from verified Arch packages.
    lib="$1/lib"
    cc -O2 -Wall eidolon/host.c -I"$tmp" -I"$1/include/wlroots-0.20" \
        $(pkg-config --cflags pixman-1 libdrm) -L"$lib" -Wl,-rpath-link,"$lib" \
        -lwlroots-0.20 -lwayland-server -o "$dest/host"
    cp -L "$lib/libwlroots-0.20.so" "$lib/libliftoff.so.0" "$dest/"
else
    flags=$(pkg-config --cflags --libs wlroots-0.20 wayland-server)
    cc -O2 -Wall eidolon/host.c -I"$tmp" $flags -o "$dest/host"
fi
