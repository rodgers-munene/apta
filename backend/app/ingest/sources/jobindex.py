"""JobIndex (jobindex.space): a deduplicated index of company career pages and job boards.

It is an MCP server (JSON-RPC over HTTP). Apta calls two tools:
- `search_jobs`, once per INGEST_SEARCH_TERMS entry: remote jobs that say Kenya-based
  applicants can apply, newest first, posted within INGEST_MAX_AGE_DAYS (its `seen_within`
  filter is much narrower than it sounds: 3 results instead of 88 when checked);
- `get_job`, only for postings about to be added (`enrich`), for the full description,
  at most JOBINDEX_MAX_DETAILS per run.

Their terms want a paid plan for heavy automated use, so the schedule runs it once a day.
"""

import itertools
import json
import logging
from dataclasses import replace
from datetime import datetime, timedelta, timezone

import httpx

from app.core.config import get_settings
from app.ingest.base import RawPosting, employment_type, parse_dt
from app.services.jobs import dedupe_key

log = logging.getLogger(__name__)
ELIGIBLE_WHY = "JobIndex: open to applicants in Kenya"


class JobIndexError(RuntimeError):
    pass


def parse_rpc(response: httpx.Response) -> dict:
    """The tool's structured result, from a JSON or an SSE (`data: {...}`) response."""
    if response.headers.get("content-type", "").startswith("application/json"):
        messages = [response.json()]
    else:
        messages = [json.loads(line[5:]) for line in response.text.splitlines() if line.startswith("data:")]
    msg = next((m for m in reversed(messages) if "result" in m or "error" in m), None)
    if msg is None:
        raise JobIndexError("no JSON-RPC result in the response")
    if "error" in msg:
        raise JobIndexError(str(msg["error"].get("message", msg["error"]))[:300])
    result = msg["result"]
    text = next((c.get("text", "") for c in result.get("content", []) if c.get("type") == "text"), "")
    if result.get("isError"):
        raise JobIndexError(text[:300] or "tool error")
    if result.get("structuredContent") is not None:
        return result["structuredContent"]
    return json.loads(text)


class JobIndexSource:
    name = "jobindex"
    description = "JobIndex: remote jobs open to Kenya-based applicants, one search per INGEST_SEARCH_TERMS entry."
    min_hours_between_runs = 24

    def __init__(self) -> None:
        self._ids = itertools.count(1)
        self._details = 0

    async def _call(self, http: httpx.AsyncClient, tool: str, arguments: dict) -> dict:
        r = await http.post(
            get_settings().jobindex_url,
            json={"jsonrpc": "2.0", "id": next(self._ids), "method": "tools/call",
                  "params": {"name": tool, "arguments": arguments}},
            headers={"Accept": "application/json, text/event-stream"},
            timeout=max(60.0, get_settings().ingest_http_timeout_s),
        )
        r.raise_for_status()
        return parse_rpc(r)

    async def fetch(self, http: httpx.AsyncClient) -> list[RawPosting]:
        self._details = 0
        settings = get_settings()
        terms = settings.ingest_search_term_list
        since = (datetime.now(timezone.utc) - timedelta(days=settings.ingest_max_age_days)).date().isoformat()
        found: dict[int, RawPosting] = {}
        # Aggregators repost one role under many ids (and new apply links): keep the first.
        seen: set[str] = set()
        failures: list[Exception] = []
        for term in terms:
            args = {"q": term, "remote": "remote", "applicant_country": "KE", "posted_after": since,
                    "sort": "recent", "limit": 50}
            try:
                data = await self._call(http, "search_jobs", args)
            except Exception as e:  # one slow search shouldn't lose the others
                log.warning("jobindex: search %r failed (%s)", term, e)
                failures.append(e)
                continue
            for j in data.get("data", {}).get("data", []):
                if j.get("id") in found or not j.get("is_open", True):
                    continue
                keys = {dedupe_key(j.get("company") or "", j.get("title") or "")}
                if j.get("apply_url"):
                    keys.add(j["apply_url"])
                if keys & seen:
                    continue
                seen |= keys
                found[j["id"]] = to_raw(j, term)
        if terms and len(failures) == len(terms):
            raise failures[-1]
        return list(found.values())

    async def enrich(self, http: httpx.AsyncClient, raw: RawPosting) -> RawPosting:
        if self._details >= get_settings().jobindex_max_details:
            return raw  # keeps the blurb, flagged needs_description
        self._details += 1
        data = (await self._call(http, "get_job", {"id": int(raw.external_id)})).get("data", {})
        postings = [p for p in data.get("postings", []) if p.get("description_text")]
        if not postings:
            return raw
        best = max(postings, key=lambda p: len(p["description_text"]))
        meta = {k: v for k, v in raw.meta.items() if k != "needs_description"}
        meta["platform"] = best.get("platform")
        return replace(raw, description=best["description_text"], meta=meta)


def to_raw(j: dict, term: str) -> RawPosting:
    countries = ", ".join(j.get("countries") or [])
    return RawPosting(
        title=j["title"],
        company=j.get("company") or "",
        description=j.get("blurb") or "",
        url=j.get("apply_url"),
        location=j.get("location") or countries or None,
        external_id=str(j["id"]),
        posted_at=parse_dt(j.get("posted_at") or j.get("first_seen_at")),
        employment_type=employment_type(j.get("employment_type")),
        remote=True,
        eligible=True,  # the search asked for applicant_country=KE
        meta={"search": term, "needs_description": True, "eligible_why": ELIGIBLE_WHY,
              **({"tags": j["tags"][:10]} if j.get("tags") else {})},
    )
