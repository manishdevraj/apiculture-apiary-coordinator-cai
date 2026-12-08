# Phase I Technical Report — ApiGuard (Group 58)

**Course:** Conversational AI (`S1-26_AIMLCZG521`) — BITS Pilani WILP  
**Group ID:** Group 58  
**Project:** ApiGuard — Apiculture Apiary Inspection & Colony-Intervention Coordinator  
**Repository:** `https://github.com/manishdevraj/apiculture-apiary-coordinator-cai`

---

## 1. Executive Summary & System Architecture

**ApiGuard** is a hybrid, safety-critical conversational coordinator built for beekeepers and apiary inspectors. Rather than allowing an LLM to guess dates, invent hive IDs, or hallucinate treatment completion, ApiGuard pairs a provider-agnostic OpenAI-compatible NLU/NLG layer with a thread-safe JSON dialogue state manager and a deterministic Python apiculture rules engine.

```mermaid
flowchart LR
    U["User / Chat UI (Flask index.html)"] --> API["M4: Flask API & ApiaryOrchestrator (src/api/)"]
    API --> PRE["M2: Preprocessor & Prompt-Injection Guard (src/nlu/preprocessor.py)"]
    PRE --> EXT["M2: Multi-Action Intent/Slot Extractor (src/nlu/extractor.py)"]
    EXT <--> DLG["M1: DialogueSessionManager (src/dialogue/ -> data/state.json)"]
    API --> DOM["M3: Deterministic RulesEngine & DomainStore (src/domain/ -> data/*.json)"]
    DOM -->|"ToolResult (SUCCESS | SIMULATED | FAILED | PENDING_APPROVAL)"| GEN["M2: Grounded ResponseGenerator & Anti-Hallucination Gate (src/nlu/generator.py)"]
    GEN --> U
```

### Key Architectural Guarantees
1. **Strict 4-Status Tool Envelopes:** Every backend operation returns a frozen Pydantic v2 `ToolResult` with `status ∈ {"SUCCESS", "SIMULATED", "FAILED", "PENDING_APPROVAL"}`.
2. **Deterministic Apiculture Safety Logic:** Treatment cooldown arithmetic (`datetime.date`), honey-super contamination rules, active-treatment chemical conflicts, baseline inspection prerequisites, and apiary-lead approval gates execute strictly in deterministic Python (`src/domain/rules_engine.py`), never inside LLM prompts.
3. **Anti-Hallucination Grounding Gate:** `ResponseGenerator._verify_grounding()` and `ApiaryOrchestrator._is_reply_consistent()` discard and replace any LLM reply that uses false-completion phrasing when `status != "SUCCESS"`.
4. **Provider-Agnostic Inference & Zero Secrets:** All runtime model parameters (`LLM_MODE`, `LLM_BASE_URL`, `LLM_API_KEY`, `LLM_MODEL_ID`, `LLM_TEMPERATURE`) and file paths (`STATE_JSON_PATH`, `HIVES_JSON_PATH`, `TREATMENTS_JSON_PATH`, `RULES_JSON_PATH`) are loaded from `.env` (gitignored).

---

## 2. Module Implementation Overview

