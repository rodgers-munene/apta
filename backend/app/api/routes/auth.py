import logging
import secrets
import uuid
from typing import Annotated

import httpx
from fastapi import APIRouter, Cookie, Depends, HTTPException, Request, Response, status
from fastapi.responses import RedirectResponse
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import current_user, require_admin
from app.core.config import get_settings
from app.db.session import get_session
from app.models import User
from app.schemas.auth import InviteRequest, UserRead
from app.services import auth

log = logging.getLogger(__name__)

router = APIRouter(prefix="/auth", tags=["auth"])


def _back(error: str | None = None) -> RedirectResponse:
    """Back to the web app: its home page, or the sign-in page with why it failed."""
    web = get_settings().public_web_url.rstrip("/")
    resp = RedirectResponse(f"{web}/signin?error={error}" if error else f"{web}/", status_code=303)
    resp.delete_cookie(auth.STATE_COOKIE, path="/auth")
    return resp


def _too_many(request: Request) -> bool:
    """Over AUTH_RATE_LIMIT sign-in requests from this address in 10 minutes. Behind a proxy
    the address comes from X-Forwarded-For (uvicorn --proxy-headers, FORWARDED_ALLOW_IPS)."""
    ip = request.client.host if request.client else "?"
    if auth.sign_in_limit.allow(ip, get_settings().auth_rate_limit):
        return False
    log.warning("sign-in refused: too many attempts from %s", ip)
    return True


@router.get("/google/login", response_class=RedirectResponse, status_code=302)
async def google_login(request: Request) -> RedirectResponse:
    """Start signing in: redirects to Google. Open it in the browser (Swagger can't follow it)."""
    s = get_settings()
    if _too_many(request):
        return _back("too_many")
    if not s.google_client_id or not s.google_client_secret:
        return _back("not_configured")
    state = secrets.token_urlsafe(24)
    resp = RedirectResponse(auth.login_url(s, state), status_code=302)
    resp.set_cookie(auth.STATE_COOKIE, state, max_age=600, path="/auth",
                    httponly=True, secure=auth.secure_cookies(s), samesite="lax")
    return resp


@router.get("/google/callback", include_in_schema=False)
async def google_callback(
    request: Request,
    code: str | None = None,
    state: str | None = None,
    error: str | None = None,
    state_cookie: Annotated[str | None, Cookie(alias=auth.STATE_COOKIE)] = None,
    session: AsyncSession = Depends(get_session),
    http: httpx.AsyncClient = Depends(auth.google_http),
) -> RedirectResponse:
    """Where Google sends the browser back. Errors go to /signin?error=<why>."""
    s = get_settings()
    if _too_many(request):
        return _back("too_many")
    if error or not code:
        return _back("cancelled")
    if not (state and state_cookie and secrets.compare_digest(state, state_cookie)):
        return _back("expired")
    try:
        email, name = await auth.google_account(http, s, code)
    except auth.SignInError as e:
        log.warning("sign-in failed: %s", e)
        return _back("failed")
    user = await auth.find_user(session, email)
    if user is None:
        log.info("sign-in refused: not invited")
        return _back("not_invited")
    if name and not user.name:
        user.name = name
    token = await auth.start_session(session, user, s)
    resp = _back()
    resp.set_cookie(auth.SESSION_COOKIE, token, max_age=s.session_days * 86400, path="/",
                    httponly=True, secure=auth.secure_cookies(s), samesite="lax")
    return resp


@router.get("/me", response_model=UserRead, responses={401: {"description": "Not signed in."}})
async def me(user: User = Depends(current_user)) -> User:
    """Who is signed in."""
    return user


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT, response_class=Response)
async def logout(
    token: Annotated[str | None, Cookie(alias=auth.SESSION_COOKIE)] = None,
    session: AsyncSession = Depends(get_session),
) -> Response:
    """Ends this session and clears the cookie."""
    await auth.end_session(session, token)
    resp = Response(status_code=status.HTTP_204_NO_CONTENT)
    resp.delete_cookie(auth.SESSION_COOKIE, path="/")
    return resp


@router.get("/users", response_model=list[UserRead])
async def list_users(
    _: User = Depends(require_admin), session: AsyncSession = Depends(get_session)
) -> list[User]:
    """Everyone invited (admins only)."""
    return list(await session.scalars(select(User).order_by(User.created_at)))


@router.post(
    "/users",
    response_model=UserRead,
    status_code=status.HTTP_201_CREATED,
    responses={409: {"description": "Already invited."}},
)
async def invite_user(
    body: InviteRequest, _: User = Depends(require_admin), session: AsyncSession = Depends(get_session)
) -> User:
    """Invite someone by the email of their Google account (admins only)."""
    if await auth.find_user(session, body.email):
        raise HTTPException(status.HTTP_409_CONFLICT, "Already invited")
    user = User(email=body.email)
    session.add(user)
    await session.commit()
    await session.refresh(user)
    return user


@router.delete(
    "/users/{user_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    response_class=Response,
    responses={404: {"description": "No such user."}, 409: {"description": "You can't remove yourself."}},
)
async def remove_user(
    user_id: uuid.UUID, admin: User = Depends(require_admin), session: AsyncSession = Depends(get_session)
) -> Response:
    """Remove someone and everything that is theirs: sessions, CV, jobs, drafts, applications,
    settings and PDFs (admins only). This can't be undone."""
    user = await session.get(User, user_id)
    if user is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No such user")
    if user.id == admin.id:
        raise HTTPException(status.HTTP_409_CONFLICT, "You can't remove yourself")
    await auth.remove_user(session, user)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
