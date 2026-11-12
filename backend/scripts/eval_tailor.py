"""Run the tailoring prompt over every posting in a folder and summarise the results.

    python -m scripts.eval_tailor [data/sample_jobs] [--out data/eval] [--cv data/master_cv.json]

Writes <out>/<prompt_version>/<job>.json (full output + meta) and summary.md.
Runs are paced to stay under GROQ_TPM_LIMIT, so expect roughly one job a minute
on the free tier. Outputs contain CV-derived text; data/eval is gitignored.
"""

import argparse
import asyncio
import json
import time
from pathlib import Path

from app.core.config import get_settings
from app.prompts.tailor import PROMPT_VERSION, JobPosting
from app.services.groq_client import GroqClient, LLMError
from app.services.jd_clean import clean_job_description
from app.services.tailoring import TailoringOutputError, generate, keyword_check
from scripts.try_tailor import load_cv


async def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("folder", nargs="?", default="data/sample_jobs")
    ap.add_argument("--out", default="data/eval")
    ap.add_argument("--cv")
    args = ap.parse_args()

    settings = get_settings()
    cv = await load_cv(args.cv)
    client = GroqClient()
    out_dir = Path(args.out) / PROMPT_VERSION
    out_dir.mkdir(parents=True, exist_ok=True)

    rows = []
    window: list[tuple[float, int]] = []  # (timestamp, tokens) of recent calls
    for path in sorted(Path(args.folder).glob("*.json")):
        job = JobPosting.model_validate_json(path.read_text())
        jd = clean_job_description(job.description, settings.jd_max_chars)
        job = job.model_copy(update={"description": jd.text})

        # Wait until the last minute's usage leaves room for a run with a repair (~9k worst case
        # exceeds the free tier anyway; aim for an empty window instead).
        if settings.groq_tpm_limit:
            now = time.monotonic()
            window = [(t, n) for t, n in window if now - t < 60]
            if window:
                wait = 61 - (now - window[0][0])
                print(f"  waiting {wait:.0f}s for the rate-limit window")
                await asyncio.sleep(wait)

        print(f"{path.stem}: ", end="", flush=True)
        started = time.monotonic()
        record: dict = {"job": path.stem, "title": job.title, "company": job.company,
                        "jd": {"original_chars": jd.original_chars, "sent_chars": len(jd.text),
                               "removed_paragraphs": jd.removed_paragraphs, "truncated": jd.truncated}}
        try:
            r = await generate(client, job, cv)
            window.append((time.monotonic(), r.prompt_tokens + r.completion_tokens))
            c = r.content
            record |= {
                "ok": True, "attempts": r.attempts, "tokens": r.prompt_tokens + r.completion_tokens,
                "latency_ms": r.latency_ms, "match_score": c.match_score,
                "problems_fixed": r.problems_fixed, "warnings": r.warnings, "auto_fixes": r.auto_fixes,
                "keyword_check": keyword_check(c, cv),
                "cover_letter_words": len(c.cover_letter.split()),
                "content": c.model_dump(),
            }
            print(f"ok score={c.match_score} attempts={r.attempts} tokens={record['tokens']} "
                  f"warnings={len(r.warnings)}")
        except (TailoringOutputError, LLMError) as e:
            window.append((time.monotonic(), 6000))
            record |= {"ok": False, "error": str(e)[:1000],
                       "problems": getattr(e, "problems", None)}
            print(f"FAILED: {str(e)[:200]}")
        record["wall_s"] = round(time.monotonic() - started, 1)
        (out_dir / f"{path.stem}.json").write_text(json.dumps(record, indent=2, ensure_ascii=False))
        rows.append(record)
        if "tokens per day" in record.get("error", ""):
            print("Daily token limit reached; stopping. Re-run tomorrow for the remaining jobs.")
            break

    ok = [r for r in rows if r["ok"]]
    lines = [
        f"# Eval {PROMPT_VERSION} ({settings.groq_model})", "",
        f"{len(ok)}/{len(rows)} succeeded; "
        f"{sum(r['attempts'] == 1 for r in ok)} on the first attempt; "
        f"avg tokens {sum(r['tokens'] for r in ok) // max(len(ok), 1)}.", "",
        "| job | ok | score | attempts | tokens | CL words | warnings | repaired |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for r in rows:
        if r["ok"]:
            lines.append(f"| {r['job']} | yes | {r['match_score']} | {r['attempts']} | {r['tokens']} | "
                         f"{r['cover_letter_words']} | {'; '.join(r['warnings']) or '-'} | "
                         f"{'; '.join(r['problems_fixed'])[:200] or '-'} |")
        else:
            lines.append(f"| {r['job']} | NO | - | - | - | - | {r['error'][:200]} | - |")
    (out_dir / "summary.md").write_text("\n".join(lines) + "\n")
    print("\n".join(lines))


if __name__ == "__main__":
    asyncio.run(main())
