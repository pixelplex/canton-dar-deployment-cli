"""Stdlib HTTP transport for the JSON Ledger API.

Retries a request when the participant answers 503 (starting up or overloaded).
Errors carry the Canton error code from the `JsCantonError` body when there is one.
"""
from __future__ import annotations

import json
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Any


class ParticipantError(RuntimeError):
    def __init__(self, message: str, status: int | None = None, code: str | None = None):
        super().__init__(message)
        self.status = status
        self.code = code


def request(method: str, url: str, *, token: str | None = None, json_body: Any = None, data: bytes | None = None,
            content_type: str | None = None, query: dict[str, Any] | None = None, timeout: float = 60,
            retries: int = 3, retry_wait: float = 2) -> Any:
    if query:
        clean = {k: _query_value(v) for k, v in query.items() if v is not None}
        if clean:
            url = f"{url}?{urllib.parse.urlencode(clean)}"
    headers = {"Accept": "application/json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    if json_body is not None:
        data = json.dumps(json_body).encode()
        content_type = "application/json"
    if content_type:
        headers["Content-Type"] = content_type

    for attempt in range(retries):
        req = urllib.request.Request(url, data=data, headers=headers, method=method)
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                raw = resp.read()
                return json.loads(raw) if raw.strip() else {}
        except urllib.error.HTTPError as e:
            body = e.read().decode(errors="replace")
            if e.code == 503 and attempt < retries - 1:
                time.sleep(retry_wait)
                continue
            raise _error(method, url, e.code, body) from None
        except urllib.error.URLError as e:
            raise ParticipantError(f"{method} {url}: {e.reason}") from None
    raise AssertionError("unreachable")


def _query_value(v: Any) -> str:
    return ("true" if v else "false") if isinstance(v, bool) else str(v)


def _error(method: str, url: str, status: int, body: str) -> ParticipantError:
    code = None
    try:
        doc = json.loads(body)
        code, cause = doc.get("code"), doc.get("cause")
        detail = f"{code}: {cause}" if code else body
    except (json.JSONDecodeError, AttributeError):
        detail = body.strip()[:500]
    return ParticipantError(f"{method} {url} -> HTTP {status}: {detail}", status, code)
