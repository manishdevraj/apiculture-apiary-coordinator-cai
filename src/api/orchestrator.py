"""Turn orchestration, session slot persistence, and domain dispatch for ApiGuard API.

This module is intentionally decoupled from Flask HTTP transport (`src/api/routes.py`)
so dialogue coordination can be tested and invoked independently of web routing.
"""

from __future__ import annotations

import inspect
import json
import os
import re
import tempfile
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Protocol, runtime_checkable

from dotenv import load_dotenv

from src.dialogue import DialogueSessionManager
from src.nlu import (
    IntentSlotExtractor,
    LLMClient,
    PreprocessedInput,
    ResponseGenerator,
    ToolResult,
    preprocess_input,
)

REPO_ROOT = Path(__file__).resolve().parents[2]

RETAINED_SLOT_KEYS: tuple[str, ...] = (
    "hive_id",
    "apiary_id",
    "yard",
    "inspection_date",
    "brood_pattern",
    "queen_status",
    "varroa_mite_count",
    "honey_supers_on",
    "intervention_type",
    "treatment_agent",
    "treatment_date",
    "apiary_lead_approved",
    "notes",
)


@dataclass(frozen=True)
class ApiConfig:
    """Runtime settings for the ApiGuard Flask API and JSON persistence."""

    state_json_path: Path
    seed_data_path: Path
    app_env: str = "development"
    flask_port: int = 5000

    @classmethod
    def from_env(cls, *, load_dotenv_file: bool = True) -> ApiConfig:
        """Load API and persistence configuration from `.env` and environment variables."""
        if load_dotenv_file:
            load_dotenv(dotenv_path=REPO_ROOT / ".env", override=False)

        raw_state = os.getenv("STATE_JSON_PATH", "data/state.json").strip() or "data/state.json"
        raw_seed = (
            os.getenv("SEED_DATA_PATH", "data/seed_apiary_hives.json").strip()
            or "data/seed_apiary_hives.json"
        )
        app_env = os.getenv("APP_ENV", os.getenv("FLASK_ENV", "development")).strip() or "development"

        raw_port = os.getenv("FLASK_PORT", "5000").strip() or "5000"
        try:
            flask_port = int(raw_port)
        except ValueError as exc:
            raise ValueError(f"Invalid FLASK_PORT '{raw_port}'.") from exc

        return cls(
            state_json_path=_resolve_repo_path(raw_state),
            seed_data_path=_resolve_repo_path(raw_seed),
            app_env=app_env,
            flask_port=flask_port,
        )


def _resolve_repo_path(raw_path: str) -> Path:
    path = Path(raw_path)
    return path if path.is_absolute() else (REPO_ROOT / path)


def normalize_hive_id(raw_id: str) -> str:
    """Normalize a single hive ID via M2's `preprocess_input`."""
    cleaned = raw_id.strip()
    if not cleaned:
        return ""
    preprocessed = preprocess_input(cleaned)
    if preprocessed.detected_hive_ids:
        return preprocessed.detected_hive_ids[0]
    return cleaned.upper()


def normalize_extracted_slots(
    raw_slots: dict[str, Any],
    preprocessed: PreprocessedInput | None = None,
) -> dict[str, Any]:
    """Normalize M2 extracted slots to match DialogueSessionManager and domain conventions."""
    normalized: dict[str, Any] = {
        k: v for k, v in raw_slots.items() if v is not None
    }

    if "maintenance_action" in normalized and "intervention_type" not in normalized:
        normalized["intervention_type"] = str(normalized["maintenance_action"]).strip().upper()

    for upper_key in ("treatment_agent", "intervention_type", "brood_pattern", "queen_status"):
        val = normalized.get(upper_key)
        if isinstance(val, str) and val.strip():
            normalized[upper_key] = val.strip().upper()

    if isinstance(normalized.get("hive_id"), str) and normalized["hive_id"].strip():
        normalized["hive_id"] = normalize_hive_id(normalized["hive_id"])
    elif preprocessed is not None:
        if len(preprocessed.detected_hive_ids) == 1 and "hive_id" not in normalized:
            normalized["hive_id"] = preprocessed.detected_hive_ids[0]
        elif len(preprocessed.detected_hive_ids) > 1:
            normalized["candidate_hive_ids"] = list(preprocessed.detected_hive_ids)

    return normalized


def _utc_now_iso() -> str:
    return datetime.now(UTC).isoformat()


@runtime_checkable
class SessionStoreProtocol(Protocol):
    """Persistence contract for multi-turn session state."""

    def get_session(self, session_id: str) -> dict[str, Any] | None: ...

    def save_session(self, session_id: str, session_data: dict[str, Any]) -> None: ...

    def delete_session(self, session_id: str) -> bool: ...

    def list_hives(self, apiary_id: str | None = None) -> list[dict[str, Any]]: ...

    def get_hive(self, hive_id: str) -> dict[str, Any] | None: ...


@runtime_checkable
class DomainExecutorProtocol(Protocol):
    """Execution contract for Member 3's deterministic domain tools."""

    def execute(
        self,
        intent: str,
        slots: dict[str, Any],
        *,
        session_id: str,
        dry_run: bool = False,
    ) -> ToolResult | dict[str, Any]: ...

    def get_hive(self, hive_id: str) -> ToolResult | dict[str, Any]: ...

    def list_hives(self, apiary_id: str | None = None) -> list[dict[str, Any]]: ...


