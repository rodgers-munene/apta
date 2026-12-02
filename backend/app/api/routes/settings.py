import asyncio
import time
from datetime import datetime, timedelta, timezone

from collections.abc import AsyncIterator

import groq
import httpx
from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.db.session import get_session
from app.ingest.alerts.source import AlertsNotConfigured, mailbox_from_settings
from app.ingest.runner import USER_AGENT
from app.ingest.schedule import next_runs, run_hours
from app.ingest.scoring import Scorer, SearchPrefs
from app.ingest.sources import get_source
from app.models import Job
from app.schemas.master_cv import MasterCVData
from app.schemas.settings import (
    CompanyCheck,
    CompanyCheckRequest,
    ConnectionTest,
    ScheduledRun,
    ScheduleRead,
    SearchPreview,
    GroqKeyStatus,
    OnboardingAnswers,
    OnboardingRead,
    OnboardingSaved,
    GroqKeyWrite,
    ImapStatus,
    ImapWrite,
    SecretsRead,
    SettingsPatch,
    SettingsRead,
)
from app.services import master_cv as cv_service
from app.services import groq_budget, onboarding, secrets, settings_store

router = APIRouter(prefix="/settings", tags=["settings"])


@router.get("", response_model=SettingsRead)
async def read_settings(session: AsyncSession = Depends(get_session)) -> SettingsRead:
    """Every setting the Settings page edits: its value, where it comes from, and what a reset gives."""
    return settings_store.resolve(await settings_store.refresh(session))


@router.patch(
    "",
    response_model=SettingsRead,
    responses={422: {"description": "A value out of range or unknown; `loc` names the field."}},
)
async def update_settings(patch: SettingsPatch, session: AsyncSession = Depends(get_session)) -> SettingsRead:
    """Save only what's sent. `null` resets a field (or a whole group) to .env or the default.

    Takes effect at once: the worker picks schedule changes up within a minute.
    """
    return await settings_store.update(session, patch)


async def _active_cv(session: AsyncSession) -> tuple[int | None, MasterCVData | None]:
    row = await cv_service.get_active(session)
    return (row.version, MasterCVData.model_validate(row.data)) if row else (None, None)


@router.get("/onboarding", response_model=OnboardingRead)
async def read_onboarding(session: AsyncSession = Depends(get_session)) -> OnboardingRead:
    """Whether the first-run wizard is needed, and its answers suggested from the CV."""
    saved = await settings_store.refresh(session)
    version, cv = await _active_cv(session)
    has_search = settings_store.resolve(saved).source["search"] in ("saved", "file")
    return OnboardingRead(
        needed=version is None and not has_search,
        cv_version=version,
        has_mailbox=onboarding.has_mailbox(),
        suggested=onboarding.suggest(cv, datetime.now(timezone.utc).date()),
    )


@router.post("/onboarding", response_model=OnboardingSaved)
async def save_onboarding(answers: OnboardingAnswers, session: AsyncSession = Depends(get_session)) -> OnboardingSaved:
    """Save the wizard's answers: search preferences, search terms, title keywords, the
    schedule's sources and any companies. Everything stays editable on the Settings page."""
    await settings_store.refresh(session)
    patch = onboarding.to_patch(answers)
    read = await settings_store.update(session, patch)
    return OnboardingSaved(sources=read.values.schedule.sources, settings=read)


async def _secrets_read(session: AsyncSession) -> SecretsRead:
    await settings_store.refresh(session)
    s = get_settings()
    saved = await secrets.load(session)
    used = await groq_budget.tokens_last_24h(
        session, datetime.now(timezone.utc), key="own" if s.groq_key_source == "own" else "shared"
    )
    if secrets.has_imap(saved):
        imap_source = "saved"
    elif s.alerts_imap_host and s.alerts_imap_user and s.alerts_imap_password:
        imap_source = "env"
    else:
        imap_source = "none"
    return SecretsRead(
        groq=GroqKeyStatus(
            own_key=bool(saved.get("groq_api_key")), source=s.groq_key_source,
            daily_tokens=s.groq_user_daily_tokens or None, used_24h=used,
        ),
        imap=ImapStatus(
            source=imap_source, host=s.alerts_imap_host, port=s.alerts_imap_port, user=s.alerts_imap_user,
            password_set=bool(s.alerts_imap_password),
        ),
        can_save=secrets.can_save(),
    )


