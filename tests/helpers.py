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


# --- publisher repository fixtures -------------------------------------------------

import json
import shutil
import subprocess


def make_key(directory: Path, name: str = "publisher") -> tuple[Path, str]:
    """Creates an ed25519 key pair; returns (private key path, public key line)."""
    key = directory / name
    subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-C", name, "-f", str(key)], check=True)
    pub = key.with_suffix(".pub").read_text().split()
    return key, f"{pub[0]} {pub[1]}"


def key_file(public_key: str, owner: str = "Example App Provider", role: str = "publisher",
             revoked: dict | None = None) -> dict:
    from darctl.trust.keys import fingerprint
    entry = {"key_id": fingerprint(public_key), "public_key": public_key, "valid_from": "2026-01-01T00:00:00Z"}
    if revoked:
        entry["revoked"] = revoked
    return {"schema_version": "1.0", "owner": {"name": owner, "role": role, "domain": "example.com"},
            "keys": [entry], "extensions": {}}


def metadata_for(dar_path: Path, key_id: str) -> dict:
    from darctl.dar import read_dar
    dar = read_dar(dar_path)
    return {
        "schema_version": "1.0",
        "package_name": dar.main.name,
        "package_version": dar.main.version,
        "package_id": dar.main.package_id,
        "dar_sha256": dar.sha256,
        "release_date": "2026-12-14T00:00:00Z",
        "description": "Fixture package",
        "publisher": {"name": "Example App Provider", "organization": "Example App Provider Ltd",
                      "key_id": key_id, "repository_url": "https://example.com/packages"},
        "dependencies": [{"package_name": p.name, "package_version": p.version, "package_id": p.package_id}
                         for p in dar.dependencies()],
        "contact": {"security_email": "security@example.com", "support_url": "https://example.com/support"},
        "extensions": {},
    }


def write_json(path: Path, doc) -> None:
    path.write_text(json.dumps(doc, indent=2) + "\n")


def make_package_dir(repo: Path, dar_path: Path, private_key: Path, public_key: str, app: str = "example",
                     metadata: dict | None = None, sign: bool = True) -> Path:
    """Lays out apps/<app>/packages/<name>-<version>_<id>/ with a signed metadata.json."""
    from darctl.dar import read_dar
    from darctl.trust.keys import fingerprint
    from darctl.trust.ssh import sign as ssh_sign
    dar = read_dar(dar_path)
    pkg = repo / "apps" / app / "packages" / f"{dar.main.name}-{dar.main.version}_{dar.main.package_id}"
    pkg.mkdir(parents=True)
    shutil.copy(dar_path, pkg / "package.dar")
    write_json(pkg / "metadata.json", metadata or metadata_for(dar_path, fingerprint(public_key)))
    if sign:
        (pkg / "metadata.json.sig").write_bytes(ssh_sign((pkg / "metadata.json").read_bytes(), private_key))
    return pkg


def resign(pkg: Path, private_key: Path) -> None:
    from darctl.trust.ssh import sign as ssh_sign
    (pkg / "metadata.json.sig").write_bytes(ssh_sign((pkg / "metadata.json").read_bytes(), private_key))
