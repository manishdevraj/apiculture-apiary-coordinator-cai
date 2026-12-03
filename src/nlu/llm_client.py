"""Step 2 Provider-Agnostic OpenAI-Compatible LLM Client with Telemetry (Member 2).

Reads runtime configuration from `.env` / environment variables:
- `LLM_MODE` (`"mock"` or `"live"`, default `"mock"`)
- `LLM_BASE_URL` (default `"http://localhost:11434/v1"`)
- `LLM_API_KEY` (default `"ollama"`)
- `LLM_MODEL_ID` (default `"qwen2.5:7b-instruct-q4_K_M"`)
- `LLM_TEMPERATURE` (default `0.1`)
- `LLM_TIMEOUT_SEC` (default `30.0`)

Supports deterministic zero-network offline execution in `mock` mode and
OpenAI-compatible `chat.completions.create` inference in `live` mode with automatic
fallback retry if a local server rejects `response_format={"type": "json_object"}`.
"""

from __future__ import annotations

import json
import os
import time
from collections.abc import Callable
from typing import Any, Literal

import openai
from dotenv import load_dotenv

from src.nlu import TelemetryRecord
from src.nlu.preprocessor import preprocess_input

DEFAULT_LLM_MODE = "mock"
DEFAULT_LLM_BASE_URL = "http://localhost:11434/v1"
DEFAULT_LLM_API_KEY = "ollama"
DEFAULT_LLM_MODEL_ID = "qwen2.5:7b-instruct-q4_K_M"
DEFAULT_LLM_TEMPERATURE = 0.1
DEFAULT_LLM_TIMEOUT_SEC = 30.0
VALID_LLM_MODES = ("mock", "live")

MockResponder = Callable[[str, str, bool], str]


class LLMClientError(RuntimeError):
    """Raised when live LLM inference fails or is misconfigured."""


def _is_bad_request_error(exc: Exception) -> bool:
    """Return True when an OpenAI-compatible server rejects a request with HTTP 400."""
    if isinstance(exc, openai.BadRequestError):
        return True
    status_code = getattr(exc, "status_code", None)
    if status_code == 400:
        return True
    msg = str(exc).lower()
    return "bad request" in msg or "response_format" in msg


def _redact_secret(text: str, secret: str) -> str:
    """Ensure API key material is never leaked into exception strings."""
    if secret and len(secret) >= 8 and secret in text:
        return text.replace(secret, f"{secret[:4]}...{secret[-4:]}")
    return text