_SAVE_ERRORS = {503: {"description": "SECRETS_KEY is not set in .env, so nothing can be saved."}}


def _need_key() -> None:
    if not secrets.can_save():
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "Set SECRETS_KEY in .env first (any long random string).")


@router.get("/secrets", response_model=SecretsRead)
async def read_secrets(session: AsyncSession = Depends(get_session)) -> SecretsRead:
    """Which Groq key and mailbox the user's runs use. Never the key or the password."""
    return await _secrets_read(session)


@router.put("/secrets/groq", response_model=SecretsRead, responses=_SAVE_ERRORS)
async def save_groq_key(payload: GroqKeyWrite, session: AsyncSession = Depends(get_session)) -> SecretsRead:
    """Save the user's own Groq key, encrypted. Their tailoring then uses it instead of the shared one."""
    _need_key()
    await secrets.put(session, {"groq_api_key": payload.api_key.strip()})
    return await _secrets_read(session)


@router.delete("/secrets/groq", response_model=SecretsRead)
async def remove_groq_key(session: AsyncSession = Depends(get_session)) -> SecretsRead:
    await secrets.remove(session, secrets.GROQ)
    return await _secrets_read(session)


@router.put(
    "/secrets/imap",
    response_model=SecretsRead,
    responses={**_SAVE_ERRORS, 422: {"description": "No password sent and none saved yet."}},
)
async def save_imap(payload: ImapWrite, session: AsyncSession = Depends(get_session)) -> SecretsRead:
    """Save the user's alerts mailbox (an app password), encrypted. Leave the password out to keep it."""
    _need_key()
    password = payload.password or (await secrets.load(session)).get("alerts_imap_password")
    if not password:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "The password is needed the first time.")
    await secrets.put(session, {
        "alerts_imap_host": payload.host.strip(), "alerts_imap_port": str(payload.port),
        "alerts_imap_user": payload.user.strip(), "alerts_imap_password": password,
    })
    return await _secrets_read(session)


@router.delete("/secrets/imap", response_model=SecretsRead)
async def remove_imap(session: AsyncSession = Depends(get_session)) -> SecretsRead:
    await secrets.remove(session, secrets.IMAP)
    return await _secrets_read(session)


def _scrub(text: str, *secrets: str) -> str:
    for secret in secrets:
        if secret:
            text = text.replace(secret, "•••")
    return text[:300]


@router.post("/test/groq", response_model=ConnectionTest)
async def test_groq() -> ConnectionTest:
    """Check the user's Groq key (or the shared one) and GROQ_MODEL by looking the model up (uses no tokens)."""
    s = get_settings()
    if not s.groq_api_key:
        return ConnectionTest(ok=False, detail="No Groq key: add your own below.", latency_ms=0)
    started = time.perf_counter()
    try:
        client = groq.AsyncGroq(api_key=s.groq_api_key, timeout=20, max_retries=0)
        model = await client.models.retrieve(s.groq_model)
        ok, detail = True, f"Connected. Model {model.id} is available."
    except groq.APIError as e:
        ok, detail = False, f"{type(e).__name__}: {e}"
    except Exception as e:  # network errors and the like
        ok, detail = False, f"{type(e).__name__}: {e}"
    return ConnectionTest(
        ok=ok, detail=_scrub(detail, s.groq_api_key), latency_ms=int((time.perf_counter() - started) * 1000)
    )


