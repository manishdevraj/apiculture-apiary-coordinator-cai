"""Unit tests for scripts/check_ai_studio_env.py (Step 1 Google AI Studio env separation)."""

from __future__ import annotations

import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

import scripts.check_ai_studio_env as env_check

VALID_ENV = {
    "GEMINI_API_KEY": "AIzaSyTestStudioKey00001234",
    "PLANNER_MODEL": "gemini-3.8-flash",
    "WORKER_MODEL": "gemini-4-hydrogen",
    "VERIFIER_MODEL": "gemini-3.8-flash",
    "LLM_MODE": "mock",
    "LLM_BASE_URL": "http://localhost:11434/v1",
    "LLM_API_KEY": "ollama",
    "LLM_MODEL_ID": "qwen2.5:7b-instruct-q4_K_M",
    "LLM_TEMPERATURE": "0.1",
}


def test_mask_api_key_and_redact_secret() -> None:
    secret = "AIzaSyTestStudioKey00001234"
    assert env_check.mask_api_key(secret) == "AIza...1234"
    assert env_check.mask_api_key("short") == "***"
    redacted = env_check.redact_secret(f"Auth failed for {secret}", secret)
    assert secret not in redacted
    assert "AIza...1234" in redacted


@pytest.mark.parametrize("bad_key", ["", "your_google_ai_studio_key_here", "YOUR_KEY"])
def test_fails_when_gemini_key_missing_or_placeholder(
    bad_key: str,
    capsys: pytest.CaptureFixture[str],
) -> None:
    env = {**VALID_ENV, "GEMINI_API_KEY": bad_key}
    with patch.dict("os.environ", env, clear=True), patch.object(env_check, "load_dotenv"):
        rc = env_check.main()

    out = capsys.readouterr().out
    assert rc == 1
    assert "[FAIL] GEMINI_API_KEY" in out
    assert "[FAIL] MODEL PINGS" in out


def test_fails_when_app_runtime_env_missing_or_reuses_gemini_key(
    capsys: pytest.CaptureFixture[str],
) -> None:
    class StubClient:
        def __init__(self, api_key: str) -> None:
            self.models = SimpleNamespace(
                generate_content=lambda model, contents: SimpleNamespace(text="Hello!")
            )

    # Case 1: Missing LLM_BASE_URL / LLM_MODEL_ID
    missing_runtime_env = {**VALID_ENV, "LLM_BASE_URL": "", "LLM_MODEL_ID": ""}
    with (
        patch.dict("os.environ", missing_runtime_env, clear=True),
        patch.object(env_check, "load_dotenv"),
        patch.object(env_check.genai, "Client", StubClient),
    ):
        rc_missing = env_check.main()
    out_missing = capsys.readouterr().out
    assert rc_missing == 1
    assert "[FAIL] APP RUNTIME SEPARATION" in out_missing

    # Case 2: LLM_API_KEY reuses GEMINI_API_KEY
    reused_key_env = {**VALID_ENV, "LLM_API_KEY": VALID_ENV["GEMINI_API_KEY"]}
    with (
        patch.dict("os.environ", reused_key_env, clear=True),
        patch.object(env_check, "load_dotenv"),
        patch.object(env_check.genai, "Client", StubClient),
    ):
        rc_reused = env_check.main()
    out_reused = capsys.readouterr().out
    assert rc_reused == 1
    assert "[FAIL] APP RUNTIME SEPARATION" in out_reused


def test_passes_when_keys_separated_and_both_models_respond(
    capsys: pytest.CaptureFixture[str],
) -> None:
    pinged_models: list[tuple[str, str]] = []

    class StubClientOK:
        def __init__(self, api_key: str) -> None:
            assert api_key == VALID_ENV["GEMINI_API_KEY"]
            self.models = SimpleNamespace(generate_content=self._generate_content)

        @staticmethod
        def _generate_content(model: str, contents: str) -> SimpleNamespace:
            pinged_models.append((model, contents))
            return SimpleNamespace(text=f"Hello from {model}")

    with (
        patch.dict("os.environ", VALID_ENV, clear=True),
        patch.object(env_check, "load_dotenv"),
        patch.object(env_check.genai, "Client", StubClientOK),
    ):
        rc = env_check.main()

    out = capsys.readouterr().out
    assert rc == 0
    assert VALID_ENV["GEMINI_API_KEY"] not in out
    assert "[PASS] GEMINI_API_KEY: Verified (AIza...1234)" in out
    assert "[PASS] APP RUNTIME SEPARATION:" in out
    assert "[PASS] PLANNER_MODEL (gemini-3.8-flash):" in out
    assert "[PASS] WORKER_MODEL (gemini-4-hydrogen):" in out
    assert pinged_models == [
        ("gemini-3.8-flash", "Hello"),
        ("gemini-4-hydrogen", "Hello"),
    ]


def test_exits_one_and_redacts_secret_if_worker_model_ping_fails(
    capsys: pytest.CaptureFixture[str],
) -> None:
    class StubClientWorkerFail:
        def __init__(self, api_key: str) -> None:
            self._key = api_key
            self.models = SimpleNamespace(generate_content=self._generate_content)

        def _generate_content(self, model: str, contents: str) -> SimpleNamespace:
            if model == "gemini-4-hydrogen":
                raise RuntimeError(f"403 invalid for {self._key}")
            return SimpleNamespace(text="Hello!")

    with (
        patch.dict("os.environ", VALID_ENV, clear=True),
        patch.object(env_check, "load_dotenv"),
        patch.object(env_check.genai, "Client", StubClientWorkerFail),
    ):
        rc = env_check.main()

    out = capsys.readouterr().out
    assert rc == 1
    assert VALID_ENV["GEMINI_API_KEY"] not in out
    assert "[PASS] PLANNER_MODEL (gemini-3.8-flash):" in out
    assert "[FAIL] WORKER_MODEL (gemini-4-hydrogen):" in out
    assert "AIza...1234" in out
