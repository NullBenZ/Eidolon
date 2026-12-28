"""Presentation groups preserve the engine's compact findings and their order."""

import re
from collections import defaultdict

from .storage import digest


class Diagnostics:
    def __init__(self, cfg):
        self.cfg = cfg
        self.items = {s.ordinal: s for s in cfg.settings}
        self.binds = defaultdict(list)
        for b in cfg.binds:
            if not b.overridden:
                self.binds[b.signature, "r" in b.variant[4:]].append(b)

    def related(self, f):
        b = self.items.get(f.ordinal)
        if f.rule_id == "HYP-001" and hasattr(b, "signature"):
            return self.binds[b.signature, "r" in b.variant[4:]]
        return []

    def group(self, f):
        peers = self.related(f)
        if peers:
            b = peers[0]
            actions = {p.dispatcher.lower() for p in peers}
            family = (
                "workspace"
                if any("workspace" in a for a in actions)
                or any(
                    p.dispatcher == "focus" and "workspace" in p.arg.lower()
                    for p in peers
                )
                else "media"
                if b.key.lower().startswith(("xf86audio", "xf86monbrightness"))
                else "other"
            )
            origins = tuple(
                (p.file, p.line_number, p.variant, p.dispatcher) for p in peers
            )
            if family == "media":
                origins = tuple(sorted({(p.file, "r" in p.variant[4:]) for p in peers}))
            return (
                f.rule_id,
                family,
                b.submap,
                origins,
            ), f"Repeated {family} shortcuts"
        if f.rule_id == "HYP-005":
            return (f.rule_id, f.evidence), f.evidence.split(" in current")[0]
        return (f.rule_id, f.source, f.title, f.evidence), f.title or f.rule_id

    def groups(self, findings):
        groups = {}
        for f in findings:
            key, title = self.group(f)
            groups.setdefault((f.severity, f.label, key), (title, []))[1].append(f)
        return groups.values()

    def binding_note(self, f):
        peers = self.related(f)
        if not peers:
            return ""
        b = peers[0]
        if any(p.unresolved or p.reason or p.dispatcher == "callback" for p in peers):
            note = "Action unresolved"
        elif len({(p.variant, p.dispatcher, p.arg, p.raw_line) for p in peers}) == 1:
            note = "Identical declarations"
        elif len({(p.dispatcher, p.arg) for p in peers}) > 1:
            note = "Different actions may run together or conflict. Intent unknown"
        else:
            note = "Repeated action. Check flags and origin"
        return f"{note} · {'release' if 'r' in b.variant[4:] else 'press'} · {b.submap or 'default map'}"

    def fingerprint(self, f):
        peers = self.related(f)
        items = peers or [self.items.get(f.ordinal)]
        facts = [
            (
                s.file,
                self.cfg.files.get(s.file, ("",))[0],
                s.raw_line.strip(),
                s.effective,
                s.scope,
                s.data,
            )
            for s in items
            if s
        ]
        evidence = f.evidence.split(" at ")[0] if peers else f.evidence
        identity = (
            self.cfg.root,
            f.rule_id,
            f.source,
            f.title,
            f.severity,
            f.label,
            evidence,
            facts,
        )
        return digest(repr(identity).encode())


def safe_text(value):
    return re.sub(
        r"[\x00-\x08\x0b-\x1f\x7f-\x9f\u202a-\u202e\u2066-\u2069]",
        "?",
        str(value).encode("utf8", "replace").decode(),
    )


def redact(value: str):
    value = re.sub(
        r"(?i)\b(?:\w*(?:token|password|passwd|secret|api[_-]?key|authorization)\w*)\s*[:=]\s*(?:\"[^\"]*\"|'[^']*'|[^\n,;]+)",
        "[redacted]",
        value,
    )
    return re.sub(
        r"(?i)\b(?:bearer\s+\S+|sk-[\w-]+|AIza[\w-]+|gh[pousr]_[\w-]+|https?://\S+@\S+)",
        "[redacted]",
        value,
    )
