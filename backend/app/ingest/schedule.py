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
