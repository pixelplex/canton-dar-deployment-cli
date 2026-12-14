"""Offline checks of a package directory against CIP-168.

Each check is a function of a shared `Context` and returns results under a stable
check name. Checks run in order; a check whose input is missing (for example the DAR
could not be read) returns nothing, because the earlier failure is already reported.
New checks are added to `CHECKS`.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable

from .. import schemas
from ..dar import Dar, DarError, read_dar
from ..lf.archive import SUPPORTED_LF_VERSIONS, LfError, UnsupportedLf
from ..model import CheckResult, Report, Status
from ..sources.gitdir import AUDIT_REPORTS, BUILD_CONFIG, DAR, METADATA, SIG_SUFFIX, PackageDir, SourceError
from ..trust import ssh
from ..trust.keys import Keyring

P, F, R, U = Status.PASS, Status.FAIL, Status.MANUAL_REVIEW, Status.UNSUPPORTED


@dataclass
class Context:
    source: PackageDir
    keyring: Keyring
    dar: Dar | None = None
    metadata: dict[str, Any] | None = None  # set only when metadata.json is valid
    raw: dict[str, Any] = field(default_factory=dict)


Check = Callable[[Context], list[CheckResult]]


def check_files(ctx: Context) -> list[CheckResult]:
    missing = [n for n in (DAR, METADATA) if not ctx.source.has(n)]
    if missing:
        return [CheckResult("package.files", F, f"missing {', '.join(missing)}")]
    return [CheckResult("package.files", P, f"{DAR} and {METADATA} present")]


def check_dar(ctx: Context) -> list[CheckResult]:
    if not ctx.source.has(DAR):
        return []
    try:
        ctx.dar = read_dar(ctx.source.file(DAR))
    except UnsupportedLf as e:
        return [CheckResult("dar.read", U, str(e))]
    except (LfError, DarError) as e:
        return [CheckResult("dar.read", F, str(e))]
    d = ctx.dar
    out = [CheckResult("dar.read", P, f"main package {d.main.name}-{d.main.version} ({d.main.package_id}), "
                                      f"{len(d.packages)} packages, package IDs match archive hashes")]
    versions = sorted({p.lf_version for p in d.packages.values()})
    unknown = sorted({p.lf_version for p in d.packages.values() if not p.supported})
    if unknown:
        out.append(CheckResult("dar.lf-version", U, f"Daml-LF {', '.join(unknown)} not supported "
                               f"(supported: {', '.join(sorted(SUPPORTED_LF_VERSIONS))})"))
    else:
        out.append(CheckResult("dar.lf-version", P, "Daml-LF " + ", ".join(versions)))
    missing = d.missing_imports()
    if missing:
        out.append(CheckResult("dar.self-contained", F, "the DAR imports packages it does not contain",
                               {"missing": missing}))
    else:
        out.append(CheckResult("dar.self-contained", P, "every imported package is in the DAR"))
    return out


def check_metadata_schema(ctx: Context) -> list[CheckResult]:
    doc = _load(ctx, METADATA)
    if isinstance(doc, CheckResult):
        return [doc]
    if doc is None:
        return []
    result = _schema("metadata.schema", "metadata", doc)
    if result.status is P:
        ctx.metadata = doc
    return [result]


def check_dar_hash(ctx: Context) -> list[CheckResult]:
    if not (ctx.dar and ctx.metadata):
        return []
    declared, actual = ctx.metadata["dar_sha256"], ctx.dar.sha256
    if declared != actual:
        return [CheckResult("metadata.dar-sha256", F, f"dar_sha256 is {declared}, package.dar hashes to {actual}")]
    return [CheckResult("metadata.dar-sha256", P, f"package.dar matches dar_sha256 {actual}")]


def check_identity(ctx: Context) -> list[CheckResult]:
    if not (ctx.dar and ctx.metadata):
        return []
    m, main = ctx.metadata, ctx.dar.main
    diffs = [f"{k} is {m[k]!r}, the DAR has {v!r}" for k, v in
             (("package_id", main.package_id), ("package_name", main.name), ("package_version", main.version))
             if m[k] != v]
    out = [CheckResult("metadata.package", F, "; ".join(diffs)) if diffs else
           CheckResult("metadata.package", P, f"{main.name} {main.version} {main.package_id} matches the main package")]
    dn = ctx.source.dir_name()
    if dn is None:
        out.append(CheckResult("layout.directory", R, f"directory name {ctx.source.path.resolve().name!r} does not "
                               "follow <package_name>-<package_version>_<package_id>"))
    elif (dn.package_name, dn.package_version, dn.package_id) != (main.name, main.version, main.package_id):
        out.append(CheckResult("layout.directory", F, f"directory name {ctx.source.path.resolve().name!r} does not "
                               f"match the package {main.name}-{main.version}_{main.package_id}"))
    else:
        out.append(CheckResult("layout.directory", P, "directory name matches the package"))
    return out


def check_dependencies(ctx: Context) -> list[CheckResult]:
    if not (ctx.dar and ctx.metadata):
        return []
    in_dar = {p.package_id: p for p in ctx.dar.dependencies()}
    declared = {d["package_id"]: d for d in ctx.metadata.get("dependencies", [])}
    missing = [in_dar[i] for i in in_dar if i not in declared]
    extra = [declared[i] for i in declared if i not in in_dar]
    wrong = [f"{i}: declared {declared[i]['package_name']}-{declared[i]['package_version']}, "
             f"the DAR has {in_dar[i].name}-{in_dar[i].version}"
             for i in declared if i in in_dar and
             (declared[i]["package_name"], declared[i]["package_version"]) != (in_dar[i].name, in_dar[i].version)]
    if not (missing or extra or wrong):
        return [CheckResult("metadata.dependencies", P,
                            f"{len(in_dar)} dependencies match the DAR (standard library excluded)")]
    details: dict[str, Any] = {}
    if missing:
        details["in_dar_not_declared"] = [{"package_id": p.package_id, "package_name": p.name,
                                           "package_version": p.version} for p in missing]
    if extra:
        details["declared_not_in_dar"] = extra
    if wrong:
        details["name_or_version_differs"] = wrong
    parts = [f"{len(v)} {k.replace('_', ' ')}" for k, v in details.items()]
    return [CheckResult("metadata.dependencies", F, "dependencies differ from the DAR: " + ", ".join(parts), details)]


def check_signature(ctx: Context) -> list[CheckResult]:
    name = "metadata.signature"
    if ctx.metadata is None:
        return []
    sig_file = METADATA + SIG_SUFFIX
    if not ctx.source.has(sig_file):
        return [CheckResult(name, F, f"{sig_file} is missing; metadata.json must be signed by the publisher")]
    key_id = ctx.metadata["publisher"]["key_id"]
    if not ctx.keyring:
        return [CheckResult(name, R, f"not verified: no trusted key files given (--keys); signed with {key_id}")]
    candidates = ctx.keyring.lookup(key_id)
    if not candidates:
        return [CheckResult(name, F, f"key {key_id} is not in any trusted key file")]
    publishers = [k for k in candidates if k.owner.role == "publisher"]
    if not publishers:
        owners = ", ".join(f"{k.owner.name} ({k.owner.role})" for k in candidates)
        return [CheckResult(name, F, f"key {key_id} belongs to {owners}, not to a publisher")]
    usable = [k for k in publishers if not k.revoked]
    if not usable:
        r = publishers[0].revoked
        return [CheckResult(name, F, f"key {key_id} was revoked on {r['revoked_on']}: {r['reason']}")]
    data, sig = ctx.source.read_bytes(METADATA), ctx.source.read_bytes(sig_file)
    last = None
    for key in usable:
        last = ssh.verify(data, sig, key.key_id, key.public_key)
        if last.ok:
            msg = f"signed by {key.owner.name} with {key_id} (key file {key.owner.source})"
            declared = ctx.metadata["publisher"]["name"]
            if declared != key.owner.name:
                msg += f"; note: metadata names the publisher {declared!r}"
            return [CheckResult(name, P, msg)]
    return [CheckResult(name, F, f"signature does not verify with key {key_id}", {"ssh-keygen": last.output})]


def check_audit_reports(ctx: Context) -> list[CheckResult]:
    if not ctx.source.has(AUDIT_REPORTS):
        return [CheckResult("audit-reports.schema", P, f"{AUDIT_REPORTS} not present (no audits listed)")]
    doc = _load(ctx, AUDIT_REPORTS)
    if isinstance(doc, CheckResult):
        return [doc]
    result = _schema("audit-reports.schema", "audit-reports", doc)
    out = [result]
    if result.status is P and ctx.dar:
        main = ctx.dar.main
        diffs = [k for k, v in (("package_id", main.package_id), ("package_name", main.name),
                                ("package_version", main.version), ("dar_sha256", ctx.dar.sha256)) if doc[k] != v]
        out.append(CheckResult("audit-reports.package", F, f"{', '.join(diffs)} differ from the package") if diffs
                   else CheckResult("audit-reports.package", P,
                                    f"lists {len(doc['audit_results'])} attestations for this package"))
    return out


def check_build_config(ctx: Context) -> list[CheckResult]:
    if not ctx.source.has(BUILD_CONFIG):
        return []
    doc = _load(ctx, BUILD_CONFIG)
    if isinstance(doc, CheckResult):
        return [doc]
    return [_schema("build-config.schema", "build-config", doc)]


CHECKS: list[Check] = [
    check_files,
    check_dar,
    check_metadata_schema,
    check_dar_hash,
    check_identity,
    check_dependencies,
    check_signature,
    check_audit_reports,
    check_build_config,
]


def run(source: PackageDir, keyring: Keyring, checks: list[Check] | None = None) -> tuple[Report, Context]:
    ctx = Context(source, keyring)
    results: list[CheckResult] = []
    for check in checks or CHECKS:
        results.extend(check(ctx))
    subject: dict[str, Any] = {"package_dir": source.location, "app": source.app_name}
    if ctx.dar:
        subject.update(package_id=ctx.dar.main.package_id, package_name=ctx.dar.main.name,
                       package_version=ctx.dar.main.version, dar_sha256=ctx.dar.sha256)
    return Report(subject, results), ctx


def _load(ctx: Context, name: str) -> Any:
    if not ctx.source.has(name):
        return None
    try:
        doc = ctx.source.read_json(name)
    except (SourceError, OSError) as e:
        return CheckResult(f"{name.removesuffix('.json')}.schema", F, str(e))
    ctx.raw[name] = doc
    return doc


def _schema(check: str, kind: str, doc: Any) -> CheckResult:
    try:
        r = schemas.validate(kind, doc)
    except schemas.UnsupportedSchema as e:
        return CheckResult(check, U, str(e))
    if r.ok:
        return CheckResult(check, P, f"valid against the {kind} schema {r.version}")
    return CheckResult(check, F, f"{len(r.errors)} schema errors", {"errors": r.errors})
