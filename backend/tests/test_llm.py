"""Unit tests for the LLM layer: Groq client (SDK mocked), generate/repair, checks, JD cleaning.
No database, no network."""

import json
from types import SimpleNamespace

import groq
import httpx
import pytest

from app.core.config import Settings
from app.prompts.tailor import PROMPT_VERSION, JobPosting, build_messages
from app.schemas.master_cv import MasterCVData
from app.schemas.tailoring import TailoredContent
from app.services.groq_client import GroqClient, LLMError, LLMOutputRejected, strict_json_schema
from app.services.jd_clean import clean_job_description
from app.services.tailoring import (
    TailoringOutputError,
    check_against_cv,
    generate,
    normalize,
    style_warnings,
)
from tests.test_tailor import FakeLLM, good_output

JOB = JobPosting(title="Backend Engineer", company="Acme", description="PostgreSQL and Kafka.")
_REQ = httpx.Request("POST", "https://api.groq.com/openai/v1/chat/completions")


@pytest.fixture
def cv(cv_data) -> MasterCVData:
    return MasterCVData.model_validate(cv_data)


# --- strict schema -------------------------------------------------------------

def test_strict_schema_closes_every_object():
    schema = strict_json_schema(TailoredContent)

    def objects(node):
        if isinstance(node, dict):
            if node.get("type") == "object":
                yield node
            for v in node.values():
                yield from objects(v)
        elif isinstance(node, list):
            for v in node:
                yield from objects(v)

    found = list(objects(schema))
    assert len(found) >= 3  # content, section, bullet
    for obj in found:
        assert obj["additionalProperties"] is False
        assert set(obj["required"]) == set(obj["properties"])
    assert "default" not in json.dumps(schema)


# --- Groq client with the SDK mocked --------------------------------------------

def make_client(monkeypatch, behaviour, **settings) -> tuple[GroqClient, list[dict]]:
    client = GroqClient(Settings(groq_api_key="test-key", **settings))
    calls: list[dict] = []

    async def create(**kwargs):
        calls.append(kwargs)
        if isinstance(behaviour, Exception):
            raise behaviour
        return behaviour

    monkeypatch.setattr(client._client.chat.completions, "create", create)
    return client, calls


def completion(content: str, finish_reason: str = "stop"):
    return SimpleNamespace(
        model="openai/gpt-oss-120b",
        choices=[SimpleNamespace(finish_reason=finish_reason, message=SimpleNamespace(content=content))],
        usage=SimpleNamespace(prompt_tokens=1200, completion_tokens=800),
    )


MSGS = [{"role": "user", "content": "hi"}]


async def test_client_valid_response(monkeypatch):
    client, calls = make_client(monkeypatch, completion('{"a": 1}'), groq_reasoning_effort="low")
    res = await client.complete_json(MSGS, schema_name="x", schema={"type": "object"})
    assert res.content == '{"a": 1}'
    assert (res.prompt_tokens, res.completion_tokens) == (1200, 800)
    sent = calls[0]
    assert sent["response_format"]["json_schema"]["strict"] is True
    assert sent["extra_body"] == {"reasoning_effort": "low"}
    assert sent["max_tokens"] <= 6000


async def test_client_shrinks_output_budget_to_fit_tpm(monkeypatch):
    client, calls = make_client(monkeypatch, completion("{}"), groq_tpm_limit=8000)
    big = [{"role": "user", "content": "x" * 16000}]  # ~4000 tokens
    await client.complete_json(big, schema_name="x", schema={})
    assert calls[0]["max_tokens"] < 4000


async def test_client_refuses_prompt_over_tpm(monkeypatch):
    client, calls = make_client(monkeypatch, completion("{}"), groq_tpm_limit=8000)
    with pytest.raises(LLMError, match="too large"):
        await client.complete_json([{"role": "user", "content": "x" * 30000}], schema_name="x", schema={})
    assert calls == []


async def test_client_timeout_becomes_llm_error(monkeypatch):
    client, _ = make_client(monkeypatch, groq.APITimeoutError(request=_REQ))
    with pytest.raises(LLMError, match="Groq call failed"):
        await client.complete_json(MSGS, schema_name="x", schema={})


