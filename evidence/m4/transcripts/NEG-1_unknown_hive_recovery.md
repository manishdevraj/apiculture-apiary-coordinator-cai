# NEG-1: Unknown Hive H-999 & Graceful Recovery

- **Description:** Rejects unknown hive H-999 with FAILED, then recovers cleanly on H-104.
- **Session ID:** `transcript-neg-1`
- **Evaluation Mode:** `LLM_MODE=mock` (`deterministic-mock`)
- **Domain Backend:** `ScenarioRulesEngine` test double over isolated temporary JSON dataset (`M3 src/domain/` unattached)

## Turn 1
- **User Input:** `Log inspection for H-999: queen spotted, solid brood, 2 mites.`
- **Expected Status:** `FAILED`
- **Actual Status:** `FAILED` (`HTTP 200`, `latency_ms=3.671`)
- **Intent:** `LOG_INSPECTION` | **Result:** `PASS`
- **Assistant Response:**
```text
[STATUS: FAILED] Action blocked and not completed (LOG_INSPECTION / UNKNOWN_HIVE_ID): Hive H-999 was not found in the apiary registry.
Evidence: hive_id=H-999.
```
- **Relevant Dialogue State (`GET /state/<session_id>`):**
```json
{
  "active_hive_id": "H-999",
  "current_intent": "LOG_INSPECTION",
  "awaiting_clarification": false,
  "filled_slots": {
    "hive_id": "H-999",
    "queen_status": "SIGHTED",
    "brood_pattern": "SOLID",
    "varroa_mite_count": 2.0
  },
  "missing_slots": []
}
```

## Turn 2
- **User Input:** `Log inspection for H-104: queen spotted, solid brood, 2 mites.`
- **Expected Status:** `SUCCESS`
- **Actual Status:** `SUCCESS` (`HTTP 200`, `latency_ms=4.389`)
- **Intent:** `LOG_INSPECTION` | **Result:** `PASS`
- **Assistant Response:**
```text
[STATUS: SUCCESS] LOG_INSPECTION completed (INSPECTION_RECORDED): Routine inspection saved for H-104.
Evidence: hive_id=H-104, queen_status=SIGHTED, brood_pattern=SOLID, varroa_mite_count=2.0.
```
- **Relevant Dialogue State (`GET /state/<session_id>`):**
```json
{
  "active_hive_id": "H-104",
  "current_intent": "LOG_INSPECTION",
  "awaiting_clarification": false,
  "filled_slots": {
    "hive_id": "H-104",
    "queen_status": "SIGHTED",
    "brood_pattern": "SOLID",
    "varroa_mite_count": 2.0
  },
  "missing_slots": []
}
```

**Scenario Result:** `PASS`
