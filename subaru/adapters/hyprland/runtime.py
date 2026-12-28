"""Read-only comparison of observable IPC fields, with no command execution."""

import json
import re
from collections import Counter, defaultdict

from .dispatch import NO_ARGS
from .models import normalize_mods
from .rules import DISPATCHERS, LEGACY, REQUIRED
from .values import BOOL, color, gradient, number

BITS = {
    "shift": 1,
    "caps": 2,
    "ctrl": 4,
    "alt": 8,
    "mod2": 16,
    "mod3": 32,
    "super": 64,
    "mod5": 128,
}
FLAGS = {
    "locked": "l",
    "repeat": "e",
    "non_consuming": "n",
    "mouse": "m",
    "transparent": "t",
    "ignore_mods": "i",
    "longPress": "o",
    "submap_universal": "u",
    "catch_all": "catchall",
    "dont_inhibit": "p",
}


# 0.57.2 exposes the factory's leaf name and a Lua registry reference.
# "move" can be a window, workspace or cursor operation. Never guess a namespace.
LEAVES = Counter(k.rsplit(".", 1)[-1] for k in DISPATCHERS)
NO_ARG_LEAVES = {
    k.rsplit(".", 1)[-1]: k for k in NO_ARGS if LEAVES[k.rsplit(".", 1)[-1]] == 1
}
OPAQUE = "runtime_callback_opaque"
UNKNOWN = "inconclusive"
UNSUPPORTED = "unsupported_comparison"


def callback(name):
    return name.lower() in {"callback", "lua", "function"} or name.lower().startswith(
        ("function:", "lua:", "callback:")
    )


def action(name, arg, *, encoded=True):
    """A tuple is complete observable evidence. Never interpret command text."""
    if not isinstance(name, str) or not name or callback(name):
        return None
    if wrapper := re.fullmatch(r"HL\.Dispatcher\(([\w.]+)\)", name):
        leaf = wrapper[1].removeprefix("hl.dsp.")
        factory = leaf if leaf in NO_ARGS else NO_ARG_LEAVES.get(leaf)
        return (factory, "") if factory else None
    name = name.removeprefix("hl.dsp.")
    if name not in DISPATCHERS and name not in LEGACY:
        return None
    if arg is None and name in NO_ARGS:
        arg = ""
    if not isinstance(arg, str):
        return None
    name = {"exec_cmd": "exec", "exec_raw": "execr"}.get(name, name)
    if name in {"exec", "execr"}:
        return (name, arg) if arg else None
    if not encoded and name not in LEGACY and name not in NO_ARGS:
        # Lua-only names have no documented native argument encoding.
        return None
    if encoded and arg.startswith("["):
        try:
            values = json.loads(arg)
        except (ValueError, RecursionError):
            return None
        if not isinstance(values, list):
            return None
        if not values:
            arg = ""
        elif len(values) == 1 and isinstance(values[0], str):
            arg = values[0]
        elif len(values) == 1 and isinstance(values[0], dict):
            opts = values[0]
            if name == "focus" and opts.keys() == {"workspace"}:
                name, arg = "workspace", str(opts["workspace"])
            elif name == "window.move" and opts.keys() == {"workspace"}:
                name, arg = "movetoworkspace", str(opts["workspace"])
            elif name == "focus" and opts.keys() == {"monitor"}:
                name, arg = "focusmonitor", str(opts["monitor"])
            else:
                arg = json.dumps(opts, sort_keys=True)
        else:
            return None
    if name == "workspace.toggle_special":
        name = "togglespecialworkspace"
    if name in {
        "workspace",
        "movetoworkspace",
        "movetoworkspacesilent",
    } and re.fullmatch(r"[0-9]{1,9}", arg):
        arg = str(int(arg))
    if not arg and name in REQUIRED:
        return None
    return name, arg


