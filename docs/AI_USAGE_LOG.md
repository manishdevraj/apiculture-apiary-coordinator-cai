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

## 3. Logs for Other Group 58 Members *(To Be Completed on Respective Feature Branches)*

- **Member 1 (`feat/m1-dialogue` — `src/dialogue/`, `tests/test_dialogue.py`):** *[Append staggered workflow prompts, generated files, and verification logs]*
- **Member 3 (`feat/m3-domain` — `src/domain/`, `data/`, `tests/test_domain.py`):** *[Append staggered workflow prompts, generated files, and verification logs]*
- **Member 4 (`feat/m4-api-eval` — `src/api/`, `src/app/`, `tests/test_scenarios.py`):** *[Append staggered workflow prompts, generated files, and verification logs]*
