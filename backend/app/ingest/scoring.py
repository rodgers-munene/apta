"""The pre-filter: a 0-100 score for each ingested posting, from the CV and the search preferences
(saved on the Settings page, else data/search.json). No LLM.

Five parts, weighted (search.json `weights`, default 40/25/15/10/10):

    skills     tech terms in the posting that the CV has; required ones count double nice-to-haves
    title      how close the title is to `target_titles` (or the CV's own titles)
    seniority  the level in the title against `levels`, and "N+ years" against your experience
    freshness  posted within 3 days = full marks, falling to half at 14 days
    remote     open to Kenya = full marks, unclear = half (not open is filtered before this)

Hard filters (blocked titles and keywords, companies to skip, employment types, oldest posting)
reject a posting whatever its score. Rejected postings are still stored, as `rejected` with the
reasons in ingest_meta, so a wrong call can be undone from the queue and the threshold tuned.

Without data/search.json the threshold is 0: every posting is scored and queued.
"""

import json
import logging
import re
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from app.core.config import get_settings
from app.models.job import RemoteScope
from app.schemas.master_cv import MasterCVData
from app.services.jobs import dedupe_key

log = logging.getLogger(__name__)
BACKEND_DIR = Path(__file__).resolve().parents[2]

Level = Literal["intern", "junior", "mid", "senior", "lead"]
LEVELS: tuple[Level, ...] = ("intern", "junior", "mid", "senior", "lead")


class SearchFileError(Exception):
    """data/search.json exists but can't be used."""


# --- search.json -------------------------------------------------------------------------


class EmploymentTypes(BaseModel):
    model_config = ConfigDict(extra="forbid")

    full_time: bool = True
    part_time: bool = True
    contract: bool = True
    internship: bool = True


class Weights(BaseModel):
    model_config = ConfigDict(extra="forbid")

    skills: float = Field(40, ge=0)
    title: float = Field(25, ge=0)
    seniority: float = Field(15, ge=0)
    freshness: float = Field(10, ge=0)
    remote: float = Field(10, ge=0)


class SearchPrefs(BaseModel):
    """data/search.json. Keys starting with "_" are comments."""

    model_config = ConfigDict(extra="forbid")

    threshold: int = Field(0, ge=0, le=100, description="Postings scoring below this are rejected.")
    target_titles: list[str] = Field(default_factory=list, description="Empty = the CV's own job titles.")
    levels: list[Level] = Field(default_factory=lambda: ["mid", "senior"])
    years_experience: float | None = Field(None, ge=0, description="None = counted from the CV's dates.")
    blocked_titles: list[str] = Field(default_factory=list, description="Phrases that reject a title.")
    blocked_keywords: list[str] = Field(default_factory=list, description="Words that reject a posting.")
    skip_companies: list[str] = Field(default_factory=list)
    remote_only: bool = Field(False, description="Reject on-site and hybrid jobs, wherever they are.")
    onsite_locations: list[str] = Field(
        default_factory=list,
        description="Cities or countries, besides Kenya, where on-site or hybrid jobs suit you.",
    )
    max_age_days: int | None = Field(None, ge=1)
    employment_types: EmploymentTypes = Field(default_factory=EmploymentTypes)
    extra_skills: list[str] = Field(default_factory=list, description="Count as CV skills.")
    ignore_skills: list[str] = Field(default_factory=list, description="CV skills not to count.")
    weights: Weights = Field(default_factory=Weights)


def search_file() -> Path:
    path = Path(get_settings().ingest_search_file)
    return path if path.is_absolute() else BACKEND_DIR / path


