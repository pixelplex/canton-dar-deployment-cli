"""Builders for test inputs: protobuf fields, Daml-LF archives and modified DARs."""
from __future__ import annotations

import hashlib
import io
import zipfile
from pathlib import Path

FIXTURES = Path(__file__).parent / "fixtures"
LIB_DAR = FIXTURES / "dars" / "example-lib-1.0.0.dar"
APP_DAR = FIXTURES / "dars" / "example-app-1.0.0.dar"


def varint(n: int) -> bytes:
    out = bytearray()
    while True:
        b = n & 0x7F
        n >>= 7
        out.append(b | (0x80 if n else 0))
        if not n:
            return bytes(out)


def field_varint(num: int, value: int) -> bytes:
    return varint(num << 3) + varint(value)


def field_bytes(num: int, value: bytes | str) -> bytes:
    if isinstance(value, str):
        value = value.encode()
    return varint(num << 3 | 2) + varint(len(value)) + value


def lf2_archive(name: str, version: str, minor: str = "3", imports: list[str] | None = None,
                hash_override: str | None = None, major_field: int = 4) -> bytes:
    """A Daml-LF archive with no modules, enough for header-level tests."""
    strings = [name, version]
    package = b"".join(field_bytes(2, s) for s in strings)
    package += field_bytes(4, field_varint(1, 0) + field_varint(2, 1))
    if imports is not None:
        package += field_bytes(9, b"".join(field_bytes(1, i) for i in imports))
    payload = field_bytes(3, minor) + field_bytes(major_field, package)
    pid = hashlib.sha256(payload).hexdigest()
    return field_varint(1, 0) + field_bytes(3, payload) + field_bytes(4, hash_override or pid)


def rewrite_dar(src: Path, dst: Path, replace: dict[str, bytes | None] | None = None,
                add: dict[str, bytes] | None = None) -> Path:
    """Copies a DAR, replacing (or with None, dropping) entries by name."""
    replace = replace or {}
    with zipfile.ZipFile(src) as zin, zipfile.ZipFile(dst, "w") as zout:
        for info in zin.infolist():
            if info.filename in replace:
                if replace[info.filename] is not None:
                    zout.writestr(info.filename, replace[info.filename])
            else:
                zout.writestr(info, zin.read(info.filename))
        for name, data in (add or {}).items():
            zout.writestr(name, data)
    return dst


def dar_entries(path: Path) -> dict[str, bytes]:
    with zipfile.ZipFile(path) as z:
        return {n: z.read(n) for n in z.namelist()}


def zip_bytes(entries: dict[str, bytes]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for n, d in entries.items():
            z.writestr(n, d)
    return buf.getvalue()
