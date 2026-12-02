"""Check the pre-filter score against your own picks (Day 19's "done when").

1. Record postings for a few days. Dry runs write nothing to the queue:
       python -m scripts.ingest --dry-run --source jobindex --save data/eval/postings
2. Write a labels file to fill in. It keeps labels you've already filled in:
       python -m scripts.score_check data/eval/postings/*.jsonl --template data/eval/labels.csv
   Put y (you'd apply) or n (you wouldn't) in the `label` column.
3. Rescore with the current search.json and active CV, and compare:
       python -m scripts.score_check data/eval/postings/*.jsonl --labels data/eval/labels.csv

The aim is to drop few good jobs, with under half of what is queued being poor. data/eval/ is gitignored.
"""

import argparse
import asyncio
import csv
import json
import sys
from datetime import datetime
from pathlib import Path

from app.ingest import runner
from app.ingest.scoring import Score, Scorer

FIELDS = ["label", "score", "title", "company", "key"]


def load_postings(paths: list[Path]) -> list[tuple[datetime, dict]]:
    """(seen_at, job values), keeping the first copy of each posting."""
    out, seen = [], set()
    for path in paths:
        for line in path.read_text().splitlines():
            if not line.strip():
                continue
            rec = json.loads(line)
            v = rec["values"]
            k = key(v)
            if k in seen:
                continue
            seen.add(k)
            if v.get("posted_at"):
                v["posted_at"] = datetime.fromisoformat(v["posted_at"])
            out.append((datetime.fromisoformat(rec["seen_at"]), v))
    return out


def key(values: dict) -> str:
    return values.get("source_url") or f"{values['source']}:{values.get('dedupe_key')}"


def queued(s: Score, threshold: int) -> bool:
    hard = [r for r in s.rejected if not r.startswith("score ")]
    return not hard and s.total >= threshold


def write_template(path: Path, scored: list[tuple[dict, Score]]) -> None:
    old = {}
    if path.exists():
        with path.open() as f:
            old = {r["key"]: r["label"] for r in csv.DictReader(f)}
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="") as f:
        w = csv.DictWriter(f, FIELDS)
        w.writeheader()
        for v, s in sorted(scored, key=lambda p: -p[1].total):
            w.writerow({"label": old.get(key(v), ""), "score": s.total, "title": v["title"],
                        "company": v["company"], "key": key(v)})
    print(f"wrote {len(scored)} postings to {path} ({sum(bool(x) for x in old.values())} labels kept)")


def compare(path: Path, scored: list[tuple[dict, Score]], threshold: int) -> None:
    with path.open() as f:
        labels = {r["key"]: r["label"].strip().lower()[:1] for r in csv.DictReader(f) if r["label"].strip()}
    rows = [(s, labels[key(v)] == "y") for v, s in scored if key(v) in labels]
    good = sum(g for _, g in rows)
    if not rows or not good:
        print("No labelled postings (or no y labels) among these postings.")
        return
    print(f"{len(rows)} labelled postings, {good} good. Threshold sweep (* = search.json threshold):")
    print("  threshold  queued  good kept  good dropped  poor share of queued")
    for t in range(0, 101, 5):
        q = [g for s, g in rows if queued(s, t)]
        kept = sum(q)
        poor = (len(q) - kept) / len(q) if q else 0.0
        mark = "*" if t == threshold else " "
        print(f" {mark}{t:4d}      {len(q):6d}  {kept:5d}/{good:<4d} {good - kept:8d}      {poor:6.0%}")
    dropped = [(s, g) for s, g in rows if g and not queued(s, threshold)]
    if dropped:
        print(f"\nGood postings the current threshold ({threshold}) rejects:")
        for s, _ in sorted(dropped, key=lambda p: -p[0].total):
            print(f"  {s.total:3d}  " + " | ".join(s.rejected))


async def main_async(args) -> int:
    from app.db.session import engine
    from scripts._user import user_sessions

    try:
        scorer = await runner.load_scorer(await user_sessions())
    finally:
        await engine.dispose()
    postings = load_postings(args.files)
    scored = [(v, scorer.score(v, seen)) for seen, v in postings]
    if args.template:
        write_template(args.template, scored)
    elif args.labels:
        compare(args.labels, scored, scorer.prefs.threshold)
    else:
        totals = sorted(s.total for _, s in scored)
        if not totals:
            print("no postings")
            return 1
        kept = sum(queued(s, scorer.prefs.threshold) for _, s in scored)
        print(f"{len(totals)} postings; scores min {totals[0]}, median {totals[len(totals) // 2]}, max {totals[-1]}; "
              f"{kept} would be queued at threshold {scorer.prefs.threshold}")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("files", nargs="+", type=Path, help="JSONL files written by scripts.ingest --save")
    ap.add_argument("--template", type=Path, help="write a labels CSV to fill in")
    ap.add_argument("--labels", type=Path, help="compare the scores with this labels CSV")
    return asyncio.run(main_async(ap.parse_args()))


if __name__ == "__main__":
    sys.exit(main())
