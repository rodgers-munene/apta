"""Job alert emails: parsers on scrubbed fixtures, the IMAP reader on a fake server, the `alerts` source.

Fixtures in tests/fixtures/ingest/alerts/ are built from real alerts with the recipient,
account tokens and tracking ids replaced. No network and no real mailbox.
"""

import email
import imaplib
from contextlib import asynccontextmanager
from datetime import date, datetime, timedelta, timezone
from email import policy
from email.message import EmailMessage
from pathlib import Path

import httpx
import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.ingest import runner
from app.ingest.alerts import parsers as parsers_mod
from app.ingest.alerts.mailbox import Mail, Mailbox, MailboxError, imap_date, message_id
from app.ingest.alerts.page import description_from_page
from app.ingest.alerts.parsers import parser_for
from app.ingest.alerts.parsers.common import posted_from_age
from app.ingest.alerts.parsers.google import posted as google_posted
from app.ingest.alerts.parsers.myjobmag import split_title as myjobmag_split
from app.ingest.alerts.parsers.wellfound import place as wellfound_place
from app.ingest.alerts.source import AlertsNotConfigured, AlertsSource
from app.ingest.base import RawPosting
from app.models import AlertEmail, Job, RemoteScope

FIXTURES = Path(__file__).parent / "fixtures" / "ingest" / "alerts"


def load(name: str) -> EmailMessage:
    return email.message_from_bytes((FIXTURES / name).read_bytes(), policy=policy.default)


def received(msg: EmailMessage) -> datetime:
    return email.utils.parsedate_to_datetime(str(msg["Date"]))


# --- Glassdoor ---------------------------------------------------------------------------


def test_glassdoor_alert_yields_each_job_card() -> None:
    msg = load("glassdoor.eml")
    parser = parser_for(msg)
    assert parser is not None and parser.board == "glassdoor" and parser.fetch_description is False
    items = parser.parse(msg, received(msg))
    assert [(i.company, i.title) for i in items] == [
        ("Neotlix.Space", "Full-Stack Software Engineer"),  # no rating
        ("SDVI", "Backend Software Engineer, Early Career"),
        ("Idera, Inc.", "C# Integration Developer"),
        ("Blackbaud", "Software Engineer, Agents for Good"),
        ("Teravision Technologies", "Senior Frontend Developer (React)"),
        ("Viva", "Full-Stack .NET Developer"),
        ("ZZ Example Ltd", "Backend Developer (Python)"),  # made up, on-site in Nairobi
    ]
    first = items[0]
    # The link is rebuilt without the tracking and account ids.
    assert first.url == "https://www.glassdoor.com/job-listing/j?jl=1010323109301"
    assert first.external_id == "1010323109301" and first.source == "glassdoor"
    assert first.meta["salary"] == "$50 - $100 (Employer est.)" and first.meta["easy_apply"] is True
    assert first.meta["needs_description"] is True
    assert first.posted_at == received(msg) - timedelta(days=6)
    assert items[5].posted_at == received(msg)  # "Just posted"
    # "Remote" in a "Remote, US" alert is US-remote; a city is on-site.
    assert (first.location, first.remote) == ("Remote, US", True)
    assert (items[1].location, items[1].remote) == ("Sunnyvale, CA", False)
    assert "Neotlix.Space" in first.description and "paste the description" in first.description

    # The other subject Glassdoor uses ("New jobs in X. Apply Now.") gives the place too.
    del msg["Subject"]
    msg["Subject"] = "New jobs in Remote, Canada. Apply Now."
    assert parser.parse(msg, received(msg))[0].location == "Remote, Canada"


def test_glassdoor_jobs_are_stored_under_glassdoor_and_judged_for_kenya() -> None:
    msg = load("glassdoor.eml")
    items = parser_for(msg).parse(msg, received(msg))
    us = runner.to_job_values(items[0], "alerts")
    assert us["source"] == "glassdoor" and us["ingest_meta"]["via"] == "alerts"
    assert us["ingest_meta"]["remote_eligible"] is False and us["ingest_meta"]["remote_why"] == "remote only from US"
    assert runner.to_job_values(items[1], "alerts")["ingest_meta"]["remote_why"] == "on-site outside Kenya (Sunnyvale, CA)"
    nairobi = runner.to_job_values(items[6], "alerts")
    assert (nairobi["remote_scope"], nairobi["ingest_meta"]["remote_why"]) == (RemoteScope.onsite, "on-site in Nairobi")
    assert nairobi["ingest_meta"]["needs_description"] is True


