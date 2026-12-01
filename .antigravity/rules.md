# Group 58 Project Rules (S1-26_AIMLCZG521 - ApiGuard)

## Core Stack & Architecture
- Language & Framework: Python 3.11+, Flask, JSON file persistence (`data/*.json`), `pytest`.
- Domain: Apiculture Apiary Inspection & Colony-Intervention Coordinator (Group 58).
- Architecture: Hybrid pipeline -> Input Preprocessor -> LLM Intent/Slot Extractor -> Dialogue State Manager -> Deterministic Apiculture Rules Engine -> Grounded Response Generator.

## Non-Negotiable Engineering Constraints
1. **Explicit Tool Execution Statuses**: Every backend/domain operation must return a structured `ToolResult` whose `status` field is strictly one of: `SUCCESS`, `SIMULATED`, `FAILED`, or `PENDING_APPROVAL`. Never report `SUCCESS` if an action was blocked or only simulated.
2. **Deterministic Rule Enforcement**: Never rely on LLM reasoning alone for date arithmetic or chemical compatibility. All treatment cooldown checks and honey-super restrictions must run in deterministic Python code (`src/domain/rules_engine.py`).
3. **Provider-Agnostic LLM Client**: All model calls must read `LLM_BASE_URL`, `LLM_API_KEY`, `LLM_MODEL_ID`, `LLM_TEMPERATURE`, and `LLM_MODE` (`live` or `mock`) from environment variables.
4. **Module Ownership Boundaries**: Only modify files explicitly assigned to the current member's module. Do not rewrite another member's module without explicit coordination.
5. **Security & Privacy**: Never hardcode API keys, tokens, or real personal data. Use synthetic apiary records only.
