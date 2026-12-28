"""Cross-consumer tests with private configs and observable IPC fixtures."""

import json
from pathlib import Path

import pytest

from eidolon import language, preview, storage, trial
from eidolon.adapters.hyprland import (
    Mode,
    MonitorInfo,
    machine,
    parse_config,
    run_checks,
)
from eidolon.adapters.hyprland.loader import load_config, snapshot
from eidolon.analysis import analyze, describe
from eidolon.coverage import compare_live
from eidolon.workspace import Workspace


def fixture(folder, source, suffix="lua"):
    path = folder / ("hyprland." + suffix)
    path.write_bytes(source.encode())
    return path


def test_exact_origin_and_shared_draft(tmp_path):
    lib = tmp_path / "size.lua"
    lib.write_bytes("-- 界\r\nreturn { size = 7 } -- keep\r\n".encode())
    root = fixture(
        tmp_path,
        'local s=require("size")\nhl.config{general={gaps_in=s.size,gaps_out=s.size}}',
    )
    w = Workspace(root)
    with w.temp:
        index = w.analysis.edits
        first, second = w.analysis.cfg.settings[-2:]
        target = index.targets[first.ordinal]["value"]
        assert target.indirect and target.file == str(lib)
        ids = [first.ordinal, second.ordinal]
        assert index.affected[index.identity(target)] == ids
        with pytest.raises(ValueError, match="affected"):
            w.edit_literal(first.ordinal, "value", "8", 0)
        w.edit_literal(first.ordinal, "value", "8", 0, affected=ids)
        assert w.files[lib].data == lib.read_bytes().replace(b"7", b"8")
        assert w.analysis.cfg.effective == {
            "general.gaps_in": "8",
            "general.gaps_out": "8",
        }
        with pytest.raises(ValueError, match="Draft changed"):
            w.edit_literal(first.ordinal, "value", "1", 0, affected=ids)
        w.undo()
        assert not w.modified
        w.undo(True)
        lib.write_bytes(b"return {size=4}")
        with pytest.raises(ValueError, match="conflict"):
            w.commit(w.revision)
        assert lib.read_bytes() == b"return {size=4}"


def test_direct_field_escaping_and_trial_boundary(tmp_path):
    root = fixture(
        tmp_path, "-- 🐈\r\nhl.bind('SUPER + T',hl.dsp.exec_cmd('kitty')) -- end\r\n"
    )
    w = Workspace(root)
    with w.temp:
        w.edit_literal(0, "value.2.1", "kitty", 0)
        assert w.revision == 0
        w.edit_literal(0, "value.2.1", "kitty 'one'", 0)
        assert w.files[root].data == root.read_bytes().replace(
            b"kitty", b"kitty \\'one\\'"
        )
        assert w.analysis.cfg.binds[0].arg == "kitty 'one'"
        with pytest.raises(ValueError):
            trial.eligible(w.analysis)
        w.undo()
        assert w.files[root].data == root.read_bytes()


def test_conf_fields_redefinition_and_continuation(tmp_path):
    path = fixture(
        tmp_path,
        "$v=5\r\ngeneral:gaps_in=$v\r\n$v=9\r\ngeneral:gaps_out=$v\r\n  monitor = A, 1920x1080@60, auto, 1 # note\r\nexec=ki\\\r\ntty\r\n",
        "conf",
    )
    a = analyze(path)
    assert a.cfg.execs[0].command == "kitty" and a.cfg.execs[0].end_line == 7
    assert a.edits.targets[1]["value"].start == 3
    assert a.edits.targets[3]["value"].start == path.read_bytes().index(b"9")
    _, fix = a.edits.change(4, "scale", "1.25")
    assert fix.apply(path.read_bytes()) == path.read_bytes().replace(b"1 #", b"1.25 #")
    assert 5 not in a.edits.targets
    with pytest.raises(ValueError):
        a.edits.change(4, "scale", "1,transform,2")


