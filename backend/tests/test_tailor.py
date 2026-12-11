"""Tailoring pipeline: POST /jobs/{id}/tailor with a scripted fake LLM."""

import json
import uuid
from contextlib import asynccontextmanager

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_llm_factory, base_session_factory
from app.main import app
from app.models import DraftStatus, Job, JobStatus, TailoredDraft
from app.schemas.master_cv import MasterCVData
from app.schemas.tailoring import TailoredContent
from app.services.groq_client import LLMError, LLMResponse
from app.services.tailoring import keyword_check


def good_output(**overrides) -> dict:
    out = {
        "summary": "Backend engineer focused on PostgreSQL and event pipelines.",
        "experience": [
            {"ref_id": "northwind", "bullets": [
                {"text": "Rebuilt shipment-tracking ingestion on Kafka.", "source_ids": ["northwind-tracking-latency"], "keywords_used": ["Kafka"]},
                {"text": "Mentored four engineers.", "source_ids": ["northwind-mentoring"], "keywords_used": []},
            ]},
            {"ref_id": "brightpay", "bullets": [
                {"text": "Designed idempotent payment endpoints.", "source_ids": ["brightpay-idempotency"], "keywords_used": []},
                {"text": "Optimised the settlement service.", "source_ids": ["brightpay-throughput"], "keywords_used": []},
            ]},
        ],
        "projects": [],
        "skills_to_emphasize": ["PostgreSQL", "Kafka"],
        "matched_keywords": ["PostgreSQL", "Kafka", "event streaming"],
        "missing_keywords": ["Rust", "Terraform"],
        "match_score": 72,
        "cover_letter": "Dear Hiring Manager,\n\n...\n\nAlex Rivera",
    }
    out.update(overrides)
    return out


class FakeLLM:
    """Returns scripted outputs in order; an Exception instance is raised instead."""

    model = "fake-model"

    def __init__(self, *outputs) -> None:
        self.outputs = list(outputs)
        self.calls: list[list[dict[str, str]]] = []

    async def complete_json(self, messages, *, schema_name, schema) -> LLMResponse:
        self.calls.append(messages)
        out = self.outputs.pop(0)
        if isinstance(out, Exception):
            raise out
        return LLMResponse(json.dumps(out), self.model, 100, 50, 10)


@pytest.fixture
def use_llm(session: AsyncSession):
    """Route background runs through the test session and a given fake LLM."""

    @asynccontextmanager
    async def same_session():
        yield session

    def install(fake) -> FakeLLM:
        app.dependency_overrides[base_session_factory] = lambda: same_session
        factory = fake if not isinstance(fake, FakeLLM) else (lambda: fake)
        app.dependency_overrides[get_llm_factory] = lambda: factory
        return fake

    return install


@pytest.fixture
async def cv(client, cv_data) -> dict:
    r = await client.post("/cv", json={"label": "test", "data": cv_data})
    assert r.status_code == 201
    return r.json()


async def make_job(client, **kw) -> str:
    body = {"title": "Backend Engineer", "company": "Acme", "description": "PostgreSQL, Kafka, Rust, Terraform."} | kw
    r = await client.post("/jobs", json=body)
    return r.json()["id"]


async def drafts(session: AsyncSession, job_id: str) -> list[TailoredDraft]:
    rows = await session.scalars(
        select(TailoredDraft).where(TailoredDraft.job_id == uuid.UUID(job_id)).order_by(TailoredDraft.revision)
    )
    return list(rows)


