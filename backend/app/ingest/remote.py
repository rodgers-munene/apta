"""Who can take a job, from where: the remote scope and whether someone in Kenya can apply.

Rules, in order, on the posting's location text (and the description when the location
says nothing useful):
- on-site / hybrid: eligible only if it is in Kenya;
- Kenya, Africa, EMEA, East Africa: eligible;
- anywhere / everywhere / worldwide / global: eligible (unless "anywhere in <country>");
- a timezone range (UTC+0 to UTC+4, "CET +/- 3 hours"): eligible if it covers UTC+3;
- named countries or other regions (US, Canada, Europe, LATAM...): not eligible;
- "US only", "must reside in the US", "authorized to work in the United States", "EU work
  permit": not eligible;
- anything else: `unknown`, and kept.

`eligible` is True, False or None (unclear). Text matching is deliberately simple; the
reasons are stored with the job so a wrong call is easy to spot.
"""

import html
import re
from dataclasses import dataclass

from app.models.job import RemoteScope

HOME_OFFSET = 3  # EAT, UTC+3

KENYA = ("kenya", "nairobi", "mombasa", "kisumu", "nakuru", "eldoret", "thika")
ELIGIBLE_REGIONS = ("east africa", "sub-saharan africa", "africa", "emea")
WORLDWIDE = (
    "anywhere", "everywhere", "worldwide", "world wide", "global", "globally", "any location", "any country",
    "all countries", "any timezone", "any time zone", "all timezones", "international",
)
OTHER_REGIONS = (
    "european union", "europe", "eu", "eea", "latam", "latin america", "south america", "north america",
    "americas", "apac", "asia pacific", "asia", "oceania", "nordics", "dach", "cee", "benelux", "mena",
    "middle east", "gulf", "scandinavia", "baltics", "balkans",
)
COUNTRIES = (
    "united states", "usa", "u.s.a", "canada", "mexico", "brazil", "argentina", "colombia", "chile",
    "peru", "uruguay", "costa rica", "united kingdom", "uk", "england", "scotland", "wales", "ireland",
    "germany", "france", "spain", "portugal", "italy", "netherlands", "the netherlands", "belgium",
    "luxembourg", "switzerland", "austria", "poland", "czech republic", "czechia", "slovakia", "romania",
    "bulgaria", "hungary", "greece", "sweden", "norway", "denmark", "finland", "iceland", "estonia", "latvia",
    "lithuania", "ukraine", "belarus", "serbia", "croatia", "slovenia", "bosnia", "albania", "moldova",
    "turkey", "türkiye", "cyprus", "malta", "israel", "georgia", "armenia", "india", "pakistan",
    "bangladesh", "sri lanka", "nepal", "philippines", "indonesia", "vietnam", "thailand", "malaysia",
    "singapore", "japan", "south korea", "korea", "china", "hong kong", "taiwan", "australia",
    "new zealand", "saudi arabia", "uae", "united arab emirates", "dubai", "qatar", "bahrain", "kuwait",
    "oman", "jordan", "egypt", "nigeria", "south africa", "ghana", "morocco", "tunisia", "rwanda",
    "uganda", "tanzania", "ethiopia",
)
# Case-sensitive: "US" as a country, not the word "us".
_US = re.compile(r"(?<![A-Za-z])(US|U\.S\.?|USA|U\.S\.A\.?)(?![A-Za-z])")
_US_STATES = (
    "AL AK AZ AR CA CO CT DE FL GA HI ID IL IN IA KS KY LA ME MD MA MI MN MS MO MT NE NV NH NJ NM NY NC ND "
    "OH OK OR PA RI SC SD TN TX UT VT VA WA WV WI WY DC"
).split()
_STATE_ABBR = re.compile(r",\s*(" + "|".join(_US_STATES) + r")\b")
_US_PHRASES = ("any state", "us states", "u.s. states", "us-based", "us based", "united states")
_ONSITE = re.compile(r"\b(on[- ]?site|in[- ]office|in the office|hybrid|office[- ]based)\b", re.I)

