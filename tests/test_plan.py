import json

import pytest

from darctl import checks
from darctl.dar import read_dar
from darctl.model import CheckResult, Status
from darctl.participant.base import VettingChange
from darctl.plan.apply import ApplyError, apply_plan, save_result
from darctl.plan.build import PlanRefused, build_plan
from darctl.plan.model import Group, Plan
from darctl.sources.gitdir import PackageDir
from darctl.trust.keys import Keyring, load_keyring

from fake_participant import FakeParticipant
from helpers import APP_DAR, LIB_DAR, key_file, make_key, make_package_dir, write_json

YES = lambda text: True  # noqa: E731
NO = lambda text: False  # noqa: E731


@pytest.fixture
def validated(tmp_path):
    key, pub = make_key(tmp_path)
    write_json(tmp_path / "keys.json", key_file(pub))
    pkg = make_package_dir(tmp_path / "repo", APP_DAR, key, pub)
    report, ctx = checks.run(PackageDir.open(pkg), load_keyring([str(tmp_path / "keys.json")]))
    return report, ctx.dar


@pytest.fixture
def plan_file(tmp_path, validated):
    def make(participant):
        plan = build_plan(*validated, participant)
        path = tmp_path / "plan.json"
        plan.save(path)
        return Plan.load(path), str(path)
    return make


def test_plan_for_empty_participant(validated):
    fake = FakeParticipant()
    plan = build_plan(*validated, fake)
    dar = validated[1]
    assert plan.participant.topology_serial is None
    assert len(plan.upload) == 1 and len(plan.upload[0].new_packages) == len(dar.packages)
    assert plan.vet[0].package.name == "example-app"
    assert {v.package.package_id for v in plan.vet} == set(dar.packages)


def test_plan_skips_what_is_already_there(validated):
    fake = FakeParticipant()
    fake.upload_dar(LIB_DAR.read_bytes())
    lib_ids = list(read_dar(LIB_DAR).packages)
    fake.update_vetting([VettingChange("vet", tuple(fake.packages[i] for i in lib_ids))],
                        synchronizer_id="s", expected_serial=None, dry_run=False)
    plan = build_plan(*validated, fake)
    assert [p.name for p in plan.upload[0].new_packages] == ["example-app"]
    assert [v.package.name for v in plan.vet] == ["example-app"]
    assert plan.participant.topology_serial == 1


def test_plan_round_trips_through_json(tmp_path, validated):
    plan = build_plan(*validated, FakeParticipant())
    plan.save(tmp_path / "p.json")
    assert Plan.load(tmp_path / "p.json").to_json() == plan.to_json()
    assert json.loads((tmp_path / "p.json").read_text())["format"] == "darctl.plan/1"


def test_no_plan_for_failed_validation(validated):
    report, dar = validated
    report.results[0] = CheckResult("package.files", Status.FAIL, "x")
    with pytest.raises(PlanRefused):
        build_plan(report, dar, FakeParticipant())


def test_manual_review_needs_explicit_flag(tmp_path):
    key, pub = make_key(tmp_path)
    pkg = make_package_dir(tmp_path / "repo", APP_DAR, key, pub)
    report, ctx = checks.run(PackageDir.open(pkg), Keyring())
    with pytest.raises(PlanRefused, match="manual review"):
        build_plan(report, ctx.dar, FakeParticipant())
    plan = build_plan(report, ctx.dar, FakeParticipant(), allow_review=True)
    assert plan.source["review"][0]["check"] == "metadata.signature"


def test_upload_then_vet(plan_file):
    fake = FakeParticipant()
    plan, path = plan_file(fake)
    r = apply_plan(plan, path, {Group.UPLOAD}, fake, YES)
    assert r.applied == ["upload"] and r.skipped == ["vet"]
    assert fake.vetted == {} and fake.calls == ["upload"]
    r = apply_plan(plan, path, {Group.VET}, fake, YES)
    assert r.applied == ["vet"] and fake.calls == ["upload", "vet-dry-run", "vet"]
    assert set(fake.vetted) == {v.package.package_id for v in plan.vet}
    assert r.topology_serial == 1


def test_vet_requires_upload_first(plan_file):
    fake = FakeParticipant()
    plan, path = plan_file(fake)
    with pytest.raises(ApplyError, match="upload group first"):
        apply_plan(plan, path, {Group.VET}, fake, YES)
    assert fake.calls == []


def test_vet_not_confirmed_changes_nothing(plan_file):
    fake = FakeParticipant()
    plan, path = plan_file(fake)
    apply_plan(plan, path, {Group.UPLOAD}, fake, YES)
    with pytest.raises(ApplyError, match="not confirmed"):
        apply_plan(plan, path, {Group.VET}, fake, NO)
    assert fake.vetted == {} and fake.calls[-1] == "vet-dry-run"


def test_stale_plan_is_rejected(plan_file):
    fake = FakeParticipant()
    plan, path = plan_file(fake)
    apply_plan(plan, path, {Group.UPLOAD}, fake, YES)
    fake.bump()
    with pytest.raises(ApplyError, match="build a new plan"):
        apply_plan(plan, path, {Group.VET}, fake, YES)
    assert fake.vetted == {}


def test_changed_dar_is_not_uploaded(plan_file):
    fake = FakeParticipant()
    plan, path = plan_file(fake)
    with open(plan.upload[0].dar_path, "ab") as f:
        f.write(b"x")
    with pytest.raises(ApplyError, match="changed since the plan"):
        apply_plan(plan, path, {Group.UPLOAD}, fake, YES)
    assert fake.calls == []


def test_plan_for_another_participant(plan_file):
    plan, path = plan_file(FakeParticipant())
    with pytest.raises(ApplyError, match="built for"):
        apply_plan(plan, path, {Group.UPLOAD}, FakeParticipant("http://other:7575"), YES)


def test_results_are_appended(plan_file):
    fake = FakeParticipant()
    plan, path = plan_file(fake)
    save_result(apply_plan(plan, path, {Group.UPLOAD}, fake, YES), path)
    out = save_result(apply_plan(plan, path, {Group.VET}, fake, YES), path)
    doc = json.loads(out.read_text())
    assert doc["format"] == "darctl.apply/1"
    assert [run["applied"] for run in doc["runs"]] == [["upload"], ["vet"]]
