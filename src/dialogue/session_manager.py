from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from .state_schema import (
    DIALOGUE_SLOT_NAMES,
    DialogueState,
    TurnRecord,
)


class DialogueSessionManager:
    """
    Manage persistent conversational state for Group 58.

    The manager owns only the `sessions` section of data/state.json.
    Other top-level data, such as apiaries and hives maintained by the
    domain module, is preserved unchanged.
    """

    def __init__(self, state_path: str | Path | None = None) -> None:
        project_root = Path(__file__).resolve().parents[2]

        self.state_path = (
            Path(state_path)
            if state_path is not None
            else project_root / "data" / "state.json"
        )

        self.state_path.parent.mkdir(parents=True, exist_ok=True)

    # ------------------------------------------------------------------
    # Persistence
    # ------------------------------------------------------------------

    def _load_store(self) -> dict[str, Any]:
        """Load the complete runtime JSON store."""
        if not self.state_path.exists():
            return {"sessions": {}}

        try:
            with self.state_path.open("r", encoding="utf-8") as file:
                data = json.load(file)
        except (json.JSONDecodeError, OSError) as exc:
            raise RuntimeError(
                f"Unable to read dialogue state from {self.state_path}"
            ) from exc

        if not isinstance(data, dict):
            raise RuntimeError(
                f"Expected the JSON state store to contain an object: "
                f"{self.state_path}"
            )

        if "sessions" not in data:
            data["sessions"] = {}

        if not isinstance(data["sessions"], dict):
            raise RuntimeError(
                "The 'sessions' section of state.json must be a JSON object."
            )

        return data

    def _save_store(self, store: dict[str, Any]) -> None:
        """Persist the complete runtime JSON store."""
        temporary_path = self.state_path.with_suffix(".tmp")

        try:
            with temporary_path.open("w", encoding="utf-8") as file:
                json.dump(store, file, indent=2, ensure_ascii=False)
                file.write("\n")

            temporary_path.replace(self.state_path)
        except OSError as exc:
            raise RuntimeError(
                f"Unable to write dialogue state to {self.state_path}"
            ) from exc

    # ------------------------------------------------------------------
    # Session lifecycle
    # ------------------------------------------------------------------

    def get_or_create_session(self, session_id: str) -> DialogueState:
        """Return an existing session or create a new one."""
        self._validate_session_id(session_id)

        store = self._load_store()
        raw_session = store["sessions"].get(session_id)

        if raw_session is None:
            session = DialogueState(session_id=session_id)
            store["sessions"][session_id] = session.to_dict()
            self._save_store(store)
            return session

        try:
            return DialogueState.model_validate(raw_session)
        except ValueError as exc:
            raise RuntimeError(
                f"Session '{session_id}' in state.json does not match "
                "the dialogue state schema."
            ) from exc

    def save_session(self, session: DialogueState) -> DialogueState:
        """Persist one dialogue session without deleting other state."""
        self._validate_session_id(session.session_id)

        store = self._load_store()
        store["sessions"][session.session_id] = session.to_dict()
        self._save_store(store)

        return session

    # ------------------------------------------------------------------
    # Turn and slot management
    # ------------------------------------------------------------------

    def record_turn(
        self,
        session_id: str,
        role: str,
        text: str,
        *,
        intent: str | None = None,
        slots: dict[str, Any] | None = None,
    ) -> DialogueState:
        """
        Add a conversational turn and optionally update dialogue slots.

        Slots omitted by the current turn remain available from earlier
        turns unless an explicit context switch is detected.
        """
        session = self.get_or_create_session(session_id)

        incoming_slots = self._normalise_slots(slots or {})

        if self._context_change_requested(session, incoming_slots):
            session = self.switch_context(
                session_id,
                hive_id=incoming_slots.get("hive_id"),
                apiary_id=incoming_slots.get("apiary_id"),
            )

        if intent is not None:
            session.current_intent = intent

        self._merge_slots(session, incoming_slots)

        session.turn_history.append(
            TurnRecord(
                role=role,
                text=text,
                intent=intent,
                slots=incoming_slots,
            )
        )

        self._recalculate_active_context(session)
        self.save_session(session)

        return session

    def update_slots(
        self,
        session_id: str,
        slots: dict[str, Any],
        *,
        intent: str | None = None,
        required_slots: list[str] | None = None,
    ) -> DialogueState:
        """
        Merge newly extracted slots into the current session.

        Previously collected values are retained when the current turn
        does not repeat them.
        """
        session = self.get_or_create_session(session_id)
        incoming_slots = self._normalise_slots(slots)

        if self._context_change_requested(session, incoming_slots):
            session = self.switch_context(
                session_id,
                hive_id=incoming_slots.get("hive_id"),
                apiary_id=incoming_slots.get("apiary_id"),
            )

        if intent is not None:
            session.current_intent = intent

        self._merge_slots(session, incoming_slots)

        if required_slots is not None:
            session.missing_slots = [
                slot
                for slot in dict.fromkeys(required_slots)
                if slot not in session.filled_slots
                or session.filled_slots[slot] in (None, "")
            ]

            session.awaiting_clarification = bool(session.missing_slots)

        self._recalculate_active_context(session)
        self.save_session(session)

        return session

    def switch_context(
        self,
        session_id: str,
        *,
        hive_id: str | None = None,
        apiary_id: str | None = None,
    ) -> DialogueState:
        """
        Explicitly switch the active conversational context.

        A genuine switch clears stale task-specific slots and execution
        state while preserving the complete conversation history.

        If the session has no active hive/apiary yet, this method simply
        establishes the supplied context without discarding unrelated
        slots already collected during the conversation.
        """
        if hive_id is None and apiary_id is None:
            raise ValueError(
                "At least one of hive_id or apiary_id must be provided."
            )

        session = self.get_or_create_session(session_id)

        current_hive = session.active_hive_id
        current_apiary = session.active_apiary_id

        hive_changed = (
            current_hive is not None
            and hive_id is not None
            and hive_id != current_hive
        )

        apiary_changed = (
            current_apiary is not None
            and apiary_id is not None
            and apiary_id != current_apiary
        )

        # Establishing the first context is not the same as switching
        # away from an existing context.
        if hive_changed or apiary_changed:
            # Preserve turn_history, but discard state belonging to
            # the previous hive/apiary.
            session.filled_slots.clear()
            session.missing_slots.clear()
            session.awaiting_clarification = False
            session.current_intent = None
            session.last_tool_execution = {}

        # When a new apiary is explicitly supplied without a new hive,
        # the previous hive must not remain active.
        if apiary_changed and hive_id is None:
            session.active_hive_id = None
            session.filled_slots.pop("hive_id", None)

        # If a new hive is explicitly supplied, it becomes the active hive.
        if hive_id is not None:
            session.active_hive_id = hive_id
            session.filled_slots["hive_id"] = hive_id

        if apiary_id is not None:
            session.active_apiary_id = apiary_id
            session.filled_slots["apiary_id"] = apiary_id

        self.save_session(session)
        return session

    def update_required_slots(
        self,
        session_id: str,
        required_slots: list[str],
    ) -> DialogueState:
        """
        Determine which required dialogue slots are still missing.

        The method does not invent values. It only compares the required
        slots with the values already retained in the session.
        """
        session = self.get_or_create_session(session_id)

        unknown_slots = [
            slot
            for slot in required_slots
            if slot not in DIALOGUE_SLOT_NAMES
        ]

        if unknown_slots:
            raise ValueError(
                f"Unknown dialogue slots: {', '.join(unknown_slots)}"
            )

        session.missing_slots = [
            slot
            for slot in dict.fromkeys(required_slots)
            if slot not in session.filled_slots
            or session.filled_slots[slot] in (None, "")
        ]

        session.awaiting_clarification = bool(session.missing_slots)

        self.save_session(session)
        return session

    def set_clarification_state(
        self,
        session_id: str,
        awaiting: bool,
        *,
        missing_slots: list[str] | None = None,
    ) -> DialogueState:
        """Update whether the session is waiting for clarification."""
        session = self.get_or_create_session(session_id)

        session.awaiting_clarification = awaiting

        if missing_slots is not None:
            session.missing_slots = list(dict.fromkeys(missing_slots))

        self.save_session(session)
        return session

    def request_hive_clarification(
        self,
        session_id: str,
        candidate_hive_ids: list[str] | None = None,
    ) -> tuple[DialogueState, str]:
        """
        Mark the session as waiting for a hive identifier and generate
        a targeted clarification question.

        Candidate hive IDs are supplied by the caller. This method never
        guesses a hive.
        """
        session = self.get_or_create_session(session_id)

        session.awaiting_clarification = True
        session.missing_slots = ["hive_id"]

        if candidate_hive_ids:
            candidates = ", ".join(candidate_hive_ids)
            question = f"Which hive do you mean: {candidates}?"
        else:
            question = "Which hive do you mean? Please provide the hive ID."

        session.turn_history.append(
            TurnRecord(
                role="assistant",
                text=question,
                intent="clarification",
                slots={},
            )
        )

        self.save_session(session)

        return session, question

    def clear_tool_execution(
        self,
        session_id: str,
    ) -> DialogueState:
        """Clear the previous tool result when it is no longer current."""
        session = self.get_or_create_session(session_id)
        session.last_tool_execution = {}
        self.save_session(session)
        return session

    def set_last_tool_execution(
        self,
        session_id: str,
        tool_result: dict[str, Any],
    ) -> DialogueState:
        """Store the most recent structured backend/domain result."""
        session = self.get_or_create_session(session_id)
        session.last_tool_execution = dict(tool_result)
        self.save_session(session)
        return session

    # ------------------------------------------------------------------
    # Context handling
    # ------------------------------------------------------------------

    @staticmethod
    def _context_change_requested(
        session: DialogueState,
        incoming_slots: dict[str, Any],
    ) -> bool:
        """
        Return True only when an existing active hive/apiary is replaced
        by a different explicitly supplied hive/apiary.
        """
        new_hive_id = incoming_slots.get("hive_id")
        new_apiary_id = incoming_slots.get("apiary_id")

        hive_changed = (
            session.active_hive_id is not None
            and new_hive_id is not None
            and new_hive_id != session.active_hive_id
        )

        apiary_changed = (
            session.active_apiary_id is not None
            and new_apiary_id is not None
            and new_apiary_id != session.active_apiary_id
        )

        return hive_changed or apiary_changed

    def _merge_slots(
        self,
        session: DialogueState,
        incoming_slots: dict[str, Any],
    ) -> None:
        """Merge non-empty incoming slots into the session."""
        for slot_name, value in incoming_slots.items():
            if value is None or value == "":
                continue

            session.filled_slots[slot_name] = value

            if slot_name in session.missing_slots:
                session.missing_slots.remove(slot_name)

        if not session.missing_slots:
            session.awaiting_clarification = False

    def _recalculate_active_context(
        self,
        session: DialogueState,
    ) -> None:
        """Synchronise active context fields with the retained slots."""
        hive_id = session.filled_slots.get("hive_id")
        apiary_id = session.filled_slots.get("apiary_id")

        session.active_hive_id = hive_id
        session.active_apiary_id = apiary_id

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------

    @staticmethod
    def _normalise_slots(
        slots: dict[str, Any],
    ) -> dict[str, Any]:
        """
        Keep only dialogue slots defined by the project requirements.

        Unknown fields are ignored so NLU-specific metadata does not
        accidentally become persistent conversation state.
        """
        return {
            key: value
            for key, value in slots.items()
            if key in DIALOGUE_SLOT_NAMES
        }

    @staticmethod
    def _validate_session_id(session_id: str) -> None:
        if not isinstance(session_id, str) or not session_id.strip():
            raise ValueError("session_id must be a non-empty string.")
