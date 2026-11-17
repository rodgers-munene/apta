import json
from datetime import datetime
from pathlib import Path

import httpx

from app.ingest.base import RawPosting
from app.models.job import RemoteScope

SAMPLE_FILE = Path(__file__).resolve().parents[3] / "data" / "ingest_sample.json"


class SampleSource:
    """Fictional postings from data/ingest_sample.json, for trying the pipeline without the network.

    Never scheduled by default. Its jobs are titled "ZZ Sample ..." so they are easy to delete.
    """

    name = "sample"
    description = "Fictional postings from data/ingest_sample.json (for trying ingestion offline)."

    def __init__(self, path: Path = SAMPLE_FILE) -> None:
        self.path = path

    async def fetch(self, http: httpx.AsyncClient) -> list[RawPosting]:
        items = json.loads(self.path.read_text())
        return [
            RawPosting(
                title=i["title"],
                company=i["company"],
                description=i.get("description", ""),
                url=i.get("url"),
                location=i.get("location"),
                external_id=i.get("id"),
                posted_at=datetime.fromisoformat(i["posted_at"]) if i.get("posted_at") else None,
                employment_type=i.get("employment_type"),
                remote_scope=RemoteScope(i["remote_scope"]) if i.get("remote_scope") else None,
            )
            for i in items
        ]
