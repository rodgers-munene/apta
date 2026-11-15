"""Write the API's OpenAPI spec to frontend/openapi.json.

    cd backend && .venv/bin/python -m scripts.export_openapi [--out PATH]
    cd frontend && pnpm gen:api        # regenerates src/lib/api-schema.d.ts from it

The frontend's types are generated from this file, so re-export it whenever an
endpoint or schema changes; tests/test_openapi.py fails while it is stale.
Runs without a database or WeasyPrint (it only builds the spec), so the host
venv is enough.
"""

import argparse
import json
from pathlib import Path

from app.main import app

BACKEND_DIR = Path(__file__).resolve().parent.parent
DEFAULT_OUT = BACKEND_DIR.parent / "frontend" / "openapi.json"


def spec_json() -> str:
    return json.dumps(app.openapi(), indent=2, ensure_ascii=False) + "\n"


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", type=Path, default=DEFAULT_OUT)
    args = ap.parse_args()
    args.out.write_text(spec_json())
    print(f"wrote {args.out}")


if __name__ == "__main__":
    main()