_TZ_NAMES = {"eat": 3, "cet": 1, "cest": 2, "eet": 2, "eest": 3, "wet": 0, "bst": 1, "gmt": 0, "utc": 0,
             "est": -5, "edt": -4, "et": -5, "cst": -6, "pst": -8, "pt": -8, "mst": -7, "sast": 2, "wat": 1}
_TZ = re.compile(
    r"\b(utc|gmt|eat|cet|cest|eet|eest|wet|bst|sast|wat|est|edt|pst|mst)\s*(?:([+\-−–])\s*(\d{1,2})(?::?\d\d)?)?"
    r"(?!\w)",
    re.I,
)
_TOLERANCE = re.compile(r"(?:\+/-|±|\+-|plus or minus)\s*(\d{1,2})\s*(?:h|hours?)", re.I)

# Description phrases that settle it when the location says only "Remote".
_DESC_WORLDWIDE = re.compile(
    r"\b(work from anywhere|anywhere in the world|from anywhere in the world|fully remote,? worldwide|"
    r"location:\s*(worldwide|anywhere)|open to candidates (globally|worldwide|anywhere))\b",
    re.I,
)
_DESC_KENYA = re.compile(r"\b(based in|located in|from|within)\s+(kenya|africa|east africa|emea)\b", re.I)
_DESC_RESTRICTED = re.compile(
    r"\b((US|USA|U\.S\.|United States|Canada|UK|EU|Europe)[- ]only|"
    r"(must|should|need to) (be )?(currently )?(based|located|residing|reside|live|living) (in|within) (the )?"
    r"(US|USA|U\.S\.|United States|Canada|UK|United Kingdom|EU|Europe|European Union|North America|LATAM)\b|"
    r"(legally )?(authori[sz]ed|eligible) to work in (the )?(US|USA|U\.S\.|United States|Canada|UK|EU)|"
    r"(a valid )?(US|UK|EU|EEA|Canadian) (work permit|work authori[sz]ation|citizenship)( (is )?required)?)",
    re.I,
)


@dataclass(frozen=True)
class Remote:
    scope: RemoteScope
    eligible: bool | None
    why: str


def _norm(text: str | None) -> str:
    text = html.unescape(text or "")
    return " ".join(re.sub(r"<[^>]+>", " ", text).split())


def _words(text: str, terms) -> list[str]:
    low = text.lower()
    return [t for t in terms if re.search(r"(?<![a-z])" + re.escape(t) + r"(?![a-z])", low)]


_US_NAMES = {"united states", "usa", "u.s.a"}
_SHORT = {"uk": "UK", "uae": "UAE", "eu": "EU", "eea": "EEA", "emea": "EMEA", "latam": "LATAM", "apac": "APAC",
          "dach": "DACH", "cee": "CEE", "mena": "MENA"}


def _display(name: str) -> str:
    return "US" if name in _US_NAMES or name == "US" else _SHORT.get(name, name.title())


def _countries(text: str) -> list[str]:
    """Countries named in `text` (US spellings, states and "any state" all count as "US")."""
    found = _words(text, COUNTRIES)
    if _US.search(text) or _STATE_ABBR.search(text) or _words(text, _US_PHRASES):
        found.append("US")
    # "south africa" also contains "africa": the caller strips countries before looking for regions.
    return list(dict.fromkeys(found))


def _strip(text: str, terms) -> str:
    low = text.lower()
    for t in sorted(terms, key=len, reverse=True):
        low = re.sub(r"(?<![a-z])" + re.escape(t.lower()) + r"(?![a-z])", " ", low)
    return low


def _offsets(text: str) -> tuple[int, int] | None:
    found = []
    for m in _TZ.finditer(text):
        base = _TZ_NAMES[m.group(1).lower()]
        if m.group(3):
            sign = -1 if m.group(2) in "-−–" else 1
            base += sign * int(m.group(3))
        found.append(base)
    if not found:
        return None
    if len(found) >= 2:
        return min(found), max(found)
    tol = _TOLERANCE.search(text)
    spread = int(tol.group(1)) if tol else 2  # a bare "CET" means working hours near CET
    return found[0] - spread, found[0] + spread