class JsonStateStore:
    """JSON-backed session and hive store seeded lazily from `SEED_DATA_PATH`."""

    def __init__(self, state_json_path: Path, seed_data_path: Path) -> None:
        self.state_json_path = state_json_path
        self.seed_data_path = seed_data_path

    def _load_seed(self) -> dict[str, Any]:
        if not self.seed_data_path.exists():
            return {"apiaries": [], "hives": [], "sessions": {}}
        with self.seed_data_path.open("r", encoding="utf-8") as fh:
            data = json.load(fh)
        if not isinstance(data, dict):
            return {"apiaries": [], "hives": [], "sessions": {}}
        return {
            "apiaries": list(data.get("apiaries", [])),
            "hives": list(data.get("hives", [])),
            "sessions": dict(data.get("sessions", {})),
        }

    def read_state(self) -> dict[str, Any]:
        """Read current runtime state, falling back to seed data without eager disk writes."""
        if self.state_json_path.exists():
            with self.state_json_path.open("r", encoding="utf-8") as fh:
                data = json.load(fh)
            if isinstance(data, dict):
                if "apiaries" not in data or "hives" not in data:
                    seed = self._load_seed()
                    data.setdefault("apiaries", seed["apiaries"])
                    data.setdefault("hives", seed["hives"])
                data.setdefault("sessions", {})
                return data
        return self._load_seed()

    def write_state(self, state: dict[str, Any]) -> None:
        """Atomically persist runtime state to `STATE_JSON_PATH`."""
        self.state_json_path.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp_path = tempfile.mkstemp(
            dir=str(self.state_json_path.parent),
            prefix=".state_",
            suffix=".tmp",
        )
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                json.dump(state, fh, indent=2, sort_keys=False)
            os.replace(tmp_path, self.state_json_path)
        except Exception:
            if os.path.exists(tmp_path):
                os.unlink(tmp_path)
            raise

    def get_session(self, session_id: str) -> dict[str, Any] | None:
        state = self.read_state()
        session = state.get("sessions", {}).get(session_id)
        return dict(session) if isinstance(session, dict) else None

    def save_session(self, session_id: str, session_data: dict[str, Any]) -> None:
        state = self.read_state()
        sessions = state.setdefault("sessions", {})
        sessions[session_id] = session_data
        self.write_state(state)

    def delete_session(self, session_id: str) -> bool:
        if not self.state_json_path.exists():
            return False
        state = self.read_state()
        sessions = state.get("sessions", {})
        if session_id not in sessions:
            return False
        del sessions[session_id]
        self.write_state(state)
        return True

    def list_hives(self, apiary_id: str | None = None) -> list[dict[str, Any]]:
        state = self.read_state()
        hives = [h for h in state.get("hives", []) if isinstance(h, dict)]
        if apiary_id:
            target = apiary_id.strip().upper()
            hives = [h for h in hives if str(h.get("apiary_id", "")).upper() == target]
        return hives

    def get_hive(self, hive_id: str) -> dict[str, Any] | None:
        canonical = normalize_hive_id(hive_id)
        for hive in self.list_hives():
            if str(hive.get("hive_id", "")).upper() == canonical:
                return hive
        return None


class DefaultDomainAdapter:
    """Safe read-only/simulated domain adapter used when Member 3's engine is not attached."""

    def __init__(self, store: SessionStoreProtocol) -> None:
        self.store = store

    def list_hives(self, apiary_id: str | None = None) -> list[dict[str, Any]]:
        return self.store.list_hives(apiary_id=apiary_id)

    def get_hive(self, hive_id: str) -> ToolResult:
        hive = self.store.get_hive(hive_id)
        if hive is None:
            return ToolResult(
                status="FAILED",
                action="QUERY_HIVE_STATUS",
                code="HIVE_NOT_FOUND",
                message=f"Hive '{normalize_hive_id(hive_id)}' was not found in apiary state.",
                evidence={"hive_id": normalize_hive_id(hive_id)},
            )
        return ToolResult(
            status="SUCCESS",
            action="QUERY_HIVE_STATUS",
            code="HIVE_STATUS_FOUND",
            message=(
                f"Retrieved status for {hive['hive_id']} "
                f"(status={hive.get('colony_status', 'UNKNOWN')}, "
                f"honey_supers_on={hive.get('honey_supers_on', False)})."
            ),
            evidence={
                "hive_id": hive["hive_id"],
                "apiary_id": hive.get("apiary_id"),
                "colony_status": hive.get("colony_status"),
                "honey_supers_on": hive.get("honey_supers_on"),
                "inspections_count": len(hive.get("inspections", [])),
                "treatments_count": len(hive.get("treatments", [])),
            },
        )

    def execute(
        self,
        intent: str,
        slots: dict[str, Any],
        *,
        session_id: str,
        dry_run: bool = False,
    ) -> ToolResult:
        if intent == "QUERY_HIVE_STATUS":
            hive_id = slots.get("hive_id")
            if isinstance(hive_id, str) and hive_id.strip():
                return self.get_hive(hive_id)
            apiary_id = slots.get("apiary_id")
            hives = self.list_hives(apiary_id=apiary_id if isinstance(apiary_id, str) else None)
            if not hives:
                return ToolResult(
                    status="FAILED",
                    action=intent,
                    code="APIARY_OR_HIVE_NOT_FOUND",
                    message="No matching hives found for the requested apiary or hive identifier.",
                    evidence={"apiary_id": apiary_id},
                )
            return ToolResult(
                status="SUCCESS",
                action=intent,
                code="APIARY_STATUS_FOUND",
                message=f"Found {len(hives)} hive(s) matching apiary '{apiary_id}'.",
                evidence={
                    "apiary_id": apiary_id,
                    "hive_ids": [h.get("hive_id") for h in hives],
                },
            )

        # Mutating or safety-gated actions never claim SUCCESS without Member 3's rules engine.
        return ToolResult(
            status="SIMULATED",
            action=intent,
            code="DOMAIN_ENGINE_UNATTACHED",
            message=(
                f"Simulated {intent} only: deterministic domain rules engine is not attached, "
                "so no hive record was modified."
            ),
            evidence={
                "session_id": session_id,
                "intent": intent,
                "dry_run": dry_run,
                "persisted": False,
                "slots": {k: v for k, v in slots.items() if k in RETAINED_SLOT_KEYS},
            },
        )


