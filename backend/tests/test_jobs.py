import uuid
from datetime import date, datetime, timedelta, timezone

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import DraftStatus, Job, JobStatus, MasterCV, TailoredDraft
from app.services.jobs import normalize_url

URL = "https://boards.greenhouse.io/acme/jobs/123"


def job(**overrides) -> dict:
    return {
        "title": "Backend Engineer",
        "company": "Acme",
        "description": "Build APIs with FastAPI and PostgreSQL.",
        **overrides,
    }


async def create(client: AsyncClient, **overrides) -> dict:
    res = await client.post("/jobs", json=job(**overrides))
    assert res.status_code == 201, res.text
    return res.json()


# --- create & dedupe --------------------------------------------------------


async def test_create_job(client: AsyncClient) -> None:
    j = await create(client, title="  Backend Engineer  ", source_url=URL)
    assert j["title"] == "Backend Engineer"  # whitespace stripped
    assert j["status"] == "queued"
    assert j["source"] == "manual"
    assert j["fetched_on"] == date.today().isoformat()
    assert j["match_score"] is None
    assert j["revision_count"] == 0


async def test_same_url_returns_existing_job(client: AsyncClient) -> None:
    first = await create(client, source_url=URL)
    res = await client.post(
        "/jobs", json=job(title="Other", source_url=f"{URL}/?utm_source=linkedin#apply")
    )
    assert res.status_code == 200
    assert res.json()["id"] == first["id"]
    assert res.json()["title"] == "Backend Engineer"  # existing row unchanged


async def test_jobs_without_url_are_not_deduped(client: AsyncClient) -> None:
    a = await create(client)
    b = await create(client)
    assert a["id"] != b["id"]


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("HTTPS://Jobs.Example.com/a/", "https://jobs.example.com/a"),
        ("https://x.io/j?utm_medium=x&gh_jid=42&trk=abc", "https://x.io/j?gh_jid=42"),
        ("https://x.io/j#frag", "https://x.io/j"),
        ("https://x.io", "https://x.io/"),
    ],
)
def test_normalize_url(raw: str, expected: str) -> None:
    assert normalize_url(raw) == expected


async def test_bulk_create_dedupes_within_batch_and_against_db(client: AsyncClient) -> None:
    existing = await create(client, source_url=URL)
    res = await client.post(
        "/jobs/bulk",
        json={"jobs": [
            job(source_url=URL),
            job(source_url="https://x.io/1"),
            job(source_url="https://x.io/1?utm_source=a"),
            job(),
        ]},
    )
    assert res.status_code == 201
    body = res.json()
    assert len(body["created"]) == 2
    assert len(body["existing"]) == 2
    assert existing["id"] in body["existing"]


async def test_bulk_is_all_or_nothing_on_validation(client: AsyncClient) -> None:
    res = await client.post("/jobs/bulk", json={"jobs": [job(), job(title="")]})
    assert res.status_code == 422
    assert res.json()["detail"][0]["loc"] == "body.jobs.1.title"
    assert (await client.get("/jobs")).json()["total"] == 0


async def test_create_validation(client: AsyncClient) -> None:
    res = await client.post("/jobs", json=job(title="   "))
    assert res.status_code == 422
    res = await client.post("/jobs", json=job(source_url="not a url"))
    assert res.status_code == 422


# --- list ---------------------------------------------------------------------


async def test_list_filters_and_pagination(client: AsyncClient) -> None:
    yesterday = (date.today() - timedelta(days=1)).isoformat()
    await create(client, company="Acme")
    await create(client, company="Beta", title="Data Engineer")
    old = await create(client, company="Gamma", fetched_on=yesterday)
    await client.patch(f"/jobs/{old['id']}", json={"status": "rejected"})

    page = (await client.get("/jobs")).json()
    assert page["total"] == 3
    assert "description" not in page["items"][0]

    assert (await client.get("/jobs", params={"status": "rejected"})).json()["total"] == 1
    multi = await client.get("/jobs", params=[("status", "rejected"), ("status", "queued")])
    assert multi.json()["total"] == 3
    assert (await client.get("/jobs", params={"fetched_on": yesterday})).json()["total"] == 1
    assert (await client.get("/jobs", params={"q": "data eng"})).json()["total"] == 1
    assert (await client.get("/jobs", params={"q": "beta"})).json()["total"] == 1

    paged = (await client.get("/jobs", params={"limit": 2, "offset": 2})).json()
    assert (paged["total"], len(paged["items"])) == (3, 1)

    by_company = (await client.get("/jobs", params={"sort": "company", "order": "asc"})).json()
    assert [i["company"] for i in by_company["items"]] == ["Acme", "Beta", "Gamma"]