# --- Wellfound ---------------------------------------------------------------------------


def test_wellfound_alert_yields_each_job_from_the_plain_text() -> None:
    msg = load("wellfound.eml")
    parser = parser_for(msg)
    assert parser is not None and parser.board == "wellfound" and parser.fetch_description is False
    items = parser.parse(msg, received(msg))
    assert [(i.company, i.title) for i in items] == [
        ("drytis.com", "AI Computer Science Engineer"),
        ("drytis", "AI Computer Science Engineer"),
        ("Vagmine Tech IT Pty", "MID-LEVEL SOLUTION ARCHITECT"),
    ]
    first = items[0]
    # The opaque tracking redirect is replaced by the job's own page.
    assert first.url == "https://wellfound.com/jobs/5105654-ai-computer-science-engineer"
    assert first.external_id == "5105654" and first.source == "wellfound"
    assert first.meta == {"needs_description": True, "company_size": "11-50 Employees",
                          "employment_type": "Full-time", "experience": "1 years of exp"}
    assert (first.location, first.remote, first.posted_at) == ("Remote, Everywhere", True, None)
    assert "Wellfound's take: Drytis offers" in first.description and "paste the description" in first.description
    assert items[1].location == "Remote, Israel, Africa, Egypt, Phillipine"
    assert items[1].meta["employment_type"] == "Contract"
    # "Onsite or remote, Johannesburg, Remote (Everywhere)": remote from anywhere, office kept aside.
    assert (items[2].location, items[2].remote, items[2].meta["office"]) == ("Remote, Everywhere", True, "Johannesburg")
    assert "Wellfound's take" not in items[2].description


def test_wellfound_jobs_are_judged_for_kenya() -> None:
    msg = load("wellfound.eml")
    items = parser_for(msg).parse(msg, received(msg))
    why = [runner.to_job_values(i, "alerts")["ingest_meta"] for i in items]
    assert [(w["remote_eligible"], w["remote_why"]) for w in why] == [
        (True, "remote, everywhere"),
        (True, "remote within Africa"),
        (True, "remote, everywhere"),
    ]
    assert all(w["needs_description"] for w in why)


@pytest.mark.parametrize("field, expected", [
    ("Remote only, Everywhere", ("Remote, Everywhere", True, None)),
    ("Remote only", ("Remote", True, None)),
    ("Onsite or remote, Johannesburg, Remote (Everywhere)", ("Remote, Everywhere", True, "Johannesburg")),
    ("Onsite or remote, Nairobi", ("Remote", True, "Nairobi")),
    ("Onsite only, Nairobi", ("On-site, Nairobi", False, "Nairobi")),
    ("Hybrid, Berlin", ("Hybrid, Berlin", False, "Berlin")),
    ("Nairobi", ("Nairobi", None, None)),
])
def test_wellfound_location_field(field, expected) -> None:
    assert wellfound_place(field) == expected


def test_wellfound_emails_without_job_links_yield_nothing() -> None:
    msg = EmailMessage()
    msg["From"] = "Wellfound <team@hi.wellfound.com>"
    msg.set_content("Hi! Alex viewed your profile.\n\nLearn More <https://wellfound.com/profile>")
    assert parser_for(msg).parse(msg, datetime.now(timezone.utc)) == []


# --- Google Jobs -------------------------------------------------------------------------


