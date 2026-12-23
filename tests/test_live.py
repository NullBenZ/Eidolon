"""Live integration with temporary source trees. GPU acceptance is opt-in."""

import os
import threading
import time

import pytest

from eidolon import live, nested, storage
from eidolon.adapters.hyprland import machine
from eidolon.settings import Preview
from eidolon.tui.appearance import channel
from eidolon.workspace import Workspace


@pytest.fixture(autouse=True)
def private(tmp_path, monkeypatch):
    for name in ("CONFIG_HOME", "STATE_HOME", "RUNTIME_DIR"):
        monkeypatch.setenv("XDG_" + name, str(tmp_path))
    monkeypatch.setattr(machine, "query", lambda *_: None)


@pytest.fixture
def root(tmp_path):
    path = tmp_path / "hyprland.conf"
    path.write_text(
        "monitor=,960x600,0x0,1\n$g = 5\ngeneral {\n gaps_out = 5 # comment\n gaps_in = $g\n}\nsource = style.conf\n"
    )
    path.with_name("style.conf").write_text(
        "decoration:rounding = 0\ndecoration:shadow:range = $g\n"
    )
    return path


@pytest.fixture
def workspace(root):
    work = Workspace(root)
    yield work
    work.temp.cleanup()


def wait(check):
    deadline = time.monotonic() + 5
    while not check():
        if time.monotonic() > deadline:
            pytest.fail("Live state did not converge")
        time.sleep(0.01)


def test_alias_nested_sources_and_new_dependencies(root):
    other = root.with_name("other.conf")
    other.symlink_to("style.conf")
    root.write_text(root.read_text() + "source = other.conf\n")
    work = Workspace(other, root)
    assert len(work.files) == 2 and len(work.analysis.cfg.files) == 3
    style = work.files[other.resolve()]
    extra = root.with_name("included.conf")
    extra.write_text("general:border_size = 3\n")
    style.draft.write_text("source = included.conf\n")
    work.sync()
    assert work.files[extra].original == extra.read_bytes()
    assert work.analysis.cfg.effective["general.border_size"] == "3"
    other.unlink()
    other.symlink_to(extra)
    with pytest.raises(ValueError, match="conflict"):
        work.commit(work.revision)


def test_source_preservation_and_session_history(workspace, root):
    w = workspace
    w.adjust("general.gaps_out", "20", 0)
    w.adjust("decoration.rounding", "16", 1)
    assert len(w.modified) == 2 and b" gaps_out = 20 # comment" in w.files[root].data
    assert w.review()[0] == 2 and len(w.review()[3]) == 2
    with pytest.raises(ValueError, match="Draft changed"):
        w.commit(1)
    w.undo()
    assert len(w.modified) == 1
    w.undo()
    assert not w.modified
    w.undo(True)
    assert len(w.modified) == 1 and w.revision == 5
    with pytest.raises(ValueError, match="decoration.shadow.range"):
        w.adjust("general.gaps_in", "3", 5)
    assert b"gaps_out = 5" in root.read_bytes()
    w.save({root: w.files[root].original}, w.revision)
    assert not w.modified and not w.future


def test_lua_module_and_dynamic_sources(tmp_path):
    root = tmp_path / "hyprland.lua"
    root.write_text('hl.config({general={gaps_out=10}})\nrequire("style")')
    style = tmp_path / "style.lua"
    style.write_text(
        'hl.config({general={gaps_out = 5, col={active_border="rgb(abcdef)"}}, decoration={rounding=3+1}}) -- preserve'
    )
    w = Workspace(root)
    w.adjust("general.gaps_out", "22", 0)
    w.adjust("general.col.active_border", "rgba(123456ff)", 1)
    assert w.files[style].data == style.read_bytes().replace(b"= 5", b"= 22").replace(
        b"rgb(abcdef)", b"rgba(123456ff)"
    )
    with pytest.raises(ValueError):
        w.adjust("decoration.rounding", "7", 2)
    w.files[style].draft.write_text("hl.config({general={gaps_out=compute()}})")
    w.sync()
    with pytest.raises(ValueError, match="dynamic"):
        live.visual_state(w.analysis)
    w.files[style].draft.write_text("hl.config({")
    w.sync()
    with pytest.raises(ValueError, match="syntax"):
        live.visual_state(w.analysis)


def test_only_one_gradient_stop_changes(workspace, root):
    value = "rgb(aabbee)   rgba(112233cc)  42deg"
    w = workspace
    w.save(
        {
            root: root.read_bytes()
            + f"general:col.active_border = {value} # end\n".encode()
        },
        0,
    )
    new = channel(value, 1, 3, 5)
    w.adjust("general.col.active_border", new, 1)
    assert b"rgb(aabbee)   rgba(112233d1)  42deg # end" in w.files[root].data
    with pytest.raises(ValueError):
        w.adjust("general.col.active_border", "rgba(invalid)", 2)


