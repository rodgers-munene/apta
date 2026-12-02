"""Each user's Groq key and IMAP login, encrypted at rest with SECRETS_KEY from .env.

The values are decrypted only to be laid over get_settings() for that user (settings_store),
so GroqClient and the alerts source use them like the .env ones. The API never returns them:
`status` says only whether each is set, plus the IMAP host and login name.

Whose key and mailbox a user gets:
- Groq: their own saved key; else GROQ_API_KEY from .env, which is the admin's, shared with
  other users up to GROQ_SHARED_TOKENS_PER_USER tokens a day each (0 = not shared).
- IMAP: their own saved login; the admin falls back to ALERTS_IMAP_* in .env, nobody else does.
"""

import base64
import hashlib
import logging
from typing import Any

from cryptography.fernet import Fernet, InvalidToken
from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.db.owner import owner_of
from app.models import UserSecret

log = logging.getLogger(__name__)

GROQ = ("groq_api_key",)
IMAP = ("alerts_imap_host", "alerts_imap_port", "alerts_imap_user", "alerts_imap_password")
NAMES = GROQ + IMAP


class SecretsKeyMissing(RuntimeError):
    """SECRETS_KEY is empty, so nothing can be saved."""


def _fernet() -> Fernet:
    key = get_settings.env().secrets_key
    if not key:
        raise SecretsKeyMissing("Saving keys and passwords needs SECRETS_KEY in .env (any long random string).")
    # Any string works as SECRETS_KEY; Fernet wants 32 url-safe base64 bytes.
    return Fernet(base64.urlsafe_b64encode(hashlib.sha256(key.encode()).digest()))


def can_save() -> bool:
    return bool(get_settings.env().secrets_key)


def encrypt(value: str) -> str:
    return _fernet().encrypt(value.encode()).decode()


def decrypt(token: str) -> str:
    return _fernet().decrypt(token.encode()).decode()


async def load(session: AsyncSession) -> dict[str, str]:
    """The session owner's saved values, decrypted. Unreadable ones (SECRETS_KEY changed) are skipped."""
    rows = (await session.scalars(select(UserSecret))).all()
    if not rows:
        return {}
    out: dict[str, str] = {}
    for row in rows:
        try:
            out[row.name] = decrypt(row.ciphertext)
        except (InvalidToken, SecretsKeyMissing):
            log.warning("secrets: saved %s for user %s can't be read (SECRETS_KEY changed?)", row.name,
                        owner_of(session))
    return out


async def put(session: AsyncSession, values: dict[str, str]) -> None:
    """Save (encrypt) these values for the session owner. Commits."""
    uid = owner_of(session)
    for name, value in values.items():
        assert name in NAMES, name
        stmt = insert(UserSecret).values(user_id=uid, name=name, ciphertext=encrypt(value))
        await session.execute(
            stmt.on_conflict_do_update(
                index_elements=[UserSecret.user_id, UserSecret.name],
                set_={"ciphertext": stmt.excluded.ciphertext, "updated_at": stmt.excluded.updated_at},
            )
        )
    await session.commit()


async def remove(session: AsyncSession, names: tuple[str, ...]) -> None:
    await session.execute(delete(UserSecret).where(UserSecret.name.in_(names)))
    await session.commit()


def has_imap(saved: dict[str, str]) -> bool:
    return all(saved.get(n) for n in ("alerts_imap_host", "alerts_imap_user", "alerts_imap_password"))


def overlay(saved: dict[str, str], *, is_admin: bool) -> dict[str, Any]:
    """The Settings fields for this user's Groq key and IMAP login."""
    env = get_settings.env()
    fields: dict[str, Any] = {}
    if saved.get("groq_api_key"):
        fields.update(groq_api_key=saved["groq_api_key"], groq_key_source="own", groq_user_daily_tokens=0)
    elif env.groq_api_key and is_admin:
        fields.update(groq_key_source="shared", groq_user_daily_tokens=0)
    elif env.groq_api_key and env.groq_shared_tokens_per_user > 0:
        fields.update(groq_key_source="shared", groq_user_daily_tokens=env.groq_shared_tokens_per_user)
    else:
        fields.update(groq_api_key="", groq_key_source="none", groq_user_daily_tokens=0)

    if has_imap(saved):
        fields.update(
            alerts_imap_host=saved["alerts_imap_host"],
            alerts_imap_port=int(saved.get("alerts_imap_port") or 993),
            alerts_imap_user=saved["alerts_imap_user"],
            alerts_imap_password=saved["alerts_imap_password"],
        )
    elif not is_admin:  # ALERTS_IMAP_* in .env is the admin's mailbox
        fields.update(alerts_imap_host="", alerts_imap_user="", alerts_imap_password="")
    return fields
