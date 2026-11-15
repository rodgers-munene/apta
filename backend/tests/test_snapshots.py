"""Snapshot tests: the rendered resume HTML (and the view model behind it) must not
change unnoticed. Any change to the template, the CSS or build_view shows up
here as a diff against tests/snapshots/.

After an intended change, rewrite the snapshots and review the diff in git:

    UPDATE_SNAPSHOTS=1 pytest tests/test_snapshots.py
"""

import copy
import json
import os
from pathlib import Path

import pytest

from app.schemas.master_cv import MasterCVData
from app.schemas.tailoring import TailoredContent
from app.services.render import RenderOptions, build_view, render_resume_html
from tests.test_pdf import SAMPLE
from tests.test_tailor import good_output

SNAPSHOTS = Path(__file__).parent / "snapshots"
UPDATE = os.environ.get("UPDATE_SNAPSHOTS") == "1"


def assert_snapshot(name: str, actual: str) -> None:
    path = SNAPSHOTS / name
    if UPDATE or not path.exists():
        path.parent.mkdir(exist_ok=True)
        path.write_text(actual)
        if not UPDATE:
            pytest.fail(f"Snapshot {name} didn't exist; wrote it. Review it and run again.")
        return
    expected = path.read_text()
    assert actual == expected, (
        f"{name} changed. If that was intended, run UPDATE_SNAPSHOTS=1 pytest {Path(__file__).name} "
        "and review the diff in git."
    )


@pytest.mark.parametrize(("page_size", "density"), [("A4", "normal"), ("Letter", "compact")])
def test_sample_resume_html(page_size, density):
    html = render_resume_html(copy.deepcopy(SAMPLE), page_size, density)
    assert_snapshot(f"sample_{page_size}_{density}.html", html)


def test_draft_view_and_html(cv_data):
    """Example CV + a tailored draft: what the reviewer sees and what goes in the PDF."""
    cv = MasterCVData.model_validate(cv_data)
    content = TailoredContent.model_validate(good_output())
    view = build_view(cv, content, RenderOptions())
    assert_snapshot("example_draft_view.json", json.dumps(view, indent=2, ensure_ascii=False) + "\n")
    assert_snapshot("example_draft.html", render_resume_html(view))
