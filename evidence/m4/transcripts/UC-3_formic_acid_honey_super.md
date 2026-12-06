# UC-3: Formic Acid With Honey Super (PENDING_APPROVAL)

- **Description:** Gates formic_acid treatment on H-202 with honey_supers_on=True.
- **Session ID:** `transcript-uc-3`
- **Evaluation Mode:** `LLM_MODE=mock` (`deterministic-mock`)
- **Domain Backend:** `ScenarioRulesEngine` test double over isolated temporary JSON dataset (`M3 src/domain/` unattached)

## Turn 1
- **User Input:** `Apply formic acid strips on h202.`
- **Expected Status:** `PENDING_APPROVAL`
- **Actual Status:** `PENDING_APPROVAL` (`HTTP 200`, `latency_ms=3.665`)
- **Intent:** `APPLY_TREATMENT` | **Result:** `PASS`
- **Assistant Response:**
```text
[STATUS: PENDING_APPROVAL] Approval required — action not yet executed (APPLY_TREATMENT / HONEY_SUPER_OVERRIDE_APPROVAL): FORMIC_ACID on H-202 requires apiary-lead approval while honey supers are on.
Evidence: hive_id=H-202, treatment_agent=FORMIC_ACID, honey_supers_on=True.
```
- **Relevant Dialogue State (`GET /state/<session_id>`):**
```json
{
  "active_hive_id": "H-202",
  "current_intent": "APPLY_TREATMENT",
  "awaiting_clarification": false,
  "filled_slots": {
    "hive_id": "H-202",
    "treatment_agent": "FORMIC_ACID"
  },
  "missing_slots": []
}
```

**Scenario Result:** `PASS`
