"""Day 19: the pre-filter score, search.json, rejected jobs and auto-tailoring.

The CV is the committed example (fictional): Python, Go, TypeScript, SQL, FastAPI, gRPC, REST,
Celery, PostgreSQL, Kafka, Redis, dbt, AWS, Docker, Kubernetes, Terraform, GitHub Actions;
"Senior Backend Engineer" since 2022-03, "Backend Engineer" from 2019-06.
"""

import json
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import select

from app.core.config import get_settings
from app.services import groq_budget
from app.ingest import runner
from app.ingest.auto_tailor import auto_tailor
from app.ingest.scoring import (
    Scorer,
    SearchFileError,
    SearchPrefs,
    load_prefs,
    term_for,
    title_level,
    title_words,
    weighted_terms,
    years_asked,
)
from app.models import IngestRun, Job, JobStatus
from app.schemas.master_cv import MasterCVData
from tests.test_ingest import FakeSource, factory, jobs, posting  # noqa: F401  (fixture)
from tests.test_tailor import FakeLLM, cv, good_output  # noqa: F401  (fixture)

NOW = datetime(2026, 11, 18, 9, 0, tzinfo=timezone.utc)

GOOD = """About us
We build payments APIs.

Requirements
- 4+ years of experience building backend services
- Python and FastAPI
- PostgreSQL and Redis
- Docker, Kubernetes on AWS

Nice to have
- Kafka
- Rust
"""

POOR = """What you'll need
- 10+ years of experience with Java and Spring Boot
- Oracle, Angular
- Jenkins, Azure
"""


@pytest.fixture
def example_cv(cv_data) -> MasterCVData:
    return MasterCVData.model_validate(cv_data)


def values(title="Backend Engineer", description=GOOD, *, days_old=1, **kw) -> dict:
    meta = kw.pop("meta", {"remote_eligible": True, "remote_why": "remote, worldwide"})
    return {
        "title": title, "company": kw.pop("company", "ZZ Payments Ltd"), "description": description,
        "posted_at": NOW - timedelta(days=days_old) if days_old is not None else None,
        "employment_type": kw.pop("employment_type", "full_time"), "ingest_meta": meta, **kw,
    }


def write_search(tmp_path, monkeypatch, **prefs):
    path = tmp_path / "search.json"
    path.write_text(json.dumps({"_comment": "test", **prefs}))
    monkeypatch.setenv("INGEST_SEARCH_FILE", str(path))
    get_settings.cache_clear()
    return path


# --- pieces -------------------------------------------------------------------------------


def test_cv_keywords_map_to_vocabulary_terms() -> None:
    assert term_for("Postgres").name == "PostgreSQL"
    assert term_for("postgresql").name == "PostgreSQL"
    assert term_for("Go").name == "Go"
    assert term_for("k8s").name == "Kubernetes"
    assert term_for("GitHub Actions").name == "GitHub Actions"
    assert term_for("Event sourcing").name == "Event sourcing"  # not in the vocabulary: matched literally


def test_ambiguous_words_only_count_as_tech_in_context() -> None:
    go = term_for("Go").regex
    assert go.search("Python, Go, Rust") and go.search("written in Go.") and go.search("Golang services")
    assert not go.search("Go live with the new product") and not go.search("a go-to person")
    rest = term_for("REST").regex
    assert rest.search("REST APIs") and not rest.search("the rest of the team")
    rails = term_for("Rails").regex
    assert rails.search("Ruby on Rails") and not rails.search("guard rails for the model")


def test_required_terms_weigh_double_nice_to_haves() -> None:
    w = weighted_terms(GOOD)
    assert w["Python"] == w["PostgreSQL"] == w["AWS"] == 2
    assert w["Kafka"] == w["Rust"] == 1
    # A bullet that mentions "experience" isn't a heading, so the section stays nice-to-have.
    assert weighted_terms("Nice to have:\n- Experience with Kafka\n- Redis")["Redis"] == 1
    assert weighted_terms("We use Python. Terraform is a plus.") == {"Python": 2, "Terraform": 1}


@pytest.mark.parametrize(
    "title, level",
    [
        ("Senior Backend Engineer", "senior"), ("Sr. Python Developer", "senior"), ("Software Engineer III", "senior"),
        ("Junior Developer", "junior"), ("Software Engineer I", "junior"), ("Graduate Software Engineer", "junior"),
        ("Staff Engineer", "lead"), ("Engineering Manager", "lead"), ("Tech Lead, Payments", "lead"),
        ("Software Engineering Intern", "intern"), ("Backend Engineer", None), ("Python Developer (Remote)", None),
    ],
)
def test_title_level(title, level) -> None:
    assert title_level(title) == level


