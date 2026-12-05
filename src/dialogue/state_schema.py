from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator


DIALOGUE_SLOT_NAMES = (
    "hive_id",
    "apiary_id",
    "inspection_date",
    "brood_pattern",
    "queen_status",
    "varroa_mite_count",
    "honey_supers_on",
    "intervention_type",
    "treatment_agent",
    "treatment_date",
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
    """
    Persistent state for one conversational session.

    The state contains:
    - active conversational context,
    - information collected across turns,
    - clarification state,
    - the most recent tool result, and
    - conversation history.
    """

    model_config = ConfigDict(extra="forbid")

    session_id: str

    active_hive_id: str | None = None
    active_apiary_id: str | None = None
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
        unknown_slots = sorted(
            set(value.keys()) - set(DIALOGUE_SLOT_NAMES)
        )

        if unknown_slots:
            raise ValueError(
                f"Unknown dialogue slots: {', '.join(unknown_slots)}"
            )

        return value

    @field_validator("missing_slots")
    @classmethod
    def validate_missing_slots(
        cls,
        value: list[str],
    ) -> list[str]:
        unknown_slots = sorted(
            set(value) - set(DIALOGUE_SLOT_NAMES)
        )

        if unknown_slots:
            raise ValueError(
                f"Unknown dialogue slots: {', '.join(unknown_slots)}"
            )

        # Preserve order while removing duplicates.
        return list(dict.fromkeys(value))

    def to_dict(self) -> dict[str, Any]:
        """Return a JSON-serializable representation of the state."""
        return self.model_dump(mode="json")
