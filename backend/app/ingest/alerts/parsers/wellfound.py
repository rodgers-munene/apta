"""Wellfound job alert emails (team@hi.wellfound.com, "New jobs: <title> at <company> and N more jobs").

The HTML part links each job through an opaque `links.wellfound.com` redirect, but the
plain-text part links `wellfound.com/jobs?job_listing_slug=<id>-<title-slug>`, so the
parser reads the plain text. Each card there is a run of paragraphs:

    <title>
    <company> / 11-50 Employees
    | Remote only, Everywhere | 1 years of exp | Full-time
    Actively Hiring Early Stage            (tags, optional)
    Our Take                               (optional, then a paragraph)
    Learn More <https://wellfound.com/jobs?jf=1&job_listing_slug=...>

The link is rebuilt as `wellfound.com/jobs/<slug>`. The posting page is never fetched:
Wellfound's terms forbid automated access, so jobs keep the card's text and are flagged
`needs_description`.

The location field starts with the work mode ("Remote only", "Onsite or remote"), then
places. "Onsite or remote, Johannesburg, Remote (Everywhere)" is stored as remote from
"Everywhere", with the office kept in `meta["office"]`.
"""

import re
from datetime import datetime
from email.message import EmailMessage
from urllib.parse import parse_qs, urlsplit

from app.ingest.alerts.parsers.common import summary
from app.ingest.base import RawPosting

_LINK = re.compile(r"Learn More\s*<(https://wellfound\.com/jobs\?[^>]+)>", re.S)
_COMPANY = re.compile(r"^(.*\S)\s+/\s+(\S+\s+Employees)$")
_REMOTE_PART = re.compile(r"\bRemote\s*\(([^)]+)\)", re.I)


def _paragraphs(text: str) -> list[str]:
    return [" ".join(p.split()) for p in re.split(r"\n\s*\n", text) if p.strip()]


def place(field: str) -> tuple[str, bool | None, str | None]:
    """Wellfound's location field -> (location, remote, office)."""
    mode, _, rest = field.partition(",")
    mode, rest = mode.strip().lower(), rest.strip()
    if mode == "remote only":
        return (f"Remote, {rest}" if rest else "Remote"), True, None
    if "remote" in mode:  # "Onsite or remote", "Hybrid or remote"
        m = _REMOTE_PART.search(rest)
        office = _REMOTE_PART.sub("", rest).strip(" ,") or None
        return (f"Remote, {m.group(1).strip()}" if m else "Remote"), True, office
    if mode in ("onsite only", "onsite", "in office"):
        return (f"On-site, {rest}" if rest else "On-site"), False, rest or None
    if mode.startswith("hybrid"):
        return (f"Hybrid, {rest}" if rest else "Hybrid"), False, rest or None
    return field.strip(), ("remote" in field.lower()) or None, None


class WellfoundParser:
    board = "wellfound"
    senders = ("wellfound.com", "angel.co")
    fetch_description = False

    def parse(self, msg: EmailMessage, received: datetime) -> list[RawPosting]:
        body = msg.get_body(("plain",))
        if body is None:
            return []
        text = body.get_content().replace("\r\n", "\n")
        out, start = [], 0
        for link in _LINK.finditer(text):
            card, start = _paragraphs(text[start:link.start()]), link.end()
            url = re.sub(r"\s+", "", link.group(1))
            slug = (parse_qs(urlsplit(url).query).get("job_listing_slug") or [""])[0]
            job_id = slug.partition("-")[0]
            at = next((i for i, p in enumerate(card) if _COMPANY.match(p)), None)
            if not job_id.isdigit() or not at:  # no company line, or no title before it
                continue
            title = card[at - 1]
            company, size = _COMPANY.match(card[at]).groups()
            after = card[at + 1:]
            fields = [f.strip() for f in after[0].split("|") if f.strip()] if after and after[0].startswith("|") else []
            raw_place = fields[0] if fields else ""
            experience = next((f for f in fields[1:] if "exp" in f.lower()), None)
            kind = next((f for f in fields[1:] if f != experience), None)
            rest = after[1:] if fields else after
            take = rest[rest.index("Our Take") + 1] if "Our Take" in rest[:-1] else None
            tags = rest[0] if rest and rest[0] != "Our Take" else None
            location, remote, office = place(raw_place)
            out.append(RawPosting(
                title=title,
                company=company,
                description=summary("Wellfound", title, company, raw_place or None,
                                    [", ".join(x for x in (kind, experience, size) if x), tags or "",
                                     f"Wellfound's take: {take}" if take else ""]),
                url=f"https://wellfound.com/jobs/{slug}",
                location=location or None,
                external_id=job_id,
                remote=remote,
                source=self.board,
                meta={"needs_description": True, "company_size": size,
                      **({"employment_type": kind} if kind else {}),
                      **({"experience": experience} if experience else {}),
                      **({"office": office} if office else {})},
            ))
        return out
