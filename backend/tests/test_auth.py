"""Sign-in with Google, sessions and invites. Google is faked with httpx.MockTransport."""

from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest
from httpx import AsyncClient
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import current_user
from app.core.config import get_settings
from app.main import app
from app.models import User, UserSession
from app.services import auth

WEB = "http://web.test"
CALLBACK = "http://test/auth/google/callback"


@pytest.fixture(autouse=True)
def google_client(monkeypatch):
    """A made-up Google client and URLs, so the real .env never reaches these tests."""
    monkeypatch.setenv("GOOGLE_CLIENT_ID", "zz-client.apps.googleusercontent.com")
    monkeypatch.setenv("GOOGLE_CLIENT_SECRET", "zz-secret")
    monkeypatch.setenv("PUBLIC_API_URL", "http://test")
    monkeypatch.setenv("PUBLIC_WEB_URL", WEB)
    get_settings.cache_clear()
    auth.sign_in_limit.reset()
    yield
    get_settings.cache_clear()
    auth.sign_in_limit.reset()


class FakeGoogle:
    """Answers the token and userinfo requests; tests change what it says."""

    def __init__(self) -> None:
        self.email, self.verified, self.refuse = "zz.invitee@example.com", True, False
        self.requests: list[httpx.Request] = []

    def handler(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if str(request.url) == auth.TOKEN_URL:
            if self.refuse:
                return httpx.Response(400, json={"error": "invalid_grant"})
            return httpx.Response(200, json={"access_token": "zz-access", "token_type": "Bearer"})
        if str(request.url) == auth.USERINFO_URL and request.headers["authorization"] == "Bearer zz-access":
            return httpx.Response(200, json={"email": self.email, "email_verified": self.verified, "name": "ZZ Invitee"})
        return httpx.Response(401)


@pytest.fixture
def google() -> FakeGoogle:
    fake = FakeGoogle()

    async def override():
        async with httpx.AsyncClient(transport=httpx.MockTransport(fake.handler)) as http:
            yield http

    app.dependency_overrides[auth.google_http] = override
    yield fake
    app.dependency_overrides.pop(auth.google_http, None)


async def sign_in(client: AsyncClient) -> httpx.Response:
    """What a browser does: /login, then Google sends it back to the callback with the state."""
    client.cookies.clear()
    login = await client.get("/auth/google/login")
    assert login.status_code == 302
    state = parse_qs(urlsplit(login.headers["location"]).query)["state"][0]
    return await client.get("/auth/google/callback", params={"code": "zz-code", "state": state})


async def invite(session: AsyncSession, email: str = "zz.invitee@example.com") -> User:
    u = User(email=email)
    session.add(u)
    await session.flush()
    return u


# --- what needs signing in -------------------------------------------------------------

OPEN = {"/", "/health", "/auth/google/login", "/auth/google/callback", "/auth/logout"}


def _needs_sign_in(dependant) -> bool:
    return any(d.call is current_user or _needs_sign_in(d) for d in dependant.dependencies)


def test_every_other_route_needs_sign_in():
    """A new router included without `dependencies=signed_in` fails here."""
    open_routes = {r.path for r in app.routes if hasattr(r, "dependant") and not _needs_sign_in(r.dependant)}
    assert open_routes == OPEN


async def test_signed_out_is_refused(client: AsyncClient):
    client.cookies.clear()
    assert (await client.get("/health")).status_code == 200
    for path in ("/jobs", "/applications", "/settings", "/ingest/runs", "/auth/me", "/auth/users"):
        assert (await client.get(path)).status_code == 401, path


async def test_me(client: AsyncClient, user: User):
    body = (await client.get("/auth/me")).json()
    assert (body["email"], body["is_admin"]) == (user.email, True)


async def test_expired_session_is_refused(client: AsyncClient, session: AsyncSession):
    await session.execute(update(UserSession).values(expires_at=datetime.now(timezone.utc) - timedelta(minutes=1)))
    assert (await client.get("/jobs")).status_code == 401


# --- signing in -------------------------------------------------------------------------


async def test_login_redirects_to_google(client: AsyncClient):
    r = await client.get("/auth/google/login")
    assert r.status_code == 302
    url = urlsplit(r.headers["location"])
    q = parse_qs(url.query)
    assert f"{url.scheme}://{url.netloc}{url.path}" == auth.AUTH_URL
    assert q["client_id"] == ["zz-client.apps.googleusercontent.com"]
    assert q["redirect_uri"] == [CALLBACK]
    assert q["scope"] == ["openid email profile"]
    assert q["state"] == [client.cookies[auth.STATE_COOKIE]]


async def test_too_many_sign_ins_from_one_address(client: AsyncClient, monkeypatch):
    monkeypatch.setenv("AUTH_RATE_LIMIT", "3")
    get_settings.cache_clear()
    for _ in range(3):
        r = await client.get("/auth/google/login")
        assert r.headers["location"].startswith(auth.AUTH_URL)
    # The 4th request, here Google's callback, is turned away before anything else is checked.
    r = await client.get("/auth/google/callback?code=x&state=y")
    assert r.headers["location"] == f"{WEB}/signin?error=too_many"
    r = await client.get("/auth/google/login")
    assert r.headers["location"] == f"{WEB}/signin?error=too_many"


def test_rate_limit_window():
    limit = auth.RateLimit(window=60)
    assert [limit.allow("a", 2, now=t) for t in (0, 1, 2)] == [True, True, False]
    assert limit.allow("b", 2, now=2)  # per address
    assert limit.allow("a", 2, now=60.5)  # the first hit has left the window
    assert not limit.allow("a", 2, now=60.8)  # the second hasn't
    assert all(limit.allow("a", 0, now=62) for _ in range(5))  # 0: no limit


async def test_login_without_a_google_client(client: AsyncClient, monkeypatch):
    monkeypatch.setenv("GOOGLE_CLIENT_ID", "")
    get_settings.cache_clear()
    r = await client.get("/auth/google/login")
    assert r.headers["location"] == f"{WEB}/signin?error=not_configured"


async def test_invited_user_signs_in(client: AsyncClient, session: AsyncSession, google: FakeGoogle):
    await invite(session)
    google.email = "ZZ.Invitee@Example.COM"  # Google's spelling doesn't matter
    r = await sign_in(client)
    assert (r.status_code, r.headers["location"]) == (303, f"{WEB}/")
    me = (await client.get("/auth/me")).json()
    assert me["email"] == "zz.invitee@example.com"
    assert me["name"] == "ZZ Invitee" and me["last_login_at"]
    # The code was swapped with the same redirect URI, and only the token's hash is stored.
    form = parse_qs(google.requests[0].content.decode())
    assert form["code"] == ["zz-code"] and form["redirect_uri"] == [CALLBACK]
    token = r.cookies[auth.SESSION_COOKIE]
    stored = (await session.scalars(select(UserSession.token_hash))).all()
    assert token not in stored and auth._hash(token) in stored


async def test_uninvited_user_is_refused(client: AsyncClient, google: FakeGoogle):
    google.email = "zz.stranger@example.com"
    r = await sign_in(client)
    assert r.headers["location"] == f"{WEB}/signin?error=not_invited"
    assert auth.SESSION_COOKIE not in r.cookies
    assert (await client.get("/auth/me")).status_code == 401


async def test_unverified_email_is_refused(client: AsyncClient, session: AsyncSession, google: FakeGoogle):
    await invite(session)
    google.verified = False
    assert (await sign_in(client)).headers["location"] == f"{WEB}/signin?error=failed"


async def test_google_refusing_the_code(client: AsyncClient, google: FakeGoogle):
    google.refuse = True
    assert (await sign_in(client)).headers["location"] == f"{WEB}/signin?error=failed"


async def test_callback_checks_the_state(client: AsyncClient, google: FakeGoogle):
    await client.get("/auth/google/login")
    r = await client.get("/auth/google/callback", params={"code": "zz-code", "state": "zz-forged"})
    assert r.headers["location"] == f"{WEB}/signin?error=expired"
    assert google.requests == []  # Google was never asked


async def test_cancelled_on_google(client: AsyncClient):
    r = await client.get("/auth/google/callback", params={"error": "access_denied"})
    assert r.headers["location"] == f"{WEB}/signin?error=cancelled"


async def test_logout_ends_the_session(client: AsyncClient):
    token = client.cookies[auth.SESSION_COOKIE]
    assert (await client.post("/auth/logout")).status_code == 204
    client.cookies.clear()
    client.cookies.set(auth.SESSION_COOKIE, token)  # an old copy of the cookie
    assert (await client.get("/auth/me")).status_code == 401


# --- the admin and invites --------------------------------------------------------------


async def test_ensure_admin(session: AsyncSession, monkeypatch):
    @asynccontextmanager
    async def factory():
        yield session

    monkeypatch.setenv("ADMIN_EMAIL", " ZZ.Boss@Example.com ")
    get_settings.cache_clear()
    await auth.ensure_admin(factory, get_settings())
    await auth.ensure_admin(factory, get_settings())  # a second start changes nothing
    [boss] = (await session.scalars(select(User).where(User.email == "zz.boss@example.com"))).all()
    assert boss.is_admin


async def test_invite_and_remove(client: AsyncClient):
    r = await client.post("/auth/users", json={"email": " ZZ.New@Example.com "})
    assert r.status_code == 201 and r.json()["email"] == "zz.new@example.com"
    assert (await client.post("/auth/users", json={"email": "zz.new@example.com"})).status_code == 409
    assert (await client.post("/auth/users", json={"email": "not-an-email"})).status_code == 422
    assert "zz.new@example.com" in [u["email"] for u in (await client.get("/auth/users")).json()]
    assert (await client.delete(f"/auth/users/{r.json()['id']}")).status_code == 204
    assert (await client.delete(f"/auth/users/{r.json()['id']}")).status_code == 404


async def test_admin_cannot_remove_themselves(client: AsyncClient, user: User):
    assert (await client.delete(f"/auth/users/{user.id}")).status_code == 409


async def test_invites_are_for_admins_only(client: AsyncClient, session: AsyncSession, user: User):
    user.is_admin = False
    await session.flush()
    assert (await client.get("/auth/users")).status_code == 403
    assert (await client.post("/auth/users", json={"email": "zz.new@example.com"})).status_code == 403


async def test_removing_a_user_signs_them_out(client: AsyncClient, session: AsyncSession):
    other = await invite(session, "zz.other@example.com")
    token = await auth.start_session(session, other, get_settings())
    assert (await client.delete(f"/auth/users/{other.id}")).status_code == 204
    client.cookies.clear()
    client.cookies.set(auth.SESSION_COOKIE, token)
    assert (await client.get("/auth/me")).status_code == 401
