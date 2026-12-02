"""Whose data a script works on.

Every user has their own CV, jobs and settings, so scripts act as one user: APTA_USER if set,
else ADMIN_EMAIL.

    APTA_USER=someone@example.com python -m scripts.seed_cv
"""

import os
import sys

from sqlalchemy import select

from app.core.config import get_settings
from app.db.owner import SessionFactory, owned_factory
from app.db.session import SessionLocal
from app.models import User
from app.services import settings_store


def user_email() -> str:
    return (os.environ.get("APTA_USER") or get_settings().admin_email).strip().lower()


async def user_sessions() -> SessionFactory:
    """Sessions owned by the script's user, with that user's saved settings applied."""
    email = user_email()
    if not email:
        sys.exit("Which user? Set APTA_USER=<email>, or ADMIN_EMAIL in .env.")
    async with SessionLocal() as session:
        user_id = await session.scalar(select(User.id).where(User.email == email))
    if user_id is None:
        sys.exit(f"No user {email}. Invite them first (POST /auth/users), or start the API once for ADMIN_EMAIL.")
    factory = owned_factory(SessionLocal, user_id)
    await settings_store.refresh_with(factory)
    return factory
