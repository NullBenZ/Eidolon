"""Read-only comparison of observable IPC fields, with no command execution."""

import json
import re
from collections import Counter, defaultdict

from .models import normalize_mods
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
    "catchall": "a",
    "dont_inhibit": "p",
}


def action(name, arg):
    if not name or name.lower() in {"callback", "lua", "function"} or arg is None:
        return None
    name = name.removeprefix("hl.dsp.")
    name = {"exec_cmd": "exec", "exec_raw": "execr"}.get(name, name)
    if name in {"exec", "execr"}:
        # Preserve quotes, redirections and all whitespace inside the command.
        return name, arg
    if arg.startswith("["):
        try:
            values = json.loads(arg)
        except (ValueError, RecursionError):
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
            else:
                arg = json.dumps(opts, sort_keys=True)
        else:
            return None
    if name in {
        "workspace",
        "movetoworkspace",
        "movetoworkspacesilent",
    } and re.fullmatch(r"\d{1,9}", arg):
        arg = str(int(arg))
    return name, arg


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
        live[
            row.get("submap", ""), row.get("modmask", 0), key, bool(row.get("release"))
        ].append(row)
    left = Counter({k: len(v) for k, v in static.items()})
    right = Counter({k: len(v) for k, v in live.items()})
    matched = (left & right).total()
    equal = different = flags_checked = flags_different = 0
    reordered = []
    for ident in left.keys() & right.keys():
        expected = static[ident]
        observed = live[ident]
        common = {
            k: v
            for k, v in FLAGS.items()
            if all(type(row.get(k)) is bool for row in observed)
        }
        a = [None if b.reason else action(b.dispatcher, b.arg) for b in expected]
        bacts = [
            action(str(r.get("dispatcher", "")), r.get("arg"))
            if isinstance(r.get("arg"), str)
            else None
            for r in observed
        ]
        exact = (Counter(filter(None, a)) & Counter(filter(None, bacts))).total()
        equal += exact
        if len(a) == len(bacts) and None not in a and None not in bacts:
            different += len(a) - exact
            if exact == len(a) and a != bacts:
                reordered.append(ident)
        if common and len(a) == len(bacts):
            fa = Counter(
                (act, tuple(v in item.variant[4:] for v in common.values()))
                for act, item in zip(a, expected)
            )
            fb = Counter(
                (act, tuple(r[k] for k in common)) for act, r in zip(bacts, observed)
            )
            if Counter(a) == Counter(bacts):
                flags_checked += len(a)
                flags_different += len(a) - (fa & fb).total()
    return {
        "live": len(rows),
        "static_effective": sum(left.values()) + skipped,
        "matched": matched,
        "uncompared": skipped,
        "live_only": list((right - left).elements()),
        "static_only": list((left - right).elements()),
        "identity": "submap, modifier mask, key, release",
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
