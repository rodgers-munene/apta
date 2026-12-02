"""Dependencies that tests override (no real Groq calls, test DB session, a signed-in user).

`current_user` also makes the request's database session the user's (app.db.owner): from then
on every query sees only their rows. It runs first on every signed-in route (a router
dependency), and FastAPI hands the same session to the route.
"""

from typing import Annotated

from fastapi import Cookie, Depends, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.owner import own, owned_factory
from app.db.session import SessionLocal, get_session
from app.models import User
from app.services import auth, settings_store
from app.services.groq_client import GroqClient
from app.services.pipeline import LLMFactory, SessionFactory


def get_llm_factory() -> LLMFactory:
    # A factory, not a client: a missing API key then fails the job with a
    # readable error instead of failing the request.
    return GroqClient


async def current_user(
    token: Annotated[str | None, Cookie(alias=auth.SESSION_COOKIE)] = None,
    session: AsyncSession = Depends(get_session),
) -> User:
    """The signed-in user, from the session cookie; 401 without a valid one."""
    user = await auth.user_for_token(session, token)
    if user is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Not signed in")
    own(session, user.id)
    await settings_store.refresh(session)  # their saved settings, for this request only
    return user


def base_session_factory() -> SessionFactory:
    """Where background work gets its sessions; tests point it at the test database."""
    return SessionLocal


def get_session_factory(
    user: User = Depends(current_user), factory: SessionFactory = Depends(base_session_factory)
) -> SessionFactory:
    """Sessions for work that outlives the request (tailoring, ingest runs), owned by the user."""
    return owned_factory(factory, user.id)


async def require_admin(user: User = Depends(current_user)) -> User:
    """403 unless the signed-in user is an admin."""
    if not user.is_admin:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Admins only")
    return user
