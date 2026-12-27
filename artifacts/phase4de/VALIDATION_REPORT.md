# Phase 4D–4E consolidated validation report

## Executed

`PYTHONPATH=src:. python3.11 -m unittest discover -s tests -v` passed 38/38 tests (32 original, 6 new; 1,700 seeded cases). The deterministic RW2 preflight generated 79 series, 41 histogram samples, 40 float samples, 5,639 protobuf bytes and 1,513 Snappy bytes; 180 fixed-matrix method plans. These fixture bytes were generated locally but never ingested. The independent synthetic migration ledger covers 14 scenarios × 3 windows = 42 windows: 27 oracle PASS, 14 oracle BREACH, 1 undefined-empty, 1 duplicate-coverage, 2 missing-coverage. All 42 engine outcomes are unavailable; false/missed breach counts are undefined. Historical archive hashes were preserved.

## Blocked live validation

Promtool: 0/12 original fixture assertions executed. Live API goldens: 0/2. Fixed matrix: 0/180 method cases. Separate differential cohorts: 0. Migration: 0/42 planned windows queried. Resources: 0/27 planned arm/repetition runs (9 arms × 3). Therefore model-engine numeric pairs = 0 and maximum discrepancy = null. Accepted wire bytes, TSDB head/WAL/blocks, RSS, server CPU and query timing are all unmeasured. No warnings/infos from a live API were observed. `BLOCKER_PROBES.json` records archive absence, curl DNS exit 6 and loopback bind EPERM. `PROMTOOL_LOG.txt` is an explicit nonexecution record.

## Gate results

| Gate | Result |
|---|---|
| G1 actual engine | BLOCKED |
| G2 temporal live validity | BLOCKED |
| G3 actual resource feasibility | BLOCKED |
| G4 integrated offline regression | PASS |

The packaged code is an unverified live harness. The next action is the pinned binary preparation and live execution in a normal Mac terminal; actual outputs require independent review.
