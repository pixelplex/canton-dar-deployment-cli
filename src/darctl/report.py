"""Text rendering of reports and inventories. JSON output is `to_json()` of the models."""
from __future__ import annotations

import json
from typing import Any

from .dar import Dar
from .model import Report, Status

_LABEL = {Status.PASS: "PASS", Status.FAIL: "FAIL", Status.MANUAL_REVIEW: "REVIEW", Status.UNSUPPORTED: "UNSUPPORTED"}


def render_report(report: Report, verbose: bool = True) -> str:
    lines = [_subject(report.subject), ""]
    width = max((len(r.check) for r in report.results), default=0)
    for r in report.results:
        lines.append(f"{_LABEL[r.status]:<11} {r.check:<{width}}  {r.message}")
        if verbose and r.details and r.status is not Status.PASS:
            for line in json.dumps(r.details, indent=2).splitlines():
                lines.append(" " * 14 + line)
    counts = {s: sum(r.status is s for r in report.results) for s in Status}
    summary = ", ".join(f"{n} {_LABEL[s].lower()}" for s, n in counts.items() if n)
    lines += ["", f"result: {_LABEL[report.status]} ({summary})"]
    return "\n".join(lines)


def inventory(dar: Dar, metadata: dict[str, Any] | None) -> dict[str, Any]:
    def pkg(p):
        return {"package_id": p.package_id, "package_name": p.name, "package_version": p.version,
                "lf_version": p.lf_version}

    out: dict[str, Any] = {
        "dar": {"path": dar.path, "sha256": dar.sha256, "sdk_version": dar.sdk_version},
        "main_package": {**pkg(dar.main), "upgrades": dar.main.upgrades},
        "dependencies": [pkg(p) for p in dar.dependencies()],
        "standard_library": [pkg(p) for p in dar.stdlib()],
    }
    if metadata is not None:
        out["metadata"] = {k: metadata.get(k) for k in
                           ("schema_version", "package_name", "package_version", "package_id", "dar_sha256",
                            "release_date", "description")}
        out["metadata"]["publisher"] = metadata.get("publisher")
        out["metadata"]["dependencies"] = metadata.get("dependencies", [])
    return out


def render_inventory(inv: dict[str, Any]) -> str:
    d, m = inv["dar"], inv["main_package"]
    lines = [
        f"DAR          {d['path']}",
        f"sha256       {d['sha256']}",
        f"SDK          {d['sdk_version'] or '-'}",
        f"main         {m['package_name']} {m['package_version']}  {m['package_id']}  (LF {m['lf_version']})",
    ]
    if m["upgrades"]:
        lines.append(f"upgrades     {m['upgrades']}")
    lines.append(f"dependencies {len(inv['dependencies'])}")
    for p in inv["dependencies"]:
        lines.append(f"  {p['package_name']} {p['package_version']}  {p['package_id']}  (LF {p['lf_version']})")
    lines.append(f"stdlib       {len(inv['standard_library'])} packages")
    meta = inv.get("metadata")
    if meta:
        pub = meta.get("publisher") or {}
        lines += ["", f"metadata     schema {meta['schema_version']}, released {meta.get('release_date') or '-'}",
                  f"publisher    {pub.get('name')} ({pub.get('organization')}), key {pub.get('key_id')}"]
    return "\n".join(lines)


def _subject(s: dict[str, Any]) -> str:
    head = f"package {s.get('package_name', '?')} {s.get('package_version', '')}".rstrip()
    lines = [head, f"  directory  {s['package_dir']}"]
    if s.get("app"):
        lines.append(f"  app        {s['app']}")
    if s.get("package_id"):
        lines += [f"  package_id {s['package_id']}", f"  dar_sha256 {s['dar_sha256']}"]
    return "\n".join(lines)
