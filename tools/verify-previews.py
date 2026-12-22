"""Opt-in live GPU test. Uses only generated input and the private renderer."""

import tempfile
from pathlib import Path

from PIL import Image, ImageChops

from eidolon.adapters.hyprland import parse_config
from eidolon.preview import display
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


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="eidolon-examples-") as tmp:
        verify(Path(tmp))
    print(f"{len(CASES)} genuine nested preview pairs passed")
