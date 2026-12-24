"""Failure paths use private files, fake child streams and no physical outputs."""

import io
import json
import os
import struct
import subprocess
import sys
import threading
import time
from concurrent.futures import CancelledError
from pathlib import Path

import pytest
from PIL import Image

from eidolon import nested, storage
from eidolon.adapters.hyprland import machine, parse_config, run_checks
from eidolon.adapters.hyprland.geometry import screen
from eidolon.adapters.hyprland.loader import load_config
from eidolon.cli import main
from eidolon.settings import Preview
from eidolon.tui import session
from eidolon.workspace import Workspace


@pytest.fixture(autouse=True)
def private(tmp_path, monkeypatch):
    for key in ("CONFIG_HOME", "STATE_HOME", "RUNTIME_DIR"):
        monkeypatch.setenv("XDG_" + key, str(tmp_path))
    monkeypatch.setattr(machine, "query", lambda *_: None)


def test_cli_import_boundaries(tmp_path):
    path = tmp_path / "test.conf"
    path.write_text("general:gaps_in=5")
    code = """
import sys
from eidolon.cli import main
try:
    main(sys.argv[1:])
finally:
    print(sorted({m.partition('.')[0] for m in sys.modules}), file=sys.stderr)
"""
    for args in (["--help"], ["check", str(path), "--json"]):
        r = subprocess.run(
            [sys.executable, "-c", code, *args],
            capture_output=True,
            text=True,
            check=True,
        )
        for package in ("PIL", "textual", "httpx", "rich", "tree_sitter", "pydantic"):
            assert f"'{package}'" not in r.stderr
        if args[0] == "check":
            assert json.loads(r.stdout)["effective"]["general.gaps_in"] == "5"


def test_serialization_preserves_subtypes(tmp_path, capsys):
    path = tmp_path / "hyprland.conf"
    path.write_text("bind=SUPER,月,workspace,2\nmonitor=A,1280x720,0x0,1\n")
    assert main(["check", str(path), "--json"]) == 0
    result = json.loads(capsys.readouterr().out)
    bind, monitor = result["settings"]
    assert bind["key"] == "月" and bind["arg"] == "2"
    assert monitor["resolution"] == "1280x720"
    assert monitor["start_byte"] == path.read_bytes().index(b"monitor")
    assert result["findings"][0]["severity"] == "INFO"


def test_lookup_lifetime(monkeypatch, tmp_path):
    config = parse_config("exec=same\nbind=SUPER,Q,exec,same --flag\n")
    calls = []

    def lookup(name):
        calls.append(name)
        return None if len(calls) == 1 else "/bin/same"

    monkeypatch.setattr("shutil.which", lookup)
    assert [f.rule_id for f in run_checks(config, tmp_path)] == ["HYP-005"] * 2
    assert [f.rule_id for f in run_checks(config, tmp_path)] == ["HYP-OK"] * 2
    assert calls == ["same", "same"]


@pytest.mark.parametrize("expression", ["{{ 1 / 0 }}", "{{ 1 * nan }}", "{{ 4 + }}"])
def test_bad_arithmetic_never_becomes_effective(expression):
    cfg = parse_config(f"general:gaps_in=1\ngeneral:gaps_in={expression}")
    assert "general.gaps_in" not in cfg.effective
    assert cfg.settings[-1].reason == "Unresolved Hyprlang expression"


def test_transitive_expression_and_unbind():
    cfg = parse_config(
        "$a=2\n$b=$a\ngeneral:gaps_in={{ b + 1 }}\n"
        "bind=SUPER,Q,exec,'a,b'\nunbind=SUPER,Q"
    )
    assert cfg.settings[2].dependencies == ["b", "a"]
    assert cfg.effective["general.gaps_in"] == "3"
    assert cfg.binds[0].overridden and cfg.binds[0].arg == "'a,b'"


def test_lua_dynamic_branch_and_unicode_draft(tmp_path):
    root = tmp_path / "hyprland.lua"
    root.write_text(
        'local t={n=4}\nif os.getenv("OTHER") then t.n=7 end\n'
        'local label="🌙"; hl.config({general={gaps_out=3,gaps_in=t.n}})\n'
    )
    cfg = load_config(root)
    assert "general.gaps_in" not in cfg.effective
    w = Workspace(root)
    with w.temp:
        w.adjust("general.gaps_out", "9", 0)
        assert w.files[root].data == root.read_bytes().replace(b"out=3", b"out=9")
        with pytest.raises(ValueError, match="Draft changed"):
            w.adjust("general.gaps_out", "2", 0)
        assert w.revision == 1
        assert b"out=3" in root.read_bytes()


