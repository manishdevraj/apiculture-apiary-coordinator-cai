# Phase I Technical Report — ApiGuard (Group 58)

**Course:** Conversational AI (`S1-26_AIMLCZG521`) — BITS Pilani WILP  
**Group ID:** Group 58  
**Project:** ApiGuard — Apiculture Apiary Inspection & Colony-Intervention Coordinator  
**Repository:** `https://github.com/manishdevraj/apiculture-apiary-coordinator-cai`

---

## 1. Executive Summary & System Architecture
*[To be finalized upon full integration of Members 1–4.]*

ApiGuard implements a hybrid conversational pipeline for apiculture apiary inspections and colony interventions (`Input Preprocessor -> LLM Intent/Slot Extractor -> Dialogue State Manager -> Deterministic Apiculture Rules Engine -> Grounded Response Generator`) using Python 3.11+, Flask, JSON persistence, Pydantic v2, and an OpenAI-compatible inference wrapper.

---

## 2. Module Implementation Overview
- **Member 1 (`src/dialogue/`):** Implemented Pydantic v2 `DialogueState` and `TurnRecord` schemas (`src/dialogue/state_schema.py`) with `validate_assignment=True`, strict 4-status `last_tool_execution` validation, and cross-module slot retention (`hive_id`, `apiary_id`, `yard`, `apiary_lead_approved`, inspection/treatment slots), plus thread-safe atomic `DialogueSessionManager` (`src/dialogue/session_manager.py`) reading `STATE_JSON_PATH` from `.env` and preserving sibling `state.json` keys. Verified by 13 unit tests in `tests/test_dialogue.py` (including 20-turn concurrent write test).
- **Member 2 (`src/nlu/`):** Implemented frozen Pydantic v2 contracts (`PreprocessedInput`, `ExtractedAction`, `ExtractionResult`, `ToolResult`, `TelemetryRecord`, `GeneratedResponse`), input preprocessor with alias canonicalization and prompt-injection blocking (`src/nlu/preprocessor.py`), provider-agnostic `LLMClient` with `mock`/`live` telemetry and HTTP 400 `response_format` fallback (`src/nlu/llm_client.py`), multi-action and context-aware `IntentSlotExtractor` with JSON fence/prose repair (`src/nlu/extractor.py`), and status-grounded `ResponseGenerator` with deterministic `_verify_grounding` anti-hallucination fallback (`src/nlu/generator.py`). Verified by 80 unit & scenario/guardrail tests in `tests/test_nlu.py` (PR #12 `461a198`, PR #15 `6042e6c`).
- **Member 3 (`src/domain/`, `data/`):** Implemented 15 synthetic hives across `North Yard`, `South Yard`, and `East Yard` (`data/hives.json`), historical treatment log (`data/treatments.json`), externalized rule table (`data/rules.json`), thread-safe atomic `DomainStore` with `threading.RLock` and temp-file `os.replace` (`src/domain/store.py`), and deterministic `RulesEngine` (`src/domain/rules_engine.py`) enforcing treatment cooldown intervals (21/28/30/42 days), honey-super contamination vs. removal gates, active-window incompatibilities, baseline inspection prerequisites, approval-gated structural interventions, simulated maintenance tickets, and yard eligibility queries. Verified by 19 unit tests in `tests/test_domain.py` (PR #21, `ca53819`).
- **Member 4 (`src/api/`, `tests/`):** Implemented Flask REST API (`src/api/app.py`, `src/api/routes.py`), decoupled multi-action `ApiaryOrchestrator` (`src/api/orchestrator.py`), XSS-safe chat & JSON state dashboard (`src/api/templates/index.html`), 16 end-to-end scenario tests (`tests/test_scenarios.py`), and 7×5 evaluation runner (`src/api/evaluator.py`) wired directly to Member 3's real `src.domain.RulesEngine` and `DomainStore` (PR #19 `38f58e3`, PR #22 `8cd928a`).

---

## 3. Evaluation Results & Evidence
*[Live LLM metrics (`eval_live.*`) to be added after running `LLM_MODE=live python -m src.api.evaluator --repeats 5 --write-transcripts` on Ollama / BITS Prayogshala / Colab T4.]*

- **Full Repository Test Suite (`LLM_MODE=mock pytest -v`):** **139/139 passed** (13 Dialogue + 80 NLU + 19 Domain + 16 API Scenarios + 11 PR Verifier), **0 `ruff` warnings repo-wide**.
- Member 1 Dialogue test evidence logs: `evidence/m1/dialogue_tests.log`, `evidence/m1/git_history_m1.log` (**13/13 dialogue tests passing**).
- Member 2 NLU test evidence logs: `evidence/m2/step1_preprocess.log` through `evidence/m2/step4_full_nlu_suite.log` (**80/80 NLU tests passing**).
- Member 3 Domain test & CLI tool evidence: `evidence/m3/domain_tests.log`, `evidence/m3/domain_tool_demo.log`, `evidence/m3/m3_walkthrough_notes.md`, `evidence/m3/git_history_m3.log` (**19/19 domain tests passing**, 0 `ruff` warnings).
- Member 4 Integrated API, 7×5 Mock Benchmark & UI Screenshots: `evidence/m4/eval_mock.md`, `evidence/m4/eval_mock.json`, `evidence/m4/transcripts/*.md`, `evidence/m4/screenshots/*.png`, `evidence/m4/pytest_full.log` (**35/35 benchmark runs passing against M3 `RulesEngine`**, **100% Task Completion / Rule Accuracy / Multi-Turn Retention / Status Grounding**, **16/16 API scenario tests passing**, 0 `ruff` warnings).

---

## 4. AI-Assistance Disclosure & Academic Integrity (D5)

In accordance with BITS Pilani academic integrity guidelines (Deliverable D5), all AI assistance used during development is transparently disclosed below and detailed prompt-by-prompt in [docs/AI_USAGE_LOG.md](../docs/AI_USAGE_LOG.md).

### 4.1 Scope & Governance of AI Assistance
- **Tooling Used:** Antigravity agentic coding environment (staggered Planner → Worker → Verifier `/run-workflow` runs) and automated GitHub Actions PR verification (`scripts/agent_team_reviewer.py` powered by Google AI Studio `gemini-3.8-flash` / `gemini-3.5-flash-lite` fallback).
- **Strict Boundaries:** All AI-assisted edits were constrained by [.antigravity/rules.md](../.antigravity/rules.md), per-member Git branches (`feat/m1-dialogue`..`feat/m4-api-eval`), and deterministic `MEMBER_OWNERSHIP` allowlist checks enforced in CI.
- **No Substitution for Deterministic Safety Logic:** Chemical compatibility, honey-super restrictions, treatment cooldown intervals, prompt-injection blocking, and post-generation status grounding (`_verify_grounding`) are enforced in deterministic Python code rather than relying on unverified LLM outputs.
- **Zero Secrets or Real PII:** Only synthetic apiary records (`data/seed_apiary_hives.json`) and environment-driven credentials (`.env`, gitignored) were used.

### 4.2 Member 2 (`feat/m2-nlu`) Staggered Workflow Disclosure

Member 2 delivered the complete NLU layer across **four staggered, file-scoped Antigravity `/run-workflow` steps**, committing verified unit tests and evidence logs at each milestone before merging PR #12 (`461a198`):

1. **Step 1 — Frozen Contracts & Preprocessor (`e92be18`):** Generated `src/nlu/__init__.py`, `src/nlu/preprocessor.py`, and initial `tests/test_nlu.py` (29 `test_preprocess_*` tests covering hive ID normalization, apiculture chemical/yard aliases, relative ISO-8601 date conversion, input bounds, and prompt-injection blocking; logged in `evidence/m2/step1_preprocess.log`).
2. **Step 2 — Provider-Agnostic LLM Client (`34a2494`, `8b3802d`):** Generated `src/nlu/llm_client.py`, updated `src/nlu/__init__.py`, and added 7 `test_llm_client_*` tests in `tests/test_nlu.py` (36 cumulative tests verifying `.env` loading, offline `mock` mode, `TelemetryRecord`, `live` HTTP 400 `response_format` fallback, and secret redaction; logged in `evidence/m2/step2_llm_client.log`).
3. **Step 3 — Multi-Action & Context-Aware Extractor (`1511b28`, `ac37410`):** Generated `src/nlu/extractor.py`, updated `src/nlu/__init__.py`, and added 12 `test_extractor_*` tests in `tests/test_nlu.py` (48 cumulative tests verifying UC-1/2/3/5 single intents, UC-4 Turn 2 compound multi-action extraction, `dialogue_state` carryover, NEG-2 ambiguity flagging, `BLOCKED_INPUT` short-circuit, and JSON fence/prose repair setting `telemetry.json_repaired=True`; logged in `evidence/m2/step3_extractor.log`).
4. **Step 4 — Status-Grounded Generator & Anti-Hallucination Gate (`98e1a3f`, `c95c916`):** Generated `src/nlu/generator.py`, updated `src/nlu/__init__.py`, and added 13 `test_generator_*` tests in `tests/test_nlu.py` (61 cumulative NLU tests verifying all 4 explicit `[STATUS: ...]` badges and proving hallucinated false completions are caught and replaced on `FAILED`, `PENDING_APPROVAL`, and `SIMULATED` outcomes; logged in `evidence/m2/step4_full_nlu_suite.log`).

All generated lines were manually inspected for viva readiness and independently verified by GitHub Actions **Group 58 Automated PR Verifier** (PR #12, run `47025969079`, `VERDICT: PASS`, 72/72 pytest tests passing).

### 4.3 Members 1, 3, and 4 Disclosure *(Pending Feature Branch Completion)*
*[Members 1, 3, and 4 will append their respective staggered AI-usage summaries here and in `docs/AI_USAGE_LOG.md` prior to final submission.]*
