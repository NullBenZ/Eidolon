import io
import os
import socket
import subprocess
from pathlib import Path

import pytest
from PIL import Image

from eidolon import _sandbox, nested, preview, viewer, visual
from eidolon.adapters.hyprland import parse_config
from eidolon.adapters.hyprland.geometry import screen
from eidolon.settings import Preview

SAMPLE = screen("A", "960x600", "0x0", "1")


def test_no_live_resources(monkeypatch, tmp_path):
    monkeypatch.setenv("WAYLAND_DISPLAY", "private-desktop")
    monkeypatch.setenv("HYPRLAND_INSTANCE_SIGNATURE", "real")
    args = nested.command(tmp_path, SAMPLE, "/dev/dri/renderD129")
    assert "--unshare-all" in args and "--clearenv" in args
    assert not {
        "private-desktop",
        "real",
        "/run",
        "/dev/dri/card1",
        "/dev/input",
        str(Path.home()),
    } & set(args)
    assert args[args.index("--dev-bind") + 1] == "/dev/dri/renderD129"
    assert "--die-with-parent" in args


def test_identity_and_ambiguity(tmp_path, monkeypatch):
    monkeypatch.setattr(_sandbox, "RUN", tmp_path)
    folder = tmp_path / "hypr" / "child"
    folder.mkdir(parents=True)
    with (
        socket.socket(socket.AF_UNIX) as ipc,
        socket.socket(socket.AF_UNIX) as wl,
        socket.socket(socket.AF_UNIX) as other,
    ):
        for s, f in [(ipc, folder / ".socket.sock"), (wl, tmp_path / "wayland-1")]:
            try:
                s.bind(str(f))
            except PermissionError:
                pytest.skip("Unix socket binding disabled in this environment")
            s.listen()
        assert _sandbox.identity(os.getpid()) == (
            tmp_path / "wayland-1",
            folder / ".socket.sock",
        )
        with pytest.raises(RuntimeError, match="owner"):
            _sandbox.identity(os.getpid() + 1)
        other.bind(str(tmp_path / "wayland-2"))
        with pytest.raises(RuntimeError, match="Ambiguous"):
            _sandbox.identity(os.getpid())


def test_executables_never_reach_compositor():
    settings = {
        "exec": "bad",
        "source": "private",
        "plugin": "secret",
        "misc.startup": "payload",
        "general.gaps_in": "5",
        "general.col.active_border": "rgb(123456) rgba(ffffff00) 30deg",
    }
    text = visual.config(
        settings,
        SAMPLE,
        ["match:title Files, rounding 6", "match:title Files, exec bad"],
    )
    assert not any(s in text for s in ("bad", "secret", "private", "payload", "exec"))
    assert "gaps_in=5" in text and "angle=30" in text and "rounding=6" in text


@pytest.mark.parametrize(
    ("key", "value"),
    [
        ("general.layout", 'master"); os.execute("x")'),
        ("general.border_size", "1\nexec=bad"),
        ("decoration.active_opacity", "NaN"),
        ("decoration.blur.enabled", "1,exec"),
        ("general.gaps_in", "100000"),
        ("decoration.blur.passes", "8"),
    ],
)
def test_visual_rejection(key, value):
    with pytest.raises(ValueError):
        visual.config({key: value}, SAMPLE)


@pytest.mark.parametrize(
    ("res", "scale"),
    [
        ("11920x1080@1144", "1"),
        ("0x0", "1"),
        ("3840x3840", "1"),
        ("1280x800", "Infinity"),
        ("1920x1080", "-1"),
        ("1280x800", "NaN"),
        ("1280x800@1144", "1"),
    ],
)
def test_resource_bounds(monkeypatch, res, scale):
    monkeypatch.setattr(
        preview, "background_image", lambda *_: pytest.fail("allocated")
    )
    with pytest.raises(ValueError):
        preview.display(
            parse_config(f"monitor=A,{res},0x0,{scale}"),
            None,
            None,
            None,
            Preview(),
            [],
        )


def test_nonvisual():
    a = parse_config("monitor=A,1280x800@60,0x0,1")
    b = parse_config(
        "monitor=A,1280x800@120,0x0,1.0\nexec=hello\nbind=SUPER,T,exec,kitty"
    )
    keys, reasons = preview.changes(b, a)
    assert not keys and "refresh rate (static image)" in reasons


def test_rotation():
    (item,) = preview.screens(parse_config("monitor=A,1280x800,0x0,1,transform,1"), [])
    assert (item.width, item.height) == (800, 1280)


