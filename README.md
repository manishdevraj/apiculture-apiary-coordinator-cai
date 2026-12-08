# Apiculture Apiary Inspection & Colony-Intervention Coordinator

**Course:** `S1-26_AIMLCZG521` (Conversational AI) — Phase I Core Implementation  
**Group ID:** Group 58  
**Repository:** `https://github.com/manishdevraj/apiculture-apiary-coordinator-cai`

## 1. Project Purpose & Scope
A context-aware conversational coordinator for beekeepers and apiary inspectors.

- **Phase I Core Scope:** Track hive identity, inspection observations (queen status, brood pattern, varroa mite count, honey-super status), and treatment intervals; automatically flag **incompatible** or **premature** colony interventions; persist multi-turn dialogue and apiary state in JSON; and explicitly distinguish `SUCCESS`, `SIMULATED`, `FAILED`, and `PENDING_APPROVAL` tool outcomes.
- **Stack:** Python 3.11+, Flask (`src/api/`), thread-safe JSON persistence (`data/state.json`, `data/hives.json`, `data/treatments.json`, `data/rules.json`), Pydantic v2, OpenAI-compatible SDK (`openai`), `pytest`.
- **Phase II Planned Extensions:** Voice notes ingestion, retrieval of approved apiculture husbandry guidance (RAG), and seasonal colony-health analytics.

See [docs/requirements.md](docs/requirements.md) for the full Group 58 functional requirements, intervention safety rules, and evaluation scenarios.

## 2. Quickstart & Reproduction
```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env

# Run full automated test suite (139 tests across M1 Dialogue, M2 NLU, M3 Domain, M4 API/Scenarios, and CI Verifier)
LLM_MODE=mock pytest -v

# Run reproducible 7x5 scenario evaluation benchmark (mock mode, writes evidence/m4/eval_mock.{json,md})
LLM_MODE=mock python -m src.api.evaluator --repeats 5 --output-dir evidence/m4 --write-transcripts

# Run live LLM benchmark against Ollama / BITS Prayogshala / Colab T4 (writes evidence/m4/eval_live.{json,md})
LLM_MODE=live LLM_BASE_URL=http://127.0.0.1:11434/v1 LLM_API_KEY=ollama \
  LLM_MODEL_ID=qwen2.5:7b-instruct-q4_K_M \
  python -m src.api.evaluator --repeats 5 --output-dir evidence/m4

# Start Flask backend & interactive Chat/State Dashboard UI
flask --app src.api.app:app run --host 127.0.0.1 --port 5050
```

## 3. Contributing & Pre-PR Checklist (Manual or AI-Assisted)

Team members do **not** need to use the `/run-workflow` Planner–Worker–Verifier prompt (or `scripts/agent_team_reviewer.py --mode build`) to make changes or raise a PR. Manual edits on a member branch work identically.

Every PR into `main` is automatically gated by the required GitHub Actions check **`verify-member-pr`** ([.github/workflows/ai-studio-pr-reviewer.yml](.github/workflows/ai-studio-pr-reviewer.yml)), which runs:
1. `LLM_MODE=mock pytest -v` (full deterministic test suite)
2. `python scripts/agent_team_reviewer.py --mode ci-verify` (deterministic ownership-boundary check + Gemini Verifier rubric audit)

### Step 1: Use Your Member Branch & Stay Within Allowed Paths
- Work on your member branch (`feat/m1-dialogue`, `feat/m2-nlu`, `feat/m3-domain`, `feat/m4-api-eval`) or include `[M1]`–`[M4]` in the PR title so CI can infer your member ID.
- Only modify files within your assigned ownership boundary (plus shared D5 docs):
  - **M1:** `src/dialogue/`, `tests/test_dialogue.py`, `evidence/m1/`
  - **M2:** `src/nlu/`, `tests/test_nlu.py`, `evidence/m2/`
  - **M3:** `src/domain/`, `data/`, `tests/test_domain.py`, `evidence/m3/`
  - **M4:** `src/api/`, `tests/test_scenarios.py`, `requirements.txt`, `.env.example`, `evidence/m4/`
  - **Shared D5 docs (any member):** `CONTRIBUTIONS.md`, `docs/AI_USAGE_LOG.md`, `report/`

### Step 2: Run Local Checks Before Raising a PR
From the repository root:

```bash
# 1. Sync your branch with the latest main
git fetch origin
git rebase origin/main   # or: git merge origin/main

# 2. Confirm only your allowed files changed and no secrets/.env are staged
git status
git diff --name-only origin/main

# 3. Run the exact deterministic test suite executed in CI (no API key needed)
LLM_MODE=mock pytest -v

# 4. (Optional, recommended) Run the exact Gemini Verifier audit locally
#    Requires GEMINI_API_KEY in your local .env (replace M1 with your member ID)
python scripts/agent_team_reviewer.py \
  --mode ci-verify \
  --base-ref origin/main \
  --member M1 \
  --summary-file verifier_summary.md

# Remove the local audit report before committing so it is not flagged as unauthorized
rm -f verifier_summary.md
```

### Step 3: Push, Open PR & Update Academic-Integrity Logs
```bash
git push -u origin feat/m1-dialogue
```
Open a Pull Request into `main` (e.g., title `[M1] Implement dialogue state manager`). Wait for the **`verify-member-pr`** check to pass before merging.

> **D5 Academic Integrity:** Regardless of whether code was written manually or with AI assistance, update [CONTRIBUTIONS.md](CONTRIBUTIONS.md) and log any AI prompts/outputs in [docs/AI_USAGE_LOG.md](docs/AI_USAGE_LOG.md).

