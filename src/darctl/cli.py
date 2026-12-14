"""`darctl` command line. Argument parsing and output only; the work is done by the library.

Exit codes: 0 all checks passed or the command succeeded, 1 a check failed or was
unsupported, 2 usage or runtime error, 3 only manual review is left.
"""
from __future__ import annotations

import argparse
import json
import os
import sys

from . import __version__
from .model import Report, Status

EXIT_OK, EXIT_FAIL, EXIT_ERROR, EXIT_REVIEW = 0, 1, 2, 3


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    try:
        return args.handler(args)
    except NotImplementedError as e:
        print(f"darctl {args.command}: not implemented yet ({e})", file=sys.stderr)
        return EXIT_ERROR
    except (OSError, ValueError, RuntimeError) as e:
        print(f"darctl {args.command}: {e}", file=sys.stderr)
        return EXIT_ERROR


def _parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="darctl", description="Check Daml packages against their CIP-168 metadata "
                                "and deploy them to Canton participants in approved steps.")
    p.add_argument("--version", action="version", version=f"darctl {__version__}")
    sub = p.add_subparsers(dest="command", required=True)

    def package_dir(sp):
        sp.add_argument("package", help="package directory (apps/<app>/packages/<name>-<version>_<id>/)")

    def output(sp):
        sp.add_argument("--json", action="store_true", help="print a JSON document instead of text")

    def trust(sp):
        sp.add_argument("--keys", action="append", default=[], metavar="FILE",
                        help="trusted key file (CIP-168 key file format); repeatable")

    def participant(sp, admin: bool = False):
        env = "DARCTL_ADMIN_TOKEN" if admin else "DARCTL_TOKEN"
        sp.add_argument("--token", default=os.environ.get(env),
                        help=f"bearer token for the Ledger API (default: ${env})")
        if not admin:
            sp.add_argument("--synchronizer", help="synchronizer ID, if the participant is connected to several")

    sp = sub.add_parser("inspect", help="show what a DAR contains and how it matches its metadata")
    package_dir(sp), output(sp)
    sp.set_defaults(handler=_inspect)

    sp = sub.add_parser("validate", help="check a package directory against CIP-168, offline")
    package_dir(sp), output(sp), trust(sp)
    sp.set_defaults(handler=_validate)

    sp = sub.add_parser("plan", help="build an upload and vetting plan for one participant (read-only)")
    package_dir(sp), output(sp), trust(sp)
    sp.add_argument("--participant", required=True, metavar="URL", help="JSON Ledger API base URL")
    participant(sp)
    sp.add_argument("-o", "--out", default="plan.json", help="where to write the plan (default: plan.json)")
    sp.add_argument("--allow-review", action="store_true",
                    help="build a plan although some checks need manual review; they are recorded in the plan")
    sp.set_defaults(handler=_plan)

    sp = sub.add_parser("apply", help="apply the approved groups of a plan")
    sp.add_argument("plan", help="plan file written by `darctl plan`")
    sp.add_argument("--approve", action="append", required=True, choices=["upload", "vet", "unvet"],
                    help="group of the plan to apply; repeat to approve several")
    sp.add_argument("--yes", action="store_true", help="do not ask for confirmation (CI)")
    participant(sp, admin=True)
    output(sp)
    sp.set_defaults(handler=_apply)

    sp = sub.add_parser("status", help="show which packages are uploaded and vetted on a participant")
    sp.add_argument("--participant", required=True, metavar="URL", help="JSON Ledger API base URL")
    sp.add_argument("--package", action="append", default=[], metavar="ID", help="limit to these package IDs")
    sp.add_argument("--plan", metavar="FILE", help="limit to the packages of this plan")
    participant(sp)
    output(sp)
    sp.set_defaults(handler=_status)
    return p


def _inspect(args) -> int:
    from . import checks
    from .report import inventory, render_inventory, render_report
    from .sources.gitdir import PackageDir
    from .trust.keys import Keyring

    report, ctx = checks.run(PackageDir.open(args.package), Keyring(), checks=[
        checks.check_files, checks.check_dar, checks.check_metadata_schema, checks.check_dar_hash,
        checks.check_identity, checks.check_dependencies])
    if ctx.dar is None:
        print(render_report(report), file=sys.stderr)
        return EXIT_FAIL
    inv = inventory(ctx.dar, ctx.metadata)
    if args.json:
        _print_json({"inventory": inv, "comparison": report.to_json()})
    else:
        print(render_inventory(inv))
        print()
        print(render_report(report))
    return _exit_code(report)


def _validate(args) -> int:
    from . import checks
    from .report import render_report
    from .sources.gitdir import PackageDir
    from .trust.keys import load_keyring

    report, _ = checks.run(PackageDir.open(args.package), load_keyring(args.keys))
    if args.json:
        _print_json(report.to_json())
    else:
        print(render_report(report))
    return _exit_code(report)


