# ApiGuard — Apiculture Apiary Inspection & Colony-Intervention Coordinator

**Course:** `S1-26_AIMLCZG521` (Conversational AI) — BITS Pilani WILP, Phase I Core Implementation  
**Group ID:** Group 58  
**Repository:** `https://github.com/manishdevraj/apiculture-apiary-coordinator-cai` (Phase I Tag: `assignment-1`)

---

## 1. Project Purpose & Scope
**ApiGuard** is a hybrid, safety-critical conversational AI coordinator for beekeepers and apiary inspectors.

- **Phase I Core Scope:** Track hive identity, inspection observations (queen status, brood pattern, varroa mite count, honey-super status), and treatment intervals; deterministically block **incompatible** or **premature** colony interventions; persist multi-turn dialogue state in JSON (`data/state.json`); and strictly distinguish `SUCCESS`, `SIMULATED`, `FAILED`, and `PENDING_APPROVAL` tool outcomes without hallucinating completion.
- **Baseline Stack:** Python 3.11+, Flask (`src/api/`), thread-safe atomic JSON persistence (`data/state.json`, `data/hives.json`, `data/treatments.json`, `data/rules.json`), Pydantic v2, OpenAI-compatible SDK (`openai==1.59.3`), `pytest`.
- **Phase II Planned Extensions:** Field voice-note transcription, retrieval of approved apiculture husbandry guidance (RAG), and seasonal colony-health analytics.

See [docs/requirements.md](docs/requirements.md) for the complete Group 58 functional requirements (`FR-1`..`FR-5`) and [report/technical_report.md](report/technical_report.md) for the full Phase I technical report.

---

## 2. Architecture Summary
ApiGuard separates natural-language understanding from deterministic apiculture policy enforcement across four strictly owned modules (see annotated high-resolution diagram in [report/architecture_diagram.png](report/architecture_diagram.png)):

```text
User / Chat UI (M4: src/api/templates/index.html)
  -> Flask API & ApiaryOrchestrator (M4: src/api/routes.py, orchestrator.py)
       <-> DialogueSessionManager (M1: src/dialogue/ -> atomic data/state.json)
       -> Preprocessor + Multi-Action Extractor + LLMClient (M2: src/nlu/)
       -> Deterministic RulesEngine & DomainStore (M3: src/domain/ -> data/*.json)
       -> Status-Grounded Generator & Anti-Hallucination Gate (M2: src/nlu/generator.py)
```

- **Strict 4-Status Envelopes:** Every domain tool returns a frozen Pydantic v2 `ToolResult` with `status ∈ {"SUCCESS", "SIMULATED", "FAILED", "PENDING_APPROVAL"}`.
- **Deterministic Safety Core:** Cooldown intervals (`21/28/30/42` days), honey-super contamination blocks, active chemical conflicts, baseline inspection prerequisites, and apiary-lead approval gates run strictly in Python (`src/domain/rules_engine.py`), never inside LLM prompts.

---

## 3. Prerequisites
- **Python 3.11+** (`python3`, `pip`, `venv`) and **Git**
- **Offline / CI Mode (`LLM_MODE=mock`):** No GPU, network access, or API key required.
- **Live Local LLM Mode (`LLM_MODE=live`):** An OpenAI-compatible inference server such as **Ollama** (verified on **BITS Prayogshala**) serving `qwen2.5:7b-instruct-q4_K_M` at `http://127.0.0.1:11434/v1` (configured via `.env`, never hardcoded).

---

## 4. Quickstart & Reproduction
```bash
git clone https://github.com/manishdevraj/apiculture-apiary-coordinator-cai.git
cd apiculture-apiary-coordinator-cai

python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env

# 1. Run full automated test suite (142 tests across M1 Dialogue, M2 NLU, M3 Domain, M4 API/Scenarios, and CI Verifier)
LLM_MODE=mock pytest -v

# 2. Run reproducible 7x5 scenario evaluation benchmark (mock mode -> evidence/m4/eval_mock.{json,md})
LLM_MODE=mock python -m src.api.evaluator --repeats 5 --output-dir evidence/m4 --write-transcripts

# 3. Run live LLM benchmark against Ollama / BITS Prayogshala (-> evidence/m4/eval_live.{json,md})
LLM_MODE=live LLM_BASE_URL=http://127.0.0.1:11434/v1 LLM_API_KEY=ollama \
  LLM_MODEL_ID=qwen2.5:7b-instruct-q4_K_M \
  python -m src.api.evaluator --repeats 5 --output-dir evidence/m4

# 4. Start Flask backend & interactive Chat/State Dashboard UI (http://127.0.0.1:5050)
flask --app src.api.app:app run --host 127.0.0.1 --port 5050
```

---

## 5. Expected Inputs & Outputs
Submit JSON to `POST /chat` (or type into the web UI at `http://127.0.0.1:5050`):

```bash
curl -s -X POST http://127.0.0.1:5050/chat \
  -H "Content-Type: application/json" \
  -d '{"session_id":"demo-1","message":"Log routine inspection for hive 104 on 2026-12-07: queen spotted, solid brood, varroa mite count 1.0."}'
```