| Member | Branch / Merged PRs | Module & Key Deliverables | Verification |
| :--- | :--- | :--- | :--- |
| **Member 1** | `feat/m1-dialogue` (PR #18 `287ad40`, PR #23 `c790b35`) | `src/dialogue/state_schema.py`, `src/dialogue/session_manager.py`, `src/dialogue/__init__.py`: Pydantic v2 `DialogueState` (`validate_assignment=True`, strict 4-status `last_tool_execution` validation, cross-module slot retention including `yard` and `apiary_lead_approved`) and thread-safe atomic `DialogueSessionManager` reading `STATE_JSON_PATH` and preserving sibling `state.json` keys. | 13/13 tests in `tests/test_dialogue.py`; `evidence/m1/dialogue_tests.log` |
| **Member 2** | `feat/m2-nlu` (PR #12 `461a198`, PR #13 `1f1234f`, PR #15 `6042e6c`, PR #24 `e4c6d07`) | `src/nlu/__init__.py`, `preprocessor.py`, `llm_client.py`, `extractor.py`, `generator.py`: Frozen contracts (`ToolResult`, `TelemetryRecord`, etc.), alias/date normalization & prompt-injection guard, provider-agnostic `LLMClient` (`mock`/`live`, HTTP 400 `response_format` fallback, secret redaction), multi-action context-aware extractor with JSON repair and live 7B slot hardening, and grounded generator with anti-hallucination verification. | 83/83 tests in `tests/test_nlu.py`; `evidence/m2/step1..step4.log` |
| **Member 3** | `feat/m3-domain` (PR #21 `ca53819`) | `src/domain/store.py`, `src/domain/rules_engine.py`, `src/domain/__init__.py`, `data/hives.json` (15 synthetic hives across North/South/East Yards), `data/treatments.json`, `data/rules.json`: Thread-safe atomic `DomainStore` (`threading.RLock` + `os.replace`) and deterministic `RulesEngine` enforcing 21/28/30/42-day cooldowns, honey-super contamination (`FAILED`) vs. removal (`PENDING_APPROVAL`), active-window conflicts, baseline checks, approval-gated `REQUEENING`/`COLONY_SPLIT`/`BROOD_DESTRUCTION`, `SIMULATED` maintenance tickets, and yard eligibility. | 19/19 tests in `tests/test_domain.py`; `evidence/m3/domain_tests.log`, `domain_tool_demo.log`, `m3_walkthrough_notes.md` |
| **Member 4** | `feat/m4-api-eval` (PR #19 `38f58e3`, PR #20 `7d336dc`, PR #22 `8cd928a`, PR #25 `2873655`) | `src/api/app.py`, `routes.py`, `orchestrator.py`, `evaluator.py`, `templates/index.html`, `tests/test_scenarios.py`: Flask REST API (`/`, `/health`, `/chat`, `/state/<id>`, `/api/*`), multi-action `ApiaryOrchestrator` wired to M1+M2+M3, XSS-safe Chat & JSON State Inspector UI, 7×5 evaluation runner (`--write-transcripts`), and Playwright UI screenshots. | 16/16 API scenario tests; 35/35 mock & 30/35 live benchmark runs; `evidence/m4/` (eval reports, 7 transcripts, 4 UI screenshots) |

---

## 3. Evaluation Results & Evidence

### 3.1 Automated Test Suite Summary (`LLM_MODE=mock pytest -v`)
- **Total Tests Passing:** **142 / 142 (100%)** across all modules (`13` Dialogue + `83` NLU + `19` Domain + `16` API Scenarios + `11` Automated PR Verifier).
- **Static Analysis (`ruff check src/ tests/ scripts/`):** **0 errors / 0 warnings** repo-wide.

### 3.2 End-to-End 7×5 Evaluation Benchmark (`eval_mock.md` & `eval_live.md`)
Executed via `python -m src.api.evaluator --repeats 5 --output-dir evidence/m4` against **Member 3's real `src.domain.RulesEngine`** and **Member 1's `DialogueSessionManager`** over freshly isolated JSON datasets per run (7 scenarios × 5 repeats = **35 scenario runs**, **45 evaluated turns**). Live mode ran on **Google Colab (Tesla T4 GPU)** via Ollama (`http://localhost:11434/v1`) serving **`qwen2.5:7b-instruct-q4_K_M`** (`Q4_K_M`, `temperature=0.1`, Python 3.13.16):

| Metric | Mock Mode (`eval_mock.md`) | Live Mode (`qwen2.5:7b-instruct-q4_K_M`) | Calculation Method |
| :--- | ---: | ---: | :--- |
| **Task Completion Rate** | **100.0%** (35 / 35) | **85.71%** (30 / 35) | `completed_scenario_runs / total_scenario_runs * 100` |
| **Rule/Constraint Accuracy** | **100.0%** (45 / 45) | **100.0%** (45 / 45) | `turns_with_expected_rule_verdict_and_code / total_evaluated_turns * 100` |
| **Multi-Turn Retention Rate** | **100.0%** (5 / 5) | **100.0%** (5 / 5) | `retained_followup_slot_checks / total_multiturn_retention_checks * 100` |
| **Tool-Status Grounding Accuracy** | **100.0%** (40 / 40) | **100.0%** (40 / 40) | `turns_matching_tool_status_tag_without_false_completion / total_tool_turns * 100` |
| **Response Latency (`p50` / `p95` / `max`)** | **11.62 ms / 21.39 ms** | **5,667.41 ms / 8,303.77 ms / 8,751.98 ms** | Wall-clock Flask `/chat` + M1 + M2 + M3 round-trip (45 turns; live mean `5,583.91 ms`, min `2,705.42 ms`) |

**Live Per-Scenario Breakdown (`qwen2.5:7b-instruct-q4_K_M`, 35 runs):** `UC-1` **5/5**, `UC-2` **5/5**, `UC-3` **5/5**, `UC-4` **1/5**, `UC-5` **5/5**, `NEG-1` **5/5**, `NEG-2` **4/5**.

**Live-Mode Error Analysis:** Across all 35 live runs, deterministic rule enforcement (45/45), multi-turn slot retention (5/5), and tool-status grounding (40/40) remained 100%, with zero safety violations or false completions. The 5 task-completion misses stemmed solely from compact-7B extraction variance: in 4/5 `UC-4` runs, the model emitted a redundant leading `QUERY_HIVE_STATUS` action ahead of `QUEUE_MAINTENANCE` (though the simulated maintenance ticket still executed with `H-305` retained), and in 1/5 `NEG-2` runs, the model placed the descriptive phrase `"WEAK HIVE"` into `hive_id` while still properly triggering clarification on unspecified `"acid"`.

### 3.3 Visual & Transcript Evidence
- **Live Flask Web UI Screenshots (`evidence/m4/screenshots/`):**
  - `01_health_and_uc1_success.png` — Live `/health` counts (`Apiaries: 3, Hives: 15, Inspections: 15, Treatments: 7`) + `UC-1` `SUCCESS` badge & evidence.
  - `02_uc2_cooldown_failed_and_uc3_pending.png` — `UC-2` `FAILED` (`COOLDOWN_ACTIVE`) + `UC-3` `PENDING_APPROVAL` (`HONEY_SUPER_REMOVAL_REQUIRED`).
  - `03_uc4_multiturn_simulated_and_state.png` — `UC-4` multi-turn `H-305` carryover (`SUCCESS` → `SIMULATED`) + expanded live JSON `Dialogue State (Debug)` inspector.
  - `04_neg2_clarification_recovery.png` — `NEG-2` `CLARIFICATION_REQUIRED` → follow-up `SUCCESS` recovery.
- **Scenario Transcripts (`evidence/m4/transcripts/`):** 7 full Markdown transcripts (`UC-1`..`UC-5`, `NEG-1`, `NEG-2`) generated directly from M3 `RulesEngine` benchmark runs.

---

## 4. AI-Assistance Disclosure & Academic Integrity (D5)

In accordance with BITS Pilani academic integrity guidelines (Deliverable D5), all AI assistance used during development is transparently disclosed below and detailed prompt-by-prompt in [docs/AI_USAGE_LOG.md](../docs/AI_USAGE_LOG.md).

### 4.1 Scope & Governance of AI Assistance
- **Tooling Used:** Antigravity agentic coding environment (staggered Planner → Worker → Verifier `/run-workflow` runs) and automated GitHub Actions PR verification (`scripts/agent_team_reviewer.py` powered by Google AI Studio `gemini-3.8-flash` / `gemini-3.5-flash-lite` fallback, enforced via branch protection on `main`).
- **Strict Ownership Boundaries:** Every PR was restricted to the assigned member's `MEMBER_OWNERSHIP` allowlist plus shared D5 documentation paths (`CONTRIBUTIONS.md`, `docs/AI_USAGE_LOG.md`, `report/`), verified deterministically in CI.
- **No Substitution for Deterministic Safety Logic:** Chemical compatibility, honey-super restrictions, treatment cooldown intervals, prompt-injection blocking, and post-generation status grounding are enforced exclusively in deterministic Python code.
- **Zero Secrets or Real PII:** Only synthetic apiary records (`data/hives.json`, `data/treatments.json`, `data/rules.json`, `data/seed_apiary_hives.json`) and gitignored `.env` configuration were used.

### 4.2 Per-Member AI-Assistance Summary
- **Member 1 (`feat/m1-dialogue` — PR #18, PR #23):** Built `DialogueState`, `TurnRecord`, and `DialogueSessionManager`, then hardened `validate_assignment=True`, `STATE_JSON_PATH`, thread-safe atomic writes, cross-module slot alignment, and 13 unit tests (`evidence/m1/dialogue_tests.log`).
- **Member 2 (`feat/m2-nlu` — PR #12, PR #13, PR #15):** Delivered the 4-stage NLU pipeline (`preprocessor.py`, `llm_client.py`, `extractor.py`, `generator.py`) and 80 unit/scenario/guardrail tests across staggered `/run-workflow` iterations (`evidence/m2/step1..step4.log`).
- **Member 3 (`feat/m3-domain` — PR #21):** Delivered 15 synthetic hives, treatment history, externalized rules (`data/*.json`), thread-safe `DomainStore`, deterministic `RulesEngine`, 19 unit tests, CLI verification demo, and walkthrough notes (`evidence/m3/`).
- **Member 4 (`feat/m4-api-eval` — PR #19, PR #20, PR #22):** Delivered the Flask API, `ApiaryOrchestrator`, XSS-safe Chat UI, 16 end-to-end scenario tests, 7×5 evaluation runner wired to M3's real `RulesEngine`, 7 transcripts, and 4 Playwright UI screenshots (`evidence/m4/`).

All generated code was manually audited for viva readiness and independently verified by the GitHub Actions **Group 58 Automated PR Verifier** (`verify-member-pr`: `PASS` on every merged member PR).

---

## 5. Phase II Planned Extensions (Roadmap)
1. **Voice Notes Ingestion:** Speech-to-text field memo pipeline mapping hands-free beekeeper audio notes into structured `LOG_INSPECTION` observations.
2. **Approved Husbandry Guidance Retrieval (RAG):** Citation-grounded retrieval over curated apiculture IPM handbooks and seasonal varroa management SOPs.
3. **Seasonal Colony-Health Analytics:** Longitudinal varroa-load and brood-strength dashboards across North, South, and East Yards.
