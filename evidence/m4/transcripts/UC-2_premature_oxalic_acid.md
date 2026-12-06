# UC-2: Premature Oxalic Acid Treatment (FAILED)

- **Description:** Blocks premature oxalic_acid re-treatment on H-104 during cooldown.
- **Session ID:** `transcript-uc-2`
- **Evaluation Mode:** `LLM_MODE=mock` (`deterministic-mock`)
- **Domain Backend:** `ScenarioRulesEngine` test double over isolated temporary JSON dataset (`M3 src/domain/` unattached)

## Turn 1
- **User Input:** `Apply oxalic acid dribble to hive 104 on 2026-12-02.`
- **Expected Status:** `FAILED`
- **Actual Status:** `FAILED` (`HTTP 200`, `latency_ms=4.133`)
- **Intent:** `APPLY_TREATMENT` | **Result:** `PASS`
- **Assistant Response:**
```text
[STATUS: FAILED] Action blocked and not completed (APPLY_TREATMENT / COOLDOWN_NOT_ELAPSED): Premature OXALIC_ACID re-treatment blocked on H-104: 21 day(s) remaining.
Evidence: hive_id=H-104, treatment_agent=OXALIC_ACID, elapsed_days=9, required_cooldown_days=30, earliest_eligible_date=2026-12-23.
```
- **Relevant Dialogue State (`GET /state/<session_id>`):**
```json
{
  "active_hive_id": "H-104",
  "current_intent": "APPLY_TREATMENT",
  "awaiting_clarification": false,
  "filled_slots": {
    "hive_id": "H-104",
    "treatment_agent": "OXALIC_ACID",
    "treatment_date": "2026-12-02"
  },
  "missing_slots": []
}
```

**Scenario Result:** `PASS`
