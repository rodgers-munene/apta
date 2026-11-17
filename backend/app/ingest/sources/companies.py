"""Company job boards: Greenhouse, Lever, Ashby and Workable, from their public JSON feeds.

The companies to watch are in INGEST_COMPANIES_FILE (default data/companies.json,
gitignored; see data/companies.example.json):

    {"greenhouse": ["gitlab"], "lever": [{"slug": "acme", "name": "Acme"}], "ashby": [], "workable": []}

An entry is the board's slug (the part of the board URL after the platform's domain) or
{"slug", "name"} when the board doesn't say the company's name. One company failing is
logged and skipped; the source fails only if every company does.
"""

import html
import json
import logging
from pathlib import Path

import httpx

from app.core.config import get_settings
from app.ingest.base import RawPosting, employment_type, parse_dt

log = logging.getLogger(__name__)
BACKEND_DIR = Path(__file__).resolve().parents[3]


def load_companies(platform: str) -> list[dict]:
    path = Path(get_settings().ingest_companies_file)
    path = path if path.is_absolute() else BACKEND_DIR / path
    if not path.exists():
        return []
    entries = json.loads(path.read_text()).get(platform, [])
    out = []
    for e in entries:
        e = {"slug": e} if isinstance(e, str) else dict(e)
        e.setdefault("name", e["slug"].replace("-", " ").replace("_", " ").title())
        out.append(e)
    return out


class _CompanyBoards:
    name = ""
    description = ""

    async def fetch(self, http: httpx.AsyncClient) -> list[RawPosting]:
        companies = load_companies(self.name)
        if not companies:
            log.info("%s: no companies listed in %s", self.name, get_settings().ingest_companies_file)
            return []
        out, failures = [], []
        for c in companies:
            try:
                r = await http.get(self.board_url(c["slug"]))
                r.raise_for_status()
                out += self.parse(r.json(), c)
            except Exception as e:
                log.warning("%s: %s failed (%s)", self.name, c["slug"], e)
                failures.append(e)
        if len(failures) == len(companies):
            raise failures[-1]
        return out

    def board_url(self, slug: str) -> str:
        raise NotImplementedError

    def parse(self, data, company: dict) -> list[RawPosting]:
        raise NotImplementedError


class GreenhouseSource(_CompanyBoards):
    name = "greenhouse"
    description = "Greenhouse job boards of the companies in companies.json."

    def board_url(self, slug: str) -> str:
        return f"https://boards-api.greenhouse.io/v1/boards/{slug}/jobs?content=true"

    def parse(self, data, company):
        return [
            RawPosting(
                title=j["title"],
                company=j.get("company_name") or company["name"],
                description=html.unescape(j.get("content") or ""),  # Greenhouse escapes its HTML
                url=j.get("absolute_url"),
                location=(j.get("location") or {}).get("name"),
                external_id=str(j["id"]),
                posted_at=parse_dt(j.get("first_published") or j.get("updated_at")),
            )
            for j in data.get("jobs", [])
        ]


_WORKPLACE = {"remote": True, "onsite": False, "on-site": False, "hybrid": False}


class LeverSource(_CompanyBoards):
    name = "lever"
    description = "Lever job boards of the companies in companies.json."

    def board_url(self, slug: str) -> str:
        return f"https://api.lever.co/v0/postings/{slug}?mode=json"

    def parse(self, data, company):
        out = []
        for j in data:
            cats = j.get("categories") or {}
            body = [j.get("description") or ""]
            for lst in j.get("lists") or []:
                body.append(f"<h3>{lst.get('text', '')}</h3><ul>{lst.get('content', '')}</ul>")
            body.append(j.get("additional") or "")
            locations = cats.get("allLocations") or ([cats["location"]] if cats.get("location") else [])
            out.append(
                RawPosting(
                    title=j["text"],
                    company=company["name"],
                    description="".join(body),
                    url=j.get("hostedUrl"),
                    location="; ".join(locations) or None,
                    external_id=j.get("id"),
                    posted_at=parse_dt(j.get("createdAt")),
                    employment_type=employment_type(cats.get("commitment")),
                    remote=_WORKPLACE.get((j.get("workplaceType") or "").lower()),
                )
            )
        return out


class AshbySource(_CompanyBoards):
    name = "ashby"
    description = "Ashby job boards of the companies in companies.json."

    def board_url(self, slug: str) -> str:
        return f"https://api.ashbyhq.com/posting-api/job-board/{slug}?includeCompensation=false"

    def parse(self, data, company):
        out = []
        for j in data.get("jobs", []):
            if j.get("isListed") is False:
                continue
            locations = [j.get("location")] + [s.get("location") for s in j.get("secondaryLocations") or []]
            mode = (j.get("workplaceType") or "").lower().replace("onsite", "on-site")
            remote = True if j.get("isRemote") or mode == "remote" else _WORKPLACE.get(mode)
            out.append(
                RawPosting(
                    title=j["title"],
                    company=company["name"],
                    description=j.get("descriptionHtml") or j.get("descriptionPlain") or "",
                    url=j.get("jobUrl"),
                    location="; ".join(loc for loc in locations if loc) or None,
                    external_id=j.get("id"),
                    posted_at=parse_dt(j.get("publishedAt")),
                    employment_type=employment_type(j.get("employmentType")),
                    remote=remote,
                )
            )
        return out


class WorkableSource(_CompanyBoards):
    name = "workable"
    description = "Workable job boards of the companies in companies.json."

    def board_url(self, slug: str) -> str:
        return f"https://apply.workable.com/api/v1/widget/accounts/{slug}?details=true"

    def parse(self, data, company):
        out = []
        for j in data.get("jobs", []):
            places = [
                ", ".join(x for x in (loc.get("city"), loc.get("country")) if x)
                for loc in j.get("locations") or []
                if not loc.get("hidden")
            ] or [", ".join(x for x in (j.get("city"), j.get("country")) if x)]
            out.append(
                RawPosting(
                    title=j["title"],
                    company=data.get("name") or company["name"],
                    description=j.get("description") or "",
                    url=j.get("url") or j.get("shortlink"),
                    location="; ".join(p for p in places if p) or None,
                    external_id=j.get("shortcode"),
                    posted_at=parse_dt(j.get("published_on") or j.get("created_at")),
                    employment_type=employment_type(j.get("employment_type")),
                    remote=True if j.get("telecommuting") else False,
                )
            )
        return out
