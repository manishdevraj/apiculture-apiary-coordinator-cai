"""Comprehensive unit tests for Group 58 ApiGuard domain store & rules engine (Member 3)."""

from __future__ import annotations

import json
import shutil
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from src.domain import DomainStore, RulesEngine
from src.nlu import ToolResult

VALID_STATUSES = {"SUCCESS", "SIMULATED", "FAILED", "PENDING_APPROVAL"}
DATA_DIR = REPO_ROOT / "data"


@pytest.fixture()
def isolated_domain(tmp_path: Path) -> tuple[DomainStore, RulesEngine]:
    """Copy synthetic datasets into `tmp_path` so tests never mutate tracked `data/*.json`."""
    for filename in ("hives.json", "treatments.json", "rules.json"):
        shutil.copy2(DATA_DIR / filename, tmp_path / filename)

    store = DomainStore(
        hives_path=tmp_path / "hives.json",
        treatments_path=tmp_path / "treatments.json",
        rules_path=tmp_path / "rules.json",
        load_env=False,
    )
    engine = RulesEngine(store=store, reference_date="2026-12-07")
    return store, engine


def test_synthetic_datasets_cover_all_yards_and_scenarios(
    isolated_domain: tuple[DomainStore, RulesEngine],
) -> None:
    store, _ = isolated_domain
    hives = store.list_hives()
    assert len(hives) == 15

    yards = {h["yard"] for h in hives}
    assert yards == {"North Yard", "South Yard", "East Yard"}

    h104 = store.get_hive("H-104")
    h202 = store.get_hive("H-202")
    h305 = store.get_hive("H-305")
    assert h104 is not None and h104["yard"] == "North Yard" and h104["honey_super_installed"] is False
    assert h202 is not None and h202["yard"] == "East Yard" and h202["honey_super_installed"] is True
    assert h305 is not None and h305["yard"] == "North Yard" and h305["honey_super_installed"] is False

    south_weak = store.list_hives(yard="South Yard", colony_strength="weak")
    assert len(south_weak) >= 2
    assert {"H-201", "H-204"}.issubset({h["hive_id"] for h in south_weak})

    rules = store.load_rules()
    assert rules["treatments"]["oxalic_acid"]["cooldown_days"] == 21
    assert rules["treatments"]["formic_acid"]["cooldown_days"] == 28
    assert rules["treatments"]["thymol"]["cooldown_days"] == 30
    assert rules["treatments"]["amitraz"]["cooldown_days"] == 42
    assert rules["treatments"]["fluvalinate"]["cooldown_days"] == 42
    assert rules["treatments"]["coumaphos"]["cooldown_days"] == 42


def test_uc1_routine_inspection_persistence_and_dry_run(
    isolated_domain: tuple[DomainStore, RulesEngine],
) -> None:
    store, engine = isolated_domain
    before = store.get_hive("H-104")
    assert before is not None
    initial_obs = len(before["observations"])

    sim_result = engine.log_inspection(
        "h104",
        queen_status="sighted",
        brood_pattern="solid",
        brood_frames=6,
        varroa_per_100=1.0,
        inspection_date="2026-12-07",
        notes="Dry-run verification.",
        dry_run=True,
    )
    assert isinstance(sim_result, ToolResult)
    assert sim_result.status == "SIMULATED"
    assert sim_result.evidence["persisted"] is False
    assert len(store.get_hive("H-104")["observations"]) == initial_obs

    result = engine.log_inspection(
        "hive 104",
        queen_status="sighted",
        brood_pattern="solid",
        brood_frames=6,
        varroa_per_100=1.0,
        inspection_date="2026-12-07",
        notes="Queen spotted, calm colony.",
    )
    assert result.status == "SUCCESS"
    assert result.action == "LOG_INSPECTION"
    assert result.code == "INSPECTION_RECORDED"
    assert result.evidence["hive_id"] == "H-104"
    assert result.evidence["varroa_per_100"] == pytest.approx(1.0)

    after = store.get_hive("H-104")
    assert after is not None
    assert len(after["observations"]) == initial_obs + 1
    assert after["last_inspection_date"] == "2026-12-07"
    assert after["varroa_per_100"] == pytest.approx(1.0)
    assert "recorded_at_utc" in after["observations"][-1]


