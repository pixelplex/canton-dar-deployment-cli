import json

import pytest

from darctl import schemas

from helpers import FIXTURES

EXAMPLES = FIXTURES / "cip168-examples"


def _cases(kind_root):
    return [(d.name, f) for d in sorted(kind_root.iterdir()) for f in sorted(d.glob("*.json"))]


@pytest.mark.parametrize("kind,path", _cases(EXAMPLES / "valid"), ids=lambda x: getattr(x, "name", x))
def test_cip_valid_examples_are_accepted(kind, path):
    result = schemas.validate(kind, json.loads(path.read_text()))
    assert result.ok, result.errors


@pytest.mark.parametrize("kind,path", _cases(EXAMPLES / "invalid"), ids=lambda x: getattr(x, "name", x))
def test_cip_invalid_examples_are_rejected(kind, path):
    try:
        result = schemas.validate(kind, json.loads(path.read_text()))
    except schemas.UnsupportedSchema:
        return
    assert not result.ok
