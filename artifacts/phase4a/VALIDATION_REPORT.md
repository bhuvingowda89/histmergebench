# Phase 4A validation report

Recommendation: **PASS for Phase 4A only**. This is a correctness checkpoint, not an empirical result or approval for a final campaign.

## Execution

- Mac arm64; Python 3.11; standard library runtime and tests. See `ENVIRONMENT.json` for exact platform, commands and hashes.
- `PYTHONPATH=src /opt/homebrew/bin/python3.11 -m unittest discover -s tests -v`: exit 0; 12 test methods; 1,200 seeded bounded randomized cases (seed 4042026); 0 failures, 0 core skips. Actual output is in `TEST_LOG.txt`.
- `PYTHONPATH=src /opt/homebrew/bin/python3.11 examples/synthetic_e2e.py`: exit 0; output in `SYNTHETIC_RESULTS.json`. Repeated execution yielded byte-identical JSON and fingerprints.
- Golden synthetic mix: 195/200 at 300 ms, exact compliance 39/40. At target 0.95: PASS; at 0.99: BREACH. The A/B request counts and independent expected answers are in `fixtures/phase4a/golden.json`.

## Gates

| Gate | Evidence | Decision |
|---|---|---|
| G1 Exact ground truth | Fractional latencies, inclusive threshold and integer cross-product target decision; golden cases | PASS |
| G2 Input semantics | Decimal/unit, float rejection, duplicate ID, unexpected source, membership and temporal tests | PASS |
| G3 Incomplete data | Empty, missing, incomplete, unknown and complete zero-request source cases | PASS |
| G4 Independent invariants | 1,200 seeded cases, separate integer enumeration and additivity/monotonicity/conversion checks | PASS |
| G5 Reproducibility | Fixture, deterministic JSON/fingerprint, actual logs, environment and SHA-256 manifest | PASS |
| G6 Holdout integrity | Only Phase 3E ZIP checkpoint/metadata read; pre-I/O mock guard rejects forbidden IDs; no raw reserved or GenTD26 reads | PASS |
| G7 Scope adherence | No histogram, PromQL, migration, resource, final campaign or performance claims | PASS |

## Limits and skipped checks

Optional exploratory replay was **SKIPPED**, because no locally verified 000–011 CSV inputs were supplied. This is not a passed parity check. Completeness remains a producer attestation; declared source and membership errors are enforced by the model. The Phase 3E ZIP was inspected and left unchanged. No `AGENTS.md` or git repository existed in this workspace.
