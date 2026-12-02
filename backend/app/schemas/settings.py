"""The Settings page: what it reads (GET /settings) and sends (PATCH /settings).

Each group's fields mirror a .env setting (named in its description). Lists here are
comma-separated strings in .env. Search preferences and companies are whole documents,
saved and reset as one.
"""

from copy import copy
from datetime import datetime
from typing import Annotated, Any, Literal

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, create_model

from app.ingest.scoring import Level, SearchPrefs
from app.ingest.sources import REGISTRY
from app.ingest.sources.companies import Companies


def _terms(items: list[str] | None) -> list[str] | None:
    """Trimmed, blanks and repeats dropped. Commas aren't allowed: .env keeps these comma-separated."""
    if items is None:
        return None
    out: list[str] = []
    for item in items:
        item = item.strip()
        if "," in item:
            raise ValueError(f"{item!r}: one term per entry, without commas")
        if item and item not in out:
            out.append(item)
    return out


def _sources(names: list[str] | None) -> list[str] | None:
    names = _terms(names)
    if names is None:
        return None
    unknown = [n for n in names if n not in REGISTRY]
    if unknown:
        raise ValueError(f"unknown source(s): {', '.join(unknown)}. Known: {', '.join(sorted(REGISTRY))}")
    return names


Terms = Annotated[list[str], AfterValidator(_terms)]
SourceNames = Annotated[list[str], AfterValidator(_sources)]


