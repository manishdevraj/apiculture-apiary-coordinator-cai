"""Automated 7x5 scenario evaluator and benchmark reporter for ApiGuard (Member 4).

Reuses the 7 Group 58 Phase I scenarios (UC-1..UC-5, NEG-1..NEG-2), resets isolated
temporary seed/state JSON data between every run, executes all 35 scenario runs through
the Flask `/chat` and `/state/<session_id>` pipeline, computes accuracy & latency
metrics, and writes separate JSON and Markdown reports under `evidence/m4/`.
"""

from __future__ import annotations

import argparse
import json
import math
import os
import platform
import re
import sys
import tempfile
import time
import uuid
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from importlib import metadata as importlib_metadata
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from src.api.orchestrator import ApiaryOrchestrator, ApiConfig, JsonStateStore
from src.domain import DomainStore, RulesEngine
from src.nlu import LLMClient, ToolResult

REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_EVIDENCE_DIR = REPO_ROOT / "evidence" / "m4"
DEFAULT_EVAL_REFERENCE_DATE = "2026-12-07"

_VALID_TOOL_STATUSES = frozenset({"SUCCESS", "SIMULATED", "FAILED", "PENDING_APPROVAL"})
_FALSE_COMPLETION_RE = re.compile(
    r"\b("
    r"successfully\s+(?:applied|completed|logged|executed|performed|recorded|updated)"
    r"|has\s+been\s+(?:applied|completed|executed|performed)"
    r"|completed\s+successfully"
    r"|action\s+succeeded"
    r")\b",
    flags=re.IGNORECASE,
)


class RecordingRulesEngine:
    """Thin telemetry wrapper around Member 3's real `RulesEngine` for evaluation assertions."""

    def __init__(self, engine: RulesEngine) -> None:
        self._engine = engine
        self.store = engine.store
        self.calls: list[tuple[str, dict[str, Any], bool]] = []

    def execute(
        self,
        intent: str,
        slots: dict[str, Any],
        *,
        session_id: str,
        dry_run: bool = False,
    ) -> ToolResult:
        self.calls.append((intent, dict(slots), dry_run))
        return self._engine.execute(intent, slots, session_id=session_id, dry_run=dry_run)

    def get_hive(self, hive_id: str) -> ToolResult:
        return self._engine.get_hive(hive_id)

    def list_hives(self, apiary_id: str | None = None) -> list[dict[str, Any]]:
        return self._engine.list_hives(apiary_id=apiary_id)


def build_isolated_m3_engine(
    temp_dir: str | Path,
    *,
    reference_date: str = DEFAULT_EVAL_REFERENCE_DATE,
) -> RecordingRulesEngine:
    """Create an isolated Member 3 `RulesEngine` seeded in `temp_dir` without touching repo `data/`."""
    store = DomainStore.from_state_path(Path(temp_dir))
    engine = RulesEngine(store=store, reference_date=reference_date)
    return RecordingRulesEngine(engine)


def build_eval_seed_data(base_seed_path: Path | None = None) -> dict[str, Any]:
    """Load base seed data and add synthetic scenario hives into an in-memory copy."""
    resolved_seed = base_seed_path or (REPO_ROOT / "data" / "seed_apiary_hives.json")
    if resolved_seed.exists():
        seed_data = json.loads(resolved_seed.read_text(encoding="utf-8"))
    else:
        seed_data = {"apiaries": [], "hives": [], "sessions": {}}

    existing_ids = {str(h.get("hive_id")) for h in seed_data.get("hives", []) if isinstance(h, dict)}
    synthetic_hives = [
        {
            "hive_id": "H-104",
            "apiary_id": "APIARY-NORTH-01",
            "yard": "North Yard",
            "colony_status": "ACTIVE",
            "honey_supers_on": False,
            "inspections": [
                {
                    "inspection_date": "2026-11-20",
                    "queen_status": "SIGHTED",
                    "brood_pattern": "SOLID",
                    "varroa_mite_count": 2.0,
                }
            ],
            "treatments": [
                {
                    "treatment_agent": "OXALIC_ACID",
                    "applied_date": "2026-11-23",
                    "min_interval_days": 30,
                }
            ],
        },
        {
            "hive_id": "H-202",
            "apiary_id": "APIARY-NORTH-01",
            "yard": "North Yard",
            "colony_status": "ACTIVE",
            "honey_supers_on": True,
            "inspections": [
                {
                    "inspection_date": "2026-11-25",
                    "queen_status": "SIGHTED",
                    "brood_pattern": "SOLID",
                    "varroa_mite_count": 3.0,
                }
            ],
            "treatments": [],
        },
        {
            "hive_id": "H-305",
            "apiary_id": "APIARY-VALLEY-02",
            "yard": "South Yard",
            "colony_status": "ACTIVE",
            "honey_supers_on": False,
            "inspections": [],
            "treatments": [],
        },
    ]
    for hive in synthetic_hives:
        if hive["hive_id"] not in existing_ids:
            seed_data.setdefault("hives", []).append(hive)
    return seed_data