def test_fallback(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(nested, "missing", lambda: "missing host")
    cfg = parse_config("monitor=A,960x600,0x0,1")
    out = tmp_path / "preview.png"
    with pytest.raises(ValueError, match="missing host"):
        preview.display(cfg, None, out, None, Preview(backend="nested"), [])
    assert not out.exists()
    preview.display(cfg, None, out, None, Preview(), [])
    assert "missing host" in capsys.readouterr().out
    assert "SIMULATED" in Image.open(out).info["Description"]


def test_backend_prefers_nested(tmp_path, monkeypatch):
    monkeypatch.setattr(nested, "render", lambda *a, **kw: Image.new("RGB", (960, 600)))
    out = tmp_path / "preview.png"
    preview.display(
        parse_config("monitor=A,960x600,0x0,1"), None, out, None, Preview(), []
    )
    assert "COMPOSITOR RENDERED" in Image.open(out).info["Description"]


def test_timeout_and_startup():
    with pytest.raises(TimeoutError):
        nested.execute(["/usr/bin/sleep", "4"], 0.03)
    with pytest.raises(RuntimeError):
        nested.execute(["/usr/bin/false"], 1)
    with pytest.raises(OSError):
        nested.execute(["/nonexistent/bwrap"], 1)


def test_interruption(monkeypatch):
    real = subprocess.Popen.communicate
    procs = []

    def interrupt(proc, *args, **kwargs):
        procs.append(proc)
        raise KeyboardInterrupt

    monkeypatch.setattr(subprocess.Popen, "communicate", interrupt)
    with pytest.raises(KeyboardInterrupt):
        nested.execute(["/usr/bin/sleep", "10"], 2)
    monkeypatch.setattr(subprocess.Popen, "communicate", real)
    assert procs[0].poll() is not None


def test_invalid_capture_cleanup(monkeypatch):
    paths = []

    def fake(cmd, timeout):
        paths.append(Path(cmd[cmd.index("/input") - 1]))
        buf = io.BytesIO()
        Image.new("RGB", (1, 1)).save(buf, "PNG")
        return buf.getvalue()

    monkeypatch.setattr(nested, "missing", lambda: None)
    monkeypatch.setattr(nested, "execute", fake)
    monkeypatch.setattr(nested.gpu, "candidates", lambda _: ["/dev/dri/renderD129"])
    with pytest.raises(ValueError, match="dimensions"):
        nested.render({}, [SAMPLE], Image.new("RGB", (2, 2)), 2)
    assert not paths[0].exists()


def test_viewer(tmp_path):
    a = parse_config("monitor=A,960x600,0x0,1\ngeneral:gaps_out=4")
    b = parse_config("monitor=A,960x600,0x0,1\ngeneral:gaps_out=24\nexec=bad")
    out = tmp_path / "pair.png"
    view, _ = preview.display(
        b,
        a,
        out,
        None,
        Preview(backend="simulated"),
        [],
        filename="</script><img src=x>",
    )
    text = view.read_text()
    assert "PARTIAL" in text and "4 → 24" in text
    assert "</script><img" not in text and "&lt;img" in text
    assert text.count("data:image/png;base64,") == 3 and "https://" not in text
    assert (
        "default-src 'none'" in text
        and "bad" not in text.split("<header>")[-1].split("<main")[0]
    )
    assert out.stat().st_mode & 0o777 == 0o600


def test_kitty_guards(monkeypatch):
    monkeypatch.setenv("TERM", "xterm-kitty")
    monkeypatch.setenv("KITTY_WINDOW_ID", "14")
    for name in ("SSH_TTY", "SSH_CONNECTION", "SSH_CLIENT", "STY", "TMUX"):
        monkeypatch.delenv(name, raising=False)
    for stream in (viewer.sys.stdin, viewer.sys.stdout, viewer.sys.stderr):
        monkeypatch.setattr(stream, "isatty", lambda: True)
    monkeypatch.setattr(viewer.shutil, "which", lambda _: "/usr/bin/kitten")
    assert viewer.kitty()
    monkeypatch.setenv("SSH_TTY", "1")
    assert not viewer.kitty()
    monkeypatch.delenv("SSH_TTY")
    monkeypatch.setattr(viewer.sys.stdout, "isatty", lambda: False)
    assert not viewer.kitty()


def test_kitty_adapts(monkeypatch):
    monkeypatch.setattr(viewer, "inline", lambda value: value)
    monkeypatch.setattr(
        viewer.shutil, "get_terminal_size", lambda: os.terminal_size((80, 30))
    )
    assert viewer.thumbnails("pair", ("a", "b")) == ["a", "b"]
    monkeypatch.setattr(
        viewer.shutil, "get_terminal_size", lambda: os.terminal_size((120, 30))
    )
    assert viewer.thumbnails("pair", ("a", "b")) == "pair"


def test_missing_optional_dependency(monkeypatch):
    monkeypatch.setattr(nested.os, "access", lambda path, flags: False)
    assert "bwrap" in nested.missing()


def test_failed_probe_never_deletes_terminal_images(monkeypatch):
    monkeypatch.setattr(viewer, "kitty", lambda: True)

    def fail(*args, **kwargs):
        raise OSError

    monkeypatch.setattr(subprocess, "run", fail)
    cleared = []
    monkeypatch.setattr(viewer, "clear", cleared.extend)
    assert viewer.inline("test.png") is None
    assert not cleared
