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
        time.sleep(0.04)


def identity(pid):
    sockets = [f for f in RUN.glob("wayland-*") if f.is_socket()]
    controls = list((RUN / "hypr").glob("*/.socket.sock"))
    if len(sockets) > 1 or len(controls) > 1:
        raise RuntimeError("Ambiguous compositor identity")
    if sockets and controls:
        for path in (sockets[0], controls[0]):
            verify(path, pid)
        return sockets[0], controls[0]


def main(width, height, scale, transform, device, live=False):
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    resource.setrlimit(resource.RLIMIT_FSIZE, (32 << 20, 32 << 20))
    RUN.mkdir(mode=0o700)
    children = []

    def launch(cmd, **kwargs):
        p = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, **kwargs)
        children.append(p)
        return p

    argv = ["/host/host", width, height]
    if Path("/host/eidolon-build.json").is_file():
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
    if len(outputs) != 1 or not outputs[0]["name"].startswith("WAYLAND-"):
        raise RuntimeError("Expected one virtual Wayland output")
    m = outputs[0]
    if (m["width"], m["height"]) != (int(width), int(height)) or abs(
        m["scale"] - float(scale)
    ) > 0.001:
        raise RuntimeError(
            f"Virtual output negotiated {m['width']}x{m['height']} at {m['scale']}"
        )
    if m["transform"] != int(transform):
        raise RuntimeError("Output transform rejected")
    errors = list(filter(None, query("configerrors")))
    if errors:
        raise RuntimeError("Generated config rejected: " + errors[0][:220])
    clients = launch(
        ["python3", "-I", "/input/_clients.py"], env=env, stdin=subprocess.PIPE
    )
    wait(lambda: "eidolon" in str(query("layers")), children)

    def mapped():
        return [c for c in query("clients") if c["mapped"] and c["pid"] == clients.pid]

    for i in range(3):
        clients.stdin.write(f"{i}\n".encode())
        clients.stdin.flush()
        wait(lambda i=i: len(mapped()) == i + 1, children)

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
            time.sleep(0.12 if first else 0.065)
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
        verify(wl, hypr.pid)
        ready = time.monotonic()
        image = subprocess.check_output(
            ["grim", "-l", "1", "-s", scale, "-o", m["name"], "-"], env=env, timeout=4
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
        raise SystemExit("Requires the private Eidolon sandbox")
    main(*sys.argv[1:])
