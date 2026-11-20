"""Read alert emails from one IMAP label, read-only.

The folder is opened with EXAMINE, and bodies are fetched with BODY.PEEK, so nothing is
marked as read, moved or deleted. Which messages are new is decided by the caller (the
Message-IDs already in `alert_emails`); only those bodies are downloaded.
"""

import email
import imaplib
import logging
import re
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import date, datetime, timezone
from email import policy
from email.message import EmailMessage
from email.utils import parsedate_to_datetime
from hashlib import sha256

log = logging.getLogger(__name__)

_MONTHS = "Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split()
_UID = re.compile(rb"\bUID (\d+)")


class MailboxError(RuntimeError):
    pass


@dataclass
class Mail:
    uid: str
    message_id: str
    received: datetime
    message: EmailMessage


def imap_date(d: date) -> str:
    """IMAP SINCE format (`18-Nov-2026`), independent of the locale."""
    return f"{d.day:02d}-{_MONTHS[d.month - 1]}-{d.year}"


def message_id(msg: EmailMessage) -> str:
    mid = " ".join(str(msg.get("Message-ID") or "").split())
    if mid:
        return mid[:500]
    # No Message-ID (rare): a stable stand-in from headers that don't change.
    basis = "|".join(str(msg.get(h) or "") for h in ("Date", "From", "Subject"))
    return "sha256:" + sha256(basis.encode()).hexdigest()


def received_at(msg: EmailMessage) -> datetime:
    try:
        dt = parsedate_to_datetime(str(msg.get("Date")))
    except (TypeError, ValueError):
        return datetime.now(timezone.utc)
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def _check(typ: str, data, what: str) -> None:
    if typ != "OK":
        detail = b" ".join(d for d in data if isinstance(d, bytes)).decode(errors="replace")[:200]
        raise MailboxError(f"IMAP {what} failed: {detail or typ}")


class Mailbox:
    """One IMAP connection per `read`. `connect` is replaceable for tests."""

    def __init__(
        self,
        host: str,
        user: str,
        password: str,
        label: str,
        port: int = 993,
        connect: Callable[[str, int], imaplib.IMAP4] | None = None,
    ) -> None:
        self.host, self.port, self.user, self.password, self.label = host, port, user, password, label
        self._connect = connect or (lambda h, p: imaplib.IMAP4_SSL(h, p, timeout=60))

    def check(self) -> int:
        """Log in and open the label (read-only). Returns how many messages it holds."""
        imap = self._connect(self.host, self.port)
        try:
            self._login(imap)
            typ, data = imap.select('"' + self.label.replace('"', "") + '"', readonly=True)
            _check(typ, data, f"opening label {self.label!r}")
            try:
                return int(data[0] or 0)
            except (TypeError, ValueError):
                return 0
        finally:
            try:
                imap.logout()
            except Exception:  # already closed; nothing to clean up
                pass

    def _login(self, imap: imaplib.IMAP4) -> None:
        try:
            imap.login(self.user, self.password)
        except imaplib.IMAP4.error as e:
            # The server's message, never the password.
            raise MailboxError(f"IMAP login failed for the alerts mailbox: {e}") from None

    def read(self, since: date, known: Iterable[str]) -> list[Mail]:
        """Messages in the label received on or after `since`, minus the Message-IDs in `known`."""
        known = set(known)
        imap = self._connect(self.host, self.port)
        try:
            self._login(imap)
            typ, data = imap.select('"' + self.label.replace('"', "") + '"', readonly=True)
            _check(typ, data, f"opening label {self.label!r}")
            typ, data = imap.uid("SEARCH", None, "SINCE", imap_date(since))
            _check(typ, data, "search")
            uids = [u.decode() for u in (data[0] or b"").split()]
            if not uids:
                return []
            new = [uid for uid, mid in self._message_ids(imap, uids).items() if mid not in known]
            out = []
            for uid in new:
                typ, data = imap.uid("FETCH", uid, "(BODY.PEEK[])")
                _check(typ, data, "fetch")
                raw = next((d[1] for d in data if isinstance(d, tuple)), None)
                if raw is None:
                    continue
                msg = email.message_from_bytes(raw, policy=policy.default)
                out.append(Mail(uid, message_id(msg), received_at(msg), msg))
            return out
        finally:
            try:
                imap.logout()
            except Exception:  # already closed; nothing to clean up
                pass

    @staticmethod
    def _message_ids(imap: imaplib.IMAP4, uids: list[str]) -> dict[str, str]:
        typ, data = imap.uid("FETCH", ",".join(uids), "(UID BODY.PEEK[HEADER.FIELDS (MESSAGE-ID DATE FROM SUBJECT)])")
        _check(typ, data, "header fetch")
        out: dict[str, str] = {}
        for item in data:
            if not isinstance(item, tuple):
                continue
            m = _UID.search(item[0])
            if m:
                out[m.group(1).decode()] = message_id(email.message_from_bytes(item[1], policy=policy.default))
        return out
