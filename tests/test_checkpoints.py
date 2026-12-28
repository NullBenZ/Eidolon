import json
from pathlib import Path

import pytest

from subaru import checkpoints, cli, storage, trial
from subaru.restore import Comparison
from subaru.settings import Recovery
from subaru.workspace import Workspace


@pytest.fixture
def files(tmp_path, file_trial):
    root = tmp_path / "hyprland.conf"
    other = tmp_path / "decor.conf"
    root.write_text("general:gaps_out=5\ngeneral:border_size=2\nsource=decor.conf\n")
    other.write_text("decoration:rounding=8\ndecoration:active_opacity=1\n")
    return root, other


def change(root):
    w = Workspace(root, root)
    with w.temp:
        for key, val in [
            ("general.gaps_out", "20"),
            ("decoration.rounding", "16"),
            ("decoration.active_opacity", "0.9"),
        ]:
            w.adjust(key, val, w.revision)
        w.commit(w.revision)
    return checkpoints.history()[0]


def test_three_states_and_restoration_of_restoration(files):
    root, other = files
    first = change(root)
    assert len(first["files"]) == 2 and first["kind"] == "apply"
    root.write_text("# 月\n" + root.read_text().replace("size=2", "size=4"))
    state = root.read_bytes(), other.read_bytes()
    c = Comparison(first["id"])
    with c.work.temp:
        with pytest.raises(ValueError, match="Conflict"):
            c.prepare()
        w = c.prepare(["general.gaps_out", "decoration.active_opacity"])
        assert (root.read_bytes(), other.read_bytes()) == state
        w.commit(w.revision)
    assert root.read_text().startswith(
        "# 月\ngeneral:gaps_out=5\ngeneral:border_size=4"
    )
    assert other.read_text() == "decoration:rounding=16\ndecoration:active_opacity=1\n"
    restore = checkpoints.history()[0]
    assert restore["parent"] == first["id"] and restore["kind"] == "restore"
    c = Comparison(restore["id"])
    with c.work.temp:
        w = c.prepare()
        w.commit(w.revision)
    assert (root.read_bytes(), other.read_bytes()) == state
    assert len(checkpoints.history()) == 3


@pytest.mark.parametrize("replace", ["31", "$gap", "20\ngeneral:gaps_out=20"])
def test_later_edit_shared_or_ambiguous(files, replace):
    root, _ = files
    r = change(root)
    root.write_text("$gap=20\n" + root.read_text().replace("out=20", "out=" + replace))
    c = Comparison(r["id"])
    with c.work.temp, pytest.raises(ValueError, match="Conflict"):
        assert "general.gaps_out" in c.blocked
        c.prepare(["general.gaps_out"])


def test_symlink_retarget(files):
    root, other = files
    r = change(root)
    dest = other.rename(other.with_name("new.conf"))
    other.symlink_to(dest)
    with pytest.raises(ValueError, match="Conflict"):
        Comparison(r["id"])


@pytest.mark.parametrize("damage", ["manifest", "part", "source", "hardlink"])
def test_material_integrity(files, damage):
    root, _ = files
    r = change(root)
    folder = checkpoints.directory() / r["id"]
    backup = Path(r["files"][0]["backup"])
    if damage == "manifest":
        meta = folder / "record.json"
        meta.write_bytes(meta.read_bytes().replace(b'"apply"', b'"trial"'))
        assert checkpoints.history()[0]["kind"] == "damaged"
    elif damage == "source":
        backup.write_text("wrong")
    elif damage == "hardlink":
        (folder / "link").hardlink_to(backup)
    else:
        (folder / "0.part").write_text("changed")
    with pytest.raises(ValueError):
        Comparison(r["id"])


