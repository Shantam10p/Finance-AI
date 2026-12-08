"""Thin wrapper around the official google-genai SDK: structured JSON output,
bounded retries for transient failures, and token usage reporting."""

from __future__ import annotations

import logging
import random
import time
from dataclasses import dataclass, field
from typing import Callable

from google import genai
from google.genai import errors, types

from .config import GeminiSettings
from .schema import response_json_schema

try:  # google-genai >= 2 ships its own httpx fork; older releases use httpx
    import httpx2 as _http
except ImportError:  # pragma: no cover
    import httpx as _http

logger = logging.getLogger(__name__)

RETRYABLE_STATUS = {408, 429, 500, 502, 503, 504}


class GeminiConfigError(RuntimeError):
    """Missing API key, unknown model or other configuration problem (not retried)."""


class GeminiCallError(RuntimeError):
    def __init__(self, message: str, code: int | None = None, retries: int = 0) -> None:
        super().__init__(message)
        self.code = code
        self.retries = retries


@dataclass
class CallResult:
    text: str | None
    finish_reason: str | None
    input_tokens: int = 0
    output_tokens: int = 0
    thinking_tokens: int = 0
    retries: int = 0

    @property
    def billable_output_tokens(self) -> int:
        return self.output_tokens + self.thinking_tokens


@dataclass
class Usage:
    api_calls: int = 0
    retries: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    thinking_tokens: int = 0
    calls: list[dict] = field(default_factory=list)

    def add(self, route: str, result: CallResult) -> None:
        self.api_calls += 1
        self.retries += result.retries
        self.input_tokens += result.input_tokens
        self.output_tokens += result.output_tokens
        self.thinking_tokens += result.thinking_tokens
        self.calls.append({"route": route, "input_tokens": result.input_tokens,
                           "output_tokens": result.output_tokens, "thinking_tokens": result.thinking_tokens,
                           "retries": result.retries, "finish_reason": result.finish_reason})

    def cost(self, settings: GeminiSettings) -> float | None:
        if settings.input_price_per_million is None or settings.output_price_per_million is None:
            return None
        return round((self.input_tokens * settings.input_price_per_million
                      + (self.output_tokens + self.thinking_tokens) * settings.output_price_per_million) / 1e6, 6)

    def to_dict(self, settings: GeminiSettings) -> dict:
        return {"api_calls": self.api_calls, "retries": self.retries, "input_tokens": self.input_tokens,
                "output_tokens": self.output_tokens, "thinking_tokens": self.thinking_tokens,
                "estimated_cost_usd": self.cost(settings), "calls": self.calls}


class GeminiExtractor:
    def __init__(self, settings: GeminiSettings, client=None, sleep: Callable[[float], None] = time.sleep) -> None:
        if client is None:
            if not settings.api_key:
                raise GeminiConfigError("GEMINI_API_KEY is not set. Add it to .env (see .env.example).")
            client = genai.Client(api_key=settings.api_key,
                                  http_options=types.HttpOptions(timeout=settings.timeout_seconds * 1000))
        self.client = client
        self.settings = settings
        self._sleep = sleep
        self._schema = response_json_schema()

    def verify_model(self) -> dict:
        """Confirm the configured model exists and is usable with this key (no tokens billed)."""
        try:
            model = self.client.models.get(model=self.settings.model)
        except errors.APIError as exc:
            hint = ("the API key was rejected; check GEMINI_API_KEY" if exc.code in (400, 401, 403)
                    else "check GEMINI_MODEL and that the key's project can use it")
            raise GeminiConfigError(
                f"Cannot use model '{self.settings.model}' (HTTP {exc.code}): {hint}."
            ) from None
        actions = getattr(model, "supported_actions", None) or []
        if actions and "generateContent" not in actions:
            raise GeminiConfigError(f"Model '{self.settings.model}' does not support generateContent.")
        return {"name": getattr(model, "name", self.settings.model),
                "input_token_limit": getattr(model, "input_token_limit", None),
                "output_token_limit": getattr(model, "output_token_limit", None)}

    def _config(self) -> types.GenerateContentConfig:
        kwargs: dict = {"temperature": 0.0, "response_mime_type": "application/json",
                        "response_json_schema": self._schema}
        if self.settings.thinking_level:
            kwargs["thinking_config"] = types.ThinkingConfig(thinking_level=self.settings.thinking_level)
        if self.settings.media_resolution:
            kwargs["media_resolution"] = self.settings.media_resolution
        return types.GenerateContentConfig(**kwargs)

    def extract(self, prompt: str, image: bytes | None = None, mime_type: str | None = None) -> CallResult:
        contents: list = []
        if image is not None:
            contents.append(types.Part.from_bytes(data=image, mime_type=mime_type or "image/png"))
        contents.append(prompt)

        retries = 0
        while True:
            try:
                response = self.client.models.generate_content(
                    model=self.settings.model, contents=contents, config=self._config())
                break
            except errors.APIError as exc:
                retryable, code, label = exc.code in RETRYABLE_STATUS, exc.code, f"HTTP {exc.code}"
            except (_http.TimeoutException, _http.TransportError) as exc:
                retryable, code, label = True, None, type(exc).__name__
            if not retryable or retries + 1 >= self.settings.max_attempts:
                # Only the status is reported: API error bodies can echo request content.
                raise GeminiCallError(f"Gemini request failed ({label})", code, retries)
            delay = min(30.0, 2.0 * 2 ** retries) + random.uniform(0, 1)
            retries += 1
            logger.warning("Gemini %s; retry %d/%d in %.1fs", label, retries, self.settings.max_attempts - 1, delay)
            self._sleep(delay)

        usage = getattr(response, "usage_metadata", None)
        candidates = getattr(response, "candidates", None) or []
        finish = getattr(candidates[0], "finish_reason", None) if candidates else None
        return CallResult(
            text=getattr(response, "text", None),
            finish_reason=getattr(finish, "name", None) or (str(finish) if finish else None),
            input_tokens=getattr(usage, "prompt_token_count", None) or 0,
            output_tokens=getattr(usage, "candidates_token_count", None) or 0,
            thinking_tokens=getattr(usage, "thoughts_token_count", None) or 0,
            retries=retries,
        )
