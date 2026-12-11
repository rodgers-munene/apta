"""Draft lifecycle: list, read, edit, approve, download."""

import copy
import uuid

import pytest

from app.models import DraftStatus, Job, JobStatus, TailoredDraft
from tests.test_pdf import needs_weasyprint, storage  # noqa: F401  (fixture)
from tests.test_tailor import FakeLLM, cv, drafts, good_output, make_job, use_llm  # noqa: F401  (fixtures)


async def tailored(client, session, use_llm, *outputs) -> tuple[str, list[TailoredDraft]]:
    """A job tailored once per output (so len(outputs) revisions)."""
    outputs = outputs or (good_output(),)
    use_llm(FakeLLM(*outputs))
    job_id = await make_job(client)
    for _ in outputs:
        assert (await client.post(f"/jobs/{job_id}/tailor")).status_code == 202
    return job_id, await drafts(session, job_id)


async def edited_content(client, draft_id, **changes) -> dict:
    content = (await client.get(f"/drafts/{draft_id}")).json()["content"]
    return content | changes


# --- reading ---------------------------------------------------------------------

async def test_list_job_drafts_newest_first(client, session, cv, use_llm):
    job_id, [r1, r2] = await tailored(client, session, use_llm, good_output(), good_output(match_score=80))
    r = await client.get(f"/jobs/{job_id}/drafts")
    assert r.status_code == 200
    body = r.json()
    assert [(d["revision"], d["status"], d["match_score"]) for d in body] == [(2, "draft", 80), (1, "superseded", 72)]
    assert body[0]["id"] == str(r2.id) and "content" not in body[0] and body[0]["edited"] is False


async def test_list_drafts_of_unknown_job_is_404(client):
    assert (await client.get(f"/jobs/{uuid.uuid4()}/drafts")).status_code == 404


async def test_get_draft(client, session, cv, use_llm):
    _, [d] = await tailored(client, session, use_llm)
    r = await client.get(f"/drafts/{d.id}")
    assert r.status_code == 200
    body = r.json()
    assert body["content"] == body["ai_output"] and body["edited"] is False
    assert body["master_cv_id"] == str(d.master_cv_id) and body["pdf"] is None
    assert body["checks"]["facts"] == [] and isinstance(body["checks"]["style"], list)
    assert body["generation_meta"]["attempts"] == 1


async def test_get_unknown_draft_is_404(client):
    assert (await client.get(f"/drafts/{uuid.uuid4()}")).status_code == 404


# --- editing ---------------------------------------------------------------------

async def test_edit_content(client, session, cv, use_llm):
    _, [d] = await tailored(client, session, use_llm)
    content = await edited_content(client, d.id, summary="Edited summary.", cover_letter="Dear team,\n\nEdited.")
    content["experience"][0]["bullets"].pop()
    r = await client.patch(f"/drafts/{d.id}/content", json=content)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["edited"] is True and body["content"]["summary"] == "Edited summary."
    assert len(body["content"]["experience"][0]["bullets"]) == 1
    assert body["ai_output"]["summary"] == good_output()["summary"]  # never changed
    await session.refresh(d)
    assert d.cover_letter == "Dear team,\n\nEdited."
    assert "Edited summary." in (await client.get(f"/drafts/{d.id}/preview", params={"density": "normal"})).text


async def test_edit_checks_are_advisory(client, session, cv, use_llm):
    _, [d] = await tailored(client, session, use_llm)
    content = await edited_content(client, d.id, skills_to_emphasize=["PostgreSQL", "COBOL"])
    content["experience"][0]["bullets"][0]["text"] = "Cut ingestion latency by 97%."
    r = await client.patch(f"/drafts/{d.id}/content", json=content)
    assert r.status_code == 200
    facts = " | ".join(r.json()["checks"]["facts"])
    assert "97" in facts and "COBOL" in facts


