"""Offline Linux benchmarks (Python 3.11+). Run with the Python of a standard installation."""

import math
import os
import pty
import select
import statistics
import subprocess
import sys
import tempfile
import termios
import time
from pathlib import Path

FIXTURE = Path(__file__).resolve().parents[1] / "tests/fixtures/desktop.conf"


def report(label, values):
    ordered = sorted(values)
    p95 = ordered[math.ceil(len(values) * 0.95) - 1]
    print(
        label,
        len(values),
        *(
            round(x, 3)
            for x in (ordered[0], statistics.median(values), p95, ordered[-1])
        ),
        flush=True,
    )


def startup(name, args, samples=20):
    first, ready, peak = [], [], []
    for _ in range(samples):
        terminal = name == "tui"
        if terminal:
            master, slave = pty.openpty()
            termios.tcsetwinsize(slave, (36, 110))
        start = time.monotonic()
        with subprocess.Popen(
            [sys.executable, "-m", "eidolon.cli", *args],
            stdin=slave if terminal else subprocess.DEVNULL,
            stdout=slave if terminal else subprocess.PIPE,
            stderr=slave if terminal else None,
        ) as child:
            try:
                fd = master if terminal else child.stdout.fileno()
                if terminal:
                    os.close(slave)
                output = b""
                while True:
                    if not select.select([fd], [], [], 10)[0]:
                        raise TimeoutError(name)
                    chunk = os.read(fd, 65536)
                    if not chunk:
                        break
                    if not output:
                        first.append((time.monotonic() - start) * 1000)
                    output += chunk
                    if terminal and b"Enter Select" in output:
                        ready.append((time.monotonic() - start) * 1000)
                        time.sleep(0.12)
                        os.write(master, b"\x04")
                        break
                _, status, usage = os.wait4(child.pid, 0)
                child.returncode = os.waitstatus_to_exitcode(status)
                if status or not output:
                    raise RuntimeError(f"{name} failed with status {status}")
                if not terminal:
                    ready.append((time.monotonic() - start) * 1000)
                peak.append(usage.ru_maxrss / 1024)
            finally:
                if child.returncode is None:
                    child.kill()
                if terminal:
                    os.close(master)
    report(name + " first ms", first)
    report(name + " ready/exit ms", ready)
    report(name + " peak MiB", peak)


def analyze(name, path):
    from eidolon.adapters.hyprland import schema
    from eidolon.adapters.hyprland.loader import load_config
    from eidolon.tui.session import Analysis

    load, full = [], []
    for _ in range(21):
        start = time.perf_counter_ns()
        config = load_config(path, path)
        parsed = time.perf_counter_ns()
        schema.attach(config)
        result = Analysis(config, None)
        # Include both optional indexes to measure equal work across releases.
        _ = result.index, result.coverage
        full.append((time.perf_counter_ns() - start) / 1e6)
        load.append((parsed - start) / 1e6)
        del config, result
    print(name, "first load/full ms", load[0], full[0])
    report(name + " load ms", load[1:])
    report(name + " full ms", full[1:])


def benchmark(folder):
    os.chdir(folder)
    for key in (
        "HOME",
        "XDG_RUNTIME_DIR",
        "XDG_CONFIG_HOME",
        "XDG_CACHE_HOME",
        "XDG_DATA_HOME",
        "XDG_STATE_HOME",
    ):
        os.environ[key] = str(folder)
    for key in (
        "WAYLAND_DISPLAY",
        "DISPLAY",
        "HYPRLAND_INSTANCE_SIGNATURE",
        "KITTY_WINDOW_ID",
    ):
        os.environ.pop(key, None)
    os.environ["TERM"] = "xterm-256color"
    print("operation, samples, min, median, p95, max")
    startup("help", ["--help"])
    startup("json", ["check", FIXTURE, "--json"])
    startup("text", ["check", FIXTURE, "--no-color"])
    startup("tui", ["tui", FIXTURE])
    startup(
        "simulation", ["preview", FIXTURE, "--backend", "simulated", "--no-open"], 8
    )
    path = folder / "hyprland.lua"
    path.write_text(
        "hl.config({general={gaps_in=5,gaps_out=15,border_size=2}, decoration={rounding=10}})\n"
        'hl.bind("SUPER + T",hl.dsp.exec_cmd("kitty"))\n'
    )
    analyze("Lua", path)
    analyze("Hyprlang", FIXTURE)
    path = path.with_suffix(".conf")
    for count in (1, 10, 50, 100):
        for i in range(1, count):
            (folder / f"{i}.conf").write_text(f"$v{i}=1\n")
        path.write_text(
            "$v0=1\n" + "".join(f"source={i}.conf\n" for i in range(1, count))
        )
        analyze(f"{count} files", path)
    path.write_text("".join(f"bind=SUPER,F{i},exec,kitty\n" for i in range(1000)))
    analyze("1000 binds", path)
    path.write_text("".join(f"$var{i}={i}\n" for i in range(10000)))
    analyze("10000 variables", path)


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as tmp:
        benchmark(Path(tmp))
