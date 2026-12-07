# ApiGuard Evaluation Report (`llm_mode=mock`)

- **Generated (UTC):** `2026-12-07T13:32:56.014285+00:00`
- **Model ID:** `qwen2.5:7b-instruct-q4_K_M`
- **LLM Mode:** `mock`
- **Quantization:** `Q4_K_M`
- **Inference Framework:** `deterministic-mock`
- **Domain Rules Engine:** `src.domain.RulesEngine (M3)`
- **Python Version:** `3.12.16`

## Test Workload
- **Scenarios:** 7 (`UC-1, UC-2, UC-3, UC-4, UC-5, NEG-1, NEG-2`)
- **Repeats per Scenario:** 5
- **Total Scenario Runs:** 35
- **Total Evaluated Turns:** 45

## Accuracy Metrics
| Metric | Rate | Numerator / Denominator | Calculation Method |
| :--- | ---: | :---: | :--- |
| Task Completion Rate | 100.0% | 35 / 35 | `completed_scenario_runs / total_scenario_runs * 100` |
| Rule/Constraint Accuracy | 100.0% | 45 / 45 | `turns_with_expected_rule_verdict_and_code / total_evaluated_turns * 100` |
| Multi-Turn Retention Rate | 100.0% | 5 / 5 | `retained_followup_slot_checks / total_multiturn_retention_checks * 100` |
| Tool-Status Grounding Accuracy | 100.0% | 40 / 40 | `turns_matching_tool_status_tag_without_false_completion / total_tool_turns * 100` |

## Response Latency (ms)
| p50 | p95 | Mean | Min | Max |
| ---: | ---: | ---: | ---: | ---: |
| 11.621 | 21.39 | 12.186 | 3.369 | 24.555 |

## Library Versions
| Package | Version |
| :--- | :--- |
| `flask` | `3.1.0` |
| `pydantic` | `2.14.4` |
| `pydantic-settings` | `2.7.1` |
| `openai` | `1.59.3` |
| `python-dotenv` | `1.0.1` |
| `httpx` | `0.28.1` |
| `pytest` | `8.3.4` |

## Per-Scenario Summary
| Scenario | Passed Runs | Total Runs |
| :--- | ---: | ---: |
| `UC-1` — Inspection Logging (SUCCESS) | 5 | 5 |
| `UC-2` — Premature Oxalic Acid Treatment (FAILED) | 5 | 5 |
| `UC-3` — Formic Acid With Honey Super (PENDING_APPROVAL) | 5 | 5 |
| `UC-4` — Retain H-305 & Simulate Work Order (SIMULATED) | 5 | 5 |
| `UC-5` — Yard-Level Eligibility Query (SUCCESS) | 5 | 5 |
| `NEG-1` — Unknown Hive H-999 & Graceful Recovery | 5 | 5 |
| `NEG-2` — Ambiguous South Yard Acid Request (Clarification) | 5 | 5 |