def test_uc2_oxalic_acid_cooldown_boundary_math(
    isolated_domain: tuple[DomainStore, RulesEngine],
) -> None:
    store, engine = isolated_domain
    before_count = len(store.list_treatments(hive_id="H-104"))

    # Day 9 (2026-12-07 vs applied 2026-11-28) -> FAILED
    day9 = engine.evaluate_and_log_treatment(
        "H-104",
        "oxalic acid dribble",
        treatment_date="2026-12-07",
    )
    assert day9.status == "FAILED"
    assert day9.code == "COOLDOWN_ACTIVE"
    assert day9.evidence["hive_id"] == "H-104"
    assert day9.evidence["elapsed_days"] == 9
    assert day9.evidence["required_cooldown_days"] == 21
    assert day9.evidence["earliest_eligible_date"] == "2026-12-19"
    assert len(store.list_treatments(hive_id="H-104")) == before_count

    # Day 20 (boundary - 1) -> still FAILED
    day20 = engine.evaluate_and_log_treatment(
        "H-104",
        "OA",
        treatment_date="2026-12-18",
    )
    assert day20.status == "FAILED"
    assert day20.code == "COOLDOWN_ACTIVE"
    assert day20.evidence["elapsed_days"] == 20
    assert day20.evidence["earliest_eligible_date"] == "2026-12-19"

    # Day 21 (exact boundary) -> SUCCESS and persisted
    day21 = engine.evaluate_and_log_treatment(
        "H-104",
        "oxalic_acid",
        treatment_date="2026-12-19",
    )
    assert day21.status == "SUCCESS"
    assert day21.code == "TREATMENT_LOGGED"
    assert day21.evidence["applied_date"] == "2026-12-19"
    assert len(store.list_treatments(hive_id="H-104")) == before_count + 1


@pytest.mark.parametrize("organic_agent", ["formic_acid", "MAQS", "thymol", "apiguard"])
def test_uc3_organic_treatment_with_honey_supers_pending_approval(
    isolated_domain: tuple[DomainStore, RulesEngine],
    organic_agent: str,
) -> None:
    store, engine = isolated_domain
    before_count = len(store.list_treatments(hive_id="H-202"))

    result = engine.evaluate_and_log_treatment(
        "H-202",
        organic_agent,
        treatment_date="2026-12-07",
    )
    assert result.status == "PENDING_APPROVAL"
    assert result.code == "HONEY_SUPER_REMOVAL_REQUIRED"
    assert result.evidence["hive_id"] == "H-202"
    assert result.evidence["honey_super_installed"] is True
    assert result.evidence["prerequisite_action"] == "remove honey supers"
    assert "remove honey supers" in result.message.lower()
    assert len(store.list_treatments(hive_id="H-202")) == before_count


@pytest.mark.parametrize("synthetic_agent", ["amitraz", "fluvalinate", "coumaphos"])
def test_uc3_synthetic_miticide_with_honey_supers_hard_failed(
    isolated_domain: tuple[DomainStore, RulesEngine],
    synthetic_agent: str,
) -> None:
    store, engine = isolated_domain
    before_count = len(store.list_treatments(hive_id="H-202"))

    result = engine.evaluate_and_log_treatment(
        "H-202",
        synthetic_agent,
        treatment_date="2026-12-07",
    )
    assert result.status == "FAILED"
    assert result.code == "HONEY_SUPER_CONTAMINATION"
    assert result.evidence["hive_id"] == "H-202"
    assert result.evidence["honey_super_installed"] is True
    assert len(store.list_treatments(hive_id="H-202")) == before_count


