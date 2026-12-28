"""Subaru entry points, storage, privacy and terminal cell geometry."""

import json
import os
import subprocess
import sys
from importlib.metadata import distribution
from pathlib import Path

import pytest
from rich.cells import cell_len

from subaru import __version__, cli, native, paths, storage, trial
from subaru.settings import Settings, load_settings
from subaru.tui import art, preferences


@pytest.fixture
def installed(tmp_path, monkeypatch):
    for key in ("CONFIG", "STATE", "DATA", "CACHE"):
        monkeypatch.setenv(f"XDG_{key}_HOME", str(tmp_path))
    root = tmp_path / "subaru"
    root.mkdir(mode=0o700)
    (root / "config.toml").write_text("[ui]\ntheme='light'\n# personal note\n")
    (root / "acknowledged").write_text("a" * 64 + "\n")
    return root


def test_version(capsys):
    assert cli.main(["--version"]) == 0
    assert capsys.readouterr().out.strip() == "subaru " + __version__
    if (Path(sys.executable).parent / "subaru").is_file():
        assert (
            subprocess.check_output(
                [Path(sys.executable).parent / "subaru", "--version"], text=True
            ).strip()
            == "subaru " + __version__
        )


def test_module_entry_point():
    assert (
        subprocess.check_output(
            [sys.executable, "-m", "subaru", "--version"], text=True
        ).strip()
        == "subaru " + __version__
    )


def test_distribution():
    package = distribution("subaru-hyprland")
    assert package.version == __version__
    assert [
        (e.name, e.value) for e in package.entry_points if e.group == "console_scripts"
    ] == [("subaru", "subaru.cli:main")]


def test_discovery_and_repeat(installed):
    assert paths.settings_path() == installed / "config.toml"
    assert load_settings().ui.theme == "light"
    assert preferences.acknowledgements() == {"a" * 64}
    for _ in range(2):
        preferences.save(load_settings(), "ui.theme", "mono")
        assert load_settings().ui.theme == "mono"
        assert paths.settings_path().stat().st_mode & 0o777 == 0o600
    assert "personal note" in paths.settings_path().read_text()


def test_relative_xdg_paths_fall_back_to_home(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    for key in ("CONFIG", "STATE", "DATA", "CACHE"):
        monkeypatch.setenv(f"XDG_{key}_HOME", "relative")
    assert paths.settings_path() == tmp_path / ".config/subaru/config.toml"
    assert storage.journal() == tmp_path / ".local/state/subaru/transaction.json"
    assert paths.native_dir() == tmp_path / ".local/share/subaru/native"
    assert paths.cache("builds") == tmp_path / ".cache/subaru/builds"


def test_pending_and_history(installed):
    storage.save_record(installed / "history.json", [{"state": "rolled back"}])
    assert trial.history()[0]["state"] == "rolled back"
    pending = installed / "transaction.json"
    pending.write_text("pending")
    assert storage.journal() == pending
    with pytest.raises(ValueError, match="Pending"), storage._transaction():
        pytest.fail("entered locked journal")
    assert pending.read_text() == "pending"


def test_setting_rejects_credentials_and_links(installed, capsys):
    file = installed / "config.toml"
    original = file.read_bytes()
    with pytest.raises(ValueError, match="Invalid setting"):
        preferences.save(
            load_settings(), "ai.base_url", "https://user:private@example.com"
        )
    assert "private" not in capsys.readouterr().out
    target = file.rename(installed / "linked.toml")
    file.symlink_to(target)
    with pytest.raises(ValueError, match="linked"):
        preferences.save(load_settings(), "ui.theme", "mono")
    assert target.read_bytes() == original


def test_managed_host_verified(installed):
    build = installed / "native" / ("build-" + "a" * 32)
    build.mkdir(parents=True)
    (build / "host").write_text("host")
    (build / "subaru-build.json").write_text(
        json.dumps({"id": build.name, "files": native.hashes(build)})
    )
    os.symlink(build.name, build.parent / "current")
    assert native.host() == build
    (build / "host").write_text("changed")
    assert native.host() != build


@pytest.mark.parametrize(
    "width,height",
    [
        (60, 20),
        (80, 24),
        (100, 30),
        (120, 36),
        (140, 42),
        (160, 50),
        (200, 60),
        (44, 46),
        (256, 26),
    ],
)
def test_cell_budget(width, height):
    from subaru import report

    ui = Settings().ui
    ink = dict.fromkeys([*report.ROLES, "silver"], "default")
    for mode in ("ascii", "pixel", "off"):
        ui.artwork = mode
        text = art.masthead(
            ui, width, height, ["Lua", "月é" * 120, "offline"], ink, True
        )
        assert all(cell_len(line) <= width for line in text.plain.splitlines())
        assert ("▓" in text.plain) == (mode == "pixel" and width >= 80)
    assert len({art.seal(str(i)) for i in range(200)}) == 7


def test_setting_edit_keeps_implicit_key_name(installed):
    saved = preferences.save(load_settings(), "ui.theme", "mono")
    assert saved == load_settings()
    assert saved.ai.api_key_env == "SUBARU_API_KEY"
    assert "personal note" in (installed / "config.toml").read_text()


def test_veil_fallbacks_and_alignment():
    from subaru import report

    ui = Settings().ui
    ink = dict.fromkeys([*report.ROLES, "silver"], "#C6C2D3")
    lines = ["Hyprland", "config", "AI off"]

    def render(width, height, unicode=True):
        return art.masthead(ui, width, height, lines, ink, unicode).plain

    assert "▀" in render(78, 24)
    assert "▀" not in render(58, 20)
    assert render(120, 36).count("\n") == 9
    assert render(120, 36, False).isascii()
    ui.color = "ansi"
    assert "▓" in render(120, 36)
    ui.artwork = "off"
    assert "▓" not in render(120, 36)
    for image in (art.MEDIUM, art.SMALL):
        full, mono = art.portrait(image, True), art.portrait(image, False)
        assert len(full) == len(mono) == len(image) // 2
        assert [r.cell_len for r in full] == [r.cell_len for r in mono]
        assert not any(row.spans for row in mono)


def test_scaled_kitty_veil_has_transparent_edges():
    from subaru.tui.graphics import transmit

    w, h, data = art.veil_rgba()
    assert w * 24 == h * 25
    assert len(data) == w * h * 4
    assert data[:4] == bytes(4)
    assert data[(h // 2 * w + w // 2) * 4 + 3] == 255
    parts = list(transmit(25, 0, 1, 20, 8, (w, h, data)))
    assert f"f=32,s={w},v={h}" in parts[1] and "c=20,r=8" in parts[1]
    assert "m=0;" in parts[-2] and "o=z" in parts[1]
    assert sum(map(len, parts)) < 4096