def load_prefs(path: Path | None = None) -> SearchPrefs:
    """The saved search preferences (Settings page), else data/search.json, else the defaults.

    The file is the admin's fallback only; another user without saved preferences gets the
    defaults. With `path`, that file only.
    """
    if path is None and (saved := get_settings.document("search")) is not None:
        try:
            return SearchPrefs.model_validate(saved)
        except ValidationError as e:
            raise SearchFileError(f"the saved search preferences are invalid: {e}") from e
    if path is None and not get_settings.uses_files():
        return SearchPrefs()
    path = path or search_file()
    if not path.exists():
        log.info("no %s: postings are scored, but none is rejected (threshold 0)", path.name)
        return SearchPrefs()
    try:
        raw = json.loads(path.read_text())
        if not isinstance(raw, dict):
            raise SearchFileError(f"{path.name}: expected a JSON object")
        return SearchPrefs.model_validate({k: v for k, v in raw.items() if not k.startswith("_")})
    except (json.JSONDecodeError, ValidationError) as e:
        raise SearchFileError(f"{path.name} is invalid: {e}") from e


# --- tech terms -----------------------------------------------------------------------------

# Canonical name -> pattern. Lower-case patterns match any case; ones with capitals are
# matched case-sensitively, because the word is also ordinary English ("Go", "REST", "React").
_VOCAB: dict[str, str] = {
    "Python": "python", "Django": "django", "Flask": "flask", "FastAPI": "fastapi", "Celery": "celery",
    "Java": r"java(?!\s*script)", "Kotlin": "kotlin", "Spring": r"Spring(?: Boot)?", "Scala": "scala",
    "Go": r"golang|Golang|Go(?=\s?[,/)]| (?:and|or|developer|engineer|programming|language)\b)|(?<=[,/(] )Go|(?<=[,/(])Go|(?<=in )Go(?=[\s.,]|$)", "Rust": r"Rust", "C++": r"c\+\+", "C#": r"c#|csharp",
    ".NET": r"\.net|dotnet", "Ruby": r"Ruby", "Rails": r"Rails|RoR", "PHP": "php", "Laravel": "laravel",
    "JavaScript": r"javascript|ecmascript", "TypeScript": "typescript", "Node.js": r"node\.?js",
    "Express": r"Express(?:\.js)?", "React": r"React(?:\.?js)?", "React Native": "react native",
    "Next.js": r"next\.?js", "Vue": r"vue(?:\.?js)?", "Angular": "angular", "Svelte": "svelte",
    "HTML": "html5?", "CSS": "css3?", "Tailwind": "tailwind(?:css)?", "GraphQL": "graphql",
    "REST": r"REST(?:ful)?|restful", "gRPC": "grpc", "SQL": "sql", "PostgreSQL": r"postgres(?:ql)?",
    "MySQL": "mysql", "SQLite": "sqlite", "MongoDB": r"mongo(?:db)?", "Redis": "redis",
    "Elasticsearch": r"elastic\s?search", "Kafka": "kafka", "RabbitMQ": "rabbitmq", "dbt": "dbt",
    "Airflow": "airflow", "Spark": r"Spark|PySpark|pyspark", "pandas": "pandas", "NumPy": "numpy",
    "PyTorch": "pytorch", "TensorFlow": "tensorflow", "scikit-learn": r"scikit[- ]learn|sklearn",
    "LLMs": r"llms?|large language models?", "Machine learning": r"machine learning|\bml\b",
    "AWS": r"aws|amazon web services", "GCP": r"gcp|google cloud", "Azure": "azure",
    "Docker": "docker", "Kubernetes": r"kubernetes|k8s", "Terraform": "terraform", "Ansible": "ansible",
    "Linux": "linux", "CI/CD": r"ci\s*/\s*cd|continuous integration", "GitHub Actions": "github actions",
    "Jenkins": "jenkins", "Microservices": r"micro-?services", "Serverless": "serverless",
    "Flutter": "flutter", "Dart": r"Dart", "Swift": r"Swift(?:UI)?", "iOS": "ios", "Android": "android",
    "Solidity": "solidity", "Salesforce": "salesforce", "SAP": r"SAP", "WordPress": "wordpress",
    "Shopify": "shopify", "Selenium": "selenium", "Playwright": "playwright", "Cypress": "cypress",
    "Jest": r"Jest", "pytest": "pytest", "Snowflake": "snowflake", "BigQuery": "bigquery",
    "Tableau": "tableau", "Power BI": r"power\s?bi",
}