@pytest.mark.parametrize(
    ("mutate", "message"),
    [
        (lambda c: c["experience"][0].update(ref_id="acme"), "ref_id 'acme' is not a experience id"),
        (lambda c: c["experience"][0]["bullets"][0].update(source_ids=["made-up"]), "source_ids ['made-up']"),
        # A real highlight, but of another role.
        (lambda c: c["experience"][0]["bullets"][0].update(source_ids=["brightpay-idempotency"]), "not highlights of 'northwind'"),
        (lambda c: c["experience"].append(copy.deepcopy(c["experience"][0])), "appears more than once"),
    ],
)
async def test_edit_rejects_broken_cv_references(client, session, cv, use_llm, mutate, message):
    _, [d] = await tailored(client, session, use_llm)
    content = await edited_content(client, d.id)
    mutate(content)
    r = await client.patch(f"/drafts/{d.id}/content", json=content)
    assert r.status_code == 422
    assert any(message in e["msg"] for e in r.json()["detail"]), r.json()
    await session.refresh(d)
    assert d.content == d.ai_output


async def test_edit_validates_shape(client, session, cv, use_llm):
    _, [d] = await tailored(client, session, use_llm)
    content = await edited_content(client, d.id, match_score=150)
    del content["summary"]
    r = await client.patch(f"/drafts/{d.id}/content", json=content)
    assert r.status_code == 422
    locs = {e["loc"] for e in r.json()["detail"]}
    assert {"body.summary", "body.match_score"} <= locs


async def test_superseded_draft_cant_be_edited(client, session, cv, use_llm):
    _, [r1, _] = await tailored(client, session, use_llm, good_output(), good_output())
    r = await client.patch(f"/drafts/{r1.id}/content", json=r1.content)
    assert r.status_code == 409 and "superseded" in r.json()["detail"]


async def test_edit_unknown_draft_is_404(client):
    r = await client.patch(f"/drafts/{uuid.uuid4()}/content", json=good_output())
    assert r.status_code == 404


# --- approving and downloading ---------------------------------------------------

async def test_edit_approve_download(client, session, cv, use_llm, storage):
    needs_weasyprint()
    job_id, [d] = await tailored(client, session, use_llm)
    content = await edited_content(client, d.id, summary="Reviewed and approved.")
    assert (await client.patch(f"/drafts/{d.id}/content", json=content)).status_code == 200

    r = await client.post(f"/drafts/{d.id}/approve")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["status"] == "approved" and body["approved_at"]
    pdf = body["pdf"]
    assert pdf["url"] == f"/drafts/{d.id}/pdf"
    assert (pdf["filename"], pdf["pages"]) == ("Alex-Rivera_Acme_Backend-Engineer.pdf", 1)
    # good_output() claims "event streaming" matched, but no bullet says it.
    assert pdf["warnings"] == ["ATS check: matched keywords not in the PDF text: event streaming"]

    await session.refresh(d)
    assert d.pdf_path == f"{d.user_id}/{job_id}/r1.pdf" and (storage / d.pdf_path).is_file()
    job = await session.get(Job, uuid.UUID(job_id))
    await session.refresh(job)
    assert job.status is JobStatus.approved

    r = await client.get(pdf["url"])
    assert r.status_code == 200 and r.headers["content-type"] == "application/pdf"
    assert r.headers["content-disposition"] == 'attachment; filename="Alex-Rivera_Acme_Backend-Engineer.pdf"'
    assert r.content == (storage / d.pdf_path).read_bytes()
    r = await client.get(pdf["url"], params={"inline": True})
    assert r.headers["content-disposition"].startswith("inline;")

    # Locked from here on.
    assert (await client.patch(f"/drafts/{d.id}/content", json=content)).status_code == 409
    assert (await client.post(f"/drafts/{d.id}/approve")).status_code == 409
    assert (await client.post(f"/jobs/{job_id}/tailor")).status_code == 409
    listed = (await client.get(f"/jobs/{job_id}/drafts")).json()
    assert listed[0]["status"] == "approved" and listed[0]["edited"] is True