def test_accounting_and_alias_ambiguity(tmp_path):
    child = tmp_path / "style.conf"
    child.write_text("general:gaps_in=5\n")
    (tmp_path / "alias.conf").symlink_to(child)
    root = fixture(
        tmp_path,
        "source=style.conf\nsource=alias.conf\nsource=absent.conf\nfuture=1\n}",
        "conf",
    )
    a = analyze(root)
    report = describe(a)
    coverage = report["coverage"]
    assert coverage["files_discovered"] == 4 and coverage["missing_sources"] == 1
    for row in [coverage["totals"], *coverage["categories"].values()]:
        assert row["total"] == row["validated"] + row["partial"] + row["unknown"]
        assert row["total"] == row["recognized"] + row["unsupported"]
        assert row["previewable"] <= row["visual"]
    assert coverage["totals"]["parsed"] == 6
    assert report["records"][1]["include_chain"] == (str(root), str(child))
    assert not {1, 3}.intersection(a.edits.targets)


def test_order_sensitive_pairs_and_multi_return(tmp_path):
    root = fixture(
        tmp_path,
        """local function pair() return 3, 7 end
local a,b=pair()
local opts={}
for k,v in pairs({gaps_in=a,gaps_out=b}) do opts[k]=v end
hl.config({general=opts})
local n=0
for k,v in pairs({a=2,b=4}) do n=v end
hl.config{decoration={rounding=n}}
""",
    )
    a = analyze(root)
    assert a.cfg.effective == {"general.gaps_in": "3", "general.gaps_out": "7"}
    assert any("traversal order" in s.reason for s in a.cfg.settings)


def test_private_file_probe_and_overlay(tmp_path):
    d = tmp_path / "cfg"
    d.mkdir()
    local = d / "child.lua"
    secret = tmp_path / "outside.lua"
    secret.write_text("private")
    (d / "escape.lua").symlink_to(secret)
    root = fixture(
        d,
        f"""local f=io.open("{local}")
if f then f:close(); hl.config{{general={{border_size=4}}}} end
local g=io.open("{d / "escape.lua"}")
local w=io.open("{local}","w")
""",
    )
    a = load_config(root)
    assert not a.effective and not local.exists()
    b = language.analyze(root, d, {local: b"return 4"}, ("", None, None)).cfg
    assert b.effective["general.border_size"] == "4"
    assert snapshot(b) != snapshot(a)
    assert len(b.unknowns) == 2 and str(secret) not in b.source_text
    assert not local.exists()


def test_callback_is_evidence_not_a_prediction(tmp_path):
    p = fixture(
        tmp_path,
        """hl.bind("SUPER + F",function()
        hl.dsp.window.kill()
        if hl.get_active_window() then hl.dispatch(hl.dsp.window.close()) end
    end)
    hl.bind("SUPER + 2",hl.dsp.focus({workspace=2}))
    hl.bind("SUPER + 3",hl.dsp.window.move({x=20}))
    hl.bind("SUPER + 4",hl.dsp.focus({direction="nonsense"}))
    hl.bind("SUPER + 5",hl.dsp.extension.future())
""",
    )
    a = analyze(p)
    calls = a.cfg.binds[0].data["callback"]["potential_calls"]
    assert [x.get("dispatcher") for x in calls] == [None, "window.close"]
    assert {f.ordinal for f in a.raw if f.severity == "ERROR"} == {2, 3}
    assert a.coverage["validation_by_ordinal"][0] == "partial"
    assert a.coverage["validation_by_ordinal"][1] == "validated"
    assert a.cfg.binds[-1].reason and not a.cfg.execs


