"""End-to-end test against a Canton sandbox.

Runs only when DARCTL_SANDBOX_URL points at the JSON Ledger API of a fresh sandbox
(no fixture packages uploaded yet), for example through scripts/sandbox-test.sh.

    validate -> plan -> apply upload -> uploaded, not vetted -> apply vet -> vetted
"""
import json
import os

import pytest

from darctl.cli import main
from darctl.dar import read_dar
from darctl.participant.json_api import JsonLedgerApi

from helpers import APP_DAR, key_file, make_key, make_package_dir, write_json

URL = os.environ.get("DARCTL_SANDBOX_URL")
pytestmark = [pytest.mark.sandbox, pytest.mark.skipif(not URL, reason="DARCTL_SANDBOX_URL not set")]


def run_cli(capsys, *args):
    code = main([str(a) for a in args])
    out = capsys.readouterr()
    return code, out.out, out.err


def test_validate_plan_upload_vet(tmp_path, capsys):
    api = JsonLedgerApi(URL)
    dar = read_dar(APP_DAR)
    if dar.main.package_id in api.list_packages():
        pytest.skip("sandbox is not fresh: the fixture package is already uploaded")

    key, pub = make_key(tmp_path)
    write_json(tmp_path / "keys.json", key_file(pub))
    pkg = make_package_dir(tmp_path / "repo", APP_DAR, key, pub)
    plan_path = tmp_path / "plan.json"
    ours = set(dar.packages)

    # validate: everything passes with the publisher's key file
    code, out, _ = run_cli(capsys, "validate", pkg, "--keys", tmp_path / "keys.json", "--json")
    assert code == 0, out
    assert json.loads(out)["status"] == "pass"

    # plan: read-only, the participant does not change
    before = api.vetting_state()
    code, out, err = run_cli(capsys, "plan", pkg, "--keys", tmp_path / "keys.json", "--participant", URL,
                             "-o", plan_path, "--json")
    assert code == 0, err
    plan = json.loads(out)
    vet_ids = {v["package_id"] for v in plan["groups"]["vet"]}
    assert dar.main.package_id in vet_ids and {p.package_id for p in dar.dependencies()} <= vet_ids
    assert vet_ids == {i for i in ours if i not in before.packages}
    assert plan["participant"]["topology_serial"] == before.serial
    assert api.vetting_state().serial == before.serial

    # vetting before upload is refused
    code, _, err = run_cli(capsys, "apply", plan_path, "--approve", "vet", "--yes")
    assert code == 1 and "upload group first" in err

    # upload: packages arrive, none of them is vetted
    code, _, err = run_cli(capsys, "apply", plan_path, "--approve", "upload")
    assert code == 0, err
    uploaded, state = api.list_packages(), api.vetting_state()
    assert ours <= uploaded
    assert not vet_ids & set(state.packages)
    assert state.serial == before.serial

    # vet: after a dry run and confirmation, all planned packages are vetted
    code, out, err = run_cli(capsys, "apply", plan_path, "--approve", "vet", "--yes")
    assert code == 0, err
    state = api.vetting_state()
    assert ours <= set(state.packages)
    assert state.serial != before.serial

    # the same plan cannot be applied again: the vetting state moved on
    code, _, err = run_cli(capsys, "apply", plan_path, "--approve", "vet", "--yes")
    assert code == 1 and "build a new plan" in err

    # a new plan has nothing left to do
    code, out, _ = run_cli(capsys, "plan", pkg, "--keys", tmp_path / "keys.json", "--participant", URL,
                           "-o", tmp_path / "plan2.json", "--json")
    assert code == 0
    groups = json.loads(out)["groups"]
    assert groups["upload"] == [] and groups["vet"] == []

    # the record of both runs
    runs = json.loads((tmp_path / "plan.applied.json").read_text())["runs"]
    assert [r["applied"] for r in runs] == [["upload"], ["vet"]]