@dataclass(frozen=True)
class Term:
    name: str
    regex: re.Pattern[str]


def _compile(pattern: str) -> re.Pattern[str]:
    flags = 0 if any(c.isupper() for c in re.sub(r"\\.", "", pattern)) else re.I
    return re.compile(rf"(?<![\w+#.])(?:{pattern})(?![\w+#])", flags)


VOCAB = tuple(Term(name, _compile(p)) for name, p in _VOCAB.items())


def term_for(keyword: str) -> Term:
    """The vocabulary term a CV keyword names ("Postgres" -> PostgreSQL), or a literal one."""
    word = keyword.strip()
    for t in VOCAB:
        if t.name.lower() == word.lower():
            return t
    for t in VOCAB:
        m = t.regex.fullmatch(word) or t.regex.fullmatch(word.lower())
        if m:
            return t
    return Term(word, _compile(re.escape(word.lower())))


_NICE_HEAD = re.compile(
    r"nice[- ]to[- ]have|bonus|preferred|good to have|desirable|optional|\bplus(es)?\b|would be (great|nice)",
    re.I,
)
_REQ_HEAD = re.compile(
    r"require|must|qualif|you have|you bring|you'll need|looking for|about you|skills|experience|stack|"
    r"responsibilit|what you",
    re.I,
)
_NICE_INLINE = re.compile(r"\b(a plus|is a bonus|nice to have|preferred|desirable|ideally)\b", re.I)


def weighted_terms(text: str) -> dict[str, int]:
    """Tech terms in a posting: 2 where required (or not said), 1 where only nice to have."""
    found: dict[str, int] = {}
    nice = False
    for line in text.splitlines():
        stripped = line.strip(" \t-*•:#")
        if not stripped:
            continue
        bullet = re.match(r"\s*(?:[-*•·]|\d+[.)])\s", line)
        prose = re.search(r"[.!?](\s|$)", stripped) or len(stripped.split()) > 8
        if not bullet and not prose and len(stripped) <= 60:  # a heading switches the section
            if _NICE_HEAD.search(stripped):
                nice = True
            elif _REQ_HEAD.search(stripped):
                nice = False
        for sentence in re.split(r"(?<=[.;!?])\s+", line):  # "Go is a plus" marks only its sentence
            weight = 1 if nice or _NICE_INLINE.search(sentence) else 2
            for t in VOCAB:
                if t.regex.search(sentence):
                    found[t.name] = max(found.get(t.name, 0), weight)
    return found


# --- titles and seniority -------------------------------------------------------------------

_LEVEL_WORDS: list[tuple[Level, re.Pattern[str]]] = [
    ("intern", re.compile(r"\b(intern|internship|trainee|attachment|apprentice)\b", re.I)),
    ("lead", re.compile(r"\b(lead|staff|principal|head|director|vp|chief|cto|manager|architect)\b", re.I)),
    ("senior", re.compile(r"\b(senior|sr|snr)\b\.?|\b(iii|iv)\b", re.I)),
    ("junior", re.compile(r"\b(junior|jr|entry[- ]level|graduate|associate)\b|(?-i:\bI\b)(?=\s*(?:$|[-,(|/]))", re.I)),
]
_SAME = {
    "engineer": "dev", "engineering": "dev", "developer": "dev", "development": "dev", "programmer": "dev",
    "dev": "dev", "swe": "dev", "backend": "backend", "back": "backend", "frontend": "frontend",
    "front": "frontend", "fullstack": "fullstack", "full": "fullstack", "stack": "",
    "end": "", "software": "software",
}
_NOISE = {"and", "or", "the", "a", "of", "for", "in", "at", "with", "to", "remote", "hybrid", "m", "f", "d", "x"}
_LEVEL_TOKENS = {
    "intern", "internship", "trainee", "junior", "jr", "senior", "sr", "snr", "lead", "staff", "principal",
    "head", "mid", "level", "entry", "graduate", "associate", "i", "ii", "iii", "iv",
}


