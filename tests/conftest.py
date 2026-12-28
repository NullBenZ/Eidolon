"""Keep even single-file edit and undo tests away from the desktop journal."""

import tempfile

import pytest


@pytest.fixture(autouse=True)
def private_state(monkeypatch):
    with tempfile.TemporaryDirectory() as folder:
        monkeypatch.setenv("XDG_STATE_HOME", folder)
        yield


@pytest.fixture
def file_trial(tmp_path, monkeypatch):
    """Disposable file transactions must never discover a desktop peer."""
    monkeypatch.delenv("HYPRLAND_INSTANCE_SIGNATURE", raising=False)
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(tmp_path))
