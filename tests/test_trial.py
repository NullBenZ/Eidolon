import os
import signal
import subprocess
import sys
import time

import pytest

from eidolon import storage, trial
from eidolon.tui.session import Draft, analyze

OLD = b"general:gaps_in=3\n"
NEW = b"general:gaps_in=5\n"


@pytest.fixture
def target(tmp_path, monkeypatch, file_trial):
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path))
    p = tmp_path / "hyprland.conf"
    p.write_bytes(OLD)
    p.chmod(0o640)
    return p


def begin(p):
    d = Draft(analyze(p), p, NEW)
    return trial.start(d.base, d.analysis, 5)


def test_confirmation_and_lock(target):
    tx = begin(target)
    assert target.read_bytes() == NEW
    with pytest.raises(ValueError, match="Stale"):
        trial.finish("wrong", True)
    with pytest.raises(ValueError, match="Pending"):
        storage.replace(target, OLD, NEW, lambda: None)
    trial.finish(tx["id"], True)
    assert target.read_bytes() == NEW and not storage.journal().exists()
    assert trial.history()[0]["state"] == "confirmed"


def test_watchdog_lost(target):
    tx = begin(target)
    os.kill(tx["pid"], signal.SIGKILL)
    for i in range(100):
        if not trial.active(tx):
            break
        time.sleep(0.02)
    assert trial.recover("startup")
    assert not trial.recover("startup")
    assert target.read_bytes() == OLD and target.stat().st_mode & 0o777 == 0o640


@pytest.mark.parametrize("death", [signal.SIGTERM, signal.SIGKILL, signal.SIGHUP, None])
def test_timeout_without_controller(target, death):
    code = """import sys,time
from pathlib import Path
from tests.test_trial import begin
print(begin(Path(sys.argv[1]))['id'],flush=True)
time.sleep(10)"""
    with subprocess.Popen(
        [sys.executable, "-c", code, str(target)], stdout=subprocess.PIPE
    ) as parent:
        assert parent.stdout.readline().strip() and target.read_bytes() == NEW
        if death:
            parent.send_signal(death)
            parent.wait(timeout=3)
        for _ in range(160):
            if not storage.journal().exists():
                break
            time.sleep(0.05)
        if parent.poll() is None:
            parent.terminate()
    assert target.read_bytes() == OLD
    assert trial.history()[0]["state"] == "rolled back"


@pytest.mark.parametrize(
    "change",
    [b"exec=anything", b"monitor=A,disable", b"plugin=bad", b"general:gaps_in=99999"],
)
def test_policy(target, change):
    d = Draft(analyze(target), target, NEW + change)
    with pytest.raises(ValueError):
        trial.start(d.base, d.analysis)
    assert target.read_bytes() == OLD


def test_duplicate_conflict_and_retry(target):
    tx = begin(target)
    with pytest.raises(ValueError, match="Pending"):
        storage.replace_many({}, lambda: None)
    target.write_bytes(b"external")
    with pytest.raises(ValueError):
        trial.finish(tx["id"], True)
    assert "Unresolved" in trial.recover("rollback")[0]
    assert target.read_bytes() == b"external"
    assert storage.journal().exists()
    target.write_bytes(OLD)
    assert trial.recover("recover")
    assert not storage.journal().exists()


def test_missing_worker(target, monkeypatch):
    d = Draft(analyze(target), target, NEW)
    monkeypatch.setattr(sys, "executable", "/bin/false")
    with pytest.raises((RuntimeError, OSError)):
        trial.start(d.base, d.analysis)
    assert target.read_bytes() == OLD


def test_inherited_desktop_isolated(request, monkeypatch):
    monkeypatch.setenv("HYPRLAND_INSTANCE_SIGNATURE", "desktop")
    monkeypatch.setattr(trial.machine, "query", lambda *_: pytest.fail("desktop IPC"))
    target = request.getfixturevalue("target")
    tx = begin(target)
    try:
        assert tx["compositor"] is None
    finally:
        trial.finish(tx["id"])
    assert target.read_bytes() == OLD


def test_wrong_watched_root_rejected(target, monkeypatch):
    draft = Draft(analyze(target), target, NEW)
    other = target.with_name("active.conf")
    other.write_bytes(OLD)
    monkeypatch.setenv("HYPRLAND_INSTANCE_SIGNATURE", "desktop")
    monkeypatch.setattr(trial.machine, "pid", os.getpid)
    monkeypatch.setattr(trial.machine, "watched", lambda paths: other)
    monkeypatch.setattr(trial, "verify", lambda *_: pytest.fail("unexpected peer access"))
    with pytest.raises(ValueError, match="watched root"):
        trial.start(draft.base, draft.analysis)
    assert target.read_bytes() == other.read_bytes() == OLD
    assert not storage.journal().exists()


