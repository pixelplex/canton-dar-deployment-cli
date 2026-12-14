"""In-memory participant implementing the reader and admin interfaces.

Behaves like Canton 3.8 where it matters for the tooling: uploads never vet,
vetting does not check dependencies, unknown package IDs reject the whole request,
and a wrong expected serial is rejected with TOPOLOGY_SERIAL_MISMATCH.
"""
from __future__ import annotations

import io
import zipfile

from darctl.lf.archive import read_archive
from darctl.model import PackageRef
from darctl.participant.base import VettedPackage, VettingChange, VettingState, VettingUpdate
from darctl.participant.http import ParticipantError

PID = "participant1::1220aaaa"
SYNC = "synchronizer1::1220bbbb"


class FakeParticipant:
    def __init__(self, url: str = "http://fake:7575"):
        self.url = url
        self.packages: dict[str, PackageRef] = {}
        self.vetted: dict[str, VettedPackage] = {}
        self.serial: int | None = None
        self.calls: list[str] = []

    def version(self) -> str:
        return "3.8.0-fake"

    def participant_id(self) -> str:
        return PID

    def list_packages(self) -> set[str]:
        return set(self.packages)

    def vetting_state(self, synchronizer_id: str | None = None) -> VettingState:
        return VettingState(PID, SYNC, self.serial, dict(self.vetted))

    def upload_dar(self, dar: bytes, synchronizer_id: str | None = None) -> None:
        self.calls.append("upload")
        with zipfile.ZipFile(io.BytesIO(dar)) as z:
            for n in z.namelist():
                if n.endswith(".dalf"):
                    p = read_archive(z.read(n))
                    self.packages[p.package_id] = PackageRef(p.package_id, p.name, p.version)

    def update_vetting(self, changes: list[VettingChange], *, synchronizer_id: str, expected_serial: int | None,
                       dry_run: bool) -> VettingUpdate:
        self.calls.append("vet-dry-run" if dry_run else "vet")
        if expected_serial != self.serial:
            raise ParticipantError("serial mismatch", 400, "TOPOLOGY_SERIAL_MISMATCH")
        before = self.vetting_state()
        after = dict(self.vetted)
        for c in changes:
            for p in c.packages:
                if p.package_id not in self.packages:
                    raise ParticipantError("unresolved", 400, "UNRESOLVED_VETTING_REFERENCE")
                if c.operation == "vet":
                    after[p.package_id] = VettedPackage(self.packages[p.package_id], c.valid_from)
                else:
                    after.pop(p.package_id, None)
        new_serial = (self.serial or 0) + 1
        if not dry_run:
            self.vetted, self.serial = after, new_serial
        return VettingUpdate(before, VettingState(PID, SYNC, new_serial, after))

    def bump(self) -> None:
        """Someone else changed the vetting state."""
        self.serial = (self.serial or 0) + 1
