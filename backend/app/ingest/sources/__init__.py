"""Source adapters by name. Add an adapter here to make it runnable."""

from collections.abc import Callable

from app.ingest.alerts.source import AlertsSource
from app.ingest.base import Source
from app.ingest.sources.boards import (
    ArbeitnowSource,
    RemoteOKSource,
    RemotiveSource,
    WeWorkRemotelySource,
    WorkingNomadsSource,
)
from app.ingest.sources.companies import AshbySource, GreenhouseSource, LeverSource, WorkableSource
from app.ingest.sources.hn import HNHiringSource
from app.ingest.sources.jobindex import JobIndexKenyaSource, JobIndexSource
from app.ingest.sources.sample import SampleSource

REGISTRY: dict[str, Callable[[], Source]] = {
    s.name: s
    for s in (
        RemotiveSource,
        RemoteOKSource,
        WeWorkRemotelySource,
        WorkingNomadsSource,
        ArbeitnowSource,
        HNHiringSource,
        JobIndexSource,
        JobIndexKenyaSource,
        GreenhouseSource,
        LeverSource,
        AshbySource,
        WorkableSource,
        AlertsSource,
        SampleSource,
    )
}


class UnknownSource(ValueError):
    pass


def get_source(name: str) -> Source:
    try:
        return REGISTRY[name]()
    except KeyError:
        raise UnknownSource(f"Unknown source '{name}'. Known: {', '.join(sorted(REGISTRY)) or 'none'}.") from None
