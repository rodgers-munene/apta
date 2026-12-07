"""Thin async wrapper around Groq chat completions that returns JSON text.

Retries on 429/5xx are handled by the SDK (exponential backoff, `groq_max_retries`).
Everything else surfaces as LLMError so callers deal with one exception type.
"""

import copy
import json
import time
from dataclasses import dataclass
from typing import Any

import groq
from pydantic import BaseModel

from app.core.config import Settings, get_settings


class LLMError(Exception):
    """The LLM call itself failed (auth, network, rate limit after retries, ...)."""


class LLMOutputRejected(LLMError):
    """Groq refused the model's output because it didn't match the JSON schema."""


@dataclass
class LLMResponse:
    content: str
    model: str
    prompt_tokens: int
    completion_tokens: int
    latency_ms: int


def strict_json_schema(model: type[BaseModel]) -> dict[str, Any]:
    """Pydantic JSON schema adapted for strict structured output.

    Strict mode needs every object closed (additionalProperties: false) and every
    property listed in `required`. Pydantic validation still runs afterwards, so
    defaults and value constraints remain enforced on our side.
    """
    schema = copy.deepcopy(model.model_json_schema())

    def visit(node: Any) -> None:
        if isinstance(node, dict):
            node.pop("title", None)
            node.pop("default", None)
            if node.get("type") == "object" and "properties" in node:
                node["additionalProperties"] = False
                node["required"] = list(node["properties"])
            for value in node.values():
                visit(value)
        elif isinstance(node, list):
            for item in node:
                visit(item)

    visit(schema)
    return schema


class GroqClient:
    def __init__(self, settings: Settings | None = None) -> None:
        self.settings = settings or get_settings()
        if not self.settings.groq_api_key:
            raise LLMError("GROQ_API_KEY is not set.")
        self._client = groq.AsyncGroq(
            api_key=self.settings.groq_api_key,
            timeout=self.settings.groq_timeout_s,
            max_retries=self.settings.groq_max_retries,
        )

    @property
    def model(self) -> str:
        return self.settings.groq_model

    def _output_budget(self, messages: list[dict[str, str]], schema: dict[str, Any]) -> int:
        cap = self.settings.groq_max_output_tokens
        if not self.settings.groq_tpm_limit:
            return cap
        # Measured ~4.4 chars/token on CV+posting prompts; 4 leaves some slack.
        chars = sum(len(m["content"]) for m in messages) + len(json.dumps(schema))
        room = self.settings.groq_tpm_limit - chars // 4 - 400
        if room < 1500:
            raise LLMError(
                f"Prompt is too large for the {self.settings.groq_tpm_limit} tokens/min limit "
                "(shorten the job description or raise GROQ_TPM_LIMIT on a paid tier)."
            )
        return min(cap, room)

    async def complete_json(
        self, messages: list[dict[str, str]], *, schema_name: str, schema: dict[str, Any]
    ) -> LLMResponse:
        extra: dict[str, Any] = {}
        if self.settings.groq_reasoning_effort and self.model.startswith("openai/gpt-oss"):
            extra["reasoning_effort"] = self.settings.groq_reasoning_effort

        max_tokens = self._output_budget(messages, schema)
        started = time.perf_counter()
        try:
            res = await self._client.chat.completions.create(
                model=self.model,
                messages=messages,  # type: ignore[arg-type]
                temperature=self.settings.groq_temperature,
                max_tokens=max_tokens,
                response_format={  # type: ignore[typeddict-item]
                    "type": "json_schema",
                    "json_schema": {"name": schema_name, "strict": True, "schema": schema},
                },
                extra_body=extra or None,
            )
        except groq.BadRequestError as e:
            # json_validate_failed: JSON that breaks the schema.
            # output_parse_failed: not JSON at all (e.g. the model "thinks out loud").
            if "json_validate_failed" in str(e) or "output_parse_failed" in str(e):
                raise LLMOutputRejected(str(e)) from e
            raise LLMError(f"Groq rejected the request: {e}") from e
        except groq.APIError as e:
            raise LLMError(f"Groq call failed: {e}") from e

        choice = res.choices[0]
        if choice.finish_reason == "length":
            raise LLMError("Output hit the token limit before the JSON was complete.")
        return LLMResponse(
            content=choice.message.content or "",
            model=res.model,
            prompt_tokens=res.usage.prompt_tokens if res.usage else 0,
            completion_tokens=res.usage.completion_tokens if res.usage else 0,
            latency_ms=int((time.perf_counter() - started) * 1000),
        )
