"""Private supervisor, executed by the system Python inside bubblewrap only."""

import atexit
import json
import os
import resource
import select
import socket
import struct
import subprocess
import sys
import time
from pathlib import Path

RUN = Path("/tmp/run")


def verify(path, pid, request=None):
    with socket.socket(socket.AF_UNIX) as conn:
        conn.settimeout(1)
        conn.connect(str(path))
        peer = struct.unpack(
            "3i", conn.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12)
        )
        if peer[:2] != (pid, os.getuid()):
            raise RuntimeError("Unexpected compositor socket owner")
        if request:
            # Send on the exact socket whose peer we checked. No instance lookup.
            conn.sendall(request)
            with conn.makefile("rb") as reply:
                return reply.read(2 << 20)


def wait(check, processes):
    while True:
        for child in processes:
            if child.poll() is not None:
                raise RuntimeError(f"{child.args[0]} exited ({child.returncode})")
        result = check()
        if result:
            return result
        time.sleep(0.015)


def identity(pid):
    sockets = [f for f in RUN.glob("wayland-*") if f.is_socket()]
    controls = list((RUN / "hypr").glob("*/.socket.sock"))
    if len(sockets) > 1 or len(controls) > 1:
        raise RuntimeError("Ambiguous compositor identity")
    if sockets and controls:
        for path in (sockets[0], controls[0]):
            verify(path, pid)
        return sockets[0], controls[0]


def query_geometry(rows):
    return sorted(
        tuple(m[k] for k in ("name", "width", "height", "x", "y", "scale", "transform"))
        for m in rows
    )


