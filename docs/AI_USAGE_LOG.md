# AI-Assistance Disclosure & Workflow Audit Log (D5 & Academic Integrity)

**Course:** Conversational AI (`S1-26_AIMLCZG521`) — BITS Pilani WILP  
**Group ID:** Group 58  
**Project:** ApiGuard — Apiculture Apiary Inspection & Colony-Intervention Coordinator  
**Repository:** `https://github.com/manishdevraj/apiculture-apiary-coordinator-cai`

---

## 1. AI Tooling & Runtime Separation Policy

To uphold BITS Pilani academic integrity and D5 transparency requirements, AI assistance was strictly governed by [.antigravity/rules.md](../.antigravity/rules.md) and [AGENTS.md](../AGENTS.md):

- **Development Assistant:** Antigravity IDE / Cloud Agent executing staggered, file-scoped Planner → Worker → Verifier (`/run-workflow`) iterations on dedicated per-member feature branches (`feat/m1-dialogue`, `feat/m2-nlu`, `feat/m3-domain`, `feat/m4-api-eval`).
- **Automated QA PR Reviewer (Dev/CI Only):** Google AI Studio `google-genai` Planner–Worker–Verifier CI audit ([scripts/agent_team_reviewer.py](../scripts/agent_team_reviewer.py), [.github/workflows/ai-studio-pr-reviewer.yml](../.github/workflows/ai-studio-pr-reviewer.yml)) using `VERIFIER_MODEL=gemini-3.8-flash` (with `VERIFIER_FALLBACK_MODEL=gemini-3.5-flash-lite`), authenticated separately via GitHub Actions secret `GEMINI_API_KEY_FOR_CONV_AI_REVIEW`.
- **Application Runtime Separation:** The ApiGuard application runtime (`src/nlu/llm_client.py`) does **not** depend on `GEMINI_API_KEY`; it uses provider-agnostic OpenAI-compatible configuration (`LLM_MODE=mock` for deterministic offline/CI tests, `LLM_MODE=live` for Ollama / BITS Prayogshala `qwen2.5:7b-instruct-q4_K_M`).
- **Human Ownership & Viva Verification:** Every generated file was reviewed line by line, verified with deterministic `pytest -v` unit tests and `ruff check`, audited for secret/PII hygiene and module ownership boundaries, and backed by committed step logs under `evidence/`.

---

## 2. Member 2 (`feat/m2-nlu`) — Staggered Antigravity `/run-workflow` Log

**Merged PR:** PR #12 (`461a198`, CI run `47025969079` — `VERDICT: PASS`, 72/72 pytest tests passed, 0 ownership violations)  
**Owned & Generated Files:** `src/nlu/__init__.py`, `src/nlu/preprocessor.py`, `src/nlu/llm_client.py`, `src/nlu/extractor.py`, `src/nlu/generator.py`, `tests/test_nlu.py`  
**Evidence Logs:** `evidence/m2/step1_preprocess.log`, `evidence/m2/step2_llm_client.log`, `evidence/m2/step3_extractor.log`, `evidence/m2/step4_full_nlu_suite.log`, `evidence/m2/git_history_m2.log`

