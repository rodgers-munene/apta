"""Each user's Groq key and mailbox (encrypted, never returned), budgets on the shared key,
and the worker running every user on their own, a failure of one not stopping the others."""

from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import func, select

from app.core.config import get_settings
from app.db.owner import own, system
from app.ingest import worker
from app.ingest.sources import REGISTRY
from app.models import IngestRun, Job, JobStatus, UserSecret
from app.services import secrets
from app.services.groq_client import LLMError
from tests.test_ingest import FakeSource, factory, posting  # noqa: F401  (fixture)
from tests.test_owner import other  # noqa: F401  (fixture)
from tests.test_tailor import FakeLLM, good_output, make_job, use_llm  # noqa: F401  (fixture)

SHARED = "zz-shared-groq-key-0001"
B_KEY = "zz-b-own-groq-key-0002"
B_PASSWORD = "zz-b-imap-app-password"


@pytest.fixture
def secrets_key(monkeypatch):
    monkeypatch.setenv("SECRETS_KEY", "zz-test-secrets-key-not-for-real-use")
    monkeypatch.setenv("GROQ_API_KEY", SHARED)
    monkeypatch.setenv("ALERTS_IMAP_HOST", "imap.admin.example")
    monkeypatch.setenv("ALERTS_IMAP_USER", "admin@example.com")
    monkeypatch.setenv("ALERTS_IMAP_PASSWORD", "zz-admin-imap-password")
    get_settings.cache_clear()


def test_encryption_round_trip(secrets_key, monkeypatch) -> None:
    token = secrets.encrypt(B_KEY)
    assert B_KEY not in token and secrets.decrypt(token) == B_KEY
    monkeypatch.setenv("SECRETS_KEY", "")
    get_settings.cache_clear()
    with pytest.raises(secrets.SecretsKeyMissing):
        secrets.encrypt("x")


async def test_saved_keys_are_encrypted_and_never_returned(other, session, secrets_key) -> None:
    imap = {"host": "imap.b.example", "port": 993, "user": "b@example.com", "password": B_PASSWORD}
    assert (await other.put("/settings/secrets/imap", json={**imap, "password": None})).status_code == 422
    r = await other.put("/settings/secrets/groq", json={"api_key": B_KEY})
    assert r.status_code == 200 and r.json()["groq"]["own_key"] and r.json()["groq"]["source"] == "own"
    r = await other.put("/settings/secrets/imap", json=imap)
    assert r.json()["imap"] == {"source": "saved", "host": "imap.b.example", "port": 993, "user": "b@example.com",
                                "password_set": True}
    # Changing the host without retyping the password keeps it.
    r = await other.put("/settings/secrets/imap", json={**imap, "host": "imap2.b.example", "password": None})
    assert r.status_code == 200 and r.json()["imap"]["password_set"]

    for path in ("/settings/secrets", "/settings", "/settings/schedule", "/auth/me"):
        text = (await other.get(path)).text
        assert B_KEY not in text and B_PASSWORD not in text and SHARED not in text, path
    system(session)
    stored = (await session.scalars(select(UserSecret.ciphertext))).all()
    assert len(stored) == 5 and not any(B_KEY in c or B_PASSWORD in c for c in stored)

    r = await other.delete("/settings/secrets/groq")
    assert r.json()["groq"]["own_key"] is False


async def test_nothing_is_saved_without_secrets_key(other, monkeypatch) -> None:
    monkeypatch.setenv("SECRETS_KEY", "")
    get_settings.cache_clear()
    assert (await other.get("/settings/secrets")).json()["can_save"] is False
    assert (await other.put("/settings/secrets/groq", json={"api_key": B_KEY})).status_code == 503


async def test_whose_key_and_mailbox_each_user_gets(client, other, secrets_key, monkeypatch) -> None:
    # The admin: the .env key (no cap of their own) and the .env mailbox.
    mine = (await client.get("/settings/secrets")).json()
    assert mine["groq"]["source"] == "shared" and mine["groq"]["daily_tokens"] is None
    assert mine["imap"]["source"] == "env"
    # Anyone else: the .env key with no cap by default, and never the admin's mailbox.
    theirs = (await other.get("/settings/secrets")).json()
    assert theirs["groq"]["source"] == "shared" and theirs["groq"]["daily_tokens"] is None
    assert theirs["imap"] == {"source": "none", "host": "", "port": 993, "user": "", "password_set": False}
    # B's own key is B's only.
    await other.put("/settings/secrets/groq", json={"api_key": B_KEY})
    assert (await client.get("/settings/secrets")).json()["groq"]["own_key"] is False
    # An optional per-user cap on the .env key.
    monkeypatch.setenv("GROQ_SHARED_TOKENS_PER_USER", "20000")
    get_settings.cache_clear()
    await other.delete("/settings/secrets/groq")
    assert (await other.get("/settings/secrets")).json()["groq"]["daily_tokens"] == 20000
    # No .env key and none of their own: nothing to tailor with.
    monkeypatch.setenv("GROQ_API_KEY", "")
    get_settings.cache_clear()
    assert (await other.get("/settings/secrets")).json()["groq"]["source"] == "none"


