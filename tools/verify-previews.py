"""Opt-in live GPU test. Uses only generated input and the private renderer."""

import tempfile
from pathlib import Path

from PIL import Image, ImageChops

from eidolon.adapters.hyprland import parse_config
from eidolon.preview import display, record_frames
from eidolon.settings import Preview

CASES = [
    ("general:gaps_out", 5, 40),
    ("decoration:rounding", 0, 24),
    ("general:border_size", 2, 8),
    ("general:col.active_border", "rgb(146df5)", "rgb(ee2939)"),
    ("scale", 1.5, 1),
    ("decoration:active_opacity", 1, 0.8),
    ("decoration:inactive_opacity", 1, 0.6),
    ("decoration:blur:enabled", "false", "true"),
    ("general:layout", "dwindle", "master"),
]


def sample(key, value):
    return parse_config(
        f"monitor=A,1920x1200,0x0,{value if key == 'scale' else 1}\n"
        "general:gaps_out=24\ngeneral:border_size=5\ndecoration:rounding=12\ndecoration:blur:size=10\n"
        + (f"{key}={value}" if key != "scale" else "")
    )


def verify(folder):
    for key, old, new in CASES:
        path = folder / key.split(":")[-1]
        path.mkdir()
        display(
            sample(key, new),
            sample(key, old),
            path / "comparison.png",
            None,
            Preview(backend="nested", display="text"),
            [],
            filename="sample.conf",
        )
        with (
            Image.open(path / "comparison-before.png") as before,
            Image.open(path / "comparison-after.png") as after,
        ):
            if (
                before.size != (1920, 1200)
                or after.size != before.size
                or not ImageChops.difference(before, after).getbbox()
            ):
                raise RuntimeError(
                    f"No visible change or incorrect dimensions for {key}"
                )


def verify_outputs(folder):
    options = Preview(backend="nested", display="text")
    config = parse_config(
        "monitor=A,1280x800,-1280x0,1\n"
        "monitor=B,1920x1200,0x0,1.5,transform,1\n"
        "monitor=C,960x600,auto-down,1\nmonitor=D,disable\n"
        "general:gaps_out=15"
    )
    for name, size in [(None, (2240, 1880)), ("B", (800, 1280))]:
        path = folder / f"monitors-{name}.png"
        display(config, None, path, None, options, [], monitor=name)
        with Image.open(path) as frame:
            assert frame.size == size
            frame.verify()

    motion = parse_config(
        "monitor=A,1280x800,0x0,1\nanimations:enabled=true\n"
        "animation=windows,1,10,default,popin"
    )
    frames = folder / "frames"
    record_frames(motion, None, frames, options, [], None)
    paths = sorted(frames.glob("after-*.png"))
    assert len(paths) == 8
    with Image.open(paths[0]) as first, Image.open(paths[-1]) as last:
        assert first.size == last.size == (640, 400)
        assert ImageChops.difference(first, last).getbbox(), "No visible movement"


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="eidolon-examples-") as tmp:
        verify(Path(tmp))
        verify_outputs(Path(tmp))
    print(f"{len(CASES)} genuine nested preview pairs, three outputs, crop and animation passed")