def test_google_alert_yields_each_job_card() -> None:
    msg = load("google.eml")
    parser = parser_for(msg)
    assert parser is not None and parser.board == "google" and parser.fetch_description is False
    got = received(msg)
    items = parser.parse(msg, got)
    assert [(i.company, i.title) for i in items] == [
        ("Career.zycto", "IT Trainer – Computer School Specialist"),
        ("ZZ Example Ltd", "Backend Developer (Python)"),  # made up: remote, "3 days ago", long via line
    ]
    first, fake = items
    # The job id comes out of the compressed redirect; the link opens it on Google Jobs.
    assert first.external_id == "Oms3-OtwKF_VTw2kAAAAAA==" and first.source == "google"
    assert first.url.startswith("https://www.google.com/search?q=IT+Trainer") and first.url.endswith(
        "&ibp=htl;jobs#htivrt=jobs&htidocid=Oms3-OtwKF_VTw2kAAAAAA%3D%3D")
    assert first.meta == {"needs_description": True, "alert": "tech jobs in Meru", "via": "Career.zycto",
                          "employment_type": "Full-time"}
    assert (first.location, first.remote) == ("Kenya", False)  # no "Work from home" chip: on-site
    assert first.posted_at.date() == date(2026, 11, 30)
    assert "Found by Google on Career.zycto" in first.description and "paste the description" in first.description
    assert (fake.location, fake.remote, fake.meta["chips"]) == ("Nairobi, Kenya", True, ["Work from home"])
    assert fake.meta["via"] == "ZZ Jobs Board · zzjobs.example" and fake.posted_at == got - timedelta(days=3)


def test_google_jobs_are_judged_for_kenya() -> None:
    msg = load("google.eml")
    first, fake = parser_for(msg).parse(msg, received(msg))
    onsite = runner.to_job_values(first, "alerts")
    assert (onsite["remote_scope"], onsite["ingest_meta"]["remote_why"]) == (RemoteScope.onsite, "on-site in Kenya")
    assert runner.to_job_values(fake, "alerts")["ingest_meta"]["remote_eligible"] is True


def test_google_posted_chip() -> None:
    got = datetime(2027, 1, 2, 8, tzinfo=timezone.utc)
    assert google_posted("30 Dec", got).date() == date(2026, 12, 30)  # last year, across new year
    assert google_posted("2 Jan", got).date() == date(2027, 1, 2)
    assert google_posted("5 hours ago", got) == got - timedelta(hours=5)
    assert google_posted("soon", got) is None and google_posted(None, got) is None


def test_other_google_emails_yield_nothing() -> None:
    msg = EmailMessage()
    msg["From"] = "Google <no-reply@accounts.google.com>"
    msg.set_content("<p>Security alert</p><a href='https://notifications.googleapis.com/email/redirect?t=x'>Check</a>",
                    subtype="html")
    assert parser_for(msg).parse(msg, datetime.now(timezone.utc)) == []


# --- MyJobMag ----------------------------------------------------------------------------


def test_myjobmag_alert_yields_each_job_once_from_the_plain_text() -> None:
    msg = load("myjobmag.eml")
    parser = parser_for(msg)
    assert parser is not None and parser.board == "myjobmag" and parser.fetch_description is True
    items = parser.parse(msg, received(msg))
    # Company lists ("Vacancies at X (2 positions)"), a line with no company and a job
    # listed again in a later section are left out.
    assert [(i.company, i.title) for i in items] == [
        ("Elite Interactive LTD", "IT Solutions Partnership Opportunity"),
        ("NTT Ltd", "Networking Service Delivery Field Support Engineer (L3)"),
        ("Powervision Consultancy", "Digital Marketing & IT Officer Intern"),
        ("Cigna", "Scrum Master Senior Supervisor"),
        ("Jambojet", "Information Systems Officer"),
        ("Achyutam", "Head of Marketing & Branding"),
        ("Wilder Institute", "Conservation Program Manager"),
        ("Afrilux Foods Ltd", "HR and Admin"),
        ("Mission for Essential Drugs and Supplies (MEDS)", "Client Relations Officer"),
        ("Solvo Global", "Technical Support Specialist – Payroll & HR Systems"),
        ("ZZ Example Ltd", "Junior Backend Developer (Python)"),  # made up
    ]
    first = items[0]
    # The tracking query is dropped: the posting page itself, which robots.txt allows.
    assert first.url == "https://www.myjobmag.co.ke/job/it-solutions-partnership-opportunity-elite-interactive-ltd"
    assert first.external_id == "it-solutions-partnership-opportunity-elite-interactive-ltd"
    assert (first.source, first.location, first.remote, first.posted_at) == ("myjobmag", "Kenya", False, None)
    assert first.meta == {"needs_description": True, "section": "Picked for you"}
    assert items[5].meta["section"] == "Today's top jobs"
    assert "paste the description" in first.description


