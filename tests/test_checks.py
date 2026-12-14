import json
import shutil

import pytest

from darctl import checks
from darctl.cli import main
from darctl.model import Status
from darctl.sources.gitdir import PackageDir
from darctl.trust.keys import KeyFileError, Keyring, load_keyring

from helpers import APP_DAR, FIXTURES, key_file, make_key, make_package_dir, resign, write_json

EXAMPLES = FIXTURES / "cip168-examples" / "valid"


@pytest.fixture
def publisher(tmp_path):
    key, pub = make_key(tmp_path)
    write_json(tmp_path / "keys.json", key_file(pub))
    return key, pub, tmp_path / "keys.json"


@pytest.fixture
def pkg(tmp_path, publisher):
    key, pub, _ = publisher
    return make_package_dir(tmp_path / "repo", APP_DAR, key, pub)


def run(pkg, keys=()):
    report, _ = checks.run(PackageDir.open(pkg), load_keyring([str(k) for k in keys]))
    return report


def status(report, check):
    found = [r for r in report.results if r.check == check]
    assert found, f"{check} not in {[r.check for r in report.results]}"
    return found[0].status


def edit_metadata(pkg, key, change):
    doc = json.loads((pkg / "metadata.json").read_text())
    change(doc)
    write_json(pkg / "metadata.json", doc)
    resign(pkg, key)


def test_valid_package_passes(pkg, publisher):
    report = run(pkg, [publisher[2]])
    assert report.status is Status.PASS, [r.to_json() for r in report.results if r.status is not Status.PASS]
    assert report.subject["app"] == "example"


def test_without_keys_signature_needs_review(pkg):
    report = run(pkg)
    assert status(report, "metadata.signature") is Status.MANUAL_REVIEW
    assert report.status is Status.MANUAL_REVIEW


def test_metadata_changed_after_signing(pkg, publisher):
    doc = json.loads((pkg / "metadata.json").read_text())
    doc["description"] = "changed"
    write_json(pkg / "metadata.json", doc)
    assert status(run(pkg, [publisher[2]]), "metadata.signature") is Status.FAIL


def test_signature_missing(pkg, publisher):
    (pkg / "metadata.json.sig").unlink()
    assert status(run(pkg, [publisher[2]]), "metadata.signature") is Status.FAIL


def test_key_not_trusted(pkg, tmp_path):
    _, other = make_key(tmp_path, "other")
    write_json(tmp_path / "other.json", key_file(other))
    r = run(pkg, [tmp_path / "other.json"])
    sig = next(x for x in r.results if x.check == "metadata.signature")
    assert sig.status is Status.FAIL and "not in any trusted key file" in sig.message


def test_key_owned_by_auditor(pkg, publisher, tmp_path):
    write_json(tmp_path / "auditor.json", key_file(publisher[1], owner="Some Auditor", role="auditor"))
    assert status(run(pkg, [tmp_path / "auditor.json"]), "metadata.signature") is Status.FAIL


def test_revoked_key(pkg, publisher, tmp_path):
    write_json(tmp_path / "revoked.json",
               key_file(publisher[1], revoked={"revoked_on": "2026-06-01T00:00:00Z", "reason": "compromised"}))
    assert status(run(pkg, [tmp_path / "revoked.json"]), "metadata.signature") is Status.FAIL


def test_key_file_with_wrong_fingerprint(tmp_path, publisher):
    _, other = make_key(tmp_path, "other")
    doc = key_file(publisher[1])
    doc["keys"][0]["public_key"] = other
    with pytest.raises(KeyFileError, match="does not match"):
        Keyring().add_document(doc, "test")


def test_dar_hash_mismatch(pkg, publisher):
    edit_metadata(pkg, publisher[0], lambda d: d.update(dar_sha256="0" * 64))
    assert status(run(pkg, [publisher[2]]), "metadata.dar-sha256") is Status.FAIL


def test_package_id_mismatch(pkg, publisher):
    edit_metadata(pkg, publisher[0], lambda d: d.update(package_id="1" * 64))
    assert status(run(pkg, [publisher[2]]), "metadata.package") is Status.FAIL


def test_dependency_not_declared(pkg, publisher):
    edit_metadata(pkg, publisher[0], lambda d: d.update(dependencies=[]))
    r = run(pkg, [publisher[2]])
    assert status(r, "metadata.dependencies") is Status.FAIL
    dep = next(x for x in r.results if x.check == "metadata.dependencies")
    assert dep.details["in_dar_not_declared"][0]["package_name"] == "example-lib"


