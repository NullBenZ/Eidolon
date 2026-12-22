"""Cross-file and safety regressions for the static frontends."""

import json
from pathlib import Path

import pytest

from eidolon.adapters.hyprland import machine, parse_config, run_checks, schema
from eidolon.adapters.hyprland.checks import executable
from eidolon.adapters.hyprland.comparator import compare_configs
from eidolon.adapters.hyprland.loader import load_config
from eidolon.cli import main
from eidolon.coverage import compare_live, measure


def lua(tmp_path, source):
    path = tmp_path / "hyprland.lua"
    path.write_text(source)
    return load_config(path)


def test_lua_scope_and_module_closure(tmp_path):
    sub = tmp_path / "lib"
    sub.mkdir()
    helper = sub / "init.lua"
    helper.write_text("local n=2; return function(i) return n*i end")
    root = tmp_path / "hyprland.lua"
    root.write_text("""local calc=require("lib")
local configure=hl.config
local n=5
do local n=calc(2)
   if n>1 then configure{general={border_size=n}} end
end
local opts={decoration={}}
opts.decoration.rounding=calc(n)
configure(opts)
local bind=hl.bind
local action=hl.dsp.exec_cmd
local keys={"T","U"}
for i,key in ipairs(keys) do
  bind([[SUPER + ]] .. key, action("sh " .. i),{release=true})
end
""")
    c = load_config(helper)
    assert c.effective == {"general.border_size": "4", "decoration.rounding": "10"}
    assert [(s.key, s.arg, s.variant) for s in c.binds] == [
        ("T", "sh 1", "bindr"),
        ("U", "sh 2", "bindr"),
    ]
    after = load_config(helper, draft=helper.read_bytes().replace(b"n=2", b"n=3"))
    assert after.effective["decoration.rounding"] == "15"
    assert after.effective["general.border_size"] == "6"
    assert any(
        change.item_id == "decoration.rounding"
        for change in compare_configs(c, after, [])
    )
    assert helper.read_text().startswith("local n=2")


def test_module_path_cycle_cache_and_reference(tmp_path):
    d = tmp_path / "custom"
    d.mkdir()
    (d / "styles.lua").write_text('require("hyprland");hl.env("A","a");return {gap=6}')
    (tmp_path / "script.lua").write_text('hl.exec_cmd("never")')
    c = lua(
        tmp_path,
        """package.path=package.path .. ";custom/?.lua"
local s=require("styles")
require("styles")
hl.config{general={gaps_out=s.gap}}
loadfile("script.lua")
dofile("../outside.lua")""",
    )
    assert any("Circular" in s.problem for s in c.sources)
    assert len([s for s in c.settings if s.setting == "env"]) == 1
    assert c.effective["general.gaps_out"] == "6"
    assert not c.execs
    assert c.sources[-2].targets and c.sources[-1].reason


def test_callbacks_are_registered_but_never_invoked(tmp_path):
    flag = tmp_path / "side-effect"
    c = lua(
        tmp_path,
        f"""local f=function() os.execute("touch {flag}") end
hl.on("window.open",f)
hl.define_submap("mode",function()
    for i=1,3 do hl.bind("SUPER + " .. i, f) end
end)
hl.bind("SUPER + 1",hl.dsp.window.resize(hl.get_active_window()))
hl.bind("SUPER + 2",hl.dsp.window.close())
""",
    )
    assert [b.submap for b in c.binds] == ["mode"] * 3 + ["", ""]
    assert c.binds[0].data["callback"]["line"] == 1
    assert all(b.reason for b in c.binds[:4])
    assert not c.binds[-1].reason and not flag.exists()
    assert not any(f.rule_id == "HYP-001" for f in run_checks(c, tmp_path))


@pytest.mark.parametrize(
    "source",
    [
        "while true do end",
        "local function rec() return rec() end; rec()",
        "for i=1,1000000 do hl.env('A','b') end",
        'local a="foo";for i=1,100 do a=a..a end',
        "local t={};t.t=t;hl.config(t)",
        "local a=1; if os.time() then a=9 end;hl.config{general={border_size=a}}",
        "local f=io.open('/etc/passwd');f:read()",
    ],
)
def test_static_unsafe_or_unbounded_is_unknown(tmp_path, source):
    c = lua(tmp_path, source)
    assert "general.border_size" not in c.effective
    assert any(f.label == "UNKNOWN" for f in run_checks(c, tmp_path))
    assert len(c.settings) < 100


def test_lua_syntax_recovery_and_spans(tmp_path):
    source = "hl.config({general={border_size=}})\n-- 🪟\nhl.config{decoration={rounding=2+4}}"
    c = lua(tmp_path, source)
    assert c.unknowns[0].problem == "Lua syntax error"
    item = c.settings[-1]
    assert item.effective == "6" and item.line_number == 3
    assert source.encode()[item.start_byte : item.end_byte] == b"rounding=2+4"