@pytest.mark.parametrize("kind", ["single", "many", "undo", "recover"])
def test_competing_transactions(tmp_path, kind):
    path = tmp_path / "config"
    path.write_bytes(b"old")
    with storage._transaction(), pytest.raises(BlockingIOError):
        if kind == "single":
            storage.replace(path, b"new", b"old", lambda: None)
        elif kind == "many":
            storage.replace_many({path: (b"old", b"new")}, lambda: None)
        elif kind == "undo":
            storage.undo(path)
        else:
            storage.recover(b"[]")
    assert path.read_bytes() == b"old"
    assert not storage.backups(path)


def test_changed_stage_is_not_published(tmp_path):
    path = tmp_path / "config"
    path.write_bytes(b"old")

    def tamper():
        next(tmp_path.glob(".eidolon-*")).write_bytes(b"other")

    with pytest.raises(ValueError, match="Staged"):
        storage.replace(path, b"approved", b"old", tamper)
    assert path.read_bytes() == b"old" and not storage.backups(path)


@pytest.mark.parametrize("invalid", [[], [{}], [{"staged": [True, 1]}], None])
def test_invalid_journal_is_retained(invalid):
    record = storage.journal()
    record.parent.mkdir(mode=0o700)
    record.write_text(json.dumps(invalid))
    record.chmod(0o600)
    with pytest.raises(ValueError, match="Invalid recovery"):
        storage.recover(record.read_bytes())
    assert record.exists()


def test_private_journal_and_pending_writes(tmp_path):
    path = tmp_path / "target"
    path.write_bytes(b"old")
    record = storage.journal()
    record.parent.mkdir(mode=0o700)
    record.write_text("[]")
    record.chmod(0o644)
    with pytest.raises(PermissionError):
        storage.read_journal()
    with pytest.raises(ValueError, match="Pending recovery"):
        storage.replace(path, b"new", b"old", lambda: None)
    assert path.read_bytes() == b"old"
    record.unlink()
    record.symlink_to(path)
    with pytest.raises(PermissionError):
        storage.read_journal()


def test_recovery_refuses_same_bytes_on_different_inode(tmp_path, monkeypatch):
    a, b = tmp_path / "a", tmp_path / "b"
    for p in (a, b):
        p.write_bytes(b"old")
    rename = os.replace

    def interrupt(src, dest):
        if dest == b:
            raise KeyboardInterrupt
        rename(src, dest)

    monkeypatch.setattr(os, "replace", interrupt)
    with pytest.raises(KeyboardInterrupt):
        storage.replace_many({p: (b"old", b"new") for p in (a, b)}, lambda: None)
    replacement = tmp_path / "replacement"
    replacement.write_bytes(b"new")
    replacement.replace(a)
    assert storage.journal().stat().st_mode & 0o777 == 0o600
    assert any("Unresolved" in row for row in storage.recover(storage.read_journal()))
    assert storage.journal().exists()
    assert a.read_bytes() == b"new" and b.read_bytes() == b"old"


def test_draft_save_failure_removes_stage(tmp_path, monkeypatch):
    root = tmp_path / "a.conf"
    root.write_text("general:gaps_out=5")
    w = Workspace(root)
    with w.temp:

        def fail(*_):
            raise PermissionError("denied")

        monkeypatch.setattr(os, "replace", fail)
        with pytest.raises(PermissionError):
            w.adjust("general.gaps_out", "9", 0)
        assert list(w.folder.iterdir()) == [w.files[root].draft]
        assert not w.modified and w.revision == 0


def test_editor_replacement_link(tmp_path, monkeypatch):
    root = tmp_path / "config"
    root.write_bytes(b"original")

    def edit(args, check):
        draft = Path(args[-1])
        draft.unlink()
        draft.symlink_to(root)
        return subprocess.CompletedProcess(args, 0)

    monkeypatch.setattr(subprocess, "run", edit)
    with pytest.raises(ValueError, match="link"):
        session.editor_bytes("vim", root, 2, root.read_bytes())
    assert root.read_bytes() == b"original"