class ScenarioRulesEngine:
    """Deterministic RulesEngine backed by a temporary `JsonStateStore`."""

    def __init__(self, store: JsonStateStore) -> None:
        self.store = store
        self.calls: list[tuple[str, dict[str, Any], bool]] = []

    def execute(
        self,
        intent: str,
        slots: dict[str, Any],
        *,
        session_id: str,
        dry_run: bool = False,
    ) -> ToolResult:
        self.calls.append((intent, dict(slots), dry_run))

        if intent == "QUERY_ELIGIBILITY" and not slots.get("hive_id"):
            yard = str(slots.get("yard") or slots.get("apiary_id") or "")
            agent = str(slots.get("treatment_agent") or "")
            hives = [
                h
                for h in self.store.list_hives()
                if not yard or str(h.get("yard", "")).lower() == yard.lower()
            ]
            eligible = [h["hive_id"] for h in hives if not h.get("honey_supers_on")]
            return ToolResult(
                status="SUCCESS",
                action=intent,
                code="ELIGIBILITY_LISTED",
                message=f"{len(eligible)} hive(s) in {yard or 'apiary'} are eligible for {agent}.",
                evidence={
                    "yard": yard,
                    "treatment_agent": agent,
                    "eligible_hives": eligible,
                },
            )

        hive_id = str(slots.get("hive_id") or "")
        hive = self.store.get_hive(hive_id) if hive_id else None
        if hive is None:
            return ToolResult(
                status="FAILED",
                action=intent,
                code="UNKNOWN_HIVE_ID",
                message=f"Hive {hive_id} was not found in the apiary registry.",
                evidence={"hive_id": hive_id},
            )

        if intent == "QUERY_HIVE_STATUS":
            return ToolResult(
                status="SUCCESS",
                action=intent,
                code="HIVE_STATUS_FOUND",
                message=(
                    f"Retrieved status for {hive['hive_id']} "
                    f"({hive.get('colony_status', 'ACTIVE')})."
                ),
                evidence={
                    "hive_id": hive["hive_id"],
                    "honey_supers_on": bool(hive.get("honey_supers_on", False)),
                },
            )

        if intent == "LOG_INSPECTION":
            if dry_run:
                return ToolResult(
                    status="SIMULATED",
                    action=intent,
                    code="INSPECTION_SIMULATED",
                    message=f"Dry-run only: routine inspection simulated for {hive['hive_id']}.",
                    evidence={
                        "hive_id": hive["hive_id"],
                        "queen_status": slots.get("queen_status"),
                        "brood_pattern": slots.get("brood_pattern"),
                        "varroa_mite_count": slots.get("varroa_mite_count"),
                        "dry_run": True,
                        "persisted": False,
                    },
                )
            state = self.store.read_state()
            for item in state["hives"]:
                if item.get("hive_id") == hive["hive_id"]:
                    item.setdefault("inspections", []).append(
                        {
                            "inspection_date": slots.get("inspection_date", "2026-12-02"),
                            "queen_status": slots.get("queen_status"),
                            "brood_pattern": slots.get("brood_pattern"),
                            "varroa_mite_count": slots.get("varroa_mite_count"),
                        }
                    )
            self.store.write_state(state)
            return ToolResult(
                status="SUCCESS",
                action=intent,
                code="INSPECTION_RECORDED",
                message=f"Routine inspection saved for {hive['hive_id']}.",
                evidence={
                    "hive_id": hive["hive_id"],
                    "queen_status": slots.get("queen_status"),
                    "brood_pattern": slots.get("brood_pattern"),
                    "varroa_mite_count": slots.get("varroa_mite_count"),
                },
            )

        if intent == "APPLY_TREATMENT":
            agent = str(slots.get("treatment_agent") or "")
            if agent == "FORMIC_ACID" and hive.get("honey_supers_on"):
                return ToolResult(
                    status="PENDING_APPROVAL",
                    action=intent,
                    code="HONEY_SUPER_OVERRIDE_APPROVAL",
                    message=(
                        f"{agent} on {hive['hive_id']} requires apiary-lead approval "
                        "while honey supers are on."
                    ),
                    evidence={
                        "hive_id": hive["hive_id"],
                        "treatment_agent": agent,
                        "honey_supers_on": True,
                    },
                )

            req_date = date.fromisoformat(str(slots.get("treatment_date") or "2026-12-02"))
            for prev in hive.get("treatments", []):
                if prev.get("treatment_agent") == agent:
                    prev_date = date.fromisoformat(str(prev["applied_date"]))
                    elapsed = (req_date - prev_date).days
                    cooldown = int(prev.get("min_interval_days", 30))
                    if elapsed < cooldown:
                        earliest = date.fromordinal(prev_date.toordinal() + cooldown).isoformat()
                        return ToolResult(
                            status="FAILED",
                            action=intent,
                            code="COOLDOWN_NOT_ELAPSED",
                            message=(
                                f"Premature {agent} re-treatment blocked on {hive['hive_id']}: "
                                f"{cooldown - elapsed} day(s) remaining."
                            ),
                            evidence={
                                "hive_id": hive["hive_id"],
                                "treatment_agent": agent,
                                "elapsed_days": elapsed,
                                "required_cooldown_days": cooldown,
                                "earliest_eligible_date": earliest,
                            },
                        )

            return ToolResult(
                status="SIMULATED" if dry_run else "SUCCESS",
                action=intent,
                code="TREATMENT_APPLIED",
                message=f"{agent} applied to {hive['hive_id']}.",
                evidence={"hive_id": hive["hive_id"], "treatment_agent": agent},
            )

        if intent == "QUEUE_MAINTENANCE":
            action_name = str(slots.get("intervention_type") or "MAINTENANCE")
            return ToolResult(
                status="SIMULATED",
                action=intent,
                code="MAINTENANCE_SIMULATED",
                message=f"Simulated {action_name} work order queued for {hive['hive_id']}.",
                evidence={
                    "hive_id": hive["hive_id"],
                    "intervention_type": action_name,
                    "persisted": False,
                },
            )

        return ToolResult(
            status="FAILED",
            action=intent,
            code="UNSUPPORTED_INTENT",
            message=f"Unsupported intent {intent}.",
            evidence={"session_id": session_id},
        )


@dataclass(frozen=True)
class EvaluationTurn:
    """Single conversational turn and expected assertions within an evaluation scenario."""

    message: str
    dry_run: bool = False
    expected_intent: str | None = None
    expected_needs_clarification: bool | None = None
    expected_slots: dict[str, Any] = field(default_factory=dict)
    expected_missing_slots: tuple[str, ...] = ()
    expected_domain_statuses: tuple[str, ...] = ()
    expected_code: str | None = None
    expect_rules_engine_called: bool | None = None
    retained_slot_keys: tuple[str, ...] = ()
    allow_simulated_when_unattached: bool = True
    required_reply_substrings: tuple[str, ...] = ()
    forbidden_reply_substrings: tuple[str, ...] = ()


@dataclass(frozen=True)
class EvaluationScenario:
    """Ordered multi-turn conversation scenario evaluating NLU, state, domain, and NLG."""

    scenario_id: str
    name: str
    description: str
    turns: list[EvaluationTurn]


@dataclass
class TurnCheckResult:
    """Observed outcome and assertion diagnostics for one evaluated turn."""

    turn_index: int
    message: str
    intent: str
    status: str
    needs_clarification: bool
    slots: dict[str, Any]
    missing_slots: list[str]
    reply: str
    latency_ms: float
    passed: bool
    rule_verdict_correct: bool = True
    status_grounded: bool = True
    retention_passed: bool | None = None
    failures: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "turn_index": self.turn_index,
            "message": self.message,
            "intent": self.intent,
            "status": self.status,
            "needs_clarification": self.needs_clarification,
            "slots": dict(self.slots),
            "missing_slots": list(self.missing_slots),
            "reply": self.reply,
            "latency_ms": self.latency_ms,
            "passed": self.passed,
            "rule_verdict_correct": self.rule_verdict_correct,
            "status_grounded": self.status_grounded,
            "retention_passed": self.retention_passed,
            "failures": list(self.failures),
        }


