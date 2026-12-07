# UC-4 — Retain H-305 & Simulate Work Order (SIMULATED)

- **Session ID:** `eval-uc-4-r1-b6412c`
- **LLM Mode:** `mock`
- **Domain Engine:** `src.domain.RulesEngine (M3)`
- **Outcome:** `PASS`

## Turn 1
- **User:** Check status of hive 305
- **Intent:** `QUERY_HIVE_STATUS`
- **Status:** `SUCCESS` (`latency_ms=10.026`)
- **Needs Clarification:** `False`
- **Extracted Slots:** `{"hive_id": "H-305"}`
- **Missing Slots:** `[]`

**Assistant Reply:**
```text
[STATUS: SUCCESS] QUERY_HIVE_STATUS completed (HIVE_STATUS_FOUND): Hive H-305 (North Yard): strength=strong, queen=SIGHTED, brood_frames=6, varroa_per_100=1.5, honey_super_installed=False.
Evidence: hive_id=H-305, yard=North Yard, honey_supers_on=False, apiary_id=APIARY-NORTH-01, colony_strength=strong, queen_status=SIGHTED, brood_pattern=SOLID, brood_frames=6, varroa_per_100=1.5, honey_super_installed=False, last_inspection_date=2026-11-29, observations_count=1, latest_treatment=None.
```

## Turn 2
- **User:** Queue a comb replacement
- **Intent:** `QUEUE_MAINTENANCE`
- **Status:** `SIMULATED` (`latency_ms=21.737`)
- **Needs Clarification:** `False`
- **Extracted Slots:** `{"hive_id": "H-305", "intervention_type": "COMB_REPLACEMENT"}`
- **Missing Slots:** `[]`

**Assistant Reply:**
```text
[STATUS: SIMULATED] Simulation only — no hive record was modified (QUEUE_MAINTENANCE / MAINTENANCE_TICKET_SIMULATED): Simulated maintenance ticket queued for H-305: COMB_REPLACEMENT (no external dispatch executed).
Evidence: hive_id=H-305, intervention_type=COMB_REPLACEMENT, ticket_id=WO-305-01, scheduled_date=2026-12-07, simulated=True.
```
