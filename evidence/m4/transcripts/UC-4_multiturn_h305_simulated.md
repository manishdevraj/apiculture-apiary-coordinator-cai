# UC-4: Retain H-305 & Simulate Work Order (SIMULATED)

- **Description:** Retains H-305 across turns and simulates comb replacement work order.
- **Session ID:** `transcript-uc-4`
- **Evaluation Mode:** `LLM_MODE=mock` (`deterministic-mock`)
- **Domain Backend:** `ScenarioRulesEngine` test double over isolated temporary JSON dataset (`M3 src/domain/` unattached)

## Turn 1
- **User Input:** `Check status of hive 305`
- **Expected Status:** `SUCCESS`
- **Actual Status:** `SUCCESS` (`HTTP 200`, `latency_ms=3.288`)
- **Intent:** `QUERY_HIVE_STATUS` | **Result:** `PASS`
- **Assistant Response:**
```text
[STATUS: SUCCESS] QUERY_HIVE_STATUS completed (HIVE_STATUS_FOUND): Retrieved status for H-305 (ACTIVE).
Evidence: hive_id=H-305, honey_supers_on=False.
```
- **Relevant Dialogue State (`GET /state/<session_id>`):**
```json
{
  "active_hive_id": "H-305",
  "current_intent": "QUERY_HIVE_STATUS",
  "awaiting_clarification": false,
  "filled_slots": {
    "hive_id": "H-305"
  },
  "missing_slots": []
}
```

## Turn 2
- **User Input:** `Queue a comb replacement`
- **Expected Status:** `SIMULATED`
- **Actual Status:** `SIMULATED` (`HTTP 200`, `latency_ms=4.179`)
- **Intent:** `QUEUE_MAINTENANCE` | **Result:** `PASS`
- **Assistant Response:**
```text
[STATUS: SIMULATED] Simulation only — no hive record was modified (QUEUE_MAINTENANCE / MAINTENANCE_SIMULATED): Simulated COMB_REPLACEMENT work order queued for H-305.
Evidence: hive_id=H-305, intervention_type=COMB_REPLACEMENT, persisted=False.
```
- **Relevant Dialogue State (`GET /state/<session_id>`):**
```json
{
  "active_hive_id": "H-305",
  "current_intent": "QUEUE_MAINTENANCE",
  "awaiting_clarification": false,
  "filled_slots": {
    "hive_id": "H-305",
    "intervention_type": "COMB_REPLACEMENT"
  },
  "missing_slots": []
}
```

**Scenario Result:** `PASS`