def _title_places(title: str) -> tuple[list[str], list[str]]:
    """Places a title names ("Engineer (Remote @ Colombia)", "Sales Engineer, UK", "... EMEA"):
    (eligible ones, others)."""
    countries = _countries(title)
    rest = _strip(title, [c for c in countries if c != "US"] + ["US", "U.S.", "USA"])
    ok = _words(title, KENYA) + _words(rest, ELIGIBLE_REGIONS)
    return ok, [_display(n) for n in countries + _words(rest, OTHER_REGIONS)]


def classify(
    location: str | None, description: str | None = None, remote: bool | None = None, title: str | None = None
) -> Remote:
    """Scope and eligibility for someone in Kenya (UTC+3). `remote` is the source's own flag."""
    loc = _norm(location)
    low = loc.lower()
    title_ok, title_other = _title_places(_norm(title))

    if _ONSITE.search(loc) or remote is False:
        kenya = _words(loc, KENYA)
        mode = "hybrid" if "hybrid" in low else "on-site"
        if kenya:
            return Remote(RemoteScope.onsite, True, f"{mode} in {kenya[0].title()}")
        if loc and not re.fullmatch(r"(on[- ]?site|hybrid|remote|in[- ]office)", low):
            return Remote(RemoteScope.onsite, False, f"{mode} outside Kenya ({loc[:80]})")
        if title_other and not title_ok:
            return Remote(RemoteScope.onsite, False, f"{mode} in {', '.join(title_other[:3])} (from the title)")
        return Remote(RemoteScope.onsite, None, f"{mode}, location not given")

    kenya = _words(loc, KENYA)
    if kenya:
        return Remote(RemoteScope.country, True, f"remote from {kenya[0].title()}")

    # A place in the title is more specific than a board's region field ("Anywhere in the World").
    if title_ok:
        return Remote(RemoteScope.region, True, f"the title says {_display(title_ok[0])}")
    if title_other:
        return Remote(RemoteScope.country, False, f"the title says {', '.join(title_other[:3])}")

    countries = _countries(loc)
    rest = _strip(loc, [c for c in countries if c != "US"] + ["US", "U.S.", "USA"])
    regions_ok = _words(rest, ELIGIBLE_REGIONS)
    if regions_ok:
        return Remote(RemoteScope.region, True, f"remote within {_display(regions_ok[0])}")

    worldwide = _words(loc, WORLDWIDE)
    anywhere_in = re.search(r"\banywhere (in|within|from) (the )?(?!world)\w", low)
    if worldwide and not (countries and anywhere_in):
        if m := _DESC_RESTRICTED.search(_norm(description)):
            # Kept for a human to check: the board says worldwide, the posting disagrees.
            return Remote(RemoteScope.unknown, None, f'listed as {worldwide[0]}, but the posting says "{m.group(0)}"')
        return Remote(RemoteScope.worldwide, True, f"remote, {worldwide[0]}")

    span = _offsets(loc)
    if span and not countries:
        lo, hi = span
        ok = lo <= HOME_OFFSET <= hi
        return Remote(RemoteScope.region, ok, f"timezones UTC{lo:+d} to UTC{hi:+d}" + ("" if ok else ", not UTC+3"))

    other = _words(rest, OTHER_REGIONS)
    if countries or other:
        names = list(dict.fromkeys(_display(n) for n in countries + other))
        scope = RemoteScope.region if other else RemoteScope.country
        return Remote(scope, False, "remote only from " + ", ".join(names[:5]))

    # The location says nothing useful ("Remote", a city, nothing): try the description.
    desc = _norm(description)
    if desc:
        if m := _DESC_RESTRICTED.search(desc):
            return Remote(RemoteScope.country, False, f'the posting says "{m.group(0)}"')
        if m := _DESC_KENYA.search(desc):
            return Remote(RemoteScope.region, True, f'the posting says "{m.group(0)}"')
        if m := _DESC_WORLDWIDE.search(desc):
            return Remote(RemoteScope.worldwide, True, f'the posting says "{m.group(0)}"')
    return Remote(RemoteScope.unknown, None, "remote, but it doesn't say from where" if remote or "remote" in low
                  else "location unclear")
