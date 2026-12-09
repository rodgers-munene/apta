from contextvars import ContextVar
from dataclasses import dataclass, field
from typing import Any, Literal

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    database_url: str = "postgresql+asyncpg://apta:apta@localhost:5432/apta"

    groq_api_key: str = ""
    groq_model: str = "openai/gpt-oss-120b"
    groq_temperature: float = 0.3
    groq_reasoning_effort: str | None = "low"  # gpt-oss only
    groq_timeout_s: float = 90.0
    groq_max_retries: int = 3  # SDK retries 429/5xx with exponential backoff
    groq_max_output_tokens: int = 6000  # includes reasoning tokens
    # Groq counts prompt + max_tokens against the per-minute limit (free tier: 8000).
    # Output cap is shrunk per request to fit; 0 disables the check.
    groq_tpm_limit: int = 8000
    # GROQ_API_KEY is Apta's key, used by every user who hasn't saved their own in Settings.
    # Optional cap on each user's tokens a day with it (0 = no per-user cap;
    # GROQ_DAILY_TOKEN_LIMIT still caps auto-tailoring across everyone).
    groq_shared_tokens_per_user: int = 0
    # Set per user by Apta, not in .env: whose key GROQ_API_KEY is for the signed-in user
    # ("own" = theirs, saved in Settings; "shared" = the .env key; "none"), and their daily
    # token cap on the shared key (0 = no cap).
    groq_key_source: Literal["own", "shared", "none"] = "shared"
    groq_user_daily_tokens: int = 0

    jd_max_chars: int = 6000  # job descriptions are cleaned and cut to this before prompting
    log_level: str = "INFO"

    cors_origins: str = "http://localhost:3000"

    # Sign-in with Google (Day 29). Every route except /health and /auth/* needs a session.
    google_client_id: str = ""
    google_client_secret: str = ""
    admin_email: str = ""  # always allowed in; made admin at startup
    # Where the browser reaches the API and the web app. The OAuth redirect URI is
    # PUBLIC_API_URL + /auth/google/callback, and must match one registered with Google.
    public_api_url: str = "http://localhost:8000"
    public_web_url: str = "http://localhost:3000"
    session_days: int = 30  # how long a sign-in lasts
    # Sign-in requests (start + Google's callback, so two per sign-in) allowed from one
    # address in 10 minutes. Matters once the address is public; 0 turns it off.
    auth_rate_limit: int = 30
    # Encrypts the Groq keys and IMAP logins users save in Settings (any long random string,
    # e.g. `openssl rand -base64 32`). Changing it makes the saved ones unreadable: re-enter them.
    secrets_key: str = ""

    pdf_storage_dir: str = "storage/pdfs"
    resume_page_size: Literal["A4", "Letter"] = "A4"
    # Rendering a PDF longer than this adds a warning (it is still written).
    resume_max_pages: int = 2
    # Comma-separated CV skill groups to leave off resumes, e.g. "Soft Skills".
    resume_omit_skill_groups: str = ""

    # Ingestion. Sources run on a schedule: first at INGEST_FIRST_HOUR local time, then every
    # INGEST_EVERY_HOURS. Local time is UTC + INGEST_UTC_OFFSET_HOURS (Kenya: +3, no DST).
    ingest_sources: str = ""  # comma-separated source names the schedule runs; empty = none
    ingest_first_hour: int = 6
    ingest_every_hours: int = 6
    ingest_utc_offset_hours: int = 3
    # Append each scheduled run's postings to data/eval/postings/<date>.jsonl, for scripts.score_check.
    ingest_record_postings: bool = False
    ingest_max_age_days: int = 30  # postings older than this are skipped (filtered)
    ingest_dedupe_days: int = 30  # same company + title within this window = duplicate
    ingest_http_timeout_s: float = 30.0
    ingest_fetch_attempts: int = 2
    # One source's whole turn (fetch, retries, descriptions, saving) may take this long; past it
    # the source is recorded as failed and the run moves on, so a hung board or mailbox can't
    # hold up the run (or, in the worker, every other user's run).
    ingest_source_timeout_s: float = 300.0
    # Cheap title filter before scoring: a posting is kept only if its title contains one of
    # these (word starts, case-insensitive). Empty = keep every title.
    ingest_title_keywords: str = (
        "engineer,developer,software,programmer,backend,back-end,back end,full stack,full-stack,fullstack,"
        "frontend,front-end,devops,sre,python,django,fastapi,api,platform,web,systems,support analyst"
    )
    # Searches run by sources that take a query (JobIndex; short terms match more there).
    ingest_search_terms: str = "software engineer,developer,python,data engineer,devops"
    # Company job boards to watch (Greenhouse, Lever, Ashby, Workable); see companies.example.json.
    ingest_companies_file: str = "data/companies.json"
    # Pre-filter score settings (threshold, target titles, hard filters); see search.example.json.
    # No file = every posting is scored but none rejected.
    ingest_search_file: str = "data/search.json"
    # After each scheduled ingest, tailor the best new queued jobs, up to this many a day (0 = off).
    auto_tailor_top_n: int = 0
    # Groq's tokens-per-day limit for GROQ_MODEL (console.groq.com/settings/limits; 0 = no check).
    # Auto-tailoring stops before the last 24 hours' drafts would take it over.
    groq_daily_token_limit: int = 200000
    jobindex_url: str = "https://jobindex.space/api/v1/mcp"
    jobindex_max_details: int = 25  # full descriptions fetched per run (one call each)
    # Job alert emails (LinkedIn, Glassdoor, BrighterMonday...) read over IMAP from one label of a
    # dedicated mailbox, with an app password. Empty host or user = the `alerts` source is off.
    alerts_imap_host: str = ""
    alerts_imap_port: int = 993
    alerts_imap_user: str = ""
    alerts_imap_password: str = ""
    alerts_imap_label: str = "apta-alerts"
    alerts_lookback_days: int = 14  # only mail received this recently is looked at
    alerts_max_descriptions: int = 25  # posting pages fetched per run, for boards that allow it

    @property
    def ingest_source_list(self) -> list[str]:
        return [s.strip() for s in self.ingest_sources.split(",") if s.strip()]

    @property
    def ingest_title_keyword_list(self) -> list[str]:
        return [k.strip().lower() for k in self.ingest_title_keywords.split(",") if k.strip()]

    @property
    def ingest_search_term_list(self) -> list[str]:
        return [t.strip() for t in self.ingest_search_terms.split(",") if t.strip()]

    @property
    def resume_omit_skill_group_set(self) -> set[str]:
        return {g.strip() for g in self.resume_omit_skill_groups.split(",") if g.strip()}

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]