def test_myjobmag_jobs_are_on_site_in_kenya() -> None:
    msg = load("myjobmag.eml")
    job = runner.to_job_values(parser_for(msg).parse(msg, received(msg))[-1], "alerts")
    assert job["source"] == "myjobmag" and job["ingest_meta"]["via"] == "alerts"
    assert (job["remote_scope"], job["ingest_meta"]["remote_eligible"]) == (RemoteScope.onsite, True)
    assert job["ingest_meta"]["remote_why"] == "on-site in Kenya"


@pytest.mark.parametrize("line, slug, expected", [
    ("Information Systems Officer at Jambojet", "information-systems-officer-jambojet",
     ("Information Systems Officer", "Jambojet")),
    # " at " in the title: the URL slug ends with the company.
    ("Analyst at Large at Absa Bank Limited", "analyst-at-large-absa-bank-limited-2",
     ("Analyst at Large", "Absa Bank Limited")),
    ("Head of Marketing & Branding at Achyutam", "head-of-marketing-and-branding-achyutam",
     ("Head of Marketing & Branding", "Achyutam")),
    # The slug spells the company differently: the last " at " wins.
    ("Analyst at Sheer Logic", "analyst-sheer-logistics", ("Analyst", "Sheer Logic")),
    ("Sub-County Coordinator", "sub-county-coordinator", None),
])
def test_myjobmag_title_and_company(line, slug, expected) -> None:
    assert myjobmag_split(line, slug) == expected


def test_myjobmag_newsletters_yield_nothing() -> None:
    msg = EmailMessage()
    msg["From"] = "MyJobMag <no_reply@myjobmag.co.ke>"
    msg.set_content("4 Things You Should Do To Get A Job Fast\n\nRead more: https://www.myjobmag.co.ke/blog/4-things")
    assert parser_for(msg).parse(msg, datetime.now(timezone.utc)) == []


def test_a_forwarded_alert_is_matched_by_the_original_sender() -> None:
    original = load("glassdoor.eml")
    fwd = EmailMessage()
    fwd["From"] = "Me <someone@example.com>"
    fwd["Subject"] = "Fwd: " + str(original["Subject"])
    fwd["Date"] = original["Date"]
    html = original.get_body(("html",)).get_content()
    fwd.set_content(
        "<div>---------- Forwarded message ---------<br>From: <b>Glassdoor Jobs</b> &lt;noreply@glassdoor.com&gt;"
        "<br>Subject: jobs</div>" + html,
        subtype="html",
    )
    assert parser_for(fwd).board == "glassdoor"
    other = EmailMessage()
    other["From"] = "news@example.com"
    other.set_content("<p>Hello</p>", subtype="html")
    assert parser_for(other) is None


def test_posted_from_age() -> None:
    at = datetime(2026, 11, 18, 6, tzinfo=timezone.utc)
    assert posted_from_age("4d", at) == at - timedelta(days=4)
    assert posted_from_age("30d+", at) == at - timedelta(days=30)
    assert posted_from_age("12h", at) == at - timedelta(hours=12)
    assert posted_from_age("Just posted", at) == at
    assert posted_from_age("Easy Apply", at) is None and posted_from_age(None, at) is None


def test_description_from_json_ld() -> None:
    page = """<html><head>
    <script type="application/ld+json">{"@type": "Organization", "name": "X"}</script>
    <script type="application/ld+json">{"@context": "https://schema.org", "@graph": [
      {"@type": "WebPage"}, {"@type": "JobPosting", "title": "Dev", "description": "&lt;p&gt;Build things&lt;/p&gt;"}]}
    </script></head><body>layout we never read</body></html>"""
    assert description_from_page(page) == "<p>Build things</p>"
    assert description_from_page("<html><body>no data</body></html>") is None
    assert description_from_page('<script type="application/ld+json">{broken</script>') is None


# --- IMAP reader ---------------------------------------------------------------------------


