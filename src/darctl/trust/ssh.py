"""Detached SSH signatures (`ssh-keygen -Y`), namespace `canton-package-metadata`.

Verification shells out to OpenSSH's `ssh-keygen`, which every operator machine and
CI runner has. The signed file is passed on stdin; `allowed_signers` is written to a
temporary file with the key ID as the principal.
"""
from __future__ import annotations

import shutil
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path

NAMESPACE = "canton-package-metadata"


class SshError(RuntimeError):
    pass


@dataclass(frozen=True)
class Verification:
    ok: bool
    output: str


def verify(data: bytes, signature: bytes, key_id: str, public_key: str, timeout: int = 30) -> Verification:
    exe = shutil.which("ssh-keygen")
    if not exe:
        raise SshError("ssh-keygen not found on PATH")
    with tempfile.TemporaryDirectory(prefix="darctl-") as tmp:
        allowed = Path(tmp, "allowed_signers")
        allowed.write_text(f'"{key_id}" namespaces="{NAMESPACE}" {public_key}\n')
        sig = Path(tmp, "file.sig")
        sig.write_bytes(signature)
        proc = subprocess.run(
            [exe, "-Y", "verify", "-f", str(allowed), "-I", key_id, "-n", NAMESPACE, "-s", str(sig)],
            input=data, capture_output=True, timeout=timeout)
    out = (proc.stdout + proc.stderr).decode(errors="replace").strip()
    return Verification(proc.returncode == 0, out)


def sign(data: bytes, private_key: str | Path, timeout: int = 30) -> bytes:
    """Signs `data` like `ssh-keygen -Y sign`. Used by tests and fixture tooling."""
    exe = shutil.which("ssh-keygen")
    if not exe:
        raise SshError("ssh-keygen not found on PATH")
    with tempfile.TemporaryDirectory(prefix="darctl-") as tmp:
        f = Path(tmp, "file")
        f.write_bytes(data)
        proc = subprocess.run([exe, "-Y", "sign", "-f", str(private_key), "-n", NAMESPACE, str(f)],
                              capture_output=True, timeout=timeout)
        if proc.returncode != 0:
            raise SshError(proc.stderr.decode(errors="replace").strip())
        return Path(tmp, "file.sig").read_bytes()
