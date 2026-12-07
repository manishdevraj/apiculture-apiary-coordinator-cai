# UC-3 — Formic Acid With Honey Super (PENDING_APPROVAL)

- **Session ID:** `eval-uc-3-r1-3c122b`
- **LLM Mode:** `mock`
- **Domain Engine:** `src.domain.RulesEngine (M3)`
- **Outcome:** `PASS`

## Turn 1
- **User:** Apply formic acid strips on h202.
- **Intent:** `APPLY_TREATMENT`
- **Status:** `PENDING_APPROVAL` (`latency_ms=14.048`)
- **Needs Clarification:** `False`
- **Extracted Slots:** `{"hive_id": "H-202", "treatment_agent": "FORMIC_ACID"}`
- **Missing Slots:** `[]`

**Assistant Reply:**
```text
[STATUS: PENDING_APPROVAL] Approval required — action not yet executed (APPLY_TREATMENT / HONEY_SUPER_REMOVAL_REQUIRED): Honey contamination warning for H-202: 'formic_acid' cannot be actively applied while honey supers are installed. Prerequisite: remove honey supers and obtain apiary-lead approval.
Evidence: hive_id=H-202, treatment_agent=formic_acid, honey_supers_on=True, honey_super_installed=True, prerequisite_action=remove honey supers.
```
