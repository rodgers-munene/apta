"""Generate a TailoredContent for one job from the master CV.

Flow: build prompt -> Groq (strict JSON schema) -> Pydantic validation -> checks.

- Errors (check_against_cv): things that make the draft untrustworthy, such as a
  bullet citing an unknown highlight or a number that isn't in the CV. They
  trigger one repair call; if they survive it, generation fails.
- Warnings (style_warnings): filler words, cover-letter length. Stored with
  the draft for the reviewer; they never cost an extra LLM call.
- Auto-fixes (normalize): mechanical slips fixed in code rather than with a
  repair call, e.g. a skill spelled "React" when the CV says "React.js".
"""

import json
import logging
import re
from dataclasses import dataclass, field
from typing import Protocol

from pydantic import ValidationError

from app.prompts.tailor import (
    BANNED_PHRASES,
    PROMPT_VERSION,
    JobPosting,
    allowed_skills,
    build_messages,
    cv_for_prompt,
    latest_role,
)
from app.schemas.master_cv import MasterCVData
from app.schemas.tailoring import TailoredContent
from app.services.groq_client import LLMError, LLMOutputRejected, LLMResponse, strict_json_schema

log = logging.getLogger(__name__)

MAX_ATTEMPTS = 2  # first try + one repair
_POSTING_OMITTED = "(Left out of this repair to save tokens. Keep the targeting your answer already has.)"
_SCHEMA = strict_json_schema(TailoredContent)
_NUMBER = re.compile(r"\d+(?:[.,]\d+)?")
BULLET_LIMITS = {"experience": (2, 5), "projects": (2, 4)}
MAX_PROJECTS = 3
COVER_LETTER_WORDS = (150, 330)  # prompt asks 200-260; outside this band is worth a look
# Typographic characters that some ATS parsers mangle.
_ASCII = str.maketrans({"‐": "-", "‑": "-", "‒": "-", "–": "-", "—": "-",
                        "‘": "'", "’": "'", "“": '"', "”": '"', " ": " "})
# Match on the stem so "leverage" also catches "leveraging".
_BANNED = re.compile(
    r"\b(" + "|".join(re.escape(p[:-1] if p.endswith("e") else p) for p in BANNED_PHRASES) + r")\w*\b",
    re.I,
)


class JSONCompleter(Protocol):
    model: str

    async def complete_json(
        self, messages: list[dict[str, str]], *, schema_name: str, schema: dict
    ) -> LLMResponse: ...


class TailoringOutputError(Exception):
    """The model couldn't produce a valid, CV-consistent result within MAX_ATTEMPTS."""

    def __init__(self, problems: list[str], raw: str) -> None:
        super().__init__("; ".join(problems))
        self.problems = problems
        self.raw = raw


@dataclass
class TailorResult:
    content: TailoredContent
    model: str
    prompt_version: str
    attempts: int
    prompt_tokens: int = 0
    completion_tokens: int = 0
    latency_ms: int = 0
    problems_fixed: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    auto_fixes: list[str] = field(default_factory=list)


