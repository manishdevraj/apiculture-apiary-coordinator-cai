"""Step 4 Status-Grounded Response Generator & Anti-Hallucination Gate (Member 2).

Renders natural-language responses strictly anchored to the domain engine's `ToolResult`
(`status`, `action`, `code`, `message`, `evidence`). Enforces explicit status badges
(`[STATUS: SUCCESS]`, `[STATUS: SIMULATED]`, `[STATUS: FAILED]`, `[STATUS: PENDING_APPROVAL]`)
and a deterministic post-generation anti-hallucination verifier (`_verify_grounding`) so
blocked, simulated, or approval-gated actions are never falsely reported as completed.
"""

from __future__ import annotations

import json
import re
import time
from typing import Any

from src.nlu import GeneratedResponse, TelemetryRecord, ToolResult
from src.nlu.llm_client import LLMClient, LLMClientError

VALID_STATUSES: tuple[str, ...] = (
    "SUCCESS",
    "SIMULATED",
    "FAILED",
    "PENDING_APPROVAL",
)

# Evidence keys prioritized first in deterministic fallback output for readability.
_PRIORITY_EVIDENCE_KEYS: tuple[str, ...] = (
    "hive_id",
    "yard",
    "treatment_agent",
    "elapsed_days",
    "required_cooldown_days",
    "earliest_eligible_date",
    "honey_supers_on",
    "apiary_lead_approved",
)

_GROUNDED_SYSTEM_PROMPT = """You are ApiGuard's grounded response generator for apiculture hive inspections and colony interventions.
You will receive a JSON ToolResult with fields: status, action, code, message, evidence.
Non-negotiable rules:
1. Begin the reply with the exact badge `[STATUS: <status>]` matching ToolResult.status verbatim.
2. Only state facts present in ToolResult.message and ToolResult.evidence. Never invent dates, mite counts, or approvals.
3. If status is FAILED, explicitly state the action was blocked and NOT completed.
4. If status is SIMULATED, explicitly state this was a dry-run simulation and NO hive record was modified.
5. If status is PENDING_APPROVAL, explicitly state apiary-lead approval is required and the action has NOT been executed."""

# Deterministic false-completion phrases disallowed whenever status != "SUCCESS".
_FALSE_COMPLETION_RE = re.compile(
    r"\b("
    r"successfully\s+applied"
    r"|treatment\s+applied"
    r"|has\s+been\s+applied"
    r"|completed\s+successfully"
    r"|intervention\s+completed"
    r"|successfully\s+completed"
    r"|applied\s+successfully"
    r"|has\s+been\s+completed"
    r")\b",
    flags=re.IGNORECASE,
)


def _verify_grounding(text: str, status: str) -> bool:
    """Deterministically verify response text matches `status` without false completion."""
    if status not in VALID_STATUSES:
        return False
    if not isinstance(text, str) or not text.strip():
        return False

    expected_badge = f"[STATUS: {status}]"
    if expected_badge not in text:
        return False

    # Reject any conflicting status badge (e.g. [STATUS: SUCCESS] inside a FAILED reply).
    for other_status in VALID_STATUSES:
        if other_status != status and f"[STATUS: {other_status}]" in text:
            return False

    return not (status != "SUCCESS" and _FALSE_COMPLETION_RE.search(text))


def _format_evidence(evidence: dict[str, Any]) -> str:
    """Format evidence facts deterministically, placing key apiculture fields first."""
    if not evidence:
        return ""

    ordered_keys: list[str] = [k for k in _PRIORITY_EVIDENCE_KEYS if k in evidence]
    for key in evidence:
        if key not in ordered_keys:
            ordered_keys.append(key)

    parts: list[str] = []
    for key in ordered_keys:
        value = evidence[key]
        if isinstance(value, (dict, list)):
            rendered_val = json.dumps(value, sort_keys=True)
        else:
            rendered_val = str(value)
        parts.append(f"{key}={rendered_val}")
    return "Evidence: " + ", ".join(parts) + "."


