"""Sign-in with Google (OAuth 2.0 authorization code flow) and server-side sessions.

/auth/google/login sends the browser to Google with a random `state`, also kept in a
short-lived cookie. Google sends the browser back to /auth/google/callback with a code; the
API swaps the code for the account's verified email and, if a user has that email (the
invite list), starts a session.

The session cookie holds a random token; the database keeps only its SHA-256, so a copy of
the database or a backup holds no usable sessions.
"""

import asyncio
import hashlib
import secrets
import shutil
import time
from collections import deque
from collections.abc import AsyncIterator
from datetime import datetime, timedelta, timezone
from urllib.parse import urlencode

import httpx
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.db.owner import system
from app.models import Job, User, UserSession
from app.services import pdf

SESSION_COOKIE = "apta_session"
STATE_COOKIE = "apta_oauth_state"
AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URL = "https://oauth2.googleapis.com/token"
USERINFO_URL = "https://openidconnect.googleapis.com/v1/userinfo"


class SignInError(Exception):
    """Google refused the code, or the account has no verified email."""


class RateLimit:
    """At most `limit` requests per `window` seconds from one address. In memory: the API is
    one process, and a restart forgetting the counts is fine for slowing down abuse."""

    def __init__(self, window: float = 600) -> None:
        self.window = window
        self._hits: dict[str, deque[float]] = {}

    def allow(self, key: str, limit: int, now: float | None = None) -> bool:
        if limit <= 0:
            return True
        now = time.monotonic() if now is None else now
        if len(self._hits) > 10_000:  # forget addresses that have gone quiet
            self._hits = {k: q for k, q in self._hits.items() if q and q[-1] > now - self.window}
        hits = self._hits.setdefault(key, deque())
        while hits and hits[0] <= now - self.window:
            hits.popleft()
        if len(hits) >= limit:
            return False
        hits.append(now)
        return True

    def reset(self) -> None:
        self._hits.clear()


# Starting a sign-in and Google's callback, per client address (AUTH_RATE_LIMIT per 10 minutes).
sign_in_limit = RateLimit()


def redirect_uri(settings: Settings) -> str:
    """Must match an authorized redirect URI of the Google client exactly."""
    return settings.public_api_url.rstrip("/") + "/auth/google/callback"


def secure_cookies(settings: Settings) -> bool:
    """Secure cookies are only sent over https, so not on http://localhost."""
    return settings.public_api_url.startswith("https://")


def login_url(settings: Settings, state: str) -> str:
    return AUTH_URL + "?" + urlencode({
        "client_id": settings.google_client_id,
        "redirect_uri": redirect_uri(settings),
        "response_type": "code",
        "scope": "openid email profile",
        "state": state,
        "prompt": "select_account",
    })


async def google_http() -> AsyncIterator[httpx.AsyncClient]:
    """The client that talks to Google; tests replace it with a mock transport."""
    async with httpx.AsyncClient(timeout=15) as http:
        yield http


async def google_account(http: httpx.AsyncClient, settings: Settings, code: str) -> tuple[str, str | None]:
    """Swaps the code for the account's (verified email, name)."""
    try:
        r = await http.post(TOKEN_URL, data={
            "code": code,
            "client_id": settings.google_client_id,
            "client_secret": settings.google_client_secret,
            "redirect_uri": redirect_uri(settings),
            "grant_type": "authorization_code",
        })
        r.raise_for_status()
        access_token = r.json()["access_token"]
        r = await http.get(USERINFO_URL, headers={"Authorization": f"Bearer {access_token}"})
        r.raise_for_status()
        info = r.json()
    except (httpx.HTTPError, KeyError, ValueError) as e:
        raise SignInError(f"Google refused the sign-in: {e!r}") from e
    if not info.get("email") or info.get("email_verified") is not True:
        raise SignInError("the Google account has no verified email")
    return info["email"].strip().lower(), info.get("name")


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


async def find_user(session: AsyncSession, email: str) -> User | None:
    return await session.scalar(select(User).where(User.email == email.strip().lower()))


async def start_session(session: AsyncSession, user: User, settings: Settings) -> str:
    """Saves a new session for `user` and returns the token for the cookie."""
    now = datetime.now(timezone.utc)
    # Clear out this user's expired sessions while we're here.
    await session.execute(delete(UserSession).where(UserSession.user_id == user.id, UserSession.expires_at <= now))
    token = secrets.token_urlsafe(32)
    session.add(UserSession(token_hash=_hash(token), user_id=user.id,
                            expires_at=now + timedelta(days=settings.session_days)))
    user.last_login_at = now
    await session.commit()
    return token


async def user_for_token(session: AsyncSession, token: str | None) -> User | None:
    """The user a session cookie belongs to, or None if it is missing, unknown or expired."""
    if not token:
        return None
    return await session.scalar(
        select(User)
        .join(UserSession, UserSession.user_id == User.id)
        .where(UserSession.token_hash == _hash(token), UserSession.expires_at > datetime.now(timezone.utc))
    )


async def end_session(session: AsyncSession, token: str | None) -> None:
    if token:
        await session.execute(delete(UserSession).where(UserSession.token_hash == _hash(token)))
        await session.commit()


async def ensure_admin(session_factory, settings: Settings) -> None:
    """Makes ADMIN_EMAIL a user and an admin, so its owner can always sign in."""
    email = settings.admin_email.strip().lower()
    if not email:
        return
    async with session_factory() as session:
        user = await find_user(session, email)
        if user is None:
            session.add(User(email=email, is_admin=True))
        elif not user.is_admin:
            user.is_admin = True
        else:
            return
        await session.commit()


async def remove_user(session: AsyncSession, user: User) -> None:
    """Delete a user with all their data (CV, jobs, drafts, applications, settings, runs) and PDFs.

    Their rows go with the user (ON DELETE CASCADE), but jobs first: a draft keeps the CV it
    was made from (RESTRICT), so the CVs can only go once the drafts have. The session sees
    every user's rows from here on (it is the admin's, removing someone else's).
    """
    system(session)
    await session.execute(delete(Job).where(Job.user_id == user.id))
    await session.delete(user)
    await session.commit()
    await asyncio.to_thread(shutil.rmtree, pdf.user_dir(user.id), True)
