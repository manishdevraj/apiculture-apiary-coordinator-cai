"""Pydantic v2 dialogue state and turn history schemas for Group 58 ApiGuard (Member 1)."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

VALID_TOOL_STATUSES: frozenset[str] = frozenset(
    {"SUCCESS", "SIMULATED", "FAILED", "PENDING_APPROVAL"}
)

DIALOGUE_SLOT_NAMES: tuple[str, ...] = (
    "hive_id",
    "apiary_id",
    "yard",
    "inspection_date",
    "brood_pattern",
    "brood_frames",
    "queen_status",
    "varroa_mite_count",
    "honey_supers_on",
    "intervention_type",
    "treatment_agent",
    "treatment_date",
    "apiary_lead_approved",
    "notes",
)


class TurnRecord(BaseModel):
    """A single conversational turn retained for session history."""

    model_config = ConfigDict(extra="forbid")

    role: Literal["user", "assistant", "system", "tool"]
    text: str
    intent: str | None = None
    slots: dict[str, Any] = Field(default_factory=dict)

    @field_validator("text")
    @classmethod
    def validate_text(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("Turn text cannot be empty.")
        return value


class DialogueState(BaseModel):
    """Persistent state for one conversational session.

    The state contains:
    - active conversational context (`active_hive_id`, `active_apiary_id`, `active_yard`),
    - information collected across turns (`filled_slots`),
    - clarification state (`missing_slots`, `awaiting_clarification`),
    - the most recent validated tool result (`last_tool_execution`), and
    - conversation history (`turn_history`).
    """

    model_config = ConfigDict(extra="forbid", validate_assignment=True)

    session_id: str

    active_hive_id: str | None = None
    active_apiary_id: str | None = None
    active_yard: str | None = None
    current_intent: str | None = None

    filled_slots: dict[str, Any] = Field(default_factory=dict)
    missing_slots: list[str] = Field(default_factory=list)

    awaiting_clarification: bool = False

    last_tool_execution: dict[str, Any] = Field(default_factory=dict)

    turn_history: list[TurnRecord] = Field(default_factory=list)

    @field_validator("session_id")
    @classmethod
    def validate_session_id(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("session_id cannot be empty.")
        return value

    @field_validator("filled_slots")
    @classmethod
    def validate_filled_slots(
        cls,
        value: dict[str, Any],
    ) -> dict[str, Any]:
        unknown_slots = sorted(set(value.keys()) - set(DIALOGUE_SLOT_NAMES))
        if unknown_slots:
            raise ValueError(f"Unknown dialogue slots: {', '.join(unknown_slots)}")
        return value

    @field_validator("missing_slots")
    @classmethod
    def validate_missing_slots(
        cls,
        value: list[str],
    ) -> list[str]:
        unknown_slots = sorted(set(value) - set(DIALOGUE_SLOT_NAMES))
        if unknown_slots:
            raise ValueError(f"Unknown dialogue slots: {', '.join(unknown_slots)}")
        # Preserve order while removing duplicates.
        return list(dict.fromkeys(value))

    @field_validator("last_tool_execution")
    @classmethod
    def validate_last_tool_execution(
        cls,
        value: dict[str, Any],
    ) -> dict[str, Any]:
        if value and "status" in value:
            raw_status = value.get("status")
            if not isinstance(raw_status, str) or raw_status not in VALID_TOOL_STATUSES:
                raise ValueError(
                    f"Invalid tool execution status {raw_status!r}. "
                    f"Expected one of {sorted(VALID_TOOL_STATUSES)}."
                )
        return value

    def to_dict(self) -> dict[str, Any]:
        """Return a JSON-serializable representation of the state."""
        return self.model_dump(mode="json")