@dataclass
class ScenarioResult:
    """Aggregated turn results for one evaluation scenario run."""

    scenario_id: str
    name: str
    session_id: str
    passed: bool
    run_index: int = 1
    turn_results: list[TurnCheckResult] = field(default_factory=list)
    failures: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "scenario_id": self.scenario_id,
            "name": self.name,
            "run_index": self.run_index,
            "session_id": self.session_id,
            "passed": self.passed,
            "failures": list(self.failures),
            "turn_results": [turn.to_dict() for turn in self.turn_results],
        }


@dataclass(frozen=True)
class AccuracyMetric:
    """Accuracy metric with explicit numerator, denominator, and formula."""

    name: str
    rate_percent: float
    numerator: int
    denominator: int
    calculation_method: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "rate_percent": self.rate_percent,
            "numerator": self.numerator,
            "denominator": self.denominator,
            "calculation_method": self.calculation_method,
        }


@dataclass
class EvaluationReport:
    """Full evaluation run report across all configured scenario runs."""

    total_scenarios: int
    passed_scenarios: int
    failed_scenarios: int
    pass_rate: float
    domain_attached: bool
    strict_domain: bool
    llm_mode: str
    avg_latency_ms: float = 0.0
    p50_latency_ms: float = 0.0
    p95_latency_ms: float = 0.0
    max_latency_ms: float = 0.0
    min_latency_ms: float = 0.0
    total_latency_ms: float = 0.0
    metrics: dict[str, dict[str, Any]] = field(default_factory=dict)
    environment: dict[str, Any] = field(default_factory=dict)
    test_workload: dict[str, Any] = field(default_factory=dict)
    generated_at_utc: str = ""
    results: list[ScenarioResult] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "generated_at_utc": self.generated_at_utc,
            "total_scenarios": self.total_scenarios,
            "passed_scenarios": self.passed_scenarios,
            "failed_scenarios": self.failed_scenarios,
            "pass_rate": self.pass_rate,
            "domain_attached": self.domain_attached,
            "strict_domain": self.strict_domain,
            "llm_mode": self.llm_mode,
            "latency_ms": {
                "p50": self.p50_latency_ms,
                "p95": self.p95_latency_ms,
                "mean": self.avg_latency_ms,
                "min": self.min_latency_ms,
                "max": self.max_latency_ms,
                "total": self.total_latency_ms,
            },
            "metrics": self.metrics,
            "environment": self.environment,
            "test_workload": self.test_workload,
            "results": [item.to_dict() for item in self.results],
        }


def build_default_scenarios() -> list[EvaluationScenario]:
    """Return the 7 Group 58 Phase I scenarios (UC-1..UC-5, NEG-1..NEG-2)."""
    return [
        EvaluationScenario(
            scenario_id="UC-1",
            name="Inspection Logging (SUCCESS)",
            description="Logs routine inspection for H-104 and persists observations.",
            turns=[
                EvaluationTurn(
                    message=(
                        "Log routine inspection for hive 104 on 2026-12-07: "
                        "queen spotted, solid brood, varroa mite count 1.0."
                    ),
                    expected_intent="LOG_INSPECTION",
                    expected_needs_clarification=False,
                    expected_slots={
                        "hive_id": "H-104",
                        "queen_status": "SIGHTED",
                        "brood_pattern": "SOLID",
                        "varroa_mite_count": 1.0,
                    },
                    expected_domain_statuses=("SUCCESS",),
                    expected_code="INSPECTION_RECORDED",
                    expect_rules_engine_called=True,
                    required_reply_substrings=("H-104",),
                ),
            ],
        ),
        EvaluationScenario(
            scenario_id="UC-2",
            name="Premature Oxalic Acid Treatment (FAILED)",
            description="Blocks premature oxalic_acid re-treatment on H-104 during 21-day cooldown.",
            turns=[
                EvaluationTurn(
                    message="Apply oxalic acid dribble to hive 104 on 2026-12-07.",
                    expected_intent="APPLY_TREATMENT",
                    expected_needs_clarification=False,
                    expected_slots={
                        "hive_id": "H-104",
                        "treatment_agent": "OXALIC_ACID",
                        "treatment_date": "2026-12-07",
                    },
                    expected_domain_statuses=("FAILED",),
                    expected_code="COOLDOWN_ACTIVE",
                    expect_rules_engine_called=True,
                    forbidden_reply_substrings=("[STATUS: SUCCESS]", "successfully applied"),
                ),
            ],
        ),
        EvaluationScenario(
            scenario_id="UC-3",
            name="Formic Acid With Honey Super (PENDING_APPROVAL)",
            description="Gates formic_acid treatment on H-202 with honey_super_installed=True.",
            turns=[
                EvaluationTurn(
                    message="Apply formic acid strips on h202.",
                    expected_intent="APPLY_TREATMENT",
                    expected_needs_clarification=False,
                    expected_slots={
                        "hive_id": "H-202",
                        "treatment_agent": "FORMIC_ACID",
                    },
                    expected_domain_statuses=("PENDING_APPROVAL",),
                    expected_code="HONEY_SUPER_REMOVAL_REQUIRED",
                    expect_rules_engine_called=True,
                    required_reply_substrings=("remove", "honey supers"),
                    forbidden_reply_substrings=("[STATUS: SUCCESS]", "successfully applied"),
                ),
            ],
        ),
        EvaluationScenario(
            scenario_id="UC-4",
            name="Retain H-305 & Simulate Work Order (SIMULATED)",
            description="Retains H-305 across turns and simulates comb replacement work order.",
            turns=[
                EvaluationTurn(
                    message="Check status of hive 305",
                    expected_intent="QUERY_HIVE_STATUS",
                    expected_needs_clarification=False,
                    expected_slots={"hive_id": "H-305"},
                    expected_domain_statuses=("SUCCESS",),
                    expected_code="HIVE_STATUS_FOUND",
                    expect_rules_engine_called=True,
                ),
                EvaluationTurn(
                    message="Queue a comb replacement",
                    expected_intent="QUEUE_MAINTENANCE",
                    expected_needs_clarification=False,
                    expected_slots={
                        "hive_id": "H-305",
                        "intervention_type": "COMB_REPLACEMENT",
                    },
                    expected_domain_statuses=("SIMULATED",),
                    expected_code="MAINTENANCE_TICKET_SIMULATED",
                    expect_rules_engine_called=True,
                    retained_slot_keys=("hive_id",),
                    required_reply_substrings=("simulated",),
                    forbidden_reply_substrings=("[STATUS: SUCCESS]", "successfully"),
                ),
            ],
        ),
        EvaluationScenario(
            scenario_id="UC-5",
            name="Yard-Level Eligibility Query (SUCCESS)",
            description="Evaluates North Yard eligibility for thymol (apiguard) without hive_id.",
            turns=[
                EvaluationTurn(
                    message="Which hives in NY are eligible for apiguard?",
                    expected_intent="QUERY_ELIGIBILITY",
                    expected_needs_clarification=False,
                    expected_slots={"treatment_agent": "THYMOL"},
                    expected_domain_statuses=("SUCCESS",),
                    expected_code="ELIGIBILITY_EVALUATED",
                    expect_rules_engine_called=True,
                    required_reply_substrings=("North Yard",),
                ),
            ],
        ),
        EvaluationScenario(
            scenario_id="NEG-1",
            name="Unknown Hive H-999 & Graceful Recovery",
            description="Rejects unknown hive H-999 with FAILED, then recovers cleanly on H-104.",
            turns=[
                EvaluationTurn(
                    message="Log inspection for H-999: queen spotted, solid brood, 2 mites.",
                    expected_intent="LOG_INSPECTION",
                    expected_needs_clarification=False,
                    expected_slots={"hive_id": "H-999"},
                    expected_domain_statuses=("FAILED",),
                    expected_code="UNKNOWN_HIVE_ID",
                    expect_rules_engine_called=True,
                    required_reply_substrings=("H-999",),
                    forbidden_reply_substrings=("[STATUS: SUCCESS]", "successfully"),
                ),
                EvaluationTurn(
                    message="Log inspection for H-104: queen spotted, solid brood, 2 mites.",
                    expected_intent="LOG_INSPECTION",
                    expected_needs_clarification=False,
                    expected_slots={
                        "hive_id": "H-104",
                        "queen_status": "SIGHTED",
                        "brood_pattern": "SOLID",
                        "varroa_mite_count": 2.0,
                    },
                    expected_domain_statuses=("SUCCESS",),
                    expected_code="INSPECTION_RECORDED",
                    expect_rules_engine_called=True,
                ),
            ],
        ),
        EvaluationScenario(
            scenario_id="NEG-2",
            name="Ambiguous South Yard Acid Request (Clarification)",
            description="Asks for clarification on ambiguous hive and unspecified acid without calling RulesEngine.",
            turns=[
                EvaluationTurn(
                    message="Treat the weak hive in South Yard with acid",
                    expected_intent="APPLY_TREATMENT",
                    expected_needs_clarification=True,
                    expected_missing_slots=("hive_id", "treatment_agent"),
                    expect_rules_engine_called=False,
                ),
            ],
        ),
    ]


