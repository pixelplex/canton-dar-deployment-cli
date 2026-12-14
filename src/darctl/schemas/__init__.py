"""JSON Schemas of the CIP-168 file formats, by major schema version.

`cip168_v1/` is copied unchanged from the CIP (canton-foundation/cips PR #168,
`cip-semyonprotas-app-metadata/schemas/`). A new major version gets a directory
of its own; documents keep validating against the version they declare.
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from functools import cache
from importlib import resources
from typing import Any

from jsonschema import Draft7Validator

KINDS = ("metadata", "build-config", "audit-reports", "audit-report", "auditor-index", "vetting-state", "keys")
SUPPORTED_MAJORS = {"1": "cip168_v1"}


class UnsupportedSchema(ValueError):
    pass


@dataclass(frozen=True)
class SchemaErrors:
    version: str
    errors: list[str]

    @property
    def ok(self) -> bool:
        return not self.errors


@cache
def _validator(kind: str, major: str) -> Draft7Validator:
    folder = SUPPORTED_MAJORS[major]
    schema = json.loads(resources.files(__package__).joinpath(folder, f"{kind}.schema.json").read_text())
    return Draft7Validator(schema, format_checker=Draft7Validator.FORMAT_CHECKER)


def validate(kind: str, doc: Any) -> SchemaErrors:
    """Validates `doc` against the schema of its declared major version.

    Raises `UnsupportedSchema` when the document declares a version this tooling
    does not know, so that callers report it as unsupported rather than invalid.
    """
    if kind not in KINDS:
        raise ValueError(f"unknown document kind {kind!r}")
    version = doc.get("schema_version") if isinstance(doc, dict) else None
    if not isinstance(version, str) or "." not in version:
        return SchemaErrors(str(version), ["schema_version is missing or not of the form MAJOR.MINOR"])
    major = version.split(".", 1)[0]
    if major not in SUPPORTED_MAJORS:
        raise UnsupportedSchema(f"{kind} schema_version {version} is not supported "
                                f"(supported major versions: {', '.join(sorted(SUPPORTED_MAJORS))})")
    errors = sorted(_validator(kind, major).iter_errors(doc), key=lambda e: list(e.absolute_path))
    return SchemaErrors(version, [_describe(e) for e in errors])


def _describe(error) -> str:
    where = "/".join(str(p) for p in error.absolute_path) or "(root)"
    return f"{where}: {error.message}"