class FakeIMAP:
    """Just enough of imaplib.IMAP4 for Mailbox: a label holding the given raw messages."""

    def __init__(self, messages: dict[str, bytes], password: str = "right") -> None:
        self.messages, self.password = messages, password
        self.calls: list[tuple] = []

    def login(self, user, password):
        self.calls.append(("login", user))
        if password != self.password:
            raise imaplib.IMAP4.error(b"[AUTHENTICATIONFAILED] Invalid credentials (Failure)")
        return "OK", [b"ok"]

    def select(self, mailbox, readonly=False):
        self.calls.append(("select", mailbox, readonly))
        return ("OK", [str(len(self.messages)).encode()]) if mailbox == '"apta-alerts"' else ("NO", [b"no such label"])

    def uid(self, command, *args):
        self.calls.append(("uid", command, *args))
        if command == "SEARCH":
            return "OK", [" ".join(self.messages).encode()]
        uids, what = args
        assert "PEEK" in what  # never marks anything as read
        data = []
        for u in uids.split(","):
            raw = self.messages[u]
            body = raw.split(b"\r\n\r\n", 1)[0] + b"\r\n\r\n" if "HEADER.FIELDS" in what else raw
            data += [(f"{u} (UID {u} BODY[] {{{len(body)}}}".encode(), body), b")"]
        return "OK", data

    def logout(self):
        self.calls.append(("logout",))
        return "BYE", [b""]


def raw_email(mid: str, sender: str = "noreply@glassdoor.com", fixture: str = "glassdoor.eml") -> bytes:
    msg = load(fixture)
    del msg["Message-ID"], msg["From"]
    msg["Message-ID"], msg["From"] = mid, sender
    return msg.as_bytes(policy=policy.SMTP)


def test_mailbox_reads_only_unknown_messages_read_only() -> None:
    fake = FakeIMAP({"7": raw_email("<a@x>"), "9": raw_email("<b@x>")})
    box = Mailbox("imap.example.com", "alerts@example.com", "right", "apta-alerts", connect=lambda h, p: fake)
    mails = box.read(date(2026, 11, 4), known={"<a@x>"})
    assert [(m.uid, m.message_id) for m in mails] == [("9", "<b@x>")]
    assert ("select", '"apta-alerts"', True) in fake.calls
    assert ("uid", "SEARCH", None, "SINCE", "04-Nov-2026") in fake.calls
    assert [c for c in fake.calls if c[:2] == ("uid", "FETCH") and "BODY.PEEK[]" in c[3]] == [
        ("uid", "FETCH", "9", "(BODY.PEEK[])")
    ]
    assert fake.calls[-1] == ("logout",)


def test_mailbox_errors_name_the_problem_not_the_password() -> None:
    fake = FakeIMAP({}, password="right")
    box = Mailbox("h", "u", "wrong-secret", "apta-alerts", connect=lambda h, p: fake)
    with pytest.raises(MailboxError) as e:
        box.read(date(2026, 11, 4), set())
    assert "login failed" in str(e.value) and "wrong-secret" not in str(e.value)
    with pytest.raises(MailboxError, match="opening label 'missing'"):
        Mailbox("h", "u", "right", "missing", connect=lambda h, p: FakeIMAP({})).read(date(2026, 11, 4), set())


def test_imap_date_and_message_id_fallback() -> None:
    assert imap_date(date(2026, 1, 5)) == "05-Jan-2026"
    msg = EmailMessage()
    msg["From"], msg["Date"] = "a@b.c", "Tue, 17 Nov 2026 18:33:58 +0000"
    assert message_id(msg).startswith("sha256:") and message_id(msg) == message_id(msg)


# --- the `alerts` source through the runner ------------------------------------------------


class FakeMailbox:
    """Hands out fixture emails as if they had just arrived; honours `known` like the real one."""

    def __init__(self, raws: dict[str, bytes]) -> None:
        self.raws = raws
        self.known_seen: list[set[str]] = []

    def read(self, since: date, known) -> list[Mail]:
        self.known_seen.append(set(known))
        out = []
        for uid, raw in self.raws.items():
            msg = email.message_from_bytes(raw, policy=policy.default)
            if message_id(msg) in known:
                continue
            # Arrived just now, so the cards' ages stay inside INGEST_MAX_AGE_DAYS.
            out.append(Mail(uid, message_id(msg), datetime.now(timezone.utc), msg))
        return out


@pytest.fixture
def factory(session: AsyncSession):
    @asynccontextmanager
    async def same_session():
        yield session

    return same_session


