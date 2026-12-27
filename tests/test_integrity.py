"""Regression checks for isolated snapshots, edit ownership and import cost."""

import os
import subprocess
import sys

import pytest

from eidolon import language, storage
from eidolon.adapters.hyprland import parse_config, schema
from eidolon.analysis import analyze
from eidolon.settings import Settings, load_settings
from eidolon.workspace import Workspace


def test_replaced_stub_with_same_timestamp(tmp_path, monkeypatch):
    stub = tmp_path / "hl.meta.lua"
    monkeypatch.setattr(schema, "stub", lambda: stub)
    for kind in ("string", "number"):
        new = tmp_path / "new"
        new.write_text(f"---@field ['general.local'] {kind}")
        os.utime(new, (100, 100))
        new.replace(stub)
        assert schema.installed_types()["general.local"] == kind


def test_offline_analysis_never_launches_hyprctl(tmp_path, monkeypatch):
    monkeypatch.delenv("HYPRLAND_INSTANCE_SIGNATURE", raising=False)
    monkeypatch.setattr(
        subprocess, "run", lambda *a, **kw: pytest.fail("offline probe")
    )
    path = tmp_path / "hyprland.conf"
    path.write_text("general:gaps_out=10")
    result = analyze(path)
    assert result.monitors is None and result.cfg.schema_reference == "0.54.0"


def test_interactive_imports_do_not_construct_providers():
    code = """
import sys
from eidolon.tui.app import Eidolon
from eidolon.settings import Settings
Settings()
assert not {'eidolon.ai', 'pydantic', 'httpx', 'tomlkit', 'pygls', 'PIL'} & sys.modules.keys()
"""
    subprocess.run([sys.executable, "-c", code], check=True)


@pytest.mark.parametrize(
    "text",
    [
        "[preview]\ndebounce_ms=true",
        "[preview]\ntimeout=nan",
        "[preview]\nbackend='invalid'",
        "[ui]\ngroup=1",
        "[editor]\ncommand=12",
        "[ai]\napi_key_env='bad-name'",
        "[ai]\ntimeout=181",
        "[ai]\nprovider='other'",
        "ui='not a table'",
        "[ui]\nunknown=true",
    ],
)
def test_invalid_settings_are_rejected(tmp_path, monkeypatch, text):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    path = tmp_path / "eidolon/config.toml"
    path.parent.mkdir()
    path.write_text(text)
    with pytest.raises(ValueError, match="Invalid Eidolon settings"):
        load_settings()
    assert path.read_text() == text


def test_isolated_defaults_and_overrides():
    first = Settings()
    first.preview.backend = "simulated"
    second = Settings()
    assert second.preview.backend == "auto"
    assert second.preview.model_copy(update={"timeout": 30}).timeout == 30
    assert first.preview.timeout == second.preview.timeout == 15


def test_simplified_scanner_preserves_utf8_and_complex_offsets():
    text = '  $gap = 5  \r\n  exec = echo "月=a"\r\ngeneral { gaps_in = $gap } # end\n'
    cfg = parse_config(text)
    assert [text.encode()[s.start_byte : s.end_byte] for s in cfg.settings] == [
        b"$gap = 5",
        'exec = echo "月=a"'.encode(),
        b"gaps_in = $gap",
    ]
    assert cfg.effective["general.gaps_in"] == "5"


def test_indexed_fix_targets_and_selected_finding(tmp_path):
    a, b = tmp_path / "a.conf", tmp_path / "b.conf"
    a.write_text("decoration:rounding=-3\n")
    b.write_text("general:border_size=-2\n")
    root = tmp_path / "hyprland.conf"
    root.write_text("source=a.conf\nsource=b.conf")
    analysis = analyze(root)
    choices = analysis.choices(analysis.cfg)
    assert {link for link, _ in choices} == {a, b}
    finding = next(f for f in analysis.raw if f.source == str(b))
    selected = analysis.choices(analysis.cfg, only=finding)
    assert selected == [(link, fix) for link, fix in choices if link == b]
    for link, fix in choices:
        assert fix.apply(link.read_bytes()) != link.read_bytes()


def test_failed_include_batch_can_be_retried(tmp_path, monkeypatch):
    root = tmp_path / "hyprland.conf"
    root.write_text("general:gaps_in=3\n")
    w = Workspace(root)
    a, b = tmp_path / "a.conf", tmp_path / "b.conf"
    a.write_text("general:gaps_out=4\n")
    b.write_text("decoration:rounding=5\n")
    data = b"source=a.conf\nsource=b.conf\n"
    try:
        cfg = w.parse({root: data}).cfg
        read = storage.read_config
        with monkeypatch.context() as ctx:
            ctx.setattr(
                storage, "read_config", lambda p: b"changed" if p == b else read(p)
            )
            with pytest.raises(ValueError, match="External conflict"):
                w.include(cfg)
        assert list(w.folder.iterdir()) == [w.files[root].draft]
        w.include(cfg)
        assert set(w.files) == {root, a, b}
    finally:
        w.temp.cleanup()


def test_staged_chmod_is_a_conflict(tmp_path):
    path = tmp_path / "target"
    path.write_bytes(b"old")
    path.chmod(0o600)

    def interfere():
        next(tmp_path.glob(".eidolon-*")).chmod(0o644)

    with pytest.raises(ValueError, match="Staged file"):
        storage.replace(path, b"new", b"old", interfere)
    assert path.read_bytes() == b"old" and not list(tmp_path.glob(".eidolon-*"))


def test_preview_close_does_not_touch_reused_descriptors(tmp_path):
    from eidolon.live import Live

    root = tmp_path / "hyprland.conf"
    root.write_text("general:gaps_in=3")
    w = Workspace(root)
    live = Live(w, Settings().preview)
    live.close()
    read, write = os.pipe()
    try:
        live.request()
        live.close()
        os.write(write, b"x")
        assert os.read(read, 1) == b"x"
    finally:
        os.close(read)
        os.close(write)
        w.temp.cleanup()


def test_editor_sees_only_current_unsaved_include(tmp_path):
    path = tmp_path / "hyprland.conf"
    child = tmp_path / "new.conf"
    path.write_text("source=new.conf")
    for text, expected in [(b"general:gaps_in=8", "8"), (b"general:gaps_in=4", "4")]:
        result = language.analyze(path, tmp_path, {child: text}, ("", None, None))
        assert result.cfg.effective["general.gaps_in"] == expected
    disk = language.analyze(path, tmp_path, {}, ("", None, None))
    assert disk.cfg.sources[0].problem == "Missing source"
    assert not child.exists()


@pytest.mark.parametrize(
    "prefix,expected",
    [
        ("bind=SUPER,T,", "exec"),
        ("bind=", "SUPER"),
        ("monitor=A,", "preferred"),
        ("animation=windows,1,8,", "linear"),
        ("animation=windows,1,8,linear,", "popin"),
        ("decoration:blur:enabled=", "true"),
        ("general:col.active_border=", "rgb(ffffff)"),
        ("general:layout=", "master"),
    ],
)
def test_contextual_values(tmp_path, prefix, expected):
    p = tmp_path / "hyprland.conf"
    p.write_text("general:gaps_out=10")
    assert expected in language.complete(analyze(p), p, prefix)
