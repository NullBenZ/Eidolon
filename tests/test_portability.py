import io
import json
import os
import stat
from pathlib import Path
from types import SimpleNamespace

import pytest
from PIL import Image

from eidolon import gpu, native, nested, paths
from eidolon.adapters.hyprland.geometry import screen
from eidolon.cli import main


def test_select_by_session_and_access(monkeypatch):
    paths = [Path(f"/dev/dri/renderD{i}") for i in [128, 129, 132]]
    monkeypatch.setattr(gpu, "DEV", SimpleNamespace(glob=lambda _: paths))
    monkeypatch.setattr(gpu, "active_devices", lambda: set())

    def inspect(path, active):
        return gpu.GPU(
            str(path),
            active=path == paths[2],
            problem="denied" if path == paths[0] else "",
        )

    monkeypatch.setattr(gpu, "inspect", inspect)
    assert gpu.candidates() == [str(paths[2]), str(paths[1])]
    assert gpu.candidates(str(paths[1])) == [str(paths[1])]
    with pytest.raises(RuntimeError, match="denied"):
        gpu.candidates(str(paths[0]))
    paths.clear()
    with pytest.raises(RuntimeError, match="No accessible"):
        gpu.candidates()


def test_kernel_identity_and_permissions(tmp_path, monkeypatch):
    dev = Path("/dev/dri/renderD130")
    node = tmp_path / dev.name
    (node / "device").mkdir(parents=True)
    (node / "device/uevent").write_text("PCI_ID=1002:0000\nDRIVER=amdgpu\n")
    (node / "dev").write_text("226:130")
    monkeypatch.setattr(gpu, "DRM", tmp_path)
    original = Path.lstat
    status = SimpleNamespace(
        st_uid=0, st_gid=10, st_mode=stat.S_IFCHR, st_rdev=os.makedev(226, 130)
    )
    monkeypatch.setattr(Path, "lstat", lambda p: status if p == dev else original(p))
    monkeypatch.setattr(os, "access", lambda *_: False)
    info = gpu.inspect(dev, set())
    assert info.driver == "amdgpu" and "permission" in info.problem
    monkeypatch.setattr(os, "access", lambda *_: True)
    assert not gpu.inspect(dev, set()).problem
    status.st_rdev = os.makedev(226, 0)
    assert "mismatch" in gpu.inspect(dev, set()).problem
    status.st_mode = stat.S_IFLNK
    assert gpu.inspect(dev, set()).problem


@pytest.mark.parametrize(
    "path",
    [
        "/dev/dri/card0",
        "/dev/dri/renderD1",
        "/dev/dri/renderD192",
        "/dev/dri/renderD128/../card1",
        "/tmp/renderD128",
    ],
)
def test_no_primary_or_alias(path):
    with pytest.raises(ValueError):
        gpu.validate(path)


def test_render_falls_back_per_device(tmp_path, monkeypatch):
    monkeypatch.setattr(nested, "missing", lambda: None)
    devices = ["/dev/dri/renderD129", "/dev/dri/renderD135"]
    monkeypatch.setattr(gpu, "candidates", lambda _: devices)
    calls = []

    def execute(cmd, timeout):
        path = cmd[cmd.index("--dev-bind") + 1]
        calls.append(path)
        assert cmd.count("--dev-bind") == 1 and "/dev/dri" not in cmd
        if len(calls) == 1:
            raise RuntimeError("EGL failure")
        data = io.BytesIO()
        Image.new("RGB", (900, 600)).save(data, format="PNG")
        return data.getvalue()

    monkeypatch.setattr(nested, "execute", execute)
    result = nested.render(
        {}, [screen("", "900x600", "0x0", "1")], Image.new("RGB", (2, 2)), 2
    )
    assert result.size == (900, 600) and calls == devices


