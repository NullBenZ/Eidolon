from dataclasses import dataclass, field
from enum import Enum


class Label(str, Enum):
    """
    Certainty of the finding.
    """

    VERIFIED = "VERIFIED"  # proved by a real check
    LIKELY = "LIKELY"  # reasonable inference
    UNKNOWN = "UNKNOWN"  # no rule or not enough data


class Severity(str, Enum):
    """
    Severity is separate from certainty.
    """

    INFO = "INFO"
    WARNING = "WARNING"
    ERROR = "ERROR"


@dataclass(slots=True)
class Finding:
    """
    A single issue or consequence found by an analyzer rule.
    """

    rule_id: str
    title: str
    label: Label
    severity: Severity
    evidence: str
    recommendation: str
    source: str
    line_number: int | None = None
    ordinal: int | None = None


@dataclass
class Report:
    """
    The full analysis report for a file modification.
    """

    file_path: str
    findings: list[Finding] = field(default_factory=list)
    ai_explanation: str | None = None
