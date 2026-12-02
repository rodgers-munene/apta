"""The first-run wizard: a few plain answers (titles, level, where, companies) turned into the
search preferences, the ingestion search terms and a schedule with sensible sources.

Suggestions come from the active CV, so a user who just uploaded theirs mostly confirms.
"""

import re
from datetime import date

from app.core.config import get_settings
from app.ingest.scoring import LEVELS, Level, SearchPrefs, load_prefs
from app.ingest.sources.companies import PLATFORMS, Companies
from app.schemas.master_cv import MasterCVData
from app.schemas.settings import OnboardingAnswers, OnboardingSuggestion, SettingsPatch

# Job boards anyone's search can use: no key, no mailbox, open to remote applicants.
BOARDS = ["remotive", "remoteok", "weworkremotely", "workingnomads", "arbeitnow", "hn_hiring", "jobindex"]
LOCAL_BOARDS = ["jobindex_kenya"]  # on-site and hybrid jobs in Kenya
DEFAULT_THRESHOLD = 45  # a gentle start; the Settings page's preview shows what a change would do
_LEVEL_WORDS = {"intern", "junior", "jr", "mid", "middle", "senior", "sr", "lead", "principal", "staff", "head",
                "chief", "i", "ii", "iii", "iv", "and", "or", "of", "the", "a", "an", "for", "in", "at", "to", "with"}


def title_keywords(titles: list[str]) -> list[str]:
    """Words of the titles that a posting's title should share (level words and filler dropped)."""
    out: list[str] = []
    for title in titles:
        for word in re.findall(r"[a-z0-9+#.]+(?:-[a-z0-9]+)*", title.lower()):
            word = word.strip(".")
            if len(word) > 1 and word not in _LEVEL_WORDS and word not in out:
                out.append(word)
    return out


def sources_for(answers: OnboardingAnswers, has_mailbox: bool) -> list[str]:
    sources = list(BOARDS)
    if not answers.remote_only:
        sources += LOCAL_BOARDS
    sources += [p for p in PLATFORMS if getattr(answers.companies, p)]
    if has_mailbox:
        sources.append("alerts")
    return sources


def years_of_experience(cv: MasterCVData, today: date) -> float:
    starts = [s for e in cv.experience if (s := e.start)]
    if not starts:
        return 0.0
    y, m = map(int, min(starts).split("-"))
    return max(0.0, (today.year - y) + (today.month - m) / 12)


def suggested_levels(years: float) -> list[Level]:
    if years < 2:
        return ["junior"]
    if years < 5:
        return ["junior", "mid"]
    if years < 9:
        return ["mid", "senior"]
    return ["senior", "lead"]


def suggest(cv: MasterCVData | None, today: date) -> OnboardingSuggestion:
    """Answers to start the wizard from: the current search preferences if they name titles,
    else the CV's latest job titles and a level from its years of experience."""
    prefs = load_prefs()
    if prefs.target_titles or cv is None:
        titles, levels = list(prefs.target_titles), [lv for lv in LEVELS if lv in prefs.levels]
    else:
        titles = list(dict.fromkeys(e.title.strip() for e in cv.experience[:3] if e.title.strip()))
        levels = suggested_levels(years_of_experience(cv, today))
    return OnboardingSuggestion(
        titles=titles[:10], levels=levels, remote_only=prefs.remote_only, onsite_locations=prefs.onsite_locations
    )


def has_mailbox() -> bool:
    s = get_settings()
    return bool(s.alerts_imap_host and s.alerts_imap_user and s.alerts_imap_password)


def to_patch(answers: OnboardingAnswers) -> SettingsPatch:
    """What the answers save: search preferences (on top of the current ones), search terms,
    title keywords, the schedule's sources and, if any were given, the companies to watch."""
    base = load_prefs()
    search = base.model_copy(update={
        "target_titles": answers.titles,
        "levels": answers.levels,
        "remote_only": answers.remote_only,
        "onsite_locations": answers.onsite_locations,
        "threshold": base.threshold or DEFAULT_THRESHOLD,
    })
    patch: dict = {
        "search": SearchPrefs.model_validate(search.model_dump()),
        "ingestion": {
            "search_terms": [t.lower() for t in answers.titles],
            "title_keywords": title_keywords(answers.titles),
        },
        "schedule": {"sources": sources_for(answers, has_mailbox())},
    }
    if any(getattr(answers.companies, p) for p in PLATFORMS):
        patch["companies"] = answers.companies
    return SettingsPatch.model_validate(patch)