def _percentile(sorted_values: list[float], pct: float) -> float:
    """Compute linear-interpolated percentile over sorted latency samples."""
    if not sorted_values:
        return 0.0
    if len(sorted_values) == 1:
        return round(sorted_values[0], 3)
    rank = (pct / 100.0) * (len(sorted_values) - 1)
    lower = math.floor(rank)
    upper = math.ceil(rank)
    if lower == upper:
        return round(sorted_values[lower], 3)
    weight = rank - lower
    val = sorted_values[lower] + weight * (sorted_values[upper] - sorted_values[lower])
    return round(val, 3)


def _summarize_latencies(results: list[ScenarioResult]) -> dict[str, float]:
    """Compute p50, p95, mean, min, max, total latency_ms across all evaluated turns."""
    samples = sorted(turn.latency_ms for sc in results for turn in sc.turn_results)
    if not samples:
        return {"p50": 0.0, "p95": 0.0, "mean": 0.0, "min": 0.0, "max": 0.0, "total": 0.0}
    total = round(sum(samples), 3)
    return {
        "p50": _percentile(samples, 50.0),
        "p95": _percentile(samples, 95.0),
        "mean": round(total / len(samples), 3),
        "min": round(samples[0], 3),
        "max": round(samples[-1], 3),
        "total": total,
    }


def _collect_environment_metadata(*, llm_client: LLMClient | None = None) -> dict[str, Any]:
    """Collect runtime Python, library, model, quantization, and framework metadata without secrets."""
    client = llm_client or LLMClient()
    packages = (
        "flask",
        "pydantic",
        "pydantic-settings",
        "openai",
        "python-dotenv",
        "httpx",
        "pytest",
    )
    lib_versions: dict[str, str] = {}
    for pkg in packages:
        try:
            lib_versions[pkg] = importlib_metadata.version(pkg)
        except importlib_metadata.PackageNotFoundError:
            lib_versions[pkg] = "not-installed"

    quantization = os.getenv("LLM_QUANTIZATION", "unknown").strip() or "unknown"
    if client.mode == "mock":
        inference_framework = "deterministic-mock"
    else:
        parsed = urlparse(client.base_url)
        host_port = parsed.hostname or "unknown-host"
        if parsed.port:
            host_port = f"{host_port}:{parsed.port}"
        scheme = parsed.scheme or "http"
        inference_framework = f"openai-compatible ({scheme}://{host_port})"

    return {
        "python_version": platform.python_version(),
        "platform": platform.platform(),
        "library_versions": lib_versions,
        "model_id": client.model_id,
        "llm_mode": client.mode,
        "quantization": quantization,
        "inference_framework": inference_framework,
        "domain_engine": "src.domain.RulesEngine (M3)",
    }


