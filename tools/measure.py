"""Small Linux benchmark. Run from an editable development checkout."""

import os
import pty
import select
import statistics
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from eidolon.adapters.hyprland.loader import load_config
from eidolon.analysis import analyze

LUA = """hl.config({general={border_size=2}})
hl.on("start",function() hl.exec_cmd("true") end)
for i=1,20 do hl.bind("SUPER + "..i, function() return i end) end
"""


def measure(label, action, n=30):
    samples = []
    for _ in range(n):
        start = time.perf_counter()
        action()
        samples.append(1000 * (time.perf_counter() - start))
    print(
        f"{label:24}  median {statistics.median(samples):7.2f}  p95 {sorted(samples)[int(n * 0.95)]:7.2f} ms"
    )


def terminal():
    samples = []
    for i in range(6):
        master, slave = pty.openpty()
        start = time.perf_counter()
        proc = subprocess.Popen(
            [sys.executable, "-m", "eidolon.cli", "tui"],
            stdin=slave,
            stdout=slave,
            stderr=slave,
        )
        os.close(slave)
        try:
            data = b""
            while b"/watch" not in data:
                if len(data) > 100000 or not select.select([master], [], [], 5)[0]:
                    raise TimeoutError("No home menu")
                data += os.read(master, 65536)
            samples.append(1000 * (time.perf_counter() - start))
            if not i:
                folder = Path("/proc") / str(proc.pid)

                def ticks(folder=folder):
                    return sum(map(int, (folder / "stat").read_text().split()[13:15]))

                time.sleep(0.5)
                initial = ticks()
                time.sleep(2)
                rss = (
                    int((folder / "statm").read_text().split()[1])
                    * os.sysconf("SC_PAGE_SIZE")
                    // 1024
                )
                print(
                    "Idle over 2s",
                    ticks() - initial,
                    "CPU ticks,",
                    rss,
                    "KiB RSS,",
                    len(list((folder / "fd").iterdir())),
                    "FDs",
                )
        finally:
            proc.terminate()
            os.close(master)
            try:
                proc.wait(timeout=2)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()
    print(
        f"TUI home                  median {statistics.median(samples):7.2f}  p95 {max(samples):7.2f} ms"
    )


def main():
    with tempfile.TemporaryDirectory() as folder:
        os.environ.update(
            HOME=folder,
            XDG_STATE_HOME=folder,
            XDG_CONFIG_HOME=folder,
            TERM="xterm-256color",
            COLUMNS="105",
            LINES="35",
        )
        os.environ.pop("HYPRLAND_INSTANCE_SIGNATURE", None)
        lua = Path(folder) / "hyprland.lua"
        lua.write_text(LUA)
        conf = Path("tests/fixtures/desktop.conf").absolute()
        for path in [lua, conf]:
            print(path.name, analyze(path).coverage["totals"])
            measure("parse", lambda path=path: load_config(path))
            measure("analysis", lambda path=path: analyze(path))
        for args in [["--help"], ["check", str(conf), "--json"]]:
            measure(
                args[0],
                lambda args=args: subprocess.run(
                    [sys.executable, "-m", "eidolon.cli", *args],
                    stdout=subprocess.DEVNULL,
                    check=True,
                ),
                10,
            )
        terminal()


if __name__ == "__main__":
    main()
