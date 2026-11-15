from functools import lru_cache
from typing import Literal

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    database_url: str = "postgresql+asyncpg://apta:apta@localhost:5432/apta"

    groq_api_key: str = ""
    groq_model: str = "openai/gpt-oss-120b"
    groq_temperature: float = 0.3
    groq_reasoning_effort: str | None = "low"  # gpt-oss only
    groq_timeout_s: float = 90.0
    groq_max_retries: int = 3  # SDK retries 429/5xx with exponential backoff
    groq_max_output_tokens: int = 6000  # includes reasoning tokens
    # Groq counts prompt + max_tokens against the per-minute limit (free tier: 8000).
    # Output cap is shrunk per request to fit; 0 disables the check.
    groq_tpm_limit: int = 8000

    jd_max_chars: int = 6000  # job descriptions are cleaned and cut to this before prompting
    log_level: str = "INFO"

    cors_origins: str = "http://localhost:3000"
    pdf_storage_dir: str = "storage/pdfs"
    resume_page_size: Literal["A4", "Letter"] = "A4"
    # Rendering a PDF longer than this adds a warning (it is still written).
    resume_max_pages: int = 2
    # Comma-separated CV skill groups to leave off resumes, e.g. "Soft Skills".
    resume_omit_skill_groups: str = ""

    @property
    def resume_omit_skill_group_set(self) -> set[str]:
        return {g.strip() for g in self.resume_omit_skill_groups.split(",") if g.strip()}

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]


@lru_cache
def get_settings() -> Settings:
    return Settings()