def test_incompatible_active_treatments_and_missing_baseline_inspection_blocked(
    isolated_domain: tuple[DomainStore, RulesEngine],
) -> None:
    store, engine = isolated_domain

    # H-201 has active amitraz applied 2026-11-20 (42-day window -> until 2027-01-01)
    amitraz_conflict = engine.evaluate_and_log_treatment(
        "H-201",
        "oxalic_acid",
        treatment_date="2026-12-07",
    )
    assert amitraz_conflict.status == "FAILED"
    assert amitraz_conflict.code == "INCOMPATIBLE_ACTIVE_TREATMENT"
    assert amitraz_conflict.evidence["active_agent"] == "amitraz"
    assert amitraz_conflict.evidence["earliest_eligible_date"] == "2027-01-01"

    # H-207 has active formic_acid applied 2026-11-25 (14-day active window -> until 2026-12-09)
    formic_thymol_conflict = engine.evaluate_and_log_treatment(
        "H-207",
        "thymol",
        treatment_date="2026-12-07",
    )
    assert formic_thymol_conflict.status == "FAILED"
    assert formic_thymol_conflict.code == "INCOMPATIBLE_ACTIVE_TREATMENT"
    assert formic_thymol_conflict.evidence["active_agent"] == "formic_acid"

    # Uninspected hive must be blocked before chemical treatment
    hives = json.loads(store.hives_path.read_text(encoding="utf-8"))
    hives.append(
        {
            "hive_id": "H-401",
            "yard": "East Yard",
            "apiary_id": "APIARY-EAST-03",
            "queen_status": "UNKNOWN",
            "brood_pattern": None,
            "brood_frames": None,
            "varroa_per_100": None,
            "honey_super_installed": False,
            "honey_supers_on": False,
            "last_inspection_date": None,
            "colony_strength": "weak",
            "observations": [],
        }
    )
    store.hives_path.write_text(json.dumps(hives, indent=2), encoding="utf-8")

    missing_baseline = engine.evaluate_and_log_treatment(
        "H-401",
        "oxalic_acid",
        treatment_date="2026-12-07",
    )
    assert missing_baseline.status == "FAILED"
    assert missing_baseline.code == "MISSING_BASELINE_INSPECTION"


def test_uc4_simulated_maintenance_ticket_on_h305(
    isolated_domain: tuple[DomainStore, RulesEngine],
) -> None:
    store, engine = isolated_domain
    result = engine.queue_maintenance_ticket(
        "H-305",
        "comb_replacement",
        scheduled_date="2026-12-10",
        notes="Replace darkened outer brood frames.",
    )
    assert result.status == "SIMULATED"
    assert result.action == "QUEUE_MAINTENANCE"
    assert result.code == "MAINTENANCE_TICKET_SIMULATED"
    assert result.evidence["hive_id"] == "H-305"
    assert result.evidence["intervention_type"] == "COMB_REPLACEMENT"
    assert result.evidence["simulated"] is True
    assert result.evidence["ticket_id"] == "WO-305-01"

    hive = store.get_hive("H-305")
    assert hive is not None
    assert len(hive["work_orders"]) == 1
    assert hive["work_orders"][0]["status"] == "SIMULATED"


@pytest.mark.parametrize("action_name", ["REQUEENING", "COLONY_SPLIT", "BROOD_DESTRUCTION"])
def test_approval_gated_interventions_require_apiary_lead_approval(
    isolated_domain: tuple[DomainStore, RulesEngine],
    action_name: str,
) -> None:
    store, engine = isolated_domain

    # Unapproved -> PENDING_APPROVAL
    pending = engine.evaluate_intervention(
        "H-201",
        action_name,
        apiary_lead_approved=False,
    )
    assert pending.status == "PENDING_APPROVAL"
    assert pending.code == "APIARY_LEAD_APPROVAL_REQUIRED"
    assert pending.evidence["apiary_lead_approved"] is False

    # Even queue_maintenance_ticket cannot bypass the approval gate
    bypass_attempt = engine.queue_maintenance_ticket("H-201", action_name.lower())
    assert bypass_attempt.status == "PENDING_APPROVAL"
    assert bypass_attempt.code == "APIARY_LEAD_APPROVAL_REQUIRED"

    # Explicitly approved -> SUCCESS and logged
    approved = engine.evaluate_intervention(
        "H-201",
        action_name,
        apiary_lead_approved=True,
        scheduled_date="2026-12-08",
    )
    assert approved.status == "SUCCESS"
    assert approved.code == "INTERVENTION_APPROVED_AND_LOGGED"
    assert approved.evidence["apiary_lead_approved"] is True
    hive = store.get_hive("H-201")
    assert hive is not None
    assert any(wo["action"] == action_name and wo["status"] == "APPROVED" for wo in hive["work_orders"])


def test_uc5_yard_eligibility_and_overdue_filtering(
    isolated_domain: tuple[DomainStore, RulesEngine],
) -> None:
    _, engine = isolated_domain

    result = engine.query_eligibility(
        yard="North Yard",
        treatment_agent="thymol",
        as_of_date="2026-12-07",
    )
    assert result.status == "SUCCESS"
    assert result.code == "ELIGIBILITY_EVALUATED"
    assert result.evidence["yard"] == "North Yard"
    assert result.evidence["treatment_agent"] == "thymol"
    assert set(result.evidence["overdue_hives"]) == {"H-101", "H-102"}
    assert {"H-101", "H-102", "H-104", "H-305"}.issubset(set(result.evidence["eligible_hives"]))
    assert "H-103" not in result.evidence["eligible_hives"]  # honey supers on

    overdue_only = engine.query_eligibility(
        yard="NY",
        treatment_agent="apiguard",
        as_of_date="2026-12-07",
        overdue_only=True,
    )
    assert overdue_only.status == "SUCCESS"
    assert overdue_only.evidence["eligible_hives"] == ["H-101", "H-102"]