def _plan(args) -> int:
    from . import checks
    from .participant.json_api import JsonLedgerApi
    from .plan.build import PlanRefused, build_plan
    from .report import render_report
    from .sources.gitdir import PackageDir
    from .trust.keys import load_keyring

    report, ctx = checks.run(PackageDir.open(args.package), load_keyring(args.keys))
    try:
        if ctx.dar is None:
            raise PlanRefused("the DAR could not be read")
        plan = build_plan(report, ctx.dar, JsonLedgerApi(args.participant, args.token), args.synchronizer,
                          allow_review=args.allow_review)
    except PlanRefused as e:
        print(render_report(report), file=sys.stderr)
        print(f"\ndarctl plan: {e}", file=sys.stderr)
        return EXIT_FAIL
    plan.save(args.out)
    if args.json:
        _print_json(plan.to_json())
    else:
        print(_render_plan(plan))
        print(f"\nplan written to {args.out}")
    return EXIT_OK


def _render_plan(plan) -> str:
    s = plan.participant
    lines = [f"participant  {s.participant_id}", f"url          {s.url}", f"synchronizer {s.synchronizer_id}",
             f"serial       {s.topology_serial if s.topology_serial is not None else 'none (nothing vetted yet)'}",
             f"package      {plan.source.get('package_name')} {plan.source.get('package_version')}  "
             f"{plan.source.get('package_id')}  (validation: {plan.source.get('validation')})", ""]
    if plan.is_empty():
        return "\n".join(lines + ["nothing to do: the package and its dependencies are uploaded and vetted"])
    for up in plan.upload:
        lines.append(f"[upload] {up.dar_path}")
        lines.append(f"         {len(up.new_packages)} packages not yet on the participant")
    if plan.vet:
        lines.append(f"[vet]    {len(plan.vet)} packages")
        lines += [f"         + {v.package.label()}" for v in plan.vet]
    groups = [g.value for g, actions in plan.groups().items() if actions]
    lines += ["", "apply with: " + " ".join(f"darctl apply <plan> --approve {g}" for g in groups[:1]) +
              ("" if len(groups) < 2 else "   then: " +
               "; ".join(f"darctl apply <plan> --approve {g}" for g in groups[1:]))]
    return "\n".join(lines)


def _apply(args) -> int:
    from .participant.json_api import JsonLedgerApi
    from .plan.apply import ApplyError, apply_plan, save_result
    from .plan.model import Group, Plan

    plan = Plan.load(args.plan)
    admin = JsonLedgerApi(plan.participant.url, args.token)

    def confirm(text: str) -> bool:
        print(text)
        if args.yes:
            return True
        if not sys.stdin.isatty():
            print("refusing to continue without a terminal; pass --yes to confirm in CI", file=sys.stderr)
            return False
        return input("apply? [y/N] ").strip().lower() in ("y", "yes")

    try:
        result = apply_plan(plan, args.plan, {Group(g) for g in args.approve}, admin, confirm)
    except ApplyError as e:
        print(f"darctl apply: {e}", file=sys.stderr)
        return EXIT_FAIL
    out = save_result(result, args.plan)
    if args.json:
        _print_json(result.to_json())
    else:
        for g in result.applied:
            print(f"applied  {g}")
        for g in result.skipped:
            print(f"skipped  {g} (not approved or nothing to do)")
        print(f"result written to {out}")
    return EXIT_OK


def _status(args) -> int:
    from .participant.json_api import JsonLedgerApi
    from .plan.model import Plan

    api = JsonLedgerApi(args.participant, args.token)
    uploaded = api.list_packages()
    state = api.vetting_state(args.synchronizer)
    wanted = list(args.package)
    names: dict[str, str] = {}
    if args.plan:
        plan = Plan.load(args.plan)
        for ref in [u.main_package for u in plan.upload] + [p for u in plan.upload for p in u.new_packages] + \
                [v.package for v in plan.vet]:
            if ref.package_id not in wanted:
                wanted.append(ref.package_id)
            names[ref.package_id] = ref.label()
    if not wanted:
        wanted = sorted(state.packages, key=lambda i: (state.packages[i].package.name or "", i))
    rows = []
    for pid in wanted:
        vp = state.packages.get(pid)
        label = (vp.package.label() if vp and vp.package.name else names.get(pid, pid))
        rows.append({"package_id": pid, "label": label, "uploaded": pid in uploaded, "vetted": vp is not None,
                     "valid_from": vp.valid_from if vp else None})
    doc = {"format": "darctl.status/1", "participant_id": state.participant_id,
           "synchronizer_id": state.synchronizer_id, "topology_serial": state.serial,
           "version": api.version(), "packages": rows}
    if args.json:
        _print_json(doc)
    else:
        print(f"participant  {state.participant_id}  (Canton {doc['version']})")
        print(f"synchronizer {state.synchronizer_id}")
        print(f"serial       {state.serial}")
        print(f"uploaded     {len(uploaded)} packages, vetted {len(state.packages)}\n")
        for r in rows:
            print(f"{'uploaded' if r['uploaded'] else 'missing ':<9}{'vetted  ' if r['vetted'] else 'unvetted'}  "
                  f"{r['label']}")
    return EXIT_OK


def _exit_code(report: Report) -> int:
    return {Status.PASS: EXIT_OK, Status.MANUAL_REVIEW: EXIT_REVIEW}.get(report.status, EXIT_FAIL)


def _print_json(doc) -> None:
    json.dump(doc, sys.stdout, indent=2)
    sys.stdout.write("\n")
