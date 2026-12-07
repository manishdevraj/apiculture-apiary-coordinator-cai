# UC-5 — Yard-Level Eligibility Query (SUCCESS)

- **Session ID:** `eval-uc-5-r1-292ca1`
- **LLM Mode:** `mock`
- **Domain Engine:** `src.domain.RulesEngine (M3)`
- **Outcome:** `PASS`

## Turn 1
- **User:** Which hives in NY are eligible for apiguard?
- **Intent:** `QUERY_ELIGIBILITY`
- **Status:** `SUCCESS` (`latency_ms=10.854`)
- **Needs Clarification:** `False`
- **Extracted Slots:** `{"treatment_agent": "THYMOL", "yard": "North Yard"}`
- **Missing Slots:** `[]`

**Assistant Reply:**
```text
[STATUS: SUCCESS] QUERY_ELIGIBILITY completed (ELIGIBILITY_EVALUATED): Evaluated 5 hive(s) in North Yard for thymol as of 2026-12-07: 4 eligible, 2 overdue for inspection (>14 days).
Evidence: yard=North Yard, treatment_agent=thymol, as_of_date=2026-12-07, overdue_threshold_days=14, evaluated_count=5, eligible_hives=["H-101", "H-102", "H-104", "H-305"], overdue_hives=["H-101", "H-102"], eligible_and_overdue_hives=["H-101", "H-102"], ineligible_hives=[{"code": "HONEY_SUPER_REMOVAL_REQUIRED", "days_since_inspection": 6, "hive_id": "H-103", "reason": "Honey contamination warning for H-103: 'thymol' cannot be actively applied while honey supers are installed. Prerequisite: remove honey supers and obtain apiary-lead approval.", "status": "PENDING_APPROVAL"}].
```