def test_duplicate_action_comparison_and_defaults(tmp_path, monkeypatch):
    p = fixture(
        tmp_path,
        """hl.bind("SUPER + T",hl.dsp.focus({workspace=1}))
hl.bind("SUPER + T",hl.dsp.focus({workspace=2}),{locked=true})
hl.bind("SUPER + T",hl.dsp.focus({workspace=1}))
hl.bind("SUPER + Q",function() end)
hl.config{general={gaps_out={1,2},border_size=5},decoration={blur={enabled=true}}}
""",
    )
    a = analyze(p)
    rows = [
        {
            "modmask": 64,
            "key": "t",
            "dispatcher": "workspace",
            "arg": str(num),
            "locked": locked,
        }
        for num, locked in [(2, True), (1, False), (1, False)]
    ]
    rows.append({"modmask": 64, "key": "q", "dispatcher": "callback", "arg": ""})
    monkeypatch.setattr(machine, "query", lambda *_: rows)
    report = compare_live(
        a.cfg,
        [
            {"name": "general:gaps_out", "current": [1, 2, 1, 2]},
            {"name": "general:border_size", "current": 7},
            {"name": "decoration:blur:enabled", "current": 1},
            {"name": "general:layout", "current": "master", "default": "dwindle"},
        ],
    )
    b = report["bindings"]
    assert (
        b["matched"] == 4
        and b["actions_matched"] == 3
        and b["actions_unobservable"] == 1
    )
    assert b["reordered"] and b["flags_different"] == 0
    rows[0]["locked"] = False
    assert compare_live(a.cfg, None)["bindings"]["flags_different"] == 1
    rows[0]["arg"] = "3"
    assert compare_live(a.cfg, None)["bindings"]["actions_different"] == 1
    assert report["options"]["comparable"] == 3 and report["options"]["different"] == [
        "general.border_size"
    ]
    assert report["options"]["changed_from_default"] == ["general.layout"]
    json.dumps(report)


def test_fallback_description_and_rotation():
    a = MonitorInfo(
        name="A",
        description="Panel 1",
        available_modes=[Mode(resolution="800x600", refresh_rate=59.94)],
    )
    b = MonitorInfo(
        name="B",
        description="Panel 2",
        active_mode=Mode(resolution="1024x768", refresh_rate=60),
    )
    cfg = parse_config(
        "monitor=,preferred,auto,1\nmonitor=desc:Panel 1,800x600@60,0x0,1,transform,1"
    )
    checks = run_checks(cfg, Path("."), [a, b])
    assert not any(f.rule_id in {"HYP-004", "HYP-002", "HYP-003"} for f in checks)
    assert [(s.name, s.width) for s in preview.screens(cfg, [a, b])] == [
        ("A", 600),
        ("B", 1024),
    ]


def test_trial_rejects_backup_hardlink(tmp_path, file_trial):
    root = fixture(tmp_path, "general:gaps_in=4\n", "conf")
    w = Workspace(root)
    with w.temp:
        w.adjust("general.gaps_in", "5", 0)
        tx = trial.start(w.base, w.analysis)
        link = tmp_path / "alias"
        try:
            link.hardlink_to(tx["entries"][0]["backup"])
            with pytest.raises(ValueError, match="backup"):
                trial.finish(tx["id"], True)
        finally:
            link.unlink(missing_ok=True)
            trial.finish(tx["id"])
    assert root.read_text() == "general:gaps_in=4\n"


def test_journal_refuses_duplicate_targets(tmp_path):
    row = {
        "target": str(tmp_path / "c"),
        "backup": str(tmp_path / "b"),
        "old": storage.digest(b"x"),
        "new": storage.digest(b"y"),
        "staged": [1, 2],
    }
    with pytest.raises(ValueError):
        storage.validate_entries([row, row])


def test_structured_lua_proposals_stay_local(tmp_path, monkeypatch):
    from types import SimpleNamespace

    from eidolon import ai
    from eidolon.proposals import draft_content
    from eidolon.tui.session import suggest

    root = fixture(tmp_path, "hl.config({general={gaps_in=3}}) -- keep\r\n")
    a = analyze(root)

    class Provider:
        is_configured = True

        def suggest(self, request, context):
            assert context == ["general.gaps_in = 3"]
            return SimpleNamespace(
                lines=["general:gaps_in = 6"], explanation="spacing"
            ), None

    monkeypatch.setattr(ai, "get_provider", lambda _: Provider())
    draft, _ = suggest(a, SimpleNamespace(enabled=True), "change gaps")
    assert draft.data == root.read_bytes().replace(b"3", b"6")
    for bad in [
        "general:gaps_in = 7);os.execute('never')",
        "monitor=A,preferred,auto,1",
    ]:
        with pytest.raises(ValueError):
            draft_content(a.cfg, root, a.cfg.source_text[str(root)], [bad])


