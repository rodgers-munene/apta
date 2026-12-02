"""Each user's own data: user B can't see, change or download anything of user A's, even by id."""

import uuid
from collections.abc import AsyncIterator

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import func, select

from app.core.config import get_settings
from app.db.owner import OwnerMissing, own, system
from app.main import app
from app.models import AppSetting, Job, MasterCV, User
from app.services import auth
from tests.test_applications import approved_job, apply
from tests.test_pdf import storage  # noqa: F401  (fixture)
from tests.test_tailor import FakeLLM, cv, good_output, make_job, use_llm  # noqa: F401  (fixtures)


@pytest.fixture
async def other(session, client) -> AsyncIterator[AsyncClient]:
    """User B, not an admin, signed in on the same test database."""
    b = User(email="zz.other@example.com", name="ZZ Other")
    session.add(b)
    await session.flush()
    token = await auth.start_session(session, b, get_settings())
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test", cookies={auth.SESSION_COOKIE: token}
    ) as c:
        c.user = b  # type: ignore[attr-defined]
        yield c


async def test_b_gets_404_for_everything_of_a(client, other, session, cv, use_llm, storage):
    job_id = await approved_job(client, session, use_llm, storage)
    application = await apply(client, job_id)
    draft_id = application["draft_id"]
    a_id = application["id"]
    cv_id = cv["id"]

    for path in (
        f"/jobs/{job_id}", f"/jobs/{job_id}/drafts", f"/jobs/{job_id}/application",
        f"/drafts/{draft_id}", f"/drafts/{draft_id}/pdf", f"/drafts/{draft_id}/cover-letter",
        f"/drafts/{draft_id}/preview",
        f"/applications/{a_id}", f"/applications/{a_id}/pdf",
        f"/cv/{cv_id}", f"/cv/{cv_id}/pdf", f"/cv/{cv_id}/preview",
    ):
        assert (await other.get(path)).status_code == 404, path

    # Nor can B change or remove them.
    assert (await other.patch(f"/jobs/{job_id}", json={"status": "rejected"})).status_code == 404
    assert (await other.post(f"/jobs/{job_id}/tailor")).status_code == 404
    assert (await other.post(f"/drafts/{draft_id}/approve")).status_code == 404
    assert (await other.patch(f"/applications/{a_id}", json={"notes": "mine now"})).status_code == 404
    assert (await other.delete(f"/applications/{a_id}")).status_code == 404
    assert (await other.post(f"/cv/{cv_id}/activate")).status_code == 404

    # Lists are empty for B.
    assert (await other.get("/jobs")).json()["total"] == 0
    assert (await other.get("/applications")).json()["items"] == []
    assert (await other.get("/cv/versions")).json() == []
    assert (await other.get("/cv/active")).status_code == 404
    assert (await other.get("/ingest/runs")).json() == []

    # And A still has everything, unchanged.
    assert (await client.get(f"/jobs/{job_id}")).json()["status"] == "approved"
    assert (await client.get(f"/applications/{a_id}")).json()["notes"] == ""
    assert (await client.get(f"/applications/{a_id}/pdf")).status_code == 200


async def test_two_users_each_see_only_their_own(client, other, session, cv_data):
    url = "https://jobs.example/zz-same-posting"
    a = await client.post("/jobs", json={"title": "ZZ A role", "company": "ZZ Co", "description": "x", "source_url": url})
    b = await other.post("/jobs", json={"title": "ZZ B role", "company": "ZZ Co", "description": "x", "source_url": url})
    # The same posting is a new job for each user, not a duplicate of the other's.
    assert a.status_code == b.status_code == 201 and a.json()["id"] != b.json()["id"]
    assert [j["title"] for j in (await client.get("/jobs")).json()["items"]] == ["ZZ A role"]
    assert [j["title"] for j in (await other.get("/jobs")).json()["items"]] == ["ZZ B role"]

    # CV versions count per user: both start at v1, and each has one active CV.
    for c in (client, other):
        r = await c.post("/cv", json={"label": "zz", "data": cv_data})
        assert r.status_code == 201 and r.json()["version"] == 1 and r.json()["is_active"]

    own(session, other.user.id)
    assert await session.scalar(select(func.count()).select_from(Job)) == 1
    assert await session.scalar(select(func.count()).select_from(MasterCV)) == 1


async def test_settings_are_per_user(client, other, session):
    assert (await client.patch("/settings", json={"schedule": {"first_hour": 5}})).status_code == 200
    assert (await client.get("/settings")).json()["values"]["schedule"]["first_hour"] == 5
    theirs = (await other.get("/settings")).json()
    assert theirs["values"]["schedule"]["first_hour"] != 5 and theirs["source"]["schedule.first_hour"] != "saved"
    # The search file is the admin's fallback; B starts from the empty defaults.
    assert theirs["source"]["search"] == "default"


async def test_a_session_without_owner_refuses_owned_tables(engine):
    from sqlalchemy.ext.asyncio import AsyncSession

    async with AsyncSession(engine) as s:
        with pytest.raises(OwnerMissing):
            await s.scalar(select(Job).limit(1))
        with pytest.raises(OwnerMissing):
            await s.get(Job, uuid.uuid4())
        s.add(AppSetting(key="schedule.first_hour", value=5))
        with pytest.raises(OwnerMissing):
            await s.flush()
        await s.rollback()
        system(s)  # startup recovery and the worker may see everyone's rows
        await s.scalar(select(Job).limit(1))


async def test_removing_a_user_removes_their_data_and_pdfs(client, other, session, cv_data, storage):
    assert (await other.post("/cv", json={"label": "zz", "data": cv_data})).status_code == 201
    job = (await other.post("/jobs", json={"title": "ZZ B", "company": "ZZ", "description": "x"})).json()
    folder = storage / str(other.user.id) / job["id"]
    folder.mkdir(parents=True)
    (folder / "r1.pdf").write_bytes(b"%PDF- zz")
    assert (await client.delete(f"/auth/users/{other.user.id}")).status_code == 204

    assert not (storage / str(other.user.id)).exists()
    system(session)
    for model in (Job, MasterCV):
        assert await session.scalar(select(func.count()).select_from(model).where(model.user_id == other.user.id)) == 0
