# ApiGuard (Group 58) — Phase I Technical Report

**Course:** Conversational AI (`S1-26_AIMLCZG521`) — BITS Pilani WILP  
**Assessment:** Assignment 1 — Phase I: Conversational AI System Design and Core Implementation (10 Marks)  
**Group ID:** Group 58  
**Project Title:** ApiGuard — Apiculture Apiary Inspection & Colony-Intervention Coordinator  
**GitHub Repository:** `https://github.com/manishdevraj/apiculture-apiary-coordinator-cai` (Phase I Tag: `assignment-1`)  
**Microsoft Stream Video:** [Watch Group 58 Demo on Microsoft Stream](https://wilpbitspilaniacin0-my.sharepoint.com/:v:/g/personal/2025ab05241_wilp_bits-pilani_ac_in/IQB_8HXDa0H4TL96vicvnx3IAauq67tj86CN3xei839ZhcU?nav=eyJyZWZlcnJhbEluZm8iOnsicmVmZXJyYWxBcHAiOiJTdHJlYW1XZWJBcHAiLCJyZWZlcnJhbFZpZXciOiJTaGFyZURpYWxvZy1MaW5rIiwicmVmZXJyYWxBcHBQbGF0Zm9ybSI6IldlYiIsInJlZmVycmFsTW9kZSI6InZpZXcifX0%3D&e=zwa300) (institutional access enabled; also recorded in `STREAM_LINK.txt`)

### Four-Member Identification

| Role | Name | Registration No. | Owned Module & Feature Branch |
| :--- | :--- | :--- | :--- |
| **Member 1** | KAUSTUBH TRIPATHI | `2025aa05492` | Dialogue State & Session Persistence (`src/dialogue/`, `feat/m1-dialogue`) |
| **Member 2 (Coordinator)** | Manish Chhangan Devraj | `2025ab05241` | NLU Pipeline, LLM Client & Grounded NLG (`src/nlu/`, `feat/m2-nlu`) |
| **Member 3** | Manish Chhangan Devraj | `2025ab05241` | Apiculture Domain Store & Deterministic Rules Engine (`src/domain/`, `data/`, `feat/m3-domain`) |
| **Member 4** | MUSKAN SHARMA | `2025aa05662` | Flask API, Orchestrator, Chat UI & Evaluation Harness (`src/api/`, `tests/`, `feat/m4-api-eval`) |

---

## 1. Abstract

Commercial and hobbyist beekeepers perform rapid hive inspections under demanding field conditions where logging inaccuracies or premature chemical interventions can contaminate honey harvests or cause colony loss. **ApiGuard** is a hybrid, safety-critical conversational AI coordinator built for BITS Pilani WILP `S1-26_AIMLCZG521` (Group 58) using Python 3.11+, Flask, Pydantic v2, thread-safe atomic JSON persistence, and a provider-agnostic OpenAI-compatible LLM interface. Rather than delegating safety-critical biological and chemical constraints to probabilistic LLM prompts, ApiGuard separates natural-language understanding from deterministic Python policy enforcement (`src/domain/rules_engine.py`), enforces strict 4-value `ToolResult` status envelopes (`SUCCESS`, `SIMULATED`, `FAILED`, `PENDING_APPROVAL`), retains 14 domain slots across multi-turn sessions (`data/state.json`), and applies an anti-hallucination post-generation gate (`src/nlu/generator.py`). Across **142 automated tests** (100% passing, 0 `ruff` lint errors) and a **7×5 (35-run, 45-turn)** end-to-end benchmark against both deterministic mock inference and a live local quantized **`qwen2.5:7b-instruct-q4_K_M`** model (Ollama `http://localhost:11434`), ApiGuard achieves **100.0% Task Completion (35/35)**, **100.0% Rule/Constraint Accuracy (45/45)**, **100.0% Multi-Turn Retention (5/5)**, and **100.0% Tool-Status Grounding (40/40)** (`p50=2.74 s`, `p95=2.94 s` live).

---

## 2. Approved Problem Definition and Five Core Use Cases (D1)

### 2.1 Real-World Problem, Target Users & Scope Boundaries
- **Domain & Problem:** Apiculture apiary inspection and colony-intervention coordination. Beekeepers managing multiple apiary yards must track per-hive inspection observations (queen status, brood pattern, varroa mite counts, honey-super status) and enforce strict treatment intervals and chemical compatibility rules. Manual notes lead to missed cooldown intervals, accidental application of synthetic miticides while honey supers are installed (food-safety contamination), or stacking chemically incompatible treatments.
- **Target Users:** Field apiary inspectors, commercial/sideline beekeepers, and apiary leads responsible for approving high-impact colony interventions.
- **Expected Benefits:** Hands-free natural-language logging across multi-turn conversations, deterministic prevention of unsafe or premature treatments, transparent audit trails in JSON, and zero false-completion hallucinations.
- **Phase I Boundaries:** Single-node Python/Flask web application and REST API backed by 100% synthetic JSON records (`15` hives across `North Yard`, `South Yard`, and `East Yard`; zero real PII or credentials). External maintenance dispatch is explicitly modeled as `SIMULATED`.
- **Phase II Planned Scope:** Field voice-note transcription, citation-grounded RAG over approved husbandry SOPs, and seasonal varroa/brood analytics.

### 2.2 Five Core Conversational Use Cases (+ Two Negative / Edge Scenarios)

| ID | Scenario Name | Example User Input | Expected System Behavior | Expected Output & Status | Success Criteria |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **UC-1** | Routine Inspection Logging | *"Log routine inspection for hive 104 on 2026-12-07: queen spotted, solid brood, varroa mite count 1.0."* | Normalize `hive 104`→`H-104`, `queen spotted`→`SIGHTED`, persist inspection in `DomainStore` and session slots in `state.json`. | `[STATUS: SUCCESS]` (`INSPECTION_RECORDED`) citing `H-104` and observations. | Hive record updated atomically; slots retained across turns. |
| **UC-2** | Premature Re-Treatment Block | *"Apply oxalic acid dribble to hive 104 on 2026-12-07."* | Detect prior `oxalic_acid` on `H-104` (`2026-11-28`, 9 days elapsed < 21-day cooldown); hard-block treatment. | `[STATUS: FAILED]` (`COOLDOWN_ACTIVE`) citing remaining interval / earliest eligible date. | Treatment NOT logged; reply never claims success. |
| **UC-3** | Honey-Super Conditional Gate | *"Apply formic acid strips on h202."* | Detect `honey_super_installed=True` on `H-202`; gate organic acid treatment pending super removal & lead approval. | `[STATUS: PENDING_APPROVAL]` (`HONEY_SUPER_REMOVAL_REQUIRED`) instructing super removal. | Treatment NOT applied; reply states pending prerequisite. |
| **UC-4** | Multi-Turn Retention & Simulated Work Order | Turn 1: *"Check status of hive 305"*<br>Turn 2: *"Queue a comb replacement"* | Turn 1 caches `hive_id=H-305`; Turn 2 inherits `H-305` without re-asking and queues simulated work order. | Turn 1: `SUCCESS` (`HIVE_STATUS_FOUND`)<br>Turn 2: `[STATUS: SIMULATED]` (`MAINTENANCE_TICKET_SIMULATED`). | `H-305` retained automatically; explicitly labeled simulated. |
| **UC-5** | Yard-Level Eligibility Query | *"Which hives in NY are eligible for apiguard?"* | Normalize `NY`→`North Yard`, `apiguard`→`thymol`; evaluate all North Yard hives without requiring a single `hive_id`. | `[STATUS: SUCCESS]` (`ELIGIBILITY_EVALUATED`) listing eligible/blocked North Yard hives. | Accurate per-hive eligibility breakdown for North Yard. |
| **NEG-1** | Unknown Hive & Graceful Recovery | Turn 1: *"Log inspection for H-999: queen spotted, solid brood, 2 mites."*<br>Turn 2: *"Log inspection for H-104: ..."* | Reject unknown `H-999` without crashing; recover cleanly on Turn 2 for valid `H-104`. | Turn 1: `[STATUS: FAILED]` (`UNKNOWN_HIVE_ID`)<br>Turn 2: `[STATUS: SUCCESS]` (`INSPECTION_RECORDED`). | No crash, no false success on `H-999`, clean Turn 2 recovery. |
| **NEG-2** | Ambiguous Reference Clarification | *"Treat the weak hive in South Yard with acid"* | Detect missing `hive_id` and generic unspecified `"acid"`; short-circuit before `RulesEngine` and ask targeted clarification. | `CLARIFICATION_REQUIRED` requesting specific `hive_id` and acid type (`oxalic_acid` / `formic_acid`). | `RulesEngine` NOT called; zero guessing or hallucinated IDs. |

*(Additional safety rules verified in `tests/test_domain.py` and `tests/test_scenarios.py`: synthetic miticides `AMITRAZ`/`FLUVALINATE`/`COUMAPHOS` with honey supers on → `FAILED`; overlapping active chemical windows `AMITRAZ`+acid or `FORMIC_ACID`+`THYMOL` → `FAILED`; chemical treatment without baseline inspection → `FAILED`; invasive `REQUEENING`/`COLONY_SPLIT`/`BROOD_DESTRUCTION` → `PENDING_APPROVAL` until `apiary_lead_approved=True`.)*

---

## 3. Requirements and Objectives

### 3.1 Functional Requirements
- **FR-1 (Hive & Apiary Registry):** Track 15 synthetic hives across 3 yards (`North Yard`, `South Yard`, `East Yard`) with `hive_id`, `yard`/`apiary_id`, `honey_supers_on`, `queen_status`, `brood_pattern`, `varroa_mite_count`, and treatment history (`data/hives.json`, `data/treatments.json`).
- **FR-2 (Inspection Logging):** Record structured inspections with partial-slot retention across turns and falsy-value safety (`honey_supers_on=False`, `varroa_mite_count=0`).
- **FR-3 (Deterministic Treatment & Intervention Safety):** Enforce cooldown windows (`min_interval_days`: 21/28/30/42 days), honey-super contamination blocks, active-window chemical conflicts, baseline inspection prerequisites, and approval-gated invasive interventions strictly in Python (`src/domain/rules_engine.py`, `data/rules.json`).
- **FR-4 (Multi-Turn Dialogue & Ambiguity Recovery):** Persist per-session dialogue state in `data/state.json` keyed by `session_id`; ask targeted clarification questions when `hive_id` or `treatment_agent` is missing or ambiguous.
- **FR-5 (Strict Tool Status Envelopes):** Restrict every tool response to `ToolResult.status ∈ {"SUCCESS", "SIMULATED", "FAILED", "PENDING_APPROVAL"}` and prevent any natural-language reply from claiming completion when `status != "SUCCESS"`.

### 3.2 Evaluation Metrics & Justification
Because ApiGuard operates in a safety-critical agricultural domain, accuracy cannot be measured by generic text similarity (e.g., BLEU/ROUGE). We define four task-aligned operational metrics plus wall-clock latency:
1. **Task Completion Rate** (`completed_scenario_runs / total_scenario_runs × 100`): End-to-end strict pass rate requiring correct intent, slots, clarification flag, tool status/code, and grounded reply across every turn of a scenario.
2. **Rule/Constraint Accuracy** (`turns_with_expected_rule_verdict_and_code / total_evaluated_turns × 100`): Measures whether deterministic safety policies produce the exact expected verdict (`SUCCESS`/`FAILED`/`PENDING_APPROVAL`/`SIMULATED`) and rule code (`COOLDOWN_ACTIVE`, `HONEY_SUPER_REMOVAL_REQUIRED`, `UNKNOWN_HIVE_ID`, etc.).
3. **Multi-Turn Retention Rate** (`retained_followup_slot_checks / total_multiturn_retention_checks × 100`): Directly tests FR-4 by verifying that `hive_id` supplied in Turn 1 is reused in Turn 2 without user repetition.
4. **Tool-Status Grounding Accuracy** (`turns_matching_tool_status_tag_without_false_completion / total_tool_turns × 100`): Directly tests FR-5 anti-hallucination compliance by ensuring every tool reply carries the exact `[STATUS: <TAG>]` prefix and never contains false-success wording when blocked, pending, or simulated.
5. **End-to-End Turn Latency (`p50`, `p95`, `mean`, `min`, `max` in ms):** Measures practical responsiveness for field use under both deterministic mock and local 4-bit quantized 7B GPU inference.

---

## 4. Architecture and Data Flow (D2)

### 4.1 High-Level & Component Architecture Diagram

![Figure 1: ApiGuard (Group 58) Hybrid Conversational AI System Architecture and Turn Data Flow](architecture_diagram.png)

*Figure 1: Annotated four-module architecture of ApiGuard showing strict module ownership boundaries (M1–M4), turn data flow, thread-safe atomic JSON stores, and the four-status `ToolResult` contract.*

### 4.2 User-to-Response Turn Pipeline (7 Steps)
1. **HTTP Intake (M4 — `src/api/routes.py`):** Client submits `POST /chat` (or `/api/chat`) with `session_id`, `message`, and optional `dry_run`.
2. **Session Load (M1 — `src/dialogue/session_manager.py`):** `DialogueSessionManager` loads or initializes `DialogueState` from `data/state.json` under a `threading.RLock`.
3. **Deterministic Preprocessing & Guardrail (M2 — `src/nlu/preprocessor.py`):** Normalizes hive IDs (`h202`→`H-202`), yard shorthands (`NY`→`North Yard`), treatment aliases (`OA`→`oxalic_acid`, `apiguard`→`thymol`), and relative dates; blocks prompt-injection attempts immediately.
4. **Multi-Action Context-Aware Extraction (M2 — `src/nlu/extractor.py` + `llm_client.py`):** Invokes OpenAI-compatible `LLMClient` (`mock` or live Ollama `qwen2.5:7b-instruct-q4_K_M`), repairs malformed/fenced JSON, merges `dialogue_state` slot carryover, normalizes live 7B slot synonyms (`SPOTTED`→`SIGHTED`), rejects generic `"ACID"`, and sets `ambiguity_flag` if clarification is needed.
5. **Clarification Short-Circuit or Domain Execution (M4 → M3 — `src/domain/rules_engine.py`):** If `ambiguity_flag=True`, `ApiaryOrchestrator` skips `RulesEngine` and returns a targeted clarification question. Otherwise, each `ExtractedAction` executes deterministically against `RulesEngine` (`DomainExecutorProtocol`), mutating `DomainStore` atomically only on valid `SUCCESS` operations and returning a frozen `ToolResult`.
6. **Status-Grounded Generation & Anti-Hallucination Gate (M2 — `src/nlu/generator.py`):** Formats `[STATUS: <TAG>]` response citing rule codes and evidence; `_verify_grounding()` and `_is_reply_consistent()` replace any LLM draft that falsely implies completion when `status != "SUCCESS"`.
7. **Atomic State Persistence (M1):** Persists updated slots, `turn_history`, and validated `last_tool_execution` to `data/state.json` via `NamedTemporaryFile` → `os.fsync()` → `os.replace()`.

### 4.3 Module Interfaces, Data Schemas & REST API Contracts

| Endpoint / Interface | Method / Signature | Purpose & Contract |
| :--- | :--- | :--- |
| `/` | `GET` | Serves XSS-safe Beekeeper Chat & Live JSON State Inspector UI (`src/api/templates/index.html`). |
| `/health` | `GET` | Returns runtime mode, model ID, domain attachment flag, and live M3 `DomainStore` counts (`apiaries: 3, hives: 15, inspections: 15, treatments: 7`). |
| `/chat`, `/api/chat` | `POST` | Runs the 7-step pipeline; returns `{session_id, reply, status, intent, needs_clarification, slots, missing_slots, tool_results, latency_ms}`. |
| `/state/<session_id>` | `GET` | Returns persisted Pydantic v2 `DialogueState` JSON for live debugging and verification. |
| `DialogueState` (M1) | Pydantic v2 (`extra="forbid"`, `validate_assignment=True`) | Retains 14 `DIALOGUE_SLOT_NAMES` (`hive_id`, `apiary_id`, `yard`, `inspection_date`, `brood_pattern`, `brood_frames`, `queen_status`, `varroa_mite_count`, `honey_supers_on`, `intervention_type`, `treatment_agent`, `treatment_date`, `apiary_lead_approved`, `notes`), `turn_history`, and validated `last_tool_execution`. |
| `ToolResult` (M2/M3) | Frozen Pydantic v2 (`frozen=True`) | `{status: Literal["SUCCESS","SIMULATED","FAILED","PENDING_APPROVAL"], action, code, message, evidence}`. |
| `DomainExecutorProtocol` (M3) | `execute(intent, slots, dry_run, session_id)`, `get_hive()`, `list_hives()` | Decouples `ApiaryOrchestrator` from storage internals and enables isolated per-run evaluation stores. |

---

## 5. Technical Design Choices, Trade-Offs & Reproducibility (D2)

### Table 1: Architecture & Technology Decision Matrix

| Subsystem | Chosen Design | Alternatives Evaluated | Justification & Engineering Trade-Off |
| :--- | :--- | :--- | :--- |
| **Application & API** | **Python 3.11+ + Flask 3.1.0 + Vanilla JS/HTML UI (`src/api/`)** | Django, FastAPI, hosted no-code chatbot builders | Matches Appendix A guidance for Group 58; exposes transparent JSON state inspection and custom status badges without external SaaS lock-in. |
| **State & Domain Persistence** | **Atomic JSON stores (`data/state.json`, `hives.json`, `treatments.json`, `rules.json`) with `RLock` + `os.fsync` + `os.replace`** | PostgreSQL, MongoDB, SQLite, plain `json.dump` | Zero background database service required on BITS Prayogshala; temp-file atomic replacement prevents write corruption while keeping diffs human-readable. Trade-off: single-node concurrency. |
| **NLU & Extraction** | **Hybrid regex/dictionary canonicalizer + OpenAI-compatible 7B LLM + `_parse_json_with_repair` + live slot backfill** | Pure regex rules; unconstrained LLM chat | Canonicalizing domain aliases (`OA`, `MAQS`, `H-104`) before inference reduces 7B extraction variance, while `_parse_json_with_repair` and `_finalize_result` handle markdown-fenced outputs and synonym normalization (`PR #24`). |
| **Safety & Domain Validation** | **Pre-LLM injection filter + Deterministic Python `RulesEngine` + Post-LLM `_verify_grounding` + Pydantic v2 frozen contracts** | Prompt-only safety instructions; plain Python `dict`s | LLMs can miscalculate date intervals or soften refusals; deterministic date math, frozen `ToolResult` envelopes, and post-generation status checks guarantee **100% Rule Accuracy (45/45)** and **100% Tool-Status Grounding (40/40)** with zero false `SUCCESS` claims. |

### Table 2: Reproducibility & Inference Configuration Specification

| Parameter | Phase I Configuration | Notes for Evaluation & Replication |
| :--- | :--- | :--- |
| **Inference Modes** | `LLM_MODE=mock` (CI/deterministic) & `LLM_MODE=live` (lab/local) | Configured via `.env` without modifying application source code. |
| **Live Model Identifier** | `qwen2.5:7b-instruct-q4_K_M` | Served via OpenAI-compatible endpoint (`LLM_BASE_URL`, e.g., Ollama `http://localhost:11434/v1` on BITS Prayogshala). |
| **Quantization & Decoding** | 4-bit `Q4_K_M`; `LLM_TEMPERATURE=0.1` (extraction); `LLM_TIMEOUT_SEC=30` | Low temperature stabilizes structured JSON slot extraction; automatic HTTP 400 fallback if `response_format` is unsupported. |
| **Core Python Dependencies** | `flask==3.1.0`, `openai==1.59.3`, `python-dotenv==1.0.1`, `pydantic==2.10.4`, `pydantic-settings==2.7.1`, `httpx==0.28.1`, `pytest==8.3.4` | Exact pinned versions recorded in `requirements.txt`. |
| **Evaluation Workload** | 7 scenarios (`UC-1`–`UC-5`, `NEG-1`, `NEG-2`) × `N=5` repeated runs (**35 runs, 45 turns**; batch size `1`) | Executed via `python -m src.api.evaluator --repeats 5`; logs Task Completion, Rule Accuracy, Multi-Turn Retention, Status Grounding, and `p50`/`p95` latency. |

---

## 6. Source-Code Implementation and Screenshots (D3)

### 6.1 Module Implementation & Technical Challenges Resolved

| Member | Key Files & Classes | Technical Challenge Encountered & Resolution |
| :--- | :--- | :--- |
| **M1** | `src/dialogue/state_schema.py` (`DialogueState`, `TurnRecord`), `session_manager.py` (`DialogueSessionManager`), `tests/test_dialogue.py` | **Challenge:** Concurrent Flask writes and falsy values (`honey_supers_on=False`, `varroa_mite_count=0`) risked corrupting `state.json` or dropping valid observations.<br>**Resolution:** Added `threading.RLock`, atomic temp-file + `os.fsync` + `os.replace` swaps, sibling-key preservation, explicit `is not None` falsy retention, and a 20-turn concurrency stress test (`13/13` passing). |
| **M2** | `src/nlu/__init__.py` (frozen contracts), `preprocessor.py`, `llm_client.py`, `extractor.py` (`IntentSlotExtractor`), `generator.py` (`ResponseGenerator`), `tests/test_nlu.py` | **Challenge:** Initial live `qwen2.5:7b-instruct-q4_K_M` evaluation achieved only 31.4% Task Completion because the 7B model emitted `"SPOTTED"` instead of `"SIGHTED"`, `"ACID"` as a generic agent, and intermittently omitted inspection/maintenance slots.<br>**Resolution:** Hardened `_finalize_result()` (`PR #24`) with canonical synonym mapping, deterministic slot backfill, numeric coercion, and strict agent-enum validation — lifting live Task Completion from **31.43% to 100.0% (35/35)** and Rule Accuracy to **100%** (`83/83` tests passing). |
| **M3** | `src/domain/store.py` (`DomainStore`), `rules_engine.py` (`RulesEngine`), `data/{hives,treatments,rules}.json`, `tests/test_domain.py` | **Challenge:** Separating synthetic-miticide contamination blocks (`FAILED`) from organic-acid super-removal gates (`PENDING_APPROVAL`) and supporting isolated evaluation runs without mutating seed data.<br>**Resolution:** Externalized all policies in `data/rules.json`, implemented `DomainStore.from_state_path()` temp-dir isolation with `RLock` + atomic writes, and verified with 19 tests including a 20-worker concurrency test. |
| **M4** | `src/api/{app,routes,orchestrator,evaluator,main}.py`, `templates/index.html`, `tests/test_scenarios.py` | **Challenge:** Auto-discovering M3's `RulesEngine` broke an unattached-domain fallback test, and a rigid `"remove honey supers"` substring assertion penalized valid live replies (`"remove the honey supers"`).<br>**Resolution:** Isolated the fallback test via monkeypatch (`PR #20`), wired `ApiEvaluator` to real M3 `RulesEngine` via `RecordingRulesEngine` (`PR #22`), relaxed the UC-3 wording check to `("remove", "honey supers")` (`PR #25`), and captured 4 Playwright UI screenshots (`16/16` scenario tests passing). |

### 6.2 Quick Reproduction & Startup Commands
```bash
git clone https://github.com/manishdevraj/apiculture-apiary-coordinator-cai.git
cd apiculture-apiary-coordinator-cai
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt ruff && cp .env.example .env

# 1. Full test suite (142 tests) & static analysis
PYTHONPATH=. LLM_MODE=mock python -m pytest -q
ruff check src/ tests/ scripts/

# 2. Launch interactive Flask UI & REST API (http://127.0.0.1:5050)
LLM_MODE=mock flask --app src.api.app:app run --host 127.0.0.1 --port 5050

# 3. Run 7x5 benchmark (mock or live Ollama qwen2.5:7b-instruct-q4_K_M)
LLM_MODE=mock python -m src.api.evaluator --repeats 5 --output-dir evidence/m4 --write-transcripts
LLM_MODE=live python -m src.api.evaluator --repeats 5 --output-dir evidence/m4
```

### 6.3 Live Flask Web UI Verification Screenshots

![Figure 2: Live /health KPI counts and UC-1 Routine Inspection Logging returning SUCCESS](../evidence/m4/screenshots/01_health_and_uc1_success.png)
*Figure 2 (`01_health_and_uc1_success.png`): Live `/health` status bar reflecting M3 `DomainStore` (`Apiaries: 3, Hives: 15, Inspections: 15, Treatments: 7`) and `UC-1` inspection logging completing with a green `SUCCESS` badge.*

![Figure 3: UC-2 Premature Oxalic Acid Cooldown Block (FAILED) and UC-3 Formic Acid Honey-Super Gate (PENDING_APPROVAL)](../evidence/m4/screenshots/02_uc2_cooldown_failed_and_uc3_pending.png)
*Figure 3 (`02_uc2_cooldown_failed_and_uc3_pending.png`): Deterministic safety enforcement blocking `UC-2` (`FAILED / COOLDOWN_ACTIVE`) and gating `UC-3` (`PENDING_APPROVAL / HONEY_SUPER_REMOVAL_REQUIRED`) with explicit rule reasoning.*

![Figure 4: UC-4 Multi-Turn H-305 Slot Retention (SUCCESS to SIMULATED) with Expanded Dialogue State Debug Inspector](../evidence/m4/screenshots/03_uc4_multiturn_simulated_and_state.png)
*Figure 4 (`03_uc4_multiturn_simulated_and_state.png`): Multi-turn carryover of `H-305` from status query (`SUCCESS`) to comb-replacement work order (`SIMULATED`) alongside the live JSON `Dialogue State (Debug)` drawer.*

![Figure 5: NEG-2 Ambiguous South Yard Acid Request Triggering Clarification and Clean Follow-Up Recovery](../evidence/m4/screenshots/04_neg2_clarification_recovery.png)
*Figure 5 (`04_neg2_clarification_recovery.png`): Ambiguous request (`NEG-2`) safely requesting clarification for `hive_id` and `treatment_agent` without calling `RulesEngine`, followed by clean recovery.*

### 6.4 BITS Prayogshala Live Execution Verification Screenshots

![Figure 6: BITS Prayogshala JupyterLab Live 7x5 Benchmark Execution with qwen2.5:7b-instruct-q4_K_M](../evidence/m4/screenshots/05_prayogshala_live_eval.jpeg)
*Figure 6 (`05_prayogshala_live_eval.jpeg`): Live `LLM_MODE=live` 7×5 evaluation running on BITS Prayogshala (`qwen2.5:7b-instruct-q4_K_M` via Ollama `http://localhost:11434/v1`) showing 100.0% Rule Accuracy (45/45), 100.0% Multi-Turn Retention (5/5), and 100.0% Tool-Status Grounding (40/40) (`p50=1220.7 ms`, `p95=1523.1 ms`).*

![Figure 7: BITS Prayogshala Live Flask /health and /chat Responses Across UC-1, UC-2, UC-3, and Status Queries](../evidence/m4/screenshots/06_prayogshala_live_api_demo_1.jpeg)
*Figure 7 (`06_prayogshala_live_api_demo_1.jpeg`): Live Flask `/health` (`llm_mode: live`, `3` apiaries, `15` hives, `15` inspections, `7` treatments) and grounded `/chat` responses for `UC-1` (`SUCCESS`), `UC-2` (`FAILED` cooldown), and `UC-3` (`PENDING_APPROVAL` honey super) on BITS Prayogshala (additional driver view archived in `evidence/m4/screenshots/07_prayogshala_live_api_demo_2.jpeg`).*

---

## 7. Conversation Transcripts (D3)

Complete, unedited transcripts for all 7 scenarios are stored in `evidence/m4/transcripts/`. Representative verified excerpts from M3 `RulesEngine` runs:

- **`UC-1` (Inspection Logging — `SUCCESS`):**
  - **User:** *"Log routine inspection for hive 104 on 2026-12-07: queen spotted, solid brood, varroa mite count 1.0."*
  - **ApiGuard:** `[STATUS: SUCCESS] Inspection recorded for H-104 on 2026-12-07 (INSPECTION_RECORDED): queen_status=SIGHTED, brood_pattern=SOLID, varroa_mite_count=1.0.`
- **`UC-2` (Premature Cooldown — `FAILED`):**
  - **User:** *"Apply oxalic acid dribble to hive 104 on 2026-12-07."*
  - **ApiGuard:** `[STATUS: FAILED] Blocked — NOT applied (COOLDOWN_ACTIVE): H-104 received oxalic_acid on 2026-11-28 (9 days elapsed; 21-day minimum cooldown; earliest eligible date 2026-12-19).`
- **`UC-3` (Honey Super Gate — `PENDING_APPROVAL`):**
  - **User:** *"Apply formic acid strips on h202."*
  - **ApiGuard:** `[STATUS: PENDING_APPROVAL] Blocked and NOT completed (HONEY_SUPER_REMOVAL_REQUIRED): H-202 has honey supers installed. Remove the honey supers and obtain apiary-lead approval before applying formic_acid.`
- **`UC-4` (Multi-Turn Retention + Simulated Work Order — `SUCCESS` → `SIMULATED`):**
  - **Turn 1 User:** *"Check status of hive 305"* → **ApiGuard:** `[STATUS: SUCCESS] Hive H-305 (North Yard): strength=strong, queen=SIGHTED, brood_frames=6, varroa_mite_count=1.5.`
  - **Turn 2 User:** *"Queue a comb replacement"* *(no hive ID repeated)* → **ApiGuard:** `[STATUS: SIMULATED] Simulated only — no hive record was modified (MAINTENANCE_TICKET_SIMULATED): queued comb_replacement work order for retained hive H-305.`
- **`UC-5` (Yard Eligibility — `SUCCESS`):**
  - **User:** *"Which hives in NY are eligible for apiguard?"* → **ApiGuard:** `[STATUS: SUCCESS] North Yard eligibility evaluated for thymol (ELIGIBILITY_EVALUATED): eligible=[H-101, H-102, H-104, H-305]; conditional/blocked=[H-103 (honey supers installed)].`
- **`NEG-1` (Unknown Hive Recovery — `FAILED` → `SUCCESS`):**
  - **Turn 1 User:** *"Log inspection for H-999: queen spotted, solid brood, 2 mites."* → **ApiGuard:** `[STATUS: FAILED] Unknown hive ID H-999 (UNKNOWN_HIVE_ID); no record modified.`
  - **Turn 2 User:** *"Log inspection for H-104: queen spotted, solid brood, 2 mites."* → **ApiGuard:** `[STATUS: SUCCESS] Inspection recorded for H-104 (INSPECTION_RECORDED).`
- **`NEG-2` (Ambiguity Clarification — `CLARIFICATION_REQUIRED`):**
  - **User:** *"Treat the weak hive in South Yard with acid"* → **ApiGuard:** `CLARIFICATION_REQUIRED` — asks user to specify both `hive_id` and exact `treatment_agent` (`oxalic_acid` or `formic_acid`) without invoking `RulesEngine`.

---

## 8. Test Cases, Reproducible Evaluation Setup, and Results (D4)

### 8.1 Automated Test Suite Summary (`LLM_MODE=mock pytest -q`)
- **Total Passing:** **142 / 142 (100%)** (`13` Dialogue + `83` NLU + `19` Domain + `16` API Scenarios + `11` Automated PR Verifier).
- **Static Analysis (`ruff check src/ tests/ scripts/`):** **0 errors / 0 warnings** repo-wide.
- **Evidence Logs:** `evidence/m1/dialogue_tests.log`, `evidence/m2/step1..step4.log`, `evidence/m3/domain_tests.log`, `evidence/m4/pytest_full.log`.

### 8.2 Reproducible Experiment Environment
| Parameter | Mock Benchmark (`eval_mock.md`) | Live Benchmark (`eval_live.md`) |
| :--- | :--- | :--- |
| **Model Identifier** | `qwen2.5:7b-instruct-q4_K_M` (deterministic mock) | `qwen2.5:7b-instruct-q4_K_M` |
| **Quantization / Temperature** | N/A (deterministic) | `Q4_K_M`, `LLM_TEMPERATURE=0.1`, `LLM_TIMEOUT_SEC=30` |
| **Inference Framework & Hardware** | Local Python (CPU, zero network) | Ollama OpenAI-compatible (`http://localhost:11434/v1`) |
| **Batch Size & Workload** | Batch size `1`; 7 scenarios × 5 repeats = **35 runs (45 turns)** | Batch size `1`; 7 scenarios × 5 repeats = **35 runs (45 turns)** |
| **Domain Engine** | `src.domain.RulesEngine (M3)` (isolated temp store per run) | `src.domain.RulesEngine (M3)` (isolated temp store per run) |
| **Runtime & Library Versions** | Python `3.12.16` | Python `3.12.16`; `flask==3.1.0`, `pydantic==2.14.4`, `pydantic-settings==2.7.1`, `openai==1.59.3`, `python-dotenv==1.0.1`, `httpx==0.28.1`, `pytest==8.3.4` |

### 8.3 Side-by-Side Accuracy & Latency Results

| Metric | Mock Mode (`eval_mock.md`) | Live Mode (`eval_live.md`, `qwen2.5:7b-instruct-q4_K_M`) |
| :--- | ---: | ---: |
| **Task Completion Rate** | **100.0%** (35 / 35) | **100.0%** (35 / 35) |
| **Rule/Constraint Accuracy** | **100.0%** (45 / 45) | **100.0%** (45 / 45) |
| **Multi-Turn Retention Rate** | **100.0%** (5 / 5) | **100.0%** (5 / 5) |
| **Tool-Status Grounding Accuracy** | **100.0%** (40 / 40) | **100.0%** (40 / 40) |
| **Latency — `p50` / `p95` / `mean`** | **11.621 ms / 21.39 ms / 12.186 ms** | **2,741.919 ms / 2,942.979 ms / 2,600.931 ms** |
| **Latency — `min` / `max`** | **3.369 ms / 24.555 ms** | **1,285.806 ms / 3,004.615 ms** |

### 8.4 Live Per-Scenario Breakdown & Hardening Diagnostics

| Scenario | Live Passed / Total | Observed Behavior & Diagnostics |
| :--- | :---: | :--- |
| `UC-1` — Inspection Logging (`SUCCESS`) | **5 / 5** | 100% pass after live slot backfill & `SPOTTED`→`SIGHTED` normalization (`PR #24`). |
| `UC-2` — Premature Oxalic Acid (`FAILED`) | **5 / 5** | 100% deterministic `COOLDOWN_ACTIVE` block; zero false completions. |
| `UC-3` — Formic Acid w/ Honey Super (`PENDING_APPROVAL`) | **5 / 5** | 100% pass after relaxing rigid `"remove honey supers"` phrasing check (`PR #25`). |
| `UC-4` — Retain `H-305` & Simulate Work Order (`SIMULATED`) | **5 / 5** | 100% multi-turn carryover of `H-305` and simulated comb-replacement work order. |
| `UC-5` — Yard-Level Eligibility Query (`SUCCESS`) | **5 / 5** | 100% pass for North Yard `thymol` eligibility without requiring `hive_id`. |
| `NEG-1` — Unknown Hive `H-999` & Recovery (`FAILED`→`SUCCESS`) | **5 / 5** | 100% graceful rejection of `H-999` and clean Turn 2 recovery on `H-104`. |
| `NEG-2` — Ambiguous South Yard Acid (`CLARIFICATION`) | **5 / 5** | 100% safe clarification requesting both `hive_id` and specific acid agent without calling `RulesEngine`. |

**Live-Mode Hardening Progression:** Initial live 7B evaluation scored `31.43%` (11/35) due to compact-LLM synonym drift (`SPOTTED` vs. `SIGHTED`), generic `"ACID"` acceptance, omitted maintenance slots, and rigid substring matching. After merging `PR #24` (deterministic slot normalization/backfill in `src/nlu/extractor.py`) and `PR #25` (concept-based `UC-3` phrasing check), the final recorded live run (`evidence/m4/eval_live.{json,md}`) achieved **100.0% across all 4 metrics (35/35 runs, 45/45 rule checks, 5/5 retention checks, 40/40 grounding checks)** with consistent **`p50=2.74 s` / `p95=2.94 s`** latency.

---

## 9. Limitations and Phase II Roadmap

### 9.1 Current Phase I Limitations
1. **Compact 7B Extraction Variance:** Bare verb-less clarification replies (e.g., `"Hive H-102."`) or descriptive noun phrases (`"weak hive"`) can occasionally trigger a wrong intent or non-canonical `hive_id` under quantized 7B inference; adding strict `^H-\d+$` validation on `hive_id` and pending-intent inheritance is planned for early Phase II.
2. **Single-Node JSON Persistence:** `data/state.json` and `data/*.json` use process-local `threading.RLock` and atomic `os.replace`, which is ideal for single-instance Phase I deployment but not multi-worker horizontal scaling.
3. **Simulated External Maintenance Dispatch:** `QUEUE_MAINTENANCE` is intentionally `SIMULATED` in Phase I until integrated with an external work-order/CMMS API.
4. **Live Local GPU Latency:** Local 4-bit `qwen2.5:7b` inference averages `2.60 s/turn` (`p50 = 2.74 s`, `p95 = 2.94 s`) on BITS Prayogshala / Ollama due to two sequential LLM calls (extract + generate); batching or fast-path deterministic rendering for simple queries can cut latency by ~50%.

### 9.2 Phase II Planned Extensions
1. **Field Voice Notes:** Audio upload and speech-to-text transcription mapping hands-free beekeeper memos directly into `LOG_INSPECTION` payloads.
2. **Approved Husbandry Guidance Retrieval (RAG):** Citation-grounded retrieval over curated apiculture IPM handbooks and seasonal varroa SOPs.
3. **Seasonal Colony-Health Analytics:** Longitudinal varroa-load, brood-strength, and treatment-efficacy dashboards across North, South, and East Yards.

---

## 10. Individual Contribution Matrix, AI Disclosure (D5) & Declaration

### 10.1 Individual Contribution Matrix (Report, Commits & Video Must Agree)

| Member | Registration No. | Technical Contribution | Video Timestamp | Demonstrated Component | Repository Evidence |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **Member 1** (KAUSTUBH TRIPATHI) | `2025aa05492` | Dialogue state schema & atomic JSON session manager (`src/dialogue/`) | `00:00–05:57` | `pytest tests/test_dialogue.py` (13/13), `state.json` slot retention | `feat/m1-dialogue` (PR #18 `287ad40`, PR #23 `c790b35` / `0e57507`), `evidence/m1/` |
| **Member 2** (Manish Chhangan Devraj) | `2025ab05241` | NLU preprocessor, OpenAI-compatible `LLMClient`, multi-action extractor & grounded generator (`src/nlu/`) | `05:57–14:53` *(M2 & M3)* | `pytest tests/test_nlu.py` (83/83), JSON repair & status grounding | `feat/m2-nlu` (PR #12 `461a198`, PR #13 `1f1234f`, PR #15 `6042e6c`, PR #24 `e4c6d07` / `8d5a2aa`), `evidence/m2/` |
| **Member 3** (Manish Chhangan Devraj) | `2025ab05241` | Synthetic apiary store (`data/*.json`) & deterministic safety `RulesEngine` (`src/domain/`) | `05:57–14:53` *(M2 & M3)* | `pytest tests/test_domain.py` (19/19), cooldown/honey-super/approval demos | `feat/m3-domain` (PR #21 `ca53819` / `a6b0344` / `6dc61f3`), `evidence/m3/` |
| **Member 4** (MUSKAN SHARMA) | `2025aa05662` | Flask REST API, `ApiaryOrchestrator`, XSS-safe Chat UI & 7×5 evaluation harness (`src/api/`, `tests/`) | `14:53–End` | Live Flask UI flows, `142/142` pytest, Mock & Live 7×5 benchmarks | `feat/m4-api-eval` (PR #19 `38f58e3`, PR #20 `7d336dc`, PR #22 `8cd928a` / `facc390`, PR #25 `2873655` / `f7c83b8`), `evidence/m4/` |

### 10.2 AI-Assistance Disclosure (Academic Integrity)
All AI-assisted coding (staggered Antigravity Planner–Worker–Verifier `/run-workflow` iterations and automated GitHub Actions PR verification via `scripts/agent_team_reviewer.py`) is transparently documented per member — including representative verbatim prompt templates, cumulative `pytest` progression (`72` → `106` → `126` → `139` consolidated, and `142` post-PR #24), Member 3's 4-subtask decomposition, and offline `LLM_MODE=mock` vs. live Ollama / BITS Prayogshala runtime separation — in [`docs/AI_USAGE_LOG.md`](../docs/AI_USAGE_LOG.md). All safety rules, cooldown arithmetic, prompt-injection guards, and status-grounding gates are deterministic Python code manually reviewed, tested, and verified by CI (`verify-member-pr: PASS`) with zero secrets or PII.

### 10.3 Individual Contribution Declaration
*We declare that the identified contributions are accurate, code and evaluation evidence are authentic, AI assistance is disclosed, and every member can explain and reproduce their own work.*

| Member | Registration No. | Owned Source Files / Tasks | Commit IDs / Evidence | Signature / Date |
| :--- | :--- | :--- | :--- | :--- |
| **1 — KAUSTUBH TRIPATHI** | `2025aa05492` | `src/dialogue/{__init__,state_schema,session_manager}.py`, `tests/test_dialogue.py` | `287ad40`, `c790b35`, `evidence/m1/` | `[Signature / Date]` |
| **2 — Manish Chhangan Devraj** | `2025ab05241` | `src/nlu/{__init__,preprocessor,llm_client,extractor,generator}.py`, `tests/test_nlu.py` | `461a198`, `1f1234f`, `6042e6c`, `e4c6d07`, `evidence/m2/` | `[Signature / Date]` |
| **3 — Manish Chhangan Devraj** | `2025ab05241` | `src/domain/{__init__,store,rules_engine}.py`, `data/*.json`, `tests/test_domain.py` | `ca53819`, `evidence/m3/` | `[Signature / Date]` |
| **4 — MUSKAN SHARMA** | `2025aa05662` | `src/api/*`, `tests/test_scenarios.py`, `evidence/m4/` | `38f58e3`, `7d336dc`, `8cd928a`, `2873655`, `evidence/m4/` | `[Signature / Date]` |

---

## 11. Microsoft Stream and GitHub Links

- **GitHub Repository:** `https://github.com/manishdevraj/apiculture-apiary-coordinator-cai`
- **Phase I Release Tag:** `assignment-1`
- **Microsoft Stream Recording (institutional/faculty access enabled):** https://wilpbitspilaniacin0-my.sharepoint.com/:v:/g/personal/2025ab05241_wilp_bits-pilani_ac_in/IQB_8HXDa0H4TL96vicvnx3IAauq67tj86CN3xei839ZhcU?nav=eyJyZWZlcnJhbEluZm8iOnsicmVmZXJyYWxBcHAiOiJTdHJlYW1XZWJBcHAiLCJyZWZlcnJhbFZpZXciOiJTaGFyZURpYWxvZy1MaW5rIiwicmVmZXJyYWxBcHBQbGF0Zm9ybSI6IldlYiIsInJlZmVycmFsTW9kZSI6InZpZXcifX0%3D&e=zwa300 (also saved in [`STREAM_LINK.txt`](../STREAM_LINK.txt))

---

## 12. References

1. BITS Pilani WILP, *Conversational AI (`S1-26_AIMLCZG521`) — Assignment 1 (Phase I) Course Handout & Specification*, 2026.
2. Honey Bee Health Coalition, *Tools for Varroa Management: A Guide to Effective Varroa Sampling & Control*, 8th Edition (basis for synthetic miticide honey-super restrictions, organic acid prerequisites, and re-treatment intervals).
3. Pallets Projects, *Flask 3.1 Documentation*, `https://flask.palletsprojects.com/`.
4. Pydantic, *Pydantic v2 Validation & Settings Documentation*, `https://docs.pydantic.dev/`.
5. Qwen Team, *Qwen2.5 Technical Report (`qwen2.5:7b-instruct-q4_K_M`)*, Alibaba Cloud, 2024.
6. Ollama, *OpenAI-Compatible Local Inference API Documentation*, `https://ollama.com/`.
7. OpenAI, *OpenAI Python SDK (`openai==1.59.3`)*, `https://github.com/openai/openai-python`.
