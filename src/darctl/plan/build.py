"""Builds a plan for one validated package and one participant. Read-only.

Upload group: the DAR, when any of its packages is not on the participant yet.
Vet group: every package of the DAR that is not vetted on the participant, the
standard library included. Canton (3.8) accepts vetting a package whose dependencies
are not vetted, so the tooling keeps the vetted set closed itself: a package and all
packages it brings along are vetted in the same request.
"""
from __future__ import annotations

from datetime import datetime, timezone

from ..dar import Dar, is_stdlib
from ..model import PackageRef, Report, Status
from ..participant.base import ParticipantReader
from .model import ParticipantSnapshot, Plan, Upload, Vet


class PlanRefused(RuntimeError):
    pass


def build_plan(report: Report, dar: Dar, reader: ParticipantReader, synchronizer_id: str | None = None,
               allow_review: bool = False) -> Plan:
    if report.status in (Status.FAIL, Status.UNSUPPORTED):
        raise PlanRefused(f"validation result is {report.status.value}; no plan is built for this package")
    if report.status is Status.MANUAL_REVIEW and not allow_review:
        pending = ", ".join(r.check for r in report.results if r.status is Status.MANUAL_REVIEW)
        raise PlanRefused(f"checks need manual review ({pending}); resolve them or pass --allow-review")

    uploaded = reader.list_packages()
    state = reader.vetting_state(synchronizer_id)

    def ref(p) -> PackageRef:
        return PackageRef(p.package_id, p.name, p.version)

    # main package first, then dependencies, then the standard library
    ordered = [dar.main] + dar.dependencies() + dar.stdlib()
    new = tuple(ref(p) for p in ordered if p.package_id not in uploaded)
    upload = [Upload(dar.path, dar.sha256, ref(dar.main), new)] if new else []
    vet = [Vet(ref(p)) for p in ordered if p.package_id not in state.packages]

    return Plan(
        participant=ParticipantSnapshot(reader.url, state.participant_id, state.synchronizer_id, state.serial),
        source={
            **report.subject,
            "validation": report.status.value,
            "review": [r.to_json() for r in report.results if r.status is Status.MANUAL_REVIEW],
            "stdlib_packages": sum(is_stdlib(p) for p in dar.packages.values()),
        },
        created_at=datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
        upload=upload,
        vet=vet,
    )
