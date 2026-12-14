"""Key files (CIP-168 "Key Publication") and the keys an operator trusts.

The signer of a file is the owner of the key file its key comes from; names inside
the signed file do not establish identity. A key is accepted when it is in a trusted
key file, its `key_id` is the fingerprint of its public key, it is not revoked, and
the owner has the role that signs the kind of file being checked. A retired key
(`valid_until` in the past) is still accepted, because an SSH signature carries no
signing time.
"""
from __future__ import annotations

import base64
import binascii
import hashlib
import json
from dataclasses import dataclass
from pathlib import Path

from .. import schemas


class KeyFileError(ValueError):
    pass


@dataclass(frozen=True)
class Owner:
    name: str
    role: str  # "publisher" or "auditor"
    domain: str | None
    source: str  # where the key file came from


@dataclass(frozen=True)
class TrustedKey:
    key_id: str
    public_key: str  # "<type> <base64>"
    owner: Owner
    revoked: dict | None

    @property
    def key_type(self) -> str:
        return self.public_key.split(" ", 1)[0]


def fingerprint(public_key: str) -> str:
    """SHA-256 fingerprint as printed by `ssh-keygen -lf`: SHA256:<base64, no padding>."""
    try:
        blob = base64.b64decode(public_key.split()[1], validate=True)
    except (IndexError, binascii.Error):
        raise KeyFileError(f"malformed public key {public_key[:40]!r}") from None
    return "SHA256:" + base64.b64encode(hashlib.sha256(blob).digest()).decode().rstrip("=")


class Keyring:
    def __init__(self) -> None:
        self._keys: dict[str, list[TrustedKey]] = {}
        self.sources: list[str] = []

    def __bool__(self) -> bool:
        return bool(self._keys)

    def add_file(self, path: str | Path) -> None:
        path = Path(path)
        try:
            doc = json.loads(path.read_bytes())
        except (OSError, json.JSONDecodeError) as e:
            raise KeyFileError(f"{path}: {e}") from None
        self.add_document(doc, str(path))

    def add_document(self, doc: dict, source: str) -> None:
        try:
            result = schemas.validate("keys", doc)
        except schemas.UnsupportedSchema as e:
            raise KeyFileError(f"{source}: {e}") from None
        if not result.ok:
            raise KeyFileError(f"{source}: not a valid key file: {'; '.join(result.errors)}")
        o = doc["owner"]
        owner = Owner(o["name"], o["role"], o.get("domain"), source)
        for k in doc["keys"]:
            actual = fingerprint(k["public_key"])
            if actual != k["key_id"]:
                raise KeyFileError(f"{source}: key_id {k['key_id']} does not match its public key ({actual})")
            self._keys.setdefault(k["key_id"], []).append(
                TrustedKey(k["key_id"], k["public_key"], owner, k.get("revoked")))
        self.sources.append(source)

    def lookup(self, key_id: str) -> list[TrustedKey]:
        return list(self._keys.get(key_id, ()))


def load_keyring(paths: list[str]) -> Keyring:
    ring = Keyring()
    for p in paths:
        ring.add_file(p)
    return ring


__all__ = ["Keyring", "TrustedKey", "Owner", "KeyFileError", "fingerprint", "load_keyring"]
