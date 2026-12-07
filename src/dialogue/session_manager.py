"""Thread-safe JSON dialogue session manager for Group 58 ApiGuard (Member 1)."""

from __future__ import annotations

import json
import os
import tempfile
import threading
from pathlib import Path
from typing import Any

from dotenv import load_dotenv

from .state_schema import (
    DIALOGUE_SLOT_NAMES,
    DialogueState,
    TurnRecord,
)

PROJECT_ROOT = Path(__file__).resolve().parents[2]


class DialogueSessionManager:
    """Manage persistent conversational state for Group 58.

    The manager owns only the `sessions` section of `STATE_JSON_PATH` (default
    `data/state.json`). Other top-level data, such as apiaries and hives maintained
    by the domain module, is preserved unchanged.
    """

    def __init__(
        self,
        state_path: str | Path | None = None,
        *,
        load_env: bool = True,
    ) -> None:
        if state_path is not None:
            resolved = Path(state_path)
        else:
            if load_env:
                load_dotenv(dotenv_path=PROJECT_ROOT / ".env", override=False)
            raw_env = os.getenv("STATE_JSON_PATH", "").strip()
            if raw_env:
                candidate = Path(raw_env)
                resolved = candidate if candidate.is_absolute() else (PROJECT_ROOT / candidate)
            else:
                resolved = PROJECT_ROOT / "data" / "state.json"

        self.state_path = resolved
        self.state_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()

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
            raise TypeError(
                f"Expected the JSON state store to contain an object: {self.state_path}"
            )

        if "sessions" not in data:
            data["sessions"] = {}

        if not isinstance(data["sessions"], dict):
            raise TypeError(
                "The 'sessions' section of state.json must be a JSON object."
            )

        return data

    def _save_store(self, store: dict[str, Any]) -> None:
        """Atomically persist the complete runtime JSON store."""
        self.state_path.parent.mkdir(parents=True, exist_ok=True)
        tmp_path: str | None = None
        try:
            with tempfile.NamedTemporaryFile(
                mode="w",
                encoding="utf-8",
                dir=str(self.state_path.parent),
                prefix=f".{self.state_path.stem}_",
                suffix=".tmp",
                delete=False,
            ) as tmp_file:
                tmp_path = tmp_file.name
                json.dump(store, tmp_file, indent=2, ensure_ascii=False)
                tmp_file.write("\n")
                tmp_file.flush()
                os.fsync(tmp_file.fileno())
            os.replace(tmp_path, self.state_path)
        except OSError as exc:
            if tmp_path and os.path.exists(tmp_path):
                os.unlink(tmp_path)
            raise RuntimeError(
                f"Unable to write dialogue state to {self.state_path}"
            ) from exc

    # ------------------------------------------------------------------
    # Session lifecycle
    # ------------------------------------------------------------------

    def get_session(self, session_id: str) -> DialogueState | None:
        """Return an existing session without creating a new one on miss."""
        self._validate_session_id(session_id)
        with self._lock:
            store = self._load_store()
            raw_session = store["sessions"].get(session_id)
            if raw_session is None:
                return None
            try:
                return DialogueState.model_validate(raw_session)
            except ValueError as exc:
                raise RuntimeError(
                    f"Session '{session_id}' in state.json does not match "
                    "the dialogue state schema."
                ) from exc

    def get_or_create_session(self, session_id: str) -> DialogueState:
        """Return an existing session or create a new one."""
        self._validate_session_id(session_id)
        with self._lock:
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
        with self._lock:
            store = self._load_store()
            store["sessions"][session.session_id] = session.to_dict()
            self._save_store(store)
            return session

    def delete_session(self, session_id: str) -> bool:
        """Delete a stored dialogue session while preserving all other store keys."""
        self._validate_session_id(session_id)
        with self._lock:
            if not self.state_path.exists():
                return False
            store = self._load_store()
            if session_id not in store["sessions"]:
                return False
            del store["sessions"][session_id]
            self._save_store(store)
            return True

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
        """Add a conversational turn and optionally update dialogue slots.

        Slots omitted by the current turn remain available from earlier
        turns unless an explicit context switch is detected.
        """
        with self._lock:
            session = self.get_or_create_session(session_id)
            incoming_slots = self._normalise_slots(slots or {})

            if self._context_change_requested(session, incoming_slots):
                session = self.switch_context(
                    session_id,
                    hive_id=incoming_slots.get("hive_id"),
                    apiary_id=incoming_slots.get("apiary_id"),
                    yard=incoming_slots.get("yard"),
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
        """Merge newly extracted slots into the current session.

        Previously collected values are retained when the current turn
        does not repeat them.
        """
        with self._lock:
            session = self.get_or_create_session(session_id)
            incoming_slots = self._normalise_slots(slots)

            if self._context_change_requested(session, incoming_slots):
                session = self.switch_context(
                    session_id,
                    hive_id=incoming_slots.get("hive_id"),
                    apiary_id=incoming_slots.get("apiary_id"),
                    yard=incoming_slots.get("yard"),
                )

            if intent is not None:
                session.current_intent = intent

            self._merge_slots(session, incoming_slots)

            if required_slots is not None:
                self._validate_slot_names(required_slots)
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
        yard: str | None = None,
    ) -> DialogueState:
        """Explicitly switch the active conversational context.

        A genuine switch clears stale task-specific slots and execution
        state while preserving the complete conversation history.
        """
        if hive_id is None and apiary_id is None and yard is None:
            raise ValueError(
                "At least one of hive_id, apiary_id, or yard must be provided."
            )

        with self._lock:
            session = self.get_or_create_session(session_id)

            current_hive = session.active_hive_id
            current_apiary = session.active_apiary_id
            current_yard = session.active_yard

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
            yard_changed = (
                current_yard is not None
                and yard is not None
                and yard != current_yard
            )

            if hive_changed or apiary_changed or yard_changed:
                session.filled_slots = {}
                session.missing_slots = []
                session.awaiting_clarification = False
                session.current_intent = None
                session.last_tool_execution = {}

            if (apiary_changed or yard_changed) and hive_id is None:
                session.active_hive_id = None
                session.filled_slots.pop("hive_id", None)

            if hive_id is not None:
                session.active_hive_id = hive_id
                session.filled_slots["hive_id"] = hive_id

            if apiary_id is not None:
                session.active_apiary_id = apiary_id
                session.filled_slots["apiary_id"] = apiary_id

            if yard is not None:
                session.active_yard = yard
                session.filled_slots["yard"] = yard

            self.save_session(session)
            return session

    def update_required_slots(
        self,
        session_id: str,
        required_slots: list[str],
    ) -> DialogueState:
        """Determine which required dialogue slots are still missing."""
        self._validate_slot_names(required_slots)
        with self._lock:
            session = self.get_or_create_session(session_id)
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
        if missing_slots is not None:
            self._validate_slot_names(missing_slots)
        with self._lock:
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
        """Mark the session as waiting for a hive identifier and generate a question.

        Candidate hive IDs are supplied by the caller. This method never guesses a hive.
        """
        with self._lock:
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
        with self._lock:
            session = self.get_or_create_session(session_id)
            session.last_tool_execution = {}
            self.save_session(session)
            return session

    def set_last_tool_execution(
        self,
        session_id: str,
        tool_result: dict[str, Any],
    ) -> DialogueState:
        """Store the most recent structured backend/domain result (validated status envelope)."""
        with self._lock:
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
        """Return True only when an existing active hive/apiary/yard is replaced."""
        new_hive_id = incoming_slots.get("hive_id")
        new_apiary_id = incoming_slots.get("apiary_id")
        new_yard = incoming_slots.get("yard")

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
        yard_changed = (
            session.active_yard is not None
            and new_yard is not None
            and new_yard != session.active_yard
        )
        return hive_changed or apiary_changed or yard_changed

    def _merge_slots(
        self,
        session: DialogueState,
        incoming_slots: dict[str, Any],
    ) -> None:
        """Merge non-empty incoming slots into the session."""
        updated_filled = dict(session.filled_slots)
        updated_missing = list(session.missing_slots)

        for slot_name, value in incoming_slots.items():
            if value is None or value == "":
                continue
            updated_filled[slot_name] = value
            if slot_name in updated_missing:
                updated_missing.remove(slot_name)

        session.filled_slots = updated_filled
        session.missing_slots = updated_missing
        if not session.missing_slots:
            session.awaiting_clarification = False

    def _recalculate_active_context(
        self,
        session: DialogueState,
    ) -> None:
        """Synchronise active context fields with the retained slots."""
        session.active_hive_id = session.filled_slots.get("hive_id")
        session.active_apiary_id = session.filled_slots.get("apiary_id")
        session.active_yard = session.filled_slots.get("yard")

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------

    @staticmethod
    def _normalise_slots(
        slots: dict[str, Any],
    ) -> dict[str, Any]:
        """Keep only dialogue slots defined in `DIALOGUE_SLOT_NAMES`."""
        return {
            key: value
            for key, value in slots.items()
            if key in DIALOGUE_SLOT_NAMES
        }

    @staticmethod
    def _validate_slot_names(slot_names: list[str]) -> None:
        unknown_slots = [slot for slot in slot_names if slot not in DIALOGUE_SLOT_NAMES]
        if unknown_slots:
            raise ValueError(f"Unknown dialogue slots: {', '.join(unknown_slots)}")

    @staticmethod
    def _validate_session_id(session_id: str) -> None:
        if not isinstance(session_id, str) or not session_id.strip():
            raise ValueError("session_id must be a non-empty string.")
