from pathlib import Path

import pytest
from PIL import Image, ImageChops

from eidolon.adapters.hyprland import parse_config
from eidolon.cli import main
from eidolon.preview import render
from eidolon.scene import wallpaper


def test_compare(tmp_path, capsys):
    p = tmp_path / "a.conf"
    q = tmp_path / "b.conf"
    p.write_text("monitor=A,640x400,0x0,1.5\ngeneral:border_size=5")
    q.write_text("monitor=A,640x400,0x0,1\ndecoration:rounding=10")
    out = tmp_path / "pair.png"
    assert not main(
        [
            "preview",
            str(q),
            "--before",
            str(p),
            "--backend",
            "isolated",
            "--output",
            str(out),
        ]
    )
    assert "simulation" in capsys.readouterr().out
    with (
        Image.open(out) as pair,
        Image.open(tmp_path / "pair-before.png") as a,
        Image.open(tmp_path / "pair-after.png") as b,
    ):
        assert pair.size == (1292, 444)
        assert a.size == b.size == (640, 400)
        assert ImageChops.difference(a, b).getbbox()
    assert main(["preview", str(q), "--output", str(out)]) == 1


@pytest.mark.parametrize("value", ["-1", "0", "oops", "Infinity", "NaN", "1e999"])
def test_invalid_scale(value):
    with pytest.raises(ValueError):
        render(
            parse_config("monitor=A,640x400,0x0," + value), [], Image.new("RGB", (1, 1))
        )


def test_arrangement():
    c = parse_config("monitor=A,640x400,-320x-100,2\nmonitor=B,640x400,0x0,1")
    im = render(c, [], wallpaper())
    assert im.size == (1920, 1000)
    assert im.getpixel((0, 999)) == (9, 12, 19)
    assert im.getpixel((0, 0)) != (9, 12, 19)


def test_corrupt_style_and_repeatability():
    c = parse_config(
        "monitor=,640x400,0x0,1\ngeneral:gaps_in=nan\ndecoration:rounding=inf\ndecoration:active_opacity=no\ngeneral:col.active_border=rgba(zzzz)"
    )
    assert (
        render(c, None, wallpaper()).tobytes() == render(c, None, wallpaper()).tobytes()
    )


def test_reference(tmp_path):
    bad = tmp_path / "file.png"
    bad.write_bytes(b"no")
    fixture = Path(__file__).parent / "fixtures/desktop.conf"
    assert main(["preview", str(fixture), "--wallpaper", str(bad)]) == 1


def test_grim_explicit(monkeypatch, tmp_path):
    def grim(cmd, **kwargs):
        assert cmd[0] == "grim" and kwargs["timeout"]
        Image.new("RGB", (10, 10), "red").save(cmd[-1])

    monkeypatch.setattr("subprocess.run", grim)
    output = tmp_path / "capture.png"
    assert not main(["screenshot", str(output)])
    assert output.stat().st_mode & 0o777 == 0o600
    assert main(["screenshot", str(output)]) == 1