_INSPECTION_OBSERVATION_SLOTS: tuple[str, ...] = (
    "queen_status",
    "brood_pattern",
    "varroa_mite_count",
)

_VALID_TOOL_STATUSES: frozenset[str] = frozenset(
    {"SUCCESS", "SIMULATED", "FAILED", "PENDING_APPROVAL"}
)
_STATUS_PRECEDENCE: tuple[str, ...] = (
    "FAILED",
    "PENDING_APPROVAL",
    "SIMULATED",
    "SUCCESS",
)
_VALIDATION_ERROR_CODES: frozenset[str] = frozenset(
    {
        "INVALID_INPUT",
        "EMPTY_INPUT",
        "INPUT_TOO_LONG",
        "PROMPT_INJECTION_DETECTED",
        "BLOCKED_INPUT",
    }
)
_MUTATING_INTENTS: frozenset[str] = frozenset(
    {"LOG_INSPECTION", "APPLY_TREATMENT", "QUEUE_MAINTENANCE"}
)
_DOMAIN_DECIDED_INTENTS: frozenset[str] = frozenset(
    {"APPLY_TREATMENT", "QUERY_ELIGIBILITY", "QUEUE_MAINTENANCE"}
)
_DOMAIN_OWNED_FACT_KEYS: frozenset[str] = frozenset({"honey_supers_on"})

_FALSE_COMPLETION_RE = re.compile(
    r"\b("
    r"successfully\s+(?:applied|completed|logged|executed|performed|recorded|updated|queued)"
    r"|has\s+been\s+(?:applied|completed|executed|performed|logged|recorded|queued)"
    r"|(?:treatment|intervention|action)\s+(?:applied|completed|succeeded)"
    r"|completed\s+successfully"
    r"|applied\s+successfully"
    r")\b",
    flags=re.IGNORECASE,
)


def _build_tool_result(
    *,
    status: str,
    code: str,
    message: str,
    evidence: dict[str, Any] | None = None,
    action: str = "UNKNOWN",
) -> ToolResult:
    """Construct a `ToolResult` compatible with both current and `main` NLU contracts."""
    payload: dict[str, Any] = {
        "status": status,
        "code": code,
        "message": message,
        "evidence": dict(evidence or {}),
    }
    if "action" in getattr(ToolResult, "model_fields", {}):
        payload["action"] = action
    return ToolResult.model_validate(payload)


def _build_execution_slots(intent: str, slots: dict[str, Any]) -> dict[str, Any]:
    """Restrict RulesEngine inputs to user-supplied dialogue slots.

    - Drops any non-dialogue keys (e.g. LLM-invented `eligible`, `remaining_days`, `status`).
    - For treatment/maintenance intents, drops hive-record facts such as `honey_supers_on`
      so the RulesEngine evaluates cooldown and honey-super rules from the stored hive record.
    """
    execution = {
        key: value
        for key, value in slots.items()
        if key in RETAINED_SLOT_KEYS and value is not None
    }
    if intent in _DOMAIN_DECIDED_INTENTS:
        for key in _DOMAIN_OWNED_FACT_KEYS:
            execution.pop(key, None)
    return execution


def _coerce_tool_result(raw_result: Any, intent: str) -> ToolResult:
    """Normalize domain executor / RulesEngine output into a strict `ToolResult`.

    The domain-reported `status` is preserved verbatim. Missing or invalid statuses are
    downgraded to `FAILED` (never defaulted to `SUCCESS`).
    """
    if isinstance(raw_result, ToolResult):
        return raw_result

    if hasattr(raw_result, "model_dump"):
        payload = dict(raw_result.model_dump())
    elif isinstance(raw_result, dict):
        payload = dict(raw_result)
    else:
        return _build_tool_result(
            status="FAILED",
            code="INVALID_TOOL_RESULT",
            message="RulesEngine returned an unrecognized result; the action was not completed.",
            evidence={"intent": intent, "result_type": type(raw_result).__name__},
            action=intent,
        )

    raw_status = payload.get("status")
    if not isinstance(raw_status, str) or raw_status.strip().upper() not in _VALID_TOOL_STATUSES:
        return _build_tool_result(
            status="FAILED",
            code="INVALID_TOOL_STATUS",
            message=(
                f"RulesEngine returned an invalid status ({raw_status!r}); "
                "the action was not completed."
            ),
            evidence={"intent": intent, "reported_status": raw_status},
            action=intent,
        )
    payload["status"] = raw_status.strip().upper()

    if "code" not in payload:
        violations = payload.get("violations")
        if isinstance(violations, list) and violations:
            payload["code"] = str(violations[0])
        else:
            payload["code"] = str(payload.get("tool_name") or intent)
    if "evidence" not in payload:
        evidence: dict[str, Any] = {}
        if isinstance(payload.get("data"), dict):
            evidence.update(payload["data"])
        if payload.get("hive_id"):
            evidence.setdefault("hive_id", payload["hive_id"])
        if payload.get("violations"):
            evidence["violations"] = payload["violations"]
        payload["evidence"] = evidence
    if not str(payload.get("message") or "").strip():
        payload["message"] = f"{intent} returned {payload['status']}."
    if "action" in getattr(ToolResult, "model_fields", {}) and not payload.get("action"):
        payload["action"] = intent
    return ToolResult.model_validate(payload)