def test_watcher_invalid_recovery_and_rename(workspace, root):
    w = workspace
    p = live.Live(w, Preview(backend="simulated", live_window=False, debounce_ms=80))
    f = w.files[root]
    p.thread.start()
    try:
        wait(lambda: p.current == 0)
        original = (p.folder / "Draft.png").read_bytes()
        for i in range(5, 25):
            temp = f.draft.with_suffix(".part")
            temp.write_bytes(f.data.replace(b"out = 5", f"out = {i}".encode()))
            temp.replace(f.draft)
        wait(lambda: p.current == 1)
        assert w.revision == 1 and p.frames == 2 and b"out = 24" in f.data
        good = (p.folder / "Draft.png").read_bytes()
        assert good != original
        f.draft.write_bytes(f.data.replace(b"out = 24", b"out = -4"))
        wait(lambda: p.state == "Invalid draft")
        assert (
            p.current == 1
            and p.frames == 2
            and (p.folder / "Draft.png").read_bytes() == good
        )
        f.draft.unlink()
        wait(lambda: p.state == "Stale")
        f.draft.write_bytes(f.original)
        wait(lambda: p.state == "Ready" and p.frames == 3)
        f.draft.write_bytes(
            f.original + b"# noise\nbind = SUPER,T,exec,no_such_executable_xyz\n"
        )
        wait(lambda: p.current == 5)
        assert p.frames == 3 and w.analysis.subset("errors")
        assert p.thread.is_alive()
    finally:
        p.close()
    assert not p.folder.exists() and not p.thread.is_alive() and p.state == "Stopped"


def test_superseded_capture_rejected(workspace, root, monkeypatch):
    p = live.Live(workspace, Preview(live_window=False))
    entered = threading.Event()
    release = threading.Event()

    def render(*args):
        entered.set()
        release.wait(3)
        return b"obsolete"

    monkeypatch.setattr(p, "render", render)
    worker = threading.Thread(target=p.update)
    worker.start()
    assert entered.wait(2)
    workspace.adjust("general.gaps_out", "20", 0)
    release.set()
    worker.join()
    assert (
        p.state == "Stale" and p.current == -1 and not (p.folder / "Draft.png").exists()
    )
    p.close()


def test_bounded_restarts_keep_drafts(workspace, monkeypatch):
    scenes = []

    class Broken:
        def __init__(self, *args):
            scenes.append(self)

        def render(self, *args):
            raise RuntimeError("lost private socket")

        def close(self):
            self.closed = True

    monkeypatch.setattr(nested, "LiveScene", Broken)
    monkeypatch.setattr(nested, "missing", lambda: None)
    p = live.Live(workspace, Preview(backend="nested", live_window=False))
    workspace.adjust("general.gaps_out", "12", 0)
    p.update()
    assert len(scenes) == 3 and all(s.closed for s in scenes)
    assert p.state == "Failed" and workspace.modified and p.current == -1
    p.close()


def test_draft_link_rejected(workspace, root):
    f = workspace.files[root]
    f.draft.unlink()
    f.draft.symlink_to(root)
    with pytest.raises(ValueError, match="Linked draft"):
        workspace.sync()
    with pytest.raises(ValueError):
        workspace.adjust("general.gaps_out", "20", workspace.revision)
    assert root.read_bytes() == f.original


def test_file_identity_rechecked(workspace, root):
    workspace.adjust("general.gaps_out", "20", 0)
    temp = root.with_suffix(".new")
    temp.write_bytes(root.read_bytes())
    temp.replace(root)
    with pytest.raises(ValueError, match="External conflict"):
        workspace.commit(1)
    assert not storage.backups(root)


def test_multi_file_success_and_restore(workspace):
    w = workspace
    w.adjust("general.gaps_out", "40", 0)
    w.adjust("decoration.rounding", "16", 1)
    backups = w.commit(2)
    assert len(backups) == 2 and not storage.journal().exists()
    for f in w.modified:
        assert f.real.read_bytes() == f.data
        storage.undo(f.link)
        assert f.real.read_bytes() == f.original


def test_staging_and_permission_failure(root, monkeypatch):
    style = root.with_name("style.conf")
    writes = {p: (p.read_bytes(), b"# new") for p in (root, style)}
    style.chmod(0o400)
    with pytest.raises(PermissionError):
        storage.replace_many(writes, lambda: None)
    style.chmod(0o600)
    write = storage._write

    def fail(stream, data):
        if data == b"# new" and stream.name:
            raise OSError("disk full")
        write(stream, data)

    monkeypatch.setattr(storage, "_write", fail)
    with pytest.raises(OSError, match="disk full"):
        storage.replace_many(writes, lambda: None)
    assert all(
        p.read_bytes() == data[0] and not storage.backups(p)
        for p, data in writes.items()
    )


