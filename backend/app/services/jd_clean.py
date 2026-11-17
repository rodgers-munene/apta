"""Clean job descriptions before they reach the prompt.

Postings pasted from job boards often carry HTML, long legal boilerplate (EEO,
accommodation, privacy, benefits fine print) and repeated whitespace. None of
it helps tailoring, and on Groq's free tier every token counts.
"""

import html
import re
from dataclasses import dataclass

DEFAULT_MAX_CHARS = 6000  # ~1.4k tokens; the CV itself is ~2k

_TAG = re.compile(r"<[^>]+>")
_BLOCK_TAG = re.compile(r"</?(p|div|br|li|ul|ol|h[1-6]|tr|section)\b[^>]*>", re.I)

# A paragraph matching any of these is legal/HR boilerplate.
_BOILERPLATE = re.compile(
    r"|".join([
        r"equal (employment )?opportunity",
        r"\beeo\b",
        r"without regard to (race|age|sex|religion|color)",
        r"race, colou?r, religion",
        r"reasonable accommodations?",
        r"protected (veteran|characteristic|status)",
        r"e-?verify",
        r"(applicant|candidate) privacy (notice|policy)",
        r"we (do not|don't) accept unsolicited (resumes|cvs)",
        r"recruitment agencies",
        r"affirmative action",
    ]),
    re.I,
)


@dataclass
class CleanedJD:
    text: str
    original_chars: int
    removed_paragraphs: int
    truncated: bool


def html_to_text(raw: str) -> str:
    """Plain text from a posting that may be HTML: tags out, list items as "- ", whitespace tidied."""
    if "<" in raw and ">" in raw:
        raw = re.sub(r"<li\b[^>]*>", "\n- ", raw, flags=re.I)
        raw = _BLOCK_TAG.sub("\n", raw)
        raw = _TAG.sub("", raw)
    raw = html.unescape(raw).replace("\r\n", "\n").replace(" ", " ")
    raw = re.sub(r"[ \t]+", " ", raw)
    raw = re.sub(r" *\n *", "\n", raw)
    return re.sub(r"\n{3,}", "\n\n", raw).strip()


def clean_job_description(raw: str, max_chars: int = DEFAULT_MAX_CHARS) -> CleanedJD:
    text = html_to_text(raw)
    paragraphs = [p for p in text.split("\n\n") if p.strip()]
    kept = [p for p in paragraphs if not _BOILERPLATE.search(p)]
    # Never strip everything: a posting that is "all boilerplate" is more likely a false positive.
    if not kept:
        kept = paragraphs
    removed = len(paragraphs) - len(kept)
    text = "\n\n".join(kept)

    truncated = len(text) > max_chars
    if truncated:
        cut = text[:max_chars]
        # End on a paragraph or line boundary when one is reasonably close.
        for sep in ("\n\n", "\n", ". "):
            idx = cut.rfind(sep)
            if idx > max_chars * 0.7:
                cut = cut[:idx]
                break
        text = cut.rstrip() + "\n[...posting truncated]"
    return CleanedJD(text=text, original_chars=len(raw), removed_paragraphs=removed, truncated=truncated)
