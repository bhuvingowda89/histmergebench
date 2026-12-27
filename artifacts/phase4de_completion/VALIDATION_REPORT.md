# Phase 4D–4E Mac validation report

Promtool fixtures passed: 2/2. Fixed engine records: 195; numeric pairs: 162; maximum absolute discrepancy: 1.1102230246251565e-15. Differential cohorts: 30; numeric pairs: 486; maximum absolute discrepancy: 1.7763568394002505e-15; mismatches: 0.

Migration windows executed: 42/42; observed statuses: {"GUARD_WITHHELD_DUPLICATE_COVERAGE": 1, "GUARD_WITHHELD_MISSING_COVERAGE": 2, "GUARD_WITHHELD_RATE_SOURCE_DUPLICATE_SOURCE_LABEL": 1, "GUARD_WITHHELD_RATE_SOURCE_MISSING_SOURCE_LABEL": 4, "ORACLE_UNDEFINED_EMPTY": 1, "VALUE": 33}. Among 30 rate/snapshot decisions with defined raw truth, false breaches: 2, missed breaches: 0. Rate values and exact event-window truth are separate in each record; these differences are diagnostic and do not imply an outage.

Resource runs: 27/27 passed; failed: 0. Per-run accepted counts, compressed wire bytes, live block metadata, snapshot/head/WAL sizes, CPU, RSS and timing rows are in RESOURCE_RESULTS.json and QUERY_TIMINGS.csv. These are descriptive smoke observations, not performance rankings.

| Gate | Decision |
|---|---|
| G1 | PASS |
| G2 | PASS |
| G3 | PASS |
| G4 | PASS |
