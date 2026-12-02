"""How many Groq tokens a user may still spend today.

Every draft records its token usage and whose key made it (`generation_meta.groq_key`: "own"
or "shared"; older drafts were all made with the .env key, so count as shared).

- A user tailoring with the shared key (GROQ_API_KEY, Apta's) may use up to
  GROQ_SHARED_TOKENS_PER_USER tokens in any 24 hours, if that is set (0 = no per-user cap),
  for manual and automatic tailoring alike.
- Auto-tailoring also stops before the key's whole day would pass GROQ_DAILY_TOKEN_LIMIT: for
  the shared key that counts everyone's drafts with it, for a user's own key only theirs.
"""

from datetime import datetime, timedelta

from sqlalchemy import Integer, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.models import TailoredDraft

# A tailor call plus its repair attempt can take two prompts' worth; without history, assume this.
DEFAULT_JOB_TOKENS = 9000


def _usage_tokens():
    usage = TailoredDraft.generation_meta["usage"]
    return func.coalesce(usage["prompt_tokens"].astext.cast(Integer), 0) + func.coalesce(
        usage["completion_tokens"].astext.cast(Integer), 0
    )


def _with_key(key: str):
    made_with = func.coalesce(TailoredDraft.generation_meta["groq_key"].astext, "shared")
    return made_with == key


async def tokens_last_24h(session: AsyncSession, now: datetime, *, key: str | None = None,
                          everyone: bool = False) -> int:
    """Tokens of the last 24 hours' drafts: the session owner's (optionally only those made with
    `key`), or with `everyone` every user's made with `key`."""
    query = select(func.coalesce(func.sum(_usage_tokens()), 0)).where(
        TailoredDraft.created_at >= now - timedelta(hours=24)
    )
    if key is not None:
        query = query.where(_with_key(key))
    if everyone:
        # Connection-level execution skips the per-user filter (app.db.owner): this is a total, no rows leave.
        conn = await session.connection()
        return int(await conn.scalar(query) or 0)
    return int(await session.scalar(query) or 0)


async def estimate_job_tokens(session: AsyncSession) -> int:
    """1.5x the average of the owner's last 20 drafts (repairs and longer postings happen), or a default."""
    recent = select(_usage_tokens().label("t")).order_by(TailoredDraft.created_at.desc()).limit(20).subquery()
    avg = await session.scalar(select(func.avg(recent.c.t)))
    return max(DEFAULT_JOB_TOKENS, int(float(avg or 0) * 1.5))


async def refusal(session: AsyncSession, now: datetime, *, auto: bool) -> str | None:
    """Why the next job can't be tailored now, or None if it fits."""
    s = get_settings()
    if auto and s.groq_key_source == "none":  # by hand, the job fails with GroqClient's own message
        return "No Groq key: ask whoever runs Apta to set GROQ_API_KEY, or add a key in Settings, Connections."
    need = await estimate_job_tokens(session)
    if s.groq_key_source == "shared" and s.groq_user_daily_tokens:
        used = await tokens_last_24h(session, now, key="shared")
        if used + need > s.groq_user_daily_tokens:
            return (
                f"Your daily share of Apta's Groq key is used up ({used:,} of {s.groq_user_daily_tokens:,} tokens "
                "in the last 24 hours). Ask whoever runs Apta to raise the limit, or try again later."
            )
    if auto and s.groq_daily_token_limit:
        if s.groq_key_source == "shared":
            used = await tokens_last_24h(session, now, key="shared", everyone=True)
        else:
            used = await tokens_last_24h(session, now, key="own")
        if used + need > s.groq_daily_token_limit:
            return (
                f"{used:,} tokens used in 24 h + ~{need:,} for the next job would pass the daily token "
                f"limit of {s.groq_daily_token_limit:,}"
            )
    return None
