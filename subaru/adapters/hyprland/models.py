from dataclasses import dataclass, field
from functools import lru_cache


@dataclass(slots=True, kw_only=True)
class Mode:
    resolution: str
    refresh_rate: float


@dataclass(slots=True, kw_only=True)
class MonitorInfo:
    name: str
    description: str = ""
    active_mode: Mode | None = None
    available_modes: list[Mode] = field(default_factory=list)


@dataclass(slots=True, kw_only=True)
class Directive:
    raw_line: str
    line_number: int
    file: str = "<memory>"
    category: str = "Unknown"
    setting: str = ""
    value: str = ""
    effective: str = ""
    dependencies: list[str] = field(default_factory=list)
    unresolved: list[str] = field(default_factory=list)
    scope: str = ""
    overridden: bool = False
    problem: str = ""
    reason: str = ""
    start_byte: int | None = None
    end_byte: int | None = None
    end_line: int | None = None
    ordinal: int = 0
    data: dict = field(default_factory=dict)
    derived: bool = False


@dataclass(slots=True, kw_only=True)
class MonitorDirective(Directive):
    name: str
    resolution: str
    position: str
    scale: str
    extras: list[str] = field(default_factory=list)


@dataclass(slots=True, kw_only=True)
class BindDirective(Directive):
    variant: str
    mods: str
    key: str
    dispatcher: str
    arg: str
    description: str = ""
    submap: str = ""

    @property
    def signature(self) -> str:
        mods = normalize_mods(self.mods)
        return (self.submap + "/" if self.submap else "") + f"{mods}:{self.key.lower()}"


@dataclass(slots=True, kw_only=True)
class ExecDirective(Directive):
    is_once: bool
    command: str


@dataclass(slots=True, kw_only=True)
class SourceDirective(Directive):
    path: str
    targets: list[str] = field(default_factory=list)


@dataclass(slots=True, kw_only=True)
class UnknownDirective(Directive):
    content: str


@dataclass(slots=True, kw_only=True)
class HyprlandConfig:
    variables: dict[str, str] = field(default_factory=dict)
    monitors: list[MonitorDirective] = field(default_factory=list)
    binds: list[BindDirective] = field(default_factory=list)
    execs: list[ExecDirective] = field(default_factory=list)
    sources: list[SourceDirective] = field(default_factory=list)
    unknowns: list[UnknownDirective] = field(default_factory=list)
    settings: list[Directive] = field(default_factory=list)
    root: str = ""
    files: dict[str, tuple[str, str]] = field(default_factory=dict)
    graph: dict[str, list[str]] = field(default_factory=dict)
    effective: dict[str, str] = field(default_factory=dict)
    locations: dict[str, str] = field(default_factory=dict)
    inactive: list[tuple[str, int, str]] = field(default_factory=list)
    source_text: dict[str, str] = field(default_factory=dict)
    schema_version: str = ""
    schema_reference: str = ""
    options: dict = field(default_factory=dict)
    probes: dict[str, tuple[str, bool]] = field(default_factory=dict)
    origins: dict[int, tuple[str, int, int]] = field(default_factory=dict)
    chains: dict[int, tuple[str, ...]] = field(default_factory=dict)


@lru_cache(maxsize=128)
def normalize_mods(mods):
    names = {"mod4": "super", "win": "super", "control": "ctrl", "mod1": "alt"}
    return " ".join(
        sorted(
            {
                names.get(s, s)
                for s in mods.lower().replace("+", " ").replace("_", " ").split()
            }
        )
    )
