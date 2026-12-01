# Workspace Rules — S1-26_AIMLCZG521 Group 58 (Apiculture Apiary Inspection & Colony-Intervention Coordinator)

## Project & Architecture Constraints
- Stack: Python 3.11+, Flask, JSON persistence (`data/state.json`), Pydantic v2, OpenAI-compatible SDK (`openai`).
- Seed data lives in `data/seed_apiary_hives.json` (synthetic apiculture records only; avoid real PII or real credentials).
- Configuration must come from `.env` (matching `.env.example`). Avoid hardcoding API keys, model IDs, or file paths.
- Phase II planned extensions (do not block Phase I core delivery): voice notes, retrieval of approved husbandry guidance, and seasonal analytics.

## Mandatory Conversational & Tool Behavior
1. **Multi-Turn Slot Retention:** Persist dialogue state in JSON (`data/state.json`) keyed by `session_id`. Once a user supplies `hive_id`, `apiary_id`, `inspection_date`, `brood_pattern`, `queen_status`, `varroa_mite_count`, `honey_supers_on`, `intervention_type`, `treatment_agent`, or `treatment_date`, retain it across turns and avoid re-asking for supplied fields.
2. **Clarification on Ambiguity:** If a user refers to "the hive" / "that colony" or gives an incomplete request without a `hive_id` in session context, ask a specific clarification question rather than guessing.
3. **Strict Tool Status Envelopes:** Every backend tool call must return a structured JSON envelope with `status` restricted to `SUCCESS`, `SIMULATED`, `FAILED`, or `PENDING_APPROVAL`. Do not report an intervention or inspection update as completed if it failed, was blocked as incompatible or premature, or is only simulated / pending approval.
4. **Incompatible & Premature Intervention Rules:**
   - **Incompatible interventions (block with `FAILED`):**
     - Synthetic miticides (`AMITRAZ`, `FLUVALINATE`, `COUMAPHOS`) are forbidden when `honey_supers_on` is `true` (honey contamination risk).
     - Overlapping or chemically incompatible active treatments are forbidden (e.g., applying `OXALIC_ACID`, `FORMIC_ACID`, or `THYMOL` while `AMITRAZ` strips are still within their active window, or stacking `FORMIC_ACID` with `THYMOL`).
   - **Premature interventions (block with `FAILED`):**
     - Repeating a treatment before its minimum re-treatment / withdrawal interval (`min_interval_days`) has elapsed since the previous application date.
     - Scheduling or logging a chemical colony treatment when no baseline inspection observation (`brood_pattern` and `varroa_mite_count`) has been recorded for the hive.
   - **Approval-gated interventions (`PENDING_APPROVAL`):**
     - Invasive or irreversible colony actions (`REQUEENING`, `COLONY_SPLIT`, `BROOD_DESTRUCTION`) require explicit apiary-lead approval (`apiary_lead_approved == true`) before completion.

## Module Ownership Boundaries (Group 58)
- Member 1 (`feat/m1-dialogue`): `src/dialogue/`
- Member 2 (`feat/m2-nlu`): `src/nlu_llm/`
- Member 3 (`feat/m3-domain`): `src/domain/`
- Member 4 (`feat/m4-api-eval`): `src/app/` and `tests/`
Each member must work on their dedicated feature branch, keep Antigravity scoped strictly to their owned files, review every generated line for viva readiness, and open a Pull Request into `main`. Only modify files inside the requested module unless explicitly instructed.
