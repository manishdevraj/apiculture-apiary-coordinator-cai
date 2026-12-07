"""Comprehensive unit tests for Group 58 ApiGuard dialogue state & session manager (Member 1)."""

from __future__ import annotations

import json
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest
from pydantic import ValidationError

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from src.dialogue import (
    DIALOGUE_SLOT_NAMES,
    DialogueSessionManager,
    DialogueState,
    TurnRecord,
)


def test_state_schema_validates_fields_slots_and_tool_status() -> None:
    state = DialogueState(
        session_id="sess-schema-1",
        active_hive_id="H-104",
        active_yard="North Yard",
        filled_slots={
            "hive_id": "H-104",
            "yard": "North Yard",
            "varroa_mite_count": 0.0,
            "honey_supers_on": False,
            "apiary_lead_approved": True,
        },
        missing_slots=["treatment_agent", "treatment_agent"],
        last_tool_execution={"status": "PENDING_APPROVAL", "code": "HONEY_SUPER_REMOVAL_REQUIRED"},
    )
    assert state.missing_slots == ["treatment_agent"]
    assert state.to_dict()["session_id"] == "sess-schema-1"

    # Empty session_id or empty turn text rejected
    with pytest.raises(ValidationError):
        DialogueState(session_id="   ")
    with pytest.raises(ValidationError):
        TurnRecord(role="user", text="   ")

    # Unknown slot rejected both at init and via validate_assignment
    with pytest.raises(ValidationError, match="Unknown dialogue slots"):
        DialogueState(session_id="s1", filled_slots={"not_a_slot": 123})
    with pytest.raises(ValidationError, match="Unknown dialogue slots"):
        state.missing_slots = ["unknown_slot"]

    # Invalid tool status rejected via validate_assignment
    with pytest.raises(ValidationError, match="Invalid tool execution status"):
        state.last_tool_execution = {"status": "DONE"}


