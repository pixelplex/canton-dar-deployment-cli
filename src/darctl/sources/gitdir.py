"""A package directory in an App Provider's Git repository (CIP-168 layout).

    apps/<app>/packages/<package_name>-<package_version>_<package_id>/
        package.dar  metadata.json  metadata.json.sig  audit-reports.json  build-config.json

The directory may also be checked on its own, outside a full repository; the
application name and repository root are then unknown.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

DAR = "package.dar"
METADATA = "metadata.json"
AUDIT_REPORTS = "audit-reports.json"
BUILD_CONFIG = "build-config.json"
SIG_SUFFIX = ".sig"

_DIR_NAME = re.compile(r"(?P<name>.+)-(?P<version>[^-_]+)_(?P<package_id>[0-9a-f]{64})")
MAX_JSON_BYTES = 4 * 1024 * 1024


class SourceError(ValueError):
    pass


@dataclass(frozen=True)
class DirName:
    package_name: str
    package_version: str
    package_id: str


@dataclass(frozen=True)
class PackageDir:
    path: Path

    @classmethod
    def open(cls, path: str | Path) -> PackageDir:
        p = Path(path)
        if not p.is_dir():
            raise SourceError(f"{p}: not a directory")
        return cls(p)

    @property
    def location(self) -> str:
        return str(self.path)

    @property
    def app_name(self) -> str | None:
        """`<app>` when the directory sits at apps/<app>/packages/<dir>/."""
        parts = self.path.resolve().parts
        if len(parts) >= 4 and parts[-2] == "packages" and parts[-4] == "apps":
            return parts[-3]
        return None

    def dir_name(self) -> DirName | None:
        m = _DIR_NAME.fullmatch(self.path.resolve().name)
        return DirName(m["name"], m["version"], m["package_id"]) if m else None

    def has(self, name: str) -> bool:
        return (self.path / name).is_file()

    def file(self, name: str) -> Path:
        return self.path / name

    def read_bytes(self, name: str) -> bytes:
        return (self.path / name).read_bytes()

    def read_json(self, name: str) -> Any:
        f = self.path / name
        if f.stat().st_size > MAX_JSON_BYTES:
            raise SourceError(f"{f}: larger than {MAX_JSON_BYTES} bytes")
        try:
            return json.loads(f.read_bytes())
        except (json.JSONDecodeError, UnicodeDecodeError) as e:
            raise SourceError(f"{f}: not valid JSON: {e}") from None
