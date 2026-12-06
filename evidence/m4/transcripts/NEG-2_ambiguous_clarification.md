# NEG-2: Ambiguous South Yard Acid Request (Clarification)

- **Description:** Asks for clarification on ambiguous hive and unspecified acid without calling RulesEngine.
- **Session ID:** `transcript-neg-2`
- **Evaluation Mode:** `LLM_MODE=mock` (`deterministic-mock`)
- **Domain Backend:** `ScenarioRulesEngine` test double over isolated temporary JSON dataset (`M3 src/domain/` unattached)

## Turn 1
- **User Input:** `Treat the weak hive in South Yard with acid`
- **Expected Status:** `CLARIFICATION_REQUIRED`
- **Actual Status:** `CLARIFICATION_REQUIRED` (`HTTP 200`, `latency_ms=2.436`)
- **Intent:** `APPLY_TREATMENT` | **Result:** `PASS`
- **Assistant Response:**
```text
Which hive do you mean? Please provide the hive ID.
```
- **Relevant Dialogue State (`GET /state/<session_id>`):**
```json
{
  "active_hive_id": null,
  "current_intent": "APPLY_TREATMENT",
  "awaiting_clarification": true,
  "filled_slots": {},
  "missing_slots": [
    "hive_id",
    "treatment_agent"
  ]
}
```

**Scenario Result:** `PASS`
