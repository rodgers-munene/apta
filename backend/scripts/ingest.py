"""Fetch jobs from the ingestion sources.

    python -m scripts.ingest                     # run the scheduled sources (Settings, else INGEST_SOURCES) once
    python -m scripts.ingest --source sample     # run one source (repeatable)
    python -m scripts.ingest --dry-run           # show what would be added; writes nothing
    python -m scripts.ingest --dry-run --all     # ...including each filtered-out posting and why
    python -m scripts.ingest --dry-run --no-links   # one line per posting (links are printed by default)
    python -m scripts.ingest --dry-run --save data/eval/postings   # also record them for scripts.score_check
    python -m scripts.ingest --list              # list the sources
    python -m scripts.ingest --loop              # the worker: run on the schedule, forever

It works on one user's data and settings: APTA_USER, else ADMIN_EMAIL (see scripts/_user.py).
"""

import argparse
import asyncio
import json
import logging
import re
import sys
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

from app.core.config import get_settings
from app.ingest import runner
from app.ingest.schedule import due_slot, next_run_after, run_hours
from app.ingest.sources import REGISTRY, UnknownSource, get_source

log = logging.getLogger("apta.worker")


def _reason_kind(reason: str) -> str:
    """Group filter reasons: "posted 41 days ago (limit 30)" -> "posted N days ago"."""
    if reason.startswith("not open to Kenya"):
        return "not open to Kenya"
    return re.sub(r"\d+", "N", reason.split(" (")[0])


def posted(at: datetime | None, now: datetime) -> str:
    """ "2026-11-12 (6d)", or blanks of the same width when the source gives no date."""
    if at is None:
        return f"{'no date':17}"
    days = max(0, (now - at).days)
    return f"{at:%Y-%m-%d} ({days}d)".ljust(17)


def print_report(
    reports: list[runner.SourceReport], dry_run: bool, show_all: bool = False, show_links: bool = True
) -> None:
    now = datetime.now(timezone.utc)
    for rep in reports:
        head = f"{rep.source}: fetched {rep.fetched}, " + ", ".join(
            f"{rep.count(o)} {'would be ' + o if dry_run and o in ('new', 'rejected') else o}"
            for o in ("new", "rejected", "duplicate", "filtered", "error")
        )
        print(head)
        if rep.error:
            print(f"  fetch failed: {rep.error}")
        lines: Counter[str] = Counter()
        links: dict[str, str] = {}
        # Stored postings best first; the rest in the order they came.
        results = sorted(rep.results, key=lambda r: -(r.score if r.score is not None else 101))
        for r in results:
            if r.outcome == "filtered" and not show_all:
                continue
            score = f"{r.score:3d} " if r.score is not None else "    "
            scope = f" [{r.remote_scope}: {r.remote_why}]" if r.remote_scope and r.outcome == "new" else ""
            line = (
                f"  [{r.outcome:9}] {score}{posted(r.posted_at, now)}  {r.title} | {r.company}{scope}"
                + (f"  ({r.reason})" if r.reason else "")
            )
            lines[line] += 1
            if r.url and show_links:
                links.setdefault(line, r.url)
        for line, n in lines.items():  # in first-seen order; an aggregator can list one role dozens of times
            print(line + (f"  x{n}" if n > 1 else ""))
            if line in links:
                print(f"{'':16}{links[line]}")
        if not show_all and rep.count("filtered"):
            kinds = Counter(_reason_kind(r.reason) for r in rep.results if r.outcome == "filtered")
            print("  filtered: " + "; ".join(f"{n} {k}" for k, n in kinds.most_common()) + "  (--all lists them)")


def save_postings(reports: list[runner.SourceReport], out_dir: Path) -> Path:
    """Append this run's stored-or-would-be-stored postings to <out_dir>/<date>.jsonl."""
    out_dir.mkdir(parents=True, exist_ok=True)
    now = datetime.now(timezone.utc)
    path = out_dir / f"{now:%Y-%m-%d}.jsonl"
    with path.open("a") as f:
        for rep in reports:
            for r in rep.results:
                if r.values is not None:
                    f.write(json.dumps({"seen_at": now.isoformat(), "values": r.values}, default=str) + "\n")
    return path


async def run_once(
    names: list[str],
    *,
    dry_run: bool,
    trigger: runner.Trigger,
    show_all: bool = False,
    save: Path | None = None,
    show_links: bool = True,
) -> int:
    from app.db.session import engine
    from scripts._user import user_sessions

    try:
        sources = [get_source(n) for n in dict.fromkeys(names)]
    except UnknownSource as e:
        print(e, file=sys.stderr)
        return 2
    try:
        reports = await runner.run(await user_sessions(), sources, trigger=trigger, dry_run=dry_run)
    except runner.IngestBusy as e:
        print(e, file=sys.stderr)
        return 1
    finally:
        await engine.dispose()
    print_report(reports, dry_run, show_all, show_links)
    if save:
        print(f"saved to {save_postings(reports, save)}")
    return 0


