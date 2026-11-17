"""The remote classifier, on location strings seen on the real boards."""

import pytest

from app.ingest.remote import classify
from app.models import RemoteScope as S


@pytest.mark.parametrize(
    ("location", "scope", "eligible"),
    [
        # eligible
        ("Anywhere in the World", S.worldwide, True),
        ("Worldwide", S.worldwide, True),
        ("REMOTE (worldwide, any timezone)", S.worldwide, True),
        ("EMEA Only", S.region, True),
        ("Remote - Africa", S.region, True),
        ("Remote, Kenya", S.country, True),
        ("Nairobi, Kenya (Remote)", S.country, True),
        ("Time zone: CET (+/- 3 hours)", S.region, True),
        ("UTC+0 to UTC+4", S.region, True),
        ("EAT", S.region, True),
        # not eligible
        ("USA Only", S.country, False),
        ("REMOTE (US)", S.country, False),
        ("Any State", S.country, False),
        ("Austin, TX", S.country, False),
        ("USA, Canada, USA timezones", S.country, False),
        ("Remote, Canada; Remote, United States", S.country, False),
        ("Remote (within Germany)", S.country, False),
        ("Anywhere in the United States", S.country, False),
        ("LATAM, Europe, USA, Canada, APAC", S.region, False),
        ("Europe, LATAM, APAC, the U.S., Canada", S.region, False),
        ("Remote - South Africa", S.country, False),  # a country, not "Africa"
        ("Latin America", S.region, False),
        ("PST", S.region, False),
        ("UTC-8 to UTC-5", S.region, False),
        # unclear: kept
        ("Remote", S.unknown, None),
        (None, S.unknown, None),
        ("Remote job", S.unknown, None),
    ],
)
def test_location(location, scope, eligible) -> None:
    r = classify(location, remote=True)
    assert (r.scope, r.eligible) == (scope, eligible), r.why


def test_on_site() -> None:
    assert classify("Nairobi, Kenya", remote=False).eligible is True
    assert classify("Hybrid - Nairobi").scope == S.onsite
    r = classify("Utrecht, The Netherlands | HYBRID")
    assert (r.scope, r.eligible) == (S.onsite, False) and r.why.startswith("hybrid outside Kenya")
    assert classify("Onsite").eligible is None  # no place given
    assert classify("Onsite", title="Engineer (London, UK)").eligible is False


def test_reasons_read_well() -> None:
    assert classify("USA, Canada, USA timezones").why == "remote only from US, Canada"
    assert classify("Time zone: CET (+/- 3 hours)").why == "timezones UTC-2 to UTC+4"
    assert classify("PST").why == "timezones UTC-10 to UTC-6, not UTC+3"


def test_the_title_beats_a_board_region() -> None:
    r = classify("Anywhere in the World", title="Backend Engineer (Remote @ Colombia)")
    assert (r.scope, r.eligible, r.why) == (S.country, False, "the title says Colombia")
    r = classify("Remote", title="Sales Engineer (EMEA)")
    assert (r.eligible, r.why) == (True, "the title says EMEA")
    assert classify("Remote", title="Engineering Manager - UK").eligible is False
    assert classify("Remote", title="Senior Software Engineer").eligible is None  # no place in it


def test_the_description_decides_when_the_location_says_nothing() -> None:
    assert classify("Remote", "<p>You must be based in the US.</p>").eligible is False
    assert classify("Remote", "Candidates must reside in the United Kingdom").eligible is False
    assert classify("Remote", "Must be legally authorized to work in the United States").eligible is False
    assert classify("Remote", "A valid EU work permit is required.").eligible is False
    assert classify("Remote", "We welcome applicants based in Kenya").eligible is True
    assert classify("Remote", "Work from anywhere, async first").scope == S.worldwide
    # "us" the word is not the US
    assert classify("Remote", "Join us and help us build").eligible is None


def test_worldwide_contradicted_by_the_posting_is_kept_as_unknown() -> None:
    r = classify("Worldwide", "Note: US-only. Must be located in the US.")
    assert (r.scope, r.eligible) == (S.unknown, None)
    assert r.why.startswith('listed as worldwide, but the posting says "US-only"')