def _enforce_dry_run_status(tool_result: ToolResult, *, intent: str, dry_run: bool) -> ToolResult:
    """Downgrade (never upgrade) a dry-run SUCCESS on a mutating intent to SIMULATED."""
    if not (dry_run and intent in _MUTATING_INTENTS and tool_result.status == "SUCCESS"):
        return tool_result
    evidence = {**tool_result.evidence, "dry_run": True, "persisted": False}
    return _build_tool_result(
        status="SIMULATED",
        code=tool_result.code,
        message=f"Dry-run only: {tool_result.message}",
        evidence=evidence,
        action=str(getattr(tool_result, "action", intent) or intent),
    )


def _deterministic_grounded_reply(tool_result: ToolResult) -> str:
    """Zero-LLM fallback reply anchored strictly to `ToolResult` fields."""
    tag = f"[STATUS: {tool_result.status}]"
    if tool_result.status == "SUCCESS":
        lead = f"{tag} Completed ({tool_result.code}): {tool_result.message}"
    elif tool_result.status == "SIMULATED":
        lead = (
            f"{tag} Simulated only — no hive record was modified "
            f"({tool_result.code}): {tool_result.message}"
        )
    elif tool_result.status == "FAILED":
        lead = f"{tag} Action blocked and not completed ({tool_result.code}): {tool_result.message}"
    else:
        lead = (
            f"{tag} Approval required — action not yet executed "
            f"({tool_result.code}): {tool_result.message}"
        )
    if tool_result.evidence:
        facts = "; ".join(f"{k}={v}" for k, v in tool_result.evidence.items())
        return f"{lead}\nEvidence: {facts}."
    return lead


def _is_reply_consistent(reply: str, status: str) -> bool:
    """Check the reply carries exactly the domain status tag and no false-completion claims."""
    if not isinstance(reply, str) or not reply.strip():
        return False
    if f"[STATUS: {status}]" not in reply:
        return False
    for other in _VALID_TOOL_STATUSES - {status}:
        if f"[STATUS: {other}]" in reply:
            return False
    return not (status != "SUCCESS" and _FALSE_COMPLETION_RE.search(reply))


_CLAUSE_SPLIT_RE = re.compile(
    r"\s*(?:;|\band\s+then\b|\band\s+also\b|\band\b)\s*",
    flags=re.IGNORECASE,
)


def _resolve_independent_multi_hive_actions(
    extractor: IntentSlotExtractor,
    preprocessed: PreprocessedInput,
    prior_state_dict: dict[str, Any],
    raw_actions: list[Any],
    ambiguity_flag: bool,
) -> tuple[list[Any], bool]:
    """Split independent multi-hive clauses when M2 collapses same-intent clauses into ambiguity."""
    if len(preprocessed.detected_hive_ids) <= 1 or len(raw_actions) > 1:
        return raw_actions, ambiguity_flag

    clauses = [c.strip() for c in _CLAUSE_SPLIT_RE.split(preprocessed.normalized_text) if c.strip()]
    if len(clauses) < 2:
        return raw_actions, ambiguity_flag

    resolved: list[Any] = []
    for clause in clauses:
        clause_prep = preprocess_input(clause)
        if clause_prep.blocked or len(clause_prep.detected_hive_ids) != 1:
            return raw_actions, ambiguity_flag
        clause_out = extractor.extract(clause_prep, dialogue_state=prior_state_dict)
        clause_ext = clause_out[0] if isinstance(clause_out, tuple) else clause_out
        clause_actions = list(getattr(clause_ext, "actions", []))
        if len(clause_actions) != 1:
            return raw_actions, ambiguity_flag
        act = clause_actions[0]
        act_intent = getattr(act, "intent", None) or "UNKNOWN"
        act_slots = dict(getattr(act, "slots", {}) or {})
        if act_intent == "UNKNOWN" or not act_slots.get("hive_id"):
            return raw_actions, ambiguity_flag
        resolved.append(act)

    return resolved, False


