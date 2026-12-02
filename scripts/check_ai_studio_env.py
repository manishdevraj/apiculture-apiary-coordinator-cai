#!/usr/bin/env python3
"""Verify Step 1 environment separation for the Google AI Studio Planner-Worker-Verifier pipeline.

Checks:
1. Loads `.env` and verifies `GEMINI_API_KEY` is present and not a placeholder (`your_...`).
2. Verifies `LLM_BASE_URL` and `LLM_MODEL_ID` are configured separately from `GEMINI_API_KEY`.
3. Sends a lightweight `Hello` ping to `PLANNER_MODEL` and `WORKER_MODEL` via `google-genai`.
4. Exits with code 0 only if every check passes; otherwise exits with code 1.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

from dotenv import load_dotenv
from google import genai

DEFAULT_PLANNER_MODEL = "gemini-3.8-flash"
DEFAULT_WORKER_MODEL = "gemini-4-hydrogen"


def mask_api_key(api_key: str) -> str:
    """Return a safely masked key preview such as `AIza...XXXX`."""
    cleaned = api_key.strip()
    if len(cleaned) < 8:
        return "***"
    return f"{cleaned[:4]}...{cleaned[-4:]}"


def redact_secret(text: str, secret: str) -> str:
    """Ensure the raw API key never appears in diagnostic output."""
    if secret and secret in text:
        return text.replace(secret, mask_api_key(secret))
    return text


def ping_model(client: genai.Client, model_name: str, api_key: str) -> tuple[bool, str]:
    """Send a lightweight `Hello` ping to a Gemini model and report status."""
    try:
        response = client.models.generate_content(
            model=model_name,
            contents="Hello",
        )
        reply = (getattr(response, "text", None) or "").strip()
        if not reply:
            return False, "Model returned an empty response."
        preview = reply.splitlines()[0][:80]
        return True, f"Responded ({preview!r})"
    except Exception as exc:  # noqa: BLE001
        safe_msg = redact_secret(str(exc), api_key)
        return False, f"{type(exc).__name__}: {safe_msg}"


def main() -> int:
    repo_root = Path(__file__).resolve().parents[1]
    env_path = repo_root / ".env"
    load_dotenv(dotenv_path=env_path, override=False)

    all_passed = True

    # 1. Verify GEMINI_API_KEY is present and not a placeholder.
    gemini_api_key = os.getenv("GEMINI_API_KEY", "").strip()
    if not gemini_api_key or gemini_api_key.lower().startswith("your_"):
        print(
            "[FAIL] GEMINI_API_KEY: Missing or still set to a placeholder "
            "(must not be empty or start with 'your_')."
        )
        all_passed = False
    else:
        print(f"[PASS] GEMINI_API_KEY: Verified ({mask_api_key(gemini_api_key)})")

    # 2. Verify ApiGuard app runtime LLM settings are configured independently.
    llm_base_url = os.getenv("LLM_BASE_URL", "").strip()
    llm_model_id = os.getenv("LLM_MODEL_ID", "").strip()
    llm_api_key = os.getenv("LLM_API_KEY", "").strip()

    if not llm_base_url or not llm_model_id:
        print(
            "[FAIL] APP RUNTIME SEPARATION: Both LLM_BASE_URL and LLM_MODEL_ID "
            "must be set independently in .env."
        )
        all_passed = False
    elif gemini_api_key and llm_api_key == gemini_api_key:
        print(
            "[FAIL] APP RUNTIME SEPARATION: LLM_API_KEY matches GEMINI_API_KEY; "
            "keep app runtime credentials separate from Google AI Studio."
        )
        all_passed = False
    else:
        print(
            "[PASS] APP RUNTIME SEPARATION: "
            f"LLM_BASE_URL={llm_base_url} | LLM_MODEL_ID={llm_model_id}"
        )

    # Stop before live pings if GEMINI_API_KEY is missing/placeholder.
    if not gemini_api_key or gemini_api_key.lower().startswith("your_"):
        print("[FAIL] MODEL PINGS: Skipped because GEMINI_API_KEY is invalid.")
        return 1

    # 3. Ping PLANNER_MODEL and WORKER_MODEL using the official google-genai SDK.
    planner_model = os.getenv("PLANNER_MODEL", DEFAULT_PLANNER_MODEL).strip() or DEFAULT_PLANNER_MODEL
    worker_model = os.getenv("WORKER_MODEL", DEFAULT_WORKER_MODEL).strip() or DEFAULT_WORKER_MODEL

    client = genai.Client(api_key=gemini_api_key)
    for env_var, model_name in (
        ("PLANNER_MODEL", planner_model),
        ("WORKER_MODEL", worker_model),
    ):
        ok, detail = ping_model(client, model_name, gemini_api_key)
        status_tag = "PASS" if ok else "FAIL"
        print(f"[{status_tag}] {env_var} ({model_name}): {detail}")
        if not ok:
            all_passed = False

    return 0 if all_passed else 1


if __name__ == "__main__":
    sys.exit(main())
