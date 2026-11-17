"""Source adapters by name. Add an adapter here to make it runnable."""

from collections.abc import Callable

from app.ingest.base import Source
from app.ingest.sources.sample import SampleSource

REGISTRY: dict[str, Callable[[], Source]] = {
    SampleSource.name: SampleSource,
}


class UnknownSource(ValueError):
    pass


def get_source(name: str) -> Source:
    try:
        return REGISTRY[name]()
    except KeyError:
        raise UnknownSource(f"Unknown source '{name}'. Known: {', '.join(sorted(REGISTRY)) or 'none'}.") from None
