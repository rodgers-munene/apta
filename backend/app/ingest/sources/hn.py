"""Hacker News "Ask HN: Who is hiring?": the newest monthly thread, through the Algolia API.

Each top-level comment is one company. By convention the first line is
"Company | Role | Location | REMOTE/ONSITE | ...", which is all the structure there is,
so comments that don't follow it are skipped.
"""

import html
import re

import httpx

from app.ingest.base import RawPosting, employment_type, parse_dt

SEARCH = "https://hn.algolia.com/api/v1/search_by_date"
ITEM = "https://hn.algolia.com/api/v1/items/{id}"
_ROLE = re.compile(
    r"engineer|developer|programmer|scientist|architect|designer|devops|\bsre\b|analyst|manager|lead\b|"
    r"head of|director|consultant|founding|intern|cto\b|researcher|specialist|administrator|full[- ]?stack|"
    r"backend|frontend|roles?\b|positions?\b",
    re.I,
)
_CLOSED = re.compile(r"no longer (hiring|taking|accepting)|position(s)? (has|have been|is) filled|\bclosed\b", re.I)
_WORK_MODE = re.compile(r"\b(remote|onsite|on-site|hybrid|in[- ]office)\b", re.I)
_TYPE = re.compile(r"\b(full[- ]?time|part[- ]?time|contract(or)?|intern(ship)?|freelance)\b", re.I)


def _plain(fragment: str) -> str:
    return " ".join(html.unescape(re.sub(r"<[^>]+>", " ", fragment)).split())


def parse_comment(c: dict) -> RawPosting | None:
    text = c.get("text") or ""
    if not text:
        return None  # deleted
    paragraphs = re.split(r"<p>", text)
    header = next((p for p in paragraphs[:3] if p.count("|") >= 1 and not _CLOSED.search(_plain(p))), None)
    if header is None or _CLOSED.search(_plain(paragraphs[0])):
        return None
    parts = [_plain(p) for p in header.split("|")]
    parts = [p for p in parts if p]
    if len(parts) < 2:
        return None
    company = re.sub(r"\s*\([^)]*\)", "", parts[0]).strip() or parts[0]
    rest = parts[1:]
    # Long parts are prose that ran on from the header line, not a role.
    title = next(
        (p for p in rest if len(p) <= 120 and _ROLE.search(p) and not _WORK_MODE.fullmatch(p.split(" (")[0].strip())),
        None,
    )
    others = [p[:80] for p in rest if p != title]
    remote_parts = [p for p in others if re.search(r"\bremote\b", p, re.I)]
    onsite = any(re.search(r"\b(onsite|on-site|hybrid|in[- ]office)\b", p, re.I) for p in others)
    if remote_parts:
        location, remote = " | ".join(remote_parts), True
    else:
        places = [p for p in others if not _TYPE.search(p) and not re.search(r"[$€£]|\d+k\b", p, re.I)]
        location, remote = (" | ".join(places) or None), (False if onsite or places else None)
    kind = next((m.group(0) for p in others if (m := _TYPE.search(p))), None)
    return RawPosting(
        title=title or "Open roles (see the post)",
        company=company,
        description=text,
        url=f"https://news.ycombinator.com/item?id={c['id']}",
        location=location,
        external_id=str(c["id"]),
        posted_at=parse_dt(c.get("created_at")),
        employment_type=employment_type(kind),
        remote=remote,
        meta={"hn_header": " | ".join(parts)[:300]},
    )


class HNHiringSource:
    name = "hn_hiring"
    description = 'Hacker News "Who is hiring?": the newest monthly thread (Algolia API).'
    min_hours_between_runs = 12  # one thread a month; new comments trickle in

    async def fetch(self, http: httpx.AsyncClient) -> list[RawPosting]:
        r = await http.get(SEARCH, params={"tags": "story,author_whoishiring", "hitsPerPage": 10})
        r.raise_for_status()
        thread = next((h for h in r.json().get("hits", []) if h.get("title", "").startswith("Ask HN: Who is hiring?")), None)
        if thread is None:
            return []
        r = await http.get(ITEM.format(id=thread["objectID"]))
        r.raise_for_status()
        out = []
        for c in r.json().get("children", []):
            if p := parse_comment(c):
                p.meta["hn_thread"] = thread.get("title")
                out.append(p)
        return out
