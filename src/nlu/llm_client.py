"""Provider-agnostic OpenAI-compatible LLM client with deterministic mock mode."""

from __future__ import annotations

import json
import os
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, Literal

from dotenv import load_dotenv
from openai import OpenAI

VALID_LLM_MODES = ("live", "mock")


class LLMClientError(RuntimeError):
    """Raised when live LLM inference fails or is misconfigured."""


@dataclass(frozen=True)
class LLMConfig:
    """Runtime inference settings loaded exclusively from environment variables."""

    base_url: str
    api_key: str
    model_id: str
    temperature: float
    mode: Literal["live", "mock"]
    timeout_sec: float = 30.0

    @classmethod
    def from_env(cls, *, load_dotenv_file: bool = True) -> LLMConfig:
        """Load LLM configuration from `.env` / process environment variables."""
        if load_dotenv_file:
            load_dotenv(override=False)

        raw_mode = os.getenv("LLM_MODE")
        if raw_mode is None:
            legacy_mock = os.getenv("LLM_MOCK_MODE", "").strip().lower()
            raw_mode = "live" if legacy_mock in {"0", "false", "no"} else "mock"

        mode = raw_mode.strip().lower()
        if mode not in VALID_LLM_MODES:
            raise ValueError(
                f"Invalid LLM_MODE '{raw_mode}'. Expected one of {VALID_LLM_MODES}."
            )

        raw_temp = os.getenv("LLM_TEMPERATURE", "0.1").strip()
        try:
            temperature = float(raw_temp)
        except ValueError as exc:
            raise ValueError(f"Invalid LLM_TEMPERATURE '{raw_temp}'.") from exc

        raw_timeout = os.getenv("LLM_TIMEOUT_SEC", "30").strip()
        try:
            timeout_sec = float(raw_timeout)
        except ValueError as exc:
            raise ValueError(f"Invalid LLM_TIMEOUT_SEC '{raw_timeout}'.") from exc

        return cls(
            base_url=os.getenv("LLM_BASE_URL", "http://localhost:11434/v1").strip(),
            api_key=os.getenv("LLM_API_KEY", "").strip(),
            model_id=os.getenv("LLM_MODEL_ID", "qwen2.5:7b-instruct-q4_K_M").strip(),
            temperature=temperature,
            mode=mode,  # type: ignore[arg-type]
            timeout_sec=timeout_sec,
        )


MockResponder = Callable[[str, str, str], str]


class LLMClient:
    """Wrapper over OpenAI-compatible endpoints supporting `live` and `mock` modes."""

    def __init__(
        self,
        config: LLMConfig | None = None,
        *,
        mock_responder: MockResponder | None = None,
        openai_client: Any | None = None,
    ) -> None:
        self.config = config or LLMConfig.from_env()
        self._mock_responder = mock_responder
        self._openai_client = openai_client

    @property
    def mode(self) -> Literal["live", "mock"]:
        return self.config.mode

    def _get_live_client(self) -> Any:
        if self._openai_client is not None:
            return self._openai_client

        if not self.config.base_url:
            raise LLMClientError("LLM_BASE_URL must be configured for live mode.")
        if not self.config.api_key:
            raise LLMClientError("LLM_API_KEY must be configured for live mode.")
        if not self.config.model_id:
            raise LLMClientError("LLM_MODEL_ID must be configured for live mode.")

        self._openai_client = OpenAI(
            base_url=self.config.base_url,
            api_key=self.config.api_key,
            timeout=self.config.timeout_sec,
        )
        return self._openai_client

    def complete(
        self,
        system_prompt: str,
        user_prompt: str,
        *,
        json_mode: bool = False,
        task: str = "extract",
    ) -> str:
        """Execute a chat completion in either deterministic `mock` or `live` mode."""
        if self.config.mode == "mock":
            if self._mock_responder is not None:
                return self._mock_responder(system_prompt, user_prompt, task)
            return self._default_mock_complete(user_prompt, task=task)

        return self._live_complete(
            system_prompt=system_prompt,
            user_prompt=user_prompt,
            json_mode=json_mode,
        )

    def _live_complete(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
        json_mode: bool,
    ) -> str:
        client = self._get_live_client()
        messages = [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ]
        request_kwargs: dict[str, Any] = {
            "model": self.config.model_id,
            "temperature": self.config.temperature,
            "messages": messages,
        }
        if json_mode:
            request_kwargs["response_format"] = {"type": "json_object"}

        try:
            response = client.chat.completions.create(**request_kwargs)
        except Exception as exc:
            # Some local OpenAI-compatible servers reject response_format; retry once without it.
            if json_mode and "response_format" in request_kwargs:
                request_kwargs.pop("response_format", None)
                try:
                    response = client.chat.completions.create(**request_kwargs)
                except Exception as retry_exc:
                    raise LLMClientError(
                        f"Live LLM inference failed for model '{self.config.model_id}': "
                        f"{type(retry_exc).__name__}"
                    ) from retry_exc
            else:
                raise LLMClientError(
                    f"Live LLM inference failed for model '{self.config.model_id}': "
                    f"{type(exc).__name__}"
                ) from exc

        choices = getattr(response, "choices", None)
        if not choices:
            raise LLMClientError("Live LLM returned no choices.")
        content = getattr(choices[0].message, "content", None)
        if not isinstance(content, str):
            raise LLMClientError("Live LLM returned empty or non-text message content.")
        return content

    @staticmethod
    def _default_mock_complete(user_prompt: str, *, task: str) -> str:
        """Deterministic offline fallback when `LLM_MODE=mock` and no custom responder is set."""
        if task == "extract":
            # Delegate to rule-assisted extractor for deterministic offline extraction.
            from src.nlu.extractor import rule_assisted_extract

            utterance = _extract_utterance_from_prompt(user_prompt)
            session_context = _extract_session_context_from_prompt(user_prompt)
            result = rule_assisted_extract(utterance, session_context=session_context)
            return json.dumps(result.to_dict())

        return user_prompt


def _extract_utterance_from_prompt(user_prompt: str) -> str:
    """Extract the user utterance block from a structured extraction prompt."""
    marker = "USER_UTTERANCE:"
    if marker in user_prompt:
        after = user_prompt.split(marker, maxsplit=1)[1]
        return after.splitlines()[0].strip()
    return user_prompt.strip()


def _extract_session_context_from_prompt(user_prompt: str) -> dict[str, Any] | None:
    """Extract optional JSON session context from a structured extraction prompt."""
    marker = "SESSION_CONTEXT:"
    if marker not in user_prompt:
        return None
    after = user_prompt.split(marker, maxsplit=1)[1]
    raw_json = after.splitlines()[0].strip()
    try:
        parsed = json.loads(raw_json)
    except json.JSONDecodeError:
        return None
    return parsed if isinstance(parsed, dict) else None
