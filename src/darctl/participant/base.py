"""What the tooling needs from a participant, independent of the transport.

Two roles with different rights. `ParticipantReader` needs only read access and is
used by `plan` and `status`. `ParticipantAdmin` uploads and changes vetting and is
used only by `apply`, so CI that builds plans never holds a token with write rights.

The JSON Ledger API implementation lives in `json_api`. A gRPC implementation can be
added next to it without changing the code that uses these interfaces.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Protocol

from ..model import PackageRef


@dataclass(frozen=True)
class VettedPackage:
    package: PackageRef
    valid_from: str | None = None
    valid_until: str | None = None


@dataclass(frozen=True)
class VettingState:
    participant_id: str
    synchronizer_id: str
    serial: int | None  # None: no vetting topology transaction yet
    packages: dict[str, VettedPackage] = field(default_factory=dict)  # by package ID


@dataclass(frozen=True)
class VettingChange:
    """One operation of a vetting update. Operations are applied in order."""
    operation: str  # "vet" or "unvet"
    packages: tuple[PackageRef, ...]
    valid_from: str | None = None


@dataclass(frozen=True)
class VettingUpdate:
    before: VettingState
    after: VettingState


class ParticipantReader(Protocol):
    url: str

    def version(self) -> str: ...

    def participant_id(self) -> str: ...

    def list_packages(self) -> set[str]: ...

    def vetting_state(self, synchronizer_id: str | None = None) -> VettingState: ...


class ParticipantAdmin(ParticipantReader, Protocol):
    def upload_dar(self, dar: bytes, synchronizer_id: str | None = None) -> None:
        """Uploads a DAR without vetting any of its packages."""
        ...

    def update_vetting(self, changes: list[VettingChange], *, synchronizer_id: str,
                       expected_serial: int | None, dry_run: bool) -> VettingUpdate: ...
