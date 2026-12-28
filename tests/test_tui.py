"""Fixture-only interaction tests. No live desktop, provider, or compositor."""

import asyncio
import contextlib
import json
import sys
import threading
from pathlib import Path
from unittest.mock import Mock

import pytest
from textual import events

from subaru import ai, cli, nested, storage
from subaru.adapters.hyprland import machine
from subaru.settings import Settings, load_settings
from subaru.tui import preferences, session
from subaru.tui.app import Subaru
from subaru.tui.commands import COMMANDS, fuzzy


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    for name in ("CONFIG", "STATE", "CACHE", "RUNTIME"):
        monkeypatch.setenv(
            "XDG_" + name + ("_DIR" if name == "RUNTIME" else "_HOME"), str(tmp_path)
        )
    monkeypatch.setattr(machine, "query", lambda *_: None)
    monkeypatch.setattr(
        ai.AIProvider, "_request", lambda *_: pytest.fail("unexpected network access")
    )
    monkeypatch.setattr(
        session.shutil, "which", lambda name: "/bin/kitty" if name == "kitty" else None
    )


@pytest.fixture
def root(tmp_path):
    folder = tmp_path / "hypr"
    folder.mkdir()
    p = folder / "hyprland.conf"
    p.write_text("general:gaps_out = 5\nsource = ./keys.conf\n")
    (folder / "keys.conf").write_text(
        "exec-once = foot\nbind=SUPER,T,exec,foot\nbind=SUPER,1,workspace,1\nbind=SUPER,1,workspace,2\nunknown_setting=abc\n"
    )
    return p


def run(body, root=None, settings=None, size=(80, 24)):
    async def scenario():
        app = Subaru(settings or Settings(), root)
        async with app.run_test(size=size) as pilot:
            await settle(app, pilot)
            await body(app, pilot)
        assert not Path(app.tmp.name).exists()

    asyncio.run(scenario())


async def settle(app, pilot):
    await pilot.pause(0.025)
    while app.job:
        await asyncio.wait_for(app.job, 5)
    await pilot.pause(0.035)


async def send(app, pilot, command):
    app.fill(command)
    await pilot.pause(0.025)
    await pilot.press("enter")
    await settle(app, pilot)


def test_tty_gate(monkeypatch, capsys):
    monkeypatch.setattr(cli, "compatible", lambda: False)
    assert cli.main([]) == 0
    assert "usage:" in capsys.readouterr().out
    assert cli.main(["tui"]) == 2
    monkeypatch.setattr(cli, "compatible", lambda: True)
    monkeypatch.setitem(sys.modules, "subaru.tui.app", None)
    assert cli.main([]) == 1
    assert "subaru-hyprland[tui]" in capsys.readouterr().out


def test_missing_environment():
    async def scenario(a, p):
        assert a.path is None and a.env[0] == "missing"
        await p.press("enter")
        assert "configuration" in a.active().title.lower()

    run(scenario)


def test_navigation_and_paste(root):
    async def scenario(a, p):
        assert a.path == root and a.focused is a.input
        await p.press("down", "up", "slash", "c", "h", "k", "tab")
        assert a.input.text == "/check "
        await p.press("enter")
        await settle(a, p)
        assert "2 errors" in a.entries[-1][0]
        await p.press("escape", "up")
        assert a.input.text == "/check"
        await p.press("ctrl+c", "f1")
        assert a.reader and any("/model" in line for line in a.reader)
        await p.resize_terminal(60, 20)
        await p.press("escape")
        a.input.post_message(events.Paste("one\r\ntwo\x1b"))
        await p.pause()
        assert a.input.text == "one\ntwo?"
        await p.press("ctrl+c", "ctrl+l")
        assert not a.entries

    run(scenario)


def test_group_fix_review_and_discard(root):
    before = root.with_name("keys.conf").read_bytes()

    async def scenario(a, p):
        await p.press("enter")
        await settle(a, p)
        assert len(a.analysis.subset("warnings")) == 1
        assert a.analysis.subset("unknown")
        await p.press("enter")
        assert "2 ×" in a.rows[0][0]
        await p.press("enter", "enter")
        await settle(a, p)
        assert "Replace foot with kitty" in a.rows[0][0]
        await p.press("enter", "enter")
        await settle(a, p)
        assert a.draft and len(a.analysis.subset("errors")) == 1
        await p.press("enter", "ctrl+f")
        await send(a, p, "kitty")
        assert a.match >= 0
        await p.press("escape", "ctrl+d")
        assert a.active().title == "Unsaved draft"
        await p.press("enter")
        await send(a, p, "/discard")
        await p.press("down", "enter")
        assert a.draft is None

    run(scenario, root)
    assert root.with_name("keys.conf").read_bytes() == before