def live_action(row):
    name, arg = row.get("dispatcher"), row.get("arg")
    if not isinstance(name, str) or not name:
        return UNKNOWN
    if callback(name):
        return OPAQUE
    if result := action(name, arg, encoded=False):
        return result
    if name.startswith("HL.Dispatcher("):
        return UNKNOWN
    if name not in LEGACY and name not in DISPATCHERS:
        return UNSUPPORTED
    if arg is None or arg == "":
        return UNKNOWN
    return UNSUPPORTED


def expected_action(b):
    if b.dispatcher == "callback":
        return OPAQUE if b.data.get("registered") else UNKNOWN
    if b.dispatcher not in LEGACY and b.dispatcher not in DISPATCHERS:
        return UNSUPPORTED
    if b.reason:
        return UNKNOWN
    return action(b.dispatcher, b.arg, encoded="flags" in b.data) or UNSUPPORTED


def compare_actions(expected, observed):
    """Cancel exact copies first. Never assign unknown duplicates by row order."""
    a, b = Counter(expected), Counter(observed)
    n = min(len(expected), len(observed))
    exact = sum(count for key, count in (a & b).items() if isinstance(key, tuple))
    counts = Counter(verified_equivalent=exact)
    residual = n - exact
    if not residual:
        return counts
    if all(isinstance(k, tuple) for k in a.keys() | b.keys()):
        counts["verified_different"] = residual
    elif len(expected) != len(observed):
        counts[UNKNOWN] = residual
    else:
        # Reason counts describe the unavailable evidence, not a claimed pairing.
        for reason in (OPAQUE, UNSUPPORTED):
            count = min(residual, max(a[reason], b[reason]))
            counts[reason] = count
            residual -= count
        counts[UNKNOWN] = residual
    return counts


def bindings(cfg, rows):
    static = defaultdict(list)
    live = defaultdict(list)
    skipped = 0
    for b in cfg.binds:
        if b.overridden:
            continue
        mods = normalize_mods(b.mods).split()
        if any(m not in BITS for m in mods) or b.unresolved:
            skipped += 1
            continue
        ident = (
            b.submap,
            sum(BITS[m] for m in mods),
            b.key.lower(),
            "r" in b.variant[4:],
        )
        static[ident].append(b)
    for row in rows:
        if (
            not isinstance(row, dict)
            or not isinstance(row.get("submap", ""), str)
            or type(row.get("modmask", 0)) is not int
        ):
            continue
        key = (
            "code:" + str(row["keycode"])
            if row.get("keycode")
            else str(row.get("key", "")).lower()
        )
        # Hyprland 0.57.2 quotes this particular boolean in JSON.
        universal = row.get("submap_universal")
        if universal in ("true", "false"):
            row = dict(row, submap_universal=universal == "true")
        live[
            row.get("submap", ""), row.get("modmask", 0), key, bool(row.get("release"))
        ].append(row)
    left = Counter({k: len(v) for k, v in static.items()})
    right = Counter({k: len(v) for k, v in live.items()})
    matched = (left & right).total()
    comparison = Counter(
        dict.fromkeys(
            ("verified_equivalent", "verified_different", UNKNOWN, OPAQUE, UNSUPPORTED),
            0,
        )
    )
    flags_checked = flags_different = 0
    reordered = []
    for ident in left.keys() & right.keys():
        expected = static[ident]
        observed = live[ident]
        common = {
            k: v
            for k, v in FLAGS.items()
            if all(type(row.get(k)) is bool for row in observed)
        }
        a = [expected_action(b) for b in expected]
        bacts = [live_action(r) for r in observed]
        counts = compare_actions(a, bacts)
        comparison.update(counts)
        if len(a) == len(bacts) == counts["verified_equivalent"] and a != bacts:
            reordered.append(ident)
        if common and len(a) == len(bacts):
            # Only associate flags with actions when all actions are observable.
            joint = counts["verified_equivalent"] == len(a)
            fa = Counter(
                (
                    act if joint else None,
                    tuple(
                        item.key.lower() == "catchall"
                        if v == "catchall"
                        else v in item.variant[4:]
                        for v in common.values()
                    ),
                )
                for act, item in zip(a, expected)
            )
            fb = Counter(
                (act if joint else None, tuple(r[k] for k in common))
                for act, r in zip(bacts, observed)
            )
            flags_checked += len(a)
            flags_different += len(a) - (fa & fb).total()
    equal = comparison["verified_equivalent"]
    different = comparison["verified_different"]
    return {
        "live": len(rows),
        "static_effective": sum(left.values()) + skipped,
        "matched": matched,
        "uncompared": skipped,
        "live_only": list((right - left).elements()),
        "static_only": list((left - right).elements()),
        "identity": "submap, modifier mask, key, release",
        "action_comparison": dict(comparison),
        "actions_matched": equal,
        "actions_different": different,
        "actions_unobservable": matched - equal - different,
        "reordered": reordered,
        "flags_compared": flags_checked,
        "flags_different": flags_different,
    }


