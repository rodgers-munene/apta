import re
import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict, field_validator


class UserRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    email: str
    name: str | None
    is_admin: bool
    created_at: datetime
    last_login_at: datetime | None


class InviteRequest(BaseModel):
    """The email of the Google account to let in."""

    email: str

    @field_validator("email")
    @classmethod
    def _email(cls, v: str) -> str:
        v = v.strip().lower()
        if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", v):
            raise ValueError("not an email address")
        return v