def title_level(title: str) -> Level | None:
    for level, rx in _LEVEL_WORDS:
        if rx.search(title):
            return level
    return None


# Titles that name an engineering word but are a different job: support, sales, hiring, teaching
# or data labelling. They keep a little title credit, so search.json can still let them through.
_OTHER_ROLE = re.compile(
    r"\b(?:(?:technical |customer |it |desktop )?support (?:engineer|specialist|analyst|agent)|"
    r"service desk|help ?desk|pre-?sales|sales (?:engineer|rep\w*|executive|manager|consultant|specialist)|"
    r"interviewer|recruit(?:er|ing|ment)|business develop(?:er|ment)|account (?:manager|executive)|"
    r"customer success|trainer|tutor|instructor|teacher|annotat(?:or|ion)|evaluator|rater|writer)\b",
    re.I,
)


def other_role(title: str) -> str | None:
    m = _OTHER_ROLE.search(title)
    return m.group(0).lower() if m else None


def title_words(title: str) -> set[str]:
    words = re.findall(r"[a-z0-9+#.]+", title.lower().replace("-", " "))
    out = set()
    for w in words:
        if w in _NOISE or w in _LEVEL_TOKENS:
            continue
        w = w[:-1] if len(w) > 4 and w.endswith("s") else w
        w = _SAME.get(w, w)
        if w:
            out.add(w)
    return out


_YEARS = re.compile(
    r"(\d{1,2})\s*\+?\s*(?:(?:-|to|–)\s*\d{1,2}\s*\+?\s*)?(?:years?|yrs?)\b(?=[^.\n]{0,60}experience)"
    r"|experience[^.\n]{0,30}?(\d{1,2})\s*\+?\s*(?:years?|yrs?)\b",
    re.I,
)


def years_asked(text: str) -> int | None:
    found = [int(a or b) for a, b in _YEARS.findall(text)]
    found = [n for n in found if 0 < n <= 15]
    return max(found) if found else None


def cv_years(cv: MasterCVData | None, today: date) -> float | None:
    starts = []
    for e in cv.experience if cv else []:
        y, m = (int(p) for p in e.start.split("-"))
        starts.append(date(y, m, 1))
    if not starts:
        return None
    return round((today - min(starts)).days / 365.25, 1)


# --- scoring ---------------------------------------------------------------------------------


@dataclass
class Score:
    total: int
    parts: dict[str, int]  # each 0-100
    why: list[str]
    matched: list[str] = field(default_factory=list)
    missing: list[str] = field(default_factory=list)
    rejected: list[str] = field(default_factory=list)  # hard-filter hits and/or "below the threshold"

    def as_meta(self, threshold: int) -> dict[str, Any]:
        return {
            "total": self.total, "parts": self.parts, "why": self.why, "matched": self.matched,
            "missing": self.missing, "threshold": threshold,
        }


def _phrase(words: Iterable[str]) -> re.Pattern[str] | None:
    words = [w.strip() for w in words if w.strip()]
    if not words:
        return None
    return re.compile(r"(?<![\w+#])(?:" + "|".join(re.escape(w) for w in words) + r")(?![\w+#])", re.I)


def _list(items: list[str], n: int = 6) -> str:
    return ", ".join(items[:n]) + (f" +{len(items) - n}" if len(items) > n else "")