| Step | Date (UTC) | Prompt / Workflow Summary | Scoped Files Created or Modified | Verification & Commit Evidence |
| :--- | :--- | :--- | :--- | :--- |
| **Step 1** | 2026-12-02 | Member 2 Step 1 scoped prompt: define frozen Pydantic v2 contracts (`PreprocessedInput`, `ExtractedAction`, `ExtractionResult`, `ToolResult`, `TelemetryRecord`, `GeneratedResponse`) and implement `preprocess_input` with hive ID normalization (`hive 104`/`h104`/`H 104` → `H-104`), apiculture chemical/yard alias canonicalization (`OA`/`MAQS`/`apiguard`, `NY`/`SY`/`EY`), relative date resolution (`today`/`yesterday`), empty/oversized (>1000 chars) rejection, and direct prompt-injection blocking. | `src/nlu/__init__.py`, `src/nlu/preprocessor.py`, `tests/test_nlu.py` | `LLM_MODE=mock pytest -v tests/test_nlu.py` (**29 passed**); `ruff check` passed; commits `d8f22e8`, `e92be18`; log: `evidence/m2/step1_preprocess.log` |
| **Step 2** | 2026-12-02 | `/run-workflow` Planner–Worker–Verifier (Stage: Step 2 — Provider-Agnostic LLM Client with Telemetry): implement `LLMClient` reading `LLM_MODE`, `LLM_BASE_URL`, `LLM_API_KEY`, `LLM_MODEL_ID`, `LLM_TEMPERATURE` from `.env`, returning `(text, TelemetryRecord)` with zero-network deterministic `mock` mode and OpenAI-compatible `live` mode featuring automatic HTTP 400 `response_format` fallback retry and secret redaction. | `src/nlu/llm_client.py`, `src/nlu/__init__.py`, `tests/test_nlu.py` | `LLM_MODE=mock pytest -v tests/test_nlu.py` (**36 passed**: 29 Step 1 + 7 Step 2); `ruff check` passed; commits `34a2494`, `8b3802d`; log: `evidence/m2/step2_llm_client.log` |
| **Step 3** | 2026-12-02 | `/run-workflow` Planner–Worker–Verifier (Stage: Step 3 — Multi-Action & Context-Aware Intent/Slot Extractor): implement `IntentSlotExtractor.extract(preprocessed, dialogue_state)` with `BLOCKED_INPUT` short-circuit (no LLM call), single- and compound multi-action extraction (UC-4 Turn 2 `LOG_INSPECTION` + `QUEUE_MAINTENANCE`), `dialogue_state` carryover (`active_hive_id`, `active_yard`), NEG-2 ambiguity/missing-slot detection, and `_parse_json_with_repair` setting `telemetry.json_repaired=True`. | `src/nlu/extractor.py`, `src/nlu/__init__.py`, `tests/test_nlu.py` | `LLM_MODE=mock pytest -v tests/test_nlu.py` (**48 passed**: +12 Step 3); 1 Verifier lint retry (`SIM114`/`SIM102`) resolved; commits `1511b28`, `ac37410`; log: `evidence/m2/step3_extractor.log` |
| **Step 4** | 2026-12-02 | `/run-workflow` Planner–Worker–Verifier (Stage: Step 4 — Status-Grounded Response Generator & Anti-Hallucination Gate): implement `ResponseGenerator.generate(tool_result, user_context)` enforcing strict 4-status badges (`[STATUS: SUCCESS \| SIMULATED \| FAILED \| PENDING_APPROVAL]`), deterministic `_verify_grounding` anti-hallucination verification rejecting false-completion phrases when `status != "SUCCESS"`, and grounded fallback rendering with `ToolResult.message` and prioritized `evidence`. | `src/nlu/generator.py`, `src/nlu/__init__.py`, `tests/test_nlu.py` | `LLM_MODE=mock pytest -v tests/test_nlu.py` (**61 passed**: +13 Step 4; **72 passed** repo-wide); `ruff check` passed; commits `98e1a3f`, `c95c916`; PR #12 merged (`461a198`); log: `evidence/m2/step4_full_nlu_suite.log` |

### Human Review & Modifications Performed by Member 2
- Verified every frozen contract field name and type in `src/nlu/__init__.py` against cross-module integration needs (`dialogue`, `domain`, `api`).
- Audited regex boundaries in `src/nlu/preprocessor.py` so non-hive tokens (`24h`, `pH 4`) and normal English words (`honey`, `they`) are never misclassified as hive IDs or yards.
- Verified zero external network access in `LLM_MODE=mock` by monkeypatching `openai.OpenAI` to raise if invoked.
- Verified live CI audit on PR #12 (`run 47025969079`) confirmed `VERDICT: PASS` with zero ownership violations and zero rubric issues.

---

## 3. Member 4 (`feat/m4-api-eval`) — Staggered Antigravity `/run-workflow` Log

