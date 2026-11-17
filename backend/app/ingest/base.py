from dataclasses import dataclass, field
from datetime import datetime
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
    location: str | None = None
    external_id: str | None = None  # the source's own id, if it has one
    posted_at: datetime | None = None
    employment_type: str | None = None  # full_time | part_time | contract | internship | ...
    remote_scope: RemoteScope | None = None
    meta: dict[str, Any] = field(default_factory=dict)  # anything worth keeping for the "why"


class Source(Protocol):
    """A job source. `fetch` returns everything new-ish; the runner handles duplicates."""

    name: str  # short and stable: it is stored in jobs.source and ingest_runs.source
    description: str

    async def fetch(self, http: httpx.AsyncClient) -> list[RawPosting]: ...
