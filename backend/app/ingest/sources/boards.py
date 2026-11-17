"""Remote job boards with public feeds: Remotive, RemoteOK, Arbeitnow, We Work Remotely, Working Nomads.

Each is one request (WWR: one per category feed) and needs no account. Their terms ask for
light use and credit: Apta is private, keeps each posting's link, and runs a few times a day.
"""

import re
import xml.etree.ElementTree as ET
from email.utils import parsedate_to_datetime

import httpx

from app.ingest.base import RawPosting, employment_type, fix_mojibake, parse_dt


async def get_json(http: httpx.AsyncClient, url: str, **params):
    r = await http.get(url, params=params or None)
    r.raise_for_status()
    return r.json()


class RemotiveSource:
    name = "remotive"
    description = "Remotive: remote software-development jobs (public API; listings are 24 h delayed)."
    url = "https://remotive.com/api/remote-jobs"
    min_hours_between_runs = 6  # they ask for at most 4 requests a day

    async def fetch(self, http: httpx.AsyncClient) -> list[RawPosting]:
        data = await get_json(http, self.url, category="software-dev")
        return [
            RawPosting(
                title=j["title"],
                company=j["company_name"],
                description=j.get("description") or "",
                url=j.get("url"),
                location=j.get("candidate_required_location") or None,
                external_id=str(j["id"]),
                posted_at=parse_dt(j.get("publication_date")),
                employment_type=employment_type(j.get("job_type")),
                remote=True,
                meta={"salary": j["salary"]} if j.get("salary") else {},
            )
            for j in data.get("jobs", [])
        ]


class RemoteOKSource:
    name = "remoteok"
    description = "Remote OK: all remote jobs (public API)."
    url = "https://remoteok.com/api"

    async def fetch(self, http: httpx.AsyncClient) -> list[RawPosting]:
        data = await get_json(http, self.url)
        out = []
        for j in data:
            if not isinstance(j, dict) or "id" not in j or "position" not in j:
                continue  # the first item is their legal notice
            out.append(
                RawPosting(
                    title=fix_mojibake(j["position"]),
                    company=fix_mojibake(j.get("company")),
                    description=fix_mojibake(j.get("description")),
                    url=j.get("url"),
                    location=fix_mojibake(j.get("location")) or None,
                    external_id=str(j["id"]),
                    posted_at=parse_dt(j.get("date") or j.get("epoch")),
                    remote=True,
                )
            )
        return out


class ArbeitnowSource:
    name = "arbeitnow"
    description = "Arbeitnow: newest 300 jobs, mostly Europe; only remote ones survive the Kenya check."
    url = "https://www.arbeitnow.com/api/job-board-api"

    async def fetch(self, http: httpx.AsyncClient) -> list[RawPosting]:
        data = await get_json(http, self.url)
        out = []
        for j in data.get("data", []):
            location = j.get("location") or ""
            # Their `remote` flag misses "Remote (within Germany)"; the text rules still see "Germany".
            remote = bool(j.get("remote")) or "remote" in location.lower()
            types = j.get("job_types") or []
            out.append(
                RawPosting(
                    title=j["title"],
                    company=j["company_name"],
                    description=j.get("description") or "",
                    url=j.get("url"),
                    location=location or None,
                    external_id=j.get("slug"),
                    posted_at=parse_dt(j.get("created_at")),
                    employment_type=employment_type(types[0]) if types else None,
                    remote=remote,
                )
            )
        return out


class WeWorkRemotelySource:
    name = "weworkremotely"
    description = "We Work Remotely: programming, back-end, full-stack and DevOps feeds (RSS)."
    feeds = (
        "https://weworkremotely.com/categories/remote-programming-jobs.rss",
        "https://weworkremotely.com/categories/remote-back-end-programming-jobs.rss",
        "https://weworkremotely.com/categories/remote-full-stack-programming-jobs.rss",
        "https://weworkremotely.com/categories/remote-devops-sysadmin-jobs.rss",
    )

    async def fetch(self, http: httpx.AsyncClient) -> list[RawPosting]:
        out: dict[str, RawPosting] = {}
        for feed in self.feeds:
            r = await http.get(feed)
            r.raise_for_status()
            for p in parse_wwr(r.text):
                out.setdefault(p.external_id or p.url or p.title, p)  # the feeds overlap
        return list(out.values())


def parse_wwr(xml_text: str) -> list[RawPosting]:
    out = []
    for item in ET.fromstring(xml_text).iter("item"):
        text = lambda tag: (item.findtext(tag) or "").strip()  # noqa: E731
        company, _, title = text("title").partition(": ")
        if not title:  # no "Company: " prefix
            company, title = "", company
        posted = None
        if text("pubDate"):
            try:
                posted = parsedate_to_datetime(text("pubDate"))
            except (TypeError, ValueError):
                posted = None
        out.append(
            RawPosting(
                title=title,
                company=company,
                description=text("description"),
                url=text("link") or text("guid") or None,
                location=text("region") or None,
                external_id=text("guid") or text("link") or None,
                posted_at=posted,
                remote=True,
                meta={"category": text("category")} if text("category") else {},
            )
        )
    return out


class WorkingNomadsSource:
    name = "workingnomads"
    description = "Working Nomads: recent remote jobs (public JSON feed)."
    url = "https://www.workingnomads.com/api/exposed_jobs/"

    async def fetch(self, http: httpx.AsyncClient) -> list[RawPosting]:
        data = await get_json(http, self.url)
        out = []
        for j in data:
            url = j.get("url") or ""
            m = re.search(r"/job/go/(\d+)", url)
            out.append(
                RawPosting(
                    title=j["title"],
                    company=j.get("company_name") or "",
                    description=j.get("description") or "",
                    url=url or None,
                    location=j.get("location") or None,
                    external_id=m.group(1) if m else None,
                    posted_at=parse_dt(j.get("pub_date")),
                    remote=True,
                    meta={"category": j["category_name"]} if j.get("category_name") else {},
                )
            )
        return out
