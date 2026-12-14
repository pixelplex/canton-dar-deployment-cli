"""Daml-LF archive (`.dalf`) header: package ID, LF version, name, version, imports.

Field numbers follow `daml_lf.proto` and `daml_lf2.proto` of the Daml SDK
(com/digitalasset/daml/lf/archive):

    Archive        { hash_function = 1; payload = 3; hash = 4; }
    ArchivePayload { minor = 3; patch = 5; daml_lf_1 = 2; daml_lf_2 = 4; }
    Package        { interned_strings = 2; metadata = 4;
                     no_imported_packages_reason = 8; package_imports = 9; }
    PackageMetadata  { name_interned_str = 1; version_interned_str = 2; upgraded_package_id = 3; }
    UpgradedPackageId { upgraded_package_id_interned_str = 1; }
    PackageImports { imported_packages = 1; }

The package ID is the SHA-256 of the payload bytes. It is always recomputed and
compared with the ID stored in the archive.
"""
from __future__ import annotations

import hashlib
from dataclasses import dataclass

from .wire import LEN, VARINT, WireError, fields, text

# Daml-LF 2.x minor versions this tooling has been tested with. Anything else is
# reported as unsupported, never as a pass.
SUPPORTED_LF_VERSIONS = frozenset({"2.1", "2.2", "2.3"})

_SHA256 = 0


class LfError(ValueError):
    """The archive is malformed or its hash does not match."""


class UnsupportedLf(LfError):
    """The archive is well formed but uses a Daml-LF version this tooling does not know."""


@dataclass(frozen=True)
class LfPackage:
    package_id: str
    lf_version: str
    name: str
    version: str
    upgrades: str | None  # package ID of the package this one upgrades, if declared
    imports: tuple[str, ...] | None  # None when the archive does not carry an import table

    @property
    def supported(self) -> bool:
        return self.lf_version in SUPPORTED_LF_VERSIONS


def read_archive(data: bytes) -> LfPackage:
    try:
        return _read_archive(data)
    except WireError as e:
        raise LfError(f"malformed Daml-LF archive: {e}") from None


def _read_archive(data: bytes) -> LfPackage:
    hash_function, payload, stored_hash = _SHA256, None, None
    for num, wt, value in fields(data):
        if num == 1 and wt == VARINT:
            hash_function = value
        elif num == 3 and wt == LEN:
            payload = value
        elif num == 4 and wt == LEN:
            stored_hash = text(value)
    if payload is None or stored_hash is None:
        raise LfError("not a Daml-LF archive: payload or hash missing")
    if hash_function != _SHA256:
        raise UnsupportedLf(f"unknown archive hash function {hash_function}")
    package_id = hashlib.sha256(payload).hexdigest()
    if package_id != stored_hash:
        raise LfError(f"archive hash mismatch: stored {stored_hash}, payload hashes to {package_id}")

    minor, major, body = None, None, None
    for num, wt, value in fields(payload):
        if num == 3 and wt == LEN:
            minor = text(value)
        elif num == 2 and wt == LEN:
            major, body = "1", value
        elif num == 4 and wt == LEN:
            major, body = "2", value
    if major is None or minor is None:
        raise LfError(f"package {package_id}: payload has no Daml-LF version")
    lf_version = f"{major}.{minor}"
    if major != "2":
        raise UnsupportedLf(f"package {package_id}: Daml-LF {lf_version} is not supported")
    return _read_package(package_id, lf_version, body)


def _read_package(package_id: str, lf_version: str, body: memoryview) -> LfPackage:
    strings: list[memoryview] = []  # decoded only when used
    metadata = None
    imports: tuple[str, ...] | None = None
    for num, wt, value in fields(body):
        if num == 2 and wt == LEN:
            strings.append(value)
        elif num == 4 and wt == LEN:
            metadata = value
        elif num == 9 and wt == LEN:
            imports = tuple(text(v) for n, w, v in fields(value) if n == 1 and w == LEN)
    if metadata is None:
        raise LfError(f"package {package_id}: no package metadata")

    name_i = version_i = upgrades_i = None
    for num, wt, value in fields(metadata):
        if num == 1 and wt == VARINT:
            name_i = value
        elif num == 2 and wt == VARINT:
            version_i = value
        elif num == 3 and wt == LEN:
            upgrades_i = next((v for n, w, v in fields(value) if n == 1 and w == VARINT), None)

    def interned(i: int | None, what: str) -> str:
        if i is None:
            i = 0  # proto3 default
        if not 0 <= i < len(strings):
            raise LfError(f"package {package_id}: {what} refers to interned string {i} of {len(strings)}")
        return text(strings[i])

    return LfPackage(
        package_id=package_id,
        lf_version=lf_version,
        name=interned(name_i, "name"),
        version=interned(version_i, "version"),
        upgrades=interned(upgrades_i, "upgraded package") if upgrades_i is not None else None,
        imports=imports,
    )