def test_native_tool_and_abi_diagnostics(monkeypatch):
    monkeypatch.setattr(
        native.shutil, "which", lambda name: None if name == "pkg-config" else "/cc"
    )
    with pytest.raises(ValueError, match="pkg-config"):
        native.tools()
    monkeypatch.setattr(native.shutil, "which", lambda name: "/cc")
    monkeypatch.setattr(native, "pkg", lambda flag, name: "0.19.3")
    with pytest.raises(ValueError, match="Unsupported wlroots"):
        native.tools()

    def missing(*args):
        raise ValueError("metadata unavailable")

    monkeypatch.setattr(native, "pkg", missing)
    with pytest.raises(ValueError, match="development files"):
        native.tools()


def test_xdg_cleanup_respects_ownership(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(tmp_path))
    assert paths.sessions().parent == tmp_path / "eidolon"
    assert paths.cache("builds") == tmp_path / "cache/eidolon/builds"
    assert paths.config_home() == tmp_path / "config"
    root = paths.native_dir()
    assert root == tmp_path / "data/eidolon/native"
    owned = root / ("build-" + "0" * 32)
    owned.mkdir(parents=True)
    (owned / "host").write_text("owned")
    (owned / native.MARKER).write_text(
        json.dumps({"id": owned.name, "files": native.hashes(owned)})
    )
    (root / "current").symlink_to(owned.name)
    other = root / ("build-" + "1" * 32)
    other.mkdir()
    (other / "host").write_text("unmanaged")
    (other / native.MARKER).write_text("{}")
    native.clean()
    native.clean()
    assert not owned.exists() and not (root / "current").is_symlink()
    assert (other / "host").read_text() == "unmanaged"


def test_probe_failure_machine_readable(monkeypatch, capsys):
    from eidolon import capabilities

    monkeypatch.setattr(capabilities, "inventory", lambda _: {"Preview": {}})
    monkeypatch.setattr(gpu, "discover", lambda _: [])
    assert main(["doctor", "--gpu", "--json"]) == 1
    data = json.loads(capsys.readouterr().out)
    assert "No DRM" in data["Preview"]["Nested"]


def test_unsaved_images_removed(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(tmp_path))
    f = tmp_path / "file.conf"
    f.write_text("monitor=,800x500,0x0,1")
    assert main(["preview", str(f), "--backend", "simulated"]) == 0
    assert not list(tmp_path.rglob("*.png"))


def test_host_inventory_and_probe_are_independent(monkeypatch, tmp_path, capsys):
    from eidolon import capabilities
    from eidolon.tui import session

    monkeypatch.delenv("HYPRLAND_INSTANCE_SIGNATURE", raising=False)
    monkeypatch.setattr(nested, "missing", lambda: None)
    monkeypatch.setattr(gpu, "active_devices", lambda: pytest.fail("unexpected IPC"))
    path = "/dev/dri/renderD128"
    node = gpu.GPU(path, problem="denied")
    monkeypatch.setattr(gpu, "inspect", lambda *_: node)
    monkeypatch.setattr(capabilities, "probe", lambda *_: pytest.fail("startup probe"))
    assert "unavailable" in session.discover(tmp_path, "vi", path)[2]
    node.problem = ""
    assert "untested here" in session.discover(tmp_path, "vi", path)[2]

    def fail(*_):
        raise RuntimeError("synthetic render failed")

    monkeypatch.setattr(capabilities, "inventory", lambda _: {"Preview": {}})
    monkeypatch.setattr(gpu, "discover", lambda _: [node])
    monkeypatch.setattr(capabilities, "probe", fail)
    assert main(["doctor", "--preview", "--json"]) == 1
    assert "Probe failed" in json.loads(capsys.readouterr().out)["Preview"]["Nested"]
    monkeypatch.setattr(capabilities, "probe", lambda *_: None)
    assert main(["doctor", "--preview", "--json"]) == 0
    assert (
        "COMPOSITOR RENDERED"
        in json.loads(capsys.readouterr().out)["Preview"]["Nested"]
    )
