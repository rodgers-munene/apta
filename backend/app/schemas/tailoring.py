"""Structured LLM response; shape of tailored_drafts.ai_output and .content.

The Groq service in Phase 1 should send TailoredContent.model_json_schema() in
the prompt and check the response with TailoredContent.model_validate_json().
"""

from pydantic import BaseModel, Field


class TailoredBullet(BaseModel):
    text: str
    source_ids: list[str] = Field(
        description="Highlight ids from the master CV this bullet is based on."
    )
    keywords_used: list[str] = []


class TailoredSection(BaseModel):
    ref_id: str = Field(description="Experience.id or Project.id from the master CV.")
    bullets: list[TailoredBullet]


class TailoredContent(BaseModel):
    summary: str
    experience: list[TailoredSection]
    projects: list[TailoredSection] = []
    skills_to_emphasize: list[str] = []
    matched_keywords: list[str]
    missing_keywords: list[str]
    match_score: int = Field(ge=0, le=100)
    cover_letter: str
