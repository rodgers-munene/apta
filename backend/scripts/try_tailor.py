"""Run the tailoring prompt once against the active master CV.

    python -m scripts.try_tailor [job.json] [--out result.json] [--cv data/master_cv.json]

job.json has title, company, description and optional location. With --cv the
CV is read from a file instead of the database.
"""

import argparse
import asyncio
import json
import sys
from pathlib import Path

from app.prompts.tailor import JobPosting
from app.schemas.master_cv import MasterCVData
from app.core.config import get_settings
from app.services.groq_client import GroqClient, LLMError
from app.services.jd_clean import clean_job_description
from app.services.tailoring import TailoringOutputError, generate


async def load_cv(path: str | None) -> MasterCVData:
    if path:
        return MasterCVData.model_validate_json(Path(path).read_text())
    from app.db.session import engine
    from app.services import master_cv
    from scripts._user import user_sessions

    try:
        async with (await user_sessions())() as session:
            cv = await master_cv.get_active(session)
    finally:
        await engine.dispose()
    if cv is None:
        sys.exit("No active master CV. Run `python -m scripts.seed_cv` first.")
    return MasterCVData.model_validate(cv.data)


async def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("job", nargs="?", default="data/sample_jobs/backend_engineer.json")
    ap.add_argument("--cv")
    ap.add_argument("--out")
    args = ap.parse_args()

    job = JobPosting.model_validate_json(Path(args.job).read_text())
    jd = clean_job_description(job.description, get_settings().jd_max_chars)
    job = job.model_copy(update={"description": jd.text})
    cv = await load_cv(args.cv)

    try:
        result = await generate(GroqClient(), job, cv)
    except TailoringOutputError as e:
        print("Model output failed validation after repair:", *e.problems, sep="\n- ", file=sys.stderr)
        sys.exit(1)
    except LLMError as e:
        sys.exit(f"LLM call failed: {e}")

    c = result.content
    print(f"model={result.model} prompt={result.prompt_version} attempts={result.attempts} "
          f"tokens={result.prompt_tokens}+{result.completion_tokens} latency={result.latency_ms}ms")
    if result.problems_fixed:
        print("repaired:", *result.problems_fixed, sep="\n  - ")
    if result.auto_fixes:
        print("auto-fixed:", *result.auto_fixes, sep="\n  - ")
    if result.warnings:
        print("warnings:", *result.warnings, sep="\n  - ")
    print(f"\nmatch_score: {c.match_score}")
    print(f"matched: {', '.join(c.matched_keywords)}")
    print(f"missing: {', '.join(c.missing_keywords)}")
    print(f"\nSUMMARY\n{c.summary}")
    for kind in ("experience", "projects"):
        for s in getattr(c, kind):
            print(f"\n[{kind}: {s.ref_id}]")
            for b in s.bullets:
                print(f"  - {b.text}  <{', '.join(b.source_ids)}>")
    print(f"\nSKILLS: {', '.join(c.skills_to_emphasize)}")
    print(f"\nCOVER LETTER ({len(c.cover_letter.split())} words)\n{c.cover_letter}")

    if args.out:
        Path(args.out).write_text(json.dumps(c.model_dump(), indent=2, ensure_ascii=False))
        print(f"\nwrote {args.out}")


if __name__ == "__main__":
    asyncio.run(main())