def test_untrusted_compositor(target, monkeypatch):
    monkeypatch.setenv("HYPRLAND_INSTANCE_SIGNATURE", "bad")
    monkeypatch.setattr(trial.machine, "pid", lambda: None)
    with pytest.raises(ValueError, match="verify"):
        begin(target)
    assert target.read_bytes() == OLD


def test_multi_file_trial(target):
    from eidolon.workspace import Workspace

    style = target.with_name("style.conf")
    style.write_bytes(b"decoration:rounding=2\n")
    target.write_bytes(OLD + b"source=style.conf\n")
    saved = [f.read_bytes() for f in [target, style]]
    w = Workspace(target)
    try:
        w.adjust("general.gaps_in", "8", 0)
        w.adjust("decoration.rounding", "7", 1)
        tx = trial.start(w.base, w.analysis)
        assert len(tx["entries"]) == 2
        assert [f.read_bytes() for f in [target, style]] != saved
        trial.recover("rollback")
        assert [f.read_bytes() for f in [target, style]] == saved
    finally:
        w.temp.cleanup()


def test_symlink_swap_and_stale_record(target):
    tx = begin(target)
    other = target.with_name("other.conf")
    other.write_bytes(b"external")
    target.unlink()
    target.symlink_to(other)
    assert "Unresolved" in trial.finish(tx["id"])[0]
    assert target.is_symlink() and other.read_bytes() == b"external"
    storage.journal().write_bytes(b'{"id":"corrupt","entries":[]}')
    with pytest.raises(ValueError):
        trial.recover("startup")


def test_cli_explicit_keep_and_blank(target):
    cmd = [
        sys.executable,
        "-m",
        "eidolon.cli",
        "try",
        str(target),
        "--editor",
        "sed -i s/=3/=5/",
        "--timeout",
        "5",
    ]
    result = subprocess.run(
        cmd, input="TRY\n\n", capture_output=True, text=True, timeout=15, check=False
    )
    assert "Temporary configuration" in result.stdout and target.read_bytes() == OLD
    subprocess.run(
        cmd, input="TRY\nK\n", capture_output=True, text=True, timeout=15, check=True
    )
    assert target.read_bytes() == NEW


def test_watchdog_pipe_failure(target, monkeypatch):
    d = Draft(analyze(target), target, NEW)

    def lost(*args):
        return [], [], []

    monkeypatch.setattr(trial.select, "select", lost)
    with pytest.raises(RuntimeError, match="unavailable"):
        trial.start(d.base, d.analysis)
    assert target.read_bytes() == OLD


def test_lost_verified_peer(target, monkeypatch):
    monkeypatch.setattr(
        trial,
        "compositor",
        lambda root: [
            str(target.with_name("gone.sock")),
            os.getpid(),
            trial.process(os.getpid()),
            [0, 0],
        ],
    )
    with pytest.raises(RuntimeError):
        begin(target)
    assert target.read_bytes() == OLD


def test_first_publish_failure_releases_journal(target, monkeypatch):
    rename = os.replace

    def fail_first(src, dest):
        if dest == target:
            raise OSError("write failed")
        rename(src, dest)

    monkeypatch.setattr(os, "replace", fail_first)
    with pytest.raises(RuntimeError, match="write failed"):
        storage.replace_many({target: (OLD, NEW)}, lambda: None)
    assert target.read_bytes() == OLD
    assert not storage.journal().exists()


def test_trial_refuses_changed_permissions(target):
    tx = begin(target)
    target.chmod(0o600)
    assert trial.finish(tx["id"])[0].startswith("Unresolved")
    assert target.read_bytes() == NEW
    target.chmod(0o640)
    assert trial.recover("recover")[0].startswith("Restored")
    assert target.read_bytes() == OLD


def test_controller_disconnect_before_apply(target, monkeypatch):
    watchdog = trial.Watchdog({"id": "a" * 32})
    monkeypatch.setattr(trial.select, "select", lambda *_: ([], [], []))
    with pytest.raises(RuntimeError, match="disconnected"):
        storage.replace_many({target: (OLD, NEW)}, lambda: None, watchdog)
    assert target.read_bytes() == OLD and not storage.journal().exists()


def test_cli_status_rollback_and_history(target, capsys):
    from eidolon.cli import main

    tx = begin(target)
    assert main(["status"]) == 0
    assert tx["id"] in capsys.readouterr().out
    assert main(["rollback"]) == 0
    assert target.read_bytes() == OLD
    assert main(["history"]) == 0
    assert "rolled back" in capsys.readouterr().out
    assert main(["recover"]) == 0
    assert "No pending transaction" in capsys.readouterr().out


