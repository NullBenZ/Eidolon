#!/bin/sh
# User-local, noninteractive. No profile changes or privilege escalation.
set -eu
cd "$(dirname "$0")"
mode=standard
native=
dry=
for arg in "$@"; do
    case "$arg" in
        minimal|standard|full|dev|lsp) mode=$arg ;;
        --non-interactive) ;;
        --arch-bundle) native=$arg ;;
        --dry-run) dry=1 ;;
        *) echo 'Usage: ./install.sh [minimal|standard|full|dev|lsp] [--arch-bundle] [--dry-run] [--non-interactive]' >&2; exit 2 ;;
    esac
done
python=${PYTHON:-python3}
"$python" -c 'import platform,sys,venv; print(platform.system(), platform.machine(),sys.version.split()[0]);sys.exit(0 if sys.version_info >= (3,10) and sys.platform=="linux" else "Need Linux and Python 3.10+ with venv")'
case $mode in
    minimal) spec=. ;;
    lsp) spec='.[lsp]' ;;
    dev) spec='.[dev]' ;;
    *) spec='.[ai,tui]' ;;
esac
base=${XDG_DATA_HOME:-"$HOME/.local/share"}/eidolon
target=$base/venv
bin=$HOME/.local/bin
case "$target" in /*) ;; *) echo "Use an absolute XDG_DATA_HOME"; exit 1;; esac
if [ -e "$target" ] && { [ -L "$target" ] || [ ! -f "$target/.eidolon" ]; }; then
    echo "Refusing unmanaged environment $target" >&2; exit 1
fi
if [ -e "$bin/eidolon" ] || [ -L "$bin/eidolon" ]; then
    [ "$(readlink "$bin/eidolon")" = "$target/bin/eidolon" ] || { echo "Existing $bin/eidolon belongs to another installation" >&2; exit 1; }
fi
echo "$mode installation in $target with $bin/eidolon"
if [ -n "$dry" ]; then exit 0; fi
if [ ! -e "$target" ]; then
    mkdir -p "$base"
    mkdir "$target"
    touch "$target/.eidolon"
fi
if [ ! -x "$target/bin/python" ]; then "$python" -m venv "$target"; fi
export PIP_NO_INPUT=1
stamp=$("$target/bin/python" - "$mode" <<'PYTHON'
from pathlib import Path
import hashlib
import sys
h = hashlib.sha256((str(Path.cwd()) + sys.argv[1] + sys.version).encode())
for path in [Path("pyproject.toml"), Path("README.md"), *sorted(Path("eidolon").rglob("*"))]:
    if path.is_file() and "__pycache__" not in path.parts:
        h.update(str(path).encode())
        h.update(hashlib.sha256(path.read_bytes()).digest())
print(h.hexdigest())
PYTHON
)
if [ -x "$target/bin/eidolon" ] && [ "$(cat "$target/.eidolon")" = "$stamp" ] && "$target/bin/python" -m pip check >/dev/null; then
    echo "Already installed from these sources"
elif [ "$mode" = dev ]; then
    "$target/bin/python" -m pip install -e "$spec"
else
    "$target/bin/python" -m pip install "$spec"
fi
"$target/bin/python" -m pip check
"$target/bin/eidolon" --help >/dev/null
printf '%s\n' "$stamp" > "$target/.eidolon"
mkdir -p "$bin"
if [ ! -L "$bin/eidolon" ]; then ln -s "$target/bin/eidolon" "$bin/eidolon"; fi
"$bin/eidolon" setup --check
case ":$PATH:" in *":$bin:"*) ;; *) echo 'For this shell run  export PATH="$HOME/.local/bin:$PATH"' ;; esac
echo 'Next try  eidolon check PATH  or  eidolon coverage PATH'
if [ "$mode" = full ]; then
    "$bin/eidolon" setup native $native
    "$bin/eidolon" doctor --preview
fi