def test_dependency_declared_but_absent(pkg, publisher):
    extra = {"package_name": "ghost", "package_version": "1.0.0", "package_id": "2" * 64}
    edit_metadata(pkg, publisher[0], lambda d: d["dependencies"].append(extra))
    r = run(pkg, [publisher[2]])
    dep = next(x for x in r.results if x.check == "metadata.dependencies")
    assert dep.status is Status.FAIL and dep.details["declared_not_in_dar"] == [extra]


def test_stdlib_listed_as_dependency_is_rejected(pkg, publisher):
    from darctl.dar import read_dar
    std = read_dar(APP_DAR).stdlib()[0]
    edit_metadata(pkg, publisher[0], lambda d: d["dependencies"].append(
        {"package_name": std.name, "package_version": std.version, "package_id": std.package_id}))
    assert status(run(pkg, [publisher[2]]), "metadata.dependencies") is Status.FAIL


def test_schema_error(pkg, publisher):
    edit_metadata(pkg, publisher[0], lambda d: d.pop("contact"))
    r = run(pkg, [publisher[2]])
    assert status(r, "metadata.schema") is Status.FAIL
    assert not any(x.check == "metadata.signature" for x in r.results)


def test_unknown_schema_major_is_unsupported(pkg, publisher):
    edit_metadata(pkg, publisher[0], lambda d: d.update(schema_version="2.0"))
    r = run(pkg, [publisher[2]])
    assert status(r, "metadata.schema") is Status.UNSUPPORTED
    assert r.status is Status.UNSUPPORTED


def test_directory_name_mismatch(pkg, publisher):
    wrong = pkg.parent / ("example-app-9.9.9_" + pkg.name.rsplit("_", 1)[1])
    pkg.rename(wrong)
    assert status(run(wrong, [publisher[2]]), "layout.directory") is Status.FAIL


def test_directory_outside_layout_needs_review(pkg, publisher, tmp_path):
    loose = tmp_path / "loose"
    shutil.copytree(pkg, loose)
    r = run(loose, [publisher[2]])
    assert status(r, "layout.directory") is Status.MANUAL_REVIEW
    assert r.subject["app"] is None


def test_audit_reports_for_another_package(pkg, publisher):
    shutil.copy(EXAMPLES / "audit-reports" / "cip-example.json", pkg / "audit-reports.json")
    r = run(pkg, [publisher[2]])
    assert status(r, "audit-reports.schema") is Status.PASS
    assert status(r, "audit-reports.package") is Status.FAIL


def test_build_config_is_validated(pkg, publisher):
    shutil.copy(EXAMPLES / "build-config" / "cip-example.json", pkg / "build-config.json")
    assert status(run(pkg, [publisher[2]]), "build-config.schema") is Status.PASS
    (pkg / "build-config.json").write_text("{not json")
    assert status(run(pkg, [publisher[2]]), "build-config.schema") is Status.FAIL


def test_corrupt_dar(pkg, publisher):
    (pkg / "package.dar").write_bytes(b"junk")
    r = run(pkg, [publisher[2]])
    assert status(r, "dar.read") is Status.FAIL
    assert not any(x.check == "metadata.dar-sha256" for x in r.results)


def test_cli_exit_codes_and_json(pkg, publisher, capsys):
    assert main(["validate", str(pkg), "--keys", str(publisher[2])]) == 0
    assert main(["validate", str(pkg)]) == 3
    assert main(["validate", str(pkg), "--keys", str(publisher[2]), "--json"]) == 0
    (pkg / "package.dar").write_bytes(b"junk")
    assert main(["validate", str(pkg), "--keys", str(publisher[2])]) == 1
    assert main(["validate", str(pkg / "nope")]) == 2


def test_cli_json_report(pkg, publisher, capsys):
    main(["validate", str(pkg), "--keys", str(publisher[2]), "--json"])
    doc = json.loads(capsys.readouterr().out)
    assert doc["format"] == "darctl.report/1" and doc["status"] == "pass"
    main(["inspect", str(pkg), "--json"])
    inv = json.loads(capsys.readouterr().out)["inventory"]
    assert inv["main_package"]["package_name"] == "example-app"
    assert [d["package_name"] for d in inv["dependencies"]] == ["example-lib"]
