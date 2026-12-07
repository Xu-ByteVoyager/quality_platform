"""Core data models for the Quality Platform."""

from dataclasses import dataclass, field, asdict
from typing import Dict, List, Optional


@dataclass
class Issue:
    tool: str
    severity: str  # "error" | "warning" | "info"
    file: str
    line: int = 0
    column: int = 0
    rule_id: str = ""
    message: str = ""
    suggestion: str = ""

    def to_dict(self) -> Dict:
        return asdict(self)


@dataclass
class CheckResult:
    project_name: str
    project_root: str
    profile: str
    checked_files: List[str] = field(default_factory=list)
    issues: List[Issue] = field(default_factory=list)
    skipped_tools: List[str] = field(default_factory=list)
    duration_sec: float = 0.0
    fail_on: str = "error"
    passed: bool = True
    report_html: Optional[str] = None
    report_json: Optional[str] = None

    @property
    def error_count(self) -> int:
        return sum(1 for i in self.issues if i.severity == "error")

    @property
    def warning_count(self) -> int:
        return sum(1 for i in self.issues if i.severity == "warning")

    @property
    def info_count(self) -> int:
        return sum(1 for i in self.issues if i.severity == "info")

    def compute_pass(self) -> bool:
        if self.fail_on == "warning":
            self.passed = (self.error_count == 0 and self.warning_count == 0)
        else:
            self.passed = (self.error_count == 0)
        return self.passed

    def to_dict(self) -> Dict:
        return {
            "project_name": self.project_name,
            "project_root": self.project_root,
            "profile": self.profile,
            "checked_files": self.checked_files,
            "summary": {
                "passed": self.passed,
                "fail_on": self.fail_on,
                "errors": self.error_count,
                "warnings": self.warning_count,
                "infos": self.info_count,
                "duration_sec": round(self.duration_sec, 2),
            },
            "skipped_tools": self.skipped_tools,
            "issues": [i.to_dict() for i in self.issues],
        }
