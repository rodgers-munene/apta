"""The `alerts` source: job alert emails from one IMAP label, one parser per sender.

Each run reads the messages received in the last ALERTS_LOOKBACK_DAYS that are not yet in
`alert_emails`, parses them, and records them there in the same transaction as the jobs
(`after_run`), so a crash or a dry run leaves them to be read again. Messages from a sender
with no parser are left unrecorded and logged, so adding a parser later picks them up.

Jobs are stored under their board (`glassdoor`, `linkedin`...), with `via: alerts`.
"""

import asyncio
import logging
from dataclasses import dataclass, replace
from datetime import datetime, timedelta, timezone

import httpx
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert

from app.core.config import get_settings
from app.ingest.alerts.mailbox import Mail, Mailbox
from app.ingest.alerts.page import description_from_page, job_posting
from app.ingest.alerts.parsers import by_board, parser_for, sender_domains
from app.ingest.base import RawPosting, parse_dt
from app.models import AlertEmail
from app.services.pipeline import SessionFactory

log = logging.getLogger(__name__)
DEFAULT_LABEL = "apta-alerts"


class AlertsNotConfigured(RuntimeError):
    pass


@dataclass
class _Read:
    message_id: str
    board: str
    received: datetime
    postings: int
    note: str | None


def mailbox_from_settings() -> Mailbox:
    s = get_settings()
    if not (s.alerts_imap_host and s.alerts_imap_user and s.alerts_imap_password):
        raise AlertsNotConfigured("no alerts mailbox: add one in Settings, Connections")
    return Mailbox(s.alerts_imap_host, s.alerts_imap_user, s.alerts_imap_password,
                   s.alerts_imap_label or DEFAULT_LABEL, port=s.alerts_imap_port)


class AlertsSource:
    name = "alerts"
    description = "Job alert emails (Glassdoor, Wellfound, Google, MyJobMag; LinkedIn, BrighterMonday, Fuzu as parsers are added) over IMAP."

    def __init__(self, mailbox: Mailbox | None = None) -> None:
        self._mailbox = mailbox
        self._session_factory: SessionFactory | None = None
        self._read: list[_Read] = []
        self._pages = 0

    def bind(self, session_factory: SessionFactory) -> None:
        self._session_factory = session_factory

    async def _known(self, since: datetime) -> set[str]:
        if self._session_factory is None:
            return set()
        async with self._session_factory() as session:
            # Processed on or after receipt, so this covers every message in the window.
            rows = await session.scalars(select(AlertEmail.message_id).where(AlertEmail.processed_at >= since))
            return set(rows)

    async def fetch(self, http: httpx.AsyncClient) -> list[RawPosting]:
        self._read, self._pages = [], 0
        mailbox = self._mailbox or mailbox_from_settings()
        since = datetime.now(timezone.utc) - timedelta(days=get_settings().alerts_lookback_days)
        known = await self._known(since - timedelta(days=1))
        mails: list[Mail] = await asyncio.to_thread(mailbox.read, since.date(), known)
        postings: list[RawPosting] = []
        unknown: dict[str, int] = {}
        for mail in sorted(mails, key=lambda m: m.received):
            parser = parser_for(mail.message)
            if parser is None:
                domain = next(iter(sender_domains(mail.message)), "?")
                unknown[domain] = unknown.get(domain, 0) + 1
                continue
            note = None
            try:
                found = parser.parse(mail.message, mail.received)
            except Exception as e:  # one odd email shouldn't stop the rest; it is retried next run
                log.warning("alerts: the %s parser failed on a message (%s); it will be retried", parser.board, e)
                continue
            if not found:
                note = "no jobs found in this email (has the layout changed?)"
                log.warning("alerts: %s email had no jobs the parser could read", parser.board)
            for p in found:
                p.meta = {**p.meta, "email_received": mail.received.isoformat()}
            postings += found
            self._read.append(_Read(mail.message_id, parser.board, mail.received, len(found), note))
        for domain, n in unknown.items():
            log.warning("alerts: %d email(s) from %s have no parser; left unread", n, domain)
        return postings

    async def enrich(self, http: httpx.AsyncClient, raw: RawPosting) -> RawPosting:
        parser = by_board(raw.source or "")
        if parser is None or not parser.fetch_description or not raw.url:
            return raw
        if self._pages >= get_settings().alerts_max_descriptions:
            return raw
        self._pages += 1
        r = await http.get(raw.url)
        r.raise_for_status()
        posting = job_posting(r.text)
        description = description_from_page(r.text)
        if not description:
            return raw
        meta = {k: v for k, v in raw.meta.items() if k != "needs_description"}
        posted_at = raw.posted_at or parse_dt((posting or {}).get("datePosted"))
        return replace(raw, description=description, meta=meta, posted_at=posted_at)

    async def after_run(self, session, report) -> None:
        for r in self._read:
            await session.execute(
                insert(AlertEmail)
                .values(message_id=r.message_id, board=r.board, received_at=r.received, postings=r.postings, note=r.note)
                .on_conflict_do_nothing(index_elements=["user_id", "message_id"])
            )
        self._read = []
