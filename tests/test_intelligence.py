from eidolon.adapters.hyprland.checks import executable
from eidolon.tui.session import analyze


def test_registration_evidence(tmp_path):
    path = tmp_path / "hyprland.lua"
    path.write_text("""local cb=function() os.execute("never") end
hl.bind("SUPER + Q", cb)
hl.on("window.open",cb)
hl.gesture({direction="left",fingers=3,action=cb})
""")
    a = analyze(path)
    assert a.coverage["totals"]["partial"] == 3
    assert a.coverage["totals"]["runtime_effects_unknown"] == 3
    assert not a.cfg.execs
    assert len([f for f in a.raw if f.label == "UNKNOWN"]) == 3


def test_dispatcher_checks(tmp_path):
    path = tmp_path / "hyprland.conf"
    path.write_text(
        "bind=SUPER,Q,movecursor,1\nbind=SUPER,Q,focusmonitor,DP-2\nbind=,X,dpms,nope\n"
    )
    a = analyze(path)
    assert {f.line_number for f in a.raw if f.severity == "ERROR"} == {1, 3}
    assert any("multiple actions" in f.evidence for f in a.raw)
    assert executable("env FOO=1 sh -c '\"/a b/tool\" --foo'") == "/a b/tool"
    assert executable("bash -c 'foo && bar'") is None


def test_layout_and_recording_limits(monkeypatch, tmp_path):
    import pytest

    from eidolon import nested, preview, visual
    from eidolon.adapters.hyprland import parse_config

    monkeypatch.setattr(nested, "missing", lambda: "")
    cfg = parse_config(
        "monitor=A,1280x800,-1280x0,1\nmonitor=B,1920x1200,0x0,1.5,transform,1\nmonitor=C,960x600,auto-down,1\nmonitor=D,disable"
    )
    displays = preview.screens(cfg, [])
    nested.validate_layout(displays)
    assert nested.extent(displays) == (2240, 1880)
    assert "WAYLAND-3" in visual.config({}, displays[0], layout=displays)
    with pytest.raises(ValueError):
        nested.validate_layout(displays * 2)
    assert 'style="popin 70%"' in visual.motion(
        parse_config("animation=windowsIn,1,5,default,popin 70%")
    )
    with pytest.raises(ValueError):
        visual.motion(parse_config("animation=windows,1,4,default,evil()"))


def test_seeded_malformed_input_and_identity(tmp_path):
    import random

    from eidolon.adapters.hyprland import run_checks
    from eidolon.adapters.hyprland.comparator import compare_configs
    from eidolon.adapters.hyprland.loader import load_config

    rng = random.Random(114)
    for suffix in [".conf", ".lua"]:
        target = tmp_path / ("hyprland" + suffix)
        for _ in range(60):
            target.write_text(
                "".join(rng.choices("{}.x()$,=-~' \t\n界🖥01", k=rng.randrange(90)))
            )
            cfg = load_config(target, target)
            assert not compare_configs(cfg, cfg, run_checks(cfg, target.parent))


def test_workspace_boundary_and_source_correction(tmp_path):
    from eidolon import language

    folder = tmp_path / "hypr"
    folder.mkdir()
    root = folder / "hyprland.conf"
    child = folder / "appearance.conf"
    child.write_text("decoration:rounding=5")
    root.write_text("source=appearanc.conf # keep\n")
    a = analyze(root)
    change = a.choices(a.cfg)[0][1]
    assert change.apply(root.read_bytes()) == b"source=appearance.conf # keep\n"
    external = tmp_path / "external.conf"
    external.write_text("general:gaps_in=9")
    child.unlink()
    child.symlink_to(external)
    result = language.analyze(
        root, folder, {root: b"source=appearance.conf"}, ("", None, None)
    )
    assert not result.cfg.effective and result.cfg.sources[0].reason


def test_nested_condition_limit(tmp_path):
    import pytest

    root = tmp_path / "hyprland.conf"
    root.write_text("# hyprlang if x\n" * 200)
    with pytest.raises(ValueError, match="Conditional depth"):
        analyze(root)


def test_bounded_binding_factory(tmp_path):
    root = tmp_path / "hyprland.lua"
    root.write_text("""local bind=hl.bind
local function factory(n)
    local key=string.format("%d",n)
    return function() bind(table.concat({"SUPER",key}," + "),hl.dsp.window.close()) end
end
for i=1,3 do factory(i)() end
""")
    assert [b.key for b in analyze(root).cfg.binds] == ["1", "2", "3"]
    root.write_text('hl.exec_cmd(string.format("%999999999s","x"))')
    result = analyze(root)
    assert not result.cfg.execs and any(s.reason for s in result.cfg.settings)


def test_unsaved_snapshot_releases_parser(tmp_path):
    from eidolon.adapters.hyprland.loader import Loader

    path = tmp_path / "hyprland.lua"
    loader = Loader(
        path, {path: b"hl.config({general={gaps_in=4}})"}, boundary=tmp_path
    )
    cfg = loader.load()
    assert cfg.effective["general.gaps_in"] == "4"
    assert loader.parser.include is None and loader.parser.lua is None
    assert not path.exists()


def test_animation_rejects_invalid_timing(monkeypatch):
    import struct

    import pytest

    from eidolon import nested, preview
    from eidolon.adapters.hyprland import parse_config

    cfg = parse_config("monitor=A,960x600,0x0,1")
    monkeypatch.setattr(nested, "missing", lambda: None)
    monkeypatch.setattr(nested.gpu, "candidates", lambda *_: ["/dev/dri/renderD128"])
    monkeypatch.setattr(
        nested, "execute", lambda *_: struct.pack("!Id", 10, float("nan"))
    )
    with pytest.raises(ValueError, match="timing"):
        nested.render(
            {},
            preview.screens(cfg, []),
            preview.background_image(None),
            5,
            animation=cfg,
        )


def test_offline_schema_tracks_installed_stub(tmp_path, monkeypatch):
    import os

    from eidolon.adapters.hyprland import schema
    from eidolon.adapters.hyprland.models import HyprlandConfig

    stub = tmp_path / "hl.meta.lua"
    monkeypatch.setattr(schema, "stub", lambda: stub)
    cfg = HyprlandConfig(root="hyprland.lua")
    for mtime, kind in enumerate(("string", "integer"), 1):
        stub.write_text(f"---@field ['general.local_option'] {kind}\n")
        os.utime(stub, (mtime, mtime))
        schema.attach(cfg)
        assert cfg.options["general.local_option"]["type"] == kind
