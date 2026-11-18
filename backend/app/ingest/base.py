import re
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Protocol

import httpx

from app.models.job import RemoteScope


@dataclass
class RawPosting:
    """One posting as a source gives it, before cleaning. Only title and company are required."""

    title: str
    company: str
    description: str = ""  # HTML or plain text
    url: str | None = None
    location: str | None = None  # the source's own location text, as shown on the posting
    external_id: str | None = None  # the source's own id, if it has one
    posted_at: datetime | None = None
    employment_type: str | None = None  # full_time | part_time | contract | internship | ...
    remote_scope: RemoteScope | None = None  # set only when the source knows better than the text rules
    remote: bool | None = None  # the source's own remote flag (False = on-site/hybrid)
    eligible: bool | None = None  # the source says Kenya-based applicants can (True) or can't (False) apply
    meta: dict[str, Any] = field(default_factory=dict)  # anything worth keeping for the "why"
    # The job's `source` when it isn't the adapter's name: the `alerts` adapter reads many
    # boards' emails, and each job is stored under its board ("glassdoor", "linkedin"...).
    source: str | None = None


class Source(Protocol):
    """A job source. `fetch` returns everything new-ish; the runner handles duplicates.

    Optional, looked up with getattr:
    - `min_hours_between_runs` (float): scheduled runs skip the source until this long after
      its last successful run (manual runs always go).
    - `async enrich(http, raw) -> RawPosting`: called only for postings about to be added,
      e.g. to fetch the full description. A failure keeps the posting as fetched.
    - `bind(session_factory)`: called before `fetch`, for a source that keeps its own state
      in the database (the alert emails already read).
    - `async after_run(session, report)`: called after a real (not dry) run's inserts, in the
      same transaction, so the source's own records commit together with the jobs.
    """

    name: str  # short and stable: it is stored in jobs.source and ingest_runs.source
    description: str

    async def fetch(self, http: httpx.AsyncClient) -> list[RawPosting]: ...


# --- helpers for adapters -----------------------------------------------------------------


def parse_dt(value: Any) -> datetime | None:
    """ISO strings (with or without zone), unix seconds or milliseconds -> aware UTC datetime."""
    if value in (None, ""):
        return None
    try:
        if isinstance(value, int | float) or (isinstance(value, str) and value.strip().isdigit()):
            n = float(value)
            dt = datetime.fromtimestamp(n / 1000 if n > 1e11 else n, tz=timezone.utc)
        else:
            dt = datetime.fromisoformat(str(value).strip().replace("Z", "+00:00"))
    except (ValueError, OverflowError, OSError):
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


# A UTF-8 lead byte (as Latin-1/cp1252) followed by a continuation byte: "Ã¼", "â\x80\x94", "â€™".
_MOJIBAKE = re.compile("[\u00c2-\u00f4][\u0080-\u00bf\u20ac\u201a-\u2122\u0152\u0153\u0160\u0161\u0178\u017d\u017e\u0192\u02c6\u02dc]")


def fix_mojibake(text: str | None) -> str:
    """UTF-8 text that was decoded as Latin-1 somewhere upstream ("MÃ¼nchen" -> "München")."""
    text = text or ""
    if not _MOJIBAKE.search(text):
        return text
    try:
        return text.encode("latin-1").decode("utf-8")
    except (UnicodeEncodeError, UnicodeDecodeError):
        try:
            return text.encode("cp1252").decode("utf-8")
        except (UnicodeEncodeError, UnicodeDecodeError):
            return text


_EMPLOYMENT = {
    "full_time": "full_time", "fulltime": "full_time", "full time": "full_time", "full-time": "full_time",
    "permanent": "full_time", "regular full time (salary)": "full_time", "regular": "full_time",
    "part_time": "part_time", "parttime": "part_time", "part time": "part_time", "part-time": "part_time",
    "contract": "contract", "contractor": "contract", "freelance": "contract", "temporary": "contract",
    "temp": "contract", "internship": "internship", "intern": "internship", "working student": "internship",
}


def employment_type(value: str | None) -> str | None:
    if not value:
        return None
    key = " ".join(str(value).lower().replace("_", " ").split())
    return _EMPLOYMENT.get(key) or _EMPLOYMENT.get(key.replace(" ", "_")) or key.replace(" ", "_")[:30]
