"""Glassdoor job alert emails (noreply@glassdoor.com).

Each job is one link to `/partner/jobListing.htm?...&jobListingId=N` wrapping a card:
company (and rating) in spans, then paragraphs for the title, location, pay and age
("4d", "Just posted"). Class names are generated, so the parser uses only that structure.

The link is rebuilt as `glassdoor.com/job-listing/j?jl=N`: the original carries tracking
and account ids. The posting page is never fetched: Glassdoor's terms forbid automated
access, so jobs keep the card's text and are flagged `needs_description`.

A card that says only "Remote" takes the alert's own place, from the subject ("... jobs in
Remote, US for you", "New jobs in Remote, US. Apply Now."), so a US-only remote alert is
filtered out as US-only.
"""

import re
from datetime import datetime
from email.message import EmailMessage
from html.parser import HTMLParser
from urllib.parse import parse_qs, urlsplit

from app.ingest.alerts.parsers.common import is_age, posted_from_age, summary
from app.ingest.base import RawPosting


class _Cards(HTMLParser):
    """Collects (tag, text) chunks inside each job link."""

    BLOCKS = {"p", "span", "td", "div", "h1", "h2", "h3", "h4", "li"}

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.cards: list[tuple[str, list[tuple[str, str]]]] = []
        self._depth = 0  # <a> nesting inside a job link
        self._stack: list[str] = []
        self._buf: list[str] = []

    def _flush(self) -> None:
        text = " ".join("".join(self._buf).split())
        if text and self.cards:
            self.cards[-1][1].append((self._stack[-1] if self._stack else "", text))
        self._buf = []

    def handle_starttag(self, tag, attrs):
        if tag == "a":
            href = dict(attrs).get("href") or ""
            if self._depth == 0 and "jobListingId=" in href:
                self.cards.append((href, []))
                self._depth = 1
                self._stack = []
            elif self._depth:
                self._depth += 1
            return
        if self._depth and tag in self.BLOCKS:
            self._flush()
            self._stack.append(tag)

    def handle_endtag(self, tag):
        if tag == "a" and self._depth:
            self._depth -= 1
            if self._depth == 0:
                self._flush()
            return
        if self._depth and tag in self.BLOCKS:
            self._flush()
            if tag in self._stack:
                del self._stack[len(self._stack) - 1 - self._stack[::-1].index(tag):]

    def handle_data(self, data):
        if self._depth:
            self._buf.append(data)


_RATING = re.compile(r"^\d(?:\.\d)?\s*★$")
# "... and 12 more jobs in Remote, US for you. Apply Now." / "New jobs in Toronto, ON. Apply Now."
_ALERT_PLACE = re.compile(r"\bjobs? in (.+?)(?: for you\b|\.\s*Apply now\b)", re.I)


class GlassdoorParser:
    board = "glassdoor"
    senders = ("glassdoor.com",)
    fetch_description = False

    def parse(self, msg: EmailMessage, received: datetime) -> list[RawPosting]:
        body = msg.get_body(("html",))
        if body is None:
            return []
        place = _ALERT_PLACE.search(str(msg.get("Subject") or ""))
        alert_place = place.group(1).strip() if place else None
        cards = _Cards()
        cards.feed(body.get_content())
        out = []
        for href, chunks in cards.cards:
            job_id = (parse_qs(urlsplit(href.replace("&amp;", "&")).query).get("jobListingId") or [""])[0]
            texts = [t for _, t in chunks if not _RATING.match(t) and t != "★"]
            spans = [t for tag, t in chunks if tag == "span" and not _RATING.match(t)]
            paras = [t for tag, t in chunks if tag == "p"]
            if not job_id.isdigit() or len(texts) < 3:
                continue
            company = spans[0] if spans else texts[0]
            rest = paras if len(paras) >= 2 else [t for t in texts if t != company]
            title, location, *more = rest
            age = next((t for t in more if is_age(t)), None)
            pay = next((t for t in more if "$" in t or "est." in t.lower() or re.search(r"\d+\s*[kK]\b", t)), None)
            easy = any(t.lower() == "easy apply" for t in more)
            remote = "remote" in location.lower()
            if location.strip().lower() == "remote" and alert_place and "remote" in alert_place.lower():
                location = alert_place  # "Remote" in a "Remote, US" alert
            out.append(RawPosting(
                title=title,
                company=company,
                description=summary("Glassdoor", title, company, location, [pay or ""]),
                url=f"https://www.glassdoor.com/job-listing/j?jl={job_id}",
                location=location,
                external_id=job_id,
                posted_at=posted_from_age(age, received),
                remote=remote,  # a card with a city and no "Remote" is on-site or hybrid
                source=self.board,
                meta={"needs_description": True, "alert": alert_place,
                      **({"salary": pay} if pay else {}), **({"easy_apply": True} if easy else {})},
            ))
        return out