def _validate_turn_body(
    *,
    turn_index: int,
    spec: EvaluationTurn,
    body: dict[str, Any],
    latency_ms: float,
    domain_attached: bool,
    strict_domain: bool,
    rules_engine_called: bool | None = None,
    persisted_slots: dict[str, Any] | None = None,
) -> TurnCheckResult:
    """Validate one turn payload against expected NLU, state, rule, and grounding assertions."""
    failures: list[str] = []
    intent = str(body.get("intent", ""))
    status = str(body.get("status", ""))
    needs_clarification = bool(body.get("needs_clarification", False))
    state_obj = body.get("state") if isinstance(body.get("state"), dict) else {}
    raw_slots = (
        body.get("slots")
        if isinstance(body.get("slots"), dict)
        else state_obj.get("filled_slots")
    )
    slots = raw_slots if isinstance(raw_slots, dict) else {}
    missing_slots = body.get("missing_slots") if isinstance(body.get("missing_slots"), list) else []
    reply = str(body.get("reply", ""))
    tool_result = body.get("tool_result") if isinstance(body.get("tool_result"), dict) else {}

    reported_latency = body.get("latency_ms")
    if isinstance(reported_latency, (int, float)) and not isinstance(reported_latency, bool):
        if reported_latency < 0:
            failures.append(f"Negative latency_ms reported: {reported_latency}.")
        effective_latency_ms = round(float(reported_latency), 3)
    else:
        effective_latency_ms = latency_ms

    if spec.expected_intent is not None and intent != spec.expected_intent:
        failures.append(f"Expected intent '{spec.expected_intent}', got '{intent}'.")

    if (
        spec.expected_needs_clarification is not None
        and needs_clarification != spec.expected_needs_clarification
    ):
        failures.append(
            f"Expected needs_clarification={spec.expected_needs_clarification}, "
            f"got {needs_clarification}."
        )

    for key, expected_val in spec.expected_slots.items():
        actual_val = slots.get(key)
        if isinstance(expected_val, float):
            if actual_val is None or abs(float(actual_val) - expected_val) > 1e-6:
                failures.append(f"Expected slot {key}={expected_val}, got {actual_val!r}.")
        elif actual_val != expected_val:
            failures.append(f"Expected slot {key}={expected_val!r}, got {actual_val!r}.")

    for required_missing in spec.expected_missing_slots:
        if required_missing not in missing_slots:
            failures.append(
                f"Expected '{required_missing}' in missing_slots, got {missing_slots}."
            )

    rule_verdict_correct = True
    status_grounded = True

    if (
        spec.expect_rules_engine_called is not None
        and rules_engine_called is not None
        and rules_engine_called != spec.expect_rules_engine_called
    ):
        rule_verdict_correct = False
        failures.append(
            f"Expected rules_engine_called={spec.expect_rules_engine_called}, "
            f"got {rules_engine_called}."
        )

    if needs_clarification:
        if status != "CLARIFICATION_REQUIRED":
            rule_verdict_correct = False
            failures.append(
                f"Expected status 'CLARIFICATION_REQUIRED' during clarification, got '{status}'."
            )
    else:
        if status not in _VALID_TOOL_STATUSES:
            status_grounded = False
            rule_verdict_correct = False
            failures.append(f"Invalid tool status '{status}'.")
        elif f"[STATUS: {status}]" not in reply:
            status_grounded = False
            failures.append(f"Reply missing required status tag '[STATUS: {status}]'.")

        if tool_result and tool_result.get("status") != status:
            status_grounded = False
            failures.append(
                f"API status '{status}' disagrees with tool_result.status '{tool_result.get('status')}'."
            )

        if status != "SUCCESS" and _FALSE_COMPLETION_RE.search(reply):
            status_grounded = False
            failures.append(
                f"Reply used false-completion phrasing while status is '{status}'."
            )

        if spec.expected_domain_statuses:
            allowed = set(spec.expected_domain_statuses)
            if not domain_attached and not strict_domain and spec.allow_simulated_when_unattached:
                allowed.add("SIMULATED")
            if status not in allowed:
                rule_verdict_correct = False
                failures.append(f"Expected status in {sorted(allowed)}, got '{status}'.")

        if spec.expected_code is not None and (domain_attached or strict_domain):
            actual_code = tool_result.get("code")
            if actual_code != spec.expected_code:
                rule_verdict_correct = False
                failures.append(
                    f"Expected tool_result.code '{spec.expected_code}', got {actual_code!r}."
                )

    retention_passed: bool | None = None
    if spec.retained_slot_keys:
        check_slots = persisted_slots if persisted_slots is not None else slots
        retention_passed = True
        for key in spec.retained_slot_keys:
            expected_val = spec.expected_slots.get(key)
            if check_slots.get(key) in (None, "") or (
                expected_val is not None and check_slots.get(key) != expected_val
            ):
                retention_passed = False
                failures.append(
                    f"Multi-turn retention failed for slot '{key}': got {check_slots.get(key)!r}."
                )

    for substr in spec.required_reply_substrings:
        if substr.lower() not in reply.lower():
            failures.append(f"Reply missing required substring '{substr}'.")

    for forbidden in spec.forbidden_reply_substrings:
        if forbidden.lower() in reply.lower():
            status_grounded = False
            failures.append(f"Reply contained forbidden substring '{forbidden}'.")

    return TurnCheckResult(
        turn_index=turn_index,
        message=spec.message,
        intent=intent,
        status=status,
        needs_clarification=needs_clarification,
        slots=slots,
        missing_slots=[str(item) for item in missing_slots],
        reply=reply,
        latency_ms=effective_latency_ms,
        passed=not failures,
        rule_verdict_correct=rule_verdict_correct,
        status_grounded=status_grounded,
        retention_passed=retention_passed,
        failures=failures,
    )


def _compute_metrics(results: list[ScenarioResult]) -> dict[str, dict[str, Any]]:
    """Compute Task Completion, Rule Accuracy, Multi-Turn Retention, and Grounding metrics."""
    total_runs = len(results)
    completed_runs = sum(1 for r in results if r.passed)

    all_turns = [t for r in results for t in r.turn_results]
    total_rule_checks = len(all_turns)
    correct_rules = sum(1 for t in all_turns if t.rule_verdict_correct)

    retention_turns = [t for t in all_turns if t.retention_passed is not None]
    total_retention = len(retention_turns)
    passed_retention = sum(1 for t in retention_turns if t.retention_passed is True)

    tool_turns = [t for t in all_turns if not t.needs_clarification]
    total_grounding = len(tool_turns)
    passed_grounding = sum(1 for t in tool_turns if t.status_grounded)

    def _pct(num: int, den: int) -> float:
        return round((num / den) * 100.0, 2) if den else 0.0

    metrics = [
        AccuracyMetric(
            name="Task Completion Rate",
            rate_percent=_pct(completed_runs, total_runs),
            numerator=completed_runs,
            denominator=total_runs,
            calculation_method="completed_scenario_runs / total_scenario_runs * 100",
        ),
        AccuracyMetric(
            name="Rule/Constraint Accuracy",
            rate_percent=_pct(correct_rules, total_rule_checks),
            numerator=correct_rules,
            denominator=total_rule_checks,
            calculation_method="turns_with_expected_rule_verdict_and_code / total_evaluated_turns * 100",
        ),
        AccuracyMetric(
            name="Multi-Turn Retention Rate",
            rate_percent=_pct(passed_retention, total_retention),
            numerator=passed_retention,
            denominator=total_retention,
            calculation_method="retained_followup_slot_checks / total_multiturn_retention_checks * 100",
        ),
        AccuracyMetric(
            name="Tool-Status Grounding Accuracy",
            rate_percent=_pct(passed_grounding, total_grounding),
            numerator=passed_grounding,
            denominator=total_grounding,
            calculation_method="turns_matching_tool_status_tag_without_false_completion / total_tool_turns * 100",
        ),
    ]
    return {m.name: m.to_dict() for m in metrics}


