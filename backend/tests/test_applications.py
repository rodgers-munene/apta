"""Applications: record applying for an approved job, move it through its statuses, list and count."""

import hashlib
import uuid
from datetime import UTC, date, datetime, timedelta

import pytest

from app.models import DraftStatus, Job, JobStatus, TailoredDraft
from app.services import applications as service
from tests.test_drafts import tailored
from tests.test_pdf import needs_weasyprint, storage  # noqa: F401  (fixture)
from tests.test_tailor import FakeLLM, cv, drafts, good_output, make_job, use_llm  # noqa: F401  (fixtures)

FAKE_PDF = b"%PDF-1.7 fake resume\n"


def mine(storage, session):
    """The test user's PDF folder: storage/pdfs/{user_id}."""
    return storage / str(session.info["test_user"].id)


async def approved_job(client, session, use_llm, storage, **job) -> str:
    """A job whose draft is approved, with a stand-in PDF (no WeasyPrint needed)."""
    use_llm(FakeLLM(good_output()))
    job_id = await make_job(client, **job)
    assert (await client.post(f"/jobs/{job_id}/tailor")).status_code == 202
    [d] = await drafts(session, job_id)
    rel = f"{job_id}/r{d.revision}.pdf"
    (storage / job_id).mkdir(parents=True, exist_ok=True)
    (storage / rel).write_bytes(FAKE_PDF)
    d.status, d.approved_at, d.pdf_path = DraftStatus.approved, datetime.now(UTC), rel
    d.generation_meta = {**d.generation_meta, "pdf": {"filename": "Resume.pdf"}}
    job_row = await session.get(Job, uuid.UUID(job_id))
    job_row.status = JobStatus.approved
    await session.commit()
    return job_id


async def apply(client, job_id: str, **body) -> dict:
    r = await client.post(f"/jobs/{job_id}/application", json=body)
    assert r.status_code == 201, r.text
    return r.json()


def ago(**kw) -> str:
    return (datetime.now(UTC) - timedelta(**kw)).isoformat()


# --- creating ----------------------------------------------------------------------

async def test_apply_pins_the_approved_pdf(client, session, cv, use_llm, storage):
    job_id = await approved_job(client, session, use_llm, storage)
    a = await apply(client, job_id, channel="Company site", applied_url="https://acme.example/apply/1",
                    notes="Referred by a friend", follow_up_on=str(date.today() + timedelta(days=7)))
    assert a["status"] == "applied" and a["job_id"] == job_id and a["revision"] == 1
    assert (a["channel"], a["applied_url"], a["notes"]) == ("Company site", "https://acme.example/apply/1",
                                                            "Referred by a friend")
    assert a["next_statuses"] == ["interviewing", "offer", "rejected", "withdrawn"] and a["can_undo"] is False
    assert [e["status"] for e in a["events"]] == ["applied"]
    assert a["pdf_sha256"] == hashlib.sha256(FAKE_PDF).hexdigest() and a["pdf_filename"] == "Resume.pdf"
    pinned = mine(storage, session) / job_id / "applied-r1.pdf"
    assert pinned.read_bytes() == FAKE_PDF

    # The pinned copy is what's served, even if the draft's own render changes or disappears.
    (storage / job_id / "r1.pdf").write_bytes(b"%PDF- re-rendered later")
    r = await client.get(a["pdf_url"])
    assert r.status_code == 200 and r.content == FAKE_PDF
    assert r.headers["content-disposition"] == 'attachment; filename="Resume.pdf"'
    assert (await client.get(f"/jobs/{job_id}/application")).json()["id"] == a["id"]


async def test_apply_with_defaults(client, session, cv, use_llm, storage):
    job_id = await approved_job(client, session, use_llm, storage)
    r = await client.post(f"/jobs/{job_id}/application")
    assert r.status_code == 201, r.text
    a = r.json()
    assert a["channel"] is None and a["notes"] == "" and a["follow_up_on"] is None
    assert abs(datetime.fromisoformat(a["applied_at"]) - datetime.now(UTC)) < timedelta(minutes=1)


