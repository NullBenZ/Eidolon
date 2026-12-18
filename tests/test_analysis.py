import json
from pathlib import Path
from subprocess import CompletedProcess

import pytest

from eidolon.adapters.hyprland import (
    Mode,
    MonitorInfo,
    machine,
    parse_config,
    run_checks,
)
from eidolon.adapters.hyprland.comparator import (
    compact,
    compare_configs,
    introduced,
    safety_changes,
)
from eidolon.adapters.hyprland.loader import load_config
from eidolon.cli import main
from eidolon.report import _parse_monitor_state, render_effect_view

GRAPH = Path(__file__).parent / "fixtures/graph"


def checks(cfg):
    return run_checks(
        cfg,
        Path("."),
        [
            MonitorInfo(
                name="A",
                available_modes=[Mode(resolution="1920x1200", refresh_rate=60)],
            )
        ],
    )


@pytest.mark.parametrize(
    "scale", ["0", "-1", "NaN", "Infinity", "bad", "1e-500", "1" * 5000]
)
def test_scale(scale):
    c = parse_config(f"monitor=A,1920x1200,0x0,{scale}")
    assert any(f.rule_id == "HYP-SCALE" for f in checks(c))
    assert (
        _parse_monitor_state(f"Res: 1920x1200 | Pos: 0x0 | Scale: {scale}", "A") is None
    )


@pytest.mark.parametrize("value", ["oops", "nan", "inf", "0", "60garbage", "-2"])
def test_refresh(value):
    c = parse_config(f"monitor=A,1920x1200@{value},0x0,1")
    assert [f.severity for f in checks(c)] == ["ERROR"]


@pytest.mark.parametrize("variant", ["bindr", "binde", "bindm", "bindl", "bindel"])
def test_variant(variant):
    line = "bind=SUPER,T,exec,sh"
    changes = compare_configs(
        parse_config(line), parse_config(line.replace("bind", variant)), []
    )
    assert len(changes) == 1 and variant in changes[0].after_state


def test_graph():
    p = GRAPH / "parts/01.conf"
    c = load_config(p)
    assert Path(c.root) == GRAPH / "hyprland.conf"
    assert c.effective["input.touchpad.natural_scroll"] == "true"
    assert c.effective["general.gaps_in"] == "8"
    assert c.effective["general.gaps_out"] == "14"
    draft = load_config(p, draft=p.read_bytes().replace(b"8", b"6"))
    changes = compare_configs(c, draft, checks(draft))
    assert len(changes) == 2
    assert changes[-1].item_id == "general.gaps_in" and changes[-1].location.endswith(
        "02.conf:2"
    )
    assert len([f for f in compact(checks(c)) if f.rule_id == "HYP-001"]) == 1
    assert not list(introduced(checks(c), checks(draft)))
    assert not compare_configs(c, c, checks(c))


def test_cycle_missing_overrides(tmp_path):
    root = tmp_path / "hyprland.conf"
    root.write_text("source=a.conf\nsource=missing\ngeneral:border_size=2\n")
    (tmp_path / "a.conf").write_text(
        "source=hyprland.conf\ngeneral:border_size=1\nexec=$missing"
    )
    c = load_config(root)
    assert c.effective["general.border_size"] == "2"
    assert sum(f.rule_id == "HYP-006" for f in checks(c)) == 2
    assert any(f.rule_id == "HYP-VAR" for f in checks(c))
    assert any(f.rule_id == "HYP-OVERRIDE" for f in checks(c))


def test_submaps_and_quotes():
    c = parse_config(
        'bind=SUPER,T,exec,sh\nsubmap=resize\nbind=SUPER,T,exec,sh\nsubmap=reset\nbindr=SUPER,T,exec,sh\nexec-once=[workspace 2 silent] sh "a,b#c" # note\nexec-once=FOO=bar sh'
    )
    assert not [f for f in checks(c) if f.severity != "INFO"]
    assert c.execs[0].command.endswith('"a,b#c"')
    assert sum("Executable found" in f.evidence for f in checks(c)) == 5
    assert list(safety_changes(parse_config("bind=,t,exec,kitty"), c))


