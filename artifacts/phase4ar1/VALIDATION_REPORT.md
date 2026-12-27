# Phase 4A-R1 validation report

**Recommendation: PASS for Phase 4A-R1 only.** This replaces no prior evidence and authorizes no Phase 4B work. Original Phase 3E and Phase 4A review ZIP SHA-256 values remained unchanged; all 22 original archive manifest entries were reverified inside that ZIP. Original `artifacts/phase4a` files were not rewritten.

## Mac execution

- `PYTHONPATH=src /opt/homebrew/bin/python3.11 -m unittest discover -s tests -v`: exit 0; 21 test methods; 1,200 deterministic bounded randomized cases; seed 4042026; no failures or skips. Actual output: `TEST_LOG.txt`.
- `/opt/homebrew/bin/python3.11 scripts/run_phase4ar1_examples.py`: exit 0. Both golden runs exited 0 and produced byte-identical JSON. The batch example exited 0. Separate integer enumeration of fixture groups produced K=195, N=200, 39/40; q=0.95 PASS and q=0.99 BREACH. Actual exit codes: `EXAMPLE_LOG.txt`.
- Optional real 000–011 exploratory replay: **SKIPPED**, not passed. Only synthetic bytes and mocked I/O were used for new access tests.

## Independent defects: observed before, verified after

| Finding | Before (independent audit) | After (R1 evidence) |
|---|---|---|
| 1 | Truthy string attested completeness | Literal Boolean required; unknown, missing, incomplete, empty and zero-request states tested |
| 2 | Exploratory row with artificial A/B source rejected | Dataset role and source identity separated; original source ID retained; exploratory assigned and real-source synthetic-value tests pass |
| 3 | Expected-source order changed fingerprint | Source states canonicalized; row/source order stable; semantic changes alter fingerprint |
| 4 | Forged K/N/compliance/status accepted | Result v2 validates exact counts, rationals, target decision, reason, schema and identifiers; negative mutations and input recomputation tested |
| 5 | Mixed synthetic/reserved rows produced PASS | Scope role checked against every row; reserved evaluation rejected |
| 6 | Duplicated raw row crossed file-order cohorts | Required `evaluate_batch` validates request IDs, raw provenance, membership and missing inputs before decisions |
| 7 | Symlink alias invoked opener | Trusted canonical root, pinned manifest, path checks, symlink rejection and verified bytes; mocked alias test confirms opener not called |

Original gates G1–G7 and remediation gates R1–R6 pass. The old `phase4a.v1` result schema is retained only in the original checkpoint. New `phase4ar1.v2` JSON adds role, original source identity to inputs, and exact target/threshold to results; these alter fingerprints without changing golden truth. No automatic v1-to-v2 migration is attempted. Reconstruct from trusted original inputs and reevaluate.

## Limits

Completeness and source-manifest trust remain producer obligations. The access guard verifies configured files and bytes but is not global filesystem control and does not eliminate check/open races. A fingerprint is a reproducibility identifier, not proof of authenticity. No raw third-party data, PromQL, resource profiling, migration experiment, final campaign or performance claim was involved.