async def test_apply_needs_an_approved_job(client, session, cv, use_llm, storage):
    _, [d] = await tailored(client, session, use_llm)
    r = await client.post(f"/jobs/{d.job_id}/application", json={})
    assert r.status_code == 409 and "approve a draft" in r.json()["detail"]
    assert (await client.post(f"/jobs/{uuid.uuid4()}/application", json={})).status_code == 404
    assert (await client.get(f"/jobs/{d.job_id}/application")).status_code == 404


async def test_apply_once_per_job(client, session, cv, use_llm, storage):
    job_id = await approved_job(client, session, use_llm, storage)
    await apply(client, job_id)
    r = await client.post(f"/jobs/{job_id}/application", json={})
    assert r.status_code == 409 and "already" in r.json()["detail"]


async def test_apply_date_cant_be_in_the_future(client, session, cv, use_llm, storage):
    job_id = await approved_job(client, session, use_llm, storage)
    r = await client.post(f"/jobs/{job_id}/application", json={"applied_at": ago(days=-1)})
    assert r.status_code == 422 and "future" in r.json()["detail"]


async def test_apply_with_real_pdf(client, session, cv, use_llm, storage):
    """The whole path: approve renders the PDF, applying pins a copy of it."""
    needs_weasyprint()
    _, [d] = await tailored(client, session, use_llm)
    assert (await client.post(f"/drafts/{d.id}/approve")).status_code == 200
    a = await apply(client, str(d.job_id))
    await session.refresh(d)
    assert (mine(storage, session) / a["job_id"] / "applied-r1.pdf").read_bytes() == (storage / d.pdf_path).read_bytes()
    assert a["pdf_filename"] == "Alex-Rivera_Acme_Backend-Engineer.pdf"


# --- status changes -------------------------------------------------------------------

async def test_status_flow_with_dates_and_undo(client, session, cv, use_llm, storage):
    job_id = await approved_job(client, session, use_llm, storage)
    a = await apply(client, job_id, applied_at=ago(days=10), follow_up_on=str(date.today()))
    url = f"/applications/{a['id']}/status"

    r = await client.post(url, json={"status": "interviewing", "at": ago(days=3), "note": "Phone screen",
                                     "follow_up_on": str(date.today() + timedelta(days=2))})
    assert r.status_code == 200, r.text
    b = r.json()
    assert b["status"] == "interviewing" and b["next_statuses"] == ["offer", "rejected", "withdrawn"]
    assert [(e["status"], e["note"]) for e in b["events"]] == [("applied", ""), ("interviewing", "Phone screen")]
    assert b["follow_up_on"] == str(date.today() + timedelta(days=2)) and b["can_undo"] is True

    r = await client.post(url, json={"status": "offer", "at": ago(days=5)})
    assert r.status_code == 422 and "before the previous" in r.json()["detail"]
    r = await client.post(url, json={"status": "applied"})
    assert r.status_code == 409 and "allowed: offer, rejected, withdrawn" in r.json()["detail"]

    r = await client.post(url, json={"status": "rejected", "note": "Went with someone else"})
    b = r.json()
    assert b["status"] == "rejected" and b["next_statuses"] == [] and b["follow_up_on"] is None
    r = await client.post(url, json={"status": "offer"})
    assert r.status_code == 409 and "undo" in r.json()["detail"]

    r = await client.delete(f"{url}/last")
    b = r.json()
    assert b["status"] == "interviewing" and len(b["events"]) == 2
    assert b["status_changed_at"] == b["events"][-1]["at"]
    assert (await client.delete(f"{url}/last")).json()["status"] == "applied"
    r = await client.delete(f"{url}/last")
    assert r.status_code == 409 and "no status change" in r.json()["detail"]


