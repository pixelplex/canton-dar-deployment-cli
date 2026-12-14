import hashlib

import pytest

from darctl.lf.archive import LfError, UnsupportedLf, read_archive
from darctl.lf.wire import WireError, fields

from helpers import field_bytes, lf2_archive


def test_reads_header_and_recomputes_package_id():
    data = lf2_archive("demo", "1.2.3", imports=["a" * 64])
    pkg = read_archive(data)
    assert (pkg.name, pkg.version, pkg.lf_version) == ("demo", "1.2.3", "2.3")
    assert pkg.imports == ("a" * 64,)
    assert pkg.supported
    payload = next(v for n, _, v in fields(data) if n == 3)
    assert pkg.package_id == hashlib.sha256(payload).hexdigest()


def test_archive_without_import_table():
    assert read_archive(lf2_archive("demo", "1.0.0")).imports is None


def test_hash_mismatch_is_rejected():
    with pytest.raises(LfError, match="hash mismatch"):
        read_archive(lf2_archive("demo", "1.0.0", hash_override="0" * 64))


def test_unknown_lf2_minor_is_read_but_not_supported():
    pkg = read_archive(lf2_archive("demo", "1.0.0", minor="dev"))
    assert pkg.lf_version == "2.dev"
    assert not pkg.supported


def test_lf1_is_unsupported():
    with pytest.raises(UnsupportedLf):
        read_archive(lf2_archive("demo", "1.0.0", minor="17", major_field=2))


def test_garbage_is_an_lf_error():
    with pytest.raises(LfError):
        read_archive(b"\xff\xff\xff")
    with pytest.raises(LfError):
        read_archive(field_bytes(7, "no archive here"))


def test_truncated_length_field():
    with pytest.raises(WireError):
        list(fields(b"\x1a\x10abc"))