def _render_generated_reply(
    generator: ResponseGenerator,
    tool_result: ToolResult,
    *,
    user_message: str,
) -> str:
    """Render a grounded reply that must agree with `tool_result.status`.

    Falls back to a deterministic template if the Generator errors, reports a different
    status, emits a conflicting `[STATUS: ...]` tag, or claims completion for a
    FAILED / SIMULATED / PENDING_APPROVAL result.
    """
    try:
        sig = inspect.signature(generator.generate)
        if "user_message" in sig.parameters:
            rendered = generator.generate(tool_result, user_message=user_message)
        else:
            rendered = generator.generate(
                tool_result, user_context={"user_message": user_message}
            )
    except Exception:  # noqa: BLE001 - never let NLG failures alter the domain verdict
        return _deterministic_grounded_reply(tool_result)

    generated_status = getattr(rendered, "status", tool_result.status)
    text = rendered if isinstance(rendered, str) else str(getattr(rendered, "text", ""))
    if generated_status != tool_result.status or not _is_reply_consistent(
        text, tool_result.status
    ):
        return _deterministic_grounded_reply(tool_result)
    return text


def _render_clarification_reply(
    *,
    intent: str,
    slots: dict[str, Any],
    missing_slots: list[str],
    clarification_reason: str | None,
) -> str:
    """Render a targeted clarification question without guessing missing hive IDs."""
    partial_prompt = format_partial_inspection_clarification(intent, slots, missing_slots)
    if partial_prompt is not None:
        return partial_prompt
    if clarification_reason:
        return clarification_reason
    if "hive_id" in missing_slots:
        return "Which hive ID are you referring to (for example, H-104 or HIVE-N01-101)?"
    readable = ", ".join(slot.replace("_", " ") for slot in missing_slots)
    return (
        f"To proceed with {intent}, please provide: {readable}."
        if readable
        else "Please clarify the hive ID and requested apiculture action."
    )


def _execute_rules_engine(
    rules_engine: Any,
    *,
    intent: str,
    slots: dict[str, Any],
    session_id: str,
    dry_run: bool,
) -> ToolResult:
    """Invoke `RulesEngine` or `DomainExecutorProtocol` using its existing interface."""
    if hasattr(rules_engine, "execute"):
        raw = rules_engine.execute(
            intent,
            slots,
            session_id=session_id,
            dry_run=dry_run,
        )
    elif hasattr(rules_engine, "evaluate"):
        raw = rules_engine.evaluate(intent=intent, slots=slots, dry_run=dry_run)
    else:
        return _build_tool_result(
            status="FAILED",
            code="RULES_ENGINE_UNAVAILABLE",
            message="RulesEngine exposes no execute()/evaluate() method; action not completed.",
            evidence={"intent": intent},
            action=intent,
        )
    return _enforce_dry_run_status(
        _coerce_tool_result(raw, intent), intent=intent, dry_run=dry_run
    )


def _highest_precedence_status(statuses: list[str]) -> str:
    """Resolve overall status using strict precedence: FAILED > PENDING_APPROVAL > SIMULATED > SUCCESS."""
    for candidate in _STATUS_PRECEDENCE:
        if candidate in statuses:
            return candidate
    return "FAILED"


def _state_to_dict(state: Any) -> dict[str, Any]:
    if isinstance(state, dict):
        return dict(state)
    if hasattr(state, "to_dict"):
        return dict(state.to_dict())
    if hasattr(state, "model_dump"):
        return dict(state.model_dump(mode="json"))
    return {}


def _compute_missing_slots(intent: str, slots: dict[str, Any]) -> list[str]:
    """Verify required slots for an intent after merging session context."""
    missing: list[str] = []
    if intent == "LOG_INSPECTION":
        if not slots.get("hive_id"):
            missing.append("hive_id")
        if not any(slots.get(k) is not None for k in _INSPECTION_OBSERVATION_SLOTS):
            missing.extend(_INSPECTION_OBSERVATION_SLOTS)
    elif intent == "APPLY_TREATMENT":
        if not slots.get("hive_id"):
            missing.append("hive_id")
        if not slots.get("treatment_agent"):
            missing.append("treatment_agent")
    elif intent == "QUERY_HIVE_STATUS":
        if not slots.get("hive_id") and not slots.get("apiary_id") and not slots.get("yard"):
            missing.append("hive_id")
    elif intent == "QUERY_ELIGIBILITY":
        if not slots.get("hive_id") and not slots.get("apiary_id") and not slots.get("yard"):
            missing.append("hive_id")
        if not slots.get("treatment_agent"):
            missing.append("treatment_agent")
    elif intent == "QUEUE_MAINTENANCE":
        if not slots.get("hive_id"):
            missing.append("hive_id")
        if not slots.get("intervention_type"):
            missing.append("intervention_type")
    return missing


def format_partial_inspection_clarification(
    intent: str,
    slots: dict[str, Any],
    missing_slots: list[str],
) -> str | None:
    """Ask for at least one observation on LOG_INSPECTION instead of requiring all of them."""
    if intent != "LOG_INSPECTION" or "hive_id" in missing_slots or not missing_slots:
        return None
    hive_id = slots.get("hive_id")
    target = f" for {hive_id}" if isinstance(hive_id, str) and hive_id.strip() else ""
    return (
        f"To log an inspection{target}, please provide at least one observation: "
        "queen status, brood pattern, or varroa mite count."
    )


def _merge_slots(prior_slots: dict[str, Any], new_slots: dict[str, Any]) -> dict[str, Any]:
    """Merge newly extracted slots while preserving prior session slots across turns."""
    prior_hive = prior_slots.get("hive_id")
    incoming_hive = new_slots.get("hive_id")

    # If the user explicitly switched to a different hive, clear prior hive-specific slots.
    if (
        isinstance(prior_hive, str)
        and isinstance(incoming_hive, str)
        and prior_hive
        and incoming_hive
        and prior_hive.upper() != incoming_hive.upper()
    ):
        merged: dict[str, Any] = {}
    else:
        merged = {
            k: v
            for k, v in prior_slots.items()
            if k in RETAINED_SLOT_KEYS and v is not None
        }

    for key in RETAINED_SLOT_KEYS:
        if key in new_slots and new_slots[key] is not None:
            merged[key] = new_slots[key]
    return merged