async def test_tailor_creates_draft_and_moves_to_review(client, session, cv, use_llm):
    fake = use_llm(FakeLLM(good_output()))
    job_id = await make_job(client)

    r = await client.post(f"/jobs/{job_id}/tailor")
    assert r.status_code == 202
    assert r.json()["status"] == "analyzing"

    job = (await client.get(f"/jobs/{job_id}")).json()
    assert job["status"] == "in_review" and job["error"] is None
    assert job["match_score"] == 72 and job["revision_count"] == 1

    [d] = await drafts(session, job_id)
    assert d.revision == 1 and d.status is DraftStatus.draft
    assert d.master_cv_id == uuid.UUID(cv["id"])
    assert d.model == "fake-model" and d.prompt_version.startswith("tailor_v")
    assert d.ai_output == d.content
    TailoredContent.model_validate(d.content)
    # Terraform is in the example CV's skills, so it's moved from missing to matched.
    assert d.missing_keywords == ["Rust"]
    assert "Terraform" in d.matched_keywords
    assert any("moved ['Terraform']" in f for f in d.generation_meta["auto_fixes"])
    assert d.generation_meta["attempts"] == 1
    assert d.generation_meta["usage"]["prompt_tokens"] == 100
    assert d.generation_meta["keyword_check"]["missing_but_in_cv"] == []
    assert d.generation_meta["keyword_check"]["matched_not_in_cv"] == ["event streaming"]

    prompt = fake.calls[0][1]["content"]
    assert "Acme" in prompt and "Alex Rivera" in prompt


async def test_prompt_omits_contact_details(client, cv_data, cv, use_llm):
    fake = use_llm(FakeLLM(good_output()))
    await client.post(f"/jobs/{await make_job(client)}/tailor")
    prompt = fake.calls[0][1]["content"]
    if email := cv_data["basics"].get("email"):
        assert email not in prompt
    if phone := cv_data["basics"].get("phone"):
        assert phone not in prompt


async def test_regenerate_supersedes_and_passes_instructions(client, session, cv, use_llm):
    fake = use_llm(FakeLLM(good_output(), good_output(match_score=80)))
    job_id = await make_job(client)
    await client.post(f"/jobs/{job_id}/tailor")

    r = await client.post(f"/jobs/{job_id}/tailor", json={"instructions": "  Lead with Kafka.  "})
    assert r.status_code == 202

    first, second = await drafts(session, job_id)
    assert (first.status, second.status) == (DraftStatus.superseded, DraftStatus.draft)
    assert second.revision == 2
    assert second.generation_meta["instructions"] == "Lead with Kafka."
    assert "Lead with Kafka." in fake.calls[1][1]["content"]
    job = (await client.get(f"/jobs/{job_id}")).json()
    assert job["match_score"] == 80 and job["revision_count"] == 2


async def test_french_draft_is_written_and_rendered_in_french(client, session, cv, use_llm):
    fake = use_llm(FakeLLM(good_output(), good_output()))
    job_id = await make_job(client)
    await client.post(f"/jobs/{job_id}/tailor")
    await client.post(f"/jobs/{job_id}/tailor", json={"language": "fr"})

    first, second = await drafts(session, job_id)
    assert first.generation_meta["language"] == "en"
    assert second.generation_meta["language"] == "fr"
    assert "<output_language>" not in fake.calls[0][1]["content"]
    assert "<output_language>French</output_language>" in fake.calls[1][1]["content"]
    html = (await client.get(f"/drafts/{second.id}/preview?density=normal")).text
    assert '<html lang="fr">' in html and "<h2>Expérience professionnelle</h2>" in html


async def test_unknown_language_is_rejected(client, cv, use_llm):
    use_llm(FakeLLM(good_output()))
    r = await client.post(f"/jobs/{await make_job(client)}/tailor", json={"language": "de"})
    assert r.status_code == 422


async def test_repair_call_fixes_bad_source_ids(client, session, cv, use_llm):
    bad = good_output()
    bad["experience"][0]["bullets"][0]["source_ids"] = ["made-up-id"]
    fake = use_llm(FakeLLM(bad, good_output()))
    job_id = await make_job(client)
    await client.post(f"/jobs/{job_id}/tailor")

    [d] = await drafts(session, job_id)
    assert d.generation_meta["attempts"] == 2
    assert any("made-up-id" in p for p in d.generation_meta["problems_fixed"])
    repair_msg = fake.calls[1][-1]["content"]
    assert "made-up-id" in repair_msg
    # The repair resends the answer but not the posting, to stay under the tokens/min limit.
    first_prompt, repair_prompt = fake.calls[0][1]["content"], fake.calls[1][1]["content"]
    assert "Left out of this repair" in repair_prompt and "Left out" not in first_prompt
    assert "PostgreSQL, Kafka" in first_prompt and "PostgreSQL, Kafka" not in repair_prompt