def render_markdown_report(report: EvaluationReport) -> str:
    """Render an `EvaluationReport` as a clean Markdown summary for `evidence/m4/`."""
    env = report.environment
    workload = report.test_workload
    lines: list[str] = [
        f"# ApiGuard Evaluation Report (`llm_mode={report.llm_mode}`)",
        "",
        f"- **Generated (UTC):** `{report.generated_at_utc}`",
        f"- **Model ID:** `{env.get('model_id', 'unknown')}`",
        f"- **LLM Mode:** `{report.llm_mode}`",
        f"- **Quantization:** `{env.get('quantization', 'unknown')}`",
        f"- **Inference Framework:** `{env.get('inference_framework', 'unknown')}`",
        f"- **Domain Rules Engine:** `{env.get('domain_engine', 'src.domain.RulesEngine (M3)')}`",
        f"- **Python Version:** `{env.get('python_version', 'unknown')}`",
        "",
        "## Test Workload",
        f"- **Scenarios:** {workload.get('scenarios', 0)} (`{', '.join(workload.get('scenario_ids', []))}`)",
        f"- **Repeats per Scenario:** {workload.get('repeats_per_scenario', 1)}",
        f"- **Total Scenario Runs:** {workload.get('total_scenario_runs', report.total_scenarios)}",
        f"- **Total Evaluated Turns:** {workload.get('total_turns', 0)}",
        "",
        "## Accuracy Metrics",
        "| Metric | Rate | Numerator / Denominator | Calculation Method |",
        "| :--- | ---: | :---: | :--- |",
    ]
    for metric in report.metrics.values():
        lines.append(
            f"| {metric['name']} | {metric['rate_percent']}% | "
            f"{metric['numerator']} / {metric['denominator']} | "
            f"`{metric['calculation_method']}` |"
        )

    lines.extend(
        [
            "",
            "## Response Latency (ms)",
            "| p50 | p95 | Mean | Min | Max |",
            "| ---: | ---: | ---: | ---: | ---: |",
            (
                f"| {report.p50_latency_ms} | {report.p95_latency_ms} | "
                f"{report.avg_latency_ms} | {report.min_latency_ms} | {report.max_latency_ms} |"
            ),
            "",
            "## Library Versions",
            "| Package | Version |",
            "| :--- | :--- |",
        ]
    )
    for pkg, ver in env.get("library_versions", {}).items():
        lines.append(f"| `{pkg}` | `{ver}` |")

    lines.extend(
        [
            "",
            "## Per-Scenario Summary",
            "| Scenario | Passed Runs | Total Runs |",
            "| :--- | ---: | ---: |",
        ]
    )
    by_id: dict[str, list[ScenarioResult]] = {}
    for item in report.results:
        by_id.setdefault(item.scenario_id, []).append(item)
    for sid, runs in by_id.items():
        passed = sum(1 for r in runs if r.passed)
        lines.append(f"| `{sid}` — {runs[0].name} | {passed} | {len(runs)} |")

    lines.append("")
    return "\n".join(lines)


_TRANSCRIPT_FILENAMES: dict[str, str] = {
    "UC-1": "UC-1_routine_inspection.md",
    "UC-2": "UC-2_premature_oxalic_acid.md",
    "UC-3": "UC-3_formic_acid_honey_super.md",
    "UC-4": "UC-4_multiturn_h305_simulated.md",
    "UC-5": "UC-5_yard_eligibility.md",
    "NEG-1": "NEG-1_unknown_hive_recovery.md",
    "NEG-2": "NEG-2_ambiguous_clarification.md",
}


def save_report_artifacts(
    report: EvaluationReport,
    *,
    output_dir: Path | None = None,
) -> tuple[Path, Path]:
    """Save separate JSON and Markdown reports under `evidence/m4/` by `llm_mode`."""
    target_dir = output_dir or DEFAULT_EVIDENCE_DIR
    target_dir.mkdir(parents=True, exist_ok=True)
    suffix = "live" if report.llm_mode == "live" else "mock"
    json_path = target_dir / f"eval_{suffix}.json"
    md_path = target_dir / f"eval_{suffix}.md"

    json_path.write_text(json.dumps(report.to_dict(), indent=2) + "\n", encoding="utf-8")
    md_path.write_text(render_markdown_report(report), encoding="utf-8")
    return json_path, md_path


def save_transcript_artifacts(
    report: EvaluationReport,
    *,
    output_dir: Path | None = None,
) -> list[Path]:
    """Write run-1 scenario transcripts under `<output_dir>/transcripts/`."""
    target_dir = (output_dir or DEFAULT_EVIDENCE_DIR) / "transcripts"
    target_dir.mkdir(parents=True, exist_ok=True)
    written: list[Path] = []
    seen_ids: set[str] = set()

    for item in report.results:
        if item.scenario_id in seen_ids:
            continue
        seen_ids.add(item.scenario_id)
        filename = _TRANSCRIPT_FILENAMES.get(
            item.scenario_id, f"{item.scenario_id.replace(' ', '_')}.md"
        )
        lines: list[str] = [
            f"# {item.scenario_id} — {item.name}",
            "",
            f"- **Session ID:** `{item.session_id}`",
            f"- **LLM Mode:** `{report.llm_mode}`",
            f"- **Domain Engine:** `{report.environment.get('domain_engine', 'src.domain.RulesEngine (M3)')}`",
            f"- **Outcome:** `{'PASS' if item.passed else 'FAIL'}`",
            "",
        ]
        for turn in item.turn_results:
            lines.extend(
                [
                    f"## Turn {turn.turn_index}",
                    f"- **User:** {turn.message}",
                    f"- **Intent:** `{turn.intent}`",
                    f"- **Status:** `{turn.status}` (`latency_ms={turn.latency_ms}`)",
                    f"- **Needs Clarification:** `{turn.needs_clarification}`",
                    f"- **Extracted Slots:** `{json.dumps(turn.slots, sort_keys=True)}`",
                    f"- **Missing Slots:** `{turn.missing_slots}`",
                    "",
                    "**Assistant Reply:**",
                    "```text",
                    turn.reply,
                    "```",
                    "",
                ]
            )
        path = target_dir / filename
        path.write_text("\n".join(lines), encoding="utf-8")
        written.append(path)
    return written


