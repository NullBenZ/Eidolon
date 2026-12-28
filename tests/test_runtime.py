"""Sanitized Hyprland binding metadata. Commands are only literal test data."""

from eidolon.adapters.hyprland import parse_config, runtime
from eidolon.analysis import analyze


def test_lua_reference_is_not_an_argument(tmp_path):
    root = tmp_path / "hyprland.lua"
    root.write_text(
        'hl.bind("A",hl.dsp.exec_cmd("demo"))\n'
        'hl.bind("B",hl.dsp.focus({workspace=12}))\n'
        'hl.bind("C",hl.dsp.window.drag())\n'
        'hl.bind("D",hl.dsp.window.close())\n'
        'hl.bind("E",hl.dsp.exec_cmd("demo"))\n'
        'hl.bind("F",function() end)\n'
    )
    rows = [
        {"key": key, "dispatcher": f"HL.Dispatcher({leaf})", "arg": str(i)}
        for i, (key, leaf) in enumerate(
            zip("ABCD", ["exec_cmd", "focus", "drag", "close"]), 11
        )
    ] + [
        {"key": "E", "dispatcher": "function: 0xabc", "arg": "15"},
        {"key": "F", "dispatcher": "lua", "arg": "16"},
    ]
    result = runtime.bindings(analyze(root).cfg, rows)
    assert result["action_comparison"] == {
        "verified_equivalent": 1,
        "verified_different": 0,
        "runtime_callback_opaque": 2,
        "inconclusive": 3,
        "unsupported_comparison": 0,
    }
    assert result["matched"] == 6 and result["actions_unobservable"] == 5


def test_mixed_actions_preserve_multiplicity_and_flags():
    cfg = parse_config(
        "bind=,T,workspace,2\nbind=,T,workspace,2\nbindl=,T,workspace,3\n"
        "bindr=,code:30,exec,demo\n"
    )
    rows = [
        {"key": "t", "dispatcher": "workspace", "arg": "002", "locked": False},
        {"key": "t", "dispatcher": "lua", "arg": "23", "locked": False},
        {"key": "t", "dispatcher": "workspace", "arg": "3", "locked": True},
        {
            "keycode": 30,
            "dispatcher": "exec",
            "arg": "demo",
            "release": True,
            "submap": "edit",
        },
    ]
    result = runtime.bindings(cfg, rows)
    assert runtime.bindings(cfg, rows[::-1]) == result
    assert result["actions_matched"] == 2 and result["actions_different"] == 0
    assert result["action_comparison"]["runtime_callback_opaque"] == 1
    assert result["flags_compared"] == 3 and result["flags_different"] == 0
    assert result["live_only"] == [("edit", 0, "code:30", True)]
    assert result["static_only"] == [("", 0, "code:30", True)]
    rows[1].update(dispatcher="workspace", arg="3")
    rows[-1].update(submap="", submap_universal="true")
    result = runtime.bindings(cfg, rows)
    assert result["actions_matched"] == 3 and result["actions_different"] == 1
    assert result["flags_different"] == 1


def test_native_actions_need_observable_arguments():
    cfg = parse_config(
        "bind=,A,exec,printf 'a b'\nbind=,B,workspace,2\nbind=,C,workspace,3\n"
        "bind=,D,plugin:custom,one\nbind=,E,exec,[ test ] && echo 5\n"
    )
    rows = [
        {"key": "A", "dispatcher": "exec_cmd", "arg": "printf 'a  b'"},
        {"key": "B", "dispatcher": "workspace"},
        {"key": "C", "dispatcher": "workspace", "arg": ""},
        {"key": "D", "dispatcher": "plugin:custom", "arg": "one"},
        {"key": "E", "dispatcher": "exec", "arg": "[ test ] && echo 5"},
    ]
    parts = runtime.bindings(cfg, rows)["action_comparison"]
    assert parts["verified_equivalent"] == parts["verified_different"] == 1
    assert parts["inconclusive"] == 2 and parts["unsupported_comparison"] == 1
    assert runtime.action("focus", '[{"monitor":"DP-1"}]') == ("focusmonitor", "DP-1")
    assert runtime.action("focus", '[{"workspace":"special:x"}]') == (
        "workspace",
        "special:x",
    )
    assert runtime.action("workspace", "+2") != runtime.action("workspace", "2")