async def test_match_score_uses_latest_live_draft(
    client: AsyncClient, session: AsyncSession, cv_data: dict
) -> None:
    low, high, untailored = [await create(client) for _ in range(3)]

    cv = MasterCV(version=1, is_active=True, data=cv_data)
    session.add(cv)
    await session.flush()

    def draft(job_id: str, revision: int, score: int, status: DraftStatus) -> TailoredDraft:
        return TailoredDraft(
            job_id=uuid.UUID(job_id), master_cv_id=cv.id, revision=revision, status=status,
            model="test", prompt_version="v0", ai_output={}, content={}, match_score=score,
        )

    session.add_all([
        draft(low["id"], 1, 90, DraftStatus.superseded),  # ignored: superseded
        draft(low["id"], 2, 40, DraftStatus.draft),
        draft(high["id"], 1, 80, DraftStatus.draft),
    ])
    await session.commit()

    items = (await client.get("/jobs", params={"sort": "match_score"})).json()["items"]
    assert [(i["id"], i["match_score"], i["revision_count"]) for i in items] == [
        (high["id"], 80, 1),
        (low["id"], 40, 2),
        (untailored["id"], None, 0),  # nulls last
    ]
    assert (await client.get(f"/jobs/{low['id']}")).json()["match_score"] == 40


# --- get & update ---------------------------------------------------------------


async def test_get_job(client: AsyncClient) -> None:
    j = await create(client)
    res = await client.get(f"/jobs/{j['id']}")
    assert res.status_code == 200
    assert res.json()["description"] == j["description"]
    assert (await client.get(f"/jobs/{uuid.uuid4()}")).status_code == 404


async def test_edit_details(client: AsyncClient) -> None:
    j = await create(client)
    res = await client.patch(f"/jobs/{j['id']}", json={"title": "Senior Backend Engineer", "location": "Remote"})
    assert res.status_code == 200
    body = res.json()
    assert (body["title"], body["location"], body["company"]) == ("Senior Backend Engineer", "Remote", "Acme")


async def test_reject_and_requeue(client: AsyncClient) -> None:
    j = await create(client)
    res = await client.patch(f"/jobs/{j['id']}", json={"status": "rejected"})
    assert res.json()["status"] == "rejected"
    res = await client.patch(f"/jobs/{j['id']}", json={"status": "queued"})
    assert res.json()["status"] == "queued"


@pytest.mark.parametrize("target", ["approved", "in_review", "analyzing"])
async def test_pipeline_statuses_cannot_be_set_by_hand(client: AsyncClient, target: str) -> None:
    j = await create(client)
    res = await client.patch(f"/jobs/{j['id']}", json={"status": target})
    assert res.status_code == 409
    assert "Allowed: rejected" in res.json()["detail"]


async def test_requeue_failed_job_clears_error(client: AsyncClient, session: AsyncSession) -> None:
    j = await create(client)
    row = await session.get(Job, uuid.UUID(j["id"]))
    row.status, row.error = JobStatus.failed, "Groq timeout"
    await session.commit()

    res = await client.patch(f"/jobs/{j['id']}", json={"status": "queued"})
    assert (res.json()["status"], res.json()["error"]) == ("queued", None)


@pytest.mark.parametrize("locked", [JobStatus.analyzing, JobStatus.approved])
async def test_locked_jobs_cannot_be_edited(
    client: AsyncClient, session: AsyncSession, locked: JobStatus
) -> None:
    j = await create(client)
    row = await session.get(Job, uuid.UUID(j["id"]))
    row.status = locked
    await session.commit()

    res = await client.patch(f"/jobs/{j['id']}", json={"description": "changed"})
    assert res.status_code == 409


async def test_filter_by_source_and_age(client: AsyncClient, session: AsyncSession) -> None:
    await create(client, company="Acme")
    await create(client, company="Beta", source="remotive")
    old = await create(client, company="Gamma", source="remotive")
    job_row = await session.get(Job, uuid.UUID(old["id"]))
    job_row.created_at = datetime.now(timezone.utc) - timedelta(hours=30)
    await session.flush()

    sources = (await client.get("/jobs/sources")).json()
    assert sources == [{"source": "remotive", "count": 2}, {"source": "manual", "count": 1}]
    assert (await client.get("/jobs", params={"source": "remotive"})).json()["total"] == 2
    both = await client.get("/jobs", params=[("source", "remotive"), ("source", "manual")])
    assert both.json()["total"] == 3
    new = (await client.get("/jobs", params={"new_within_hours": 24})).json()
    assert sorted(i["company"] for i in new["items"]) == ["Acme", "Beta"]
    assert (await client.get("/jobs", params={"new_within_hours": 0})).status_code == 422


async def test_list_items_carry_the_prefilter_reasons(client: AsyncClient, session: AsyncSession) -> None:
    created = await create(client)
    job_row = await session.get(Job, uuid.UUID(created["id"]))
    job_row.prefilter_score = 40
    job_row.ingest_meta = {
        "score": {"total": 40, "why": ["skills: 1 of 5 terms on your CV", "title close to 'Backend Engineer'"]},
        "rejected_because": ["score 40 is below the threshold 55"],
    }
    await session.flush()

    item = (await client.get("/jobs")).json()["items"][0]
    assert item["prefilter_score"] == 40
    assert item["prefilter_why"][1] == "title close to 'Backend Engineer'"
    assert item["rejected_because"] == ["score 40 is below the threshold 55"]
    detail = (await client.get(f"/jobs/{created['id']}")).json()
    assert detail["prefilter_why"] == item["prefilter_why"]


async def test_hand_added_jobs_have_no_reasons(client: AsyncClient) -> None:
    item = await create(client)
    assert item["prefilter_why"] == [] and item["rejected_because"] == []