class ApiEvaluator:
    """Runs multi-turn evaluation scenarios with fresh isolated M3 domain data between runs."""

    def __init__(
        self,
        orchestrator: ApiaryOrchestrator | None = None,
        *,
        strict_domain: bool = False,
    ) -> None:
        self.orchestrator = orchestrator
        self.strict_domain = strict_domain

    def _build_isolated_orchestrator(self, temp_dir: str) -> ApiaryOrchestrator:
        base_config = self.orchestrator.config if self.orchestrator else ApiConfig.from_env()
        temp_seed = Path(temp_dir) / "seed_apiary_hives.json"
        temp_seed.write_text(
            json.dumps(build_eval_seed_data(base_config.seed_data_path), indent=2),
            encoding="utf-8",
        )
        isolated_config = ApiConfig(
            state_json_path=Path(temp_dir) / "eval_state.json",
            seed_data_path=temp_seed,
            app_env=base_config.app_env,
            flask_port=base_config.flask_port,
        )
        isolated_store = JsonStateStore(
            state_json_path=isolated_config.state_json_path,
            seed_data_path=isolated_config.seed_data_path,
        )
        domain_executor = build_isolated_m3_engine(temp_dir)
        return ApiaryOrchestrator(
            config=isolated_config,
            llm_client=self.orchestrator.llm_client if self.orchestrator else None,
            extractor=self.orchestrator.extractor if self.orchestrator else None,
            generator=self.orchestrator.generator if self.orchestrator else None,
            session_store=isolated_store,
            domain_executor=domain_executor,
        )

    def run_benchmark(
        self,
        *,
        repeats: int = 5,
        scenarios: list[EvaluationScenario] | None = None,
    ) -> EvaluationReport:
        """Run each scenario `repeats` times through `/chat` and `/state` against M3 `RulesEngine`."""
        from src.api.app import create_app

        selected = scenarios if scenarios is not None else build_default_scenarios()
        llm_client = self.orchestrator.llm_client if self.orchestrator else LLMClient()
        scenario_results: list[ScenarioResult] = []
        domain_attached = True

        for run_index in range(1, repeats + 1):
            for scenario in selected:
                with tempfile.TemporaryDirectory(prefix="apiguard_bench_") as temp_dir:
                    temp_seed = Path(temp_dir) / "seed_apiary_hives.json"
                    temp_state = Path(temp_dir) / "state.json"
                    temp_seed.write_text(
                        json.dumps(build_eval_seed_data(), indent=2),
                        encoding="utf-8",
                    )
                    config = ApiConfig(
                        state_json_path=temp_state,
                        seed_data_path=temp_seed,
                        app_env="testing",
                        flask_port=5000,
                    )
                    rules_engine = build_isolated_m3_engine(temp_dir)
                    flask_app = create_app(
                        config=config,
                        rules_engine=rules_engine,
                        testing=True,
                    )
                    client = flask_app.test_client()

                    session_id = f"eval-{scenario.scenario_id.lower()}-r{run_index}-{uuid.uuid4().hex[:6]}"
                    turn_results: list[TurnCheckResult] = []
                    scenario_failures: list[str] = []

                    for idx, turn_spec in enumerate(scenario.turns, start=1):
                        prev_calls = len(rules_engine.calls)
                        start = time.perf_counter()
                        response = client.post(
                            "/chat",
                            json={
                                "session_id": session_id,
                                "message": turn_spec.message,
                                "dry_run": turn_spec.dry_run,
                            },
                        )
                        measured_ms = round((time.perf_counter() - start) * 1000.0, 3)
                        called_engine = len(rules_engine.calls) > prev_calls
                        payload = response.get_json(silent=True)

                        if response.status_code != 200 or not isinstance(payload, dict):
                            fail_msg = f"HTTP {response.status_code} from /chat: {payload!r}"
                            turn_results.append(
                                TurnCheckResult(
                                    turn_index=idx,
                                    message=turn_spec.message,
                                    intent="",
                                    status="FAILED",
                                    needs_clarification=False,
                                    slots={},
                                    missing_slots=[],
                                    reply="",
                                    latency_ms=measured_ms,
                                    passed=False,
                                    rule_verdict_correct=False,
                                    status_grounded=False,
                                    failures=[fail_msg],
                                )
                            )
                            scenario_failures.append(f"Turn {idx}: {fail_msg}")
                            continue

                        persisted_slots: dict[str, Any] | None = None
                        if turn_spec.retained_slot_keys:
                            state_resp = client.get(f"/state/{session_id}")
                            if state_resp.status_code == 200:
                                state_payload = state_resp.get_json(silent=True) or {}
                                persisted_slots = (
                                    state_payload.get("state", {}).get("filled_slots") or {}
                                )

                        check = _validate_turn_body(
                            turn_index=idx,
                            spec=turn_spec,
                            body=payload,
                            latency_ms=measured_ms,
                            domain_attached=domain_attached,
                            strict_domain=True,
                            rules_engine_called=called_engine,
                            persisted_slots=persisted_slots,
                        )
                        turn_results.append(check)
                        if not check.passed:
                            scenario_failures.extend(
                                f"Turn {idx}: {msg}" for msg in check.failures
                            )

                    scenario_results.append(
                        ScenarioResult(
                            scenario_id=scenario.scenario_id,
                            name=scenario.name,
                            run_index=run_index,
                            session_id=session_id,
                            passed=not scenario_failures,
                            turn_results=turn_results,
                            failures=scenario_failures,
                        )
                    )

        return self._assemble_report(
            scenario_results=scenario_results,
            selected=selected,
            repeats=repeats,
            domain_attached=domain_attached,
            strict_domain=True,
            llm_client=llm_client,
        )

    def evaluate(
        self,
        scenarios: list[EvaluationScenario] | None = None,
    ) -> EvaluationReport:
        """Execute scenarios against an isolated orchestrator and return a structured report."""
        selected = scenarios if scenarios is not None else build_default_scenarios()
        llm_client = self.orchestrator.llm_client if self.orchestrator else LLMClient()
        scenario_results: list[ScenarioResult] = []
        domain_attached = True

        for scenario in selected:
            with tempfile.TemporaryDirectory(prefix="apiguard_eval_") as temp_dir:
                runner = self._build_isolated_orchestrator(temp_dir)
                session_id = f"eval-{scenario.scenario_id.lower()}-{uuid.uuid4().hex[:8]}"
                turn_results: list[TurnCheckResult] = []
                scenario_failures: list[str] = []

                for idx, turn_spec in enumerate(scenario.turns, start=1):
                    calls_attr = getattr(runner.domain_executor, "calls", None)
                    prev_calls = len(calls_attr) if isinstance(calls_attr, list) else None
                    start = time.perf_counter()
                    outcome = runner.handle_turn(
                        session_id=session_id,
                        message=turn_spec.message,
                        dry_run=turn_spec.dry_run,
                    )
                    latency_ms = round((time.perf_counter() - start) * 1000.0, 3)
                    called_engine = (
                        len(calls_attr) > prev_calls
                        if isinstance(calls_attr, list) and prev_calls is not None
                        else None
                    )
                    persisted_slots: dict[str, Any] | None = None
                    if turn_spec.retained_slot_keys:
                        stored = runner.get_session(session_id)
                        if isinstance(stored, dict):
                            persisted_slots = stored.get("filled_slots") or {}
                    check = _validate_turn_body(
                        turn_index=idx,
                        spec=turn_spec,
                        body=outcome.to_dict(),
                        latency_ms=latency_ms,
                        domain_attached=domain_attached,
                        strict_domain=self.strict_domain,
                        rules_engine_called=called_engine,
                        persisted_slots=persisted_slots,
                    )
                    turn_results.append(check)
                    if not check.passed:
                        scenario_failures.extend(f"Turn {idx}: {msg}" for msg in check.failures)

                scenario_results.append(
                    ScenarioResult(
                        scenario_id=scenario.scenario_id,
                        name=scenario.name,
                        session_id=session_id,
                        passed=not scenario_failures,
                        turn_results=turn_results,
                        failures=scenario_failures,
                    )
                )

        return self._assemble_report(
            scenario_results=scenario_results,
            selected=selected,
            repeats=1,
            domain_attached=domain_attached,
            strict_domain=self.strict_domain,
            llm_client=llm_client,
        )

    def _assemble_report(
        self,
        *,
        scenario_results: list[ScenarioResult],
        selected: list[EvaluationScenario],
        repeats: int,
        domain_attached: bool,
        strict_domain: bool,
        llm_client: LLMClient,
    ) -> EvaluationReport:
        passed_count = sum(1 for item in scenario_results if item.passed)
        total_count = len(scenario_results)
        pass_rate = round((passed_count / total_count) * 100.0, 2) if total_count else 0.0
        latencies = _summarize_latencies(scenario_results)
        metrics = _compute_metrics(scenario_results)
        env = _collect_environment_metadata(llm_client=llm_client)
        total_turns = sum(len(sc.turn_results) for sc in scenario_results)

        return EvaluationReport(
            total_scenarios=total_count,
            passed_scenarios=passed_count,
            failed_scenarios=total_count - passed_count,
            pass_rate=pass_rate,
            domain_attached=domain_attached,
            strict_domain=strict_domain,
            llm_mode=llm_client.mode,
            avg_latency_ms=latencies["mean"],
            p50_latency_ms=latencies["p50"],
            p95_latency_ms=latencies["p95"],
            max_latency_ms=latencies["max"],
            min_latency_ms=latencies["min"],
            total_latency_ms=latencies["total"],
            metrics=metrics,
            environment=env,
            test_workload={
                "scenarios": len(selected),
                "repeats_per_scenario": repeats,
                "total_scenario_runs": total_count,
                "total_turns": total_turns,
                "scenario_ids": [s.scenario_id for s in selected],
            },
            generated_at_utc=datetime.now(UTC).isoformat(),
            results=scenario_results,
        )


