import hashlib

import pytest

from darctl.dar import DarError, is_stdlib, read_dar
from darctl.lf.archive import LfError

from helpers import APP_DAR, LIB_DAR, dar_entries, lf2_archive, rewrite_dar, zip_bytes


def test_reads_main_package_and_dependencies():
    dar = read_dar(APP_DAR)
    assert (dar.main.name, dar.main.version) == ("example-app", "1.0.0")
    assert dar.sha256 == hashlib.sha256(APP_DAR.read_bytes()).hexdigest()
    assert [(p.name, p.version) for p in dar.dependencies()] == [("example-lib", "1.0.0")]
    assert dar.dependencies()[0].package_id == read_dar(LIB_DAR).main.package_id
    assert dar.sdk_version


def test_stdlib_parts_are_separated():
    dar = read_dar(APP_DAR)
    names = {p.name for p in dar.stdlib()}
    assert {"daml-prim", "daml-stdlib"} <= names
    assert any(n.startswith("ghc-stdlib-") for n in names)
    assert len(dar.stdlib()) + len(dar.dependencies()) + 1 == len(dar.packages)


@pytest.mark.parametrize("name,expected", [
    ("daml-prim", True), ("daml-prim-DA-Types", True), ("daml-stdlib", True),
    ("daml-stdlib-DA-Time-Types", True), ("ghc-stdlib-DA-Internal-Any", True),
    ("daml-primitive-app", False), ("my-daml-stdlib", False), ("ghc-stdlib", False), ("splice-amulet", False),
])
def test_is_stdlib(name, expected):
    class P:
        pass
    p = P()
    p.name = name
    assert is_stdlib(p) is expected


def test_imports_are_self_contained():
    assert read_dar(APP_DAR).missing_imports() == {}


def test_missing_dependency_is_reported(tmp_path):
    lib_id = read_dar(LIB_DAR).main.package_id
    entries = dar_entries(APP_DAR)
    lib_entry = next(n for n in entries if n.endswith(f"example-lib-1.0.0-{lib_id}.dalf"))
    dar = read_dar(rewrite_dar(APP_DAR, tmp_path / "x.dar", replace={lib_entry: None}))
    assert dar.dependencies() == []
    assert any(lib_id in missing for missing in dar.missing_imports().values())


def test_tampered_dalf_is_rejected(tmp_path):
    entries = dar_entries(APP_DAR)
    victim = next(n for n in entries if "example-lib" in n and n.endswith(".dalf"))
    data = bytearray(entries[victim])
    data[-80] ^= 1  # inside the payload, before the trailing hash field
    with pytest.raises(LfError, match="hash mismatch|malformed"):
        read_dar(rewrite_dar(APP_DAR, tmp_path / "x.dar", replace={victim: bytes(data)}))


def test_not_a_zip(tmp_path):
    p = tmp_path / "x.dar"
    p.write_bytes(b"not a zip")
    with pytest.raises(DarError, match="not a zip"):
        read_dar(p)


def test_manifest_required(tmp_path):
    p = tmp_path / "x.dar"
    p.write_bytes(zip_bytes({"a.dalf": lf2_archive("a", "1.0.0")}))
    with pytest.raises(DarError, match="MANIFEST"):
        read_dar(p)


def test_main_dalf_must_exist(tmp_path):
    p = tmp_path / "x.dar"
    p.write_bytes(zip_bytes({"META-INF/MANIFEST.MF": b"Main-Dalf: missing.dalf\n",
                             "a.dalf": lf2_archive("a", "1.0.0")}))
    with pytest.raises(DarError, match="Main-Dalf"):
        read_dar(p)


def test_manifest_line_continuations(tmp_path):
    long_name = "pkg/" + "x" * 80 + ".dalf"
    manifest = f"Manifest-Version: 1.0\nMain-Dalf: {long_name[:60]}\n {long_name[60:]}\n".encode()
    p = tmp_path / "x.dar"
    p.write_bytes(zip_bytes({"META-INF/MANIFEST.MF": manifest, long_name: lf2_archive("a", "1.0.0")}))
    assert read_dar(p).main.name == "a"