async def test_client_schema_rejection(monkeypatch):
    err = groq.BadRequestError(
        "json_validate_failed: missing properties", response=httpx.Response(400, request=_REQ), body=None
    )
    client, _ = make_client(monkeypatch, err)
    with pytest.raises(LLMOutputRejected):
        await client.complete_json(MSGS, schema_name="x", schema={})


async def test_client_prose_instead_of_json_is_a_rejection(monkeypatch):
    err = groq.BadRequestError(
        "output_parse_failed: model generated output that could not be parsed",
        response=httpx.Response(400, request=_REQ), body=None,
    )
    client, _ = make_client(monkeypatch, err)
    with pytest.raises(LLMOutputRejected):
        await client.complete_json(MSGS, schema_name="x", schema={})


async def test_client_truncated_output(monkeypatch):
    client, _ = make_client(monkeypatch, completion('{"a":', finish_reason="length"))
    with pytest.raises(LLMError, match="token limit"):
        await client.complete_json(MSGS, schema_name="x", schema={})


def test_client_requires_key():
    with pytest.raises(LLMError, match="GROQ_API_KEY"):
        GroqClient(Settings(groq_api_key=""))


# --- generate: valid, repair, hallucination, timeout -----------------------------

async def test_generate_valid_first_try(cv):
    fake = FakeLLM(good_output())
    result = await generate(fake, JOB, cv)
    assert result.attempts == 1 and result.problems_fixed == []
    assert result.prompt_version == PROMPT_VERSION
    assert len(fake.calls) == 1


async def test_generate_repairs_hallucinated_source_id(cv):
    bad = good_output()
    bad["experience"][1]["bullets"][0]["source_ids"] = ["northwind-mentoring"]  # other role's highlight
    fake = FakeLLM(bad, good_output())
    result = await generate(fake, JOB, cv)
    assert result.attempts == 2
    repair = fake.calls[1][-1]["content"]
    assert "northwind-mentoring" in repair and "allowed: brightpay-idempotency" in repair
    assert fake.calls[1][-2] == {"role": "assistant", "content": json.dumps(bad)}


async def test_generate_fails_when_hallucination_survives_repair(cv):
    bad = good_output()
    bad["experience"][0]["bullets"][0]["source_ids"] = ["invented-id"]
    with pytest.raises(TailoringOutputError) as exc:
        await generate(FakeLLM(bad, bad), JOB, cv)
    assert any("invented-id" in p for p in exc.value.problems)


async def test_generate_invalid_json_shape_is_repaired(cv):
    result = await generate(FakeLLM({"summary": "x"}, good_output()), JOB, cv)
    assert result.attempts == 2
    assert any("experience" in p for p in result.problems_fixed)


async def test_generate_timeout_on_first_call_propagates(cv):
    with pytest.raises(LLMError, match="timed out"):
        await generate(FakeLLM(LLMError("Groq call failed: Request timed out.")), JOB, cv)


async def test_generate_timeout_on_repair_says_why_repair_ran(cv):
    bad = good_output()
    bad["experience"][0]["bullets"][0]["source_ids"] = ["invented-id"]
    with pytest.raises(LLMError, match="during the repair call.*invented-id"):
        await generate(FakeLLM(bad, LLMError("Groq call failed: Request timed out.")), JOB, cv)


async def test_generate_retries_after_schema_rejection(cv):
    result = await generate(FakeLLM(LLMOutputRejected("json_validate_failed"), good_output()), JOB, cv)
    assert result.attempts == 2


async def test_generate_asks_for_json_only_after_prose_output(cv):
    llm = FakeLLM(LLMOutputRejected("output_parse_failed"), good_output())
    result = await generate(llm, JOB, cv, instructions="Add French fluency.")
    assert result.attempts == 2
    assert "JSON object only" not in llm.calls[0][-1]["content"]
    assert llm.calls[1][-1]["content"].count("JSON object only") == 1