def _ascii(value: object) -> object:
    if isinstance(value, str):
        return value.translate(_ASCII)
    if isinstance(value, dict):
        return {k: _ascii(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_ascii(v) for v in value]
    return value


def _numbers(text: str) -> set[str]:
    return {n.replace(",", "") for n in _NUMBER.findall(text)}


def _strings(value: object) -> list[str]:
    if isinstance(value, str):
        return [value]
    if isinstance(value, dict):
        value = list(value.values())
    if isinstance(value, list):
        return [s for v in value for s in _strings(v)]
    return []


def _metric_numbers(highlights) -> set[str]:
    """Numbers a highlight's metrics state: each value, and any number in the label ("p95 latency")."""
    out: set[str] = set()
    for h in highlights:
        for m in h.metrics:
            out |= {f"{m.value:g}"} | _numbers(m.label)
    return out


def _cv_corpus(cv: MasterCVData) -> str:
    return "\n".join(_strings(cv_for_prompt(cv)))


def _present(term: str, text: str) -> bool:
    """Whole-term, case-insensitive match ("Java" doesn't match "JavaScript")."""
    pattern = r"(?<![a-z0-9])" + re.escape(term.lower().strip()) + r"(?![a-z0-9])"
    return re.search(pattern, text.lower()) is not None


# Skill groups that hold concepts or soft skills rather than named tools.
_NON_TOOL_GROUPS = re.compile(r"concept|soft|practice|method|interpersonal|spoken", re.I)


def _tool_terms(cv: MasterCVData) -> list[str]:
    """Named tools: every role/project tech entry plus skills outside concept groups.

    Concepts ("RBAC", "Unit Testing") are left out; they're too generic to attribute.
    """
    terms = {t for item in [*cv.experience, *cv.projects] for t in item.tech}
    terms |= {k for g in cv.skills if not _NON_TOOL_GROUPS.search(g.category) for k in g.keywords}
    # "JavaScript (ES6+)" -> "JavaScript"
    return sorted({re.sub(r"\s*\(.*?\)", "", t).strip() for t in terms} - {""})


def _evidence(item, highlight_ids: list[str] | None = None) -> str:
    hs = [h for h in item.highlights if highlight_ids is None or h.id in highlight_ids]
    parts = [*item.tech, *(h.text for h in hs), *(k for h in hs for k in h.keywords)]
    if getattr(item, "description", None):
        parts.append(item.description)
    if getattr(item, "summary", None):
        parts.append(item.summary)
    return "\n".join(parts)


def _item_names(item) -> list[str]:
    name = getattr(item, "company", None) or item.name
    short = re.sub(r"\s*\(.*?\)", "", name).strip()  # "Agrotrack (Farm ...)" -> "Agrotrack"
    return sorted({name, short}, key=len, reverse=True)


def _resume_text(content: TailoredContent) -> str:
    bullets = [b.text for s in [*content.experience, *content.projects] for b in s.bullets]
    return "\n".join([content.summary, *bullets])


def normalize(content: TailoredContent, cv: MasterCVData) -> tuple[TailoredContent, list[str]]:
    """Fix mechanical slips in code instead of spending a repair call on them."""
    fixes: list[str] = []
    corpus = _cv_corpus(cv)

    # Added keywords: one per term, and only terms the CV doesn't already state.
    added, in_cv, seen = [], [], set()
    for a in content.added_keywords:
        key = a.keyword.strip().lower()
        if not key or key in seen:
            continue
        seen.add(key)
        (in_cv if _present(a.keyword, corpus) else added).append(a)
    if in_cv:
        fixes.append(f"added_keywords: moved {[a.keyword for a in in_cv]} to matched (they appear in the CV)")

    canonical = {s.lower(): s for s in allowed_skills(cv)}
    canonical |= {a.keyword.strip().lower(): a.keyword.strip() for a in added}
    skills, dropped = [], []
    for s in content.skills_to_emphasize:
        if (c := canonical.get(s.strip().lower())) and c not in skills:
            skills.append(c)
        elif not c:
            dropped.append(s)
    if dropped:
        fixes.append(f"skills_to_emphasize: dropped {dropped} (not spelled as in the CV)")

    # An added keyword is there to be read (by people and ATS parsers): if no bullet or
    # the summary uses it, list it with the skills.
    text = _resume_text(content)
    unused = [a.keyword.strip() for a in added if not _present(a.keyword, text) and a.keyword.strip() not in skills]
    if unused:
        skills += unused
        fixes.append(f"skills_to_emphasize: added {unused} (added keywords no bullet uses)")

    moved = [k for k in content.missing_keywords if _present(k, corpus)]
    if moved:
        fixes.append(f"missing_keywords: moved {moved} to matched (they appear in the CV)")
    added_keys = {a.keyword.strip().lower() for a in added}
    also_added = [k for k in content.missing_keywords if k.strip().lower() in added_keys and k not in moved]
    if also_added:
        fixes.append(f"missing_keywords: removed {also_added} (listed as added keywords)")
    missing = [k for k in content.missing_keywords if k not in moved and k not in also_added]

    matched = list(content.matched_keywords)
    have = {k.strip().lower() for k in matched}
    for k in [*moved, *(a.keyword.strip() for a in [*in_cv, *added])]:
        if k.strip().lower() not in have:
            matched.append(k)
            have.add(k.strip().lower())
    return content.model_copy(update={
        "skills_to_emphasize": skills, "matched_keywords": matched, "missing_keywords": missing,
        "added_keywords": added,
    }), fixes


def check_against_cv(
    content: TailoredContent, cv: MasterCVData, job: JobPosting | None = None
) -> list[str]:
    """Problems that make the output untrustworthy. Empty list means OK."""
    problems: list[str] = []
    tools = _tool_terms(cv)
    items = {i.id: i for i in [*cv.experience, *cv.projects]}
    sections = {
        "experience": {e.id: {h.id: h for h in e.highlights} for e in cv.experience},
        "projects": {p.id: {h.id: h for h in p.highlights} for p in cv.projects},
    }

    for kind in ("experience", "projects"):
        known = sections[kind]
        seen: set[str] = set()
        for section in getattr(content, kind):
            if section.ref_id not in known:
                problems.append(f"{kind}: ref_id '{section.ref_id}' is not a {kind} id in the CV")
                continue
            if section.ref_id in seen:
                problems.append(f"{kind}: '{section.ref_id}' appears more than once")
            seen.add(section.ref_id)
            highlights = known[section.ref_id]
            lo, hi = BULLET_LIMITS[kind]
            if not lo <= len(section.bullets) <= hi:
                problems.append(f"{kind} '{section.ref_id}': has {len(section.bullets)} bullets, needs {lo}-{hi}")
            for i, bullet in enumerate(section.bullets):
                where = f"{kind} '{section.ref_id}' bullet {i + 1}"
                if not bullet.source_ids:
                    problems.append(f"{where}: no source_ids")
                bad = [s for s in bullet.source_ids if s not in highlights]
                if bad:
                    allowed_here = ", ".join(highlights)
                    problems.append(
                        f"{where}: source_ids {bad} are not highlights of '{section.ref_id}' "
                        f"(allowed: {allowed_here}); cite one of those or drop the bullet"
                    )
                    continue
                allowed: set[str] = set()
                for sid in bullet.source_ids:
                    h = highlights[sid]
                    allowed |= _numbers(h.text) | _metric_numbers([h])
                invented = sorted(_numbers(bullet.text) - allowed)
                if invented:
                    problems.append(f"{where}: numbers {invented} are not in the cited highlights")
                evidence = _evidence(items[section.ref_id], bullet.source_ids)
                foreign = [t for t in tools if _present(t, bullet.text) and not _present(t, evidence)]
                if foreign:
                    problems.append(
                        f"{where}: mentions {foreign}, which the CV doesn't show for "
                        f"'{section.ref_id}'; remove them from this bullet"
                    )

    if len(content.projects) > MAX_PROJECTS:
        problems.append(f"projects: {len(content.projects)} listed, at most {MAX_PROJECTS}")

    # Roles are chosen per posting, but the most recent one always stays: leaving it out
    # makes the resume look like the candidate stopped working.
    latest = latest_role(cv)
    if latest and latest not in {s.ref_id for s in content.experience}:
        problems.append(f"experience: the most recent role '{latest}' is missing; always include it")

    all_highlights = cv.highlight_ids()
    for a in content.added_keywords:
        if not a.source_ids:
            problems.append(f"added_keywords: '{a.keyword}' cites no highlights; cite the ones that show it or drop it")
        elif bad := [s for s in a.source_ids if s not in all_highlights]:
            problems.append(f"added_keywords: '{a.keyword}' cites {bad}, which are not highlight ids in the CV")

    if re.search(r"\b((the|this) (candidate|applicant)|(le|la|ce|cette) candidat(e)?)\b", content.cover_letter, re.I):
        problems.append(
            'cover_letter: written in the third person ("the candidate"); rewrite it in the '
            'first person ("I built ...")'
        )

    # Cover letter: a sentence that names a role or project may only name its tools.
    for sentence in re.split(r"(?<=[.!?])\s+", content.cover_letter):
        named = [i for i in items.values() if any(_present(n, sentence) for n in _item_names(i))]
        if not named:
            continue
        evidence = "\n".join(_evidence(i) for i in named)
        foreign = [t for t in tools if _present(t, sentence) and not _present(t, evidence)]
        if foreign:
            who = ", ".join(_item_names(i)[-1] for i in named)
            problems.append(
                f"cover_letter: ties {foreign} to {who}, but the CV doesn't show them there: "
                f"\"{sentence.strip()[:160]}\""
            )

    # Free text: any number must come from the CV (or the job title/company, e.g. "Engineer II").
    known_numbers = _numbers(_cv_corpus(cv)) | _metric_numbers(
        h for item in [*cv.experience, *cv.projects] for h in item.highlights
    )
    if job:
        known_numbers |= _numbers(f"{job.title} {job.company}")
    for name in ("summary", "cover_letter"):
        invented = sorted(_numbers(getattr(content, name)) - known_numbers)
        if invented:
            problems.append(f"{name}: numbers {invented} do not appear in the CV")
    return problems


def style_warnings(
    content: TailoredContent, job: JobPosting | None = None, cv: MasterCVData | None = None
) -> list[str]:
    """Non-blocking issues for the reviewer."""
    warnings: list[str] = []
    texts = {"summary": content.summary, "cover_letter": content.cover_letter}
    for kind in ("experience", "projects"):
        for section in getattr(content, kind):
            for i, b in enumerate(section.bullets):
                texts[f"{kind} '{section.ref_id}' bullet {i + 1}"] = b.text
                if len(b.text.split()) > 35:
                    warnings.append(f"{kind} '{section.ref_id}' bullet {i + 1}: {len(b.text.split())} words")
    for where, text in texts.items():
        if found := sorted({m.group(0).lower() for m in _BANNED.finditer(text)}):
            warnings.append(f"{where}: filler words {found}")

    words = len(content.cover_letter.split())
    lo, hi = COVER_LETTER_WORDS
    if not lo <= words <= hi:
        warnings.append(f"cover_letter: {words} words (aim for 200-260)")
    if job and job.company.lower() not in content.cover_letter.lower():
        warnings.append(f"cover_letter: doesn't mention {job.company}")
    if cv:
        for proj in cv.projects:
            for name in _item_names(proj):
                if re.search(r"\bat (the )?" + re.escape(name) + r"\b", content.cover_letter, re.I):
                    warnings.append(f"cover_letter: says \"at {name}\", but it's a project, not an employer")
                    break
    return warnings


def keyword_check(content: TailoredContent, cv: MasterCVData) -> dict[str, list[str]]:
    """Cross-check the LLM's keyword lists against a plain text match on the CV.

    - missing_but_in_cv: called missing, yet the term appears in the CV verbatim.
    - matched_not_in_cv: called matched, but the term isn't in the CV verbatim
      (often fine, e.g. a synonym; worth a glance during review).
    Informational only; the draft is stored either way.
    """
    corpus = _cv_corpus(cv)
    added = {a.keyword.strip().lower() for a in content.added_keywords}
    return {
        "missing_but_in_cv": [k for k in content.missing_keywords if _present(k, corpus)],
        "matched_not_in_cv": [
            k for k in content.matched_keywords if not _present(k, corpus) and k.strip().lower() not in added
        ],
    }


async def generate(
    client: JSONCompleter,
    job: JobPosting,
    cv: MasterCVData,
    *,
    instructions: str | None = None,
    language: str = "en",
) -> TailorResult:
    messages = build_messages(job, cv, instructions, language)
    repair_base = build_messages(
        job.model_copy(update={"description": _POSTING_OMITTED}), cv, instructions, language
    )
    totals = {"prompt_tokens": 0, "completion_tokens": 0, "latency_ms": 0}
    history: list[str] = []
    raw = ""
    problems: list[str] = []

    for attempt in range(1, MAX_ATTEMPTS + 1):
        try:
            res = await client.complete_json(messages, schema_name="tailored_content", schema=_SCHEMA)
        except LLMOutputRejected as e:
            # Groq's own schema check failed; retry with the same prompt.
            problems = [f"output did not match the JSON schema ({str(e)[:300]})"]
            history += problems
            log.warning("tailor attempt=%d rejected by schema check", attempt)
            nudge = "\n\nRespond with the JSON object only, no commentary."
            last = messages[-1]
            if "output_parse_failed" in str(e) and last["role"] == "user" and not last["content"].endswith(nudge):
                # The model wrote prose instead of JSON; say so plainly on the retry.
                messages = [*messages[:-1], {"role": "user", "content": last["content"] + nudge}]
            continue
        except LLMError as e:
            if attempt == 1:
                raise
            raise LLMError(f"{e} (during the repair call for: {'; '.join(problems[:3])})") from e
        for key in totals:
            totals[key] += getattr(res, key)
        raw = res.content

        try:
            # Normalise after parsing so \u-escaped characters are caught too.
            content = TailoredContent.model_validate(_ascii(json.loads(raw)))
            content, fixes = normalize(content, cv)
            problems = check_against_cv(content, cv, job)
        except json.JSONDecodeError as e:
            problems = [f"output is not valid JSON: {e}"]
        except ValidationError as e:
            problems = [f"{'.'.join(map(str, err['loc']))}: {err['msg']}" for err in e.errors()]

        log.info(
            "tailor attempt=%d model=%s latency_ms=%d tokens=%d+%d problems=%d",
            attempt, res.model, res.latency_ms, res.prompt_tokens, res.completion_tokens, len(problems),
        )
        if not problems:
            return TailorResult(
                content=content,
                model=client.model,
                prompt_version=PROMPT_VERSION,
                attempts=attempt,
                problems_fixed=history,
                warnings=style_warnings(content, job, cv),
                auto_fixes=fixes,
                **totals,
            )

        for p in problems:
            log.info("tailor attempt=%d problem: %s", attempt, p)
        history += problems
        # The repair call resends the model's whole answer, so leave the posting out:
        # with it, a normal-sized posting plus the answer goes over Groq's free-tier
        # tokens/min limit. The CV and the allowed lists stay, so the checks still hold.
        messages = [
            *repair_base,
            {"role": "assistant", "content": raw},
            {"role": "user", "content": (
                "Your JSON has these problems:\n- " + "\n- ".join(problems)
                + "\nReturn the corrected, complete JSON object. Keep everything else as it was."
            )},
        ]

    raise TailoringOutputError(problems, raw)
