"""Unit tests for ApiGuard NLU module (Member 2)."""

from __future__ import annotations

import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
from pydantic import ValidationError

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from src.nlu import (
    DEFAULT_MAX_INPUT_LENGTH,
    ExtractionResult,
    InputValidationError,
    IntentSlotExtractor,
    LLMClient,
    LLMClientError,
    LLMConfig,
    ResponseGenerator,
    ToolResult,
    normalize_hive_id,
    preprocess_input,
    repair_and_parse_json,
)

# ---------------------------------------------------------------------------
# 1. Preprocessor tests
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("raw_text", "expected_normalized", "expected_ids"),
    [
        ("Inspect hive 104 today", "Inspect H-104 today", ["H-104"]),
        ("Apply oxalic acid to h104", "Apply oxalic acid to H-104", ["H-104"]),
        ("Check status for H 104", "Check status for H-104", ["H-104"]),
        ("Queue requeening on Hive #104", "Queue requeening on H-104", ["H-104"]),
        ("Log mite count for h_07", "Log mite count for H-07", ["H-07"]),
        (
            "Compare hive 104 and H 105",
            "Compare H-104 and H-105",
            ["H-104", "H-105"],
        ),
        (
            "Inspect hive-n01-101 for varroa",
            "Inspect HIVE-N01-101 for varroa",
            ["HIVE-N01-101"],
        ),
        (
            "Wait 24h after pH 4 wash on h104",
            "Wait 24h after pH 4 wash on H-104",
            ["H-104"],
        ),
    ],
)
def test_preprocess_normalizes_hive_ids(
    raw_text: str,
    expected_normalized: str,
    expected_ids: list[str],
) -> None:
    result = preprocess_input(raw_text)
    assert result.normalized_text == expected_normalized
    assert result.detected_hive_ids == expected_ids


def test_normalize_single_hive_id() -> None:
    assert normalize_hive_id("hive 104") == "H-104"
    assert normalize_hive_id("h104") == "H-104"
    assert normalize_hive_id("H 104") == "H-104"
    assert normalize_hive_id("hive-v02-201") == "HIVE-V02-201"


def test_preprocess_trims_and_strips_control_chars() -> None:
    raw = "  \x00\u200bCheck\t\n  hive   104 \x07  "
    result = preprocess_input(raw)
    assert result.normalized_text == "Check H-104"
    assert result.detected_hive_ids == ["H-104"]


@pytest.mark.parametrize("bad_input", ["", "   \t\n  ", "\x00\u200b"])
def test_preprocess_rejects_empty_input(bad_input: str) -> None:
    with pytest.raises(InputValidationError) as exc_info:
        preprocess_input(bad_input)
    assert exc_info.value.code == "EMPTY_INPUT"


def test_preprocess_rejects_overlong_input() -> None:
    too_long = "a" * (DEFAULT_MAX_INPUT_LENGTH + 1)
    with pytest.raises(InputValidationError) as exc_info:
        preprocess_input(too_long)
    assert exc_info.value.code == "INPUT_TOO_LONG"


def test_preprocess_rejects_non_string_input() -> None:
    with pytest.raises(InputValidationError) as exc_info:
        preprocess_input(None)  # type: ignore[arg-type]
    assert exc_info.value.code == "INVALID_INPUT"


# ---------------------------------------------------------------------------
# 2. LLM client configuration & mode tests
# ---------------------------------------------------------------------------


