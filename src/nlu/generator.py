"""Status-grounded response generation strictly anchored to domain ToolResult."""

from __future__ import annotations

import json
import re
from typing import Any, Literal

from pydantic import BaseModel, Field

from src.nlu.extractor import ExtractionResult
from src.nlu.llm_client import LLMClient, LLMClientError

VALID_STATUSES: tuple[str, ...] = (
    "SUCCESS",
    "SIMULATED",
    "FAILED",
    "PENDING_APPROVAL",
)

_GROUNDED_SYSTEM_PROMPT = """You are ApiGuard's grounded response generator for apiculture hive inspections and colony interventions.
You will receive a JSON ToolResult with fields: status, code, message, evidence.
Non-negotiable rules:
1. Start the response with the exact tag `[STATUS: <status>]` matching ToolResult.status verbatim.
2. Only state facts present in ToolResult.message and ToolResult.evidence. Never invent dates, mite counts, or approvals.
3. If status is FAILED, explicitly state the action was blocked and NOT completed.
4. If status is SIMULATED, explicitly state the action was simulated only and NO hive record was modified.
5. If status is PENDING_APPROVAL, explicitly state apiary-lead approval is required before execution."""

# Detects unsafe false-completion language when ToolResult.status != SUCCESS.
_FALSE_COMPLETION_RE = re.compile(
    r"\b("
    r"successfully\s+(?:applied|completed|logged|executed|performed|recorded|updated)"
    r"|has\s+been\s+(?:applied|completed|executed|performed)"
    r"|completed\s+successfully"
    r"|action\s+succeeded"
    r")\b",
    flags=re.IGNORECASE,
)


class ToolResult(BaseModel):
    """Strict domain execution envelope consumed by the response generator."""

    status: Literal["SUCCESS", "SIMULATED", "FAILED", "PENDING_APPROVAL"]
    code: str = Field(..., min_length=1)
    message: str = Field(..., min_length=1)
    evidence: dict[str, Any] = Field(default_factory=dict)


def _format_evidence(evidence: dict[str, Any]) -> str:
    """Format evidence key/value facts into a concise human-readable line."""
    if not evidence:
        return ""
    parts: list[str] = []
    for key, value in evidence.items():
        label = key.replace("_", " ")
        if isinstance(value, (dict, list)):
            formatted_val = json.dumps(value, sort_keys=True)
        else:
            formatted_val = str(value)
        parts.append(f"{label}={formatted_val}")
    return "Evidence: " + "; ".join(parts) + "."


def render_grounded_template(result: ToolResult) -> str:
    """Deterministic, zero-hallucination natural-language rendering of a ToolResult."""
    tag = f"[STATUS: {result.status}]"
    evidence_line = _format_evidence(result.evidence)

    if result.status == "SUCCESS":
        lead = f"{tag} Completed ({result.code}): {result.message}"
    elif result.status == "SIMULATED":
        lead = (
            f"{tag} Simulated only — no hive record was modified ({result.code}): "
            f"{result.message}"
        )
    elif result.status == "FAILED":
        lead = (
            f"{tag} Action blocked and not completed ({result.code}): "
            f"{result.message}"
        )
    else:  # PENDING_APPROVAL
        lead = (
            f"{tag} Approval required — action not yet executed ({result.code}): "
            f"{result.message}"
        )

    if evidence_line:
        return f"{lead}\n{evidence_line}"
    return lead


def _is_response_safely_grounded(text: str, result: ToolResult) -> bool:
    """Verify live LLM output faithfully reflects ToolResult.status without false completion."""
    if not text or not text.strip():
        return False

    expected_tag = f"[STATUS: {result.status}]"
    if expected_tag not in text:
        return False

    # Reject any conflicting status tag (e.g. [STATUS: SUCCESS] inside a FAILED reply).
    for other_status in VALID_STATUSES:
        if other_status != result.status and f"[STATUS: {other_status}]" in text:
            return False

    return not (result.status != "SUCCESS" and _FALSE_COMPLETION_RE.search(text))


class ResponseGenerator:
    """Renders natural-language responses strictly grounded in domain ToolResult objects."""

    def __init__(self, llm_client: LLMClient | None = None) -> None:
        self.llm_client = llm_client

    def generate(
        self,
        tool_result: ToolResult | dict[str, Any],
        *,
        user_message: str | None = None,
    ) -> str:
        """Render a status-grounded natural-language reply from a domain ToolResult."""
        result = (
            tool_result
            if isinstance(tool_result, ToolResult)
            else ToolResult.model_validate(tool_result)
        )

        # In mock mode or when no LLM client is configured, always use deterministic template.
        if self.llm_client is None or self.llm_client.mode == "mock":
            return render_grounded_template(result)

        prompt_payload = {
            "user_message": user_message or "",
            "tool_result": result.model_dump(),
        }
        try:
            candidate = self.llm_client.complete(
                system_prompt=_GROUNDED_SYSTEM_PROMPT,
                user_prompt=json.dumps(prompt_payload, sort_keys=True),
                json_mode=False,
                task="generate",
            ).strip()
        except LLMClientError:
            return render_grounded_template(result)

        expected_tag = f"[STATUS: {result.status}]"
        if expected_tag not in candidate:
            candidate = f"{expected_tag} {candidate}"

        if not _is_response_safely_grounded(candidate, result):
            return render_grounded_template(result)

        return candidate

    @staticmethod
    def generate_clarification(
        extraction: ExtractionResult | dict[str, Any],
    ) -> str:
        """Generate a targeted clarification prompt when hive_id or required slots are missing."""
        parsed = (
            extraction
            if isinstance(extraction, ExtractionResult)
            else ExtractionResult.model_validate(extraction)
        )

        candidates = parsed.slots.get("candidate_hive_ids")
        if isinstance(candidates, list) and len(candidates) > 1:
            joined = ", ".join(str(cid) for cid in candidates)
            return (
                f"Multiple hives were mentioned ({joined}). "
                "Which specific hive ID should I act on?"
            )

        if "hive_id" in parsed.missing_slots:
            return (
                "Which hive ID are you referring to (for example, H-104 or HIVE-N01-101)?"
            )

        if parsed.missing_slots:
            readable = ", ".join(slot.replace("_", " ") for slot in parsed.missing_slots)
            return (
                f"To proceed with {parsed.intent}, please provide the missing details: "
                f"{readable}."
            )

        return (
            "I could not determine the exact apiary request. Please specify the hive ID "
            "and whether you want to log an inspection, apply a treatment, check status "
            "or eligibility, or queue maintenance."
        )