def test_command_evidence_without_execution(tmp_path):
    script = tmp_path / "with space"
    marker = tmp_path / "never"
    script.write_text(f"#!/no/such/eidolon-interpreter\ntouch {marker}")
    script.chmod(0o700)
    p = fixture(
        tmp_path,
        f'exec="{script}"\nexec=unavailable_eidolon || sh\nexec=command -v unknown\nexec=flatpak run example.app',
        "conf",
    )
    a = analyze(p)
    assert [f.rule_id for f in a.raw] == [
        "HYP-INTERPRETER",
        "HYP-000",
        "HYP-000",
        "HYP-000",
    ]
    assert "fallback" in a.raw[1].evidence and not marker.exists()


def test_rules_and_curve_families(tmp_path):
    root = fixture(
        tmp_path,
        """hl.window_rule{match={class="^Editor.*$"},float=true}
hl.window_rule{match={class="(?=bad)"},float=true}
hl.layer_rule{match={namespace="(unclosed"},blur=true}
hl.window_rule{match={class="something"},plugin_effect=1}
hl.animation{leaf="workspaces",enabled=true,speed=5,bezier="default",style="slidefadevert 25%"}
hl.animation{leaf="windows",enabled=true,speed=5,bezier="default",style="loop"}
hl.animation{leaf="borderangle",enabled=true,speed=3,bezier="missing"}
""",
    )
    a = analyze(root)
    assert {f.ordinal for f in a.raw if f.severity == "ERROR"} == {1, 2, 5}
    assert a.coverage["validation_by_ordinal"] == {
        0: "validated",
        1: "validated",
        2: "validated",
        3: "partial",
        4: "validated",
        5: "validated",
        6: "partial",
    }


def test_lua_returned_chunk_and_independent_binds(tmp_path):
    (tmp_path / "style.lua").write_text("return {gap=8}")
    p = fixture(
        tmp_path,
        """local style=loadfile("style.lua")()
hl.config{general={gaps_in=style.gap}}
for k,v in pairs({A=hl.dsp.no_op(),B=hl.dsp.exit()}) do hl.bind(k,v) end
""",
    )
    a = analyze(p)
    assert a.cfg.effective["general.gaps_in"] == "8"
    assert {b.key for b in a.cfg.binds} == {"A", "B"}
    assert not a.cfg.unknowns


def test_controlled_rule_serialization_and_omissions(tmp_path):
    from eidolon import visual

    before = analyze(
        fixture(tmp_path, 'hl.window_rule{match={title="Files"},rounding=4}')
    ).cfg
    after = analyze(
        fixture(
            tmp_path,
            """
hl.window_rule{match={title="^Files$"},rounding=9}
hl.window_rule{match={title="Fi.*"},border_size=4}
hl.window_rule{match={title="Terminal"},border_size=3,float=true}
""",
        )
    ).cfg
    assert visual.rules(after) == ["match:title Files, rounding 9"]
    assert visual.rules(before) == ["match:title Files, rounding 4"]
    keys, skipped = preview.changes(after, before)
    assert "window rules" in keys and "other window rules" in skipped
    assert "window rules" in preview.omitted_effects([after], keys, "SIMULATED")
    for s in after.settings:
        s.data["match"]["title"] = 'Files"}); hl.exec_cmd("never")'
    assert not visual.rules(after)


def test_unknown_local_keys_are_environment_evidence(tmp_path, monkeypatch):
    from eidolon.adapters.hyprland import dispatch

    monkeypatch.setattr(dispatch, "key_issue", lambda key: "Unknown XKB key symbol")
    cfg = analyze(
        fixture(
            tmp_path,
            """
hl.bind("SUPER + Alien",function() end)
hl.bind("SUPER + Other",hl.dsp.no_op())
""",
        )
    )
    assert not cfg.subset("errors")
    assert [f.ordinal for f in cfg.raw if f.rule_id == "HYP-KEY"] == [0, 1]
    assert cfg.coverage["totals"]["validated"] == 0


def test_draft_counter_parity_for_simple_and_degenerate_values(tmp_path):
    for line in [
        "monitor=,,,",
        "bind=,A,exec,kitty",
        "unbind=,",
        "$v=two",
        "general:gaps_in=2",
        "monitor=,preferred,auto,1",
    ]:
        a = analyze(fixture(tmp_path, line, "conf"))
        assert a.coverage["totals"]["editable"] == len(a.edits.targets)


