from datetime import datetime, timedelta, timezone


def run_hours(first_hour: int, every_hours: int) -> list[int]:
    """Local hours of the day the worker runs at, e.g. (6, 6) -> [0, 6, 12, 18]."""
    every = max(1, min(every_hours, 24))
    return sorted({(first_hour + i * every) % 24 for i in range(-(-24 // every))})


def next_run_after(now: datetime, *, first_hour: int, every_hours: int, utc_offset_hours: int) -> datetime:
    """The next run time strictly after `now` (aware), returned in UTC."""
    tz = timezone(timedelta(hours=utc_offset_hours))
    local = now.astimezone(tz)
    for day in range(2):
        base = (local + timedelta(days=day)).replace(minute=0, second=0, microsecond=0)
        for hour in run_hours(first_hour, every_hours):
            candidate = base.replace(hour=hour)
            if candidate > local:
                return candidate.astimezone(timezone.utc)
    raise AssertionError("unreachable: there is always a run within two days")


def next_runs(now: datetime, n: int, *, first_hour: int, every_hours: int, utc_offset_hours: int) -> list[datetime]:
    """The next `n` run times after `now`, in UTC."""
    out: list[datetime] = []
    at = now
    for _ in range(n):
        at = next_run_after(at, first_hour=first_hour, every_hours=every_hours, utc_offset_hours=utc_offset_hours)
        out.append(at)
    return out


def due_slot(
    prev: datetime, now: datetime, *, first_hour: int, every_hours: int, utc_offset_hours: int
) -> datetime | None:
    """The run slot in (prev, now], if there is one: the worker checks about once a minute.

    `prev` is the previous check, so a schedule changed in between only fires a slot that
    fell inside the last minute, never one from hours ago.
    """
    slot = next_run_after(prev, first_hour=first_hour, every_hours=every_hours, utc_offset_hours=utc_offset_hours)
    return slot if slot <= now else None
