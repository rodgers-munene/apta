"""Render drafts from the database to PDF.

    python -m scripts.render_pdf DRAFT_ID [DRAFT_ID ...] [--page-size A4|Letter] [--out DIR]
    python -m scripts.render_pdf --all [--out DIR]

Without --out, writes storage/pdfs/{job_id}/r{revision}.pdf, the file the API
serves. Inside docker compose that is the root-owned `pdfs` volume, so run it as
root:      docker compose exec -T api python -m scripts.render_pdf ...
With --out DIR, writes DIR/Name_Company_Role[_rN].pdf instead and leaves storage
alone, e.g. to open it on the host:
           docker compose exec -T -u "$(id -u):$(id -g)" api python -m scripts.render_pdf --all --out data/preview

Each PDF goes through the ATS text-extraction check (services/ats.py). Exits 1
if any draft can't be rendered or its text doesn't extract completely and in
order; matched keywords missing from the text are only warnings.
"""

import argparse
import asyncio
import sys
import uuid
from pathlib import Path

from sqlalchemy import select

from app.core.config import get_settings
from app.db.session import engine
from app.models import Job, TailoredDraft
from app.services import drafts, pdf, render
from scripts._user import user_sessions


async def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("draft_ids", nargs="*", type=uuid.UUID)
    ap.add_argument("--all", action="store_true", help="every draft of the user (APTA_USER, else ADMIN_EMAIL)")
    ap.add_argument("--page-size", choices=["A4", "Letter"])
    ap.add_argument("--out", type=Path)
    args = ap.parse_args()
    if not args.draft_ids and not args.all:
        ap.error("give draft ids or --all")

    failed = 0
    try:
        async with (await user_sessions())() as session:
            q = select(TailoredDraft).order_by(TailoredDraft.created_at)
            if not args.all:
                q = q.where(TailoredDraft.id.in_(args.draft_ids))
            rows = (await session.scalars(q)).all()
            if missing := set(args.draft_ids) - {d.id for d in rows}:
                sys.exit(f"No such draft(s): {', '.join(map(str, missing))}")

            for d in rows:
                try:
                    if args.out:
                        job = await session.get(Job, d.job_id)
                        view = await drafts.draft_view(session, d)
                        name = pdf.download_filename(view["name"], job.company, job.title)
                        result = await asyncio.to_thread(
                            pdf.write_resume_pdf,
                            view,
                            args.out / f"{name.removesuffix('.pdf')}_r{d.revision}.pdf",
                            filename=name,
                            page_size=args.page_size or get_settings().resume_page_size,
                            keywords=d.content.get("matched_keywords") or [],
                        )
                    else:
                        result = await drafts.render_draft_pdf(session, d, args.page_size)
                except render.RenderError as e:
                    failed += 1
                    print(f"{d.id} r{d.revision}: can't render: {e}")
                    continue
                print(
                    f"{d.id} r{d.revision} ({d.status.value}): {result.path}\n"
                    f"    download as {result.filename}; {result.pages} page(s), "
                    f"{result.page_size}, {result.density}"
                )
                for w in result.warnings:
                    print(f"    WARNING: {w}")
                if result.ats.ok:
                    print("    ATS check: all text extracted in order")
                else:
                    failed += 1
    finally:
        await engine.dispose()
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    asyncio.run(main())
