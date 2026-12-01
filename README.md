# Traditional Craft Production Order & Quality-Tracking Assistant

**Course:** `S1-26_AIMLCZG521` (Conversational AI) — Phase I Core Implementation  
**Group ID:** Group 58  
**Repository:** `https://github.com/manishdevraj/craft-order-quality-cai`

## 1. Project Purpose & Scope
A context-aware conversational assistant for craft-cluster coordinators and quality inspectors. It tracks craft production orders, stage transitions, raw-material consumption, and mandatory quality checkpoints, blocking premature stage advancement or dispatch release when required steps are incomplete and explicitly distinguishing `SUCCESS`, `SIMULATED`, `FAILED`, and `PENDING_APPROVAL` tool outcomes.

## 2. Quickstart & Reproduction
```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env

# Run automated test suite (5 scenarios + multi-turn context + negative recovery)
LLM_MOCK_MODE=true pytest -v

# Start FastAPI backend & Streamlit UI
uvicorn src.app.api:app --reload --port 8000
streamlit run src/app/streamlit_ui.py --server.port 8501
```
