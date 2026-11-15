"""Render the resume template from a view-model JSON, for iterating on the design.

    python -m scripts.preview_resume [view.json] [--page-size A4|Letter] [--density normal|compact] [--out data/preview]

Writes resume.html and resume.pdf, and reports the PDF's page count. The PDF
uses the bundled fonts; resume.html opened as a file can't reach /assets, so it
falls back to installed fonts. For a font-exact browser view use the API's
GET /drafts/{id}/preview.
"""

import argparse
import json
from pathlib import Path

from app.services.pdf import layout
from app.services.render import render_resume_html


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("view", nargs="?", default="data/sample_resume.json")
    ap.add_argument("--page-size", default="A4", choices=["A4", "Letter"])
    ap.add_argument("--density", default="normal", choices=["normal", "compact"])
    ap.add_argument("--out", default="data/preview")
    args = ap.parse_args()

    view = json.loads(Path(args.view).read_text())
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    html = render_resume_html(view, args.page_size, args.density)
    (out / "resume.html").write_text(html)

    doc = layout(html)  # needs Pango: run in the api container
    doc.write_pdf(out / "resume.pdf")
    pages = len(doc.pages)
    print(f"wrote {out / 'resume.html'} and {out / 'resume.pdf'}: {pages} page(s) ({args.page_size}, {args.density})")
    if pages > 1:
        print("WARNING: more than one page")


if __name__ == "__main__":
    main()
