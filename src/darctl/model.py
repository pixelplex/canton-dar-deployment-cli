"""Check results and validation reports.

Every check ends in one of four outcomes. `unsupported` is never a pass: an unknown
Daml-LF version, construct or schema version stops the pipeline the same way a
failure does, but is reported separately so the operator knows the tool, not the
package, is the limit.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any

REPORT_FORMAT = "darctl.report/1"


class Status(str, Enum):
    PASS = "pass"
    FAIL = "fail"
    MANUAL_REVIEW = "manual_review"
    UNSUPPORTED = "unsupported"


# Higher wins when results are combined.
_SEVERITY = {Status.PASS: 0, Status.MANUAL_REVIEW: 1, Status.UNSUPPORTED: 2, Status.FAIL: 3}


def worst(statuses) -> Status:
    return max(statuses, key=_SEVERITY.__getitem__, default=Status.PASS)


@dataclass(frozen=True)
class PackageRef:
    package_id: str
    name: str | None = None
    version: str | None = None

    def label(self) -> str:
        if self.name:
            return f"{self.name}-{self.version} ({self.package_id[:12]})"
        return self.package_id

    def to_json(self) -> dict[str, Any]:
        return {"package_id": self.package_id, "package_name": self.name, "package_version": self.version}


@dataclass(frozen=True)
class CheckResult:
    check: str
    status: Status
    message: str
    details: dict[str, Any] = field(default_factory=dict)

    def to_json(self) -> dict[str, Any]:
        out: dict[str, Any] = {"check": self.check, "status": self.status.value, "message": self.message}
        if self.details:
            out["details"] = self.details
        return out


@dataclass
class Report:
    subject: dict[str, Any]
    results: list[CheckResult] = field(default_factory=list)

    @property
    def status(self) -> Status:
        return worst(r.status for r in self.results)

    def to_json(self) -> dict[str, Any]:
        return {
            "format": REPORT_FORMAT,
            "subject": self.subject,
            "status": self.status.value,
            "results": [r.to_json() for r in self.results],
        }
