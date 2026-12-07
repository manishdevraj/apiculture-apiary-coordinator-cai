# Member 3 Walkthrough & Report Notes — Deterministic Domain Store & Apiculture Rules Engine

**Course:** Conversational AI (`S1-26_AIMLCZG521`) — BITS Pilani WILP  
**Group ID:** Group 58 (ApiGuard: Apiculture Apiary Inspection & Colony-Intervention Coordinator)  
**Branch:** `feat/m3-domain` (PR #21)

---

## 1. Owned Files & Responsibilities

| File | Responsibility |
| :--- | :--- |
| `src/domain/__init__.py` | Exports `DomainStore` and `RulesEngine` for `src/api/app.py` auto-discovery and unit tests. |
| `src/domain/store.py` | Thread-safe `DomainStore` protected by `threading.RLock`, `.env` path overrides (`HIVES_JSON_PATH`, `TREATMENTS_JSON_PATH`, `RULES_JSON_PATH`), `from_state_path()` temp-dir isolation, atomic temp-file writes (`NamedTemporaryFile` + `os.fsync` + `os.replace`), and safe `None`-returning lookups. |
| `src/domain/rules_engine.py` | Deterministic `RulesEngine` returning frozen `ToolResult` envelopes (`SUCCESS`, `SIMULATED`, `FAILED`, `PENDING_APPROVAL`) using Python `datetime.date` arithmetic and `data/rules.json`. Implements `DomainExecutorProtocol` (`execute`, `get_hive`, `list_hives`) for seamless Member 4 Flask integration. |
| `data/hives.json` | 15 synthetic hives across `North Yard` (`H-101..H-104`, `H-305`), `South Yard` (`H-201`, `H-204..H-207`), and `East Yard` (`H-202`, `H-301..H-304`) with both `honey_super_installed` and `honey_supers_on` compatibility flags. |
| `data/treatments.json` | Historical treatment records (`TRT-101-01`..`TRT-302-01`) supporting cooldown and active-window chemical conflict validation. |
| `data/rules.json` | Externalized deterministic rules: cooldown intervals (`oxalic_acid`: 21d, `formic_acid`: 28d, `thymol`: 30d, `amitraz`/`fluvalinate`/`coumaphos`: 42d), active-window incompatibilities, honey-super policies, overdue inspection threshold (14d), and approval-gated structural interventions (`REQUEENING`, `COLONY_SPLIT`, `BROOD_DESTRUCTION`). |
| `tests/test_domain.py` | 19 `pytest` unit tests covering `UC-1`..`UC-5`, `NEG-1`, `NEG-2`, FR-3 chemical/baseline/approval rules, orchestrator dispatch, and 20-worker concurrent atomic writes. |

---

## 2. Backend Tool Interface Table (For Report Section D2)

| Method / Intent | Inputs | Deterministic Guardrails | Possible `ToolResult.status` |
| :--- | :--- | :--- | :--- |
| `get_hive_status` / `QUERY_HIVE_STATUS` | `hive_id` | Canonicalizes hive ID (`h104` → `H-104`); returns `UNKNOWN_HIVE_ID` on miss (no `KeyError`). | `SUCCESS`, `FAILED` |
| `log_inspection` / `LOG_INSPECTION` | `hive_id`, `queen_status`, `brood_pattern`, `brood_frames`, `varroa_per_100`, `inspection_date`, `notes`, `dry_run` | Validates hive existence, ISO date, non-negative counts; persists atomically unless `dry_run=True`. | `SUCCESS`, `SIMULATED`, `FAILED` |
| `evaluate_and_log_treatment` / `APPLY_TREATMENT` | `hive_id`, `treatment_agent`, `treatment_date`, `apiary_lead_approved`, `dry_run` | Enforces: (1) valid hive & agent; (2) baseline inspection prerequisite; (3) synthetic miticide + honey super → `FAILED`; (4) organic acid/thymol + honey super → `PENDING_APPROVAL` (`remove honey supers`); (5) active-window incompatibility → `FAILED`; (6) `datetime.date` cooldown boundary → `FAILED` with `elapsed_days`, `required_cooldown_days`, `earliest_eligible_date`. | `SUCCESS`, `SIMULATED`, `FAILED`, `PENDING_APPROVAL` |
| `evaluate_intervention` & `queue_maintenance_ticket` / `QUEUE_MAINTENANCE` | `hive_id`, `intervention_type`, `apiary_lead_approved`, `scheduled_date`, `notes`, `dry_run` | Approval-gated actions (`REQUEENING`, `COLONY_SPLIT`, `BROOD_DESTRUCTION`) require `apiary_lead_approved=True` (`PENDING_APPROVAL` otherwise; cannot be bypassed via `queue_maintenance_ticket`); routine physical tasks (`COMB_REPLACEMENT`, `FEEDER_INSTALL`) create simulated work orders (`SIMULATED`). | `SUCCESS`, `SIMULATED`, `FAILED`, `PENDING_APPROVAL` |
| `query_eligibility` / `QUERY_ELIGIBILITY` | `yard` / `apiary_id` / `hive_id`, `treatment_agent`, `as_of_date`, `overdue_only` | Evaluates overdue inspection threshold (>14 days), honey-super rules, active-window conflicts, and cooldown expiration per hive. | `SUCCESS`, `FAILED` |

---

## 3. Unit Test Matrix (For Report Section D4)

All **19/19** tests in `tests/test_domain.py` pass under `LLM_MODE=mock` with 0 `ruff` warnings (evidence in `evidence/m3/domain_tests.log` and `evidence/m3/domain_tool_demo.log`):

| Scenario / Check | Test Function | Verified Outcome |
| :--- | :--- | :--- |
| Synthetic dataset integrity | `test_synthetic_datasets_cover_all_yards_and_scenarios` | 15 hives across 3 yards; `H-104`, `H-202`, `H-305`, weak South Yard hives `H-201`/`H-204`; all cooldown rules loaded. |
| `UC-1` Routine inspection + dry-run | `test_uc1_routine_inspection_persistence_and_dry_run` | `dry_run=True` → `SIMULATED` (non-persisted); normal call → `SUCCESS` (`INSPECTION_RECORDED`) persisted to `hives.json`. |
| `UC-2` Cooldown boundary math | `test_uc2_oxalic_acid_cooldown_boundary_math` | Day 9 (`2026-12-07`) & Day 20 (`2026-12-18`) → `FAILED` (`COOLDOWN_ACTIVE`, `earliest_eligible_date="2026-12-19"`); Day 21 (`2026-12-19`) → `SUCCESS`. |
| `UC-3` Organic + honey super | `test_uc3_organic_treatment_with_honey_supers_pending_approval` | `formic_acid`/`MAQS`/`thymol`/`apiguard` on `H-202` → `PENDING_APPROVAL` (`HONEY_SUPER_REMOVAL_REQUIRED`). |
| `UC-3` Synthetic + honey super | `test_uc3_synthetic_miticide_with_honey_supers_hard_failed` | `amitraz`/`fluvalinate`/`coumaphos` on `H-202` → `FAILED` (`HONEY_SUPER_CONTAMINATION`). |
| FR-3 Active conflict & baseline | `test_incompatible_active_treatments_and_missing_baseline_inspection_blocked` | `oxalic_acid` during active `amitraz` (`H-201`), `thymol` during active `formic_acid` (`H-207`), and uninspected `H-401` → `FAILED`. |
| `UC-4` Simulated maintenance | `test_uc4_simulated_maintenance_ticket_on_h305` | `comb_replacement` on `H-305` → `SIMULATED` (`MAINTENANCE_TICKET_SIMULATED`, `ticket_id="WO-305-01"`). |
| FR-3 Approval-gated actions | `test_approval_gated_interventions_require_apiary_lead_approval` | `REQUEENING`, `COLONY_SPLIT`, `BROOD_DESTRUCTION` → `PENDING_APPROVAL` unless `apiary_lead_approved=True` (`SUCCESS`). |
| `UC-5` Yard eligibility | `test_uc5_yard_eligibility_and_overdue_filtering` | `North Yard` / `NY` thymol query → `SUCCESS`; overdue `H-101`, `H-102` identified; supers-on `H-103` excluded. |
| `NEG-1` Unknown hive safety | `test_neg1_unknown_hive_returns_failed_without_keyerror` | `H-999` across all 6 methods → `FAILED` (`UNKNOWN_HIVE_ID`), zero unhandled exceptions. |
| M4 Orchestrator protocol | `test_orchestrator_execute_protocol_and_status_invariants` | `execute()` dispatches all 5 intents + unknown intent with strict 4-value statuses. |
| Concurrency & atomicity | `test_thread_safe_concurrent_atomic_writes` | 20 concurrent inspection writes across 8 threads → intact JSON, zero lost updates. |

---

## 4. Technical Challenge & Resolution (For Viva / Stream Video)

1. **Preventing JSON Corruption & Test-Run Side Effects under Concurrent Flask Requests:**
   - *Challenge:* Multiple Flask worker threads reading/updating `hives.json` simultaneously can truncate JSON or lose concurrent updates, and `src/api/app.py`'s auto-discovery passes a temporary `state_path` during tests.
   - *Resolution:* `DomainStore` wraps every read-modify-write inside a `threading.RLock`, writes via `tempfile.NamedTemporaryFile` + `os.fsync()` + atomic `os.replace()`, and provides `DomainStore.from_state_path()` to copy isolated JSON stores into temporary directories so automated tests never mutate tracked `data/*.json` files.
2. **Enforcing Strict 4-Status Semantics Without Bypass Paths:**
   - *Challenge:* Ensuring organic honey-super overrides (`PENDING_APPROVAL`), synthetic miticide contamination (`FAILED`), chemical active-window conflicts (`FAILED`), and physical maintenance tickets (`SIMULATED`) are never conflated with `SUCCESS`—even if a caller routes an invasive action (`REQUEENING`) through `queue_maintenance_ticket`.
   - *Resolution:* `queue_maintenance_ticket` checks `rules.json`'s `approval_gated_interventions` and delegates invasive actions back to `evaluate_intervention`, guaranteeing approval gates cannot be bypassed.