def _render_grounded_fallback(tool_result: ToolResult) -> str:
    """Render a deterministic, zero-hallucination response grounded in `ToolResult`."""
    badge = f"[STATUS: {tool_result.status}]"
    evidence_line = _format_evidence(tool_result.evidence)

    if tool_result.status == "SUCCESS":
        lead = (
            f"{badge} {tool_result.action} completed ({tool_result.code}): "
            f"{tool_result.message}"
        )
    elif tool_result.status == "SIMULATED":
        lead = (
            f"{badge} Simulation only — no hive record was modified "
            f"({tool_result.action} / {tool_result.code}): {tool_result.message}"
        )
    elif tool_result.status == "FAILED":
        lead = (
            f"{badge} Action blocked and not completed "
            f"({tool_result.action} / {tool_result.code}): {tool_result.message}"
        )
    else:  # PENDING_APPROVAL
        lead = (
            f"{badge} Approval required — action not yet executed "
            f"({tool_result.action} / {tool_result.code}): {tool_result.message}"
        )

    if evidence_line:
        return f"{lead}\n{evidence_line}"
    return lead


class ResponseGenerator:
    """Generates status-grounded responses protected by a deterministic anti-hallucination gate."""

    def __init__(self, llm_client: LLMClient | None = None) -> None:
        self.llm_client = llm_client or LLMClient()

    def generate(
        self,
        tool_result: ToolResult,
        user_context: dict[str, Any] | None = None,
    ) -> GeneratedResponse:
        """Render a `GeneratedResponse` strictly grounded in `tool_result`."""
        if not isinstance(tool_result, ToolResult):
            tool_result = ToolResult.model_validate(tool_result)

        if tool_result.status not in VALID_STATUSES:
            raise ValueError(
                f"Invalid ToolResult status '{tool_result.status}'. "
                f"Expected one of {VALID_STATUSES}."
            )

        start = time.perf_counter()
        has_custom_mock = getattr(self.llm_client, "_mock_responder", None) is not None

        # Default offline mock mode renders deterministically with zero network calls.
        if self.llm_client.mode == "mock" and not has_custom_mock:
            text = _render_grounded_fallback(tool_result)
            latency_ms = round((time.perf_counter() - start) * 1000.0, 3)
            telemetry = TelemetryRecord(
                model_id=self.llm_client.model_id,
                mode=self.llm_client.mode,
                latency_ms=latency_ms,
                json_repaired=False,
            )
            return GeneratedResponse(
                text=text,
                status=tool_result.status,
                telemetry=telemetry,
            )

        # Live mode (or injected mock responder) runs LLM phrasing through anti-hallucination gate.
        user_prompt = json.dumps(
            {
                "tool_result": tool_result.model_dump(),
                "user_context": user_context or {},
            },
            sort_keys=True,
        )
        try:
            candidate, telemetry = self.llm_client.complete(
                system_prompt=_GROUNDED_SYSTEM_PROMPT,
                user_prompt=user_prompt,
                json_mode=False,
            )
        except LLMClientError:
            latency_ms = round((time.perf_counter() - start) * 1000.0, 3)
            telemetry = TelemetryRecord(
                model_id=self.llm_client.model_id,
                mode=self.llm_client.mode,
                latency_ms=latency_ms,
                json_repaired=False,
            )
            return GeneratedResponse(
                text=_render_grounded_fallback(tool_result),
                status=tool_result.status,
                telemetry=telemetry,
            )

        candidate_clean = candidate.strip()
        expected_badge = f"[STATUS: {tool_result.status}]"
        has_any_badge = any(f"[STATUS: {st}]" in candidate_clean for st in VALID_STATUSES)
        if candidate_clean and not has_any_badge:
            candidate_clean = f"{expected_badge} {candidate_clean}"

        if not _verify_grounding(candidate_clean, tool_result.status):
            final_text = _render_grounded_fallback(tool_result)
        else:
            final_text = candidate_clean

        return GeneratedResponse(
            text=final_text,
            status=tool_result.status,
            telemetry=telemetry,
        )
