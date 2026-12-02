"""Google job search alerts (notify-noreply@google.com, "2 new jobs for ‘tech jobs in Meru’ - 20 Nov").

Each job is one link wrapping a card: a letter or logo, then the title, company, location,
"via <site>" (the board Google found it on), and chips, each after an icon whose alt text
says what it is ("Time icon" 30 Nov, "Work icon" Full-time).

The link is a `notifications.googleapis.com/email/redirect` whose `r` parameter is the
zlib-compressed, base64 target: a Google Jobs search whose `jbaud` parameter (base64
protobuf) holds the job's id (`htidocid`). The job is stored with a Google Jobs link to that
id. Google's pages are never fetched (its terms forbid automated access), so jobs keep the
card's text and are flagged `needs_description`; the "via" site is in `meta["via"]`.

Google shows a "Work from home" chip on remote jobs, so a card without one is on-site.
"""

import base64
import hashlib
import re
import zlib
from datetime import datetime, timedelta
from email.message import EmailMessage
from html.parser import HTMLParser
from urllib.parse import parse_qs, quote_plus, urlsplit

from app.ingest.alerts.parsers.common import posted_from_age, summary
from app.ingest.base import RawPosting


class _Cards(HTMLParser):
    """Collects text chunks and icon labels ("img:<alt>") inside each redirect link."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.cards: list[tuple[str, list[str]]] = []
        self._in = False
        self._buf: list[str] = []

    def _flush(self) -> None:
        text = " ".join("".join(self._buf).split())
        if text and self._in:
            self.cards[-1][1].append(text)
        self._buf = []

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "a":
            self._in = "/email/redirect" in (a.get("href") or "")
            if self._in:
                self.cards.append((a["href"], []))
            return
        if not self._in:
            return
        self._flush()
        if tag == "img" and a.get("alt"):
            self.cards[-1][1].append("img:" + a["alt"])

    def handle_endtag(self, tag):
        self._flush()
        if tag == "a":
            self._in = False

    def handle_data(self, data):
        if self._in:
            self._buf.append(data)


_DOCID = re.compile(rb"[A-Za-z0-9_+/-]{16,}={0,2}")
_DAY = re.compile(r"^(\d{1,2}) ([A-Z][a-z]{2})$")
_AGO = re.compile(r"^(\d+)\s*(day|hour|minute)s? ago$", re.I)
_QUERY = re.compile(r"for ‘(.+?)’|for '(.+?)'")
_KINDS = {"full-time", "part-time", "contractor", "internship", "temporary", "volunteer", "per diem"}


def _b64(s: str) -> bytes:
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


def target(href: str) -> dict[str, str]:
    """The Google Jobs search a redirect link points to, as its query parameters."""
    r = (parse_qs(urlsplit(href).query).get("r") or [""])[0]
    try:
        url = zlib.decompress(_b64(r)).decode()
    except (ValueError, zlib.error, UnicodeDecodeError):
        return {}
    return {k: v[0] for k, v in parse_qs(urlsplit(url).query).items()}


def docid(jbaud: str) -> str | None:
    try:
        raw = _b64(jbaud)
    except ValueError:
        return None
    m = _DOCID.search(raw)
    return m.group(0).decode() if m else None


def posted(chip: str | None, received: datetime) -> datetime | None:
    """ "30 Nov" (the most recent such day, up to the email's) or "3 days ago"."""
    if not chip:
        return None
    if m := _DAY.match(chip):
        for year in (received.year, received.year - 1):
            try:
                day = datetime.strptime(f"{m.group(1)} {m.group(2)} {year}", "%d %b %Y").replace(tzinfo=received.tzinfo)
            except ValueError:
                return None
            if day.date() <= received.date():
                return day
        return None
    if m := _AGO.match(chip):
        n, unit = int(m.group(1)), m.group(2).lower()
        return received - (timedelta(days=n) if unit == "day" else timedelta(hours=n) if unit == "hour"
                           else timedelta(minutes=n))
    return posted_from_age(chip, received)


class GoogleJobsParser:
    board = "google"
    senders = ("google.com",)
    fetch_description = False

    def parse(self, msg: EmailMessage, received: datetime) -> list[RawPosting]:
        body = msg.get_body(("html",))
        if body is None:
            return []
        q = _QUERY.search(str(msg.get("Subject") or ""))
        alert = (q.group(1) or q.group(2)) if q else None
        cards = _Cards()
        cards.feed(body.get_content())
        out = []
        for href, chunks in cards.cards:
            via_at = next((i for i, c in enumerate(chunks) if c.startswith("via ")), None)
            if via_at is None:
                continue  # the alert's header, "Explore jobs", "Manage alerts"
            head = [c for c in chunks[:via_at] if not c.startswith("img:")]
            if head and (len(head[0]) == 1 or head[0] == "Logo"):
                head = head[1:]  # the letter or logo
            if len(head) < 2:
                continue
            title, company, location = head[0], head[1], (head[2] if len(head) > 2 else None)
            via, chips, icon = chunks[via_at][4:], {}, None
            extra: list[str] = []
            for c in chunks[via_at + 1:]:
                if c.startswith("img:"):
                    icon = c[4:].lower()
                elif icon:
                    chips[icon], icon = c, None
                elif not chips:
                    via += " " + c  # a long "via" line split in two
                else:
                    extra.append(c)
            when = chips.pop("time icon", None)
            kind = chips.pop("work icon", None)
            if kind and kind.lower() not in _KINDS:
                extra.append(kind)
                kind = None
            extra += list(chips.values())
            remote = any(re.search(r"work from home|remote", c, re.I) for c in extra)
            t = target(href)
            job_id = docid(t.get("jbaud", "")) or hashlib.sha1(
                f"{title}|{company}|{location}".lower().encode()).hexdigest()[:16]
            search = quote_plus(f"{title} {company}")
            out.append(RawPosting(
                title=title,
                company=company,
                description=summary("Google Jobs", title, company, location,
                                    [f"Found by Google on {via}", ", ".join(x for x in [kind, *extra] if x)]),
                url=f"https://www.google.com/search?q={search}&ibp=htl;jobs#htivrt=jobs&htidocid={quote_plus(job_id)}",
                location=location,
                external_id=job_id,
                posted_at=posted(when, received),
                remote=remote,
                source=self.board,
                meta={"needs_description": True, "alert": alert, "via": via,
                      **({"employment_type": kind} if kind else {}), **({"chips": extra} if extra else {})},
            ))
        return out
