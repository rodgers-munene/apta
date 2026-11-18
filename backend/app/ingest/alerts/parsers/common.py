"""Helpers shared by the alert parsers."""

import re
from collections.abc import Sequence
from datetime import datetime, timedelta

_AGE = re.compile(r"^(?:(\d+)\s*([dh])\+?|just posted|today|new)$", re.I)


def posted_from_age(age: str | None, received: datetime) -> datetime | None:
    """ "4d", "30d+", "12h", "Just posted" -> a datetime, counted back from when the email arrived."""
    m = _AGE.match((age or "").strip())
    if not m:
        return None
    if not m.group(1):
        return received
    n = int(m.group(1))
    return received - (timedelta(days=n) if m.group(2).lower() == "d" else timedelta(hours=n))


def is_age(text: str) -> bool:
    return bool(_AGE.match(text.strip()))


def summary(board: str, title: str, company: str, location: str | None, extra: Sequence[str] = ()) -> str:
    """The job's description until the real one is pasted: what the alert said, and what to do."""
    lines = [f"{title} at {company}"] + ([location] if location else []) + [x for x in extra if x]
    return "\n".join(lines) + (
        f"\n\n(From a {board} job alert, which has no description. "
        "Open the posting link and paste the description here.)"
    )