@pytest.mark.parametrize("mode", ["failure", "interrupt", "concurrent"])
def test_journal_recovery(root, monkeypatch, mode):
    style = root.with_name("style.conf")
    writes = {p: (p.read_bytes(), b"# new") for p in (root, style)}
    replace = os.replace

    def fail(src, dest):
        if dest == style:
            if mode == "interrupt":
                raise KeyboardInterrupt()
            if mode == "concurrent":
                root.write_bytes(b"external")
            raise OSError("disk error")
        replace(src, dest)

    monkeypatch.setattr(os, "replace", fail)
    with pytest.raises(KeyboardInterrupt if mode == "interrupt" else RuntimeError):
        storage.replace_many(writes, lambda: None)
    assert style.read_bytes() == writes[style][0]
    record = storage.journal()
    if mode == "concurrent":
        assert root.read_bytes() == b"external" and record.exists()
        assert any("Unresolved" in s for s in storage.recover(record.read_bytes()))
        return
    if mode == "interrupt":
        assert record.exists() and root.read_bytes() == b"# new"
        with pytest.raises(ValueError, match="changed"):
            storage.recover(b"[]")
        storage.recover(record.read_bytes())
    assert root.read_bytes() == writes[root][0] and not record.exists()


def test_checked_insertions_and_gradient_preserve_source(workspace, tmp_path):
    w = workspace
    w.adjust("decoration.blur.enabled", "true", 0, True)
    assert w.analysis.cfg.effective["decoration.blur.enabled"] == "true"
    with pytest.raises(ValueError, match="absent"):
        w.adjust("decoration.blur.enabled", "false", 1, True)
    path = tmp_path / "hyprland.lua"
    path.write_text(
        'hl.config({general={col={active_border={ colors={"rgb(112233)", "rgb(445566)"},angle=40 }}}})'
    )
    lua = Workspace(path)
    lua.adjust("general.col.active_border", "rgb(112233) rgb(4455ff) 40deg", 0)
    assert lua.files[path].data == path.read_bytes().replace(b"445566", b"4455ff")
    lua.adjust("decoration.rounding", "14", 1, True)
    assert lua.analysis.cfg.effective["decoration.rounding"] == "14"


def test_watch_original_permissions_and_missing_dependency(workspace, root):
    w = workspace
    p = live.Live(w, Preview(enabled=False, live_window=False, debounce_ms=50))
    p.thread.start()
    try:
        wait(lambda: p.state == "Disabled")
        f = w.files[root]
        f.draft.write_bytes(f.data + b"source=absent.conf\n")
        wait(lambda: w.revision == 1)
        assert w.analysis.cfg.sources[-1].problem
        root.write_text("external save")
        wait(lambda: p.state == "Stale")
        assert "conflict" in p.status.lower() and f.data.endswith(b"absent.conf\n")
    finally:
        p.close()


def test_scene_timeout_cancel_and_changed_identity(monkeypatch):
    import json
    import struct
    from concurrent.futures import CancelledError

    scene = nested.LiveScene.__new__(nested.LiveScene)
    scene.cancel = threading.Event()
    with pytest.raises(TimeoutError):
        scene.read(4, time.monotonic() - 1)
    scene.cancel.set()
    with pytest.raises(CancelledError):
        scene.read(4, time.monotonic() + 1)
    scene.identity = ("child", 4)
    encoded = json.dumps(["other", 7, 400, 0, 0, 0]).encode()
    chunks = iter([struct.pack("!I", len(encoded)), encoded])
    monkeypatch.setattr(scene, "read", lambda *_: next(chunks))
    with pytest.raises(RuntimeError, match="identity"):
        scene.frame(time.monotonic() + 1)


def test_missing_preview_recovery_and_manual_refresh(workspace, monkeypatch):
    monkeypatch.setattr(nested, "missing", lambda: "No native host")
    p = live.Live(workspace, Preview(backend="auto", live_window=False))
    try:
        p.update()
        assert p.backend == "Simulated" and "No native host" in p.detail
        before = p.frames
        p.update()
        assert p.frames == before
        p.update(force=True)
        assert p.frames == before + 1
    finally:
        p.close()


def test_interrupted_application_rejects_corrupt_backup(root, monkeypatch):
    style = root.with_name("style.conf")
    writes = {p: (p.read_bytes(), b"# changed") for p in (root, style)}
    replace = os.replace

    def stop(src, dest):
        if dest == style:
            raise KeyboardInterrupt()
        replace(src, dest)

    monkeypatch.setattr(os, "replace", stop)
    with pytest.raises(KeyboardInterrupt):
        storage.replace_many(writes, lambda: None)
    backup = storage.backups(root)[0]
    backup.write_bytes(b"corrupt")
    record = storage.journal()
    result = storage.recover(record.read_bytes())
    assert record.exists() and any("Unresolved" in line for line in result)
    assert root.read_bytes() == b"# changed"


def test_generated_lua_and_unsupported_values_stay_manual(tmp_path):
    root = tmp_path / "hyprland.lua"
    root.write_text("for i=1,2 do hl.config({general={gaps_out=4}}) end")
    w = Workspace(root)
    with pytest.raises(ValueError, match="Indirect"):
        w.adjust("general.gaps_out", "8", 0)
    with pytest.raises(ValueError):
        w.adjust("general.gaps_out", "2\nexec=touch", 0)
    assert not w.modified
