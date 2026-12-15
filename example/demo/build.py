"""Builds the demo publisher repository from the test fixtures.

    .venv/bin/python example/demo/build.py

Writes, next to this script:

    publisher-keys.json        CIP-168 key file with the demo publisher's public key
    keys/publisher[.pub]       the demo publisher's SSH key pair (not committed; new on every build)
    repo/apps/example/packages/example-app-1.0.0_<id>/
                               package.dar, metadata.json, metadata.json.sig: validates with PASS
    tampered/example-app-1.0.0_<id>/
                               the same package with metadata.json changed after signing: FAIL

Every run replaces these files, and the signatures change with the new key.
"""
import shutil
import sys
from pathlib import Path

DEMO = Path(__file__).resolve().parent
ROOT = DEMO.parents[1]
sys.path.insert(0, str(ROOT / "tests"))

from helpers import APP_DAR, key_file, make_key, make_package_dir, write_json  # noqa: E402


def main() -> None:
    for name in ("keys", "repo", "tampered"):
        shutil.rmtree(DEMO / name, ignore_errors=True)
    for name in ("publisher-keys.json", "plan.json", "plan.applied.json"):
        (DEMO / name).unlink(missing_ok=True)

    (DEMO / "keys").mkdir()
    key, pub = make_key(DEMO / "keys")
    write_json(DEMO / "publisher-keys.json", key_file(pub))

    pkg = make_package_dir(DEMO / "repo", APP_DAR, key, pub)

    tampered = DEMO / "tampered" / pkg.name
    shutil.copytree(pkg, tampered)
    meta = tampered / "metadata.json"
    meta.write_text(meta.read_text().replace('"name": "Example App Provider"', '"name": "Other App Provider"', 1))

    print(f"package   {pkg.relative_to(ROOT)}")
    print(f"tampered  {tampered.relative_to(ROOT)}")
    print(f"keys      {(DEMO / 'publisher-keys.json').relative_to(ROOT)}")


if __name__ == "__main__":
    main()