@pytest.fixture
def scene(monkeypatch):
    monkeypatch.setattr(nested, "missing", lambda: None)
    monkeypatch.setattr(nested.gpu, "candidates", lambda _: ["/dev/dri/renderD128"])
    layout = [screen("", "640x360", "0x0", "1")]
    s = nested.LiveScene(
        layout, Image.new("RGB", (10, 10)), Preview(), threading.Event()
    )
    yield s
    s.close()
    assert not s.folder.exists()


def test_child_eof_timeout_and_cancel(scene):
    scene.proc = subprocess.Popen(
        [sys.executable, "-c", "import sys; sys.stdin.read()"],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
    )
    proc = scene.proc
    with pytest.raises(TimeoutError):
        scene.read(1, time.monotonic() + 0.01)
    scene.cancel.set()
    with pytest.raises(CancelledError):
        scene.read(1, time.monotonic() + 1)
    scene.cancel.clear()
    proc.stdin.close()
    with pytest.raises(RuntimeError, match="exited"):
        scene.read(1, time.monotonic() + 2)
    scene.close()
    assert proc.poll() == 0 and proc.stdout.closed


def test_frame_protocol_rejects_identity_change(scene, monkeypatch):
    buf = io.BytesIO()
    Image.new("RGB", (640, 360)).save(buf, "PNG")
    png = buf.getvalue()

    length = len(png)

    def send(pid, size=length):
        head = json.dumps(["private", pid, size, 0.1, 0.2, 0.3]).encode()
        stream = io.BytesIO(struct.pack("!I", len(head)) + head + png)
        monkeypatch.setattr(scene, "read", lambda n, _: stream.read(n))
        return scene.frame(0)

    with pytest.raises(ValueError, match="identity"):
        send(True)
    assert send(1) == png
    with pytest.raises(RuntimeError, match="identity"):
        send(2)
    with pytest.raises(ValueError, match="size"):
        send(1, 25 << 20)


@pytest.mark.parametrize(
    "data", [[{"name": []}], [None], [{"name": "X", "availableModes": [42]}]]
)
def test_malformed_monitor_inventory(monkeypatch, data):
    monkeypatch.setattr(machine, "query", lambda *_: data)
    assert machine.monitors() is None


def test_unsafe_state_directory(tmp_path):
    record = storage.journal()
    record.parent.mkdir(mode=0o700)
    record.parent.chmod(0o777)
    with pytest.raises(PermissionError, match="Unsafe"):
        storage.replace_many({}, lambda: None)


def test_non_regular_input(tmp_path):
    pipe = tmp_path / "pipe"
    os.mkfifo(pipe)
    with pytest.raises(ValueError, match="regular"):
        storage.read_config(pipe)


def test_no_alias_to_changed_file(tmp_path):
    real = tmp_path / "config.conf"
    real.write_bytes(b"general:gaps_in=5")
    link = tmp_path / "link.conf"
    link.symlink_to(real)
    cfg = load_config(link, link)
    assert cfg.effective["general.gaps_in"] == "5"
    with pytest.raises(ValueError):
        storage.read_config(link)


def test_unavailable_ai_extra(monkeypatch):
    from eidolon import ai
    from eidolon.settings import AI

    monkeypatch.setitem(sys.modules, "httpx", None)
    settings = AI(enabled=True, provider="ollama", model="test")
    ok, message = ai.get_provider(settings).test_connection()
    assert not ok and "eidolon[ai]" in message
    with pytest.raises(ValueError, match=r"eidolon\[ai\]"):
        ai.local_models(settings)


def test_disabled_or_ambiguous_config(tmp_path, capsys):
    folder = tmp_path / "hypr"
    folder.mkdir()
    for ext in ("lua", "conf"):
        (folder / f"hyprland.{ext}").touch()
    assert main(["check", "--json"]) == 1
    assert (
        "Multiple configuration roots" in json.loads(capsys.readouterr().out)["error"]
    )
    assert main(["check", "--no-color"]) == 1
    assert "Multiple configuration roots" in capsys.readouterr().out


def test_malformed_frame_header(scene, monkeypatch):
    monkeypatch.setattr(scene, "read", lambda *_: struct.pack("!I", 1025))
    with pytest.raises(ValueError, match="header"):
        scene.frame(0)