async def test_generate_normalises_typographic_characters(cv):
    out = good_output(summary="Backend engineer ‑ PostgreSQL “expert”.")
    result = await generate(FakeLLM(out), JOB, cv)
    assert result.content.summary == 'Backend engineer - PostgreSQL "expert".'


# --- checks ----------------------------------------------------------------------

def test_invented_number_in_bullet(cv):
    out = good_output()
    out["experience"][0]["bullets"][1]["text"] = "Mentored 12 engineers."  # CV says four
    problems = check_against_cv(TailoredContent.model_validate(out), cv, JOB)
    assert any("['12']" in p for p in problems)


def test_invented_number_in_cover_letter(cv):
    out = good_output(cover_letter="Dear Hiring Manager,\nI have 7 years of experience.\nAlex Rivera")
    problems = check_against_cv(TailoredContent.model_validate(out), cv, JOB)
    assert any(p.startswith("cover_letter: numbers ['7']") for p in problems)


def test_numbers_from_job_title_are_allowed(cv):
    job = JOB.model_copy(update={"title": "Backend Engineer II, Level 3"})
    out = good_output(cover_letter="Dear Hiring Manager,\nApplying for Level 3.\nAlex Rivera")
    assert check_against_cv(TailoredContent.model_validate(out), cv, job) == []


def test_bullet_count_limits(cv):
    out = good_output()
    out["experience"][0]["bullets"] = out["experience"][0]["bullets"][:1]
    problems = check_against_cv(TailoredContent.model_validate(out), cv, JOB)
    assert any("has 1 bullets, needs 2-5" in p for p in problems)


def test_style_warnings_are_non_blocking(cv):
    out = good_output(summary="A proven, results-driven engineer leveraging Kafka.")
    content = TailoredContent.model_validate(out)
    assert check_against_cv(content, cv, JOB) == []
    warnings = style_warnings(content, JOB)
    assert any("filler words ['leveraging', 'proven', 'results-driven']" in w for w in warnings)
    assert any(w.startswith("cover_letter:") and "words" in w for w in warnings)
    assert any("doesn't mention Acme" in w for w in warnings)


def test_prompt_lists_allowed_ids_per_section(cv):
    prompt = build_messages(JOB, cv)[1]["content"]
    assert "brightpay (tools: Python, FastAPI, PostgreSQL, Redis): brightpay-idempotency, brightpay-throughput" in prompt
    assert "<allowed_skills>" in prompt and "GitHub Actions" in prompt


def test_prompt_asks_for_french_only_when_chosen(cv):
    english = build_messages(JOB, cv)[1]["content"]
    french = build_messages(JOB, cv, language="fr")[1]["content"]
    assert "<output_language>" not in english
    assert "<output_language>French</output_language>" in french and "Madame, Monsieur," in french


async def test_generate_passes_the_language_to_every_call(cv):
    out = good_output()
    out["experience"][0]["bullets"][0]["source_ids"] = ["invented-id"]
    llm = FakeLLM(out, good_output())
    await generate(llm, JOB, cv, language="fr")
    assert all("<output_language>French" in call[1]["content"] for call in llm.calls)


def test_metric_values_count_as_cv_numbers_in_free_text(cv):
    # Each highlight's metrics are facts too, so the summary and cover letter may quote them.
    metrics = [(h, m) for e in cv.experience for h in e.highlights for m in h.metrics]
    if not metrics:
        pytest.skip("example CV has no metrics")
    _, m = metrics[0]
    out = good_output(summary=f"Cut a key cost by {m.value:g}%.")
    problems = check_against_cv(TailoredContent.model_validate(out), cv, JOB)
    assert not any(p.startswith("summary: numbers") for p in problems)


def test_french_third_person_cover_letter_is_an_error(cv):
    out = good_output(cover_letter="Le candidat a construit des pipelines.")
    problems = check_against_cv(TailoredContent.model_validate(out), cv, JOB)
    assert any("third person" in p for p in problems)


# --- attribution and auto-fixes --------------------------------------------------

