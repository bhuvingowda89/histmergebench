# Combined Phase 4B–4C validation report

**Recommendation: PASS for bounded Phase 4B–4C implementation only.** This is a synthetic correctness checkpoint, not a final campaign or actual-engine/resource result.

## Mac execution

- `PYTHONPATH=src /opt/homebrew/bin/python3.11 -m unittest discover -s tests -v`: exit 0; 32 test methods; original 1,200 cases (seed 4042026) and new 500 bounded differential cases (seed 4052026); 0 failures and 0 core skips. Actual output is in `TEST_LOG.txt`.
- `/opt/homebrew/bin/python3.11 scripts/run_phase4bc_examples.py`: exit 0. Two complete synthetic runs produced byte-identical JSON; separate Golden A/B fixture execution exited 0. Ten corrected-grid contracts each produced 18 method results. Actual command exits are in `EXAMPLE_LOG.txt`.
- Golden A: raw 195/200=0.975. At q=.95 raw PASS, heterogeneous custom merge point .8875 (false BREACH), bounds [.8,.975] INDETERMINATE; local point/bounds .975, certified PASS. At q=.99 raw BREACH, merge/local points BREACH and both bound policies certify BREACH. Aligned layout is exact .975.
- Golden B: raw 94/100=.94 BREACH at q=.95; interpolated point .97 PASS (missed breach), count bounds [.94,1] INDETERMINATE. Both directional errors are synthetic possibilities, not prevalence estimates.
- Golden C covers zero/exact edges/overflow, empty and missing sources, unequal weights, incompatible mixed merge and valid local scalar estimates, fixed 200 ms counter and unsupported other thresholds, invalid counts, q=0/1, and independent summary denominators.

## Consolidated gates

| Gate | Evidence | Result |
|---|---|---|
| G1 R1 and batch | All prior tests pass; `run_batch` calls required cross-cohort validator before encoding | PASS |
| G2 representation | Golden A–C; exact count/sum conservation; common-boundary merge; exponential downscale; 500 seeded cases | PASS |
| G3 decisions and metrics | Both error directions, unavailable/indeterminate/undefined states, bound containment, no certified false decision, independent denominators | PASS |
| G4 reproducibility and holdout | Byte-identical synthetic demo, SHA-256 manifest and archive, prior checkpoint hashes unchanged, no raw third-party data | PASS |

No discrepancy with the specified synthetic Golden A/B values was observed. `promtool` was not installed locally, so optional Phase 3E real-engine rerun is **SKIPPED**. Optional 000–011 parity is **SKIPPED**. Full Python-to-Prometheus conformance, migration/rate behavior and actual resource costs are deferred to Phase 4D–4E. The simulator estimates are not engine measurements. See `docs/phase4bc/IMPLEMENTATION_NOTE.md` for numeric semantics, policy and denominators.
