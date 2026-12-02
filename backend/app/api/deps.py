"""Dependencies that tests override (no real Groq calls, test DB session, a signed-in user)."""

from typing import Annotated

from fastapi import Cookie, Depends, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.session import SessionLocal, get_session
from app.models import User
from app.services import auth
from app.services.groq_client import GroqClient
from app.services.pipeline import LLMFactory, SessionFactory


def get_session_factory() -> SessionFactory:
    return SessionLocal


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
    return user


async def require_admin(user: User = Depends(current_user)) -> User:
    """403 unless the signed-in user is an admin."""
    if not user.is_admin:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Admins only")
    return user
