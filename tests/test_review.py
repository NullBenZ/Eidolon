import io
from pathlib import Path

import pytest
from rich.console import Console

from eidolon import core, preview, report, viewer
from eidolon.adapters.hyprland import Mode, MonitorInfo, parse_config, run_checks
from eidolon.adapters.hyprland.comparator import compare_configs
from eidolon.adapters.hyprland.loader import load_config
from eidolon.cli import main
from eidolon.fixes import alternatives
from eidolon.settings import load_settings

OUTPUTS = [
    MonitorInfo(
        name="A", available_modes=[Mode(resolution="1920x1200", refresh_rate=60)]
    )
]


@pytest.mark.parametrize("width", [60, 80, 100, 120, 160])
def test_report(monkeypatch, width):
    output = io.StringIO()
    monkeypatch.setattr(report, "console", Console(width=width, file=output))
    a = parse_config("monitor=A,1920x1200,0x0,1")
    b = parse_config("monitor=A,1280x720,0x0,1")
    errors = run_checks(b, Path(), OUTPUTS) * 2
    changes = compare_configs(a, b, errors)
    report.summary(b, errors, changes, errors)
    report.render_effect_view(changes, fresh=errors)
    text = output.getvalue()
    assert "1 change " in text and "1 error " in text and "0 warnings" in text
    assert text.count("not listed") == 1 and "━" not in text
    assert max(map(len, text.splitlines())) <= width


def test_theme(monkeypatch):
    out = io.StringIO()
    monkeypatch.setattr(
        report,
        "console",
        Console(
            file=out, force_terminal=True, color_system="truecolor", no_color=False
        ),
    )
    a = parse_config("general:border_size=2")
    b = parse_config("general:border_size=-2")
    report.render_effect_view(compare_configs(a, b, run_checks(b, Path(), [])))
    after = next(line for line in out.getvalue().splitlines() if "AFTER" in line)
    assert "247;118;142" in after
    monkeypatch.setenv("NO_COLOR", "")
    report.configure("light")
    assert report.console.no_color
    monkeypatch.delenv("NO_COLOR")
    report.configure()


@pytest.mark.parametrize(
    ("name", "draft", "expected"),
    [
        (
            "test.lua",
            'hl.monitor({output="A", mode="1280x720",scale=1}) -- keep',
            'mode="1920x1200@60"',
        ),
        (
            "test.lua",
            "hl.monitor({output='A', mode='0x0',scale=1}) -- keep",
            "mode='preferred'",
        ),
        (
            "test.lua",
            "hl.config({decoration={active_opacity=2}}) -- keep",
            "active_opacity=1.0",
        ),
        ("test.lua", "hl.monitor({output='A',scale=-1}) -- keep", "scale=1"),
        (
            "test.conf",
            "monitor = A, 1920x1200@144, 0x0, 1 # keep",
            "A, 1920x1200@60, 0x0",
        ),
        ("test.conf", "monitor = B, preferred, 0x0, 1 # keep", "monitor = A,"),
        ("test.conf", "monitor = , preferred, 0x0, 1 # keep", "monitor = A,"),
        ("test.conf", "decoration:blur:enabled = oops # keep", "= true"),
        ("test.conf", "general:gaps_out = bad # keep", "= 1"),
        ("test.conf", "general:border_siz = 5 # keep", "general:border_size = 5"),
    ],
)
def test_fixes(tmp_path, name, draft, expected):
    p = tmp_path / name
    p.write_text("")
    data = ("  " + draft + "\r\n").encode()
    new = load_config(p, draft=data)
    options = alternatives(
        load_config(p), new, p, data, run_checks(new, tmp_path, OUTPUTS), OUTPUTS
    )
    assert any(expected in f.apply(data).decode() for f in options)
    assert all(
        f.apply(data).startswith(b"  ") and f.apply(data).endswith(b"keep\r\n")
        for f in options
    )
    assert p.read_text() == ""


@pytest.mark.parametrize("expr", ["get_mode()", "bad", "'1280' .. 'x720'"])
def test_dynamic_lua_refused(tmp_path, expr):
    p = tmp_path / "m.lua"
    p.write_text("")
    data = f'local bad="0x0"\nhl.monitor({{output="A",mode={expr}}})'.encode()
    new = load_config(p, draft=data)
    assert not alternatives(
        load_config(p), new, p, data, run_checks(new, tmp_path, OUTPUTS), OUTPUTS
    )


def test_review_cycle(tmp_path, monkeypatch):
    p = tmp_path / "m.conf"
    p.write_text("general:border_size=4")
    answers = iter(["bad", "v", "r", "p", "e", "f", "1", "a"])
    paths = []
    seen = []

    def editor(draft, cmd):
        seen.append(draft.read_text())
        draft.write_text("general:border_size=-2")

    def render(new, old, output, *args, **kwargs):
        assert p.read_text() == "general:border_size=4"
        paths.append(output)
        if len(paths) == 1:
            raise RuntimeError("startup failed")
        output.touch()
        return output, None

    monkeypatch.setattr(core, "run_editor", editor)
    monkeypatch.setattr(core, "ask", lambda *a, **kw: next(answers))
    monkeypatch.setattr(viewer, "open_viewer", lambda *_: None)
    monkeypatch.setattr(preview, "display", render)
    core.handle_edit(str(p), preview=True, no_ai=True)
    assert p.read_text() == "general:border_size=1"
    assert seen == ["general:border_size=4", "general:border_size=-2"]
    assert len(paths) == 4 and not any(q.exists() for q in paths)
    core.handle_undo(str(p))
    assert p.read_text() == "general:border_size=4"


def test_new_error_confirmation(tmp_path, monkeypatch):
    p = tmp_path / "m.conf"
    p.write_text("general:border_size=4")
    replies = iter(["a", "", "discard"])
    monkeypatch.setattr(core, "ask", lambda *a, **kw: next(replies))
    assert not main(
        [
            "edit",
            str(p),
            "--editor",
            "sed -i s/4/-1/",
            "--no-ai",
            "--no-color",
            "--no-preview",
        ]
    )
    assert p.read_text() == "general:border_size=4"


def test_config(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    (tmp_path / "eidolon").mkdir()
    (tmp_path / "eidolon/config.toml").write_text(
        '[ui]\ntheme="native"\n[preview]\nbackend="nested"\nkeep_images=true\ntimeout=4'
    )
    settings = load_settings()
    assert (
        settings.ui.theme == "native"
        and settings.preview.keep_images
        and settings.preview.timeout == 4
    )