def test_confirmation_apply_restore(root):
    before = root.read_bytes()
    settings = Settings()
    settings.preview.auto_preview = False

    async def scenario(a, p):
        await send(a, p, "Change my gaps to 20.")
        assert b"20" in a.draft.data
        await send(a, p, "/edit " + str(root.with_name("keys.conf")))
        assert a.draft.link == root
        await send(a, p, "/apply")
        await p.press("enter")
        assert root.read_bytes() == before and a.draft
        await send(a, p, "/apply")
        await p.press("down", "enter")
        await send(a, p, "APPLY")
        assert b"20" in root.read_bytes() and a.draft is None
        await send(a, p, "/undo")
        await p.press("enter")
        await settle(a, p)
        assert a.draft.restore
        await send(a, p, "/apply")
        await p.press("down", "enter")
        await send(a, p, "RESTORE")
        assert root.read_bytes() == before and list(root.parent.glob("*.restored"))

    run(scenario, root, settings)


def test_editor_draft_and_conflict(root, monkeypatch):
    settings = Settings()
    settings.preview.auto_preview = False

    def editor(argv, check):
        path = Path(argv[-1])
        assert path != root and path.parent != root.parent
        path.write_text(root.read_text().replace("5", "9"))
        return Mock(returncode=0)

    monkeypatch.setattr(session.subprocess, "run", editor)

    async def scenario(a, p):
        suspend = Mock(side_effect=contextlib.nullcontext)
        monkeypatch.setattr(a, "suspend", suspend)
        await send(a, p, "/edit")
        await p.press("enter")
        await settle(a, p)
        assert suspend.called and a.draft and a.input.has_focus
        root.with_name("keys.conf").write_text("# independent change")
        with pytest.raises(ValueError, match="Conflict"):
            a.draft.commit()
        assert b"5" in root.read_bytes()

    run(scenario, root, settings)


def test_editor_failure(root):
    with pytest.raises(FileNotFoundError):
        session.editor_bytes("subaru-no-editor-here", root, 1, root.read_bytes())
    assert b"5" in root.read_bytes()


@pytest.mark.parametrize(
    "cmd",
    [
        "foot -e sh",
        "foot;echo",
        "foot && true",
        "foot | cat",
        "polkit-agent",
        "foot $VAR",
        "foot > output",
    ],
)
def test_only_simple_commands(root, cmd):
    root.write_text("exec-once = " + cmd + "\n")
    r = session.analyze(root)
    assert not r.choices(r.cfg)


def test_lua_fix_and_generated_warnings(tmp_path):
    path = tmp_path / "hyprland.lua"
    path.write_text(
        'hl.bind("SUPER + T", hl.dsp.exec_cmd("foot"))\nfor i=1,4 do\n hl.bind("SUPER + "..i,hl.dsp.exec_cmd("kitty"))\n hl.bind("SUPER + "..i,hl.dsp.exec_cmd("kitty"))\nend\n'
    )
    r = session.analyze(path)
    groups = list(r.index.groups(r.subset("warnings")))
    assert len(groups) == 1 and len(groups[0][1]) == 4
    assert len(r.choices(r.cfg)) == 1
    assert b'"kitty"' in r.choices(r.cfg)[0][1].apply(path.read_bytes()).splitlines()[0]


def test_fingerprint_invalidates(root):
    def fingerprint():
        r = session.analyze(root)
        return r.index.fingerprint(r.subset("warnings")[0])

    key = fingerprint()
    preferences.acknowledgements(key)
    child = root.with_name("keys.conf")
    child.write_text("# unrelated line\n" + child.read_text())
    assert fingerprint() in preferences.acknowledgements()
    child.write_text(child.read_text().replace("workspace,2", "workspace,4"))
    assert fingerprint() not in preferences.acknowledgements()
    assert not preferences.acknowledgements(key, True)


