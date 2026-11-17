"""Fetch jobs from the ingestion sources.

    python -m scripts.ingest                     # run the scheduled sources (INGEST_SOURCES) once
    python -m scripts.ingest --source sample     # run one source (repeatable)
    python -m scripts.ingest --dry-run           # show what would be added; writes nothing
    python -m scripts.ingest --dry-run --all     # ...including each filtered-out posting and why
    python -m scripts.ingest --list              # list the sources
    python -m scripts.ingest --loop              # the worker: run on the schedule, forever
"""

import argparse
import asyncio
import logging
import re
import sys
from collections import Counter
from datetime import datetime, timezone

from app.core.config import get_settings
from app.ingest import runner
from app.ingest.schedule import next_run_after, run_hours
from app.ingest.sources import REGISTRY, UnknownSource, get_source

log = logging.getLogger("apta.worker")


def _reason_kind(reason: str) -> str:
    """Group filter reasons: "posted 41 days ago (limit 30)" -> "posted N days ago"."""
    if reason.startswith("not open to Kenya"):
        return "not open to Kenya"
    return re.sub(r"\d+", "N", reason.split(" (")[0])


def print_report(reports: list[runner.SourceReport], dry_run: bool, show_all: bool = False) -> None:
    for rep in reports:
        head = f"{rep.source}: fetched {rep.fetched}, " + ", ".join(
            f"{rep.count(o)} {'would be new' if dry_run and o == 'new' else o}"
            for o in ("new", "duplicate", "filtered", "error")
        )
        print(head)
        if rep.error:
            print(f"  fetch failed: {rep.error}")
        lines: Counter[str] = Counter()
        for r in rep.results:
            if r.outcome == "filtered" and not show_all:
                continue
            scope = f" [{r.remote_scope}: {r.remote_why}]" if r.remote_scope and r.outcome == "new" else ""
            lines[f"  [{r.outcome:9}] {r.title} | {r.company}{scope}" + (f"  ({r.reason})" if r.reason else "")] += 1
        for line, n in lines.items():  # in first-seen order; an aggregator can list one role dozens of times
            print(line + (f"  x{n}" if n > 1 else ""))
        if not show_all and rep.count("filtered"):
            kinds = Counter(_reason_kind(r.reason) for r in rep.results if r.outcome == "filtered")
            print("  filtered: " + "; ".join(f"{n} {k}" for k, n in kinds.most_common()) + "  (--all lists them)")


async def run_once(names: list[str], *, dry_run: bool, trigger: runner.Trigger, show_all: bool = False) -> int:
    from app.db.session import SessionLocal, engine

    try:
        sources = [get_source(n) for n in dict.fromkeys(names)]
    except UnknownSource as e:
        print(e, file=sys.stderr)
        return 2
    try:
        reports = await runner.run(SessionLocal, sources, trigger=trigger, dry_run=dry_run)
    except runner.IngestBusy as e:
        print(e, file=sys.stderr)
        return 1
    finally:
        await engine.dispose()
    print_report(reports, dry_run, show_all)
    return 0


async def loop() -> None:
    from app.db.session import SessionLocal

    s = get_settings()
    log.info(
        "worker started: runs at %s (UTC%+d); sources: %s",
        ", ".join(f"{h:02d}:00" for h in run_hours(s.ingest_first_hour, s.ingest_every_hours)),
        s.ingest_utc_offset_hours, ", ".join(s.ingest_source_list) or "none (set INGEST_SOURCES)",
    )
    while True:
        now = datetime.now(timezone.utc)
        nxt = next_run_after(now, first_hour=s.ingest_first_hour, every_hours=s.ingest_every_hours,
                             utc_offset_hours=s.ingest_utc_offset_hours)
        log.info("next run at %s UTC", nxt.strftime("%Y-%m-%d %H:%M"))
        await asyncio.sleep((nxt - now).total_seconds())
        names = get_settings().ingest_source_list
        if not names:
            log.info("no sources scheduled (INGEST_SOURCES is empty); skipping")
            continue
        try:
            await runner.run(SessionLocal, [get_source(n) for n in names], trigger="schedule")
        except Exception:  # keep the worker alive; the next slot tries again
            log.exception("scheduled run failed")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--source", action="append", help="source name (repeatable); default: INGEST_SOURCES")
    ap.add_argument("--dry-run", action="store_true", help="show what would be added; write nothing")
    ap.add_argument("--list", action="store_true", help="list the sources and exit")
    ap.add_argument("--loop", action="store_true", help="run on the schedule forever (the worker)")
    ap.add_argument("--all", action="store_true", help="also list each filtered-out posting")
    args = ap.parse_args()
    s = get_settings()
    logging.basicConfig(level=s.log_level.upper(), format="%(asctime)s %(levelname)s %(name)s: %(message)s")

    if args.list:
        scheduled = set(s.ingest_source_list)
        for name, factory in sorted(REGISTRY.items()):
            print(f"{name:15} {'scheduled ' if name in scheduled else '          '}{factory().description}")
        return 0
    if args.loop:
        asyncio.run(loop())
        return 0
    names = args.source or s.ingest_source_list
    if not names:
        print("No sources: pass --source NAME or set INGEST_SOURCES. See --list.", file=sys.stderr)
        return 2
    return asyncio.run(run_once(names, dry_run=args.dry_run, trigger="cli", show_all=args.all))


if __name__ == "__main__":
    sys.exit(main())