def main(width, height, scale, transform, device, live=False):
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    resource.setrlimit(resource.RLIMIT_FSIZE, (32 << 20, 32 << 20))
    RUN.mkdir(mode=0o700)
    children = []

    def launch(cmd, **kwargs):
        p = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, **kwargs)
        children.append(p)
        return p

    spec = Path("/input/layout.json")
    layout = (
        json.loads(spec.read_text())
        if spec.exists()
        else [[int(width), int(height), float(scale), int(transform), 0, 0]]
    )
    argv = ["/host/host", *(str(d) for row in layout for d in row[:2])]
    if any(Path("/host", name + "-build.json").is_file() for name in ("subaru", "eidolon")):
        argv.append(device)
    host = launch(argv, env=dict(os.environ, LD_LIBRARY_PATH="/host"))

    @atexit.register
    def shutdown_host():
        # Give the host time to release Wayland resources before namespace exit.
        host.terminate()
        try:
            host.wait(timeout=0.2)
        except subprocess.TimeoutExpired:
            host.kill()
            host.wait()

    wait((RUN / "parent").is_socket, children)
    verify(RUN / "parent", host.pid)
    hypr = launch(
        ["Hyprland", "-c", "/input/config.lua"],
        env=dict(os.environ, WAYLAND_DISPLAY="parent"),
    )
    wl, ipc = wait(lambda: identity(hypr.pid), children)
    sig = ipc.parent.name
    env = dict(os.environ, WAYLAND_DISPLAY=wl.name, HYPRLAND_INSTANCE_SIGNATURE=sig)

    def query(key):
        return json.loads(verify(ipc, hypr.pid, b"j/" + key.encode()))

    outputs = wait(lambda: query("monitors"), children)
    for i in range(2, len(layout) + 1):
        request = f"/output create wayland WAYLAND-{i}".encode()
        if verify(ipc, hypr.pid, request).strip() != b"ok":
            raise RuntimeError("Private Wayland backend rejected additional output")
        outputs = wait(
            lambda i=i: rows if len(rows := query("monitors")) == i else None, children
        )
    outputs.sort(key=lambda m: m["name"])
    if len(outputs) != len(layout):
        raise RuntimeError("Unexpected output count")
    for i, (m, (w, h, k, t, x, y)) in enumerate(zip(outputs, layout), 1):
        if (
            m["name"] != f"WAYLAND-{i}"
            or (m["width"], m["height"], m["transform"], m["x"], m["y"])
            != (w, h, t, x, y)
            or abs(m["scale"] - k) > 0.001
        ):
            raise RuntimeError("Private output identity or geometry mismatch")
    m = outputs[0]
    errors = list(filter(None, query("configerrors")))
    if errors:
        raise RuntimeError("Generated config rejected: " + errors[0][:220])
    clients = launch(
        ["python3", "-I", "/input/_clients.py"], env=env, stdin=subprocess.PIPE
    )
    wait(lambda: "subaru" in str(query("layers")), children)

    def mapped():
        return [c for c in query("clients") if c["mapped"] and c["pid"] == clients.pid]

    for i in range(3):
        clients.stdin.write(f"{i}\n".encode())
        clients.stdin.flush()
        wait(lambda i=i: len(mapped()) == i + 1, children)

    if Path("/input/record").exists():
        start = time.monotonic()
        for _ in range(8):
            verify(wl, hypr.pid)
            frame = subprocess.check_output(
                ["grim", "-l", "1", "-s", str(float(scale) / 2), "-o", m["name"], "-"],
                env=env,
                timeout=3,
            )
            sys.stdout.buffer.write(
                struct.pack("!Id", len(frame), time.monotonic() - start)
            )
            sys.stdout.buffer.write(frame)
            time.sleep(0.035)
        sys.stdout.buffer.flush()
        return

    def geometry():
        return sorted((c["title"], c["at"], c["size"]) for c in mapped())

    if Path("/input/fullscreen").exists():
        clients.stdin.write(b"fullscreen\n")
        clients.stdin.flush()
        wait(lambda: query("activewindow").get("fullscreen"), children)
    deaths = [os.pidfd_open(p.pid) for p in children] if live else []
    first = True
    while True:
        started = time.monotonic()
        if not first:
            if identity(hypr.pid) != (wl, ipc):
                raise RuntimeError("Lost private compositor")
            if verify(ipc, hypr.pid, b"/reload").strip() != b"ok":
                raise RuntimeError("Child reload rejected")
        updated = time.monotonic()
        previous = geometry()
        for _ in range(12):
            # Give GTK time to paint after mapping. For updates compare
            # geometry across two 16 ms host frame intervals.
            time.sleep(0.12 if first else 0.035)
            current = geometry()
            if (
                len(current) == 3
                and current == previous
                and query("activewindow").get("title") == "Files"
            ):
                break
            previous = current
        else:
            raise RuntimeError("Window placement or focus did not stabilize")
        if any(query("configerrors")):
            raise RuntimeError("Child rejected visual update")
        if len({c["monitor"] for c in mapped()}) != len(layout):
            raise RuntimeError("Sample windows did not span all virtual outputs")
        if query_geometry(query("monitors")) != query_geometry(outputs):
            raise RuntimeError("Private outputs changed")
        verify(wl, hypr.pid)
        ready = time.monotonic()
        image = subprocess.check_output(
            ["grim", "-l", "1", "-s", scale, "-o", m["name"], "-"]
            if len(layout) == 1
            else ["grim", "-l", "1", "-s", "1", "-"],
            env=env,
            timeout=4,
        )
        if live:
            info = json.dumps(
                [
                    sig,
                    hypr.pid,
                    len(image),
                    updated - started,
                    ready - updated,
                    time.monotonic() - ready,
                ]
            ).encode()
            sys.stdout.buffer.write(struct.pack("!I", len(info)) + info)
        sys.stdout.buffer.write(image)
        sys.stdout.buffer.flush()
        if not live:
            return
        # Sleep until a request, parent EOF or the death of a scene process.
        readers, _, _ = select.select([sys.stdin, *deaths], [], [])
        if readers != [sys.stdin] or os.read(0, 1) != b"+":
            return
        first = False


if __name__ == "__main__":
    if (
        os.environ.get("XDG_RUNTIME_DIR") != "/tmp/run"
        or not Path("/host/host").is_file()
    ):
        raise SystemExit("Requires the private Subaru sandbox")
    main(*sys.argv[1:])