@pytest.mark.parametrize("theme", ["native", "light", "mono", "tokyo-night"])
def test_settings_preserve_comments(tmp_path, theme):
    file = tmp_path / "subaru/config.toml"
    file.parent.mkdir()
    file.write_text('[ai]\napi_key_env = "MY_KEY" # comment\n')
    settings = preferences.save(load_settings(), "ui.theme", theme)
    assert settings.ui.theme == theme and "# comment" in file.read_text()
    assert load_settings().ai.api_key_env == "MY_KEY"
    with pytest.raises(ValueError):
        preferences.save(settings, "ai.timeout", -1)
    with pytest.raises(ValueError):
        preferences.save(settings, "ai.base_url", "https://secret@host")


def test_ai_safety(root, monkeypatch):
    base = session.analyze(root)
    settings = Settings().ai
    with pytest.raises(ValueError):
        session.suggest(base, settings, "change gaps")
    settings.enabled = True
    settings.provider = "ollama"
    settings.model = "mock"
    monkeypatch.setenv("SUBARU_API_KEY", "sensitive-value")

    def request(self, system, prompt):
        assert "sensitive-value" not in prompt and "exec-once" not in prompt
        return json.dumps({"lines": ["exec=bad"]})

    monkeypatch.setattr(ai.AIProvider, "_request", request)
    with pytest.raises(ValueError, match="rejected"):
        session.suggest(base, settings, "change gaps sensitive-value")
    monkeypatch.setattr(
        ai.AIProvider, "_request", lambda *_: '{"lines":["general:gaps_out=12"]}'
    )
    draft, _ = session.suggest(base, settings, "change gaps")
    assert b"12" in draft.data and b"5" in root.read_bytes()
    assert "sensitive-value" not in session.clean("\x1b[31m sensitive-value")
    assert "\x1b" not in session.clean("\x1b[31m")


def test_background_cancel(root, monkeypatch):
    calls = []

    def render(analysis, draft, options, folder, cancel, progress):
        calls.append(1)
        assert cancel.wait(3)
        return Path("stale"), ["SIMULATED"]

    monkeypatch.setattr(session, "render", render)

    async def scenario(a, p):
        await send(a, p, "/check")
        a.execute("preview")
        await p.press("x", "enter", "ctrl+c")
        await settle(a, p)
        assert calls == [1] and a.entries[-1][0] == "Cancelled"
        assert a.input.text == "x" and not a.active()

    run(scenario, root)


def test_preview_fallback(root, tmp_path, monkeypatch):
    def fail(*args, **kwargs):
        raise RuntimeError("failed compositor")

    monkeypatch.setattr(nested, "render", fail)
    analysis = session.analyze(root)
    draft = session.local_request("Set gaps to 20", analysis)
    options = Settings().preview
    view, notes = session.render(
        draft.analysis, draft, options, tmp_path, threading.Event(), lambda _: None
    )
    assert view.exists() and "SIMULATED" in view.read_text()
    assert any("failed compositor" in n for n in notes)
    options.backend = "nested"
    with pytest.raises(ValueError, match="UNAVAILABLE"):
        session.render(
            draft.analysis, draft, options, tmp_path, threading.Event(), lambda _: None
        )


def test_cancel_nested():
    event = threading.Event()
    event.set()
    from concurrent.futures import CancelledError

    with pytest.raises(CancelledError):
        nested.execute(["/usr/bin/sleep", "2"], 4, event)


def test_backup_review_conflict(root):
    backup = storage.backup_file(root)
    root.write_text("general:gaps_out=10")
    draft = session.Draft(session.analyze(root), root, backup.read_bytes(), backup)
    backup.write_text("changed")
    with pytest.raises(ValueError, match="Conflict"):
        draft.commit()


def test_no_markup_or_terminal_commands(root):
    async def scenario(a, p):
        a.note("[red]text[/red]\x1b]0;bad\x07")
        assert "[red]" in a.entries[-1][0] and "\x1b" not in a.entries[-1][0]
        root.write_bytes(b"\xff")
        await send(a, p, "/check")
        assert "UTF-8" in a.entries[-1][0]

    run(scenario, root)


def test_fuzzy_registry():
    assert fuzzy("cvg", list(COMMANDS.items()))[0][0] == "coverage"


def test_model_and_settings_navigation(root):
    async def scenario(a, p):
        await send(a, p, "/model")
        await p.press("down", "enter", "up", "up", "enter")
        await settle(a, p)
        assert (
            load_settings().ai.provider == "ollama" and not load_settings().ai.enabled
        )
        await send(a, p, "/theme")
        await p.press("down", "down", "enter")
        await settle(a, p)
        assert load_settings().ui.theme == "light" and a.theme == "textual-light"

    run(scenario, root)