def test_title_words_treat_engineer_and_developer_alike() -> None:
    assert title_words("Senior Back-End Engineers") == {"backend", "dev"}
    assert title_words("Backend Developer (Remote)") == {"backend", "dev"}
    assert title_words("Full Stack Developer") == {"fullstack", "dev"}


@pytest.mark.parametrize(
    "title",
    ["Technical Support Engineer", "Tier III Service Desk Engineer", "Software Engineer Interviewer",
     "Channel Sales Engineer", "Remote Business Developer", "AI Trainer for Python Developers"],
)
def test_other_roles_get_little_title_credit(title, example_cv) -> None:
    s = Scorer(SearchPrefs(target_titles=["Software Engineer", "Backend Engineer"]), example_cv).score(
        values(title), NOW
    )
    assert s.parts["title"] == 10
    assert "not engineering" in s.why[1]


def test_title_credit_needs_more_than_the_word_engineer(example_cv) -> None:
    sc = Scorer(SearchPrefs(target_titles=["Backend Engineer"]), example_cv)
    assert sc.score(values("Lubes Engineer (Oil & Gas)"), NOW).parts["title"] == 30
    assert sc.score(values("Senior Backend Engineer - Asset Sales"), NOW).parts["title"] == 100
    assert sc.score(values("Backend Lead"), NOW).parts["title"] == 50


def test_years_asked() -> None:
    assert years_asked("5+ years of experience with Python") == 5
    assert years_asked("3-5 years of professional experience") == 3
    assert years_asked("Experience: at least 4 years") == 4
    assert years_asked("We've been around for 20 years. 2 years experience in Go") == 2
    assert years_asked("Founded 12 years ago in Nairobi.") is None


# --- the score --------------------------------------------------------------------------


def test_a_matching_posting_scores_high_and_says_why(example_cv) -> None:
    s = Scorer(SearchPrefs(target_titles=["Backend Engineer"]), example_cv).score(values(), NOW)
    assert s.total >= 85, s
    assert s.parts["title"] == 100 and s.parts["remote"] == 100 and s.parts["freshness"] == 100
    assert {"Python", "FastAPI", "PostgreSQL", "Redis", "Docker", "Kubernetes", "AWS", "Kafka"} <= set(s.matched)
    assert s.missing == ["Rust"]
    assert s.why[0] == "skills: 8 of 9 terms on your CV (7 of 7 required); missing Rust"
    assert "asks 4+ years (you have 7.5)" in s.why[2]
    assert s.rejected == []


def test_a_poor_fit_scores_low(example_cv) -> None:
    s = Scorer(SearchPrefs(target_titles=["Backend Engineer"]), example_cv).score(
        values("Principal Java Engineer", POOR, days_old=20, meta={"remote_eligible": None, "remote_why": "?"}),
        NOW,
    )
    assert s.total < 25, s
    # Lead is one step above the senior level wanted (0.4), and 10 years is well past 7.5 (0.2).
    assert s.parts["skills"] == 0 and s.parts["seniority"] == 20
    assert "Java" in s.missing and s.matched == []


def test_without_target_titles_the_cv_titles_are_used(example_cv) -> None:
    s = Scorer(SearchPrefs(), example_cv).score(values("Senior Backend Engineer"), NOW)
    assert s.why[1] == "title matches 'Senior Backend Engineer'"
    assert Scorer(SearchPrefs(), example_cv).score(values("Python Developer"), NOW).parts["title"] == 30


def test_a_job_without_description_is_not_marked_down_for_skills(example_cv) -> None:
    v = values("Backend Engineer", "(From a glassdoor job alert...)", meta={"needs_description": True})
    s = Scorer(SearchPrefs(), example_cv).score(v, NOW)
    assert s.parts["skills"] == 50 and s.why[0] == "skills: no description yet, so not judged"


def test_extra_and_ignored_skills(example_cv) -> None:
    prefs = SearchPrefs(extra_skills=["Rust"], ignore_skills=["Kafka"])
    s = Scorer(prefs, example_cv).score(values(), NOW)
    assert "Rust" in s.matched and s.missing == ["Kafka"]