def test_manual_and_explicit_retention(files, capsys):
    root, other = files
    orig = root.read_bytes()
    assert (
        cli.main(
            [
                "checkpoint",
                "create",
                str(root),
                "--description",
                "Before layout",
                "--json",
            ]
        )
        == 0
    )
    manual = json.loads(capsys.readouterr().out)
    assert manual["pinned"] and len(manual["files"]) == 2
    r = change(root)
    assert cli.main(["history", "--search", "decor.conf", "--json"]) == 0
    assert len(json.loads(capsys.readouterr().out)["checkpoints"]) == 2
    assert (
        cli.main(
            ["checkpoint", "restore", r["id"], "--select", "general.gaps_out", "--json"]
        )
        == 0
    )
    assert "draft" in json.loads(capsys.readouterr().out)
    c = Comparison(manual["id"])
    with c.work.temp:
        w = c.prepare()
        assert root.read_bytes() != orig
        w.commit(w.revision)
    assert root.read_bytes() == orig
    settings = Recovery(limit=1)
    assert checkpoints.prune(settings)["eligible"] == [r["id"]]
    assert len(checkpoints.history()) == 3
    with storage._transaction(), pytest.raises(BlockingIOError):
        checkpoints.prune(settings, True)
    assert checkpoints.prune(settings, True)["removed"] == 1
    assert checkpoints.material(manual)[root] == (orig, orig)
    assert len(checkpoints.history()) == 2
    assert storage.backups(other)


def test_trial_index_only_after_confirm(tmp_path, file_trial):
    root = tmp_path / "hyprland.conf"
    root.write_text("general:gaps_out=5\n")
    for keep in (False, True):
        w = Workspace(root, root)
        with w.temp:
            w.adjust("general.gaps_out", "11", 0)
            tx = trial.start(w.base, w.analysis)
            assert not checkpoints.history()
            trial.finish(tx["id"], keep)
            assert len(checkpoints.history()) == int(keep)
    r = checkpoints.history()[0]
    assert r["kind"] == "trial" and r["id"] == tx["id"]
    assert checkpoints.material(r)[root][0] == b"general:gaps_out=5\n"


def test_index_failure_does_not_lose_backup(files, monkeypatch):
    root, _ = files
    old = root.read_bytes()

    def fail(*args, **kwargs):
        raise OSError("fault")

    monkeypatch.setattr(checkpoints, "publish", fail)
    backup = storage.replace(root, b"new", old, lambda: None)
    assert backup.read_bytes() == old and root.read_bytes() == b"new"
    assert not checkpoints.history()


def test_no_metadata_on_inspection_cancel_and_noop(files):
    root, _ = files
    w = Workspace(root, root)
    with w.temp:
        w.adjust("general.gaps_out", "12", 0)
        w.review()
        w.undo()
        with pytest.raises(ValueError):
            w.commit(w.revision)
    assert not checkpoints.history()


def test_lua_literal_and_dependent_change(tmp_path):
    root = tmp_path / "hyprland.lua"
    root.write_text("hl.config({general={gaps_out=5,border_size=2}})\n")
    w = Workspace(root, root)
    with w.temp:
        w.adjust("general.gaps_out", "20", 0)
        w.commit(w.revision)
    r = checkpoints.history()[0]
    root.write_text(root.read_text().replace("size=2", "size=3"))
    c = Comparison(r["id"])
    with c.work.temp:
        restored = c.prepare(["general.gaps_out"])
        assert b"gaps_out=5,border_size=3" in restored.files[root].data
        root.write_text("-- conflict")
        with pytest.raises(ValueError, match="conflict"):
            restored.commit(restored.revision)


def test_regeneration_uses_historical_bytes_and_requires_all_dependencies(files):
    root, other = files
    w = Workspace(root, root)
    with w.temp:
        w.adjust("general.gaps_out", "25", 0)
        w.commit(w.revision)
    token = checkpoints.history()[0]["id"]
    c = Comparison(token)
    with c.work.temp:
        assert c.complete
        assert c.old.cfg.effective["general.gaps_out"] == "5"
        assert c.applied.cfg.effective["general.gaps_out"] == "25"
    other.write_text(other.read_text().replace("rounding=8", "rounding=9"))
    c = Comparison(token)
    with c.work.temp:
        assert not c.complete


def test_invalid_schema_even_with_valid_checksum(files):
    root, _ = files
    r = change(root)
    r["graph"][str(root)] = []
    path = checkpoints.directory() / r["id"] / "record.json"
    storage.save_record(path, {**r, "checksum": checkpoints.checksum(r)})
    assert checkpoints.history()[0]["kind"] == "damaged"
    with pytest.raises(ValueError, match="Corrupt"):
        Comparison(r["id"])