@dataclass
class _Overlay:
    """One user's saved settings, laid over .env."""

    fields: dict[str, Any] = field(default_factory=dict)
    documents: dict[str, Any] = field(default_factory=dict)
    files: bool = True  # whether search.json / companies.json are the fallback for unsaved documents
    _base: Settings | None = None
    _effective: Settings | None = None

    def over(self, env: Settings) -> Settings:
        if not self.fields:
            return env
        if self._effective is None or self._base is not env:
            self._base, self._effective = env, env.model_copy(update=self.fields)
        return self._effective


_overlay: ContextVar[_Overlay] = ContextVar("apta_settings_overlay", default=_Overlay())


class _SettingsGetter:
    """`get_settings()`: the .env settings with the signed-in user's saved ones laid over them.

    Saved values live in the `settings` table, one set per user. app.services.settings_store reads
    a user's rows and calls `apply`, which sets them for the current context only (a ContextVar):
    the API does it for each request once it knows who is signed in, the worker before each
    user's run. Tasks started from there inherit them, so the many sync callers of
    get_settings() see the right user's values without touching the database.
    `cache_clear()` re-reads .env and keeps the saved values.
    """

    def __init__(self) -> None:
        self._env: Settings | None = None

    def __call__(self) -> Settings:
        return _overlay.get().over(self.env())

    def env(self) -> Settings:
        """.env (and defaults) only, without saved values: what a reset field falls back to."""
        if self._env is None:
            self._env = Settings()
        return self._env

    def cache_clear(self) -> None:
        self._env = None

    def apply(self, fields: dict[str, Any], documents: dict[str, Any], *, files: bool = True) -> None:
        """Set the saved values for this context: Settings field name -> value, and whole documents
        (search, companies). `files=False` means unsaved documents are empty rather than read
        from search.json / companies.json (those belong to the admin)."""
        _overlay.set(_Overlay(dict(fields), dict(documents), files))

    def document(self, name: str) -> Any | None:
        """A saved document (`search` or `companies`) as JSON, or None when it isn't saved."""
        return _overlay.get().documents.get(name)

    def uses_files(self) -> bool:
        """Whether an unsaved document falls back to its file (else to empty defaults)."""
        return _overlay.get().files


get_settings = _SettingsGetter()
