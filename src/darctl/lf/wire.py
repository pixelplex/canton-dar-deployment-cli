"""Minimal protobuf wire-format reader.

Reads the few top-level fields the tooling needs from Daml-LF archives and skips
everything else as opaque bytes, so module bodies and expression trees are never
decoded. Full decoding of Daml-LF is a separate concern and does not go through here.
"""
from __future__ import annotations

from typing import Iterator

VARINT, I64, LEN, I32 = 0, 1, 2, 5


class WireError(ValueError):
    pass


def _varint(buf: memoryview, pos: int) -> tuple[int, int]:
    result = shift = 0
    while True:
        if pos >= len(buf):
            raise WireError("truncated varint")
        b = buf[pos]
        pos += 1
        result |= (b & 0x7F) << shift
        if not b & 0x80:
            return result, pos
        shift += 7
        if shift > 63:
            raise WireError("varint too long")


def fields(data: bytes | memoryview) -> Iterator[tuple[int, int, int | memoryview]]:
    """Yields (field number, wire type, value). LEN values are zero-copy views."""
    buf = memoryview(data)
    pos = 0
    while pos < len(buf):
        key, pos = _varint(buf, pos)
        num, wt = key >> 3, key & 7
        if num == 0:
            raise WireError("field number 0")
        if wt == VARINT:
            value, pos = _varint(buf, pos)
        elif wt == LEN:
            n, pos = _varint(buf, pos)
            if pos + n > len(buf):
                raise WireError("truncated length-delimited field")
            value, pos = buf[pos:pos + n], pos + n
        elif wt == I64:
            value, pos = buf[pos:pos + 8], pos + 8
        elif wt == I32:
            value, pos = buf[pos:pos + 4], pos + 4
        else:
            raise WireError(f"unsupported wire type {wt}")
        if pos > len(buf):
            raise WireError("truncated fixed-size field")
        yield num, wt, value


def text(value: int | memoryview) -> str:
    if not isinstance(value, memoryview):
        raise WireError("expected a string field")
    return bytes(value).decode("utf-8")
