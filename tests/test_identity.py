"""Compatibility, privacy and cell geometry at the branding boundary."""

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest
from rich.cells import cell_len

from subaru import __version__, cli, native, paths, storage, trial
from subaru.settings import Settings, load_settings
from subaru.tui import art, preferences


@pytest.fixture
def legacy(tmp_path, monkeypatch):
    for key in ("CONFIG", "STATE", "DATA", "CACHE"):
        monkeypatch.setenv(f"XDG_{key}_HOME", str(tmp_path))
    old = tmp_path / "eidolon"
    old.mkdir(mode=0o700)
    (old / "config.toml").write_text("[ui]\ntheme='light'\n# personal note\n")
    (old / "acknowledged").write_text("a" * 64 + "\n")
    return old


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


def test_discovery_copy_and_repeat(legacy, capsys):
    new = legacy.parent / "subaru"
    assert load_settings().ui.theme == "light"
    assert preferences.acknowledgements() == {"a" * 64}
    assert cli.main(["migrate", "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["items"]["config.toml"] == "copy"
    assert not new.exists()
    for _ in range(2):
        assert cli.main(["migrate", "--apply"]) == 0
        assert load_settings().ai.api_key_env == "EIDOLON_API_KEY"
        assert load_settings().ui.theme == "light"
    assert paths.settings_path() == new / "config.toml"
    assert "personal" not in paths.settings_path().read_text()
    assert paths.settings_path().stat().st_mode & 0o777 == 0o600
    assert "personal" in (legacy / "config.toml").read_text()
    paths.settings_path().write_text("[ui]\ntheme='mono'")
    assert cli.main(["migrate", "--apply"]) == 1
    assert load_settings().ui.theme == "mono"


def test_pending_and_history(legacy):
    storage.save_record(legacy / "history.json", [{"state": "rolled back"}])
    assert trial.history()[0]["state"] == "rolled back"
    pending = legacy / "transaction.json"
    pending.write_text("pending")
    assert cli.main(["migrate", "--apply"]) == 1
    assert not (legacy.parent / "subaru").exists()
    assert storage.journal() == pending
    with pytest.raises(ValueError, match="Pending"), storage._transaction():
        pytest.fail("entered locked journal")
    assert pending.read_text() == "pending"


def test_migration_rejects_credentials_and_links(legacy, capsys):
    file = legacy / "config.toml"
    file.write_text("[ai]\nbase_url='https://user:private@example.com'")
    assert cli.main(["migrate", "--apply"]) == 1
    assert "private" not in capsys.readouterr().out
    file.write_text("")
    (legacy.parent / "subaru").symlink_to(legacy)
    assert cli.main(["migrate", "--apply"]) == 1


def test_old_host_verified(legacy):
    build = legacy / "native" / ("build-" + "a" * 32)
    build.mkdir(parents=True)
    (build / "host").write_text("host")
    (build / "eidolon-build.json").write_text(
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


def test_legacy_setting_edit_keeps_implicit_key_name(legacy):
    saved = preferences.save(load_settings(), "ui.theme", "mono")
    assert saved == load_settings()
    assert saved.ai.api_key_env == "EIDOLON_API_KEY"
    assert "personal note" in (legacy / "config.toml").read_text()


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