@router.post("/test/imap", response_model=ConnectionTest)
async def test_imap() -> ConnectionTest:
    """Log in to the user's alerts mailbox and open its label, read-only."""
    s = get_settings()
    started = time.perf_counter()
    try:
        mailbox = mailbox_from_settings()
        count = await asyncio.wait_for(asyncio.to_thread(mailbox.check), timeout=30)
        ok, detail = True, f"Connected. Label {mailbox.label!r} holds {count} message(s)."
    except AlertsNotConfigured as e:
        ok, detail = False, str(e)[:1].upper() + str(e)[1:] + "."
    except TimeoutError:
        ok, detail = False, "Timed out after 30 s."
    except Exception as e:
        ok, detail = False, f"{type(e).__name__}: {e}"
    return ConnectionTest(
        ok=ok, detail=_scrub(detail, s.alerts_imap_password),
        latency_ms=int((time.perf_counter() - started) * 1000),
    )


@router.get("/schedule", response_model=ScheduleRead)
async def read_schedule(n: int = Query(6, ge=1, le=48), session: AsyncSession = Depends(get_session)) -> ScheduleRead:
    """The worker's next runs under the current settings."""
    await settings_store.refresh(session)
    s = get_settings()
    sched = dict(first_hour=s.ingest_first_hour, every_hours=s.ingest_every_hours,
                 utc_offset_hours=s.ingest_utc_offset_hours)
    tz = timezone(timedelta(hours=s.ingest_utc_offset_hours))
    runs = next_runs(datetime.now(timezone.utc), n, **sched) if s.ingest_source_list else []
    return ScheduleRead(
        sources=s.ingest_source_list,
        run_hours=run_hours(s.ingest_first_hour, s.ingest_every_hours),
        utc_offset_hours=s.ingest_utc_offset_hours,
        next_runs=[ScheduledRun(at=at, local=at.astimezone(tz).strftime("%Y-%m-%d %H:%M")) for at in runs],
    )


@router.post("/search/preview", response_model=SearchPreview)
async def preview_search(
    prefs: SearchPrefs, days: int = Query(7, ge=1, le=60), session: AsyncSession = Depends(get_session)
) -> SearchPreview:
    """Rescore the last `days` of ingested jobs with these (unsaved) preferences.

    Each job is scored as of when it was ingested, so freshness matches what the run saw.
    """
    row = await cv_service.get_active(session)
    scorer = Scorer(prefs, MasterCVData.model_validate(row.data) if row else None)
    since = datetime.now(timezone.utc) - timedelta(days=days)
    jobs = (await session.scalars(select(Job).where(Job.source != "manual", Job.created_at >= since))).all()
    hard, scores = 0, []
    for job in jobs:
        values = {
            "title": job.title, "description": job.description, "company": job.company,
            "employment_type": job.employment_type, "posted_at": job.posted_at, "ingest_meta": job.ingest_meta or {},
        }
        if scorer.hard_reasons(values, job.created_at):
            hard += 1
        else:
            scores.append(scorer.score(values, job.created_at).total)
    return SearchPreview(days=days, jobs=len(jobs), hard_filtered=hard, scores=sorted(scores, reverse=True))


async def get_http() -> AsyncIterator[httpx.AsyncClient]:
    async with httpx.AsyncClient(timeout=20, follow_redirects=True, headers={"User-Agent": USER_AGENT}) as http:
        yield http


@router.post("/companies/check", response_model=CompanyCheck)
async def check_company(payload: CompanyCheckRequest, http: httpx.AsyncClient = Depends(get_http)) -> CompanyCheck:
    """Fetch one company's board once: does the slug exist, and how many jobs are on it?"""
    src = get_source(payload.platform)
    try:
        r = await http.get(src.board_url(payload.slug))  # type: ignore[attr-defined]
        if r.status_code == 404:
            return CompanyCheck(ok=False, jobs=0, company=None,
                                detail=f"No {payload.platform} board called {payload.slug!r}.")
        r.raise_for_status()
        postings = src.parse(r.json(), {"slug": payload.slug, "name": payload.slug})  # type: ignore[attr-defined]
    except Exception as e:
        return CompanyCheck(ok=False, jobs=0, company=None, detail=f"{type(e).__name__}: {e}"[:300])
    names = {p.company for p in postings if p.company and p.company != payload.slug}
    company = next(iter(names)) if len(names) == 1 else None
    return CompanyCheck(ok=True, jobs=len(postings), company=company,
                        detail=f"Found the board: {len(postings)} job(s) listed.")
