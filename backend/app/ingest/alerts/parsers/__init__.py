"""One parser per alert sender. Add a parser here (with a scrubbed fixture test) to read a new board.

A parser knows its sender domains, turns one email into postings, and says whether the
board's posting pages may be fetched for the full description (`fetch_description`).
Boards that forbid automated access (LinkedIn, Glassdoor, Wellfound, Google) keep the alert's short text and
are flagged `needs_description`; pasting the description into the job fills it in.
"""

import re
from collections.abc import Sequence
from datetime import datetime
from email.message import EmailMessage
from email.utils import getaddresses
from typing import Protocol

from app.ingest.alerts.parsers.glassdoor import GlassdoorParser
from app.ingest.alerts.parsers.google import GoogleJobsParser
from app.ingest.alerts.parsers.myjobmag import MyJobMagParser
from app.ingest.alerts.parsers.wellfound import WellfoundParser
from app.ingest.base import RawPosting


class AlertParser(Protocol):
    board: str  # stored as the job's source
    senders: tuple[str, ...]  # sender domains, e.g. ("glassdoor.com",)
    fetch_description: bool  # may the posting page be fetched for the description?

    def parse(self, msg: EmailMessage, received: datetime) -> list[RawPosting]: ...


PARSERS: Sequence[AlertParser] = (GlassdoorParser(), WellfoundParser(), GoogleJobsParser(), MyJobMagParser())

# The original sender inside a forwarded message ("From: Glassdoor <noreply@glassdoor.com>").
_FORWARDED_FROM = re.compile(r"From:\s*(?:<[^>]*>|[^<\n]){0,120}?<?([\w.+-]+@[\w-]+(?:\.[\w-]+)+)>?", re.I)


def sender_domains(msg: EmailMessage) -> list[str]:
    """Domains the alert may come from: the headers, then a forwarded message's own From line."""
    addrs = [a for _, a in getaddresses([str(v) for k in ("From", "Sender", "Reply-To") for v in msg.get_all(k) or []])]
    body = msg.get_body(("html", "plain"))
    if body is not None:
        text = re.sub(r"<[^>]+>", " ", body.get_content())
        if m := _FORWARDED_FROM.search(text[text.lower().find("forwarded message"):] if "forwarded message" in
                                       text.lower() else ""):
            addrs.append(m.group(1))
    return [a.rsplit("@", 1)[1].lower() for a in addrs if "@" in a]


def parser_for(msg: EmailMessage) -> AlertParser | None:
    for domain in sender_domains(msg):
        for p in PARSERS:
            if any(domain == s or domain.endswith("." + s) for s in p.senders):
                return p
    return None


def by_board(board: str) -> AlertParser | None:
    return next((p for p in PARSERS if p.board == board), None)