@pytest.mark.parametrize("damage", ["chmod", "backup", "hardlink"])
def test_confirm_rechecks_staged_permissions_and_backup(target, damage):
    from pathlib import Path

    tx = begin(target)
    backup = Path(tx["entries"][0]["backup"])
    alias = target.with_name("alias")
    if damage == "chmod":
        target.chmod(0o600)
    elif damage == "backup":
        backup.write_bytes(b"corrupt")
    else:
        alias.hardlink_to(target)
    with pytest.raises(ValueError):
        trial.finish(tx["id"], True)
    assert trial.record()["state"] == "pending"
    assert target.read_bytes() == NEW
    target.chmod(0o640)
    alias.unlink(missing_ok=True)
    backup.write_bytes(OLD)
    assert trial.recover("rollback")[0].startswith("Restored")
    assert target.read_bytes() == OLD


def test_interrupted_write_recover_through_cli(target, monkeypatch):
    from eidolon.cli import main

    sync = storage._sync

    def crash_after_publish(folder):
        if folder == target.parent and target.read_bytes() == NEW:
            raise KeyboardInterrupt
        sync(folder)

    monkeypatch.setattr(storage, "_sync", crash_after_publish)
    with pytest.raises(KeyboardInterrupt):
        storage.replace_many({target: (OLD, NEW)}, lambda: None)
    assert target.read_bytes() == NEW
    assert trial.recover("status") == ["Interrupted save · use eidolon recover"]
    assert not trial.recover("startup")
    assert main(["recover"]) == 0
    assert target.read_bytes() == OLD and not storage.journal().exists()


def test_no_confirmation_after_deadline(target, monkeypatch):
    tx = begin(target)
    monkeypatch.setattr(trial, "clock", lambda: tx["deadline"])
    with pytest.raises(ValueError, match="Expired"):
        trial.finish(tx["id"], True)
    assert trial.remaining(tx) == 0
    trial.recover("startup")
    assert target.read_bytes() == OLD


def test_durable_confirm_survives_history_failure(target, monkeypatch):
    tx = begin(target)
    save = storage.save_record

    def fail_history(path, data):
        if path.name == "history.json":
            raise OSError("disk full")
        save(path, data)

    with monkeypatch.context() as ctx:
        ctx.setattr(storage, "save_record", fail_history)
        with pytest.raises(OSError, match="disk full"):
            trial.finish(tx["id"], True)
    assert trial.record()["state"] == "confirmed"
    assert trial.recover("startup") == ["Already confirmed"]
    assert target.read_bytes() == NEW and trial.history()[0]["state"] == "confirmed"


@pytest.mark.parametrize("reply", [b"rejected", b"ok"])
def test_private_reload_rejects_errors(target, monkeypatch, reply):
    pid = os.getpid()
    monkeypatch.setenv("HYPRLAND_INSTANCE_SIGNATURE", "test")
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(target.parent))
    monkeypatch.setattr(trial.machine, "pid", lambda: pid)
    monkeypatch.setattr(trial.machine, "watched", lambda paths: paths[0])
    socket = target.parent / "hypr/test/.socket.sock"
    socket.parent.mkdir(parents=True)
    socket.touch()
    requests = []

    def verify(path, peer, request=None):
        assert str(path) == str(socket) and peer == pid
        requests.append(request)
        return reply if request == b"/reload" else b'["bad config"]'

    monkeypatch.setattr(trial, "verify", verify)
    tx = {"compositor": trial.compositor(target)}
    with pytest.raises(ValueError, match="rejected"):
        trial.reload_checked(tx)
    assert len(requests) == (3 if reply == b"ok" else 2)
    socket.rename(socket.with_suffix(".old"))
    socket.touch()
    with pytest.raises(ValueError, match="changed"):
        trial.reload_checked(tx)


def test_reject_incomplete_transaction_metadata(target):
    import json

    tx = begin(target)
    trial.finish(tx["id"])
    for bad in [
        dict(tx, state="bad"),
        dict(tx, files={}),
        dict(tx, files={str(target): ["relative", "hash", [1, 2]]}),
        dict(tx, entries=[dict(tx["entries"][0], mode="bad")]),
        {k: v for k, v in tx.items() if k != "start"},
        {k: v for k, v in tx.items() if k != "pid"},
    ]:
        storage.save_record(storage.journal(), bad)
        with pytest.raises(ValueError):
            trial.recover("startup")
        assert json.loads(storage.read_journal()) == bad and target.read_bytes() == OLD


def test_literal_lua_trial_policy(target):
    from eidolon.visual import assignment

    lua = target.with_suffix(".lua")
    text = assignment("general.gaps_in", "4")
    lua.write_text(text)
    trial.eligible(analyze(lua))
    lua.write_text(text + "\n-- additional source")
    with pytest.raises(ValueError, match="canonical"):
        trial.eligible(analyze(lua))


def test_trial_rejects_unsafe_invocations(target, monkeypatch):
    base = analyze(target)
    with pytest.raises(ValueError, match="Timeout"):
        trial.start(base, base, 4)
    with pytest.raises(ValueError, match="No changes"):
        trial.start(base, base)
    monkeypatch.setattr(os, "geteuid", lambda: 0)
    with pytest.raises(PermissionError):
        trial.start(base, base)