async def test_alerts_run_queues_kenya_jobs_once_and_remembers_the_emails(session, factory) -> None:
    box = FakeMailbox({"1": raw_email("<one@x>"), "2": raw_email("<two@x>"), "3": raw_email("<n@x>", "news@example.com")})

    dry = (await runner.run(factory, [AlertsSource(box)], trigger="cli", dry_run=True))[0]
    assert dry.count("new") == 1  # the second email repeats the first's jobs
    assert (await session.scalars(select(AlertEmail))).all() == []  # dry runs remember nothing

    rep = (await runner.run(factory, [AlertsSource(box)], trigger="cli"))[0]
    assert rep.fetched == 14 and rep.count("new") == 1 and rep.count("duplicate") == 1
    assert rep.count("filtered") == 12  # US-remote and US on-site
    job = (await session.scalars(select(Job).where(Job.source == "glassdoor"))).one()
    assert (job.title, job.company, job.remote_scope) == ("Backend Developer (Python)", "ZZ Example Ltd", RemoteScope.onsite)
    assert job.source_url == "https://www.glassdoor.com/job-listing/j?jl=1000000000001"
    assert job.ingest_meta["needs_description"] is True and job.ingest_meta["via"] == "alerts"
    read = (await session.scalars(select(AlertEmail).order_by(AlertEmail.message_id))).all()
    # The email with no parser is left unread, so a parser added later still sees it.
    assert [(r.message_id, r.board, r.postings) for r in read] == [("<one@x>", "glassdoor", 7), ("<two@x>", "glassdoor", 7)]

    again = (await runner.run(factory, [AlertsSource(box)], trigger="cli"))[0]
    assert again.fetched == 0 and box.known_seen[-1] >= {"<one@x>", "<two@x>"}


async def test_alerts_without_settings_fail_the_run_clearly(session, factory, monkeypatch) -> None:
    monkeypatch.setenv("ALERTS_IMAP_HOST", "")
    get_settings.cache_clear()
    try:
        with pytest.raises(AlertsNotConfigured):
            await AlertsSource().fetch(httpx.AsyncClient())
    finally:
        get_settings.cache_clear()


class PageParser:
    """A board whose posting pages may be fetched (as MyJobMag's may)."""

    board = "zzboard"
    senders = ("zzboard.example",)
    fetch_description = True

    def parse(self, msg, received):
        return [RawPosting(title="Backend Developer", company="ZZ Board Co", url="https://zzboard.example/jobs/1",
                           location="Nairobi", remote=False, external_id="1", source=self.board,
                           description="Backend Developer at ZZ Board Co", meta={"needs_description": True})]


async def test_alerts_fetch_the_description_where_the_board_allows(session, factory, monkeypatch) -> None:
    monkeypatch.setattr(parsers_mod, "PARSERS", (*parsers_mod.PARSERS, PageParser()))
    posted = (datetime.now(timezone.utc) - timedelta(days=2)).replace(microsecond=0)
    page = ('<script type="application/ld+json">{"@type": "JobPosting", "description": '
            f'"<p>Build APIs in Python for a Nairobi team.</p>", "datePosted": "{posted.isoformat()}"}}</script>')
    hits: list[str] = []

    def handler(req: httpx.Request) -> httpx.Response:
        hits.append(str(req.url))
        return httpx.Response(200, text=page)

    box = FakeMailbox({"1": raw_email("<zz@x>", "alerts@zzboard.example")})
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        rep = (await runner.run(factory, [AlertsSource(box)], trigger="cli", http=http))[0]
    assert rep.count("new") == 1 and hits == ["https://zzboard.example/jobs/1"]
    job = (await session.scalars(select(Job).where(Job.source == "zzboard"))).one()
    assert job.description == "Build APIs in Python for a Nairobi team."
    assert "needs_description" not in job.ingest_meta
    # The alert had no date; the page's datePosted fills it in.
    assert job.posted_at == posted


async def test_pasting_the_description_clears_needs_description(session, factory, client: AsyncClient) -> None:
    box = FakeMailbox({"1": raw_email("<p@x>")})
    await runner.run(factory, [AlertsSource(box)], trigger="cli")
    job = (await session.scalars(select(Job).where(Job.source == "glassdoor"))).one()
    res = await client.patch(f"/jobs/{job.id}", json={"description": "The full posting text, pasted."})
    assert res.status_code == 200
    await session.refresh(job)
    assert "needs_description" not in job.ingest_meta and job.ingest_meta["via"] == "alerts"
