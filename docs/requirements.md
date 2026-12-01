# Group 58 Project Requirements — Apiculture Apiary Inspection & Colony-Intervention Coordinator

**Course:** Conversational AI (`S1-26_AIMLCZG521`) — BITS Pilani WILP  
**Group ID:** Group 58  
**Assigned Topic:** Apiculture apiary inspection and colony-intervention coordinator  

---

## 1. Assignment Specification Summary

| Dimension | Assignment Requirement |
| :--- | :--- |
| **Domain** | Apiculture apiary inspection and colony-intervention coordinator |
| **Phase I Core Scope** | Track hive identity, inspection observations, and treatment intervals; flag incompatible or premature interventions. |
| **Baseline Stack** | Python, Flask, JSON (+ Pydantic v2, OpenAI-compatible SDK, `pytest`) |
| **Phase II Extensions** | Add voice notes, retrieval of approved husbandry guidance, and seasonal analytics. |

---

## 2. Functional Requirements (Phase I)

### FR-1: Hive Identity & Apiary Registry Tracking
- Maintain structured hive records in JSON (`data/seed_apiary_hives.json` seeded into runtime `data/state.json`).
- Track `hive_id`, `apiary_id`, `bee_species`, `colony_status`, `honey_supers_on`, `apiary_lead_approved`, `inspections[]`, and `treatments[]`.
- Support looking up hive status, recent inspection history, and active/past treatment intervals by `hive_id` or `apiary_id`.

### FR-2: Inspection Observation Logging
- Record structured hive inspections with `inspection_date`, `queen_status` (`SIGHTED`, `MISSING`, `VIRGIN`, `UNKNOWN`), `brood_pattern` (`SOLID`, `MODERATE`, `SPOTTY`, `NONE`), `varroa_mite_count` (mites per 100 bees), `temperament`, and free-text `notes`.
- Retain partial inspection fields across multiple conversational turns without re-asking for values already provided.

### FR-3: Treatment Interval & Intervention Safety Enforcement
Every proposed colony intervention must be validated before execution:

1. **Incompatible Intervention Detection (Block → `FAILED`):**
   - **Honey-super contamination guard:** Block synthetic miticides (`AMITRAZ`, `FLUVALINATE`, `COUMAPHOS`) whenever `honey_supers_on == true`.
   - **Chemical conflict guard:** Block overlapping treatments while an incompatible treatment is within its `active_window_days` (e.g., applying `OXALIC_ACID`, `FORMIC_ACID`, or `THYMOL` while `AMITRAZ` strips are active, or stacking `FORMIC_ACID` with `THYMOL`).
2. **Premature Intervention Detection (Block → `FAILED`):**
   - **Re-treatment / withdrawal interval guard:** Block re-applying a treatment agent (or starting a follow-up chemical treatment) before `min_interval_days` has elapsed since `applied_date` of the last treatment on that hive.
   - **Baseline inspection prerequisite:** Block chemical colony treatments if the hive has no recorded inspection observations (`inspections` is empty or missing `brood_pattern` / `varroa_mite_count`).
3. **Approval-Gated Invasive Interventions (`PENDING_APPROVAL`):**
   - High-impact interventions (`REQUEENING`, `COLONY_SPLIT`, `BROOD_DESTRUCTION`) return `PENDING_APPROVAL` unless `apiary_lead_approved == true`.

### FR-4: Multi-Turn Dialogue & Ambiguity Recovery
- Persist per-session dialogue state in `data/state.json` keyed by `session_id`.
- Carry forward active slots (`hive_id`, `apiary_id`, `inspection_date`, `brood_pattern`, `queen_status`, `varroa_mite_count`, `honey_supers_on`, `intervention_type`, `treatment_agent`, `treatment_date`) across turns.
- When the user references "the hive" or "that colony" without a `hive_id` in the current turn or session state, ask a targeted clarification question instead of guessing.

### FR-5: Strict Tool Status Envelopes
Every tool in `src/domain/` must return a JSON-serializable envelope containing:
- `status`: strictly one of `SUCCESS`, `SIMULATED`, `FAILED`, `PENDING_APPROVAL`
- `tool_name`, `hive_id`, `message`, `violations` (list of rule codes/reasons when blocked), and `data`
- The assistant response must never claim an intervention succeeded when the tool returned `FAILED`, `PENDING_APPROVAL`, or `SIMULATED`.

---

## 3. Core Evaluation Scenarios (`tests/`)

1. **Scenario 1 — Multi-turn Inspection Logging (`SUCCESS`):** User supplies `hive_id` (`HIVE-N01-102`) in Turn 1 and inspection observations (`queen_status`, `brood_pattern`, `varroa_mite_count`) across Turns 2–3; verify slot retention and JSON persistence.
2. **Scenario 2 — Incompatible Intervention Blocked (`FAILED`):** User attempts `AMITRAZ` on `HIVE-N01-101` while `honey_supers_on == true` (or `THYMOL` on `HIVE-V02-201` while `AMITRAZ` is still active); verify hard block and explicit incompatibility explanation.
3. **Scenario 3 — Premature Treatment Blocked (`FAILED`):** User attempts repeat `FORMIC_ACID` on `HIVE-N01-101` only 5 days after the prior application (`min_interval_days: 14`), or attempts treatment on uninspected `HIVE-V02-202`; verify hard block citing remaining interval / missing inspection.
4. **Scenario 4 — Approval-Gated Colony Action (`PENDING_APPROVAL`):** User requests `REQUEENING` for queenless `HIVE-V02-201` without `apiary_lead_approved`; verify `PENDING_APPROVAL` status and non-completed assistant phrasing.
5. **Scenario 5 — Ambiguity & Negative Recovery:** User asks "Apply oxalic acid to the hive" with no active `hive_id` in session; assistant asks for clarification, then succeeds on `HIVE-N01-102` once clarified (last `OXALIC_ACID` was >30 days ago and `honey_supers_on == false`).

---

## 4. Module Ownership Boundaries

| Member | Feature Branch | Module | Core Deliverables |
| :--- | :--- | :--- | :--- |
| Member 1 | `feat/m1-dialogue` | `src/dialogue/` | `state_schema.py`, `session_manager.py` (JSON session state & slot retention) |
| Member 2 | `feat/m2-nlu` | `src/nlu_llm/` | `llm_client.py`, `intent_extractor.py` (OpenAI-compatible client, mock mode, structured intent/slot extraction) |
| Member 3 | `feat/m3-domain` | `src/domain/` | `rules_engine.py`, `apiary_tools.py` (deterministic incompatibility/interval validators, strict `ToolResult` envelopes, JSON hive store) |
| Member 4 | `feat/m4-api-eval` | `src/app/`, `tests/` | `api.py` (Flask REST API + lightweight HTML chat/dashboard UI), `tests/` evaluation & regression suite |

**Workflow Rule:** One Git branch and one Antigravity workspace scope per member — each student checks out their dedicated feature branch, scopes Antigravity strictly to their owned files, reviews every generated line for viva readiness, and opens a Pull Request into `main`.

---

## 5. Phase II Planned Extensions (Roadmap)
- **Voice Notes:** Audio upload/transcription pipeline converting field beekeeper voice memos into structured inspection observations.
- **Approved Husbandry Guidance Retrieval (RAG):** Grounded retrieval over curated apiculture SOPs and integrated pest management (IPM) guidelines with source citations.
- **Seasonal Analytics:** Trend dashboards across apiaries for varroa load, brood strength, and seasonal intervention effectiveness.
