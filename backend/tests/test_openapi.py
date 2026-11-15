"""The committed frontend/openapi.json (the frontend's types are generated from
it) must match the API. Skipped where the frontend isn't present, e.g. inside
the api container, which mounts only backend/."""

import pytest

from scripts.export_openapi import DEFAULT_OUT, spec_json


def test_frontend_openapi_spec_is_current():
    if not DEFAULT_OUT.parent.is_dir():
        pytest.skip("frontend/ not available here")
    assert DEFAULT_OUT.exists(), "Run: cd backend && .venv/bin/python -m scripts.export_openapi"
    assert DEFAULT_OUT.read_text() == spec_json(), (
        "frontend/openapi.json is stale. Run: cd backend && .venv/bin/python -m scripts.export_openapi, "
        "then cd frontend && pnpm gen:api"
    )