def test_neg1_unknown_hive_returns_failed_without_keyerror(
    isolated_domain: tuple[DomainStore, RulesEngine],
) -> None:
    store, engine = isolated_domain
    assert store.get_hive("H-999") is None
    assert store.append_inspection("H-999", {"notes": "ghost"}) is None
    assert store.append_treatment("H-999", "oxalic_acid", "2026-12-07") is None
    assert store.append_work_order("H-999", "COMB_REPLACEMENT") is None

    results = [
        engine.get_hive_status("H-999"),
        engine.log_inspection("H-999", queen_status="SIGHTED", varroa_per_100=1.0),
        engine.evaluate_and_log_treatment("H-999", "oxalic_acid", treatment_date="2026-12-07"),
        engine.evaluate_intervention("H-999", "REQUEENING"),
        engine.queue_maintenance_ticket("H-999", "comb_replacement"),
        engine.query_eligibility(hive_id="H-999", treatment_agent="thymol"),
    ]
    for res in results:
        assert isinstance(res, ToolResult)
        assert res.status == "FAILED"
        assert res.code == "UNKNOWN_HIVE_ID"
        assert res.status in VALID_STATUSES


def test_orchestrator_execute_protocol_and_status_invariants(
    isolated_domain: tuple[DomainStore, RulesEngine],
) -> None:
    _, engine = isolated_domain

    outcomes = [
        engine.execute("QUERY_HIVE_STATUS", {"hive_id": "H-305"}, session_id="s1"),
        engine.execute(
            "LOG_INSPECTION",
            {"hive_id": "H-305", "queen_status": "SIGHTED", "varroa_mite_count": 1.2},
            session_id="s1",
        ),
        engine.execute(
            "APPLY_TREATMENT",
            {"hive_id": "H-104", "treatment_agent": "OXALIC_ACID", "treatment_date": "2026-12-07"},
            session_id="s1",
        ),
        engine.execute(
            "APPLY_TREATMENT",
            {"hive_id": "H-202", "treatment_agent": "FORMIC_ACID", "treatment_date": "2026-12-07"},
            session_id="s1",
        ),
        engine.execute(
            "QUEUE_MAINTENANCE",
            {"hive_id": "H-305", "intervention_type": "COMB_REPLACEMENT"},
            session_id="s1",
        ),
        engine.execute(
            "QUERY_ELIGIBILITY",
            {"yard": "North Yard", "treatment_agent": "THYMOL"},
            session_id="s1",
        ),
        engine.execute("UNKNOWN_INTENT", {}, session_id="s1"),
    ]
    expected_statuses = [
        "SUCCESS",
        "SUCCESS",
        "FAILED",
        "PENDING_APPROVAL",
        "SIMULATED",
        "SUCCESS",
        "FAILED",
    ]
    for outcome, expected in zip(outcomes, expected_statuses, strict=True):
        assert isinstance(outcome, ToolResult)
        assert outcome.status in VALID_STATUSES
        assert outcome.status == expected


def test_thread_safe_concurrent_atomic_writes(
    isolated_domain: tuple[DomainStore, RulesEngine],
) -> None:
    store, engine = isolated_domain
    initial = len(store.get_hive("H-305")["observations"])
    num_workers = 20

    def _log(idx: int) -> ToolResult:
        return engine.log_inspection(
            "H-305",
            queen_status="SIGHTED",
            brood_frames=6,
            varroa_per_100=1.0 + (idx * 0.1),
            inspection_date="2026-12-07",
            notes=f"Concurrent inspection #{idx}",
        )

    with ThreadPoolExecutor(max_workers=8) as pool:
        results = list(pool.map(_log, range(num_workers)))

    assert all(r.status == "SUCCESS" for r in results)

    # Confirm JSON file is intact and every single concurrent observation survived
    persisted_hives = json.loads(store.hives_path.read_text(encoding="utf-8"))
    h305 = next(h for h in persisted_hives if h["hive_id"] == "H-305")
    assert len(h305["observations"]) == initial + num_workers
