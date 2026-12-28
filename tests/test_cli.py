import subprocess
import sys


def test_cli_help():
    result = subprocess.run([sys.executable, "-m", "subaru.cli", "-h"], capture_output=True, text=True, check=False)
    assert result.returncode == 0
    assert "subaru — Hyprland configuration analysis and recovery" in result.stdout

def test_cli_edit():
    result = subprocess.run([sys.executable, "-m", "subaru.cli", "edit", "config.txt"], capture_output=True, text=True, check=False)
    assert result.returncode == 1
    assert "Error: File config.txt does not exist." in result.stdout