def test_ui_cancels_ai_result(root, monkeypatch):
    settings = Settings()
    settings.ai.enabled = True
    settings.ai.provider = "ollama"
    settings.ai.model = "mock"
    started = asyncio.Event()
    finish = threading.Event()

    async def scenario(a, p):
        loop = asyncio.get_running_loop()

        def respond(*args):
            loop.call_soon_threadsafe(started.set)
            finish.wait(2)
            return '{"lines":["general:gaps_out=14"]}'

        monkeypatch.setattr(ai.AIProvider, "_request", respond)
        await send(a, p, "/suggest adjust gaps gently")
        assert not started.is_set()
        await p.press("down", "enter")
        assert await asyncio.wait_for(started.wait(), 1)
        await p.press("ctrl+c")
        finish.set()
        await settle(a, p)
        assert not a.draft and a.entries[-1][0] == "Cancelled"
        assert list(a.history) == ["/suggest"]

    run(scenario, root, settings)


@pytest.mark.parametrize(
    "notes, status",
    [
        (["SIMULATED"], None),
        (["COMPOSITOR RENDERED · PARTIAL"], "native host · rendered this session"),
        (
            ["Nested unavailable · test", "SIMULATED"],
            "last preview · simulation fallback",
        ),
    ],
)
def test_suspended_preview_cleanup(root, monkeypatch, notes, status):
    from subaru import viewer

    cleared = []
    monkeypatch.setattr(viewer, "kitty", lambda: True)
    monkeypatch.setattr(viewer, "thumbnails", lambda *_: [23])
    monkeypatch.setattr(viewer, "clear", cleared.extend)
    monkeypatch.setattr(
        "builtins.input", lambda _: (_ for _ in ()).throw(KeyboardInterrupt())
    )
    monkeypatch.setattr(session, "render", lambda *_: (root.with_suffix(".png"), notes))

    async def scenario(a, p):
        monkeypatch.setattr(a, "suspend", contextlib.nullcontext)
        previous = a.env[1]
        await send(a, p, "/preview")
        assert a.env[1] == (status or previous)
        await p.press("enter")
        assert cleared == [23] and a.input.has_focus

    run(scenario, root)


@pytest.mark.parametrize(
    "width,height", [(60, 20), (80, 24), (100, 30), (120, 40), (160, 50)]
)
def test_resize_keeps_composer_visible(root, width, height):
    async def scenario(a, p):
        for i in range(30):
            a.note("entry " + str(i))
        await p.resize_terminal(width, height)
        await p.pause(0.1)
        assert a.input.region.bottom < height and a.state.region.bottom == height
        assert a.scroll.scroll_y == a.scroll.max_scroll_y

    run(scenario, root)


def test_failed_save_retains_draft(root, monkeypatch):
    settings = Settings()
    settings.preview.auto_preview = False

    def fail(*args):
        raise OSError("disk full")

    monkeypatch.setattr(storage, "replace", fail)

    async def scenario(a, p):
        await send(a, p, "set gaps to 12")
        await send(a, p, "/apply")
        await p.press("down", "enter")
        await send(a, p, "APPLY")
        assert a.draft and a.entries[-1][0] == "disk full"

    run(scenario, root, settings)
    assert b"5" in root.read_bytes()


def test_backup_records_after_restore(root):
    storage.backup_file(root)
    root.write_text("general:gaps_out=17")
    storage.undo(root)
    result = session.analyze(root)
    assert not session.history(result.cfg.files)
    items = session.history(result.cfg.files, records=True)
    assert {p.suffix for _, _, p in items} == {".restored", ".pre-undo"}
    for _, link, path in items:
        assert isinstance(session.inspect_backup(result, link, path), list)