class Scorer:
    def __init__(self, prefs: SearchPrefs, cv: MasterCVData | None) -> None:
        self.prefs = prefs
        self.cv = cv
        omit = {g.lower() for g in get_settings().resume_omit_skill_group_set}
        keywords: list[str] = []
        if cv:
            keywords += [k for g in cv.skills if g.category.lower() not in omit for k in g.keywords]
            keywords += [t for item in (*cv.experience, *cv.projects) for t in item.tech]
        keywords += prefs.extra_skills
        ignore = {term_for(k).name for k in prefs.ignore_skills}
        terms: dict[str, Term] = {}
        for k in keywords:
            t = term_for(k)
            if t.name not in ignore:
                terms.setdefault(t.name, t)
        self.skills = list(terms.values())
        targets = prefs.target_titles or ([e.title for e in cv.experience] if cv else [])
        self.targets = [(t, title_words(t)) for t in dict.fromkeys(targets) if title_words(t)]
        self._blocked_titles = _phrase(prefs.blocked_titles)
        self._blocked_words = _phrase(prefs.blocked_keywords)
        self._skip = [dedupe_key(c, "x").partition("|")[0] for c in prefs.skip_companies]

    # hard filters --------------------------------------------------------------------------

    def hard_reasons(self, values: dict, now: datetime) -> list[str]:
        p, out = self.prefs, []
        if self._blocked_titles and (m := self._blocked_titles.search(values["title"])):
            out.append(f"blocked title: {m.group(0).lower()}")
        if self._blocked_words:
            m = self._blocked_words.search(values["title"]) or self._blocked_words.search(values["description"])
            if m:
                out.append(f"blocked keyword: {m.group(0).lower()}")
        company = dedupe_key(values["company"], "x").partition("|")[0]
        if any(c and (company == c or company.startswith(c + " ")) for c in self._skip):
            out.append(f"company on the skip list: {values['company']}")
        if p.remote_only and values.get("remote_scope") == RemoteScope.onsite:
            out.append("on-site or hybrid (you asked for remote only)")
        kind = values.get("employment_type")
        if kind and getattr(p.employment_types, kind, True) is False:
            out.append(f"employment type off in search.json: {kind.replace('_', '-')}")
        posted = values.get("posted_at")
        if p.max_age_days and posted and (now - posted).days > p.max_age_days:
            out.append(f"posted {(now - posted).days} days ago (search.json allows {p.max_age_days})")
        return out

    # the score -----------------------------------------------------------------------------

    def _skills(self, values: dict) -> tuple[float, str, list[str], list[str]]:
        meta = values.get("ingest_meta") or {}
        text = f"{values['title']}\n{values['description']}"
        if meta.get("needs_description"):
            hits = [t.name for t in self.skills if t.regex.search(text)]
            return 0.5, "skills: no description yet, so not judged", hits, []
        wanted = weighted_terms(text)
        have = {t.name for t in self.skills}
        # CV skills outside the vocabulary still count when the posting names them.
        for t in self.skills:
            if t.name not in wanted and t.regex.search(text):
                wanted[t.name] = 2
        if not wanted:
            return 0.5, "skills: no tech terms recognised in the posting", [], []
        matched = sorted((n for n in wanted if n in have), key=lambda n: (-wanted[n], n))
        missing = sorted((n for n in wanted if n not in have), key=lambda n: (-wanted[n], n))
        total = sum(wanted.values())
        ratio = sum(wanted[n] for n in matched) / total
        # Few terms say little: pull the score towards neutral until there are 6 weight's worth.
        confidence = min(1.0, total / 6)
        score = ratio * confidence + 0.5 * (1 - confidence)
        req = [n for n in wanted if wanted[n] == 2]
        req_hit = sum(n in have for n in req)
        why = f"skills: {len(matched)} of {len(wanted)} terms on your CV"
        if req:
            why += f" ({req_hit} of {len(req)} required)"
        if missing:
            why += f"; missing {_list(missing, 4)}"
        return score, why, matched, missing

    def _title(self, title: str) -> tuple[float, str]:
        words = title_words(title)
        best, best_t = 0.0, ""
        for t, tw in self.targets:
            # "Engineer" alone (Lubes Engineer, Survey Engineer) doesn't make a title close.
            shared = words & tw
            s = len(shared) / len(tw) if shared - {"dev"} or shared == tw else 0.0
            if s > best:
                best, best_t = s, t
        if role := other_role(title):
            return 0.1, f"title: a {role} role, not engineering"
        if not self.targets:
            return 0.5, "title: no target titles (set target_titles in search.json)"
        if best >= 1:
            return 1.0, f"title matches {best_t!r}"
        if best > 0:
            return best, f"title close to {best_t!r}"
        if "dev" in words:
            return 0.3, "title: a related engineering role"
        return 0.0, "title: far from the target titles"

    def _seniority(self, values: dict, today: date) -> tuple[float, str]:
        wanted = self.prefs.levels or list(LEVELS)
        level = title_level(values["title"])
        if level is None:
            title_fit, what = (0.8 if "mid" in wanted else 0.5), "no level in the title"
        elif level in wanted:
            title_fit, what = 1.0, f"{level} level"
        else:
            gap = min(abs(LEVELS.index(level) - LEVELS.index(w)) for w in wanted)
            title_fit, what = (0.4 if gap == 1 else 0.0), f"{level} level (you want {'/'.join(wanted)})"
        have = self.prefs.years_experience if self.prefs.years_experience is not None else cv_years(self.cv, today)
        asked = None if (values.get("ingest_meta") or {}).get("needs_description") else years_asked(
            values["description"]
        )
        years_fit = 1.0
        if asked is not None and have is not None:
            years_fit = 1.0 if asked <= have else 0.6 if asked <= have + 2 else 0.2
            what += f"; asks {asked}+ years (you have {have:g})"
        elif asked is not None:
            what += f"; asks {asked}+ years"
        return min(title_fit, years_fit), f"seniority: {what}"

    @staticmethod
    def _freshness(values: dict, now: datetime) -> tuple[float, str]:
        posted = values.get("posted_at")
        if posted is None:
            return 0.6, "posting date unknown"
        days = max(0, (now - posted).days)
        when = "today" if days == 0 else f"{days} day{'s' if days != 1 else ''} ago"
        if days <= 3:
            return 1.0, f"posted {when}"
        if days <= 14:
            return 1 - 0.5 * (days - 3) / 11, f"posted {when}"
        return 0.2, f"posted {when} (older than 14 days)"

    @staticmethod
    def _remote(values: dict) -> tuple[float, str]:
        meta = values.get("ingest_meta") or {}
        why = meta.get("remote_why") or "no location details"
        if meta.get("remote_eligible") is True:
            return 1.0, f"location: {why}"
        if meta.get("remote_eligible") is False:
            return 0.0, f"location: {why}"
        return 0.5, f"location unclear: {why}"

    def score(self, values: dict, now: datetime | None = None) -> Score:
        now = now or datetime.now(timezone.utc)
        skills, skills_why, matched, missing = self._skills(values)
        parts_f = {
            "skills": (skills, skills_why),
            "title": self._title(values["title"]),
            "seniority": self._seniority(values, now.date()),
            "freshness": self._freshness(values, now),
            "remote": self._remote(values),
        }
        w = self.prefs.weights.model_dump()
        total_w = sum(w.values()) or 1
        total = round(100 * sum(w[k] * v for k, (v, _) in parts_f.items()) / total_w)
        rejected = self.hard_reasons(values, now)
        if total < self.prefs.threshold:
            rejected.append(f"score {total} is below the threshold {self.prefs.threshold}")
        return Score(
            total=total,
            parts={k: round(100 * v) for k, (v, _) in parts_f.items()},
            why=[why for _, why in parts_f.values()],
            matched=matched,
            missing=missing,
            rejected=rejected,
        )
