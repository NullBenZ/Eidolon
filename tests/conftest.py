"""Keep even single-file edit and undo tests away from the desktop journal."""

import tempfile

import pytest


@pytest.fixture(autouse=True)
def private_state(monkeypatch):
    with tempfile.TemporaryDirectory() as folder:
        monkeypatch.setenv("XDG_STATE_HOME", folder)
        yield