@dataclass
class TurnOutcome:
    """Structured turn response returned by `ApiaryOrchestrator` to HTTP routes."""

    session_id: str
    intent: str
    slots: dict[str, Any]
    reply: str
    needs_clarification: bool
    missing_slots: list[str] = field(default_factory=list)
    tool_result: ToolResult | None = None
    state: dict[str, Any] = field(default_factory=dict)
    action_results: list[dict[str, Any]] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        if self.intent == "BLOCKED_INPUT":
            status = self.tool_result.status if self.tool_result is not None else "FAILED"
        elif self.needs_clarification:
            status = "CLARIFICATION_REQUIRED"
        elif self.tool_result is not None:
            status = self.tool_result.status
        else:
            status = "CLARIFICATION_REQUIRED"
        payload: dict[str, Any] = {
            "session_id": self.session_id,
            "intent": self.intent,
            "slots": dict(self.slots),
            "reply": self.reply,
            "needs_clarification": self.needs_clarification,
            "missing_slots": list(self.missing_slots),
            "status": status,
            "tool_result": self.tool_result.model_dump() if self.tool_result is not None else None,
            "action_results": [dict(item) for item in self.action_results],
            "state": dict(self.state),
        }
        return payload


class ApiaryOrchestrator:
    """Coordinates NLU extraction, multi-turn slot state, domain execution, and grounded replies."""

    def __init__(
        self,
        *,
        config: ApiConfig | None = None,
        llm_client: LLMClient | None = None,
        extractor: IntentSlotExtractor | None = None,
        generator: ResponseGenerator | None = None,
        session_store: SessionStoreProtocol | None = None,
        dialogue_manager: DialogueSessionManager | None = None,
        domain_executor: DomainExecutorProtocol | None = None,
    ) -> None:
        self._custom_config = config is not None
        self._custom_llm = llm_client is not None
        self._custom_store = session_store is not None
        self.config = config or ApiConfig.from_env()
        self.llm_client = llm_client or LLMClient()
        self.extractor = extractor or IntentSlotExtractor(llm_client=self.llm_client)
        self.generator = generator or ResponseGenerator(llm_client=self.llm_client)
        self.session_store: SessionStoreProtocol = session_store or JsonStateStore(
            state_json_path=self.config.state_json_path,
            seed_data_path=self.config.seed_data_path,
        )
        self.dialogue_manager: DialogueSessionManager = dialogue_manager or DialogueSessionManager(
            state_path=self.config.state_json_path
        )
        self._domain_attached = domain_executor is not None
        self.domain_executor: DomainExecutorProtocol = domain_executor or DefaultDomainAdapter(
            self.session_store
        )

    def _collect_dataset_counts(self, active_store: SessionStoreProtocol) -> dict[str, int]:
        """Compute live dataset counts from M3 DomainStore when attached, else active store."""
        session_count = 0
        if hasattr(active_store, "read_state"):
            state = active_store.read_state()  # type: ignore[attr-defined]
            sessions = state.get("sessions", {})
            session_count = len(sessions) if isinstance(sessions, dict) else 0

        domain_store = getattr(self.domain_executor, "store", None)
        if domain_store is not None and hasattr(domain_store, "list_hives"):
            hives = [h for h in domain_store.list_hives() if isinstance(h, dict)]
            apiary_count = len(
                {
                    str(h.get("yard") or h.get("apiary_id"))
                    for h in hives
                    if h.get("yard") or h.get("apiary_id")
                }
            )
            inspections_count = sum(
                len(h.get("observations", h.get("inspections", [])))
                for h in hives
                if isinstance(h.get("observations", h.get("inspections", [])), list)
            )
            if hasattr(domain_store, "list_treatments"):
                treatments_count = len(domain_store.list_treatments())
            else:
                treatments_count = sum(
                    len(h.get("treatments", []))
                    for h in hives
                    if isinstance(h.get("treatments"), list)
                )
            return {
                "apiaries": apiary_count,
                "hives": len(hives),
                "inspections": inspections_count,
                "treatments": treatments_count,
                "sessions": session_count,
            }

        if hasattr(active_store, "read_state"):
            state = active_store.read_state()  # type: ignore[attr-defined]
            apiaries = [a for a in state.get("apiaries", []) if isinstance(a, dict)]
            hives = [h for h in state.get("hives", []) if isinstance(h, dict)]
        else:
            apiaries = []
            hives = active_store.list_hives()

        inspections_count = sum(
            len(h.get("inspections", []))
            for h in hives
            if isinstance(h.get("inspections"), list)
        )
        treatments_count = sum(
            len(h.get("treatments", []))
            for h in hives
            if isinstance(h.get("treatments"), list)
        )
        apiary_count = (
            len(apiaries)
            if apiaries
            else len({str(h.get("apiary_id")) for h in hives if h.get("apiary_id")})
        )
        return {
            "apiaries": apiary_count,
            "hives": len(hives),
            "inspections": inspections_count,
            "treatments": treatments_count,
            "sessions": session_count,
        }

    def health_status(self) -> dict[str, Any]:
        """Return runtime readiness metadata and dataset counts without exposing secrets."""
        active_config = self.config if self._custom_config else ApiConfig.from_env()
        active_llm = self.llm_client if self._custom_llm else LLMClient()
        active_store: SessionStoreProtocol = (
            self.session_store
            if self._custom_store
            else JsonStateStore(
                state_json_path=active_config.state_json_path,
                seed_data_path=active_config.seed_data_path,
            )
        )
        return {
            "status": "ok",
            "service": "apiguard-api",
            "app_env": active_config.app_env,
            "llm_mode": active_llm.mode,
            "model_id": active_llm.model_id,
            "domain_attached": self._domain_attached,
            "dataset_counts": self._collect_dataset_counts(active_store),
            "state_json_path": str(active_config.state_json_path),
            "seed_data_path": str(active_config.seed_data_path),
        }

    def get_session(self, session_id: str) -> dict[str, Any] | None:
        return self.session_store.get_session(session_id)

    def reset_session(self, session_id: str) -> bool:
        return self.session_store.delete_session(session_id)

    def list_hives(self, apiary_id: str | None = None) -> list[dict[str, Any]]:
        if hasattr(self.domain_executor, "list_hives"):
            return self.domain_executor.list_hives(apiary_id=apiary_id)
        return self.session_store.list_hives(apiary_id=apiary_id)

    def get_hive(self, hive_id: str) -> ToolResult:
        if hasattr(self.domain_executor, "get_hive"):
            raw = self.domain_executor.get_hive(hive_id)
            return _coerce_tool_result(raw, "QUERY_HIVE_STATUS")
        return DefaultDomainAdapter(self.session_store).get_hive(hive_id)

    def handle_turn(
        self,
        *,
        session_id: str,
        message: str,
        dry_run: bool = False,
    ) -> TurnOutcome:
        """Process one conversational turn across M2 NLU, M1 DialogueSessionManager, M3 domain, and NLG."""
        dialogue_state = self.dialogue_manager.get_or_create_session(session_id)
        prior_state_dict = _state_to_dict(dialogue_state)
        prior_slots = dict(
            prior_state_dict.get("filled_slots") or prior_state_dict.get("slots") or {}
        )
        pending_intent = prior_state_dict.get("current_intent") or prior_state_dict.get(
            "pending_intent"
        )

        # 1. Preprocessor
        preprocessed = preprocess_input(message)
        if getattr(preprocessed, "blocked", False):
            reason = (
                getattr(preprocessed, "block_reason", None)
                or "Input blocked by preprocessor."
            )
            code = (
                reason.split(":", maxsplit=1)[0].strip()
                if ":" in reason
                else "BLOCKED_INPUT"
            )
            error_result = _build_tool_result(
                status="FAILED",
                action="PREPROCESS",
                code=code,
                message=reason,
                evidence={"session_id": session_id},
            )
            reply = _render_generated_reply(
                self.generator, error_result, user_message=message
            )
            return TurnOutcome(
                session_id=session_id,
                intent="BLOCKED_INPUT",
                slots=prior_slots,
                reply=reply,
                needs_clarification=False,
                missing_slots=[],
                tool_result=error_result,
                state=prior_state_dict,
                action_results=[],
            )

        # 2. Extractor
        raw_out = self.extractor.extract(
            preprocessed,
            dialogue_state=prior_state_dict,
        )
        extraction = raw_out[0] if isinstance(raw_out, tuple) else raw_out
        raw_actions = list(getattr(extraction, "actions", []))
        if not raw_actions:
            raw_actions = [type("_FallbackAction", (), {"intent": "UNKNOWN", "slots": {}})()]

        ambiguity_flag = bool(getattr(extraction, "ambiguity_flag", False))
        clarification_reason = getattr(extraction, "clarification_reason", None)
        raw_actions, ambiguity_flag = _resolve_independent_multi_hive_actions(
            self.extractor,
            preprocessed,
            prior_state_dict,
            raw_actions,
            ambiguity_flag,
        )

        # 3. Process actions in order: validate individually, pause on clarification or stop on FAILED/PENDING_APPROVAL
        working_slots = dict(prior_slots)
        executed_action_results: list[dict[str, Any]] = []
        user_turn_recorded = False

        for action in raw_actions:
            raw_intent = getattr(action, "intent", None) or "UNKNOWN"
            raw_slots = dict(getattr(action, "slots", {}) or {})
            extracted_slots = normalize_extracted_slots(raw_slots, preprocessed)

            effective_intent = raw_intent
            if (
                effective_intent == "UNKNOWN"
                and prior_state_dict.get("awaiting_clarification")
                and isinstance(pending_intent, str)
                and pending_intent
            ):
                effective_intent = pending_intent

            merged_slots = _merge_slots(working_slots, extracted_slots)
            missing_slots = _compute_missing_slots(effective_intent, merged_slots)
            candidates = extracted_slots.get("candidate_hive_ids")
            has_multi_hive_ambiguity = isinstance(candidates, list) and len(candidates) > 1

            needs_clarification = bool(
                effective_intent == "UNKNOWN"
                or has_multi_hive_ambiguity
                or bool(missing_slots)
                or (
                    ambiguity_flag
                    and not merged_slots.get("hive_id")
                    and effective_intent != "QUERY_HIVE_STATUS"
                )
            )

            self.dialogue_manager.update_slots(
                session_id,
                {k: v for k, v in extracted_slots.items() if k in RETAINED_SLOT_KEYS},
                intent=effective_intent if effective_intent != "UNKNOWN" else pending_intent,
                required_slots=missing_slots,
            )
            if not user_turn_recorded:
                self.dialogue_manager.record_turn(
                    session_id,
                    "user",
                    message,
                    intent=effective_intent,
                    slots=extracted_slots,
                )
                user_turn_recorded = True

            if hasattr(self.dialogue_manager, "set_clarification_state"):
                self.dialogue_manager.set_clarification_state(
                    session_id,
                    needs_clarification,
                    missing_slots=missing_slots,
                )

            if needs_clarification:
                if "hive_id" in missing_slots and hasattr(
                    self.dialogue_manager, "request_hive_clarification"
                ):
                    _, reply = self.dialogue_manager.request_hive_clarification(
                        session_id,
                        candidate_hive_ids=candidates if has_multi_hive_ambiguity else None,
                    )
                    if hasattr(self.dialogue_manager, "set_clarification_state"):
                        self.dialogue_manager.set_clarification_state(
                            session_id,
                            True,
                            missing_slots=missing_slots,
                        )
                else:
                    reply = _render_clarification_reply(
                        intent=effective_intent,
                        slots={
                            **merged_slots,
                            **(
                                {"candidate_hive_ids": candidates}
                                if has_multi_hive_ambiguity
                                else {}
                            ),
                        },
                        missing_slots=missing_slots,
                        clarification_reason=clarification_reason,
                    )
                    self.dialogue_manager.record_turn(
                        session_id,
                        "assistant",
                        reply,
                        intent=effective_intent,
                        slots={},
                    )

                final_state = _state_to_dict(
                    self.dialogue_manager.get_or_create_session(session_id)
                )
                return TurnOutcome(
                    session_id=session_id,
                    intent=effective_intent,
                    slots=merged_slots,
                    reply=reply,
                    needs_clarification=True,
                    missing_slots=missing_slots,
                    tool_result=None,
                    state=final_state,
                    action_results=executed_action_results,
                )

            # 4. Execute action against RulesEngine / DomainExecutorProtocol
            current_state_dict = _state_to_dict(
                self.dialogue_manager.get_or_create_session(session_id)
            )
            persisted_slots = dict(current_state_dict.get("filled_slots") or {})
            execution_slots = _build_execution_slots(
                effective_intent, {**persisted_slots, **merged_slots}
            )
            try:
                action_result = _execute_rules_engine(
                    self.domain_executor,
                    intent=effective_intent,
                    slots=execution_slots,
                    session_id=session_id,
                    dry_run=dry_run,
                )
            except Exception as exc:  # noqa: BLE001 - surface engine faults as FAILED, never SUCCESS
                action_result = _build_tool_result(
                    status="FAILED",
                    code="RULES_ENGINE_ERROR",
                    message=(
                        f"RulesEngine raised {type(exc).__name__}; "
                        "the action was not completed."
                    ),
                    evidence={
                        "intent": effective_intent,
                        "hive_id": execution_slots.get("hive_id"),
                    },
                    action=effective_intent,
                )

            executed_action_results.append(
                {
                    "intent": effective_intent,
                    "slots": dict(merged_slots),
                    "tool_result": action_result.model_dump(),
                }
            )
            working_slots = merged_slots

            if action_result.status in ("FAILED", "PENDING_APPROVAL"):
                break

        # 5. Aggregate overall status, build grounded reply, and persist final state
        statuses = [item["tool_result"]["status"] for item in executed_action_results]
        overall_status = _highest_precedence_status(statuses)

        primary_entry = next(
            (
                item
                for item in executed_action_results
                if item["tool_result"]["status"] == overall_status
            ),
            executed_action_results[0],
        )
        primary_tool_result = ToolResult.model_validate(primary_entry["tool_result"])
        primary_intent = str(executed_action_results[0]["intent"])

        if len(executed_action_results) == 1:
            reply = _render_generated_reply(
                self.generator, primary_tool_result, user_message=message
            )
        else:
            combined_parts = [
                f"{item['intent']} ({item['tool_result']['status']} / "
                f"{item['tool_result']['code']}): {item['tool_result']['message']}"
                for item in executed_action_results
            ]
            combined_result = _build_tool_result(
                status=overall_status,
                code=primary_tool_result.code,
                message=" | ".join(combined_parts),
                evidence=primary_tool_result.evidence,
                action=primary_intent,
            )
            reply = _render_generated_reply(
                self.generator, combined_result, user_message=message
            )

        self.dialogue_manager.set_last_tool_execution(
            session_id, primary_tool_result.model_dump()
        )
        if hasattr(self.dialogue_manager, "set_clarification_state"):
            self.dialogue_manager.set_clarification_state(
                session_id, False, missing_slots=[]
            )
        self.dialogue_manager.record_turn(
            session_id,
            "assistant",
            reply,
            intent=primary_intent,
            slots={},
        )
        final_state = _state_to_dict(
            self.dialogue_manager.get_or_create_session(session_id)
        )

        return TurnOutcome(
            session_id=session_id,
            intent=primary_intent,
            slots=working_slots,
            reply=reply,
            needs_clarification=False,
            missing_slots=[],
            tool_result=primary_tool_result,
            state=final_state,
            action_results=executed_action_results,
        )
