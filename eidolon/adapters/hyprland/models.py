from pydantic import BaseModel


class Mode(BaseModel):
    resolution: str
    refresh_rate: float


class MonitorInfo(BaseModel):
    name: str
    active_mode: Mode | None = None
    available_modes: list[Mode] = []


class Directive(BaseModel):
    raw_line: str
    line_number: int
    file: str = "<memory>"
    category: str = "Unknown"
    setting: str = ""
    value: str = ""
    effective: str = ""
    dependencies: list[str] = []
    unresolved: list[str] = []
    scope: str = ""
    overridden: bool = False
    problem: str = ""
    reason: str = ""
    start_byte: int | None = None
    end_byte: int | None = None
    end_line: int | None = None
    ordinal: int = 0
    data: dict = {}
    derived: bool = False


class MonitorDirective(Directive):
    name: str
    resolution: str
    position: str
    scale: str
    extras: list[str] = []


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


class ExecDirective(Directive):
    is_once: bool
    command: str


class SourceDirective(Directive):
    path: str
    targets: list[str] = []


class UnknownDirective(Directive):
    content: str


class HyprlandConfig(BaseModel):
    variables: dict[str, str] = {}
    monitors: list[MonitorDirective] = []
    binds: list[BindDirective] = []
    execs: list[ExecDirective] = []
    sources: list[SourceDirective] = []
    unknowns: list[UnknownDirective] = []
    raw_lines: list[str] = []
    settings: list[Directive] = []
    root: str = ""
    files: dict[str, tuple[str, str]] = {}
    graph: dict[str, list[str]] = {}
    effective: dict[str, str] = {}
    locations: dict[str, str] = {}
    inactive: list[tuple[str, int, str]] = []
    source_text: dict[str, str] = {}
    schema_version: str = ""
    schema_reference: str = ""
    options: dict = {}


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