def test_llm_config_reads_environment_variables(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LLM_BASE_URL", "http://prayogshala.local:8000/v1")
    monkeypatch.setenv("LLM_API_KEY", "test-key-placeholder")
    monkeypatch.setenv("LLM_MODEL_ID", "qwen2.5:7b-instruct")
    monkeypatch.setenv("LLM_TEMPERATURE", "0.2")
    monkeypatch.setenv("LLM_MODE", "live")

    cfg = LLMConfig.from_env(load_dotenv_file=False)
    assert cfg.base_url == "http://prayogshala.local:8000/v1"
    assert cfg.api_key == "test-key-placeholder"
    assert cfg.model_id == "qwen2.5:7b-instruct"
    assert cfg.temperature == pytest.approx(0.2)
    assert cfg.mode == "live"


def test_llm_config_rejects_invalid_mode(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LLM_MODE", "invalid_mode")
    with pytest.raises(ValueError, match="Invalid LLM_MODE"):
        LLMConfig.from_env(load_dotenv_file=False)


def test_llm_client_live_mode_retries_without_response_format() -> None:
    calls: list[dict] = []

    class StubCompletions:
        def create(self, **kwargs):
            calls.append(dict(kwargs))
            if "response_format" in kwargs:
                raise RuntimeError("response_format unsupported")
            msg = SimpleNamespace(content='{"intent": "QUERY_HIVE_STATUS", "slots": {"hive_id": "H-104"}}')
            return SimpleNamespace(choices=[SimpleNamespace(message=msg)])

    stub_openai = SimpleNamespace(chat=SimpleNamespace(completions=StubCompletions()))
    cfg = LLMConfig(
        base_url="http://localhost:11434/v1",
        api_key="ollama",
        model_id="qwen2.5:7b-instruct-q4_K_M",
        temperature=0.1,
        mode="live",
    )
    client = LLMClient(config=cfg, openai_client=stub_openai)
    raw = client.complete("sys", "user", json_mode=True)
    assert '"QUERY_HIVE_STATUS"' in raw
    assert len(calls) == 2
    assert "response_format" in calls[0]
    assert "response_format" not in calls[1]


# ---------------------------------------------------------------------------
# 3. Extractor & malformed JSON recovery tests
# ---------------------------------------------------------------------------


def _mock_client(responder=None) -> LLMClient:
    cfg = LLMConfig(
        base_url="http://localhost:11434/v1",
        api_key="",
        model_id="qwen2.5:7b-instruct-q4_K_M",
        temperature=0.1,
        mode="mock",
    )
    return LLMClient(config=cfg, mock_responder=responder)


def test_extractor_all_five_intents_in_mock_mode() -> None:
    extractor = IntentSlotExtractor(llm_client=_mock_client())

    # 1. LOG_INSPECTION
    r1 = extractor.extract(
        "Log inspection for hive 104 on 2026-11-30: queen sighted, solid brood, varroa mite count 3.2, honey supers on."
    )
    assert r1.intent == "LOG_INSPECTION"
    assert r1.slots["hive_id"] == "H-104"
    assert r1.slots["inspection_date"] == "2026-11-30"
    assert r1.slots["queen_status"] == "SIGHTED"
    assert r1.slots["brood_pattern"] == "SOLID"
    assert r1.slots["varroa_mite_count"] == pytest.approx(3.2)
    assert r1.slots["honey_supers_on"] is True
    assert r1.ambiguity_flag is False
    assert r1.missing_slots == []

    # 2. APPLY_TREATMENT
    r2 = extractor.extract("Apply amitraz strips to h104 on 2026-12-01")
    assert r2.intent == "APPLY_TREATMENT"
    assert r2.slots["hive_id"] == "H-104"
    assert r2.slots["treatment_agent"] == "AMITRAZ"
    assert r2.slots["treatment_date"] == "2026-12-01"
    assert r2.ambiguity_flag is False
    assert r2.missing_slots == []

    # 3. QUERY_HIVE_STATUS
    r3 = extractor.extract("Show current status for H 104")
    assert r3.intent == "QUERY_HIVE_STATUS"
    assert r3.slots["hive_id"] == "H-104"
    assert r3.ambiguity_flag is False
    assert r3.missing_slots == []

    # 4. QUERY_ELIGIBILITY
    r4 = extractor.extract("Is hive 104 eligible for formic acid treatment?")
    assert r4.intent == "QUERY_ELIGIBILITY"
    assert r4.slots["hive_id"] == "H-104"
    assert r4.slots["treatment_agent"] == "FORMIC_ACID"
    assert r4.ambiguity_flag is False
    assert r4.missing_slots == []

    # 5. QUEUE_MAINTENANCE
    r5 = extractor.extract("Queue requeening for hive-v02-201")
    assert r5.intent == "QUEUE_MAINTENANCE"
    assert r5.slots["hive_id"] == "HIVE-V02-201"
    assert r5.slots["intervention_type"] == "REQUEENING"
    assert r5.ambiguity_flag is False
    assert r5.missing_slots == []


def test_extractor_flags_ambiguity_and_respects_session_context() -> None:
    extractor = IntentSlotExtractor(llm_client=_mock_client())

    ambiguous = extractor.extract("Apply oxalic acid to the hive")
    assert ambiguous.intent == "APPLY_TREATMENT"
    assert ambiguous.ambiguity_flag is True
    assert "hive_id" in ambiguous.missing_slots

    resolved = extractor.extract(
        "Apply oxalic acid to the hive",
        session_context={"hive_id": "H-104"},
    )
    assert resolved.intent == "APPLY_TREATMENT"
    assert resolved.ambiguity_flag is False
    assert resolved.missing_slots == []


@pytest.mark.parametrize(
    "malformed_payload",
    [
        # Markdown fenced JSON
        '```json\n{"intent": "APPLY_TREATMENT", "slots": {"hive_id": "h104", "treatment_agent": "OXALIC_ACID"}, "ambiguity_flag": false, "missing_slots": []}\n```',
        # Conversational prose around JSON + trailing commas
        'Sure! Here is the structured extraction:\n{"intent": "APPLY_TREATMENT", "slots": {"hive_id": "hive 104", "treatment_agent": "OXALIC_ACID",}, "ambiguity_flag": false,}\nLet me know if you need more!',
        # Python single-quoted dict style
        "{'intent': 'APPLY_TREATMENT', 'slots': {'hive_id': 'H 104', 'treatment_agent': 'OXALIC_ACID'}, 'ambiguity_flag': False, 'missing_slots': []}",
        # Truncated JSON missing closing braces
        '{"intent": "APPLY_TREATMENT", "slots": {"hive_id": "H-104", "treatment_agent": "OXALIC_ACID"',
    ],
)
def test_extractor_recovers_from_malformed_llm_json(malformed_payload: str) -> None:
    client = _mock_client(responder=lambda _sys, _usr, _task: malformed_payload)
    extractor = IntentSlotExtractor(llm_client=client)

    result = extractor.extract("Apply oxalic acid to hive 104")
    assert result.intent == "APPLY_TREATMENT"
    assert result.slots["hive_id"] == "H-104"
    assert result.slots["treatment_agent"] == "OXALIC_ACID"
    assert result.ambiguity_flag is False
    assert result.missing_slots == []


def test_extractor_falls_back_when_llm_returns_unparseable_garbage() -> None:
    client = _mock_client(responder=lambda _sys, _usr, _task: "Sorry, {{{ not valid json at all")
    extractor = IntentSlotExtractor(llm_client=client)

    result = extractor.extract("Is h104 eligible for thymol?")
    assert result.intent == "QUERY_ELIGIBILITY"
    assert result.slots["hive_id"] == "H-104"
    assert result.slots["treatment_agent"] == "THYMOL"
    assert result.ambiguity_flag is False


def test_repair_and_parse_json_returns_none_on_empty_or_non_json() -> None:
    assert repair_and_parse_json("") is None
    assert repair_and_parse_json("no braces here") is None


# ---------------------------------------------------------------------------
# 4. Grounded response generator tests
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("status", "code", "message", "evidence", "required_phrase"),
    [
        (
            "SUCCESS",
            "INSPECTION_LOGGED",
            "Inspection recorded for H-104.",
            {"hive_id": "H-104", "varroa_mite_count": 3.2},
            "[STATUS: SUCCESS]",
        ),
        (
            "SIMULATED",
            "DRY_RUN_TREATMENT",
            "Oxalic acid dry-run passed eligibility checks for H-104.",
            {"hive_id": "H-104", "persisted": False},
            "[STATUS: SIMULATED]",
        ),
        (
            "FAILED",
            "HONEY_SUPER_CONTAMINATION",
            "AMITRAZ cannot be applied to H-104 while honey supers are on.",
            {"hive_id": "H-104", "honey_supers_on": True},
            "[STATUS: FAILED]",
        ),
        (
            "PENDING_APPROVAL",
            "APIARY_LEAD_REQUIRED",
            "REQUEENING for HIVE-V02-201 requires apiary-lead sign-off.",
            {"hive_id": "HIVE-V02-201", "apiary_lead_approved": False},
            "[STATUS: PENDING_APPROVAL]",
        ),
    ],
)
def test_generator_surfaces_explicit_status_and_evidence(
    status: str,
    code: str,
    message: str,
    evidence: dict,
    required_phrase: str,
) -> None:
    generator = ResponseGenerator()
    tool_result = ToolResult(
        status=status,  # type: ignore[arg-type]
        code=code,
        message=message,
        evidence=evidence,
    )

    reply = generator.generate(tool_result)
    assert reply.startswith(required_phrase)
    assert code in reply
    assert message in reply
    assert "Evidence:" in reply

    if status == "SIMULATED":
        assert "no hive record was modified" in reply.lower()
    elif status == "FAILED":
        assert "blocked" in reply.lower()
    elif status == "PENDING_APPROVAL":
        assert "approval required" in reply.lower()


def test_tool_result_rejects_invalid_status() -> None:
    with pytest.raises(ValidationError):
        ToolResult(
            status="DONE",  # type: ignore[arg-type]
            code="INVALID",
            message="Should fail validation.",
        )


def test_generator_blocks_live_llm_false_completion_hallucination() -> None:
    # Simulate a live LLM falsely claiming a blocked/failed treatment succeeded.
    class HallucinatingLiveClient(LLMClient):
        def complete(self, system_prompt: str, user_prompt: str, **kwargs) -> str:
            return "[STATUS: SUCCESS] AMITRAZ has been successfully applied to H-104!"

    cfg = LLMConfig(
        base_url="http://localhost:11434/v1",
        api_key="ollama",
        model_id="qwen2.5:7b-instruct-q4_K_M",
        temperature=0.1,
        mode="live",
    )
    generator = ResponseGenerator(llm_client=HallucinatingLiveClient(config=cfg))
    blocked_result = ToolResult(
        status="FAILED",
        code="COOLDOWN_ACTIVE",
        message="FORMIC_ACID blocked on H-104: 9 days remaining in cooldown interval.",
        evidence={"hive_id": "H-104", "remaining_days": 9},
    )

    reply = generator.generate(blocked_result)
    assert reply.startswith("[STATUS: FAILED]")
    assert "[STATUS: SUCCESS]" not in reply
    assert "successfully applied" not in reply.lower()
    assert "COOLDOWN_ACTIVE" in reply
    assert "remaining days=9" in reply


def test_generator_falls_back_cleanly_on_live_llm_error() -> None:
    class FailingLiveClient(LLMClient):
        def complete(self, system_prompt: str, user_prompt: str, **kwargs) -> str:
            raise LLMClientError("connection timeout")

    cfg = LLMConfig(
        base_url="http://localhost:11434/v1",
        api_key="ollama",
        model_id="qwen2.5:7b-instruct-q4_K_M",
        temperature=0.1,
        mode="live",
    )
    generator = ResponseGenerator(llm_client=FailingLiveClient(config=cfg))
    simulated = ToolResult(
        status="SIMULATED",
        code="SIMULATED_TREATMENT",
        message="Simulated OXALIC_ACID on H-104.",
        evidence={"hive_id": "H-104"},
    )
    reply = generator.generate(simulated)
    assert reply.startswith("[STATUS: SIMULATED]")
    assert "no hive record was modified" in reply.lower()


def test_generator_clarification_prompts() -> None:
    missing_hive = ExtractionResult(
        intent="APPLY_TREATMENT",
        slots={"treatment_agent": "OXALIC_ACID"},
        ambiguity_flag=True,
        missing_slots=["hive_id"],
    )
    prompt = ResponseGenerator.generate_clarification(missing_hive)
    assert "hive id" in prompt.lower()

    multi_hive = ExtractionResult(
        intent="QUERY_HIVE_STATUS",
        slots={"candidate_hive_ids": ["H-104", "H-105"]},
        ambiguity_flag=True,
        missing_slots=["hive_id"],
    )
    multi_prompt = ResponseGenerator.generate_clarification(multi_hive)
    assert "H-104" in multi_prompt and "H-105" in multi_prompt