@pytest.mark.parametrize(
    "line",
    [
        "general:border_size=-1",
        "decoration:active_opacity=NaN",
        "decoration:inactive_opacity=2",
        "general:gaps_out=lol",
        "decoration:rounding=x",
        "decoration:blur:size=-1",
        "input:touchpad:natural_scroll=maybe",
        "general:col.active_border=rgb(dead)",
        "monitor=A,1920x1200,bad,1",
        "bind=,T,workspace,0",
        "bezier=x,a,b,c,d",
        "animation=fade,1,5,absent",
        "exec-once=FOO=bar eidolon_nonexistent_test",
    ],
)
def test_invalid_setting(line):
    assert any(f.severity != "INFO" for f in checks(parse_config(line)))


def test_markup_and_scale(capsys):
    line = "monitor=A,1920x1200,-100x0,1"
    a = parse_config(line + ".5")
    b = parse_config(line + "\nfuture = [bold]x[/red]\x1b[2J")
    changes = compare_configs(a, b, checks(b))
    render_effect_view(changes)
    result = capsys.readouterr().out
    assert (
        "33.3%" in result
        and "+125.0%" in result
        and "[/red]" in result
        and "\x1b" not in result
    )
    assert changes[-1].findings[0].label == "UNKNOWN"


def test_lua(tmp_path):
    root = tmp_path / "hyprland.lua"
    root.write_text(
        'require("display")\nlocal mod="SUPER"\nhl.bind(mod .. " + T",hl.dsp.exec_cmd("sh"),{release=true})\nos.execute("touch '
        + str(tmp_path / "bad")
        + '")'
    )
    child = tmp_path / "display.lua"
    child.write_text(
        'hl.monitor {output="A",mode="1920x1200",position="0x0",scale=1.5}\nhl.config({general={border_size=3},decoration={rounding=compute()}})'
    )
    c = load_config(child)
    assert c.monitors[0].scale == "1.5" and c.binds[0].variant == "bindr"
    assert c.effective["general.border_size"] == "3"
    assert len(c.unknowns) == 2
    assert not (tmp_path / "bad").exists()


def test_cli(tmp_path, capsys):
    path = tmp_path / "cfg"
    assert main(["check", str(path)]) == 1
    assert "Traceback" not in capsys.readouterr().out
    path.write_text("monitor=A,1920x1200@oops,0x0,1")
    assert main(["analyze", str(path), "--json"]) == 1
    assert json.loads(capsys.readouterr().out)["findings"][0]["severity"] == "ERROR"
    path.write_text("general { border_size = 2 }")
    assert main(["check", str(path)]) == 0


def test_modes_json(monkeypatch):
    data = [{"name": "A", "availableModes": ["1920x1200@60.00Hz"]}]
    monkeypatch.setattr(
        machine.subprocess,
        "run",
        lambda *a, **kw: CompletedProcess([], 0, json.dumps(data)),
    )
    assert machine.monitors()[0].available_modes[0].refresh_rate == 60


def test_lua_module_export(tmp_path):
    root = tmp_path / "hyprland.lua"
    root.write_text(
        'local vars=require("vars")\nhl.config({general={border_size=vars.style.border}})'
    )
    p = tmp_path / "vars.lua"
    p.write_text("return {style={border=2}}")
    c = load_config(p, draft=b"return {style={border=4}}")
    assert c.root == str(root)
    assert c.effective["general.border_size"] == "4"
    assert c.settings[-1].dependencies == ["vars.style.border"]


def test_monitor_block_and_overlap():
    c = parse_config(
        "monitorv2 {\noutput = B\nmode = 1280x720\nposition = -10x0\nscale = 1\n}\nmonitor=A,1920x1200,0x0,1"
    )
    assert len(c.monitors) == 2
    assert any(f.rule_id == "HYP-OVERLAP" for f in checks(c))


def test_unknown_variable_and_order():
    a = parse_config("$x = 1\nplugin:option = $x\nexec=a\nexec=b")
    b = parse_config("$x = 2\nplugin:option = $x\nexec=b\nexec=a")
    assert len(compare_configs(a, b, checks(b))) == 3

def test_unbind():
    line="bind=SUPER,T,exec,kitty"
    old=parse_config(line)
    new=parse_config(line+"\nunbind=SUPER,T\nbind=SUPER,T,exec,sh")
    assert all(f.rule_id!="HYP-001" for f in checks(new))
    assert list(safety_changes(old,new))

def test_same_value_dependency_change():
    a=parse_config("$g=5\ngeneral:gaps_in=$g")
    b=parse_config("$g=5\ngeneral:gaps_in=5")
    assert len(compare_configs(a,b,checks(b)))==1