def test_hyprlang_inline_escapes_pragmas_and_include_order(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    root = tmp_path / "hyprland.conf"
    root.write_text("""$a=3
$b=$a
# hyprlang if a
source=$HOME/items/*.conf
# hyprlang endif
# hyprlang if !a
exec=disabled
# hyprlang endif
decoration { blur { size = {{ b + 1 }} } }
exec=echo "a,b#c" ##abc # omitted
exec=${b}
broken
input { kb_variant = }
""")
    d = tmp_path / "items"
    d.mkdir()
    (d / "b.conf").write_text("general:gaps_out=$b")
    (d / "a.conf").write_text("general:gaps_out=7\n$a=4")
    c = load_config(root)
    assert c.effective["general.gaps_out"] == "3"
    assert c.effective["decoration.blur.size"] == "4"
    assert c.effective["input.kb_variant"] == ""
    assert [s.command for s in c.execs] == ['echo "a,b#c" #abc', "3"]
    assert c.inactive and len(c.unknowns) == 1
    gap = [s for s in c.settings if s.setting == "general.gaps_out"][-1]
    assert gap.dependencies == ["b", "a"]
    assert c.locations[gap.setting].endswith("b.conf:1")
    size = next(s for s in c.settings if s.setting == "decoration.blur.size")
    assert root.read_bytes()[size.start_byte : size.end_byte] == b"size = {{ b + 1 }}"


def test_root_selection_coverage_and_ipc(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    monkeypatch.setattr(machine, "query", lambda *_: None)
    d = tmp_path / "hypr"
    d.mkdir()
    f = d / "hyprland.conf"
    f.write_text("general:border_size=2\nbind=Mod4+Ctrl,T,exec,sh\nfuture:something=x")
    assert main(["coverage", "--json"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert data["totals"]["total"] == 3
    assert data["totals"]["recognized"] == 2 and data["totals"]["unsupported"] == 1
    assert data["runtime_resolved"] is None and data["details"][-1]["line"] == 3
    (d / "hyprland.lua").touch()
    assert main(["check", "--json"]) == 1
    assert "Multiple" in json.loads(capsys.readouterr().out)["error"]
    assert main(["check", "--root", str(f)]) == 0
    monkeypatch.setattr(
        machine, "query", lambda *_: [{"modmask": 68, "key": "t", "submap": ""}]
    )
    assert compare_live(load_config(f), None)["bindings"]["matched"] == 1


def test_types_rules_and_output_checks(tmp_path):
    c = lua(
        tmp_path,
        """hl.config {input={sensitivity=-1.2,repeat_rate=10000},decoration={shadow={offset={1,2}}}}
hl.window_rule {match={class=".*"}, opacity=2}
hl.workspace_rule {gaps_in=1}
hl.device {name="a",sensitivity=5}
hl.gesture {fingers=0,direction="left",action="workspace"}
hl.monitor{output="A",mode="1000x800@59.94",scale=1,position="0x0",transform=9}
hl.animation {leaf="windows",enabled=true,speed=1,bezier="default",style="popin 200%"}
hl.permission {type="x"}
hl.config(1)
""",
    )
    findings = run_checks(c, tmp_path)
    errors = {f.title for f in findings if f.severity == "ERROR"}
    assert {
        "input.sensitivity",
        "input.repeat_rate",
        "windowrule",
        "workspacerule",
        "device",
        "gesture",
        "monitor",
        "animation",
        "permission",
        "Unknown syntax",
    } <= errors
    assert "decoration.shadow.offset" not in errors
    assert measure(c, findings)["totals"]["unsupported"] == 1


def test_schema_provenance_and_validation(monkeypatch):
    monkeypatch.setattr(schema, "installed_types", dict)
    opts = schema.schema()
    assert opts["input.sensitivity"]["minimum"] == -1
    assert opts["input.sensitivity"]["runtime"] is None
    assert not schema.schema("0.999")
    live = [
        {"name": "general:border_size", "default": 1, "current": 99, "min": 0, "max": 3}
    ]
    c = parse_config("general:border_size=4")
    schema.attach(c, "0.57.2", live)
    opt = c.options["general.border_size"]
    assert opt["runtime"] and opt["default"] == 1 and "current" not in opt
    assert any(f.rule_id == "HYP-VALUE" for f in run_checks(c, Path(".")))


def test_diff_explains_shadowed_and_unresolved_changes(tmp_path):
    old = parse_config("general:border_size=1\ngeneral:border_size=3")
    new = parse_config("general:border_size=2\ngeneral:border_size=3")
    assert compare_configs(old, new, [])[0].impact == "effective value unchanged"
    old = lua(tmp_path, 'local f=function() x() end;hl.bind("SUPER + T",f)')
    new = lua(tmp_path, 'local f=function() y() end;hl.bind("SUPER + T",f)')
    assert compare_configs(old, new, [])[0].impact == "unresolved"


def test_shell_wrappers_and_uncertainty():
    assert (
        executable('[workspace 2 silent] env FOO=test "/a path/tool"') == "/a path/tool"
    )
    assert executable("PATH=/other tool") is None
    assert executable("$(select_command)") is None
    c = parse_config("exec-once = possible_function && app")
    assert run_checks(c, Path("."))[0].label == "UNKNOWN"


def test_lua_config_fields_cannot_open_files(tmp_path):
    (tmp_path / "private.conf").write_text("exec=never")
    c = lua(
        tmp_path,
        'hl.config{source="private.conf",require="private",general={border_size=3}}',
    )
    assert not c.sources and not c.execs and len(c.files) == 1
    assert len(c.unknowns) == 2 and c.effective["general.border_size"] == "3"


def test_legacy_schema_keeps_its_own_bounds(tmp_path):
    path = tmp_path / "hyprland.conf"
    path.write_text("general:border_size=5")
    c = load_config(path)
    schema.attach(c, "0.57.2", [{"name": "general:border_size", "min": 1, "max": 2}])
    opt = c.options["general.border_size"]
    assert opt["languages"] == ["Hyprlang"] and opt["maximum"] == 20
    assert opt["default"] == 1 and opt["runtime"] is None
