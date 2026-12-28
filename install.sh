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
base=${XDG_DATA_HOME:-"$HOME/.local/share"}/subaru
target=$base/venv
bin=$HOME/.local/bin
case "$target" in /*) ;; *) echo "Use an absolute XDG_DATA_HOME"; exit 1;; esac
if [ -e "$target" ] && { [ -L "$target" ] || [ ! -f "$target/.subaru" ]; }; then
    echo "Refusing unmanaged environment $target" >&2; exit 1
fi
if [ -e "$bin/subaru" ] || [ -L "$bin/subaru" ]; then
    [ "$(readlink "$bin/subaru")" = "$target/bin/subaru" ] || { echo "Existing $bin/subaru belongs to another installation" >&2; exit 1; }
fi
echo "$mode installation in $target with $bin/subaru"
if [ -n "$dry" ]; then exit 0; fi
if [ ! -e "$target" ]; then
    mkdir -p "$base"
    mkdir "$target"
    touch "$target/.subaru"
fi
if [ ! -x "$target/bin/python" ]; then "$python" -m venv "$target"; fi
export PIP_NO_INPUT=1
stamp=$("$target/bin/python" - "$mode" <<'PYTHON'
from pathlib import Path
import hashlib
import sys
h = hashlib.sha256((str(Path.cwd()) + sys.argv[1] + sys.version).encode())
for path in [Path("pyproject.toml"), Path("README.md"), *sorted(Path("subaru").rglob("*"))]:
    if path.is_file() and "__pycache__" not in path.parts:
        h.update(str(path).encode())
        h.update(hashlib.sha256(path.read_bytes()).digest())
print(h.hexdigest())
PYTHON
)
if [ -x "$target/bin/subaru" ] && [ "$(cat "$target/.subaru")" = "$stamp" ] && "$target/bin/python" -m pip check >/dev/null; then
    echo "Already installed from these sources"
elif [ "$mode" = dev ]; then
    "$target/bin/python" -m pip install -e "$spec"
else
    "$target/bin/python" -m pip install "$spec"
fi
"$target/bin/python" -m pip check
"$target/bin/subaru" --help >/dev/null
printf '%s\n' "$stamp" > "$target/.subaru"
mkdir -p "$bin"
if [ ! -L "$bin/subaru" ]; then ln -s "$target/bin/subaru" "$bin/subaru"; fi
"$bin/subaru" setup --check
case ":$PATH:" in *":$bin:"*) ;; *) echo 'For this shell run  export PATH="$HOME/.local/bin:$PATH"' ;; esac
echo 'Next try  subaru check PATH  or  subaru coverage PATH'
if [ "$mode" = full ]; then
    "$bin/subaru" setup native $native
    "$bin/subaru" doctor --preview
fi
# Leave an existing installation (including its detached watchdog) untouched.
if [ ! -e "$bin/eidolon" ] && [ ! -L "$bin/eidolon" ]; then
    ln -s "$target/bin/subaru" "$bin/eidolon"
fi