def test_live_editor_and_controls(root):
    from subaru.tui.editor import Editor

    async def scenario(a, p):
        await send(a, p, "/watch")
        assert a.active().kind == "live"
        w = a.live.work
        await p.press("enter", "right", "shift+right")
        await p.pause(0.24)
        await settle(a, p)
        assert w.analysis.cfg.effective["general.gaps_out"] == "11"
        await p.press("ctrl+z")
        await settle(a, p)
        assert not w.modified
        await p.press("ctrl+y")
        await settle(a, p)
        assert len(w.modified) == 1
        await p.press("r")
        await p.pause(0.2)
        await settle(a, p)
        assert not w.modified and not a.input.text
        await p.resize_terminal(60, 20)
        await send(a, p, "/files")
        await p.press("enter", "enter")
        assert isinstance(a.screen, Editor)
        await p.press("ctrl+f", "g", "a", "p", "s", "enter", "end", "0", "ctrl+s")
        await settle(a, p)
        assert b"50" in w.files[root].data and b"50" not in root.read_bytes()
        await p.press("escape")
        await send(a, p, "/diff")
        assert any("50" in line for line in a.reader)
        await p.press("escape")
        await send(a, p, "/exit")
        await p.press("enter")
        assert a.live
        await send(a, p, "/stop")
        await p.press("down", "down", "enter")
        await settle(a, p)
        assert a.live is None and not w.folder.exists()

    settings = Settings()
    settings.preview.enabled = False
    run(scenario, root, settings)


def test_live_external_and_confirmed_apply(root, monkeypatch):
    async def scenario(a, p):
        await send(a, p, "/watch")
        w = a.live.work
        f = w.files[root]
        monkeypatch.setattr(a, "terminal", contextlib.nullcontext)
        a.editor = "vim -n"

        def edit(argv, check):
            assert Path(argv[-1]) == f.draft and argv[0] == "vim"
            f.draft.write_bytes(f.data.replace(b"5", b"7"))
            return Mock(returncode=0)

        with monkeypatch.context() as context:
            context.setattr(session.subprocess, "run", edit)
            a.external(f, None)
        await p.pause(0.32)
        await send(a, p, "/apply")
        assert a.active().kind == "confirm"
        await p.press("enter")
        assert root.read_bytes() == f.original
        await send(a, p, "/apply")
        await p.press("down", "enter")
        a.fill("APPLY")
        await p.press("enter")
        await settle(a, p)
        assert a.live is None and root.read_bytes() == f.data
        assert session.storage.backups(root)[0].read_bytes() == f.original

    settings = Settings()
    settings.preview.enabled = False
    run(scenario, root, settings)


def test_live_toggle_color_and_safe_discard(root):
    root.write_text(
        "decoration:blur:enabled = false\ngeneral:col.active_border = rgb(123456) rgb(112233) 45deg\n"
    )

    async def scenario(a, p):
        await send(a, p, "/appearance blur")
        await p.press("space")
        await p.pause(0.24)
        await settle(a, p)
        assert a.analysis.cfg.effective["decoration.blur.enabled"] == "true"
        await send(a, p, "/appearance general")
        await p.press("enter", "enter", "right")
        await p.pause(0.24)
        await settle(a, p)
        assert (
            a.analysis.cfg.effective["general.col.active_border"]
            == "rgb(133456) rgb(112233) 45deg"
        )
        await p.press("escape", "escape")
        await send(a, p, "/discard")
        await p.press("enter")
        assert a.live and "false" in root.read_text()

    settings = Settings()
    settings.preview.enabled = False
    run(scenario, root, settings)


def test_try_draft_and_rollback(tmp_path, file_trial):
    target = tmp_path / "hyprland.conf"
    target.write_text("general:gaps_in=3\n")

    async def scenario(a, p):
        await send(a, p, "/check")
        a.review(session.Draft(a.base, target, b"general:gaps_in=7\n"))
        await send(a, p, "/try")
        assert a.prompt
        await send(a, p, "TRY")
        assert a.trial_tx and target.read_text() == "general:gaps_in=7\n"
        await p.press("enter")
        assert a.trial_tx
        await send(a, p, "/rollback")
        assert not a.trial_tx and target.read_text() == "general:gaps_in=3\n"

    run(scenario, target)


def test_shared_origin_browser_and_navigation(root):
    root.write_text("$g = 5\ngeneral:gaps_in=$g\ngeneral:gaps_out=$g\n")

    async def scenario(a, p):
        await send(a, p, "/options")
        a.fill("gaps_out")
        await p.pause()
        await p.press("enter", "end", "enter")
        assert "3 affected" in a.active().title
        await p.press("end", "enter")
        assert a.prompt and a.input.text == "5"
        await send(a, p, "12")
        assert (
            a.live.work.modified and a.analysis.cfg.effective["general.gaps_in"] == "12"
        )
        assert a.active().kind == "review"
        await p.resize_terminal(60, 20)
        assert a.focused is a.input and a.live.work.modified
        await send(a, p, "/diff")
        assert any("+$g = 12" in line for line in a.reader)

    settings = Settings()
    settings.preview.enabled = False
    run(scenario, root, settings, size=(120, 36))
    assert root.read_text().startswith("$g = 5")