async def test_output_still_invalid_after_repair_fails_job(client, session, cv, use_llm):
    bad = good_output(experience=[good_output()["experience"][1]])  # drops the current role
    use_llm(FakeLLM(bad, bad))
    job_id = await make_job(client)
    await client.post(f"/jobs/{job_id}/tailor")

    job = (await client.get(f"/jobs/{job_id}")).json()
    assert job["status"] == "failed"
    assert "northwind" in job["error"] and "repair" in job["error"]
    assert await drafts(session, job_id) == []


async def test_llm_error_fails_job_with_message(client, session, cv, use_llm):
    use_llm(FakeLLM(LLMError("Groq call failed: rate limited")))
    job_id = await make_job(client)
    await client.post(f"/jobs/{job_id}/tailor")

    job = (await client.get(f"/jobs/{job_id}")).json()
    assert job["status"] == "failed"
    assert job["error"] == "Groq call failed: rate limited"


async def test_missing_api_key_fails_job_not_request(client, cv, use_llm):
    def no_key():
        raise LLMError("GROQ_API_KEY is not set.")

    use_llm(no_key)
    job_id = await make_job(client)
    assert (await client.post(f"/jobs/{job_id}/tailor")).status_code == 202
    job = (await client.get(f"/jobs/{job_id}")).json()
    assert (job["status"], job["error"]) == ("failed", "GROQ_API_KEY is not set.")


async def test_failed_job_can_be_retried(client, cv, use_llm):
    use_llm(FakeLLM(LLMError("boom"), good_output()))
    job_id = await make_job(client)
    await client.post(f"/jobs/{job_id}/tailor")
    assert (await client.post(f"/jobs/{job_id}/tailor")).status_code == 202
    job = (await client.get(f"/jobs/{job_id}")).json()
    assert (job["status"], job["error"]) == ("in_review", None)


@pytest.mark.parametrize("state", [JobStatus.analyzing, JobStatus.approved, JobStatus.rejected])
async def test_tailor_rejected_in_wrong_state(client, session, cv, use_llm, state):
    fake = use_llm(FakeLLM())
    job_id = await make_job(client)
    job = await session.get(Job, uuid.UUID(job_id))
    job.status = state
    await session.commit()

    r = await client.post(f"/jobs/{job_id}/tailor")
    assert r.status_code == 409
    assert state.value in r.json()["detail"]
    assert fake.calls == []


async def test_tailor_without_active_cv_is_409(client, use_llm):
    use_llm(FakeLLM())
    job_id = await make_job(client)
    r = await client.post(f"/jobs/{job_id}/tailor")
    assert r.status_code == 409 and "seed_cv" in r.json()["detail"]
    assert (await client.get(f"/jobs/{job_id}")).json()["status"] == "queued"


async def test_tailor_unknown_job_is_404(client, use_llm):
    use_llm(FakeLLM())
    assert (await client.post(f"/jobs/{uuid.uuid4()}/tailor")).status_code == 404


async def test_recover_interrupted(client, session, cv):
    from app.services.pipeline import recover_interrupted

    job_id = await make_job(client)
    job = await session.get(Job, uuid.UUID(job_id))
    job.status = JobStatus.analyzing
    await session.commit()
    assert await recover_interrupted(session) == 1
    data = (await client.get(f"/jobs/{job_id}")).json()
    assert data["status"] == "failed" and "restart" in data["error"]


def test_keyword_check_is_case_and_boundary_aware(cv_data):
    cv = MasterCVData.model_validate(cv_data)
    content = TailoredContent.model_validate(
        good_output(missing_keywords=["kafka", "Go-lang", "SQ"], matched_keywords=["postgresql"])
    )
    flags = keyword_check(content, cv)
    assert flags["missing_but_in_cv"] == ["kafka"]  # "SQ" must not match inside "SQL"
    assert flags["matched_not_in_cv"] == []