def test_session_manager_reads_state_json_path_from_env(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    custom_path = tmp_path / "custom_state.json"
    monkeypatch.setenv("STATE_JSON_PATH", str(custom_path))

    manager = DialogueSessionManager(load_env=False)
    assert manager.state_path == custom_path

    manager.get_or_create_session("sess-env")
    assert custom_path.exists()


def test_session_lifecycle_and_sibling_key_preservation(tmp_path: Path) -> None:
    state_file = tmp_path / "state.json"
    initial_store = {
        "apiaries": [{"apiary_id": "APIARY-NORTH-01"}],
        "hives": [{"hive_id": "H-104", "honey_supers_on": False}],
        "sessions": {},
    }
    state_file.write_text(json.dumps(initial_store, indent=2), encoding="utf-8")

    manager = DialogueSessionManager(state_path=state_file)

    # Read-only get_session on miss returns None without mutating store
    assert manager.get_session("sess-missing") is None
    assert json.loads(state_file.read_text(encoding="utf-8"))["sessions"] == {}

    # Create, read back, and delete session while preserving sibling keys
    created = manager.get_or_create_session("sess-life")
    assert created.session_id == "sess-life"
    fetched = manager.get_session("sess-life")
    assert fetched is not None
    assert fetched.session_id == "sess-life"

    assert manager.delete_session("sess-life") is True
    assert manager.delete_session("sess-life") is False
    assert manager.get_session("sess-life") is None

    persisted = json.loads(state_file.read_text(encoding="utf-8"))
    assert persisted["apiaries"] == initial_store["apiaries"]
    assert persisted["hives"] == initial_store["hives"]
    assert persisted["sessions"] == {}


def test_multiturn_slot_retention_preserves_falsy_and_cross_module_slots(tmp_path: Path) -> None:
    manager = DialogueSessionManager(state_path=tmp_path / "state.json")
    sid = "sess-retain"

    # Turn 1 supplies hive_id + yard + falsy numeric/boolean observations
    s1 = manager.record_turn(
        sid,
        "user",
        "Inspect hive H-104 in North Yard: 0 mites, honey supers off.",
        intent="LOG_INSPECTION",
        slots={
            "hive_id": "H-104",
            "yard": "North Yard",
            "varroa_mite_count": 0.0,
            "honey_supers_on": False,
            "unknown_nlu_meta": "ignored",
        },
    )
    assert s1.active_hive_id == "H-104"
    assert s1.active_yard == "North Yard"
    assert s1.filled_slots["varroa_mite_count"] == 0.0
    assert s1.filled_slots["honey_supers_on"] is False
    assert "unknown_nlu_meta" not in s1.filled_slots

    # Turn 2 adds queen_status & apiary_lead_approved without repeating earlier slots
    s2 = manager.record_turn(
        sid,
        "user",
        "Queen sighted, apiary lead approved.",
        intent="LOG_INSPECTION",
        slots={"queen_status": "SIGHTED", "apiary_lead_approved": True, "brood_frames": 6},
    )
    assert s2.active_hive_id == "H-104"
    assert s2.active_yard == "North Yard"
    assert s2.filled_slots["varroa_mite_count"] == 0.0
    assert s2.filled_slots["honey_supers_on"] is False
    assert s2.filled_slots["queen_status"] == "SIGHTED"
    assert s2.filled_slots["apiary_lead_approved"] is True
    assert s2.filled_slots["brood_frames"] == 6
    assert len(s2.turn_history) == 2

    # Reload from disk to verify persistence
    reloaded = manager.get_session(sid)
    assert reloaded is not None
    assert reloaded.filled_slots == s2.filled_slots


def test_context_switch_clears_stale_slots_and_preserves_history(tmp_path: Path) -> None:
    manager = DialogueSessionManager(state_path=tmp_path / "state.json")
    sid = "sess-switch"

    manager.record_turn(
        sid,
        "user",
        "Inspect H-104: queen sighted, 2 mites.",
        intent="LOG_INSPECTION",
        slots={"hive_id": "H-104", "queen_status": "SIGHTED", "varroa_mite_count": 2.0},
    )
    manager.set_last_tool_execution(
        sid,
        {"status": "SUCCESS", "code": "INSPECTION_RECORDED", "action": "LOG_INSPECTION"},
    )

    # Switching to H-305 clears stale H-104 slots & last tool execution but retains history
    switched = manager.record_turn(
        sid,
        "user",
        "Now check hive H-305 status.",
        intent="QUERY_HIVE_STATUS",
        slots={"hive_id": "H-305"},
    )
    assert switched.active_hive_id == "H-305"
    assert switched.filled_slots == {"hive_id": "H-305"}
    assert switched.last_tool_execution == {}
    assert len(switched.turn_history) == 2

    # Explicit switch_context without any target raises ValueError
    with pytest.raises(ValueError, match="At least one of"):
        manager.switch_context(sid)

    # Switching apiary clears previous active hive
    manager.switch_context(sid, apiary_id="APIARY-NORTH-01")
    after_apiary_switch = manager.switch_context(sid, apiary_id="APIARY-SOUTH-02")
    assert after_apiary_switch.active_apiary_id == "APIARY-SOUTH-02"
    assert after_apiary_switch.active_hive_id is None
    assert "hive_id" not in after_apiary_switch.filled_slots


def test_hive_clarification_and_followup_resolution(tmp_path: Path) -> None:
    manager = DialogueSessionManager(state_path=tmp_path / "state.json")
    sid = "sess-clarify"

    # Without candidate IDs
    state1, q1 = manager.request_hive_clarification(sid)
    assert state1.awaiting_clarification is True
    assert state1.missing_slots == ["hive_id"]
    assert "hive id" in q1.lower()

    # With candidate IDs (e.g., South Yard weak hives)
    state2, q2 = manager.request_hive_clarification(sid, candidate_hive_ids=["H-201", "H-204"])
    assert "H-201, H-204" in q2
    assert len(state2.turn_history) == 2

    # Follow-up supplying hive_id clears awaiting_clarification
    resolved = manager.update_slots(sid, {"hive_id": "H-204", "treatment_agent": "oxalic_acid"})
    assert resolved.awaiting_clarification is False
    assert resolved.missing_slots == []
    assert resolved.active_hive_id == "H-204"


def test_required_slots_and_clarification_state_validation_prevent_corruption(
    tmp_path: Path,
) -> None:
    manager = DialogueSessionManager(state_path=tmp_path / "state.json")
    sid = "sess-req"

    s1 = manager.update_slots(
        sid,
        {"hive_id": "H-104"},
        intent="APPLY_TREATMENT",
        required_slots=["hive_id", "treatment_agent"],
    )
    assert s1.missing_slots == ["treatment_agent"]
    assert s1.awaiting_clarification is True

    # Unknown slot names must raise ValueError BEFORE corrupting state.json
    with pytest.raises(ValueError, match="Unknown dialogue slots"):
        manager.set_clarification_state(sid, True, missing_slots=["bogus_slot"])
    with pytest.raises(ValueError, match="Unknown dialogue slots"):
        manager.update_required_slots(sid, ["bogus_slot"])

    # Session remains clean and reloadable
    reloaded = manager.get_or_create_session(sid)
    assert reloaded.missing_slots == ["treatment_agent"]


@pytest.mark.parametrize("status", ["SUCCESS", "SIMULATED", "FAILED", "PENDING_APPROVAL"])
def test_last_tool_execution_accepts_four_valid_statuses_and_rejects_invalid(
    tmp_path: Path,
    status: str,
) -> None:
    manager = DialogueSessionManager(state_path=tmp_path / "state.json")
    sid = f"sess-tool-{status.lower()}"

    updated = manager.set_last_tool_execution(sid, {"status": status, "code": "TEST_CODE"})
    assert updated.last_tool_execution["status"] == status

    cleared = manager.clear_tool_execution(sid)
    assert cleared.last_tool_execution == {}

    with pytest.raises(ValidationError, match="Invalid tool execution status"):
        manager.set_last_tool_execution(sid, {"status": "COMPLETED_OK"})


def test_corrupt_or_invalid_store_raises_clear_errors(tmp_path: Path) -> None:
    bad_json = tmp_path / "bad.json"
    bad_json.write_text("{not-valid-json", encoding="utf-8")
    with pytest.raises(RuntimeError, match="Unable to read dialogue state"):
        DialogueSessionManager(state_path=bad_json).get_or_create_session("s1")

    non_obj = tmp_path / "list.json"
    non_obj.write_text("[]", encoding="utf-8")
    with pytest.raises(TypeError, match="Expected the JSON state store"):
        DialogueSessionManager(state_path=non_obj).get_or_create_session("s1")

    bad_sessions = tmp_path / "bad_sessions.json"
    bad_sessions.write_text('{"sessions": []}', encoding="utf-8")
    with pytest.raises(TypeError, match="must be a JSON object"):
        DialogueSessionManager(state_path=bad_sessions).get_or_create_session("s1")


def test_thread_safe_concurrent_turn_writes(tmp_path: Path) -> None:
    state_file = tmp_path / "state.json"
    manager = DialogueSessionManager(state_path=state_file)
    sid = "sess-concurrent"
    num_turns = 20

    def _write_turn(idx: int) -> None:
        manager.record_turn(
            sid,
            "user",
            f"Inspection observation #{idx}",
            intent="LOG_INSPECTION",
            slots={"hive_id": "H-104", "varroa_mite_count": float(idx)},
        )

    with ThreadPoolExecutor(max_workers=8) as pool:
        list(pool.map(_write_turn, range(num_turns)))

    persisted = manager.get_session(sid)
    assert persisted is not None
    assert len(persisted.turn_history) == num_turns
    assert persisted.active_hive_id == "H-104"
    assert len(DIALOGUE_SLOT_NAMES) >= 10