async def test_update_details(client, session, cv, use_llm, storage):
    job_id = await approved_job(client, session, use_llm, storage)
    a = await apply(client, job_id, channel="LinkedIn", applied_at=ago(days=5))
    path = f"/applications/{a['id']}"

    r = await client.patch(path, json={"notes": "  Recruiter: Sam  ", "channel": None})
    b = r.json()
    assert (b["notes"], b["channel"]) == ("Recruiter: Sam", None)

    at = ago(days=6)
    b = (await client.patch(path, json={"applied_at": at})).json()
    assert b["applied_at"] == b["events"][0]["at"] == b["status_changed_at"]

    await client.post(f"{path}/status", json={"status": "interviewing", "at": ago(days=2)})
    r = await client.patch(path, json={"applied_at": ago(days=1)})
    assert r.status_code == 422 and "after a later status change" in r.json()["detail"]
    assert (await client.patch(path, json={"applied_at": None})).status_code == 422


async def test_delete_keeps_the_job_approved(client, session, cv, use_llm, storage):
    job_id = await approved_job(client, session, use_llm, storage)
    a = await apply(client, job_id)
    assert (await client.delete(f"/applications/{a['id']}")).status_code == 204
    assert not (mine(storage, session) / job_id / "applied-r1.pdf").exists()
    assert (await client.get(f"/applications/{a['id']}")).status_code == 404
    assert (await client.get(f"/jobs/{job_id}")).json()["status"] == "approved"
    await apply(client, job_id)  # and you can record it again


async def test_missing_pinned_pdf_is_gone_not_rerendered(client, session, cv, use_llm, storage):
    job_id = await approved_job(client, session, use_llm, storage)
    a = await apply(client, job_id)
    (mine(storage, session) / job_id / "applied-r1.pdf").unlink()
    r = await client.get(a["pdf_url"])
    assert r.status_code == 410 and "missing" in r.json()["detail"]


# --- re-pinning after a reopen ----------------------------------------------------

NEW_PDF = b"%PDF-1.7 corrected resume\n"


async def reapproved(client, session, storage, job_id: str, old_draft_id: str) -> dict:
    """Reopen the approved draft, then approve r2 with a stand-in PDF."""
    r = await client.post(f"/drafts/{old_draft_id}/reopen")
    assert r.status_code == 201, r.text
    new = r.json()
    d = await session.get(TailoredDraft, uuid.UUID(new["id"]))
    rel = f"{job_id}/r{d.revision}.pdf"
    (storage / rel).write_bytes(NEW_PDF)
    d.status, d.approved_at, d.pdf_path = DraftStatus.approved, datetime.now(UTC), rel
    d.generation_meta = {**d.generation_meta, "pdf": {"filename": "Resume-r2.pdf"}}
    (await session.get(Job, uuid.UUID(job_id))).status = JobStatus.approved
    await session.commit()
    return new


async def test_repin_moves_the_application_to_the_reapproved_revision(client, session, cv, use_llm, storage):
    job_id = await approved_job(client, session, use_llm, storage)
    a = await apply(client, job_id, channel="Email")
    a = (await client.post(f"/applications/{a['id']}/status", json={"status": "interviewing"})).json()
    new = await reapproved(client, session, storage, job_id, a["draft_id"])

    # Approving again leaves the application alone until you re-pin it.
    assert (await client.get(f"/applications/{a['id']}")).json()["revision"] == 1

    r = await client.post(f"/applications/{a['id']}/repin")
    assert r.status_code == 200, r.text
    b = r.json()
    assert (b["revision"], b["draft_id"], b["pdf_filename"]) == (2, new["id"], "Resume-r2.pdf")
    assert b["pdf_sha256"] == hashlib.sha256(NEW_PDF).hexdigest()
    # The rest of the application is untouched.
    assert (b["status"], b["channel"], b["applied_at"]) == ("interviewing", "Email", a["applied_at"])
    assert [e["status"] for e in b["events"]] == ["applied", "interviewing"]

    folder = mine(storage, session) / job_id
    assert (folder / "applied-r2.pdf").read_bytes() == NEW_PDF
    assert not (folder / "applied-r1.pdf").exists()
    assert (await client.get(b["pdf_url"])).content == NEW_PDF

    # Already on r2.
    r = await client.post(f"/applications/{a['id']}/repin")
    assert r.status_code == 409 and "already has r2" in r.json()["detail"]


