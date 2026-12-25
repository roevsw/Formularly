"""Small error/warning carrier shared by the validators and the CLI."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Dict, Iterable, List


@dataclass(frozen=True)
class Issue:
    code: str
    message: str
    path: str = ""
    severity: str = "error"

    def to_dict(self) -> Dict[str, str]:
        out = {"code": self.code, "message": self.message, "severity": self.severity}
        if self.path:
            out["path"] = self.path
        return out

    def __str__(self) -> str:
        where = f" [{self.path}]" if self.path else ""
        return f"{self.severity}: {self.code}{where}: {self.message}"


class ValidationReport:
    """Ordered collection of issues; ``ok`` is true when no error was added."""

    def __init__(self) -> None:
        self.errors: List[Issue] = []
        self.warnings: List[Issue] = []
        self.info: List[Issue] = []

    # -- collection --------------------------------------------------------
    def error(self, code: str, message: str, path: str = "") -> Issue:
        issue = Issue(code=code, message=message, path=path, severity="error")
        self.errors.append(issue)
        return issue

    def warn(self, code: str, message: str, path: str = "") -> Issue:
        issue = Issue(code=code, message=message, path=path, severity="warning")
        self.warnings.append(issue)
        return issue

    def note(self, code: str, message: str, path: str = "") -> Issue:
        issue = Issue(code=code, message=message, path=path, severity="info")
        self.info.append(issue)
        return issue

    def add(self, issue: Issue) -> None:
        if issue.severity == "error":
            self.errors.append(issue)
        elif issue.severity == "warning":
            self.warnings.append(issue)
        else:
            self.info.append(issue)

    def extend(self, other: "ValidationReport") -> None:
        self.errors.extend(other.errors)
        self.warnings.extend(other.warnings)
        self.info.extend(other.info)

    # -- queries -----------------------------------------------------------
    @property
    def ok(self) -> bool:
        return not self.errors

    def codes(self) -> List[str]:
        return [i.code for i in self.errors]

    def warning_codes(self) -> List[str]:
        return [i.code for i in self.warnings]

    def has(self, code: str) -> bool:
        return any(i.code == code for i in self.errors + self.warnings + self.info)

    def raise_for_errors(self) -> None:
        if self.errors:
            first = self.errors[0]
            raise ValueError(f"{first.code}: {first.message}")

    def to_dict(self) -> Dict[str, Any]:
        return {
            "ok": self.ok,
            "errors": [i.to_dict() for i in self.errors],
            "warnings": [i.to_dict() for i in self.warnings],
            "info": [i.to_dict() for i in self.info],
        }

    def format_text(self, *, include_warnings: bool = True) -> str:
        lines: List[str] = []
        for issue in self.errors:
            lines.append(str(issue))
        if include_warnings:
            for issue in self.warnings:
                lines.append(str(issue))
        if not lines:
            lines.append("ok")
        return "\n".join(lines)


def merge_issues(*reports: Iterable[Issue]) -> ValidationReport:
    out = ValidationReport()
    for report in reports:
        for issue in report:
            out.add(issue)
    return out
