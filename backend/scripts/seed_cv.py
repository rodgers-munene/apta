"""Load a master CV JSON file into the database as a new active version.

    python -m scripts.seed_cv                      # data/master_cv.json
    python -m scripts.seed_cv path/to/cv.json
    python -m scripts.seed_cv --label "Backend focus" --no-activate

In Docker:  docker compose exec api python -m scripts.seed_cv

Skips the insert when the file matches the active CV exactly, so it is safe to rerun.
"""

import argparse
import asyncio
import json
import sys
from pathlib import Path

from pydantic import ValidationError

from app.db.session import engine
from app.schemas.master_cv import MasterCVData
from app.services import master_cv as cv_service
from scripts._user import user_sessions

DEFAULT_PATH = Path(__file__).resolve().parent.parent / "data" / "master_cv.json"


def load(path: Path) -> MasterCVData:
    if not path.exists():
        sys.exit(
            f"{path} not found. Copy data/master_cv.example.json to data/master_cv.json "
            "and fill in your details."
        )
    try:
        return MasterCVData.model_validate(json.loads(path.read_text()))
    except json.JSONDecodeError as e:
        sys.exit(f"{path}: invalid JSON at line {e.lineno}, column {e.colno}: {e.msg}")
    except ValidationError as e:
        lines = [f"  {'.'.join(map(str, err['loc'])) or '(root)'}: {err['msg']}" for err in e.errors()]
        sys.exit(f"{path}: {e.error_count()} validation error(s):\n" + "\n".join(lines))


async def main(path: Path, label: str, activate: bool) -> None:
    data = load(path)
    try:
        async with (await user_sessions())() as session:
            active = await cv_service.get_active(session)
            if active and active.data == data.model_dump(mode="json"):
                print(f"Unchanged: matches active CV v{active.version} ({active.id}). Nothing to do.")
                return
            cv = await cv_service.create_version(session, data, label=label, activate=activate)
    finally:
        await engine.dispose()

    n_highlights = len(data.highlight_ids())
    state = "active" if cv.is_active else "inactive"
    print(
        f"Created CV v{cv.version} ({cv.id}), {state}: {len(data.experience)} roles, "
        f"{len(data.projects)} projects, {n_highlights} highlights."
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("path", nargs="?", type=Path, default=DEFAULT_PATH)
    parser.add_argument("--label", default="Default")
    parser.add_argument("--no-activate", dest="activate", action="store_false")
    args = parser.parse_args()
    asyncio.run(main(args.path, args.label, args.activate))
