"""Render the resume template from a view-model JSON, for iterating on the design.

    python -m scripts.preview_resume [view.json] [--page-size A4|Letter] [--density normal|compact] [--out data/preview]

Writes resume.html (open it in a browser) and resume.pdf, and reports the PDF's
page count.
"""

import argparse
import json
from pathlib import Path

from app.services.render import TEMPLATES_DIR, render_resume_html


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

    from weasyprint import HTML  # imported late: needs Pango, present in the api image

    doc = HTML(string=html, base_url=str(TEMPLATES_DIR)).render()
    doc.write_pdf(out / "resume.pdf")
    pages = len(doc.pages)
    print(f"wrote {out / 'resume.html'} and {out / 'resume.pdf'}: {pages} page(s) ({args.page_size}, {args.density})")
    if pages > 1:
        print("WARNING: more than one page")


if __name__ == "__main__":
    main()