**Branch / PRs:** `feat/m4-api-eval` (PR #19 `38f58e3`, PR #20 `7d336dc`, plus post-M3 integration update)  
**Owned & Generated Files:** `src/api/__init__.py`, `src/api/app.py`, `src/api/orchestrator.py`, `src/api/routes.py`, `src/api/evaluator.py`, `src/api/main.py`, `src/api/templates/index.html`, `tests/test_scenarios.py`, `.env.example`, `requirements.txt`, `evidence/m4/`  
**Evidence Logs, Transcripts & Screenshots:** `evidence/m4/step1_flask_setup.log` – `evidence/m4/step8_pwv_final_verification.log`, `evidence/m4/eval_mock.json`, `evidence/m4/eval_mock.md`, `evidence/m4/eval_mock_run.log`, `evidence/m4/pytest_full.log`, `evidence/m4/transcripts/`, `evidence/m4/screenshots/`  
**Evaluation Scope & Limitations:** End-to-end tests and the 7×5 benchmark now execute against **Member 3's real `src.domain.RulesEngine`** over isolated temporary JSON datasets (`35/35` runs passed, `100%` across all 4 accuracy metrics under `LLM_MODE=mock`); `eval_live.{json,md}` is ready to execute on Ollama / BITS Prayogshala / Google Colab T4 via `LLM_MODE=live python -m src.api.evaluator --repeats 5 --write-transcripts`.

| Step | Date (UTC) | Prompt / Workflow Summary | Scoped Files Created or Modified | Verification & Commit Evidence |
| :--- | :--- | :--- | :--- | :--- |
| **Step 1** | 2026-12-05 | Scaffold `src/api` package (`__init__.py`, `app.py`, `main.py`, `templates/index.html`), set `FLASK_APP=src.api.app:app` in `.env.example`, and pin `google-genai==1.49.0` in `requirements.txt` alongside `pydantic==2.10.4` so the `.venv` reproduces cleanly. | `src/api/__init__.py`, `src/api/app.py`, `src/api/main.py`, `.env.example`, `requirements.txt` | `py_compile` passed; `.venv/bin/pip check` passed (`No broken requirements found.`); PR #19 (`38f58e3`); log: `evidence/m4/step1_flask_setup.log` |
| **Step 2** | 2026-12-05 | Implement `GET /`, `GET /health` (`ApiaryOrchestrator.health_status` reading live env/dataset counts without exposing API keys), `POST /chat` with strict `400`/`415` JSON and non-empty string validation, read-only `GET /state/<session_id>` (`404` on miss), and `api_bp` endpoints (`/api`, `/api/chat`, `/api/sessions/<id>`, `/api/hives`, `/api/evaluate`) with uniform error envelopes. | `src/api/app.py`, `src/api/routes.py`, `src/api/orchestrator.py` | `pytest -v tests/test_scenarios.py -k "api_validation or health_and_api_routes"` (**2 passed**); `test_client()` verified `400`/`415`/`404`/`200`; log: `evidence/m4/step2_api_validation.log` |
| **Step 3** | 2026-12-06 | Merge `origin/main` (`287ad40`), unify `/chat`, `/api/chat`, and `ApiEvaluator` onto `ApiaryOrchestrator.handle_turn()` + `run_chat_pipeline()`, wire `create_app(..., dialogue_manager, rules_engine)` overrides into `orchestrator`, add ordered multi-action execution (`action_results`, `_highest_precedence_status`), and add `_resolve_independent_multi_hive_actions()` for independent multi-hive clauses. | `src/api/orchestrator.py`, `src/api/app.py`, `src/api/routes.py` | `pytest -v tests/test_scenarios.py -k "multi_action or independent_multi_hive or domain_failures"` (**3 passed**); log: `evidence/m4/step3_orchestration_multi_action.log` |
| **Step 4** | 2026-12-06 | Replace the temporary dialogue adapter with M1's `DialogueSessionManager`, preserve all `missing_slots` after `request_hive_clarification()`, allow partial `LOG_INSPECTION` observations (`format_partial_inspection_clarification`), support yard-level `QUERY_ELIGIBILITY`, and enforce `ToolResult` status grounding (`_coerce_tool_result`, `_enforce_dry_run_status`, `_build_execution_slots`, `_is_reply_consistent`). | `src/api/orchestrator.py`, `src/api/app.py` | `pytest -v tests/test_scenarios.py -k "uc4 or neg1 or neg2 or dry_run or blocked"` (**6 passed**); log: `evidence/m4/step4_dialogue_status_grounding.log` |
| **Step 5** | 2026-12-06 | Build `src/api/templates/index.html` using `fetch("/chat")` and `fetch("/state/<session_id>")`, clickable `Server Online` collapsible `/health` panel (System Overview + CSS grid Dataset Counts), API-driven status badges (`SUCCESS`, `SIMULATED`, `FAILED`, `PENDING_APPROVAL`, `CLARIFICATION_REQUIRED`), per-reply `latency_ms`, `New Conversation`, multi-action cards, collapsible `Evidence` sections, and JSON/HTTP error guards. | `src/api/templates/index.html` | `test_client()` HTML/health checks passed; live browser E2E verified; log: `evidence/m4/step5_chat_ui.log` |
| **Step 6** | 2026-12-06 | Implement `tests/test_scenarios.py` using Flask `test_client()` and isolated `tmp_path` copies of `seed_apiary_hives.json` / `state.json`, covering API validation, `UC-1..UC-5`, `NEG-1`, `NEG-2` + follow-up, multi-action aggregation, `dry_run=True` non-persistence, blocked/prompt-injection `400`s, `/health` & `/api/*` routes, domain failures, and independent multi-hive actions. | `tests/test_scenarios.py` | `LLM_MODE=mock pytest -v tests/test_scenarios.py` (**15 passed**); log: `evidence/m4/step6_scenario_tests.log` |
| **Step 7** | 2026-12-06 | Implement 7×5 scenario benchmark in `src/api/evaluator.py`, resetting isolated data per run, computing Task Completion, Rule/Constraint Accuracy, Multi-Turn Retention, Tool-Status Grounding, and `p50`/`p95` latency, and saving `eval_mock.{json,md}` plus 7 transcripts under `evidence/m4/transcripts/`. | `src/api/evaluator.py`, `evidence/m4/eval_mock.json`, `evidence/m4/eval_mock.md`, `evidence/m4/transcripts/` | `LLM_MODE=mock python -m src.api.evaluator` (**35/35 runs passed**); log: `evidence/m4/step7_benchmark_eval.log` |
| **Step 8** | 2026-12-06 | Execute `/run-workflow` Planner–Worker–Verifier reviews (with 2-retry loop) and final read-only audit checking assignment rules, status grounding, metric numerators/denominators, dependency reproducibility, and ownership boundaries. | `evidence/m4/pytest_full.log`, `evidence/m4/eval_mock_run.log`, `evidence/m4/step8_pwv_final_verification.log`, `evidence/m4/git_history_m4.log` | Full `pytest -v` (**106 passed**); PR #19 merged (`38f58e3`). |
| **Step 9 (Post-M3 Integration)** | 2026-12-07 | Wire `src/api/evaluator.py`, `src/api/orchestrator.py` (`/health` live counts), and `tests/test_scenarios.py` to Member 3's real `src.domain.RulesEngine` & `DomainStore`; add FR-3 end-to-end Flask tests (synthetic miticide `FAILED` + approval-gated `REQUEENING`); harden `FLASK_HOST` default to `127.0.0.1`; resolve all 9 `ruff` warnings; regenerate 7×5 benchmark, 7 transcripts, and capture live UI screenshots via Playwright. | `src/api/__init__.py`, `src/api/app.py`, `src/api/routes.py`, `src/api/orchestrator.py`, `src/api/evaluator.py`, `tests/test_scenarios.py`, `evidence/m4/eval_mock.*`, `evidence/m4/transcripts/*`, `evidence/m4/screenshots/*`, `evidence/m4/pytest_full.log` | Full `LLM_MODE=mock pytest -v` (**126 passed**: 19 domain + 80 NLU + 11 PR reviewer + 16 API scenarios); `ruff check src/api/ tests/test_scenarios.py` (**0 errors**); 7×5 benchmark **35/35 passed** against M3 `RulesEngine`. |

### Human Review & Modifications Performed by Member 4
- Resolved the Python 3.14 `pydantic-core==2.27.2` build failure by switching `.venv` to Python 3.12 and pinning `google-genai==1.49.0` (compatible with `pydantic==2.10.4`).
- Diagnosed macOS ControlCenter AirPlay Receiver port `5000` conflict and verified the live chat UI end-to-end on `http://127.0.0.1:5050/` with zero console or network errors.
- Audited M1/M2/M3 integration boundaries without editing other members' code: normalized `maintenance_action` → `intervention_type` and uppercase chemical/enum values in `orchestrator.py`, swapped `ScenarioRulesEngine` to M3's real `RulesEngine` (`RecordingRulesEngine`) across `evaluator.py` and `tests/test_scenarios.py`, connected `/health` dataset counts to M3's `DomainStore`, and captured live headless-Chrome screenshots of all status badges.

---

## 4. Member 3 (`feat/m3-domain`) — Staggered Antigravity `/run-workflow` Log

**Branch / PR:** `feat/m3-domain` (PR #21, commit `a6b0344`)  
**Owned & Generated Files:** `src/domain/__init__.py`, `src/domain/store.py`, `src/domain/rules_engine.py`, `data/hives.json`, `data/treatments.json`, `data/rules.json`, `tests/test_domain.py`  
**Evidence Logs & Notes:** `evidence/m3/domain_tests.log`, `evidence/m3/domain_tool_demo.log`, `evidence/m3/m3_walkthrough_notes.md`, `evidence/m3/git_history_m3.log`

| Step | Date (UTC) | Prompt / Workflow Summary | Scoped Files Created or Modified | Verification & Commit Evidence |
| :--- | :--- | :--- | :--- | :--- |
| **Step 1 (Full M3 Domain Module)** | 2026-12-07 | `/run-workflow` Planner–Worker–Verifier (Target: M3 `feat/m3-domain`): create 15 synthetic hives (`data/hives.json`), historical treatments (`data/treatments.json`), deterministic rules (`data/rules.json`), thread-safe atomic `DomainStore` (`src/domain/store.py`), deterministic `RulesEngine` (`src/domain/rules_engine.py`) returning strict `ToolResult` envelopes and implementing `DomainExecutorProtocol`, exports (`src/domain/__init__.py`), and unit tests (`tests/test_domain.py`). | `data/hives.json`, `data/treatments.json`, `data/rules.json`, `src/domain/store.py`, `src/domain/rules_engine.py`, `src/domain/__init__.py`, `tests/test_domain.py`, `evidence/m3/*` | `LLM_MODE=mock pytest -v tests/test_domain.py` (**19 passed**, 0 `ruff` errors); 20-worker concurrent write test passed; CLI demo captured in `evidence/m3/domain_tool_demo.log`; commit `a6b0344`, PR #21. |

### Human Review & Modifications Performed by Member 3
- Caught and resolved cross-module integration interaction with Member 4's `src/api/app.py` auto-discovery (`RulesEngine(state_path=...)`) by adding `DomainStore.from_state_path()` so isolated test directories never mutate tracked `data/*.json` files.
- Verified that `queue_maintenance_ticket()` cannot bypass `approval_gated_interventions` (`REQUEENING`, `COLONY_SPLIT`, `BROOD_DESTRUCTION`) and that every chemical cooldown and active-window incompatibility check uses pure Python `datetime.date` arithmetic.
- Identified M4's pre-M3 unattached-domain test assumption (`tests/test_scenarios.py`) and kept M3 strictly within ownership boundaries while opening companion M4 isolation PR #20.

---

## 5. Member 1 (`feat/m1-dialogue`) — Dialogue State Schema, Hardening & Test Suite Log

**Branch / PRs:** `feat/m1-dialogue` (initial implementation merged in PR #18 `287ad40`; hardening & test suite follow-up PR)  
**Owned & Generated Files:** `src/dialogue/__init__.py`, `src/dialogue/state_schema.py`, `src/dialogue/session_manager.py`, `tests/test_dialogue.py`  
**Evidence Logs:** `evidence/m1/dialogue_tests.log`, `evidence/m1/git_history_m1.log`

| Step | Date (UTC) | Prompt / Workflow Summary | Scoped Files Created or Modified | Verification & Commit Evidence |
| :--- | :--- | :--- | :--- | :--- |
| **Step 1 (Initial Implementation)** | 2026-12-05 | Implement `DialogueState`, `TurnRecord`, and `DialogueSessionManager` (`get_or_create_session`, `save_session`, `record_turn`, `update_slots`, `switch_context`, `request_hive_clarification`, `set_last_tool_execution`) preserving non-`sessions` keys in `data/state.json`. | `src/dialogue/__init__.py`, `src/dialogue/state_schema.py`, `src/dialogue/session_manager.py` | Merged in PR #18 (`287ad40`); `verify-member-pr` `PASS`. |
| **Step 2 (Hardening, Thread Safety & Unit Tests)** | 2026-12-07 | Enable `validate_assignment=True` and strict 4-status validation on `DialogueState.last_tool_execution`; align cross-module slots (`yard`, `active_yard`, `apiary_lead_approved`, `brood_frames`, `notes`); read `STATE_JSON_PATH` from `.env`; add `threading.RLock`, atomic `NamedTemporaryFile` + `os.fsync` + `os.replace`, read-only `get_session()`, and `delete_session()`; fix all `ruff` warnings and add 13 unit tests in `tests/test_dialogue.py`. | `src/dialogue/__init__.py`, `src/dialogue/state_schema.py`, `src/dialogue/session_manager.py`, `tests/test_dialogue.py`, `evidence/m1/*` | `LLM_MODE=mock pytest -v tests/test_dialogue.py` (**13 passed**); full repo suite **139 passed**; `ruff check src/ tests/ scripts/` (**0 errors**); log: `evidence/m1/dialogue_tests.log`. |

### Human Review & Modifications Performed by Member 1
- Verified `validate_assignment=True` prevents invalid `missing_slots` or non-standard `last_tool_execution.status` values from corrupting `data/state.json`.
- Verified `DialogueSessionManager` preserves sibling `apiaries`/`hives` keys in shared JSON state files and survives 20 concurrent turn writes across 8 threads with zero lost updates.