class _Group(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ScheduleSettings(_Group):
    sources: SourceNames = Field(description="Sources the worker runs on the schedule (INGEST_SOURCES).")
    first_hour: int = Field(ge=0, le=23, description="Local hour of the first run of the day (INGEST_FIRST_HOUR).")
    every_hours: int = Field(ge=1, le=24, description="Hours between runs (INGEST_EVERY_HOURS).")
    utc_offset_hours: int = Field(ge=-12, le=14, description="Local time = UTC + this (INGEST_UTC_OFFSET_HOURS).")
    record_postings: bool = Field(
        description="Save each scheduled run's postings to data/eval/postings for tuning (INGEST_RECORD_POSTINGS)."
    )


class IngestionSettings(_Group):
    max_age_days: int = Field(ge=1, le=365, description="Skip postings older than this (INGEST_MAX_AGE_DAYS).")
    dedupe_days: int = Field(
        ge=0, le=365, description="Same company and title within this many days is a duplicate (INGEST_DEDUPE_DAYS)."
    )
    title_keywords: Terms = Field(
        description="Keep a posting only if its title has one of these; empty keeps all (INGEST_TITLE_KEYWORDS)."
    )
    search_terms: Terms = Field(description="Searches run by sources that take a query (INGEST_SEARCH_TERMS).")
    jobindex_max_details: int = Field(
        ge=0, le=200, description="JobIndex descriptions fetched per run (JOBINDEX_MAX_DETAILS)."
    )


class AutoTailorSettings(_Group):
    top_n: int = Field(ge=0, le=50, description="Best new jobs tailored a day; 0 = off (AUTO_TAILOR_TOP_N).")
    daily_token_limit: int = Field(
        ge=0, le=100_000_000, description="Groq tokens per day to stay under; 0 = no check (GROQ_DAILY_TOKEN_LIMIT)."
    )


class AlertSettings(_Group):
    label: str = Field(min_length=1, max_length=200, description="IMAP label holding the alerts (ALERTS_IMAP_LABEL).")
    lookback_days: int = Field(ge=1, le=365, description="Only mail this recent is read (ALERTS_LOOKBACK_DAYS).")
    max_descriptions: int = Field(
        ge=0, le=500, description="Posting pages fetched per run (ALERTS_MAX_DESCRIPTIONS)."
    )


class ResumeSettings(_Group):
    page_size: Literal["A4", "Letter"] = Field(description="RESUME_PAGE_SIZE")
    max_pages: int = Field(ge=1, le=10, description="Longer PDFs get a warning (RESUME_MAX_PAGES).")
    omit_skill_groups: Terms = Field(description="CV skill groups left off resumes (RESUME_OMIT_SKILL_GROUPS).")


# Group -> its model, and field -> the Settings (.env) attribute it overrides.
GROUPS: dict[str, type[_Group]] = {
    "schedule": ScheduleSettings,
    "ingestion": IngestionSettings,
    "auto_tailor": AutoTailorSettings,
    "alerts": AlertSettings,
    "resume": ResumeSettings,
}
ENV_FIELDS: dict[str, dict[str, str]] = {
    "schedule": {
        "sources": "ingest_sources", "first_hour": "ingest_first_hour",
        "every_hours": "ingest_every_hours", "utc_offset_hours": "ingest_utc_offset_hours",
        "record_postings": "ingest_record_postings",
    },
    "ingestion": {
        "max_age_days": "ingest_max_age_days", "dedupe_days": "ingest_dedupe_days",
        "title_keywords": "ingest_title_keywords", "search_terms": "ingest_search_terms",
        "jobindex_max_details": "jobindex_max_details",
    },
    "auto_tailor": {"top_n": "auto_tailor_top_n", "daily_token_limit": "groq_daily_token_limit"},
    "alerts": {"label": "alerts_imap_label", "lookback_days": "alerts_lookback_days",
               "max_descriptions": "alerts_max_descriptions"},
    "resume": {"page_size": "resume_page_size", "max_pages": "resume_max_pages",
               "omit_skill_groups": "resume_omit_skill_groups"},
}
# Whole documents -> their model.
DOCUMENTS: dict[str, type[BaseModel]] = {"search": SearchPrefs, "companies": Companies}


def _patch_model(model: type[_Group]) -> type[BaseModel]:
    """The same fields, each optional: left out = unchanged, null = reset to .env or the default."""
    fields: dict[str, Any] = {}
    for name, info in model.model_fields.items():
        optional = copy(info)
        optional.default, optional.default_factory = None, None
        fields[name] = (info.annotation | None, optional)
    return create_model(model.__name__.replace("Settings", "Patch"), __base__=_Group, **fields)


SchedulePatch = _patch_model(ScheduleSettings)
IngestionPatch = _patch_model(IngestionSettings)
AutoTailorPatch = _patch_model(AutoTailorSettings)
AlertPatch = _patch_model(AlertSettings)
ResumePatch = _patch_model(ResumeSettings)
PATCH_MODELS: dict[str, type[BaseModel]] = {
    "schedule": SchedulePatch, "ingestion": IngestionPatch, "auto_tailor": AutoTailorPatch,
    "alerts": AlertPatch, "resume": ResumePatch,
}


class SettingsValues(BaseModel):
    schedule: ScheduleSettings
    ingestion: IngestionSettings
    search: SearchPrefs
    companies: Companies
    auto_tailor: AutoTailorSettings
    alerts: AlertSettings
    resume: ResumeSettings


SettingSource = Literal["saved", "env", "file", "default"]


class SettingsRead(BaseModel):
    values: SettingsValues = Field(description="What Apta uses now.")
    fallback: SettingsValues = Field(description="What each field goes back to when reset (.env, file or default).")
    source: dict[str, SettingSource] = Field(
        description='Where each value comes from, keyed "schedule.first_hour", ..., "search", "companies".'
    )
    updated_at: dict[str, datetime] = Field(description="When each saved value was last changed (same keys).")
    warnings: list[str] = Field(description="Files or saved values that couldn't be used.")


class SettingsPatch(BaseModel):
    """Only what changed. A field set to null, or a whole group set to null, is reset."""

    model_config = ConfigDict(extra="forbid")

    schedule: SchedulePatch | None = None  # type: ignore[valid-type]
    ingestion: IngestionPatch | None = None  # type: ignore[valid-type]
    search: SearchPrefs | None = Field(None, description="Replaces the whole document; null = back to search.json.")
    companies: Companies | None = Field(None, description="Replaces the whole list; null = back to companies.json.")
    auto_tailor: AutoTailorPatch | None = None  # type: ignore[valid-type]
    alerts: AlertPatch | None = None  # type: ignore[valid-type]
    resume: ResumePatch | None = None  # type: ignore[valid-type]


class GroqKeyStatus(BaseModel):
    own_key: bool = Field(description="The user saved their own key (never returned).")
    source: Literal["own", "shared", "none"] = Field(description="Which key tailoring uses now.")
    daily_tokens: int | None = Field(description="The user's daily share of the shared key; null = no cap.")
    used_24h: int = Field(description="Tokens the user's drafts used in the last 24 hours with that key.")


class ImapStatus(BaseModel):
    source: Literal["saved", "env", "none"] = Field(description="saved = the user's own; env = .env (admin only).")
    host: str
    port: int
    user: str
    password_set: bool = Field(description="The password itself is never returned.")


class SecretsRead(BaseModel):
    groq: GroqKeyStatus
    imap: ImapStatus
    can_save: bool = Field(description="False until SECRETS_KEY is set in .env; nothing can be saved then.")


class GroqKeyWrite(BaseModel):
    model_config = ConfigDict(extra="forbid")

    api_key: str = Field(min_length=8, max_length=200, pattern=r"^\S+$")


class ImapWrite(BaseModel):
    model_config = ConfigDict(extra="forbid")

    host: str = Field(min_length=1, max_length=200, pattern=r"^[A-Za-z0-9.-]+$")
    port: int = Field(993, ge=1, le=65535)
    user: str = Field(min_length=1, max_length=200)
    password: str | None = Field(None, min_length=1, max_length=200, description="Left out = keep the saved one.")


class ConnectionTest(BaseModel):
    ok: bool
    detail: str
    latency_ms: int


class ScheduledRun(BaseModel):
    at: datetime = Field(description="UTC.")
    local: str = Field(description='Local time, "2026-11-20 18:00".')


class ScheduleRead(BaseModel):
    sources: list[str]
    run_hours: list[int] = Field(description="Local hours of the day the worker runs at.")
    utc_offset_hours: int
    next_runs: list[ScheduledRun] = Field(description="Empty when no source is scheduled.")


class SearchPreview(BaseModel):
    """The last `days` of ingested jobs, rescored with the search preferences sent."""

    days: int
    jobs: int = Field(description="Ingested jobs in the window (manual ones aren't counted).")
    hard_filtered: int = Field(description="Rejected by a hard filter whatever the threshold.")
    scores: list[int] = Field(description="Scores of the rest, highest first: queued = those >= threshold.")


class CompanyCheckRequest(BaseModel):
    platform: Literal["greenhouse", "lever", "ashby", "workable"]
    slug: str = Field(min_length=1, max_length=200, pattern=r"^[A-Za-z0-9._-]+$")


class CompanyCheck(BaseModel):
    ok: bool
    jobs: int = Field(description="Postings on the board now.")
    company: str | None = Field(description="The company name the board gives, if any.")
    detail: str


# --- the first-run wizard -------------------------------------------------------------------

Title = Annotated[str, Field(min_length=2, max_length=100)]


class OnboardingSuggestion(BaseModel):
    titles: list[str]
    levels: list[Level]
    remote_only: bool
    onsite_locations: list[str]


class OnboardingAnswers(BaseModel):
    """The wizard's answers. Saved as the search preferences, search terms and schedule."""

    model_config = ConfigDict(extra="forbid")

    titles: Annotated[list[Title], AfterValidator(_terms)] = Field(
        min_length=1, max_length=10, description="Job titles to look for, e.g. \"Data Analyst\"."
    )
    levels: list[Level] = Field(min_length=1, description="The levels that suit you.")
    remote_only: bool = Field(description="Only remote jobs; on-site and hybrid ones are rejected.")
    onsite_locations: Terms = Field(
        default_factory=list, description="Besides Kenya, cities or countries where on-site or hybrid work suits you."
    )
    companies: Companies = Field(default_factory=Companies, description="Company job boards to watch (optional).")


class OnboardingRead(BaseModel):
    needed: bool = Field(description="No CV and no search preferences yet: show the wizard.")
    cv_version: int | None = Field(description="The active CV's version, if there is one.")
    has_mailbox: bool = Field(description="An alerts mailbox is set up, so the alerts source is added.")
    suggested: OnboardingSuggestion


class OnboardingSaved(BaseModel):
    sources: list[str] = Field(description="The sources the schedule now runs (start a first run with POST /ingest/run).")
    settings: SettingsRead