def test_hard_filters_reject_whatever_the_score(example_cv) -> None:
    prefs = SearchPrefs(
        blocked_titles=["senior staff"], blocked_keywords=["security clearance"], skip_companies=["ZZ Payments"],
        max_age_days=10, employment_types={"contract": False},
    )
    scorer = Scorer(prefs, example_cv)
    assert scorer.score(values(), NOW).rejected == ["company on the skip list: ZZ Payments Ltd"]
    v = values("Senior Staff Engineer", GOOD + "\nActive security clearance.", company="ZZ Other",
               employment_type="contract", days_old=12)
    assert scorer.score(v, NOW).rejected == [
        "blocked title: senior staff",
        "blocked keyword: security clearance",
        "employment type off in search.json: contract",
        "posted 12 days ago (search.json allows 10)",
    ]
    # "ZZ Pay" isn't "ZZ Payments": company names match on whole words.
    assert not Scorer(SearchPrefs(skip_companies=["ZZ Pay"]), example_cv).hard_reasons(values(), NOW)


def test_below_the_threshold_is_rejected(example_cv) -> None:
    s = Scorer(SearchPrefs(threshold=60), example_cv).score(values("Principal Java Engineer", POOR), NOW)
    assert s.rejected == [f"score {s.total} is below the threshold 60"]


def test_search_file_loading(tmp_path, monkeypatch) -> None:
    assert load_prefs().threshold == 0  # no file: nothing is rejected
    write_search(tmp_path, monkeypatch, threshold=40, levels=["senior"])
    assert load_prefs().levels == ["senior"]
    write_search(tmp_path, monkeypatch, treshold=40)
    with pytest.raises(SearchFileError, match="treshold"):
        load_prefs()
    (tmp_path / "search.json").write_text("{nope")
    with pytest.raises(SearchFileError, match="invalid"):
        load_prefs()


def test_the_committed_example_is_valid() -> None:
    from app.ingest.scoring import BACKEND_DIR

    prefs = load_prefs(BACKEND_DIR / "data" / "search.example.json")
    assert prefs.threshold == 55 and prefs.employment_types.internship is False


# --- the runner -------------------------------------------------------------------------


def scored_postings():
    return [
        posting(1, title="Backend Engineer", description=GOOD.replace("\n", "<br>"), remote=True,
                location="Remote, worldwide"),
        posting(2, title="Principal Java Engineer", description=POOR.replace("\n", "<br>"), remote=True,
                location="Remote, worldwide"),
        posting(3, title="Senior Staff Engineer", description=GOOD.replace("\n", "<br>"), remote=True,
                location="Remote, worldwide"),
    ]


async def test_runs_store_rejected_jobs_with_reasons(session, factory, cv, tmp_path, monkeypatch) -> None:
    write_search(tmp_path, monkeypatch, threshold=50, target_titles=["Backend Engineer"],
                 blocked_titles=["senior staff"])
    dry = (await runner.run(factory, [FakeSource("fake", scored_postings())], trigger="cli", dry_run=True))[0]
    assert [r.outcome for r in dry.results] == ["new", "rejected", "rejected"] and await jobs(session) == []

    rep = (await runner.run(factory, [FakeSource("fake", scored_postings())], trigger="cli"))[0]
    by_title = {j.title: j for j in await jobs(session)}
    good, poor, staff = (by_title[t] for t in ("Backend Engineer", "Principal Java Engineer", "Senior Staff Engineer"))
    assert good.status is JobStatus.queued and good.prefilter_score >= 80
    assert good.ingest_meta["score"]["threshold"] == 50 and "rejected_because" not in good.ingest_meta
    assert poor.status is JobStatus.rejected
    assert poor.ingest_meta["rejected_because"] == [f"score {poor.prefilter_score} is below the threshold 50"]
    assert staff.status is JobStatus.rejected and staff.ingest_meta["rejected_because"] == ["blocked title: senior staff"]
    run = (await session.scalars(select(IngestRun).where(IngestRun.id == rep.run_id))).one()
    assert (run.new, run.rejected, run.filtered) == (1, 2, 0)

    # Rejected jobs are kept, so a repost is a duplicate, not a second chance to be queued.
    again = (await runner.run(factory, [FakeSource("fake", scored_postings())], trigger="cli"))[0]
    assert again.count("duplicate") == 3


async def test_a_rejected_job_can_be_brought_back(client, session, factory, cv, tmp_path, monkeypatch) -> None:
    write_search(tmp_path, monkeypatch, threshold=99)
    await runner.run(factory, [FakeSource("fake", scored_postings()[:1])], trigger="cli")
    (job,) = await jobs(session)
    r = await client.patch(f"/jobs/{job.id}", json={"status": "queued"})
    assert r.status_code == 200 and r.json()["status"] == "queued" and r.json()["prefilter_score"] == job.prefilter_score