def test_alias_and_terminal_background(root):
    async def scenario(a, p):
        assert a.screen.styles.background.ansi == -1
        await send(a, p, "/diagnostics")
        assert a.active().kind == "diagnostics"
        await p.press("escape", "slash", "c", "h", "k", "tab")
        assert a.input.text == "/check "
        await send(a, p, "/workspace")
        assert a.live and a.active().kind == "live"
        await send(a, p, "change outer gaps to 20")
        assert a.analysis.cfg.effective["general.gaps_out"] == "20"

    settings = Settings()
    settings.preview.enabled = False
    run(scenario, root, settings, size=(100, 30))


def test_keyboard_timeline_review_restore(root):
    from subaru import checkpoints
    from subaru.workspace import Workspace

    w = Workspace(root, root)
    with w.temp:
        w.adjust("general.gaps_out", "20", 0)
        w.commit(w.revision)

    async def scenario(a, p):
        await send(a, p, "/checkpoints")
        assert a.active().kind == "checkpoints" and "#001" in a.menu.content.plain
        await p.press("enter")
        await settle(a, p)
        assert a.active().kind == "checkpoint"
        await p.press("end", "up", "enter", "enter")
        assert "1 of 1" in a.active().title
        await p.resize_terminal(60, 20)
        await p.press("down", "enter")
        await settle(a, p)
        assert a.active().kind == "review" and "20" in root.read_text()
        await send(a, p, "/apply")
        await p.press("down", "enter")
        await send(a, p, "APPLY")
        assert "out = 5" in root.read_text()
        assert checkpoints.history()[0]["kind"] == "restore"

    settings = Settings()
    settings.preview.enabled = False
    run(scenario, root, settings, size=(120, 36))


def test_theme_preview_cancel(root, monkeypatch):
    monkeypatch.delenv("NO_COLOR", raising=False)

    async def scenario(a, p):
        await send(a, p, "/theme")
        await p.press("down", "down")
        assert a.theme == "textual-light" and load_settings().ui.theme == "subaru"
        await p.press("escape")
        assert a.theme == "textual-dark" and load_settings().ui.theme == "subaru"

    run(scenario, root, size=(120, 36))


def test_kitty_placements_are_bounded_and_scoped():
    from subaru.tui.graphics import Placements

    out = Mock()
    owned = Placements()
    frames = [(10, 5, 30, 12, b"x" * 9000), (44, 5, 30, 12, b"frame")]
    owned.update(out, frames)
    first = out.write.call_args.args[0]
    assert first.count("a=T") == 2 and first.count("m=1;") == 2
    assert "\033[6;11H" in first and "\033[6;45H" in first
    owned.update(out, frames)
    assert out.write.call_count == 1
    owned.update(out, frames[:1])
    assert out.write.call_args.args[0] == f"\033_Ga=d,d=I,i={owned.ids[1]},q=2\033\\"
    owned.update(out)
    assert out.write.call_args.args[0] == f"\033_Ga=d,d=I,i={owned.ids[0]},q=2\033\\"
    assert not owned.visible


def test_missing_executable_checkpoint_round_trip(root):
    from subaru import checkpoints

    keys = root.with_name("keys.conf")
    before = keys.read_bytes()

    async def apply(a, p):
        await send(a, p, "/apply")
        await p.press("down", "enter")
        await send(a, p, "APPLY")

    async def scenario(a, p):
        await send(a, p, "/errors")
        await p.press("enter", "enter")
        await settle(a, p)
        assert "Replace foot with kitty" in a.rows[0][0]
        await p.press("enter", "enter")
        await settle(a, p)
        assert b"kitty" in a.draft.data and keys.read_bytes() == before
        await apply(a, p)
        assert b"kitty" in keys.read_bytes()
        saved = checkpoints.history()[0]
        assert checkpoints.material(saved)[keys] == (before, keys.read_bytes())
        await send(a, p, "/history")
        await p.press("enter")
        await settle(a, p)
        await p.press("end", "enter")
        await settle(a, p)
        assert a.active().kind == "review"
        await apply(a, p)
        assert keys.read_bytes() == before
        assert checkpoints.history()[0]["parent"] == saved["id"]

    settings = Settings()
    settings.preview.enabled = False
    run(scenario, root, settings, size=(110, 32))
