# Apiculture Apiary Inspection & Colony-Intervention Coordinator

**Course:** `S1-26_AIMLCZG521` (Conversational AI) — Phase I Core Implementation  
**Group ID:** Group 58  
**Repository:** `https://github.com/manishdevraj/apiculture-apiary-coordinator-cai`

## 1. Project Purpose & Scope
A context-aware conversational coordinator for beekeepers and apiary inspectors.

- **Phase I Core Scope:** Track hive identity, inspection observations (queen status, brood pattern, varroa mite count, honey-super status), and treatment intervals; automatically flag **incompatible** or **premature** colony interventions; persist multi-turn dialogue and apiary state in JSON; and explicitly distinguish `SUCCESS`, `SIMULATED`, `FAILED`, and `PENDING_APPROVAL` tool outcomes.
- **Stack:** Python 3.11+, Flask, JSON (`data/state.json`, `data/seed_apiary_hives.json`), Pydantic v2, OpenAI-compatible SDK (`openai`).
- **Phase II Planned Extensions:** Voice notes ingestion, retrieval of approved apiculture husbandry guidance (RAG), and seasonal colony-health analytics.

See [docs/requirements.md](docs/requirements.md) for the full Group 58 functional requirements, intervention safety rules, and evaluation scenarios.

## 2. Quickstart & Reproduction
```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env

# Run automated test suite (5 core scenarios + multi-turn context + negative recovery)
LLM_MOCK_MODE=true pytest -v

# Start Flask backend & web UI
flask --app src.app.api run --port 5000 --debug
```