async def test_repin_needs_an_approved_job(client, session, cv, use_llm, storage):
    job_id = await approved_job(client, session, use_llm, storage)
    a = await apply(client, job_id)
    assert (await client.post(f"/applications/{a['id']}/repin")).status_code == 409  # same revision
    assert (await client.post(f"/drafts/{a['draft_id']}/reopen")).status_code == 201
    r = await client.post(f"/applications/{a['id']}/repin")
    assert r.status_code == 409 and "in_review" in r.json()["detail"]
    # The pinned copy is still there.
    assert (await client.get(a["pdf_url"])).content == FAKE_PDF
    assert (await client.post(f"/applications/{uuid.uuid4()}/repin")).status_code == 404


# --- listing ----------------------------------------------------------------------

async def test_list_filters_and_counts(client, session, cv, use_llm, storage):
    ids = {}
    for name, days in (("Alpha", 20), ("Bravo", 10), ("Charlie", 3)):
        job_id = await approved_job(client, session, use_llm, storage, company=name,
                                    source_url=f"https://{name.lower()}.example/job")
        ids[name] = (await apply(client, job_id, applied_at=ago(days=days)))["id"]
    await client.post(f"/applications/{ids['Bravo']}/status", json={"status": "interviewing"})
    await client.post(f"/applications/{ids['Alpha']}/status", json={"status": "rejected"})
    today = service.today()
    await client.patch(f"/applications/{ids['Charlie']}", json={"follow_up_on": str(today)})
    await client.patch(f"/applications/{ids['Bravo']}", json={"follow_up_on": str(today + timedelta(days=1))})

    page = (await client.get("/applications")).json()
    assert [i["company"] for i in page["items"]] == ["Charlie", "Bravo", "Alpha"]  # newest application first
    assert page["counts"] == {"applied": 1, "interviewing": 1, "offer": 0, "rejected": 1, "withdrawn": 0,
                              "total": 3, "follow_ups_due": 1}

    page = (await client.get("/applications", params={"status": ["applied", "interviewing"]})).json()
    assert {i["company"] for i in page["items"]} == {"Bravo", "Charlie"} and page["total"] == 2
    assert page["counts"]["total"] == 3  # counts ignore the status filter

    page = (await client.get("/applications", params={"follow_up_due": True})).json()
    assert [(i["company"], i["follow_up_due"]) for i in page["items"]] == [("Charlie", True)]

    since = str(today - timedelta(days=12))
    page = (await client.get("/applications", params={"applied_from": since})).json()
    assert {i["company"] for i in page["items"]} == {"Bravo", "Charlie"} and page["counts"]["rejected"] == 0
    page = (await client.get("/applications", params={"applied_to": since})).json()
    assert [i["company"] for i in page["items"]] == ["Alpha"]

    page = (await client.get("/applications", params={"q": "brav"})).json()
    assert [i["company"] for i in page["items"]] == ["Bravo"]

    page = (await client.get("/applications", params={"sort": "follow_up_on", "order": "asc"})).json()
    assert [i["company"] for i in page["items"]] == ["Charlie", "Bravo", "Alpha"]  # no follow-up last
    page = (await client.get("/applications", params={"sort": "company", "order": "asc", "limit": 1, "offset": 1})).json()
    assert [i["company"] for i in page["items"]] == ["Bravo"] and page["total"] == 3


@pytest.mark.parametrize("closed", ["rejected", "withdrawn"])
async def test_closed_application_has_no_follow_up_due(client, session, cv, use_llm, storage, closed):
    job_id = await approved_job(client, session, use_llm, storage)
    a = await apply(client, job_id, follow_up_on=str(service.today() - timedelta(days=1)))
    assert a["follow_up_due"] is True
    b = (await client.post(f"/applications/{a['id']}/status", json={"status": closed})).json()
    assert b["follow_up_due"] is False and b["follow_up_on"] is None
