# Individual Contribution Matrix & Integrity Declaration

**Course:** Conversational AI (`S1-26_AIMLCZG521`) — BITS Pilani WILP  
**Group ID:** Group 58  
**Project:** ApiGuard — Apiculture Apiary Inspection & Colony-Intervention Coordinator  
**Repository:** `https://github.com/manishdevraj/apiculture-apiary-coordinator-cai`

---

## 1. Four-Member Contribution Matrix

| Member | Full Name | Registration No. | Owned Files & Key Functions/Classes | Video Timestamp (`mm:ss–mm:ss`) | Demonstrated Execution & Technical Challenge Resolved | Commit SHAs & PR Evidence |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| **Member 1** | KAUSTUBH TRIPATHI | `2025aa05492` | `src/dialogue/` (`DialogueState`, `TurnRecord` in `state_schema.py`; `DialogueSessionManager` atomic `save_session`/`update_slots` in `session_manager.py`), `tests/test_dialogue.py`, `evidence/m1/` | `00:00–05:57` | Runs `pytest tests/test_dialogue.py` (13/13) & demonstrates multi-turn slot retention in `state.json`. **Challenge:** Preventing `state.json` corruption under concurrent Flask writes and retaining falsy slots (`False`/`0`) — resolved via `threading.RLock`, `NamedTemporaryFile` + `os.fsync` + `os.replace`, and explicit `is not None` merges. | `feat/m1-dialogue` · [PR #18](https://github.com/manishdevraj/apiculture-apiary-coordinator-cai/pull/18) (`287ad40`), [PR #23](https://github.com/manishdevraj/apiculture-apiary-coordinator-cai/pull/23) (`c790b35` / `0e57507`) |
| **Member 2 (Coordinator)** | Manish Chhangan Devraj | `2025ab05241` | `src/nlu/` (`ToolResult` contracts in `__init__.py`; `preprocess_input` in `preprocessor.py`; `LLMClient` in `llm_client.py`; `IntentSlotExtractor`, `_parse_json_with_repair`, `_finalize_result` in `extractor.py`; `ResponseGenerator`, `_verify_grounding` in `generator.py`), `tests/test_nlu.py`, `evidence/m2/` | `05:57–14:53` *(M2 & M3)* | Runs `pytest tests/test_nlu.py` (83/83) & live NLU pipeline demo. **Challenge:** Compact 7B synonym drift (`SPOTTED` vs. `SIGHTED`), generic `"ACID"` acceptance, and fenced JSON — resolved via `_parse_json_with_repair`, deterministic backfill/normalization in `_finalize_result`, and `_verify_grounding` (**100% Tool-Status Grounding**). | `feat/m2-nlu` · [PR #12](https://github.com/manishdevraj/apiculture-apiary-coordinator-cai/pull/12) (`461a198`), [PR #13](https://github.com/manishdevraj/apiculture-apiary-coordinator-cai/pull/13) (`1f1234f`), [PR #15](https://github.com/manishdevraj/apiculture-apiary-coordinator-cai/pull/15) (`6042e6c`), [PR #24](https://github.com/manishdevraj/apiculture-apiary-coordinator-cai/pull/24) (`e4c6d07` / `8d5a2aa`) |
| **Member 3** | Manish Chhangan Devraj | `2025ab05241` | `src/domain/` (`DomainStore`, `from_state_path`, `_write_json_atomic` in `store.py`; `RulesEngine`, `execute`, `_check_treatment_eligibility`, `evaluate_intervention`, `queue_maintenance_ticket` in `rules_engine.py`), `data/{hives,treatments,rules}.json`, `tests/test_domain.py`, `evidence/m3/` | `05:57–14:53` *(M2 & M3)* | Runs `pytest tests/test_domain.py` (19/19) & 4-status `RulesEngine` CLI demo (`SUCCESS`, `FAILED`, `PENDING_APPROVAL`, `SIMULATED`). **Challenge:** Separating synthetic-miticide contamination blocks (`FAILED`) from organic-acid super-removal gates (`PENDING_APPROVAL`) and isolating 35 benchmark runs — resolved via externalized `data/rules.json` and `DomainStore.from_state_path()` temp-dir isolation. | `feat/m3-domain` · [PR #21](https://github.com/manishdevraj/apiculture-apiary-coordinator-cai/pull/21) (`ca53819` / `a6b0344` / `6dc61f3`) |
| **Member 4** | MUSKAN SHARMA | `2025aa05662` | `src/api/` (`create_app` in `app.py`; `routes.py`; `ApiaryOrchestrator` in `orchestrator.py`; `ApiEvaluator` in `evaluator.py`; `templates/index.html`), `tests/test_scenarios.py`, `evidence/m4/` | `14:53–End` | Runs Flask UI (`127.0.0.1:5050`), 4 live demo scenarios, `142/142` pytest, and 7×5 Mock & Live (`35/35`, `p50=2.74s`) benchmarks. **Challenge:** Auto-discovering M3's `RulesEngine` broke unattached-domain fallback tests and rigid `UC-3` phrasing penalized natural live replies — resolved via `_resolve_rules_engine` monkeypatch isolation, `RecordingRulesEngine` wiring, and concept-based `UC-3` assertions. | `feat/m4-api-eval` · [PR #19](https://github.com/manishdevraj/apiculture-apiary-coordinator-cai/pull/19) (`38f58e3`), [PR #20](https://github.com/manishdevraj/apiculture-apiary-coordinator-cai/pull/20) (`7d336dc`), [PR #22](https://github.com/manishdevraj/apiculture-apiary-coordinator-cai/pull/22) (`8cd928a` / `facc390`), [PR #25](https://github.com/manishdevraj/apiculture-apiary-coordinator-cai/pull/25) (`2873655` / `f7c83b8`) |

---

## 2. AI-Usage Disclosure Reference (D5)
All AI-assisted prompts, staggered `/run-workflow` runs, generated files, and human/CI verification records are logged in [docs/AI_USAGE_LOG.md](docs/AI_USAGE_LOG.md) and summarized in Section 10.2 of [report/technical_report.md](report/technical_report.md).

---

## 3. Individual Contribution Declaration
*We declare that the identified contributions are accurate, code and evaluation evidence are authentic, AI assistance is disclosed in `docs/AI_USAGE_LOG.md` and `report/technical_report.md`, and every member can explain and reproduce their own work.*

| Member | Full Name | Registration No. | Owned Source Files / Tasks | Verified Commit IDs / Evidence | Signature / Date |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **Member 1** | KAUSTUBH TRIPATHI | `2025aa05492` | `src/dialogue/{__init__,state_schema,session_manager}.py`, `tests/test_dialogue.py` | `287ad40`, `c790b35`, `0e57507`, `evidence/m1/` | `[Signature / Date]` |
| **Member 2 (Coordinator)** | Manish Chhangan Devraj | `2025ab05241` | `src/nlu/{__init__,preprocessor,llm_client,extractor,generator}.py`, `tests/test_nlu.py` | `461a198`, `1f1234f`, `6042e6c`, `e4c6d07`, `8d5a2aa`, `evidence/m2/` | `[Signature / Date]` |
| **Member 3** | Manish Chhangan Devraj | `2025ab05241` | `src/domain/{__init__,store,rules_engine}.py`, `data/*.json`, `tests/test_domain.py` | `ca53819`, `a6b0344`, `6dc61f3`, `evidence/m3/` | `[Signature / Date]` |
| **Member 4** | MUSKAN SHARMA | `2025aa05662` | `src/api/*`, `tests/test_scenarios.py`, `evidence/m4/` | `38f58e3`, `7d336dc`, `8cd928a`, `facc390`, `2873655`, `f7c83b8`, `evidence/m4/` | `[Signature / Date]` |
