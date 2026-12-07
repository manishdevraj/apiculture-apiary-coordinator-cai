"""Deterministic apiculture rules engine for Group 58 ApiGuard (Member 3).

All treatment cooldown calculations, honey-super contamination checks, active-treatment
incompatibilities, approval gates, and eligibility queries are executed in deterministic
Python code using `datetime.date` arithmetic and `data/rules.json`, never LLM reasoning.
"""

from __future__ import annotations

from datetime import date, timedelta
from pathlib import Path
from typing import Any

from src.domain.store import DomainStore, normalize_hive_id, normalize_yard_name
from src.nlu import ToolResult

_AGENT_ALIASES: dict[str, str] = {
    "oa": "oxalic_acid",
    "oxalic": "oxalic_acid",
    "oxalic acid": "oxalic_acid",
    "oxalic_acid": "oxalic_acid",
    "oxalic dribble": "oxalic_acid",
    "oxalic acid dribble": "oxalic_acid",
    "maqs": "formic_acid",
    "formic": "formic_acid",
    "formic acid": "formic_acid",
    "formic_acid": "formic_acid",
    "formic strips": "formic_acid",
    "formic acid strips": "formic_acid",
    "apiguard": "thymol",
    "thymol": "thymol",
    "thymol gel": "thymol",
    "amitraz": "amitraz",
    "apivar": "amitraz",
    "fluvalinate": "fluvalinate",
    "apistan": "fluvalinate",
    "coumaphos": "coumaphos",
    "checkmite": "coumaphos",
}

_DEFAULT_APPROVAL_GATED: tuple[str, ...] = (
    "REQUEENING",
    "COLONY_SPLIT",
    "BROOD_DESTRUCTION",
)


def normalize_agent(raw_agent: str | None) -> str:
    """Canonicalize treatment agent names/aliases to lowercase snake_case keys."""
    if not isinstance(raw_agent, str):
        return ""
    cleaned = " ".join(raw_agent.strip().lower().replace("-", "_").split())
    if not cleaned:
        return ""
    if cleaned in _AGENT_ALIASES:
        return _AGENT_ALIASES[cleaned]
    underscored = cleaned.replace(" ", "_")
    return _AGENT_ALIASES.get(underscored, underscored)


def normalize_intervention(raw_intervention: str | None) -> str:
    """Canonicalize intervention/maintenance action names to UPPER_SNAKE_CASE."""
    if not isinstance(raw_intervention, str):
        return ""
    cleaned = "_".join(raw_intervention.strip().replace("-", " ").split())
    return cleaned.upper()


def _parse_iso_date(value: str | date | None, *, fallback: date) -> date:
    if value is None or (isinstance(value, str) and not value.strip()):
        return fallback
    if isinstance(value, date):
        return value
    return date.fromisoformat(str(value).strip()[:10])


def _has_baseline_inspection(hive: dict[str, Any]) -> bool:
    observations = hive.get("observations")
    if isinstance(observations, list) and len(observations) > 0:
        return True
    has_date = bool(hive.get("last_inspection_date"))
    has_varroa = hive.get("varroa_per_100") is not None or hive.get("varroa_mite_count") is not None
    has_brood = bool(hive.get("brood_pattern")) or hive.get("brood_frames") is not None
    return has_date and (has_varroa or has_brood)