async def test_missing_pdf_is_rendered_again(client, session, cv, use_llm, storage):
    needs_weasyprint()
    _, [d] = await tailored(client, session, use_llm)
    assert (await client.post(f"/drafts/{d.id}/approve")).status_code == 200
    await session.refresh(d)
    (storage / d.pdf_path).unlink()
    r = await client.get(f"/drafts/{d.id}/pdf")
    assert r.status_code == 200 and r.content.startswith(b"%PDF-")
    assert (storage / d.pdf_path).is_file()


async def test_pdf_needs_approval(client, session, cv, use_llm):
    _, [d] = await tailored(client, session, use_llm)
    r = await client.get(f"/drafts/{d.id}/pdf")
    assert r.status_code == 409 and "approve it" in r.json()["detail"]


async def test_superseded_draft_cant_be_approved(client, session, cv, use_llm):
    _, [r1, _] = await tailored(client, session, use_llm, good_output(), good_output())
    r = await client.post(f"/drafts/{r1.id}/approve")
    assert r.status_code == 409 and "superseded" in r.json()["detail"]


async def test_approve_needs_job_in_review(client, session, cv, use_llm):
    job_id, [d] = await tailored(client, session, use_llm)
    assert (await client.patch(f"/jobs/{job_id}", json={"status": "rejected"})).status_code == 200
    r = await client.post(f"/drafts/{d.id}/approve")
    assert r.status_code == 409 and "rejected" in r.json()["detail"]
    await session.refresh(d)
    assert d.status is DraftStatus.draft


async def test_unrenderable_draft_is_not_approved(client, session, cv, use_llm, storage):
    job_id, [d] = await tailored(client, session, use_llm)
    broken = copy.deepcopy(d.content)
    broken["experience"][0]["ref_id"] = "acme"  # bypasses PATCH's checks
    d.content = broken
    await session.flush()
    r = await client.post(f"/drafts/{d.id}/approve")
    assert r.status_code == 422 and "'acme' is not in the CV" in r.json()["detail"]
    await session.refresh(d)
    job = await session.get(Job, uuid.UUID(job_id))
    await session.refresh(job)
    assert (d.status, d.pdf_path, job.status) == (DraftStatus.draft, None, JobStatus.in_review)


# --- cover letter ----------------------------------------------------------------

async def test_cover_letter(client, session, cv, use_llm):
    _, [d] = await tailored(client, session, use_llm)
    r = await client.get(f"/drafts/{d.id}/cover-letter")
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/plain")
    assert r.text == good_output()["cover_letter"] + "\n"
    assert "content-disposition" not in r.headers

    content = await edited_content(client, d.id, cover_letter="Dear Acme,\n\nI build pipelines.\n\nAlex Rivera")
    assert (await client.patch(f"/drafts/{d.id}/content", json=content)).status_code == 200
    r = await client.get(f"/drafts/{d.id}/cover-letter", params={"download": True})
    assert r.text.startswith("Dear Acme,")
    assert r.headers["content-disposition"] == 'attachment; filename="Alex-Rivera_Acme_Backend-Engineer_Cover-Letter.txt"'


# --- reopening an approved draft --------------------------------------------------

async def _mark_approved(session, job_id: str, d: TailoredDraft) -> None:
    """Approve without rendering a PDF (WeasyPrint isn't needed to test reopening)."""
    d.status = DraftStatus.approved
    d.generation_meta = {**d.generation_meta, "pdf": {"filename": "x.pdf", "pages": 1}}
    job = await session.get(Job, uuid.UUID(job_id))
    job.status = JobStatus.approved
    await session.flush()
    await session.refresh(d)  # updated_at is set by the database


