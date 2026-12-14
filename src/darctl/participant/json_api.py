"""Participant access over the JSON Ledger API v2 (checked against Canton 3.8).

    GET  /v2/version                      participant version
    GET  /v2/parties/participant-id       own participant ID
    GET  /v2/state/connected-synchronizers
    GET  /v2/packages                     uploaded package IDs
    POST /v2/package-vetting/list         vetting state, filtered to this participant
    POST /v2/dars?vetAllPackages=false    upload without vetting
    POST /v2/package-vetting/update       vet / unvet, with dryRun and expectedTopologySerial

The JSON API gateway has a request timeout of about 20 seconds, which a large DAR
upload can exceed; a gRPC implementation of the same interfaces is the way around it.
"""
from __future__ import annotations

from typing import Any

from ..model import PackageRef
from .base import VettedPackage, VettingChange, VettingState, VettingUpdate
from .http import ParticipantError, request


class JsonLedgerApi:
    def __init__(self, url: str, token: str | None = None, timeout: float = 60):
        self.url = url.rstrip("/")
        self.token = token
        self.timeout = timeout
        self._participant_id: str | None = None

    # -- reader ---------------------------------------------------------------------

    def version(self) -> str:
        return self._get("/v2/version").get("version", "unknown")

    def participant_id(self) -> str:
        if self._participant_id is None:
            self._participant_id = self._get("/v2/parties/participant-id")["participantId"]
        return self._participant_id

    def synchronizers(self) -> list[str]:
        doc = self._get("/v2/state/connected-synchronizers")
        return sorted({s["synchronizerId"] for s in doc.get("connectedSynchronizers", [])})

    def resolve_synchronizer(self, synchronizer_id: str | None) -> str:
        connected = self.synchronizers()
        if synchronizer_id:
            if synchronizer_id not in connected:
                raise ParticipantError(f"participant is not connected to synchronizer {synchronizer_id}")
            return synchronizer_id
        if len(connected) == 1:
            return connected[0]
        if not connected:
            raise ParticipantError("participant is not connected to any synchronizer")
        raise ParticipantError("participant is connected to several synchronizers; pass --synchronizer: "
                               + ", ".join(connected))

    def list_packages(self) -> set[str]:
        return set(self._get("/v2/packages").get("packageIds", []))

    def vetting_state(self, synchronizer_id: str | None = None) -> VettingState:
        sync = self.resolve_synchronizer(synchronizer_id)
        pid = self.participant_id()
        body: dict[str, Any] = {"topologyStateFilter": {"participantIds": [pid], "synchronizerIds": [sync]}}
        entries = []
        while True:
            doc = self._post("/v2/package-vetting/list", body)
            entries += [e for e in doc.get("vettedPackages", [])
                        if e["participantId"] == pid and e["synchronizerId"] == sync]
            token = doc.get("nextPageToken")
            if not token:
                break
            body["pageToken"] = token
        if not entries:
            return VettingState(pid, sync, None, {})
        if len(entries) > 1:
            raise ParticipantError(f"expected one vetting state for {pid} on {sync}, got {len(entries)}")
        return _state(entries[0])

    # -- admin ----------------------------------------------------------------------

    def upload_dar(self, dar: bytes, synchronizer_id: str | None = None) -> None:
        request("POST", f"{self.url}/v2/dars", token=self.token, data=dar, content_type="application/octet-stream",
                query={"vetAllPackages": False, "synchronizerId": synchronizer_id}, timeout=max(self.timeout, 120))

    def update_vetting(self, changes: list[VettingChange], *, synchronizer_id: str, expected_serial: int | None,
                       dry_run: bool) -> VettingUpdate:
        body = {
            "changes": [_change(c) for c in changes],
            "dryRun": dry_run,
            "synchronizerId": synchronizer_id,
            "expectedTopologySerial": {"serial": {"Prior": {"value": expected_serial}}
                                       if expected_serial is not None else {"NoPrior": {}}},
        }
        doc = self._post("/v2/package-vetting/update", body)
        pid = self.participant_id()
        before = _state(doc["pastVettedPackages"]) if doc.get("pastVettedPackages") \
            else VettingState(pid, synchronizer_id, None, {})
        return VettingUpdate(before, _state(doc["newVettedPackages"]))

    # -- transport ------------------------------------------------------------------

    def _get(self, path: str) -> Any:
        return request("GET", f"{self.url}{path}", token=self.token, timeout=self.timeout)

    def _post(self, path: str, body: Any) -> Any:
        return request("POST", f"{self.url}{path}", token=self.token, json_body=body, timeout=self.timeout)


def _state(entry: dict[str, Any]) -> VettingState:
    packages = {}
    for p in entry.get("packages", []):
        ref = PackageRef(p["packageId"], p.get("packageName"), p.get("packageVersion"))
        packages[ref.package_id] = VettedPackage(ref, p.get("validFromInclusive"), p.get("validUntilExclusive"))
    return VettingState(entry["participantId"], entry["synchronizerId"], entry.get("topologySerial"), packages)


def _change(c: VettingChange) -> dict[str, Any]:
    refs = [{"packageId": p.package_id} for p in c.packages]
    if c.operation == "vet":
        value: dict[str, Any] = {"packages": refs}
        if c.valid_from:
            value["newValidFromInclusive"] = c.valid_from
        return {"operation": {"Vet": {"value": value}}}
    if c.operation == "unvet":
        return {"operation": {"Unvet": {"value": {"packages": refs}}}}
    raise ValueError(f"unknown vetting operation {c.operation!r}")
