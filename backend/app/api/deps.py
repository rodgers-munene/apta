"""Dependencies that tests override (no real Groq calls, test DB session)."""

from app.db.session import SessionLocal
from app.services.groq_client import GroqClient
from app.services.pipeline import LLMFactory, SessionFactory


def get_session_factory() -> SessionFactory:
    return SessionLocal


def get_llm_factory() -> LLMFactory:
    # A factory, not a client: a missing API key then fails the job with a
    # readable error instead of failing the request.
    return GroqClient
