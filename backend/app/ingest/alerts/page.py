"""The full description from a posting page, for boards whose terms allow fetching it.

Job boards publish a schema.org `JobPosting` as JSON-LD for search engines (Google for
Jobs). Reading it avoids scraping the page layout, and it is the same text the page shows.
"""

import html
import json
import re
from typing import Any

_LD = re.compile(r"<script[^>]+type=[\"']application/ld\+json[\"'][^>]*>(.*?)</script>", re.I | re.S)


def _postings(node: Any):
    if isinstance(node, list):
        for n in node:
            yield from _postings(n)
    elif isinstance(node, dict):
        kind = node.get("@type")
        if kind == "JobPosting" or (isinstance(kind, list) and "JobPosting" in kind):
            yield node
        for key in ("@graph", "mainEntity", "itemListElement", "item"):
            if key in node:
                yield from _postings(node[key])


def job_posting(page: str) -> dict | None:
    """The page's first JSON-LD JobPosting that has a description, or None."""
    for block in _LD.findall(page):
        try:
            data = json.loads(block)
        except ValueError:
            try:  # some pages HTML-escape the whole block
                data = json.loads(html.unescape(block))
            except ValueError:
                continue
        for posting in _postings(data):
            if str(posting.get("description") or "").strip():
                return posting
    return None


def description_from_page(page: str) -> str | None:
    posting = job_posting(page)
    if posting is None:
        return None
    # Often HTML-escaped HTML ("&lt;p&gt;"); jd_clean turns it into text later.
    return html.unescape(str(posting["description"]))