def test_lua_results_adjustment_and_updated_table_origin(tmp_path):
    p = fixture(
        tmp_path,
        """
local function gap() return 4,8 end
local function nothing() end
local style={}
style.border_size=3
hl.config{general={gaps_in={2,gap()},gaps_out={(gap()),nothing()},border_size=style.border_size}}
""",
    )
    a = analyze(p)
    assert a.cfg.effective == {
        "general.gaps_in": "2 4 8",
        "general.gaps_out": "4",
        "general.border_size": "3",
    }
    target = a.edits.targets[a.cfg.settings[-1].ordinal]["value"]
    assert target.indirect and p.read_bytes()[target.start : target.end] == b"3"


def test_preview_size_and_optional_monitor_choices(tmp_path):
    from eidolon.analysis import Analysis

    cfg = analyze(
        fixture(
            tmp_path,
            """monitor=,preferred,auto,1
monitor=B,8000x6000,auto,1
monitor=C,800x600,bad,1
monitor=D,800x600,0x0,1
""",
            "conf",
        )
    ).cfg
    report = Analysis(cfg, [MonitorInfo(name="A")])
    assert report.coverage["totals"]["previewable"] == 1
    assert (
        report.coverage["totals"]["correctable"] == 2
    )  # only B and D have output corrections
    assert any("Select A" in fix.label for _, fix in report.choices(cfg))
    with pytest.raises(ValueError, match="excessive"):
        preview.screens(cfg, [])


def test_dispatcher_boundaries_and_unverified_selectors():
    from eidolon.adapters.hyprland import dispatch

    # New metadata must have a deliberate validation path.
    assert dispatch.dispatchers() == (
        dispatch.SHAPES.keys()
        | dispatch.NO_ARGS
        | dispatch.STRINGS
        | {"force_idle", "exec_cmd", "exec_raw"}
    )
    valid = [
        ("cursor.move", [{"x": -7, "y": 42}]),
        ("cursor.move_to_corner", [{"corner": 3}]),
        ("window.move", [{"workspace": "special:notes", "follow": False}]),
        ("window.float", [{"action": "toggle"}]),
        ("window.fullscreen", [{"mode": "maximized", "action": "set"}]),
        ("window.resize", [{"x": 10, "y": -4, "relative": True}]),
        ("focus", [{"workspace": "e+1"}]),
        ("global", ["shell:action", False]),
        ("no_op", []),
        ("force_idle", [10]),
    ]
    invalid = [
        ("cursor.move", [{"x": True, "y": 0}]),
        ("cursor.move_to_corner", [{"corner": 4}]),
        ("window.move", [{"workspace": 0}]),
        ("window.move", [{"workspace": "name:"}]),
        ("window.move", [{"workspace": 1, "follow": "yes"}]),
        ("window.alter_zorder", [{"mode": "middle"}]),
        ("window.fullscreen", [{"action": "bad"}]),
        ("focus", [{"monitor": "desc:"}]),
        ("window.resize", [4]),
        ("window.signal", [{"signal": 1.5}]),
        ("send_key_state", [{"mods": "", "key": "mouse:0", "state": "held"}]),
        ("global", []),
        ("exit", ["unexpected"]),
        ("force_idle", [False]),
    ]
    for name, args in valid:
        assert dispatch.lua(name, json.dumps(args)) == "", (name, args)
    for name, args in invalid:
        assert dispatch.lua(name, json.dumps(args)), (name, args)
    for name, args in [
        ("extension.jump", []),
        ("focus", [{"monitor": "desc:Projector"}]),
        ("layout", ["custom orientation"]),
        ("focus", [{"workspace": "future:5"}]),
        ("focus", [{"plugin_selector": 3}]),
    ]:
        assert dispatch.lua(name, json.dumps(args)) is None
    assert dispatch.key_issue("code:8") == dispatch.key_issue("mouse:272") == ""
    assert dispatch.key_issue("code:0") and dispatch.key_issue("mouse:65536")
    assert dispatch.key_issue("switch:on:Lid") is None