def test_tool_from_another_role_in_bullet_is_an_error(cv):
    out = good_output()
    # FastAPI is only shown at BrightPay, not Northwind.
    out["experience"][0]["bullets"][0]["text"] = "Rebuilt shipment-tracking ingestion on Kafka and FastAPI."
    problems = check_against_cv(TailoredContent.model_validate(out), cv, JOB)
    assert any("northwind' bullet 1: mentions ['FastAPI']" in p for p in problems)


def test_tool_from_the_section_tech_is_allowed(cv):
    out = good_output()
    # Kubernetes isn't in the cited highlight, but it's in Northwind's tech list.
    out["experience"][0]["bullets"][0]["text"] = "Rebuilt shipment-tracking ingestion on Kafka and Kubernetes."
    assert check_against_cv(TailoredContent.model_validate(out), cv, JOB) == []


def test_cover_letter_misattribution_is_an_error(cv):
    letter = ("Dear Hiring Manager,\n\nAt BrightPay I built Kafka pipelines. "
              "At Northwind Logistics I ran Kafka in production.\n\nAlex Rivera")
    problems = check_against_cv(TailoredContent.model_validate(good_output(cover_letter=letter)), cv, JOB)
    assert len(problems) == 1
    assert "ties ['Kafka'] to BrightPay" in problems[0]


def test_project_called_an_employer_warns(cv):
    letter = "Dear Hiring Manager,\n\nAt pgwatch-lite I built a detector.\n\nAlex Rivera"
    content = TailoredContent.model_validate(good_output(cover_letter=letter))
    assert any("it's a project, not an employer" in w for w in style_warnings(content, JOB, cv))


def test_normalize_fixes_skill_spelling_and_missing_keywords(cv):
    content = TailoredContent.model_validate(good_output(
        skills_to_emphasize=["postgresql", "Kafka", "Rust", "Kafka"],
        missing_keywords=["Rust", "terraform"],
    ))
    fixed, fixes = normalize(content, cv)
    assert fixed.skills_to_emphasize == ["PostgreSQL", "Kafka"]
    assert fixed.missing_keywords == ["Rust"]
    assert "terraform" in fixed.matched_keywords
    assert any("dropped ['Rust']" in f for f in fixes)


async def test_generate_fixes_skills_without_a_repair_call(cv):
    fake = FakeLLM(good_output(skills_to_emphasize=["PostgreSQL", "Postgres 16"]))
    result = await generate(fake, JOB, cv)
    assert result.attempts == 1 and len(fake.calls) == 1
    assert result.content.skills_to_emphasize == ["PostgreSQL"]
    assert result.auto_fixes


# --- job description cleaning ----------------------------------------------------

def test_jd_clean_strips_html_and_boilerplate():
    raw = (
        "<h2>About the role</h2><p>Build APIs&nbsp;in <b>Python</b>.</p>"
        "<ul><li>PostgreSQL</li><li>Docker</li></ul>"
        "<p>Acme is an Equal Opportunity Employer. All qualified applicants will receive "
        "consideration without regard to race, color, religion...</p>"
        "<p>We provide reasonable accommodations to applicants with disabilities.</p>"
    )
    jd = clean_job_description(raw)
    assert "<" not in jd.text and "&nbsp;" not in jd.text
    assert "Build APIs in Python." in jd.text
    assert "- PostgreSQL" in jd.text
    assert "Equal Opportunity" not in jd.text and "accommodation" not in jd.text
    assert jd.removed_paragraphs == 2 and not jd.truncated


def test_jd_clean_truncates_on_a_boundary():
    raw = "\n\n".join(f"Paragraph {i}: " + "word " * 60 for i in range(40))
    jd = clean_job_description(raw, max_chars=2000)
    assert jd.truncated and len(jd.text) <= 2000 + 30
    assert jd.text.endswith("[...posting truncated]")
    assert "word \n[...posting" not in jd.text  # cut at a paragraph, not mid-sentence
    assert jd.original_chars == len(raw)


def test_jd_clean_keeps_text_if_everything_looks_like_boilerplate():
    jd = clean_job_description("We are an equal opportunity employer building Python APIs.")
    assert "Python APIs" in jd.text and jd.removed_paragraphs == 0


