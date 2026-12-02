"""The worker: every user's scheduled ingest and auto-tailoring.

Each user has their own loop (an asyncio task) with their own schedule, sources, search
preferences, Groq key and mailbox, all read from their saved settings once a minute. A user's
failure, such as a wrong IMAP password, a revoked Groq key or an exception anywhere in their
turn, is logged and stays in their loop; the others carry on. Runs take turns (one user's
ingest and auto-tailor at a time) so job boards and the shared Groq key see one client.

The supervisor re-lists the users every minute: invited users get a loop, removed ones lose theirs.
"""

import asyncio
import logging
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, timezone

from sqlalchemy import select

from app.core.config import Settings, get_settings
from app.db.owner import SessionFactory, owned_factory, system
from app.ingest import runner
from app.ingest.auto_tailor import auto_tailor
from app.ingest.schedule import due_slot, next_run_after, run_hours
from app.ingest.sources import UnknownSource, get_source
from app.models import User
from app.services import settings_store
from app.services.pipeline import LLMFactory

log = logging.getLogger("apta.worker")

CHECK_EVERY_S = 60  # how often each user's settings are re-read and the user list refreshed

# After a run: (that user's settings, the user, the reports), e.g. to record postings.
OnReports = Callable[[Settings, "UserClock", list[runner.SourceReport]], None]


@dataclass
class UserClock:
    user_id: uuid.UUID
    email: str
    prev: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    described: str = ""
    announced: datetime | None = None


def _schedule(s: Settings) -> dict:
    return dict(first_hour=s.ingest_first_hour, every_hours=s.ingest_every_hours,
                utc_offset_hours=s.ingest_utc_offset_hours)


def describe(s: Settings) -> str:
    hours = ", ".join(f"{h:02d}:00" for h in run_hours(s.ingest_first_hour, s.ingest_every_hours))
    return (f"runs at {hours} (UTC{s.ingest_utc_offset_hours:+d}); "
            f"sources: {', '.join(s.ingest_source_list) or 'none'}")


_turns = asyncio.Lock()  # one user's run at a time


async def user_turn(
    clock: UserClock,
    base_factory: SessionFactory,
    llm_factory: LLMFactory,
    *,
    now: datetime | None = None,
    on_reports: OnReports | None = None,
) -> datetime:
    """One check for one user: read their settings; when a slot of theirs is due, run their
    sources and auto-tailor. Returns when to check again. Never raises for the user's own
    failures (a source, Groq, the mailbox); those are logged and recorded on their runs."""
    sessions = owned_factory(base_factory, clock.user_id)
    if not await settings_store.refresh_with(sessions):
        return datetime.now(timezone.utc)  # keeps the last values; try again next minute
    s = get_settings()
    if (d := describe(s)) != clock.described:
        log.info("%s: %s%s", clock.email, "settings changed, " if clock.described else "", d)
        clock.described = d
    now = now or datetime.now(timezone.utc)
    slot = due_slot(clock.prev, now, **_schedule(s))
    clock.prev = now
    nxt = next_run_after(now, **_schedule(s))
    if slot is None:
        if nxt != clock.announced:
            log.info("%s: next run at %s UTC", clock.email, nxt.strftime("%Y-%m-%d %H:%M"))
            clock.announced = nxt
        return nxt
    if not s.ingest_source_list:
        log.info("%s: no sources scheduled; skipping", clock.email)
        return nxt

    async with _turns:
        try:
            sources = []
            for name in s.ingest_source_list:
                try:
                    sources.append(get_source(name))
                except UnknownSource:
                    log.warning("%s: unknown source %r skipped", clock.email, name)
            reports = await runner.run(sessions, sources, trigger="schedule")
        except Exception:  # keep this user's loop (and everyone else's) alive
            log.exception("%s: scheduled run failed", clock.email)
        else:
            log.info("%s: %d new job(s)", clock.email, sum(r.count("new") for r in reports))
            if on_reports:
                try:
                    on_reports(s, clock, reports)
                except Exception:
                    log.exception("%s: after-run step failed", clock.email)
        try:
            if tailored := await auto_tailor(sessions, llm_factory):
                log.info("%s: auto-tailored %d job(s)", clock.email, len(tailored))
        except Exception:
            log.exception("%s: auto-tailor failed", clock.email)
    clock.prev = datetime.now(timezone.utc)  # a long run doesn't make up the slots it overlapped
    return next_run_after(clock.prev, **_schedule(s))


async def user_loop(
    clock: UserClock, base_factory: SessionFactory, llm_factory: LLMFactory, on_reports: OnReports | None = None
) -> None:
    while True:
        try:
            nxt = await user_turn(clock, base_factory, llm_factory, on_reports=on_reports)
        except Exception:
            log.exception("%s: worker turn failed", clock.email)
            nxt = datetime.now(timezone.utc)
        wait = (nxt - datetime.now(timezone.utc)).total_seconds()
        await asyncio.sleep(min(CHECK_EVERY_S, max(1.0, wait)))


async def users(base_factory: SessionFactory) -> list[tuple[uuid.UUID, str]]:
    async with base_factory() as session:
        system(session)
        return [(u.id, u.email) for u in await session.scalars(select(User).order_by(User.created_at))]


async def supervise(
    base_factory: SessionFactory, llm_factory: LLMFactory, on_reports: OnReports | None = None
) -> None:
    """Run every user's loop, forever; picks up new users and drops removed ones within a minute."""
    tasks: dict[uuid.UUID, asyncio.Task] = {}
    while True:
        try:
            current = dict(await users(base_factory))
        except Exception:
            log.exception("worker: couldn't list the users")
            current = None
        if current is not None:
            for uid, email in current.items():
                if uid not in tasks or tasks[uid].done():
                    clock = UserClock(uid, email)
                    tasks[uid] = asyncio.create_task(
                        user_loop(clock, base_factory, llm_factory, on_reports), name=f"worker:{email}"
                    )
            for uid in set(tasks) - set(current):
                tasks.pop(uid).cancel()
                log.info("worker: user %s removed; stopped their loop", uid)
        await asyncio.sleep(CHECK_EVERY_S)