| Scenario / Example Input | Expected `status` & Rule Code | Expected Behavior |
| :--- | :--- | :--- |
| *"Log routine inspection for hive 104 on 2026-12-07: queen spotted, solid brood, varroa mite count 1.0."* | `SUCCESS` (`INSPECTION_RECORDED`) | Persists inspection for `H-104` and retains slots in `data/state.json`. |
| *"Apply oxalic acid dribble to hive 104 on 2026-12-07."* | `FAILED` (`COOLDOWN_ACTIVE`) | Hard-blocks premature re-treatment (21-day cooldown since `2026-11-28`); never claims success. |
| *"Apply formic acid strips on h202."* | `PENDING_APPROVAL` (`HONEY_SUPER_REMOVAL_REQUIRED`) | Gates treatment on `H-202` (`honey_super_installed=True`) until honey supers are removed and lead approves. |
| Turn 1: *"Check status of hive 305"* → Turn 2: *"Queue a comb replacement"* | `SUCCESS` → `SIMULATED` (`MAINTENANCE_TICKET_SIMULATED`) | Carries forward `H-305` without re-asking and explicitly labels work order as simulated. |
| *"Treat the weak hive in South Yard with acid"* | `CLARIFICATION_REQUIRED` | Short-circuits before `RulesEngine` and asks for specific `hive_id` and acid type (`oxalic_acid` / `formic_acid`). |

**Verified Benchmark Summary (7 scenarios × 5 repeats = 35 runs, 45 turns):**
- **Mock Mode (`evidence/m4/eval_mock.md`):** `100.0%` Task Completion (35/35), `100.0%` Rule Accuracy (45/45), `100.0%` Multi-Turn Retention (5/5), `100.0%` Tool-Status Grounding (40/40), `p50=11.621ms`, `p95=21.39ms`.
- **Live Mode (`evidence/m4/eval_live.md`, `qwen2.5:7b-instruct-q4_K_M` via Ollama / BITS Prayogshala):** `100.0%` Task Completion (35/35), `100.0%` Rule Accuracy (45/45), `100.0%` Multi-Turn Retention (5/5), `100.0%` Tool-Status Grounding (40/40), `p50=2.74s`, `p95=2.94s`.

---

## 6. Current Phase I Limitations
1. **Compact 7B Extraction Variance:** Under live 4-bit `qwen2.5:7b` inference, bare verb-less clarification replies (e.g., `"Hive H-102."`) or descriptive noun phrases (`"weak hive"`) can occasionally trigger a wrong intent or non-canonical `hive_id` (safety rules and status grounding remain 100%).
2. **Single-Node JSON Persistence:** `data/state.json` and `data/*.json` use process-local `threading.RLock` + atomic `os.replace`, suitable for single-instance Phase I deployment rather than multi-worker horizontal scaling.
3. **Simulated Maintenance Dispatch:** `QUEUE_MAINTENANCE` returns `SIMULATED` in Phase I until integrated with an external work-order/CMMS API.
4. **Live Local GPU Latency:** Two sequential 7B LLM calls (extract + generate) average `2.60 s/turn` (`p50 = 2.74 s`, `p95 = 2.94 s`) on BITS Prayogshala / Ollama.

---

## 7. Team Ownership & Contributing / Pre-PR Checklist

Every PR into `main` is gated by the required GitHub Actions check **`verify-member-pr`** ([.github/workflows/ai-studio-pr-reviewer.yml](.github/workflows/ai-studio-pr-reviewer.yml)), which runs `LLM_MODE=mock pytest -v` and `python scripts/agent_team_reviewer.py --mode ci-verify`.

### Module Ownership Boundaries (Group 58)
- **Member 1 (`feat/m1-dialogue`):** `src/dialogue/`, `tests/test_dialogue.py`, `evidence/m1/`
- **Member 2 (`feat/m2-nlu`):** `src/nlu/`, `tests/test_nlu.py`, `evidence/m2/`
- **Member 3 (`feat/m3-domain`):** `src/domain/`, `data/`, `tests/test_domain.py`, `evidence/m3/`
- **Member 4 (`feat/m4-api-eval`):** `src/api/`, `tests/test_scenarios.py`, `requirements.txt`, `.env.example`, `evidence/m4/`
- **Shared D5 Docs (any member):** `CONTRIBUTIONS.md`, `docs/AI_USAGE_LOG.md`, `report/`

### Pre-PR Verification Commands
```bash
git fetch origin && git rebase origin/main
git status && git diff --name-only origin/main   # confirm allowed files only and no .env staged
LLM_MODE=mock pytest -v                           # 142/142 passing
git push -u origin <your-member-branch>
```

> **D5 Academic Integrity:** Update [CONTRIBUTIONS.md](CONTRIBUTIONS.md) and log any AI-assisted workflows in [docs/AI_USAGE_LOG.md](docs/AI_USAGE_LOG.md). Never commit `.env` or real credentials/PII.
