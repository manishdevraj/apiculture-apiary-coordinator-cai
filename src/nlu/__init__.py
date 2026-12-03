"""Frozen shared contracts and Step 1 exports for Group 58 ApiGuard NLU (Member 2)."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field


class PreprocessedInput(BaseModel):
    """Frozen output of input sanitization, normalization, and prompt-injection checks."""

    model_config = ConfigDict(frozen=True)

    raw_text: str
    normalized_text: str
    detected_hive_ids: list[str] = Field(default_factory=list)
    detected_yard: str | None = None
    canonical_agents: list[str] = Field(default_factory=list)
    resolved_dates: list[str] = Field(default_factory=list)
    blocked: bool = False
    block_reason: str | None = None


class ExtractedAction(BaseModel):
    """Single structured intent and slot payload extracted from user text."""

    model_config = ConfigDict(frozen=True)

    intent: str
    slots: dict[str, Any] = Field(default_factory=dict)


class ExtractionResult(BaseModel):
    """Frozen NLU extraction result supporting one or more actions plus ambiguity flags."""

    model_config = ConfigDict(frozen=True)

    actions: list[ExtractedAction] = Field(default_factory=list)
    ambiguity_flag: bool = False
    missing_slots: list[str] = Field(default_factory=list)
    clarification_reason: str | None = None


class ToolResult(BaseModel):
    """Strict domain execution envelope shared across dialogue, domain, NLU, and API."""

    model_config = ConfigDict(frozen=True)

    status: Literal["SUCCESS", "SIMULATED", "FAILED", "PENDING_APPROVAL"]
    action: str
    code: str
    message: str
    evidence: dict[str, Any] = Field(default_factory=dict)


class TelemetryRecord(BaseModel):
    """Inference telemetry captured for auditing latency, mode, and JSON repair events."""

    model_config = ConfigDict(frozen=True)

    model_id: str
    mode: str
    latency_ms: float
    json_repaired: bool = False


class GeneratedResponse(BaseModel):
    """Frozen grounded response payload emitted by the response generator."""

    model_config = ConfigDict(frozen=True)

    text: str
    status: str
    telemetry: TelemetryRecord | None = None


from src.nlu.extractor import IntentSlotExtractor
from src.nlu.generator import ResponseGenerator
from src.nlu.llm_client import LLMClient, LLMClientError
from src.nlu.preprocessor import preprocess_input

__all__ = [
    "ExtractedAction",
    "ExtractionResult",
    "GeneratedResponse",
    "IntentSlotExtractor",
    "LLMClient",
    "LLMClientError",
    "PreprocessedInput",
    "ResponseGenerator",
    "TelemetryRecord",
    "ToolResult",
    "preprocess_input",
]
