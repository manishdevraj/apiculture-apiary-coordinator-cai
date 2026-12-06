# UC-5: Yard-Level Eligibility Query (SUCCESS)

- **Description:** Evaluates North Yard eligibility for thymol (apiguard) without hive_id.
- **Session ID:** `transcript-uc-5`
- **Evaluation Mode:** `LLM_MODE=mock` (`deterministic-mock`)
- **Domain Backend:** `ScenarioRulesEngine` test double over isolated temporary JSON dataset (`M3 src/domain/` unattached)

## Turn 1
- **User Input:** `Which hives in NY are eligible for apiguard?`
- **Expected Status:** `SUCCESS`
- **Actual Status:** `SUCCESS` (`HTTP 200`, `latency_ms=3.098`)
- **Intent:** `QUERY_ELIGIBILITY` | **Result:** `PASS`
- **Assistant Response:**
```text
[STATUS: SUCCESS] QUERY_ELIGIBILITY completed (ELIGIBILITY_LISTED): 1 hive(s) in North Yard are eligible for THYMOL.
Evidence: yard=North Yard, treatment_agent=THYMOL, eligible_hives=["H-104"].
```
- **Relevant Dialogue State (`GET /state/<session_id>`):**
```json
{
  "active_hive_id": null,
  "current_intent": "QUERY_ELIGIBILITY",
  "awaiting_clarification": false,
  "filled_slots": {
    "treatment_agent": "THYMOL"
  },
  "missing_slots": []
}
```

**Scenario Result:** `PASS`
