"""Applies the approved groups of a plan.

Upload: the DAR file must still have the SHA-256 recorded in the plan; it is
uploaded without vetting. Vet: every package to vet must already be on the
participant; the request is first sent as a dry run, the operator confirms the
resulting change, and it is then sent with the topology serial recorded in the plan,
so the participant rejects it if its vetting state changed after the plan was built.
"""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

from ..participant.base import ParticipantAdmin, VettingChange, VettingUpdate
from ..participant.http import ParticipantError
from .model import Group, Plan

RESULT_FORMAT = "darctl.apply/1"


class ApplyError(RuntimeError):
    pass


@dataclass
class ApplyResult:
    plan_path: str
    participant_id: str
    synchronizer_id: str
    applied: list[str] = field(default_factory=list)
    skipped: list[str] = field(default_factory=list)
    uploaded: list[str] = field(default_factory=list)  # main package IDs of uploaded DARs
    vetted: list[str] = field(default_factory=list)
    topology_serial: int | None = None

    def to_json(self) -> dict[str, Any]:
        return {"applied_at": datetime.now(timezone.utc).replace(microsecond=0).isoformat(), **self.__dict__}


Confirm = Callable[[str], bool]


def apply_plan(plan: Plan, plan_path: str, approved: set[Group], admin: ParticipantAdmin,
               confirm: Confirm) -> ApplyResult:
    snap = plan.participant
    if admin.url.rstrip("/") != snap.url.rstrip("/"):
        raise ApplyError(f"plan was built for {snap.url}, not {admin.url}")
    pid = admin.participant_id()
    if pid != snap.participant_id:
        raise ApplyError(f"plan was built for participant {snap.participant_id}, this is {pid}")

    result = ApplyResult(plan_path, snap.participant_id, snap.synchronizer_id, topology_serial=snap.topology_serial)
    for group, actions in plan.groups().items():
        if group not in approved:
            if actions:
                result.skipped.append(group.value)
            continue
        if not actions:
            result.skipped.append(group.value)
            continue
        if group is Group.UPLOAD:
            _upload(plan, plan_path, admin, result)
        elif group is Group.VET:
            _vet(plan, admin, confirm, result)
        else:
            raise ApplyError(f"group {group.value} is not supported yet")
        result.applied.append(group.value)
    return result


def _upload(plan: Plan, plan_path: str, admin: ParticipantAdmin, result: ApplyResult) -> None:
    for up in plan.upload:
        path = Path(up.dar_path)
        if not path.is_absolute():
            path = Path(plan_path).parent / path
        data = path.read_bytes()
        actual = hashlib.sha256(data).hexdigest()
        if actual != up.dar_sha256:
            raise ApplyError(f"{path} changed since the plan was built: sha256 {actual}, plan has {up.dar_sha256}")
        admin.upload_dar(data, plan.participant.synchronizer_id)
        result.uploaded.append(up.main_package.package_id)


def _vet(plan: Plan, admin: ParticipantAdmin, confirm: Confirm, result: ApplyResult) -> None:
    snap = plan.participant
    missing = [v.package for v in plan.vet if v.package.package_id not in admin.list_packages()]
    if missing:
        raise ApplyError(f"{len(missing)} packages to vet are not on the participant (first: "
                         f"{missing[0].label()}); apply the upload group first")
    by_valid_from: dict[str | None, list] = {}
    for v in plan.vet:
        by_valid_from.setdefault(v.valid_from, []).append(v.package)
    changes = [VettingChange("vet", tuple(pkgs), vf) for vf, pkgs in by_valid_from.items()]

    def send(dry_run: bool) -> VettingUpdate:
        try:
            return admin.update_vetting(changes, synchronizer_id=snap.synchronizer_id,
                                        expected_serial=snap.topology_serial, dry_run=dry_run)
        except ParticipantError as e:
            if e.code == "TOPOLOGY_SERIAL_MISMATCH":
                raise ApplyError("the participant's vetting state changed after the plan was built "
                                 f"(serial in plan: {snap.topology_serial}); build a new plan") from None
            raise

    preview = send(dry_run=True)
    added = [p for i, p in preview.after.packages.items() if i not in preview.before.packages]
    removed = [p for i, p in preview.before.packages.items() if i not in preview.after.packages]
    if removed:
        raise ApplyError(f"dry run would unvet {len(removed)} packages; refusing")
    lines = [f"vet {len(added)} packages on {snap.participant_id} / {snap.synchronizer_id} "
             f"(topology serial {preview.before.serial} -> {preview.after.serial}):"]
    lines += [f"  + {p.package.label()}" for p in added]
    if not confirm("\n".join(lines)):
        raise ApplyError("vetting not confirmed")
    done = send(dry_run=False)
    result.vetted = [p.package_id for p in (v.package for v in plan.vet)]
    result.topology_serial = done.after.serial


def save_result(result: ApplyResult, plan_path: str) -> Path:
    """Appends this run to `<plan>.applied.json`, the record of what was applied from the plan."""
    out = Path(plan_path).with_suffix(".applied.json")
    doc: dict[str, Any] = {"format": RESULT_FORMAT, "plan": str(plan_path), "runs": []}
    if out.exists():
        existing = json.loads(out.read_text())
        if existing.get("format") == RESULT_FORMAT:
            doc = existing
    doc["runs"].append(result.to_json())
    out.write_text(json.dumps(doc, indent=2) + "\n")
    return out