def test_runtime_normalization_keeps_noncomparable_evidence(tmp_path):
    from eidolon.adapters.hyprland import runtime

    a = analyze(
        fixture(
            tmp_path,
            """
hl.config{general={gaps_in={1,2,3}, border_size=5, col={active_border="rgb(abcdef)"}},decoration={shadow={offset={x=1,y=3}},rounding=4}}
""",
        )
    )
    rows = [
        {"name": "general:gaps_in", "current": [1, 2, 3, 2]},
        {"name": "general:col:active_border", "current": "ffabcdef"},
        {"name": "decoration:shadow:offset", "current": {"x": 1, "y": 3}},
        {"name": "decoration:rounding", "current": None},
        {"name": "general:layout", "default": "master", "current": "master"},
    ]
    result = runtime.options(a.cfg, rows)
    assert result["matching"] == [
        "decoration.shadow.offset",
        "general.col.active_border",
        "general.gaps_in",
    ]
    assert result["static_only"] == ["general.border_size"]
    assert result["unobservable"] == ["decoration.rounding"]
    assert result["runtime_only"] == result["at_default"] == ["general.layout"]
    assert runtime.equivalent(
        "rgb(abcdef) rgb(ffffff) 0deg",
        "rgb(abcdef) rgb(ffffff) 360deg",
        "string|HL.Gradient",
    )
    assert runtime.equivalent("no", "false", "boolean")
    assert runtime.equivalent("4", "4.0", "integer")
    assert runtime.equivalent("4", {}, "integer") is None
    assert runtime.equivalent("4", "maybe", "boolean") is None
    assert runtime.action("workspace", "002") == runtime.action(
        "focus", '[{"workspace":2}]'
    )
    assert runtime.action("exec_cmd", "printf 'a b'") != runtime.action(
        "exec", "printf 'a  b'"
    )
    assert runtime.action("callback", "") is None


def test_static_rule_limits_and_complex_effects():
    from eidolon.adapters.hyprland.rules import action, pattern_issue

    for pattern in (r"^File(s)?$", r"[0-9]+", r"editor\.desktop"):
        assert pattern_issue(pattern) == ""
    for pattern in ("(?=bad)", "(unclosed", "x)", "*", "["):
        assert pattern_issue(pattern)
    assert pattern_issue("a" * 4097) is None
    for key, valid, invalid in [
        ("opacity", "0.75 override 1", "1.1"),
        ("idle_inhibit", "focus", "typo"),
        ("rounding", "6", "-1"),
        ("match.float", "1", "perhaps"),
        ("match.class", "Editor", True),
        ("float", True, "maybe"),
        ("move", "25% -30", ""),
    ]:
        assert action(key, valid) == ""
        assert action(key, invalid)
    assert action("suppress_event", "future_event") is None
    assert action("plugin_effect", "opaque") is None


def test_version_evidence_and_cross_version_option_guard(tmp_path):
    from eidolon.adapters.hyprland import schema

    cfg = load_config(fixture(tmp_path, "general:gaps_in=3", "conf"))
    old = set(schema.bundled(True)["types"])
    current = set(schema.bundled()["types"])
    schema.attach(cfg, "0.54.0")
    assert schema.availability("general.gaps_in", cfg) == "supported"
    assert (
        schema.availability(next(iter(current - old)), cfg) == "only in newer snapshot"
    )
    cfg = load_config(fixture(tmp_path, "hl.config{general={gaps_in=3}}"))
    schema.attach(cfg, "0.57.2")
    historical = old - current - cfg.options.keys()
    assert schema.availability(next(iter(historical)), cfg) == "only in older snapshot"
    assert schema.availability("plugin.extra", cfg) == "plugin"
    assert schema.availability("future.extra", cfg) == "unknown"


def test_still_capabilities_match_renderer_inputs():
    from eidolon import visual

    cfg = parse_config(
        "general:layout=master\nmaster:orientation=top\n"
        "windowrule=match:title ^Files$, rounding 4\n"
        "windowrule=match:title ^F.*$, rounding 3\n"
        "group:groupbar:height=16\n"
    )
    assert visual.rules(cfg) == ["match:title Files, rounding 4"]
    assert visual.capability(cfg.settings[1]) == "native"
    assert visual.capability(cfg.settings[2]) == "native"
    keys, skipped = preview.changes(cfg, None)
    assert {"windowrule", "group.groupbar.height"} <= skipped
    assert preview.omitted_effects([cfg], keys, "SIMULATED") == {
        "master.orientation",
        "window rules",
    }
    assert not preview.omitted_effects([cfg], keys, "COMPOSITOR RENDERED")
