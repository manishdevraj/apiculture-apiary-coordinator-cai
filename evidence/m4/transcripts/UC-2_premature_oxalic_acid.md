# UC-2 — Premature Oxalic Acid Treatment (FAILED)

- **Session ID:** `eval-uc-2-r1-d0013b`
- **LLM Mode:** `mock`
- **Domain Engine:** `src.domain.RulesEngine (M3)`
- **Outcome:** `PASS`

## Turn 1
- **User:** Apply oxalic acid dribble to hive 104 on 2026-12-07.
- **Intent:** `APPLY_TREATMENT`
- **Status:** `FAILED` (`latency_ms=8.001`)
- **Needs Clarification:** `False`
- **Extracted Slots:** `{"hive_id": "H-104", "treatment_agent": "OXALIC_ACID", "treatment_date": "2026-12-07"}`
- **Missing Slots:** `[]`

**Assistant Reply:**
```text
[STATUS: FAILED] Action blocked and not completed (APPLY_TREATMENT / COOLDOWN_ACTIVE): Premature re-treatment blocked on H-104: 'oxalic_acid' was last applied on 2026-11-28 (9 day(s) elapsed; required cooldown is 21 days; earliest eligible date is 2026-12-19).
Evidence: hive_id=H-104, treatment_agent=oxalic_acid, elapsed_days=9, required_cooldown_days=21, earliest_eligible_date=2026-12-19, last_applied_date=2026-11-28.
```