def test_third_person_cover_letter_is_an_error(cv):
    letter = "Dear Hiring Manager,\n\nThis candidate built Kafka pipelines at Northwind Logistics.\n\nAlex Rivera"
    problems = check_against_cv(TailoredContent.model_validate(good_output(cover_letter=letter)), cv, JOB)
    assert any("third person" in p for p in problems)


# --- choosing roles and added keywords (tailor_v8) -------------------------------

def test_prompt_names_the_latest_role(cv):
    prompt = build_messages(JOB, cv)[1]["content"]
    assert "<latest_role>northwind</latest_role>" in prompt  # the current role


def test_latest_role_prefers_a_current_role_then_the_latest_end(cv):
    from app.prompts.tailor import latest_role

    assert latest_role(cv) == "northwind"
    ended = cv.model_copy(deep=True)
    ended.experience[0].end = "2023-01"
    ended.experience[1].end = "2024-05"
    assert latest_role(ended) == "brightpay"
    assert latest_role(cv.model_copy(update={"experience": []})) is None


def test_an_older_role_can_be_left_out(cv):
    out = good_output()
    out["experience"] = out["experience"][:1]  # only Northwind, the current role
    assert check_against_cv(TailoredContent.model_validate(out), cv, JOB) == []


def test_leaving_out_the_latest_role_is_an_error(cv):
    out = good_output()
    out["experience"] = out["experience"][1:]  # only BrightPay
    problems = check_against_cv(TailoredContent.model_validate(out), cv, JOB)
    assert problems == ["experience: the most recent role 'northwind' is missing; always include it"]


def _added(keyword, *source_ids, reason="Shown by the cited work."):
    return {"keyword": keyword, "source_ids": list(source_ids), "reason": reason}


def test_added_keyword_must_cite_known_highlights(cv):
    out = good_output(added_keywords=[
        _added("payment APIs", "brightpay-idempotency"),
        _added("SRE", "made-up-id"),
        _added("on-call"),
    ])
    problems = check_against_cv(TailoredContent.model_validate(out), cv, JOB)
    assert problems == [
        "added_keywords: 'SRE' cites ['made-up-id'], which are not highlight ids in the CV",
        "added_keywords: 'on-call' cites no highlights; cite the ones that show it or drop it",
    ]


def test_normalize_handles_added_keywords(cv):
    out = good_output(
        summary="Backend engineer focused on PostgreSQL and payment APIs.",
        skills_to_emphasize=["PostgreSQL", "Payment APIs"],  # an added keyword may be a skill
        matched_keywords=["PostgreSQL"],
        missing_keywords=["Rust", "payment APIs", "Redis"],
        added_keywords=[
            _added("payment APIs", "brightpay-idempotency"),
            _added("Payment APIs", "brightpay-idempotency"),  # duplicate
            _added("Redis", "brightpay-throughput"),  # in the CV already, so just matched
            _added("latency tuning", "northwind-tracking-latency"),  # used nowhere yet
        ],
    )
    content, fixes = normalize(TailoredContent.model_validate(out), cv)
    assert [a.keyword for a in content.added_keywords] == ["payment APIs", "latency tuning"]
    assert content.skills_to_emphasize == ["PostgreSQL", "payment APIs", "latency tuning"]
    assert content.missing_keywords == ["Rust"]
    assert content.matched_keywords == ["PostgreSQL", "Redis", "payment APIs", "latency tuning"]
    assert "added_keywords: moved ['Redis'] to matched (they appear in the CV)" in fixes
    assert "skills_to_emphasize: added ['latency tuning'] (added keywords no bullet uses)" in fixes


def test_added_keywords_are_not_flagged_as_matched_but_not_in_cv(cv):
    from app.services.tailoring import keyword_check

    out = good_output(matched_keywords=["payment APIs"], added_keywords=[_added("payment APIs", "brightpay-idempotency")])
    assert keyword_check(TailoredContent.model_validate(out), cv)["matched_not_in_cv"] == []


def test_drafts_without_added_keywords_still_load():
    out = good_output()
    out.pop("added_keywords", None)
    assert TailoredContent.model_validate(out).added_keywords == []