class LLMClient:
    """Provider-agnostic OpenAI-compatible inference client emitting `TelemetryRecord`."""

    def __init__(
        self,
        *,
        mode: str | None = None,
        base_url: str | None = None,
        api_key: str | None = None,
        model_id: str | None = None,
        temperature: float | None = None,
        timeout_sec: float | None = None,
        load_dotenv_file: bool = True,
        openai_client: Any | None = None,
        mock_responder: MockResponder | None = None,
    ) -> None:
        if load_dotenv_file:
            load_dotenv(override=False)

        raw_mode = mode if mode is not None else os.getenv("LLM_MODE", DEFAULT_LLM_MODE)
        normalized_mode = raw_mode.strip().lower()
        if normalized_mode not in VALID_LLM_MODES:
            raise ValueError(
                f"Invalid LLM_MODE '{raw_mode}'. Expected one of {VALID_LLM_MODES}."
            )

        if temperature is not None:
            parsed_temp = float(temperature)
        else:
            raw_temp = os.getenv("LLM_TEMPERATURE", str(DEFAULT_LLM_TEMPERATURE)).strip()
            try:
                parsed_temp = float(raw_temp)
            except ValueError as exc:
                raise ValueError(f"Invalid LLM_TEMPERATURE '{raw_temp}'.") from exc

        if timeout_sec is not None:
            parsed_timeout = float(timeout_sec)
        else:
            raw_timeout = os.getenv("LLM_TIMEOUT_SEC", str(DEFAULT_LLM_TIMEOUT_SEC)).strip()
            try:
                parsed_timeout = float(raw_timeout)
            except ValueError as exc:
                raise ValueError(f"Invalid LLM_TIMEOUT_SEC '{raw_timeout}'.") from exc

        self.mode: Literal["mock", "live"] = normalized_mode  # type: ignore[assignment]
        self.base_url: str = (
            base_url if base_url is not None else os.getenv("LLM_BASE_URL", DEFAULT_LLM_BASE_URL)
        ).strip()
        self.api_key: str = (
            api_key if api_key is not None else os.getenv("LLM_API_KEY", DEFAULT_LLM_API_KEY)
        ).strip()
        self.model_id: str = (
            model_id if model_id is not None else os.getenv("LLM_MODEL_ID", DEFAULT_LLM_MODEL_ID)
        ).strip()
        self.temperature: float = parsed_temp
        self.timeout_sec: float = parsed_timeout

        self._openai_client = openai_client
        self._mock_responder = mock_responder

    def _get_live_client(self) -> Any:
        if self._openai_client is not None:
            return self._openai_client
        if not self.base_url:
            raise LLMClientError("LLM_BASE_URL must be configured for live mode.")
        if not self.api_key:
            raise LLMClientError("LLM_API_KEY must be configured for live mode.")
        if not self.model_id:
            raise LLMClientError("LLM_MODEL_ID must be configured for live mode.")

        self._openai_client = openai.OpenAI(
            base_url=self.base_url,
            api_key=self.api_key,
            timeout=self.timeout_sec,
        )
        return self._openai_client

    def complete(
        self,
        system_prompt: str,
        user_prompt: str,
        json_mode: bool = False,
        temperature: float | None = None,
    ) -> tuple[str, TelemetryRecord]:
        """Run a completion in `mock` or `live` mode and return `(text, TelemetryRecord)`."""
        start = time.perf_counter()

        if self.mode == "mock":
            text = self._complete_mock(system_prompt, user_prompt, json_mode=json_mode)
        else:
            effective_temp = self.temperature if temperature is None else float(temperature)
            text = self._complete_live(
                system_prompt=system_prompt,
                user_prompt=user_prompt,
                json_mode=json_mode,
                temperature=effective_temp,
            )

        latency_ms = round((time.perf_counter() - start) * 1000.0, 3)
        telemetry = TelemetryRecord(
            model_id=self.model_id,
            mode=self.mode,
            latency_ms=latency_ms,
            json_repaired=False,
        )
        return text, telemetry

    def _complete_mock(
        self,
        system_prompt: str,
        user_prompt: str,
        *,
        json_mode: bool,
    ) -> str:
        """Deterministic zero-network mock inference for offline tests and CI."""
        if self._mock_responder is not None:
            return self._mock_responder(system_prompt, user_prompt, json_mode)

        if json_mode:
            prep = preprocess_input(user_prompt)
            slots: dict[str, Any] = {}
            if len(prep.detected_hive_ids) == 1:
                slots["hive_id"] = prep.detected_hive_ids[0]
            if prep.canonical_agents:
                slots["treatment_agent"] = prep.canonical_agents[0]
            if prep.detected_yard:
                slots["yard"] = prep.detected_yard
            if prep.resolved_dates:
                slots["date"] = prep.resolved_dates[0]

            payload = {
                "actions": [{"intent": "QUERY_HIVE_STATUS", "slots": slots}] if slots else [],
                "ambiguity_flag": not bool(slots.get("hive_id")),
                "missing_slots": [] if slots.get("hive_id") else ["hive_id"],
                "clarification_reason": None
                if slots.get("hive_id")
                else "Missing hive_id in request.",
            }
            return json.dumps(payload, sort_keys=True)

        return f"[MOCK:{self.model_id}] {user_prompt.strip()}"

    def _complete_live(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
        json_mode: bool,
        temperature: float,
    ) -> str:
        """Call OpenAI-compatible `chat.completions.create` with `response_format` fallback."""
        client = self._get_live_client()
        request_kwargs: dict[str, Any] = {
            "model": self.model_id,
            "temperature": temperature,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
        }
        if json_mode:
            request_kwargs["response_format"] = {"type": "json_object"}

        try:
            response = client.chat.completions.create(**request_kwargs)
        except Exception as exc:
            if json_mode and "response_format" in request_kwargs and _is_bad_request_error(exc):
                request_kwargs.pop("response_format", None)
                try:
                    response = client.chat.completions.create(**request_kwargs)
                except Exception as retry_exc:
                    safe_msg = _redact_secret(str(retry_exc), self.api_key)
                    raise LLMClientError(
                        f"Live LLM inference failed after response_format fallback for "
                        f"'{self.model_id}': {type(retry_exc).__name__}: {safe_msg}"
                    ) from retry_exc
            else:
                safe_msg = _redact_secret(str(exc), self.api_key)
                raise LLMClientError(
                    f"Live LLM inference failed for '{self.model_id}': "
                    f"{type(exc).__name__}: {safe_msg}"
                ) from exc

        choices = getattr(response, "choices", None)
        if not choices:
            raise LLMClientError("Live LLM returned no completion choices.")
        content = getattr(choices[0].message, "content", None)
        if not isinstance(content, str):
            raise LLMClientError("Live LLM returned empty or non-text content.")
        return content
