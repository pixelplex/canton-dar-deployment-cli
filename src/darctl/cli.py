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
    raise NotImplementedError("plan")


def _apply(args) -> int:
    raise NotImplementedError("apply")


def _status(args) -> int:
    raise NotImplementedError("status")


def _exit_code(report: Report) -> int:
    return {Status.PASS: EXIT_OK, Status.MANUAL_REVIEW: EXIT_REVIEW}.get(report.status, EXIT_FAIL)


def _print_json(doc) -> None:
    json.dump(doc, sys.stdout, indent=2)
    sys.stdout.write("\n")