class RulesEngine:
    """Deterministic apiculture safety & intervention rules engine returning `ToolResult`."""

    def __init__(
        self,
        store: DomainStore | None = None,
        *,
        state_path: str | Path | None = None,
        reference_date: date | str | None = None,
    ) -> None:
        if store is not None:
            self.store = store
        elif state_path is not None:
            self.store = DomainStore.from_state_path(state_path)
        else:
            self.store = DomainStore()

        self._reference_date: date | None = (
            _parse_iso_date(reference_date, fallback=date.today())
            if reference_date is not None
            else None
        )

    def _today(self) -> date:
        return self._reference_date if self._reference_date is not None else date.today()

    # ------------------------------------------------------------------
    # Orchestrator / DomainExecutorProtocol interface
    # ------------------------------------------------------------------

    def list_hives(
        self,
        apiary_id: str | None = None,
        *,
        yard: str | None = None,
        colony_strength: str | None = None,
    ) -> list[dict[str, Any]]:
        """List hives from `DomainStore`, compatible with `ApiaryOrchestrator`."""
        return self.store.list_hives(
            yard=yard,
            apiary_id=apiary_id,
            colony_strength=colony_strength,
        )

    def get_hive(self, hive_id: str) -> ToolResult:
        """Alias for `get_hive_status` matching `DomainExecutorProtocol`."""
        return self.get_hive_status(hive_id)

    def execute(
        self,
        intent: str,
        slots: dict[str, Any],
        *,
        session_id: str = "",
        dry_run: bool = False,
    ) -> ToolResult:
        """Dispatch an extracted NLU intent + slots to deterministic domain handlers."""
        canonical_intent = str(intent or "").strip().upper()
        hive_id = str(slots.get("hive_id") or "")

        if canonical_intent == "QUERY_HIVE_STATUS":
            if hive_id:
                return self.get_hive_status(hive_id)
            return self._query_yard_summary(
                yard=slots.get("yard"),
                apiary_id=slots.get("apiary_id"),
            )

        if canonical_intent == "LOG_INSPECTION":
            return self.log_inspection(
                hive_id,
                queen_status=slots.get("queen_status"),
                brood_pattern=slots.get("brood_pattern"),
                brood_frames=slots.get("brood_frames"),
                varroa_per_100=slots.get("varroa_per_100"),
                varroa_mite_count=slots.get("varroa_mite_count"),
                inspection_date=slots.get("inspection_date"),
                notes=slots.get("notes"),
                disease_signs=slots.get("disease_signs"),
                affected_frames=slots.get("affected_frames"),
                honey_supers_on=slots.get("honey_supers_on"),
                dry_run=dry_run,
            )

        if canonical_intent == "APPLY_TREATMENT":
            return self.evaluate_and_log_treatment(
                hive_id,
                str(slots.get("treatment_agent") or ""),
                treatment_date=slots.get("treatment_date"),
                apiary_lead_approved=bool(slots.get("apiary_lead_approved", False)),
                dry_run=dry_run,
            )

        if canonical_intent == "QUEUE_MAINTENANCE":
            action_name = str(
                slots.get("intervention_type") or slots.get("maintenance_action") or ""
            )
            return self.evaluate_intervention(
                hive_id,
                action_name,
                apiary_lead_approved=bool(slots.get("apiary_lead_approved", False)),
                scheduled_date=slots.get("scheduled_date") or slots.get("treatment_date"),
                notes=slots.get("notes"),
                dry_run=dry_run,
            )

        if canonical_intent == "QUERY_ELIGIBILITY":
            return self.query_eligibility(
                yard=slots.get("yard"),
                apiary_id=slots.get("apiary_id"),
                hive_id=hive_id or None,
                treatment_agent=slots.get("treatment_agent"),
                as_of_date=slots.get("treatment_date") or slots.get("date"),
                overdue_only=bool(slots.get("overdue_only", False)),
            )

        return ToolResult(
            status="FAILED",
            action=canonical_intent or "UNKNOWN",
            code="UNSUPPORTED_INTENT",
            message=f"Unsupported domain intent '{canonical_intent}'.",
            evidence={"session_id": session_id, "intent": canonical_intent},
        )

    # ------------------------------------------------------------------
    # Core Domain Operations
    # ------------------------------------------------------------------

    def get_hive_status(self, hive_id: str) -> ToolResult:
        """Return current hive snapshot (`SUCCESS`) or `FAILED` if `hive_id` is unknown."""
        canonical_hive = normalize_hive_id(hive_id)
        hive = self.store.get_hive(canonical_hive)
        if hive is None:
            return ToolResult(
                status="FAILED",
                action="QUERY_HIVE_STATUS",
                code="UNKNOWN_HIVE_ID",
                message=f"Hive '{canonical_hive or hive_id}' was not found in the apiary registry.",
                evidence={"hive_id": canonical_hive or str(hive_id)},
            )

        latest_treatment = self.store.get_latest_treatment(canonical_hive)
        return ToolResult(
            status="SUCCESS",
            action="QUERY_HIVE_STATUS",
            code="HIVE_STATUS_FOUND",
            message=(
                f"Hive {hive['hive_id']} ({hive.get('yard', 'Unknown Yard')}): "
                f"strength={hive.get('colony_strength', 'unknown')}, "
                f"queen={hive.get('queen_status', 'UNKNOWN')}, "
                f"brood_frames={hive.get('brood_frames')}, "
                f"varroa_per_100={hive.get('varroa_per_100')}, "
                f"honey_super_installed={hive.get('honey_super_installed', False)}."
            ),
            evidence={
                "hive_id": hive["hive_id"],
                "yard": hive.get("yard"),
                "apiary_id": hive.get("apiary_id"),
                "colony_strength": hive.get("colony_strength"),
                "queen_status": hive.get("queen_status"),
                "brood_pattern": hive.get("brood_pattern"),
                "brood_frames": hive.get("brood_frames"),
                "varroa_per_100": hive.get("varroa_per_100"),
                "honey_super_installed": bool(hive.get("honey_super_installed", False)),
                "honey_supers_on": bool(hive.get("honey_supers_on", False)),
                "last_inspection_date": hive.get("last_inspection_date"),
                "observations_count": len(hive.get("observations", [])),
                "latest_treatment": latest_treatment,
            },
        )

    def _query_yard_summary(
        self,
        *,
        yard: str | None = None,
        apiary_id: str | None = None,
    ) -> ToolResult:
        hives = self.store.list_hives(yard=yard, apiary_id=apiary_id)
        label = normalize_yard_name(yard or apiary_id) or str(apiary_id or yard or "apiary")
        if not hives:
            return ToolResult(
                status="FAILED",
                action="QUERY_HIVE_STATUS",
                code="UNKNOWN_YARD_OR_APIARY",
                message=f"No hives found for '{label}'.",
                evidence={"yard": yard, "apiary_id": apiary_id},
            )
        return ToolResult(
            status="SUCCESS",
            action="QUERY_HIVE_STATUS",
            code="YARD_STATUS_FOUND",
            message=f"Found {len(hives)} hive(s) in {label}.",
            evidence={
                "yard": label,
                "hive_ids": [h["hive_id"] for h in hives],
                "weak_hive_ids": [
                    h["hive_id"]
                    for h in hives
                    if str(h.get("colony_strength", "")).lower() == "weak"
                ],
            },
        )

    def log_inspection(
        self,
        hive_id: str,
        *,
        queen_status: str | None = None,
        brood_pattern: str | None = None,
        brood_frames: int | None = None,
        varroa_per_100: float | None = None,
        varroa_mite_count: float | None = None,
        inspection_date: str | date | None = None,
        notes: str | None = None,
        disease_signs: str | list[str] | None = None,
        affected_frames: int | None = None,
        honey_supers_on: bool | None = None,
        dry_run: bool = False,
    ) -> ToolResult:
        """Validate `hive_id` and append a timestamped inspection observation."""
        canonical_hive = normalize_hive_id(hive_id)
        hive = self.store.get_hive(canonical_hive)
        if hive is None:
            return ToolResult(
                status="FAILED",
                action="LOG_INSPECTION",
                code="UNKNOWN_HIVE_ID",
                message=f"Cannot log inspection: hive '{canonical_hive or hive_id}' was not found.",
                evidence={"hive_id": canonical_hive or str(hive_id)},
            )

        try:
            resolved_date = _parse_iso_date(inspection_date, fallback=self._today())
        except ValueError:
            return ToolResult(
                status="FAILED",
                action="LOG_INSPECTION",
                code="INVALID_DATE",
                message=f"Invalid inspection_date '{inspection_date}'. Expected ISO YYYY-MM-DD.",
                evidence={"hive_id": canonical_hive, "inspection_date": str(inspection_date)},
            )

        mite_value = varroa_per_100 if varroa_per_100 is not None else varroa_mite_count
        if mite_value is not None and float(mite_value) < 0:
            return ToolResult(
                status="FAILED",
                action="LOG_INSPECTION",
                code="INVALID_OBSERVATION",
                message="Varroa mite count cannot be negative.",
                evidence={"hive_id": canonical_hive, "varroa_per_100": mite_value},
            )
        if brood_frames is not None and int(brood_frames) < 0:
            return ToolResult(
                status="FAILED",
                action="LOG_INSPECTION",
                code="INVALID_OBSERVATION",
                message="Brood frame count cannot be negative.",
                evidence={"hive_id": canonical_hive, "brood_frames": brood_frames},
            )

        observation: dict[str, Any] = {
            "inspection_date": resolved_date.isoformat(),
        }
        if queen_status is not None:
            observation["queen_status"] = str(queen_status).strip().upper()
        if brood_pattern is not None:
            observation["brood_pattern"] = str(brood_pattern).strip().upper()
        if brood_frames is not None:
            observation["brood_frames"] = int(brood_frames)
        if mite_value is not None:
            observation["varroa_per_100"] = float(mite_value)
        if honey_supers_on is not None:
            observation["honey_super_installed"] = bool(honey_supers_on)
        if disease_signs is not None:
            observation["disease_signs"] = disease_signs
        if affected_frames is not None:
            observation["affected_frames"] = int(affected_frames)
        if notes:
            observation["notes"] = str(notes).strip()

        if dry_run:
            return ToolResult(
                status="SIMULATED",
                action="LOG_INSPECTION",
                code="INSPECTION_SIMULATED",
                message=f"Dry-run only: inspection simulated for {canonical_hive}; no record persisted.",
                evidence={
                    "hive_id": canonical_hive,
                    "inspection_date": resolved_date.isoformat(),
                    "observation": observation,
                    "dry_run": True,
                    "persisted": False,
                },
            )

        updated_hive = self.store.append_inspection(canonical_hive, observation)
        if updated_hive is None:
            return ToolResult(
                status="FAILED",
                action="LOG_INSPECTION",
                code="UNKNOWN_HIVE_ID",
                message=f"Hive '{canonical_hive}' could not be updated.",
                evidence={"hive_id": canonical_hive},
            )

        return ToolResult(
            status="SUCCESS",
            action="LOG_INSPECTION",
            code="INSPECTION_RECORDED",
            message=f"Inspection recorded for {canonical_hive} on {resolved_date.isoformat()}.",
            evidence={
                "hive_id": canonical_hive,
                "yard": updated_hive.get("yard"),
                "inspection_date": resolved_date.isoformat(),
                "queen_status": updated_hive.get("queen_status"),
                "brood_pattern": updated_hive.get("brood_pattern"),
                "brood_frames": updated_hive.get("brood_frames"),
                "varroa_per_100": updated_hive.get("varroa_per_100"),
                "observations_count": len(updated_hive.get("observations", [])),
            },
        )

    def _check_treatment_eligibility(
        self,
        hive: dict[str, Any],
        agent: str,
        target_date: date,
        rules: dict[str, Any],
    ) -> ToolResult | None:
        """Return a blocking/approval `ToolResult` if treatment cannot proceed, else `None`."""
        hive_id = str(hive["hive_id"])
        treatment_rules = rules.get("treatments", {})
        rule = treatment_rules.get(agent)
        if not isinstance(rule, dict):
            return ToolResult(
                status="FAILED",
                action="APPLY_TREATMENT",
                code="UNKNOWN_TREATMENT_AGENT",
                message=f"Treatment agent '{agent}' is not defined in domain rules.",
                evidence={
                    "hive_id": hive_id,
                    "treatment_agent": agent,
                    "supported_agents": sorted(treatment_rules.keys()),
                },
            )

        # 1. Baseline inspection prerequisite
        if not _has_baseline_inspection(hive):
            return ToolResult(
                status="FAILED",
                action="APPLY_TREATMENT",
                code="MISSING_BASELINE_INSPECTION",
                message=(
                    f"Premature treatment blocked on {hive_id}: no baseline inspection "
                    "observation (brood/varroa) has been recorded."
                ),
                evidence={
                    "hive_id": hive_id,
                    "treatment_agent": agent,
                    "baseline_inspection_present": False,
                },
            )

        # 2. Honey-super contamination & removal gate
        super_installed = bool(hive.get("honey_super_installed", hive.get("honey_supers_on", False)))
        super_policy = str(rule.get("honey_super_policy", "ALLOWED")).upper()
        if super_installed and super_policy == "FORBIDDEN":
            return ToolResult(
                status="FAILED",
                action="APPLY_TREATMENT",
                code="HONEY_SUPER_CONTAMINATION",
                message=(
                    f"Incompatible treatment blocked on {hive_id}: synthetic miticide "
                    f"'{agent}' is strictly forbidden while honey supers are installed "
                    "(honey contamination risk)."
                ),
                evidence={
                    "hive_id": hive_id,
                    "treatment_agent": agent,
                    "category": rule.get("category", "synthetic_miticide"),
                    "honey_super_installed": True,
                    "honey_supers_on": True,
                },
            )

        if super_installed and super_policy == "PENDING_APPROVAL":
            prerequisite = str(rule.get("honey_super_prerequisite") or "remove honey supers")
            return ToolResult(
                status="PENDING_APPROVAL",
                action="APPLY_TREATMENT",
                code="HONEY_SUPER_REMOVAL_REQUIRED",
                message=(
                    f"Honey contamination warning for {hive_id}: '{agent}' cannot be actively "
                    f"applied while honey supers are installed. Prerequisite: {prerequisite} "
                    "and obtain apiary-lead approval."
                ),
                evidence={
                    "hive_id": hive_id,
                    "treatment_agent": agent,
                    "honey_super_installed": True,
                    "honey_supers_on": True,
                    "prerequisite_action": prerequisite,
                },
            )

        # 3. Chemical incompatibility with active treatments within active window
        incompatible_agents = {
            normalize_agent(item) for item in rule.get("incompatible_with_active", [])
        }
        prior_treatments = self.store.list_treatments(hive_id=hive_id)
        for prev in prior_treatments:
            prev_agent = normalize_agent(str(prev.get("agent", "")))
            if prev_agent not in incompatible_agents:
                continue
            prev_rule = treatment_rules.get(prev_agent, {})
            active_window = int(
                prev_rule.get("active_window_days", prev_rule.get("cooldown_days", 0))
            )
            try:
                prev_date = _parse_iso_date(prev.get("applied_date"), fallback=target_date)
            except ValueError:
                continue
            elapsed = (target_date - prev_date).days
            if 0 <= elapsed < active_window:
                earliest = (prev_date + timedelta(days=active_window)).isoformat()
                return ToolResult(
                    status="FAILED",
                    action="APPLY_TREATMENT",
                    code="INCOMPATIBLE_ACTIVE_TREATMENT",
                    message=(
                        f"Incompatible treatment blocked on {hive_id}: cannot apply '{agent}' "
                        f"while '{prev_agent}' (applied {prev_date.isoformat()}) is within its "
                        f"{active_window}-day active window ({elapsed} day(s) elapsed; "
                        f"earliest eligible {earliest})."
                    ),
                    evidence={
                        "hive_id": hive_id,
                        "treatment_agent": agent,
                        "active_agent": prev_agent,
                        "last_applied_date": prev_date.isoformat(),
                        "elapsed_days": elapsed,
                        "active_window_days": active_window,
                        "earliest_eligible_date": earliest,
                    },
                )

        # 4. Same-agent cooldown interval check
        latest_same = self.store.get_latest_treatment(hive_id, agent=agent)
        if latest_same is not None:
            cooldown_days = int(rule.get("cooldown_days", 0))
            try:
                prev_date = _parse_iso_date(latest_same.get("applied_date"), fallback=target_date)
            except ValueError:
                prev_date = None
            if prev_date is not None and cooldown_days > 0:
                elapsed_days = (target_date - prev_date).days
                if elapsed_days < cooldown_days:
                    earliest = (prev_date + timedelta(days=cooldown_days)).isoformat()
                    return ToolResult(
                        status="FAILED",
                        action="APPLY_TREATMENT",
                        code="COOLDOWN_ACTIVE",
                        message=(
                            f"Premature re-treatment blocked on {hive_id}: '{agent}' was last "
                            f"applied on {prev_date.isoformat()} ({elapsed_days} day(s) elapsed; "
                            f"required cooldown is {cooldown_days} days; earliest eligible date "
                            f"is {earliest})."
                        ),
                        evidence={
                            "hive_id": hive_id,
                            "treatment_agent": agent,
                            "last_applied_date": prev_date.isoformat(),
                            "elapsed_days": elapsed_days,
                            "required_cooldown_days": cooldown_days,
                            "earliest_eligible_date": earliest,
                        },
                    )

        return None

    def evaluate_and_log_treatment(
        self,
        hive_id: str,
        treatment_agent: str,
        *,
        treatment_date: str | date | None = None,
        apiary_lead_approved: bool = False,
        dry_run: bool = False,
    ) -> ToolResult:
        """Deterministically evaluate treatment safety/cooldown rules and persist if eligible."""
        canonical_hive = normalize_hive_id(hive_id)
        hive = self.store.get_hive(canonical_hive)
        if hive is None:
            return ToolResult(
                status="FAILED",
                action="APPLY_TREATMENT",
                code="UNKNOWN_HIVE_ID",
                message=f"Cannot apply treatment: hive '{canonical_hive or hive_id}' was not found.",
                evidence={"hive_id": canonical_hive or str(hive_id)},
            )

        canonical_agent = normalize_agent(treatment_agent)
        try:
            target_date = _parse_iso_date(treatment_date, fallback=self._today())
        except ValueError:
            return ToolResult(
                status="FAILED",
                action="APPLY_TREATMENT",
                code="INVALID_DATE",
                message=f"Invalid treatment_date '{treatment_date}'. Expected ISO YYYY-MM-DD.",
                evidence={"hive_id": canonical_hive, "treatment_date": str(treatment_date)},
            )

        rules = self.store.load_rules()
        blocked = self._check_treatment_eligibility(hive, canonical_agent, target_date, rules)
        if blocked is not None:
            return blocked

        if dry_run:
            return ToolResult(
                status="SIMULATED",
                action="APPLY_TREATMENT",
                code="TREATMENT_SIMULATED",
                message=(
                    f"Dry-run only: '{canonical_agent}' is eligible for {canonical_hive} "
                    f"on {target_date.isoformat()}; no treatment record persisted."
                ),
                evidence={
                    "hive_id": canonical_hive,
                    "treatment_agent": canonical_agent,
                    "applied_date": target_date.isoformat(),
                    "apiary_lead_approved": bool(apiary_lead_approved),
                    "dry_run": True,
                    "persisted": False,
                },
            )

        record = self.store.append_treatment(
            canonical_hive,
            canonical_agent,
            target_date.isoformat(),
            status="COMPLETED",
        )
        if record is None:
            return ToolResult(
                status="FAILED",
                action="APPLY_TREATMENT",
                code="TREATMENT_PERSIST_FAILED",
                message=f"Failed to persist treatment record for {canonical_hive}.",
                evidence={"hive_id": canonical_hive, "treatment_agent": canonical_agent},
            )

        return ToolResult(
            status="SUCCESS",
            action="APPLY_TREATMENT",
            code="TREATMENT_LOGGED",
            message=(
                f"Treatment '{canonical_agent}' logged for {canonical_hive} "
                f"on {target_date.isoformat()}."
            ),
            evidence={
                "hive_id": canonical_hive,
                "treatment_id": record["treatment_id"],
                "treatment_agent": canonical_agent,
                "applied_date": target_date.isoformat(),
                "status": record["status"],
            },
        )

    def evaluate_intervention(
        self,
        hive_id: str,
        intervention_type: str,
        *,
        apiary_lead_approved: bool = False,
        scheduled_date: str | date | None = None,
        notes: str | None = None,
        dry_run: bool = False,
    ) -> ToolResult:
        """Gate invasive structural interventions on approval or simulate physical maintenance."""
        canonical_hive = normalize_hive_id(hive_id)
        hive = self.store.get_hive(canonical_hive)
        if hive is None:
            return ToolResult(
                status="FAILED",
                action="QUEUE_MAINTENANCE",
                code="UNKNOWN_HIVE_ID",
                message=f"Cannot evaluate intervention: hive '{canonical_hive or hive_id}' was not found.",
                evidence={"hive_id": canonical_hive or str(hive_id)},
            )

        canonical_action = normalize_intervention(intervention_type)
        if not canonical_action:
            return ToolResult(
                status="FAILED",
                action="QUEUE_MAINTENANCE",
                code="MISSING_INTERVENTION_TYPE",
                message="Intervention or maintenance action type is required.",
                evidence={"hive_id": canonical_hive},
            )

        rules = self.store.load_rules()
        gated = {
            normalize_intervention(item)
            for item in rules.get("approval_gated_interventions", _DEFAULT_APPROVAL_GATED)
        }

        if canonical_action in gated:
            if not apiary_lead_approved:
                return ToolResult(
                    status="PENDING_APPROVAL",
                    action="QUEUE_MAINTENANCE",
                    code="APIARY_LEAD_APPROVAL_REQUIRED",
                    message=(
                        f"Invasive colony intervention '{canonical_action}' on {canonical_hive} "
                        "requires explicit apiary-lead approval (`apiary_lead_approved=True`) "
                        "before completion."
                    ),
                    evidence={
                        "hive_id": canonical_hive,
                        "intervention_type": canonical_action,
                        "apiary_lead_approved": False,
                    },
                )

            resolved_date = (
                _parse_iso_date(scheduled_date, fallback=self._today()).isoformat()
                if scheduled_date is not None
                else self._today().isoformat()
            )
            if dry_run:
                return ToolResult(
                    status="SIMULATED",
                    action="QUEUE_MAINTENANCE",
                    code="INTERVENTION_SIMULATED",
                    message=(
                        f"Dry-run only: approved intervention '{canonical_action}' simulated "
                        f"for {canonical_hive}."
                    ),
                    evidence={
                        "hive_id": canonical_hive,
                        "intervention_type": canonical_action,
                        "apiary_lead_approved": True,
                        "scheduled_date": resolved_date,
                        "dry_run": True,
                        "persisted": False,
                    },
                )

            ticket = self.store.append_work_order(
                canonical_hive,
                canonical_action,
                status="APPROVED",
                scheduled_date=resolved_date,
                notes=notes,
                apiary_lead_approved=True,
            )
            return ToolResult(
                status="SUCCESS",
                action="QUEUE_MAINTENANCE",
                code="INTERVENTION_APPROVED_AND_LOGGED",
                message=(
                    f"Approved intervention '{canonical_action}' logged for {canonical_hive} "
                    f"(ticket {ticket['ticket_id'] if ticket else 'N/A'})."
                ),
                evidence={
                    "hive_id": canonical_hive,
                    "intervention_type": canonical_action,
                    "apiary_lead_approved": True,
                    "scheduled_date": resolved_date,
                    "ticket_id": ticket["ticket_id"] if ticket else None,
                },
            )

        return self.queue_maintenance_ticket(
            canonical_hive,
            canonical_action,
            scheduled_date=scheduled_date,
            notes=notes,
        )

    def queue_maintenance_ticket(
        self,
        hive_id: str,
        maintenance_action: str,
        *,
        scheduled_date: str | date | None = None,
        notes: str | None = None,
    ) -> ToolResult:
        """Create a simulated work-order ticket for physical maintenance (`SIMULATED`)."""
        canonical_hive = normalize_hive_id(hive_id)
        hive = self.store.get_hive(canonical_hive)
        if hive is None:
            return ToolResult(
                status="FAILED",
                action="QUEUE_MAINTENANCE",
                code="UNKNOWN_HIVE_ID",
                message=f"Cannot queue maintenance: hive '{canonical_hive or hive_id}' was not found.",
                evidence={"hive_id": canonical_hive or str(hive_id)},
            )

        canonical_action = normalize_intervention(maintenance_action)
        rules = self.store.load_rules()
        gated = {
            normalize_intervention(item)
            for item in rules.get("approval_gated_interventions", _DEFAULT_APPROVAL_GATED)
        }
        if canonical_action in gated:
            return self.evaluate_intervention(
                canonical_hive,
                canonical_action,
                apiary_lead_approved=False,
                scheduled_date=scheduled_date,
                notes=notes,
            )

        resolved_date = (
            _parse_iso_date(scheduled_date, fallback=self._today()).isoformat()
            if scheduled_date is not None
            else self._today().isoformat()
        )
        ticket = self.store.append_work_order(
            canonical_hive,
            canonical_action or "MAINTENANCE",
            status="SIMULATED",
            scheduled_date=resolved_date,
            notes=notes,
            apiary_lead_approved=False,
        )
        return ToolResult(
            status="SIMULATED",
            action="QUEUE_MAINTENANCE",
            code="MAINTENANCE_TICKET_SIMULATED",
            message=(
                f"Simulated maintenance ticket queued for {canonical_hive}: "
                f"{canonical_action or 'MAINTENANCE'} (no external dispatch executed)."
            ),
            evidence={
                "hive_id": canonical_hive,
                "intervention_type": canonical_action or "MAINTENANCE",
                "ticket_id": ticket["ticket_id"] if ticket else None,
                "scheduled_date": resolved_date,
                "simulated": True,
            },
        )

    def query_eligibility(
        self,
        *,
        yard: str | None = None,
        apiary_id: str | None = None,
        hive_id: str | None = None,
        treatment_agent: str | None = None,
        as_of_date: str | date | None = None,
        overdue_only: bool = False,
        overdue_threshold_days: int | None = None,
    ) -> ToolResult:
        """Filter hives by yard, overdue inspection threshold, and treatment cooldown/compatibility."""
        try:
            as_of = _parse_iso_date(as_of_date, fallback=self._today())
        except ValueError:
            return ToolResult(
                status="FAILED",
                action="QUERY_ELIGIBILITY",
                code="INVALID_DATE",
                message=f"Invalid as_of_date '{as_of_date}'. Expected ISO YYYY-MM-DD.",
                evidence={"as_of_date": str(as_of_date)},
            )

        rules = self.store.load_rules()
        threshold = (
            int(overdue_threshold_days)
            if overdue_threshold_days is not None
            else int(rules.get("overdue_inspection_days", 14))
        )

        if hive_id:
            canonical_hive = normalize_hive_id(hive_id)
            single = self.store.get_hive(canonical_hive)
            if single is None:
                return ToolResult(
                    status="FAILED",
                    action="QUERY_ELIGIBILITY",
                    code="UNKNOWN_HIVE_ID",
                    message=f"Cannot check eligibility: hive '{canonical_hive or hive_id}' was not found.",
                    evidence={"hive_id": canonical_hive or str(hive_id)},
                )
            hives = [single]
        else:
            hives = self.store.list_hives(yard=yard, apiary_id=apiary_id)

        canonical_agent = normalize_agent(treatment_agent) if treatment_agent else ""
        if canonical_agent and canonical_agent not in rules.get("treatments", {}):
            return ToolResult(
                status="FAILED",
                action="QUERY_ELIGIBILITY",
                code="UNKNOWN_TREATMENT_AGENT",
                message=f"Treatment agent '{treatment_agent}' is not defined in domain rules.",
                evidence={
                    "treatment_agent": canonical_agent,
                    "supported_agents": sorted(rules.get("treatments", {}).keys()),
                },
            )

        eligible_hives: list[str] = []
        overdue_hives: list[str] = []
        eligible_and_overdue_hives: list[str] = []
        ineligible_details: list[dict[str, Any]] = []

        for hive in hives:
            hid = str(hive["hive_id"])
            last_insp_raw = hive.get("last_inspection_date")
            days_since_insp: int | None = None
            is_overdue = False
            if last_insp_raw:
                try:
                    last_insp = _parse_iso_date(str(last_insp_raw), fallback=as_of)
                    days_since_insp = (as_of - last_insp).days
                    is_overdue = days_since_insp > threshold
                except ValueError:
                    is_overdue = True
            else:
                is_overdue = True

            if is_overdue:
                overdue_hives.append(hid)

            blocker = (
                self._check_treatment_eligibility(hive, canonical_agent, as_of, rules)
                if canonical_agent
                else None
            )
            if blocker is None:
                if not overdue_only or is_overdue:
                    eligible_hives.append(hid)
                if is_overdue:
                    eligible_and_overdue_hives.append(hid)
            else:
                ineligible_details.append(
                    {
                        "hive_id": hid,
                        "status": blocker.status,
                        "code": blocker.code,
                        "reason": blocker.message,
                        "days_since_inspection": days_since_insp,
                    }
                )

        resolved_yard = normalize_yard_name(yard or apiary_id)
        scope_label = resolved_yard or (normalize_hive_id(hive_id) if hive_id else "all yards")
        agent_label = canonical_agent or "inspection/treatment"

        return ToolResult(
            status="SUCCESS",
            action="QUERY_ELIGIBILITY",
            code="ELIGIBILITY_EVALUATED",
            message=(
                f"Evaluated {len(hives)} hive(s) in {scope_label} for {agent_label} "
                f"as of {as_of.isoformat()}: {len(eligible_hives)} eligible, "
                f"{len(overdue_hives)} overdue for inspection (>{threshold} days)."
            ),
            evidence={
                "yard": resolved_yard,
                "treatment_agent": canonical_agent or None,
                "as_of_date": as_of.isoformat(),
                "overdue_threshold_days": threshold,
                "evaluated_count": len(hives),
                "eligible_hives": eligible_hives,
                "overdue_hives": overdue_hives,
                "eligible_and_overdue_hives": eligible_and_overdue_hives,
                "ineligible_hives": ineligible_details,
            },
        )
