import subprocess
import sys
from pathlib import Path

import pytest

from eidolon import core, storage
from eidolon.ai import SuggestionReply
from eidolon.cli import main


def test_symlink_history(tmp_path):
    p = tmp_path / "[a].conf"
    link = tmp_path / "link"
    p.write_text("0")
    link.symlink_to(p)
    for i in range(13):
        storage.backup_file(link)
        p.write_text(str(i + 1))
    for i in reversed(range(13)):
        core.handle_undo(link)
        assert p.read_text() == str(i) and link.is_symlink()
    assert len(list(tmp_path.glob("*.pre-undo"))) == 13


def test_atomic_failure(monkeypatch, tmp_path):
    p = tmp_path / "config"
    p.write_bytes(b"before")

    def fail(*args):
        raise OSError("disk full")

    monkeypatch.setattr(storage.os, "replace", fail)
    with pytest.raises(OSError):
        storage.replace(p, b"after", b"before", lambda: None)
    assert p.read_bytes() == b"before" and list(tmp_path.iterdir()) == [p]


def test_permissions_and_links(tmp_path):
    p = tmp_path / "config"
    p.write_bytes(b"x")
    p.chmod(0o640)
    storage.replace(p, b"y", b"x", lambda: None)
    assert p.stat().st_mode & 0o777 == 0o640
    p.chmod(0o400)
    with pytest.raises(PermissionError):
        storage.check_writable(p)
    (tmp_path / "link").hardlink_to(p)
    with pytest.raises(ValueError):
        storage.check_writable(p)


@pytest.mark.parametrize("editor", ["false", "eidolon-no-such-editor"])
def test_failure(editor, tmp_path):
    p = tmp_path / "a"
    p.write_text("original")
    assert main(["edit", str(p), "--editor", editor]) == 1
    assert p.read_text() == "original"


def test_interrupt(monkeypatch, tmp_path):
    p = tmp_path / "a"
    p.write_text("original")
    paths = []

    def interrupt(cmd, **kw):
        paths.append(Path(cmd[-1]))
        raise KeyboardInterrupt

    monkeypatch.setattr(subprocess, "run", interrupt)
    assert main(["edit", str(p)]) == 130
    assert not paths[0].exists() and p.read_text() == "original"


def test_dependency_conflict(monkeypatch, tmp_path):
    p = tmp_path / "hyprland.conf"
    child = tmp_path / "a.conf"
    child.write_text("general:gaps_in=4")
    p.write_text("source=a.conf")

    def approve(*a, **kw):
        child.write_text("general:gaps_in=5")
        return "a"

    monkeypatch.setattr(core.Prompt, "ask", approve)
    command = f"""{sys.executable} -c 'import sys;open(sys.argv[1],"a").write("\\ngeneral:gaps_out=9")'"""
    assert main(["edit", str(p), "--editor", command]) == 1
    assert p.read_text() == "source=a.conf"


def test_edit_again_keeps_proposal(monkeypatch, tmp_path):
    p = tmp_path / "hyprland.conf"
    p.write_bytes(b"monitor=A,1920x1200,0x0,1 # keep\r\n")

    class Provider:
        is_configured = True

        def suggest(self, *args):
            return SuggestionReply(lines=["monitor=A,1920x1200,0x0,2"]), None

    monkeypatch.setattr(core.ai, "GemmaProvider", Provider)
    answers = iter(["e", "a"])
    monkeypatch.setattr(core.Prompt, "ask", lambda *a, **kw: next(answers))
    core.handle_suggest(p, "scale", editor="true")
    assert p.read_bytes() == b"monitor=A,1920x1200,0x0,2 # keep\r\n"

def test_read_during_save_is_not_conflict(tmp_path):
    import os
    p=tmp_path/"config"
    p.write_bytes(b"a")
    os.utime(p,(1,1234567890))
    storage.replace(p,b"b",b"a",lambda:storage.read_config(p))
    assert p.read_bytes()==b"b"

def test_backup_sync_failure(monkeypatch,tmp_path):
    p=tmp_path/"config"
    p.write_bytes(b"old")
    calls=0
    def sync(fd):
        nonlocal calls
        calls+=1
        if calls==2:
            raise OSError("no space")
    monkeypatch.setattr(storage.os,"fsync",sync)
    with pytest.raises(OSError):
        storage.replace(p,b"new",b"old",lambda:None)
    assert list(tmp_path.iterdir())==[p] and p.read_bytes()==b"old"

def test_enter_never_approves(tmp_path):
    p=tmp_path/"config"
    p.write_text("original")
    result=subprocess.run([sys.executable,"-m","eidolon.cli","edit",str(p),"--no-ai","--editor","sed -i s/original/change/"],input="\n",capture_output=True,text=True,check=False)
    assert result.returncode==130 and p.read_text()=="original"