async def test_hard_filtered_postings_are_not_enriched(session, factory, tmp_path, monkeypatch) -> None:
    write_search(tmp_path, monkeypatch, blocked_titles=["senior staff"])

    class Enriching(FakeSource):
        enriched: list[str] = []

        async def enrich(self, http, raw):
            self.enriched.append(raw.title)
            return raw

    src = Enriching("fake", scored_postings())
    await runner.run(factory, [src], trigger="cli")
    assert src.enriched == ["Backend Engineer", "Principal Java Engineer"]


async def test_a_broken_search_file_fails_the_runs_and_queues_nothing(session, factory, tmp_path, monkeypatch) -> None:
    write_search(tmp_path, monkeypatch, threshold="high")
    (rep,) = await runner.run(factory, [FakeSource("fake", scored_postings())], trigger="cli")
    assert "search.json is invalid" in rep.error and await jobs(session) == []
    run = (await session.scalars(select(IngestRun).where(IngestRun.id == rep.run_id))).one()
    assert run.finished_at is not None and run.ok is False and "search.json" in run.error


# --- auto-tailor ------------------------------------------------------------------------


async def queue_three(factory, tmp_path, monkeypatch):
    # The worker's view: .env only (the cv fixture's request left the test user's overlay behind),
    # with a Groq key, else auto-tailoring stops before the first job.
    monkeypatch.setenv("GROQ_API_KEY", "test-key")
    get_settings.cache_clear()
    get_settings.apply({}, {})
    write_search(tmp_path, monkeypatch, threshold=50, target_titles=["Backend Engineer"])
    raws = scored_postings()[:2] + [
        posting(4, title="Python Developer", description="<p>Python, FastAPI and Redis.</p>", remote=True,
                location="Remote, worldwide"),
        posting(5, title="Backend Developer", description="<p>Go and Kafka.</p>", remote=True,
                location="Remote, worldwide"),
    ]
    await runner.run(factory, [FakeSource("fake", raws)], trigger="cli")


async def test_auto_tailor_is_off_by_default(session, factory, cv, tmp_path, monkeypatch) -> None:
    await queue_three(factory, tmp_path, monkeypatch)
    assert await auto_tailor(factory, lambda: FakeLLM()) == []


async def test_auto_tailor_takes_the_best_new_jobs_up_to_n_a_day(session, factory, cv, tmp_path, monkeypatch) -> None:
    await queue_three(factory, tmp_path, monkeypatch)
    monkeypatch.setenv("AUTO_TAILOR_TOP_N", "2")
    get_settings.cache_clear()
    fake = FakeLLM(good_output(), good_output())
    started = await auto_tailor(factory, lambda: fake, pause_s=0)
    by_id = {j.id: j for j in await jobs(session)}
    picked = [by_id[i] for i in started]
    queued = sorted((j for j in by_id.values() if j.prefilter_score is not None and j.title != "Principal Java Engineer"),
                    key=lambda j: -j.prefilter_score)
    assert [j.id for j in picked] == [j.id for j in queued[:2]]
    for j in picked:
        await session.refresh(j)
        assert j.status is JobStatus.in_review and j.ingest_meta["auto_tailored_on"]
    assert by_id[queued[2].id].status is JobStatus.queued
    # The rejected job is never sent, and the day's allowance is used up.
    assert len(fake.calls) == 2
    assert await auto_tailor(factory, lambda: fake, pause_s=0) == []


async def test_auto_tailor_stops_before_the_daily_token_limit(session, factory, cv, tmp_path, monkeypatch) -> None:
    await queue_three(factory, tmp_path, monkeypatch)
    monkeypatch.setenv("AUTO_TAILOR_TOP_N", "3")
    monkeypatch.setenv("GROQ_DAILY_TOKEN_LIMIT", "20000")
    get_settings.cache_clear()
    used = iter([0, 12000])  # after the first job, 12k used + 9k estimate > 20k

    async def tokens(session, now, **kw):
        return next(used)

    monkeypatch.setattr(groq_budget, "tokens_last_24h", tokens)
    fake = FakeLLM(good_output())
    assert len(await auto_tailor(factory, lambda: fake, pause_s=0)) == 1
    assert len(fake.calls) == 1