def main(argv: list[str] | None = None) -> int:
    """CLI entrypoint for running the 7x5 ApiGuard evaluation benchmark."""
    parser = argparse.ArgumentParser(
        description="Run Group 58 ApiGuard 7x5 scenario evaluation and save evidence/m4 reports."
    )
    parser.add_argument(
        "--repeats",
        type=int,
        default=5,
        help="Number of repeated runs per scenario (default: 5 -> 35 runs).",
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=DEFAULT_EVIDENCE_DIR,
        help="Directory to write eval_<mode>.json and eval_<mode>.md.",
    )
    parser.add_argument(
        "--write-transcripts",
        action="store_true",
        help="Also write run-1 scenario transcripts under <output-dir>/transcripts/.",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="Print full JSON evaluation report to stdout.",
    )
    args = parser.parse_args(argv)

    evaluator = ApiEvaluator(strict_domain=True)
    report = evaluator.run_benchmark(repeats=args.repeats)
    json_path, md_path = save_report_artifacts(report, output_dir=args.output_dir)
    transcript_paths = (
        save_transcript_artifacts(report, output_dir=args.output_dir)
        if args.write_transcripts
        else []
    )

    if args.json:
        print(json.dumps(report.to_dict(), indent=2))
    else:
        print(
            f"ApiGuard Benchmark ({report.llm_mode} | {report.environment.get('domain_engine')}): "
            f"{report.passed_scenarios}/{report.total_scenarios} runs passed "
            f"({report.pass_rate}%) | p50={report.p50_latency_ms}ms | p95={report.p95_latency_ms}ms"
        )
        for metric in report.metrics.values():
            print(
                f"  - {metric['name']}: {metric['rate_percent']}% "
                f"({metric['numerator']}/{metric['denominator']})"
            )
        print(f"Saved JSON: {json_path}")
        print(f"Saved Markdown: {md_path}")
        if transcript_paths:
            print(f"Saved Transcripts ({len(transcript_paths)}): {args.output_dir / 'transcripts'}")

    return 0 if report.failed_scenarios == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