def equivalent(value, current, kind):
    if kind == "boolean" or isinstance(current, bool):
        if str(current).lower() in BOOL and value.lower() in BOOL:
            yes = {"1", "on", "true", "yes"}
            return (value.lower() in yes) == (str(current).lower() in yes)
        return None
    if kind in {"integer|HL.CssGap", "HL.Vec2Like"}:
        if isinstance(current, dict):
            current = [current.get(k) for k in ("x", "y")]

        def coords(v):
            parts = v if isinstance(v, list) else str(v).replace(",", " ").split()
            nums = [number(str(p)) for p in parts]
            if None in nums or not 1 <= len(nums) <= 4:
                return None
            if kind == "HL.Vec2Like":
                return nums if len(nums) == 2 else None
            return (nums * 4)[:4] if len(nums) != 3 else [*nums, nums[1]]

        x, y = coords(value), coords(current)
        return x == y if x and y else None
    if type(current) in (int, float) and number(value) is not None:
        return abs(number(value) - current) < 1e-5
    if isinstance(current, str):
        if re.fullmatch("[a-fA-F0-9]{8}", current) and color(value):
            return color(value).lower() == color("0x" + current).lower()
        if kind in {"color", "string|HL.Gradient"} or color(value):
            a, b = gradient(value), gradient(current)
            if a and b:
                return [v.lower() for v in a[0]] == [v.lower() for v in b[0]] and a[
                    1
                ] % 360 == b[1] % 360
        elif kind == "string":
            return value == current
        elif (
            kind in {"number", "integer"}
            and number(value) is not None
            and number(current) is not None
        ):
            return abs(float(value) - float(current)) < 1e-5
    return None


def options(cfg, descriptions):
    metadata = {
        d["name"].replace(":", "."): d
        for d in descriptions
        if isinstance(d, dict) and isinstance(d.get("name"), str)
    }
    configured = {
        s.setting
        for s in cfg.settings
        if not s.overridden
        and (
            s.setting in cfg.options
            or s.setting in metadata
            or s.setting.startswith("plugin.")
        )
    }
    configured.update(k for k in cfg.effective if k in metadata or k in cfg.options)
    groups = {
        key: []
        for key in (
            "matching",
            "different",
            "static_only",
            "runtime_only",
            "unobservable",
            "unresolved",
            "unsupported",
            "at_default",
            "changed_from_default",
        )
    }
    for k in sorted(configured | metadata.keys()):
        d = metadata.get(k, {})
        current = d.get("current")
        if k not in configured:
            group = "runtime_only"
            if (
                current is not None
                and d.get("default") is not None
                and type(current) is type(d["default"])
            ):
                groups[
                    "at_default" if current == d["default"] else "changed_from_default"
                ].append(k)
        elif k not in cfg.effective:
            group = "unresolved"
        elif k not in metadata:
            group = "static_only"
        elif current is None:
            group = "unobservable"
        else:
            equal = (
                None
                if k.startswith("plugin.")
                else equivalent(
                    cfg.effective[k], current, cfg.options.get(k, {}).get("type")
                )
            )
            group = (
                "unsupported" if equal is None else "matching" if equal else "different"
            )
        groups[group].append(k)
    return {
        "described": len(descriptions),
        "comparable": len(groups["matching"]) + len(groups["different"]),
        **groups,
    }
