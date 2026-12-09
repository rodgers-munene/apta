"""MyJobMag Kenya daily alert emails (no_reply@myjobmag.co.ke, "Jambojet, Cellulant Corporation +160 More").

The plain-text part lists jobs in sections ("PICKED FOR YOU", "TODAY'S TOP JOBS", ...), each
job as two lines:

    - <title> at <company>
      https://www.myjobmag.co.ke/job/<slug>?utm_source=email&utm_medium=daily&utm_campaign=dmail

`/jobs/<slug>` links ("Vacancies at X (12 positions)") are a company's list of openings,
not one posting, and are skipped. The same job can appear in more than one section; it is
kept once, with the first section's name.

The link is stored without its tracking query (robots.txt disallows URLs with one), and the
posting page may be fetched: it carries a schema.org JobPosting with the full description.
The email gives no place, and MyJobMag Kenya lists jobs in Kenya, so a job is stored as
on-site in Kenya.
"""

import re
from datetime import datetime
from email.message import EmailMessage
from urllib.parse import urlsplit

from app.ingest.alerts.parsers.common import summary
from app.ingest.base import RawPosting

_ITEM = re.compile(r"^- (.+?)\s*\n\s*(https?://(?:www\.)?myjobmag\.co\.ke/(jobs?)/[^\s]+)", re.M)
_SECTION = re.compile(r"^([A-Z][A-Z'’ &]+[A-Z])\s*$", re.M)


def _slugify(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower().replace("&", " and ")).strip("-")


def split_title(line: str, slug: str) -> tuple[str, str] | None:
    """ "Information Systems Officer at Jambojet" -> (title, company).

    A title or company may itself contain " at "; the split whose company the URL slug ends
    with wins, else the last " at "."""
    parts = line.split(" at ")
    if len(parts) < 2:
        return None
    base = re.sub(r"-\d+$", "", slug)  # "...-britam-1": a repeat posting
    splits = [(" at ".join(parts[:i]), " at ".join(parts[i:])) for i in range(1, len(parts))]
    for title, company in splits:
        if (c := _slugify(company)) and base.endswith(c):
            return title.strip(), company.strip()
    title, company = splits[-1]
    return title.strip(), company.strip()


class MyJobMagParser:
    board = "myjobmag"
    senders = ("myjobmag.co.ke", "myjobmag.com")
    fetch_description = True  # robots.txt allows /job/<slug>; the page has JSON-LD

    def parse(self, msg: EmailMessage, received: datetime) -> list[RawPosting]:
        body = msg.get_body(("plain",))
        if body is None:
            return []
        text = body.get_content().replace("\r\n", "\n")
        sections = [(m.start(), m.group(1).capitalize()) for m in _SECTION.finditer(text)]
        out, seen = [], set()
        for m in _ITEM.finditer(text):
            if m.group(3) != "job":
                continue  # a company's list of openings
            parts = urlsplit(m.group(2))
            slug = parts.path.rstrip("/").rsplit("/", 1)[-1]
            if not slug or slug in seen:
                continue
            names = split_title(" ".join(m.group(1).split()), slug)
            if names is None:
                continue
            seen.add(slug)
            title, company = names
            section = next((name for at, name in reversed(sections) if at < m.start()), None)
            out.append(RawPosting(
                title=title,
                company=company,
                description=summary("MyJobMag", title, company, "Kenya"),
                url=f"https://www.myjobmag.co.ke/job/{slug}",
                location="Kenya",
                external_id=slug,
                remote=False,
                source=self.board,
                meta={"needs_description": True, **({"section": section} if section else {})},
            ))
        return out