async def test_the_shared_key_budget_stops_tailoring_by_hand(
    other, secrets_key, monkeypatch, cv_data, use_llm
) -> None:
    monkeypatch.setenv("GROQ_SHARED_TOKENS_PER_USER", "1000")  # less than one job
    get_settings.cache_clear()
    await other.post("/cv", json={"label": "zz", "data": cv_data})
    job_id = await make_job(other)
    r = await other.post(f"/jobs/{job_id}/tailor")
    assert r.status_code == 429 and "Groq key" in r.json()["detail"]
    # With their own key the share doesn't apply.
    await other.put("/settings/secrets/groq", json={"api_key": B_KEY})
    use_llm(FakeLLM(good_output()))  # the run goes ahead, with a fake Groq
    assert (await other.post(f"/jobs/{job_id}/tailor")).status_code == 202


async def test_no_per_user_cap_by_default(other, secrets_key, monkeypatch, cv_data, use_llm) -> None:
    """GROQ_SHARED_TOKENS_PER_USER=0 (the default): the same job a 1,000-token cap refuses goes ahead."""
    monkeypatch.setenv("GROQ_SHARED_TOKENS_PER_USER", "0")
    get_settings.cache_clear()
    await other.post("/cv", json={"label": "zz", "data": cv_data})
    job_id = await make_job(other)
    use_llm(FakeLLM(good_output()))  # the run goes ahead, with a fake Groq
    assert (await other.post(f"/jobs/{job_id}/tailor")).status_code == 202


async def test_two_users_each_get_their_own_queue_and_one_failing_doesnt_stop_the_other(
    client, other, session, factory, secrets_key, monkeypatch, cv_data
) -> None:
    raws = [posting(1, title="Backend Engineer", description="<p>Python and PostgreSQL.</p>", remote=True,
                    location="Remote, worldwide")]
    monkeypatch.setitem(REGISTRY, "fake", lambda: FakeSource("fake", raws))
    for c in (client, other):
        await c.post("/cv", json={"label": "zz", "data": cv_data})
        r = await c.patch("/settings", json={"schedule": {"sources": ["fake", "alerts"]}, "auto_tailor": {"top_n": 1}})
        assert r.status_code == 200, r.text
    # B's own key is revoked and B has no mailbox; A's are fine.
    await other.put("/settings/secrets/groq", json={"api_key": B_KEY})
    monkeypatch.setattr("app.ingest.alerts.source.AlertsSource.fetch", _admin_mailbox_only)

    def llm():
        if get_settings().groq_api_key == B_KEY:
            raise LLMError("Invalid API key")
        return FakeLLM(good_output())

    now = datetime.now(timezone.utc)
    clocks = [worker.UserClock(other.user.id, "zz.other"), worker.UserClock(client_user_id(session), "zz.tester")]
    for clock in clocks:  # B first: its failures must not keep A from running
        clock.prev = now - timedelta(hours=7)  # a slot is due
        await worker.user_turn(clock, factory, llm, now=now)

    for clock, expect in zip(clocks, (JobStatus.failed, JobStatus.in_review)):
        own(session, clock.user_id)
        jobs = (await session.scalars(select(Job).where(Job.source == "fake"))).all()
        assert [j.status for j in jobs] == [expect], clock.email
        runs = {r.source: r for r in await session.scalars(select(IngestRun))}
        assert runs["fake"].error is None and runs["fake"].trigger == "schedule"
        assert (runs["alerts"].error is None) == (clock.email == "zz.tester")
    system(session)
    assert await session.scalar(select(func.count()).select_from(Job).where(Job.source == "fake")) == 2


def client_user_id(session):
    return session.info["test_user"].id


async def _admin_mailbox_only(self, http):
    """The alerts source for the test: works for whoever has a mailbox, else fails as it would."""
    from app.ingest.alerts.source import mailbox_from_settings

    mailbox_from_settings()  # raises AlertsNotConfigured for B
    return []