async def test_reopen_copies_the_approved_draft_to_an_editable_revision(client, session, cv, use_llm):
    job_id, [d] = await tailored(client, session, use_llm)
    content = await edited_content(client, d.id, summary="Edited before approving.")
    assert (await client.patch(f"/drafts/{d.id}/content", json=content)).status_code == 200
    await _mark_approved(session, job_id, d)

    r = await client.post(f"/drafts/{d.id}/reopen")
    assert r.status_code == 201, r.text
    new = r.json()
    assert (new["revision"], new["status"], new["pdf"]) == (2, "draft", None)
    assert new["content"]["summary"] == "Edited before approving." and new["edited"] is True
    assert new["ai_output"] == (await client.get(f"/drafts/{d.id}")).json()["ai_output"]
    assert new["generation_meta"]["reopened_from"] == 1 and "pdf" not in new["generation_meta"]

    await session.refresh(d)
    assert d.status is DraftStatus.superseded
    assert (await client.get(f"/jobs/{job_id}")).json()["status"] == "in_review"

    # Editable again, and so is the job.
    content = await edited_content(client, new["id"], summary="Fixed after approving.")
    assert (await client.patch(f"/drafts/{new['id']}/content", json=content)).status_code == 200
    assert (await client.patch(f"/jobs/{job_id}", json={"location": "Remote"})).status_code == 200


async def test_only_an_approved_draft_can_be_reopened(client, session, cv, use_llm):
    _, [d] = await tailored(client, session, use_llm)
    r = await client.post(f"/drafts/{d.id}/reopen")
    assert r.status_code == 409 and "only an approved draft" in r.json()["detail"]
    assert (await client.post(f"/drafts/{uuid.uuid4()}/reopen")).status_code == 404


async def test_reopen_then_approve_keeps_the_sent_pdf(client, session, cv, use_llm, storage):
    needs_weasyprint()
    job_id, [d] = await tailored(client, session, use_llm)
    assert (await client.post(f"/drafts/{d.id}/approve")).status_code == 200
    app = (await client.post(f"/jobs/{job_id}/application", json={})).json()
    sent = (await client.get(f"/applications/{app['id']}/pdf")).content

    new = (await client.post(f"/drafts/{d.id}/reopen")).json()
    content = await edited_content(client, new["id"], summary="A different summary for the next send.")
    assert (await client.patch(f"/drafts/{new['id']}/content", json=content)).status_code == 200
    r = await client.post(f"/drafts/{new['id']}/approve")
    assert r.status_code == 200, r.text
    assert r.json()["pdf"]["url"] == f"/drafts/{new['id']}/pdf"

    app = (await client.get(f"/applications/{app['id']}")).json()
    assert app["revision"] == 1
    assert (await client.get(f"/applications/{app['id']}/pdf")).content == sent
    assert [x["status"] for x in (await client.get(f"/jobs/{job_id}/drafts")).json()] == ["approved", "superseded"]


# --- the job changing after tailoring ---------------------------------------------

async def test_draft_says_when_the_job_changed_after_tailoring(client, session, cv, use_llm):
    job_id, [d] = await tailored(client, session, use_llm)
    assert (await client.get(f"/drafts/{d.id}")).json()["job_changed"] is False

    r = await client.patch(f"/jobs/{job_id}", json={"description": "PostgreSQL, Kafka, Rust, Terraform. On call 1 week in 6."})
    assert r.status_code == 200
    assert (await client.get(f"/drafts/{d.id}")).json()["job_changed"] is True

    # Regenerating tailors to the new version.
    use_llm(FakeLLM(good_output()))
    assert (await client.post(f"/jobs/{job_id}/tailor")).status_code == 202
    [_, r2] = await drafts(session, job_id)  # oldest first
    assert (await client.get(f"/drafts/{r2.id}")).json()["job_changed"] is False


async def test_drafts_from_before_the_fingerprint_dont_claim_a_change(client, session, cv, use_llm):
    job_id, [d] = await tailored(client, session, use_llm)
    d.generation_meta = {k: v for k, v in d.generation_meta.items() if k != "job_description"}
    await session.flush()
    await session.refresh(d)
    await client.patch(f"/jobs/{job_id}", json={"title": "Staff Engineer"})
    assert (await client.get(f"/drafts/{d.id}")).json()["job_changed"] is False
