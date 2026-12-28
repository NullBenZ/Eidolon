"""Offline comparisons and scoped Kitty image placements."""

import base64
import html
import os
import secrets
import shutil
import subprocess
import sys
from pathlib import Path


def kitty():
    return bool(
        sys.stdout.isatty()
        and sys.stdin.isatty()
        and sys.stderr.isatty()
        and os.getenv("TERM") == "xterm-kitty"
        and os.getenv("KITTY_WINDOW_ID")
        and not any(
            os.getenv(k)
            for k in ("SSH_TTY", "SSH_CONNECTION", "SSH_CLIENT", "TMUX", "STY")
        )
        and shutil.which("kitten")
    )


def thumbnails(output, pair=None):
    # Let icat place images in normal terminal flow. Avoid absolute coordinates
    # which overwrite scrollback or prompts on short terminals.
    return inline(
        list(pair) if pair and shutil.get_terminal_size().columns < 100 else output
    )


def inline(output):
    if not kitty():
        return
    ident = secrets.randbelow(2**31 - 1) + 1
    ids = []
    try:
        subprocess.run(
            ["kitten", "icat", "--detect-support", "--detection-timeout=1"],
            timeout=2,
            check=True,
            stderr=subprocess.DEVNULL,
        )
        for i, path in enumerate(output if isinstance(output, list) else [output]):
            ids.append(ident + i)
            subprocess.run(
                [
                    "kitten",
                    "icat",
                    "--stdin=no",
                    "--transfer-mode=stream",
                    f"--image-id={ident + i}",
                    str(path),
                ],
                check=True,
                timeout=6,
            )
        return ids
    except (OSError, subprocess.SubprocessError):
        clear(ids)
    except BaseException:
        clear(ids)
        raise


def clear(ids):
    for ident in (ids or []) if kitty() else []:
        sys.stdout.write(f"\033_Ga=d,d=I,i={ident},q=2\033\\")
        sys.stdout.flush()


def open_viewer(path):
    subprocess.run(["xdg-open", str(path)], check=True, timeout=10)


def page(before, after, pair, title, details, mode):
    def data(path):
        return "data:image/png;base64," + base64.b64encode(path.read_bytes()).decode()

    return (
        Path(__file__)
        .with_name("viewer.html")
        .read_text()
        .replace("@BEFORE@", data(before))
        .replace("@AFTER@", data(after))
        .replace("@PAIR@", data(pair))
        .replace("@MODE@", html.escape(mode, quote=True))
        .replace("@TITLE@", html.escape(title))
        .replace("@DETAILS@", html.escape(details))
    )