async def load_saved_settings():
    """The user's saved Settings over .env (they apply inside this asyncio.run only, so returned)."""
    from app.db.session import engine
    from scripts._user import user_sessions

    try:
        await user_sessions()
        return get_settings()
    finally:
        await engine.dispose()


CHECK_EVERY_S = 60  # how often the worker re-reads the settings
RECORD_DIR = Path("data/eval/postings")  # where the worker records postings when that setting is on


def _schedule(s) -> dict:
    return dict(first_hour=s.ingest_first_hour, every_hours=s.ingest_every_hours,
                utc_offset_hours=s.ingest_utc_offset_hours)


def _describe(s) -> str:
    hours = ", ".join(f"{h:02d}:00" for h in run_hours(s.ingest_first_hour, s.ingest_every_hours))
    record = f"; recording to {RECORD_DIR}" if s.ingest_record_postings else ""
    return (f"runs at {hours} (UTC{s.ingest_utc_offset_hours:+d}); "
            f"sources: {', '.join(s.ingest_source_list) or 'none'}{record}")


async def loop() -> None:
    """Re-read the settings every minute and run each slot as it comes; changes need no restart."""
    from app.db.session import SessionLocal
    from app.ingest.auto_tailor import auto_tailor
    from app.services import settings_store
    from app.services.groq_client import GroqClient
    from scripts._user import user_sessions

    await settings_store.startup(SessionLocal, get_settings().admin_email)
    sessions = await user_sessions()
    described, announced = "", None
    prev = datetime.now(timezone.utc)
    while True:
        await settings_store.refresh_with(sessions)
        s = get_settings()
        if (d := _describe(s)) != described:
            log.info("worker %s: %s", "settings changed" if described else "started", d)
            described = d
        now = datetime.now(timezone.utc)
        slot = due_slot(prev, now, **_schedule(s))
        prev = now
        if slot is None:
            nxt = next_run_after(now, **_schedule(s))
            if nxt != announced:
                log.info("next run at %s UTC", nxt.strftime("%Y-%m-%d %H:%M"))
                announced = nxt
            await asyncio.sleep(min(CHECK_EVERY_S, max(0.0, (nxt - now).total_seconds())))
            continue
        names = s.ingest_source_list
        if not names:
            log.info("no sources scheduled (turn one on in Settings); skipping")
            continue
        try:
            reports = await runner.run(sessions, [get_source(n) for n in names], trigger="schedule")
        except Exception:  # keep the worker alive; the next slot tries again
            log.exception("scheduled run failed")
        else:
            if s.ingest_record_postings:
                try:
                    log.info("recorded postings to %s", save_postings(reports, RECORD_DIR))
                except OSError:
                    log.exception("recording postings failed")
        try:
            if tailored := await auto_tailor(sessions, GroqClient):
                log.info("auto-tailored %d job(s)", len(tailored))
        except Exception:
            log.exception("auto-tailor failed")
        prev = datetime.now(timezone.utc)  # a long run doesn't make up the slots it overlapped


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--source", action="append", help="source name (repeatable); default: the scheduled ones")
    ap.add_argument("--dry-run", action="store_true", help="show what would be added; write nothing")
    ap.add_argument("--list", action="store_true", help="list the sources and exit")
    ap.add_argument("--loop", action="store_true", help="run on the schedule forever (the worker)")
    ap.add_argument("--all", action="store_true", help="also list each filtered-out posting")
    ap.add_argument("--no-links", action="store_true", help="don't print each posting's link under it")
    ap.add_argument("--save", type=Path, metavar="DIR", help="append the scored postings to DIR/<date>.jsonl")
    args = ap.parse_args()
    s = get_settings()
    logging.basicConfig(level=s.log_level.upper(), format="%(asctime)s %(levelname)s %(name)s: %(message)s")

    if not args.loop and (args.list or not args.source):
        s = asyncio.run(load_saved_settings())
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
        print("No sources: pass --source NAME or turn one on in Settings. See --list.", file=sys.stderr)
        return 2
    return asyncio.run(run_once(names, dry_run=args.dry_run, trigger="cli", show_all=args.all, save=args.save,
                                 show_links=not args.no_links))


if __name__ == "__main__":
    sys.exit(main())
