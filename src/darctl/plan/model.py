"""Deployment plan: what `apply` may change on one participant.

A plan is built for one participant and one synchronizer and never changes the
participant itself. Its actions are split into groups, and `apply` runs a group only
when the operator approves that group by name. Unvetting has a group of its own
because it can break workflows that already use a package.

`topology_serial` is the serial of the participant's last vetting topology
transaction when the plan was built. `apply` passes it to the participant as the
expected serial, so a plan built against an older vetting state is rejected
instead of being applied on top of changes the operator has not seen.
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import Any

from ..model import PackageRef

PLAN_FORMAT = "darctl.plan/1"


class Group(str, Enum):
    UPLOAD = "upload"
    VET = "vet"
    UNVET = "unvet"


@dataclass(frozen=True)
class ParticipantSnapshot:
    url: str
    participant_id: str
    synchronizer_id: str
    topology_serial: int | None  # None: no vetting state on this synchronizer yet

    def to_json(self) -> dict[str, Any]:
        return {"url": self.url, "participant_id": self.participant_id,
                "synchronizer_id": self.synchronizer_id, "topology_serial": self.topology_serial}

    @classmethod
    def from_json(cls, d: dict[str, Any]) -> ParticipantSnapshot:
        return cls(d["url"], d["participant_id"], d["synchronizer_id"], d["topology_serial"])


@dataclass(frozen=True)
class Upload:
    dar_path: str
    dar_sha256: str
    main_package: PackageRef
    new_packages: tuple[PackageRef, ...]  # packages of the DAR not yet on the participant

    def to_json(self) -> dict[str, Any]:
        return {"dar_path": self.dar_path, "dar_sha256": self.dar_sha256,
                "main_package": self.main_package.to_json(),
                "new_packages": [p.to_json() for p in self.new_packages]}

    @classmethod
    def from_json(cls, d: dict[str, Any]) -> Upload:
        return cls(d["dar_path"], d["dar_sha256"], _ref(d["main_package"]),
                   tuple(_ref(p) for p in d["new_packages"]))


@dataclass(frozen=True)
class Vet:
    package: PackageRef
    valid_from: str | None = None

    def to_json(self) -> dict[str, Any]:
        return {**self.package.to_json(), "valid_from": self.valid_from}

    @classmethod
    def from_json(cls, d: dict[str, Any]) -> Vet:
        return cls(_ref(d), d.get("valid_from"))


@dataclass
class Plan:
    participant: ParticipantSnapshot
    source: dict[str, Any]
    created_at: str
    upload: list[Upload] = field(default_factory=list)
    vet: list[Vet] = field(default_factory=list)
    unvet: list[PackageRef] = field(default_factory=list)

    def groups(self) -> dict[Group, list]:
        return {Group.UPLOAD: self.upload, Group.VET: self.vet, Group.UNVET: self.unvet}

    def is_empty(self) -> bool:
        return not (self.upload or self.vet or self.unvet)

    def to_json(self) -> dict[str, Any]:
        return {
            "format": PLAN_FORMAT,
            "created_at": self.created_at,
            "participant": self.participant.to_json(),
            "source": self.source,
            "groups": {
                Group.UPLOAD.value: [u.to_json() for u in self.upload],
                Group.VET.value: [v.to_json() for v in self.vet],
                Group.UNVET.value: [p.to_json() for p in self.unvet],
            },
        }

    @classmethod
    def from_json(cls, d: dict[str, Any]) -> Plan:
        if d.get("format") != PLAN_FORMAT:
            raise ValueError(f"unsupported plan format {d.get('format')!r}, expected {PLAN_FORMAT!r}")
        g = d["groups"]
        return cls(
            participant=ParticipantSnapshot.from_json(d["participant"]),
            source=d["source"],
            created_at=d["created_at"],
            upload=[Upload.from_json(u) for u in g.get(Group.UPLOAD.value, [])],
            vet=[Vet.from_json(v) for v in g.get(Group.VET.value, [])],
            unvet=[_ref(p) for p in g.get(Group.UNVET.value, [])],
        )

    def save(self, path: str | Path) -> None:
        Path(path).write_text(json.dumps(self.to_json(), indent=2) + "\n")

    @classmethod
    def load(cls, path: str | Path) -> Plan:
        return cls.from_json(json.loads(Path(path).read_text()))


def _ref(d: dict[str, Any]) -> PackageRef:
    return PackageRef(d["package_id"], d.get("package_name"), d.get("package_version"))
