"""DAR files: the main package, the packages bundled with it, and the standard library.

A DAR is a zip archive. `META-INF/MANIFEST.MF` names the main package's `.dalf` in
`Main-Dalf`; every other `.dalf` is a dependency compiled into the DAR. Package
identity always comes from the archives themselves, never from file names.
"""
from __future__ import annotations

import hashlib
import io
import re
import zipfile
from dataclasses import dataclass, field
from pathlib import Path

from .lf.archive import LfError, LfPackage, read_archive

# Packages of the Daml standard library. CIP-168 leaves them out of `dependencies`
# and vetting states; the tooling vets them when they are missing on a participant
# but never unvets them. In Daml-LF 2.x the library is split into many packages:
# `daml-prim`, `daml-stdlib` and their parts `daml-prim-*`, `daml-stdlib-*` and
# `ghc-stdlib-*` (the latter ship in files named `daml-stdlib-*`).
_STDLIB = re.compile(r"(daml-prim|daml-stdlib)(-.+)?|ghc-stdlib-.+")

# Upper bounds for untrusted input: a DAR is read fully into memory.
MAX_DAR_BYTES = 512 * 1024 * 1024
MAX_ENTRIES = 10_000


def is_stdlib(package: LfPackage) -> bool:
    return bool(_STDLIB.fullmatch(package.name))


class DarError(ValueError):
    pass


@dataclass(frozen=True)
class Dar:
    path: str
    sha256: str
    manifest: dict[str, str]
    main: LfPackage
    packages: dict[str, LfPackage] = field(repr=False)  # every package in the DAR, by ID
    data: bytes = field(repr=False, compare=False)

    @property
    def sdk_version(self) -> str | None:
        return self.manifest.get("Sdk-Version")

    def dependencies(self) -> list[LfPackage]:
        """Packages in the DAR other than the main package and the standard library."""
        return sorted((p for p in self.packages.values() if p.package_id != self.main.package_id and not is_stdlib(p)),
                      key=lambda p: (p.name, p.version, p.package_id))

    def stdlib(self) -> list[LfPackage]:
        return sorted((p for p in self.packages.values() if is_stdlib(p)), key=lambda p: (p.name, p.package_id))

    def missing_imports(self) -> dict[str, list[str]]:
        """Imported package IDs that are not in the DAR, per importing package.
        Only packages that carry an import table are checked."""
        out = {}
        for p in self.packages.values():
            missing = [i for i in (p.imports or ()) if i not in self.packages]
            if missing:
                out[p.package_id] = missing
        return out


def read_dar(path: str | Path) -> Dar:
    path = Path(path)
    if path.stat().st_size > MAX_DAR_BYTES:
        raise DarError(f"{path}: larger than {MAX_DAR_BYTES} bytes")
    data = path.read_bytes()
    try:
        zf = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile:
        raise DarError(f"{path}: not a zip archive") from None
    with zf:
        infos = zf.infolist()
        if len(infos) > MAX_ENTRIES:
            raise DarError(f"{path}: more than {MAX_ENTRIES} entries")
        if sum(i.file_size for i in infos) > MAX_DAR_BYTES:
            raise DarError(f"{path}: uncompressed size larger than {MAX_DAR_BYTES} bytes")
        names = {i.filename for i in infos}
        if "META-INF/MANIFEST.MF" not in names:
            raise DarError(f"{path}: no META-INF/MANIFEST.MF")
        manifest = _parse_manifest(zf.read("META-INF/MANIFEST.MF").decode("utf-8"))
        main_name = manifest.get("Main-Dalf")
        if not main_name or main_name not in names:
            raise DarError(f"{path}: manifest does not name an existing Main-Dalf")

        packages: dict[str, LfPackage] = {}
        main = None
        for name in sorted(n for n in names if n.endswith(".dalf")):
            try:
                pkg = read_archive(zf.read(name))
            except LfError as e:
                raise type(e)(f"{path}: {name}: {e}") from None
            packages[pkg.package_id] = pkg
            if name == main_name:
                main = pkg
    assert main is not None
    return Dar(str(path.resolve()), hashlib.sha256(data).hexdigest(), manifest, main, packages, data)


def _parse_manifest(raw: str) -> dict[str, str]:
    raw = re.sub(r"\r?\n ", "", raw)  # jar manifest line continuations
    out = {}
    for line in raw.splitlines():
        if ": " in line:
            k, v = line.split(": ", 1)
            out[k] = v
    return out
